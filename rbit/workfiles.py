"""Project file operations for the desktop explorer and editor.

Every path is validated here, on the Core side, whatever the client sends: it must stay inside the
project after symlinks are resolved, must not touch `.git` or `.rbit`, and secret files (`.env`, keys...)
are listed but never read or written. Writes go through `atomic_write_text`, which keeps the file's
encoding, BOM and line endings, and need the version the editor loaded (`base_sha`), so an edit made
by the agent or another program in the meantime is reported as a conflict instead of being overwritten.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import shutil
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .tools import ToolExecutor, atomic_write_text, decode_file_bytes, is_secret_file

MAX_EDITABLE = 2 * 1024 * 1024  # larger files are not opened in the editor
MAX_TREE_ENTRIES = 3000
MAX_SEARCH_SCANNED = 40000
HIDDEN = {".git", ".rbit"}
HEAVY = {"node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", "dist", "build", ".next", "target", ".idea", ".gradle"}


class WorkError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "bad_request", **extra: Any) -> None:
        super().__init__(message)
        self.status, self.code, self.extra = status, code, extra


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class WorkFiles:
    def __init__(
        self,
        workspace: Path,
        get_config: Callable[[], dict[str, Any]],
        on_user_save: Callable[[str, bytes | None, bytes | None], None] | None = None,
    ) -> None:
        self.workspace = workspace.resolve()
        self.get_config = get_config
        self.on_user_save = on_user_save
        self._executor: ToolExecutor | None = None
        self._lock = threading.Lock()

    # -- validation -----------------------------------------------------------------------------

    def _rules(self) -> ToolExecutor:
        if self._executor is None:
            from .models import Session

            self._executor = ToolExecutor(workspace=self.workspace, session=Session(), get_config=self.get_config)
        return self._executor

    def _clean_rel(self, raw: object) -> str:
        if not isinstance(raw, str) or "\x00" in raw:
            raise WorkError("path must be a string", 400, "bad_path")
        text = raw.replace("\\", "/").strip()
        if re.match(r"^[A-Za-z]:", text) or text.startswith("//"):
            raise WorkError("path is outside the project", 403, "outside_project")  # a drive or UNC path, on any OS
        if text in ("", "."):
            return ""
        p = Path(text)
        if p.is_absolute():
            try:
                text = p.resolve().relative_to(self.workspace).as_posix()
            except (ValueError, OSError):
                raise WorkError("path is outside the project", 403, "outside_project") from None
        parts = [x for x in text.split("/") if x not in ("", ".")]
        if ".." in parts:
            raise WorkError("path is outside the project", 403, "outside_project")
        if HIDDEN & {x.lower() for x in parts}:
            raise WorkError("this path is not accessible", 403, "forbidden")
        return "/".join(parts)

    def resolve(self, raw: object, *, must_exist: bool = False, allow_secret: bool = False) -> tuple[Path, str]:
        """Absolute path + project-relative path of `raw`, or WorkError. Symlinks are resolved: one that leads
        out of the project is refused, even when its own name is inside it."""
        rel = self._clean_rel(raw)
        target = self.workspace / rel if rel else self.workspace
        probe = target
        while not os.path.lexists(probe) and probe != self.workspace:
            probe = probe.parent  # a path that does not exist yet: judge the nearest existing parent
        try:
            real = probe.resolve()
            real.relative_to(self.workspace)
        except (ValueError, OSError):
            raise WorkError("path is outside the project (a symbolic link leads out of it)", 403, "outside_project") from None
        if HIDDEN & {x.lower() for x in real.relative_to(self.workspace).parts}:
            raise WorkError("this path is not accessible", 403, "forbidden")
        if not allow_secret and rel and is_secret_file(target):
            raise WorkError("this looks like a secret file: RBit does not open or change it", 403, "secret")
        if must_exist and not os.path.lexists(target):
            raise WorkError("not found", 404, "not_found")
        return target, rel

    def _check_edit(self, rel: str) -> None:
        if self._rules().resolve_permission_effect("edit", rel) == "deny":
            raise WorkError("changing this file is denied by the project's permission rules", 403, "denied")

    # -- reading --------------------------------------------------------------------------------

    def tree(self, raw: object = "") -> dict[str, Any]:
        target, rel = self.resolve(raw, must_exist=True, allow_secret=True)
        if not target.is_dir():
            raise WorkError("not a directory", 400, "not_dir")
        entries: list[dict[str, Any]] = []
        truncated = False
        try:
            children = sorted(os.scandir(target), key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))
        except PermissionError:
            raise WorkError("permission denied", 403, "permission") from None
        except OSError as exc:
            raise WorkError(f"cannot read the directory: {exc}", 500, "io") from None
        for child in children:
            if child.name.lower() in HIDDEN:
                continue
            if len(entries) >= MAX_TREE_ENTRIES:
                truncated = True
                break
            child_rel = f"{rel}/{child.name}" if rel else child.name
            symlink = child.is_symlink()
            outside = False
            if symlink:
                try:
                    Path(child.path).resolve().relative_to(self.workspace)
                except (ValueError, OSError):
                    outside = True
            try:
                st = child.stat(follow_symlinks=True) if not outside else child.stat(follow_symlinks=False)
                is_dir = child.is_dir(follow_symlinks=True) and not outside
                size, mtime = (0 if is_dir else st.st_size), st.st_mtime
            except OSError:
                is_dir, size, mtime = False, 0, 0.0  # a dangling link or an unreadable entry
            entries.append(
                {
                    "name": child.name,
                    "path": child_rel,
                    "type": "dir" if is_dir else "file",
                    "symlink": symlink,
                    "outside": outside,  # a link that leads out of the project: shown, never opened
                    "protected": is_secret_file(Path(child.path)),
                    "heavy": is_dir and child.name in HEAVY,
                    "size": size,
                    "mtime": mtime,
                }
            )
        return {"path": rel, "entries": entries, "truncated": truncated}

    def search(self, query: str, limit: int = 100) -> dict[str, Any]:
        """File names containing `query` (case-insensitive, `a/b` style path fragments work too)."""
        q = (query or "").strip().lower()
        if not q:
            return {"query": query, "results": [], "truncated": False}
        scored: list[tuple[int, str]] = []
        scanned = 0
        truncated = False
        for root, dirs, files in os.walk(self.workspace, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d.lower() not in HIDDEN and d not in HEAVY)
            for name in files:
                scanned += 1
                if scanned > MAX_SEARCH_SCANNED:
                    truncated = True
                    break
                rel = (Path(root) / name).relative_to(self.workspace).as_posix()
                low = rel.lower()
                if q in low:
                    base = name.lower()
                    scored.append((0 if base == q else 1 if base.startswith(q) else 2 if q in base else 3, rel))
            if truncated:
                break
        scored.sort(key=lambda t: (t[0], len(t[1]), t[1]))
        results = [{"path": rel, "name": rel.rsplit("/", 1)[-1], "protected": is_secret_file(Path(rel))} for _s, rel in scored[:limit]]
        return {"query": query, "results": results, "truncated": truncated or len(scored) > limit}

    def read(self, raw: object) -> dict[str, Any]:
        target, rel = self.resolve(raw, must_exist=True)
        if not target.is_file():
            raise WorkError("not a file", 400, "not_file")
        try:
            size = target.stat().st_size
            if size > MAX_EDITABLE:
                raise WorkError(
                    f"{rel} is {size / 1024 / 1024:.1f} MiB: files over {MAX_EDITABLE // 1024 // 1024} MiB are not opened in the editor",
                    413, "too_large", size=size, limit=MAX_EDITABLE,
                )
            raw_bytes = target.read_bytes()
        except PermissionError:
            raise WorkError("permission denied", 403, "permission") from None
        except OSError as exc:
            raise WorkError(f"cannot read the file: {exc}", 500, "io") from None
        base = {"path": rel, "size": len(raw_bytes), "sha": sha256(raw_bytes), "mtime": target.stat().st_mtime}
        if b"\x00" in raw_bytes[:8192]:
            return {**base, "binary": True, "editable": False, "content": "", "reason": "binary file"}
        text, encoding = decode_file_bytes(raw_bytes)
        if any("\udc80" <= ch <= "\udcff" for ch in text):
            # Saving would have to invent bytes: keep the file exactly as it is and show it read-only.
            return {**base, "binary": False, "editable": False, "encoding": encoding, "content": text.encode("utf-8", errors="replace").decode("utf-8"),
                    "reason": f"contains bytes that are not valid {encoding} text; opened read-only so nothing is corrupted"}
        return {**base, "binary": False, "editable": True, "encoding": encoding, "content": text, "eol": "crlf" if "\r\n" in text else "lf"}

    def stat(self, paths: list[object]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for raw in paths[:60]:
            try:
                target, rel = self.resolve(raw)
                if target.is_file():
                    st = target.stat()
                    sha = sha256(target.read_bytes()) if st.st_size <= MAX_EDITABLE else f"size:{st.st_size}:{int(st.st_mtime)}"
                    out[rel] = {"exists": True, "sha": sha, "mtime": st.st_mtime, "size": st.st_size}
                else:
                    out[rel] = {"exists": False}
            except WorkError as exc:
                out[str(raw)] = {"exists": False, "error": str(exc), "code": exc.code}
            except OSError:
                out[str(raw)] = {"exists": False, "error": "unreadable", "code": "io"}
        return {"files": out}

    # -- changing -------------------------------------------------------------------------------

    def save(self, raw: object, content: object, base_sha: object, create: bool = False) -> dict[str, Any]:
        if not isinstance(content, str):
            raise WorkError("content must be a string", 400, "bad_content")
        target, rel = self.resolve(raw)
        if not rel:
            raise WorkError("path is required", 400, "bad_path")
        self._check_edit(rel)
        with self._lock:
            exists = target.is_file()
            if target.exists() and not exists:
                raise WorkError("not a file", 400, "not_file")
            current = target.read_bytes() if exists else None
            if current is not None and b"\x00" in current[:8192]:
                raise WorkError("binary files are not edited here", 400, "binary")
            if exists and not create:
                if not isinstance(base_sha, str) or base_sha != sha256(current):  # type: ignore[arg-type]
                    raise WorkError(
                        "the file changed on disk since you opened it; your text was NOT saved over it",
                        409, "conflict", current_sha=sha256(current),  # type: ignore[arg-type]
                    )
            elif not exists and not create:
                raise WorkError("the file no longer exists; it was not recreated", 409, "conflict", current_sha=None)
            elif exists and create:
                raise WorkError("a file with this name already exists", 409, "exists")
            try:
                if not exists:
                    target.parent.mkdir(parents=True, exist_ok=True)
                atomic_write_text(target, content)
            except PermissionError:
                raise WorkError("permission denied", 403, "permission") from None
            except OSError as exc:
                raise WorkError(f"could not save: {exc}", 500, "io") from None
            after = target.read_bytes()
        if self.on_user_save is not None:
            with contextlib.suppress(Exception):  # the journal must never fail a save
                self.on_user_save(rel, current, after)
        return {"path": rel, "sha": sha256(after), "size": len(after), "created": not exists}

    def create(self, raw: object, kind: object) -> dict[str, Any]:
        target, rel = self.resolve(raw)
        if not rel:
            raise WorkError("path is required", 400, "bad_path")
        if kind not in ("file", "dir"):
            raise WorkError("kind must be 'file' or 'dir'", 400, "bad_kind")
        self._check_edit(rel)
        if os.path.lexists(target):
            raise WorkError(f"{rel} already exists", 409, "exists")
        try:
            if kind == "dir":
                target.mkdir(parents=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
                os.close(fd)
        except PermissionError:
            raise WorkError("permission denied", 403, "permission") from None
        except OSError as exc:
            raise WorkError(f"could not create: {exc}", 500, "io") from None
        return {"path": rel, "type": kind}

    def rename(self, src: object, dst: object) -> dict[str, Any]:
        a, rel_a = self.resolve(src, must_exist=True)
        b, rel_b = self.resolve(dst)
        if not rel_a or not rel_b:
            raise WorkError("path is required", 400, "bad_path")
        self._check_edit(rel_a)
        self._check_edit(rel_b)
        if os.path.lexists(b):
            raise WorkError(f"{rel_b} already exists", 409, "exists")
        if a.is_dir() and not a.is_symlink() and (b == a or str(b).startswith(str(a) + os.sep)):
            raise WorkError("cannot move a folder into itself", 400, "bad_path")
        try:
            b.parent.mkdir(parents=True, exist_ok=True)
            os.rename(a, b)
        except PermissionError:
            raise WorkError("permission denied", 403, "permission") from None
        except OSError as exc:
            raise WorkError(f"could not rename: {exc}", 500, "io") from None
        return {"from": rel_a, "to": rel_b}

    def delete(self, raw: object, confirm: object) -> dict[str, Any]:
        if confirm is not True:
            raise WorkError("deleting needs explicit confirmation (confirm: true)", 400, "confirm_required")
        target, rel = self.resolve(raw, must_exist=True, allow_secret=True)
        if not rel:
            raise WorkError("the project folder itself cannot be deleted", 400, "bad_path")
        self._check_edit(rel)
        try:
            if target.is_symlink() or target.is_file():
                target.unlink()  # (a link is removed, never what it points to)
            elif target.is_dir():
                if any(p.lower() in HIDDEN for p in (x.name for x in target.rglob("*") if x.is_dir() and not x.is_symlink())):
                    raise WorkError("this folder contains a repository or RBit state and is not deleted from here", 403, "forbidden")
                shutil.rmtree(target)
            else:
                raise WorkError("not a file or folder", 400, "bad_path")
        except PermissionError:
            raise WorkError("permission denied", 403, "permission") from None
        except OSError as exc:
            raise WorkError(f"could not delete: {exc}", 500, "io") from None
        return {"path": rel, "deleted": True}

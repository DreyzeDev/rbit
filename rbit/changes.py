"""Persistent journal of file changes, so a change can be inspected and undone safely.

`ToolExecutor` keeps an undo stack, but only in memory of one process: `rbit serve` starts a new executor
for every turn, so the stack of an earlier turn is gone. This journal is its durable counterpart.

What it records: each write the agent's file tools made (`write`, `edit`, `multi_edit`, `apply_patch`,
LSP rename) and each save the user made in the desktop editor: path, who did it, and the bytes before and
after (content-addressed blobs under `.rbit/changes/`).

What undo guarantees:
- only the exact change recorded is reversed, never a snapshot of the whole project;
- a change is reversed only if the file is, byte for byte, in the state that change produced. If anything
  touched it since (the user, a later agent edit, another program), that is a **conflict**: nothing is
  written and the caller gets the three versions (before / after / current) to resolve it by hand;
- a file the agent created is deleted only when it is still exactly what the agent wrote;
- secret files, files over `MAX_BLOB` and files whose bytes could not be read are recorded as
  *not recoverable*: they show up in the list, and undo refuses them with that reason.

What it does not cover: changes made by shell commands (`bash`), by other programs, or by the user outside
the desktop editor. Those are not recorded, so they cannot be undone here.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .tools import atomic_write_bytes, is_secret_file

MAX_BLOB = 5 * 1024 * 1024
MAX_ENTRIES = 1000
KEEP_ENTRIES = 800
FORBIDDEN_PARTS = {".git", ".rbit"}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Change:
    id: str
    seq: int
    ts: float
    session_id: str
    turn_id: str
    source: str  # "agent" | "user"
    tool: str
    path: str  # relative to the project, with "/"
    existed_before: bool
    existed_after: bool
    before_sha: str | None
    after_sha: str | None
    recoverable: bool = True
    reason: str = ""
    undone: bool = False
    undone_at: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ChangeError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "bad_request") -> None:
        super().__init__(message)
        self.status, self.code = status, code


class ChangeJournal:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace.resolve()
        self.dir = self.workspace / ".rbit" / "changes"
        self.file = self.dir / "journal.jsonl"
        self.blobs = self.dir / "blobs"
        self._lock = threading.RLock()
        self._seq: int | None = None

    # -- storage --------------------------------------------------------------------------------

    def _load(self) -> list[Change]:
        by_id: dict[str, Change] = {}
        order: list[str] = []
        try:
            lines = self.file.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                continue  # a torn last line from a crash: ignore it, keep the rest
            if not isinstance(row, dict):
                continue
            if row.get("event") == "undone":
                c = by_id.get(str(row.get("id")))
                if c:
                    c.undone, c.undone_at = True, float(row.get("ts") or 0)
                continue
            try:
                c = Change(**{k: row[k] for k in Change.__dataclass_fields__ if k in row})
            except TypeError:
                continue
            by_id[c.id] = c
            order.append(c.id)
        return [by_id[i] for i in order]

    def _append(self, row: dict[str, Any]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with self.file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _blob_path(self, sha: str) -> Path:
        return self.blobs / sha[:2] / sha

    def _put_blob(self, data: bytes) -> str:
        sha = sha256(data)
        path = self._blob_path(sha)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(path, data)
        return sha

    def _get_blob(self, sha: str | None) -> bytes | None:
        if not sha:
            return None
        try:
            return self._blob_path(sha).read_bytes()
        except OSError:
            return None

    def _prune(self, entries: list[Change]) -> None:
        keep = entries[-KEEP_ENTRIES:]
        rows = []
        for c in keep:
            rows.append(json.dumps(c.to_dict(), ensure_ascii=False))
            if c.undone:
                rows.append(json.dumps({"event": "undone", "id": c.id, "ts": c.undone_at or 0}))
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text("\n".join(rows) + "\n", encoding="utf-8")
        os.replace(tmp, self.file)
        used = {s for c in keep for s in (c.before_sha, c.after_sha) if s}
        if self.blobs.is_dir():
            for sub in self.blobs.iterdir():
                for blob in sub.iterdir() if sub.is_dir() else []:
                    if blob.name not in used:
                        try:
                            blob.unlink()
                        except OSError:
                            pass

    # -- recording ------------------------------------------------------------------------------

    def rel(self, path: Path) -> str | None:
        try:
            return path.resolve().relative_to(self.workspace).as_posix()
        except (ValueError, OSError):
            return None

    def record(
        self,
        *,
        session_id: str,
        turn_id: str,
        source: str,
        tool: str,
        path: Path,
        before: bytes | None,
        after: bytes | None,
    ) -> Change | None:
        """Journals one change. `before`/`after` are the file's bytes (None = the file did not exist)."""
        rel = self.rel(path)
        if rel is None or FORBIDDEN_PARTS & set(rel.split("/")):
            return None  # outside the project (or git/rbit internals): not ours to journal
        if before == after:
            return None
        reason = ""
        secret = is_secret_file(path)
        too_big = any(b is not None and len(b) > MAX_BLOB for b in (before, after))
        if secret:
            reason = "secret file: its content is deliberately not stored"
        elif too_big:
            reason = f"file is larger than {MAX_BLOB // (1024 * 1024)} MiB: its content is not stored"
        recoverable = not reason
        with self._lock:
            entries = self._load()
            seq = (entries[-1].seq if entries else 0) + 1
            try:
                before_sha = sha256(before) if before is not None else None
                after_sha = sha256(after) if after is not None else None
                if recoverable:
                    for blob in (before, after):
                        if blob is not None:
                            self._put_blob(blob)
            except OSError as exc:
                recoverable, reason = False, f"could not store the content: {exc}"
                before_sha = sha256(before) if before is not None else None
                after_sha = sha256(after) if after is not None else None
            change = Change(
                id=uuid.uuid4().hex[:12], seq=seq, ts=time.time(), session_id=session_id, turn_id=turn_id,
                source=source, tool=tool, path=rel, existed_before=before is not None, existed_after=after is not None,
                before_sha=before_sha, after_sha=after_sha, recoverable=recoverable, reason=reason,
            )
            self._append(change.to_dict())
            if len(entries) + 1 > MAX_ENTRIES:
                self._prune(self._load())
            return change

    def recorder(self, session_id: str, turn_id: Callable[[], str]) -> Callable[[Any], None]:
        """A callback for `ToolExecutor.change_recorder`: journals the agent's file edits of one session."""

        def on_snapshot(snap: Any) -> None:
            target = Path(snap.path)
            old_bytes = getattr(snap, "previous_bytes", None)
            if old_bytes is None:
                old_bytes = snap.previous_content.encode("utf-8", errors="surrogateescape") if snap.existed_before else None
            try:
                after = target.read_bytes() if target.is_file() else None
            except OSError:
                after = None
            self.record(
                session_id=session_id, turn_id=turn_id(), source="agent", tool=snap.step_label.split(" ", 1)[0],
                path=target, before=old_bytes if snap.existed_before else None, after=after,
            )

        return on_snapshot

    # -- reading --------------------------------------------------------------------------------

    def _current(self, rel: str) -> tuple[bool, str | None, bytes | None]:
        target = self.workspace / rel
        try:
            if target.is_file():
                data = target.read_bytes()
                return True, sha256(data), data
        except OSError:
            pass
        return False, None, None

    def state(self, c: Change) -> str:
        """`applied` (the file is as the change left it), `reverted` (as it was before),
        `changed` (differs from both: something else touched it) or `undone` (undone through the journal)."""
        if c.undone:
            return "undone"
        exists, cur, _ = self._current(c.path)
        if cur == c.after_sha and exists == c.existed_after:
            return "applied"
        if cur == c.before_sha and exists == c.existed_before:
            return "reverted"
        return "changed"

    def changes(self, session_id: str | None = None, turn_id: str | None = None, source: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            entries = self._load()
        out = []
        for c in reversed(entries):
            if session_id and c.session_id != session_id:
                continue
            if turn_id and c.turn_id != turn_id:
                continue
            if source and c.source != source:
                continue
            row = c.to_dict()
            row["state"] = self.state(c)
            out.append(row)
            if len(out) >= limit:
                break
        return out

    def get(self, change_id: str) -> Change:
        with self._lock:
            for c in self._load():
                if c.id == change_id:
                    return c
        raise ChangeError("change not found", 404, "not_found")

    def latest_for(self, rel: str) -> Change | None:
        """The newest journaled change of a file, to tell who last changed it."""
        with self._lock:
            for c in reversed(self._load()):
                if c.path == rel:
                    return c
        return None

    def source_of(self, rel: str) -> str:
        """Who produced the file's current content: `agent`, `user`, or `external` (no journaled change matches)."""
        exists, cur, _ = self._current(rel)
        c = self.latest_for(rel)
        if c is not None and not c.undone and cur == c.after_sha and exists == c.existed_after:
            return c.source
        return "external"

    def detail(self, change_id: str, limit: int = 1_000_000) -> dict[str, Any]:
        """The three versions of a change for an inspector or a manual merge: before, after, current."""
        c = self.get(change_id)
        exists, _cur, data = self._current(c.path)

        def text(b: bytes | None) -> dict[str, Any]:
            if b is None:
                return {"exists": False, "text": "", "binary": False}
            if b"\x00" in b[:8192]:
                return {"exists": True, "text": "", "binary": True}
            return {"exists": True, "text": b[:limit].decode("utf-8", errors="replace"), "binary": False, "truncated": len(b) > limit}

        row = c.to_dict()
        row["state"] = self.state(c)
        row["before"] = text(self._get_blob(c.before_sha)) if c.recoverable else {"exists": c.existed_before, "text": "", "binary": False, "unavailable": True}
        row["after"] = text(self._get_blob(c.after_sha)) if c.recoverable else {"exists": c.existed_after, "text": "", "binary": False, "unavailable": True}
        row["current"] = text(data) if exists else {"exists": False, "text": "", "binary": False}
        return row

    # -- undo -----------------------------------------------------------------------------------

    def undo(self, ids: list[str] | None = None, turn_id: str | None = None, partial: bool = False) -> dict[str, Any]:
        """Reverses journaled agent changes, newest first, only where it is provably safe.

        With `partial=False` (default) nothing is written unless **every** requested change can be
        reversed; otherwise the response lists the conflicts and the files are untouched. With
        `partial=True` the changes that are safe are reversed and the others are reported.
        """
        with self._lock:
            entries = self._load()
            if turn_id:
                chosen = [c for c in entries if c.turn_id == turn_id and c.source == "agent"]
            else:
                wanted: set[str] = set(ids or [])
                chosen = [c for c in entries if c.id in wanted]
                missing = wanted - {c.id for c in chosen}
                if missing:
                    raise ChangeError(f"change not found: {min(missing)}", 404, "not_found")
            if not chosen:
                raise ChangeError("nothing to undo", 404, "not_found")
            chosen.sort(key=lambda c: c.seq, reverse=True)

            # Preflight against the state the files would be in after each step (a file edited twice in
            # one turn is undone in two steps: its content must match the *later* change first).
            sim: dict[str, tuple[bool, str | None]] = {}
            plan: list[tuple[Change, dict[str, Any]]] = []
            for c in chosen:
                res: dict[str, Any] = {"id": c.id, "path": c.path, "tool": c.tool}
                if c.undone:
                    res.update(status="already_undone", message="already undone")
                elif c.source != "agent":
                    res.update(status="not_undoable", message="only changes made by the agent can be undone here; use the editor's own undo for your edits")
                elif not c.recoverable:
                    res.update(status="not_recoverable", message=c.reason or "the content of this change was not stored")
                else:
                    exists, cur = sim.get(c.path) or self._current(c.path)[:2]
                    if exists == c.existed_after and cur == c.after_sha:
                        res.update(status="ok", message="can be undone")
                        sim[c.path] = (c.existed_before, c.before_sha)
                    else:
                        res.update(
                            status="conflict",
                            message=(
                                "the file was changed after this edit (by you, a later edit or another program); "
                                "undoing it would overwrite that work, so it was left as it is"
                            ),
                            current_sha=cur,
                        )
                plan.append((c, res))

            blocked = [r for _c, r in plan if r["status"] in ("conflict", "not_recoverable", "not_undoable")]
            applied: list[dict[str, Any]] = []
            if blocked and not partial:
                for _c, r in plan:
                    if r["status"] == "ok":
                        r["status"] = "skipped"
                        r["message"] = "not applied: another change of this group cannot be undone safely"
                return {"ok": False, "applied": 0, "results": [r for _c, r in plan]}

            for c, r in plan:
                if r["status"] != "ok":
                    continue
                target = self.workspace / c.path
                try:
                    if c.existed_before:
                        data = self._get_blob(c.before_sha)
                        if data is None:
                            r.update(status="error", message="the stored original content is missing")
                            continue
                        atomic_write_bytes(target, data, mode_from=target if target.exists() else None)
                    else:
                        target.unlink()
                except OSError as exc:
                    r.update(status="error", message=f"could not write: {exc}")
                    continue
                r.update(status="undone", message="restored the content from before the change")
                self._append({"event": "undone", "id": c.id, "ts": time.time()})
                applied.append(r)
            return {"ok": all(r["status"] in ("undone", "already_undone") for _c, r in plan), "applied": len(applied), "results": [r for _c, r in plan]}

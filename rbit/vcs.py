"""Git operations for the desktop Git panel, run through `safe_git` (no programs from the repository's config).

Typed operations only: the client names a file list and a few flags, never git arguments. Anything that
could lose work needs an explicit `confirm`, nothing here resets, cleans or force-pushes the repository,
and conflicts are reported, never resolved by overwriting files.

Hooks are NOT run (`safe_git` default): RBit opens projects it did not write, and a hook is a program the
repository chose. The Git panel says so next to the commit button.
"""

from __future__ import annotations

import functools
import os
import re
import subprocess
import threading
from pathlib import Path
from typing import Any

from .gitsafe import safe_git
from .tools import is_secret_file

NETWORK_TIMEOUT = 90
LOCAL_TIMEOUT = 30
MAX_FILES = 5000
MAX_SIDE_BYTES = 2 * 1024 * 1024
HIDDEN = {".git", ".rbit"}


class GitError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "git_error", **extra: Any) -> None:
        super().__init__(message)
        self.status, self.code, self.extra = status, code, extra


_CRED_URL = re.compile(r"(https?://)[^/\s:@]+(:[^/\s@]*)?@")


def _scrub(text: str) -> str:
    """Remote URLs may carry credentials (`https://user:token@host`): never echo them to the UI."""
    return _CRED_URL.sub(r"\1***@", text)


_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(workspace: Path) -> threading.RLock:
    """One lock per repository: two requests must not change the index at the same time (git would fail
    one of them with `index.lock`, or worse, interleave a stage with a commit)."""
    key = str(workspace)
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


def _serialized(fn: Any) -> Any:
    @functools.wraps(fn)
    def wrapper(self: Vcs, *args: Any, **kwargs: Any) -> Any:
        with _lock_for(self.workspace):
            return fn(self, *args, **kwargs)

    return wrapper


class Vcs:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace.resolve()

    def active_hooks(self) -> list[str]:
        """Names of the repository's hooks that git itself would run. Desktop commits do NOT run them."""
        # `run` neutralizes core.hooksPath, so ask the repository's own files where its hooks are
        common = self.run("rev-parse", "--git-common-dir")
        if common.returncode != 0:
            return []
        gitdir = Path(common.stdout.decode("utf-8", errors="replace").strip())
        if not gitdir.is_absolute():
            gitdir = self.workspace / gitdir
        hooks = gitdir / "hooks"
        cfg = subprocess.run(["git", "config", "--file", str(gitdir / "config"), "--get", "core.hooksPath"], capture_output=True, text=True, check=False)
        if cfg.returncode == 0 and cfg.stdout.strip():
            custom = Path(os.path.expanduser(cfg.stdout.strip()))
            hooks = custom if custom.is_absolute() else self.workspace / custom
        try:
            return sorted(f.name for f in hooks.iterdir() if f.is_file() and not f.name.endswith(".sample") and os.access(f, os.X_OK))
        except OSError:
            return []

    # -- plumbing -------------------------------------------------------------------------------

    def _env(self, network: bool = False) -> dict[str, str]:
        env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", "GIT_PAGER": "cat"}
        env.pop("GIT_DIR", None)
        env.pop("GIT_WORK_TREE", None)
        if network:
            env["GIT_OPTIONAL_LOCKS"] = "1"
            # An env var beats `core.sshCommand` from the repository's own config (a program it chose), and
            # BatchMode makes ssh fail instead of waiting for a password nobody can type here.
            env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
            env["GIT_ASKPASS"] = "echo"
            env.pop("SSH_ASKPASS", None)
        return env

    def run(self, *args: str, network: bool = False, stdin: bytes | None = None, timeout: int | None = None) -> subprocess.CompletedProcess[bytes]:
        try:
            return subprocess.run(
                safe_git(*args), cwd=str(self.workspace), capture_output=True, input=stdin, check=False,
                timeout=timeout or (NETWORK_TIMEOUT if network else LOCAL_TIMEOUT), env=self._env(network),
            )
        except FileNotFoundError:
            raise GitError("git is not installed or not on PATH", 500, "git_missing") from None
        except subprocess.TimeoutExpired:
            raise GitError("git took too long and was stopped (is the network or a lock blocking it?)", 504, "timeout") from None
        except OSError as exc:
            raise GitError(f"could not run git: {exc}", 500, "io") from None

    @staticmethod
    def _text(proc: subprocess.CompletedProcess[bytes]) -> str:
        return _scrub((proc.stderr or proc.stdout or b"").decode("utf-8", errors="replace").strip())[:4000]

    def _must(self, *args: str, **kw: Any) -> bytes:
        proc = self.run(*args, **kw)
        if proc.returncode != 0:
            raise GitError(self._text(proc) or f"git {args[0]} failed", 400, self._code(self._text(proc)))
        return proc.stdout

    @staticmethod
    def _code(message: str) -> str:
        low = message.lower()
        table = (
            ("not a git repository", "not_a_repo"),
            ("could not resolve host", "network"),
            ("unable to access", "network"),
            ("connection", "network"),
            ("authentication failed", "auth"),
            ("permission denied (publickey", "auth"),
            ("could not read username", "auth"),
            ("host key verification failed", "auth"),
            ("no configured push destination", "no_remote"),
            ("no such remote", "no_remote"),
            ("does not appear to be a git repository", "no_remote"),
            ("has no upstream branch", "no_upstream"),
            ("no upstream configured", "no_upstream"),
            ("non-fast-forward", "not_fast_forward"),
            ("fetch first", "not_fast_forward"),
            ("not possible to fast-forward", "not_fast_forward"),
            ("diverging branches", "not_fast_forward"),
            ("would be overwritten", "local_changes"),
            ("unmerged", "conflict"),
            ("conflict", "conflict"),
            ("please tell me who you are", "identity"),
            ("author identity unknown", "identity"),
            ("index.lock", "locked"),
            ("nothing to commit", "nothing_to_commit"),
            ("detached head", "detached"),
        )
        for needle, code in table:
            if needle in low:
                return code
        return "git_error"

    def is_repo(self) -> bool:
        proc = self.run("rev-parse", "--is-inside-work-tree")
        return proc.returncode == 0 and proc.stdout.strip() == b"true"

    def _require_repo(self) -> None:
        if not self.is_repo():
            raise GitError("this folder is not a Git repository", 400, "not_a_repo")

    def _path(self, raw: object) -> str:
        """A repository-relative path from the client, as a literal pathspec; never anything git could read as an option or glob."""
        if not isinstance(raw, str) or not raw or "\x00" in raw:
            raise GitError("invalid path", 400, "bad_path")
        text = raw.replace("\\", "/")
        if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
            raise GitError("path must be relative to the project", 403, "outside_project")
        parts = [p for p in text.split("/") if p not in ("", ".")]
        if ".." in parts:
            raise GitError("path is outside the project", 403, "outside_project")
        if HIDDEN & {p.lower() for p in parts}:
            raise GitError("this path is not accessible", 403, "forbidden")
        return "/".join(parts)

    @staticmethod
    def _spec(path: str) -> str:
        return f":(literal){path}"

    # -- status ---------------------------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        if not self.is_repo():
            return {"is_git": False, "branch": "", "files": [], "has_remote": False}
        proc = self.run("status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all")
        if proc.returncode != 0:
            raise GitError(self._text(proc) or "git status failed", 500, "git_error")
        info: dict[str, Any] = {"is_git": True, "branch": "", "detached": False, "head": "", "upstream": "", "ahead": 0, "behind": 0}
        files: list[dict[str, Any]] = []
        tokens = proc.stdout.decode("utf-8", errors="replace").split("\0")
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            i += 1
            if not tok:
                continue
            if tok.startswith("# branch.oid "):
                info["head"] = tok.split(" ", 2)[2][:12]
                if info["head"] == "(initial)":
                    info["head"] = ""
            elif tok.startswith("# branch.head "):
                name = tok.split(" ", 2)[2]
                info["detached"] = name == "(detached)"
                info["branch"] = "" if info["detached"] else name
            elif tok.startswith("# branch.upstream "):
                info["upstream"] = tok.split(" ", 2)[2]
            elif tok.startswith("# branch.ab "):
                m = re.match(r"# branch.ab \+(\d+) -(\d+)", tok)
                if m:
                    info["ahead"], info["behind"] = int(m.group(1)), int(m.group(2))
            elif tok.startswith("1 "):
                parts = tok.split(" ", 8)
                files.append(self._file(parts[8], parts[1]))
            elif tok.startswith("2 "):
                parts = tok.split(" ", 9)
                orig = tokens[i] if i < len(tokens) else ""
                i += 1
                f = self._file(parts[9], parts[1])
                f["orig_path"] = orig
                files.append(f)
            elif tok.startswith("u "):
                parts = tok.split(" ", 10)
                f = self._file(parts[10], parts[1])
                f["conflict"], f["kind"] = True, "conflict"
                files.append(f)
            elif tok.startswith("? "):
                f = self._file(tok[2:], "??")
                files.append(f)
            if len(files) >= MAX_FILES:
                break
        files = [f for f in files if not (f["path"].split("/", 1)[0].lower() in HIDDEN)]
        files.sort(key=lambda f: f["path"].lower())
        remotes = self.run("remote").stdout.decode("utf-8", errors="replace").split()
        op = ""
        git_dir = self.run("rev-parse", "--git-dir").stdout.decode("utf-8", errors="replace").strip()
        if git_dir:
            gd = Path(git_dir) if Path(git_dir).is_absolute() else self.workspace / git_dir
            for marker, name in (("MERGE_HEAD", "merge"), ("rebase-merge", "rebase"), ("rebase-apply", "rebase"), ("CHERRY_PICK_HEAD", "cherry-pick"), ("REVERT_HEAD", "revert")):
                if (gd / marker).exists():
                    op = name
                    break
        info.update(files=files, has_remote=bool(remotes), hooks=self.active_hooks(), remotes=remotes, operation=op, truncated=len(files) >= MAX_FILES,
                    conflicts=sum(1 for f in files if f["conflict"]), clean=not files)
        return info

    @staticmethod
    def _file(path: str, xy: str) -> dict[str, Any]:
        padded = (xy + "..")[:2]
        x, y = padded[0], padded[1]
        untracked = xy == "??"
        conflict = xy in ("DD", "AU", "UD", "UA", "DU", "AA", "UU")
        staged = not untracked and not conflict and x not in (".", " ")
        unstaged = not untracked and not conflict and y not in (".", " ")
        letter = x if staged else y
        kind = "untracked" if untracked else "conflict" if conflict else {"M": "modified", "A": "added", "D": "deleted", "R": "renamed", "C": "copied", "T": "typechange"}.get(letter, "modified")
        return {"path": path, "orig_path": "", "index": x if x != "." else "", "worktree": y if y != "." else "",
                "staged": staged, "unstaged": unstaged, "untracked": untracked, "conflict": conflict, "kind": kind,
                "protected": is_secret_file(Path(path))}

    # -- file contents for the diff editor ------------------------------------------------------

    def _blob(self, spec: str) -> dict[str, Any]:
        proc = self.run("show", spec)
        if proc.returncode != 0:
            return {"exists": False, "text": "", "binary": False}
        data = proc.stdout
        if len(data) > MAX_SIDE_BYTES:
            return {"exists": True, "text": "", "binary": False, "too_large": True, "size": len(data)}
        if b"\x00" in data[:8192]:
            return {"exists": True, "text": "", "binary": True}
        return {"exists": True, "text": data.decode("utf-8", errors="replace"), "binary": False}

    def sides(self, raw: object, staged: bool) -> dict[str, Any]:
        """The two versions of a file to compare: staged = HEAD vs index, otherwise index vs working tree."""
        self._require_repo()
        path = self._path(raw)
        if is_secret_file(Path(path)):
            raise GitError("this looks like a secret file: RBit does not show its content", 403, "secret")
        if staged:
            original, modified = self._blob(f"HEAD:{path}"), self._blob(f":{path}")
        else:
            original = self._blob(f":{path}")
            target = self.workspace / path
            try:
                real = target.resolve()
                real.relative_to(self.workspace)
            except (ValueError, OSError):
                raise GitError("path is outside the project", 403, "outside_project") from None
            if target.is_file():
                data = target.read_bytes()
                if len(data) > MAX_SIDE_BYTES:
                    modified = {"exists": True, "text": "", "binary": False, "too_large": True, "size": len(data)}
                elif b"\x00" in data[:8192]:
                    modified = {"exists": True, "text": "", "binary": True}
                else:
                    modified = {"exists": True, "text": data.decode("utf-8", errors="replace"), "binary": False}
            else:
                modified = {"exists": False, "text": "", "binary": False}
            if not original["exists"]:
                # untracked or newly added: compare against nothing (the index has no version)
                original = {"exists": False, "text": "", "binary": False}
        return {"path": path, "staged": staged, "original": original, "modified": modified}

    # -- changing the index and the working tree ------------------------------------------------

    def _paths(self, raw: object) -> list[str]:
        if not isinstance(raw, list) or not raw or not all(isinstance(p, str) for p in raw):
            raise GitError("paths must be a non-empty list of strings", 400, "bad_path")
        if len(raw) > 2000:
            raise GitError("too many paths in one request", 400, "bad_path")
        return [self._path(p) for p in raw]

    @_serialized
    def stage(self, raw: object) -> dict[str, Any]:
        self._require_repo()
        paths = self._paths(raw)
        self._must("add", "-A", "--", *[self._spec(p) for p in paths])
        return {"staged": paths}

    @_serialized
    def unstage(self, raw: object) -> dict[str, Any]:
        self._require_repo()
        paths = self._paths(raw)
        specs = [self._spec(p) for p in paths]
        has_head = self.run("rev-parse", "--verify", "-q", "HEAD").returncode == 0
        if has_head:
            self._must("restore", "--staged", "--", *specs)
        else:  # no commit yet: there is no HEAD to restore from; this only drops the paths from the index
            self._must("rm", "--cached", "-r", "-q", "--", *specs)
        return {"unstaged": paths}

    @_serialized
    def discard(self, raw: object, confirm: object) -> dict[str, Any]:
        """Throws away working-tree changes of the named files (never staged changes, never anything else)."""
        if confirm is not True:
            raise GitError("discarding changes needs explicit confirmation (confirm: true)", 400, "confirm_required")
        self._require_repo()
        paths = self._paths(raw)
        known = {f["path"]: f for f in self.status()["files"]}
        restore: list[str] = []
        remove: list[str] = []
        for p in paths:
            f = known.get(p)
            if f is None:
                raise GitError(f"{p} has no changes to discard", 400, "no_changes")
            if f["conflict"]:
                raise GitError(f"{p} has a merge conflict: resolve it by hand, it is never overwritten from here", 409, "conflict")
            if f["untracked"]:
                remove.append(p)
            elif f["unstaged"]:
                restore.append(p)
            else:
                raise GitError(f"{p} has only staged changes: unstage it first, then discard", 400, "staged_only")
        if restore:
            self._must("restore", "--worktree", "--", *[self._spec(p) for p in restore])
        for p in remove:  # an untracked file the user explicitly named: removed one by one, never `git clean`
            target = self.workspace / p
            real = target.resolve()
            real.relative_to(self.workspace)
            if target.is_symlink() or target.is_file():
                target.unlink()
        return {"discarded": paths}

    @_serialized
    def commit(self, message: object) -> dict[str, Any]:
        self._require_repo()
        if not isinstance(message, str) or not message.strip():
            raise GitError("a commit message is required", 400, "empty_message")
        st = self.status()
        if st["conflicts"]:
            raise GitError("resolve the merge conflicts first", 409, "conflict")
        if not any(f["staged"] for f in st["files"]):
            raise GitError("nothing is staged: stage the files to commit first", 400, "nothing_to_commit")
        proc = self.run("commit", "-F", "-", stdin=message.strip().encode("utf-8") + b"\n")
        if proc.returncode != 0:
            raise GitError(self._text(proc) or "git commit failed", 400, self._code(self._text(proc)))
        head = self.run("rev-parse", "--short", "HEAD").stdout.decode().strip()
        return {"committed": True, "hooks_run": False, "skipped_hooks": self.active_hooks(), "sha": head, "summary": self._text(proc).splitlines()[0] if proc.stdout or proc.stderr else ""}

    # -- network --------------------------------------------------------------------------------

    def _remote(self) -> str:
        remotes = self.run("remote").stdout.decode("utf-8", errors="replace").split()
        if not remotes:
            raise GitError("this repository has no remote configured", 400, "no_remote")
        return "origin" if "origin" in remotes else remotes[0]

    @_serialized
    def fetch(self) -> dict[str, Any]:
        self._require_repo()
        remote = self._remote()
        proc = self.run("fetch", "--prune", remote, network=True)
        if proc.returncode != 0:
            raise GitError(self._text(proc) or "fetch failed", 502, self._code(self._text(proc)))
        return {"fetched": remote, "output": self._text(proc)}

    @_serialized
    def pull(self) -> dict[str, Any]:
        """Fast-forward only: it never creates a merge commit and never rewrites local work."""
        self._require_repo()
        st = self.status()
        if st["detached"]:
            raise GitError("HEAD is detached: check out a branch before pulling", 400, "detached")
        if st["operation"]:
            raise GitError(f"a {st['operation']} is in progress: finish or abort it first", 409, "conflict")
        self._remote()
        if not st["upstream"]:
            raise GitError("this branch has no upstream: push it first (Publish branch)", 400, "no_upstream")
        proc = self.run("pull", "--ff-only", network=True)
        if proc.returncode != 0:
            msg = self._text(proc)
            code = self._code(msg)
            if code == "git_error" and "fast-forward" in msg.lower():
                code = "not_fast_forward"
            raise GitError(msg or "pull failed", 409 if code in ("not_fast_forward", "local_changes", "conflict") else 502, code)
        return {"pulled": True, "output": self._text(proc)}

    @_serialized
    def push(self, set_upstream: bool = False) -> dict[str, Any]:
        """Plain push (never forced). Without an upstream the client must ask to publish the branch explicitly."""
        self._require_repo()
        st = self.status()
        if st["detached"]:
            raise GitError("HEAD is detached: check out a branch before pushing", 400, "detached")
        if not st["head"]:
            raise GitError("there is nothing to push: the repository has no commits yet", 400, "nothing_to_commit")
        remote = self._remote()
        if st["upstream"]:
            args = ["push"]
        elif set_upstream:
            args = ["push", "-u", remote, st["branch"]]
        else:
            raise GitError(f"branch '{st['branch']}' has no upstream yet: publish it to '{remote}' explicitly", 400, "no_upstream", remote=remote, branch=st["branch"])
        proc = self.run(*args, network=True)
        if proc.returncode != 0:
            msg = self._text(proc)
            code = self._code(msg)
            raise GitError(msg or "push failed", 409 if code == "not_fast_forward" else 502, code)
        return {"pushed": True, "output": self._text(proc)}

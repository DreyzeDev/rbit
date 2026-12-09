"""HTTP routes of the desktop code workspace, mounted by `rbit serve` (additive: no existing route changes).

    GET  /v1/workspace/tree?path=            one directory level
    GET  /v1/workspace/search?q=             file names
    GET  /v1/workspace/file?path=            text + version (`sha`) for the editor
    POST /v1/workspace/stat    {paths}       current versions of open files (external-change detection)
    POST /v1/workspace/save    {path, content, base_sha, create?}
    POST /v1/workspace/create  {path, kind: file|dir}
    POST /v1/workspace/rename  {from, to}
    POST /v1/workspace/delete  {path, confirm: true}

    GET  /v1/changes?session_id=&turn_id=&source=   journaled changes with their current state
    GET  /v1/changes/{id}                             before / after / current text
    POST /v1/changes/undo      {ids | turn_id, partial?}

    GET  /v1/git/status
    GET  /v1/git/diff?path=&staged=0|1                the two versions to compare
    POST /v1/git/stage | unstage {paths}
    POST /v1/git/discard {paths, confirm: true}
    POST /v1/git/commit  {message}
    POST /v1/git/fetch | pull | push {set_upstream?}

Errors are `{"error": <message>, "code": <machine readable>, ...}` with a matching HTTP status.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote

from .changes import ChangeError, ChangeJournal
from .vcs import GitError, Vcs
from .workfiles import WorkError, WorkFiles

PREFIXES = ("/v1/workspace/", "/v1/changes", "/v1/git/", "/v1/sandbox")

Result = tuple[int, dict[str, Any]]


class WorkspaceApi:
    def __init__(self, workspace: Path, get_config: Callable[[], dict[str, Any]], journal: ChangeJournal | None = None) -> None:
        self.journal = journal or ChangeJournal(workspace)
        self.files = WorkFiles(workspace, get_config, on_user_save=self._user_saved)
        self.vcs = Vcs(workspace)
        self.workspace = workspace.resolve()
        self._get_config = get_config

    def sandbox_report(self) -> dict[str, Any]:
        """What actually confines the programs the agent starts, measured now (not what the config asks for)."""
        import os

        from . import conpty, ptyterm, sandbox

        cfg = self._get_config()
        mode, backend = sandbox.mode(cfg), sandbox.backend()
        confined = sandbox.enabled(cfg)
        if mode == "strict" and backend is None:
            state, label = "blocked", "Shell blocked: strict sandbox without a backend"
        elif confined:
            state, label = "sandboxed", f"Sandboxed ({backend})"
        else:
            state, label = "unsandboxed", "Not sandboxed"
        kind = "pty" if os.name == "posix" else "conpty" if conpty.available() else None
        terminals = {
            "supported": ptyterm.supported(), "kind": kind,
            # ConPTY is a terminal emulator, not a sandbox: a Windows terminal is never confined (strict refuses it)
            "confined": bool(confined and kind == "pty"),
            "detail": (
                "Terminals run in a PTY, inside the sandbox when it is active." if kind == "pty" else
                "Windows terminals use ConPTY (experimental) and are never sandboxed; `strict` refuses them." if kind == "conpty" else
                "Terminals are not available on this platform (Windows needs ConPTY: set RBIT_EXPERIMENTAL_CONPTY=1)."
            ),
        }
        return {
            "platform": sys.platform, "mode": mode, "terminals": terminals, "backend": backend, "confined": confined, "state": state, "label": label,
            "network": sandbox.network_allowed(cfg),
            "detail": (
                "Programs the agent starts run inside the sandbox backend."
                if confined else
                "`strict`: programs are refused because this machine has no sandbox backend." if state == "blocked" else
                "Programs the agent starts can reach everything you can. Set `shell_sandbox` to `auto` or `strict` "
                "(Linux with Landlock or bubblewrap, macOS sandbox-exec, Windows AppContainer)."
            ),
        }

    def _user_saved(self, rel: str, before: bytes | None, after: bytes | None) -> None:
        self.journal.record(session_id="", turn_id="", source="user", tool="editor", path=self.workspace / rel, before=before, after=after)

    @staticmethod
    def handles(path: str) -> bool:
        return path.startswith(PREFIXES)

    def dispatch(self, method: str, path: str, query: str, body: dict[str, Any] | None) -> Result:
        q = {k: v[0] for k, v in parse_qs(query, keep_blank_values=True).items()}
        body = body or {}
        try:
            return 200, self._route(method, path, q, body)
        except WorkError as exc:
            return exc.status, {"error": str(exc), "code": exc.code, **exc.extra}
        except GitError as exc:
            return exc.status, {"error": str(exc), "code": exc.code, **exc.extra}
        except ChangeError as exc:
            return exc.status, {"error": str(exc), "code": exc.code}

    def _route(self, method: str, path: str, q: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
        f, v, j = self.files, self.vcs, self.journal
        if method == "GET":
            if path == "/v1/sandbox":
                return self.sandbox_report()
            if path == "/v1/workspace/tree":
                return f.tree(q.get("path", ""))
            if path == "/v1/workspace/search":
                return f.search(q.get("q", ""), limit=_int(q.get("limit"), 100, 1, 500))
            if path == "/v1/workspace/file":
                return f.read(q.get("path"))
            if path == "/v1/changes":
                return {"changes": j.changes(q.get("session_id") or None, q.get("turn_id") or None, q.get("source") or None, _int(q.get("limit"), 200, 1, 1000)), "notes": j.notes[-20:]}
            if path.startswith("/v1/changes/"):
                return j.detail(unquote(path.rsplit("/", 1)[-1]))
            if path == "/v1/git/status":
                st = v.status()
                for item in st.get("files", []):
                    # who produced the working-tree content: the agent, the user's editor, or something external
                    item["source"] = j.source_of(item["path"]) if (item["unstaged"] or item["untracked"]) else "git"
                return st
            if path == "/v1/git/diff":
                out = v.sides(q.get("path"), q.get("staged") == "1")
                out["source"] = j.source_of(out["path"]) if q.get("staged") != "1" else "git"
                return out
        elif method == "POST":
            if path == "/v1/workspace/save":
                return f.save(body.get("path"), body.get("content"), body.get("base_sha"), create=body.get("create") is True)
            if path == "/v1/workspace/stat":
                paths = body.get("paths")
                return f.stat(paths if isinstance(paths, list) else [])
            if path == "/v1/workspace/create":
                return f.create(body.get("path"), body.get("kind"))
            if path == "/v1/workspace/rename":
                return f.rename(body.get("from"), body.get("to"))
            if path == "/v1/workspace/delete":
                return f.delete(body.get("path"), body.get("confirm"))
            if path == "/v1/changes/undo":
                ids = body.get("ids")
                if ids is not None and not (isinstance(ids, list) and all(isinstance(i, str) for i in ids)):
                    raise ChangeError("ids must be a list of change ids", 400, "bad_request")
                turn = body.get("turn_id")
                if turn is not None and not isinstance(turn, str):
                    raise ChangeError("turn_id must be a string", 400, "bad_request")
                if not ids and not turn:
                    raise ChangeError("give ids or turn_id", 400, "bad_request")
                return j.undo(ids=ids, turn_id=turn, partial=body.get("partial") is True)
            if path == "/v1/git/stage":
                return v.stage(body.get("paths"))
            if path == "/v1/git/unstage":
                return v.unstage(body.get("paths"))
            if path == "/v1/git/discard":
                return v.discard(body.get("paths"), body.get("confirm"))
            if path == "/v1/git/commit":
                return v.commit(body.get("message"))
            if path == "/v1/git/fetch":
                return v.fetch()
            if path == "/v1/git/pull":
                return v.pull()
            if path == "/v1/git/push":
                return v.push(set_upstream=body.get("set_upstream") is True)
        raise WorkError("not found", 404, "not_found", path=path)


def _int(raw: str | None, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(raw))) if raw is not None else default
    except ValueError:
        return default

"""HTTP layer of the code workspace in `rbit serve`: auth, routing, error shape, and that old routes still behave."""

from __future__ import annotations

import http.client
import json
import socket
import subprocess
import threading
import time
from argparse import Namespace
from pathlib import Path

import pytest

from rbit.cli import API_OPERATIONS, _run_serve, build_openapi_spec

TOKEN = "test-token-123"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def call(port: int, method: str, path: str, body: dict | None = None, token: str | None = TOKEN) -> tuple[int, dict]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        conn.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        return resp.status, json.loads(raw) if raw else {}
    finally:
        conn.close()


@pytest.fixture()
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[int, Path]:
    class _NoService:
        def __init__(self) -> None:
            raise RuntimeError("no user service settings in tests")

    monkeypatch.setattr("rbit.service.ServiceManager", _NoService)
    monkeypatch.setenv("RBIT_SERVER_TOKEN", TOKEN)
    root = tmp_path / "proj"
    root.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=root, check=True)
    port = _free_port()
    threading.Thread(target=lambda: _run_serve(Namespace(dir=str(root), port=port), hostname="127.0.0.1"), daemon=True).start()
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            if call(port, "GET", "/health", token=None)[0] == 200:
                return port, root
        except OSError:
            time.sleep(0.1)
    raise AssertionError("server did not start")


def test_every_new_route_requires_the_token(server: tuple[int, Path]) -> None:
    port, _ = server
    for method, path in (
        ("GET", "/v1/workspace/tree"), ("GET", "/v1/workspace/file?path=a"), ("POST", "/v1/workspace/save"),
        ("POST", "/v1/workspace/delete"), ("GET", "/v1/changes"), ("POST", "/v1/changes/undo"),
        ("GET", "/v1/git/status"), ("POST", "/v1/git/commit"), ("POST", "/v1/git/push"),
    ):
        status, _ = call(port, method, path, {} if method == "POST" else None, token=None)
        assert status == 401, (method, path)
        status, _ = call(port, method, path, {} if method == "POST" else None, token="wrong")
        assert status == 401, (method, path)


def test_files_roundtrip_over_http_with_structured_errors(server: tuple[int, Path]) -> None:
    port, root = server
    (root / "a.txt").write_text("one\n")
    st, tree = call(port, "GET", "/v1/workspace/tree")
    assert st == 200 and [e["name"] for e in tree["entries"]] == ["a.txt"]
    st, f = call(port, "GET", "/v1/workspace/file?path=a.txt")
    assert st == 200 and f["content"] == "one\n"
    st, saved = call(port, "POST", "/v1/workspace/save", {"path": "a.txt", "content": "two\n", "base_sha": f["sha"]})
    assert st == 200 and (root / "a.txt").read_text() == "two\n"
    st, conflict = call(port, "POST", "/v1/workspace/save", {"path": "a.txt", "content": "three\n", "base_sha": f["sha"]})
    assert st == 409 and conflict["code"] == "conflict" and "error" in conflict and conflict["current_sha"] == saved["sha"]
    st, bad = call(port, "GET", "/v1/workspace/file?path=../../etc/passwd")
    assert st == 403 and bad["code"] == "outside_project"
    assert call(port, "GET", "/v1/workspace/file?path=missing.txt")[0] == 404
    assert call(port, "POST", "/v1/workspace/delete", {"path": "a.txt"})[1]["code"] == "confirm_required"
    assert (root / "a.txt").exists()
    assert call(port, "POST", "/v1/workspace/delete", {"path": "a.txt", "confirm": True})[0] == 200
    assert not (root / "a.txt").exists()
    st, found = call(port, "GET", "/v1/workspace/search?q=nothing")
    assert st == 200 and found["results"] == []


def test_user_saves_are_attributed_to_the_user_in_git_status(server: tuple[int, Path]) -> None:
    port, root = server
    st, _saved = call(port, "POST", "/v1/workspace/save", {"path": "new.py", "content": "x = 1\n", "create": True})
    assert st == 200
    st, status = call(port, "GET", "/v1/git/status")
    f = next(x for x in status["files"] if x["path"] == "new.py")
    assert f["untracked"] and f["source"] == "user"
    (root / "new.py").write_text("changed outside\n")
    f = next(x for x in call(port, "GET", "/v1/git/status")[1]["files"] if x["path"] == "new.py")
    assert f["source"] == "external"
    st, diff = call(port, "GET", "/v1/git/diff?path=new.py&staged=0")
    assert st == 200 and diff["modified"]["text"] == "changed outside\n" and diff["source"] == "external"


def test_git_flow_over_http(server: tuple[int, Path]) -> None:
    port, root = server
    (root / "a.txt").write_text("hello\n")
    assert call(port, "POST", "/v1/git/stage", {"paths": ["a.txt"]})[0] == 200
    st, s = call(port, "GET", "/v1/git/status")
    assert s["files"][0]["staged"] is True and s["branch"] == "main"
    assert call(port, "POST", "/v1/git/commit", {"message": ""})[1]["code"] == "empty_message"
    st, c = call(port, "POST", "/v1/git/commit", {"message": "first"})
    assert st == 200 and c["committed"]
    (root / "a.txt").write_text("hello world\n")
    assert call(port, "POST", "/v1/git/discard", {"paths": ["a.txt"]})[1]["code"] == "confirm_required"
    assert (root / "a.txt").read_text() == "hello world\n"
    assert call(port, "POST", "/v1/git/discard", {"paths": ["a.txt"], "confirm": True})[0] == 200
    assert (root / "a.txt").read_text() == "hello\n"
    st, e = call(port, "POST", "/v1/git/push", {})
    assert st == 400 and e["code"] == "no_remote"
    assert call(port, "POST", "/v1/git/stage", {"paths": ["../x"]})[0] == 403


def test_the_renderer_cannot_smuggle_git_arguments(server: tuple[int, Path]) -> None:
    port, root = server
    (root / "a.txt").write_text("x\n")
    for payload in ({"paths": ["--force"]}, {"paths": ["a.txt", "--exec=touch pwned"]}, {"paths": "a.txt"}, {"args": ["reset", "--hard"]}):
        st, _ = call(port, "POST", "/v1/git/stage", payload)
        assert st in (400, 403)
    assert not (root / "pwned").exists()
    assert call(port, "POST", "/v1/git/reset", {"hard": True})[0] == 404  # there is no such route


def test_changes_endpoints_list_inspect_and_undo(server: tuple[int, Path]) -> None:
    port, root = server
    from rbit.changes import ChangeJournal

    (root / "a.txt").write_text("before\n")
    (root / "a.txt").write_text("after\n")
    ChangeJournal(root).record(session_id="s1", turn_id="t1", source="agent", tool="write", path=root / "a.txt", before=b"before\n", after=b"after\n")
    st, listing = call(port, "GET", "/v1/changes?session_id=s1")
    assert st == 200 and listing["changes"][0]["state"] == "applied"
    cid = listing["changes"][0]["id"]
    st, d = call(port, "GET", f"/v1/changes/{cid}")
    assert (d["before"]["text"], d["after"]["text"]) == ("before\n", "after\n")
    assert call(port, "GET", "/v1/changes/nope")[0] == 404
    (root / "a.txt").write_text("after\nuser added\n")
    st, out = call(port, "POST", "/v1/changes/undo", {"ids": [cid]})
    assert st == 200 and out["ok"] is False and out["results"][0]["status"] == "conflict"
    assert (root / "a.txt").read_text() == "after\nuser added\n"
    (root / "a.txt").write_text("after\n")
    st, out = call(port, "POST", "/v1/changes/undo", {"turn_id": "t1"})
    assert out["ok"] is True and (root / "a.txt").read_text() == "before\n"
    assert call(port, "POST", "/v1/changes/undo", {})[0] == 400


def test_old_routes_are_unchanged(server: tuple[int, Path]) -> None:
    port, root = server
    (root / "f.txt").write_text("legacy\n")
    st, fs = call(port, "GET", "/v1/fs?path=.")
    assert st == 200 and {"name": "f.txt", "type": "file"} in fs["entries"]
    st, vcs = call(port, "GET", "/v1/vcs/status")
    assert st == 200 and vcs["is_git"] is True and "f.txt" in vcs["status"]
    assert call(port, "GET", "/health", token=None)[0] == 200
    st, created = call(port, "POST", "/v1/sessions", {"title": "x"})
    assert st in (200, 201) and call(port, "GET", f"/v1/sessions/{created['id']}")[0] == 200


def test_new_operations_are_documented_and_routable() -> None:
    spec = build_openapi_spec()
    for op, (method, path) in API_OPERATIONS.items():
        if op.startswith(("workspace.", "changes.", "git.")):
            assert method.lower() in spec["paths"][path], op
    assert any(o.startswith("git.") for o in API_OPERATIONS) and any(o.startswith("changes.") for o in API_OPERATIONS)

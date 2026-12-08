"""Session archive and search endpoints of `rbit serve` (used by RBit Desktop)."""

from __future__ import annotations

import http.client
import json
import socket
import threading
import time
from argparse import Namespace
from pathlib import Path

import pytest

from rbit.cli import _run_serve


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _call(port: int, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"} if data else {}
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        return resp.status, json.loads(raw) if raw else {}
    finally:
        conn.close()


@pytest.fixture()
def port(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    class _NoService:
        def __init__(self) -> None:
            raise RuntimeError("no user service settings in tests")

    monkeypatch.setattr("rbit.service.ServiceManager", _NoService)
    monkeypatch.delenv("RBIT_SERVER_TOKEN", raising=False)
    p = _free_port()
    args = Namespace(dir=str(tmp_path), port=p)
    threading.Thread(target=lambda: _run_serve(args, hostname="127.0.0.1"), daemon=True).start()
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            if _call(p, "GET", "/health")[0] == 200:
                return p
        except OSError:
            time.sleep(0.1)
    raise AssertionError("server did not start")


def _ids(payload: dict) -> list[str]:
    return [s["id"] for s in payload["sessions"]]


def test_archive_hides_session_by_default_and_unarchive_restores_it(port: int) -> None:
    sid = _call(port, "POST", "/v1/sessions", {"title": "alpha refactor"})[1]["id"]
    keep = _call(port, "POST", "/v1/sessions", {"title": "beta"})[1]["id"]

    assert _call(port, "POST", f"/v1/sessions/{sid}/archive", {"archived": True})[1]["archived"] is True
    assert _ids(_call(port, "GET", "/v1/sessions")[1]) == [keep]  # default listing unchanged
    both = _ids(_call(port, "GET", "/v1/sessions?archived=1")[1])
    assert set(both) == {sid, keep}
    row = next(s for s in _call(port, "GET", "/v1/sessions?archived=1")[1]["sessions"] if s["id"] == sid)
    assert row["archived"] is True

    _call(port, "POST", f"/v1/sessions/{sid}/archive", {"archived": False})
    assert set(_ids(_call(port, "GET", "/v1/sessions")[1])) == {sid, keep}


def test_archive_unknown_session_is_404(port: int) -> None:
    status, body = _call(port, "POST", "/v1/sessions/nope/archive", {"archived": True})
    assert status == 404 and body["error"] == "session not found"


def test_search_ranks_by_title_and_respects_archive_flag(port: int) -> None:
    a = _call(port, "POST", "/v1/sessions", {"title": "database migration"})[1]["id"]
    _call(port, "POST", "/v1/sessions", {"title": "ui polish"})
    hits = _call(port, "GET", "/v1/sessions?q=migration")[1]["sessions"]
    assert [h["id"] for h in hits] == [a]
    _call(port, "POST", f"/v1/sessions/{a}/archive", {"archived": True})
    assert _call(port, "GET", "/v1/sessions?q=migration")[1]["sessions"] == []
    assert [h["id"] for h in _call(port, "GET", "/v1/sessions?q=migration&archived=1")[1]["sessions"]] == [a]


def test_rename_and_delete_still_work(port: int) -> None:
    sid = _call(port, "POST", "/v1/sessions", {"title": "old"})[1]["id"]
    assert _call(port, "POST", f"/v1/sessions/{sid}/rename", {"title": "new"})[1]["title"] == "new"
    assert _call(port, "DELETE", f"/v1/sessions/{sid}")[1]["deleted"] is True
    assert _call(port, "GET", f"/v1/sessions/{sid}")[0] == 404


def _turn(port: int, body: dict) -> tuple[int, list[dict]]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.request("POST", "/v1/turns", body=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        raw = resp.read().decode()
        if resp.status != 200:
            return resp.status, [json.loads(raw)]
        return resp.status, [json.loads(line) for line in raw.splitlines() if line.strip()]
    finally:
        conn.close()


@pytest.mark.parametrize("bad", ["/etc/passwd", "../secret.txt", "a/../../b", "C:\\Windows\\win.ini", "\\\\server\\share"])
def test_turn_rejects_attachments_outside_project(port: int, bad: str) -> None:
    sid = _call(port, "POST", "/v1/sessions", {"title": "t"})[1]["id"]
    status, body = _turn(port, {"prompt": "hi", "session_id": sid, "attachments": [bad]})
    assert status == 400 and "inside the project" in body[0]["error"]
    # the session is not left "busy" after a rejected request
    assert _turn(port, {"prompt": "hi", "session_id": sid})[0] == 200


def test_turn_rejects_malformed_attachments(port: int) -> None:
    assert _turn(port, {"prompt": "hi", "attachments": "a.py"})[0] == 400
    assert _turn(port, {"prompt": "hi", "attachments": [1]})[0] == 400
    assert _turn(port, {"prompt": "hi", "attachments": ["a"] * 21})[0] == 400


def test_turn_stores_valid_attachments_on_the_user_message(port: int, tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("hello", encoding="utf-8")
    sid = _call(port, "POST", "/v1/sessions", {"title": "t"})[1]["id"]
    status, events = _turn(port, {"prompt": "read it", "session_id": sid, "attachments": ["notes.txt", "@git"]})
    assert status == 200 and events[-1]["type"] == "done"
    detail = _call(port, "GET", f"/v1/sessions/{sid}")[1]
    user = next(m for m in detail["messages"] if m["role"] == "user")
    assert user["attachments"] == ["notes.txt", "git"]  # "@git" is normalised to the engine's name

"""Interactive terminals of `rbit serve`: a real PTY, confined like the agent's shell."""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from argparse import Namespace
from pathlib import Path
from typing import Any

import pytest

from rbit import ptyterm as terminal
from rbit import sandbox
from rbit.cli import _run_serve

pytestmark = pytest.mark.skipif(os.name != "posix", reason="terminals need a POSIX pty")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _call(port: int, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        data = json.dumps(body).encode() if body is not None else None
        conn.request(method, path, body=data, headers={"Content-Type": "application/json"} if data else {})
        resp = conn.getresponse()
        raw = resp.read()
        return resp.status, json.loads(raw) if raw else {}
    finally:
        conn.close()


def _stream(port: int, tid: str, since: int = 0) -> http.client.HTTPResponse:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("GET", f"/v1/terminals/{tid}/stream?from={since}")
    return conn.getresponse()


def _collect(resp: http.client.HTTPResponse, needle: bytes, timeout: float = 8.0) -> tuple[bytes, int]:
    """Reads stream events until `needle` appears; returns (all output, last offset)."""
    out, offset, end = b"", 0, time.time() + timeout
    while time.time() < end:
        line = resp.readline()
        if not line:
            break
        ev = json.loads(line)
        if ev["type"] == "output":
            out += base64.b64decode(ev["data"])
            offset = ev["offset"]
            if needle in out:
                return out, offset
        elif ev["type"] == "exit":
            break
    raise AssertionError(f"{needle!r} not seen in {out!r}")


def _send(port: int, tid: str, text: str) -> None:
    assert _call(port, "POST", f"/v1/terminals/{tid}/input", {"data": text})[0] == 200


@pytest.fixture()
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setenv("RBIT_SERVER_TOKEN", "")  # (also proves a set token would not leak: see test below)
    monkeypatch.setenv("RBIT_SHELL_SANDBOX", "off")
    return tmp_path


@pytest.fixture()
def port(ws: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    class _NoService:
        def __init__(self) -> None:
            raise RuntimeError("no user service settings in tests")

    monkeypatch.setattr("rbit.service.ServiceManager", _NoService)
    monkeypatch.delenv("RBIT_SERVER_TOKEN", raising=False)
    p = _free_port()
    threading.Thread(target=lambda: _run_serve(Namespace(dir=str(ws), port=p), hostname="127.0.0.1"), daemon=True).start()
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            if _call(p, "GET", "/health")[0] == 200:
                return p
        except OSError:
            time.sleep(0.1)
    raise AssertionError("server did not start")


def test_create_type_and_read_output(port: int, ws: Path) -> None:
    status, info = _call(port, "POST", "/v1/terminals", {"cols": 100, "rows": 30})
    assert status == 201 and info["running"] and info["cols"] == 100 and info["rows"] == 30
    assert info["cwd"] == str(ws)
    resp = _stream(port, info["id"])
    _send(port, info["id"], "echo hello-$((20+22))\n")
    out, _ = _collect(resp, b"hello-42\r\n")
    assert b"hello-42" in out
    assert _call(port, "DELETE", f"/v1/terminals/{info['id']}")[0] == 200
    assert _call(port, "GET", "/v1/terminals")[1]["terminals"] == []


def test_it_is_a_real_tty_with_the_requested_size_and_resize(port: int) -> None:
    _, info = _call(port, "POST", "/v1/terminals", {"cols": 90, "rows": 25})
    resp = _stream(port, info["id"])
    _send(port, info["id"], "test -t 0 && echo tty-yes; stty size\n")
    out, _ = _collect(resp, b"25 90")
    assert b"tty-yes" in out
    assert _call(port, "POST", f"/v1/terminals/{info['id']}/resize", {"cols": 120, "rows": 40})[0] == 200
    _send(port, info["id"], "stty size\n")
    _collect(resp, b"40 120")
    _call(port, "DELETE", f"/v1/terminals/{info['id']}")


def test_reconnect_replays_scrollback_from_an_offset(port: int) -> None:
    _, info = _call(port, "POST", "/v1/terminals")
    first = _stream(port, info["id"])
    _send(port, info["id"], "echo one-$((0+1))\n")  # (the typed line is echoed too: the sum tells output from echo)
    _, offset = _collect(first, b"one-1\r\n")
    first.close()
    _send(port, info["id"], "echo two-$((1+1))\n")
    resumed, _ = _collect(_stream(port, info["id"], since=offset), b"two-2\r\n")
    assert b"one-1" not in resumed  # resumed after `offset`: nothing is repeated
    replay, _ = _collect(_stream(port, info["id"], since=0), b"two-2\r\n")
    assert b"one-1" in replay  # from 0 the whole scrollback comes back
    _call(port, "DELETE", f"/v1/terminals/{info['id']}")


def test_exit_is_reported_with_the_code(port: int) -> None:
    _, info = _call(port, "POST", "/v1/terminals")
    resp = _stream(port, info["id"])
    _send(port, info["id"], "exit 7\n")
    end = time.time() + 8
    while time.time() < end:
        ev = json.loads(resp.readline())
        if ev["type"] == "exit":
            assert ev["code"] == 7
            break
    else:
        raise AssertionError("no exit event")
    assert _call(port, "POST", f"/v1/terminals/{info['id']}/input", {"data": "x"})[0] == 409
    _call(port, "DELETE", f"/v1/terminals/{info['id']}")


def test_the_server_token_is_not_inherited_by_the_shell(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RBIT_SERVER_TOKEN", "super-secret-token")
    mgr = terminal.TerminalManager(ws)
    term = mgr.create({"shell_sandbox": "off"})
    try:
        term.write(b"echo token=[$RBIT_SERVER_TOKEN]$((1+1))\n")
        data, off = b"", 0
        end = time.time() + 5
        while b"token=[]2" not in data and time.time() < end:
            chunk, off, _ = term.read(off, 1.0)
            data += chunk
        assert b"token=[]2" in data and b"super-secret" not in data
    finally:
        mgr.close_all()


def test_cwd_must_stay_inside_the_project(port: int, ws: Path) -> None:
    (ws / "sub").mkdir()
    assert _call(port, "POST", "/v1/terminals", {"cwd": "sub"})[1]["cwd"] == str(ws / "sub")
    assert _call(port, "POST", "/v1/terminals", {"cwd": ".."})[0] == 400
    assert _call(port, "POST", "/v1/terminals", {"cwd": "missing"})[0] == 400
    for t in _call(port, "GET", "/v1/terminals")[1]["terminals"]:
        _call(port, "DELETE", f"/v1/terminals/{t['id']}")


def test_limits_and_unknown_ids(port: int) -> None:
    assert _call(port, "DELETE", "/v1/terminals/nope")[0] == 404
    assert _call(port, "POST", "/v1/terminals/nope/input", {"data": "x"})[0] == 404
    assert _call(port, "GET", "/v1/terminals/nope/stream")[0] == 404
    ids = []
    for _ in range(terminal.MAX_TERMINALS):
        status, info = _call(port, "POST", "/v1/terminals")
        assert status == 201
        ids.append(info["id"])
    assert _call(port, "POST", "/v1/terminals")[0] == 429
    for tid in ids:
        _call(port, "DELETE", f"/v1/terminals/{tid}")


def test_reports_when_it_is_not_sandboxed(port: int) -> None:
    _, info = _call(port, "POST", "/v1/terminals")
    assert info["sandboxed"] is False and info["backend"] is None
    _call(port, "DELETE", f"/v1/terminals/{info['id']}")


def test_strict_without_a_backend_refuses_to_start(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sandbox, "backend", lambda: None)
    mgr = terminal.TerminalManager(ws)
    with pytest.raises(terminal.TerminalError) as exc:
        mgr.create({"shell_sandbox": "strict"})
    assert exc.value.status == 403
    assert mgr.list() == []


def test_with_a_sandbox_the_shell_is_started_through_it(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The wrapper decides what the shell can touch: the terminal must start *its* command line and *its* env."""
    seen: dict[str, Any] = {}

    def fake_wrap(argv: list[str], policy: Any, tool: str | None = None) -> list[str]:
        seen["argv"], seen["workspace"] = argv, policy.workspace
        return ["/usr/bin/env", "SANDBOX_MARK=1", *argv]

    monkeypatch.setattr(sandbox, "backend", lambda: "fake")
    monkeypatch.setattr(sandbox, "wrap_argv", fake_wrap)
    monkeypatch.setenv("SOME_PRIVATE_KEY", "leak-me")
    mgr = terminal.TerminalManager(ws)
    term = mgr.create({"shell_sandbox": "standard"})
    try:
        assert term.sandboxed and term.backend == "fake"
        assert seen["argv"][-1] == "-i" and seen["workspace"] == ws
        term.write(b"echo mark=[$SANDBOX_MARK] key=[$SOME_PRIVATE_KEY] end$((1+1))\n")
        data, off = b"", 0
        end = time.time() + 5
        while b"] end2\r\n" not in data and time.time() < end:
            chunk, off, _ = term.read(off, 1.0)
            data += chunk
        assert b"mark=[1] key=[] end2" in data  # ran through the wrapper
        assert b"leak-me" not in data  # got the sandbox's env allowlist, not ours
    finally:
        mgr.close_all()


def test_a_wrapper_that_cannot_wrap_never_runs_the_shell_bare(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sandbox, "backend", lambda: "fake")
    monkeypatch.setattr(sandbox, "wrap_argv", lambda *a, **k: None)
    with pytest.raises(terminal.TerminalError) as exc:
        terminal.TerminalManager(ws).create({"shell_sandbox": "standard"})
    assert exc.value.status == 403


def test_close_all_leaves_no_shell_behind(ws: Path) -> None:
    mgr = terminal.TerminalManager(ws)
    term = mgr.create({"shell_sandbox": "off"})
    pid = term._proc.pid
    mgr.close_all()
    deadline = time.time() + 5
    while time.time() < deadline:
        if subprocess.run(["kill", "-0", str(pid)], check=False, capture_output=True).returncode != 0:
            return
        time.sleep(0.1)
    raise AssertionError(f"shell {pid} still alive")


def test_windows_is_reported_as_unsupported_not_faked(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(terminal, "supported", lambda: False)
    with pytest.raises(terminal.TerminalError) as exc:
        terminal.Terminal(ws, {}, 80, 24)
    assert exc.value.status == 501 and "ConPTY" in str(exc.value)


def test_stopping_the_server_with_sigterm_closes_the_shells(tmp_path: Path) -> None:
    """The desktop app stops its server with SIGTERM: no shell may outlive it."""
    import signal as _signal

    port = _free_port()
    env = {**os.environ, "SHELL": "/bin/sh", "RBIT_SHELL_SANDBOX": "off"}
    env.pop("RBIT_SERVER_TOKEN", None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "rbit", "serve", "--port", str(port), "-d", str(tmp_path)],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                if _call(port, "GET", "/health")[0] == 200:
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise AssertionError("server did not start")
        _, info = _call(port, "POST", "/v1/terminals")
        resp = _stream(port, info["id"])
        _send(port, info["id"], "echo pid-$$-end\n")  # (the typed line is echoed with a literal $$; only the output has digits)
        seen, match = b"", None
        end_at = time.time() + 8
        while match is None and time.time() < end_at:
            ev = json.loads(resp.readline())
            if ev["type"] == "output":
                seen += base64.b64decode(ev["data"])
                match = re.search(rb"pid-(\d+)-end", seen)
        assert match, seen
        pid = int(match.group(1))
        assert subprocess.run(["kill", "-0", str(pid)], check=False, capture_output=True).returncode == 0
        proc.send_signal(_signal.SIGTERM)
        proc.wait(timeout=10)
        end = time.time() + 5
        while time.time() < end and subprocess.run(["kill", "-0", str(pid)], check=False, capture_output=True).returncode == 0:
            time.sleep(0.1)
        assert subprocess.run(["kill", "-0", str(pid)], check=False, capture_output=True).returncode != 0, "shell survived the server"
    finally:
        if proc.poll() is None:
            proc.kill()


# --- Phase 7: lifecycle -------------------------------------------------------------------------


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # a zombie is not running either
        return Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0] != "Z"
    except OSError:
        return True


def _read_all(term: object, seconds: float) -> str:
    out, since, end = b"", 0, time.time() + seconds
    while time.time() < end:
        data, since, code = term.read(since, 0.2)  # type: ignore[attr-defined]
        out += data
        if code is not None and not data:
            break
    return out.decode(errors="replace")


def test_a_program_left_running_by_the_shell_does_not_outlive_it_and_the_exit_is_reported(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(terminal, "GROUP_GRACE_SECONDS", 1.0)
    mgr = terminal.TerminalManager(ws)
    term = mgr.create({"shell_sandbox": "off"})
    term.write(b"sleep 300 & echo CHILD=$!\n")
    deadline, child = time.time() + 10, 0
    buf, since = "", 0
    while time.time() < deadline and not child:
        data, since, _ = term.read(since, 0.2)
        buf += data.decode(errors="replace")
        m = __import__("re").search(r"CHILD=(\d+)", buf.replace("echo CHILD=$!", ""))
        child = int(m.group(1)) if m else 0
    assert child and _alive(child)
    term.write(b"exit 3\n")
    deadline = time.time() + 10
    while time.time() < deadline and term.exit_code is None:
        time.sleep(0.1)
    # without the fix the pty stays open because `sleep` holds it, so the exit was never reported
    assert term.exit_code == 3
    deadline = time.time() + 8
    while time.time() < deadline and _alive(child):
        time.sleep(0.1)
    assert not _alive(child), "the background program was left behind (orphan)"
    mgr.close_all()


def test_closing_a_terminal_kills_what_ignores_sighup(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(terminal, "GROUP_GRACE_SECONDS", 1.0)
    mgr = terminal.TerminalManager(ws)
    term = mgr.create({"shell_sandbox": "off"})
    term.write(b"(trap '' HUP; exec sleep 300) & echo CHILD=$!\n")
    buf, since, child, end = "", 0, 0, time.time() + 10
    while time.time() < end and not child:
        data, since, _ = term.read(since, 0.2)
        buf += data.decode(errors="replace")
        m = __import__("re").search(r"CHILD=(\d+)", buf.replace("echo CHILD=$!", ""))
        child = int(m.group(1)) if m else 0
    assert child and _alive(child)
    assert mgr.close(term.id)
    deadline = time.time() + 8
    while time.time() < deadline and _alive(child):
        time.sleep(0.1)
    assert not _alive(child)


def test_repeated_open_close_cycles_leave_nothing_behind(ws: Path) -> None:
    mgr = terminal.TerminalManager(ws)
    pids = []
    for _ in range(12):
        t = mgr.create({"shell_sandbox": "off"})
        pids.append(t._proc.pid)
        assert mgr.close(t.id)
    end = time.time() + 8
    while time.time() < end and any(_alive(p) for p in pids):
        time.sleep(0.1)
    assert not any(_alive(p) for p in pids)
    assert mgr.list() == []


def test_the_rbit_api_key_is_not_inherited_by_the_shell(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RBIT_API_KEY", "sk-must-not-leak")
    monkeypatch.setenv("RBIT_SERVER_TOKEN", "tok-must-not-leak")
    monkeypatch.setenv("MY_OWN_SETTING", "kept")
    mgr = terminal.TerminalManager(ws)
    term = mgr.create({"shell_sandbox": "off"})
    term.write(b"echo A=${RBIT_API_KEY:-none} T=${RBIT_SERVER_TOKEN:-none} M=$MY_OWN_SETTING\n")
    out = _read_all(term, 4)
    mgr.close_all()
    assert "A=none T=none M=kept" in out


@pytest.mark.skipif(sandbox.backend() != "bwrap", reason="needs the bubblewrap backend (its --die-with-parent is thread-bound)")
def test_a_sandboxed_terminal_survives_the_request_thread_that_created_it(ws: Path) -> None:
    """Regression: `bwrap --die-with-parent` kills its program when the *thread* that started it ends. The server creates
    terminals in short-lived request threads, so sandboxed terminals died a few seconds after being opened."""
    mgr = terminal.TerminalManager(ws)
    box: list[object] = []
    def request() -> None:
        box.append(mgr.create({"shell_sandbox": "auto"}))
        time.sleep(1.0)  # a keep-alive connection: the handler thread lives on for a while, then ends

    t = threading.Thread(target=request)
    t.start()
    t.join()  # the creating thread is gone, like a finished HTTP request
    term = box[0]
    time.sleep(2.0)
    assert term.exit_code is None, f"the shell died with {term.exit_code} when the request thread ended"  # type: ignore[attr-defined]
    term.write(b"echo still-alive-$((40+2))\n")  # type: ignore[attr-defined]
    assert "still-alive-42" in _read_all(term, 5)
    mgr.close_all()


def test_the_shells_job_control_noise_inside_a_sandbox_is_not_shown(ws: Path) -> None:
    if sandbox.backend() is None:
        pytest.skip("needs a sandbox backend (the message only appears inside one)")
    mgr = terminal.TerminalManager(ws)
    term = mgr.create({"shell_sandbox": "auto"})
    try:
        term.write(b"echo ready-$((1+1))\n")
        out = _read_all(term, 3)
        assert "ready-2" in out
        assert "cannot set terminal process group" not in out and "no job control" not in out
    finally:
        mgr.close_all()


def test_only_the_known_startup_lines_are_removed() -> None:
    noisy = b"bash: cannot set terminal process group (1): Inappropriate ioctl for device\r\nbash: no job control in this shell\r\nuser$ "
    assert terminal._STARTUP_NOISE.sub(b"", noisy) == b"user$ "
    other = b"bash: cd: nowhere: No such file or directory\r\n"
    assert terminal._STARTUP_NOISE.sub(b"", other) == other

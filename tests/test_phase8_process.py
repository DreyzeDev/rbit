"""Phase 8: what happens to programs when the thing that started the server disappears."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from rbit import cli

POSIX = os.name == "posix"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _call(port: int, method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, data=json.dumps(body or {}).encode() if method == "POST" else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status, json.loads(resp.read() or b"{}")


def _alive(pid: int) -> bool:
    return cli._process_alive(pid)


def test_process_alive_tells_a_running_process_from_a_gone_one() -> None:
    assert cli._process_alive(os.getpid())
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert not cli._process_alive(child.pid)
    assert not cli._process_alive(0) and not cli._process_alive(-5)


def test_a_bad_parent_pid_is_ignored_and_never_watches_itself() -> None:
    for raw in (None, "", "abc", "0", "-3", str(os.getpid())):
        cli._watch_parent(raw)  # must neither raise nor start a thread that interrupts this very process


@pytest.mark.skipif(not POSIX, reason="the shells and the process checks are POSIX; Windows is covered by the windows CI job")
def test_the_server_stops_and_takes_its_terminals_with_it_when_its_parent_dies(tmp_path: Path) -> None:
    """The desktop app can crash or be killed with -9: it cannot clean up, so the core must notice and do it."""
    parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    port = _free_port()
    env = {**os.environ, "SHELL": "/bin/sh", "RBIT_SHELL_SANDBOX": "off", "RBIT_PARENT_PID": str(parent.pid)}
    env.pop("RBIT_SERVER_TOKEN", None)
    server = subprocess.Popen([sys.executable, "-m", "rbit", "serve", "--port", str(port), "-d", str(tmp_path)],
                              env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                if _call(port, "GET", "/health")[0] == 200:
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise AssertionError("server did not start")
        _, info = _call(port, "POST", "/v1/terminals")
        pidfile = tmp_path / "shell.pid"
        _call(port, "POST", f"/v1/terminals/{info['id']}/input", {"data": f"echo $$ > {pidfile}; sleep 600 &\n"})
        end = time.time() + 10
        while not pidfile.exists() and time.time() < end:
            time.sleep(0.1)
        shell_pid = int(pidfile.read_text().strip())
        assert _alive(shell_pid) and server.poll() is None
        parent.kill()  # the app is gone: no cleanup ran
        parent.wait()
        server.wait(timeout=20)  # the watchdog polls every 2 s
        end = time.time() + 10
        while _alive(shell_pid) and time.time() < end:
            time.sleep(0.1)
        assert not _alive(shell_pid), "the terminal's shell outlived the server that outlived its parent"
    finally:
        for p in (server, parent):
            if p.poll() is None:
                p.kill()




def test_the_capability_report_says_what_terminals_can_do_on_this_platform(tmp_path: Path) -> None:
    from rbit.workapi import WorkspaceApi

    report = WorkspaceApi(tmp_path, lambda: {"shell_sandbox": "off"}).sandbox_report()["terminals"]
    assert report["supported"] == (os.name == "posix")
    assert report["kind"] == ("pty" if os.name == "posix" else None)
    assert report["confined"] is False  # sandbox off: a terminal is never reported as confined
    assert report["detail"]

"""Windows terminals (ConPTY).

The first group is pure logic and runs everywhere. The second group needs a real Windows 10 1809+ and is skipped
elsewhere with that reason: it is what the `windows` CI job runs, and until that job has passed ConPTY stays opt-in
(`RBIT_EXPERIMENTAL_CONPTY=1`).
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from rbit import conpty, ptyterm

WINDOWS = sys.platform == "win32"
needs_windows = pytest.mark.skipif(not WINDOWS, reason="needs a real Windows 10 1809+ (the `windows` CI job runs these)")


# ------------------------------------------------------------------ logic that runs on every platform


@pytest.mark.parametrize(
    ("arg", "expected"),
    [
        ("plain", "plain"),
        ("with space", '"with space"'),
        ("", '""'),
        ('say "hi"', '"say \\"hi\\""'),
        ("C:\\dir with space\\", '"C:\\dir with space\\\\"'),
        ("a\\\\b", "a\\\\b"),
    ],
)
def test_arguments_are_quoted_by_the_windows_rules(arg: str, expected: str) -> None:
    assert conpty.quote_arg(arg) == expected


def test_environment_block_is_sorted_nul_separated_and_drops_bad_entries() -> None:
    block = conpty._env_block({"b": "2", "A": "1", "bad=name": "x", "": "x", "nul": "a\0b"})
    text = block[:]
    assert text.startswith("A=1\0b=2\0") and text.endswith("\0\0") and "bad" not in text and "nul=" not in text


def test_strict_refuses_a_windows_terminal_because_conpty_is_not_a_sandbox() -> None:
    with pytest.raises(ptyterm.TerminalError) as err:
        ptyterm.windows_policy({"shell_sandbox": "strict"})
    assert err.value.status == 403 and "not a sandbox" in str(err.value)
    for cfg in ({}, {"shell_sandbox": "off"}, {"shell_sandbox": "auto"}):
        ptyterm.windows_policy(cfg)  # runs, labelled "not sandboxed" by the terminal itself


@pytest.mark.skipif(WINDOWS, reason="the opt-in check is only meaningful off Windows")
def test_conpty_is_never_available_off_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RBIT_EXPERIMENTAL_CONPTY", "1")
    assert conpty.available() is False
    assert ptyterm.supported() == (os.name == "posix")


def test_conpty_is_opt_in_even_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RBIT_EXPERIMENTAL_CONPTY", raising=False)
    assert conpty.available() is False


# ------------------------------------------------------------------ real Windows only


@pytest.fixture
def windows_terminal(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RBIT_EXPERIMENTAL_CONPTY", "1")
    monkeypatch.setenv("RBIT_API_KEY", "must-not-reach-the-shell")
    if not conpty.available():
        pytest.skip("this Windows has no pseudo-console API")
    return ptyterm


def _read_until(term, needle: bytes, seconds: float = 20) -> bytes:
    out, offset, deadline = b"", 0, time.monotonic() + seconds
    while time.monotonic() < deadline and needle not in out:
        data, offset, code = term.read(offset, 0.5)
        out += data
        if code is not None and not data:
            break
    return out


@needs_windows
def test_windows_terminal_runs_a_command_and_reports_exit_code(windows_terminal, tmp_path: Path) -> None:
    mgr = windows_terminal.TerminalManager(tmp_path)
    term = mgr.create({"shell_sandbox": "auto"})
    try:
        assert term.info()["sandboxed"] is False and term.info()["backend"] is None
        term.write(b"echo rbit-conpty-ok\r\n")
        assert b"rbit-conpty-ok" in _read_until(term, b"rbit-conpty-ok")
        term.write(b"exit 7\r\n")
        deadline = time.monotonic() + 20
        while term.exit_code is None and time.monotonic() < deadline:
            time.sleep(0.1)
        assert term.exit_code == 7
    finally:
        mgr.close_all()


@needs_windows
def test_windows_terminal_does_not_inherit_rbit_secrets(windows_terminal, tmp_path: Path) -> None:
    mgr = windows_terminal.TerminalManager(tmp_path)
    term = mgr.create({})
    try:
        term.write(b"echo KEY=[%RBIT_API_KEY%]\r\n")
        assert b"KEY=[%RBIT_API_KEY%]" in _read_until(term, b"KEY=[%RBIT_API_KEY%]")
    finally:
        mgr.close_all()


@needs_windows
def test_windows_terminal_resizes(windows_terminal, tmp_path: Path) -> None:
    mgr = windows_terminal.TerminalManager(tmp_path)
    term = mgr.create({}, cols=80, rows=24)
    try:
        term.resize(120, 40)
        term.write(b"mode con\r\n")
        out = _read_until(term, b"120")
        assert b"120" in out and b"40" in out
    finally:
        mgr.close_all()


@needs_windows
def test_closing_a_windows_terminal_ends_the_whole_process_tree(windows_terminal, tmp_path: Path) -> None:
    marker = tmp_path / "child.pid"
    mgr = windows_terminal.TerminalManager(tmp_path)
    term = mgr.create({})
    try:
        term.write(f'start /b powershell -NoProfile -Command "$pid | Set-Content {marker}; Start-Sleep 300"\r\n'.encode())
        deadline = time.monotonic() + 30
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.2)
        pid = int(marker.read_text().strip())
    finally:
        mgr.close_all()
    deadline = time.monotonic() + 15
    alive = True
    while alive and time.monotonic() < deadline:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True, check=False).stdout
        alive = str(pid) in out
        time.sleep(0.3)
    assert not alive, "a program started in the terminal survived its close"


@needs_windows
def test_several_windows_terminals_are_independent(windows_terminal, tmp_path: Path) -> None:
    mgr = windows_terminal.TerminalManager(tmp_path)
    a, b = mgr.create({}), mgr.create({})
    try:
        assert a.id != b.id
        a.write(b"echo only-in-a\r\n")
        b.write(b"echo only-in-b\r\n")
        out_a, out_b = _read_until(a, b"only-in-a"), _read_until(b, b"only-in-b")
        assert b"only-in-a" in out_a and b"only-in-b" not in out_a
        assert b"only-in-b" in out_b and b"only-in-a" not in out_b
    finally:
        mgr.close_all()


@needs_windows
def test_strict_starts_no_windows_terminal(windows_terminal, tmp_path: Path) -> None:
    mgr = windows_terminal.TerminalManager(tmp_path)
    with pytest.raises(windows_terminal.TerminalError) as err:
        mgr.create({"shell_sandbox": "strict"})
    assert err.value.status == 403 and not mgr.list()

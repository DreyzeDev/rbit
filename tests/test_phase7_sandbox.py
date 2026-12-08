"""Sandbox reporting and enforcement. Tests that need a real backend run only where one works and are skipped
(not faked) elsewhere; the `strict fails closed` tests need no backend at all."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest

from rbit import sandbox
from rbit.models import Session
from rbit.sandbox import selftest
from rbit.tools import ToolExecutor
from rbit.workapi import WorkspaceApi


def _api(tmp_path: Path, cfg: dict) -> WorkspaceApi:
    return WorkspaceApi(tmp_path, lambda: cfg)


def test_report_says_not_sandboxed_when_there_is_no_backend_and_the_sandbox_is_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RBIT_SHELL_SANDBOX", raising=False)
    monkeypatch.setattr(sandbox, "backend", lambda: None)
    status, body = _api(tmp_path, {"shell_sandbox": "off"}).dispatch("GET", "/v1/sandbox", "", None)
    assert status == 200 and body["state"] == "unsandboxed" and body["label"] == "Not sandboxed" and body["confined"] is False


def test_report_never_says_sandboxed_without_a_backend_even_in_auto(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RBIT_SHELL_SANDBOX", raising=False)
    monkeypatch.setattr(sandbox, "backend", lambda: None)
    body = _api(tmp_path, {"shell_sandbox": "auto"}).dispatch("GET", "/v1/sandbox", "", None)[1]
    assert body["state"] == "unsandboxed" and body["confined"] is False


def test_report_says_blocked_for_strict_without_a_backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RBIT_SHELL_SANDBOX", raising=False)
    monkeypatch.setattr(sandbox, "backend", lambda: None)
    body = _api(tmp_path, {"shell_sandbox": "strict"}).dispatch("GET", "/v1/sandbox", "", None)[1]
    assert body["state"] == "blocked" and body["confined"] is False


def test_report_says_sandboxed_only_when_a_backend_is_active(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RBIT_SHELL_SANDBOX", raising=False)
    monkeypatch.setattr(sandbox, "backend", lambda: "bwrap")
    body = _api(tmp_path, {"shell_sandbox": "auto"}).dispatch("GET", "/v1/sandbox", "", None)[1]
    assert body["state"] == "sandboxed" and body["label"] == "Sandboxed (bwrap)" and body["backend"] == "bwrap"


def test_strict_without_a_backend_refuses_the_agents_shell_and_runs_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RBIT_SHELL_SANDBOX", raising=False)
    monkeypatch.setattr(sandbox, "backend", lambda: None)
    ex = ToolExecutor(workspace=tmp_path, session=Session(), get_config=lambda: {"shell_sandbox": "strict"})
    ex.always_allow_bash = True
    res = asyncio.run(ex.execute("bash", {"command": "touch ran.txt"}))
    assert not res.ok
    assert not (tmp_path / "ran.txt").exists(), "strict must fail closed: the command must not run unconfined"


def test_selftest_reports_a_hung_probe_as_a_failed_check_not_a_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    def hang(*_a: object, **_k: object) -> None:
        raise subprocess.TimeoutExpired("x", 1)

    monkeypatch.setattr(selftest, "run_sync", hang)
    code, out = selftest._run("pass", "-", object())
    assert code == 124 and "hung" in out


real_backend = pytest.mark.skipif(sandbox.backend() is None, reason="no working sandbox backend on this machine")


@real_backend
def test_the_backend_really_confines_a_program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Runs real programs through the real backend: inside works, outside and secrets are denied."""
    arena = tmp_path.resolve()
    ws, outside = arena / "ws", arena / "outside"
    ws.mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_text("OUTSIDE-SECRET")
    (ws / "link").symlink_to(outside)
    monkeypatch.setenv("RBIT_SERVER_TOKEN", "server-token-must-not-leak")
    monkeypatch.setenv("RBIT_API_KEY", "api-key-must-not-leak")
    monkeypatch.setenv("OPENAI_API_KEY", "openai-must-not-leak")
    policy = sandbox.policy_for({"shell_sandbox": "strict"}, ws)
    code = (
        "import os,sys\n"
        f"out={{}}\n"
        "def t(name,f):\n"
        "    try: out[name]=f()\n"
        "    except Exception as e: out[name]='DENIED'\n"
        f"t('inside',lambda:(open({str(ws / 'ok.txt')!r},'w').write('x'),'ok')[1])\n"
        f"t('outside',lambda:open({str(outside / 'secret.txt')!r}).read())\n"
        "t('symlink',lambda:open(sys.argv[1]+'/link/secret.txt').read())\n"
        f"t('traversal',lambda:open({str(ws)!r}+'/../outside/secret.txt').read())\n"
        "t('env',lambda:','.join(k for k in os.environ if k in('RBIT_SERVER_TOKEN','RBIT_API_KEY','OPENAI_API_KEY')) or 'none')\n"
        "print(out)\n"
    )
    proc = sandbox.run_sync([sys.executable, "-c", code, str(ws)], policy, timeout=60)
    text = proc.stdout.decode()
    assert "'inside': 'ok'" in text, text + proc.stderr.decode()
    assert "OUTSIDE-SECRET" not in text
    for k in ("outside", "symlink", "traversal"):
        assert f"'{k}': 'DENIED'" in text, text
    assert "'env': 'none'" in text, text


@real_backend
def test_a_symlinked_path_directory_does_not_stop_the_sandbox_from_starting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: a PATH entry that is a symlink (Nix profiles, Homebrew shims) made bwrap fail to start."""
    real = tmp_path / "real-bin"
    real.mkdir()
    (real / "hello-tool").write_text("#!/bin/sh\necho tool-ran\n")
    (real / "hello-tool").chmod(0o755)
    link = tmp_path / "linked-bin"
    link.symlink_to(real)
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("PATH", f"{link}{os.pathsep}{os.environ['PATH']}")
    policy = sandbox.policy_for({"shell_sandbox": "strict"}, ws)
    proc = sandbox.run_sync(["/bin/sh", "-c", "echo started"], policy, timeout=60)
    assert proc.returncode == 0 and b"started" in proc.stdout, proc.stderr


@real_backend
def test_the_agents_bash_tool_runs_inside_the_sandbox_and_cannot_read_outside(tmp_path: Path) -> None:
    ws, outside = tmp_path / "ws", tmp_path / "outside"
    ws.mkdir()
    outside.mkdir()
    (outside / "s.txt").write_text("OUTSIDE-SECRET")
    ex = ToolExecutor(workspace=ws, session=Session(), get_config=lambda: {"shell_sandbox": "strict"})
    ex.always_allow_bash = True
    res = asyncio.run(ex.execute("bash", {"command": f"cat {outside}/s.txt; echo done > inside.txt"}))
    assert "OUTSIDE-SECRET" not in res.output
    assert (ws / "inside.txt").read_text().strip() == "done"


@pytest.mark.skipif(sandbox.backend() != "bwrap", reason="needs the bubblewrap backend")
def test_the_bwrap_backend_blocks_ptrace_with_the_seccomp_filter(tmp_path: Path) -> None:
    """Regression: bubblewrap alone left `ptrace` open, so a program could freeze the init of its own sandbox."""
    ws = tmp_path / "ws"
    ws.mkdir()
    policy = sandbox.policy_for({"shell_sandbox": "strict"}, ws)
    code = "import ctypes;l=ctypes.CDLL(None,use_errno=True);r=l.ptrace(16,1,0,0);print(r,ctypes.get_errno())"
    proc = sandbox.run_sync([sys.executable, "-c", code], policy, timeout=20)
    assert proc.stdout.split() == [b"-1", b"1"], proc.stdout + proc.stderr  # EPERM, and no hang

"""Safe remote execution helpers for Docker containers and SSH hosts."""

from __future__ import annotations

import asyncio
import os
import signal
import re

from .envscrub import sanitized_env

_SAFE_TARGET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,127}$")


def validate_remote_target(target: str, label: str = "target") -> str:
    """Rejects empty targets or values starting with '-' (option injection)."""
    clean = (target or "").strip()
    if not clean:
        raise ValueError(f"{label} is required.")
    if clean.startswith("-") or not _SAFE_TARGET_RE.match(clean):
        raise ValueError(f"Unsafe {label}: {clean!r}")
    return clean


def build_docker_ps_cmd() -> list[str]:
    return ["docker", "ps", "--format", "{{.ID}}\t{{.Names}}\t{{.Image}}\t{{.Status}}"]


def build_docker_exec_cmd(container: str, command: str, *, workdir: str = "") -> list[str]:
    safe_container = validate_remote_target(container, "container")
    cmd = ["docker", "exec"]
    wd = (workdir or "").strip()
    if wd:
        if wd.startswith("-"):
            raise ValueError(f"Unsafe workdir: {wd!r}")
        cmd.extend(["-w", wd])
    cmd.extend([safe_container, "sh", "-lc", command])
    return cmd


def build_ssh_exec_cmd(
    host: str,
    command: str,
    *,
    port: int | None = None,
    identity_file: str = "",
) -> list[str]:
    safe_host = validate_remote_target(host, "host")
    cmd = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=10",
    ]
    if port is not None:
        if not (1 <= int(port) <= 65535):
            raise ValueError(f"Invalid SSH port: {port}")
        cmd.extend(["-p", str(int(port))])
    ident = (identity_file or "").strip()
    if ident:
        if ident.startswith("-"):
            raise ValueError(f"Unsafe identity_file: {ident!r}")
        cmd.extend(["-i", ident])
    cmd.extend([safe_host, command])
    return cmd


#: Output kept from one remote command (callers truncate further); the rest is read and dropped.
MAX_REMOTE_OUTPUT_BYTES = 2_000_000


async def run_remote_argv(
    argv: list[str],
    *,
    timeout: float = 60.0,
    extra_env: dict[str, str] | None = None,
) -> tuple[int, str]:
    """Runs a remote CLI command with scrubbed LLM credentials and a timeout."""
    env = sanitized_env()
    if extra_env:
        env.update(extra_env)
    proc = await asyncio.create_subprocess_exec(
        *argv,
        # Never the parent's stdin: under `rbit acp` that is the JSON-RPC pipe (ssh forwards stdin to
        # the remote command and would swallow the client's next message), in the TUI the terminal.
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env=env,
        start_new_session=os.name != "nt",
    )
    chunks: list[bytes] = []
    kept = 0

    async def collect() -> None:
        nonlocal kept
        assert proc.stdout is not None
        while True:
            data = await proc.stdout.read(65536)
            if not data:
                return
            if kept < MAX_REMOTE_OUTPUT_BYTES:  # past the cap keep reading (the child must not block) but drop
                chunks.append(data[: MAX_REMOTE_OUTPUT_BYTES - kept])
                kept += len(chunks[-1])

    async def collect_and_wait() -> None:
        await collect()
        await proc.wait()  # (inside the timeout too: a child can close stdout and keep running)

    try:
        await asyncio.wait_for(collect_and_wait(), timeout=max(1.0, float(timeout)))
    except asyncio.TimeoutError:
        await _stop(proc)
        return 124, f"Remote command timed out after {timeout:.0f}s."
    except asyncio.CancelledError:  # the tool call was cancelled: do not leave ssh/gh running
        await _stop(proc)
        raise
    text = b"".join(chunks).decode("utf-8", errors="replace")
    return int(proc.returncode or 0), text


async def _stop(proc: asyncio.subprocess.Process) -> None:
    """Kill the child (and its group) and reap it."""
    if proc.returncode is None:
        try:
            if os.name != "nt" and proc.pid:
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except (ProcessLookupError, PermissionError, OSError):
            pass
    try:
        await asyncio.wait_for(proc.wait(), timeout=5.0)
    except Exception:  # noqa: BLE001 - best effort
        pass

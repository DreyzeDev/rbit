"""Interactive terminals (a real PTY) for `rbit serve`, started inside the OS sandbox.

A terminal is driven by a person typing, so it needs no per-command approval, but it is confined
exactly like the agent's own shell: `shell_sandbox` decides (`auto`/`standard`/`strict`/`off`),
the sandbox backend wraps the shell, and with `strict` and no backend nothing is started.
When the sandbox is off or unavailable the terminal still works and says so (`sandboxed: false`),
the same way the agent's shell does in `auto` mode.

POSIX only for now: Windows needs ConPTY, which is reported as unsupported instead of faked.
"""

from __future__ import annotations

import base64
import concurrent.futures
import os
import shutil
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from . import sandbox

MAX_TERMINALS = 8
SCROLLBACK_BYTES = 512 * 1024  # what a reconnecting client can replay
READ_CHUNK = 16384
# Secrets of the rbit process itself: a shell the user types into must not inherit them.
_PRIVATE_ENV = {"RBIT_SERVER_TOKEN", "RBIT_PAIR_TOKEN"}
_PRIVATE_SUFFIXES = ("_KEY", "_TOKEN", "_SECRET", "_PASSWORD", "_PASSPHRASE", "_PASS")
GROUP_GRACE_SECONDS = 3.0  # how long programs left in the terminal's process group get to exit after SIGHUP


def _private(name: str) -> bool:
    """rbit's own credentials (RBIT_API_KEY, RBIT_SERVER_TOKEN ...). The user's other variables stay."""
    upper = name.upper()
    return upper in _PRIVATE_ENV or (upper.startswith("RBIT_") and upper.endswith(_PRIVATE_SUFFIXES))


class TerminalError(RuntimeError):
    """The terminal could not be started. `status` is the HTTP status the server answers with."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def supported() -> bool:
    return os.name == "posix"


def _default_shell() -> str:
    for candidate in (os.environ.get("SHELL"), "/bin/bash", "/bin/sh"):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    found = shutil.which("sh")
    if found:
        return found
    raise TerminalError("no shell found (looked for $SHELL, /bin/bash, /bin/sh)", 500)


class Terminal:
    def __init__(self, workspace: Path, cfg: dict[str, Any], cols: int, rows: int, cwd: Path | None = None) -> None:
        import fcntl
        import pty
        import struct
        import termios

        if not supported():
            raise TerminalError("terminals are not supported on this platform yet (needs ConPTY)", 501)
        self.id = uuid.uuid4().hex[:12]
        self.workspace = workspace
        self.cols, self.rows = _clamp(cols, 20, 500, 80), _clamp(rows, 5, 200, 24)
        self.shell = _default_shell()
        self.created_at = time.time()
        self.exit_code: int | None = None
        self._cond = threading.Condition()
        self._chunks: list[tuple[int, bytes]] = []  # (seq of the first byte, data)
        self._size = 0
        self._next_seq = 0
        self._closed = False

        start_dir = (cwd or workspace)
        argv = [self.shell, "-i"]
        env = {k: v for k, v in os.environ.items() if not _private(k)}
        sandbox.ensure(cfg)  # strict without a backend raises: the shell is never started unconfined
        self.sandboxed = sandbox.enabled(cfg)
        self.backend = sandbox.backend() if self.sandboxed else None
        if self.sandboxed:
            policy = sandbox.policy_for(cfg, workspace, cwd=start_dir if start_dir != workspace else None)
            wrapped = sandbox.wrap_argv(argv, policy)
            if wrapped is None:
                raise TerminalError(sandbox.unavailable_message(), 403)
            argv, env = wrapped, sandbox.sandbox_env(policy)
        env.update({"TERM": "xterm-256color", "COLORTERM": "truecolor"})
        self.cwd = start_dir

        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", self.rows, self.cols, 0, 0))

        def _controlling_tty() -> None:  # runs in the child between fork and exec, after setsid
            try:
                fcntl.ioctl(0, termios.TIOCSCTTY, 0)
            except OSError:
                pass  # a sandbox that starts its own session has no controlling tty: no job control, still works

        try:
            self._proc = subprocess.Popen(
                argv,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                cwd=str(start_dir),
                env=env,
                start_new_session=True,
                preexec_fn=_controlling_tty,  # noqa: PLW1509 - the only way to set the controlling tty
                close_fds=True,
            )
        except OSError as exc:
            os.close(master)
            os.close(slave)
            raise TerminalError(f"could not start the shell: {exc}", 500) from exc
        os.close(slave)
        self._master = master
        threading.Thread(target=self._pump, daemon=True, name=f"rbit-term-{self.id}").start()
        threading.Thread(target=self._watch_exit, daemon=True, name=f"rbit-term-exit-{self.id}").start()

    # -- output ---------------------------------------------------------------------------------

    def _pump(self) -> None:
        while True:
            try:
                data = os.read(self._master, READ_CHUNK)
            except OSError:
                data = b""
            if not data:
                break
            with self._cond:
                self._chunks.append((self._next_seq, data))
                self._next_seq += len(data)
                self._size += len(data)
                while self._size > SCROLLBACK_BYTES and len(self._chunks) > 1:
                    self._size -= len(self._chunks.pop(0)[1])
                self._cond.notify_all()
        self._finish()

    def _finish(self) -> None:
        code = self._proc.wait()
        with self._cond:
            if self.exit_code is None:
                self.exit_code = code
            self._cond.notify_all()
        try:
            os.close(self._master)
        except OSError:
            pass

    def _watch_exit(self) -> None:
        """The shell exited. A program it left running in the terminal's process group (`sleep 300 &`)
        keeps the pty open, so the output pump never sees the end and the terminal would look alive
        forever. Report the exit now, then stop what is left, like closing a terminal window does."""
        code = self._proc.wait()
        with self._cond:
            if self.exit_code is None:
                self.exit_code = code
            self._cond.notify_all()
        self._stop_group()

    def _session_pids(self) -> list[int]:
        """Programs still in the shell's session. An interactive shell puts every job in its own process
        group, so signalling the shell's group alone would miss `sleep 300 &`; the session catches them
        (a program that calls setsid() itself has deliberately left, and is not touched).
        Linux reads /proc; elsewhere only the shell's process group can be reached."""
        sid = self._proc.pid
        found: list[int] = []
        proc = Path("/proc")
        if proc.is_dir():
            for entry in proc.iterdir():
                if not entry.name.isdigit():
                    continue
                try:
                    stat = (entry / "stat").read_text()
                    fields = stat[stat.rindex(")") + 2 :].split()
                    if int(fields[3]) == sid and fields[0] != "Z":  # fields: state ppid pgrp session
                        found.append(int(entry.name))
                except (OSError, ValueError, IndexError):
                    continue
        return found

    def _signal_all(self, sig: int) -> bool:
        """Signals the shell's process group and the rest of its session. True while anything was reachable."""
        reached = False
        try:
            os.killpg(self._proc.pid, sig)
            reached = True
        except (OSError, ProcessLookupError):
            pass
        for pid in self._session_pids():
            try:
                os.kill(pid, sig)
                reached = True
            except (OSError, ProcessLookupError):
                pass
        return reached

    def _stop_group(self) -> None:
        """SIGHUP, then SIGKILL after a grace period, for every program still in the terminal."""
        if not self._signal_all(signal.SIGHUP):
            return  # nothing is left
        self._signal_all(signal.SIGCONT)
        deadline = time.monotonic() + GROUP_GRACE_SECONDS
        while time.monotonic() < deadline:
            if not self._session_pids():
                try:
                    os.killpg(self._proc.pid, 0)
                except (OSError, ProcessLookupError):
                    return
            time.sleep(0.05)
        self._signal_all(signal.SIGKILL)

    def read(self, since: int, timeout: float) -> tuple[bytes, int, int | None]:
        """Output from byte offset `since` on: (data, offset after it, exit code once the shell ended).

        Blocks up to `timeout` seconds while there is nothing new. A client that is too far behind
        gets the oldest output still kept (the offset tells it where that starts).
        """
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                if self._next_seq > since:
                    break
                if self.exit_code is not None:
                    return b"", since, self.exit_code  # everything was read and the shell ended
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return b"", since, None
                self._cond.wait(remaining)
            out = b""
            for start, data in self._chunks:
                end = start + len(data)
                if end > since:
                    out += data[max(0, since - start):]
            return out, self._next_seq, self.exit_code

    # -- input ----------------------------------------------------------------------------------

    def write(self, data: bytes) -> None:
        if self.exit_code is not None:
            raise TerminalError("the terminal has exited", 409)
        view = memoryview(data)
        while view:
            try:
                n = os.write(self._master, view)
            except OSError as exc:
                raise TerminalError(f"write failed: {exc}", 409) from exc
            view = view[n:]

    def resize(self, cols: int, rows: int) -> None:
        import fcntl
        import struct
        import termios

        self.cols, self.rows = _clamp(cols, 20, 500, self.cols), _clamp(rows, 5, 200, self.rows)
        if self.exit_code is None:
            try:
                fcntl.ioctl(self._master, termios.TIOCSWINSZ, struct.pack("HHHH", self.rows, self.cols, 0, 0))
            except OSError:
                pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._stop_group()  # also what the shell left behind; a group that is already gone is not an error
        try:
            self._proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass

    def info(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "shell": self.shell,
            "cwd": str(self.cwd),
            "cols": self.cols,
            "rows": self.rows,
            "sandboxed": self.sandboxed,
            "backend": self.backend,
            "running": self.exit_code is None,
            "exit_code": self.exit_code,
            "offset": self._next_seq,
        }


def _clamp(value: object, low: int, high: int, default: int) -> int:
    try:
        return max(low, min(high, int(value)))  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return default


class TerminalManager:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self._terminals: dict[str, Terminal] = {}
        self._lock = threading.Lock()
        # Shells are started from this one long-lived thread. A sandbox wrapper such as `bwrap --die-with-parent`
        # kills its program when the *thread* that started it ends (PR_SET_PDEATHSIG is per thread), and the
        # server handles every request in a short-lived thread: a sandboxed terminal created there would be
        # killed as soon as that request's connection closed.
        self._spawner = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="rbit-term-spawn")

    def create(self, cfg: dict[str, Any], cols: int = 80, rows: int = 24, cwd: str | None = None) -> Terminal:
        start: Path | None = None
        if cwd:
            candidate = (self.workspace / cwd).resolve()
            try:
                candidate.relative_to(self.workspace.resolve())
            except ValueError:
                raise TerminalError("cwd must be inside the project", 400) from None
            if not candidate.is_dir():
                raise TerminalError("cwd is not a directory", 400)
            start = candidate
        with self._lock:
            self._reap()
            if len(self._terminals) >= MAX_TERMINALS:
                raise TerminalError(f"at most {MAX_TERMINALS} terminals at once", 429)
            try:
                term = self._spawner.submit(Terminal, self.workspace, cfg, cols, rows, start).result()
            except sandbox.SandboxUnavailable as exc:
                raise TerminalError(str(exc), 403) from exc
            self._terminals[term.id] = term
            return term

    def _reap(self) -> None:
        for tid, term in list(self._terminals.items()):
            if term.exit_code is not None and time.time() - term.created_at > 3600:
                self._terminals.pop(tid, None)

    def get(self, tid: str) -> Terminal | None:
        with self._lock:
            return self._terminals.get(tid)

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [t.info() for t in self._terminals.values()]

    def close(self, tid: str) -> bool:
        with self._lock:
            term = self._terminals.pop(tid, None)
        if term is None:
            return False
        term.close()
        return True

    def close_all(self) -> None:
        with self._lock:
            terms, self._terminals = list(self._terminals.values()), {}
        for term in terms:
            term.close()


def encode(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def decode(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


__all__ = ["MAX_TERMINALS", "Terminal", "TerminalError", "TerminalManager", "decode", "encode", "supported"]

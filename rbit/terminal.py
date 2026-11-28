"""Minimal persistent shell used by the `terminal` tool."""

from __future__ import annotations

import asyncio
import codecs
import os
import signal
import subprocess
from pathlib import Path

from . import sandbox
from .envscrub import sanitized_env


class TerminalError(RuntimeError):
    pass


#: Output kept from one command; the rest is read (to stay in sync) and dropped.
MAX_OUTPUT_CHARS = 1_000_000


class PersistentShell:
    def __init__(self, workspace: Path, timeout: float = 30.0, policy: sandbox.Policy | None = None) -> None:
        self.workspace = workspace.resolve()
        #: When set, the shell runs confined by this sandbox policy.
        self.policy = policy
        self.timeout = timeout
        self.process: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()
        self._marker_counter = 0
        self._buffer = ""
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")  # a multibyte char may span two reads

    @staticmethod
    def _command() -> list[str]:
        if os.name == "nt":
            return ["cmd.exe", "/Q", "/K"]
        # Not `-i`: an interactive bash reads its input through readline, which echoes every line
        # back into the captured output. A shell reading stdin keeps `cd` and variables between
        # commands just the same, without prompts, banners or echo.
        return [os.environ.get("SHELL") or "/bin/sh"]

    async def start(self) -> None:
        if self.process is not None and self.process.returncode is None:
            return
        self._buffer = ""
        self._decoder.reset()
        env = sanitized_env()
        if os.name != "nt":
            # No prompts in the captured output.
            env["PS1"] = ""
            env["PS2"] = ""
        if self.policy is not None:
            command = self._command()
            if os.name != "nt":
                command = ["/bin/sh"]  # $SHELL may live where the sandbox cannot read
            box_env = sandbox.sandbox_env(self.policy)
            if os.name != "nt":
                box_env.update({"PS1": "", "PS2": ""})
            self.process = await sandbox.spawn(command, self.policy, stdin=True, stderr="stdout", env=box_env)
        else:
            self.process = await asyncio.create_subprocess_exec(
                *self._command(),
                cwd=str(self.workspace),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
                # its own group, so a timeout/cancel can stop what a command started (`npm start`, `sleep`)
                start_new_session=os.name != "nt",
            )
        await self._handshake()

    async def _handshake(self) -> None:
        """Silences echo/prompt and swallows the start-up banner.

        Everything printed before the ready marker (cmd.exe banner, prompts)
        is discarded so it cannot leak into the first command's output.
        """
        process = self.process
        if process is None or process.stdin is None or process.stdout is None:
            return
        marker = f"__RBIT_READY_{os.getpid()}__"
        if os.name == "nt":
            setup = f"@echo off\r\nprompt $S\r\necho {marker}\r\n"
        else:
            setup = f"PS1=''; PS2=''; echo {marker}\n"
        try:
            process.stdin.write(setup.encode("utf-8"))
            await process.stdin.drain()
            seen = ""
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 10.0
            while True:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    break
                data = await asyncio.wait_for(process.stdout.read(4096), timeout=remaining)
                if not data:
                    break
                seen += self._decoder.decode(data)
                idx = seen.rfind(marker)
                if idx != -1 and "\n" in seen[idx:]:
                    self._buffer = seen[idx + len(marker):].lstrip("\r\n")
                    break
        except (asyncio.TimeoutError, BrokenPipeError, ConnectionResetError):
            pass

    async def _reset(self) -> None:
        """Kills the shell (and its children) and drops any buffered output."""
        process = self.process
        self.process = None
        self._buffer = ""
        if process is None or process.returncode is not None:
            return
        if os.name == "nt":
            try:
                await asyncio.to_thread(
                    subprocess.run,
                    ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                    capture_output=True,
                    check=False,
                    timeout=10,
                )
            except Exception:
                pass
        self._kill_group(process)
        try:
            await asyncio.wait_for(process.wait(), timeout=3.0)
        except (asyncio.TimeoutError, ProcessLookupError):
            pass

    def terminate(self) -> None:
        """Synchronous best-effort stop (process exit, TUI quit): the shell and what it started."""
        process = self.process
        self.process = None
        if process is not None and process.returncode is None:
            self._kill_group(process)

    @staticmethod
    def _kill_group(process: asyncio.subprocess.Process) -> None:
        """SIGKILL the shell and everything it started (they share the shell's process group)."""
        if os.name != "nt" and process.pid:
            try:
                os.killpg(process.pid, signal.SIGKILL)
                return
            except (ProcessLookupError, PermissionError, OSError):
                pass
        try:
            process.kill()
        except ProcessLookupError:
            pass

    async def run(self, command: str) -> str:
        if not command.strip():
            raise TerminalError("empty command")
        async with self._lock:
            await self.start()
            assert self.process is not None and self.process.stdin is not None and self.process.stdout is not None
            self._marker_counter += 1
            marker = f"__RBIT_DONE_{self._marker_counter}_{os.getpid()}__"
            if os.name == "nt":
                line = command.rstrip() + "\n"
            else:
                # In a group with stdin detached: a command that reads (`read`, `cat`, `npm init`)
                # gets EOF instead of swallowing the marker line and hanging until the timeout.
                line = "{ " + command.rstrip() + "\n} </dev/null\n"
            marker_cmd = f"echo {marker}\n"
            deadline = asyncio.get_running_loop().time() + self.timeout
            chunks: list[str] = []
            kept = 0
            dropped = 0
            try:
                try:
                    self.process.stdin.write((line + marker_cmd).encode("utf-8", errors="replace"))
                    await self.process.stdin.drain()
                except (BrokenPipeError, ConnectionResetError) as exc:
                    raise TerminalError(f"terminal closed: {exc}") from exc
                while True:
                    remaining = deadline - asyncio.get_running_loop().time()
                    if remaining <= 0:
                        await self._reset()
                        raise TerminalError(f"command timed out after {self.timeout:.0f}s (shell restarted)")
                    try:
                        data = await asyncio.wait_for(self.process.stdout.read(4096), timeout=remaining)
                    except asyncio.TimeoutError as exc:
                        # Kill the shell so late output cannot leak into the next command.
                        await self._reset()
                        raise TerminalError(f"command timed out after {self.timeout:.0f}s (shell restarted)") from exc
                    if not data:
                        await self._reset()
                        raise TerminalError("terminal exited")
                    self._buffer += self._decoder.decode(data)
                    if marker in self._buffer:
                        before, _, after = self._buffer.partition(marker)
                        self._buffer = after.lstrip("\r\n")
                        # `_buffer` already holds every chunk since the last marker:
                        # appending the chunks separately duplicated the output.
                        chunks.append(before)
                        break
                    if len(self._buffer) > MAX_OUTPUT_CHARS:
                        # `yes` or `cat huge.log`: keep reading (to find the marker) but not everything.
                        # The tail may hold the start of the marker, so it stays in the buffer.
                        head, self._buffer = self._buffer[: -len(marker)], self._buffer[-len(marker) :]
                        room = max(0, MAX_OUTPUT_CHARS - kept)
                        chunks.append(head[:room])
                        kept += min(room, len(head))
                        dropped += max(0, len(head) - room)
            except asyncio.CancelledError:
                # Interrupted by the user/agent: the command is still running in the shell, and its
                # output and marker would answer the NEXT command. Start over.
                await asyncio.shield(self._reset())
                raise
            output = "".join(chunks).replace("\r\n", "\n").replace("\r", "\n")
            if len(output) > MAX_OUTPUT_CHARS:
                dropped += len(output) - MAX_OUTPUT_CHARS
                output = output[:MAX_OUTPUT_CHARS]
            result = output.strip("\n")  # (not .strip(): a leading space is data, e.g. ` M file` from `git status -s`)
            if dropped:
                result += f"\n[… {dropped} more characters of output were dropped]"
            return result

    async def close(self) -> None:
        process = self.process
        self.process = None
        if process is None:
            return
        if process.returncode is None:
            try:
                if process.stdin is not None:
                    process.stdin.write(b"exit\n")
                    await process.stdin.drain()
            except (BrokenPipeError, ConnectionResetError, RuntimeError):
                pass
            try:
                await asyncio.wait_for(process.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                self._kill_group(process)
                try:
                    await process.wait()
                except ProcessLookupError:
                    pass
        else:
            # The shell is gone but a job it started with `&`/`nohup` may not be: while any member
            # lives the group id stays reserved, so this reaches only our own leftovers.
            self._kill_group(process)


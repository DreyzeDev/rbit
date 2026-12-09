"""Windows pseudo-console (ConPTY) for interactive terminals.

    CreatePseudoConsole + two pipes + a process started with the PSEUDOCONSOLE attribute, placed in a
    Job Object (KILL_ON_JOB_CLOSE) so the whole process tree ends with the terminal.

ConPTY is a terminal emulator, **not a sandbox**: a program started here runs with the user's full
rights. `ptyterm` therefore refuses a ConPTY terminal under `shell_sandbox: strict`, and reports
`sandboxed: false` otherwise. Nothing here confines anything.

STATUS: written against the documented Win32 API and covered by `tests/test_conpty_windows.py`, which only
runs on Windows (the `windows` CI job). It was NOT executed on Windows when it was written, so
`available()` stays False unless `RBIT_EXPERIMENTAL_CONPTY=1` is set, until that CI job has passed.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from typing import Any

IS_WINDOWS = sys.platform == "win32"

PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
CREATE_SUSPENDED = 0x00000004
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
INFINITE = 0xFFFFFFFF
WAIT_TIMEOUT = 0x102
ERROR_BROKEN_PIPE = 109
STILL_ACTIVE = 259


class ConPtyError(OSError):
    pass


def available() -> bool:
    """True when this process may start ConPTY terminals (Windows 10 1809+ and the opt-in flag, see the module doc)."""
    if not IS_WINDOWS or os.environ.get("RBIT_EXPERIMENTAL_CONPTY") != "1":
        return False
    return _api() is not None


_API: Any = None
_FAILED = False


def _api() -> Any:
    global _API, _FAILED
    if _API is not None or _FAILED or not IS_WINDOWS:
        return _API
    try:
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]

        class COORD(ctypes.Structure):
            _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]

        class STARTUPINFOW(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
            ]

        class STARTUPINFOEXW(ctypes.Structure):
            _fields_ = [("StartupInfo", STARTUPINFOW), ("lpAttributeList", ctypes.c_void_p)]

        class PROCESS_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION), ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        # The pseudo-console functions are missing before Windows 10 1809: that is "unavailable", not a crash.
        k32.CreatePseudoConsole.argtypes = [COORD, wintypes.HANDLE, wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
        k32.CreatePseudoConsole.restype = ctypes.c_long
        k32.ResizePseudoConsole.argtypes = [ctypes.c_void_p, COORD]
        k32.ResizePseudoConsole.restype = ctypes.c_long
        k32.ClosePseudoConsole.argtypes = [ctypes.c_void_p]
        k32.ClosePseudoConsole.restype = None
        k32.CreatePipe.argtypes = [ctypes.POINTER(wintypes.HANDLE), ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p, wintypes.DWORD]
        k32.CreatePipe.restype = wintypes.BOOL
        k32.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)]
        k32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
        k32.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p]
        k32.UpdateProcThreadAttribute.restype = wintypes.BOOL
        k32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
        k32.DeleteProcThreadAttributeList.restype = None
        k32.CreateProcessW.argtypes = [
            wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD,
            ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(PROCESS_INFORMATION),
        ]
        k32.CreateProcessW.restype = wintypes.BOOL
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.SetInformationJobObject.restype = wintypes.BOOL
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k32.TerminateJobObject.restype = wintypes.BOOL
        k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k32.TerminateProcess.restype = wintypes.BOOL
        k32.ResumeThread.argtypes = [wintypes.HANDLE]
        k32.ResumeThread.restype = wintypes.DWORD
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.WaitForSingleObject.restype = wintypes.DWORD
        k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k32.GetExitCodeProcess.restype = wintypes.BOOL
        k32.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k32.ReadFile.restype = wintypes.BOOL
        k32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k32.WriteFile.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        _API = type("Api", (), {
            "k32": k32, "wintypes": wintypes, "COORD": COORD, "STARTUPINFOEXW": STARTUPINFOEXW,
            "PROCESS_INFORMATION": PROCESS_INFORMATION, "JOBEXT": JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        })
    except (AttributeError, OSError):  # an older Windows without the pseudo-console functions
        _FAILED = True
    return _API


def _env_block(env: dict[str, str]) -> Any:
    """A UTF-16 `KEY=VALUE\\0...\\0\\0` block, sorted case-insensitively as Windows expects."""
    items = sorted(env.items(), key=lambda kv: kv[0].upper())
    text = "".join(f"{k}={v}\0" for k, v in items if "\0" not in k + v and k and "=" not in k) + "\0"
    return ctypes.create_unicode_buffer(text, len(text))


def quote_arg(arg: str) -> str:
    """One argument for a Windows command line (the CommandLineToArgvW rules)."""
    if arg and not any(c in arg for c in ' \t\n\v"'):
        return arg
    out, backslashes = ['"'], 0
    for ch in arg:
        if ch == "\\":
            backslashes += 1
            continue
        if ch == '"':
            out.append("\\" * (backslashes * 2 + 1) + '"')
        else:
            out.append("\\" * backslashes + ch)
        backslashes = 0
    out.append("\\" * (backslashes * 2) + '"')
    return "".join(out)


def command_line(argv: list[str]) -> str:
    return " ".join(quote_arg(a) for a in argv)


class ConPty:
    """One pseudo-console with a program (and everything it starts) in a kill-on-close Job Object."""

    def __init__(self, argv: list[str], cwd: str, env: dict[str, str], cols: int, rows: int) -> None:
        api = _api()
        if api is None:
            raise ConPtyError("this Windows has no pseudo-console (needs Windows 10 version 1809 or later)")
        self._api = api
        self._k = api.k32
        self._lock = threading.Lock()
        self._closed_pc = False
        self._pc = ctypes.c_void_p()
        self._job: Any = None
        self.pid = 0
        self._h_process: Any = None
        self._in_write: Any = None
        self._out_read: Any = None
        wt = api.wintypes
        in_read, in_write, out_read, out_write = wt.HANDLE(), wt.HANDLE(), wt.HANDLE(), wt.HANDLE()
        k = self._k
        if not k.CreatePipe(ctypes.byref(in_read), ctypes.byref(in_write), None, 0) or not k.CreatePipe(
            ctypes.byref(out_read), ctypes.byref(out_write), None, 0
        ):
            raise ConPtyError(f"CreatePipe failed ({ctypes.get_last_error()})")  # type: ignore[attr-defined]
        try:
            hr = k.CreatePseudoConsole(api.COORD(cols, rows), in_read, out_write, 0, ctypes.byref(self._pc))
            if hr != 0:
                raise ConPtyError(f"CreatePseudoConsole failed (HRESULT {hr & 0xFFFFFFFF:#x})")
        finally:
            # the pseudo-console owns its ends now
            k.CloseHandle(in_read)
            k.CloseHandle(out_write)
        self._in_write, self._out_read = in_write, out_read
        try:
            self._start(argv, cwd, env)
        except BaseException:
            self._teardown()
            raise

    # -- start ----------------------------------------------------------------------------------

    def _start(self, argv: list[str], cwd: str, env: dict[str, str]) -> None:
        api, k = self._api, self._k
        size = ctypes.c_size_t(0)
        k.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))  # asks for the size, "fails" by design
        attrs = ctypes.create_string_buffer(size.value)
        if not k.InitializeProcThreadAttributeList(attrs, 1, 0, ctypes.byref(size)):
            raise ConPtyError(f"InitializeProcThreadAttributeList failed ({ctypes.get_last_error()})")  # type: ignore[attr-defined]
        try:
            if not k.UpdateProcThreadAttribute(
                attrs, 0, PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE, self._pc, ctypes.sizeof(ctypes.c_void_p), None, None
            ):
                raise ConPtyError(f"UpdateProcThreadAttribute failed ({ctypes.get_last_error()})")  # type: ignore[attr-defined]
            startup = api.STARTUPINFOEXW()
            startup.StartupInfo.cb = ctypes.sizeof(api.STARTUPINFOEXW)
            startup.lpAttributeList = ctypes.cast(attrs, ctypes.c_void_p)
            info = api.PROCESS_INFORMATION()
            cmd = ctypes.create_unicode_buffer(command_line(argv))
            env_block = _env_block(env)
            self._job = k.CreateJobObjectW(None, None)
            if not self._job:
                raise ConPtyError(f"CreateJobObject failed ({ctypes.get_last_error()})")  # type: ignore[attr-defined]
            limits = api.JOBEXT()
            limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k.SetInformationJobObject(self._job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)):
                raise ConPtyError(f"SetInformationJobObject failed ({ctypes.get_last_error()})")  # type: ignore[attr-defined]
            # suspended, so the program is in the job before it can start a child that would escape it
            flags = EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED
            if not k.CreateProcessW(None, cmd, None, None, False, flags, env_block, cwd, ctypes.byref(startup), ctypes.byref(info)):
                raise ConPtyError(f"could not start the shell ({ctypes.get_last_error()})")  # type: ignore[attr-defined]
            self._h_process, self.pid = info.hProcess, int(info.dwProcessId)
            try:
                if not k.AssignProcessToJobObject(self._job, info.hProcess):
                    k.TerminateProcess(info.hProcess, 1)
                    raise ConPtyError(f"AssignProcessToJobObject failed ({ctypes.get_last_error()}): the shell was not started")  # type: ignore[attr-defined]
                k.ResumeThread(info.hThread)
            finally:
                k.CloseHandle(info.hThread)
        finally:
            k.DeleteProcThreadAttributeList(attrs)

    # -- I/O ------------------------------------------------------------------------------------

    def read(self, size: int = 16384) -> bytes:
        """Blocks for output; b"" once the pseudo-console is closed and the pipe is drained."""
        buf = ctypes.create_string_buffer(size)
        got = self._api.wintypes.DWORD(0)
        if not self._k.ReadFile(self._out_read, buf, size, ctypes.byref(got), None):
            return b""  # ERROR_BROKEN_PIPE (the normal end) or a closed handle
        return buf.raw[: got.value]

    def write(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            n = self._api.wintypes.DWORD(0)
            chunk = bytes(view[:65536])
            if not self._k.WriteFile(self._in_write, chunk, len(chunk), ctypes.byref(n), None):
                raise ConPtyError(f"write failed ({ctypes.get_last_error()})")  # type: ignore[attr-defined]
            view = view[n.value:]

    def resize(self, cols: int, rows: int) -> None:
        with self._lock:
            if self._closed_pc:
                return
            hr = self._k.ResizePseudoConsole(self._pc, self._api.COORD(cols, rows))
        if hr != 0:
            raise ConPtyError(f"ResizePseudoConsole failed (HRESULT {hr & 0xFFFFFFFF:#x})")

    # -- end ------------------------------------------------------------------------------------

    def wait(self) -> int:
        """Blocks until the shell exits; its exit code."""
        self._k.WaitForSingleObject(self._h_process, INFINITE)
        code = self._api.wintypes.DWORD(0)
        self._k.GetExitCodeProcess(self._h_process, ctypes.byref(code))
        return int(code.value)

    def alive(self) -> bool:
        return self._h_process is not None and self._k.WaitForSingleObject(self._h_process, 0) == WAIT_TIMEOUT

    def kill_tree(self) -> None:
        """Ends the shell and every program it started (they are all in the job)."""
        if self._job:
            self._k.TerminateJobObject(self._job, 1)

    def close_console(self) -> None:
        """Closes the pseudo-console: the output pipe then reaches its end and `read()` returns b""."""
        with self._lock:
            if self._closed_pc:
                return
            self._closed_pc = True
        self._k.ClosePseudoConsole(self._pc)

    def _teardown(self) -> None:
        self.kill_tree()
        self.close_console()
        for name in ("_in_write", "_out_read", "_h_process", "_job"):
            handle = getattr(self, name, None)
            if handle:
                try:
                    self._k.CloseHandle(handle)
                except OSError:
                    pass
                setattr(self, name, None)

    def close(self) -> None:
        """Stops everything. A reader blocked in `read()` then returns b""; call `release()` after it has."""
        self.kill_tree()
        self.close_console()

    def release(self) -> None:
        """Closes the remaining handles. Only after the reader has finished (a handle closed under a blocked read is a bug)."""
        self._teardown()

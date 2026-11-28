"""A PID lock file that cannot be seen half-written.

The old pattern created the file (O_EXCL) and wrote the PID afterwards: a second process reading in
between saw an empty file, took it for stale, and deleted a live lock, so both "won". Here the PID is
written to a private temp file first and `link()`ed into place, which is atomic: the lock either does
not exist or already holds its owner's PID.
"""

from __future__ import annotations

import contextlib
import os
import time
import uuid
from collections.abc import Callable
from pathlib import Path


def _read_pid(lock: Path) -> int:
    try:
        return int(lock.read_text(encoding="utf-8").strip() or 0)
    except (ValueError, OSError):
        return 0


def release(lock: Path) -> None:
    """Removes `lock` only if it still holds THIS process's PID (it may have been taken over as stale)."""
    try:
        if _read_pid(lock) == os.getpid():
            lock.unlink()
    except OSError:
        pass


def acquire(
    lock: Path,
    alive: Callable[[int], bool],
    *,
    max_age: float | None = None,
    attempts: int = 6,
) -> tuple[bool, int | None]:
    """Takes `lock` for this process. Returns (acquired, other_pid); (False, None) when contention
    never resolved (the caller decides whether that fails open or closed)."""
    pid = os.getpid()
    lock.parent.mkdir(parents=True, exist_ok=True)
    tmp = lock.with_name(f"{lock.name}.{pid}.{uuid.uuid4().hex[:8]}.tmp")
    guard = lock.with_name(f"{lock.name}.takeover")
    try:
        fd = os.open(str(tmp), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(str(pid))
        guard_waits = 0
        attempt = 0
        while attempt < attempts:
            attempt += 1
            if _try_link(tmp, lock, pid):
                return True, None
            other = _read_pid(lock)
            try:
                age = time.time() - lock.stat().st_mtime
            except OSError:
                continue  # it vanished: try again
            if other == pid:
                return True, None
            if other > 0 and alive(other) and (max_age is None or age < max_age):
                return False, other
            if other == 0 and age < 2.0:
                time.sleep(0.1)  # somebody is mid-creation (no hard links): give them a moment
                continue
            # Stale. Only ONE contender at a time may check-then-remove it (a second, slower one would
            # otherwise delete the lock the first has just taken): serialise that step with a guard.
            if not _take_guard(guard):
                time.sleep(0.05)
                guard_waits += 1
                if guard_waits <= 100:  # waiting for another contender's takeover is not a failed attempt
                    attempt -= 1
                continue
            try:
                if _read_pid(lock) == other:  # still the same stale lock, not one just taken over
                    with contextlib.suppress(OSError):
                        lock.unlink()
                    if _try_link(tmp, lock, pid):
                        return True, None
            finally:
                with contextlib.suppress(OSError):
                    guard.unlink()
        return False, None
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _try_link(tmp: Path, lock: Path, pid: int) -> bool:
    """Puts `tmp` (already holding our PID) at `lock` atomically; False if the lock exists."""
    try:
        os.link(tmp, lock)  # atomic: fails if the lock exists
        return True
    except FileExistsError:
        return False
    except OSError:
        pass
    # no hard links here (some network/FAT file systems): create-exclusive instead
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(str(pid))
    return True


def _take_guard(guard: Path) -> bool:
    """A short-lived mutex for the stale-lock takeover; a guard left by a crashed process expires."""
    try:
        os.close(os.open(str(guard), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        return True
    except FileExistsError:
        try:
            if time.time() - guard.stat().st_mtime > 5.0:
                guard.unlink()
        except OSError:
            pass
        return False
    except OSError:
        return True  # cannot create guards here: proceed (best effort)

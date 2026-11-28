"""A PID lock file that cannot be seen half-written.

The old pattern created the file (O_EXCL) and wrote the PID afterwards: a second process reading in
between saw an empty file, took it for stale, and deleted a live lock, so both "won". Here the PID is
written to a private temp file first and `link()`ed into place, which is atomic: the lock either does
not exist or already holds its owner's PID.
"""

from __future__ import annotations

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
    fd = os.open(str(tmp), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(str(pid))
    try:
        for _ in range(attempts):
            try:
                os.link(tmp, lock)  # atomic: fails if the lock exists
                return True, None
            except FileExistsError:
                pass
            except OSError:
                # no hard links here (some network/FAT file systems): create-exclusive instead
                try:
                    fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                except FileExistsError:
                    pass
                else:
                    with os.fdopen(fd, "w", encoding="utf-8") as handle:
                        handle.write(str(pid))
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
            # stale: remove it, but only if it is still the same stale lock (not one just taken over)
            if _read_pid(lock) == other:
                try:
                    lock.unlink()
                except OSError:
                    time.sleep(0.05)
        return False, None
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass

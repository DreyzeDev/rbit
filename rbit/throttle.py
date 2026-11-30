"""Brute-force protection for the server's token check: too many failed attempts from one address
lock that address out for a while, so a token cannot be guessed at network speed."""

from __future__ import annotations

import threading


class AuthThrottle:
    """`max_failures` failed attempts within `window` seconds lock a client key for `lockout` seconds."""

    def __init__(self, max_failures: int = 10, window: float = 60.0, lockout: float = 60.0, max_keys: int = 1000) -> None:
        self.max_failures = max_failures
        self.window = window
        self.lockout = lockout
        self.max_keys = max_keys
        self._failures: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}
        self._lock = threading.Lock()

    @staticmethod
    def exempt(key: str) -> bool:
        """Loopback clients are never locked out: code running on this machine can read the token anyway,
        and a stale browser tab polling with an old token must not lock out the user's own working one."""
        return key in ("127.0.0.1", "::1", "localhost") or key.startswith("::ffff:127.")

    def retry_after(self, key: str, now: float) -> int:
        """Seconds until `key` may try again; 0 when it is not locked out."""
        with self._lock:
            until = self._locked_until.get(key, 0.0)
            if until > now:
                return max(1, int(until - now + 0.999))
            if key in self._locked_until:
                del self._locked_until[key]
            return 0

    def failure(self, key: str, now: float) -> None:
        if self.exempt(key):
            return
        with self._lock:
            recent = [t for t in self._failures.get(key, []) if now - t < self.window]
            recent.append(now)
            if len(recent) >= self.max_failures:
                self._locked_until[key] = now + self.lockout
                recent = []
            self._failures[key] = recent
            if len(self._locked_until) > self.max_keys:
                for stale in [k for k, until in self._locked_until.items() if until <= now]:
                    del self._locked_until[stale]
            if len(self._failures) > self.max_keys:  # keep memory bounded under an address-spraying client
                for stale in [k for k, ts in self._failures.items() if not ts or now - ts[-1] >= self.window]:
                    del self._failures[stale]
                    if len(self._failures) <= self.max_keys // 2:
                        break

    def success(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

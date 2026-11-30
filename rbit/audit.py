"""Append-only audit log of everything the agent does.

The blueprint requires an answer to "who/what/when/why/result" for every agent
action. This log is intentionally boring and appendable: one JSON object per
line in `.rbit/audit/YYYY-MM-DD.jsonl`, so it can be grepped, tailed and read by
other tools without parsing the session format.

Secrets are redacted before anything is written — an audit log that leaks an API
key is worse than no audit log.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sys
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

#: Values that look like credentials, redacted before hitting the disk.
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(sk|pk|rk|oc)[-_][A-Za-z0-9_-]{8,}"), r"\1-***REDACTED***"),
    (re.compile(r"\b(Bearer)\s+[A-Za-z0-9._\-]{8,}", re.IGNORECASE), r"\1 ***REDACTED***"),
    (re.compile(r"\b(gh[pousr])_[A-Za-z0-9]{16,}"), r"\1_***REDACTED***"),
    (re.compile(r"\b(xox[baprs])-[A-Za-z0-9-]{10,}"), r"\1-***REDACTED***"),
    (
        re.compile(r"(?i)((?:api[_-]?key|secret|password|passwd|pwd|token)[A-Za-z0-9_-]{0,60})([\"']?\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|\S+)"),
        r"\1\2***REDACTED***",
    ),
)

MAX_FIELD_CHARS = 4000
_SECRET_KEY = re.compile(r"(?i)(api[_-]?key|token|secret|password|passwd|pwd)")


_PLURAL_TOKENS = re.compile(r"(?i)tokens")
_HARD_SECRET = re.compile(r"(?i)api[_-]?key|secret|password|passwd|pwd")


def _is_numeric(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    if isinstance(value, str):
        return value.strip().isdigit()
    if isinstance(value, dict):
        return True  # usage breakdowns: _clip recurses and still hides secret-named children
    return isinstance(value, (list, tuple)) and len(value) > 0 and all(_is_numeric(v) for v in value)


def _is_secret_key(name: str, value: Any = None) -> bool:
    """A field name that holds a credential. Numbers under a plural `*tokens` key are usage counts."""
    if not _SECRET_KEY.search(name):
        return False
    if _HARD_SECRET.search(name):
        return True
    return not (_PLURAL_TOKENS.search(name) and _is_numeric(value))


def redact(text: str) -> str:
    """Removes credential-shaped substrings from free-form text."""
    if not text:
        return text
    result = text
    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def _clip(value: Any, limit: int = MAX_FIELD_CHARS, *, redacting: bool = False) -> Any:
    """Truncates long fields, optionally redacting secrets at every depth.

    Redaction must recurse: tool arguments arrive as a dict, so redacting only
    top-level strings would let `{"command": "export API_KEY=..."}` through.
    """
    if isinstance(value, str):
        text = redact(value) if redacting else value
        if len(text) > limit:
            return text[:limit] + f"… [truncated {len(text) - limit} chars]"
        return text
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if redacting and v is not None and v != "" and not isinstance(v, bool) and _is_secret_key(str(k), v):
                out[str(k)] = "***REDACTED***"
            else:
                out[str(k)] = _clip(v, limit, redacting=redacting)
        return out
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_clip(v, limit, redacting=redacting) for v in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    try:
        text_value = str(value)
    except Exception:  # noqa: BLE001 - an odd __str__ must not break auditing
        text_value = f"<{type(value).__name__}>"
    return _clip(text_value, limit, redacting=redacting)  # Path, bytes, exceptions…: redact their text too


def _line_hash(line: str) -> str:
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


@contextlib.contextmanager
def _file_lock(fh: Any) -> Iterator[None]:
    """Advisory exclusive lock on an open file (POSIX `flock`, Windows `msvcrt`); best effort: when
    locking is unavailable the write still happens (the chain may then show a false break)."""
    locked = False
    try:
        if sys.platform == "win32":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
            locked = True
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            locked = True
    except (OSError, ImportError):
        pass
    try:
        yield
    finally:
        if locked:
            try:
                if sys.platform == "win32":
                    import msvcrt

                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass


def _last_line(path: Path) -> str:
    """The last non-empty line of a file ('' when none), read from the end in growing chunks so a line
    longer than one chunk is still returned whole (its hash must match what `verify` computes)."""
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            chunk = 65536
            while True:
                chunk = min(size, chunk)
                fh.seek(size - chunk)
                data = fh.read().decode("utf-8", "replace")
                lines = [ln for ln in data.splitlines() if ln.strip()]
                # complete when the chunk reaches the file start, or holds a line break before the last line
                if chunk >= size or len(lines) >= 2:
                    return lines[-1] if lines else ""
                chunk *= 4
    except OSError:
        return ""


class AuditLog:
    """Writes one JSON line per agent action; disabled when `enabled` is false.

    Every entry carries `prev`: the SHA-256 of the previous line (also across day files), so editing or
    deleting a line breaks the next one's link and `verify()` / `rbit audit verify` reports where.
    Cutting the end of the newest file cannot be seen from the file alone: note the head hash that
    `verify` prints, or export it, to anchor the log."""

    def __init__(self, workspace: Path, enabled: bool = True) -> None:
        self.workspace = Path(workspace)
        self.enabled = enabled
        self.dir = self.workspace / ".rbit" / "audit"
        self._session_id: str = ""

    def bind_session(self, session_id: str) -> None:
        self._session_id = session_id

    def _path_for(self, now: datetime) -> Path:
        return self.dir / f"{now.strftime('%Y-%m-%d')}.jsonl"

    def record(self, event: str, /, **fields: Any) -> None:
        """Appends one entry. Never raises: auditing must not break a turn."""
        if not self.enabled:
            return
        now = datetime.now(timezone.utc)
        entry: dict[str, Any] = {
            "ts": now.isoformat(timespec="milliseconds"),
            "event": event,
        }
        if self._session_id:
            entry["session"] = self._session_id
        for key, value in fields.items():
            if value is None:
                continue
            entry[key] = _clip(value, redacting=True)
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            target = self._path_for(now)
            with target.open("a+", encoding="utf-8", newline="\n") as fh:
                with _file_lock(fh):
                    last = _last_line(target)
                    if not last:  # a new day's file chains onto the newest earlier one
                        earlier = sorted(p for p in self.dir.glob("*.jsonl") if p != target and p.name < target.name)
                        last = _last_line(earlier[-1]) if earlier else ""
                    entry["prev"] = _line_hash(last) if last else ""
                    fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
                    fh.flush()  # the next writer reads the last line as soon as the lock is released
        except (OSError, TypeError, ValueError):
            return

    def verify(self) -> dict[str, Any]:
        """Walks all day files in order and checks every `prev` link.

        `{ok, entries, chained, legacy, head, problems}`; entries written before the chain existed
        (no `prev`) are counted as legacy and accepted only before the first chained entry."""
        paths = sorted(self.dir.glob("*.jsonl")) if self.dir.exists() else []
        previous = ""
        entries = chained = legacy = 0
        problems: list[str] = []
        started = False
        for path in paths:
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except OSError as exc:
                problems.append(f"{path.name}: unreadable ({exc})")
                continue
            for number, line in enumerate(lines, 1):
                if not line.strip():
                    continue
                entries += 1
                try:
                    entry = json.loads(line)
                except ValueError:
                    problems.append(f"{path.name}:{number}: not valid JSON")
                    previous = line
                    continue
                has_prev = isinstance(entry, dict) and "prev" in entry
                if not has_prev:
                    if started:
                        problems.append(f"{path.name}:{number}: entry without a chain link after the chain began")
                    else:
                        legacy += 1
                else:
                    started = True
                    chained += 1
                    expected = _line_hash(previous) if previous else ""
                    if entry.get("prev") != expected:
                        problems.append(f"{path.name}:{number}: chain broken (a line before it was changed, removed or inserted)")
                previous = line
        return {
            "ok": not problems,
            "entries": entries,
            "chained": chained,
            "legacy": legacy,
            "head": _line_hash(previous) if previous else "",
            "problems": problems[:50],
        }

    def tool_call(
        self,
        tool: str,
        arguments: dict[str, Any] | None = None,
        *,
        ok: bool | None = None,
        summary: str = "",
        reason: str = "",
        duration_ms: int = 0,
        agent_mode: str = "build",
    ) -> None:
        """Records one tool invocation with its outcome."""
        self.record(
            "tool",
            tool=tool,
            args=arguments or {},
            ok=ok,
            summary=summary,
            reason=reason,
            duration_ms=duration_ms,
            agent_mode=agent_mode,
        )

    def permission(
        self,
        action: str,
        resource: str,
        decision: str,
        reason: str = "",
        *,
        tool: str = "",
    ) -> None:
        self.record(
            "permission",
            action=action,
            resource=resource,
            decision=decision,
            reason=reason,
            tool=tool or None,
        )

    def read_entries(self, day: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        """Reads the most recent entries (newest last), optionally for one day."""
        if not self.dir.exists():
            return []
        if day:
            paths = [self.dir / f"{day}.jsonl"]
        else:
            paths = sorted(self.dir.glob("*.jsonl"))[-3:]
        entries: list[dict[str, Any]] = []
        for path in paths:
            if not path.is_file():
                continue
            try:
                for line in path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
            except OSError:
                continue
        return entries[-limit:]

    def summary(self, day: str | None = None) -> dict[str, Any]:
        """Counts entries by event and by tool for a quick overview."""
        entries = self.read_entries(day, limit=100_000)
        by_event: dict[str, int] = {}
        by_tool: dict[str, int] = {}
        failures = 0
        for entry in entries:
            event = str(entry.get("event") or "?")
            by_event[event] = by_event.get(event, 0) + 1
            tool = entry.get("tool")
            if isinstance(tool, str):
                by_tool[tool] = by_tool.get(tool, 0) + 1
            if entry.get("ok") is False or entry.get("decision") == "deny":
                failures += 1
        return {
            "entries": len(entries),
            "by_event": by_event,
            "by_tool": by_tool,
            "failures": failures,
            "dir": str(self.dir),
        }


def default_audit_log(workspace: Path, config: dict[str, Any] | None = None) -> AuditLog:
    """Builds a log honouring `audit_log` (default on) from the config."""
    config = config or {}
    enabled = config.get("audit_log")
    if enabled is None:
        enabled = True
    return AuditLog(workspace, enabled=bool(enabled) and os.environ.get("RBIT_AUDIT_LOG", "1") != "0")

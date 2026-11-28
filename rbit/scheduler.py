"""Persistent scheduled prompts (`.rbit/schedules.json`)."""

from __future__ import annotations

import contextlib
import json
import os
import re
import threading
import time
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import lockfile
from .models import short_id


def _now() -> float:
    return time.time()


LOCK_MAX_AGE = 6 * 3600.0


def acquire_lock(lock_path: Path, *, max_age: float = LOCK_MAX_AGE) -> bool:
    """Create an exclusive lock file holding our PID.

    A lock whose PID is dead, or that is older than `max_age`, is stale and is replaced.
    """
    from .service import pid_alive

    try:
        acquired, _other = lockfile.acquire(lock_path, pid_alive, max_age=max_age)
    except OSError:
        return False
    return acquired


#: Limits for what a schedule may hold (the HTTP API is reachable by paired clients).
MAX_PROMPT_CHARS = 8000
MAX_SCHEDULES = 100
VALID_AGENTS = frozenset({"build", "plan", "ask", "debug", "review", "autopilot"})


class Scheduler:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace.resolve()
        self.path = self.workspace / ".rbit" / "schedules.json"

    _thread_lock = threading.RLock()  # the HTTP server handles requests on threads

    def load(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(data, list):
            return []
        return [entry for entry in data if isinstance(entry, dict)]  # a hand-edited junk entry must not break listing

    def save(self, entries: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")  # unique per call
        try:
            tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)  # atomic: readers never see a half-written file
        finally:
            tmp.unlink(missing_ok=True)

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        """Serialises read-modify-write cycles between threads and between processes (the
        `run-due` runner's `mark_run` against an `add` from the HTTP server)."""
        from .service import pid_alive

        lock = self.path.with_name(f"{self.path.name}.lock")
        with self._thread_lock:
            held = False
            for _ in range(100):  # up to ~10 s
                try:
                    held, _other = lockfile.acquire(lock, pid_alive, max_age=30.0)
                except OSError as exc:  # cannot lock at all (read-only directory...)
                    raise TimeoutError(f"cannot lock the schedule store: {exc}") from exc
                if held:
                    break
                time.sleep(0.1)
            if not held:
                raise TimeoutError(f"the schedule store is busy (lock {lock.name}); try again")
            try:
                yield
            finally:
                try:  # never remove a lock another process has meanwhile taken over as stale
                    if int(lock.read_text(encoding="utf-8").strip() or 0) == os.getpid():
                        lock.unlink()
                except (OSError, ValueError):
                    pass

    @staticmethod
    def next_run(spec: str, *, after: float | None = None) -> float | None:
        """Parses `every 30m`, `daily HH:MM`, or an ISO datetime into epoch seconds."""
        base = after if after is not None else _now()
        value = spec.strip().lower()
        match = re.fullmatch(r"every\s+(\d{1,9})\s*([smhd])", value)
        if match:
            amount = int(match.group(1))
            if amount < 1:
                return None
            unit = {"s": 1, "m": 60, "h": 3600, "d": 86400}[match.group(2)]
            return Scheduler._within_horizon(base + amount * unit, base)
        match = re.fullmatch(r"daily\s+(\d{1,2}):(\d{2})", value)
        if match:
            if int(match.group(1)) > 23 or int(match.group(2)) > 59:
                return None
            # naive local wall-clock time: adding a day keeps "09:00" at 09:00 across a DST change
            now = datetime.fromtimestamp(base)
            target = now.replace(hour=int(match.group(1)), minute=int(match.group(2)), second=0, microsecond=0)
            if target.timestamp() <= base:
                target += timedelta(days=1)
            return target.timestamp()
        try:
            return Scheduler._within_horizon(datetime.fromisoformat(spec.strip()).timestamp(), base)
        except (ValueError, OverflowError, OSError):
            pass
        cron = spec.strip().split()
        if len(cron) == 5:
            return Scheduler._next_cron(cron, base)
        return None

    #: A schedule further away than this is a typo (`every 99999999999d`), not a plan.
    MAX_HORIZON_SECONDS = 10 * 366 * 86400.0

    @staticmethod
    def _within_horizon(when: float, base: float) -> float | None:
        if when != when or when - base > Scheduler.MAX_HORIZON_SECONDS:
            return None
        try:
            datetime.fromtimestamp(when)  # must be representable (describe() prints it)
        except (OverflowError, OSError, ValueError):
            return None
        return when

    @staticmethod
    def _cron_field(field: str, value: int, *, minimum: int, maximum: int) -> bool:
        for part in field.split(","):
            part = part.strip()
            step = 1
            if "/" in part:
                part, step_text = part.split("/", 1)
                try:
                    step = max(1, int(step_text))
                except ValueError:
                    continue
            if part == "*":
                start, end = minimum, maximum
            elif "-" in part:
                try:
                    start_text, end_text = part.split("-", 1)
                    start, end = int(start_text), int(end_text)
                except ValueError:
                    continue
            else:
                try:
                    start = end = int(part)
                except ValueError:
                    continue
            if start <= value <= end and (value - start) % step == 0:
                return True
        return False

    @staticmethod
    def _next_cron(fields: list[str], base: float) -> float | None:
        minute, hour, day, month, weekday = fields
        # naive local wall-clock time: DST changes cannot shift a "09:00" job by an hour
        current = datetime.fromtimestamp(base).replace(second=0, microsecond=0) + timedelta(minutes=1)
        limit = current + timedelta(days=366)
        day_restricted = day.strip() != "*"
        weekday_restricted = weekday.strip() != "*"
        field = Scheduler._cron_field
        for spec_field, low, high in ((minute, 0, 59), (hour, 0, 23), (month, 1, 12)):
            if not any(field(spec_field, value, minimum=low, maximum=high) for value in range(low, high + 1)):
                return None  # e.g. minute `99`: no value in range can ever match
        while current < limit:
            cron_wd = (current.weekday() + 1) % 7  # 0 = Sunday
            day_ok = field(day, current.day, minimum=1, maximum=31)
            weekday_ok = field(weekday, cron_wd, minimum=0, maximum=7) or (
                cron_wd == 0 and field(weekday, 7, minimum=0, maximum=7)
            )
            if day_restricted and weekday_restricted:
                date_ok = day_ok or weekday_ok  # classic cron: either field may match
            else:
                date_ok = day_ok and weekday_ok
            if not (date_ok and field(month, current.month, minimum=1, maximum=12)):
                # not today: jump to the next midnight (a never-matching spec costs ~366 steps, not 527k)
                current = (current + timedelta(days=1)).replace(hour=0, minute=0)
            elif not field(hour, current.hour, minimum=0, maximum=23):
                current = (current + timedelta(hours=1)).replace(minute=0)
            elif not field(minute, current.minute, minimum=0, maximum=59):
                current += timedelta(minutes=1)
            else:
                candidate = current.timestamp()
                if candidate > base:
                    return candidate
                # the repeated hour of a DST fall-back resolves to its first pass: never return the past
                current += timedelta(minutes=1)
        return None

    def add(self, prompt: str, spec: str, *, name: str = "", model: str = "", agent: str = "build", unattended: bool = True) -> tuple[dict[str, Any] | None, str]:
        prompt = prompt.strip()
        if not prompt:
            return None, "prompt is required"
        if len(prompt) > MAX_PROMPT_CHARS:
            return None, f"prompt is too long ({len(prompt)} > {MAX_PROMPT_CHARS} characters)"
        agent = (agent or "build").strip().lower()
        if agent not in VALID_AGENTS:
            return None, f"unknown agent {agent!r} (use one of: {', '.join(sorted(VALID_AGENTS))})"
        model = (model or "").strip()
        if len(model) > 200 or any(ch.isspace() for ch in model):
            return None, "invalid model id"
        name = " ".join((name or "").split())[:80]
        next_run = self.next_run(spec)
        if next_run is None:
            return None, f"invalid schedule: {spec!r} (use 'every 30m', 'daily 09:30', or ISO datetime)"
        with self._locked():
            return self._add_locked(prompt, spec, name, model, agent, unattended, next_run)

    def _add_locked(
        self, prompt: str, spec: str, name: str, model: str, agent: str, unattended: bool, next_run: float
    ) -> tuple[dict[str, Any] | None, str]:
        entries = self.load()
        if len(entries) >= MAX_SCHEDULES:
            return None, f"too many schedules (limit {MAX_SCHEDULES}); remove one first"
        entry = {
            "id": short_id(),
            "name": (name or prompt[:40]).strip(),
            "prompt": prompt,
            "schedule": spec.strip(),
            "model": model,
            "agent": agent,
            "enabled": True,
            "unattended": unattended,
            "created_at": _now(),
            "last_run": None,
            "next_run": next_run,
        }
        entries.append(entry)
        self.save(entries)
        return entry, ""

    def remove(self, target: str) -> bool:
        with self._locked():
            return self._remove_locked(target)

    def _remove_locked(self, target: str) -> bool:
        entries = self.load()
        index = next((i for i, entry in enumerate(entries) if entry.get("id") == target), None)
        if index is None:
            index = next((i for i, entry in enumerate(entries) if entry.get("name") == target), None)
        if index is None:
            return False
        self.save(entries[:index] + entries[index + 1 :])  # exactly one entry
        return True

    def due(self, now: float | None = None) -> list[dict[str, Any]]:
        current = now if now is not None else _now()
        due = []
        for entry in self.load():
            try:
                if entry.get("enabled", True) and float(entry.get("next_run") or 0) <= current:
                    due.append(entry)
            except (TypeError, ValueError):
                continue  # a hand-edited `next_run` must not stop the other schedules
        return due

    def mark_run(self, entry_id: str, *, next_run: float | None) -> None:
        with self._locked():
            self._mark_run_locked(entry_id, next_run)

    def _mark_run_locked(self, entry_id: str, next_run: float | None) -> None:
        entries = self.load()
        for entry in entries:
            if entry.get("id") == entry_id:
                entry["last_run"] = _now()
                if next_run is None:
                    entry["enabled"] = False
                else:
                    entry["next_run"] = next_run
                break
        self.save(entries)

    def describe(self) -> list[str]:
        rows = []
        for entry in self.load():
            state = "enabled" if entry.get("enabled", True) else "done"
            when = "-"
            try:
                if entry.get("next_run"):
                    when = datetime.fromtimestamp(float(entry["next_run"])).strftime("%Y-%m-%d %H:%M")
            except (TypeError, ValueError, OverflowError, OSError):
                when = "?"
            rows.append(f"{entry.get('id')}  [{state}]  {entry.get('name')}  ({entry.get('schedule')})  next={when}")
        return rows

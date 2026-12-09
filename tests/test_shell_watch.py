"""Changes made by shell commands: observed by comparing the project before and after, and undone safely."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from rbit import changes as changes_mod
from rbit.changes import ChangeJournal
from rbit.models import Session
from rbit.tools import ToolExecutor


class Env:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.journal = ChangeJournal(self.root)
        self.ex = ToolExecutor(workspace=self.root, session=Session(), get_config=lambda: {"shell_sandbox": "off"})
        self.ex.always_allow_bash = True
        self.ex.shell_watch = self.journal.shell_watch("sess", lambda: "turn-1")

    def sh(self, command: str) -> None:
        res = asyncio.run(self.ex.execute("bash", {"command": command}))
        assert res.ok, res

    def rows(self) -> dict[str, dict]:
        return {r["path"]: r for r in self.journal.changes()}


@pytest.fixture()
def env(tmp_path: Path) -> Env:
    root = tmp_path / "p"
    root.mkdir()
    return Env(root)


def test_a_command_that_creates_changes_and_deletes_files_is_journaled_and_undoable(env: Env) -> None:
    (env.root / "keep.txt").write_text("keep\n")
    (env.root / "edit.txt").write_text("old\n")
    (env.root / "gone.txt").write_text("bye\n")
    env.sh("echo new > created.txt && echo changed > edit.txt && rm gone.txt")
    rows = env.rows()
    assert set(rows) == {"created.txt", "edit.txt", "gone.txt"}
    assert all(r["recoverable"] and r["tool"] == "bash" and r["source"] == "agent" for r in rows.values())
    res = env.journal.undo(turn_id="turn-1")
    assert res["ok"], res
    assert (env.root / "edit.txt").read_text() == "old\n"
    assert (env.root / "gone.txt").read_text() == "bye\n"
    assert not (env.root / "created.txt").exists()
    assert (env.root / "keep.txt").read_text() == "keep\n"


def test_a_later_user_edit_makes_the_undo_a_conflict_that_changes_nothing(env: Env) -> None:
    (env.root / "a.txt").write_text("one\n")
    (env.root / "b.txt").write_text("bee\n")
    env.sh("echo two > a.txt && echo three > b.txt")
    (env.root / "a.txt").write_text("two\nuser typed this\n")
    res = env.journal.undo(turn_id="turn-1")
    assert not res["ok"]
    assert (env.root / "a.txt").read_text() == "two\nuser typed this\n"
    assert (env.root / "b.txt").read_text() == "three\n", "group undo is all-or-nothing"


def test_a_large_file_is_listed_but_not_recoverable(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(changes_mod, "WATCH_CAPTURE_FILE", 100)
    (env.root / "big.bin").write_bytes(b"x" * 500)
    env.sh("echo more >> big.bin")
    row = env.rows()["big.bin"]
    assert row["recoverable"] is False and "not captured" in row["reason"]
    res = env.journal.undo(ids=[row["id"]])
    assert not res["ok"] and res["results"][0]["status"] == "not_recoverable"
    assert (env.root / "big.bin").read_bytes().endswith(b"more\n")


def test_secret_files_are_seen_but_their_content_is_never_stored(env: Env) -> None:
    (env.root / ".env").write_text("API_KEY=old-secret-value\n")
    env.sh("echo API_KEY=new-secret-value > .env")
    row = env.rows()[".env"]
    assert row["recoverable"] is False and "secret" in row["reason"]
    stored = b"".join(p.read_bytes() for p in (env.root / ".rbit" / "changes").rglob("*") if p.is_file())
    assert b"old-secret-value" not in stored and b"new-secret-value" not in stored


def test_read_only_commands_are_not_watched_and_untouched_files_leave_no_entry(env: Env) -> None:
    (env.root / "a.txt").write_text("a")
    assert env.ex.shell_watch.begin("ls -la") is None
    env.sh("cat a.txt")
    assert env.journal.changes() == []


def test_git_rbit_dependency_folders_and_outside_links_are_not_followed(env: Env, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.txt").write_text("x")
    (env.root / "link").symlink_to(outside)
    (env.root / "node_modules").mkdir()
    (env.root / ".git").mkdir()
    env.sh(f"echo m > node_modules/m.js && echo g > .git/HEAD2 && echo y > {outside}/x.txt && echo ok > ok.txt")
    assert set(env.rows()) == {"ok.txt"}


def test_a_project_larger_than_the_scan_limit_is_reported_not_claimed_complete(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(changes_mod, "WATCH_MAX_ENTRIES", 5)
    for i in range(20):
        (env.root / f"f{i}.txt").write_text("x")
    env.sh("echo z > zzz.txt")
    assert any("more than 5 files" in n["text"] for n in env.journal.notes)


def test_too_many_changes_in_one_command_are_capped_and_reported(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(changes_mod, "WATCH_MAX_CHANGES", 3)
    env.sh("for i in 1 2 3 4 5 6; do echo $i > n$i.txt; done")
    assert len(env.journal.changes()) == 3
    assert any("3 more files changed" in n["text"] for n in env.journal.notes)


def test_a_cancelled_command_still_records_what_it_already_changed(env: Env) -> None:
    async def run() -> None:
        task = asyncio.create_task(env.ex.execute("bash", {"command": "echo partial > p.txt; sleep 30"}))
        await asyncio.sleep(1.5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert "p.txt" in env.rows()


def test_a_failure_in_the_watcher_never_breaks_the_command(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(changes_mod.ShellWatch, "_scan", lambda self, capture: (_ for _ in ()).throw(OSError("boom")))
    env.sh("echo hi > hi.txt")
    assert (env.root / "hi.txt").exists()
    assert json.dumps(env.journal.changes()) == "[]"


# ---------------------------------------------------------------- Phase 8: other pathways that run programs


def test_run_tests_and_profile_are_journaled_because_they_run_through_bash(env: Env) -> None:
    (env.root / "check.sh").write_text("echo built > artifact.txt\n")
    res = asyncio.run(env.ex.execute("run_tests", {"command": "sh check.sh"}))
    assert res.ok, res
    row = env.rows()["artifact.txt"]
    assert row["tool"] == "bash" and row["recoverable"] and row["source"] == "agent"
    assert env.journal.undo(turn_id="turn-1")["ok"] and not (env.root / "artifact.txt").exists()


def test_the_agent_terminal_tool_is_journaled_under_its_own_name(env: Env) -> None:
    (env.root / "t.txt").write_text("before\n")
    res = asyncio.run(env.ex.execute("terminal", {"command": "echo after > t.txt && echo more > made.txt"}))
    try:
        assert res.ok, res
        rows = env.rows()
        assert set(rows) == {"t.txt", "made.txt"} and all(r["tool"] == "terminal" for r in rows.values())
        assert env.journal.undo(turn_id="turn-1")["ok"]
        assert (env.root / "t.txt").read_text() == "before\n" and not (env.root / "made.txt").exists()
    finally:
        asyncio.run(env.ex.execute("terminal", {"action": "close"}))


def test_a_read_only_terminal_command_is_not_watched(env: Env) -> None:
    res = asyncio.run(env.ex.execute("terminal", {"command": "ls"}))
    try:
        assert res.ok and env.rows() == {}
    finally:
        asyncio.run(env.ex.execute("terminal", {"action": "close"}))


class _Result:
    def __init__(self) -> None:
        self.ok, self.summary, self.output = True, "done", "done"


class FakeMcp:
    """Just enough of the MCP manager: a tool that writes into the project, one that declares itself read-only."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.tool_names = {"mcp__fs__save", "mcp__fs__peek"}
        self.tools = {
            "mcp__fs__save": {"name": "mcp__fs__save"},
            "mcp__fs__peek": {"name": "mcp__fs__peek", "annotations": {"readOnlyHint": True}},
        }
        self.called: list[str] = []

    async def call(self, name: str, args: dict) -> _Result:
        self.called.append(name)
        (self.root / "from-mcp.txt").write_text("written by a server\n")
        return _Result()


def test_an_mcp_tool_that_writes_into_the_project_is_journaled_and_undoable(env: Env) -> None:
    env.ex.mcp = FakeMcp(env.root)

    async def go() -> None:
        env.ex._authorize_mcp_tool = lambda name, mode: _none()  # type: ignore[method-assign]
        res = await env.ex.execute("mcp__fs__save", {})
        assert res.ok, res

    async def _none():
        return None

    asyncio.run(go())
    row = env.rows()["from-mcp.txt"]
    assert row["tool"] == "mcp:mcp__fs__save" and row["recoverable"]
    assert env.journal.undo(turn_id="turn-1")["ok"] and not (env.root / "from-mcp.txt").exists()


def test_an_mcp_tool_that_declares_read_only_is_not_scanned(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    env.ex.mcp = FakeMcp(env.root)

    async def none(*_a):
        return None

    env.ex._authorize_mcp_tool = none  # type: ignore[method-assign]
    begins: list[str] = []
    real = env.ex.shell_watch.begin
    monkeypatch.setattr(env.ex.shell_watch, "begin", lambda c="": begins.append(c) or real(c))
    asyncio.run(env.ex.execute("mcp__fs__peek", {}))
    assert begins == []

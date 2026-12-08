"""Journal of file changes and safe undo, driven by the real file tools of `ToolExecutor`."""

from __future__ import annotations

from pathlib import Path

import pytest

from rbit.changes import MAX_BLOB, ChangeError, ChangeJournal
from rbit.models import Session
from rbit.tools import ToolExecutor


class Env:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.journal = ChangeJournal(self.root)
        self.turn = "turn-1"
        self.ex = ToolExecutor(workspace=self.root, session=Session(), get_config=dict)
        self.ex.change_recorder = self.journal.recorder("sess-1", lambda: self.turn)

    def write(self, rel: str, content: str) -> None:
        r = self.ex._tool_write({"filePath": rel, "content": content})
        assert r.ok, r

    def edit(self, rel: str, old: str, new: str) -> None:
        r = self.ex._tool_edit({"filePath": rel, "oldString": old, "newString": new})
        assert r.ok, r

    def read(self, rel: str) -> str:
        return (self.root / rel).read_text()


@pytest.fixture()
def env(tmp_path: Path) -> Env:
    root = tmp_path / "p"
    root.mkdir()
    return Env(root)


def ids(env: Env, **kw) -> list[str]:
    return [c["id"] for c in env.journal.changes(**kw)]


def test_agent_edits_are_journaled_with_who_what_and_state(env: Env) -> None:
    (env.root / "a.txt").write_text("one\n")
    env.write("a.txt", "two\n")
    env.write("new.txt", "fresh\n")
    rows = env.journal.changes()
    assert [r["path"] for r in rows] == ["new.txt", "a.txt"]  # newest first
    a = rows[1]
    assert (a["source"], a["tool"], a["session_id"], a["turn_id"], a["existed_before"], a["state"]) == ("agent", "write", "sess-1", "turn-1", True, "applied")
    assert rows[0]["existed_before"] is False
    d = env.journal.detail(a["id"])
    assert (d["before"]["text"], d["after"]["text"], d["current"]["text"]) == ("one\n", "two\n", "two\n")


def test_journal_survives_a_restart_of_the_process(env: Env) -> None:
    env.write("a.txt", "x\n")
    again = ChangeJournal(env.root)  # a new process: the in-memory undo stack of ToolExecutor would be gone
    assert [c["path"] for c in again.changes()] == ["a.txt"]
    assert again.detail(again.changes()[0]["id"])["after"]["text"] == "x\n"


def test_undo_one_change_restores_the_exact_previous_bytes(env: Env) -> None:
    (env.root / "a.txt").write_bytes(b"line1\r\nline2\r\n")
    env.edit("a.txt", "line2", "LINE2")
    cid = ids(env)[0]
    out = env.journal.undo(ids=[cid])
    assert out["ok"] and out["results"][0]["status"] == "undone"
    assert (env.root / "a.txt").read_bytes() == b"line1\r\nline2\r\n"  # CRLF and all
    assert env.journal.changes()[0]["state"] == "undone"
    assert env.journal.undo(ids=[cid])["results"][0]["status"] == "already_undone"


def test_undo_of_a_created_file_deletes_it_only_when_it_is_still_what_the_agent_wrote(env: Env) -> None:
    env.write("made.txt", "agent\n")
    env.journal.undo(ids=ids(env))
    assert not (env.root / "made.txt").exists()
    env.write("made2.txt", "agent\n")
    (env.root / "made2.txt").write_text("agent\nplus my own work\n")
    out = env.journal.undo(ids=ids(env)[:1])
    assert out["results"][0]["status"] == "conflict"
    assert env.read("made2.txt") == "agent\nplus my own work\n"  # the user's file is never deleted


def test_a_change_made_after_the_agent_is_a_conflict_and_nothing_is_overwritten(env: Env) -> None:
    (env.root / "a.txt").write_text("one\ntwo\n")
    env.edit("a.txt", "one", "ONE")
    (env.root / "a.txt").write_text("ONE\ntwo\nmy line\n")  # the user kept working
    out = env.journal.undo(ids=ids(env))
    assert out["ok"] is False and out["applied"] == 0
    r = out["results"][0]
    assert r["status"] == "conflict" and "overwrite" in r["message"]
    assert env.read("a.txt") == "ONE\ntwo\nmy line\n"
    d = env.journal.detail(r["id"])  # the three versions are available for a manual merge
    assert (d["before"]["text"], d["after"]["text"], d["current"]["text"]) == ("one\ntwo\n", "ONE\ntwo\n", "ONE\ntwo\nmy line\n")
    assert d["state"] == "changed"


def test_user_edits_to_other_files_are_untouched_by_an_undo(env: Env) -> None:
    (env.root / "agent.txt").write_text("a\n")
    (env.root / "mine.txt").write_text("m\n")
    env.edit("agent.txt", "a", "A")
    (env.root / "mine.txt").write_text("m edited\n")
    (env.root / "untracked-notes.md").write_text("my notes")
    env.journal.undo(ids=ids(env))
    assert env.read("agent.txt") == "a\n"
    assert env.read("mine.txt") == "m edited\n" and env.read("untracked-notes.md") == "my notes"


def test_undo_a_whole_turn_in_reverse_order_even_with_repeated_edits_of_one_file(env: Env) -> None:
    (env.root / "a.txt").write_text("start\n")
    env.write("a.txt", "step1\n")
    env.write("a.txt", "step2\n")
    env.write("b.txt", "new\n")
    out = env.journal.undo(turn_id="turn-1")
    assert out["ok"] and out["applied"] == 3
    assert env.read("a.txt") == "start\n" and not (env.root / "b.txt").exists()


def test_other_turns_are_not_part_of_a_turn_undo(env: Env) -> None:
    env.write("one.txt", "1\n")
    env.turn = "turn-2"
    env.write("two.txt", "2\n")
    env.journal.undo(turn_id="turn-2")
    assert (env.root / "one.txt").exists() and not (env.root / "two.txt").exists()


def test_undoing_an_older_change_while_a_later_one_exists_is_a_conflict(env: Env) -> None:
    (env.root / "a.txt").write_text("0\n")
    env.write("a.txt", "1\n")
    env.write("a.txt", "2\n")
    older = ids(env)[1]
    out = env.journal.undo(ids=[older])
    assert out["results"][0]["status"] == "conflict" and env.read("a.txt") == "2\n"


def test_a_group_with_one_conflict_applies_nothing_unless_partial_is_asked(env: Env) -> None:
    (env.root / "a.txt").write_text("a\n")
    (env.root / "b.txt").write_text("b\n")
    env.edit("a.txt", "a", "A")
    env.edit("b.txt", "b", "B")
    (env.root / "a.txt").write_text("user changed it\n")
    out = env.journal.undo(turn_id="turn-1")
    assert out["ok"] is False and out["applied"] == 0
    assert {r["path"]: r["status"] for r in out["results"]} == {"b.txt": "skipped", "a.txt": "conflict"}
    assert env.read("b.txt") == "B\n"  # all or nothing
    part = env.journal.undo(turn_id="turn-1", partial=True)
    assert part["applied"] == 1 and env.read("b.txt") == "b\n" and env.read("a.txt") == "user changed it\n"


def test_secret_files_are_listed_but_never_stored_or_undone(env: Env) -> None:
    env.write(".env", "TOKEN=hunter2\n")
    c = env.journal.changes()[0]
    assert c["recoverable"] is False and "secret" in c["reason"]
    blobs = list((env.root / ".rbit" / "changes").rglob("*"))
    assert not any(b.is_file() and b"hunter2" in b.read_bytes() for b in blobs)
    assert "hunter2" not in (env.root / ".rbit" / "changes" / "journal.jsonl").read_text()
    out = env.journal.undo(ids=[c["id"]])
    assert out["results"][0]["status"] == "not_recoverable" and env.read(".env") == "TOKEN=hunter2\n"
    d = env.journal.detail(c["id"])
    assert d["before"].get("unavailable") and d["after"]["text"] == ""


def test_huge_files_are_not_stored(env: Env) -> None:
    env.write("big.txt", "x" * (MAX_BLOB + 10))
    c = env.journal.changes()[0]
    assert c["recoverable"] is False and "MiB" in c["reason"]
    assert env.journal.undo(ids=[c["id"]])["results"][0]["status"] == "not_recoverable"


def test_user_saves_are_recorded_but_cannot_be_undone_through_the_agent_journal(env: Env) -> None:
    (env.root / "a.txt").write_text("v1\n")
    env.journal.record(session_id="", turn_id="", source="user", tool="editor", path=env.root / "a.txt", before=b"v0\n", after=b"v1\n")
    c = env.journal.changes(source="user")[0]
    assert env.journal.undo(ids=[c["id"]])["results"][0]["status"] == "not_undoable"
    assert env.read("a.txt") == "v1\n"
    assert env.journal.source_of("a.txt") == "user"


def test_source_of_tells_agent_user_and_external_apart(env: Env) -> None:
    (env.root / "a.txt").write_text("0\n")
    env.write("a.txt", "agent\n")
    assert env.journal.source_of("a.txt") == "agent"
    (env.root / "a.txt").write_text("someone else\n")
    assert env.journal.source_of("a.txt") == "external"
    assert env.journal.source_of("never-journaled.txt") == "external"


def test_paths_outside_the_project_and_git_internals_are_not_journaled(env: Env, tmp_path: Path) -> None:
    out = env.journal.record(session_id="s", turn_id="t", source="agent", tool="write", path=tmp_path / "elsewhere.txt", before=None, after=b"x")
    assert out is None
    (env.root / ".git").mkdir()
    assert env.journal.record(session_id="s", turn_id="t", source="agent", tool="write", path=env.root / ".git" / "hook", before=None, after=b"x") is None


def test_unknown_ids_and_empty_requests_are_structured_errors(env: Env) -> None:
    with pytest.raises(ChangeError) as e:
        env.journal.undo(ids=["nope"])
    assert e.value.status == 404
    with pytest.raises(ChangeError):
        env.journal.undo(turn_id="no-such-turn")


def test_a_torn_journal_line_is_ignored_and_the_rest_survives(env: Env) -> None:
    env.write("a.txt", "x\n")
    with (env.root / ".rbit" / "changes" / "journal.jsonl").open("a") as fh:
        fh.write('{"id": "broken", "seq":')
    assert len(ChangeJournal(env.root).changes()) == 1


def test_a_failing_recorder_never_breaks_the_edit(env: Env) -> None:
    def boom(_snap: object) -> None:
        raise RuntimeError("disk full")

    env.ex.change_recorder = boom
    env.write("ok.txt", "still written\n")
    assert env.read("ok.txt") == "still written\n"

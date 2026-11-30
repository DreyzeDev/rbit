"""The agent's question dialog and plans-as-files."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from rich.console import Console
from textual.widgets import Input, OptionList

from rbit.agent import MODE_NOTES
from rbit.app import RbitApp
from rbit.models import Session, ToolCallRecord
from rbit.modals import QuestionModal
from rbit.storage import StorageManager
from rbit.tools import ToolExecutor
from rbit.widgets import ToolCallCard

SIZE = (110, 36)


async def _ask(app: RbitApp, modal: QuestionModal) -> asyncio.Task:
    task = asyncio.ensure_future(app.push_screen_wait(modal))
    await asyncio.sleep(0.2)
    return task


@pytest.mark.asyncio
async def test_question_modal_number_keys_pick_a_choice(tmp_path: Path) -> None:
    app = RbitApp(workspace=tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        done: list[str | None] = []
        app.push_screen(QuestionModal("Which one?", ["alpha", "beta", "gamma"]), done.append)
        await pilot.pause(0.2)
        assert not app.screen.query_one("#question-input", Input).display  # hidden while choices exist
        await pilot.press("2")
        await pilot.pause(0.2)
        assert done == ["beta"]


@pytest.mark.asyncio
async def test_question_modal_enter_picks_highlighted_and_custom_answer_flow(tmp_path: Path) -> None:
    app = RbitApp(workspace=tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        done: list[str | None] = []
        app.push_screen(QuestionModal("Which one?", ["alpha", "beta"]), done.append)
        await pilot.pause(0.2)
        await pilot.press("down", "enter")
        await pilot.pause(0.2)
        assert done == ["beta"]
        done.clear()
        app.push_screen(QuestionModal("Which one?", ["alpha", "beta"]), done.append)
        await pilot.pause(0.2)
        await pilot.press("h", "i")  # typing starts a custom answer
        await pilot.pause(0.2)
        field = app.screen.query_one("#question-input", Input)
        assert field.display and field.value == "hi"
        await pilot.press("escape")  # back to the list, not out of the dialog
        await pilot.pause(0.2)
        assert not app.screen.query_one("#question-input", Input).display and not done
        await pilot.press("escape")  # skip
        await pilot.pause(0.2)
        assert done == [None]


@pytest.mark.asyncio
async def test_question_modal_without_choices_is_a_plain_text_field(tmp_path: Path) -> None:
    app = RbitApp(workspace=tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        done: list[str | None] = []
        app.push_screen(QuestionModal("Your name?", []), done.append)
        await pilot.pause(0.2)
        assert not app.screen.query(OptionList)
        for key in "bob":
            await pilot.press(key)
        await pilot.press("enter")
        await pilot.pause(0.2)
        assert done == ["bob"]


def test_plan_tool_saves_a_markdown_file_and_does_not_touch_project_files(tmp_path: Path) -> None:
    ex = ToolExecutor(workspace=tmp_path, session=Session(), storage=StorageManager(tmp_path), get_config=lambda: {})

    def run(args, mode="plan"):
        return asyncio.run(ex.execute("plan", args, agent_mode=mode))

    res = run({"title": "Add dark mode", "content": "## Steps\n- [ ] colours\n- [ ] toggle\n1. test"})
    assert res.ok and res.summary.startswith("plan saved: .rbit/plans/") and "3 step(s)" in res.output
    saved = next((tmp_path / ".rbit" / "plans").glob("*-add-dark-mode.md"))
    assert saved.read_text().startswith("# Add dark mode") and "- [ ] toggle" in saved.read_text()
    assert [p.name for p in tmp_path.iterdir()] == [".rbit"]  # only the plans folder appeared
    listed = run({"action": "list"})
    assert saved.name in listed.output
    assert "colours" in run({"action": "read", "file": saved.name}).output
    revised = run({"title": "x", "content": "# New\n- [ ] only", "file": saved.name})
    assert revised.ok and saved.read_text().startswith("# New")
    assert not run({"action": "read", "file": "../../etc/passwd"}).ok
    assert not run({"content": "x", "file": "nope.md"}).ok and not run({"content": ""}).ok
    again = run({"title": "Add dark mode", "content": "other"})
    assert again.ok and len(list((tmp_path / ".rbit" / "plans").glob("*.md"))) == 2  # no overwrite by title
    secret = run({"title": "keys", "content": "token: ghp_" + "a" * 36})
    assert not secret.ok  # the secret guard applies to plan files too


def test_plan_tool_is_blocked_in_a_read_only_session_but_listing_works(tmp_path: Path) -> None:
    ex = ToolExecutor(workspace=tmp_path, session=Session(), storage=StorageManager(tmp_path), get_config=lambda: {})
    ex.session_readonly = True
    assert "read-only" in asyncio.run(ex.execute("plan", {"title": "t", "content": "c"})).summary
    assert asyncio.run(ex.execute("plan", {"action": "list"})).ok


def test_plan_mode_prompt_asks_for_a_file_not_a_chat_block() -> None:
    note = MODE_NOTES["plan"]
    assert "`plan` tool" in note and ".rbit/plans" in note and "Do not paste the plan into the chat" in note


def _render(rec: ToolCallRecord, expanded: bool = False) -> str:
    card = ToolCallCard(rec)
    card.expanded = expanded
    console = Console(width=100, record=True, file=open("/dev/null", "w"))
    console.print(card.render())
    return console.export_text()


def test_plan_and_question_cards_are_one_tidy_line() -> None:
    plan = ToolCallRecord(id="1", name="plan", arguments={"title": "t", "content": "# T\n- [ ] a\n- [ ] b"},
                          status="success", summary="plan saved: .rbit/plans/20260101-1200-t.md")
    assert _render(plan).strip() == "≡ Plan .rbit/plans/20260101-1200-t.md"
    assert "- [ ] a" in _render(plan, expanded=True)
    ask = ToolCallRecord(id="2", name="question", arguments={"question": "Which   database\nshould we use?", "options": ["a", "b"]},
                         status="success", summary="answer received", output="Postgres")
    text = _render(ask)
    assert text.splitlines()[0].strip() == "? Which database should we use?" and "→ Postgres" in text
    skipped = ToolCallRecord(id="3", name="question", arguments={"question": "Q?"}, status="error", summary="question cancelled")
    assert "(question cancelled)" in _render(skipped) and "→" not in _render(skipped)


@pytest.mark.asyncio
async def test_plans_command_lists_and_opens_saved_plans_and_execute_uses_the_newest(tmp_path: Path) -> None:
    from rbit.modals import PlanViewerModal

    plans = tmp_path / ".rbit" / "plans"
    plans.mkdir(parents=True)
    (plans / "20260101-1000-old.md").write_text("# Old\n- [ ] a\n")
    (plans / "20260102-1000-new.md").write_text("# New\n- [ ] b\n")
    app = RbitApp(workspace=tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        notices: list[str] = []
        app._post_notice = lambda text, **kw: notices.append(text)  # type: ignore[method-assign]
        app._cmd_plans("")
        assert "1. .rbit/plans/20260102-1000-new.md" in notices[-1] and "2. .rbit/plans/20260101-1000-old.md" in notices[-1]
        app._cmd_plans("2")
        await pilot.pause(0.2)
        assert isinstance(app.screen, PlanViewerModal) and app.screen.plan_name == "20260101-1000-old.md"
        await pilot.press("escape")
        await pilot.pause(0.2)
        app._cmd_plans("nope")
        assert "No plan `nope`" in notices[-1]
        sent: list[str] = []
        app._submit_prompt = sent.append  # type: ignore[method-assign]
        app._cmd_execute("")
        assert "20260102-1000-new.md" in sent[0] and "action=read" in sent[0]

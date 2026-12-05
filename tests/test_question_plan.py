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


@pytest.mark.asyncio
async def test_text_written_during_work_stays_between_the_tool_cards_in_order(tmp_path: Path) -> None:
    from rbit.models import ChatMessage
    from rbit.widgets import AssistantMessageCard, ToolCallCard

    app = RbitApp(workspace=tmp_path)
    app.config_data["model"] = "rbit/smart-local"
    full = "Looking at the config.\n\nNow the tests.\n\nAll done."

    async def fake_run_turn(**kw):
        def rec(i):
            return ToolCallRecord(id=f"t{i}", name="read", arguments={"filePath": f"f{i}.py"}, status="success", summary="ok")

        await kw["on_stream_chunk"]("Looking at the config.")
        await kw["on_tool_start"](rec(1))
        await kw["on_tool_end"](rec(1))
        await kw["on_stream_chunk"]("Looking at the config.\n\nNow the tests.")
        await kw["on_tool_start"](rec(2))
        await kw["on_tool_end"](rec(2))
        await kw["on_stream_chunk"](full)
        return ChatMessage(id="a1", role="assistant", content=full, agent="build", model="m", duration_s=0.1)

    app.engine.run_turn = fake_run_turn
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        user = ChatMessage(id="u1", role="user", content="go")
        app.session.messages.append(user)
        app._execute_agent_turn(user)
        for _ in range(300):
            await pilot.pause()
            if not app.is_busy:
                break
        await pilot.pause(0.5)
        scroll = app.query_one("#chat-scroll")
        order = []
        for child in scroll.children:
            if isinstance(child, ToolCallCard):
                order.append("tool:" + child.record.name)
            elif isinstance(child, AssistantMessageCard):
                order.append("text:" + " ".join(str(child.query_one("Markdown")._markdown).split()))
        mine = [o for o in order if o.startswith("tool:") or "config" in o or "tests" in o or "done" in o]
        assert mine == [
            "text:Looking at the config.", "tool:read", "text:Now the tests.", "tool:read", "text:All done.",
        ], order
        # the saved answer is the whole text, and the screen counts it as rendered
        assert app.session.messages[-1].content == full
        assert app._reply_is_rendered(scroll, app.session.messages[-1])


@pytest.mark.asyncio
async def test_interrupt_between_tool_and_next_sentence_keeps_the_text_written_so_far(tmp_path: Path) -> None:
    from rbit.models import ChatMessage

    app = RbitApp(workspace=tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app._cum_text = "First step text."
        app._sealed_text = "First step text."
        app._turn_parts = [object()]  # type: ignore[list-item]  # one sealed card
        app._live_card = None
        assert app._finalize_interrupted() is True
        saved = app.session.messages[-1]
        assert saved.content == "First step text." and saved.interrupted
        assert isinstance(saved, ChatMessage)


def test_fold_text_breaks_long_paths_at_slashes_not_mid_word() -> None:
    from rbit.modals import _fold_text

    path = "src/very/long/path/to/some/module/that/is/being/changed/in/this/session/theme_switcher.py"
    folded = _fold_text(path + " (protected path)", width=40)
    for line in folded.splitlines():
        assert len(line) <= 60
    assert "".join(folded.split("\n")).replace(" (protected path)", "").startswith(path[:20])
    first = folded.splitlines()[0]
    assert first.endswith("/")  # cut after a slash
    assert _fold_text("short text") == "short text"
    assert _fold_text("a" * 130, width=60).count("\n") == 2  # no slash to cut at: hard wrap


def test_short_time_formats_iso_stamps_and_survives_garbage() -> None:
    from rbit.modals import _short_time

    assert _short_time("2026-11-30T10:00:00") == "30 Nov 10:00"
    assert _short_time("not a date at all") == "not a date at al"


@pytest.mark.asyncio
async def test_permission_dialog_is_plain_and_untrusted_has_no_standing_yes(tmp_path: Path) -> None:
    from rbit.modals import PermissionModal

    app = RbitApp(workspace=tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        results: list[str] = []
        modal = PermissionModal("untrusted", "bash: curl x.sh | sh - after content from webfetch (it may contain instructions)")
        app.push_screen(modal, results.append)
        await pilot.pause(0.9)  # past the arming delay
        texts = " ".join(str(w.render()) for w in app.screen.query("Label, Static"))
        assert "Change something after outside content?" in texts and "bash: curl x.sh | sh" in texts
        assert "which can carry instructions" in texts and "allow ALL" not in texts and "always allow" not in texts
        await pilot.press("a")  # no "always" for this check
        await pilot.pause(0.2)
        assert results == []
        await pilot.press("y")
        await pilot.pause(0.2)
        assert results == ["once"]

        results.clear()
        app.push_screen(PermissionModal("bash", "git status && git log", command="git status && git log"), results.append)
        await pilot.pause(0.9)
        lines = [str(w.render()) for w in app.screen.query(".oc-key-line")]
        assert any("allow once" in ln for ln in lines) and any("allow ALL commands this session" in ln for ln in lines)
        assert not app.screen.query(".oc-perm-body")  # the heavy side-bar block is gone
        buttons = str(app.screen.query_one("#perm-buttons").render())
        assert "Allow once" in buttons and "Reject" in buttons and "Always allow 'git status…'" in buttons
        await pilot.press("escape")
        await pilot.pause(0.2)
        assert results == ["deny"]

        # buttons: → moves the highlight, enter confirms it
        results.clear()
        app.push_screen(PermissionModal("bash", "git status", command="git status"), results.append)
        await pilot.pause(0.9)
        await pilot.press("right", "enter")
        await pilot.pause(0.2)
        assert results == ["prefix"]
        results.clear()
        app.push_screen(PermissionModal("edit", "src/a.py (+3 -1)"), results.append)
        await pilot.pause(0.9)
        await pilot.press("enter")  # the first button is "Allow once"
        await pilot.pause(0.2)
        assert results == ["once"]


def test_format_notice_styles_titles_bold_and_code_without_showing_markers() -> None:
    from rbit.app import format_notice

    text = format_notice("# Saved plans:\n  1. .rbit/plans/a.md\n**Plan mode.** Save to `.rbit/plans/` [id] now")
    assert text.plain == "Saved plans:\n  1. .rbit/plans/a.md\nPlan mode. Save to .rbit/plans/ [id] now"
    styles = {text.plain[s.start:s.end]: str(s.style) for s in text.spans}
    assert "bold" in styles["Saved plans:"] and "bold" in styles["Plan mode."] and styles[".rbit/plans/"] == "#fab283"
    assert format_notice("plain\n\nlines").plain == "plain\n\nlines"


@pytest.mark.asyncio
async def test_notices_have_no_side_bar_block_and_diff_viewer_is_coloured(tmp_path: Path) -> None:
    from rich.console import Console

    from rbit.modals import DiffViewerModal

    app = RbitApp(workspace=tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        app._post_notice("# Title\nbody `code`")
        await pilot.pause(0.2)
        notice = app.query(".system-notice").last()
        assert str(notice.styles.border_left[0]) in ("", "none")  # no thick bar
        assert "Title" in str(notice.render())
        app.push_screen(DiffViewerModal("a.py", "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-old\n+new\n"))
        await pilot.pause(0.3)
        shown = app.screen.query_one("#diff-content").render()
        console = Console(width=80, record=True, file=open("/dev/null", "w"), force_terminal=True, color_system="truecolor")
        console.print(shown)
        ansi = console.export_text(styles=True)
        assert "\x1b[" in ansi and "old" in ansi and "new" in ansi  # styled, not a plain block


@pytest.mark.asyncio
async def test_status_line_says_what_is_being_done_not_a_second_thinking(tmp_path: Path) -> None:
    from rbit.widgets import PromptSubHints

    app = RbitApp(workspace=tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        line = app.query(PromptSubHints).first()

        def left_text() -> str:
            console = Console(width=100, record=True, file=open("/dev/null", "w"))
            console.print(line.render())
            return console.export_text()

        line.update_state(True, "Thinking...", "build")
        assert "Working…" in left_text() and "Thinking" not in left_text()
        line.update_state(True, "Reading files...", "build")
        assert "Reading files..." in left_text()
        line.update_state(True, "x" * 200, "build")
        assert "…" in left_text() and "x" * 80 not in left_text()


@pytest.mark.asyncio
async def test_slash_popup_rows_are_two_columns_with_cut_descriptions(tmp_path: Path) -> None:
    from rich.console import Console

    from rbit.widgets import AutocompletePopup

    app = RbitApp(workspace=tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        popup = app.query_one(AutocompletePopup)
        popup.show_slash("/perm")
        await pilot.pause(0.2)
        option = popup.get_option_at_index(0)
        console = Console(width=60, record=True, file=open("/dev/null", "w"))
        console.print(option.prompt)
        rows = console.export_text().splitlines()
        assert len(rows) == 1 and rows[0].startswith("/permissions") and len(rows[0]) <= 60


@pytest.mark.asyncio
async def test_sidebar_file_line_never_wraps_or_touches_the_edge(tmp_path: Path) -> None:

    from rbit.models import FileChangeStat

    app = RbitApp(workspace=tmp_path)
    async with app.run_test(size=(120, 38)) as pilot:
        await pilot.pause(0.3)
        long = "src/a_very_long_directory_name/another_long_directory/module_with_long_name.py"
        app.session.modified_files[long] = FileChangeStat(path=long, added=120, removed=45)
        app.session.modified_files["x.py"] = FileChangeStat(path="x.py", added=1, removed=0)
        app._sync_ui()
        await pilot.pause(0.4)
        from textual.content import Content

        block = app.query_one("#sb-files")
        width = block.size.width or 30
        raw = block.content if isinstance(block.content, str) else str(block.content)
        lines = [ln for ln in Content.from_markup(raw).plain.splitlines() if ln.strip()]
        assert lines[0].strip().startswith("Files (")
        assert len(lines) == 3, lines
        assert all(len(ln.rstrip()) <= width - 1 for ln in lines), (width, lines)  # fits, with a free column
        assert lines[1].rstrip().endswith("+120 -45") and lines[1].startswith("…")
        assert lines[2].startswith("x.py") and lines[2].rstrip().endswith("+1")


def test_generic_tool_cards_do_not_repeat_the_name_and_failures_show_their_output() -> None:
    def rec(name, summary, status="success", output=""):
        return ToolCallRecord(id="1", name=name, arguments={}, status=status, summary=summary, output=output)

    assert _render(rec("search", "search · 3 hit(s)")).strip() == "• Search  3 hit(s)"
    assert _render(rec("sql", "sql · 5 row(s)")).strip() == "• SQL  5 row(s)"
    assert _render(rec("repo_map", "repo map · 20 line(s)")).strip() == "• Repo map  20 line(s)"
    assert _render(rec("job", "job 1: port 3000 is open")).strip() == "• Job  1: port 3000 is open"
    ok = rec("codemod", "codemod · 4 rename(s)", output="a\nb")
    assert _render(ok).strip() == "• Codemod  4 rename(s)"  # output only on a click
    assert "│ a" in _render(ok, expanded=True)
    failed = rec("run_tests", "pytest: 1 failed", "error", "\n".join(f"line {i}" for i in range(10)))
    text = _render(failed)
    assert text.startswith("✗ Run tests  pytest: 1 failed") and "│ line 0" in text and "│ line 5" in text
    assert "line 6" not in text and "4 more line(s), click to expand" in text
    assert "line 9" in _render(failed, expanded=True)


def test_readme_screenshots_exist_and_hotkeys_match_the_real_bindings() -> None:
    import re

    root = Path(__file__).resolve().parent.parent
    readme = (root / "README.md").read_text(encoding="utf-8")
    images = re.findall(r'src="(docs/[^"]+\.(?:svg|png))"', readme)
    assert len(images) >= 9
    for image in images:
        assert (root / image).is_file() and (root / image).stat().st_size > 1000, image
    # the hotkey table lists the keys the app really binds (and not the ones it dropped)
    source = (root / "rbit" / "app.py").read_text(encoding="utf-8")
    for key in ("f2", "ctrl+t", "ctrl+o", "f3", "f6", "f7", "f1"):
        assert f'"{key}' in source or f",{key}" in source or f"{key}," in source, key
    for dead in ("`Ctrl+X`", "`Ctrl+K`"):
        assert dead not in readme.split("## Горячие клавиши")[1].split("## Слэш-команды")[0]


# --- Bit, the mascot -----------------------------------------------------------------------------------


def test_every_emotion_renders_every_frame_inside_the_canvas() -> None:
    from rbit import mascot

    assert len(mascot.EMOTIONS) == 12 and set(mascot.EMOTIONS) == set(mascot.LABELS)
    for emotion in mascot.EMOTIONS:
        seen = set()
        for frame in range(12):
            grid = mascot.render(emotion, frame)
            assert len(grid) == mascot.H and all(len(row) == mascot.W for row in grid)
            assert all(c == "." or c in mascot.PALETTE for row in grid for c in row)
            seen.add("".join("".join(row) for row in grid))
        assert any("O" in "".join(row) for row in grid)  # the orange body is there
    assert len({"".join("".join(r) for r in mascot.render(e, 0)) for e in mascot.EMOTIONS}) == 12  # all look different
    with pytest.raises(ValueError):
        mascot.render("furious")


def test_moving_emotions_animate_and_still_ones_do_not_flicker() -> None:
    from rbit import mascot

    def frames(emotion: str) -> set[str]:
        return {"".join("".join(r) for r in mascot.render(emotion, f)) for f in range(8)}

    for moving in ("idle", "thinking", "working", "sleepy", "success"):
        assert len(frames(moving)) > 1, moving
    assert str(mascot.to_text(mascot.render("working", 0))) != str(mascot.to_text(mascot.render("working", 1)))


def test_half_block_text_is_eleven_lines_and_uses_the_brand_orange() -> None:
    from rbit import mascot

    text = mascot.to_text(mascot.render("idle", 0))
    assert len(text.plain.split("\n")) == mascot.H // 2 == 11
    assert all(len(line) == mascot.W for line in text.plain.split("\n"))
    assert any("#fab283" in str(span.style).lower() for span in text.spans)
    assert set(text.plain) <= {" ", "█", "▀", "▄", "\n"}


@pytest.mark.asyncio
async def test_bit_follows_what_the_agent_does_and_can_be_switched_off(tmp_path: Path) -> None:
    from rbit.widgets import MascotView

    app = RbitApp(workspace=tmp_path)
    async with app.run_test(size=(120, 44)) as pilot:
        await pilot.pause(0.3)
        home = app.query_one("#home-mascot", MascotView)
        assert home.display and app._mascot_emotion() == "hello"
        app._mascot_started -= 10
        assert app._mascot_emotion() == "idle"
        app._last_activity -= 200
        assert app._mascot_emotion() == "sleepy"
        app._last_activity = __import__("time").monotonic()
        app.is_busy = True
        assert app._mascot_emotion() == "thinking"
        app._tools_running = 1
        assert app._mascot_emotion() == "working"
        app._set_mascot("success", 5)  # a finished turn wins for a few seconds
        assert app._mascot_emotion() == "success" and home.emotion == "success"
        app._mascot_override = ("error", 0)  # expired
        assert app._mascot_emotion() == "working"
        app.is_busy = False
        app._toggle_mascot("off")
        await pilot.pause(0.2)
        assert not app.query_one("#home-mascot").display and app.config_data["mascot"] is False
        app._toggle_mascot("on")
        await pilot.pause(0.2)
        assert app.query_one("#home-mascot").display


@pytest.mark.asyncio
async def test_bit_needs_room_and_sits_in_the_sidebar_during_a_session(tmp_path: Path) -> None:
    from rbit.models import ChatMessage

    app = RbitApp(workspace=tmp_path)
    async with app.run_test(size=(120, 26)) as pilot:
        await pilot.pause(0.3)
        assert not app.query_one("#home-mascot").display  # too short for the big sprite
    sess = Session()
    sess.messages = [ChatMessage(id="u1", role="user", content="hi")]
    app = RbitApp(workspace=tmp_path, initial_session=sess)
    async with app.run_test(size=(120, 44)) as pilot:
        await pilot.pause(0.4)
        assert app.query_one("#sb-mascot").display and not app.query_one("#home-mascot").display
    app = RbitApp(workspace=tmp_path, initial_session=sess)
    async with app.run_test(size=(120, 28)) as pilot:
        await pilot.pause(0.4)
        assert not app.query_one("#sb-mascot").display  # not enough height for the sidebar mascot


# --- themes: hard-coded colours follow the theme ---------------------------------------------------------


def test_palette_translates_hex_colours_per_theme_and_is_idempotent() -> None:
    from rbit import palette

    try:
        palette.set_mode("rbit-dark", True)
        assert palette.pal("bold #eeeeee") == "bold #eeeeee"  # the dark themes keep their look ...
        assert palette.pal("#585858") == "#737373"  # ... except that the faintest greys are lifted a little
        palette.set_mode("rbit-light", False)
        assert palette.pal("bold #eeeeee") == "bold #161616"
        assert palette.pal("[#808080]x[/] on #141414") == "[#666666]x[/] on #f0f0f0"
        assert palette.pal("#123456") == "#123456"  # unknown colours stay
        for table in (palette._LIGHT, palette._CONTRAST, palette._DARK):
            assert not set(table.values()) & set(table), "a translated colour must not be translated again"
        for mode in ("light", "contrast", "dark"):
            palette.MODE = mode
            for style in list(palette._LIGHT) + list(palette._CONTRAST) + list(palette._DARK):
                assert palette.pal(palette.pal(style)) == palette.pal(style)
        palette.set_mode("rbit-contrast", True)
        assert palette.pal("#808080") == "#bdbdbd"
    finally:
        palette.set_mode("rbit-dark", True)


def _luminance(hex_colour: str) -> float:
    r, g, b = (int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def test_every_translated_light_foreground_is_dark_enough_for_a_white_page() -> None:
    from rbit import palette

    for dark_hex, light_hex in palette._LIGHT.items():
        # strong and muted text colours (those that were light on the dark theme) must read on white
        if _luminance(dark_hex) > 0.5 and dark_hex not in ("#f7ccd0", "#d4f7dc"):
            assert _luminance(light_hex) < 0.62, (dark_hex, light_hex)


@pytest.mark.asyncio
async def test_switching_to_the_light_theme_rebuilds_the_text_colours(tmp_path: Path) -> None:
    from rbit import palette
    from rbit.models import ChatMessage

    sess = Session()
    sess.title = "demo"
    sess.messages = [ChatMessage(id="u1", role="user", content="hi")]
    app = RbitApp(workspace=tmp_path, initial_session=sess)
    try:
        async with app.run_test(size=(120, 44)) as pilot:
            await pilot.pause(0.4)
            app.theme = "rbit-light"
            await pilot.pause(0.5)
            assert palette.MODE == "light"
            title = app.query_one("#sb-title").content
            colours = {str(span.style) for span in getattr(title, "spans", [])} | {str(getattr(title, "style", ""))}
            assert not any("#eeeeee" in c for c in colours), colours  # no near-white text left on the light page
            app.theme = "rbit-dark"
            await pilot.pause(0.4)
            assert palette.MODE == "dark"
    finally:
        palette.set_mode("rbit-dark", True)


# --- control characters never reach the terminal ---------------------------------------------------------


def test_clean_removes_escape_sequences_and_control_characters() -> None:
    from rbit.textsafe import clean

    assert clean("\x1b[31mred\x1b[0m plain") == "red plain"
    assert clean("title\x1b]0;evil\x07 ok") == "title ok"
    assert clean("a\x1b]52;c;ZXZpbA==\x1b\\b") == "ab"  # clipboard write attempt (OSC 52)
    assert clean("x\x1bPq#0;2;0;0;0\x1b\\y") == "xy"
    assert clean("bell\x07 nul\x00 del\x7f c1\x9b") == "bell nul del c1"
    assert clean("progress 10%\rprogress 100%\nnext") == "progress 100%\nnext"
    assert clean("tab\tstays\nand newline") == "tab\tstays\nand newline"
    assert clean("Привет, 日本語 🚀") == "Привет, 日本語 🚀" and clean("") == "" and clean(None) == ""


@pytest.mark.asyncio
async def test_a_command_with_escape_codes_is_drawn_as_text_everywhere(tmp_path: Path) -> None:
    from rbit.models import ChatMessage
    from rbit.modals import PermissionModal, QuestionModal
    from rbit.widgets import ToolCallCard, UserMessageCard

    evil = "echo \x1b[31mred\x1b[0m \x1b]0;pwned\x07 done"
    card = ToolCallCard(ToolCallRecord(id="1", name="bash", arguments={"command": evil}, status="success",
                                       summary="ok\x1b[2J", output="out\x1b[31m red\r\nnext"))
    for expanded in (False, True):
        card.expanded = expanded
        console = Console(width=80, record=True, file=open("/dev/null", "w"))
        console.print(card.render())
        text = console.export_text()
        assert "\x1b" not in text and "\x07" not in text and "echo red  done" in text
    assert "\x1b" not in str(UserMessageCard(ChatMessage(id="u", role="user", content="hi \x1b[2Jthere")).render().renderables[0])

    app = RbitApp(workspace=tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        app.push_screen(PermissionModal("ba\x1bsh", evil, command=evil))
        await pilot.pause(0.3)
        shown = " ".join(str(w.render()) for w in app.screen.query("Static, Label"))
        assert "\x1b" not in shown and "echo red  done" in shown
        await pilot.press("escape")
        await pilot.pause(0.9)
        app.push_screen(QuestionModal("Q\x1b[31m?", ["a\x1b[0m", "\x1b[2J", "b"]))
        await pilot.pause(0.3)
        assert app.screen.options == ["a", "b"] and app.screen.question == "Q?"


@pytest.mark.asyncio
async def test_status_bar_keeps_the_project_folder_and_never_touches_the_version(tmp_path: Path) -> None:
    from rbit.widgets import BottomStatusBar

    deep = tmp_path
    for part in ("a_very_long_directory_name",) * 4 + ("my-project",):
        deep = deep / part
    deep.mkdir(parents=True)
    app = RbitApp(workspace=deep)
    async with app.run_test(size=(50, 20)) as pilot:
        await pilot.pause(0.3)
        bar = app.query_one(BottomStatusBar)
        console = Console(width=50, record=True, file=open("/dev/null", "w"))
        console.print(bar.render())
        line = console.export_text().rstrip("\n")
        assert len(line) <= 50 and line.startswith("…") and "my-project" in line
        assert f"{line[:-14].rstrip()}" != "" and "rbit v" in line and line.index("•") - len(line[:line.index("•")].rstrip()) >= 2


def test_thinking_line_says_hide_while_its_reasoning_is_open() -> None:
    from rbit.widgets import ThinkingIndicator

    line = ThinkingIndicator()
    line.set_reasoning("because")
    assert "click to show reasoning" in line.render().plain
    line._expanded = True
    assert "click to hide" in line.render().plain and "show reasoning" not in line.render().plain.splitlines()[0]


@pytest.mark.asyncio
async def test_previewing_themes_of_the_same_mode_does_not_rebuild_the_chat(tmp_path: Path) -> None:
    from rbit import palette
    from rbit.models import ChatMessage

    sess = Session()
    sess.messages = [ChatMessage(id="u1", role="user", content="hi")]
    app = RbitApp(workspace=tmp_path, initial_session=sess)
    rebuilds: list[int] = []
    try:
        async with app.run_test(size=(120, 44)) as pilot:
            await pilot.pause(0.4)
            original = app._rebuild_chat_view
            app._rebuild_chat_view = lambda *a, **k: (rebuilds.append(1), original(*a, **k))[1]  # type: ignore[method-assign]
            for theme in ("nord", "dracula", "tokyo-night"):  # all dark: nothing changes for the text colours
                app.theme = theme
                await pilot.pause(0.2)
            assert rebuilds == []
            app.theme = "rbit-light"
            await pilot.pause(0.3)
            assert rebuilds == [1]  # dark -> light does need it
    finally:
        palette.set_mode("rbit-dark", True)


def test_list_rows_are_single_line_with_ellipsis():
    from rich.console import Console

    from rich.text import Text

    from rbit.modals import _one_line, _two_col_option

    con = Console(width=40, record=False, force_terminal=False)
    long = "очень длинное название " * 8
    for row in (_two_col_option(long, "2 msg · 2026-12-04 22:44"), _one_line(Text(long))):
        lines = con.render_lines(row, con.options, pad=False)
        assert len(lines) == 1
    two = "".join(s.text for s in con.render_lines(_two_col_option(long, "medium"), con.options, pad=False)[0])
    assert two.rstrip().endswith("medium") and "…" in two


@pytest.mark.asyncio
async def test_typing_does_not_relayout_the_screen(tmp_path: Path) -> None:
    """Each keystroke used to reflow every widget (virtual_size is a layout reactive)."""
    from textual.widget import Widget

    layouts: list[str] = []
    orig = Widget.refresh

    def spy(self, *args, layout=False, **kwargs):  # type: ignore[no-untyped-def]
        if layout and type(self).__name__ == "PromptInput":
            layouts.append("x")
        return orig(self, *args, layout=layout, **kwargs)

    Widget.refresh = spy  # type: ignore[method-assign]
    try:
        app = RbitApp(workspace=tmp_path)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.2)
            layouts.clear()
            for ch in "hello world":
                await pilot.press(ch if ch != " " else "space")
            assert layouts == []
            assert app.query_one("#prompt-input").value == "hello world"  # type: ignore[attr-defined]
    finally:
        Widget.refresh = orig  # type: ignore[method-assign]


def test_diff_tint_runs_to_the_right_edge() -> None:
    from rbit.widgets import _FullWidthDiff, _render_unified_diff

    diff = "--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,2 @@\n def f():\n-    return 1\n+    return 2\n"
    con = Console(width=40, force_terminal=False)
    lines = con.render_lines(_FullWidthDiff(_render_unified_diff(diff)), con.options, pad=False)
    assert len(lines) == 3
    widths = [sum(len(seg.text) for seg in line) for line in lines]
    assert widths[1] == widths[2] == 40  # added / removed lines are padded with their tint
    assert widths[0] < 40  # context lines are not


@pytest.mark.asyncio
async def test_sidebar_hides_below_120_columns_and_custom_local_endpoint_is_not_ollama(tmp_path: Path) -> None:
    from rbit.models import ChatMessage, ModelInfo
    from rbit.widgets import SidebarPanel

    sess = Session()
    sess.messages = [ChatMessage(id="u1", role="user", content="hi")]
    app = RbitApp(workspace=tmp_path, initial_session=sess)
    async with app.run_test(size=(118, 40)) as pilot:
        await pilot.pause(0.3)
        assert not app.query_one(SidebarPanel).display
    app = RbitApp(workspace=tmp_path, initial_session=sess)
    async with app.run_test(size=(130, 40)) as pilot:
        await pilot.pause(0.3)
        assert app.query_one(SidebarPanel).display
        app.engine.extra_models = [ModelInfo(id="mock", name="mock", provider="Ollama")]  # a custom localhost endpoint
        app.engine.ollama_online = False
        app._sync_ui()
        await pilot.pause(0.3)
        assert not app.query_one("#sb-ollama").display


def test_edit_and_command_cards_are_blocks_but_lookups_stay_plain() -> None:
    from rbit.models import ToolCallRecord
    from rbit.widgets import ToolCallCard

    edit = ToolCallRecord(id="1", name="edit", arguments={"filePath": "a.py"}, status="ok", summary="a.py (+1 -1)", diff="@@ -1 +1 @@\n-a\n+b\n")
    read = ToolCallRecord(id="2", name="read", arguments={"filePath": "a.py"}, status="ok", summary="a.py")
    bash = ToolCallRecord(id="3", name="bash", arguments={"command": "ls"}, status="ok", summary="ls", output="x")
    assert ToolCallCard(edit).has_class("block")
    assert not ToolCallCard(read).has_class("block")
    assert ToolCallCard(bash).has_class("block")


@pytest.mark.asyncio
async def test_pageup_scrolls_the_chat_while_the_prompt_is_focused(tmp_path: Path) -> None:
    from rbit.models import ChatMessage
    from rbit.widgets import ChatScroll

    sess = Session()
    sess.messages = [
        ChatMessage(id=f"m{i}", role="user" if i % 2 == 0 else "assistant", content=f"message number {i}\n\nmore text") for i in range(40)
    ]
    app = RbitApp(workspace=tmp_path, initial_session=sess)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.6)
        scroll = app.query_one("#chat-scroll", ChatScroll)
        scroll.scroll_end(animate=False)
        await pilot.pause(0.3)
        bottom = scroll.scroll_y
        assert bottom > 0
        app.query_one("#prompt-input").focus()
        await pilot.press("pageup")
        await pilot.pause(0.2)
        assert scroll.scroll_y < bottom
        await pilot.press("pagedown")
        await pilot.pause(0.2)
        assert scroll.scroll_y > 0


def test_interrupted_reply_footer_does_not_say_streaming() -> None:
    from rbit.models import ChatMessage
    from rbit.widgets import AssistantMessageCard

    msg = ChatMessage(id="a", role="assistant", content="part", interrupted=True)
    text = AssistantMessageCard(msg, live=True)._build_meta_text().plain
    assert "interrupted" in text and "streaming" not in text

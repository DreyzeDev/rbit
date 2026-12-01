"""Regenerates the README screenshots in docs/screenshots/ from the real UI.

    python scripts/gen_screenshots.py

The terminal screens are exported by Textual itself (`export_screenshot`), so they show exactly what a
terminal shows; the data is a small made-up project, nothing from the machine it runs on.
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "screenshots"

from rbit.app import RbitApp  # noqa: E402
from rbit.modals import CommandPaletteModal, DiffViewerModal, ModelSelectorModal, PermissionModal, QuestionModal  # noqa: E402
from rbit.models import ChatMessage, FileChangeStat, Session, TodoItem, ToolCallRecord  # noqa: E402

SIZE = (118, 36)
HOME = (118, 42)  # tall enough for Bit on the start screen
TALL = (118, 46)  # the session view: the whole turn (tool cards + answer) fits without scrolling


def demo_workspace() -> Path:
    ws = Path(tempfile.mkdtemp(prefix="rbit-demo-")) / "my-project"  # a tidy name instead of a random temp one
    ws.mkdir()
    (ws / "src").mkdir()
    (ws / "src" / "theme.py").write_text("DARK = False\n")
    (ws / "src" / "settings.py").write_text("from theme import DARK\n")
    (ws / "tests").mkdir()
    (ws / "tests" / "test_theme.py").write_text("def test_dark():\n    assert True\n")
    plans = ws / ".rbit" / "plans"
    plans.mkdir(parents=True)
    (plans / "20260130-1015-dark-mode.md").write_text("# Dark mode\n\n- [ ] colour tokens\n- [ ] toggle in settings\n- [ ] tests\n")
    return ws


def demo_session() -> Session:
    session = Session()
    session.title = "Dark theme"
    diff = (
        "--- a/src/theme.py\n+++ b/src/theme.py\n@@ -1,3 +1,6 @@\n-DARK = False\n+DARK = True\n+PALETTE = {'bg': '#0a0a0a'}\n"
        " \n def toggle():\n"
    )
    session.messages = [
        ChatMessage(id="u1", role="user", content="Добавь тёмную тему и обнови тесты"),
        ChatMessage(
            id="a1", role="assistant", agent="build", model="anthropic/claude-sonnet-4-5", duration_s=14.2,
            content="Смотрю, где хранится тема.\n\nНашёл настройку в `src/theme.py`, переключаю и добавляю палитру.\n\n"
                    "Готово: тема включена, тесты проходят (**3 passed**).",
            tool_calls=[
                ToolCallRecord(id="t1", name="repo_map", arguments={}, status="success", summary="repo map · 6 line(s)",
                               output="src/theme.py (imported by 1): def toggle"),
                ToolCallRecord(id="t2", name="grep", arguments={"pattern": "DARK"}, status="success", summary="4 matches"),
                ToolCallRecord(id="t3", name="edit", arguments={"filePath": "src/theme.py"}, status="success", summary="(+3 -1)", diff=diff),
                ToolCallRecord(id="t4", name="run_tests", arguments={}, status="success", summary="pytest: 3 passed (ok)",
                               output="pytest: 3 passed"),
            ],
        ),
    ]
    session.todos = [
        TodoItem(id="1", content="Найти настройку темы", status="completed", priority="high"),
        TodoItem(id="2", content="Добавить палитру", status="completed", priority="medium"),
        TodoItem(id="3", content="Обновить тесты", status="in_progress", priority="medium"),
    ]
    session.modified_files["src/theme.py"] = FileChangeStat(path="src/theme.py", added=3, removed=1)
    session.modified_files["tests/test_theme.py"] = FileChangeStat(path="tests/test_theme.py", added=8, removed=0)
    return session


async def tui() -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    async def save(app: RbitApp, name: str) -> None:
        (OUT / f"{name}.svg").write_text(app.export_screenshot(title="rbit"), encoding="utf-8")

    ws = demo_workspace()
    home = RbitApp(workspace=ws)
    async with home.run_test(size=HOME) as pilot:
        await pilot.pause(0.6)
        await save(home, "home")

    app = RbitApp(workspace=ws, initial_session=demo_session())
    async with app.run_test(size=TALL) as pilot:
        await pilot.pause(0.8)
        await save(app, "session")
        for name, modal in (
            ("question", QuestionModal("Какую тему включить по умолчанию?", ["Тёмная", "Светлая", "Как в системе"])),
            ("permission", PermissionModal("bash", "pytest -q tests/test_theme.py", command="pytest -q tests/test_theme.py")),
            ("palette", CommandPaletteModal()),
            ("models", ModelSelectorModal("anthropic/claude-sonnet-4-5")),
            ("diff", DiffViewerModal("src/theme.py", demo_session().messages[1].tool_calls[2].diff)),
        ):
            app.push_screen(modal)
            await pilot.pause(0.5)
            await save(app, name)
            await pilot.press("escape")
            await pilot.pause(0.2)
        inp = app.query_one("#prompt-input")
        inp.focus()
        inp.value = "/"
        await pilot.pause(0.5)
        await save(app, "slash")
        inp.value = ""
        app._cmd_plans("")
        app._post_notice("# Plan mode\nПлан сохраняется файлом в `.rbit/plans/`, в чате остаётся короткий итог.")
        await pilot.pause(0.4)
        await save(app, "plans")


if __name__ == "__main__":
    asyncio.run(tui())

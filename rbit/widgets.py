"""Terminal UI widgets for rbit (Home View, Session View, Inline Tool Diff Cards, Flat Sidebar)."""

from __future__ import annotations

import dataclasses
import os
import random
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from rich.console import Console, ConsoleOptions, Group, RenderResult
from rich.style import Style
from rich.table import Table
from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.message import Message
from textual.reactive import reactive
from textual.widgets import Input, Markdown, OptionList, Static
from textual.widgets.option_list import Option

from . import __version__
from .palette import pal
from .textsafe import clean
from .models import ChatMessage, ModelInfo, Session, ToolCallRecord, get_model_info
from .permissions import mode_short_label as permission_mode_label


SLASH_COMMANDS: list[tuple[str, str]] = [
    ("/models", "List and switch AI models (incl. local Ollama)"),
    ("/skill", "Open Skill Library (run, create personal/project, or install)"),
    ("/themes", "Switch color theme (live preview)"),
    ("/effort", "Select reasoning effort (auto / low / medium / high)"),
    ("/permissions", "Choose what rbit may do without asking (ask / commands / edits / auto)"),
    ("/todo", "Open interactive Todo list manager"),
    ("/checkpoint", "Save named workspace snapshot (no Git needed)"),
    ("/rewind", "Rewind workspace to a saved checkpoint"),
    ("/remember", "Save persistent project rule to .rbit/memory.md"),
    ("/export", "Export current session to Markdown"),
    ("/doctor", "Run environment, Git, API & Ollama diagnostics"),
    ("/sessions", "List and switch saved sessions"),
    ("/new", "Start a new session"),
    ("/undo", "Undo last file modification"),
    ("/redo", "Redo previously undone modification"),
    ("/compact", "Compact session context history"),
    ("/retry", "Re-run the last user prompt"),
    ("/fork", "Branch the session into a new one at message N"),
    ("/commit", "Draft a Git commit message from the current diff"),
    ("/copy", "Copy the last assistant answer to the clipboard"),
    ("/search", "Search session messages and tool output"),
    ("/diff", "Show modified files summary"),
    ("/init", "Analyze workspace and build initial Todo plan"),
    ("/plan", "Investigate and save a plan file without touching code"),
    ("/plans", "List saved plans or open one (/plans 1)"),
    ("/mascot", "Show or hide Bit, the mascot (/mascot on|off)"),
    ("/execute", "Run the agreed plan in Build mode"),
    ("/bug", "Reproduce, bisect and fix a bug"),
    ("/connect", "Connect API provider (OpenRouter / OpenAI / Ollama)"),
    ("/clear", "Clear current session messages"),
    ("/help", "Show keyboard shortcuts and commands"),
    ("/update", "Update rbit to the latest version from GitHub"),
    ("/exit", "Exit rbit"),
]

HOME_TIPS: list[tuple[str, str, str]] = [
    ("Prefix any command with ", "!cmd", " to run shell commands directly with zero tokens"),
    ("Use ", "@filename", " to fuzzy-attach any project file into your prompt"),
    ("Press ", "Tab", " anytime to switch between Build and Plan agents"),
    ("Run ", "/checkpoint", " and /rewind for Git-free workspace time travel"),
    ("Run ", "/todo", " or press Ctrl+O to manage your live task checklist"),
    ("Press ", "Ctrl+P", " to open the grouped command palette"),
    ("Run ", "/remember", " to teach rbit persistent rules for this project"),
]

SPINNER_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")


def detect_git_branch(workspace: Path) -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(workspace),
            capture_output=True,
            text=True,
            timeout=1.2,
        )
        if res.returncode == 0:
            branch = res.stdout.strip()
            if branch:
                return branch
    except Exception:
        pass
    return ""


def agent_accent(mode: str) -> str:
    return pal("#fab283") if mode == "build" else pal("#5c9cf5")


class HomeLogo(Static):
    """Shaded pixel block logo spelling 'rbit' with amber dot accent."""

    def __init__(self) -> None:
        super().__init__(id="home-logo")

    def render(self) -> Text:
        txt = Text(justify="center")
        txt.append("        ██▄     ", style=pal("bold #8a8a8a"))
        txt.append("██  ", style=pal("bold #fab283"))
        txt.append(" ██▄  \n", style=pal("bold #eeeeee"))
        txt.append("██▄▀▀   ██▄▄▄   ", style=pal("bold #9e9e9e"))
        txt.append("▄▄  ", style=pal("bold #eeeeee"))
        txt.append("▀██▀▀ \n", style=pal("bold #eeeeee"))
        txt.append("██▀     ██▀ ██  ", style=pal("bold #b8b8b8"))
        txt.append("██   ", style=pal("bold #eeeeee"))
        txt.append("██   \n", style=pal("bold #eeeeee"))
        txt.append("██      ██▄▄██  ", style=pal("bold #9e9e9e"))
        txt.append("██   ", style=pal("bold #d8d8d8"))
        txt.append("██▄▄ \n", style=pal("bold #d8d8d8"))
        txt.append("▀▀      ▀▀▀▀▀   ", style=pal("#484848"))
        txt.append("▀▀   ", style=pal("#606060"))
        txt.append(" ▀▀▀ ", style=pal("#606060"))
        return txt


class MascotView(Static):
    """Bit, the rbit mascot, drawn with half blocks (11 terminal lines). The app sets his emotion."""

    def __init__(self, view_id: str) -> None:
        super().__init__(id=view_id, classes="mascot")
        self.emotion = "idle"
        self.frame = 0

    def set_state(self, emotion: str, frame: int) -> None:
        if (emotion, frame) != (self.emotion, self.frame):
            self.emotion, self.frame = emotion, frame
            self.refresh()

    def render(self) -> Text:
        from .mascot import render as draw
        from .mascot import to_text

        text = to_text(draw(self.emotion, self.frame))
        text.justify = "center"
        return text


class HomeTipBanner(Static):
    """Subtle centered '● Tip ...' line below the prompt on the Home screen."""

    def __init__(self) -> None:
        super().__init__(id="home-tip")
        self._tip = random.choice(HOME_TIPS)

    def pick_new_tip(self) -> None:
        self._tip = random.choice(HOME_TIPS)
        self.refresh()

    def render(self) -> Text:
        pre, hi, post = self._tip
        t = Text(justify="center")
        t.append("● Tip ", style=pal("bold #fab283"))
        t.append(pre, style=pal("#808080"))
        t.append(hi, style=pal("bold #eeeeee"))
        t.append(post, style=pal("#808080"))
        return t


class AgentModeBadge(Static):
    """Clickable agent name inside the prompt footer ('Build' / 'Plan')."""

    class Toggled(Message):
        pass

    def __init__(self, mode: str = "build") -> None:
        super().__init__(id="agent-badge")
        self.mode = mode

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        color = agent_accent(mode)
        t = Text()
        t.append(mode.capitalize(), style=f"bold {color}")
        self.update(t)

    def on_mount(self) -> None:
        self.set_mode(self.mode)

    def on_click(self, _event: events.Click) -> None:
        self.post_message(self.Toggled())


class PromptModelLabel(Static):
    """Clickable model + provider label inside the prompt box (opens /models)."""

    class Clicked(Message):
        pass

    def set_model(
        self,
        model_id: str,
        extra_models: list[ModelInfo] | None = None,
        effort: str = "auto",
    ) -> None:
        info = get_model_info(model_id, extra_models)
        t = Text()
        t.append(f"  {info.name}", style=pal("#eeeeee"))
        try:
            narrow = self.app.size.width < 56
        except Exception:  # noqa: BLE001 - not mounted yet
            narrow = False
        if not narrow:  # the provider is the first thing to give way on a narrow terminal
            t.append(f"  {info.provider}", style=pal("#808080"))
        if effort and effort != "auto":
            t.append(f"  effort:{effort}", style=pal("#fab283"))
        self.update(t)

    def on_click(self, _event: events.Click) -> None:
        self.post_message(self.Clicked())


class PromptSubHints(Static):
    """Line directly beneath the prompt box: spinner + 'esc interrupt' or 'tab agents  ctrl+p commands'."""

    def __init__(self) -> None:
        super().__init__(id="prompt-sub-hints")
        self._busy = False
        self._status = ""
        self._mode = "build"
        self._frame = 0
        self._busy_since: float | None = None

    def update_state(self, busy: bool, status: str, mode: str, frame: int = 0) -> None:
        import time

        if busy and self._busy_since is None:
            self._busy_since = time.monotonic()
        elif not busy:
            self._busy_since = None
        self._busy = busy
        self._status = status
        self._mode = mode
        self._frame = frame
        self.refresh()

    def render(self) -> Table:
        grid = Table.grid(expand=True)
        grid.add_column(justify="left", ratio=1)
        grid.add_column(justify="right")

        left = Text()
        right = Text()

        if self._busy:
            spin = SPINNER_FRAMES[self._frame % len(SPINNER_FRAMES)]
            accent = agent_accent(self._mode)
            left.append(f" {spin} ", style=f"bold {accent}")
            shown = " ".join(self._status.split())
            # the model's own "Thinking..." is already the live line in the chat: say what is being done instead
            if not shown or shown.lower().startswith("thinking"):
                shown = "Working…"
            left.append(shown[:70] + ("…" if len(shown) > 70 else ""), style=pal("#808080"))
            if self._busy_since is not None:
                import time

                elapsed = int(time.monotonic() - self._busy_since)
                if elapsed >= 3:
                    left.append(f"  {elapsed // 60}:{elapsed % 60:02d}" if elapsed >= 60 else f"  {elapsed}s", style=pal("#606060"))
            right.append("esc", style=pal("bold #eeeeee"))
            right.append(" interrupt", style=pal("#808080"))
        else:
            right.append("tab", style=pal("#eeeeee"))
            right.append(" agents   ", style=pal("#808080"))
            try:
                palette_key = self.app.key_for("open_palette", "ctrl+p")  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001 - hints must never break rendering
                palette_key = "ctrl+p"
            right.append(palette_key, style=pal("#eeeeee"))
            right.append(" commands", style=pal("#808080"))

        grid.add_row(left, right)
        return grid


class ThinkingIndicator(Static):
    """Inline chat line: spins while the model thinks; click to reveal gray reasoning."""

    MAX_REASONING_CHARS = 1600

    def __init__(self) -> None:
        super().__init__(classes="thinking-line")
        self._frame = 0
        self._reasoning = ""
        self._expanded = False
        self._active = True
        self._elapsed = 0.0
        self._started = time.monotonic()

    def set_reasoning(self, text: str) -> None:
        self._reasoning = text
        if self._expanded:
            self.refresh(layout=True)

    @property
    def has_reasoning(self) -> bool:
        return bool(self._reasoning.strip())

    def tick(self, frame: int) -> None:
        self._frame = frame
        if self._active:
            self._elapsed = time.monotonic() - self._started
            self.refresh()

    def finish(self) -> None:
        self._active = False
        self._elapsed = time.monotonic() - self._started
        self._expanded = False
        self.refresh(layout=True)

    def toggle(self) -> None:
        if not self.has_reasoning:
            return
        self._expanded = not self._expanded
        self.refresh(layout=True)  # its height changes with it: a plain repaint left the new lines clipped

    def on_click(self, _event: events.Click) -> None:
        self.toggle()

    def _header(self) -> Text:
        head = Text()
        if self._active:
            spin = SPINNER_FRAMES[self._frame % len(SPINNER_FRAMES)]
            head.append(f"{spin} Thinking...", style=pal("bold #f5a742"))
            if self.has_reasoning:
                head.append("  click to hide" if self._expanded else "  click to show reasoning", style=pal("#808080"))
            return head
        head.append("▾ " if self._expanded else "▸ ", style=pal("bold #808080"))
        head.append(f"Thought for {self._elapsed:.0f}s", style=pal("#808080"))
        if self.has_reasoning:
            head.append(
                "  click to hide" if self._expanded else "  click to show reasoning",
                style=pal("#606060"),
            )
        return head

    def render(self) -> Text:
        head = self._header()
        if not self._expanded or not self.has_reasoning:
            return head
        body = self._reasoning.strip()
        if len(body) > self.MAX_REASONING_CHARS:
            body = "…" + body[-self.MAX_REASONING_CHARS:]
        text = Text()
        text.append_text(head)
        text.append("\n")
        text.append(body, style=pal("#8f8f8f"))
        return text


class PromptInput(Input):
    """Prompt input that accepts whole multi-line pastes.

    The stock Input keeps only the first line of a Paste event, silently
    truncating long prompts (code, logs, big messages) pasted from the
    clipboard. Lines are joined with spaces since the input is single-line."""

    def _watch_value(self, value: str) -> None:
        """Like Input._watch_value, but typing never re-lays-out the whole screen.

        The stock watcher assigns `virtual_size`, a layout-refreshing reactive, on every keystroke;
        with a long chat that reflowed every message widget per character (~60 ms of lag)."""
        from textual.geometry import Size

        self.set_reactive(Input.virtual_size, Size(self.content_width, 1))
        self._suggestion = ""
        if self.suggester and value:
            self.run_worker(self.suggester._get_suggestion(self, value))
        if self.styles.auto_dimensions:
            self.refresh(layout=True)
        else:
            self.refresh()
        validation_result = self.validate(value) if "changed" in self.validate_on else None
        self.post_message(self.Changed(self, value, validation_result))

    def _on_paste(self, event: events.Paste) -> None:
        text = event.text
        if text.strip():
            line = " ".join(text.splitlines()) or text
            selection = self.selection
            if selection.is_empty:
                self.insert_text_at_cursor(line)
            else:
                self.replace(line, *selection)
            # Textual invokes _on_paste for every class in the MRO, so Input's
            # first-line-only handler would run after this one — blank the text
            # to make it a no-op.
            event.text = ""
        event.stop()

    def action_paste(self) -> None:
        clipboard = self.app.clipboard
        if not clipboard:
            return
        line = " ".join(clipboard.splitlines()) or clipboard
        start, end = self.selection
        self.replace(line, start, end)


class SessionHeaderBar(Static):
    """Top session bar: '# Session Title' on the left, 'tokens (%) $cost' on the right."""

    def __init__(self) -> None:
        super().__init__(id="session-header")
        self._title = "New Session"
        self._stats = ""
        self._latency: float | None = None
        self._used = 0
        self._pct = 0
        self._cost = 0.0

    def update_header(
        self,
        session: Session,
        model_id: str,
        extra_models: list[ModelInfo] | None = None,
        api_latency: float | None = None,
    ) -> None:
        info = get_model_info(model_id, extra_models)
        used = session.active_context_tokens
        pct = min(100, round((used / max(1, info.context_window)) * 100))
        cost = session.total_cost_usd
        cost_str = f"${cost:.4f}" if 0 < cost < 0.01 else f"${cost:.2f}"
        self._title = clean(session.title) or "New Session"
        self._stats = f"{used:,}  {pct}% ({cost_str})"
        self._latency = api_latency if api_latency else None
        self._used = used
        self._pct = pct
        self._cost = cost
        self.refresh()

    def render(self) -> Table:
        grid = Table.grid(expand=True)
        grid.add_column(justify="left", ratio=1)
        grid.add_column(justify="right")
        left = Text()
        left.append("# ", style=pal("bold #808080"))
        left.append(self._title, style=pal("bold #eeeeee"))
        right = Text()
        right.append(f"{self._used:,}", style=pal("#c8c8c8"))
        right.append(f"  {self._pct}%", style=pal("#808080"))
        right.append(f"  ${self._cost:.2f}", style=pal("#808080"))
        if self._latency is not None:
            right.append(f"  api {self._latency:.1f}s", style=pal("#686868"))
        grid.add_row(left, right)
        return grid


def _image_halfblocks(path: Path, cols: int = 28) -> Text:
    """Renders an image as terminal halfblock art (requires Pillow)."""
    try:
        from PIL import Image
    except ImportError:
        return Text("(preview unavailable: pip install Pillow)", style=pal("#8a8a8a"))
    im = Image.open(path).convert("RGB")
    rows = max(8, cols // 2)
    im = im.resize((cols, rows * 2))
    px = im.load()
    t = Text()
    for y in range(0, rows * 2, 2):
        for x in range(cols):
            top = px[x, y]
            bottom = px[x, min(y + 1, rows * 2 - 1)]
            t.append(
                "▀",
                style=f"#{top[0]:02x}{top[1]:02x}{top[2]:02x} on #{bottom[0]:02x}{bottom[1]:02x}{bottom[2]:02x}",
            )
        t.append("\n")
    return t


class UserMessageCard(Static):
    """User message block: #141414 panel with thick agent-colored left border."""

    IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif")

    def __init__(self, msg: ChatMessage) -> None:
        super().__init__(classes=f"user-card mode-{msg.agent}")
        self.msg = msg

    def render(self) -> Group:
        body = Text(clean(self.msg.content), style=pal("#eeeeee"))
        parts: list[Any] = [body]
        if self.msg.attachments:
            att_line = Text()
            for att in self.msg.attachments:
                att_line.append(f" @{att} ", style=pal("bold #0a0a0a on #fab283"))
                att_line.append(" ")
            parts.append(att_line)
            for att in self.msg.attachments:
                if Path(att).suffix.lower() in self.IMAGE_EXTS:
                    try:
                        parts.append(_image_halfblocks(Path(att)))
                    except Exception:
                        continue
        return Group(*parts)


def _render_unified_diff(diff_text: str) -> Text:
    """Renders unified diff with a colored gutter: additions green, deletions red."""
    out = Text()
    old_ln = 0
    new_ln = 0
    lines = diff_text.splitlines()
    shown = 0
    add_style = pal("#d4f7dc on #13261a")
    del_style = pal("#f7ccd0 on #2b1418")
    in_hunk = False
    for raw in lines:
        if not in_hunk and (raw.startswith("---") or raw.startswith("+++")):
            continue  # the file header; inside a hunk a removed `-- comment` also starts with "---"
        if raw.startswith("\\"):
            continue  # "\ No newline at end of file" is a marker, not a context line
        if raw.startswith("@@"):
            in_hunk = True
            try:
                seg = raw.split("@@")[1].strip().split()
                old_ln = abs(int(seg[0].split(",")[0]))
                new_ln = abs(int(seg[1].split(",")[0]))
            except Exception:
                old_ln, new_ln = 1, 1
            continue
        if shown >= 55:
            out.append("   ... diff truncated ...\n", style=pal("dim #808080"))
            break
        if raw.startswith("+"):
            out.append(f" {new_ln:>4} ", style=pal("#4f6a52"))
            out.append("+ ", style=pal("bold #7fd88f"))
            out.append(f"{raw[1:]}\n", style=add_style)
            new_ln += 1
            shown += 1
        elif raw.startswith("-"):
            out.append(f" {old_ln:>4} ", style=pal("#6a4f56"))
            out.append("- ", style=pal("bold #e06c75"))
            out.append(f"{raw[1:]}\n", style=del_style)
            old_ln += 1
            shown += 1
        else:
            content = raw[1:] if raw.startswith(" ") else raw
            out.append(f" {new_ln:>4} ", style=pal("#3a3a3a"))
            out.append("  ", style=pal("#3a3a3a"))
            out.append(f"{content}\n", style=pal("#8a8a8a"))
            old_ln += 1
            new_ln += 1
            shown += 1
    return out


class _FullWidthDiff:
    """Renders a diff Text so that each added/removed line's tint runs to the right edge (like a card)."""

    def __init__(self, text: Text) -> None:
        self.text = text

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        width = options.max_width
        for line in self.text.split("\n", allow_blank=False):
            bg = ""
            for span in reversed(line.spans):
                style = str(span.style)
                if " on " in style:
                    bg = "on " + style.split(" on ", 1)[1]
                    break
            line.no_wrap = True
            line.overflow = "ellipsis"
            gap = width - line.cell_len
            if bg and gap > 0:
                line.append(" " * gap, style=bg)
            yield line


def _append_counts(target: Text, summary: str, base_style: str | None = None) -> None:
    """Appends a tool summary, tinting the `(+N -M)` counters green/red."""
    base_style = base_style or pal("#808080")
    match = re.search(r"\(\+(\d+) -(\d+)\)", summary)
    if not match:
        target.append(summary, style=base_style)
        return
    prefix = summary[: match.start()].strip()
    if prefix:
        target.append(f"{prefix} ", style=base_style)
    target.append(f"+{match.group(1)}", style=pal("bold #7fd88f"))
    target.append(" ", style=base_style)
    target.append(f"-{match.group(2)}", style=pal("bold #e06c75"))
    suffix = summary[match.end():].strip()
    if suffix:
        target.append(f" {suffix}", style=base_style)


def _display_args(arguments: Any) -> dict[str, Any]:
    """Tool arguments as the card may show them. They come from a model, so a "path" can be a list, a number or
    null: every value is turned into clean text, except the structured ones the card reads itself."""
    if not isinstance(arguments, dict):
        return {}
    shown: dict[str, Any] = {}
    for key, value in arguments.items():
        key = str(key)
        if key in ("todos", "options"):
            shown[key] = value if isinstance(value, (list, str)) else []
        elif isinstance(value, str):
            shown[key] = clean(value)
        elif value is None:
            shown[key] = ""
        else:
            shown[key] = clean(str(value))[:300]
    return shown


class ToolCallCard(Static):
    """Inline tool call renderer (→ Read, ✱ Glob/Grep, ↗ WebFetch, ← Write/Edit/MultiEdit + diff, $ Bash, # Todos)."""

    expanded: reactive[bool] = reactive(False, layout=True)  # (height: auto: expanding must re-layout)

    class StopRequested(Message):
        """Posted when the user asks to stop a background bash process from its card."""

        def __init__(self, pid: int) -> None:
            super().__init__()
            self.pid = pid

    class CopyRequested(Message):
        """Posted when the user right-clicks a card to copy its path or command."""

        def __init__(self, text: str) -> None:
            super().__init__()
            self.text = text

    def __init__(self, record: ToolCallRecord) -> None:
        super().__init__(classes="tool-card")
        self.record = record
        self.stop_state = "running" if record.pid else ""
        if record.diff or record.name in ("todowrite", "bash"):
            self.expanded = True
        self.set_class(self._is_block(record), "block")

    @staticmethod
    def _is_block(record: ToolCallRecord) -> bool:
        """Edits and commands with output are drawn as a card (one-line lookups stay plain)."""
        return bool(record.diff) or (record.name == "bash" and bool(record.output))

    def action_toggle_expanded(self) -> None:
        self.expanded = not self.expanded

    def update_record(self, record: ToolCallRecord) -> None:
        self.record = record
        if record.pid and not self.stop_state:
            self.stop_state = "running"
        if record.diff or record.name in ("todowrite", "bash"):
            self.expanded = True
        self.set_class(self._is_block(record), "block")
        self.refresh(layout=True)

    def mark_stopped(self) -> None:
        if self.record.pid:
            self.stop_state = "stopped"
            self.refresh(layout=True)

    def copy_target(self) -> str:
        args = self.record.arguments or {}
        name = self.record.name
        if name == "bash":
            return str(args.get("command") or "")
        if name in ("read", "write", "edit", "multi_edit", "apply_patch", "symbols", "diagnostics", "lint"):
            return str(args.get("filePath") or args.get("path") or "")
        if name in ("grep", "glob"):
            return str(args.get("pattern") or "")
        if name == "webfetch":
            return str(args.get("url") or "")
        return ""

    def on_click(self, event: events.Click) -> None:
        if getattr(event, "button", 1) == 3:
            text = self.copy_target()
            if text:
                self.post_message(self.CopyRequested(text))
            return
        self.expanded = not self.expanded

    def action_stop_process(self) -> None:
        if self.record.pid and self.stop_state == "running":
            self.post_message(self.StopRequested(self.record.pid))

    def _fit(self, text: str, extra: int = 0) -> str:
        """A long path/URL/command shortened in the middle (`src/very…/module.py`) to fit one line of the card."""
        room = max(24, (self.size.width or 80) - 8 - extra)
        first = text.splitlines()[0] if text else ""
        if len(text.splitlines()) > 1:
            first += " ⏎"
        if len(first) <= room:
            return first
        head = room // 3
        return first[:head] + "…" + first[-(room - head - 1):]

    def render(self) -> Group:
        """The card as one or more single lines: nothing wraps under the gutter, long lines end in an ellipsis."""
        group = self._render_card()
        for renderable in group.renderables:
            if isinstance(renderable, Text):
                renderable.no_wrap = True
                renderable.overflow = "ellipsis"
        return group

    def _render_card(self) -> Group:
        # what is drawn is a cleaned copy: escape sequences in a command, path or output must never reach the terminal
        raw = self.record
        rec = dataclasses.replace(
            raw, summary=clean(raw.summary), output=clean(raw.output), diff=clean(raw.diff),
            arguments=_display_args(raw.arguments),
        )
        name = rec.name
        args = rec.arguments or {}

        if rec.status == "running":
            line = Text()
            line.append("~ ", style=pal("#808080"))
            line.append(f"{self._format_label(name, args)}...", style=pal("italic #808080"))
            return Group(line)

        is_err = rec.status != "success"
        err_color = pal("#e06c75")

        # 1. Inline search/read/fetch tools
        if name in ("read", "glob", "grep", "webfetch") and not is_err:
            line = Text()
            if name == "read":
                fpath = args.get("filePath", ".")
                line.append("→ ", style=pal("#5c9cf5"))
                line.append(f"Read {self._fit(str(fpath), 6)}", style=pal("#a8a8a8"))
            elif name == "glob":
                pat = args.get("pattern", "*")
                line.append("✱ ", style=pal("#9d7cd8"))
                line.append(f'Glob "{self._fit(str(pat), 24)}" ', style=pal("#a8a8a8"))
                line.append(f"({rec.summary})", style=pal("#585858"))
            elif name == "grep":
                pat = args.get("pattern", "")
                line.append("✱ ", style=pal("#9d7cd8"))
                line.append(f'Grep "{self._fit(str(pat), 24)}" ', style=pal("#a8a8a8"))
                line.append(f"({rec.summary})", style=pal("#585858"))
            elif name == "webfetch":
                url = args.get("url", "")
                line.append("↗ ", style=pal("#5c9cf5"))
                line.append(f"WebFetch {self._fit(str(url), 24)} ", style=pal("#a8a8a8"))
                line.append(f"({rec.summary})", style=pal("#585858"))

            if not self.expanded or not rec.output:
                return Group(line)
            preview = "\n".join(rec.output.splitlines()[:20])
            return Group(line, Text(preview, style=pal("#686868")))

        # 2. Symbols / diagnostics / lint / git / subagent
        if name in ("symbols", "diagnostics", "lint", "git", "subagent") and not is_err:
            icons = {
                "symbols": ("#", pal("#5c9cf5")),
                "diagnostics": ("!", pal("#fab283")),
                "lint": ("~", pal("#e5c07b")),
                "git": ("*", pal("#9d7cd8")),
                "subagent": ("↳", pal("#7fd88f")),
            }
            icon, icon_color = icons[name]
            line = Text()
            line.append(f"{icon} ", style=icon_color)
            line.append(f"{name.capitalize()} ", style=pal("#a8a8a8"))
            if rec.summary:
                line.append(f"({rec.summary})", style=pal("#585858"))
            if not self.expanded or not rec.output:
                return Group(line)
            preview = "\n".join(rec.output.splitlines()[:20])
            return Group(line, Text(preview, style=pal("#686868")))

        # 3. Write / Edit / MultiEdit with inline diff block
        if name in ("write", "edit", "multi_edit", "apply_patch"):
            fpath = args.get("filePath", "")
            verb = {"write": "Write", "edit": "Edit", "multi_edit": "MultiEdit", "apply_patch": "Patch"}[name]
            header = Text()
            verb_color = {
                "write": pal("#7fd88f"),
                "edit": pal("#fab283"),
                "multi_edit": pal("#fab283"),
                "apply_patch": pal("#9d7cd8"),
            }[name]
            header.append(
                "← " if not is_err else "✗ ",
                style=verb_color if not is_err else err_color,
            )
            header.append(f"{verb} {self._fit(str(fpath), 24)} ", style=pal("#d8d8d8") if not is_err else err_color)
            _append_counts(
                header,
                rec.summary.replace(fpath, "").strip(),
                base_style=pal("#808080") if not is_err else err_color,
            )
            if not self.expanded:
                return Group(header)
            if rec.diff:
                return Group(header, _FullWidthDiff(_render_unified_diff(rec.diff)))
            if rec.output:
                return Group(header, Text(rec.output, style=err_color if is_err else pal("#808080")))
            return Group(header)

        # 3. TodoWrite checklist block
        if name == "todowrite":
            header = Text()
            header.append("# ", style=pal("bold #fab283"))
            header.append("Todos", style=pal("bold #eeeeee"))
            if not self.expanded:
                return Group(header)
            todo_lines = Text()
            raw_todos = args.get("todos") or []
            for item in raw_todos if isinstance(raw_todos, list) else []:
                if not isinstance(item, dict):
                    continue
                st = str(item.get("status", "pending"))
                content = clean(str(item.get("content", "")))
                if st == "completed":
                    todo_lines.append("[✓] ", style=pal("bold #7fd88f"))
                    todo_lines.append(f"{content}\n", style=pal("strike #808080"))
                elif st == "in_progress":
                    todo_lines.append("[•] ", style=pal("bold #fab283"))
                    todo_lines.append(f"{content}\n", style=pal("#eeeeee"))
                else:
                    todo_lines.append("[ ] ", style=pal("#585858"))
                    todo_lines.append(f"{content}\n", style=pal("#9a9a9a"))
            return Group(header, todo_lines)

        # 3b. Plan saved as a file / a question put to the user: one tidy line each, no raw block
        if name == "plan" and str(args.get("action") or "write").lower() == "write":
            header = Text()
            header.append("≡ " if not is_err else "✗ ", style=pal("bold #fab283") if not is_err else err_color)
            header.append("Plan ", style=pal("bold #eeeeee") if not is_err else err_color)
            path = rec.summary.split(": ", 1)[1] if rec.summary.startswith("plan saved: ") else rec.summary
            header.append(path, style=pal("#d8d8d8") if not is_err else err_color)
            if not self.expanded or is_err:
                return Group(header)
            preview = "\n".join(str(args.get("content") or "").splitlines()[:20])
            return Group(header, Text(preview, style=pal("#808080")))
        if name == "question":
            header = Text()
            header.append("? ", style=pal("bold #fab283") if not is_err else err_color)
            header.append(" ".join(str(args.get("question") or "").split())[:110], style=pal("#d8d8d8"))
            if is_err:
                header.append(f"  ({rec.summary})", style=pal("#585858"))
                return Group(header)
            answer = Text()
            answer.append("  → ", style=pal("#7fd88f"))
            answer.append(" ".join((rec.output or "").split())[:200], style=pal("#eeeeee"))
            return Group(header, answer)

        # 4. Bash command block (agent bash or !bang command)
        if name == "bash":
            cmd = args.get("command", "")
            is_bang = bool(args.get("bang"))
            header = Text()
            header.append("! " if is_bang else "$ ", style=pal("bold #fab283") if not is_err else err_color)
            header.append(self._fit(str(cmd), 20), style=pal("#eeeeee") if not is_err else err_color)
            if rec.duration_ms:
                header.append(f"  ({rec.duration_ms}ms)", style=pal("#585858"))
            if rec.pid:
                if self.stop_state == "stopped":
                    header.append(f"  ⏹ stopped (pid {rec.pid})", style=pal("#808080"))
                else:
                    # only this segment stops the process (a click anywhere else toggles the card)
                    header.append(f"  ⏹ stop (pid {rec.pid})", style=Style(color=pal("#e06c75"), bold=True, meta={"@click": "stop_process"}))
            if not self.expanded or not rec.output:
                return Group(header)
            body = Text()
            out_lines = rec.output.splitlines()[:24]
            for idx, raw_line in enumerate(out_lines):
                body.append("  │ ", style=pal("#3a3a3a"))
                body.append(raw_line, style=err_color if is_err else pal("#9a9a9a"))
                if idx < len(out_lines) - 1:
                    body.append("\n")
            return Group(header, body)

        # Every other tool (search, run_tests, job, sql, diagram, codemod, MCP ...): its name, then what it
        # reports, without repeating the name that the summary usually starts with. A click shows the output;
        # a failed call shows the first lines at once, because that is what you need to see.
        summary = " ".join((rec.summary or "").split())
        for prefix in (name, name.replace("_", " ")):
            if summary.lower().startswith(prefix.lower()):
                summary = summary[len(prefix):].lstrip(" :·-")
                break
        header = Text()
        header.append("✗ " if is_err else "• ", style=err_color if is_err else pal("#808080"))
        shown_name = {"sql": "SQL", "lsp": "LSP", "mcp": "MCP"}.get(name.lower(), name.replace("_", " ").capitalize())
        header.append(shown_name, style=err_color if is_err else pal("#a8a8a8"))
        if summary:
            header.append(f"  {summary}", style=err_color if is_err else pal("#686868"))
        out_lines = (rec.output or "").splitlines()
        if not out_lines or (not self.expanded and not is_err):
            return Group(header)
        shown = out_lines[: 20 if self.expanded else 6]
        body = Text()
        for idx, raw_line in enumerate(shown):
            body.append("  │ ", style=pal("#3a3a3a"))
            body.append(raw_line, style=err_color if is_err else pal("#9a9a9a"))
            body.append("\n" if idx < len(shown) - 1 else "")
        if not self.expanded and len(out_lines) > len(shown):
            body.append(f"\n  … {len(out_lines) - len(shown)} more line(s), click to expand", style=pal("#585858"))
        return Group(header, body)

    def _format_label(self, name: str, args: dict) -> str:
        if name == "read":
            return f"Reading {args.get('filePath', '')}"
        if name in ("write", "edit", "multi_edit", "apply_patch"):
            return f"Writing {args.get('filePath', '')}"
        if name == "glob":
            return f"Searching files {args.get('pattern', '*')}"
        if name == "grep":
            return f"Searching content {args.get('pattern', '')}"
        if name == "webfetch":
            return f"Fetching {args.get('url', '')}"
        if name == "bash":
            return f"Running {args.get('command', '')[:40]}"
        if name == "todowrite":
            return "Updating todos"
        if name == "plan":
            return "Saving the plan"
        if name == "question":
            return "Waiting for your answer"
        if name in ("symbols", "diagnostics", "lint", "git", "subagent"):
            return f"Running {name}"
        return name


class AssistantMessageCard(Vertical):
    """Assistant response: clean Markdown + '▣ Build · model · 1.2s' footer, with live streaming updates."""

    def __init__(
        self,
        msg: ChatMessage,
        extra_models: list[ModelInfo] | None = None,
        live: bool = False,
    ) -> None:
        super().__init__(classes="assistant-card")
        self.msg = msg
        self.extra_models = extra_models
        self._live = live
        self._stream_timer: Any = None
        self.part_of = ""  # id of the reply this card shows a stretch of (see RbitApp._show_reply)

    def compose(self) -> ComposeResult:
        yield Markdown(clean(self.msg.content), classes="assistant-md")
        yield Static(self._build_meta_text(), classes="assistant-meta")

    def on_resize(self, _event: Any) -> None:
        """Re-pin when a finished card grows after being mounted.

        The card grows in stages: mount → compose → Markdown render → reflow of
        each table/fence. On a long session (~500 widgets) those stages span far
        more frames than any fixed timer, so a pin issued on a deadline fired
        *before* the answer reached its final height and the tail stayed below
        the fold.

        Live cards are skipped: their streaming flush already re-pins on every
        update, and resize fires on each of those, which would stack redundant
        scrolls mid-stream.
        """
        if self._live:
            return
        scroll = self.parent
        if isinstance(scroll, ChatScroll) and scroll.stuck_to_bottom:
            scroll.call_after_refresh(scroll.pin_to_end)

    def _build_meta_text(self) -> Text:
        info = get_model_info(self.msg.model, self.extra_models)
        meta = Text()
        meta.append("▣ ", style=f"bold {agent_accent(self.msg.agent)}")
        if self.msg.duration_s > 0:
            suffix = f" · {self.msg.duration_s:.1f}s"
        elif self._live and not self.msg.interrupted:
            suffix = " · streaming..."
        else:
            suffix = ""
        meta.append(f"{self.msg.agent.capitalize()} · {info.name}{suffix}", style=pal("#808080"))
        if self.msg.pinned:
            meta.append(" pinned", style=pal("#f5a742"))
        if self.msg.cost_priced and self.msg.cost_usd > 0:
            meta.append(f" · ${self.msg.cost_usd:.4f}", style=pal("#808080"))
        elif self.msg.tokens and info.cost_per_1k:
            meta.append(f" · ${self.msg.tokens / 1000 * info.cost_per_1k:.4f}", style=pal("#808080"))
        if self.msg.interrupted:
            meta.append(" · interrupted", style=pal("italic #e5c07b"))
        return meta

    async def update_stream(self, new_markdown: str) -> None:
        self.msg.content = new_markdown
        try:
            self.query_one(Markdown)
        except NoMatches:
            return
        if self._stream_timer is not None:
            return  # a flush is already scheduled; it renders the latest content
        # Markdown.update reparses the whole document on every call — coalesce
        # SSE deltas to ~10 Hz instead of re-rendering on each token.
        self._stream_timer = self.set_timer(0.1, self._flush_stream_update)

    async def _flush_stream_update(self) -> None:
        self._stream_timer = None
        try:
            md = self.query_one(Markdown)
        except NoMatches:
            return
        await md.update(clean(self.msg.content))
        # Markdown.update reflows a frame later; re-pin only after it landed,
        # otherwise the freshly grown card pushes the tail out of view.
        try:
            scroll = self.parent
            if isinstance(scroll, ChatScroll):
                scroll.call_after_refresh(scroll.pin_to_end)
        except Exception:
            pass

    async def finalize(self, final_msg: ChatMessage) -> None:
        self.msg = final_msg
        self._live = False
        if self._stream_timer is not None:
            self._stream_timer.stop()
            self._stream_timer = None
        try:
            md = self.query_one(Markdown)
            meta = self.query_one(".assistant-meta", Static)
        except NoMatches:
            # The card was mounted on the very last stream chunk and has not
            # composed its children yet. Returning here would leave the answer
            # unrendered, so retry once the children exist — `compose()` picks
            # up `self.msg` only for the *initial* frame, not late updates.
            self.call_after_refresh(lambda: self._run_coro_safely(self._finalize_retry()))
            return
        await md.update(clean(final_msg.content))
        meta.update(self._build_meta_text())
        try:
            scroll = self.parent
            if isinstance(scroll, ChatScroll):
                # The turn is over: the user asked for this answer, so show it
                # even if they had scrolled up while the tools were running.
                scroll.pin_to_end(force=True)
        except Exception:
            pass

    async def seal(self, attempt: int = 0) -> None:
        """Freezes this card as one finished stretch of the answer (text written before a tool call): its
        text is rendered as it stands, with no footer; the next stretch gets a new card below the tools."""
        self._live = False
        if self._stream_timer is not None:
            self._stream_timer.stop()
            self._stream_timer = None
        try:
            md = self.query_one(Markdown)
            meta = self.query_one(".assistant-meta", Static)
        except NoMatches:
            if attempt < 20:  # not composed yet: try again after the next frame
                self.set_timer(0.1, lambda: self._run_coro_safely(self.seal(attempt + 1)))
            return
        await md.update(clean(self.msg.content))
        meta.display = False

    async def _finalize_retry(self, attempt: int = 0) -> None:
        """Further attempts at rendering the final answer after a late compose.

        Gives up silently only after ~2s: the app then rebuilds the log from the
        saved session (`RbitApp._ensure_reply_rendered`), so the answer cannot stay
        hidden just because compose was slow.
        """
        try:
            md = self.query_one(Markdown)
            meta = self.query_one(".assistant-meta", Static)
        except NoMatches:
            if attempt < 20 and self.is_attached:
                self.set_timer(
                    0.1, lambda: self._run_coro_safely(self._finalize_retry(attempt + 1))
                )
            return
        await md.update(clean(self.msg.content))
        meta.update(self._build_meta_text())
        try:
            scroll = self.parent
            if isinstance(scroll, ChatScroll):
                scroll.pin_to_end(force=True)
        except Exception:
            pass

    def _run_coro_safely(self, coro: Any) -> None:
        try:
            self.run_worker(coro, group="finalize-retry", exclusive=True)
        except Exception:
            pass


class ChatScroll(VerticalScroll):
    """Chat log that follows new output only while the user sits at the bottom."""

    stuck_to_bottom: bool = True

    #: How many extra frames to keep re-scrolling while Markdown reflows.
    PIN_RETRIES: int = 6

    #: Distance (rows) from the tail still considered "at the bottom".
    BOTTOM_TOLERANCE: float = 4.0

    def on_mount(self) -> None:
        self._pin_attempts = 0
        self._pinning = False
        self._pin_target: float | None = None

    def watch_scroll_y(self, old_value: float, new_value: float) -> None:
        super().watch_scroll_y(old_value, new_value)
        # Only a *user* scroll may disable following. Programmatic pins land on
        # an offset that was current when they were issued, while the content
        # has usually grown since — judging those as "the user scrolled up"
        # silently killed auto-follow for the rest of the turn, so the final
        # answer was appended below the fold and never seen.
        if self._pinning:
            return
        target = self._pin_target
        # A pin only excuses the *tail* offset it asked for. If the view moved
        # somewhere else entirely (the user scrolled up), that is a real user
        # action and follow must disengage.
        if target is not None and target > 0 and abs(new_value - target) < 2:
            self._pin_target = None
            return
        self._pin_target = None
        if self.max_scroll_y <= 0:
            self.stuck_to_bottom = True
            return
        self.stuck_to_bottom = new_value >= self.max_scroll_y - self.BOTTOM_TOLERANCE

    def follow_end(self) -> None:
        self.pin_to_end()

    def pin_to_end(self, force: bool = False) -> None:
        """Keeps the tail of the newest message inside the viewport.

        A single `scroll_end()` lands on the *previous* maximum scroll offset:
        mounting a card or growing a `Markdown` widget only reflows on the next
        frame, so the reply's last lines stayed below the fold (reproduced with
        a 16-row gap on a 20-chunk stream). Re-issuing the scroll after each
        refresh closes that gap; the retries absorb multi-frame Markdown
        reflow while tokens keep arriving.

        `force=True` re-engages following — used when the app itself starts a
        new turn, where the user clearly wants to see what happens next.
        """
        if force:
            self.stuck_to_bottom = True
        if not self.stuck_to_bottom:
            return
        self._scroll_to_tail()
        self._pin_attempts = 0
        self.call_after_refresh(self._apply_pin)

    def _scroll_to_tail(self) -> None:
        """Scrolls to the tail while marking the move as programmatic."""
        self._pin_target = self.max_scroll_y
        self._pinning = True
        try:
            self.scroll_end(animate=False)
        finally:
            self._pinning = False

    def reveal_tail(self) -> None:
        """Scrolls to the tail unconditionally, ignoring the follow flag.

        `pin_to_end()` deliberately respects `stuck_to_bottom` so it never fights
        a user who scrolled up. At the end of a turn that is exactly wrong: the
        user scrolled up while tools were running, and the answer they asked for
        must be shown. This bypasses the flag entirely.
        """
        self.stuck_to_bottom = True
        self._pin_target = self.max_scroll_y
        self._pinning = True
        try:
            self.scroll_end(animate=False)
        finally:
            self._pinning = False

    def _apply_pin(self) -> None:
        if not self.stuck_to_bottom:
            return
        self._scroll_to_tail()
        if self.scroll_y >= self.max_scroll_y - 1:
            return
        self._pin_attempts += 1
        if self._pin_attempts < self.PIN_RETRIES:
            self.call_after_refresh(self._apply_pin)



class SidebarPanel(Vertical):
    """Right sidebar: flat #141414 surface with Context, MCP, LSP, Todo, Modified Files."""

    def __init__(self, workspace: Path) -> None:
        super().__init__(id="sidebar")
        self.workspace = workspace

    def compose(self) -> ComposeResult:
        yield Static(id="sb-title", classes="sb-block")
        yield Static(id="sb-context", classes="sb-block")
        yield Static(id="sb-mcp", classes="sb-block")
        yield Static(id="sb-lsp", classes="sb-block")
        yield Static(id="sb-ollama", classes="sb-block")
        yield Static(id="sb-todo", classes="sb-block")
        yield Static(id="sb-files", classes="sb-block")
        yield MascotView("sb-mascot")

    def refresh_all(
        self,
        session: Session,
        model_id: str,
        api_connected: bool,
        checkpoints_count: int = 0,
        extra_models: list[ModelInfo] | None = None,
        ollama_online: bool | None = None,
        mcp_status: dict[str, dict[str, Any]] | None = None,
        mcp_configs: dict[str, dict[str, Any]] | None = None,
        permission_mode: str = "",
        lsp_servers: list[tuple[str, bool]] | None = None,
        git_branch: str = "",
    ) -> None:
        info = get_model_info(model_id, extra_models)
        used = session.active_context_tokens
        pct = min(100, round((used / max(1, info.context_window)) * 100))
        cost = session.total_cost_usd
        cost_str = f"${cost:.4f}" if 0 < cost < 0.1 else f"${cost:.2f}"

        # 1. Workspace + Active Model
        head = Text()
        head.append(self.workspace.name or str(self.workspace), style=pal("bold #eeeeee"))
        if git_branch:
            head.append(f"  {git_branch}", style=pal("#808080"))
        head.append("\n")
        head.append(f"{info.name}", style=pal("#fab283"))
        if info.provider:
            head.append(f" · {info.provider}", style=pal("#686868"))
        self.query_one("#sb-title", Static).update(head)

        # 2. Context + Visual Progress Bar + Spend
        bar_width = 18
        filled = max(0, min(bar_width, round(bar_width * pct / 100)))
        bar_color = "#7fd88f" if pct < 60 else ("#fab283" if pct < 85 else "#e06c75")
        ctx = Text()
        ctx.append("Context", style=pal("bold #eeeeee"))
        ctx.append(f"  {pct}%\n", style=pal(f"bold {bar_color}"))
        ctx.append("━" * filled, style=pal(bar_color))
        ctx.append("─" * (bar_width - filled), style=pal("#2c2c2c"))
        ctx.append("\n")
        ctx.append("Tokens  ", style=pal("#686868"))
        ctx.append(f"{used:,} / {info.context_window:,}\n", style=pal("#c8c8c8"))
        ctx.append("Spent   ", style=pal("#686868"))
        ctx.append(cost_str, style=pal("bold #eeeeee" if cost > 0 else "#808080"))
        if permission_mode:
            accent = "#e06c75" if permission_mode == "auto" else "#fab283"
            ctx.append("\nPerms   ", style=pal("#686868"))
            ctx.append(permission_mode_label(permission_mode).replace("perms: ", ""), style=pal(accent))
        if checkpoints_count:
            ctx.append("\nSaved   ", style=pal("#686868"))
            ctx.append(f"{checkpoints_count} checkpoint{'s' if checkpoints_count != 1 else ''}", style=pal("#fab283"))
        self.query_one("#sb-context", Static).update(ctx)

        # 3. MCP (hidden when no servers configured)
        mcp_block = self.query_one("#sb-mcp", Static)
        configured = list((mcp_configs or {}).keys())
        mcp_block.display = bool(configured)
        if configured:
            mcp = Text()
            mcp.append(f"MCP ({len(configured)})\n", style=pal("bold #eeeeee"))
            for name in configured[:6]:
                status = (mcp_status or {}).get(name) or {}
                if status.get("connected"):
                    mcp.append("● ", style=pal("bold #7fd88f"))
                    mcp.append(f"{name} ", style=pal("#eeeeee"))
                    count = int(status.get("tools") or 0)
                    mcp.append(f"{count}t", style=pal("#808080"))
                else:
                    mcp.append("● ", style=pal("bold #e06c75"))
                    mcp.append(f"{name} ", style=pal("#eeeeee"))
                    error = str(status.get("error") or "idle")
                    mcp.append(error[:14], style=pal("#808080"))
                mcp.append("\n")
            if len(configured) > 6:
                mcp.append(f"+{len(configured) - 6} more", style=pal("#686868"))
            mcp_block.update(mcp)

        # 4. LSP (hidden when none configured)
        lsp_block = self.query_one("#sb-lsp", Static)
        lsp_block.display = bool(lsp_servers)
        if lsp_servers:
            lsp = Text()
            lsp.append("LSP\n", style=pal("bold #eeeeee"))
            for name, running in (lsp_servers or [])[:6]:
                lsp.append("● ", style=pal("bold #7fd88f") if running else pal("#808080"))
                lsp.append(f"{name} ", style=pal("#eeeeee"))
                lsp.append("ready" if running else "idle", style=pal("#808080"))
                lsp.append("\n")
            lsp_block.update(lsp)

        # 4b. Ollama (hidden when unused)
        # only models found by Ollama discovery: a custom OpenAI-compatible endpoint on localhost is labelled "Ollama" too
        local_models = [m for m in (extra_models or []) if m.provider == "Ollama Local"]
        ollama_block = self.query_one("#sb-ollama", Static)
        ollama_block.display = ollama_online is True or bool(local_models)
        if ollama_block.display:
            ollama = Text()
            ollama.append("Ollama\n", style=pal("bold #eeeeee"))
            if ollama_online is False:
                ollama.append("● ", style=pal("#808080"))
                ollama.append("offline", style=pal("#808080"))
            elif ollama_online is None:
                ollama.append("● ", style=pal("#808080"))
                ollama.append("checking…", style=pal("#808080"))
            else:
                ollama.append("● ", style=pal("bold #7fd88f"))
                ollama.append(f"online · {len(local_models)} models", style=pal("#c8c8c8"))
            ollama_block.update(ollama)

        # 5. Todo
        todo_block = self.query_one("#sb-todo", Static)
        todo = Text()
        done = sum(1 for t in session.todos if t.status == "completed")
        if session.todos:
            todo.append("Todo", style=pal("bold #eeeeee"))
            todo.append(f"  {done}/{len(session.todos)}\n", style=pal("#7fd88f" if done == len(session.todos) else "#fab283"))
            for item in session.todos:
                if item.status == "completed":
                    todo.append("✓ ", style=pal("bold #7fd88f"))
                    todo.append(f"{clean(item.content)}\n", style=pal("strike #686868"))
                elif item.status == "in_progress":
                    todo.append("● ", style=pal("bold #fab283"))
                    todo.append(f"{clean(item.content)}\n", style=pal("#fab283"))
                elif item.status == "cancelled":
                    todo.append("✕ ", style=pal("#e06c75"))
                    todo.append(f"{clean(item.content)}\n", style=pal("#606060"))
                else:
                    todo.append("○ ", style=pal("#686868"))
                    todo.append(f"{clean(item.content)}\n", style=pal("#a0a0a0"))
        else:
            todo.append("Todo  ", style=pal("bold #eeeeee"))
            todo.append("none (/todo)", style=pal("#686868"))
        todo_block.update(todo)

        # 6. Modified Files (click a file to open its session diff)
        files = session.modified_files
        if not files:
            fblock = Text()
            fblock.append("Files  ", style=pal("bold #eeeeee"))
            fblock.append("none", style=pal("#686868"))
            self.query_one("#sb-files", Static).update(fblock)
        else:
            tot_add = sum(int(s.added) for s in files.values())
            tot_rem = sum(int(s.removed) for s in files.values())
            lines = [pal(f"[bold #eeeeee]Files ({len(files)})[/]  [#7fd88f]+{tot_add}[/] [#e06c75]-{tot_rem}[/]")]
            try:
                inner = int(self.query_one("#sb-files", Static).size.width) or 30
            except Exception:  # noqa: BLE001 - not laid out yet
                inner = 30
            for rel, stat in list(files.items())[-10:]:
                # the name gives way to the +N -M counts, and one column stays free at the right edge
                stats_len = (len(f" +{stat.added}") if stat.added else 0) + (len(f" -{stat.removed}") if stat.removed else 0)
                room = max(10, inner - stats_len - 1)
                shown_rel = clean(rel)
                short_rel = shown_rel if len(shown_rel) <= room else "…" + shown_rel[-(room - 1):]
                from urllib.parse import quote

                from textual.markup import escape as _markup_escape

                # The path travels inside a markup action: percent-encode it so `[`, `]`,
                # quotes and spaces (`pages/[id].tsx`) cannot break or crash the markup
                # (the action handler decodes it), and escape the visible label.
                safe = quote(rel.replace("\\", "/"), safe="/")
                line = f"[@click=app.open_file_diff('{safe}')]{_markup_escape(short_rel)}[/]"
                if stat.added:
                    line += pal(f" [#7fd88f]+{stat.added}[/]")
                if stat.removed:
                    line += pal(f" [#e06c75]-{stat.removed}[/]")
                lines.append(line)
            if len(files) > 10:
                lines.append(pal(f"[#686868]+{len(files) - 10} more[/]"))
            self.query_one("#sb-files", Static).update("\n".join(lines))


class AutocompletePopup(OptionList):
    """Floating completion menu for /commands and @files."""

    def __init__(self) -> None:
        super().__init__(id="autocomplete-popup")
        self.current_kind: str = ""
        self.values: list[str] = []

    def show_slash(self, prefix: str, extra: list[tuple[str, str]] | None = None) -> None:
        # Deduplicate by command name: a custom command shadows the built-in
        # one (same ids would raise DuplicateID in the option list).
        by_name: dict[str, str] = {cmd: desc for cmd, desc in SLASH_COMMANDS}
        for cmd, desc in extra or []:
            by_name[cmd] = desc
        matches = [
            (cmd, desc)
            for cmd, desc in by_name.items()
            if cmd.startswith(prefix.lower())
        ]
        if not matches:
            self.display = False
            return
        self.current_kind = "slash"
        self.values = [cmd for cmd, _ in matches]
        self.clear_options()
        for cmd, desc in matches[:10]:
            # two columns: a long description is cut with an ellipsis instead of wrapping under the command,
            # and it is italic (not grey) so it stays readable on the orange highlight
            row = Table.grid(expand=True)
            row.add_column(width=15, no_wrap=True)
            row.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
            row.add_row(Text(cmd, style="bold"), Text(desc, style="italic"))
            self.add_option(Option(row, id=cmd))
        self.highlighted = 0
        self.display = True

    def show_files(self, query: str, workspace_files: list[str]) -> None:
        q = query.lower()
        matches = list(dict.fromkeys(f for f in workspace_files if q in f.lower()))[:10]
        if not matches:
            self.display = False
            return
        self.current_kind = "file"
        self.values = matches
        self.clear_options()
        for rel in matches:
            label = Text(no_wrap=True, overflow="ellipsis")
            label.append(f"@{clean(rel)}", style=pal("#eeeeee"))
            row = Table.grid(expand=True)
            row.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
            row.add_row(label)  # a Table cell keeps it on one line; bare Text gets re-wrapped
            self.add_option(Option(row, id=rel))
        self.highlighted = 0
        self.display = True

    def accept_highlighted(self) -> tuple[str, str] | None:
        if not self.display or self.highlighted is None or not self.values:
            return None
        idx = self.highlighted
        if 0 <= idx < len(self.values):
            val = self.values[idx]
            kind = self.current_kind
            self.display = False
            return kind, val
        return None


class BottomStatusBar(Static):
    """1-line bottom footer: 'cwd:branch' on left, '• rbit v1.2.0' on right."""

    def __init__(self) -> None:
        super().__init__(id="status-bar")
        self._cwd = ""
        self._branch = ""

    def update_bar(self, workspace: Path, branch: str) -> None:
        self._cwd = str(workspace)
        self._branch = branch
        self.refresh()

    def render(self) -> Table:
        grid = Table.grid(expand=True)
        grid.add_column(justify="left", ratio=1)
        grid.add_column(justify="right")

        left = Text()
        cwd = self._cwd
        home = str(Path.home())
        try:
            rel = Path(cwd).relative_to(home)
            cwd = "~" if str(rel) == "." else "~" + os.sep + str(rel)
        except ValueError:
            pass  # not under the home directory ("/home/user2" is not under "/home/user")
        right = Text()
        right.append("• ", style=pal("bold #7fd88f"))
        right.append("rbit ", style=pal("bold #eeeeee"))
        right.append(f"v{__version__}", style=pal("#808080"))
        # on a narrow terminal the path gives way (keeping its tail, the project folder), never runs into the version
        branch = f":{self._branch}" if self._branch else ""
        if self.size.width:  # (not laid out yet: nothing to fit)
            room = self.size.width - len(right.plain) - 2 - len(branch)
            if len(cwd) > room:
                cwd = "…" + cwd[-max(1, room - 1):] if room > 1 else ""
        left.append(cwd, style=pal("#808080"))
        if branch:
            left.append(branch, style=pal("#686868"))

        grid.add_row(left, right)
        return grid

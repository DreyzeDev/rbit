"""Modal dialogs for rbit: Commands (Ctrl+P), Select model, Themes, Sessions, Checkpoints, Todo, Connect API, Permission."""

from __future__ import annotations

import re
import time
from typing import Any

from rich.table import Table
from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Markdown, OptionList, Static
from textual.widgets.option_list import Option

from .palette import pal
from .textsafe import clean
from .models import (
    AVAILABLE_MODELS,
    CheckpointMeta,
    ModelInfo,
    Session,
    TodoItem,
    search_session,
    short_id,
)
from .permissions import mode_table, normalize_permission_mode
from .themes import CURATED_THEMES


PALETTE_ITEMS: list[tuple[str, str, str, str]] = [
    ("Suggested", "models", "Switch model", "f2"),
    ("Suggested", "new_session", "New session", "ctrl+n"),
    ("Suggested", "todo", "Manage Todo list", "ctrl+o"),
    ("Suggested", "checkpoint", "Save workspace checkpoint", "/checkpoint"),
    ("Agent", "toggle_agent", "Switch agent (Build ↔ Plan)", "tab"),
    ("Agent", "init", "Initialize / analyze workspace", "/init"),
    ("Session", "sessions", "Switch session", "/sessions"),
    ("Session", "rewind", "Rewind to saved checkpoint", "/rewind"),
    ("Session", "export", "Export session to Markdown", "/export"),
    ("Session", "undo", "Undo last file edit", "/undo"),
    ("Session", "redo", "Redo file edit", "/redo"),
    ("Session", "undo_turn", "Undo every file edit of the last turn", "/undoturn"),
    ("Session", "cost", "Show estimated session cost", "/cost"),
    ("Session", "compact", "Compact session context", "/compact"),
    ("Session", "retry", "Re-run the last prompt", "/retry"),
    ("Session", "fork", "Fork session into a new branch", "/fork"),
    ("Session", "commit", "Draft/confirm a Git commit", "/commit"),
    ("Session", "copy", "Copy the last answer", "ctrl+y"),
    ("Session", "search", "Search session messages", "ctrl+f"),
    ("Session", "diff", "View modified files diff summary", "/diff"),
    ("Session", "plans", "List saved plans or open one (/plans 1)", "/plans"),
    ("Session", "skills", "Open Skill Library (run, create, or install)", "/skill"),
    ("Session", "clear", "Clear messages", "ctrl+l"),
    ("System", "stop_background", "Stop background shells", "f6"),
    ("System", "toggle_sidebar", "Toggle sidebar", "ctrl+b"),
    ("System", "theme", "Switch theme", "ctrl+t"),
    ("System", "effort", "Switch reasoning effort", "/effort"),
    ("System", "connect", "Connect provider / API key", "/connect"),
    ("System", "doctor", "Run system & API diagnostics", "/doctor"),
    ("System", "update", "Update rbit from GitHub", "/update"),
    ("System", "help", "Help & keybindings", "/help"),
    ("System", "exit", "Exit rbit", "ctrl+q"),
]


def format_context_window(tokens: int) -> str:
    """`128000` -> `128k`, `1000000` -> `1M`, `2097152` -> `2.1M`."""
    if tokens >= 1_000_000:
        millions = tokens / 1_000_000
        return f"{millions:.0f}M" if abs(millions - round(millions)) < 0.05 else f"{millions:.1f}M"
    return f"{tokens // 1000}k" if tokens >= 1000 else str(tokens)


def _modal_header(title: str) -> Table:
    grid = Table.grid(expand=True)
    # one line per row: a long name ends in an ellipsis instead of wrapping into the next row's space
    grid.add_column(justify="left", ratio=1, no_wrap=True, overflow="ellipsis")
    grid.add_column(justify="right", no_wrap=True)
    grid.add_row(Text(title, style=pal("bold #eeeeee")), Text("esc", style=pal("#808080")))
    return grid


def _fold_text(text: str, width: int = 60) -> str:
    """Breaks over-long unbroken tokens (paths, URLs) after `/` or `\\` instead of mid-word; spaces wrap on their own."""
    lines: list[str] = []
    for raw in text.split("\n"):
        tokens: list[str] = []
        for token in raw.split(" "):
            parts: list[str] = []
            while len(token) > width:
                cut = max(token.rfind("/", 0, width), token.rfind("\\", 0, width))
                cut = cut + 1 if cut > width // 3 else width
                parts.append(token[:cut])
                token = token[cut:]
            parts.append(token)
            tokens.append("\n".join(parts))
        lines.append(" ".join(tokens))
    return "\n".join(lines)


def _short_time(stamp: str) -> str:
    """`2026-11-30T10:00:00` -> `30 Nov 10:00` (the raw ISO string if it cannot be read)."""
    from datetime import datetime

    try:
        return datetime.fromisoformat(stamp).strftime("%d %b %H:%M")
    except ValueError:
        return stamp[:16].replace("T", " ")


_PERMISSION_TITLES = {
    "bash": "Run this command?",
    "terminal": "Run this command in the shell?",
    "shell": "Run this command?",
    "edit": "Change this file?",
    "write": "Write this file?",
    "multi_edit": "Change this file?",
    "apply_patch": "Apply this patch?",
    "webfetch": "Fetch this address?",
    "remote": "Run this remote action?",
    "untrusted": "Change something after outside content?",
}


def _one_line(text: Text) -> Table:
    """A single-line row: Textual's OptionList re-wraps bare Text, a Table cell honours no_wrap."""
    text.no_wrap = True
    text.overflow = "ellipsis"
    grid = Table.grid(expand=True)
    grid.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
    grid.add_row(text)
    return grid


def _two_col_option(left_text: str, right_text: str = "", active_dot: bool = False) -> Table:
    left_text, right_text = clean(left_text), clean(right_text)  # titles, todos and labels come from sessions and models
    grid = Table.grid(expand=True)
    grid.add_column(justify="left", ratio=1, no_wrap=True, overflow="ellipsis")
    grid.add_column(width=2)  # gap so a truncated title never touches the right-hand label
    grid.add_column(justify="right", no_wrap=True)
    ltxt = Text(no_wrap=True, overflow="ellipsis")
    if active_dot:
        ltxt.append("• ", style="bold")
    ltxt.append(left_text.replace("\n", " "))
    rtxt = Text(right_text, style="italic", no_wrap=True)  # not `dim`: that is unreadable on the orange highlight
    grid.add_row(ltxt, "", rtxt)
    return grid


HELP_MARKDOWN = """
# rbit Keybindings & Power Commands

## Navigation
- `tab` — switch Build ↔ Plan agent
- `ctrl+p` — command palette
- `ctrl+b` — toggle right sidebar (Context / MCP / LSP / Ollama / Todo / Files)
- `f2` — switch model
- `ctrl+t` — switch theme
- `ctrl+o` — Todo manager
- `ctrl+n` — new session
- `ctrl+y` — copy last answer
- `ctrl+f` — search session messages and tool output
- `f3` — prompt history search
- `f6` — stop background shell processes
- `f7` — collapse all tool cards
- `f8` / `f9` — narrow / widen the sidebar
- `ctrl+r` — re-run the last prompt
- `ctrl+l` — clear messages
- `enter` (on a tool card) — expand / collapse it
- `ctrl+q` — quit

## Prompt shorthands
- `!<command>` — direct shell execution (zero LLM tokens)
- `@filename` — fuzzy-attach project file
- `@diff` / `@git` — attach git diff / branch+status+log
- `@staged` / `@tree` — attach staged diff / workspace tree

## Slash commands
- `/checkpoint [n]` / `/rewind` — save or restore workspace snapshot
- `/remember <rule>` — persistent project memory
- `/export` / `/compact` — export session / compact context
- `/retry` / `/fork [N]` — re-run last prompt / branch session
- `/commit [yes]` — draft or confirm a Git commit
- `/doctor` — environment check
- `/copy` — copy last answer
- `/models` / `/themes` — switch model or theme
- `/effort [auto|low|medium|high]` — reasoning effort for o-series / R1 models
- `/todo [task]` — Todo checklist manager
- `/undo` / `/redo` — revert or reapply edits
- `/diff` — modified files summary
- `/search <query>` — search session messages and tool output
- `/help` / `F1` — this screen
"""


class PlanViewerModal(ModalScreen[None]):
    """A saved plan (`.rbit/plans/*.md`) rendered as Markdown."""

    BINDINGS = [Binding("escape", "close", "Close")]

    def __init__(self, name: str, body: str) -> None:
        super().__init__()
        self.plan_name = clean(name)
        self.body = clean(body)[:60000] + ("\n\n… (truncated)" if len(body) > 60000 else "")

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal help-modal"):
            yield Static(_modal_header(f"Plan — {self.plan_name}"), classes="oc-modal-header")
            with VerticalScroll(id="plan-scroll"):
                yield Markdown(self.body, id="plan-content")
            yield Label("esc close", classes="oc-modal-foot")

    def action_close(self) -> None:
        self.dismiss(None)


class PromptHistoryModal(ModalScreen[str | None]):
    """Searchable prompt history (f3). Enter picks a prompt into the input."""

    BINDINGS = [Binding("escape", "cancel", "Close")]

    def __init__(self, history: list[str]) -> None:
        super().__init__()
        # History is stored oldest-first; show newest first, deduped.
        self._all = list(dict.fromkeys(reversed(history)))
        self._query = ""
        self._prompts: dict[str, str] = {}

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal"):
            yield Static(_modal_header("Prompt history"), classes="oc-modal-header")
            yield Input(placeholder="Filter history…", id="history-filter", classes="oc-modal-search")
            yield OptionList(id="history-list", classes="oc-modal-list")
            yield Label("enter pick · esc close", classes="oc-modal-foot")

    def on_mount(self) -> None:
        self.query_one("#history-filter", Input).focus()
        self._refresh_list()

    def _refresh_list(self) -> None:
        ol = self.query_one("#history-list", OptionList)
        ol.clear_options()
        self._prompts = {}
        for item in self._all:
            if self._query.lower() in item.lower():
                option_id = f"h{len(self._prompts)}"
                self._prompts[option_id] = item
                # Text, not str: prompts may contain "[...]" which is markup.
                ol.add_option(Option(_one_line(Text(clean(item)[:160].replace("\n", " "))), id=option_id))
        if not ol.option_count:
            empty = "No matching prompts." if self._query else "No prompt history yet."
            ol.add_option(Option(Text(empty, style=pal("#808080")), disabled=True))
        else:
            ol.highlighted = 0

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "history-filter":
            self._query = event.value
            self._refresh_list()

    @on(Input.Submitted, "#history-filter")
    def _on_history_enter(self) -> None:
        """Enter in the filter picks the highlighted prompt (the footer says so)."""
        ol = self.query_one("#history-list", OptionList)
        if ol.highlighted is not None:
            full = self._prompts.get(ol.get_option_at_index(ol.highlighted).id or "")
            if full is not None:
                self.dismiss(full)

    def key_down(self) -> None:
        self.query_one("#history-list", OptionList).action_cursor_down()

    def key_up(self) -> None:
        self.query_one("#history-list", OptionList).action_cursor_up()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        full = self._prompts.get(event.option_id or "")
        if full is not None:
            self.dismiss(full)

    def action_cancel(self) -> None:
        self.dismiss(None)


def markdown_diff_block(body: str) -> str:
    """The diff as a fenced Markdown block. The fence is longer than any run of backticks in the
    diff, so a changed README with its own ``` lines cannot close the block early and spill the
    rest of the diff out as ordinary Markdown."""
    longest = max((len(run) for run in re.findall(r"`+", body)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}diff\n{body}\n{fence}"


class DiffViewerModal(ModalScreen[None]):
    """Unified diff for one modified file (opened from the sidebar)."""

    BINDINGS = [Binding("escape", "close", "Close")]

    MAX_DIFF_CHARS = 60000

    def __init__(self, rel: str, diff_text: str) -> None:
        super().__init__()
        self.rel = clean(rel)
        self.diff_text = clean(diff_text) or "(no changes recorded for this file)"

    def compose(self) -> ComposeResult:
        body = self.diff_text
        if len(body) > self.MAX_DIFF_CHARS:
            body = body[: self.MAX_DIFF_CHARS] + "\n… (diff truncated)"
        from .widgets import _render_unified_diff  # the same coloured gutter as the chat card

        with Vertical(classes="oc-modal help-modal"):
            yield Static(_modal_header(f"Diff — {self.rel}"), classes="oc-modal-header")
            with VerticalScroll(id="diff-scroll"):
                yield Static(_render_unified_diff(body), id="diff-content")
            yield Label("esc close", classes="oc-modal-foot")

    def action_close(self) -> None:
        self.dismiss(None)


class HelpModal(ModalScreen[None]):
    """Full-screen keybindings cheat sheet (F1 / /help)."""

    BINDINGS = [
        Binding("escape", "close", "Close"),
        Binding("f1", "close", "Close"),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal help-modal"):
            yield Static(_modal_header("Help & keybindings"), classes="oc-modal-header")
            with VerticalScroll(id="help-scroll"):
                yield Markdown(HELP_MARKDOWN, id="help-content")
            yield Label("esc / f1 close", classes="oc-modal-foot")

    def action_close(self) -> None:
        self.dismiss(None)


class CommandPaletteModal(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Close")]

    def __init__(self, recents: list[str] | None = None) -> None:
        super().__init__()
        known = {item[1] for item in PALETTE_ITEMS}
        self.recents = list(dict.fromkeys(item for item in (recents or []) if item in known))  # no duplicate option ids
        self._filtered: list[str] = []

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal"):
            yield Static(_modal_header("Commands"), classes="oc-modal-header")
            yield Input(placeholder="Search", id="palette-search", classes="oc-modal-search")
            yield OptionList(id="palette-list", classes="oc-modal-list")
            yield Label("", id="palette-foot", classes="oc-modal-foot")

    def on_mount(self) -> None:
        self._populate("")
        self.query_one("#palette-search", Input).focus()

    def _add_option(self, item: tuple[str, str, str, str]) -> None:
        _group, act_id, title, shortcut = item
        self._filtered.append(act_id)
        self.query_one("#palette-list", OptionList).add_option(
            Option(_two_col_option(title, shortcut), id=act_id)
        )

    def _add_header(self, title: str, spaced: bool = False) -> None:
        olist = self.query_one("#palette-list", OptionList)
        if spaced:
            olist.add_option(None)
        olist.add_option(Option(Text(title, style=pal("bold #fab283")), disabled=True))

    def _populate(self, query: str) -> None:
        q = query.lower().strip()
        olist = self.query_one("#palette-list", OptionList)
        olist.clear_options()
        self._filtered.clear()

        foot = self.query_one("#palette-foot", Label)
        if self.recents and not q:
            last_title = next(
                (item[2] for item in PALETTE_ITEMS if item[1] == self.recents[0]), self.recents[0]
            )
            foot.update(Text(f"last used: {last_title}", style=pal("#808080")))
        else:
            foot.update("")

        if q:
            matches = [
                item
                for item in PALETTE_ITEMS
                if q in item[2].lower() or q in item[1].lower() or q in item[0].lower()
            ]
            matches.sort(key=lambda item: (0 if item[1] in self.recents else 1))
            for item in matches:
                self._add_option(item)
        else:
            recent_items = [
                item
                for recency_id in self.recents
                for item in PALETTE_ITEMS
                if item[1] == recency_id
            ]
            if recent_items:
                self._add_header("Recent")
                for item in recent_items:
                    self._add_option(item)
            last_group = ""
            for item in PALETTE_ITEMS:
                if item[1] in self.recents:
                    continue
                if item[0] != last_group:
                    self._add_header(item[0], spaced=bool(last_group) or bool(recent_items))
                    last_group = item[0]
                self._add_option(item)

        if self._filtered:
            for idx in range(olist.option_count):
                opt = olist.get_option_at_index(idx)
                if not opt.disabled:
                    olist.highlighted = idx
                    break

    @on(Input.Changed, "#palette-search")
    def _on_search(self, event: Input.Changed) -> None:
        self._populate(event.value)

    @on(Input.Submitted, "#palette-search")
    def _on_enter_search(self) -> None:
        olist = self.query_one("#palette-list", OptionList)
        if olist.highlighted is not None:
            opt = olist.get_option_at_index(olist.highlighted)
            if opt.id:
                self.dismiss(opt.id)

    @on(OptionList.OptionSelected, "#palette-list")
    def _on_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_id:
            self.dismiss(event.option_id)

    def key_down(self) -> None:
        self.query_one("#palette-list", OptionList).action_cursor_down()

    def key_up(self) -> None:
        self.query_one("#palette-list", OptionList).action_cursor_up()

    def action_cancel(self) -> None:
        self.dismiss(None)


class ModelSelectorModal(ModalScreen[str | None]):
    BINDINGS = [
        Binding("escape", "cancel", "Close"),
        Binding("delete", "delete_model", "Delete model"),
        Binding("ctrl+d", "delete_model", "Delete model"),
        Binding("ctrl+x", "delete_provider", "Delete provider"),
    ]

    def __init__(
        self,
        active_model: str,
        extra_models: list[ModelInfo] | None = None,
        accepts_model_refresh: bool = False,
        on_delete_model: Any = None,
        on_delete_provider: Any = None,
    ) -> None:
        super().__init__()
        self.active_model = active_model
        #: Whether a background discovery may inject models into an open modal.
        #: Opt-in only: the startup worker used to race with the user opening
        #: the picker, so the list changed under their cursor.
        self.accepts_model_refresh = accepts_model_refresh
        self.on_delete_model = on_delete_model
        self.on_delete_provider = on_delete_provider
        self._builtin_ids = {m.id for m in AVAILABLE_MODELS}
        self.all_models: list[ModelInfo] = list(AVAILABLE_MODELS)
        existing_ids = {m.id for m in self.all_models}
        for em in extra_models or []:
            if em.id not in existing_ids:
                self.all_models.append(em)
                existing_ids.add(em.id)

    def refresh_models(self, extra_models: list[ModelInfo]) -> None:
        """Adds models discovered after the modal opened and repaints the list."""
        existing_ids = {m.id for m in self.all_models}
        added = 0
        for em in extra_models:
            if em.id not in existing_ids:
                self.all_models.append(em)
                existing_ids.add(em.id)
                added += 1
        if added and self.is_attached:
            query = ""
            try:
                query = self.query_one("#model-search", Input).value
            except Exception:
                pass
            # keep the user's place: `_populate` rebuilds the list and used to snap the highlight back to
            # the first row, so Enter right after the discovery picked the wrong model
            keep_id = ""
            try:
                olist = self.query_one("#model-list", OptionList)
                if olist.highlighted is not None:
                    keep_id = olist.get_option_at_index(olist.highlighted).id or ""
            except Exception:  # noqa: BLE001 - nothing highlighted yet
                pass
            self._populate(query)
            if keep_id:
                try:
                    olist = self.query_one("#model-list", OptionList)
                    olist.highlighted = olist.get_option_index(keep_id)
                except Exception:  # noqa: BLE001 - the option is gone (filtered out)
                    pass

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal"):
            yield Static(_modal_header("Select model"), classes="oc-modal-header")
            yield Input(placeholder="Search models or enter custom provider/model...", id="model-search", classes="oc-modal-search")
            yield OptionList(id="model-list", classes="oc-modal-list")
            yield Label("enter select · del/ctrl+d delete model · ctrl+x delete provider · esc close", classes="oc-modal-foot")

    def on_mount(self) -> None:
        self._populate("")
        self.query_one("#model-search", Input).focus()

    def _populate(self, query: str) -> None:
        q = query.lower().strip()
        olist = self.query_one("#model-list", OptionList)
        olist.clear_options()

        last_prov = ""
        matched_ids: list[str] = []
        grouped: dict[str, list[ModelInfo]] = {}
        for m in self.all_models:
            grouped.setdefault(m.provider, []).append(m)
        ordered = [m for models in grouped.values() for m in models]
        for m in ordered:
            hay = f"{m.id} {m.name} {m.provider}".lower()
            if q and q not in hay:
                continue
            if m.provider != last_prov and not q:
                if last_prov:
                    olist.add_option(None)
                olist.add_option(Option(Text(m.provider, style=pal("bold #fab283")), disabled=True))
                last_prov = m.provider
            matched_ids.append(m.id)
            right = "Free" if m.cost_per_1k == 0 else format_context_window(m.context_window)
            olist.add_option(
                Option(
                    _two_col_option(m.name, right, active_dot=(m.id == self.active_model)),
                    id=m.id,
                )
            )

        if q and q not in [mid.lower() for mid in matched_ids]:
            custom = query.strip()
            olist.add_option(Option(_two_col_option(f"Use custom: {custom}", "Custom"), id=custom))

        for idx in range(olist.option_count):
            opt = olist.get_option_at_index(idx)
            if not opt.disabled:
                olist.highlighted = idx
                break

    @on(Input.Changed, "#model-search")
    def _on_search(self, event: Input.Changed) -> None:
        self._populate(event.value)

    @on(Input.Submitted, "#model-search")
    def _on_submit(self) -> None:
        olist = self.query_one("#model-list", OptionList)
        if olist.highlighted is not None:
            opt = olist.get_option_at_index(olist.highlighted)
            if opt.id:
                self.dismiss(opt.id)

    @on(OptionList.OptionSelected, "#model-list")
    def _on_opt(self, event: OptionList.OptionSelected) -> None:
        if event.option_id:
            self.dismiss(event.option_id)

    def key_down(self) -> None:
        self.query_one("#model-list", OptionList).action_cursor_down()

    def key_up(self) -> None:
        self.query_one("#model-list", OptionList).action_cursor_up()

    def _highlighted_model(self) -> ModelInfo | None:
        olist = self.query_one("#model-list", OptionList)
        if olist.highlighted is None:
            return None
        opt = olist.get_option_at_index(olist.highlighted)
        if not opt.id:
            return None
        return next((m for m in self.all_models if m.id == opt.id), None)

    def action_delete_model(self) -> None:
        m = self._highlighted_model()
        if m is None:
            return
        if m.id in self._builtin_ids:
            self.app.notify("Built-in models cannot be deleted", severity="warning", timeout=2.5)
            return
        removed = self.on_delete_model(m.id) if callable(self.on_delete_model) else True
        if removed:
            self.all_models = [x for x in self.all_models if x.id != m.id]
            q = self.query_one("#model-search", Input).value
            self._populate(q)
            self.app.notify(f"Deleted model: {m.name}", timeout=2.5)

    def action_delete_provider(self) -> None:
        m = self._highlighted_model()
        if m is None:
            return
        if m.id in self._builtin_ids and not any(x.provider == m.provider and x.id not in self._builtin_ids for x in self.all_models):
            self.app.notify("Built-in provider cannot be deleted", severity="warning", timeout=2.5)
            return
        provider = m.provider
        count = self.on_delete_provider(provider) if callable(self.on_delete_provider) else 0
        self.all_models = [x for x in self.all_models if not (x.provider == provider and x.id not in self._builtin_ids)]
        q = self.query_one("#model-search", Input).value
        self._populate(q)
        self.app.notify(f"Deleted provider `{provider}` ({count} models)", timeout=3.0)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ThemeSelectorModal(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Close")]

    def __init__(self, current_theme: str) -> None:
        super().__init__()
        self.original_theme = current_theme

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal"):
            yield Static(_modal_header("Themes"), classes="oc-modal-header")
            yield Input(placeholder="Search themes", id="theme-search", classes="oc-modal-search")
            yield OptionList(id="theme-list", classes="oc-modal-list")

    def on_mount(self) -> None:
        self._populate("")
        self.query_one("#theme-search", Input).focus()

    def _populate(self, query: str) -> None:
        q = query.lower().strip()
        olist = self.query_one("#theme-list", OptionList)
        olist.clear_options()
        sel_idx = 0
        shown = 0
        for tid, label in CURATED_THEMES:
            if q and q not in tid.lower() and q not in label.lower():
                continue
            is_cur = tid == self.original_theme
            olist.add_option(Option(_two_col_option(label, tid, active_dot=is_cur), id=tid))
            if is_cur:
                sel_idx = shown
            shown += 1
        if shown:
            olist.highlighted = sel_idx

    @on(Input.Changed, "#theme-search")
    def _on_search(self, event: Input.Changed) -> None:
        self._populate(event.value)

    @on(Input.Submitted, "#theme-search")
    def _on_theme_search_enter(self) -> None:
        olist = self.query_one("#theme-list", OptionList)
        if olist.highlighted is not None:
            opt = olist.get_option_at_index(olist.highlighted)
            if opt.id:
                self.dismiss(opt.id)

    @on(OptionList.OptionHighlighted, "#theme-list")
    def _on_highlight(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_id and event.option_id in self.app.available_themes:
            self.app.theme = event.option_id

    @on(OptionList.OptionSelected, "#theme-list")
    def _on_select(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option_id)

    def key_down(self) -> None:
        self.query_one("#theme-list", OptionList).action_cursor_down()

    def key_up(self) -> None:
        self.query_one("#theme-list", OptionList).action_cursor_up()

    def action_cancel(self) -> None:
        if self.original_theme in self.app.available_themes:
            self.app.theme = self.original_theme
        self.dismiss(None)


EFFORT_CHOICES: list[tuple[str, str, str]] = [
    ("auto", "Auto", "medium for reasoning models, omitted otherwise"),
    ("low", "Low", "fastest, least reasoning tokens"),
    ("medium", "Medium", "balanced default"),
    ("high", "High", "deepest reasoning, slowest and costliest"),
]


class EffortSelectorModal(ModalScreen[str | None]):
    """Picks the reasoning effort sent as `reasoning_effort` for reasoning models."""

    BINDINGS = [Binding("escape", "cancel", "Close")]

    def __init__(self, current_effort: str, model_id: str = "") -> None:
        super().__init__()
        self.current_effort = current_effort if current_effort in {e[0] for e in EFFORT_CHOICES} else "auto"
        self.model_id = model_id

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal"):
            yield Static(_modal_header("Reasoning effort"), classes="oc-modal-header")
            if self.model_id:
                yield Label(Text.assemble(("Model  ", pal("#808080")), (self.model_id, pal("bold #fab283"))), classes="oc-modal-sub")
            yield OptionList(id="effort-list", classes="oc-modal-list")
            yield Label(
                "Sent only to reasoning models (o-series, DeepSeek R, QwQ, thinking models).",
                classes="oc-modal-foot",
            )

    def on_mount(self) -> None:
        olist = self.query_one("#effort-list", OptionList)
        selected = 0
        for idx, (effort_id, label, description) in enumerate(EFFORT_CHOICES):
            olist.add_option(
                Option(
                    _two_col_option(label, description, active_dot=effort_id == self.current_effort),
                    id=effort_id,
                )
            )
            if effort_id == self.current_effort:
                selected = idx
        olist.highlighted = selected
        olist.focus()

    @on(OptionList.OptionSelected, "#effort-list")
    def _on_select(self, event: OptionList.OptionSelected) -> None:
        if event.option_id:
            self.dismiss(event.option_id)

    def action_cancel(self) -> None:
        self.dismiss(None)


class SessionPickerModal(ModalScreen[tuple[str, str] | None]):
    BINDINGS = [
        Binding("escape", "cancel", "Close"),
        Binding("ctrl+d", "del_sess", "Delete"),
    ]

    def __init__(self, sessions: list[Session], current_id: str) -> None:
        super().__init__()
        self.sessions = sessions
        self.current_id = current_id
        self._delete_armed: tuple[str, float] | None = None

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal"):
            yield Static(_modal_header("Sessions"), classes="oc-modal-header")
            yield OptionList(id="session-list", classes="oc-modal-list")
            yield Label("enter switch · ctrl+d delete · esc close", classes="oc-modal-foot")

    def on_mount(self) -> None:
        olist = self.query_one("#session-list", OptionList)
        olist.add_option(Option(_two_col_option("+ New session", "ctrl+n"), id="__new__"))
        for s in self.sessions:
            olist.add_option(
                Option(
                    _two_col_option(
                        s.title[:38],
                        f"{len(s.messages)} msg · {s.created_at}",
                        active_dot=(s.id == self.current_id),
                    ),
                    id=s.id,
                )
            )
        olist.highlighted = 0
        olist.focus()

    @on(OptionList.OptionSelected, "#session-list")
    def _on_sel(self, event: OptionList.OptionSelected) -> None:
        if event.option_id == "__new__":
            self.dismiss(("new", ""))
        elif event.option_id:
            self.dismiss(("switch", event.option_id))

    #: Seconds within which a second Ctrl+D confirms the deletion.
    DELETE_CONFIRM_WINDOW = 3.0

    def action_del_sess(self) -> None:
        olist = self.query_one("#session-list", OptionList)
        if olist.highlighted is None or olist.highlighted <= 0:
            return
        if olist.highlighted - 1 >= len(self.sessions):
            return
        target = self.sessions[olist.highlighted - 1]
        now = time.monotonic()
        armed = self._delete_armed
        if armed is not None and armed[0] == target.id and now - armed[1] <= self.DELETE_CONFIRM_WINDOW:
            self._delete_armed = None
            self.dismiss(("delete", target.id))
            return
        # First press only arms the deletion: it is irreversible.
        self._delete_armed = (target.id, now)
        self.notify(
            f"Press ctrl+d again within {self.DELETE_CONFIRM_WINDOW:.0f}s to delete "
            f"“{target.title[:30]}”.",
            severity="warning",
            timeout=self.DELETE_CONFIRM_WINDOW,
        )

    def action_cancel(self) -> None:
        self.dismiss(None)


class CheckpointModal(ModalScreen[tuple[str, str] | None]):
    """Time-travel modal for creating or rewinding Git-free workspace checkpoints."""

    BINDINGS = [Binding("escape", "cancel", "Close")]

    def __init__(self, checkpoints: list[CheckpointMeta]) -> None:
        super().__init__()
        self.checkpoints = checkpoints

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal"):
            yield Static(_modal_header("Workspace Checkpoints"), classes="oc-modal-header")
            yield Input(placeholder="New checkpoint label (press Enter to save)...", id="cp-input", classes="oc-modal-search")
            yield OptionList(id="cp-list", classes="oc-modal-list")
            yield Label("enter on list = rewind workspace · esc close", classes="oc-modal-foot")

    def on_mount(self) -> None:
        olist = self.query_one("#cp-list", OptionList)
        if not self.checkpoints:
            olist.add_option(Option(Text("No checkpoints yet — type a label above to create one", style=pal("#808080")), disabled=True))
            self.query_one("#cp-input", Input).focus()
        else:
            for cp in self.checkpoints:
                olist.add_option(
                    Option(
                        _two_col_option(f"↺ {cp.label}", f"{cp.file_count} files · {_short_time(cp.created_at)}"),
                        id=cp.id,
                    )
                )
            olist.highlighted = 0
            olist.focus()

    @on(Input.Submitted, "#cp-input")
    def _on_create(self, event: Input.Submitted) -> None:
        label = event.value.strip() or "Manual checkpoint"
        self.dismiss(("create", label))

    @on(OptionList.OptionSelected, "#cp-list")
    def _on_rewind(self, event: OptionList.OptionSelected) -> None:
        if event.option_id:
            self.dismiss(("restore", event.option_id))

    def action_cancel(self) -> None:
        self.dismiss(None)


class TodoManagerModal(ModalScreen[list[TodoItem] | None]):
    """Interactive Todo manager (/todo)."""

    BINDINGS = [
        Binding("escape", "save_and_close", "Done"),
        # (ctrl+d alone never fired: the focused new-task Input binds it to "delete right", and a
        # focused widget's bindings win over the screen's)
        Binding("f4,ctrl+d", "delete_task", "Delete"),
        Binding("ctrl+p", "cycle_prio", "Priority"),
    ]

    STATUS_CYCLE = ["pending", "in_progress", "completed"]

    def __init__(self, todos: list[TodoItem]) -> None:
        super().__init__()
        self.todos: list[TodoItem] = [TodoItem.from_dict(t.to_dict()) for t in todos]

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal"):
            yield Static(_modal_header("Todos"), classes="oc-modal-header")
            yield Input(placeholder="Add new task and press Enter...", id="todo-new-input", classes="oc-modal-search")
            yield OptionList(id="todo-modal-list", classes="oc-modal-list")
            yield Label("enter toggle · ctrl+p priority · f4 delete · esc save", classes="oc-modal-foot")

    def on_mount(self) -> None:
        self._refresh_list()
        self.query_one("#todo-new-input", Input).focus()

    def _refresh_list(self, keep_idx: int = 0) -> None:
        olist = self.query_one("#todo-modal-list", OptionList)
        olist.clear_options()
        for idx, t in enumerate(self.todos):
            mark = "[✓]" if t.status == "completed" else ("[•]" if t.status == "in_progress" else "[ ]")
            # Index as id: todo ids may repeat (hand-edited or legacy sessions).
            olist.add_option(Option(_two_col_option(f"{mark} {t.content}", t.priority), id=f"todo-{idx}"))
        if self.todos:
            olist.highlighted = min(max(0, keep_idx), len(self.todos) - 1)

    @on(Input.Submitted, "#todo-new-input")
    def _on_add_enter(self, event: Input.Submitted) -> None:
        val = event.value.strip()
        if val:
            self.todos.append(TodoItem(id=short_id(), content=val, status="pending", priority="medium"))
            event.input.value = ""
            self._refresh_list(len(self.todos) - 1)
        else:
            self._toggle_highlighted()

    def _toggle_highlighted(self) -> None:
        olist = self.query_one("#todo-modal-list", OptionList)
        if olist.highlighted is None or not (0 <= olist.highlighted < len(self.todos)):
            return
        idx = olist.highlighted
        cur = self.todos[idx].status
        nxt = self.STATUS_CYCLE[(self.STATUS_CYCLE.index(cur) + 1) % len(self.STATUS_CYCLE)] if cur in self.STATUS_CYCLE else "pending"
        self.todos[idx].status = nxt
        self._refresh_list(idx)

    @on(OptionList.OptionSelected, "#todo-modal-list")
    def _on_list_sel(self) -> None:
        self._toggle_highlighted()

    def key_down(self) -> None:
        self.query_one("#todo-modal-list", OptionList).action_cursor_down()

    def key_up(self) -> None:
        self.query_one("#todo-modal-list", OptionList).action_cursor_up()

    def action_cycle_prio(self) -> None:
        olist = self.query_one("#todo-modal-list", OptionList)
        if olist.highlighted is None or not (0 <= olist.highlighted < len(self.todos)):
            return
        idx = olist.highlighted
        order = ["low", "medium", "high"]
        cur = self.todos[idx].priority
        self.todos[idx].priority = order[(order.index(cur) + 1) % len(order)] if cur in order else "high"
        self._refresh_list(idx)

    def action_delete_task(self) -> None:
        olist = self.query_one("#todo-modal-list", OptionList)
        if olist.highlighted is None or not (0 <= olist.highlighted < len(self.todos)):
            return
        idx = olist.highlighted
        self.todos.pop(idx)
        self._refresh_list(max(0, idx - 1))

    def action_save_and_close(self) -> None:
        self.dismiss(self.todos)


class ConnectApiModal(ModalScreen[dict[str, str] | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, api_base: str, api_key: str) -> None:
        super().__init__()
        self.api_base = api_base
        self.api_key = api_key

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal"):
            yield Static(_modal_header("Connect provider"), classes="oc-modal-header")
            yield Label("Base URL (OpenRouter, OpenAI, Ollama…):", classes="oc-field-label")
            yield Input(value=self.api_base, placeholder="https://openrouter.ai/api/v1", id="inp-api-base", classes="oc-modal-field", select_on_focus=False)
            yield Label("API key (empty = built-in agent):", classes="oc-field-label")
            yield Input(value=self.api_key, password=True, placeholder="sk-...", id="inp-api-key", classes="oc-modal-field")
            with Horizontal(classes="oc-btn-row"):
                yield Button("Connect", id="btn-save-api", variant="primary")
                yield Button("Reset to Local", id="btn-clear-api")
                yield Button("Cancel", id="btn-cancel-api")

    @on(Button.Pressed, "#btn-save-api")
    def _save(self) -> None:
        base = self.query_one("#inp-api-base", Input).value.strip() or "https://openrouter.ai/api/v1"
        key = self.query_one("#inp-api-key", Input).value.strip()
        self.dismiss({"api_base": base, "api_key": key})

    @on(Button.Pressed, "#btn-clear-api")
    def _clear(self) -> None:
        self.dismiss({"api_base": "https://openrouter.ai/api/v1", "api_key": ""})

    @on(Button.Pressed, "#btn-cancel-api")
    def action_cancel(self) -> None:
        self.dismiss(None)


class SearchResultsModal(ModalScreen[str | None]):
    """Ctrl+F session search: queries messages and tool output, jumps to a hit."""

    BINDINGS = [Binding("escape", "cancel", "Close")]

    def __init__(self, session: Session, query: str = "", all_sessions: list[Session] | None = None) -> None:
        super().__init__()
        self.session = session
        # Current session first, then every other stored session (cross-session search).
        self._sessions = [session] + [s for s in (all_sessions or []) if s.id != session.id]
        self._query = query
        self._hits: list[tuple[str, str, str]] = []
        self._hit_targets: dict[str, str] = {}

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal"):
            yield Static(_modal_header("Search session"), classes="oc-modal-header")
            yield Input(
                value=self._query,
                placeholder="Search messages and tool output...",
                id="search-session-input",
                classes="oc-modal-search",
            )
            yield OptionList(id="search-session-list", classes="oc-modal-list")
            yield Label("enter jump · esc close", id="search-session-foot", classes="oc-modal-foot")

    def on_mount(self) -> None:
        self._run_search(self._query)
        self.query_one("#search-session-input", Input).focus()

    def _run_search(self, query: str) -> None:
        self._query = query
        hits: list[tuple[str, str, str]] = []
        for s in self._sessions if query.strip() else ():  # an empty query scans nothing
            for mid, label, snippet in search_session(s, query):
                if s.id != self.session.id:
                    label = f"⟨{s.title[:24]}⟩ {label}"
                    mid = f"{s.id}:{mid}"
                hits.append((mid, label, snippet))
        self._hits = hits
        olist = self.query_one("#search-session-list", OptionList)
        olist.clear_options()
        if not query.strip():
            self.query_one("#search-session-foot", Label).update("type to search messages and tool output")
            return
        self._hit_targets = {}
        for i, (mid, label, snippet) in enumerate(self._hits):
            # Several hits can fall into one message: option ids must stay unique.
            option_id = f"{mid}#{i}"
            self._hit_targets[option_id] = mid
            olist.add_option(Option(_two_col_option(f"{label} · {snippet}", ""), id=option_id))
        foot = self.query_one("#search-session-foot", Label)
        count = len(self._hits)
        foot.update(f"{count} match{'es' if count != 1 else ''} · enter jump · esc close")
        if self._hits:
            olist.highlighted = 0

    @on(Input.Changed, "#search-session-input")
    def _on_query(self, event: Input.Changed) -> None:
        self._run_search(event.value)

    def key_down(self) -> None:
        self.query_one("#search-session-list", OptionList).action_cursor_down()

    def key_up(self) -> None:
        self.query_one("#search-session-list", OptionList).action_cursor_up()

    @on(Input.Submitted, "#search-session-input")
    def _on_submit(self) -> None:
        olist = self.query_one("#search-session-list", OptionList)
        if self._hits and olist.highlighted is not None:
            idx = min(olist.highlighted, len(self._hits) - 1)
            self.dismiss(self._hits[idx][0])

    @on(OptionList.OptionSelected, "#search-session-list")
    def _on_selected(self, event: OptionList.OptionSelected) -> None:
        target = self._hit_targets.get(event.option_id or "")
        if target:
            self.dismiss(target)

    def action_cancel(self) -> None:
        self.dismiss(None)


class PermissionModal(ModalScreen[str]):
    """Permission prompt, docked above the prompt box so the chat stays visible:
    Allow once / Allow always / Reject (←/→ + enter, or y / p / a / esc)."""

    BINDINGS = [
        Binding("y", "allow_once", "Allow once"),
        Binding("a", "allow_always", "Always allow"),
        Binding("p", "allow_prefix", "Allow prefix"),
        Binding("n", "deny", "Reject"),
        Binding("escape", "deny", "Reject"),
        Binding("left,shift+tab", "move(-1)", "Previous", show=False),
        Binding("right,tab", "move(1)", "Next", show=False),
        Binding("enter", "confirm", "Confirm", show=False),
    ]

    #: Seconds after the dialog appears during which allow keys are ignored. The user
    #: is often typing the next prompt while a tool asks for permission; a stray
    #: "y" or "a" from that text must not approve a command (or switch on "always").
    ARM_DELAY = 0.6

    def __init__(self, tool_name: str, detail: str, command: str = "") -> None:
        super().__init__()
        self.tool_name = clean(tool_name)
        # shown to a person deciding whether to allow it: a control character must not hide or rewrite part of it
        self.detail = clean(detail)
        self.command = clean(command)
        self._armed = False
        self._index = 0
        self._choices = self._build_choices()

    def _build_choices(self) -> list[tuple[str, str]]:
        """(result, label) for the button row, left to right."""
        from .tools import ToolExecutor

        tool = self.tool_name.lower()
        choices = [("once", "Allow once")]
        if tool != "untrusted":  # a standing yes makes no sense for this check
            prefix = ToolExecutor._bash_prefix(self.command) if self.command else ""
            if prefix and tool in ("bash", "terminal", "shell"):
                exact = prefix == " ".join(self.command.split())
                shown = prefix if exact else f"{prefix}…"
                choices.append(("prefix", f"Always allow '{shown[:28]}'"))
            else:
                choices.append(("always", "Always allow"))
        choices.append(("deny", "Reject"))
        return choices

    def on_mount(self) -> None:
        self.set_timer(self.ARM_DELAY, self._arm)

    def _arm(self) -> None:
        self._armed = True

    def _buttons(self) -> Text:
        row = Text(no_wrap=True, overflow="ellipsis")
        for i, (_result, label) in enumerate(self._choices):
            if i == self._index:
                row.append(f" {label} ", style=pal("bold #141414 on #fab283"))
            else:
                row.append(f" {label} ", style=pal("#a8a8a8"))
            row.append("  ")
        return row

    def compose(self) -> ComposeResult:
        tool = self.tool_name.lower()
        is_shell = tool in ("bash", "terminal", "shell")
        detail = self.detail
        note = ""
        if tool == "untrusted":
            found = re.match(r"^(?P<what>.*) - after content from (?P<src>\S+) \(", detail, re.S)
            if found:
                detail = found.group("what")
                note = f"This turn read content from {found.group('src')}, which can carry instructions aimed at the model."
        with Vertical(classes="oc-perm-dock"):
            yield Label(Text.assemble(("△ ", pal("bold #fab283")), ("Permission required", pal("bold #eeeeee"))), classes="oc-perm-head")
            yield Label(_PERMISSION_TITLES.get(tool, f"Allow {self.tool_name}?"), classes="oc-perm-title")
            # The text comes from the model: show it verbatim. In markup mode a `[...]` would be
            # swallowed (hiding part of the command) or crash the UI.
            yield Static(Text(("$ " if is_shell else "") + _fold_text(detail), style=pal("bold #eeeeee")), classes="oc-perm-detail")
            if note:
                yield Static(Text(note, style=pal("#808080")), classes="oc-perm-note")
            yield Static(self._buttons(), id="perm-buttons", classes="oc-perm-buttons")
            hint = [("y", "allow once")]
            if any(result in ("prefix", "always") for result, _ in self._choices):
                hint.append(("p" if any(r == "prefix" for r, _ in self._choices) else "a", "always allow"))
            if is_shell and tool != "untrusted":
                hint.append(("a", "allow ALL commands this session"))
            hint.append(("esc", "reject"))
            line = Text(no_wrap=False)
            for key, what in hint:
                line.append(f"{key} ", style=pal("bold #fab283"))
                line.append(f"{what}   ", style=pal("#808080"))
            line.append("←→ select  ", style=pal("#808080"))
            line.append("enter ", style=pal("bold #fab283"))
            line.append("confirm", style=pal("#808080"))
            yield Label(line, classes="oc-key-line")

    def action_move(self, step: int) -> None:
        self._index = (self._index + step) % len(self._choices)
        self.query_one("#perm-buttons", Static).update(self._buttons())

    def action_confirm(self) -> None:
        result = self._choices[self._index][0]
        if result == "deny":
            self.dismiss("deny")
        elif self._armed:
            self.dismiss(result)

    def action_allow_once(self) -> None:
        if self._armed:
            self.dismiss("once")

    def action_allow_always(self) -> None:
        if self._armed and self.tool_name.lower() != "untrusted":  # a standing yes makes no sense for this check
            self.dismiss("always")

    def action_allow_prefix(self) -> None:
        # "always allow this command's prefix" only makes sense for a shell command: on an edit/write
        # prompt `p` used to grant the action AND store a junk bash prefix such as "src/a.py (+3"
        if self._armed and self.command.strip():
            self.dismiss("prefix")

    def action_deny(self) -> None:
        self.dismiss("deny")


class PermissionModeModal(ModalScreen[str | None]):
    """Picks how much rbit may do without asking (permission mode preset)."""

    BINDINGS = [Binding("escape", "cancel", "Close")]

    def __init__(self, current_mode: str) -> None:
        super().__init__()
        self.current_mode = normalize_permission_mode(current_mode)

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal"):
            yield Static(_modal_header("Permissions"), classes="oc-modal-header")
            yield OptionList(id="permission-mode-list", classes="oc-modal-list")
            yield Label(
                "Explicit `deny` rules in .rbit/config.json always win over the mode.",
                classes="oc-modal-foot",
            )

    def on_mount(self) -> None:
        olist = self.query_one("#permission-mode-list", OptionList)
        selected = 0
        for idx, (mode_id, label, _description, cmd_auto, edit_auto) in enumerate(mode_table()):
            marks = f"cmds {'auto' if cmd_auto else 'ask'}  edits {'auto' if edit_auto else 'ask'}"
            olist.add_option(
                Option(
                    _two_col_option(label, marks, active_dot=mode_id == self.current_mode),
                    id=mode_id,
                )
            )
            if mode_id == self.current_mode:
                selected = idx
        olist.highlighted = selected
        olist.focus()

    @on(OptionList.OptionSelected, "#permission-mode-list")
    def _on_select(self, event: OptionList.OptionSelected) -> None:
        if event.option_id:
            self.dismiss(event.option_id)

    def action_cancel(self) -> None:
        self.dismiss(None)


class QuestionModal(ModalScreen[str | None]):
    """A question from the agent: the text, numbered choices and, when wanted, a free-text answer.

    With choices the free-text field stays hidden until "Type your own answer" is picked (or any
    printable key is pressed), so the dialog is just the question and a short list."""

    BINDINGS = [Binding("escape", "cancel", "Skip")]
    OTHER_ID = "__other__"

    def __init__(self, question: str, options: list[str]) -> None:
        super().__init__()
        self.question = clean(question)
        self.options = [clean(o) for o in options if clean(o).strip()][:9]

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal oc-question"):
            yield Static(_modal_header("Question"), classes="oc-modal-header")
            yield Static(Text(self.question.strip(), style="bold"), classes="oc-question-text")
            if self.options:
                rows = [Option(Text(f"{index + 1}  {option}"), id=str(index)) for index, option in enumerate(self.options)]
                rows.append(Option(Text("✎  Type your own answer", style="italic"), id=self.OTHER_ID))
                yield OptionList(*rows, id="question-options", classes="oc-modal-list")
            yield Input(placeholder="Your answer, then enter", id="question-input", classes="oc-modal-search", select_on_focus=False)
            yield Label(self._hint(), id="question-hint", classes="oc-modal-foot")

    def _hint(self, typing: bool = False) -> str:
        if not self.options or typing:
            return "enter send   esc " + ("back" if self.options else "skip")
        return "↑↓ choose   1-9 quick pick   enter confirm   esc skip"

    def on_mount(self) -> None:
        field = self.query_one("#question-input", Input)
        if self.options:
            field.display = False
            self.query_one("#question-options", OptionList).focus()
        else:
            field.focus()

    def _show_input(self) -> None:
        field = self.query_one("#question-input", Input)
        field.display = True
        field.focus()
        self.query_one("#question-hint", Label).update(self._hint(typing=True))

    @on(OptionList.OptionSelected, "#question-options")
    def _option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id == self.OTHER_ID:
            self._show_input()
            return
        index = int(event.option.id or 0)
        self.dismiss(self.options[index] if 0 <= index < len(self.options) else None)

    def on_key(self, event: events.Key) -> None:
        field = self.query_one("#question-input", Input)
        if not self.options or field.has_focus:
            return
        if event.character and event.character in "123456789" and int(event.character) <= len(self.options):
            event.stop()
            self.dismiss(self.options[int(event.character) - 1])
        elif event.is_printable and event.character and event.character.strip():
            # typing starts a custom answer without having to pick the last row first
            self._show_input()
            field.value = event.character
            field.cursor_position = len(field.value)
            event.stop()

    @on(Input.Submitted, "#question-input")
    def _submitted(self, event: Input.Submitted) -> None:
        answer = event.value.strip()
        if answer:
            self.dismiss(answer)

    def action_cancel(self) -> None:
        field = self.query_one("#question-input", Input)
        if self.options and field.display:  # back from the free-text field to the list
            field.display = False
            field.value = ""
            self.query_one("#question-options", OptionList).focus()
            self.query_one("#question-hint", Label).update(self._hint())
            return
        self.dismiss(None)


class SkillLibraryModal(ModalScreen[tuple[str, str] | None]):
    """Interactive Skill Library picker (/skill): run, create personal/project, or install external."""

    BINDINGS = [
        Binding("escape", "cancel", "Close"),
        Binding("ctrl+f", "fork_skill", "Fork to personal"),
        Binding("ctrl+o", "view_skill", "Preview"),
    ]

    def __init__(self, skills: dict[str, dict[str, str]]) -> None:
        super().__init__()
        self.skills = skills
        self._query = ""

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal"):
            yield Static(_modal_header("Skill Library"), classes="oc-modal-header")
            yield Input(
                placeholder="Search skills by name, tag, or category...",
                id="skill-search",
                classes="oc-modal-search",
            )
            yield OptionList(id="skill-list", classes="oc-modal-list")
            yield Static("", id="skill-desc", classes="oc-modal-sub")
            yield Label(
                "enter select · ↑↓ move · ctrl+f fork · ctrl+o preview · esc close",
                classes="oc-modal-foot",
            )

    def on_mount(self) -> None:
        self._populate("")
        self.query_one("#skill-search", Input).focus()

    def _update_desc(self, opt_id: str | None) -> None:
        desc_widget = self.query_one("#skill-desc", Static)
        if opt_id == "__create__":
            desc_widget.update(Text("Создать новый скилл в ~/.rbit/skills или .rbit/skills", style=pal("#989898")))
        elif opt_id == "__install__":
            desc_widget.update(Text("Установить внешний скилл из Git URL или локальной папки", style=pal("#989898")))
        elif opt_id and opt_id.startswith("skill:"):
            meta = self.skills.get(opt_id[6:], {})
            desc = (meta.get("description") or "(no description)").strip()
            if len(desc) > 120:
                desc = desc[:117] + "..."
            desc_widget.update(Text(desc, style=pal("#b4b4b4")))
        else:
            desc_widget.update("")

    def _populate(self, query: str) -> None:
        from .skills import search_skills, skills_by_category

        olist = self.query_one("#skill-list", OptionList)
        olist.clear_options()

        if not query.strip():
            olist.add_option(Option(_two_col_option("+ Создать свой скилл", "New"), id="__create__"))
            olist.add_option(Option(_two_col_option("↓ Установить другой скилл", "Install"), id="__install__"))

        filtered = search_skills(self.skills, query)
        if not filtered:
            olist.add_option(Option(Text("Ничего не найдено", style=pal("#808080")), disabled=True))
            self._update_desc(None)
            return

        first_cat = not bool(query.strip())
        for cat, items in skills_by_category(filtered).items():
            if first_cat:
                olist.add_option(None)
            first_cat = True
            olist.add_option(Option(Text(cat.title(), style=pal("bold #fab283")), disabled=True))
            for meta in items:
                src = meta.get("source") or "builtin"
                olist.add_option(
                    Option(_two_col_option(meta["name"], src), id=f"skill:{meta['name']}")
                )

        for idx in range(olist.option_count):
            opt = olist.get_option_at_index(idx)
            if not opt.disabled and opt.id:
                olist.highlighted = idx
                self._update_desc(opt.id)
                break

    def on_key(self, event: events.Key) -> None:
        search = self.query_one("#skill-search", Input)
        if not search.has_focus:
            return
        if event.key in ("down", "up"):
            olist = self.query_one("#skill-list", OptionList)
            if event.key == "down":
                olist.action_cursor_down()
            else:
                olist.action_cursor_up()
            event.stop()

    @on(OptionList.OptionHighlighted, "#skill-list")
    def _on_highlight(self, event: OptionList.OptionHighlighted) -> None:
        self._update_desc(event.option.id if event.option else None)

    @on(Input.Changed, "#skill-search")
    def _on_search_changed(self, event: Input.Changed) -> None:
        self._query = event.value
        self._populate(self._query)

    @on(Input.Submitted, "#skill-search")
    def _on_search_submit(self) -> None:
        olist = self.query_one("#skill-list", OptionList)
        if olist.highlighted is not None:
            opt = olist.get_option_at_index(olist.highlighted)
            if not opt.disabled and opt.id:
                self._handle_id(opt.id)
                return

    @on(OptionList.OptionSelected, "#skill-list")
    def _on_select(self, event: OptionList.OptionSelected) -> None:
        if event.option_id:
            self._handle_id(event.option_id)

    def _handle_id(self, opt_id: str) -> None:
        if opt_id == "__create__":
            self.dismiss(("create", ""))
        elif opt_id == "__install__":
            self.dismiss(("install", ""))
        elif opt_id.startswith("skill:"):
            self.dismiss(("detail", opt_id[6:]))

    def _current_skill_name(self) -> str | None:
        olist = self.query_one("#skill-list", OptionList)
        idx = olist.highlighted
        if idx is None or idx < 0 or idx >= olist.option_count:
            return None
        opt = olist.get_option_at_index(idx)
        if opt.id and opt.id.startswith("skill:"):
            return opt.id[6:]
        return None

    def action_fork_skill(self) -> None:
        name = self._current_skill_name()
        if name:
            self.dismiss(("fork", name))

    def action_view_skill(self) -> None:
        name = self._current_skill_name()
        if name:
            self.dismiss(("show", name))

    def action_cancel(self) -> None:
        self.dismiss(None)


class SkillCreateModal(ModalScreen[dict[str, str] | None]):
    """Create a new skill in the personal (~/.rbit/skills) or project (.rbit/skills) library."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal"):
            yield Static(_modal_header("Создать свой скилл"), classes="oc-modal-header")
            yield Label("Название (латиница, цифры, дефис):", classes="oc-field-label")
            yield Input(placeholder="my-skill", id="sk-name", classes="oc-modal-field")
            yield Label("Описание (когда и зачем использовать):", classes="oc-field-label")
            yield Input(placeholder="Краткое описание скилла...", id="sk-desc", classes="oc-modal-field")
            yield Label("Категория (engineering, design, testing, workflow...):", classes="oc-field-label")
            yield Input(value="general", placeholder="general", id="sk-cat", classes="oc-modal-field")
            with Horizontal(classes="oc-btn-row"):
                yield Button("В личную (~/.rbit/skills)", id="btn-sk-personal", variant="primary")
                yield Button("В проект (.rbit/skills)", id="btn-sk-project")
                yield Button("Отмена", id="btn-sk-cancel")

    def on_mount(self) -> None:
        self.query_one("#sk-name", Input).focus()

    def _submit(self, scope: str) -> None:
        name = self.query_one("#sk-name", Input).value.strip()
        if not name:
            self.query_one("#sk-name", Input).focus()
            return
        desc = self.query_one("#sk-desc", Input).value.strip()
        cat = self.query_one("#sk-cat", Input).value.strip() or "general"
        self.dismiss({"name": name, "description": desc, "category": cat, "scope": scope})

    @on(Button.Pressed, "#btn-sk-personal")
    def _on_personal(self) -> None:
        self._submit("personal")

    @on(Button.Pressed, "#btn-sk-project")
    def _on_project(self) -> None:
        self._submit("project")

    @on(Button.Pressed, "#btn-sk-cancel")
    def action_cancel(self) -> None:
        self.dismiss(None)


class SkillInstallModal(ModalScreen[dict[str, str] | None]):
    """Install an external skill from a Git URL or local path."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="oc-modal"):
            yield Static(_modal_header("Установить скилл"), classes="oc-modal-header")
            yield Label("Git URL или локальный путь к скиллу:", classes="oc-field-label")
            yield Input(placeholder="https://github.com/user/skill-repo", id="sk-source", classes="oc-modal-field")
            yield Label("Имя (необязательно):", classes="oc-field-label")
            yield Input(placeholder="оставьте пустым для авто-имени", id="sk-inst-name", classes="oc-modal-field")
            with Horizontal(classes="oc-btn-row"):
                yield Button("Установить", id="btn-sk-install", variant="primary")
                yield Button("Отмена", id="btn-sk-inst-cancel")

    def on_mount(self) -> None:
        self.query_one("#sk-source", Input).focus()

    @on(Button.Pressed, "#btn-sk-install")
    def _on_install(self) -> None:
        src = self.query_one("#sk-source", Input).value.strip()
        if not src:
            self.query_one("#sk-source", Input).focus()
            return
        name = self.query_one("#sk-inst-name", Input).value.strip()
        self.dismiss({"source": src, "name": name})

    @on(Button.Pressed, "#btn-sk-inst-cancel")
    def action_cancel(self) -> None:
        self.dismiss(None)


class SkillDetailModal(ModalScreen[str | None]):
    """Detail view for a selected skill: what it does, how to install/use it, and a Back button."""

    BINDINGS = [Binding("escape", "go_back", "Back")]

    def __init__(self, meta: dict[str, str]) -> None:
        super().__init__()
        self.meta = meta

    def compose(self) -> ComposeResult:
        name = self.meta.get("name", "")
        src = self.meta.get("source") or "builtin"
        cat = self.meta.get("category") or "general"
        desc = (self.meta.get("description") or "(нет описания)").strip()
        path = self.meta.get("path", "")
        body = (self.meta.get("body") or "").strip()
        if len(body) > 2000:
            body = body[:2000] + "\n..."

        how_to = (
            f"Запуск: /skill {name}  ·  Копия себе: rbit skill fork {name}\n"
            f"Путь: {path}"
        )

        with Vertical(classes="oc-modal"):
            yield Static(_modal_header(f"{name}  [{src}]"), classes="oc-modal-header")
            yield Static(Text(f"[{cat}] {desc}", style=pal("#ececec")), classes="oc-modal-sub")
            yield Static(Text(how_to, style=pal("#989898")), classes="oc-modal-sub")
            with VerticalScroll(id="skill-detail-scroll", classes="oc-modal-list"):
                yield Static(Text(body, style=pal("#b4b4b4")))
            with Horizontal(classes="oc-btn-row"):
                yield Button("Запустить", id="btn-skd-run", variant="primary")
                if src != "personal":
                    yield Button("В личную", id="btn-skd-fork")
                yield Button("Назад", id="btn-skd-back")

    @on(Button.Pressed, "#btn-skd-run")
    def _on_run(self) -> None:
        self.dismiss("run")

    @on(Button.Pressed, "#btn-skd-fork")
    def _on_fork(self) -> None:
        self.dismiss("fork")

    @on(Button.Pressed, "#btn-skd-back")
    def action_go_back(self) -> None:
        self.dismiss("back")

"""Main rbit Textual Application — Full-screen TUI (Home View + Session View + Modals + Bang Shell + Checkpoints)."""

from __future__ import annotations

import asyncio
import copy
import difflib
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, cast

from textual import events, on, work
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.css.query import NoMatches
from textual.markup import escape as markup_escape
from textual.timer import Timer
from textual.widgets import Input, Markdown, OptionList, Static
from textual.worker import get_current_worker

from . import __version__
from .palette import pal
from .textsafe import clean
from .agent import AgentEngine
from .lsp import LSPManager
from .mcp import MCPManager
from .plugins import PluginRegistry
from .skills import load_skills
from .modals import (
    CheckpointModal,
    CommandPaletteModal,
    ConnectApiModal,
    DiffViewerModal,
    PlanViewerModal,
    PromptHistoryModal,
    EffortSelectorModal,
    HelpModal,
    ModelSelectorModal,
    PermissionModal,
    PermissionModeModal,
    QuestionModal,
    SearchResultsModal,
    SessionPickerModal,
    SkillCreateModal,
    SkillDetailModal,
    SkillInstallModal,
    SkillLibraryModal,
    ThemeSelectorModal,
    TodoManagerModal,
)
from .i18n import set_locale, tr
from .models import (
    ChatMessage,
    FileChangeStat,
    Session,
    TodoItem,
    ToolCallRecord,
    count_tokens,
    short_id,
)
from .audit import default_audit_log
from .usage import BudgetGuard, UsageLedger
from .permissions import (
    mode_label,
    normalize_permission_mode,
)
from .storage import StorageManager
from .themes import RBIT_DARK, RBIT_HIGH_CONTRAST, RBIT_LIGHT
from .tools import MUTATING_TOOLS, VIRTUAL_ATTACHMENTS, ToolExecutor, detect_test_command
from .widgets import (
    AgentModeBadge,
    AssistantMessageCard,
    AutocompletePopup,
    BottomStatusBar,
    ChatScroll,
    HomeLogo,
    MascotView,
    HomeTipBanner,
    PromptInput,
    PromptModelLabel,
    PromptSubHints,
    SessionHeaderBar,
    SidebarPanel,
    ThinkingIndicator,
    ToolCallCard,
    UserMessageCard,
    detect_git_branch,
)

LAG_WARN_MS: float = 250.0

CLIPBOARD_COMMANDS: tuple[tuple[str, ...], ...] = tuple(
    cmd
    for cmd in (
        ("pbcopy",) if sys.platform == "darwin" else (),
        ("wl-copy",) if not sys.platform.startswith("win") else (),
        ("xclip", "-selection", "clipboard") if not sys.platform.startswith("win") else (),
        ("xsel", "--clipboard", "--input") if not sys.platform.startswith("win") else (),
        ("clip",) if sys.platform.startswith("win") else (),
    )
    if cmd
)


def _write_clipboard(text: str) -> bool:
    """Copies text using pyperclip when available, else native clipboard utilities."""
    if not text:
        return False
    try:
        import pyperclip

        pyperclip.copy(text)
        return True
    except Exception:
        pass
    for cmd in CLIPBOARD_COMMANDS:
        if not shutil.which(cmd[0]):
            continue
        try:
            subprocess.run(cmd, input=text, text=True, timeout=5, check=True)
            return True
        except Exception:
            continue
    return False


# `@path` / `@"path with spaces"` attachment references (shared by the
# autocomplete popup and prompt submission).
_AT_TRAILING_RE = re.compile(r'(?<![\w.+-])@(?:"([^"]*)|([^\s"]*))$')  # `user@example.com` is not a reference
_AT_REF_RE = re.compile(r'(?<![\w.+-])@(?:"([^"]+)"|([^\s"]+))')


def trailing_at_query(text: str) -> str | None:
    """Returns the partial `@` token at the end of `text` (None when absent)."""
    m = _AT_TRAILING_RE.search(text)
    if not m:
        return None
    return m.group(1) if m.group(1) is not None else m.group(2)


def format_at_ref(path: str) -> str:
    """Formats a path as an attachment reference, quoting names with spaces."""
    path = path.replace("\\", "/")
    return f'@"{path}"' if any(ch.isspace() for ch in path) else f"@{path}"


def parse_at_refs(text: str) -> list[str]:
    """Extracts attachment references (without the leading `@` and quotes)."""
    refs: list[str] = []
    for m in _AT_REF_RE.finditer(text):
        ref = m.group(1)
        if not ref:
            ref = m.group(2).rstrip(".,;:!?'")  # "@src/app.py, then ..." names src/app.py
            for closer, opener in ((")", "("), ("]", "["), ("}", "{")):
                while ref.endswith(closer) and ref.count(closer) > ref.count(opener):
                    ref = ref[:-1]  # an unbalanced closer is prose; `app/posts/[id]` keeps its own
        if ref:
            refs.append(ref)
    return refs


RBIT_TUI_CSS = """
Screen {
    background: $background;
    color: $foreground;
    scrollbar-background: transparent;
    scrollbar-background-hover: transparent;
    scrollbar-background-active: transparent;
    scrollbar-color: #2e2e2e;
    scrollbar-color-hover: #4a4a4a;
    scrollbar-color-active: #fab283;
    scrollbar-corner-color: transparent;
}

#workspace-row {
    width: 1fr;
    height: 1fr;
}

/* --- Center Stage: switches seamlessly between centered Home View and full Session View --- */
#center-stage {
    width: 1fr;
    height: 1fr;
}

#center-stage.is-home {
    align: center middle;
    padding: 0 3;
}

#center-stage.is-session {
    align: left top;
    padding: 0;
}

/* --- Home Logo & Tip --- */
#update-banner {
    display: none;
    width: 100%;
    height: auto;
    padding: 0 2;
    background: #2b221a;
    color: #fab283;
    border-bottom: solid #4a3525;
}

#update-banner.visible {
    display: block;
}

#home-logo {
    width: 100%;
    max-width: 78;
    content-align: center middle;
    margin-bottom: 2;
}

#home-tip {
    width: 100%;
    max-width: 78;
    content-align: center middle;
    margin-top: 2;
}

/* --- Session Top Header Bar --- */
#session-header {
    width: 100%;
    height: auto;
    background: transparent;
    border-bottom: solid #1c1c1c;
    padding: 0 3;
    margin: 1 0 0 0;
}

/* --- Scrollable Session Feed --- */
#chat-scroll {
    width: 1fr;
    height: 1fr;
    padding: 1 3 1 3;
    scrollbar-size-vertical: 1;
    scrollbar-background: transparent;
    scrollbar-background-hover: transparent;
    scrollbar-background-active: transparent;
    scrollbar-color: #2e2e2e;
    scrollbar-color-hover: #4a4a4a;
    scrollbar-color-active: #fab283;
    scrollbar-corner-color: transparent;
}

.user-card {
    background: #141414;
    border-left: thick #3a3a3a;
    padding: 1 2;
    margin: 1 0;
    height: auto;
}

.user-card.mode-build {
    border-left: thick #fab283;
}

.user-card.mode-plan {
    border-left: thick #5c9cf5;
}

.tool-card {
    background: transparent;
    padding: 0 0 0 2;
    margin: 0 0 1 0;
    height: auto;
}

.tool-card:hover {
    background: #101010;
}

.tool-card.block {
    background: #141414;
    padding: 1 2;
    margin: 1 0;
}

.tool-card.block:hover {
    background: #181818;
}

.thinking-line {
    height: auto;
    padding: 0 0 0 2;
    margin: 0 0 1 0;
}

.assistant-card {
    padding: 0 1 0 2;
    margin: 0;
    height: auto;
}

.assistant-md {
    margin: 0;
    padding: 0;
    background: transparent;
}

.assistant-meta {
    margin-top: 1;
}

.assistant-md MarkdownFence {
    background: #101216;
    color: #d6d6d6;
    margin: 0 0 1 0;
    padding: 0;
}

.assistant-md MarkdownFence > Label {
    padding: 0 1;
}

.assistant-md MarkdownH1,
.assistant-md MarkdownH2,
.assistant-md MarkdownH3 {
    margin: 1 0 1 0;
    text-style: bold;
}

.system-notice {
    background: transparent;
    color: #a8a8a8;
    padding: 0 2;
    margin: 1 0;
    height: auto;
}

.oc-modal-list, #palette-list, #autocomplete-popup, #help-scroll, #diff-scroll, #plan-scroll, .oc-modal OptionList, .oc-modal VerticalScroll {
    scrollbar-size-vertical: 1;
    scrollbar-background: transparent;
    scrollbar-background-hover: transparent;
    scrollbar-background-active: transparent;
    scrollbar-color: #3a3a3a;
    scrollbar-color-hover: #5a5a5a;
    scrollbar-color-active: #fab283;
}

/* --- Prompt Component --- */
#prompt-outer {
    height: auto;
}

#center-stage.is-home #prompt-outer {
    width: 100%;
    max-width: 78;
}

#center-stage.is-session #prompt-outer {
    width: 100%;
    padding: 0 3 1 3;
}

#autocomplete-popup {
    display: none;
    max-height: 10;
    background: $surface;
    border: round #2a2a2a;
    margin-bottom: 1;
}

#prompt-box {
    width: 100%;
    height: auto;
    background: $surface;
    padding: 0 2;
    border: round #2a2a2a;
}

#prompt-box.mode-build {
    border: round #fab283;
}

#prompt-box.mode-plan {
    border: round #5c9cf5;
}

#prompt-input {
    width: 1fr;
    border: none;
    background: transparent;
    padding: 0;
    height: 1;
    color: $foreground;
}

#prompt-input:focus {
    border: none;
    background: transparent;
}

#prompt-meta-row {
    width: 100%;
    height: 1;
    margin-top: 1;
    margin-bottom: 0;
}

#agent-badge {
    width: auto;
}

#prompt-model-label {
    width: auto;
}

#prompt-sub-hints {
    width: 100%;
    height: 1;
    margin-top: 0;
    padding: 0 1;
}

/* --- Flat Right Sidebar --- */
#sidebar {
    width: 36;
    height: 1fr;
    background: $surface;
    border-left: solid #1c1c1c;
    padding: 1 1;
    overflow-y: auto;
    scrollbar-size: 0 0;
}

#home-mascot {
    width: 100%;
    max-width: 78;
    height: 11;
    content-align: center top;
    margin-bottom: 1;
    display: none;
}

#sb-mascot {
    dock: bottom;
    width: 100%;
    height: 11;
    content-align: center top;
    display: none;
}

.sb-block {
    height: auto;
    margin-bottom: 1;
    padding-bottom: 1;
    border-bottom: solid #1f1f1f;
}

/* --- 1-Line Bottom Footer --- */
#status-bar {
    dock: bottom;
    height: 1;
    background: $background;
    padding: 0 2;
}

/* --- Modals (Signature #fab283 highlight bar with dark text) --- */
ModalScreen {
    align: center middle;
    background: rgba(0, 0, 0, 0.76);
}

.oc-modal {
    width: 68;
    max-width: 92%;
    height: auto;
    max-height: 82%;
    background: $surface;
    border: round #2a2a2a;
    padding: 1 2;
}

.oc-modal-header {
    width: 100%;
    height: 1;
    margin-bottom: 1;
}

.oc-modal-search {
    border: none;
    background: $panel;
    padding: 0 1;
    height: 1;
    margin-bottom: 1;
}

.oc-modal-search:focus {
    border: none;
    background: $panel;
}

.oc-modal-list {
    height: auto;
    max-height: 18;
    background: transparent;
    border: none;
    padding: 0;
}

#skill-list {
    max-height: 14;
}

#skill-desc {
    margin: 1 0 0 0;
    height: auto;
    max-height: 2;
}

#skill-detail-scroll {
    max-height: 6;
    margin-bottom: 1;
}

.oc-modal-list:focus {
    border: none;
}

/* reserve the scrollbar column so right-aligned hints never run under it */
.oc-modal-list, #palette-list {
    scrollbar-gutter: stable;
}

OptionList > .option-list--option-highlighted {
    background: #fab283;
    color: #0a0a0a;
    text-style: bold;
}

#autocomplete-popup > .option-list--option-highlighted {
    background: #fab283;
    color: #0a0a0a;
    text-style: bold;
}

.oc-modal-foot {
    color: #808080;
    margin-top: 1;
    width: 100%;
    height: auto;
}

.help-modal {
    height: 82%;
}

#help-scroll {
    height: 1fr;
}

.oc-field-label {
    color: #808080;
    margin-top: 1;
}

.oc-question {
    width: 72;
}

.oc-question-text {
    width: 100%;
    height: auto;
    margin: 0 0 1 0;
}

PermissionModal {
    align: center bottom;
    background: transparent;
}

.oc-perm-dock {
    width: 100%;
    height: auto;
    max-height: 100%;
    background: #141414;
    border-left: thick #fab283;
    padding: 1 2;
    margin: 0 3 1 3;
}

.oc-perm-head, .oc-perm-title { width: 100%; height: 1; }
.oc-perm-title { color: #808080; padding-left: 2; margin-bottom: 1; }
.oc-perm-buttons { width: 100%; height: 1; margin: 1 0; }
.-theme-rbit-light .oc-perm-dock { background: #efefef; border-left: thick #b9570a; }
.-theme-rbit-contrast .oc-perm-dock { background: #101010; border-left: thick #ffd166; }
.tight-height .oc-perm-dock { padding: 0 2; margin: 0 1; }
.tight-height .oc-perm-title { display: none; }
.tight-height .oc-perm-buttons { margin: 0; }
.tight-height .oc-perm-note { display: none; }

.oc-perm-body {
    width: 100%;
    height: auto;
    padding: 0;
    margin: 0 0 1 0;
}

.oc-perm-title {
    width: 100%;
    margin: 0 0 1 0;
}

.oc-perm-detail {
    width: 100%;
    height: auto;
    padding: 0 0 0 2;
    margin: 0 0 1 0;
}

.oc-perm-note {
    width: 100%;
    height: auto;
    padding: 0 0 0 2;
    margin: 0 0 1 0;
}

.oc-key-line {
    height: 1;
    width: 100%;
}

.oc-modal-sub {
    margin: 0 0 1 0;
    width: 100%;
}

.oc-modal-field {
    border: round #3a3a3a;
    background: $surface;
    padding: 0 1;
    height: 3;
    margin-bottom: 1;
}

.oc-modal-field:focus {
    border: round #fab283;
}

.oc-btn-row {
    height: auto;
    margin-top: 1;
}

.oc-btn-row Button {
    margin-right: 1;
}


/* --- Light theme: the dark theme's hard-coded greys and accents would vanish on a white page --- */
.-theme-rbit-light #session-header { border-bottom: solid #dcdcdc; }
.-theme-rbit-light #sidebar { border-left: solid #dcdcdc; }
.-theme-rbit-light .sb-block { border-bottom: solid #e2e2e2; }
.-theme-rbit-light .user-card { border-left: thick #c0c0c0; background: #efefef; }
.-theme-rbit-light .user-card.mode-build { border-left: thick #b9570a; }
.-theme-rbit-light .user-card.mode-plan { border-left: thick #1f5fbf; }
.-theme-rbit-light .tool-card:hover { background: #f0f0f0; }
.-theme-rbit-light .tool-card.block { background: #efefef; }
.-theme-rbit-light .assistant-md MarkdownFence { background: #f3f3f6; color: #1a1a1a; }
.-theme-rbit-light .system-notice { color: #505050; }
.-theme-rbit-light #prompt-box, .-theme-rbit-light #autocomplete-popup, .-theme-rbit-light .oc-modal { border: round #cfcfcf; }
.-theme-rbit-light #prompt-box.mode-build { border: round #b9570a; }
.-theme-rbit-light #prompt-box.mode-plan { border: round #1f5fbf; }
.-theme-rbit-light OptionList > .option-list--option-highlighted,
.-theme-rbit-light #autocomplete-popup > .option-list--option-highlighted { background: #b9570a; color: #ffffff; }
.-theme-rbit-light .oc-modal-foot, .-theme-rbit-light .oc-field-label { color: #666666; }
.-theme-rbit-light .oc-modal-field { border: round #c9c9c9; }
.-theme-rbit-light .oc-modal-field:focus { border: round #b9570a; }
.-theme-rbit-light #chat-scroll, .-theme-rbit-light Screen,
.-theme-rbit-light .oc-modal-list, .-theme-rbit-light #palette-list, .-theme-rbit-light #autocomplete-popup,
.-theme-rbit-light #help-scroll, .-theme-rbit-light #diff-scroll, .-theme-rbit-light #plan-scroll {
    scrollbar-color: #c8c8c8; scrollbar-color-hover: #a0a0a0; scrollbar-color-active: #b9570a;
}

/* --- High contrast: borders and muted text a step brighter --- */
.-theme-rbit-contrast #session-header { border-bottom: solid #6b6b6b; }
.-theme-rbit-contrast #sidebar { border-left: solid #6b6b6b; }
.-theme-rbit-contrast .sb-block { border-bottom: solid #4a4a4a; }
.-theme-rbit-contrast .system-notice { color: #dcdcdc; }
.-theme-rbit-contrast #prompt-box, .-theme-rbit-contrast #autocomplete-popup, .-theme-rbit-contrast .oc-modal { border: round #6b6b6b; }
.-theme-rbit-contrast #prompt-box.mode-build { border: round #ffd166; }
.-theme-rbit-contrast #prompt-box.mode-plan { border: round #6ec1ff; }
.-theme-rbit-contrast .oc-modal-foot, .-theme-rbit-contrast .oc-field-label { color: #c4c4c4; }
.-theme-rbit-contrast .oc-modal-field { border: round #8a8a8a; }


/* --- Short terminals (under 24 lines): tighter dialogs, so every choice and key hint stays visible --- */
.short-height .oc-modal-list, .short-height #palette-list { max-height: 10; }
.compact-height .oc-modal { padding: 0 2; max-height: 100%; }
.compact-height .oc-modal-header { margin-bottom: 0; }
.compact-height .oc-modal-foot { margin-top: 0; }
.compact-height .oc-perm-title, .compact-height .oc-perm-detail { margin: 0; }
.compact-height .oc-perm-note { display: none; }
.compact-height .oc-question-text { margin: 0; }
.compact-height .oc-field-label { margin-top: 0; }
.compact-height .oc-modal-field { border: none; height: 1; margin-bottom: 0; }
.compact-height .oc-modal-search { margin-bottom: 0; }
.compact-height .oc-btn-row { margin-top: 0; height: 1; }
.compact-height .oc-btn-row Button { height: 1; min-width: 10; border: none; margin-right: 1; }
.compact-height .oc-modal-list, .compact-height #palette-list { max-height: 5; }
.tight-height #prompt-meta-row { margin-top: 0; }
.tight-height #prompt-sub-hints { display: none; }
.compact-height #prompt-meta-row { display: none; }
.compact-height #prompt-box { padding: 0 1; }
"""



logger = logging.getLogger("rbit.app")


def format_notice(text: str) -> Text:
    """Plain notice text -> tidy Rich text: a leading `# ` line becomes a bold title, `**bold**` and `` `code` ``
    are styled instead of shown with their markers, list bullets are kept as they are."""
    out = Text()
    for index, line in enumerate(text.split("\n")):
        if index:
            out.append("\n")
        if line.startswith("# "):
            out.append(line[2:], style=pal("bold #eeeeee"))
            continue
        position = 0
        for found in re.finditer(r"\*\*(.+?)\*\*|`([^`\n]+)`", line):
            out.append(line[position:found.start()])
            if found.group(1) is not None:
                out.append(found.group(1), style=pal("bold #eeeeee"))
            else:
                out.append(found.group(2), style=pal("#fab283"))
            position = found.end()
        out.append(line[position:])
    return out

class RbitApp(App[None]):
    """rbit — Next-Gen Full-Screen Terminal AI Coding Agent."""

    TITLE = "rbit"
    CSS = RBIT_TUI_CSS
    # Textual's built-in palette claims ctrl+p with a priority binding (even over
    # open modals) and shadows rbit's own palette; rbit binds ctrl+p itself.
    ENABLE_COMMAND_PALETTE = False

    BINDINGS = [
        Binding("ctrl+p", "open_palette", "Commands", show=False),
        Binding("ctrl+b", "toggle_sidebar", "Sidebar", show=False),
        Binding("f2,ctrl+m", "open_models", "Models", show=False),
        Binding("ctrl+t", "open_themes", "Themes", show=False),
        Binding("ctrl+o", "open_todos", "Todos", show=False),
        Binding("ctrl+n", "new_session", "New Session", show=False),
        Binding("ctrl+l", "clear_chat", "Clear", show=False),
        Binding("ctrl+y", "copy_last", "Copy", show=False),
        Binding("ctrl+f", "search_session", "Search", show=False),
        Binding("f6,ctrl+shift+x", "stop_background", "Stop background", show=False),
        Binding("f7,ctrl+shift+e", "collapse_all_cards", "Collapse cards", show=False),
        Binding("ctrl+r", "retry_last", "Retry", show=False),
        Binding("f3,ctrl+h", "history_search", "Prompt history", show=False),
        Binding("f9,ctrl+shift+right", "sidebar_wider", "Sidebar wider", show=False),
        Binding("f8,ctrl+shift+left", "sidebar_narrower", "Sidebar narrower", show=False),
        Binding("f1", "show_help", "Help", show=False),
        Binding("pageup", "chat_page_up", "Scroll up", show=False),
        Binding("pagedown", "chat_page_down", "Scroll down", show=False),
        Binding("escape", "interrupt_or_close", "Interrupt", show=False),
        Binding("ctrl+q", "quit", "Quit", show=False),
    ]

    def __init__(
        self,
        workspace: Path | None = None,
        initial_session: Session | None = None,
        initial_prompt: str | None = None,
        initial_agent: str = "build",
        initial_model: str | None = None,
        initial_effort: str | None = None,
        allow_outside_paths: bool = False,
    ) -> None:
        super().__init__()
        self.workspace = (workspace or Path.cwd()).resolve()
        self.storage = StorageManager(self.workspace)
        self.config_data = self.storage.load_config()
        # `--model` / `--effort` are for this run only: remember what the config had, so saving settings
        # (which happens all the time) does not make them the permanent default.
        self._cli_overrides: dict[str, tuple[Any, Any]] = {}
        if initial_model:
            self._cli_overrides["model"] = (initial_model, self.config_data.get("model"))
            self.config_data["model"] = initial_model
        if initial_effort:
            self._cli_overrides["effort"] = (initial_effort, self.config_data.get("effort"))
            self.config_data["effort"] = initial_effort

        self.session = initial_session or Session()
        self.agent_mode: str = initial_agent if initial_agent in ("build", "plan") else "build"
        self.initial_prompt = initial_prompt
        self.git_branch: str = ""
        self.prompt_history: list[str] = []
        self.history_cursor: int = -1
        self.is_busy: bool = False
        self.busy_status: str = ""
        self._busy_worker: Any = None
        self._queued_prompts: list[str] = []
        self._history_recalled: str | None = None
        self._provisional_titles: dict[str, str] = {}  # session id -> the stop-gap title from its first prompt
        self._load_older_seq: int = 0
        self._auto_fix_round: bool = False
        set_locale(str(self.config_data.get("locale") or "auto"))
        self._sidebar_width: int = max(24, min(60, int(self.config_data.get("sidebar_width", 34))))
        self._stream_chars: int = 0
        self._spin_frame: int = 0
        self._has_inline_notices: bool = False
        self._sidebar_override_on_home: bool = False
        self._tool_widgets: dict[str, ToolCallCard] = {}
        self._save_timer: Timer | None = None
        self._save_timer_session: Session | None = None  # the session whose debounced save is pending
        self._completion_timer: Timer | None = None
        self._completion_query: str | None = None
        self._last_tick: float | None = None
        self._lag_events: list[tuple[float, float]] = []
        self._live_card: AssistantMessageCard | None = None
        # Text written before each tool call is sealed into its own card, so the log reads in the order
        # things happened: text, tools, text, tools, final answer.
        # Bit, the mascot: his emotion follows what the agent is doing (see `_mascot_emotion`)
        self._mascot_frame = 0
        self._mascot_override: tuple[str, float] | None = None
        self._tools_running = 0
        self._last_activity = time.monotonic()
        self._mascot_started = time.monotonic()
        self._turn_parts: list[AssistantMessageCard] = []
        self._sealed_text = ""   # cumulative stream text already shown in sealed cards
        self._cum_text = ""      # cumulative stream text received so far
        self._thinking: ThinkingIndicator | None = None
        self._reasoning_acc: str = ""
        self._interrupted_turn: bool = False
        self._history_window: int = 30
        self._last_error: str = ""

        self.audit = default_audit_log(self.workspace, self.config_data)
        self.audit.bind_session(self.session.id)
        self.usage = UsageLedger(self.workspace)
        self.budget = BudgetGuard(self.usage, self.config_data)
        self.executor = ToolExecutor(
            workspace=self.workspace,
            session=self.session,
            storage=self.storage,
            permission_cb=self._ask_permission,
            question_cb=self._ask_question,
            get_config=lambda: self.config_data,
            on_todos_updated=self._on_todos_updated,
            on_files_updated=self._on_files_updated,
            audit=self.audit,
        )
        self.mcp = MCPManager.from_config(self.config_data, self.workspace)
        self.executor.mcp = self.mcp
        self.lsp = LSPManager.from_config(self.workspace, self.config_data)
        self.executor.lsp = self.lsp
        self.plugins = PluginRegistry()
        self.executor.plugins = self.plugins
        if allow_outside_paths:
            self.executor.allow_outside_paths = True
        if self.config_data.get("readonly"):
            self.executor.session_readonly = True
        self.executor.allowed_bash_prefixes = list(self.config_data.get("allowed_bash_prefixes") or [])
        self.engine = AgentEngine(
            workspace=self.workspace,
            executor=self.executor,
            get_config=lambda: self.config_data,
            storage=self.storage,
            usage=self.usage,
        )

        async def _on_background_done(msg: ChatMessage) -> None:
            self.session.messages.append(msg)
            self.storage.save_session(self.session)
            try:
                scroll = self.query_one("#chat-scroll", ChatScroll)
                scroll.mount(AssistantMessageCard(msg, self.engine.extra_models))
                self._smart_scroll_end()
            except NoMatches:
                pass

        self.engine.on_background_done = _on_background_done
        self._pending_commit: str = ""

    def compose(self) -> ComposeResult:
        with Horizontal(id="workspace-row"):
            with Vertical(id="center-stage", classes="is-home"):
                yield Static("", id="update-banner")
                yield MascotView("home-mascot")
                yield HomeLogo()
                yield SessionHeaderBar()
                yield ChatScroll(id="chat-scroll")
                with Vertical(id="prompt-outer"):
                    yield AutocompletePopup()
                    with Vertical(id="prompt-box", classes="mode-build"):
                        yield PromptInput(
                            placeholder="Ask anything...",
                            id="prompt-input",
                        )
                        with Horizontal(id="prompt-meta-row"):
                            yield AgentModeBadge(self.agent_mode)
                            yield PromptModelLabel(id="prompt-model-label")
                    yield PromptSubHints()
                yield HomeTipBanner()
            yield SidebarPanel(self.workspace)
        yield BottomStatusBar()

    def notify(
        self,
        message: str,
        *,
        title: str = "",
        severity: str = "information",
        timeout: float | None = None,
        markup: bool = False,
    ) -> None:
        """Toasts show text as written. Textual would read `[name]` or `[red]x` as markup and
        silently drop it ("Skill not found: " with no name); the messages carry user input, paths
        and error texts, never markup."""
        super().notify(message, title=title, severity=severity, timeout=timeout, markup=markup)  # type: ignore[arg-type]

    def on_mount(self) -> None:
        self.set_class(self.size.height < 24, "compact-height")
        self.set_class(self.size.height < 34, "short-height")
        self.set_class(self.size.height < 30, "tight-height")
        acquired, other_pid = self.storage.acquire_lock()
        if not acquired:
            self.notify(
                tr("lock_other", pid=other_pid),
                severity="warning",
                timeout=5.0,
            )
        self._plugins_loaded = False
        untrusted = self.storage.untrusted_notice()
        if untrusted:
            self.notify(untrusted, title="Project config", severity="warning", timeout=12.0)
        from .configcheck import validate_config

        bad = validate_config(self.config_data)
        if bad:  # wrong types/choices would otherwise be silently ignored
            self.notify(bad[0] + (f" (+{len(bad) - 1} more: `rbit doctor`)" if len(bad) > 1 else ""), title="Config", severity="warning", timeout=10.0)
        from .configcheck import project_secret_warnings

        exposed = project_secret_warnings(self.workspace)  # only shells out to git when a key was found
        if exposed:  # a key in a committable project file is one `git add .` away from being published
            self.notify(
                exposed[0] + " The file is not git-ignored. (`rbit doctor` lists all)",
                title="Secret in project config", severity="warning", timeout=15.0,
            )
        self._maybe_show_doctor_hint()
        # Config-driven keybindings: {"bindings": {"open_models": "ctrl+shift+m"}}. Textual has
        # already collected BINDINGS by now, so rebind in the live map: drop the action's default
        # keys and add the configured one.
        custom_bindings = self.config_data.get("bindings")
        if isinstance(custom_bindings, dict):
            for action, new_key in custom_bindings.items():
                if not isinstance(action, str) or not isinstance(new_key, str) or not new_key.strip():
                    continue
                known = [b for b in self.BINDINGS if isinstance(b, Binding) and b.action == action]
                if not known:
                    continue
                key_map = self._bindings.key_to_bindings
                for key in list(key_map):
                    key_map[key] = [b for b in key_map[key] if b.action != action]
                    if not key_map[key]:
                        del key_map[key]
                self.bind(new_key.strip(), action, description=known[0].description, show=False)
        from .plugins import load_plugins

        self._loaded_plugins = load_plugins(self, self.config_data, self.plugins)
        self.register_theme(RBIT_DARK)
        self.register_theme(RBIT_LIGHT)
        self.register_theme(RBIT_HIGH_CONTRAST)

        self.theme_changed_signal.subscribe(self, self._on_theme_changed)

        desired_theme = self.config_data.get("theme", "rbit-dark")
        if desired_theme in self.available_themes:
            self.theme = desired_theme
        else:
            self.theme = "rbit-dark"

        self.set_interval(0.09, self._tick_spinner)
        self.set_interval(0.4, self._tick_mascot)
        self._detect_git_branch_async()
        if not self.session.messages and self.initial_prompt is None:
            self._recover_unfinished_session()
        if self.session.messages:
            self._rebuild_chat_view()
        self._update_layout_mode()
        self._sync_ui()
        self.query_one("#prompt-input", Input).focus()
        self._discover_models()
        self._connect_mcp()
        self._check_for_updates_on_startup()

        if self.initial_prompt:
            self.set_timer(0.15, lambda: self._submit_prompt(self.initial_prompt or ""))

    @work(thread=True, exclusive=True, group="recover-session")
    def _recover_unfinished_session(self) -> None:
        """Finds an unfinished session without blocking the first frame.

        `list_sessions()` parses every session file; on a home-directory
        workspace that measured ~257 ms of frozen UI during `on_mount`.
        """
        try:
            restored = [(s.id, s) for s in self.storage.list_sessions() if s.messages]
        except Exception:
            return
        try:
            self.call_from_thread(self._apply_recovered_session, restored)
        except Exception:
            pass

    def _apply_recovered_session(self, restored: list[tuple[str, "Session"]]) -> None:
        # The worker may land after teardown (`run_test`/quick exit) — touching
        # widgets then raises NoMatches and killed the app in headless runs.
        if not self.is_running or self.session.messages or self.is_busy:
            return
        unfinished = next((s for _sid, s in restored if not s.finished), None)
        if unfinished is None:
            return
        try:
            self.session = unfinished
            self.executor.session = unfinished
            self.audit.bind_session(unfinished.id)
            self._rebuild_chat_view()
            self._sync_ui()
        except NoMatches:
            return
        self.notify(
            "Recovered an unfinished session — continue where you left off.",
            timeout=4.0,
        )

    @work(thread=True, exclusive=True, group="git-branch")
    def _detect_git_branch_async(self) -> None:
        """Resolves the git branch off the UI thread.

        `git rev-parse` can take over a second on large repos or cold caches;
        running it in the constructor froze the first frame of the TUI.
        """
        branch = detect_git_branch(self.workspace)
        try:
            self.call_from_thread(self._apply_git_branch, branch)
        except Exception:
            pass

    def _apply_git_branch(self, branch: str) -> None:
        self.git_branch = branch
        if not self.is_running:
            return
        try:
            self.query_one(BottomStatusBar).update_bar(self.workspace, self.git_branch)
        except NoMatches:
            pass

    def _maybe_show_doctor_hint(self) -> None:
        hint_file = self.workspace / ".rbit" / ".doctor_hint_shown"
        if hint_file.exists():
            return
        has_key = bool((self.config_data.get("api_key") or "").strip())
        if has_key:
            return
        try:
            hint_file.parent.mkdir(parents=True, exist_ok=True)
            hint_file.write_text("1", encoding="utf-8")
        except OSError:
            pass
        self.notify(
            tr("no_api_key"),
            timeout=6.0,
        )

    def on_unmount(self) -> None:
        try:
            self.executor.terminate_resources()  # the terminal shell and the browser must not outlive the app
        except Exception:
            pass
        try:
            self.mcp.terminate()
        except Exception:
            pass
        try:
            self.lsp.terminate()
        except Exception:
            pass
        # Flush the debounced save while we still hold the session lock; afterwards another
        # rbit may already own the directory and this write would race with it.
        if self._save_timer is not None:
            self._save_timer.stop()
            self._save_timer = None
            # Synchronously: a thread worker started from `on_unmount` is cancelled by Textual's
            # shutdown before its body runs, so the last ~1.2 s of edits were never written.
            for pending in {id(x): x for x in (self._save_timer_session, self.session) if x is not None}.values():
                try:  # the session whose save was pending may not be the current one (Esc, then /new)
                    self.storage.save_session(pending)
                except Exception:  # noqa: BLE001 - quitting: nothing left to tell the user
                    logger.warning("could not save the session on exit", exc_info=True)
        self.storage.release_lock()

    @work(exclusive=True, group="rbit-mcp-reload")
    async def _connect_mcp(self) -> None:  # same group as _reload_mcp: a reload replaces a connect still in flight
        await self.mcp.start()
        if self.mcp.tool_count:
            self.notify(
                f"MCP: {self.mcp.tool_count} tool(s) from {len(self.mcp.clients)} server(s).",
                timeout=2.5,
            )
        self._sync_ui()

    @work
    async def _discover_models(self, force: bool = False) -> None:
        await self.engine.auto_discover_models(self.config_data, force=force)
        self._persist_provider_models()
        try:
            screen = self.screen
        except Exception:
            return
        if isinstance(screen, ModelSelectorModal) and screen.accepts_model_refresh:
            screen.refresh_models(self.engine.extra_models)
        self._sync_ui()

    def _persist_provider_models(self) -> None:
        models = self.engine.persistable_provider_models()
        if models:
            self.config_data["provider_models"] = models
            self._save_config()

    def _discover_local_models(self) -> None:
        self._discover_models()

    def _on_theme_changed(self, theme: Any) -> None:
        """Hard-coded text colours follow the theme (light page, high-contrast mutes), then everything repaints."""
        from . import palette

        before = palette.MODE
        palette.set_mode(str(getattr(theme, "name", "")), bool(getattr(theme, "dark", True)))
        if palette.MODE == before:
            return  # same colour mode (e.g. previewing two dark themes in a row): nothing to rebuild
        try:
            self._sync_ui()  # sidebar, prompt labels and header are built once: rebuild them in the new colours
            if not self.is_busy:
                self._rebuild_chat_view()  # cards whose text was built earlier (reply footers, notices)
            self.screen.refresh(layout=True)
        except Exception:  # noqa: BLE001 - a theme switch must never crash the UI
            pass

    # --- Bit, the mascot -------------------------------------------------------------------------

    def _mascot_enabled(self) -> bool:
        return self.config_data.get("mascot", True) is not False

    def _set_mascot(self, emotion: str, hold: float = 5.0) -> None:
        """Shows `emotion` for `hold` seconds (a turn that ended, a stop, a question), then the state decides."""
        self._mascot_override = (emotion, time.monotonic() + hold)
        self._refresh_mascot()

    def _clear_mascot_override(self) -> None:
        self._mascot_override = None
        self._refresh_mascot()

    def _mascot_emotion(self) -> str:
        now = time.monotonic()
        if self._mascot_override is not None and now < self._mascot_override[1]:
            return self._mascot_override[0]
        if self.is_busy:
            return "working" if self._tools_running > 0 else "thinking"
        if now - self._last_activity > 120:
            return "sleepy"
        if self._is_home_state and now - self._mascot_started < 6:
            return "hello"
        return "idle"

    def _refresh_mascot(self) -> None:
        if not self.is_running:
            return
        on = self._mascot_enabled()
        try:
            home = self.query_one("#home-mascot", MascotView)
            side = self.query_one("#sb-mascot", MascotView)
        except NoMatches:
            return
        # room: the home screen needs a tall terminal, the sidebar a tall one with the sidebar showing
        home.display = on and self._is_home_state and self.size.height >= 28
        side.display = on and (not self._is_home_state) and self.size.height >= 30 and self.query_one(SidebarPanel).display
        emotion = self._mascot_emotion()
        for view in (home, side):
            if view.display:
                view.set_state(emotion, self._mascot_frame)

    def _tick_mascot(self) -> None:
        self._mascot_frame += 1
        self._refresh_mascot()

    def _toggle_mascot(self, arg: str = "") -> None:
        want = arg.strip().lower()
        on = (not self._mascot_enabled()) if want not in ("on", "off") else want == "on"
        self.config_data["mascot"] = on
        self.storage.save_config(self.config_data)
        self._refresh_mascot()
        self.notify("Bit is back." if on else "Bit is gone (/mascot on brings him back).", timeout=3.0)

    def _tick_spinner(self) -> None:
        self._check_event_loop_lag()
        if self.is_busy:
            self._spin_frame += 1
            try:
                hints = self.query_one(PromptSubHints)
            except Exception:
                return
            hints.update_state(
                busy=True,
                status=self._busy_status_display,
                mode=self.agent_mode,
                frame=self._spin_frame,
            )
            if self._thinking is not None:
                self._thinking.tick(self._spin_frame)

    def _check_event_loop_lag(self) -> None:
        """Heartbeat watchdog: surfaces anything that froze the UI thread.

        The spinner timer fires every 90ms. If a callback overruns, the next
        tick arrives late — that delta is exactly how long the event loop was
        blocked by synchronous work (disk, subprocess, network).
        """
        now = time.monotonic()
        last = self._last_tick
        self._last_tick = now
        if last is None:
            return
        delta_ms = (now - last) * 1000.0
        if delta_ms <= LAG_WARN_MS:
            return
        self._lag_events.append((now, delta_ms))
        if len(self._lag_events) > 20:
            self._lag_events.pop(0)
        if self.config_data.get("warn_on_ui_lag"):
            self.notify(
                f"UI lag: {delta_ms:.0f} ms blocked (check /doctor or --trace)",
                severity="warning",
                timeout=3.0,
            )

    @property
    def ui_lag_stats(self) -> dict[str, float]:
        """Worst and average event-loop stall measured so far, in ms."""
        if not self._lag_events:
            return {"worst_ms": 0.0, "avg_ms": 0.0, "count": 0.0}
        values = [d for _t, d in self._lag_events]
        return {
            "worst_ms": max(values),
            "avg_ms": sum(values) / len(values),
            "count": float(len(values)),
        }

    @property
    def _queued_prompt(self) -> str | None:
        """First queued prompt (None when the queue is empty)."""
        return self._queued_prompts[0] if self._queued_prompts else None

    @_queued_prompt.setter
    def _queued_prompt(self, value: str | None) -> None:
        self._queued_prompts = [value] if value else []

    def _drain_queue(self) -> None:
        """Dispatches the next queued prompt once the app is idle again.

        Called from the `finally` of every busy worker (agent turn, bang,
        compact, /test…), so a prompt typed meanwhile is never stranded.
        """
        if not self._queued_prompts or self.is_busy:
            return
        nxt = self._queued_prompts.pop(0)
        self.call_after_refresh(self._submit_prompt, nxt)

    @property
    def _busy_status_display(self) -> str:
        if self._queued_prompts and self.is_busy:
            preview = self._queued_prompts[0].strip().replace("\n", " ")[:28]
            extra = f" (+{len(self._queued_prompts) - 1})" if len(self._queued_prompts) > 1 else ""
            return f"{self.busy_status}  ·  в очереди: {preview}…{extra}".strip()
        if self._stream_chars and self.is_busy:
            return f"{self.busy_status}  ·  ≈{self._stream_chars // 4} tok"
        return self.busy_status

    @property
    def _is_home_state(self) -> bool:
        return len(self.session.messages) == 0 and not self._has_inline_notices

    @property
    def _is_compact(self) -> bool:
        try:
            return self.size.width < 100
        except Exception:
            return False

    def _update_layout_mode(self) -> None:
        stage = self.query_one("#center-stage", Vertical)
        logo = self.query_one(HomeLogo)
        tip = self.query_one(HomeTipBanner)
        header = self.query_one(SessionHeaderBar)
        scroll = self.query_one("#chat-scroll", ChatScroll)
        sidebar = self.query_one(SidebarPanel)

        if self._is_home_state:
            stage.remove_class("is-session")
            stage.add_class("is-home")
            # Short terminals: the logo and tip give way so the prompt box is never cut off.
            logo.display = self.size.height >= 24
            tip.display = self.size.height >= 18
            header.display = False
            scroll.display = False
            sidebar.display = self._sidebar_override_on_home and not self._is_compact
        else:
            stage.remove_class("is-home")
            stage.add_class("is-session")
            logo.display = False
            tip.display = False
            header.display = self.size.height >= 30
            scroll.display = True
            # Like opencode: the sidebar only auto-shows when the terminal is wide enough for chat + panel.
            sidebar.display = bool(self.config_data.get("sidebar_visible", True)) and self.size.width >= 120
            sidebar.styles.width = self._sidebar_width
        self._refresh_mascot()

    def on_resize(self, event: events.Resize) -> None:
        self.set_class(self.size.height < 24, "compact-height")
        self.set_class(self.size.height < 34, "short-height")
        self.set_class(self.size.height < 30, "tight-height")
        self._update_layout_mode()

    def on_screen_suspend(self, event: events.ScreenSuspend) -> None:
        # A modal is coming up: the autocomplete popup would otherwise linger
        # behind the overlay with a stale file list.
        try:
            self.query_one(AutocompletePopup).display = False
        except NoMatches:
            pass

    @work
    async def action_open_file_diff(self, rel: str) -> None:
        """Shows the session's cumulative diff for a modified file (sidebar click)."""
        from urllib.parse import unquote

        rel = unquote(rel)  # the sidebar percent-encodes the path inside its markup action
        try:
            target = self.executor.resolve_path(rel)
        except Exception:
            self.notify(f"Cannot resolve path: {rel}", severity="warning")
            return
        target_key = str(target)
        snapshots = [s for s in self.executor.undo_stack if s.path == target_key]
        original = ""
        if snapshots:
            first = snapshots[0]
            if first.existed_before:
                original = first.previous_content
        try:
            current = target.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            self.notify(f"Cannot read {rel}: {exc}", severity="warning")
            return
        diff = "\n".join(
            difflib.unified_diff(
                original.splitlines(),
                current.splitlines(),
                fromfile=f"a/{rel}",
                tofile=f"b/{rel}",
                lineterm="",
            )
        )
        self.push_screen(DiffViewerModal(rel, diff))

    def _sync_ui(self) -> None:
        # A turn worker can still be finishing when the app is closing (quit,
        # Esc, `run_test` teardown). Touching widgets then raises NoMatches and
        # surfaces as a worker crash, so bail out once the app is gone.
        if not self.is_running:
            return
        model_id = self.config_data.get("model", "rbit/smart-local")
        api_ok = bool((self.config_data.get("api_key") or "").strip())
        cp_count = self.storage.checkpoint_count()

        self._update_layout_mode()

        pbox = self.query_one("#prompt-box", Vertical)
        pbox.remove_class("mode-build", "mode-plan")
        pbox.add_class(f"mode-{self.agent_mode}")

        self.query_one(AgentModeBadge).set_mode(self.agent_mode)
        self.query_one(PromptModelLabel).set_model(
            model_id,
            self.engine.extra_models,
            effort=str(self.config_data.get("effort", "auto")),
        )
        self.query_one(PromptSubHints).update_state(
            busy=self.is_busy,
            status=self._busy_status_display,
            mode=self.agent_mode,
            frame=self._spin_frame,
        )
        self.query_one(SessionHeaderBar).update_header(
            self.session, model_id, self.engine.extra_models, api_latency=self.engine.last_api_latency
        )
        self.query_one(SidebarPanel).refresh_all(
            self.session,
            model_id,
            api_ok,
            checkpoints_count=cp_count,
            extra_models=self.engine.extra_models,
            ollama_online=self.engine.ollama_online,
            mcp_status=self.mcp.status,
            mcp_configs=self.mcp.configs,
            permission_mode=self.executor.current_permission_mode(),
            lsp_servers=[(d.name, d.name in getattr(self.lsp, "_clients", {})) for d in self.lsp.servers],
            git_branch=self.git_branch,
        )
        self.query_one(BottomStatusBar).update_bar(self.workspace, self.git_branch)

    def _on_todos_updated(self, todos: list[TodoItem]) -> None:
        """Keeps sidebar + modal in sync when the agent rewrites the todo list."""
        self.session.todos = todos
        if todos:
            self._sidebar_override_on_home = True
        self._sync_ui()

    def _on_files_updated(self) -> None:
        self._sync_ui()

    async def _ask_question(self, question: str, options: list[str]) -> str | None:
        self._set_mascot("confused", 600)
        try:
            return await self.push_screen_wait(QuestionModal(question, options))
        finally:
            self._clear_mascot_override()

    async def _ask_permission(self, tool_name: str, detail: str) -> bool:
        self._set_mascot("surprised", 600)
        try:
            choice = await self.push_screen_wait(
                PermissionModal(tool_name, detail, command=detail if tool_name == "bash" else "")
            )
        finally:
            self._clear_mascot_override()
        if choice == "always":
            if tool_name in ("bash", "shell"):
                self.executor.always_allow_bash = True
            else:
                self.executor.remember_permission(tool_name, detail)
            return True
        if choice == "prefix" and tool_name not in ("bash", "shell"):
            return True  # (not a command: allow once, store nothing)
        if choice == "prefix":
            prefix = self.executor._bash_prefix(detail)
            if prefix and prefix not in self.executor.allowed_bash_prefixes:
                self.executor.allowed_bash_prefixes.append(prefix)
                self.config_data["allowed_bash_prefixes"] = list(self.executor.allowed_bash_prefixes)
                self._save_config()
            self.notify(tr("prefix_allowed", prefix=prefix), timeout=2.5)
            return True
        return choice == "once"

    # --- Key Handling ---
    def on_key(self, event: events.Key) -> None:
        self._last_activity = time.monotonic()
        if len(self.screen_stack) > 1:
            return

        popup = self.query_one(AutocompletePopup)
        inp = self.query_one("#prompt-input", Input)

        if event.key == "tab":
            event.prevent_default()
            event.stop()
            if popup.display:
                accepted = popup.accept_highlighted()
                if accepted:
                    self._apply_completion(*accepted)
                return
            self.action_toggle_agent()
            return

        if popup.display:
            if event.key == "down":
                event.prevent_default()
                event.stop()
                popup.action_cursor_down()
                return
            if event.key == "up":
                event.prevent_default()
                event.stop()
                popup.action_cursor_up()
                return

        if inp.has_focus and self.prompt_history and event.key in ("up", "down"):
            # Browsing is active while the field still holds what the history
            # cursor put there; once the user edits it (or it is empty) a fresh
            # ↑ starts again from the newest entry.
            browsing = self.history_cursor >= 0 and inp.value == self._history_recalled
            if not browsing and inp.value:
                return
            if not browsing:
                self.history_cursor = -1
            if event.key == "up":
                event.prevent_default()
                self.history_cursor = min(len(self.prompt_history) - 1, self.history_cursor + 1)
            elif browsing:
                event.prevent_default()
                self.history_cursor -= 1
            else:
                return
            text = self.prompt_history[-(self.history_cursor + 1)] if self.history_cursor >= 0 else ""
            self._history_recalled = text
            inp.value = text
            inp.cursor_position = len(inp.value)

    @on(AgentModeBadge.Toggled)
    def _on_badge_clicked(self) -> None:
        self.action_toggle_agent()

    @on(PromptModelLabel.Clicked)
    def _on_model_label_clicked(self) -> None:
        self.action_open_models()

    @on(ToolCallCard.CopyRequested)
    def _on_card_copy_requested(self, event: ToolCallCard.CopyRequested) -> None:
        if _write_clipboard(event.text):
            self.notify(f"Copied: {event.text[:60]}", timeout=2.0)
        else:
            self.notify("Clipboard helper not found.", severity="error", timeout=2.0)

    @on(ToolCallCard.StopRequested)
    async def _on_stop_background_requested(self, event: ToolCallCard.StopRequested) -> None:
        killed = await self.executor.terminate_background_pid(event.pid)
        for card in self._tool_widgets.values():
            if card.record.pid == event.pid:
                card.mark_stopped()
        if killed:
            self.notify(f"Stopped background process {event.pid}.", timeout=2.0)
        else:
            self.notify(f"Background process {event.pid} is already gone.", severity="warning", timeout=2.0)

    def action_toggle_agent(self) -> None:
        self.agent_mode = "plan" if self.agent_mode == "build" else "build"
        self._sync_ui()
        self.query_one("#prompt-input", Input).focus()

    def action_toggle_sidebar(self) -> None:
        if self._is_home_state:
            self._sidebar_override_on_home = not self._sidebar_override_on_home
        else:
            cur = bool(self.config_data.get("sidebar_visible", True))
            self.config_data["sidebar_visible"] = not cur
            self._save_config()
        self._sync_ui()

    def action_interrupt_or_close(self) -> None:
        popup = self.query_one(AutocompletePopup)
        if popup.display:
            popup.display = False
            return
        if self.is_busy:
            # Cancel only the tracked busy worker (agent turn, compact, bang) —
            # cancel_all() would also kill model discovery and other side tasks.
            if self._busy_worker is not None:
                self._busy_worker.cancel()
            else:
                self.workers.cancel_all()
            self._interrupted_turn = self._finalize_interrupted()
            self.is_busy = False
            self.busy_status = ""
            self._queued_prompts.clear()  # interrupt means stop everything
            self._busy_worker = None
            last = self.session.messages[-1] if self.session.messages else None
            if not (last is not None and last.role == "assistant" and last.interrupted):
                self._post_notice("Interrupted by user (esc).")  # otherwise the reply card already says "interrupted"
            self._sync_ui()

    def action_chat_page_up(self) -> None:
        """PageUp scrolls the chat even while the prompt has the focus (like opencode)."""
        self._scroll_chat(-1)

    def action_chat_page_down(self) -> None:
        self._scroll_chat(1)

    def _scroll_chat(self, direction: int) -> None:
        if len(self.screen_stack) > 1:
            return  # a modal owns the keyboard
        try:
            scroll = self.query_one("#chat-scroll", ChatScroll)
        except NoMatches:
            return
        if direction < 0:
            scroll.scroll_page_up(animate=False)
        else:
            scroll.scroll_page_down(animate=False)

    # --- Autocomplete ---
    @on(Input.Changed, "#prompt-input")
    def _on_prompt_changed(self, event: Input.Changed) -> None:
        val = event.value
        popup = self.query_one(AutocompletePopup)

        if self.history_cursor >= 0 and val == self._history_recalled:
            # Recalled from history with the arrow keys: no autocomplete popup,
            # so ↑/↓ keep browsing history.
            self._cancel_file_completion()
            popup.display = False
            return

        if val.startswith("/") and " " not in val:
            self._cancel_file_completion()
            extra = [
                (f"/{name}", str(meta.get("description", "")))
                for name, meta in self.storage.load_custom_commands().items()
            ]
            popup.show_slash(val, extra)
            return

        query = trailing_at_query(val)
        if query is not None:
            self._queue_file_completion(query)
            return

        self._cancel_file_completion()
        popup.display = False

    def _cancel_file_completion(self) -> None:
        """Stops a pending debounced @-completion and forgets its query."""
        if self._completion_timer is not None:
            self._completion_timer.stop()
            self._completion_timer = None
        self._completion_query = None

    def _queue_file_completion(self, query: str) -> None:
        """Debounces workspace listing for @-completion.

        `list_workspace_files()` walks the whole tree; doing that synchronously
        on every keystroke made typing lag on large workspaces.
        """
        self._completion_query = query
        if self._completion_timer is not None:
            self._completion_timer.stop()
        self._completion_timer = self.set_timer(0.12, self._run_file_completion)

    def _run_file_completion(self) -> None:
        self._completion_timer = None
        query = self._completion_query
        if query is None:
            return
        try:
            popup = self.query_one(AutocompletePopup)
        except NoMatches:
            return
        files = self.executor.list_workspace_files(limit=120)
        # The listing can take a while; the field may have changed (cleared,
        # submitted, edited) since the timer was armed. Re-check before showing.
        try:
            current = trailing_at_query(self.query_one("#prompt-input", Input).value)
        except NoMatches:
            return
        if current is None or current != self._completion_query:
            popup.display = False
            return
        popup.show_files(query, files)

    @on(OptionList.OptionSelected, "#autocomplete-popup")
    def _on_popup_clicked(self, event: OptionList.OptionSelected) -> None:
        popup = self.query_one(AutocompletePopup)
        if event.option_id:
            self._apply_completion(popup.current_kind, event.option_id)
            popup.display = False

    def _apply_completion(self, kind: str, value: str) -> None:
        inp = self.query_one("#prompt-input", Input)
        if kind == "slash":
            inp.value = value + " "
        elif kind == "file":
            ref = format_at_ref(value)
            # lambda replacement: a plain template string would interpret
            # control sequences like \t or \n inside Windows paths.
            inp.value = _AT_TRAILING_RE.sub(lambda _m: f"{ref} ", inp.value, count=1)
        inp.cursor_position = len(inp.value)
        inp.focus()

    # --- Modals & Actions ---
    @work
    async def action_open_palette(self) -> None:
        if len(self.screen_stack) > 1:
            return  # a modal is already open: never stack the palette on top of it
        act = await self.push_screen_wait(
            CommandPaletteModal(self.config_data.get("palette_recents", []))
        )
        if not act:
            self.query_one("#prompt-input", Input).focus()
            return
        self._record_palette_use(act)
        dispatch = {
            "models": self.action_open_models,
            "theme": self.action_open_themes,
        "effort": self.action_open_effort,
            "todo": self.action_open_todos,
            "checkpoint": lambda: self._cmd_checkpoint(""),
            "rewind": self.action_open_checkpoints,
            "export": lambda: self._cmd_export(""),
            "doctor": self._cmd_doctor,
            "update": self._cmd_update,
            "toggle_agent": self.action_toggle_agent,
            "toggle_sidebar": self.action_toggle_sidebar,
            "stop_background": self.action_stop_background,
            "new_session": self.action_new_session,
            "sessions": self.action_open_sessions,
            "undo": self._cmd_undo,
            "redo": self._cmd_redo,
            "undo_turn": self._cmd_undo_turn,
            "cost": lambda: self._cmd_info("/cost"),
            "diff": self._cmd_diff,
            "plans": self._cmd_plans,
            "skills": self.action_open_skills,
            "compact": self._cmd_compact,
            "retry": self._cmd_retry,
            "fork": lambda: self._cmd_fork(""),
            "commit": lambda: self._cmd_commit(""),
            "copy": self.action_copy_last,
            "search": self.action_search_session,
            "init": lambda: self._submit_prompt("Проанализируй проект и создай подробный Todo-план"),
            "connect": self.action_open_connect,
            "clear": self.action_clear_chat,
            "help": self._cmd_help,
            "exit": self.exit,
        }
        fn = dispatch.get(act)
        if fn:
            fn()

    def _record_palette_use(self, act_id: str, keep: int = 5) -> None:
        recents = [act_id] + [
            item for item in self.config_data.get("palette_recents", []) if item != act_id
        ]
        self.config_data["palette_recents"] = recents[:keep]
        self._save_config()

    def _on_delete_model(self, model_id: str) -> bool:
        removed = self.engine.remove_provider_model(model_id)
        if not removed:
            return False
        models = self.engine.persistable_provider_models()
        if models:
            self.config_data["provider_models"] = models
        else:
            self.config_data.pop("provider_models", None)
        if self.config_data.get("model") == model_id:
            self.config_data["model"] = "rbit/smart-local"
        self._save_config()
        self._sync_ui()
        return True

    def _on_delete_provider(self, provider_name: str) -> int:
        removed = self.engine.remove_provider(provider_name)
        models = self.engine.persistable_provider_models()
        if models:
            self.config_data["provider_models"] = models
        else:
            self.config_data.pop("provider_models", None)
            self.config_data.pop("api_key", None)
            self.config_data.pop("api_base", None)
        from .models import AVAILABLE_MODELS

        known_ids = {m.id for m in AVAILABLE_MODELS} | {m.id for m in self.engine.extra_models}
        if self.config_data.get("model") not in known_ids:
            self.config_data["model"] = "rbit/smart-local"
        self._save_config()
        self._sync_ui()
        return removed

    @work
    async def action_open_models(self) -> None:
        self.engine.add_provider_models(self.engine.load_cached_provider_models(self.config_data))
        self._discover_models(force=True)
        chosen = await self.push_screen_wait(
            ModelSelectorModal(
                self.config_data.get("model", "rbit/smart-local"),
                extra_models=self.engine.extra_models,
                accepts_model_refresh=True,
                on_delete_model=self._on_delete_model,
                on_delete_provider=self._on_delete_provider,
            )
        )
        if chosen:
            self.config_data["model"] = chosen
            self._cli_overrides.pop("model", None)  # an explicit choice in the UI is meant to stick
            self._save_config()
            self._sync_ui()
        self.query_one("#prompt-input", Input).focus()

    def _set_effort(self, value: str) -> None:
        effort = value.strip().lower()
        if effort not in ("auto", "low", "medium", "high"):
            self.notify("Effort must be one of: auto, low, medium, high", severity="warning")
            return
        self.config_data["effort"] = effort
        self._cli_overrides.pop("effort", None)
        self._save_config()
        self._sync_ui()
        self.notify(f"Reasoning effort: {effort}", timeout=2.0)

    @work
    async def action_open_effort(self) -> None:
        model_id = self.config_data.get("model", "rbit/smart-local")
        chosen = await self.push_screen_wait(
            EffortSelectorModal(self.config_data.get("effort", "auto"), model_id)
        )
        if chosen:
            self._set_effort(chosen)
        self.query_one("#prompt-input", Input).focus()

    @work
    async def action_open_permissions(self) -> None:
        current = self.executor.current_permission_mode()
        chosen = await self.push_screen_wait(PermissionModeModal(current))
        if chosen:
            self.set_permission_mode(chosen)
        self.query_one("#prompt-input", Input).focus()

    def set_permission_mode(self, mode: str, persist: bool = True) -> None:
        """Applies a permission mode; persisted to config unless it came from env."""
        mode = normalize_permission_mode(mode)
        self.config_data["permission_mode"] = mode
        if persist:
            self._save_config()
        self._sync_ui()
        self.notify(f"Permissions: {mode_label(mode)}", timeout=2.5)

    @work
    async def action_open_themes(self) -> None:
        chosen = await self.push_screen_wait(ThemeSelectorModal(self.theme))
        if chosen and chosen in self.available_themes:
            self.theme = chosen
            self.config_data["theme"] = chosen
            self._save_config()
            self._sync_ui()
        self.query_one("#prompt-input", Input).focus()

    @work
    async def action_open_todos(self) -> None:
        if self.is_busy:
            self.notify(tr("agent_busy"), severity="warning")
            return
        updated = await self.push_screen_wait(TodoManagerModal(self.session.todos))
        if updated is not None:
            self.session.todos = updated
            if self._is_home_state and updated:
                self._sidebar_override_on_home = True
            self.storage.save_session(self.session)
            self._sync_ui()
        self.query_one("#prompt-input", Input).focus()

    @work
    async def action_open_checkpoints(self) -> None:
        if self.is_busy:
            self.notify(tr("agent_busy"), severity="warning")
            return
        cps = self.storage.list_checkpoints()
        res = await self.push_screen_wait(CheckpointModal(cps))
        if res:
            action, payload = res
            if action == "create":
                self._cmd_checkpoint(payload)
            elif action == "restore":
                if self.is_busy:
                    self.notify(tr("agent_busy"), severity="warning")
                    self.query_one("#prompt-input", Input).focus()
                    return
                msg = self.executor.restore_checkpoint(payload)
                self._post_notice(f"↺ {msg}")
                self._sync_ui()
        self.query_one("#prompt-input", Input).focus()

    @work
    async def action_open_sessions(self) -> None:
        sessions = self.storage.list_sessions()
        res = await self.push_screen_wait(SessionPickerModal(sessions, self.session.id))
        if not res:
            self.query_one("#prompt-input", Input).focus()
            return
        action, sid = res
        if action == "new":
            self.action_new_session()
        elif action == "delete":
            self._delete_session_from_picker(sid)
        elif action == "switch":
            for s in sessions:
                if s.id == sid:
                    self._load_session_into_ui(s)
                    break
        self.query_one("#prompt-input", Input).focus()

    def _delete_session_from_picker(self, sid: str) -> bool:
        """Deletes a stored session; the current one is protected during a turn.

        Deleting the live session while a turn runs used to resurrect it: the
        turn's debounced save wrote the file again after the delete.
        """
        if sid == self.session.id and self.is_busy:
            self.notify(tr("delete_busy"), severity="warning")
            return False
        self.storage.delete_session(sid)
        if sid == self.session.id:
            self.action_new_session()
        return True

    @work
    async def action_open_connect(self) -> None:
        res = await self.push_screen_wait(
            ConnectApiModal(
                api_base=self.config_data.get("api_base", "https://openrouter.ai/api/v1"),
                api_key=self.config_data.get("api_key", ""),
            )
        )
        if res is not None:
            if not res["api_key"]:
                self.config_data.pop("api_key", None)
                self.config_data.pop("api_base", None)
                self.config_data.pop("provider_models", None)
                self.engine.clear_provider_models()
                from .models import AVAILABLE_MODELS

                if self.config_data.get("model") not in {m.id for m in AVAILABLE_MODELS}:
                    self.config_data["model"] = "rbit/smart-local"
                self._save_config()
                self._sync_ui()
                self.notify("Disconnected provider and cleared cached provider models", timeout=3.5)
                self.query_one("#prompt-input", Input).focus()
                return
            self.config_data["api_base"] = res["api_base"]
            self.config_data["api_key"] = res["api_key"]
            self._save_config()
            if self.config_data["api_key"]:
                ok, message, models = await self.engine.fetch_provider_models(
                    self.config_data["api_base"], self.config_data["api_key"], timeout=15.0
                )
                if ok and models:
                    added = self.engine.add_provider_models(models)
                    self._persist_provider_models()
                    provider = models[0].provider
                    message = f"{message} ({added} added to {provider})"
                self.notify(("✓ " if ok else "✗ ") + message, timeout=5.0)
            await self.engine.auto_discover_models(self.config_data, force=True)
            self._persist_provider_models()
            self._sync_ui()
        self.query_one("#prompt-input", Input).focus()

    def action_new_session(self) -> None:
        if self.is_busy:
            self.notify(tr("agent_busy"), severity="warning")
            return
        self._queued_prompt = None
        self.session = Session()
        self.executor.session = self.session
        # The previous session's file edits must not be undoable from the new, empty one.
        self.executor.undo_stack.clear()
        self.executor.redo_stack.clear()
        self._turn_undo_mark = 0
        self.audit.bind_session(self.session.id)
        self._history_window = 30
        self._has_inline_notices = False
        self._sidebar_override_on_home = False
        self.query_one(HomeTipBanner).pick_new_tip()
        self._rebuild_chat_view()
        self._sync_ui()
        self.query_one("#prompt-input", Input).focus()

    def action_clear_chat(self) -> None:
        if self.is_busy:
            self.notify(tr("agent_busy"), severity="warning")
            return
        self.session.messages.clear()
        self.storage.save_session(self.session)  # otherwise the "cleared" chat comes back on resume
        self._history_window = 30
        self._has_inline_notices = False
        self._rebuild_chat_view()
        self._sync_ui()
        self.query_one("#prompt-input", Input).focus()

    @work
    async def action_search_session(self, initial_query: str = "") -> None:
        target = await self.push_screen_wait(
            SearchResultsModal(
                self.session, initial_query, all_sessions=self.storage.list_sessions()
            )
        )
        if target:
            if ":" in target:
                # Cross-session hit: "<session_id>:<message_id>" — load it first.
                sid, mid = target.split(":", 1)
                other = self.storage.find_session(sid)
                if other is not None and other.id != self.session.id:
                    self._load_session_into_ui(other)
                target = mid
            self._jump_to_message(target)
        self.query_one("#prompt-input", Input).focus()

    def _jump_to_message(self, message_id: str) -> None:
        for idx, m in enumerate(self.session.messages):
            if m.id != message_id:
                continue
            for card in self.query_one("#chat-scroll", ChatScroll).children:
                target = getattr(card, "msg", None)
                if target is not None and getattr(target, "id", None) == message_id:
                    card.scroll_visible(animate=False)
                    self.notify(f"Jumped to message #{idx + 1}.", timeout=2.0)
                    return
            return

    def action_copy_last(self, arg: str = "") -> None:
        arg = (arg or "").strip().lower()
        if arg in ("diff", "patch"):
            diffs = [tc.diff for m in self.session.messages for tc in m.tool_calls if tc.diff]
            if not diffs:
                self.notify("No diffs recorded in this session.", severity="warning")
                return
            if _write_clipboard("\n\n".join(diffs)):
                self.notify(f"Copied {len(diffs)} diff(s) to the clipboard.", timeout=2.0)
            else:
                self.notify(
                    "Clipboard helper not found (install pyperclip or xclip/wl-copy).",
                    severity="error",
                    timeout=3.0,
                )
            return
        last = next(
            (m for m in reversed(self.session.messages) if m.role == "assistant" and m.content.strip()),
            None,
        )
        if last is None:
            self.notify(tr("nothing_copy"), severity="warning")
            return
        if _write_clipboard(last.content):
            self.notify("Copied the last answer to the clipboard.", timeout=2.0)
        else:
            self.notify(
                "Clipboard helper not found (install pyperclip or xclip/wl-copy).",
                severity="error",
                timeout=3.0,
            )

    def action_stop_background(self) -> None:
        pids = self.executor.background_pids()
        if not pids:
            self.notify("No background processes are running.", timeout=2.0)
            return
        self._stop_all_background(pids)

    @work
    async def _stop_all_background(self, pids: list[int]) -> None:
        for pid in pids:
            await self.executor.terminate_background_pid(pid)
        for card in self._tool_widgets.values():
            if card.record.pid in pids:
                card.mark_stopped()
        self.notify(f"Stopped {len(pids)} background process{'es' if len(pids) != 1 else ''}.", timeout=2.0)

    def _load_session_into_ui(self, sess: Session) -> None:
        if self.is_busy:
            self.notify(tr("agent_busy"), severity="warning")
            return
        self._queued_prompt = None
        self.session = sess
        self.executor.session = sess
        # Edits made in the previous session must not be undoable from this one (`/undo` reverted files
        # that another session had changed, and posted the notice in the wrong chat).
        self.executor.undo_stack.clear()
        self.executor.redo_stack.clear()
        self._turn_undo_mark = 0
        self.audit.bind_session(sess.id)
        self._history_window = 30
        self._has_inline_notices = False
        self._rebuild_chat_view()
        self._sync_ui()

    def _rebuild_chat_view(self, limit: int | None = None) -> None:
        scroll = self.query_one("#chat-scroll", ChatScroll)
        # `remove_children()` is asynchronous: the old widgets (and their ids)
        # stay registered until the removal finishes, so a fixed id for the
        # "load older" notice raised DuplicateIds on a second rebuild.
        load_older_taken = any(
            str(getattr(child, "id", "") or "").startswith("load-older") for child in scroll.children
        )
        scroll.remove_children()
        self._tool_widgets.clear()
        # Live widgets were just detached; drop the stale references so an
        # in-flight turn re-creates its card instead of updating a ghost.
        self._live_card = None
        self._thinking = None
        window = self._history_window if limit is None else limit
        messages = self.session.messages
        truncated = len(messages) > window
        visible = messages[-window:] if truncated else messages
        if truncated:
            pinned_early = [m for m in messages[:-window] if m.pinned]
            if pinned_early:
                visible = [*pinned_early, *visible]
        widgets: list[Any] = []
        if truncated:
            self._load_older_seq += 1
            notice_id = f"load-older-{self._load_older_seq}" if load_older_taken else "load-older"
            widgets.append(
                Static("↑ Load older messages", id=notice_id, classes="system-notice")
            )
        for m in visible:
            if m.role == "user":
                widgets.append(UserMessageCard(m))
            elif m.role == "assistant":
                for tc in m.tool_calls:
                    widgets.append(ToolCallCard(tc))
                widgets.append(AssistantMessageCard(m, self.engine.extra_models))
        if widgets:
            scroll.mount_all(widgets)
        scroll.pin_to_end()

    def _load_older(self) -> None:
        if self.is_busy:
            # a rebuild detaches the live streaming card and the running tool cards
            self.notify(tr("agent_busy"), severity="warning")
            return
        self._history_window += 30
        self._rebuild_chat_view()
        self.notify("Loaded older messages.", timeout=2.0)

    def on_click(self, event: events.Click) -> None:
        if str(getattr(event.widget, "id", "") or "").startswith("load-older"):
            self._load_older()

    def _post_notice(self, text: str, *, markup: bool = False) -> None:
        """Posts an inline notice.

        Plain text by default: notices carry test output, file names (`pages/[id].tsx`),
        git output and error text, and `[/tmp/x]` in markup mode raises MarkupError
        and crashes the app, while `[id]` silently disappears. Pass `markup=True`
        only for text built from trusted tags with every dynamic part escaped.
        """
        self._has_inline_notices = True
        self._update_layout_mode()
        scroll = self.query_one("#chat-scroll", ChatScroll)
        content: Any = text if markup else format_notice(clean(text))
        scroll.mount(Static(content, classes="system-notice", markup=markup))
        self._smart_scroll_end()

    def _budget_allows_background_calls(self) -> bool:
        """Titles, memory and compaction are paid LLM calls too: they stop when the budget is spent."""
        try:
            return bool(self.budget.check(self.config_data.get("model", ""))[0])
        except Exception:  # noqa: BLE001 - never let accounting break the UI
            return True

    async def _auto_title(self, session: Session, first_user_text: str) -> None:
        if not self._budget_allows_background_calls():
            return
        derived = " ".join(first_user_text.split())[:40] or "New Session"
        title = await self.engine.generate_title(first_user_text) or derived
        if session.title not in ("New Session", "Новая сессия") and session.title != self._provisional_titles.get(session.id):
            return  # the user renamed it meanwhile
        session.title = title
        self._provisional_titles.pop(session.id, None)
        self.storage.save_session(session)
        self._sync_ui()

    async def _auto_memory(self, session: Session) -> None:
        """Extracts durable facts from the last exchange into .rbit/memory.md."""
        if not self._budget_allows_background_calls():
            return
        try:
            last_user = next(
                (m.content for m in reversed(session.messages)
                 if m.role == "user" and not m.content.startswith(("/", "!"))),
                "",
            )
            last_asst = next(
                (m.content for m in reversed(session.messages) if m.role == "assistant" and m.content.strip()),
                "",
            )
            if not last_user or not last_asst:
                return
            facts = await self.engine.generate_memory(f"User: {last_user[:600]}\n\nAssistant: {last_asst[:600]}")
            if facts:
                added = self.storage.append_project_memory(facts)
                if added:
                    self.notify(tr("memory_added", added=added), timeout=2.0)
        except Exception:
            pass

    def _maybe_auto_compact(self, model_id: str) -> None:
        if not self.config_data.get("auto_compact", True) or self.is_busy:
            return
        if len(self.session.messages) < 8:
            return
        from rbit.models import get_model_info

        info = get_model_info(model_id, self.engine.extra_models)
        threshold = int(self.config_data.get("auto_compact_at", 85))
        if not info.context_window:
            return
        pct = self.session.active_context_tokens / info.context_window * 100
        if pct >= threshold:
            self.notify(tr("auto_compact", pct=pct), timeout=3.0)
            self._start_compact()

    @work
    async def _cmd_continue_session(self, arg: str) -> None:
        """/continue <id|prefix> — вплетает выжимку другой сессии в текущую."""
        if self.is_busy:
            self.notify(tr("agent_busy"), severity="warning")
            return
        arg = arg.strip()
        if not arg:
            self.notify("Usage: /continue <session-id|prefix>", severity="warning")
            return
        other = self.storage.find_session(arg)
        if not other:
            self.notify(f"Session not found: {arg}", severity="warning")
            return
        if other.id == self.session.id:
            self.notify(tr("is_current"), timeout=2.0)
            return
        self.notify(tr("summarising"), timeout=2.0)
        msgs = other.messages[-12:] if len(other.messages) > 12 else other.messages
        summary = await self.engine.summarize_session(
            msgs, self.config_data.get("model", "rbit/smart-local")
        )
        ctx = ChatMessage(
            id=short_id(),
            role="user",
            agent=self.agent_mode,
            content=(
                f"[Контекст из сессии «{other.title}»]\n\n{summary}\n\n"
                "Учитывай это в дальнейшей работе."
            ),
        )
        self.session.messages.append(ctx)
        self.storage.save_session(self.session)
        scroll = self.query_one("#chat-scroll", ChatScroll)
        scroll.mount(UserMessageCard(ctx))
        self._smart_scroll_end()

    def _skills_dir(self) -> Path:
        return self.workspace / ".rbit" / "skills"

    def _load_skills(self) -> dict[str, dict[str, str]]:
        """name → meta (description/mode/attach) + body, from project and global skills."""
        return load_skills(self.workspace)

    def _run_skill_by_name(self, name: str, args_text: str = "") -> None:
        skills = self._load_skills()
        match = next((k for k in skills if k.lower() == name.lower()), None)
        if match is None:
            self.notify(f"Skill not found: {name}", severity="warning")
            return
        meta = skills[match]
        body = meta.get("body", "")
        prompt = body.replace("{args}", args_text)
        if args_text and "{args}" not in body:
            prompt = f"{prompt}\n\n{args_text}"
        if meta.get("mode") in ("build", "plan", "review", "debug", "ask"):
            self.agent_mode = meta["mode"]
        attach_refs = " ".join(
            format_at_ref(a.strip()) for a in meta.get("attach", "").split(",") if a.strip()
        )
        if attach_refs:
            prompt = f"{prompt}\n\n{attach_refs}"
        self._submit_prompt(prompt)

    @work
    async def action_open_skills(self) -> None:
        from .install import InstallError, install_skill
        from .skills import create_skill, fork_skill_to_personal, personal_skill_dir

        while True:
            skills = self._load_skills()
            res = await self.push_screen_wait(SkillLibraryModal(skills))
            if not res:
                break
            action, payload = res
            if action == "detail" and payload:
                meta = skills.get(payload)
                if not meta:
                    continue
                detail_act = await self.push_screen_wait(SkillDetailModal(meta))
                if detail_act == "run":
                    self._run_skill_by_name(payload)
                    return
                if detail_act == "fork":
                    try:
                        path = fork_skill_to_personal(payload, self.workspace)
                        self.notify(f"Скопирован в личную библиотеку: {path}", timeout=4.0)
                    except (KeyError, FileExistsError) as exc:
                        self.notify(str(exc), severity="warning")
                continue
            if action == "run" and payload:
                self._run_skill_by_name(payload)
                return
            if action == "show" and payload:
                self._cmd_skill(f"show {payload}")
                break
            if action == "fork" and payload:
                try:
                    path = fork_skill_to_personal(payload, self.workspace)
                    self.notify(f"Скопирован в личную библиотеку: {path}", timeout=4.0)
                except (KeyError, FileExistsError) as exc:
                    self.notify(str(exc), severity="warning")
                continue
            if action == "create":
                form = await self.push_screen_wait(SkillCreateModal())
                if form:
                    target_dir = (
                        self._skills_dir()
                        if form.get("scope") == "project"
                        else personal_skill_dir()
                    )
                    try:
                        path = create_skill(
                            form["name"],
                            directory=target_dir,
                            description=form.get("description", ""),
                            category=form.get("category", "general"),
                        )
                        self.notify(f"Скилл создан: {path}", timeout=4.0)
                        self._post_notice(f"Создан скилл `{form['name']}`: {path}\nЗапуск: `/skill {form['name']}`")
                    except FileExistsError as exc:
                        self.notify(str(exc), severity="warning")
                break
            if action == "install":
                form = await self.push_screen_wait(SkillInstallModal())
                if form:
                    self.notify("Устанавливаю скилл...", timeout=2.5)
                    try:
                        result = await asyncio.to_thread(
                            install_skill,
                            form["source"],
                            workspace=self.workspace,
                            name=form.get("name", ""),
                        )
                        self.notify(f"Установлен: {result.name}", timeout=4.0)
                        self._post_notice(f"{result.describe()}\nЗапуск: `/skill {result.name}`")
                    except InstallError as exc:
                        self.notify(f"Ошибка установки: {exc}", severity="error")
                break
        self.query_one("#prompt-input", Input).focus()

    def _cmd_skill(self, arg: str) -> None:
        from .skills import search_skills

        parts = arg.split(maxsplit=1)
        if not parts or not parts[0]:
            self.action_open_skills()
            return
        skills = self._load_skills()
        name = parts[0].strip()
        rest = parts[1].strip() if len(parts) > 1 else ""
        if name == "search" and name not in skills:
            matched = search_skills(skills, rest)
            if not matched:
                self.notify(f"No skills matched: {rest}", severity="warning")
                return
            lines = [pal(f"[bold #eeeeee]Skills matching `{markup_escape(rest)}`[/]")]
            for sname, meta in matched.items():
                src = meta.get("source") or "builtin"
                lines.append(
                    f"  • [bold]{markup_escape(str(sname))}[/] {markup_escape(f'[{src}]')} — "
                    f"{markup_escape(str(meta.get('description') or '(no description)'))}"
                )
            self._post_notice("\n".join(lines), markup=True)
            return
        if name == "show" and name not in skills:
            target = next((k for k in skills if k.lower() == rest.lower()), None)
            if target is None:
                self.notify(f"Skill not found: {rest}", severity="warning")
                return
            meta = skills[target]
            header = (
                f"[bold #eeeeee]{markup_escape(meta['name'])}[/] "
                f"[{markup_escape(meta.get('source', ''))}] · {markup_escape(meta.get('category', 'general'))}\n"
                f"{markup_escape(meta.get('description', ''))}\n"
            )
            self._post_notice(header + "\n" + markup_escape(meta.get("body", "")), markup=True)
            return
        self._run_skill_by_name(name, rest)

    def key_for(self, action: str, default: str = "") -> str:
        """The first key currently bound to `action` (shown in hints, so they follow rebinding)."""
        for key, bindings in self._bindings.key_to_bindings.items():
            if any(b.action == action for b in bindings):
                return key
        return default

    def action_sidebar_wider(self) -> None:
        self._resize_sidebar(+6)

    def action_sidebar_narrower(self) -> None:
        self._resize_sidebar(-6)

    def _resize_sidebar(self, delta: int) -> None:
        self._sidebar_width = max(24, min(60, self._sidebar_width + delta))
        self.config_data["sidebar_width"] = self._sidebar_width
        self._save_config()
        self._update_layout_mode()

    def _cmd_mcp(self, arg: str) -> None:
        """Lists and manages MCP servers; connections are reloaded in the background."""
        parts = arg.split()
        op = parts[0].lower() if parts else ""
        configs = self.config_data.get("mcp")
        if not isinstance(configs, dict):
            configs = {}
        legacy = self.config_data.get("mcp_servers")
        if not isinstance(legacy, dict):
            legacy = {}

        if op in ("add", "remove"):
            name = parts[1].strip() if len(parts) > 1 else ""
            if not name:
                self.notify(tr("usage_mcp"), severity="warning")
                return
            if op == "remove":
                configs.pop(name, None)
                legacy.pop(name, None)
                self.config_data["mcp"] = configs
                self.config_data["mcp_servers"] = legacy
                self._save_config()
                self.notify(f"MCP server removed: {name}", timeout=2.0)
                self._reload_mcp()
                return
            rest = parts[2:]
            if rest and rest[0] in ("--url", "-u", "--header", "-H"):
                import shlex

                try:  # quotes keep `-H "Authorization: Bearer x"` together
                    tokens = shlex.split(arg.split(None, 2)[2]) if len(arg.split(None, 2)) > 2 else []
                except ValueError:
                    tokens = list(rest)
                url = ""
                headers: dict[str, str] = {}
                index = 0
                while index < len(tokens):
                    token = tokens[index]
                    if token in ("--url", "-u") and index + 1 < len(tokens):
                        url = tokens[index + 1]
                        index += 2
                    elif token in ("--header", "-H") and index + 1 < len(tokens):
                        key, _sep, value = tokens[index + 1].partition(":")
                        if key.strip() and _sep:
                            headers[key.strip()] = value.strip()
                        index += 2
                    elif not url and token.lower().startswith(("http://", "https://")):
                        url = token
                        index += 1
                    else:
                        index += 1
                if not url:
                    self.notify(tr("usage_mcp_url"), severity="warning")
                    return
                configs[name] = {"type": "remote", "url": url, **({"headers": headers} if headers else {})}
            else:
                command = " ".join(rest).strip()
                if not command:
                    self.notify(tr("usage_mcp_cmd"), severity="warning")
                    return
                configs[name] = {"type": "local", "command": command}
            self.config_data["mcp"] = configs
            self._save_config()
            self.notify(tr("mcp_added", name=name), timeout=2.0)
            self._reload_mcp()
            return

        if op in ("reload", "restart"):
            self.notify(tr("mcp_reconnect"), timeout=1.5)
            self._reload_mcp()
            return

        lines = [pal("[bold #eeeeee]MCP servers[/]"), ""]
        if not configs and not legacy:
            lines.append("  (none configured — /mcp add <name> <command>)")
        for name in list(configs) + [n for n in legacy if n not in configs]:
            status = self.mcp.status.get(name) or {}
            if status.get("connected"):
                count = int(status.get("tools") or 0)
                lines.append(
                    pal(f"  [bold #7fd88f]●[/] [bold]{markup_escape(str(name))}[/] — {count} tool(s), "
                    f"{markup_escape(str(status.get('transport', 'stdio')))}")
                )
            else:
                error = status.get("error") or "not connected"
                lines.append(pal(f"  [bold #e06c75]●[/] [bold]{markup_escape(str(name))}[/] — {markup_escape(str(error))}"))
        if self.mcp.tools:
            lines.append("")
            lines.append(pal("[bold #eeeeee]Tools[/]"))
            for exposed, tool in self.mcp.tools.items():
                lines.append(
                    f"  • [bold]{markup_escape(str(exposed))}[/] — {markup_escape(str(tool.description)[:80])}"
                )
        lines.append("")
        lines.append(pal("[#808080]/mcp add <name> <command…> · /mcp add <name> --url <url> · /mcp reload[/]"))
        self._post_notice("\n".join(lines), markup=True)

    @work(exclusive=True, group="rbit-mcp-reload")
    async def _reload_mcp(self) -> None:
        await self.mcp.close()
        self.mcp = MCPManager.from_config(self.config_data, self.workspace)
        self.executor.mcp = self.mcp
        await self.mcp.start()
        if self.mcp.tool_count:
            self.notify(f"MCP ready: {self.mcp.tool_count} tool(s).", timeout=2.0)
        self._sync_ui()

    def action_history_search(self) -> None:
        self.push_screen(PromptHistoryModal(self.prompt_history), self._on_history_picked)

    def _on_history_picked(self, prompt: str | None) -> None:
        if prompt:
            inp = self.query_one("#prompt-input", Input)
            inp.value = prompt
            inp.cursor_position = len(prompt)
            inp.focus()

    def _cmd_pin(self) -> None:
        if self.is_busy:
            self.notify(tr("agent_busy"), severity="warning")
            return
        for msg in reversed(self.session.messages):
            if msg.role == "assistant":
                msg.pinned = not msg.pinned
                self.storage.save_session(self.session)
                self._rebuild_chat_view()
                self.notify("Pinned." if msg.pinned else "Unpinned.", timeout=1.5)
                return
        self.notify("No assistant message to pin.", severity="warning")

    def _cmd_undo_turn(self) -> None:
        if self.is_busy:
            self.notify(tr("agent_busy"), severity="warning")
            return
        mark = getattr(self, "_turn_undo_mark", 0)
        total = max(0, len(self.executor.undo_stack) - mark)
        n = self.executor.undo_to_count(mark)
        self.storage.save_session(self.session)
        skipped = total - n
        text = f"Undone {n} change(s) from this turn." if n else "Nothing to undo."
        if skipped:
            text += f" Skipped {skipped}: the file was edited again afterwards."
        self.notify(text, timeout=3.0 if skipped else 2.0)
        self._sync_ui()

    def _cmd_info(self, kind: str, arg: str = "") -> None:
        from rbit.models import get_model_info
        from rbit.skills import load_skills
        from rbit.subagents import load_subagents

        if kind == "/cost":
            spent = 0.0
            unpriced = 0
            for message in self.session.messages:
                if message.role != "assistant":
                    continue
                info = get_model_info(message.model or self.config_data.get("model", ""), self.engine.extra_models)
                if info.priced:
                    spent += (message.tokens / 1000.0) * info.cost_per_1k
                elif message.tokens:
                    unpriced += 1
            budget = float(self.config_data.get("budget_usd") or 0)
            suffix = f" / ${budget:.2f} budget" if budget else ""
            note = f" ({unpriced} reply(ies) from models with unknown pricing are not included)" if unpriced else ""
            self._post_notice(f"Estimated session cost: ${spent:.4f}{suffix}{note}")  # notices are plain text: no Markdown
            return
        if kind == "/usage":
            tools = sum(len(message.tool_calls) for message in self.session.messages)
            status = self.usage.status(self.config_data)
            forecast = self.usage.forecast(self.config_data)
            limit = f"${status.limit_usd:.2f}" if status.limit_usd else "no limit"
            hours = forecast.get("hours_left")
            tail = f", ~{hours:.1f}h left at this rate" if isinstance(hours, float) else ""
            self._post_notice(
                f"Session usage: **{len(self.session.messages)}** messages, "
                f"**{self.session.total_tokens:,}** tokens, **{tools}** tool calls.\n"
                f"Today: **${status.spent_usd:.4f}** / {limit} "
                f"({status.percent * 100:.0f}%), **{status.tokens:,}** tokens, "
                f"{status.calls} calls{tail}. Mode: `{status.mode}`."
            )
            return
        if kind == "/status":
            from rbit.rules import discover_instruction_sources

            branch = detect_git_branch(self.workspace) or "not a repo"
            rules = discover_instruction_sources(self.workspace, self.config_data)
            rules_line = ", ".join(f"`{r}`" for r in rules) if rules else "none"
            self._post_notice(
                f"Instructions: {rules_line}"
            )
            self._post_notice(
                f"Workspace: `{self.workspace}`\nBranch: `{branch}`\nModel: `{self.config_data.get('model')}`\n"
                f"Mode: **{self.agent_mode}**, sessions: {len(self.storage.list_sessions())}, "
                f"checkpoints: {len(self.storage.list_checkpoints())}."
            )
            return
        if kind == "/permissions":
            if arg:
                # `/permissions auto`, `/permissions commands`, ... set directly.
                requested = normalize_permission_mode(arg, default="")
                if not requested:
                    self._post_notice(
                        "Unknown mode. Use: ask, commands, edits, auto.\n"
                        f"Current: **{mode_label(self.executor.current_permission_mode())}**"
                    )
                    return
                self.set_permission_mode(requested)
                return
            self.action_open_permissions()
            return
        if kind == "/agents":
            agents = load_subagents(self.workspace, self.config_data)
            skills = load_skills(self.workspace)
            lines = [f"- subagent `{name}`: {item.description or 'no description'}" for name, item in sorted(agents.items())]
            lines += [f"- skill `{name}`: {item.get('description') or 'no description'}" for name, item in sorted(skills.items())]
            self._post_notice("Agents & skills:\n" + ("\n".join(lines) if lines else "(none)"))
            return
        if kind == "/provider":
            key = bool(self.storage.resolve_api_key(self.config_data))
            self._post_notice(
                f"Provider: `{self.config_data.get('api_base')}` | model `{self.config_data.get('model')}` | "
                f"key **{'set' if key else 'missing'}**"
            )
            return
        if kind == "/hooks":
            count = sum(self.plugins.count(hook) for hook in ("tool.execute.before", "tool.execute.after", "chat.params", "event"))
            self._post_notice(f"Plugin hooks registered: {count} across 4 hook types.")

    async def _cmd_test(self, path: str) -> str | None:
        """Runs the tests; returns a follow-up prompt for the agent on failure."""
        cmd = path.strip() or detect_test_command(self.workspace)
        if not cmd:
            self.notify("No test command detected; use /test <command>.", severity="warning")
            return None
        self.notify(f"Running: {cmd}", timeout=2.0)
        res = await self.executor.execute("bash", {"command": cmd, "timeout": 300})
        tail = "\n".join(res.output.splitlines()[-25:]) or "(no output)"
        if res.ok:
            self._post_notice(f"✓ Tests passed\n\n{tail}")
            return None
        self._post_notice(tr("tests_failed_notice", tail=tail))
        return "[test failures] Тесты упали. Вот вывод:\n\n" + tail + "\n\nНайди причину и исправь."

    def _cmd_review(self) -> None:
        self.agent_mode = "plan"
        self._submit_prompt(
            "Проведи код-ревью текущих изменений. @diff\n"
            "Сфокусируйся на корректности, безопасности, производительности и читаемости. "
            "Приоритизируй находки: [P0] блокеры, [P1] важно, [P2] полировка. Отвечай по-русски."
        )

    def _cmd_explain(self, path: str) -> None:
        path = path.strip()
        if not path:
            self.notify("Usage: /explain <file>", severity="warning")
            return
        self._submit_prompt(
            f"Объясни файл `{path}`: назначение, ключевые функции/классы, связи с остальным кодом. "
            f"{format_at_ref(path)}"
        )

    def _cmd_deps(self) -> None:
        graph = self.executor.import_graph()
        lines = [f"`{k}` → {', '.join(sorted(v)) or '(no local imports)'}" for k, v in list(graph.items())[:30]]
        self._post_notice("# Import graph\n\n" + "\n".join(lines))

    @staticmethod
    def _is_context_overflow_error(exc: Exception) -> bool:
        text = str(exc).lower()
        markers = (
            "context length",
            "context_length",
            "maximum context",
            "context window",
            "prompt is too long",
            "too many tokens",
            "input length exceeds",
            "reduce the length",
        )
        return any(m in text for m in markers)

    def _get_editor(self) -> list[str]:
        """Editor command: $VISUAL/$EDITOR → config `editor` → platform default."""
        import os as _os
        import shlex

        cfg_editor = str(self.config_data.get("editor") or "").strip()
        for candidate in (_os.environ.get("VISUAL"), _os.environ.get("EDITOR"), cfg_editor):
            if candidate and candidate.strip():
                try:
                    # Windows paths contain backslashes: POSIX splitting would eat them.
                    parts = shlex.split(candidate, posix=(_os.name != "nt"))
                except ValueError:
                    continue  # unbalanced quotes: try the next source
                if _os.name == "nt":
                    parts = [p[1:-1] if len(p) > 1 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
                if parts:
                    return parts
        return ["notepad"] if _os.name == "nt" else ["vi"]

    async def _cmd_edit(self, path: str) -> None:
        """/edit — open the prompt buffer (or a file) in an external editor."""
        editor = self._get_editor()
        editing_prompt = not path.strip()
        if editing_prompt:
            tmp = self.workspace / ".rbit" / "prompt-edit.md"
            tmp.parent.mkdir(parents=True, exist_ok=True)
            current = self.query_one("#prompt-input", Input).value
            tmp.write_text(current, encoding="utf-8")
            target = tmp
        else:
            try:
                target = self.executor.resolve_path(path.strip())
            except Exception:
                self.notify(f"Cannot resolve path: {path}", severity="warning")
                return
            if not target.exists():
                # Do not create an empty file up front: a typo'd path would
                # leave junk behind. Editors create it themselves on save.
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    self.notify(f"Cannot create folder: {exc}", severity="error")
                    return
        try:
            with self.suspend():
                await asyncio.to_thread(
                    subprocess.run, [*editor, str(target)], check=False
                )
        except Exception as exc:
            self.notify(f"Editor failed: {exc}", severity="error")
            return
        if not editing_prompt and not target.exists():
            self.notify(f"Not saved (file was not created): {path.strip()}", severity="warning")
            self._sync_ui()
            return
        if editing_prompt:
            new_text = target.read_text(encoding="utf-8", errors="replace").strip()
            inp = self.query_one("#prompt-input", Input)
            inp.value = new_text
            inp.cursor_position = len(new_text)
            inp.focus()
            if new_text:
                self.notify(tr("prompt_filled"), timeout=2.0)
        else:
            self.notify(f"Saved: {self.executor.rel_display(target)}", timeout=2.0)
        self._sync_ui()

    async def _cmd_fix(self, command: str) -> str | None:
        """/fix <cmd> — run a command; when it fails, returns a prompt for the agent."""
        command = command.strip()
        if not command:
            self.notify("Usage: /fix <command>", severity="warning")
            return None
        self.notify(f"Running: {command[:60]}", timeout=2.0)
        res = await self.executor.execute("bash", {"command": command, "timeout": 300})
        tail = "\n".join(res.output.splitlines()[-30:]) or "(no output)"
        if res.ok:
            self._post_notice(f"✓ Command succeeded — nothing to fix\n\n{tail}")
            return None
        self._post_notice(tr("cmd_failed", tail=tail))
        return f"[fix] Команда `{command}` упала с выводом:\n\n{tail}\n\nНайди причину и исправь."

    async def _cmd_macro(self, name: str) -> None:
        import json as _json

        name = name.strip()
        if not name or any(ch in name for ch in "/\\") or ".." in name or "\x00" in name:
            self.notify(f"Bad macro name: {name!r}", severity="warning")
            return
        path = self.workspace / ".rbit" / "macros" / f"{name}.json"
        if not path.exists():
            self.notify(f"Macro not found: {path}", severity="warning")
            return
        try:
            steps = _json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self.notify(f"Bad macro JSON: {exc}", severity="error")
            return
        if not isinstance(steps, list):
            self.notify("Bad macro: expected a JSON list of steps.", severity="error")
            return
        for number, step in enumerate(steps, start=1):
            if not isinstance(step, dict):
                self._post_notice(f"▸ step {number}: skipped (expected an object, got {type(step).__name__})")
                continue
            tool = str(step.get("tool") or "")
            if not tool:
                continue
            args = step.get("args")
            res = await self.executor.execute(tool, args if isinstance(args, dict) else {})
            self._post_notice(f"▸ {tool}: {res.summary}\n\n{res.output[:1200]}")

    def _run_coro(self, coro, label: str = "Background task") -> Any:
        """Runs a coroutine as a worker that can never take the app down.

        Textual's default `exit_on_error=True` turns any exception in a worker
        into an app crash; here it becomes an inline notice instead.
        """

        async def guarded() -> None:
            try:
                await coro
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._last_error = str(exc)
                self._notify_failure(label, exc)

        return self.run_worker(guarded(), exclusive=False, exit_on_error=False)

    def _notify_failure(self, label: str, exc: BaseException) -> None:
        try:
            self._post_notice(f"✗ {label} failed: {exc}")
        except Exception:
            try:
                self.notify(f"{label} failed: {exc}", severity="error", timeout=5.0)
            except Exception:
                pass

    def _save_config(self) -> None:
        """Saves the settings, minus the one-run CLI overrides the user did not change in the UI."""
        to_save = dict(self.config_data)
        for key, (override, original) in list(self._cli_overrides.items()):
            if self.config_data.get(key) != override:
                del self._cli_overrides[key]  # the user picked something else: that choice is theirs to keep
            elif original is None:
                to_save.pop(key, None)
            else:
                to_save[key] = original
        self.storage.save_config(to_save)

    def _release_busy(self) -> bool:
        """Called by a finishing busy worker: marks the app idle unless a NEWER job has taken over (Esc
        frees the app at once, the cancelled worker's `finally` runs later and must not clear the busy
        flag of the turn the user started in between). Returns True when this worker released it."""
        worker = get_current_worker()
        if self._busy_worker is not None and self._busy_worker is not worker:
            return False
        self._busy_worker = None
        self.is_busy = False
        return True

    def _start_busy_job(self, job, status: str) -> bool:
        """Runs `job()` (an async callable returning an optional follow-up prompt)
        as a busy job: sets `is_busy`, is cancellable with Esc, and refuses to
        overlap an agent turn. Returns False when it could not start."""
        if self.is_busy:
            self.notify(tr("agent_busy"), severity="warning")
            return False
        self.is_busy = True
        self.busy_status = status
        self._sync_ui()

        async def runner() -> None:
            follow_up: str | None = None
            try:
                follow_up = await job()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._last_error = str(exc)
                self._notify_failure(status, exc)
            finally:
                released = self._release_busy()
                if released:
                    self.busy_status = ""
                self._sync_ui()
            if not released:
                return  # superseded: a newer job owns the app now
            if follow_up:
                self._submit_prompt(follow_up)
            else:
                self._drain_queue()

        self._busy_worker = self.run_worker(runner(), exclusive=False, exit_on_error=False, group="rbit-job")
        return True

    def _os_notify(self, text: str) -> None:
        try:
            if os.name == "nt":
                try:
                    import winsound

                    cast(Any, winsound).MessageBeep()
                except Exception:
                    pass
            elif sys.platform == "darwin":
                subprocess.Popen(
                    ["osascript", "-e", f'display notification "{text}" with title "rbit"'],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            else:
                subprocess.Popen(
                    ["notify-send", "rbit", text],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        except Exception:
            pass

    @staticmethod
    def _phrase_is_build(lowered: str) -> bool:
        return lowered.startswith(("начни делать", "реализуй", "исправь", "делай", "fix:", "implement:"))

    async def _build_self_check_message(self, reply: ChatMessage) -> ChatMessage | None:
        """Runs diagnostics + the project's tests over files mutated this turn;
        returns a fix prompt when something is broken."""
        mutated: list[str] = []
        seen: set[str] = set()
        for tc in reply.tool_calls:
            if tc.name not in MUTATING_TOOLS:
                continue
            args = tc.arguments or {}
            raw = args.get("filePath") or args.get("path")
            if not raw:
                continue
            try:
                rel = self.executor.rel_display(self.executor.resolve_path(str(raw)))
            except Exception:
                continue
            if rel not in seen:
                seen.add(rel)
                mutated.append(rel)
        if not mutated:
            return None
        problems: list[str] = []
        for rel in mutated:
            res = await self.executor._tool_diagnostics({"filePath": rel})
            m = re.search(r"(\d+) issues", (res.summary or "").lower())
            if m and int(m.group(1)) > 0:
                problems.append(f"`{rel}` — {res.output[:400]}")
        if not problems and self.config_data.get("test_gate", True):
            code_exts = (".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java")
            if any(rel.endswith(code_exts) for rel in mutated):
                test_cmd = detect_test_command(self.workspace)
                if test_cmd:
                    self.notify(f"Test gate: {test_cmd}", timeout=2.5)
                    res = await self.executor.execute("bash", {"command": test_cmd, "timeout": 300})
                    if not res.ok:
                        tail = "\n".join(res.output.splitlines()[-25:])
                        problems.append(f"Тесты упали (`{test_cmd}`):\n{tail}")
        if not problems:
            return None
        self._post_notice(
            "! Self-check: проблемы в изменённых файлах — запускаю авто-фикс (1 круг):\n\n"
            + "\n\n".join(problems)
        )
        return ChatMessage(
            id=short_id(),
            role="user",
            content=(
                "[auto] Self-check found problems in the files you just changed:\n\n"
                + "\n\n".join(problems)
                + "\n\nFix them. Do not touch unrelated files."
            ),
            agent=self.agent_mode,
        )

    def _show_thinking(self) -> None:
        if self._thinking is not None:
            return
        self._reasoning_acc = ""
        self._thinking = ThinkingIndicator()
        self.query_one("#chat-scroll", ChatScroll).mount(self._thinking)
        self._smart_scroll_end()

    def _settle_thinking(self) -> None:
        """Stops the spinner; keeps a collapsed 'Thought for Ns' line if reasoning arrived."""
        widget = self._thinking
        self._thinking = None
        self._reasoning_acc = ""
        if widget is None:
            return
        if widget.has_reasoning:
            widget.finish()
            self._smart_scroll_end()
            return
        try:
            widget.remove()
        except Exception:
            pass

    def _hide_thinking(self) -> None:
        widget = self._thinking
        self._thinking = None
        if widget is None:
            return
        try:
            widget.remove()
        except Exception:
            pass

    async def _show_reply(self, scroll: ChatScroll, reply: ChatMessage) -> None:
        """Renders the finished answer: finalizes the live card or mounts a fresh one."""
        from .agent import _reply_was_cut_short

        self._set_mascot("error" if _reply_was_cut_short(reply.content or "") else "success", 6.0)
        live_card = self._live_card
        self._live_card = None
        shown = reply
        if self._turn_parts:
            # earlier stretches of the answer are already on screen in their own cards: show only the rest
            content = reply.content or ""
            if self._sealed_text and content.startswith(self._sealed_text):
                shown = copy.copy(reply)
                shown.content = content[len(self._sealed_text):].lstrip("\n")
            for part in self._turn_parts:
                part.part_of = reply.id
        self._turn_parts = []
        if live_card is not None:
            live_card.part_of = reply.id
            await live_card.finalize(shown)
            if scroll.children and scroll.children[-1] is not live_card:
                scroll.move_child(live_card, after=scroll.children[-1])
        elif shown is reply or shown.content.strip():
            final_card = AssistantMessageCard(shown, self.engine.extra_models)
            final_card.part_of = reply.id
            await scroll.mount(final_card)

    @staticmethod
    def _reply_is_rendered(scroll: ChatScroll, reply: ChatMessage) -> bool:
        """True when a mounted card on screen already shows the whole reply text."""
        expected = " ".join((reply.content or "").split())
        texts: list[str] = []
        for card in scroll.children:
            if not isinstance(card, AssistantMessageCard) or (card.msg.id != reply.id and card.part_of != reply.id):
                continue
            try:
                texts.append(getattr(card.query_one(Markdown), "_markdown", "") or "")
            except NoMatches:
                return False
        # the answer may sit in several cards (text between tool calls): together they must show all of it
        return bool(texts) and " ".join(" ".join(texts).split()) == expected

    def _ensure_reply_rendered(self, reply: ChatMessage, attempt: int = 0) -> None:
        """Rebuilds the chat log when the finished answer never reached the screen.

        Reported symptom: after a task ends only the tool cards are visible and the
        answer shows up only after re-opening the session. The reply is always saved
        in the session, so a rebuild (what re-opening does) restores it.
        """
        if self.is_busy or reply not in self.session.messages:
            return  # a new turn owns the view, or the reply was removed on purpose
        try:
            scroll = self.query_one("#chat-scroll", ChatScroll)
        except NoMatches:
            return
        if (reply.content or "").strip() == "" or self._reply_is_rendered(scroll, reply):
            return
        if attempt < 3:
            self.set_timer(0.3, lambda: self._ensure_reply_rendered(reply, attempt + 1))
            return
        self._rebuild_chat_view()
        self.call_after_refresh(self._reveal_turn_result)

    def _smart_scroll_end(self) -> None:
        """Follows new output only while the user is already at the bottom."""
        self.query_one("#chat-scroll", ChatScroll).follow_end()

    def _reveal_turn_result(self) -> None:
        """End of turn: brings the last message back into view.

        Scrolling during the turn is deliberately timid (it must never fight the
        user), but once the turn completes the answer is what they asked for.

        The reply card is mounted from inside the turn worker and then grows over
        several frames (compose → Markdown render → reflow of tables and code
        fences). A fixed set of timers fired before that finished on a long
        session, leaving a blank strip where the answer should be. So the pin
        repeats after every refresh until the geometry itself says the tail is
        visible — bounded by a deadline so it cannot spin forever.
        """
        try:
            scroll = self.query_one("#chat-scroll", ChatScroll)
        except NoMatches:
            return
        scroll.reveal_tail()
        self._reveal_deadline = time.monotonic() + 3.0
        self._reveal_attempts = 0
        self._reveal_last_height = -1.0
        self.call_after_refresh(self._reveal_step)

    def _reveal_step(self) -> None:
        try:
            scroll = self.query_one("#chat-scroll", ChatScroll)
        except NoMatches:
            return
        scroll.reveal_tail()
        self._reveal_attempts += 1

        # `scroll_y >= max_scroll_y` is true the instant we pin, because both are
        # still computed from the pre-reflow layout — treating that as "settled"
        # ended the loop before the answer had grown. Keep going while the
        # content height is still changing, then finish once it is stable.
        height = float(scroll.virtual_size.height)
        grew = height != self._reveal_last_height
        self._reveal_last_height = height
        aligned = scroll.scroll_y >= scroll.max_scroll_y - 1
        if aligned and not grew:
            return
        if self._reveal_attempts >= 240:  # hard stop, ~4s of frames
            return
        if time.monotonic() >= self._reveal_deadline:
            return
        self.call_after_refresh(self._reveal_step)

    def _mark_running_cards_interrupted(self) -> None:
        """Esc cancels the worker mid-tool: its cards would spin as `running` forever."""
        try:
            cards = list(self.query_one("#chat-scroll", ChatScroll).query(ToolCallCard))
        except NoMatches:
            return
        for card in cards:
            rec = card.record
            # Background shells (pid set) keep running on purpose and have their own stop control.
            if rec.status != "running" or rec.pid:
                continue
            rec.status = "error"
            rec.summary = "interrupted"
            card.update_record(rec)

    def _finalize_interrupted(self) -> bool:
        """Persists the partial streamed answer with an `interrupted` marker."""
        self._mark_running_cards_interrupted()
        self._set_mascot("sad", 4.0)
        card = self._live_card
        self._live_card = None
        parts, self._turn_parts = self._turn_parts, []
        if card is None and parts and self._cum_text.strip():
            # stopped between a tool call and the next sentence: keep what was already written
            pending = ChatMessage(
                id=short_id(), role="assistant", content=self._cum_text, agent=self.agent_mode,
                model=self.config_data.get("model", "rbit/smart-local"), duration_s=0.0,
            )
            pending.interrupted = True
            self.session.messages.append(pending)
            self._schedule_save_session()
            return True
        if card is None or not card.msg.content.strip():
            return False
        pending = card.msg
        if parts and self._sealed_text:
            pending.content = self._cum_text or pending.content  # the saved answer is the whole text, not the tail
        pending.interrupted = True
        self.session.messages.append(pending)
        try:
            card.query_one(".assistant-meta", Static).update(card._build_meta_text())
        except Exception:
            pass
        self._schedule_save_session()
        return True

    def _schedule_save_session(self, delay: float = 1.2) -> None:
        """Debounces session writes so streaming chunks do not rewrite disk constantly."""
        session = self.session
        pending = self._save_timer_session
        if self._save_timer is not None:
            self._save_timer.stop()
            if pending is not None and pending is not session:
                # another session's last changes were waiting: write them now, never drop them
                try:
                    self.storage.save_session(pending)
                except Exception:  # noqa: BLE001 - best effort; the normal path logs failures
                    log_exc = logging.getLogger("rbit.app")
                    log_exc.warning("could not save session %s", getattr(pending, "id", "?"), exc_info=True)
        self._save_timer_session = session
        self._save_timer = self.set_timer(max(0.01, delay), lambda: self._flush_save_session(session))

    def _flush_save_session(self, session: Session | None = None) -> None:
        self._save_timer = None
        self._save_timer_session = None
        self._write_session_bg(session if session is not None else self.session)

    @work(thread=True, exclusive=True, group="save-session")
    def _write_session_bg(self, session: Session) -> None:
        """Persists the session off the UI thread.

        `save_session()` serialises the entire session and hits disk (or
        SQLite). On long sessions that stalled the event loop for hundreds of
        milliseconds shortly after every streamed chunk.
        """
        try:
            self.storage.save_session(session)
        except Exception as exc:
            try:
                self.call_from_thread(
                    self.notify,
                    f"\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u0441\u043e\u0445\u0440\u0430\u043d\u0438\u0442\u044c \u0441\u0435\u0441\u0441\u0438\u044e: {exc}",
                    severity="error",
                    timeout=4.0,
                )
            except Exception:
                pass

    def _toggle_last_card(self) -> None:
        scroll = self.query_one("#chat-scroll", ChatScroll)
        cards = list(scroll.query(ToolCallCard))
        if cards:
            cards[-1].expanded = not cards[-1].expanded

    def action_collapse_all_cards(self) -> None:
        scroll = self.query_one("#chat-scroll", ChatScroll)
        collapsed = 0
        for card in scroll.query(ToolCallCard):
            if card.expanded:
                card.expanded = False
                collapsed += 1
        self.notify(f"Collapsed {collapsed} tool card{'s' if collapsed != 1 else ''}.", timeout=2.0)

    # --- Slash Command Router ---
    def _handle_slash_command(self, raw: str) -> bool:
        parts = raw.strip().split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        # Custom project commands (from .rbit/commands) take priority over built-ins.
        custom = self.storage.load_custom_commands()
        custom_name = cmd.lstrip("/")
        if custom_name in custom:
            template = custom[custom_name]["template"]
            prompt = template.replace("{args}", arg) if "{args}" in template else (
                template + (f"\n\n{arg}" if arg else "")
            )
            self._submit_prompt(prompt.strip())
            return True

        if cmd in ("/exit", "/quit", "/q"):
            self.exit()
            return True
        if cmd in ("/models", "/model"):
            self.action_open_models()
            return True
        if cmd in ("/theme", "/themes"):
            self.action_open_themes()
            return True
        if cmd == "/effort":
            if arg:
                self._set_effort(arg)
            else:
                self.action_open_effort()
            return True
        if cmd in ("/sessions", "/session", "/resume"):
            self.action_open_sessions()
            return True
        if cmd == "/new":
            self.action_new_session()
            return True
        if cmd == "/clear":
            self.action_clear_chat()
            return True
        if cmd == "/connect":
            self.action_open_connect()
            return True
        if cmd == "/checkpoint":
            self._cmd_checkpoint(arg)
            return True
        if cmd == "/rewind":
            if self.is_busy:
                self.notify(tr("agent_busy"), severity="warning")
                return True
            self.action_open_checkpoints()
            return True
        if cmd == "/remember":
            self._cmd_remember(arg)
            return True
        if cmd in ("/edit", "/editor"):
            self._run_coro(self._cmd_edit(arg), "/edit")
            return True
        if cmd == "/fix":
            self._start_busy_job(lambda: self._cmd_fix(arg), "Running /fix…")
            return True
        if cmd == "/export":
            self._cmd_export(arg)
            return True
        if cmd == "/doctor":
            self._cmd_doctor()
            return True
        if cmd == "/update":
            self._cmd_update()
            return True
        if cmd in ("/todo", "/todos"):
            if arg:
                self.session.todos.append(TodoItem(id=short_id(), content=arg, status="pending", priority="medium"))
                if self._is_home_state:
                    self._sidebar_override_on_home = True
                self.storage.save_session(self.session)
                self._sync_ui()
                self.notify(f"Todo added: {arg}", timeout=2.0)
            else:
                self.action_open_todos()
            return True
        if cmd == "/pin":
            self._cmd_pin()
            return True
        if cmd == "/test":
            self._start_busy_job(lambda: self._cmd_test(arg), "Running /test…")
            return True
        if cmd in ("/cost", "/usage", "/status", "/permissions", "/agents", "/provider", "/hooks"):
            self._cmd_info(cmd, arg)
            return True
        if cmd == "/plan":
            self._cmd_plan(arg)
            return True
        if cmd == "/execute":
            self._cmd_execute(arg)
            return True
        if cmd == "/bug":
            self._cmd_bug(arg)
            return True
        if cmd == "/review":
            self._cmd_review()
            return True
        if cmd == "/explain":
            self._cmd_explain(arg)
            return True
        if cmd == "/deps":
            self._cmd_deps()
            return True
        if cmd in ("/mcp", "/mcp-servers"):
            self._cmd_mcp(arg)
            return True
        if cmd == "/continue":
            # Already a `@work` method: calling it starts the worker. Wrapping the
            # returned Worker in `run_worker` raised WorkerFailed and crashed the app.
            self._cmd_continue_session(arg)
            return True
        if cmd in ("/skill", "/skills"):
            self._cmd_skill(arg)
            return True
        if cmd == "/macro":
            async def _macro_job() -> None:
                await self._cmd_macro(arg)

            self._start_busy_job(_macro_job, "Running /macro…")
            return True
        if cmd == "/undoturn":
            self._cmd_undo_turn()
            return True
        if cmd in ("/history", "/hist"):
            self.action_history_search()
            return True
        if cmd == "/undo":
            self._cmd_undo()
            return True
        if cmd == "/redo":
            self._cmd_redo()
            return True
        if cmd == "/diff":
            self._cmd_diff()
            return True
        if cmd == "/mascot":
            self._toggle_mascot(arg)
            return True
        if cmd == "/plans":
            self._cmd_plans(arg)
            return True
        if cmd == "/compact":
            self._cmd_compact()
            return True
        if cmd == "/retry":
            self._cmd_retry()
            return True
        if cmd == "/fork":
            self._cmd_fork(arg)
            return True
        if cmd == "/commit":
            self._cmd_commit(arg)
            return True
        if cmd == "/search":
            self.action_search_session(arg)
            return True
        if cmd == "/copy":
            self.action_copy_last(arg)
            return True
        if cmd == "/init":
            self._submit_prompt("Проанализируй структуру этого проекта и создай стартовый Todo-план")
            return True
        if cmd == "/help":
            self._cmd_help()
            return True
        return False

    # --- Plan / Execute / Bug workflows ---

    def _cmd_plan(self, arg: str) -> None:
        """`/plan <task>` - investigate and produce a plan, changing nothing.

        Forcing Plan mode here (instead of relying on phrase detection) means the
        agent physically cannot call `write`/`edit`: those tools are disabled in
        that mode, so an accidental mutation is impossible rather than unlikely.
        """
        task = arg.strip()
        self.agent_mode = "plan"
        self._sync_ui()
        if not task:
            self._post_notice(
                "**Plan mode.** Describe the task and rbit will investigate and "
                "save a plan file in `.rbit/plans/`, without touching your code. "
                "`/plans` lists the plans, `/execute` runs the latest one."
            )
            return
        self._submit_prompt(
            "Составь план выполнения задачи, НЕ изменяя файлы проекта. "
            "Сначала исследуй код (read/grep/symbols), затем сохрани план ФАЙЛОМ через инструмент `plan` "
            "(Markdown, шаги чек-листом `- [ ]`) и НЕ вставляй план в чат: в ответе только путь к файлу "
            "и 2-4 строки сути. Если нужен выбор пользователя - задай один вопрос инструментом `question`."
            "\n\nЗадача: " + task
        )

    def _cmd_execute(self, arg: str) -> None:
        """`/execute [task]` - run the agreed plan in Build mode."""
        self.agent_mode = "build"
        self._sync_ui()
        if arg.strip():
            self._submit_prompt(arg.strip())
            return
        # No explicit task: the newest saved plan file, else the agent's own last answer.
        plans_dir = self.workspace / ".rbit" / "plans"
        saved = sorted(plans_dir.glob("*.md"), reverse=True) if plans_dir.is_dir() else []
        if saved:
            self._submit_prompt(
                f"Выполни план из файла .rbit/plans/{saved[0].name} в Build-режиме, шаг за шагом: "
                "прочитай его инструментом `plan` (action=read), отмечай пункты в todo и по ходу правь "
                "чек-лист в файле, если план меняется."
            )
            return
        last_plan = ""
        for message in reversed(self.session.messages):
            if message.role == "assistant" and message.content.strip():
                last_plan = message.content.strip()
                break
        if not last_plan:
            self.notify(
                "No plan to execute yet - run /plan <task> first.", severity="warning"
            )
            return
        self._submit_prompt(
            "Выполни этот план в Build-режиме, шаг за шагом, и отметь пункты в todo:"
            "\n\n" + last_plan[:4000]
        )

    def _cmd_bug(self, arg: str) -> None:
        """`/bug <symptom>` - reproduce, isolate with git bisect, then fix."""
        symptom = arg.strip()
        if not symptom:
            self.notify(tr("usage_bug"), severity="warning")
            return
        self.agent_mode = "build"
        self._sync_ui()
        self._submit_prompt(
            "Найди и исправь баг. Работай по шагам и не заявляй об успехе без проверки:\n"
            "1. Воспроизведи проблему (запусти тесты/команду) и зафиксируй точную ошибку.\n"
            "2. Найди минимальное место в коде и объясни причину.\n"
            "3. Исправь и докажи фикс тестом, который падал до и проходит после.\n"
            "4. Если виноват конкретный коммит - используй инструмент `git` с "
            "action=`bisect`, проверяя каждый чекаут.\n"
            "5. В конце дай короткий итог: причина, фикс, как проверено.\n\n"
            "Симптом: " + symptom
        )

    def _cmd_checkpoint(self, label: str) -> None:
        meta = self.executor.create_checkpoint(label or f"Step {len(self.session.messages) + 1}")
        note = f"✓ Saved checkpoint `{meta.label}` ({meta.file_count} files, id `{meta.id}`). Use `/rewind` anytime."
        if self._is_home_state:
            self.notify(note, timeout=3.0)
        else:
            self._post_notice(note)
        self._sync_ui()

    def _cmd_remember(self, rule: str) -> None:
        if not rule:
            mem = self.storage.load_project_memory()
            if mem:
                self._post_notice(f"# Project Memory (.rbit/memory.md)\n{mem}")
            else:
                self.notify("Usage: /remember <persistent rule for this project>", timeout=3.0)
            return
        path = self.storage.append_memory_rule(rule)
        msg = f"✓ Saved project rule to `{self.executor.rel_display(path)}`: {rule}"
        if self._is_home_state:
            self.notify(msg, timeout=3.0)
        else:
            self._post_notice(msg)

    def _cmd_export(self, arg: str) -> None:
        arg = arg.strip()
        out_path: Path | None = None
        try:
            if arg:
                if "\x00" in arg:
                    raise ValueError("path contains a NUL character")
                candidate = (self.workspace / arg).resolve()
                try:
                    candidate.relative_to(self.workspace)
                except ValueError:
                    raise ValueError("export path must stay inside the workspace") from None
                if candidate.is_dir():
                    candidate = candidate / f"rbit-session-{self.session.id}.md"
                candidate.parent.mkdir(parents=True, exist_ok=True)
                out_path = candidate
            saved = self.storage.export_session_markdown(self.session, out_path)
        except (OSError, ValueError) as exc:
            self.notify(f"Export failed: {exc}", severity="error", timeout=5.0)
            return
        rel = self.executor.rel_display(saved)
        msg = f"✓ Exported session Markdown to `{rel}`"
        if self._is_home_state:
            self.notify(msg, timeout=3.0)
        else:
            self._post_notice(msg)

    @work(exclusive=True, group="update-check")
    async def _check_for_updates_on_startup(self) -> None:
        from .updater import check_github_update

        info = await check_github_update()
        if not info:
            return
        self._available_update = info
        try:
            banner = self.query_one("#update-banner", Static)
            banner.update(
                f"Доступно обновление rbit v{info.latest} (сейчас v{info.current}) — введите /update"
            )
            banner.add_class("visible")
        except NoMatches:
            pass
        self.notify(
            f"Доступна новая версия rbit v{info.latest} — введите /update",
            title="Обновление",
            timeout=8.0,
        )

    @work(exclusive=True, group="self-update")
    async def _cmd_update(self) -> None:
        from .updater import perform_update

        self._post_notice("Проверяю и устанавливаю обновление rbit с GitHub…")
        ok, msg = await perform_update()
        if ok:
            try:
                self.query_one("#update-banner", Static).remove_class("visible")
            except NoMatches:
                pass
            self._post_notice(msg)
            self.notify("Обновление завершено", timeout=4.0)
        else:
            self._post_notice(msg)
            self.notify("Не удалось обновить rbit", severity="error", timeout=5.0)

    def _cmd_doctor(self) -> None:
        api_ok = (
            "Configured"
            if (self.config_data.get("api_key") or "").strip()
            else "Not set (using rbit Smart Agent)"
        )
        ollama_cnt = len(self.engine.extra_models)
        cp_cnt = self.storage.checkpoint_count()
        mem_ok = "Present" if self.storage.memory_path.exists() else "Empty"
        from rbit.rules import discover_instruction_sources

        found = discover_instruction_sources(self.workspace, self.config_data)
        rules_txt = ", ".join(found) if found else "none"
        lag = self.ui_lag_stats
        if lag["count"]:
            lag_txt = (
                f"worst {lag['worst_ms']:.0f} ms, avg {lag['avg_ms']:.0f} ms "
                f"({int(lag['count'])} stall(s) > {LAG_WARN_MS:.0f} ms)"
            )
        else:
            lag_txt = f"none above {LAG_WARN_MS:.0f} ms"
        report = (
            f"# rbit Doctor v{__version__}\n"
            f"  • Python / OS   : {sys.version.split()[0]} "
            f"({platform.system()} {platform.release()})\n"
            f"  • Workspace     : {self.workspace}\n"
            f"  • Git Branch    : {self.git_branch or '(not a git repo)'}\n"
            f"  • Active Model  : {self.config_data.get('model')}\n"
            f"  • Remote API    : {api_ok} ({self.config_data.get('api_base')})\n"
            f"  • Local Ollama  : {ollama_cnt} local models detected\n"
            f"  • Checkpoints   : {cp_cnt} snapshots · Memory: {mem_ok}\n"
            f"  \u2022 UI Lag        : {lag_txt}\n"
            f"  \u2022 Instructions  : {rules_txt}\n"
            f"  \u2022 Audit log     : {self.audit.dir}"
        )
        self._post_notice(report)

    def _cmd_undo(self) -> None:
        if self.is_busy:  # reverting files under a running agent breaks its next edit
            self.notify(tr("agent_busy"), severity="warning")
            return
        msg = self.executor.undo_last()
        self.storage.save_session(self.session)
        if self._is_home_state:
            self.notify(msg, timeout=2.5)
        else:
            self._post_notice(f"↺ {msg}")
        self._sync_ui()

    def _cmd_redo(self) -> None:
        if self.is_busy:
            self.notify(tr("agent_busy"), severity="warning")
            return
        msg = self.executor.redo_last()
        self.storage.save_session(self.session)
        if self._is_home_state:
            self.notify(msg, timeout=2.5)
        else:
            self._post_notice(f"↻ {msg}")
        self._sync_ui()

    def _cmd_plans(self, arg: str = "") -> None:
        """`/plans` lists the plan files the agent saved in `.rbit/plans/`; `/plans 2` opens the second."""
        plans_dir = self.workspace / ".rbit" / "plans"
        files = sorted(plans_dir.glob("*.md"), reverse=True) if plans_dir.is_dir() else []
        if not files:
            self._post_notice("No saved plans yet. In Plan mode the agent writes them to .rbit/plans/.")
            return
        choice = arg.strip()
        if choice:
            target = None
            if choice.isdigit() and 1 <= int(choice) <= len(files):
                target = files[int(choice) - 1]
            else:
                target = next((f for f in files if f.name == choice or f.stem == choice), None)
            if target is None:
                self._post_notice(f"No plan `{choice}`. Run /plans to list them.")
                return
            try:
                self.push_screen(PlanViewerModal(target.name, target.read_text(encoding="utf-8", errors="replace")))
            except OSError as exc:
                self._post_notice(f"Cannot read {target.name}: {exc}")
            return
        lines = ["# Saved plans (newest first):"]
        lines += [f"  {i}. .rbit/plans/{f.name}" for i, f in enumerate(files[:10], 1)]
        lines.append("Open one with /plans <number>.")
        self._post_notice("\n".join(lines))

    def _cmd_diff(self) -> None:
        if not self.session.modified_files:
            self._post_notice("No modified files in the current session.")
            return
        lines = ["# Modified Files:"]
        for rel, st in self.session.modified_files.items():
            lines.append(f"  • {rel}  (+{st.added} / -{st.removed})")
        self._post_notice("\n".join(lines))

    def _cmd_compact(self) -> None:
        if self.is_busy:
            self.notify(tr("agent_busy"), severity="warning")
            return
        if len(self.session.messages) <= 2:
            self.notify("Context is already compact.", timeout=2.0)
            return
        self._start_compact()

    def _start_compact(self) -> None:
        # Mark busy synchronously: the worker body only starts on the next loop
        # iteration, and a prompt submitted in between must be queued.
        self.is_busy = True
        self.busy_status = "Compacting context into a handoff summary..."
        self._busy_worker = self._compact_context()

    @work(exclusive=True, group="rbit-compact")
    async def _compact_context(self) -> None:
        session = self.session
        count = len(session.messages)
        older = list(session.messages[:-2])
        pinned = [m for m in older if m.pinned]
        self.is_busy = True
        self.busy_status = "Compacting context into a handoff summary..."
        self._sync_ui()
        try:
            try:
                summary_text = await self.engine.summarize_session(
                    older, self.config_data.get("model", "rbit/smart-local")
                )
            except Exception as exc:
                summary_text = self.engine._heuristic_summary(older) + f"\n\n(LLM summary failed: {exc})"

            compacted_cost = round(sum(max(0.0, float(m.cost_usd or 0.0)) for m in older if not m.pinned), 6)
            compacted_priced = any(m.cost_priced for m in older if not m.pinned)
            summary_msg = ChatMessage(
                id=short_id(),
                role="assistant",
                content=(
                    f"**[Compacted]** {count - 2} earlier message(s) → handoff summary\n\n{summary_text}"
                ),
                agent=self.agent_mode,
                model=self.config_data.get("model", "rbit/smart-local"),
                tokens=max(24, count_tokens(summary_text)),
                cost_usd=compacted_cost,
                cost_priced=compacted_priced,
            )
            # Pinned messages survive compaction.
            session.messages = [summary_msg, *pinned, *session.messages[-2:]]
            session.last_context_tokens = self.engine.estimate_request_tokens(session, agent_mode=self.agent_mode)
            self.storage.save_session(session)
            if session is self.session:
                self._rebuild_chat_view()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._last_error = str(exc)
            self._notify_failure("Compaction", exc)
        finally:
            if self._release_busy():
                self.busy_status = ""
            self._sync_ui()
            self._drain_queue()

    def action_retry_last(self) -> None:
        self._cmd_retry()

    def _cmd_retry(self) -> None:
        if self.is_busy:
            self.notify(tr("agent_busy"), severity="warning")
            return
        msgs = self.session.messages
        # Skip the "[auto] Self-check ..." follow-up the app writes itself: retrying must resend what
        # the user actually asked, not re-run the fix-up with the original request gone from history.
        idx = next(
            (
                i
                for i in range(len(msgs) - 1, -1, -1)
                if msgs[i].role == "user" and not msgs[i].content.startswith("[auto]")
            ),
            None,
        )
        if idx is None:
            self.notify(tr("nothing_retry"), severity="warning")
            return
        user_msg = msgs[idx]
        allowed, budget_msg = self.budget.check(self.config_data.get("model", ""))
        if not allowed:  # a retry is a paid turn like any other
            self.notify(budget_msg, severity="error", timeout=8.0)
            self._post_notice(f"Budget guard blocked this turn. {budget_msg}")
            return
        self.session.messages = msgs[: idx + 1]
        self.storage.save_session(self.session)
        self._rebuild_chat_view()
        self.is_busy = True
        self.busy_status = "Retrying last prompt..."
        self._sync_ui()
        self._busy_worker = self._execute_agent_turn(user_msg)

    def _cmd_fork(self, arg: str) -> None:
        if self.is_busy:
            self.notify(tr("agent_busy"), severity="warning")
            return
        msgs = self.session.messages
        if not msgs:
            self.notify(tr("nothing_fork"), severity="warning")
            return
        upto = len(msgs)
        if arg.strip():
            try:
                upto = max(1, min(len(msgs), int(arg.strip())))
            except ValueError:
                self.notify(tr("usage_fork"), timeout=3.0)
                return
        forked = Session(title=(self.session.title[:40] + " (fork)"))
        forked.messages = [ChatMessage.from_dict(m.to_dict()) for m in msgs[:upto]]
        forked.todos = [TodoItem.from_dict(t.to_dict()) for t in self.session.todos]
        forked.modified_files = {
            k: FileChangeStat.from_dict(v.to_dict()) for k, v in self.session.modified_files.items()
        }
        self._load_session_into_ui(forked)
        self.storage.save_session(forked)
        self._sync_ui()
        self.notify(f"Forked {upto} message(s) into new session {forked.id}.", timeout=3.0)

    def _cmd_commit(self, arg: str) -> None:
        token = arg.strip().lower()
        if self.is_busy and token not in ("cancel", "no", "abort"):
            self.notify(tr("agent_busy"), severity="warning")
            return
        if token in ("yes", "y", "confirm", "apply"):
            if not self._pending_commit:
                self.notify(tr("no_pending_commit"), timeout=2.5)
                return
            self._run_commit_apply()
            return
        if token in ("cancel", "no", "abort"):
            self._pending_commit = ""
            self.notify("Commit cancelled.", timeout=2.0)
            return
        if arg.strip():
            self._pending_commit = arg.strip()
            self.notify("Custom message staged. Send /commit yes to apply it.", timeout=3.0)
            return
        self._draft_commit()

    @work(exclusive=True, group="rbit-commit")
    async def _draft_commit(self) -> None:
        skip_state = ("--", ".", ":(exclude).rbit")  # rbit's own state is never part of a commit
        status = await self.engine._run_git("status", "--short", *skip_state)
        unstaged_stat = await self.engine._run_git("diff", "--stat", *skip_state)
        staged_stat = await self.engine._run_git("diff", "--staged", "--stat", *skip_state)
        unstaged = await self.engine._run_git("diff", *skip_state)
        staged = await self.engine._run_git("diff", "--staged", *skip_state)
        if not status.strip() and not unstaged.strip() and not staged.strip():
            self.notify(tr("nothing_commit"), timeout=2.5)
            return
        stat = "\n".join(part for part in (unstaged_stat, staged_stat) if part) or status
        diff = "\n".join(part for part in (unstaged, staged) if part) or status
        message = await self.engine.draft_commit_message(
            stat, diff, self.config_data.get("model", "rbit/smart-local")
        )
        self._pending_commit = message
        preview = "\n".join(f"  {line}" for line in message.splitlines())
        self._post_notice(
            "# Proposed commit message\n\n"
            f"{preview}\n\n"
            "Send `/commit yes` to stage all changes and commit, "
            "`/commit <your message>` to replace it, or `/commit cancel` to abort."
        )
        self._sync_ui()

    @work(exclusive=True, group="rbit-commit")
    async def _run_commit_apply(self) -> None:
        message = self._pending_commit
        if not message:
            return
        code, out = await self.engine._run_git_full("add", "-A", "--", ".", ":(exclude).rbit")  # never commit rbit's own state (config, sessions)
        if code != 0:
            self._post_notice(f"git add failed:\n```text\n{out[:500]}\n```")
            return
        code, out = await self.engine._run_git_full("commit", "-m", message)
        if code != 0:
            self._post_notice(f"git commit failed:\n```text\n{out[:500]}\n```")
            return
        self._pending_commit = ""
        subject = message.splitlines()[0] if message else "(empty)"
        detail = out.splitlines()[0] if out else ""
        self._post_notice(f"Committed: `{subject}`\n{detail}")
        self._sync_ui()

    def _cmd_help(self) -> None:
        self.push_screen(HelpModal())

    def action_show_help(self) -> None:
        self.push_screen(HelpModal())

    # --- Prompt Submission, Bang Shell & Agent Execution ---
    @on(Input.Submitted, "#prompt-input")
    def _on_input_submitted(self, event: Input.Submitted) -> None:
        popup = self.query_one(AutocompletePopup)
        raw = event.value.strip()
        # A pending debounced @-completion must not resurrect the popup after submit.
        self._cancel_file_completion()
        if popup.display and not raw:
            popup.display = False  # nothing typed: a stale popup must not insert a file
        if popup.display:
            accepted = popup.accept_highlighted()
            if accepted and accepted[0] == "file":
                typed = trailing_at_query(event.value)
                if typed is not None and typed == accepted[1].replace("\\", "/"):
                    popup.display = False  # token already typed in full — submit as is
                else:
                    # A path is only part of a prompt, so filling it in (and
                    # staying in the input) is exactly right here.
                    self._apply_completion(*accepted)
                    return
            elif (
                accepted
                and accepted[0] == "slash"
                and len(raw) > 1
                and accepted[1].startswith(raw)
            ):
                # A slash command is a complete action, not an argument: pressing
                # Enter on `/eff` must open the effort menu right away instead of
                # only rewriting the input to `/effort` and waiting for a second
                # Enter. A bare `/` stays a no-op so it cannot fire the first
                # match by accident.
                popup.display = False
                raw = accepted[1]
            else:
                popup.display = False

        if not raw:
            self._toggle_last_card()
            return

        event.input.value = ""
        self.prompt_history.append(raw)
        self.history_cursor = -1

        if raw.startswith("!"):
            if self.is_busy:
                event.input.value = raw  # keep what was typed: it was cleared a few lines above
                self.notify(tr("agent_busy"), severity="warning")
                return
            cmd_str = raw[1:].strip()
            if cmd_str:
                self._busy_worker = self._execute_bang_command(cmd_str)
            return

        if raw.startswith("/") and self._handle_slash_command(raw):
            return

        self._submit_prompt(raw)

    @work(exclusive=True, group="rbit-bang")
    async def _execute_bang_command(self, cmd_str: str) -> None:
        """Executes !<command> directly in the session feed without calling an LLM."""
        self._has_inline_notices = True
        self.is_busy = True
        self.busy_status = f"Running ! {cmd_str}"
        self._sync_ui()

        scroll = self.query_one("#chat-scroll", ChatScroll)
        rec = ToolCallRecord(
            id=short_id(),
            name="bash",
            arguments={"command": cmd_str, "bang": True},
            status="running",
            summary="running...",
        )
        card = ToolCallCard(rec)
        scroll.mount(card)
        scroll.pin_to_end()

        try:
            res = await self.executor.execute_bang_shell(cmd_str)
            rec.status = "success" if res.ok else "error"
            rec.summary = res.summary
            rec.output = res.output
            rec.duration_ms = res.duration_ms
            card.update_record(rec)
        except asyncio.CancelledError:
            if rec.status == "running":
                rec.status = "error"
                rec.summary = "interrupted"
                card.update_record(rec)
            raise
        except Exception as exc:
            rec.status = "error"
            rec.summary = f"failed: {exc}"
            card.update_record(rec)
        finally:
            if self._release_busy():
                self.busy_status = ""
            self._sync_ui()
            scroll.pin_to_end()
            self._drain_queue()

    def _submit_prompt(self, raw_text: str) -> None:
        # Phrase-based mode switch: planning words route the turn to Plan mode.
        lowered = raw_text.lower()
        if lowered.startswith(("спланируй", "составь план", "план:", "plan:")) and self.agent_mode != "plan":
            self.agent_mode = "plan"
            self.notify(tr("plan_by_phrase"), timeout=2.0)
        elif self._phrase_is_build(lowered) and self.agent_mode != "build":
            self.agent_mode = "build"
            self.notify(tr("build_by_phrase"), timeout=2.0)

        # Budget guard: a hard stop happens *before* the paid call, never after.
        allowed, budget_msg = self.budget.check(self.config_data.get("model", ""))
        if not allowed:
            self.notify(budget_msg, severity="error", timeout=8.0)
            self._post_notice(f"Budget guard blocked this turn. {budget_msg}")
            return
        threshold = self.budget.threshold_message(self.config_data.get("model", ""))
        if threshold:
            self.notify(threshold, timeout=5.0)

        if self.is_busy:
            # Prompt queue: let the user type the next task while the agent works;
            # it is dispatched automatically when the current turn finishes.
            self._queued_prompts.append(raw_text)
            preview = raw_text.strip().replace("\n", " ")[:40]
            self.notify(tr("queued", preview=preview), timeout=3.0)
            self._sync_ui()
            return

        attachments = parse_at_refs(raw_text)
        valid_attachments = []
        for rel in attachments:
            if rel in VIRTUAL_ATTACHMENTS:
                valid_attachments.append(rel)
                continue
            target = re.sub(r"#L\d+(?:-L?\d+)?$", "", rel, flags=re.IGNORECASE) or rel
            try:
                if self.executor.resolve_path(target).exists():
                    valid_attachments.append(rel)
            except (OSError, ValueError):
                continue

        if len(self.session.messages) == 0 and self.session.title in ("New Session", "Новая сессия"):
            # a stop-gap title (whitespace squeezed: a multi-line prompt must not break the header); the LLM
            # title replaces it at the end of the turn while it is still this and was not renamed
            self.session.title = " ".join(raw_text.split())[:44] or self.session.title
            self._provisional_titles[self.session.id] = self.session.title

        user_msg = ChatMessage(
            id=short_id(),
            role="user",
            content=raw_text,
            agent=self.agent_mode,
            attachments=valid_attachments,
        )
        self.session.messages.append(user_msg)
        self.storage.save_session(self.session)

        self.is_busy = True
        self.busy_status = "Thinking..."
        self._sync_ui()

        scroll = self.query_one("#chat-scroll", ChatScroll)
        scroll.mount(UserMessageCard(user_msg))
        # A fresh turn always re-engages auto-follow: the user just asked for
        # something, so they want to watch it happen even if they had scrolled
        # up to re-read an earlier answer.
        scroll.pin_to_end(force=True)

        # Track the worker so Esc cancels exactly this turn (not a stale one).
        self._busy_worker = self._execute_agent_turn(user_msg)

    @work(exclusive=True, group="rbit-turn")
    async def _execute_agent_turn(self, user_msg: ChatMessage) -> None:
        scroll = self.query_one("#chat-scroll", ChatScroll)
        self._turn_undo_mark = len(self.executor.undo_stack)
        import time as _time

        self._turn_started = _time.monotonic()
        self._stream_chars = 0
        # Bind the turn to the session it started with, so a mid-turn session
        # switch can never route the reply into the wrong session.
        session = self.session
        self._files_at_turn_start = dict(session.modified_files)
        model_id = self.config_data.get("model", "rbit/smart-local")
        self._live_card = None
        self._turn_parts = []
        self._sealed_text = ""
        self._cum_text = ""
        self._tools_running = 0
        self._last_activity = _time.monotonic()
        self._interrupted_turn = False
        session.finished = False
        self._schedule_save_session(delay=0.05)

        quiet = bool(self.config_data.get("quiet"))
        last_reply: ChatMessage | None = None

        async def on_tool_start(rec: ToolCallRecord) -> None:
            self._tools_running += 1
            self._settle_thinking()
            if quiet:
                return
            card = ToolCallCard(rec)
            self._tool_widgets[rec.id] = card
            # Chronological log: whatever the model wrote before this call is sealed in place, and the
            # tool card goes below it. The next sentence starts a new card under the tools, so text
            # never jumps above or below the work it belongs to.
            if self._live_card is not None:
                sealed = self._live_card
                self._live_card = None
                await sealed.seal()
                self._turn_parts.append(sealed)
                self._sealed_text = self._cum_text
            if self._thinking is not None:
                await scroll.mount(card, before=self._thinking)
            else:
                await scroll.mount(card)
            self._smart_scroll_end()

        async def on_tool_end(rec: ToolCallRecord) -> None:
            self._tools_running = max(0, self._tools_running - 1)
            card = self._tool_widgets.get(rec.id)
            if card is not None:
                card.update_record(rec)
            self._sync_ui()
            self._smart_scroll_end()

        async def on_status(status_text: str) -> None:
            self.busy_status = status_text
            self._sync_ui()

        async def on_thinking(active: bool) -> None:
            if active:
                self._show_thinking()
            else:
                self._settle_thinking()

        async def on_reasoning_chunk(piece: str) -> None:
            ind = self._thinking
            if ind is None:
                return
            self._reasoning_acc += piece
            ind.set_reasoning(self._reasoning_acc)

        async def on_stream_chunk(partial_md: str) -> None:
            self._cum_text = partial_md
            # the stream text is cumulative over all steps: this card shows only what came after the last seal
            if self._sealed_text and partial_md.startswith(self._sealed_text):
                partial_md = partial_md[len(self._sealed_text):].lstrip("\n")
            if self._live_card is None and not partial_md.strip():
                return
            if self._live_card is None:
                self._settle_thinking()
                draft = ChatMessage(
                    id=short_id(),
                    role="assistant",
                    content=partial_md,
                    agent=self.agent_mode,
                    model=model_id,
                    duration_s=0.0,
                )
                self._live_card = AssistantMessageCard(
                    draft, self.engine.extra_models, live=True
                )
                if self._thinking is not None:
                    await scroll.mount(self._live_card, before=self._thinking)
                else:
                    await scroll.mount(self._live_card)
            else:
                await self._live_card.update_stream(partial_md)
            self._stream_chars = len(partial_md)
            self._smart_scroll_end()

        async def run_engine_once(msg: ChatMessage) -> ChatMessage:
            return await self.engine.run_turn(
                session=session,
                user_msg=msg,
                agent_mode=self.agent_mode,
                model_id=model_id,
                on_tool_start=on_tool_start,
                on_tool_end=on_tool_end,
                on_status=on_status,
                on_stream_chunk=on_stream_chunk,
                on_thinking=on_thinking,
                on_reasoning_chunk=on_reasoning_chunk,
            )

        try:
            # Context-overflow resilience: when the provider rejects the request
            # because the conversation no longer fits, compact once and retry.
            compact_retried = False
            while True:
                msg_count_before = len(session.messages)
                try:
                    reply = await run_engine_once(user_msg)
                    if len(session.messages) < msg_count_before:
                        self._rebuild_chat_view()
                    break
                except Exception as exc:
                    if compact_retried or not self.config_data.get("auto_compact", True):
                        raise
                    if len(session.messages) <= 8 or not self._is_context_overflow_error(exc):
                        raise
                    compact_retried = True
                    self._post_notice(tr("context_overflow"))
                    older = list(session.messages[:-2])
                    if not older:
                        raise
                    pinned_older = [m for m in older if m.pinned]
                    summary_text = await self.engine.summarize_session(older, model_id)
                    summary_msg = ChatMessage(
                        id=short_id(),
                        role="assistant",
                        content=(
                            f"**[Compacted]** {len(older)} message(s) → handoff summary\n\n{summary_text}"
                        ),
                        agent=self.agent_mode,
                        model=model_id,
                        tokens=max(24, count_tokens(summary_text)),
                    )
                    session.messages = [summary_msg, *pinned_older, *session.messages[-2:]]
                    self.storage.save_session(session)
                    self._rebuild_chat_view()
            if self._interrupted_turn:
                self._live_card = None
                return
            session.messages.append(reply)
            last_reply = reply
            self._schedule_save_session(delay=0.05)
            await self._show_reply(scroll, reply)
            self._smart_scroll_end()

            # Self-check: diagnostics over files mutated this turn; a single
            # automatic fix round when something is broken.
            if (
                self.config_data.get("self_check", True)
                and not self._auto_fix_round
                and any(tc.name in MUTATING_TOOLS for tc in reply.tool_calls)
            ):
                fix_msg = await self._build_self_check_message(reply)
                if fix_msg is not None:
                    self._auto_fix_round = True
                    try:
                        session.messages.append(fix_msg)
                        self._schedule_save_session(delay=0.05)
                        scroll.mount(UserMessageCard(fix_msg))
                        self._smart_scroll_end()
                        fix_reply = await run_engine_once(fix_msg)
                        if not self._interrupted_turn:
                            session.messages.append(fix_reply)
                            last_reply = fix_reply
                            self._schedule_save_session(delay=0.05)
                            await self._show_reply(scroll, fix_reply)
                            self._smart_scroll_end()
                    finally:
                        self._auto_fix_round = False
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._last_error = str(exc)
            lowered = str(exc).lower()
            hint = ""
            if any(k in lowered for k in ("401", "403", "api key", "unauthorized", "connect")):
                hint = " Check the provider with `/connect`."
            self._post_notice(f"✗ Error: {exc}\n\nPress `Ctrl+R` to retry the last prompt.{hint}")
        finally:
            self._settle_thinking()
            session.finished = True
            self._schedule_save_session(delay=0.05)
            released = self._release_busy()
            if released:
                self.busy_status = ""
            # A superseded worker (Esc, then a newer turn) must not re-submit the queue behind its back.
            queued = self._queued_prompts.pop(0) if released and self._queued_prompts else None
            self._sync_ui()
            # The turn is over: whatever the model produced last is the thing the
            # user is waiting to read. Re-attach and pin after the final reflow,
            # so a reply that arrived while the user was scrolled up (or while
            # tool cards were still growing) still ends up on screen.
            if not self._interrupted_turn:
                self.call_after_refresh(self._reveal_turn_result)
                if last_reply is not None:
                    # Safety net: the answer is already saved in the session, so if
                    # its card failed to render, rebuild the log exactly as a
                    # re-open of the session would.
                    self.set_timer(0.4, lambda r=last_reply: self._ensure_reply_rendered(r))
            if self.config_data.get("notify_done", True) and getattr(self, "_turn_started", 0):
                import time as _time

                if _time.monotonic() - self._turn_started > 30:
                    self._os_notify(tr("turn_done"))
            changed_files = {
                rel: st
                for rel, st in session.modified_files.items()
                if getattr(self, "_files_at_turn_start", {}).get(rel) != st
            }
            # One changed file is already on its edit card and in the sidebar: only recap several.
            if len(changed_files) > 1 and self.config_data.get("turn_recap", True):
                lines = ["Files changed this turn:"]
                for rel, st in list(changed_files.items())[-12:]:
                    lines.append(f"  • {rel}  [+{st.added} -{st.removed}]")
                self._post_notice("\n".join(lines))
            if queued:
                self.call_after_refresh(self._submit_prompt, queued)
            elif self.config_data.get("auto_title", True) and len(session.messages) <= 2 and (
                session.title in ("New Session", "Новая сессия")
                or session.title == self._provisional_titles.get(session.id)  # (it was set by the first prompt, so it was never "New Session" any more)
            ):
                first_user = next((m.content for m in session.messages if m.role == "user"), "")
                if first_user and not first_user.startswith(("/", "!")):
                    self._run_coro(self._auto_title(session, first_user))
                else:
                    self._maybe_auto_compact(model_id)
            else:
                self._maybe_auto_compact(model_id)
            if len(session.messages) > 2 or not self.config_data.get("auto_title", True):
                self._provisional_titles.pop(session.id, None)  # the stop-gap can no longer be replaced
            if self.config_data.get("auto_memory", True) and not getattr(self, "_auto_fix_round", False):
                self._run_coro(self._auto_memory(session))

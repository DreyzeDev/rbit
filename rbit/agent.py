"""Dual-mode rbit Agent Engine: Real OpenAI-compatible SSE Streaming API + Built-in Smart Agent + Ollama Discovery."""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import random
import re
import signal
import sys
import subprocess
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

from .gitsafe import safe_git, subcommand
from .i18n import tr_cfg
from .models import (
    ChatMessage,
    ModelInfo,
    Session,
    ToolCallRecord,
    count_tokens,
    default_max_output_tokens,
    get_model_info,
    infer_priced,
    short_id,
)
from .errors import RETRYABLE_STATUSES, parse_provider_error
from .toolargs import load_tool_args
from .router import apply_live_route, failover_candidates, role_models, router_enabled
from .rules import load_rules
from . import sandbox
from .envscrub import sanitized_env
from .usage import BUDGET_CONFIG_KEYS, BudgetGuard, UsageLedger, estimate_cost, extract_provider_cost, normalize_budget_mode, split_usage
from .skills import load_skills, skills_prompt
from .storage import StorageManager
from .subagents import READONLY_TOOL_NAMES, SubagentDef, find_subagent, load_subagents, subagent_names
from .tools import (
    OPENAI_TOOLS_SCHEMA,
    READONLY_TOOLS,
    VIRTUAL_ATTACHMENTS,
    ToolExecutor,
    ToolResult,
)

MAX_PARALLEL_TOOLS = 4
HISTORY_UNITS = 24
TOOL_HISTORY_CHARS = 2000
RETRYABLE_STATUS = set(RETRYABLE_STATUSES)  # one list for the retry loop and failover (rbit/errors.py)
#: Upper bound for a server-requested `Retry-After` wait, in seconds.
RETRY_AFTER_CAP = 60.0
#: Safety ceiling for history units; the real limit is the model's token window.
MAX_HISTORY_UNITS = 400
#: Rough token cost of one attached image (its base64 text is never counted).
IMAGE_TOKENS = 800
logger = logging.getLogger("rbit.agent")
HTTP_LIMITS = httpx.Limits(max_keepalive_connections=10, max_connections=20)

_SSL_CONTEXT: Any = None


def _default_ssl_context() -> Any:
    """Returns a process-wide SSL context for httpx clients.

    Building a context costs `ssl.load_verify_locations()` over the full CA
    bundle, which profiled at ~250 ms on Windows. httpx builds a fresh one for
    every `AsyncClient`, and rbit creates one per streamed request — so the
    first frame and every model discovery froze the UI thread. A single shared
    context is safe: contexts are read-only once created.
    """
    global _SSL_CONTEXT
    if _SSL_CONTEXT is None:
        try:
            import ssl

            _SSL_CONTEXT = ssl.create_default_context()
        except Exception:
            return True
    return _SSL_CONTEXT


def _http_client(timeout: float) -> httpx.AsyncClient:
    """httpx client that reuses the cached TLS context instead of rebuilding it."""
    return httpx.AsyncClient(
        timeout=timeout,
        limits=HTTP_LIMITS,
        verify=_default_ssl_context(),
    )


# Prompt profiles: accent + optionally restricted toolset. Selected via config
# `prompt_profile` (or `--prompt-profile` on the CLI).
TOOLLESS_MODEL_MARKERS = (
    "gemma-2", "gemma2", "gemma3", "gemma-3",
    "phi-2", "phi-3-small", "stablelm", "stable-lm",
    "tinyllama", "smollm", "ministral-1", "ministral-3b",
)


def model_supports_tools(model_id: str, cfg: dict[str, Any] | None = None) -> bool:
    """Heuristic + per-model override from config `model_capabilities`."""
    if cfg:
        caps = cfg.get("model_capabilities")
        if isinstance(caps, dict):
            override = caps.get(model_id)
            if isinstance(override, dict) and "tools" in override:
                return bool(override["tools"])
            if isinstance(override, bool):
                return override
    mid = (model_id or "").lower()
    return not any(marker in mid for marker in TOOLLESS_MODEL_MARKERS)


HEAVY_TASK_MARKERS = (
    "рефактор", "реализ", "мигр", "архитект", "оптимиз", "перепиш",
    "refactor", "implement", "migrate", "architecture", "optimiz", "rewrite",
)


def route_model_for_task(model_id: str, user_msg: Any, routing: dict[str, Any]) -> str:
    """Chooses light/heavy model by task size and keywords (config model_routing)."""
    light = str(routing.get("light") or model_id)
    heavy = str(routing.get("heavy") or model_id)
    content = (getattr(user_msg, "content", "") or "")
    lowered = content.lower()
    is_heavy = (
        len(content) > 600
        or bool(getattr(user_msg, "attachments", None))
        or any(w in lowered for w in HEAVY_TASK_MARKERS)
    )
    return heavy if is_heavy else light


PROMPT_PROFILES: dict[str, dict[str, Any]] = {
    "default": {"prompt": ""},
    "fast": {
        "prompt": (
            "PROFILE: fast — be maximally terse: minimal narration, the fewest tool calls "
            "that solve the task, no summaries unless asked."
        ),
    },
    "careful": {
        "prompt": (
            "PROFILE: careful — be defensive: re-read files before editing, verify changes "
            "with diagnostics/tests, briefly state trade-offs before acting."
        ),
    },
    "reviewer": {
        "prompt": (
            "PROFILE: reviewer — read-only code review. Inspect code and diffs, report findings "
            "with file:line references and priorities; never modify anything."
        ),
        "read_only": True,
        "allowed_tools": set(READONLY_TOOLS) | {"todowrite", "skill"},
    },
    "docs": {
        "prompt": (
            "PROFILE: docs — documentation focus: work on Markdown files, comments and docstrings; "
            "keep terminology consistent and examples runnable."
        ),
        "allowed_tools": {
            "read", "glob", "grep", "webfetch", "websearch", "diagnostics", "lint", "symbols", "git",
            "write", "edit", "multi_edit", "apply_patch", "todowrite", "skill",
        },
    },
}

PROVIDER_LABELS = {
    "coarena.ai": "Coarena",
    "opencode.ai": "opencode",
    "openrouter.ai": "OpenRouter",
    "api.openai.com": "OpenAI",
    "api.anthropic.com": "Anthropic",
    "api.deepseek.com": "DeepSeek",
    "generativelanguage.googleapis.com": "Google",
    "api.groq.com": "Groq",
    "api.mistral.ai": "Mistral",
    "api.together.xyz": "Together",
    "localhost": "Ollama",
    "127.0.0.1": "Ollama",
}


def provider_label_for(api_base: str) -> str:
    """Maps a provider base URL to a stable display category."""
    try:
        host = httpx.URL(api_base).host.lower()
    except Exception:
        host = (api_base or "").lower()
    for key, label in PROVIDER_LABELS.items():
        if key in host:
            return label
    return host or "Custom"


def _pretty_model_name(model_id: str) -> str:
    tail = model_id.rsplit("/", 1)[-1]
    return tail.replace("-", " ").replace("_", " ").strip() or model_id


EFFORT_LEVELS = ("auto", "low", "medium", "high")
REASONING_MARKERS = (
    "o1",
    "o3",
    "o4",
    "gpt-5",
    "deepseek-r1",
    "deepseek-reasoner",
    "qwq",
    "reasoning",
    "thinking",
)


def is_reasoning_model(model_id: str) -> bool:
    lowered = (model_id or "").lower()
    return any(marker in lowered for marker in REASONING_MARKERS)


def _api_error_text(status: int, body: str) -> str:
    """The user-facing text for an HTTP error from the provider, with a hint that fits the status."""
    if status in (401, 402, 403, 404):
        hint = "Откройте `/connect` для настройки ключа или выберите `rbit/smart-local` в `/models`."
    elif status == 429:
        hint = "Провайдер ограничил частоту запросов или исчерпан лимит: повторите позже или смените модель в `/models`."
    elif status >= 500:
        hint = "Сбой на стороне провайдера: повторите позже или смените модель в `/models`."
    else:
        hint = "Проверьте параметры запроса и модель в `/models`."
    return f"Ошибка API ({status}): `{body[:300]}`\n\n{hint}"


#: What each agent mode is told about its own permissions (shared by all three protocol loops).
MODE_NOTES = {
    "ask": "ASK MODE ACTIVE: Answer questions and analyze code using read-only tools only. Do NOT modify files or run mutating commands.",
    "plan": (
        "PLAN MODE ACTIVE: Do NOT modify project files (`write`/`edit`/`multi_edit`/`apply_patch` disabled). Read code, "
        "analyze, then deliver the plan as a FILE with the `plan` tool (Markdown saved under `.rbit/plans/`, steps as a "
        "`- [ ]` checklist). Do not paste the plan into the chat: after saving, answer in 2-4 short lines with the file "
        "path and the key decision or the question you need answered (use the `question` tool for a single choice)."
    ),
    "review": "REVIEW MODE ACTIVE: Read-only code review. Inspect diffs, code, and tests; report bugs, security risks, and regressions with file:line references. Do NOT modify files.",
    "debug": "DEBUG MODE ACTIVE: Reproduce the bug first, inspect logs/diagnostics/tests, isolate root cause, apply minimal fix, and verify with tests.",
    "autopilot": "AUTOPILOT MODE ACTIVE: Plan with `todowrite`, implement changes, run tests (`pytest`/`npm test`/etc.), fix failures, and verify before reporting completion. Respect all sandbox and budget limits.",
    "build": "BUILD MODE ACTIVE: Full access to read, search, edit/write files, fetch URLs, run commands, and manage todos.",
}


#: Texts the engine itself puts at the START of a reply that did not finish the work.
_CUT_SHORT_PREFIXES = (
    "**[Loop guard]**", "**[Budget guard]**", "**Budget guard:**", "**[Fallback]**", "**[Provider error]**",
    "**[Error]**", "**[Max steps]**", "Ошибка API", "Не удалось подключиться", "Ошибка обработки ответа",
    "Достигнут лимит", "Gemini turn stopped", "Anthropic turn stopped",
)
#: ... and notes appended AFTER the model's own text.
_CUT_SHORT_MARKERS = (
    "[Loop guard]", "[Max steps]", "[! ответ оборван", "[! поток прерван",
    "[⚠ ответ оборван", "[⚠ поток прерван",  # the same notes in sessions saved by older versions
)
#: The native Gemini / Anthropic loops append their notice (as its own last paragraph) after the text of
#: earlier steps. Only that paragraph counts: a reply that merely quotes such an error is a normal answer.
_NATIVE_NOTICE_RE = re.compile(
    r"^(?:(?:Gemini|Anthropic) (?:API error \((?P<status>\d{3})\)|network error|turn stopped|error:)|Достигнут лимит)"
)


def _one_paragraph(text: str) -> str:
    """A provider error body with blank lines removed, so the notice stays a single paragraph."""
    return re.sub(r"\n\s*\n", "\n", text)


def _native_notice(content: str) -> "re.Match[str] | None":
    """The native notice that ENDS `content` (the loops append it as the last paragraph and collapse
    blank lines in the provider body, so a reply that merely quotes such an error is not matched)."""
    return _NATIVE_NOTICE_RE.match((content or "").rstrip().rsplit("\n\n", 1)[-1].lstrip())


def _reply_was_cut_short(content: str) -> bool:
    """True when the turn ended on a guard, a limit or a provider error rather than on an answer:
    autopilot must then stay resumable ("incomplete"), not be recorded as "completed"."""
    text = (content or "").lstrip()
    return (
        text.startswith(_CUT_SHORT_PREFIXES)
        or any(marker in text for marker in _CUT_SHORT_MARKERS)
        or _native_notice(text) is not None
    )


#: Tools that cannot change the workspace (their results may be replayed by another model).
READONLY_TOOLS_FOR_REPLAY = frozenset(
    {"read", "glob", "grep", "webfetch", "websearch", "symbols", "diagnostics", "lint", "list_changes",
     "todowrite", "skill", "risk_review", "read_many_files", "question"}
)

ToolStartHook = Callable[[ToolCallRecord], Awaitable[None]]
ToolEndHook = Callable[[ToolCallRecord], Awaitable[None]]
StatusHook = Callable[[str], Awaitable[None]]
StreamHook = Callable[[str], Awaitable[None]]
ThinkingHook = Callable[[bool], Awaitable[None]]


SYSTEM_PROMPT_TEMPLATE = """You are rbit, an autonomous interactive CLI coding agent.
Workspace: {workspace}
Active Agent Mode: {agent_mode}
{shell_note}
{mode_note}
{memory_section}
{rules_section}
{skills_section}
Respond concisely in the user's language (Russian if the user writes in Russian) using GitHub-flavored Markdown.
Use tools (`read`, `glob`, `grep`, `symbols`, `git`, `diagnostics`, `write`, `edit`, `multi_edit`, `apply_patch`, `webfetch`, `bash`, `todowrite`) proactively when working with files, URLs, or tasks.
If `write`, `edit`, `multi_edit`, or `apply_patch` reports `Diagnostics` syntax errors in its tool output, fix them immediately in the same turn before finishing.
"""


async def discover_ollama_models(timeout: float = 1.2) -> list[ModelInfo]:
    """Auto-discovers locally installed Ollama models on localhost:11434."""
    discovered: list[ModelInfo] = []
    try:
        async with _http_client(timeout) as client:
            resp = await client.get("http://localhost:11434/api/tags")
            if resp.status_code == 200:
                data = resp.json()
                for item in data.get("models", []):
                    name = item.get("name", "")
                    if name:
                        discovered.append(
                            ModelInfo(
                                id=f"ollama/{name}",
                                name=f"{name} (Local)",
                                provider="Ollama Local",
                                context_window=32_768,
                                cost_per_1k=0.0,
                            )
                        )
    except Exception:
        pass
    return discovered


class _LoopGuard:
    """Detects a model that is going round in circles: the same tool calls four times in a row, or the same
    call eight times within the last sixteen steps (A, B, A, B, ...) — but only while the calls keep giving
    the same results. A call whose output changes (polling a build, reading a log that grows) is progress.
    Without a step limit this is what ends an unproductive turn."""

    def __init__(self) -> None:
        self._recent: list[str] = []
        self._digests: list[str | None] = []
        self._idle = 0

    def stuck(self, signature: str) -> bool:
        self._recent.append(signature)
        self._digests.append(None)
        del self._recent[:-16]
        del self._digests[:-16]
        # Absolute caps, whatever the output looks like (a timestamp or a duration in it is not progress):
        # twelve identical calls in a row, or fourteen of the last sixteen steps.
        if len(self._recent) >= 12 and len(set(self._recent[-12:])) == 1:
            return True
        if self._recent.count(signature) >= 14:
            return True
        if len(self._recent) >= 4 and len(set(self._recent[-4:])) == 1:
            known = {d for d in self._digests[-4:-1] if d is not None}  # results of the earlier repeats
            if len(known) <= 1:
                return True
        if self._recent.count(signature) >= 8:
            seen = {d for sig, d in zip(self._recent, self._digests, strict=True) if sig == signature and d is not None}
            return len(seen) <= 2
        return False

    #: Tools that change files: a step with none of them is a step without visible progress.
    CHANGE_TOOLS = frozenset({"write", "edit", "multi_edit", "apply_patch", "notebook"})
    IDLE_NUDGE_EVERY = 30

    def progress(self, tool_names: list[str]) -> str:
        """Counts steps that changed no file; every 30th such step returns a note for the model (empty
        otherwise). It is advice, not a stop: reading code for a long time can be legitimate."""
        if any(name in self.CHANGE_TOOLS for name in tool_names):
            self._idle = 0
            return ""
        self._idle += 1
        if self._idle % self.IDLE_NUDGE_EVERY:
            return ""
        return (
            f"\n\n[Progress check] {self._idle} steps in a row used no file-editing tool (write/edit/apply_patch; "
            "changes made through bash are not counted). If you are still exploring on purpose, carry on. If you are stuck or going in circles, stop, say what you know and what blocks you, "
            "and ask the user (question tool) instead of exploring further."
        )

    def note(self, result_text: str) -> None:
        """Records what the latest step's calls returned."""
        if self._digests:
            import hashlib

            # bounded work for multi-megabyte outputs: the length plus the first and last 8 KB
            sample = result_text if len(result_text) <= 16000 else f"{len(result_text)}|{result_text[:8000]}|{result_text[-8000:]}"
            self._digests[-1] = hashlib.sha1(sample.encode("utf-8", "replace"), usedforsecurity=False).hexdigest()[:12]


class AgentEngine:
    def __init__(
        self,
        workspace: Path,
        executor: ToolExecutor,
        get_config: Callable[[], dict[str, Any]],
        storage: StorageManager | None = None,
        http_client: httpx.AsyncClient | None = None,
        usage: UsageLedger | None = None,
    ) -> None:
        self.workspace = workspace
        self.executor = executor
        self.get_config = get_config
        self.storage = storage or StorageManager(workspace)
        # Every client (TUI, `rbit run`, serve, ACP, watch...) shares the workspace's daily
        # ledger: spend is booked in one place and the daily budget binds all of them.
        self.usage = usage if usage is not None else UsageLedger(workspace)
        self.http_client = http_client
        self.extra_models: list[ModelInfo] = []
        self.ollama_online: bool | None = None
        self.retry_attempts = 4
        self.retry_base_delay = 0.6
        self.retry_max_delay = 8.0
        self._provider_models_synced_at = 0.0
        self._bg_tasks: set = set()
        self.on_background_done: Callable[[ChatMessage], Awaitable[None]] | None = None  # GUI hook
        self.last_api_latency: float | None = None
        self._active_profile_tools: set[str] | None = None
        self._active_profile_readonly: bool = False
        self._active_variant: str | None = None
        #: Provider-reported usage of the latest chat step (None when absent).
        self._step_usage: dict[str, Any] | None = None
        #: Token accounting of the running turn (provider usage, else estimates).
        self._turn_in = 0
        self._turn_out = 0
        self._turn_cached = 0
        self._turn_reasoning = 0
        self._turn_cost = 0.0
        self._last_step_context_tokens = 0
        self._opencode_session = ""
        self.on_trace_event: Callable[[dict[str, Any]], None] | None = None

    def _emit_trace(self, event: str, **data: Any) -> None:
        hook = getattr(self, "on_trace_event", None)
        if hook is None:
            return
        try:
            hook({"ts": time.time(), "event": event, **data})
        except Exception:
            logger.debug("trace hook failed", exc_info=True)

    def _tools_for_payload(self) -> list[dict[str, Any]]:
        schemas = list(OPENAI_TOOLS_SCHEMA) + self.executor.mcp_tool_schemas()
        skill_schema = self.executor.skill_tool_schema()
        if skill_schema is not None:
            schemas.append(skill_schema)
        mcp_resource_schema = self.executor.mcp_resource_schema()
        if mcp_resource_schema is not None:
            schemas.append(mcp_resource_schema)
        browser_schema = self.executor.browser_tool_schema()
        if browser_schema is not None:
            schemas.append(browser_schema)
        allowed = self._active_profile_tools
        if allowed is None:
            return schemas
        return [t for t in schemas if t["function"]["name"] in allowed]

    def _cached_messages(self, url: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Marks the stable system prefix cacheable for providers with prompt
        caching (OpenRouter/Anthropic `cache_control`), when enabled."""
        mode = str(self.get_config().get("prompt_caching", "auto")).lower()
        if mode == "off" or not messages or messages[0].get("role") != "system":
            return messages
        if mode != "on" and not any(host in url for host in ("openrouter.ai", "anthropic")):
            return messages
        if not isinstance(messages[0].get("content"), str):
            return messages
        cached = list(messages)
        cached[0] = {
            **messages[0],
            "content": [
                {
                    "type": "text",
                    "text": messages[0]["content"],
                    "cache_control": {"type": "ephemeral"},
                }
            ],
        }
        return cached

    @staticmethod
    def _parse_retry_after(raw: Any) -> float | None:
        """Seconds from a `Retry-After` header: delta-seconds or an HTTP-date."""
        if raw is None:
            return None
        text = str(raw).strip()
        if not text:
            return None
        try:
            value = float(text)
        except ValueError:
            try:
                when = parsedate_to_datetime(text)
            except (TypeError, ValueError, IndexError):
                return None
            if when is None:
                return None
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            value = (when - datetime.now(timezone.utc)).total_seconds()
        if value != value or value in (float("inf"), float("-inf")):  # nan / inf
            return None
        return max(value, 0.0)

    def _retry_delay(self, attempt: int, resp: httpx.Response | None = None) -> float:
        if resp is not None:
            parsed = self._parse_retry_after(resp.headers.get("retry-after"))
            if parsed is not None:
                jitter = random.uniform(0.0, min(1.0, parsed * 0.1))
                return min(parsed + jitter, RETRY_AFTER_CAP)
        base = min(self.retry_base_delay * (2 ** (max(attempt, 1) - 1)), self.retry_max_delay)
        return min(base * (1.0 + random.uniform(0.0, 0.25)), self.retry_max_delay)

    async def _post_with_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        on_status: StatusHook | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        """POST with the same 429/5xx + network retry policy as the OpenAI path."""
        for attempt in range(1, self.retry_attempts + 1):
            try:
                resp = await client.post(url, **kwargs)
            except httpx.HTTPError as exc:
                if attempt >= self.retry_attempts:
                    raise
                delay = self._retry_delay(attempt)
                if on_status is not None:
                    await on_status(self._t("status_net_retry", exc=exc, attempt=attempt, total=self.retry_attempts - 1, delay=delay))
                await asyncio.sleep(delay)
                continue
            if resp.status_code in RETRYABLE_STATUS and attempt < self.retry_attempts:
                delay = self._retry_delay(attempt, resp)
                if on_status is not None:
                    await on_status(self._t("status_http_retry", code=resp.status_code, attempt=attempt, total=self.retry_attempts - 1, delay=delay))
                await asyncio.sleep(delay)
                continue
            return resp
        raise httpx.ConnectError("retry attempts exhausted")

    def _usable_key(self, cfg: dict[str, Any]) -> str:
        """The API key for `cfg['api_base']`, or "" when it came from the environment and the base is a
        foreign host (every call that sends the key — titles, memory, summaries — must go through this)."""
        key = self.storage.resolve_api_key(cfg).strip()
        base = str(cfg.get("api_base") or "https://openrouter.ai/api/v1").rstrip("/")
        if key and not self._key_allowed(cfg, key, base):
            logger.warning("API key from the environment is not sent to %s", base)
            return ""
        return key

    async def _native_prompt_parts(self, cfg: dict[str, Any], agent_mode: str) -> dict[str, str]:
        """Prompt pieces the native Anthropic / Gemini loops share with the OpenAI-compatible one."""
        project_mem = self.storage.load_project_memory()
        rules_text = await load_rules(self.workspace, cfg)
        skills_text = skills_prompt(load_skills(self.workspace))
        return {
            "mode_note": MODE_NOTES.get(agent_mode.lower(), MODE_NOTES["build"]),
            "memory_section": f"\nProject Rules & Memory:\n{project_mem}\n" if project_mem else "",
            "rules_section": f"\nProject Instructions:\n{rules_text}\n" if rules_text else "",
            "skills_section": f"\n{skills_text}\n" if skills_text else "",
        }

    _IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}

    def _image_attachment(self, rel: str) -> tuple[str, str] | None:
        """(mime, base64) for an image attachment the native loops can send, or None."""
        actual, _offset, _limit = self._attachment_spec(rel)
        mime = self._IMAGE_MIME.get(Path(actual).suffix.lower())
        if mime is None or not self.get_config().get("send_images", True):
            return None
        try:
            path = self.executor.resolve_path(actual)
            # Anthropic rejects an encoded image over 5 MB; base64 adds a third, so the raw file stays under ~3.7 MB.
            if not path.is_file() or path.stat().st_size > 3_700_000:
                return None
            import base64

            return mime, base64.b64encode(path.read_bytes()).decode("ascii")
        except Exception:  # noqa: BLE001 - an unreadable image is just not sent
            logger.debug("image attachment failed: %s", rel, exc_info=True)
            return None

    async def _text_attachment(self, rel: str, agent_mode: str) -> str:
        """An attachment as a text block: `@diff`-style virtual items and `path#L10-L40` ranges work
        like on the OpenAI path (images are not forwarded by the native loops)."""
        if rel in VIRTUAL_ATTACHMENTS:
            return await self._virtual_attachment(rel)
        actual, offset, limit = self._attachment_spec(rel)
        if Path(actual).suffix.lower() in self._IMAGE_MIME:
            sent = self._image_attachment(rel) is not None
            return f"(image attached: {rel})" if sent else f"(image attachment {rel} was not sent: too large, unreadable or images are off)"
        res = await self.executor.execute(
            "read", {"filePath": actual, "offset": offset, "limit": limit}, agent_mode=agent_mode
        )
        return f'<file path="{rel}">\n{res.output}\n</file>'

    @staticmethod
    def _step_limit(cfg: dict[str, Any], agent_mode: str = "") -> int:
        """Tool-call steps per turn: unlimited unless `max_steps` is a positive number. A stuck model is
        stopped by the loop guard, a runaway bill by `max_cost_usd`, and the user by Esc / Ctrl+C."""
        raw = cfg.get("max_steps")
        try:
            value = int(raw) if raw not in (None, "") else 0
        except (TypeError, ValueError):
            return sys.maxsize
        return value if value > 0 else sys.maxsize

    @staticmethod
    def _thinking_budget(cfg: dict[str, Any]) -> int:
        """Anthropic extended-thinking budget from `thinking_budget` (tokens; 0/unset = off; minimum 1024)."""
        try:
            value = int(cfg.get("thinking_budget") or 0)
        except (TypeError, ValueError):
            return 0
        return max(1024, value) if value > 0 else 0

    @staticmethod
    def _turn_deadline(cfg: dict[str, Any]) -> float | None:
        """Monotonic time at which the turn must stop starting new steps (`turn_timeout_s`; unset/0 = never)."""
        try:
            seconds = float(cfg.get("turn_timeout_s") or 0)
        except (TypeError, ValueError):
            return None
        return time.monotonic() + seconds if seconds > 0 else None

    @staticmethod
    def _turn_timeout_notice(cfg: dict[str, Any]) -> str:
        return (
            f"Turn stopped: the time limit `turn_timeout_s` ({cfg.get('turn_timeout_s')} s) ran out between steps. "
            "Send a message to continue where it stopped, or raise the limit."
        )

    @staticmethod
    def _with_earlier_steps(notice: str, step_texts: list[str]) -> str:
        """The notice first (failover and cut-short detection look at the start of a reply), then what the
        model said in earlier steps, which must not vanish from the saved turn."""
        earlier = "\n\n".join(t for t in step_texts if t and t.strip())
        return f"{notice}\n\n---\n_Ранее в этом ходе:_\n\n{earlier}" if earlier else notice

    def _key_allowed(self, cfg: dict[str, Any], api_key: str, api_base: str) -> bool:
        """An API key taken from the environment is only sent to its own provider."""
        if not api_key or str(cfg.get("api_key") or "").strip() == "keyring":
            return True
        if getattr(self.storage, "api_key_source", "") == "config":
            return True
        return StorageManager.env_key_allowed(api_key, api_base)

    @staticmethod
    def _message_tokens(message: dict[str, Any]) -> int:
        """Token estimate for one API message; image payloads count as a flat cost."""
        total = 4
        content = message.get("content")
        if isinstance(content, str):
            total += count_tokens(content)
        elif isinstance(content, list):
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "text":
                    total += count_tokens(str(part.get("text") or ""))
                elif part.get("type") in ("image_url", "image"):
                    total += IMAGE_TOKENS
        for call in message.get("tool_calls") or []:
            fn = (call or {}).get("function") or {}
            total += count_tokens(str(fn.get("name") or "")) + count_tokens(str(fn.get("arguments") or ""))
        return total

    def _account_step(self, api_messages: list[dict[str, Any]], content: str, tool_calls: list[dict[str, Any]]) -> None:
        """Books input/output tokens, active context occupancy, and provider cost of the step just finished."""
        raw_usage = self._step_usage
        self._step_usage = None
        if raw_usage:
            self._turn_cost += extract_provider_cost(raw_usage)
        usage = split_usage(raw_usage) if raw_usage else None
        if usage and (usage["input"] or usage["output"]):
            self._turn_in += usage["input"]
            self._turn_out += usage["output"]
            self._turn_cached += usage.get("cached", 0)
            self._turn_reasoning += usage.get("reasoning", 0)
            self._last_step_context_tokens = usage["input"] + usage["output"]
            return
        step_in = sum(self._message_tokens(m) for m in api_messages)
        step_out = count_tokens(content or "") + sum(
            count_tokens(str(((tc or {}).get("function") or {}).get("arguments") or ""))
            for tc in tool_calls
        )
        self._turn_in += step_in
        self._turn_out += step_out
        self._last_step_context_tokens = step_in + step_out

    @staticmethod
    def _ensure_call_ids(tool_calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Gives every tool call exactly one id, shared by the assistant and tool messages."""
        for tc in tool_calls:
            if isinstance(tc, dict) and not tc.get("id"):
                tc["id"] = f"call_{short_id()}"
        return tool_calls

    async def refresh_ollama_models(self) -> list[ModelInfo]:
        self.extra_models = await discover_ollama_models()
        self.ollama_online = bool(self.extra_models)
        return self.extra_models

    def add_provider_models(self, models: list[ModelInfo]) -> int:
        """Merges provider models into the picker list, keeping one category per provider."""
        existing = {m.id for m in self.extra_models}
        added = 0
        for model in models:
            if not model.id or model.id in existing:
                continue
            self.extra_models.append(model)
            existing.add(model.id)
            added += 1
        return added

    async def sync_provider_models(
        self,
        api_base: str,
        api_key: str,
        force: bool = False,
        min_interval: float = 60.0,
        timeout: float = 10.0,
    ) -> tuple[bool, str, int]:
        """Fetches provider models and merges them, throttled unless `force` is set."""
        if not api_base:
            return False, "Base URL is not set.", 0
        if (
            not force
            and self._provider_models_synced_at
            and time.monotonic() - self._provider_models_synced_at < min_interval
        ):
            return True, "Model list is up to date.", 0
        ok, message, models = await self.fetch_provider_models(api_base, api_key, timeout=timeout)
        if ok:
            self._provider_models_synced_at = time.monotonic()
        added = self.add_provider_models(models) if ok else 0
        return ok, message, added

    def load_cached_provider_models(self, cfg: dict[str, Any]) -> list[ModelInfo]:
        cached: list[ModelInfo] = []
        for item in cfg.get("provider_models") or []:
            if isinstance(item, dict) and item.get("id"):
                cached.append(ModelInfo.from_dict(item))
        return cached

    async def auto_discover_models(
        self, cfg: dict[str, Any], force: bool = False
    ) -> tuple[int, int]:
        """Loads cached models, refreshes the configured provider and local Ollama.

        Returns `(provider_count, ollama_count)` describing how many models are known.
        """
        self.add_provider_models(self.load_cached_provider_models(cfg))
        api_base = str(cfg.get("api_base") or "").strip()
        api_key = self._usable_key(cfg)
        if api_base and api_key:
            await self.sync_provider_models(api_base, api_key, force=force, timeout=6.0)
        ollama = await discover_ollama_models()
        self.ollama_online = bool(ollama)
        self.add_provider_models(ollama)
        provider_count = sum(1 for m in self.extra_models if m.provider != "Ollama Local")
        return provider_count, len(ollama)

    def persistable_provider_models(self) -> list[dict[str, Any]]:
        return [m.to_dict() for m in self.extra_models if m.provider != "Ollama Local"]

    def remove_provider_model(self, model_id: str) -> bool:
        """Removes a single discovered/provider model from `extra_models`."""
        before = len(self.extra_models)
        self.extra_models = [m for m in self.extra_models if m.id != model_id]
        return len(self.extra_models) < before

    def remove_provider(self, provider_name: str) -> int:
        """Removes all models belonging to `provider_name` (case-insensitive)."""
        target = (provider_name or "").strip().lower()
        before = len(self.extra_models)
        self.extra_models = [m for m in self.extra_models if (m.provider or "").strip().lower() != target]
        return before - len(self.extra_models)

    def clear_provider_models(self) -> int:
        """Removes all non-local provider models."""
        before = len(self.extra_models)
        self.extra_models = [m for m in self.extra_models if m.provider == "Ollama Local"]
        return before - len(self.extra_models)

    async def validate_api_key(self, api_base: str, api_key: str) -> tuple[bool, str]:
        """Checks a provider key with GET /models and returns a human-readable result."""
        ok, message, _ = await self.fetch_provider_models(api_base, api_key)
        return ok, message

    async def fetch_provider_models(
        self, api_base: str, api_key: str, timeout: float = 10.0
    ) -> tuple[bool, str, list[ModelInfo]]:
        """Validates a key with GET /models and returns every model the provider exposes."""
        base = (api_base or "").strip().rstrip("/")
        if base.endswith("/chat/completions"):
            base = base[: -len("/chat/completions")]
        url = f"{base}/models"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        try:
            if self.http_client is not None:
                resp = await self.http_client.get(url, headers=headers)
            else:
                async with _http_client(timeout) as client:
                    resp = await client.get(url, headers=headers)
        except Exception as exc:
            return False, f"Cannot reach {base}: {exc}", []
        if resp.status_code in (401, 403):
            return False, f"Invalid API key (HTTP {resp.status_code}).", []
        if resp.status_code >= 400:
            return False, f"Provider returned HTTP {resp.status_code} for /models.", []
        listed: list[Any] = []
        try:
            data = resp.json()
            raw = data.get("data") or data.get("models") or []
            if isinstance(raw, list):
                listed = raw
        except Exception:
            pass
        provider = provider_label_for(base)
        models: list[ModelInfo] = []
        seen: set[str] = set()
        for entry in listed:
            if isinstance(entry, str):
                model_id = entry
            elif isinstance(entry, dict):
                model_id = str(entry.get("id") or entry.get("name") or "")
            else:
                continue
            display_name = (
                str(entry.get("name") or "").strip() if isinstance(entry, dict) else ""
            )
            model_id = model_id.strip()
            if not model_id or model_id in seen:
                continue
            seen.add(model_id)
            context_window = 200_000
            cost_per_1k = 0.0
            in_cost_per_1k = 0.0
            out_cost_per_1k = 0.0
            cached_cost_per_1k = 0.0
            if isinstance(entry, dict):
                limit = entry.get("limit") or {}
                top_prov = entry.get("top_provider") or {}
                raw_context = (
                    entry.get("context_length")
                    or entry.get("max_context_length")
                    or entry.get("max_model_len")
                    or entry.get("input_token_limit")
                    or entry.get("context_window")
                    or (limit.get("context") if isinstance(limit, dict) else None)
                    or (top_prov.get("context_length") if isinstance(top_prov, dict) else None)
                )
                try:
                    context_window = int(raw_context) if raw_context else get_model_info(model_id).context_window
                except (TypeError, ValueError):
                    context_window = get_model_info(model_id).context_window
                pricing = entry.get("pricing")
                pricing = pricing if isinstance(pricing, dict) else {}  # a provider may send "free" or a number
                try:
                    prompt_p = max(0.0, float(pricing.get("prompt") or 0))  # (OpenRouter's router models say "-1")
                    completion_p = max(0.0, float(pricing.get("completion") or 0))
                    cache_p = max(0.0, float(pricing.get("input_cache_read") or 0))
                    if prompt_p or completion_p:
                        # Per-token prices from OpenRouter-style listings -> per-1k exact + blended.
                        in_cost_per_1k = round(prompt_p * 1000, 6)
                        out_cost_per_1k = round(completion_p * 1000, 6)
                        cached_cost_per_1k = round(cache_p * 1000, 6) if cache_p else 0.0
                        cost_per_1k = round((prompt_p + completion_p) / 2 * 1000, 6)
                except (TypeError, ValueError, AttributeError):
                    cost_per_1k = 0.0
                text_cost = (entry.get("cost") or {}).get("text") if isinstance(entry.get("cost"), dict) else None
                if not cost_per_1k and isinstance(text_cost, dict):
                    try:
                        # opencode-style catalog: USD per 1M tokens (`input` is `{"price": x}` or a bare number).
                        def _price(value: Any) -> float:
                            raw = value.get("price") if isinstance(value, dict) else value
                            return max(0.0, float(raw or 0))

                        in_p = _price(text_cost.get("input"))
                        out_p = _price(text_cost.get("output"))
                        cache_p = _price(text_cost.get("cache_read"))
                        if in_p or out_p:
                            in_cost_per_1k = round(in_p / 1000, 6)
                            out_cost_per_1k = round(out_p / 1000, 6)
                            cached_cost_per_1k = round(cache_p / 1000, 6) if cache_p else 0.0
                            cost_per_1k = round((in_p + out_p) / 2 / 1000, 6)
                    except (TypeError, ValueError, AttributeError):
                        cost_per_1k = 0.0
            models.append(
                ModelInfo(
                    id=model_id,
                    name=display_name or _pretty_model_name(model_id),
                    provider=provider,
                    context_window=context_window,
                    cost_per_1k=cost_per_1k,
                    input_cost_per_1k=in_cost_per_1k,
                    output_cost_per_1k=out_cost_per_1k,
                    cached_input_cost_per_1k=cached_cost_per_1k,
                    priced=infer_priced(cost_per_1k, provider, base),  # no price listed: unknown, unless the model is local
                )
            )
        count = len(models)
        return True, f"Connected: {count} models available" if count else "Connected.", models

    @staticmethod
    def _split_model_variant(model_id: str) -> tuple[str, str | None]:
        """Splits `provider/model#variant` (opencode syntax)."""
        if "#" not in model_id:
            return model_id, None
        base, variant = model_id.rsplit("#", 1)
        variant = variant.strip().lower()
        if not base.strip() or not variant:
            return model_id, None
        return base.strip(), variant

    def _reasoning_effort(self, model_id: str) -> str | None:
        """Resolves the configured effort for this model, or None to omit the parameter."""
        variant = self._active_variant
        variant_effort = {
            "minimal": "low",
            "low": "low",
            "medium": "medium",
            "high": "high",
            "max": "high",
            "thinking": "high",
        }.get(variant or "")
        if variant_effort and is_reasoning_model(model_id):
            return variant_effort
        effort = str((self.get_config() or {}).get("effort") or "auto").lower()
        if effort == "auto":
            return "medium" if is_reasoning_model(model_id) else None
        if effort not in ("low", "medium", "high"):
            return None
        if not is_reasoning_model(model_id):
            return None
        return effort

    def _build_headers(self, api_key: str) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://rbit.cli",
            "X-Title": "rbit",
        }
        cfg = self.get_config() or {}
        base = str(cfg.get("api_base") or "")
        if "opencode.ai" in base and ("/go" in base or "inference/go" in base):
            if not self._opencode_session:
                self._opencode_session = f"rbit-{short_id()}-{os.getpid()}"
            headers["x-opencode-session"] = str(cfg.get("opencode_session") or self._opencode_session)
        extra = cfg.get("extra_headers")
        if isinstance(extra, dict):
            headers.update({str(k): str(v) for k, v in extra.items()})
        return headers

    def _t(self, key: str, **kwargs: object) -> str:
        """User-facing text in the language of this engine's `locale` setting (see rbit/i18n.py)."""
        return tr_cfg(self.get_config(), key, **kwargs)

    async def run_turn(
        self,
        session: Session,
        user_msg: ChatMessage,
        agent_mode: str,
        model_id: str,
        on_tool_start: ToolStartHook,
        on_tool_end: ToolEndHook,
        on_status: StatusHook,
        on_stream_chunk: StreamHook | None = None,
        on_thinking: ThinkingHook | None = None,
        on_reasoning_chunk: StreamHook | None = None,
    ) -> ChatMessage:
        t0 = time.perf_counter()
        cfg = self.get_config()
        self.executor.reset_taint()  # the user's new message is trusted; outside content taints from here on
        # Daily cap / per-model caps / token cap: checked here so that headless runs, the
        # server and ACP are bound too (the TUI also checks earlier to show a notice).
        guard = BudgetGuard(self.usage, cfg)
        allowed, guard_msg = guard.check(model_id)
        if allowed and not get_model_info(model_id, self.extra_models).priced and guard.has_cap(model_id):
            # strict mode: a model without a known price cannot be held to the cap, so it is not sent
            unpriced_ok, unpriced_msg = guard.unpriced_decision(model_id)
            if not unpriced_ok:
                allowed, guard_msg = unpriced_ok, unpriced_msg
        if not allowed:
            return ChatMessage(
                id=short_id(),
                role="assistant",
                content=f"**Budget guard:** {guard_msg}",
                agent=agent_mode,
                model=model_id,
            )
        budget = float(cfg.get("budget_usd") or 0)
        # One parser for the mode everywhere ("none"/"off" disable it); a bare
        # per-session `budget_usd` without a mode stays strict, as it always was.
        budget_mode = normalize_budget_mode(cfg.get("budget_mode"), default="strict")
        spent_before = 0.0
        if budget > 0:
            spent_before = sum(
                (message.tokens / 1000.0)
                * get_model_info(message.model or model_id, self.extra_models).cost_per_1k
                for message in session.messages
                if message.role == "assistant"
            )
            if spent_before >= budget and budget_mode not in ("warn", "off"):
                return ChatMessage(
                    id=short_id(),
                    role="assistant",
                    content=(
                        f"**Budget guard:** estimated session spend ${spent_before:.4f} reached "
                        f"the `${budget:.2f}` limit. Increase `budget_usd` or start a new session."
                    ),
                    agent=agent_mode,
                    model=model_id,
                )
            if budget_mode != "off" and on_status is not None:
                pct = spent_before / budget * 100
                if pct >= 90:
                    await on_status(f"budget: {pct:.0f}% used")
                elif pct >= 75:
                    await on_status(f"budget: {pct:.0f}% used")
                elif pct >= 50:
                    await on_status(f"budget: {pct:.0f}% used")
        # Smart router (`model_router`): opt-in. It runs before the `#variant` split so a
        # tier model written as `provider/model#variant` is handled like a selected one.
        # `never_switch_mid_task` (default on) keeps the model once the session already
        # has messages, so the model only changes on a session's first request (or on
        # an explicit pin).
        routed_by_router = False
        if router_enabled(cfg):
            from .policy import Candidate

            routed_by_router = True
            # A model the user assigned to a mode (roles.plan / roles.build ...) applies when the mode changes,
            # not on every turn: a manual model choice must survive within a mode (never_switch_mid_task).
            earlier = [m for m in session.messages if m is not user_msg and m.role == "assistant"]
            mode_changed = (
                bool(earlier)
                and agent_mode.lower() in role_models(cfg)
                and str(getattr(earlier[-1], "agent", "") or "").lower() not in ("", agent_mode.lower())
            )
            has_history = any(message is not user_msg for message in session.messages) and not mode_changed
            candidates = [
                Candidate(
                    model=m.id,
                    cost_per_1k=float(m.cost_per_1k or 0.0),
                    context_window=int(m.context_window or 128_000),
                    tools=model_supports_tools(m.id, cfg),
                )
                for m in self.extra_models
                if not m.is_local_smart
            ]
            req_ctx = self.estimate_request_tokens(session, user_msg=user_msg, agent_mode=agent_mode)
            decision = apply_live_route(
                getattr(user_msg, "content", "") or "",
                model_id,
                cfg,
                has_history=has_history,
                # only a role the user configured counts as a role route; otherwise the policy decides
                role=agent_mode if agent_mode.lower() in role_models(cfg) else None,
                candidates=candidates or None,
                required_context=req_ctx,
            )
            if decision.model and decision.model != model_id:
                if on_status is not None:
                    await on_status(f"router: {decision.describe()}")
                model_id = decision.model
        model_id, variant = self._split_model_variant(model_id)
        if model_id.startswith("opencode-go/"):
            model_id = model_id.split("/", 1)[1]
        self._active_variant = variant
        routing = cfg.get("model_routing")
        # The older light/heavy routing is skipped when the smart router handled this turn.
        if not routed_by_router and isinstance(routing, dict) and routing.get("enabled"):
            routed = route_model_for_task(model_id, user_msg, routing)
            if routed and routed != model_id:
                if on_status is not None:
                    await on_status(self._t("status_routing", model=routed))
                model_id = routed
                model_id, routed_variant = self._split_model_variant(model_id)
                if model_id.startswith("opencode-go/"):
                    model_id = model_id.split("/", 1)[1]
                self._active_variant = routed_variant  # the variant belongs to the routed model, not the original
        self.executor.begin_turn()
        self._turn_in = 0
        self._turn_out = 0
        self._turn_cached = 0
        self._turn_reasoning = 0
        self._turn_cost = 0.0
        self._last_step_context_tokens = 0
        self._turn_subagent_spent = 0.0
        self._turn_subagent_reserved = 0.0
        self._turn_subagent_count = 0
        self._turn_subagent_files: dict[str, str] = {}
        self._subagent_budget_lock = asyncio.Lock()
        self._autopilot_resume_note = ""
        if agent_mode == "autopilot" and getattr(session, "id", None):
            prior_ap = self.storage.load_autopilot_state(session.id)
            if prior_ap and prior_ap.get("status") in ("running", "paused", "incomplete"):
                todos_txt = ", ".join(
                    f"[{t.get('status', 'pending')}] {t.get('content', '')}"
                    for t in (prior_ap.get("todos") or [])[:12]
                    if isinstance(t, dict)
                )
                self._autopilot_resume_note = (
                    "\n\n[Autopilot Resume Context]\n"
                    f"- Previous goal: {prior_ap.get('goal', '')}\n"
                    f"- Previous status: {prior_ap.get('status')}\n"
                    + (f"- Last error: {prior_ap.get('last_error')}\n" if prior_ap.get("last_error") else "")
                    + (f"- Saved todos: {todos_txt}\n" if todos_txt else "")
                    + "Continue from the saved progress without repeating completed steps."
                )
            self.storage.save_autopilot_state(
                session.id,
                {
                    "goal": (getattr(user_msg, "content", "") or "")[:400],
                    "status": "running",
                    "todos": [t.to_dict() if hasattr(t, "to_dict") else t for t in (session.todos or [])],
                    "modified_files": sorted(session.modified_files.keys()),
                },
            )
        self._step_usage = None
        model_info = get_model_info(model_id, self.extra_models)
        api_key = self.storage.resolve_api_key(cfg).strip()
        api_base = (cfg.get("api_base") or "https://openrouter.ai/api/v1").rstrip("/")
        if api_base.endswith("/chat/completions"):
            api_base = api_base[: -len("/chat/completions")]
        if api_key and not self._key_allowed(cfg, api_key, api_base):
            logger.warning("API key from the environment is not sent to %s", api_base)
            api_key = ""

        is_ollama = (
            model_id.startswith("ollama/")
            or "ollama" in model_info.provider.lower()
            or "localhost:11434" in api_base
        )
        remote_model_id = model_id.split("/", 1)[1] if model_id.startswith("ollama/") else model_id
        use_remote = (not model_info.is_local_smart) and (bool(api_key) or is_ollama)

        tool_records: list[ToolCallRecord] = []
        logger.debug(
            "run_turn model=%s remote=%s ollama=%s mode=%s", model_id, use_remote, is_ollama, agent_mode
        )
        effective_base = (
            "http://localhost:11434/v1"
            if is_ollama and "openrouter.ai" in api_base
            else api_base
        )

        async def _subagent_runner(args: dict[str, Any], mode: str) -> ToolResult:
            return await self._run_subagent(
                args,
                model_id=remote_model_id if use_remote else "",
                api_base=effective_base if use_remote else "",
                api_key=api_key or "ollama",
                session=session,
                parent_mode=mode,
            )

        self.executor.subagent_handler = _subagent_runner  # the subagent tool is an ordinary executor tool

        async def invoke_tool(name: str, args: dict[str, Any]) -> ToolResult:
            rec = ToolCallRecord(
                id=short_id(),
                name=name,
                arguments=args,
                status="running",
                summary=f"{name} ...",
            )
            tool_records.append(rec)
            await on_tool_start(rec)
            try:
                await asyncio.sleep(0.05)
                res = await self.executor.execute(name, args, agent_mode=agent_mode)
            except asyncio.CancelledError:
                rec.status = "cancelled"
                rec.summary = f"{name} cancelled"
                raise
            except Exception as exc:
                rec.status = "error"
                rec.summary = f"{name} crashed: {type(exc).__name__}"
                rec.output = f"{type(exc).__name__}: {exc}"
                raise
            else:
                rec.status = "success" if res.ok else "error"
                rec.summary = res.summary
                rec.output = res.output
                rec.diff = res.diff
                rec.duration_ms = res.duration_ms
                rec.pid = res.pid
                return res
            finally:
                if rec.status == "running":
                    rec.status = "error"
                try:
                    await on_tool_end(rec)
                except Exception:
                    logger.debug("tool end hook failed", exc_info=True)

        protocol = str(cfg.get("protocol") or "").lower()
        native_anthropic = use_remote and (
            protocol in ("anthropic", "claude") or "api.anthropic.com" in effective_base
        )
        native_gemini = use_remote and (
            protocol in ("gemini", "google") or "generativelanguage.googleapis.com" in effective_base
        )

        async def _dispatch_remote(target_model: str) -> str:
            target_clean, _ = self._split_model_variant(target_model)
            if target_clean.startswith("opencode-go/"):
                target_clean = target_clean.split("/", 1)[1]
            target_info = get_model_info(target_clean, self.extra_models)
            t_ollama = (
                target_clean.startswith("ollama/")
                or "ollama" in target_info.provider.lower()
                or "localhost:11434" in api_base
            )
            t_remote_id = target_clean.split("/", 1)[1] if target_clean.startswith("ollama/") else target_clean
            t_base = "http://localhost:11434/v1" if t_ollama and "openrouter.ai" in api_base else api_base
            t_key = api_key or "ollama"
            if native_gemini:
                return await self._run_gemini_compatible(
                    session=session,
                    user_msg=user_msg,
                    agent_mode=agent_mode,
                    model_id=t_remote_id,
                    api_base=t_base,
                    api_key=api_key,
                    invoke_tool=invoke_tool,
                    on_status=on_status,
                    on_stream_chunk=on_stream_chunk,
                )
            if native_anthropic:
                return await self._run_anthropic_compatible(
                    session=session,
                    user_msg=user_msg,
                    agent_mode=agent_mode,
                    model_id=t_remote_id,
                    api_base=t_base,
                    api_key=api_key,
                    invoke_tool=invoke_tool,
                    on_status=on_status,
                    on_stream_chunk=on_stream_chunk,
                )
            return await self._run_openai_compatible(
                session=session,
                user_msg=user_msg,
                agent_mode=agent_mode,
                model_id=t_remote_id,
                api_base=t_base,
                api_key=t_key,
                invoke_tool=invoke_tool,
                on_status=on_status,
                on_stream_chunk=on_stream_chunk,
                on_thinking=on_thinking,
                on_reasoning_chunk=on_reasoning_chunk,
            )

        try:
            if use_remote:
                await self.predictive_compact(
                    session,
                    model_id,
                    agent_mode=agent_mode,
                    user_msg=user_msg,
                    on_status=on_status,
                )
                content = await _dispatch_remote(model_id)
            else:
                if not model_info.is_local_smart and not api_key:
                    await on_status(self._t("status_no_key_smart"))
                content = await self._run_smart_local_agent(
                    session=session,
                    user_msg=user_msg,
                    agent_mode=agent_mode,
                    invoke_tool=self._profile_guarded(invoke_tool),
                    on_status=on_status,
                )
        except Exception as exc:
            if agent_mode == "autopilot" and getattr(session, "id", None):
                self.storage.save_autopilot_state(
                    session.id,
                    {
                        "goal": (getattr(user_msg, "content", "") or "")[:400],
                        "status": "paused",
                        "last_error": f"{type(exc).__name__}: {exc}",
                        "todos": [t.to_dict() if hasattr(t, "to_dict") else t for t in (session.todos or [])],
                        "modified_files": sorted(session.modified_files.keys()),
                    },
                )
            raise

        def _changed_the_workspace() -> bool:
            """Recomputed at every decision: a failover attempt may have run tools of its own, and ANY
            tool that is not read-only (git, terminal, a subagent with write access, an MCP tool) may
            have mutated the workspace, not only write/edit/bash."""
            return any(
                rec.status != "denied" and rec.name not in READONLY_TOOLS_FOR_REPLAY for rec in tool_records
            )

        already_wrote = _changed_the_workspace()
        if use_remote and not already_wrote and self._is_failover_error(content):
            for fb_model in failover_candidates(model_id, cfg):
                await on_status(f"Failover: {model_id} → {fb_model}...")
                fb_content = await _dispatch_remote(fb_model)
                if _changed_the_workspace():
                    content = fb_content  # that attempt acted: do not try another model on top of it
                    break
                if not self._is_failover_error(fb_content) and not self._is_model_unavailable(fb_content):
                    model_id = fb_model
                    content = fb_content
                    break

        already_wrote = _changed_the_workspace()
        if use_remote and self._is_model_unavailable(content):
            notice = _native_notice(content)
            api_error = (
                content.rstrip().rsplit("\n\n", 1)[-1].strip()[:240]
                if notice
                else (content.strip().splitlines()[0][:240] if content.strip() else "")
            )
            is_401 = content.startswith("Ошибка API (401") or bool(notice and notice.group("status") == "401")
            reason = "401: ключ недействителен или не подходит к этому API" if is_401 else "404"
            status_reason = self._t("status_reason_401") if is_401 else reason  # `reason` itself stays: it is part of the reply text below
            await on_status(self._t("status_model_unavailable", reason=status_reason))
            if already_wrote:
                # The turn already modified files; letting the built-in agent run
                # would overwrite the model's real work with synthesized stubs.
                content = (
                    f"**[Fallback]** `{model_id}` стал недоступен ({reason}) после того, как часть "
                    "инструментов уже изменила файлы. Встроенный Smart-агент не запускался, чтобы не "
                    "перезаписать эти правки. Нажмите `Ctrl+R` для повтора хода или продолжите другим промптом."
                )
            else:
                fallback_text = await self._run_smart_local_agent(
                    session=session,
                    user_msg=user_msg,
                    agent_mode=agent_mode,
                    invoke_tool=self._profile_guarded(invoke_tool),
                    on_status=on_status,
                )
                content = (
                    f"**[Fallback]** `{model_id}` недоступна ({reason}) — выполнен встроенный "
                    "Smart-агент без обращения к API.\n\n"
                    f"> Ошибка провайдера: {api_error}\n\n" + fallback_text
                )

        elapsed = round(time.perf_counter() - t0, 2)
        tokens_est = max(
            12, count_tokens(content) + sum(count_tokens(tc.output) for tc in tool_records)
        )
        if budget > 0 and budget_mode != "off":
            spent_after = spent_before + (tokens_est / 1000.0) * get_model_info(
                model_id, self.extra_models
            ).cost_per_1k
            old_pct = spent_before / budget
            new_pct = spent_after / budget
            crossed = max(
                (threshold for threshold in (0.5, 0.75, 0.9, 1.0) if old_pct < threshold <= new_pct),
                default=None,
            )
            if crossed is not None:
                content += (
                    f"\n\n**Budget:** ${spent_after:.4f} / ${budget:.2f} "
                    f"({new_pct * 100:.0f}% used)"
                )
        cost, priced = self._compute_turn_cost(model_id, tokens_est)
        self._record_usage(model_id, tokens_est, elapsed, session, precomputed=(cost, priced))
        if getattr(self, "_last_step_context_tokens", 0) > 0 and hasattr(session, "last_context_tokens"):
            session.last_context_tokens = int(self._last_step_context_tokens)
        if agent_mode == "autopilot" and getattr(session, "id", None):
            todo_dicts = [t.to_dict() if hasattr(t, "to_dict") else t for t in (session.todos or [])]
            has_open_todos = any(
                isinstance(td, dict) and td.get("status") in ("pending", "in_progress")
                for td in todo_dicts
            )
            blocked_reply = _reply_was_cut_short(content)
            ap_status = "incomplete" if (has_open_todos or blocked_reply) else "completed"
            self.storage.save_autopilot_state(
                session.id,
                {
                    "goal": (getattr(user_msg, "content", "") or "")[:400],
                    "status": ap_status,
                    "finished": ap_status == "completed",
                    "todos": todo_dicts,
                    "modified_files": sorted(session.modified_files.keys()),
                    "tool_calls": len(tool_records),
                },
            )
        return ChatMessage(
            id=short_id(),
            role="assistant",
            content=content,
            agent=agent_mode,
            model=model_id,
            tokens=tokens_est,
            input_tokens=int(getattr(self, "_turn_in", 0)),
            output_tokens=int(getattr(self, "_turn_out", 0)),
            cached_tokens=int(getattr(self, "_turn_cached", 0)),
            cost_usd=cost,
            cost_priced=priced,
            duration_s=elapsed,
            tool_calls=tool_records,
        )

    def _compute_turn_cost(self, model_id: str, total_tokens: int) -> tuple[float, bool]:
        info = get_model_info(model_id, self.extra_models)
        usage = {
            "input": 0,
            "output": max(0, int(total_tokens)),
            "reasoning": int(getattr(self, "_turn_reasoning", 0)),
            "cached": int(getattr(self, "_turn_cached", 0)),
        }
        if self._turn_in or self._turn_out:
            usage["input"] = int(self._turn_in)
            usage["output"] = int(self._turn_out)
        if getattr(self, "_turn_cost", 0.0) > 0:
            return round(float(self._turn_cost), 6), True
        return estimate_cost(
            usage,
            info.cost_per_1k if info.priced else 0.0,
            self.get_config(),
            known_price=info.priced,
            input_cost_per_1k=info.input_cost_per_1k if info.priced else 0.0,
            output_cost_per_1k=info.output_cost_per_1k if info.priced else 0.0,
            cached_input_cost_per_1k=info.cached_input_cost_per_1k if info.priced else 0.0,
        )

    def _record_usage(
        self,
        model_id: str,
        total_tokens: int,
        elapsed_s: float,
        session: Any = None,
        *,
        precomputed: tuple[float, bool] | None = None,
    ) -> None:
        """Books the turn in the usage ledger (replaces nothing, only adds)."""
        ledger = getattr(self, "usage", None)
        if ledger is None:
            return
        info = get_model_info(model_id, self.extra_models)
        usage = {
            "input": int(self._turn_in) if (self._turn_in or self._turn_out) else 0,
            "output": int(self._turn_out) if (self._turn_in or self._turn_out) else max(0, int(total_tokens)),
            "reasoning": int(getattr(self, "_turn_reasoning", 0)),
            "cached": int(getattr(self, "_turn_cached", 0)),
        }
        cost, priced = precomputed if precomputed is not None else self._compute_turn_cost(model_id, total_tokens)
        try:
            ledger.record(
                model_id,
                provider=info.provider or "",
                session=getattr(session, "id", "") or "",
                input_tokens=usage["input"],
                output_tokens=usage["output"],
                reasoning_tokens=usage["reasoning"],
                cached_tokens=usage["cached"],
                cost_usd=cost,
                priced=priced,
                duration_ms=int(elapsed_s * 1000),
            )
        except Exception:
            logger.debug("usage record failed", exc_info=True)

    async def _run_openai_compatible(
        self,
        session: Session,
        user_msg: ChatMessage,
        agent_mode: str,
        model_id: str,
        api_base: str,
        api_key: str,
        invoke_tool: Callable[[str, dict[str, Any]], Awaitable[ToolResult]],
        on_status: StatusHook,
        on_stream_chunk: StreamHook | None = None,
        on_thinking: ThinkingHook | None = None,
        on_reasoning_chunk: StreamHook | None = None,
    ) -> str:
        mode_note = MODE_NOTES.get(agent_mode.lower(), MODE_NOTES["build"])
        project_mem = self.storage.load_project_memory()
        memory_section = f"\nProject Rules & Memory:\n{project_mem}\n" if project_mem else ""
        rules_text = await load_rules(self.workspace, self.get_config())
        rules_section = f"\nProject Instructions:\n{rules_text}\n" if rules_text else ""
        skills_text = skills_prompt(load_skills(self.workspace))
        skills_section = f"\n{skills_text}\n" if skills_text else ""
        shell_note = (
            "Shell: Windows PowerShell 5.1 — write PowerShell commands "
            "(`Get-ChildItem`, `New-Item -ItemType Directory`, `$env:VAR`); "
            "Unix flags like `ls -la` fail."
            if os.name == "nt"
            else "Shell: POSIX sh/bash."
        )

        api_messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": SYSTEM_PROMPT_TEMPLATE.format(
                    workspace=self.workspace,
                    agent_mode=agent_mode.upper(),
                    shell_note=shell_note,
                    mode_note=mode_note,
                    memory_section=memory_section,
                    rules_section=rules_section,
                    skills_section=skills_section,
                ),
            }
        ]

        cfg_prompt = self.get_config()
        profile = PROMPT_PROFILES.get(
            str(cfg_prompt.get("prompt_profile", "default")).lower(), PROMPT_PROFILES["default"]
        )
        self._active_profile_tools = profile.get("allowed_tools")
        self._active_profile_readonly = bool(profile.get("read_only"))
        custom_agent_tools = cfg_prompt.get("agent_tools")
        if isinstance(custom_agent_tools, list):
            self._active_profile_tools = {str(tool) for tool in custom_agent_tools}
        system_text = api_messages[0]["content"]
        if agent_mode == "build" and cfg_prompt.get("plan_first", True):
            system_text += (
                "\n\nWORK STYLE: For multi-step tasks, begin your reply with a 1-3 line plan "
                "(short bullets) before the first tool call."
            )
        if profile["prompt"]:
            system_text += f"\n\n{profile['prompt']}"
        custom_agent_prompt = str(cfg_prompt.get("agent_prompt") or "").strip()
        if custom_agent_prompt:
            system_text += f"\n\n{custom_agent_prompt}"
        if getattr(self, "_autopilot_resume_note", ""):
            system_text += self._autopilot_resume_note
        api_messages[0]["content"] = system_text

        units: list[list[dict[str, Any]]] = []
        for m in session.messages:
            if m.role == "user":
                text = m.content
                image_parts: list[dict[str, Any]] = []
                if m is user_msg and m.attachments:
                    att_sem = asyncio.Semaphore(MAX_PARALLEL_TOOLS)

                    async def _read_attachment(rel: str) -> str:
                        if rel in VIRTUAL_ATTACHMENTS:
                            return await self._virtual_attachment(rel)
                        actual, offset, limit = self._attachment_spec(rel)
                        # Image attachments become vision content parts, not text.
                        suffix = Path(actual).suffix.lower()
                        if suffix in (".png", ".jpg", ".jpeg", ".webp", ".gif") and self.get_config().get("send_images", True):
                            try:
                                img_path = self.executor.resolve_path(actual)
                                if img_path.exists() and img_path.stat().st_size <= 5 * 1024 * 1024:
                                    import base64 as _b64

                                    b64 = _b64.b64encode(img_path.read_bytes()).decode("ascii")
                                    mime = {
                                        ".png": "image/png",
                                        ".jpg": "image/jpeg",
                                        ".jpeg": "image/jpeg",
                                        ".webp": "image/webp",
                                        ".gif": "image/gif",
                                    }[suffix]
                                    image_parts.append(  # noqa: B023 - awaited within this iteration
                                        {
                                            "type": "image_url",
                                            "image_url": {"url": f"data:{mime};base64,{b64}"},
                                        }
                                    )
                                    return f"(image attached: {rel})"
                            except Exception:
                                logger.debug("image attachment failed: %s", rel, exc_info=True)
                        async with att_sem:  # noqa: B023 - awaited within this iteration
                            res = await self.executor.execute(
                                "read",
                                {"filePath": actual, "offset": offset, "limit": limit},
                                agent_mode,
                            )
                        return f'<file path="{rel}">\n{res.output}\n</file>'

                    attached_blocks = await asyncio.gather(*(_read_attachment(rel) for rel in m.attachments))
                    text = "\n\n".join(attached_blocks) + "\n\n" + text
                if image_parts:
                    content: Any = [{"type": "text", "text": text}, *image_parts]
                    units.append([{"role": "user", "content": content}])
                else:
                    units.append([{"role": "user", "content": text}])
            elif m.role == "assistant":
                assistant_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": m.content or "",
                }
                tool_messages: list[dict[str, Any]] = []
                if m.tool_calls:
                    calls: list[dict[str, Any]] = []
                    for tc in m.tool_calls:
                        try:
                            args_repr = json.dumps(tc.arguments, ensure_ascii=False)
                        except (TypeError, ValueError):
                            args_repr = "{}"
                        call_id = f"call_{tc.id}"
                        calls.append(
                            {
                                "id": call_id,
                                "type": "function",
                                "function": {"name": tc.name, "arguments": args_repr},
                            }
                        )
                        payload = tc.output or ""
                        if tc.diff:
                            payload = f"{payload}\n\nDiff:\n{tc.diff}" if payload else f"Diff:\n{tc.diff}"
                        tool_messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call_id,
                                "name": tc.name,
                                "content": payload[:TOOL_HISTORY_CHARS],
                            }
                        )
                    assistant_msg["tool_calls"] = calls
                units.append([assistant_msg] + tool_messages)
        # Trim history by the model's context window (in tokens), not by a
        # fixed number of turns; the newest unit is always kept.
        window = int(get_model_info(model_id, self.extra_models).context_window or 128_000)
        reserve = int(cfg_prompt.get("max_tokens") or 4096)
        room = max(2000, int(window * 0.8) - reserve - self._message_tokens(api_messages[0]))
        picked: list[list[dict[str, Any]]] = []
        used_tokens = 0
        for unit in reversed(units[-MAX_HISTORY_UNITS:]):
            unit_tokens = sum(self._message_tokens(m) for m in unit)
            if picked and used_tokens + unit_tokens > room:
                break
            picked.append(unit)
            used_tokens += unit_tokens
        for unit in reversed(picked):
            api_messages.extend(unit)

        headers = self._build_headers(api_key)

        cfg_limits = self.get_config()
        max_steps = self._step_limit(cfg_limits, agent_mode)
        raw_max_cost = cfg_limits.get("max_cost_usd")
        max_cost = float(raw_max_cost) if raw_max_cost not in (None, "", 0, "0") else None
        cost_per_1k = get_model_info(model_id, self.extra_models).cost_per_1k
        spent_usd = 0.0

        async def _drive_steps(client: httpx.AsyncClient) -> str:
            nonlocal spent_usd
            await on_status(self._t("status_request", model=model_id))
            step_texts: list[str] = []
            loop_guard = _LoopGuard()

            async def cumulative_chunk(partial: str) -> None:
                # The app renders ONE live card per turn: feed it the text of
                # every step so far, not just the current one.
                parts = [*step_texts, partial] if partial else list(step_texts)
                if on_stream_chunk is not None:
                    await on_stream_chunk("\n\n".join(p for p in parts if p))

            turn_deadline = self._turn_deadline(cfg_limits)
            for _step in range(max_steps):
                if _step > 0 and turn_deadline is not None and time.monotonic() > turn_deadline:
                    return self._with_earlier_steps(self._turn_timeout_notice(cfg_limits), step_texts)
                if _step > 0 and cfg_limits.get("auto_compact", True) and len(api_messages) > 6:
                    threshold = int(cfg_limits.get("auto_compact_at", 85))
                    cur_tokens = sum(self._message_tokens(m) for m in api_messages) + self._tool_schema_tokens()
                    if window and cur_tokens / window * 100 >= threshold:
                        # head: the system prompt and the user's message; if the history was trimmed so that
                        # it starts with an assistant tool call, nothing but the system prompt is kept
                        head_end = 2 if len(api_messages) > 1 and api_messages[1].get("role") == "user" else 1
                        cut = max(head_end, len(api_messages) - 4)
                        # The tail must not start with a `tool` result whose assistant `tool_calls` were
                        # folded into the summary (providers answer 400): back up to the call's owner.
                        while cut > head_end and api_messages[cut].get("role") == "tool":
                            cut -= 1
                        middle = api_messages[head_end:cut]
                        if len(middle) >= 2:
                            if on_status is not None:
                                await on_status(self._t("status_predictive_compact_step", tokens=cur_tokens, window=window))
                            bullets: list[str] = []
                            for mm in middle[-12:]:
                                role = mm.get("role", "")
                                txt = str(mm.get("content") or "").strip().replace("\n", " ")
                                if txt:
                                    bullets.append(f"- [{role}] {txt[:180]}")
                            summary_note = (
                                "**[Compacted mid-turn]** Earlier tool steps condensed:\n"
                                + ("\n".join(bullets) if bullets else "- (earlier tool calls)")
                            )
                            api_messages[:] = [
                                *api_messages[:head_end],
                                # after a real user message the summary is the assistant's; with no user
                                # message in front it must itself be a user turn (a conversation cannot
                                # open with an assistant one)
                                {"role": "assistant" if head_end == 2 else "user", "content": summary_note},
                                *api_messages[cut:],
                            ]
                self._step_usage = None
                if on_thinking is not None:
                    await on_thinking(True)
                _last_msg = api_messages[-1] if api_messages else {}
                self._emit_trace(
                    "llm_request",
                    step=_step,
                    model=model_id,
                    message_count=len(api_messages),
                    last_role=str(_last_msg.get("role") or ""),
                    last_preview=str(_last_msg.get("content") or "")[:500],
                )
                _req_t0 = time.perf_counter()
                try:
                    if on_stream_chunk is not None:
                        ok, content, tool_calls = await self._stream_chat_step(
                            client=client,
                            url=f"{api_base}/chat/completions",
                            headers=headers,
                            model_id=model_id,
                            messages=api_messages,
                            on_stream_chunk=cumulative_chunk,
                            on_status=on_status,
                            on_reasoning_chunk=on_reasoning_chunk,
                        )
                    else:
                        ok, content, tool_calls = await self._non_stream_chat_step(
                            client=client,
                            url=f"{api_base}/chat/completions",
                            headers=headers,
                            model_id=model_id,
                            messages=api_messages,
                            on_status=on_status,
                            on_reasoning_chunk=on_reasoning_chunk,
                        )
                finally:
                    if on_thinking is not None:
                        await on_thinking(False)
                self._emit_trace(
                    "llm_response",
                    step=_step,
                    model=model_id,
                    ok=ok,
                    latency_ms=round((time.perf_counter() - _req_t0) * 1000, 1),
                    content_preview=str(content or "")[:1500],
                    tool_calls=[
                        {
                            "name": str((tc.get("function") or {}).get("name") or ""),
                            "arguments": str((tc.get("function") or {}).get("arguments") or "")[:400],
                        }
                        for tc in (tool_calls or [])
                    ],
                    usage=self._step_usage,
                )
                if not ok:
                    return self._with_earlier_steps(content, step_texts)

                self._account_step(api_messages, content, tool_calls)
                if _step == 0 and content and tool_calls and on_status is not None:
                    first_line = next((ln.strip() for ln in content.splitlines() if ln.strip()), "")
                    if first_line:
                        try:
                            await on_status(f"plan: {first_line[:64]}")
                        except Exception:
                            logger.debug("status hook failed", exc_info=True)

                if not tool_calls:
                    # The reply must carry the text of every step of the turn,
                    # not just the last one (search/export/next-context depend on it).
                    parts = [*step_texts, content] if content and content.strip() else list(step_texts)
                    full = "\n\n".join(p for p in parts if p and p.strip())
                    return full or content or "(пустой ответ модели)"

                if content and content.strip():
                    step_texts.append(content)

                call_sig = json.dumps(
                    [
                        (
                            (tc.get("function") or {}).get("name", ""),
                            (tc.get("function") or {}).get("arguments", ""),
                        )
                        for tc in tool_calls
                    ],
                    sort_keys=True,
                )
                if loop_guard.stuck(call_sig):
                    parts = [*step_texts, content] if content and content.strip() else list(step_texts)
                    full = "\n\n".join(p for p in parts if p and p.strip())
                    note = "\n\n[Loop guard] Stopped: the model keeps repeating the same tool calls."
                    return (full + note) if full else note.strip()

                self._ensure_call_ids(tool_calls)
                api_messages.append(
                    {
                        "role": "assistant",
                        "content": content or "",
                        # Internal flags (length_truncated) never go back to the provider.
                        "tool_calls": [
                            {k: v for k, v in tc.items() if k != "length_truncated"}
                            for tc in tool_calls
                        ],
                    }
                )
                await self._dispatch_tool_calls(
                    tool_calls=tool_calls,
                    api_messages=api_messages,
                    invoke_tool=invoke_tool,
                    on_status=on_status,
                )
                loop_guard.note("\n".join(str(m.get("content") or "") for m in api_messages[-max(1, len(tool_calls)):]))
                hint = "" if self._active_profile_readonly else loop_guard.progress(
                    [str((tc.get("function") or {}).get("name") or "") for tc in tool_calls]
                )
                if hint and api_messages and api_messages[-1].get("role") == "tool":
                    api_messages[-1]["content"] = str(api_messages[-1].get("content") or "") + hint
                spent_usd += (
                    sum(count_tokens(str(m.get("content") or "")) for m in api_messages) / 1000.0
                ) * cost_per_1k
                if max_cost is not None and spent_usd >= max_cost:
                    return self._with_earlier_steps(
                        f"Достигнут лимит стоимости (${max_cost:.2f}, оценка ${spent_usd:.2f}). "
                        "Увеличьте `max_cost_usd` в конфиге, чтобы продолжить.",
                        step_texts,
                    )

            notice = f"**[Max steps]** Достигнут лимит шагов вызова инструментов ({max_steps}). Продолжите ход следующим сообщением или поднимите `max_steps` в конфиге."
            parts = [*step_texts, notice]
            return "\n\n".join(p for p in parts if p and p.strip())

        try:
            if self.http_client is not None:
                return await _drive_steps(self.http_client)
            async with _http_client(75.0) as client:
                return await _drive_steps(client)
        finally:
            self._active_profile_tools = None
            self._active_profile_readonly = False

    @staticmethod
    def _parse_tool_args(raw_args: Any) -> dict[str, Any]:
        if isinstance(raw_args, dict):
            return raw_args
        parsed, _note = load_tool_args(raw_args)
        return parsed or {}

    @staticmethod
    def _tool_args_invalid(raw_args: Any) -> bool:
        """True when arguments are present but are not a valid JSON object."""
        if isinstance(raw_args, dict) or raw_args is None:
            return False
        if not isinstance(raw_args, str) or not raw_args.strip():
            return False
        return load_tool_args(raw_args)[0] is None

    def _format_tool_message(self, tc_id: str, fn_name: str, res: ToolResult) -> dict[str, Any]:
        out_payload = res.output
        if res.diff:
            out_payload += f"\n\nDiff:\n{res.diff}"
        limit = 6000
        try:
            limit = max(500, int((self.get_config() or {}).get("tool_output_chars", 6000)))
        except (TypeError, ValueError):
            limit = 6000
        if len(out_payload) > limit:
            out_payload = (
                out_payload[:limit]
                + f"\n\n[... truncated: {len(out_payload)} → {limit} chars; use grep or read with offset/limit]"
            )
        return {
            "role": "tool",
            "tool_call_id": tc_id,
            "name": fn_name,
            "content": out_payload,
        }

    async def _dispatch_tool_calls(
        self,
        tool_calls: list[dict[str, Any]],
        api_messages: list[dict[str, Any]],
        invoke_tool: Callable[[str, dict[str, Any]], Awaitable[ToolResult]],
        on_status: StatusHook,
        results_sink: dict[str, ToolResult] | None = None,
    ) -> None:
        """Runs contiguous read-only tool calls in parallel (Semaphore=4), keeping mutating tools as barriers."""

        async def _safe_invoke(name: str, args: dict[str, Any]) -> ToolResult:
            # One crashed tool must not kill the whole turn: report it to the
            # model as a failed tool result and keep going.
            if self._active_profile_readonly and name in {"write", "edit", "multi_edit", "apply_patch"}:
                return ToolResult(
                    False,
                    "rejected by profile",
                    "The active prompt profile is read-only; the tool was not run.",
                )
            if self._active_profile_tools is not None and name not in self._active_profile_tools:
                return ToolResult(
                    False,
                    "rejected by profile",
                    f"Tool `{name}` is not allowed by the active prompt profile.",
                )
            try:
                return await invoke_tool(name, args)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("tool %s crashed", name, exc_info=True)
                return ToolResult(
                    False,
                    f"{name} crashed: {type(exc).__name__}",
                    f"Tool `{name}` failed with an internal error: {type(exc).__name__}: {exc}",
                )

        def _emit(tc: dict[str, Any], fn_name: str, res: ToolResult) -> None:
            tc_id = tc.get("id") or f"call_{short_id()}"
            tc["id"] = tc_id
            if results_sink is not None:
                results_sink[tc_id] = res
            api_messages.append(self._format_tool_message(tc_id, fn_name, res))

        batches: list[list[tuple[dict[str, Any], str, dict[str, Any]]]] = []
        for tc in tool_calls:
            fn = tc.get("function") or {}
            fn_name = fn.get("name", "")
            parsed_args = self._parse_tool_args(fn.get("arguments"))
            if tc.get("length_truncated") and not parsed_args and fn.get("arguments"):
                _emit(
                    tc,
                    fn_name,
                    ToolResult(
                        False,
                        "response truncated",
                        "The model's tool-call arguments were cut off by max_tokens; the tool was not run.",
                    ),
                )
                continue
            if self._tool_args_invalid(fn.get("arguments")):
                _emit(
                    tc,
                    fn_name,
                    ToolResult(
                        False,
                        "invalid JSON arguments",
                        "invalid JSON arguments: the tool-call arguments are not a complete JSON "
                        "object (the response was probably cut off); the tool was not run. "
                        "Resend the call with valid JSON arguments.",
                    ),
                )
                continue
            item = (tc, fn_name, parsed_args)
            if fn_name in READONLY_TOOLS and batches and batches[-1][0][1] in READONLY_TOOLS:
                batches[-1].append(item)
            else:
                batches.append([item])

        for batch in batches:
            if len(batch) == 1:
                tc, fn_name, parsed_args = batch[0]
                _emit(tc, fn_name, await _safe_invoke(fn_name, parsed_args))
            else:
                await on_status(self._t("status_parallel_tools", count=len(batch)))
                sem = asyncio.Semaphore(MAX_PARALLEL_TOOLS)

                async def _bounded_call(name: str, args: dict[str, Any], sem: asyncio.Semaphore = sem) -> ToolResult:
                    async with sem:
                        return await _safe_invoke(name, args)

                results = await asyncio.gather(
                    *(_bounded_call(fn_name, parsed_args) for _, fn_name, parsed_args in batch)
                )
                for (tc, fn_name, _), res in zip(batch, results, strict=True):
                    _emit(tc, fn_name, res)

    async def _apply_chat_params(self, payload: dict[str, Any], model_id: str) -> dict[str, Any]:
        plugins = getattr(self.executor, "plugins", None)
        if plugins is None:
            return payload
        context = await plugins.trigger(
            "chat.params",
            {"payload": payload, "model": model_id, "model_id": model_id},
        )
        updated = context.get("payload")
        return updated if isinstance(updated, dict) else payload

    def _activate_profile(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """Loads the prompt profile / custom tool list into the engine state."""
        profile = PROMPT_PROFILES.get(
            str(cfg.get("prompt_profile", "default")).lower(), PROMPT_PROFILES["default"]
        )
        self._active_profile_tools = profile.get("allowed_tools")
        self._active_profile_readonly = bool(profile.get("read_only"))
        custom_agent_tools = cfg.get("agent_tools")
        if isinstance(custom_agent_tools, list):
            self._active_profile_tools = {str(tool) for tool in custom_agent_tools}
        return profile

    def _account_native(self, usage: dict[str, Any] | None, request_text: str, response_text: str) -> int:
        """Books one native-protocol call into the turn totals; returns its token total."""
        split = split_usage(usage) if usage else None
        if split and (split["input"] or split["output"]):
            tokens_in, tokens_out = split["input"], split["output"]
        else:
            tokens_in, tokens_out = count_tokens(request_text), count_tokens(response_text)
        self._turn_in += tokens_in
        self._turn_out += tokens_out
        billed_in = float(tokens_in)
        if usage and "prompt_tokens" not in usage:
            # Anthropic prices cache reads at ~10% and cache writes at ~125% of the input rate.
            read = int(usage.get("cache_read_input_tokens") or 0)
            created = int(usage.get("cache_creation_input_tokens") or 0)
            billed_in = tokens_in - read - created + 0.1 * read + 1.25 * created
        return int(billed_in + tokens_out)

    async def _run_native_calls(
        self,
        calls: list[tuple[str, str, dict[str, Any]]],
        invoke_tool: Callable[[str, dict[str, Any]], Awaitable[ToolResult]],
        on_status: StatusHook,
    ) -> list[tuple[str, ToolResult, str]]:
        """Runs `(id, name, args)` calls through the shared dispatcher (profiles,
        read-only batching, crash isolation) and returns `(id, result, text)` in order.
        `text` is never empty so a tool result is always written back."""
        tool_calls = [
            {
                "id": cid,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
            }
            for cid, name, args in calls
        ]
        sink: dict[str, ToolResult] = {}
        await self._dispatch_tool_calls(tool_calls, [], invoke_tool, on_status, results_sink=sink)
        out: list[tuple[str, ToolResult, str]] = []
        for cid, name, _ in calls:
            res = sink.get(cid) or ToolResult(False, "no result", "Tool produced no result.")
            body = self._format_tool_message(cid, name, res)["content"]
            out.append((cid, res, body or res.summary or "(no output)"))
        return out

    async def _gemini_step(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        api_key: str,
        payload: dict[str, Any],
        on_status: StatusHook,
        on_text: StreamHook | None,
        stream: bool,
    ) -> tuple[str | None, list[dict[str, Any]], dict[str, Any] | None, str]:
        """One Gemini call: `(error, parts, usageMetadata, finishReason)`. Streams (`alt=sse`) when asked to;
        a server that answers with plain JSON is read as one response. Retries 429/5xx and network errors
        until the first byte has arrived."""
        url = f"{base_url}:streamGenerateContent" if stream else f"{base_url}:generateContent"
        params = {"key": api_key, **({"alt": "sse"} if stream else {})}
        for attempt in range(1, self.retry_attempts + 1):
            last_try = attempt >= self.retry_attempts
            chunks: list[dict[str, Any]] = []
            live_text = ""
            retry_error = ""
            try:
                async with client.stream(
                    "POST", url, params=params, headers={"Content-Type": "application/json"}, json=payload
                ) as resp:
                    if resp.status_code in RETRYABLE_STATUS and not last_try:
                        delay = self._retry_delay(attempt, resp)
                        await on_status(self._t("status_http_retry", code=resp.status_code, attempt=attempt, total=self.retry_attempts - 1, delay=delay))
                        await asyncio.sleep(delay)
                        continue
                    if resp.status_code >= 400:
                        text = (await resp.aread()).decode("utf-8", "replace")
                        return f"Gemini API error ({resp.status_code}): {_one_paragraph(text[:300])}", [], None, ""
                    if "text/event-stream" in resp.headers.get("content-type", ""):
                        async for line in resp.aiter_lines():
                            if not line.startswith("data:"):
                                continue
                            try:
                                event = json.loads(line[5:].strip())
                            except ValueError:
                                continue
                            if not isinstance(event, dict):
                                continue
                            error = event.get("error")
                            if isinstance(error, dict):  # an error sent after the 200 headers
                                code = int(error.get("code") or 0)
                                message = f"Gemini API error ({code or 'stream'}): {_one_paragraph(str(error.get('message', ''))[:300])}"
                                if chunks:
                                    chunks.append({"candidates": [{"finishReason": "STREAM_ERROR"}]})
                                    break
                                if code in RETRYABLE_STATUS and not last_try:
                                    retry_error = message
                                    break
                                return message, [], None, ""
                            chunks.append(event)
                            if on_text is not None:
                                added = self._gemini_merge([event])[0][1]
                                if added:
                                    live_text += added
                                    await on_text(live_text)
                        if retry_error:
                            delay = self._retry_delay(attempt)
                            await on_status(self._t("status_gemini_retry", error=retry_error[:80], attempt=attempt, total=self.retry_attempts - 1, delay=delay))
                            await asyncio.sleep(delay)
                            continue
                    else:
                        try:
                            data = json.loads(await resp.aread())
                        except ValueError:
                            data = None
                        chunks = [c for c in (data if isinstance(data, list) else [data]) if isinstance(c, dict)]
                    if not chunks:
                        return "Gemini error: malformed response", [], None, ""
                    return self._gemini_result(chunks)
            except httpx.HTTPError as exc:
                if chunks:  # part of the answer already arrived: keep it, say so, never re-send
                    chunks.append({"candidates": [{"finishReason": "STREAM_ERROR"}]})
                    return self._gemini_result(chunks)
                if last_try:
                    return f"Gemini network error: {exc}", [], None, ""
                delay = self._retry_delay(attempt)
                await on_status(self._t("status_net_retry", exc=exc, attempt=attempt, total=self.retry_attempts - 1, delay=delay))
                await asyncio.sleep(delay)
        return "Gemini network error: retry attempts exhausted", [], None, ""

    def _gemini_result(
        self, chunks: list[dict[str, Any]]
    ) -> tuple[str | None, list[dict[str, Any]], dict[str, Any] | None, str]:
        (parts, _text), meta, finish, blocked = self._gemini_merge(chunks)
        if not parts:
            if blocked:
                return f"Gemini error: the response was blocked ({blocked})", [], meta, ""
            return f"Gemini error: empty response (finish reason: {finish or 'none'})", [], meta, ""
        return None, parts, meta, finish

    @staticmethod
    def _gemini_merge(
        chunks: list[dict[str, Any]]
    ) -> tuple[tuple[list[dict[str, Any]], str], dict[str, Any] | None, str, str]:
        """Merges streamed chunks: `((parts, text), usageMetadata, finishReason, blockReason)`.
        Consecutive text parts are joined; function calls are kept whole."""
        parts: list[dict[str, Any]] = []
        meta: dict[str, Any] | None = None
        finish = ""
        blocked = ""
        for chunk in chunks:
            if not isinstance(chunk, dict):
                continue
            if isinstance(chunk.get("usageMetadata"), dict):
                meta = chunk["usageMetadata"]
            feedback = chunk.get("promptFeedback")
            if isinstance(feedback, dict) and feedback.get("blockReason"):
                blocked = str(feedback["blockReason"])
            candidates = chunk.get("candidates")
            candidate = candidates[0] if isinstance(candidates, list) and candidates and isinstance(candidates[0], dict) else {}
            if candidate.get("finishReason"):
                finish = str(candidate["finishReason"])
                if finish not in ("STOP", "MAX_TOKENS", "STREAM_ERROR"):
                    blocked = blocked or finish
            content = candidate.get("content")
            raw_parts = content.get("parts") if isinstance(content, dict) else None
            for part in raw_parts if isinstance(raw_parts, list) else []:
                if not isinstance(part, dict):
                    continue
                if "functionCall" in part and not isinstance(part.get("functionCall"), dict):
                    part = {k: v for k, v in part.items() if k != "functionCall"}  # drop the malformed call, keep any text
                    if not part:
                        continue
                if part.get("thought"):
                    continue  # reasoning summaries are not part of the answer
                if "text" in part and parts and "text" in parts[-1] and "functionCall" not in parts[-1]:
                    extra = {k: v for k, v in part.items() if k != "text"}  # e.g. a thoughtSignature on a later chunk
                    parts[-1] = {**parts[-1], **extra, "text": str(parts[-1].get("text", "")) + str(part.get("text", ""))}
                elif "functionCall" in part and not isinstance(part.get("functionCall"), dict):
                    continue  # a malformed call is not a part: an otherwise empty reply becomes an "empty response" error
                else:
                    parts.append(dict(part))
        text = "".join(str(part.get("text", "")) for part in parts if "text" in part)
        return (parts, text), meta, finish, blocked

    async def _run_gemini_compatible(
        self,
        session: Session,
        user_msg: ChatMessage,
        agent_mode: str,
        model_id: str,
        api_base: str,
        api_key: str,
        invoke_tool: Callable[[str, dict[str, Any]], Awaitable[ToolResult]],
        on_status: StatusHook,
        on_stream_chunk: StreamHook | None = None,
    ) -> str:
        """Native Google Gemini generateContent path (`protocol: gemini`)."""
        cfg = self.get_config()
        base = api_base.rstrip("/").removesuffix("/chat/completions")
        model = model_id.split("/", 1)[1] if "/" in model_id else model_id
        system_text = SYSTEM_PROMPT_TEMPLATE.format(
            workspace=self.workspace,
            agent_mode=agent_mode.upper(),
            shell_note="Shell: Windows PowerShell 5.1." if os.name == "nt" else "Shell: POSIX sh/bash.",
            **await self._native_prompt_parts(cfg, agent_mode),
        )
        profile = self._activate_profile(cfg)
        if profile.get("prompt"):
            system_text += f"\n\n{profile['prompt']}"
        contents: list[dict[str, Any]] = []
        for message in session.messages:
            if message.role == "user":
                text = message.content
                if message is user_msg and message.attachments:
                    attached = [await self._text_attachment(rel, agent_mode) for rel in message.attachments]
                    text = "\n\n".join(attached) + "\n\n" + text
                user_parts: list[dict[str, Any]] = [{"text": text}]
                if message is user_msg:
                    for rel in message.attachments:
                        image = self._image_attachment(rel)
                        if image is not None:
                            user_parts.append({"inlineData": {"mimeType": image[0], "data": image[1]}})
                contents.append({"role": "user", "parts": user_parts})
            elif message.role == "assistant":
                parts: list[dict[str, Any]] = []
                if message.content:
                    parts.append({"text": message.content})
                for call in message.tool_calls:
                    parts.append({"functionCall": {"name": call.name, "args": call.arguments}})
                if parts:
                    contents.append({"role": "model", "parts": parts})
                # Every functionResponse of the turn goes into ONE user message,
                # including calls whose output was empty.
                responses = [
                    {
                        "functionResponse": {
                            "name": call.name,
                            "response": {"content": (call.output or "(no output)")[:8000]},
                        }
                    }
                    for call in message.tool_calls
                ]
                if responses:
                    contents.append({"role": "user", "parts": responses})
        tools = []
        for schema in self._tools_for_payload():
            function = schema.get("function") or {}
            tools.append(
                {
                    "name": function.get("name"),
                    "description": function.get("description", ""),
                    "parameters": function.get("parameters") or {"type": "object", "properties": {}},
                }
            )
        endpoint = f"{base}/models/{model}"
        client_ctx = self.http_client or _http_client(120.0)
        max_steps = self._step_limit(cfg, agent_mode)
        loop_guard = _LoopGuard()
        raw_max_cost = cfg.get("max_cost_usd")
        max_cost = float(raw_max_cost) if raw_max_cost not in (None, "", 0, "0") else None
        cost_per_1k = get_model_info(model_id, self.extra_models).cost_per_1k
        spent = 0.0
        step_texts: list[str] = []
        streaming = bool(cfg.get("stream", True)) and on_stream_chunk is not None

        def _joined(extra: str = "") -> str:
            return "\n\n".join(p for p in [*step_texts, extra] if p and p.strip())

        async def _live_text(partial: str) -> None:
            if on_stream_chunk is not None:
                await on_stream_chunk("\n\n".join(p for p in [*step_texts, partial] if p and p.strip()))

        try:
            turn_deadline = self._turn_deadline(cfg)
            for _step in range(max_steps):
                if _step > 0 and turn_deadline is not None and time.monotonic() > turn_deadline:
                    return _joined(self._turn_timeout_notice(cfg))
                payload: dict[str, Any] = {
                    "contents": contents,
                    "systemInstruction": {"parts": [{"text": system_text}]},
                    "generationConfig": {"maxOutputTokens": int(cfg.get("max_tokens") or default_max_output_tokens(model_id))},
                }
                gemini_budget = self._thinking_budget(cfg)
                if gemini_budget and re.search(r"gemini-(2\.5|[3-9])", model_id.lower()):
                    # thinking models only; function-call parts keep their `thoughtSignature` (see _gemini_merge)
                    payload["generationConfig"]["thinkingConfig"] = {"thinkingBudget": gemini_budget}
                if tools:  # plan mode too: the executor enforces read-only, and the history may hold tool blocks
                    payload["tools"] = [{"functionDeclarations": tools}]
                error, parts, meta, finish = await self._gemini_step(
                    client_ctx, endpoint, api_key, payload, on_status, _live_text if streaming else None, streaming
                )
                if error is not None:
                    return _joined(error)
                text = "".join(str(part.get("text", "")) for part in parts if "text" in part)
                calls = [part["functionCall"] for part in parts if isinstance(part.get("functionCall"), dict)]
                usage = (
                    {
                        "prompt_tokens": meta.get("promptTokenCount") or 0,
                        # thinking models bill their reasoning tokens as output
                        "completion_tokens": (meta.get("candidatesTokenCount") or 0) + (meta.get("thoughtsTokenCount") or 0),
                    }
                    if isinstance(meta, dict)
                    else None
                )
                step_tokens = self._account_native(
                    usage, json.dumps(payload, ensure_ascii=False), json.dumps(parts, ensure_ascii=False)
                )
                if finish == "MAX_TOKENS" and calls:
                    calls = []  # its arguments may be cut off mid-way: never run them
                    text += "\n\n[! ответ оборван: достигнут лимит max_tokens, вызов инструмента не выполнен]"
                if not calls:
                    if finish == "MAX_TOKENS" and "max_tokens" not in text[-120:]:
                        text += "\n\n[! ответ оборван: достигнут лимит max_tokens]"
                    elif finish == "STREAM_ERROR":
                        text += "\n\n[! поток прерван: ответ получен не полностью]"
                    elif finish not in ("", "STOP", "MAX_TOKENS"):
                        text += f"\n\n[! ответ оборван: Gemini остановил ответ ({finish})]"
                    full = _joined(text)
                    if on_stream_chunk is not None and full:
                        await on_stream_chunk(full)
                    return full
                if text.strip():
                    step_texts.append(text)
                if loop_guard.stuck(json.dumps([(c.get("name"), c.get("args")) for c in calls], sort_keys=True, default=str)):
                    return _joined("[Loop guard] Stopped: the model keeps repeating the same tool calls.")
                contents.append({"role": "model", "parts": parts})
                results = await self._run_native_calls(
                    [
                        (f"g{index}", str(call.get("name") or ""), dict(call.get("args") or {}))
                        for index, call in enumerate(calls)
                    ],
                    invoke_tool,
                    on_status,
                )
                contents.append(
                    {
                        "role": "user",
                        "parts": [
                            {
                                "functionResponse": {
                                    "name": str(call.get("name") or ""),
                                    "response": {"content": body_text[:8000] or "(no output)"},
                                }
                            }
                            for call, (_cid, _res, body_text) in zip(calls, results, strict=False)
                        ],
                    }
                )
                loop_guard.note("\n".join(body_text for _cid, _res, body_text in results))
                hint = "" if self._active_profile_readonly else loop_guard.progress([str(call.get("name") or "") for call in calls])
                if hint and results:
                    last_resp = contents[-1]["parts"][-1]["functionResponse"]["response"]
                    last_resp["content"] = str(last_resp.get("content") or "") + hint
                spent += step_tokens / 1000.0 * cost_per_1k
                if max_cost is not None and spent >= max_cost:
                    return _joined(f"Достигнут лимит стоимости (${max_cost:.2f}, оценка ${spent:.2f}).")
            return _joined(f"Gemini turn stopped: step limit ({max_steps}) reached.")
        finally:
            self._active_profile_tools = None
            self._active_profile_readonly = False
            if self.http_client is None:
                await client_ctx.aclose()

    @staticmethod
    def _with_cache_breakpoint(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """A copy of `messages` whose last content block carries `cache_control`, so Anthropic caches the whole
        conversation prefix and a long tool loop re-reads it at the cached price instead of paying for it
        again on every step. The stored history is left untouched."""
        if not messages:
            return messages
        last = messages[-1]
        content = last.get("content")
        if isinstance(content, str):
            if not content.strip():
                return messages  # the API rejects empty text blocks
            blocks: list[dict[str, Any]] = [{"type": "text", "text": content}]
        elif isinstance(content, list) and content:
            blocks = [dict(b) if isinstance(b, dict) else b for b in content]
        else:
            return messages
        if not isinstance(blocks[-1], dict):
            return messages
        blocks[-1] = {**blocks[-1], "cache_control": {"type": "ephemeral"}}
        return [*messages[:-1], {**last, "content": blocks}]

    async def _anthropic_step(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        on_status: StatusHook,
        on_text: StreamHook | None,
        stream: bool,
    ) -> tuple[str | None, list[dict[str, Any]], dict[str, Any] | None, str]:
        """One Messages API call: `(error, content blocks, usage, stop_reason)`.

        Streams (SSE) when asked to, so text appears while it is written; a server that answers with plain
        JSON anyway (proxies, mocks) is read as one response. 429/5xx and network failures are retried
        until the first byte of the answer has arrived."""
        body = {**payload, "stream": True} if stream else payload
        for attempt in range(1, self.retry_attempts + 1):
            last_try = attempt >= self.retry_attempts
            try:
                async with client.stream("POST", endpoint, headers=headers, json=body) as resp:
                    if resp.status_code in RETRYABLE_STATUS and not last_try:
                        delay = self._retry_delay(attempt, resp)
                        await on_status(self._t("status_http_retry", code=resp.status_code, attempt=attempt, total=self.retry_attempts - 1, delay=delay))
                        await asyncio.sleep(delay)
                        continue
                    if resp.status_code >= 400:
                        text = (await resp.aread()).decode("utf-8", "replace")
                        return f"Anthropic API error ({resp.status_code}): {_one_paragraph(text[:300])}", [], None, ""
                    if "text/event-stream" not in resp.headers.get("content-type", ""):
                        raw = await resp.aread()
                        try:
                            data = json.loads(raw)
                        except ValueError:
                            data = None
                        if not isinstance(data, dict):
                            return "Anthropic error: malformed JSON response", [], None, ""
                        usage = data.get("usage") if isinstance(data.get("usage"), dict) else None
                        content = data.get("content")
                        blocks_in = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
                        return None, blocks_in, usage, str(data.get("stop_reason") or "")
                    result = await self._read_anthropic_sse(resp, on_text)
                    if result[0] and "overloaded_error" in result[0] and not last_try:
                        delay = self._retry_delay(attempt)
                        await on_status(self._t("status_anthropic_overloaded", attempt=attempt, total=self.retry_attempts - 1, delay=delay))
                        await asyncio.sleep(delay)
                        continue
                    return result
            except httpx.HTTPError as exc:
                if last_try:
                    return f"Anthropic network error: {exc}", [], None, ""
                delay = self._retry_delay(attempt)
                await on_status(self._t("status_net_retry", exc=exc, attempt=attempt, total=self.retry_attempts - 1, delay=delay))
                await asyncio.sleep(delay)
        return "Anthropic network error: retry attempts exhausted", [], None, ""

    @staticmethod
    async def _read_anthropic_sse(
        resp: httpx.Response, on_text: StreamHook | None
    ) -> tuple[str | None, list[dict[str, Any]], dict[str, Any] | None, str]:
        """Assembles content blocks from a Messages API event stream."""
        blocks: dict[int, dict[str, Any]] = {}
        partial_json: dict[int, str] = {}
        usage: dict[str, Any] = {}
        closed: set[int] = set()
        stop_reason = ""
        text_so_far = ""

        def merge_usage(extra: Any) -> None:
            if isinstance(extra, dict):
                for key, value in extra.items():
                    if value is None:
                        continue  # a null must not erase what message_start reported
                    old = usage.get(key)
                    usage[key] = max(old, value) if isinstance(old, (int, float)) and isinstance(value, (int, float)) else value

        try:
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                try:
                    event = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if not isinstance(event, dict):
                    continue  # `data: null`, a bare number or a list is not an event
                try:
                    kind = event.get("type")
                    if kind == "message_start":
                        merge_usage((event.get("message") or {}).get("usage"))
                    elif kind == "content_block_start":
                        block = dict(event.get("content_block") or {})
                        if block.get("type") == "tool_use":
                            block["input"] = {}
                        elif block.get("type") == "text":
                            block["text"] = block.get("text") or ""
                        blocks[int(event.get("index", len(blocks)))] = block
                    elif kind == "content_block_delta":
                        index = int(event.get("index", 0))
                        delta = event.get("delta") or {}
                        block = blocks.setdefault(index, {"type": "text", "text": ""})
                        if delta.get("type") == "text_delta":
                            block["text"] = block.get("text", "") + str(delta.get("text") or "")
                            text_so_far = "".join(str(b.get("text", "")) for _i, b in sorted(blocks.items()) if b.get("type") == "text")
                            if on_text is not None:
                                await on_text(text_so_far)
                        elif delta.get("type") == "input_json_delta":
                            partial_json[index] = partial_json.get(index, "") + str(delta.get("partial_json") or "")
                        elif delta.get("type") == "thinking_delta":
                            block["thinking"] = str(block.get("thinking") or "") + str(delta.get("thinking") or "")
                        elif delta.get("type") == "signature_delta":
                            block["signature"] = str(block.get("signature") or "") + str(delta.get("signature") or "")
                    elif kind == "content_block_stop":
                        index = int(event.get("index", 0))
                        closed.add(index)
                        done_block = blocks.get(index)
                        if done_block is not None and done_block.get("type") == "tool_use":
                            raw = partial_json.pop(index, "") or "{}"
                            try:
                                parsed = json.loads(raw)
                                done_block["input"] = parsed if isinstance(parsed, dict) else {}
                            except ValueError:
                                done_block["_invalid"] = True  # cut off mid-argument: must not be executed
                    elif kind == "message_delta":
                        stop_reason = str((event.get("delta") or {}).get("stop_reason") or stop_reason)
                        merge_usage(event.get("usage"))
                    elif kind == "error":
                        err = event.get("error") or {}
                        message = f"Anthropic API error ({err.get('type', 'stream')}): {_one_paragraph(str(err.get('message', ''))[:300])}"
                        if not blocks:
                            return message, [], None, ""
                        stop_reason = "stream_error"  # keep what already arrived; the caller adds a note
                        break
                except (AttributeError, TypeError, ValueError, KeyError, IndexError):
                    continue  # a malformed event is skipped, never fatal
        except httpx.HTTPError:
            if not blocks:
                raise  # nothing arrived yet: the caller may retry
            stop_reason = "stream_error"  # keep what arrived, never re-send a request that already streamed
        for index, block in blocks.items():  # a tool call the stream never closed is incomplete
            if block.get("type") == "tool_use" and index not in closed:
                block["_invalid"] = True
        if not stop_reason:
            stop_reason = "stream_cut"
        return None, [b for _i, b in sorted(blocks.items())], usage or None, stop_reason

    async def _run_anthropic_compatible(
        self,
        session: Session,
        user_msg: ChatMessage,
        agent_mode: str,
        model_id: str,
        api_base: str,
        api_key: str,
        invoke_tool: Callable[[str, dict[str, Any]], Awaitable[ToolResult]],
        on_status: StatusHook,
        on_stream_chunk: StreamHook | None = None,
    ) -> str:
        """Native Anthropic Messages API path (`protocol: anthropic`)."""
        cfg = self.get_config()
        base = api_base.rstrip("/").removesuffix("/chat/completions")
        if base.endswith("/messages"):
            base = base[: -len("/messages")]
        endpoint = f"{base}/messages"
        model = model_id.split("/", 1)[1] if model_id.startswith("anthropic/") else model_id
        system_text = SYSTEM_PROMPT_TEMPLATE.format(
            workspace=self.workspace,
            agent_mode=agent_mode.upper(),
            shell_note="Shell: Windows PowerShell 5.1." if os.name == "nt" else "Shell: POSIX sh/bash.",
            **await self._native_prompt_parts(cfg, agent_mode),
        )
        profile = self._activate_profile(cfg)
        if profile.get("prompt"):
            system_text += f"\n\n{profile['prompt']}"
        messages: list[dict[str, Any]] = []
        for message in session.messages:
            if message.role == "user":
                messages.append({"role": "user", "content": message.content})
            elif message.role == "assistant":
                blocks: list[dict[str, Any]] = []
                if message.content:
                    blocks.append({"type": "text", "text": message.content})
                for call in message.tool_calls:
                    blocks.append(
                        {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments}
                    )
                if blocks:
                    messages.append({"role": "assistant", "content": blocks})
                # A tool_use must always be answered by a tool_result — even when
                # the recorded output is empty.
                results = [
                    {
                        "type": "tool_result",
                        "tool_use_id": call.id,
                        "content": (call.output or "(no output)")[:8000],
                    }
                    for call in message.tool_calls
                ]
                if results:
                    messages.append({"role": "user", "content": results})
        if user_msg.attachments:
            blocks = []
            for rel in user_msg.attachments:
                blocks.append({"type": "text", "text": await self._text_attachment(rel, agent_mode)})
                image = self._image_attachment(rel)
                if image is not None:
                    blocks.append({"type": "image", "source": {"type": "base64", "media_type": image[0], "data": image[1]}})
            if messages and messages[-1]["role"] == "user":
                last = messages[-1]["content"]
                tail = last if isinstance(last, list) else [{"type": "text", "text": str(last)}]
                messages[-1]["content"] = blocks + tail
        tools = []
        for schema in self._tools_for_payload():
            function = schema.get("function") or {}
            tools.append(
                {
                    "name": function.get("name"),
                    "description": function.get("description", ""),
                    "input_schema": function.get("parameters") or {"type": "object", "properties": {}},
                }
            )
        headers = {
            "x-api-key": api_key,
            "anthropic-version": str(cfg.get("anthropic_version") or "2023-06-01"),
            "Content-Type": "application/json",
            **(cfg.get("extra_headers") or {}),
        }
        # By model family: Claude 3 stops at 4096 output tokens, newer models write far more.
        max_tokens = int(cfg.get("max_tokens") or default_max_output_tokens(model))
        client_ctx = self.http_client or _http_client(120.0)
        max_steps = self._step_limit(cfg, agent_mode)
        loop_guard = _LoopGuard()
        raw_max_cost = cfg.get("max_cost_usd")
        max_cost = float(raw_max_cost) if raw_max_cost not in (None, "", 0, "0") else None
        cost_per_1k = get_model_info(model_id, self.extra_models).cost_per_1k
        spent = 0.0
        step_texts: list[str] = []
        mode = str(cfg.get("prompt_caching", "auto")).lower()
        # "auto": only on Anthropic's own host (gateways may reject cache_control); "on" forces it, "off" disables it.
        caching = mode == "on" or (mode != "off" and "anthropic.com" in base)
        streaming = bool(cfg.get("stream", True)) and on_stream_chunk is not None
        if caching and tools:
            tools = [*tools[:-1], {**tools[-1], "cache_control": {"type": "ephemeral"}}]

        def _joined(extra: str = "") -> str:
            return "\n\n".join(p for p in [*step_texts, extra] if p and p.strip())

        async def _live_text(partial: str) -> None:
            if on_stream_chunk is not None:
                await on_stream_chunk("\n\n".join(p for p in [*step_texts, partial] if p and p.strip()))

        try:
            turn_deadline = self._turn_deadline(cfg)
            for _step in range(max_steps):
                if _step > 0 and turn_deadline is not None and time.monotonic() > turn_deadline:
                    return _joined(self._turn_timeout_notice(cfg))
                payload: dict[str, Any] = {
                    "model": model,
                    "max_tokens": max_tokens,
                    "system": [{"type": "text", "text": system_text, "cache_control": {"type": "ephemeral"}}] if caching else system_text,
                    "messages": self._with_cache_breakpoint(messages) if caching else messages,
                }
                if tools:  # plan mode too: the executor enforces read-only, and the history may hold tool blocks
                    payload["tools"] = tools
                    if cfg.get("parallel_tool_calls") is False:
                        payload["tool_choice"] = {"type": "auto", "disable_parallel_tool_use": True}
                budget = self._thinking_budget(cfg)
                if budget:
                    # extended thinking: the budget must stay below max_tokens, and the signed thinking
                    # blocks of this turn go back unchanged with the tool results (see below)
                    payload["thinking"] = {"type": "enabled", "budget_tokens": budget}
                    payload["max_tokens"] = max(max_tokens, budget + 4096)
                error, blocks, usage, stop_reason = await self._anthropic_step(
                    client_ctx, endpoint, headers, payload, on_status, _live_text if streaming else None, streaming
                )
                if error is not None:
                    return _joined(error)
                text_parts = [block.get("text", "") for block in blocks if block.get("type") == "text"]
                text = "".join(text_parts)
                invalid = [block for block in blocks if block.get("_invalid")]
                blocks = [
                    {k: v for k, v in block.items() if k != "_invalid"}
                    for block in blocks
                    if not block.get("_invalid") and not (block.get("type") == "text" and not str(block.get("text") or "").strip())
                    # a thinking block cut off before its signature arrived cannot be sent back: the API rejects it
                    and not (block.get("type") == "thinking" and not block.get("signature"))
                ]
                tool_calls = [block for block in blocks if block.get("type") == "tool_use"]
                step_tokens = self._account_native(
                    usage,
                    json.dumps(payload, ensure_ascii=False),
                    json.dumps(blocks, ensure_ascii=False),
                )
                if not tool_calls:
                    if stop_reason == "max_tokens":
                        text += "\n\n[! ответ оборван: достигнут лимит max_tokens]"
                    elif stop_reason in ("stream_cut", "stream_error") or invalid:
                        text += "\n\n[! поток прерван: ответ или вызов инструмента получен не полностью]"
                if not tool_calls:
                    full = _joined(text)
                    if on_stream_chunk is not None and full:
                        await on_stream_chunk(full)
                    return full
                if text.strip():
                    step_texts.append(text)
                if loop_guard.stuck(json.dumps([(c.get("name"), c.get("input")) for c in tool_calls], sort_keys=True, default=str)):
                    return _joined("[Loop guard] Stopped: the model keeps repeating the same tool calls.")
                messages.append({"role": "assistant", "content": blocks})
                calls = [
                    (
                        str(call.get("id") or f"call_{short_id()}"),
                        str(call.get("name") or ""),
                        dict(call.get("input") or {}),
                    )
                    for call in tool_calls
                ]
                native_results = await self._run_native_calls(calls, invoke_tool, on_status)
                messages.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": cid,
                                "content": body_text[:8000] or "(no output)",
                                **({"is_error": True} if not res.ok else {}),
                            }
                            for cid, res, body_text in native_results
                        ],
                    }
                )
                loop_guard.note("\n".join(body_text for _cid, _res, body_text in native_results))
                hint = "" if self._active_profile_readonly else loop_guard.progress([name for _cid, name, _args in calls])
                if hint and native_results:
                    last_block = messages[-1]["content"][-1]
                    last_block["content"] = str(last_block.get("content") or "") + hint
                spent += step_tokens / 1000.0 * cost_per_1k
                if max_cost is not None and spent >= max_cost:
                    return _joined(f"Достигнут лимит стоимости (${max_cost:.2f}, оценка ${spent:.2f}).")
            return _joined(f"Anthropic turn stopped: step limit ({max_steps}) reached.")
        finally:
            self._active_profile_tools = None
            self._active_profile_readonly = False
            if self.http_client is None:
                await client_ctx.aclose()

    async def _stream_chat_step(
        self,
        client: httpx.AsyncClient,
        url: str,
        headers: dict[str, str],
        model_id: str,
        messages: list[dict[str, Any]],
        on_stream_chunk: StreamHook,
        on_status: StatusHook | None = None,
        on_reasoning_chunk: StreamHook | None = None,
    ) -> tuple[bool, str, list[dict[str, Any]]]:
        if self._is_ollama_base(url):
            return await self._ollama_chat_step(
                client, url, model_id, messages,
                on_stream_chunk=on_stream_chunk, on_status=on_status,
                on_reasoning_chunk=on_reasoning_chunk, stream=True,
            )
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": self._cached_messages(url, messages),
        }
        if model_supports_tools(model_id, self.get_config()):
            payload["tools"] = self._tools_for_payload()
            payload["tool_choice"] = "auto"
            if (self.get_config() or {}).get("parallel_tool_calls") is False:
                payload["parallel_tool_calls"] = False  # one call per step for models that chain dependent calls
        payload["stream"] = True
        # Ask OpenAI-compatible providers for a final usage chunk (real input tokens).
        payload["stream_options"] = {"include_usage": True}
        effort = self._reasoning_effort(model_id)
        if effort is not None:
            payload["reasoning_effort"] = effort
        max_tokens = (self.get_config() or {}).get("max_tokens")
        if max_tokens:
            payload["max_tokens"] = int(max_tokens)
        payload = await self._apply_chat_params(payload, model_id)
        full_text: list[str] = []
        reasoning_text: list[str] = []
        tc_acc: dict[int, dict[str, Any]] = {}
        last_tc_key = 0
        finish_reason: str | None = None

        for attempt in range(1, self.retry_attempts + 1):
            # Reset accumulators on every attempt: retrying with state from a
            # broken stream glues stale tool-call deltas onto the new response.
            full_text = []
            reasoning_text = []
            tc_acc = {}
            last_tc_key = 0
            finish_reason = None
            args_progress: dict[int, tuple[str, int]] = {}
            idx_map: dict[int, int] = {}
            real_ids: set[int] = set()
            stream_error: str | None = None
            saw_done = False
            stray_text = ""
            usage_chunk: dict[str, Any] | None = None
            try:
                _t_req = time.perf_counter()
                async with client.stream("POST", url, headers=headers, json=payload) as resp:
                    if (
                        resp.status_code in RETRYABLE_STATUS
                        and attempt < self.retry_attempts
                        and not full_text
                        and not tc_acc
                    ):
                        await resp.aread()
                        delay = self._retry_delay(attempt, resp)
                        if on_status is not None:
                            await on_status(
                                self._t("status_http_retry", code=resp.status_code, attempt=attempt, total=self.retry_attempts - 1, delay=delay)
                            )
                        await asyncio.sleep(delay)
                        continue
                    if resp.status_code >= 400:
                        err_body = (await resp.aread()).decode("utf-8", errors="replace")
                        return (False, _api_error_text(resp.status_code, err_body), [])
                    async for line in resp.aiter_lines():
                        if not line or not line.startswith("data:"):
                            if line and not stray_text and not line.startswith((":", "event:", "id:", "retry:")):
                                stray_text = line[:200]  # e.g. an HTML error page from a proxy
                            continue
                        raw_data = line[5:].strip()
                        if raw_data == "[DONE]":
                            saw_done = True
                            break
                        try:
                            chunk = json.loads(raw_data)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(chunk, dict):
                            continue
                        if chunk.get("error"):
                            # Some providers report failures as an SSE event inside a 200.
                            err = chunk["error"]
                            stream_error = (
                                str(err.get("message") or err) if isinstance(err, dict) else str(err)
                            )
                            break
                        if isinstance(chunk.get("usage"), dict):
                            usage_chunk = chunk["usage"]
                        choices = chunk.get("choices") or []
                        if not choices or not isinstance(choices[0], dict):
                            continue
                        if choices[0].get("finish_reason"):
                            finish_reason = choices[0]["finish_reason"]
                        delta = choices[0].get("delta") or {}
                        reasoning_piece = delta.get("reasoning_content") or delta.get("reasoning")
                        if isinstance(reasoning_piece, str) and reasoning_piece:
                            reasoning_text.append(reasoning_piece)
                            if on_reasoning_chunk is not None:
                                try:
                                    await on_reasoning_chunk(reasoning_piece)
                                except Exception:
                                    logger.debug("reasoning hook failed", exc_info=True)
                        txt_piece = delta.get("content")
                        if txt_piece:
                            full_text.append(txt_piece)
                            try:
                                await on_stream_chunk("".join(full_text))
                            except Exception:
                                logger.debug("stream hook failed", exc_info=True)

                        for tc_delta in delta.get("tool_calls") or []:
                            raw_idx = tc_delta.get("index")
                            new_id = tc_delta.get("id")
                            if raw_idx is not None:
                                try:
                                    raw_key = int(raw_idx)
                                except (TypeError, ValueError):
                                    raw_key = 0
                                key = idx_map.get(raw_key, raw_key)
                                known = tc_acc.get(key)
                                if (
                                    known is not None
                                    and new_id
                                    and key in real_ids
                                    and known["id"] != new_id
                                ):
                                    # Same index, different id: a NEW call, not a continuation.
                                    key = max(tc_acc.keys(), default=-1) + 1
                                idx_map[raw_key] = key
                                last_tc_key = key
                            elif tc_delta.get("id"):
                                # Providers that omit `index`: segment by tool-call id
                                # instead of merging parallel calls into one.
                                tc_id = tc_delta["id"]
                                last_tc_key = next(
                                    (k for k, v in tc_acc.items() if v["id"] == tc_id),
                                    max(tc_acc.keys(), default=-1) + 1,
                                )
                            # No index and no id: keep appending to the call we are
                            # already reading rather than collapsing into key 0.
                            entry = tc_acc.setdefault(
                                last_tc_key,
                                {
                                    "id": tc_delta.get("id") or f"call_{short_id()}",
                                    "type": "function",
                                    "function": {"name": "", "arguments": ""},
                                },
                            )
                            if tc_delta.get("id"):
                                entry["id"] = tc_delta["id"]
                                real_ids.add(last_tc_key)
                            fn = tc_delta.get("function") or {}
                            if fn.get("name") and entry["function"]["name"] != fn["name"]:
                                # A name resent in full is an assignment, not more text.
                                entry["function"]["name"] += fn["name"]
                            if fn.get("arguments"):
                                entry["function"]["arguments"] += fn["arguments"]
                            # Live feedback while the model streams tool arguments
                            # (name change or every ~512 chars).
                            if on_status is not None:
                                name_now = entry["function"]["name"]
                                args_len = len(entry["function"]["arguments"])
                                last_name, last_len = args_progress.get(last_tc_key, ("", -1))
                                if name_now != last_name or args_len - last_len >= 512:
                                    args_progress[last_tc_key] = (name_now, args_len)
                                    label = f"{name_now} · {args_len} B" if name_now else "tool call…"
                                    try:
                                        await on_status(self._t("status_tool_args", label=label))
                                    except Exception:
                                        logger.debug("status hook failed", exc_info=True)
                if stream_error is None and stray_text and not full_text and not tc_acc and not saw_done:
                    return (
                        False,
                        f"Провайдер ответил не потоком SSE, а текстом: `{stray_text}`. "
                        "Проверьте `api_base` (должен указывать на OpenAI-совместимый `/v1`).",
                        [],
                    )
                if stream_error is not None:
                    if attempt < self.retry_attempts and not full_text and not tc_acc:
                        delay = self._retry_delay(attempt)
                        if on_status is not None:
                            await on_status(
                                self._t("status_stream_error", error=stream_error[:120], attempt=attempt, total=self.retry_attempts - 1, delay=delay)
                            )
                        await asyncio.sleep(delay)
                        continue
                    if full_text:
                        return (
                            True,
                            "".join(full_text)
                            + f"\n\n[! поток прерван ошибкой провайдера: {stream_error[:200]}]",
                            [],
                        )
                    return (
                        False,
                        f"Ошибка API (поток): `{stream_error[:300]}`\n\n"
                        "Проверьте модель и ключ через `/connect` или `/models`.",
                        [],
                    )
                if args_progress and on_status is not None:
                    # Clear the "streaming arguments" hint once the response ends.
                    try:
                        await on_status("")
                    except Exception:
                        logger.debug("status hook failed", exc_info=True)
                self.last_api_latency = time.perf_counter() - _t_req
                ordered_tcs = [tc_acc[k] for k in sorted(tc_acc.keys())]
                if finish_reason == "length":
                    for entry in ordered_tcs:
                        entry["length_truncated"] = True
                text = "".join(full_text)
                if finish_reason == "length" and not ordered_tcs and text.strip():
                    text += "\n\n[! ответ оборван: достигнут лимит max_tokens]"
                if not text and not ordered_tcs:
                    text = "".join(reasoning_text)
                    if finish_reason == "length" and text.strip():
                        text += "\n\n[! ответ оборван: достигнут лимит max_tokens]"
                if (
                    not finish_reason
                    and not saw_done
                    and any(self._tool_args_invalid(tc["function"]["arguments"]) for tc in ordered_tcs)
                ):
                    text += "\n\n[! поток оборван до завершения: часть вызовов инструментов неполная]"
                self._step_usage = usage_chunk
                return True, text, ordered_tcs
            except httpx.HTTPError as exc:
                if attempt < self.retry_attempts and not full_text and not tc_acc:
                    delay = self._retry_delay(attempt)
                    if on_status is not None:
                        await on_status(
                            self._t("status_net_retry", exc=exc, attempt=attempt, total=self.retry_attempts - 1, delay=delay)
                        )
                    await asyncio.sleep(delay)
                    continue
                if full_text or tc_acc:
                    # Broken stream after partial output: hand back what arrived, marked.
                    # Calls with incomplete JSON arguments are rejected by the dispatcher.
                    partial = "".join(full_text)
                    note = f"[! ответ оборван: {type(exc).__name__}]"
                    return (
                        True,
                        (partial + "\n\n" + note) if partial else note,
                        [tc_acc[k] for k in sorted(tc_acc.keys())],
                    )
                return (
                    False,
                    f"Не удалось подключиться к `{url}`: **{exc}**.\n\n"
                    "Проверьте настройки через `/connect` или переключитесь на `rbit/smart-local` в `/models`.",
                    [],
                )
            except Exception as exc:
                return (
                    False,
                    f"Ошибка обработки ответа модели: **{type(exc).__name__}: {exc}**",
                    [],
                )

        return (False, f"Не удалось получить ответ от `{url}` после повторных попыток.", [])

    async def _non_stream_chat_step(
        self,
        client: httpx.AsyncClient,
        url: str,
        headers: dict[str, str],
        model_id: str,
        messages: list[dict[str, Any]],
        on_status: StatusHook | None = None,
        on_reasoning_chunk: StreamHook | None = None,
    ) -> tuple[bool, str, list[dict[str, Any]]]:
        if self._is_ollama_base(url):
            return await self._ollama_chat_step(
                client, url, model_id, messages,
                on_stream_chunk=None, on_status=on_status,
                on_reasoning_chunk=on_reasoning_chunk, stream=False,
            )
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": self._cached_messages(url, messages),
        }
        if model_supports_tools(model_id, self.get_config()):
            payload["tools"] = self._tools_for_payload()
            payload["tool_choice"] = "auto"
            if (self.get_config() or {}).get("parallel_tool_calls") is False:
                payload["parallel_tool_calls"] = False  # one call per step for models that chain dependent calls
        effort = self._reasoning_effort(model_id)
        if effort is not None:
            payload["reasoning_effort"] = effort
        max_tokens = (self.get_config() or {}).get("max_tokens")
        if max_tokens:
            payload["max_tokens"] = int(max_tokens)
        payload = await self._apply_chat_params(payload, model_id)
        for attempt in range(1, self.retry_attempts + 1):
            try:
                _t_req = time.perf_counter()
                resp = await client.post(url, headers=headers, json=payload)
                self.last_api_latency = time.perf_counter() - _t_req
            except httpx.HTTPError as exc:
                if attempt < self.retry_attempts:
                    delay = self._retry_delay(attempt)
                    if on_status is not None:
                        await on_status(
                            self._t("status_net_retry", exc=exc, attempt=attempt, total=self.retry_attempts - 1, delay=delay)
                        )
                    await asyncio.sleep(delay)
                    continue
                return (
                    False,
                    f"Не удалось подключиться к `{url}`: **{exc}**.\n\n"
                    "Проверьте `/connect` или переключитесь на `rbit/smart-local` в `/models`.",
                    [],
                )
            if resp.status_code in RETRYABLE_STATUS and attempt < self.retry_attempts:
                delay = self._retry_delay(attempt, resp)
                if on_status is not None:
                    await on_status(
                        self._t("status_http_retry", code=resp.status_code, attempt=attempt, total=self.retry_attempts - 1, delay=delay)
                    )
                await asyncio.sleep(delay)
                continue
            if resp.status_code >= 400:
                return (False, _api_error_text(resp.status_code, resp.text), [])
            try:
                data = resp.json()
            except ValueError:
                return (
                    False,
                    f"Ошибка обработки ответа модели: провайдер вернул не-JSON (`{resp.text[:200]}`).",
                    [],
                )
            choices = data.get("choices") or []
            if not choices:
                return (
                    False,
                    "Ошибка обработки ответа модели: провайдер вернул пустой `choices`.",
                    [],
                )
            choice = choices[0].get("message") or {}
            content = choice.get("content") or ""
            tool_calls = choice.get("tool_calls") or []
            if choices[0].get("finish_reason") == "length" and not tool_calls and str(content).strip():
                content = f"{content}\n\n[! ответ оборван: достигнут лимит max_tokens]"
            self._step_usage = data.get("usage") if isinstance(data.get("usage"), dict) else None
            for tc in tool_calls:
                if isinstance(tc, dict) and not tc.get("id"):
                    tc["id"] = f"call_{short_id()}"
            reasoning = choice.get("reasoning")
            if isinstance(reasoning, str) and reasoning and on_reasoning_chunk is not None:
                try:
                    await on_reasoning_chunk(reasoning)
                except Exception:
                    logger.debug("reasoning hook failed", exc_info=True)
            if not content and not tool_calls and isinstance(reasoning, str):
                content = reasoning
            return True, content, tool_calls
        return False, f"Не удалось получить ответ от `{url}` после повторных попыток.", []

    @staticmethod
    def _is_ollama_base(url: str) -> bool:
        return ":11434" in (url or "")

    @staticmethod
    def _ollama_url(url: str) -> str:
        """The native chat endpoint: the OpenAI-compatible base is `<host>:11434/v1`, but Ollama serves
        `/api/chat` at the host root (`/v1/api/chat` is a 404)."""
        base = url.split("/chat/completions")[0].rstrip("/")
        if base.endswith("/v1"):
            base = base[: -len("/v1")]
        return base + "/api/chat"

    @staticmethod
    def _split_content_parts(content: Any) -> tuple[str, list[str]]:
        """Splits OpenAI-style content into (text, [raw base64 images])."""
        if isinstance(content, str) or content is None:
            return str(content or ""), []
        texts: list[str] = []
        images: list[str] = []
        for part in content if isinstance(content, list) else []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text":
                texts.append(str(part.get("text") or ""))
            elif part.get("type") == "image_url":
                url = str((part.get("image_url") or {}).get("url") or "")
                if url.startswith("data:") and "," in url:
                    images.append(url.split(",", 1)[1])
        return "\n".join(texts), images

    def _ollama_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for m in messages:
            role = m.get("role")
            if role == "tool":
                out.append({"role": "tool", "content": str(m.get("content") or "")})
            elif role == "assistant" and m.get("tool_calls"):
                calls = []
                for tc in m["tool_calls"]:
                    fn = tc.get("function") or {}
                    raw_args = fn.get("arguments") or "{}"
                    if isinstance(raw_args, str):
                        try:
                            raw_args = json.loads(raw_args)
                        except ValueError:
                            raw_args = {}
                    calls.append({"function": {"name": fn.get("name", ""), "arguments": raw_args}})
                out.append({
                    "role": "assistant",
                    "content": m.get("content") or "",
                    "tool_calls": calls,
                })
            else:
                text, images = self._split_content_parts(m.get("content"))
                item: dict[str, Any] = {"role": role, "content": text}
                if images:
                    item["images"] = images  # Ollama takes raw base64, not image_url parts
                out.append(item)
        return out

    def _ollama_num_ctx(self, model_id: str) -> int:
        """Context size passed as `options.num_ctx` (Ollama defaults to a tiny 2-4k window)."""
        configured = (self.get_config() or {}).get("num_ctx")
        try:
            if configured:
                return max(2048, int(configured))
        except (TypeError, ValueError):
            pass
        info = get_model_info(model_id, self.extra_models)
        window = 32_768 if info.provider == "Custom" else int(info.context_window or 32_768)
        return max(2048, min(window, 131_072))

    @staticmethod
    def _ollama_transient(message: str) -> bool:
        return message.startswith("Ollama недоступна") or bool(
            re.match(r"Ollama error \((408|425|429|5\d\d)\)", message)
        )

    async def _ollama_chat_step(
        self,
        client: httpx.AsyncClient,
        url: str,
        model_id: str,
        messages: list[dict[str, Any]],
        on_stream_chunk: StreamHook | None = None,
        on_status: StatusHook | None = None,
        on_reasoning_chunk: StreamHook | None = None,
        stream: bool = False,
    ) -> tuple[bool, str, list[dict[str, Any]]]:
        """Ollama step with the same retry policy as the OpenAI-compatible path."""
        result: tuple[bool, str, list[dict[str, Any]]] = (False, "", [])
        for attempt in range(1, self.retry_attempts + 1):
            result = await self._ollama_chat_once(
                client, url, model_id, messages,
                on_stream_chunk=on_stream_chunk, on_status=on_status,
                on_reasoning_chunk=on_reasoning_chunk, stream=stream,
            )
            if result[0] or attempt >= self.retry_attempts or not self._ollama_transient(result[1]):
                return result
            delay = self._retry_delay(attempt)
            if on_status is not None:
                await on_status(self._t("status_ollama_retry", attempt=attempt, total=self.retry_attempts - 1, delay=delay))
            await asyncio.sleep(delay)
        return result

    async def _ollama_chat_once(
        self,
        client: httpx.AsyncClient,
        url: str,
        model_id: str,
        messages: list[dict[str, Any]],
        on_stream_chunk: StreamHook | None = None,
        on_status: StatusHook | None = None,
        on_reasoning_chunk: StreamHook | None = None,
        stream: bool = False,
    ) -> tuple[bool, str, list[dict[str, Any]]]:
        """Native Ollama /api/chat path (NDJSON streaming, dict tool arguments)."""
        endpoint = self._ollama_url(url)
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": self._ollama_messages(messages),
            "stream": stream,
            "options": {"num_ctx": self._ollama_num_ctx(model_id)},
        }
        if model_supports_tools(model_id, self.get_config()) and self._tools_for_payload():
            payload["tools"] = self._tools_for_payload()
        payload = await self._apply_chat_params(payload, model_id)
        full_text: list[str] = []
        reasoning_text: list[str] = []
        tcs: list[dict[str, Any]] = []
        try:
            if stream and on_stream_chunk is not None:
                async with client.stream("POST", endpoint, json=payload) as resp:
                    if resp.status_code >= 400:
                        body = (await resp.aread()).decode("utf-8", errors="replace")
                        return False, f"Ollama error ({resp.status_code}): `{body[:200]}`", []
                    async for line in resp.aiter_lines():
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            chunk = json.loads(line)
                        except ValueError:
                            continue
                        msg = chunk.get("message") or {}
                        piece = msg.get("content")
                        if piece:
                            full_text.append(piece)
                            try:
                                await on_stream_chunk("".join(full_text))
                            except Exception:
                                logger.debug("stream hook failed", exc_info=True)
                        think = msg.get("thinking")
                        if isinstance(think, str) and think:
                            reasoning_text.append(think)
                            if on_reasoning_chunk is not None:
                                try:
                                    await on_reasoning_chunk(think)
                                except Exception:
                                    logger.debug("reasoning hook failed", exc_info=True)
                        for tc in msg.get("tool_calls") or []:
                            fn = tc.get("function") or {}
                            raw_args = fn.get("arguments") or {}
                            args_str = (
                                raw_args if isinstance(raw_args, str)
                                else json.dumps(raw_args, ensure_ascii=False)
                            )
                            tcs.append({
                                "id": f"call_{short_id()}",
                                "type": "function",
                                "function": {"name": fn.get("name", ""), "arguments": args_str},
                            })
                        if chunk.get("done"):
                            break
            else:
                resp = await client.post(endpoint, json=payload)
                if resp.status_code >= 400:
                    return False, f"Ollama error ({resp.status_code}): `{resp.text[:200]}`", []
                data = resp.json()
                msg = data.get("message") or {}
                text = msg.get("content") or ""
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    raw_args = fn.get("arguments") or {}
                    args_str = (
                        raw_args if isinstance(raw_args, str)
                        else json.dumps(raw_args, ensure_ascii=False)
                    )
                    tcs.append({
                        "id": f"call_{short_id()}",
                        "type": "function",
                        "function": {"name": fn.get("name", ""), "arguments": args_str},
                    })
                if not text and not tcs:
                    text = msg.get("thinking") or ""
                return True, text, tcs
        except httpx.HTTPError as exc:
            return False, f"Ollama недоступна: **{exc}**. Проверьте, что сервер запущен.", []
        text = "".join(full_text)
        if not text and not tcs:
            text = "".join(reasoning_text)
        return True, text, tcs

    async def _run_git_full(self, *args: str, timeout: float | None = None) -> tuple[int, str]:
        hooks = subcommand(*args) in ("add", "commit")  # the user's own commit runs their hooks
        if timeout is None:
            timeout = 300.0 if hooks else 15.0  # pre-commit linters and test hooks take a while
        proc: Any = None
        try:
            cfg = self.get_config()
            if sandbox.enabled(cfg):
                proc = await sandbox.spawn(
                    safe_git(*args, hooks=hooks), sandbox.policy_for(cfg, self.workspace), stderr="stdout"
                )
            else:
                proc = await asyncio.create_subprocess_exec(
                    *safe_git(*args, hooks=hooks),
                    cwd=str(self.workspace),
                    env=sanitized_env(),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    # Its own session: nothing git or a hook runs can grab the TUI's terminal (a prompt
                    # would garble the screen), and a timeout can stop the whole group. (Signing with a
                    # terminal pinentry therefore needs a graphical agent or `commit.gpgsign=false`.)
                    start_new_session=os.name != "nt",
                )
            out, _err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            return proc.returncode, out.decode("utf-8", errors="replace").strip()
        except asyncio.TimeoutError:
            await self._stop_process_tree(proc)
            return 1, f"git {subcommand(*args)} timed out after {timeout:.0f}s"
        except asyncio.CancelledError:  # the worker was replaced or rbit is quitting: leave nothing running
            await self._stop_process_tree(proc)
            raise
        except Exception as exc:
            return 1, f"git unavailable: {exc}"

    @staticmethod
    async def _stop_process_tree(proc: Any) -> None:
        """Stop `proc` and what it started (hooks, linters) and reap it.

        POSIX: SIGTERM to the process group so git can drop its `index.lock`, then SIGKILL to the
        group whatever happened (a hook child may trap SIGTERM although git has exited).
        Windows: `taskkill /T /F`, which is always forceful.
        """
        if proc is None or proc.returncode is not None:
            return  # already reaped: its pid (and group id) may belong to someone else now
        pid: int = int(getattr(proc, "pid", 0) or 0)

        def signal_group(sig: int) -> None:
            try:
                os.killpg(pid, sig)
            except (ProcessLookupError, PermissionError, OSError):
                pass

        async def reap() -> None:
            try:
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except Exception:  # noqa: BLE001 - best effort
                pass

        if os.name == "nt":
            if pid > 0:
                try:
                    await asyncio.to_thread(
                        subprocess.run, ["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, check=False
                    )
                except Exception:  # noqa: BLE001 - best effort
                    proc.kill()
            await reap()
            return
        if pid <= 0:
            return
        signal_group(signal.SIGTERM)
        try:
            await reap()
        finally:
            # also when cancelled again during the grace period: children that ignored SIGTERM must go
            signal_group(signal.SIGKILL)
        await reap()

    async def _run_git(self, *args: str, timeout: float | None = None) -> str:
        code, out = await self._run_git_full(*args, timeout=timeout)
        return out if code == 0 else ""

    @staticmethod
    def _attachment_spec(rel: str) -> tuple[str, int, int]:
        """Parses `path#L12-L34` / `path#L12` attachments into (path, offset, limit)."""
        match = re.match(r"^(.*?)#L(\d+)(?:-L?(\d+))?$", rel, re.IGNORECASE)
        if not match:
            return rel, 1, 160
        path = match.group(1) or rel
        start = max(1, int(match.group(2)))
        end = int(match.group(3)) if match.group(3) else start + 159
        if end < start:
            start, end = end, start
        return path, start, max(1, min(500, end - start + 1))

    async def _virtual_attachment(self, name: str) -> str:
        """Expands @diff / @git / @staged / @tree into ready-to-use prompt context."""
        if name == "diff":
            content = await self._run_git("diff")
            return f'<git-diff path=".">\n{content[:8000] or "(no unstaged changes)"}\n</git-diff>'
        if name == "staged":
            content = await self._run_git("diff", "--staged")
            return f'<git-staged-diff>\n{content[:8000] or "(nothing staged)"}\n</git-staged-diff>'
        if name == "git":
            status = await self._run_git("status", "--short")
            log = await self._run_git("log", "--oneline", "-8")
            branch = await self._run_git("branch", "--show-current")
            return (
                "<git-state>\n"
                f"branch: {branch or '(not a git repo / detached)'}\n\n"
                f"status:\n{status or '(clean)'}\n\n"
                f"recent commits:\n{log or '(none)'}\n"
                "</git-state>"
            )
        if name == "tree":
            files = await asyncio.to_thread(self.executor.list_workspace_files, 200)
            listing = "\n".join(files) or "(workspace is empty)"
            return f"<workspace-tree count=\"{len(files)}\">\n{listing}\n</workspace-tree>"
        return ""

    async def _explore_deterministic(self, goal: str) -> str:
        keywords = [w for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", goal) if len(w) >= 4][:3]
        files = await asyncio.to_thread(self.executor.list_workspace_files, 200)
        lines = [f"Workspace has {len(files)} file(s)."]
        if files:
            lines.append("Files: " + ", ".join(files[:12]) + (" ..." if len(files) > 12 else ""))
        for kw in keywords:
            res = await self.executor.execute("grep", {"pattern": re.escape(kw)}, agent_mode="plan")
            head = "\n".join(res.output.splitlines()[:8]) or "(no matches)"
            lines.append(f"\n`{kw}`:\n{head}")
        return "\n".join(lines)

    def _record_call(
        self,
        model_id: str,
        usage: dict[str, Any] | None,
        request_text: str,
        response_text: str,
        kind: str,
    ) -> None:
        """Books one auxiliary model call (subagent, summary...) in the usage ledger."""
        ledger = getattr(self, "usage", None)
        if ledger is None:
            return
        split = split_usage(usage) if usage else None
        if not split or not (split["input"] or split["output"]):
            split = {
                "input": count_tokens(request_text),
                "output": count_tokens(response_text),
                "reasoning": 0,
                "cached": 0,
            }
        info = get_model_info(model_id, self.extra_models)
        cost, priced = estimate_cost(
            split, info.cost_per_1k if info.priced else 0.0, self.get_config(), known_price=info.priced
        )
        try:
            ledger.record(
                model_id,
                provider=info.provider or "",
                input_tokens=split["input"],
                output_tokens=split["output"],
                reasoning_tokens=0,
                cost_usd=cost,
                priced=priced,
                kind=kind,
            )
        except Exception:
            logger.debug("usage record failed", exc_info=True)

    async def _explore_with_llm(
        self,
        goal: str,
        model_id: str,
        api_base: str,
        api_key: str,
        subagent: SubagentDef | None = None,
        call_budget_usd: float | None = None,
    ) -> str:
        definition = subagent or load_subagents(self.workspace, self.get_config())["explore"]
        headers = self._build_headers(api_key)
        raw_allowed = definition.tools if definition.tools is not None else set(READONLY_TOOL_NAMES)
        allowed = set(raw_allowed) - {"subagent"}
        if definition.read_only:
            allowed -= {"write", "edit", "multi_edit", "apply_patch", "bash", "run_tests", "profile", "job", "terminal"}
        tools = [t for t in OPENAI_TOOLS_SCHEMA if t["function"]["name"] in allowed]
        system_prompt = definition.prompt.replace("{workspace}", f"Workspace: {self.workspace}")
        if str(self.workspace) not in system_prompt:
            system_prompt += f"\nWorkspace: {self.workspace}"
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": goal},
        ]
        steps = 0
        finished = False
        last_content = ""
        used: list[str] = []
        client_ctx = self.http_client or _http_client(75.0)
        # A subagent is a nested agent loop: without its own ceiling it can burn
        # the whole budget invisibly. `subagent_max_steps` / `subagent_max_cost_usd`
        # bound it independently of the parent turn.
        cfg = self.get_config() or {}
        max_steps = max(1, int(cfg.get("subagent_max_steps", 5) or 5))
        max_cost = cfg.get("subagent_max_cost_usd")
        max_cost = float(max_cost) if isinstance(max_cost, (int, float)) and max_cost > 0 else None
        if call_budget_usd is not None and call_budget_usd > 0:
            max_cost = call_budget_usd if max_cost is None else min(max_cost, call_budget_usd)
        raw_shared = cfg.get("subagent_turn_budget_usd") or cfg.get("max_cost_usd")
        shared_cap = float(raw_shared) if isinstance(raw_shared, (int, float)) and raw_shared > 0 else None
        spent = 0.0
        cost_per_1k = get_model_info(model_id, self.extra_models).cost_per_1k
        try:
            for _ in range(max_steps):
                steps += 1
                try:
                    resp = await self._post_with_retry(
                        client_ctx,
                        f"{api_base}/chat/completions",
                        None,
                        headers=headers,
                        # an empty `tools` array makes many providers answer 400: leave the fields out
                        json={
                            "model": model_id,
                            "messages": messages,
                            **({"tools": tools, "tool_choice": "auto"} if tools else {}),
                        },
                    )
                except Exception as exc:
                    return f"Subagent network error: {exc}"
                if resp.status_code >= 400:
                    return f"Subagent API error ({resp.status_code}): {resp.text[:200]}"
                try:
                    choice = resp.json()["choices"][0]["message"]
                except (ValueError, KeyError, IndexError, TypeError):
                    return f"Subagent error: provider returned a malformed response (`{resp.text[:150]}`)"
                last_content = choice.get("content") or ""
                tool_calls = choice.get("tool_calls") or []
                try:
                    usage = resp.json().get("usage") or {}
                except (ValueError, AttributeError):
                    usage = {}
                self._record_call(
                    model_id,
                    usage if isinstance(usage, dict) else None,
                    json.dumps(messages, ensure_ascii=False, default=str),
                    last_content + json.dumps(tool_calls, ensure_ascii=False, default=str),
                    "subagent",
                )
                if isinstance(usage, dict):
                    tokens = int(usage.get("total_tokens") or 0)
                    if not tokens:
                        tokens = int(usage.get("prompt_tokens") or 0) + int(
                            usage.get("completion_tokens") or 0
                        )
                    step_cost = (tokens / 1000.0) * cost_per_1k
                    spent += step_cost
                    self._turn_subagent_spent = getattr(self, "_turn_subagent_spent", 0.0) + step_cost
                if (max_cost is not None and spent >= max_cost) or (
                    shared_cap is not None and getattr(self, "_turn_subagent_spent", 0.0) >= shared_cap
                ):
                    cap_val = max_cost if (max_cost is not None and spent >= max_cost) else shared_cap
                    last_content = (
                        (last_content or "Subagent stopped.")
                        + f"\n\n(subagent budget cap ${cap_val:.4f} reached after {steps} step(s))"
                    )
                    finished = True
                    break
                if not tool_calls:
                    finished = True
                    break
                self._ensure_call_ids(tool_calls)  # the assistant message and its tool results must share one id
                messages.append(
                    {"role": "assistant", "content": last_content, "tool_calls": tool_calls}
                )
                for tc in tool_calls:
                    fn = tc.get("function") or {}
                    fn_name = fn.get("name", "")
                    tc_id = tc["id"]
                    if fn_name not in allowed:
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc_id,
                                "name": fn_name,
                                "content": f"Rejected: tool `{fn_name}` is not allowed for subagent `{definition.name}`.",
                            }
                        )
                        continue
                    if self._tool_args_invalid(fn.get("arguments")):
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc_id,
                                "name": fn_name,
                                "content": "invalid JSON arguments: the tool was not run; resend valid JSON.",
                            }
                        )
                        continue
                    used.append(fn_name)
                    parsed_args = self._parse_tool_args(fn.get("arguments"))
                    if fn_name in ("write", "edit", "multi_edit", "apply_patch"):
                        raw_fp = parsed_args.get("filePath") or parsed_args.get("path")
                        if raw_fp:
                            try:
                                rel_fp = self.executor.rel_display(self.executor.resolve_path(str(raw_fp)))
                            except Exception:
                                rel_fp = str(raw_fp)
                            files_map = getattr(self, "_turn_subagent_files", None)
                            if files_map is None:
                                files_map = {}
                                self._turn_subagent_files = files_map
                            sub_tag = f"{definition.name}:{id(messages)}"
                            lock = getattr(self, "_subagent_budget_lock", None)
                            if lock is None:
                                lock = asyncio.Lock()
                                self._subagent_budget_lock = lock
                            async with lock:
                                owner = files_map.get(rel_fp)
                                if owner is None:
                                    files_map[rel_fp] = sub_tag
                            if owner is not None and owner != sub_tag:
                                messages.append(
                                    {
                                        "role": "tool",
                                        "tool_call_id": tc_id,
                                        "name": fn_name,
                                        "content": (
                                            f"Conflict: `{rel_fp}` was already modified by subagent `{owner}` "
                                            "in this turn; do not overwrite concurrent edits."
                                        ),
                                    }
                                )
                                continue
                    res = await self.executor.execute(
                        fn_name,
                        parsed_args,
                        agent_mode="plan" if definition.read_only else "build",
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc_id,
                            "name": fn_name,
                            "content": res.output[:4000],
                        }
                    )
            if not finished:
                # Step limit hit while still calling tools: ask once, WITHOUT tools,
                # for a summary instead of returning the last half-finished thought.
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "Step limit reached. Do not call any more tools: summarise what you "
                            "found so far (concise, with file:line references)."
                        ),
                    }
                )
                try:
                    final = await self._post_with_retry(
                        client_ctx,
                        f"{api_base}/chat/completions",
                        None,
                        headers=headers,
                        json={"model": model_id, "messages": messages},
                    )
                    if final.status_code < 400:
                        body = final.json()
                        summary = (body["choices"][0]["message"].get("content") or "").strip()
                        self._record_call(
                            model_id,
                            body.get("usage") if isinstance(body.get("usage"), dict) else None,
                            json.dumps(messages, ensure_ascii=False, default=str),
                            summary,
                            "subagent",
                        )
                        if summary:
                            last_content = summary
                except Exception:
                    logger.debug("subagent final summary failed", exc_info=True)
        finally:
            if self.http_client is None:
                await client_ctx.aclose()
        budget_note = f", cost ≈ ${spent:.4f}" if spent else ""
        suffix = (
            f"\n\n(subagent {definition.name} steps: {steps}, "
            f"tools: {', '.join(sorted(set(used))) or 'none'}{budget_note})"
        )
        return (last_content or "Subagent finished without findings.") + suffix

    def _profile_guarded(
        self, invoke_tool: Callable[[str, dict[str, Any]], Awaitable[ToolResult]]
    ) -> Callable[[str, dict[str, Any]], Awaitable[ToolResult]]:
        """`invoke_tool` with the configured prompt profile / `agent_tools` limits applied (the built-in Smart
        agent calls tools directly, outside the loops that normally enforce them)."""
        cfg = self.get_config()
        profile = PROMPT_PROFILES.get(str(cfg.get("prompt_profile", "default")).lower(), PROMPT_PROFILES["default"])
        allowed = profile.get("allowed_tools")
        readonly = bool(profile.get("read_only"))
        if isinstance(cfg.get("agent_tools"), list):
            allowed = {str(t) for t in cfg["agent_tools"]}

        async def guarded(name: str, args: dict[str, Any]) -> ToolResult:
            if (readonly and name in {"write", "edit", "multi_edit", "apply_patch"}) or (
                allowed is not None and name not in allowed
            ):
                return ToolResult(False, "rejected by profile", f"Tool `{name}` is not allowed by the active prompt profile.")
            return await invoke_tool(name, args)

        return guarded

    def _normalise_model_override(self, model: str, api_base: str, api_key: str = "") -> tuple[str, str, str]:
        """A subagent's own model, prepared like the main turn's: `#variant` and `opencode-go/` removed, an
        `ollama/` model stripped of its prefix and (like the main turn, when the parent talks to OpenRouter)
        sent to the local Ollama endpoint — with no real API key."""
        model, _variant = self._split_model_variant(model)
        if model.startswith("opencode-go/"):
            model = model.split("/", 1)[1]
        if model.startswith("ollama/"):
            model = model.split("/", 1)[1]
            if "openrouter.ai" in api_base:
                return model, "http://localhost:11434/v1", "ollama"
            if ":11434" in api_base:
                return model, api_base, "ollama"
        return model, api_base, api_key

    async def _run_subagent(
        self,
        args: dict[str, Any],
        *,
        model_id: str,
        api_base: str,
        api_key: str,
        session: Session | None = None,
        parent_mode: str = "build",
    ) -> ToolResult:
        t0 = time.perf_counter()
        goal = str(args.get("goal") or "").strip()
        if not goal:
            return ToolResult(False, "missing goal", "`goal` is required for subagent.")
        kind = str(args.get("agent") or "explore").strip().lower()
        cfg = self.get_config() or {}
        definitions = load_subagents(self.workspace, cfg)
        definition = find_subagent(definitions, kind)
        if definition is None:
            return ToolResult(
                False,
                f"unsupported agent: {kind}",
                "Available subagents: " + ", ".join(subagent_names(definitions)),
            )

        if not definition.read_only and (
            parent_mode.lower() in ("ask", "plan", "review") or getattr(self.executor, "session_readonly", False)
        ):
            return ToolResult(
                False,
                f"subagent {definition.name} blocked",
                f"`{definition.name}` can change files, and this session is read-only ({parent_mode}). "
                "Use `explore` or another read-only subagent.",
            )
        # (computed before any budget is reserved: nothing here may leave a reservation behind)
        effective_model = model_id
        if definition.model:
            effective_model = str(definition.model)
        elif router_enabled(cfg):
            role_model = role_models(cfg).get("subagent")
            if role_model:
                effective_model = role_model
        if effective_model != model_id:
            effective_model, api_base, api_key = self._normalise_model_override(effective_model, api_base, api_key)
        # The daily / per-model caps bind a subagent's calls too (the turn's own check ran before it started).
        has_budget = any(cfg.get(key) for key in BUDGET_CONFIG_KEYS)
        budget_ok, budget_msg = BudgetGuard(self.usage, cfg).check(effective_model) if has_budget else (True, "")
        if not budget_ok:
            return ToolResult(False, "subagent blocked: budget", f"Budget guard: {budget_msg}")
        max_subagents = max(1, int(cfg.get("max_subagents_per_turn", 8) or 8))
        raw_shared = cfg.get("subagent_turn_budget_usd") or cfg.get("max_cost_usd")
        shared_cap = float(raw_shared) if isinstance(raw_shared, (int, float)) and raw_shared > 0 else None
        lock = getattr(self, "_subagent_budget_lock", None)
        if lock is None:
            lock = asyncio.Lock()
            self._subagent_budget_lock = lock

        reserve_amt = 0.0
        async with lock:
            cur_count = getattr(self, "_turn_subagent_count", 0)
            if cur_count >= max_subagents:
                return ToolResult(
                    False,
                    "subagent limit reached",
                    f"Reached max_subagents_per_turn ({max_subagents}). Complete the turn without spawning more subagents.",
                )
            if shared_cap is not None:
                spent_now = getattr(self, "_turn_subagent_spent", 0.0)
                reserved_now = getattr(self, "_turn_subagent_reserved", 0.0)
                remaining = shared_cap - (spent_now + reserved_now)
                if remaining <= 1e-9:
                    return ToolResult(
                        False,
                        "subagent shared budget reached",
                        f"Shared subagent turn budget (${shared_cap:.4f}) reached.",
                    )
                per_call_cfg = cfg.get("subagent_max_cost_usd")
                if isinstance(per_call_cfg, (int, float)) and per_call_cfg > 0:
                    reserve_amt = min(remaining, float(per_call_cfg))
                else:
                    slots_left = max(1, max_subagents - cur_count)
                    reserve_amt = min(remaining, remaining / slots_left)
                self._turn_subagent_reserved = reserved_now + reserve_amt
            self._turn_subagent_count = cur_count + 1

        try:
            if args.get("background"):
                return self._start_background_subagent(goal, effective_model, api_base, api_key, session, definition)

            if effective_model and api_base:
                text = await self._explore_with_llm(
                    goal,
                    effective_model,
                    api_base,
                    api_key,
                    subagent=definition,
                    call_budget_usd=reserve_amt if shared_cap is not None else None,
                )
            elif definition.name == "explore":
                text = await self._explore_deterministic(goal)
            else:
                return ToolResult(
                    False,
                    f"subagent {definition.name} requires a remote model",
                    "Custom subagents need an API model; the built-in explore agent can run locally.",
                )
        finally:
            if reserve_amt > 0:
                async with lock:
                    self._turn_subagent_reserved = max(
                        0.0, getattr(self, "_turn_subagent_reserved", 0.0) - reserve_amt
                    )

        duration = int((time.perf_counter() - t0) * 1000)
        failed = text.startswith(("Subagent network error", "Subagent API error", "Subagent error", "Subagent failed"))
        return ToolResult(
            not failed,
            f"{definition.name} · {'failed' if failed else f'{len(text)} chars'}",
            f"Subagent {definition.name} result for: {goal}\n\n{text}",
            duration_ms=duration,
        )

    def _start_background_subagent(
        self,
        goal: str,
        model_id: str,
        api_base: str,
        api_key: str,
        session: Session | None,
        subagent: SubagentDef | None = None,
    ) -> ToolResult:
        """Launches a subagent that does NOT block the current turn;
        the result lands in the chat (and the session file) when ready."""
        started_at = time.strftime("%H:%M")
        definition = subagent or load_subagents(self.workspace, self.get_config())["explore"]

        async def runner() -> None:
            try:
                if model_id and api_base:
                    text = await self._explore_with_llm(goal, model_id, api_base, api_key, subagent=definition)
                elif definition.name == "explore":
                    text = await self._explore_deterministic(goal)
                else:
                    text = f"Subagent `{definition.name}` requires a remote model."
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("background subagent failed", exc_info=True)
                text = f"Subagent failed: {type(exc).__name__}: {exc}"
            msg = ChatMessage(
                id=short_id(),
                role="assistant",
                content=(
                    f"**[Subagent {definition.name} · background]** `{goal}`\n\n{text}\n\n"
                    f"*(запущен в {started_at}, готов — вывод выше)*"
                ),
                agent="build",
                model="subagent",
                tokens=max(12, count_tokens(text)),
            )
            if session is not None:
                session.messages.append(msg)
                self.storage.save_session(session)
            if self.on_background_done is not None:
                try:
                    await self.on_background_done(msg)
                except Exception:
                    logger.debug("background done callback failed", exc_info=True)

        task_id = short_id()
        task = asyncio.create_task(runner())
        self._bg_tasks.add(task)
        bg_map = getattr(self, "_bg_subagent_tasks", None)
        if bg_map is None:
            bg_map = {}
            self._bg_subagent_tasks = bg_map
        bg_map[task_id] = task

        def _cleanup(done_task: asyncio.Task[None]) -> None:
            self._bg_tasks.discard(done_task)
            bg_map.pop(task_id, None)

        task.add_done_callback(_cleanup)
        return ToolResult(
            True,
            f"background subagent started ({task_id} · {time.strftime('%H:%M')})",
            f"Subagent {definition.name} (id={task_id}) started in the BACKGROUND for: {goal}\n"
            "The current turn continues without waiting. The result will be posted "
            "to the chat (and saved to the session) when the subagent finishes.",
            duration_ms=0,
        )

    def cancel_background_subagent(self, task_id: str) -> bool:
        """Cancels a running background subagent by its id; True if found and cancelled."""
        bg_map = getattr(self, "_bg_subagent_tasks", None)
        if not isinstance(bg_map, dict):
            return False
        task = bg_map.get(task_id)
        if task is None or task.done():
            return False
        task.cancel()
        return True

    @staticmethod
    def _is_model_unavailable(content: str) -> bool:
        error = parse_provider_error(content)
        return error is not None and error.model_unavailable

    @staticmethod
    def _is_failover_error(content: str) -> bool:
        error = parse_provider_error(content)
        return error is not None and error.failover

    @staticmethod
    def _transcript_for_summary(messages: list[ChatMessage]) -> str:
        lines: list[str] = []
        for m in messages:
            if m.role == "user":
                lines.append(f"USER: {m.content[:1200]}")
                continue
            for tc in m.tool_calls:
                lines.append(f"TOOL {tc.name}: {tc.summary}")
            if m.content:
                lines.append(f"ASSISTANT: {m.content[:1200]}")
        text = "\n".join(lines)
        limit = 14000
        if len(text) <= limit:
            return text
        # Keep the TAIL: the latest decisions matter more than the oldest chatter.
        tail = text[-limit:]
        nl = tail.find("\n")
        return "[... earlier history omitted ...]\n" + (tail[nl + 1 :] if nl >= 0 else tail)

    @staticmethod
    def _heuristic_summary(messages: list[ChatMessage]) -> str:
        prompts = [m.content.strip().replace("\n", " ")[:140] for m in messages if m.role == "user"]
        touched: list[str] = []
        for m in messages:
            for tc in m.tool_calls:
                if tc.name in ("write", "edit", "multi_edit", "apply_patch"):
                    path = tc.arguments.get("filePath") or tc.arguments.get("path")
                    if path and path not in touched:
                        touched.append(str(path))
        goal_lines = "\n".join(f"- {p}" for p in prompts[-8:]) or "- (no user prompts)"
        files_line = ", ".join(f"`{f}`" for f in touched[:20]) or "none"
        return f"**Goals**\n{goal_lines}\n\n**Files touched**\n{files_line}"

    async def generate_title(self, first_user_text: str) -> str | None:
        """One-shot cheap LLM call producing a 3-5 word session title (or None)."""
        cfg = self.get_config()
        api_key = self._usable_key(cfg)
        if not api_key:
            return None
        api_base = (cfg.get("api_base") or "https://openrouter.ai/api/v1").rstrip("/")
        if api_base.endswith("/chat/completions"):
            api_base = api_base[: -len("/chat/completions")]
        model_id = str(cfg.get("model") or "openai/gpt-4.1-mini")
        try:
            own_client = self.http_client is None
            client = self.http_client or _http_client(20.0)
            try:
                resp = await client.post(
                    f"{api_base}/chat/completions",
                    headers=self._build_headers(api_key),
                    json={
                        "model": model_id,
                        "messages": [
                            {
                                "role": "system",
                                "content": "Generate a 3-5 word session title in the user's language. Reply with the title only, no quotes, no period.",
                            },
                            {"role": "user", "content": first_user_text[:600]},
                        ],
                        "max_tokens": 24,
                        "temperature": 0.3,
                    },
                )
            finally:
                if own_client:
                    await client.aclose()
            if resp.status_code != 200:
                return None
            text = str((resp.json()["choices"][0]["message"] or {}).get("content") or "").strip()
            text = text.strip('"').strip("'").splitlines()[0][:48].strip()
            return text or None
        except Exception:
            logger.debug("title generation failed", exc_info=True)
            return None

    async def generate_memory(self, exchange: str) -> list[str]:
        """Extracts up to 3 durable project facts from an exchange (LLM, optional)."""
        cfg = self.get_config()
        api_key = self._usable_key(cfg)
        if not api_key:
            return []
        api_base = (cfg.get("api_base") or "https://openrouter.ai/api/v1").rstrip("/")
        if api_base.endswith("/chat/completions"):
            api_base = api_base[: -len("/chat/completions")]
        model_id = str(cfg.get("model") or "openai/gpt-4.1-mini")
        try:
            own_client = self.http_client is None
            client = self.http_client or _http_client(25.0)
            try:
                resp = await client.post(
                    f"{api_base}/chat/completions",
                    headers=self._build_headers(api_key),
                    json={
                        "model": model_id,
                        "messages": [
                            {
                                "role": "system",
                                "content": "Extract up to 3 durable facts about this project (stack, commands, paths, user preferences) from the exchange. Reply with '- fact' bullets only. If nothing durable, reply exactly NONE.",
                            },
                            {"role": "user", "content": exchange[:1200]},
                        ],
                        "max_tokens": 120,
                        "temperature": 0.2,
                    },
                )
            finally:
                if own_client:
                    await client.aclose()
            if resp.status_code != 200:
                return []
            text = str((resp.json()["choices"][0]["message"] or {}).get("content") or "").strip()
            if text.upper().strip() == "NONE":
                return []
            return [ln.lstrip("-* ").strip() for ln in text.splitlines() if ln.strip().startswith(("-", "*"))][:3]
        except Exception:
            logger.debug("memory generation failed", exc_info=True)
            return []

    def _tool_schema_tokens(self) -> int:
        cached = getattr(self, "_cached_base_schema_tokens", None)
        if cached is None:
            try:
                cached = count_tokens(json.dumps(OPENAI_TOOLS_SCHEMA, ensure_ascii=False))
            except (TypeError, ValueError):
                cached = 2500
            self._cached_base_schema_tokens = cached
        mcp_schemas = self.executor.mcp_tool_schemas() if hasattr(self.executor, "mcp_tool_schemas") else []
        if mcp_schemas:
            try:
                return cached + count_tokens(json.dumps(mcp_schemas, ensure_ascii=False))
            except (TypeError, ValueError):
                return cached + len(mcp_schemas) * 150
        return cached

    def estimate_request_tokens(
        self,
        session: Session,
        user_msg: ChatMessage | None = None,
        agent_mode: str = "build",
    ) -> int:
        """Estimates total prompt + tool schemas + history tokens before sending an LLM request."""
        total = count_tokens(SYSTEM_PROMPT_TEMPLATE) + self._tool_schema_tokens()
        project_mem = self.storage.load_project_memory()
        if project_mem:
            total += count_tokens(project_mem)
        messages = list(session.messages)
        if user_msg is not None and not any(m is user_msg for m in messages):
            messages.append(user_msg)
        for m in messages:
            total += 4 + count_tokens(m.content or "")
            for tc in m.tool_calls:
                total += count_tokens(tc.name)
                try:
                    total += count_tokens(json.dumps(tc.arguments, ensure_ascii=False))
                except (TypeError, ValueError):
                    pass
                total += count_tokens((tc.output or "")[:TOOL_HISTORY_CHARS])
                if tc.diff:
                    total += count_tokens(tc.diff[:TOOL_HISTORY_CHARS])
            for att in m.attachments:
                suffix = Path(att.split(":", 1)[0]).suffix.lower()
                total += IMAGE_TOKENS if suffix in (".png", ".jpg", ".jpeg", ".webp", ".gif") else 200
        return total

    async def predictive_compact(
        self,
        session: Session,
        model_id: str,
        *,
        agent_mode: str = "build",
        user_msg: ChatMessage | None = None,
        on_status: StatusHook | None = None,
    ) -> bool:
        """Compacts older session messages before an API call when near context_window."""
        cfg = self.get_config()
        if not cfg.get("auto_compact", True):
            return False
        if len(session.messages) < 4:
            return False
        info = get_model_info(model_id, self.extra_models)
        if not info.context_window:
            return False
        threshold = int(cfg.get("auto_compact_at", 85))
        estimated = max(
            self.estimate_request_tokens(session, user_msg=user_msg, agent_mode=agent_mode),
            int(getattr(session, "last_context_tokens", 0) or 0),
        )
        if estimated / info.context_window * 100 < threshold:
            return False
        older = list(session.messages[:-2])
        if not older:
            return False
        if on_status is not None:
            await on_status(self._t("status_predictive_compact", tokens=estimated, window=info.context_window))
        pinned_older = [m for m in older if m.pinned]
        compacted_cost = round(sum(max(0.0, float(m.cost_usd or 0.0)) for m in older if not m.pinned), 6)
        compacted_priced = any(m.cost_priced for m in older if not m.pinned)
        summary_text = await self.summarize_session(older, model_id)
        summary_msg = ChatMessage(
            id=short_id(),
            # A user turn: the history that follows starts with the assistant's last reply, and a
            # conversation may not open with an assistant message (Anthropic and Gemini answer 400).
            role="user",
            content=f"**[Compacted]** {len(older)} message(s) → handoff summary\n\n{summary_text}",
            agent=agent_mode,
            model=model_id,
            tokens=max(24, count_tokens(summary_text)),
            cost_usd=compacted_cost,
            cost_priced=compacted_priced,
        )
        session.messages = [summary_msg, *pinned_older, *session.messages[-2:]]
        if hasattr(session, "last_context_tokens"):
            session.last_context_tokens = self.estimate_request_tokens(session, user_msg=user_msg, agent_mode=agent_mode)
        self.storage.save_session(session)
        return True

    async def summarize_session(self, messages: list[ChatMessage], model_id: str) -> str:
        """Summarizes older messages via the active LLM, with a deterministic fallback."""
        cfg = self.get_config()
        api_key = self._usable_key(cfg)
        api_base = (cfg.get("api_base") or "https://openrouter.ai/api/v1").rstrip("/")
        if api_base.endswith("/chat/completions"):
            api_base = api_base[: -len("/chat/completions")]
        info = get_model_info(model_id, self.extra_models)
        is_ollama = (
            model_id.startswith("ollama/")
            or "ollama" in info.provider.lower()
            or "localhost:11434" in api_base
        )
        remote_id = model_id.split("/", 1)[1] if model_id.startswith("ollama/") else model_id
        remote = (not info.is_local_smart) and (bool(api_key) or is_ollama)
        transcript = self._transcript_for_summary(messages)

        if remote:
            base = "http://localhost:11434/v1" if is_ollama and "openrouter.ai" in api_base else api_base
            headers = self._build_headers(api_key or "ollama")
            payload = {
                "model": remote_id,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You compact coding-agent sessions. Write a dense handoff summary of the "
                            "transcript: goals, decisions, files touched, verified facts, and open TODOs. "
                            "Max 220 words, Markdown bullets. No greetings."
                        ),
                    },
                    {"role": "user", "content": transcript or "(empty transcript)"},
                ],
                "temperature": 0.2,
            }
            try:
                if self.http_client is not None:
                    resp = await self.http_client.post(f"{base}/chat/completions", headers=headers, json=payload)
                else:
                    async with _http_client(60.0) as client:
                        resp = await client.post(f"{base}/chat/completions", headers=headers, json=payload)
                if resp.status_code < 400:
                    text = (resp.json()["choices"][0]["message"].get("content") or "").strip()
                    if text:
                        return text
            except Exception:
                pass

        return self._heuristic_summary(messages)

    @staticmethod
    def _heuristic_commit_message(stat: str, diff: str) -> str:
        files: list[str] = []
        added = removed = 0
        for line in stat.splitlines():
            if "|" not in line:
                continue
            name = line.split("|", 1)[0].strip()
            if not name:
                continue
            files.append(name)
            plus = line.count("+")
            minus = line.count("-")
            added += plus
            removed += minus
        if not files:
            files = [
                ln[3:].strip()
                for ln in diff.splitlines()
                if ln.startswith(("+++ b/", "--- a/"))
            ][:5]
        scope = files[0].split("/")[0] if files else "workspace"
        kind = "docs" if files and all(f.endswith((".md", ".rst", ".txt")) for f in files) else "chore"
        subject = f"{kind}: update {len(files) or 'workspace'} file(s)" if files else "chore: update workspace"
        if len(files) == 1 and files[0]:
            subject = f"{kind}: update {files[0]}"
        body = "\n".join(f"- {name}" for name in files[:12])
        if len(files) > 12:
            body += f"\n- ...and {len(files) - 12} more"
        if not body:
            body = f"- {scope}"
        return f"{subject}\n\n{body}"

    async def draft_commit_message(self, stat: str, diff: str, model_id: str) -> str:
        """Drafts a Conventional Commits message from git diff, with a deterministic fallback."""
        cfg = self.get_config()
        api_key = self._usable_key(cfg)
        api_base = (cfg.get("api_base") or "https://openrouter.ai/api/v1").rstrip("/")
        if api_base.endswith("/chat/completions"):
            api_base = api_base[: -len("/chat/completions")]
        info = get_model_info(model_id, self.extra_models)
        is_ollama = (
            model_id.startswith("ollama/")
            or "ollama" in info.provider.lower()
            or "localhost:11434" in api_base
        )
        remote_id = model_id.split("/", 1)[1] if model_id.startswith("ollama/") else model_id
        remote = (not info.is_local_smart) and (bool(api_key) or is_ollama)
        if remote:
            base = "http://localhost:11434/v1" if is_ollama and "openrouter.ai" in api_base else api_base
            headers = self._build_headers(api_key or "ollama")
            payload = {
                "model": remote_id,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You write Git commit messages from a diff. Follow Conventional Commits: "
                            "a concise imperative subject (max 72 chars, no trailing period), a blank line, "
                            "then 1-5 bullet points. Return ONLY the commit message, no code fences."
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"git diff --stat:\n{stat[:3000]}\n\ndiff:\n{diff[:9000]}",
                    },
                ],
                "temperature": 0.2,
            }
            try:
                if self.http_client is not None:
                    resp = await self.http_client.post(f"{base}/chat/completions", headers=headers, json=payload)
                else:
                    async with _http_client(60.0) as client:
                        resp = await client.post(f"{base}/chat/completions", headers=headers, json=payload)
                if resp.status_code < 400:
                    text = (resp.json()["choices"][0]["message"].get("content") or "").strip()
                    if text.startswith("```"):  # a fenced reply: drop the fence and its language tag (`text`)
                        text = text.removeprefix("```")
                        first, _, rest = text.partition("\n")
                        if first.strip().isalpha() and first.strip().lower() in {"text", "txt", "markdown", "md", ""}:
                            text = rest
                        text = text.removesuffix("```")
                    text = text.strip()  # ("textbox: fix" keeps its first word)
                    if text:
                        return text
            except Exception:
                pass
        return self._heuristic_commit_message(stat, diff)

    async def _run_smart_local_agent(
        self,
        session: Session,
        user_msg: ChatMessage,
        agent_mode: str,
        invoke_tool: Callable[[str, dict[str, Any]], Awaitable[ToolResult]],
        on_status: StatusHook,
    ) -> str:
        text = user_msg.content.strip()
        lower = text.lower()

        attached_summaries: list[str] = []
        attached_blocks: list[str] = []
        if user_msg.attachments:
            await on_status(self._t("status_read_context", count=len(user_msg.attachments)))
            att_sem = asyncio.Semaphore(MAX_PARALLEL_TOOLS)

            async def _read_att(rel: str) -> tuple[str, ToolResult | None, str]:
                if rel in VIRTUAL_ATTACHMENTS:
                    block = await self._virtual_attachment(rel)
                    return rel, None, block
                async with att_sem:
                    return rel, await invoke_tool("read", {"filePath": rel, "limit": 120}), ""

            att_results = await asyncio.gather(*(_read_att(rel) for rel in user_msg.attachments))
            for rel, res, block in att_results:
                if block:
                    attached_blocks.append(block)
                    attached_summaries.append(f"- `@{rel}` прикреплён ({len(block)} символов)")
                elif res is not None and res.ok:
                    attached_summaries.append(f"- `{rel}` прочитан ({res.summary})")

        # 1. Greetings / capabilities
        if re.fullmatch(r"(привет|ку|здравствуй|хай|йо|hello|hi|hey|кто ты\??|что ты умеешь\??)[!?.]*", lower):
            return (
                "Привет! Я **rbit** — автономный терминальный AI-агент и CLI для разработки.\n\n"
                "### Суперспособности rbit:\n"
                "- **Работа с кодом:** `@имя_файла`, `glob`, `grep`, `write`, `edit`, `multi_edit` с цветным **diff** и `webfetch` для чтения URL.\n"
                "- **Мгновенный `!команда` шелл:** начните ввод с `!` (например, `!git status` или `!pytest`), чтобы выполнить команду без траты токенов.\n"
                "- **Машина времени без Git:** `/checkpoint [имя]` сохраняет снимок всего проекта, `/rewind` мгновенно возвращает любое состояние.\n"
                "- **Память проекта и экспорт:** `/remember <правило>` записывает знания в `.rbit/memory.md`, `/export` выгружает сессию в Markdown.\n"
                "- **Два режима (`Tab`):** **Build** (полное редактирование) и **Plan** (безопасное проектирование + живой Todo-лист).\n"
                "- **CLI-комбайн:** `rbit run \"...\"`, `rbit -c`, `rbit doctor`, `rbit stats`, `rbit sessions`."
            )

        # 2. Webfetch URL request ("открой/скачай https://...")
        url_match = re.search(r"(https?://[^\s`\"'>]+)", text)
        if url_match and any(w in lower for w in ("открой", "скачай", "прочитай", "fetch", "сайт", "страниц", "url")):
            url = url_match.group(1)
            await on_status(self._t("status_load_page", url=url))
            res = await invoke_tool("webfetch", {"url": url})
            return f"Содержимое `{url}` ({res.summary}):\n\n```text\n{res.output[:1800]}\n```"

        # 3. Explicit bash run request
        cmd_match = re.search(
            r"(?<!\w)(?:выполни|запусти команду|run)(?!\w)\s+`?([^`]+)`?$", text, re.IGNORECASE
        )
        if cmd_match:
            cmd = cmd_match.group(1).strip()
            await on_status(self._t("status_exec_command", cmd=cmd))
            res = await invoke_tool("bash", {"command": cmd})
            status_word = "успешно выполнена" if res.ok else "завершилась с ошибкой или отклонена"
            return f"Команда `{cmd}` {status_word}.\n\n```text\n{res.output[:1500]}\n```"

        # 4. Search / grep request
        grep_match = re.search(r"(?:найди|ищи|поиск|grep)\s+['\"`]?([\w.\-/]+)['\"`]?", text, re.IGNORECASE)
        if grep_match and "файл" not in lower:
            term = grep_match.group(1)
            await on_status(self._t("status_search_code", term=term))
            res = await invoke_tool("grep", {"pattern": re.escape(term)})
            return f"Результаты поиска по паттерну `{term}`:\n\n```text\n{res.output[:1800]}\n```"

        # 5. Read specific file request
        read_match = re.search(r"(?:прочитай|покажи файл|открой)\s+([^\s]+)", text, re.IGNORECASE)
        if read_match:
            fpath = read_match.group(1).lstrip("@").strip("'\"`")
            await on_status(self._t("status_read_file", path=fpath))
            res = await invoke_tool("read", {"filePath": fpath, "limit": 120})
            return f"Содержимое `{fpath}`:\n\n```text\n{res.output[:2200]}\n```"

        # 6. File creation / code generation in BUILD or PLAN mode
        create_match = re.search(
            r"(?:создай|сделай|напиши)\s+(?:файл|скрипт|модуль)?\s*([a-zA-Z0-9_\-/\\]+\.[a-zA-Z0-9]+)",
            text,
            re.IGNORECASE,
        )
        if create_match:
            filename = create_match.group(1)
            if agent_mode == "plan":
                await on_status(self._t("status_plan_mode"))
                await invoke_tool(
                    "todowrite",
                    {
                        "todos": [
                            {"content": f"Спроектировать структуру `{filename}`", "status": "completed", "priority": "high"},
                            {"content": f"Создать `{filename}` (переключите Tab -> BUILD)", "status": "pending", "priority": "high"},
                            {"content": "Проверить работу скрипта", "status": "pending", "priority": "medium"},
                        ]
                    },
                )
                return (
                    f"### План создания `{filename}` (режим PLAN)\n\n"
                    "В режиме **PLAN** модификация файлов отключена для безопасности.\n"
                    "1. Я подготовил список задач в панели **Todo** справа.\n"
                    "2. Нажмите **`Tab`**, чтобы переключиться в режим **BUILD**, и повторите запрос — файл будет создан с полным diff'ом!"
                )

            await on_status(self._t("status_plan_write", name=filename))
            todos = [
                {"content": f"Подготовить код для {filename}", "status": "in_progress", "priority": "high"},
                {"content": f"Записать файл {filename} и сформировать diff", "status": "pending", "priority": "high"},
                {"content": "Проверить результат", "status": "pending", "priority": "medium"},
            ]
            await invoke_tool("todowrite", {"todos": todos})

            code = self._synthesize_file_content(filename, text)
            todos[0]["status"] = "completed"
            todos[1]["status"] = "in_progress"
            await invoke_tool("todowrite", {"todos": todos})

            await on_status(self._t("status_write_file", name=filename))
            write_res = await invoke_tool("write", {"filePath": filename, "content": code})

            if not write_res.ok:
                todos[1]["status"] = "pending"
                todos[2]["status"] = "pending"
                await invoke_tool("todowrite", {"todos": todos})
                return f"Не удалось создать файл **`{filename}`**: {write_res.summary}.\n\n{write_res.output[:600]}"
            todos[1]["status"] = "completed"
            todos[2]["status"] = "completed"
            await invoke_tool("todowrite", {"todos": todos})

            return (
                f"Готово! Файл **`{filename}`** создан {write_res.summary}.\n\n"
                "- Карточка `write` выше содержит полный цветной **diff** изменений.\n"
                "- Вы можете отменить правку через `/undo` или сохранить снимок проекта через `/checkpoint`."
            )

        # 7. Project analysis / init / todo planning
        if any(
            kw in lower
            for kw in ("анализ", "проект", "структур", "план", "туду", "тудо", "todo", "задач", "init", "архитектур", "файлы")
        ) or agent_mode == "plan":
            await on_status(self._t("status_scan_workspace"))
            glob_res = await invoke_tool("glob", {"pattern": "*"})
            files = [ln for ln in glob_res.output.splitlines() if ln and not ln.startswith("No files")]

            await on_status(self._t("status_todo_build"))
            sample_file = files[0] if files else None
            sample_info = ""
            if sample_file:
                read_res = await invoke_tool("read", {"filePath": sample_file, "limit": 40})
                if read_res.ok:
                    sample_info = f"\nПроверен ключевой файл `{sample_file}`."

            plan_todos = [
                {"content": "Изучить структуру файлов рабочей директории", "status": "completed", "priority": "high"},
                {"content": f"Проанализировать запрос: {text[:52]}", "status": "completed", "priority": "high"},
                {"content": "Согласовать следующие шаги реализации в режиме BUILD", "status": "in_progress", "priority": "medium"},
                {"content": "Запустить тесты и финальную верификацию", "status": "pending", "priority": "medium"},
            ]
            await invoke_tool("todowrite", {"todos": plan_todos})

            preview_list = "\n".join(f"- `{f}`" for f in files[:12]) or "- *(рабочая папка пуста или содержит скрытые файлы)*"
            extra = f"\n- *...и ещё {len(files) - 12} файлов*" if len(files) > 12 else ""
            return (
                f"### Обзор проекта и план действий\n\n"
                f"Найдено файлов в рабочей области (`{self.workspace.name}`): **{len(files)}**.{sample_info}\n\n"
                f"#### Ключевые файлы:\n{preview_list}{extra}\n\n"
                "#### Что сделано:\n"
                "- Обновлён интерактивный **Todo-лист** в правой боковой панели (`Ctrl+B`).\n"
                "- Используйте `/todo`, `@файл`, `!команда` или `/checkpoint` для удобной работы с проектом."
            )

        if attached_summaries:
            ctx_block = "\n".join(attached_summaries)
            preview = "\n\n".join(block[:1200] for block in attached_blocks)
            preview_section = f"\n\n```text\n{preview}\n```" if preview else ""
            return (
                f"Изучил прикреплённый контекст:\n{ctx_block}{preview_section}\n\n"
                f"Запрос: *{text}*\n\n"
                "Укажите целевой файл (например: `создай файл helper.py ...`) "
                "или подключите внешний LLM API / локальную Ollama через `/connect`."
            )

        await on_status(self._t("status_context_check"))
        dir_res = await invoke_tool("read", {"filePath": ".", "limit": 30})
        return (
            f"Принял запрос в режиме **{agent_mode.upper()}**: *{text}*\n\n"
            f"Текущее окружение `{self.workspace}` проверено (`{dir_res.summary}`).\n\n"
            "**Подсказки rbit:**\n"
            "- `создай файл example.py ...` — генерация кода с цветным diff и Todo-листом.\n"
            "- `!<команда>` — мгновенное выполнение команды в терминале.\n"
            "- `/checkpoint` и `/rewind` — снимки состояния проекта без Git.\n"
            "- `/connect` — подключение OpenRouter / OpenAI / DeepSeek / локальной Ollama."
        )

    def _synthesize_file_content(self, filename: str, prompt: str) -> str:
        ext = Path(filename).suffix.lower()
        lower = prompt.lower()
        one_line = " ".join(prompt.split())
        py_safe = one_line.replace("\\", "/").replace('"', "'")  # cannot close a docstring or end in a backslash
        html_safe = html.escape(one_line)
        file_safe = html.escape(filename)
        py_safe_name = filename.replace("\\", "/").replace('"', "'")
        if ext == ".py":
            if "калькулятор" in lower or "calc" in lower:
                return (
                    '"""Интерактивный консольный калькулятор, созданный rbit."""\n\n'
                    "def calculate(expr: str) -> float:\n"
                    "    allowed = set('0123456789+-*/(). %')\n"
                    "    if not set(expr).issubset(allowed):\n"
                    "        raise ValueError('Недопустимые символы в выражении')\n"
                    "    if '**' in expr or len(expr) > 200:\n"
                    "        raise ValueError('Выражение слишком сложное')\n"
                    "    return float(eval(expr, {'__builtins__': {}}, {}))\n\n\n"
                    "def main() -> None:\n"
                    "    print('rbit Calculator (введите q для выхода)')\n"
                    "    while True:\n"
                    "        raw = input('> ').strip()\n"
                    "        if raw.lower() in ('q', 'exit'):\n"
                    "            break\n"
                    "        if not raw:\n"
                    "            continue\n"
                    "        try:\n"
                    "            print('=', calculate(raw))\n"
                    "        except Exception as err:\n"
                    "            print('Ошибка:', err)\n\n\n"
                    "if __name__ == '__main__':\n"
                    "    main()\n"
                )
            return (
                f'"""Модуль {py_safe_name} — сгенерирован агентом rbit.\n'
                f'Запрос: {py_safe}\n"""\n\n'
                "from __future__ import annotations\n\n\n"
                "def main() -> None:\n"
                f"    print({'Запущен модуль ' + filename + '!'!r})\n\n\n"
                "if __name__ == '__main__':\n"
                "    main()\n"
            )
        if ext in (".html", ".htm"):
            return (
                '<!doctype html>\n<html lang="ru">\n<head>\n'
                '  <meta charset="utf-8" />\n'
                f"  <title>{file_safe}</title>\n"
                "  <style>body{background:#0a0a0a;color:#eeeeee;font-family:monospace;padding:2rem;}"
                "h1{color:#fab283;}</style>\n"
                "</head>\n<body>\n"
                f"  <h1>rbit — {file_safe}</h1>\n"
                f"  <p>{html_safe}</p>\n"
                "</body>\n</html>\n"
            )
        if ext == ".md":
            return f"# {Path(filename).stem}\n\nСгенерировано в **rbit**.\n\n- Запрос: {one_line}\n"
        if ext == ".json":
            return json.dumps({"name": Path(filename).stem, "generated_by": "rbit", "prompt": prompt}, ensure_ascii=False, indent=2) + "\n"
        name_line = " ".join(filename.split())
        base = Path(filename).name.lower()
        hash_comment = {".sh", ".bash", ".zsh", ".yml", ".yaml", ".toml", ".rb", ".pl", ".r", ".conf", ".cfg", ".mk", ".ps1", ".env", ".properties"}
        slash_comment = {".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".c", ".h", ".cpp", ".hpp", ".cs", ".swift", ".kt", ".php", ".scala", ".dart", ".gradle"}
        if ext in hash_comment or base in ("dockerfile", "makefile", ".gitignore", ".dockerignore"):
            return f"# {name_line} — generated by rbit\n# {one_line}\n"
        if ext in slash_comment:
            return f"// {name_line} — generated by rbit\n// {one_line}\n"
        if ext in (".css", ".scss", ".less"):
            safe = lambda text: text.replace("*/", "* /")  # noqa: E731 - a comment must not be closed early
            return f"/* {safe(name_line)} — generated by rbit: {safe(one_line)} */\n"
        if ext in (".sql", ".lua", ".hs"):
            return f"-- {name_line} — generated by rbit\n-- {one_line}\n"
        if ext in (".bat", ".cmd"):
            return f"@echo off\r\nREM {name_line} — generated by rbit\r\nREM {one_line}\r\n"
        if ext in (".xml", ".svg", ".vue", ".svelte", ".xhtml"):
            return f"<!-- {name_line} — generated by rbit: {one_line.replace('--', '- -')} -->\n"
        if ext == ".ini":
            return f"; {name_line} — generated by rbit\n"
        if ext in (".txt", ".text", ""):
            return f"{one_line}\n"
        return ""  # a format we cannot write a valid stub for: an empty file is valid in most of them

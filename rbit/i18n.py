"""Minimal ru/en localization for user-facing TUI strings (config `locale`: "auto", "ru" or "en")."""

from __future__ import annotations

import os

_STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "context_overflow": "! Context overflow — compacting and retrying once…",
        "lock_other": "Warning: another rbit is already running in this workspace (pid {pid}).",
        "no_api_key": "No API key set — the built-in Smart agent is working. Open /connect or check `rbit doctor`.",
        "tests_failed_notice": "✗ Tests failed — sending the failures to the agent\n\n{tail}",
        "cmd_failed": "✗ Command failed — sending the output to the agent\n\n{tail}",
        "agent_busy": "Agent is busy — press Esc first.",
        "auto_compact": "Context {pct:.0f}% — auto-compacting…",
        "build_by_phrase": "Build mode (from a phrase in the prompt).",
        "copied": "Copied the last answer to the clipboard.",
        "delete_busy": "Cannot delete the current session while the agent is busy — press Esc first.",
        "interrupted": "Interrupted by user (esc).",
        "is_current": "This is the current session.",
        "mcp_added": "MCP server added: {name} (connecting…)",
        "mcp_reconnect": "Reconnecting MCP servers…",
        "memory_added": "Memory updated (+{added}).",
        "no_pending_commit": "No pending commit — run /commit first.",
        "no_skills": "No skills. Create .rbit/skills/<name>.md",
        "no_tests": "No test command detected; use /test <command>.",
        "nothing_commit": "Nothing to commit — working tree is clean.",
        "nothing_copy": "Nothing to copy yet — no assistant answer in this session.",
        "nothing_fork": "Nothing to fork — session is empty.",
        "nothing_retry": "Nothing to retry — no user prompt in this session.",
        "nothing_undo": "Nothing to undo.",
        "plan_by_phrase": "Plan mode (from a phrase in the prompt).",
        "prefix_allowed": "“{prefix}” will no longer be asked about.",
        "prompt_filled": "Prompt filled in — press Enter to send.",
        "queued": "Queued — will run after the current turn: {preview}",
        "running": "Running: {cmd}",
        "summarising": "Summarising…",
        "tests_failed": "✗ Tests failed — feeding failures to the agent",
        "tests_passed": "✓ Tests passed",
        "todo_added": "Todo added: {text}",
        "turn_done": "Turn finished",
        "usage_bug": "Usage: /bug <what is broken>",
        "usage_fork": "Usage: /fork [N] — N is the message index to branch at.",
        "usage_mcp": "Usage: /mcp add <name> <command…> | /mcp add <name> --url <url> | /mcp remove <name>",
        "usage_mcp_cmd": "Usage: /mcp add <name> <command…>",
        "usage_mcp_url": "Usage: /mcp add <name> --url <https://…>",
        "default_session_title": "New Session",
        "status_anthropic_overloaded": "Anthropic overloaded — retry {attempt}/{total} in {delay:.1f}s...",
        "status_context_check": "Checking the working folder context...",
        "status_exec_command": "Running command: {cmd}...",
        "status_gemini_retry": "Gemini: {error} — retry {attempt}/{total} in {delay:.1f}s...",
        "status_http_retry": "HTTP {code} — retry {attempt}/{total} in {delay:.1f}s...",
        "status_load_page": "Loading page {url}...",
        "status_model_unavailable": "Model unavailable ({reason}) — falling back to rbit/smart-local...",
        "status_net_retry": "Network unavailable ({exc}) — retry {attempt}/{total} in {delay:.1f}s...",
        "status_no_key_smart": "No API key set — using the built-in Smart agent (/connect for the API)",
        "status_ollama_retry": "Ollama: retry {attempt}/{total} in {delay:.1f}s...",
        "status_parallel_tools": "Parallel call ({count} read-only tools)...",
        "status_plan_mode": "Drafting a plan in PLAN mode...",
        "status_plan_write": "Planning creation of {name}...",
        "status_predictive_compact": "Predictive compaction ({tokens}/{window} tokens)...",
        "status_predictive_compact_step": "Predictive compaction of the step ({tokens}/{window} tokens)...",
        "status_read_context": "Reading context ({count} items)...",
        "status_reason_401": "401: the key is invalid or does not fit this API",
        "status_read_file": "Reading file {path}...",
        "status_request": "Calling {model}...",
        "status_routing": "routing: {model}",
        "status_scan_workspace": "Scanning the working directory...",
        "status_search_code": "Searching the codebase for `{term}`...",
        "status_stream_error": "Provider error in the stream: {error} — retry {attempt}/{total} in {delay:.1f}s...",
        "status_todo_build": "Building the task list (Todo)...",
        "status_tool_args": "streaming arguments: {label}",
        "status_write_file": "Writing file {name}...",
    },
    "ru": {
        "context_overflow": "! Контекст переполнен — компакция и один повтор…",
        "lock_other": "Внимание: другой rbit уже работает в этом воркспейсе (pid {pid}).",
        "no_api_key": "API-ключ не задан — работает встроенный Smart-агент. Откройте /connect или проверьте `rbit doctor`.",
        "tests_failed_notice": "✗ Тесты упали — отправляю падения агенту\n\n{tail}",
        "cmd_failed": "✗ Команда упала — отправляю вывод агенту\n\n{tail}",
        "agent_busy": "Агент занят — сначала нажмите Esc.",
        "auto_compact": "Контекст {pct:.0f}% — авто-компакция…",
        "build_by_phrase": "Режим Build (по фразе в промпте).",
        "copied": "Последний ответ скопирован в буфер обмена.",
        "delete_busy": "Нельзя удалить текущую сессию, пока агент занят — сначала нажмите Esc.",
        "interrupted": "Прервано пользователем (esc).",
        "is_current": "Это и есть текущая сессия.",
        "mcp_added": "MCP-сервер добавлен: {name} (подключаюсь…)",
        "mcp_reconnect": "Переподключаю MCP-серверы…",
        "memory_added": "Память пополнена (+{added}).",
        "no_pending_commit": "Нет ожидающего коммита — сначала выполните /commit.",
        "no_skills": "Нет скиллов. Создайте .rbit/skills/<name>.md",
        "no_tests": "Команда тестов не найдена; используйте /test <команда>.",
        "nothing_commit": "Коммитить нечего — рабочее дерево чистое.",
        "nothing_copy": "Копировать нечего — в этой сессии ещё нет ответа ассистента.",
        "nothing_fork": "Ветвить нечего — сессия пуста.",
        "nothing_retry": "Повторять нечего — в сессии нет запроса пользователя.",
        "nothing_undo": "Отменять нечего.",
        "plan_by_phrase": "Режим Plan (по фразе в промпте).",
        "prefix_allowed": "Команда «{prefix}» больше не спрашивается.",
        "prompt_filled": "Промпт подставлен — Enter для отправки.",
        "queued": "В очереди — выполнится после текущего хода: {preview}",
        "running": "Запуск: {cmd}",
        "summarising": "Собираю выжимку…",
        "tests_failed": "✗ Тесты упали — отправляю падения агенту",
        "tests_passed": "✓ Тесты прошли",
        "todo_added": "Задача добавлена: {text}",
        "turn_done": "Ход завершён",
        "usage_bug": "Использование: /bug <что сломано>",
        "usage_fork": "Использование: /fork [N] — N это индекс сообщения, с которого ветвить.",
        "usage_mcp": "Использование: /mcp add <имя> <команда…> | /mcp add <имя> --url <url> | /mcp remove <имя>",
        "usage_mcp_cmd": "Использование: /mcp add <имя> <команда…>",
        "usage_mcp_url": "Использование: /mcp add <имя> --url <https://…>",
        "default_session_title": "Новая сессия",
        "status_anthropic_overloaded": "Anthropic перегружен — повтор {attempt}/{total} через {delay:.1f}s...",
        "status_context_check": "Проверка контекста рабочей папки...",
        "status_exec_command": "Выполнение команды: {cmd}...",
        "status_gemini_retry": "Gemini: {error} — повтор {attempt}/{total} через {delay:.1f}s...",
        "status_http_retry": "HTTP {code} — повтор {attempt}/{total} через {delay:.1f}s...",
        "status_load_page": "Загрузка страницы {url}...",
        "status_model_unavailable": "Модель недоступна ({reason}) — fallback на rbit/smart-local...",
        "status_net_retry": "Сеть недоступна ({exc}) — повтор {attempt}/{total} через {delay:.1f}s...",
        "status_no_key_smart": "API-ключ не задан — используется встроенный Smart-агент (/connect для API)",
        "status_ollama_retry": "Ollama: повтор {attempt}/{total} через {delay:.1f}s...",
        "status_parallel_tools": "Параллельный вызов ({count} read-only инструментов)...",
        "status_plan_mode": "Составление плана в режиме PLAN...",
        "status_plan_write": "Планирование создания {name}...",
        "status_predictive_compact": "Предиктивная компакция ({tokens}/{window} токенов)...",
        "status_predictive_compact_step": "Предиктивная компакция шага ({tokens}/{window} токенов)...",
        "status_read_context": "Чтение контекста ({count} элементов)...",
        "status_reason_401": "401: ключ недействителен или не подходит к этому API",
        "status_read_file": "Чтение файла {path}...",
        "status_request": "Запрос к {model}...",
        "status_routing": "роутинг: {model}",
        "status_scan_workspace": "Сканирование рабочей директории...",
        "status_search_code": "Поиск `{term}` по кодовой базе...",
        "status_stream_error": "Ошибка провайдера в потоке: {error} — повтор {attempt}/{total} через {delay:.1f}s...",
        "status_todo_build": "Формирование списка задач (Todo)...",
        "status_tool_args": "стрим аргументов: {label}",
        "status_write_file": "Запись файла {name}...",
    },
}

_current = "en"


def detect_locale(env: dict[str, str] | None = None) -> str:
    """`ru` when the user's environment says Russian, otherwise `en`."""
    source = env if env is not None else os.environ
    for var in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        value = (source.get(var) or "").lower()
        if value:
            return "ru" if value.startswith("ru") else "en"
    return "en"


def resolve_locale(name: str | None) -> str:
    """The language a `locale` setting stands for: "auto" follows the environment; unknown names fall back to `en`."""
    wanted = (name or "auto").strip().lower()
    if wanted == "auto":
        wanted = detect_locale()
    return wanted if wanted in _STRINGS else "en"


def set_locale(name: str | None) -> str:
    """Selects the language ("auto" follows the environment); returns the one in effect."""
    global _current
    _current = resolve_locale(name)
    return _current


def current_locale() -> str:
    return _current


def tr(key: str, *, locale: str | None = None, **kwargs: object) -> str:
    """Text for `key` in `locale` (default: the process-wide language), falling back to English."""
    lang = locale if locale in _STRINGS else _current
    text = _STRINGS.get(lang, {}).get(key) or _STRINGS["en"].get(key) or key
    return text.format(**kwargs) if kwargs else text


def tr_cfg(cfg: dict[str, object] | None, key: str, **kwargs: object) -> str:
    """`tr` in the language of a config's `locale` setting, without touching the process-wide language.

    The agent engine and the HTTP server use this: each turn follows its own config, so concurrent
    turns cannot change each other's language.
    """
    return tr(key, locale=resolve_locale(str((cfg or {}).get("locale") or "auto")), **kwargs)


def is_default_session_title(title: str) -> bool:
    """True for an empty title or the default title of any language (also those of older versions)."""
    return title == "" or any(title == strings["default_session_title"] for strings in _STRINGS.values())

"""Validation of `.rbit/config.json` values: wrong types and unknown choices are reported with the fix,
instead of being silently ignored or crashing later. Unknown keys are not errors (plugins add their own)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

#: key -> (accepted types, human description)
_TYPES: dict[str, tuple[tuple[type, ...], str]] = {
    "model": ((str,), "a model id string"),
    "api_base": ((str,), "a URL string"),
    "api_key": ((str,), "a string (or \"keyring\")"),
    "protocol": ((str,), "\"anthropic\", \"gemini\" or empty"),
    "max_tokens": ((int,), "a positive integer"),
    "max_steps": ((int,), "a positive integer (0 or unset = no limit)"),
    "thinking_budget": ((int,), "a token budget of at least 1024 (0 or unset = off); Anthropic only"),
    "turn_timeout_s": ((int, float), "seconds as a positive number (0 or unset = no limit)"),
    "max_cost_usd": ((int, float), "a positive number"),
    "budget_usd": ((int, float), "a positive number"),
    "daily_budget_usd": ((int, float), "a positive number"),
    "daily_token_limit": ((int,), "a positive integer"),
    "stream": ((bool,), "true or false"),
    "mascot": ((bool,), "true or false (false hides Bit, the mascot)"),
    "parallel_tool_calls": ((bool,), "true or false (false = at most one tool call per model step)"),
    "send_images": ((bool,), "true or false"),
    "auto_title": ((bool,), "true or false"),
    "auto_compact": ((bool,), "true or false"),
    "auto_memory": ((bool,), "true or false"),
    "test_gate": ((bool,), "true or false"),
    "self_check": ((bool,), "true or false"),
    "allow_secret_reads": ((bool,), "true or false"),
    "allow_secret_writes": ((bool,), "true or false"),
    "allow_outside_paths": ((bool,), "true or false"),
    "bash_sandbox": ((bool,), "true or false"),
    "auto_compact_at": ((int, float), "a percentage between 1 and 100"),
    "permissions": ((list, dict), "a list of rules or an object"),
    "mcp": ((dict,), "an object of server definitions"),
    "profiles": ((dict,), "an object of named overlays"),
    "extra_headers": ((dict,), "an object of header names to values"),
    "model_router": ((dict, bool), "an object (or true)"),
}

_CHOICES: dict[str, tuple[str, ...]] = {
    "untrusted_content_policy": ("confirm", "deny", "off"),
    "shell_sandbox": ("off", "auto", "strict"),
    "prompt_caching": ("auto", "on", "off"),
    "locale": ("auto", "ru", "en"),
    "budget_mode": ("off", "none", "warn", "strict"),  # (`none` is an alias of off in usage.py)
    "effort": ("auto", "low", "medium", "high"),
    "prompt_profile": ("default", "fast", "careful", "reviewer", "docs"),
}


def validate_config(cfg: dict[str, Any]) -> list[str]:
    """Human-readable problems, one per line; empty when everything is fine."""
    problems: list[str] = []
    for key, (types, description) in _TYPES.items():
        if key not in cfg or cfg[key] is None:
            continue
        value = cfg[key]
        if bool not in types and isinstance(value, bool):
            problems.append(f"`{key}` is {value!r}; expected {description}.")
        elif not isinstance(value, types):
            problems.append(f"`{key}` is {value!r}; expected {description}.")
        elif key in ("max_tokens", "daily_token_limit") and isinstance(value, int) and value < 1:
            problems.append(f"`{key}` is {value}; expected {description}.")
        elif key == "thinking_budget" and isinstance(value, int) and (value < 0 or 0 < value < 1024):
            problems.append(f"`{key}` is {value}; expected {description}.")
        elif key == "max_steps" and isinstance(value, int) and value < 0:
            problems.append(f"`{key}` is {value}; expected {description}.")
        elif key in ("max_cost_usd", "budget_usd", "daily_budget_usd", "turn_timeout_s") and isinstance(value, (int, float)) and value < 0:
            problems.append(f"`{key}` is {value}; expected {description}.")
        elif key == "auto_compact_at" and isinstance(value, (int, float)) and not 1 <= value <= 100:
            problems.append(f"`{key}` is {value}; expected {description}.")
    for key, allowed in _CHOICES.items():
        value = cfg.get(key)
        if isinstance(value, str) and value.strip() and value.strip().lower() not in allowed:
            problems.append(f"`{key}` is {value!r}; expected one of: {', '.join(allowed)}.")
    return problems


_SECRET_KEY_RE = re.compile(r"(api[_-]?key|token|secret|password|passwd|authorization|credential)", re.I)


_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,}$")  # `OPENAI_API_KEY`: the name of a variable, not a secret


def _is_reference(value: str) -> bool:
    v = value.strip()
    return not v or v == "keyring" or v.startswith(("$", "env:", "${", "keyring:", "%"))


def plaintext_secret_warnings(cfg: dict[str, Any]) -> list[str]:
    """Where the config holds a credential in plain text instead of `keyring` or an environment reference.

    A key in `.rbit/config.json` is easy to commit by accident; `rbit login` stores it in the OS keyring.
    The values themselves are never put in the message."""
    found: list[str] = []

    def walk(node: Any, path: str, depth: int) -> None:
        if depth > 6:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                where = f"{path}.{key}" if path else str(key)
                if isinstance(value, str):
                    if (
                        _SECRET_KEY_RE.search(str(key))
                        and not re.search(r"(_env|_file|_path|_cmd|_command|_url|_name|_header)$", str(key), re.I)
                        and not _is_reference(value)
                        and not _ENV_NAME_RE.match(value.strip())
                        and len(value.strip()) >= 8
                    ):
                        found.append(where)
                else:
                    walk(value, where, depth + 1)
        elif isinstance(node, list):
            for i, item in enumerate(node[:50]):
                walk(item, f"{path}[{i}]", depth + 1)

    walk(cfg, "", 0)
    return [
        f"`{where}` holds a credential in plain text; store it with `rbit login` (keyring) or reference an environment variable."
        for where in found
    ]


def project_secret_warnings(workspace: Path) -> list[str]:
    """Plain-text credentials in the project's `.rbit/config.json` that git would commit.

    Empty when the file is missing, holds none, or is git-ignored (a key in an ignored file stays local)."""
    import json
    import subprocess

    path = workspace / ".rbit" / "config.json"
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(cfg, dict) or cfg.get("warn_plaintext_secrets") is False:
        return []
    found = plaintext_secret_warnings(cfg)
    if not found:
        return []
    try:
        code = subprocess.run(
            ["git", "check-ignore", "-q", ".rbit/config.json"], cwd=workspace, capture_output=True, timeout=3
        ).returncode
    except (OSError, subprocess.SubprocessError):
        return found  # cannot tell: warn
    # 0: ignored, 128: not a git repository (nothing can be committed): both are quiet; 1: would be committed
    return [] if code in (0, 128) else found

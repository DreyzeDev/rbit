"""Validation of `.rbit/config.json` values: wrong types and unknown choices are reported with the fix,
instead of being silently ignored or crashing later. Unknown keys are not errors (plugins add their own)."""

from __future__ import annotations

from typing import Any

#: key -> (accepted types, human description)
_TYPES: dict[str, tuple[tuple[type, ...], str]] = {
    "model": ((str,), "a model id string"),
    "api_base": ((str,), "a URL string"),
    "api_key": ((str,), "a string (or \"keyring\")"),
    "protocol": ((str,), "\"anthropic\", \"gemini\" or empty"),
    "max_tokens": ((int,), "a positive integer"),
    "max_steps": ((int,), "a positive integer (0 or unset = no limit)"),
    "max_cost_usd": ((int, float), "a positive number"),
    "budget_usd": ((int, float), "a positive number"),
    "daily_budget_usd": ((int, float), "a positive number"),
    "daily_token_limit": ((int,), "a positive integer"),
    "stream": ((bool,), "true or false"),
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
        elif key == "max_steps" and isinstance(value, int) and value < 0:
            problems.append(f"`{key}` is {value}; expected {description}.")
        elif key in ("max_cost_usd", "budget_usd", "daily_budget_usd") and isinstance(value, (int, float)) and value < 0:
            problems.append(f"`{key}` is {value}; expected {description}.")
        elif key == "auto_compact_at" and isinstance(value, (int, float)) and not 1 <= value <= 100:
            problems.append(f"`{key}` is {value}; expected {description}.")
    for key, allowed in _CHOICES.items():
        value = cfg.get(key)
        if isinstance(value, str) and value.strip() and value.strip().lower() not in allowed:
            problems.append(f"`{key}` is {value!r}; expected one of: {', '.join(allowed)}.")
    return problems

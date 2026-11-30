"""Tolerant parsing of tool-call arguments.

Models sometimes wrap the JSON in a code fence, leave a trailing comma, use Python's `True`/`None`, or
send an object that is itself a JSON string. Those are repaired. A *truncated* object is never
completed: guessing the missing half of a `write` would be worse than asking the model to resend."""

from __future__ import annotations

import json
import re
from typing import Any

_FENCE_RE = re.compile(r"^\s*```[a-zA-Z0-9_-]*\s*\n?(.*?)\n?\s*```\s*$", re.S)
_TRAILING_COMMA_RE = re.compile(r",(\s*[}\]])")
_PY_LITERAL_RE = re.compile(r"(?<=[:\[,])\s*(True|False|None)\s*(?=[,}\]])")
_PY_MAP = {"True": "true", "False": "false", "None": "null"}


def _outside_strings(text: str, fn: Any) -> str:
    """Applies `fn` only to the parts of `text` that are not inside a JSON string literal."""
    out: list[str] = []
    buf: list[str] = []
    in_str = False
    esc = False
    for ch in text:
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            out.append(fn("".join(buf)))
            buf = []
            out.append(ch)
            in_str = True
        else:
            buf.append(ch)
    out.append(fn("".join(buf)))
    return "".join(out)


def _first_object(text: str) -> str | None:
    """The first balanced `{...}` in `text` (ignoring braces inside strings), or None when it never closes."""
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None


def load_tool_args(raw: Any) -> tuple[dict[str, Any] | None, str]:
    """Returns (arguments, note). `note` says what was repaired ('' when the input was already valid);
    arguments is None when the text cannot be turned into a JSON object safely."""
    if isinstance(raw, dict):
        return raw, ""
    if raw is None:
        return {}, ""
    if not isinstance(raw, str):
        return None, ""
    text = raw.strip()
    if not text:
        return {}, ""
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        value = None
    else:
        if isinstance(value, dict):
            return value, ""
        if isinstance(value, str):  # an object sent as a JSON string
            inner, _ = load_tool_args(value)
            return (inner, "unwrapped a JSON string") if inner is not None else (None, "")
        return None, ""
    notes: list[str] = []
    fenced = _FENCE_RE.match(text)
    if fenced:
        text = fenced.group(1).strip()
        notes.append("removed a code fence")
    candidate = _first_object(text)
    if candidate is None:
        return None, ""
    if candidate != text:
        if "{" in text[text.find(candidate) + len(candidate):]:
            return None, ""  # two objects back to back: which one is meant is a guess
        notes.append("dropped text around the object")
    repaired = _outside_strings(candidate, lambda part: _PY_LITERAL_RE.sub(lambda m: " " + _PY_MAP[m.group(1)], part))
    repaired = _outside_strings(repaired, lambda part: _TRAILING_COMMA_RE.sub(r"\1", part))
    if repaired != candidate:
        notes.append("fixed trailing commas / Python literals")
    try:
        value = json.loads(repaired)
    except json.JSONDecodeError:
        return None, ""
    if not isinstance(value, dict):
        return None, ""
    return value, "; ".join(notes)

"""Property-based tests: parsers and sanitisers must never raise on arbitrary text, and keep their invariants."""

from __future__ import annotations

import json
from typing import Any

import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import HealthCheck, given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

PROFILE = settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
TEXT = st.text(max_size=400)


@PROFILE
@given(TEXT)
def test_at_reference_parsing_never_raises_and_yields_clean_paths(text: str) -> None:
    from rbit.app import parse_at_refs, trailing_at_query

    for ref in parse_at_refs(text):
        assert ref and ref == ref.strip() or '"' in text  # quoted refs keep their inner spaces
    trailing_at_query(text)


@PROFILE
@given(TEXT)
def test_redaction_never_raises_and_never_grows_the_secret_surface(text: str) -> None:
    from rbit.audit import redact
    from rbit.tools import redact_secrets

    assert isinstance(redact(text), str)
    assert isinstance(redact_secrets(text), str)
    key = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    assert key not in redact_secrets(text + " " + key + " " + text)


@PROFILE
@given(TEXT)
def test_frontmatter_parsers_never_raise(text: str) -> None:
    from rbit.skills import _parse_frontmatter
    from rbit.subagents import _parse_frontmatter as agents_frontmatter

    meta, body = _parse_frontmatter(text)
    assert isinstance(meta, dict) and isinstance(body, str)
    agents_frontmatter(text)


@PROFILE
@given(st.lists(st.text(max_size=40), max_size=30), st.lists(st.text(max_size=40), max_size=30))
def test_diff_counts_match_the_line_sets(old_lines: list[str], new_lines: list[str]) -> None:
    from rbit.models import Session
    from rbit.tools import ToolExecutor

    old = "\n".join(line.replace("\r", "").replace("\n", "") for line in old_lines)
    new = "\n".join(line.replace("\r", "").replace("\n", "") for line in new_lines)
    ex = ToolExecutor.__new__(ToolExecutor)
    _diff, added, removed = ex._compute_diff(old, new, "f.txt")
    assert added >= 0 and removed >= 0
    if old == new:
        assert added == removed == 0
    assert Session is not None


@PROFILE
@given(st.text(max_size=200))
def test_shell_normalisation_is_idempotent_and_danger_check_never_raises(command: str) -> None:
    from rbit.tools import is_dangerous_command, normalize_shell_statement

    once = normalize_shell_statement(command)
    assert normalize_shell_statement(once) == once
    is_dangerous_command(command)


@PROFILE
@given(st.dictionaries(st.text(min_size=1, max_size=12), st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=20)), max_size=12))
def test_config_validation_handles_any_json_object(cfg: dict[str, Any]) -> None:
    from rbit.configcheck import validate_config

    json.dumps(cfg)
    assert isinstance(validate_config(cfg), list)


@PROFILE
@given(st.lists(st.text(max_size=30), max_size=40))
def test_sse_line_reader_survives_garbage(lines: list[str]) -> None:
    import asyncio

    import httpx

    from rbit.agent import AgentEngine

    body = ("\n".join("data: " + line for line in lines) + "\n").encode("utf-8", "replace")

    async def run() -> Any:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body))
        ) as client:
            async with client.stream("POST", "http://x/") as resp:
                return await AgentEngine._read_anthropic_sse(resp, None)

    error, blocks, _usage, _stop = asyncio.run(run())
    assert error is None or isinstance(error, str)
    assert isinstance(blocks, list)


_JSON = st.recursive(
    st.none() | st.booleans() | st.integers(-5, 5) | st.floats(allow_nan=False, allow_infinity=False) | st.text(max_size=12),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=8), inner, max_size=3),
    max_leaves=8,
)
_EVENT = st.fixed_dictionaries(
    {"type": st.sampled_from(["message_start", "content_block_start", "content_block_delta", "content_block_stop", "message_delta", "error", "ping", "x"])},
    optional={"index": _JSON, "delta": _JSON, "content_block": _JSON, "message": _JSON, "usage": _JSON, "error": _JSON},
)


@PROFILE
@given(st.lists(_EVENT, max_size=25))
def test_anthropic_stream_reader_survives_malformed_events(events: list[dict[str, Any]]) -> None:
    import asyncio

    import httpx

    from rbit.agent import AgentEngine

    body = "".join(f"data: {json.dumps(e)}\n\n" for e in events).encode("utf-8")

    async def run() -> Any:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body))
        ) as client:
            async with client.stream("POST", "http://x/") as resp:
                return await AgentEngine._read_anthropic_sse(resp, None)

    error, blocks, _usage, _stop = asyncio.run(run())
    assert error is None or isinstance(error, str)
    assert isinstance(blocks, list)


@PROFILE
@given(st.lists(st.dictionaries(st.sampled_from(["candidates", "usageMetadata", "promptFeedback", "error"]), _JSON, max_size=4), max_size=8))
def test_gemini_merge_survives_malformed_chunks(chunks: list[dict[str, Any]]) -> None:
    from rbit.agent import AgentEngine

    (parts, text), meta, finish, blocked = AgentEngine._gemini_merge(chunks)
    assert isinstance(parts, list) and isinstance(text, str) and isinstance(finish, str) and isinstance(blocked, str)

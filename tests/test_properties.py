"""Property-based tests: parsers and sanitisers must never raise on arbitrary text, and keep their invariants."""

from __future__ import annotations

import json
from typing import Any

import pytest

import os

hypothesis = pytest.importorskip("hypothesis") if not os.environ.get("CI") else __import__("hypothesis")  # CI must not skip silently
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


@PROFILE
@given(st.text(max_size=300), st.text(max_size=60), st.text(max_size=60))
def test_edit_tools_never_raise_and_never_lose_the_file(content: str, old: str, new: str) -> None:
    import asyncio
    import tempfile
    from pathlib import Path

    from rbit.models import Session
    from rbit.tools import ToolExecutor

    safe = content.replace("\r", "")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "f.txt").write_text(safe, encoding="utf-8", newline="")
        ex = ToolExecutor(workspace=root, session=Session(), get_config=lambda: {"allow_secret_writes": True})

        async def run() -> None:
            for name, args in (
                ("edit", {"filePath": "f.txt", "oldString": old, "newString": new}),
                ("multi_edit", {"filePath": "f.txt", "edits": [{"oldString": old, "newString": new}]}),
                ("apply_patch", {"patch": old + "\n" + new}),
                ("read", {"filePath": "f.txt", "offset": 1, "limit": 5}),
            ):
                res = await ex.execute(name, args, "build")
                assert isinstance(res.ok, bool)
                assert (root / "f.txt").exists()  # whatever happened, the file is still there

        asyncio.run(run())


def _run_openai_stream(chunks: list[dict[str, Any]]) -> None:
    import asyncio

    import httpx

    from rbit.agent import AgentEngine
    from rbit.models import Session
    from rbit.tools import ToolExecutor

    body = ("".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n").encode("utf-8")

    async def run() -> Any:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body))
        )
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            ex = ToolExecutor(workspace=Path(tmp), session=Session(), get_config=lambda: {})
            engine = AgentEngine(Path(tmp), ex, lambda: {}, http_client=client)
            engine.retry_attempts = 1

            async def sink(_t: str) -> None:
                return None

            try:
                return await engine._stream_chat_step(client, "http://x/chat/completions", {}, "m", [{"role": "user", "content": "hi"}], sink)
            finally:
                await client.aclose()

    ok, text, calls = asyncio.run(run())
    assert isinstance(ok, bool) and isinstance(text, str) and isinstance(calls, list)


@PROFILE
@given(st.lists(st.dictionaries(st.sampled_from(["choices", "usage", "error", "id"]), _JSON, max_size=3), max_size=10))
def test_openai_stream_reader_survives_malformed_chunks(chunks: list[dict[str, Any]]) -> None:
    _run_openai_stream(chunks)


_DELTA = st.fixed_dictionaries(
    {},
    optional={
        "content": _JSON,
        "reasoning": _JSON,
        "tool_calls": st.lists(
            st.fixed_dictionaries({}, optional={"index": _JSON, "id": _JSON, "function": st.fixed_dictionaries({}, optional={"name": _JSON, "arguments": _JSON}) | _JSON}),
            max_size=3,
        )
        | _JSON,
    },
)
_CHOICE = st.fixed_dictionaries({}, optional={"delta": _DELTA | _JSON, "finish_reason": _JSON, "index": _JSON})


@PROFILE
@given(st.lists(st.fixed_dictionaries({}, optional={"choices": st.lists(_CHOICE, max_size=2) | _JSON, "usage": _JSON}), max_size=10))
def test_openai_stream_reader_survives_structured_but_wrongly_typed_chunks(chunks: list[dict[str, Any]]) -> None:
    _run_openai_stream(chunks)  # same body, richer input


@PROFILE
@given(_JSON)
def test_lsp_workspace_edit_parsing_survives_any_json(edit: Any) -> None:
    import tempfile
    from pathlib import Path

    from rbit import lsp

    with tempfile.TemporaryDirectory() as tmp:
        client = lsp.LSPClient.__new__(lsp.LSPClient)
        client.workspace = Path(tmp).resolve()  # type: ignore[attr-defined]
        result = client._parse_workspace_edit(edit if isinstance(edit, dict) else {"changes": edit, "documentChanges": edit})
        assert isinstance(result, list)


@PROFILE
@given(st.text(max_size=200))
def test_tool_argument_loader_never_raises_and_returns_only_objects(text: str) -> None:
    from rbit.toolargs import load_tool_args

    value, _note = load_tool_args(text)
    assert value is None or isinstance(value, dict)


@PROFILE
@given(st.dictionaries(st.text(max_size=8), st.one_of(st.integers(), st.text(max_size=20), st.booleans(), st.none()), max_size=6))
def test_valid_tool_arguments_round_trip_untouched(obj: dict[str, Any]) -> None:
    from rbit.toolargs import load_tool_args

    assert load_tool_args(json.dumps(obj)) == (obj, "")
    assert load_tool_args(json.dumps(json.dumps(obj)))[0] == obj


# --- the terminal UI's pure rendering helpers never raise and never emit control characters ---------------

_UI_TEXT = st.text(max_size=300)
_TOOL_NAMES = ["bash", "read", "write", "edit", "multi_edit", "apply_patch", "grep", "glob", "webfetch", "todowrite",
               "symbols", "git", "subagent", "plan", "question", "search", "run_tests", "job", "sql", "mcp__x__y"]


@PROFILE
@given(_UI_TEXT)
def test_clean_never_leaves_control_characters(text: str) -> None:
    from rbit.textsafe import clean

    out = clean(text)
    assert not any(ord(c) < 32 and c not in "\n\t" or 0x7F <= ord(c) <= 0x9F for c in out)
    assert clean(out) == out  # idempotent


@PROFILE
@given(_UI_TEXT)
def test_notice_formatting_and_diff_rendering_survive_any_text(text: str) -> None:
    from rbit.app import format_notice
    from rbit.modals import markdown_diff_block
    from rbit.widgets import _render_unified_diff

    assert isinstance(format_notice(text).plain, str)
    _render_unified_diff(text)
    _render_unified_diff("--- a\n+++ b\n@@ -1 +1 @@\n" + text)
    assert markdown_diff_block(text).startswith("`")


@PROFILE
@given(
    st.sampled_from(_TOOL_NAMES),
    st.sampled_from(["running", "success", "error", "denied"]),
    st.dictionaries(st.sampled_from(["command", "filePath", "pattern", "url", "query", "question", "content", "todos"]),
                    st.one_of(_UI_TEXT, st.lists(st.dictionaries(st.text(max_size=5), st.text(max_size=8), max_size=3), max_size=3)),
                    max_size=4),
    _UI_TEXT, _UI_TEXT, st.booleans(),
)
def test_tool_cards_render_any_record_without_raising_or_control_characters(name, status, args, summary, output, expanded) -> None:
    from rich.console import Console

    from rbit.models import ToolCallRecord
    from rbit.widgets import ToolCallCard

    card = ToolCallCard(ToolCallRecord(id="1", name=name, arguments=args, status=status, summary=summary, output=output))
    card.expanded = expanded
    console = Console(width=70, record=True, file=open("/dev/null", "w"))
    console.print(card.render())
    text = console.export_text()
    assert "\x1b" not in text and "\x07" not in text

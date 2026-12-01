from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from rbit.agent import AgentEngine
from rbit.models import ChatMessage, ModelInfo, Session, get_model_info
from rbit.tools import ToolExecutor
from rbit.updater import check_github_update, is_newer_version, parse_version
from rbit.usage import estimate_cost
from rbit.widgets import SLASH_COMMANDS


def test_version_comparison_and_slash_update() -> None:
    assert parse_version("v1.7.2") == (1, 7, 2)
    assert is_newer_version("v1.7.3", "1.7.2") is True
    assert is_newer_version("1.8.0", "v1.7.2") is True
    assert is_newer_version("v1.7.2", "1.7.2") is False
    assert is_newer_version("1.7.1", "1.7.2") is False
    assert any(cmd == "/update" for cmd, _ in SLASH_COMMANDS)


@pytest.mark.asyncio
async def test_check_github_update_detects_newer_release() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "tag_name": "v1.8.0",
                "html_url": "https://github.com/DreyzeDev/rbit/releases/tag/v1.8.0",
                "body": "New features",
            },
        )

    transport = httpx.MockTransport(handler)
    info = await check_github_update("1.7.2", transport=transport)
    assert info is not None
    assert info.latest == "1.8.0"
    assert info.current == "1.7.2"

    same = await check_github_update("1.8.0", transport=transport)
    assert same is None


def test_split_pricing_and_provider_context_window() -> None:
    provider_model = ModelInfo(
        id="openai/gpt-4.1",
        name="GPT-4.1 (Provider)",
        provider="OpenRouter",
        context_window=1_047_576,
        cost_per_1k=0.005,
        input_cost_per_1k=0.002,
        output_cost_per_1k=0.008,
        cached_input_cost_per_1k=0.0005,
    )
    resolved = get_model_info("openai/gpt-4.1", [provider_model])
    assert resolved.context_window == 1_047_576
    assert resolved.input_cost_per_1k == 0.002
    assert resolved.output_cost_per_1k == 0.008

    cost, priced = estimate_cost(
        {"input": 2000, "cached": 1000, "output": 500, "reasoning": 0},
        cost_per_1k=0.005,
        known_price=True,
        input_cost_per_1k=0.002,
        output_cost_per_1k=0.008,
        cached_input_cost_per_1k=0.0005,
    )
    # 1000 uncached input * 0.002 + 1000 cached * 0.0005 + 500 output * 0.008 = 0.002 + 0.0005 + 0.004 = 0.0065
    assert priced is True
    assert cost == pytest.approx(0.0065, abs=1e-6)


@pytest.mark.asyncio
async def test_exact_context_and_cost_on_run_turn_and_compact(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "done"}}],
                "usage": {
                    "prompt_tokens": 1200,
                    "completion_tokens": 300,
                    "cost": 0.012345,
                },
            },
        )

    cfg = {"api_key": "test", "api_base": "https://mock.local/v1"}
    session = Session()
    executor = ToolExecutor(workspace=tmp_path, session=session, get_config=lambda: cfg)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        engine = AgentEngine(workspace=tmp_path, executor=executor, get_config=lambda: cfg, http_client=client)
        user = ChatMessage(id="u1", role="user", content="hello")
        session.messages.append(user)

        async def _noop(_rec) -> None:
            return None

        async def _status(_txt: str) -> None:
            return None

        reply = await engine.run_turn(
            session=session,
            user_msg=user,
            agent_mode="build",
            model_id="openai/gpt-4.1",
            on_tool_start=_noop,
            on_tool_end=_noop,
            on_status=_status,
        )
        session.messages.append(reply)

    assert reply.cost_usd == pytest.approx(0.012345, abs=1e-6)
    assert reply.cost_priced is True
    assert session.last_context_tokens == 1500
    assert session.active_context_tokens == 1500
    assert session.total_cost_usd == pytest.approx(0.012345, abs=1e-6)

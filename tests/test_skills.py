"""Skills tool/prompt, custom subagent definitions, and subagent tool wiring."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from rbit.agent import AgentEngine
from rbit.models import ChatMessage, Session, ToolCallRecord, short_id
from rbit.skills import load_skills, skill_tool_schema, skills_prompt
from rbit.subagents import load_subagents
from rbit.tools import ToolExecutor


def _noop_hooks() -> tuple[Any, Any]:
    async def _rec(_rec: ToolCallRecord) -> None:
        return None

    async def _status(_status: str) -> None:
        return None

    return _rec, _status


@pytest.mark.asyncio
async def test_skill_tool_loads_body_with_args(tmp_path: Path) -> None:
    skills_dir = tmp_path / ".rbit" / "skills"
    skills_dir.mkdir(parents=True)
    (skills_dir / "deploy.md").write_text(
        "---\ndescription: Deploy helper\n---\nRun `deploy {args}` carefully.\n",
        encoding="utf-8",
    )
    executor = ToolExecutor(workspace=tmp_path, session=Session(), get_config=dict)
    result = await executor.execute("skill", {"name": "deploy", "args": "--prod"})
    assert result.ok is True
    assert "Deploy helper" in result.output
    assert "deploy --prod" in result.output


@pytest.mark.asyncio
async def test_skill_tool_unknown_lists_names(tmp_path: Path) -> None:
    skills_dir = tmp_path / ".rbit" / "skills"
    skills_dir.mkdir(parents=True)
    (skills_dir / "one.md").write_text("One body\n", encoding="utf-8")
    executor = ToolExecutor(workspace=tmp_path, session=Session(), get_config=dict)
    result = await executor.execute("skill", {"name": "nope"})
    assert result.ok is False
    assert "one" in result.output


@pytest.mark.asyncio
async def test_opencode_skill_md_layout_is_discovered(tmp_path: Path) -> None:
    skill_dir = tmp_path / ".rbit" / "skills" / "testing"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("---\ndescription: Test runner\n---\nRun pytest.\n", encoding="utf-8")
    skills = load_skills(tmp_path)
    assert "testing" in skills
    assert skills["testing"]["description"] == "Test runner"


@pytest.mark.asyncio
async def test_skill_schema_and_prompt(tmp_path: Path) -> None:
    skills_dir = tmp_path / ".rbit" / "skills"
    skills_dir.mkdir(parents=True)
    (skills_dir / "fmt.md").write_text("---\ndescription: Format code\n---\nUse formatter.\n", encoding="utf-8")
    skills = load_skills(tmp_path)
    schema = skill_tool_schema(skills)
    assert schema is not None and schema["function"]["name"] == "skill"
    prompt = skills_prompt(skills)
    assert "fmt: Format code" in prompt


@pytest.mark.asyncio
async def test_skills_reach_system_prompt_and_tool_list(tmp_path: Path) -> None:
    skills_dir = tmp_path / ".rbit" / "skills"
    skills_dir.mkdir(parents=True)
    (skills_dir / "fmt.md").write_text("---\ndescription: Format code\n---\nUse formatter.\n", encoding="utf-8")
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    session = Session()
    executor = ToolExecutor(workspace=tmp_path, session=session, get_config=dict)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        engine = AgentEngine(
            workspace=tmp_path,
            executor=executor,
            get_config=lambda: {"api_key": "test", "api_base": "https://mock.local/v1"},
            http_client=client,
        )
        user_msg = ChatMessage(id=short_id(), role="user", content="hi")
        session.messages.append(user_msg)
        rec, status = _noop_hooks()
        reply = await engine.run_turn(
            session=session,
            user_msg=user_msg,
            agent_mode="build",
            model_id="openai/gpt-4.1",
            on_tool_start=rec,
            on_tool_end=rec,
            on_status=status,
        )

    assert reply.content == "ok"
    system = captured[0]["messages"][0]["content"]
    assert "Available skills" in system
    assert "fmt: Format code" in system
    tool_names = {tool["function"]["name"] for tool in captured[0]["tools"]}
    assert "skill" in tool_names


def test_custom_subagent_file_is_loaded(tmp_path: Path) -> None:
    agents_dir = tmp_path / ".rbit" / "agents"
    agents_dir.mkdir(parents=True)
    (agents_dir / "reviewer.md").write_text(
        "---\ndescription: Review changes\ntools: read, grep\n---\nYou review code carefully.\n",
        encoding="utf-8",
    )
    agents = load_subagents(tmp_path, {})
    assert "explore" in agents
    reviewer = agents["reviewer"]
    assert reviewer.description == "Review changes"
    assert reviewer.tools == {"read", "grep"}
    assert reviewer.read_only is True
    assert "You review code carefully." in reviewer.prompt


@pytest.mark.asyncio
async def test_custom_subagent_rejects_disallowed_tools(tmp_path: Path) -> None:
    agents_dir = tmp_path / ".rbit" / "agents"
    agents_dir.mkdir(parents=True)
    (agents_dir / "reviewer.md").write_text(
        "---\ndescription: Review changes\ntools: read\n---\nYou review code carefully.\n",
        encoding="utf-8",
    )
    requests: list[dict[str, Any]] = []
    step = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal step
        body = json.loads(request.content.decode("utf-8"))
        requests.append(body)
        step += 1
        if step == 1:
            call = {
                "id": "c1",
                "type": "function",
                "function": {"name": "write", "arguments": '{"filePath":"x.txt","content":"no"}'},
            }
            return httpx.Response(200, json={"choices": [{"message": {"content": "", "tool_calls": [call]}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "review done"}}]})

    session = Session()
    executor = ToolExecutor(workspace=tmp_path, session=session, get_config=dict)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        engine = AgentEngine(
            workspace=tmp_path,
            executor=executor,
            get_config=lambda: {"api_key": "test", "api_base": "https://mock.local/v1"},
            http_client=client,
        )
        result = await engine._run_subagent(
            {"goal": "review", "agent": "reviewer"},
            model_id="gpt-4.1",
            api_base="https://mock.local/v1",
            api_key="test",
        )

    assert result.ok is True
    assert "review done" in result.output
    assert "subagent reviewer" in result.output
    assert not (tmp_path / "x.txt").exists()
    tool_msgs = [m for m in requests[1]["messages"] if m["role"] == "tool"]
    assert "not allowed for subagent `reviewer`" in tool_msgs[0]["content"]


@pytest.mark.asyncio
async def test_unknown_subagent_lists_available(tmp_path: Path) -> None:
    executor = ToolExecutor(workspace=tmp_path, session=Session(), get_config=dict)
    engine = AgentEngine(workspace=tmp_path, executor=executor, get_config=dict)
    result = await engine._run_subagent({"goal": "x", "agent": "ghost"}, model_id="", api_base="", api_key="")
    assert result.ok is False
    assert "explore" in result.output


@pytest.mark.asyncio
async def test_build_subagent_can_write(tmp_path: Path) -> None:
    agents_dir = tmp_path / ".rbit" / "agents"
    agents_dir.mkdir(parents=True)
    (agents_dir / "fixer.md").write_text(
        "---\nmode: build\ntools: write\n---\nYou fix code.\n",
        encoding="utf-8",
    )
    step = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal step
        step += 1
        if step == 1:
            call = {
                "id": "c1",
                "type": "function",
                "function": {"name": "write", "arguments": '{"filePath":"fixed.txt","content":"ok\\n"}'},
            }
            return httpx.Response(200, json={"choices": [{"message": {"content": "", "tool_calls": [call]}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "fixed"}}]})

    session = Session()
    executor = ToolExecutor(workspace=tmp_path, session=session, get_config=dict)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        engine = AgentEngine(
            workspace=tmp_path,
            executor=executor,
            get_config=lambda: {"api_key": "test", "api_base": "https://mock.local/v1"},
            http_client=client,
        )
        result = await engine._run_subagent(
            {"goal": "fix", "agent": "fixer"},
            model_id="gpt-4.1",
            api_base="https://mock.local/v1",
            api_key="test",
        )

    assert result.ok is True
    assert (tmp_path / "fixed.txt").read_text(encoding="utf-8") == "ok\n"

@pytest.mark.asyncio
async def test_artifact_tool_lifecycle(tmp_path: Path) -> None:
    executor = ToolExecutor(workspace=tmp_path, session=Session(), get_config=dict)
    created = await executor.execute("artifact", {"action": "create", "name": "report.md", "content": "# Report\n"})
    assert created.ok is True
    assert (tmp_path / ".rbit" / "artifacts" / "report.md").exists()
    read = await executor.execute("artifact", {"action": "read", "name": "report"})
    assert read.ok is True and "# Report" in read.output
    listed = await executor.execute("artifact", {"action": "list"})
    assert "report.md" in listed.output
    deleted = await executor.execute("artifact", {"action": "delete", "name": "report.md"})
    assert deleted.ok is True
    assert not (tmp_path / ".rbit" / "artifacts" / "report.md").exists()

@pytest.mark.asyncio
async def test_question_tool_callback_and_noninteractive(tmp_path: Path) -> None:
    executor = ToolExecutor(workspace=tmp_path, session=Session(), get_config=dict)
    unavailable = await executor.execute("question", {"question": "Which OS?"})
    assert unavailable.ok is False
    assert "non-interactive" in unavailable.summary

    async def answer(question: str, options: list[str]) -> str:
        assert question == "Pick one"
        assert options == ["a", "b"]
        return "b"

    executor = ToolExecutor(workspace=tmp_path, session=Session(), get_config=dict, question_cb=answer)
    result = await executor.execute("question", {"question": "Pick one", "options": ["a", "b"]})
    assert result.ok is True
    assert result.output == "b"

def test_builtin_rbit_design_skill_is_loaded(tmp_path: Path) -> None:
    skills = load_skills(tmp_path)
    assert "rbit-design" in skills
    assert "liquid glass" in skills["rbit-design"]["description"].lower()
    assert "rbit design" in skills["rbit-design"]["body"].lower()
    assert skills["rbit-design"]["source"] == "builtin"
    assert skills["rbit-design"]["category"] == "design"


def test_builtin_skill_library_and_search(tmp_path: Path) -> None:
    from rbit.skills import create_skill, search_skills, skills_by_category

    skills = load_skills(tmp_path, include_global=False)
    for expected in (
        "code-review",
        "bug-hunt",
        "refactor",
        "test-writer",
        "security-audit",
        "arch-plan",
        "perf-optimize",
        "api-design",
        "git-commit",
        "docs-writer",
        "rbit-design",
    ):
        assert expected in skills

    sec = search_skills(skills, "owasp")
    assert "security-audit" in sec

    grouped = skills_by_category(skills)
    assert "engineering" in grouped
    assert "security" in grouped

    # Project skill overrides built-in skill and reports source="project"
    created = create_skill(
        "code-review",
        directory=tmp_path / ".rbit" / "skills",
        description="Custom project review",
        category="engineering",
        mode="review",
    )
    assert created.is_file()
    reloaded = load_skills(tmp_path, include_global=False)
    assert reloaded["code-review"]["source"] == "project"
    assert reloaded["code-review"]["description"] == "Custom project review"


def test_personal_skill_library_create_fork_remove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from rbit import skills as skills_mod

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(skills_mod.Path, "home", classmethod(lambda cls: fake_home))

    forked = skills_mod.fork_skill_to_personal("bug-hunt", tmp_path)
    assert forked.is_file()
    loaded = load_skills(tmp_path, include_global=True)
    assert loaded["bug-hunt"]["source"] == "personal"

    custom = skills_mod.create_skill(
        "my-helper",
        directory=skills_mod.personal_skill_dir(),
        description="Personal helper",
        category="workflow",
    )
    assert custom.is_file()
    assert "my-helper" in load_skills(tmp_path, include_global=True)

    assert skills_mod.remove_personal_skill("my-helper") is True
    assert "my-helper" not in load_skills(tmp_path, include_global=True)


@pytest.mark.asyncio
async def test_skill_library_modal_renders_library_create_and_install(tmp_path: Path) -> None:
    from textual.app import App, ComposeResult
    from textual.widgets import Input, OptionList
    from rbit.modals import SkillLibraryModal

    skills = load_skills(tmp_path, include_global=False)

    class _Host(App[None]):
        def compose(self) -> ComposeResult:
            return []

    app = _Host()
    async with app.run_test() as pilot:
        modal = SkillLibraryModal(skills)
        app.push_screen(modal)
        await pilot.pause()

        olist = modal.query_one("#skill-list", OptionList)
        ids = [olist.get_option_at_index(i).id for i in range(olist.option_count)]
        assert "__create__" in ids
        assert "__install__" in ids
        assert "skill:code-review" in ids
        assert "skill:rbit-design" in ids

        search = modal.query_one("#skill-search", Input)
        search.value = "security"
        await pilot.pause()
        filtered_ids = [olist.get_option_at_index(i).id for i in range(olist.option_count)]
        assert "skill:security-audit" in filtered_ids
        assert "skill:rbit-design" not in filtered_ids


@pytest.mark.asyncio
async def test_skill_detail_modal_has_back_run_and_fork_buttons(tmp_path: Path) -> None:
    from textual.app import App, ComposeResult
    from textual.widgets import Button
    from rbit.modals import SkillDetailModal

    skills = load_skills(tmp_path, include_global=False)

    class _Host(App[None]):
        def compose(self) -> ComposeResult:
            return []

    app = _Host()
    async with app.run_test() as pilot:
        modal = SkillDetailModal(skills["code-review"])
        app.push_screen(modal)
        await pilot.pause()

        assert modal.query_one("#btn-skd-run", Button) is not None
        assert modal.query_one("#btn-skd-fork", Button) is not None
        assert modal.query_one("#btn-skd-back", Button) is not None

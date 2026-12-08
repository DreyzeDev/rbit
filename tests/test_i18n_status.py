"""Localisation of the agent engine's status lines and of the default session title.

The Python core is the single source of localised text: these tests check the text that is
actually emitted (status hooks and `POST /v1/turns` events), not the translation tables.
"""

from __future__ import annotations

import http.client
import json
import socket
import threading
import time
from argparse import Namespace
from pathlib import Path
from typing import Any

import httpx
import pytest

from rbit import i18n
from rbit.agent import AgentEngine
from rbit.cli import _run_serve
from rbit.models import ChatMessage, Session
from rbit.storage import StorageManager
from rbit.tools import ToolExecutor

# --- helpers ---------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _restore_process_locale():
    """`set_locale` is process-global (see tests/test_app.py): leave it as other tests expect."""
    yield
    i18n.set_locale("en")


def _sse(chunks: list[dict[str, Any]]) -> httpx.Response:
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})


async def _statuses(tmp_path: Path, cfg: dict[str, Any], handler, model: str = "openai/gpt-4.1") -> list[str]:
    """Runs a real `AgentEngine.run_turn` against a mocked provider and returns every status text."""
    storage = StorageManager(workspace=tmp_path)
    storage.ensure_dirs()
    session = Session(id="s1", title="t", messages=[])
    user = ChatMessage(id="u1", role="user", content="hello")
    session.messages.append(user)
    executor = ToolExecutor(workspace=tmp_path, session=session, storage=storage, get_config=lambda: cfg)
    engine = AgentEngine(workspace=tmp_path, executor=executor, get_config=lambda: cfg, storage=storage)
    engine.http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    seen: list[str] = []

    async def on_status(text: str) -> None:
        seen.append(text)

    async def noop(*_a: Any, **_kw: Any) -> None:
        return None

    try:
        await engine.run_turn(
            session=session, user_msg=user, agent_mode="build", model_id=model,
            on_tool_start=noop, on_tool_end=noop, on_status=on_status, on_stream_chunk=noop,
        )
    finally:
        await engine.http_client.aclose()
    return seen


def _ok_handler(_request: httpx.Request) -> httpx.Response:
    return _sse([{"choices": [{"delta": {"content": "hi"}, "finish_reason": "stop"}]}])


def _unauthorized_handler(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(401, json={"error": {"message": "bad key"}})


# --- engine status text -----------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("locale", "expected"),
    [("ru", "Запрос к openai/gpt-4.1..."), ("en", "Calling openai/gpt-4.1...")],
)
async def test_request_status_follows_locale(tmp_path: Path, locale: str, expected: str) -> None:
    statuses = await _statuses(tmp_path, {"api_key": "k", "locale": locale}, _ok_handler)
    assert expected in statuses  # the model id is a technical value and is never translated


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("ru", "Модель недоступна (401: ключ недействителен или не подходит к этому API) — fallback на rbit/smart-local..."),
        ("en", "Model unavailable (401: the key is invalid or does not fit this API) — falling back to rbit/smart-local..."),
    ],
)
async def test_model_unavailable_fallback_status(tmp_path: Path, locale: str, expected: str) -> None:
    statuses = await _statuses(tmp_path, {"api_key": "k", "locale": locale}, _unauthorized_handler)
    assert expected in statuses


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("locale", "expected"),
    [("ru", "стрим аргументов: write · 600 B"), ("en", "streaming arguments: write · 600 B")],
)
async def test_tool_argument_streaming_status_follows_locale(tmp_path: Path, locale: str, expected: str) -> None:
    cfg: dict[str, Any] = {"api_key": "test", "locale": locale}
    executor = ToolExecutor(workspace=tmp_path, session=Session())

    def handler(_request: httpx.Request) -> httpx.Response:
        return _sse([
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "write"}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "x" * 600}}]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
        ])

    engine = AgentEngine(workspace=tmp_path, executor=executor, get_config=lambda: cfg)
    engine.http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    seen: list[str] = []

    async def on_status(text: str) -> None:
        seen.append(text)

    async def noop(_p: str) -> None:
        return None

    try:
        await engine._stream_chat_step(
            client=engine.http_client, url="https://mock.local/v1/chat/completions", headers={},
            model_id="openai/gpt-4.1", messages=[{"role": "user", "content": "hi"}],
            on_stream_chunk=noop, on_status=on_status,
        )
    finally:
        await engine.http_client.aclose()
    assert expected in seen
    assert seen[-1] == ""  # the clearing status is unchanged by localisation


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("locale", "pattern"),
    [("ru", r"^HTTP 503 — повтор 1/\d+ через [\d.]+s\.\.\.$"), ("en", r"^HTTP 503 — retry 1/\d+ in [\d.]+s\.\.\.$")],
)
async def test_http_retry_status_keeps_numbers_and_follows_locale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, locale: str, pattern: str
) -> None:
    import asyncio
    import re

    real_sleep = asyncio.sleep

    async def instant(_seconds: float, *a: Any, **kw: Any) -> None:
        await real_sleep(0)

    monkeypatch.setattr("rbit.agent.asyncio.sleep", instant)
    calls = {"n": 0}

    def flaky(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503, text="busy") if calls["n"] == 1 else _ok_handler(_request)

    statuses = await _statuses(tmp_path, {"api_key": "k", "locale": locale}, flaky)
    assert any(re.match(pattern, s) for s in statuses), statuses


# --- locale resolution -------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"LANG": "ru_RU.UTF-8"}, "Запрос к openai/gpt-4.1..."),
        ({"LC_ALL": "ru_RU.UTF-8", "LANG": "en_US.UTF-8"}, "Запрос к openai/gpt-4.1..."),  # LC_ALL wins, as in detect_locale
        ({"LANG": "en_US.UTF-8"}, "Calling openai/gpt-4.1..."),
        ({}, "Calling openai/gpt-4.1..."),  # no hint at all: English
    ],
)
async def test_auto_locale_uses_the_existing_environment_detection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: dict[str, str], expected: str
) -> None:
    for var in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        monkeypatch.delenv(var, raising=False)
    for var, value in env.items():
        monkeypatch.setenv(var, value)
    for cfg in ({"api_key": "k", "locale": "auto"}, {"api_key": "k"}):  # an explicit "auto" and no setting at all
        assert expected in await _statuses(tmp_path, cfg, _ok_handler)


@pytest.mark.asyncio
async def test_explicit_locale_beats_the_environment_and_unknown_falls_back_to_english(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LC_ALL", "ru_RU.UTF-8")
    assert "Calling openai/gpt-4.1..." in await _statuses(tmp_path, {"api_key": "k", "locale": "en"}, _ok_handler)
    assert "Calling openai/gpt-4.1..." in await _statuses(tmp_path, {"api_key": "k", "locale": "klingon"}, _ok_handler)


def test_engines_with_different_locales_do_not_affect_each_other(tmp_path: Path) -> None:
    """The engine reads its own config: the process-wide language is not touched."""
    i18n.set_locale("en")
    ru_engine = AgentEngine(workspace=tmp_path, executor=ToolExecutor(workspace=tmp_path, session=Session()), get_config=lambda: {"locale": "ru"})
    en_engine = AgentEngine(workspace=tmp_path, executor=ToolExecutor(workspace=tmp_path, session=Session()), get_config=lambda: {"locale": "en"})
    assert ru_engine._t("status_request", model="m") == "Запрос к m..."
    assert en_engine._t("status_request", model="m") == "Calling m..."
    assert i18n.current_locale() == "en"


def test_tr_keeps_its_existing_behaviour() -> None:
    i18n.set_locale("ru")
    assert i18n.tr("nothing_undo") == "Отменять нечего."
    assert i18n.tr("nothing_undo", locale="en") == "Nothing to undo."
    assert i18n.tr("unknown_key_xyz") == "unknown_key_xyz"


def test_every_language_defines_the_same_keys() -> None:
    assert set(i18n._STRINGS["en"]) == set(i18n._STRINGS["ru"])


# --- default session title ---------------------------------------------------------------------


def test_default_session_title_helper_knows_every_language_and_empty() -> None:
    for title in ("", "Новая сессия", "New Session"):
        assert i18n.is_default_session_title(title)
    for title in ("My refactor", "new session", "Новая сессия 2", " "):
        assert not i18n.is_default_session_title(title)


@pytest.mark.parametrize(("locale", "title"), [("ru", "Новая сессия"), ("en", "New Session")])
def test_new_session_default_title_follows_the_process_locale(locale: str, title: str) -> None:
    i18n.set_locale(locale)
    assert Session().title == title


def test_sessions_from_older_versions_keep_their_stored_title() -> None:
    i18n.set_locale("en")
    old = Session.from_dict({"id": "abc", "title": "Новая сессия", "messages": []})
    assert old.title == "Новая сессия"  # loading never rewrites a stored title
    assert i18n.is_default_session_title(old.title)  # ...but it is still recognised as a default


# --- HTTP API: titles and event structure ------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _call(port: int, method: str, path: str, body: dict | None = None) -> tuple[int, Any]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        data = json.dumps(body).encode() if body is not None else None
        conn.request(method, path, body=data, headers={"Content-Type": "application/json"} if data else {})
        resp = conn.getresponse()
        raw = resp.read().decode()
        if path == "/v1/turns" and resp.status == 200:
            return resp.status, [json.loads(line) for line in raw.splitlines() if line.strip()]
        return resp.status, json.loads(raw) if raw else {}
    finally:
        conn.close()


@pytest.fixture()
def serve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Starts `rbit serve` in `tmp_path` with the given `locale` setting; returns its port."""

    class _NoService:
        def __init__(self) -> None:
            raise RuntimeError("no user service settings in tests")

    monkeypatch.setattr("rbit.service.ServiceManager", _NoService)
    monkeypatch.delenv("RBIT_SERVER_TOKEN", raising=False)

    def start(locale: str) -> int:
        workdir = tmp_path / f"ws-{locale}"
        (workdir / ".rbit").mkdir(parents=True)
        (workdir / ".rbit" / "config.json").write_text(json.dumps({"locale": locale}), encoding="utf-8")
        port = _free_port()
        args = Namespace(dir=str(workdir), port=port)
        threading.Thread(target=lambda: _run_serve(args, hostname="127.0.0.1"), daemon=True).start()
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                if _call(port, "GET", "/health")[0] == 200:
                    return port
            except OSError:
                time.sleep(0.1)
        raise AssertionError("server did not start")

    return start


@pytest.mark.parametrize(("locale", "title"), [("ru", "Новая сессия"), ("en", "New Session")])
def test_session_created_without_a_title_gets_the_localised_default(serve, locale: str, title: str) -> None:
    port = serve(locale)
    assert _call(port, "POST", "/v1/sessions", {})[1]["title"] == title


@pytest.mark.parametrize("default_title", ["Новая сессия", "New Session"])
@pytest.mark.parametrize("locale", ["ru", "en"])
def test_turn_titles_a_session_that_still_has_a_default_title(serve, locale: str, default_title: str) -> None:
    """Either language's default title is replaced by the first prompt, whatever the current locale."""
    port = serve(locale)
    sid = _call(port, "POST", "/v1/sessions", {"title": default_title})[1]["id"]
    status, events = _call(port, "POST", "/v1/turns", {"prompt": "fix the login bug", "session_id": sid})
    assert status == 200
    assert next(e for e in events if e["type"] == "session")["title"] == "fix the login bug"
    assert _call(port, "GET", f"/v1/sessions/{sid}")[1]["title"] == "fix the login bug"


@pytest.mark.parametrize("locale", ["ru", "en"])
def test_turn_never_overwrites_a_custom_title(serve, locale: str) -> None:
    port = serve(locale)
    sid = _call(port, "POST", "/v1/sessions", {"title": "My refactor"})[1]["id"]
    _call(port, "POST", "/v1/turns", {"prompt": "something else", "session_id": sid})
    assert _call(port, "GET", f"/v1/sessions/{sid}")[1]["title"] == "My refactor"
    # an explicit title in the turn request also still wins over a session that was already used
    status, _events = _call(port, "POST", "/v1/turns", {"prompt": "again", "session_id": sid, "title": "Ignored on used sessions"})
    assert status == 200
    assert _call(port, "GET", f"/v1/sessions/{sid}")[1]["title"] == "My refactor"


def test_new_session_made_by_a_turn_gets_the_first_prompt_as_title(serve) -> None:
    port = serve("en")
    _, events = _call(port, "POST", "/v1/turns", {"prompt": "  explain   the project  "})
    assert next(e for e in events if e["type"] == "session")["title"] == "explain the project"


def test_turn_event_structure_is_identical_in_every_language(serve) -> None:
    """Only the human-readable `status` text may differ between locales; types and fields may not."""
    shapes: dict[str, list[tuple[str, tuple[str, ...]]]] = {}
    texts: dict[str, list[str]] = {}
    for locale in ("ru", "en"):
        port = serve(locale)
        status, events = _call(port, "POST", "/v1/turns", {"prompt": "read README.md and explain the project"})
        assert status == 200
        shapes[locale] = [(e["type"], tuple(sorted(e))) for e in events if e["type"] != "delta"]  # delta count varies with timing
        texts[locale] = [e["text"] for e in events if e["type"] == "status"]
        assert all(isinstance(e["text"], str) for e in events if e["type"] == "status")
    assert texts["ru"], "the built-in agent emits status lines for this prompt"
    assert [t for t in texts["ru"]] != [t for t in texts["en"]]  # the wording really differs
    assert {s for s, _ in shapes["ru"]} == {s for s, _ in shapes["en"]}
    assert shapes["ru"] == shapes["en"]
    assert shapes["ru"][-1] == ("done", ("session_id", "type"))

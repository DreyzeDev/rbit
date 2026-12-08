"""Agent turn lifecycle against a real `rbit serve` process, a scripted LLM server and real child processes."""

from __future__ import annotations

import http.client
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.name != "posix", reason="process checks need POSIX")
BOOT = "import sys, runpy; sys.path[:] = [p for p in sys.path if p not in ('', '.')]; runpy.run_module('rbit.cli', run_name='__main__', alter_sys=True)"
TOKEN = "test-token"
API_KEY = "sk-test-secret-key-9f3a1c"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class FakeLLM:
    """OpenAI-compatible streaming endpoint. The last user message picks the behaviour."""

    def __init__(self) -> None:
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a: object) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"data": [{"id": "fake/model"}]}).encode())

            def do_POST(self) -> None:  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                msgs = body.get("messages", [])
                last_user = next((m for m in reversed(msgs) if m.get("role") == "user"), {})
                text = json.dumps(last_user.get("content"))
                step = len([m for m in msgs if m.get("role") == "tool"])
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()

                def send(delta: dict, finish: str | None = None) -> None:
                    chunk = {"id": "c", "object": "chat.completion.chunk", "model": "fake/model", "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                    self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
                    self.wfile.flush()

                try:
                    m = re.search(r"(HANG|SLOW|QUICK)-(\w+)", text)
                    kind, tag = (m.group(1), m.group(2)) if m else ("QUICK", "x")
                    outer.seen.append((kind, tag, step))
                    if kind == "HANG" and step == 0:
                        send({"tool_calls": [{"index": 0, "id": "call_1", "type": "function", "function": {"name": "bash", "arguments": json.dumps({"command": f"sleep 3{tag.count('a') + 1}1"})}}]})
                        send({}, "tool_calls")
                    elif kind == "SLOW" and step == 0:
                        for i in range(100):
                            send({"content": f"slow-{tag}-{i} "})
                            time.sleep(0.2)
                        send({}, "stop")
                    else:
                        send({"content": f"reply-{tag}"})
                        send({}, "stop")
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.seen: list[tuple[str, str, int]] = []
        self.port = free_port()
        self.srv = ThreadingHTTPServer(("127.0.0.1", self.port), H)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.srv.shutdown()


class Core:
    def __init__(self, proj: Path, llm: FakeLLM) -> None:
        self.proj, self.llm, self.port = proj, llm, free_port()
        self.proc: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        env = {**os.environ, "RBIT_SERVER_TOKEN": TOKEN, "RBIT_API_BASE": f"http://127.0.0.1:{self.llm.port}/v1", "RBIT_API_KEY": API_KEY,
               "RBIT_SHELL_SANDBOX": os.environ.get("RBIT_TEST_SANDBOX", "off"), "RBIT_APPROVALS": "1", "PYTHONUNBUFFERED": "1"}
        self.proc = subprocess.Popen([sys.executable, "-I", "-c", BOOT, "serve", "--port", str(self.port), "-d", str(self.proj)], env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, cwd=str(self.proj))
        end = time.time() + 40
        while time.time() < end:
            try:
                if self.call("GET", "/v1/status")[0] == 200:
                    return
            except OSError:
                time.sleep(0.2)
        raise AssertionError("core did not start")

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            data = json.dumps(body).encode() if body is not None else None
            c.request(method, path, body=data, headers={"Authorization": f"Bearer {TOKEN}", **({"Content-Type": "application/json"} if data else {})})
            r = c.getresponse()
            raw = r.read()
            return r.status, json.loads(raw) if raw else {}
        finally:
            c.close()

    def turn(self, session_id: str, prompt: str) -> "TurnStream":
        return TurnStream(self, session_id, prompt)

    def stop(self, sig: int = signal.SIGTERM) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(sig)
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class TurnStream:
    """Reads one turn's NDJSON stream in a thread and approves tool calls like the desktop does."""

    def __init__(self, core: Core, session_id: str, prompt: str, approve: bool = True) -> None:
        self.core, self.events, self.error = core, [], ""
        self.conn = http.client.HTTPConnection("127.0.0.1", core.port, timeout=60)
        self.conn.request("POST", "/v1/turns", body=json.dumps({"prompt": prompt, "session_id": session_id}), headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
        self.resp = self.conn.getresponse()
        self.approve = approve
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    def _read(self) -> None:
        try:
            while True:
                line = self.resp.readline()
                if not line:
                    return
                ev = json.loads(line)
                self.events.append(ev)
                if ev.get("type") == "tool_approval" and self.approve:
                    self.core.call("POST", "/v1/approvals", {"id": ev["id"], "approved": True})
        except Exception as exc:  # noqa: BLE001
            self.error = str(exc)

    def wait_for(self, pred, timeout: float = 30.0) -> dict:  # type: ignore[no-untyped-def]
        end = time.time() + timeout
        while time.time() < end:
            for ev in list(self.events):
                if pred(ev):
                    return ev
            time.sleep(0.05)
        raise AssertionError(f"event not seen; got {[e.get('type') for e in self.events]}")

    def types(self) -> list[str]:
        return [e.get("type") for e in self.events]


def pids_matching(needle: str) -> list[int]:
    out = []
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            except OSError:
                continue
            if needle in cmd and "pytest" not in cmd:
                out.append(int(d.name))
    return out


def wait_gone(needle: str, timeout: float = 10.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if not pids_matching(needle):
            return True
        time.sleep(0.1)
    return False


@pytest.fixture()
def rig(tmp_path: Path):  # type: ignore[no-untyped-def]
    proj = tmp_path / "proj"
    (proj / ".rbit").mkdir(parents=True)
    (proj / ".rbit" / "config.json").write_text(json.dumps({"model": "fake/model"}))
    llm = FakeLLM()
    core = Core(proj, llm)
    core.start()
    yield core
    core.stop(signal.SIGKILL)
    llm.stop()
    subprocess.run(["pkill", "-f", "sleep 3[0-9]1"], check=False)


def new_session(core: Core) -> str:
    st, body = core.call("POST", "/v1/sessions", {})
    assert st in (200, 201), body
    return body["id"]


def test_stop_during_a_running_command_kills_the_command_and_ends_the_turn_cleanly(rig: Core) -> None:
    sid = new_session(rig)
    t = rig.turn(sid, "HANG-b")
    t.wait_for(lambda e: e.get("type") == "tool_call")
    assert wait_for_proc("sleep 311"), "the command never started"
    st, body = rig.call("POST", f"/v1/sessions/{sid}/abort", {})
    assert st == 200 and body["aborted"] is True
    t.wait_for(lambda e: e.get("type") == "done", 20)
    assert "aborted" in t.types() and t.types()[-1] == "done"
    assert wait_gone("sleep 311"), "cancelling the turn left the running command behind (orphan)"
    # the session is usable again and does not stay 'busy'
    t2 = rig.turn(sid, "QUICK-c")
    t2.wait_for(lambda e: e.get("type") == "done")
    assert any(e.get("type") == "message" and "reply-c" in e.get("content", "") for e in t2.events)


def wait_for_proc(needle: str, timeout: float = 15.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if pids_matching(needle):
            return True
        time.sleep(0.1)
    return False


def test_two_sessions_run_independently_and_their_events_do_not_mix(rig: Core) -> None:
    a, b = new_session(rig), new_session(rig)
    ta = rig.turn(a, "SLOW-aaa")
    tb = rig.turn(b, "SLOW-bbb")
    ta.wait_for(lambda e: e.get("type") == "delta")
    tb.wait_for(lambda e: e.get("type") == "delta")
    rig.call("POST", f"/v1/sessions/{a}/abort", {})
    ta.wait_for(lambda e: e.get("type") == "done", 20)
    assert not any(e.get("type") == "done" for e in tb.events), "aborting session A ended session B"
    time.sleep(0.6)
    assert any(e.get("type") == "delta" for e in tb.events[-5:])
    blob_a = json.dumps(ta.events)
    blob_b = json.dumps(tb.events)
    assert "slow-bbb" not in blob_a and "slow-aaa" not in blob_b, "events leaked between sessions"
    for ev in ta.events + tb.events:
        if ev.get("session_id"):
            assert ev["session_id"] in (a, b)
    assert {e["session_id"] for e in ta.events if e.get("session_id")} == {a}
    rig.call("POST", f"/v1/sessions/{b}/abort", {})
    tb.wait_for(lambda e: e.get("type") == "done", 20)


def test_a_second_turn_in_a_running_session_is_refused_not_duplicated(rig: Core) -> None:
    sid = new_session(rig)
    t = rig.turn(sid, "SLOW-one")
    t.wait_for(lambda e: e.get("type") == "delta")
    c = http.client.HTTPConnection("127.0.0.1", rig.port, timeout=10)
    c.request("POST", "/v1/turns", body=json.dumps({"prompt": "QUICK-two", "session_id": sid}), headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    r = c.getresponse()
    assert r.status == 409, r.read()
    assert all(tag != "two" for _k, tag, _s in rig.llm.seen), "the duplicate request reached the model"
    rig.call("POST", f"/v1/sessions/{sid}/abort", {})
    t.wait_for(lambda e: e.get("type") == "done", 20)


def test_killing_the_core_mid_turn_leaves_the_session_marked_unfinished_and_no_orphan_command(rig: Core) -> None:
    sid = new_session(rig)
    t = rig.turn(sid, "HANG-b")
    t.wait_for(lambda e: e.get("type") == "tool_call")
    assert wait_for_proc("sleep 311")
    rig.stop(signal.SIGTERM)  # what the desktop does when the window closes
    assert wait_gone("sleep 311"), "closing the core left the agent's command running (orphan)"
    rig.start()
    st, detail = rig.call("GET", f"/v1/sessions/{sid}")
    assert st == 200 and detail["finished"] is False, "an interrupted turn must be distinguishable from a completed one"
    assert sum(1 for m in detail["messages"] if m["role"] == "user") == 1, "the prompt must not be duplicated"
    # recovery never resumes the interrupted work by itself
    time.sleep(1.0)
    assert rig.llm.seen.count(("HANG", "b", 0)) == 1


def test_credentials_never_reach_logs_sessions_or_the_change_journal(rig: Core) -> None:
    sid = new_session(rig)
    t = rig.turn(sid, "QUICK-secrets")
    t.wait_for(lambda e: e.get("type") == "done")
    rig.call("GET", f"/v1/sessions/{sid}")
    rig.call("GET", "/v1/status")
    rig.call("GET", "/v1/sandbox")
    rig.stop(signal.SIGTERM)
    err = rig.proc.stderr.read().decode(errors="replace") if rig.proc and rig.proc.stderr else ""
    assert API_KEY not in err and TOKEN not in err
    for f in (rig.proj / ".rbit").rglob("*"):
        if f.is_file():
            data = f.read_bytes()
            assert API_KEY.encode() not in data and TOKEN.encode() not in data, f"credential found in {f}"
    assert API_KEY not in json.dumps(t.events) and TOKEN not in json.dumps(t.events)


def test_terminals_need_the_token_and_belong_to_one_project_core(rig: Core, tmp_path: Path) -> None:
    c = http.client.HTTPConnection("127.0.0.1", rig.port, timeout=10)
    c.request("POST", "/v1/terminals", body=json.dumps({}), headers={"Content-Type": "application/json"})
    assert c.getresponse().status == 401, "a terminal must not be creatable without the token"
    st, term = rig.call("POST", "/v1/terminals", {})
    assert st in (200, 201), term
    other_proj = tmp_path / "other"
    (other_proj / ".rbit").mkdir(parents=True)
    other = Core(other_proj, rig.llm)
    other.start()
    try:
        assert other.call("POST", f"/v1/terminals/{term['id']}/input", {"data": "ZWNobyBoaQo="})[0] == 404, "another project's core must not know this terminal"
        assert other.call("DELETE", f"/v1/terminals/{term['id']}")[0] == 404
        assert term["id"] not in json.dumps(other.call("GET", "/v1/terminals")[1])
        assert term["id"] in json.dumps(rig.call("GET", "/v1/terminals")[1]), "the other core's DELETE must not have touched it"
    finally:
        other.stop(signal.SIGKILL)
    assert rig.call("DELETE", f"/v1/terminals/{term['id']}")[0] == 200

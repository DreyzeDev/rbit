import { describe, expect, it } from "vitest";
import { elapsedSeconds, liveActivity, reduceTurn, removeApproval, startTurn, type TurnState } from "../turn";

const run = (events: Record<string, unknown>[], t0 = 1000): TurnState =>
  events.reduce((s, e, i) => reduceTurn(s, e, t0 + (i + 1) * 100), startTurn("go", t0));

describe("reduceTurn", () => {
  it("treats delta as the whole text so far (replace, not append)", () => {
    const s = run([{ type: "delta", text: "Hel" }, { type: "delta", text: "Hello" }]);
    expect(s.text).toBe("Hello");
  });
  it("appends reasoning increments and tracks thinking", () => {
    const s = run([{ type: "thinking", active: true }, { type: "reasoning", text: "a" }, { type: "reasoning", text: "b" }]);
    expect(s.reasoning).toBe("ab");
    expect(s.thinking).toBe(true);
  });
  it("tracks a tool from start to result in order, without duplicates", () => {
    const s = run([
      { type: "tool_call", id: "t1", name: "read", arguments: { filePath: "a.py" } },
      { type: "tool_call", id: "t1", name: "read", arguments: {} },
      { type: "tool_call", id: "t2", name: "bash", arguments: { command: "ls" } },
      { type: "tool_result", id: "t1", name: "read", status: "success", summary: "read a.py", output: "x", diff: "", duration_ms: 12 },
    ]);
    expect(s.tools.map((t) => [t.id, t.status])).toEqual([["t1", "success"], ["t2", "running"]]);
    expect(s.tools[0]).toMatchObject({ summary: "read a.py", durationMs: 12, arguments: { filePath: "a.py" } });
  });
  it("accepts a result for a tool it never saw start", () => {
    const s = run([{ type: "tool_result", id: "z", name: "edit", status: "error", summary: "", output: "boom", diff: "", duration_ms: 1 }]);
    expect(s.tools[0]).toMatchObject({ id: "z", status: "error", output: "boom" });
  });
  it("collects approvals and removes the answered one", () => {
    let s = run([{ type: "tool_approval", id: "a1", tool: "bash", input: "rm -rf x", destructive: true }, { type: "tool_approval", id: "a1", tool: "bash", input: "", destructive: false }]);
    expect(s.approvals).toEqual([{ id: "a1", tool: "bash", input: "rm -rf x", destructive: true }]);
    s = removeApproval(s, "a1");
    expect(s.approvals).toEqual([]);
  });
  it("takes the session title announced by the core", () => {
    const s = run([{ type: "session", session_id: "s1", title: "Fix login bug" }, { type: "session", session_id: "s1" }]);
    expect(s).toMatchObject({ sessionId: "s1", title: "Fix login bug" });
  });
  it("completes normally: message then done", () => {
    const s = run([
      { type: "session", session_id: "s1" },
      { type: "delta", text: "partial" },
      { type: "message", content: "final", message: { id: "m", role: "assistant", content: "final", tokens: 5 } },
      { type: "done", session_id: "s1" },
    ]);
    expect(s).toMatchObject({ phase: "done", text: "final", sessionId: "s1" });
    expect(s.final?.tokens).toBe(5);
    expect(elapsedSeconds(s, 99999)).toBeCloseTo(0.4, 5);
  });
  it("keeps the aborted outcome when done follows, and marks running tools interrupted", () => {
    const s = run([{ type: "tool_call", id: "t", name: "bash", arguments: {} }, { type: "tool_approval", id: "a", tool: "bash", input: "x", destructive: false }, { type: "aborted", session_id: "s" }, { type: "done" }]);
    expect(s.phase).toBe("aborted");
    expect(s.tools[0].status).toBe("interrupted");
    expect(s.approvals).toEqual([]);
  });
  it("keeps an error outcome with its text", () => {
    const s = run([{ type: "error", text: "401 bad key" }, { type: "done" }]);
    expect(s).toMatchObject({ phase: "error", error: "401 bad key" });
  });
  it("ignores ping and unknown events", () => {
    const s = run([{ type: "ping" }, { type: "future_thing", x: 1 }]);
    expect(s.phase).toBe("running");
  });
  it("a done without anything else is a clean finish", () => {
    expect(run([{ type: "done" }]).phase).toBe("done");
  });
});

describe("live status", () => {
  const st = (text: string) => ({ type: "status", text });
  it("starts with no status and shows the generic indicator", () => {
    const s = startTurn("go", 0);
    expect(s.status).toBe("");
    expect(liveActivity(s)).toEqual({ kind: "status", label: "Working…" });
  });
  it("replaces the status in place instead of accumulating", () => {
    const s = run([st("Запрос к m..."), st("Чтение файла a.py...")]);
    expect(s.status).toBe("Чтение файла a.py...");
    expect(s.tools).toHaveLength(0);
    expect(liveActivity(s)).toEqual({ kind: "status", label: "Чтение файла a.py..." });
  });
  it("shows the core's localized text verbatim, whatever the language", () => {
    expect(liveActivity(run([st("Calling gpt...")]))?.label).toBe("Calling gpt...");
    expect(liveActivity(run([st("Запрос к gpt...")]))?.label).toBe("Запрос к gpt...");
  });
  it("falls back to Working… for a blank status", () => {
    expect(liveActivity(run([st("   ")]))?.label).toBe("Working…");
  });
  it("does not duplicate other indicators: thinking, running tool, streamed text", () => {
    expect(liveActivity(run([{ type: "thinking", active: true }]))).toEqual({ kind: "thinking", label: "Thinking…" });
    expect(liveActivity(run([st("Calling m..."), { type: "thinking", active: true }]))).toEqual({ kind: "thinking", label: "Calling m..." });
    expect(liveActivity(run([st("x"), { type: "tool_call", id: "t1", name: "read_file" }]))).toBeNull();
    expect(liveActivity(run([st("x"), { type: "delta", text: "Hi" }]))).toBeNull();
  });
  it("returns to the status once the tool finished", () => {
    const s = run([{ type: "tool_call", id: "t1", name: "read_file" }, st("Calling m..."), { type: "tool_result", id: "t1", status: "success" }]);
    expect(liveActivity(s)).toEqual({ kind: "status", label: "Calling m..." });
  });
  it("clears the status and the indicator on done, error and abort", () => {
    for (const end of [{ type: "done" }, { type: "error", text: "boom" }, { type: "aborted" }]) {
      const s = run([st("Calling m..."), end]);
      expect(s.status).toBe("");
      expect(liveActivity(s)).toBeNull();
    }
  });
  it("a late status after the turn ended does not bring the indicator back", () => {
    const s = run([{ type: "done" }, st("late")]);
    expect(liveActivity(s)).toBeNull();
  });
  it("a new turn starts without the previous turn's status", () => {
    expect(startTurn("next", 5).status).toBe("");
  });
});

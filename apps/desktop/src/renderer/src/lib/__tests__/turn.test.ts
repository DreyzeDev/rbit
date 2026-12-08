import { describe, expect, it } from "vitest";
import { elapsedSeconds, reduceTurn, removeApproval, startTurn, type TurnState } from "../turn";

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

import { describe, expect, it } from "vitest";
import type { TurnRequest } from "../../../../shared/core-types";
import type { CoreClient } from "../core";
import type { StreamHandler } from "../streamBus";
import { TurnStore } from "../turnStore";

function harness() {
  let handler: StreamHandler = () => {};
  const calls: string[] = [];
  const client = {
    startTurn: async (_b: TurnRequest, h: StreamHandler) => ((handler = h), () => calls.push("closed")),
    abortSession: async (id: string) => void calls.push(`abort:${id}`),
    answerApproval: async (id: string, ok: boolean, always: boolean) => void calls.push(`approve:${id}:${ok}:${always}`),
  } as unknown as CoreClient;
  const store = new TurnStore(() => 1000, (fn) => fn());
  const req: TurnRequest = { prompt: "do it", session_id: "s1", agent: "build" };
  return { store, client, calls, req, emit: (e: Record<string, unknown> | null, err?: string) => handler(e, err) };
}

describe("TurnStore", () => {
  it("runs a turn from start to done and keeps the request for retry", async () => {
    const { store, client, req, emit } = harness();
    await store.start("p", client, req);
    const key = TurnStore.key("p", "s1");
    expect(store.isRunning(key)).toBe(true);
    emit({ type: "delta", text: "Hi" });
    emit({ type: "done" });
    emit(null);
    expect(store.get(key)).toMatchObject({ phase: "done", text: "Hi", request: req });
    expect(store.getSnapshot()).toHaveLength(1);
  });
  it("runs one task per project: a second turn in the same project is refused, another project is fine", async () => {
    const { store, client, req } = harness();
    await store.start("p", client, req);
    await expect(store.start("p", client, req)).rejects.toThrow(/already running/);
    await expect(store.start("p", client, { ...req, session_id: "s2" })).rejects.toThrow(/Another task is already running in this project/);
    await store.start("other", client, { ...req, session_id: "s3" });
    expect(store.running().map((t) => t.projectId).sort()).toEqual(["other", "p"]);
  });
  it("stop calls the core's abort for that session", async () => {
    const { store, client, req, calls } = harness();
    await store.start("p", client, req);
    await store.stop(TurnStore.key("p", "s1"));
    expect(calls).toContain("abort:s1");
  });
  it("answers an approval via the core and removes it from the turn", async () => {
    const { store, client, req, calls, emit } = harness();
    await store.start("p", client, req);
    emit({ type: "tool_approval", id: "a1", tool: "bash", input: "ls", destructive: false });
    expect(store.get("p:s1")!.approvals).toHaveLength(1);
    await store.answer("p:s1", "a1", true, true);
    expect(calls).toContain("approve:a1:true:true");
    expect(store.get("p:s1")!.approvals).toHaveLength(0);
  });
  it("turns a stream that ends without `done` into a visible error", async () => {
    const { store, client, req, emit } = harness();
    await store.start("p", client, req);
    emit(null, "socket hang up");
    expect(store.get("p:s1")).toMatchObject({ phase: "error", error: "socket hang up" });
    expect(store.isRunning("p:s1")).toBe(false);
  });
  it("reports a failed start as an error instead of throwing", async () => {
    const { store, req } = harness();
    const bad = { startTurn: async () => { throw new Error("core is not running for this project"); } } as unknown as CoreClient;
    await store.start("p", bad, req);
    expect(store.get("p:s1")).toMatchObject({ phase: "error", error: "core is not running for this project" });
  });
  it("dismiss forgets a finished turn but never a running one", async () => {
    const { store, client, req, emit } = harness();
    await store.start("p", client, req);
    store.dismiss("p:s1");
    expect(store.get("p:s1")).toBeDefined();
    emit({ type: "done" });
    emit(null);
    store.dismiss("p:s1");
    expect(store.get("p:s1")).toBeUndefined();
    expect(store.getSnapshot()).toEqual([]);
  });
});

describe("TurnStore reliability (Phase 7)", () => {
  function twoStreams() {
    const handlers: StreamHandler[] = [];
    const closed: number[] = [];
    const client = {
      startTurn: async (_b: TurnRequest, h: StreamHandler) => { handlers.push(h); const i = handlers.length - 1; return () => closed.push(i); },
      abortSession: async () => undefined,
      answerApproval: async () => undefined,
    } as unknown as CoreClient;
    let t = 1000;
    const store = new TurnStore(() => t, (fn) => fn());
    return { store, client, handlers, closed, advance: (ms: number) => { t += ms; } };
  }
  const req: TurnRequest = { prompt: "go", session_id: "s1", agent: "build" };

  it("a delayed event of an earlier turn never changes the retried turn", async () => {
    const { store, client, handlers } = twoStreams();
    await store.start("p", client, req);
    handlers[0]({ type: "delta", text: "old answer" });
    handlers[0]({ type: "error", text: "boom" });
    handlers[0](null);
    await store.start("p", client, req); // Retry
    handlers[0]({ type: "delta", text: "LATE TAIL OF THE OLD STREAM" });
    handlers[0]({ type: "done" });
    handlers[0](null);
    expect(store.get("p:s1")).toMatchObject({ phase: "running", text: "" });
    handlers[1]({ type: "delta", text: "new answer" });
    expect(store.get("p:s1")!.text).toBe("new answer");
  });
  it("events after done or stop do not change the finished turn", async () => {
    const { store, client, handlers } = twoStreams();
    await store.start("p", client, req);
    handlers[0]({ type: "delta", text: "final" });
    handlers[0]({ type: "aborted" });
    handlers[0]({ type: "delta", text: "late delta" });
    handlers[0]({ type: "status", text: "late status" });
    handlers[0]({ type: "tool_approval", id: "x", tool: "bash", input: "rm", destructive: true });
    expect(store.get("p:s1")).toMatchObject({ phase: "aborted", text: "final", status: "", approvals: [] });
  });
  it("two sessions keep their own events", async () => {
    const { store, client, handlers } = twoStreams();
    await store.start("a", client, { ...req, session_id: "s1" });
    await store.start("b", client, { ...req, session_id: "s2" });
    handlers[0]({ type: "delta", text: "A" });
    handlers[1]({ type: "delta", text: "B" });
    handlers[1]({ type: "done" });
    expect(store.get("a:s1")).toMatchObject({ phase: "running", text: "A" });
    expect(store.get("b:s2")).toMatchObject({ phase: "done", text: "B" });
  });
  it("a silent stream ends in an error instead of loading forever, and is detached", async () => {
    const { store, client, handlers, closed, advance } = twoStreams();
    await store.start("p", client, req);
    handlers[0]({ type: "ping" });
    advance(30_000);
    expect(store.checkStalled(60_000)).toEqual([]);
    handlers[0]({ type: "ping" }); // a heartbeat resets the clock
    advance(59_000);
    expect(store.checkStalled(60_000)).toEqual([]);
    advance(2_000);
    expect(store.checkStalled(60_000)).toEqual(["p:s1"]);
    expect(store.get("p:s1")).toMatchObject({ phase: "error" });
    expect(store.get("p:s1")!.error).toMatch(/stopped responding/);
    expect(closed).toEqual([0]);
    expect(store.isRunning("p:s1")).toBe(false);
  });
  it("a turn that finished while its stream was still opening is not left attached", async () => {
    const closed: number[] = [];
    let handler: StreamHandler = () => {};
    const client = { startTurn: async (_b: TurnRequest, h: StreamHandler) => { handler = h; h({ type: "done" }); h(null); return () => closed.push(1); } } as unknown as CoreClient;
    const store = new TurnStore(() => 1, (fn) => fn());
    await store.start("p", client, req);
    expect(store.get("p:s1")!.phase).toBe("done");
    expect(closed).toEqual([1]);
    void handler;
  });
});

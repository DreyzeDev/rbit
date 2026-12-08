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

import { describe, expect, it } from "vitest";
import type { StreamEvent } from "../../../../shared/types";
import { StreamBus } from "../streamBus";

function fakeApi() {
  let cb: ((e: StreamEvent) => void) | null = null;
  const aborted: string[] = [];
  return {
    emit: (e: StreamEvent) => cb?.(e),
    aborted,
    api: {
      open: async () => "s1",
      abort: async (id: string) => void aborted.push(id),
      onEvent: (f: (e: StreamEvent) => void) => ((cb = f), () => (cb = null)),
    },
  };
}

describe("StreamBus", () => {
  it("replays events that arrived before open() resolved, in order", async () => {
    const { api, emit } = fakeApi();
    const bus = new StreamBus({ ...api, open: async () => { emit({ streamId: "s1", event: { type: "a" } }); emit({ streamId: "s1", event: { type: "b" } }); return "s1"; } });
    const got: unknown[] = [];
    await bus.open({ projectId: "p", method: "POST", path: "/v1/turns" }, (e) => got.push(e));
    emit({ streamId: "s1", event: { type: "c" } });
    emit({ streamId: "s1", event: null });
    expect(got).toEqual([{ type: "a" }, { type: "b" }, { type: "c" }, null]);
  });
  it("ignores other streams and stops delivering after the end", async () => {
    const { api, emit } = fakeApi();
    const bus = new StreamBus(api);
    const got: unknown[] = [];
    await bus.open({ projectId: "p", method: "POST", path: "/v1/turns" }, (e) => got.push(e));
    emit({ streamId: "other", event: { type: "x" } });
    emit({ streamId: "s1", event: null, error: "boom" });
    emit({ streamId: "s1", event: { type: "late" } });
    expect(got).toEqual([null]);
  });
  it("the closer detaches and aborts the client side", async () => {
    const { api, emit, aborted } = fakeApi();
    const bus = new StreamBus(api);
    const got: unknown[] = [];
    const close = await bus.open({ projectId: "p", method: "POST", path: "/v1/turns" }, (e) => got.push(e));
    close();
    emit({ streamId: "s1", event: { type: "x" } });
    expect(got).toEqual([]);
    expect(aborted).toEqual(["s1"]);
  });
});

describe("StreamBus buffering (Phase 7)", () => {
  it("does not keep events of streams nobody claims forever", async () => {
    let cb: (e: { streamId: string; event: Record<string, unknown> | null }) => void = () => {};
    const bus = new StreamBus({ open: async () => "x", abort: async () => undefined, onEvent: (f) => { cb = f as typeof cb; return () => undefined; } });
    await bus.open({ projectId: "p", method: "GET", path: "/v1/x" }, () => undefined);
    for (let i = 0; i < 200; i++) cb({ streamId: `ghost-${i}`, event: { type: "ping" } });
    for (let i = 0; i < 5000; i++) cb({ streamId: "ghost-199", event: { type: "ping" } });
    // internal bound: at most 50 unclaimed ids, 1000 events each
    const early = (bus as unknown as { early: Map<string, unknown[]> }).early;
    expect(early.size).toBeLessThanOrEqual(50);
    expect([...early.values()].every((l) => l.length <= 1000)).toBe(true);
  });
});

import { describe, expect, it, vi } from "vitest";
import { TerminalSession, decodeBase64, type TerminalApi, type TerminalSink } from "../terminalSession";
import type { StreamHandler } from "../streamBus";

const b64 = (s: string) => Buffer.from(s).toString("base64");
const text = (u: Uint8Array) => Buffer.from(u).toString("utf8");

function setup(opts: { failOpen?: number } = {}) {
  const handlers: StreamHandler[] = [];
  const froms: number[] = [];
  const closers = vi.fn();
  let failOpen = opts.failOpen ?? 0;
  const inputs: string[] = [];
  const api: TerminalApi = {
    streamTerminal: async (_id, from, h) => {
      if (failOpen-- > 0) throw new Error("core down");
      froms.push(from);
      handlers.push(h);
      return closers;
    },
    terminalInput: vi.fn(async (_id: string, d: string) => { inputs.push(d); }),
    terminalResize: vi.fn(async () => undefined),
  };
  const out: string[] = [];
  const sink: TerminalSink = { write: (b) => out.push(text(b)), exited: vi.fn(), lost: vi.fn() };
  const timers = { setTimeout: (fn: () => void) => { queueMicrotask(fn); return 0; }, clearTimeout: () => undefined };
  const session = new TerminalSession(api, "t1", sink, timers);
  return { session, api, sink, out, handlers, froms, closers, inputs };
}
const flush = () => new Promise((r) => setTimeout(r, 0));

describe("TerminalSession", () => {
  it("decodes base64 output (including multi-byte UTF-8 split by the transport) into bytes", () => {
    expect(Array.from(decodeBase64(b64("hi\r\n")))).toEqual([104, 105, 13, 10]);
    expect(text(decodeBase64(b64("привет")))).toBe("привет");
  });

  it("streams output to the sink and tracks the byte offset", async () => {
    const t = setup();
    await t.session.start();
    t.handlers[0]({ type: "output", offset: 4, data: b64("ab\r\n") }); 
    t.handlers[0]({ type: "output", offset: 7, data: b64("cd\n") });
    expect(t.out).toEqual(["ab\r\n", "cd\n"]);
    expect(t.session.offset).toBe(7);
    expect(t.froms).toEqual([0]);
  });

  it("ignores pings and unknown events", async () => {
    const t = setup();
    await t.session.start();
    t.handlers[0]({ type: "ping" });
    t.handlers[0]({ type: "future-thing" });
    expect(t.out).toEqual([]);
    expect(t.sink.exited).not.toHaveBeenCalled();
  });

  it("reports the exit code and does not reconnect after the shell ended", async () => {
    const t = setup();
    await t.session.start();
    t.handlers[0]({ type: "exit", code: 7 });
    t.handlers[0](null);
    await flush();
    expect(t.sink.exited).toHaveBeenCalledWith(7);
    expect(t.froms).toEqual([0]); // no second connection
  });

  it("reconnects from the last offset when the stream drops while the shell runs", async () => {
    const t = setup();
    await t.session.start();
    t.handlers[0]({ type: "output", offset: 5, data: b64("hello") });
    t.handlers[0](null, "socket hang up");
    await flush();
    expect(t.froms).toEqual([0, 5]); // nothing is replayed twice and nothing is lost
    t.handlers[1]({ type: "output", offset: 11, data: b64(" world") });
    expect(t.out.join("")).toBe("hello world");
  });

  it("gives up with an explanation after repeated failures", async () => {
    const t = setup({ failOpen: 99 });
    await t.session.start();
    await flush();
    await flush();
    expect(t.sink.lost).toHaveBeenCalledWith("core down");
  });

  it("dispose detaches the stream and stops reconnecting, the shell is left running", async () => {
    const t = setup();
    await t.session.start();
    t.session.dispose();
    expect(t.closers).toHaveBeenCalledTimes(1);
    t.handlers[0]({ type: "output", offset: 3, data: b64("zzz") });
    t.handlers[0](null);
    await flush();
    expect(t.out).toEqual([]);
    expect(t.froms).toEqual([0]);
    expect(t.api.terminalInput).not.toHaveBeenCalled(); // (no close request: the terminal lives on in the core)
  });

  it("sends keystrokes in order and coalesces typing made while a request is in flight", async () => {
    const t = setup();
    let release: () => void = () => undefined;
    (t.api.terminalInput as ReturnType<typeof vi.fn>).mockImplementationOnce(async (_id: string, d: string) => {
      t.inputs.push(d);
      await new Promise<void>((r) => { release = r; });
    });
    t.session.send("l");
    t.session.send("s");
    t.session.send("\r");
    release();
    await flush();
    await flush();
    expect(t.inputs).toEqual(["l", "s\r"]);
  });

  it("does not send after the shell exited and reports a failed send", async () => {
    const t = setup();
    await t.session.start();
    t.handlers[0]({ type: "exit", code: 0 });
    t.session.send("x");
    await flush();
    expect(t.api.terminalInput).not.toHaveBeenCalled();
    const u = setup();
    (u.api.terminalInput as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new Error("terminal not found"));
    u.session.send("x");
    await flush();
    expect(u.sink.lost).toHaveBeenCalledWith("terminal not found");
  });

  it("sends a resize only when the size changed", async () => {
    const t = setup();
    t.session.resize(100, 30);
    t.session.resize(100, 30);
    t.session.resize(120, 30);
    t.session.resize(1, 1);
    expect(t.api.terminalResize).toHaveBeenCalledTimes(2);
    expect(t.api.terminalResize).toHaveBeenLastCalledWith("t1", 120, 30);
  });
});

describe("TerminalSession after the core restarted (Phase 7)", () => {
  it("does not keep reconnecting to a terminal the core no longer has, and says why", async () => {
    const t = setup();
    await t.session.start();
    t.handlers[0](null, '{"error":"terminal not found"}');
    await flush();
    expect(t.sink.lost).toHaveBeenCalledTimes(1);
    expect(vi.mocked(t.sink.lost).mock.calls[0][0]).toMatch(/no longer exists/);
    expect(t.handlers).toHaveLength(1); // no second connection attempt
  });
  it("input to a vanished terminal is reported once and later input is not sent", async () => {
    const t = setup();
    await t.session.start();
    vi.mocked(t.api.terminalInput).mockRejectedValueOnce(new Error("HTTP 404"));
    t.session.send("ls\n");
    await flush();
    await flush();
    expect(t.sink.lost).toHaveBeenCalledWith("HTTP 404");
    t.session.send("more");
    await flush();
    expect(t.api.terminalInput).toHaveBeenCalledTimes(1);
  });
});

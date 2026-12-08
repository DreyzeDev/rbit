import { describe, expect, it } from "vitest";
import { NdjsonParser } from "../ndjson";

describe("NdjsonParser", () => {
  it("handles events split across chunks and CRLF", () => {
    const p = new NdjsonParser();
    expect(p.push('{"type":"del')).toEqual([]);
    expect(p.push('ta","text":"a"}\r\n{"type":"done"}\n')).toEqual([{ type: "delta", text: "a" }, { type: "done" }]);
  });
  it("skips malformed lines without breaking the stream", () => {
    const p = new NdjsonParser();
    expect(p.push('oops\n{"type":"ping"}\n')).toEqual([{ type: "ping" }]);
  });
  it("flushes a final line without newline", () => {
    const p = new NdjsonParser();
    p.push('{"type":"done"}');
    expect(p.flush()).toEqual([{ type: "done" }]);
  });
});

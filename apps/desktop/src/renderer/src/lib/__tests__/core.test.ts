import { describe, expect, it } from "vitest";
import type { ApiRequest } from "../../../../shared/types";
import { CoreError, createCoreClient } from "../core";
import { formatTokens, relativeTime } from "../format";

function fake(status: number, body: unknown) {
  const calls: ApiRequest[] = [];
  const client = createCoreClient("p1", async (r) => { calls.push(r); return { status, body }; });
  return { client, calls };
}

describe("core client", () => {
  it("builds list queries with search and archive flags", async () => {
    const { client, calls } = fake(200, { sessions: [] });
    await client.listSessions();
    await client.listSessions({ q: " a&b ", archived: true });
    expect(calls[0].path).toBe("/v1/sessions");
    expect(calls[1].path).toBe("/v1/sessions?q=a%26b&archived=1");
  });
  it("encodes ids and sends the right verbs and bodies", async () => {
    const { client, calls } = fake(200, { ok: true });
    await client.renameSession("a/b", "T");
    await client.archiveSession("x", true);
    await client.deleteSession("x");
    expect(calls.map((c) => [c.method, c.path, c.body])).toEqual([
      ["POST", "/v1/sessions/a%2Fb/rename", { title: "T" }],
      ["POST", "/v1/sessions/x/archive", { archived: true }],
      ["DELETE", "/v1/sessions/x", undefined],
    ]);
  });
  it("turns HTTP errors into CoreError with the core's message", async () => {
    const { client } = fake(404, { error: "session not found" });
    await expect(client.getSession("zz")).rejects.toMatchObject({ message: "session not found", status: 404 });
    await expect(client.getSession("zz")).rejects.toBeInstanceOf(CoreError);
  });
});

describe("format", () => {
  const now = Date.parse("2026-12-08T12:00:00");
  it("labels relative time", () => {
    expect(relativeTime("2026-12-08T11:59:50", now)).toBe("just now");
    expect(relativeTime("2026-12-08 11:30", now)).toBe("30 min ago");
    expect(relativeTime("2026-12-08T09:00:00", now)).toBe("3 h ago");
    expect(relativeTime("2026-12-05T12:00:00", now)).toBe("3 d ago");
    expect(relativeTime("garbage", now)).toBe("garbage");
  });
  it("formats token counts", () => {
    expect(formatTokens(950)).toBe("950");
    expect(formatTokens(1500)).toBe("1.5k");
    expect(formatTokens(25000)).toBe("25k");
  });
});

describe("core client: agent turns", () => {
  it("aborts a session and answers approvals through the real endpoints", async () => {
    const calls: ApiRequest[] = [];
    const client = createCoreClient("p1", async (r) => { calls.push(r); return { status: 200, body: { ok: true } }; });
    await client.abortSession("s 1");
    await client.answerApproval("a1", true, true);
    await client.answerApproval("a2", false);
    expect(calls.map((c) => [c.method, c.path, c.body])).toEqual([
      ["POST", "/v1/sessions/s%201/abort", {}],
      ["POST", "/v1/approvals", { id: "a1", approved: true, always: true }],
      ["POST", "/v1/approvals", { id: "a2", approved: false, always: false }],
    ]);
  });
  it("starts turns as POST /v1/turns on the project's stream", async () => {
    const seen: ApiRequest[] = [];
    const client = createCoreClient("p1", async () => ({ status: 200, body: {} }), async (req) => { seen.push(req); return () => {}; });
    await client.startTurn({ prompt: "hi", session_id: "s", agent: "plan", attachments: ["a.py"] }, () => {});
    expect(seen[0]).toMatchObject({ projectId: "p1", method: "POST", path: "/v1/turns", body: { prompt: "hi", session_id: "s", agent: "plan", attachments: ["a.py"] } });
  });
});

import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, describe, expect, it } from "vitest";
import type { Project } from "../../shared/types";
import { probeCore, SidecarManager } from "../sidecar";

// Runs against the real RBit core; skipped where Python/rbit is not installed.
const core = probeCore();

describe.skipIf(!core.ok)("SidecarManager with the real RBit core", () => {
  const dir = mkdtempSync(join(tmpdir(), "rbit-it-"));
  const project: Project = { id: "p1", path: dir, name: "it", pinned: false, lastOpened: 0 };
  const mgr = new SidecarManager((id) => (id === "p1" ? project : undefined));
  afterAll(() => mgr.stopAll());

  it("starts, answers authenticated API calls and stops", async () => {
    const st = await mgr.start("p1");
    expect(st.state).toBe("ready");
    const res = await mgr.api({ projectId: "p1", method: "GET", path: "/v1/status" });
    expect(res.status).toBe(200);
    const sessions = await mgr.api({ projectId: "p1", method: "GET", path: "/v1/sessions" });
    expect(sessions.status).toBe(200);
    expect(() => mgr.api({ projectId: "p1", method: "GET", path: "/etc/passwd" })).toThrow();
    mgr.stop("p1");
    expect(mgr.status("p1").state).toBe("stopped");
  }, 60000);

  it("streams turn events and reports a missing prompt as an error", async () => {
    await mgr.start("p1");
    const events: (Record<string, unknown> | null)[] = [];
    let err: string | undefined;
    await new Promise<void>((resolve) => {
      mgr.openStream("s1", { projectId: "p1", method: "POST", path: "/v1/turns", body: {} }, (e, er) => {
        events.push(e);
        err = er;
        if (e === null) resolve();
      });
    });
    expect(err).toContain("prompt is required");
  }, 60000);
});

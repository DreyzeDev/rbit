import { describe, expect, it } from "vitest";
import type { SandboxReport } from "@shared/core-types";
import { sandboxNotices } from "../sandboxText";

const report = (over: Partial<SandboxReport>): SandboxReport => ({
  platform: "linux", mode: "auto", backend: "bwrap", confined: true, state: "sandboxed", label: "Sandboxed (bwrap)", network: false, detail: "", ...over,
});

describe("sandboxNotices", () => {
  it("says nothing when the saved mode is what the core runs and a backend exists", () => {
    expect(sandboxNotices({ saved: "auto", source: "settings", report: report({}) })).toEqual([]);
  });
  it("explains that a changed choice applies at the next core start", () => {
    const n = sandboxNotices({ saved: "strict", source: "settings", report: report({ mode: "auto" }) });
    expect(n.map((x) => x.text).join(" ")).toMatch(/next time a project's core starts/);
  });
  it("warns that strict without a backend refuses the shell", () => {
    const n = sandboxNotices({ saved: "strict", source: "settings", report: report({ mode: "strict", backend: null, confined: false, state: "blocked" }) });
    expect(n.some((x) => x.tone === "danger")).toBe(true);
  });
  it("warns about off, and tells when the environment overrides the saved choice", () => {
    expect(sandboxNotices({ saved: "off", source: "settings", report: report({ mode: "off" }) }).some((x) => x.tone === "warn")).toBe(true);
    expect(sandboxNotices({ saved: "off", source: "environment", report: null })[0].text).toMatch(/RBIT_SHELL_SANDBOX/);
  });
});

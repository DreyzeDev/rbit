import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { bundledCoreDir } from "../sidecar";

const proc = process as unknown as { resourcesPath?: string };
const original = proc.resourcesPath;
afterEach(() => {
  proc.resourcesPath = original;
});

describe("bundledCoreDir", () => {
  it("is empty when running from source (Electron sets resourcesPath only in the real runtime)", () => {
    proc.resourcesPath = undefined;
    expect(bundledCoreDir()).toBe("");
  });

  it("is empty when the resources folder has no bundled core", () => {
    proc.resourcesPath = mkdtempSync(join(tmpdir(), "res-"));
    expect(bundledCoreDir()).toBe("");
  });

  it("names resources/core only when it really holds the rbit package", () => {
    const res = mkdtempSync(join(tmpdir(), "res-"));
    mkdirSync(join(res, "core", "rbit"), { recursive: true });
    proc.resourcesPath = res;
    expect(bundledCoreDir()).toBe("");
    writeFileSync(join(res, "core", "rbit", "__init__.py"), "");
    expect(bundledCoreDir()).toBe(join(res, "core"));
  });
});

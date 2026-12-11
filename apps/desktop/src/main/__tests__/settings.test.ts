import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { readSettings, resolveShellSandbox, writeSettings } from "../settings";

const file = () => join(mkdtempSync(join(tmpdir(), "set-")), "nested", "settings.json");

describe("settings file", () => {
  it("is empty when missing or damaged, never an error", () => {
    expect(readSettings(file())).toEqual({});
    const f = file();
    writeSettings(f, { theme: "dark" });
    writeFileSync(f, "{not json");
    expect(readSettings(f)).toEqual({});
  });

  it("saving one setting keeps the other (theme and sandbox mode do not erase each other)", () => {
    const f = file();
    writeSettings(f, { theme: "dark" });
    writeSettings(f, { shellSandbox: "strict" });
    expect(readSettings(f)).toEqual({ theme: "dark", shellSandbox: "strict" });
    writeSettings(f, { theme: "light" });
    expect(readSettings(f)).toEqual({ theme: "light", shellSandbox: "strict" });
  });

  it("drops values it does not know instead of passing them on", () => {
    const f = file();
    writeSettings(f, { theme: "dark" });
    writeFileSync(f, JSON.stringify({ theme: "neon", shellSandbox: "yolo", extra: 1 }));
    expect(readSettings(f)).toEqual({});
    expect(JSON.parse(readFileSync(f, "utf8")).extra).toBe(1); // reading never rewrites the file
  });
});

describe("resolveShellSandbox", () => {
  it("prefers a valid environment value, then the saved one, then auto", () => {
    expect(resolveShellSandbox("strict", "off")).toEqual({ mode: "strict", source: "environment" });
    expect(resolveShellSandbox(undefined, "off")).toEqual({ mode: "off", source: "settings" });
    expect(resolveShellSandbox(undefined, undefined)).toEqual({ mode: "auto", source: "default" });
  });
  it("ignores a malformed environment value rather than starting cores with it", () => {
    expect(resolveShellSandbox("maybe", "strict")).toEqual({ mode: "strict", source: "settings" });
    expect(resolveShellSandbox("", undefined)).toEqual({ mode: "auto", source: "default" });
  });
});

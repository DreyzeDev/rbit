import { mkdirSync, mkdtempSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { relativeInside } from "../paths";

describe("relativeInside", () => {
  const base = mkdtempSync(join(tmpdir(), "rbit-paths-"));
  const root = join(base, "proj");
  const outside = join(base, "outside.txt");
  mkdirSync(join(root, "src"), { recursive: true });
  writeFileSync(join(root, "src", "a.ts"), "x");
  writeFileSync(outside, "secret");
  symlinkSync(outside, join(root, "link.txt"));

  it("returns a forward-slash relative path for files inside", () => {
    expect(relativeInside(root, join(root, "src", "a.ts"))).toBe("src/a.ts");
  });
  it("rejects files outside, the root itself, missing files and symlinks that escape", () => {
    expect(relativeInside(root, outside)).toBeNull();
    expect(relativeInside(root, root)).toBeNull();
    expect(relativeInside(root, join(root, "nope.ts"))).toBeNull();
    expect(relativeInside(root, join(root, "link.txt"))).toBeNull();
  });
  it("rejects a sibling folder whose name starts with the root's name", () => {
    mkdirSync(join(base, "proj-evil"));
    writeFileSync(join(base, "proj-evil", "x"), "1");
    expect(relativeInside(root, join(base, "proj-evil", "x"))).toBeNull();
  });
});

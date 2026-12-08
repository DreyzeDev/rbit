import { mkdtempSync, readFileSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { ProjectStore } from "../projects";

function setup() {
  const root = mkdtempSync(join(tmpdir(), "rbit-proj-"));
  const dir = join(root, "my-app");
  mkdirSync(dir);
  return { root, dir, file: join(root, "state", "projects.json") };
}

describe("ProjectStore", () => {
  it("adds a project once and persists it", () => {
    const { dir, file } = setup();
    const s = new ProjectStore(file);
    const a = s.add(dir);
    const b = s.add(dir);
    expect(b.id).toBe(a.id);
    expect(new ProjectStore(file).list()).toHaveLength(1);
    expect(a.name).toBe("my-app");
  });
  it("sorts pinned first and never deletes files on remove", () => {
    const { root, dir, file } = setup();
    const other = join(root, "other");
    mkdirSync(other);
    const s = new ProjectStore(file);
    const a = s.add(dir);
    s.add(other);
    s.setPinned(a.id, true);
    expect(s.list()[0].id).toBe(a.id);
    s.remove(a.id);
    expect(s.list()).toHaveLength(1);
    expect(existsSync(dir)).toBe(true);
  });
  it("rejects a file path and survives a corrupt state file", () => {
    const { root, file } = setup();
    mkdirSync(join(root, "state"));
    writeFileSync(file, "{not json");
    const s = new ProjectStore(file);
    expect(s.list()).toEqual([]);
    const f = join(root, "a.txt");
    writeFileSync(f, "x");
    expect(() => s.add(f)).toThrow();
    s.add(root);
    expect(JSON.parse(readFileSync(file, "utf8"))).toHaveLength(1);
  });
});

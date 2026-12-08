import { describe, expect, it, vi } from "vitest";
import type { GitFile, TreeEntry } from "@shared/core-types";
import { TreeStore, decorations, kindLetter, type TreeApi } from "../fileTree";
import { baseName, joinPath, languageForPath, parentDir } from "../languages";

const e = (path: string, type: "file" | "dir" = "file", extra: Partial<TreeEntry> = {}): TreeEntry => ({
  name: baseName(path), path, type, symlink: false, outside: false, protected: false, heavy: false, size: 1, mtime: 0, ...extra,
});

function api(dirs: Record<string, TreeEntry[] | Error>) {
  return {
    listDir: vi.fn(async (p: string) => {
      const d = dirs[p];
      if (d instanceof Error) throw d;
      if (!d) throw new Error("not found");
      return { path: p, entries: d, truncated: false };
    }),
  } satisfies TreeApi;
}

describe("TreeStore", () => {
  it("shows the root, loads a folder only when it is expanded, and collapses it again", async () => {
    const a = api({ "": [e("src", "dir"), e("a.txt")], src: [e("src/x.ts")] });
    const t = new TreeStore(a);
    await t.init();
    expect(t.rows().map((r) => r.kind === "entry" && r.entry.path)).toEqual(["src", "a.txt"]);
    expect(a.listDir).toHaveBeenCalledTimes(1);
    await t.toggle("src");
    expect(t.rows().map((r) => r.kind === "entry" && `${r.depth}:${r.entry.path}`)).toEqual(["0:src", "1:src/x.ts", "0:a.txt"]);
    await t.toggle("src");
    expect(t.rows()).toHaveLength(2);
    await t.toggle("src"); // expanding again does not hit the core again
    expect(a.listDir).toHaveBeenCalledTimes(2);
  });

  it("an unreadable folder shows the reason in place instead of breaking the tree", async () => {
    const a = api({ "": [e("locked", "dir")], locked: new Error("permission denied") });
    const t = new TreeStore(a);
    await t.init();
    await t.toggle("locked");
    const rows = t.rows();
    expect(rows[1]).toMatchObject({ kind: "note", tone: "error", text: "permission denied", depth: 1 });
    a.listDir.mockImplementation(async () => ({ path: "locked", entries: [e("locked/f.txt")], truncated: false }));
    await t.toggle("locked"); await t.toggle("locked"); // collapse + expand retries a failed folder
    expect(t.rows().some((r) => r.kind === "entry" && r.entry.path === "locked/f.txt")).toBe(true);
  });

  it("empty and truncated folders say so", async () => {
    const a = api({ "": [e("empty", "dir")], empty: [] });
    a.listDir.mockImplementationOnce(async () => ({ path: "", entries: [e("empty", "dir")], truncated: true }));
    const t = new TreeStore(a);
    await t.init();
    await t.toggle("empty");
    const texts = t.rows().filter((r) => r.kind === "note").map((r) => r.kind === "note" && r.text);
    expect(texts).toContain("Empty folder");
    expect(texts).toContain("More entries than can be shown");
  });

  it("refresh picks up files created outside, keeps what is expanded, and forgets deleted folders", async () => {
    const dirs: Record<string, TreeEntry[] | Error> = { "": [e("src", "dir"), e("gone", "dir")], src: [e("src/a.ts")], gone: [e("gone/f")] };
    const t = new TreeStore(api(dirs));
    await t.init(); await t.toggle("src"); await t.toggle("gone");
    dirs.src = [e("src/a.ts"), e("src/new.ts")];
    dirs[""] = [e("src", "dir")];
    delete dirs.gone;
    await t.refresh();
    const paths = t.rows().filter((r) => r.kind === "entry").map((r) => r.kind === "entry" && r.entry.path);
    expect(paths).toEqual(["src", "src/a.ts", "src/new.ts"]);
    expect(t.getSnapshot().expanded).not.toContain("gone");
  });

  it("reveal expands every folder on the way to a file", async () => {
    const t = new TreeStore(api({ "": [e("a", "dir")], a: [e("a/b", "dir")], "a/b": [e("a/b/c.ts")] }));
    await t.init();
    await t.reveal("a/b/c.ts");
    expect(t.rows().some((r) => r.kind === "entry" && r.entry.path === "a/b/c.ts")).toBe(true);
  });

  it("protected files and links out of the project are carried through for the UI to refuse", async () => {
    const t = new TreeStore(api({ "": [e(".env", "file", { protected: true }), e("link", "file", { outside: true, symlink: true })] }));
    await t.init();
    const rows = t.rows().filter((r) => r.kind === "entry");
    expect(rows.map((r) => r.kind === "entry" && [r.entry.protected, r.entry.outside])).toEqual([[true, false], [false, true]]);
  });
});

describe("explorer decorations", () => {
  const f = (path: string, extra: Partial<GitFile> = {}): GitFile => ({
    path, orig_path: "", index: "", worktree: "M", staged: false, unstaged: true, untracked: false, conflict: false, kind: "modified", protected: false, ...extra,
  });
  it("marks modified files and every folder above them", () => {
    const d = decorations([f("src/lib/a.ts"), f("top.md")]);
    expect([...d.dirs].sort()).toEqual(["src", "src/lib"]);
    expect(d.file.get("top.md")?.kind).toBe("modified");
  });
  it("uses one letter per kind", () => {
    expect(kindLetter(f("a", { kind: "modified" }))).toBe("M");
    expect(kindLetter(f("a", { kind: "untracked", untracked: true }))).toBe("U");
    expect(kindLetter(f("a", { kind: "deleted" }))).toBe("D");
    expect(kindLetter(f("a", { conflict: true, kind: "conflict" }))).toBe("!");
  });
});

describe("languages and paths", () => {
  it("detects the language from the extension or well-known names", () => {
    const cases: Record<string, string> = {
      "a.py": "python", "src/App.tsx": "typescript", "x.js": "javascript", "pkg/main.go": "go", "a.rs": "rust", "README.md": "markdown",
      "Dockerfile": "dockerfile", "conf.YAML": "yaml", "style.scss": "scss", "run.sh": "shell", "no-extension": "plaintext", ".gitignore": "plaintext", "a.unknownext": "plaintext", "data.json": "json",
    };
    for (const [path, lang] of Object.entries(cases)) expect(languageForPath(path), path).toBe(lang);
  });
  it("path helpers", () => {
    expect(baseName("a/b/c.ts")).toBe("c.ts");
    expect(parentDir("a/b/c.ts")).toBe("a/b");
    expect(parentDir("c.ts")).toBe("");
    expect(joinPath("", "x")).toBe("x");
    expect(joinPath("a", "x")).toBe("a/x");
  });
});

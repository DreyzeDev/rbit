import { describe, expect, it, vi } from "vitest";
import { CoreError } from "../core";
import { EditorStore, isDirty, type EditorApi } from "../editorStore";
import type { FileContent } from "@shared/core-types";

function file(path: string, content: string, sha = "s1", extra: Partial<FileContent> = {}): FileContent {
  return { path, size: content.length, sha, mtime: 0, binary: false, editable: true, content, ...extra };
}

function fakeApi(files: Record<string, FileContent | null>) {
  const api = {
    readFile: vi.fn(async (p: string) => {
      const f = files[p];
      if (!f) throw new CoreError("not found", 404, "not_found");
      return f;
    }),
    saveFile: vi.fn(async (p: string, content: string, base: string | null) => {
      const f = files[p];
      if (!f || f.sha !== base) throw new CoreError("the file changed on disk since you opened it", 409, "conflict", { current_sha: f?.sha ?? null });
      const sha = `s${Number(f.sha.slice(1)) + 1}`;
      files[p] = { ...f, content, sha };
      return { path: p, sha, size: content.length, created: false };
    }),
    statFiles: vi.fn(async (paths: string[]) => ({
      files: Object.fromEntries(paths.map((p) => [p, files[p] ? { exists: true, sha: files[p]!.sha } : { exists: false }])),
    })),
  } satisfies EditorApi;
  return { api, files };
}

describe("EditorStore", () => {
  it("opens a real file into a tab, activates an already open one and does not read it twice", async () => {
    const { api } = fakeApi({ "a.txt": file("a.txt", "hello") });
    const s = new EditorStore(api);
    const p = s.open("a.txt");
    expect(s.tab("a.txt")?.status).toBe("loading");
    await p;
    expect(s.tab("a.txt")).toMatchObject({ status: "ready", saved: "hello", draft: "hello", sha: "s1", editable: true });
    await s.open("b.txt").catch(() => undefined);
    await s.open("a.txt");
    expect(s.getSnapshot().active).toBe("a.txt");
    expect(api.readFile.mock.calls.filter((c) => c[0] === "a.txt")).toHaveLength(1);
  });

  it("shows an error state instead of a tab full of nothing when the file cannot be opened", async () => {
    const { api } = fakeApi({});
    const s = new EditorStore(api);
    await s.open("missing.txt");
    expect(s.tab("missing.txt")).toMatchObject({ status: "error", error: "not found" });
  });

  it("read-only files (binary, invalid text) never become dirty and cannot be saved", async () => {
    const { api } = fakeApi({ "b.bin": file("b.bin", "", "s1", { editable: false, binary: true, reason: "binary file" }) });
    const s = new EditorStore(api);
    await s.open("b.bin");
    s.setDraft("b.bin", "typed");
    expect(s.tab("b.bin")).toMatchObject({ editable: false, readOnlyReason: "binary file", draft: "" });
    expect(await s.save("b.bin")).toBe(false);
    expect(api.saveFile).not.toHaveBeenCalled();
  });

  it("dirty state is a fact: edits make it dirty, reverting the text makes it clean again", async () => {
    const { api } = fakeApi({ "a.txt": file("a.txt", "hello") });
    const s = new EditorStore(api);
    await s.open("a.txt");
    expect(isDirty(s.tab("a.txt")!)).toBe(false);
    s.setDraft("a.txt", "hello!");
    expect(s.dirtyPaths()).toEqual(["a.txt"]);
    s.setDraft("a.txt", "hello");
    expect(s.dirtyPaths()).toEqual([]);
  });

  it("saving writes the draft with the version it was based on and clears the dirty flag", async () => {
    const { api, files } = fakeApi({ "a.txt": file("a.txt", "hello") });
    const s = new EditorStore(api);
    await s.open("a.txt");
    s.setDraft("a.txt", "hello world");
    expect(await s.save("a.txt")).toBe(true);
    expect(api.saveFile).toHaveBeenCalledWith("a.txt", "hello world", "s1");
    expect(files["a.txt"]!.content).toBe("hello world");
    expect(s.tab("a.txt")).toMatchObject({ saved: "hello world", sha: "s2", saving: false });
    expect(s.dirtyPaths()).toEqual([]);
    expect(await s.save("a.txt")).toBe(false); // nothing to save: no request
    expect(api.saveFile).toHaveBeenCalledTimes(1);
  });

  it("text typed while a save is in flight stays dirty", async () => {
    const { api } = fakeApi({ "a.txt": file("a.txt", "a") });
    let release: () => void = () => undefined;
    const original = api.saveFile.getMockImplementation()!;
    api.saveFile.mockImplementationOnce(async (...args: Parameters<EditorApi["saveFile"]>) => {
      await new Promise<void>((r) => { release = r; });
      return original(args[0], args[1], args[2]);
    });
    const s = new EditorStore(api);
    await s.open("a.txt");
    s.setDraft("a.txt", "ab");
    const saving = s.save("a.txt");
    s.setDraft("a.txt", "abc");
    release();
    await saving;
    expect(s.tab("a.txt")).toMatchObject({ saved: "ab", draft: "abc" });
    expect(s.dirtyPaths()).toEqual(["a.txt"]);
  });

  it("a conflicting save keeps the user's text, flags the conflict and writes nothing", async () => {
    const { api, files } = fakeApi({ "a.txt": file("a.txt", "mine-base") });
    const s = new EditorStore(api);
    await s.open("a.txt");
    s.setDraft("a.txt", "my edit");
    files["a.txt"] = file("a.txt", "agent edit", "s7"); // the agent changed it meanwhile
    expect(await s.save("a.txt")).toBe(false);
    expect(s.tab("a.txt")).toMatchObject({ conflict: true, draft: "my edit" });
    expect(files["a.txt"]!.content).toBe("agent edit");
    expect(s.dirtyPaths()).toEqual(["a.txt"]);
  });

  it("conflict resolution: overwrite is explicit and only possible after a conflict; reload discards the edit", async () => {
    const { api, files } = fakeApi({ "a.txt": file("a.txt", "base") });
    const s = new EditorStore(api);
    await s.open("a.txt");
    s.setDraft("a.txt", "mine");
    expect(await s.overwrite("a.txt")).toBe(false); // no conflict: not a way to bypass the version check
    files["a.txt"] = file("a.txt", "theirs", "s9");
    await s.save("a.txt");
    expect(await s.overwrite("a.txt")).toBe(true);
    expect(files["a.txt"]!.content).toBe("mine");
    expect(s.tab("a.txt")).toMatchObject({ conflict: false, saved: "mine" });

    s.setDraft("a.txt", "again");
    files["a.txt"] = file("a.txt", "theirs again", "s40");
    await s.save("a.txt");
    await s.reload("a.txt");
    expect(s.tab("a.txt")).toMatchObject({ draft: "theirs again", saved: "theirs again", conflict: false });
  });

  it("closing a tab with unsaved edits asks first; a clean tab closes and focus moves to a neighbour", async () => {
    const { api } = fakeApi({ "a.txt": file("a.txt", "a"), "b.txt": file("b.txt", "b"), "c.txt": file("c.txt", "c") });
    const s = new EditorStore(api);
    await s.open("a.txt"); await s.open("b.txt"); await s.open("c.txt");
    s.setDraft("b.txt", "b!");
    expect(s.close("b.txt")).toBe("needs-confirm");
    expect(s.tab("b.txt")).toBeDefined();
    s.forceClose("b.txt");
    expect(s.tab("b.txt")).toBeUndefined();
    s.activate("a.txt");
    expect(s.close("a.txt")).toBe("closed");
    expect(s.getSnapshot().active).toBe("c.txt");
  });

  it("save all saves every dirty tab and reports failures", async () => {
    const { api, files } = fakeApi({ "a.txt": file("a.txt", "a"), "b.txt": file("b.txt", "b") });
    const s = new EditorStore(api);
    await s.open("a.txt"); await s.open("b.txt");
    s.setDraft("a.txt", "A"); s.setDraft("b.txt", "B");
    files["b.txt"] = file("b.txt", "other", "s5");
    expect(await s.saveAll()).toEqual({ saved: ["a.txt"], failed: ["b.txt"] });
  });

  it("an external change reloads a clean tab silently but only flags a tab with unsaved edits", async () => {
    const { api, files } = fakeApi({ "clean.txt": file("clean.txt", "c"), "dirty.txt": file("dirty.txt", "d") });
    const s = new EditorStore(api);
    await s.open("clean.txt"); await s.open("dirty.txt");
    s.setDraft("dirty.txt", "d + my work");
    files["clean.txt"] = file("clean.txt", "c by agent", "s2");
    files["dirty.txt"] = file("dirty.txt", "d by agent", "s2");
    expect((await s.syncExternal()).sort()).toEqual(["clean.txt", "dirty.txt"]);
    expect(s.tab("clean.txt")).toMatchObject({ draft: "c by agent", sha: "s2", external: null });
    expect(s.tab("dirty.txt")).toMatchObject({ draft: "d + my work", external: "changed" });
    expect(await s.syncExternal()).toEqual([]); // nothing new: no churn
  });

  it("our own save is not mistaken for an external change", async () => {
    const { api } = fakeApi({ "a.txt": file("a.txt", "a") });
    const s = new EditorStore(api);
    await s.open("a.txt");
    s.setDraft("a.txt", "b");
    await s.save("a.txt");
    expect(await s.syncExternal()).toEqual([]);
    expect(s.tab("a.txt")?.external).toBeNull();
  });

  it("a deleted file keeps the tab and the user's text, and notices when it comes back", async () => {
    const { api, files } = fakeApi({ "a.txt": file("a.txt", "a") });
    const s = new EditorStore(api);
    await s.open("a.txt");
    s.setDraft("a.txt", "precious unsaved work");
    const saved = files["a.txt"];
    files["a.txt"] = null;
    await s.syncExternal();
    expect(s.tab("a.txt")).toMatchObject({ external: "deleted", draft: "precious unsaved work" });
    files["a.txt"] = saved;
    await s.syncExternal();
    expect(s.tab("a.txt")?.external).toBeNull();
  });

  it("explorer renames move tabs (also inside renamed folders); deletes mark them instead of dropping the text", async () => {
    const { api } = fakeApi({ "src/a.ts": file("src/a.ts", "a"), "src/lib/b.ts": file("src/lib/b.ts", "b"), "z.ts": file("z.ts", "z") });
    const s = new EditorStore(api);
    await s.open("src/a.ts"); await s.open("src/lib/b.ts"); await s.open("z.ts");
    s.renamed("src", "app");
    expect(s.getSnapshot().tabs.map((t) => t.path)).toEqual(["app/a.ts", "app/lib/b.ts", "z.ts"]);
    s.removed("app");
    expect(s.tab("app/a.ts")?.external).toBe("deleted");
    expect(s.tab("app/lib/b.ts")?.external).toBe("deleted");
    expect(s.tab("z.ts")?.external).toBeNull();
  });

  it("a failed save (permission, disk) is shown on the tab and the text stays dirty", async () => {
    const { api } = fakeApi({ "a.txt": file("a.txt", "a") });
    api.saveFile.mockRejectedValueOnce(new CoreError("permission denied", 403, "permission"));
    const s = new EditorStore(api);
    await s.open("a.txt");
    s.setDraft("a.txt", "b");
    expect(await s.save("a.txt")).toBe(false);
    expect(s.tab("a.txt")).toMatchObject({ saveError: "permission denied", conflict: false, saving: false });
    expect(s.dirtyPaths()).toEqual(["a.txt"]);
  });
});

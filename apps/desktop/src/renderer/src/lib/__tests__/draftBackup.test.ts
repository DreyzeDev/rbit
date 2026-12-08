import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EditorStore, type EditorApi } from "../editorStore";
import { LocalDraftBackup } from "../draftBackup";

function kv() {
  const m = new Map<string, string>();
  return { m, getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k) };
}
function api(file: { content: string; sha: string }): EditorApi {
  return {
    readFile: async (path) => ({ path, size: file.content.length, sha: file.sha, mtime: 0, binary: false, editable: true, content: file.content }),
    saveFile: async (_p, content) => { file.content = content; file.sha = `sha-${content.length}`; return { path: "a.txt", sha: file.sha, size: content.length, mtime: 0 } as never; },
    statFiles: async () => ({ files: {} }),
  };
}

describe("editor draft persistence", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("unsaved text survives a crash: the next run brings it back as unsaved edits, and nothing is written to the file", async () => {
    const storage = kv();
    const file = { content: "one\n", sha: "s1" };
    const first = new EditorStore(api(file), new LocalDraftBackup("proj", storage));
    await first.open("a.txt");
    first.setDraft("a.txt", "one\ntwo (typed, never saved)\n");
    vi.advanceTimersByTime(1000); // the app dies here
    const second = new EditorStore(api(file), new LocalDraftBackup("proj", storage));
    await second.open("a.txt");
    const t = second.tab("a.txt")!;
    expect(t.draft).toBe("one\ntwo (typed, never saved)\n");
    expect(t.restored).toBe("applied");
    expect(t.saved).toBe("one\n");
    expect(file.content).toBe("one\n"); // restoring never saves
    expect(second.dirtyPaths()).toEqual(["a.txt"]);
  });
  it("if the file changed meanwhile the old text is offered, not applied over the new file", async () => {
    const storage = kv();
    const file = { content: "one\n", sha: "s1" };
    const first = new EditorStore(api(file), new LocalDraftBackup("proj", storage));
    await first.open("a.txt");
    first.setDraft("a.txt", "mine\n");
    vi.advanceTimersByTime(1000);
    file.content = "changed outside\n";
    file.sha = "s2";
    const second = new EditorStore(api(file), new LocalDraftBackup("proj", storage));
    await second.open("a.txt");
    expect(second.tab("a.txt")).toMatchObject({ draft: "changed outside\n", restored: "stale" });
    second.applyBackup("a.txt");
    expect(second.tab("a.txt")).toMatchObject({ draft: "mine\n", restored: "applied" });
  });
  it("saving, discarding on purpose and closing remove the backup", async () => {
    const storage = kv();
    const file = { content: "one\n", sha: "s1" };
    const store = new EditorStore(api(file), new LocalDraftBackup("proj", storage));
    await store.open("a.txt");
    store.setDraft("a.txt", "two\n");
    vi.advanceTimersByTime(1000);
    expect(storage.m.size).toBe(1);
    await store.save("a.txt");
    expect(storage.m.size).toBe(0);
    store.setDraft("a.txt", "three\n");
    vi.advanceTimersByTime(1000);
    expect(storage.m.size).toBe(1);
    store.forceClose("a.txt");
    expect(storage.m.size).toBe(0);
  });
  it("typing back to the saved text leaves no backup, and projects do not share backups", async () => {
    const storage = kv();
    const file = { content: "one\n", sha: "s1" };
    const a = new EditorStore(api(file), new LocalDraftBackup("A", storage));
    await a.open("a.txt");
    a.setDraft("a.txt", "x");
    vi.advanceTimersByTime(1000);
    const b = new EditorStore(api(file), new LocalDraftBackup("B", storage));
    await b.open("a.txt");
    expect(b.tab("a.txt")!.restored).toBeUndefined();
    a.setDraft("a.txt", "one\n");
    expect([...storage.m.keys()].filter((k) => k.includes(":A:"))).toEqual([]);
  });
});

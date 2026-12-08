import { describe, expect, it, vi } from "vitest";
import type { ChangeDetail, ChangeRow, DiffSide, UndoResult } from "@shared/core-types";
import { ChangesStore, groupByTurn, summarizeUndo, type ChangesApi } from "../changesStore";
import { differs, fromChange, fromGit } from "../diffModel";

const row = (id: string, extra: Partial<ChangeRow> = {}): ChangeRow => ({
  id, seq: 1, ts: 100, session_id: "s1", turn_id: "t1", source: "agent", tool: "write", path: "a.txt", existed_before: true, existed_after: true,
  recoverable: true, reason: "", undone: false, state: "applied", ...extra,
});
const side = (text: string, exists = true): DiffSide => ({ exists, text, binary: false });

describe("groupByTurn", () => {
  it("groups agent changes by turn, newest turn first, ignoring the user's own saves", () => {
    const groups = groupByTurn([
      row("1", { turn_id: "t2", ts: 300, path: "b.txt" }), row("2", { turn_id: "t1", ts: 100 }), row("3", { turn_id: "t2", ts: 250 }),
      row("4", { source: "user", turn_id: "" }),
    ]);
    expect(groups.map((g) => [g.turnId, g.changes.length, g.pending])).toEqual([["t2", 2, 2], ["t1", 1, 1]]);
  });
  it("counts only what can still be undone as pending", () => {
    const [g] = groupByTurn([row("1", { state: "undone", undone: true }), row("2", { state: "reverted" }), row("3", { recoverable: false }), row("4", { state: "changed" })]);
    expect(g.pending).toBe(1);
  });
});

describe("summarizeUndo", () => {
  const r = (status: string, path = "a.txt", message = "m"): UndoResult["results"][number] => ({ id: path, path, tool: "write", status: status as never, message });
  it("success is only success when everything was undone", () => {
    expect(summarizeUndo({ ok: true, applied: 1, results: [r("undone")] })).toMatchObject({ tone: "success", title: "Change undone" });
    expect(summarizeUndo({ ok: true, applied: 3, results: [r("undone"), r("undone"), r("undone")] }).title).toBe("3 changes undone");
  });
  it("a conflict is never reported as success and lists the files to resolve", () => {
    const s = summarizeUndo({ ok: false, applied: 0, results: [r("conflict", "src/a.ts", "the file was changed after this edit"), r("skipped", "b.ts")] });
    expect(s.tone).toBe("danger");
    expect(s.title).toContain("Nothing was undone");
    expect(s.conflicts.map((c) => c.path)).toEqual(["src/a.ts"]);
    expect(s.lines.join(" ")).toContain("all or nothing");
    expect(s.lines.join(" ")).toContain("a.ts: the file was changed");
  });
  it("a partial undo says what was left", () => {
    const s = summarizeUndo({ ok: false, applied: 2, results: [r("undone"), r("undone", "b"), r("conflict", "c")] });
    expect(s).toMatchObject({ tone: "warning" });
    expect(s.title).toBe("2 undone, 1 need your attention");
  });
  it("secret / not recoverable changes are explained", () => {
    const s = summarizeUndo({ ok: false, applied: 0, results: [r("not_recoverable", ".env", "secret file: its content is deliberately not stored")] });
    expect(s).toMatchObject({ tone: "danger", title: "Cannot undo" });
    expect(s.lines[0]).toContain("secret file");
  });
});

describe("ChangesStore", () => {
  function api(rows: ChangeRow[]) {
    return {
      listChanges: vi.fn(async () => rows),
      getChange: vi.fn(async (id: string) => ({ ...rows.find((x) => x.id === id)!, before: side("a"), after: side("b"), current: side("b") }) as ChangeDetail),
      undoChanges: vi.fn(async (): Promise<UndoResult> => ({ ok: true, applied: 1, results: [{ id: "1", path: "a.txt", tool: "write", status: "undone", message: "" }] })),
    } satisfies ChangesApi;
  }
  it("lists changes and undoes one, refreshing afterwards", async () => {
    const a = api([row("1")]);
    const s = new ChangesStore(a);
    await s.refresh();
    expect(s.getSnapshot().rows).toHaveLength(1);
    const out = await s.undo({ ids: ["1"] });
    expect(a.undoChanges).toHaveBeenCalledWith({ ids: ["1"] }, false);
    expect(out?.tone).toBe("success");
    expect(a.listChanges).toHaveBeenCalledTimes(2);
  });
  it("undoing a turn is all-or-nothing by default and partial only when asked", async () => {
    const a = api([row("1")]);
    const s = new ChangesStore(a);
    await s.undo({ turnId: "t1" });
    expect(a.undoChanges).toHaveBeenLastCalledWith({ turnId: "t1" }, false);
    await s.undo({ turnId: "t1" }, true);
    expect(a.undoChanges).toHaveBeenLastCalledWith({ turnId: "t1" }, true);
  });
  it("a conflict from the core is surfaced with the files, and an API failure is shown too", async () => {
    const a = api([row("1")]);
    a.undoChanges.mockResolvedValueOnce({ ok: false, applied: 0, results: [{ id: "1", path: "a.txt", tool: "write", status: "conflict", message: "changed after" }] });
    const s = new ChangesStore(a);
    const out = await s.undo({ ids: ["1"] });
    expect(out?.conflicts).toHaveLength(1);
    expect(s.getSnapshot().last?.tone).toBe("danger");
    a.undoChanges.mockRejectedValueOnce(new Error("core is down"));
    expect((await s.undo({ ids: ["1"] }))?.lines).toEqual(["core is down"]);
    expect(s.getSnapshot().busy).toBeNull();
  });
});

describe("diff model", () => {
  const gd = (staged: boolean, original = side("a\n"), modified = side("b\n")) => ({ path: "src/a.ts", staged, original, modified });
  it("builds the working-tree and staged diffs from the two real texts", () => {
    const wt = fromGit(gd(false));
    expect(wt).toMatchObject({ title: "a.ts (working tree)", originalLabel: "Index", modifiedLabel: "Working tree", id: "git:wt:src/a.ts" });
    expect(wt.original.text).toBe("a\n");
    expect(fromGit(gd(true))).toMatchObject({ title: "a.ts (staged)", originalLabel: "HEAD", modifiedLabel: "Staged" });
  });
  it("handles new, deleted, binary and oversized files", () => {
    expect(fromGit(gd(false, side("", false), side("x"))).note).toBe("New file");
    expect(fromGit(gd(false, side("x"), side("", false))).note).toBe("Deleted file");
    expect(fromGit(gd(false, side("x"), { exists: true, text: "", binary: true })).unsupported).toMatch(/Binary/);
    expect(fromGit(gd(false, side("x"), { exists: true, text: "", binary: false, too_large: true })).unsupported).toMatch(/too large/);
  });
  it("carries who changed it", () => {
    expect(fromGit({ ...gd(false), source: "agent" }).source).toBe("agent");
  });
  it("an agent change shows before vs after, or before vs now, and its state", () => {
    const detail = { ...row("1", { state: "changed" }), before: side("old"), after: side("new"), current: side("newer") } as ChangeDetail;
    expect(fromChange(detail)).toMatchObject({ originalLabel: "Before", modifiedLabel: "After the change", note: "The file was edited after this change" });
    expect(fromChange(detail).modified.text).toBe("new");
    expect(fromChange(detail, "current").modified.text).toBe("newer");
    const created = { ...row("2", { existed_before: false }), before: side("", false), after: side("x"), current: side("x") } as ChangeDetail;
    expect(fromChange(created).note).toBe("The agent created this file");
    const secret = { ...row("3", { recoverable: false, reason: "secret file: its content is deliberately not stored" }), before: { ...side(""), unavailable: true }, after: { ...side(""), unavailable: true }, current: side("") } as ChangeDetail;
    expect(fromChange(secret).unsupported).toContain("secret file");
  });
  it("only re-renders when the content really changed", () => {
    const a = fromGit(gd(false));
    expect(differs(a, fromGit(gd(false)))).toBe(false);
    expect(differs(a, fromGit(gd(false, side("a\n"), side("c\n"))))).toBe(true);
    expect(differs(a, { ...fromGit(gd(false)), source: "agent" })).toBe(true);
  });
});

describe("ChangesStore tracking notes (Phase 7)", () => {
  it("keeps the core's coverage notes next to the changes", async () => {
    const api = {
      listChanges: vi.fn(async () => []),
      listChangesWithNotes: vi.fn(async () => ({ changes: [], notes: [{ session_id: "s", turn_id: "t", text: "bash: the project has more than 20000 files: changes by this command may be missing", ts: 1 }] })),
      getChange: vi.fn(),
      undoChanges: vi.fn(),
    };
    const store = new ChangesStore(api as never);
    await store.refresh();
    expect(store.getSnapshot().notes[0].text).toMatch(/more than 20000 files/);
    expect(api.listChanges).not.toHaveBeenCalled();
  });
});

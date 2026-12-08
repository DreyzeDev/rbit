import { describe, expect, it, vi } from "vitest";
import type { GitFile, GitStatus } from "@shared/core-types";
import { CoreError } from "../core";
import { ConfirmationRequired, GitStore, branchLabel, groupStatus, problemFrom, syncLabel, type GitApi } from "../gitStore";

const file = (path: string, extra: Partial<GitFile> = {}): GitFile => ({
  path, orig_path: "", index: "", worktree: "M", staged: false, unstaged: true, untracked: false, conflict: false, kind: "modified", protected: false, ...extra,
});
const status = (files: GitFile[], extra: Partial<GitStatus> = {}): GitStatus => ({
  is_git: true, branch: "main", head: "abc", upstream: "origin/main", ahead: 0, behind: 0, has_remote: true, conflicts: 0, files, ...extra,
});

function setup(initial: GitStatus) {
  let current = initial;
  const api = {
    gitStatus: vi.fn(async () => current),
    gitStage: vi.fn(async (paths: string[]) => { current = { ...current, files: current.files.map((f) => (paths.includes(f.path) ? { ...f, staged: true, unstaged: false, untracked: false, kind: "added" as const } : f)) }; }),
    gitUnstage: vi.fn(async (paths: string[]) => { current = { ...current, files: current.files.map((f) => (paths.includes(f.path) ? { ...f, staged: false, unstaged: true } : f)) }; }),
    gitDiscard: vi.fn(async (paths: string[]) => { current = { ...current, files: current.files.filter((f) => !paths.includes(f.path)) }; }),
    gitCommit: vi.fn(async (_m: string) => { current = { ...current, files: current.files.filter((f) => !f.staged) }; return { committed: true, sha: "abc1234", summary: "" }; }),
    gitFetch: vi.fn(async () => ({ output: "" })),
    gitPull: vi.fn(async () => ({ output: "" })),
    gitPush: vi.fn(async (_u?: boolean) => ({ output: "" })),
  } satisfies GitApi;
  return { api, store: new GitStore(api), set: (s: GitStatus) => { current = s; } };
}

describe("groupStatus", () => {
  it("puts conflicts, staged, changed and untracked files in their sections; a file can be in two", () => {
    const g = groupStatus(status([
      file("both.ts", { staged: true, unstaged: true }), file("staged.ts", { staged: true, unstaged: false }),
      file("new.ts", { untracked: true, unstaged: false, kind: "untracked" }), file("c.ts", { conflict: true, unstaged: false, kind: "conflict" }),
    ]));
    expect(g.staged.map((f) => f.path)).toEqual(["both.ts", "staged.ts"]);
    expect(g.changes.map((f) => f.path)).toEqual(["both.ts"]);
    expect(g.untracked.map((f) => f.path)).toEqual(["new.ts"]);
    expect(g.conflicts.map((f) => f.path)).toEqual(["c.ts"]);
    expect(groupStatus(null)).toEqual({ conflicts: [], staged: [], changes: [], untracked: [] });
  });
  it("labels branch and sync state, including detached HEAD and no remote", () => {
    expect(branchLabel(status([]))).toBe("main");
    expect(branchLabel(status([], { detached: true, branch: "", head: "1a2b3c" }))).toBe("detached at 1a2b3c");
    expect(branchLabel(status([], { branch: "", head: "" }))).toBe("(no commits yet)");
    expect(syncLabel(status([], { has_remote: false }))).toBe("no remote");
    expect(syncLabel(status([], { upstream: "" }))).toBe("not published");
    expect(syncLabel(status([], { ahead: 2, behind: 1 }))).toBe("2 to push · 1 to pull");
    expect(syncLabel(status([]))).toBe("up to date");
  });
});

describe("GitStore", () => {
  it("refreshes the status from the core", async () => {
    const { store } = setup(status([file("a.ts")]));
    await store.refresh();
    expect(store.getSnapshot().status?.files).toHaveLength(1);
  });

  it("stage and unstage go through the core and the status is updated afterwards", async () => {
    const { store, api } = setup(status([file("a.ts")]));
    await store.refresh();
    expect(await store.stage(["a.ts"])).toBe(true);
    expect(api.gitStage).toHaveBeenCalledWith(["a.ts"]);
    expect(groupStatus(store.getSnapshot().status).staged.map((f) => f.path)).toEqual(["a.ts"]);
    await store.unstage(["a.ts"]);
    expect(groupStatus(store.getSnapshot().status).staged).toEqual([]);
  });

  it("discarding is refused without explicit confirmation and never reaches the core", async () => {
    const { store, api } = setup(status([file("a.ts")]));
    await store.refresh();
    expect(() => store.discard(["a.ts"], false)).toThrow(ConfirmationRequired);
    expect(() => store.discard(["a.ts"], undefined as unknown as boolean)).toThrow(ConfirmationRequired);
    expect(api.gitDiscard).not.toHaveBeenCalled();
    expect(await store.discard(["a.ts"], true)).toBe(true);
    expect(api.gitDiscard).toHaveBeenCalledWith(["a.ts"]);
    expect(store.getSnapshot().notice).toBe("Discarded changes to 1 file(s)");
  });

  it("commit needs staged files, a message and no conflicts, and sends exactly the user's message", async () => {
    const { store, api, set } = setup(status([file("a.ts")]));
    await store.refresh();
    expect(store.canCommit("msg")).toEqual({ ok: false, reason: "Nothing is staged" });
    await store.stage(["a.ts"]);
    expect(store.canCommit("  ")).toEqual({ ok: false, reason: "Write a commit message" });
    expect(await store.commit("   ")).toBe(false);
    expect(api.gitCommit).not.toHaveBeenCalled();
    expect(await store.commit("  Fix the bug  ")).toBe(true);
    expect(api.gitCommit).toHaveBeenCalledWith("Fix the bug");
    expect(store.getSnapshot().notice).toBe("Committed abc1234");
    set(status([file("c.ts", { conflict: true, kind: "conflict" })], { conflicts: 1 }));
    await store.refresh();
    expect(store.canCommit("m").reason).toBe("Resolve the merge conflicts first");
    expect(status([], { is_git: false })).toBeTruthy();
  });

  it("never pushes or commits on its own: only explicit calls reach the core", async () => {
    const { store, api } = setup(status([file("a.ts")]));
    await store.refresh();
    await store.stage(["a.ts"]);
    expect(api.gitCommit).not.toHaveBeenCalled();
    expect(api.gitPush).not.toHaveBeenCalled();
    expect(api.gitPull).not.toHaveBeenCalled();
  });

  it("explains failures: no remote, not fast-forward, and asks before publishing a branch", async () => {
    const { store, api } = setup(status([], { has_remote: false }));
    api.gitPush.mockRejectedValueOnce(new CoreError("this repository has no remote configured", 400, "no_remote"));
    expect(await store.push()).toBe(false);
    expect(store.getSnapshot().problem?.message).toContain("no remote");
    expect(store.getSnapshot().problem?.message).toContain("git remote add");
    api.gitPush.mockRejectedValueOnce(new CoreError("branch 'x' has no upstream yet", 400, "no_upstream"));
    await store.push();
    expect(store.getSnapshot().problem?.needsPublish).toBe(true);
    expect(api.gitPush).toHaveBeenLastCalledWith(false); // publishing needs a separate, explicit push(true)
    await store.push(true);
    expect(api.gitPush).toHaveBeenLastCalledWith(true);
    api.gitPull.mockRejectedValueOnce(new CoreError("Not possible to fast-forward", 409, "not_fast_forward"));
    await store.pull();
    expect(store.getSnapshot().problem?.message).toMatch(/Nothing was changed/);
  });

  it("only one operation at a time; a refresh during an operation does not race it", async () => {
    const { store, api } = setup(status([file("a.ts")]));
    let release: () => void = () => undefined;
    api.gitStage.mockImplementationOnce(() => new Promise<void>((r) => { release = r; }));
    const first = store.stage(["a.ts"]);
    expect(await store.stage(["a.ts"])).toBe(false);
    await store.refresh();
    expect(api.gitStatus).not.toHaveBeenCalled();
    release();
    await first;
    expect(api.gitStatus).toHaveBeenCalled();
    expect(store.getSnapshot().busy).toBeNull();
  });

  it("a status error is shown, not thrown", async () => {
    const { store, api } = setup(status([]));
    api.gitStatus.mockRejectedValueOnce(new Error("git is not installed"));
    await store.refresh();
    expect(store.getSnapshot().problem?.message).toBe("git is not installed");
  });

  it("problemFrom keeps unknown errors as they are", () => {
    expect(problemFrom(new Error("x"))).toEqual({ message: "x" });
    expect(problemFrom(new CoreError("auth failed", 502, "auth")).message).toContain("credential");
  });
});

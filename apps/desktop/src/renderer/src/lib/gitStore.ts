import type { GitFile, GitStatus } from "@shared/core-types";
import { CoreError } from "./core";
import { Store, errorMessage } from "./store";

export interface GitApi {
  gitStatus(): Promise<GitStatus>;
  gitStage(paths: string[]): Promise<unknown>;
  gitUnstage(paths: string[]): Promise<unknown>;
  gitDiscard(paths: string[]): Promise<unknown>;
  gitCommit(message: string): Promise<{ committed: boolean; sha: string; summary: string }>;
  gitFetch(): Promise<{ output: string }>;
  gitPull(): Promise<{ output: string }>;
  gitPush(setUpstream?: boolean): Promise<{ output: string }>;
}

export interface GitProblem { message: string; code?: string; needsPublish?: boolean }
export interface GitState {
  status: GitStatus | null;
  loading: boolean;
  busy: string | null; // the operation in progress ("stage", "commit", "push"...)
  problem: GitProblem | null;
  notice: string | null; // the last success worth showing ("Committed a1b2c3d")
}

export interface Groups { conflicts: GitFile[]; staged: GitFile[]; changes: GitFile[]; untracked: GitFile[] }

/** Splits the status into the panel's sections. A file changed both in the index and the working tree is in both. */
export function groupStatus(status: GitStatus | null): Groups {
  const g: Groups = { conflicts: [], staged: [], changes: [], untracked: [] };
  for (const f of status?.files ?? []) {
    if (f.conflict) g.conflicts.push(f);
    else if (f.untracked) g.untracked.push(f);
    else {
      if (f.staged) g.staged.push(f);
      if (f.unstaged) g.changes.push(f);
    }
  }
  return g;
}

export const KIND_LABEL: Record<string, string> = {
  modified: "Modified", added: "Added", deleted: "Deleted", renamed: "Renamed", copied: "Copied", untracked: "Untracked", conflict: "Conflict", typechange: "Type changed",
};

export function branchLabel(s: GitStatus | null): string {
  if (!s?.is_git) return "";
  if (s.detached) return `detached at ${s.head || "?"}`;
  return s.branch || "(no commits yet)";
}

export function syncLabel(s: GitStatus | null): string {
  if (!s?.is_git) return "";
  if (!s.has_remote) return "no remote";
  if (!s.upstream) return "not published";
  const parts = [] as string[];
  if (s.ahead) parts.push(`${s.ahead} to push`);
  if (s.behind) parts.push(`${s.behind} to pull`);
  return parts.join(" · ") || "up to date";
}

const HINTS: Record<string, string> = {
  no_remote: "This repository has no remote. Add one with `git remote add origin <url>` in the terminal.",
  not_fast_forward: "The remote has commits you do not have (or the histories diverged). Nothing was changed; resolve it in the terminal.",
  auth: "The remote refused the credentials. Sign in with your Git credential helper or SSH agent, then try again.",
  network: "Could not reach the remote. Check the connection and try again.",
  identity: "Git does not know who you are. Run `git config user.name` and `git config user.email` in the terminal.",
  local_changes: "Local changes would be overwritten. Commit or stash them first.",
  conflict: "There are merge conflicts. Resolve them in the files; nothing was overwritten.",
};

export function problemFrom(e: unknown): GitProblem {
  if (e instanceof CoreError) {
    const hint = e.code ? HINTS[e.code] : undefined;
    return { message: hint && !e.message.includes(hint) ? `${e.message}\n\n${hint}` : e.message, code: e.code, needsPublish: e.code === "no_upstream" };
  }
  return { message: errorMessage(e) };
}

export class ConfirmationRequired extends Error {
  constructor(what: string) {
    super(`${what} needs explicit confirmation`);
  }
}

/**
 * Git state of the project and its operations. Everything goes through the core; nothing here builds git
 * arguments. Destructive operations take an explicit `confirmed` flag and refuse without it, so a UI bug
 * cannot discard work by accident.
 */
export class GitStore extends Store<GitState> {
  constructor(private readonly api: GitApi) {
    super({ status: null, loading: false, busy: null, problem: null, notice: null });
  }

  async refresh(): Promise<void> {
    if (this.state.busy) return; // do not race an operation that is changing the repository
    this.patch({ loading: true });
    try {
      this.patch({ status: await this.api.gitStatus(), loading: false });
    } catch (e) {
      this.patch({ loading: false, problem: problemFrom(e) });
    }
  }

  private async run(name: string, fn: () => Promise<string | void>): Promise<boolean> {
    if (this.state.busy) return false;
    this.patch({ busy: name, problem: null, notice: null });
    try {
      const notice = await fn();
      this.patch({ busy: null, notice: notice || null });
      await this.refresh();
      return true;
    } catch (e) {
      this.patch({ busy: null, problem: problemFrom(e) });
      await this.refresh();
      return false;
    }
  }

  stage = (paths: string[]) => this.run("stage", () => this.api.gitStage(paths).then(() => undefined));
  unstage = (paths: string[]) => this.run("unstage", () => this.api.gitUnstage(paths).then(() => undefined));

  /** Throws `ConfirmationRequired` unless `confirmed` is true: the UI must have asked the user first. */
  discard(paths: string[], confirmed: boolean): Promise<boolean> {
    if (confirmed !== true) throw new ConfirmationRequired(`Discarding changes to ${paths.length} file(s)`);
    return this.run("discard", () => this.api.gitDiscard(paths).then(() => `Discarded changes to ${paths.length} file(s)`));
  }

  canCommit(message: string): { ok: boolean; reason?: string } {
    const s = this.state.status;
    if (!s?.is_git) return { ok: false, reason: "Not a Git repository" };
    if (s.conflicts) return { ok: false, reason: "Resolve the merge conflicts first" };
    if (!groupStatus(s).staged.length) return { ok: false, reason: "Nothing is staged" };
    if (!message.trim()) return { ok: false, reason: "Write a commit message" };
    return { ok: true };
  }

  async commit(message: string): Promise<boolean> {
    const can = this.canCommit(message);
    if (!can.ok) {
      this.patch({ problem: { message: can.reason ?? "Cannot commit" } });
      return false;
    }
    return this.run("commit", async () => `Committed ${(await this.api.gitCommit(message.trim())).sha}`);
  }

  fetch = () => this.run("fetch", () => this.api.gitFetch().then(() => "Fetched"));
  pull = () => this.run("pull", () => this.api.gitPull().then(() => "Pulled (fast-forward)"));
  push = (setUpstream = false) => this.run("push", () => this.api.gitPush(setUpstream).then(() => (setUpstream ? "Branch published" : "Pushed")));
  dismissProblem(): void {
    this.patch({ problem: null });
  }
}

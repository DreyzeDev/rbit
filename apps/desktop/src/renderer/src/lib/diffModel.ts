import type { ChangeDetail, ChangeSource, DiffSide, GitDiff } from "@shared/core-types";
import { baseName } from "./languages";

/** What a diff tab shows: two real texts (never estimated line counts) and where the change came from. */
export interface DiffContent {
  id: string;
  title: string;
  path: string;
  original: DiffSide;
  modified: DiffSide;
  originalLabel: string;
  modifiedLabel: string;
  source?: ChangeSource;
  note?: string; // a state worth showing next to the diff (new file, deleted file, edited since...)
  unsupported?: string; // why it cannot be rendered as text
}

export const SOURCE_LABEL: Record<string, string> = {
  agent: "Changed by the agent",
  user: "Changed by you in the editor",
  external: "Changed outside RBit (or not recorded)",
  git: "Staged",
};

function unsupported(a: DiffSide, b: DiffSide): string | undefined {
  if (a.binary || b.binary) return "Binary file: no text diff";
  if (a.too_large || b.too_large) return "File too large to compare here";
  return undefined;
}

export function fromGit(d: GitDiff): DiffContent {
  const where = d.staged ? "staged" : "working tree";
  const note = !d.original.exists && d.modified.exists ? "New file" : d.original.exists && !d.modified.exists ? "Deleted file" : undefined;
  return {
    id: `git:${d.staged ? "staged" : "wt"}:${d.path}`,
    title: `${baseName(d.path)} (${where})`,
    path: d.path,
    original: d.original,
    modified: d.modified,
    originalLabel: d.staged ? "HEAD" : "Index",
    modifiedLabel: d.staged ? "Staged" : "Working tree",
    source: d.source,
    note,
    unsupported: unsupported(d.original, d.modified),
  };
}

/** `against`: "after" = what the agent wrote (the change itself), "current" = what is on disk now. */
export function fromChange(c: ChangeDetail, against: "after" | "current" = "after"): DiffContent {
  const modified = against === "after" ? c.after : c.current;
  const unavailable = c.before.unavailable || c.after.unavailable;
  const notes: string[] = [];
  if (!c.before.exists && c.after.exists) notes.push("The agent created this file");
  if (c.before.exists && !c.after.exists) notes.push("The agent deleted this file");
  if (c.state === "changed") notes.push("The file was edited after this change");
  if (c.state === "undone") notes.push("Already undone");
  return {
    id: `change:${c.id}:${against}`,
    title: `${baseName(c.path)} (${c.tool})`,
    path: c.path,
    original: c.before,
    modified,
    originalLabel: "Before",
    modifiedLabel: against === "after" ? "After the change" : "Now on disk",
    source: c.source,
    note: notes.join(" · ") || undefined,
    unsupported: unavailable ? c.after.unavailable && c.reason ? c.reason : "Content was not stored" : unsupported(c.before, modified),
  };
}

/** True when the new data differs from what a diff tab already shows (so the tab only re-renders on a real change). */
export function differs(a: DiffContent, b: DiffContent): boolean {
  return a.original.text !== b.original.text || a.modified.text !== b.modified.text || a.original.exists !== b.original.exists
    || a.modified.exists !== b.modified.exists || a.source !== b.source || a.note !== b.note || a.unsupported !== b.unsupported;
}

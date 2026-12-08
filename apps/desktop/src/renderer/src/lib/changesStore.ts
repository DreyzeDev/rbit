import type { ChangeDetail, ChangeRow, UndoResult, UndoResultRow } from "@shared/core-types";
import { baseName } from "./languages";
import { Store, errorMessage } from "./store";

export interface ChangesApi {
  listChanges(opts?: { sessionId?: string; turnId?: string; source?: string }): Promise<ChangeRow[]>;
  listChangesWithNotes?(): Promise<{ changes: ChangeRow[]; notes: TrackingNote[] }>;
  getChange(id: string): Promise<ChangeDetail>;
  undoChanges(target: { ids: string[] } | { turnId: string }, partial?: boolean): Promise<UndoResult>;
}

export interface TrackingNote { session_id: string; turn_id: string; text: string; ts: number }

export interface TurnGroup {
  turnId: string;
  sessionId: string;
  ts: number;
  changes: ChangeRow[]; // newest first
  pending: number; // still applied, so still undoable
}

/** Agent changes grouped by the turn (task step) that made them, newest group first. */
export function groupByTurn(rows: ChangeRow[]): TurnGroup[] {
  const groups = new Map<string, TurnGroup>();
  for (const c of rows) {
    if (c.source !== "agent") continue;
    const key = `${c.session_id}/${c.turn_id}`;
    const g = groups.get(key) ?? { turnId: c.turn_id, sessionId: c.session_id, ts: c.ts, changes: [], pending: 0 };
    g.changes.push(c);
    g.ts = Math.max(g.ts, c.ts);
    if (c.state === "applied" || c.state === "changed") g.pending += c.recoverable && !c.undone ? 1 : 0;
    groups.set(key, g);
  }
  return [...groups.values()].sort((a, b) => b.ts - a.ts);
}

export const STATE_LABEL: Record<string, string> = {
  applied: "Applied",
  reverted: "Already back to the original",
  changed: "Edited since (undo may conflict)",
  undone: "Undone",
};

export interface UndoSummary {
  tone: "success" | "warning" | "danger";
  title: string;
  lines: string[];
  conflicts: UndoResultRow[]; // the ones that need manual resolution
}

/** Turns the core's per-change results into one message. A conflict is never presented as success. */
export function summarizeUndo(res: UndoResult): UndoSummary {
  const conflicts = res.results.filter((r) => r.status === "conflict");
  const refused = res.results.filter((r) => r.status === "not_recoverable" || r.status === "not_undoable" || r.status === "error");
  const lines = res.results.filter((r) => r.status !== "ok").map((r) => `${baseName(r.path)}: ${r.message}`);
  if (res.ok) return { tone: "success", title: res.applied === 1 ? "Change undone" : `${res.applied} changes undone`, lines: [], conflicts: [] };
  if (conflicts.length) {
    const skipped = res.results.some((r) => r.status === "skipped");
    return {
      tone: res.applied ? "warning" : "danger",
      title: res.applied ? `${res.applied} undone, ${conflicts.length} need your attention` : `Nothing was undone: ${conflicts.length} file(s) changed since`,
      lines: skipped ? ["The rest was left as it is because the group is undone all or nothing.", ...lines] : lines,
      conflicts,
    };
  }
  return { tone: "danger", title: refused.length ? "Cannot undo" : "Nothing was undone", lines, conflicts: [] };
}

export interface ChangesState { notes: TrackingNote[]; rows: ChangeRow[]; loading: boolean; error: string | null; busy: string | null; last: UndoSummary | null }

export class ChangesStore extends Store<ChangesState> {
  constructor(private readonly api: ChangesApi) {
    super({ notes: [], rows: [], loading: false, error: null, busy: null, last: null });
  }

  async refresh(): Promise<void> {
    try {
      if (this.api.listChangesWithNotes) {
        const r = await this.api.listChangesWithNotes();
        this.patch({ rows: r.changes, notes: r.notes, loading: false, error: null });
      } else {
        this.patch({ rows: await this.api.listChanges(), loading: false, error: null });
      }
    } catch (e) {
      this.patch({ loading: false, error: errorMessage(e) });
    }
  }

  detail(id: string): Promise<ChangeDetail> {
    return this.api.getChange(id);
  }

  async undo(target: { ids: string[] } | { turnId: string }, partial = false): Promise<UndoSummary | null> {
    if (this.state.busy) return null;
    this.patch({ busy: "undo", last: null });
    try {
      const summary = summarizeUndo(await this.api.undoChanges(target, partial));
      this.patch({ busy: null, last: summary });
      await this.refresh();
      return summary;
    } catch (e) {
      const summary: UndoSummary = { tone: "danger", title: "Undo failed", lines: [errorMessage(e)], conflicts: [] };
      this.patch({ busy: null, last: summary });
      return summary;
    }
  }

  dismiss(): void {
    this.patch({ last: null });
  }
}

import type { FileContent, SaveResult, StatEntry } from "@shared/core-types";
import { CoreError } from "./core";
import { Store, errorMessage } from "./store";
import type { DraftBackup } from "./draftBackup";

export interface EditorApi {
  readFile(path: string): Promise<FileContent>;
  saveFile(path: string, content: string, baseSha: string | null, create?: boolean): Promise<SaveResult>;
  statFiles(paths: string[]): Promise<{ files: Record<string, StatEntry> }>;
}

export interface Tab {
  path: string;
  status: "loading" | "ready" | "error";
  error?: string; // why it could not be opened
  editable: boolean;
  readOnlyReason?: string;
  saved: string; // text as last read from / written to disk
  sha: string | null; // version of `saved`: the base of the next save
  draft: string; // text in the editor
  saving: boolean;
  saveError?: string;
  conflict: boolean; // the file changed on disk while there were unsaved edits
  external: null | "changed" | "deleted"; // the file was changed or deleted behind the editor's back
  encoding?: string;
  restored?: "applied" | "stale"; // unsaved text from before a crash/close: applied (file unchanged) or offered (file changed since)
}

export interface EditorState { tabs: Tab[]; active: string | null }

export const isDirty = (t: Tab): boolean => t.status === "ready" && t.editable && t.draft !== t.saved;

/**
 * Open files of the editor. The text that is on disk (`saved`, `sha`) and the text in the editor (`draft`) are
 * kept apart, so "unsaved" is a fact, not a flag. Nothing is written without an explicit `save()`; a save always
 * carries the version it was based on, and the core refuses it if the file changed meanwhile.
 */
export class EditorStore extends Store<EditorState> {
  constructor(private readonly api: EditorApi, private readonly backup?: DraftBackup) {
    super({ tabs: [], active: null });
  }

  /** Brings back unsaved text from a previous run. Only when the file is still the one it was based on. */
  private restore(path: string, content: string, sha: string): Partial<Tab> {
    const d = this.backup?.get(path);
    if (!d || d.text === content) { this.backup?.remove(path); return {}; }
    if (d.baseSha === sha) return { draft: d.text, restored: "applied" };
    return { restored: "stale" };
  }

  /** The file changed since the backup was made: the user chooses to bring the old unsaved text back as edits. */
  applyBackup(path: string): void {
    const d = this.backup?.get(path);
    if (d) this.update(path, { draft: d.text, restored: "applied" });
  }

  discardBackup(path: string): void {
    this.backup?.remove(path);
    this.update(path, { restored: undefined });
  }

  tab(path: string): Tab | undefined {
    return this.state.tabs.find((t) => t.path === path);
  }
  dirtyPaths(): string[] {
    return this.state.tabs.filter(isDirty).map((t) => t.path);
  }

  private update(path: string, p: Partial<Tab>): void {
    this.set({ ...this.state, tabs: this.state.tabs.map((t) => (t.path === path ? { ...t, ...p } : t)) });
  }

  async open(path: string): Promise<void> {
    if (this.tab(path)) {
      this.patch({ active: path });
      return;
    }
    const blank: Tab = { path, status: "loading", editable: false, saved: "", sha: null, draft: "", saving: false, conflict: false, external: null };
    this.set({ tabs: [...this.state.tabs, blank], active: path });
    try {
      const f = await this.api.readFile(path);
      this.update(path, {
        status: "ready", editable: f.editable, readOnlyReason: f.editable ? undefined : f.reason ?? (f.binary ? "binary file" : "read-only"),
        saved: f.content, draft: f.content, sha: f.sha, encoding: f.encoding,
        ...(f.editable ? this.restore(path, f.content, f.sha) : {}),
      });
    } catch (e) {
      this.update(path, { status: "error", error: errorMessage(e) });
    }
  }

  activate(path: string): void {
    if (this.tab(path)) this.patch({ active: path });
  }

  setDraft(path: string, text: string): void {
    const t = this.tab(path);
    if (t && t.editable && t.draft !== text) {
      this.update(path, { draft: text, saveError: undefined });
      if (text !== t.saved) this.backup?.put(path, { text, baseSha: t.sha, at: Date.now() });
      else this.backup?.remove(path);
    }
  }

  /** Saves the editor text. Returns whether the file now holds it. */
  async save(path: string): Promise<boolean> {
    const t = this.tab(path);
    if (!t || t.status !== "ready" || !t.editable || t.saving || !isDirty(t)) return false;
    const text = t.draft;
    this.update(path, { saving: true, saveError: undefined });
    try {
      const r = await this.api.saveFile(path, text, t.sha);
      // typing during the request stays dirty: `saved` is what was written, not what is in the editor now
      this.update(path, { saving: false, saved: text, sha: r.sha, conflict: false, external: null, restored: undefined });
      if (this.tab(path)?.draft === text) this.backup?.remove(path); // typing during the save stays backed up
      return true;
    } catch (e) {
      if (e instanceof CoreError && e.code === "conflict") {
        this.update(path, { saving: false, conflict: true, saveError: e.message });
      } else {
        this.update(path, { saving: false, saveError: errorMessage(e) });
      }
      return false;
    }
  }

  async saveAll(): Promise<{ saved: string[]; failed: string[] }> {
    const out = { saved: [] as string[], failed: [] as string[] };
    for (const p of this.dirtyPaths()) (await this.save(p) ? out.saved : out.failed).push(p);
    return out;
  }

  /** The user chose to overwrite the newer file on disk with the editor text. Only ever called after a conflict. */
  async overwrite(path: string): Promise<boolean> {
    const t = this.tab(path);
    if (!t || !(t.conflict || t.external === "changed")) return false;
    try {
      const stat = (await this.api.statFiles([path])).files[path];
      if (!stat?.exists || !stat.sha) {
        this.update(path, { saveError: "The file no longer exists, so there is nothing to overwrite." });
        return false;
      }
      this.update(path, { sha: stat.sha });
      return this.save(path);
    } catch (e) {
      this.update(path, { saveError: errorMessage(e) });
      return false;
    }
  }

  /** Discards the editor text and takes the file as it is on disk. */
  async reload(path: string): Promise<void> {
    try {
      const f = await this.api.readFile(path);
      this.update(path, { saved: f.content, draft: f.content, sha: f.sha, conflict: false, external: null, saveError: undefined, editable: f.editable, restored: undefined });
      this.backup?.remove(path); // the user chose the disk version over the edits
    } catch (e) {
      this.update(path, { saveError: errorMessage(e) });
    }
  }

  /** Closes a clean tab. A tab with unsaved edits is NOT closed: the caller must ask first (`forceClose`). */
  close(path: string): "closed" | "needs-confirm" {
    const t = this.tab(path);
    if (!t) return "closed";
    if (isDirty(t)) return "needs-confirm";
    this.forceClose(path);
    return "closed";
  }

  forceClose(path: string): void {
    this.backup?.remove(path); // closing on purpose (after Save or Discard) is a decision, not a crash
    const tabs = this.state.tabs.filter((t) => t.path !== path);
    let active = this.state.active;
    if (active === path) {
      const i = this.state.tabs.findIndex((t) => t.path === path);
      active = tabs[Math.min(i, tabs.length - 1)]?.path ?? null;
    }
    this.set({ tabs, active });
  }

  /** Looks at the open files on disk. A clean tab follows the file; a tab with unsaved edits is only flagged. */
  async syncExternal(): Promise<string[]> {
    const open = this.state.tabs.filter((t) => t.status === "ready");
    if (!open.length) return [];
    let files: Record<string, StatEntry>;
    try {
      files = (await this.api.statFiles(open.map((t) => t.path))).files;
    } catch {
      return [];
    }
    const touched: string[] = [];
    for (const t of open) {
      const cur = this.tab(t.path);
      const s = files[t.path];
      if (!cur || !s || cur.saving) continue;
      if (!s.exists) {
        if (cur.external !== "deleted") {
          this.update(t.path, { external: "deleted" });
          touched.push(t.path);
        }
      } else if (s.sha && s.sha !== cur.sha) {
        if (isDirty(cur)) {
          if (cur.external !== "changed") {
            this.update(t.path, { external: "changed" });
            touched.push(t.path);
          }
        } else {
          await this.reload(t.path);
          touched.push(t.path);
        }
      } else if (cur.external === "deleted") {
        this.update(t.path, { external: null }); // the file is back
      }
    }
    return touched;
  }

  /** The explorer renamed a file or folder: open tabs follow it. */
  renamed(from: string, to: string): void {
    const re = (p: string) => (p === from ? to : p.startsWith(`${from}/`) ? to + p.slice(from.length) : p);
    this.set({ tabs: this.state.tabs.map((t) => ({ ...t, path: re(t.path) })), active: this.state.active ? re(this.state.active) : null });
  }

  /** The explorer deleted a file or folder: affected tabs stay (with their text) and are marked deleted. */
  removed(path: string): void {
    this.set({
      ...this.state,
      tabs: this.state.tabs.map((t) => (t.path === path || t.path.startsWith(`${path}/`) ? { ...t, external: "deleted" as const } : t)),
    });
  }
}

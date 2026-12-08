import type { GitFile, TreeEntry, TreeResponse } from "@shared/core-types";
import { Store, errorMessage } from "./store";

export interface DirState { entries: TreeEntry[]; truncated: boolean; loading: boolean; error?: string }
export interface TreeState { dirs: Record<string, DirState>; expanded: string[] }
export interface TreeApi { listDir(path: string): Promise<TreeResponse> }

export type Row =
  | { kind: "entry"; entry: TreeEntry; depth: number; expanded: boolean; loading: boolean }
  | { kind: "note"; depth: number; text: string; tone: "error" | "muted"; key: string };

/** The project tree: directories are loaded one level at a time, only when expanded. */
export class TreeStore extends Store<TreeState> {
  constructor(private readonly api: TreeApi) {
    super({ dirs: {}, expanded: [""] });
  }

  async load(path: string): Promise<void> {
    this.setDir(path, { ...(this.state.dirs[path] ?? { entries: [], truncated: false }), loading: true, error: undefined });
    try {
      const r = await this.api.listDir(path);
      this.setDir(path, { entries: r.entries, truncated: r.truncated, loading: false });
    } catch (e) {
      this.setDir(path, { entries: this.state.dirs[path]?.entries ?? [], truncated: false, loading: false, error: errorMessage(e) });
    }
  }

  private setDir(path: string, d: DirState): void {
    this.set({ ...this.state, dirs: { ...this.state.dirs, [path]: d } });
  }

  async init(): Promise<void> {
    await this.load("");
  }

  async toggle(path: string): Promise<void> {
    if (this.state.expanded.includes(path)) {
      this.set({ ...this.state, expanded: this.state.expanded.filter((p) => p !== path) });
      return;
    }
    this.set({ ...this.state, expanded: [...this.state.expanded, path] });
    if (!this.state.dirs[path] || this.state.dirs[path].error) await this.load(path);
  }

  /** Makes a file's folders visible (opening a file from search or from Git). */
  async reveal(path: string): Promise<void> {
    const parts = path.split("/").slice(0, -1);
    let cur = "";
    for (const p of parts) {
      cur = cur ? `${cur}/${p}` : p;
      if (!this.state.expanded.includes(cur)) this.set({ ...this.state, expanded: [...this.state.expanded, cur] });
      if (!this.state.dirs[cur]) await this.load(cur);
    }
  }

  /** Reloads every folder that is open; expansion is kept. A folder that disappeared is dropped. */
  async refresh(): Promise<void> {
    const open = [...new Set(["", ...this.state.expanded])];
    await Promise.all(open.map((p) => this.load(p)));
    const gone = open.filter((p) => p && this.state.dirs[p]?.error && /not found|404/i.test(this.state.dirs[p].error ?? ""));
    if (gone.length) this.set({ ...this.state, expanded: this.state.expanded.filter((p) => !gone.includes(p)) });
  }

  rows(): Row[] {
    const out: Row[] = [];
    const walk = (dir: string, depth: number) => {
      const d = this.state.dirs[dir];
      if (!d) return;
      if (d.error) out.push({ kind: "note", depth, text: d.error, tone: "error", key: `${dir}:err` });
      for (const entry of d.entries) {
        const expanded = entry.type === "dir" && this.state.expanded.includes(entry.path);
        out.push({ kind: "entry", entry, depth, expanded, loading: expanded && !!this.state.dirs[entry.path]?.loading });
        if (expanded) walk(entry.path, depth + 1);
      }
      if (d.truncated) out.push({ kind: "note", depth, text: "More entries than can be shown", tone: "muted", key: `${dir}:more` });
      if (!d.error && !d.entries.length && !d.loading && dir) out.push({ kind: "note", depth, text: "Empty folder", tone: "muted", key: `${dir}:empty` });
    };
    walk("", 0);
    return out;
  }
}

/** Per-file and per-folder change markers for the explorer, from the Git status. */
export function decorations(files: GitFile[]): { file: Map<string, GitFile>; dirs: Set<string> } {
  const file = new Map<string, GitFile>();
  const dirs = new Set<string>();
  for (const f of files) {
    file.set(f.path, f);
    const parts = f.path.split("/").slice(0, -1);
    let cur = "";
    for (const p of parts) {
      cur = cur ? `${cur}/${p}` : p;
      dirs.add(cur);
    }
  }
  return { file, dirs };
}

export function kindLetter(f: GitFile): string {
  return f.conflict ? "!" : f.untracked ? "U" : { modified: "M", added: "A", deleted: "D", renamed: "R", copied: "C", typechange: "T", untracked: "U", conflict: "!" }[f.kind];
}

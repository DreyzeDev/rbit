/**
 * Keeps the unsaved text of an editor tab outside the tab, so a crash or a forced close does not lose it.
 * It is a safety net, not a save: nothing is written to the project, and a backup is removed as soon as its
 * text is saved, discarded or the tab is closed on purpose.
 */
export interface Draft { text: string; baseSha: string | null; at: number }

export interface DraftBackup {
  put(path: string, draft: Draft): void;
  get(path: string): Draft | null;
  remove(path: string): void;
}

const MAX_DRAFT_CHARS = 1_000_000; // a bigger text is not worth the storage quota

interface KV { getItem(k: string): string | null; setItem(k: string, v: string): void; removeItem(k: string): void }

export class LocalDraftBackup implements DraftBackup {
  private timers = new Map<string, ReturnType<typeof setTimeout>>();
  constructor(private readonly scope: string, private readonly kv: KV, private readonly delayMs = 400) {}

  private key(path: string): string {
    return `rbit.draft:${this.scope}:${path}`;
  }

  /** Debounced: typing does not write storage on every keystroke. */
  put(path: string, draft: Draft): void {
    if (draft.text.length > MAX_DRAFT_CHARS) return;
    clearTimeout(this.timers.get(path));
    this.timers.set(path, setTimeout(() => {
      this.timers.delete(path);
      try { this.kv.setItem(this.key(path), JSON.stringify(draft)); } catch { /* quota: the backup is best effort */ }
    }, this.delayMs));
  }

  get(path: string): Draft | null {
    try {
      const raw = this.kv.getItem(this.key(path));
      const d = raw ? (JSON.parse(raw) as Draft) : null;
      return d && typeof d.text === "string" ? d : null;
    } catch { return null; }
  }

  remove(path: string): void {
    clearTimeout(this.timers.get(path));
    this.timers.delete(path);
    try { this.kv.removeItem(this.key(path)); } catch { /* ignore */ }
  }
}

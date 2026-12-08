import type { TurnRequest } from "@shared/core-types";
import type { CoreClient } from "./core";
import { reduceTurn, removeApproval, startTurn, type TurnState } from "./turn";

export interface LiveTurn extends TurnState {
  key: string;
  projectId: string;
  request: TurnRequest; // kept so a failed or stopped turn can be retried exactly
}

type Listener = () => void;

/**
 * App-wide store of agent turns, keyed by `projectId:sessionId`.
 * A turn keeps running while the user looks at another screen, and several sessions can run at once.
 */
export class TurnStore {
  private turns = new Map<string, LiveTurn>();
  private clients = new Map<string, CoreClient>();
  private closers = new Map<string, () => void>();
  private listeners = new Set<Listener>();
  private snapshot: LiveTurn[] = [];
  private pending = false;

  constructor(
    private readonly now: () => number = Date.now,
    private readonly schedule: (fn: () => void) => void = (fn) =>
      typeof requestAnimationFrame === "function" ? void requestAnimationFrame(fn) : void setTimeout(fn, 16),
  ) {}

  static key(projectId: string, sessionId: string): string {
    return `${projectId}:${sessionId}`;
  }

  subscribe = (l: Listener): (() => void) => {
    this.listeners.add(l);
    return () => this.listeners.delete(l);
  };

  /** Stable between changes, so it is safe for useSyncExternalStore. */
  getSnapshot = (): LiveTurn[] => this.snapshot;

  get(key: string): LiveTurn | undefined {
    return this.turns.get(key);
  }

  isRunning(key: string): boolean {
    return this.turns.get(key)?.phase === "running";
  }

  private set(t: LiveTurn): void {
    this.turns.set(t.key, t);
    if (this.pending) return; // coalesce bursts of delta events into one render
    this.pending = true;
    this.schedule(() => this.flush());
  }

  flush(): void {
    this.pending = false;
    this.snapshot = [...this.turns.values()];
    this.listeners.forEach((l) => l());
  }

  async start(projectId: string, client: CoreClient, request: TurnRequest): Promise<void> {
    const key = TurnStore.key(projectId, request.session_id);
    if (this.isRunning(key)) throw new Error("This session is already running a task");
    // Two agents editing one working directory can overwrite each other. Until tasks get isolated
    // workspaces, a project runs one task at a time.
    if (this.running().some((t) => t.projectId === projectId)) {
      throw new Error("Another task is already running in this project. Wait for it or stop it first.");
    }
    this.clients.set(key, client);
    this.set({ ...startTurn(request.prompt, this.now()), key, projectId, request, sessionId: request.session_id });
    try {
      const close = await client.startTurn(request, (event, error) => {
        const cur = this.turns.get(key);
        if (!cur) return;
        if (event) {
          this.set({ ...cur, ...reduceTurn(cur, event, this.now()) });
          return;
        }
        // Stream closed. If the core never said `done`, the connection was lost.
        const ended = cur.phase === "running" ? reduceTurn(cur, { type: "error", text: error || "Connection to the RBit core was lost" }, this.now()) : cur;
        this.set({ ...cur, ...ended });
        this.closers.delete(key);
      });
      if (this.turns.get(key)?.phase === "running") this.closers.set(key, close);
    } catch (e) {
      const cur = this.turns.get(key)!;
      this.set({ ...cur, ...reduceTurn(cur, { type: "error", text: e instanceof Error ? e.message : String(e) }, this.now()) });
    }
  }

  /** Asks the core to cancel the turn. The stream then reports `aborted` and `done`. */
  async stop(key: string): Promise<void> {
    const cur = this.turns.get(key);
    const client = this.clients.get(key);
    if (!cur || cur.phase !== "running" || !client || !cur.sessionId) return;
    await client.abortSession(cur.sessionId);
  }

  async answer(key: string, approvalId: string, approved: boolean, always = false): Promise<void> {
    const cur = this.turns.get(key);
    const client = this.clients.get(key);
    if (!cur || !client) return;
    await client.answerApproval(approvalId, approved, always);
    const latest = this.turns.get(key);
    if (latest) this.set({ ...latest, ...removeApproval(latest, approvalId) });
  }

  /** Forgets a finished turn (after its result was loaded from the stored session). */
  dismiss(key: string): void {
    if (this.isRunning(key)) return;
    this.turns.delete(key);
    this.clients.delete(key);
    this.closers.delete(key);
    this.flush();
  }

  running(): LiveTurn[] {
    return [...this.turns.values()].filter((t) => t.phase === "running");
  }

  /** On app shutdown: detach from streams (the core processes are stopped by the main process). */
  disposeAll(): void {
    this.closers.forEach((c) => c());
    this.closers.clear();
  }
}

export const turnStore = new TurnStore();

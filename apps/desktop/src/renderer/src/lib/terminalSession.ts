import type { StreamHandler } from "./streamBus";

/** What a terminal session needs from the core client (injected, so it is tested without Electron). */
export interface TerminalApi {
  streamTerminal(id: string, from: number, handler: StreamHandler): Promise<() => void>;
  terminalInput(id: string, data: string): Promise<unknown>;
  terminalResize(id: string, cols: number, rows: number): Promise<unknown>;
}

export interface TerminalSink {
  write(bytes: Uint8Array): void;
  /** The shell ended (the core reports its exit code). */
  exited(code: number): void;
  /** The connection to the core is gone for good; the text says why. */
  lost(message: string): void;
}

export function decodeBase64(text: string): Uint8Array {
  const bin = atob(text);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

interface Timers {
  setTimeout(fn: () => void, ms: number): unknown;
  clearTimeout(handle: unknown): void;
}

const RETRY_MS = [250, 500, 1000, 2000, 4000];

/**
 * One view of one core terminal: streams its output into `sink`, sends keystrokes in order, and
 * reconnects from the last received byte offset when the stream drops while the shell still runs.
 */
export class TerminalSession {
  offset = 0;
  private detach: (() => void) | null = null;
  private disposed = false;
  private ended = false;
  private failures = 0;
  private retryTimer: unknown = null;
  private pending = "";
  private sending = false;
  private size = "";

  constructor(
    private readonly api: TerminalApi,
    readonly id: string,
    private readonly sink: TerminalSink,
    private readonly timers: Timers = { setTimeout: (fn, ms) => globalThis.setTimeout(fn, ms), clearTimeout: (t) => globalThis.clearTimeout(t as ReturnType<typeof setTimeout>) },
  ) {}

  /** Attaches to the output stream, replaying what the core kept from `offset` on. */
  async start(): Promise<void> {
    await this.connect();
  }

  private async connect(): Promise<void> {
    if (this.disposed || this.ended) return;
    try {
      const close = await this.api.streamTerminal(this.id, this.offset, (ev, error) => this.onEvent(ev, error));
      if (this.disposed) close();
      else this.detach = close;
    } catch (e) {
      this.scheduleRetry(e instanceof Error ? e.message : String(e));
    }
  }

  private onEvent(ev: Record<string, unknown> | null, error?: string): void {
    if (this.disposed) return;
    if (ev === null) {
      this.detach = null;
      if (this.ended) return;
      this.scheduleRetry(error ?? "the output stream closed");
      return;
    }
    if (ev.type === "output" && typeof ev.data === "string") {
      this.failures = 0;
      this.sink.write(decodeBase64(ev.data));
      if (typeof ev.offset === "number") this.offset = ev.offset;
    } else if (ev.type === "exit") {
      this.ended = true;
      this.sink.exited(typeof ev.code === "number" ? ev.code : -1);
    }
  }

  /** The core answered that this terminal does not exist (it was restarted, or the terminal was closed elsewhere). */
  private static isGone(reason: string): boolean {
    return /\b404\b|not found|no such terminal|unknown terminal/i.test(reason);
  }

  private scheduleRetry(reason: string): void {
    if (this.disposed || this.ended) return;
    if (TerminalSession.isGone(reason)) {
      this.ended = true; // retrying cannot bring a shell back; do not keep reconnecting
      this.sink.lost("This terminal no longer exists: the core that ran it was restarted or it was closed. Open a new terminal.");
      return;
    }
    if (this.failures >= RETRY_MS.length) {
      this.sink.lost(reason);
      return;
    }
    const delay = RETRY_MS[this.failures++];
    this.retryTimer = this.timers.setTimeout(() => void this.connect(), delay);
  }

  /** Keystrokes are sent strictly in order; typing during a request is coalesced into the next one. */
  send(data: string): void {
    if (this.disposed || this.ended || !data) return;
    this.pending += data;
    void this.flush();
  }

  private async flush(): Promise<void> {
    if (this.sending) return;
    this.sending = true;
    try {
      while (this.pending && !this.disposed && !this.ended) {
        const chunk = this.pending;
        this.pending = "";
        try {
          await this.api.terminalInput(this.id, chunk);
        } catch (e) {
          const msg = e instanceof Error ? e.message : String(e);
          if (!this.ended) {
            if (TerminalSession.isGone(msg)) this.ended = true; // no point typing into a shell that is gone
            this.sink.lost(msg);
          }
          this.pending = "";
          return;
        }
      }
    } finally {
      this.sending = false;
    }
  }

  resize(cols: number, rows: number): void {
    const size = `${cols}x${rows}`;
    if (this.disposed || this.ended || size === this.size || cols < 2 || rows < 2) return;
    this.size = size;
    void this.api.terminalResize(this.id, cols, rows).catch(() => {
      this.size = ""; // try again at the next resize
    });
  }

  /** Detaches this view. The shell keeps running in the core. */
  dispose(): void {
    this.disposed = true;
    if (this.retryTimer) this.timers.clearTimeout(this.retryTimer);
    this.detach?.();
    this.detach = null;
  }
}

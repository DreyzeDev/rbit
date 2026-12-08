import type { ApiRequest, StreamEvent } from "@shared/types";

export interface StreamApi {
  open(req: ApiRequest): Promise<string>;
  abort(streamId: string): Promise<void>;
  onEvent(cb: (e: StreamEvent) => void): () => void;
}

export type StreamHandler = (event: Record<string, unknown> | null, error?: string) => void;

/**
 * Routes stream events to the handler that opened them.
 * Events can arrive over IPC *before* `open()` resolves with the stream id; those are
 * buffered per id and replayed in order as soon as the handler is registered.
 */
export class StreamBus {
  private handlers = new Map<string, StreamHandler>();
  private early = new Map<string, StreamEvent[]>();
  private off: (() => void) | null = null;

  constructor(private readonly api: StreamApi) {}

  private ensureListening(): void {
    if (this.off) return;
    this.off = this.api.onEvent((e) => {
      const h = this.handlers.get(e.streamId);
      if (h) this.deliver(e.streamId, h, e);
      else this.early.set(e.streamId, [...(this.early.get(e.streamId) ?? []), e]);
    });
  }

  private deliver(id: string, h: StreamHandler, e: StreamEvent): void {
    h(e.event, e.error);
    if (e.event === null) this.handlers.delete(id); // end of stream
  }

  /** Opens a stream; resolves to a closer that detaches from it (it does not stop the agent). */
  async open(req: ApiRequest, handler: StreamHandler): Promise<() => void> {
    this.ensureListening();
    const id = await this.api.open(req);
    this.handlers.set(id, handler);
    const buffered = this.early.get(id) ?? [];
    this.early.delete(id);
    for (const e of buffered) {
      if (!this.handlers.has(id)) break;
      this.deliver(id, handler, e);
    }
    return () => {
      this.handlers.delete(id);
      void this.api.abort(id);
    };
  }
}

let shared: StreamBus | null = null;
export function streamBus(): StreamBus {
  return (shared ??= new StreamBus(window.rbit.stream));
}

import type { ChatMessage } from "@shared/core-types";

/** State of one agent turn, built purely from the NDJSON events of `POST /v1/turns`. */
export interface ToolState {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  status: string; // running | success | error | denied
  summary: string;
  output: string;
  diff: string;
  durationMs: number;
}

export interface ApprovalState {
  id: string;
  tool: string;
  input: string;
  destructive: boolean;
}

export type TurnPhase = "running" | "done" | "aborted" | "error";

export interface TurnState {
  phase: TurnPhase;
  prompt: string;
  sessionId?: string;
  title?: string; // set by the core from the first prompt, announced in the `session` event
  text: string; // the core sends the *whole* reply so far in each `delta`, not an increment
  reasoning: string; // `reasoning` events are increments
  thinking: boolean;
  status: string;
  tools: ToolState[];
  approvals: ApprovalState[];
  error?: string;
  startedAt: number;
  endedAt?: number;
  final?: ChatMessage;
}

export function startTurn(prompt: string, now: number): TurnState {
  return { phase: "running", prompt, text: "", reasoning: "", thinking: false, status: "", tools: [], approvals: [], startedAt: now };
}

const str = (v: unknown, d = ""): string => (typeof v === "string" ? v : d);

export function reduceTurn(state: TurnState, ev: Record<string, unknown>, now: number): TurnState {
  switch (ev.type) {
    case "session":
      return { ...state, sessionId: str(ev.session_id) || state.sessionId, title: str(ev.title) || state.title };
    case "status":
      return { ...state, status: str(ev.text) };
    case "thinking":
      return { ...state, thinking: ev.active === true };
    case "reasoning":
      return { ...state, reasoning: state.reasoning + str(ev.text) };
    case "delta":
      return { ...state, text: str(ev.text) };
    case "tool_call": {
      const id = str(ev.id);
      if (state.tools.some((t) => t.id === id)) return state;
      const args = ev.arguments && typeof ev.arguments === "object" ? (ev.arguments as Record<string, unknown>) : {};
      return { ...state, tools: [...state.tools, { id, name: str(ev.name), arguments: args, status: "running", summary: "", output: "", diff: "", durationMs: 0 }] };
    }
    case "tool_result": {
      const id = str(ev.id);
      const patch = { status: str(ev.status, "success"), summary: str(ev.summary), output: str(ev.output), diff: str(ev.diff), durationMs: Number(ev.duration_ms) || 0 };
      const exists = state.tools.some((t) => t.id === id);
      const tools = exists
        ? state.tools.map((t) => (t.id === id ? { ...t, ...patch } : t))
        : [...state.tools, { id, name: str(ev.name), arguments: {}, ...patch }];
      return { ...state, tools };
    }
    case "tool_approval": {
      const id = str(ev.id);
      if (state.approvals.some((a) => a.id === id)) return state;
      return { ...state, approvals: [...state.approvals, { id, tool: str(ev.tool), input: str(ev.input), destructive: ev.destructive === true }] };
    }
    case "message": {
      const m = ev.message as ChatMessage | undefined;
      return { ...state, final: m, text: m?.content ?? str(ev.content, state.text) };
    }
    case "aborted":
      return finish({ ...state, phase: "aborted" }, now);
    case "error":
      return finish({ ...state, phase: "error", error: str(ev.text, "Unknown error") }, now);
    case "done":
      // `done` always closes the stream; keep an earlier aborted/error outcome.
      return finish(state.phase === "running" ? { ...state, phase: "done" } : state, now);
    default:
      return state; // ping and unknown future events
  }
}

function finish(s: TurnState, now: number): TurnState {
  // A finished turn has no running tools or open approvals, whatever the core last said.
  return {
    ...s,
    thinking: false,
    status: "", // the live status line belongs to a running turn only
    approvals: [],
    endedAt: s.endedAt ?? now,
    tools: s.tools.map((t) => (t.status === "running" ? { ...t, status: s.phase === "done" ? t.status : "interrupted" } : t)),
  };
}

export function elapsedSeconds(s: TurnState, now: number): number {
  return Math.max(0, ((s.endedAt ?? now) - s.startedAt) / 1000);
}

export function removeApproval(s: TurnState, id: string): TurnState {
  return { ...s, approvals: s.approvals.filter((a) => a.id !== id) };
}

/**
 * The single "what is the agent doing right now" line of a running turn, or null when something else
 * on screen already shows it (streamed text, a running tool card). The text comes from the core's
 * `status` events (localized by the core) and is replaced in place, never appended.
 */
export function liveActivity(s: TurnState): { kind: "thinking" | "status"; label: string } | null {
  if (s.phase !== "running" || s.text) return null;
  const status = s.status.trim();
  if (s.thinking) return { kind: "thinking", label: status || "Thinking…" }; // a retry/compaction notice beats the generic label
  if (s.tools.some((t) => t.status === "running")) return null;
  return { kind: "status", label: status || "Working…" };
}

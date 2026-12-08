// Shapes returned by `rbit serve` (see rbit/cli.py: _session_summary / _session_payload).

export interface SessionSummary {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  messages: number;
  finished: boolean;
  archived: boolean;
  tokens: number;
  preview: string;
  model: string;
  agent: string;
  snippet?: string; // present only for search results
}

export interface ToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  status: "running" | "success" | "error" | "denied" | string;
  summary: string;
  output: string;
  diff: string;
  duration_ms: number;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system" | string;
  content: string;
  agent: string;
  model: string;
  timestamp: string;
  tokens: number;
  cost_usd: number;
  duration_s: number;
  interrupted: boolean;
  tool_calls: ToolCall[];
}

export interface SessionDetail extends Omit<SessionSummary, "messages"> {
  workspace: string;
  total_tokens: number;
  messages: ChatMessage[];
  modified_files: Record<string, unknown>;
}

export interface AgentOption {
  name: string;
  title: string;
  description: string;
}

export interface ModelOption {
  id: string;
  name: string;
  provider: string;
  context_window: number;
  priced: boolean;
}

export interface ModelsInfo {
  models: ModelOption[];
  current: string;
  effort: string;
  efforts: string[];
}

export interface CoreStatus {
  version: string;
  workspace: { path: string; name: string };
  model: string;
  agents: AgentOption[];
  approvals: boolean;
  busy: string[]; // sessions with a running turn
}

export interface TurnRequest {
  prompt: string;
  session_id: string;
  model?: string;
  agent?: string;
  effort?: string;
  attachments?: string[];
}

/** One interactive terminal of the core (`/v1/terminals`): a real PTY, started inside the OS sandbox. */
export interface TerminalInfo {
  id: string;
  shell: string;
  cwd: string;
  cols: number;
  rows: number;
  sandboxed: boolean; // false: `shell_sandbox` is off or this machine has no sandbox backend
  backend: string | null; // landlock | bwrap | sandbox-exec | appcontainer
  running: boolean;
  exit_code: number | null;
  offset: number; // bytes produced so far
}

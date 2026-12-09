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

// ---- Code workspace (/v1/workspace, /v1/changes, /v1/git) ----------------------------------------

export interface TreeEntry {
  name: string;
  path: string; // relative to the project, "/" separated
  type: "file" | "dir";
  symlink: boolean;
  outside: boolean; // a link that leads out of the project: shown, never opened
  protected: boolean; // secret file: listed, never read or written
  heavy: boolean; // node_modules, .venv ...: collapsed by default
  size: number;
  mtime: number;
}
export interface TreeResponse { path: string; entries: TreeEntry[]; truncated: boolean }
export interface SearchResponse { query: string; results: { path: string; name: string; protected: boolean }[]; truncated: boolean }

export interface FileContent {
  path: string;
  size: number;
  sha: string; // version of the file as read: the base for the next save
  mtime: number;
  binary: boolean;
  editable: boolean;
  content: string;
  encoding?: string;
  eol?: "lf" | "crlf";
  reason?: string; // why it is read-only
}
export interface SaveResult { path: string; sha: string; size: number; created: boolean }
export interface StatEntry { exists: boolean; sha?: string; mtime?: number; size?: number; error?: string; code?: string }

export type ChangeSource = "agent" | "user" | "external" | "git";
export type GitKind = "modified" | "added" | "deleted" | "renamed" | "copied" | "untracked" | "conflict" | "typechange";
export interface GitFile {
  path: string;
  orig_path: string;
  index: string;
  worktree: string;
  staged: boolean;
  unstaged: boolean;
  untracked: boolean;
  conflict: boolean;
  kind: GitKind;
  protected: boolean;
  source?: ChangeSource;
}
export interface GitStatus {
  is_git: boolean;
  branch: string;
  detached?: boolean;
  head?: string;
  upstream?: string;
  ahead?: number;
  behind?: number;
  files: GitFile[];
  has_remote: boolean;
  remotes?: string[];
  hooks?: string[]; // the repository's hooks; Desktop commits do not run them
  operation?: string; // merge | rebase | cherry-pick | revert while one is in progress
  conflicts?: number;
  clean?: boolean;
  truncated?: boolean;
}
export interface DiffSide { exists: boolean; text: string; binary: boolean; too_large?: boolean; size?: number; unavailable?: boolean; truncated?: boolean }
export interface GitDiff { path: string; staged: boolean; original: DiffSide; modified: DiffSide; source?: ChangeSource }

export type ChangeState = "applied" | "reverted" | "changed" | "undone";
export interface ChangeRow {
  id: string;
  seq: number;
  ts: number;
  session_id: string;
  turn_id: string;
  source: "agent" | "user";
  tool: string;
  path: string;
  existed_before: boolean;
  existed_after: boolean;
  recoverable: boolean;
  reason: string;
  undone: boolean;
  state: ChangeState;
}
export interface ChangeDetail extends ChangeRow { before: DiffSide; after: DiffSide; current: DiffSide }
export type UndoStatus = "undone" | "conflict" | "already_undone" | "not_undoable" | "not_recoverable" | "skipped" | "error" | "ok";
export interface UndoResultRow { id: string; path: string; tool: string; status: UndoStatus; message: string; current_sha?: string | null }
export interface UndoResult { ok: boolean; applied: number; results: UndoResultRow[] }

export interface SandboxReport {
  platform: string;
  mode: string;
  backend: string | null;
  confined: boolean;
  state: "sandboxed" | "unsandboxed" | "blocked";
  label: string;
  network: boolean;
  detail: string;
  terminals?: { supported: boolean; kind: "pty" | "conpty" | null; confined: boolean; detail: string };
}

import type { ApiRequest, ApiResponse } from "@shared/types";
import type {
  ChangeDetail, ChangeRow, CoreStatus, FileContent, GitDiff, GitStatus, SandboxReport, ModelsInfo, SaveResult, SearchResponse, SessionDetail, SessionSummary,
  StatEntry, TerminalInfo, TreeResponse, TurnRequest, UndoResult,
} from "@shared/core-types";
import { streamBus, type StreamHandler } from "./streamBus";

type Transport = (req: ApiRequest) => Promise<ApiResponse>;

export class CoreError extends Error {
  constructor(message: string, readonly status: number, readonly code?: string, readonly details: Record<string, unknown> = {}) {
    super(message);
  }
}

function errorText(body: unknown, status: number): string {
  if (body && typeof body === "object" && "error" in body) return String((body as { error: unknown }).error);
  return `Core returned HTTP ${status}`;
}

/** Typed client for the RBit core of one project. Pure: the transport is injected (tested without Electron). */
export function createCoreClient(
  projectId: string,
  transport: Transport = (r) => window.rbit.api(r),
  openStream: (req: ApiRequest, h: StreamHandler) => Promise<() => void> = (req, h) => streamBus().open(req, h),
) {
  async function call<T>(method: ApiRequest["method"], path: string, body?: unknown): Promise<T> {
    const res = await transport({ projectId, method, path, body });
    if (res.status < 200 || res.status >= 300) {
      const b = res.body && typeof res.body === "object" ? (res.body as Record<string, unknown>) : {};
      throw new CoreError(errorText(res.body, res.status), res.status, typeof b.code === "string" ? b.code : undefined, b);
    }
    return res.body as T;
  }
  const enc = encodeURIComponent;
  return {
    async listSessions(opts: { q?: string; archived?: boolean } = {}): Promise<SessionSummary[]> {
      const params = new URLSearchParams();
      if (opts.q?.trim()) params.set("q", opts.q.trim());
      if (opts.archived) params.set("archived", "1");
      const qs = params.toString();
      return (await call<{ sessions: SessionSummary[] }>("GET", `/v1/sessions${qs ? `?${qs}` : ""}`)).sessions;
    },
    getSession: (id: string) => call<SessionDetail>("GET", `/v1/sessions/${enc(id)}`),
    createSession: (title = "New Session") => call<SessionDetail>("POST", "/v1/sessions", { title }),
    renameSession: (id: string, title: string) => call<{ ok: boolean }>("POST", `/v1/sessions/${enc(id)}/rename`, { title }),
    archiveSession: (id: string, archived: boolean) => call<{ ok: boolean }>("POST", `/v1/sessions/${enc(id)}/archive`, { archived }),
    getStatus: async (): Promise<CoreStatus> => {
      const r = await call<{ version: string; workspace: CoreStatus["workspace"]; model: string; agents: CoreStatus["agents"]; approvals: boolean; busy: string[] }>("GET", "/v1/status");
      return { version: r.version, workspace: r.workspace, model: r.model, agents: r.agents, approvals: r.approvals, busy: r.busy };
    },
    listModels: () => call<ModelsInfo>("GET", "/v1/models"),
    /** Starts an agent turn; events stream to `handler` until it receives `null`. */
    startTurn: (body: TurnRequest, handler: StreamHandler) => openStream({ projectId, method: "POST", path: "/v1/turns", body }, handler),
    /** Stops the running turn of a session (this is the real abort, not just closing the stream). */
    abortSession: (id: string) => call<{ ok: boolean; aborted: boolean }>("POST", `/v1/sessions/${enc(id)}/abort`, {}),
    answerApproval: (id: string, approved: boolean, always = false) => call<{ ok: boolean }>("POST", "/v1/approvals", { id, approved, always }),
    listTerminals: () => call<{ terminals: TerminalInfo[]; supported: boolean }>("GET", "/v1/terminals"),
    createTerminal: (cols: number, rows: number) => call<TerminalInfo>("POST", "/v1/terminals", { cols, rows }),
    closeTerminal: (id: string) => call<{ ok: boolean }>("DELETE", `/v1/terminals/${enc(id)}`),
    terminalInput: (id: string, data: string) => call<{ ok: boolean }>("POST", `/v1/terminals/${enc(id)}/input`, { data }),
    terminalResize: (id: string, cols: number, rows: number) => call<{ ok: boolean }>("POST", `/v1/terminals/${enc(id)}/resize`, { cols, rows }),
    /** Streams a terminal's output from byte `from` on (the core keeps a scrollback, so a reconnect loses nothing). */
    streamTerminal: (id: string, from: number, handler: StreamHandler) => openStream({ projectId, method: "GET", path: `/v1/terminals/${enc(id)}/stream?from=${from}` }, handler),
    // -- project files (every path is validated again by the core) --
    listDir: (path = "") => call<TreeResponse>("GET", `/v1/workspace/tree?path=${enc(path)}`),
    searchFiles: (q: string) => call<SearchResponse>("GET", `/v1/workspace/search?q=${enc(q)}`),
    readFile: (path: string) => call<FileContent>("GET", `/v1/workspace/file?path=${enc(path)}`),
    statFiles: (paths: string[]) => call<{ files: Record<string, StatEntry> }>("POST", "/v1/workspace/stat", { paths }),
    saveFile: (path: string, content: string, baseSha: string | null, create = false) => call<SaveResult>("POST", "/v1/workspace/save", { path, content, base_sha: baseSha, create }),
    createEntry: (path: string, kind: "file" | "dir") => call<{ path: string; type: string }>("POST", "/v1/workspace/create", { path, kind }),
    renameEntry: (from: string, to: string) => call<{ from: string; to: string }>("POST", "/v1/workspace/rename", { from, to }),
    deleteEntry: (path: string) => call<{ path: string; deleted: boolean }>("POST", "/v1/workspace/delete", { path, confirm: true }),
    // -- changes journal and undo --
    listChanges: (opts: { sessionId?: string; turnId?: string; source?: string } = {}) => {
      const p = new URLSearchParams();
      if (opts.sessionId) p.set("session_id", opts.sessionId);
      if (opts.turnId) p.set("turn_id", opts.turnId);
      if (opts.source) p.set("source", opts.source);
      return call<{ changes: ChangeRow[] }>("GET", `/v1/changes${p.toString() ? `?${p}` : ""}`).then((r) => r.changes);
    },
    /** Same as `listChanges`, plus the limits the core noted about its tracking ("project too large to watch fully"). */
    listChangesWithNotes: () => call<{ changes: ChangeRow[]; notes?: { session_id: string; turn_id: string; text: string; ts: number }[] }>("GET", "/v1/changes").then((r) => ({ changes: r.changes, notes: r.notes ?? [] })),
    getChange: (id: string) => call<ChangeDetail>("GET", `/v1/changes/${enc(id)}`),
    undoChanges: (target: { ids: string[] } | { turnId: string }, partial = false) =>
      call<UndoResult>("POST", "/v1/changes/undo", "ids" in target ? { ids: target.ids, partial } : { turn_id: target.turnId, partial }),
    // -- git (typed operations: the renderer never sends git arguments) --
    gitStatus: () => call<GitStatus>("GET", "/v1/git/status"),
    sandboxReport: () => call<SandboxReport>("GET", "/v1/sandbox"),
    gitDiff: (path: string, staged: boolean) => call<GitDiff>("GET", `/v1/git/diff?path=${enc(path)}&staged=${staged ? 1 : 0}`),
    gitStage: (paths: string[]) => call<{ staged: string[] }>("POST", "/v1/git/stage", { paths }),
    gitUnstage: (paths: string[]) => call<{ unstaged: string[] }>("POST", "/v1/git/unstage", { paths }),
    gitDiscard: (paths: string[]) => call<{ discarded: string[] }>("POST", "/v1/git/discard", { paths, confirm: true }),
    gitCommit: (message: string) => call<{ committed: boolean; sha: string; summary: string }>("POST", "/v1/git/commit", { message }),
    gitFetch: () => call<{ fetched: string; output: string }>("POST", "/v1/git/fetch", {}),
    gitPull: () => call<{ pulled: boolean; output: string }>("POST", "/v1/git/pull", {}),
    gitPush: (setUpstream = false) => call<{ pushed: boolean; output: string }>("POST", "/v1/git/push", { set_upstream: setUpstream }),
    deleteSession: (id: string) => call<{ deleted: boolean }>("DELETE", `/v1/sessions/${enc(id)}`),
  };
}

export type CoreClient = ReturnType<typeof createCoreClient>;

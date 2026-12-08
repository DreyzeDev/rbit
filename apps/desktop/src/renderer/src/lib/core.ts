import type { ApiRequest, ApiResponse } from "@shared/types";
import type { CoreStatus, ModelsInfo, SessionDetail, SessionSummary, TerminalInfo, TurnRequest } from "@shared/core-types";
import { streamBus, type StreamHandler } from "./streamBus";

type Transport = (req: ApiRequest) => Promise<ApiResponse>;

export class CoreError extends Error {
  constructor(message: string, readonly status: number) {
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
    if (res.status < 200 || res.status >= 300) throw new CoreError(errorText(res.body, res.status), res.status);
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
    deleteSession: (id: string) => call<{ deleted: boolean }>("DELETE", `/v1/sessions/${enc(id)}`),
  };
}

export type CoreClient = ReturnType<typeof createCoreClient>;

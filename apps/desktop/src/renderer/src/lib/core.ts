import type { ApiRequest, ApiResponse } from "@shared/types";
import type { SessionDetail, SessionSummary } from "@shared/core-types";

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
export function createCoreClient(projectId: string, transport: Transport = (r) => window.rbit.api(r)) {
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
    createSession: (title = "New session") => call<SessionDetail>("POST", "/v1/sessions", { title }),
    renameSession: (id: string, title: string) => call<{ ok: boolean }>("POST", `/v1/sessions/${enc(id)}/rename`, { title }),
    archiveSession: (id: string, archived: boolean) => call<{ ok: boolean }>("POST", `/v1/sessions/${enc(id)}/archive`, { archived }),
    deleteSession: (id: string) => call<{ deleted: boolean }>("DELETE", `/v1/sessions/${enc(id)}`),
  };
}

export type CoreClient = ReturnType<typeof createCoreClient>;

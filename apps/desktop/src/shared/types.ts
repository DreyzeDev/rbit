// Typed contract between the Electron main process and the renderer.
// The renderer never sees a sidecar port or bearer token: every request to the
// RBit core goes through the main process.

export interface Project {
  id: string;
  path: string;
  name: string;
  pinned: boolean;
  lastOpened: number; // epoch ms
}

export type SidecarState = "stopped" | "starting" | "ready" | "failed";

export interface SidecarStatus {
  projectId: string;
  state: SidecarState;
  error?: string;
  version?: string;
  /** The core stopped on its own (not because Desktop stopped it). */
  crashed?: boolean;
  /** Desktop is starting it again; an interrupted task is NOT resumed. */
  restarting?: boolean;
}

export interface CoreProbe {
  ok: boolean;
  python?: string;
  version?: string;
  error?: string;
}

export interface ApiRequest {
  projectId: string;
  method: "GET" | "POST" | "DELETE";
  path: string; // must start with /v1/
  body?: unknown;
}

export interface ApiResponse {
  status: number;
  body: unknown;
}

/** One NDJSON event from POST /v1/turns, passed through untouched. */
export interface StreamEvent {
  streamId: string;
  event: Record<string, unknown> | null; // null = stream finished
  error?: string;
}

export interface RbitBridge {
  platform: NodeJS.Platform;
  probeCore(): Promise<CoreProbe>;
  projects: {
    list(): Promise<Project[]>;
    pickAndAdd(): Promise<Project | null>;
    setPinned(id: string, pinned: boolean): Promise<Project[]>;
    remove(id: string): Promise<Project[]>;
    touch(id: string): Promise<Project[]>;
  };
  openExternal(url: string): Promise<void>;
  /** Native file picker in the project; files outside the project are returned in `rejected`. */
  pickFiles(projectId: string): Promise<{ files: string[]; rejected: string[] }>;
  sidecar: {
    start(projectId: string): Promise<SidecarStatus>;
    stop(projectId: string): Promise<void>;
    status(projectId: string): Promise<SidecarStatus>;
    /** Pushed when a core stops unexpectedly, is restarted, or fails to restart. */
    onStatus(cb: (s: SidecarStatus) => void): () => void;
  };
  api(req: ApiRequest): Promise<ApiResponse>;
  stream: {
    open(req: ApiRequest): Promise<string>;
    abort(streamId: string): Promise<void>;
    onEvent(cb: (e: StreamEvent) => void): () => void;
  };
  /** The `shell_sandbox` mode new cores start with. `source` says where it comes from; an environment value wins over the saved one. */
  sandbox: {
    getMode(): Promise<{ mode: "off" | "auto" | "strict"; source: "environment" | "settings" | "default" }>;
    setMode(mode: "off" | "auto" | "strict"): Promise<{ mode: "off" | "auto" | "strict"; source: "environment" | "settings" | "default" }>;
  };
  theme: {
    get(): Promise<"light" | "dark" | "system">;
    set(t: "light" | "dark" | "system"): Promise<void>;
    resolved(): Promise<"light" | "dark">;
  };
}

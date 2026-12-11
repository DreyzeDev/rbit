import { contextBridge, ipcRenderer } from "electron";
import type { ApiRequest, RbitBridge, SidecarStatus, StreamEvent } from "../shared/types";

const invoke = <T>(channel: string, ...args: unknown[]): Promise<T> => ipcRenderer.invoke(channel, ...args);

const bridge: RbitBridge = {
  platform: process.platform,
  probeCore: () => invoke("core:probe"),
  projects: {
    list: () => invoke("projects:list"),
    pickAndAdd: () => invoke("projects:pick"),
    setPinned: (id, pinned) => invoke("projects:pin", id, pinned),
    remove: (id) => invoke("projects:remove", id),
    touch: (id) => invoke("projects:touch", id),
  },
  openExternal: (url) => invoke("shell:openExternal", url),
  pickFiles: (projectId) => invoke("files:pick", projectId),
  sidecar: {
    start: (id) => invoke("sidecar:start", id),
    stop: (id) => invoke("sidecar:stop", id),
    status: (id) => invoke("sidecar:status", id),
    onStatus: (cb) => {
      const fn = (_: unknown, s: SidecarStatus) => cb(s);
      ipcRenderer.on("sidecar:status-event", fn);
      return () => ipcRenderer.removeListener("sidecar:status-event", fn);
    },
  },
  api: (req: ApiRequest) => invoke("api:request", req),
  stream: {
    open: (req: ApiRequest) => invoke("stream:open", req),
    abort: (id) => invoke("stream:abort", id),
    onEvent: (cb) => {
      const fn = (_: unknown, e: StreamEvent) => cb(e);
      ipcRenderer.on("stream:event", fn);
      return () => ipcRenderer.removeListener("stream:event", fn);
    },
  },
  sandbox: {
    getMode: () => invoke("sandbox:getMode"),
    setMode: (mode) => invoke("sandbox:setMode", mode),
  },
  theme: {
    get: () => invoke("theme:get"),
    set: (t) => invoke("theme:set", t),
    resolved: () => invoke("theme:resolved"),
  },
};

contextBridge.exposeInMainWorld("rbit", bridge);

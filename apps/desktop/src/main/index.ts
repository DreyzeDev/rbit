import { app, BrowserWindow, dialog, ipcMain, nativeTheme, shell } from "electron";
import { randomUUID } from "node:crypto";
import { existsSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import type { ApiRequest } from "../shared/types";
import { relativeInside } from "./paths";
import { ProjectStore } from "./projects";
import { isShellSandboxMode, readSettings, resolveShellSandbox, writeSettings } from "./settings";
import { probeCore, SidecarManager } from "./sidecar";

type ThemePref = "light" | "dark" | "system";

const userData = app.getPath("userData");
// Python writes .pyc caches next to the code it imports. The installed app's resources folder may be read-only
// (Program Files, an AppImage mount) and must not be modified by running it, so the caches go to the user data folder.
if (!process.env.PYTHONPYCACHEPREFIX) process.env.PYTHONPYCACHEPREFIX = join(userData, "pycache");
const projects = new ProjectStore(join(userData, "projects.json"));
const settingsFile = join(userData, "settings.json");
const sidecars = new SidecarManager(
  (id) => projects.get(id),
  (s) => {
    if (win && !win.isDestroyed()) win.webContents.send("sidecar:status-event", s);
  },
  () => resolveShellSandbox(process.env.RBIT_SHELL_SANDBOX, readSettings(settingsFile).shellSandbox).mode,
);

function readTheme(): ThemePref {
  return readSettings(settingsFile).theme ?? "system";
}

function writeTheme(theme: ThemePref): void {
  writeSettings(settingsFile, { theme });
}

let win: BrowserWindow | null = null;

function isOwnPage(url: string): boolean {
  const dev = process.env.ELECTRON_RENDERER_URL;
  return dev ? url.startsWith(dev) : url.startsWith("file://");
}

function createWindow(): void {
  nativeTheme.themeSource = readTheme();
  win = new BrowserWindow({
    width: 1280,
    height: 820,
    minWidth: 900,
    minHeight: 560,
    show: false,
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#1a1a1c" : "#faf9f7",
    titleBarStyle: process.platform === "darwin" ? "hiddenInset" : "default",
    webPreferences: {
      preload: join(__dirname, "../preload/index.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });
  win.once("ready-to-show", () => win?.show());
  win.on("closed", () => (win = null));

  // The renderer blocks unload while there are unsaved editor changes; ask before the window or page goes away.
  win.webContents.on("will-prevent-unload", (event) => {
    if (!win) return;
    const choice = dialog.showMessageBoxSync(win, {
      type: "warning", buttons: ["Stay", "Discard changes and close"], defaultId: 0, cancelId: 0,
      title: "Unsaved changes", message: "You have unsaved changes in the editor.", detail: "If you close now, they are lost.",
    });
    if (choice === 1) event.preventDefault(); // preventDefault here means "ignore the beforeunload veto and proceed"
  });

  // The renderer may only ever show our own page; external links open in the OS browser.
  win.webContents.on("will-navigate", (e, url) => {
    if (!isOwnPage(url)) e.preventDefault();
  });
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) void shell.openExternal(url);
    return { action: "deny" };
  });

  if (process.env.ELECTRON_RENDERER_URL) void win.loadURL(process.env.ELECTRON_RENDERER_URL);
  else void win.loadFile(join(__dirname, "../renderer/index.html"));
}

function guard(event: Electron.IpcMainInvokeEvent): void {
  const url = event.senderFrame?.url ?? "";
  if (!isOwnPage(url)) throw new Error("untrusted IPC sender");
}

function handle<A extends unknown[], R>(channel: string, fn: (...args: A) => R | Promise<R>): void {
  ipcMain.handle(channel, (event, ...args) => {
    guard(event);
    return fn(...(args as A));
  });
}

function validRequest(r: ApiRequest): ApiRequest {
  if (!r || typeof r.projectId !== "string" || typeof r.path !== "string") throw new Error("bad request");
  if (!["GET", "POST", "DELETE"].includes(r.method)) throw new Error("bad method");
  return r;
}

function registerIpc(): void {
  handle("core:probe", () => probeCore());

  handle("projects:list", () => projects.list());
  handle("projects:pick", async () => {
    const res = await dialog.showOpenDialog(win!, { properties: ["openDirectory", "createDirectory"] });
    if (res.canceled || !res.filePaths[0]) return null;
    return projects.add(res.filePaths[0]);
  });
  handle("projects:pin", (id: string, pinned: boolean) => {
    projects.setPinned(String(id), !!pinned);
    return projects.list();
  });
  handle("projects:remove", (id: string) => {
    sidecars.stop(String(id));
    projects.remove(String(id));
    return projects.list();
  });
  handle("projects:touch", (id: string) => {
    projects.touch(String(id));
    return projects.list();
  });

  handle("files:pick", async (projectId: string) => {
    const project = projects.get(String(projectId));
    if (!project) throw new Error("unknown project");
    const res = await dialog.showOpenDialog(win!, { defaultPath: project.path, properties: ["openFile", "multiSelections"] });
    const files: string[] = [];
    const rejected: string[] = [];
    for (const f of res.canceled ? [] : res.filePaths) {
      const rel = relativeInside(project.path, f);
      if (rel) files.push(rel);
      else rejected.push(f);
    }
    return { files, rejected };
  });

  handle("shell:openExternal", (url: string) => {
    if (typeof url === "string" && /^https?:\/\//i.test(url)) return shell.openExternal(url);
    throw new Error("only http(s) links can be opened");
  });

  handle("sidecar:start", (id: string) => sidecars.start(String(id)));
  handle("sidecar:stop", (id: string) => sidecars.stop(String(id)));
  handle("sidecar:status", (id: string) => sidecars.status(String(id)));

  handle("api:request", (req: ApiRequest) => sidecars.api(validRequest(req)));
  handle("stream:open", (req: ApiRequest, ...rest: unknown[]) => {
    void rest;
    const r = validRequest(req);
    const streamId = randomUUID();
    const sender = win?.webContents;
    sidecars.openStream(streamId, r, (event, error) => {
      if (sender && !sender.isDestroyed()) sender.send("stream:event", { streamId, event, error });
    });
    return streamId;
  });
  handle("stream:abort", (streamId: string) => sidecars.closeStream(String(streamId)));

  handle("theme:get", () => readTheme());
  handle("theme:set", (t: ThemePref) => {
    const v: ThemePref = t === "light" || t === "dark" ? t : "system";
    writeTheme(v);
    nativeTheme.themeSource = v;
  });
  handle("sandbox:getMode", () => resolveShellSandbox(process.env.RBIT_SHELL_SANDBOX, readSettings(settingsFile).shellSandbox));
  handle("sandbox:setMode", (mode: unknown) => {
    if (!isShellSandboxMode(mode)) throw new Error("bad sandbox mode");
    writeSettings(settingsFile, { shellSandbox: mode });
    return resolveShellSandbox(process.env.RBIT_SHELL_SANDBOX, mode);
  });
  handle("theme:resolved", () => (nativeTheme.shouldUseDarkColors ? "dark" : "light"));
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    }
  });
  app.whenReady().then(() => {
    if (!existsSync(userData)) mkdirSync(userData, { recursive: true });
    registerIpc();
    createWindow();
    nativeTheme.on("updated", () => win?.webContents.send("theme:changed", nativeTheme.shouldUseDarkColors ? "dark" : "light"));
    app.on("activate", () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow();
    });
  });
  app.on("window-all-closed", () => {
    if (process.platform !== "darwin") app.quit();
  });
  // Child processes must never outlive the app.
  app.on("before-quit", () => sidecars.stopAll());
  process.on("exit", () => sidecars.stopAll());
}

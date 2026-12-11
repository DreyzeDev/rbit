import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { randomBytes } from "node:crypto";
import { createServer } from "node:net";
import http from "node:http";
import type { ApiRequest, ApiResponse, CoreProbe, Project, SidecarStatus } from "../shared/types";
import { NdjsonParser } from "./ndjson";
import { RestartPolicy } from "./restartPolicy";

// Drop '' and '.' from sys.path first so a rbit/ folder or json.py inside the user's
// project can never shadow the real code (same guard the CLI desktop prototype uses).
// argv[1] is the folder of the core bundled with the installed app ("" in a development checkout, where rbit is
// installed in the interpreter); it is put on the path *after* the cleanup, and never read from the environment.
const BOOT =
  "import sys, runpy; sys.path[:] = [p for p in sys.path if p not in ('', '.')]; " +
  "core = sys.argv.pop(1); core and sys.path.insert(0, core); " +
  "runpy.run_module('rbit.cli', run_name='__main__', alter_sys=True)";

/** The Python package folder shipped inside the installed app (resources/core), or "" when running from source. */
export function bundledCoreDir(): string {
  const resources = (process as NodeJS.Process & { resourcesPath?: string }).resourcesPath;
  if (!resources) return "";
  const dir = join(resources, "core");
  return existsSync(join(dir, "rbit", "__init__.py")) ? dir : "";
}

function pythonCandidates(): string[] {
  const fromEnv = process.env.RBIT_PYTHON;
  const list = process.platform === "win32" ? ["python", "py"] : ["python3", "python"];
  return fromEnv ? [fromEnv, ...list] : list;
}

/** `-I` makes Python ignore PYTHONPYCACHEPREFIX, so the cache folder chosen by the main process is passed as an option. */
function pycacheArgs(): string[] {
  const prefix = process.env.PYTHONPYCACHEPREFIX;
  return prefix ? ["-X", `pycache_prefix=${prefix}`] : [];
}

/** Finds an interpreter that can import rbit. */
export function probeCore(): CoreProbe {
  const core = bundledCoreDir();
  for (const py of pythonCandidates()) {
    const r = spawnSync(
      py,
      [
        "-I",
        ...pycacheArgs(),
        "-c",
        "import sys; sys.argv[1] and sys.path.insert(0, sys.argv[1]); " +
          "import rbit; print(rbit.__version__ if hasattr(rbit,'__version__') else '?')",
        core,
      ],
      { encoding: "utf8", timeout: 15000 },
    );
    if (r.status === 0) return { ok: true, python: py, version: r.stdout.trim() };
  }
  return {
    ok: false,
    error: core
      ? "Python 3.10 or newer was not found. RBit Desktop bundles its core but needs a Python interpreter: install Python 3.10+ (python.org) or set RBIT_PYTHON."
      : "Python 3.10+ with the rbit package was not found. Install it with `pip install rbit` or set RBIT_PYTHON.",
  };
}

function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const s = createServer();
    s.once("error", reject);
    s.listen(0, "127.0.0.1", () => {
      const { port } = s.address() as { port: number };
      s.close(() => resolve(port));
    });
  });
}

interface Entry {
  child: ChildProcess;
  port: number;
  token: string;
  status: SidecarStatus;
}

function killTree(child: ChildProcess): void {
  if (child.exitCode !== null || !child.pid) return;
  try {
    if (process.platform === "win32") spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"]);
    else child.kill("SIGTERM");
  } catch {
    /* already gone */
  }
}

/** One `rbit serve` process per project; all traffic goes through the main process. */
export class SidecarManager {
  private entries = new Map<string, Entry>();
  private starting = new Map<string, Promise<SidecarStatus>>();
  private streams = new Map<string, http.ClientRequest>();

  private policies = new Map<string, RestartPolicy>();
  private quitting = false;

  constructor(
    private readonly resolveProject: (id: string) => Project | undefined,
    private readonly onStatus: (s: SidecarStatus) => void = () => undefined,
    /** The `shell_sandbox` mode a core is started with (read at each start, so a changed setting applies to the next start). */
    private readonly shellSandbox: () => string = () => process.env.RBIT_SHELL_SANDBOX || "auto",
  ) {}

  status(projectId: string): SidecarStatus {
    return this.entries.get(projectId)?.status ?? { projectId, state: "stopped" };
  }

  start(projectId: string): Promise<SidecarStatus> {
    const live = this.entries.get(projectId);
    if (live && live.status.state === "ready") return Promise.resolve(live.status);
    const pending = this.starting.get(projectId);
    if (pending) return pending;
    const p = this.doStart(projectId).finally(() => this.starting.delete(projectId));
    this.starting.set(projectId, p);
    return p;
  }

  private async doStart(projectId: string): Promise<SidecarStatus> {
    const project = this.resolveProject(projectId);
    if (!project) return { projectId, state: "failed", error: "unknown project" };
    const probe = probeCore();
    if (!probe.ok || !probe.python) return { projectId, state: "failed", error: probe.error };

    const port = await freePort();
    const token = randomBytes(24).toString("base64url");
    const child = spawn(probe.python, ["-I", ...pycacheArgs(), "-c", BOOT, bundledCoreDir(), "serve", "--port", String(port), "-d", project.path], {
      cwd: project.path,
      env: {
        ...process.env,
        PYTHONUNBUFFERED: "1",
        RBIT_SERVER_TOKEN: token,
        RBIT_PARENT_PID: String(process.pid), // the core stops itself if this app dies without cleaning up (crash, kill -9)
        RBIT_APPROVALS: "1", // every shell command is confirmed by the user
        RBIT_SHELL_SANDBOX: this.shellSandbox(),
      },
      stdio: ["ignore", "ignore", "pipe"],
    });
    const entry: Entry = { child, port, token, status: { projectId, state: "starting" } };
    this.entries.set(projectId, entry);
    let stderrTail = "";
    child.stderr?.on("data", (d) => {
      stderrTail = (stderrTail + String(d)).slice(-2000);
    });
    child.on("error", (e) => {
      entry.status = { projectId, state: "failed", error: e.message };
    });
    child.on("exit", (code) => {
      if (this.entries.get(projectId) === entry) {
        const wasReady = entry.status.state === "ready";
        entry.status =
          entry.status.state === "ready" || entry.status.state === "starting"
            ? { projectId, state: "stopped", error: code ? `exited with code ${code}\n${stderrTail}` : undefined }
            : entry.status;
        this.entries.delete(projectId);
        if (wasReady && !this.quitting) this.recover(projectId, entry.status.error);
      }
    });

    const deadline = Date.now() + 25000;
    while (Date.now() < deadline) {
      if (child.exitCode !== null) {
        return (entry.status = { projectId, state: "failed", error: stderrTail || `exited with code ${child.exitCode}` });
      }
      const res = await this.rawRequest(entry, "GET", "/v1/status").catch(() => null);
      if (res && res.status === 200) {
        return (entry.status = { projectId, state: "ready", version: probe.version });
      }
      await new Promise((r) => setTimeout(r, 250));
    }
    killTree(child);
    this.entries.delete(projectId);
    return { projectId, state: "failed", error: "core did not become ready in time" };
  }

  /** The core died by itself. Tell the window, and start it again unless it keeps crashing. */
  private recover(projectId: string, error?: string): void {
    const policy = this.policies.get(projectId) ?? new RestartPolicy();
    this.policies.set(projectId, policy);
    if (!policy.allow(Date.now())) {
      this.onStatus({ projectId, state: "failed", crashed: true, error: `The core keeps stopping.${error ? `\n${error}` : ""}` });
      return;
    }
    this.onStatus({ projectId, state: "starting", crashed: true, restarting: true, error });
    setTimeout(() => {
      if (this.quitting || this.entries.has(projectId)) return;
      void this.start(projectId).then((s) => this.onStatus(s.state === "ready" ? { ...s, crashed: true } : { ...s, crashed: true }));
    }, 800);
  }

  stop(projectId: string): void {
    const e = this.entries.get(projectId);
    if (!e) return;
    this.entries.delete(projectId);
    killTree(e.child);
  }

  stopAll(): void {
    this.quitting = true;
    for (const id of [...this.entries.keys()]) this.stop(id);
    for (const r of this.streams.values()) r.destroy();
    this.streams.clear();
  }

  private rawRequest(e: Entry, method: string, path: string, body?: unknown): Promise<ApiResponse> {
    return new Promise((resolve, reject) => {
      const data = body === undefined ? undefined : Buffer.from(JSON.stringify(body));
      const req = http.request(
        {
          host: "127.0.0.1",
          port: e.port,
          path,
          method,
          timeout: 30000,
          headers: {
            Authorization: `Bearer ${e.token}`,
            ...(data ? { "Content-Type": "application/json", "Content-Length": data.length } : {}),
          },
        },
        (res) => {
          const chunks: Buffer[] = [];
          res.on("data", (c) => chunks.push(c));
          res.on("end", () => {
            const text = Buffer.concat(chunks).toString("utf8");
            let parsed: unknown = text;
            try {
              parsed = text ? JSON.parse(text) : null;
            } catch {
              /* non-JSON body is returned as text */
            }
            resolve({ status: res.statusCode ?? 0, body: parsed });
          });
        },
      );
      req.on("error", reject);
      req.on("timeout", () => req.destroy(new Error("request timed out")));
      if (data) req.write(data);
      req.end();
    });
  }

  private ready(req: ApiRequest): Entry {
    if (!req.path.startsWith("/v1/")) throw new Error("only /v1/ paths are allowed");
    const e = this.entries.get(req.projectId);
    if (!e || e.status.state !== "ready") throw new Error("core is not running for this project");
    return e;
  }

  api(req: ApiRequest): Promise<ApiResponse> {
    return this.rawRequest(this.ready(req), req.method, req.path, req.body);
  }

  /** Opens an NDJSON stream; events are delivered through `emit`, `null` marks the end. */
  openStream(
    streamId: string,
    req: ApiRequest,
    emit: (event: Record<string, unknown> | null, error?: string) => void,
  ): void {
    const e = this.ready(req);
    const data = req.method === "GET" ? null : Buffer.from(JSON.stringify(req.body ?? {})); // a GET carries no body
    const parser = new NdjsonParser();
    const r = http.request(
      {
        host: "127.0.0.1",
        port: e.port,
        path: req.path,
        method: req.method,
        headers: { Authorization: `Bearer ${e.token}`, ...(data ? { "Content-Type": "application/json", "Content-Length": data.length } : {}) },
      },
      (res) => {
        if ((res.statusCode ?? 0) >= 400) {
          const chunks: Buffer[] = [];
          res.on("data", (c) => chunks.push(c));
          res.on("end", () => {
            this.streams.delete(streamId);
            emit(null, Buffer.concat(chunks).toString("utf8") || `HTTP ${res.statusCode}`);
          });
          return;
        }
        res.setEncoding("utf8");
        res.on("data", (c: string) => parser.push(c).forEach((ev) => emit(ev)));
        res.on("end", () => {
          parser.flush().forEach((ev) => emit(ev));
          this.streams.delete(streamId);
          emit(null);
        });
        res.on("error", (err) => {
          this.streams.delete(streamId);
          emit(null, err.message);
        });
      },
    );
    r.on("error", (err) => {
      if (this.streams.delete(streamId)) emit(null, err.message);
    });
    this.streams.set(streamId, r);
    if (data) r.write(data);
    r.end();
  }

  /** Closes the client side only; stopping the agent itself is `POST /v1/sessions/{id}/abort`. */
  closeStream(streamId: string): void {
    this.streams.get(streamId)?.destroy();
    this.streams.delete(streamId);
  }
}

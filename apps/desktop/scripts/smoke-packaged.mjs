// Smoke test of the PACKAGED app (release/<platform>-unpacked), not the development build:
//   1. the package contains no development leftovers or secrets,
//   2. it starts, opens a project, and its bundled core answers (the core comes from resources/core, not from a
//      development checkout: RBIT_PYTHON and PYTHONPATH are removed from the environment),
//   3. closing the app leaves no core process behind.
// Needs `npm run package` first, a Python 3.10+ on PATH, and a display on Linux (xvfb-run).
import { existsSync, mkdirSync, mkdtempSync, readdirSync, realpathSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve, dirname } from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { _electron as electron } from "playwright";

const app = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const release = join(app, "release");
const failures = [];
const ok = (cond, msg) => {
  console.log(`${cond ? "ok  " : "FAIL"} - ${msg}`);
  if (!cond) failures.push(msg);
};

function findPackage() {
  if (process.platform === "linux") return { dir: join(release, "linux-unpacked"), exe: join(release, "linux-unpacked", "rbit-desktop") };
  if (process.platform === "win32") return { dir: join(release, "win-unpacked"), exe: join(release, "win-unpacked", "RBit Desktop.exe") };
  for (const d of readdirSync(release).filter((n) => n.startsWith("mac"))) {
    const bundle = join(release, d, "RBit Desktop.app");
    if (existsSync(bundle)) return { dir: bundle, exe: join(bundle, "Contents", "MacOS", "RBit Desktop"), resources: join(bundle, "Contents", "Resources") };
  }
  throw new Error("no packaged app found: run `npm run package` first");
}
const pkg = findPackage();
const resources = pkg.resources ?? join(pkg.dir, "resources");
ok(existsSync(pkg.exe), `packaged executable exists (${pkg.exe})`);
if (process.platform !== "win32") ok((statSync(pkg.exe).mode & 0o111) !== 0, "the executable has its execute permission");

// ---- 1. contents
const walk = (dir, out = []) => {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) walk(p, out);
    else out.push(p);
  }
  return out;
};
const core = join(resources, "core");
ok(existsSync(join(core, "rbit", "__init__.py")), "resources/core/rbit is shipped");
const coreFiles = walk(core).map((p) => p.slice(core.length + 1).replace(/\\/g, "/"));
const bad = /(^|\/)(\.env[^/]*|\.rbit|\.git|tests?|.*\.pem|id_rsa[^/]*|.*\.key|credentials[^/]*)$/i;
// certifi/cacert.pem is the public CA list httpx needs, not a private key
ok(!coreFiles.some((f) => /(^|\/)\.env/.test(f) || /\.rbit(\/|$)/.test(f) || (/\.(pem|key|p12|pfx)$/i.test(f) && f !== "certifi/cacert.pem")), "no .env / .rbit / private-key file inside resources/core");
ok(!coreFiles.some((f) => f.startsWith("rbit/") && /(^|\/)__pycache__\//.test(f)), "no compiled caches of the core");
ok(!existsSync(join(resources, "app-update.yml")), "no auto-update configuration is shipped (there is no auto-update)");
const asar = spawnSync(process.execPath, [join(app, "node_modules", "@electron", "asar", "bin", "asar.js"), "list", join(resources, "app.asar")], { encoding: "utf8" });
if (asar.status === 0) {
  const names = asar.stdout.split(/\r?\n/);
  const own = names.filter((n) => !/[\\/]node_modules[\\/]/.test(n));
  ok(!names.some((n) => /(^|[\\/])(\.env[^\\/]*|.*\.pem|\.rbit)$/i.test(n)) && !own.some((n) => /^[\\/]src([\\/]|$)/.test(n)), "app.asar holds the built app (out/) and its dependencies, not this project's sources or any secret");
} else console.log("note - could not list app.asar:", asar.stderr.trim().slice(0, 120));

// ---- 2. start, open a project, talk to the core
const project = realpathSync(mkdtempSync(join(tmpdir(), "rbit-smoke-proj-")));
mkdirSync(join(project, ".rbit"));
writeFileSync(join(project, "hello.py"), "print('hello from the packaged app')\n");
const userData = mkdtempSync(join(tmpdir(), "rbit-smoke-ud-"));
const env = { ...process.env, RBIT_SERVER_TOKEN: "" };
delete env.RBIT_PYTHON;
delete env.PYTHONPATH;
const t0 = Date.now();
const electronApp = await electron.launch({
  executablePath: pkg.exe,
  args: [...(process.platform === "linux" ? ["--no-sandbox"] : []), `--user-data-dir=${userData}`],
  env,
});
const page = await electronApp.firstWindow();
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
await page.waitForSelector("text=What should we build?", { timeout: 60000 });
ok(true, `the packaged app shows its first screen (${Date.now() - t0} ms)`);
const info = await electronApp.evaluate(({ app: a }) => ({ packaged: a.isPackaged, resources: process.resourcesPath, name: a.getName(), version: a.getVersion() }));
ok(info.packaged === true, "app.isPackaged is true");
ok(resolve(info.resources) === resolve(resources), "it runs from the packaged resources folder");
await electronApp.evaluate(({ dialog }, p) => {
  dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [p] });
}, project);
await page.click("button:has-text('Open folder…')");
await page.waitForSelector("textarea[aria-label='Task']:not([disabled])", { timeout: 90000 });
ok(true, "a project opened and its bundled core answered (the composer is enabled)");
const probe = await page.evaluate(() => window.rbit?.probeCore?.() ?? null).catch(() => null);
if (probe) ok(probe.ok === true && !!probe.version, `probe: Python ${probe.python}, core ${probe.version}`);
const coreProcs = () => {
  if (process.platform === "win32") return [];
  const r = spawnSync("ps", ["-eo", "pid,args"], { encoding: "utf8" });
  return r.stdout.split("\n").filter((l) => l.includes("rbit.cli") && l.includes(project));
};
if (process.platform !== "win32") {
  const live = coreProcs();
  ok(live.length === 1, "exactly one core process runs for the project");
  ok(live.length === 1 && live[0].includes(join(resources, "core")), "that core was started from resources/core");
}
// the Code page: explorer lists the file and Monaco (a lazily loaded chunk with its workers) opens it from the asar
await page.click("button.nav__item:has-text('Code')");
await page.waitForSelector("[data-testid='tree-hello.py'] .tree__main", { timeout: 30000 });
await page.click("[data-testid='tree-hello.py'] .tree__main");
await page.waitForFunction(() => /hello[\s\u00a0]+from/.test(document.querySelector(".monaco-editor .view-lines")?.textContent || ""), null, { timeout: 60000 });
ok(true, "the explorer lists a file and Monaco opens it");
ok(errors.length === 0, `no page errors ${errors.length ? JSON.stringify(errors) : ""}`);

// ---- 3. quit
await electronApp.close();
await new Promise((r) => setTimeout(r, 3000));
if (process.platform !== "win32") ok(coreProcs().length === 0, "closing the app left no core process behind");
ok(!walk(core).some((f) => /__pycache__/.test(f)), "running the app did not write anything into its own resources folder");
console.log(failures.length ? `SMOKE FAILED (${failures.length})` : "SMOKE OK");
process.exit(failures.length ? 1 : 0);

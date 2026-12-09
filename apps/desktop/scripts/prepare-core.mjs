// Builds build/core: the rbit Python package plus its (pure-Python) dependencies, shipped inside the app as
// resources/core. The app still needs a Python 3.10+ interpreter; it does not bundle one.
//
//   node scripts/prepare-core.mjs            (uses $RBIT_BUILD_PYTHON or python3 / python / py)
//
// Nothing outside build/core is written. The result records which Python built it and whether any dependency
// is a compiled extension (then the bundle only fits that OS/architecture/Python minor version, which is why
// every platform builds its own package on its own runner).
import { cpSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const app = resolve(here, "..");
const repo = resolve(app, "..", "..");
const out = join(app, "build", "core");

const py = [process.env.RBIT_BUILD_PYTHON, "python3", "python", "py"].filter(Boolean).find((c) => {
  const r = spawnSync(c, ["-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"]);
  return r.status === 0;
});
if (!py) throw new Error("prepare-core: Python 3.10+ not found (set RBIT_BUILD_PYTHON)");

const toml = readFileSync(join(repo, "pyproject.toml"), "utf8");
const block = /^dependencies\s*=\s*\[([\s\S]*?)\]/m.exec(toml);
if (!block) throw new Error("prepare-core: no [project] dependencies in pyproject.toml");
const deps = [...block[1].matchAll(/"([^"]+)"/g)].map((m) => m[1]);
// backports that dependencies need on Python 3.10 only (pip resolves markers for the interpreter that builds the bundle)
const backports = ["exceptiongroup", "typing_extensions"];
if (!deps.length) throw new Error("prepare-core: empty dependency list");

rmSync(out, { recursive: true, force: true });
mkdirSync(out, { recursive: true });
const pip = spawnSync(py, ["-m", "pip", "install", "--target", out, "--no-compile", "--disable-pip-version-check", "--no-input", ...deps, ...backports], { stdio: "inherit" });
if (pip.status !== 0) throw new Error("prepare-core: pip install of the dependencies failed");
rmSync(join(out, "bin"), { recursive: true, force: true }); // console-script launchers pip writes next to the packages

cpSync(join(repo, "rbit"), join(out, "rbit"), {
  recursive: true,
  filter: (src) => !/(^|[\\/])(__pycache__|\.pytest_cache)([\\/]|$)/.test(src) && !src.endsWith(".pyc"),
});

const native = [];
const walk = (dir) => {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p);
    else if (/\.(so|pyd|dylib)(\.|$)/.test(name)) native.push(p.slice(out.length + 1));
  }
};
walk(out);
const version = spawnSync(py, ["-c", "import sys, platform; print(sys.version.split()[0], platform.machine())"], { encoding: "utf8" }).stdout.trim();
writeFileSync(join(out, "BUILD-INFO.json"), JSON.stringify({ builtWith: version, dependencies: deps, nativeExtensions: native }, null, 2));
console.log(`prepare-core: ${deps.length} dependencies + rbit -> ${out}; built with Python ${version}; native extensions: ${native.length}`);
if (native.length) console.warn("prepare-core: the bundle contains compiled extensions, so it only fits this OS/architecture/Python version");

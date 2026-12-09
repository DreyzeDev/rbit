# Phase 8 validation: what was run, where, and what it showed

Every number below was produced on **one machine**: Ubuntu 24.04.5 LTS, kernel 6.18.44 (Firecracker microVM), **x86-64**,
4 vCPU, 16 GB, running as root in a container; Python 3.13.18, Node 22.23, Electron 33.4.11 under `xvfb`, bubblewrap 0.9.0,
Landlock ABI 7. Nothing here is evidence for Windows, macOS or ARM64.

## Test results (Linux x86-64, this machine)

| Suite | Passed | Failed | Skipped | Notes |
|---|---|---|---|---|
| `pytest -q` (full) | 1360 | 0 | 24 | skips are Windows/macOS-only tests, a missing optional package (`cryptography`, `playwright`) and a non-root-user test; reasons are printed by `-rs` |
| Vitest (full Desktop suite) | 130 | 0 | 2 | node environment |
| `tsc` node + web | clean | | | |
| `electron-vite build` | ok | | | |
| `ruff` (CI selection `F,E9,B,PLE`) / `mypy` (changed modules) | clean | | | |
| Linux sandbox: `rbit sandbox check` (bubblewrap) | 20 / 20 | 0 | | includes "cannot ptrace" |
| Real Electron + real Core: Phase 4 (stop/restart), Phase 6 (git/undo), Phase 7 (recovery), terminal, **kill -9 of the app** | all pass | | | the terminal suite had two timing races in the *test script* (asserting before the UI updated); the script now waits, 5/5 green afterwards |
| Packaged app smoke (`npm run smoke:packaged`) | all checks pass (3 runs) | | | see "Packaging" |

One real problem found while running the suites: after packaging, `pytest` collected `certifi/tests` from the build output
(`apps/desktop/build`, `release`) and imported the bundled older copy of `rbit`, failing 6 unrelated tests. Fixed by
`testpaths = ["tests"]` + `norecursedirs` in `pyproject.toml`; the full suite is green again.

## Linux sandbox

**bubblewrap (verified here).** `rbit sandbox check` = 20/20: workspace read/write works; no read/write outside; no `$HOME`,
`~/.rbit`; no network; environment not inherited; project `.rbit` unreadable/unwritable; git hooks not plantable; symlink
escape denied; no foreign unix sockets; `/etc/shadow` unreadable; parent process invisible; own pid namespace; no ptrace.
Terminal lifecycle, cancellation cleanup and Core-shutdown cleanup were verified in Phase 7 (`tests/test_phase7_sandbox.py`,
`tests/test_turn_lifecycle.py`, real Electron) and still pass.

**Landlock launcher: not executed.** `landlock_available()` is false here: the launcher builds a user + pid namespace and
mounts a fresh `/proc`; this VM answers `mount proc: Operation not permitted` (`python rbit/sandbox/_linux_exec.py --probe`).
This is a restriction of the environment, not something the code can or should work around; the launcher exits 126 with
the reason and **does not run the command** (`test_launcher_that_cannot_confine_does_not_run_the_command`), and
`strict` never falls back to an unconfined shell (`test_strict_never_runs_unconfined_when_no_backend_exists`).

What *was* tested of the Landlock path: the kernel layer. `tests/test_phase8_linux.py` applies the launcher's own
`_apply_landlock` + `_apply_seccomp` in a throw-away child (kernel ABI 7) and probes it for real: write inside ok;
write/read outside, `../` traversal, rename and hard link out all denied; reads, writes and creates through file and
directory symlinks pointing outside all `EACCES`; TCP connect `EACCES` (ABI >= 4, otherwise the test skips with that
reason); `ptrace`, `mount`, `unshare(CLONE_NEWUSER)` `EPERM`. Mutation checks: skipping the seccomp call, or a wrong syscall
number, makes the tests fail.

**Reproducing the launcher test on a machine that can run it** (a normal desktop/VM, or a CI runner, not a container that
masks `/proc`):
```bash
python rbit/sandbox/_linux_exec.py --probe && echo "launcher works"      # exit 0 = usable
python -m rbit sandbox status && python -m rbit sandbox check            # backend: landlock, expect every line PASS
pytest -q -rs tests/test_phase8_linux.py tests/test_sandbox_isolation.py tests/test_phase7_sandbox.py
```
The `platform.yml` `core-linux` job runs exactly this on x86-64 and ARM64 runners.

**Architectures.** The launcher and the bubblewrap filter select the seccomp program from `uname -m` (`x86_64`, `aarch64`);
any other machine gets *no* program and the launcher still applies Landlock, no_new_privs and empty capabilities (documented,
tested: unknown machines return `None`, never another architecture's filter). The syscall numbers of both tables are compared
with the kernel headers, and both BPF programs are executed by an interpreter in the tests (see the capability report).
**Not run on an ARM64 kernel**; the arm64 CI job is the way to get that evidence.

## Windows

* **ConPTY terminals:** `rbit/conpty.py` + the Windows branch of `ptyterm.py`: pseudo-console, input/output, resize, exit
  code, Job Object (kill-on-close) for the whole process tree, one `ConPty` per terminal, environment filtered of `RBIT_*`
  credentials. **Written from the Win32 documentation and never executed on Windows.** It is therefore opt-in
  (`RBIT_EXPERIMENTAL_CONPTY=1`); without it the Core reports `supported: false`. Its pure logic (argument quoting,
  environment block, policy) is tested on Linux; six behavioural tests (`tests/test_conpty_windows.py`: command + exit code,
  secrets, resize, process-tree cleanup, independent terminals, strict refusal) are skipped off Windows with that reason and
  run in the `core-windows` CI job.
* **Sandbox:** ConPTY is not a sandbox and is not presented as one. A Windows terminal reports `sandboxed: false`; `strict`
  refuses to start one (403). Combining ConPTY with AppContainer needs `STARTUPINFOEX` with both a pseudo-console and a
  security-capabilities attribute; that was **not** attempted, because it cannot be tested here and a half-confined terminal
  would be worse than an explicit "not available". The agent's `bash` keeps its AppContainer + Job Object backend, **not
  re-run in Phase 8**.
* Never run: Windows 10/11 startup, packaging, NSIS installer, sidecar `taskkill /T` path.

## macOS

Unchanged and **unverified**: `sandbox-exec` with a generated Seatbelt profile has never been run on a Mac. Intel versus
Apple Silicon: the code has no architecture-specific branch; whether `sandbox-exec` behaves the same on both is unknown.
The `core-macos` CI job (Intel `macos-13`, Apple Silicon `macos-14`) runs `rbit sandbox check` and the real isolation tests.

## Process lifecycle (every execution path)

| Path | Cancellation / shutdown / crash | Status |
|---|---|---|
| Agent `bash` | Stop kills the command; SIGTERM of the Core cancels and waits; sandbox kills the tree | tested (Phase 7 + this phase) |
| `run_tests`, `profile` | run through `bash`: same | tested |
| Agent `terminal` tool | persistent shell closed with the executor | existing behaviour |
| Interactive terminals (PTY) | exit code reported, whole session killed, no orphans, bounded scrollback (512 KiB) | tested |
| **MCP servers (changed)** | now started in their own process group; close/shutdown signals the group, then SIGKILLs what is left (`npx server` and its children) | tested incl. a server and child that ignore SIGTERM |
| **App crash / `kill -9` (new)** | the Core watches `RBIT_PARENT_PID` and stops itself like Ctrl+C (cancel turns, close terminals) | tested with a real Electron `SIGKILL`: core and the terminal's background program were gone within 15 s |
| Sidecar crash | app restarts it (bounded policy) | tested (Phase 7) |
| Output buffering | terminal scrollback bounded; 50 MB through a PTY left 520 KB kept | measured |
| Windows / macOS | Job Object / process groups | not tested |

Not covered: a program that calls `setsid()` or daemonises itself out of its process group/session leaves on purpose and is
not tracked; background jobs of a *sandboxed* shell end with the thread that started them (bubblewrap `--die-with-parent`).

## Change-journal coverage

| Pathway | Journaled? |
|---|---|
| `write`, `edit`, `multi_edit`, `apply_patch`, `notebook` | yes, directly, with before/after |
| `bash` | yes, by observation (`ShellWatch`: project files that changed while it ran) |
| `run_tests`, `profile` | yes: they run through `bash` (test added; earlier notes said "not watched", which was wrong for these) |
| agent `terminal` tool (new) | yes, same observation, tool name `terminal` |
| MCP tools (new) | yes by observation under `mcp:<tool>`, **except** tools whose server declares `readOnlyHint` (a tool that only *sounds* read-only is still watched) |
| user edits in the editor | yes, source `user` |
| interactive terminals typed by the user | not the agent's changes; **not journaled** |
| background jobs (`bash background=true`) | only until the start call returns; later writes **not journaled** |
| files outside the project, `.git`, `.rbit`, dependency/cache folders, symlinks | not observed (stated in the coverage notes) |
| projects above the scan limit, or more changes than the cap in one command | listed as incomplete, never claimed complete |
| changes by another program during the same command | attributed to the command (cannot be told apart) |
| `lint --fix`, `lsp rename`, `git` tool mutations, `image_generate` and other tools that write | not separately observed; `git` and the formatter step are visible in the Git panel instead |

Observation limits are as in Phase 7: recoverable only when the original content was captured (size limits, never secret
files), conflicts with later user edits make undo refuse and change nothing, group undo is all-or-nothing, no snapshot
restore, no `git reset --hard`. Journal coverage is **not complete** and is not claimed to be.

## Performance (Linux x86-64, this machine, xvfb; `scripts/perf_check.py` and `e2e8_perf`)

Core, 20,000 files / 2,000 directories, 25 % modified (wall time, tracemalloc off):

| Workload | Time | Notes |
|---|---|---|
| tree of the project root / one directory | 2 ms / <1 ms | lazy, one directory per call |
| file-name search over 20,000 files | 0.48 s | stops at a scan cap |
| `git status` clean / 25 % modified | 0.05 s / 0.28 s | result capped at 5,000 files and flagged `truncated` |
| git diff sides of a 200,000-line file | 0.03 s | |
| 50 MB through a terminal PTY | 1.75 s | kept scrollback 520 KB |
| Core process peak RSS after all of the above | 56 MB | |

Desktop (real Electron):

| Measurement | Value |
|---|---|
| launch to first screen | 0.6–1.0 s |
| idle app RSS (all Electron processes, no project) | ~535 MB |
| open a project with 20,000 files until the composer is ready | 0.95 s |
| Code page: explorer visible | 0.4 s |
| 30 MB of terminal output until the prompt returns | 3.0 s |
| JS heap growth after that flood / app RSS growth | +1.1 MB / +24 MB |
| UI frame latency right after the flood | 5–20 ms |
| 30 sequential agent turns in one session | ~100 ms/turn; JS heap +1.5 MB |
| 12 project switches (two projects) | 0.42 s each; JS heap +0.1 MB; **2 Core processes** (one per project, not 14); app RSS +42 MB (second Core started) |
| processes left after closing the app | 0 |

No leak or unbounded buffer was found, so **no performance change was made**. Not measured: very long streaming
responses, many concurrent sessions over hours, repositories with hundreds of thousands of files, Monaco with very large
files, and anything on Windows/macOS. These figures describe this VM only.

## Packaging

* Added `electron-builder` configuration to `apps/desktop` (`npm run package` = unpacked app, `npm run dist` = installers,
  `npm run smoke:packaged`). The Core is shipped as `resources/core`: `rbit` + its pure-Python dependencies
  (`scripts/prepare-core.mjs`; it records any compiled extension and warns). **The interpreter is not bundled**: Python 3.10+
  must be installed.
* Real problems found by the smoke test and fixed: (1) the packaged app wrote `__pycache__` into its own `resources` folder
  (read-only on many installs) — caches now go to the user-data folder (`-X pycache_prefix`, because `-I` ignores the
  environment variable); (2) electron-builder generated an `app-update.yml` pointing at GitHub although the app has no
  updater — `publish` is disabled and the smoke test asserts the file is absent.
* Smoke test (Linux x64, unpacked build and **AppImage started once**): package contents free of `.env`/`.rbit`/private keys
  (`certifi/cacert.pem` is the public CA list), execute permission, `app.isPackaged`, runs from its resources, opens a project
  with `RBIT_PYTHON`/`PYTHONPATH` removed so the bundled core is used, Monaco opens a file from the asar, no page errors,
  no core left after quit. The AppImage was started under xvfb and stayed up; the full smoke was run on the unpacked build only.
* Not tested: Windows NSIS installer, macOS dmg, uninstall, upgrade-over-install, code signing (none; packages are unsigned).
* **Auto-update:** none exists and none was added.

## CI

`.github/workflows/platform.yml`: Linux x86-64 and ARM64 (sandbox self-test + isolation + lifecycle + full suite),
Windows (ConPTY + sandbox tests, full suite informational), macOS Intel and Apple Silicon (sandbox self-test + isolation,
full suite informational), and a desktop job on all three OSes (typecheck, Vitest, build, package, packaged smoke test).
**None of these jobs has run**; the YAML was written and only parsed here. Ubuntu 24.04 runners restrict unprivileged user
namespaces, so the Linux job sets `kernel.apparmor_restrict_unprivileged_userns=0` first (runner configuration, documented in
the file). No security test is skipped to make a job green; "informational" applies only to the full Python suites on
Windows/macOS, which had no CI before and are not baselined.

## Remaining limitations

* Only Linux x86-64 (bubblewrap) is verified. Landlock launcher, ARM64, Windows (terminals, sandbox, packaging), macOS
  (everything) have **no executed results**.
* Windows terminals are experimental, never sandboxed; no Windows terminal sandbox exists.
* Packages are unsigned; the interpreter is not bundled; installers other than the Linux AppImage were not built.
* Change journal is observation-based and incomplete (table above).
* Performance was measured on one VM with a synthetic project and a fake model; no long-session or huge-repository runs.
* A kernel/OS vulnerability defeats any sandbox backend.

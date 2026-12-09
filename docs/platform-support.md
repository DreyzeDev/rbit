# RBit Desktop — platform support

This page says what has been **tested**, on what, and what has not. A build that compiles is not a platform that
works, and a platform that works is not a platform that is isolated. Five different levels are kept apart:

| Level | Meaning |
|---|---|
| **L1 Compiles / packages** | The app builds and an installable package is produced. |
| **L2 Starts** | The packaged app starts, opens a project and talks to its bundled Core. |
| **L3 Runs without sandbox** | Agent, editor, Git, terminal and undo work with `shell_sandbox: off`. |
| **L4 Verified sandbox** | A real isolation backend was run on that platform and its self-test (`rbit sandbox check`) and isolation tests passed. |
| **L5 Fully tested** | L1–L4 plus the full test suites passed on that platform. |

"Verified" below always names the machine. Evidence is in [`docs/security/phase8-validation.md`](security/phase8-validation.md).

## Capability matrix (state at the end of Phase 8)

`✔ tested` = executed and passed in this project's validation. `◻ not tested` = no run exists (not "fails" — unknown).
`✖` = known not to work / deliberately unsupported.

| | Linux x86-64 | Linux ARM64 | Windows 10/11 | macOS Intel | macOS Apple Silicon |
|---|---|---|---|---|---|
| L1 builds / packages | ✔ tested (unpacked dir + AppImage; Electron 33, Ubuntu 24.04-class VM) | ◻ not tested (CI job defined) | ◻ not tested (CI job defined) | ◻ not tested (CI job defined) | ◻ not tested (CI job defined) |
| L2 packaged app starts, Core answers | ✔ tested (`npm run smoke:packaged`) | ◻ | ◻ | ◻ | ◻ |
| L3 runs without sandbox | ✔ tested (full pytest, Vitest, 4 real Electron e2e suites) | ◻ | ◻ | ◻ | ◻ |
| Sidecar start / restart / recovery | ✔ tested (real Electron) | ◻ | ◻ | ◻ | ◻ |
| Terminal (PTY / ConPTY) | ✔ PTY tested | ◻ PTY untested | **ConPTY implemented, opt-in, never executed on Windows** | ◻ PTY untested | ◻ PTY untested |
| Sandbox backend | bubblewrap ✔ **20/20 self-test**; Landlock launcher ◻ (this VM cannot start it — see below) | ◻ (seccomp tables validated against kernel headers, not executed on ARM) | AppContainer + Job Object code exists, ◻ not re-tested in Phase 8 | `sandbox-exec` code exists, ◻ never run on a Mac | same |
| L4 verified sandbox | **bubblewrap: yes** (this machine) | no | no | no | no |
| Terminal inside the sandbox | ✔ (bubblewrap, tested) | ◻ | **✖ never** (ConPTY is not a sandbox; `strict` refuses a terminal) | ◻ | ◻ |
| File ops, editor, diff | ✔ | ◻ | ◻ | ◻ | ◻ |
| Git panel | ✔ | ◻ | ◻ | ◻ | ◻ |
| Change journal | ✔ (see coverage below) | ◻ | ◻ | ◻ | ◻ |
| L5 fully tested | **no** — see "Remaining limitations" | no | no | no | no |

Only the **Linux x86-64** column contains executed results. Everything else is "the code exists and a CI job is
defined to test it" (`.github/workflows/platform.yml`); none of those jobs had run when this was written, so no other
platform is claimed.

### What the sandbox label means

The app shows **"Sandboxed (backend)"** only when `GET /v1/sandbox` reports an active backend for the running Core.
Otherwise it shows **"Not sandboxed"**, or "Shell blocked" when `shell_sandbox` is `strict` and no backend exists (the
agent's shell and terminals are then refused, never run unconfined). A Windows ConPTY terminal is always
"Not sandboxed". The terminal's own capability is reported separately under `terminals` in the same report.

## Runtime requirements

* **Python 3.10 or newer** on `PATH` (`python3` / `python` / `py`) or `RBIT_PYTHON`. The desktop package **bundles the
  RBit Core and its (pure-Python) dependencies** in `resources/core`; it does **not** bundle an interpreter.
* Linux: for a sandbox, a kernel with unprivileged user namespaces and either Landlock (5.13+) or `bubblewrap`
  (`apt install bubblewrap`). Ubuntu 24.04 restricts unprivileged user namespaces through AppArmor
  (`kernel.apparmor_restrict_unprivileged_userns=1`); `rbit sandbox check` then fails and tells you so.
* macOS: `sandbox-exec` (present on every macOS; deprecated by Apple).
* Windows 10 1809+ for ConPTY (terminals), AppContainer for the sandbox.
* Git on `PATH` for the Git panel.

## Install, upgrade, uninstall

There is **no auto-update** in RBit Desktop and none is shipped; no update server is contacted and the package carries
no update configuration. Updating means installing a newer package.

| | Install | Upgrade | Uninstall |
|---|---|---|---|
| Linux | `chmod +x "RBit Desktop-<v>.AppImage" && ./"RBit Desktop-<v>.AppImage"` (needs FUSE, or `--appimage-extract-and-run`) | replace the AppImage | delete the AppImage |
| Windows | run the NSIS installer (configured per-user with a selectable folder; installer not built or tested) | run the newer installer over it | "Apps → RBit Desktop → Uninstall" |
| macOS | open the `.dmg`, drag to Applications (unsigned: see below) | replace the app | drag to the Trash |

User data, kept on uninstall (delete by hand for a clean slate): the Electron user-data folder (`~/.config/RBit Desktop`
on Linux, `%APPDATA%\RBit Desktop` on Windows, `~/Library/Application Support/RBit Desktop` on macOS — projects list,
window state, bytecode caches) and `~/.rbit` (Core configuration, sessions). Windows sandbox ACL grants are recorded in
`~/.rbit/sandbox-grants.json`; run `rbit sandbox cleanup` **before** uninstalling to remove them.

Packages are **not code-signed or notarised** (no certificates are available to this project). Windows SmartScreen and
macOS Gatekeeper will warn; this is expected for these builds and is not hidden.

## Security model (one paragraph per boundary)

* **Core ⇄ app:** the app starts one Core per project on `127.0.0.1` with a random bearer token known only to the app;
  the token is not given to children. If the app dies without cleaning up, the Core notices (`RBIT_PARENT_PID`) and stops
  itself, closing terminals and cancelling the agent's commands.
* **Agent shell and MCP servers:** run through the sandbox backend when `shell_sandbox` is `auto`/`strict` and one exists.
  `strict` fails closed. With `off` (or `auto` without a backend) they run with your rights and the UI says so.
* **Terminals:** same backend as the agent shell on Linux/macOS. On Windows a terminal is never confined.
* **Files outside the project** are refused by the file tools; symlinks that leave the project are not followed.
* **Secrets:** `RBIT_*` credentials are removed from terminal and sandbox environments; secret files are never captured
  by the change journal.
* A kernel or OS vulnerability can defeat any of this; the sandbox narrows what a mistaken or hostile command can do and
  is not a hypervisor.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| "Python 3.10 or newer was not found" | Install Python 3.10+ and restart the app, or set `RBIT_PYTHON` to the interpreter. |
| Header says "Not sandboxed" on Linux | No backend. `rbit sandbox check` names the failing step. Install `bubblewrap`; on Ubuntu 24.04 allow user namespaces for it (`sysctl kernel.apparmor_restrict_unprivileged_userns=0`, or an AppArmor profile for `bwrap`). In containers the Landlock launcher cannot mount `/proc`; bubblewrap is used if it can run. |
| "Shell blocked: strict sandbox without a backend" | `shell_sandbox` is `strict` and there is no backend; fix the backend or set `auto`/`off` knowingly. |
| Windows: terminal "not available" | ConPTY is experimental: set `RBIT_EXPERIMENTAL_CONPTY=1` for the app. It is never sandboxed and `strict` refuses it. |
| Core "failed" right after start | The message shows the Core's stderr tail; usually a missing/old Python. |
| Packaged app on Linux: AppImage does not start | Missing FUSE: run with `--appimage-extract-and-run`; in a container add `--no-sandbox` (Chromium's own sandbox needs user namespaces too). |

## Known limitations

See "Remaining limitations" in [`docs/security/phase8-validation.md`](security/phase8-validation.md#remaining-limitations).

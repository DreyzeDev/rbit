# RBit Desktop — architecture decision

## Facts from the audit
- RBit Core is **Python 3.10+** (neither Rust nor Node). Agent engine, tools, MCP, sessions, audit and the
  OS sandbox (`rbit/sandbox`: Landlock/bwrap, AppContainer, Seatbelt) all live there, and `rbit serve`
  already exposes them over local HTTP + NDJSON streaming (bearer token, Origin checks, approvals).
- The sandbox launchers are Python (`sandbox.spawn` / `wrap_argv`). Anything that must run *inside* the
  sandbox has to be started by that code.
- Measured on Linux: one `rbit serve` sidecar ≈ **45 MB RSS** (idle). The Electron shell dominates memory;
  the sum of per-process RSS (~550 MB under Xvfb software rendering) overcounts shared pages, so treat it
  as an upper bound. Tauri was **not** measured (no WebKitGTK in the build environment).

## Decision
**Electron + React + TypeScript, Core as a Python sidecar. No Core rewrite, no Rust component.**

| Priority | Electron | Tauri 2 | Result |
|---|---|---|---|
| 1. Reuse of Core | Sidecar over HTTP | Same sidecar over HTTP | Tie — Rust gives no reuse because Core is Python |
| 2. RAM / size | Heavier (bundled Chromium) | Lighter (system WebView), likely ~100+ MB less | **Tauri wins**; mitigations below |
| 3. Windows/Linux/macOS | One engine everywhere | WebView2 / WKWebView / **WebKitGTK** differ | **Electron wins**: Monaco and xterm.js are the heaviest UI parts and are best tested on Chromium; WebKitGTK is the weak spot |
| 4. Sandbox + PTY | Must be done in Core | Must be done in Core | Tie — a Rust `portable-pty` would bypass or duplicate the Python sandbox |
| 5. Long-term | Already in repo + CI; one language family (TS) for UI+shell | Adds a Rust toolchain and a third language | Electron, moderately |

Why not a Rust component for system operations: it would have to re-implement or shell out to the Python
sandbox. That duplicates security-critical logic, which the requirements forbid.

## Trade-offs accepted
- Larger installer and higher baseline RAM than Tauri.
- Python must be available: bundled in installers (Phase 10, e.g. embedded runtime) or found via `RBIT_PYTHON`.

## RAM mitigations (in the plan)
- One window; Monaco and xterm.js lazy-loaded on first use; no source maps/devtools in production.
- Core sidecar started on demand per project and stopped after idle; never more than the open projects.
- Virtualised lists for sessions/messages; diff computed in Core, not in the renderer.

## Keeping a later move to Tauri cheap
Electron-specific code is confined to `src/main` (windows, dialogs, process management, IPC ~300 lines).
All logic is in Core or in the renderer, which talks to `window.rbit` (typed in `src/shared/types.ts`).
Swapping the shell would mean re-implementing that bridge only.

## PTY and sandbox (Phase 5, implemented; additive to Core)
- `rbit/ptyterm.py` + `/v1/terminals` in `rbit serve`: create / list / close, `…/{id}/stream` (NDJSON,
  base64 output with byte offsets, `?from=` resumes), `…/{id}/input`, `…/{id}/resize`. Same bearer token as
  the rest of the API; the UI never starts a process itself.
- The shell is started through `sandbox.wrap_argv` with the project policy and the sandbox env allowlist.
  `strict` without a backend refuses to start; with the sandbox `off`/unavailable the terminal still works
  and the UI says "Not sandboxed" (like the agent's shell in `auto`). A wrapper that cannot wrap never
  falls back to a bare shell. Unsandboxed shells do not inherit `RBIT_SERVER_TOKEN`.
- POSIX: stdlib `pty` (controlling tty is set when the sandbox allows it; bwrap's `--new-session` means no
  job control there). The Core keeps 512 KiB of scrollback, so the UI can reattach after hiding the dock or
  navigating. SIGTERM (how the app stops its server) closes every shell; nothing is left behind.
- Windows: ConPTY is **not implemented**; the API answers 501 and the UI says so. The ConPTY + AppContainer
  combination is the main technical risk and is tested before it is promised.
- Not yet verified against a real sandbox backend (the CI container has neither Landlock nor bwrap): the
  wrapping is covered with a stand-in wrapper only.

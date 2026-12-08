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

## Editor, Git and undo (Phase 6, implemented; additive to Core)

Everything the Code page does goes through the Core over the same authenticated API; the renderer has no file-system, process or Git access of its own.

Core additions (all new routes; existing ones unchanged, see `/v1/openapi.json`):

| Route | Purpose |
| --- | --- |
| `GET /v1/workspace/tree`, `/search`, `/file` | list a folder (one level), find files by name, read a file (with `sha`, encoding, read-only reason) |
| `POST /v1/workspace/stat`, `/save`, `/create`, `/rename`, `/delete` | save requires `base_sha` and is refused with `409 conflict` if the file changed; delete requires `confirm: true` |
| `GET /v1/changes`, `/v1/changes/{id}`; `POST /v1/changes/undo` | agent change journal, inspection (before/after/current), undo one change, several, or a whole task |
| `GET /v1/git/status`, `/diff`; `POST /v1/git/stage`, `/unstage`, `/discard`, `/commit`, `/fetch`, `/pull`, `/push` | Git through `safe_git`; arguments are built in the Core from validated paths, never taken from the renderer |

Rules enforced in the Core (`rbit/workfiles.py`): paths are validated and resolved against the project (no `..`, no absolute paths, no drive/UNC paths, no symlink escape, no `.git`/`.rbit`), secret files are listed but never read or written, and edits honour the same `edit` permission rules the agent obeys.

Undo (`rbit/changes.py`): each agent file write/edit is journaled in `.rbit/changes/` with the original and resulting content (content-addressed blobs). Undo only restores a file whose current content is exactly what the agent left; otherwise it reports a conflict and changes nothing. Group undo is all-or-nothing. Files that are secret, over 5 MiB or outside the project are recorded as not recoverable. Changes made by `bash` or other programs are not journaled; Git hooks are not run by Desktop commits.

Renderer: Monaco is bundled without the TypeScript/JSON/CSS/HTML language services (syntax highlighting only) and loaded lazily with the Code page. Editor/tree/Git/changes state lives in plain stores (`lib/*Store.ts`) that are unit-tested without a DOM.

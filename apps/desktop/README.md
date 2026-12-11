# RBit Desktop (apps/desktop)

Electron + React + TypeScript workspace on top of the RBit core. The Python core
(`rbit serve`) stays the single source of business logic: agent engine, tools,
sandbox, MCP, sessions. The app starts one core process per project and talks to it
through the main process; the renderer never sees the port or the bearer token.

The older prototype in `../desktop` is left untouched until this app reaches parity.

## Develop

    npm install
    npm run dev          # needs Python 3.10+ with `pip install -e ../..` (or set RBIT_PYTHON)
    npm run typecheck
    npm test             # unit tests; the integration test runs against the real core when found

## Layout

- `src/main` — windows, project registry, core sidecar manager, IPC
- `src/preload` — typed bridge (`window.rbit`), see `src/shared/types.ts`
- `src/renderer` — UI and design tokens (`tokens.css` light/dark)

## Status

Phases 1-5 done: audit, foundation, projects and sessions, the AI workspace, and the terminal.

The workspace runs the real RBit agent engine through `rbit serve`: streaming replies rendered as
Markdown, live tool cards (diffs, command output), shell-command approvals (Allow once / Always allow
similar / Deny), Stop, Retry, attachments (project files and `@diff`/`@staged`/`@git`/`@tree`
context), model / agent-mode / effort selection, token and time stats, and the core's live status line
(localised by the core's `locale` setting).

The terminal (sidebar "Terminal" or Ctrl/Cmd+`) is a real PTY of the core, started inside the OS sandbox
when one is available; it shows "Not sandboxed" when it is not. Terminals survive hiding the dock and page
navigation. Windows terminals (ConPTY) are experimental and opt-in, see the Phase 8 section.

Known limits (also tracked for later phases):
- One running task per project; parallel tasks need isolated workspaces (Phase 8).
- No Pause (the core can only abort) and no Undo yet (checkpoints are wired in Phase 6).
- Code page (sidebar "Code", Ctrl/Cmd+Shift+E): explorer, Monaco editor with tabs, diff viewer, Git panel and agent-change undo. Nothing is saved, committed, pushed or discarded without an explicit action. Syntax highlighting only (no language servers); files over 2 MiB open read-only-refused; Git hooks are not run by Desktop commits; changes made by `bash`, the agent's `terminal` tool and MCP tools are journaled by observation (see Phase 7/8); others are not.
- Terminals: Windows ConPTY is experimental and untested on Windows; sandboxed shells are verified on Linux with bubblewrap only.
- If the app or the core dies mid-task, the prompt is kept but tool progress of that task is lost.
- Clipboard image paste is not supported; images attach as project files.

## Reliability and platform status (Phase 7)

The measured status per platform (what was tested, what was not) is in
[docs/security/desktop-capability-report.md](../../docs/security/desktop-capability-report.md). Short version: Linux is
tested end to end with real Electron and a real Core; macOS and Windows are **not** verified, and Windows has no terminal.

* If a project's core stops on its own, Desktop says so and restarts it (at most 3 times a minute). It never resumes an
  interrupted task: the session is shown as interrupted and you decide what to do.
* A task whose stream goes silent for a minute ends with an error instead of loading forever; "Stop" kills the running
  command, not just the turn.
* Unsaved editor text is backed up locally and offered again after a crash; nothing is saved without Save.
* Git commits made in Desktop **do not run Git hooks**; the Git panel lists the repository's hooks and warns.
* Shell commands run by the agent (`bash`, `run_tests`, and since Phase 8 the `terminal` tool and MCP tools) are compared
  before/after: files up to 256 KiB (never secret files) can be undone; bigger or secret ones are listed as not
  recoverable. Your own terminal and other programs are not tracked, and projects over 20 000 files are only partly
  watched (the panel says when).

## Phase 8: cross-platform validation and packaging

* Platform status (what is tested, on what): [`docs/platform-support.md`](../../docs/platform-support.md); evidence and
  measurements: [`docs/security/phase8-validation.md`](../../docs/security/phase8-validation.md).
* Package: `npm run package` (unpacked app + bundled Core in `resources/core`), `npm run dist` (installers),
  `npm run smoke:packaged` (starts the packaged app, opens a project, checks contents and cleanup). Python 3.10+ must be installed.
* The Core stops itself if the app dies without cleanup (`RBIT_PARENT_PID`).
* Windows terminals (ConPTY) are experimental: `RBIT_EXPERIMENTAL_CONPTY=1`; never sandboxed.

## Settings: command sandbox

Settings → Command sandbox chooses `shell_sandbox` (Off / Auto / Strict) for the cores Desktop starts, and shows what the
running core *really* enforces (`GET /v1/sandbox`: backend, platform, whether terminals are confined). The choice is saved in
the user-data `settings.json` and used when a project's core next starts; a running task is never interrupted.
`RBIT_SHELL_SANDBOX` in the environment, if valid, overrides the saved choice and the page says so. Strict without a
backend is flagged as "shell and terminals will be refused".

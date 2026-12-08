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
navigation. POSIX only for now: on Windows the terminal reports that ConPTY is not implemented yet.

Known limits (also tracked for later phases):
- One running task per project; parallel tasks need isolated workspaces (Phase 8).
- No Pause (the core can only abort) and no Undo yet (checkpoints are wired in Phase 6).
- Code page (sidebar "Code", Ctrl/Cmd+Shift+E): explorer, Monaco editor with tabs, diff viewer, Git panel and agent-change undo. Nothing is saved, committed, pushed or discarded without an explicit action. Syntax highlighting only (no language servers); files over 2 MiB open read-only-refused; Git hooks are not run by Desktop commits; changes made by `bash` are not in the undo journal.
- Terminals: no Windows (ConPTY) yet; sandboxed shells are not yet verified on a real Landlock/bwrap/macOS host.
- If the app or the core dies mid-task, the prompt is kept but tool progress of that task is lost.
- Clipboard image paste is not supported; images attach as project files.

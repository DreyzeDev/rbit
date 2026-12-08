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

Phase 1 (audit) and Phase 2 (foundation: app shell, design system, projects, core
sidecar) are done. Sessions, the agent workspace, terminal, editor, Git, models and
MCP follow in later phases; screens are added only when they are backed by real code.

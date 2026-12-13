# Changelog

All notable changes to rbit are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed

- **Desktop: new interface (rbit Desktop concept).** Sidebar with sessions (name + status: working, waiting for you, done), the agent's steps collapsed into one line, a "Changed N files" row that opens a separate review screen with the diff, an inline approval card with two buttons, a composer with "+" (mode and folder), a model chip with effort bars and a model/effort menu (Ctrl/Cmd+M), microphone and send. Bit sits on top of the composer and shows whether the agent is working, waiting or done. Codex-style settings with their own menu (General, Models, Sandbox, Keys, Appearance, Bit, Instructions, Archive). Dark and light themes; the UI is in Russian. The turn request now carries the chosen effort.

## [1.7.4] - 2026-12-02

### Added

- TUI: the "Permission required" prompt is docked above the prompt box (the chat stays visible) with Allow once / Always allow / Reject buttons (←/→ + enter, or y / p / a / esc), like opencode.
- TUI: PageUp/PageDown scroll the chat while the prompt is focused; an interrupted reply no longer says "streaming..." or posts a duplicate notice; short terminals (<30 rows) hide the header and hint line so the chat keeps room; the agent's first-step status says "plan:" instead of the Russian word.
- TUI (closer to opencode): the user's message is a full-width card, diff tints run to the right edge, one blank line between chat blocks, a more compact prompt box, the sidebar auto-shows only from 120 columns, and a custom localhost endpoint no longer shows an "Ollama offline" block.
- **Model & Provider Deletion:** delete individual cached models (`Del` / `Ctrl+D`) or entire providers (`Ctrl+X`) in `F2` (`ModelSelectorModal`), clear cached models on `Reset to Local` in `/connect`, and manage via `rbit models --remove / --remove-provider / --clear`.

### Fixed

- **Mascot Rendering in Sidebar:** restored `#sidebar` horizontal padding (`padding: 1 1`) so 30-column half-block mascot frames never wrap, and lowered terminal height thresholds (`>= 30` sidebar, `>= 28` home) so Bit stays visible on standard terminal sizes.

## [1.7.3] - 2026-12-01

### Added

- **GitHub Update Banner & `/update`:** non-blocking startup check for new releases on `DreyzeDev/rbit` with an inline update banner (`#update-banner`) and `/update` (`rbit update`) command.

### Changed

- **Accurate Context & Exact API Cost Tracking:** per-model provider `context_window` discovery, active context tracking (`session.active_context_tokens` instead of cumulative totals), split `input` / `cached` / `output` pricing and exact provider `cost_usd` tracking.
- **Improved Auto-Compaction:** uses `active_context_tokens`, updates `last_context_tokens` immediately after compacting, and preserves compacted message costs.
- **Redesigned Right Sidebar:** workspace + active model header, color-coded context progress bar, aligned `Tokens` / `Spent` / `Perms` metrics, auto-hidden empty blocks, and scrollable layout.

## [1.7.2] - 2026-12-01

### Added

- **Personal & Built-in Skill Library (`rbit skill` & `/skill`):**
  - Personal skill library at `~/.rbit/skills` (overrides built-in skills, overridden by project `.rbit/skills`).
  - 10 new built-in skills (`code-review`, `bug-hunt`, `refactor`, `test-writer`, `security-audit`, `arch-plan`, `perf-optimize`, `api-design`, `git-commit`, `docs-writer`) organized by category and tags.
  - CLI commands: `rbit skill list/search/show/create/fork/remove/path` alongside `install` and `verify`.
  - Interactive TUI modals for `/skill` (`SkillLibraryModal`, `SkillDetailModal`, `SkillCreateModal`, `SkillInstallModal`) with live search, skill description & setup guide, Back button, and `/` + `Ctrl+P` command palette integration.

### Changed

- **No auto-activation of `rbit-design`:** removed automatic injection of `rbit-design` into UI prompts; it remains available explicitly via `/skill` or the `skill` tool.
- **`rbit-design` icons via `emoji.wivvi.net`:** replaced hand-drawn SVG icon rules with project-matched icons and animated `.tgs` / `<tg-emoji>` IDs from `https://emoji.wivvi.net`.

## [1.7.1] - 2026-11-29

Everything listed under "Fixed" and "Changed" of 1.7.0 below that was added after the `v1.7.0` tag
(bug-hunt rounds 1-14, the landing page, the emoji removal) ships in this release.

### Changed

- TUI: list rows (sessions, todos, checkpoints, history, `@file` popup) are single-line with an ellipsis instead of wrapping mid-word; thinner modal scrollbars; short terminals cap list height.
- **No default limit on tool steps.** `max_steps` used to stop every turn after 50 steps; it is now unlimited unless set to a positive number (`0` or unset = no limit). A stuck model is stopped by the loop guard, which now also runs in the native Anthropic and Gemini loops and catches circles (the same call 4 times in a row, or 8 times in the last 16 steps), not only straight repeats. `max_cost_usd` still caps spend, Esc stops a turn, and the step-limit notice says how to continue.
- Checkpoints now snapshot binary files and text files over 256 KB (up to 10 MB each, 100 MB per checkpoint) in a content-addressed `blobs/` store beside the JSON (identical files are kept once, unreferenced ones are collected when checkpoints rotate out), so `/rewind` restores them instead of leaving them as they were.
- Saving settings under `RBIT_PROFILE`: untouched risky settings are no longer copied into the profile overlay (which got the whole profile distrusted and the user's change dropped), and risky settings the user set themselves are trusted; a project-supplied profile is never trusted by that save.
- Image attachments are sent on the native Anthropic and Gemini paths too (vision blocks / `inlineData`), as on the OpenAI-compatible path.
- Terminal UI: the status bar abbreviates only the real home directory (`/home/user2` was shown as `~2`); `/cost` knows provider-discovered models and does not price unknown ones; literal `**bold**` markers were removed from the notices that carried them (program output keeps its `**`); `/cost` says how many replies from models with unknown pricing are not included.
- Terminal UI: a cancelled worker (agent turn, `!command`, busy job) no longer clears the busy flag, re-submits the queue or sends a follow-up for a turn started after Esc (two turns could run at once); the "another rbit is running", "no API key", test-failure and command-failure notices follow the configured `locale` instead of mixing Russian and English.
- Native Anthropic path (`protocol: anthropic`): responses stream (text appears while it is written; plain-JSON servers still work), prompt caching is on (`prompt_caching: off` disables it) so long tool loops stop re-paying for the whole conversation, cache tokens are counted in usage, a reply stopped by `max_tokens` is flagged, a tool call cut off mid-argument is never executed, and the default `max_tokens` is 8192 (4096 for Claude 3 Opus/Sonnet/Haiku). Caching is automatic only on Anthropic's own host (`prompt_caching: on` forces it for gateways); 529 "overloaded" is retried, also when it arrives as a stream event; a cut stream keeps what arrived and says so; cached tokens are priced at ~10%/125% in the budget guard.
- Native Gemini path: responses stream (`streamGenerateContent`, plain JSON still works), a reply stopped by `MAX_TOKENS` is flagged, a blocked or empty response says why instead of "malformed response" (and counts as cut short), reasoning-summary parts stay out of the answer, retries cover 429/5xx like the other paths, and the default `max_tokens` is 8192. A stream that breaks after text arrived keeps it (never re-sent), errors sent after the 200 headers are retried or reported, a `MAX_TOKENS` stop never runs a half-written tool call, other stop reasons (SAFETY, RECITATION, ...) are flagged on partial answers, and reasoning tokens count toward the budget.
- Bug hunt, round 15 (`tools.py`): `~/../.git/hooks/x` skipped the protected-path guard (the permission layer expanded `~`, the file tools did not); `sudo -u root git push`, `nice -n 10 rm -rf` and `/bin/rm -rf --no-preserve-root /` dodged deny rules and the dangerous-command check; an `ask` rule on an MCP tool was allowed when nobody could be asked; `/undo` refused every formatted edit and every file with a BOM; `lsp rename` rewrote files without a checkpoint, undo steps or edit-rule/protected-path checks; `bash_sandbox` ignored POSIX absolute paths, `~`, `$HOME` and `cd ..`; added/removed counts missed lines starting with `++`/`--`; diagnostics flagged BOM files and `tsconfig.json`-style JSON; checkpoint restore turned CRLF into LF and could abort halfway; `git diff` without a path printed tracked `.env`/key files. Follow-ups: rename honours `ask` rules, quoted `..` paths are caught, checkpoints record whether they hold exact bytes (older ones keep the file's line endings on restore), `timeout`/`setsid`/`stdbuf`/`ionice`/`watch` are unwrapped for the danger check, the risk review counts `--`/`++` lines inside hunks.
- `rbit run` test gate: "no tests collected" (pytest exit 5), a missing runner and a timeout are not failures (no fix round, exit code stays 0); a gate that cannot run keeps the reply; `-a Plan` is case-insensitive and the unknown-agent message lists every mode; `rbit doctor --fix-shim` says PARTIAL when `rbit.exe` could not be removed; `soak --resume` picks the run by its checkpoint's mtime.
- Bug hunt, round 16 (agent engine): the `subagent` tool skipped permission rules and ran file-changing subagents (`coder`, `tester`, ...) from Plan/Ask/Review mode; a non-object `model_router` crashed it and leaked its budget reservation; a subagent's own model kept `#variant`/`ollama/`/`opencode-go/` literally; `model_router.policy` was never applied and role models only worked on a session's first message (now role routes are explicit choices, other routing follows the policy); the native Anthropic/Gemini loops sent no tools in Plan mode (HTTP 400 once the history held tool blocks); the built-in Smart agent ignored prompt profiles and `agent_tools`, claimed success for a refused write and put `//` comments into `.sh`/`.yml`/`.css` files; subagent `tools: Read, Grep` (capitalised) gave an empty tool list and an empty `tools` array is no longer sent; a user's global `reviewer.md` can replace the built-in agent, unreadable agent folders are skipped. Follow-ups: a model assigned to a mode applies when the mode changes (a manual model choice survives inside a mode), a frontmatter-only build agent gets a build prompt, an `ollama/` subagent model never receives the parent's API key, nothing in subagent model preparation can leave a budget reserved, more file formats get valid stubs (`.bat`, `.vue`, `.xml`, Dockerfile, ...).
- Bug hunt, round 17 (TUI): `rbit --model X` / `--effort` became the permanent default after any settings save; the debounced session save wrote whichever session was current when the timer fired (Esc, then `/new` lost the interrupted answer); `/commit yes` staged and committed rbit's own `.rbit/` state (config with the API key, sessions); `Ctrl+R` and the background title/memory calls ignored the spent budget; `/mcp add <name> -H "K: V" <url>` saved the header as the URL; `/undo`, `/redo` and `/undoturn` changed files under a running agent; `/commit` and `/mcp reload` cancelled unrelated workers (model discovery, MCP connect); `@file` references swallowed trailing `,`/`.` and matched inside e-mail addresses; a skill's `attach` paths with spaces were dropped. Follow-ups: the startup MCP connect and `/mcp reload` share one group, quitting saves the session whose debounced save was pending, `@file` works right after `(`/`"`/`,` and keeps balanced brackets (`app/posts/[id]`), an explicit model/effort choice in the UI is persisted, `/commit` ignores `.rbit` when drafting too.
- Terminal UI: a stray click on a running bash card killed its process (only the `stop` link does now); the API latency never showed in the header; the sidebar called Ollama "online" before it was checked; the permission prompt's `a` is labelled "allow ALL commands" for shell commands (it approved every later command, next to the scoped `p`); "1 checkpoints"; a hand-edited duplicate in `palette_recents` crashed Ctrl+P; an empty session search scanned every session.
- Bug hunt, round 18 (storage/usage/models): a corrupt `config.json` was copied to a new `.bak` on every settings load (hundreds of backups); a profile that changed `api_base` still got the environment key of the base file's host; checkpoint blob collection could delete blobs of a checkpoint another rbit was still writing or whose sidecar was unreadable (now conservative: ten-minute grace, abort on doubt); the SQLite session backend failed in a fresh workspace and hid its sessions when `sessions/` was missing; free local models (Ollama, Smart agent) were booked as "unpriced" and `price_overrides` surcharged them; tiktoken's failed load (offline) was retried for every message; a read-only workspace no longer crashes startup at the instance lock; in `budget_mode: strict` with a daily/per-model money cap, a model without a known price is refused instead of being sent unchecked (provider-listed models with no price count as unpriced, local Ollama ones as free; `"priced": true` marks a deliberately free entry); `price_overrides` correct wrong prices but never charge a free model; local endpoints (Ollama, localhost) and `"priced": "false"` strings are read correctly, `/v1/models` serves the `priced` flag, a vanished reused blob is stored again, an unreadable stale `.bak` no longer blocks the config backup, reused checkpoint blobs get their age refreshed, an identical corrupt-config backup is not repeated across runs.
- The `subagent` tool goes through the executor like every other tool (permissions, `tool.execute.before` plugin hooks, audit); the loop guard counts a repeated call as progress when its output keeps changing (polling a build, a growing log).
- `scripts/check_versions.py` (pyproject, `rbit/__init__`, desktop `package.json`, tag) runs in CI; `.pre-commit-config.yaml` mirrors the CI checks.
- Config validation (`rbit/configcheck.py`): `rbit doctor` and the TUI report wrong types and unknown choices (`max_steps: "50"`, `shell_sandbox: "maybe"`, ...) instead of ignoring them.
- Pre-write secret guard: `write`/`edit`/`multi_edit` refuse content holding a real credential (private key block, AWS key id, GitHub/Anthropic/Slack token) unless the target is a credential file such as `.env` or `allow_secret_writes: true` (JSON content and `apply_patch` are scanned too, the AWS example key is ignored, a block is audited, an untrusted project config cannot disable the guard). The release workflow uses `scripts/check_versions.py` for the tag check. The loop guard has absolute caps (12 identical calls in a row, 14 of 16) so a timestamp in the output cannot defeat it.
- Secret guard: an AWS example key can no longer hide a real credential after it, patches that only touch credential files (`.env`) are allowed, `allow_secret_writes` must be the boolean `true` (and is validated).
- CI measures coverage on one job (`pytest-cov`, XML artifact and a table of the least-covered modules in the job summary).
- Property-based tests (`hypothesis`) for parsers and sanitisers; they found that a malformed event in an Anthropic or Gemini stream (`data: null`, wrong field types) crashed the turn — such events are skipped now.
- Tool reference page (`docs/site/tools.md`) generated from the tool schemas (`scripts/gen_tool_docs.py`); a test fails when it is stale.
- Review follow-ups: a patch is exempt from the secret guard only when every header it carries is a credential file; a malformed Gemini function call yields an "empty response" error instead of a blank reply; the loop-guard digest does bounded work on huge outputs; the budget key list is shared between `usage.py` and the engine.
- Review follow-ups: a patch header is a `+++ ` line right after a `--- ` line (an added `++ x` line no longer blocks a `.env` patch); a malformed Gemini function call is stripped even when its text merges into the previous part.
- Provider failures are read from reply text in one place (`rbit/errors.py`: `parse_provider_error` -> status, kind, failover / unavailable), used by failover, the "model unavailable" fallback and ACP stop reasons instead of three prefix matchers.
- `apply_patch` accepts a hunk whose context lost its indentation when exactly one place in the file matches ignoring indentation (and says so); an ambiguous match is refused; the indentation difference is applied to the lines the hunk adds. Failover and the retry loop share one status list (`rbit/errors.py`), so a persistent 500/529 also falls back to the next model.
- `apply_patch` accepts a patch for several files: every file is applied in memory first and nothing is written unless all of them apply (a failure names the file; a file may appear once per patch).
- New `run_tests` tool: runs the detected (or given) test command through `bash` (same approvals, sandbox, read-only and plan-mode rules) and returns a parsed list of failing tests (name, file:line, message) before the raw log; pytest, jest/vitest, `go test` (text and `-json`) and `cargo test` are understood, an unknown format returns the plain result (`rbit/testparse.py`).
- Background shell jobs keep their output: `bash background=true` returns a job id and writes the output to `.rbit/jobs/job-*.log`; the new `job` tool lists jobs, tails the log, waits for readiness (a TCP port on 127.0.0.1 or a log regex, with a timeout) and stops a job (POSIX; on Windows the output is still discarded).
- `git` tool gains read-only `conflicts` (every unmerged file with each conflict block: line range, ours and theirs, diff3 aware), `branches`, `stash_list` and `reflog`; stash/rebase/merge stay with `bash` and its approvals.
- `normalize_shell_statement` reaches a fixpoint: a lone `\` or quote token ahead of `sudo`/`env` no longer hides the wrapper from deny rules in the first pass (found by the property test).
- New read-only `sql` tool for SQLite files in the workspace: opened `mode=ro`, `query_only`, an authorizer that allows only SELECT/READ/FUNCTION (no writes, ATTACH, PRAGMA or `VACUUM INTO`), one statement, at most 200 rows, cells clipped, secrets redacted, result wrapped as untrusted data. Other databases and confirmed writes are still open.
- `rbit doctor` has a "Secrets in config" row: it names every credential held in plain text in the config (top-level, profiles, MCP env/headers, `extra_headers`) without printing the value, and points to `rbit login` (keyring) or an environment reference.
- Tool-call arguments are parsed tolerantly (`rbit/toolargs.py`): a code fence, text around the object, trailing commas, Python `True`/`None` and an object sent as a JSON string are repaired, braces and commas inside strings are never touched, and a cut-off object is still refused (never completed by guessing).
- New read-only `repo_map` tool (`rbit/repomap.py`): source files ranked by how many other files import them (Python via `ast`, JS/TS via import regexes, tests last) with the classes/functions each defines, within a character budget, optionally under a path prefix; credential files are skipped. Putting it into the system prompt automatically is still open.
- New `search` tool (`rbit/search_index.py`): BM25-ranked code search over 40-line overlapping chunks, camelCase/snake_case split into words, definition names boosted, one hit per region, refreshed per file by (mtime, size); binary and credential files are skipped. Symbol-level (tree-sitter) indexing is still open.
- Review fixes: the plaintext-credential warning ignores `*_env`/`*_file` keys and upper-case variable names; repaired tool arguments refuse two concatenated objects; `repo_map` keeps leading dots in `path` and no longer links stdlib-style names to nested local modules.
- New `diagram` tool (`rbit/diagram.py`): `imports` draws the repository's real file-level import graph as Mermaid (subgraph per directory, busiest files kept, optional path prefix) and `check` catches common Mermaid slips (code fence, unknown type, unbalanced quotes/brackets, subgraph without end). Rendering to an image/export is still open.
- New `profile` tool (`rbit/profiling.py`): runs a Python script under cProfile through `bash` (same approvals, sandbox and read-only rules), returns the hottest functions by cumulative or own time plus the script's output. py-spy and flamegraphs are still open. Review fixes: the search index is lock-guarded for parallel tool calls and Mermaid labels escape double quotes.
- Progress check: every 30th step in a row without a file-editing tool call (`write`/`edit`/`multi_edit`/`apply_patch`/`notebook`) appends a note to the last tool result in all three protocol loops, asking the model to say what blocks it and to use the question tool if it is stuck. It is advice, not a stop (read-only profiles are exempt); the step limit and the loop guard are unchanged.
- Native Anthropic and Gemini requests without a configured `max_tokens` now ask for a budget by model family (Claude 3: 4096, 3.5: 8192, newer: 16000; Gemini 1.x/2.0: 8192, 2.5+: 32768) instead of a flat 8192 that cut long file writes short; the config value still wins. Values come from the family, not from a live catalog, so this item stays partial.
- New read-only `codemod` tool (`rbit/codemod.py`): renames a Python identifier by NAME tokens only (strings, comments and longer names untouched, files that do not tokenize are skipped and named), reports string literals that still mention the old name, and returns a unified diff to apply with the atomic multi-file `apply_patch`; nothing is written by the tool itself. Other codemods (API updates, non-Python languages) are still open.
- New config `turn_timeout_s`: a turn that has used up this many seconds stops before starting its next step (all three protocol loops), with a notice and the text of the earlier steps kept; unset or 0 keeps the old behaviour. A single running step is bounded by the tool and HTTP timeouts, not by this value.
- The TUI warns at startup when `.rbit/config.json` holds a plain-text credential and git would commit it (a git-ignored file, a missing file or `warn_plaintext_secrets: false` stay quiet); the message names the key, never the value.
- Anthropic extended thinking: config `thinking_budget` (tokens, min 1024) sends `thinking: {type: enabled, budget_tokens}` and raises `max_tokens` above it; the stream reader now assembles `thinking` text and `signature` deltas and keeps `redacted_thinking`, the signed blocks go back unchanged in front of the tool calls within the turn, and a thinking block cut off before its signature is dropped. The same key sets Gemini 2.5+ `thinkingConfig.thinkingBudget` (older Gemini models ignore it; function-call parts keep their `thoughtSignature`). OpenAI reasoning effort already existed (`effort`); a live check against the providers is still open.
- Review fix: the project-config secret warning stays quiet outside a git repository.
- Config `parallel_tool_calls: false` asks for at most one tool call per step (Anthropic `tool_choice.disable_parallel_tool_use`, OpenAI-compatible `parallel_tool_calls`); unset keeps the default. Gemini has no such switch. Read-only calls of one step already ran in parallel for all three protocols.
- Subagent calls are checked against the daily / per-model budget; the context-overflow notice follows `locale`.
- The audit log is tamper-evident: every entry carries `prev`, the SHA-256 of the previous line (across day files; written under a file lock so parallel clients do not fork it), and `rbit audit verify` (or `AuditLog.verify()`) reports the first broken link, an edited, deleted or inserted line, and prints the head hash to note down, because a cut-off end of the newest file cannot be detected from the file alone. Entries from before the chain are accepted as legacy only at the start. Export and signing are still open.
- `rbit serve` answers 429 with `Retry-After` to an address that sent 10 wrong tokens within a minute (locked out for 60 s, `rbit/throttle.py`; loopback clients are exempt so a stale browser tab cannot lock out the user's own working one). The 413 body-size limit was already there; a general request rate limit is still open. Review fixes: the audit log flushes before releasing its lock and reads the last line whole however long it is.
- Security tooling: CI runs `bandit -r rbit -ll` (Python 3.12 cell); the medium/high findings were fixed (non-security SHA-1 digests marked `usedforsecurity=False`, XML syntax diagnostics refuse documents with entity declarations) or marked `# nosec Bxxx` with the reasons in `SECURITY.md`, which also gained a disclosure timeline (30/90 days), an out-of-scope list and the static-analysis table.
- New `security.yml` workflow (weekly, on demand and when `pyproject.toml` changes): `pip-audit` over the installed dependencies and a CycloneDX SBOM uploaded as an artifact. Both commands were run locally (no known vulnerabilities, 77 components); the workflow itself has not run on GitHub yet. Attaching the SBOM to a release and `npm audit` for the desktop app are still open. Review fix: the auth throttle drops expired lockouts when its table is full.
- Untrusted-content gate (`untrusted_content_policy`: `confirm` default, `deny`, `off`): once a turn has used `webfetch`, `websearch`, `browser`, an MCP tool or GitHub issue/PR text, the next file change or non-read-only command asks for a fresh approval (one yes covers the turn until new outside content arrives; a new user message resets it). With no confirmation channel `confirm` changes nothing, so headless runs keep working; `deny` refuses. Origin labels on the content (`wrap_untrusted_web_content`) already existed; per-source trust levels are still open.
- Terminal UI: the agent's question dialog is a clean card (question in bold, numbered choices with 1-9 quick pick, a "Type your own answer" row; typing starts a free-text answer, Esc goes back, then skips) instead of a boxed list with a heavy side bar; a `question` card in the chat is one line with the answer; plans are files: new `plan` tool saves Markdown under `.rbit/plans/` (allowed in Plan mode, secret guard applies, revise/list/read), Plan mode and `/plan` tell the model not to paste the plan into the chat, the card shows the path, `/plans` lists and opens plans, `/execute` runs the newest plan file.
- Terminal UI: text the model writes during work now stays in order with the tool cards (text, tools, next text, tools, final answer) instead of one answer card collecting all text and moving around the tools: the text written before a tool call is sealed in place, the next sentence opens a new card below the tool cards, and a stop between the two keeps everything written so far.
- Terminal UI polish found by rendering every dialog: the permission dialog is a plain card (what will happen as a title, the command or path with long paths folded at slashes, one key per line instead of a hint that wrapped mid-phrase, a short explanation for the untrusted-content check which no longer offers a standing "always"), the Reasoning-effort dialog lost its side-bar block, secondary text on a highlighted row is italic instead of dim (it was unreadable on the orange bar), checkpoint times read `30 Nov 10:00` instead of ISO, and the Connect dialog fields have borders and no longer select (and wipe) the URL on focus.
- Terminal UI, second pass: system notices (`/diff`, `/plans`, `/cost`, ...) are plain text with a bold title and styled `code`/**bold** instead of a boxed block with a thick bar and raw `#`; the status line under the prompt says what is being done ("Reading files...") instead of repeating "Thinking..." next to the live thinking line; the diff viewer uses the same coloured gutter as the chat card; list scrollbars are one column wide so they no longer cover the shortcut column of the command palette.
- Terminal UI, third pass: the slash-command menu shows commands and descriptions in two columns (a long description is cut with an ellipsis instead of wrapping under the command, and it stays readable on the highlighted row); the Help, plan and diff viewers and the completion menu use the same one-column scrollbar as the other lists.
- Sidebar: the file name in "Modified Files" gives way to the `+N -M` counts, so a long name with big counts no longer touches the right edge or wraps.
- Terminal UI: cards for every other tool (search, run_tests, job, sql, diagram, codemod, repo_map, profile, MCP tools) read `• Search  3 hit(s)` instead of `• search: search · 3 hit(s)`; a click shows the output and a failed call shows its first lines at once.
- README: a screenshot gallery of the real terminal UI (`scripts/gen_screenshots.py` regenerates it on a demo project; the landing-page images were refreshed too), an up-to-date feature table (tools, plans as files, providers, reliability, security), the real hotkeys and slash commands, `rbit audit`, the module map and the roadmap.
- Bit, the rbit mascot (`rbit/mascot.py`): a pixel creature drawn with half blocks (11 lines) with 12 emotions that follow the agent: hello on the start screen, thinking while the model thinks, working while tools run (a tiny `>_` terminal beside him), success or error when the turn ends, sad after an interrupt, surprised at a permission prompt, confused at a question, sleepy after two idle minutes. He is on the start screen when the terminal is at least 34 lines tall and at the bottom of the sidebar at 40 lines or more; `/mascot on|off` or `"mascot": false` hides him.
- Themes: the UI's hard-coded text colours (`#eeeeee` for strong text, greys for muted text) made the light theme close to unreadable (headings, the user message, the model label, tool names were white on white). Colours now go through `rbit/palette.py`: on the light theme strong text is near-black, muted text a readable grey, accents darker, diffs light; on the high-contrast theme muted text and borders are brighter; CSS has per-theme overrides; a theme switch rebuilds the sidebar, header and chat in the new colours. Bit's pale parts (bubbles, panel, spark) have stronger variants on the light theme.
- Terminal UI bug sweep: dialogs on short terminals (under 24 lines) no longer clip their key hints, choices, fields and buttons (permission keys and the Connect button were off screen at 14 lines); control characters and escape sequences in commands, paths, outputs, replies, questions and permission prompts are stripped before drawing (a raw ESC in a command broke the card and the export, and a prompt could be rewritten); a tool card with a non-text argument (`filePath: []` from a model) no longer crashes the UI; tool cards keep every line single and end long ones in an ellipsis (paths shorten in the middle) instead of wrapping under the gutter; the status bar keeps the project folder and never runs into the version; the thinking line says "click to hide" while it is open; previewing themes of the same colour mode does not rebuild the chat; the faintest greys are lifted for readability.
- Scheduled (unattended) runs keep a 200-step cap unless `max_steps` is configured.
- ACP reports `max_tokens`, `max_turn_requests` (step limit) and `refusal` (native provider errors) stop reasons.

### Added

- Project landing page (`docs/landing`) and a GitHub Pages workflow that publishes it with the MkDocs documentation under `/docs/`.

## [1.7.0] - 2026-11-28

### Security

- **Desktop app asks before running shell commands.** The backend it starts now runs with
  `RBIT_APPROVALS=1` and the window shows an approval dialog (allow once / always allow / deny,
  Esc denies, buttons are armed after a short delay). Before, the desktop ran every command
  unattended.
- **"Always allow" no longer approves a whole program.** For interpreters and launchers
  (`python`, `node`, `bash`, `sudo`, `npx`, `docker`, ...) and for `tool -option ...`, only the
  exact command is remembered, so approving `python script.py` no longer approves `python -c "..."`.
- The web UI at `/` is shipped in the wheel and sdist (it returned 404 for a pip-installed package).
- `rbit serve`: the `ask`, `review`, `debug` and `autopilot` modes are honoured (they used to be
  silently turned into `build`, i.e. full write access); a schedule created over HTTP while approvals
  are on does not run shell commands unattended; `git status`/`git diff` for `/v1/vcs/status` run with
  repository-configured programs (`core.fsmonitor`, hooks, external diff) disabled and a timeout;
  a token in the URL is accepted only to open the page (which keeps it in a `SameSite=Strict`
  cookie), and cookies are honoured only for same-origin requests; `/v1/fs` works when the
  workspace is a symlink.
- `rbit mobile` states that the connection is plain HTTP.

### Changed

- No colour emoji in the terminal UI: the pin, memory, test-gate and warning icons (`📌 🧠 🧪 ⚠`) are plain text now (`pinned`, `!`); the engine's "reply cut off" notes use `[!` instead of `[⚠` (sessions saved with the old form are still recognised). Remaining symbols (`✓ ✗ ✕ ✱`) are monochrome text glyphs.

### Fixed

- Bug hunt, round 14 (`agent.py` leftovers): a provider error or the cost limit in a later step dropped everything the model said in earlier steps (now kept after the notice); a reply cut off by `max_tokens` without tool calls looked complete; light/heavy `model_routing` ids kept `#variant` / `opencode-go/` verbatim; files the smart-local agent writes escape the prompt (a `"""` or backslash broke Python files, HTML was injectable) and the generated calculator rejects `**`; a failed subagent (API/network error) was reported as a successful tool call. Follow-ups: every subagent error prefix is recognised, native error notices survive blank lines in the provider body, a routed model no longer inherits the original `#variant`, reasoning-only and stream-aborted replies are flagged as cut short, `image_generate` explains a withheld key, generated `.md` collapses the prompt to one line. Reviewed again: the native notice is the final paragraph again (the loops collapse blank lines in the provider body), so a reply that merely quotes `Gemini API error (429)` is not a failure; the recovered-stream marker no longer marks a finished turn as incomplete.
- Bug hunt, round 13 (`agent.py`): titles, memory extraction, `/compact` summaries, commit drafting and model discovery sent an environment-derived API key to whatever `api_base` the workspace config named (only `run_turn` checked) — they all go through one guarded helper now; errors and step-limit stops from the native Gemini/Anthropic loops were not recognised as cut-short or failover-worthy (autopilot recorded them as completed, 401/429/5xx never failed over); the smart-local fallback after a 401/404 ignored the prompt profile (read-only / tool allow-list); the Anthropic loop read `@diff`/`path#L10-L40` attachments as literal files and Gemini ignored attachments; Gemini lacked project memory, rules and skills and both native loops told every mode it had full access (shared `MODE_NOTES` and prompt parts now). Follow-ups: a reply that merely quotes `Anthropic API error (503)` is no longer treated as a failure (only the final notice paragraph counts), `image_generate` and `models --refresh` also withhold an environment key from a foreign `api_base`, the 401 fallback banner reads the native error, image attachments get a note on the native paths.
- Bug hunt, round 12 (desktop + skills): a replaced backend's late `exit` event clobbered the new backend's state (orphaned process on quit); closing the last window on macOS killed the backend while the app lived on (dock reopen showed a dead app); a second launch still started a backend; double click / double Esc answered an approval twice and dequeued the next unseen; Stop did nothing when the abort request failed; the last NDJSON event without a trailing newline was dropped; Markdown emphasis rewrote code spans and link URLs; a "did not start" banner stayed after the backend came up; skill frontmatter treated `description: >` as the text, indented lines as keys, and one unreadable skill folder aborted loading. Follow-ups: code spans inside link labels, bold link labels, stray control characters in Markdown text, only backend-availability banners are auto-hidden, dock reopen restarts a dead backend (picking a free port, not while quitting); other banners get a Dismiss button; only YAML block-scalar descriptions (`>`/`|`) take indented continuation lines (blank lines inside them are skipped, the text is joined with spaces).
- Soak: a reply cut short by an engine guard/limit/provider error (any of the agent's own markers, anywhere in the text) is never counted as a success claim; the audit log keeps usage breakdown dicts under `*tokens` keys.
- Bug hunt, round 11 (review of round 10 + sandbox): the audit redaction regex was quadratic (a 40 KB
  blob froze a turn for ~35 s) and tuple/set/Path/exception values bypassed redaction; soak redaction
  used a narrow pattern and ran after slicing (now the audit patterns, before slicing) and judges the
  closing statement for success claims; the seccomp filter let x32-ABI syscalls (`0x40000000|nr`)
  through its denylist; Windows sandbox called `DirEntry.is_junction` (3.12+) on 3.10/3.11; project
  formatters ran unconfined under `shell_sandbox: strict` without a backend; `private_tmp` trusted a
  pre-created `/tmp/rbit-sandbox-<uid>` (owner/symlink check, one stable `mkdtemp` fallback). Follow-ups: camelCase secret names (`accessToken=…`) and long names are redacted, any value under a secret-named key is hidden, junctions are skipped on Python 3.10/3.11, guard markers in soak replies count wherever they appear; redaction regex is linear again on dotted/dashed blobs, numeric usage values (`max_tokens`) are kept, only real junction reparse points are skipped, the fallback scratch dir is lock-protected; numeric secrets under secret-named keys are hidden again (only numbers under plural `*tokens` usage keys are exempt), and the secret-name pattern has no prefix limit.
- Bug hunt, round 10 (models/router/soak/audit): model failover appended a stale loop variable instead of
  the tier models (crash or duplicates, tiers never reached); the audit log missed `OPENAI_API_KEY=…`,
  quoted JSON secrets and secret-named dict keys, and could raise on `Path`/set values; soak: a hanging
  verify command killed the whole campaign, checkpoints/summary kept unredacted output, a partly
  invalid checkpoint half-resumed, unpriced models got an invented cost, and "unsuccessful" counted as a
  success claim; corrupt session/model JSON values (`"messages": null`, `"cost_per_1k": "free"`) no
  longer break loading; shell completion lists the newer subcommands.
- Bug hunt, round 9 (`cli.py`): `rbit -a ask|review|…` silently started the TUI in build mode (the TUI
  accepts plan/build only now); the headless test gate reported only the fix round, ran after failed
  edits, and exited 0 even when tests still failed (now merges both rounds, counts successful edits,
  re-runs the gate and exits 1); `--trace-log` wrote nested tool arguments unredacted; `soak --resume`
  without `--log-dir` started over (picks the latest checkpointed run); `doctor --fix-shim` crashed on a
  non-ASCII Windows user name; `sandbox policy` printed a traceback for refused workspaces; `/v1/usage`
  `cost_usd` is today's only and is now also named `cost_usd_today` (old key kept as an alias). Review follow-ups: the gate exit code survives a failing fix round or re-check, and the stored message is no longer rewritten with merged tool calls; soak traces redact nested arguments; jsonl `done.ok`/json `test_gate_failed` report a failed gate; an orphaned `[auto]` fix message is dropped when its round fails.
- Bug hunt, round 8 (TUI): the debounced session save at exit never ran (a thread worker started from
  `on_unmount` is cancelled first), losing the last ~1.2 s of edits; expanding a tool card or the
  reasoning line did not change its height, so the new lines stayed clipped; prompt history (F3) and
  session search (ctrl+f) could not be driven from the keyboard (Enter did nothing / always hit 0); the
  Todo dialog's `ctrl+d` never reached it (the focused Input eats it) — it is `f4` now; the inline diff
  dropped removed `-- comment` / added `++i` lines and drifted its line numbers; LLM session titles
  never replaced the first-prompt stop-gap; switching session left the previous session's undo history
  live (`/undo` reverted another session's files); `p` on an edit prompt granted it and stored a junk
  bash prefix; the model list jumped back to the top when discovery finished; "load older messages"
  and `/pin` rebuilt the chat mid-turn, detaching the running tool cards.
- Bug hunt, round 7 (tools): `(rm -rf /)`, `echo $(rm -rf ~)`, backticks and `bash -c '...'` slipped past the
  destructive-command guard (nested commands are now checked); `read_many_files` ignored `read` deny
  rules and `lsp rename`/browser screenshots/artifact writes ignored edit rules and Plan/`--readonly`
  modes; the `git` tool printed secret files (`blame .env`) that `read` refuses; `write` on a UTF-16
  file dropped its BOM and produced garbage, new files were created `0600` instead of the umask default,
  and a write to a symlink replaced the link; `webfetch` mangled non-HTML (indentation, `<int>`) and cut
  at 6000 characters without saying so; `bash_sandbox` blocked `curl https://...` as a "drive path";
  `image_generate` always failed (HTTP 400) with `gpt-image-1`; ripgrep ignored nested `node_modules`.
- Bug hunt, round 6 (agent engine): native Ollama chat went to `/v1/api/chat` (404) and a stripped
  `ollama/` id was priced and sized as an unknown 200k model (no compaction, free model charged against
  the cost cap); mid-turn compaction could leave a `tool` result without its call (provider 400) and
  `/compact`-style predictive compaction opened the history with an assistant message (Anthropic and
  Gemini 400); autopilot recorded guard/limit/provider-error replies as "completed" and never resumed
  an "incomplete" run; failover/fallback decided from a stale "did it write?" flag (any non-read-only
  tool now counts, recomputed per decision) and could overwrite real edits with the built-in agent;
  subagent tool calls without provider ids got mismatched ids; the design skill fired on substrings
  (`build`, `apply`); odd provider price shapes crashed model discovery and negative prices lowered
  budgets; a commit-message cleanup ate a leading "text".
- Bug hunt, round 5 (install/policy/trust/migrate/envscrub): `RBIT_PASSPHRASE` (decrypts saved
  sessions) and `ANTHROPIC_AUTH_TOKEN`/`GH_TOKEN`/`*_API_KEY`/`*_AUTH_TOKEN`/`*_PASSPHRASE` were passed
  to every child process; `"prompt_injection_guard": false` kept the guard on; the MCP risk
  classifier read `deleteRepo`/`dropTable`/`execute_command` as plain writes (so they ran unattended
  headless); `rbit trust` showed only the first 160 characters of a value it then trusted in full,
  printed terminal escapes/bidi marks raw and spelled a string MCP command letter by letter — it now
  shows everything (or says it was truncated) with control characters made visible; re-installing a
  skill from its own copy, or any failure while copying, deleted the install (the new copy is built
  aside and swapped in); `rbit migrate` dropped a `$1` budget (`1 == True`), revoked trust in the
  user's own `hooks` (it added `timeout_s`), was not idempotent (a backup per run, two runs a second
  apart overwrote the pristine one) and called an unreadable config "up to date"; hook output
  clipping truncated untouched values and synchronous hooks froze the loop with no timeout; the
  "cheapest" router policy could pick an 8k-context model.
- Bug hunt, round 4 (LSP/MCP/plugins/formatters): parallel `lsp` calls started several language servers
  (one leaked) or sent `didOpen` before the handshake finished — start-up is serialised and a crashed
  server is restarted; hover/definition/references/symbols/rename now send the file's current text
  first (an edited or never-opened file was answered from stale text or an error); published
  diagnostics are matched by normalised path (percent-encoding, drive letters), so files no longer look
  clean; `lsp rename` rewrote CRLF files to LF, replaced non-UTF-8 bytes, split lines on form feeds,
  dropped edits at the end of the file and reversed same-position insertions — edits are now applied
  to the exact bytes, atomically. MCP: a large JSON-RPC line killed a *sandboxed* server (64 KiB
  stream limit), closing the client turned an in-flight call into `CancelledError`, and empty
  arguments were dropped. A plugin whose `register()` or `setup()` raised stopped every later plugin
  from loading or left its hooks running; a user `npx` formatter was silently dropped.
- Bug hunt, round 3: the browser tool's SSRF check covered only the first URL — a public page could
  redirect (or be clicked) to `169.254.169.254`/localhost and the text came back to the model; every
  request now passes the guard, redirects are followed hop by hop, and the (persistent) Playwright
  session runs on one dedicated thread (the sync API fails across threads) and is torn down fully
  after a failed launch; the page title is treated as untrusted and U+2060-2069 no longer hide an
  injection phrase. `ssh_exec`/`docker`/`gh` children no longer inherit stdin (under `rbit acp` they
  could swallow protocol messages), are capped, killed with their group on timeout/cancel and reaped.
  The terminal shell and the browser are stopped when the TUI quits, after each `rbit serve`/ACP turn
  and at interpreter exit (they were orphaned). ACP: attached files (`resource`/`resource_link`) reach
  the model, and a cancelled prompt leaves no unanswered user message. Subagents: names are found
  regardless of case, `tools: [a, b]` parses, a `mode: build` agent without `tools:` can edit, and a
  config agent replaces the builtin of the same name.
- Bug hunt, files reviewed one by one: the persistent `terminal` tool corrupted output (multibyte
  characters split across reads, a stripped leading space in ` M file`, deleted lines that looked like a
  Windows banner), left `sleep`/servers running after a timeout or interrupt, let `read`/`cat` swallow
  its end marker and hang, and grew without bound on `yes`: it now runs commands in their own process
  group with stdin detached, keeps incremental UTF-8 state, resets on cancellation and caps output;
  lock files (`rbit/lockfile.py`) can no longer be seen empty and taken over while live (two TUIs / two
  schedule runners both "won"); schedules are saved under a lock with unique temp files (concurrent
  adds lost updates or raised), reject absurd horizons (`every 99999999999d` broke listing), skip
  junk entries, scan cron in ~366 steps instead of 527k and keep `09:00` at 09:00 across DST;
  `rbit service stop` no longer forgets a live server it cannot verify, escalates to SIGKILL, and
  `start` checks that *its* child answers with its token (another app on the port passed `/health`);
  a checkpoint id cannot escape its folder, a manual checkpoint named "automation…" is not pruned as an
  automatic one, corrupt sessions are warned about once instead of on every poll, and asking for session
  encryption without a passphrase/`cryptography` now warns instead of silently saving plain text.
- Bug hunt (fuzzing, review): `write` with a missing/`null` `content` truncated the file or wrote the
  text "None" (and `edit` with a missing `newString` inserted "None"): they are now errors, and a JSON
  object as `content` is serialised as JSON; `apply_patch` stripped trailing whitespace from context
  lines and left `"\n"` in a file it emptied; a stray non-object line in the usage ledger crashed the
  budget check; `rbit serve` read the string `"false"` as `approved: true` and stringified lists sent
  as `prompt` (typed fields are now validated, 422); a plugin source starting with `-` was passed to
  `git clone` as an option (`--upload-pack=<cmd>`), and plugin git calls could hang on a prompt; the
  agent's `git` tool and the risk review ran programs named by a repository's own config (`core.fsmonitor`,
  external diff) — all git calls on the workspace go through `rbit.gitsafe`; provider errors say what to
  do for the status (no `/connect` hint for 429/5xx) and an HTML page instead of an SSE stream is
  reported instead of "(empty reply)"; a client hanging up no longer prints a server traceback.
- Terminal UI polish: the Todo dialog footer was cut off ("esc sa"); the prompt-history dialog had
  a differently styled input and an empty body (now "No prompt history yet."); right-aligned hints in
  lists no longer run under the scrollbar; context sizes read `1M`, not `1000k`; the answer to "create
  a file" no longer shows `((+13 -0))`; the busy hint shows how long the turn has been running.
- Terminal UI: the model and prompt-history shortcuts were `ctrl+m` and `ctrl+h`, which terminals
  deliver as Enter and Backspace, so they never fired. They are now `f2` and `f3` (the old keys stay
  as aliases for terminals that can tell them apart); stop-background, collapse-cards and sidebar
  width have `f6`-`f9` next to the `ctrl+shift` combinations that most terminals cannot send.
- Terminal UI: `"bindings"` in the config file did nothing; they now rebind the action, and the
  on-screen hints follow.
- Terminal UI: on a short or narrow terminal the logo, tip and provider name give way so the prompt
  box is never cut off; the sidebar no longer claims "LSP python Ready" when nothing runs and hides
  Ollama when it is simply not installed.
- Desktop: the saved model is restored (`current` vs `active`), tool calls and their output are shown
  live and in loaded sessions, errors and a dead backend are shown instead of swallowed, Stop works
  before the session id arrives, session rows are keyboard-reachable and deleting asks first, Markdown
  lists/headings/italics/links render, Enter during IME composition no longer sends, plus focus
  outlines, `prefers-reduced-motion`, a light theme and a narrow-window layout.
- Lint: loop-variable and `zip(strict=)` findings; invalid escape sequences in tests.

- `rbit plugin add|check|update|remove <package>` was unreachable (a second `plugin` command
  shadowed it, and its handler was defined twice); the package commands are routed again, and
  `remove <name>` prefers an installed project plugin.
- Sandbox: the Linux bubblewrap launcher also protects `.git/config` and masks system credential
  files (`/etc/shadow`, ...) as the Landlock launcher does; the macOS profile protects `.git/config`;
  `rbit sandbox status/check` no longer says `shell_sandbox` is `strict` when it is not.
- Type fixes found on the way: a possible `None` call in the streaming path (`on_stream_chunk`) and a
  slash-command handler that fell off its end instead of returning `False`.

### Added

- `locale` setting (`auto` | `ru` | `en`, default `auto` from the environment): TUI notices are
  translated through `rbit.i18n` instead of being hard-coded in one language.
- `RBIT_SHELL_SANDBOX=off|auto|strict` sets the default sandbox mode; the desktop app starts its
  backend with `auto`.
- Schedules: prompt length, agent, model and count are validated (`MAX_PROMPT_CHARS`, `MAX_SCHEDULES`).
- `scripts/render_distribution.py` fills the Homebrew formula (and Scoop/winget when a Windows zip
  exists) with the real version and SHA-256; the release workflow attaches the result.

### Changed

- CI also runs Python 3.13, `ruff` (`F,E9,B,PLE`) and mypy on the whole `rbit` package (it was 2
  files); the release workflow runs them too before publishing.
- `shell_sandbox` stays `"off"` by default for the CLI; `"strict"` in `trust.py` is only the value an
  untrusted project config may *set* (it narrows access).
- `rbit serve` agent descriptions are English (API text), the mode list has all six modes.

### Added

- **OS-level sandbox for everything the agent starts (`shell_sandbox`).** `"auto"` runs
  programs inside the sandbox when the machine has one, `"strict"` runs them there or not at
  all (default `"off"`). Covered: `bash`, the persistent `terminal`, `git`/`ripgrep`/`ruff`
  that rbit runs itself, project formatters, language servers (LSP) and MCP servers. Inside,
  a program can read and write the workspace and a private scratch folder, read the system
  and the interpreter, and nothing else: not the home directory (`~/.ssh`, `~/.aws`,
  `~/.rbit` with the API key), no network (not even loopback), no sight of other processes,
  no way to gain privileges, and an environment cut down to an allowlist (a key nobody
  thought about is not inherited). Settings: `shell_sandbox_network`, `shell_sandbox_read`,
  `shell_sandbox_write`, `shell_sandbox_env`, and a per-server `"sandbox": {...}` block for
  MCP servers. Python plugins run inside rbit itself, which no OS sandbox can confine, so
  under `strict` they are not loaded.
  - **Linux:** a built-in launcher (no extra software): user/mount/pid/net namespaces, a
    private `/proc`, Landlock, seccomp (no `ptrace`, `mount`, `unshare`, `bpf`, `io_uring`,
    nested namespaces...), `no_new_privs`, empty capabilities. It never runs the command
    unconfined if a step fails. bubblewrap is the fallback.
  - **Windows:** AppContainer plus a Job Object (process-tree kill, process cap, no clipboard
    or desktop access, only the three standard handles inherited). Access is granted through
    ACL entries recorded in `~/.rbit/sandbox-grants.json`; `rbit sandbox cleanup` removes
    them. The project's own `.rbit` folder is closed to the sandbox, PowerShell runs on a
    workspace-rooted drive, and `shell_sandbox_network` adds the `internetClient` capability.
  - **macOS:** `sandbox-exec` with a generated profile.
  - `rbit sandbox status` and `rbit sandbox check` report the backend and *measure* the
    isolation on this machine (12-14 checks that start real programs: what must work works,
    what must be denied is denied). The test-suite runs the same checks.
  - A project's `.rbit/config.json` can switch the sandbox on but not off or wider (see
    `rbit trust`).
  - **Audited and verified on:** Windows 11 (AppContainer, 15/15 checks) and Linux (WSL2
    kernel 6.18, 22/22 checks as `nobody` and as root). **Not run on macOS**: the profile is
    covered by tests of the generated text only and it leaves most of the home directory
    readable. A kernel or OS vulnerability can defeat any sandbox; DPAPI is not a boundary on
    Windows. See `docs/security/sandbox-audit.md` (findings, fixes, re-test evidence) and
    `docs/security/macos-verification.md` (how to check a Mac).
  - **Fixed after two independent red-team audits:** unix sockets outside the workspace
    (ssh-agent, docker, D-Bus, the WSL bridge) are no longer reachable on Linux (the launcher
    builds a new root with `pivot_root`; abstract sockets, `AF_VSOCK` and more are blocked);
    `/etc/shadow`, `.rbit` and `.git/hooks` are masked or read-only; an MCP entry's `cwd` can no
    longer become the sandbox workspace; folders that are or contain `~/.ssh` and friends are
    never granted; `rbit trust` now shows an MCP entry's `cwd`, `sandbox.*` and variable names;
    on Windows hard-linked files are not opened through a workspace grant, each set of extra
    folders gets its own container identity, `.git/hooks` is read-only, the grants ledger tracks
    folder identity, the job has a memory limit, and programs run on a private desktop.
  - Separate from the older `bash_sandbox`, which is a best-effort text check for path
    escapes in the command.

### Security

- **A cloned project's `.rbit/config.json` can no longer run programs or widen permissions
  on its own.** MCP/LSP servers, plugins, hooks, formatters, `permission_mode`,
  `auto_approve`, `allow` permission rules, `allow_outside_paths`, `allow_secret_reads`,
  `instructions`, `api_base` (where the API key is sent) and similar settings are ignored
  until you trust them with `rbit trust` (`--status`, `--yes`, `--revoke`). Trust is kept
  per workspace and per setting in `~/.rbit/trust.json`, as a fingerprint, so a changed
  value must be trusted again. Settings you change yourself (`mcp add`, `/connect`,
  `plugin enable`, the permissions dialog) are trusted automatically; `deny`/`ask` rules
  and everything harmless keep working. `RBIT_TRUST_ALL=1` restores the old behaviour.

- **`bash` fails closed when nobody can approve a command.** Unlike `terminal`, it ran any
  command if the executor had no approval channel. Now such a command needs a standing
  approval: `rbit run`, ACP and `--auto` already set one; otherwise a `shell` allow rule or
  the `commands`/`auto` permission mode. Read-only commands are unaffected. Visible effect:
  `rbit watch --run` no longer lets the agent run mutating shell commands unless the project
  is configured to allow them.

- **The daily budget binds every client, not only the TUI.** `daily_budget_usd`,
  `model_budgets` and `daily_token_limit` (with `budget_mode: strict`) were checked only in
  the TUI, and only the TUI booked spend in the usage ledger, so `rbit run`, `serve`, ACP and
  `watch` ignored the cap and `/usage` under-counted. The engine now always uses the
  workspace ledger and checks the guard before a turn.

- **Child processes no longer inherit the agent's LLM API keys everywhere.** Only `bash`
  stripped them; the interactive `terminal` tool, project formatters, `git`, `ripgrep` and
  `ruff` started with the full environment, so `echo $OPENAI_API_KEY` in `terminal` (or a
  hostile repo's formatter/git config) could read the key. They now all use
  `rbit/envscrub.py`, whose list also covers more providers (Perplexity, Fireworks,
  Cerebras, NVIDIA, Replicate, SambaNova).

### Fixed

- **`grep` finds text in legacy-encoded files.** With ripgrep installed, a Cyrillic (or any
  non-ASCII) pattern silently skipped cp1251/cp1252 files, because ripgrep reads UTF-8 only.
  Non-ASCII patterns now use the built-in search, which decodes each file the same way
  `read` does; ASCII patterns still use ripgrep.
- **Files that are not UTF-8 can be edited.** `edit` read such a file as UTF-8 with
  escapes, so the model's text (real Cyrillic) never matched the bytes. The file's
  encoding is now detected (UTF-8, UTF-8/16/32 with BOM, otherwise cp1251 for Cyrillic
  text or the locale's / cp1252 code page), `read`, `grep` and `symbols` show decoded
  text, and `edit`, `multi_edit`, `apply_patch` and `write` keep the file's encoding
  and line endings. Untouched bytes always round-trip exactly; characters the code page
  cannot hold (an emoji in a cp1251 file) are refused with a clear message instead of
  corrupting the file. New files are still UTF-8.
- **DNS rebinding in `webfetch` / image downloads.** The host was resolved for the SSRF
  check and then again by httpx when connecting, so a DNS server could answer a public
  address first and `127.0.0.1` second. Requests now connect to the address that was
  validated (the `Host` header and TLS name stay the original host).

- **`model_router` was never used.** The smart router (tiers, pin, policy) and its
  `never_switch_mid_task` guard existed but nothing called them. When
  `model_router.enabled` is set, `run_turn` now routes the request (announced as a
  `router: <model> [<tier>] — <reason>` status line). With `never_switch_mid_task`
  (default on) the model only changes on a session's first request or on an
  explicit pin. A disabled router leaves the selected model alone, and the older
  `model_routing` (light/heavy) is skipped while the smart router is active.

- **Bug hunt (core, CLI, TUI).**
  - Linux: the persistent terminal no longer echoes every typed line twice (the shell now runs
    without a forced `-i`/readline pair).
  - `lint` fallback is only "clean" when the checker really reported `0 issues`.
  - `rbit serve` liveness ignores zombies and processes that merely mention `serve`.
  - Toast notifications show `[brackets]` literally instead of swallowing them as markup.
  - The diff viewer survives diffs that contain Markdown code fences.
  - `set_setting` (used by `pair` and plugin install) backs up an unreadable `config.json`
    instead of replacing it with a one-key file.
  - `sessions prune 1M` means one month (it was one minute); `config set auto_approve no`
    stores `false`, and a text `"no"`/`"off"`/`"0"` no longer switches confirmations off.
  - OpenAI/HTML exports and saved sessions mask secrets (shell commands, diffs, messages)
    the way the Markdown export already did.
  - Rewriting a whole file keeps its UTF-8 BOM; untrusted-content fences cannot be closed by
    the content itself; `todowrite` accepts plain-string items; SSE events with U+2028/U+0085
    inside JSON are no longer cut in two; `_strip_blocks` no longer drifts on `İ`.
  - Reasoning tokens are no longer billed twice in cost estimates.
  - `/retry` resends the user's own prompt, not the app's `[auto]` self-check follow-up; the
    debounced session save is flushed before the session lock is released.

- **Undo and session fixes.** A refused `/undo` (file edited after rbit's change) no longer
  throws the snapshot away; `/undoturn` skips a conflicting file, restores the rest and says
  how many it skipped; `/new` forgets the previous session's undo history; `/clear` is saved;
  `!cmd` typed while the agent is busy stays in the input; `/cost` shows no literal `**`.
- **Smaller fixes.** `read` and `grep` count lines like editors do (form feed, U+2028 and U+0085
  no longer shift line numbers); project memory no longer glues a bullet onto an unterminated
  line or drops "use pytest" because "use pytest -x" exists; `/usage` groups by local day.
- **Command palette** gains "Undo every file edit of the last turn" and "Show estimated cost".

## [1.6.0] - 2026-11-18

Closes every remaining actionable item in `docs/RBIT_BLUEPRINT.md`: 132 of 134
done, 2 (desktop control, cloud/team) deliberately out of scope.

### Fixed

- **The answer appeared to be missing after tool activity.** A model normally
  writes a sentence before calling a tool, which mounts the live answer card
  first; tool cards were then appended at the *end* of the log, i.e. after the
  answer. After a dozen reads the reply sat far above them, so scrolling to the
  bottom showed only tool cards and the end-of-turn file recap. Tool cards are
  now inserted above the live answer card, so the reply always grows at the
  bottom of the log. Verified by removing the fix: the regression test fails, and
  the on-screen check loses both the start and the end of the answer.

### Added

- **Hook limits** (`hooks.timeout_s`, output cap, per-session call budget). Hooks
  are third-party code run on every tool call, so a hung one froze the turn.
- **Plugin approval gate.** `rbit plugin install` leaves a plugin *disabled*;
  `rbit plugin enable <name>` opts in. Code that arrives inside a cloned repo
  therefore cannot run just because the repository was opened.
- **MCP tool risk classes** (`read` / `write` / `destructive`) derived from server
  annotations or the tool name, enforced through the permission engine. A
  destructive tool with no rule and no confirmation channel is refused rather
  than guessed at.
- **Subagent budget caps** (`subagent_max_steps`, `subagent_max_cost_usd`). A
  nested agent loop no longer spends invisibly.
- **Router policies** `cheapest` and `best_value` with `max_cost_per_1k`, plus
  `check_capabilities()` verifying tool calling and context size before a model
  is switched to.
- **`rbit selftest`** — post-upgrade verification against a throwaway workspace
  (imports, tool schema, storage round-trip, permission engine, injection guard,
  external tooling, config). `--json` for CI.
- **Dry-run** (`rbit.selftest.simulate`) reporting what a tool call would do
  without performing it.
- **`rbit skill install/list/verify`** — install from a Git URL or local path,
  record the origin and a content digest, refuse to clobber a locally modified
  install without `--force`, and report drift.
- **`rbit plugin list/install/enable/disable/remove`** with a validated manifest.
- **`rbit migrate`** — config upgrades (`budget_usd` → `daily_budget_usd` +
  `budget_mode`, `auto_approve` → `permission_mode`, explicit safety defaults)
  with a timestamped backup and a `--dry-run`.
- **`rbit diag`** — diagnostic bundle (environment, redacted config, instruction
  sources, self-test, recent actions) for bug reports.

### Notes

- `hooks.require_approval` defaults to `false` because a config-listed plugin was
  placed there by the user; set it to `true` to gate every hook by name.
- MCP manifest and config reads accept a UTF-8 BOM, which Windows editors write by
  default.

## [1.5.0] - 2026-11-18

Implements the CLI Feature Blueprint (`docs/RBIT_BLUEPRINT.md`), renamed from
DreyzeCode to rbit. Every item below is covered by tests.

### Added

- **`RBIT.md` project instructions.** `RBIT.md` is now the first instruction file
  rbit looks for, ahead of `AGENTS.md` and `CLAUDE.md`, which stay supported for
  compatibility. `discover_instruction_sources()` reports *which* files are
  active, and `/status` and `/doctor` show them — silently loaded rules are
  impossible to debug.
- **Audit log** (`rbit audit`). Append-only JSON Lines in
  `.rbit/audit/YYYY-MM-DD.jsonl` recording every tool call and permission
  decision: tool, arguments, outcome, summary, duration, session, agent mode.
  Secrets are redacted at every nesting depth before writing. Actions:
  `summary`, `tail`, `path`, `clear`, with `--day` and `--json`.
- **Usage ledger and Budget Guard** (`rbit usage`). Per-call accounting of
  input/output/reasoning/cached tokens and cost in
  `.rbit/usage/YYYY-MM-DD.jsonl`, with daily `daily_budget_usd` /
  `daily_token_limit`, per-model `model_budgets`, thresholds at 50/75/90/100%,
  a burn-rate forecast, and JSON/CSV export. `budget_mode: strict` stops a paid
  call *before* it happens; concurrent calls are counted via reservations so
  parallel requests cannot jointly overshoot the cap. Cost is never invented —
  an unknown price marks the record `priced: false` instead of guessing.
- **Smart model router** (`rbit/router.py`). Classifies a task into
  `fast` / `balanced` / `deep` and picks the configured model per tier. The
  decision always carries a reason (`RoutingDecision.describe()`), a user pin
  wins, an unavailable model falls back to the current one, and
  `never_switch_mid_task` keeps the model stable during a task.
- **Prompt-injection guard** (`rbit/guard.py`, `prompt_injection_guard`). Web
  pages and search results are fenced in `<<<UNTRUSTED_CONTENT>>>` markers with an
  explicit "this is data, not instructions" warning; high-severity findings add a
  security notice naming them. Modes `off` / `warn` (default) / `strict`, where
  strict refuses the content outright. Detection covers instruction overrides,
  role changes, system-prompt and secret exfiltration, tool coercion, fake
  system blocks and hidden Unicode. Findings are audited.
- **Guarded `git bisect`** in the `git` tool: `status`, `start`, `good`, `bad`,
  `skip`, `reset`, `log`. Mutating subactions go through the permission engine.
  `git bisect run` is refused by design — it would execute an arbitrary command
  for every step.
- **`/plan`, `/execute`, `/bug`.** `/plan` forces Plan mode (where the mutating
  tools are disabled, so nothing can be written by accident) and asks for a plan
  plus todo. `/execute` returns to Build mode and runs the plan, reusing the last
  assistant message when no task is given. `/bug` drives a reproduce → isolate
  (bisect) → prove-with-a-test workflow.
- `docs/RBIT_BLUEPRINT.md`: the full checklist with per-item status.

### Fixed

- Audit redaction now recurses into nested values. Tool arguments arrive as a
  dict, so redacting only top-level strings let
  `{"command": "export API_KEY=..."}` through to disk.

## [1.4.4] - 2026-11-18

### Fixed

- **The answer could still end up below the fold.** `pin_to_end()` respects
  `stuck_to_bottom` so it never fights a user who scrolled up — but at the end of
  a turn that is exactly wrong: the user scrolled up *while tools were running*,
  and the answer they asked for must be shown. Revealing used the timid path, so
  it silently did nothing. `ChatScroll.reveal_tail()` scrolls unconditionally and
  `_reveal_turn_result()` uses it.
- **The reveal gave up too early.** It re-pinned on three fixed timers
  (0.08/0.25/0.6 s). On a long session (measured: 533 widgets, 12 384 virtual
  rows) the reply card takes far more frames to reach its final height
  (compose → Markdown render → reflow of tables and fences), so every pin fired
  before the growth and the tail stayed hidden. The reveal now repeats after each
  refresh until the content height stops changing, bounded by a 3 s deadline.
- `ChatScroll.watch_scroll_y` no longer mistakes a pin for a user scroll when the
  pin target is 0 (an empty or short log), which used to keep auto-follow on after
  the user had scrolled to the top.
- `RbitApp._sync_ui()` returns early once the app is no longer running, so a turn
  worker finishing during quit/teardown cannot crash on `NoMatches`.

## [1.4.3] - 2026-11-18

### Fixed

- **A slash command needed two Enters.** Typing `/effort` and pressing Enter only
  rewrote the input to `/effort ` and did nothing; the menu opened on the second
  Enter. The completion handler treated a slash command like a file path — a
  fragment to be spliced into a longer prompt — even though a slash command is a
  complete action. Enter now resolves the command and runs it immediately; a
  partial `/eff` picks the highlighted match and acts. A bare `/` stays inert so
  it cannot launch whatever happens to sort first, arguments
  (`/permissions auto`) survive, and `@file` completion still fills in without
  submitting, because a path really is only part of a prompt.

## [1.4.2] - 2026-11-18

### Fixed

- **The answer was invisible after tool activity.** A turn could finish with
  every tool card on screen and the model's reply nowhere in sight. Three
  separate causes, all on the same path:
  - `AssistantMessageCard.finalize()` did `query_one(Markdown)` inside a bare
    `except NoMatches: return`. When the live card was mounted by the *last*
    stream chunk it had not composed its children yet, so the final answer was
    silently dropped. It now retries once the children exist.
  - Nothing brought the user back to the reply when a turn completed. Auto-follow
    during a turn is deliberately timid so it cannot fight manual scrolling, but
    the end of a turn is exactly when the answer matters. `_reveal_turn_result()`
    re-attaches and pins after the final reflow — with repeated pins, because the
    card is mounted without awaiting and lands a frame or two later.
  - Submitting a new prompt now re-engages following (`pin_to_end(force=True)`):
    asking for something means wanting to watch it.
  - `ChatScroll.watch_scroll_y` no longer treats a programmatic pin as a user
    scroll. A pin lands on an offset that was current when it was issued while
    the content has usually grown since; judging that as "the user scrolled up"
    silently disabled follow for the rest of the turn.

## [1.4.1] - 2026-11-18

### Fixed

- **Streamed answers were cut off below the fold.** `scroll_end()` resolves
  against the *previous* maximum scroll offset, while mounting a card or growing
  a `Markdown` widget only reflows on the following frame. With a 20-chunk
  stream the viewport lagged 16 rows behind the content, so the beginning of a
  reply was visible but its tail was hidden. `ChatScroll.pin_to_end()` re-issues
  the scroll after each refresh and retries across the reflow frames; the live
  card and `finalize()` now re-pin after `Markdown.update`. The four direct
  `scroll_end()` call sites in the app were switched to the same path. Pinning
  still yields to the user: scrolling up clears `stuck_to_bottom` and stops it.

## [1.4.0] - 2026-11-18

### Fixed

- **TUI responsiveness.** Removed the blocking work that made the interface
  freeze for hundreds of milliseconds at a time:
  - `StorageManager.list_checkpoints()` re-read and JSON-parsed every
    checkpoint (each embeds full file contents) on every `_sync_ui()` — 38 call
    sites in the TUI. Measured **43.8 ms per refresh for 20 checkpoints
    (24 MB)**, **325 ms** for the 15 real checkpoints in a home workspace.
    Checkpoint index is now memoised against the directory mtime and the
    sidebar uses `checkpoint_count()`, which only counts directory entries:
    **0.026 ms (1665x faster)**.
  - `detect_git_branch()` ran `git rev-parse` synchronously inside
    `RbitApp.__init__`, freezing the first frame up to the 1.2 s timeout.
    It now resolves on a background worker thread.
  - Unfinished-session recovery called `list_sessions()` during `on_mount`,
    which parses every session file — **257 ms** of frozen UI on a
    home-directory workspace. Moved to a worker with the result applied via
    `call_from_thread`, and guarded against teardown (`NoMatches`).
  - `@file` autocomplete walked the whole workspace on every keystroke
    (`os.walk` over up to 2000 entries). Now debounced by 120 ms.
  - Session saves (`save_session()`) serialised the entire session and hit
    disk on the UI thread right after each streamed chunk. Now written on a
    dedicated worker thread.

### Added

- **Event-loop lag watchdog.** The 90 ms spinner tick doubles as a heartbeat:
  late ticks record how long the UI thread was blocked. Exposed as
  `RbitApp.ui_lag_stats`, shown in `/doctor` (`UI Lag: worst N ms, avg N ms`)
  and announced with an opt-in notification via `warn_on_ui_lag` in the config.
- `tests/test_ui_responsiveness.py` pinning all five fixes (checkpoint cache
  invalidation, no subprocess in the constructor, completion debouncing,
  cache-tolerant counting, lag recording).

## [Unreleased]

### Added

- Native SwiftUI iPhone client in `ios/` with liquid-glass tab bar, rbit theme,
  streaming NDJSON chat, tool cards, model/effort/agent pickers, avatar, themes
  and settings. Server side: `rbit mobile` LAN mode with a stable token,
  `rbit://connect` pairing links, optional QR output (`rbit[mobile]`), richer
  `/v1/status`, `/v1/agents`, `/v1/sessions/{id}` payloads, session abort,
  bearer/pair token auth and CI build for an unsigned IPA.
- Agent parity additions: `question` tool (TUI modal, clear non-interactive
  fallback), `artifact` storage/tool, `schedule` tool + `rbit schedule`
  (`list/add/remove/run-due`), auto-compaction for headless runs, model variants
  (`provider/model#low|medium|high`), and multi-provider websearch
  (Exa/Tavily/Firecrawl with DuckDuckGo fallback).
- Tools for terminal sessions (`terminal`), image generation (`image_generate`) and artifacts/schedules, plus model variants and multi-provider websearch.
- Cron-style schedules, schedule runner lock, MCP resource list/read tool, ACP session replay, terminal/image tools.
- Built-in `rbit-design` skill (with theme.css/liquid-nav.js/sheet.js/stickers.js references) (bundled, project/global overrides) with automatic activation when a UI request has no visual direction, plus opt-out `auto_design_skill`.
- LSP rename + document symbols, budget warnings/strict mode, `/editor` alias, PDF reads (extra `pdf`), `rbit test --changed`, `rbit gh issue|pr`, optional Playwright `browser` tool.
- OpenCode Go provider: `opencode-go/` model prefix, `x-opencode-session`, Go model catalog, verified live with Go subscription.
- Hook lifecycle (`before_edit`, `after_edit`, `before_command`, `after_command`, `on_error`, `on_stop`, `session_start`) and `git branch` action.\n- Blueprint batch: `read_many_files`, LSP definition/references/hover tool, `budget_usd` guard, `/cost`, `/usage`, `/status`, `/permissions`, `/agents`, `/provider`, `/hooks`.
- `rbit status` dashboard, `rbit config schema`, `rbit models --json`.
- Fast `rbit --version` and `--generate-completion` paths (~50ms), global `--no-color`, Windows/macOS smoke CI.
- CLI quality: `rbit config get/set/list/validate/edit`, `rbit permissions list/explain`, `rbit completion install/print`, `rbit logs`, global `--log-file`, mypy + CLI smoke in CI, pyproject metadata/keyring extra.
- Change-risk analyzer (`rbit risk`, `risk_review` tool) and session replay (`rbit replay`) with deterministic git-diff scoring.
- Server API bearer-token auth (`RBIT_SERVER_TOKEN`/service-generated token), pair-cookie flow for the web UI, 0600 service state, and keyring-backed multi-credentials.
- Native Google Gemini generateContent support (`protocol: gemini`) with functionCall/functionResponse loops.
- Native Anthropic Messages API support (`protocol: anthropic`) with tool_use/tool_result loop.
- Server API additions: `/v1/artifacts`, `/v1/schedules`, `/v1/fs`, `/v1/usage`,
  `/v1/config`, `/v1/skills`, `/v1/vcs/status`, `/v1/reload`, plus OpenAPI IDs.
- ACP: session modes (`build`/`plan`), per-session model selection, auto-approved
  tool permissions for editor clients.
- CLI parity: background `rbit service` (start/stop/status/restart/get/set/unset),
  OpenAPI-driven `rbit api`, `rbit debug` (agents/config/paths/heap-dump), package
  plugins (`rbit plugin add/list/check/update/remove`), multi-credential auth
  (`switch/export/import`), MCP OAuth token management (`mcp auth/logout`),
  `rbit upgrade`/`uninstall`/`reload`/`pair`/`mini`, `serve --cors/--service/--stdio`
  and `POST /v1/reload`.
- `rbit run` additions: `--worktree`, custom `--agent`, `--archived`, `--thinking`;
  global `--auto/--yolo` permission auto-approval; archived sessions are hidden from
  lists but still resumable.
- `rbit sessions --max-count/--json/--all`, `session import` from URL, richer `stats`
  (`--year/--tools/--cost/--full/--json/--limit`).
- Full MCP client: stdio + streamable HTTP servers from `mcp` (opencode-style) or
  legacy `mcp_servers`, `<server>_<tool>` namespacing, `/mcp add|remove|reload`,
  `rbit mcp list|test|add|remove`, live sidebar status.
- Permissions policy: ordered `permissions` rules (`allow|ask|deny`, last match wins,
  wildcards), legacy `permission` map, per-agent rules, `external_directory` boundary,
  interactive "always allow" memory, shell deny-before-execute.
- Project instructions: hierarchical `AGENTS.md`/`CLAUDE.md`, global rules,
  `instructions` globs and remote URLs (cached), injected as `<rules>` blocks.
- Opt-in formatters (`formatter: true|{...}`): ~25 built-ins plus custom commands,
  environment/extensions overrides, auto-run after write/edit/multi_edit/apply_patch.
- LSP client: pyright/pylsp, TypeScript, gopls, rust-analyzer, clangd, bash/yaml/json/
  css/html, zls, terraform-ls, lua, php, ruby, swift and custom servers; diagnostics
  tool uses LSP when `lsp` is enabled, with built-in syntax fallback.
- Plugin hooks: local `plugins` modules plus entry points; `tool.execute.before/after`,
  `chat.params`, and `event` hooks with mutable contexts.
- Skills: model-callable `skill` tool, `.rbit/skills/*.md` and `*/SKILL.md`, global
  skills, frontmatter descriptions, `{args}` substitution, prompt listing.
- Subagents: custom `.rbit/agents/*.md` (frontmatter tools/mode), read-only by default,
  `mode: build` opt-in, background runs, available-agent listing.
- `websearch` tool (DuckDuckGo HTML/lite, result parsing, cache, config switch) and
  URL/line-range attachments (`@file#L12-L34`).
- `rbit acp`: Agent Client Protocol server over stdio (initialize, session/new,
  session/prompt streaming chunks, cancel) for Zed-style editors.
- `rbit serve` now exposes OpenAPI at `/openapi.json`.
- Second-echelon features: `rbit watch` (file watcher with optional agent reaction),
  macro replay (`/macro`, `.rbit/macros/*.json`), `/mcp` server config manager,
  LSP-server detection in the sidebar/doctor, plugin loading (`rbit.plugins` entry
  points), config-driven keybindings (`bindings`), minimal ru/en localization
  (`i18n`, `locale` config), monorepo extra roots (`extra_workspaces`), voice input
  (`rbit voice`, optional sounddevice+whisper), pinned messages, prompt-history
  search (ctrl+h), /test /review /explain /deps, turn latency in the header,
  quiet mode, session lock, first-run doctor hint, OS notification on long turns,
  tool-output auto-truncation marker, move detection in diffs, /undoturn,
  HTML/OpenAI session export+import, SQLite storage backend, session schema
  migrations, encrypted sessions (Fernet, optional), `rbit backup`/`describe`,
  NO_COLOR support, `rbit stats` LOC/language/complexity metrics.

- `rbit serve` — local HTTP endpoint: `POST /v1/turns` streams a full agent turn as
  NDJSON (status/thinking/delta/tool_call/message), `GET /health` for readiness.
- opencode Console/Zen provider: models are discovered from
  `https://opencode.ai/inference/v1/models` (base `.../inference/openai/v1`), and the
  catalog schema (`limit.context`, `cost.text.*`, display names) is parsed. Store it as
  a config profile (e.g. `profiles.opencode`) and run `rbit --profile opencode`.
  Free `*-free` models are limited to the OpenCode client itself; paid models need credits.
- `rbit backup` — zips the `.rbit` state directory; `rbit describe` — project
  structure, languages and README head.
- `rbit run --readonly` (and `readonly` config): read-only session — mutating tools
  and bash are rejected; `rbit run --prompt-profile fast|careful|reviewer|docs`.
- Prompt profiles: `fast` (terse), `careful` (defensive), `reviewer` (read-only,
  mutating tools rejected), `docs` (no bash/subagent).
- Turn planner: build-mode prompts ask for a 1-3 line plan before the first tool call;
  the first plan line appears in the status line.
- Self-check: after a turn that mutated files, diagnostics run over them; a single
  automatic fix round is dispatched when issues are found (`self_check` config).
- Prompt caching: system message carries `cache_control: ephemeral` for
  OpenRouter/Anthropic bases (`prompt_caching: auto|on|off`).
- Native Ollama `/api/chat` path (NDJSON streaming, `thinking`, dict tool arguments)
  when the base points at :11434.
- `model_routing` (light/heavy) by task size, attachments and keywords;
  `model_capabilities` overrides the tools heuristic (gemma/phi/tiny families get no
  tools in the payload).
- Provider model listings parse `context_length` and OpenRouter-style per-token
  pricing into `cost_per_1k`.
- `notebook` tool: cell-level read/set/insert/delete for `.ipynb` with undo snapshots.
- Cost estimate in the assistant card meta (tokens × provider price).
- Phrase-based mode switch: prompts starting with "спланируй/составь план/plan:" run
  in Plan mode, "делай/исправь/implement:" in Build mode.
- Distribution: Dockerfile + ghcr workflow, release + PyPI publish workflow, composite
  GitHub Action (`action.yml`), Scoop/winget/Homebrew manifests, MkDocs site,
  vhs demo tape (`demo/demo.tape`).

### Changed

- bash sandbox (`bash_sandbox` config): best-effort path restriction to the workspace.
- `rbit/stats` items and the full IMPROVEMENTS.md backlog are closed (76 → 100 items).
- Prompt queue: a prompt submitted while the agent is working is queued (preview in
  the status line) and runs automatically when the current turn finishes; Esc clears
  the queue.
- Tool-argument streaming feedback: while the model streams tool-call arguments, the
  status line shows `стрим аргументов: write · 1.2 KB` (on name change or ~512 bytes).
- Sidebar "Modified Files" entries are clickable and open a unified diff modal
  (session start vs current file state).

- Model fallback to `rbit/smart-local` on HTTP 401/404 responses.
- `rbit run --stdin`, `--output-format jsonl`, and `rbit commit` (`--apply`).
- Shell completion via `rbit --generate-completion bash|zsh|powershell`.
- Config profiles with `--profile <name>` overlays from `config.json`.
- `F1` help screen, Ollama sidebar status, high-contrast theme, compact mode.
- Inline `Thinking...` spinner in the chat feed, shown only while a model
  request is in flight. Click it (or the collapsed `Thought for Ns` line) to
  reveal the model's reasoning in gray; reasoning deltas are streamed from the
  provider via `on_reasoning_chunk`.
- `bash` timeout argument and background execution.
- Readable Markdown `webfetch` output with a 10-minute cache.
- ripgrep-backed `grep` when `rg` is available.
- Custom provider headers via `extra_headers`.
- `/connect` imports every model from the provider's `GET /models` under its own
  category in the model picker and caches them in the config.
- Automatic model discovery: cached provider models load immediately, refresh in the
  background at startup, on `/connect`, and whenever the model picker opens.
- Reasoning effort selection (`/effort`, `--effort`, picker modal) for o-series,
  DeepSeek R, QwQ, and other thinking models via `reasoning_effort`.
- `apply_patch` tool: applies multi-hunk unified diffs with context validation and can
  create files.
- Background `bash` processes can be stopped from their card, with `Ctrl+X` as a
  stop-all shortcut.
- Session search via `Ctrl+F` / `/search` across messages and tool output.
- `rbit update [--check] [--json]` checks PyPI and upgrades the installed package.
- Agent `todowrite` updates now refresh the sidebar and todo manager immediately.
- Partial assistant answers are saved with an `interrupted` marker when `Esc` cancels a turn.
- Tool cards expand with `Enter`; `Ctrl+E` collapses every expanded card.
- Chat scroll sticks to the bottom only while the user is already there.
- Workspace path validation rejects reads/writes outside the project unless
  `--allow-outside` or `allow_outside_paths` is set.
- Turn budget controls: `max_steps` caps tool-calling rounds and `max_cost_usd`
  stops the turn when the estimated spend is exceeded.
- Crash recovery: an interrupted turn marks the session `finished: false` and
  reloads it automatically on next launch.
- History renders in windows of 30 cards with a "load older" link for long sessions.
- Right-click a tool card copies its path, command, or pattern; `Ctrl+R` retries
  the last prompt and error notices hint at `/connect` for auth failures.
- Colored diff cards: `+` lines are green and `-` lines red with a dimmed line-number
  gutter, and `(+N -M)` counters in card headers are tinted to match.
- Fenced code blocks in assistant replies render with a dark panel and syntax
  highlighting; inline commands and tool output have distinct styling.
- Consistent tool-card labels for Read/Write/Edit/Patch/Bash/Glob/Grep/WebFetch and
  Symbols/Diagnostics/Lint/Git/Subagent, and command output is prefixed by a `│` gutter.

### Changed

- Bash output is dimmed and gutter-prefixed so commands stand out from their results.
- The `шаг N/M` counter was removed from the status bar; the agent loop now runs up to
  50 tool rounds by default (`max_steps` still overrides it).
- Visual polish toward a flatter, opencode-like layout: rounded prompt border, compact
  single-line session header, transparent user messages with an accent rail, slimmer
  sidebar showing the workspace name, and subtle gray scrollbars.
- Restored messages no longer show a stale `streaming...` suffix; it is reserved for
  the live card and replaced by the duration once the turn finishes.

- Session writes are debounced (1.2s) instead of rewriting the file on every stream
  chunk; pending writes flush on exit.
- File writes are atomic, ANSI escapes are stripped, and checkpoints rotate (20).
- Session saves no longer depend on ambient provider environment variables in tests.

### Fixed

- Saving the config while a profile is active (`--profile` / `RBIT_PROFILE`) now updates
  that profile instead of flattening its values into the root config and silently
  switching the default provider.
- Pasting large/multi-line text into the prompt no longer truncates it to the first
  line: the whole paste is inserted (lines joined with spaces), from both the terminal
  bracketed-paste path and `ctrl+v`.
- A stream that breaks mid-tool-call no longer glues its partial deltas onto the
  retried response (accumulators reset per attempt; `index: null` and missing
  `index`/`id` deltas no longer merge parallel tool calls into one).
- An exception inside a tool now becomes a failed tool result for the model instead of
  killing the whole turn and leaving the tool card stuck on "running".
- The non-stream step (CLI path) and the explore subagent no longer crash on malformed
  provider responses (HTML garbage, empty `choices`); tool calls without an `id` get
  one generated. `finish_reason: length` marks truncated tool-call arguments instead of
  running the tool with silently empty arguments.
- Multi-step turns keep the text of every step: the live card and the final message no
  longer lose intermediate narration, and `/search` + `/export` see the full reply.
- `!command`, `/compact`, `/commit`, new/clear/switch/fork session and `/todo` during an
  active turn are rejected with a notice instead of silently killing the turn or
  corrupting sessions; the turn also binds to its session, Esc cancels only the busy
  worker (not model discovery), and the rebuild path drops stale live-widget references.
- `@`-completion of files no longer crashes on Windows paths (bad escape `\z`) and no
  longer injects TAB/CR into the prompt; Enter now accepts the highlighted file
  suggestion too.
- Session/config writes are atomic (temp + `os.replace`), save failures surface a
  notification, and corrupted checkpoints return "not found" instead of crashing
  `/rewind`.
- Plan mode no longer treats `echo x; <mutation>` as read-only: every statement of a
  bash command must be whitelisted and output redirects force a permission prompt;
  `grep`/`findstr`/`head`/`tail`/`wc` join the read-only whitelist.
- `apply_patch` accepts patches whose empty context lines lost their leading space
  (the usual LLM form); `multi_edit` reports ambiguous matches instead of silently
  editing the first one.
- ripgrep `grep` searches hidden files/dirs for parity with the fallback (excepting
  VCS/tooling dirs), and `prod.env`, `.envrc`, `secrets.yaml`/`secrets.yml` are treated
  as secret files.
- Streaming no longer re-renders the whole Markdown document on every SSE token
  (updates coalesced to ~10 Hz); app bindings moved off keys captured by the focused
  input (`ctrl+k` removed — palette stays on `ctrl+p`, stop-background is
  `ctrl+shift+x`, collapse-cards is `ctrl+shift+e`).
- File writes preserve the target's dominant line ending: editing an LF file no longer
  rewrites every line to CRLF (and vice versa), so diffs stay minimal and follow-up
  edits stop failing with `oldString not found`.
- Fuzzy edit no longer eats the newline after the replaced block, which glued the next
  line onto the replacement and silently corrupted files.
- `restore_checkpoint` no longer deletes binary or undecodable files created after the
  checkpoint (only restorable text files are removed); a path manifest also protects
  files that existed but could not be snapshotted.
- The ripgrep-backed `grep` decodes output as UTF-8 (it crashed on non-ASCII content
  under the cp1252 locale) and reports rg failures instead of pretending "no matches";
  invalid regexes return a clear error from the fallback path.
- Streaming text no longer aborts the turn with a bogus connection error when the chat
  card has not finished mounting yet (`No nodes match 'Markdown'`).
- Provider failures are no longer reported as network errors; non-HTTP exceptions surface
  as "Ошибка обработки ответа модели" instead of "Не удалось подключиться".
- Reasoning-only replies (thinking models) are used as the assistant message instead of
  showing "(пустой ответ модели)".
- The system prompt now states the real shell (`PowerShell` on Windows) so models stop
  emitting Unix-only commands such as `ls -la`.
- Continuing a session now replays previous tool calls and their results to the model.
  Previously only plain user/assistant text was sent, so the model forgot files it had
  read, diffs it produced, and commands it had run in earlier turns.
- Clicking a tool card no longer steals keyboard focus from the prompt input; `Enter` on an
  empty prompt toggles the newest card instead.
- `rbit --allow-outside run ...` is parsed before the subcommand instead of treating `run`
  as a workspace directory.
- Interrupting a turn can no longer append both the partial and the completed answer.
- Path checks resolve absolute and `..` paths before deciding whether they escape the workspace.

### Security

- Dangerous bash deny-patterns, workspace secret redaction, and config permissions.

## [0.1.0]

- Initial public release: dual-mode agent (Build/Plan), Smart Local mode, TUI,
  sessions, checkpoints, MCP/LSP panels, Todo manager, and CLI subcommands.

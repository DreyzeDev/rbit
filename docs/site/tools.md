# Инструменты агента

Страница создаётся скриптом `scripts/gen_tool_docs.py` из схем инструментов; не правьте её вручную.

Всего встроенных инструментов: **36**. Инструменты MCP и навыки добавляются поверх них.

## `apply_patch`

Apply a unified diff (one `@@` hunk or many) to a file. Precise alternative to `edit` for larger multi-line changes; supports file creation when the file does not exist.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `filePath` | `string` |  | Target file path (optional when the patch has a `+++ b/<path>` header). |
| `patch` | `string` | да | Unified diff text with `@@ -old,count +new,count @@` hunk headers. |

## `artifact`

Create, read, list, or delete reusable artifacts stored in .rbit/artifacts.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `action` | `create` \| `read` \| `list` \| `delete` | да |  |
| `name` | `string` |  |  |
| `content` | `string` |  |  |

## `bash`

Execute a shell/PowerShell command in the workspace (supports timeout and background execution).

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `command` | `string` | да |  |
| `timeout` | `number` |  | Seconds before aborting (1-600, default 30). |
| `background` | `boolean` |  | Start detached and return immediately with a job id; output goes to a log read with the `job` tool. |

## `codemod`

Rename a Python identifier (function, class, variable, parameter, attribute) across the workspace by NAME tokens only, so strings, comments and longer names are untouched. Not scope-aware: every identifier with that name is renamed, including same-named attributes of unrelated classes, so review the diff. Returns a unified diff for apply_patch; nothing is written. Strings that still mention the old name are reported.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `old` | `string` | да | Current identifier. |
| `new` | `string` | да | New identifier. |
| `path` | `string` |  | Only files under this directory prefix. |

## `diagnostics`

Run syntax diagnostics on a file or directory (.py, .json, .toml, .xml, .svg).

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `filePath` | `string` |  |  |

## `diagram`

Mermaid diagrams: action `imports` draws the repository's real file-level import graph (optionally under `path`, capped by `max_nodes`); action `check` sanity-checks a Mermaid `source` before you show it. Paste the result in a ```mermaid block or write it to a .mmd/.md file.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `action` | `imports` \| `check` |  |  |
| `path` | `string` |  | imports: only files under this directory prefix. |
| `max_nodes` | `integer` |  | imports: files to draw (default 40, max 120). |
| `source` | `string` |  | check: the Mermaid source. |

## `edit`

Replace an exact string in an existing file (falls back to whitespace-normalized fuzzy matching when no exact match exists).

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `filePath` | `string` | да |  |
| `oldString` | `string` | да |  |
| `newString` | `string` | да |  |
| `replaceAll` | `boolean` |  |  |

## `git`

Git helper: status, diff, log, show, blame, branches, stash_list, reflog, conflicts (list merge-conflict blocks with ours/theirs; all read-only), plus a guarded bisect (status/start/good/bad/skip/reset/log) to find the commit that introduced a regression. `bisect run` is refused.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `action` | `status` \| `diff` \| `log` \| `show` \| `blame` \| `branches` \| `stash_list` \| `reflog` \| `conflicts` \| `bisect` \| `issue_list` \| `issue_view` \| `pr_list` \| `pr_view` \| `pr_diff` | да |  |
| `number` | `integer` |  | GitHub issue or PR number for issue_view/pr_view/pr_diff. |
| `subaction` | `status` \| `start` \| `good` \| `bad` \| `skip` \| `reset` \| `log` |  | Required when action is bisect. |
| `rev` | `string` |  | Revision for bisect start/good/bad (commit, tag or HEAD). |
| `path` | `string` |  | Optional path filter (required for blame). |
| `limit` | `integer` |  | Log entries limit (default 20). |
| `staged` | `boolean` |  | Use --staged for diff. |

## `glob`

Find files matching a glob pattern.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `pattern` | `string` | да |  |

## `grep`

Search file contents using regex, with optional context lines, per-file caps, and file-only output.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `pattern` | `string` | да |  |
| `include` | `string` |  |  |
| `context` | `integer` |  | Lines of context around each match (0-8). |
| `maxPerFile` | `integer` |  | Maximum matched lines per file. |
| `filesOnly` | `boolean` |  | Return only file names with matches (-l). |

## `image_generate`

Generate an image from a prompt and save it under .rbit/artifacts.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `prompt` | `string` | да |  |
| `size` | `string` |  |  |
| `name` | `string` |  |  |
| `model` | `string` |  |  |

## `job`

Manage processes started with bash `background=true`: list them, read their log, wait until a port opens or a log line matches (readiness), or stop one.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `action` | `list` \| `logs` \| `wait` \| `stop` | да |  |
| `id` | `integer` |  | Job id from the bash result. |
| `tail` | `integer` |  | Log lines to return (default 40). |
| `port` | `integer` |  | wait: TCP port on 127.0.0.1 that must accept connections. |
| `match` | `string` |  | wait: regex that must appear in the job log. |
| `timeout` | `number` |  | wait: seconds (1-120, default 30). |

## `lint`

Run a real linter (ruff when installed, else built-in syntax diagnostics) on a file or directory.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `filePath` | `string` |  |  |

## `list_changes`

Summary of the files modified in this session (paths and +/- line stats), for self-awareness.

## `lsp`

Ask LSP for definitions, references, hover info, document symbols, or rename a symbol.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `action` | `definition` \| `references` \| `hover` \| `symbols` \| `rename` | да |  |
| `filePath` | `string` | да |  |
| `line` | `integer` |  |  |
| `column` | `integer` |  |  |
| `newName` | `string` |  |  |

## `multi_edit`

Apply multiple atomic string replacements to a single file.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `filePath` | `string` | да |  |
| `edits` | `array` | да |  |

## `notebook`

Read or edit a Jupyter notebook (.ipynb) cell-by-cell without corrupting JSON.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `filePath` | `string` | да |  |
| `action` | `read` \| `set_cell` \| `insert_cell` \| `delete_cell` | да |  |
| `index` | `integer` |  | Cell index (0-based). |
| `source` | `string` |  | New cell source (set_cell/insert_cell). |
| `cellType` | `code` \| `markdown` |  |  |

## `plan`

Save a plan as a Markdown FILE under .rbit/plans/ (works in Plan mode) instead of pasting it into the chat; action list/read show earlier plans. After saving, answer in 2-4 lines with the path. Put steps as a checklist (- [ ]) so progress can be ticked off.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `action` | `write` \| `list` \| `read` |  |  |
| `title` | `string` |  | write: short plan title (used for the file name). |
| `content` | `string` |  | write: the plan in Markdown. |
| `file` | `string` |  | write: an existing plan file name to revise; read: the plan to open. |

## `profile`

Profile a Python script with cProfile and return the hottest functions (cumulative or own time) followed by the script's output. Same approvals as bash.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `script` | `string` | да | Path of the .py file to run. |
| `args` | `string` |  | Command-line arguments for the script. |
| `sort` | `cumulative` \| `tottime` |  |  |
| `top` | `integer` |  | Functions to list (default 15, max 50). |
| `timeout` | `number` |  | Seconds before aborting (default 120). |

## `question`

Ask the user a question, optionally with multiple-choice options.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `question` | `string` | да |  |
| `options` | `array` |  |  |

## `read`

Read a file with line numbers or list directory contents.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `filePath` | `string` | да |  |
| `offset` | `integer` |  |  |
| `limit` | `integer` |  |  |

## `read_many_files`

Read several files in one tool call (batch context loading).

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `paths` | `array` | да |  |
| `limit` | `integer` |  |  |

## `remote`

Run commands in Docker containers or over SSH (docker_ps, docker_exec, ssh_exec).

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `action` | `docker_ps` \| `docker_exec` \| `ssh_exec` | да |  |
| `target` | `string` |  | Container name/ID or user@host. |
| `command` | `string` |  | Shell command to run remotely. |
| `workdir` | `string` |  | Container working directory. |
| `port` | `integer` |  | Optional SSH port. |
| `identity_file` | `string` |  | Optional SSH identity file. |
| `timeout` | `number` |  | Timeout in seconds (default 60). |

## `repo_map`

Ranked map of the repository: source files ordered by how many others import them, with the classes/functions each defines. Use it first to find where to work instead of repeated grep.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `path` | `string` |  | Only files under this directory prefix. |
| `budget` | `integer` |  | Max characters of output (default 4000, max 20000). |

## `risk_review`

Score the current git diff for risky patterns (secrets, destructive changes, auth/CI, migrations).

## `run_tests`

Run the project's tests (auto-detects pytest/jest/go/cargo) and return a parsed list of failing tests (name, file:line, message) followed by the raw log. Same approvals as bash.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `command` | `string` |  | Test command; default: detected from the project. |
| `filter` | `string` |  | A test file, path or name appended to the command. |
| `timeout` | `number` |  | Seconds before aborting (default 300). |

## `schedule`

Create, list, or remove scheduled prompts (every 30m, daily 09:30, or ISO datetime).

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `action` | `create` \| `list` \| `remove` | да |  |
| `prompt` | `string` |  |  |
| `schedule` | `string` |  |  |
| `name` | `string` |  |  |
| `id` | `string` |  |  |
| `model` | `string` |  |  |
| `agent` | `string` |  |  |

## `search`

Ranked code search (BM25 over code chunks, camelCase/snake_case split into words, definitions boosted). Describe what the code does in a few words; returns path:lines with a preview. Use grep for an exact string.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `query` | `string` | да | Words, e.g. 'retry failed provider request'. |
| `path` | `string` |  | Only files under this directory prefix. |
| `limit` | `integer` |  | Hits to return (default 8, max 30). |

## `sql`

Run one read-only SELECT on a SQLite database file in the workspace (opened read-only; writes, ATTACH and PRAGMAs are refused). Returns up to `limit` rows (max 200).

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `database` | `string` | да | Path to the .db/.sqlite file. |
| `query` | `string` | да | A single SELECT (or WITH ... SELECT). |
| `limit` | `integer` |  | Rows to return (default 50, max 200). |

## `subagent`

Delegate a goal to a fresh-context subagent and get back a compact summary. Built-in agents: explore (read-only). Custom agents come from `.rbit/agents/*.md`.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `goal` | `string` | да |  |
| `agent` | `string` |  | Subagent name (default: explore). |
| `background` | `boolean` |  | Run without blocking the current turn. |

## `symbols`

AST/regex symbol index: Python defs/classes, JS/TS functions, Markdown headings with line numbers.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `filePath` | `string` |  | File or directory (defaults to workspace root). |

## `terminal`

Run commands in a persistent shell session (start/run/close).

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `action` | `run` \| `start` \| `close` | да |  |
| `command` | `string` |  |  |

## `todowrite`

Create or update the structured session todo list.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `todos` | `array` | да |  |

## `webfetch`

Fetch and extract readable text from an HTTP/HTTPS URL.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `url` | `string` | да |  |

## `websearch`

Search the web (DuckDuckGo) and return titles, URLs, and snippets.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `query` | `string` | да |  |
| `num_results` | `integer` |  |  |

## `write`

Create or overwrite a file in the workspace.

| Параметр | Тип | Обязателен | Описание |
|---|---|---|---|
| `filePath` | `string` | да |  |
| `content` | `string` | да |  |

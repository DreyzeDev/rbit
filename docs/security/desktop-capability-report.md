# RBit Desktop: platform capability report (Phase 7)

This report says what was **measured on this machine** and what is only **claimed by code or earlier audits**.
Nothing here is based on "it compiles". Where a platform could not be tested, it says so.

Test machine: Linux 6.18 (Firecracker VM), x86_64, container as root, Electron 33 under xvfb, Python 3.13.
Bubblewrap 0.9.0 was installed from the distribution for the test (`apt-get install bubblewrap`).

## Summary

| | Linux | macOS | Windows 10/11 |
|---|---|---|---|
| Core startup + sidecar lifecycle (start, crash detection, restart, stop on close) | **Verified** (real Electron + real Core, `e2e7`) | Not tested | Not tested here (uses `taskkill /T`; Electron/Node setup problems were seen on a user's machine in Phase 5) |
| Terminal (PTY) | **Verified** (pytest + real Electron) | POSIX `pty` code, **not tested** | **Not supported**: the Core answers `supported: false`; ConPTY was investigated but not implemented because it cannot be tested here |
| Agent shell sandbox | **Verified** with `bwrap` (see below); Landlock launcher cannot start in this VM | Seatbelt profile exists, **never run on a Mac** | AppContainer + Job Object implemented; verified by the original Windows audit (`sandbox-audit.md`), **not re-run in Phase 7** |
| File operations (`/v1/workspace/*`) | **Verified** (pytest + e2e) | Same code (pure Python), path rules include Windows drive/UNC rejection; not run | Not run; path rules tested on POSIX only |
| Git (`/v1/git/*`) | **Verified** (real git, bare remote, conflicts, concurrency) | Not run | Not run |
| Change journal + undo | **Verified** | Not run | Not run |

"Verified" means a test in this repository exercised it on Linux. It does not mean other platforms work.

## Linux sandbox, measured

* **Kernel Landlock**: ABI 7 is present. The built-in launcher (`rbit/sandbox/_linux_exec.py`) needs to mount a new
  `/proc` inside a user namespace; this VM refuses that (`mount proc: Operation not permitted`), so
  `landlock_available()` is false here. The launcher was **not** exercised in Phase 7.
* **bubblewrap**: works. `rbit sandbox check` = **20 / 20** checks passed: no read/write outside the workspace, no
  `$HOME`, no `~/.rbit`, no network (not even loopback), environment not inherited, project `.rbit` unreadable and
  unwritable, git hooks not plantable, symlink escape denied, no foreign unix sockets, no `/etc/shadow`, parent process
  invisible, own pid namespace, and **cannot ptrace**.
  * Found and fixed in Phase 7: bubblewrap alone had no seccomp filter, so a confined program could `ptrace` the init of
    its own sandbox and freeze it. `bwrap` now gets the launcher's seccomp filter (`--seccomp`), covered by
    `test_the_bwrap_backend_blocks_ptrace_with_the_seccomp_filter` (fails without the filter). The self-test also reports
    a hung probe as a failed check instead of crashing.
* **Fail closed**: `shell_sandbox: strict` with no backend refuses the agent's `bash` and terminals and runs nothing
  (`test_strict_without_a_backend_refuses_the_agents_shell_and_runs_nothing`, `test_strict_without_a_backend_refuses_to_start`).
* **Labelling**: `GET /v1/sandbox` reports `sandboxed` only when a backend is active, `blocked` for strict without a
  backend, otherwise `unsandboxed` ("Not sandboxed"). The Code page and the terminal show exactly that.
  The e2e checks the UI against `rbit sandbox status`.
* **Real enforcement tests** (`tests/test_phase7_sandbox.py`) run real programs through the backend: inside works; a
  file outside, a symlink out of the workspace and `../` traversal are denied; `RBIT_SERVER_TOKEN`, `RBIT_API_KEY` and
  `OPENAI_API_KEY` are not in the child's environment.

## Secrets and credentials

* Terminal shells no longer inherit rbit's own credentials: `RBIT_SERVER_TOKEN`, `RBIT_PAIR_TOKEN` and any `RBIT_*`
  variable ending in `_KEY`, `_TOKEN`, `_SECRET`, `_PASSWORD`, `_PASSPHRASE`, `_PASS` (before: only the first two).
  The user's own variables (for example `GITHUB_TOKEN`) are kept in the user's terminal. The agent's `bash` already
  removed provider keys (`envscrub.py`).
* A test starts a real `rbit serve` with an API key and token, runs a turn, then checks stderr, the session files,
  the change journal and the streamed events for either value.

## macOS and Windows

* **macOS**: `sandbox-exec` with a generated Seatbelt profile. No Mac was available. The profile text is unit-tested; the
  sandbox itself is **unverified**, and the profile leaves most of `$HOME` readable (only credential folders are denied).
  Desktop does not claim macOS sandbox support.
* **Windows**: AppContainer + Job Object (see `sandbox-audit.md`). Access is granted by persistent ACL entries
  (`rbit sandbox cleanup` removes them); DPAPI is not a boundary. Phase 7 did not re-test any of it.
  ConPTY terminals are not implemented and the Core says so instead of pretending.

## Known limits that still apply

* Landlock launcher untested here (this VM refuses its `/proc` mount); the seccomp filter on bwrap was verified on this x86-64 VM only.
* `bwrap --die-with-parent` is bound to the *thread* that started the program. Terminals are now started from one
  long-lived thread; sandboxed background jobs the agent starts from a finished turn end with that turn.
* A kernel or OS vulnerability defeats any of these backends; none is a hypervisor.

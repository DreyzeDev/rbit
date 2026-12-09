# RBit Desktop: platform capability report (Phase 7, updated in Phase 8)

This report says what was **measured on this machine** and what is only **claimed by code or earlier audits**.
Nothing here is based on "it compiles". Where a platform could not be tested, it says so.

Test machine: Linux 6.18 (Firecracker VM), x86_64, container as root, Electron 33 under xvfb, Python 3.13.
Bubblewrap 0.9.0 was installed from the distribution for the test (`apt-get install bubblewrap`).

## Summary

| | Linux | macOS | Windows 10/11 |
|---|---|---|---|
| Core startup + sidecar lifecycle (start, crash detection, restart, stop on close) | **Verified** (real Electron + real Core, `e2e7`) | Not tested | Not tested here (uses `taskkill /T`; Electron/Node setup problems were seen on a user's machine in Phase 5) |
| Terminal (PTY) | **Verified** (pytest + real Electron) | POSIX `pty` code, **not tested** | Phase 8: **ConPTY implemented (`rbit/conpty.py`) but opt-in (`RBIT_EXPERIMENTAL_CONPTY=1`) and never executed on Windows**; without the flag the Core answers `supported: false`. Never sandboxed; `strict` refuses it |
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
  sandbox itself is **unverified**. As written the profile denies reading all of `$HOME` (plus `/private/tmp` and
  `/private/var/folders`) and then allows only the workspace, granted paths and the interpreter's folders (Seatbelt
  applies the later rule), and denies writes everywhere but the workspace and scratch; whether macOS enforces this as
  intended is exactly what is unverified. (An earlier version of this report, and `macos-verification.md`, described a
  weaker profile that only denied credential folders; that is no longer what the code generates.) Desktop does not
  claim macOS sandbox support. Phase 8 adds a macOS CI job (`platform.yml`) that runs the real checks on Intel and Apple
  Silicon runners; until it has run, nothing is claimed.
* **Windows**: AppContainer + Job Object (see `sandbox-audit.md`). Access is granted by persistent ACL entries
  (`rbit sandbox cleanup` removes them); DPAPI is not a boundary. Phase 7 did not re-test any of it.
  ConPTY: see Phase 8 below.

## Known limits that still apply

* Landlock launcher untested here (this VM refuses its `/proc` mount); the seccomp filter on bwrap was verified on this x86-64 VM only.
* `bwrap --die-with-parent` is bound to the *thread* that started the program. Terminals are now started from one
  long-lived thread; sandboxed background jobs the agent starts from a finished turn end with that turn.
* A kernel or OS vulnerability defeats any of these backends; none is a hypervisor.

## Phase 8 additions (Linux x86-64 measured; everything else not)

* **Seccomp tables against the kernel.** The denied-syscall numbers for x86-64 and arm64 are compared with the kernel's
  own headers (`/usr/include/asm-generic/unistd.h` for arm64, `unistd_64.h` for x86-64), and both BPF programs are
  *executed* by a test interpreter: denied calls give `EPERM`, `clone3` `ENOSYS`, namespace `clone` flags `EPERM`,
  `AF_VSOCK`/`AF_PACKET` `EPERM`, a call through the other architecture's ABI or with the x32 bit kills. A deliberate
  wrong number (`ptrace` 118 on arm64) is caught by the test. **This does not run on an ARM64 kernel.**
* **Landlock and seccomp applied for real**, without the launcher's namespaces: a throw-away child applies exactly the
  launcher's `_apply_landlock` and `_apply_seccomp` (kernel ABI 7 here) and is probed: writes outside, reads outside,
  `../` traversal, rename/hard-link out, and reads/writes/creates through symlinks to outside are all `EACCES`; TCP
  connect is `EACCES` (ABI >= 4); `ptrace`, `mount` and `unshare(CLONE_NEWUSER)` are `EPERM`. Removing the seccomp call
  makes the test fail. This proves the kernel layer; it does **not** prove the launcher's namespace/pivot_root setup
  works, which this VM cannot run (`mount proc` is refused).
* **Launcher fails closed:** with a root it cannot build, the launcher exits 126, prints a reason and the command does
  not run (marker file test). `--probe` reports why it is unavailable instead of guessing.
* **Process lifecycle:** MCP servers now start in their own process group and the whole group is ended on close or
  shutdown (a test server that ignores SIGTERM and has a SIGTERM-ignoring child is cleaned up); the Core stops itself
  (cancelling turns, closing terminals) when the desktop app that started it dies without cleanup (`RBIT_PARENT_PID`),
  verified with a real `kill -9` of Electron.
* **Windows ConPTY:** `rbit/conpty.py` (CreatePseudoConsole, resize, exit code, Job Object with kill-on-close for the
  process tree). Written from the documented Win32 API and **never executed on Windows**. Its tests
  (`tests/test_conpty_windows.py`) are skipped off Windows with that reason and are run by the `windows` CI job.

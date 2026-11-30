# Security Policy & Responsible Disclosure

## Supported Versions

Only the latest `main` branch and current release tags are supported with security fixes.

## Scope

Security reports are welcomed for all components of `rbit`:
- **OS-level Sandbox (`rbit/sandbox/`)**: Windows AppContainer + Job Object, Linux namespaces/Landlock/seccomp/`pivot_root`, macOS `sandbox-exec`.
- **Workspace Trust & Policy (`rbit/trust.py`, `rbit/policy.py`, `rbit/permissions.py`)**: protection against untrusted `.rbit/config.json`, hooks, MCP/LSP servers, and formatters.
- **Credential & Secret Handling (`rbit/envscrub.py`, `rbit/tools.py`)**: scrubbing LLM API keys from child processes, redacting secrets, and blocking `.env`/key reads.
- **Network & Browser (`rbit/tools.py`, `rbit/browser.py`)**: SSRF & DNS-rebinding protections, prompt-injection boundaries.
- **HTTP / Mobile Server (`rbit/cli.py` `serve`/`mobile`)**: bearer-token authentication, Origin/CSRF checks, and approval gates.

## Reporting a Vulnerability (Responsible Disclosure)

Please **do not** open a public GitHub issue for security vulnerabilities.

1. Report privately via **GitHub Security Advisories** ("Report a vulnerability") or contact the maintainer listed in `pyproject.toml`.
2. Include:
   - Affected version / commit hash and OS (`Windows 11`, `Linux`, `macOS`).
   - Minimal reproduction steps or proof-of-concept.
   - Impact assessment (sandbox escape, secret leak, RCE, auth bypass, etc.).
3. **Response SLA**:
   - Acknowledgement within **72 hours**.
   - Triage & severity assessment within **7 days**.
   - Coordinated disclosure after a fix and regression test are merged to `main`.

## Security Audits & Verification

- Sandbox audit report and re-test evidence: [`docs/security/sandbox-audit.md`](docs/security/sandbox-audit.md)
- macOS verification guide: [`docs/security/macos-verification.md`](docs/security/macos-verification.md)
- Self-test command: `rbit sandbox check`

## Disclosure Timeline

- Day 0: report received (private advisory or maintainer e-mail).
- Within 72 hours: acknowledgement; within 7 days: severity and whether it is accepted.
- Fix target: 30 days for high/critical, 90 days for everything else. The fix ships with a regression test.
- Public advisory (CVE when applicable) once a release contains the fix, or at day 90 at the latest, whichever comes first. The reporter is credited unless they ask not to be.
- Good-faith research on your own machine or a test repository is welcome; please do not test against other people's systems or data. There is no bounty programme.

## Out of Scope

- Findings that need an already-compromised machine or an already-trusted workspace (a repository you chose to trust runs its own hooks by design; `rbit trust` is the control).
- Model behaviour that no tool call or permission prompt exposed (hallucinations, refusals).
- Denial of service by a user who already holds the server token.

## Static Analysis

CI runs `ruff`, `mypy` and `bandit -r rbit -ll` (medium and high findings fail the build). Deliberate patterns are marked `# nosec Bxxx` in the code:

| Rule | Where | Why it is intended |
|---|---|---|
| B602 shell=True | `rbit test --run`, `rbit soak` | runs the command the user wrote or configured, after their approval |
| B104 `0.0.0.0` | `rbit mobile`, service helpers | `mobile` serves the LAN by design behind a token; the other hits only compare host names |
| B108 `/tmp` | sandbox backends | a private tmpfs inside the sandbox root, not the host `/tmp` |
| B310 `urlopen` | config import | the scheme is checked to be http(s) before the call |
| B314 XML | syntax diagnostics | well-formedness check only; documents with entity declarations are refused first |

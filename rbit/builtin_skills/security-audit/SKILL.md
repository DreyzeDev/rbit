---
name: security-audit
description: Read-only security audit covering secrets, injection, auth/access control, SSRF, path traversal, and unsafe dependencies.
category: security
tags: security, audit, owasp, vulnerabilities, secrets
mode: review
---

# Security Audit

Inspect the codebase for security vulnerabilities and unsafe defaults.

## Focus Areas
1. **Secrets & Credentials**: API keys, tokens, private keys, or credentials logged or committed.
2. **Injection**: Command injection (`shell=True`), SQL string interpolation, XSS, template injection, path traversal (`../`).
3. **Auth & Access Control**: Missing authentication/authorization checks, weak token comparison, privilege escalation.
4. **Network & Data**: SSRF on user-supplied URLs, unsafe deserialization (`pickle`, `yaml.load`), missing timeouts/TLS verification.

Report each issue with `file:line`, severity, exploit scenario, and concrete remediation.

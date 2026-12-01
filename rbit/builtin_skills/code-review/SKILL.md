---
name: code-review
description: Thorough read-only code review for correctness, edge cases, security, performance, and test coverage with file:line findings.
category: engineering
tags: review, quality, diff, audit
mode: review
attach: diff
---

# Code Review

Perform a high-signal, read-only review of the current diff or target files.

## Checklist
1. **Correctness & Edge Cases**: Check null/empty inputs, off-by-one errors, race conditions, error handling, and resource cleanup.
2. **Security & Secrets**: Check for hardcoded secrets, injection vectors (SQL, shell, XSS, path traversal), missing auth/permission checks.
3. **Architecture & Maintainability**: Flag duplicated logic, overly broad try/except blocks, and unintended side effects on callers.
4. **Tests**: Verify new behavior and edge cases are actually tested without weak or tautological assertions.

## Output Format
Group findings by severity (`Critical`, `Warning`, `Suggestion`), each with `file:line`, what is wrong, and a concrete fix. End with a short verdict (`Approve`, `Approve with minor notes`, or `Request changes`).

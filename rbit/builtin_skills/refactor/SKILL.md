---
name: refactor
description: Safe incremental refactoring — preserve behavior, remove duplication, simplify control flow, and verify tests after each step.
category: engineering
tags: refactor, cleanup, dry, architecture
mode: build
---

# Safe Refactor

Improve code structure without changing observable behavior.

## Rules
1. **Baseline First**: Run existing tests before touching code.
2. **Map Callers**: Search all references to functions/classes you plan to change.
3. **Small Steps**: Extract helpers, flatten deep nesting with early returns, unify duplicated branches via tables/helpers.
4. **Preserve Public Contracts**: Do not break signatures, docstrings, or unrelated comments unless requested.
5. **Verify**: Run tests and linters after refactoring to confirm zero regressions.

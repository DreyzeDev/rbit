---
name: test-writer
description: Write high-signal unit and integration tests matching the repo framework, covering happy paths, boundaries, and error cases.
category: testing
tags: tests, pytest, unit, integration, coverage
mode: build
---

# Test Writer

Write focused, reliable tests that catch real regressions.

## Guidelines
1. **Match Repo Conventions**: Use the project's existing test runner (`pytest`, `vitest`, `jest`, etc.), fixtures, and directory layout.
2. **Cover What Matters**: Test happy paths, empty/boundary inputs, invalid inputs, and error handling.
3. **Avoid Brittle Tests**: Assert behavior and outputs, not private implementation details or mock call counts unless strictly required.
4. **Run & Verify**: Execute the new tests and confirm they pass cleanly and deterministically.

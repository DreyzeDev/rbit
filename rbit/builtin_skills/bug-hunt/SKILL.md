---
name: bug-hunt
description: Systematic root-cause debugging — reproduce the failure, trace dataflow, isolate the bug, apply a minimal fix, and add a regression test.
category: debugging
tags: debug, bug, root-cause, fix, test
mode: debug
---

# Bug Hunt

Fix bugs by finding the root cause rather than patching symptoms.

## Workflow
1. **Reproduce**: Run the failing command/test or inspect the stack trace and logs first.
2. **Isolate**: Trace the dataflow from entry point to failure; identify the exact invariant that broke.
3. **Verify Hypothesis**: Check related call sites and edge cases before editing.
4. **Minimal Fix**: Apply the smallest clean fix that restores the invariant.
5. **Regression Test**: Add or update a test that fails before the fix and passes after. Re-run the relevant test suite.

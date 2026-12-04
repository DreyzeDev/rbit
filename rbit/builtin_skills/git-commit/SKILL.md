---
name: git-commit
description: Analyze staged and unstaged changes and craft a clean Conventional Commit message explaining what changed and why.
category: workflow
tags: git, commit, conventional-commits
attach: staged, diff
---

# Git Commit Helper

Inspect the current `@staged` and `@diff` changes and prepare a concise, accurate commit message.

## Rules
1. Use Conventional Commits: `feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `chore:`.
2. Keep the subject line imperative, specific, and under 72 characters.
3. Add a short body only if the *why* or trade-off isn't obvious from the subject.
4. Never include secrets, untracked temp files, or unrelated edits.

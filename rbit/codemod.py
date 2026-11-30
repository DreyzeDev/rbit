"""Token-aware identifier rename for Python, producing a unified diff (nothing is written).

`sed` renames text; this renames *names*: only NAME tokens change, so strings, comments and longer
identifiers (`old_value` for `old`) are left alone. The result is a patch the model reviews and applies
with `apply_patch` (atomic across files), so a rename goes through the same approvals as any edit."""

from __future__ import annotations

import difflib
import io
import keyword
import tokenize
from collections.abc import Callable


def rename_identifier(source: str, old: str, new: str) -> tuple[str, int, int]:
    """(new source, names renamed, string literals that still mention `old`).
    Raises SyntaxError/tokenize.TokenError when the source cannot be tokenized."""
    lines = source.splitlines(keepends=True)
    hits: list[tuple[int, int]] = []
    in_strings = 0
    fstring_middle = getattr(tokenize, "FSTRING_MIDDLE", None)  # Python 3.12+: text parts of f-strings
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == tokenize.NAME and tok.string == old:
            hits.append(tok.start)
        elif tok.type == tokenize.STRING and old in tok.string:
            in_strings += 1
        elif fstring_middle is not None and tok.type == fstring_middle and old in tok.string:
            in_strings += 1
    for row, col in sorted(hits, reverse=True):
        line = lines[row - 1]
        lines[row - 1] = line[:col] + new + line[col + len(old):]
    return "".join(lines), len(hits), in_strings


def valid_identifier(name: str) -> bool:
    return name.isidentifier() and not keyword.iskeyword(name)


def rename_patch(
    files: list[str],
    read: Callable[[str], str | None],
    old: str,
    new: str,
    *,
    max_files: int = 200,
) -> tuple[str, dict[str, int], list[str]]:
    """(unified diff of every .py file that changes, renamed-count per file, notes for the model)."""
    patches: list[str] = []
    counts: dict[str, int] = {}
    notes: list[str] = []
    string_mentions = 0
    for path in files:
        if not path.endswith(".py"):
            continue
        text = read(path)
        if text is None or old not in text:
            continue
        try:
            changed, n, in_strings = rename_identifier(text, old, new)
        except (SyntaxError, tokenize.TokenError, IndentationError):
            notes.append(f"{path}: could not be tokenized, skipped")
            continue
        string_mentions += in_strings
        if n == 0:
            continue
        counts[path] = n
        patches.append("".join(difflib.unified_diff(
            text.splitlines(keepends=True), changed.splitlines(keepends=True), f"a/{path}", f"b/{path}", n=3)))
        if len(patches) >= max_files:
            notes.append(f"stopped after {max_files} files; narrow `path`")
            break
    if string_mentions:
        notes.append(f"`{old}` also appears in {string_mentions} string literal(s) (e.g. __all__, getattr, docs): not changed, check them")
    return "\n".join(patches), counts, notes

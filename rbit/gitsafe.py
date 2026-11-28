"""Run `git` on a repository we did not write without running programs its config names.

A cloned repository can set `core.fsmonitor`, `diff.external`, textconv drivers or hooks in its own
`.git/config`; git runs those as programs during `status`, `diff` and friends. Anything rbit does in
a workspace the user merely opened must therefore go through these flags.
"""

from __future__ import annotations

#: `-c` overrides that switch off every config-named program for a read-only query.
SAFE_GIT_FLAGS: tuple[str, ...] = (
    "-c", "core.fsmonitor=false",
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.pager=cat",
    "-c", "protocol.ext.allow=never",
)


_DIFFING = frozenset({"diff", "show", "log"})


def safe_git(*args: str) -> list[str]:
    """`["git", <safe flags>, *args]`.

    `diff.external` and textconv drivers cannot be switched off with `-c` (an empty value means
    "run the empty command"), so the diff-producing subcommands get `--no-ext-diff --no-textconv`.
    """
    rest = list(args)
    if rest and rest[0] in _DIFFING:
        extra = [flag for flag in ("--no-ext-diff", "--no-textconv") if flag not in rest]
        rest[1:1] = extra
    return ["git", *SAFE_GIT_FLAGS, *rest]

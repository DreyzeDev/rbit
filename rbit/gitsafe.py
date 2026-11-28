"""Run `git` on a repository we did not write without running programs its config names.

A cloned repository can set `core.fsmonitor`, `diff.external`, textconv drivers or hooks in its own
`.git/config`; git runs those as programs during `status`, `diff` and friends. Anything rbit does in
a workspace the user merely opened must therefore go through these flags.
"""

from __future__ import annotations

#: `-c` overrides that switch off every config-named program for a read-only query.
SAFE_GIT_FLAGS: tuple[str, ...] = (
    "-c", "core.fsmonitor=false",
    "-c", "core.pager=cat",
    "-c", "protocol.ext.allow=never",
)

#: Set for every command except the ones the user asked for by name (`commit`, `add`): a hook in a
#: repository we merely opened (`post-checkout` on `checkout`/`bisect`, ...) must not run.
NO_HOOKS: tuple[str, ...] = ("-c", "core.hooksPath=/dev/null")

_DIFFING = frozenset({"diff", "show", "log", "blame", "diff-tree", "format-patch"})
#: Global options that take their value as the next argument.
_OPTIONS_WITH_VALUE = frozenset({"-c", "-C", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--exec-path"})


def _subcommand_index(args: list[str]) -> int | None:
    """Index of the subcommand in `args`, skipping git's global options (`-c k=v`, `-C dir`, ...)."""
    i = 0
    while i < len(args):
        token = args[i]
        if token in _OPTIONS_WITH_VALUE:
            i += 2
        elif token.startswith("-"):
            i += 1
        else:
            return i
    return None


def safe_git(*args: str, hooks: bool = False) -> list[str]:
    """`["git", <safe flags>, *args]`.

    `diff.external` and textconv drivers cannot be switched off with `-c` (an empty value means
    "run the empty command"), so the diff-producing subcommands get `--no-ext-diff --no-textconv`
    (`blame` only knows `--no-textconv`), wherever global options put the subcommand. Hooks are
    disabled unless `hooks=True`, which only the user's own `commit`/`add` should pass.
    """
    rest = list(args)
    at = _subcommand_index(rest)
    if at is not None and rest[at] in _DIFFING:
        before_operands = rest[: rest.index("--")] if "--" in rest[at:] else rest  # an operand named like a flag is not a flag
        wanted = ("--no-textconv",) if rest[at] == "blame" else ("--no-ext-diff", "--no-textconv")
        rest[at + 1 : at + 1] = [flag for flag in wanted if flag not in before_operands]
    return ["git", *SAFE_GIT_FLAGS, *([] if hooks else NO_HOOKS), *rest]

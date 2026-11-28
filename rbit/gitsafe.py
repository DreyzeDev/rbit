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
#: Global options that take their value as the next argument (`--exec-path` only takes `=value`).
_OPTIONS_WITH_VALUE = frozenset(
    {"-c", "-C", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--attr-source"}
)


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


def subcommand(*args: str) -> str:
    """The git subcommand in `args` ("" if none), after global options like `-c k=v`."""
    at = _subcommand_index(list(args))
    return args[at] if at is not None else ""


def safe_git(*args: str, hooks: bool = False) -> list[str]:
    """`["git", <safe flags>, *args]`.

    `diff.external` and textconv drivers cannot be switched off with `-c` (an empty value means
    "run the empty command"), so the diff-producing subcommands get `--no-ext-diff --no-textconv`
    (`blame` only knows `--no-textconv`), wherever global options put the subcommand. They go
    *after* the caller's own options, so a later `--ext-diff` cannot switch them back on, but
    before any `--` so a path operand is never read as an option.

    Hooks are disabled unless `hooks=True`: only the user's own `commit`/`add` should pass it, and
    then git behaves exactly as when the user runs it themselves (the repository's own hook
    configuration applies, as it would from their terminal).
    """
    rest = list(args)
    at = _subcommand_index(rest)
    if at is not None and rest[at] in _DIFFING:
        wanted = ["--no-textconv"] if rest[at] == "blame" else ["--no-ext-diff", "--no-textconv"]
        end = rest.index("--", at) if "--" in rest[at:] else len(rest)
        rest[end:end] = wanted
    return ["git", *SAFE_GIT_FLAGS, *([] if hooks else NO_HOOKS), *rest]

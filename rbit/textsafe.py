"""Text from the model, tools, files and sessions is shown in a terminal: control characters must not reach it.

A raw ESC in a command, a file name or a reply would be sent to the terminal as an escape sequence (colour
changes, cursor moves, window titles, even clipboard writes) instead of being drawn as text, and the
Textual SVG/ANSI export becomes invalid. `clean` removes every escape sequence and control character,
and resolves carriage returns the way a terminal shows them."""

from __future__ import annotations

import re

_CONTROL = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"                  # CSI: colours, cursor moves
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"      # OSC: window title, hyperlinks, clipboard
    r"|\x1b[PX^_][^\x1b]*(?:\x1b\\)?"          # DCS / SOS / PM / APC strings
    r"|\x1b[@-Z\\-_]"                           # two-character escapes
    r"|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x80-\x9f]"  # remaining C0/C1 controls (tab and newline stay)
)


def clean(text: str | None) -> str:
    """`text` without escape sequences and control characters; `\\r` keeps only what the terminal would show."""
    if not text:
        return text or ""
    if "\r" in text:
        text = "\n".join(line.rsplit("\r", 1)[-1] for line in text.replace("\r\n", "\n").split("\n"))
    return _CONTROL.sub("", text)

"""Theme-aware colours for text drawn with hard-coded hex values.

The UI was written for the dark themes: its Rich styles say `#eeeeee` for strong text and `#808080` for
muted text, which is invisible on the light theme and too dim on the high-contrast one. `pal(style)`
translates every hex colour in a style or markup string for the active theme; on the dark themes it
returns the text unchanged. The app sets the mode when the theme changes (`set_mode`)."""

from __future__ import annotations

import re

_HEX = re.compile(r"#[0-9a-fA-F]{6}\b")

MODE = "dark"  # "dark" | "light" | "contrast"

_LIGHT: dict[str, str] = {
    # neutrals: strong text becomes near-black, muted text a readable mid grey, panels light
    "#eeeeee": "#161616", "#d8d8d8": "#2b2b2b", "#d6d6d6": "#2b2b2b", "#c8c8c8": "#383838",
    "#b8b8b8": "#444444", "#a8a8a8": "#505050", "#9e9e9e": "#5a5a5a", "#9a9a9a": "#5a5a5a",
    "#8f8f8f": "#616161", "#8a8a8a": "#626262", "#808080": "#666666", "#6a6a6a": "#767676",
    "#686868": "#7a7a7a", "#606060": "#868686", "#585858": "#929292", "#4a4a4a": "#b0b0b0",
    "#3a3a3a": "#c9c9c9", "#2e2e2e": "#d4d4d4", "#2a2a2a": "#dadada", "#1f1f1f": "#e2e2e2",
    "#1c1c1c": "#e6e6e6", "#141414": "#f0f0f0", "#101010": "#f4f4f4", "#101216": "#f4f4f6",
    "#0a0a0a": "#ffffff",
    # accents: darker so they keep their contrast on a white page
    "#fab283": "#b9570a", "#7fd88f": "#1a7f37", "#e06c75": "#c62a3a", "#5c9cf5": "#1f5fbf",
    "#9d7cd8": "#6b3fc4", "#f5a742": "#a86100", "#e5c07b": "#8a5d00",
    # diff gutters and line backgrounds
    "#d4f7dc": "#0f3d1c", "#13261a": "#d9f2df", "#f7ccd0": "#5a1018", "#2b1418": "#fbdde0",
    "#4f6a52": "#7fa886", "#6a4f56": "#b78a93",
}

# The dark themes keep their look, but the faintest greys (2.8-3.4:1 on the near-black page) are lifted so that
# secondary text such as "(12 matches)" or a pending todo stays readable.
_DARK: dict[str, str] = {"#585858": "#737373", "#606060": "#7a7a7a", "#686868": "#808080"}

_CONTRAST: dict[str, str] = {
    "#808080": "#bdbdbd", "#8a8a8a": "#c4c4c4", "#6a6a6a": "#b1b1b1", "#686868": "#a9a9a9",
    "#606060": "#a0a0a0", "#585858": "#9b9b9b", "#4a4a4a": "#818181", "#3a3a3a": "#6b6b6b",
    "#2e2e2e": "#555555", "#2a2a2a": "#555555", "#9a9a9a": "#d0d0d0", "#9e9e9e": "#d0d0d0",
    "#a8a8a8": "#d8d8d8", "#4f6a52": "#8fd09b", "#6a4f56": "#d99aa5",
}


def set_mode(theme_name: str, is_dark: bool) -> None:
    global MODE
    MODE = "contrast" if theme_name == "rbit-contrast" else ("dark" if is_dark else "light")


def pal(style: str) -> str:
    """`style` with every hex colour translated for the active theme."""
    table = _LIGHT if MODE == "light" else _CONTRAST if MODE == "contrast" else _DARK
    return _HEX.sub(lambda m: table.get(m.group(0).lower(), m.group(0)), style)

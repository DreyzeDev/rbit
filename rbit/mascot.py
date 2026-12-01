"""Bit - the rbit mascot: a small pixel creature that lives in the terminal.

Built from layers (body + face + accessory), so every emotion is the same character with a different
face. `render(emotion, frame)` gives a pixel grid; `to_text` draws it with half blocks (two pixel rows
per terminal cell). Colours are the brand orange of the rbit logo; the spark on the antenna is the dot
of its "i".
"""

from __future__ import annotations

from typing import Any

W, H = 30, 22
OX, OY = 5, 6  # where the body's top-left sits on the canvas (room for antenna and accessories)

PALETTE = {
    "O": "#fab283",  # body (the brand orange)
    "L": "#ffd3b0",  # highlight
    "D": "#d98a5a",  # shade
    "S": "#b4673c",  # deep shade (feet, outline touches)
    "K": "#1b1b1f",  # eyes / mouth
    "W": "#ffffff",  # shine
    "P": "#f4817f",  # blush / tongue
    "R": "#ff5d73",  # hearts
    "Y": "#ffe27a",  # antenna spark, sparkles
    "G": "#7fd88f",  # terminal green
    "B": "#7cc4ff",  # sweat / tear
    "M": "#9aa3b2",  # z z z, bubbles
    "C": "#2c2c33",  # terminal panel
    "Q": "#e8e8ee",  # thought bubbles
}

Grid = list[list[str]]


def blank() -> Grid:
    return [["." for _ in range(W)] for _ in range(H)]


def put(g: Grid, x: int, y: int, c: str) -> None:
    if 0 <= x < W and 0 <= y < H:
        g[y][x] = c


def box(g: Grid, x: int, y: int, w: int, h: int, c: str) -> None:
    for yy in range(y, y + h):
        for xx in range(x, x + w):
            put(g, xx, yy, c)


def sprite(g: Grid, x: int, y: int, rows: list[str], colour: dict[str, str] | str) -> None:
    """Stamps ASCII art: `X` (or a key of `colour`) paints, `.` leaves what is there."""
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch == ".":
                continue
            put(g, x + dx, y + dy, colour if isinstance(colour, str) else colour[ch])


# ---- body --------------------------------------------------------------------------------------------

BODY_ROWS = {  # local y -> (x_from, x_to)
    0: (4, 11), 1: (3, 12), 2: (2, 13), 3: (2, 13), 4: (2, 13), 5: (2, 13),
    6: (2, 13), 7: (2, 13), 8: (2, 13), 9: (3, 12), 10: (4, 11),
}


def body(g: Grid, arms: str = "down", bob: int = 0, hello: bool = False) -> None:
    """The creature: rounded block, antenna with a spark, stubby arms and feet. `bob` shifts it down."""
    ox, oy = OX, OY + bob
    # antenna: the spark is the dot of the "i" in the rbit logo
    box(g, ox + 7, oy - 2, 2, 2, "D")
    box(g, ox + 7, oy - 4, 2, 2, "Y")
    put(g, ox + 7, oy - 4, "W")
    for y, (x0, x1) in BODY_ROWS.items():
        for x in range(x0, x1 + 1):
            put(g, ox + x, oy + y, "O")
    # light from the top left, shade at the bottom and right
    for x in range(4, 9):
        put(g, ox + x, oy + 0, "L")
    for x in range(3, 6):
        put(g, ox + x, oy + 1, "L")
    for y in range(2, 5):
        put(g, ox + 2, oy + y, "L")
    for y in range(3, 9):
        put(g, ox + 13, oy + y, "D")
    for x in range(4, 12):
        put(g, ox + x, oy + 10, "D")
    for x in (11, 12):
        put(g, ox + x, oy + 9, "D")
    put(g, ox + 12, oy + 2, "D")
    put(g, ox + 12, oy + 1, "D")
    # feet
    box(g, ox + 4, oy + 11, 3, 2, "S")
    box(g, ox + 9, oy + 11, 3, 2, "S")
    put(g, ox + 4, oy + 11, "D")
    put(g, ox + 9, oy + 11, "D")
    # arms
    if arms == "down":
        box(g, ox + 0, oy + 5, 2, 3, "D")
        box(g, ox + 14, oy + 5, 2, 3, "D")
        put(g, ox + 0, oy + 5, "O")
        put(g, ox + 15, oy + 5, "O")
    elif arms == "up":
        box(g, ox + 0, oy + 1, 2, 3, "D")
        box(g, ox + 14, oy + 1, 2, 3, "D")
        put(g, ox + 0, oy + 1, "O")
        put(g, ox + 15, oy + 1, "O")
        put(g, ox + 1, oy + 4, "D")
        put(g, ox + 14, oy + 4, "D")
    elif arms == "type":  # both hands forward, low
        box(g, ox + 0, oy + 7, 3, 2, "D")
        box(g, ox + 13, oy + 7, 3, 2, "D")
    if hello:  # right arm waves
        for yy in range(5, 8):
            for xx in (14, 15):
                put(g, ox + xx, oy + yy, "O")
        box(g, ox + 14, oy + 0, 2, 4, "D")
        put(g, ox + 14, oy + 0, "O")
        put(g, ox + 15, oy + 0, "L")
        put(g, ox + 13, oy + 4, "D")


# ---- faces (coordinates are body-local) -------------------------------------------------------------

def face(g: Grid, rows: dict[str, list[tuple[int, int]]], bob: int = 0) -> None:
    for colour, pts in rows.items():
        for x, y in pts:
            put(g, OX + x, OY + bob + y, colour)


def rect(x: int, y: int, w: int, h: int) -> list[tuple[int, int]]:
    return [(xx, yy) for yy in range(y, y + h) for xx in range(x, x + w)]


def eyes_open(look: tuple[int, int] = (0, 0)) -> dict[str, list[tuple[int, int]]]:
    dx, dy = look
    left, right = rect(4 + dx, 4 + dy, 2, 3), rect(10 + dx, 4 + dy, 2, 3)
    return {"K": left + right, "W": [(4 + dx, 4 + dy), (10 + dx, 4 + dy)]}


MOUTH = {
    "neutral": {"K": [(7, 8), (8, 8)]},
    "smile": {"K": [(6, 8), (9, 8), (7, 9), (8, 9)]},
    "grin": {"K": rect(6, 8, 4, 1), "P": [(7, 9), (8, 9)]},
    "flat": {"K": rect(6, 8, 4, 1)},
    "frown": {"K": [(6, 9), (7, 8), (8, 8), (9, 9)]},
    "wave": {"K": [(6, 8), (7, 9), (8, 8), (9, 9)]},
    "o": {"K": rect(7, 7, 2, 2)},
    "tiny": {"K": [(7, 8)]},
    "side": {"K": [(9, 8), (10, 8)]},
}

BLUSH = {"P": [(3, 7), (4, 7), (11, 7), (12, 7)]}


def merge(*parts: dict[str, list[tuple[int, int]]]) -> dict[str, list[tuple[int, int]]]:
    out: dict[str, list[tuple[int, int]]] = {}
    for part in parts:
        for colour, pts in part.items():
            out.setdefault(colour, []).extend(pts)
    return out


# ---- accessories (canvas coordinates) ---------------------------------------------------------------

def bubbles(g: Grid, n: int = 3, bob: int = 0) -> None:
    """A thought bubble that grows: dot, small circle, then a cloud with "..." in it."""
    if n >= 1:
        put(g, OX + 15, OY + 5 + bob, "Q")
    if n >= 2:
        box(g, OX + 16, OY + 3 + bob, 2, 2, "Q")
    if n >= 3:
        sprite(g, OX + 17, OY - 3 + bob, [".XXXXXX.", "XXXXXXXX", "XXXXXXXX", ".XXXXXX."], "Q")
        for dx in (2, 4, 6):
            put(g, OX + 17 + dx - 1, OY - 3 + bob + 1, "M")


def terminal_panel(g: Grid, blink: bool = True, bob: int = 0) -> None:
    """A tiny terminal beside him: `>_` with a blinking cursor."""
    x, y = OX + 17, OY + 3 + bob
    box(g, x, y, 8, 8, "C")
    for dx in range(0, 8):
        put(g, x + dx, y, "M")
        put(g, x + dx, y + 7, "M")
    for dy in range(0, 8):
        put(g, x, y + dy, "M")
        put(g, x + 7, y + dy, "M")
    sprite(g, x + 2, y + 2, ["X..", ".X.", "X.."], "G")  # ">"
    if blink:
        box(g, x + 4, y + 4, 2, 1, "G")  # "_"


def zzz(g: Grid, bob: int = 0, step: int = 2) -> None:
    sprite(g, OX + 17, OY + 4 + bob, ["XXX", "..X", ".X.", "XXX"], "M")
    if step >= 2:
        sprite(g, OX + 20, OY - 2 + bob, ["XXXX", "...X", "..X.", ".X..", "XXXX"], "M")


def question(g: Grid, bob: int = 0) -> None:
    sprite(g, OX + 17, OY + 0 + bob, ["XXX", "..X", ".XX", "...", ".X."], "Y")


def exclaim(g: Grid, bob: int = 0) -> None:
    box(g, OX + 17, OY + 0 + bob, 2, 3, "Y")
    box(g, OX + 17, OY + 4 + bob, 2, 1, "Y")


def sparkle(g: Grid, x: int, y: int, c: str = "Y") -> None:
    sprite(g, x, y, [".X.", "XXX", ".X."], c)


def sweat(g: Grid, bob: int = 0) -> None:
    sprite(g, OX + 15, OY + 0 + bob, ["X", "X", "X"], "B")
    put(g, OX + 15, OY + 0 + bob, "W")


def heart(g: Grid, x: int, y: int) -> None:
    sprite(g, x, y, ["X.X", "XXX", ".X."], "R")


# ---- emotions ---------------------------------------------------------------------------------------

EMOTIONS = [
    "idle", "hello", "happy", "love", "thinking", "working",
    "success", "error", "surprised", "confused", "sad", "sleepy",
]

LABELS = {
    "idle": "idle — ждёт", "hello": "hello — привет", "happy": "happy — доволен", "love": "love — обожает",
    "thinking": "thinking — думает", "working": "working — работает", "success": "success — готово!",
    "error": "error — ошибка", "surprised": "surprised — ого", "confused": "confused — не понял",
    "sad": "sad — грустит", "sleepy": "sleepy — спит",
}


def render(emotion: str, frame: int = 0) -> Grid:
    """One frame of one emotion. `frame` drives blinking, bobbing and the small animations."""
    g = blank()
    bob = 1 if frame % 4 in (2, 3) and emotion in ("idle", "happy", "love", "hello", "success") else 0
    e = emotion
    if e == "idle":
        body(g, bob=bob)
        eyes = {"K": rect(4, 6, 2, 1) + rect(10, 6, 2, 1)} if frame % 8 == 5 else eyes_open()
        face(g, merge(eyes, MOUTH["neutral"]), bob)
    elif e == "hello":
        body(g, bob=bob, hello=True)
        face(g, merge({"K": [(3, 6), (4, 5), (5, 5), (6, 6), (9, 6), (10, 5), (11, 5), (12, 6)]}, MOUTH["grin"], BLUSH), bob)
        if frame % 2:  # the wave: two little motion strokes beside the hand
            put(g, OX + 17, OY + 0 + bob, "Y")
            put(g, OX + 18, OY + 1 + bob, "Y")
            put(g, OX + 17, OY + 2 + bob, "Y")
        else:
            put(g, OX + 17, OY + 1 + bob, "Y")
            put(g, OX + 18, OY + 0 + bob, "Y")
            put(g, OX + 18, OY + 2 + bob, "Y")
    elif e == "happy":
        body(g, bob=bob)
        face(g, merge({"K": [(3, 6), (4, 5), (5, 5), (6, 6), (9, 6), (10, 5), (11, 5), (12, 6)]}, MOUTH["grin"], BLUSH), bob)
    elif e == "love":
        body(g, bob=bob)
        face(g, merge(MOUTH["smile"], BLUSH), bob)
        heart(g, OX + 3, OY + 4 + bob)
        heart(g, OX + 9, OY + 4 + bob)
        heart(g, OX + 17, OY + 1 + bob - (frame % 2))
    elif e == "thinking":
        body(g)
        look = (1, -1)
        face(g, merge(eyes_open(look), MOUTH["side"], {"D": [(3, 2), (4, 2), (5, 2)]}))
        bubbles(g, n=1 + frame % 3)
    elif e == "working":
        body(g, arms="type")
        brow = {"D": [(3, 3), (4, 3), (5, 4), (10, 4), (11, 3), (12, 3)]}
        shift = 1 if frame % 4 in (1, 2) else 0  # eyes dart left and right as he reads
        eyes = {"K": rect(4 + shift, 5, 2, 2) + rect(10 + shift, 5, 2, 2)}
        face(g, merge(eyes, brow, MOUTH["flat"]))
        terminal_panel(g, blink=frame % 2 == 0)
    elif e == "success":
        body(g, arms="up", bob=bob)
        face(g, merge({"K": [(3, 6), (4, 5), (5, 5), (6, 6), (9, 6), (10, 5), (11, 5), (12, 6)]}, MOUTH["grin"], BLUSH), bob)
        sparkle(g, 1, 3 + (frame % 2))
        sparkle(g, OX + 17, 2 - (frame % 2))
        put(g, 3, 12, "R")
        put(g, OX + 19, OY + 9, "G")
        put(g, 2, 9, "B")
        put(g, OX + 21, OY + 5, "P")
    elif e == "error":
        body(g)
        xl = [(3, 4), (5, 4), (4, 5), (3, 6), (5, 6)]
        xr = [(9, 4), (11, 4), (10, 5), (9, 6), (11, 6)]
        face(g, merge({"K": xl + xr}, MOUTH["wave"]))
        sweat(g)
        if frame % 2:
            put(g, OX + 15, OY + 4, "B")
    elif e == "surprised":
        body(g, bob=-1 if frame % 2 else 0)
        b = -1 if frame % 2 else 0
        face(g, merge({"K": rect(3, 3, 3, 3) + rect(9, 3, 3, 3), "W": [(3, 3), (9, 3)]}, MOUTH["o"], {"D": rect(3, 1, 3, 1) + rect(9, 1, 3, 1)}), b)
        exclaim(g, b)
    elif e == "confused":
        body(g)
        left = rect(4, 4, 2, 3)
        right = rect(10, 5, 2, 2)
        brows = {"D": [(3, 3), (4, 3), (5, 3), (10, 2), (11, 2), (12, 3)]}
        face(g, merge({"K": left + right, "W": [(4, 4), (10, 5)]}, MOUTH["wave"], brows))
        question(g)
    elif e == "sad":
        body(g)
        brows = {"D": [(3, 4), (4, 3), (5, 3), (10, 3), (11, 3), (12, 4)]}
        face(g, merge({"K": rect(4, 5, 2, 3) + rect(10, 5, 2, 3)}, MOUTH["frown"], brows))
        for y in range(8, 10 + (frame % 2)):
            put(g, OX + 4, OY + y, "B")
        put(g, OX + 4, OY + 8, "W")
    elif e == "sleepy":
        body(g, bob=1 if frame % 4 >= 2 else 0)
        b = 1 if frame % 4 >= 2 else 0
        face(g, merge({"K": rect(3, 6, 3, 1) + rect(9, 6, 3, 1)}, MOUTH["tiny"]), b)
        zzz(g, b, step=1 + (frame % 3 >= 1))
    else:
        raise ValueError(emotion)
    return g


# ---- output -----------------------------------------------------------------------------------------

#: On a light theme a few pale parts of the picture (bubbles, panel, spark) would vanish: use stronger ones.
_LIGHT_PARTS = {"Q": "#c6cbd8", "C": "#dfe3ea", "M": "#6f7787", "Y": "#e6a800", "G": "#1a7f37", "B": "#2a7fd0", "W": "#ffffff"}


def _colour(ch: str) -> str:
    from . import palette

    return _LIGHT_PARTS.get(ch, PALETTE[ch]) if palette.MODE == "light" else PALETTE[ch]


def to_text(g: Grid) -> Any:
    """Rich Text with half blocks: each terminal cell carries two pixel rows."""
    from rich.style import Style
    from rich.text import Text

    out = Text()
    rows = len(g)
    for y in range(0, rows, 2):
        for x in range(len(g[0])):
            top = g[y][x]
            bottom = g[y + 1][x] if y + 1 < rows else "."
            if top == "." and bottom == ".":
                out.append(" ")
            elif top == bottom:
                out.append("█", style=Style(color=_colour(top)))
            elif bottom == ".":
                out.append("▀", style=Style(color=_colour(top)))
            elif top == ".":
                out.append("▄", style=Style(color=_colour(bottom)))
            else:
                out.append("▀", style=Style(color=_colour(top), bgcolor=_colour(bottom)))
        if y + 2 < rows:
            out.append("\n")
    return out

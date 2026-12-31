"""The mascot of Forma: its pixels, the figure of a terminal and the SVG.

`just docs` writes docs/assets/mascot.svg from `svg`, so the README and
`checkhealth` show one drawing. The module loads `rich`, as `look` does.
"""

from __future__ import annotations

from host_engine.output import RESET, ColorDepth
from rich.color import Color, ColorSystem

from .look import LOOK

# Each letter is a pixel: M the block, S its shade, L its light, E an eye.
BODY = """
..MMMMMMMMMM....
..MMMMMMMMMM....
..MMMMMMMMMM....
..MMMMMMMMMM....
..MMMMMMMMMM....
..SSSSSLLLLL....
..SSSSSLLLLL....
..SSSSSLLLLL....
...SS....SS.....
"""
# The first two rows are above the body. The loose block stands on it.
RESTING = """
..LLLL..........
..LLLL..........
................
................
....E....E......
....E....E......
................
................
................
................
................
"""
# The block lies on the ground, and the eyes are flat.
STOPPED = """
................
................
................
................
................
...EE....EE.....
................
................
................
............LLLL
............LLLL
"""
SHADES = {"M": LOOK.color, "S": "#B4781F", "L": "#F4CD82", "E": "#1F1D1A"}
GRAYS = {"M": "#B0AAA0", "S": "#847D73", "L": "#DAD5CC", "E": "#1F1D1A"}

SVG = """\
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 1 14 11" shape-rendering="crispEdges">
  <style>
    .eyes {{ animation: blink 4s steps(1) infinite; }}
    @keyframes blink {{ 94% {{ opacity: 0; }} 98% {{ opacity: 1; }} }}
    @media (prefers-reduced-motion: reduce) {{ .eyes {{ animation: none; }} }}
  </style>
  <path fill="{M}" d="{body}"/>
  <path fill="{S}" d="{shade}"/>
  <path fill="{L}" d="{light}"/>
  <path class="eyes" fill="{E}" d="{eyes}"/>
</svg>
"""


def layers(state: str) -> tuple[list[str], list[str]]:
    """The rows of the body and of what `state` puts on it."""
    top = state.split()

    return ["." * len(top[0])] * 2 + BODY.split(), top


def figure(*, stopped: bool, depth: ColorDepth) -> list[str]:
    """The lines of the figure for a terminal of 256 colors or more.

    A half block holds two pixels. No line holds `█`, which some terminals draw
    two cells wide.
    """
    system = (
        ColorSystem.TRUECOLOR
        if depth >= ColorDepth.TRUECOLOR
        else ColorSystem.EIGHT_BIT
    )
    colors = {
        name: Color.parse(value).downgrade(system)
        for name, value in (GRAYS if stopped else SHADES).items()
    }

    def cell(upper: str, lower: str) -> str:
        if upper == lower:
            return painted(" ", back=upper)

        if upper == ".":
            return painted("▄", fore=lower)

        return painted("▀", fore=upper, back=lower)

    def painted(text: str, fore: str = ".", back: str = ".") -> str:
        codes = [
            *(colors[fore].get_ansi_codes() if fore != "." else ()),
            *(colors[back].get_ansi_codes(foreground=False) if back != "." else ()),
        ]

        return f"\033[{';'.join(codes)}m{text}{RESET}" if codes else text

    below, above = layers(STOPPED if stopped else RESTING)
    rows = [
        "".join(low if top == "." else top for low, top in zip(*pair, strict=True))
        for pair in zip(below, above, strict=True)
    ]
    rows.append("." * len(rows[0]))

    return [
        "".join(cell(*pair) for pair in zip(upper, lower, strict=True)).rstrip()
        for upper, lower in zip(rows[::2], rows[1::2], strict=True)
        # The stopped figure is lower.
        if set(upper + lower) != {"."}
    ]


def figure_width(*, stopped: bool) -> int:
    """The columns that the figure needs."""
    return max(
        len(row.rstrip("."))
        for layer in layers(STOPPED if stopped else RESTING)
        for row in layer
    )


def rectangles(rows: list[str], letter: str) -> str:
    """The SVG path of the pixels `letter`, one rectangle for each block."""
    left = {
        (x, y)
        for y, row in enumerate(rows, start=1)
        for x, pixel in enumerate(row)
        if pixel == letter
    }
    path = ""
    while left:
        x, y = min(left, key=lambda pixel: (pixel[1], pixel[0]))
        width = height = 1
        while (x + width, y) in left:
            width += 1

        while all((x + step, y + height) in left for step in range(width)):
            height += 1

        left -= {(x + i, y + j) for i in range(width) for j in range(height)}
        path += f"M{x} {y}h{width}v{height}h-{width}z"

    return path


def svg() -> str:
    """The drawing of the README: the resting mascot, whose eyes blink."""
    below, above = layers(RESTING)

    return SVG.format(
        **SHADES,
        body=rectangles(below, "M"),
        shade=rectangles(below, "S"),
        light=rectangles(above, "L") + rectangles(below, "L"),
        eyes=rectangles(above, "E"),
    )

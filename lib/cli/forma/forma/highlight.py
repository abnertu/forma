"""Styles of the output: the place that prints a line styles its parts."""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Iterable
from enum import StrEnum
from typing import TextIO


class Style(StrEnum):
    """What a style says, with its SGR parameters.

    Only base colors, bold and dim: the theme of the terminal decides the
    shade. A style never replaces a word or a marker.
    """

    GOOD = "32"
    WAITS = "33"
    ATTENTION = "1;33"
    ERROR = "1;31"
    REMOVED = "31"
    HEADING = "1;36"
    COMMAND = "36"
    QUIET = "2"
    STRONG = "1"


RESET = "\033[0m"


def decorated(stream: TextIO) -> bool:
    """Whether `stream` is a terminal that takes colors and progress bars."""
    return (
        stream.isatty()
        and os.environ.get("TERM", "dumb") != "dumb"
        and "NO_COLOR" not in os.environ
        and not os.environ.get("CI")
    )


def styled(text: str, style: Style, stream: TextIO) -> str:
    """`text` in `style` when `stream` takes colors. The style closes before
    each newline."""
    if not decorated(stream):
        return text

    return "\n".join(
        f"\033[{style.value}m{line}{RESET}" if line else "" for line in text.split("\n")
    )


# The patterns of the commands that `hints` finds; `cli` names them, because it
# imports each module that prints.
COMMANDS: list[str] = []


def name_commands(names: Iterable[str], groups: Iterable[str]) -> None:
    """Set the commands of forma; a command of `groups` takes a second word."""
    grouped = set(groups)
    COMMANDS[:] = [
        f"{name} [a-z]+" if name in grouped else name for name in sorted(names)
    ]


def hints(text: str, stream: TextIO) -> str:
    """`text` with each `forma COMMAND [--flag]` in the command style.

    A path component named `forma COMMAND` is no command.
    """
    if not COMMANDS or not decorated(stream):
        return text

    return re.sub(
        rf"(?<![\w/.-])forma (?:{'|'.join(COMMANDS)})(?![\w-])(?: --[a-z-]+)*",
        lambda command: styled(command[0], Style.COMMAND, stream),
        text,
    )


def pair(old: str, new: str, stream: TextIO) -> str:
    """`old -> new`, where the old side steps back."""
    return f"{styled(f'{old} ->', Style.QUIET, stream)} {new}"


def fail(message: str) -> None:
    """Print an error on stderr."""
    print(
        styled("forma:", Style.ERROR, sys.stderr),
        hints(message, sys.stderr),
        file=sys.stderr,
    )


def warn(message: str) -> None:
    """Print a warning on stderr."""
    print(
        styled("warning:", Style.ATTENTION, sys.stderr),
        hints(message, sys.stderr),
        file=sys.stderr,
    )


def not_applied(command: str) -> None:
    """Say on stderr that the plan was not applied, and which command does it."""
    print(
        styled("Not applied.", Style.ATTENTION, sys.stderr),
        hints(f"Run {command} when ready.", sys.stderr),
        file=sys.stderr,
    )

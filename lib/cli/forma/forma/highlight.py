"""The styled parts that several commands of forma print."""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable
from typing import TextIO

from host_engine.output import Style, decorated, styled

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
        lambda command: styled(command[0], Style.COMMAND, color=decorated(stream)),
        text,
    )


def pair(old: str, new: str, stream: TextIO) -> str:
    """`old -> new`, where the old side steps back."""
    return f"{styled(f'{old} ->', Style.QUIET, color=decorated(stream))} {new}"


def fail(message: str) -> None:
    """Print an error on stderr."""
    print(
        styled("forma:", Style.ERROR, color=decorated(sys.stderr)),
        hints(message, sys.stderr),
        file=sys.stderr,
    )


def warn(message: str) -> None:
    """Print a warning on stderr."""
    print(
        styled("warning:", Style.ATTENTION, color=decorated(sys.stderr)),
        hints(message, sys.stderr),
        file=sys.stderr,
    )


def not_applied(command: str) -> None:
    """Say on stderr that the plan was not applied, and which command does it."""
    print(
        styled("Not applied.", Style.ATTENTION, color=decorated(sys.stderr)),
        hints(f"Run {command} when ready.", sys.stderr),
        file=sys.stderr,
    )

"""Check the GRUB password file and the menu that it protects.

No error text holds the hash. A `Conflict` names a path and a rule only.
"""

from __future__ import annotations

import errno
import hashlib
import os
import re
import shlex
import stat
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

import grub
from host_engine import Conflict, Files

DROPIN = "/etc/default/grub.d/zz-nix-config-password.cfg"
# 41_custom sources this file at each boot.
CUSTOM = "/boot/grub/custom.cfg"
HASH = re.compile(r"grub\.pbkdf2\.sha512\.[1-9][0-9]*(?:\.(?:[0-9A-Fa-f]{2})+){2}")
# The hash of grub-mkpasswd-pbkdf2 has about 280 characters.
HASH_FILE_LIMIT = 4096
VARIABLE = re.compile(r"(?:set\s+)?(default|superusers)=")
HEADER = re.compile(
    r"^### BEGIN /etc/grub\.d/00_header ###$.*?^### END /etc/grub\.d/00_header ###$",
    re.MULTILINE | re.DOTALL,
)
# What sets one of the two variables, or hides an entry behind another command.
CHANGE = re.compile(
    r"(?:(?:.*\s)?|--set=|.*:)(?:default|superusers)(?:=.*)?|menuentry|submenu"
    r"|password(?:_\w+)?",
    re.DOTALL,
)
# These run text that Forma does not see.
READERS = re.compile(r"\.|eval|load_env|normal|(?:\w+_)?(?:configfile|source)")
CUSTOM_SOURCES = {"${config_directory}/custom.cfg", "$prefix/custom.cfg"}
# The generator's settings that decide the default entry and the users.
SETTING = re.compile(
    r"\b(GRUB_DEFAULT(?:_BUTTON)?|GRUB_USERS|GRUB_[A-Z]+_ACCESS_LEVEL)\b"
)
DEFAULT = re.compile(r"(?:export\s+)?(GRUB_DEFAULT(?:_BUTTON)?)=(.*)")
# The generators give these entries the access levels of the drop-in.
NATIVE_IDS = ("gnulinux-", "osprober-")
UNATTENDED = "so the machine would wait for the GRUB password at boot"


@dataclass
class Entry:
    """A menu entry or submenu, as GRUB lists it."""

    title: str = ""
    id: str = ""
    # Whether it starts without a password.
    unrestricted: bool = False
    # Whether the menu creates it only under a condition.
    conditional: bool = False
    children: list[Entry] = field(default_factory=list["Entry"])
    # The words of each line that GRUB runs when it reads the menu, for the top.
    commands: list[list[str]] = field(default_factory=list[list[str]])

    @property
    def protected(self) -> bool:
        """Whether only the superuser may start it: recovery and firmware."""
        return "-recovery-" in self.id or self.id == "uefi-firmware"


def read_digest(files: Files, name: str) -> str:
    """The SHA-256 of the hash in `name`, which only root may read."""
    subject = f"the GRUB password file {name}"
    path = files.path(name, symlink_leaf=True)
    try:
        # Without O_NONBLOCK, a FIFO would block the deployment.
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        raise Conflict(f"{subject} is missing") from None
    except OSError as error:
        if error.errno != errno.ELOOP:
            raise

        raise Conflict(f"{subject} must be a regular file") from None

    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise Conflict(f"{subject} must be a regular file")

        if info.st_uid != files.identity[0]:
            raise Conflict(f"{subject} must be owned by root")

        if stat.S_IMODE(info.st_mode) not in (0o600, 0o400):
            raise Conflict(f"{subject} must have mode 0600 or 0400")

        value = stream.read(HASH_FILE_LIMIT).decode("ascii", "replace")

    value = value.removesuffix("\n")
    if not HASH.fullmatch(value):
        raise Conflict(f"{subject} must hold one line with a grub.pbkdf2.sha512 hash")

    return digest(value)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def words(line: str) -> list[str]:
    """The words of a menu line; GRUB quotes them as a shell does."""
    try:
        return shlex.split(line)
    except ValueError:
        raise Conflict("the GRUB menu has a line that Forma cannot read") from None


def command_words(line: str) -> list[str]:
    """The words of a line with one or more commands."""
    lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|")
    lexer.whitespace_split = True
    # A comment later in a line counts as commands: that refuses too much, never
    # too little.
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        raise Conflict("the GRUB menu has a line that Forma cannot read") from None


def read_entry(line: str, conditional: bool) -> Entry:
    arguments = words(line)
    entry = Entry(title=arguments[1], conditional=conditional)
    for option, value in pairwise(arguments):
        if option in ("$menuentry_id_option", "--id"):
            entry.id = value

    # A user list restricts an entry, whatever other options it has.
    entry.unrestricted = "--unrestricted" in arguments and not any(
        argument.startswith("--users") for argument in arguments
    )

    return entry


def condition_step(line: str) -> int:
    """How many conditions `line` opens or, below 0, closes."""
    if line in ("fi", "fi;"):
        return -1

    return int(line.startswith("if ") and not line.endswith(("fi", "fi;")))


def read_menu(menu: str) -> Entry:
    """The entries of a menu in the order of GRUB, and the commands around them."""
    top = Entry()
    # The open blocks; None is a block that is no entry, such as a function.
    blocks: list[Entry | None] = [top]
    conditions = 0
    for raw in menu.splitlines():
        line = raw.strip()
        if line.startswith(("menuentry ", "submenu ")):
            entry = read_entry(line, conditions > 0)
            next(block for block in reversed(blocks) if block).children.append(entry)
            if line.endswith("{"):
                blocks.append(entry)
            else:
                top.commands.append(command_words(line)[1:])

            continue

        if not line or line.startswith("#"):
            continue

        if not any(blocks[1:]):
            top.commands.append(command_words(line))

        if line.endswith("{"):
            blocks.append(None)
        elif line == "}":
            blocks.pop()
            if not blocks:
                raise Conflict("the GRUB menu has blocks that Forma cannot read")
        else:
            conditions += condition_step(line)

    if len(blocks) != 1 or conditions:
        raise Conflict("the GRUB menu has blocks that Forma cannot read")

    return top


def walk(entries: list[Entry]) -> Iterator[Entry]:
    for entry in entries:
        yield entry
        yield from walk(entry.children)


def assigned(text: str, name: str) -> list[str]:
    """Each value that `text` assigns to the GRUB variable `name`."""
    values: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        match = VARIABLE.match(line)
        if match and match[1] == name:
            values.append(words(line)[-1].partition("=")[2])

    return values


def password_commands(menu: str) -> list[list[str]]:
    return [
        line.split() for line in menu.splitlines() if re.match(r"\s*password", line)
    ]


def starts(entries: list[Entry], choice: str, native_open: bool) -> bool:
    """Whether GRUB starts `choice`, an index, title or ID, without a password.

    A choice that Forma cannot resolve for certain counts as no.
    """
    head, _, rest = choice.partition(">")
    if head.isdigit():
        # An absent conditional entry moves the index of each later one.
        before = entries[: int(head) + 1]
        certain = len(before) > int(head) and not any(e.conditional for e in before)
        entry = before[-1] if certain else None
    else:
        entry = next((e for e in entries if head and head in (e.title, e.id)), None)

    if entry is None or entry.conditional:
        return False

    native = native_open and entry.id.startswith(NATIVE_IDS) and not entry.protected
    if not entry.unrestricted and not native:
        return False

    return not entry.children or starts(entry.children, rest or "0", native_open)


def check_choices(
    entries: list[Entry], choices: list[str], *, native_open: bool = False
) -> None:
    """Require that each default of `choices` boots without a person.

    With `native_open`, native Linux entries count as open: a menu that Forma
    has not generated yet has no `--unrestricted`.
    """
    # GRUB starts entry 0 when it finds no default.
    if not starts(entries, "0", native_open):
        raise Conflict(f"the first GRUB entry is not a normal entry, {UNATTENDED}")

    if not all(starts(entries, choice, native_open) for choice in choices):
        raise Conflict(
            f"GRUB_DEFAULT is not 0 or the ID of a normal entry, {UNATTENDED}"
        )


def split_header(menu: str) -> tuple[str, str]:
    """The part of 00_header, which sets the default and the users, and the rest."""
    header = HEADER.search(menu)
    if header is None:
        return "", menu

    return header[0], menu[: header.start()] + menu[header.end() :]


def read_own(text: str, name: str) -> Entry:
    """Read `text` of `name`; refuse a change of the default or the users."""
    top = read_menu(text)
    for command in top.commands:
        reads = any(
            READERS.fullmatch(word) and following not in CUSTOM_SOURCES
            for word, following in pairwise([*command, ""])
        )
        if reads or any(CHANGE.fullmatch(word) for word in command):
            raise Conflict(
                f"{name} has a line of its own that can change the default entry or "
                "the GRUB users at boot; remove it to use boot.grub.password"
            )

    return top


def native_choices(files: Files) -> list[str]:
    """The defaults that the native settings select.

    Refuse settings that the drop-in cannot override or that Forma cannot read.
    """
    sources = [files.path(grub.DEFAULTS)]
    sources.extend(sorted(files.path(str(Path(DROPIN).parent)).glob("*.cfg")))
    chosen: dict[str, str] = {}
    for name in map(files.system_name, sources):
        if name == DROPIN:
            continue

        for raw in files.read(name).splitlines():
            line = raw.strip()
            setting = SETTING.search(line)
            if setting is None or line.startswith("#"):
                continue

            if setting[1].endswith("_LEVEL") and name < DROPIN:
                continue

            if not setting[1].startswith("GRUB_DEFAULT"):
                raise Conflict(
                    f"{name} sets {setting[1]}; remove it to use boot.grub.password"
                )

            variable, value = read_default(line, name)
            chosen[variable] = value

    return list(chosen.values())


def read_default(line: str, name: str) -> tuple[str, str]:
    assignment = DEFAULT.fullmatch(line)
    try:
        values = shlex.split(assignment[2], comments=True) if assignment else []
    except ValueError:
        values = []

    if assignment is None or len(values) != 1 or re.search(r"[$`\\]", assignment[2]):
        raise Conflict(
            f"boot.grub.password needs a literal GRUB_DEFAULT assignment in {name}"
        )

    return assignment[1], values[0] or "0"


def check_native(files: Files) -> None:
    """Refuse native settings and menu lines that would wait for a person.

    The installed menu has the entries of the next one, but its header can be
    older than the native settings. So the settings give the default.
    """
    read_own(files.read(CUSTOM), CUSTOM)
    _, rest = split_header(files.read(grub.MENU))
    top = read_own(rest, grub.MENU)
    check_choices(top.children, native_choices(files), native_open=True)


def check_protection(menu: str, user: str, expected: str) -> None:
    """Require the one superuser with the hash of digest `expected`."""
    header, rest = split_header(menu)
    commands = password_commands(header)
    if (
        len(commands) != 1
        or commands[0][:2] != ["password_pbkdf2", user]
        or [digest(value) for value in commands[0][2:]] != [expected]
    ):
        raise Conflict("the GRUB menu does not hold the declared password alone")

    if assigned(header, "superusers") != [user]:
        raise Conflict("the GRUB menu does not set the declared superusers")

    top = read_own(rest, grub.MENU)
    for entry in walk(top.children):
        if entry.protected and entry.unrestricted:
            raise Conflict("a GRUB recovery or firmware entry needs no password")

        if (
            entry.id.startswith("gnulinux-")
            and not entry.protected
            and not entry.unrestricted
        ):
            raise Conflict("a normal GRUB entry needs a password")

    # `grub-reboot` sets next_entry for one boot, on purpose.
    choices = [v for v in assigned(header, "default") if v != "${next_entry}"]
    check_choices(top.children, choices)

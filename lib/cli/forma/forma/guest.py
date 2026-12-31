"""The provisioning report of a WinBoat guest, which the guest itself writes.

`modules/winboat/guest-provision.ps1` copies its result into the home directory
that WinBoat shares with Windows. Each program in the guest can write there, so
the report is untrusted input.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import NamedTuple, cast

REPORT_LIMIT = 65536
"""Bytes of the largest report that is read."""

MANIFEST = "share/winboat/resources/guest_server/nix-config/manifest.json"
"""The declaration in the WinBoat package (modules/winboat/overlay.nix)."""

KINDS = {"app": "app", "registry": "registry value"}
WARNINGS = {
    "time-sync-failed": "the guest did not set its clock",
    "time-sync-timeout": "the guest did not set its clock",
}
"""The text of each entry kind and of each warning that the report can hold. The
provisioner adds `host-report-failed` only when it could not write the report."""

Check = Callable[[object], bool]


class Refused(Exception):
    """The report is not one that the provisioner writes. The message holds no
    content of the report."""


class Report(NamedTuple):
    written: date
    """The day of the file, which the guest can set."""
    problems: list[str]
    notes: list[str]
    """What is no problem, but explains a difference from the declaration."""


def report_path() -> Path:
    """The fixed place of the report. The guest does not know `XDG_STATE_HOME`."""
    return Path.home() / ".local/state/nix-config/winboat/result.json"


def read_report() -> Report | None:
    """What failed in the guest, or `None` without a report. Raise `Refused` for
    a report with an unexpected form.

    The text holds fixed words, counts and declared names. A name that the
    installed WinBoat does not declare only counts, because the guest chose it.
    """
    file = read_file(report_path())
    if file is None:
        return None

    body, written = file
    try:
        report = cast("object", json.loads(body))
    except (ValueError, RecursionError) as error:
        raise Refused("it is not JSON") from error

    if not matches(report, REPORT):
        raise Refused("it has an unexpected key or value")

    fields = cast("dict[str, list[object]]", report)
    entries = cast("list[dict[str, str]]", fields["entries"])
    failed = {
        entry_name(entry): entry["kind"]
        for entry in entries
        if entry["status"] == "failed"
    }
    declared = declared_names()
    notes: list[str] = []
    problems = [f"{describe(name)} failed" for name in failed if name in declared]
    for kind, words in KINDS.items():
        count = sum(failed[name] == kind and name not in declared for name in failed)
        if count:
            problems.append(f"undeclared {words} entries that failed: {count}")

    if fields["manifest"] == cast("object", "invalid"):
        problems.append("the guest refused its manifest")
    else:
        # A complete run has an entry for each name that its manifest declared.
        known = {entry_name(entry) for entry in entries}
        notes = [
            f"{describe(name)} is declared after the installation; "
            "it applies to a new guest"
            for name in sorted(declared - known)
        ]

    # Two warnings can have the same text.
    problems += dict.fromkeys(
        WARNINGS[warning] for warning in cast("list[str]", fields["warnings"])
    )

    return Report(written, problems, notes)


def entry_name(entry: dict[str, str]) -> tuple[str, ...]:
    """The identity of an app or of a registry value."""
    return (entry["key"], entry["name"]) if "key" in entry else (entry["name"],)


def describe(name: tuple[str, ...]) -> str:
    """The text of a declared name, from the identity of its entry."""
    if len(name) == 1:
        return f"{KINDS['app']} {name[0]}"

    return f"{KINDS['registry']} {name[0]}\\{name[1] or '(default)'}"


def installed() -> str | None:
    """The WinBoat program, or `None` without WinBoat."""
    return shutil.which("winboat")


def declared_names() -> set[tuple[str, ...]]:
    """The apps and registry values that the installed WinBoat gives a new
    guest; none without WinBoat."""
    program = installed()
    if program is None:
        return set()

    try:
        manifest = cast(
            "dict[str, list[dict[str, str]]]",
            json.loads(
                (Path(program).resolve().parents[1] / MANIFEST).read_text("utf-8")
            ),
        )
    except (OSError, ValueError):
        return set()

    return {entry_name(entry) for entry in manifest["apps"] + manifest["registry"]}


def read_file(path: Path) -> tuple[bytes, date] | None:
    """The bytes and the day of the report, or `None` when there is no file.
    Follow no symlink at the file or at its directory."""
    try:
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            mode = os.fstat(directory).st_mode
            # Without O_NONBLOCK, a FIFO would hold the command.
            descriptor = os.open(
                path.name,
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=directory,
            )
        finally:
            os.close(directory)

        try:
            # The guest can remove the directory, and Samba then makes an open one.
            if mode & (stat.S_IWGRP | stat.S_IWOTH):
                raise Refused(
                    "other accounts can write its directory; run forma switch"
                )

            status = os.fstat(descriptor)
            if not stat.S_ISREG(status.st_mode):
                raise Refused("it is not a regular file")

            with open(descriptor, "rb", closefd=False) as file:
                body = file.read(REPORT_LIMIT + 1)
        finally:
            os.close(descriptor)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise Refused("it is a symlink or cannot be read") from error

    if len(body) > REPORT_LIMIT:
        raise Refused(f"it has more than {REPORT_LIMIT} bytes")

    try:
        return body, date.fromtimestamp(status.st_mtime)
    except (ValueError, OverflowError, OSError) as error:
        raise Refused("its date is out of range") from error


def is_text(value: object) -> bool:
    return isinstance(value, str)


def is_optional_text(value: object) -> bool:
    return value is None or isinstance(value, str)


def is_flag(value: object) -> bool:
    return isinstance(value, bool)


def is_optional_integer(value: object) -> bool:
    return value is None or (isinstance(value, int) and not isinstance(value, bool))


def one_of(*values: object) -> Check:
    """A check that accepts each of `values` with its own type."""
    return lambda value: any(
        type(value) is type(expected) and value == expected for expected in values
    )


def list_of(check: Check) -> Check:
    """A check that accepts a list whose items all pass `check`."""
    return lambda value: (
        isinstance(value, list) and all(map(check, cast("list[object]", value)))
    )


def matches(value: object, form: dict[str, Check]) -> bool:
    """Whether `value` is an object with exactly the keys of `form` and a valid
    value for each."""
    if not isinstance(value, dict):
        return False

    fields = cast("dict[str, object]", value)

    return fields.keys() == form.keys() and all(
        check(fields[key]) for key, check in form.items()
    )


def is_entry(value: object) -> bool:
    return matches(value, APP) or matches(value, REGISTRY)


APP: dict[str, Check] = {
    "kind": one_of("app"),
    "name": is_text,
    "status": one_of("installed", "present", "failed"),
    "reason": is_optional_text,
    "exitCode": is_optional_integer,
    "restartNeeded": is_flag,
    "processesRemain": is_flag,
    "cleanup": is_optional_text,
}
REGISTRY: dict[str, Check] = {
    "kind": one_of("registry"),
    "key": is_text,
    "name": is_text,
    "status": one_of("applied", "failed"),
    "reason": is_optional_text,
}
REPORT: dict[str, Check] = {
    "schemaVersion": one_of(1),
    "manifest": one_of("valid", "invalid"),
    "problems": list_of(is_text),
    "warnings": list_of(one_of(*WARNINGS)),
    "entries": list_of(is_entry),
}

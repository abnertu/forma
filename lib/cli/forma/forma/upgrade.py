"""upgrade self: adopt the newest Forma on the checkout's channel."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import releases
from .aur import lock_before_upgrade, require_locked
from .common import Refusal, Usage, on_nixos
from .deploy import advance_snapshot, deploy
from .highlight import hints, not_applied, pair
from .machine import Machine

# `inputs.forma.url = "...";` or `forma.url = "...";` inside `inputs = { ... }`.
INPUT = re.compile(r'(?<![\w.-])((?:inputs\.)?forma\.url\s*=\s*")([^"]*)(")')
SOURCE = re.compile(re.escape(releases.URL) + r"(?:/([^\s?#]+))?")
# arch-switch exits with it while declared packages are missing.
MISSING_PACKAGES = 3


def locked(lock: Path) -> tuple[str, str]:
    """The locked revision of the forma input, and its original ref."""
    if not lock.is_file():
        return "", ""

    try:
        data: dict[str, Any] = json.loads(lock.read_text())
        nodes: dict[str, Any] = data["nodes"]
        name = nodes[data["root"]].get("inputs", {}).get("forma")
        node: dict[str, Any] = nodes.get(name, {}) if isinstance(name, str) else {}
        rev: str = node.get("locked", {}).get("rev", "")
        ref: str = node.get("original", {}).get("ref", "")
    except (ValueError, KeyError, AttributeError, TypeError) as error:
        raise Refusal(f"{lock} is not a readable flake lock: {error}") from error

    return rev, ref


def describe(rev: str, ref: str) -> str:
    return f"{rev[:12] or 'unlocked'} ({ref or 'main'})"


def target(text: str, match: re.Match[str], ref: str, old_rev: str) -> str | None:
    """The flake text that pins the newest Forma, or None when it is current.

    A release pin moves to the newest tag; a branch pin keeps its URL and
    always refreshes its lock entry.
    """
    if not releases.TAG.fullmatch(ref):
        return text

    tag, commit = releases.newest(releases.tags())
    if releases.version(ref) > releases.version(tag):
        raise Refusal(f"the pinned {ref} is newer than the newest release {tag}")

    if ref == tag and old_rev == commit:
        return None

    url = f"{releases.URL}/{tag}"

    return text[: match.start(2)] + url + text[match.end(2) :]


def upgrade_system(machine: Machine) -> int:
    """Review the AUR changes, move arch.snapshot to yesterday, then deploy in
    update mode."""
    if not on_nixos():
        # The ISO bootstrap keeps the date that the base system came from.
        if os.environ.get("FORMA_KEEP_SNAPSHOT"):
            require_locked(machine)
        else:
            lock_before_upgrade(machine)
            advance_snapshot(machine)

    return deploy(machine, "update")


def upgrade_self(machine: Machine, args: list[str]) -> int:
    """Pin the newest Forma, plan, ask, and switch."""
    if args not in ([], ["--yes"]):
        raise Usage

    yes = args == ["--yes"]
    pin_newest(machine)
    status = deploy(machine, "plan")
    if status != 0:
        return status

    interactive = sys.stdin.isatty()
    if not yes and not (
        interactive
        and input("Apply this plan with forma switch? [y/N] ").lower().startswith("y")
    ):
        not_applied("forma switch")
        return 0

    status = deploy(machine, "switch")
    if status != MISSING_PACKAGES:
        return status

    # The switch stopped before any change. --yes agrees to the switch only,
    # not to a full system upgrade, which can need a reboot.
    if (
        not yes
        and interactive
        and input("Run forma upgrade system now? [y/N] ").lower().startswith("y")
    ):
        return upgrade_system(machine)

    print(
        hints(
            "Declared packages are missing; run forma upgrade system to install them.",
            sys.stderr,
        ),
        file=sys.stderr,
    )

    return status


def pin_newest(machine: Machine) -> None:
    """Point the checkout's forma input at the newest Forma on its channel."""
    flake_file = machine.flake / "flake.nix"
    lock_file = machine.flake / "flake.lock"
    original = flake_file.read_bytes()
    text = original.decode()
    matches = list(INPUT.finditer(text))
    if len(matches) != 1:
        raise Refusal(
            f"{flake_file} must set the forma input URL exactly once; found {len(matches)}"
        )

    (match,) = matches
    source = SOURCE.fullmatch(match[2])
    if source is None:
        raise Refusal(
            f"the forma input is {match[2]!r}, not {releases.URL}[/<ref>]; "
            "update it yourself"
        )

    ref = source[1] or ""
    old_rev, old_ref = locked(lock_file)
    new_text = target(text, match, ref, old_rev)
    if new_text is None:
        print(f"Forma is current: {describe(old_rev, ref)}", file=sys.stderr)
    else:
        refresh(machine, flake_file, lock_file, original, new_text)
        new_rev, new_ref = locked(lock_file)
        old, new = describe(old_rev, old_ref), describe(new_rev, new_ref)
        print(f"Forma: {pair(old, new, sys.stderr)}", file=sys.stderr)


def refresh(
    machine: Machine, flake_file: Path, lock_file: Path, old: bytes, new: str
) -> None:
    """Write the new URL and update the forma lock entry, or restore both files."""
    lock_bytes = lock_file.read_bytes() if lock_file.exists() else None
    try:
        flake_file.write_bytes(new.encode())
        result = subprocess.run(
            [
                "nix",
                *machine.log_format,
                "flake",
                "update",
                "forma",
                "--flake",
                str(machine.flake),
                *(["--verbose"] if machine.verbose else []),
            ],
            check=False,
        )
        if result.returncode != 0:
            raise Refusal(
                f"nix flake update forma failed with exit status {result.returncode}"
            )
    except BaseException:
        flake_file.write_bytes(old)
        if lock_bytes is None:
            lock_file.unlink(missing_ok=True)
        else:
            lock_file.write_bytes(lock_bytes)

        raise

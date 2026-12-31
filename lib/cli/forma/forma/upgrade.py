"""upgrade self: adopt the newest commit of the checkout's Forma input."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from .aur import lock_before_upgrade, require_locked
from .common import Refusal, Usage, on_nixos
from .deploy import advance_snapshot, deploy
from .highlight import hints, not_applied, pair
from .machine import Machine

# `inputs.forma.url = "...";` or `forma.url = "...";` inside `inputs = { ... }`.
INPUT = re.compile(r'(?<![\w.-])(?:inputs\.)?forma\.url\s*=\s*"([^"]*)"')
# The flake of Forma, which follows main; scripts/install.sh and
# scripts/build_install_asset.py name it too. A ref after it pins a tag, a
# branch or a commit.
URL = "github:abnertu/forma"
SOURCE = re.compile(re.escape(URL) + r"(?:/[^\s?#]+)?")
# arch-switch exits with it while declared packages are missing.
MISSING_PACKAGES = 3


def locked(lock: Path) -> tuple[str, str]:
    """The locked revision of the forma input, and the ref or commit that it names."""
    if not lock.is_file():
        return "", ""

    try:
        data: dict[str, Any] = json.loads(lock.read_text())
        nodes: dict[str, Any] = data["nodes"]
        name = nodes[data["root"]].get("inputs", {}).get("forma")
        node: dict[str, Any] = nodes.get(name, {}) if isinstance(name, str) else {}
        rev: str = node.get("locked", {}).get("rev", "")
        original: dict[str, str] = node.get("original", {})
        ref = original.get("ref") or original.get("rev", "")[:12]
    except (ValueError, KeyError, AttributeError, TypeError) as error:
        raise Refusal(f"{lock} is not a readable flake lock: {error}") from error

    return rev, ref


def describe(rev: str, ref: str) -> str:
    return f"{rev[:12] or 'unlocked'} ({ref or 'main'})"


def upgrade_system(machine: Machine) -> int:
    """Review the AUR changes, move arch.snapshot to the newest archived day,
    then deploy in update mode."""
    if not on_nixos():
        # The ISO bootstrap keeps the date that the base system came from.
        if os.environ.get("FORMA_KEEP_SNAPSHOT"):
            require_locked(machine)
        else:
            lock_before_upgrade(machine)
            advance_snapshot(machine)

    return deploy(machine, "update")


def upgrade_self(machine: Machine, args: list[str]) -> int:
    """Refresh the Forma input, plan, ask, and switch."""
    if args not in ([], ["--yes"]):
        raise Usage

    yes = args == ["--yes"]
    refresh_input(machine)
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


def refresh_input(machine: Machine) -> None:
    """Lock the newest commit that the checkout's forma input names."""
    flake_file = machine.flake / "flake.nix"
    lock_file = machine.flake / "flake.lock"
    urls = [match[1] for match in INPUT.finditer(flake_file.read_text())]
    if len(urls) != 1:
        raise Refusal(
            f"{flake_file} must set the forma input URL exactly once; found {len(urls)}"
        )

    (url,) = urls
    if SOURCE.fullmatch(url) is None:
        raise Refusal(
            f"the forma input is {url!r}, not {URL}[/<ref>]; update it yourself"
        )

    old = describe(*locked(lock_file))
    update_lock(machine, lock_file)
    rev, ref = locked(lock_file)
    new = describe(rev, ref)
    if old == new:
        print(f"Forma is current: {new}", file=sys.stderr)
        if ref:
            print(
                f"The forma input names {ref}. If this is a tag or a commit, "
                f"it does not move. To upgrade, change the input in {flake_file}.",
                file=sys.stderr,
            )
    else:
        print(f"Forma: {pair(old, new, sys.stderr)}", file=sys.stderr)


def update_lock(machine: Machine, lock_file: Path) -> None:
    """Update the forma lock entry, or restore the lock."""
    lock_bytes = lock_file.read_bytes() if lock_file.exists() else None
    try:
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
        if lock_bytes is None:
            lock_file.unlink(missing_ok=True)
        else:
            lock_file.write_bytes(lock_bytes)

        raise

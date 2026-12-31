"""Privileged entrypoint of one resource group."""

from __future__ import annotations

import sys
from pathlib import Path

# Runs as root from the read-only store: writing bytecode would modify it.
sys.dont_write_bytecode = True
sys.path[:0] = [str(Path(__file__).resolve().parent)]

from host_engine import Change
from host_engine.resources import GroupAdapter, run_group
from owner import FORMA


class Group(GroupAdapter):
    """A group whose records belong to Forma."""

    owner = FORMA


class QuietGroup(Group):
    """A group without any resource, declared or recorded, prints no plan.

    The engine would print a summary with two zeros, such as for the AI
    services of a machine that has none.
    """

    def plan(self) -> list[Change]:
        changes = super().plan()
        if not changes:
            raise SystemExit(0)

        return changes


if __name__ == "__main__":
    raise SystemExit(run_group(QuietGroup))

"""plan, switch, update, uninstall and forget: build the deployment and run it."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from host_engine.output import Style, decorated, styled

from .checkhealth import checkhealth
from .common import now, revision, stage_without_commit
from .highlight import pair
from .machine import Machine, append_record, record_switch
from .rules import SNAPSHOT, newest_snapshot, yesterday

FLAGS = {"plan": ["--plan"], "update": ["--update"], "uninstall": ["--uninstall"]}


def deploy(machine: Machine, mode: str) -> int:
    """Build #deployment and run it in `mode`; return its exit status.

    A successful switch or update records the checkout revision. An update
    also runs checkhealth afterwards, because kernels, units and replaced files
    change then; the update's own exit status stays the result.
    """
    status, artifact = machine.build_deployment()
    if status != 0:
        return status

    if mode == "update":
        # Recorded before running: a stopped update has still upgraded packages.
        append_record("updates", now())

    status = run_deployment(machine, artifact, mode)
    if status == 0 and mode in ("switch", "update"):
        record_switch(revision(machine.flake), artifact)

    if mode == "update":
        heading = styled(
            "After the update:", Style.HEADING, color=decorated(sys.stderr)
        )
        print(f"\n{heading}", file=sys.stderr)
        sys.stderr.flush()
        checkhealth(machine)

    return status


def advance_snapshot(machine: Machine) -> None:
    """Move the locked Arch Linux Archive date in configuration.nix to the newest
    day before today, in UTC, that the archive holds.

    A configuration without exactly one such line stays as it is.
    """
    path = machine.flake / "configuration.nix"
    text = path.read_text() if path.is_file() else ""
    found = SNAPSHOT.findall(text)
    latest = yesterday().isoformat()
    if len(found) != 1 or found[0][1] >= latest:
        return

    date = newest_snapshot()
    if date != latest:
        print(
            f"The Arch Linux Archive has no packages of {latest}; its newest day is {date}",
            file=sys.stderr,
        )

    if found[0][1] >= date:
        return

    path.write_text(SNAPSHOT.sub(rf"\g<1>{date}\g<3>", text))
    stage_without_commit(machine.flake, "configuration.nix")
    print(
        f"arch.snapshot {pair(found[0][1], date, sys.stderr)} in configuration.nix; "
        "commit it after the update",
        file=sys.stderr,
    )


def forget(machine: Machine, record: str) -> int:
    """Drop one receipt record; the native state stays as it is."""
    status, artifact = machine.build_deployment()
    if status != 0:
        return status

    return run_deployment(machine, artifact, "forget", ["--forget", record])


def run_deployment(
    machine: Machine, artifact: str, mode: str, flags: list[str] | None = None
) -> int:
    """Run the deployment program of `artifact` in `mode`."""
    args = (flags or FLAGS.get(mode, [])) + (["--verbose"] if machine.verbose else [])
    # The deployment's only program is named after the machine.
    (program,) = Path(artifact, "bin").iterdir()

    return subprocess.run([str(program), *args], check=False).returncode

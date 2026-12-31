"""status and changes: what the machine runs, and what updates changed."""

from __future__ import annotations

import datetime
import re
import sys

from host_engine.output import Style, decorated, styled

from .common import ROOT, Refusal, parse_time, pending_work, revision
from .generations import current_generation
from .highlight import pair
from .machine import Machine, last_switch, record_path

PACMAN_LOG = ROOT / "var/log/pacman.log"
PACKAGE_EVENT = re.compile(
    r"\[(?P<when>[^\]]+)\] \[ALPM\] "
    r"(?P<action>installed|upgraded|downgraded|reinstalled|removed) "
    r"(?P<name>\S+) \((?P<versions>[^)]*)\)"
)
ACTIONS = ("upgraded", "downgraded", "installed", "reinstalled", "removed")


def field(label: str, value: str) -> None:
    """Print one line of `status`."""
    print(
        f"{styled(f'{label:<13}', Style.HEADING, color=decorated(sys.stdout))}{value}"
    )


def status(machine: Machine) -> int:
    """Print the checkout, the last switch, the home generation and pending work."""
    field("Checkout", f"{machine.flake} ({revision(machine.flake)})")
    if (last := last_switch()) is not None:
        when, switched = last
        field("Last switch", f"{when} from {switched}")
    else:
        unrecorded = styled(
            "not recorded by forma", Style.ATTENTION, color=decorated(sys.stdout)
        )
        field("Last switch", unrecorded)

    current = current_generation()
    field("Home", f"generation {current if current is not None else ''}")
    pending = pending_work()
    if pending:
        work = f"{' '.join(pending)} (rerun the interrupted command)"
        field("Pending", styled(work, Style.ATTENTION, color=decorated(sys.stdout)))
    else:
        field("Pending", styled("none", Style.GOOD, color=decorated(sys.stdout)))

    return 0


def changes(since: str | None) -> int:
    """Print pacman's package changes since `since`, or since the last update."""
    start = parse_time(since if since is not None else last_update())
    sections = package_events(start)
    if not sections:
        print(f"No package changes since {start.isoformat()}.")
        return 0

    heading = f"Package changes since {start.isoformat()}"
    print(styled(heading, Style.HEADING, color=decorated(sys.stdout)))
    for action in ACTIONS:
        entries = sorted(sections.get(action, []))
        if entries:
            width = max(len(name) for name, _ in entries)
            heading = f"{action.capitalize()} ({len(entries)})"
            print("\n" + styled(heading, Style.HEADING, color=decorated(sys.stdout)))
            for name, versions in entries:
                old, arrow, new = versions.partition(" -> ")
                shown = pair(old, new, sys.stdout) if arrow else versions
                print(f"  {name:<{width}}  {shown}")

    return 0


def last_update() -> str:
    """The start time of the last update that forma recorded."""
    record = record_path("updates")
    starts = record.read_text().split() if record.is_file() else []
    if not starts:
        raise Refusal("no update recorded by forma yet; pass --since TIME")

    return starts[-1]


def package_events(start: datetime.datetime) -> dict[str, list[tuple[str, str]]]:
    """pacman.log events from `start` on: action -> [(package, versions)]."""
    try:
        log = PACMAN_LOG.read_text(errors="replace").splitlines()
    except OSError as error:
        raise Refusal(f"cannot read {PACMAN_LOG}: {error.strerror}") from None

    sections: dict[str, list[tuple[str, str]]] = {}
    for line in log:
        event = PACKAGE_EVENT.match(line)
        if event is None:
            continue

        try:
            when = datetime.datetime.fromisoformat(event["when"])
        except ValueError:
            continue

        if when >= start:
            sections.setdefault(event["action"], []).append(
                (event["name"], event["versions"])
            )

    return sections

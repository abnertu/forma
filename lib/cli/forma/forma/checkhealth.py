"""checkhealth: report the problems that need attention; it changes nothing."""

from __future__ import annotations

import json
import os
import pwd
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from host_engine.output import Style, decorated, styled

from . import guest
from .aur import lock_path, read_lock, vercmp
from .common import ROOT, Refusal, config_home, on_nixos, pending_work, query, revision
from .generations import current_generation, link
from .highlight import hints
from .machine import Machine, last_switch
from .packages import ManifestError, Row, State, duplicates, manifest_rows

# Home Manager and editors leave these beside a file that was in the way.
BACKUP_SUFFIXES = (".bak", ".backup", ".orig", ".old")
# Statuses of noctalia-config (modules/noctalia/preferences/sync.py).
NOCTALIA_DISABLED = 4
NOCTALIA_UNCAPTURED = 3
"""`noctalia-config capture --check` status for uncaptured GUI changes."""
MIRROR_TIMEOUT = 5
"""Seconds that a mirror has to connect and to answer each read."""
MIRROR_MAX_AGE = 86400
"""Seconds after its last sync that a mirror counts as stale."""


@dataclass(frozen=True)
class Finding:
    """The result of a check: a problem, or the healthy state when there is none."""

    problem: str | None
    fine: str


class Unread(Exception):
    """A value of the checkout did not evaluate; the text is the problem to print."""


# The values in `lib.checkhealth` of the machine flake, by their name in a problem.
VALUES = {
    "noctalia": "Noctalia preferences",
    "manifest": "package manifest",
    "patched": "patched packages",
    "mirrors": "declared mirrors",
}


class Checkout:
    """The machine checkout and the values that several checks read from it.

    One evaluation gives all values, because each evaluation of a machine costs
    more than a second. When it fails, each value evaluates alone, so that one
    broken value stops only its own check.
    """

    def __init__(self, machine: Machine):
        self.machine = machine
        self.values: dict[str, object] | None = None
        # The cause for each value that did not evaluate.
        self.failures: dict[str, str] = {}
        # The first check that named each cause.
        self.causes: dict[str, str] = {}

    def value(self, name: str, label: str) -> object:
        """The value `name` for the check `label`, or Unread with the problem.

        A cause that an earlier check named stands there only.
        """
        if self.values is None:
            # Only noctalia-config reads its value, which evaluates a whole home.
            compared = shutil.which("noctalia-config") is not None
            self.values = self.read(
                [each for each in VALUES if compared or each != "noctalia"]
            )

        if name not in self.values and name not in self.failures:
            self.values |= self.read([name])

        if name in self.failures:
            cause = self.failures[name]
            first = self.causes.setdefault(cause, label)

            raise Unread(
                f"cannot read the {VALUES[name]}: {cause}"
                if first == label
                else f"not checked: the checkout does not evaluate (see {first})"
            )

        return self.values[name]

    def read(self, names: list[str]) -> dict[str, object]:
        """The named values from one evaluation; empty when it failed."""
        result = self.evaluate(names)
        if result.returncode == 0:
            return cast(dict[str, object], json.loads(result.stdout))

        if len(names) == 1:
            lines = result.stderr.strip().splitlines()
            self.failures[names[0]] = lines[-1].strip() if lines else "nix eval failed"

        return {}

    def manifest(self, label: str) -> list[Row]:
        """The package manifest for the check `label`, or Unread."""
        try:
            return manifest_rows(self.value("manifest", label))
        except ManifestError as error:
            raise Unread(f"cannot read the package manifest: {error}") from None

    def selection(self, label: str) -> object:
        """What noctalia-config reads for this user, for the check `label`, or Unread."""
        selection = self.value("noctalia", label)
        if selection is None:
            user = pwd.getpwuid(os.getuid()).pw_name

            raise Unread(f"not checked: the checkout declares no account {user}")

        return selection

    def evaluate(self, names: list[str]) -> subprocess.CompletedProcess[str]:
        """Evaluate the named values with one `nix eval`."""
        user = json.dumps(pwd.getpwuid(os.getuid()).pw_name)
        # The flake holds the selection of each account; only this one matters.
        own = {"noctalia": f".${{{user}}} or null"}
        fields = " ".join(f"{name} = c.{name}{own.get(name, '')};" for name in names)

        return subprocess.run(
            [
                "nix",
                "eval",
                "--json",
                *self.machine.nix_args,
                self.machine.target("lib.checkhealth"),
                "--apply",
                f"c: {{ {fields} }}",
            ],
            capture_output=True,
            text=True,
            check=False,
        )


def checkhealth(machine: Machine) -> int:
    """Print one line for each check; return 1 if any found a problem.

    On a terminal, a row names the running check, and the mascot stands below
    the lines: at rest, or stopped when a check found a problem.
    """
    # These load rich, which the other commands do not need.
    from host_engine import Progress

    from .look import LOOK

    checkout = Checkout(machine)
    checks: list[tuple[str, Callable[[Checkout], Finding]]] = (
        [
            ("switch", check_system_revision),
            ("kernel", check_booted_kernel),
            ("failed", check_failed_units),
            ("started", check_idle_units),
            ("lock", check_lock),
            ("keyring", check_keyring),
            ("noctalia", check_noctalia),
            ("leftover", check_backups),
            ("develop", check_development),
            ("guest", check_guest),
        ]
        if on_nixos()
        else [
            ("switch", check_switch),
            ("pending", check_pending),
            ("kernel", check_kernel),
            ("failed", check_failed_units),
            ("started", check_idle_units),
            ("lock", check_lock),
            ("keyring", check_keyring),
            ("noctalia", check_noctalia),
            ("leftover", check_backups),
            ("develop", check_development),
            ("packages", check_packages),
            ("patched", check_patched),
            ("mirrors", check_mirrors),
            ("aur", check_aur),
            ("guest", check_guest),
        ]
    )
    problems = 0
    lines: list[str] = []
    with (
        Progress(look=LOOK) as progress,
        progress.task(checks[0][0], transient=True) as task,
    ):
        for label, check in checks:
            task.rename(label)
            finding = check(checkout)
            problems += finding.problem is not None
            state, style = (
                ("warn", Style.ATTENTION) if finding.problem else ("ok", Style.GOOD)
            )
            message = finding.problem or finding.fine
            text = hints(message, sys.stdout)
            padding = " " * (5 - len(state))
            lines.append(f"{state}{padding} {label:<9} {message}")
            # The row stops for the line, or a redraw could wipe it.
            with task.external_output():
                print(
                    f"{styled(state, style, color=decorated(sys.stdout))}{padding} {label:<9} {text}",
                    # A pipe also gets each line when its check ends.
                    flush=True,
                )

    for line in closing_figure(lines, stopped=problems > 0):
        print(line)

    return 1 if problems else 0


def closing_figure(lines: list[str], *, stopped: bool) -> list[str]:
    """The figure below `lines` with the empty line before it.

    It is empty for a stream or a terminal that cannot show it, and where it
    would move a line of `lines` out of the screen.
    """
    from host_engine.output import ColorDepth, color_depth

    depth = color_depth(sys.stdout)
    if depth < ColorDepth.EXTENDED:
        return []

    from rich.cells import cell_len

    from .mascot import figure, figure_width

    columns, rows = os.get_terminal_size(sys.stdout.fileno())
    if columns < figure_width(stopped=stopped):
        return []

    drawing = figure(stopped=stopped, depth=depth)
    used = sum(max(1, -(-cell_len(line) // columns)) for line in lines)
    # The empty line, the prompt and one row to spare.
    if rows < used + len(drawing) + 3:
        return []

    return ["", *drawing]


def check_switch(checkout: Checkout) -> Finding:
    """Whether the checkout matches the last recorded switch."""
    current = revision(checkout.machine.flake)
    last = last_switch()
    switched = last[1] if last is not None else None
    if switched is None:
        problem = "no switch recorded by forma; run forma switch"
    elif switched != current or current.endswith("-dirty"):
        problem = (
            f"checkout is at {current}, last switch was from {switched}; "
            "run forma switch"
        )
    else:
        problem = None

    return Finding(problem, f"checkout matches the last switch ({current})")


def check_system_revision(checkout: Checkout) -> Finding:
    """Whether the current NixOS system was built from the checkout's commit."""
    head = (
        query("git", "-C", str(checkout.machine.flake), "rev-parse", "HEAD")
        or "unknown"
    )
    # Untracked files do not count, as for Nix's dirtyRev and git describe --dirty.
    dirty = bool(
        query(
            "git",
            "-C",
            str(checkout.machine.flake),
            "status",
            "--porcelain",
            "--untracked-files=no",
        )
    )
    built = query("nixos-version", "--configuration-revision") or ""
    if not built:
        problem = (
            "the current system records no revision; "
            "pass self to forma.lib.mkFlake in flake.nix, then run forma switch"
        )
    elif built != head:
        problem = f"checkout is at {head}, the current system is from {built}; run forma switch"
    elif dirty:
        problem = (
            "the checkout has uncommitted changes; commit them, then run forma switch"
        )
    else:
        problem = None

    if problem and dirty and built != head:
        problem += "; the checkout also has uncommitted changes"

    return Finding(problem, f"the current system is from the checkout ({head})")


def check_booted_kernel(_: Checkout) -> Finding:
    """Whether the booted kernel is the current system's kernel."""
    current = (ROOT / "run/current-system/kernel").resolve()
    booted = (ROOT / "run/booted-system/kernel").resolve()
    problem = (
        f"booted kernel {booted} differs from the current system's {current}; reboot"
        if current != booted
        else None
    )

    return Finding(problem, "the booted kernel is current")


def check_pending(_: Checkout) -> Finding:
    """Whether an interrupted deployment left pending work."""
    pending = pending_work()
    problem = (
        f"interrupted: {' '.join(pending)}; rerun the interrupted command"
        if pending
        else None
    )

    return Finding(problem, "no interrupted work")


def check_kernel(_: Checkout) -> Finding:
    """Whether the running kernel still has its modules installed."""
    kernel = query("uname", "-r")
    missing = kernel and not (ROOT / "usr/lib/modules" / kernel).is_dir()
    problem = f"running {kernel} has no installed modules; reboot" if missing else None

    return Finding(problem, f"running {kernel}")


def check_failed_units(_: Checkout) -> Finding:
    """Whether a system or user unit has failed."""
    failed = [
        *units("--failed"),
        *(f"{unit} (user)" for unit in units("--user", "--failed")),
    ]
    problem = f"failed units: {' '.join(failed)}" if failed else None

    return Finding(problem, "no failed units")


def check_idle_units(_: Checkout) -> Finding:
    """Whether an enabled home unit has never started."""
    idle = idle_home_units()
    problem = (
        f"enabled but never started: {' '.join(idle)}; start them or log in again"
        if idle
        else None
    )

    return Finding(problem, "every enabled home unit has started")


def check_lock(_: Checkout) -> Finding:
    """Whether the session lock holds now and at the next start of the session."""
    if not (ROOT / "etc/nix-config/session-start").exists():
        return Finding(None, "the session lock is off")

    # Only the session that tty1 starts has the lock.
    getty = ROOT / "etc/systemd/system/getty@tty1.service.d/overrides.conf"
    name = pwd.getpwuid(os.getuid()).pw_name
    if getty.exists() and f"User={name}" not in getty.read_text().splitlines():
        return Finding(None, "the session lock is for another account")

    skip = Path.home() / ".local/state/nix-config/session-lock-skip"
    state = (query("passwd", "--status") or "").split()[1:2]
    command = query(
        "systemctl",
        "--user",
        "show",
        "wayland-wm@hyprland.desktop.service",
        "--property=ExecStart",
        "--value",
    )
    problem = None
    if state in (["L"], ["NP"]):
        problem = (
            "the account has no password, so the session starts unlocked; run passwd"
        )
    elif skip.exists():
        problem = f"the next session starts unlocked; remove {skip} to lock it"
    elif command and "--locked-cmd" not in command:
        problem = "this session started unlocked; the next one starts locked"

    return Finding(problem, "the session starts locked")


def check_cifra() -> Finding:
    """Whether Cifra needs a person. Its exit status tells, so Forma knows no state."""
    # The PAM file belongs to all accounts, and the units to one.
    if not (config_home() / "systemd/user/cifra.socket").is_symlink():
        return Finding(None, "the keyring is for another account")

    fine = query("cifra", "status") is not None

    return Finding(
        None if fine else "Cifra does not run or needs a person; run cifra status",
        "Cifra serves the secrets",
    )


def check_keyring(_: Checkout) -> Finding:
    """Whether the declared provider serves the secrets, and its keyring is open.

    Only the state is read, never an item or its label.
    """
    service = ROOT / "etc/pam.d/passwd"
    stack = service.read_text() if service.exists() else ""
    if "cifra" in stack:
        return check_cifra()

    if "pam_gnome_keyring" not in stack:
        return Finding(None, "the keyring is off")

    # The question starts no service, in contrast to one to the name itself.
    owner = query(
        *("busctl", "--user", "call", "org.freedesktop.DBus"),
        *("/org/freedesktop/DBus", "org.freedesktop.DBus"),
        *("GetConnectionUnixProcessID", "s", "org.freedesktop.secrets"),
    )
    if not owner:
        return Finding(None, "no program has asked for a secret")

    program = (query("ps", "-o", "comm=", "-p", owner.split()[-1]) or "").strip()
    locked = query(
        *("busctl", "--user", "get-property", "org.freedesktop.secrets"),
        "/org/freedesktop/secrets/collection/login",
        *("org.freedesktop.Secret.Collection", "Locked"),
    )
    problem = None
    # NixOS wraps the program, so its name starts with a dot there.
    if not program.lstrip(".").startswith("gnome-keyring"):
        problem = (
            f"{program or 'another program'} serves the secrets; "
            "stop it or set services.gnomeKeyring.enable = false"
        )
    elif not locked:
        problem = "no login keyring exists; the next unlock of the session creates it"
    elif locked.split() == ["b", "true"]:
        problem = (
            "the login keyring is locked; unlock the session, "
            "or give the keyring the login password"
        )

    return Finding(problem, "the login keyring is open")


def check_noctalia(checkout: Checkout) -> Finding:
    """Whether Noctalia's GUI preferences drifted from the reviewed snapshot."""
    managed, uncaptured = noctalia_drift(checkout)
    fine = (
        "GUI preferences match the declaration"
        if managed
        else "Noctalia preferences are unmanaged"
    )

    return Finding(uncaptured, fine)


def check_backups(_: Checkout) -> Finding:
    """Whether backup files sit beside files that the home generation manages."""
    leftovers = backup_leftovers()
    problem = (
        f"backups beside managed files: {' '.join(leftovers)}" if leftovers else None
    )

    return Finding(problem, "no backups beside managed files")


def check_development(_: Checkout) -> Finding:
    """Whether each home file that links to a local path finds its source."""
    links = development_links()
    missing = [
        f"{managed} -> {source}"
        for managed, source in links
        if not Path(source).exists()
    ]
    problem = f"missing development sources: {' '.join(missing)}" if missing else None
    fine = (
        f"{len(links)} home files link to local paths"
        if links
        else "no development links"
    )

    return Finding(problem, fine)


def check_packages(checkout: Checkout) -> Finding:
    """Whether two managers install one declared package."""
    try:
        rows = checkout.manifest("packages")
    except Unread as error:
        return Finding(str(error), "")

    found = duplicates(rows, State.probe())
    # A home row shares its name with a declared row and has no native name.
    natives = {row["name"]: row["native"] for row in rows if row["kind"] != "home"}
    advice = [f"{name} ({removal(natives[name] or name)})" for name, _ in sorted(found)]
    problem = (
        f"installed by two managers: {'; '.join(advice)}; see forma packages"
        if advice
        else None
    )

    return Finding(problem, "no package has two managers")


def check_aur(checkout: Checkout) -> Finding:
    """Whether each declared AUR package has a lock entry and its locked version."""
    try:
        rows = checkout.manifest("aur")
    except Unread as error:
        return Finding(str(error), "")

    try:
        lock = read_lock(lock_path(checkout.machine))
    except Refusal as error:
        return Finding(str(error), "")

    declared = {
        row["native"] or row["name"]: row["hold"]
        for row in rows
        if row["manager"] == "aur"
    }
    unlocked = sorted(set(declared) - set(lock))
    drifted = sorted(
        f"{name} {installed} (locked {lock[name]['version']})"
        for name, held in declared.items()
        if name in lock and not held
        for installed in [installed_version(name)]
        if installed is not None and installed != lock[name]["version"]
    )
    problems = (
        [f"no aur.lock entry for {' '.join(unlocked)}; run forma upgrade aur"]
        if unlocked
        else []
    ) + (
        [f"not the locked version: {'; '.join(drifted)}; run forma upgrade system"]
        if drifted
        else []
    )

    return Finding("; ".join(problems) or None, "AUR packages match aur.lock")


def installed_version(name: str) -> str | None:
    """The installed version of a pacman package, or None."""
    output = query("pacman", "-Q", name)

    return output.split()[1] if output else None


def check_patched(checkout: Checkout) -> Finding:
    """Whether each patched package of the checkout is installed and still fits its repository."""
    try:
        patched = cast(list[dict[str, str]], checkout.value("patched", "patched"))
    except Unread as error:
        return Finding(str(error), "")

    problems: list[str] = []
    for package in patched:
        name, version = package["name"], package["version"]
        installed = query("pacman", "-Q", name)
        marker = ROOT / "usr/share" / name / "nix-config-source"
        source = marker.read_text().strip() if marker.is_file() else None
        if installed != f"{name} {version}" or source != package["marker"]:
            problems.append(
                f"{name} is not the declared build {version}; run forma upgrade system"
            )
            continue

        # The patched build follows one repository release, such as 5.6.0-2 for 5.6.0-2.1.
        follows = version.rpartition(".")[0]
        # -dd leaves out the dependencies that a sync of `name` would add.
        repository = query("pacman", "-Sddp", "--print-format", "%v", name) or follows
        order = vercmp(repository, follows)
        if order > 0:
            problems.append(
                f"{name}: the repository has {repository}, the patch follows {follows}; "
                f"adopt a Forma that follows {repository}, "
                f"or set {package['option']} = false"
            )
        elif order < 0:
            # An archive date can lag the release that the build follows.
            problems.append(
                f"{name}: the repository has the older {repository}, "
                f"the patch follows {follows}; "
                f"run forma upgrade system later, when the repository has {follows}"
            )

    return Finding(
        "; ".join(problems) or None,
        "patched packages match the declaration"
        if patched
        else "no patched package is declared",
    )


def check_guest(_: Checkout) -> Finding:
    """Whether the report of a WinBoat guest names a problem."""
    if guest.installed() is None:
        return Finding(None, "WinBoat is not installed")

    try:
        report = guest.read_report()
    except guest.Refused as error:
        return Finding(f"refused the report {guest.report_path()}: {error}", "")

    if report is None:
        return Finding(None, "no WinBoat guest left a report")

    return Finding(
        f"{'; '.join(report.problems + report.notes)}; "
        "read C:\\OEM\\nix-config\\result.json in the WinBoat guest"
        if report.problems
        else None,
        "; ".join(
            [
                f"the WinBoat guest report of {report.written} names no problem",
                *report.notes,
            ]
        ),
    )


def check_mirrors(checkout: Checkout) -> Finding:
    """Whether each declared mirror answers and synced within a day."""
    try:
        mirrors = cast(list[str], checkout.value("mirrors", "mirrors"))
    except Unread as error:
        return Finding(str(error), "")

    if not mirrors:
        return Finding(None, "no mirror is declared")

    roots = [mirror.split("$repo", 1)[0].rstrip("/") for mirror in mirrors]
    with ThreadPoolExecutor(max_workers=len(roots)) as pool:
        problems = [
            f"{root} ({problem})"
            for root, problem in zip(
                roots, pool.map(mirror_problem, roots), strict=True
            )
            if problem is not None
        ]

    advice = "replace it" if len(problems) == 1 else "replace them"

    return Finding(
        f"{'; '.join(problems)}; {advice} in arch.mirrors" if problems else None,
        "each declared mirror answers and synced within a day",
    )


def mirror_problem(root: str) -> str | None:
    """Why the mirror at ROOT fails or is stale, from its lastsync file."""
    try:
        with urlopen(f"{root}/lastsync", timeout=MIRROR_TIMEOUT) as response:
            body = cast("bytes", response.read(64)).decode().strip()
    except HTTPError as error:
        return str(error)
    except URLError as error:
        return str(error.reason)
    except (OSError, ValueError) as error:
        return str(error) or type(error).__name__

    try:
        synced = int(body)
    except ValueError:
        return f"lastsync is not a Unix time: {body[:20]!r}"

    age = int(time.time()) - synced
    if age <= MIRROR_MAX_AGE:
        return None

    hours = age // 3600

    return (
        f"last synced {hours // 24} days ago"
        if hours >= 48
        else f"last synced {hours} hours ago"
    )


def removal(native: str) -> str:
    """The command that removes the native copy, or the packages that need it."""
    # pacman translates its labels unless LC_ALL=C.
    info = query("env", "LC_ALL=C", "pacman", "-Qi", native) or ""
    required: list[str] = []
    for line in info.splitlines():
        if line.startswith("Required By"):
            required = line.split(":", 1)[1].split()

    if not required or required == ["None"]:
        return f"pacman -Rns {native}"

    return f"{native} is required by {' '.join(required)}"


def units(*selection: str) -> list[str]:
    """Unit names that `systemctl SELECTION` lists."""
    listing: object = json.loads(
        query("systemctl", *selection, "--output=json") or "[]"
    )
    entries = cast("list[object]", listing) if isinstance(listing, list) else []

    return [
        str(cast("dict[str, object]", entry).get("unit"))
        for entry in entries
        if isinstance(entry, dict)
    ]


def idle_home_units() -> list[str]:
    """Units that the home generation enables under an active target but that
    never started, as when activation adds them to a running session."""
    wanted = wanted_home_units()
    if not wanted:
        return []

    shown = query(
        "systemctl",
        "--user",
        "show",
        "--property=Id,ActiveState,InactiveExitTimestampMonotonic",
        *wanted,
    )
    idle: list[str] = []
    for block in (shown or "").split("\n\n"):
        fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        running = fields.get("ActiveState") in ("active", "activating", "reloading")
        if not running and fields.get("InactiveExitTimestampMonotonic") == "0":
            idle.append(fields.get("Id", "?"))

    return idle


def wanted_home_units() -> list[str]:
    """Store-linked units in the .wants directories of active user targets."""
    wanted: list[str] = []
    for wants in sorted((config_home() / "systemd/user").glob("*.target.wants")):
        target = wants.name.removesuffix(".wants")
        if query("systemctl", "--user", "is-active", target) != "active":
            continue

        wanted += sorted(
            unit.name
            for unit in wants.iterdir()
            if unit.is_symlink() and os.readlink(unit).startswith("/nix/store/")
        )

    return wanted


def noctalia_drift(checkout: Checkout) -> tuple[bool, str | None]:
    """Whether preferences are managed and which GUI changes need review."""
    if shutil.which("noctalia-config") is None:
        projected = config_home() / "noctalia/config.toml"
        if projected.is_symlink() and str(projected.resolve()).startswith(
            "/nix/store/"
        ):
            return True, "noctalia-config is not installed; run forma switch"

        return False, None

    machine = checkout.machine
    # Only the checks of Arch read the other values, so noctalia-config
    # evaluates its own on NixOS.
    try:
        selection = None if on_nixos() else checkout.selection("noctalia")
    except Unread as error:
        return True, str(error)

    result = subprocess.run(
        [
            "noctalia-config",
            "capture",
            "--check",
            "--repo",
            str(machine.flake),
            *(["--selection", json.dumps(selection)] if selection else []),
            *machine.overrides,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode in (0, NOCTALIA_DISABLED):
        return result.returncode == 0, None

    if result.returncode == NOCTALIA_UNCAPTURED:
        # noctalia-config names the changed sections and the command to run.
        return True, result.stdout.strip()

    return True, "could not compare; run forma noctalia capture --dry-run"


def development_links() -> list[tuple[str, str]]:
    """Home files of the active generation that resolve outside the store."""
    current = current_generation()
    if current is None:
        return []

    files = link(current) / "home-files"
    found: list[tuple[str, str]] = []
    for directory, subdirectories, names in os.walk(files):
        for name in [*names, *subdirectories]:
            path = Path(directory, name)
            source = os.path.realpath(path)
            if path.is_symlink() and not source.startswith("/nix/store/"):
                found.append((f"~/{path.relative_to(files)}", source))

    return sorted(found)


def backup_leftovers() -> list[str]:
    """Backup paths in the home beside files that the active generation manages."""
    current = current_generation()
    if current is None:
        return []

    files = link(current) / "home-files"
    found: list[str] = []
    for directory, subdirectories, names in os.walk(files):
        for name in [*names, *subdirectories]:
            managed = Path(directory, name).relative_to(files)
            for suffix in BACKUP_SUFFIXES:
                if (Path.home() / f"{managed}{suffix}").exists():
                    found.append(f"~/{managed}{suffix}")

    return sorted(found)

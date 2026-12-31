"""Command line of forma: parse global options and dispatch one command."""

from __future__ import annotations

import os
import re
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

from host_engine.output import Style, decorated, styled

from .aur import ReviewStopped, upgrade_aur
from .checkhealth import checkhealth
from .common import Refusal, Usage, config_home, on_nixos, revision
from .deploy import deploy, forget
from .generations import list_generations, rollback
from .highlight import fail, hints, name_commands
from .install import Installer
from .machine import Machine, find_flake, record_switch
from .packages import packages
from .rules import ArchiveError
from .status import changes, status
from .upgrade import upgrade_self, upgrade_system

# Packaging substitutes the VERSION file.
VERSION = "@version@"

USAGE = """\
usage: forma [--dir PATH] [--override-input INPUT REF]... [--verbose] <command> [arguments]

Setup
  install [OPTIONS]        write configuration.nix for this machine, then plan and upgrade system
                           --user NAME --hostname NAME --role minimal|workstation|runner
                           --runner-config FILE (repeat for each runner instance)
                           --timezone ZONE --locale LOCALE --yes --force --checkout-only
                           --yes also locks each AUR package at the AUR head without a review
                           --snapshot DATE locks the Arch Linux Archive date (default: the newest day before today)
                           --checkout-only creates the machine checkout without planning or deploying
                           --forma-input REF sets the Forma input of a new machine flake (default: main)
  install --repo URL [--yes]
                           clone the machine repository, refresh its Forma input, then plan and upgrade system

Deployment
  plan                     show what switch would change; changes nothing
  switch                   make Arch match the policy, then activate the home generation
  upgrade system           review AUR changes, move arch.snapshot to the newest archived day, then switch and upgrade packages
                           without a terminal, AUR changes wait for forma upgrade aur
  upgrade self [--yes]     lock the newest commit of the checkout's Forma input, plan, then switch
  upgrade aur [--yes]      review each AUR change, then move aur.lock to the accepted heads; installs nothing
                           --yes accepts each change without a question
  uninstall                stop managing this Arch machine; withdraw what Forma manages
  forget KIND:NAME         leave one drifted record unmanaged; changes no file

Inspection
  status                   checkout, last switch, home generation, pending work
  checkhealth              report problems that need attention; changes nothing
  packages [--json]        list declared, unmanaged and duplicate packages; changes nothing
                           --json prints the report as one JSON object
  changes [--since TIME]   package changes since the last update (or TIME)
  generations              list system generations
  rollback [GENERATION]    switch to an earlier system generation with its home

Source
  check                    run every flake check
  build                    build the deployment without activating

Features
  ai prepare [build|model] prepare the pinned llama.cpp build and models
  hotspot prepare          create the declared hotspot connection
  noctalia ACTION [ARGS]   ACTION: capture, deploy

The checkout is --dir, else $FORMA_DIR, else ~/.config/forma.
--override-input reaches every Nix evaluation, for example to try a local
Forma checkout: forma --override-input forma path:$HOME/codebase/forma switch
"""

PREPARE_MODES = {
    "": [],
    "build": ["--", "--build-only"],
    "model": ["--", "--model-only"],
}
NOCTALIA_ACTIONS = ("capture", "deploy")


# A section of USAGE, or the name of a command at the start of its lines.
USAGE_NAME = re.compile(
    r"^(?:(?P<section>[A-Z][a-z]+)$|  (?P<command>[a-z]+(?: [a-z]+)*))", re.M
)


def print_usage(stream: TextIO) -> None:
    """Print USAGE with its sections and commands styled."""

    def name(match: re.Match[str]) -> str:
        if match["section"]:
            return styled(match["section"], Style.HEADING, color=decorated(stream))

        return "  " + styled(match["command"], Style.COMMAND, color=decorated(stream))

    print(hints(USAGE_NAME.sub(name, USAGE), stream), end="", file=stream)


class HelpRequested(Exception):
    """--help: print usage on stdout and exit 0."""


@dataclass
class Options:
    """Global options, which precede the command."""

    flake: str | None = field(
        default_factory=lambda: os.environ.get("FORMA_DIR") or None
    )
    verbose: bool = False
    version: bool = False
    overrides: list[str] = field(default_factory=list[str])


def parse_options(argv: list[str]) -> Options:
    """Consume the global options at the front of `argv`."""
    options = Options()
    while argv and argv[0].startswith("-"):
        option = argv.pop(0)
        if option == "--dir":
            if not argv:
                raise Usage

            options.flake = argv.pop(0)
        elif option == "--override-input":
            if len(argv) < 2:
                raise Usage

            options.overrides += [option, argv.pop(0), argv.pop(0)]
        elif option == "--verbose":
            options.verbose = True
        elif option in ("--help", "-h"):
            raise HelpRequested
        elif option == "--version":
            options.version = True
        else:
            raise Usage

    return options


def run(argv: list[str]) -> int:
    """Run the command line `argv`; return the exit status."""
    try:
        options = parse_options(argv)
    except HelpRequested:
        print_usage(sys.stdout)
        return 0

    flake = find_flake(options.flake)
    if options.version:
        version = styled(f"forma {VERSION}", Style.HEADING, color=decorated(sys.stdout))
        print(f"{version} ({revision(flake or Path('.'))})")

        return 0

    if not argv:
        raise Usage

    command, args = argv[0], argv[1:]
    if command == "install":
        if on_nixos():
            raise Refusal("install is not supported on NixOS")

        machine = Machine(
            flake or config_home() / "forma", options.verbose, options.overrides
        )

        return Installer(machine, args).run()

    if flake is None or not (flake / "flake.nix").is_file():
        raise Refusal("no checkout found; pass --dir PATH or set FORMA_DIR")

    machine = Machine(flake, options.verbose, options.overrides)
    handler = COMMANDS.get(command)
    if handler is None:
        raise Usage

    return handler(machine, args)


def no_arguments(
    action: Callable[[Machine], int],
) -> Callable[[Machine, list[str]], int]:
    """A command that takes no arguments."""

    def handler(machine: Machine, args: list[str]) -> int:
        if args:
            raise Usage

        return action(machine)

    return handler


def packages_command(machine: Machine, args: list[str]) -> int:
    """packages [--json]."""
    if args not in ([], ["--json"]):
        raise Usage

    return packages(machine, as_json=bool(args))


def deployment(mode: str) -> Callable[[Machine, list[str]], int]:
    """plan, switch, uninstall, or the update mode of upgrade system."""
    return no_arguments(lambda machine: deploy(machine, mode))


def check(machine: Machine) -> int:
    """Run every flake check of the checkout."""
    machine.nix("flake", "check", str(machine.flake))


def build(machine: Machine) -> int:
    """Build the deployment without activating it."""
    result, artifact = machine.build_deployment()
    if result:
        return result

    if not artifact:
        raise Refusal("build returned no deployment path")

    print(
        f"{styled('Built deployment', Style.GOOD, color=decorated(sys.stdout))}\n{artifact}"
    )

    return 0


def changes_command(_: Machine, args: list[str]) -> int:
    """changes [--since TIME]."""
    if args and (len(args) != 2 or args[0] != "--since"):
        raise Usage

    return changes(args[1] if args else None)


def rollback_command(_: Machine, args: list[str]) -> int:
    """rollback [GENERATION]."""
    if len(args) > 1:
        raise Usage

    return rollback(args[0] if args else None)


def ai_command(machine: Machine, args: list[str]) -> int:
    """ai prepare [build|model]: prepare the pinned llama.cpp build and models."""
    if args[:1] != ["prepare"] or len(args) > 2:
        raise Usage

    mode = args[1] if len(args) == 2 else ""
    if mode not in PREPARE_MODES:
        raise Usage

    machine.nix_root(
        "NO_COLOR,COLORTERM",
        "run",
        machine.target("llama-prepare"),
        *PREPARE_MODES[mode],
    )


def hotspot_command(machine: Machine, args: list[str]) -> int:
    """hotspot prepare: create the declared hotspot connection."""
    if args != ["prepare"]:
        raise Usage

    machine.nix_root("NO_COLOR,COLORTERM", "run", machine.target("hotspot-prepare"))


def noctalia_command(machine: Machine, args: list[str]) -> int:
    """noctalia capture|deploy [ARGS]: the reviewed Noctalia snapshot."""
    if not args or args[0] not in NOCTALIA_ACTIONS:
        raise Usage

    # Preference evaluation and the home build use the same input overrides.
    repo = [] if "--repo" in args else ["--repo", str(machine.flake)]
    verbose = ["--verbose"] if machine.verbose else []
    command = [*args, *repo, *machine.overrides, *verbose]
    app = [machine.target("noctalia-config"), "--"]
    if args[0] != "deploy" or not on_nixos():
        machine.nix("run", *app, *command)

    # On NixOS, deploy switches the system: record the switch as `forma
    # switch` does, from the tool's report, whatever the tool's status.
    with tempfile.TemporaryDirectory(prefix="forma-noctalia-") as directory:
        report = Path(directory) / "switched"
        status = machine.nix_child(
            "run", *app, command[0], "--switch-report", str(report), *command[1:]
        )
        switched = report.read_text().strip() if report.is_file() else ""

    if switched:
        built = (
            Path(args[args.index("--repo") + 1]) if "--repo" in args else machine.flake
        )
        record_switch(revision(built), switched)

    return status


def forget_command(machine: Machine, args: list[str]) -> int:
    """forget KIND:NAME: drop one receipt record."""
    if len(args) != 1:
        raise Usage

    return forget(machine, args[0])


def upgrade_command(machine: Machine, args: list[str]) -> int:
    """upgrade system | upgrade self [--yes] | upgrade aur [--yes]."""
    if args == ["system"]:
        return upgrade_system(machine)

    if args in (["aur"], ["aur", "--yes"]):
        if on_nixos():
            raise Refusal("upgrade aur is not supported on NixOS")

        return 1 if upgrade_aur(machine, yes=args == ["aur", "--yes"]).failed else 0

    if args[:1] == ["self"]:
        return upgrade_self(machine, args[1:])

    raise Usage


def arch_only(
    name: str, handler: Callable[[Machine, list[str]], int]
) -> Callable[[Machine, list[str]], int]:
    """A command that needs Arch state: it refuses on a NixOS machine."""

    def guarded(machine: Machine, args: list[str]) -> int:
        if on_nixos():
            raise Refusal(f"{name} is not supported on NixOS")

        return handler(machine, args)

    return guarded


COMMANDS: dict[str, Callable[[Machine, list[str]], int]] = {
    "plan": deployment("plan"),
    "switch": deployment("switch"),
    "uninstall": arch_only("uninstall", deployment("uninstall")),
    "upgrade": upgrade_command,
    "forget": arch_only("forget", forget_command),
    "check": no_arguments(check),
    "build": no_arguments(build),
    "status": no_arguments(status),
    "checkhealth": no_arguments(checkhealth),
    "packages": packages_command,
    "changes": arch_only("changes", changes_command),
    "generations": no_arguments(lambda _: list_generations()),
    "rollback": rollback_command,
    "ai": arch_only("ai", ai_command),
    "hotspot": arch_only("hotspot", hotspot_command),
    "noctalia": noctalia_command,
}
# The commands whose second word names the action.
GROUPS = ("upgrade", "ai", "hotspot", "noctalia")
# `run` handles install apart from COMMANDS, because it needs no checkout.
name_commands((*COMMANDS, "install"), GROUPS)


def main() -> int:
    """Console entry point: map errors to exit statuses."""
    try:
        return run(sys.argv[1:])
    except Usage:
        print_usage(sys.stderr)
        return 2
    except (Refusal, ArchiveError) as error:
        fail(str(error))
        return 2
    except FileNotFoundError as error:
        fail(f"command not found: {error.filename}")
        return 127
    except (ReviewStopped, KeyboardInterrupt):
        return 130

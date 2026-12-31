"""arch-switch: converge Arch-native policy, then leave Home Manager to its stage.

Package operations and AUR builds run here because makepkg must run as the
login user; the privileged adapters own every file, unit and runtime change. package.nix
supplies every path and declared value as one JSON config; tests supply an
isolated filesystem and fake native commands the same way.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import sys
from collections.abc import Generator
from pathlib import Path
from typing import NoReturn, cast

from nix_adapter import Progress
from nix_adapter.cli import OPTIONAL_NOT_READY
from nix_adapter.plan import styled

# nacre owns the module; the package keeps the layout of the repository.
sys.path.append(str(Path(__file__).resolve().parents[2] / "lib/cli/nacre/nacre"))
sys.path.append(str(Path(__file__).resolve().parent))

from orchestration.config import Config, Group
from orchestration.patched import PatchedBuilds
from orchestration.terminal import Failure

USAGE = (
    "usage: arch-switch [--plan | --update | --uninstall | --forget RECORD] [--verbose]"
)
# Record kinds of the core adapter (core/receipts.py); the others are system's.
CORE_KINDS = (
    "file",
    "repository",
    "group",
    "capability",
    "sysctl",
    "module",
    "extension",
    "account",
    "system-group",
    "package",
    "dependency",
    "patchedpackage",
    "aurbuild",
    "unit",
    "grub-password",
)


class Switch(PatchedBuilds):
    """One arch-switch run: its modes and the order of their steps."""

    def optional_preflight(self, name: str, label: str, reason: str) -> bool:
        """Preflight an optional module; return whether it is ready.

        Report a skip when its preparation never completed; raise `Failure`
        on any other failure.
        """
        status = self.adapter(name, "preflight")
        if status == OPTIONAL_NOT_READY:
            self.skip(label, reason)
            return False

        if status != 0:
            raise Failure("", status)

        return True

    def optional_converge(self, name: str, description: str) -> None:
        """Converge a module that preflight found ready.

        Raise `Failure` if it became not ready since preflight, or if it fails.
        """
        status = self.adapter(name, "converge")
        if status == OPTIONAL_NOT_READY:
            raise Failure(f"{description} changed after preflight; deployment stopped")

        if status != 0:
            raise Failure("", status)

    def groups_preflight(self) -> dict[str, bool]:
        """Preflight each group; return whether each is declared and prepared.

        An undeclared group is checked too: its withdrawal can meet a conflict.
        """
        ready: dict[str, bool] = {}
        for group in self.config["groups"]:
            name = group["name"]
            ready[name] = (
                self.optional_preflight(name, name, group["notReady"])
                and group["declared"]
            )

        return ready

    def active_groups(self, ready: dict[str, bool]) -> list[Group]:
        """The groups that have work: all but a declared one that is not prepared."""
        return [
            group
            for group in self.config["groups"]
            if ready[group["name"]] or not group["declared"]
        ]

    def extensions_preflight(self, ready: dict[str, bool]) -> list[str]:
        """Preflight each extension whose requirements are ready; return the ready ones."""
        prepared: list[str] = []
        for extension in self.config["extensions"]:
            missing = [name for name in extension["requires"] if not ready[name]]
            if missing:
                self.skip(extension["label"], f"{', '.join(missing)} is not ready")
            elif self.optional_preflight(
                extension["name"], extension["label"], extension["notReady"]
            ):
                prepared.append(extension["name"])

        return prepared

    @contextlib.contextmanager
    def lock(self) -> Generator[None]:
        """Serialize deployments in the login user's runtime directory.

        The lock file is never removed, so its inode stays the same.
        """
        uid = self.native("id", "-u", capture=True).stdout.strip()
        runtime = self.root / "run/user" / uid
        if not runtime.is_dir() or runtime.is_symlink():
            raise Failure("login runtime directory is unavailable")

        with open(runtime / "nacre-arch.lock", "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Failure(
                    "another arch-switch is running", os.EX_TEMPFAIL
                ) from None

            yield

    def validate_host(self) -> None:
        """Raise `Failure` unless this is Arch and the expected login user runs it."""
        if not (self.root / "etc/arch-release").exists():
            raise Failure("arch-switch only supports Arch Linux")

        if self.native("id", "-u", capture=True).stdout.strip() == "0":
            raise Failure("run arch-switch as the login user, not root")

        user = self.native("id", "--user", "--name", capture=True).stdout.strip()
        expected = self.config["expectedUser"]
        if user != expected:
            raise Failure(f"arch-switch must run as {expected}, not {user}")

        groups = self.native("id", "-nG", user, capture=True).stdout.split()
        if "wheel" not in groups:
            raise Failure(
                "deployment user is not in required administrator group: wheel"
            )

        # The adapters check their own commands; these are the orchestration's.
        commands = ["id", "sudo", "pacman", "pacman-conf", "systemctl"]
        if self.config["aur"]:
            commands += ["git", "makepkg"]

        for command in commands:
            if not os.access(self.bin / command, os.X_OK):
                raise Failure(f"required command is missing: {self.bin / command}")

    def user_service_enabled(self, service: str) -> bool:
        """Whether user unit `service` is enabled."""
        return (
            self.native(
                "systemctl", "--user", "is-enabled", "--quiet", service, check=False
            ).returncode
            == 0
        )

    def plan(self) -> None:
        """Print what a deployment would change; change nothing."""
        with self.progress.task("Plan Arch changes", total=1) as task:
            self.plan_packages()
            if (self.bin / "checkupdates").exists():
                result = self.native("checkupdates", capture=True, check=False)
                upgrades = (
                    len(result.stdout.splitlines()) if result.returncode == 0 else 0
                )
                if upgrades:
                    self.plan_line(
                        "~",
                        f"{upgrades} repository package upgrades available (installed by nacre upgrade system)",
                    )

            if self.kernel_replaced():
                self.plan_line(
                    "!",
                    f"kernel modules do not match running kernel {self.kernel}; reboot first",
                )

            self.require("core", "plan")
            self.require("system", "plan")
            ready = self.groups_preflight()
            for group in self.active_groups(ready):
                self.require(group["name"], "plan")

            for name in self.extensions_preflight(ready):
                self.require(name, "plan")

            for service in self.config["userServices"]:
                if not self.user_service_enabled(service):
                    self.plan_line("~", f"enable user service {service}")

            task.update(1)

    def forget(self, record: str) -> None:
        """Drop one receipt record; the native state stays.

        Core owns its CORE_KINDS records, a group the records with its name in
        front, and the system adapter the others.
        """
        kind = record.partition(":")[0]
        groups = {group["name"] for group in self.config["groups"]}
        name = "core" if kind in CORE_KINDS else kind if kind in groups else "system"
        packaged = Path(self.config["adapters"][name]["manifest"])
        manifest = json.loads(packaged.read_text())
        manifest["forget"] = record
        request = self.work / f"{name}-forget.json"
        request.write_text(json.dumps(manifest))
        self.native("sudo", "-v")
        status = self.adapter(name, "forget", str(request))
        if status != 0:
            raise Failure("", status)

    def uninstall(self) -> None:
        """Withdraw the managed Arch state: optional services, drop-ins, then core."""
        with self.progress.task("Uninstall managed Arch state", total=1) as task:
            self.native("sudo", "-v")
            # Every record is checked before any change, so drift stops uninstall first.
            self.require("core", "purgecheck")
            self.require("system", "purgecheck")
            for group in self.config["groups"]:
                self.require(group["name"], "purgecheck")

            # Uninstall is explicit: readiness cannot skip an opted-in hook.
            for extension in self.config["extensions"]:
                if extension["purge"]:
                    self.require(extension["name"], "purge")

            # Removed extensions run their recorded purge phase, before built-ins.
            self.require("core", "extensions")
            # Groups first, then system drop-ins; core removes pending state.
            for group in self.config["groups"]:
                self.require(group["name"], "purge")

            self.require("system", "purge")
            self.require("core", "purge")
            task.update(1)

    def deploy(self, update: bool) -> None:
        """Converge the host in steps; with --update, upgrade packages too.

        Read-only checks precede every change: host and package validation,
        then the preflight of every adapter. Only then do packages, core
        files, optional modules and runtime state converge, in that order.
        """
        total = 6 if update else 5
        steps = iter(range(1, total + 1))

        def step(label: str) -> contextlib.AbstractContextManager[object]:
            return self.progress.task(f"{next(steps)}/{total} {label}")

        # The refresh holds the timestamp of the first prompt for every step.
        try:
            with step("Validate Arch host, packages, and kernel"):
                self.validate_packages(update)

            # Read-only ownership preflight precedes package and configuration writes.
            with step("Preflight core and optional modules"):
                self.require("core", "preflight")
                self.require("system", "preflight")
                ready = self.groups_preflight()
                extensions = self.extensions_preflight(ready)

            self.validate_sudo()
            # Before packages and core: a withdrawal can need a package that
            # goes away, and core can take over a unit that a group releases.
            # Extensions go first, as in uninstall: they build on the groups.
            self.require("core", "withdrawextensions")
            for group in self.active_groups(ready):
                self.require(group["name"], "withdraw")

            if update:
                with step("Resolve and update native packages"):
                    self.update_packages()
            else:
                self.require("core", "repositories")

            with step("Converge core files and services"):
                self.require("system", "converge")
                self.require("core", "converge")

            with step("Converge optional modules"):
                self.converge_optional(ready, extensions)

            with step("Finish runtime convergence"):
                self.require("core", "finish")
                self.converge_user_services()
        finally:
            self.refresh.stop()

    def update_packages(self) -> None:
        """Refresh, resolve and upgrade the repository and AUR packages."""
        c = self.config
        # Declared repositories first, then one refresh, so resolution and the
        # upgrade both see the databases the transaction uses.
        self.require_multilib()
        self.require("core", "repositories")
        # A locked date can move: refresh fully, and allow downgrades to it.
        locked = self.config["snapshot"] is not None
        upgrade = ["--sysupgrade", "--sysupgrade"] if locked else ["--sysupgrade"]
        self.refresh_databases(locked)
        self.resolve_inventory()
        # Record each declared package before the transaction installs it.
        self.require("core", "packages")
        # Mark the AUR builds, then fetch their commits before any upgrade:
        # a commit that no server has stops the update with nothing changed.
        self.require("core", "aurqueue")
        queue = self.aur_queue()
        sources = {
            base: self.fetch_commit(base, commit) for base, commit in queue.items()
        }
        for base, commit in queue.items():
            self.check_srcinfo(base, commit, sources[base])

        repository = [*c["pacman"], *(f"lizardbyte/{name}" for name in c["lizardbyte"])]
        transaction = [
            "--sync",
            *upgrade,
            "--needed",
            "--noconfirm",
            *self.held_upgrade(repository),
        ]
        if locked:
            self.download(transaction)

        nix = self.nix_version()
        self.root_command("pacman", *transaction)
        # The old daemon cannot load the replaced libraries. Restart it before
        # any stop, because nacre evaluates the checkout after a failure too.
        if self.nix_version() != nix:
            self.root_command("systemctl", "try-restart", "nix-daemon.service")

        self.check_kernel()
        # A host build links against the upgraded libraries: build after it.
        if queue:
            self.build_aur(queue, sources)

        self.require("core", "patchedwithdraw")
        for patched in self.unbuilt_patched():
            self.build_patched(patched)

        self.require("core", "withdrawpackages")

    def converge_optional(self, ready: dict[str, bool], extensions: list[str]) -> None:
        """Converge the optional modules whose preflight found them ready."""
        for group in self.config["groups"]:
            if ready[group["name"]]:
                self.optional_converge(group["name"], f"{group['label']} preparation")

        labels = {e["name"]: e["label"] for e in self.config["extensions"]}
        for name in extensions:
            self.optional_converge(name, labels[name])
            # An extension reports no counts, but each one names its stage.
            self.say(f"{labels[name]} converged.")

    def converge_user_services(self) -> None:
        """Enable the declared user units in the login user's manager."""
        # User units belong to the login user's manager: stay unprivileged.
        actions = 0
        for service in self.config["userServices"]:
            if not self.user_service_enabled(service):
                self.native("systemctl", "--user", "enable", service)
                actions += 1

        count = styled(str(actions), "1", color=self.color and actions > 0)
        line = f"User services converged: 0 files updated, {count} runtime actions."
        self.say(line if actions else self.styled(line, "="))


def parse(args: list[str]) -> tuple[str, bool, str | None]:
    """The mode, verbosity and forget record from arch-switch's own arguments.

    Print usage and exit 0 on `--help`; raise `Failure` (exit 2) on any
    unknown or conflicting argument.
    """
    modes = {"--plan", "--update", "--uninstall", "--forget"}
    if "--help" in args:
        print(USAGE)
        raise SystemExit(0)

    record = None
    if "--forget" in args:
        index = args.index("--forget")
        if index + 1 >= len(args) or args[index + 1].startswith("--"):
            raise Failure(USAGE, 2)

        record = args[index + 1]
        args = args[: index + 1] + args[index + 2 :]

    if any(arg not in modes | {"--verbose"} for arg in args):
        raise Failure(USAGE, 2)

    chosen = [arg for arg in args if arg in modes]
    if len(chosen) > 1:
        raise Failure(USAGE, 2)

    mode = chosen[0].removeprefix("--") if chosen else "deploy"

    return mode, "--verbose" in args, record


def check_lock_entries(config: Config) -> None:
    """Stop when a hand-edited aur.lock entry lacks a field or has a wrong type."""
    for name, entry in config["aurLock"].items():
        fields = cast(dict[str, object], entry)
        if not (
            all(
                isinstance(fields.get(key), str)
                for key in ("base", "commit", "version")
            )
            and re.fullmatch(r"[0-9a-f]{40}", str(fields["commit"]))
            and isinstance(fields.get("maintainer"), (str, type(None)))
        ):
            raise Failure(
                f"the aur.lock entry of {name} is malformed; restore it from Git "
                "or remove it and run nacre upgrade aur"
            )


def run_mode(switch: Switch, mode: str, record: str | None) -> None:
    """Run one arch-switch mode; the changing modes hold the deployment lock."""
    if mode in ("plan", "deploy", "update"):
        check_lock_entries(switch.config)

    if mode == "plan":
        switch.plan()
    else:
        with switch.lock():
            if mode == "uninstall":
                switch.uninstall()
            elif mode == "forget" and record is not None:
                switch.forget(record)
            else:
                switch.deploy(update=mode == "update")


def main(argv: list[str]) -> int:
    """Run arch-switch with the packaged `--config FILE` and the operator's
    arguments; return its exit status."""
    if argv[:1] != ["--config"] or len(argv) < 2:
        print("arch-switch must be started through its package", file=sys.stderr)
        return 2

    config: Config = json.loads(Path(argv[1]).read_text())
    try:
        mode, verbose, record = parse(argv[2:])
    except Failure as failure:
        print(str(failure), file=sys.stderr)
        return failure.code

    with Progress("arch", verbose=verbose) as progress:
        switch = Switch(config, verbose, progress)
        try:
            switch.validate_host()
            run_mode(switch, mode, record)

            return 0
        except Failure as failure:
            if str(failure):
                switch.say(switch.styled(str(failure), "!"), error=True)

            return failure.code
        except KeyboardInterrupt:
            return 130
        finally:
            for path in switch.work.glob("*"):
                path.unlink()

            switch.work.rmdir()


def entry() -> NoReturn:
    """Console entry point."""
    raise SystemExit(main(sys.argv[1:]))


if __name__ == "__main__":
    entry()

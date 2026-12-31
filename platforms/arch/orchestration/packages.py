"""The repository packages: inventory, checks, database refresh and downloads."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .config import Patched
from .terminal import Failure, Runner

# `forma switch` offers `forma upgrade system` on this status (lib/cli upgrade.py).
MISSING_PACKAGES = 3
# The archive-alone download runs after a mirror failure, and the runs of a
# database refresh from the archive. A stall of the archive ends every
# transfer in flight; each download run resumes from the cache.
ARCHIVE_DOWNLOADS = 3


class Packages(Runner):
    """The steps for repository packages."""

    def kernel_replaced(self) -> bool:
        """Whether the running kernel has no installed modules, so it needs a reboot."""
        return not (self.root / "usr/lib/modules" / self.kernel).is_dir()

    def check_kernel(self) -> None:
        """Raise `Failure` (`os.EX_TEMPFAIL`) if the running kernel has no installed modules."""
        if self.kernel_replaced():
            raise Failure(
                f"kernel modules do not match running kernel {self.kernel}; "
                "reboot, then rerun the deployment",
                os.EX_TEMPFAIL,
            )

    def installed(self) -> set[str]:
        """Names of every installed pacman package."""
        # One query for every installed name, instead of one per package.
        return set(
            self.native("pacman", "--query", "--quiet", capture=True).stdout.split()
        )

    def nix_version(self) -> str:
        """The installed `nix` package and its version, or nothing without it."""
        return self.native(
            "pacman", "--query", "nix", capture=True, check=False
        ).stdout.strip()

    def missing_packages(self) -> list[str]:
        """Declared packages that are not installed, in declaration order."""
        c = self.config
        installed = self.installed()
        unbuilt = [patched["name"] for patched in self.unbuilt_patched()]

        # A patched package is one install: its build replaces the repository one.
        return [
            package
            for package in (*c["pacman"], *c["lizardbyte"], *c["aur"])
            if package not in installed and package not in unbuilt
        ] + [f"{name} (patched build)" for name in unbuilt]

    def unbuilt_patched(self) -> list[Patched]:
        """Declared patched packages whose build is not installed or does not start."""
        unbuilt: list[Patched] = []
        for patched in self.config["patched"]:
            name = patched["name"]
            query = self.native("pacman", "--query", name, capture=True, check=False)
            marker = self.root / "usr/share" / name / "nix-config-source"
            current = (
                query.stdout.strip() == f"{name} {patched['version']}"
                and marker.is_file()
                and marker.read_text().strip() == patched["marker"]
                and self.native(
                    patched["program"], "--version", capture=True, check=False
                ).returncode
                == 0
            )
            if not current:
                unbuilt.append(patched)

        return unbuilt

    def held_upgrade(self, names: list[str]) -> list[str]:
        """Options and targets for an upgrade that keeps held packages.

        Naming a target overrides --ignore, so installed held packages are left
        out of the targets; missing ones still install.
        """
        # Forma's own builds of patched packages stay out of the repository upgrade.
        hold = [*self.config["hold"], *(p["name"] for p in self.config["patched"])]
        if not hold:
            return ["--", *names]

        held = set(hold) & self.installed()
        targets = [name for name in names if name.split("/")[-1] not in held]

        return ["--ignore", ",".join(hold), "--", *targets]

    def require_multilib(self) -> None:
        """Raise `Failure` if lib32 packages are declared without multilib."""
        for package in self.config["pacman"]:
            if package.startswith("lib32-"):
                multilib = self.native(
                    "pacman-conf",
                    "--repo",
                    "multilib",
                    "Server",
                    capture=True,
                    check=False,
                )
                if multilib.returncode != 0:
                    raise Failure(
                        f"declared package {package} requires the [multilib] "
                        "repository in /etc/pacman.conf"
                    )

                return

    def resolve_inventory(self) -> None:
        """Check that every declared package resolves; change nothing.

        Raise `Failure` with pacman's or the repository's diagnostics when a
        package does not resolve. The AUR lock resolves the AUR packages.
        """
        self.require_multilib()
        self.resolve_pacman()
        if self.config["lizardbyte"]:
            self.resolve_lizardbyte()

    def resolve_pacman(self) -> None:
        """Resolve the repository packages as the update transaction would."""
        # Simulate the transaction update performs: a full upgrade with the
        # inventory. Resolving it alone would fail on pending upgrades of deps.
        result = self.native(
            "pacman",
            "--sync",
            "--sysupgrade",
            "--print",
            "--print-format",
            "%n",
            "--needed",
            *self.held_upgrade(self.config["pacman"]),
            capture=True,
            check=False,
        )
        if result.returncode != 0:
            # pacman prints the unsatisfied dependencies on stdout.
            self.report("Package resolution error", result.stderr + result.stdout)
            raise Failure(
                "Arch package inventory did not resolve; check for package conflicts"
            )

    def resolve_lizardbyte(self) -> None:
        """Find each declared LizardByte package in the repository database."""
        names = self.lizardbyte_names()
        for package in self.config["lizardbyte"]:
            if package not in names:
                raise Failure(f"LizardByte package did not resolve: {package}")

    def lizardbyte_names(self) -> set[str]:
        """The package names in the LizardByte repository database."""
        c = self.config
        server = self.native(
            "pacman-conf",
            "--config",
            c["lizardbyteConf"],
            "--repo",
            "lizardbyte",
            "Server",
            capture=True,
        ).stdout.strip()
        database = self.work / "lizardbyte.db"
        with self.progress.external_output():
            fetched = subprocess.run(
                [
                    c["curl"],
                    "--fail",
                    "--location",
                    "--show-error",
                    "--silent",
                    "--connect-timeout",
                    "10",
                    "--max-time",
                    "60",
                    "--output",
                    str(database),
                    f"{server}/lizardbyte.db",
                ],
                check=False,
            )
            # Each package has a desc file whose %NAME% field holds its name.
            listing = subprocess.run(
                [c["tar"], "-xOf", str(database), "*/desc"],
                capture_output=True,
                text=True,
                check=False,
            )

        if fetched.returncode != 0 or listing.returncode != 0:
            raise Failure("LizardByte repository database could not be read")

        lines = listing.stdout.splitlines()

        return {
            lines[index + 1]
            for index, line in enumerate(lines[:-1])
            if line == "%NAME%"
        }

    def plan_packages(self) -> None:
        """Plan lines for missing and unlocked packages."""
        missing = self.missing_packages()
        for package in missing:
            self.plan_line(
                "+",
                f"package {package} (missing; installed by forma upgrade system)",
            )

        for name in self.unlocked():
            self.plan_line(
                "!",
                f"AUR package {name} has no aur.lock entry; run forma upgrade aur",
            )

        for base in self.split_bases():
            self.plan_line(
                "!",
                f"aur.lock gives AUR base {base} more than one commit; forma upgrade system stops",
            )

        if missing:
            noun = "package" if len(missing) == 1 else "packages"
            self.plan_line(
                "!",
                f"forma switch stops until forma upgrade system installs {len(missing)} missing {noun}",
            )

    def unlocked(self) -> list[str]:
        """Declared AUR packages without an aur.lock entry."""
        return [
            name for name in self.config["aur"] if name not in self.config["aurLock"]
        ]

    def split_bases(self) -> list[str]:
        """AUR bases that the lock gives more than one commit."""
        commits: dict[str, set[str]] = {}
        for entry in self.config["aurLock"].values():
            commits.setdefault(entry["base"], set()).add(entry["commit"])

        return sorted(base for base, found in commits.items() if len(found) > 1)

    def validate_lock(self, update: bool) -> None:
        """Stop an update when the lock lacks entries or gives one base two commits."""
        if not update:
            return

        split = self.split_bases()
        if split:
            raise Failure(
                f"aur.lock gives AUR base {split[0]} more than one commit; "
                "give its packages one commit in aur.lock"
            )

        unlocked = self.unlocked()
        if unlocked:
            raise Failure(
                "declared AUR packages have no aur.lock entry; run forma upgrade aur, "
                "and declare arch.aurLock = ./aur.lock with the file in Git:\n"
                + "\n".join(f"  {name}" for name in unlocked)
            )

    def validate_packages(self, update: bool) -> None:
        """Stop with exit 3 when declared packages are missing, unless updating."""
        self.validate_lock(update)
        missing = self.missing_packages()
        if missing and not update:
            raise Failure(
                "declared Arch packages are missing; run forma upgrade system to install them safely:\n"
                + "\n".join(f"  {package}" for package in missing),
                MISSING_PACKAGES,
            )

        self.check_kernel()

    def refresh_databases(self, locked: bool) -> None:
        """Refresh the package databases; repeat a failed refresh from the archive.

        The archive can stall or drop every connection at once, and only its
        official mirror stands behind it. A run that a signal ended stops the update.
        """
        refresh = ["--refresh", "--refresh"] if locked else ["--refresh"]
        runs = ARCHIVE_DOWNLOADS if locked else 1
        status = 0
        for run in range(1, runs + 1):
            if run > 1:
                line = (
                    f"The database refresh failed; refreshing again ({run} of {runs})"
                )
                self.say(self.styled(line, "-"))

            status = self.pacman_run("--sync", *refresh)
            if status == 0:
                return

        raise Failure("", status)

    def pacman_run(self, *args: str) -> int:
        """Run pacman through sudo; return its status.

        Raise `Failure` with the shell's signal status when a signal ended it.
        """
        status = self.native(
            "sudo", str(self.bin / "pacman"), *args, check=False
        ).returncode
        if status < 0:
            raise Failure("", 128 - status)

        return status

    def download(self, transaction: list[str]) -> None:
        """Download the transaction's packages into the cache, the archive alone on a retry.

        A mirror can serve a package without its signature, and pacman fetches
        the signature only from the package's server. The retry drops the
        mirrors, so the archive date serves what is missing. The archive can
        stall every connection at once, so a failed archive run repeats, up to
        `ARCHIVE_DOWNLOADS` runs; pacman keeps the files that completed. A run
        that a signal ended stops the download. Only this download repeats:
        the transaction itself never does.
        """
        status = self.download_run(transaction)
        if status == 0:
            return

        line = "A mirror failed; downloading the rest from the archive date"
        self.say(self.styled(line, "-"))
        for run in range(1, ARCHIVE_DOWNLOADS + 1):
            if run > 1:
                line = (
                    "The archive download failed; downloading the rest again "
                    f"({run} of {ARCHIVE_DOWNLOADS})"
                )
                self.say(self.styled(line, "-"))

            status = self.download_run(
                transaction, "--config", str(self.archive_config())
            )
            if status == 0:
                return

        raise Failure("", status)

    def download_run(self, transaction: list[str], *options: str) -> int:
        """Run one `pacman --downloadonly` of `transaction` with `options`;
        return its status."""
        return self.pacman_run(*options, "--downloadonly", *transaction)

    def archive_config(self) -> Path:
        """The pacman configuration without the mirrors, so the archive serves each file.

        It keeps the databases, cache and signature levels of the system configuration.
        """
        archive = self.work / "archive-pacman.conf"
        if not archive.exists():
            config = self.native("pacman-conf", capture=True).stdout
            archive.write_text(
                "".join(
                    line
                    for line in config.splitlines(keepends=True)
                    if not line.startswith("CacheServer")
                )
            )

        return archive

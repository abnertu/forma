"""The builds of the native packages that Nacre patches."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from .aur import (
    PKGEXT,
    Aur,
    cache_home,
    makepkg_environment,
    remove_tree,
)
from .config import Patched
from .srcinfo import ARCH
from .sudo import renew_sudo, renewed
from .terminal import Failure


class PatchedBuilds(Aur):
    """The steps for patched packages."""

    def build_patched(self, patched: Patched) -> None:
        """Build a patched package as the login user, then install it over the repository one.

        A failed build installs nothing. A build that does not start gives the
        repository package back and stops the deployment.
        """
        name = patched["name"]
        cache = cache_home()
        # A run that was killed leaves its build directory behind.
        for leftover in cache.glob(f"{name}-*"):
            remove_tree(leftover)

        cache.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=f"{name}-", dir=cache))
        try:
            for entry in Path(patched["pkgbuild"]).iterdir():
                shutil.copyfile(entry, work / entry.name)

            environment = makepkg_environment(work)
            # Renew without a prompt; a refusal leaves the prompts as they were.
            if renewed(renew_sudo(str(self.bin / "sudo"))):
                self.refresh.start()

            with self.progress.external_output():
                built = subprocess.run(
                    [
                        str(self.bin / "makepkg"),
                        "--config",
                        str(work / "makepkg.conf"),
                        "--check",
                        "--cleanbuild",
                        "--noconfirm",
                    ],
                    cwd=work,
                    env=environment,
                    check=False,
                )

            if built.returncode != 0:
                raise Failure(f"the patched {name} package did not build")

            package = work / "out" / f"{name}-{patched['version']}-{ARCH}{PKGEXT}"
            self.validate_sudo()
            self.require("core", "patchedrecord")
            self.root_command("pacman", "--upgrade", "--noconfirm", str(package))
            if (
                self.native(patched["program"], "--version", check=False).returncode
                != 0
            ):
                self.root_command("pacman", "--sync", "--noconfirm", name)
                self.forget(f"patchedpackage:{name}")

                raise Failure(
                    f"the patched {name} package does not start; the repository package is back"
                )

            if patched["unit"]:
                self.native(
                    "systemctl", "--user", "try-restart", patched["unit"], check=False
                )
        finally:
            remove_tree(work)

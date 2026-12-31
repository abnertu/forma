"""Build a patched package as `forma upgrade system` does, in an Arch container.

  build_patched.py PACKAGE --ccache DIRECTORY

The container installs the Arch packages that `forma upgrade system` installs
before the build: the inventory of the build tools and the repository package,
which brings the runtime dependencies. makepkg then runs without --syncdeps, so a
dependency that a machine would lack fails the run. The rendered makepkg.conf
gains only ccache. The run installs the package and runs its program. A failed
build or check fails the run.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import TypedDict, cast

import arch_pin

BUILDER = "builder"
# The package inventory of each package; `<inventory>-build` has its build tools.
INVENTORIES = {"noctalia": "noctalia", "gnome-keyring": "keyring"}
# The fixture machine enables the desktop and each patch.
PATCHED = "#lib.configuration.arch.patched"
RESOLVED = "#lib.configuration.resolvedPackages"


def select(package: str) -> str:
    """The filter of lib.configuration.arch.pacman, for the owners whose packages
    a machine has before the patched build."""
    inventory = INVENTORIES[package]

    return f"""ps: map (p: p.arch.name) (builtins.filter (p:
  p.install && !p.home && p.arch.manager == "pacman"
  && builtins.any (o: builtins.elem o [ "{inventory}-build" "{inventory}" ]) p.owners
) (builtins.attrValues ps))"""


def entry(package: str) -> str:
    """The program of a package and the derivation of its PKGBUILD directory."""
    return f"""ps: let p = builtins.head (builtins.filter (p: p.name == "{package}") ps);
in {{ inherit (p) program;
  derivation = builtins.head (builtins.attrNames (builtins.getContext p.pkgbuild)); }}"""


class Entry(TypedDict):
    program: str
    derivation: str


# The production configuration, with only the compiler cache turned on.
CCACHE_CONF = """\
source /pkgbuild/makepkg.conf
BUILDENV=("${BUILDENV[@]/#!ccache/ccache}")
[[ " ${BUILDENV[*]} " == *" ccache "* ]] || BUILDENV+=(ccache)
"""
PREPARE = f"""\
set -euo pipefail
printf '%s' "$MIRRORLIST" > /etc/pacman.d/mirrorlist
install_packages() {{
  # shellcheck disable=SC2086 # word splitting is the point
  pacman -Syu --noconfirm --needed ccache sudo $PACKAGES
}}
# The archive can stall; the second try keeps the finished downloads.
install_packages || install_packages
useradd --create-home {BUILDER}
printf '%s\\n' '{BUILDER} ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/{BUILDER}
install -d -o {BUILDER} /build
# The builder writes the compiler cache; the host user owns it again after.
chown -R {BUILDER} /ccache
cp -r /pkgbuild/. /build/
chown -R {BUILDER} /build
"""
BUILD_COMMAND = """\
set -euo pipefail
cd /build
export CCACHE_DIR=/ccache
makepkg --config /build/makepkg-ccache.conf --check --cleanbuild --noconfirm
ccache --show-stats
"""


def run(*command: str) -> str:
    """Return stdout; stderr reaches the terminal, so a failure shows its cause."""
    return subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout


def podman(*command: str) -> None:
    subprocess.run(["podman", *command], check=True)


def declared(repo: Path, package: str) -> Entry:
    text = run("nix", "eval", "--json", f"{repo}{PATCHED}", "--apply", entry(package))

    return cast(Entry, json.loads(text))


def inventory(repo: Path, package: str) -> str:
    """The resolved Arch names that a machine installs before the build."""
    names = run(
        "nix", "eval", "--json", f"{repo}{RESOLVED}", "--apply", select(package)
    )

    return " ".join(json.loads(names))


def build(repo: Path, package: str, ccache: Path) -> None:
    found = declared(repo, package)
    directory = run(
        "nix", "build", "--no-link", "--print-out-paths", f"{found['derivation']}^out"
    ).strip()
    packages = inventory(repo, package)
    name = f"forma-patched-{package}"
    # checks/arch.json locks the image and the archive date of its packages.
    lock = arch_pin.load()
    ccache.mkdir(parents=True, exist_ok=True)
    work = ccache.parent / f"{name}-conf"
    work.mkdir(exist_ok=True)
    (work / "makepkg-ccache.conf").write_text(CCACHE_CONF)
    subprocess.run(["podman", "rm", "-f", name], check=False, capture_output=True)
    podman(
        "run", "--detach", "--name", name,
        "--volume", "/nix/store:/nix/store:ro",
        "--volume", f"{directory}:/pkgbuild:ro",
        "--volume", f"{ccache}:/ccache:U",
        "--volume", f"{work}/makepkg-ccache.conf:/makepkg-ccache.conf:ro",
        lock["image"], "sleep", "infinity",
    )  # fmt: skip
    try:
        podman(
            "exec",
            "--env",
            f"PACKAGES={packages}",
            "--env",
            f"MIRRORLIST={arch_pin.mirrorlist(lock)}",
            name,
            "bash",
            "-c",
            PREPARE + "cp /makepkg-ccache.conf /build/\n",
        )
        podman("exec", "-u", BUILDER, name, "bash", "-c", BUILD_COMMAND)
        podman(
            "exec", name, "bash", "-c",
            f"pacman --upgrade --noconfirm /build/{package}-*.pkg.tar.zst",
        )  # fmt: skip
        podman("exec", "-u", BUILDER, name, found["program"], "--version")
    finally:
        subprocess.run(
            ["podman", "exec", name, "chown", "-R", "root:root", "/ccache"],
            check=False,
            capture_output=True,
        )
        subprocess.run(["podman", "rm", "-f", name], check=False, capture_output=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", choices=INVENTORIES)
    parser.add_argument("--repo", type=Path, default=Path())
    parser.add_argument("--ccache", type=Path, required=True)
    args = parser.parse_args()
    try:
        build(args.repo.resolve(), args.package, args.ccache.resolve())
    except subprocess.CalledProcessError as error:
        print(f"build-patched: {error}", file=sys.stderr)
        return error.returncode or 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Move the Noctalia pin to the release of Arch.

Reads the version of extra/noctalia and rewrites modules/noctalia/source.json.
A patch that the new source contains leaves the series, and its file goes away.
Each other patch must apply without fuzz. The run stops and changes no file
when a patch does not apply, when the release has an epoch, or when Arch changed
its packaging, because module.nix follows that packaging by hand.

Prints the new package release, or nothing when the pin is current. It also
prints nothing while the archive date that arch_pin.py locks next lacks the
release: the containers of the tests could then miss its libraries.
"""

import argparse
import hashlib
import io
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import TypedDict, cast

from arch_pin import ARCHIVES, next_snapshot

SOURCE = "github:noctalia-dev/noctalia"
ARCH = "https://archlinux.org/packages/extra/x86_64/noctalia/json/"
PACKAGING = "https://gitlab.archlinux.org/archlinux/packaging/packages/noctalia/-/raw"
# The lines of a PKGBUILD that each release changes.
RELEASE_LINES = ("#", "pkgver=", "pkgrel=", "sha256sums=")


class Pin(TypedDict):
    version: str
    hash: str
    archRelease: str
    archPackaging: str
    patchRevision: int
    patches: list[str]


class Release(TypedDict):
    pkgver: str
    pkgrel: str
    epoch: int


def fetch(url: str) -> str:
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read().decode()


def archived(archive: str, package: str) -> bool:
    """Whether the package database of the next archive date holds `package`.

    The archive answers for a package file with any date, so only the database
    tells. A date that the archive does not have yet holds nothing.
    """
    url = f"{archive}/{next_snapshot():%Y/%m/%d}/extra/os/x86_64/extra.db"
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            content = response.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False

        raise

    with tarfile.open(fileobj=io.BytesIO(content)) as database:
        return any(name.split("/")[0] == package for name in database.getnames())


def order(version: str, release: str) -> tuple[list[int], list[int]]:
    """The sort key of an Arch release. Only plain numeric versions compare."""
    for part in (version, release):
        if not re.fullmatch(r"\d+(\.\d+)*", part):
            raise SystemExit(f"cannot compare the Noctalia release {version}-{release}")

    return [int(n) for n in version.split(".")], [int(n) for n in release.split(".")]


def packaging_digest(pkgbuild: str) -> str:
    lines = [
        line
        for line in pkgbuild.splitlines()
        if line.strip() and not line.startswith(RELEASE_LINES)
    ]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def applies(patch: Path, tree: Path, *options: str) -> bool:
    command = ["patch", "-p1", "-F0", "--force", "--silent", *options]
    with patch.open() as stream:
        result = subprocess.run(
            command, cwd=tree, stdin=stream, stdout=subprocess.DEVNULL, check=False
        )

    return result.returncode == 0


def remaining(patches: list[str], directory: Path, source: Path) -> list[str]:
    """The patches that the source does not contain, each checked on the ones before."""
    kept: list[str] = []
    with tempfile.TemporaryDirectory() as temporary:
        tree = Path(temporary) / "source"
        shutil.copytree(source, tree, symlinks=True)
        subprocess.run(["chmod", "-R", "u+w", tree], check=True)
        for name in patches:
            patch = directory / name
            if applies(patch, tree, "--dry-run"):
                applies(patch, tree)
                kept.append(name)
            elif not applies(patch, tree, "--dry-run", "--reverse"):
                raise SystemExit(f"{name} does not apply; rebase it by hand")

    return kept


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).parent.parent)
    parser.add_argument("--arch-url", default=ARCH)
    parser.add_argument("--packaging-url", default=PACKAGING)
    parser.add_argument("--archive-url", default=ARCHIVES[0])
    options = parser.parse_args()

    directory = cast(Path, options.repo) / "modules" / "noctalia"
    pin_file = directory / "source.json"
    pin = cast(Pin, json.loads(pin_file.read_text()))
    arch = cast(Release, json.loads(fetch(options.arch_url)))
    version, release = arch["pkgver"], arch["pkgrel"]
    # An epoch outranks the version, and neither the pin nor module.nix holds one.
    if arch["epoch"] != 0:
        raise SystemExit(
            f"Noctalia {version}-{release} has epoch {arch['epoch']} in Arch; "
            "add the epoch to modules/noctalia by hand"
        )

    if order(version, release) <= order(pin["version"], pin["archRelease"]):
        return

    pkgbuild = fetch(f"{options.packaging_url}/{version}-{release}/PKGBUILD")
    if packaging_digest(pkgbuild) != pin["archPackaging"]:
        raise SystemExit(
            f"Arch changed the PKGBUILD of Noctalia {version}-{release}; "
            "compare it with modules/noctalia/module.nix, then set archPackaging "
            f"to {packaging_digest(pkgbuild)}"
        )

    prefetch = subprocess.run(
        ["nix", "flake", "prefetch", "--json", f"{SOURCE}/v{version}"],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    )
    source = cast(dict[str, str], json.loads(prefetch.stdout))
    patches = remaining(pin["patches"], directory, Path(source["storePath"]))

    # Last, so a release that does not fit is reported on its first day too.
    if not archived(options.archive_url, f"noctalia-{version}-{release}"):
        return

    dropped = [name for name in pin["patches"] if name not in patches]
    pin.update(
        version=version,
        hash=source["hash"],
        archRelease=release,
        patchRevision=1,
        patches=patches,
    )
    pin_file.write_text(json.dumps(pin, indent=2) + "\n")
    for name in dropped:
        (directory / name).unlink()

    print(f"{version}-{release}")


if __name__ == "__main__":
    main()

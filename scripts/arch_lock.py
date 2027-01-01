"""Boot the session lock of Forma in a VM with the packages of Arch.

Podman builds an image from checks/arch.json for each provider of the secrets, and
turns it into a disk. The NixOS test driver then runs the script of
platforms/arch/tests/session-lock.nix. The disks go into ~/.cache/forma and away at
the end, and the images stay.
"""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from arch_pin import Lock, load, mirrorlist

REPO = Path(__file__).resolve().parent.parent
IMAGE = "localhost/forma-arch-lock"
PROVIDERS = ("gnome-keyring", "cifra")
# Seconds for one command. The image takes the longest, about two minutes.
LIMIT = 600
# The image of podman is the root of the disk, so the disk keeps each owner. The
# file is sparse.
DISK = """
truncate --size 6G /out/disk.img
mkfs.ext4 -q -F -d /root-image /out/disk.img
cp /root-image/boot/vmlinuz-linux /root-image/boot/initramfs-linux.img /out/
"""


def run(title: str, *command: str | Path, tries: int = 1) -> None:
    """Run a command, and print its duration. A download gets a second try."""
    print(f"==> {title}", flush=True)
    start = time.monotonic()
    for left in reversed(range(tries)):
        try:
            subprocess.run(command, check=True, timeout=LIMIT)
            break
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            reason = (
                f"exit {error.returncode}"
                if isinstance(error, subprocess.CalledProcessError)
                else f"stopped after {LIMIT} s"
            )
            if not left:
                raise SystemExit(f"arch-lock: {title}: {reason}") from None

            print(f"retry: {title}: {reason}", file=sys.stderr)

    print(f"<== {title} ({time.monotonic() - start:.0f}s)", flush=True)


def test(provider: str, inputs: Path, work: Path, lock: Lock) -> None:
    """Boot the machine with this provider of the secrets, and type at its lock."""
    image = f"{IMAGE}:{provider}"
    run(
        f"Build the Arch image with {provider}",
        *("podman", "build", "--quiet", "--tag", image),
        *("--build-arg", f"IMAGE={lock['image']}"),
        *("--build-arg", f"MIRRORLIST={mirrorlist(lock)}"),
        (inputs / provider / "context").resolve(),
        tries=2,
    )
    disk = work / "disk"
    disk.mkdir(parents=True)
    run(
        f"Make the disk with {provider}",
        *("podman", "run", "--rm", "--network", "none"),
        *("--mount", f"type=image,source={image},target=/root-image"),
        *("--volume", f"{disk}:/out"),
        *(image, "bash", "-euc", DISK),
    )
    # The driver keeps its sockets in XDG_RUNTIME_DIR. It gets no other variable
    # of the session, so QEMU opens no window there.
    run(
        f"Test the session lock with {provider}",
        *("env", "-i", f"HOME={work}", f"XDG_RUNTIME_DIR={work}"),
        *(f"PATH={os.environ['PATH']}", f"ARCH_LOCK={disk}"),
        inputs / "driver/bin/nixos-test-driver",
        *("--config", inputs / provider / "driver.json"),
        *("--output_directory", work),
    )


def main() -> None:
    # QEMU would name only its accelerator, after the minutes of the image.
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        raise SystemExit("arch-lock: this user cannot read and write /dev/kvm")

    lock = load()
    cache = Path.home() / ".cache/forma"
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="arch-lock-", dir=cache) as directory:
        work = Path(directory)
        inputs = work / "inputs"
        run(
            "Build the driver and the image sources",
            *("nix", "build", "--no-update-lock-file", "--out-link", inputs),
            f"{REPO}#lib.archLock",
            tries=2,
        )
        for provider in PROVIDERS:
            test(provider, inputs, work / provider, lock)


if __name__ == "__main__":
    main()

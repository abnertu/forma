"""Converge the initramfs and the GRUB menu."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import grub
import grubpassword
from host_engine import Conflict, Files
from host_engine.resources import file_key
from schema import Block, GrubPassword
from store import CoreStore

DROPINS = (grub.DROPIN, grubpassword.DROPIN)
# The mode and owner of the menu before Forma made it private.
PASSWORD_RECORD = "grub-password:menu"
# The permissions of group and others.
SHARED = 0o077
# These ignore the mode of a file; only their mount options restrict it.
FAT = {"vfat", "msdos", "exfat"}
NOT_PRIVATE = (
    f"the file system of {grub.MENU} cannot keep the GRUB password private; "
    "mount it with fmask=0077 and dmask=0077"
)


class Boot(CoreStore):
    def initramfs(self) -> None:
        images = self.desired["initramfsImages"]
        if not images:
            return

        if any(not self.nonempty(image) for image in images):
            self.mark("initramfs")

        if self.pending("initramfs"):
            self.run("mkinitcpio", "-P")
            for image in images:
                if not self.nonempty(image):
                    raise Conflict(f"initramfs was not generated: {image}")

            self.clear("initramfs")
            self.actions += 1

    def grub_password(self, purge: bool) -> GrubPassword | None:
        return None if purge else self.desired["grubPassword"]

    def check_grub(self, purge: bool = False) -> None:
        """Check the native layout, the drop-in owners and the declared policy."""
        parameters = [] if purge else self.desired["grubKernelParams"]
        password = self.grub_password(purge)
        records = [file_key(name.removeprefix("/etc/")) for name in DROPINS]
        if not (
            parameters
            or password
            or any(key in self.records for key in records)
            or PASSWORD_RECORD in self.state_records
            or self.pending("grub")
        ):
            return

        grub.check_layout(self.files)
        for command in ("grub-mkconfig", "grub-script-check"):
            if not self.native.available(command):
                raise Conflict(f"GRUB policy needs {command}")

        for name in DROPINS:
            self.check_dropin(name)

        grub.check_arguments(self.files, parameters)
        entry = next(
            (entry for entry in self.desired["etc"] if entry["path"] == grub.DROPIN),
            None,
        )
        if (
            entry is not None
            and file_key(entry["name"]) in self.records
            and not self.pending("grub")
            and self.matches(entry, self.entry_files(entry))
        ):
            grub.check_menu(self.files.path(grub.MENU), parameters)

        if password:
            self.check_password(password)

    def check_dropin(self, name: str) -> None:
        """Raise `Conflict` if a recorded drop-in changed since Forma wrote it."""
        key = file_key(name.removeprefix("/etc/"))
        record = self.records.get(key)
        current = self.state(name)
        if (
            record is not None
            and current is not None
            and not self.recorded(record, current)
            and not self.interrupted_write(key, current)
        ):
            raise Conflict(f"{name} changed since Forma wrote it; restore it")

    def check_password(self, password: GrubPassword) -> None:
        """Refuse a password that would stop an unattended boot, before any change."""
        grubpassword.read_digest(self.files, password["hashFile"])
        grubpassword.check_native(self.files)
        # A private menu shows that the mount options hide the files of FAT.
        if self.menu_shared() and self.menu_file_system() in FAT:
            raise Conflict(NOT_PRIVATE)

    def menu_shared(self) -> bool:
        return bool(self.files.path(grub.MENU).stat().st_mode & SHARED)

    def menu_file_system(self) -> str:
        """The type of the file system that holds the menu, or empty if unknown."""
        mounts = self.root / "proc/self/mountinfo"
        longest = kind = ""
        for line in mounts.read_text().splitlines() if mounts.is_file() else []:
            mount, _, source = line.partition(" - ")
            point = mount.split()[4]
            # A later mount hides an earlier one at the same place.
            if Path(grub.MENU).is_relative_to(point) and len(point) >= len(longest):
                longest, kind = point, source.split()[0]

        return kind

    def protect_menu(self) -> None:
        """Make the installed menu private before the drop-in can fill it.

        A native grub-mkconfig keeps the mode of the menu. So the drop-in must
        never exist beside a menu that other users can read.
        """
        if not self.desired["grubPassword"]:
            return

        before = self.state(grub.MENU)
        if before is None:
            raise Conflict("the installed GRUB menu changed after preflight")

        content, mode, uid, gid = before
        if content[0] != "file":
            raise Conflict("the installed GRUB menu changed after preflight")

        if PASSWORD_RECORD not in self.state_records:
            self.record_state(
                PASSWORD_RECORD,
                {
                    "kind": "grub-password",
                    "name": "menu",
                    "mode": f"{mode:04o}",
                    "uid": uid,
                    "gid": gid,
                },
            )

        if self.files.write_bytes(grub.MENU, content[1], mode & ~SHARED):
            self.updates += 1
            self.result("+", "made private", f" {grub.MENU}")

        if self.menu_shared():
            raise Conflict(NOT_PRIVATE)

    @staticmethod
    def protected(menu: str, user: str, digest: str) -> bool:
        try:
            grubpassword.check_protection(menu, user, digest)
        except Conflict:
            return False

        return True

    def password_stale(self, purge: bool = False) -> bool:
        """Whether the installed menu differs from the declared password."""
        password = self.grub_password(purge)
        if password is None:
            return PASSWORD_RECORD in self.state_records

        digest = grubpassword.read_digest(self.files, password["hashFile"])

        return self.menu_shared() or not self.protected(
            self.files.read(grub.MENU), password["user"], digest
        )

    def regenerate_grub(self, purge: bool = False) -> None:
        """Validate a candidate before changing the installed GRUB menu."""
        if self.password_stale(purge):
            self.mark("grub")

        if not self.pending("grub"):
            return

        grub.check_layout(self.files)
        password = self.grub_password(purge)
        before = self.state(grub.MENU)
        if before is None or before[0][0] != "file":
            raise Conflict("the installed GRUB menu changed after preflight")

        _, mode, uid, gid = before
        with tempfile.TemporaryDirectory(
            prefix=".nix-config-grub-", dir=self.files.path(grub.MENU).parent
        ) as work:
            candidate = self.generate_menu(Path(work), password, purge)
            if self.state(grub.MENU) != before:
                raise Conflict("the installed GRUB menu changed during generation")

            record = self.state_records.get(PASSWORD_RECORD)
            if record is not None and not password:
                mode, uid, gid = int(record["mode"], 8), record["uid"], record["gid"]

            owner = self.files.identity[0]
            if Files(self.files.root, (owner, gid)).write_bytes(
                grub.MENU, candidate.read_bytes(), mode
            ):
                self.updates += 1
                self.result("+", "updated", f" {grub.MENU}")

            if uid != owner:
                os.chown(self.files.path(grub.MENU), uid, gid)

        if not password and PASSWORD_RECORD in self.state_records:
            self.drop_state(PASSWORD_RECORD)

        self.clear("grub")
        self.actions += 1

    def generate_menu(
        self, work: Path, password: GrubPassword | None, purge: bool
    ) -> Path:
        """Generate a menu in `work` and check it against the declaration."""
        candidate = work / "grub.cfg"
        self.run("grub-mkconfig", "-o", str(candidate))
        if (
            candidate.is_symlink()
            or not candidate.is_file()
            or not candidate.stat().st_size
        ):
            raise Conflict("GRUB did not generate a usable menu")

        self.run("grub-script-check", str(candidate))
        grub.check_menu(candidate, [] if purge else self.desired["grubKernelParams"])
        if password:
            grubpassword.check_protection(
                candidate.read_text(),
                password["user"],
                grubpassword.read_digest(self.files, password["hashFile"]),
            )

        return candidate

    def purge_block(self, block: Block) -> None:
        """Remove a managed block; restart nix-daemon after its block changes."""
        text = self.without_block(block)
        if text is None or text == self.files.read(block["path"]):
            # A purge that stopped before its rebuild resumes the rebuild.
            if block["action"] == "initramfs" and self.pending("initramfs"):
                self.initramfs()

            return

        if block["action"] == "initramfs":
            self.mark("initramfs")  # Record the intent before the boot change.

        self.files.write(block["path"], text)
        if block["action"] == "initramfs":
            self.initramfs()

        if block["action"] == "nix-daemon" and self.systemctl_ok(
            "is-active", "--quiet", "nix-daemon.service"
        ):
            self.systemd.restart("nix-daemon.service")

# pyright: standard
"""Core adapter contracts on a temporary root with a stateful fake runner."""

import collections
import contextlib
import copy
import hashlib
import importlib.util
import io
import itertools
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from host_engine import Conflict, FakeNative, FakeProcess, Files

RUNTIME_PATH = Path(__file__).resolve().parents[1] / "runtime.py"
sys.path[:0] = [str(RUNTIME_PATH.parent), str(RUNTIME_PATH.parents[1])]
spec = importlib.util.spec_from_file_location("core_runtime", RUNTIME_PATH)
assert spec is not None and spec.loader is not None
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)
import accounts  # noqa: E402
import grubpassword  # noqa: E402
from group import Group  # noqa: E402

GRUB_POLICY = json.loads(Path(sys.argv.pop()).read_text())


def load_program(variable: str, name: str, root: Path):
    """Load the program file that the check passes in `variable`, on `root`."""
    with patch.dict(os.environ, {"FORMA_ROOT": str(root)}):
        spec = importlib.util.spec_from_file_location(name, os.environ[variable])
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

    return module


INCLUDE = "Include = /etc/pacman.d/nix-config-lizardbyte.conf"


def grub_menu(*entries):
    return (
        "### BEGIN /etc/grub.d/10_linux ###\n"
        + "".join(
            f"menuentry 'Arch' $menuentry_id_option 'gnulinux-{variant}-fixture' {{\n"
            f"  linux /vmlinuz-linux {arguments}\n}}\n"
            for variant, arguments in entries
        )
        + "### END /etc/grub.d/10_linux ###\n"
    )


# Two synthetic hashes: no password has them.
GRUB_HASH = f"grub.pbkdf2.sha512.10000.{'A1' * 64}.{'B2' * 64}"
OTHER_GRUB_HASH = f"grub.pbkdf2.sha512.10000.{'C3' * 64}.{'D4' * 64}"

# What 00_header, 10_linux, 30_uefi-firmware and 31_efi_bootnext of GRUB 2.16
# write for the users and the access levels.
GRUB_GENERATOR = r"""
access() {
  if [ "${GRUB_UNRESTRICTED_ACCESS_LEVEL:-1}" -le "${1:-0}" ]; then
    printf '%s' '--unrestricted '
  fi
}
linux() {
  printf "menuentry 'Arch, %s' --class os \$menuentry_id_option 'gnulinux-%s-fixture' %s{\n" "$1" "$1" "$(access "$2")"
  printf '\tif [ x$grub_platform = xefi ]; then\n\t\tset gfxpayload=keep\n\tfi\n'
  printf '  linux /vmlinuz-linux %s\n}\n' "$GRUB_CMDLINE_LINUX $GRUB_CMDLINE_LINUX_DEFAULT"
}
echo '### BEGIN /etc/grub.d/00_header ###'
if [ -n "$GRUB_USERS" ]; then
  name=$(echo "$GRUB_USERS" | cut -d ';' -f 1)
  echo "password_pbkdf2 $name $(echo "$GRUB_USERS" | cut -d ';' -f 4-)"
  echo "set superusers=\"$name\""
  echo "export superusers"
fi
[ "$GRUB_DEFAULT" != saved ] || GRUB_DEFAULT='${saved_entry}'
printf 'if [ "${next_entry}" ] ; then\n   set default="${next_entry}"\nelse\n   set default="%s"\nfi\n' "${GRUB_DEFAULT:-0}"
printf 'function savedefault {\n  true\n}\n'
echo '### END /etc/grub.d/00_header ###'
echo '### BEGIN /etc/grub.d/10_linux ###'
linux simple "$GRUB_SIMPLE_ACCESS_LEVEL"
printf "submenu 'Advanced options' \$menuentry_id_option 'gnulinux-advanced-fixture' %s{\n" "${GRUB_USERS:+--unrestricted }"
linux linux-advanced "$GRUB_ADVANCED_ACCESS_LEVEL"
linux linux-recovery "$GRUB_RECOVERY_ACCESS_LEVEL"
echo '}'
echo '### END /etc/grub.d/10_linux ###'
echo 'if [ "$grub_platform" = "efi" ]; then'
printf "\tmenuentry 'UEFI Firmware Settings' \$menuentry_id_option 'uefi-firmware' %s{\n\t\tfwsetup\n\t}\nfi\n" "$(access "$GRUB_RECOVERY_ACCESS_LEVEL")"
printf "menuentry 'Other' \$menuentry_id_option 'efi-bootnext-0001' {\n  reboot\n}\n"
"""


def entry(name, text, mode="0644", group="root", adopt=True, unit=None, **options):
    return {
        "name": name,
        "path": f"/etc/{name}",
        "text": text,
        "source": options.get("source"),
        "target": options.get("target"),
        "mode": mode,
        "group": group,
        "adopt": adopt,
        "replaces": [],
        "unit": unit,
        "dropin": options.get("dropin", False),
        "restartIfChanged": options.get("restartIfChanged", True),
    }


def unit(
    name, start=True, triggers=None, package=None, reloads=None, restartIfChanged=True
):
    return {
        "name": name,
        "start": start,
        "triggers": triggers,
        "reloads": reloads,
        "restartFiles": [],
        "reloadFiles": [],
        "package": package,
        "restartIfChanged": restartIfChanged,
    }


UNIT_NAMES = ("NetworkManager.service", "libvirtd.socket")


NIX_BLOCK = {
    "path": "/etc/nix/nix.conf",
    "name": "settings",
    "text": "# nix-config receipts 1\ntrusted-users = root @wheel tester\n",
    "action": "nix-daemon",
    "create": True,
}
INITRAMFS_BLOCK = {
    "path": "/etc/mkinitcpio.conf",
    "name": "modules",
    "text": "MODULES+=( usbhid )\n",
    "action": "initramfs",
    "create": False,
}
MANIFEST = {
    "user": "tester",
    "etc": [
        entry("NetworkManager/conf.d/main.conf", "[main]\n"),
        entry("sysctl.d/99-nix-config.conf", "a = 1\n"),
        entry("pwrstatd.conf", "runtime-threshold = 300\n"),
    ],
    "repository": {
        "name": "lizardbyte",
        "path": "/etc/pacman.d/nix-config-lizardbyte.conf",
        "text": "[lizardbyte]\nServer = https://repo.example\n",
        "source": "/fixture/lizardbyte.conf",
        "include": INCLUDE,
    },
    "blocks": [INITRAMFS_BLOCK, NIX_BLOCK],
    "initramfsImages": ["/boot/initramfs-linux.img"],
    "groups": ["wheel", "i2c"],
    "units": [unit("NetworkManager.service", triggers="nm-1"), unit("libvirtd.socket")],
    "packages": [],
    "patched": [],
    "aurLock": {},
    "restarts": [
        {"action": "nix-daemon", "unit": "nix-daemon.service"},
    ],
    "kernelModules": ["br_netfilter"],
    "grubKernelParams": [],
    "grubPassword": None,
    "sysctl": {"net.ipv4.ip_forward": "1"},
    "sysctlModules": {},
    "fileCapabilities": [
        {
            "path": "/usr/bin/sunshine",
            "capability": "cap_sys_admin=p",
            "package": "sunshine",
        }
    ],
    "extensions": [],
    "systemUsers": [],
    "systemGroups": [],
}


class Fake(FakeNative):
    def __init__(self, root: Path):
        super().__init__()
        self.root = root
        self.fail: tuple[str, ...] | None = None
        self.grub_output: str | None = None
        # Generate the menu as the native scripts do, with users and submenu.
        self.grub_native = False
        self.groups = {"wheel"}
        self.units: dict[str, dict[str, bool]] = {}
        # Socket properties: Accept=yes sockets, Triggers= and restart counts.
        self.accepting: set[str] = set()
        self.triggers: dict[str, list[str]] = {}
        self.restarts: collections.Counter[str] = collections.Counter()
        self.reloads: collections.Counter[str] = collections.Counter()
        # systemd gives each start of a unit a new invocation.
        self.starts: collections.Counter[str] = collections.Counter()
        self.sysctl: dict[str, str] = {}
        self.sysctl_modules: dict[str, str] = {}
        # The capability that each binary carries.
        self.capabilities: dict[str, str] = {}
        self.stay_inactive: set[str] = set()
        self.unit_modules: dict[str, str] = {}
        # systemd-sysusers: the arguments of each run, and names it skips.
        self.sysusers: list[list[str]] = []
        self.sysusers_skip: set[str] = set()
        # A primary group that the fake gives every account it creates.
        self.sysusers_group: str | None = None
        self.unmanaged_repository = False
        # Units that systemd does not know yet, such as one whose file is unwritten.
        self.unknown: set[str] = set()
        self.fail_extension = False
        # Package that owns each path, with its version: pacman -Qqo and -Q.
        self.owners: dict[str, tuple[str, str]] = {}
        # Installed packages and the packages that require each one.
        self.packages: set[str] = set()
        self.restored: list[str] = []
        # The version that pacman -Q reports for each installed package.
        self.versions: dict[str, str] = {}
        self.provides: set[str] = set()
        self.required_by: dict[str, list[str]] = {}
        self.dependencies: set[str] = set()

    def unit(self, name):
        return self.units.setdefault(name, {"enabled": False, "active": False})

    def run(self, *args, check=True, **kwargs):
        self.calls.append(args)
        if self.fail and args[: len(self.fail)] == self.fail:
            raise Conflict("injected native failure")

        cmd, *rest = args
        handler = {
            "id": lambda _: (0, " ".join(sorted(self.groups))),
            "gpasswd": self.gpasswd,
            "systemctl": self.systemctl,
            "sysctl": self.sysctl_command,
            "modprobe": self.modprobe,
            "mkinitcpio": self.mkinitcpio,
            "grub-mkconfig": self.grub_mkconfig,
            "grub-script-check": lambda _: (0, ""),
            "getcap": self.getcap,
            "setcap": self.setcap,
            "pacman-conf": self.pacman_conf,
            "pacman": self.pacman,
            "env": lambda _: (1 if self.fail_extension else 0, ""),
            "systemd-sysusers": self.systemd_sysusers,
            "usermod": self.usermod,
        }.get(cmd)
        if handler is None:
            raise AssertionError(args)

        code, out = handler(rest)
        if code and check:
            raise Conflict(f"fake native failed: {args}")

        return FakeProcess(stdout=out, returncode=code)

    def systemd_sysusers(self, rest):
        """Apply only the given files, allocating IDs down from 999."""
        self.sysusers.append(list(rest))
        passwd, group = self.root / "etc/passwd", self.root / "etc/group"
        for name in rest:
            for line in (self.root / name.lstrip("/")).read_text().splitlines():
                fields = shlex.split(line)
                if (
                    not fields
                    or fields[0].startswith("#")
                    or fields[1] in self.sysusers_skip
                ):
                    continue

                groups = [g.split(":") for g in group.read_text().splitlines()]
                users = [u.split(":") for u in passwd.read_text().splitlines()]
                if fields[0] == "g" and fields[1] not in [g[0] for g in groups]:
                    gid = max(set(range(1, 1000)) - {int(g[2]) for g in groups})
                    group.write_text(group.read_text() + f"{fields[1]}:x:{gid}:\n")

                if fields[0] == "u" and fields[1] not in [u[0] for u in users]:
                    uid = max(set(range(1, 1000)) - {int(u[2]) for u in users})
                    primary = self.sysusers_group or fields[2].split(":")[1]
                    gid = next(g[2] for g in groups if g[0] == primary)
                    # "-" leaves the GECOS field empty, as in systemd-sysusers.
                    fields[3] = "" if fields[3] == "-" else fields[3]
                    passwd.write_text(
                        passwd.read_text()
                        + f"{fields[1]}:x:{uid}:{gid}:{fields[3]}:{fields[4]}:{fields[5]}\n"
                    )

        return 0, ""

    def usermod(self, rest):
        """Set the shadow expiry field of one account: usermod --expiredate DAY NAME."""
        assert rest[0] == "--expiredate", rest
        day, name = rest[1], rest[2]
        shadow = self.root / "etc/shadow"
        lines = shadow.read_text().splitlines() if shadow.exists() else []
        fields = next(
            (line.split(":") for line in lines if line.split(":")[0] == name), None
        )
        if fields is None:
            fields = [name, "!*", "", "", "", "", "", "", ""]
        else:
            lines.remove(":".join(fields))

        fields[7] = day
        shadow.write_text("".join(f"{entry}\n" for entry in [*lines, ":".join(fields)]))

        return 0, ""

    def refuses_restart(self, name):
        """systemd refuses to restart an Accept=no socket while its service runs."""
        return (
            name.endswith(".socket")
            and name not in self.accepting
            and any(self.unit(other)["active"] for other in self.triggers.get(name, []))
        )

    def gpasswd(self, rest):
        if rest[0] == "--delete":
            self.groups.discard(rest[-1])
        else:
            self.groups.add(rest[-1])

        return 0, ""

    def show(self, name):
        if name in self.unknown:
            return "LoadState=not-found\nActiveState=inactive\nUnitFileState=\n"

        unit = self.unit(name)
        active = "active" if unit["active"] else "inactive"
        enabled = "enabled" if unit["enabled"] else "disabled"
        accept = "yes" if name in self.accepting else "no"

        return (
            f"LoadState=loaded\nActiveState={active}\nUnitFileState={enabled}\n"
            f"Accept={accept}\nTriggers={' '.join(self.triggers.get(name, []))}\n"
            f"InvocationID={self.starts[name]}\n"
        )

    def start_on_failure(self, name):
        """Start the units that the OnFailure= lines name, if `name` did not start."""
        file = self.root / "etc/systemd/system" / name
        if not self.unit(name)["active"] and file.is_file():
            for line in file.read_text().splitlines():
                if line.startswith("OnFailure="):
                    for other in line.removeprefix("OnFailure=").split():
                        self.systemctl(["start", other])

    def systemctl(self, rest):
        verb, *units = [value for value in rest if value not in ("--quiet", "--now")]
        unit = self.unit(units[0]) if units else {}
        self.reloads[units[0] if units else ""] += verb == "reload"
        if verb == "show":
            return 0, self.show(units[0])

        if verb == "is-enabled":
            return (0 if unit["enabled"] else 1), ""

        if verb == "is-active":
            return (0 if unit["active"] else 3), ""

        if verb == "enable":
            unit["enabled"] = True
        elif verb == "disable":
            unit.update(enabled=False, active=False)
        elif verb == "restart" and self.refuses_restart(units[0]):
            return 1, ""
        elif verb in ("start", "restart"):
            module = self.unit_modules.get(units[0])
            unit["active"] = units[0] not in self.stay_inactive and (
                module is None or (self.root / "sys/module" / module).is_dir()
            )
            self.restarts[units[0]] += verb == "restart"
            self.starts[units[0]] += 1
            self.start_on_failure(units[0])
        elif verb == "stop":
            unit["active"] = False
        elif verb not in ("daemon-reload", "reload"):
            raise AssertionError(rest)

        return 0, ""

    def sysctl_command(self, rest):
        if rest[0] == "-n":
            module = self.sysctl_modules.get(rest[1])
            if module and not (self.root / "sys/module" / module).is_dir():
                return 1, ""

            return 0, self.sysctl.get(rest[1], "0")

        key, value = rest[1].split("=", 1)
        self.sysctl[key] = value

        return 0, ""

    def modprobe(self, rest):
        module = self.root / "sys/module" / rest[-1]
        if rest[0] == "-r":
            (module / "refcnt").unlink(missing_ok=True)
            module.rmdir()
        else:
            module.mkdir(parents=True)
            (module / "refcnt").write_text("0\n")

        return 0, ""

    def mkinitcpio(self, _):
        (self.root / "boot/initramfs-linux.img").write_text("image")
        return 0, ""

    def grub_mkconfig(self, rest):
        assert rest[0] == "-o"
        if self.grub_output is not None:
            Path(rest[1]).write_text(self.grub_output)
            return 0, ""

        defaults = self.root / "etc/default"
        sources = [defaults / "grub", *sorted((defaults / "grub.d").glob("*.cfg"))]
        script = "\n".join(path.read_text() for path in sources)
        shell = shutil.which("sh")
        assert shell is not None
        if self.grub_native:
            script = script.replace(
                "/etc/nix-config-secrets/", f"{self.root}/etc/nix-config-secrets/"
            )
            result = subprocess.run(
                [shell, "-c", f"{script}\n{GRUB_GENERATOR}"],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode == 0:
                Path(rest[1]).write_text(result.stdout)

            return result.returncode, result.stderr

        args = subprocess.check_output(
            [
                shell,
                "-c",
                script
                + '\nprintf "%s %s\\n" "$GRUB_CMDLINE_LINUX" "$GRUB_CMDLINE_LINUX_DEFAULT"',
            ],
            text=True,
        ).strip()
        Path(rest[1]).write_text(grub_menu(("simple", args)))

        return 0, ""

    def getcap(self, rest):
        capability = self.capabilities.get(rest[0])
        return 0, f"{rest[0]} {capability}" if capability else ""

    def setcap(self, rest):
        if rest[0] == "-r":
            self.capabilities.pop(rest[-1], None)
        else:
            self.capabilities[rest[-1]] = rest[0].replace("+", "=")

        return 0, ""

    def pacman(self, rest):
        if rest[:2] == ["-T", "--"]:
            package = rest[2]
            if package in self.packages | self.provides or any(
                name == package for name, _ in self.owners.values()
            ):
                return 0, ""

            return 127, package

        if rest[0] == "-Qqo":
            owner = self.owners.get(rest[1])
            return (0, owner[0]) if owner else (1, "")

        if rest[:2] == ["-S", "--noconfirm"]:
            self.restored += rest[2:]
            for name in rest[2:]:
                self.versions[name] = "repository"

            return 0, ""

        if rest[0] in ("-Qi", "-Qqd", "-D", "-Rs") or (
            rest[0] == "-Q" and rest[1] in self.packages
        ):
            return self.package_command(rest)

        if rest[0] == "-Q":
            versions = {name: version for name, version in self.owners.values()}
            return (
                (0, f"{rest[1]} {versions[rest[1]]}")
                if rest[1] in versions
                else (1, "")
            )

        raise AssertionError(rest)

    def package_command(self, rest):
        """pacman -Q, -Qi, -D and -Rs over the installed packages."""
        if rest[0] == "-Qqd":
            dependency = rest[1] in self.packages & self.dependencies
            return (0, rest[1]) if dependency else (1, "")

        if rest[0] == "-Qi":
            required = " ".join(self.required_by.get(rest[1], [])) or "None"
            return 0, f"Name            : {rest[1]}\nRequired By     : {required}\n"

        if rest[:2] == ["-D", "--asdeps"]:
            self.dependencies |= set(rest[2:])
        elif rest[:2] == ["-D", "--asexplicit"]:
            self.dependencies -= set(rest[2:])
        elif rest[0] == "-Rs":
            # -Rs also removes the dependencies that only the targets require.
            removed = set(rest[2:])
            while orphans := {
                name
                for name in (self.packages & self.dependencies) - removed
                if self.required_by.get(name) and set(self.required_by[name]) <= removed
            }:
                removed |= orphans

            self.packages -= removed
        else:
            return 0, f"{rest[1]} {self.versions.get(rest[1], '1.0')}"

        return 0, ""

    def pacman_conf(self, rest):
        pacman = (self.root / "etc/pacman.conf").read_text()
        loaded = "--config" in rest or self.unmanaged_repository or INCLUDE in pacman

        return (0, "https://repo.example") if loaded else (1, "")


class Harness(unittest.TestCase):
    """A temporary root, a fake native runner and the core adapter."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in ("etc/nix", "boot", "usr/bin", "sys/module"):
            (self.root / name).mkdir(parents=True)

        (self.root / "etc/pacman.conf").write_text("[options]\n")
        (self.root / "etc/mkinitcpio.conf").write_text("MODULES=(existing)\n")
        (self.root / "etc/nix/nix.conf").write_text("build-users-group = nixbld\n")
        (self.root / "usr/bin/sunshine").write_text("binary")
        (self.root / "etc/group").write_text(f"root:x:{os.getgid()}:\n")
        self.files = Files(self.root, (os.getuid(), os.getgid()))
        self.native = Fake(self.root)
        self.manifest = copy.deepcopy(MANIFEST)
        self.output = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(self.output))

    def core(self):
        return runtime.Core(self.manifest, self.files, self.native)

    def deploy(self):
        core = self.core()
        core.preflight()
        core.phases["withdrawextensions"]()
        core.repositories()
        core.converge()
        core.finish()

        return core

    def marker(self, action):
        return self.root / f"var/lib/nix-config/arch/{action}.pending"

    def snapshot(self):
        return {
            str(path): (path.stat().st_ino, path.stat().st_mtime_ns)
            for path in (self.root / "etc").rglob("*")
            if path.is_file()
        }

    def plan(self):
        return [f"{change.kind} {change.text}" for change in self.core().plan()]


class CoreTests(Harness):
    def test_deploy_converges_policy_and_repeat_changes_nothing(self):
        self.deploy()
        main = self.root / "etc/NetworkManager/conf.d/main.conf"
        self.assertEqual(main.read_text(), "[main]\n")
        self.assertEqual(main.stat().st_mode & 0o777, 0o644)
        self.assertEqual(
            (self.root / "etc/nix/nix.conf").read_text(),
            "build-users-group = nixbld\n"
            "# BEGIN nix-config settings\n"
            "# nix-config receipts 1\n"
            "trusted-users = root @wheel tester\n"
            "# END nix-config settings\n",
        )
        self.assertTrue(
            (self.root / "etc/mkinitcpio.conf")
            .read_text()
            .startswith("MODULES=(existing)\n")
        )
        self.assertIn(INCLUDE, (self.root / "etc/pacman.conf").read_text())
        self.assertTrue((self.root / "boot/initramfs-linux.img").is_file())
        self.assertIn("i2c", self.native.groups)
        self.assertTrue(all(self.native.unit(u)["active"] for u in UNIT_NAMES))
        self.assertEqual(self.native.sysctl["net.ipv4.ip_forward"], "1")
        self.assertTrue((self.root / "sys/module/br_netfilter").is_dir())
        self.assertIn("/usr/bin/sunshine", self.native.capabilities)
        self.assertIn(("systemctl", "restart", "nix-daemon.service"), self.native.calls)
        self.assertEqual(
            list((self.root / "var/lib/nix-config/arch").glob("*.pending")), []
        )
        self.assertIn("Group membership changed", self.output.getvalue())

        before = self.snapshot()
        self.native.calls.clear()
        core = self.deploy()
        self.assertEqual((core.updates, core.actions), (0, 0))
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(
            any(
                call[:2] in (("systemctl", "restart"), ("mkinitcpio", "-P"))
                for call in self.native.calls
            )
        )

    def test_plan_lists_every_change_without_making_it(self):
        before = sorted(str(path) for path in self.root.rglob("*"))
        lines = self.plan()
        self.assertEqual(sorted(str(path) for path in self.root.rglob("*")), before)
        for expected in (
            "+ /etc/NetworkManager/conf.d/main.conf",
            "~ /etc/nix/nix.conf (content differs)",
            "~ /etc/pacman.conf (add repository Include)",
            "~ rebuild initramfs images",
            "~ add tester to group i2c",
            "~ start libvirtd.socket",
            "~ load kernel module br_netfilter",
            "~ sysctl net.ipv4.ip_forward: 0 -> 1",
            "~ set cap_sys_admin=p on /usr/bin/sunshine",
        ):
            self.assertIn(expected, lines)

        self.assertFalse(
            any(
                call[0] in ("gpasswd", "modprobe", "setcap")
                for call in self.native.calls
            )
        )
        self.assertFalse(
            any(call[:2] == ("systemctl", "start") for call in self.native.calls)
        )

    def test_plan_after_deploy_reports_no_change(self):
        self.deploy()
        lines = self.plan()
        self.assertTrue(all(line.startswith("=") for line in lines), lines)

    def test_loads_declared_kernel_module_before_a_service_needs_it(self):
        self.native.unit_modules["libvirtd.socket"] = "br_netfilter"
        self.deploy()
        self.assertTrue(self.native.unit("libvirtd.socket")["active"])

    def test_plan_reports_sysctl_after_its_declared_module_loads(self):
        key = "net.bridge.bridge-nf-call-iptables"
        self.manifest["sysctl"] = {key: "1"}
        self.manifest["sysctlModules"] = self.native.sysctl_modules = {
            key: "br_netfilter"
        }
        before = self.snapshot()
        self.assertIn(
            f"~ sysctl {key}: set to 1 after loading br_netfilter", self.plan()
        )
        self.assertEqual(self.snapshot(), before)

        self.manifest["kernelModules"] = []
        with self.assertRaisesRegex(Conflict, "sysctl"):
            self.plan()

    def test_plan_reports_resources_after_their_missing_packages_are_installed(self):
        self.manifest["units"] = [unit("bluetooth.service", package="bluez")]
        self.native.unknown.add("bluetooth.service")
        (self.root / "usr/bin/sunshine").unlink()

        before = self.snapshot()
        lines = self.plan()
        self.assertIn(
            "+ enable and start bluetooth.service after installing bluez", lines
        )
        self.assertIn(
            "+ set cap_sys_admin=p on /usr/bin/sunshine after installing sunshine",
            lines,
        )
        self.assertEqual(self.snapshot(), before)

        self.native.owners["/usr/bin/bluetoothctl"] = ("bluez", "1")
        with self.assertRaisesRegex(Conflict, "required unit bluetooth.service"):
            self.plan()

        self.native.unknown.clear()
        self.native.owners["/usr/share/sunshine"] = ("sunshine", "1")
        with self.assertRaisesRegex(
            Conflict, "executable is missing: /usr/bin/sunshine"
        ):
            self.plan()

    def test_withdrawn_sections_leave_files_and_pending_actions(self):
        main = self.root / "etc/NetworkManager/conf.d/main.conf"
        main.parent.mkdir(parents=True)
        main.write_text("operator\n")
        for key in (
            "etc",
            "blocks",
            "initramfsImages",
            "groups",
            "units",
            "restarts",
            "kernelModules",
            "fileCapabilities",
        ):
            self.manifest[key] = []

        self.manifest["sysctl"] = {}
        self.manifest["repository"] = None
        self.deploy()
        self.assertEqual(main.read_text(), "operator\n")
        self.assertEqual((self.root / "etc/pacman.conf").read_text(), "[options]\n")

    def test_failed_trigger_restart_is_retried(self):
        self.deploy()
        self.manifest["units"][0]["triggers"] = "nm-2"
        self.native.fail = ("systemctl", "restart", "NetworkManager.service")
        with self.assertRaises(Conflict):
            self.deploy()

        self.native.fail = None
        self.native.calls.clear()
        self.deploy()
        self.assertIn(
            ("systemctl", "restart", "NetworkManager.service"), self.native.calls
        )
        self.native.calls.clear()
        self.deploy()
        self.assertNotIn(
            ("systemctl", "restart", "NetworkManager.service"), self.native.calls
        )

    def upgradable(self, **options):
        """NetworkManager supplied by its package at version 1.0, after one deploy."""
        self.manifest["units"][0].update(package="networkmanager", **options)
        self.native.packages.add("networkmanager")
        self.native.versions["networkmanager"] = "1.0"
        self.deploy()

    def upgrade(self, version, *, record=True):
        """The packages phase, then a transaction that installs `version`."""
        if record:
            self.core().record_packages()

        self.native.versions["networkmanager"] = version

    def restarts(self, name="NetworkManager.service"):
        self.native.calls.clear()
        self.deploy()

        return [
            index
            for index, call in enumerate(self.native.calls)
            if call == ("systemctl", "restart", name)
        ]

    def test_an_upgrade_restarts_its_running_unit_once_after_runtime_work(self):
        first = "/usr/bin/sunshine"
        second = "/usr/bin/new-binary"
        self.upgradable()
        (self.root / second.lstrip("/")).touch()
        self.manifest["fileCapabilities"][0]["path"] = second
        self.native.sysctl["net.ipv4.ip_forward"] = "0"
        self.upgrade("2.0")
        found = self.restarts()
        self.assertEqual(len(found), 1)
        for change in (
            ("sysctl", "-w", "net.ipv4.ip_forward=1"),
            ("setcap", "cap_sys_admin+p", second),
            ("setcap", "-r", first),
        ):
            self.assertLess(self.native.calls.index(change), found[0])

        self.assertEqual(self.restarts(), [])
        self.upgrade("2.0")
        self.assertEqual(self.restarts(), [])

    def test_a_retried_upgrade_keeps_the_version_before_the_first_transaction(self):
        self.upgradable()
        self.upgrade("2.0")
        self.upgrade("2.0")
        self.assertEqual(len(self.restarts()), 1)

    def test_an_upgrade_and_a_trigger_change_restart_once(self):
        self.upgradable()
        self.upgrade("2.0")
        self.manifest["units"][0]["triggers"] = "nm-2"
        self.assertEqual(len(self.restarts()), 1)

    def test_a_failed_upgrade_restart_is_retried(self):
        self.upgradable()
        self.upgrade("2.0")
        self.native.fail = ("systemctl", "restart", "NetworkManager.service")
        with self.assertRaises(Conflict):
            self.deploy()

        self.native.fail = None
        self.assertIn(
            "~ restart NetworkManager.service (after the upgrade of networkmanager)",
            self.plan(),
        )
        self.assertEqual(len(self.restarts()), 1)
        self.assertEqual(self.restarts(), [])

    def test_opt_out_cancels_an_upgrade_restart_that_failed(self):
        self.upgradable()
        self.upgrade("2.0")
        self.native.fail = ("systemctl", "restart", "NetworkManager.service")
        with self.assertRaises(Conflict):
            self.deploy()

        self.native.fail = None
        self.manifest["units"][0]["restartIfChanged"] = False
        self.assertEqual(self.restarts(), [])

    def test_an_upgrade_restarts_the_unit_supplied_by_a_virtual_package(self):
        self.manifest["units"][0]["package"] = "networkmanager"
        self.native.provides.add("networkmanager")
        path = "/usr/lib/systemd/system/NetworkManager.service"
        self.native.owners[path] = ("networkmanager-custom", "1.0")
        self.deploy()
        self.core().record_packages()
        self.native.owners[path] = ("networkmanager-custom", "2.0")
        self.assertEqual(len(self.restarts()), 1)

    def test_a_restart_that_ends_the_session_is_not_repeated(self):
        self.upgradable()
        self.upgrade("2.0")
        self.manifest["units"][0]["triggers"] = "nm-2"
        run = self.native.run

        def session_ends(*args, **kwargs):
            result = run(*args, **kwargs)
            if args == ("systemctl", "restart", "NetworkManager.service"):
                raise SystemExit(129)

            return result

        with (
            patch.object(self.native, "run", side_effect=session_ends),
            self.assertRaises(SystemExit),
        ):
            self.deploy()

        self.assertEqual(self.restarts(), [])

    def test_an_upgrade_restarts_nothing_that_is_stopped_opted_out_or_withdrawn(self):
        cases = {
            "opted out": lambda: None,
            "started by converge": lambda: self.native.unit(
                "NetworkManager.service"
            ).update(active=False),
            "withdrawn": lambda: self.manifest["units"].pop(0),
        }
        for case, change in cases.items():
            with self.subTest(case):
                self.setUp()
                self.manifest["units"][0]["triggers"] = None
                self.upgradable(restartIfChanged=case != "opted out")
                self.upgrade("2.0")
                withdrawn = self.manifest["units"][0]
                change()
                self.assertEqual(self.restarts(), [])
                if case == "withdrawn":
                    self.manifest["units"].insert(0, withdrawn)

                self.manifest["units"][0]["restartIfChanged"] = True
                self.native.unit("NetworkManager.service")["active"] = True
                self.upgrade("3.0", record=False)
                self.assertEqual(self.restarts(), [])

    def test_an_upgrade_skips_a_unit_that_does_not_run(self):
        self.manifest["units"].append(
            unit("pwrstatd.service", start=False, package="powerpanel")
        )
        self.native.packages.add("powerpanel")
        self.deploy()
        self.core().record_packages()
        self.native.versions["powerpanel"] = "2.0"
        self.assertEqual(self.restarts("pwrstatd.service"), [])
        self.native.unit("pwrstatd.service")["active"] = True
        self.native.versions["powerpanel"] = "3.0"
        self.assertEqual(self.restarts("pwrstatd.service"), [])

    def test_plan_lists_a_pending_upgrade_restart(self):
        self.upgradable()
        self.upgrade("2.0")
        self.assertIn(
            "~ restart NetworkManager.service (after the upgrade of networkmanager)",
            self.plan(),
        )
        self.manifest["units"][0]["restartIfChanged"] = False
        self.assertFalse(
            any("after the upgrade" in line for line in self.plan()), self.plan()
        )

    def test_failed_initramfs_is_retried_and_a_missing_image_rebuilt(self):
        self.native.fail = ("mkinitcpio",)
        with self.assertRaises(Conflict):
            self.deploy()

        self.assertTrue(self.marker("initramfs").exists())
        self.native.fail = None
        self.deploy()
        image = self.root / "boot/initramfs-linux.img"
        image.unlink()
        self.deploy()
        self.assertTrue(image.is_file())

    def test_runtime_and_file_drift_are_repaired(self):
        self.deploy()
        main = self.root / "etc/NetworkManager/conf.d/main.conf"
        main.chmod(0o600)
        self.native.sysctl["net.ipv4.ip_forward"] = "0"
        self.native.unit("libvirtd.socket")["active"] = False
        self.deploy()
        self.assertEqual(main.stat().st_mode & 0o777, 0o644)
        self.assertEqual(self.native.sysctl["net.ipv4.ip_forward"], "1")
        self.assertTrue(self.native.unit("libvirtd.socket")["active"])

    def test_unit_that_stays_inactive_after_start_fails_with_its_name(self):
        self.native.stay_inactive.add("libvirtd.socket")
        with self.assertRaisesRegex(
            Conflict, "libvirtd.socket did not become enabled and active"
        ):
            self.deploy()

    def test_trigger_change_restarts_only_a_running_unit(self):
        self.manifest["units"].append(
            unit("pwrstatd.service", start=False, triggers="p-1")
        )
        self.deploy()
        self.native.unit("NetworkManager.service")["active"] = True
        for item in self.manifest["units"]:
            item["triggers"] = item["triggers"] and item["triggers"] + "-new"

        self.native.calls.clear()
        self.deploy()
        restarts = [
            call for call in self.native.calls if call[:2] == ("systemctl", "restart")
        ]
        self.assertEqual(restarts, [("systemctl", "restart", "NetworkManager.service")])

    def test_unit_started_now_is_not_restarted_and_a_running_one_without_hash_is(self):
        self.native.calls.clear()
        self.deploy()
        restarts = [
            call
            for call in self.native.calls
            if call[:2] == ("systemctl", "restart") and "nix-daemon" not in call[2]
        ]
        self.assertEqual(restarts, [])
        receipt = self.root / "var/lib/nix-config/arch/receipts/core.json"
        data = json.loads(receipt.read_text())
        data["triggers"] = {}
        receipt.write_text(json.dumps(data))
        self.native.calls.clear()
        self.deploy()
        self.assertIn(
            ("systemctl", "restart", "NetworkManager.service"), self.native.calls
        )
        self.native.calls.clear()
        self.deploy()
        self.assertNotIn(
            ("systemctl", "restart", "NetworkManager.service"), self.native.calls
        )

    def test_unterminated_block_fails_preflight_without_writes(self):
        path = self.root / "etc/mkinitcpio.conf"
        original = "MODULES=(existing)\n# BEGIN nix-config modules\nHOOKS=(keep)\n"
        path.write_text(original)
        with self.assertRaisesRegex(Conflict, "unterminated managed block"):
            self.core().preflight()

        self.assertEqual(path.read_text(), original)

    def test_unmanaged_repository_is_rejected_before_writes(self):
        self.native.unmanaged_repository = True
        with self.assertRaisesRegex(Conflict, "unmanaged \\[lizardbyte\\]"):
            self.core().preflight()

        self.assertFalse((self.root / "etc/pacman.d").exists())

    def test_purge_withdraws_managed_state_and_preserves_the_rest(self):
        self.deploy()
        pacman = self.root / "etc/pacman.conf"
        pacman.write_text(pacman.read_text() + "[custom]\n")
        self.native.unit("nix-daemon.service")["active"] = True
        self.native.calls.clear()
        self.core().purge()
        for item in MANIFEST["etc"]:
            self.assertFalse((self.root / item["path"].lstrip("/")).exists())

        self.assertFalse(
            (self.root / "etc/pacman.d/nix-config-lizardbyte.conf").exists()
        )
        self.assertEqual(pacman.read_text(), "[options]\n\n[custom]\n")
        self.assertEqual(
            (self.root / "etc/nix/nix.conf").read_text(), "build-users-group = nixbld\n"
        )
        self.assertEqual(
            (self.root / "etc/mkinitcpio.conf").read_text(), "MODULES=(existing)\n"
        )
        self.assertIn(("mkinitcpio", "-P"), self.native.calls)
        self.assertFalse(any(self.native.unit(u)["enabled"] for u in UNIT_NAMES))
        self.assertIn(("systemctl", "restart", "nix-daemon.service"), self.native.calls)
        self.assertFalse((self.root / "var/lib/nix-config/arch").exists())

    def test_purge_uninstalls_in_order(self):
        self.deploy()
        profiles = self.root / "nix/var/nix/profiles"
        profiles.mkdir(parents=True)
        (profiles / "nix-config-system-1-link").symlink_to(self.root / "boot")
        (profiles / "nix-config-system").symlink_to("nix-config-system-1-link")
        self.native.calls.clear()
        self.core().purge()
        self.assertEqual(list(profiles.iterdir()), [])
        calls = self.native.calls
        order = [
            calls.index(("systemctl", "disable", "libvirtd.socket")),
            calls.index(("mkinitcpio", "-P")),
            calls.index(("systemctl", "disable", "NetworkManager.service")),
        ]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("i2c", self.native.groups)
        self.assertEqual(self.native.capabilities, {})
        self.assertEqual(self.native.sysctl["net.ipv4.ip_forward"], "0")
        self.assertFalse((self.root / "sys/module/br_netfilter").exists())
        self.assertFalse((self.root / STATE).exists())

    def test_interrupted_purge_still_rebuilds_the_boot_images(self):
        self.deploy()
        self.native.fail = ("mkinitcpio",)
        with self.assertRaises(Conflict):
            self.core().purge()

        self.native.fail = None
        self.native.calls.clear()
        self.core().purge()
        self.assertIn(("mkinitcpio", "-P"), self.native.calls)

    def test_purge_stops_on_runtime_drift_before_any_change(self):
        self.deploy()
        self.native.sysctl["net.ipv4.ip_forward"] = "7"
        nix = (self.root / "etc/nix/nix.conf").read_text()
        self.native.calls.clear()
        with self.assertRaisesRegex(
            Conflict, "forma forget sysctl:net.ipv4.ip_forward"
        ):
            self.core().purge()

        self.assertEqual((self.root / "etc/nix/nix.conf").read_text(), nix)
        self.assertFalse(
            any(
                call[1] == "disable"
                for call in self.native.calls
                if call[0] == "systemctl"
            )
        )

    def test_failed_purge_keeps_pacman_repository_loadable(self):
        self.deploy()
        write = self.files.write

        def refuse_pacman(name, *args, **kwargs):
            if name == "/etc/pacman.conf":
                raise OSError("injected write failure")

            return write(name, *args, **kwargs)

        with (
            patch.object(self.files, "write", refuse_pacman),
            self.assertRaises(OSError),
        ):
            self.core().purge()

        self.assertIn(INCLUDE, (self.root / "etc/pacman.conf").read_text())
        self.assertTrue(
            (self.root / "etc/pacman.d/nix-config-lizardbyte.conf").exists()
        )


STATE = "var/lib/nix-config/arch"
OLD_BLOCK = (
    "# BEGIN nix-config settings\ntrusted-users = root\n# END nix-config settings\n"
)
# The block that scripts/install.sh writes before the first deployment.
INSTALL_BLOCK = (
    "# BEGIN nix-config settings\n# nix-config install 1\n"
    "trusted-users = root @wheel tester\n# END nix-config settings\n"
)


class EtcHarness(Harness):
    """Helpers for environment.etc cases."""

    def setUp(self):
        super().setUp()
        self.manifest["etc"] = []

    def path(self, name):
        return self.root / "etc" / name

    def receipt(self):
        return json.loads((self.root / STATE / "receipts/core.json").read_text())

    def original(self, name):
        digest = hashlib.sha256(f"/etc/{name}".encode()).hexdigest()
        return self.root / STATE / "adopted" / f"{digest}.json"

    def existing(self, name, text):
        self.path(name).parent.mkdir(parents=True, exist_ok=True)
        self.path(name).write_text(text)


class EtcTests(EtcHarness):
    """environment.etc entries: receipts, adoption, withdrawal and recovery."""

    def test_entry_gets_its_mode_group_and_record(self):
        gid = os.getgid()
        (self.root / "etc/group").write_text(f"root:x:{gid + 1}:\ndemo:x:{gid}:\n")
        self.manifest["etc"] = [entry("foo/bar.conf", "x\n", mode="0640", group="demo")]
        self.manifest["blocks"] = []
        self.deploy()
        info = self.path("foo/bar.conf").stat()
        self.assertEqual(self.path("foo/bar.conf").read_text(), "x\n")
        self.assertEqual((info.st_mode & 0o777, info.st_gid), (0o640, gid))
        record = self.receipt()["records"]["file:foo/bar.conf"]
        self.assertEqual(record["sha256"], hashlib.sha256(b"x\n").hexdigest())
        self.assertEqual(
            (record["mode"], record["uid"], record["gid"]), ("0640", os.getuid(), gid)
        )
        self.assertEqual(self.deploy().updates, 0)

    def test_differing_unmanaged_file_needs_adopt(self):
        self.existing("hosts", "operator\n")
        self.manifest["etc"] = [entry("hosts", "forma\n", adopt=False)]
        with self.assertRaisesRegex(Conflict, "/etc/hosts .*adopt"):
            self.core().preflight()

        self.assertEqual(self.path("hosts").read_text(), "operator\n")

    def test_adoption_saves_the_original_and_withdrawal_restores_it(self):
        self.existing("hosts", "operator\n")
        self.path("hosts").chmod(0o600)
        self.manifest["etc"] = [entry("hosts", "forma\n", adopt=True)]
        self.deploy()
        self.assertEqual(self.path("hosts").read_text(), "forma\n")
        self.assertIn("operator", self.original("hosts").read_text())
        self.assertEqual(self.original("hosts").stat().st_mode & 0o777, 0o600)
        self.manifest["etc"] = []
        self.native.calls.clear()
        self.deploy()
        self.assertEqual(self.path("hosts").read_text(), "operator\n")
        self.assertEqual(self.path("hosts").stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.original("hosts").exists())
        self.assertNotIn("file:hosts", self.receipt()["records"])

    def test_locked_mirrorlist_changes_before_the_package_transaction(self):
        name = "pacman.d/mirrorlist"
        self.existing(name, "Server = https://mirror.example/$repo/os/$arch\n")
        archive = (
            "Server = https://archive.archlinux.org/repos/2026/12/01/$repo/os/$arch\n"
        )
        self.manifest["etc"] = [entry(name, archive, adopt=True)]
        core = self.core()
        core.preflight()
        core.repositories()
        self.assertEqual(self.path(name).read_text(), archive)
        self.deploy()
        self.manifest["etc"] = []
        core = self.core()
        core.preflight()
        core.repositories()
        self.assertIn("mirror.example", self.path(name).read_text())

    def test_identical_file_is_adopted_without_adopt_and_kept_on_withdrawal(self):
        self.existing("hosts", "same\n")
        self.manifest["etc"] = [entry("hosts", "same\n", adopt=False)]
        self.deploy()
        self.manifest["etc"] = []
        self.deploy()
        self.assertEqual(self.path("hosts").read_text(), "same\n")

    def test_created_file_is_removed_on_withdrawal(self):
        self.manifest["etc"] = [entry("new.conf", "x\n")]
        self.deploy()
        self.manifest["etc"] = []
        self.deploy()
        self.assertFalse(self.path("new.conf").exists())
        self.assertEqual(self.receipt()["records"], {})

    def test_package_file_created_after_preflight_is_adopted(self):
        self.manifest["etc"] = [entry("pwrstatd.conf", "forma\n", adopt=False)]
        core = self.core()
        core.preflight()
        self.existing("pwrstatd.conf", "package default\n")
        self.native.owners["/etc/pwrstatd.conf"] = ("powerpanel", "1.4")
        core.repositories()
        core.converge()
        self.assertEqual(self.path("pwrstatd.conf").read_text(), "forma\n")
        self.assertIn("package default", self.original("pwrstatd.conf").read_text())

    def test_other_file_created_after_preflight_is_runtime_drift(self):
        self.manifest["etc"] = [entry("hosts", "forma\n", adopt=False)]
        core = self.core()
        core.preflight()
        self.existing("hosts", "operator\n")
        with self.assertRaisesRegex(Conflict, "/etc/hosts changed after preflight"):
            core.converge()

        self.assertEqual(self.path("hosts").read_text(), "operator\n")

    def test_drifted_withdrawn_file_stops_preflight_and_names_forget(self):
        self.manifest["etc"] = [entry("new.conf", "x\n")]
        self.deploy()
        self.path("new.conf").write_text("edited\n")
        self.manifest["etc"] = []
        with self.assertRaisesRegex(Conflict, "forma forget file:new.conf"):
            self.core().preflight()

        self.assertEqual(self.path("new.conf").read_text(), "edited\n")

    def test_missing_withdrawn_file_drops_its_record(self):
        self.manifest["etc"] = [entry("new.conf", "x\n")]
        self.deploy()
        self.path("new.conf").unlink()
        self.manifest["etc"] = []
        self.deploy()
        self.assertEqual(self.receipt()["records"], {})

    def test_restore_warns_when_the_package_changed_since_adoption(self):
        self.existing("pwrstatd.conf", "package default\n")
        self.native.owners["/etc/pwrstatd.conf"] = ("powerpanel", "1.4")
        self.manifest["etc"] = [entry("pwrstatd.conf", "forma\n")]
        self.deploy()
        self.native.owners["/etc/pwrstatd.conf"] = ("powerpanel", "1.5")
        self.manifest["etc"] = []
        self.deploy()
        self.assertEqual(self.path("pwrstatd.conf").read_text(), "package default\n")
        self.assertIn("predates powerpanel 1.5", self.output.getvalue())

    def test_edited_declared_file_is_overwritten_and_planned_as_drift(self):
        self.manifest["etc"] = [entry("new.conf", "x\n")]
        self.deploy()
        self.path("new.conf").write_text("edited\n")
        self.assertIn("~ /etc/new.conf (drifted, overwrite)", self.plan())
        self.deploy()
        self.assertEqual(self.path("new.conf").read_text(), "x\n")

    def test_plan_names_adoptions_restores_and_removals_without_content(self):
        self.existing("hosts", "operator\n")
        self.manifest["etc"] = [
            entry("hosts", "declared-text\n"),
            entry("new.conf", "x\n"),
        ]
        self.assertIn("~ /etc/hosts (adopt, save original)", self.plan())
        self.deploy()
        self.manifest["etc"] = []
        lines = self.plan()
        self.assertTrue(
            any(
                line.startswith("~ /etc/hosts (restore original from ")
                for line in lines
            ),
            lines,
        )
        self.assertIn("~ /etc/new.conf (withdrawn, remove)", lines)
        self.assertFalse(
            any("operator" in line or "declared-text" in line for line in lines)
        )

    def test_interrupted_write_keeps_the_pre_forma_original(self):
        self.deploy()
        self.existing("hosts", "operator\n")
        self.manifest["etc"] = [entry("hosts", "forma\n")]
        save = runtime.Core.save_receipt
        calls = []

        def fail_once(core):
            calls.append(1)
            if len(calls) == 1:
                raise OSError("injected receipt failure")

            save(core)

        with (
            patch.object(runtime.Core, "save_receipt", fail_once),
            self.assertRaises(OSError),
        ):
            self.deploy()

        self.assertEqual(self.path("hosts").read_text(), "forma\n")
        self.deploy()
        self.assertIn("operator", self.original("hosts").read_text())
        self.manifest["etc"] = []
        self.deploy()
        self.assertEqual(self.path("hosts").read_text(), "operator\n")

    def test_lost_receipt_records_namespaced_files_as_forma_created(self):
        self.manifest["etc"] = [entry("sysctl.d/99-nix-config.conf", "a = 1\n")]
        self.deploy()
        (self.root / STATE / "receipts/core.json").unlink()
        self.deploy()
        self.assertFalse(self.original("sysctl.d/99-nix-config.conf").exists())
        self.manifest["etc"] = []
        self.deploy()
        self.assertFalse(self.path("sysctl.d/99-nix-config.conf").exists())

    def test_only_the_marker_makes_an_unrecorded_file_forma_s(self):
        ours, theirs = "sysctl.d/99-nix-config.conf", "sysctl.d/99-config.conf"
        for name in (ours, theirs):
            self.existing(name, "a = 1\n")

        self.manifest["etc"] = [entry(ours, "a = 2\n"), entry(theirs, "a = 2\n")]
        self.deploy()
        self.assertFalse(self.original(ours).exists())
        self.manifest["etc"] = []
        self.deploy()
        self.assertFalse(self.path(ours).exists())
        self.assertEqual(self.path(theirs).read_text(), "a = 1\n")

    def test_lost_receipt_records_an_identical_file_as_forma_created(self):
        name = "systemd/system/getty@tty1.service.d/overrides.conf"
        self.manifest["etc"] = [
            entry(name, "[Service]\n", unit="getty@tty1.service", dropin=True)
        ]
        self.deploy()
        (self.root / STATE / "receipts/core.json").unlink()
        self.deploy()
        self.manifest["etc"] = []
        self.deploy()
        self.assertFalse(self.path(name).exists())

    def test_lost_receipt_plan_names_identical_text_as_forma_created(self):
        self.deploy()
        (self.root / STATE / "receipts/core.json").unlink()
        self.existing("hosts", "forma\n")
        self.path("hosts").chmod(0o600)
        self.existing("motd", "operator\n")
        self.manifest["etc"] = [entry("hosts", "forma\n"), entry("motd", "forma\n")]
        lines = self.plan()
        self.assertIn("~ /etc/hosts (adopt as Forma's)", lines)
        self.assertIn("~ /etc/motd (adopt, save original)", lines)

    def test_host_of_an_older_version_stops_preflight(self):
        (self.root / "etc/nix/nix.conf").write_text(OLD_BLOCK)
        with self.assertRaisesRegex(Conflict, "older Forma.*forma uninstall"):
            self.core().preflight()

    def test_installed_host_keeps_an_identical_file_from_before_forma(self):
        (self.root / "etc/nix/nix.conf").write_text(INSTALL_BLOCK)
        self.existing("hosts", "forma\n")
        self.manifest["etc"] = [entry("hosts", "forma\n")]
        self.deploy()
        self.manifest["etc"] = []
        self.deploy()
        self.assertEqual(self.path("hosts").read_text(), "forma\n")

    def test_purge_restores_originals_and_removes_created_files(self):
        self.existing("hosts", "operator\n")
        self.manifest["etc"] = [entry("hosts", "forma\n"), entry("new.conf", "x\n")]
        self.deploy()
        self.core().purge()
        self.assertEqual(self.path("hosts").read_text(), "operator\n")
        self.assertFalse(self.path("new.conf").exists())
        self.assertFalse((self.root / STATE).exists())

    def systemctl(self, *verbs):
        return [
            call
            for call in self.native.calls
            if call[:1] == ("systemctl",) and call[1] in verbs
        ]

    def test_authored_unit_is_written_reloaded_enabled_and_started(self):
        self.manifest["etc"] = [
            entry("systemd/system/demo.service", "[Service]\n", unit="demo.service")
        ]
        self.manifest["units"] = [unit("demo.service")]
        self.deploy()
        self.assertTrue(self.path("systemd/system/demo.service").is_file())
        self.assertEqual(
            self.native.unit("demo.service"), {"enabled": True, "active": True}
        )
        self.assertEqual(
            self.systemctl("daemon-reload"), [("systemctl", "daemon-reload")]
        )
        first = self.native.calls.index(("systemctl", "daemon-reload"))
        self.assertLess(
            first, self.native.calls.index(("systemctl", "enable", "demo.service"))
        )

    def test_changed_authored_unit_restarts_unless_restart_if_changed_is_off(self):
        name = "systemd/system/demo.service"
        self.manifest["units"] = [unit("demo.service")]
        for restart, expected in ((True, 1), (False, 0)):
            with self.subTest(restart=restart):
                self.manifest["etc"] = [
                    entry(
                        name,
                        f"[Service]\n# {restart}\n",
                        unit="demo.service",
                        restartIfChanged=restart,
                    )
                ]
                self.deploy()
                self.manifest["etc"][0]["text"] += "# changed\n"
                self.native.calls.clear()
                self.deploy()
                self.assertEqual(len(self.systemctl("daemon-reload")), 1)
                self.assertEqual(
                    len(self.systemctl("restart"))
                    - len(
                        [c for c in self.systemctl("restart") if "nix-daemon" in c[2]]
                    ),
                    expected,
                )

    def test_core_and_a_group_keep_their_records_and_pending_work_apart(self):
        def declare(name):
            path = f"systemd/system/{name}"
            return {
                "etc": [entry(path, "[Service]\n", unit=name)],
                "units": [unit(name, triggers="t-1", reloads="r-1")],
            }

        self.manifest.update(declare("core.service"))
        group = {
            "group": "demo",
            "label": "Demo",
            "assets": None,
            "checks": [],
            "coreUnits": [],
            "serve": [],
            **declare("group.service"),
        }

        def converge_group():
            adapter = Group(group, self.files, self.native)
            adapter.withdraw_undeclared()
            adapter.converge()

        def state(owner):
            directory = self.root / STATE
            markers = [
                path
                for path in directory.glob("*.pending")
                if path.name.startswith("demo-") == (owner == "group-demo")
            ]
            receipt = directory / f"receipts/{owner}.json"

            return {path.name: path.read_text() for path in [receipt, *markers]}

        self.deploy()
        converge_group()
        for prefix in ("", "demo-"):
            unit_name = "group.service" if prefix else "core.service"
            for action in ("restart", "reload", "upgrade"):
                self.marker(f"{prefix}{action}-{unit_name}").write_text("")

            self.marker(f"{prefix}units").write_text("")

        core, demo = state("core"), state("group-demo")
        converge_group()
        self.assertEqual(state("core"), core)
        self.marker("demo-restart-group.service").write_text("")
        demo = state("group-demo")
        self.deploy()
        self.assertEqual(state("group-demo"), demo)

    def test_plan_lists_the_start_of_a_unit_that_changes_its_owner(self):
        empty = {
            "group": "demo",
            "label": "Demo",
            "assets": None,
            "checks": [],
            "coreUnits": [],
            "serve": [],
            "etc": [],
            "units": [],
        }
        owned = {**empty, "units": [unit("proxy.service", reloads="r-1")]}
        takeover = "~ enable and start proxy.service after its earlier owner"

        def deploy(core, group):
            """Plan and deploy both; return the lines about the unit."""
            self.manifest["units"] = core
            adapter = Group(group, self.files, self.native)
            changes = [f"{change.kind} {change.text}" for change in adapter.plan()]
            lines = [line for line in self.plan() + changes if "proxy.service" in line]
            Group(group, self.files, self.native).withdraw_undeclared()
            self.deploy()
            Group(group, self.files, self.native).converge()

            return [line for line in lines if "start" in line or "reload" in line]

        deploy([], owned)
        self.assertEqual(deploy([unit("proxy.service")], empty), [takeover])
        self.assertTrue(self.native.unit("proxy.service")["active"])
        self.assertEqual(deploy([], owned), [takeover])
        self.assertTrue(self.native.unit("proxy.service")["active"])
        # A unit that someone stopped has one start in the plan, not two.
        self.native.unit("proxy.service")["active"] = False
        self.assertEqual(deploy([unit("proxy.service")], empty), [takeover])

    def test_plan_lists_what_a_changed_unit_file_does_to_its_running_unit(self):
        name = "systemd/system/demo.service"
        restart = "~ restart demo.service (unit file changed)"
        reload = "~ reload demo.service (unit file changed)"
        cases = (
            ("restart", True, None, True, [restart]),
            ("reload", False, "r-1", True, [reload]),
            ("opted out", False, None, True, []),
            ("stopped", True, None, False, []),
        )
        for case, restarts, reloads, running, expected in cases:
            with self.subTest(case=case):
                self.manifest["units"] = [
                    unit("demo.service", start=False, reloads=reloads)
                ]
                self.manifest["etc"] = [
                    entry(
                        name,
                        "[Service]\n",
                        unit="demo.service",
                        restartIfChanged=restarts,
                    )
                ]
                self.deploy()
                self.native.unit("demo.service")["active"] = running
                self.manifest["etc"][0]["text"] += f"# {case}\n"
                listed = [
                    line
                    for line in self.plan()
                    if line.startswith(("~ restart demo", "~ reload demo"))
                ]
                self.assertEqual(listed, expected)

    def test_reload_triggers_reload_a_running_unit_and_never_restart_it(self):
        name = "systemd/system/demo.service"
        self.manifest["units"] = [unit("demo.service", reloads="r-1")]
        self.manifest["etc"] = [
            entry(name, "[Service]\n", unit="demo.service", restartIfChanged=False)
        ]
        self.deploy()
        self.assertEqual(self.native.reloads["demo.service"], 0)
        # A changed trigger reloads; a changed file reloads too.
        for change in ("triggers", "file"):
            with self.subTest(change=change):
                if change == "triggers":
                    self.manifest["units"][0]["reloads"] += "-new"
                    self.assertIn(
                        "~ reload demo.service (reload triggers changed)", self.plan()
                    )
                else:
                    self.manifest["etc"][0]["text"] += "# changed\n"

                before = self.native.reloads["demo.service"]
                self.deploy()
                self.assertEqual(self.native.reloads["demo.service"], before + 1)
                self.assertEqual(self.native.restarts["demo.service"], 0)
                self.deploy()
                self.assertEqual(self.native.reloads["demo.service"], before + 1)

        # A restart trigger restarts and applies the reload trigger with it.
        self.manifest["units"][0].update(triggers="t-1", reloads="r-2")
        self.deploy()
        self.assertEqual(self.native.restarts["demo.service"], 1)
        self.assertEqual(self.native.reloads["demo.service"], 2)

    def socket(self, name="demo.socket", accept=False, text="[Socket]\n"):
        """A running authored socket whose service runs; returns the service."""
        service = "demo@1.service" if accept else "demo.service"
        self.manifest["units"] = [unit(name)]
        self.manifest["etc"] = [entry(f"systemd/system/{name}", text, unit=name)]
        self.deploy()
        if accept:
            self.native.accepting.add(name)

        self.native.triggers[name] = [service]
        self.native.unit(service)["active"] = True

        return service

    def test_changed_socket_restarts_with_its_running_service(self):
        service = self.socket()
        self.manifest["etc"][0]["text"] += "# changed\n"
        self.deploy()
        self.assertTrue(self.native.unit("demo.socket")["active"])
        self.assertTrue(self.native.unit(service)["active"])
        self.assertFalse(self.marker("restart-demo.socket").exists())

    def test_changed_accepting_socket_restarts_and_keeps_its_connections(self):
        instance = self.socket(accept=True)
        self.manifest["etc"][0]["text"] += "# changed\n"
        self.deploy()
        self.assertEqual(self.native.restarts["demo.socket"], 1)
        self.assertTrue(self.native.unit(instance)["active"])

    def test_interrupted_socket_restart_starts_the_saved_service(self):
        service = self.socket()
        self.native.unit("demo.socket")["active"] = False
        self.native.unit(service)["active"] = False
        self.marker("restart-demo.socket").write_text(f'["{service}"]\n')
        self.deploy()
        self.assertTrue(self.native.unit("demo.socket")["active"])
        self.assertTrue(self.native.unit(service)["active"])
        self.assertEqual(self.native.restarts["demo.socket"], 0)
        self.assertFalse(self.marker("restart-demo.socket").exists())

    def test_withdrawn_socket_after_an_interrupted_restart(self):
        """The saved service starts again only beside a socket from before Forma."""
        marker = self.marker("restart-demo.socket")
        for before in (True, False):
            with self.subTest(before=before):
                socket = self.native.unit("demo.socket")
                service = self.native.unit("demo.service")
                socket.update(enabled=before, active=before)
                self.native.triggers["demo.socket"] = ["demo.service"]
                self.manifest["units"] = [unit("demo.socket", triggers="t-1")]
                self.deploy()
                # A restart that stopped after its stops.
                socket["active"] = service["active"] = False
                marker.write_text('["demo.service"]\n')
                self.manifest["units"] = []
                planned = "~ restart demo.socket, as before Forma" in self.plan()
                self.assertEqual(planned, before)
                self.deploy()
                self.assertEqual(socket, {"enabled": before, "active": before})
                self.assertEqual(service["active"], before)
                self.assertFalse(marker.exists())

    def test_withdrawn_authored_socket_after_an_interrupted_restart_stays_away(self):
        service = self.socket()
        self.native.unit("demo.socket")["active"] = False
        self.native.unit(service)["active"] = False
        self.marker("restart-demo.socket").write_text(f'["{service}"]\n')
        self.manifest["units"] = self.manifest["etc"] = []
        self.deploy()
        self.assertFalse(self.native.unit("demo.socket")["active"])
        self.assertFalse(self.marker("restart-demo.socket").exists())

    def test_plan_names_the_service_that_a_socket_restart_stops(self):
        self.socket()
        self.marker("restart-demo.socket").write_text("")
        self.assertIn("~ restart demo.socket and its service (pending)", self.plan())
        self.native.unit("demo.service")["active"] = False
        self.assertIn("~ restart demo.socket (pending)", self.plan())

    def test_changed_timer_and_path_restart_like_services(self):
        names = ("demo.timer", "demo.path")
        self.manifest["units"] = [unit(name) for name in names]
        self.manifest["etc"] = [
            entry(f"systemd/system/{name}", "[Unit]\n", unit=name) for name in names
        ]
        self.deploy()
        for item in self.manifest["etc"]:
            item["text"] += "# changed\n"

        self.deploy()
        for name in names:
            self.assertEqual(self.native.restarts[name], 1, name)

    def test_withdrawn_authored_unit_stops_before_its_file_goes(self):
        name = "systemd/system/demo.service"
        self.manifest["etc"] = [entry(name, "[Service]\n", unit="demo.service")]
        self.manifest["units"] = [unit("demo.service")]
        self.deploy()
        self.manifest["etc"] = []
        self.manifest["units"] = []
        self.native.calls.clear()
        self.deploy()
        self.assertEqual(
            self.native.unit("demo.service"), {"enabled": False, "active": False}
        )
        self.assertFalse(self.path(name).exists())
        self.assertLess(
            self.native.calls.index(("systemctl", "disable", "--now", "demo.service")),
            self.native.calls.index(("systemctl", "daemon-reload")),
        )

    def packet_filter(self, name, source=None):
        """Declare one unit that loads /etc/NAME.nft before the network.

        On failure it starts a unit that loads /etc/NAME-fallback.nft. With
        `source`, that file holds the text of the first unit.
        """
        service, fallback = f"{name}.service", f"{name}-fallback.service"
        text = (
            f"[Unit]\nBefore=network-pre.target\nOnFailure={fallback}\n"
            f"[Service]\nExecStart=nft -f /etc/{name}.nft\n"
        )
        if source is not None:
            source.write_text(text)

        # The fallback first: withdrawal must not follow the order of the entries.
        self.manifest["etc"] = [
            entry(f"{name}-fallback.nft", "table\n"),
            entry(f"{name}.nft", "table\n"),
            entry(
                f"systemd/system/{fallback}",
                f"[Service]\nExecStart=nft -f /etc/{name}-fallback.nft\n",
                unit=fallback,
            ),
            entry(
                f"systemd/system/{service}",
                text if source is None else None,
                unit=service,
                source=source and str(source),
            ),
        ]
        self.manifest["units"] = [
            {**unit(service, reloads="r-1"), "reloadFiles": [f"{name}.nft"]},
            {
                **unit(fallback, start=False, reloads="r-1"),
                "reloadFiles": [f"{name}-fallback.nft"],
            },
        ]

    def filter_files(self, name):
        """The files of `packet_filter` that exist."""
        return [
            path
            for path in (
                f"{name}.nft",
                f"{name}-fallback.nft",
                f"systemd/system/{name}.service",
                f"systemd/system/{name}-fallback.service",
            )
            if self.path(path).exists()
        ]

    def test_renamed_packet_filter_starts_before_the_old_one_stops(self):
        for old, new, source in (
            ("one", "two", None),
            ("two", "three", self.root / "three.service"),
        ):
            with self.subTest(source=source is not None):
                self.packet_filter(old)
                self.deploy()
                self.packet_filter(new, source)
                every = [len(self.filter_files(old)), 4]
                ordinary = f"after-{new}.service"
                self.manifest["etc"].append(
                    entry(f"systemd/system/{ordinary}", "[Service]\n", unit=ordinary)
                )
                self.manifest["units"].append(unit(ordinary))
                # The files of both filters when the new one starts and when the
                # old one stops, and which other units run then.
                seen: dict[str, list[int]] = {}
                running: list[bool] = []
                native = self.native.systemctl

                def systemctl(
                    rest,
                    old=old,
                    new=new,
                    ordinary=ordinary,
                    native=native,
                    seen=seen,
                    running=running,
                ):
                    files = [len(self.filter_files(name)) for name in (old, new)]
                    if rest == ["start", f"{new}.service"]:
                        seen["start"] = files
                    elif rest == ["disable", "--now", f"{old}.service"]:
                        seen["stop"] = files
                        running += [
                            self.native.unit(name)["active"]
                            for name in (f"{new}.service", ordinary)
                        ]

                    return native(rest)

                self.native.calls.clear()
                with patch.object(self.native, "systemctl", systemctl):
                    self.deploy()

                self.assertEqual(seen, {"start": every, "stop": every})
                self.assertEqual(running, [True, False])
                self.assertTrue(self.native.unit(ordinary)["active"])
                self.assertLess(
                    self.native.calls.index(("systemctl", "daemon-reload")),
                    self.native.calls.index(("systemctl", "start", f"{new}.service")),
                )
                self.assertEqual(self.filter_files(old), [])
                self.native.calls.clear()
                self.deploy()
                self.assertFalse(self.systemctl("daemon-reload"))

    def test_packet_filter_that_does_not_start_leaves_the_old_one(self):
        self.packet_filter("old")
        self.deploy()
        self.packet_filter("new")
        self.native.stay_inactive.add("new.service")
        with self.assertRaisesRegex(Conflict, "old.service stays"):
            self.deploy()

        self.assertEqual(
            self.native.unit("old.service"), {"enabled": True, "active": True}
        )
        self.assertEqual(len(self.filter_files("old")), 4)
        # The fallback would block each new connection beside the old filter,
        # and an enabled unit would load it again at each boot.
        stopped = {"enabled": False, "active": False}
        self.assertEqual(self.native.unit("new.service"), stopped)
        self.assertEqual(self.native.starts["new-fallback.service"], 1)
        self.assertEqual(self.native.unit("new-fallback.service"), stopped)
        self.native.stay_inactive.clear()
        self.deploy()
        self.assertEqual(
            self.native.unit("new.service"), {"enabled": True, "active": True}
        )
        self.assertEqual(self.filter_files("old"), [])
        core = self.deploy()
        self.assertEqual((core.updates, core.actions), (0, 0))

    def test_packet_filter_that_does_not_start_fails_closed_without_an_old_one(self):
        ordinary = "ordinary.service"
        self.manifest["etc"] = [
            entry(f"systemd/system/{ordinary}", "[Service]\n", unit=ordinary)
        ]
        self.manifest["units"] = [unit(ordinary)]
        self.deploy()
        self.native.stay_inactive |= {"first.service", "second.service"}
        # A withdrawn unit that is no filter, then a filter that does not run.
        for name in ("first", "second"):
            with self.subTest(name=name):
                self.packet_filter(name)
                with self.assertRaises(Conflict):
                    self.deploy()

                self.assertEqual(
                    self.native.unit(f"{name}.service"),
                    {"enabled": True, "active": False},
                )
                self.assertTrue(self.native.unit(f"{name}-fallback.service")["active"])

    def test_drop_in_only_writes_reloads_and_withdraws_its_file(self):
        name = "systemd/system/getty@tty1.service.d/overrides.conf"
        dropin = entry(name, "[Service]\n", unit="getty@tty1.service", dropin=True)
        self.manifest["etc"] = [dropin]
        self.deploy()
        dropin["text"] += "# changed\n"
        self.deploy()
        self.manifest["etc"] = []
        self.deploy()
        self.assertFalse(self.path(name).exists())
        self.assertEqual(len(self.systemctl("daemon-reload")), 3)
        self.assertFalse(
            any(
                "getty@tty1.service" in call
                for call in self.native.calls
                if call[1] != "daemon-reload"
            )
        )
        self.assertEqual(list((self.root / STATE).glob("*.pending")), [])

    def test_plan_of_a_new_authored_unit_starts_it_without_a_conflict(self):
        self.manifest["etc"] = [
            entry("systemd/system/demo.service", "[Service]\n", unit="demo.service")
        ]
        self.manifest["units"] = [unit("demo.service")]
        self.native.unknown.add("demo.service")
        lines = self.plan()
        self.assertIn("+ /etc/systemd/system/demo.service", lines)
        self.assertIn("+ enable and start demo.service", lines)
        self.assertFalse(any(line.startswith("!") for line in lines), lines)

    def test_withdrawn_packaged_unit_returns_to_its_state_before_forma(self):
        self.native.unit("before.service").update(enabled=True, active=True)
        self.manifest["units"] = [
            unit("NetworkManager.service"),
            unit("before.service"),
        ]
        self.deploy()
        self.assertEqual(
            self.native.unit("NetworkManager.service"),
            {"enabled": True, "active": True},
        )
        self.manifest["units"] = []
        self.assertIn("~ disable NetworkManager.service, as before Forma", self.plan())
        self.assertIn("~ stop NetworkManager.service, as before Forma", self.plan())
        self.deploy()
        self.assertEqual(
            self.native.unit("NetworkManager.service"),
            {"enabled": False, "active": False},
        )
        # A unit that ran before Forma keeps running.
        self.assertEqual(
            self.native.unit("before.service"), {"enabled": True, "active": True}
        )

    def test_withdrawn_running_packaged_unit_reloads_after_its_files_go(self):
        name = "ssh/sshd_config.d/00-nix-config.conf"
        seen: list[bool] = []
        systemctl = self.native.systemctl

        def record(rest):
            if rest[0] == "reload":
                seen.append(self.path(name).exists())

            return systemctl(rest)

        self.native.systemctl = record
        for withdrawal in ("deploy", "uninstall"):
            with self.subTest(withdrawal=withdrawal):
                seen.clear()
                self.native.unit("sshd.service").update(enabled=True, active=True)
                self.native.unit("plain.service").update(enabled=True, active=True)
                self.manifest["etc"] = [entry(name, "Port 2222\n")]
                self.manifest["units"] = [
                    unit("sshd.service", reloads="r-1"),
                    unit("plain.service"),
                ]
                self.deploy()
                seen.clear()
                self.manifest["etc"] = []
                self.manifest["units"] = []
                if withdrawal == "deploy":
                    self.assertIn("~ reload sshd.service, as before Forma", self.plan())
                    self.deploy()
                else:
                    self.core().purge()

                # Reloaded once, after the drop-in went; never stopped.
                self.assertEqual(seen, [False])
                self.assertEqual(
                    self.native.unit("sshd.service"), {"enabled": True, "active": True}
                )
                self.assertEqual(self.native.reloads["plain.service"], 0)
                self.assertEqual(self.native.restarts["plain.service"], 0)
                self.assertEqual(self.native.restarts["sshd.service"], 0)
                self.deploy()
                self.assertEqual(seen, [False])

    def test_withdrawn_running_packaged_unit_restarts_after_its_files_go(self):
        name = "before.conf.d/60-nix-config.conf"
        seen: list[bool] = []
        systemctl = self.native.systemctl

        def record(rest):
            if rest[0] == "restart" and rest[1] == "before.service":
                seen.append(self.path(name).exists())

            return systemctl(rest)

        self.native.systemctl = record
        for withdrawal in ("deploy", "uninstall"):
            with self.subTest(withdrawal=withdrawal):
                self.native.unit("before.service").update(enabled=True, active=True)
                self.manifest["etc"] = [entry(name, "[Demo]\n")]
                self.manifest["units"] = [
                    unit("before.service", triggers="t-1", reloads="r-1")
                ]
                self.deploy()
                seen.clear()
                self.manifest["etc"] = []
                self.manifest["units"] = []
                if withdrawal == "deploy":
                    self.assertIn(
                        "~ restart before.service, as before Forma", self.plan()
                    )
                    self.deploy()
                else:
                    self.core().purge()

                # Restarted once, after the drop-in went; never stopped.
                self.assertEqual(seen, [False])
                self.assertEqual(self.native.reloads["before.service"], 0)
                self.assertEqual(
                    self.native.unit("before.service"),
                    {"enabled": True, "active": True},
                )
                self.deploy()
                self.assertEqual(seen, [False])

    def test_withdrawn_restart_repeats_only_when_it_did_not_happen(self):
        """A restart that ends the run took place; one that fails did not."""
        restart = ("systemctl", "restart", "before.service")
        run = self.native.run

        def ends(*args, **kwargs):
            result = run(*args, **kwargs)
            if args == restart:
                raise SystemExit(129)

            return result

        def fails(*args, **kwargs):
            if args == restart:
                raise Conflict("injected native failure")

            return run(*args, **kwargs)

        for effect, error, repeats in ((ends, SystemExit, 0), (fails, Conflict, 1)):
            with self.subTest(effect=effect.__name__):
                self.native.unit("before.service").update(enabled=True, active=True)
                self.manifest["units"] = [unit("before.service", triggers="t-1")]
                self.deploy()
                self.manifest["units"] = []
                with (
                    patch.object(self.native, "run", side_effect=effect),
                    self.assertRaises(error),
                ):
                    self.deploy()

                self.native.calls.clear()
                self.deploy()
                self.assertEqual(self.native.calls.count(restart), repeats)
                self.assertEqual(list((self.root / STATE).glob("*.pending")), [])

    def test_withdrawn_remote_access_unit_keeps_running_without_a_restart(self):
        """A restart of the network that carries the session ends the run."""
        for name, withdrawal in itertools.product(
            ("NetworkManager.service", "tailscaled.service"), ("deploy", "uninstall")
        ):
            with self.subTest(name=name, withdrawal=withdrawal):
                self.output.truncate(0)
                self.output.seek(0)
                self.native.unit(name).update(enabled=True, active=True)
                self.manifest["units"] = [unit(name, triggers="1")]
                self.deploy()
                self.native.calls.clear()
                self.manifest["units"] = []
                if withdrawal == "deploy":
                    self.assertIn(
                        f"- {name} keeps its withdrawn configuration "
                        "until its next restart",
                        self.plan(),
                    )
                    self.deploy()
                else:
                    self.core().purge()

                self.assertFalse(
                    [
                        call
                        for call in self.systemctl("restart", "stop", "disable")
                        if name in call
                    ]
                )
                self.assertIn(
                    f"{name} keeps its withdrawn configuration",
                    self.output.getvalue(),
                )
                self.assertFalse([line for line in self.plan() if name in line])

    def test_withdrawn_unit_that_stops_is_never_reloaded_or_restarted(self):
        authored = "systemd/system/demo.service"
        self.manifest["etc"] = [entry(authored, "[Service]\n", unit="demo.service")]
        # demo.service is authored; started.service did not run before Forma.
        self.manifest["units"] = [
            unit("demo.service", triggers="t-1", reloads="r-1"),
            unit("started.service", triggers="t-1", reloads="r-1"),
        ]
        self.deploy()
        self.manifest["etc"] = []
        self.manifest["units"] = []
        lines = self.plan()
        self.assertFalse(
            [line for line in lines if line.startswith(("~ reload", "~ restart"))],
            lines,
        )
        self.deploy()
        self.assertEqual(self.native.reloads["demo.service"], 0)
        self.assertEqual(self.native.reloads["started.service"], 0)
        self.assertEqual(self.native.restarts["demo.service"], 0)
        self.assertEqual(self.native.restarts["started.service"], 0)
        self.assertFalse(self.native.unit("started.service")["active"])

    def runtime_state(self):
        """The runtime records other than the packaged units of the base manifest."""
        return {
            key: value
            for key, value in self.receipt()["state"].items()
            if value["kind"] != "unit"
        }

    def bare(self):
        """A manifest without runtime state, so a test declares only its own."""
        self.manifest.update(
            groups=[], fileCapabilities=[], sysctl={}, kernelModules=[]
        )
        self.manifest["repository"] = None

    def test_withdrawn_repository_drops_its_include_then_its_file(self):
        self.manifest = copy.deepcopy(MANIFEST)
        self.deploy()
        self.manifest["repository"] = None
        self.deploy()
        self.assertNotIn(INCLUDE, (self.root / "etc/pacman.conf").read_text())
        self.assertFalse(
            (self.root / "etc/pacman.d/nix-config-lizardbyte.conf").exists()
        )
        self.assertNotIn("repository:lizardbyte", self.runtime_state())

    def test_runtime_changes_are_recorded_before_they_happen(self):
        self.bare()
        self.manifest.update(groups=["i2c"], sysctl={"net.ipv4.ip_forward": "1"})
        for command in (("gpasswd",), ("sysctl", "-w")):
            with self.subTest(command):
                self.native.fail = command
                with self.assertRaises(Conflict):
                    self.deploy()

        self.native.fail = None
        self.assertEqual(
            set(self.runtime_state()), {"group:i2c", "sysctl:net.ipv4.ip_forward"}
        )
        self.bare()
        self.deploy()  # The value never changed: no false drift, nothing to revert.
        self.assertEqual(self.runtime_state(), {})

    def test_reset_or_missing_sysctl_key_is_not_drift(self):
        self.bare()
        self.manifest["sysctl"] = {"net.ipv4.ip_forward": "1"}
        self.deploy()
        self.existing("sysctl.d/10-boot.conf", "net.ipv4.ip_forward = 2\n")
        self.native.sysctl["net.ipv4.ip_forward"] = "2"  # A reboot applied the files.
        self.bare()
        self.deploy()
        self.assertEqual(self.runtime_state(), {})

    def test_withdrawn_group_that_forma_added_goes_and_wheel_stays(self):
        self.bare()
        self.native.groups = {"audio"}
        self.manifest["groups"] = ["wheel", "i2c", "audio"]
        self.deploy()
        self.assertEqual(set(self.runtime_state()), {"group:i2c", "group:wheel"})
        self.manifest["groups"] = []
        removals = [line for line in self.plan() if "from group" in line]
        self.assertEqual(removals, ["~ remove tester from group i2c"])
        self.deploy()
        self.assertEqual(self.native.groups, {"wheel", "audio"})
        self.assertEqual(self.runtime_state(), {})

    def test_withdrawn_capability_is_cleared_or_dropped_with_a_new_binary(self):
        self.bare()
        self.manifest["fileCapabilities"] = MANIFEST["fileCapabilities"]
        self.deploy()
        self.manifest["fileCapabilities"] = []
        self.deploy()
        self.assertEqual(self.native.capabilities, {})
        self.manifest["fileCapabilities"] = MANIFEST["fileCapabilities"]
        self.deploy()
        self.native.capabilities.clear()  # A package upgrade replaced the binary.
        self.manifest["fileCapabilities"] = []
        self.native.calls.clear()
        self.deploy()
        self.assertFalse(
            any(call[:2] == ("setcap", "-r") for call in self.native.calls)
        )
        self.assertEqual(self.runtime_state(), {})

    def test_changed_capability_stops_and_names_forget(self):
        self.bare()
        self.manifest["fileCapabilities"] = MANIFEST["fileCapabilities"]
        self.deploy()
        self.native.capabilities["/usr/bin/sunshine"] = "cap_net_admin=p"
        self.manifest["fileCapabilities"] = []
        with self.assertRaisesRegex(
            Conflict, "forma forget capability:/usr/bin/sunshine"
        ):
            self.core().preflight()

    def test_withdrawn_sysctl_key_takes_the_remaining_files_or_its_old_value(self):
        self.bare()
        self.manifest["sysctl"] = {"net.ipv4.ip_forward": "1", "vm.swappiness": "10"}
        self.native.sysctl.update({"net.ipv4.ip_forward": "0", "vm.swappiness": "60"})
        self.deploy()
        self.existing("sysctl.d/10-operator.conf", "vm.swappiness = 30\n")
        self.manifest["sysctl"] = {}
        self.deploy()
        self.assertEqual(self.native.sysctl["net.ipv4.ip_forward"], "0")
        self.assertEqual(self.native.sysctl["vm.swappiness"], "30")
        self.assertEqual(self.runtime_state(), {})

    def test_changed_sysctl_value_stops_and_names_forget(self):
        self.bare()
        self.manifest["sysctl"] = {"net.ipv4.ip_forward": "1"}
        self.deploy()
        self.native.sysctl["net.ipv4.ip_forward"] = "5"
        self.manifest["sysctl"] = {}
        with self.assertRaisesRegex(
            Conflict, "forma forget sysctl:net.ipv4.ip_forward"
        ):
            self.core().preflight()

    def test_withdrawn_module_unloads_unless_in_use(self):
        self.bare()
        self.manifest["kernelModules"] = ["br_netfilter", "veth"]
        self.deploy()
        (self.root / "sys/module/veth/refcnt").write_text("2\n")
        self.manifest["kernelModules"] = []
        self.deploy()
        self.assertFalse((self.root / "sys/module/br_netfilter").exists())
        self.assertTrue((self.root / "sys/module/veth").exists())
        self.assertIn("veth stays loaded until reboot", self.output.getvalue())
        self.assertEqual(set(self.runtime_state()), {"module:veth"})
        (self.root / "sys/module/veth/refcnt").unlink()
        (self.root / "sys/module/veth").rmdir()  # The host rebooted.
        self.deploy()
        self.assertEqual(self.runtime_state(), {})

    def test_plan_names_runtime_withdrawals(self):
        self.manifest = copy.deepcopy(MANIFEST)
        self.manifest["etc"] = []
        self.deploy()
        self.bare()
        lines = self.plan()
        for expected in (
            "~ remove tester from group i2c",
            "~ clear cap_sys_admin=p on /usr/bin/sunshine",
            "~ sysctl net.ipv4.ip_forward: 1 -> 0",
            "~ unload kernel module br_netfilter",
            "~ remove repository lizardbyte",
        ):
            self.assertIn(expected, lines)

    def extension(self, manifest="/nix/store/b-arch-babu.json", purge=True):
        return {
            "name": "babu",
            "adapter": "/nix/store/a-babu/adapter.py",
            "manifest": manifest,
            "python": "/nix/store/c-python/bin/python3",
            "purge": purge,
        }

    def root_link(self, kind):
        link = self.root / f"nix/var/nix/gcroots/nix-config/babu-{kind}"
        return os.readlink(link) if link.is_symlink() else None

    def test_extension_is_recorded_with_roots_that_follow_the_generation(self):
        self.manifest["extensions"] = [self.extension()]
        self.deploy()
        self.assertEqual(self.root_link("manifest"), "/nix/store/b-arch-babu.json")
        self.assertEqual(self.root_link("adapter"), "/nix/store/a-babu/adapter.py")
        self.assertEqual(self.root_link("python"), "/nix/store/c-python/bin/python3")
        self.manifest["extensions"] = [self.extension("/nix/store/d-arch-babu.json")]
        self.deploy()
        self.assertEqual(self.root_link("manifest"), "/nix/store/d-arch-babu.json")

    def test_withdrawn_extension_runs_its_recorded_purge_then_goes(self):
        for purge in (True, False):
            with self.subTest(purge=purge):
                self.manifest["extensions"] = [self.extension(purge=purge)]
                self.deploy()
                self.manifest["extensions"] = []
                self.native.calls.clear()
                self.deploy()
                hook = (
                    "env",
                    "/nix/store/c-python/bin/python3",
                    "/nix/store/a-babu/adapter.py",
                    "/nix/store/b-arch-babu.json",
                    "purge",
                )
                self.assertEqual(hook in self.native.calls, purge)
                self.assertIsNone(self.root_link("manifest"))
                self.assertNotIn("extension:babu", self.runtime_state())

    def test_failed_extension_purge_keeps_its_record_and_names_forget(self):
        self.manifest["extensions"] = [self.extension()]
        self.deploy()
        self.manifest["extensions"] = []
        self.native.fail_extension = True
        with self.assertRaisesRegex(Conflict, "forma forget extension:babu"):
            self.deploy()

        self.assertIn("extension:babu", self.runtime_state())
        with self.assertRaisesRegex(Conflict, "forma forget extension:babu"):
            self.deploy()

        self.manifest["forget"] = "extension:babu"
        self.core().forget()
        self.assertIsNone(self.root_link("adapter"))
        self.assertNotIn("extension:babu", self.runtime_state())

    def test_purge_removes_extension_roots(self):
        self.manifest["extensions"] = [self.extension(purge=False)]
        self.deploy()
        self.core().purge()
        self.assertIsNone(self.root_link("python"))

    def test_plan_reverts_a_key_that_forma_s_own_sysctl_file_still_sets(self):
        self.bare()
        self.manifest["sysctl"] = {"net.ipv4.ip_forward": "1"}
        self.manifest["etc"] = [
            entry("sysctl.d/99-nix-config.conf", "net.ipv4.ip_forward = 1\n")
        ]
        self.deploy()
        self.manifest["sysctl"] = {}
        self.manifest["etc"] = [entry("sysctl.d/99-nix-config.conf", "")]
        self.assertIn("~ sysctl net.ipv4.ip_forward: 1 -> 0", self.plan())

    def test_plan_names_the_hook_of_a_removed_extension(self):
        self.manifest["extensions"] = [self.extension()]
        self.deploy()
        self.manifest["extensions"] = []
        self.assertIn("~ run the purge phase of removed extension babu", self.plan())

    def test_forget_drops_only_the_record_and_its_original(self):
        self.existing("hosts", "operator\n")
        self.manifest["etc"] = [entry("hosts", "forma\n")]
        self.deploy()
        self.path("hosts").write_text("edited\n")
        self.manifest["etc"] = []
        self.manifest["forget"] = "file:hosts"
        self.core().forget()
        self.assertEqual(self.path("hosts").read_text(), "edited\n")
        self.assertEqual(self.receipt()["records"], {})
        self.assertFalse(self.original("hosts").exists())
        del self.manifest["forget"]
        self.deploy()
        self.assertEqual(self.path("hosts").read_text(), "edited\n")

    def test_forget_of_an_unknown_record_fails_without_change(self):
        self.manifest["etc"] = [entry("new.conf", "x\n")]
        self.deploy()
        before = self.receipt()
        for record in ("file:other.conf", "group:wheel", "new.conf"):
            with self.subTest(record):
                self.manifest["forget"] = record
                with self.assertRaises(Conflict):
                    self.core().forget()

                self.assertEqual(self.receipt(), before)

    def test_purge_stops_on_drift_before_any_change(self):
        self.manifest["etc"] = [entry("new.conf", "x\n")]
        self.deploy()
        self.path("new.conf").write_text("edited\n")
        nix = (self.root / "etc/nix/nix.conf").read_text()
        with self.assertRaisesRegex(Conflict, "forma forget file:new.conf"):
            self.core().purge()

        self.assertEqual((self.root / "etc/nix/nix.conf").read_text(), nix)
        self.assertTrue((self.root / STATE / "receipts/core.json").exists())


BLOB = b"\x00binary\xff\xfe\n"


class BinaryAndLinkTests(EtcHarness):
    """source entries copy bytes; target entries are symlinks that Forma never follows."""

    def setUp(self):
        super().setUp()
        self.store = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.store / "blob").write_bytes(BLOB)

    def blob(self, name="blob.bin", **options):
        return entry(name, None, source=str(self.store / "blob"), **options)

    def link(self, name, target, **options):
        return entry(name, None, target=target, **options)

    def test_binary_source_is_copied_byte_identical_and_repeat_is_quiet(self):
        self.manifest["etc"] = [self.blob(mode="0600")]
        self.deploy()
        self.assertEqual(self.path("blob.bin").read_bytes(), BLOB)
        self.assertEqual(self.path("blob.bin").stat().st_mode & 0o777, 0o600)
        before = self.snapshot()
        self.assertIn("= /etc/blob.bin", self.plan())
        self.deploy()
        self.assertEqual(self.snapshot(), before)

    def test_adopted_binary_original_is_restored_byte_identical(self):
        self.path("blob.bin").write_bytes(b"\x00old\xff")
        self.path("blob.bin").chmod(0o600)
        self.manifest["etc"] = [self.blob()]
        self.deploy()
        self.assertEqual(self.path("blob.bin").read_bytes(), BLOB)
        self.manifest["etc"] = []
        self.deploy()
        self.assertEqual(self.path("blob.bin").read_bytes(), b"\x00old\xff")
        self.assertEqual(self.path("blob.bin").stat().st_mode & 0o777, 0o600)

    def test_target_entry_links_without_following_and_withdraws(self):
        (self.root / "srv").mkdir()
        self.manifest["etc"] = [
            self.link("dangling", "/missing/file"),
            self.link("directory", "/srv"),
        ]
        self.deploy()
        self.assertEqual(os.readlink(self.path("dangling")), "/missing/file")
        self.assertEqual(os.readlink(self.path("directory")), "/srv")
        self.assertIn("= /etc/dangling", self.plan())
        self.deploy()
        self.assertIn("Core converged: 0 files updated", self.output.getvalue())
        self.manifest["etc"] = []
        self.deploy()
        self.assertFalse(os.path.lexists(self.path("dangling")))
        self.assertFalse(os.path.lexists(self.path("directory")))
        self.assertTrue((self.root / "srv").is_dir())

    def test_changed_link_is_restored_and_a_changed_withdrawn_link_stops(self):
        self.manifest["etc"] = [self.link("zone", "/usr/share/zoneinfo/UTC")]
        self.deploy()
        self.path("zone").unlink()
        self.path("zone").symlink_to("/elsewhere")
        self.assertIn("~ /etc/zone (drifted, overwrite)", self.plan())
        self.deploy()
        self.assertEqual(os.readlink(self.path("zone")), "/usr/share/zoneinfo/UTC")
        # A file with the link's mode and bytes is still not that link.
        self.path("zone").unlink()
        self.path("zone").write_text("/usr/share/zoneinfo/UTC")
        self.path("zone").chmod(0o777)
        self.assertIn("~ /etc/zone (drifted, overwrite)", self.plan())
        self.deploy()
        self.path("zone").unlink()
        self.path("zone").symlink_to("/elsewhere")
        self.manifest["etc"] = []
        with self.assertRaisesRegex(Conflict, "forma forget file:zone"):
            self.core().preflight()

    def test_existing_links_need_adopt_and_come_back(self):
        self.path("resolv.conf").symlink_to("../run/systemd/resolve/stub-resolv.conf")
        self.manifest["etc"] = [
            entry("resolv.conf", "nameserver 1.1.1.1\n", adopt=False)
        ]
        with self.assertRaisesRegex(Conflict, "set adopt = true"):
            self.core().preflight()

        self.manifest["etc"] = [
            self.link(
                "resolv.conf", "/run/systemd/resolve/stub-resolv.conf", adopt=False
            )
        ]
        with self.assertRaisesRegex(Conflict, "set adopt = true"):
            self.core().preflight()

        self.manifest["etc"] = [entry("resolv.conf", "nameserver 1.1.1.1\n")]
        self.existing("hosts", "operator\n")
        self.manifest["etc"].append(self.link("hosts", "/srv/hosts"))
        self.deploy()
        self.assertEqual(self.path("resolv.conf").read_text(), "nameserver 1.1.1.1\n")
        self.assertEqual(os.readlink(self.path("hosts")), "/srv/hosts")
        self.manifest["etc"] = []
        self.deploy()
        self.assertEqual(
            os.readlink(self.path("resolv.conf")),
            "../run/systemd/resolve/stub-resolv.conf",
        )
        self.assertFalse(self.path("hosts").is_symlink())
        self.assertEqual(self.path("hosts").read_text(), "operator\n")

    def test_lost_receipt_identical_source_and_link_are_forma_s(self):
        self.manifest["etc"] = [
            self.blob(),
            self.link("zone", "/usr/share/zoneinfo/UTC"),
        ]
        self.deploy()
        (self.root / STATE / "receipts/core.json").unlink()
        lines = self.plan()
        self.assertIn("~ /etc/blob.bin (adopt as Forma's)", lines)
        self.assertIn("~ /etc/zone (adopt as Forma's)", lines)
        self.deploy()
        self.manifest["etc"] = []
        self.deploy()
        self.assertFalse(os.path.lexists(self.path("blob.bin")))
        self.assertFalse(os.path.lexists(self.path("zone")))

    def test_interrupted_link_write_is_recorded_on_the_next_run(self):
        self.manifest["etc"] = [self.link("zone", "/usr/share/zoneinfo/UTC")]
        self.deploy()
        receipt = self.receipt()
        record = receipt["records"].pop("file:zone")
        (self.root / STATE / "receipts/core.json").write_text(json.dumps(receipt))
        (self.root / STATE / "receipts/core.intent").write_text(
            json.dumps({"op": "write", "key": "file:zone", "record": record})
        )
        self.core().preflight()
        self.deploy()
        self.assertEqual(self.receipt()["records"]["file:zone"], record)

    def test_paths_that_are_neither_file_nor_link_stop_preflight(self):
        self.path("dir.conf").mkdir()
        self.manifest["etc"] = [entry("dir.conf", "x\n")]
        with self.assertRaisesRegex(
            Conflict, "/etc/dir.conf is not a regular file or symlink"
        ):
            self.core().preflight()

        self.manifest["etc"] = [entry("fifo.conf", "x\n")]
        self.deploy()
        self.path("fifo.conf").unlink()
        os.mkfifo(self.path("fifo.conf"))
        self.manifest["etc"] = []
        with self.assertRaisesRegex(
            Conflict, "/etc/fifo.conf is not a regular file or symlink"
        ):
            self.core().preflight()

    def test_target_that_resolves_into_the_store_stops_preflight(self):
        (self.root / "nix/store/abc-x").mkdir(parents=True)
        (self.root / "usr/share").mkdir(parents=True)
        (self.root / "usr/share/profile").symlink_to(self.root / "nix/store/abc-x")
        self.manifest["etc"] = [self.link("profile", "/usr/share/profile")]
        with self.assertRaisesRegex(
            Conflict, "/etc/profile.*resolves into the Nix store"
        ):
            self.core().preflight()

        # A recorded entry is checked too.
        self.manifest["etc"] = [self.link("profile", "/srv")]
        self.deploy()
        self.manifest["etc"] = [self.link("profile", "/usr/share/profile")]
        with self.assertRaisesRegex(
            Conflict, "/etc/profile.*resolves into the Nix store"
        ):
            self.core().preflight()

    def test_saved_original_without_content_stops_withdrawal(self):
        self.existing("hosts", "operator\n")
        self.manifest["etc"] = [entry("hosts", "forma\n")]
        self.deploy()
        saved = json.loads(self.original("hosts").read_text())
        del saved["text"]
        self.original("hosts").write_text(json.dumps(saved))
        self.manifest["etc"] = []
        with self.assertRaisesRegex(
            Conflict, "saved original of /etc/hosts is invalid"
        ):
            self.deploy()

        self.assertEqual(self.path("hosts").read_text(), "forma\n")


class ServiceAccountTests(EtcHarness):
    """System accounts and groups through systemd-sysusers; withdrawal disables accounts."""

    def setUp(self):
        super().setUp()
        gid = os.getgid()
        (self.root / "etc/passwd").write_text("root:x:0:0::/root:/bin/bash\n")
        (self.root / "etc/group").write_text(f"root:x:{gid}:\n")
        self.declare()

    def declare(self, *names):
        names = names or ("svc",)
        self.manifest["systemGroups"] = list(names)
        self.manifest["systemUsers"] = [
            {"name": name, "group": name, "description": "Demo", "home": f"/srv/{name}"}
            for name in names
        ]

    def has(self, database, name):
        lines = (self.root / "etc" / database).read_text().splitlines()
        return any(line.split(":")[0] == name for line in lines)

    def entry_of(self, database, name):
        for line in (self.root / "etc" / database).read_text().splitlines():
            if line.split(":")[0] == name:
                return line.split(":")

        self.fail(f"{name} is not in /etc/{database}")

    def records(self):
        return {
            key: value
            for key, value in self.receipt()["state"].items()
            if value["kind"] in ("account", "system-group")
        }

    def test_declared_accounts_are_created_with_sysusers_only_from_forma_s_file(self):
        self.deploy()
        user, group = self.entry_of("passwd", "svc"), self.entry_of("group", "svc")
        self.assertLess(int(user[2]), 1000)
        self.assertEqual(user[3], group[2])
        self.assertEqual(user[4:7], ["Demo", "/srv/svc", "/usr/bin/nologin"])
        self.assertEqual(self.native.sysusers, [["/etc/sysusers.d/60-nix-config.conf"]])
        self.assertEqual(
            self.records(),
            {
                "account:svc": {
                    "kind": "account",
                    "name": "svc",
                    "created": True,
                    "id": int(user[2]),
                },
                "system-group:svc": {
                    "kind": "system-group",
                    "name": "svc",
                    "created": True,
                    "id": int(group[2]),
                },
            },
        )
        self.deploy()
        self.assertEqual(len(self.native.sysusers), 1)

    def test_plan_lists_creations_adoptions_and_kept_withdrawals(self):
        lines = self.plan()
        self.assertIn("+ system group svc", lines)
        self.assertIn("+ system account svc", lines)
        self.deploy()
        self.assertFalse([line for line in self.plan() if "system " in line])
        self.declare("svc", "old")
        (self.root / "etc/group").write_text(
            self.path("group").read_text() + "old:x:500:\n"
        )
        (self.root / "etc/passwd").write_text(
            self.path("passwd").read_text()
            + "old:x:500:500:Demo:/srv/old:/usr/bin/nologin\n"
        )
        lines = self.plan()
        self.assertIn("~ adopt system account old", lines)
        self.assertIn("~ adopt system group old", lines)
        self.manifest["systemUsers"] = []
        self.manifest["systemGroups"] = []
        self.deploy()
        self.manifest["systemUsers"] = []
        lines = self.plan()
        self.assertFalse([line for line in lines if "system " in line])
        self.declare()
        self.deploy()
        self.manifest["systemUsers"] = []
        self.manifest["systemGroups"] = []
        lines = self.plan()
        self.assertIn("~ disable system account svc (kept)", lines)
        self.assertIn("~ stop managing system group svc (kept)", lines)

    def test_machine_without_declarations_has_no_sysusers_file(self):
        self.manifest["systemUsers"] = []
        self.manifest["systemGroups"] = []
        self.deploy()
        self.assertFalse(self.path("sysusers.d/60-nix-config.conf").exists())
        self.assertEqual(self.native.sysusers, [])
        self.assertFalse([line for line in self.plan() if "sysusers" in line])

    def test_existing_accounts_are_adopted_or_refused(self):
        group = self.path("group").read_text()
        (self.root / "etc/group").write_text(group + "svc:x:500:\nnogroup:x:65534:\n")
        (self.root / "etc/passwd").write_text(
            "root:x:0:0::/root:/bin/bash\nsvc:x:500:500::/:/usr/bin/nologin\n"
            "nobody:x:65534:65534::/:/usr/bin/nologin\n"
        )
        self.manifest["systemGroups"] = ["svc", "nogroup"]
        self.manifest["systemUsers"] = [
            {"name": "svc", "group": "svc", "description": "", "home": "/"},
            {"name": "nobody", "group": "nogroup", "description": "", "home": "/"},
        ]
        self.deploy()
        self.assertFalse(self.records()["account:svc"]["created"])
        self.assertFalse(self.records()["account:nobody"]["created"])
        self.assertEqual(self.native.sysusers, [["/etc/sysusers.d/60-nix-config.conf"]])
        # A recorded account keeps its record when login.defs lowers the limit.
        (self.root / "etc/login.defs").write_text("SYS_UID_MAX 400\nSYS_GID_MAX 400\n")
        self.deploy()
        (self.root / "etc/login.defs").unlink()
        base_passwd = self.path("passwd").read_text()
        base_group = self.path("group").read_text()
        # Each case trips one check: the UID limit, the GID limit, the group.
        cases = {
            "UID 1000, which is not a system ID": (
                "human:x:1000:500::/home/human:/bin/bash\n",
                "",
                "human",
                "svc",
            ),
            "GID 1000, which is not a system ID": (
                "",
                "people:x:1000:\n",
                "",
                "people",
            ),
            "other has another primary group": (
                "other:x:600:65534::/:/usr/bin/nologin\n",
                "",
                "other",
                "svc",
            ),
        }
        for message, (passwd, groups, name, primary) in cases.items():
            with self.subTest(message):
                (self.root / "etc/passwd").write_text(base_passwd + passwd)
                (self.root / "etc/group").write_text(base_group + groups)
                self.manifest["systemGroups"] = sorted({primary, "nogroup"})
                self.manifest["systemUsers"] = (
                    [{"name": name, "group": primary, "description": "", "home": "/"}]
                    if name
                    else []
                )
                with self.assertRaisesRegex(Conflict, message):
                    self.core().preflight()

    def test_existing_account_with_other_fields_stops_preflight(self):
        (self.root / "etc/group").write_text(
            self.path("group").read_text() + "svc:x:500:\n"
        )
        matching = "svc:x:500:500:Demo:/srv/svc:/usr/bin/nologin\n"
        cases = {
            "description Other, declared Demo": "svc:x:500:500:Other:/srv/svc:/usr/bin/nologin\n",
            "home /, declared /srv/svc": "svc:x:500:500:Demo:/:/usr/bin/nologin\n",
            "shell /bin/bash, declared /usr/bin/nologin": "svc:x:500:500:Demo:/srv/svc:/bin/bash\n",
        }
        for message, line in cases.items():
            with self.subTest(message):
                (self.root / "etc/passwd").write_text(
                    "root:x:0:0::/root:/bin/bash\n" + line
                )
                with self.assertRaisesRegex(
                    Conflict, f"system account svc has {message}"
                ):
                    self.core().preflight()

        (self.root / "etc/passwd").write_text(
            "root:x:0:0::/root:/bin/bash\n" + matching
        )
        self.deploy()
        self.assertFalse(self.records()["account:svc"]["created"])

    def test_account_that_appears_after_preflight_stops_convergence(self):
        (self.root / "etc/group").write_text(
            self.path("group").read_text() + "svc:x:500:\n"
        )
        core = self.core()
        core.preflight()
        (self.root / "etc/passwd").write_text(
            self.path("passwd").read_text() + "svc:x:1500:500::/:/bin/sh\n"
        )
        with self.assertRaisesRegex(
            Conflict, "system account svc exists with UID 1500"
        ):
            core.converge()

        self.assertEqual(self.native.sysusers, [])

    def test_crash_before_the_ids_completes_the_records(self):
        # A crash after the records and the file, before systemd-sysusers ran.
        self.native.sysusers_skip.update({"svc"})
        with self.assertRaisesRegex(Conflict, "systemd-sysusers did not create svc"):
            self.deploy()

        self.native.sysusers_skip.clear()
        self.assertFalse(self.has("passwd", "svc"))
        self.assertIsNone(self.records()["account:svc"]["id"])
        self.deploy()
        self.assertEqual(
            self.records()["account:svc"]["id"], int(self.entry_of("passwd", "svc")[2])
        )
        self.assertTrue(self.records()["account:svc"]["created"])

    def test_account_that_sysusers_gives_another_group_stops(self):
        self.native.sysusers_group = "root"
        with self.assertRaisesRegex(Conflict, "svc has another primary group"):
            self.deploy()

    def test_missing_sysusers_command_stops_preflight(self):
        self.native.available_commands = {
            "systemctl",
            "sysctl",
            "gpasswd",
            "id",
            "modprobe",
            "pacman",
            "mkinitcpio",
            "getcap",
            "setcap",
            "pacman-conf",
        }
        with self.assertRaisesRegex(Conflict, "missing: systemd-sysusers"):
            self.core().preflight()

    def test_plan_names_a_recorded_account_that_went_missing(self):
        self.deploy()
        (self.root / "etc/passwd").write_text("root:x:0:0::/root:/bin/bash\n")
        self.assertIn("+ system account svc (recreate)", self.plan())

    def test_repeat_is_quiet_and_the_run_is_one_action(self):
        self.deploy()
        first = self.output.getvalue()
        self.assertIn(f"updated {accounts.SYSUSERS}", first)
        self.output.truncate(0)
        self.output.seek(0)
        self.deploy()
        self.assertNotIn("sysusers", self.output.getvalue())
        self.assertEqual(len(self.native.sysusers), 1)
        core = self.core()
        core.preflight()
        self.manifest["systemGroups"].append("extra")
        core = self.core()
        core.converge()
        self.assertEqual(core.actions, 1)

    def expiry(self, name):
        shadow = self.root / "etc/shadow"
        for line in shadow.read_text().splitlines() if shadow.exists() else []:
            if line.split(":")[0] == name:
                return line.split(":")[7]

        return None

    def test_withdrawn_accounts_are_disabled_kept_and_enabled_again(self):
        self.deploy()
        uid = self.entry_of("passwd", "svc")
        self.assertIsNone(self.expiry("svc"))
        self.manifest["systemUsers"] = []
        self.manifest["systemGroups"] = []
        self.deploy()
        self.assertEqual(self.entry_of("passwd", "svc"), uid)
        self.assertTrue(self.has("group", "svc"))
        self.assertEqual(self.expiry("svc"), "1")
        self.assertEqual(self.records(), {})
        self.assertFalse(self.path("sysusers.d/60-nix-config.conf").exists())
        self.declare()
        self.assertIn("~ enable system account svc", self.plan())
        self.deploy()
        self.assertEqual(self.expiry("svc"), "")
        self.assertEqual(self.entry_of("passwd", "svc"), uid)
        self.assertTrue(self.path("sysusers.d/60-nix-config.conf").exists())
        self.core().purge()
        self.assertFalse(self.path("sysusers.d/60-nix-config.conf").exists())
        self.assertEqual(self.entry_of("passwd", "svc"), uid)
        self.assertEqual(self.expiry("svc"), "1")

    def test_forget_drops_only_the_account_record(self):
        self.deploy()
        self.manifest["forget"] = "account:svc"
        self.core().forget()
        self.assertNotIn("account:svc", self.records())
        self.assertIn("system-group:svc", self.records())
        self.assertTrue(self.has("passwd", "svc"))


class PackageTests(EtcHarness):
    """Package withdrawal around the transaction of forma upgrade system."""

    def update(self, *declared):
        """Record, install the declared packages as the transaction does, withdraw."""
        self.manifest["packages"] = list(declared)
        core = self.core()
        core.record_packages()
        self.native.packages |= set(declared)
        self.core().withdraw_packages()

    def test_withdrawn_package_that_forma_installed_goes_and_others_stay(self):
        self.native.packages.add("existing")
        # A package that only another withdrawn package requires goes with it.
        self.native.required_by["libtree"] = ["tree"]
        self.update("tree", "libtree", "existing")
        self.update()
        self.assertFalse({"tree", "libtree"} & self.native.packages)
        self.assertIn("existing", self.native.packages)
        self.assertEqual(
            [k for k in self.receipt()["state"] if k.startswith("package:")], []
        )

    def test_required_package_becomes_a_dependency_and_the_plan_lists_both(self):
        self.update("tree", "lib")
        self.native.required_by["lib"] = ["other"]
        self.manifest["packages"] = []
        lines = self.plan()
        self.assertIn("~ remove package tree (by forma upgrade system)", lines)
        self.assertIn(
            "~ keep package lib as a dependency (by forma upgrade system)", lines
        )
        self.update()
        self.assertIn("lib", self.native.packages)
        self.assertEqual(self.native.dependencies, {"lib"})

    def test_declared_dependency_outlives_its_withdrawn_requirer(self):
        # ripgrep was a dependency of opencode before Forma declared it.
        self.native.packages.add("ripgrep")
        self.native.dependencies.add("ripgrep")
        self.native.required_by["ripgrep"] = ["opencode"]
        self.update("opencode", "ripgrep")
        self.update("ripgrep")
        self.assertIn("ripgrep", self.native.packages)
        # Its own withdrawal returns it to a dependency, as before Forma.
        self.manifest["packages"] = []
        self.assertIn(
            "~ mark package ripgrep as a dependency (by forma upgrade system)",
            self.plan(),
        )
        self.update()
        self.assertIn("ripgrep", self.native.packages)
        self.assertIn("ripgrep", self.native.dependencies)
        self.assertNotIn("dependency:ripgrep", self.receipt()["state"])

    def test_purge_removes_created_packages_but_keeps_a_login_shell(self):
        (self.root / "etc/passwd").write_text(
            "root:x:0:0::/root:/bin/bash\nalice:x:1000:1000::/home/alice:/usr/bin/zsh\n"
        )
        self.native.owners["/usr/bin/zsh"] = ("zsh", "5.9")
        self.native.packages.add("existing")
        self.update("tree", "zsh", "existing")
        self.deploy()
        self.core().purge()
        self.assertEqual(self.native.packages, {"zsh", "existing"})

    def lock_aur(self, commit="a" * 40, version="1.0-1", hold=False):
        """Declare the AUR package foo at `commit` and `version`."""
        self.manifest["packages"] = ["foo"]
        self.manifest["aurLock"] = {
            "foo": {
                "base": "foo",
                "commit": commit,
                "version": version,
                "maintainer": None,
                "hold": hold,
            }
        }

    def build_aur(self):
        """Queue, install the locked version as arch-switch does, and record."""
        self.core().queue_aur()
        self.native.packages.add("foo")
        self.native.versions["foo"] = self.manifest["aurLock"]["foo"]["version"]
        self.core().record_aur()

    def aur_plan(self):
        return [line for line in self.plan() if "build AUR package" in line]

    def test_aur_build_that_matches_the_lock_queues_nothing(self):
        self.lock_aur()
        self.build_aur()
        self.assertEqual(self.receipt()["state"]["aurbuild:foo"]["commit"], "a" * 40)
        self.core().queue_aur()
        self.assertFalse(self.marker("aurbuild-foo").exists())
        self.assertEqual(self.aur_plan(), [])

    def test_build_of_another_version_is_not_recorded_as_the_locked_commit(self):
        self.lock_aur()
        self.build_aur()
        self.lock_aur(commit="b" * 40, version="2.0-1")
        self.core().queue_aur()
        self.native.versions["foo"] = "2.1-1"
        with self.assertRaisesRegex(Conflict, "foo is 2.1-1, not the locked 2.0-1"):
            self.core().record_aur()

        self.assertEqual(self.receipt()["state"]["aurbuild:foo"]["commit"], "a" * 40)
        self.assertTrue(self.marker("aurbuild-foo").exists())

    def test_moved_commit_at_the_same_version_queues_a_build(self):
        self.lock_aur()
        self.build_aur()
        self.lock_aur(commit="b" * 40)
        self.core().queue_aur()
        self.assertTrue(self.marker("aurbuild-foo").exists())
        self.assertEqual(
            self.aur_plan(),
            [f"~ build AUR package foo 1.0-1 ({'b' * 12}) (by forma upgrade system)"],
        )

    def test_installed_version_that_differs_from_the_lock_queues_a_build(self):
        self.lock_aur()
        self.build_aur()
        self.native.versions["foo"] = "0.9-1"
        self.core().queue_aur()
        self.assertTrue(self.marker("aurbuild-foo").exists())

    def test_forgotten_aur_build_queues_a_build(self):
        self.lock_aur()
        self.build_aur()
        self.manifest["forget"] = "aurbuild:foo"
        self.core().forget()
        del self.manifest["forget"]
        self.core().queue_aur()
        self.assertTrue(self.marker("aurbuild-foo").exists())

    def test_held_installed_aur_package_queues_no_build(self):
        self.native.packages.add("foo")
        self.native.versions["foo"] = "0.9-1"
        self.lock_aur(hold=True)
        self.core().queue_aur()
        self.assertFalse(self.marker("aurbuild-foo").exists())
        self.assertEqual(self.aur_plan(), [])

    def test_withdrawn_aur_package_drops_its_build_record_and_marker(self):
        self.lock_aur()
        self.build_aur()
        self.lock_aur(commit="b" * 40)
        self.core().queue_aur()
        self.manifest["packages"] = []
        self.manifest["aurLock"] = {}
        self.core().withdraw_packages()
        self.assertNotIn("aurbuild:foo", self.receipt()["state"])
        self.assertFalse(self.marker("aurbuild-foo").exists())

    def test_queued_aur_build_reaches_arch_switch_and_the_cli(self):
        self.lock_aur()
        self.core().queue_aur()
        load_program("SWITCH_SOURCE", "arch_switch", self.root)
        aur = sys.modules["orchestration.aur"]
        common = load_program("COMMON_SOURCE", "forma_common", self.root)
        self.assertTrue(aur.aur_marker(self.root, "foo").exists())
        self.assertIn("aurbuild-foo", common.pending_work())

    def test_withdrawn_aur_package_drops_the_marker_of_a_failed_first_build(self):
        self.lock_aur()
        self.core().queue_aur()
        self.manifest["packages"] = []
        self.manifest["aurLock"] = {}
        self.core().withdraw_packages()
        self.assertFalse(self.marker("aurbuild-foo").exists())

    def patch(self, *declared, patched=()):
        """One upgrade with patched packages: record, build over them, restore, withdraw."""
        self.manifest["packages"] = list(declared)
        self.manifest["patched"] = list(patched)
        self.core().record_packages()
        self.native.packages |= set(declared)
        self.core().withdraw_patched()
        if patched:
            self.core().record_patched()
            for name in patched:
                self.native.versions[name] = "patched"

        self.core().withdraw_packages()

    def test_patched_package_returns_to_the_repository_build_when_withdrawn(self):
        self.patch("noctalia", patched=["noctalia"])
        self.assertEqual(
            self.receipt()["state"]["patchedpackage:noctalia"]["before"],
            "noctalia 1.0",
        )
        # The patch goes, the package stays declared: the repository build returns.
        self.manifest["patched"] = []
        self.assertIn(
            "~ restore repository package noctalia (by forma upgrade system)",
            self.plan(),
        )
        self.patch("noctalia")
        self.assertEqual(self.native.restored, ["noctalia"])
        self.assertIn("noctalia", self.native.packages)
        self.assertNotIn("patchedpackage:noctalia", self.receipt()["state"])

    def test_withdrawn_patched_package_goes_or_returns_as_before_forma(self):
        for existed in (False, True):
            with self.subTest(existed=existed):
                self.native.restored.clear()
                self.native.packages.discard("noctalia")
                if existed:
                    self.native.packages.add("noctalia")

                self.patch("noctalia", patched=["noctalia"])
                self.patch()
                self.assertEqual(self.native.restored, ["noctalia"] if existed else [])
                self.assertEqual("noctalia" in self.native.packages, existed)
                self.assertEqual(
                    [k for k in self.receipt()["state"] if "noctalia" in k], []
                )

    def test_withdrawn_patched_package_that_another_package_needs_is_restored(self):
        self.patch("noctalia", patched=["noctalia"])
        self.native.required_by["noctalia"] = ["other"]
        self.patch()
        self.assertEqual(self.native.restored, ["noctalia"])
        self.assertIn("noctalia", self.native.packages)

    def test_purge_restores_a_patched_package_while_the_locked_mirrorlist_stays(self):
        name = "pacman.d/mirrorlist"
        self.existing(name, "Server = https://mirror.example/$repo/os/$arch\n")
        archive = "Server = https://archive.example/repos/2026/12/01/$repo/os/$arch\n"
        self.manifest["etc"] = [entry(name, archive, adopt=True)]
        self.native.packages.add("noctalia")
        self.patch("noctalia", patched=["noctalia"])
        self.deploy()
        seen: list[str] = []
        pacman = self.native.pacman

        def record(rest):
            if rest[:2] == ["-S", "--noconfirm"]:
                seen.append(self.path(name).read_text())

            return pacman(rest)

        self.native.pacman = record
        self.core().purge()
        # The databases of the locked date name the files that the restore gets.
        self.assertEqual(seen, [archive])

    def test_purge_removes_a_patched_package_that_forma_created(self):
        self.patch("noctalia", "tree", patched=["noctalia"])
        self.deploy()
        self.core().purge()
        self.assertEqual(self.native.restored, [])
        self.assertEqual(self.native.packages, set())

    def test_purge_restores_a_patched_package_from_before_forma(self):
        self.native.packages.add("noctalia")
        self.patch("noctalia", "tree", patched=["noctalia"])
        self.deploy()
        self.core().purge()
        self.assertEqual(self.native.restored, ["noctalia"])
        self.assertEqual(self.native.packages, {"noctalia"})

    def receipt(self):
        return json.loads(
            (self.root / "var/lib/nix-config/arch/receipts/core.json").read_text()
        )


class GrubTests(Harness):
    def prepare_grub(self):
        defaults = self.root / "etc/default/grub"
        defaults.parent.mkdir()
        defaults.write_text(
            'GRUB_CMDLINE_LINUX="fbcon=nodefer"\nGRUB_CMDLINE_LINUX_DEFAULT="quiet"\n'
        )
        menu = self.root / "boot/grub/grub.cfg"
        menu.parent.mkdir()
        menu.write_text(grub_menu(("simple", "fbcon=nodefer quiet")))
        self.manifest["grubKernelParams"] = GRUB_POLICY["parameters"]
        self.manifest["etc"].append(GRUB_POLICY["entry"])

        return defaults, menu, self.root / GRUB_POLICY["entry"]["path"].lstrip("/")

    def test_grub_preserves_existing_arguments_and_withdraws_its_policy(self):
        defaults, menu, dropin = self.prepare_grub()
        original_defaults, original_menu = defaults.read_bytes(), menu.read_bytes()
        self.deploy()
        self.assertIn(
            "linux /vmlinuz-linux fbcon=nodefer quiet udev.log_level=info\n",
            menu.read_text(),
        )
        before = (dropin.stat().st_mtime_ns, menu.stat().st_mtime_ns)
        self.deploy()
        self.assertEqual(before, (dropin.stat().st_mtime_ns, menu.stat().st_mtime_ns))
        self.assertEqual(defaults.read_bytes(), original_defaults)

        managed = self.manifest["etc"].pop()
        self.manifest["grubKernelParams"] = []
        self.deploy()
        self.assertFalse(dropin.exists())
        self.assertEqual(menu.read_bytes(), original_menu)
        self.manifest["etc"].append(managed)
        self.manifest["grubKernelParams"] = GRUB_POLICY["parameters"]
        self.deploy().purge()
        self.assertFalse(dropin.exists())
        self.assertEqual(menu.read_bytes(), original_menu)

    def test_grub_refuses_conflicts_and_recovers_a_failed_menu_write(self):
        defaults, menu, dropin = self.prepare_grub()
        original_defaults, original_menu = defaults.read_bytes(), menu.read_bytes()
        menu.unlink()
        with self.assertRaisesRegex(Conflict, "installed GRUB"):
            self.core().plan()

        self.assertFalse(dropin.exists())
        menu.write_bytes(original_menu)
        defaults.write_text('GRUB_CMDLINE_LINUX_DEFAULT="fbcon=defer quiet"\n')
        with self.assertRaisesRegex(Conflict, "fbcon"):
            self.core().plan()

        self.assertFalse(dropin.exists())
        self.assertEqual(menu.read_bytes(), original_menu)

        defaults.write_bytes(original_defaults)
        self.native.fail = ("grub-script-check",)
        with self.assertRaisesRegex(Conflict, "injected native failure"):
            self.deploy()

        self.assertEqual(menu.read_bytes(), original_menu)
        self.assertTrue(self.marker("grub").exists())
        self.native.fail = None
        self.deploy()
        self.assertIn("udev.log_level=info", menu.read_text())
        self.assertFalse(self.marker("grub").exists())
        dropin.write_text("# Changed outside Forma\n")
        with self.assertRaisesRegex(Conflict, "changed since Forma wrote it"):
            self.core().plan()

    def test_grub_keeps_the_last_menu_when_a_normal_entry_is_wrong_or_absent(self):
        _, menu, _ = self.prepare_grub()
        original = menu.read_bytes()
        self.native.grub_output = grub_menu(
            ("simple", "__missing__"),
            ("linux-advanced", "fbcon=nodefer quiet udev.log_level=info"),
        ).replace("  linux /vmlinuz-linux __missing__\n", "")
        with self.assertRaisesRegex(Conflict, "has no Linux command"):
            self.deploy()

        self.assertEqual(menu.read_bytes(), original)

        self.native.grub_output = grub_menu(
            ("simple", "fbcon=nodefer quiet udev.log_level=info"),
            ("linux-advanced", "fbcon=nodefer quiet"),
        )
        with self.assertRaisesRegex(Conflict, "udev.log_level"):
            self.deploy()

        self.assertEqual(menu.read_bytes(), original)

        self.native.grub_output = None
        self.deploy()
        managed = menu.read_bytes()
        self.manifest["etc"].pop()
        self.manifest["grubKernelParams"] = []
        self.native.grub_output = "set timeout=5\n"
        with self.assertRaisesRegex(Conflict, "normal Linux entry"):
            self.deploy()

        self.assertEqual(menu.read_bytes(), managed)
        self.assertTrue(self.marker("grub").exists())


class GrubPasswordTests(Harness):
    """The password of the GRUB menu, on a host without declared arguments."""

    def setUp(self):
        super().setUp()
        self.native.grub_native = True
        self.defaults = self.root / "etc/default/grub"
        self.defaults.parent.mkdir()
        self.defaults.write_text('GRUB_DEFAULT=0\nGRUB_CMDLINE_LINUX_DEFAULT="quiet"\n')
        self.menu = self.root / "boot/grub/grub.cfg"
        self.menu.parent.mkdir()
        self.native.run("grub-mkconfig", "-o", str(self.menu))
        self.menu.chmod(0o644)
        self.original = self.menu.read_bytes()
        self.hash_file = self.root / "etc/nix-config-secrets/grub-password"
        self.hash_file.parent.mkdir(mode=0o700)
        self.write_hash(GRUB_HASH)
        self.dropin = self.root / GRUB_POLICY["passwordEntry"]["path"].lstrip("/")
        self.declare()

    def write_hash(self, value):
        self.hash_file.write_text(f"{value}\n")
        self.hash_file.chmod(0o600)

    def declare(self):
        self.manifest["grubPassword"] = GRUB_POLICY["password"]
        self.manifest["etc"].append(GRUB_POLICY["passwordEntry"])

    def withdraw(self):
        self.manifest["grubPassword"] = None
        self.manifest["etc"].pop()

    def grub_plan(self):
        return [line for line in self.plan() if "GRUB menu" in line]

    def mode(self):
        return self.menu.stat().st_mode & 0o777

    def refuses(self, reason):
        """Both the plan and a deployment stop, and nothing changed."""
        before = self.snapshot()
        for run in (self.plan, self.deploy):
            with self.assertRaisesRegex(Conflict, reason) as caught:
                run()

            self.assertNotIn("A1A1", str(caught.exception))

        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.menu.read_bytes(), self.original)
        self.assertFalse(self.marker("grub").exists())

    def test_grub_password_protects_the_editor_and_keeps_entries_unrestricted(self):
        # Native levels that would open the recovery entry or close all others.
        with self.defaults.open("a") as defaults:
            defaults.write(
                "GRUB_UNRESTRICTED_ACCESS_LEVEL=0\nGRUB_RECOVERY_ACCESS_LEVEL=1\n"
            )

        self.assertTrue(self.grub_plan())
        self.deploy()
        menu = self.menu.read_text()
        self.assertIn(f"password_pbkdf2 owner {GRUB_HASH}\n", menu)
        self.assertIn('set superusers="owner"\n', menu)
        opened = {
            line.split("$menuentry_id_option ")[1].split()[0].strip("'")
            for line in menu.splitlines()
            if "--unrestricted" in line
        }
        self.assertEqual(
            opened,
            {
                "gnulinux-simple-fixture",
                "gnulinux-advanced-fixture",
                "gnulinux-linux-advanced-fixture",
            },
        )
        self.assertEqual(self.mode(), 0o600)
        self.assertEqual(self.dropin.stat().st_mode & 0o777, 0o644)
        for path in (self.root / "etc/default", self.root / "var"):
            for file in path.rglob("*"):
                if file.is_file():
                    self.assertNotIn(b"A1A1", file.read_bytes(), str(file))

        self.assertNotIn("A1A1", self.output.getvalue())
        self.assertNotIn("A1A1", repr(self.native.calls))

    def test_grub_password_refuses_an_unsafe_or_malformed_hash_file(self):
        target = self.hash_file.with_name("other")

        def link():
            self.hash_file.rename(target)
            self.hash_file.symlink_to(target)

        def foreign():
            # The adapter's user is not the owner of the file.
            context = patch.object(
                grubpassword.os, "fstat", lambda _: self.foreign_stat()
            )
            self.enterContext(context)

        cases = {
            "is missing": self.hash_file.unlink,
            "regular file": link,
            "0600": lambda: self.hash_file.chmod(0o640),
            "one line": lambda: self.write_hash(""),
            "one line ": lambda: self.write_hash(f"{GRUB_HASH}\n{GRUB_HASH}"),
            "one line  ": lambda: self.write_hash(f"{GRUB_HASH} extra"),
            "one line   ": lambda: self.write_hash("A1A1" * 2000),
            "one line    ": lambda: self.write_hash(
                GRUB_HASH.replace("pbkdf2.sha512", "argon2")
            ),
            "owned by root": foreign,
        }
        for reason, damage in cases.items():
            with self.subTest(reason):
                target.unlink(missing_ok=True)
                self.hash_file.unlink(missing_ok=True)
                self.write_hash(GRUB_HASH)
                damage()
                self.refuses(
                    f"/etc/nix-config-secrets/grub-password .*{reason.strip()}"
                )

    def foreign_stat(self):
        info = list(self.hash_file.stat())
        info[4] += 1

        return os.stat_result(info)

    def test_grub_password_refuses_a_menu_that_would_wait_for_a_person(self):
        defaults = self.defaults.read_text()
        dropin = self.root / "etc/default/grub.d/99-own.cfg"
        dropin.parent.mkdir()
        # An unrestricted entry whose index depends on the firmware entry.
        self.menu.write_text(
            self.original.decode() + "menuentry 'Open' --unrestricted {\n  true\n}\n"
        )
        self.original = self.menu.read_bytes()
        for value in (
            "saved",
            "uefi-firmware",
            "Other",
            "'gnulinux-advanced-fixture>gnulinux-linux-recovery-fixture'",
            "'1>1'",
            "gone",
            "4",
            '"$other"',
        ):
            for path in (self.defaults, dropin):
                with self.subTest(value, path=path.name):
                    self.defaults.write_text(defaults)
                    path.write_text(f"{defaults}GRUB_DEFAULT={value}\n")
                    self.refuses("GRUB_DEFAULT")
                    dropin.unlink(missing_ok=True)

        for line, reason in {
            "GRUB_USERS='other;0;plain;open'": "GRUB_USERS",
            "GRUB_SIMPLE_ACCESS_LEVEL=0": "GRUB_SIMPLE_ACCESS_LEVEL",
        }.items():
            with self.subTest(line):
                last = dropin.with_name("zz-own.cfg")
                last.write_text(f"{line}\n")
                self.refuses(reason)
                last.unlink()

        # The regeneration replaces an old default of the menu.
        self.defaults.write_text(
            f"{defaults}GRUB_DEFAULT='gnulinux-advanced-fixture>gnulinux-linux-advanced-fixture'\n"
        )
        self.menu.write_text(
            self.original.decode().replace('default="0"', 'default="gone"')
        )
        self.deploy()

    def test_grub_password_refuses_own_lines_that_change_the_boot(self):
        custom = self.root / "boot/grub/custom.cfg"
        menu = self.original.decode()
        own = "menuentry 'Own' {\n  configfile /other.cfg\n}\n"
        with self.subTest("own first entry"):
            self.menu.write_text(own + menu)
            self.original = self.menu.read_bytes()
            self.refuses("first GRUB entry")

        for line in (
            "set default=Other",
            "default=Other",
            "if true; then set default=Other; fi",
            'true; set superusers="other"',
            "unset superusers",
            "password other open",
            "true; password other open",
            "search --set=default --label OTHER",
            "read default",
            "eval 'set default=Other'",
            "source /other.cfg",
            "legacy_configfile /other.cfg",
            "syslinux_configfile /other.cfg",
            "extract_entries_configfile /other.cfg",
            "extract_entries_source /other.cfg",
            "normal /other.cfg",
            "true; menuentry 'Hidden' {\n}",
        ):
            for path, name in ((self.menu, "grub.cfg"), (custom, "custom.cfg")):
                with self.subTest(line, path=name):
                    text = f"{own}{line}\n"
                    self.menu.write_text(menu)
                    path.write_text(menu + text if path == self.menu else text)
                    self.original = self.menu.read_bytes()
                    self.refuses(f"{name} .*at boot")
                    custom.unlink(missing_ok=True)

        self.menu.write_text(
            menu + "if [ -f  $prefix/custom.cfg ]; then\n"
            "  source $prefix/custom.cfg\nfi\n"
        )
        custom.write_text(own)
        self.deploy()

    def test_grub_password_keeps_the_last_menu_when_the_candidate_is_open_or_locked(
        self,
    ):
        self.deploy()
        protected = self.menu.read_text()
        self.withdraw()
        self.deploy()
        self.declare()
        simple = "'gnulinux-simple-fixture' --unrestricted {"
        recovery = "'gnulinux-linux-recovery-fixture' {"
        submenu = "'gnulinux-advanced-fixture' --unrestricted {"
        password = "declared password"
        locked = "normal GRUB entry needs a password"
        for name, (old, new, reason) in {
            "password": (f"password_pbkdf2 owner {GRUB_HASH}\n", "", password),
            "other password": (GRUB_HASH, OTHER_GRUB_HASH, password),
            "second user": (
                "export superusers\n",
                "password guest open\n",
                password,
            ),
            "superusers": ('set superusers="owner"\n', "", "declared superusers"),
            "locked entry": (simple, simple.replace("--unrestricted ", ""), locked),
            "locked submenu": (
                submenu,
                submenu.replace("--unrestricted ", ""),
                locked,
            ),
            "open recovery": (
                recovery,
                recovery.replace("{", "--unrestricted {"),
                "recovery or firmware entry needs no password",
            ),
            "restricted default": ('default="0"', 'default="Other"', "GRUB_DEFAULT"),
        }.items():
            with self.subTest(name):
                self.assertIn(old, protected)
                self.native.grub_output = protected.replace(old, new)
                with self.assertRaisesRegex(Conflict, reason) as caught:
                    self.deploy()

                self.assertNotIn("A1A1", str(caught.exception))
                self.assertEqual(self.menu.read_bytes(), self.original)
                self.assertTrue(self.marker("grub").exists())
                # The drop-in is live: a manual grub-mkconfig keeps this mode.
                self.assertEqual(self.mode(), 0o600)

        self.native.grub_output = None
        self.deploy()
        self.assertEqual(self.menu.read_text(), protected)

    def test_grub_password_dropin_stops_a_native_run_that_cannot_protect(self):
        self.deploy()
        protected = self.menu.read_bytes()
        defaults = self.defaults.read_text()
        cases = {
            "missing": self.hash_file.unlink,
            "empty": lambda: self.hash_file.write_text(""),
            "two words": lambda: self.write_hash(f"{GRUB_HASH} other;0;plain;open"),
            "saved": lambda: self.defaults.write_text(f"{defaults}GRUB_DEFAULT=saved"),
        }
        for name, damage in cases.items():
            with self.subTest(name):
                self.write_hash(GRUB_HASH)
                damage()
                result = self.native.run(
                    "grub-mkconfig", "-o", str(self.menu), check=False
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.menu.read_bytes(), protected)

    def test_grub_password_stops_when_the_boot_file_system_shows_the_menu(self):
        mounts = self.root / "proc/self/mountinfo"
        mounts.parent.mkdir(parents=True)
        for number, kind in enumerate(("vfat", "msdos", "exfat")):
            with self.subTest(kind):
                mounts.write_text(
                    "20 1 8:2 / / rw shared:1 - ext4 /dev/sda2 rw\n"
                    f"21 20 8:1 / /boot rw shared:{number} - {kind} /dev/sda1 rw\n"
                    "22 20 8:3 / /boot/grubby rw - ext4 /dev/sda3 rw\n"
                )
                self.refuses("private")

        # Another file system that ignores the mode shows it after the write.
        mounts.write_text("20 1 8:2 / / rw - fuseblk /dev/sda2 rw\n")
        with (
            patch.object(os, "fchmod", lambda file, _: os.chmod(file, 0o755)),
            self.assertRaisesRegex(Conflict, "private"),
        ):
            self.deploy()

        self.assertFalse(self.dropin.exists())

    def test_grub_password_plan_leaves_the_boot_directory_alone(self):
        before = self.menu.parent.stat().st_mtime_ns
        self.assertTrue(self.grub_plan())
        self.assertEqual(self.menu.parent.stat().st_mtime_ns, before)

    def test_grub_password_makes_the_menu_private_before_its_dropin(self):
        self.manifest["initramfsImages"] = ["/boot/initramfs-linux.img"]
        self.native.fail = ("mkinitcpio",)
        with self.assertRaisesRegex(Conflict, "injected"):
            self.deploy()

        self.assertTrue(self.dropin.exists())
        self.assertEqual(self.mode(), 0o600)
        self.native.fail = None
        self.withdraw()
        self.deploy()
        self.assertEqual(self.mode(), 0o644)

    def test_grub_password_withdraws_and_leaves_the_hash_file(self):
        def withdraw():
            self.withdraw()
            self.assertTrue(self.grub_plan())
            self.deploy()
            receipt = self.root / "var/lib/nix-config/arch/receipts/core.json"
            self.assertNotIn("grub-password", receipt.read_text())
            self.declare()

        def uninstall():
            self.hash_file.unlink()
            core = self.core()
            core.purge_check()
            core.purge()
            self.write_hash(GRUB_HASH)

        for run in (withdraw, uninstall):
            with self.subTest(run.__name__):
                self.deploy()
                run()
                self.assertFalse(self.dropin.exists())
                self.assertEqual(self.menu.read_bytes(), self.original)
                self.assertEqual(self.mode(), 0o644)
                self.assertEqual(self.hash_file.read_text(), f"{GRUB_HASH}\n")

    def test_grub_password_keeps_the_old_mode_through_an_interrupted_deployment(self):
        clear = runtime.Core.clear

        def interrupted(core, action):
            if action == "grub":
                raise Conflict("interrupted")

            clear(core, action)

        with (
            patch.object(runtime.Core, "clear", interrupted),
            self.assertRaisesRegex(Conflict, "interrupted"),
        ):
            self.deploy()

        self.deploy()
        self.withdraw()
        self.deploy()
        self.assertEqual(self.mode(), 0o644)

    def test_grub_password_follows_a_changed_hash_file(self):
        self.deploy()
        paths = (self.dropin, self.menu)
        before = [path.stat().st_mtime_ns for path in paths]
        self.assertEqual(self.grub_plan(), [])
        self.deploy()
        self.assertEqual([path.stat().st_mtime_ns for path in paths], before)

        self.write_hash(OTHER_GRUB_HASH)
        self.assertTrue(self.grub_plan())
        self.deploy()
        self.assertIn(OTHER_GRUB_HASH, self.menu.read_text())
        self.assertNotIn(GRUB_HASH, self.menu.read_text())

        self.menu.chmod(0o644)
        self.assertTrue(self.grub_plan())
        self.deploy()
        self.assertEqual(self.mode(), 0o600)


if __name__ == "__main__":
    unittest.main()

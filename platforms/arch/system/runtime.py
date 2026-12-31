"""Arch system settings. Only packaging invokes this privileged private adapter.

The caller holds the arch-switch deployment lock. Tests inject a filesystem and
native runner directly; production accepts no root/command overrides.
"""

import copy
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, cast

from hotspot import Hotspot, hotspot_drifted, withdraw_hotspot
from nix_adapter import (
    AdapterContext,
    BaseAdapter,
    Change,
    Conflict,
    Files,
    Native,
    ini,
    locale_gen,
    replace_keys,
)
from nix_adapter.files import SYSTEMD_BASES
from nix_adapter.plan import STYLES, styled
from nix_adapter.system import (
    check_discard_support,
    get_hostname,
    set_hostname,
)
from schema import Console, Locale, SystemRequest
from state import (
    ADOPTED,
    KINDS,
    STATE,
    Receipt,
    digest,
    load_original,
    load_receipt,
    save_original,
    save_receipt,
)

# Host identifiers keep the nix-config namespace, so existing machines need no
# migration.
DROPIN_FILE = "60-nix-config.conf"
LOCALE_BLOCK = "nix-config locales"
TRIM_DROPIN = f"/etc/systemd/system/fstrim.timer.d/{DROPIN_FILE}"
VCONSOLE = "/etc/vconsole.conf"
LOCALE_GEN = "/etc/locale.gen"
LOCALE_CONF = "/etc/locale.conf"
SUPPORTED_LOCALES = "/usr/share/i18n/SUPPORTED"
HOSTNAME = "/etc/hostname"


# Native commands that the checks and the convergence of each setting run.
NATIVE_COMMANDS: dict[str, tuple[str, ...]] = {
    "locale": ("locale", "locale-gen"),
    "timeZone": ("timedatectl",),
    "hostname": ("hostnamectl",),
    "timeSync": ("systemctl",),
    "journal": ("systemctl",),
    "trim": ("systemctl", "lsblk"),
    "hotspot": ("nmcli", "ip", "iw"),
    "firewall": ("systemctl",),
}
# The pending-marker action of each setting that this adapter converges.
PENDING_ACTIONS = {
    "locale": "locale",
    "hostname": "hostname",
    "console": "console",
    "hotspot": "hotspot",
}


def without_block(text: str, block: str) -> str:
    """`text` without the managed block named `block`."""
    begin, end = f"# BEGIN {block}", f"# END {block}"
    kept: list[str] = []
    inside = False
    for line in text.splitlines(keepends=True):
        if line.strip() == begin:
            inside = True
        elif line.strip() == end:
            inside = False
        elif not inside:
            kept.append(line)

    return "".join(kept)


def locale_key(name: str) -> str:
    """A locale name as `locale -a` spells it: lower case, without dashes."""
    return name.lower().replace("-", "")


def dropin_path(name: str) -> str:
    """The drop-in of the systemd service `name` (system/dropins.nix)."""
    return f"/etc/systemd/{name}.conf.d/{DROPIN_FILE}"


class System(BaseAdapter[SystemRequest]):
    pending_template = f"{STATE}/system-{{action}}.pending"

    def __init__(
        self,
        desired: Mapping[str, Any],
        files: Files | None = None,
        native: Native | None = None,
        context: AdapterContext | None = None,
    ):
        root = files.root if files else Path("/")
        super().__init__(
            desired=cast(SystemRequest, desired),
            root=root,
            native=native,
            files=files,
            context=context,
        )
        self._receipt: Receipt | None = None

    def result(self, kind: str, words: str, rest: str = "") -> None:
        """Print a result line whose `words` have the plan style of `kind`: `+`
        for an applied change, `-` for what the operator must know or do."""
        print(styled(words, STYLES[kind], color=self.context.color) + rest)

    def converged(self, label: str, updates: int) -> None:
        """Print the counts of a phase: one above 0 stands out, and a line of
        zeros steps back."""
        color = self.context.color
        files, actions = (
            styled(str(count), "1", color=color and count > 0)
            for count in (updates, self.actions)
        )
        line = f"{label} converged: {files} files updated, {actions} runtime actions."
        quiet = color and not updates and not self.actions
        print(styled(line, STYLES["="], color=quiet))

    @property
    def phases(self) -> dict[str, Callable[[], None]]:
        return {"forget": self.forget, "purgecheck": self.purge_check}

    def purge_check(self) -> None:
        """Check every record for drift before purge changes anything."""
        self.check_withdrawn(purge=True)

    # The receipt records what this adapter changed, so a withdrawn setting
    # can return to the state before Forma.

    @property
    def receipt(self) -> Receipt:
        if self._receipt is None:
            self._receipt = load_receipt(self.files)

        return self._receipt

    @property
    def records(self) -> dict[str, dict[str, Any]]:
        return self.receipt["records"]

    def save_receipt(self) -> None:
        save_receipt(self.files, self.receipt)

    def record(self, key: str, value: dict[str, Any]) -> None:
        if self.records.get(key) != value:
            # A copy: a caller that keeps changing its dict must save again.
            self.records[key] = copy.deepcopy(value)
            self.save_receipt()

    def drop(self, key: str) -> None:
        record = self.records.pop(key)
        if isinstance(original := record.get("original"), str):
            self.remove(original)

        self.save_receipt()

    def forget(self) -> None:
        """Drop one record; leave the native state as it is."""
        request = self.desired.get("forget", "")
        kind, _, name = request.partition(":")
        if kind not in KINDS or not name:
            raise Conflict(f"unknown record {request}; see `forma forget` in the guide")

        if request not in self.records:
            raise Conflict(f"Forma has no record {request}")

        self.drop(request)
        self.result(
            "-", "forgot", f" {request}; the native state stays as it is, unmanaged"
        )

    def declared(self, record: dict[str, Any]) -> bool:
        """Whether the manifest still declares the setting of `record`."""
        d = self.desired
        kind = record["kind"]
        if kind == "hotspot":
            hotspot = d["hotspot"]
            return hotspot is not None and hotspot["connection"] == record["name"]

        setting = {
            "locale": "locale",
            "console": "console",
            "hostname": "hostname",
        }.get(kind)

        return setting is not None and d.get(setting) is not None

    def withdrawn(self, purge: bool = False) -> dict[str, dict[str, Any]]:
        """The records whose setting the manifest no longer declares."""
        return {
            key: record
            for key, record in self.records.items()
            if purge or not self.declared(record)
        }

    def remember_file(self, key: str, path: str) -> str | None:
        """Save the file that the first write of `key` replaces."""
        if key in self.records:
            return self.records[key].get("original")

        # A run that crashed after saving keeps its original: never save again.
        saved = f"{ADOPTED}/{digest(path)}.json"
        if self.files.path(saved).exists():
            return saved

        if not self.files.path(path).exists():
            return None

        return save_original(self.files, path, self.files.read(path))

    def record_file(self, key: str, path: str, original: str | None) -> None:
        kind, _, name = key.partition(":")
        self.record(
            key,
            {
                "kind": kind,
                "name": name,
                "path": path,
                "sha256": digest(self.files.read(path)),
                "original": original,
            },
        )

    def drift(self, key: str, record: dict[str, Any]) -> bool:
        """Whether the state of a withdrawn record changed since Forma set it."""
        kind = record["kind"]
        if kind == "hotspot":
            return hotspot_drifted(self, record)

        # A run that stopped before its change leaves the value before Forma.
        if kind == "hostname":
            live = get_hostname(native=self.native)
            return live not in (record["applied"], record["previous"])

        if key == "locale:gen":
            return False  # The block markers prove ownership.

        path = record["path"]
        exists = self.files.path(path).exists()

        return exists and digest(self.files.read(path)) != record["sha256"]

    def check_withdrawn(self, purge: bool = False) -> None:
        """Raise `Conflict` if a withdrawn record changed since Forma set it."""
        for key, record in self.withdrawn(purge).items():
            if self.drift(key, record):
                subject = record.get("path", key.partition(":")[0])
                raise Conflict(
                    f"{subject} changed since Forma set it; restore it, "
                    f"or run `forma forget {key}` to leave it unmanaged"
                )

    def withdraw(self, purge: bool = False) -> None:
        """Return withdrawn settings to their state before Forma."""
        for key, record in self.withdrawn(purge).items():
            if record["kind"] == "hotspot":
                withdraw_hotspot(self, record)
            else:
                self.restore(key, record)

            self.drop(key)

    def restore(self, key: str, record: dict[str, Any]) -> None:
        """Return one withdrawn value or file to its state before Forma."""
        kind = record["kind"]
        if kind == "hostname":
            for flag in ("--static", "--transient"):
                set_hostname(record["previous"], native=self.native, kind=flag)
        elif key == "locale:gen":
            path = record["path"]
            text = without_block(self.files.read(path), LOCALE_BLOCK)
            if text != self.files.read(path):
                self.files.write(path, text)
                self.run("locale-gen")
        elif record["original"] is not None:
            self.files.write(
                record["path"], load_original(self.files, record["original"])
            )
        else:
            self.remove(record["path"])

        self.actions += 1
        self.result("+", "withdrew", f" {key}")

    def plan_withdrawn(self) -> list[Change]:
        """The withdrawal of each setting that the manifest no longer declares."""
        changes: list[Change] = []
        for key, record in self.withdrawn().items():
            kind = record["kind"]
            if kind == "hostname":
                changes.append(Change("~", f"hostname -> {record['previous']}"))
            elif key == "locale:gen":
                changes.append(Change("~", f"{record['path']} (remove managed block)"))
            elif kind == "hotspot":
                changes.append(
                    Change(
                        "~",
                        f"hotspot {record['name']} returns to its properties before Forma",
                    )
                )
            elif self.files.path(record["path"]).exists():
                note = (
                    "restore original"
                    if record.get("original")
                    else "withdrawn, remove"
                )
                changes.append(Change("~", f"{record['path']} ({note})"))

        return changes

    def remove(self, name: str) -> bool:
        path = self.files.path(name)
        if not path.exists():
            return False

        if not path.is_file():
            raise Conflict(f"managed path is not a regular file: {name}")

        path.unlink()
        self.files.sync_dir(path.parent)

        return True

    def purge(self) -> None:
        """Return every setting to its value before Forma."""
        self.check_withdrawn(purge=True)
        self.withdraw(purge=True)
        print("System settings returned to their values before Forma.")

    def console(self, desired: Console) -> str:
        values = {"KEYMAP": desired["keymap"]}
        if desired["font"] is not None:
            values["FONT"] = desired["font"]

        path = VCONSOLE

        return replace_keys(self.files.read(path), values, source=path)

    def generated_locales(self, path: str, locales: list[str]) -> str:
        """`path` (locale.gen) with `locales` enabled in the managed block."""
        return locale_gen(
            self.files.read(path), locales, block=LOCALE_BLOCK, source=path
        )

    def locale_conf(self, path: str, lang: str) -> str:
        """`path` (locale.conf) with `LANG` set to `lang`."""
        return replace_keys(self.files.read(path), {"LANG": lang}, source=path)

    def check_trim_dropins(self) -> None:
        """Raise `Conflict` if a drop-in that Forma does not own sets the timer
        schedule, or sets `Persistent=` to anything but `false`."""
        for base in SYSTEMD_BASES:
            directory = self.files.path(base + "/systemd/system/fstrim.timer.d")
            if not directory.exists():
                continue

            for file in directory.glob("*.conf"):
                name = self.files.system_name(file)
                if name != TRIM_DROPIN:
                    self.check_trim_override(name)

    def check_trim_override(self, name: str) -> None:
        """Raise `Conflict` if drop-in `name` changes TRIM timing or catch-up."""
        values = ini(self.files.read(name), source=name)
        if any(section == "Timer" and key.startswith("On") for section, key in values):
            raise Conflict(f"custom TRIM timing in {name} requires operator review")

        persistent = values.get(("Timer", "Persistent"))
        if persistent is not None and persistent != "false":
            raise Conflict(
                f"conflicting TRIM timer persistence override in {name} "
                f"(Persistent={persistent})"
            )

    def check_console_assets(self, desired: Console) -> None:
        for directory, key, suffixes in [
            ("keymaps", "keymap", (".map", ".map.gz")),
            ("consolefonts", "font", (".psf", ".psf.gz", ".psfu", ".psfu.gz")),
        ]:
            value = desired["keymap"] if key == "keymap" else desired["font"]
            if value is None:
                continue

            base = self.files.path("/usr/share/kbd/" + directory)
            found = [p for suffix in suffixes for p in base.rglob(value + suffix)]
            if not found or not all(p.is_file() and not p.is_symlink() for p in found):
                raise Conflict("console keymap or font is unavailable")

    def check_time_provider(self) -> None:
        for unit in (
            "chronyd.service",
            "chrony.service",
            "ntpd.service",
            "openntpd.service",
        ):
            state = self.unit(unit)
            if state.get("ActiveState") in (
                "active",
                "activating",
                "reloading",
            ) or state.get("UnitFileState") in (
                "enabled",
                "enabled-runtime",
                "linked",
                "linked-runtime",
            ):
                raise Conflict(
                    "another time synchronization provider is enabled or active"
                )
        # Custom servers supplement native defaults; per-link sources are not overridden.

    def check_trim(self) -> None:
        check_discard_support(native=self.native)
        # A second custom fstrim timer/cron owner must be resolved by the operator.
        timers: object = json.loads(
            self.run(
                "systemctl", "list-timers", "--all", "--output=json", "--no-pager"
            ).stdout
        )
        if not isinstance(timers, list):
            raise Conflict("systemctl list-timers returned no timer list")

        for timer in cast("list[object]", timers):
            entry = cast("dict[str, object]", timer) if isinstance(timer, dict) else {}
            unit, activates = (
                str(entry.get("unit", "")),
                str(entry.get("activates", "")),
            )
            if unit != "fstrim.timer" and "fstrim" in unit + activates:
                raise Conflict("another TRIM schedule exists")

        for directory in (
            "/etc/cron.d",
            "/etc/cron.daily",
            "/etc/cron.weekly",
            "/etc/cron.monthly",
        ):
            path = self.files.path(directory)
            if path.exists() and any("trim" in p.name.lower() for p in path.iterdir()):
                raise Conflict("a possible additional TRIM schedule exists")

    def preflight(self, installed: bool = False) -> None:
        """Read and validate all owned state; change nothing.

        With `installed`, after package installation, also require the
        native commands, units, zoneinfo and console assets that convergence
        uses.
        """
        d = self.desired
        if installed:
            self.check_native_commands()

        # Read/validate all owned state before writes; no mutation during preflight.
        for setting, action in PENDING_ACTIONS.items():
            if d.get(setting) is not None:
                self.files.pending(action)

        self.check_withdrawn()
        self.check_files()
        self.check_services(installed)
        if (hotspot := d["hotspot"]) is not None:
            Hotspot(self, hotspot).preflight()

        if d["firewall"]:
            self.check_nftables_service()

    def check_nftables_service(self) -> None:
        """Refuse nftables.service: its /etc/nftables.conf flushes every table."""
        state = self.unit("nftables.service")
        if state.get("ActiveState") in ("active", "activating") or state.get(
            "UnitFileState"
        ) in ("enabled", "enabled-runtime"):
            raise Conflict(
                "nftables.service flushes the Forma firewall table; "
                "disable it with `systemctl disable --now nftables.service`"
            )

    def check_native_commands(self) -> None:
        """Raise `Conflict` if a command that a declared setting needs is missing."""
        commands: set[str] = set()
        for setting, required in NATIVE_COMMANDS.items():
            # A section is null when unmanaged; the firewall is a switch.
            if self.desired.get(setting) not in (None, False):
                commands.update(required)

        missing = sorted(c for c in commands if not self.native.available(c))
        if missing:
            raise Conflict(
                "required native system commands are missing: " + " ".join(missing)
            )

    def check_files(self) -> None:
        """Read every file that a declared setting rewrites or shares, so conflicts
        stop here. Core writes the drop-ins and the time zone link."""
        d, f = self.desired, self.files
        if (locale := d["locale"]) is not None:
            self.check_supported_locales(locale["generated"])
            self.generated_locales(LOCALE_GEN, locale["generated"])
            self.locale_conf(LOCALE_CONF, locale["lang"])

        if d["timeZone"] is not None:
            self.check_rtc()

        if d["hostname"] is not None:
            f.read(HOSTNAME)

        for name, text in d["files"].items():
            f.dropin(name, text, file_name=DROPIN_FILE)

        if (console := d["console"]) is not None:
            self.console(console)

        if d["trim"] is not None:
            self.check_trim_dropins()

    def check_rtc(self) -> None:
        """Raise `Conflict` if the hardware clock keeps local time."""
        show = ("timedatectl", "show", "--property=LocalRTC", "--value")
        if self.run(*show).stdout.strip() != "no":
            raise Conflict(
                "timedatectl reports LocalRTC; a local RTC needs an operator decision"
            )

    def check_supported_locales(self, names: list[str]) -> None:
        """Raise `Conflict` for a name without a UTF-8 line in glibc's list.

        A host without the list gets no check.
        """
        path = self.files.path(SUPPORTED_LOCALES)
        if not path.is_file():
            return

        supported = {
            fields[0]
            for line in path.read_text().splitlines()
            if len(fields := line.split()) == 2 and fields[1] == "UTF-8"
        }
        if unsupported := [name for name in names if name not in supported]:
            raise Conflict(
                f"declared locales have no UTF-8 line in {SUPPORTED_LOCALES}: "
                + " ".join(unsupported)
            )

    def check_services(self, installed: bool) -> None:
        """Check the providers, units and assets that declared settings use."""
        d = self.desired
        if (
            installed
            and (zone := d["timeZone"]) is not None
            and not self.files.zone_exists(zone)
        ):
            raise Conflict(f"declared zoneinfo is unavailable: {zone}")

        if d["timeSync"] is not None:
            self.check_time_provider()
            if installed:
                self.ready_unit("systemd-timesyncd.service")

        if d["journal"] is not None and installed:
            self.ready_unit("systemd-journald.service")

        if (console := d["console"]) is not None and installed:
            self.check_console_assets(console)

        if d["trim"] is not None:
            self.check_trim()
            if installed:
                self.ready_unit("fstrim.timer")

    def converge(self) -> None:
        """Converge every declared setting; settings left null stay untouched."""
        self.preflight(installed=True)
        d = self.desired
        self.withdraw()
        language_changed = False
        if (locale := d["locale"]) is not None:
            language_changed = self.converge_locale(locale)

        if (hostname := d["hostname"]) is not None:
            self.converge_hostname(hostname)

        if (console := d["console"]) is not None:
            self.converge_console(console)

        if (hotspot := d["hotspot"]) is not None:
            Hotspot(self, hotspot).converge()

        self.converged("System settings", self.updates)
        if d["locale"] is not None:
            line = "System language applies to new login sessions."
            if language_changed:
                self.result("-", line)
            else:
                print(line)

    def absent_locales(self, names: list[str]) -> list[str]:
        """The locales of `names` that `locale -a` does not list."""
        available = {
            locale_key(line) for line in self.run("locale", "-a").stdout.splitlines()
        }

        return [name for name in names if locale_key(name) not in available]

    def converge_locale(self, value: Locale) -> bool:
        """Generate the declared locales and set the system language.

        Return whether the language changed.
        """
        f = self.files
        locale_gen_path = LOCALE_GEN
        self.write(
            locale_gen_path,
            self.generated_locales(locale_gen_path, value["generated"]),
            "locale",
        )
        self.record(
            "locale:gen", {"kind": "locale", "name": "gen", "path": locale_gen_path}
        )

        if f.pending("locale") or self.absent_locales(value["generated"]):
            f.mark("locale")
            self.run("locale-gen")
            self.actions += 1
            if absent := self.absent_locales(value["generated"]):
                raise Conflict(
                    "required locales were not generated: " + " ".join(absent)
                )

        locale_conf_path = LOCALE_CONF
        original = self.remember_file("locale:conf", locale_conf_path)
        changed = self.write(
            locale_conf_path,
            self.locale_conf(locale_conf_path, value["lang"]),
            "locale",
        )
        self.record_file("locale:conf", locale_conf_path, original)
        f.clear("locale")

        return changed

    def converge_hostname(self, hostname: str) -> None:
        """Set the static and transient hostname, and repair /etc/hostname."""
        f = self.files
        hostname_path = HOSTNAME
        previous = (
            self.records["hostname:static"]["previous"]
            if "hostname:static" in self.records
            else get_hostname(native=self.native)
        )
        self.record(
            "hostname:static",
            {
                "kind": "hostname",
                "name": "static",
                "applied": hostname,
                "previous": previous,
            },
        )
        for kind in ("--static", "--transient"):
            actual = get_hostname(native=self.native, kind=kind)
            if actual != hostname or (
                kind == "--static" and f.read(hostname_path).strip() != hostname
            ):
                f.mark("hostname")
                set_hostname(hostname, native=self.native, kind=kind)
                self.actions += 1
                if get_hostname(native=self.native, kind=kind) != hostname:
                    raise Conflict("hostname did not converge")

        if not f.metadata_matches(hostname_path):
            f.mark("hostname")
            self.updates += int(f.repair_metadata(hostname_path))

        f.clear("hostname")

    def converge_console(self, console: Console) -> None:
        """Prepare the console keymap and font for the next boot."""
        f = self.files
        vconsole_path = VCONSOLE
        original = self.remember_file("console:vconsole", vconsole_path)
        if self.write(vconsole_path, self.console(console), "console") or f.pending(
            "console"
        ):
            self.result("-", "Console configuration is prepared for the next boot.")

        self.record_file("console:vconsole", vconsole_path, original)
        f.clear("console")

    def plan(self) -> list[Change]:
        """What converge would change, judged the way converge judges it."""
        self.preflight(installed=True)
        d = self.desired
        changes = self.plan_withdrawn()
        if (locale := d["locale"]) is not None:
            changes += self.plan_locale(locale)

        if (hostname := d["hostname"]) is not None:
            changes.append(self.plan_hostname(hostname))

        if (console := d["console"]) is not None:
            vconsole_path = VCONSOLE
            changes.append(self.plan_file(vconsole_path, self.console(console)))

        if (hotspot := d["hotspot"]) is not None:
            changes += Hotspot(self, hotspot).plan()

        return changes

    def plan_locale(self, locale: Locale) -> list[Change]:
        """The locale.gen, locale generation and locale.conf changes."""
        locale_gen_path = LOCALE_GEN
        locale_conf_path = LOCALE_CONF
        changes = [
            self.plan_file(
                locale_gen_path,
                self.generated_locales(locale_gen_path, locale["generated"]),
            )
        ]
        absent = self.absent_locales(locale["generated"])
        if absent or self.files.pending("locale"):
            changes.append(Change("~", "generate locales " + " ".join(absent)))

        changes.append(
            self.plan_file(
                locale_conf_path, self.locale_conf(locale_conf_path, locale["lang"])
            )
        )

        return changes

    def plan_hostname(self, hostname: str) -> Change:
        """The hostname change, if the static, transient or file name differs."""
        hostname_path = HOSTNAME
        current = get_hostname(native=self.native, kind="--static")
        transient = get_hostname(native=self.native, kind="--transient")
        if (
            hostname != current
            or hostname != transient
            or self.files.read(hostname_path).strip() != hostname
        ):
            return Change("~", f"hostname {current} -> {hostname}")

        return Change("=", f"hostname {current}")

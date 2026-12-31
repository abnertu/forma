# pyright: standard
"""Nix and the adapters agree on the keys and the paths of each manifest."""

import json
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from host_engine import resources, validate
from testing import load_module

INPUTS = json.loads(os.environ["TEST_INPUTS"])
ARCH, SYSTEM = Path(INPUTS["arch"]), Path(INPUTS["system"])


def read(name: str) -> Any:
    return json.loads(Path(INPUTS[name]).read_text())


def check_keys() -> None:
    """Each manifest has the keys of its schema."""
    for path, schema, manifest in (
        (ARCH / "core/schema.py", "CoreRequest", "coreManifest"),
        (SYSTEM / "schema.py", "SystemRequest", "systemManifest"),
        (Path(INPUTS["runner"], "adapter.py"), "Manifest", "runnerManifest"),
    ):
        module = load_module(schema, path)
        validate(getattr(module, schema), read(manifest), INPUTS[manifest])

    # validate checks top-level keys, so each entry of a typed list needs its own.
    manifest, data = INPUTS["config"], read("config")
    module = load_module("Config", Path(INPUTS["orchestration"], "config.py"))
    validate(module.Config, data, manifest)
    for key, kind in (("patched", module.Patched), ("groups", module.Group)):
        for entry in data[key]:
            validate(kind, entry, f"{manifest} {key}")

    manifest, data = INPUTS["aiManifest"], read("aiManifest")
    validate(resources.GroupRequest, data, manifest)
    validate(resources.Assets, data["assets"], f"{manifest} assets")
    for key, kind in (
        ("etc", resources.EtcEntry),
        ("units", resources.UnitEntry),
        ("checks", resources.Check),
        ("serve", resources.Route),
    ):
        for entry in data[key]:
            validate(kind, entry, f"{manifest} {key}")


def missing(path: str, entries: list[str]) -> bool:
    name = path.removeprefix("/etc/")
    return not any(
        name == entry or (entry.endswith("/") and name.startswith(entry))
        for entry in entries
    )


def path_faults(core: dict[str, Any]) -> Iterator[str]:
    """Each /etc file that the core and system adapters write is reserved, and
    each drop-in directory that they read is a text path."""
    # Each adapter imports its own sibling modules, such as schema. Core also
    # imports the owner beside its directory.
    sys.path[:0] = [str(ARCH / "core"), str(ARCH)]
    accounts, grub, grubpassword, store, receipts = (
        load_module(name, ARCH / f"core/{name}.py")
        for name in ("accounts", "grub", "grubpassword", "store", "receipts")
    )
    sys.path[:2] = [str(SYSTEM)]
    sys.modules.pop("schema", None)
    system = load_module("system_runtime", SYSTEM / "runtime.py")
    for path in (
        *(store.PACMAN_CONF, receipts.NIX_CONF, accounts.SYSUSERS),
        *(grub.DROPIN, grubpassword.DROPIN, system.VCONSOLE),
        *(system.LOCALE_GEN, system.LOCALE_CONF, system.HOSTNAME),
    ):
        if missing(path, INPUTS["etcReserved"]):
            yield f"arch.etcReserved lacks {path}"

    dropins = [system.dropin_path(name) for name in INPUTS["dropins"]]
    for path in (*dropins, system.TRIM_DROPIN):
        directory = path.rpartition("/")[0]
        if missing(directory, INPUTS["textPaths"]):
            yield f"arch.textPaths lacks {directory}"

    # The core adapter reads the settings block's file by its own name.
    if not any(
        block["name"] == "settings" and block["path"] == receipts.NIX_CONF
        for block in core["blocks"]
    ):
        yield f"core manifest settings block is not at {receipts.NIX_CONF}"


def filter_faults(core: dict[str, Any]) -> Iterator[str]:
    """The engine starts a packet filter before it withdraws the old one. It
    knows the unit by its text, and the files of the unit by reloadFiles."""
    texts = {
        entry["unit"]: entry["text"]
        for entry in core["etc"]
        if entry["unit"] and not entry["dropin"]
    }
    units = {unit["name"]: unit for unit in core["units"]}
    filters = [
        name
        for name, unit in units.items()
        if unit["start"]
        and "network-pre.target" in resources.named_units(texts.get(name), "Before")
    ]
    if not filters:
        yield "no declared unit of the core manifest is a packet filter"

    for name in filters:
        fallbacks = resources.named_units(texts[name], "OnFailure")
        if not fallbacks:
            yield f"the packet filter {name} has no OnFailure unit"

        for reader in (name, *sorted(fallbacks)):
            loads = set(re.findall(r"/etc/(\S+)", texts[reader]))
            if not loads or not loads <= set(units[reader]["reloadFiles"]):
                yield f"{reader} loads files that reloadFiles does not name"


if __name__ == "__main__":
    check_keys()
    core = read("coreManifest")
    sys.exit("\n".join([*path_faults(core), *filter_faults(core)]) or None)

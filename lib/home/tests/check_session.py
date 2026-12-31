# pyright: standard
"""The home starts no Nix build of an application that Arch owns."""

import configparser
import json
import os
import shlex
from collections.abc import Iterator
from pathlib import Path

INPUTS = json.loads(os.environ["TEST_INPUTS"])
UNITS, PROFILE = Path(INPUTS["unitDirectory"]), Path(INPUTS["profile"])
EXEC = {"ExecStart", "ExecStartPre", "ExecStartPost", "ExecReload"}


def unit_programs(name: str) -> Iterator[str]:
    """The name of each program that a native unit executes."""
    for line in (UNITS / f"{name}.service").read_text().splitlines():
        key, separator, value = line.partition("=")
        if separator and key in EXEC and value:
            executable = shlex.split(value)[0].lstrip("-@:+!|")
            if executable.startswith("/nix/store/"):
                raise SystemExit(f"native graphical unit executes a Nix binary: {name}")

            yield Path(executable).name


def check_desktop_entry(path: Path) -> None:
    desktop = configparser.RawConfigParser(strict=False)
    desktop.read(path)
    entry = desktop["Desktop Entry"]
    if any(entry.getboolean(key, fallback=False) for key in ("Terminal", "NoDisplay")):
        return

    command = shlex.split(entry.get("Exec", ""))
    if not command:
        raise SystemExit(f"graphical desktop entry has no command: {path.name}")

    # An absolute command replaces the directory.
    executable = PROFILE / "bin" / command[0]
    if str(executable.resolve()).startswith("/nix/store/"):
        raise SystemExit(
            f"Home Manager supplies a graphical desktop application: {path.name}"
        )


def main() -> None:
    if not UNITS.is_dir() or not (PROFILE / "bin").is_dir():
        raise SystemExit("missing built graphical ownership input")

    forbidden = set(INPUTS["packages"])
    for name in INPUTS["units"]:
        forbidden.update(unit_programs(name))

    for name in forbidden:
        if (PROFILE / "bin" / name).exists():
            raise SystemExit(f"Home Manager supplies an Arch-owned executable: {name}")

    for path in (PROFILE / "share/applications").glob("*.desktop"):
        check_desktop_entry(path)


if __name__ == "__main__":
    main()

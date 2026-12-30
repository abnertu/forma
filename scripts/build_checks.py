"""Build the flake checks that did not pass before, and record those that pass.

  build_checks.py RECORD CHECK...            reuse and update the record
  build_checks.py RECORD --fresh CHECK...    build each check; leave the record

A check is a derivation. Its path changes with each input that it reads, so a
recorded path is a result for exactly these inputs. RECORD holds the path of
each named check that passed, one on each line. A check that fails is not in
it, so the next run builds it again.

The path does not cover what runs the build: the version and the settings of
Nix, the workflow and this script. The CI action keys the record by their hash.

After a failed build, Nix does not say which checks passed. So the script asks
the store for the outputs of each check that it built.
"""

import argparse
import json
import re
import subprocess
from pathlib import Path
from typing import cast

CHECKS = ".#checks.x86_64-linux"
NAME = re.compile(r"[A-Za-z0-9_-]+")


def derivations(names: list[str]) -> dict[str, str]:
    """The derivation path of each check. The evaluation writes the derivations."""
    listed = " ".join(f'"{name}"' for name in names)
    function = (
        "checks: builtins.listToAttrs (map (name: "
        f"{{ inherit name; value = checks.${{name}}.drvPath; }}) [ {listed} ])"
    )
    evaluated = subprocess.run(
        [
            *("nix", "eval", "--no-update-lock-file", "--json"),
            *(CHECKS, "--apply", function),
        ],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout

    return cast(dict[str, str], json.loads(evaluated))


def build(paths: list[str]) -> bool:
    command = ["nix", "build", "--no-link", "--print-build-logs", "--keep-going"]
    command += [f"{path}^*" for path in paths]

    return subprocess.run(command, check=False).returncode == 0


def passed(path: str) -> bool:
    """Whether the store holds each output of the derivation."""
    outputs = subprocess.run(
        ["nix-store", "--query", "--outputs", path],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout.split()

    # Without an argument, --check-validity succeeds.
    return bool(outputs) and (
        subprocess.run(
            ["nix-store", "--check-validity", *outputs], check=False
        ).returncode
        == 0
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("checks", nargs="+", metavar="CHECK")
    options = parser.parse_args()
    record = cast(Path, options.record)
    fresh = cast(bool, options.fresh)
    names = cast(list[str], options.checks)
    for name in names:
        if not NAME.fullmatch(name):
            parser.error(f"invalid check name: {name}")

    paths = derivations(names)
    known: set[str] = set()
    if not fresh and record.exists():
        known = set(record.read_text().splitlines())

    for name, path in paths.items():
        print(f"{'reused' if path in known else 'building'} {name}", flush=True)

    missing = [path for path in paths.values() if path not in known]
    succeeded = not missing or build(missing)
    failed = {path for path in missing if not passed(path)}
    if not fresh:
        kept = sorted(set(paths.values()) - failed)
        record.write_text("".join(f"{path}\n" for path in kept))

    for name, path in paths.items():
        if path in failed:
            print(f"failed {name}", flush=True)

    return 0 if succeeded and not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())

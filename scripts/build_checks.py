"""Build flake checks, and end with `failed NAME` for each check that failed.

  build_checks.py CHECK...                    build the named checks
  build_checks.py --all                       build every check in batches
  build_checks.py --record RECORD CHECK...    reuse and update the record

One Nix process evaluates a batch and one builds it. One process for all checks
needs more memory than a workstation has. `--all` makes a batch of the other
checks, one of the package checks and one of each VM check. A failed batch does
not stop the next one.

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
from typing import NamedTuple, cast

CHECKS = ".#checks.x86_64-linux"
GROUPS = ".#lib.checkGroups"
NAME = re.compile(r"[A-Za-z0-9_-]+")


def evaluate(*arguments: str) -> object:
    """The value of a flake output, or None after an error, which Nix prints."""
    command = ["nix", "eval", "--no-update-lock-file", "--show-trace", "--json"]
    evaluated = subprocess.run(
        [*command, *arguments], check=False, stdout=subprocess.PIPE, text=True
    )

    return json.loads(evaluated.stdout) if evaluated.returncode == 0 else None


def all_batches() -> list[list[str]]:
    """Every check. A missing or empty group fails, as in Validate."""
    groups = cast(dict[str, list[str]] | None, evaluate(GROUPS))
    if groups is None:
        raise SystemExit(1)

    empty = [name for name in ("other", "package", "vm") if not groups.get(name)]
    if empty:
        raise SystemExit(f"empty check groups: {', '.join(empty)}")

    return [groups["other"], groups["package"], *([name] for name in groups["vm"])]


def derivations(names: list[str]) -> dict[str, str] | None:
    """The derivation path of each check. The evaluation writes the derivations."""
    listed = " ".join(f'"{name}"' for name in names)
    function = (
        "checks: builtins.listToAttrs (map (name: "
        f"{{ inherit name; value = checks.${{name}}.drvPath; }}) [ {listed} ])"
    )

    return cast(dict[str, str] | None, evaluate(CHECKS, "--apply", function))


def build(paths: list[str], log_format: str | None) -> bool:
    command = ["nix", "build", "--no-link", "--print-build-logs", "--keep-going"]
    command += ["--log-format", log_format] if log_format else []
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


class Batch(NamedTuple):
    passed: set[str]
    """The derivation paths of the checks that passed, now or before."""
    failures: list[str]
    succeeded: bool


def run(names: list[str], known: set[str], log_format: str | None) -> Batch | None:
    """Build the checks that are not in `known`, or none after a failed evaluation."""
    paths = derivations(names)
    if paths is None:
        return None

    for name, path in paths.items():
        print(f"{'reused' if path in known else 'building'} {name}", flush=True)

    missing = [path for path in paths.values() if path not in known]
    succeeded = not missing or build(missing, log_format)
    failed = {path for path in missing if not passed(path)}
    failures = [name for name, path in paths.items() if path in failed]

    return Batch(set(paths.values()) - failed, failures, succeeded)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--log-format", help="the format of nix build")
    parser.add_argument("checks", nargs="*", metavar="CHECK")
    options = parser.parse_args()
    record = cast(Path | None, options.record)
    names = cast(list[str], options.checks)
    if bool(names) == cast(bool, options.all):
        parser.error("name the checks, or give --all")

    if invalid := [name for name in names if not NAME.fullmatch(name)]:
        parser.error(f"invalid check name: {invalid[0]}")

    known: set[str] = set()
    if record and record.exists():
        known = set(record.read_text().splitlines())

    kept: set[str] = set()
    failures: list[str] = []
    succeeded = evaluated = True
    for batch in [names] if names else all_batches():
        result = run(batch, known, cast(str | None, options.log_format))
        if result is None:
            evaluated = False
            failures += [f"{name}: its batch did not evaluate" for name in batch]
        else:
            kept |= result.passed
            failures += result.failures
            succeeded &= result.succeeded

    if record and evaluated:
        record.write_text("".join(f"{path}\n" for path in sorted(kept)))

    for failure in failures:
        print(f"failed {failure}", flush=True)

    return 0 if succeeded and not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())

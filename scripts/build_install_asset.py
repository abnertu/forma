"""Build a self-contained install.sh, by default the release asset of a tagged commit."""

import argparse
import base64
import io
import json
import subprocess
import zipfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
MARKER = "iso_payload=''"
# The flake of Forma (lib/cli/forma/forma/upgrade.py URL).
SOURCE = "github:abnertu/forma"


def build(output: Path, ref: str, machine_input: str) -> None:
    shell = (SCRIPTS / "install.sh").read_text()
    if shell.count(MARKER) != 1:
        raise ValueError("install.sh must contain one ISO payload marker")

    contents = io.BytesIO()
    with zipfile.ZipFile(contents, mode="w") as archive:
        for name, path in (
            ("__main__.py", SCRIPTS / "install_iso.py"),
            ("iso_bootstrap.py", SCRIPTS / "iso_bootstrap.py"),
            ("downloads.py", SCRIPTS.parent / "lib/cli/forma/forma/downloads.py"),
            ("hardware.py", SCRIPTS.parent / "lib/cli/forma/forma/hardware.py"),
            ("mirrors.py", SCRIPTS.parent / "lib/cli/forma/forma/mirrors.py"),
            ("rules.py", SCRIPTS.parent / "lib/cli/forma/forma/rules.py"),
            ("installed.sh", SCRIPTS / "install.sh"),
        ):
            archive.writestr(zipfile.ZipInfo(name), path.read_bytes())

        archive.writestr(
            zipfile.ZipInfo("release.json"),
            json.dumps({"flake": ref, "machineInput": machine_input}),
        )

    payload = base64.b64encode(contents.getvalue()).decode("ascii")
    output.write_text(shell.replace(MARKER, f"iso_payload='{payload}'"))
    output.chmod(0o755)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--ref", help="core reference to embed")
    parser.add_argument(
        "--machine-input",
        help="Forma input of a new machine flake; needs --ref, which is the default",
    )
    args = parser.parse_args()
    ref: str | None = args.ref
    machine_input: str | None = args.machine_input or ref
    if ref is None:
        commit = subprocess.check_output(
            ["git", "-C", SCRIPTS.parent, "rev-parse", "HEAD"], text=True
        ).strip()
        ref = f"{SOURCE}/{commit}"
        version = (SCRIPTS.parent / "VERSION").read_text().strip()
        machine_input = f"{SOURCE}/v{version}"

    output: Path = args.output
    build(output, ref, machine_input or ref)


if __name__ == "__main__":
    main()

"""One run of arch-switch: its native commands, adapters and output."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from nix_adapter import Progress
from nix_adapter.plan import STYLES, styled

from .config import Config
from .sudo import SudoRefresh


class Failure(Exception):
    """A deployment stop: the message to print and the exit status."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class Runner:
    """The configuration, terminal and work directory of one run."""

    def __init__(self, config: Config, verbose: bool, progress: Progress):
        self.config = config
        self.verbose = verbose
        self.progress = progress
        self.root = Path(config["fsRoot"] or "/")
        self.bin = Path(config["nativeBin"])
        self.kernel = os.uname().release
        self.work = Path(tempfile.mkdtemp(prefix="arch-switch-"))
        # The AUR servers that let a fetch of this run reach its limit.
        self.unanswered: set[str] = set()
        self.refresh = SudoRefresh(str(self.bin / "sudo"), config["sudoRefresh"])
        # Its own lines and each adapter have colors on an interactive terminal.
        self.color = (
            not verbose
            and sys.stdout.isatty()
            and sys.stderr.isatty()
            and os.environ.get("TERM", "dumb") != "dumb"
            and "NO_COLOR" not in os.environ
            and not os.environ.get("CI")
        )

    # Native commands own the terminal while they run.
    def native(
        self, command: str, *args: str, capture: bool = False, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        """Run `/usr/bin/<command>` with the terminal released to it.

        Raise `Failure` with the command's exit status when it fails and
        `check` is set; the command has already printed its own diagnostics.
        """
        with self.progress.external_output():
            result = subprocess.run(
                [str(self.bin / command), *args],
                text=True,
                capture_output=capture,
                check=False,
            )

        if check and result.returncode != 0:
            raise Failure("", result.returncode)

        return result

    def root_command(self, command: str, *args: str) -> None:
        """Run a native command through sudo."""
        self.native("sudo", str(self.bin / command), *args)

    def validate_sudo(self) -> None:
        """Run the checked `sudo -v`, then keep its timestamp alive."""
        self.native("sudo", "-v")
        self.refresh.start()

    def styled(self, text: str, kind: str) -> str:
        """Each line of `text` in the plan style of `kind`, on a terminal."""
        return "\n".join(
            styled(line, STYLES[kind], color=self.color and bool(line))
            for line in text.split("\n")
        )

    def say(self, line: str, *, error: bool = False) -> None:
        """Print one line, to stderr when `error` is set."""
        with self.progress.external_output():
            print(line, file=sys.stderr if error else sys.stdout, flush=True)

    def plan_line(self, kind: str, text: str) -> None:
        """Print a plan line, colored by its kind on a terminal."""
        self.say(self.styled(f"{kind} {text}", kind))

    def skip(self, name: str, reason: str) -> None:
        """Report that optional module `name` is skipped, and why."""
        line = f"SKIP optional module {name}: {reason}"
        self.say(self.styled(line, "-"), error=True)

    def report(self, title: str, details: str) -> None:
        """Print `details` under the heading `title` on stderr, if there are any."""
        if details.strip():
            heading = self.styled(f"{title}:", "!")
            self.say(heading + "\n" + details.rstrip("\n"), error=True)

    def adapter(self, name: str, phase: str, manifest: str | None = None) -> int:
        """Run phase `phase` of adapter `name` as root; return its exit status.

        `manifest` replaces the packaged manifest, for a request such as forget.
        """
        entry = self.config["adapters"][name]
        args = [
            self.config["adapterPython"],
            entry["adapter"],
            manifest or entry["manifest"],
            phase,
        ]
        if self.verbose:
            args.append("--verbose")

        if self.color:
            args.append("--color")

        return self.native("sudo", *args, check=False).returncode

    def require(self, name: str, phase: str) -> None:
        """Run an adapter phase; raise `Failure` with its status when it fails."""
        status = self.adapter(name, phase)
        if status != 0:
            raise Failure("", status)

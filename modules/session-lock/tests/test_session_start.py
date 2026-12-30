# pyright: standard
"""Run the start entry of tty1 on a pty, with stand-ins for the system tools."""

import os
import pty
import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path

ENTRY = sys.argv.pop(1)
BASH = sys.argv.pop(1)

# Each stand-in logs its call. `uwsm` runs the scenario of the test.
TOOL = """#!{bash}
echo "${{0##*/}} $*" >>"$HOME/log"
{body}
"""
TOOLS = {
    "systemctl": '[[ -e $HOME/session-runs ]] && : >"$HOME/session-seen"',
    "systemd-run": "",
    "passwd": 'cat "$HOME/status" 2>/dev/null',
    "uwsm": '. "$HOME/scenario"',
    # A login shell runs its command; without one it would be a prompt.
    "shell": 'if [[ $1 == -lc ]]; then eval "$2"; else echo PROMPT >>"$HOME/log"; fi',
}


class StartTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.bin = self.home / "bin"
        self.bin.mkdir()
        for name, body in TOOLS.items():
            path = self.bin / name
            path.write_text(TOOL.format(bash=BASH, body=body))
            path.chmod(0o755)

        for name in ("stty", "rm", "sleep"):
            (self.bin / name).symlink_to(
                next(
                    path
                    for part in os.environ["PATH"].split(":")
                    if (path := Path(part) / name).exists()
                )
            )

        self.skip = self.home / ".local/state/nix-config/session-lock-skip"
        self.skip.parent.mkdir(parents=True)

    def start(self, status: str, scenario: str = "", keys: bytes = b"") -> list[str]:
        """Run the entry once; return the logged calls that decide the session."""
        (self.home / "status").write_text(status)
        (self.home / "scenario").write_text(scenario)
        log = self.home / "log"
        log.write_text("")
        pid, terminal = pty.fork()
        if pid == 0:
            environment = {
                "HOME": str(self.home),
                "PATH": os.environ["PATH"],
                "SHELL": str(self.bin / "shell"),
                "XDG_RUNTIME_DIR": str(self.home),
            }
            os.execve(
                BASH,
                [BASH, ENTRY, str(self.bin), str(self.bin / "passwd")],
                environment,
            )

        self.addCleanup(os.close, terminal)
        deadline = time.monotonic() + 10
        while (ended := os.waitpid(pid, os.WNOHANG))[0] == 0:
            if time.monotonic() > deadline:
                os.killpg(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                self.fail(f"the entry hangs: {log.read_text()}")

            if keys and "uwsm" in log.read_text():
                os.write(terminal, keys)
                keys = b""

            time.sleep(0.02)

        self.status = ended[1]

        return [
            line
            for line in log.read_text().splitlines()
            if line.startswith(("uwsm", "systemd-run", "PROMPT"))
        ]

    LOCKED = (
        "uwsm start -- hyprland.desktop -- --locked-cmd /etc/nix-config/session-lock"
    )
    OPEN = "uwsm start -- hyprland.desktop"

    def test_only_a_positive_answer_starts_unlocked(self):
        for status, expected in {
            "fixture P 2026-01-01 0 99999 7 -1": [self.LOCKED],
            "": [self.LOCKED],
            "passwd: unknown user": [self.LOCKED],
            "fixture L 2026-01-01 0 99999 7 -1": [self.OPEN, "PROMPT"],
            "fixture NP 2026-01-01 0 99999 7 -1": [self.OPEN, "PROMPT"],
        }.items():
            with self.subTest(status=status):
                self.assertEqual(self.start(status), expected)
                # The units that wait for the unlock look at this file.
                gate = self.home / "nix-config-session-locked"
                self.assertEqual(gate.exists(), expected == [self.LOCKED])

    def test_skip_file_opens_one_session_and_gives_no_shell(self):
        self.skip.touch()
        notice, first = self.start("fixture P")
        self.assertTrue(notice.startswith("systemd-run --user"), notice)
        self.assertEqual(first, self.OPEN)
        self.assertFalse(self.skip.exists())
        self.assertEqual(self.start("fixture P"), [self.LOCKED])

    def test_running_session_keeps_the_skip_file(self):
        self.skip.touch()
        (self.home / "session-runs").touch()
        self.assertEqual(self.start("fixture P"), [])
        self.assertTrue(self.skip.exists())

    def test_no_shell_after_a_session_that_ran(self):
        # The session ends only after the watcher has seen it.
        scenario = """
            touch "$HOME/session-runs"
            until [[ -e $HOME/session-seen ]]; do sleep 0.02; done
            sleep 1
            rm "$HOME/session-runs"
        """
        self.assertEqual(self.start("fixture L", scenario), [self.OPEN])

    def test_keys_cannot_stop_the_start(self):
        # Ctrl+C, Ctrl+\\, Ctrl+Z and Ctrl+S, then output that Ctrl+S would hold.
        scenario = "sleep 1; echo output; exit 7"
        self.start("fixture P", scenario, keys=b"\x03\x1c\x1a\x13")
        self.assertEqual(os.waitstatus_to_exitcode(self.status), 7)


if __name__ == "__main__":
    unittest.main()

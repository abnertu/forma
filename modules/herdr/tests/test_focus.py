# pyright: standard
"""Run the focus script against a fake Herdr that records each call."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = json.loads(os.environ["TEST_INPUTS"])["script"]

SEND = "pane send-keys w1:p1 ctrl+h"
FOCUS = "pane focus --direction left --pane w1:p1"


class Focus(unittest.TestCase):
    def press(self, answer: str, send: int = 0) -> list[str]:
        """Return the calls after the query that one key press makes."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "answer").write_text(answer)
            herdr = root / "herdr"
            herdr.write_text(
                f"#!{shutil.which('sh')}\n"
                f'echo "$*" >>{root}/calls\n'
                f"case $2 in process-info) cat {root}/answer ;; send-keys) exit {send} ;; esac\n"
            )
            herdr.chmod(0o755)
            subprocess.run(
                ["sh", SCRIPT, "left", "ctrl+h"],
                env=os.environ
                | {"HERDR_BIN_PATH": str(herdr), "HERDR_ACTIVE_PANE_ID": "w1:p1"},
                check=True,
                timeout=20,
            )

            return (root / "calls").read_text().splitlines()[1:]

    def foreground(self, *commands: str, send: int = 0) -> list[str]:
        processes = [{"name": c.split()[0], "argv": c.split()} for c in commands]
        info = {"result": {"process_info": {"foreground_processes": processes}}}

        return self.press(json.dumps(info), send)

    def test_editor_and_fzf_get_the_key(self) -> None:
        for commands in (
            ["nvim a.txt"],
            ["git commit", "nvim COMMIT_EDITMSG"],
            ["zsh", "zsh", "fzf -e"],
        ):
            with self.subTest(commands=commands):
                self.assertEqual(self.foreground(*commands), [SEND])

    def test_other_programs_lose_the_key(self) -> None:
        for commands in (
            ["zsh"],
            ["claude"],
            ["sh -c x", "nvim --headless -c q"],
            ["nvim -l t.lua"],
        ):
            with self.subTest(commands=commands):
                self.assertEqual(self.foreground(*commands), [FOCUS])

    def test_a_failure_still_moves_the_focus(self) -> None:
        self.assertEqual(self.press("not json"), [FOCUS])
        self.assertEqual(self.press('{"error":{"code":"x"}}'), [FOCUS])
        self.assertEqual(self.foreground("nvim", send=1), [SEND, FOCUS])


if __name__ == "__main__":
    unittest.main()

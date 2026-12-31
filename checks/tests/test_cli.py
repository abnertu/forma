# pyright: standard
"""Run the development recipes with fake Nix: the log format follows the terminal,
and `check` builds every check group even after one fails.

The derivation of the check NAME is NAME.drv. CLI_TEST_FAIL names a check whose
build fails, and CLI_TEST_BROKEN one whose evaluation fails."""

import errno
import json
import os
import pty
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from testing import read_calls

SOURCE = Path(json.loads(os.environ["TEST_INPUTS"])["source"])
FAKE = r"""
import json
import os
from pathlib import Path
import re
import sys

name = Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ["CLI_TEST_LOG"], "a") as log:
    log.write(json.dumps({"command": name, "args": args}) + "\n")
failing = os.environ.get("CLI_TEST_FAIL", "none")
if name == "nix-store":
    if "--query" in args:
        print(args[-1] + "-out")
    raise SystemExit(f"{failing}.drv-out" in args)
if "--apply" in args:
    names = re.findall(r'"([^"]+)"', args[-1])
    if os.environ.get("CLI_TEST_BROKEN") in names:
        raise SystemExit("error: fixture evaluation")
    print(json.dumps({check: check + ".drv" for check in names}))
    raise SystemExit(0)
if args[:1] == ["eval"]:
    print(os.environ.get("CLI_TEST_GROUPS", "{}"))
    raise SystemExit(0)
print("fixture stdout")
print("fixture stderr", file=sys.stderr)
if f"{failing}.drv^*" in args:
    raise SystemExit(1)
raise SystemExit(int(os.environ.get("CLI_TEST_EXIT", "0")))
"""


class RecipeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(
            self.enterContext(tempfile.TemporaryDirectory(prefix="cli fixtures "))
        )
        self.project = self.root / "project with spaces"
        (self.project / "lib/cli").mkdir(parents=True)
        # The Nix sandbox has no /usr/bin/env; keep each recipe intact while
        # selecting the same Bash interpreter from the isolated test PATH.
        (self.project / "Justfile").write_text(
            (SOURCE / "Justfile")
            .read_text()
            .replace("#!/usr/bin/env bash", f"#!{shutil.which('bash')}")
        )
        for name in ("nix.sh", "output.sh"):
            shutil.copyfile(SOURCE / "lib/cli" / name, self.project / "lib/cli" / name)

        (self.project / "scripts").mkdir()
        shutil.copyfile(
            SOURCE / "scripts/build_checks.py",
            self.project / "scripts/build_checks.py",
        )
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("nix", "nix-store"):
            path = self.bin / name
            path.write_text(f"#!{sys.executable}\n" + FAKE)
            path.chmod(0o755)

        self.log = self.root / "commands.jsonl"

    def invoke(self, *args, terminal=False, environment=None):
        self.log.write_text("")
        env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "TERM": "xterm-256color",
            "CLI_TEST_LOG": str(self.log),
        } | (environment or {})
        command = ["just", "--justfile", str(self.project / "Justfile"), *args]
        if not terminal:
            return subprocess.run(command, env=env, capture_output=True, text=True)

        master, slave = pty.openpty()
        try:
            process = subprocess.Popen(
                command, env=env, stdout=subprocess.PIPE, stderr=slave
            )
            os.close(slave)
            slave = -1
            stdout, _ = process.communicate(timeout=15)
            chunks = []
            while True:
                try:
                    chunk = os.read(master, 4096)
                except OSError as error:
                    if error.errno == errno.EIO:
                        break

                    raise

                if not chunk:
                    break

                chunks.append(chunk)

            return subprocess.CompletedProcess(
                command, process.returncode, stdout.decode(), b"".join(chunks).decode()
            )
        finally:
            os.close(master)
            if slave >= 0:
                os.close(slave)

    def calls(self, name="nix"):
        return [call for call in read_calls(self.log) if call["command"] == name]

    def built(self):
        """The checks of each build, in order."""
        return [
            [arg.removesuffix(".drv^*") for arg in call["args"] if ".drv^" in arg]
            for call in self.calls()
            if "build" in call["args"]
        ]

    def test_terminal_log_format_and_plain_modes(self):
        for environment, expected in (
            ({}, "bar-with-logs"),
            ({"NO_COLOR": ""}, "raw"),
            ({"CI": "true"}, "raw"),
            ({"TERM": "dumb"}, "raw"),
        ):
            with self.subTest(environment=environment):
                for recipe in ("build", "check-fast"):
                    result = self.invoke(recipe, terminal=True, environment=environment)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    argv = next(
                        call["args"] for call in self.calls() if "build" in call["args"]
                    )
                    self.assertEqual(argv[argv.index("--log-format") + 1], expected)

    def test_check_builds_each_group_and_fails_after_a_failed_group(self):
        groups = {"vm": ["vm-a", "vm-b"], "package": ["pkg"], "other": ["o-1", "o-2"]}
        result = self.invoke(
            "check",
            environment={"CLI_TEST_GROUPS": json.dumps(groups), "CLI_TEST_FAIL": "pkg"},
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(
            self.built(), [["o-1", "o-2"], ["pkg"], ["vm-a"], ["vm-b"]], result.stderr
        )
        self.assertEqual(result.stdout.splitlines()[-1], "failed pkg")

    def test_check_names_a_batch_that_does_not_evaluate_and_builds_the_next(self):
        groups = {"vm": ["vm-a"], "package": ["pkg"], "other": ["o-1", "o-2"]}
        result = self.invoke(
            "check",
            environment={
                "CLI_TEST_GROUPS": json.dumps(groups),
                "CLI_TEST_BROKEN": "o-2",
            },
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.built(), [["pkg"], ["vm-a"]], result.stderr)
        self.assertEqual(
            result.stdout.splitlines()[-2:],
            [f"failed {name}: its batch did not evaluate" for name in ("o-1", "o-2")],
        )

    def test_check_fast_ends_with_the_name_of_a_failed_check(self):
        result = self.invoke("check-fast", environment={"CLI_TEST_FAIL": "source-lint"})
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], "failed source-lint")

    def test_check_fails_without_building_on_a_missing_or_empty_group(self):
        for groups in (
            {"vm": ["vm-a"], "package": ["pkg"]},
            {"vm": ["vm-a"], "package": [], "other": ["o-1"]},
        ):
            with self.subTest(groups=groups):
                result = self.invoke(
                    "check", environment={"CLI_TEST_GROUPS": json.dumps(groups)}
                )
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.built(), [])


if __name__ == "__main__":
    unittest.main()

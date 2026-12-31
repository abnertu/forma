# pyright: standard
"""Build checks with a fake nix and a fake nix-store.

The fakes follow Nix 2.36: a build with --keep-going exits 1 when one check
fails, and says nothing about the others on stdout. `nix-store --check-validity`
exits 0 without an argument.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = json.loads(os.environ["TEST_INPUTS"])["script"]

FAKE = """\
import json, os, re, sys
from pathlib import Path

path = Path(os.environ["FAKE_NIX"])
state = json.loads(path.read_text())
drvs, arguments = state["drvs"], sys.argv[2:]
match [sys.argv[1], *arguments]:
    case ["nix", "eval", *_]:
        names = re.findall(r'"([^"]+)"', arguments[arguments.index("--apply") + 1])
        if any(name not in drvs for name in names):
            sys.exit("error: attribute missing")
        print(json.dumps({name: drvs[name] for name in names}))
    case ["nix", "build", *options]:
        built = [item.removesuffix("^*") for item in options if item.endswith("^*")]
        failed = [drv for drv in built if drv in state["failing"]]
        if failed and "--keep-going" not in options:
            sys.exit("the other checks did not build")
        state["built"] += built
        state["valid"] += [f"{drv}-out" for drv in built if drv not in failed + state["lost"]]
        path.write_text(json.dumps(state))
        sys.exit(1 if failed else 0)
    case ["nix-store", "--query", "--outputs", drv]:
        if drv not in state["bare"]:
            print(f"{drv}-out")
    case ["nix-store", "--check-validity", *outputs]:
        sys.exit(any(output not in state["valid"] for output in outputs))
    case other:
        sys.exit(f"unexpected call: {other}")
"""


class BuildChecksTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "fake.py").write_text(FAKE)
        for name in ("nix", "nix-store"):
            tool = self.root / name
            tool.write_text(
                f'#!/bin/sh\nexec "{sys.executable}" "{self.root}/fake.py" {name} "$@"\n'
            )
            tool.chmod(0o755)

        self.record = self.root / "record"
        self.state = self.root / "state.json"
        self.nix()

    def nix(self, **scenario) -> None:
        """Three checks. `failing` ones fail, `lost` ones leave no valid output,
        and `bare` ones name no output."""
        state = {
            "drvs": {name: f"/nix/store/{name}.drv" for name in ("a", "b", "c")},
            **{key: [] for key in ("built", "valid", "failing", "lost", "bare")},
        }
        self.state.write_text(json.dumps(state | scenario))

    def run_script(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, SCRIPT, *arguments],
            env=os.environ
            | {
                "PATH": f"{self.root}:{os.environ['PATH']}",
                "FAKE_NIX": str(self.state),
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def recorded(self, *names: str) -> subprocess.CompletedProcess[str]:
        return self.run_script("--record", str(self.record), *names)

    def built(self) -> list[str]:
        return json.loads(self.state.read_text())["built"]

    def test_a_recorded_check_is_reused_and_stays_recorded(self) -> None:
        self.record.write_text("/nix/store/a.drv\n/nix/store/old.drv\n")
        result = self.recorded("a", "b")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.built(), ["/nix/store/b.drv"])
        self.assertIn("reused a\n", result.stdout)
        self.assertEqual(
            self.record.read_text(), "/nix/store/a.drv\n/nix/store/b.drv\n"
        )

    def test_a_failed_check_is_not_recorded(self) -> None:
        for scenario in ("failing", "lost", "bare"):
            with self.subTest(scenario):
                self.record.unlink(missing_ok=True)
                self.nix(**{scenario: ["/nix/store/b.drv"]})
                result = self.recorded("a", "b", "c")
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertTrue(result.stdout.endswith("building c\nfailed b\n"))
                self.assertEqual(
                    self.record.read_text(), "/nix/store/a.drv\n/nix/store/c.drv\n"
                )

    def test_without_a_record_each_check_builds(self) -> None:
        self.record.write_text("/nix/store/a.drv\n")
        self.assertEqual(self.run_script("a", "b").returncode, 0)
        self.assertEqual(self.built(), ["/nix/store/a.drv", "/nix/store/b.drv"])
        self.assertEqual(self.record.read_text(), "/nix/store/a.drv\n")

    def test_no_check_and_an_unknown_check_fail(self) -> None:
        self.record.write_text("/nix/store/a.drv\n")
        for names in ((), ("a", "unknown")):
            with self.subTest(names):
                self.assertNotEqual(self.recorded(*names).returncode, 0)
                self.assertEqual(self.built(), [])
                self.assertEqual(self.record.read_text(), "/nix/store/a.drv\n")


if __name__ == "__main__":
    unittest.main()

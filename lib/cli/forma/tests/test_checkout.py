# pyright: standard
"""The readers of the machine's values against the fixture, with the real Nix.

Inputs: the directory that holds the package forma, the directory of
noctalia-config, and a JSON file with the `lib` values of the fixture that both
read.
"""

import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

INPUTS = json.loads(os.environ["TEST_INPUTS"])
CLI, PREFERENCES, VALUES = (
    Path(INPUTS[name]) for name in ("cli", "preferences", "values")
)
sys.path[:0] = [str(CLI), str(PREFERENCES)]

from forma import checkhealth  # noqa: E402
from forma.machine import Machine  # noqa: E402

sync = importlib.import_module("sync")


class CheckoutTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo = root / "repo"
        self.repo.mkdir()
        shutil.copyfile(VALUES, self.repo / "lib.json")
        (self.repo / "flake.nix").write_text(
            "{ outputs = _: { lib = builtins.fromJSON (builtins.readFile ./lib.json); }; }"
        )
        self.expected = json.loads(VALUES.read_text())
        environment = {
            "HOME": str(root),
            "NIX_CONFIG": "experimental-features = nix-command flakes\n"
            f"store = local?store={root}/store&state={root}/state&log={root}/log",
        }
        patched = mock.patch.dict(os.environ, environment)
        patched.start()
        self.addCleanup(patched.stop)
        for command in (["init", "-q"], ["add", "."]):
            subprocess.run(["git", "-C", self.repo, *command], check=True)

    def test_checkhealth_reads_each_value_in_one_evaluation(self):
        expected = dict(self.expected["checkhealth"])
        selections = expected.pop("noctalia")
        for user, tool, own in (
            ("fixture", "found", {"noctalia": selections["fixture"]}),
            ("undeclared", "found", {"noctalia": None}),
            # Without noctalia-config, no home is evaluated.
            ("fixture", None, {}),
        ):
            checkout = checkhealth.Checkout(Machine(self.repo, verbose=False))
            with (
                self.subTest(user=user, tool=tool),
                mock.patch.object(
                    checkhealth.pwd,
                    "getpwuid",
                    return_value=SimpleNamespace(pw_name=user),
                ),
                mock.patch.object(checkhealth.shutil, "which", return_value=tool),
            ):
                checkout.value("manifest", "packages")
                self.assertEqual(checkout.values, expected | own)

    def test_noctalia_config_reads_the_selection_of_its_home(self):
        nix = shutil.which("nix")
        assert nix is not None
        selection = self.expected["noctalia"]["fixture"]
        self.assertTrue(selection["enabled"])
        found = sync.Sync(
            self.repo,
            "fixture",
            selection["home"],
            *(self.repo.parent / name for name in ("config", "state", "control")),
            system_bin=Path(nix).parent,
        ).preferences()
        assert found is not None
        self.assertEqual(found.snapshot, Path(selection["snapshotFile"]).read_bytes())


if __name__ == "__main__":
    unittest.main()

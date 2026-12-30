# pyright: standard
"""Assert systemd relationships on generated units, including repeated keys."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

EXPECTED = json.loads(Path(sys.argv.pop()).read_text())
UNITS = Path(sys.argv.pop())


def unit(name):
    values = {}
    for line in (UNITS / (name + ".service")).read_text().splitlines():
        key, separator, value = line.partition("=")
        if separator:
            values.setdefault(key, []).extend(
                value.split()
                if key in {"After", "Before", "Wants", "Requires", "WantedBy", "PartOf"}
                else [value]
            )

    return values


class SessionTests(unittest.TestCase):
    def test_launcher_wait_bounds_slow_calls_and_degrades(self):
        _bash, script, _busctl, _sleep, _seconds = unit("vicinae")["ExecStartPre"][
            0
        ].split()
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / "busctl"
            # Only a wait that a mode must not reach is longer than the time limit.
            for mode, seconds in (("ready", 600), ("unavailable", 1), ("hung", 1)):
                fake.write_text(
                    f"#!{sys.executable}\n"
                    "import sys, time\n"
                    f"mode = {mode!r}\n"
                    "if mode == 'ready': raise SystemExit(0)\n"
                    "if mode == 'hung':\n"
                    "    timeout = next((float(a.split('=')[1][:-1]) "
                    "for a in sys.argv if a.startswith('--timeout=') "
                    "and a.endswith('s')), 600)\n"
                    "    time.sleep(timeout)\n"
                    "raise SystemExit(1)\n"
                )
                fake.chmod(0o755)
                with self.subTest(mode):
                    subprocess.run(
                        ["bash", script, str(fake), "sleep", str(seconds)],
                        check=True,
                        timeout=30,
                    )

    def test_noctalia_storage_keeps_its_key_out_of_the_home(self):
        storage = UNITS / "../../noctalia/storage.toml"
        self.assertEqual(storage.exists(), EXPECTED["storage"])
        self.assertFalse(
            (
                UNITS / "../../.." / ".local/share/noctalia/file-key-v1/master-key"
            ).exists()
        )

    def test_overview_unit_comes_with_its_configuration(self):
        # The unit follows the graphical-session switch; so must its files.
        self.assertTrue((UNITS / "quickshell-overview.service").exists())
        self.assertTrue((UNITS / "../../quickshell/overview/shell.qml").exists())

    def test_tray_consumers_and_degraded_launcher(self):
        names = ["tailscale-systray", "vesktop", "vicinae"]
        if EXPECTED["openrazer"]:
            names.append("polychromatic-tray")

        for name in names:
            config = unit(name)
            self.assertIn("noctalia.service", config["After"])
            self.assertIn("noctalia.service", config["Wants"])
            self.assertIn("graphical-session.target", config["PartOf"])


if __name__ == "__main__":
    unittest.main()

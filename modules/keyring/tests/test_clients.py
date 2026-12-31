# pyright: standard
"""New clients call a gnome-keyring daemon at once, and the daemon answers each.

The daemon can handle the first call of a client before it registers it. The
unpatched daemon then aborts, about one time in some hundred calls. One core
hides the fault, so the test needs two.

The test starts a bus of its own, so no call reaches the keyring of a user.
"""

import json
import os
import subprocess
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DAEMON = json.loads(os.environ["TEST_INPUTS"])["daemon"]
SECONDS = 15
SERVICE = "org.freedesktop.secrets"
ROOT = "/org/freedesktop/secrets"
SECRET = "org.freedesktop.Secret"
READ = (
    *("get-property", SERVICE, f"{ROOT}/collection/login"),
    *(f"{SECRET}.Collection", "Locked"),
)
OPEN = (
    "call",
    SERVICE,
    ROOT,
    f"{SECRET}.Service",
    "OpenSession",
    "sv",
    "plain",
    "s",
    "",
)

# A bus that starts no service.
BUS = """\
<busconfig>
  <type>session</type>
  <listen>unix:dir={runtime}</listen>
  <policy context="default">
    <allow send_destination="*"/>
    <allow receive_sender="*"/>
    <allow own="*"/>
  </policy>
</busconfig>
"""


def busctl(*arguments: str) -> subprocess.CompletedProcess[str]:
    """One call from a client of its own."""
    return subprocess.run(
        ["busctl", "--user", "--timeout=5", *arguments],
        capture_output=True,
        text=True,
        check=False,
    )


class ClientsTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        runtime = Path(temporary.name) / "run"
        runtime.mkdir(mode=0o700)
        os.environ |= {"HOME": temporary.name, "XDG_RUNTIME_DIR": str(runtime)}
        os.environ["XDG_DATA_HOME"] = f"{temporary.name}/data"
        config = Path(temporary.name) / "bus.conf"
        config.write_text(BUS.format(runtime=runtime))
        bus = subprocess.Popen(
            ["dbus-daemon", f"--config-file={config}", "--nofork", "--print-address"],
            stdout=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(bus.wait)
        self.addCleanup(bus.terminate)
        assert bus.stdout
        self.addCleanup(bus.stdout.close)
        address = bus.stdout.readline().strip()
        self.assertIn(str(runtime), address, "the private bus did not start")
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = address
        self.daemon = subprocess.Popen(
            [DAEMON, "--unlock", "--components=secrets", "--foreground"],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
        )
        self.addCleanup(self.daemon.wait)
        self.addCleanup(self.daemon.terminate)
        assert self.daemon.stdin
        self.daemon.stdin.write(b"synthetic")
        self.daemon.stdin.close()

        # The monitor asks the bus, so it is no client of the daemon.
        deadline = time.monotonic() + 30
        while busctl("status", SERVICE).returncode != 0:
            self.assertLess(time.monotonic(), deadline, "the daemon took no name")
            time.sleep(0.1)

    def test_the_first_call_of_each_client_gets_its_answer(self) -> None:
        self.assertGreaterEqual(len(os.sched_getaffinity(0)), 2, "needs two cores")
        end = time.monotonic() + SECONDS
        with ThreadPoolExecutor(4) as pool:
            while time.monotonic() < end:
                for result in pool.map(lambda call: busctl(*call), (READ, OPEN) * 10):
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertRegex(result.stdout, r'^(b false|vo s "" "/)')

        self.assertIsNone(self.daemon.poll(), "the daemon ended")


if __name__ == "__main__":
    unittest.main()

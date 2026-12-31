# pyright: standard
"""Run update_patched.py on a small source, with a fake nix and local release files.

Most cases use gnome-keyring, whose package has an epoch, checksums on several
lines and an install script.
"""

import datetime
import http.server
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path

INPUTS = json.loads(os.environ["TEST_INPUTS"])

PKGBUILD = """\
# Packaged as {version}
pkgver={version}
pkgrel={release}
install=gnome-keyring.install
b2sums=('sum of {version}'
        'sum of the other source of {version}')  # two sources
depends=({depends})
validpgpkeys=(A)
"""
INSTALL = "post_install() {\n  true\n}\n"
FAKE_NIX = """\
#!/bin/sh
case "$*" in
  "flake prefetch --json github:noctalia-dev/noctalia/v5.10.0") ;;
  "flake prefetch --json gitlab:GNOME/gnome-keyring/5.10.0?host=gitlab.gnome.org") ;;
  *) exit 9 ;;
esac
printf '{"hash": "sha256-new", "storePath": "%s"}' "$FAKE_SOURCE"
"""


def lines(*changed: str) -> str:
    """A file whose lines are far enough apart for separate hunks."""
    names = {name.lower(): name for name in changed}

    return "".join(
        f"{names.get(word, word)}\n" + "".join(f"{word}{n}\n" for n in range(8))
        for word in ("alpha", "beta", "gamma")
    )


class Archive(http.server.BaseHTTPRequestHandler):
    """The archive without the last `missing` days: the package database of the
    newest day, or `status` alone."""

    missing = 0
    status = 200
    database = b""

    def days(self) -> list[datetime.date]:
        """The newest day. The test can run over midnight UTC, so also the one before."""
        today = datetime.datetime.now(datetime.UTC).date()

        return [today - datetime.timedelta(days=self.missing + ago) for ago in (1, 2)]

    def do_HEAD(self) -> None:
        found = any(f"/{day:%Y/%m/%d}/" in self.path for day in self.days())
        self.send_response(200 if found else 404)
        self.end_headers()

    def do_GET(self) -> None:
        days = self.days()
        found = self.path in {
            f"/{day:%Y/%m/%d}/extra/os/x86_64/extra.db" for day in days
        }
        self.send_response(self.status if found else 400)
        self.end_headers()
        if found and self.status == 200:
            self.wfile.write(self.database)

    def log_message(self, format: str, *args: object) -> None:
        pass


class UpdatePatchedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server = http.server.HTTPServer(("127.0.0.1", 0), Archive)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.archive("gnome-keyring-1:5.10.0-2")
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.module = self.root / "repo/modules/keyring"
        self.module.mkdir(parents=True)
        (self.root / "bin").mkdir()
        nix = self.root / "bin/nix"
        nix.write_text(FAKE_NIX)
        nix.chmod(0o755)
        (self.module / "gnome-keyring.install").write_text(INSTALL)
        # The series: Alpha first, then Beta on top of it.
        self.patch("alpha.patch", lines(), lines("ALPHA"))
        self.patch("beta.patch", lines("ALPHA"), lines("ALPHA", "BETA"))
        # The digest of the pinned release, from the message that reports it.
        self.pin("5.8.0")
        self.arch("5.9.0")
        message = self.run_script().stderr
        self.assertIn("Arch changed the PKGBUILD", message)
        self.pin("5.9.0", packaging=message.split()[-1])
        self.arch("5.10.0", release="2")
        self.source(lines())

    def patch(self, name: str, old: str, new: str) -> None:
        for side, text in (("a", old), ("b", new)):
            (self.root / side).mkdir(exist_ok=True)
            (self.root / side / "file").write_text(text)

        diff = subprocess.run(
            ["diff", "-u", "a/file", "b/file"],
            cwd=self.root,
            stdout=subprocess.PIPE,
            text=True,
            check=False,
        )
        (self.module / name).write_text(diff.stdout)

    def pin(self, version: str, packaging: str = "unknown") -> None:
        (self.module / "source.json").write_text(
            json.dumps(
                {
                    "version": version,
                    "hash": "sha256-old",
                    "archEpoch": 1,
                    "archRelease": "1",
                    "archPackaging": packaging,
                    "patchRevision": 3,
                    "patches": ["alpha.patch", "beta.patch"],
                }
            )
        )

    def arch(
        self, version: str, release: str = "1", depends: str = "bash", epoch: int = 1
    ) -> None:
        (self.root / "arch.json").write_text(
            json.dumps({"pkgver": version, "pkgrel": release, "epoch": epoch})
        )
        tag = f"{epoch}-{version}-{release}" if epoch else f"{version}-{release}"
        directory = self.root / "packaging" / tag
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "PKGBUILD").write_text(
            PKGBUILD.format(version=version, release=release, depends=depends)
        )
        (directory / "gnome-keyring.install").write_text(INSTALL)

    def archive(self, *packages: str, status: int = 200) -> None:
        """Serve a database that holds `packages`."""
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w:gz") as database:
            for package in packages:
                database.addfile(tarfile.TarInfo(f"{package}/desc"))

        Archive.database, Archive.status = stream.getvalue(), status
        Archive.missing = 0

    def source(self, text: str) -> None:
        (self.root / "source").mkdir(exist_ok=True)
        (self.root / "source/file").write_text(text)

    def run_script(
        self, package: str = "gnome-keyring"
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                INPUTS["script"],
                package,
                f"--repo={self.root}/repo",
                f"--arch-url=file://{self.root}/arch.json",
                f"--packaging-url=file://{self.root}/packaging",
                f"--archive-url=http://127.0.0.1:{self.server.server_port}",
            ],
            env={
                **os.environ,
                "PYTHONPATH": INPUTS["modules"],
                "PATH": f"{self.root}/bin:{os.environ['PATH']}",
                "FAKE_SOURCE": f"{self.root}/source",
                "FORMA_TEST_ARCHIVE": f"http://127.0.0.1:{self.server.server_port}",
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def state(self) -> dict[str, str]:
        return {path.name: path.read_text() for path in self.module.iterdir()}

    def assert_refused(self, cause: str) -> None:
        before = self.state()
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(cause, result.stderr)
        self.assertEqual(self.state(), before)

    def test_new_release_moves_the_pin_and_drops_a_merged_patch(self) -> None:
        self.source(lines("ALPHA"))
        result = self.run_script()
        self.assertEqual((result.returncode, result.stdout), (0, "1:5.10.0-2\n"))
        pin = json.loads((self.module / "source.json").read_text())
        self.assertEqual(
            (pin["version"], pin["hash"], pin["archRelease"], pin["patchRevision"]),
            ("5.10.0", "sha256-new", "2", 1),
        )
        self.assertEqual(pin["patches"], ["beta.patch"])
        self.assertEqual(
            set(self.state()), {"source.json", "beta.patch", "gnome-keyring.install"}
        )

    def test_release_with_every_patch_leaves_an_empty_series(self) -> None:
        self.source(lines("ALPHA", "BETA"))
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        pin = json.loads((self.module / "source.json").read_text())
        self.assertEqual((pin["version"], pin["patches"]), ("5.10.0", []))

    def test_package_without_an_epoch_and_an_install_script_moves_too(self) -> None:
        pin = json.loads((self.module / "source.json").read_text())
        (self.module / "gnome-keyring.install").unlink()
        self.module = self.module.rename(self.module.with_name("noctalia"))
        self.arch("5.10.0", release="2", epoch=0)
        self.archive("noctalia-5.10.0-2")
        packaging = self.root / "packaging/5.10.0-2"
        (packaging / "gnome-keyring.install").unlink()
        text = (packaging / "PKGBUILD").read_text()
        (packaging / "PKGBUILD").write_text(
            text.replace("install=gnome-keyring.install\n", "")
        )
        # The digest of this shape, again from the message.
        pin["archEpoch"] = 0
        (self.module / "source.json").write_text(json.dumps(pin))
        message = self.run_script("noctalia").stderr
        self.assertIn("Arch changed the PKGBUILD", message)
        pin["archPackaging"] = message.split()[-1]
        (self.module / "source.json").write_text(json.dumps(pin))
        result = self.run_script("noctalia")
        self.assertEqual((result.returncode, result.stdout), (0, "5.10.0-2\n"))

    def test_patch_that_needs_fuzz_stops_the_update(self) -> None:
        self.source(lines().replace("alpha5\n", "changed\n"))
        self.assert_refused("beta.patch does not apply")

    def test_changed_arch_packaging_stops_the_update(self) -> None:
        self.arch("5.10.0", release="2", depends="bash cairo")
        self.assert_refused("Arch changed the PKGBUILD")

    def test_changed_install_script_stops_the_update(self) -> None:
        directory = self.root / "packaging/1-5.10.0-2"
        (directory / "gnome-keyring.install").write_text("post_install() { false; }\n")
        self.assert_refused("Arch changed gnome-keyring.install")

    def test_changed_epoch_stops_the_update(self) -> None:
        # The epoch makes this release newer than the pin, although its version is not.
        self.arch("5.8.0", epoch=2)
        self.archive("gnome-keyring-2:5.8.0-1")
        self.assert_refused("epoch 2")

    def test_a_day_that_the_archive_lacks_does_not_stop_the_update(self) -> None:
        Archive.missing = 2
        result = self.run_script()
        self.assertEqual((result.returncode, result.stdout), (0, "1:5.10.0-2\n"))

    def test_release_waits_until_the_archive_date_holds_it(self) -> None:
        before = self.state()
        # The database of a day before the release, and a day without a database.
        for packages, status in ((("gnome-keyring-1:5.9.0-1",), 200), ((), 404)):
            with self.subTest(status=status):
                self.archive(*packages, status=status)
                result = self.run_script()
                self.assertEqual((result.returncode, result.stdout), (0, ""))
                self.assertEqual(self.state(), before)

        self.archive(status=503)
        self.assert_refused("503")
        # A patch that does not fit is reported before the wait.
        self.archive()
        self.source(lines().replace("alpha5\n", "changed\n"))
        self.assert_refused("beta.patch does not apply")


if __name__ == "__main__":
    unittest.main()

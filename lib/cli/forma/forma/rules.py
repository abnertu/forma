"""Rules that the CLI and the ISO bootstrap share.

The ISO bundle carries this module without the package, so it imports only
the standard library.
"""

from __future__ import annotations

import datetime
import os
import re
import urllib.error
import urllib.request

# A user or host name that useradd and hostnamectl both accept.
NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")
# The literal `arch.snapshot` line of configuration.nix. A date update keeps
# the rest of the line, such as a trailing comment.
SNAPSHOT = re.compile(r'^(\s*arch\.snapshot\s*=\s*")(\d{4}-\d{2}-\d{2})(";)', re.M)
# The Arch Linux Archive and its official mirror. `platforms/arch` writes both
# into the mirrorlist, so a day that either one holds can be installed.
ARCHIVES = (
    [os.environ["FORMA_TEST_ARCHIVE"]]
    if os.environ.get("FORMA_TEST_ARCHIVE")
    else [
        "https://archive.archlinux.org/repos",
        "https://umea.archive.pkgbuild.com/repos",
    ]
)
ARCHIVE_DAYS = 7
ARCHIVE_TIMEOUT = 20


class ArchiveError(Exception):
    """The Arch Linux Archive did not answer, or it holds no recent day."""


def valid_date(text: str) -> bool:
    """Whether `text` is a calendar date in the form YYYY-MM-DD."""
    try:
        return datetime.date.fromisoformat(text).isoformat() == text
    except ValueError:
        return False


def yesterday() -> datetime.date:
    """Yesterday in UTC: the newest day that the Arch Linux Archive can complete."""
    return datetime.datetime.now(datetime.UTC).date() - datetime.timedelta(days=1)


def newest_snapshot() -> str:
    """The newest day before today that the Arch Linux Archive holds.

    The archive can lack a day, such as 2026-12-30. Raise `ArchiveError` when
    it holds none of the last days, or when it does not answer.
    """
    newest = yesterday()
    for age in range(ARCHIVE_DAYS):
        day = newest - datetime.timedelta(days=age)
        if archived(day):
            return day.isoformat()

    raise ArchiveError(
        f"the Arch Linux Archive holds none of the {ARCHIVE_DAYS} days up to {newest}"
    )


def archived(day: datetime.date) -> bool:
    """Whether the archive holds the package databases of `day`.

    Only a 404 says that a day is missing. Another error is no answer.
    """
    missing = False
    problem = ""
    for archive in ARCHIVES:
        url = f"{archive}/{day:%Y/%m/%d}/core/os/x86_64/core.db"
        request = urllib.request.Request(url, method="HEAD")
        try:
            with urllib.request.urlopen(request, timeout=ARCHIVE_TIMEOUT):
                return True
        except urllib.error.HTTPError as error:
            if error.code == 404:
                missing = True
            else:
                problem = f"{url}: {error}"
        except OSError as error:
            problem = f"{url}: {error}"

    if not missing:
        raise ArchiveError(f"the Arch Linux Archive does not answer: {problem}")

    return False

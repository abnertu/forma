"""Repeat a failed download from the Arch Linux Archive.

The ISO bootstrap bundles this module, and arch-switch imports it.
"""

from collections.abc import Callable

# A stall of the archive ends every transfer in flight. Its official mirror can
# lack a recent package, so a repeat asks the archive again.
ARCHIVE_DOWNLOADS = 3


def repeat_download(
    run: Callable[[], int], failure: str, say: Callable[[str], None]
) -> int:
    """Call `run` until it returns 0, up to `ARCHIVE_DOWNLOADS` times; return the
    last status.

    pacman keeps the complete files and resumes each `.part` file. "HTTP server
    does not seem to support byte ranges" also stands for a 404 or a 503 of the
    server, so a repeat keeps the `.part` files. A negative status, from a
    signal, ends the runs.
    """
    status = run()
    for number in range(2, ARCHIVE_DOWNLOADS + 1):
        if status <= 0:
            break

        say(f"{failure} ({number} of {ARCHIVE_DOWNLOADS})")
        status = run()

    return status

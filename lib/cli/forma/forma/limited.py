"""Run a command that must not outlive its limit.

arch-switch (platforms/arch/orchestration) imports this module too.
"""

from __future__ import annotations

import contextlib
import os
import shlex
import signal
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

# The status of a command that reached its limit, as timeout(1) gives it.
EXPIRED = 124
# The seconds to read the output that a killed command left. A process that
# moved to its own session survives the kill and can hold the pipes open.
DRAIN = 1


def kill_group(process: subprocess.Popen[bytes]) -> tuple[bytes, bytes]:
    """Kill the process group that `process` leads; return the output so far."""
    # The group is gone when every process in it ended by itself.
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)

    try:
        return process.communicate(timeout=DRAIN)
    except subprocess.TimeoutExpired as expired:
        return expired.stdout or b"", expired.stderr or b""


def limited_run(
    command: Sequence[str],
    limit: float,
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run `command` with captured output for at most `limit` seconds.

    At the limit, kill it with its children, and return the status `EXPIRED`
    with the partial output and a last stderr line that names the command. The
    command has its own session, so it cannot prompt on the terminal, and Ctrl-C
    does not reach it: an interrupt of this process kills it in the same way.
    """
    with subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=cwd,
        env=env,
        start_new_session=True,
    ) as process:
        try:
            stdout, stderr = process.communicate(timeout=limit)
            status = process.returncode
        except subprocess.TimeoutExpired:
            stdout, stderr = kill_group(process)
            line = f"{shlex.join(command)} did not finish within {limit:g} s\n"
            stderr = b"".join((stderr, b"\n" if stderr else b"", line.encode()))
            status = EXPIRED
        except BaseException:
            kill_group(process)
            raise

    return subprocess.CompletedProcess(command, status, stdout, stderr)


def decoded(
    result: subprocess.CompletedProcess[bytes],
) -> subprocess.CompletedProcess[str]:
    """`result` as text; a byte that is not UTF-8 becomes a visible escape."""
    stdout, stderr = (
        stream.decode("utf-8", "backslashreplace")
        for stream in (result.stdout, result.stderr)
    )

    return subprocess.CompletedProcess(result.args, result.returncode, stdout, stderr)

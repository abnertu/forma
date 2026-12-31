"""The refresh of the sudo timestamp during a long run."""

from __future__ import annotations

import subprocess
import threading

# The seconds a `sudo -n -v` of the timestamp refresh may run. A renewal
# can block while another sudo waits at its prompt.
SUDO_RENEW_LIMIT = 10


def renew_sudo(sudo: str) -> subprocess.Popen[bytes]:
    """Start `sudo -n -v`, which renews a valid timestamp and never asks.

    arch-switch is its parent, as for every stage, so the renewal serves
    each sudo `timestamp_type`. Nothing reaches the terminal.
    """
    return subprocess.Popen(
        [sudo, "-n", "-v"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def kill_renewal(process: subprocess.Popen[bytes]) -> None:
    """Kill and reap a renewal. sudo runs with real uid 0 and can refuse
    the signal; it then ends by itself, and nothing waits for it."""
    try:
        process.kill()
    except (PermissionError, ProcessLookupError):
        return

    process.wait()


def renewed(process: subprocess.Popen[bytes]) -> bool:
    """Wait for a renewal; kill it at its limit, as a refusal."""
    try:
        return process.wait(SUDO_RENEW_LIMIT) == 0
    except subprocess.TimeoutExpired:
        kill_renewal(process)
        return False


class SudoRefresh:
    """Renew the sudo timestamp at an interval, so a deployment asks once.

    The refresh only extends a timestamp that the operator opened at sudo's
    own prompt. One refusal ends it without a message, so a policy without
    a timestamp logs no refusal for each interval. A later successful
    validation starts it again. A validation while a renewal is in flight
    outlives the refusal of that renewal.
    """

    def __init__(self, sudo: str, interval: float):
        self.sudo = sudo
        self.interval = interval
        self.lock = threading.Lock()
        # The stop event of the running refresh, and its command in flight.
        self.stopping: threading.Event | None = None
        self.running: subprocess.Popen[bytes] | None = None
        # Whether `start` was called since the last renewal began.
        self.restarted = False

    def start(self) -> None:
        """Start the refresh, or keep the running one past a refusal in flight."""
        with self.lock:
            self.restarted = True
            if self.stopping is None:
                self.stopping = threading.Event()
                threading.Thread(
                    target=self.run, args=(self.stopping,), daemon=True
                ).start()

    def run(self, stopping: threading.Event) -> None:
        """Renew after each interval until a refusal or the stop.

        An error, such as a failed start of sudo, counts as a refusal and
        prints nothing over the progress display.
        """
        while not stopping.wait(self.interval):
            try:
                with self.lock:
                    if stopping.is_set():
                        return

                    self.restarted = False
                    process = self.running = renew_sudo(self.sudo)

                ok = renewed(process)
            except Exception:
                ok = False

            with self.lock:
                if self.stopping is not stopping:
                    return

                self.running = None
                if not ok and not self.restarted:
                    self.stopping = None
                    return

    def stop(self) -> None:
        """End the refresh at once: kill and reap a command in flight."""
        with self.lock:
            if self.stopping is not None:
                self.stopping.set()

            self.stopping = None
            process, self.running = self.running, None

        if process is not None:
            kill_renewal(process)

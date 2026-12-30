"""Lock the Hyprland session, or print one status line of the lock screen.

Hyprland starts this program with `--locked-cmd` and is locked before its first
frame. hypridle starts it for the idle lock. It starts hyprlock again until the
right password ends it, so a failed locker leaves a locked compositor and a retry.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import html
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import syslog
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

CONFIG = "/etc/nix-config/hyprlock.conf"
REASONS = {"start": "Locked at start", "idle": "Locked after idle"}
RETRY_SECONDS = 1
THEME_COLORS = ("background", "surface", "text", "accent", "accent2", "error")
"""Not the warning color: in a palette from a wallpaper it is close to the
accent, so the outline would not show Caps Lock."""
SECRETS = "/org/freedesktop/secrets"
HYPRCTL_TIMEOUT = 2
QUERY_TIMEOUT = 0.3
"""Seconds for all queries of one status line. hyprlock runs the commands of its
labels in the thread that draws, so a slow command stops the lock screen."""
TYPING_MILLISECONDS = 600
"""The caret blinks after this time without input."""
STREAM_PORT_OFFSET = 9
"""Sunshine binds its video port only during a stream: the base port plus 9."""


def log(message: str) -> None:
    """Write to the journal: Hyprland drops the output of the programs it starts."""
    options = syslog.LOG_PERROR if sys.stderr.isatty() else 0
    syslog.openlog("session-lock", options, syslog.LOG_USER)
    syslog.syslog(syslog.LOG_WARNING, message)


def compositor_gone(directory: Path) -> bool:
    """Whether the compositor instance of this lock ended.

    A killed compositor leaves its socket file, so only a connection tells. A slow
    or failed answer never counts as gone: the desktop would stay locked for good.
    """
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(HYPRCTL_TIMEOUT)
        try:
            connection.connect(str(directory / ".socket.sock"))
        except (FileNotFoundError, ConnectionRefusedError):
            return True
        except OSError:
            return False

    return False


def allow_new_locker() -> None:
    """Let a new hyprlock take over the lock of one that died.

    Hyprland refuses it without this setting, and a reload of its configuration
    drops the setting. The first form is for a Lua configuration, the second for
    the older language; Hyprland rejects the other one.
    """
    for command in (
        ["eval", "hl.config({ misc = { allow_session_lock_restore = true } })"],
        ["keyword", "misc:allow_session_lock_restore", "1"],
    ):
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(
                ["hyprctl", *command],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=HYPRCTL_TIMEOUT,
                check=False,
            )


def request(target: int, opcode: int, *arguments: int | str) -> bytes:
    """Encode one Wayland request."""
    body = b""
    for argument in arguments:
        if isinstance(argument, int):
            body += struct.pack("=I", argument)
        else:
            text = argument.encode() + b"\0"
            body += struct.pack("=I", len(text)) + text + bytes(-len(text) % 4)

    return struct.pack("=II", target, (8 + len(body)) << 16 | opcode) + body


def input_changes(display: Path) -> Iterator[bool]:
    """Yield whether the user gives input, at each change.

    The compositor tells only that input came, never which key. This program
    speaks the protocol itself, because no tool of the desktop reports a time
    below one second.
    """
    registry, seat, notifier, notification = 2, 3, 4, 5
    globals_: dict[str, tuple[int, int]] = {}
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.connect(str(display))
        stream = connection.makefile("rb")
        # wl_display.get_registry
        connection.sendall(request(1, 1, registry))
        while header := stream.read(8):
            source, word = struct.unpack("=II", header)
            opcode, body = word & 0xFFFF, stream.read((word >> 16) - 8)
            if source == registry and opcode == 0:
                name, length = struct.unpack_from("=II", body)
                interface = body[8 : 7 + length].decode()
                (version,) = struct.unpack_from("=I", body, len(body) - 4)
                globals_.setdefault(interface, (name, version))
                needed = ("wl_seat", "ext_idle_notifier_v1")
                if interface not in needed or any(n not in globals_ for n in needed):
                    continue

                # Version 2 can ignore the programs that hold off the idle time.
                level = min(2, globals_[needed[1]][1])
                connection.sendall(
                    request(registry, 0, globals_[needed[0]][0], needed[0], 1, seat)
                    + request(
                        registry, 0, globals_[needed[1]][0], needed[1], level, notifier
                    )
                    + request(notifier, level, notification, TYPING_MILLISECONDS, seat)
                )
            elif source == notification:
                yield opcode == 1
            elif source == 1 and opcode == 0:
                raise OSError("the compositor refused the idle notification")


def follow_input(display: Path, typing: Path, locker: subprocess.Popen[bytes]) -> None:
    """Keep the file while the user types. Without it, the caret always blinks.

    The caret label reads the file itself. SIGUSR2 would update the label at once,
    but hyprlock 0.9.8 takes its mutexes in the signal handler and can hang there.
    """
    try:
        for active in input_changes(display):
            if locker.poll() is not None:
                return

            if active:
                typing.touch()
            else:
                typing.unlink(missing_ok=True)
    except (OSError, ValueError, struct.error) as error:
        log(f"the caret blinks while you type: {error}")


def write_theme(runtime: Path) -> None:
    """Give hyprlock the colors that Noctalia rendered for its current theme.

    A missing, partial or damaged file gives no colors, so the look keeps the
    colors of its options. The result always exists, because the look names it.
    """
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    lines: list[str] = []
    with contextlib.suppress(OSError, UnicodeDecodeError):
        lines = (state / "nix-config/session-lock-theme").read_text().splitlines()

    colors = {
        name: color
        for name, _, color in (line.partition(" ") for line in lines)
        if name in THEME_COLORS and re.fullmatch("[0-9a-fA-F]{6}", color)
    }
    if len(colors) != len(THEME_COLORS):
        colors = {}

    (runtime / "session-lock-theme.conf").write_text(
        "".join(f"${name}_color = {color}\n" for name, color in colors.items())
    )


def run_locker(reason: str, runtime: Path, typing: Path) -> str | None:
    """Run hyprlock once. Return its failure, or nothing after the unlock."""
    typing.unlink(missing_ok=True)
    try:
        locker = subprocess.Popen(
            [
                "hyprlock",
                "--config",
                CONFIG,
                "--grace",
                "0",
                "--immediate-render",
                "--no-fade-in",
            ],
            env={
                **os.environ,
                "SESSION_LOCK_REASON": REASONS[reason],
                "SESSION_LOCK_TYPING": str(typing),
            },
            stdin=subprocess.DEVNULL,
        )
    except OSError as error:
        return str(error)

    display = runtime / os.environ.get("WAYLAND_DISPLAY", "wayland-0")
    threading.Thread(
        target=follow_input, args=(display, typing, locker), daemon=True
    ).start()
    status = locker.wait()
    typing.unlink(missing_ok=True)

    return f"hyprlock ended with status {status}" if status else None


def lock(reason: str) -> int:
    """Hold the lock of this compositor instance until hyprlock ends well."""
    try:
        runtime = Path(os.environ["XDG_RUNTIME_DIR"])
        instance = os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
    except KeyError as error:
        log(f"{error.args[0]} is not set; start this program in a Hyprland session")

        return 1

    # One file for each instance: after a crash, the loop of the old compositor
    # must not hold off the loop of the new one.
    descriptor = os.open(
        runtime / f"session-lock-{instance}.lock",
        os.O_CREAT | os.O_WRONLY | os.O_CLOEXEC,
        0o600,
    )
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("the session is locked already")

        return 0

    while True:
        allow_new_locker()
        with contextlib.suppress(OSError):
            write_theme(runtime)

        failure = run_locker(
            reason, runtime, runtime / f"session-lock-{instance}.typing"
        )
        if failure is None:
            # The units that wait for the unlock start now.
            (runtime / "nix-config-session-locked").unlink(missing_ok=True)

            return 0

        if compositor_gone(runtime / "hypr" / instance):
            log(f"{failure}; the compositor is gone")

            return 0

        log(f"{failure}; trying again")
        time.sleep(RETRY_SECONDS)


def query(*commands: Sequence[str], timeout: float = QUERY_TIMEOUT) -> list[str | None]:
    """Run the commands side by side. A failed one gives an empty text.

    A slow one gives nothing, because its answer is not known.

    Each command has its own pipe and process group. A child that outlives its
    parent would otherwise keep hyprlock waiting for the end of the output.
    """
    deadline = time.monotonic() + timeout
    children: list[subprocess.Popen[str] | None] = []
    for command in commands:
        try:
            children.append(
                subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    env={**os.environ, "LC_ALL": "C"},
                    text=True,
                    start_new_session=True,
                )
            )
        except OSError:
            children.append(None)

    outputs: list[str | None] = []
    for child in children:
        output: str | None = ""
        if child is not None:
            try:
                # A command that ended in time keeps its output, also when
                # another one used the whole time.
                output, _ = child.communicate(
                    timeout=max(0.02, deadline - time.monotonic())
                )
            except subprocess.TimeoutExpired:
                output = None
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGKILL)

            if child.returncode:
                output = ""

        outputs.append(output)

    return outputs


def publish_keyring() -> None:
    """End a keyring service that does not publish its new login keyring.

    PAM runs this without an environment, and opens the keyring again after it.
    """
    runtime = f"/run/user/{os.getuid()}"
    os.environ["PATH"] = "/run/current-system/sw/bin:/usr/bin"
    os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={runtime}/bus"
    login = f"{SECRETS}/collection/login"
    # A question must not start the service.
    busctl = ["busctl", "--user", "--auto-start=no"]
    ask = [*busctl, "get-property", "org.freedesktop.secrets"]
    collections, locked, owner = query(
        [*ask, SECRETS, "org.freedesktop.Secret.Service", "Collections"],
        [*ask, login, "org.freedesktop.Secret.Collection", "Locked"],
        [
            *busctl,
            "call",
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "GetConnectionUnixProcessID",
            "s",
            "org.freedesktop.secrets",
        ],
        timeout=HYPRCTL_TIMEOUT,
    )
    listed = f'"{login}"' in (collections or "")
    # Only an error proves that the object is missing. A service that is slow
    # to answer must stay, because the applications are connected to it.
    if not listed or locked != "" or not owner:
        return

    process = int(owner.split()[-1])
    deadline = time.monotonic() + HYPRCTL_TIMEOUT
    with contextlib.suppress(ProcessLookupError):
        os.kill(process, signal.SIGTERM)
        while time.monotonic() < deadline:
            os.kill(process, 0)
            time.sleep(0.05)


def dot(color: str, text: str) -> str:
    return f'<span foreground="#{color}">●</span> {text}'


def session_line(_arguments: argparse.Namespace) -> str:
    """The desktop, and UWSM while it manages the compositor.

    The unit is still activating when the lock starts, and an idle lock runs in
    the control group of hypridle, so neither `is-active` nor the own group tells.
    """
    desktop = html.escape(os.environ.get("XDG_CURRENT_DESKTOP") or "Wayland")
    (units,) = query(
        [
            "systemctl",
            "--user",
            "list-units",
            "--no-legend",
            "--plain",
            "--state=active,activating",
            "wayland-wm@*.service",
        ]
    )

    return f"{desktop} · UWSM" if (units or "").strip() else desktop


def system_line(_arguments: argparse.Namespace) -> str:
    """The uptime and the kernel version."""
    minutes = int(float(Path("/proc/uptime").read_text().split()[0])) // 60
    hours, days = minutes // 60, minutes // 1440
    if days:
        uptime = f"{days} d {hours % 24} h"
    elif hours:
        uptime = f"{hours} h {minutes % 60} min"
    else:
        uptime = f"{minutes} min"

    release = os.uname().release.partition("-")[0]

    return f"Up {uptime} · Linux {html.escape(release)}"


def notices_line(arguments: argparse.Namespace) -> str:
    """No network, and the number of failed units. Empty while all is well."""
    failed = ["list-units", "--failed", "--no-legend", "--plain"]
    network, system, user = query(
        ["nmcli", "--terse", "--fields", "STATE", "general"],
        ["systemctl", *failed],
        ["systemctl", "--user", *failed],
    )
    notices: list[str] = []
    if (network or "").strip() in ("disconnected", "network off"):
        notices.append(dot(arguments.error, "No network"))

    count = len(((system or "") + (user or "")).splitlines())
    if count:
        noun = "service" if count == 1 else "services"
        notices.append(dot(arguments.warning, f"{count} {noun} failed"))

    return "     ".join(notices)


def remote_line(arguments: argparse.Namespace) -> str:
    """Whether Sunshine streams. The port table needs no other program."""
    port = f"{arguments.port + STREAM_PORT_OFFSET:04X}"
    for table in ("/proc/net/udp", "/proc/net/udp6"):
        with contextlib.suppress(FileNotFoundError):
            for line in Path(table).read_text().splitlines()[1:]:
                if line.split()[1].rpartition(":")[2] == port:
                    return dot(arguments.accent, "Moonlight connected")

    return ""


LINES: dict[str, Callable[[argparse.Namespace], str]] = {
    "session": session_line,
    "system": system_line,
    "notices": notices_line,
    "remote": remote_line,
}


def main() -> int:
    parser = argparse.ArgumentParser(prog="session-lock", description=__doc__)
    parser.add_argument("--reason", choices=REASONS, default="start")
    parser.add_argument("--status", choices=LINES, help="print one status line")
    parser.add_argument(
        "--publish-keyring", action="store_true", help="repair a new keyring, for PAM"
    )
    parser.add_argument("--port", type=int, default=47989, help="Sunshine's base port")
    for color in ("accent", "warning", "error"):
        parser.add_argument(f"--{color}", default="ffffff", help="color of a dot")

    arguments = parser.parse_args()
    if arguments.publish_keyring:
        publish_keyring()

        return 0

    if arguments.status is None:
        return lock(arguments.reason)

    try:
        print(LINES[arguments.status](arguments))
    except (OSError, ValueError, IndexError):
        print()

    return 0


if __name__ == "__main__":
    sys.exit(main())

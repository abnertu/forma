"""Print what the taskbar and the workspaces draw, one JSON line for each change.

Hyprland lists each X11 window that no window manager manages, such as a menu or
the edge of a remote application, as a floating XWayland client, and no field of
its answer tells it apart. Hyprland gives a foreign toplevel only to a managed
window, so this program joins both lists. It ends with an error when a socket
closes; the plugin starts it again.
"""

from __future__ import annotations

import argparse
import json
import os
import select
import socket
import struct
import sys
import time
from pathlib import Path
from typing import Any

SETTLE_SECONDS = 0.03
"""One act, such as a workspace change, sends several events. They share a query."""
REPEAT_SECONDS = 5
"""The plugin host drops a line when its queue is full, so the last line comes again."""
ANSWER_SECONDS = 2
LINE_BYTES = 60_000
"""The plugin host breaks a line over 64 KiB."""
TITLE_LENGTHS = (400, 100, 20, 0)
"""The first length that gives a line within the limit applies to all titles."""
SESSION = ("XDG_RUNTIME_DIR", "HYPRLAND_INSTANCE_SIGNATURE", "WAYLAND_DISPLAY")
LIST_INTERFACE = "ext_foreign_toplevel_list_v1"
DISPLAY, REGISTRY, BOUND, TOPLEVELS, LISTED = range(1, 6)
"""The ids of the Wayland objects. The display is 1 by protocol. Hyprland answers
`BOUND` after all globals and `LISTED` after the toplevels that are open."""

Json = dict[str, Any]


def connect(path: Path) -> socket.socket:
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    connection.connect(str(path))

    return connection


def receive(connection: socket.socket) -> bytes:
    data = connection.recv(65536)
    if not data:
        raise ConnectionError("a socket of Hyprland closed")

    return data


class Toplevels:
    """The identifiers of the foreign toplevels, which are the `stableId` of clients."""

    def __init__(self, path: Path) -> None:
        self.socket = connect(path)
        self.buffer = b""
        self.names: dict[int, str] = {}
        self.managed: set[str] = set()
        self.is_bound = False
        self.is_complete = False
        self.send(DISPLAY, 1, struct.pack("<I", REGISTRY))
        self.send(DISPLAY, 0, struct.pack("<I", BOUND))

    def fileno(self) -> int:
        return self.socket.fileno()

    def send(self, target: int, opcode: int, body: bytes = b"") -> None:
        self.socket.sendall(struct.pack("<IHH", target, opcode, 8 + len(body)) + body)

    def read(self) -> bool:
        """Take the waiting events. Return whether the set of toplevels changed."""
        self.buffer += receive(self.socket)
        before = self.is_complete, set(self.managed)
        while len(self.buffer) >= 8:
            sender, opcode, size = struct.unpack_from("<IHH", self.buffer)
            if len(self.buffer) < size:
                break

            body, self.buffer = self.buffer[8:size], self.buffer[size:]
            self.handle(sender, opcode, body)

        return (self.is_complete, self.managed) != before

    def handle(self, sender: int, opcode: int, body: bytes) -> None:
        if sender == DISPLAY and opcode == 0:
            raise ConnectionError("Hyprland reported a Wayland protocol error")

        if sender == REGISTRY and opcode == 0:
            self.bind(body)
        elif sender == BOUND:
            if not self.is_bound:
                raise ConnectionError(f"Hyprland does not offer {LIST_INTERFACE}")

            self.send(DISPLAY, 0, struct.pack("<I", LISTED))
        elif sender == LISTED:
            self.is_complete = True
        elif sender == TOPLEVELS:
            if opcode == 1:
                raise ConnectionError("Hyprland ended the list of toplevels")

            self.names[struct.unpack("<I", body)[0]] = ""
        elif sender in self.names:
            self.update(sender, opcode, body)

    def bind(self, body: bytes) -> None:
        (length,) = struct.unpack_from("<I", body, 4)
        if body[8 : 8 + length - 1].decode() != LIST_INTERFACE:
            return

        # The registry event holds the name, the interface and the version. A bind
        # takes the name and the interface back as they are.
        self.send(REGISTRY, 0, body[:-4] + struct.pack("<II", 1, TOPLEVELS))
        self.is_bound = True

    def update(self, handle: int, opcode: int, body: bytes) -> None:
        if opcode == 0:
            self.managed.discard(self.names.pop(handle))
            # Hyprland can use the id again only after this request.
            self.send(handle, 0)
        elif opcode == 1:
            self.managed.add(self.names[handle])
        elif opcode == 4:
            (length,) = struct.unpack_from("<I", body)
            self.names[handle] = body[4 : 4 + length - 1].decode()


class Hyprland:
    """The state of Hyprland, and the windows that asked for attention."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.socket = connect(directory / ".socket2.sock")
        self.buffer = b""
        self.urgent: set[str] = set()

    def fileno(self) -> int:
        return self.socket.fileno()

    def read(self) -> None:
        *lines, self.buffer = (self.buffer + receive(self.socket)).split(b"\n")
        for line in lines:
            name, _, data = line.partition(b">>")
            if name == b"urgent":
                self.urgent.add(f"0x{data.decode()}")

    def query(self, name: str) -> Any:
        with connect(self.directory / ".socket.sock") as connection:
            connection.settimeout(ANSWER_SECONDS)
            connection.sendall(f"j/{name}".encode())
            answer = b""
            while data := connection.recv(65536):
                answer += data

        return json.loads(answer.decode(errors="replace"))

    def scene(self, managed: set[str]) -> Json:
        clients: list[Json] = self.query("clients")
        focus = self.query("activewindow").get("address", "")
        self.urgent &= {client["address"] for client in clients}
        self.urgent.discard(focus)

        return build(
            [client for client in clients if is_listed(client, managed)],
            self.query("workspaces"),
            self.query("monitors"),
            focus,
            self.urgent,
        )


def is_listed(client: Json, managed: set[str]) -> bool:
    """Whether the user can reach the client as a window. The overview has the same
    rule in `Layout.scene`."""
    can_be_unmanaged = client["xwayland"] and client["floating"]

    return (
        client["mapped"]
        and not client["hidden"]
        and client["workspace"]["id"] > 0
        and (not can_be_unmanaged or client["stableId"] in managed)
    )


def build(
    clients: list[Json],
    workspaces: list[Json],
    monitors: list[Json],
    focus: str,
    urgent: set[str],
) -> Json:
    names = {monitor["id"]: monitor["name"] for monitor in monitors}
    active = {
        monitor["activeWorkspace"]["id"]: monitor["focused"] for monitor in monitors
    }
    windows = [
        {
            "address": client["address"],
            "class": client["class"],
            "title": client["title"],
            "workspace": client["workspace"]["id"],
            "monitor": names.get(client["monitor"], ""),
            "focused": client["address"] == focus,
            "urgent": client["address"] in urgent,
        }
        for client in sorted(
            clients,
            # On a scrolling workspace, this is the order of the columns.
            key=lambda client: (
                client["workspace"]["id"],
                client["floating"],
                client["at"],
                client["address"],
            ),
        )
    ]

    occupied = {window["workspace"] for window in windows}

    return {
        "windows": windows,
        "workspaces": [
            {
                "id": workspace["id"],
                "name": workspace["name"],
                "monitor": workspace["monitor"],
                "active": workspace["id"] in active,
                "focused": active.get(workspace["id"], False),
                "occupied": workspace["id"] in occupied,
                "urgent": any(
                    window["urgent"] and window["workspace"] == workspace["id"]
                    for window in windows
                ),
            }
            for workspace in sorted(workspaces, key=lambda item: item["id"])
            if workspace["id"] > 0
        ],
    }


def encode(scene: Json) -> bytes:
    line = b""
    for length in TITLE_LENGTHS:
        for window in scene["windows"]:
            window["title"] = window["title"][:length]

        # A title can hold half of a surrogate pair, which UTF-8 cannot.
        line = json.dumps(scene, ensure_ascii=False).encode(errors="replace")
        if len(line) <= LINE_BYTES:
            return line

    while len(line) > LINE_BYTES:
        windows = scene["windows"]
        # The sort is stable, so the windows at the end of the taskbar go first.
        first = sorted(
            range(len(windows)),
            key=lambda index: (
                not windows[index]["focused"],
                not windows[index]["urgent"],
            ),
        )
        kept = sorted(first[: len(windows) * LINE_BYTES // len(line)])
        scene["windows"] = [windows[index] for index in kept]
        line = json.dumps(scene, ensure_ascii=False).encode(errors="replace")

    return line


def follow(hyprland: Hyprland, toplevels: Toplevels, once: bool) -> None:
    """Print each new scene, until a socket closes, or only the first one."""
    line = b""
    printed = 0.0
    due = time.monotonic()
    is_stale = True
    while True:
        # Before the list is complete, only an event can give something to do.
        wait = max(0.0, due - time.monotonic()) if toplevels.is_complete else None
        ready, _, _ = select.select([hyprland, toplevels], [], [], wait)
        changed = False
        if hyprland in ready:
            hyprland.read()
            changed = True

        if toplevels in ready:
            changed = toplevels.read() or changed

        if changed and not is_stale:
            is_stale = True
            due = time.monotonic() + SETTLE_SECONDS

        now = time.monotonic()
        if now < due or not toplevels.is_complete:
            continue

        last = line
        if is_stale:
            line = encode(hyprland.scene(toplevels.managed))
            is_stale = False

        if line != last or now >= printed + REPEAT_SECONDS:
            sys.stdout.buffer.write(line + b"\n")
            sys.stdout.buffer.flush()
            printed = now
            if once:
                return

        due = printed + REPEAT_SECONDS


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="print one scene and end")
    once: bool = parser.parse_args().once
    for name in SESSION:
        if name not in os.environ:
            print(f"taskbar: {name} is not set", file=sys.stderr)

            return 1

    runtime = Path(os.environ["XDG_RUNTIME_DIR"])
    signature = os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
    try:
        follow(
            # An absolute WAYLAND_DISPLAY replaces the runtime directory here.
            Hyprland(runtime / "hypr" / signature),
            Toplevels(runtime / os.environ["WAYLAND_DISPLAY"]),
            once,
        )
    except (OSError, ValueError) as error:
        print(f"taskbar: {error}", file=sys.stderr)

        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())

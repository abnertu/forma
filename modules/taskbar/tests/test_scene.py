# pyright: standard
"""Run the scene helper against a stand-in for Hyprland and its Wayland socket."""

import json
import os
import select
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

SCENE = Path(json.loads(os.environ["TEST_INPUTS"])["scene"])
DEADLINE = 10
"""Seconds until a missing line fails a test."""
FIRST_HANDLE = 0xFF000000


def words(*numbers):
    return struct.pack(f"<{len(numbers)}I", *numbers)


def text(value):
    data = value.encode() + b"\0"
    return words(len(data)) + data + b"\0" * (-len(data) % 4)


def event(sender, opcode, body=b""):
    return struct.pack("<IHH", sender, opcode, 8 + len(body)) + body


def client(number, workspace=1, **changes):
    """One client as `j/clients` of Hyprland gives it."""
    return {
        "address": f"0xa{number}",
        "stableId": f"{number:x}",
        "mapped": True,
        "hidden": False,
        "at": [number * 10, 0],
        "size": [100, 100],
        "workspace": {"id": workspace, "name": str(workspace)},
        "floating": False,
        "monitor": 0,
        "class": f"app{number}",
        "title": f"window {number}",
        "xwayland": False,
    } | changes


class Hyprland:
    """The three sockets that the helper reads, with answers that a test sets."""

    def __init__(self, root):
        self.signature = "test"
        directory = root / "hypr" / self.signature
        directory.mkdir(parents=True)
        self.clients = []
        self.focus = ""
        self.active = 1
        self.monitors = [
            {"id": 0, "name": "A", "x": 0, "y": 0, "focused": True},
        ]
        self.workspaces = [
            {"id": number, "name": str(number), "monitor": "A"} for number in (1, 2)
        ]
        self.queries = self.listen(directory / ".socket.sock")
        self.events = self.listen(directory / ".socket2.sock")
        self.wayland = self.listen(root / "wayland-test")
        self.handles = {}
        self.open_toplevels: tuple[int, ...] = ()
        self.ready = threading.Event()
        threading.Thread(target=self.answer, daemon=True).start()
        threading.Thread(target=self.accept_events, daemon=True).start()
        threading.Thread(target=self.serve_wayland, daemon=True).start()

    def listen(self, path):
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(path))
        server.listen()

        return server

    def close(self):
        for server in (self.queries, self.events, self.wayland):
            server.close()

    def answer(self):
        while True:
            try:
                connection, _ = self.queries.accept()
            except OSError:
                return

            with connection:
                request = connection.recv(100).decode()
                reply = {
                    "j/clients": self.clients,
                    "j/workspaces": self.workspaces,
                    "j/monitors": [
                        {"activeWorkspace": {"id": self.active}} | monitor
                        for monitor in self.monitors
                    ],
                    "j/activewindow": {"address": self.focus} if self.focus else {},
                }[request]
                connection.sendall(json.dumps(reply).encode())

    def accept_events(self):
        self.event_stream, _ = self.events.accept()

    def serve_wayland(self):
        self.display, _ = self.wayland.accept()
        buffer = b""
        while chunk := self.display.recv(4096):
            buffer += chunk
            while len(buffer) >= 8:
                sender, opcode, size = struct.unpack_from("<IHH", buffer)
                if len(buffer) < size:
                    break

                self.request(sender, opcode, buffer[8:size])
                buffer = buffer[size:]

    def request(self, sender, opcode, body):
        if sender == 1 and opcode == 1:
            (self.registry,) = struct.unpack("<I", body)
            for name, interface in (
                (1, "wl_compositor"),
                (7, "ext_foreign_toplevel_list_v1"),
            ):
                self.display.sendall(
                    event(self.registry, 0, words(name) + text(interface) + words(1))
                )
        elif sender == 1 and opcode == 0:
            self.display.sendall(event(struct.unpack("<I", body)[0], 0, words(0)))
        elif sender == self.registry:
            (self.list,) = struct.unpack("<I", body[-4:])
            for number in self.open_toplevels:
                self.toplevel(number)

            self.ready.set()

    def toplevel(self, number, pause=0.0):
        """Announce a toplevel. With a pause, its events come in parts."""
        handle = FIRST_HANDLE + len(self.handles)
        self.handles[number] = handle
        data = b"".join(
            (
                event(self.list, 0, words(handle)),
                event(handle, 2, text(f"window {number}")),
                event(handle, 3, text(f"app{number}")),
                event(handle, 4, text(f"{number:x}")),
                event(handle, 1),
            )
        )
        if pause:
            # The cut is inside the message that holds the identifier.
            self.display.sendall(data[:-14])
            time.sleep(pause)
            data = data[-14:]

        self.display.sendall(data)

    def close_toplevel(self, number):
        self.display.sendall(event(self.handles[number], 0))

    def emit(self, line):
        self.event_stream.sendall(f"{line}\n".encode())


class SceneTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.hyprland = Hyprland(root)
        self.addCleanup(self.hyprland.close)
        self.root = root

    def start(self, *arguments):
        self.helper = subprocess.Popen(
            [sys.executable, SCENE, *arguments],
            env={
                "XDG_RUNTIME_DIR": str(self.root),
                "WAYLAND_DISPLAY": "wayland-test",
                "HYPRLAND_INSTANCE_SIGNATURE": self.hyprland.signature,
            },
            stdout=subprocess.PIPE,
        )
        assert self.helper.stdout is not None
        self.output = self.helper.stdout
        self.addCleanup(self.output.close)
        self.addCleanup(self.helper.wait)
        self.addCleanup(self.helper.kill)
        self.assertTrue(self.hyprland.ready.wait(DEADLINE))
        self.buffer = b""

    def line(self, seconds):
        """The next line of the helper, or None after the time."""
        end = time.monotonic() + seconds
        while b"\n" not in self.buffer:
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.output], [], [], left)[0]:
                return None

            chunk = os.read(self.output.fileno(), 65536)
            if not chunk:
                return None

            self.buffer += chunk

        line, self.buffer = self.buffer.split(b"\n", 1)

        return json.loads(line)

    def wait_for(self, expected, read):
        """Read scenes until `read` of one gives the expected value."""
        end = time.monotonic() + DEADLINE
        found = None
        while (left := end - time.monotonic()) > 0:
            scene = self.line(left)
            if scene is None:
                break

            found = read(scene)
            if found == expected:
                return scene

        self.fail(f"expected {expected}, last {found}")

    def wait_for_windows(self, *numbers):
        return self.wait_for(
            [f"0xa{number}" for number in numbers],
            lambda scene: [window["address"] for window in scene["windows"]],
        )

    def occupied(self, scene):
        return [item["id"] for item in scene["workspaces"] if item["occupied"]]

    def test_only_real_windows_show_and_occupy(self):
        edge = {"xwayland": True, "floating": True}
        self.hyprland.clients = [
            client(1),
            client(2, workspace=2, hidden=True),
            client(3, workspace=2, mapped=False),
            client(4, workspace=-98),
            client(5, workspace=2, **edge),
            client(6, xwayland=True),
            client(7, floating=True),
        ]
        self.start()

        scene = self.wait_for_windows(1, 6, 7)
        self.assertEqual(self.occupied(scene), [1])

    def test_late_toplevel_lists_its_window(self):
        self.hyprland.clients = [client(1, xwayland=True, floating=True)]
        self.start()
        self.wait_for_windows()

        # No event of Hyprland follows: the toplevel alone must update the scene.
        self.hyprland.toplevel(1, pause=0.2)
        self.assertEqual(self.occupied(self.wait_for_windows(1)), [1])

        self.hyprland.close_toplevel(1)
        self.wait_for_windows()

    def test_once_waits_for_the_toplevels(self):
        self.hyprland.clients = [client(1, xwayland=True, floating=True)]
        self.hyprland.open_toplevels = (1,)
        self.start("--once")

        scene = self.line(DEADLINE)
        self.assertEqual(self.occupied(scene), [1])
        self.assertEqual(self.helper.wait(DEADLINE), 0)

    def test_windows_follow_workspace_then_columns(self):
        self.hyprland.clients = [
            client(1, workspace=2),
            client(2, floating=True, at=[0, 0]),
            client(3, at=[500, 0]),
            client(4, at=[20, 300]),
            client(5, at=[20, 0]),
        ]
        self.start()

        self.wait_for_windows(5, 4, 3, 2, 1)

    def test_each_monitor_has_its_windows_and_workspace(self):
        self.hyprland.monitors = [
            {"id": 0, "name": "A", "focused": False},
            {
                "id": 3,
                "name": "B",
                "focused": True,
                "activeWorkspace": {"id": 2},
            },
        ]
        self.hyprland.workspaces[1]["monitor"] = "B"
        self.hyprland.clients = [client(1), client(2, workspace=2, monitor=3)]
        self.start()

        scene = self.wait_for_windows(1, 2)
        self.assertEqual([item["monitor"] for item in scene["windows"]], ["A", "B"])
        self.assertEqual(
            [
                (item["monitor"], item["active"], item["focused"])
                for item in scene["workspaces"]
            ],
            [("A", True, False), ("B", True, True)],
        )

    def test_urgent_lasts_until_the_focus(self):
        def urgent(scene):
            return [
                [item["urgent"] for item in scene[key]]
                for key in ("windows", "workspaces")
            ]

        self.hyprland.clients = [client(1), client(2, workspace=2)]
        self.hyprland.focus = "0xa1"
        self.start()
        self.wait_for_windows(1, 2)

        self.hyprland.emit("urgent>>a2")
        self.wait_for([[False, True], [False, True]], urgent)

        self.hyprland.focus = "0xa2"
        self.hyprland.emit("activewindowv2>>a2")
        scene = self.wait_for([[False, False], [False, False]], urgent)
        self.assertEqual([item["focused"] for item in scene["windows"]], [False, True])

        self.hyprland.focus = "0xa1"
        self.hyprland.emit("activewindowv2>>a1")
        scene = self.wait_for(
            [True, False], lambda scene: [item["focused"] for item in scene["windows"]]
        )
        self.assertEqual(urgent(scene), [[False, False], [False, False]])

    def test_long_titles_keep_the_line_within_the_host_limit(self):
        self.hyprland.clients = [
            client(number, title="\ud800" + "視" * 5000) for number in range(1, 101)
        ]
        self.start()

        scene = self.wait_for_windows(*range(1, 101))
        self.assertLess(len(json.dumps(scene, ensure_ascii=False).encode()), 64 * 1024)
        self.assertIn("視", scene["windows"][0]["title"])

    def test_many_windows_keep_the_line_within_the_host_limit(self):
        self.hyprland.clients = [
            client(number, title="視" * 50) for number in range(1, 1001)
        ]
        self.start()

        scene = self.wait_for([1], lambda scene: [scene["workspaces"][0]["id"]])
        self.assertLess(len(json.dumps(scene, ensure_ascii=False).encode()), 64 * 1024)

    def test_dropped_windows_are_never_focused_or_urgent(self):
        self.hyprland.clients = [client(number) for number in range(1, 1001)]
        self.hyprland.focus = "0xa1000"
        self.start()
        self.wait_for(
            ["0xa1000"],
            lambda scene: [w["address"] for w in scene["windows"] if w["focused"]],
        )

        self.hyprland.emit("urgent>>a999")
        scene = self.wait_for(
            ["0xa999"],
            lambda scene: [w["address"] for w in scene["windows"] if w["urgent"]],
        )
        kept = [window["address"] for window in scene["windows"]]
        self.assertLess(len(kept), 1000)
        self.assertEqual(kept[0], "0xa1")
        self.assertEqual(kept[-2:], ["0xa999", "0xa1000"])

    def test_missing_session_gives_one_line(self):
        result = subprocess.run(
            [sys.executable, SCENE],
            env={"XDG_RUNTIME_DIR": "/nonexistent"},
            capture_output=True,
            text=True,
            check=False,
            timeout=DEADLINE,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stderr, "taskbar: HYPRLAND_INSTANCE_SIGNATURE is not set\n"
        )

    def test_silence_repeats_the_last_scene(self):
        self.hyprland.clients = [client(1)]
        self.start()
        scene = self.wait_for_windows(1)

        # A line that the reader dropped comes again without an event.
        self.assertEqual(self.line(DEADLINE), scene)

    def test_helper_ends_with_hyprland(self):
        self.start()
        self.wait_for_windows()

        self.hyprland.event_stream.close()
        self.assertNotEqual(self.helper.wait(DEADLINE), 0)


if __name__ == "__main__":
    unittest.main()

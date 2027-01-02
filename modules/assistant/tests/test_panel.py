# pyright: standard
"""The panel in Quickshell, against a scripted assistant on a real socket.

The engine of QML lacks functions that node has, so the node tests alone do not
prove that the panel runs.
"""

import json
import os
import shutil
import socketserver
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

INPUTS = json.loads(os.environ["TEST_INPUTS"])
SESSION = "panel:1"
REPLY = "Three **tasks**:\n\n- one\n- `two`\n\n```sh\nls | wc -l\n```\n\nSee [the page](https://example.org/)."


class Assistant(socketserver.StreamRequestHandler):
    """Answers by the text of the question. The server holds the log."""

    def send(self, **message):
        line = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False)
        self.wfile.write(line.encode() + b"\n")

    def update(self, kind, **change):
        update = {"sessionUpdate": kind, **change}
        self.send(
            method="session/update", params={"sessionId": SESSION, "update": update}
        )

    def handle(self):
        self.server.connections += 1  # type: ignore[attr-defined]
        for line in self.rfile:
            message = json.loads(line)
            match message.get("method"):
                case "initialize":
                    self.send(id=message["id"], result={"protocolVersion": 1})
                case "session/new":
                    self.send(id=message["id"], result={"sessionId": SESSION})
                case "session/prompt":
                    self.prompt = message["id"]
                    text = message["params"]["prompt"][0]["text"]
                    if text == "lose":
                        return

                    self.answer(text)
                case None:
                    outcome = message["result"]["outcome"]
                    self.server.decisions.append(outcome)  # type: ignore[attr-defined]
                    allowed = outcome.get("optionId") == "yes"
                    self.send(
                        id=self.prompt,
                        result={"stopReason": "end_turn" if allowed else "cancelled"},
                    )

    def answer(self, text):
        if text.startswith("delete "):
            task = {
                "toolCallId": text,
                "title": "delete_task",
                "rawInput": {"task": text.removeprefix("delete ")},
            }
            self.update("tool_call", status="pending", **task)
            options = [
                {"optionId": "yes", "name": "Allow once", "kind": "allow_once"},
                {"optionId": "no", "name": "Reject", "kind": "reject_once"},
            ]
            self.send(
                id=1,
                method="session/request_permission",
                params={"sessionId": SESSION, "toolCall": task, "options": options},
            )

            return

        content = {"type": "text", "text": REPLY}
        self.update("agent_message_chunk", messageId="m", content=content)
        self.send(id=self.prompt, result={"stopReason": "end_turn"})


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.socket = self.root / "acp.sock"
        configuration = self.root / "panel"
        shutil.copytree(INPUTS["configuration"], configuration)
        configuration.chmod(0o755)
        (configuration / "shell.qml").unlink()
        shutil.copy(INPUTS["harness"], configuration / "shell.qml")

    def serve(self):
        server = socketserver.ThreadingUnixStreamServer(str(self.socket), Assistant)
        server.daemon_threads = True
        server.connections, server.decisions = 0, []  # type: ignore[attr-defined]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        return server

    def ask(self, *questions):
        """Ask in the panel and return its messages. A warning of QML fails."""
        runtime = self.root / "runtime"
        runtime.mkdir(mode=0o700)
        result = subprocess.run(
            ["quickshell", "--no-color", "-p", str(self.root / "panel/shell.qml")],
            env={
                "PATH": os.environ["PATH"],
                "HOME": str(self.root),
                "XDG_RUNTIME_DIR": str(runtime),
                "QT_QPA_PLATFORM": "offscreen",
                "QT_QUICK_BACKEND": "software",
                "SOCKET": str(self.socket),
                "QUESTIONS": json.dumps(questions),
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertNotIn("WARN scene", result.stdout)
        found = [line for line in result.stdout.splitlines() if "RESULT " in line]
        self.assertEqual(len(found), 1, result.stdout)

        return json.loads(found[0].partition("RESULT ")[2])

    def test_a_reply_after_a_lost_turn(self):
        server = self.serve()
        shown = self.ask("first", "lose", "again")
        self.assertEqual(
            [kind for kind, _, _ in shown["messages"]],
            ["question", "reply", "question", "error", "note", "question", "reply"],
        )
        self.assertEqual(shown["messages"][1][1], REPLY)
        self.assertGreater(shown["height"], 300)
        self.assertEqual(server.connections, 2)  # type: ignore[attr-defined]

    def test_a_decision_reaches_the_assistant(self):
        server = self.serve()
        shown = self.ask("delete Report", "delete Notes")
        self.assertEqual(
            [outcome["optionId"] for outcome in server.decisions],  # type: ignore[attr-defined]
            ["yes", "no"],
        )
        self.assertEqual(shown["messages"][-1][:2], ["note", "Rejected"])

    def test_a_missing_assistant_gives_the_question_back(self):
        shown = self.ask("kept")
        self.assertEqual(shown["messages"][-1][0], "error")
        self.assertEqual(shown["draft"], "kept")


if __name__ == "__main__":
    unittest.main()

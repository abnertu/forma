# pyright: standard
"""Focused orchestration tests for optional modules and verbose adapters."""

import importlib.util
import json
import os
import pty
import re
import select
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any

SOURCE = Path(sys.argv.pop()).resolve()
PACKAGES = [Path(value) for value in sys.argv[1:]]
del sys.argv[1:]
BASE_TEST = Path(__file__).with_name("test_arch_switch.py")
sys.argv.append(str(SOURCE))
spec = importlib.util.spec_from_file_location("arch_switch_base", BASE_TEST)
assert spec is not None and spec.loader is not None
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)


class OptionalLifecycleTests(unittest.TestCase):
    state: dict[str, Any]
    root: Path
    setUp = base.ArchSwitchTests.setUp
    write_config = base.ArchSwitchTests.write_config
    command = base.ArchSwitchTests.command
    save = base.ArchSwitchTests.save
    invoke = base.ArchSwitchTests.invoke
    commands = base.ArchSwitchTests.commands

    def test_unprepared_ai_is_skipped_with_high_visibility_warning(self):
        self.state["ai_not_ready"] = True
        self.save()
        result = self.invoke()
        self.assertIn("SKIP optional module ai:", result.stderr)
        self.assertNotIn("\x1b[", result.stderr)
        ai_calls = [
            call
            for call in self.commands()
            if call[:2] == ["python", "/fixture/ai-adapter"]
        ]
        self.assertEqual(
            ai_calls,
            [["python", "/fixture/ai-adapter", "/fixture/ai-manifest", "preflight"]],
        )
        self.assertIn("User services converged:", result.stdout)

    def invoke_on_terminal(self, *args, piped="", code=0, env=None):
        """Run arch-switch from the initial state with its streams on a
        terminal, except `piped`; return the output of the terminal."""
        (self.root / "commands.jsonl").unlink(missing_ok=True)
        self.save()
        master, slave = pty.openpty()
        environment = {
            key: value
            for key, value in os.environ.items()
            if key not in ("NO_COLOR", "CI")
        }
        process = subprocess.Popen(
            self.command(*args),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL if piped == "stdout" else slave,
            stderr=subprocess.DEVNULL if piped == "stderr" else slave,
            env=environment
            | {"ARCH_TEST_ROOT": str(self.root), "TERM": "xterm-256color"}
            | (env or {}),
        )
        os.close(slave)
        output = bytearray()
        try:
            # Read while it runs: a terminal holds less than a long output.
            while select.select([master], [], [], 30)[0]:
                try:
                    output += os.read(master, 65536)
                except OSError:
                    break

            self.assertEqual(process.wait(timeout=30), code, output)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()

            os.close(master)

        return output.decode()

    def adapter_flags(self):
        return [call[4:] for call in self.commands() if call[0] == "python"]

    def assert_same_text(self, terminal, piped):
        """`terminal` holds the lines of `piped`, and beside them only progress."""
        lines = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", terminal).replace("\r", "\n")
        expected = [
            line
            for line in piped.splitlines()
            if line and not re.match(r"\[(start|done|failed)\] ", line)
        ]
        self.assertTrue(expected)
        shown = [line for line in lines.splitlines() if line.strip()]
        self.assertEqual([line for line in shown if line in expected], expected)
        for line in shown:
            if line not in expected:
                self.assertRegex(line, r" \d+\.\ds *$")

        for line in terminal.split("\n"):
            codes = re.findall(r"\x1b\[([0-9;]*)m", line)
            self.assertIn(codes[-1] if codes else "0", ("", "0"), repr(line))

    def test_terminal_colors_reach_each_adapter_phase(self):
        self.config["extensions"][0]["purge"] = True
        self.write_config()
        self.state["aur"] = {"c" * 40: base.aur_commit("extra", "1.0-1")}
        initial = {**self.state}
        for args in ((), ("--update",), ("--uninstall",), ("--plan",)):
            with self.subTest(args=args):
                self.state = {**initial}
                terminal = self.invoke_on_terminal(*args)
                flags = self.adapter_flags()
                self.assertGreater(len(flags), 1)
                self.assertEqual(flags, [["--color"]] * len(flags))
                self.save()
                piped = subprocess.run(
                    self.command(*args),
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    env={**os.environ, "ARCH_TEST_ROOT": str(self.root)},
                    check=True,
                )
                self.assert_same_text(terminal, piped.stdout)

        for piped, env in (
            ("stdout", {}),
            ("stderr", {}),
            ("", {"NO_COLOR": ""}),
            ("", {"CI": "1"}),
            ("", {"TERM": "dumb"}),
        ):
            with self.subTest(piped=piped, env=env):
                self.state = {**initial}
                self.invoke_on_terminal(piped=piped, env=env)
                flags = self.adapter_flags()
                self.assertEqual(flags, [[]] * len(flags))

        self.state = {**initial}
        self.assertNotIn("\x1b", self.invoke_on_terminal("--verbose"))
        flags = self.adapter_flags()
        self.assertEqual(flags, [["--verbose"]] * len(flags))

    def test_terminal_marks_skips_user_services_and_each_line_of_a_failure(self):
        styled = r"(?m)\x1b\[[0-9;]+m{}.*\x1b\[0m\r$"
        self.assertRegex(
            self.invoke_on_terminal(),
            r"User services converged: 0 files updated, \x1b\[[0-9;]+m1\x1b\[0m ",
        )
        self.state |= {
            "user_services": self.config["userServices"],
            "ai_not_ready": True,
        }
        terminal = self.invoke_on_terminal()
        for text in ("User services converged: 0 files", "SKIP optional module ai:"):
            self.assertRegex(terminal, styled.format(text))

        plain = self.invoke_on_terminal(env={"NO_COLOR": ""})
        self.assertIn("SKIP optional module ai:", plain)
        self.assertNotIn("\x1b", plain)
        self.config["pacman"].append("absent")
        self.write_config()
        self.state = {"groups": ["wheel"], "missing": ["absent"]}
        terminal = self.invoke_on_terminal(code=3)
        for text in ("declared Arch packages are missing;", "  absent"):
            self.assertRegex(terminal, styled.format(text))

    def test_verbose_reaches_both_privileged_adapters(self):
        self.invoke("--verbose")
        adapter_calls = [
            call for call in self.commands() if call and call[0] == "python"
        ]
        self.assertTrue(adapter_calls)
        self.assertTrue(all(call[-1] == "--verbose" for call in adapter_calls))

    def extension_phases(self):
        prefix = ["python", "/fixture/extension-adapter", "/fixture/extension-manifest"]
        return [call[3] for call in self.commands() if call[:3] == prefix]

    def test_extension_waits_for_its_required_module_and_preparation(self):
        for key, phases, reason in (
            ("ai_not_ready", [], "ai is not ready"),
            ("extension_not_ready", ["preflight"], "fixture service is not prepared"),
        ):
            with self.subTest(key=key):
                (self.root / "commands.jsonl").unlink(missing_ok=True)
                self.state = {"groups": ["wheel"], key: True}
                self.save()
                result = self.invoke()
                self.assertIn(
                    f"SKIP optional module fixture-service: {reason}", result.stderr
                )
                self.assertEqual(self.extension_phases(), phases)

    def test_ready_extension_plans_and_converges_after_ai(self):
        self.invoke("--plan")
        self.assertEqual(self.extension_phases(), ["preflight", "plan"])
        (self.root / "commands.jsonl").unlink()
        self.invoke()
        self.assertEqual(self.extension_phases(), ["preflight", "converge"])
        calls = self.commands()
        self.assertLess(
            calls.index(
                ["python", "/fixture/ai-adapter", "/fixture/ai-manifest", "converge"]
            ),
            calls.index(
                [
                    "python",
                    "/fixture/extension-adapter",
                    "/fixture/extension-manifest",
                    "converge",
                ]
            ),
        )

    def test_ready_module_cannot_become_a_skip_during_convergence(self):
        for key, label in (
            ("ai_converge_not_ready", "AI preparation changed after preflight"),
            ("extension_converge_not_ready", "fixture-service changed after preflight"),
        ):
            with self.subTest(key=key):
                self.state[key] = True
                self.save()
                result = self.invoke(code=1)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(label, result.stderr)
                self.assertNotIn("SKIP optional module", result.stderr)
                self.state.pop(key)

    def test_uninstall_runs_opted_in_extensions_before_builtins_without_preflight(self):
        first = self.config["extensions"][0]
        first["purge"] = True
        second = {**first, "name": "second"}
        self.config["extensions"].append(second)
        self.config["adapters"]["second"] = {
            "adapter": "/fixture/second-adapter",
            "manifest": "/fixture/second-manifest",
        }
        self.state["ai_not_ready"] = True
        self.save()
        self.write_config()
        self.invoke("--uninstall", "--verbose")
        calls = [call for call in self.commands() if call[0] == "python"]
        self.assertEqual(
            [(call[1], call[3:]) for call in calls],
            [
                ("/fixture/core-adapter", ["purgecheck", "--verbose"]),
                ("/fixture/system-adapter", ["purgecheck", "--verbose"]),
                ("/fixture/ai-adapter", ["purgecheck", "--verbose"]),
                ("/fixture/extension-adapter", ["purge", "--verbose"]),
                ("/fixture/second-adapter", ["purge", "--verbose"]),
                ("/fixture/core-adapter", ["extensions", "--verbose"]),
                ("/fixture/ai-adapter", ["purge", "--verbose"]),
                ("/fixture/system-adapter", ["purge", "--verbose"]),
                ("/fixture/core-adapter", ["purge", "--verbose"]),
            ],
        )

    def test_extension_purge_failure_stops_later_withdrawal(self):
        self.config["extensions"][0]["purge"] = True
        self.config["extensions"].append(
            {**self.config["extensions"][0], "name": "later"}
        )
        self.config["adapters"]["later"] = self.config["adapters"]["extension"]
        self.write_config()
        for failure, code in (("fail", 1), ("extension_not_ready", 20)):
            with self.subTest(failure=failure):
                (self.root / "commands.jsonl").unlink(missing_ok=True)
                self.state = {"groups": ["wheel"]}
                self.state[failure] = (
                    ["python", "/fixture/extension-adapter"]
                    if failure == "fail"
                    else True
                )
                self.save()
                result = self.invoke("--uninstall", code=code)
                self.assertNotIn("SKIP", result.stderr)
                self.assertEqual(
                    [call for call in self.commands() if call[0] == "python"],
                    [
                        [
                            "python",
                            "/fixture/core-adapter",
                            "/fixture/core-manifest",
                            "purgecheck",
                        ],
                        [
                            "python",
                            "/fixture/system-adapter",
                            "/fixture/system-manifest",
                            "purgecheck",
                        ],
                        [
                            "python",
                            "/fixture/ai-adapter",
                            "/fixture/ai-manifest",
                            "purgecheck",
                        ],
                        [
                            "python",
                            "/fixture/extension-adapter",
                            "/fixture/extension-manifest",
                            "purge",
                        ],
                    ],
                )

    def test_packaged_extension_purge_policy(self):
        self.assertEqual(
            len(PACKAGES), 2, "pass default and opted-in arch-switch packages"
        )
        synthetic = self.config
        for package, opted_in in zip(PACKAGES, (False, True), strict=True):
            with self.subTest(opted_in=opted_in):
                (self.root / "commands.jsonl").unlink(missing_ok=True)
                packaged_config = package / "share/arch-switch/config.json"
                self.config = json.loads(packaged_config.read_text())
                # Keep generated extensions and their purge policy. Replace only
                # host and command boundaries before executing the real CLI.
                for key in ("fsRoot", "nativeBin", "adapterPython", "expectedUser"):
                    self.config[key] = synthetic[key]

                self.config["adapters"] = {
                    name: synthetic["adapters"][
                        name if name in ("core", "system", "ai") else "extension"
                    ]
                    for name in self.config["adapters"]
                }
                self.write_config()
                self.invoke("--uninstall", "--verbose")
                self.assertEqual(self.extension_phases(), ["purge"] if opted_in else [])


if __name__ == "__main__":
    unittest.main()

# pyright: standard
"""Execute deployment entry points with isolated fake stages only."""

import json
import os
import pty
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

INPUTS = json.loads(os.environ["TEST_INPUTS"])
# As in the packages, each program starts with the shared output functions.
OUTPUT = Path(INPUTS["output"]).read_text()
HOME = OUTPUT + Path(INPUTS["home"]).read_text()
DEPLOY = OUTPUT + Path(INPUTS["deploy"]).read_text()


def registration(root):
    """The system profile and a fake sudo that records its registration."""
    fake = root / "fakebin"
    fake.mkdir(exist_ok=True)
    (fake / "sudo").write_text(
        f'#!{shutil.which("bash")}\necho "sudo $*" >> {root}/calls\n'
    )
    (fake / "sudo").chmod(0o755)

    return f"system_profile={root}/profile\nPATH={fake}:$PATH\n"


class DeploymentTests(unittest.TestCase):
    def test_order_and_argument_rejection_before_arch(self):
        for status, args in (
            (0, []),
            (3, []),
            (75, ["--update"]),
            (0, ["--verbose"]),
            (0, ["--uninstall"]),
            (0, ["-b", "backup"]),
            (0, ["--flake", "other"]),
            (0, ["--dry-run"]),
        ):
            with (
                self.subTest(status=status, args=args),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                for name, body in (
                    ("arch", f"echo arch >> {root}/calls\nexit {status}"),
                    ("home", f"echo home >> {root}/calls"),
                ):
                    path = root / name
                    path.write_text(f"#!{shutil.which('bash')}\n" + body)
                    path.chmod(0o755)

                script = (
                    f"set -euo pipefail\ndeployment_name=fixture\narch_switch={root}/arch\nhome_switch={root}/home\n"
                    + registration(root)
                    + DEPLOY
                )
                result = subprocess.run(
                    ["bash", "-c", script, "deploy", *args], capture_output=True
                )
                rejected = args and args[0] not in (
                    "--update",
                    "--verbose",
                    "--uninstall",
                )
                self.assertEqual(result.returncode, 2 if rejected else status)
                calls = (
                    (root / "calls").read_text().splitlines()
                    if (root / "calls").exists()
                    else []
                )
                self.assertEqual(
                    [call.split()[0] for call in calls],
                    []
                    if rejected
                    else ["arch"]
                    if status or args == ["--uninstall"]
                    else ["arch", "home", "sudo"],
                )

    def test_switch_registers_a_new_system_generation_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("arch", "home"):
                (root / name).write_text(f"#!{shutil.which('bash')}\n")
                (root / name).chmod(0o755)

            deployment = root / "deployment"
            (deployment / "bin").mkdir(parents=True)
            script = (
                f"set -euo pipefail\ndeployment_name=fixture\narch_switch={root}/arch\nhome_switch={root}/home\n"
                + registration(root)
                + DEPLOY
            )
            for current in (root, deployment):
                with self.subTest(current=current):
                    (root / "calls").unlink(missing_ok=True)
                    (root / "profile").unlink(missing_ok=True)
                    (root / "profile").symlink_to(current)
                    result = subprocess.run(
                        ["bash", "-c", script, "deploy"],
                        capture_output=True,
                        cwd=deployment / "bin",
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    calls = (
                        (root / "calls").read_text().splitlines()
                        if (root / "calls").exists()
                        else []
                    )
                    self.assertEqual(
                        calls,
                        [f"sudo nix-env --profile {root}/profile --set {deployment}"]
                        if current == root
                        else [],
                    )

    def test_failed_home_stage_registers_no_system_generation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, status in (("arch", 0), ("home", 17)):
                (root / name).write_text(f"#!{shutil.which('bash')}\nexit {status}\n")
                (root / name).chmod(0o755)

            script = (
                f"set -euo pipefail\ndeployment_name=fixture\narch_switch={root}/arch\nhome_switch={root}/home\n"
                + registration(root)
                + DEPLOY
            )
            result = subprocess.run(
                ["bash", "-c", script, "deploy"], capture_output=True, text=True
            )
            self.assertEqual(result.returncode, 17, result.stderr)
            self.assertFalse((root / "calls").exists())

    def test_headings_number_each_stage_and_follow_the_terminal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("arch", "home"):
                (root / name).write_text(f"#!{shutil.which('bash')}\necho {name} >&2\n")
                (root / name).chmod(0o755)

            script = (
                f"set -euo pipefail\ndeployment_name=fixture\narch_switch={root}/arch\nhome_switch={root}/home\n"
                + registration(root)
                + DEPLOY
            )
            terminal = {
                key: value
                for key, value in os.environ.items()
                if key not in ("NO_COLOR", "CI")
            } | {"TERM": "xterm-256color"}

            def headings(*args, **env):
                """The output on a terminal at stderr, with stdout in a pipe."""
                master, slave = pty.openpty()
                process = subprocess.Popen(
                    ["bash", "-c", script, "deploy", *args],
                    stdout=subprocess.DEVNULL,
                    stderr=slave,
                    env=terminal | env,
                )
                os.close(slave)
                output = b""
                try:
                    while chunk := os.read(master, 65536):
                        output += chunk
                except OSError:
                    pass
                finally:
                    os.close(master)

                self.assertEqual(process.wait(timeout=10), 0, output)

                return output.decode().replace("\r\n", "\n")

            for args, stages in (
                ((), ("arch", "home")),
                (("--plan",), ("arch", "home")),
                (("--uninstall",), ("arch",)),
                (("--forget", "file:hosts"), ("arch",)),
            ):
                with self.subTest(args=args):
                    plain = subprocess.run(
                        ["bash", "-c", script, "deploy", *args],
                        capture_output=True,
                        text=True,
                        env=terminal,
                        check=True,
                    ).stderr
                    # One blank line before each heading, and none after it.
                    self.assertRegex(
                        plain,
                        r"\A"
                        + "".join(
                            rf"\n\[{number}/{len(stages)}\] [^\n]+\n{stage}\n"
                            for number, stage in enumerate(stages, 1)
                        )
                        + r"\Z",
                    )
                    colored = headings(*args)
                    self.assertEqual(
                        colored,
                        re.sub(
                            r"(?m)^\[\d/\d\] .*$",
                            "\x1b[1;36m\\g<0>\x1b[0m",
                            plain,
                        ),
                    )
                    for flags, env in (
                        (("--verbose",), {}),
                        ((), {"NO_COLOR": ""}),
                        ((), {"CI": "1"}),
                        ((), {"TERM": "dumb"}),
                    ):
                        self.assertEqual(headings(*args, *flags, **env), plain)

    def test_forget_runs_only_arch_with_the_record(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, body in (
                ("arch", f'echo "$@" >> {root}/calls'),
                ("home", f"echo home >> {root}/calls"),
            ):
                path = root / name
                path.write_text(f"#!{shutil.which('bash')}\n" + body)
                path.chmod(0o755)

            script = (
                f"set -euo pipefail\ndeployment_name=fixture\narch_switch={root}/arch\nhome_switch={root}/home\n"
                + registration(root)
                + DEPLOY
            )
            for args, code in (
                (["--forget", "file:hosts", "--verbose"], 0),
                (["--forget"], 2),
                (["--forget", "file:hosts", "--uninstall"], 2),
            ):
                with self.subTest(args):
                    result = subprocess.run(
                        ["bash", "-c", script, "deploy", *args], capture_output=True
                    )
                    self.assertEqual(result.returncode, code, result.stderr)

            self.assertEqual(
                (root / "calls").read_text().splitlines(),
                ["--forget file:hosts --verbose"],
            )

    def test_plan_previews_both_stages_and_never_activates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("arch", "home"):
                path = root / name
                path.write_text(
                    f"#!{shutil.which('bash')}\n"
                    + f'echo "{name} $*" >> {root}/calls\n'
                )
                path.chmod(0o755)

            script = (
                f"set -euo pipefail\ndeployment_name=fixture\narch_switch={root}/arch\nhome_switch={root}/home\n"
                + registration(root)
                + DEPLOY
            )
            result = subprocess.run(
                ["bash", "-c", script, "deploy", "--plan"], capture_output=True
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                (root / "calls").read_text().splitlines(),
                ["arch --plan", "home --plan"],
            )

    def test_home_plan_compares_the_active_generation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            generation = root / "generation"
            (generation).mkdir()
            (generation / "activate").write_text(f"#!{shutil.which('bash')}\nexit 9\n")
            (generation / "activate").chmod(0o755)
            profile = root / "state/nix/profiles/home-manager"
            profile.parent.mkdir(parents=True)
            script = (
                f"set -euo pipefail\nactivation_package={shlex.quote(str(generation))}\n"
                + HOME
            )
            env = {**os.environ, "XDG_STATE_HOME": str(root / "state"), "NO_COLOR": ""}
            for target, expected in (
                (root, "~ Home Manager activates"),
                (generation, "= Home Manager generation unchanged"),
            ):
                profile.unlink(missing_ok=True)
                profile.symlink_to(target)
                result = subprocess.run(
                    ["bash", "-c", script, "home", "--plan"],
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(result.stdout.startswith(expected), result.stdout)

    def test_home_activates_exact_generation_with_profile_managing_driver(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            activation = root / "activate"
            activation.write_text(
                f"#!{shutil.which('bash')}\n"
                + "[[ ! -v HOME_MANAGER_BACKUP_EXT && ! -v SKIP_SANITY_CHECKS ]]\n"
                + f'printf "%s\\n" "$@" > {root}/args\n'
            )
            activation.chmod(0o755)
            script = (
                f"set -euo pipefail\nactivation_package={shlex.quote(directory)}\n"
                + HOME
            )
            result = subprocess.run(
                ["bash", "-c", script, "home", "--verbose"],
                env={
                    **os.environ,
                    "HOME_MANAGER_BACKUP_EXT": "backup",
                    "SKIP_SANITY_CHECKS": "1",
                },
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                (root / "args").read_text().splitlines(), ["--driver-version", "0"]
            )
            (root / "args").unlink()
            result = subprocess.run(
                ["bash", "-c", script, "home", "--override-input", "other"],
                capture_output=True,
            )
            self.assertEqual(result.returncode, 2)
            self.assertFalse((root / "args").exists())

    def activate(self, *args, status=0, current=False, language="zh_TW"):
        """Run home-switch with an activation that prints each kind of line."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            activation = root / "activate"
            activation.write_text(
                f"#!{shutil.which('bash')}\n"
                + "printf '%s\\n' 'Starting Home Manager activation'\n"
                + "[[ $LANGUAGE == en ]] && printf '%s\\n' 'Activating linkGeneration'\n"
                + "printf '%s\\n' \"installing 'home-manager-path'\" >&2\n"
                + "printf '%s\\n' 'a line of an unknown form' >&2\n"
                + f"exit {status}\n"
            )
            activation.chmod(0o755)
            profile = root / "state/nix/profiles/home-manager"
            profile.parent.mkdir(parents=True)
            profile.symlink_to(root if current else root / "state")
            script = (
                f"set -euo pipefail\nactivation_package={shlex.quote(directory)}\n"
                + HOME
            )
            result = subprocess.run(
                ["bash", "-c", script, "home", *args],
                env={
                    **os.environ,
                    "XDG_STATE_HOME": str(root / "state"),
                    "LANGUAGE": language,
                },
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertEqual(result.returncode, status, result.stdout)

            return result.stdout.splitlines()

    ROUTINE = (
        "Starting Home Manager activation",
        "Activating linkGeneration",
        "installing 'home-manager-path'",
    )

    def test_home_success_shows_only_notable_lines_and_the_result(self):
        for current, result in (
            (False, "Home Manager converged: new generation."),
            (True, "Home Manager converged: generation unchanged."),
        ):
            with self.subTest(current=current):
                self.assertEqual(
                    self.activate(current=current),
                    ["a line of an unknown form", result],
                )

    def test_home_verbose_and_failure_show_the_whole_log(self):
        whole = [*self.ROUTINE, "a line of an unknown form"]
        self.assertEqual(
            self.activate("--verbose", language="en")[:-1],
            whole,
        )
        # The log follows the lines that were already on the terminal.
        failed = self.activate(status=17)
        self.assertEqual(failed[-len(whole) :], whole)
        self.assertFalse([line for line in failed if "converged" in line])


if __name__ == "__main__":
    unittest.main()

# pyright: standard
"""Complete forma in real bash and zsh sessions against `forma --help`."""

import json
import os
import pty
import re
import select
import shlex
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

INPUTS = json.loads(os.environ["TEST_INPUTS"])
PACKAGE = Path(INPUTS["forma"])
ZSH_COMPLETE = Path(__file__).with_name("zsh-complete.zsh")


class CompletionTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.env = {
            "HOME": str(self.home),
            "FORMA_ROOT": str(self.home / "root"),
            "PATH": os.environ["PATH"],
            "TERM": "dumb",
        }

    def bash(self, line):
        words = line.split(" ")
        script = (
            f"source {PACKAGE}/share/bash-completion/completions/forma\n"
            # Readline owns compopt; candidate-only calls have no active completion.
            "compopt() { :; }\n"
            f"COMP_WORDS=({' '.join(repr(w) for w in words)})\n"
            f"COMP_CWORD={len(words) - 1}\n"
            '_forma; printf "%s\\n" "${COMPREPLY[@]}"'
        )
        result = subprocess.run(
            ["bash", "-c", script],
            env=self.env,
            capture_output=True,
            text=True,
            cwd=self.home,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

        return set(result.stdout.split())

    def bash_readline(self, line):
        rc = self.home / "bashrc"
        rc.write_text(
            f"source {PACKAGE}/share/bash-completion/completions/forma\n"
            "forma() { return 99; }\n"
            "PS1='READY> '\n"
            "bind 'set bell-style none'\n"
            'bind -x \'"\\C-x\\C-r":printf "\\nCAPTURE:%s\\n" "$READLINE_LINE"\'\n'
        )
        master, slave = pty.openpty()
        process = subprocess.Popen(
            ["bash", "--noprofile", "--rcfile", str(rc), "-i"],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env=self.env,
            cwd=self.home,
            start_new_session=True,
        )
        os.close(slave)
        try:
            output = b""
            deadline = time.monotonic() + 10
            sent = False
            while time.monotonic() < deadline:
                readable, _, _ = select.select([master], [], [], 0.2)
                if not readable:
                    continue

                output += os.read(master, 65536)
                if not sent and b"READY> " in output:
                    os.write(master, line.encode() + b"\t\x18\x12")
                    sent = True

                match = re.search(rb"\r?\nCAPTURE:([^\r\n]*)\r?\n", output)
                if match:
                    return shlex.split(match[1].decode())

            self.fail(f"Readline did not capture completion: {output!r}")
        finally:
            process.kill()
            process.wait(timeout=5)
            os.close(master)

    def zsh(self, line):
        result = subprocess.run(
            [
                "zsh",
                "-f",
                str(ZSH_COMPLETE),
                f"{PACKAGE}/share/zsh/site-functions",
                line,
            ],
            env=self.env,
            cwd=self.home,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

        return set(result.stdout.split())

    def test_commands_match_help(self):
        usage = subprocess.run(
            [PACKAGE / "bin/forma", "--help"], capture_output=True, text=True
        ).stdout
        commands = set(re.findall(r"(?m)^  ([a-z]+)\b", usage))
        self.assertIn("checkhealth", commands)
        for shell in (self.bash, self.zsh):
            with self.subTest(shell.__name__):
                self.assertEqual(shell("forma "), commands)
                self.assertEqual(shell("forma --dir /tmp sw"), {"switch"})

    def test_shells_agree_on_arguments(self):
        # Both scripts are written by hand; they must offer the same words.
        for line in (
            "forma --",
            "forma install --",
            "forma install --role ",
            "forma changes ",
            "forma ai ",
            "forma ai prepare ",
            "forma hotspot ",
            "forma upgrade ",
            "forma upgrade self --",
            "forma upgrade aur --",
            "forma noctalia ",
            "forma noctalia capture --",
            "forma noctalia deploy --",
        ):
            with self.subTest(line):
                offered = self.bash(line)
                self.assertTrue(offered)
                self.assertEqual(self.zsh(line), offered)

    def test_rollback_offers_the_system_generations_of_the_platform(self):
        root = self.home / "root"
        profiles = root / "nix/var/nix/profiles"
        homes = self.home / ".local/state/nix/profiles"
        for directory, name, numbers in (
            (profiles, "nix-config-system", (3, 5)),
            (profiles, "system", (12, 14)),
            (homes, "home-manager", (4, 7)),
        ):
            directory.mkdir(parents=True, exist_ok=True)
            for number in numbers:
                (directory / f"{name}-{number}-link").symlink_to(self.home)

        for platform, offered in (("arch", {"3", "5"}), ("nixos", {"12", "14"})):
            if platform == "nixos":
                (root / "etc").mkdir()
                (root / "etc/NIXOS").touch()

            for shell in (self.bash, self.zsh):
                with self.subTest(platform=platform, shell=shell.__name__):
                    self.assertEqual(shell("forma rollback "), offered)

    def test_runner_role_and_repeatable_configuration_files(self):
        (self.home / "frontend.toml").touch()
        (self.home / "dotnet.toml").touch()
        for shell in (self.bash, self.zsh):
            with self.subTest(shell.__name__):
                self.assertEqual(shell("forma install --role run"), {"runner"})
                self.assertEqual(
                    shell("forma install --role runner --runner-config fr"),
                    {"frontend.toml"},
                )
                self.assertEqual(
                    shell(
                        "forma install --role runner --runner-config frontend.toml --runner-config do"
                    ),
                    {"dotnet.toml"},
                )

    def test_zsh_completes_a_command_that_replaced_another_one(self):
        # Oh My Zsh caches the completions. Both generations have one file.
        for name in (".zshenv", ".zshrc"):
            source = Path(INPUTS["homeGeneration"]) / "home-files" / name
            (self.home / name).symlink_to(source)

        profile = self.home / "profile"
        for command in ("before", "after"):
            generation = self.home / command
            functions = generation / "share/zsh/site-functions"
            functions.mkdir(parents=True)
            (functions / f"_{command}").write_text(f"#compdef {command}\n")
            profile.unlink(missing_ok=True)
            profile.symlink_to(generation)
            result = subprocess.run(
                ["zsh", "-i", "-c", f"print -r -- found=$_comps[{command}]"],
                env={**self.env, "NIX_PROFILES": str(profile)},
                cwd=self.home,
                capture_output=True,
                text=True,
                timeout=60,
            )
            with self.subTest(command):
                self.assertIn(f"found=_{command}\n", result.stdout, result.stderr)

    def test_bash_readline_quotes_runner_files_and_enters_directories(self):
        (self.home / "with space.toml").touch()
        (self.home / "public").mkdir()
        prefix = ["forma", "install", "--role", "runner", "--runner-config"]
        self.assertEqual(
            self.bash_readline(" ".join(prefix) + " with"), [*prefix, "with space.toml"]
        )
        self.assertEqual(
            self.bash_readline(" ".join(prefix) + " pub"), [*prefix, "public/"]
        )


if __name__ == "__main__":
    unittest.main()

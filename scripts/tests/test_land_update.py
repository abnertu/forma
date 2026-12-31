# pyright: standard
"""Land updates in a real local Git remote, with a fake gh."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(sys.argv.pop(1))
FAKE_GH = Path(__file__).with_name("fake_gh.py")


class LandUpdateTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "bin").mkdir()
        gh = self.root / "bin/gh"
        gh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_GH}" "$@"\n')
        gh.chmod(0o755)
        self.state = self.root / "state.json"
        self.environment = {
            "PATH": f"{self.root}/bin:{os.environ['PATH']}",
            "HOME": str(self.root),
            "FAKE_GH": str(self.state),
            **{
                f"GIT_{role}_{key}": value
                for role in ("AUTHOR", "COMMITTER")
                for key, value in (("NAME", "bot"), ("EMAIL", "bot@example.invalid"))
            },
        }
        self.remote = self.root / "remote.git"
        self.work = self.root / "work"
        self.git("init", "--quiet", "--bare", "--initial-branch=main", self.remote)
        self.git("clone", "--quiet", self.remote, self.work)
        self.git("switch", "--quiet", "--create", "main", cwd=self.work)
        self.commit("pin", "old\n")
        self.git("push", "--quiet", "origin", "main", cwd=self.work)
        self.base = self.main()
        self.update = self.commit("pin", "new\n")
        self.github()

    def git(self, *command, cwd=None) -> str:
        return subprocess.run(
            ["git", *map(str, command)],
            cwd=cwd,
            env=self.environment,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def commit(self, file: str, text: str) -> str:
        (self.work / file).write_text(text)
        self.git("add", "--all", cwd=self.work)
        self.git("commit", "--quiet", "--message", f"{file}: {text}", cwd=self.work)

        return self.git("rev-parse", "HEAD", cwd=self.work)

    def main(self) -> str:
        return self.git("rev-parse", "main", cwd=self.remote)

    def github(self, **scenario) -> None:
        # The report of another update, which no landing of this one may touch.
        other = {"number": 1, "state": "open", "title": "Automatic update failed: X"}
        other["body"] = "no patch applies"
        state = {
            "remote": str(self.remote),
            "runs": [],
            "issues": [other | {"comments": []}],
            "reruns": 0,
            "results": {},
            "missing": [],
            "hangs": [],
            "move": [],
            "refused": [],
            "started": {},
            "read": [],
        }
        self.state.write_text(json.dumps(state | scenario))

    def run_script(self, *arguments: str, event: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, SCRIPT, "Demo", *arguments],
            cwd=self.work,
            env=self.environment | {"GITHUB_EVENT_NAME": event},
            capture_output=True,
            text=True,
            check=False,
        )

    def script(self, *arguments: str, event: str = "workflow_dispatch") -> int:
        return self.run_script(*arguments, event=event).returncode

    def offer(self, event: str = "schedule") -> str:
        """The issue whose branch this run must prepare, or nothing."""
        done = self.run_script("offer", "--pinned=1.0", "--release=1.1", event=event)
        self.assertEqual(done.returncode, 0, done.stderr)

        return done.stdout.strip()

    def try_branch(self, issue: str, deadline: float = 60) -> int:
        return self.script(
            *("test", "--branch=automation/demo", f"--issue={issue}"),
            *(f"--deadline={deadline}", "--poll=0"),
            event="schedule",
        )

    def restart(self, **scenario) -> None:
        """Another day: the issues stay, and the runs and faults are new."""
        self.github(issues=self.result()["issues"], **scenario)

    def land(self, deadline: float = 60, **options: str) -> int:
        return self.script(
            *("land", "--target=main", "--branch=automation/demo", "--once=pin"),
            *(f"--deadline={deadline}", "--poll=0"),
            **options,
        )

    def result(self) -> dict:
        return json.loads(self.state.read_text())

    def issues(self) -> list[dict]:
        """The issues of this update."""
        other, *issues = self.result()["issues"]
        self.assertEqual((other["state"], other["comments"]), ("open", []))

        return issues

    def assert_refused(self, reason: str, deadline: float = 60) -> None:
        """The issue names the reason and the branch, which keeps the update."""
        self.assertEqual(self.land(deadline), 1)
        (issue,) = self.issues()
        self.assertEqual(issue["state"], "open")
        self.assertIn(reason, issue["body"])
        self.assertIn("automation/demo", issue["body"])
        self.git("rev-parse", "--verify", "automation/demo", cwd=self.remote)

    def test_successful_runs_land_the_tested_commit(self) -> None:
        self.assertEqual(self.land(), 0)
        self.assertEqual(self.main(), self.update)

    def test_a_landed_update_starts_validate_on_the_target(self) -> None:
        for refused, starts in (([], ["validate.yml"]), (["main"], [])):
            with self.subTest(refused=refused):
                self.git(
                    "push",
                    "--quiet",
                    "--force",
                    "origin",
                    f"{self.base}:main",
                    cwd=self.work,
                )
                self.github(refused=refused)
                self.assertEqual(self.land(), 0)
                self.assertEqual(self.main(), self.update)
                self.assertEqual(self.result()["started"].get("main", []), starts)

    def test_a_failed_run_gets_one_more_attempt(self) -> None:
        self.github(results={"validate.yml": ["failure", "success"]})
        self.assertEqual(self.land(), 0)
        self.assertEqual(self.main(), self.update)
        self.assertEqual(self.result()["reruns"], 1)

    def test_a_second_failure_opens_one_issue_until_the_update_lands(self) -> None:
        self.github(results={"validate.yml": ["failure", "failure"]})
        self.assert_refused("https://example.invalid/runs/1")
        self.assertEqual(self.main(), self.base)

        state = self.result() | {"runs": []}
        self.state.write_text(json.dumps(state))
        self.assertEqual(self.land(), 1)
        (issue,) = self.issues()
        self.assertEqual(len(issue["comments"]), 1)

        self.state.write_text(json.dumps(state | {"results": {}}))
        self.assertEqual(self.land(), 0)
        self.assertEqual([i["state"] for i in self.issues()], ["closed"])

    def test_a_schedule_tests_a_failed_update_again_only_when_it_changed(self) -> None:
        self.github(results={"validate.yml": ["failure", "failure"]})
        self.assertEqual(self.land(event="schedule"), 1)
        failed = self.result()

        # The next day brings a new commit with the same content.
        self.commit("other", "a new archive date\n")
        self.assertEqual(self.land(event="schedule"), 0)
        self.assertEqual(self.result(), failed)
        self.assertEqual(self.main(), self.base)

        self.assertEqual(self.land(), 1)
        self.commit("pin", "newer\n")
        self.assertEqual(self.land(event="schedule"), 1)
        (issue,) = self.issues()
        self.assertEqual(len(issue["comments"]), 2)

        self.script("resolve")
        self.assertEqual(self.land(event="schedule"), 1)

    def test_a_schedule_repeats_an_update_that_got_no_result(self) -> None:
        self.github(missing=["validate.yml"])
        self.assertEqual(self.land(deadline=0, event="schedule"), 1)
        self.github(issues=self.result()["issues"])
        self.assertEqual(self.land(event="schedule"), 0)
        self.assertEqual(self.main(), self.update)

    def test_a_schedule_reports_each_reason_one_time(self) -> None:
        for reason, status, comments in (
            ("no patch applies", 1, 0),
            ("no patch applies", 0, 0),
            ("no network", 1, 1),
            ("no patch applies", 0, 1),
        ):
            status_of_report = self.script("report", "--once", reason, event="schedule")
            self.assertEqual(status_of_report, status)
            (issue,) = self.issues()
            self.assertEqual(len(issue["comments"]), comments)

        self.assertEqual(self.script("report", "--once", "no network"), 1)
        self.assertEqual(self.script("report", "no network", event="schedule"), 1)

    def test_a_report_without_a_reason_opens_no_issue(self) -> None:
        for reason in ("", " \n"):
            for event in ("schedule", "workflow_dispatch"):
                with self.subTest(reason=reason, event=event):
                    status = self.script("report", "--once", reason, event=event)
                    self.assertNotEqual(status, 0)
                    self.assertEqual(self.issues(), [])

    def test_a_run_without_a_result_stops_at_the_deadline(self) -> None:
        # The fake numbers two runs for each workflow; the ISO test is the third.
        link = "https://example.invalid/runs/5"
        for scenario, reason in (("missing", "no run"), ("hangs", link)):
            with self.subTest(scenario):
                self.github(**{scenario: ["test-iso-installation.yml"]})
                late = f"test-iso-installation.yml ({reason})"
                self.assert_refused(late, deadline=0)
                self.assertEqual(self.main(), self.base)

    def test_a_moved_target_gets_a_new_test_of_the_rebased_commit(self) -> None:
        self.github(move=[["other", "text\n"]])
        self.assertEqual(self.land(), 0)
        landed = self.main()
        self.assertNotEqual(landed, self.update)
        files = self.git("ls-tree", "--name-only", landed, cwd=self.remote)
        self.assertEqual(files.split(), ["other", "pin"])
        tested = {
            run["head_sha"]
            for run in self.result()["runs"]
            if run["event"] == "workflow_dispatch" and run["conclusion"] == "success"
        }
        self.assertIn(landed, tested)

    def test_a_conflict_with_the_target_stops_the_update(self) -> None:
        self.github(move=[["pin", "other\n"]])
        self.assert_refused("conflicts")
        self.assertEqual(self.git("show", "main:pin", cwd=self.remote), "other")

    def test_a_target_that_keeps_moving_stops_the_update(self) -> None:
        self.github(move=[["other", f"{n}\n"] for n in range(3)])
        self.assert_refused("moved during each")
        self.assertEqual(self.git("show", "main:pin", cwd=self.remote), "old")

    def test_a_tested_branch_is_reported_and_never_lands(self) -> None:
        self.assertEqual(self.try_branch(self.offer()), 0)
        (issue,) = self.issues()
        self.assertEqual(issue["title"], "Demo 1.1 is available")
        (comment,) = issue["comments"]
        for text in ("automation/demo", self.update, "passed"):
            self.assertIn(text, comment)

        branch = self.git("rev-parse", "automation/demo", cwd=self.remote)
        self.assertEqual(branch, self.update)
        self.assertEqual(self.main(), self.base)
        self.assertNotIn("main", self.result()["started"])

    def test_a_failed_branch_is_reported_with_its_run(self) -> None:
        self.github(results={"validate.yml": ["failure", "failure"]})
        self.assertEqual(self.try_branch(self.offer()), 0)
        (comment,) = self.issues()[0]["comments"]
        self.assertIn("validate.yml", comment)
        self.assertIn("https://example.invalid/runs/1", comment)
        self.git("rev-parse", "--verify", "automation/demo", cwd=self.remote)
        self.assertEqual(self.main(), self.base)

    def test_a_branch_without_a_result_fails_the_job(self) -> None:
        hook = self.remote / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        for scenario, deadline, reason in (
            ({}, 60, "refused the push to `automation/demo`"),
            ({"refused": ["automation/demo"]}, 60, "did not start validate.yml"),
            ({"hangs": ["validate.yml"]}, 0, "No result before the deadline"),
        ):
            with self.subTest(reason):
                self.github(**scenario)
                self.assertEqual(self.try_branch(self.offer(), deadline), 1)
                (comment,) = self.issues()[0]["comments"]
                self.assertIn(reason, comment)
                self.assertEqual(self.main(), self.base)

            hook.unlink(missing_ok=True)

    def test_a_schedule_prepares_a_release_until_it_has_a_result(self) -> None:
        for results in ([], ["failure", "failure"]):
            with self.subTest(results=results):
                self.github(missing=["validate.yml"])
                issue = self.offer()
                self.assertEqual(self.try_branch(issue, deadline=0), 1)

                self.restart(results={"validate.yml": results} if results else {})
                self.assertEqual(self.offer(), issue)
                self.assertEqual(self.try_branch(issue), 0)
                self.assertEqual(self.offer(), "")

                # A person repeats the test, and it gives no result this time.
                self.restart(missing=["validate.yml"])
                self.assertIn("Nacre pins", self.issues()[0]["body"])
                self.assertEqual(self.offer(event="workflow_dispatch"), issue)
                self.assertIn("Nacre pins", self.issues()[0]["body"])
                self.assertEqual(self.try_branch(issue, deadline=0), 1)
                self.assertEqual(self.offer(), issue)
                self.assertEqual(len(self.issues()), 1)

    def test_a_closed_issue_ends_the_preparation(self) -> None:
        closed = {"number": 2, "state": "closed", "title": "Demo 1.1 is available"}
        # The issues after it fill the first page of the answer.
        later = [
            {"number": n, "state": "closed", "title": "Demo 1.0 is available"}
            for n in range(3, 104)
        ]
        issues = self.result()["issues"]
        for issue in (closed, *later):
            issues.append(issue | {"body": "", "comments": []})

        self.github(issues=issues)
        for event in ("schedule", "workflow_dispatch"):
            with self.subTest(event):
                self.assertEqual(self.offer(event=event), "")
                self.assertEqual(self.result()["issues"], issues)

    def test_a_rejected_branch_is_a_result(self) -> None:
        issue = self.offer()
        reject = ("reject", "--branch=automation/demo", f"--issue={issue}")
        self.assertEqual(self.script(*reject, "no patch fits"), 1)
        (comment,) = self.issues()[0]["comments"]
        self.assertIn("no patch fits", comment)
        branch = self.git("rev-parse", "automation/demo", cwd=self.remote)
        self.assertEqual(branch, self.update)
        self.assertEqual(self.main(), self.base)
        self.assertEqual(self.result()["started"], {})
        self.assertEqual(self.offer(), "")

    def test_a_rejection_without_its_branch_is_no_result(self) -> None:
        hook = self.remote / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        issue = self.offer()
        reject = ("reject", "--branch=automation/demo", f"--issue={issue}")
        self.assertEqual(self.script(*reject, "no patch fits"), 1)
        (comment,) = self.issues()[0]["comments"]
        self.assertIn("no patch fits", comment)
        self.assertEqual(self.offer(), issue)


if __name__ == "__main__":
    unittest.main()

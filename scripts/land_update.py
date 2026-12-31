"""Test an automated update on GitHub, then push it to its target branch.

`land` publishes the commit at HEAD on an update branch and starts each workflow
that a push to main would start. When every run succeeds, it pushes that commit
to the target branch without force and starts Validate there. It reruns the failed jobs of a run one time.
When the target moved, it rebases the commit and tests the new one.

A failure leaves the target as it is, opens an issue for the update, and exits 1.
`report` opens the same issue for a failure before `land`, and exits 1.
`resolve` closes it.

The issue keeps every failure while it is open. A scheduled run exits 0 without
a new notice when `--once` finds the failure in the issue: the reason of a
`report`, or the content of the path when its tests failed. A run that a person
starts always tests and reports.

Three commands prepare a release that waits for a person, and never push to the
target. `offer` opens one issue for the release and prints its number when this
run must prepare the branch. `test` tests the branch as `land` does. `reject`
publishes a branch that cannot be tested, and exits 1. Both comment in the
issue, whose text records a result. `test` exits 0 when it has a result, also
for a failure. A schedule prepares the branch again until there is a result, and
a closed issue ends that.

gh and git authenticate from the environment of the workflow.
"""

import argparse
import json
import os
import subprocess
import time
from typing import NamedTuple, TypedDict, cast

# Every workflow whose paths include flake.lock.
WORKFLOWS = (
    "validate.yml",
    "test-deployment-lifecycle.yml",
    "test-iso-installation.yml",
    "build-patched-packages.yml",
)
PUSHES = 3
# The line of an issue text that holds the result of the prepared branch.
RESULT = "Result: "


class Run(TypedDict):
    id: int
    path: str
    status: str
    conclusion: str | None
    run_attempt: int
    html_url: str


class Issue(TypedDict):
    number: int
    state: str
    title: str
    body: str | None


class Tested(NamedTuple):
    commit: str
    runs: list[str]


class Stop(Exception):
    """The update cannot land; the message is the text of the issue."""


class Failed(Stop):
    """The tests rejected the update, so the same content fails again."""


def output(*command: str) -> str:
    return subprocess.run(
        command, check=True, stdout=subprocess.PIPE, text=True
    ).stdout.strip()


def succeeds(*command: str) -> bool:
    return subprocess.run(command, check=False).returncode == 0


def runs_of(commit: str) -> dict[str, Run]:
    """The newest dispatched run of each workflow. Runs of other events do not count."""
    query = f"head_sha={commit}&event=workflow_dispatch&per_page=100"
    result = subprocess.run(
        ["gh", "api", f"repos/{{owner}}/{{repo}}/actions/runs?{query}"],
        check=False,
        stdout=subprocess.PIPE,
        text=True,
    )
    # A failed request counts as no answer yet. The deadline ends the wait.
    if result.returncode != 0:
        return {}

    runs = cast(list[Run], json.loads(result.stdout)["workflow_runs"])

    # The path can end with the branch, as in `.github/workflows/x.yml@main`.
    return {
        run["path"].split("@")[0].split("/")[-1]: run
        for run in sorted(runs, key=lambda run: run["id"])
    }


def wait(commit: str, deadline: float, poll: float) -> list[str]:
    """The URL of each run, when every workflow succeeded on the commit."""
    rerun: set[int] = set()
    while True:
        runs = runs_of(commit)
        waiting: list[str] = []
        for workflow in WORKFLOWS:
            run = runs.get(workflow)
            if run is None or run["status"] != "completed":
                waiting.append(workflow)
            elif run["conclusion"] == "success":
                continue
            elif run["run_attempt"] > 1:
                raise Failed(f"{workflow} failed two times: {run['html_url']}")
            else:
                waiting.append(workflow)
                # GitHub still shows the first attempt for a while after this.
                if run["id"] not in rerun:
                    rerun.add(run["id"])
                    if not succeeds("gh", "run", "rerun", str(run["id"]), "--failed"):
                        raise Stop(f"{workflow} failed: {run['html_url']}")

        if not waiting:
            return [runs[workflow]["html_url"] for workflow in WORKFLOWS]

        if time.monotonic() > deadline:
            late = [
                f"{name} ({runs[name]['html_url'] if name in runs else 'no run'})"
                for name in waiting
            ]
            raise Stop(f"No result before the deadline: {', '.join(late)}")

        time.sleep(poll)


def publish(branch: str) -> str:
    """Push the commit at HEAD to the branch, and return the commit."""
    commit = output("git", "rev-parse", "HEAD")
    # GITHUB_TOKEN cannot move a branch between commits with different
    # workflow files, such as one that an earlier failure left. It can
    # create the branch again.
    if output("git", "ls-remote", "origin", f"refs/heads/{branch}"):
        succeeds("git", "push", "origin", "--delete", branch)

    if not succeeds("git", "push", "origin", f"{commit}:refs/heads/{branch}"):
        raise Stop(f"GitHub refused the push to `{branch}`.")

    return commit


def test(branch: str, deadline: float, poll: float) -> Tested:
    """Return when every workflow succeeded on the commit at HEAD."""
    commit = publish(branch)
    for workflow in WORKFLOWS:
        if not succeeds("gh", "workflow", "run", workflow, "--ref", branch):
            raise Stop(f"GitHub did not start {workflow}.")

    return Tested(commit, wait(commit, deadline, poll))


def land(target: str, branch: str, deadline: float, poll: float) -> None:
    for _ in range(PUSHES):
        commit = test(branch, deadline, poll).commit
        if succeeds("git", "push", "origin", f"{commit}:refs/heads/{target}"):
            succeeds("git", "push", "origin", "--delete", branch)
            print(f"{commit} is on {target}")
            # A push with GITHUB_TOKEN starts no run. This one records the
            # passed checks for the next push. The commit is tested, so a
            # failed start changes nothing.
            if not succeeds("gh", "workflow", "run", WORKFLOWS[0], "--ref", target):
                print(f"GitHub did not start {WORKFLOWS[0]} on {target}.")

            return

        output("git", "fetch", "origin", target)
        if succeeds("git", "merge-base", "--is-ancestor", "FETCH_HEAD", commit):
            raise Stop(f"GitHub refused the push to `{target}`.")

        if not succeeds("git", "rebase", "FETCH_HEAD"):
            raise Stop(f"The update conflicts with a new commit on `{target}`.")

    raise Stop(f"`{target}` moved during each of {PUSHES} test runs.")


def title(update: str) -> str:
    return f"Automatic update failed: {update}"


def open_issues(update: str) -> dict[str, str]:
    """The number and text of each open issue that a workflow opened for the update."""
    # `gh issue list --app` finds no issue that GITHUB_TOKEN opened.
    query = "creator=github-actions%5Bbot%5D&state=open&per_page=100"
    listed = output("gh", "api", f"repos/{{owner}}/{{repo}}/issues?{query}")
    issues = cast(list[dict[str, str | int]], json.loads(listed))

    return {
        str(i["number"]): str(i["body"]) for i in issues if i["title"] == title(update)
    }


def known(update: str, text: str) -> bool:
    """Whether a scheduled run finds the text in an open issue of the update."""
    return os.environ.get("GITHUB_EVENT_NAME") == "schedule" and any(
        text in body for body in open_issues(update).values()
    )


def update_run() -> str:
    server = os.environ.get("GITHUB_SERVER_URL", "")
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    run = os.environ.get("GITHUB_RUN_ID", "")

    return f"Update run: {server}/{repository}/actions/runs/{run}"


def report(update: str, reason: str) -> None:
    body = f"{reason}\n\n{update_run()}"
    issues = open_issues(update)
    if issues:
        # An edit notifies nobody, and a comment can come from anyone. So the
        # comment is the notice, and the text of the issue is the record.
        number, record = next(iter(issues.items()))
        output("gh", "issue", "comment", number, "--body", body)
        output("gh", "issue", "edit", number, "--body", f"{record}\n\n---\n\n{body}")
    else:
        output("gh", "issue", "create", "--title", title(update), "--body", body)


def resolve(update: str) -> None:
    for number in open_issues(update):
        output("gh", "issue", "close", number)


def without_result(text: str) -> str:
    lines = [line for line in text.splitlines() if not line.startswith(RESULT)]

    return "\n".join(lines).rstrip()


def offer(update: str, pinned: str, release: str) -> str:
    """The number of the issue whose branch this run must prepare, or nothing."""
    name = f"{update} {release} is available"
    query = "creator=github-actions%5Bbot%5D&state=all&per_page=100"
    path = f"repos/{{owner}}/{{repo}}/issues?{query}"
    listed = output("gh", "api", "--paginate", "--slurp", path)
    pages = cast(list[list[Issue]], json.loads(listed))
    issues = [issue for page in pages for issue in page if issue["title"] == name]
    if not issues:
        body = (
            f"Forma pins {update} {pinned}. Update Flake Lock prepares a branch with "
            "the new release and comments here. The branch never lands by itself. "
            "Close this issue to stop the preparation."
        )
        url = output("gh", "issue", "create", "--title", name, "--body", body)

        return url.split("/")[-1]

    issue = max(issues, key=lambda issue: issue["number"])
    # A closed issue means that a person knows.
    if issue["state"] != "open":
        return ""

    number, text = str(issue["number"]), issue["body"] or ""
    if any(line.startswith(RESULT) for line in text.splitlines()):
        if os.environ.get("GITHUB_EVENT_NAME") == "schedule":
            return ""

        output("gh", "issue", "edit", number, "--body", without_result(text))

    return number


def conclude(number: str, comment: str, result: str | None) -> None:
    """Comment in the issue, and record the result if there is one."""
    comment = f"{comment}\n\n{update_run()}"
    output("gh", "issue", "comment", number, "--body", comment)
    if result is None:
        return

    text = output("gh", "issue", "view", number, "--json", "body", "--jq", ".body")
    body = f"{without_result(text)}\n\n{RESULT}{result}"
    output("gh", "issue", "edit", number, "--body", body)


def prepare(number: str, branch: str, deadline: float, poll: float) -> None:
    try:
        commit, runs = test(branch, deadline, poll)
    except Failed as failure:
        conclude(number, f"The branch `{branch}` fails: {failure}", "failed")
    except (Stop, subprocess.CalledProcessError) as stop:
        conclude(number, f"The branch `{branch}` has no result: {stop}", None)

        raise SystemExit(str(stop)) from None
    else:
        links = "\n".join(f"- {run}" for run in runs)
        comment = (
            f"The branch `{branch}` is ready: every workflow passed on {commit}.\n\n"
            f"{links}\n\nA person tries it and lands it, as docs/development.md tells."
        )
        conclude(number, comment, f"passed on {commit}")


def reject(number: str, branch: str, reason: str) -> None:
    try:
        publish(branch)
    except (Stop, subprocess.CalledProcessError) as stop:
        # Without the branch, the next schedule must try again.
        conclude(number, f"{reason}\n\n{stop}", None)
    else:
        held = f"The branch `{branch}` keeps the state of this attempt."
        conclude(number, f"{reason}\n\n{held}", "rejected")

    raise SystemExit(1)


def land_or_report(options: argparse.Namespace) -> None:
    content = ""
    if options.once:
        tree = output("git", "rev-parse", f"HEAD:{options.once}")
        content = f"Content of `{options.once}`: {tree}"
        if known(options.update, content):
            print("This update failed before. Start the workflow to test it again.")
            return

    deadline = time.monotonic() + options.deadline
    try:
        land(options.target, options.branch, deadline, options.poll)
    except (Stop, subprocess.CalledProcessError) as stop:
        reason = f"{stop}\n\nThe update stays on the branch `{options.branch}`."
        if isinstance(stop, Failed):
            reason += f"\n{content}"

        report(options.update, reason)

        raise SystemExit(str(stop)) from None

    resolve(options.update)


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("update", help="name of the update in the issue")
    commands = parser.add_subparsers(dest="command", required=True)
    landing = commands.add_parser("land")
    landing.add_argument("--target", required=True)
    landing.add_argument("--branch", required=True)
    landing.add_argument("--once", metavar="PATH")
    landing.add_argument("--deadline", type=float, default=5 * 3600)
    landing.add_argument("--poll", type=float, default=30)
    reporting = commands.add_parser("report")
    reporting.add_argument("--once", action="store_true")
    reporting.add_argument("reason")
    commands.add_parser("resolve")
    offering = commands.add_parser("offer")
    offering.add_argument("--pinned", required=True)
    offering.add_argument("--release", required=True)
    testing = commands.add_parser("test")
    testing.add_argument("--branch", required=True)
    testing.add_argument("--issue", required=True)
    testing.add_argument("--deadline", type=float, default=5 * 3600)
    testing.add_argument("--poll", type=float, default=30)
    rejecting = commands.add_parser("reject")
    rejecting.add_argument("--branch", required=True)
    rejecting.add_argument("--issue", required=True)
    rejecting.add_argument("reason")

    return parser.parse_args()


def main() -> None:
    options = arguments()
    if options.command == "report":
        # An empty reason is part of every issue, so `--once` would hide a failure.
        if not options.reason.strip():
            raise SystemExit("report needs a reason")

        if options.once and known(options.update, options.reason):
            print("An open issue has this failure.")
            return

        report(options.update, options.reason)

        raise SystemExit(1)

    if options.command == "resolve":
        resolve(options.update)
    elif options.command == "offer":
        print(offer(options.update, options.pinned, options.release))
    elif options.command == "test":
        deadline = time.monotonic() + options.deadline
        prepare(options.issue, options.branch, deadline, options.poll)
    elif options.command == "reject":
        reject(options.issue, options.branch, options.reason)
    else:
        land_or_report(options)


if __name__ == "__main__":
    main()

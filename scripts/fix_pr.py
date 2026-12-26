"""Turn the fix agent's patch into a pull request, or explain on the issue why not.

Everything the agent and the checks produced is treated as untrusted here,
because this is the only fix step with write access.
"""
import argparse
import json
import os
import re
import sys
import textwrap
import urllib.error
from pathlib import Path

import config as config_file
import github
import patch
from issue import fenced, plain
from labels import LABELS

SECTIONS = {"root_cause": "Why", "fix": "What changed", "how_to_test": "How to test", "risk": "Risk"}
TEXT_FIELDS = ("title", "problem", *SECTIONS)
IN_ACTIONS = bool(os.environ.get("GITHUB_ACTIONS"))
ICONS = {"passed": "✅", "failed": "❌", "skipped": "➖"}


class Failed(Exception):
    """No pull request. The message is shown on the issue."""


def read_answer(path):
    try:
        answer = json.loads(Path(path).read_text(encoding="utf-8"))
        valid = answer["type"] in ("fix", "feature") and isinstance(answer["fixed"], bool) and all(isinstance(answer[name], str) for name in TEXT_FIELDS)
    except (OSError, ValueError, KeyError, TypeError):
        valid = False
    if not valid:
        raise Failed("The fix agent did not finish.")
    if not answer["fixed"]:
        raise Failed("The agent made no change. " + paragraphs(answer["problem"]))
    return answer


def read_checks(path):
    """The checks job runs the changed code, so don't trust its file's shape. None: no results."""
    try:
        checks = json.loads(Path(path).read_text(encoding="utf-8"))
        return [{"name": str(c["name"]), "status": c["status"], "output": str(c["output"])[:3000]}
                for c in checks if c["status"] in ICONS]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def paragraphs(text):
    return "\n\n".join(plain(line) for line in text[:4000].splitlines() if line.strip())


def pr_title(answer):
    """Also used in commits and the changelog, so drop characters that link or mention."""
    title = " ".join(re.sub(r"[@#<>`]|://|\bGH-(?=\d)", " ", answer["title"], flags=re.I).split())
    return title[:100] or "Fix a reported bug"


def pr_body(answer, checks, issue, size):
    parts = [f"{'Closes' if answer['type'] == 'feature' else 'Fixes'} #{issue}"]  # links the issue, and closes it on merge
    for name, heading in SECTIONS.items():
        parts.append(f"## {heading}\n\n{paragraphs(answer[name]) or 'Not stated.'}")
    parts.append("## Checks")
    if checks is None:
        parts.append("The checks did not finish. See the workflow run.")
    for check in checks or []:
        parts.append(f"{ICONS[check['status']]} {plain(check['name'])}: {check['status']}")
        if check["output"]:
            parts.append(fenced(check["output"]))
    parts.append(f"_Written by an AI agent. {size}. It could not run the plugin, so please test before merging. "
                 "Add the `release` label before merging to release it._")
    return "\n\n".join(parts)


def branch_name(repo, answer, issue):
    """fix/12-crash-on-export or feature/12-mention-popup, with -2, -3... if that branch exists."""
    words = re.findall(r"[a-z0-9]+", pr_title(answer).lower())
    words = [word for word in words if word not in ("fix", "fixes", "add", "adds", "a", "an", "the")]
    short = textwrap.shorten(" ".join(words), 45, placeholder="").replace(" ", "-")  # cuts between words
    name = f"{answer['type']}/{issue}-{short or 'change'}"
    taken = set(re.findall(r"refs/heads/(\S+)", patch.git(repo, "ls-remote", "--heads", "origin").decode()))
    return next(option for option in (name, *(f"{name}-{n}" for n in range(2, 100))) if option not in taken)


def open_pr(repo, answer, body, issue):
    branch = branch_name(repo, answer, issue)
    patch.commit(repo, pr_title(answer))
    patch.git(repo, "push", "--quiet", "origin", f"HEAD:refs/heads/{branch}")
    try:
        created = github.api("POST", "/pulls", {
            "title": pr_title(answer), "body": body, "head": branch, "base": os.environ["BASE_BRANCH"]})
    except urllib.error.HTTPError as error:
        if error.code != 403:
            raise
        raise Failed(f"The change is on the branch `{branch}`, but the pull request could not be opened. Turn on "
                     "“Allow GitHub Actions to create and approve pull requests” in Settings → Actions → "
                     "General, or open it yourself.") from None
    print(f"Opened {created['html_url']}")


def remove_label(issue, name):
    try:
        github.api("DELETE", f"/issues/{issue}/labels/{name.replace(':', '%3A')}")
    except urllib.error.HTTPError as error:
        if error.code != 404:  # 404: the issue doesn't have it
            raise


def report_failure(issue, reason):
    if IN_ACTIONS:
        run = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
        advice = (f"[Workflow run]({run}). To try again, add the `agent:fix` label, "
                  "or comment `/fix` followed by any details that would help.")
    else:
        advice = "To try again, add any missing details to the issue and remove the `agent:failed` label."
    github.api("POST", f"/issues/{issue}/comments", {"body": f"{reason}\n\n{advice}"})
    add_label(issue, "agent:failed")


def add_label(issue, name):
    github.ensure_label(name, *LABELS[name])
    github.api("POST", f"/issues/{issue}/labels", {"labels": [name]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--repo", required=True, help="a clean git checkout of the plugin")
    parser.add_argument("--issue", required=True, type=int)
    parser.add_argument("--answer", required=True)
    parser.add_argument("--patch", required=True)
    parser.add_argument("--checks", required=True)
    parser.add_argument("--dry-run", action="store_true", help="apply the patch and print the result only")
    parser.add_argument("--unattended", action="store_true", help="on your computer: report a failure on the issue")
    args = parser.parse_args()

    config = config_file.load(args.config)
    try:
        answer = read_answer(args.answer)
        patch.apply(args.repo, args.patch, config)
        size = patch.git(args.repo, "diff", "--cached", "--shortstat").decode().strip()
        body = pr_body(answer, read_checks(args.checks), args.issue, size)
        if args.dry_run:
            print(f"{pr_title(answer)}\n\n{body}")
            return
        open_pr(args.repo, answer, body, args.issue)
        add_label(args.issue, "agent:pr")
        remove_label(args.issue, "agent:failed")
    except (Failed, patch.Rejected) as reason:
        if args.dry_run:
            print(f"No pull request: {reason}")
            return
        if not IN_ACTIONS and not args.unattended:
            sys.exit(f"No pull request: {reason}")  # you are right here, so don't post it on the issue
        report_failure(args.issue, str(reason))
        print(f"No pull request: {reason}")
    remove_label(args.issue, "agent:fix")


if __name__ == "__main__":
    main()

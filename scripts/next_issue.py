"""Find the next open issue for the `watch` skill, and write its task for the fixer agent.

Only issues opened by someone with write access count. Anyone can open an issue in a
public repo, so a stranger's issue waits until the maintainer runs the `fix` skill on it.
Issues that `get-support` files are skipped until `debug` has given them a verdict.
"""
import argparse
import sys
import time
import urllib.error
from pathlib import Path

import authorize
import github
from issue import SECURITY_TITLE
from labels import UNCHECKED, open_pulls

SKIP = {UNCHECKED, "agent:pr", "agent:failed", "triage:needs-info", "triage:not-a-bug"}
WAIT = 60 * 60  # seconds between checks


def waiting(after, trusted):
    """Open issues to work on, oldest first. `trusted` remembers {login: has write access}."""
    found, pulls = [], open_pulls()
    for issue in sorted(github.issues("open"), key=lambda issue: issue["number"]):
        author = issue["user"]["login"]
        if issue["number"] <= after or issue["number"] in pulls or SKIP & {label["name"] for label in issue["labels"]}:
            continue
        if issue["title"] == SECURITY_TITLE:  # a public pull request would reveal it
            continue
        if author not in trusted:
            trusted[author] = authorize.can_write(author)
        if trusted[author]:
            found.append(issue)
    return found


def wait_for_one(after):
    trusted = {}
    while True:
        try:
            issues = waiting(after, trusted)
            if issues:
                return issues[0]
        except OSError as error:  # offline, asleep or GitHub is down: keep waiting
            if getattr(error, "code", 500) < 500:
                sys.exit(f"GitHub refused the request: {error}")
        time.sleep(WAIT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--after", type=int, default=0, help="ignore issues up to this number")
    parser.add_argument("--list", action="store_true", help="show what is waiting, and stop")
    parser.add_argument("--out", help="wait for an issue, then write its task to this file")
    args = parser.parse_args()

    if args.list:
        issues = waiting(args.after, {})
        newest = github.api("GET", "/issues?state=all&per_page=1")  # newest first, pull requests included
        print("Waiting: " + (", ".join(str(issue["number"]) for issue in issues) or "none"))
        print(f"Newest number: {newest[0]['number'] if newest else 0}")
        return
    issue = wait_for_one(args.after)
    task = Path(args.out)
    task.write_text(authorize.build_prompt(issue, ""), encoding="utf-8")
    task.with_name("answer.json").unlink(missing_ok=True)  # never reuse the last issue's answer
    print(f"Next issue: {issue['number']}")


if __name__ == "__main__":
    main()

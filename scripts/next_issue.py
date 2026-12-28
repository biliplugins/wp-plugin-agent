"""Find work for the `watch` skill: open issues, new support topics and other people's issues.

Only issues opened by someone with write access are worked on without asking, and that includes the
topics that the maintainer picked in `get-support`. Anyone can write in the forum or open an issue in
a public repo, so those are only reported, once, for the maintainer to choose.

    python scripts/next_issue.py --config wp-plugin-agent.yml --list       show what there is now
    python scripts/next_issue.py --config wp-plugin-agent.yml              the next issue, or wait for one
"""
import argparse
import json
import sys
import time
from pathlib import Path

import authorize
import config as config_file
import github
import support
from issue import SECURITY_TITLE
from labels import names, open_pulls

FEATURE = "triage:feature-request"
SKIP = {"agent:pr", "agent:failed", "triage:needs-info", "triage:not-a-bug"}
WAIT = 60 * 60  # seconds between checks


def waiting(trusted):
    """(issues to work on, issues by other people), oldest first and features last. `trusted` remembers {login: has write access}."""
    ours, others, pulls = [], [], open_pulls()
    for issue in sorted(github.issues("open"), key=lambda issue: (FEATURE in names(issue), issue["number"])):
        if issue["number"] in pulls or SKIP & set(names(issue)):
            continue
        if issue["title"] == SECURITY_TITLE:  # a public pull request would reveal it
            continue
        author = issue["user"]["login"]
        if author not in trusted:
            trusted[author] = authorize.can_write(author)
        (ours if trusted[author] else others).append(issue)
    return ours, others


def look(config, shown, trusted):
    """What to do now, as lines to print. Adds what it reports to `shown`, so that it is asked only once."""
    ours, others = waiting(trusted)
    if ours:
        return [f"Next issue: {ours[0]['number']}"]
    topics = [topic for topic in support.find(config, None)[0] if topic.url not in shown]
    others = [issue for issue in others if issue["number"] not in shown]
    shown += [topic.url for topic in topics] + [issue["number"] for issue in others]
    return ([f"New support topics: {len(topics)}"] if topics else []) + describe("Opened by other people", others)


def describe(heading, issues):
    return [f"{heading}: {len(issues)}"] * bool(issues) + [
        f"  {issue['number']}  {json.dumps(issue['title'][:100], ensure_ascii=False)}" for issue in issues]


def wait_for_work(config, shown):
    trusted = {}
    while True:
        try:
            found = look(config, shown, trusted)
            if found:
                return found
        except OSError as error:  # offline, asleep, or a site is down: keep waiting
            if getattr(error, "code", 500) in (401, 403, 404):
                sys.exit(f"The request was refused: {error}")
        time.sleep(WAIT)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", required=True)
    parser.add_argument("--list", action="store_true", help="show everything that is there now, and stop")
    parser.add_argument("--shown", default=".wp-agent/shown.json", help="file that remembers what was reported")
    args = parser.parse_args()
    config, memory = config_file.load(args.config), Path(args.shown)

    if args.list:
        ours, others = waiting({})
        topics = support.find(config, None)[0]
        lines = [*describe("Waiting issues", ours), *describe("Opened by other people", others),
                 f"New support topics: {len(topics)}"]
        shown = [topic.url for topic in topics] + [issue["number"] for issue in others]
    else:
        shown = json.loads(memory.read_text(encoding="utf-8")) if memory.exists() else []
        lines = wait_for_work(config, shown)
    memory.write_text(json.dumps(shown), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

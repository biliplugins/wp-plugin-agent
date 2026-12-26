"""Tell the linked issues that their fix is released, and close them."""
import argparse
import json
import re
import urllib.error

import github

TOPIC = re.compile(r"^Forum topic: (https://wordpress\.org/support/topic/[A-Za-z0-9%_-]+/)", re.M)


def comment(version, issue):
    text = f"Released in {version}."
    topic = TOPIC.search(issue["body"] or "")
    if topic:
        text += (f"\n\nDraft reply for [the forum topic]({topic[1]}), not posted:\n\n"
                 f"> Hi, thanks for the report. This is fixed in version {version}. "
                 "Please update and let us know if you still see the problem.")
    return text


def announce(version, number):
    issue = github.api("GET", f"/issues/{number}")
    if "pull_request" in issue:
        return
    github.api("POST", f"/issues/{number}/comments", {"body": comment(version, issue)})
    if issue["state"] == "open":
        github.api("PATCH", f"/issues/{number}", {"state": "closed", "state_reason": "completed"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--issues", required=True, help="JSON list of issue numbers")
    args = parser.parse_args()
    for number in json.loads(args.issues):
        try:
            announce(args.version, number)
        except urllib.error.HTTPError as error:  # deleted or locked: still tell the others
            github.warn(f"Could not update issue {number}: {error}")


if __name__ == "__main__":
    main()

"""Print the plan that `debug` posted on a feature request, for the `fix` skill.

Anyone can comment on a public repo, so only comments by people with write access count.
Their comments after the plan are printed too: they may answer its questions.
"""
import argparse
import sys

import github
from authorize import can_write


def read_comments(issue):
    found, page = [], 1
    while True:
        batch = github.api("GET", f"/issues/{issue}/comments?per_page=100&page={page}")
        found += batch
        if len(batch) < 100:
            return found
        page += 1


def find(comments):
    """The newest trusted plan and the trusted comments after it, or an empty list."""
    writers = {login: can_write(login) for login in {c["user"]["login"] for c in comments if c["user"]}}
    trusted = [c["body"].strip() for c in comments if c["user"] and writers[c["user"]["login"]]]
    plans = [number for number, body in enumerate(trusted) if body.startswith("## Plan")]
    return trusted[plans[-1]:] if plans else []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issue", required=True, type=int)
    args = parser.parse_args()
    found = find(read_comments(args.issue))
    if not found:
        sys.exit(f"Issue {args.issue} has no plan by someone with write access.")
    print("\n\n--- Later comment ---\n\n".join(found))


if __name__ == "__main__":
    main()

"""The labels that track an issue's state. Run this file to create them.

    python scripts/labels.py                                  create all labels
    python scripts/labels.py --unchecked                      list open issues without a verdict
    python scripts/labels.py --pulls 12                       show open pull requests for an issue
    python scripts/labels.py --issue 12 --verdict genuine     label an issue (add --close to close it)
    python scripts/labels.py --issue 12 --add agent:pr        add the label for a finished or failed issue
    ... --comment plan.md                                     with either: also post that file as a comment
"""
import argparse
import json
import re
from pathlib import Path

import github

UNCHECKED = "needs-triage"
VERDICTS = ("genuine", "feature-request", "needs-info", "not-a-bug")

# The maintainer adds agent:fix and release. The agent sets the others.
LABELS = {
    UNCHECKED: ("ededed", "Nobody has checked this yet"),
    "triage:genuine": ("d73a4a", "Triage found a real bug"),
    "triage:needs-info": ("fbca04", "Triage could not confirm the report"),
    "triage:feature-request": ("a2eeef", "Triage found a request for a new feature"),
    "triage:not-a-bug": ("cfd3d7", "Triage found no bug in the plugin"),
    "agent:fix": ("5319e7", "Add this label to let the agent write a fix"),
    "agent:failed": ("b60205", "The agent could not resolve this"),
    "agent:pr": ("0052cc", "The agent opened a pull request"),
    "release": ("0e8a16", "Release a new version when this PR is merged"),
}


def create_all():
    for name, (color, description) in LABELS.items():
        github.ensure_label(name, color, description)


def names(issue):
    return [label["name"] for label in issue["labels"]]


def unchecked():
    """Open issues that nobody has judged or worked on yet, oldest first."""
    return sorted((issue for issue in github.issues("open")
                   if not any(name.startswith(("triage:", "agent:")) for name in names(issue))),
                  key=lambda issue: issue["number"])


def open_pulls():
    """{issue number: [open pull requests for it]}, going by "Fixes #12" or a branch like fix/12-name."""
    found = {}
    for pull in github.api("GET", "/pulls?state=open&per_page=100"):
        numbers = re.findall(r"\b(?:fix(?:e[sd])?|close[sd]?|resolve[sd]?):?\s+#(\d+)\b", pull["body"] or "", re.I)
        numbers += re.findall(r"^(?:fix|feature)/(\d+)-", pull["head"]["ref"])
        for number in set(map(int, numbers)):
            found.setdefault(number, []).append(pull["number"])
    return found


def pulls_note(pulls):
    return "open pull request: " + ", ".join(f"#{number}" for number in pulls) if pulls else ""


def post(number, comment):
    if comment:
        print("Comment: " + github.api("POST", f"/issues/{number}/comments", {"body": comment})["html_url"])


def add(number, name):
    github.ensure_label(name, *LABELS[name])
    github.api("POST", f"/issues/{number}/labels", {"labels": [name]})
    print(f"Issue {number}: {name}")


def set_verdict(number, verdict, close):
    """Replace the old verdict and "needs-triage", and keep the issue's other labels."""
    name = f"triage:{verdict}"
    github.ensure_label(name, *LABELS[name])
    kept = [old for old in names(github.api("GET", f"/issues/{number}"))
            if old != UNCHECKED and not old.startswith("triage:")]
    github.api("PUT", f"/issues/{number}/labels", {"labels": kept + [name]})
    if close:
        github.api("PATCH", f"/issues/{number}", {"state": "closed", "state_reason": "not_planned"})
    print(f"Issue {number}: {name}" + (", closed" if close else ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--unchecked", action="store_true")
    parser.add_argument("--pulls", type=int, metavar="ISSUE")
    parser.add_argument("--issue", type=int)
    parser.add_argument("--verdict", choices=VERDICTS)
    parser.add_argument("--add", choices=("agent:pr", "agent:failed"))
    parser.add_argument("--close", action="store_true")
    parser.add_argument("--comment", metavar="FILE")
    args = parser.parse_args()
    if (args.unchecked or args.pulls) and (args.issue or args.verdict or args.add or args.close or args.comment):
        parser.error("--unchecked and --pulls only read")  # the debug skill runs them without asking
    if args.unchecked:
        found, pulls = unchecked(), open_pulls()
        print(f"{len(found)} open issues to check")
        for issue in found:
            print(f"{issue['number']}  {json.dumps(issue['title'][:100], ensure_ascii=False)}  "
                  + pulls_note(pulls.get(issue["number"])))
    elif args.pulls:
        print(pulls_note(open_pulls().get(args.pulls)) or "no open pull request")
    elif args.issue and bool(args.verdict) != bool(args.add) and not (args.add and args.close):
        comment = Path(args.comment).read_text(encoding="utf-8").strip() if args.comment else ""
        if args.comment and not comment:
            parser.error(f"{args.comment} is empty")
        if args.add:
            add(args.issue, args.add)
        else:
            set_verdict(args.issue, args.verdict, args.close)
        post(args.issue, comment)
    elif args.issue or args.verdict or args.add or args.close or args.comment:
        parser.error("--issue goes with either --verdict or --add")
    else:
        create_all()
        print("Labels ready: " + ", ".join(LABELS))


if __name__ == "__main__":
    main()

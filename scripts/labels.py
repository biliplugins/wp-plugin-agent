"""The labels that track an issue's state. Run this file to create them.

    python scripts/labels.py                                  create all labels
    python scripts/labels.py --unchecked                      list open issues without a verdict
    python scripts/labels.py --issue 12 --verdict genuine     label an issue (add --close to close it)
"""
import argparse
import json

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
    parser.add_argument("--issue", type=int)
    parser.add_argument("--verdict", choices=VERDICTS)
    parser.add_argument("--close", action="store_true")
    args = parser.parse_args()
    if args.unchecked:
        found = unchecked()
        print(f"{len(found)} open issues to check")
        for issue in found:
            print(f"{issue['number']}  {json.dumps(issue['title'][:100], ensure_ascii=False)}")
    elif args.issue and args.verdict:
        set_verdict(args.issue, args.verdict, args.close)
    elif args.issue or args.verdict or args.close:
        parser.error("--issue and --verdict go together")
    else:
        create_all()
        print("Labels ready: " + ", ".join(LABELS))


if __name__ == "__main__":
    main()

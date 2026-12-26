"""Create one labeled GitHub issue per triaged topic. No model involved.

Try it locally:
    python scripts/issue.py --config wp-agent.yml --results results.json --dry-run
"""
import argparse
import json
import re
from pathlib import Path

import config as config_file
import github
import labels

MAX_REPORT = 4000
ZERO_WIDTH = "\u200b"


def plain(text):
    """Make untrusted text show as plain text: no mentions, links, HTML or Markdown."""
    text = " ".join(text.split())
    text = re.sub(r"([\\`*_{}\[\]()<>|~!&])", r"\\\1", text)
    # A backslash does not stop GitHub from linking these, but a zero-width space does.
    for link, broken in (("@", "@_"), ("#", "#_"), ("://", ":_//"), ("www.", "www_.")):
        text = text.replace(link, broken.replace("_", ZERO_WIDTH))
    return re.sub(r"\b(GH)-(?=\d)", r"\1-" + ZERO_WIDTH, text, flags=re.I)


def fenced(text):
    """Quote untrusted text in a code block that it can't close."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    # A link to another topic must not make that topic look already filed.
    text = text.replace("/support/topic/", "/support/topic" + ZERO_WIDTH + "/")
    return f"{fence}text\n{text}\n{fence}"


def build_issue(topic, triage):
    label = "triage:" + triage["verdict"].replace("_", "-")
    if triage["security_sensitive"]:
        title = "Possible security report from the support forum"
        body = (f"Forum topic: {topic['url']}\n\n"
                "Triage flagged this as possibly security related, so no analysis is shown here. "
                "Read the topic, and keep details private until a fix is released.")
        return {"title": title, "body": body, "labels": [label]}

    note = "_This is an automated assessment and may be wrong."
    if triage["verdict"] != "feature_request":  # the fix agent only fixes bugs
        note += " Maintainers: add the `agent:fix` label to request a fix."
    files = ", ".join(f"`{path.replace('`', '')}`" for path in triage["suspected_files"]) or "none named"
    body = "\n\n".join([
        f"Forum topic: {topic['url']}",
        f"**Verdict:** {triage['verdict'].replace('_', ' ')} (confidence {triage['confidence']:.2f})",
        f"**Summary:** {plain(triage['summary']) or 'none'}",
        f"**Reason:** {plain(triage['reason']) or 'none'}",
        f"**Suspected files:** {files}",
        "**Original report** (untrusted, written by a forum user):",
        fenced(topic["body"][:MAX_REPORT]),
        note + "_",
    ])
    title = " ".join(topic["title"].split()).replace("@", "@" + ZERO_WIDTH)
    return {"title": title[:200], "body": body, "labels": [label]}


def publish(issue, assignee):
    created = github.api("POST", "/issues", issue)
    path = f"/issues/{created['number']}"
    if "triage:genuine" in issue["labels"]:
        # GitHub emails the assignee. It silently ignores people it can't assign.
        updated = github.api("POST", path + "/assignees", {"assignees": [assignee]})
        if not updated["assignees"]:
            github.warn(f"{assignee} can't be assigned to issues in this repo. Check notify.assignee.")
    elif "triage:not-a-bug" in issue["labels"]:
        github.api("PATCH", path, {"state": "closed", "state_reason": "not_planned"})
    print(f"Created {created['html_url']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--results", required=True)
    parser.add_argument("--dry-run", action="store_true", help="print the issues, create nothing")
    args = parser.parse_args()

    config = config_file.load(args.config)
    results = json.loads(Path(args.results).read_text(encoding="utf-8"))
    if args.dry_run:
        for item in results:
            issue = build_issue(item["topic"], item["triage"])
            print(f"--- {issue['title']}  {issue['labels']}\n{issue['body']}\n")
        return

    labels.create_all()
    bodies = github.issue_bodies()  # check again: another run may have just filed it
    for item in results:
        if not any(item["topic"]["url"] in body for body in bodies):
            publish(build_issue(item["topic"], item["triage"]), config["notify"]["assignee"])


if __name__ == "__main__":
    main()

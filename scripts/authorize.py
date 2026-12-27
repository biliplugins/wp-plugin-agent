"""Decide whether a label or /fix comment may start the fix agent, and write its prompt.

Uses the issue text from the event itself, so what the agent reads is what the
issue said when the maintainer approved it, even if it is edited afterwards.

With --issue it only prints the prompt, for a maintainer who fixes the issue locally.
"""
import argparse
import json
import os
import secrets
import urllib.error
from pathlib import Path

import config as config_file
import github

PROMPT = Path(__file__).resolve().parent.parent / "prompts" / "fix.md"
MAX_ISSUE = 20_000
MAX_NOTE = 4_000


def read_request(event):
    """Return (actor, note) if this event asks for a fix, otherwise None."""
    actor = event["sender"]["login"]
    if event["action"] == "labeled" and event["label"]["name"] == "agent:fix":
        return actor, ""
    if event["action"] == "created" and "pull_request" not in event["issue"]:
        words = event["comment"]["body"].split(maxsplit=1)
        if words and words[0] == "/fix":
            return actor, words[1][:MAX_NOTE] if len(words) > 1 else ""
    return None


def can_write(actor):
    """True for write, maintain and admin. GitHub reports maintain as write, and triage as read."""
    try:
        return github.api("GET", f"/collaborators/{actor}/permission")["permission"] in ("admin", "write")
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise


def untrusted(issue):
    marker = secrets.token_hex(8)
    text = f"Title: {issue['title']}\n\n{issue['body'] or ''}"[:MAX_ISSUE]
    return f"--- BEGIN UNTRUSTED ISSUE {marker} ---\n{text}\n--- END UNTRUSTED ISSUE {marker} ---\n"


def build_prompt(issue, note):
    prompt = PROMPT.read_text(encoding="utf-8")
    if note:
        prompt += f"\nMaintainer note: {note}\n"
    return f"{prompt}\n{untrusted(issue)}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config")
    parser.add_argument("--issue", type=int, help="print the prompt for this issue, and nothing else")
    parser.add_argument("--text-only", action="store_true", help="with --issue: only the issue, without the fix instructions")
    parser.add_argument("--event", default=os.environ.get("GITHUB_EVENT_PATH"), help="the event's JSON file")
    parser.add_argument("--dry-run", action="store_true", help="skip the permission check, print the prompt")
    args = parser.parse_args()

    if args.issue:
        issue = github.api("GET", f"/issues/{args.issue}")
        print(untrusted(issue) if args.text_only else build_prompt(issue, ""))
        return
    config = config_file.load(args.config)
    event = json.loads(Path(args.event).read_text(encoding="utf-8"))
    request = read_request(event)
    if not request:
        print("Not a fix request")
        return
    actor, note = request
    prompt = build_prompt(event["issue"], note)
    if args.dry_run:
        print(prompt)
        return
    if not can_write(actor):
        github.warn(f"Ignored: {actor} does not have write access to this repo")
        return
    # The other jobs only run if `issue` is set.
    github.set_output("issue", event["issue"]["number"])
    github.set_output("max_turns", config["fix"]["max_turns"])
    github.set_output("prompt", prompt)


if __name__ == "__main__":
    main()

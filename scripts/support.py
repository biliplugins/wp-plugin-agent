"""Copy new support topics to GitHub issues, for the `get-support` skill. Judges nothing, uses no model.

    python scripts/support.py --config wp-plugin-agent.yml --topics topics.json                list new topics
    python scripts/support.py --config wp-plugin-agent.yml --topics topics.json --create 1,3   file these (or: all)
"""
import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

import config as config_file
import detect
import github
import labels
import sources
from issue import MAX_REPORT, ZERO_WIDTH, fenced


def build_issue(topic):
    body = "\n\n".join([
        f"Forum topic: {topic['url']}",
        "**Original report** (untrusted, written by a forum user):",
        fenced(topic["body"][:MAX_REPORT]),
        "_Copied from the support forum. Nobody has checked it yet._",
    ])
    title = " ".join(topic["title"].split()).replace("@", "@" + ZERO_WIDTH)
    return {"title": title[:200], "body": body, "labels": [labels.UNCHECKED]}


def find(config, days, feed=None):
    """Return (new topics, older ones), both without an issue and oldest first."""
    settings = {**config["triage"], "max_topics_per_run": None}  # the user picks, so show them all
    bodies, topics = github.issue_bodies(), sources.fetch(config, feed)
    if days is not None:
        settings["max_topic_age_days"] = days
    new = detect.select(topics, bodies, {"triage": settings})
    every = detect.select(topics, bodies, {"triage": {**settings, "max_topic_age_days": 36500}})
    return new, every[:len(every) - len(new)]


def pick(topics, choice):
    if choice == "all":
        return topics
    numbers = [int(number) for number in choice.split(",")]
    if not all(1 <= number <= len(topics) for number in numbers):
        raise ValueError
    return [topics[number - 1] for number in sorted(set(numbers))]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", required=True)
    parser.add_argument("--topics", required=True, help="file that keeps the list between the two steps")
    parser.add_argument("--days", type=int, help="how far to look back, instead of triage.max_topic_age_days")
    parser.add_argument("--feed", help="read a saved feed file instead of the network")
    parser.add_argument("--create", help='numbers from the list, such as 1,3, or "all"')
    args = parser.parse_args()
    saved = Path(args.topics)

    if not args.create:
        try:
            config = config_file.load(args.config)
            config_file.check_main_file(config)
        except config_file.ConfigError as problem:
            sys.exit(f"Problem in {args.config}: {problem}")
        topics, older = find(config, args.days, args.feed)
        saved.write_text(json.dumps([asdict(topic) for topic in topics]), encoding="utf-8")
        print(f"{len(topics)} new topics, {len(older)} older ones without an issue"
              + (f", the newest from {older[-1].published[:10]}" if older else ""))
        for number, topic in enumerate(topics, 1):
            print(f"{number}. {topic.published[:10]}  {json.dumps(topic.title[:100], ensure_ascii=False)}  {topic.url}")
        return

    try:
        chosen = pick(json.loads(saved.read_text(encoding="utf-8")), args.create)
    except (OSError, ValueError):
        sys.exit('List the topics first, then pass numbers from that list, such as 1,3, or "all".')
    github.ensure_label(labels.UNCHECKED, *labels.LABELS[labels.UNCHECKED])
    bodies = github.issue_bodies()  # check again: it may have been filed since the list was made
    for topic in chosen:
        if any(topic["url"] in body for body in bodies):
            print(f"Already filed: {topic['url']}")
            continue
        print(f"Created {github.api('POST', '/issues', build_issue(topic))['html_url']}")


if __name__ == "__main__":
    main()

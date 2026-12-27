"""Find forum topics that have no GitHub issue yet. Never writes to GitHub.

Try it locally:
    python scripts/detect.py --config wp-plugin-agent.yml --out topics.json --dry-run
"""
import argparse
import json
import os
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import config as config_file
import github
import sources


def select(topics, bodies, config, now=None):
    """Drop old and already-filed topics. Oldest first, so none age out while waiting."""
    settings = config["triage"]
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=settings["max_topic_age_days"])
    fresh = [topic for topic in topics
             if datetime.fromisoformat(topic.published) >= cutoff
             and not any(topic.url in body for body in bodies)]
    fresh.sort(key=lambda topic: datetime.fromisoformat(topic.published))
    return fresh[:settings["max_topics_per_run"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--feed", help="read a saved feed file instead of the network")
    parser.add_argument("--dry-run", action="store_true",
                        help="works without GITHUB_REPOSITORY (then nothing is deduplicated)")
    args = parser.parse_args()

    config = config_file.load(args.config)
    topics = sources.fetch(config, args.feed)
    if args.dry_run and not os.environ.get("GITHUB_REPOSITORY"):
        print("GITHUB_REPOSITORY is not set: skipping the check for existing issues")
        bodies = []
    else:
        bodies = github.issue_bodies()
    chosen = select(topics, bodies, config)

    print(f"{len(topics)} topics in the feed, {len(chosen)} to triage")
    for topic in chosen:
        print(f"  {topic.published[:10]}  {topic.url}")
    Path(args.out).write_text(json.dumps([asdict(topic) for topic in chosen], indent=2), encoding="utf-8")
    github.set_output("count", len(chosen))


if __name__ == "__main__":
    main()

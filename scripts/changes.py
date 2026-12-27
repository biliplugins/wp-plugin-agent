"""Show what goes into the plugin's next release. Only reads. Used by the `release` skill.

  run.sh changes --config .github/wp-plugin-agent.yml [--version 1.3.0]

Lists the pull requests merged with the next version's milestone. If there are none, lists the ones merged since
the last release. Stops unless this is the default branch, the same as on GitHub.
"""
import argparse
import os
import re
import sys
import urllib.error
from pathlib import Path

import config as config_file
import github
import release
import versions
from patch import git


def check_branch():
    """A release always starts from the default branch, exactly as it is on GitHub."""
    default = os.environ["BASE_BRANCH"]
    current = git(".", "branch", "--show-current").decode().strip()
    if current != default:
        raise release.ReleaseError(f"This is the branch “{current}”. A release starts from the default branch, “{default}”.")
    if git(".", "rev-parse", "HEAD") != git(".", "rev-parse", f"origin/{default}"):
        raise release.ReleaseError(f"“{default}” is not the same here as on GitHub. Pull the latest code, and push or move your "
                                   "own commits first.")


def number(version):
    """"v1.2.3" -> (1, 2, 3), or None if it isn't a version."""
    match = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?", version.strip(), re.I)
    return tuple(int(part or 0) for part in match.groups()) if match else None


def milestones():
    """{version: milestone} for the milestones that are named after a version."""
    every, page = [], 1
    while len(every) == (page - 1) * 100:
        every += github.api("GET", f"/milestones?state=all&per_page=100&page={page}")
        page += 1
    return {number(each["title"]): each for each in every if number(each["title"])}


def milestone_prs(milestone):
    """The pull requests in a milestone that are merged into the default branch, oldest first."""
    found, page, size = [], 1, 100
    while size == 100:
        batch = github.api("GET", f"/issues?milestone={milestone['number']}&state=closed&per_page=100&page={page}")
        found += [item["number"] for item in batch if item.get("pull_request", {}).get("merged_at")]
        page, size = page + 1, len(batch)
    prs = [github.api("GET", f"/pulls/{each}") for each in found]
    return sorted((pr for pr in prs if pr["base"]["ref"] == os.environ["BASE_BRANCH"]), key=lambda pr: pr["merged_at"])


def next_version(old, wanted, planned, part):
    """(version, note) for the release. Raises if the wanted version can't be released."""
    expected = [release.bump(old, each) for each in ("patch", "minor", "major")]
    options = f"The next versions are {', '.join(expected)}."
    if not wanted:
        later = sorted(version for version, each in planned.items() if version > number(old) and each["state"] == "open")
        if later:
            return ".".join(map(str, later[0])), f"suggested, because it is the next open milestone. {options}"
        return release.bump(old, part), f"suggested, because there is no later open milestone. {options}"
    if not re.fullmatch(r"v?\d+\.\d+\.\d+", wanted):
        raise release.ReleaseError(f"“{wanted}” is not a version like 1.2.3. {options}")
    new = wanted.lstrip("v")
    if number(new) <= number(old):
        raise release.ReleaseError(f"{new} is not higher than the current version {old}, so sites would never see it as an "
                                   f"update. {options}")
    return new, "" if new in expected else f"SKIPS a version. {options}"


def show(prs):
    for pr in prs:
        issues = "".join(f", issue #{each}" for each in release.linked_issues([pr]))
        print(f"  #{pr['number']}  {release.changelog_line(pr)}  ({pr['head']['ref']}{issues})")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--version", default="")
    args = parser.parse_args()
    config = config_file.load(args.config)
    main_file = config["plugin"]["main_file"]
    try:
        check_branch()
        stated = {}
        for path in git(".", "ls-files", "-z").decode().split("\0")[:-1]:
            if not path.startswith(("vendor/", "node_modules/")) and Path(path).is_file():
                if path.endswith(".php") or path.lower() == "readme.txt":
                    stated[path] = versions.stated(Path(path).read_text(encoding="utf-8", errors="replace"), path, config)
        if not stated.get(main_file):
            raise release.ReleaseError(f"{main_file} has no Version header")
        old = stated[main_file][0]
        planned = milestones()
        new, note = next_version(old, args.version, planned, config["release"]["bump"])
        print(f"Current version: {old}\nNext version: {new}" + (f" ({note})" if note else ""))
        for path, values in stated.items():
            for value in values:
                wrong = "" if value.strip("'\"") == old else f"  DIFFERENT from {old}"
                print(f"  {path} says {value}{wrong}")
        if git(".", "tag", "--list", f"v{new}", new).strip():
            print(f"There is ALREADY A TAG for {new}")

        try:
            since, problem = release.merged_prs(".", old, None), ""
        except release.ReleaseError as error:
            since, problem = [], str(error)
        milestone = planned.get(number(new))
        chosen = milestone_prs(milestone) if milestone else []
        if chosen:
            print(f"\nMerged with the milestone “{milestone['title']}”:")
            show(chosen)
            numbers = {pr["number"] for pr in chosen}
            others = [pr for pr in since if pr["number"] not in numbers]
            if others:
                print(f"\nNOT in the milestone, but merged since {old}, so the release contains them too:")
                show(others)
        else:
            why = f"No merged pull request in the milestone “{milestone['title']}”" if milestone else f"No milestone for {new}"
            if problem:
                raise release.ReleaseError(f"{why}, and the ones since the last release can't be listed. {problem}")
            print(f"\n{why}. Merged since {old}:" + ("" if since else " none"))
            show(since)
        if milestone and milestone["open_issues"]:
            print(f"\nThe milestone still has {milestone['open_issues']} open issues or pull requests")
        print("\nTags look like: " + (git(".", "tag", "--sort=-creatordate").decode().split() or ["none yet"])[0])
        print("Workflows that a new GitHub release or tag starts: " + (", ".join(release.started_workflows(".")) or "none"))
    except (release.ReleaseError, urllib.error.URLError) as reason:
        sys.exit(f"Problem: {reason}")


if __name__ == "__main__":
    main()

"""Bump the version, update the changelog, tag and create a GitHub release. No model involved.

Preview it locally, inside a clone of the plugin (changes nothing):
    GITHUB_REPOSITORY=owner/repo BASE_BRANCH=main \\
        python scripts/release.py --config .github/wp-plugin-agent.yml --repo . --dry-run
"""
import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import urllib.error
from pathlib import Path

import yaml

import config as config_file
import github
import versions
from patch import commit, git

MAX_COMMITS = 200
CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+#(\d+)", re.I)


class ReleaseError(Exception):
    pass


def bump(version, part):
    if not re.fullmatch(r"\d+(\.\d+){1,2}", version):
        raise ReleaseError(f"Can't bump version “{version}”. It must look like 1.2 or 1.2.3.")
    major, minor, patch = [int(number) for number in (version + ".0").split(".")[:3]]
    return {"major": f"{major + 1}.0.0", "minor": f"{major}.{minor + 1}.0",
            "patch": f"{major}.{minor}.{patch + 1}"}[part]


# --- What is in this release ------------------------------------------------

def merged_prs(repo, version, event_pr):
    """PRs merged since the current version's tag, oldest first."""
    tags = git(repo, "tag", "--list", f"v{version}", version).decode().split()
    if not tags:
        if event_pr:
            return [event_pr]  # first release with this tool: don't list the whole history
        raise ReleaseError(f"There is no tag for the current version. Tag its commit as v{version} first.")
    commits = git(repo, "rev-list", "--first-parent", "--reverse", f"{tags[0]}..HEAD").decode().split()
    if len(commits) > MAX_COMMITS:
        raise ReleaseError(f"More than {MAX_COMMITS} commits since {tags[0]}. Make this release by hand.")
    found = {}
    for commit in commits:
        for pr in github.api("GET", f"/commits/{commit}/pulls"):
            if pr["merged_at"] and pr["base"]["ref"] == os.environ["BASE_BRANCH"]:
                found[pr["number"]] = pr
    return list(found.values())


def changelog_line(pr):
    """A PR title as one safe line of readme.txt and release notes."""
    title = " ".join(re.sub(r"[@#<>`\[\]]|://", " ", pr["title"]).split())
    return title.lstrip("=*- ")[:200] or f"Pull request {pr['number']}"


def linked_issues(prs):
    return sorted({int(number) for pr in prs for number in CLOSES.findall(pr["body"] or "")})


# --- Editing the files ------------------------------------------------------

def read(path):
    with open(path, encoding="utf-8", newline="") as file:  # newline="" keeps Windows line endings
        return file.read()


def edited_files(repo, config, old, new, lines):
    """Return {path: new text}. Raises if the files disagree about the current version."""
    tracked = git(repo, "ls-files", "-z").decode().split("\0")
    main_file = config["plugin"]["main_file"]
    readme = next((path for path in tracked if path.lower() == "readme.txt"), None)
    if not readme and config["release"]["wporg_deploy"]:
        raise ReleaseError("readme.txt is missing. wordpress.org needs it.")

    paths = [path for path in (main_file, readme) if path]
    if config["plugin"]["version_constant"]:
        constant_files = [path for path in tracked if path.endswith(".php") and not path.startswith("vendor/")
                          and path != main_file and versions.stated(read(Path(repo, path)), path, config)]
        paths += constant_files
        name = config["plugin"]["version_constant"]
        if not constant_files and name not in read(Path(repo, main_file)):
            raise ReleaseError(f"The version constant {name} was not found.")

    edits = {}
    for path in paths:
        text = read(Path(repo, path))
        stated = versions.stated(text, path, config)
        if not stated or any(value.strip("'\"") != old for value in stated):
            raise ReleaseError(f"{path} should state version {old}, but it says: {', '.join(stated) or 'nothing'}")
        for pattern in versions.patterns(path, config):
            text = pattern.sub(lambda match: match[1] + match[2].replace(old, new), text)
        edits[path] = add_changelog(text, new, lines) if path == readme else text
    return edits


def add_changelog(text, version, lines):
    end = "\r\n" if "\r\n" in text else "\n"
    entry = end.join([f"= {version} =", *(f"* {line}" for line in lines)]) + end
    heading = re.search(r"^==[ \t]*Changelog[ \t]*==[ \t]*\r?$\n?", text, re.M | re.I)
    if not heading:
        return text.rstrip() + f"{end}{end}== Changelog =={end}{end}{entry}"
    return text[:heading.end()].rstrip() + end + end + entry + end + text[heading.end():].lstrip()


def started_workflows(repo):
    """The plugin's own workflows that a release made from your computer starts.

    A release made inside GitHub Actions starts none, because GITHUB_TOKEN can't.
    """
    found = []
    for path in sorted(Path(repo, ".github", "workflows").glob("*.y*ml")):
        text = path.read_text(encoding="utf-8")
        try:
            data = yaml.safe_load(text)
            events = data.get("on", data.get(True))  # YAML reads a bare `on` as True
        except (yaml.YAMLError, AttributeError):
            events = ["release"]  # can't tell, so mention it
        events = events if isinstance(events, dict) else dict.fromkeys([events] if isinstance(events, str) else events or [])
        push = events.get("push") or {}
        on_tag = "push" in events and ("tags" in push or "tags-ignore" in push or not {"branches", "branches-ignore"} & set(push))
        if on_tag or {"release", "create"} & set(events):
            publishes = re.search(r"wordpress-plugin-deploy|svn", text, re.I)
            found.append(path.name + (" (looks like it publishes to wordpress.org)" if publishes else ""))
    return found


# --- Publishing -------------------------------------------------------------

def publish(repo, edits, version, notes):
    for path, text in edits.items():
        with open(Path(repo, path), "w", encoding="utf-8", newline="") as file:
            file.write(text)
    git(repo, "add", "--", *edits)
    commit(repo, f"Release {version}")
    git(repo, "tag", f"v{version}")
    branch = os.environ["BASE_BRANCH"]
    try:  # atomic: either the commit and the tag both arrive, or neither does
        git(repo, "push", "--quiet", "--atomic", "origin", f"HEAD:refs/heads/{branch}", f"refs/tags/v{version}")
    except subprocess.CalledProcessError as error:
        raise ReleaseError(f"Could not push to {branch}. If it is protected, let GitHub Actions bypass the rule. "
                           f"Git said: {error.stderr.decode(errors='replace').strip()}") from None
    try:
        github.api("POST", "/releases", {"tag_name": f"v{version}", "name": version, "body": notes})
    except urllib.error.HTTPError as error:
        # The version is already pushed, so carry on: failing here would skip the deploy.
        github.warn(f"v{version} is tagged, but the GitHub release could not be created: {error}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", required=True)
    parser.add_argument("--repo", required=True, help="a full clone, with tags, on the default branch")
    parser.add_argument("--event", help="the event's JSON file, if a merged PR started this")
    parser.add_argument("--dry-run", action="store_true", help="show the changes, make none")
    args = parser.parse_args()

    config = config_file.load(args.config)
    event = json.loads(Path(args.event).read_text(encoding="utf-8")) if args.event else {}
    try:
        main_file = config["plugin"]["main_file"]
        stated = versions.stated(read(Path(args.repo, main_file)), main_file, config)
        if not stated:
            raise ReleaseError(f"{main_file} has no Version header")
        old = stated[0]
        new = bump(old, config["release"]["bump"])
        if git(args.repo, "tag", "--list", f"v{new}", new).strip():
            raise ReleaseError(f"Version {new} is already tagged")
        prs = merged_prs(args.repo, old, event.get("pull_request"))
        if not prs:
            raise ReleaseError(f"No pull requests were merged since {old}, so there is nothing to release")
        lines = [changelog_line(pr) for pr in prs]
        edits = edited_files(args.repo, config, old, new, lines)
        print(f"{old} -> {new}, pull requests: {', '.join(str(pr['number']) for pr in prs)}")
        if args.dry_run:
            for path, text in edits.items():
                print("\n".join(difflib.unified_diff(read(Path(args.repo, path)).splitlines(), text.splitlines(),
                                                     path, path, lineterm="")))
            if not os.environ.get("GITHUB_ACTIONS"):
                started = ", ".join(started_workflows(args.repo)) or "none"
                print(f"\nWorkflows that a release from this computer also starts: {started}")
            return
        publish(args.repo, edits, new, "\n".join(f"* {line}" for line in lines))
    except ReleaseError as reason:
        sys.exit(f"::error::{reason}")

    github.set_output("version", new)
    github.set_output("slug", config["plugin"]["slug"])
    github.set_output("deploy", str(config["release"]["wporg_deploy"]).lower())
    github.set_output("issues", json.dumps(linked_issues(prs)))


if __name__ == "__main__":
    main()

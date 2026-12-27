"""Publish a release to wordpress.org. Used by the `deploy` skill.

  run.sh deploy --check [--version 1.3.0]                                     what is released already, and what comes next
  run.sh deploy --version 1.3.0 [--build "npm ci" --build "npm run build"]    prepare, and show what would change
  run.sh deploy --version 1.3.0 --publish [--username NAME]                   publish exactly what was prepared

The check only reads. A GitHub release may start a workflow that publishes. The other two publish with SVN instead.
Prepares trunk and tags/1.3.0 in .wp-agent/deploy/svn from the tag's code on GitHub, never from the working files.
Uses the password that SVN has saved on this computer, and never asks for it.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import config as config_file
import github
import release
import versions
from patch import git

FOLDER = Path(".wp-agent/deploy")
NOTES = Path(".wp-agent/release-notes.md")
VERSION = re.compile(r"\d+(\.\d+){1,3}")
NEVER = (".git", ".github", ".claude", ".wp-agent", ".wordpress-org", ".distignore", ".gitattributes", ".gitignore",
         "node_modules", ".DS_Store")
SUSPICIOUS = re.compile(r"(^|/)(\.env[^/]*|[^/]+\.(zip|sql|log|pem|key|map|sh)|tests?|\.vscode|\.idea|CLAUDE\.md)(/|$)", re.I)


class DeployError(Exception):
    pass


def svn(*args, check=True):
    result = subprocess.run(["svn", *map(str, args), "--non-interactive"], capture_output=True, text=True)
    if check and result.returncode:
        raise DeployError(f"svn {args[0]} failed: {result.stderr.strip()}")
    return result


def exact(path):
    return f"{path}@"  # so that SVN doesn't read an @ in a file name as a revision


def release_tag(version):
    """The version's tag, after checking that GitHub has the same one."""
    tags = git(".", "tag", "--list", f"v{version}", version).decode().split()
    if len(tags) != 1:
        raise DeployError(f"Found {len(tags) or 'no'} tags for {version}. Create the release on GitHub first, then run: git fetch --tags origin")
    remote = git(".", "ls-remote", "origin", f"refs/tags/{tags[0]}").decode().split()
    if not remote or remote[0] != git(".", "rev-parse", f"refs/tags/{tags[0]}").decode().strip():
        raise DeployError(f"The tag {tags[0]} isn't the same on GitHub as here.")
    return tags[0]


def check_versions(code, config, version):
    readme = next((path.name for path in code.iterdir() if path.name.lower() == "readme.txt"), None)
    if not readme:
        raise DeployError("readme.txt is missing. wordpress.org needs it.")
    for path in (config["plugin"]["main_file"], readme):
        stated = versions.stated((code / path).read_text(encoding="utf-8", errors="replace"), path, config)
        if not stated or any(value.strip("'\"") != version for value in stated):
            raise DeployError(f"{path} should say {version}, but it says: {', '.join(stated) or 'nothing'}")


def found(url, get=urllib.request.urlopen):
    """False if the address doesn't exist. Any other problem is an error, not a no."""
    try:
        get(url, timeout=30).close()
        return True
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise


def on_github(tag):
    try:
        return github.api("GET", f"/releases/tags/{tag}")["html_url"]
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def check(config, version, url):
    """Show what is released already. Saves the version's changelog as notes for the GitHub release."""
    if not os.environ.get("GITHUB_REPOSITORY"):
        raise DeployError("Can't tell which GitHub repo this is. Run: gh auth login")
    git(".", "fetch", "-q", "--tags", "origin")
    default, main_file = f"origin/{os.environ['BASE_BRANCH']}", config["plugin"]["main_file"]
    if not version:
        version = (versions.stated(git(".", "show", f"{default}:{main_file}").decode(errors="replace"), main_file, config) or [""])[0]
        if not VERSION.fullmatch(version):
            raise DeployError(f"{main_file} has no version like 1.2.3")
    tagged = bool(git(".", "tag", "--list", f"v{version}", version).strip())
    newest = (git(".", "tag", "--sort=-creatordate").decode().split() or ["v"])[0]
    tag = release_tag(version) if tagged else ("v" if newest.startswith("v") else "") + version
    commit = git(".", "rev-parse", f"refs/tags/{tag}^{{commit}}" if tagged else default).decode().strip()
    with tempfile.TemporaryDirectory() as folder:
        code = Path(folder) / "code"
        subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", ".", str(code)], check=True)
        git(code, "checkout", "-q", "--detach", commit)
        try:
            check_versions(code, config, version)
        except DeployError as reason:
            raise DeployError(f"{reason}" + ("" if tagged else f"\nIs the pull request of release/{version} merged?")) from None
        workflows = release.started_workflows(code)
        readme = next(path for path in code.iterdir() if path.name.lower() == "readme.txt").read_text(encoding="utf-8", errors="replace")
    entry = re.search(rf"^=+[ \t]*v?{re.escape(version)}\b(?!\.\d)[^\n]*\n(.*?)(?=^=|\Z)", readme, re.M | re.S)
    NOTES.write_text((entry[1].strip() if entry else "") + "\n", encoding="utf-8")

    published, page = found(f"{url}/tags/{version}/"), on_github(tag)
    print(f"Version: {version}\nOn wordpress.org: {'YES, already published' if published else 'no'}")
    print(f"GitHub release: {page or 'no'}\nTag: {tag}, {'exists' if tagged else 'new'}, commit {commit}")
    print("Workflows that a GitHub release or tag starts: " + (", ".join(workflows) or "none"))
    print(f"Notes in {NOTES}:\n{NOTES.read_text(encoding='utf-8').strip() or 'NONE: the changelog has no entry for this version'}")
    if not page and not published:
        print(f'\nTo create the GitHub release:\ngh release create {tag} --target {commit} --title "{tag}" --notes-file {NOTES}')


def build(code, commands):
    hidden = ("GITHUB_TOKEN", "GH_TOKEN", "BT")
    env = {name: value for name, value in os.environ.items() if name not in hidden}
    for command in commands:
        print(f"Building: {command}", flush=True)
        result = subprocess.run(command, shell=True, cwd=code, env=env, capture_output=True, text=True, timeout=540)
        if result.returncode:
            raise DeployError(f"“{command}” failed:\n{(result.stdout + result.stderr)[-2000:]}")


def sync(source, target, excludes):
    """Make target the same as source, and tell SVN about new and removed files."""
    options = [f"--exclude={pattern}" for pattern in excludes]
    subprocess.run(["rsync", "-rc", "--delete", "--delete-excluded", *options, f"{source}/", f"{target}/"], check=True)
    for line in svn("status", "--no-ignore", target).stdout.splitlines():
        state, path = line[0], line[8:]
        if state in "?I":
            svn("add", "--force", "--no-ignore", exact(path))
        elif state == "!":
            svn("delete", "--force", exact(path))
        elif state not in "AMDR ":
            raise DeployError(f"SVN can't handle this change by itself: {line}")


def left_out(code):
    """What the plugin keeps out of its releases, as rsync patterns."""
    if (code / ".distignore").exists():
        lines = (code / ".distignore").read_text().splitlines()
        return [line.strip() for line in lines if line.strip() and not line.startswith("#")]
    attributes = code / ".gitattributes"
    lines = attributes.read_text().splitlines() if attributes.exists() else []
    return [line.split()[0] for line in lines if "export-ignore" in line.split()[1:]]


def fingerprint():
    """Changes if anything in the prepared folder changes."""
    digest = hashlib.sha256()
    for path in sorted(p for p in (FOLDER / "svn").rglob("*") if ".svn" not in p.parts and p.is_file()):
        digest.update(str(path).encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def prepare(config, version, commands, url):
    if svn("info", url, check=False).returncode:
        raise DeployError(f"Can't open {url}. Check plugin.slug in the config, and your connection.")
    if svn("info", f"{url}/tags/{version}", check=False).returncode == 0:
        raise DeployError(f"{version} is already on wordpress.org. A published version can't be replaced: release a new one.")
    tag, target = release_tag(version), FOLDER / "svn"
    shutil.rmtree(FOLDER, ignore_errors=True)
    FOLDER.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as folder:  # outside the repo, so that a build can't pick up its files
        code = Path(folder) / config["plugin"]["slug"]
        subprocess.run(["git", "-c", "advice.detachedHead=false", "clone", "-q", "--branch", tag, ".", str(code)], check=True)
        check_versions(code, config, version)
        build(code, commands)
        print("Getting the current files from wordpress.org", flush=True)
        svn("checkout", "-q", "--depth", "immediates", url, target)
        for name in ("trunk", "assets"):
            if (target / name).exists():
                svn("update", "-q", "--set-depth", "infinity", target / name)
        excludes = [*NEVER, *left_out(code)]
        sync(code, target / "trunk", excludes)
        if (code / ".wordpress-org").is_dir() and (target / "assets").exists():
            sync(code / ".wordpress-org", target / "assets", (".DS_Store",))
        scripts = json.loads((code / "package.json").read_text()).get("scripts", {}) if (code / "package.json").exists() else {}
    if not (target / "trunk" / config["plugin"]["main_file"]).exists():
        raise DeployError("The plugin's main file would be left out. Check .distignore.")

    changes = [(line[0], line[8:].removeprefix(f"{target}/")) for line in svn("status", target).stdout.splitlines()]
    files = [p for p in (target / "trunk").rglob("*") if p.is_file()]
    svn("copy", "-q", target / "trunk", target / "tags" / version)
    (FOLDER / "ready.json").write_text(json.dumps({"version": version, "url": url, "fingerprint": fingerprint()}))

    print(f"\nReady to publish {tag} to {url}\n{len(files)} files, {sum(p.stat().st_size for p in files) / 1048576:.1f} MB")
    for state, title in (("D", "Removed"), ("A", "Added"), ("M", "Changed")):
        paths = [path for each, path in changes if each == state]
        print(f"\n{title} ({len(paths)}):" + "".join(f"\n  {path}" for path in paths[:60]) + ("\n  ..." if len(paths) > 60 else ""))
    odd = sorted({str(p.relative_to(target)) for p in files if SUSPICIOUS.search(str(p.relative_to(target / "trunk")))})
    if odd:
        print(f"\nWARNING, users don't need these ({len(odd)}):" + "".join(f"\n  {path}" for path in odd[:20]))
    if not commands and "build" in scripts:
        print("\nWARNING: package.json has a build script, and nothing was built")


def publish(version, username, url):
    try:
        ready = json.loads((FOLDER / "ready.json").read_text())
    except FileNotFoundError:
        raise DeployError("Nothing is prepared. Run this without --publish first.") from None
    if (ready["version"], ready["url"]) != (version, url) or ready["fingerprint"] != fingerprint():
        raise DeployError("This isn't what was prepared and shown. Run this without --publish again.")
    command = ["commit", (FOLDER / "svn").resolve(), "-m", f"Release {version}"]
    result = svn(*command, *(["--username", username] if username else []), check=False)
    if re.search(r"E170001|E215004|E170013.*auth", result.stderr, re.S):
        raise DeployError("Nothing was published: SVN has no working login saved on this computer. Run this in your own terminal, with "
                          "your wordpress.org username. SVN asks for the password itself:\n"
                          f'svn commit "{command[1]}" -m "Release {version}" --username YOUR_USERNAME')
    if result.returncode:
        raise DeployError(f"Nothing was published: {result.stderr.strip()}")
    print(result.stdout.strip().splitlines()[-1])
    if svn("info", f"{url}/tags/{version}", check=False).returncode:
        raise DeployError(f"SVN reported no error, but {url}/tags/{version} isn't there. Check it before you try again.")
    print(f"Published {version}: {url}/tags/{version}")
    shutil.rmtree(FOLDER)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=".github/wp-plugin-agent.yml")
    parser.add_argument("--version", default="", help="needed for everything but --check")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--build", action="append", metavar="COMMAND", help="replaces release.build in the config")
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--username")
    args = parser.parse_args()
    config = config_file.load(args.config)
    version = args.version.removeprefix("v")
    if not VERSION.fullmatch(version) and (version or not args.check):
        sys.exit(f"Problem: “{version}” is not a version like 1.2.3")
    for tool in ("svn", "rsync"):
        if not args.check and not shutil.which(tool):
            sys.exit(f"Problem: {tool} is not installed" + (". On a Mac: brew install svn" if tool == "svn" else ""))
    # Tests use a local SVN repo.
    url = os.environ.get("WP_AGENT_SVN_URL") or f"https://plugins.svn.wordpress.org/{config['plugin']['slug']}"
    try:
        if args.check:
            check(config, version, url)
        elif args.publish:
            publish(version, args.username, url)
        else:
            prepare(config, version, args.build or config["release"]["build"], url)
    except (DeployError, subprocess.CalledProcessError, subprocess.TimeoutExpired, urllib.error.URLError) as reason:
        sys.exit(f"Problem: {reason}")


if __name__ == "__main__":
    main()

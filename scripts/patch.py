"""Apply the fix agent's patch and enforce what it may not change."""
import os
import subprocess
from pathlib import Path, PurePosixPath

import versions

FORBIDDEN_NAMES = {
    "claude.md", "agents.md", "composer.json", "composer.lock",
    "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
}
FORBIDDEN_DIRS = {"vendor", "node_modules"}


class Rejected(Exception):
    """The patch breaks a rule. The message is safe to show in an issue."""


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout


def commit(repo, message):
    """Commit what is staged: as the bot in GitHub Actions, as yourself on your computer."""
    bot = ["-c", "user.name=github-actions[bot]",
           "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com"]
    git(repo, *(bot if os.environ.get("GITHUB_ACTIONS") else []), "commit", "--quiet", "-m", message)


def apply(repo, patch, config):
    """Apply and stage the patch, then return the changed paths. Raises Rejected."""
    patch = Path(patch).resolve()
    if not patch.stat().st_size:
        raise Rejected("The agent did not change any files.")
    try:
        git(repo, "apply", "--index", "--whitespace=nowarn", str(patch))
    except subprocess.CalledProcessError:
        raise Rejected("The agent's patch could not be applied.") from None

    # Ask git what changed. Never trust the patch's own headers.
    fields = git(repo, "diff", "--cached", "--raw", "--no-renames", "-z", "HEAD").decode("utf-8", "replace").split("\0")
    changes = list(zip(fields[0::2], fields[1::2]))
    for info, path in changes:
        old_mode, new_mode = info.lstrip(":").split()[:2]
        if new_mode not in ("000000", "100644", old_mode) or "120000" in (old_mode, new_mode):
            raise Rejected("The fix adds a link, a submodule or an executable file.")
        if is_forbidden(path):
            raise Rejected("The fix changes a protected file, such as a workflow or a dependency list.")
    for _, path in changes:
        if versions.stated(old_text(repo, path), path, config) != versions.stated(new_text(repo, path), path, config):
            raise Rejected("The fix changes the plugin's version number or Stable tag.")
    return [path for _, path in changes]


def is_forbidden(path):
    parts = [part.lower() for part in PurePosixPath(path).parts]
    return (any(part.startswith(".") for part in parts)
            or parts[-1] in FORBIDDEN_NAMES
            or bool(FORBIDDEN_DIRS.intersection(parts)))


def old_text(repo, path):
    try:
        return git(repo, "show", f"HEAD:{path}").decode("utf-8", "replace")
    except subprocess.CalledProcessError:
        return ""  # a new file


def new_text(repo, path):
    file = Path(repo, path)
    return file.read_text(encoding="utf-8", errors="replace") if file.is_file() else ""

"""Run the plugin's checks on the fixed code. Runs in a job with no secrets.

A failing check does not stop the pull request: the result is shown in it.
"""
import argparse
import json
import subprocess
from pathlib import Path

import config as config_file
import patch

MAX_OUTPUT = 3000


def run(name, command, repo):
    """`command` is a shell string from the plugin's config, or a list."""
    done = subprocess.run(command, shell=isinstance(command, str), cwd=repo, text=True, errors="replace",
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    status = {0: "passed", 127: "skipped"}.get(done.returncode, "failed")  # 127: command not found
    print(f"{status}: {name}\n{done.stdout}")
    return {"name": name, "status": status, "output": done.stdout[-MAX_OUTPUT:] if status == "failed" else ""}


def is_missing(command, repo):
    """True for a composer or npm script that the plugin doesn't define."""
    words = [word for word in command.split() if word not in ("run", "run-script")]
    manifest = {"composer": "composer.json", "npm": "package.json"}.get(words[0])
    if not manifest or words[1:2] in (["install"], ["ci"]):
        return False
    try:
        scripts = json.loads(Path(repo, manifest).read_text(encoding="utf-8")).get("scripts", {})
    except (OSError, ValueError):
        return True
    return len(words) < 2 or words[1] not in scripts


def run_checks(changed, commands, repo):
    results = [run(f"php -l {path}", ["php", "-l", f"./{path}"], repo)
               for path in changed if path.endswith(".php") and Path(repo, path).is_file()]
    wanted = [command for command in commands if not is_missing(command, repo)]
    if any(command.startswith("composer ") for command in wanted):
        install = "composer install --no-interaction --no-progress"
        results.append(run(install, install, repo))
    for command in commands:
        results.append(run(command, command, repo) if command in wanted
                       else {"name": command, "status": "skipped", "output": ""})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--repo", required=True, help="a clean git checkout of the plugin")
    parser.add_argument("--patch", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--lint-only", action="store_true",
                        help="only check PHP syntax: runs none of the changed code")
    args = parser.parse_args()

    config = config_file.load(args.config)  # before the patch is applied
    try:
        changed = patch.apply(args.repo, args.patch, config)
        results = run_checks(changed, [] if args.lint_only else config["fix"]["checks"], args.repo)
    except patch.Rejected as reason:
        print(f"Nothing to check: {reason}")  # fix_pr.py reports it on the issue
        results = []
    Path(args.out).write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

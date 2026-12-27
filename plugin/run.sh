#!/bin/bash
# Runs the shared scripts on your computer, from the root of a WordPress plugin's repo.
#   run.sh <script> [arguments]   e.g. run.sh detect --config .github/wp-plugin-agent.yml ...
#   run.sh clone <name>           fresh clone of origin in .wp-agent/<name>
#   run.sh diff                   what changed in .wp-agent/work, as .wp-agent/fix.patch
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
name=$1
shift

# Runs on every file tool call in every session, so let all but the fixer agent's pass at once.
if [ "$name ${1:-}" = "guard --fixer" ]; then
  call=$(cat)
  [[ "$call" == *wp-plugin-agent:fixer* ]] || exit 0
  "$0" guard --watch <<< "$call" || exit 2  # any failure blocks
  exit 0
fi

# PyYAML is the only dependency. Install it privately if this Python doesn't have it.
python=python3
if ! python3 -c 'import yaml' 2>/dev/null; then
  venv="${XDG_CACHE_HOME:-$HOME/.cache}/wp-plugin-agent/venv"
  python="$venv/bin/python"
  if ! "$python" -c 'import yaml' 2>/dev/null; then
    python3 -m venv "$venv" >&2
    "$python" -m pip install --quiet --disable-pip-version-check -r "$root/requirements.txt" >&2
  fi
fi
export PYTHONDONTWRITEBYTECODE=1

if [ "$name" != guard ]; then  # the hook runs on every edit, so keep it fast
  # Scratch folder. Its own .gitignore keeps it out of git.
  mkdir -p .wp-agent
  echo '*' > .wp-agent/.gitignore
  cp "$root/prompts/triage.md" .wp-agent/triage.md
  if command -v gh >/dev/null; then
    [ -n "${GITHUB_TOKEN:-}" ] || GITHUB_TOKEN=$(gh auth token 2>/dev/null || true)
    [ -n "${GITHUB_REPOSITORY:-}" ] || GITHUB_REPOSITORY=$(gh repo view --json nameWithOwner --jq .nameWithOwner 2>/dev/null || true)
    [ -n "${BASE_BRANCH:-}" ] || BASE_BRANCH=$(gh repo view --json defaultBranchRef --jq .defaultBranchRef.name 2>/dev/null || true)
    export GITHUB_TOKEN GITHUB_REPOSITORY BASE_BRANCH
  fi
  case "$name" in clone|diff|config|check) ;; *)
    if [ -z "${GITHUB_REPOSITORY:-}" ]; then
      echo "Can't tell which GitHub repo this is. Install the GitHub CLI and run: gh auth login" >&2
      exit 1
    fi ;;
  esac
fi

if [ "$name" = clone ]; then
  [[ "$1" =~ ^[a-z]+$ ]] || { echo "Clone name must be lowercase letters" >&2; exit 1; }
  rm -rf ".wp-agent/$1"
  exec git clone --quiet "$(git remote get-url origin)" ".wp-agent/$1"
fi
if [ "$name" = diff ]; then
  # Use a fresh clone's git folder. An agent wrote in .wp-agent/work, so don't trust the git settings there.
  "$0" clone base
  base=(git "--git-dir=.wp-agent/base/.git" "--work-tree=.wp-agent/work")
  "${base[@]}" add --all
  "${base[@]}" diff --cached --binary > .wp-agent/fix.patch
  "${base[@]}" diff --cached --stat
  exit
fi
[[ "$name" =~ ^[a-z_]+$ ]] || { echo "Unknown script: $name" >&2; exit 1; }
exec "$python" "$root/scripts/$name.py" "$@"

"""Claude Code hook for the `fix` and `watch` skills.

`fix`: block edits that patch.py would reject later.
`watch` (--watch): nobody is looking, and the issue may quote a stranger. So the fixer agent can
only read and change the scratch copy, and nothing else in the project can be edited.

Reads the tool call as JSON on stdin. Exit code 2 blocks it and shows the reason to Claude.
"""
import json
import os
import sys
from pathlib import Path

import config as config_file
import versions
from patch import is_forbidden

WORK_FOLDER = ".wp-agent"  # git-ignored scratch files of the skills
FIXER = "fixer"


def text_after(tool_input, before):
    """The file's text if this Edit or Write call goes ahead."""
    if "content" in tool_input:
        return tool_input["content"]
    count = -1 if tool_input.get("replace_all") else 1
    return before.replace(tool_input.get("old_string", ""), tool_input.get("new_string", ""), count)


def problem(call, root):
    """Why this call is not allowed, or None."""
    tool_input = call["tool_input"]
    path = Path(call.get("cwd") or root, tool_input.get("file_path") or tool_input["notebook_path"]).resolve()
    try:
        relative = path.relative_to(root)
    except ValueError:
        return None  # outside the plugin: the normal permission prompts apply
    if relative.parts[0] == WORK_FOLDER:
        return None
    if is_forbidden(relative.as_posix()):
        return f"{relative} is protected: a fix must not change dotfiles, workflows, vendor code or dependency lists."
    config = config_file.load(root / ".github" / "wp-plugin-agent.yml")
    before = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    after = text_after(tool_input, before)
    if versions.stated(before, relative.as_posix(), config) != versions.stated(after, relative.as_posix(), config):
        return "A fix must not change the plugin's version or Stable tag. The release step does that."
    return None


def watch_problem(call, root):
    tool, tool_input = call["tool_name"], call["tool_input"]
    folder = root / WORK_FOLDER
    copy, answer = folder / "work", folder / "answer.json"
    writes = tool in ("Edit", "Write", "NotebookEdit")
    if not writes and call.get("agent_type", "").split(":")[-1] != FIXER:
        return None
    given = tool_input.get("file_path") or tool_input.get("notebook_path") or tool_input.get("path") or "."
    path = Path(call.get("cwd") or root, given).resolve()
    if path == answer or (path == folder / "task.md" and not writes):
        return None
    pattern = tool_input.get("pattern", "") if tool == "Glob" else tool_input.get("glob", "")
    if path.is_relative_to(copy) and ".git" not in path.relative_to(copy).parts \
            and not pattern.startswith(("/", "~")) and ".." not in pattern:
        return None
    return f"While watching, only files in {copy} can be {'changed' if writes else 'read'} (pass that folder as the path)."


def main():
    try:
        check = watch_problem if "--watch" in sys.argv else problem
        reason = check(json.load(sys.stdin), Path(os.environ["CLAUDE_PROJECT_DIR"]).resolve())
    except Exception as error:  # when in doubt, block
        reason = f"The edit could not be checked: {error}"
    if reason:
        print(reason, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()

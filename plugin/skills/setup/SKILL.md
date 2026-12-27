---
name: setup
description: Set up the current WordPress plugin repo for wp-plugin-agent. Creates a short config and .claude/CLAUDE.md. Changes local files only.
disable-model-invocation: true
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/run.sh" config *)
---

Set up this WordPress plugin repo. Only change local files: don't commit, push, or change anything on GitHub. Never delete, rename or move an existing file, except the old config in step 2. If a file below already exists, keep what is in it, add only what is missing, and ask before changing a line that is already there.

1. **Look.** This must be a git repo with a GitHub remote. Find:
   - the main plugin file: a `.php` file in the root with a `Plugin Name:` header
   - the wordpress.org slug: usually the text domain or folder name. Ask if unsure.
   - the constant that holds the version, if there is one
   - the user's GitHub name: `gh api user --jq .login`
2. **Config.** If the repo has the old `.github/wp-agent.yml` and no `.github/wp-plugin-agent.yml`, ask to rename it, then run `git mv .github/wp-agent.yml .github/wp-plugin-agent.yml`. Otherwise create `.github/wp-plugin-agent.yml` from the first template. Leave out `version_constant` if there is none. Then, from the repo's root, run `"${CLAUDE_PLUGIN_ROOT}/run.sh" config .github/wp-plugin-agent.yml` on its own, and fix what it reports.
3. **Instructions.** Create `.claude/CLAUDE.md` from the second template. If there is a `CLAUDE.md` in the root, leave it there and tell the user.
4. **Keep it out of releases.** If there is a `.distignore`, make sure it lists `.git`, `.github` and `.claude`, in the style of its other lines. If there isn't, tell the user that these must not be copied to wordpress.org.
5. **Report**, briefly: what you created or changed, and that they should look at it and commit it. If git ignores `.claude`, say so. If `.github/workflows/wp-agent.yml` exists, say that it isn't needed to use this from Claude Code. Then list the commands: `/wp-plugin-agent:debug`, `fix`, `review` and `test`.

Config:

```yaml
plugin:
  slug: my-plugin
  main_file: my-plugin.php
  version_constant: MY_PLUGIN_VERSION
notify:
  assignee: github-username
```

Instructions:

```markdown
# Instructions for Claude

- Keep this file in the `.claude` folder, not in the root of the repo.
- Never delete the `.claude` folder.
- Never rename a file without asking me first.
- Keep every change minimal and easy to review.
- Never push to `main`, or to whichever branch is set as the repo's default branch.
- Always create a separate branch for each bug fix or feature: `fix/<issue>-<name>` or `feature/<issue>-<name>`.
```

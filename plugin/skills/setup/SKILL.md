---
name: setup
description: Set up the current WordPress plugin repo for wp-plugin-agent. Creates a short config and .claude/CLAUDE.md. Changes local files only.
disable-model-invocation: true
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/run.sh" config *)
---

Set up this WordPress plugin repo. Only change local files: don't commit, push, or change anything on GitHub. Never delete, rename or move an existing file, except the old config in step 2. If a file below already exists, keep what is in it, add only what is missing, and ask before changing a line that is already there.

1. **Look.** First run `"${CLAUDE_PLUGIN_ROOT}/run.sh" config --folder` on its own. If it reports a problem, this isn't a WordPress plugin: create nothing, say what it found and which folder to open instead, and go to step 8, without the table of commands. If it names more than one main plugin file, ask which one. This must also be a git repo with a GitHub remote: if not, say so and stop the same way. Then find:
   - the wordpress.org slug: usually the text domain or folder name. Ask if unsure.
   - the constant that holds the version, if there is one
   - the user's GitHub name: `gh api user --jq .login`
2. **Config.** If the repo has the old `.github/wp-agent.yml` and no `.github/wp-plugin-agent.yml`, ask to rename it, then run `git mv .github/wp-agent.yml .github/wp-plugin-agent.yml`. Otherwise create `.github/wp-plugin-agent.yml` from the first template. Leave out `version_constant` if there is none. Then, from the repo's root, run `"${CLAUDE_PLUGIN_ROOT}/run.sh" config .github/wp-plugin-agent.yml` on its own, and fix what it reports.
3. **Instructions.** Create `.claude/CLAUDE.md` from the second template. If there is a `CLAUDE.md` in the root, leave it there and tell the user.
4. **Keep it out of releases.** If there is a `.distignore`, make sure it lists `.git`, `.github` and `.claude`, in the style of its other lines. If there isn't, tell the user that these must not be copied to wordpress.org.
5. **Report**, briefly, what you created or changed.
6. **GitHub.** Always say whether anything has to be added to GitHub: no secrets, API keys or environment variables are needed, because everything runs in Claude Code with their own GitHub sign-in. If a workflow in `.github/workflows` publishes to wordpress.org, name it, say what starts it, and say that it still needs its own secrets, such as `SVN_USERNAME` and `SVN_PASSWORD`. Say if `gh secret list` shows that one is missing. Never ask for the value of a secret.
7. **Commands.** Under the heading "Commands", show the whole table below as it is. Say that `debug` to `pr` are for each issue, and `release`, `pr` and `deploy` for each version.
8. **Next steps.** Always end with a numbered list under the heading "Next steps", also when you stop early, with only what this user still has to do. If you stopped in step 1, that is only how to solve it, and then this command again. Otherwise, check each one first, and give the exact command or page:
   - `gh auth status` fails: sign in with `gh auth login`.
   - Files changed: review, commit and push them, through a pull request if the default branch is protected. If git ignores `.claude`, say so.
   - `.github/workflows/wp-agent.yml` exists: it isn't needed with Claude Code, so they can delete it, and then the `TRIAGE_API_KEY` secret if `gh secret list` shows it.
   - The current version has no git tag: tag its commit, so that the first changelog is right.
   - Last, the command to try: `/wp-plugin-agent:get-support`, which brings in wordpress.org support topics.

Commands:

| Command | What it does |
|---|---|
| `/wp-plugin-agent:setup` | Prepares this repo. You just ran it |
| `/wp-plugin-agent:get-support` | Copies new wordpress.org support topics to GitHub issues, after you choose |
| `/wp-plugin-agent:debug 12` | Checks if issue 12 is a real bug and proposes fixes, or plans a feature |
| `/wp-plugin-agent:fix 12` | Applies the fix, or builds the plan, on a new branch |
| `/wp-plugin-agent:review` | Reviews the change for simple, safe code |
| `/wp-plugin-agent:test` | Tests the change on your local site |
| `/wp-plugin-agent:pr` | Commits, pushes and opens a pull request, after you approve |
| `/wp-plugin-agent:release 1.3.0` | Prepares the version and changelog on a new branch |
| `/wp-plugin-agent:deploy 1.3.0` | Publishes the version to wordpress.org, after you approve |
| `/wp-plugin-agent:watch` | Checks every hour, and takes each issue from `debug` to `pr` by itself |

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

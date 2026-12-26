---
name: setup
description: Set up wp-plugin-agent in the current WordPress plugin repo. Creates the config, the workflow and the labels, and lists the secrets to add.
disable-model-invocation: true
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/run.sh" config *)
---

Set up wp-plugin-agent in this WordPress plugin repo.

Run each `run.sh` command from the repo's root, exactly as written and on its own, not chained with other commands.

If the user only wants to run this from Claude Code, skip step 3, step 6 and the secrets and Actions settings in step 7.

1. **Look.** Check that this is a git repo with a GitHub remote. Find the main plugin file (a `.php` file in the root with a `Plugin Name:` header), the wordpress.org slug (usually the folder or text domain; ask if unsure), and a constant that holds the version, if there is one. Get the user's GitHub name from `gh api user --jq .login`.
2. **Write the config.** Create `.github/wp-agent.yml` from the template below with those values. Leave out optional settings that don't apply. If either file in steps 2 and 3 already exists, show the differences and ask before changing it.
3. **Write the workflow.** Create `.github/workflows/wp-agent.yml` as an exact copy of the workflow template below.
4. **Check the config.** Run `"${CLAUDE_PLUGIN_ROOT}/run.sh" config .github/wp-agent.yml` and fix what it reports.
5. **Create the labels.** Run `"${CLAUDE_PLUGIN_ROOT}/run.sh" labels`.
6. **Check what a release would publish.** If wordpress.org deploy is on, look at `.distignore`. If it exists, it must list `/.git` and `/.github`. If it doesn't, tests and other development files need `export-ignore` in `.gitattributes`. Tell the user what is missing and offer to add it.
7. **Report.** Don't commit or push. Tell the user what you created and what is left for them:
   - Secrets, under Settings → Secrets and variables → Actions. Never ask for their values in this chat.
     - `TRIAGE_API_KEY`: a free key from Google AI Studio, or a key for the provider in the config. Google may use what is sent on the free tier to improve its products, so private code needs a paid provider.
     - `CLAUDE_CODE_OAUTH_TOKEN` (from `claude setup-token`) or `ANTHROPIC_API_KEY`: for the fix agent.
     - `SVN_USERNAME` and `SVN_PASSWORD`: only for wordpress.org deploy.
   - Settings → Actions → General: turn on "Allow GitHub Actions to create and approve pull requests".
   - Tag the current version (for example `v1.2.3`) if it has no tag, so the first changelog is right.

Config template:

```yaml
!`cat "${CLAUDE_PLUGIN_ROOT}/examples/wp-agent.yml"`
```

Workflow template:

```yaml
!`cat "${CLAUDE_PLUGIN_ROOT}/examples/caller-workflow.yml"`
```

---
name: release
description: Release a new version of this WordPress plugin. Shows the version bump and changelog first, and publishes only after you approve.
disable-model-invocation: true
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/run.sh" clone *), Bash("${CLAUDE_PLUGIN_ROOT}/run.sh" release --dry-run *)
---

Release this WordPress plugin. A release can't be undone cleanly, so nothing is pushed, tagged or deployed without a clear yes to that exact step.

Run each `run.sh` command from the repo's root, exactly as written and on its own, not chained with other commands.

1. **Preview.** Run `"${CLAUDE_PLUGIN_ROOT}/run.sh" clone release`, then `"${CLAUDE_PLUGIN_ROOT}/run.sh" release --dry-run --config .github/wp-plugin-agent.yml --repo .wp-agent/release`. The clone has only what is on GitHub, so unpushed work is not released. If it reports a problem, explain it and stop.
2. **Show** the user the new version, the changelog, the file changes and the workflows that a release from this computer also starts.
3. **Ask which way to release:**
   - **On GitHub, with deploy.** Only if `.github/workflows/wp-agent.yml` is on the default branch and has a `release` input. It bumps, tags, creates the GitHub release, comments on the linked issues and, if `wporg_deploy` is true, **publishes to every wordpress.org user**. Say that last part in plain words, and get a yes that covers it. Then run `gh workflow run wp-plugin-agent.yml -f release=true`, and give the link to the run.
   - **From here.** It pushes the version commit and tag to the default branch and creates the GitHub release. Name every workflow that the preview says this starts. If one looks like it publishes, or you can't rule it out, say in plain words that this **may publish to every wordpress.org user**, and get a yes that covers it. If none does, say that wordpress.org users don't get the update until the user deploys the tag. Either way, wp-agent's own workflow won't release the same version again. After a yes, run the command from step 1 without `--dry-run`. Then offer to run `"${CLAUDE_PLUGIN_ROOT}/run.sh" announce --version <version> --issues '<issues>'` with the values it printed, which comments on the linked issues and closes them.

Never run `svn`, never ask for the SVN password, and never treat a yes to the version bump as a yes to the wordpress.org deploy.

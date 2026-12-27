---
name: deploy
description: Publish a released version of this WordPress plugin to wordpress.org with SVN. Prepares the files from the release tag, shows what would change, and publishes only after you approve.
argument-hint: "[version, such as 1.3.0]"
disable-model-invocation: true
disallowed-tools: Edit, Write, NotebookEdit
---

Publish one released version of this plugin to wordpress.org with SVN.

Version (may be empty): $ARGUMENTS

## Rules

- Publishing reaches every user and can't be undone. Do it only after a clear yes to the list of files in step 3. A yes to anything else doesn't count.
- Never ask for the SVN password, and never read, print or pass one on. If the user types one, don't use it, and tell them to change it.
- Only use the `run.sh` commands below, from the repo's root, each on its own. Never run `svn` commands that change something yourself, and never change the prepared files by hand.
- Change no code, version, tag or GitHub release. If something is wrong, it needs a fix and a new version.

## 1. Check

1. Run `git fetch --tags origin`. Without a version, take the newest version tag, and say which one it is.
2. Look for a workflow in `.github/workflows` that publishes to wordpress.org by itself, for example with `10up/action-wordpress-plugin-deploy`. If there is one, say so and stop: creating the GitHub release already publishes. Go on only if the user says that it doesn't work or that they want to replace it.
3. **Build.** Use `release.build` from `.github/wp-plugin-agent.yml`. If it isn't set, find out whether the plugin needs a build: the files it loads aren't in git, or `composer.json` requires packages that aren't. Then suggest the commands, such as `npm ci`, `npm run build` or `composer install --no-dev`, and ask. Offer the line for the config so that you needn't ask next time, but don't edit it.

## 2. Prepare

Run `"${CLAUDE_PLUGIN_ROOT}/run.sh" deploy --version <version>`, with a `--build "<command>"` for each build command that isn't in the config. Allow it ten minutes. It publishes nothing. If it reports a problem, explain it and stop.

## 3. Show and ask

Show the user:

- the version, the address, and the number of files;
- every **removed** file, and the added and changed ones, grouped by folder if there are many;
- each `WARNING`, in plain words. For files that users don't need, suggest a line for `.distignore`. That needs a new version, or they can publish anyway.

Check that it fits: a small release that removes or changes many files, or a removed folder such as `vendor` or `build`, points to a missing build. Say so, and advise against publishing.

Then ask: "Publish <version> to every user on wordpress.org?" Say that it can't be undone.

## 4. Publish

Only after a clear yes, run `"${CLAUDE_PLUGIN_ROOT}/run.sh" deploy --version <version> --publish` once.

- **No saved login:** nothing was published. Give the user the command it prints, in its own code block, to run in their own terminal, not here. When they say that it is done, check with `svn ls https://plugins.svn.wordpress.org/<slug>/tags/`.
- **Another error:** show it and stop. Don't try again before you have checked with that command whether the version is there.
- **Published:** give the link `https://wordpress.org/plugins/<slug>/`. Say that it can take some minutes to show there, and that wordpress.org sends an email with a link to confirm the release if they turned on release confirmations.

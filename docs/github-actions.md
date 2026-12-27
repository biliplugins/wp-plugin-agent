# Run it in GitHub Actions (optional)

You don't need this page to use wp-plugin-agent from Claude Code: [start here](../README.md#where-to-start) instead.

This mode does the same work in GitHub Actions, on a schedule, without your computer. It needs a workflow file and secrets in your plugin's repo. It uses the same config file and labels as the Claude Code commands, and shares many of their scripts.

It also releases differently: it raises the version directly on your default branch and lists every merged pull request, without milestones or a release branch. Use either this or the `release` and `deploy` commands, not both.

```text
wordpress.org forum
   │  every 3 hours, skipping topics that already have an issue
   ▼
Triage (AI, read-only)
   ▼
GitHub issue ── not a bug:        closed right away
   │         ── feature request:  left open
   │         ── needs info:       left open
   │         ── genuine:          assigned to you, so GitHub notifies you
   ▼
GATE 1: you add the `agent:fix` label, or comment `/fix`
   ▼
Fix (AI, no shell) → your checks run → pull request
   ▼
GATE 2: you review, add the `release` label and merge
   ▼
Version bump, changelog, tag, GitHub release → wordpress.org → issue closed
```

## Setup

1. Copy [examples/wp-plugin-agent.yml](../examples/wp-plugin-agent.yml) to `.github/wp-plugin-agent.yml` and change the values under `plugin` and `notify`. Delete `version_constant` if your plugin doesn't have one.
2. Copy [examples/caller-workflow.yml](../examples/caller-workflow.yml) to `.github/workflows/wp-agent.yml`.
3. Add the [secrets](#secrets) under **Settings → Secrets and variables → Actions**.
4. Under **Settings → Actions → General**, turn on **Allow GitHub Actions to create and approve pull requests**.
5. If your current version has no tag, tag its commit, for example `v1.2.3`. The changelog lists what was merged since that tag.
6. If you deploy to wordpress.org, read [Before your first release](#before-your-first-release).
7. Commit both files to your default branch. To check the forum now, open **Actions → wp-agent → Run workflow** and leave the release box unticked.

The labels are created when the first issue is filed.

### Secrets

| Secret | Needed for | Where to get it |
|---|---|---|
| `TRIAGE_API_KEY` | Triage | [Google AI Studio](https://aistudio.google.com/apikey), or the provider in your config |
| `CLAUDE_CODE_OAUTH_TOKEN` | Fixes, with a Claude subscription | Run `claude setup-token`. It lasts one year. |
| `ANTHROPIC_API_KEY` | Fixes, instead of the token above | [Claude Console](https://platform.claude.com/) |
| `SVN_USERNAME`, `SVN_PASSWORD` | wordpress.org deploy | [Your wordpress.org profile](https://profiles.wordpress.org/me/profile/edit/group/3/?screen=svn-password). The username is case-sensitive. |

Add only the ones for the parts you use.

### Settings

[examples/wp-plugin-agent.yml](../examples/wp-plugin-agent.yml) shows every setting. Only `plugin.slug`, `plugin.main_file` and `notify.assignee` are required. The assignee must have access to the repo.

To triage with Claude, set `provider: anthropic` and a `model`, and put an Anthropic API key in `TRIAGE_API_KEY`. For OpenRouter or another OpenAI-compatible service, change `base_url` and `model`.

## Daily use

- **Ask for a change:** add `agent:fix` to an open issue, or comment `/fix`. It works for bugs and small features. Text after `/fix` is passed on as your note, for example `/fix only change the export code`. This works on any issue, not only ones from the forum.
- **Review the pull request:** its branch is named after the issue, such as `fix/12-crash-on-export` or `feature/15-mention-popup`, and merging it closes the issue. The agent can't run your plugin, so test it. The pull request shows the results of your checks, including failed ones. To run your other workflows on it, click **Approve workflows to run**.
- **Release:** add the `release` label before you merge. Without it, the merge waits for your next release.
- **Release by hand:** open **Actions → wp-agent → Run workflow** and tick the release box. Pull requests from forks always need this.
- **If a fix fails:** the issue gets the `agent:failed` label and a comment with the reason. Comment `/fix` to try again.
- **If only the deploy fails:** use **Re-run failed jobs**. The version is already tagged, so don't start a new release. If the log says "Authentication failed", update the SVN secrets first.

After a release, each linked issue gets a comment and is closed. If it came from the forum, the comment includes a draft reply for you to post. Nothing is ever posted to the forum for you.

## Before your first release

- **Choose what ships.** The deploy publishes the files in your tag. To leave some out, add a `.distignore`. It must list `/.git` and `/.github`:

  ```text
  /.distignore
  /.git
  /.github
  /.gitignore
  /.wordpress-org
  /tests
  ```

- **Your repo replaces SVN trunk.** Files that exist only in trunk are removed.
- **There is no build step.** `release.build` in the config is only for the `deploy` command. If your plugin needs compiled files, commit them, or set `wporg_deploy: false` and publish with [`deploy`](https://github.com/biliplugins/wp-plugin-agent/wiki/deploy).
- **Versions must agree.** The `Version:` header, `Stable tag:` and version constant must all state the same version, or the release stops before changing anything.
- **Protected branches:** the release pushes a commit and a tag to your default branch, so GitHub Actions must be allowed to bypass the protection.

## Costs

- **GitHub Actions:** free on public repos with standard runners. Private repos use your plan's included minutes. A longer `cron` interval uses fewer.
- **Triage:** one model call per new topic, with up to 60,000 characters of code. The [Gemini free tier](https://ai.google.dev/gemini-api/docs/pricing) covers the default model, within its rate limits. `max_topics_per_run` caps each run.
- **Fixes:** use your Claude subscription limits or API credit, and only run when you ask. `fix.max_turns` caps each one.

**About the Gemini free tier:** Google uses what you send, including your code excerpts, to improve its products. For private code, use a paid tier or another provider. Google's [terms](https://ai.google.dev/gemini-api/terms) also have special rules for the EEA, Switzerland and the UK, so check them if they apply to you.

## Security

Anyone can write in a support forum, so every topic is treated as hostile input.

| Job | Reads forum text | Runs plugin code | Can write to | Secrets |
|---|---|---|---|---|
| Detect | Yes | No | Nothing | None |
| Triage (AI) | Yes | No | Nothing | Triage key |
| Create issue | Yes | No | Issues | None |
| Authorize | Yes | No | Nothing | None |
| Fix (AI) | Yes | No | A throwaway copy | Claude credential |
| Check | Through the fix | Yes | Nothing | None |
| Open pull request | Through the fix | No | Code, issues, pull requests | None |
| Release | No | No | Code | None |
| Deploy | No | No | wordpress.org | SVN |
| Announce | Topic link only | No | Issues | None |

Every job also gets GitHub's own short-lived token, limited to what the table shows.

- **Triage has no tools.** The model gets one prompt and can only answer. The answer must match a strict JSON format. Anything else becomes `needs info`, never `genuine`.
- **Only people with write access can start a fix.** This is checked for both the label and the comment. The agent gets the issue text as it was at that moment, so later edits don't reach it.
- **The fix agent has no shell** and can only edit files. Its patch is rejected if it touches dotfiles (including `.github`), `vendor`, `node_modules`, dependency lists, `CLAUDE.md`, `AGENTS.md`, version numbers or `Stable tag`.
- **Every third-party action is pinned** to an exact commit.

See also [what this doesn't solve](../README.md#what-this-doesnt-solve).

## Add a step

Each step is a job in [agent.yml](../.github/workflows/agent.yml) that runs one script. Jobs pass JSON files to each other as artifacts. To add a step, put a job between two others and keep the file's format.

For example, to try to reproduce each bug in [WordPress Playground](https://wordpress.github.io/wordpress-playground/) between triage and the issue:

**1.** Add `scripts/reproduce.py`. It reads the triage results and writes them back with a note:

```python
"""Try each report in WordPress Playground and add the outcome to its reason."""
import json
import sys
from pathlib import Path


def try_it(topic):
    # Your part: run `npx @wp-playground/cli run-blueprint ...` with subprocess,
    # and return a short sentence about what happened.
    return "Not tried."


source, target = sys.argv[1:]
results = json.loads(Path(source).read_text(encoding="utf-8"))
for item in results:
    if not item["triage"]["security_sensitive"]:  # those stay without details
        item["triage"]["reason"] += " Playground: " + try_it(item["topic"])
Path(target).parent.mkdir(exist_ok=True)
Path(target).write_text(json.dumps(results), encoding="utf-8")
```

**2.** Add the job after `triage` in `agent.yml`. It runs plugin code, so it gets no secrets and no write access:

```yaml
  reproduce:
    needs: triage
    runs-on: ubuntu-latest
    timeout-minutes: 15
    permissions:
      contents: read
    steps:
      - *plugin
      - *agent
      - *python
      - uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2
        with:
          name: results
      - run: python agent/scripts/reproduce.py results.json reproduced/results.json
      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
        with:
          name: reproduced
          path: reproduced/results.json
          retention-days: 1
```

**3.** In the `issue` job, change `needs: triage` to `needs: reproduce`, and the artifact name from `results` to `reproduced`.

To read reports from somewhere other than the wordpress.org forum, add a file to `scripts/sources/`. [Its `__init__.py`](../scripts/sources/__init__.py) explains the one function it needs.

To use your changes, fork this repo and point `uses:` in your plugin's workflow at the fork.

## Good to know

- GitHub turns off scheduled workflows in public repos after 60 days without activity. You can turn them back on in the Actions tab.
- If the triage model is busy or slow, the run tries up to four times. If it still fails, no issue is filed and the next run tries again.

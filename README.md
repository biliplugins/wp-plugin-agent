# wp-plugin-agent

A Claude Code plugin that helps you maintain your WordPress plugins. It takes a report from the wordpress.org forum or GitHub all the way to a new version on wordpress.org: it checks whether a bug is real, writes a small fix, reviews and tests it, opens the pull request, prepares the release and publishes it. You approve each step.

It runs in Claude Code on your computer. You don't need GitHub Actions, API keys or a server.

## Where to start

**1. Check that you have:**

- Claude Code 2.1.295 or later
- Python 3
- the [GitHub CLI](https://cli.github.com/), signed in with `gh auth login`
- your WordPress plugin in a GitHub repo, cloned to your computer
- for `debug`, `fix` and `test`: a local WordPress site that runs that code, for example in [Local](https://localwp.com/), and [WP-CLI](https://wp-cli.org/)
- only to publish with SVN from your computer: `svn` and `rsync`. On a Mac, install SVN with `brew install svn`.

**2. Install the agent.** You do this once:

```bash
claude plugin marketplace add biliplugins/wp-plugin-agent
```

```bash
claude plugin install wp-plugin-agent@biliplugins
```

**3. Open Claude Code in your WordPress plugin's folder:**

```bash
cd path/to/your-plugin && claude
```

**4. Run the setup command** in Claude Code. You do this once for each plugin:

```text
/wp-plugin-agent:setup
```

It first checks that the folder is a WordPress plugin. If not, it stops and says which folder to open. It only changes files on your computer:

| File | What it's for |
|---|---|
| `.github/wp-plugin-agent.yml` | Your plugin's slug, main file, version constant and GitHub username |
| `.claude/CLAUDE.md` | Rules that Claude follows in this repo, such as never renaming a file without asking |
| `.distignore`, if you have one | Keeps `.git`, `.github` and `.claude` out of your wordpress.org release |

If a file already exists, setup keeps what is in it and adds only what is missing.

**5. Follow the "Next steps"** that setup shows at the end, below a list of all the commands. Usually, you only review the files and commit them. There is nothing to add to GitHub: no secrets, API keys or environment variables.

**6. Bring in your support topics.** It shows you the list and asks before it creates anything:

```text
/wp-plugin-agent:get-support
```

**7. Debug one of them.** It shows the issues that nobody has checked yet, and you pick one:

```text
/wp-plugin-agent:debug
```

## From a report to a release

Run the commands in this order, in your plugin's folder:

| Step | Command | What you do |
|---|---|---|
| 1 | `/wp-plugin-agent:get-support` | Choose which support topics become issues |
| 2 | `/wp-plugin-agent:debug 12` | Read the verdict and the proposed fixes, or the plan for a feature |
| 3 | `/wp-plugin-agent:fix 12` | Look at the change |
| 4 | `/wp-plugin-agent:review` | Say which findings to fix, if any |
| 5 | `/wp-plugin-agent:test` | Try the listed steps by hand |
| 6 | `/wp-plugin-agent:pr` | Approve it, add the pull request to the milestone of the next version, and merge it |
| 7 | `/wp-plugin-agent:release 1.3.0` | Run `/clear` first. Approve the changelog |
| 8 | `/wp-plugin-agent:pr` | Approve it, and merge the release's pull request |
| 9 | `/wp-plugin-agent:deploy 1.3.0` | Approve the GitHub release, which starts your deploy workflow. If that fails or you have none, approve the files to publish with SVN |

Do steps 2 to 6 for each issue, and steps 7 to 9 once for each version. For an issue that somebody opened on GitHub, start with step 2.

## Commands

Each command has a page in the [wiki](https://github.com/biliplugins/wp-plugin-agent/wiki), with examples and details.

| Command | What it does |
|---|---|
| [`/wp-plugin-agent:setup`](https://github.com/biliplugins/wp-plugin-agent/wiki/setup) | Prepares a plugin's repo, as described above |
| [`/wp-plugin-agent:get-support`](https://github.com/biliplugins/wp-plugin-agent/wiki/get-support) | Copies new wordpress.org support topics to GitHub issues, after you choose which ones |
| [`/wp-plugin-agent:debug`](https://github.com/biliplugins/wp-plugin-agent/wiki/debug) | Checks if a problem is a real bug, finds the cause and proposes three fixes. For a feature request, it writes a plan |
| [`/wp-plugin-agent:fix`](https://github.com/biliplugins/wp-plugin-agent/wiki/fix) | Applies the Best fix from `debug`, or builds the plan on the issue, on a new branch |
| [`/wp-plugin-agent:review`](https://github.com/biliplugins/wp-plugin-agent/wiki/review) | Reviews what a branch or pull request changed, with a pass or fail for eight checks |
| [`/wp-plugin-agent:test`](https://github.com/biliplugins/wp-plugin-agent/wiki/test) | Tests a branch on your local site, with a pass or fail for twelve checks |
| [`/wp-plugin-agent:pr`](https://github.com/biliplugins/wp-plugin-agent/wiki/pr) | Commits the change, pushes the branch and opens a pull request, after you approve |
| [`/wp-plugin-agent:release`](https://github.com/biliplugins/wp-plugin-agent/wiki/release) | Prepares the next version and its changelog on a new branch |
| [`/wp-plugin-agent:deploy`](https://github.com/biliplugins/wp-plugin-agent/wiki/deploy) | Creates the GitHub release, which starts your deploy workflow. If that fails or you have none, it publishes with SVN |
| [`/wp-plugin-agent:watch`](https://github.com/biliplugins/wp-plugin-agent/wiki/watch) | Checks the forum and GitHub every hour, and takes every issue from `debug` to `pr` by itself |

- **Each one ends with your next step,** and the command to run for it.
- **They ask first.** Each one asks before it changes anything on GitHub or wordpress.org, except that `watch` labels and comments on issues and opens pull requests by itself. None asks for a password.
- **Branches** are named after the issue, such as `fix/12-crash-on-export` or `feature/15-mention-popup`, or after the version, such as `release/1.3.0`.
- **`watch` runs steps 1 to 6** and still asks which support topics to work on. `release` and `deploy` are always yours to start.
- **Run `/clear` before `release`** if you used `debug`, `fix`, `test` or `watch` in the same session. They block changes to version numbers, workflows and dependencies until then.

## Settings

Setup writes the required settings to `.github/wp-plugin-agent.yml`. You can add these:

| Setting | Default | What it does |
|---|---|---|
| `triage.max_topic_age_days` | `7` | How many days back `get-support` looks |
| `fix.checks` | none | Commands that `fix` and `test` run on the change, such as `["composer phpcs"]` |
| `release.build` | none | Commands that `deploy` runs before it publishes with SVN, such as `["npm ci", "npm run build"]` |
| `release.bump` | `patch` | The version that `release` suggests without a milestone: `patch`, `minor` or `major` |

## Update

```bash
claude plugin marketplace update biliplugins && claude plugin update wp-plugin-agent@biliplugins
```

Then open a new Claude Code session.

## Good to know

- The commands use your Claude plan's usage limits.
- The agent keeps its notes in a `.wp-agent` folder in your repo: your local site, the proposed fixes and the test results. Git ignores it, and you can delete it.
- If PyYAML is missing, the first run installs it in a private folder under `~/.cache`.
- It uses a bash script and symlinks, and hasn't been tested on Windows.
- You can also run it on a schedule [in GitHub Actions](docs/github-actions.md). That is optional.

## Security

Anyone can write in a support forum or open an issue in a public repo, so their text is treated as hostile input.

- **The agent that reads issues** for `debug` can only read files. It has no shell and can't edit.
- **`watch` works only on issues by people with write access** and on the reports from others that you chose.
- **A hook blocks `debug`, `fix`, `test` and `watch`** from editing dotfiles (including `.github`), `vendor`, `node_modules`, dependency lists, `CLAUDE.md`, `AGENTS.md`, version numbers and `Stable tag`.
- **`release` never commits, tags or publishes.** `deploy` asks before it creates the GitHub release, and again before it publishes with SVN. With SVN, it publishes only the files it showed you.
- **No command asks for a password or key.** SVN and the GitHub CLI use the logins saved on your computer.

### What this doesn't solve

- **A hostile report can still mislead the model** into a wrong verdict or a bad fix. Read the issue before you approve it, and review every line of the pull request.
- **Security reports need care.** `get-support` doesn't recognize them, so read the titles before you approve the list. A fix from this tool is a public pull request, visible before users can update. For a serious problem, use a [private security advisory](https://docs.github.com/en/code-security/security-advisories) instead.
- **`watch` runs new code on your local site before you have seen it.** Read a report before you choose it, use a site without real data, and review every line of the pull request.
- **`debug`, `fix`, `test` and `watch` have a shell,** and the hook only sees their edit tools, so check what they ask to run. They run your plugin's code on your local site.
- **`deploy` runs your build commands** on your computer if it publishes with SVN, which also run code from your npm or Composer packages. `pr` shows you every file before it commits, and warns about protected ones.
- **A published version can't be taken back.** If a workflow publishes your plugin, your yes to the GitHub release is the last one.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

```bash
.venv/bin/python -m unittest discover tests
```

The tests need git and PHP, but no keys and no network. The tests for `deploy` also need `svn` and `rsync`, and are skipped without them. The top of each file in `scripts` shows how to run it.

To try your copy without installing it, run this in a WordPress plugin's folder:

```bash
claude --plugin-dir path/to/wp-plugin-agent/plugin
```

People who installed the Claude Code plugin only get your changes when `version` in [plugin.json](plugin/.claude-plugin/plugin.json) changes.

## License

[MIT](LICENSE)

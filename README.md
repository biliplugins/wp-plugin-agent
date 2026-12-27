# wp-plugin-agent

A Claude Code plugin that helps you maintain your WordPress plugins. It turns wordpress.org support topics into GitHub issues, checks whether a bug is real, writes small fixes that are easy to review, and releases new versions.

It runs in Claude Code on your computer. You don't need GitHub Actions, API keys or a server.

## Where to start

**1. Check that you have:**

- Claude Code 2.1.295 or later
- Python 3
- the [GitHub CLI](https://cli.github.com/), signed in with `gh auth login`
- your WordPress plugin in a GitHub repo, cloned to your computer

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

It only changes files on your computer:

| File | What it's for |
|---|---|
| `.github/wp-plugin-agent.yml` | Your plugin's slug, main file, version constant and GitHub username |
| `.claude/CLAUDE.md` | Rules that Claude follows in this repo, such as never renaming a file without asking |
| `.distignore`, if you have one | Keeps `.git`, `.github` and `.claude` out of your wordpress.org release |

If a file already exists, setup keeps what is in it and adds only what is missing.

**5. Follow the "Next steps"** that setup shows at the end. Usually, you only review the files and commit them. There is nothing to add to GitHub: no secrets, API keys or environment variables.

**6. Try your first command,** with the number of an open issue, or a problem in your own words. It changes no code until you pick a fix:

```text
/wp-plugin-agent:debug 12
```

## Commands

| Command | What it does |
|---|---|
| `/wp-plugin-agent:setup` | Prepares a plugin's repo, as described above |
| `/wp-plugin-agent:triage` | Checks new wordpress.org support topics against your code, and creates GitHub issues after you approve |
| `/wp-plugin-agent:debug 12` | Checks if issue 12 is a real bug on your local site, finds the cause, and applies the fix you pick on a new branch. [More](#debug-a-problem) |
| `/wp-plugin-agent:fix 12` | Resolves issue 12 with the smallest change, shows you the diff, and opens a pull request after you approve |
| `/wp-plugin-agent:review` | Checks that your current change is minimal and easy to review. Add a number to check a pull request |
| `/wp-plugin-agent:test` | Runs the checks your plugin already has, and lists what to test by hand |
| `/wp-plugin-agent:watch` | Turns each new issue into a pull request [by itself](#work-on-new-issues-automatically) |
| `/wp-plugin-agent:release` | Shows the next version and changelog, and releases after you approve |

Each one asks before it changes anything on GitHub, except that `watch` opens pull requests. None of them runs SVN or asks for its password.

A typical order is `triage` → `debug` → `fix` → `review` → `test` → merge the pull request → `release`.

- **Branches** are named after the issue, such as `fix/12-crash-on-export` or `feature/15-mention-popup`. Merging the pull request closes the issue.
- **Support topics** are skipped if any issue, open or closed, contains their link. To triage one again, delete that issue. Topics older than 7 days are ignored, so old ones don't flood you on the first run.
- **While you use `fix` or `debug`,** a hook blocks edits to workflows, dependencies and version numbers. It stays on until you run `/clear` or `/resume`, or exit.

### Debug a problem

```text
/wp-plugin-agent:debug 12
/wp-plugin-agent:debug The export page crashes when a form has no entries
```

It needs a local WordPress site that runs the code in your repo, for example one in [Local](https://localwp.com/) with the plugin's folder linked to the repo. The first time, it lists your local sites and asks which one to use. It remembers your answer in `.wp-agent/site.md`: to change it, name another site or delete that file. You can also go on without a site. It then reads the code and runs single functions with stand-ins.

1. It reproduces the problem with its own test data, and deletes that data afterwards. It never tests on a live site.
2. It tells you if it is a genuine bug, the cause, and the steps to see it yourself. It covers only the problem you reported, not other things it notices.
3. It proposes three fixes: good, better and best, and recommends one.
4. You pick one, or none. It applies the fix on a new branch and runs the test again. It never commits or pushes.

To get a pull request in one step instead, use `/wp-plugin-agent:fix 12`.

### Work on new issues automatically

Open a separate Claude Code session in your plugin's folder, press **Shift+Tab** until it shows [auto mode](https://code.claude.com/docs/en/permission-modes), and run `/wp-plugin-agent:watch`. In other modes it stops at a permission prompt for each step. It checks for new issues when it starts and then every hour, without using Claude while it waits. For each one it writes the change in a scratch copy, creates a branch and opens a pull request that closes the issue when you merge it. It never merges or releases, and your own files aren't touched.

- **Which issues:** those opened by someone with write access, including the ones you file with `triage`. Anyone can open an issue in a public repo, so an issue from a stranger waits for you to run `fix` on it.
- **Never picked up:** possible security reports, `needs info`, and issues labeled `agent:pr` or `agent:failed`. Remove that label to try an issue again.
- **When it can't do it:** it comments on the issue with the reason, for example that a feature needs a decision from you.
- **Checks:** it only checks PHP syntax. Your other checks would run code that nobody has reviewed on your computer.
- **How long:** until you close the session or ask it to stop. Your computer must be awake.

## Releases and wordpress.org

`release` updates the version and changelog, tags it and creates the GitHub release. It doesn't publish to wordpress.org itself: you deploy the new version with SVN.

**If your repo has its own workflow that publishes to wordpress.org on a new release or tag, `release` starts it too.** The preview lists such workflows, so you know before you approve.

- **Versions must agree.** The `Version:` header, `Stable tag:` and version constant must all state the same version, or the release stops before changing anything.
- **Tag your current version** before the first release if it has no tag, for example `v1.2.3`. The changelog lists what was merged since that tag.
- **Leave development files out.** Don't copy `.git`, `.github`, `.claude` or `.wp-agent` to SVN.

## Settings

Setup writes the required settings to `.github/wp-plugin-agent.yml`. You can add these:

| Setting | Default | What it does |
|---|---|---|
| `triage.max_topics_per_run` | `5` | The most topics that `triage` checks at once |
| `triage.max_topic_age_days` | `7` | Ignores older topics |
| `triage.min_confidence` | `0.7` | Below this, a "genuine" verdict becomes "needs info" |
| `fix.checks` | none | Commands that `fix` runs on the change, such as `["composer phpcs"]` |
| `release.bump` | `patch` | Which part of the version goes up: `patch`, `minor` or `major` |

## Update

```bash
claude plugin marketplace update biliplugins && claude plugin update wp-plugin-agent@biliplugins
```

Then open a new Claude Code session.

## Good to know

- The commands use your Claude plan's usage limits.
- The agent keeps temporary files in a `.wp-agent` folder in your repo. Git ignores it.
- If PyYAML is missing, the first run installs it in a private folder under `~/.cache`.
- It uses a bash script and symlinks, and hasn't been tested on Windows.
- You can also run it on a schedule [in GitHub Actions](docs/github-actions.md). That is optional.

## Security

Anyone can write in a support forum or open an issue in a public repo, so their text is treated as hostile input.

- **The agents that read reports** for `triage` and `debug` can only read files. They have no shell and can't edit.
- **For `watch`,** the agent has no shell, and a hook limits it to a scratch copy.
- **Before a pull request is opened,** the change is rejected if it touches dotfiles (including `.github`), `vendor`, `node_modules`, dependency lists, `CLAUDE.md`, `AGENTS.md`, version numbers or `Stable tag`.

### What this doesn't solve

- **A hostile report can still mislead the model** into a wrong verdict or a bad fix. Read the issue before you approve it, and review every line of the pull request.
- **Security reports need care.** When triage flags one, the issue has a neutral title and no analysis. Unless the verdict is genuine, it isn't assigned to you, so look for "Possible security report" in open issues. A fix from this tool is a public pull request, visible before users can update. For a serious problem, use a [private security advisory](https://docs.github.com/en/code-security/security-advisories) instead.
- **`watch` starts without asking you.** Your review of the pull request is then the only check on the code.
- **`fix` and `debug` have a shell,** and the hook only sees its edit tools, so check what they ask to run. The rules are checked again before the pull request is opened.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

```bash
.venv/bin/python -m unittest discover tests
```

The tests need git and PHP, but no keys and no network. You can also run most scripts with `--dry-run`. The top of each file shows how.

To try your copy without installing it, run this in a WordPress plugin's folder:

```bash
claude --plugin-dir path/to/wp-plugin-agent/plugin
```

People who installed the Claude Code plugin only get your changes when `version` in [plugin.json](plugin/.claude-plugin/plugin.json) changes.

## License

[MIT](LICENSE)

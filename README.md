# wp-plugin-agent

A Claude Code plugin that helps you maintain your WordPress plugins. It copies wordpress.org support topics to GitHub issues, checks whether a bug is real, writes small fixes that are easy to review, and prepares new releases.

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

**6. Bring in your support topics.** It shows you the list and asks before it creates anything:

```text
/wp-plugin-agent:get-support
```

**7. Debug one of them.** It shows the issues that nobody has checked yet, and you pick one:

```text
/wp-plugin-agent:debug
```

## Commands

| Command | What it does |
|---|---|
| `/wp-plugin-agent:setup` | Prepares a plugin's repo, as described above |
| `/wp-plugin-agent:get-support` | Copies new wordpress.org support topics to GitHub issues, after you approve the list |
| `/wp-plugin-agent:debug 12` | Checks if issue 12 is a real bug on your local site, finds the cause, and proposes three fixes. For a feature request, it writes a plan. [More](#debug-a-problem) |
| `/wp-plugin-agent:fix 12` | Applies the Best fix from `debug`, or builds the plan on the issue, on a new branch. [More](#fix-an-issue) |
| `/wp-plugin-agent:review` | Reviews what your current branch changed, with a pass or fail for eight checks. Add a branch or a pull request number to review that instead. [More](#review-a-change) |
| `/wp-plugin-agent:test` | Tests your current branch on your local site, with a pass or fail for twelve checks. [More](#test-a-change) |
| `/wp-plugin-agent:pr` | Commits the change, pushes the branch and opens a pull request linked to the issue, after you approve |
| `/wp-plugin-agent:watch` | Turns each new issue into a pull request [by itself](#work-on-new-issues-automatically) |
| `/wp-plugin-agent:release` | Prepares the next version and its changelog. You merge and publish it. [More](#prepare-a-release) |
| `/wp-plugin-agent:deploy 1.3.0` | Publishes a release to wordpress.org with SVN, after you approve the list of files. [More](#publish-on-wordpressorg) |

Each one asks before it changes anything on GitHub, except that `watch` opens pull requests. Only `deploy` publishes to wordpress.org, and none asks for your SVN password.

The order is `get-support` → `debug` → `fix` → `review` → `test` → `pr`. After you merge the pull request, `release` comes next, with a pull request of its own. `deploy` comes last, if nothing else publishes your plugin.

- **Branches** are named after the issue, such as `fix/12-crash-on-export` or `feature/15-mention-popup`. A release has one named after its version, such as `release/1.3.0`. Merging the pull request closes the issue.
- **While you use `debug`, `fix` or `test`,** a hook blocks edits to workflows, dependencies and version numbers. It stays on until you run `/clear` or `/resume`, or exit.

### Get support topics

```text
/wp-plugin-agent:get-support
/wp-plugin-agent:get-support 30
```

It lists the topics of the last 7 days, or of the number of days you give. wordpress.org only offers the most recent ones. You choose all, some or none. Each one becomes a GitHub issue with a link to the topic and the label `needs-triage`, which means that nobody has checked it yet.

- **It only copies.** `debug` decides whether it is a bug.
- **Topics are skipped** if any issue, open or closed, contains their link. To copy one again, delete that issue.
- **Everyone who can see your repo sees the issues.** Leave out a topic that looks like a security report.
- Nothing is ever posted on wordpress.org.

### Debug a problem

```text
/wp-plugin-agent:debug
/wp-plugin-agent:debug 12
/wp-plugin-agent:debug The export page crashes when a form has no entries
```

Without a number or a problem, it lists the open issues that nobody has checked yet: your support topics, and issues that people created on GitHub. It also tells you if an issue already has an open pull request.

It needs a local WordPress site that runs the code in your repo, for example one in [Local](https://localwp.com/) with the plugin's folder linked to the repo. The first time, it lists your local sites and asks which one to use. It remembers your answer in `.wp-agent/site.md`: to change it, name another site or delete that file. You can also go on without a site. It then reads the code and runs single functions with stand-ins.

1. It reproduces the problem with its own test data, and deletes that data afterwards. It never tests on a live site.
2. It tells you if it is a genuine bug, the cause, and the steps to see it yourself. It covers only the problem you reported, not other things it notices.
3. It proposes three fixes: good, better and best, and recommends one.
4. It saves the fixes on your computer for the `fix` command. It never changes your plugin's code.

For an issue, it also offers to replace `needs-triage` with the verdict: `triage:genuine`, `triage:feature-request`, `triage:needs-info` or `triage:not-a-bug`. It can close the ones that aren't a bug. It asks first.

If the issue is a feature request, there is nothing to reproduce. Instead, it writes a short plan: the goal, the files to change, how to test it, and the questions only you can answer. After you approve the plan, it adds it to the issue as a comment. The `fix` command builds it.

### Fix an issue

```text
/wp-plugin-agent:fix 12
/wp-plugin-agent:fix 12 good
```

Run `debug` on the issue first. `fix` doesn't investigate again:

- **A bug:** it applies the Best fix that `debug` found, or the one you name. Without a number, it uses the last problem you described to `debug` in your own words.
- **A feature:** it builds the plan posted on the issue. It only uses a plan by someone with write access to the repo, and their later comments, so you can change the plan or answer its questions there.

It makes the change on a new branch, checks it, and shows it to you. Nothing is committed until you run `pr`.

### Review a change

```text
/wp-plugin-agent:review
/wp-plugin-agent:review fix/12-crash-on-export
/wp-plugin-agent:review 34
```

It compares the branch, or pull request 34, with your default branch and only judges the lines that changed. The main goal is minimal, simple code. It checks:

1. Logic, database use and security
2. Minimal code
3. Repeated code
4. Unused code
5. WordPress and plugin functions it could use instead
6. Organisation
7. Hooks: useful, and not too many
8. Whether other plugins can extend it

Each finding is ranked: must fix, should fix, or nice to have. A table at the end shows which checks passed and why the others failed. It changes nothing: tell it which findings to fix, then review again.

### Test a change

```text
/wp-plugin-agent:test
/wp-plugin-agent:test fix/12-crash-on-export
```

It runs your plugin with and without the change on the same local site as `debug`, and compares the two. So a problem that was there before doesn't count against your branch. It checks:

1. Fatal errors
2. PHP warnings and notices
3. PHP versions, from your plugin's `Requires PHP` to the newest one on your computer
4. XSS
5. Slow database queries
6. CPU time
7. Memory
8. Code that can block a small, busy server
9. Existing features that use the changed code
10. The fix or feature itself: for a bug, the test must fail before the change and pass after it
11. Repeated queries and remote calls
12. Endless loops

You get the problems with file and line, steps to try by hand, and a table that shows which checks passed and why the others failed. It changes no plugin code.

While it measures, it adds a second copy of your plugin and a small file in `mu-plugins` to the site, and removes both at the end. It creates its own test data and deletes it.

### Prepare a release

```text
/wp-plugin-agent:release
/wp-plugin-agent:release 1.3.0
```

1. **It starts from your default branch,** as it is on GitHub, whichever branch you are on. It stops if you have uncommitted changes, or commits that aren't pushed.
2. **It finds what is new.** It looks for the milestone of the next version, such as `v1.3.0` or `1.3.0`, and takes the pull requests merged with it. If there are none, it takes all pull requests merged since your last release.
3. **It checks the version.** Without one, it suggests the next open milestone. It refuses a version that isn't higher than the current one, and asks if you skip one.
4. **It writes the changelog** in the style of your older entries, and leaves out what users don't notice. You approve or change it. It also asks about "Tested up to".
5. **It creates a branch** named after the version, such as `release/1.3.0`.
6. **It updates the files:** the version in the main file, the constant and `Stable tag:`, and the changelog in `readme.txt`. If `README.md` repeats any of these, it is updated too. Then it shows the diff.

It never commits, tags or publishes. Run `/wp-plugin-agent:pr` to open a pull request for that branch, and merge it. `release` also gives you the command to create the GitHub release after that, and tells you what to do for wordpress.org.

- **If your repo has its own workflow that publishes to wordpress.org on a new release or tag, creating the GitHub release publishes your plugin.** `release` warns you about such workflows. Otherwise, use `deploy`.
- **Tag your current version** if it has no tag, for example `v1.2.3`. Without it, `release` can't tell what was merged since then.
- **Pull requests outside the milestone** are part of the release too if they are merged. It lists them, so that you can add them to the changelog.
- **If a hook blocks the version change,** run `/clear` first. It is still on from `debug`, `fix` or `test`.

### Publish on wordpress.org

```text
/wp-plugin-agent:deploy 1.3.0
```

Use this if you publish with SVN from your computer. You don't need it if a workflow in your repo already publishes your releases. Run it after you created the GitHub release.

1. It takes the code of that version's tag, not your working files, and runs your build commands on it.
2. It leaves out what your `.distignore` lists, and always `.git`, `.github`, `.claude`, `.wp-agent` and `node_modules`. If you have a `.wordpress-org` folder, it updates your plugin page's images from it.
3. It shows which files would be added, changed and removed on wordpress.org.
4. Only after your yes, it updates `trunk` and creates `tags/1.3.0` in one step. **Every user gets the update, and it can't be undone.**

It refuses a version that is already published, or that differs from the version in the plugin's files.

**Your password:** it uses the login that SVN has saved on your computer. If there is none, it gives you one command to run in your own terminal, where SVN asks for the password. The agent never sees it. You can set that password in your wordpress.org profile, under **Account & Security**.

### Work on new issues automatically

Open a separate Claude Code session in your plugin's folder, press **Shift+Tab** until it shows [auto mode](https://code.claude.com/docs/en/permission-modes), and run `/wp-plugin-agent:watch`. In other modes it stops at a permission prompt for each step. It checks for new issues when it starts and then every hour, without using Claude while it waits. For each one it writes the change in a scratch copy, creates a branch and opens a pull request that closes the issue when you merge it. It never merges or releases, and your own files aren't touched.

- **Which issues:** those opened by someone with write access, including your support topics once `debug` has given them a verdict. Anyone can open an issue in a public repo, so an issue from a stranger waits for you to run `debug` and `fix` on it.
- **Never picked up:** possible security reports, `needs-triage`, `triage:needs-info`, `triage:not-a-bug`, and issues labeled `agent:pr` or `agent:failed`. Remove that label to try an issue again.
- **When it can't do it:** it comments on the issue with the reason, for example that a feature needs a decision from you.
- **Checks:** it only checks PHP syntax. Your other checks would run code that nobody has reviewed on your computer.
- **How long:** until you close the session or ask it to stop. Your computer must be awake.

## Settings

Setup writes the required settings to `.github/wp-plugin-agent.yml`. You can add these:

| Setting | Default | What it does |
|---|---|---|
| `triage.max_topic_age_days` | `7` | How many days back `get-support` looks |
| `fix.checks` | none | Commands that `fix` runs on the change, such as `["composer phpcs"]` |
| `release.build` | none | Commands that `deploy` runs before it publishes, such as `["npm ci", "npm run build"]` |
| `release.bump` | `patch` | The version that `release` suggests without a milestone: `patch`, `minor` or `major` |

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

- **The agent that reads issues** for `debug` can only read files. It has no shell and can't edit.
- **For `watch`,** the agent has no shell, and a hook limits it to a scratch copy.
- **Before `watch` opens a pull request,** the change is rejected if it touches dotfiles (including `.github`), `vendor`, `node_modules`, dependency lists, `CLAUDE.md`, `AGENTS.md`, version numbers or `Stable tag`.

### What this doesn't solve

- **A hostile report can still mislead the model** into a wrong verdict or a bad fix. Read the issue before you approve it, and review every line of the pull request.
- **Security reports need care.** `get-support` doesn't recognize them, so read the titles before you approve the list. A fix from this tool is a public pull request, visible before users can update. For a serious problem, use a [private security advisory](https://docs.github.com/en/code-security/security-advisories) instead.
- **`watch` starts without asking you.** Your review of the pull request is then the only check on the code.
- **`fix` and `debug` have a shell,** and the hook only sees its edit tools, so check what they ask to run. `pr` shows you every file before it commits, and warns about protected ones.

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

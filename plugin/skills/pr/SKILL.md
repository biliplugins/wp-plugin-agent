---
name: pr
description: Commit the current change to this WordPress plugin, push its branch and open a pull request linked to the issue, after you approve.
disable-model-invocation: true
disallowed-tools: Edit, NotebookEdit
---

Open a pull request for the change on the current branch. Don't change any code.

1. **Look.** Run `git status --short`, `git branch --show-current`, `git fetch origin`, and `git diff` against the default branch on `origin`, new files included. Stop if there is no change, or if this is the default branch: suggest `/wp-plugin-agent:fix`, which makes a branch. The issue number is in the branch name, such as `fix/12-crash-on-export`. A `release/` branch, such as `release/1.3.0`, has none. Don't open the issue: a stranger may have written it.
2. **Check** that every changed file belongs to this change. Name the ones that don't and ask what to do with them. Warn about secrets, debug code, and changes to `.github`, dependencies or the plugin's version. On a `release/` branch the version, changelog and "Tested up to" must be the only changes. If the diff fixes a security problem, warn that a pull request in a public repo reveals it before users can update.
3. **Write** the text, short and plain, from the diff and from `.wp-agent/result.md`, where `fix` wrote what it checked. Ignore that file if it names another branch, or if the change is different from what it describes:
   - Title: what changes for users, under 70 characters. It is also the commit message. For a `release/` branch it is `Release <version>`.
   - Body, in `.wp-agent/pr.md`: `Fixes #<issue>` for a `fix/` branch, or `Closes #<issue>` for a `feature/` branch, so that merging closes the issue. For a `release/` branch, write only the changelog lines of that version instead of all this. Then **Why**, **What changed**, **How to test**, as numbered steps, and **Risk**. Only say something was tested if that file or this session shows that it passed. Leave out local paths, site names and email addresses.
4. **Show** the title, the body, the files, and the branch it will push. Ask whether to open the pull request.
5. **Only after a clear yes:** stage exactly the files you showed, by name, and commit. Run `git push -u origin <branch>`, never with force. Then run `gh pr create --base <default branch> --head <branch> --title "<title>" --body-file .wp-agent/pr.md`. If the branch already has an open pull request, pushing updates it, so don't create another.
6. **Give the link.** Never merge. If a step fails, show the error and stop.

## Next step

Always end with the heading "Next step", also when you stop early: the one thing to do now and why, in a line or two, with the command in its own code block and real values in it. If you stopped because of a problem, that is how to solve it, and then this command again. While you wait for an answer to a question, leave it out.

- **A fix or feature:** review it on GitHub, add it to the milestone of the next version, such as `v1.3.0`, and merge it. Then `/wp-plugin-agent:debug` for the next issue. When the version is complete, run `/clear` and then `/wp-plugin-agent:release`.
- **A `release/` branch:** merge it. Then `/wp-plugin-agent:deploy <version>`, which creates the GitHub release and tag, and publishes.

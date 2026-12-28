---
name: test
description: Test the current change to this WordPress plugin on a local site, compared with the default branch. Checks for fatal errors, PHP warnings, PHP compatibility, XSS, slow queries, CPU, memory, busy servers, existing features, the change itself, repeated work and endless loops. Changes no plugin code.
argument-hint: "[branch] (defaults to the current branch)"
disable-model-invocation: true
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/run.sh" config *), Edit(./.wp-agent/**)
hooks:
  PreToolUse:
    - matcher: "Edit|Write|NotebookEdit"
      hooks:
        - type: command
          command: "${CLAUDE_PLUGIN_ROOT}/run.sh"
          args: ["guard"]
          onFailure: block
---

Test what one branch of this plugin changed, compared with the default branch, on a local site.

Branch (may be empty): $ARGUMENTS

## Rules

- **Judge only the change.** A problem counts if it is new, or worse than before. Mention one that was there before only if a check below runs into it, in one line, as "also before".
- Never change plugin code, not even to make a test pass. Never commit, push, or run a deploy, release or publish script.
- Only use a local site: its address is `localhost`, `127.0.0.1`, or ends in `.local`, `.test` or `.localhost`.
- Only touch data you create for the test. Mark it with the meta key `_wp_agent_test` and delete it, even if the test fails. Never run something that works on the whole site, such as a bulk action. Ask before you change a setting, and restore it.
- Never print secrets, such as passwords, API keys or whole option values that may hold them.
- Never call something tested if you didn't run it. Ask before you install anything or start Docker.
- Run each `run.sh` command from the repo's root and on its own.

## 1. Prepare

1. Run `"${CLAUDE_PLUGIN_ROOT}/run.sh" config .github/wp-plugin-agent.yml`. If the config is missing, point to `/wp-plugin-agent:setup` and stop.
2. **Branch.** Without one, use the current branch and say so. Uncommitted changes and new files are part of the change. For another branch, the working tree must be clean: ask before you switch to it, and switch back at the end. `BASE` is the default branch on `origin`, after `git fetch origin`. If nothing changed, stop.
3. **Change.** Read `git diff $(git merge-base BASE HEAD)`, the new files, and `.wp-agent/result.md` if it names this branch. Read the code around the change too. If it has no PHP, JS or CSS, say that there is nothing to run and stop.
4. **Site.** Use the one in `.wp-agent/site.md` and say which it is. If there is none, list the local sites that run this repo, ask which one to use, and save its address, folder and WP-CLI command there, without passwords. If the site is stopped, ask the user to start it. Without a site, do checks 3, 4 and the code reading, and mark the rest as not run.

## 2. Run

**The plugin's own tests.** Run the tests and lint checks it already has and that cover the change: PHPUnit, scripts in `composer.json` and `package.json`, and `fix.checks` in the config.

**PHP versions.** Run `php -l` on each changed PHP file with every PHP version on this computer, from the plugin's `Requires PHP` up. Local keeps them in `~/Library/Application Support/Local/lightning-services/php-*/bin/*/bin/php`. If `phpcs -i` lists `PHPCompatibilityWP` or `PHPCompatibility`, run that on the changed files too, with `--runtime-set testVersion <Requires PHP>-`.

**A test script.** Write `.wp-agent/test/change.php`, for `wp eval-file`. If `.wp-agent/solutions/` has a script that reproduces this bug, start from that. It:

- tests what the branch is for, through the plugin's real hooks, routes and screens, with normal, empty and wrong input;
- tests the existing features that use the changed code, about ten items each, such as ten posts;
- prints one `PASS` or `FAIL` line for each test, with expected and actual, and exits with 1 if one failed;
- catches errors in each test, so that the others still run, and deletes its data in a `finally`.

It runs twice, on the code before and after the change, so it must not redeclare the plugin's functions or stop if a new one is missing.

**Measure.** Pick the pages that run the changed code: front pages with the right content, admin screens and read-only REST routes. Three to six are enough. Add the front page and the plugin's main screen if they aren't among them. If the change prints something from the address, add that page with `{xss}` as the value. Then run this once, with all pages and the script:

```
"${CLAUDE_PLUGIN_ROOT}/run.sh" measure --wp "<WP-CLI command>" --base <BASE> --page "/" --page "/wp-admin/admin.php?page=example&s={xss}" --script .wp-agent/test/change.php
```

It loads each page and runs the script with the plugin before and after the change, and compares them. It doesn't switch branches. For that, it adds a temporary copy of the plugin and a small measuring file to the site, and removes both. If it was interrupted, run it with only `--wp`, `--base` and `--clean`. A page can need test content: create it first with WP-CLI, and delete it afterwards.

If the change shows something in the browser, load that page with browser tools, if you have them, and check for console errors. Otherwise, put it in the steps to try by hand.

## 3. Judge

"Measured" is the output of `measure`. The code reading covers changed lines only.

1. **Fatal errors.** Measured: `Fatal`, HTTP 500, or no answer.
2. **PHP warnings, notices and deprecations.** Measured: `PHP message`.
3. **PHP compatibility.** The PHP versions step. Syntax that is newer than `Requires PHP` fails, even if it runs here.
4. **XSS.** Measured: `UNESCAPED`. In the code: anything printed without the escaping function that fits, including URLs from `add_query_arg()`, notices, HTML in AJAX or REST answers, and in JS `innerHTML`, `.html()` and `dangerouslySetInnerHTML`. Sanitizing on input isn't escaping. Say where the value comes from and where it is printed.
5. **Slow queries.** Measured: `Slow query`, 50 ms or more. Run `EXPLAIN` on new ones. In the code: a query without a limit or an index that gets slow on a large site.
6. **CPU.** Measured: `More CPU time`. If the page doesn't run changed code, measure it again before you blame the change.
7. **Memory.** Measured: `More memory` and `NEAR THE LIMIT`. In the code: what grows with the site, such as loading all posts, or a whole file. Estimate it for 50,000 items.
8. **Busy server.** Could the site get stuck with only two PHP workers? Measured: `Waits for its own site`. In the code: `sleep()`, slow remote calls or a whole bulk job inside a page request.
9. **Existing features.** The script's tests for them, and the plugin's own tests. They must pass before and after.
10. **The change.** The script's tests for it. For a bug, they must fail before and pass after. If they pass before too, the test doesn't show the bug: improve it.
11. **Repeated work.** Measured: `Same query` and `Same remote call`. In the code: a query, remote call or file read in a loop, or a hook added more than once. It fails only if it can be avoided. Say how, such as `update_meta_cache()` or one query before the loop.
12. **Endless loops.** Measured: no answer, a timeout, or `Hook fired inside itself`, which is fine if something stops it. In the code: a loop whose end depends on data that may not change, a callback that triggers its own hook, such as `save_post` calling `wp_update_post()`, or a job that queues itself again without a limit.

## 4. Clean up

Delete the test content, and check that none is left. Switch back to the first branch if you left it. `git status` must be as it was.

## 5. Report

1. One line: what was tested, against what, and on which site.
2. **Problems**, in the order of the checks. For each: the file and line, the evidence, and a one-line fix. A check without a problem gets no section.
3. **By hand:** short steps to try the change in WordPress, with what you couldn't test, and one thing nearby that should still work.
4. **Table**, one row for each of the twelve checks, with the measured numbers before and after where there are any:

   | # | Check | Result | Reason |
   |---|---|---|---|
   | 1 | Fatal errors | PASS, FAIL or NOT RUN | |

   For each FAIL, give the reason in one or two plain sentences or a simple example, such as "the form page now runs one query per entry, so 1,000 entries means 1,000 queries". Something that was there before is a PASS with "also before". If a check doesn't apply, write PASS and "nothing to check". Never write PASS for a check that you couldn't run.
5. One line with the totals: passed, failed, not run.
6. If `.wp-agent/result.md` names this branch, replace its checks with these results, so that `pr` can use them. Leave out local paths and the site's name.

## Next step

Always end with the heading "Next step", also when you stop early: the one thing to do now and why, in a line or two, with the command in its own code block and real values in it. If you stopped because of a problem, that is how to solve it, and then this command again. While you wait for an answer to a question, leave it out.

- **Nothing failed:** try the steps by hand, then `/wp-plugin-agent:pr`. If the branch already has a pull request, merge it instead.
- **Something failed:** they tell you which problems to fix, then run `/wp-plugin-agent:test` again.

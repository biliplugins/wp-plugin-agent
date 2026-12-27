---
name: test
description: Test the current change to this WordPress plugin with the checks the plugin already has, and list what to test by hand.
disable-model-invocation: true
disallowed-tools: Edit, Write, NotebookEdit
---

Test the current change to this plugin: the uncommitted changes, or what this branch adds to the default branch.

1. **Look** at the change, and at what the plugin has to test it with: scripts in `composer.json` and `package.json`, PHPUnit, a `.wp-env.json`.
2. **Run** `php -l` on each changed PHP file, then the existing tests and lint checks that cover the change. Ask before you install anything or start Docker. Never run a deploy, release or publish script.
3. **Report** what passed and what failed, with the error. Say if a failure was there before this change. Never call something tested if you didn't run it.
4. **By hand:** list short steps to check the fix in WordPress, including one thing nearby that should still work.

Don't fix anything or change any file. If something fails, say what and stop. If nothing does, the next step is `/wp-plugin-agent:pr`, once they have tried the steps by hand.

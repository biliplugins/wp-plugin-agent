---
name: debug
description: Check whether a GitHub issue describes a real bug in this WordPress plugin. Reads code only and changes nothing.
argument-hint: "[issue-number]"
disable-model-invocation: true
context: fork
agent: wp-plugin-agent:debugger
background: false
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/run.sh" authorize *)
---

Is GitHub issue $ARGUMENTS a genuine bug in the plugin in the current folder? Trace it in the code.

Answer briefly, in plain words:

1. **Verdict:** genuine bug, not a bug, feature request, or needs more information.
2. **Why:** the cause, with the file and line, or what shows that the plugin works as intended.
3. **How to reproduce it**, in short steps.
4. **Next:** for a genuine bug, the smallest fix in one or two sentences, and `/wp-plugin-agent:fix` with the issue number. Otherwise, what to ask or tell the reporter.

You can't run code, so say what you could not confirm. If you would have to guess, the verdict is "needs more information".

!`"${CLAUDE_PLUGIN_ROOT}/run.sh" authorize --text-only --issue "$ARGUMENTS"`

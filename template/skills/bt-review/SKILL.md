---
name: bt-review
description: "Owner command: review a pull request."
disable-model-invocation: true
argument-hint: "<pr number>"
---
<!-- Baton's own owner command, 2026-12-07. -->

Treat the owner's text after the command ($ARGUMENTS) as the PR. Run `bt-code-review` on it in a fresh `reviewer#<n>` sub-agent, never in a context that briefed the work. With `tools/agents/ticket.py`, it posts the verdict with `python3 tools/agents/ticket.py review <pr> start`, then `approved --head <sha> --file <review>` or `changes --file <findings>`. Tell the owner what it found, effect first.

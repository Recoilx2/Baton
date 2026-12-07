---
name: bt-status
description: "Owner command: report where things stand."
disable-model-invocation: true
---
<!-- Baton's own owner command, 2026-12-07. -->

Run `python3 tools/agents/ticket.py status` and `ticket.py report` (`--spec <n>` for one spec), then tell the owner where things stand. Never retype its numbers.

- Lead with the effect: what is done, in progress, blocked and waiting on them, in product terms, oldest waiting item first.
- Explain every ticket number, branch or Baton term in the same sentence it appears; IDs come last, as references.
- Say who did it, what was checked and what was only seen, and what happens next.
- Anything you can't measure is "unmeasured".

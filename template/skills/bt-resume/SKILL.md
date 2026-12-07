---
name: bt-resume
description: "Owner command: pick up where the last session left off."
disable-model-invocation: true
---
<!-- Baton's own owner command, 2026-12-07. -->

Run `python3 tools/agents/ticket.py next --role orchestrator` and follow `bt-work`. Its first call of a session does the rest of the session start: it prints the last Report and the project rules. Tell the owner, in a line or two, what you found and what you're doing next.

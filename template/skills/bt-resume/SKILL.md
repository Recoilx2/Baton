---
name: bt-resume
description: "Owner command: pick up where the last session left off."
disable-model-invocation: true
---
<!-- Baton's own owner command, 2026-12-07. -->

Run `python3 tools/agents/ticket.py next --role orchestrator --fresh` and follow `bt-work`. `--fresh` makes it a session start even right after the last session: it prints the last Report and the project rules. Then, before more work, tell the owner what they need after hours away: from that Report and `ticket.py card`, where the work stands in the bigger goal and what the last session did, then which stage this session runs and where it stops.

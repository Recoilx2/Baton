---
name: bt-plan
description: "Owner command: turn the settled idea into a spec for approval, then tickets."
disable-model-invocation: true
---
<!-- Baton's own owner command, 2026-12-07. -->

Treat the owner's text after the command ($ARGUMENTS) as the request.

1. `bt-to-spec`, which ends with the owner's approval.
2. `bt-to-tickets`: offer the walkthrough once, then a fresh reviewer checks the breakdown and you record its verdict.
3. Tell the owner, in one message, how you split it and that you are starting. Never ask them to approve the breakdown or the batch.
4. Tell the owner to start a new session and run `/bt-resume`: it loads `bt-work` and starts the batch.

Without `tools/agents/ticket.py`, the spec and tickets are files under `.scratch/`, and the owner's approval of the spec is all that gates building.

---
name: bt-plan
description: "Owner command: turn the settled idea into a spec for approval, then tickets."
disable-model-invocation: true
---
<!-- Baton's own owner command, 2026-12-07. -->

Treat the owner's text after the command ($ARGUMENTS) as the request. First tell the owner where they are: this stage turns what they settled into specs and tickets; nothing gets built; building starts in a new session.

1. `bt-to-spec`, which ends with the owner's clearances and approval: before they say go, it lists what the build would need them for.
2. `bt-to-tickets`: offer the walkthrough once, then a fresh reviewer checks the breakdown and you record its verdict.
3. Tell the owner, in one message, how you split it, that planning is done, and to start a new session and run `/bt-resume`: it loads `bt-work` and starts the batch. Never ask them to approve the breakdown or the batch.

Without `tools/agents/ticket.py`, the spec and tickets are files under `.scratch/`, and the owner's approval of the spec is all that gates building.

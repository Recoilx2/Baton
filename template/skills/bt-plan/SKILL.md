---
name: bt-plan
description: Owner command: turn the settled idea into a spec for approval, then tickets.
disable-model-invocation: true
---
If this session hasn't run `bt-work`'s Session start, run it. Then treat the owner's text after the command ($ARGUMENTS) as the request and follow `docs/agents/steps/planning.md` from step 2 to the end (the spec, which the owner approves; then the tickets, a fresh reviewer's check and the batch, which the owner is told about, not asked).

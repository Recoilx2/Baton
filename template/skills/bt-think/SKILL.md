---
name: bt-think
description: "Owner command: think through an idea, grilled in rounds."
disable-model-invocation: true
argument-hint: "<topic>"
---
<!-- Baton's own owner command, 2026-12-07. -->

Treat the owner's text after the command ($ARGUMENTS) as the idea. First tell the owner where they are: this stage settles the idea through questions; nothing is written up or built; `/bt-plan` follows. Run `bt-grill-with-docs` on it: in rounds, the whole frontier each time, numbered, each question with a recommended answer that "yes" accepts. It records glossary terms and ADRs as decisions land.

- Needs facts: `bt-research`. Needs a feel for a design: `bt-prototype`.
- More than one spec's worth of decisions, or more slices than the ticket limits allow in one spec: `bt-wayfinder` to map it, resolve its decisions, then `bt-to-spec` from the map.
- A large spec coming: offer `bt-improve-codebase-architecture` aimed at it first, so the change is easy.
- A new project: once the stack is chosen, ask which tools, engines, test setups or services agents will need, and put the command that proves the work (tests, build) in the spec as its verify command. A permission change for any of them goes through `python3 tools/agents/setup`, since only setup edits permission files.

Stop when the idea is settled enough to write down, and tell the owner `/bt-plan` is next, in this session. After a wayfinder map, also say which specs it leads to and the order they will be built in.

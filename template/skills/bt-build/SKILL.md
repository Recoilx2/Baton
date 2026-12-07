---
name: bt-build
description: "Owner command: build a ready ticket, or a small change with no ticket."
disable-model-invocation: true
argument-hint: "[ticket number or small change]"
---
<!-- Baton's own owner command, 2026-12-07. -->

Treat the owner's text after the command ($ARGUMENTS) as the request.

- A ticket: claim it (`python3 tools/agents/ticket.py claim <n>`) and run `bt-implement`.
- A small change with no spec, one seam and one verify command: `ticket.py quick --title ... --what ... --verify "<command>"` files one ready `fix` ticket (it takes `--acceptance`, `--out-of-scope` and `--touches`, each repeatable). Then build it as above. Two quick tickets that touch the same files run one after the other.
- Anything bigger: `bt-plan`.

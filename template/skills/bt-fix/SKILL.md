---
name: bt-fix
description: "Owner command: fix a bug, root cause first."
disable-model-invocation: true
argument-hint: "<issue number or description>"
---
<!-- Baton's own owner command, 2026-12-07. -->

Treat the owner's text after the command ($ARGUMENTS) as the bug report.

1. **Reproduce it** first, yourself. A bug the owner describes, or one an agent found, goes straight onto the bug template (`docs/agents/templates/bug.md`) with `python3 tools/agents/ticket.py new --from <where found>`, then `ticket.py check <n> --promote`; or, if it is small, `ticket.py quick`. Triage is only for raw issues nobody on the team filed: that is `bt-triage`.
2. **Diagnose** with `bt-diagnosing-bugs` in a fresh sub-agent, phases up to the root cause. It makes no fix.
3. **Fix** test-first from its reproduce command: `bt-implement` runs `bt-tdd` once. Commit the failing test and record its failing verify before the fix; if test and fix already share a commit, split them. Record each attempt with `ticket.py tried <n> --file <f>`.
4. Review and merge as usual (`bt-review`).
5. Tell the owner in plain words why it broke, why the fix works, and how to spot this kind of bug next time. `bt-retro` later asks what check would catch the kind.

Without `tools/agents/ticket.py`, file the bug under `.scratch/` and use plain git.

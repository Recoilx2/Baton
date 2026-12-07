# Writing Agent Briefs

An agent brief is the body of a new ticket, filed on `docs/agents/templates/bug.md` (category `bug`) or `slice.md` (category `enhancement`) when a raw issue becomes `ready-for-agent`. It is the contract an AFK agent works from; the raw issue is context, linked by `ticket.py new --from <n>`. Follow the template with no `TBD`, `TODO` or `<...>` left; `ticket.py lint` checks it.

## Principles

- **Durable over precise.** The ticket may wait days while the code changes. Describe interfaces, types, signatures, config shapes and behavioural contracts; never file paths or line numbers.
- **Behavioural, not procedural.** Say what the system should do ("`/triage` with no arguments shows a summary of issues needing attention"), not how ("add a switch in the main handler"). The agent explores and decides.
- **Complete acceptance criteria.** Each is independently verifiable and names its proof (a command, probe or test). "Triage should work correctly" is not one.
- **Explicit scope.** `## Out of scope` stops gold-plating.

## Where each part goes

| Brief content | Bug template | Slice template |
|---|---|---|
| Current behaviour | `## Effect`, `## Expected vs actual` | `## What to build` |
| Desired behaviour, edge cases | `## Expected vs actual` | `## Behaviour` (inputs → outputs) |
| Key interfaces | `## Expected vs actual` | `## Approach constraints` |
| How you reproduced or verified it | `## Reproduce`, `## Evidence`, `## Where found` (the raw issue) | `## Verify` |
| Acceptance criteria, out of scope | the same sections | the same sections |

A bug's `## Root cause` reads exactly `Pending diagnosis.` until `bt-diagnosing-bugs` fills it in. End the body with the triage disclaimer.

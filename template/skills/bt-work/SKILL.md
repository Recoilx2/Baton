---
name: bt-work
description: Router for all ticket and project work in a repo set up with baton. Use at the start of any task (the owner asks to think, plan, build, fix, review, ship, or "where are we?"), when holding a ticket, when something fails, when a PR needs review, or when a session is ending. It names the one step file and skill to use next.
---
<!-- baton's own router, 2026-11-13. -->

# Work router

Find the situation, read that one step file in `docs/agents/steps/`, and use
the `bt-` skills it names. No outside skills: Baton owns all of them. If your
tool can't load skills, read `.agents/skills/<name>/SKILL.md` and follow it.

| Situation | Step file |
|---|---|
| The owner has an idea or wants to plan ("let's think about X", "plan it") | `planning.md` |
| You hold a ready ticket ("do this", "build it") | `build.md` |
| "Do this" / "Build it" with no ticket | Small → `planning.md` step 6 (`quick`); otherwise `planning.md` |
| A ticket `next` handed you mid-batch (implementer) | `build.md`, then `batch.md` step 3 (merge your own PR) |
| Something failed unexpectedly during a ticket | `failure-ladder.md` |
| An approved batch run, or `next` said "Run the batch on spec #n" | `batch.md` |
| A PR is `needs-review` (orchestrator), or "review it" | `review.md` |
| A bug report, or "X is broken" | `bugs.md` |
| A ticket merged, or the session is ending | `after.md` |
| "Ship it", or a bad change on `main` | `ship.md` |
| The owner answered a decision or a stuck halt | `decisions.md` |
| A paid run is wanted | `paid-run.md` |
| Code getting hard to change, or "look at the architecture" | `architecture.md` |
| Session start, or after a ship or batch (orchestrator) | `housekeeping.md` |
| Starting any session (first step, whatever the task; hooks may not run it for you) | Run `python3 tools/agents/setup.py check --quick` and act on every WARN or FAIL it prints; "gh guard not seen" says exactly how to put the guard on PATH. Then follow the lines for your role under Extras in `docs/agents/project.md` (none listed means none apply) |
| Starting a session with no task given | Run `python3 tools/agents/ticket.py next --role <your role>` and do what it prints; nothing printed means nothing to do for an implementer (the orchestrator reads `docs/agents/orchestrator.md` step 3 instead). To wait for your turn: `ticket.py next --role <role> --wait 4h` (run it in the background, because tool calls time out; it wakes when a job appears) |
| A small change that needs no spec ("fix this", "change that") | `python3 tools/agents/ticket.py quick --title … --what … --verify "<command>"`, then the normal build and review |
| "Where are we?" | Run `python3 tools/agents/ticket.py status`, then answer in the status format in `docs/agents/templates/report.md` |
| "I don't follow" | use the `bt-wait-what` skill (if your tool can't load skills, read `.agents/skills/bt-wait-what/SKILL.md`) |
| A step only a human can do (API keys, a dashboard, an account) | `bt-wizard` |
| Writing or changing rules, templates or skills (orchestrator) | use the `bt-writing-for-agents` skill (if your tool can't load skills, read `.agents/skills/bt-writing-for-agents/SKILL.md`) |

## Always

- A question the ticket doesn't answer (new seam, scope, behaviour): move the
  ticket to `needs-info` with a decision request (`ticket.py set`). Never
  guess.
- A bug outside your ticket: file it on `docs/agents/templates/bug.md` with
  `ticket.py new --from <n>`, then carry on.
- Every label, claim, handoff, review, merge, close and keyword comment goes
  through `python3 tools/agents/ticket.py` (`docs/agents/contract.md`).
  Editing a ticket's body and adding `needs-triage` are plain `gh issue edit`.
- Stopping for any reason: post a handoff (`docs/agents/templates/handoff.md`,
  `ticket.py handoff`).

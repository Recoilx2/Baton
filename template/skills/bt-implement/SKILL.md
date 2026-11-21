---
name: bt-implement
description: Implement one ticket end to end, from claim to PR and handoff, test-first at the agreed seams. After committing, self-check with bt-code-review, then run the final verify to a passing receipt, then hand off. Use when you hold a ready-for-agent ticket and the owner or a step file says "do this" or "build it", when steps/build.md reaches its implement step, or when bt-implement-spec works through a batch ticket by ticket.
---
<!-- Derived from mattpocock/skills skills/engineering/implement/SKILL.md (computedHash 560465496ad0), merged with the baton override card, 2026-11-13. Regenerate when upstream changes. 2026-11-21: ordered the closing steps as self-check, verify, handoff so the verify receipt is produced on the final code and is what "done" rests on. -->

Implement the work described in the spec or tickets.

If you're passed a ticket reference, fetch it (`gh issue view <n> --json number,title,body,labels,comments`) and state its title before starting. If the reference is ambiguous, ask.

## Before you change anything

These are `docs/agents/steps/build.md` steps 1–3:

1. `python3 tools/agents/ticket.py claim <n>`. It prints the branch name and worktree path.
2. `python3 tools/agents/ticket.py worktree <branch> --create --base <base>`, and work there. The base is the branch the ticket was cut from.
3. Run the clean baseline exactly as `docs/agents/steps/build.md` step 3 says (including when this ticket *is* the bug for a failing baseline, and blocking on an existing bug rather than filing a second).

## Build

Use the `bt-tdd` skill (if your tool can't load skills, read `.agents/skills/bt-tdd/SKILL.md`) where possible, at the agreed seams: the spec's testing decisions and the ticket's Behaviour and Verify sections. A new committed seam is an owner question: `python3 tools/agents/ticket.py set <n> needs-info --note "<the question>"`. Throwaway tests may start anywhere that reaches the bug, but the committed regression goes at the agreed seam.

Run typechecking regularly and single test files regularly. Commit your work to the ticket branch; every commit message includes `#<n>`.

## Self-check

Use the `bt-code-review` skill (if your tool can't load skills, read `.agents/skills/bt-code-review/SKILL.md`) as a self-check of the committed work: run its three sections in a fresh sub-agent when the harness allows one, inline otherwise, following its SKILL.md and SECTIONS.md, as `build.md` says. Act only on findings that cite a rule or spec line; smells are advisory. Change the code and recommit if a cited finding stands. This self-check doesn't replace the review by the other role (a separate harness or a separate sub-agent).

## Verify

Merge the base in only if needed, as `docs/agents/steps/build.md` says (`git merge origin/<base>`; never rebase a pushed branch), then verify as step 7 says: whole suite, fresh output, new warnings are failures. Run `python3 tools/agents/job.py verify`, then `job.py wait verify --max 9m` (repeat while it says "running"), then `job.py tail verify -n 40`. For a bug fix, revert the fix and watch the test fail, then restore it. Put both runs in the PR body's Evidence and the handoff's Proof. Print the output; "done" needs a **passing verify receipt** for the PR head. An unexpected failure goes to `docs/agents/steps/failure-ladder.md`.

## Handoff

Push and open the PR with the `bt-pr` skill (`docs/agents/steps/build.md` step 8). Then run each acceptance criterion's named proof and post a handoff from `docs/agents/templates/handoff.md` with `python3 tools/agents/ticket.py handoff <n> --file <file>`, Status `done`, the results in Proof and the passing verify receipt attached. The receipt, not your judgement, is what makes the work done.

Closing tickets and ticking acceptance criteria stay with the orchestrator, who verifies again at review. Keep temp files in `.work/tickets/<n>/`, and name anything written elsewhere in the handoff.

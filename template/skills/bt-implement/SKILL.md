---
name: bt-implement
description: Implement one ticket end to end, from claim to PR and handoff, test-first at the agreed seams. Use when you hold a ready-for-agent ticket and the owner or a step file says "do this" or "build it", when steps/build.md reaches its implement step, or when bt-implement-spec works through a batch ticket by ticket.
---
<!-- Derived from mattpocock/skills skills/engineering/implement/SKILL.md (computedHash 560465496ad0), merged with the baton override card, 2026-11-13. Regenerate when upstream changes. -->

Implement the work described in the spec or tickets.

If you're passed a ticket reference, fetch it (`gh issue view <n> --json number,title,body,labels,comments`) and state its title before starting. If the reference is ambiguous, ask.

Before changing anything (`docs/agents/steps/build.md` steps 1–3):

1. `python3 tools/agents/ticket.py claim <n>`. It prints the branch name and worktree path.
2. `python3 tools/agents/ticket.py worktree <branch> --create --base <base>`, and work there. The base is the branch the ticket was cut from.
3. Run the clean baseline exactly as `docs/agents/steps/build.md` step 3 says (including when this ticket *is* the bug for a failing baseline, and blocking on an existing bug rather than filing a second).

Use the `bt-tdd` skill (if your tool can't load skills, read `.agents/skills/bt-tdd/SKILL.md`) where possible, at the agreed seams: the spec's testing decisions and the ticket's Behaviour and Verify sections. A seam that isn't agreed is an owner question: move the ticket to `needs-info`.

Run typechecking regularly and single test files regularly. At the end, bring the base in (`git merge origin/<base>`; never rebase a pushed branch) and verify as `docs/agents/steps/build.md` step 5 says: whole suite, fresh output, new warnings are failures, and for a bug fix, revert the fix and watch the test fail. An unexpected failure goes to `docs/agents/steps/failure-ladder.md`.

Commit your work to the ticket branch; every commit message includes `#<n>`.

Then use the `bt-code-review` skill (if your tool can't load skills, read `.agents/skills/bt-code-review/SKILL.md`) as a self-check of the work. Act only on findings that cite a rule or spec line; smells are advisory. This self-check doesn't replace the review by the other role (a separate harness or a separate sub-agent).

Push and open the PR with the `bt-pr` skill (`docs/agents/steps/build.md` step 7). Then run each acceptance criterion's named proof and post a handoff from `docs/agents/templates/handoff.md` with `python3 tools/agents/ticket.py handoff <n> --file <file>`, Status `done`, the results in Proof (steps 8–9).

Closing tickets and ticking acceptance criteria stay with the orchestrator, who verifies again at review. Keep temp files in `.work/tickets/<n>/`, and name anything written elsewhere in the handoff.

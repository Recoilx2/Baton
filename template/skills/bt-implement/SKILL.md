---
name: bt-implement
description: "Implement one ticket end to end, test-first at the agreed seams, from claim to PR and handoff. Use when you hold a ready-for-agent ticket and are told \"do this\" or \"build it\", or when docs/agents/steps/build.md reaches its implement step."
---
<!-- Derived from mattpocock/skills skills/engineering/implement/SKILL.md (computedHash 560465496ad0), merged with the baton override card, 2026-11-13. Regenerate when upstream changes. 2026-11-21: ordered the closing steps as self-check, verify, handoff so the verify receipt is produced on the final code and is what "done" rests on. -->

Implement one ticket. The step order is `docs/agents/steps/build.md`; this skill adds what that file doesn't say.

If you're passed a ticket reference, fetch it (`gh issue view <n> --json number,title,body,labels,comments`) and state its title before starting. If the reference is ambiguous, ask.

## Before you change anything

`build.md` steps 1–3: claim, worktree, clean baseline.

## Build

Use the `bt-tdd` skill where possible, at the agreed seams: the spec's testing decisions and the ticket's Behaviour and Verify sections. A new committed seam is an owner question (`build.md` step 4). Throwaway tests may start anywhere that reaches the bug, but the committed regression goes at the agreed seam. A bug ticket commits its failing test first (`steps/bugs.md` step 2, `build.md` step 7).

Run typechecking regularly and single test files regularly. Commit to the ticket branch; every commit message includes `#<n>`.

## Self-check

`build.md` step 6, with `bt-code-review`.

## Verify

`build.md` step 7, including the red proof for a bug. "Done" needs a **passing verify receipt** for the PR head.

## Handoff

`build.md` steps 8–10: push and open the PR with `bt-pr`, run each acceptance criterion's named proof, then post the handoff from `docs/agents/templates/handoff.md`.

Closing tickets and ticking acceptance criteria stay with the orchestrator, who verifies again at review.

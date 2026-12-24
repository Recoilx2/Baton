---
name: bt-implement
description: "Implement one ticket end to end, test-first, from claim to PR and handoff; also how to receive a review. Use when you hold a ready-for-agent ticket and are told \"do this\" or \"build it\", or `ticket.py next` says Build or Resume."
---
<!-- Derived from mattpocock/skills skills/engineering/implement/SKILL.md; receiving-review rules adapted from obra/superpowers (MIT). Now a Baton fork. -->

Implement one ticket. If you're passed a reference, fetch it and state its title first. "Done" means a passing verify on the pushed head, and `handoff done` refuses without one.

## Steps

1. **Claim.** `python3 tools/agents/ticket.py claim <n>` prints the branch, its **Base**, the worktree path and the verify command. An earlier handoff (a released claim, `partial`, changes requested) prints its **Next**: start there, on the same branch. Without `tools/agents/ticket.py`: plain git and files under `.scratch/`.
2. **Worktree.** `ticket.py worktree <branch> --create --base <Base>`, and work there; never the harness's own worktree isolation. Confirm it holds Base's latest commit.
3. **Clean baseline.** Run the verify command before changing anything. Failing, and this ticket is the bug: it is your failing test. Failing otherwise: stop, one bug per failure. Block on an open bug (`ticket.py block <n> --by <bug>`) or file one (`ticket.py new --from <n>`), and hand off `partial`.
4. **Build test-first** with `bt-tdd`, at the seams the spec and the ticket's Behaviour and Verify sections agreed; a bug ticket's failing test comes first. Build only what Behaviour asks, nothing from Out of scope. Use the project's own linters, type checker and extras for your role; before changing a function, find its other callers. A new seam, or a question the ticket doesn't answer: `ticket.py set <n> needs-info --note "<question>"`. Never guess. A bug you find outside the ticket: file it with `new --from <n>` and carry on.
5. **Merge the base in, never rebase**, if it moved and `merge` refused, or you need its code: `git fetch`, then `git merge origin/<Base>`. Never force-push a pushed branch.
6. **Self-check.** Commit (messages include `#<n>`), then run `bt-code-review` over the diff in a fresh sub-agent. Act only on cited findings (`bt-code-review`, Severity and citing).
7. **Verify** in the worktree, at the commit you will push: `python3 tools/agents/job.py verify`, then `job.py wait verify --max 100s` (repeat while it says running), then `job.py tail verify -n 40` and read the output. New warnings fail. A bug ticket also needs the red proof first, once per branch: commit the failing test alone and verify it, then the fix (`--no-red-proof '<why>'` otherwise). Verify again after any fix. An unexpected failure is `bt-diagnosing-bugs`; record each attempt with `ticket.py tried`.
8. **Push and open the PR** with `bt-pr`, based on Base; an open PR is updated by pushing.
9. **Prove each acceptance criterion** by running its named proof now; passing tests alone aren't enough. Put each result in the handoff's Proof, and anything you doubt in Concerns.
10. **Hand off:** `ticket.py handoff <n> --file <handoff>` with Status `done`, using `docs/agents/templates/handoff.md`. In a batch, merge your own PR next (`bt-implement-spec`). A ticket whose Safety says "No file changes" has no worktree, verify or PR: do the work, hand off `done` with no PR, and put the URL of what you filed in **Did:**.

Without `job.py`, run the project's own tests for verify.

## Receiving a review

`ticket.py claim <n>` again, then check each finding against the code before changing anything.

1. If any finding is unclear, stop and ask in a PR comment; fix nothing until every one is clear.
2. A finding that conflicts with an ADR or a recorded owner decision isn't yours to settle: `ticket.py set <n> needs-info` with the conflict.
3. Fix one finding at a time and test after each. Push back with evidence on what doesn't hold up. Never reply with bare agreement ("you're right"): say what you checked. Push to the same PR, verify (the red proof stays; don't redo it), hand off `done`.

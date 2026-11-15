# Review (the other role, fresh context)

1. `ticket.py review <pr> start`. It refuses if the other role is already
   reviewing, or if you opened the PR (except an integration or batch PR,
   which the orchestrator reviews itself).
2. `bt-code-review`: Standards, Spec and Fit (does it fit the codebase), on every ticket.
   **One session in both roles:** don't review work you briefed in your own
   context. Dispatch a fresh reviewer sub-agent, give it only the PR diff
   (as a file) and the ticket, and have it run `bt-code-review` inline (all
   three sections, one after the other). You rule on its findings, then post
   the review with `ticket.py`.
3. **Run the product code on your own inputs.** The implementer's probes alone
   aren't evidence.
4. Every round reviews the latest commit in full, not just earlier findings.
5. Count only findings that cite a rule, a spec line or a reproduced failure
   (the exact command and its output, in the review); smells are advisory.
   Mark each Critical, Important or Minor (defined in `bt-code-review`; not
   everything is Critical). Minor and advisory findings go in the review
   comment under `Carried forward` and on to the ship review.
6. Outcome:
   - **Clean** → `ticket.py review <pr> approved --file <evidence>`. It
     records the head commit you approved; any later push needs a new
     approval. Then `ticket.py merge <pr>` (into an integration branch; `main`
     also needs the owner's go-ahead). Then `steps/after.md`.
   - **Cited findings** → `ticket.py review <pr> changes --file <findings>` (all of them in one file).
     The ticket returns to `ready-for-agent`; when the round limit is reached
     (counted since the owner last decided) it goes to `needs-info`.
   - **Bugs outside the PR** → `ticket.py new --from <pr>` on the bug
     template.
   - **`review start` says the branch is behind its base** (another ticket landed
     first) → `ticket.py set <n> ready-for-agent --note "Behind <base>: merge
     it in, re-verify, hand off done"`. The new head needs a new approval.
   - **Findings on an integration or batch PR** (it closes no tickets, so
     nobody would hear about changes) → file one fix ticket for the whole review, listing every finding
     (`ticket.py new --from <pr> --parent <spec>`). Merge once it lands.

**Implementer, receiving a review:** `ticket.py claim <n>` again, then check
each finding against the code before changing anything.

1. If any finding is unclear, stop: ask in a PR comment and fix nothing until
   every one is clear.
2. A finding that conflicts with an ADR or a recorded owner decision isn't
   yours to settle: `ticket.py set <n> needs-info` with the conflict.
3. Fix one finding at a time and test after each. Push back with evidence on
   what doesn't hold up. Never reply with bare agreement ("you're right"); say what
you checked. Push to the same PR, verify, and hand off
`done`.

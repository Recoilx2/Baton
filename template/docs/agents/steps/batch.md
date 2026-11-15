# Batch run

The owner approved a batch proposal, so they can leave until the end.

**Orchestrator:** `ticket.py batch start --tickets N,M,… --spec <spec>`. It
creates the batch branch (`batch/<spec>-<time>`) from the spec's integration
branch, records it on each ticket, and prints it.

**Implementer:**

1. Follow `bt-implement-spec`: one ticket per worktree, frontier first
   (tickets with no open blockers).
2. For each ticket: `steps/build.md` steps 1–8, with the batch branch as
   Base and as the PR's base.
3. When a ticket's PR has a green `Probes:` line: merge the batch branch into
   it (`git merge origin/<batch>`), re-verify, then
   `ticket.py merge <pr> --batch`.
4. A stuck ticket stops only its dependants; carry on with the rest.
5. At the end: merged tickets already have their `done` handoff, and a
   ticket that hit the failure ladder already has its `stuck` one. Post a
   handoff only on tickets still `in-progress`. Then tell the orchestrator with
   `ticket.py note <spec> --keyword "Batch report" --file <report>`.

**Orchestrator, at the end:**

1. `ticket.py batch end --tickets … --spec <spec> --probes "<command> green
   N/N"`. It ends the batch and opens the batch PR (batch branch into the
   integration branch).
2. Review the whole batch diff on that PR (`steps/review.md`), then
   `ticket.py merge <batch PR>`.
3. Report to the owner: batch landed, or what's stuck. List every
   handoff's **Decisions** entry, each with what it costs if wrong; that
   list is the only place the agents' decisions reach the owner.

The owner hears from a batch three times: the proposal, a stuck halt
(dependants only), and the end report.

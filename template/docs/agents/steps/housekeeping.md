# Housekeeping (orchestrator; session start or weekly)

1. `python3 tools/agents/setup.py check --fix`: folders, labels, skills,
   hooks, guard, secrets, contract version. A newer master contract →
   `setup.py sync` (MINOR applies with one line in the next report; MAJOR asks
   the owner).
2. `ticket.py stale --release`: claims with no commits or signed comments for
   24 hours. Branch and work are kept.
3. Promote tickets that pass their template but have no status yet (filed by
   agents or retro): `ticket.py check <n> --promote`. The audit lists them as
   `unpromoted`.
   Triage every issue still labelled `needs-triage`. You're triage's
   "maintainer" for routine calls (is it a bug, can it be reproduced, which
   template). Product calls ("is this even wanted?") go to the owner as
   decisions.
4. Find and fix:
   - blocker edges onto landed tickets;
   - leftover branches and worktrees (`git worktree list`);
   - `prototype/*` and `research/*` branches whose ticket has closed.
5. Propose deleting rules that haven't fired in a long time.
6. `setup.py check` warns that Matt's upstream changed → regenerate that
   `bt-` skill in the master copy from his new version (README, "Our
   skills"), run the master's tests, bump the contract MINOR, then
   `setup.py sync` here.
7. `ticket.py audit`: count contract violations on this repo. Each kind that
   recurs becomes a retro candidate; the counts go in the next report.
8. Anything not mechanical becomes a cleanup ticket.

# Bugs

- **The owner reports a bug in conversation** → you reproduce it and file
  it straight onto `templates/bug.md` with `ticket.py new`; no triage.
  `bt-triage` is for issues no agent created on GitHub (raw reports from
  outside): reproduce, categorise, brief → a bug ticket.
- **Bug an agent found** → straight onto `templates/bug.md` with
  `ticket.py new --from <where found>`; no triage.
- `new` leaves no status: `ticket.py check <n> --promote` makes it ready.

Then, as a ticket (`steps/build.md`):

1. **Diagnose in a fresh sub-agent** following `bt-diagnosing-bugs`, phases 1–4
   only. It only diagnoses: it returns 200 words or fewer with the command
   that reproduces the bug, the root cause, patch or root fix, and whether the
   spec is wrong. No sub-agents in this harness → run those phases inline and
   write the same four answers.
2. **Fix:** the claimant writes the failing test (phase 5) and the fix — the
   diagnosing sub-agent doesn't. Don't run `bt-tdd` again. Only bug tickets need
   the red-then-green proof; a fix may be docs or config. Record every attempt
   with `ticket.py tried <n> --file <f>` (hypothesis and result); when it says
   three fixes have failed, follow `steps/failure-ladder.md`.
3. Verify → review → merge, as usual. For a bug ticket, commit the failing test
   first and run `python3 tools/agents/job.py verify` on it (the failure is
   recorded), then commit the fix and verify again: `handoff done` needs both
   receipts. If the test and fix already share a commit, split them or hand off
   with `--no-red-proof '<why>'`; the owner sees it in `ticket.py report`. The
   two outputs go in the PR's Evidence section (a signed comment if long);
   nothing is committed unless `evidence_dir` is set.
4. Tell the owner, in plain words: why it broke, why the fix works, and how
   to spot this kind of bug next time.
5. Retro asks what kind of bug this was and what check would catch that kind
   next time.

# Bugs

- **Raw report from the owner or outside** → `bt-triage`
  (reproduce, categorise, brief) → a bug ticket.
- **Bug an agent found** → straight onto `templates/bug.md` with
  `ticket.py new --from <where found>`; no triage.

Then, as a ticket (`steps/build.md`):

1. `bt-diagnosing-bugs` → root cause; patch or root fix; is the spec wrong?
   Its Phase 5 is the TDD step: the failing test first, then the fix. Don't
   run `bt-tdd` again.
2. Verify → review → merge, as usual.
3. Tell the owner, in plain words: why it broke, why the fix works, and how
   to spot this kind of bug next time.
4. Retro asks what kind of bug this was and what check would catch that kind
   next time.

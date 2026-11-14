# Bugs

- **Raw report from the owner or outside** → `bt-triage`
  (reproduce, categorise, brief) → a bug ticket.
- **Bug an agent found** → straight onto `templates/bug.md` with
  `ticket.py new --from <where found>`; no triage.

Then, as a ticket (`steps/build.md`):

1. `bt-diagnosing-bugs` → root cause; patch or root fix; is the spec wrong?
2. `bt-tdd`: a failing test that reproduces the bug first, then the fix.
3. Verify → review → merge, as usual.
4. Retro asks what kind of bug this was and what check would catch that kind
   next time.

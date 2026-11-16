# Failure ladder

**Trigger:** an unexpected failure, or one that survives one direct fix. A
failing test during TDD doesn't count. A failure caused by your fix, in the
same ticket, is the same failure, not a new ladder.

1. **Start the ladder:** `ticket.py note <n> --keyword Ladder --file <what
   failed, and the fixes already tried>`. Read earlier `Ladder` notes first;
   never retry a fix they list. It refuses once the ticket has used `ladders_per_ticket` (default
   2): hand off `stuck` instead.
2. **Evidence:** keep the outputs, secrets redacted, before diagnosing: in
   the Ladder note from step 1 (a signed comment) and later the PR's Evidence.
   If `project.json` sets `evidence_dir`, commit them there instead.
3. **Diagnose:** a subagent follows `bt-diagnosing-bugs`.
   The diagnosis says:
   - the root cause;
   - whether the fix is a patch or a root fix;
   - whether the spec or rule itself is wrong.
4. **Fix**, then re-run the exact check that failed. Fixed means that check
   passes, with its output shown. Then back to verify.
5. **Still failing** → one second opinion from a different model, if your
   harness has a way to ask one (OpenCode's `moa`, for example). Give it the
   evidence and the diagnosis. Fixed → verify. No way to ask → skip to 6.
6. **Still failing** → stuck handoff (`needs-info`). Stop.

Stop and hand off stuck at once if:

- the spec or rule is wrong → also file a decision ticket; never work around
  it;
- no loop that reproduces the failure can be built;
- 3 fixes have failed on this failure: ask whether the approach is right
  (`bt-diagnosing-bugs`, "Three hard rules");
- the code has no sensible place to test → also see `steps/architecture.md`;
- `ticket.py note --keyword Ladder` refuses: the ticket has used its ladders.

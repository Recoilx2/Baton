# Codebase health

`bt-improve-codebase-architecture` ends by grilling the owner, so the
orchestrator proposes it and the owner says go. The owner can also ask at any
time. Propose it when:

- a large spec is about to be planned: aim it at that spec ("how can we make
  this change easy?"), before `bt-to-spec`;
- `bt-diagnosing-bugs` finds the code has no sensible place to test;
- retro finds agents repeatedly struggling in the same area;
- an area keeps using its full ladder ceiling or the 2-round review limit.

Then: report → the owner picks one candidate → grill → decision → spec →
tickets. Record rejected candidates as ADRs so they aren't proposed again.

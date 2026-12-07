# Report formats (to the owner)

Rules: `docs/agents/reporting.md`. The reader is the owner: a capable engineer
who has never seen inside. Lead with the effect in plain terms; give ticket and
PR numbers, branch names, Baton terms and findings only as references, with what
each is. Dated history, one screen, no code.

## Report (end of a request)

Start from `ticket.py report [--spec <n>]`: it prints the factual sections
(Merged, Open work, Waiting on you, Decided without you) from GitHub. Add only
the narrative below; keep its numbers and links.

**Outcome:** <done | partly done | stuck, and what that means for the product>
**What changed:** <effects, in product or pipeline terms>
**Proof:** <each number with what it counts and what produced it>
**Problems hit:** <one line each: "hit X, fixed by Y">
**Decisions needed:** <decision format, or "none">
**Next:** <what happens next, and whether it waits on the owner>

## Stuck report

**Stopped:** <what can't proceed, and what that means for the product>
**Broke:** <the failure: effect, then mechanism>
**Tried:** <each retry step, said as what was done, and what it showed>
**Evidence:** <link to the logs and outputs, each named for what it is>
**Decision needed:** <what I need from you: options and trade-offs, a recommendation ("yes" accepts it), and what happens either way>

## Status ("Where are we?")

**Done:** <effects delivered since the last status, in product terms>
**In progress:** <what's being worked on, by which role, and what it will change>
**Blocked:** <what is blocked by what, in words and what that costs; IDs at the end, each with what it is>
**Waiting on you:** <each decision as a question with what it means for the product, oldest first, with how long it has waited>

## Decision request

**Decision:** <one sentence, in product terms: what is being decided and why it matters>
**Options:** <each with its trade-offs and what it means for the product>
**Recommendation:** <which, and why; "yes" accepts it; what happens either way>

## Paid-run request

**Runs:** <what it runs and why>
**Ready:** <proof: stub runs passing, with the command>
**Expected cost:** <computed from earlier run logs, or "unmeasured">
**Success means:** <the result that counts as success>

## Setup report (after install)

**What you have now:** <the capabilities, in plain terms: who plans, builds and reviews (each role's harness, model and effort), how a change is proved, how you're told things, and what was proved to work>
**What I couldn't do, and why:** <each item with what it means for the work; "nothing" if none>
**What I need from you:** <merge the setup PR (say what's in it), then each owner-only item, each with exactly how: the command or the click; with no headless role to smoke-test, confirm the first orchestrator session's `check --quick` shows the guard OK; while `CODING_STANDARDS.md` is empty, reviews give only advisory smells: say they add rules or accept that>
**Next:** Merge the setup PR first, then in the fresh session opened by the line below, type `/bt-think <your idea>`; the README's flow covers the rest.
open a fresh interactive session as orchestrator: AGENT_SIGNATURE=orchestrator PATH="<guard dir>:$PATH" <interactive launch line>

## Filled example

```
Outcome: done; the planner emits one chapter per story unit.
What changed: chapter counts are now derived from the unit list, so no stage-3
gate run can be short by a fixed count.
Proof: python3 -m unittest tests/test_chapters.py → Ran 41 tests in 0.31s; OK
Problems hit: the first cut used the draft unit count; fixed by reading the
committed list (attempts recorded with `ticket.py tried 42`).
Decisions needed: none.
Next: review PR #42; no owner action until the batch lands.
```

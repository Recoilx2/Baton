---
name: bt-diagnosing-bugs
description: Diagnosis loop for hard bugs and performance regressions; finds the root cause, says whether the fix is a patch or a root fix, and whether the spec or rule itself is wrong. Use when asked to "diagnose" or "debug this"; when something is broken, throwing, failing or slow; at step 3 of the failure ladder (docs/agents/steps/failure-ladder.md), usually as a subagent; and at step 1 of a bug ticket (docs/agents/steps/bugs.md).
---
<!-- Derived from mattpocock/skills skills/engineering/diagnosing-bugs/SKILL.md (computedHash 87c78ae966e5), merged with the baton override card, 2026-11-13; rules also adapted from obra/superpowers (MIT), 2026-11-14 and 2026-11-15 (compare with working code, condition polling). Regenerate when upstream changes. 2026-11-21: added a diagnose-only return contract for sub-agents, bounded loop search by the applicable types recorded in tried.md, and left attempt counting to ticket.py tried. -->

# Diagnosing Bugs

A discipline for hard bugs. Skip phases only when explicitly justified.

## Diagnose-only mode

When a caller runs this skill as a sub-agent (from `bt-triage` or a failure-ladder step, for example), diagnose and **return**; don't act. Apply no fixes, post no handoffs, file no tickets and run no `ticket.py` writes. Scratch work stays in `.work/tickets/<n>/` only when the caller gave you a ticket. Return **200 words or fewer**, in this order:

1. **Reproduce:** the one command that goes red, with its redacted output showing the symptom.
2. **Root cause:** the confirmed hypothesis and where the bad value or state starts.
3. **Fix:** patch (stops the symptom) or root fix (removes the cause), and the change you would make.
4. **Spec:** is the spec or rule wrong? Yes or no, with the line you checked.
5. **Evidence:** the loop command and its output, plus the `tried.md` record of what you ruled out.

Follow every phase below up to Phase 4, then stop before Phase 5's fix and Phase 6's cleanup. If the loop search is exhausted, return "stuck" with that record; the caller posts the handoff.

When exploring the codebase, read `GLOSSARY.md` (if it exists) to get a clear mental model of the relevant modules, and check ADRs in the area you're touching.

Debug output, captured artifacts, repro files and throwaway harnesses go in `.work/tickets/<n>/`, never `/tmp` or the current directory.

## Redact

This skill has you show commands, outputs and captured artifacts. **Redact every secret first**: write `<REDACTED>` in its place. Build loops against env vars, so the credential stays in the environment rather than in what you show. Captured artifacts carry auth headers: quote only the lines that carry the signal.

If the redacted output is not enough to diagnose the bug, say so in a stuck handoff (below).

## Three hard rules

- **No fix without a root cause.** A fix the confirmed hypothesis doesn't explain is a guess.
- **Fix where it starts.** Trace the bad value or state back to its origin; never fix only where the error shows.
- **Never repeat a failed fix.** Keep a tried list in `.work/tickets/<n>/tried.md`: what you changed or tried, what you predicted, what happened. Read it before every attempt and copy it into each `Ladder` note. Post every failed fix with `python3 tools/agents/ticket.py tried <n> --file .work/tickets/<n>/tried.md`: the command numbers attempts from the claim, refuses a fourth and prints the stop message. The count comes from that command, not from you — never tally fixes yourself. On the third failure, climb the failure ladder (`steps/failure-ladder.md`); it ends in a stuck handoff after `ladders_per_ticket` ladders. In diagnose-only mode, return the list instead; no `ticket.py` writes.

## Phase 0: Keep the evidence

Before anything else, keep the failing logs and outputs, redacted: in the ticket's `.work/tickets/<n>/` while you work, then in the PR body's Evidence section, or a signed comment for long output (`ticket.py note <n> --file f`). If `docs/agents/project.json` sets `evidence_dir`, commit them to the ticket branch there instead. Evidence kept only in your head gets lost.

## Phase 1: Build a feedback loop

**This is the skill.** Everything else is mechanical. If you have a **tight** pass/fail signal for the bug (one that goes red on _this_ bug), you will find the cause; bisection, hypothesis-testing, and instrumentation all just consume it. If you don't have one, no amount of staring at code will save you.

Work through the loop types below in order. Keep building a loop until one is tight and red-capable, **or until each applicable loop type has been tried and recorded in `.work/tickets/<n>/tried.md`** — then the bug is stuck. That is the bound on effort: try each applicable type once, tighten it, record the result, and stop when they are exhausted. In diagnose-only mode, return "stuck" with that record instead of posting a handoff.

### Ways to construct one, in roughly this order

1. **Failing test** at whatever seam reaches the bug: unit, integration, e2e.
2. **Curl / HTTP script** against a running dev server.
3. **CLI invocation** with a fixture input, diffing stdout against a known-good snapshot.
4. **Headless browser script** (Playwright / Puppeteer) that drives the UI and asserts on DOM/console/network.
5. **Replay a captured trace.** Save a real network request / payload / event log to `.work/tickets/<n>/`; replay it through the code path in isolation.
6. **Throwaway harness.** Spin up a minimal subset of the system (one service, mocked deps) that exercises the bug code path with a single function call.
7. **Property / fuzz loop.** If the bug is "sometimes wrong output", run 1000 random inputs and look for the failure mode.
8. **Bisection harness.** If the bug appeared between two known states (commit, dataset, version), automate "boot at state X, check, repeat" so you can `git bisect run` it.
9. **Differential loop.** Run the same input through old-version vs new-version (or two configs) and diff outputs.

Build the right feedback loop, and the bug is 90% fixed.

### Tighten the loop

Treat the loop as a product. Once you have _a_ loop, **tighten** it:

- Can I make it faster? (Cache setup, skip unrelated init, narrow the test scope.)
- Can I make the signal sharper? (Assert on the specific symptom, not "didn't crash".)
- Can I make it more deterministic? (Pin time, seed RNG, isolate filesystem, freeze network.)

A 30-second flaky loop is barely better than no loop; a 2-second deterministic one is tight, a debugging superpower.

### Non-deterministic bugs

The goal is not a clean repro but a **higher reproduction rate**. Loop the trigger 100×, parallelise, add stress, narrow timing windows, inject sleeps. A 50%-flake bug is debuggable; 1% is not, so keep raising the rate until it's debuggable.

### When you genuinely cannot build a loop

Stop and post a stuck handoff: `python3 tools/agents/ticket.py handoff <n> --file .work/tickets/<n>/handoff.md`, from `docs/agents/templates/handoff.md`, with Status `stuck`. List what you tried. Under Questions, ask the owner for what would unblock it: (a) access to whatever environment reproduces it, (b) a redacted captured artifact (HAR file, log dump, core dump, screen recording with timestamps), or (c) permission to add temporary production instrumentation. Do **not** proceed to hypothesise without a loop.

A loop that fakes the cause you suspect (a mock that returns the short read, timeout or corrupt byte you have in mind) is not a loop: it proves your hypothesis, not the bug. Mock what surrounds the bug, never the fault itself. If the real trigger needs something you don't have here (another OS, a network share, a device, the reporter's file), you cannot build a loop: hand off stuck.

### Completion criterion: a tight loop that goes red

Phase 1 is done when the loop is **tight** and **red-capable**: you can name **one command** (a script path, a test invocation, a curl) that you have **already run at least once** (show the invocation and its output, redacted), and that is:

- [ ] **Red-capable**: it drives the actual bug code path and asserts the **reported symptom**, so it can go red on this bug and green once fixed. Not "runs without erroring"; it must be able to _catch this specific bug_.
- [ ] **Deterministic**: same verdict every run (flaky bugs: a pinned, high reproduction rate, per above).
- [ ] **Fast**: seconds, not minutes.
- [ ] **Agent-runnable**: you can run it unattended, with no human in the loop.

If you catch yourself reading code to build a theory before this command exists, **stop: jumping straight to a hypothesis is the exact failure this skill prevents.** No red-capable command, no Phase 2.

## Phase 2: Reproduce + minimise

Run the loop. Watch it go red as the bug appears.

Confirm:

- [ ] The loop produces the failure mode that was **reported**, not a different failure that happens to be nearby. Wrong bug = wrong fix.
- [ ] The failure is reproducible across multiple runs (or, for non-deterministic bugs, reproducible at a high enough rate to debug against).
- [ ] You have captured the exact symptom (error message, wrong output, slow timing) so later phases can verify the fix actually addresses it.

### Minimise

Once it's red, shrink the repro to the **smallest scenario that still goes red**. Cut inputs, callers, config, data, and steps **one at a time**, re-running the loop after each cut, and keep only what's load-bearing for the failure.

Why bother: a minimal repro shrinks the hypothesis space in Phase 3 (fewer moving parts left to suspect) and becomes the clean regression test in Phase 5.

Done when **every remaining element is load-bearing**: removing any one of them makes the loop go green.

Do not proceed until you have reproduced **and** minimised.

## Compare

Before hypothesising, find similar code that works (another caller, a sibling module, the previous version) and list every difference from the failing path, however small. Check recent changes (`git log`, `git diff`) in that area.

## Phase 3: Hypothesise

Generate **3–5 ranked hypotheses** before testing any of them. Single-hypothesis generation anchors on the first plausible idea.

Each hypothesis must be **falsifiable**: state the prediction it makes.

> Format: "If <X> is the cause, then <changing Y> will make the bug disappear / <changing Z> will make it worse."

If you cannot state the prediction, the hypothesis is a vibe: discard or sharpen it.

**Show the ranked list to your caller before testing.** They often have domain knowledge that re-ranks instantly ("we just deployed a change to #3"), or know hypotheses they've already ruled out. Cheap checkpoint, big time saver. Don't block on it; proceed with your ranking if no one answers.

## Phase 4: Instrument

Each probe must map to a specific prediction from Phase 3. **Change one variable at a time.**

Tool preference:

1. **Debugger / REPL inspection** if the env supports it. One breakpoint beats ten logs.
2. **Targeted logs** at the boundaries that distinguish hypotheses.
3. Never "log everything and grep".

**Tag every debug log** with a unique prefix, e.g. `[DEBUG-a4f2]`. Cleanup at the end becomes a single grep. Untagged logs survive; tagged logs die.

**Perf branch.** For performance regressions, logs are usually wrong. Instead: establish a baseline measurement (timing harness, `performance.now()`, profiler, query plan), then bisect. Measure first, fix second.

## Phase 5: Fix + regression test

If the spec or rule itself is wrong, stop here: post a stuck handoff and file a decision ticket on `docs/agents/templates/decision.md` (`python3 tools/agents/ticket.py new --title T --file <body> --from <n>`). Never fix code around a wrong rule.

Write the regression test **before the fix**, but only if there is a **correct seam** for it.

A correct seam is one where the test exercises the **real bug pattern** as it occurs at the call site. If the only available seam is too shallow (single-caller test when the bug needs multiple callers, unit test that can't replicate the chain that triggered the bug), a regression test there gives false confidence.

**If no correct seam exists, that itself is the finding.** The codebase architecture is preventing the bug from being locked down. Post a stuck handoff that names the missing seam; it is a trigger for `docs/agents/steps/architecture.md`, which the orchestrator proposes to the owner.

If a correct seam exists:

1. Turn the minimised repro into a failing test at that seam. Wait on a condition (poll until it holds, with a timeout), never on an arbitrary sleep, in the test and in the fix.
2. Watch it fail. If you forced the red by mutating code or a fixture, `diff` against a pristine copy to prove the mutation landed before you trust it.
3. Apply the fix.
4. Watch it pass.
5. Re-run the Phase 1 feedback loop against the original (un-minimised) scenario.

## Phase 6: Cleanup + result

Required before declaring done:

- [ ] Original repro no longer reproduces (re-run the Phase 1 loop)
- [ ] Regression test passes
- [ ] All `[DEBUG-...]` instrumentation removed (`grep` the prefix)
- [ ] Throwaway prototypes deleted, or kept only in `.work/tickets/<n>/`
- [ ] The hypothesis that turned out correct is stated in the commit / PR message, so the next debugger learns

Then state the result, in the PR or handoff:

- **Root cause:** the hypothesis that held, with the loop command and its output.
- **Fix kind:** a patch (stops this symptom) or a root fix (removes the cause).
- **Spec or rule wrong?** Yes or no, and the spec or ADR line you checked it against.

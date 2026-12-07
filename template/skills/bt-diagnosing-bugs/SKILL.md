---
name: bt-diagnosing-bugs
description: "Diagnosis loop for hard bugs and performance regressions: finds the root cause, says whether the fix is a patch or a root fix, and whether the spec is wrong. Use when asked to \"diagnose\" or \"debug this\", when something is broken, failing or slow, when a ticket's fixes keep failing, and at the start of a bug ticket."
---
<!-- Derived from mattpocock/skills skills/engineering/diagnosing-bugs/SKILL.md; rules also adapted from obra/superpowers (MIT) systematic-debugging. Now a Baton fork. -->

# Diagnosing Bugs

Skip phases only with a stated reason. Read `GLOSSARY.md` (if any) and the area's ADRs first.

**As a fresh sub-agent**, diagnose through Phase 4 and **return**; fix nothing, write nothing to the tracker. In **200 words or fewer**:

1. **Reproduce:** the one command that goes red, with redacted output.
2. **Root cause:** the confirmed hypothesis and where the bad value or state starts.
3. **Fix:** patch (stops the symptom) or root fix (removes the cause), and the change you'd make.
4. **Spec:** is the spec or rule wrong? Yes or no, with the line you checked.
5. **Evidence:** the loop and its output, plus `tried.md`, what you ruled out.

No sub-agents? Run the phases inline, same five answers.

## Rules

- **No fix without a root cause.** A fix the confirmed hypothesis doesn't explain is a guess.
- **Never repeat a failed fix.** Keep `tried.md` (what you changed, predicted, saw) and read it, plus any earlier `Ladder` notes on the ticket, before every attempt. The claimant records each attempt with `python3 tools/agents/ticket.py tried <n> --file <f>`.
- **Three failed fixes start a ladder.** `tried` then says so: post a `Ladder` note (`ticket.py note <n> --keyword Ladder --file <what failed, fixes tried>`) and diagnose again in a fresh sub-agent briefed with the hard role's model and effort (`roles.implementer.hard` in `docs/agents/project.json`); the ticket now runs at the hard role. A failure your own fix caused is the same failure. The note refuses once the ticket's ladders are used: hand off stuck. Fixed means the exact check that failed now passes, output shown.
- **Stop at once, stuck**, when the spec or rule is wrong (also file a decision ticket; never code around it), no loop that reproduces it can be built (stuck only once every applicable loop type is tried, or when the trigger needs another OS or device), or the code has no testable place (name the missing seam).
- **Redact every secret** you show (`<REDACTED>`); build loops against env vars; quote only signal lines. If redacted output can't diagnose it, say stuck.

Without `tools/agents/ticket.py`, keep `tried.md` and notes under `.scratch/`.

## Phase 0: Keep the evidence

Save failing logs and outputs, redacted, in `.work/tickets/<n>/` (or the project's `evidence_dir`).

## Phase 1: Build a feedback loop

**This is the skill.** Given a tight pass/fail signal that goes red on _this_ bug, bisection, hypotheses and instrumentation just consume it; without one, staring at code won't help.

Options, roughly in order: a failing test at any seam that reaches the bug; a curl script; a CLI run on a fixture diffed against a snapshot; a headless browser script; a replayed captured trace; a throwaway harness around a minimal slice; a fuzz loop; `git bisect run`; a differential loop (old against new).

**Tighten it:** faster, sharper (assert the specific symptom, not "didn't crash"), more deterministic (pin time, seed RNG, isolate the filesystem). **Non-deterministic bugs:** raise the reproduction rate (loop 100×, add stress, narrow timing windows); 50% is debuggable, 1% isn't.

**No loop possible:** stuck. List what you tried and ask for an environment that reproduces it, a redacted captured artifact (HAR, log, core dump) or permission for temporary production instrumentation. A loop that fakes the suspected cause (a mock returning the short read you have in mind) proves your hypothesis, not the bug: mock what surrounds the fault, never the fault.

**Done** when one command, already run once (show invocation and output), is **red-capable** (drives the real code path, asserts the **user's exact symptom**, goes green once fixed), **deterministic**, **fast** and **agent-runnable**. Theorising from code before it exists is the exact failure this skill prevents.

## Phase 2: Reproduce and minimise

Watch the loop go red, showing the failure the **user** described, not a nearby one, with the exact symptom captured. Then shrink to the smallest scenario that still goes red: cut inputs, callers, config, data and steps one at a time, re-running each time, until removing anything turns it green. That shrinks the hypothesis space and becomes the regression test.

**Compare:** find similar code that works (another caller, a sibling, the previous version), list every difference from the failing path, and check recent changes there.

## Phase 3: Hypothesise

Write **3-5 ranked, falsifiable hypotheses** before testing any: "If <X> is the cause, changing <Y> makes the bug disappear." No prediction means a vibe: sharpen or drop it. Show the list to your caller first, since they may re-rank it; don't block on an answer.

## Phase 4: Instrument

Each probe maps to one prediction; change one variable at a time. Prefer a debugger or REPL, then targeted logs; never "log everything and grep". Tag every debug log with a unique prefix (`[DEBUG-a4f2]`) so cleanup is one grep. For performance, logs are usually wrong: measure a baseline (profiler, query plan), then bisect.

## Phase 5: Fix and regression test

Write the regression test **before the fix**, at a **correct seam**: one where the test exercises the real bug pattern as it occurs at the call site. A too-shallow seam gives false confidence; if no correct seam exists, that is the finding. Stuck, naming it.

1. Turn the minimised repro into a failing test there. Poll on a condition, never an arbitrary sleep.
2. Watch it fail. If you forced the red by mutating code or a fixture, `diff` against a pristine copy to prove the mutation landed.
3. Fix where the bad value or state starts, not where the error shows; watch it pass.
4. Re-run the Phase 1 loop on the original scenario.
5. Undo the fix once, watch it go red, restore it.

## Phase 6: Cleanup and result

Before done: the original repro is gone; the regression test passes; no `[DEBUG-...]` remains (`grep`); throwaways are deleted; the correct hypothesis is in the commit or PR message. State the root cause, patch or root fix, and whether the spec or rule is wrong; if so, stop.

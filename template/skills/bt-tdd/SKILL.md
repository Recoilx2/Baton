---
name: bt-tdd
description: Test-driven development, red → green: committed tests at the ticket's agreed seams, throwaway reproductions at any seam that reaches the bug. Use whenever building a ticket or fixing a bug test-first, when someone mentions "red-green-refactor" or TDD, or when writing integration tests.
---
<!-- Derived from mattpocock/skills skills/engineering/tdd/SKILL.md; anti-patterns and loop rules adapted from obra/superpowers (MIT) test-driven-development. Now a Baton fork. -->

# Test-Driven Development

The red → green loop, plus what makes its tests worth keeping. Name tests in the language of `GLOSSARY.md` (if any).

## What a good test is

It verifies behaviour through public interfaces, not implementation, and reads like a specification ("user can checkout with valid cart"). Code can change entirely; the test shouldn't. Verify through the interface (`createUser`, then `getUser(id)`), never a side channel (querying the database).

**Mock at system boundaries only**: external APIs, time and randomness, sometimes the database or file system. Never your own modules. Inject boundary dependencies, and prefer one function per external operation over a generic fetcher, so each mock returns one shape.

## Seams: where tests go

A **seam** is the public boundary where you observe behaviour without reaching inside. Tests live at seams.

**Committed tests go at the agreed seams**: those in the spec's Testing Decisions and the ticket's Behaviour and Verify sections. Before committing a test, write down which seam it tests.

**Throwaway tests may use any seam while you work.** A reproduction may start wherever gives the fastest red (unit, e2e, a temporary script). Fix the bug, move the regression test to the agreed seam, delete the throwaway before commit. If the bug can't be reproduced at the agreed seam, that missing seam is itself a finding: propose one, with what it catches and what it misses. A new committed seam changes the spec's Testing Decisions, so it is the owner's call.

If the interface's shape is in question, `bt-codebase-design` has the vocabulary.

## Anti-patterns

- **Implementation-coupled**: mocks internal collaborators, tests private methods, asserts call counts or order, or verifies through a side channel. Tell: it breaks on refactors that change no behaviour.
- **Tautological**: the assertion recomputes the expected value the way the code does, so it passes by construction. Expected values come from an independent source: a known literal, a worked example, the spec.
- **Horizontal slicing**: all tests first, then all code. Bulk tests verify _imagined_ behaviour. Work in **vertical slices**: one test → one implementation → repeat, each a **tracer bullet** shaped by the last cycle.
- **Asserting on a mock**: it passes when present and fails when absent. Assert the real component, or unmock it.
- **Test-only methods in production classes**: put them in test utilities.
- **Partial mocks**: mirror the real data completely, or the test passes while integration breaks on a missing field.
- **Change detectors**: a test only an intentional decision can fail (a constant's value, exact wording) sleeps through bugs. Test the behaviour that depends on the decision.
- **No named break**: before writing the body, name the production change that would fail it. Can't? Redesign around observable behaviour.

## Rules of the loop

- **Red before green.** Write the failing test first, then only enough code to pass it. No speculative features.
- **Watch it fail for the right reason.** Run it and read the output. It must fail (not error) because the behaviour is missing, not from a typo or bad setup. An error: fix it and re-run. Passes at once: it tests something that already works, so fix the test, not the code. Put the red run in the PR (`Red run:`, see bt-pr).
- **Assert the exact result**, not just that something happened (no error, non-empty output).
- **Break it once.** After green, break the line the test covers, confirm it fails, restore the line.
- **Try the awkward inputs**: empty, missing, malformed, boundary values, paths with spaces.
- **Green means the whole suite.** Run the project's verify command, not just the new test. Other tests must pass and the output must be clean: new warnings fail.
- **Refactor while green, no new behaviour**, as the last step of each cycle: remove duplication, improve names. Anything beyond the code this ticket touches is out of scope.

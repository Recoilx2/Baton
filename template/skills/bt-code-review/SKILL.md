---
name: bt-code-review
description: "Review a branch or PR against its base in four sections: Standards, Spec, Fit and Proof, by fresh sub-agents or inline. Use for a `needs-review` PR, the self-check after committing a ticket, a batch or integration branch, or any review request."
---
<!-- Derived from mattpocock/skills skills/engineering/code-review/SKILL.md; rules also adapted from obra/superpowers (MIT) requesting-code-review. Now a Baton fork. -->

# Code review

Review the diff between `HEAD` and a fixed point in four separate sections, so one can't mask another: **Standards** (the repo's rules), **Spec** (what was asked), **Fit** (the codebase it landed in), **Proof** (would the tests notice if it were wrong).

## Severity and citing

**Critical**: broken functionality, a missing requirement, a security hole, data loss. **Important**: wrong edge-case behaviour, a copy of code that already exists, a swallowed error, a test that asserts nothing, a broken pattern. **Minor**: naming, style, small leftovers. Not everything is Critical. Minor findings never block an approval and never become a fix ticket: a fix ticket is for a Critical or Important finding.

A finding counts only if it cites a rule (file and rule), a spec line, a reproduced failure (the exact command and its output), or, in Fit, the existing code (`file:line`). Smells are advisory.

## Run it

1. **Pin the fixed point.** PR review: the PR base, with the spec being the issue in `Closes #<n>`. Self-check: the branch the ticket was cut from, spec = the ticket. Batch or integration: the target's branch point, each ticket in it. Confirm the ref resolves and the diff is non-empty. The diff is `git diff origin/<base>...HEAD` (three dots, against the merge base); files the base brought in aren't the change. No spec: Spec reports "no spec available".
2. **Brief a fresh reviewer.** Whoever briefed the work never reviews it. Give a fresh sub-agent (or a fresh session with no memory of the work): the diff file, the ticket or spec body pasted in, the base ref, a scratch worktree of the PR head (it runs the product on its own inputs; the implementer's probes alone aren't evidence), and a findings path under `.work/`. For a bug, also the handoff's reproduce command. It runs the four sections inline, one after another, writes only the findings file, records its verdict on a PR (`ticket.py review <pr> start`, then `approved --head <sha> --file <findings>` or `changes --file <findings>`), starts no agents, and replies with the verify result and the `Revert check:` line. Every round reviews the latest commit in full.
3. **Aggregate** under `## Standards`, `## Spec`, `## Fit`, `## Proof`, each ranked by severity, advisory smells last, keeping Spec's **Declined to judge** line. Don't merge or rerank across sections. End with one line: findings per section and the worst in each. List Minor and advisory findings under `## Carried forward`: they go in the review comment and on to the final branch review, never dropped.
4. **Hand back.** The caller acts on cited findings only. A bug found outside the PR becomes a ticket (`python3 tools/agents/ticket.py new --from <pr>`), never a comment. Without `tools/agents/ticket.py`, write findings under `.scratch/` and file with plain git or the tracker.

## Standards

Skip what tooling already enforces (linters, type checks, formatters). Cite each violation of `CODING_STANDARDS.md` (a repo rule always wins over the baseline), as `file:line — finding — rule — severity`. Also name any baseline smell you spot, quoting the hunk, as a labelled heuristic ("possible Feature Envy"), always **advisory**: Mysterious Name, Duplicated Code (repeats inside the diff; a copy of existing code is a Fit **Reuse** finding), Feature Envy, Data Clumps, Primitive Obsession, Repeated Switches, Shotgun Surgery, Divergent Change, Message Chains, Middle Man, Refused Bequest (Fowler, _Refactoring_ ch. 3), each with its usual fix.

## Spec

Does the diff faithfully implement the issue? Report requirements missing, partial or wrong; behaviour nobody asked for (extra features, options, files); dependencies the ticket doesn't call for. What a reasonable user would expect is a requirement; spec silence isn't permission to skip it. Check a "nothing else changed" criterion with the three-dot diff. Quote the spec line (or the reproducing command and output), then end with `**Declined to judge**: what you set aside, and why`.

## Fit

Inspect code outside the diff only to test a concrete risk you can name.

- **Reuse**: the change re-implements something that exists. Search by domain concept, not just name; record where you looked; cite the existing `file:line`.
- **Drift**: it departs from a pattern in the surrounding code (naming, errors, structure, tests); cite a working example.
- **Leftovers**: code the change made dead, unused parameters, `[DEBUG-` lines, and speculative generality (abstraction or hooks for needs the spec doesn't have). Overbuilding beyond the ticket is a finding: cite its Behaviour or Out of scope.
- **Dependencies**: when a manifest changes, open each URL under `## Dependencies` and confirm the package exists and is maintained; a made-up name is Critical.

## Proof

Run things; don't infer.

- **Revert check.** Run `python3 tools/agents/job.py revert-check <pr>` (no PR yet: `--base origin/<base> --head HEAD`); it starts a job named `revert-check-<pr>` (`revert-check-<head ref>` with `--head`), so `job.py wait revert-check-<pr> --max 100s` (repeat), `job.py tail revert-check-<pr> -n 40`. If it says that PR's job is already running, the other reviewer started it: wait on that name and use the result. It restores the base's changed non-test files, runs verify, prints a `Revert check:` line. Paste the exact line it printed; FAILED is Important; inconclusive (didn't build or run): check the PR's `Red run:`. If it can't run at all, do it by hand (`git checkout origin/<base> -- <source files>`, run the new tests: they must fail, then `git checkout HEAD -- .`) and write `Revert check: inconclusive (<command and result>)`. No tests changed: `Revert check: n/a (<why>)`, but never for a deletion: ask for a committed test that fails when it is reverted (Important).
- **Right reason, specific outcome.** A test must fail on its assertion, not a crash or timeout, and the PR's `Red run:` must show an assertion failing, not a build error; one that only checks something happened (any warning, any non-empty result) can pass for the wrong reason: Important.
- **Entry point.** Each acceptance criterion needs a test through the user's real entry point, not only a unit test of a helper it calls; one without is Important.
- **Mocks.** Name what each new mock replaces. Replacing the code under test, or asserting on the mock, proves nothing: Important. A bug-fix mock that injects the very fault being cured (a short read, a timeout) proves the hypothesis, not the bug: Critical, "unreproduced".
- **Reproduction** (bugs). Run the handoff's command; it must go red on the base through the real path. A trigger this machine lacks (another OS, a device) makes the fix a guess: Critical.
- **Boundaries.** Run the product on inputs the change could break (stdin, an empty file, malformed input, the error path), quoting command and output. A regression is Critical.
- **Test-only code** in production files: Important.

Format: the `Revert check:` line, cited findings worst first, then `Probes:` (each command and a line of its result).

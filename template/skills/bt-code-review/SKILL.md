---
name: bt-code-review
description: "Two-axis review of a branch or PR against its base branch: Standards (does the code follow CODING_STANDARDS.md?) and Spec (does it do what the issue in `Closes #<n>` asked?). Runs both axes in parallel subagents (inline, one after the other, when already inside a subagent) and reports them side by side, ranked by severity. Use when reviewing a `needs-review` PR (docs/agents/steps/review.md), as the implementer's self-check after committing (docs/agents/steps/build.md step 6), when reviewing a whole batch or integration branch, or when asked to \"review\" a branch, PR or work in progress."
---
<!-- Derived from mattpocock/skills skills/engineering/code-review/SKILL.md (computedHash ce86b40a3d16), merged with the baton override card, 2026-11-13; rules also adapted from obra/superpowers (MIT), 2026-11-14. Regenerate when upstream changes. -->

Two-axis review of the diff between `HEAD` and the PR's base branch:

- **Standards**: does the code conform to `CODING_STANDARDS.md`?
- **Spec**: does the code faithfully implement the issue the PR closes?

Both axes run as **parallel sub-agents** so they don't pollute each other's context, then this skill aggregates their findings. Start every sub-agent with a fresh context window.

**A sub-agent never starts sub-agents.** If you are running inside one (the implementer's self-check), run both axes yourself, inline and one after the other, in your own context, using the same briefs as below; do the Standards axis first, and judge the Spec axis from the ticket and diff, not from your memory of building it.

The issue tracker is GitHub Issues via `gh` (`docs/agents/issue-tracker.md`). If the setup looks missing, run `python3 tools/agents/setup.py check`.

## Process

### 1. Pin the fixed point

The fixed point is the PR's base branch: `gh pr view <pr> --json baseRefName`. Before the PR exists (the self-check in `docs/agents/steps/build.md`), it is the branch the ticket was cut from. For a whole batch, it is the target's branch point.

Fetch it, then capture the diff command once: `git diff origin/<base>...HEAD` (three-dot, so the comparison is against the merge-base). Also note the list of commits via `git log origin/<base>..HEAD --oneline`.

Before going further, confirm the fixed point resolves (`git rev-parse origin/<base>`) and the diff is non-empty. A bad ref or empty diff should fail here, not inside two parallel sub-agents.

### 2. Identify the spec source

The spec is the issue in the PR body's `Closes #<n>` line (`gh pr view <pr> --json body`, then `gh issue view <n>`). Before the PR exists, it is the ticket you are building. For a whole batch, it is each ticket in the batch.

If there is no `Closes #<n>`, the **Spec** sub-agent skips and reports "no spec available".

### 3. Identify the standards source

The standards file is `CODING_STANDARDS.md` at the repo root.

On top of it, the Standards axis carries the **smell baseline** below: a fixed set of Fowler code smells (_Refactoring_, ch.3). Smells are **advisory**: only findings that cite a rule or a spec line count. Two rules bind the baseline:

- **The repo overrides.** A rule in `CODING_STANDARDS.md` always wins; where it endorses something the baseline would flag, suppress the smell.
- **Always a judgement call.** Each smell is a labelled heuristic ("possible Feature Envy"), never a hard violation. Like any standard here, skip anything tooling already enforces.

Each smell reads *what it is* → *how to fix*; match it against the diff:

- **Mysterious Name**: a function, variable, or type whose name doesn't reveal what it does or holds. → rename it; if no honest name comes, the design's murky.
- **Duplicated Code**: the same logic shape appears in more than one hunk or file in the change. → extract the shared shape, call it from both.
- **Feature Envy**: a method that reaches into another object's data more than its own. → move the method onto the data it envies.
- **Data Clumps**: the same few fields or params keep travelling together (a type wanting to be born). → bundle them into one type, pass that.
- **Primitive Obsession**: a primitive or string standing in for a domain concept that deserves its own type. → give the concept its own small type.
- **Repeated Switches**: the same `switch`/`if`-cascade on the same type recurs across the change. → replace with polymorphism, or one map both sites share.
- **Shotgun Surgery**: one logical change forces scattered edits across many files in the diff. → gather what changes together into one module.
- **Divergent Change**: one file or module is edited for several unrelated reasons. → split so each module changes for one reason.
- **Speculative Generality**: abstraction, parameters, or hooks added for needs the spec doesn't have. → delete it; inline back until a real need shows.
- **Message Chains**: long `a.b().c().d()` navigation the caller shouldn't depend on. → hide the walk behind one method on the first object.
- **Middle Man**: a class or function that mostly just delegates onward. → cut it, call the real target direct.
- **Refused Bequest**: a subclass or implementer that ignores or overrides most of what it inherits. → drop the inheritance, use composition.

### 4. Spawn both sub-agents in parallel (or run both inline, inside a sub-agent)

Issue both sub-agent calls together, in the foreground, and aggregate the reports they return.

**Standards sub-agent prompt** should include:

- The full diff command and commit list.
- The path to `CODING_STANDARDS.md`, **plus the smell baseline from step 3** pasted in full (the sub-agent has no other access to it).
- The brief: "Perform this review yourself, directly: don't invoke bt-code-review or any other review skill, and don't start more agents. Don't change any files. Report, per file/hunk where relevant, (a) every place the diff violates `CODING_STANDARDS.md`: cite the rule (file + the rule); and (b) any baseline smell you spot: name it and quote the hunk, marked advisory. Only (a) counts as a finding; a `CODING_STANDARDS.md` rule overrides the baseline. Rank (a) by severity, worst first. Skip anything tooling enforces. Under 400 words."

**Spec sub-agent prompt** should include:

- The diff command and commit list.
- The fetched contents of the spec issue.
- The brief: "Perform this review yourself, directly: don't invoke bt-code-review or any other review skill, and don't start more agents. Don't change any files. Report: (a) requirements the spec asked for that are missing or partial; (b) behaviour in the diff that wasn't asked for (scope creep; the spec's silence isn't permission); (c) requirements that look implemented but where the implementation looks wrong; (d) new or changed dependencies the ticket doesn't call for. Quote the spec line for each finding; a finding without one doesn't count. Rank by severity, worst first. End with **Declined to judge**: anything you set aside, and why. Under 400 words."

If the spec is missing, skip the Spec sub-agent and note this in the final report.

### 5. Aggregate

Present the two reports under `## Standards` and `## Spec` headings, verbatim or lightly cleaned, each ranked by severity within its axis, with advisory smells listed after the cited findings. Do **not** merge findings or rank across axes, because the two axes are deliberately separate (see _Why two axes_).

End with a one-line summary: cited findings per axis, and the worst issue _within each axis_ (if any). Don't pick a single winner across axes: that's the reranking the separation exists to prevent.

Write the report to `.work/tickets/<n>/findings.md`.

### 6. File the outcome

- **Reviewing a PR** (`docs/agents/steps/review.md`): cited findings → `python3 tools/agents/ticket.py review <pr> changes --file .work/tickets/<n>/findings.md`. A clean result follows that step file's approve and merge.
- **Self-check** (`docs/agents/steps/build.md`): act only on the cited findings; smells stay advisory.
- **Bugs outside the PR**, on either path → `python3 tools/agents/ticket.py new --title T --file <body> --from <pr>` on the bug template, never a comment.

## Why two axes

A change can pass one axis and fail the other:

- Code that follows every standard but implements the wrong thing → **Standards pass, Spec fail.**
- Code that does exactly what the issue asked but breaks the project's conventions → **Spec pass, Standards fail.**

Reporting them separately stops one axis from masking the other.

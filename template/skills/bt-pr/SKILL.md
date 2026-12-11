---
name: bt-pr
description: "Write and open a pull request body from docs/agents/templates/pr.md. Use whenever opening or rewriting a PR: each ticket PR, a batch or integration PR, the PR to main, or when asked for a PR description."
---
<!-- Derived from mattpocock/skills skills/engineering/pr/SKILL.md; the Summary's menu of visuals comes from Dex Horthy's show-me skill (humanlayer, https://github.com/humanlayer/humanlayer), copied in so standalone installs have no dependency. Now a Baton fork. -->

Write the PR body on `docs/agents/templates/pr.md`, the only format: keep its header lines, sections and signature. Skip preambles and keep prose brief; use the domain language of `GLOSSARY.md`.

**Closes or Part of.** A ticket PR into its spec's branch says `Closes #<ticket>`. A PR from a `spec/*` or `batch/*` branch, which closes no ticket, says `Part of #<spec>`. Without `tools/agents/ticket.py` the header lines are optional.

**Probes.** The command you ran and its result, on one line; it becomes the merge commit's body. After the base is merged in, re-run it and update the line.

## Summary

Pick the smallest view that makes the key point clear, placed beside the short text it supports. Keep only the calls, files, props, states and boundaries the reviewer needs. Use one or several; rarely all.

- logic: pseudocode
- runtime control flow: a call tree
- UI structure: a component tree with the state and module boundaries that matter
- file responsibility or a broad refactor: a shallow file tree with a `#` comment per entry
- component interaction or data flow: Mermaid (`sequenceDiagram`)
- what changes, where the surrounding shape already exists: a `diff` of the tree, call stack or control flow
- most of it new, or ownership and order matter: the whole block

## Evidence

Concrete proof the change works: **paste the command and its trimmed real output, red then green**, the failing run before the fix, then the same command passing after it. The body's `Red run:` line (required when a ticket PR changes test files; a batch or spec PR's tickets carried theirs) holds the red's assertion message, or `n/a (why)`. The green is the verify command's own output, unfiltered (for a long suite, the `job.py wait` receipt line); trim the red to the lines that carry the signal. Never retype, invent, or turn output into pseudocode. For a bug fix, include the revert-and-fail run. "Tests are green" alone isn't evidence.

## Merge Danger

**Door:** a two-way door can be walked back; a PR that is cheap to roll back is lower risk. Destructive or hard-to-reverse changes (data, public interfaces, dependencies) are one-way doors. **Blast radius:** what the change reaches, such as layout shift, breakage for consumers, or mobile responsiveness. Consider all possibilities.

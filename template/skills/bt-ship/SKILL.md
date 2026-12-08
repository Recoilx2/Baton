---
name: bt-ship
description: "Owner command: ship the work to main. Final review of the whole branch, a demo, a pull request, and the owner's go-ahead."
disable-model-invocation: true
---
<!-- Baton's own owner command, 2026-12-07. -->

Ship a spec's integration branch into `main`. Every ticket has already landed on it.

1. **Bring `main` in** with `git merge origin/main`, never a rebase, so landed commits stay findable. Run verify; the final review should see the merged result.
2. **Final review** by a fresh reviewer (`roles.reviewer`, as in `bt-work`) on the most capable model available: `bt-code-review` over the whole branch against the spec, for problems that only appear when tickets interact. Feed it every Minor and advisory finding carried forward from the ticket reviews. Its Fit section covers reuse, drift and code the spec superseded.
3. **File what it found** as `cleanup` tickets, one per theme, `Part of` the Small fixes spec (`small_fixes_spec` in `docs/agents/project.json`), `Blocked by: #<this spec>` (`--blocked-by`); with none, this spec stays their parent. An Important finding that changes behaviour is a bug ticket for the owner to rule on, not a cleanup. Only Critical findings block shipping. Close the review out: `python3 tools/agents/ticket.py note <spec> --keyword Cleanup --file <the tickets, or "none found">`.
4. **Demo**: run the real product end to end and report the effect. Add **How it works**: the modules and seams that changed, named in the project's glossary terms, in a few lines, ending "Want me to walk you through the code?"
5. **Open the PR to `main`** with `bt-pr`: `Part of #<spec>` only (never `Closes` a spec) and Merge Danger filled in: can it be undone, how far does it reach. Step 2's reviewer records it: `ticket.py review <pr> start`, `approved --head <sha> --file <review>`.
6. **Ask** the owner to ship it, in `AGENTS.md`'s wording. On a yes, `python3 tools/agents/job.py merge <pr> --owner-go-ahead "<their words>"`, `job.py wait merge --max 100s` (repeat), `tail merge -n 40`.
7. **Propose an architecture survey** of the areas the spec touched (`bt-improve-codebase-architecture`), as its report, not an interruption. Post the `Survey` note when you deliver it (`ticket.py note <spec> --keyword Survey --file <report>`).

**A merged change turns out bad:** a revert PR, never a force-push, with the owner's go-ahead. File a bug carrying the original PR's Merge Danger notes (`bt-fix`).

# Ship (orchestrator)

**"Ship it"** (integration branch into `main`):

1. Bring `main` into the integration branch (`git merge origin/main`; never
   rebase it, so landed tickets' commits stay findable), then verify.
2. Final review of the whole integration branch against the spec, for
   problems that only appear when tickets interact.
3. Demo: run the real product end to end; report the effect.
   The ship report adds **How it works**: the key modules and seams that
   changed, each linked and named in `GLOSSARY.md` terms, in a few lines.
   It ends: "Want me to walk you through the code?"
4. Open the PR to `main` with `Part of #<spec>` (never `Closes` a spec) and
   Merge Danger filled in: can it be undone, and how far does it reach.
5. Post the final review on the PR: `ticket.py review <pr> start`, then
   `approved --file <review>`.
6. Owner says go → `ticket.py merge <pr> --owner-go-ahead "<their words>"`.
   This closes the landed tickets now on `main`.
7. Propose an architecture survey of the areas the spec touched
   (`steps/architecture.md`), delivered as the HTML report, not an
   interruption. The owner picks a candidate before any grilling.

**A merged change on `main` turns out bad:**

1. Revert PR, never a force-push. Needs the owner's go-ahead (it touches
   `main`).
2. A bug ticket carrying the original PR's Merge Danger notes → `steps/bugs.md`.

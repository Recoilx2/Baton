# ADR Format

ADRs live in `docs/adr/` as `0001-slug.md`, `0002-slug.md`, and so on. Create the directory lazily.

```md
# {Short title of the decision}

{1-3 sentences: the context, what we decided, and why.}
```

That is enough; an ADR can be one paragraph. The value is recording *that* a decision was made and *why*.

Optional, only when they add real value:

- **Status** frontmatter (`proposed | accepted | deprecated | superseded by ADR-NNNN`) when decisions are revisited.
- **Considered Options**, when the rejected alternatives are worth remembering.
- **Consequences**, when downstream effects are non-obvious.

## Numbering

Take the number at merge time, not when drafting: right before the branch merges, find the highest number in `docs/adr/` on the branch you're merging into and add one. Renumber the file and any links to it if another branch took that number first.

## What qualifies

Hard to reverse, surprising without context, and a real trade-off. Typically: architectural shape, integration patterns between contexts, technology choices with lock-in, boundary and scope decisions (the explicit no-s), deliberate deviations from the obvious path (manual SQL instead of an ORM), constraints not visible in the code (compliance, partner contracts), and non-obvious rejected alternatives.

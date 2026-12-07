---
name: bt-domain-modeling
description: "Build and sharpen the project's domain model while designing: challenge terms against GLOSSARY.md, stress-test relationships, record terms and ADRs as they land. Use when a term is vague, overloaded or conflicts with the glossary, when writing GLOSSARY.md or an ADR, or when another skill calls for it. Not for merely reading the glossary."
---
<!-- Derived from mattpocock/skills skills/engineering/domain-modeling/SKILL.md; now a Baton fork. -->

# Domain Modeling

The *active* discipline: challenge terms, invent edge-case scenarios, and write the glossary and decisions down the moment they crystallise. (Merely *reading* `GLOSSARY.md` for vocabulary is a habit, not this skill.)

## Files

- `GLOSSARY.md` at the repo root, and ADRs in `docs/adr/NNNN-slug.md`. If `GLOSSARY-MAP.md` exists the repo has several contexts: the map says where each context's `GLOSSARY.md` and `docs/adr/` live; pick the one the topic belongs to.
- Create each file lazily, when the first term or decision lands.
- Commit glossary and ADR changes on the ticket's branch (or the spec's `spec/<n>-…` branch). They reach `main` through a PR, never directly.

## During the session

- **Challenge against the glossary.** When a term conflicts with `GLOSSARY.md`, say so at once: "Your glossary defines 'cancellation' as X, but you seem to mean Y. Which is it?"
- **Sharpen fuzzy language.** Propose a precise canonical term for a vague or overloaded one: "'Account': the Customer or the User?"
- **Stress-test with scenarios.** Invent concrete edge cases that force precision about the boundaries between concepts.
- **Cross-reference the code.** When the owner says how something works, check the code. On a contradiction, surface it: "Your code cancels whole Orders, but you said partial cancellation is possible. Which is right?"
- **Update `GLOSSARY.md` inline**, as each term resolves, in the format of [GLOSSARY-FORMAT.md](./GLOSSARY-FORMAT.md). It holds terms only: no implementation details, no spec, no scratch notes.
- **Respect the ADRs.** When an answer contradicts an existing ADR, say which ADR, and record which one wins: supersede the ADR (below) or drop the new answer.

## ADRs

Offer one only when all three hold: **hard to reverse**, **surprising without context** (a future reader will ask "why on earth?"), and **a real trade-off** (genuine alternatives, chosen for specific reasons). Otherwise skip it. Format: [ADR-FORMAT.md](./ADR-FORMAT.md). Take the number at merge time, so parallel branches don't collide.

## When a decision changes

The code says what the app does; an ADR adds why. When the code moves on from an ADR, write a new ADR for the new decision, list the old approach under its Considered Options ("we did this, and dropped it, because..."), and delete the old ADR; git keeps it. Delete any ADR that fails the bar above.

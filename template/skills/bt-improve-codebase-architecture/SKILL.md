---
name: bt-improve-codebase-architecture
description: "Scan a codebase for deepening opportunities (shallow modules worth deepening), present them as a visual HTML report, then grill the owner through the one they pick. Use once the owner has said go: \"look at the architecture\", code getting hard to change, or after the orchestrator proposed it."
---
<!-- Derived from mattpocock/skills skills/engineering/improve-codebase-architecture/SKILL.md; now a Baton fork. -->

# Improve Codebase Architecture

Surface architectural friction and propose **deepening opportunities**: refactors that turn shallow modules into deep ones, for testability and AI-navigability. Use `bt-codebase-design` for the vocabulary (**module**, **interface**, **depth**, **seam**, **adapter**, **leverage**, **locality**) and its principles (the deletion test, "the interface is the test surface", one adapter is a hypothetical seam, two a real one), exactly, without drifting into "component", "service", "API" or "boundary". `GLOSSARY.md` names the domain and its good seams; ADRs record decisions not to re-litigate.

## When

The grilling needs the owner, so the orchestrator **proposes** the survey and the owner says go; the owner may also ask any time. Triggers are activity, never the calendar:

- after each ship to `main`, surveying the areas the spec touched;
- `ticket.py next` says "Architecture survey due" (`survey_every_merged_tickets` in `project.json`, default 10 ticket PRs merged since the last `Survey` note); post the note with the report: `python3 tools/agents/ticket.py note <spec> --keyword Survey --file <report>`;
- a large spec is about to be planned: aim the survey at it ("how can we make this change easy?") before `bt-to-spec`;
- `bt-diagnosing-bugs` finds no sensible place to test;
- retro finds agents repeatedly struggling in one area.

Deliver the report as an HTML file, not an interruption. Then: report → the owner picks one candidate → grill → decision → spec → refactor tickets, which run in the loop like any other.

## Process

### 1. Explore

**Scope before you scan** (YAGNI): deepening pays off where future change happens. If the owner named a direction, or this is ahead of a large spec, take it and skip the inference. Otherwise read back through `git log --oneline` for hot spots, the files that keep coming up; if changes are scattered, widen the net. Read `GLOSSARY.md` and the area's ADRs first.

Then spawn a fresh sub-agent to walk the codebase organically, noting friction:

- understanding one concept means bouncing between many small modules;
- **shallow** modules, with an interface nearly as complex as the implementation;
- pure functions extracted only for testability, while the real bugs hide in how they're called (no **locality**);
- tightly coupled modules leaking across seams;
- parts that are untested or hard to test through their interface.

Apply the **deletion test** to anything shallow: would deleting it concentrate complexity, or just move it? "Concentrates" is the signal.

### 2. Present candidates

Write the report ([HTML-REPORT.md](HTML-REPORT.md)) to `.work/architecture-review-<date>.html`, open it for the owner and tell them the absolute path. Each candidate: files, problem, solution, benefits in terms of locality and leverage and how tests improve, a before/after diagram, and a strength (`Strong`, `Worth exploring`, `Speculative`); end with a **Top recommendation**. Name the domain with `GLOSSARY.md`'s terms ("the Order intake module", not "the FooBarHandler").

**ADR conflicts:** surface a candidate that contradicts an ADR only when the friction is real enough to reopen it, marked on its card ("contradicts ADR-0007, but worth reopening because…"). Don't list every refactor an ADR forbids, and don't re-propose one an ADR records as rejected.

Do NOT propose interfaces yet. Ask: "Which of these would you like to explore?"

### 3. Grilling loop

With the pick, use `bt-grilling` to walk the decision tree: constraints, dependencies, the deepened module's shape, what sits behind the seam, which tests survive. Use `bt-domain-modeling` as decisions crystallise, committing on a ticket or spec branch, never straight to `main`:

- a deepened module named after a concept not in `GLOSSARY.md`: add the term; sharpen fuzzy terms on the spot;
- the owner rejects a candidate for a **load-bearing** reason, one a future survey would need to avoid re-suggesting it: offer an ADR. Skip ephemeral reasons ("not worth it right now") and self-evident ones;
- to explore alternative interfaces, use `bt-codebase-design` and its design-it-twice sub-agent pattern.

When the grilling lands a decision, carry it on: `bt-to-spec`, then `bt-to-tickets`. Without `tools/agents/ticket.py`, present the report and write the spec under `.scratch/`.

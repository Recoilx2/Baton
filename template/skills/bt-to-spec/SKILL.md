---
name: bt-to-spec
description: "Turn the current conversation (a finished grill, or a resolved wayfinder map) into a spec and file it on the tracker: no interview, just synthesis of what's already been decided. Use when the owner says \"plan it\" or \"write the spec\", when a grill has reached shared understanding on something bigger than one ticket, or when steps/planning.md reaches its spec step. Follow it with bt-to-tickets in the same session."
---
<!-- Derived from mattpocock/skills skills/engineering/to-spec/SKILL.md (computedHash eb934b5eda95), merged with the baton override card, 2026-11-13. Regenerate when upstream changes. 2026-11-21: user stories are one per distinct behaviour, no duplicates, and Children is filled by bt-to-tickets, because every implementer reads the spec so length costs every ticket. -->

This skill takes the current conversation context and codebase understanding and produces a spec. Do NOT interview the owner; just synthesize what you already know.

The issue tracker is described in `docs/agents/issue-tracker.md` and the label vocabulary in `docs/agents/triage-labels.md`. If either is missing, run `python3 tools/agents/setup.py check`.

## Process

1. Explore the repo to understand the current state of the codebase, if you haven't already. Use the vocabulary in `GLOSSARY.md` throughout the spec, and respect any ADRs in `docs/adr/` in the area you're touching.

2. Sketch out the seams at which you're going to test the feature. Existing seams should be preferred to new ones. Use the highest seam possible. If new seams are needed, propose them at the highest point you can. The fewer seams across the codebase, the better - the ideal number is one.

   Before filing, check with the owner that these seams match their expectations: one question in the grill format (`bt-grilling`), with your recommended seams. Write their answer into Testing Decisions.

3. Write the spec from `docs/agents/templates/spec.md`, following the guidance below, into a file in `.work/`. Check it with `python3 tools/agents/ticket.py lint ticket <file>`, then file it with `python3 tools/agents/ticket.py new --title "<title>" --file <file>`, which labels it `spec`. A spec carries `spec` only: it never gets a status label, and is never promoted.

<spec-guidance>

Keep the template's header lines: `Type: spec`, `Part of:` and `Blocked by:`.

## Problem Statement

The problem that the owner is facing, from the owner's perspective.

## Solution

The solution to the problem, from the owner's perspective.

## User Stories

Write **one user story per distinct behaviour; no duplicates**. Every implementer reads the spec, so length costs every ticket: merge repeats into the sharper story and leave behaviours that belong to another spec out. Each user story should be in the format of:

1. As an <actor>, I want a <feature>, so that <benefit>

<user-story-example>
1. As a mobile bank customer, I want to see balance on my accounts, so that I can make better informed decisions about my spending
</user-story-example>

Cover each behaviour once. If two stories describe the same behaviour, keep the one that names the actor, action and benefit most precisely.

## Owner decided

What the owner said in the grill, in their words where you can. Only their answers belong here.

## Agent's calls

Every choice you made that the owner didn't, each marked as your call and why. Never list one as something they agreed to.

## Approaches considered

The two or three approaches weighed, each with a line on why it was chosen or set aside.

## Implementation Decisions

A list of implementation decisions that were made, linking the ADRs that record them. This can include:

- The modules that will be built/modified
- The interfaces of those modules that will be modified
- Technical clarifications from the developer
- Architectural decisions
- Schema changes
- API contracts
- Specific interactions

Do NOT include specific file paths or code snippets. They may end up being outdated very quickly.

Exception: if a prototype produced a snippet that encodes a decision more precisely than prose can (state machine, reducer, schema, type shape), inline it within the relevant decision and note briefly that it came from a prototype. Trim to the decision-rich parts, not a working demo, just the important bits.

## Testing Decisions

The agreed seams: where behaviour is tested. Include:

- A description of what makes a good test (only test external behavior, not implementation details)
- Which modules will be tested
- Prior art for the tests (i.e. similar types of tests in the codebase)

## Children

This section is filled in by `bt-to-tickets` after it publishes the tickets: it replaces the line below with the ticket list. Until then, write exactly: `Pending to-tickets.`

## Acceptance criteria

Checkboxes. Each names its proof: a command, probe or test.

## Out of scope

A description of the things that are out of scope for this spec.

## Further Notes

Any further notes about the feature.

</spec-guidance>

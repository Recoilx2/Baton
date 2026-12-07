---
name: bt-to-spec
description: "Turn the current conversation (a finished grill or resolved wayfinder map) into a spec filed on the tracker: synthesis, no interview. Use when the owner says \"plan it\" or \"write the spec\". Follow with bt-to-tickets in the same session."
---
<!-- Derived from mattpocock/skills skills/engineering/to-spec/SKILL.md; now a Baton fork. -->

Take the current conversation and your understanding of the codebase and produce a spec. Do NOT interview the owner; synthesize what you know.

## Process

1. Explore the repo if you haven't. Use the glossary's vocabulary throughout and respect the ADRs in the area. Where the conversation conflicts with an ADR, push back and say which ADR before writing it down.

2. Sketch the seams at which the feature will be tested. Prefer existing seams, use the highest seam possible, and propose new ones at the highest point you can. Fewer is better; the ideal is one. Check them with the owner in one question in the `bt-grilling` format, with your recommended seams, and write their answer into Testing Decisions.

3. Write the spec on `docs/agents/templates/spec.md` (keep its header lines and sections), following the guidance below, with its verify command named (the one command that proves the work; a new project's spec names the one it will use). File it: `python3 tools/agents/ticket.py new --title … --file <spec file>`. If `tools/agents/ticket.py` doesn't exist, do the equivalent with local files under `.scratch/<feature>/` and plain git.

<spec-guidance>

## Problem Statement

The problem, from the owner's perspective.

## Solution

The solution, from the owner's perspective.

## User Stories

**One user story per distinct behaviour; no duplicates.** Every implementer reads the spec, so length costs every ticket: merge repeats into the sharper story and leave out behaviours that belong to another spec. Format:

1. As an <actor>, I want a <feature>, so that <benefit>

<user-story-example>
1. As a mobile bank customer, I want to see balance on my accounts, so that I can make better informed decisions about my spending
</user-story-example>

## Implementation Decisions

The decisions made, linking the ADRs that record them: modules built or modified, their interfaces, technical clarifications from the owner, architecture, schema changes, API contracts, specific interactions.

No file paths or code snippets; they go stale fast. Exception: a prototype's snippet that encodes a decision more precisely than prose (state machine, reducer, schema, type shape) may go inline in the relevant decision, trimmed to the decision-rich part and marked as from a prototype.

## Testing Decisions

The agreed seams: where behaviour is tested. Include what makes a good test (external behaviour, not implementation details), which modules are tested, prior art in the codebase, and the verify command.

## Out of scope

What this spec does not cover.

## Further Notes

Anything else.

</spec-guidance>

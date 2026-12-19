---
name: bt-to-spec
description: "Turn the current conversation (a finished grill or resolved wayfinder map) into a spec filed on the tracker: synthesis, no interview. Use when the owner says \"plan it\" or \"write the spec\". Follow with bt-to-tickets in the same session."
---
<!-- Derived from mattpocock/skills skills/engineering/to-spec/SKILL.md; now a Baton fork. -->

Take the current conversation and your understanding of the codebase and produce a spec. Do NOT interview the owner; synthesize what you know.

## Process

1. Explore the repo if you haven't. Use the glossary's vocabulary throughout and respect the ADRs in the area. Where the conversation conflicts with an ADR, push back and say which ADR before writing it down.

2. Sketch the seams at which the feature will be tested. Prefer existing seams, use the highest seam possible, and propose new ones at the highest point you can. Fewer is better; the ideal is one. Check them with the owner in one question in the `bt-grilling` format, with your recommended seams, and write their answer into Testing Decisions.

3. Write the spec on `docs/agents/templates/spec.md`, keeping its header lines and sections and following its comments. File it: `python3 tools/agents/ticket.py new --title … --file <spec file>`. If `tools/agents/ticket.py` doesn't exist, do the equivalent with local files under `.scratch/<feature>/` and plain git.

4. Before asking, list what the build would otherwise need the owner for: new dependencies (name and registry URL), owner-review paths (`owner_review_paths`), anything that spends money, one-way choices, each with your recommendation. Record their answers in the spec's `## Owner clearances`, with `Dependencies:` and `Paths:` lines naming what is cleared. Commands a ticket's checks need that a role's harness refuses are cleared there too, on a `Commands:` line, and added to the allowlist in a setup PR. Ask the owner to approve the spec; their yes is the go-ahead for the breakdown and the whole batch. Record it with their words: `python3 tools/agents/ticket.py approve-spec <n> --owner "<their words>"`.

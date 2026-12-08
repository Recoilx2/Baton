---
name: bt-implement-spec
description: "Run a batch: implement a spec's tickets onto the batch branch, frontier first, one fresh implementer and one PR per ticket, each merging its own PR on a green verify. Use when `ticket.py next` says to run a batch, or the owner says to run implement-spec. A single ticket is bt-implement."
---
<!-- Derived from mattpocock/skills skills/engineering/implement-spec/SKILL.md; now a Baton fork. -->

The goal: every ticket in the batch merged into the batch branch through its own PR.

The tickets are a **task graph** with blocking edges, so there is always a **frontier** of tickets ready to grab. `python3 tools/agents/ticket.py batch next <spec>` lists it and the free slots; start only what it lists. `claim` enforces the parallel cap, so don't estimate it yourself.

## Steps

1. Read the spec and tickets to see the graph. Optionally have an exploration sub-agent save notes in `.work/` for the implementers to read, so they skip the exploring.
2. Start a fresh **implementer sub-agent** for each frontier ticket, in the background, each in its own worktree on its own branch, based on the batch branch. Each runs `bt-implement`. Resume one only to finish its own ticket.
3. Brief by **context pointers**, not copies: the spec, the ticket (paste its body), notes, earlier commits. Each returns the ticket, PR, head commit, verify on one line, proof of each acceptance criterion, and Concerns or "none".
4. When an implementer's verify has passed on its PR head, it merges its own PR (never another's): `python3 tools/agents/job.py merge <pr> --batch`, waited on like `verify`. It refuses on a conflict, a changed diff or a failing verify: `git fetch`, `git merge origin/<batch>`, resolve, verify again, push, update the PR body's `Probes:` line, run `merge` again. A rerun after GitHub merged the PR finishes the bookkeeping.
5. A merge may change the frontier: start more implementers. A stuck ticket stops only its dependants; carry on with the rest. A dependant of a ticket still in review may show as ready with "(blocked by #n)"; don't start it until the blocker lands.
6. When every ticket is merged or stuck, post the batch report: `ticket.py note <spec> --keyword "Batch report" --file <report>`: what landed, what is stuck, the batch branch, and every ticket's handoff **Decisions** entry with what it costs if wrong. Merged tickets already have their `done` handoff and stuck ones their `stuck` one; hand off only tickets still in progress. The orchestrator reviews the batch.
7. Remove the worktrees of merged tickets; keep stuck tickets' and name them in their handoffs.

## No sub-agents

Build the frontier tickets one at a time in your own context, each through its own PR, then check the frontier again. A relay session gets one `Build #n` at a time, a fresh session each; never carry several tickets in one context.

Without `tools/agents/ticket.py`: plain git and files under `.scratch/`.

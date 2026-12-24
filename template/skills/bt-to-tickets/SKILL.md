---
name: bt-to-tickets
description: Break a spec, plan or the current conversation into tracer-bullet tickets with blocking edges, shaped for an unattended batch run, filed, then checked by a fresh reviewer. Use right after bt-to-spec, when the owner says "plan it" or "break this into tickets", or when `ticket.py next` says to break a spec down.
---
<!-- Derived from mattpocock/skills skills/engineering/to-tickets/SKILL.md; now a Baton fork. -->

# To Tickets

Break a plan into **tickets**: tracer-bullet vertical slices, each naming the tickets that **block** it. Work from the conversation, or fetch the spec issue you're passed (body and comments).

## 1. Explore, then slice

Explore the codebase if you haven't. Write titles in the project's glossary terms and respect ADRs in the area. Look for a prefactor that makes the change easy; it goes first.

Each slice cuts a narrow but COMPLETE path through every layer (schema, API, UI, tests): vertical, never one layer. Each is demoable or verifiable alone.

- Smaller is better while each slice stays complete and verifiable: LLM implementers do best on small tickets. Split along the feature, never across layers. Tickets touching the same files serialize, so splitting buys parallelism only across different files.
- `ticket.py lint` enforces size; also one seam and one verify command, not a context window.
- Write any "nothing else changed" criterion as `git diff <base>...HEAD` (three dots), so files a base merge brought in don't count.
- Avoid file paths and code snippets: they go stale. **Touches** names modules or shared files. A prototype snippet that encodes a decision prose can't (a state machine, schema, type shape) may go in, trimmed, noted as from a prototype.
- A ticket that deletes or moves something other code reads (an export, a shared value, a start-up step) names every reader in **Touches**, tests included, and its criteria drive each reader through its real entry point. One that retires a function, constant or script also has a criterion naming a committed test that asserts it stays gone.

A **wide refactor** (one mechanical change whose blast radius fans across the codebase, so no vertical slice lands green) is the exception: sequence it as expand, migrate in batches by blast radius, contract. Expand adds the new form beside the old; each migrate ticket is blocked by the expand; the contract ticket deleting the old form is blocked by every migrate ticket.

## 2. Shape it for a batch run

- Every owner decision is already settled in the grill and the spec; no ticket holds an open owner question. A one-way decision that surfaces now is a decision ticket: block the affected tickets on it (`ticket.py block <n> --by <decision>`) and tell the owner now.
- Every ticket runs unattended: a verify command, no human, no paid calls.
- Blocking edges are correct, including between tickets touching the same files (exports, schemas, migrations, the ADR folder). A stuck ticket then blocks only its dependants. Block only where a ticket needs another's work, never to encode the plan's order. An edge that gates nothing comes off with `ticket.py block <n> --by <m> --remove`.

Decide the slicing yourself: titles, edges and what each delivers. Hand the writing to a fresh sub-agent on your own model and effort, never a cheaper one: it drafts each ticket in `.work/` on the template for its type (`docs/agents/templates/`), lints it (`python3 tools/agents/ticket.py lint ticket <file>`; `#NN01` stands for a ticket not yet filed), files them in step 3 and applies the review's fixes in step 4, replying with a summary you check. Without sub-agents, do it yourself. Without `tools/agents/ticket.py`, write the tickets as `.scratch/<feature>/NN-slug.md`, each with its `Blocked by:` line, and stop there.

## 3. Walkthrough (once), then file

Show the breakdown as a numbered list for a reader who has never seen the board: title, what it blocks on, the behaviour it delivers. While the owner is still in the conversation, ask once: "Want to go through how I'm splitting this, or should I break it down and start?" If they do, take their questions on granularity, edges, merging or splitting, and iterate. If they say go, don't answer, or the plan didn't come from a live conversation, skip it and never wait afterwards: it is never a gate.

Then file one issue per ticket, blockers first: `ticket.py new --title ... --file <file> --parent <spec> --blocked-by N,M`. It fills in the spec's Children list, the only edit a parent gets; don't close it or change anything else.

Then check the open tickets from before the spec, and their PRs. Settle each one that touches what the spec deletes, renames or reworks now: rewrite it to match, block it on the ticket that changes its ground (`ticket.py block <n> --by <m>`), or close it (`ticket.py close`).

## 4. Fresh review

`breakdown approve` needs filed tickets, so a fresh sub-agent, never you, now reviews them. Brief it with the spec body, the filed tickets and a scratch path for findings under `.work/reviews/`, and ask it to check:

- scope: every ticket is in the spec and the spec is covered;
- order: each blocking edge genuinely gates;
- unattended: a verify command, no human, no paid calls;
- no ticket holds an open owner question;
- no two unblocked tickets collide on the same files;
- a ticket that deletes or moves something names every reader it leaves without a source, and its criteria cover each;
- too coarse is the main failure: when in doubt, split along the feature; flag a thin ticket only when it can't be verified alone;
- every place the breakdown interprets something the spec leaves open, listed one line each.

It replies `approve` or `changes`, a finding per line naming the ticket, then the interpretations. It posts nothing. Record the verdict: `ticket.py breakdown <spec> approve|changes --file <verdict>`. Have the drafting sub-agent fix what it found (edit the filed tickets), sweeping every sibling ticket for each finding's shape, not only the ticket it was raised on; the sweep also re-checks that no two unblocked tickets share a file through an implied edit, and that each **Touches** entry names a module that exists. Then have a new reviewer check again. File each interpretation as a decision ticket: a two-way door you `ticket.py decide` and carry on, a one-way door as in step 2.

Leave the batch start to `next`; it prints what to tell the owner.

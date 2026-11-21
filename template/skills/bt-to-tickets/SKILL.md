---
name: bt-to-tickets
description: Break a spec, plan, or the current conversation into tracer-bullet slice tickets with native blocking edges, shaped for an unattended batch run, and publish them on GitHub after the owner approves the breakdown. Use right after bt-to-spec, when the owner says "plan it" or "break this into tickets", or when steps/planning.md reaches its tickets step.
---
<!-- Derived from mattpocock/skills skills/engineering/to-tickets/SKILL.md (computedHash 17496514c929), merged with the baton override card, 2026-11-13. Regenerate when upstream changes. 2026-11-21: publishing now fills the parent spec's Children list (the only allowed parent edit), and slices are sized by lint limits, one seam and one verify command, not by a model's context window. -->

# To Tickets

Break a plan, spec, or conversation into a set of **tickets**: tracer-bullet vertical slices, each declaring the tickets that **block** it.

The issue tracker is described in `docs/agents/issue-tracker.md` and the label vocabulary in `docs/agents/triage-labels.md`. If either is missing, run `python3 tools/agents/setup.py check`.

## Process

### 1. Gather context

Work from whatever is already in the conversation context. If you're passed a reference (a spec issue number or URL) as an argument, fetch it with `gh issue view <n> --json number,title,body,labels,comments` and read its full body and comments.

### 2. Explore the codebase (optional)

If you have not already explored the codebase, do so to understand the current state of the code. Ticket titles and descriptions should use the vocabulary in `GLOSSARY.md`, and respect ADRs in `docs/adr/` in the area you're touching.

Look for opportunities to prefactor the code to make the implementation easier. "Make the change easy, then make the easy change."

### 3. Draft vertical slices

Break the work into **tracer bullet** tickets.

<vertical-slice-rules>

- Each slice cuts a narrow but COMPLETE path through every layer (schema, API, UI, tests): vertical, NOT a horizontal slice of one layer
- A completed slice is demoable or verifiable on its own
- Size each slice by the observable limits, **not by what fits a context window**: `lint` enforces at most 8 acceptance criteria and 10 Touches entries; use one seam and one verify command. A model can't measure its own context, but it can run `lint` and name the seam and command
- Any prefactoring should be done first

</vertical-slice-rules>

Give each ticket its **blocking edges**: the other tickets that must complete before it can start. A ticket with no blockers can start immediately. Tickets that touch the same files (export lists, schemas, migrations, the ADR folder) also block one another, so they never run in parallel.

**Wide refactors are the exception to vertical slicing.** A **wide refactor** is one mechanical change (rename a column, retype a shared symbol) whose **blast radius** fans across the whole codebase, so a single edit breaks thousands of call sites at once and no vertical slice can land green. Don't force it into a tracer bullet; sequence it as **expand–contract**. First expand: add the new form beside the old so nothing breaks. Then migrate the call sites over in batches sized by blast radius (per package, per directory), each batch its own ticket blocked by the expand, keeping CI green batch to batch because the old form still exists. Finally contract: delete the old form once no caller remains, in a ticket blocked by every migrate batch. When even the batches can't stay green alone, keep the sequence but let them share an integration branch that all block a final integrate-and-verify ticket; green is promised only there.

**Shape the breakdown for a batch run** (`docs/agents/steps/planning.md`):

- every owner decision is settled in the grill and spec; no ticket holds an open owner question;
- every ticket runs unattended: a verify command with no human and no paid calls;
- the blocking edges are correct, including the "touches the same files" edges;
- a stuck ticket blocks only its dependants.

### 4. Quiz the owner

Present the proposed breakdown as a numbered list. For each ticket, show:

- **Title**: short descriptive name
- **Blocked by**: which other tickets (if any) must complete first
- **What it delivers**: the end-to-end behaviour this ticket makes work

End with a batch proposal: "Batch: these tickets, onto a batch branch cut from the spec's integration branch, nothing needs you until the end."

Ask the owner:

- Does the granularity feel right? (too coarse / too fine)
- Are the blocking edges correct: does each ticket only depend on tickets that genuinely gate it?
- Should any tickets be merged or split further?
- Does the batch proposal stand?

Iterate until the owner approves the breakdown.

### 5. Publish the tickets on GitHub

Publish the approved tickets one issue per ticket, in dependency order (blockers first), so each ticket's blocking edges can reference real issue numbers. For each:

1. Write the body from `docs/agents/templates/slice.md` (or the template for its type: `cleanup.md`, `research.md`, `decision.md`) into `.work/`, and check it with `python3 tools/agents/ticket.py lint ticket <file>`.
2. File it with `python3 tools/agents/ticket.py new --title "<title>" --file <file> --parent <spec> --blocked-by <n>,<n>`. This makes it a sub-issue of the spec and sets native blocking edges; write the same numbers in its `Blocked by:` line.
3. Leave it with no status label at this point.

Once every ticket is filed, promote each with `python3 tools/agents/ticket.py check <n> --promote`, then, once the spec has its integration branch (`python3 tools/agents/ticket.py integration --spec <spec>`), start the approved batch with `python3 tools/agents/ticket.py batch start --tickets N,M,… --spec <spec>`. It creates the `batch/<spec>-<time>` branch.

Now update the parent spec's `## Children` section: replace `Pending to-tickets.` with the filed tickets, one `#<n> <title>` per line in dependency order. Fetch the body with `gh issue view <spec> --json body`, write the edited body into `.work/`, then push it with `gh issue edit <spec> --body-file <file>`. This is the **only** edit allowed to a parent: don't close the spec or change any other part of it. Recording the list here is what lets the next reader find the tickets without re-reading the whole plan.

Work the **frontier**: any ticket whose blockers are all done. For a purely linear chain that means top to bottom; `ticket.py batch next <spec>` prints it and the free slots.

<ticket-guidance>

The template's sections, filled in like this:

- **What to build:** the end-to-end behaviour this ticket makes work, from the owner's perspective, not a layer-by-layer implementation list.
- **Touches** (optional): the modules or shared files it changes, named at architect level, one per line. **Interfaces** (optional): what it consumes and produces that other tickets rely on. Fill both when tickets may run in parallel. `batch start` refuses two unblocked tickets that share a Touches entry, so add a blocking edge between them or split the work differently.
- **Behaviour**, **Approach constraints**, **Verify:** inputs and expected outputs, the ADRs it must follow, and the exact command or probe that proves it.
- **Acceptance criteria:** checkboxes, each naming its proof (command, probe or test).
- **Out of scope:** what this ticket must not touch.

</ticket-guidance>

Avoid specific file paths or code snippets: they go stale fast. Exceptions: **Touches** names modules or shared files, not paths into them; and if a prototype produced a snippet that encodes a decision more precisely than prose can (state machine, reducer, schema, type shape), inline it and note briefly that it came from a prototype. Trim to the decision-rich parts, not a working demo, just the important bits.

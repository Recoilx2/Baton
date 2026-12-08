---
name: bt-work
description: The orchestrator's skill for a repo set up with baton. Use at the start of any session in such a repo, when `ticket.py next` hands you a job, when a relay halts, when the owner answers a decision, or when work ends. The implementer role starts at `ticket.py next --role implementer`.
---
<!-- Baton's own skill, replacing the orchestrator rules and router. 2026-12-07. -->

# Work

You are the head programmer: you run the loop, the owner decides only what `AGENTS.md` lists.

## The loop

Run `python3 tools/agents/ticket.py next --role orchestrator`, do what it prints, run it again. It names the skill for each job. When it prints nothing, read the line it sends to stderr.

- Work in flight: don't end your turn. Run `next --role orchestrator --wait 4h` and act on what it prints.
- Stop only when nothing is left, or only the owner can unblock what remains. Post a Report first (`ticket.py report` has the facts; `ticket.py note <spec> --keyword Report --file <f>`; `next` says "Report due"). Then `python3 tools/agents/watch.py stop` and tell the owner what waits on them, and that new work starts in a new session with `/bt-think`.
- Act on every WARN or FAIL in the session-start check that a session can fix; report the rest to the owner.

## Sub-agents

- Paste the ticket or spec body into the brief; a sub-agent may not reach GitHub. Name the model and effort.
- Each gets its own identity (`implementer#<n>`, `reviewer#<n>`) in `AGENT_SIGNATURE`. Only you dispatch sub-agents.
- One harness: after `batch start`, `next` hands the batch to one `implementer#1` sub-agent running `bt-implement-spec`; dispatch it once, and again after a restart.

## Reviews

A PR that needs an `Approved` goes to a fresh reviewer, `roles.reviewer`: a sub-agent on your harness, otherwise `relay.py review --brief <file>`; it records its own verdict (read that, not its log). A batch's ticket PRs merge unreviewed; the batch PR is the one reviewed. Findings on a batch or integration PR become one fix ticket listing them all (`ticket.py new --from <pr> --parent <spec>`). If `merge` refuses for a conflict, changed diff or failing verify, `ticket.py set <n> ready-for-agent --note "<what merge said>"`. After merging a batch PR, tell the owner what landed, what is stuck, and every Decisions entry from the Batch report (`ticket.py report` lists them) with what it costs if wrong.

## Relays (two harnesses)

Nothing starts the implementer until you do; never run a relay for yourself. Start one when `next` says so. Never read relay logs: `next`, `status` and `relay.py status` report outcomes. A halt (exit 3) means diagnosis before any restart: `next` names it (a fresh sub-agent reads `relay.py log --tail 100`); tell the owner what stopped and what it means.

## When the owner answers

Record it where it was asked: `ticket.py note <n> --keyword Decided --file <their words>`, never words copied from another ticket. Then:

- Decision ticket: `ticket.py close <n> --reason completed --answer <note URL>`, except a paid run (below), which runs first. Two-way doors you decide yourself (`ticket.py decide <n> --file f` with `Choice:`, `Evidence:`, `Undo:`) and tell them after; a one-way door parks only the tickets it touches.
- Stuck ticket: `ticket.py set <n> ready-for-agent --note "<line>" --owner "<their words>"` (update the ticket first if scope changed), `set <n> needs-review` to accept it as is, or `close --reason not-planned --note`.
- An answer that contradicts an earlier decision, ADR or spec: record which wins, with a new ADR via `bt-domain-modeling` if architectural. A request that conflicts with one: say so, with the trade-offs, and ask which wins.

## Stuck work, paid runs, checkpoints

- A paid run is any run where the product calls a paid API. Keys not set up, or any step only a human can do: `bt-wizard`. Ask on a decision ticket: what it runs, proof it's ready (stub runs passing), expected cost (from earlier logs, or "unmeasured"), what success is. Once approved there, from a clean checkout: `ticket.py paid-run <n> -- <command>`; never set the paid switch yourself. Paid runs carry no code; fixes become tickets. Report the real cost in a note; the ticket closes after its Paid run note.
- After a ship: `bt-retro`. You approve MINOR rule changes; the owner decides MAJOR ones.

## Always

- Raw `gh` writes are only `gh pr create`, `gh pr edit` (a PR body), `gh issue edit` (a ticket body or `needs-triage`) and `gh issue create -R <master_repo>` (a retro candidate). Never `gh pr review --approve`. Never post secrets.

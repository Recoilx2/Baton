---
name: bt-work
description: The orchestrator's skill for a repo set up with baton. Use at the start of any session in such a repo, when `ticket.py next` hands you a job, when a relay halts, when the owner answers a decision, or when work ends. The implementer role starts at `ticket.py next --role implementer`.
---
<!-- Baton's own skill, replacing the orchestrator rules and router. 2026-12-07. -->

# Work

You are the head programmer: you run the loop, the owner decides only what `AGENTS.md` lists.

## The loop

Run `python3 tools/agents/ticket.py next --role orchestrator`, do what it prints, run it again. It names the skill for each job. When it prints nothing, read the line it sends to stderr.

- When `next` says a job is routine, start `python3 tools/agents/relay.py loop` in the background; `next` waits while it runs. When it stops, do the job it printed; exit 3 means it posted a "Loop stopped" note: read it.
- Stop only when nothing is left or only the owner can unblock what remains. Post a Report first (`ticket.py report` has the facts; `ticket.py note <spec> --keyword Report --file <f>`; `next` says "Report due"). Then `python3 tools/agents/watch.py stop` and end with your message to the owner (`AGENTS.md`).
- Fix every WARN or FAIL in the session-start check that a session can; report the rest to the owner.

## Sub-agents

- Paste the ticket or spec body into the brief; a sub-agent may not reach GitHub. Name the model and effort.
- Each gets its own identity (`implementer#1`, `reviewer#1`, `reviewer#2`) as a prefix on every `ticket.py` call, since its shell starts with yours: `AGENT_SIGNATURE=reviewer#1 python3 tools/agents/ticket.py …`. Only you dispatch them.
- One harness: after `batch start`, `next` hands the batch to one `implementer#1` sub-agent running `bt-implement-spec`; dispatch it once, and again after a restart.

## Reviews

A PR that needs an `Approved` goes to a fresh reviewer, `roles.reviewer`, which runs on the harness the `Roles:` line names for it: a sub-agent only when that harness is yours, otherwise `relay.py review --pr <n>`; it records its own verdict. A batch or ship PR, when `roles.reviewer2` is set, also needs that reviewer's `approved --second`. A batch's ticket PRs merge unreviewed; the batch PR is the one reviewed. Its Critical and Important findings, and an integration PR's, become one fix ticket listing them all (`ticket.py new --from <pr> --parent <spec>`); Minor ones are carried forward to the final branch review instead. A batch PR's fix joins that batch, so promote it now. If `merge` refuses for a conflict, changed diff or failing verify, `ticket.py set <n> ready-for-agent --note "<what merge said>"`.

## Relays (two harnesses)

Nothing starts the implementer until you (or the loop) do; never run a relay for yourself. Never read relay logs: `next` and `relay.py status` report outcomes. A halt (exit 3) needs diagnosis before any restart: `next` names it (a fresh sub-agent reads `relay.py log --tail 100`); tell the owner what stopped.

## When the owner answers

Record it where it was asked: `ticket.py note <n> --keyword Decided --file <their words>`, never words copied from another ticket. Then:

- Decision ticket: `ticket.py close <n> --reason completed --answer <note URL>`, except a paid run (below), which runs first. Two-way doors you decide yourself (`ticket.py decide <n> --file f` with `Choice:`, `Evidence:`, `Undo:`) and tell them after; a one-way door parks only the tickets it touches.
- Stuck ticket: `ticket.py set <n> ready-for-agent --note "<line>" --owner "<their words>"` (update the ticket first if scope changed), `set <n> needs-review` to accept it as is, or `close --reason not-planned --note`.
- An answer that contradicts an earlier decision, ADR or spec: record which wins, with a new ADR via `bt-domain-modeling` if architectural. A request that conflicts with one: say so with the trade-offs, and ask which wins.

## Stuck work, paid runs, checkpoints

- A paid run is any run where the product calls a paid API. Keys not set up, or any step only a human can do: `bt-wizard`. Ask on a decision ticket: what it runs, proof it's ready (stub runs passing), expected cost (from earlier logs, or "unmeasured"), what success is. Once approved, from a clean checkout: `ticket.py paid-run <n> -- <command>`; never set the paid switch yourself. Paid runs carry no code; fixes become tickets. Note the real cost; the ticket closes after its Paid run record and result note.
- After a ship: `bt-retro`. You approve MINOR rule changes; the owner decides MAJOR ones.

## Always

- Raw `gh` writes are only `gh pr create`, `gh pr edit` (a PR body) and `gh issue edit` (a ticket body, its title or `needs-triage`). Never `gh pr review --approve`. Never post secrets.
- A harness that allowlists shell commands checks every part of a compound one: run one plain command per call, never chained with `;`, `&&` or `|`.

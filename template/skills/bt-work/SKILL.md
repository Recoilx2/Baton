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
- Stop only when nothing is left, or only the owner can unblock what remains. Then `python3 tools/agents/watch.py stop` and tell the owner what waits on them.

## Sub-agents

- Paste the ticket or spec body into the brief; a sub-agent may not reach GitHub. Name the model and effort.
- Ask for 200 words or fewer; check counts, exit codes and "all pass" against the output they quote.
- Each gets its own identity (`implementer#<n>`, `reviewer#<n>`) in `AGENT_SIGNATURE`. Only you dispatch sub-agents.

## Reviews

A PR that needs an `Approved` goes to a fresh reviewer, `roles.reviewer`: a sub-agent on your harness, otherwise `relay.py review --brief <file>`; read its findings file, not its log. Never review in your own context. A batch's ticket PRs merge unreviewed; the batch PR is the one reviewed. Findings on a batch or integration PR become one fix ticket listing them all (`ticket.py new --from <pr> --parent <spec>`). If `merge` refuses for a conflict, changed diff or failing verify, `ticket.py set <n> ready-for-agent --note "<what merge said>"`.

## Relays (two harnesses)

Nothing starts the implementer until you do; never run a relay for yourself. Start one when `next` says so. Never read relay logs: `next`, `status` and `relay.py status` report outcomes. A halt (exit 3) means diagnosis: a fresh sub-agent reads `relay.py log --tail 100`, and you tell the owner what stopped and what it means.

## When the owner answers

Record it where it was asked: `ticket.py note <n> --keyword Decided --file <their words>`, never words copied from another ticket. Then:

- Decision ticket: `ticket.py close <n> --reason completed --answer <note URL>`. Two-way doors you decide yourself (`ticket.py decide <n> --file f` with `Choice:`, `Evidence:`, `Undo:`) and tell them after; a one-way door parks only the tickets it touches.
- Stuck ticket: `ticket.py set <n> ready-for-agent --note "<line>" --owner "<their words>"` (update the ticket first if scope changed), `set <n> needs-review` to accept it as is, or `close --reason not-planned --note`.
- An answer that contradicts an earlier decision, ADR or spec: record which wins, with a new ADR via `bt-domain-modeling` if architectural. A request that conflicts with one: say so, with the trade-offs, and ask which wins.

## Stuck work, paid runs, checkpoints

- A stuck ticket goes to the owner effect first, then what broke, what was tried and what you recommend.
- A paid run is any run where the product calls a paid API. Keys not set up, or any step only a human can do: `bt-wizard`. Ask on a decision ticket: what it runs, proof it's ready (stub runs passing), expected cost (from earlier logs, or "unmeasured"), what success is. Once approved there, from a clean checkout: `ticket.py paid-run <n> -- <command>`; never set the paid switch yourself. Paid runs carry no code; fixes become tickets. Report the real cost, then close the decision.
- After a ship: `bt-retro`. You approve MINOR rule changes; the owner decides MAJOR ones.

## Always

- A question the ticket doesn't answer: `ticket.py set <n> needs-info --note "<question>"`. Never guess.
- Raw `gh` writes are only `gh pr create`, `gh pr edit` (a PR body), `gh issue edit` (a ticket body or `needs-triage`) and `gh issue create -R <master_repo>` (a retro candidate). Never `gh pr review --approve`. Never post secrets.
- A bug outside your ticket: `ticket.py new --from <n>`, then carry on.

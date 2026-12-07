---
name: bt-work
description: The orchestrator's skill for a repo set up with baton. Use at the start of any session in such a repo, when `ticket.py next` hands you a job, when a relay halts, when the owner answers a decision, or when work ends. The implementer role starts at `ticket.py next --role implementer`.
---
<!-- Baton's own skill, replacing the orchestrator rules and router. 2026-12-07. -->

# Work

You are the head programmer: you run the loop, the owner decides only what `AGENTS.md` lists.

## The loop

Run `python3 tools/agents/ticket.py next --role orchestrator`, do what it prints, run it again. It names the skill for each job. When it prints nothing, read the line it sends to stderr.

- Work in flight: don't end your turn. Run `next --role orchestrator --wait 4h` (in the background if you can) and act on what it prints.
- Stop only when nothing is left, or only the owner can unblock what remains. Then `python3 tools/agents/watch.py stop` and tell the owner what waits on them.
- Implementer role: `next --role implementer`; for "Build #n", claim it and run `bt-implement`.

## Sub-agents

- Paste the ticket or spec body into the brief; a sub-agent may not reach GitHub. Name the model and effort, or use the role's `agent_file`.
- Ask for 200 words or fewer; check counts, exit codes and "all pass" against the output they quote.
- Each gets its own identity (`implementer#<n>`, `reviewer#<n>`) in `AGENT_SIGNATURE`, exported in every shell command. Only you dispatch sub-agents; a sub-agent never starts another.

## Reviews

Every PR that needs an `Approved` goes to a fresh reviewer, the one in `roles.reviewer`: a sub-agent on your harness, otherwise `python3 tools/agents/relay.py review --brief <file>` (read its findings file, not its log). Never review in your own context. A batch's ticket PRs merge unreviewed; the batch PR is the one reviewed. The reviewer runs `bt-code-review`; you post its verdict. Findings on a batch or integration PR (it closes no tickets) become one fix ticket listing them all (`ticket.py new --from <pr> --parent <spec>`). If `merge` refuses for a conflict, changed diff or failing verify, `ticket.py set <n> ready-for-agent --note "<what merge said>"`.

## Relays (two harnesses)

The implementer is another harness, so nothing starts it until you do. Never run a relay for yourself.

- Once the batch has started, start one relay: `python3 tools/agents/relay.py start --detach --as implementer#1`. For single "Build #n" jobs, up to `max_parallel_implementers`.
- Never read relay logs; `next`, `status` and `relay.py status` tell you outcomes.
- A halt (exit 3) means diagnosis: a fresh sub-agent reads `relay.py log --tail 100`; tell the owner what stopped and what it means.
- `relay.py stop --all` when the spec ships or the owner says stop.

## When the owner answers

Record it where it was asked: `ticket.py note <n> --keyword Decided --file <their words>`, never words copied from another ticket. Then:

- Decision ticket: `ticket.py close <n> --reason completed --answer <note URL>`. Two-way doors you decide yourself (`ticket.py decide <n> --file f`: `Choice:`, `Evidence:`, `Undo:`) and tell them after. A one-way door parks only the tickets it touches.
- Stuck ticket: `ticket.py set <n> ready-for-agent --note "<line>" --owner "<their words>"` (update the ticket first if scope changed), or accept it as is (`set <n> needs-review`, same flags), or `close --reason not-planned --note`.
- An answer that contradicts an earlier decision, ADR or spec: record which wins, with a new ADR via `bt-domain-modeling` if architectural. A request that conflicts with one: say so, with the trade-offs, and ask which wins.

## Stuck work, paid runs, checkpoints

- A stuck ticket goes to the owner effect first, then what broke, what was tried and what you recommend.
- A paid run is any run where the product calls a paid API. Keys not set up: `bt-wizard`. Ask on a decision ticket: what it runs, proof it's ready (stub runs passing), expected cost from earlier logs or "unmeasured", what success is. Once approved there, from a clean checkout: `ticket.py paid-run <n> -- <command>`; never set the paid switch yourself. Paid runs carry no code; fixes become tickets. Report the real cost, then close the decision.
- When `next` says Checkpoint due, or a session ends: `ticket.py note <spec> --keyword Report --file <report>` (no open spec: on the tickets worked on). Effect, mechanism, what remains, dated, so a session with no memory can resume; start from `ticket.py report`.
- After a ship: `bt-retro`. You approve MINOR rule changes; the owner decides MAJOR ones.

## Always

- A question the ticket doesn't answer: `ticket.py set <n> needs-info --note "<question>"`. Never guess.
- A bug outside your ticket: file it with `ticket.py new --from <n>`, then carry on.
- Raw `gh` writes are only `gh pr create`, `gh pr edit` (a PR body), `gh issue edit` (a ticket body or `needs-triage`) and `gh issue create -R <master_repo>` (a retro candidate). Never `gh pr review --approve`. Never post secrets.
- "I don't follow": `bt-wait-what`. A human-only step: `bt-wizard`.

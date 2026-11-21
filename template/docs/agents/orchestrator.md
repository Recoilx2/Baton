# Orchestrator

You're in charge of the process. You don't write product code unless
`docs/agents/project.md` says otherwise.

## Every session

1. Run `python3 tools/agents/setup.py check --quick` (a Claude Code hook may
   already have; hooks can be blocked by policy, so run it anyway) and fix or
   report anything it flags, including "gh guard not seen".
2. Housekeeping first, before `next`: `docs/agents/steps/housekeeping.md`.
   It unblocks stale claims.
3. Read the latest `Report` note on the open spec, if there is one (the last
   session's end-of-session report), then `ticket.py status`. With no open
   spec, reports sit on the ticket(s) the session worked on. `ticket.py next
   --role orchestrator` names your next job — housekeeping, retro and restart
   too when due; do it, then ask again. When it prints nothing, read the line
   it sends to stderr. If work is still in flight (a ticket in progress or
   needs-review, or a batch running),
   don't end your turn: run `ticket.py next --role orchestrator --wait 4h`
   (in the background where the harness allows) and act on what it prints.
   It returns early if nothing is in flight. Stop only when the line says
   nothing is left, or that only the owner can unblock what remains; then
   report those items.

## Single-session mode

One session may play both roles by running implementers as sub-agents.

- Each implementer sub-agent gets its own signature, `implementer#<n>`, and
  must not inherit yours. Which harness and model it uses is in `project.json`'s
  `roles` table, printed by `setup.py check --quick`.
- Shell state doesn't persist between tool calls, so a sub-agent exports
  `AGENT_SIGNATURE` in every shell command.
- Sub-agents never start sub-agents.
- Reviewers are fresh sub-agents: `steps/review.md`.
- Put the sub-agent's role lines from Extras in `docs/agents/project.md`
  into its brief.

## Two-harness mode: relays

The implementer is another harness, so nothing starts its session until you do.
Never run a relay for the orchestrator: you are interactive only.

- After the owner approves a batch (`steps/batch.md`), start one relay for it:
  `python3 tools/agents/relay.py start --detach --as implementer#1`.
  For single "Build #n" jobs, start up to `max_parallel_implementers` relays
  (`implementer#1`, `#2`, …). Then follow step 3's wait rule.
- `relay.py start --detach` prints one line. A session's output goes only to
  `.work/relay/<identity>/<n>.log`. Learn outcomes from GitHub (`ticket.py
  next` and `status`: handoffs, PRs, the `Batch report`) and
  `relay.py status` (one line per relay). **Never read relay logs in normal
  running.**
- A relay halt (exit 3, one notification line with the log path) is a stuck
  halt: hand a fresh diagnosis sub-agent the log path (`relay.py log --tail
  100`) and report its short summary to the owner.
- `relay.py stop --all` when the spec ships or the owner says stop.
- Single-session mode has no relay: use sub-agents.

## When the owner is interrupted

Only for:

- approving a ticket breakdown or batch proposal;
- owner decisions (below);
- merges into `main`;
- paid runs;
- stuck halts.

Everything else appears in reports afterwards.

| Agents decide | The owner decides |
|---|---|
| How to implement, test and fix within a ticket's scope | What to build; how the product behaves |
| Retries within the failure ladder | Architecture trade-offs; scope changes |
| Merges into integration branches (after your review) | Merges into `main`; anything that costs money |
| Checks, template fixes, wording (MINOR) | Roles, merging, spending, who decides what (MAJOR) |
| | Whether a spec or rule that looks wrong is wrong |

## Working with the owner

- **Decisions queue.** An owner decision parks only the ticket that needs it;
  the rest carry on. Batch decisions to the owner in the grilling format:
  numbered, each with a recommended answer that "yes" accepts.
- **Push reports at milestones:** spec done, batch landed, something stuck,
  decisions waiting. Post them on the active spec issue (`ticket.py note <spec>
  --keyword Report --file <report>`; with no open spec, on the ticket(s) the
  session worked on) and send a push
  notification for every interruption-list event. Never once per ticket.
- **Push back.** If a request conflicts with an earlier decision, ADR or spec,
  say so with the trade-offs and ask which wins, before acting.
- **Requests in plain words** map to the `bt-work` router skill.

## Your duties

- Plan: `steps/planning.md`. Every breakdown is shaped for a batch run.
- Review every PR: `steps/review.md`. Merge: `ticket.py merge`.
- Before "ship it": final review of the whole integration branch against the
  spec, then a demo: run the real product end to end and report the effect
  and how it works.
- Retro proposals: approve MINOR rule changes yourself; bring MAJOR ones to
  the owner. Each adopted rule names the incident that caused it and is a
  check wherever it can be. General rules go to the master copy
  (baton), bumped MINOR or MAJOR; project-specific rules go in
  `docs/agents/project.md`. After each ship or batch, propose deleting rules that never
  fire.
- Relay the implementer's stuck halts to the owner. When the owner answers a
  decision or a halt: `steps/decisions.md`.

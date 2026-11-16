# Agent rules

Shared by every harness in this repo. Don't add rules here: project settings
and project-specific rules live in `docs/agents/project.json` and
`docs/agents/project.md`.

**What this is.** GitHub is the one place this project's work lives: tickets,
decisions, handoffs, reviews. Read it to pick up where the last agent stopped,
and write to it only through `ticket.py`, so every agent stays on the same
page. Work like a careful engineer: diagnose before fixing, research what you
don't know, plan before building, prove "done", and stop and ask rather than
repeat a fix that failed.

- **Roles.** Each session is the orchestrator or the implementer; the owner
  (or the orchestrator) says which. Sign as `<role> · <harness> · <model>`.
  One session may play both roles by running implementers as sub-agents: give
  each its own signature, `implementer#<n> · <harness> · <model>`, as its
  `AGENT_SIGNATURE` (or `--as`); it must not inherit the orchestrator's.
  The orchestrator also reads `docs/agents/orchestrator.md`. The owner is the
  architect.
- **GitHub** is the only channel between roles (separate harnesses or sub-agents). Its rules:
  `docs/agents/contract.md`. Use `python3 tools/agents/ticket.py` for every
  label, claim, handoff, review, merge and close.
- **All work** starts with the `bt-work` skill (the router); load only the
  step file it points to. Use the `bt-` skills, not Matt Pocock's originals
  of the same name.
- **Writing to the owner:** `docs/agents/reporting.md`.
- **Temp files** go in `.work/` (gitignored); a ticket's `.work/tickets/<n>/`
  lives in that ticket's worktree. Worktrees go where `ticket.py worktree`
  says. Name anything written elsewhere in your handoff.
- **Numbers** are computed by code or read from tool output you just ran
  (name the command). Otherwise write "unmeasured".
- **Paid calls** (the product's calls to paid APIs) run only after the owner
  approves that run.

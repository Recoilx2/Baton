# Agent rules

Shared by every harness in this repo. Don't add rules here: project settings
and project-specific rules live in `docs/agents/project.json` and
`docs/agents/project.md`.

- **Roles.** `docs/agents/project.json` names the orchestrator and the
  implementer. If it names your harness as orchestrator, also read
  `docs/agents/orchestrator.md`. The owner is the architect.
- **GitHub** is the only channel between harnesses. Its rules:
  `docs/agents/contract.md`. Use `python3 tools/agents/ticket.py` for every
  label, claim, handoff, review, merge and close.
- **All work** starts with the `bt-work` skill (the router); load only the
  step file it points to. Use the `bt-` skills, not Matt Pocock's originals
  of the same name.
- **Writing to the owner:** `docs/agents/reporting.md`.
- **Temp files** go in `.work/`; worktrees go where `ticket.py worktree`
  says. Name anything written elsewhere in your handoff.
- **Numbers** are computed by code or read from tool output you just ran
  (name the command). Otherwise write "unmeasured".
- **Paid calls** (the product's calls to paid APIs) run only after the owner
  approves that run.

# Agent rules

Shared by every harness. Project settings and rules go in
`docs/agents/project.json` and `docs/agents/project.md`.

**What this is.** Tickets, decisions, handoffs and reviews live on GitHub; read
them to pick up where the last agent stopped. Work like a careful engineer:
diagnose before fixing, research what you don't know, plan before building,
prove "done", and stop and ask rather than repeat a fix that failed.

- **Roles.** Each session is the orchestrator or the implementer; the owner
  (or orchestrator) says which. Sign as `<role>` (or `<role>#<n>` for a tagged
  sub-agent): `— implementer#2`. `AGENT_SIGNATURE` is per session and per
  sub-agent, set at launch or passed as `--as`; it isn't a project setting.
  One session may play both roles, with sub-agents; see `docs/agents/orchestrator.md`,
  which the orchestrator also reads. The owner is the architect.
- **GitHub** is the only channel between roles; rules in
  `docs/agents/contract.md`. Write to it only through
  `python3 tools/agents/ticket.py` (labels, claims, handoffs, reviews,
  merges, closes). The one exception is `gh pr create` (`bt-pr`); the
  guard allows it.
- **All work** starts with `python3 tools/agents/setup.py check --quick`
  (hooks may not run it), then the `bt-work` skill's **Session start** block;
  load only the step file the router points to. Use the `bt-` skills. Can't load skills? Follow
  `.agents/skills/<name>/SKILL.md` (or `.claude/skills/<name>/SKILL.md`). State your role, model and
  effort to the owner, from the `Roles:` line the check prints.
- **Context.** Hand reading, searching, building and reviewing to fresh
  sub-agents with a short brief; they return 200 words or fewer. Restart when
  `next` says Restart due.
- **Writing to the owner:** `docs/agents/reporting.md`.
- **Temp files** go in `.work/` (gitignored); a ticket's `.work/tickets/<n>/`
  is in its worktree. Worktrees go where `ticket.py worktree` says. Name
  files written elsewhere in your handoff.
- **Numbers** come from code or tool output you just ran (name the command);
  otherwise write "unmeasured".
- **Refused?** Follow the message; never run that command another way.
- **Paid calls** (the product's calls to paid APIs) need the owner's
  approval of that run.

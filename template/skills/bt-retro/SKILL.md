---
name: bt-retro
description: Run a retrospective on a coding session and file each improvement to the agents' environment (navigation, automated checks, coding standards, steering files, tooling, information access) as a ticket. Use when a ticket merges, before a session ends, after a bug fix (what kind of bug, what check would catch it), when asked for a "retro" or "what could have gone better", or in a fresh session on a long or messy session's log.
---
<!-- Derived from mattpocock/skills skills/engineering/retro/SKILL.md (computedHash e260aefb7b75), merged with the baton override card, 2026-11-13. Regenerate when upstream changes. -->

You are running a **retrospective**. You are suggesting improvements to the coding agent's **environment** to improve future runs.

## Steps

1. Use the `bt-writing-for-agents` skill (if your tool can't load skills, read `.agents/skills/bt-writing-for-agents/SKILL.md`) for the writing style guide.

2. Read the primary sources for the session: the session logs of both harnesses (their paths are in `docs/agents/project.md`, **Harness locations**), plus the session's tickets, PRs and signed comments. If no session is named, default to the current one. For a long or messy session, run the retro in a fresh session on the old session's log.

3. Look for candidates for improvement in these categories.

- **Navigation**: how easy was it for the agent to find the right files? Are there hidden dependencies between files? Would a **navigation pointer** make it easier? _Use when_ the session took a long time to find a piece of information.
- **Automated checks**: are there automated checks that could catch errors the agent made? Linting, typing, tests, filesystem linters? Read the repo's own check command first (its `package.json`/build-tool `lint`/`check` scripts, its CI workflow), so a check that already exists but sits unwired or silently broken is the finding, not a reinvention. A repo with no **guardrail** (no pre-commit hook and no CI job running its lint/typecheck/test command) is itself a finding: an un-linted repo is a standing missed opportunity, not a neutral default. After a bug fix, name what kind of bug it was and what check would catch that kind next time. _Use when_ the agent made a mistake an automated check could have caught, or the repo has no guardrail at all.
- **Coding standards**: should the **reviewer agent** be given a new rule to enforce? Should an existing rule be removed or clarified? Classify the violation first: a **mechanical** one (a fixed syntactic pattern, a banned API, an import shape, a file-location rule) gets a deterministic check, full stop: a custom rule in the repo's own linter, a new pre-commit hook, or a new CI job, whichever the repo's language and existing guardrail make cheapest. Default to building the check over writing the rule. Reserve `CODING_STANDARDS.md` for genuine **judgement calls** (cross-file consistency, "matches the surrounding style," anything no guardrail could ever substitute for). _Use when_ the reviewer agent failed to catch a mistake.
- **Global AGENTS.md**: are there any steering instructions that should be moved to coding standards (or automated checks) instead? _Use when_ the AGENTS.md file is particularly large - in the repo OR the user's global scope.
- **Tool economy**: did the agent make expensive tool calls that could be streamlined? Is there any custom tooling (CLI's, MCP's) that is particularly token-inefficient? _Use when_ the agent made an expensive tool call.
- **No-ops**: look for instructions in steering files that don't modify the agent's behaviour. _Use when_ the steering files are large and unwieldy.
- **Information access**: look for opportunities to increase the agent's access to information. Teeing dev server logs, readonly access to third-party services. _Use when_ a crucial piece of information was not available to the agent.
- **Recurring struggle**: did agents struggle repeatedly in the same area of the code? Note it, so the orchestrator can propose `bt-improve-codebase-architecture` aimed there (`docs/agents/steps/architecture.md`). _Use when_ the same area keeps costing time across tickets.

4. File each candidate as its own ticket, most severe first. Don't present them for a decision, and never adopt a rule yourself: the ticket is the proposal.
   - `Type: cleanup` (`docs/agents/templates/cleanup.md`) for checks and wording.
   - `Type: decision` (`docs/agents/templates/decision.md`) for anything that changes roles, merging, spending or who decides what.
   - Name the incident that prompted it (the session, ticket or PR, and what went wrong), so the rule can carry it once adopted.
   - Draft the body in `.work/tickets/<n>/` for the ticket the session worked on (otherwise `.work/`), check it with `python3 tools/agents/ticket.py lint ticket <file>`, then file it with `ticket.py new --title "..." --file <file> --from <n>`.

   A candidate about Baton itself (the rules, templates, skills or scripts, not this project) goes to the master copy's issue tracker, not this repo's: `master_repo` in `.contract-manifest.json` (`gh issue create -R <master_repo>`). If it's null, tell the owner.

   Nothing found → post a signed comment `retro: no candidates` on the ticket or spec issue the session worked on.

## Reference

### Implementation vs Review

Remember that all work goes through two stages: implementation and review. The implementation agent has the most **context pressure**. They are responsible for exploration, writing code, and debugging failures.

The review agent has the least context pressure - it receives a diff, so no exploration needed. It often does not need to write code or debug.

This means that the review agent should be responsible for imposing coding standards, not the implementation agent.

### Files

You have access to several files in the repo:

- `CLAUDE.md`/`AGENTS.md`: these files are pushed to the context window of any agent working in this repo. They should be used incredibly sparingly, usually only for **navigation pointers** to other files.
- `docs/agents/project.md`: project-specific rules, each naming the incident that caused it. Rules that apply to every project go to the master copy (baton) instead.
- `CODING_STANDARDS.md`: this file is read during review, not implementation. Add **navigation pointers** to docs folders if the standards file gets more than 1,000 lines long.
- Docs: use docs as references files, pointed to by other files. Look for existing docs before writing new ones.
- Skills: use skills for docs (since their description goes into the agent's context window), or for user-invoked commands. Follow the advice in the `bt-writing-for-agents` skill.

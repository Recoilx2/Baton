---
name: bt-retro
description: "Run a retrospective on a coding session and file each improvement to the agents' environment (checks, standards, steering files, tooling, navigation) as a ticket. Use when a spec ships, before a session ends, after a bug fix (what check would catch that kind of bug), or when asked for a \"retro\"."
---
<!-- Derived from mattpocock/skills skills/engineering/retro/SKILL.md; now a Baton fork. -->

The owner has asked for a **retrospective**: suggest improvements to the coding agent's **environment** to improve future runs. Run it in a fresh sub-agent, not on every ticket merge (the orchestrator runs it when `next` says "Retro due", after a spec ships). Use `bt-writing-for-agents` for the writing style.

## Steps

1. **Read the primary sources**: the session logs of every harness (paths in `docs/agents/project.md`) plus the session's tickets, PRs and signed comments, and any "Loop stopped" notes (a routine step that needed judgement). Default to the current session; for a long or messy one, use a fresh session on its log.

2. **Look for candidates** in these categories:

- **Navigation**: was it hard to find the right files? Are there hidden dependencies? Would a **navigation pointer** help? _Use when_ finding a piece of information took long.
- **Automated checks**: could a lint, type check, test or filesystem linter have caught the agent's mistake? Read the repo's own check command first (its `lint`/`check` scripts, its CI workflow), so a check that exists but sits unwired or silently broken is the finding. A repo with no **guardrail** (no pre-commit hook and no CI job running lint, typecheck or tests) is itself a finding. After a bug, ask: **what check would catch this kind of bug next time?**
- **Coding standards**: should the **reviewer agent** enforce a new rule, or an existing one be removed or clarified? Classify the violation first: a **mechanical** one (a fixed syntactic pattern, a banned API, an import shape, a file location) gets a deterministic check, the cheapest of a custom linter rule, a pre-commit hook or a CI job; default to building the check over writing the rule. Reserve `CODING_STANDARDS.md` for **judgement calls** (cross-file consistency, "matches the surrounding style"). _Use when_ the reviewer missed a mistake.
- **Steering files**: should instructions in `AGENTS.md` move to coding standards or automated checks? _Use when_ the file is large, in the repo or the user's global scope.
- **No-ops**: instructions that don't change behaviour. **Tool economy**: expensive calls or token-hungry tooling. **Information access**: information the agent couldn't reach (dev server logs, read-only access to third-party services).
- **Recurring struggle**: agents struggled repeatedly in one area of the code. Note it, so the orchestrator can propose `bt-improve-codebase-architecture` aimed there.

3. **File each candidate as its own ticket**, most severe first, named for the incident that prompted it. Draft in `.work/`, lint, and file with `python3 tools/agents/ticket.py new --from <n>`. **MINOR** proposals (checks, wording, a pointer) are `Type: cleanup`; **MAJOR** ones, which change roles, merging, spending or who decides what, are `Type: decision`. The ticket is the proposal; never adopt a rule yourself. Nothing found: `ticket.py note <n> --keyword Retro --file <file>` saying "retro: no candidates". A candidate about Baton itself is filed here too, with the `baton` label; tell the owner it is a Baton problem, and offer a short report of the failure, with nothing from this project, for them to file upstream if they choose. If `tools/agents/ticket.py` doesn't exist, present the candidates to the owner instead of filing.

## Reference

**Implementation vs review.** The implementing agent has the most **context pressure** (exploration, writing, debugging); the reviewer receives a diff and has the least. So the reviewer, not the implementer, is the place to impose coding standards.

**Files.**

- `AGENTS.md` and the other steering files reach every agent's context, so use them very sparingly, usually only for **navigation pointers**.
- `docs/agents/project.md`: project-specific rules, each naming the incident that caused it. Rules that apply to every project go to the master copy instead.
- `CODING_STANDARDS.md`: read during review, not implementation. Add navigation pointers to docs folders past 1,000 lines.
- Docs are reference files pointed to by other files; look for existing ones first. Skills are for docs (their description enters the context) or user-invoked commands.

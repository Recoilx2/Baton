# Harness profiles

One file per harness: knowledge about how Baton runs in it, not configuration. A profile enables
nothing; the setup session reads it and records what applies in the project's `project.json` and
`project.md`. Mark every fact `[verified: source]` or `[unverified]`; a smoke test
(`tools/agents/setup smoke --harness <name>`) turns unverified into verified.

Each profile has these sections: Launch (interactive), Resume line, Headless command, Model and effort,
Sub-agent definitions, Permission allowlist, Guard on PATH, Signature, Exit codes, Logs,
Project-scope config, and Extras, where each extra
(Context7, DeepWiki, Playwright) records what, roles, install, verify, needs,
session-start and project-scope. `tests/` checks the headings and fields.

## A new harness

1. **Research.** Its headless command (`--help`), how the model and effort are chosen and which
   values are valid, how sub-agents get their own model and effort, how to confirm which model ran,
   how permissions are allowed narrowly (never blanket auto), how the guard goes on PATH, how
   `AGENT_SIGNATURE` reaches its shell, where its logs go, where project-scope config lives, which
   extras it supports and which need hooks. Read its help and official docs; mark anything you
   couldn't check.
2. **Smoke-test.** Put a `harness_commands[<Harness>]` entry in the project's `project.json` and run
   `python3 tools/agents/setup smoke --harness "<Harness>"`. Fix what fails; record what the harness
   needed.
3. **Write the profile** here as `harnesses/<name>.md`, in the same sections, with the verified
   results marked.
4. **Contribute it back** to the master copy (a PR to the Baton repo), so the next project starts from it.

## Owner commands

The nine owner commands (`bt-think`, `bt-plan`, `bt-build`, `bt-fix`, `bt-review`, `bt-ship`,
`bt-status`, `bt-resume`, `bt-architecture`) set `disable-model-invocation: true`, which keeps their descriptions
out of the model's context. Claude Code and OpenCode honour it. Codex and Gemini CLI read
`.agents/skills` but don't, so they show the model the nine short descriptions.

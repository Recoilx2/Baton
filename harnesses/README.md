# Harness profiles

One file per harness: how Baton runs in it. A profile is knowledge, not config; the setup session reads it and records what applies in `project.json` and `project.md`. Tag each fact `[v: <how>]` (verified) or `[?]` (unverified); a smoke test (`tools/agents/setup smoke --harness <name>`) turns unverified into verified.

Sections: Launch (interactive), Resume line, Headless command, Model and effort, Sub-agent definitions, Permission allowlist, Guard on PATH, Signature, Exit codes, Logs, Project-scope config, Extras.

## A new harness

1. **Research:** its headless command, how model and effort are chosen, how sub-agents get their own, how to confirm which model ran, how permissions are allowed narrowly (never blanket auto), how the guard goes on PATH, how `AGENT_SIGNATURE` reaches its shell, where logs and project config live, which extras it supports.
2. **Smoke-test:** put a `harness_commands[<Harness>]` entry in `project.json` and run `python3 tools/agents/setup smoke --harness "<Harness>"`. Fix what fails.
3. **Write the profile** here as `harnesses/<name>.md`, and contribute it back to the master copy.

## Owner commands

The nine owner commands (`bt-think`, `bt-plan`, `bt-build`, `bt-fix`, `bt-review`, `bt-ship`, `bt-status`, `bt-resume`, `bt-architecture`) set `disable-model-invocation: true`, which keeps their descriptions out of the model's context. Claude Code and OpenCode honour it; Codex and Gemini CLI read `.agents/skills` but don't, so they show the model the nine short descriptions.

# Harness profiles

One file per harness: how Baton runs in it. A profile is knowledge, not config; the setup session reads it and records what applies in `project.json` and `project.md`. Tag each fact `[v: <how>]` (verified) or `[?]` (unverified); a smoke test (`tools/agents/setup smoke --harness <name>`) turns unverified into verified.

Sections: Launch (interactive), Resume line, Headless command, Model and effort, Sub-agent definitions, Permission allowlist, Guard on PATH, Signature, Exit codes, Logs, Project-scope config, Extras.

## A new harness

1. **Research:** its headless command, how model and effort are chosen, how sub-agents get their own, how to confirm which model ran, how permissions are allowed narrowly (never blanket auto), how the guard goes on PATH and whether it has a pre-tool-call hook to run `guard/tool_call_hook.py` (the call as JSON on stdin; exit 2 blocks it), how `AGENT_SIGNATURE` reaches its shell, where logs and project config live, which extras it supports.
2. **Smoke-test:** put a `harness_commands[<Harness>]` entry in `project.json` and run `python3 tools/agents/setup smoke --harness "<Harness>"`. Fix what fails.
3. **Tell Baton its permissions**, if it allowlists shell commands. A project declares the rules as `allowed_commands["<Harness>"]` in `project.json` (a list of `{"pattern": <glob>, "effect": "allow"|"deny"|"ask"}`; the last match wins, no match refuses) and the files it reads them from as `permission_files`. A harness worth sharing gets a small reader beside the others in `tools/agents/setup/allowlist.py` (`@adapter("<name>", files=(...))`). Either way `setup check` then judges its rules against the commands Baton's skills hand each role (`ROLE_COMMANDS`) and the ones no headless role may run (`NEVER`); with neither, it says it checks nothing for that harness. Shared code outside `setup/` never names a harness; a test fails if it does.
4. **Write the profile** here as `harnesses/<name>.md`, with an example allowlist that passes that check, and contribute it back to the master copy.

## Owner commands

The nine owner commands (`bt-think`, `bt-plan`, `bt-build`, `bt-fix`, `bt-review`, `bt-ship`, `bt-status`, `bt-resume`, `bt-architecture`) set `disable-model-invocation: true`, which keeps their descriptions out of the model's context. Claude Code and OpenCode honour it; Codex and Gemini CLI read `.agents/skills` but don't, so they show the model the nine short descriptions.

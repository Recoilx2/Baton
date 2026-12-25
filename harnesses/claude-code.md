# Harness profile: Claude Code

Knowledge, not config: it enables nothing. The setup session reads it, records what applies in `project.md` and `project.json`, and smoke-tests it (`tools/agents/setup smoke --harness "Claude Code"`).
Researched on Claude Code 2.1.326 to 2.1.335 (the VS Code extension's bundled binary), headless `--model opus --effort high --output-format json` reported `claude-opus-5-5`; smoke passed 15 of 15 and 17 of 17.
Tags: `[v: <how>]` verified; `[?]` unverified. Where an organisation allows only managed hooks, project hooks never run, and what needs a hook is unavailable.
In auto permission mode a session may refuse to launch another agent CLI from its Bash tool; the setup session then hands the smoke or launch command to the owner [v: 2026-12-03].

## Launch (interactive)

`AGENT_SIGNATURE=orchestrator claude`. With only the VS Code extension there is no `claude` on PATH; its binary is `~/.vscode-server/extensions/anthropic.claude-code-<version>/resources/native-binary/claude` and the folder changes with each version, so write `*` for the version in `harness_commands`. `relay.py`, `smoke` and `check` resolve it to the newest version, and `check` warns when a path pins one [v: 2.1.325]. A local install keeps it under `~/.vscode/extensions/` [?]. Or install the CLI.

## Resume line

`watch.py` prints the argv that starts a fresh orchestrator session whose first prompt is `/bt-resume`. Candidate: `claude "/bt-resume"` (`[prompt]` exists [v: `--help` 2.1.332]); that it arrives as the command, with the guard and signature in the shell, is [? an owner hand-run proves it].
Baton restarts fresh from a Report, so it uses neither `-c, --continue` nor `-r, --resume [value]`; `--fork-session`, `--from-pr [value]`, `--session-id`, `-n, --name` and `--bg` exist. There is no goal or loop flag; `--max-budget-usd` is print-only [v: `--help` 2.1.332].

## Headless command

```
claude -p "{prompt}" --allowedTools "<allowlist below>" --permission-prompts none
```

- The prompt goes first: `--allowedTools` takes a variadic list and would swallow it. `--permission-prompts none` denies a call that would prompt, so an unattended session never hangs [v: headless docs].
- Don't use `--bare` (it skips CLAUDE.md and `.mcp.json`, where Baton's rules arrive), `--dangerously-skip-permissions` or `bypassPermissions`. Since 2.1.302 `-p` starts in Manual mode unless something sets one.

```json
"Claude Code": ["claude", "-p", "{prompt}", "--allowedTools",
  "Bash(python3 tools/agents/ticket.py *),Bash(python3 tools/agents/job.py verify *),Bash(python3 tools/agents/job.py wait *),Bash(python3 tools/agents/job.py tail *),Bash(python3 tools/agents/job.py status *),Bash(python3 tools/agents/job.py revert-check *),Bash(python3 tools/agents/job.py merge *),Bash(python3 tools/agents/relay.py *),Bash(python3 tools/agents/watch.py *),Bash(python3 tools/agents/setup check *),Bash(git *),Bash(gh *),Bash(<verify command> *),Read,Edit,Write",
  "--permission-prompts", "none"]
```

This shape ran headless with no policy refusal, exit 0 [v: smoke, 2026-11-16]; an owner's enterprise policy may differ, and the smoke test decides per machine.

## Model and effort

`--model <model>` picks the model and `--effort low|medium|high|xhigh|max` the effort; which levels a model takes varies [?]. Where effort can't be set or checked, record `default`. `CLAUDE_CODE_EFFORT_LEVEL` overrides every effort setting, so setup checks it is unset [?]. Confirm the model that ran from the `--output-format json` result or the transcript (`"model":"claude-opus-5-5"` [v: 2.1.335]); effort isn't recorded there [?]. Quote it as the role's Model proof in `project.md`.

## Sub-agent definitions

`.claude/agents/<name>.md` (project) or `~/.claude/agents/` (user), frontmatter `model:` and `effort:`. `model:` is [v: 2.1.332, 2.1.335: the sub-agent's `agent-<id>.meta.json` under `~/.claude/projects/<project>/<session>/subagents/` records `"model":"claude-opus-5-5"`, which is its Model proof]; `effort:` is [?]. Write project-scope implementer and reviewer files with a one-line purpose pointing at `bt-work`. If `.gitignore` ignores Baton's `.claude/` files, `check` fails naming the rule and `check --fix` adds narrow exceptions.

## Permission allowlist

Narrow, never blanket. `Bash(<prefix> *)` is a prefix match and the space before `*` matters (`Bash(git diff *)` doesn't match `git diff-index`) [v: headless docs]; `Bash(<verify command> *)` also matches the bare command [v: smoke]. Allow what the example lists (the commands Baton's roles run) and the project's language tooling; never `job.py run` (it runs any command) or setup's commands other than `check`; `gh` is allowed whole, since the guard decides which writes pass. Anything else (`curl`, `touch`) is denied under `--permission-prompts none` and never hangs [v: smoke]. `Bash(git *)` includes `git push`; the git hooks keep pushes off `main`. `permissions.allow` in `.claude/settings.json` takes the same syntax. `ticket.py new` and `check` refuse a ticket whose Verify names a command the implementer's or a reviewer's `--allowedTools` and `permissions.allow` refuse, so the rule is added in a setup PR before the ticket is made ready.

## Guard on PATH, signature, exit codes, logs

- `setup check --fix` writes `env.PATH` (guard folder first) into the gitignored `.claude/settings.local.json`; the CLI and the extension both read it, no hooks needed [v: contract 4.5]. A relay or smoke child gets the guard first in its own environment. `CLAUDE_ENV_FILE` needs a hook.
- `AGENT_SIGNATURE` goes in the environment at launch; sub-agents `export` it in every shell command, since shell state doesn't persist.
- Exit 0 on success (even when a denied call was reported), 1 for an invalid flag [v: smoke]; SIGTERM exits 143 and records nothing for the interrupted turn, so send SIGINT first. A failure inside the run, such as missing auth, is the result on stdout.
- Output goes where the launcher sends it (`.work/smoke/<harness>/run.log`, `.work/relay/<id>/<seq>.log`). Transcripts are `~/.claude/projects/<project>/<session-id>.jsonl`; `--output-format json` returns the session ID and cost.

## Project-scope config

- Rules: `AGENTS.md` via `CLAUDE.md` (`@AGENTS.md`); skills in `.claude/skills/`; settings in `.claude/settings.json` (committed) and `settings.local.json` (machine-local).
- MCP servers: `.mcp.json` at the project root (or `claude mcp add --scope project`; the default scope is private to you). `${VAR}` and `${VAR:-default}` expand in `command`, `args`, `env`, `url` and `headers`; an unset variable leaves the literal text. `claude -p` loads project servers without asking [v: smoke].

## Extras

Enable only in the project's `.mcp.json`; never `claude mcp add --scope user` without the owner's OK. In headless mode MCP tools need an allowlist entry `mcp__<server>` [v: smoke].

- **Context7:** current library docs (`resolve-library-id`, `query-docs`); `{"type": "http", "url": "https://mcp.context7.com/mcp", "headers": {"Authorization": "Bearer ${CONTEXT7_API_KEY}"}}`; orchestrator and implementer. The key is optional; add `headers` only once it exists, or the literal `${CONTEXT7_API_KEY}` is sent. The variable name is our own choice; the owner keeps the key in a user-level environment outside the repo, and setup checks only that it is set. The smoke test calls `resolve-library-id` [v: smoke, no key].
- **DeepWiki:** public repositories' docs, no key; `{"type": "http", "url": "https://mcp.deepwiki.com/mcp"}`; orchestrator [v: smoke].
- **Playwright:** browser control, for web or UI projects (implementer, reviewer); `{"type": "stdio", "command": "npx", "args": ["@playwright/mcp@latest", ...]}` [v: smoke]. On Alpine (musl) its own chromium is a glibc build and can't run: add `--executable-path /usr/bin/chromium --headless`, plus `--no-sandbox` as root [v: Chromium 156].

## Not offered

No GitHub MCP with write tools, and no plugin that offers shell or git writes outside the guard.

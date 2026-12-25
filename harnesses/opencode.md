# Harness profile: OpenCode

Knowledge, not config: it enables nothing. Researched on `opencode` v2.3 to v2.4.5 (`--help`, opencode.ai/docs, probes and smoke runs).
Tags: `[v: <how>]` verified (smoke test, probe or `--help`, with the version); `[?]` unverified. Where facts differ, the newest probe (v2.4.4, 2026-12-04) wins.

## Launch (interactive)

`AGENT_SIGNATURE=orchestrator PATH="$PWD/tools/agents/guard:$PATH" opencode` [v: `opencode --help`; the guard recipe is Baton's own].

## Resume line

`watch.py` prints the argv that starts a fresh orchestrator session whose first prompt is `/bt-resume`. Candidate: `opencode --prompt "/bt-resume"` [v: `--help` v2.4.5: `--prompt, -p`]; that the prompt arrives as the command, with the guard and signature in the shell, [? an owner hand-run proves it; smoke is headless].
Baton restarts fresh from a Report, so it uses neither `--continue, -c` nor `--session, -s string`; `--fork` is on `run`. `--auto` is a blanket mode: never in a resume line. There is no goal or loop flag [v: `--help` v2.4.5].
An agent's shell may descend from the background service, which outlives the UI, so `watch.py` relies on its heartbeat there [?].

## Headless command

```
opencode run --standalone --agent <role> [--model <provider/model>] "{prompt}"
```

`harness_commands` entry:

```json
"OpenCode": ["opencode", "run", "--standalone", "--agent", "{role}", "{model_args}", "{prompt}"]
```

- `--agent <role>` loads `.opencode/agents/<role>.md` (`mode` subagent, primary or all); without it the built-in build agent runs. `{role}` is the role being run: `implementer`, or `reviewer` for `relay.py review` [v: probe v2.4.4].
- The run prints a `> <role> · <model>` header. On v2.4.5 it may be the first stderr line or stdout line 4, and it repeats before each tool step; `smoke` reads every line of both streams and reports `agent loaded` only when every header names the role. The full `check` warns on a command with no `--agent` [v: issue reports #68, #72].
- `--standalone` runs a private server, so the shell sees the launcher's environment (guard on PATH, `AGENT_SIGNATURE`). Without it the background service runs the shell, maybe as another user with its own environment, and the guard and signature may not arrive; the smoke test's `signature set` and `guard on path` checks confirm it [v: smoke test v2.3.2]. Fixing that needs a machine-wide change: ask the owner.
- `--auto` auto-approves everything not explicitly denied: never use it; use the permission rules below.
- `--format json` prints JSON events; `--file`, `--title`, `--archived` (keeps scripted sessions out of lists) also exist [v: `run --help`].

## Model and effort

`--model provider/model#variant` (`-m`) picks the model; the variant carries the effort and is per model. There is no effort flag; where a model has no variant, record effort as `default` in `project.json`. An invalid variant fails with "Variant unavailable for <model>: <v>" [v: trial v2.3.2].
`opencode models` lists `provider/model` names, not variants, and `opencode api model.list` is empty on v2.4.x: prove a variant by a real run [v: v2.4.1].
Proof of which model ran: run with `--format json`, take the session ID, then `opencode session export <sessionID>` and read `.info.model` (`{"id","providerID","variant"}`); quote it as the role's Model proof in `project.md` [v: v2.4.1].
Interactive and headless OpenCode can be different installs (another user, its own providers): offer models from the launching user's `opencode models`. `opencode auth list` shows names only; never `auth export` (it prints secrets) [v: 2026-11-25].

## Sub-agent definitions

`.opencode/agents/<name>.md` (project) or `~/.config/opencode/agents/` (user), frontmatter `model: provider/model#variant` and `mode: subagent`, or `agent.<name>.model` in `opencode.json`. `opencode debug agents` shows the resolved model [v: trial v2.3.2]. Baton writes project-scope implementer and reviewer files, each with a one-line purpose pointing at `bt-work` and the shell rule that the allowlist checks each part of a compound command, so one plain command per call.

## Permission allowlist

Permissions are an ordered `permissions` array of `{action, resource, effect}` in `opencode.json`; **the last matching rule wins**; `*` matches any characters, `/` included; a pattern ending in ` *` also matches the bare command; compound commands are split and each part is checked [v: opencode.ai/docs/permissions]. Baton **denies by default**: the first rule denies everything, then only what the roles need is allowed. Probe on v2.4.4:

- Actions: `*`, `read`, `edit`, `write`, `glob`, `grep`, `skill`, `shell`, `webfetch`, `websearch`, `subagent`, `question`, `execute`, `external_directory`, `browser`. MCP tools are `<server>_<tool>`; Code Mode is reached through `execute` and matched as `automation*`.
- A denied tool is removed from the model's tool list. A leading deny-all also wipes the default `external_directory` allow for `/tmp`, so it is allowed again below, with the worktree folder (`<workspace>/.worktrees/<repo>`, which setup creates).

```jsonc
{
  "permissions": [
    { "action": "*", "resource": "*", "effect": "deny" },
    { "action": "read", "resource": "*", "effect": "allow" },
    { "action": "edit", "resource": "*", "effect": "allow" },
    { "action": "write", "resource": "*", "effect": "allow" },
    { "action": "glob", "resource": "*", "effect": "allow" },
    { "action": "grep", "resource": "*", "effect": "allow" },
    { "action": "skill", "resource": "*", "effect": "allow" },
    { "action": "subagent", "resource": "*", "effect": "allow" },   // bt-implement's fresh self-check [v: probe v2.5.1]
    { "action": "shell", "resource": "python3 tools/agents/setup *", "effect": "ask" },
    { "action": "shell", "resource": "python3 *bt-setup/home.py*", "effect": "ask" },
    { "action": "shell", "resource": "python3 tools/agents/ticket.py *", "effect": "allow" },
    { "action": "shell", "resource": "AGENT_SIGNATURE=implementer#1 python3 tools/agents/ticket.py *", "effect": "allow" },
    { "action": "shell", "resource": "AGENT_SIGNATURE=reviewer#1 python3 tools/agents/ticket.py *", "effect": "allow" },
    { "action": "shell", "resource": "AGENT_SIGNATURE=reviewer#2 python3 tools/agents/ticket.py *", "effect": "allow" },
    { "action": "shell", "resource": "python3 tools/agents/watch.py *", "effect": "allow" },
    { "action": "shell", "resource": "python3 tools/agents/relay.py *", "effect": "allow" },
    { "action": "shell", "resource": "python3 tools/agents/job.py verify *", "effect": "allow" },
    { "action": "shell", "resource": "python3 tools/agents/job.py wait *", "effect": "allow" },
    { "action": "shell", "resource": "python3 tools/agents/job.py tail *", "effect": "allow" },
    { "action": "shell", "resource": "python3 tools/agents/job.py status *", "effect": "allow" },
    { "action": "shell", "resource": "python3 tools/agents/job.py revert-check *", "effect": "allow" },
    { "action": "shell", "resource": "python3 tools/agents/job.py merge *", "effect": "allow" },
    { "action": "shell", "resource": "python3 tools/agents/setup check *", "effect": "allow" },
    { "action": "shell", "resource": "git *", "effect": "allow" },
    { "action": "shell", "resource": "gh *", "effect": "allow" },
    { "action": "shell", "resource": "<verify command> *", "effect": "allow" },
    { "action": "external_directory", "resource": "/tmp", "effect": "allow" },
    { "action": "external_directory", "resource": "/tmp/**", "effect": "allow" },
    { "action": "external_directory", "resource": "<worktree folder>", "effect": "allow" },
    { "action": "external_directory", "resource": "<worktree folder>/**", "effect": "allow" },
    // only when Context7 is on:
    { "action": "context7_*", "resource": "*", "effect": "allow" }
  ]
}
```

This exact list ran on v2.4.4 [v: probe, 2026-12-04]; the `watch.py` and `relay.py` rules (orchestrator only) are [?]. **Never allow `execute`**: Code Mode reaches tools the list doesn't name. `tools/agents/setup check` warns when the first rule isn't the `*`/`*` deny, when `execute` or `automation*` is allowed (unless a later `*` deny cancels it), when the worktree folder and `<worktree folder>/**` aren't allowed as external directories (skipped when `roles.implementer.harness` names another harness), when `gh` reads aren't allowed, when `job.py run` is (allow only its `verify`, `wait`, `tail`, `status`, `revert-check` and `merge`: `run` runs any command), when a role's own commands (the ones Baton's skills hand it) aren't allowed, and when the setup rules are wrong. `ticket.py new` and `check` refuse a ticket whose Verify names a command this list refuses for the implementer or a reviewer (the verify command itself is fine), so the rule is added in a setup PR before the ticket is made ready. `smoke` proves the list refuses what it doesn't name (`allowlist refuses outside commands`; `unlisted tool refused`: a `webfetch` of a local server that must never be reached).

- Known limitation: OpenCode's built-in `opencode_worktree_remove` stays callable under the deny-all and no rule blocks it; the guard and hooks don't see it [v: probe v2.4.4]. Baton doesn't try to fix it.
- A command with no allow is refused at once ("Permission denied: shell") and the run carries on, exit 0 [v: smoke v2.3.2].
- The two `ask` rules sit before the `setup check *` allow, so `check` stays allowed. Setup is attended; a headless `opencode run` rejects an `ask` ("This non-interactive run cannot ask the user for permission"), and `--auto` approves an ask but not a deny [v: scratch test, 2026-11-23].
- `git *` includes `git push`; the git hooks keep pushes off `main`. A `policies` entry in managed config overrides project config and can only block.
- `gh *` is allowed whole: the guard first on PATH decides which writes pass, and reads are how agents see tickets and PRs. A `VAR=` prefix doesn't match an allow (`FOO=1 echo x` was refused), so `TICKET_CONTRACT_CALL=1 gh …` can't slip past the guard [v: scratch test, 2026-11-23]. If GraphQL refuses `gh pr create` for rate limit while REST has quota, `gh api repos/<owner>/<repo>/pulls --method POST -f title=… -f head=… -f base=… -F body=@file` makes the same PR and the guard permits it.

## Working directory

OpenCode's shell starts in the inherited `$PWD`, not the process's working directory; config discovery follows the real one (`opencode debug config`). Every launcher therefore sets `PWD` to the directory it runs in: `relay.py` and `smoke` do [v: runs, 2026-11-21].

## Worktrees

A Baton worktree (`<workspace>/.worktrees/<repo>/<branch>`) is the project directory when a session is launched there, so a deny of `external_directory` needs no extra rule. `relay.py` launches every session in the main checkout and the implementer makes its worktree after `claim`, so for it the worktree is an external directory: without the allow, relay-launched implementers could not read, edit or run commands there (one fell back to a worktree inside the repo, another routed commands through `job.py run -- sh -c 'cd <worktree> && …'`) [v: Iron-Fellowship #225, #226, v2.4.1]. The list's two rules (`<worktree folder>` and `<worktree folder>/**`) are the allow; `check` warns when a deny-first list lacks it, naming both rules with the real path.

## Guard on PATH, signature, exit codes, logs

- Launch with `PATH="$PWD/tools/agents/guard:$PATH"`; the relay and `smoke` put the guard first in the child's environment themselves. No project-config route for PATH is known [?]. `check --harness OpenCode` fails when `gh` in the shell is not the guard.
- `AGENT_SIGNATURE` goes in the launching environment [Baton's convention]; the smoke test checks that the shell sees it.
- A sub-agent's shell inherits the orchestrator's `AGENT_SIGNATURE`, and `--as` can't override it, so a sub-agent prefixes each `ticket.py` call with its own: `AGENT_SIGNATURE=reviewer#1 python3 tools/agents/ticket.py …`. The list allows that prefix for each identity by name, never `reviewer#*`: `*` would also match a second `VAR=` and a different command [v: pantry run, 2026-12-10]. `check` warns when one is missing while a sub-agent role is on OpenCode.
- Exit codes aren't documented: smoke measured 0 for a clean run (even with a refused shell call) and 1 for an invalid flag [v: smoke v2.3.2].
- `--print-logs` sends logs to stderr; `opencode debug paths` says where data, config and logs are [v: `--help`]. Baton relies on the launcher's own capture (`.work/smoke/<harness>/run.log`, `.work/relay/<id>/<seq>.log`).

## Plugin: guard hook and session-start check

`.opencode/plugins/baton.js` (template file, delivered by `setup install` and `sync`) gives OpenCode the two hooks `.claude/settings.json` gives Claude Code. It calls Baton's own Python, and does nothing where `tools/agents/` is missing.
- Project plugins load from `.opencode/plugins/*.js|ts`, found from a subfolder too; a bare `import { Plugin } from "@opencode/plugin"` needs no install; the export is `export default Plugin.define({ id, async setup(ctx) {} })`. v1 plain-function plugins don't run in v2 [v: probe runs v2.4.5, 2026-12-08; v1 shape from opencode.ai/v2/build/plugins/migrate-v1, not run].
- Guard: `ctx.tool.hook("execute.before", cb)`; the bash tool is `shell`, input `{command}`. Throwing blocks the call before it runs and the model receives the message; the plugin hands `tool_call_hook.py` Claude-shaped JSON and throws its stderr on exit 2 [v: BLOCKME probe and `gh pr merge 1` refused through the real script, v2.4.5].
- Session start: there is no such hook. `ctx.session.hook("context", cb)` runs before every model request and `event.system` is rebuilt each time, so the plugin appends `{ type: "text", text }` every time (a bare string is ignored) and runs `setup check --quick --harness OpenCode` once per `event.sessionID` [v: codeword probe, v2.4.5]. Sub-agent sessions get it too.
- Project directory: `ctx.location.project.directory` is the git root; `ctx.location.directory` is the launch folder and `process.cwd()` is not the project [v: probe from a subfolder, v2.4.5]. `node:child_process` `spawnSync("python3", ...)` returns status, stdout and stderr [v: probe].
- It loads and fires in `opencode run --standalone`, in `opencode run` through the background service, and in sub-agent sessions (a `general` sub-agent's `BLOCKME` was refused) [v: probe runs, v2.4.5]. Only the `shell` tool is seen: `opencode_worktree_remove` and MCP tools are not (see the known limitation above) [?].
- `check` warns when a project that uses OpenCode lacks the file. `smoke` line `plugin ran the guard`: the hook script writes `baton-guard-seen-hook` in the git common dir, the PATH shim writes `baton-guard-seen-path`, so that marker, cleared before the run, shows the plugin fired [v: smoke run v2.4.5, 2026-12-08; with the plugin file removed the line failed].

## Project-scope config

- Config: `opencode.json(c)` in the project or `.opencode/`; global `~/.config/opencode/`; managed `/etc/opencode` outranks both. Rules: `AGENTS.md` [?]; skills in `.agents/skills/`. `opencode debug config` lists every source a run loads: check it before assuming a global plugin or rules file conflicts with Baton, and don't remove one without the owner's OK. A global config can hold API keys in plain text: never print it.
- MCP servers: `mcp.servers.<name>`, a remote one is `{"type": "remote", "url": "..."}`; a managed config may already define servers; `{env:VAR}` inserts an environment variable [v: opencode.ai/docs/config; smoke].
- `opencode mcp add` and `opencode plugin add` write the **global** config: don't run them. Edit the project's `opencode.json` by hand.

## Extras

Enable only in the project's `opencode.json`; never `mcp add` or `plugin add` without the owner's OK.

### Serena's shell bypasses the allowlist

Baton doesn't offer Serena; this is the fact behind the guard `check` runs when Serena is configured anywhere for OpenCode.
- Its shell runs commands the project's `shell` rules never see [v: setup run and 64-command pilot, 2026-11-21].
- Deny `serena_*` (or, for its REPL interface, `serena_serena_repl`): `{"action": "serena_*", "resource": "*", "effect": "deny"}`; the deny-all already covers it, `check` fails when the shell is allowlisted, Serena is configured and no such deny is in force, and it fails an allow of `serena_*` [v: probe v2.4.1].
- OpenCode reaches MCP tools, Serena's included, through `execute`; the list never allows it, and denying `execute` alone leaves `serena_serena_repl` callable [v: run logs, 2026-12-03].

### Context7
Current library docs: `resolve-library-id` and `query-docs`; remote `https://mcp.context7.com/mcp`; roles orchestrator and implementer. The key is optional, sent as `Authorization: Bearer {env:CONTEXT7_API_KEY}` (`{env:}` inside remote headers [?]; the variable name is our own choice); the owner keeps it in a user-level environment outside the repo, and setup checks only that it is set, in this session or a login shell. The smoke test calls `resolve-library-id` [v: smoke v2.3.2, no key]. `setup extras enable Context7` writes the server entry (with the headers once the key exists) and the `context7_*` allow rule into `opencode.json`, each only if absent.

### DeepWiki
Questions about public repositories' docs, no key; remote `https://mcp.deepwiki.com/mcp`; orchestrator. The smoke test calls one tool [v: smoke v2.3.2]. Project-scope: `mcp.servers.deepwiki = {"type": "remote", "url": "https://mcp.deepwiki.com/mcp"}`.

### Playwright
Browser control through MCP, for web or UI projects: implementer and reviewer. Needs Node or Bun and a browser. `npx @playwright/mcp@latest` works through OpenCode; the smoke log shows `browser_navigate` answered [v: smoke v2.3.2]. On Alpine (musl) Playwright's own chromium is a glibc build and can't run: use the system Chromium (`--executable-path /usr/bin/chromium --headless`, plus `--no-sandbox` as root) [v: Chromium 156]. Project-scope: `mcp.servers.playwright = {"type": "local", "command": ["npx", "@playwright/mcp@latest", ...]}`.

## Not offered

No GitHub MCP with write tools, and no plugin that offers shell or git writes outside the guard.

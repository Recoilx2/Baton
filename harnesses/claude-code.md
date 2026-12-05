# Harness profile: Claude Code

Knowledge, not config: it enables nothing. The setup session reads it, records
what applies in the project's `project.md` and `project.json`, and smoke-tests
it (`setup.py smoke --harness "Claude Code"`). Last researched 2026-11-21 against
Claude Code 2.1.326 (the VS Code extension's bundled binary resolved by `setup.py survey`);
`--model`, `--effort low|medium|high|xhigh|max`, `-p/--print`, `--allowedTools` and
`--permission-prompts` were re-checked on that binary (again on 2.1.332, 2026-11-25, and on 2.1.335, 2026-12-03: `setup.py smoke --harness "Claude Code" --role reviewer` passed 15 of 15 both times; `--effort` values low, medium, high, xhigh, max in `--help` on 2.1.335), and a headless
`--model opus --effort high --output-format json` run reported `claude-opus-5-5`.
Facts are marked
`[verified: source]` or `[unverified]`.

A second 2026-12-03 run on 2.1.335, in an existing Python project (the VS Code extension binary, Alpine/musl): `setup.py smoke --harness "Claude Code" --role reviewer` with model_args `--model claude-opus-5-5 --effort high` passed 17 of 17 (RTK extra only), and the session transcript recorded `"model":"claude-opus-5-5"` [verified: smoke test, 2026-12-03]. Effort is still [unverified] there: it is not recorded in the transcript.

A Claude Code session in auto permission mode may refuse to launch another agent CLI (`opencode run`, `claude -p`) from its Bash tool; the setup session then hands the smoke or launch command to the owner (as the bt-setup skill says). Once the owner had run smoke once, later smoke runs from the session were allowed [verified: setup run, 2026-12-03].

Where an organisation allows only managed hooks, project hooks never run. Items below
that need a hook are marked "needs a hook" and are unavailable under that policy.

## Launch (interactive)

`AGENT_SIGNATURE=orchestrator claude`
[verified: README, used since 3.x]

VS Code only, no `claude` on PATH: the bundled binary is
`~/.vscode-server/extensions/anthropic.claude-code-<version>/resources/native-binary/claude`
(remote) [verified: found and run with `--version` and `--help`, 2.1.325]. The folder
changes with each extension version (four versions sat side by side here on 2026-11-22),
so write it in `harness_commands` with `*` for the version:
`~/.vscode-server/extensions/anthropic.claude-code-*/resources/native-binary/claude`.
`relay.py`, `setup.py smoke` and `check` resolve it to the newest version; `check` warns
when a path pins one. A local (non-remote) VS Code install keeps it under
`~/.vscode/extensions/` [unverified]. Or install the CLI.

## Headless command

```
claude -p "{prompt}" --allowedTools "<allowlist below>" --permission-prompts none
```

- `-p` prints the response and exits [verified: `--help`, code.claude.com/docs/en/headless].
- The prompt goes first: `--allowedTools` takes a variadic list, so a prompt placed
  after it would be read as a tool name [verified: `--help` shows `<tools...>`].
- `--permission-prompts none` (v2.1.259+): a call that would prompt is denied instead
  of waiting, so an unattended session never hangs [verified: headless docs].
- Without `--bare`, `-p` reads CLAUDE.md, skills, project settings and `.mcp.json`
  [verified: headless docs]. Do not use `--bare`: it skips CLAUDE.md and `.mcp.json`
  servers, and Baton's rules arrive through them.
- No `--dangerously-skip-permissions`, and no `--permission-mode bypassPermissions`.
- Since v2.1.302 `-p` starts in Manual mode when nothing sets a mode [verified: headless docs].

`harness_commands` entry (a list; `{prompt}` is replaced, `{prompt_file}` also works):

```json
"Claude Code": ["claude", "-p", "{prompt}", "--allowedTools",
  "Bash(python3 tools/agents/ticket.py *),Bash(python3 tools/agents/setup.py check *),Bash(git *),Bash(<verify command> *),Read,Edit,Write",
  "--permission-prompts", "none"]
```

Run with the extension's binary (full path) on the sandbox machine, this exact shape ran headless with no policy refusal: `--allowedTools` and `--permission-prompts none` were accepted, exit 0 [verified: smoke test 2026-11-16]. Whether the owner's own enterprise policy differs is still decided per machine by the smoke test.

## Model and effort

`claude --model <model>` chooses the model, and `--effort low|medium|high|xhigh|max` sets the
effort, but which levels a model accepts depends on the model [unverified]. Where effort cannot be
set or checked, record `default` in `project.json`. The environment variable
`CLAUDE_CODE_EFFORT_LEVEL` overrides every effort setting, including `--effort` and the agent files
below, so setup checks that it is unset before trusting any effort value [unverified]. Confirm the
model that ran from the `--output-format json` result or the session transcript [unverified]; quote
it as the role's Model proof line in `project.md`.
`harness_commands` may place the verified flags among the `{model_args}` words [unverified].

## Sub-agent definitions

Agent definition files for sub-agents live in `.claude/agents/<name>.md` (project) or
`~/.claude/agents/` (user), with YAML frontmatter `model:` and `effort:` [verified for `model:`, 2026-11-25, 2.1.332, and again 2026-12-03, 2.1.335 (the meta file also records `"pickedEffortModel":"claude-opus-5-5"`, a model name, not an effort value): a headless `-p` run asked for the project's `reviewer` sub-agent (`model: opus`, `effort: high`); `~/.claude/projects/<project>/<session>/subagents/agent-<id>.meta.json` recorded `"agentType":"reviewer"`, `"model":"claude-opus-5-5"`]; `effort:` is [unverified]: the meta file doesn't record it. That meta file is the sub-agent's Model proof. If the project's `.gitignore` ignores Baton's `.claude/` files, `setup.py check` fails naming the rule and `check --fix` adds narrow exceptions (from contract 7.7; Recoilx2/baton#52). Write the
implementer's and reviewer's files in project scope, each with a one-line purpose pointing at
`bt-work`; their `model_args` in `project.json` come from the headless flags above once a trial run
proves them.

## Permission allowlist

Narrow, never blanket. Syntax: `Bash(<prefix> *)`, the trailing ` *` is a prefix match;
the space before `*` matters (`Bash(git diff *)` does not match `git diff-index`)
[verified: headless docs]. `Bash(<verify command> *)` also matches the bare verify command with no arguments [verified: smoke test 2026-11-16]. Allow: `ticket.py`, `setup.py check` (the session-start check
and the smoke probe), `git`, the project's verify command, language tooling the project
needs, plus `Read`, `Edit`, `Write`. Anything else (for example `curl`, `touch`) is denied
under `--permission-prompts none` (`touch` refused, never prompted or hung [verified: smoke test 2026-11-16]). `Bash(git *)` includes `git push`; the git hooks
(`core.hooksPath`) keep pushes off `main`. For a persistent setting instead of a flag,
`permissions.allow` in `.claude/settings.json` takes the same rule syntax [verified: headless
docs link to the settings reference; not read in full].

## Guard on PATH

`setup.py check --fix` writes `env.PATH` (guard folder first) into the gitignored
`.claude/settings.local.json`; the CLI and the VS Code extension both read it
[verified: contract 4.5, run with the extension's binary]. A headless child launched by
the relay or smoke test also gets the guard first in its own environment. No hooks needed.
`CLAUDE_ENV_FILE` is for hooks only: it needs a hook, so it is unavailable where hooks are managed-only.

## Signature

`AGENT_SIGNATURE` in the environment at launch, per session; sub-agents `export` it in
every shell command (shell state doesn't persist) [verified: README, 4.x runs].

## Exit codes

0 on success (a clean run, even one where a denied call was reported), an invalid flag exits 1 [verified: smoke test 2026-11-16]; nonzero when the run fails; SIGTERM exits 143 and records no result for
the interrupted turn; send SIGINT to end a turn first [verified: headless docs]. A
failure inside the run (for example missing auth) is printed as the result on stdout.

## Logs

Stdout and stderr go wherever the launcher sends them (smoke: `.work/smoke/<harness>/run.log`;
relay: `.work/relay/<id>/<seq>.log`). Session transcripts are
`~/.claude/projects/<project>/<session-id>.jsonl`, `<project>` being the working directory
with non-alphanumerics replaced by `-`; `-p` sessions are kept out of the picker but
resumable by ID [verified: code.claude.com/docs/en/sessions]. `--output-format json`
returns the session ID and cost [verified: headless docs].

## Project-scope config

- Rules: `AGENTS.md` via `CLAUDE.md` (`@AGENTS.md`); skills `.claude/skills/` [verified: README].
- Settings: `.claude/settings.json` (committed), `.claude/settings.local.json` (machine-local) [verified].
- MCP servers: `.mcp.json` at the project root, or
  `claude mcp add --scope project <name> ...`; the default scope is local and private to you,
  not the project [verified: code.claude.com/docs/en/mcp]. `${VAR}` and `${VAR:-default}` expand in
  `command`, `args`, `env`, `url` and `headers`; an unset variable leaves the literal text in
  place [verified: same page].
- Interactive sessions ask before using a project server; `claude -p` loads them without asking
  [verified: same page; [verified: smoke test 2026-11-16]: `.mcp.json` servers loaded and answered with no approval step].

## Extras

Enable only in `.mcp.json` of the project. Never `claude mcp add --scope user` and never
`rtk init -g` without the owner's explicit OK. In headless mode MCP tools also need an
allowlist entry: `mcp__<server>` (the `.mcp.json` server name) let `context7` and `deepwiki` tools run [verified: smoke test 2026-11-16]; without it they are denied.

### RTK
- what: filters and compacts shell output before it reaches the model.
- roles: implementer, only where no hook is needed.
- install: `rtk init` installs a Claude Code hook [verified: `rtk init --help`].
- verify: `rtk --version`; the smoke test also checks the verify command's last line is unfiltered.
- needs: a hook. Unavailable where hooks are managed-only (project hooks never run). Enabled anyway, the smoke test passed (`rtk --version` runs, the verify command's last line unfiltered), but vacuously: with no hook RTK filters nothing, so a pass here does not show RTK is active [verified: smoke test 2026-11-16].
- session-start: none (empty).
- project-scope: needs a hook, so unavailable where hooks are managed-only. Evidence must come from unfiltered output wherever RTK is on.
- smoke's `extra RTK evidence` check fails when the verify command prints nothing on success; the detail is in `harnesses/opencode.md` (RTK) [verified: smoke test, 2026-12-03].

### Serena
- what: symbol-aware code search and edits over language servers; about 20+ tools [unverified count].
- roles: implementer, reviewer.
- install: `serena` on PATH, for example via `uv tool install` from the Serena project [unverified for this machine; not tested in the 2026-11-16 smoke run: `serena` was not on PATH and `uv tool install` writes outside the project].
- verify: `serena --help` runs; the smoke test has the harness call one Serena tool.
- needs: Python/uv and a language server per language.
- session-start: "Activate the project in Serena and use it for symbol search and edits."
- project-scope: `claude mcp add --scope project serena -- serena start-mcp-server --context claude-code --project .`
  [verified for the command shape: oraios.github.io/serena client page, which uses `--project "$(pwd)"`;
  `.` instead of an absolute path (so `.mcp.json` carries no machine path) is unverified].
  Activate per project once at setup (Serena project activation and onboarding). Serena's
  optional SessionStart hook needs a hook, so it is unavailable where hooks are managed-only; the session-start line replaces it.
- In Serena's `claude-code` context there is no `get_current_config` tool (the one `setup.py`'s smoke names); the smoke model picked `list_memories`, which was refused because it was not in `--allowedTools`. If Serena is enabled for a Claude Code role, allowlist the tool the smoke will call [verified: smoke test, 2026-12-03].
- smoke's `extra Serena binary` check is described in `harnesses/opencode.md` (Serena) and applies here too; since 7.11 smoke checks only the extras that apply to the role it smokes, so a reviewer smoke on Claude Code skips an extra enabled only for the implementer [verified: smoke test, 2026-12-03; fixed in 7.11].

### Context7
- what: current library docs; 2 tools, `resolve-library-id` and `query-docs` [verified: github.com/upstash/context7].
- roles: orchestrator (for specs), implementer.
- install: nothing local; remote server `https://mcp.context7.com/mcp` [verified: same page].
- verify: the smoke test has the harness call `resolve-library-id` [verified: smoke test 2026-11-16]: answered with no key set (the check only WARNs that `CONTEXT7_API_KEY` is unset). Project entry without the `headers` block works; with the block and the variable unset the literal `${CONTEXT7_API_KEY}` would be sent, so add `headers` only once the key exists.
- needs: a key is optional but recommended, passed as `Authorization: Bearer <key>` [verified: same page].
  Use the variable `CONTEXT7_API_KEY` and reference it as `"Authorization": "Bearer ${CONTEXT7_API_KEY}"`
  in `.mcp.json` [`${VAR}` expansion in headers verified: Claude Code MCP docs; the name `CONTEXT7_API_KEY`
  is Context7's own name in other clients' docs but is not stated for Claude Code: unverified as an official
  name, and since we choose the name in our own config, any name works]. The owner puts the key in a
  user-level environment outside the repo; setup only checks the variable is set, never its value.
- session-start (orchestrator): "When a spec or research note names a library or API, check the current version's docs with Context7 before writing it down (bt-to-spec, bt-research)."
- session-start (implementer): "Before calling a library API not already used the same way in this codebase, or when an error suggests the API changed or doesn't exist, look it up in Context7."
- project-scope: `.mcp.json` entry `{"type": "http", "url": "https://mcp.context7.com/mcp", "headers": {"Authorization": "Bearer ${CONTEXT7_API_KEY}"}}`.

### DeepWiki
- what: questions about public repositories' docs; 3 tools, no key [unverified; from the design].
- roles: orchestrator.
- install: nothing local; remote server `https://mcp.deepwiki.com/mcp` [verified: smoke test 2026-11-16]: connected from the project `.mcp.json` as `{"type": "http", "url": ...}`, no key.
- verify: the smoke test has the harness call one DeepWiki tool [verified: smoke test 2026-11-16]: a tool answered (the tool name was not recorded; `read_wiki_structure` still unverified).
- needs: network; public repositories only.
- session-start: "When researching or comparing an external library or project, ask DeepWiki before reading its source."
- project-scope: `.mcp.json` entry with `"type": "http"` and that URL.

### Playwright
- what: browser control through MCP; about 25 tools [unverified].
- roles: implementer, reviewer, on web or UI projects only.
- install: `npx @playwright/mcp@latest` [verified: smoke test 2026-11-16]: the server starts. Browsers are a machine-wide binary, inert until a project enables it. On glibc hosts the Playwright-managed browser works as is. On Alpine (musl) the Playwright-managed chromium is a glibc build and cannot execute (`spawn .../chrome ENOENT`); use the system Chromium (`apk add chromium`, owner's call) through `--executable-path /usr/bin/chromium --headless`, plus `--no-sandbox` when running as root [verified: smoke test 2026-11-16, Chromium 156: the Playwright tool call answered].
- verify: the smoke test has the harness call one Playwright tool; passed on Claude Code with the allowlist entry `mcp__playwright` [verified: smoke test 2026-11-16]. The run log records only the result line, so the exact tool name the harness called is [unverified] there (OpenCode's log names `browser_navigate`).
- needs: Node and a browser download.
- session-start: "When checking a web or UI change, use the browser to explore and debug; proof is a Playwright test in the verify command, and a manual click-through is never evidence." (Our wording: the design had the rule but no line.)
- project-scope: `.mcp.json` stdio entry `{"type": "stdio", "command": "npx", "args": ["@playwright/mcp@latest", "--executable-path", "/usr/bin/chromium", "--headless", "--no-sandbox"]}`; drop `--executable-path` on a glibc host with Playwright's own browser, and add `mcp__playwright` to `--allowedTools` [verified: smoke test 2026-11-16].

## Not offered

No GitHub MCP with write tools, and no plugin that offers shell or git writes outside the guard.

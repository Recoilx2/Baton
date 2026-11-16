# Harness profile: OpenCode

Knowledge, not config: it enables nothing. Last researched 2026-11-16 against the installed
`opencode v2.3.0` (`opencode --help`, `opencode run --help`) and opencode.ai/docs. Facts are
marked `[verified: source]` or `[unverified]`. Nothing here was exercised end to end on a
real provider; the smoke test (`setup.py smoke --harness OpenCode`) is what decides.

## Launch (interactive)

`AGENT_SIGNATURE="orchestrator · OpenCode · <Model>" PATH="$PWD/tools/agents/guard:$PATH" opencode`
[verified: `opencode --help` shows `opencode <subcommand> [flags] [<directory>]`; the guard recipe is Baton's own].

## Headless command

```
opencode run --standalone [--model <provider/model>] "{prompt}"
```

- `opencode run [flags] [message...]` runs one message and exits [verified: `opencode run --help`].
  Flags that matter: `--model provider/model#variant`, `--agent`, `--format default|json`,
  `--file`, `--title`, `--archived` (keeps scripted sessions out of lists), `--session`, `--continue`
  [verified: same help].
- `--auto` auto-approves everything not explicitly denied [verified: help]. It is a blanket mode:
  **do not use it**; use the permission rules below.
- v2 talks to a background service by default and `--standalone` runs a private server
  [verified: help]. Which process runs the shell tool, and so whose environment (PATH with the
  guard, `AGENT_SIGNATURE`) the shell sees, is **[unverified]**. Use `--standalone` so the child's
  environment is the launcher's, and let the smoke test's "signature set" and "guard on path" checks
  confirm it. If they fail without it, the guard must go on PATH in the service's own environment,
  which is machine-wide: ask the owner first.

`harness_commands` entry:

```json
"OpenCode": ["opencode", "run", "--standalone", "{prompt}"]
```

## Permission allowlist

Rules live in the project's `opencode.json`, an ordered `permissions` array, **the last matching
rule wins**, so put the broad deny first, then the specific allows. `*` matches any characters
(including `/`), a pattern ending in ` *` also matches the bare command, and compound commands
are split and each part checked [verified: opencode.ai/docs/permissions, for V2: the older V1 names
`permission`, `bash`, `task` differ]:

```jsonc
{
  "permissions": [
    { "action": "shell", "resource": "*", "effect": "deny" },
    { "action": "shell", "resource": "python3 tools/agents/ticket.py *", "effect": "allow" },
    { "action": "shell", "resource": "python3 tools/agents/setup.py check *", "effect": "allow" },
    { "action": "shell", "resource": "git *", "effect": "allow" },
    { "action": "shell", "resource": "<verify command> *", "effect": "allow" }
  ]
}
```

The first rule matters for headless: "if no rule matches, OpenCode asks" [verified: same page], and what
`opencode run` does when asked with nobody there is [unverified], so an explicit deny avoids a hang.
`git *` includes `git push`; the git hooks keep pushes off `main`. Whether `edit` and `read` need
their own rules in headless mode is [unverified]: add `{ "action": "edit", "resource": "*", "effect": "allow" }`
if the smoke test shows edits refused. A `policies` entry set globally or by managed config overrides
project config and can only block [verified: same page].

## Guard on PATH

Launch with `PATH="$PWD/tools/agents/guard:$PATH"` (interactive recipe above); the relay and the smoke test
put the guard first in the child's environment themselves. No project-config route for PATH is known
[unverified]. `setup.py check --harness OpenCode` fails when `gh` in the shell is not the guard.

## Signature

`AGENT_SIGNATURE` in the launching environment [verified: Baton's own convention]; whether the shell tool
inherits it is [unverified] (see `--standalone` above); the smoke test checks.

## Exit codes

Not documented in `--help` or on the pages read [unverified]. The smoke test records 0 for a clean run
and what an invalid flag gives.

## Logs

`--print-logs` sends logs to stderr; `--log-level` sets the minimum [verified: `--help`].
`opencode debug paths [data|config|cache|state|log|...]` prints where things are [verified: `--help`
lists it]; it failed on this machine with "Unrecognized flag: --server", so the actual paths are
[unverified here]. The launcher's own capture (`.work/smoke/<harness>/run.log`, `.work/relay/<id>/<seq>.log`)
is what Baton relies on.

## Project-scope config

- Config: `opencode.json` or `opencode.jsonc` in the project directory, or `.opencode/`; global is
  `~/.config/opencode/opencode.json(c)`; managed `/etc/opencode` outranks both. Precedence runs
  global, then project, then managed [verified: opencode.ai/docs/config].
- Rules: `AGENTS.md` [unverified for v2]; skills in `.agents/skills/` [verified: README, how Baton installs them].
- MCP servers: `mcp.servers.<name>` with `type` and, for local servers, a `command` array; remote server
  fields (url, headers, OAuth) are [unverified: not covered by the pages read]. `{env:VAR}` inserts an environment
  variable, a missing one becoming an empty string [verified: opencode.ai/docs/config].
- `opencode mcp add` and `opencode plugin add` write the **global** configuration
  (`plugin add` says so in its help: "add it to the global configuration") [verified: `--help`]. For project
  scope, edit the project's `opencode.json` by hand and do not run them.
- Plugins: a `plugins` array in config, a string or `{ "package": ..., "options": ... }` [verified: config docs].

## Extras

Enable only in the project's `opencode.json` (or `.opencode/`). Never `opencode mcp add` or
`opencode plugin add` and never `rtk init -g` without the owner's explicit OK.

### RTK
- what: filters and compacts shell output before it reaches the model.
- roles: implementer; the one extra that works here with no hook, through a plugin.
- install: `rtk init --opencode` installs the OpenCode plugin [verified: `rtk init --help`, rtk 1.2.0];
  needs OpenCode 1.18.29 or newer [design note; installed is v2.3.0, so met].
- verify: `rtk --version`; the smoke test checks the verify command's last line is unfiltered.
- needs: the plugin. Whether `rtk init --opencode` can be project-scoped (without `-g`, "local project file"
  in the help text) is [unverified]; if it can't, ask the owner before going global.
- session-start: none (empty); it applies automatically.
- project-scope: [unverified] a `plugins` entry in the project's `opencode.json`.

### Serena
- what: symbol-aware code search and edits; about 20+ tools [unverified count]. Not redundant with
  OpenCode's LSP (diagnostics only, off by default) [design note, unverified].
- roles: implementer, reviewer.
- install: `serena` on PATH [unverified for this machine].
- verify: `serena --help` runs; the smoke test has the harness call one Serena tool.
- needs: Python/uv and a language server per language.
- session-start: "Activate the project in Serena and use it for symbol search and edits." OpenCode will not use it unless told.
- project-scope: `opencode.json` `mcp.servers.serena = {"type": "local", "command": ["serena", "start-mcp-server", "--context", "ide", "--project", "."]}`
  (`--context ide` is what Serena's page recommends for terminal clients, naming opencode among them;
  OpenCode-specific steps are not on that page: [unverified]). Activate per project once at setup.

### Context7
- what: current library docs; 2 tools, `resolve-library-id` and `query-docs` [verified: github.com/upstash/context7].
- roles: orchestrator (for specs), implementer.
- install: nothing local; remote `https://mcp.context7.com/mcp` [verified: same page].
- verify: the smoke test has the harness call `resolve-library-id`.
- needs: an optional key sent as `Authorization: Bearer <key>` [verified: Context7 docs, OpenCode example]. Use
  `"Authorization": "Bearer {env:CONTEXT7_API_KEY}"` [`{env:...}` verified in OpenCode config docs; whether it
  applies inside a remote server's headers is unverified]. `CONTEXT7_API_KEY` appears in Context7's docs for
  other clients only: unverified as the name for OpenCode, but we choose it in our own config. The owner keeps the
  key in a user-level environment outside the repo; setup checks only that it is set.
- session-start (orchestrator): "When a spec or research note names a library or API, check the current version's docs with Context7 before writing it down (bt-to-spec, bt-research)."
- session-start (implementer): "Before calling a library API not already used the same way in this codebase, or when an error suggests the API changed or doesn't exist, look it up in Context7."
- project-scope: `opencode.json` `mcp.servers.context7` as a remote server [field names unverified].

### DeepWiki
- what: questions about public repositories' docs; 3 tools, no key [unverified; from the design].
- roles: orchestrator.
- install: nothing local; remote `https://mcp.deepwiki.com/mcp` [unverified].
- verify: the smoke test has the harness call one DeepWiki tool.
- needs: network; public repositories only.
- session-start: "When researching or comparing an external library or project, ask DeepWiki before reading its source."
- project-scope: `opencode.json` `mcp.servers.deepwiki` as a remote server [field names unverified].

### Playwright
- what: browser control through MCP; about 25 tools [unverified].
- roles: implementer, reviewer, on web or UI projects only.
- install: the OpenCode config page's own example runs `["bunx", "@playwright/mcp"]` [verified: opencode.ai/docs/config];
  `npx` works the same way [unverified]. Browsers are a machine-wide binary, inert until a project enables them.
- verify: the smoke test has the harness call one Playwright tool.
- needs: Node or Bun and a browser download.
- session-start: "When checking a web or UI change, use the browser to explore and debug; proof is a Playwright test in the verify command, and a manual click-through is never evidence." (Our wording: the design had the rule but no line.)
- project-scope: `opencode.json` `mcp.servers.playwright = {"type": "local", "command": ["npx", "@playwright/mcp@latest"]}`.

## Not offered

No GitHub MCP with write tools, and no plugin that offers shell or git writes outside the guard.

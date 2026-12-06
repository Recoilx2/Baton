# Harness profile: OpenCode

Knowledge, not config: it enables nothing. Last researched 2026-11-21 against the installed
`opencode v2.3.2` (`opencode --help`, `opencode run --help`, `opencode api model.list`) and opencode.ai/docs. Facts are
marked `[verified: source]` or `[unverified]`. The smoke test (`setup.py smoke --harness OpenCode --role implementer`) ran end to end on 2026-11-21 (23 of 23 checks, with DeepWiki, Context7, RTK and Playwright enabled); items below say what it proved. Re-checked 2026-11-25 against `opencode v2.4.1` in a live project (Iron Fellowship PbP): `setup.py smoke --harness OpenCode --role implementer` passed 15 of 15 with no extras and `--model opencode-go/hy4-flash-free#high`; the changes found are marked 2026-11-25 below. Re-checked 2026-12-03 (before 7.10's smoke checks), on `opencode v2.4.1` in the same project: `setup.py smoke --harness OpenCode --role implementer` passed 15 of 15 with no extras and `--model opencode-go/deepseek-v4.1-flash#high`; and on `opencode v2.4.4` in an existing Python project: it passed 20 of 20 with RTK (the global `~/.config/opencode/plugins/rtk.ts` plugin) and Serena enabled [verified: `opencode --version` and smoke tests, 2026-12-03]. Facts from those two runs are marked 2026-12-03 below; the 2026-12-04 probe on 2.4.4 (permissions, `--agent`) is newer and wins where they differ. Providers can be listed with `opencode auth list` (names and state only; never `auth export`, which prints secrets) and models with `opencode models` [verified: smoke test 2026-11-21].

## Launch (interactive)

`AGENT_SIGNATURE=orchestrator PATH="$PWD/tools/agents/guard:$PATH" opencode`
[verified: `opencode --help` shows `opencode <subcommand> [flags] [<directory>]`; the guard recipe is Baton's own].

## Headless command

```
opencode run --standalone --agent <role> [--model <provider/model>] "{prompt}"
```

`opencode run --model …` alone runs the built-in build agent, so `.opencode/agents/<role>.md` never loads. `--agent <role>` loads that file, whether its `mode` is `subagent`, `primary` or `all`; the run's first output line is `> <role> · <model>` [verified: probe on OpenCode 2.4.4, 2026-12-04]. On 2.4.5 the header's stream and position vary: the first line of stderr in #68's report, and line 4 of stdout after the model's text in #72's log, repeated before each tool step [issue report #68 from Iron-Fellowship, 2026-12-05; issue report #72 from Novel-Crafter-V2, run log of 2026-12-06; not probes we ran]. `setup.py smoke` reads every line of both streams and reports `agent loaded` when there is a header and every header names the role, and the full `check` warns on a command with no `--agent`; `{role}` in `harness_commands` is replaced by the role being run (`implementer`, or `reviewer` for `relay.py review`).

- `opencode run [flags] [message...]` runs one message and exits [verified: `opencode run --help`].
  Flags that matter: `--model provider/model#variant`, `--agent`, `--format default|json`,
  `--file`, `--title`, `--archived` (keeps scripted sessions out of lists), `--session`, `--continue`
  [verified: same help].
- `--auto` auto-approves everything not explicitly denied [verified: help]. It is a blanket mode:
  **do not use it**; use the permission rules below.
- v2 talks to a background service by default and `--standalone` runs a private server
  [verified: help]. Which process runs the shell tool decides whose environment (PATH with the
  guard, `AGENT_SIGNATURE`) the shell sees: with `--standalone` the launcher's, so the guard and signature arrived and the whole probe passed; without it the background service runs the shell, as it may on another user with its own environment (below) [verified: smoke test 2026-11-16]. Use `--standalone` so the child's
  environment is the launcher's, and let the smoke test's "signature set" and "guard on path" checks
  confirm it. If they fail without it, the guard must go on PATH in the service's own environment,
  which is machine-wide: ask the owner first.

`harness_commands` entry:

```json
"OpenCode": ["opencode", "run", "--standalone", "--agent", "{role}", "{model_args}", "{prompt}"]
```

Sandbox machine note [re-checked 2026-11-21]: on this machine `/usr/local/bin/opencode` and `/usr/local/bin/opencode-bin` are symlinks to the same `opencode.exe`, so the wrapper no longer injects `--server`: both accept `--standalone`, and `opencode run --standalone` exits 0 [verified: `file /usr/local/bin/opencode*`, and a trivial `run --standalone` with each]. The earlier note that the wrapper adds `--server http://127.0.0.1:4096` no longer applies here; still record `/usr/local/bin/opencode-bin` in `harness_commands` for clarity. Without `--standalone` the background service may run the shell with no guard on PATH (previously it ran as user `syscode`, not the launcher, and the probe failed with `git`: "detected dubious ownership" so `setup.py` said "Not inside a git repo"). Check `ps` for the service user before relying on the non-standalone route; fixing it needs a global git or service change, which needs the owner's OK.

## Model and effort

`--model provider/model#variant`, short `-m`, chooses the model [verified: hy4-flash-free trial, 2026-11-21].
There is no separate effort flag: the variant carries it. Valid variants are per model; read them with
`opencode api model.list` [verified: hy4-flash-free trial, 2026-11-21], which is empty on v2.4.1 (below). hy4-flash-free has only `none`
and `high`; an invalid one fails with "Variant unavailable for <model>: <v>" [verified: hy4-flash-free
trial, 2026-11-21]. Where a model has no variant to set, record effort as `default` in `project.json`.

`hy4-flash-free` is served by two providers: `opencode models` lists both `opencode/hy4-flash-free` and
`opencode-go/hy4-flash-free`, and `opencode auth list` shows "OpenCode Go" stored [verified: 2026-11-21].
`opencode api model.list` gives `opencode-go/hy4-flash-free` providerID `opencode-go`, baseURL
`https://opencode.ai/inference/go/openai/v1`, zero cost, and variants `none` and `high` [verified:
`opencode api model.list`, 2026-11-21]. To move a role to that provider use `--model
opencode-go/hy4-flash-free#high`: a headless run with that argv and `--format json` exited 0 and
`opencode session export <sessionID>` reported `{"id":"hy4-flash-free","providerID":"opencode-go","variant":"high"}`
[verified: 2026-11-21]. Project sub-agent files with `model: opencode-go/hy4-flash-free#high` resolve to
the same triple under `opencode debug agents` [verified: 2026-11-21].

On v2.4.1 `opencode api model.list` no longer lists models: it returns `{"location":{"directory":"/root"},"data":[]}` (the background service's directory), `opencode api --standalone model.list` and `provider.list` return `"data":[]` too, and `config.providers` is "Operation not found" [verified: 2026-11-25]. `opencode models` still lists `provider/model` names but not variants. So prove a variant by a real run: an invalid one fails with "Variant unavailable", and a valid one shows in the session export below.

Interactive and headless OpenCode can be different installs: the owner's OpenCode service may run as another user, with its own data directory and providers, none of which a headless run launched as a different user can see [verified: `ps`, `opencode auth list`, 2026-11-25]. Offer the owner models from the launching user's `opencode models`.

`opencode-go/deepseek-v4.1-flash` takes variant `high`: on v2.4.1 a headless `run --standalone --model opencode-go/deepseek-v4.1-flash#high --format json` exited 0 and `opencode session export <sessionID>` reported `{"id": "deepseek-v4.1-flash", "providerID": "opencode-go", "variant": "high"}`; a project agent file with `model: opencode-go/deepseek-v4.1-flash#high` resolves to the same triple under `opencode debug agents`; a setup run on v2.4.4 the same day got the same export [verified: 2026-12-03]. `opencode models` on v2.4.1 on that date listed `opencode-go/deepseek-v4.1-flash`, `opencode-go/deepseek-v4-pro`, `opencode-go/hy4`, `opencode-go/hy4-flash`, `opencode-go/hy4-preview`, `opencode/deepseek-v4.1-flash-free` and `opencode/hy4-flash-free`, but no longer `opencode-go/hy4-flash-free`, so the `opencode-go/hy4-flash-free#high` route above is gone there [verified: `opencode models`, 2026-12-03].

To confirm which model actually ran: run with `--format json`, take the session ID, then
`opencode session export <sessionID>` and read `.info.model` → `{"id":…,"providerID":…,"variant":…}` [verified: hy4-flash-free
trial, 2026-11-21]. Quote that output as the role's Model proof line in `project.md`.

## Sub-agent definitions

Agent definition files live in `.opencode/agents/<name>.md` (project) or `~/.config/opencode/agents/`
(user), with frontmatter `model: provider/model#variant` and `mode: subagent`; alternatively set
`agent.<name>.model` in `opencode.json` [verified: hy4-flash-free trial, 2026-11-21]. `opencode debug
agents` shows the resolved model; with project files in place it lists `implementer` and `reviewer` as
`mode: subagent` with the frontmatter model [verified: hy4-flash-free trial, 2026-11-21]. Write Baton's
project-scope implementer and reviewer files there, each with a one-line purpose pointing at `bt-work`.

## Permission allowlist

Permissions go in `opencode.json` `permissions`: a list of `{action, resource, effect}` rules
[verified: hy4-flash-free trial, 2026-11-21]. `--auto` approves whatever isn't explicitly denied
[verified: hy4-flash-free trial, 2026-11-21]; that is a blanket mode, not for real work.

Baton **denies by default**: the first rule denies every action, then only what the roles need is allowed.
The list is an ordered `permissions` array, **the last matching rule wins**, so the deny-all goes first and
the specific allows follow. `*` matches any characters (including `/`), a pattern ending in ` *` also
matches the bare command, and compound commands are split and each part checked [verified:
opencode.ai/docs/permissions, for V2: the older V1 names `permission`, `bash`, `task` differ]. A probe on
OpenCode 2.4.4 (2026-12-04) established:

- Action names: `*`, `read`, `edit`, `write`, `glob`, `grep`, `skill`, `shell`, `webfetch`, `websearch`,
  `subagent`, `question`, `execute`, `external_directory`, `browser`.
- MCP tools are `<server>_<tool>`, so `context7_*` is Context7's.
- Code Mode namespaces are reached through `execute` and matched as `automation*`.
- A denied tool is removed from the model's tool list, so the model can't call it at all.
- A leading deny-all also wipes `/etc/opencode`'s default `external_directory` allow for `/tmp`, so
  `/tmp` and `/tmp/**` are allowed again below, and the project's worktree folder with them
  (`<worktree folder>` is `<workspace>/.worktrees/<repo>`, where `setup.py` creates it; see Worktrees).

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
    { "action": "shell", "resource": "python3 tools/agents/setup.py *", "effect": "ask" },
    { "action": "shell", "resource": "python3 *bt-setup/home.py*", "effect": "ask" },
    { "action": "shell", "resource": "python3 tools/agents/ticket.py *", "effect": "allow" },
    { "action": "shell", "resource": "python3 tools/agents/setup.py check *", "effect": "allow" },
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

This exact list was run on OpenCode 2.4.4 and works [verified: probe, 2026-12-04]. `context7_*` re-enables
only Context7; `execute` and `automation*` stay absent. **Never allow `execute`** (Code Mode reaches
tools the list doesn't name, Serena's among them): `setup.py check` warns when the first rule isn't the
`*`/`*` deny, or when `execute` or `automation*` is allowed (for any resource, unless a later `*` deny cancels it),
or when the list doesn't allow the worktree folder and `<worktree folder>/**` as external directories (the last
matching `external_directory` rule for the folder, or for a path inside it, isn't an allow; skipped when
`roles.implementer.harness` names another harness) [7.11; see Worktrees]. Serena's tools (`serena_*`) need no deny rule of
their own now; the check fails only if a later rule allows them. `setup.py smoke` proves the list refuses
what it doesn't name (`allowlist refuses outside commands`, and `unlisted tool refused`: a `webfetch` of a local
server, which must never be reached).

**Known OpenCode limitation:** OpenCode's built-in `opencode_worktree_remove` stays callable under the
deny-all, and no rule tried blocks it [verified: probe on OpenCode 2.4.4, 2026-12-04]. Baton does not try to
fix it; the guard and the git hooks don't see it, so a session could remove a worktree with it.

The shell rules, in the probe's findings: with no allow for a command, a `touch` outside the allowlist was
refused at once ("Permission denied: shell") and the run carried on, exit 0, no hang; `ticket.py` and
`setup.py check` ran under the allow rules [verified: smoke test 2026-11-16]. The two `ask` rules sit before
the `setup.py check *` allow, so `check` stays allowed. Setup is attended: the owner approves these in the
session, and a headless run refuses them. An `ask` rule works; `opencode run` without `--auto` rejects an ask
("This non-interactive run cannot ask the user for permission, so the request was rejected. Continue without
this action."); `--auto` approves an ask and a deny stays denied [verified: scratch test 2026-11-23].
`git *` includes `git push`; the git hooks keep pushes off `main`. A `policies` entry set globally or by
managed config overrides project config and can only block [verified: same page].

`gh *` is allowed whole: the `gh` guard, first on PATH, decides which gh writes pass (the contract's raw
writes; it refuses every other one), and reads are how agents see tickets and PRs. The deny-all alone blocks them. A `VAR=` prefix doesn't match it: under an `echo *` allow, `FOO=1 echo x` and `env FOO=1 echo x` were refused [verified: scratch test 2026-11-23], so `TICKET_CONTRACT_CALL=1 gh …` can't slip past the guard.
On a shared account GraphQL can still refuse `gh pr create` with "API rate limit already exceeded"
while REST has quota; `gh api repos/<owner>/<repo>/pulls --method POST -f title=… -f head=… -f base=…
-F body=@file` creates the same PR and the guard permits it [verified: setup run, 2026-11-21].

## Working directory

OpenCode's shell tool starts in the inherited `$PWD`, not the launching process's working
directory: launched with `cwd=/repo` but `PWD=/elsewhere`, its `pwd` printed `/elsewhere`; with
`PWD=/repo` it printed `/repo` [verified: two `opencode-bin run --standalone` runs, 2026-11-21].
Config discovery follows the real working directory (`opencode debug config`). So every launcher
sets `PWD` to the directory it runs the session in: `relay.py` and `setup.py smoke` do.

## Worktrees

A Baton worktree (`<workspace>/.worktrees/<repo>/<branch>`) is OpenCode's project directory when launched there: with the project's `opencode.json` denying `external_directory` `*` (and its `/tmp` allow removed), a `run --standalone` in the worktree read a file, wrote `.work/probe.txt` and ran `ticket.py --help` with no refusal [verified: 2026-11-25]. A project that denies external directories needs no extra rule for a session launched in a Baton worktree; the list above also allows the worktree folder, for a session launched elsewhere.

`relay.py` is a session launched elsewhere: it starts every session in the main checkout (`cwd=self.ctx.root`), and the implementer creates its worktree after `claim`, so for a relay-launched session the worktree is an external directory. With only `external_directory` `*` denied (no worktree allow), a relay-launched implementer could not read, edit or run commands in its own worktree: on v2.4.1 one fell back to a worktree inside the repo and another routed every command through `job.py run -- sh -c 'cd <worktree> && …'` [verified: 2026-12-03, Iron-Fellowship #225, #226]. That is why the list above carries the worktree allow, and a project's list must keep it. On v2.4.1 the single rule `{"action": "external_directory", "resource": "<workspace>/.worktrees/<repo>/*", "effect": "allow"}` after the `*` deny let a `run --standalone` read a file inside that folder, and it was refused (`Permission denied: external_directory`) for the main checkout and for a `../..` escape out of it [verified: 2026-12-03, Iron-Fellowship PR #234]; the list's two rules (`<worktree folder>` and `<worktree folder>/**`) are the 2.4.4 form of the same allow. Since 7.11 `setup.py check` warns when a deny-first list lacks that allow (the effective `external_directory` rule for the folder, or for a path inside it, isn't `allow`; last match wins), naming the two rules with the real folder path.

## Guard on PATH

Launch with `PATH="$PWD/tools/agents/guard:$PATH"` (interactive recipe above); the relay and the smoke test
put the guard first in the child's environment themselves. No project-config route for PATH is known
[unverified]. `setup.py check --harness OpenCode` fails when `gh` in the shell is not the guard.

## Signature

`AGENT_SIGNATURE` in the launching environment [verified: Baton's own convention]; whether the shell tool
inherits it is [unverified] (see `--standalone` above); the smoke test checks.

## Exit codes

Not documented in `--help` or on the pages read. The smoke test measured 0 for a clean run (including one where a shell call was refused by the rules) and 1 for an invalid flag [verified: smoke test 2026-11-16].

## Logs

`--print-logs` sends logs to stderr; `--log-level` sets the minimum [verified: `--help`].
`opencode debug paths [data|config|cache|state|log|...]` prints where things are [verified: `--help`
lists it]. Both `opencode` and `opencode-bin` now resolve to the same binary on this machine [verified:
`ls -l /usr/local/bin/opencode*`, 2026-11-21]: `/usr/local/bin/opencode-bin debug paths` → data `/root/.local/share/opencode`, log
`/root/.local/share/opencode/log`, db `/root/.local/share/opencode/opencode.db`, config
`/root/.config/opencode` [verified: 2026-11-21]. The launcher's own capture (`.work/smoke/<harness>/run.log`,
`.work/relay/<id>/<seq>.log`) is what Baton relies on.

## Project-scope config

- Config: `opencode.json` or `opencode.jsonc` in the project directory, or `.opencode/`; global is
  `~/.config/opencode/opencode.json(c)`; managed `/etc/opencode` outranks both. Precedence runs
  global, then project, then managed [verified: opencode.ai/docs/config].
- Rules: `AGENTS.md` [unverified for v2]; skills in `.agents/skills/` [verified: README, how Baton installs them].
- MCP servers: `mcp.servers.<name>` with `type` and, for local servers, a `command` array; a remote server is `{"type": "remote", "url": "..."}` [verified: the machine's managed `/etc/opencode/opencode.json` uses that shape for Context7 and DeepWiki, and the smoke test passed with the same entries in the project's `opencode.json`; the managed entries made it impossible to show the project copy alone was loaded]. Headers and OAuth fields are [unverified]. A managed config can already define servers (here context7, deepwiki and serena) and a global plugin (`~/.config/opencode/plugins/rtk.ts`); check `/etc/opencode/` and `~/.config/opencode/` first. `{env:VAR}` inserts an environment
  variable, a missing one becoming an empty string [verified: opencode.ai/docs/config].
- Which config a headless run loads: `opencode debug config` (run in the project) lists every source in order. For a `root` launch on this machine on v2.4.1 it was `/root/.config/opencode`, the project's `opencode.json`, `/workspace/.opencode`, the project's `.opencode/`, and `/etc/opencode/opencode.json` (managed: Context7, DeepWiki, Serena) [verified: 2026-12-03]. The owner's interactive OpenCode service runs as `syscode` with `/config/.config/opencode`, where a global plugin (for example Superpowers) and a global `AGENTS.md` with conflicting ticket rules can live; a `root` `--standalone` run doesn't load that folder, so neither reaches Baton's runs [verified: `opencode debug config` and a probe run asked to report any Superpowers skill or prompt, 2026-12-03]. Check `opencode debug config` before assuming a global plugin conflicts with Baton; don't remove it without the owner's OK. A global config can hold API keys in plain text (a Context7 `Authorization` header, say): never print it, and read only the keys you need (`plugin`, `mcp` names).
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
- verify: `rtk --version`; the smoke test checks the verify command's last line is unfiltered [verified: smoke test 2026-11-16]: both passed with RTK enabled (the machine already had the global `rtk.ts` plugin, so this does not show whether a project-scope install works).
- needs: the plugin. Whether `rtk init --opencode` can be project-scoped (without `-g`, "local project file"
  in the help text) is [unverified]; if it can't, ask the owner before going global.
- session-start: none (empty); it applies automatically.
- project-scope: [unverified] a `plugins` entry in the project's `opencode.json`.
- smoke's `extra RTK evidence` check fails when the verify command prints nothing on success (for example `python -m compileall -q .`): it needs a non-empty last line. A verify that prints a final result line passes [verified: smoke test, 2026-12-03, on both OpenCode and Claude Code].

### Serena
- **Allowlist bypass:** the machine's managed config starts Serena for every OpenCode session, and
  Serena's shell tool runs commands that the project's `shell` permissions never see. A 2026-11-21
  setup session whose narrow allowlist refused a command carried on through Serena's shell [verified:
  sandbox setup re-run log]. The 6.4 single-session pilot ran 64 commands
  through Serena (its tools reached through code mode's `execute`) after the allowlist refused them
  [verified: pilot session log 2026-11-21]. The fix: `{"action": "serena_*", "resource": "*", "effect":
  "deny"}` in the project's `opencode.json` `permissions` (the deny-all above already covers it). It removes Serena's tools from the session,
  called directly or through `execute`, while DeepWiki and Context7 still work [verified: hy4 sessions
  in a scratch repo 2026-11-21, with and without the rule]. Denying `execute` alone does not: Serena
  stays callable as `serena_serena_repl`. Re-proved on v2.4.1 with the project's Serena deny in place: the model's `serena_run_shell_command` call failed "Unknown tool 'serena_run_shell_command'" and a tool search for "serena" returned 0 items [verified: a `run --standalone` probe, 2026-12-03]; since 7.10 the deny-all above covers it. `setup.py check` fails when the project allowlists the shell,
  Serena is configured anywhere, and that deny is missing.
- what: symbol-aware code search and edits; about 20+ tools [unverified count]. Not redundant with
  OpenCode's LSP (diagnostics only, off by default) [design note, unverified].
- roles: implementer, reviewer.
- install: `serena` on PATH [unverified for this machine; `serena` was not on PATH and was not tested here]. The machine's managed OpenCode config already starts Serena with `uvx` and `--project-from-cwd`; running OpenCode in a project then created an untracked `.serena/` folder in it [verified: smoke test 2026-11-16]: gitignore it or ask before enabling Serena.
- verify: `serena --help` runs; the smoke test has the harness call one Serena tool.
- needs: Python/uv and a language server per language.
- session-start: "Activate the project in Serena and use it for symbol search and edits." OpenCode will not use it unless told.
- project-scope: `opencode.json` `mcp.servers.serena = {"type": "local", "command": ["serena", "start-mcp-server", "--context", "ide", "--project", "."]}`
  (`--context ide` is what Serena's page recommends for terminal clients, naming opencode among them;
  OpenCode-specific steps are not on that page: [unverified]). Activate per project once at setup.
- **Serena v2 `agent_interface: REPL`** (in `~/.serena/serena_config.yml`; the new default on the machine checked) exposes only `serena_repl`, which runs Python and bypasses the shell allowlist; denying `serena_serena_repl` therefore removes all of Serena [verified: setup run, 2026-12-03].
- To get per-tool Serena tools, set the global `agent_interface: tools` (machine-wide; needs the owner's OK). With `serena_serena_repl` and `serena_execute_shell_command` denied in the project's `opencode.json` (the pre-7.10 way), a run asked to write a file through each got "Unknown tool 'serena.serena_repl'" and "Unknown tool 'serena.execute_shell_command'", no file was created, and 23 Serena tools remained (symbol search and edit, memories) [verified: setup run, 2026-12-03]. In the `ide` context `execute_shell_command` is already excluded [verified: setup run, 2026-12-03]. Under the deny-by-default list those two denies are what the deny-all already does, and the per-tool tools stay refused until each is allowed by name after it; an allow of `serena_*` would also allow the REPL, and `setup.py check` fails it [the refusals are unverified (not run on 2.4.4); the `setup.py check` outcome was verified by running `check_opencode_shell_bypass`, 2026-12-05].
- On 2026-12-03 `setup.py check` accepted any deny rule whose action starts with `serena`, so that narrow deny passed [verified: setup.py check, 2026-12-03]; since 7.10 it reads the effective rule for `serena_serena_repl`, so a narrow `serena_execute_shell_command` deny alone no longer passes unless the deny-all or a REPL deny is in force.
- OpenCode reaches MCP tools through its code-mode `execute` tool (`tools.serena.<name>`) [verified: run logs, 2026-12-03]; the list above never allows `execute`.
- A project `opencode.json` `mcp.servers.serena` entry using the same `uvx` command as the managed config satisfies smoke's "Serena project config" check [verified: smoke test, 2026-12-03].
- smoke's `extra Serena binary` check runs `serena --help`; a machine that starts Serena only through `uvx` fails it although Serena works. `uv tool install -p 3.13 git+https://github.com/oraios/serena` puts `serena` in `~/.local/bin` and the check passes [verified: smoke test, 2026-12-03].
- Fixed in 7.11: smoke checks only the extras that apply to the role it smokes, by their roles in `project.json` `extras` (`setup.py extras enable <name> --roles ...` records them; an extra with no role list applies to every role, and a run with no `--role` is the implementer's). Before 7.11, smoke checked every enabled extra on every harness, so an extra enabled only for the implementer (Serena on OpenCode) failed the reviewer's smoke on Claude Code, and since 7.10 that failure also blocked `check` [verified: smoke test, 2026-12-03; `smoke_extras` read on main, 2026-12-05].

### Context7
- what: current library docs; 2 tools, `resolve-library-id` and `query-docs` [verified: github.com/upstash/context7].
- roles: orchestrator (for specs), implementer.
- install: nothing local; remote `https://mcp.context7.com/mcp` [verified: same page].
- verify: the smoke test has the harness call `resolve-library-id` [verified: smoke test 2026-11-16]: answered with no key set.
- needs: an optional key sent as `Authorization: Bearer <key>` [verified: Context7 docs, OpenCode example]. Use
  `"Authorization": "Bearer {env:CONTEXT7_API_KEY}"` [`{env:...}` verified in OpenCode config docs; whether it
  applies inside a remote server's headers is unverified]. `CONTEXT7_API_KEY` appears in Context7's docs for
  other clients only: unverified as the name for OpenCode, but we choose it in our own config. The owner keeps the
  key in a user-level environment outside the repo; setup checks only that it is set.
- session-start (orchestrator): "When a spec or research note names a library or API, check the current version's docs with Context7 before writing it down (bt-to-spec, bt-research)."
- session-start (implementer): "Before calling a library API not already used the same way in this codebase, or when an error suggests the API changed or doesn't exist, look it up in Context7."
- project-scope: `opencode.json` `mcp.servers.context7 = {"type": "remote", "url": "https://mcp.context7.com/mcp"}`; add `headers` only once the key exists. `setup.py extras enable Context7` writes this entry (with `"headers": {"Authorization": "Bearer {env:CONTEXT7_API_KEY}"}` once the key is set, never its value) and the `context7_*` allow rule into the project's `opencode.json`, each only if it isn't there already. The key check also looks in a login shell (`bash -lc`, testing only that the variable is non-empty): "set", "set in a login shell but not in this session (restart the session)", or "not set".

### DeepWiki
- what: questions about public repositories' docs; 3 tools, no key [unverified; from the design].
- roles: orchestrator.
- install: nothing local; remote `https://mcp.deepwiki.com/mcp` [verified: smoke test 2026-11-16]: no key.
- verify: the smoke test has the harness call one DeepWiki tool [verified: smoke test 2026-11-16]: a tool answered (tool name not recorded).
- needs: network; public repositories only.
- session-start: "When researching or comparing an external library or project, ask DeepWiki before reading its source."
- project-scope: `opencode.json` `mcp.servers.deepwiki = {"type": "remote", "url": "https://mcp.deepwiki.com/mcp"}`.

### Playwright
- what: browser control through MCP; about 25 tools [unverified].
- roles: implementer, reviewer, on web or UI projects only.
- install: the OpenCode config page's own example runs `["bunx", "@playwright/mcp"]` [verified: opencode.ai/docs/config]; `npx @playwright/mcp@latest` also works through OpenCode [verified: smoke test 2026-11-16]. Browsers are a machine-wide binary, inert until a project enables them. On Alpine (musl) the Playwright-managed chromium is a glibc build and cannot run; use the system Chromium through `--executable-path /usr/bin/chromium --headless`, plus `--no-sandbox` when running as root [verified: smoke test 2026-11-16, Chromium 156].
- verify: the smoke test has the harness call one Playwright tool; the log shows `browser_navigate` to example.com answered [verified: smoke test 2026-11-16].
- needs: Node or Bun and a browser download.
- session-start: "When checking a web or UI change, use the browser to explore and debug; proof is a Playwright test in the verify command, and a manual click-through is never evidence." (Our wording: the design had the rule but no line.)
- project-scope: `opencode.json` `mcp.servers.playwright = {"type": "local", "command": ["npx", "@playwright/mcp@latest", "--executable-path", "/usr/bin/chromium", "--headless", "--no-sandbox"]}` [verified: smoke test 2026-11-16]; the executable-path and sandbox flags are for Alpine as root.

## Not offered

No GitHub MCP with write tools, and no plugin that offers shell or git writes outside the guard.

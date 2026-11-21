# Project settings and rules

Owned by this project; sync never overwrites it. Machine-readable settings
are in `project.json`.

## Settings

- `max_parallel_implementers` (default 3): the most implementer sub-agents
  running at once. `ticket.py batch start` prints it; `bt-implement-spec`
  keeps to it.
- `job_limit` (default `2h`): the safety timeout `tools/agents/job.py` gives a
  long command (`--limit` overrides it per job). It kills a hung job; it is
  plumbing, not a process rule.
- `harness_commands` (two-harness mode): per harness name, the headless command
  for one implementer session: a list or a string with a `{prompt}` or
  `{prompt_file}` placeholder, and a narrow tool allowlist, never a blanket
  auto-approve. The setup session writes it from the harness profile
  (`harnesses/<harness>.md` in the Baton master copy), `setup.py smoke` proves
  it, and `relay.py` and `setup.py smoke` both run it; the relay refuses a
  harness with no verified line under Smoke test results.
- `small_fixes_spec` (set by `ticket.py small-fixes` at setup): the standing
  "Small fixes" spec. `ticket.py quick` files under it by default, so quick
  tickets land on its integration branch and ship to `main` together, with one
  owner go-ahead. Null makes them land on `main` one by one.
- `evidence_dir` (default null): evidence (test runs, revert proofs, failing
  output) goes in the PR body's Evidence section, or a signed comment for long
  output (`ticket.py note <n> --file f`), redacted; nothing is committed. Set
  a folder here and it's committed there instead.
- `survey_every_merged_tickets` (default 10, 0 turns it off): once this many
  ticket PRs have merged since the last signed `Survey` note, `ticket.py next
  --role orchestrator` reports "Architecture survey due". Activity, not time.
- `restart_after_jobs` (default 8): after this many merges and review verdicts
  on open specs since the orchestrator's last `Report` note, `next` says
  "Restart due". A session-length rule counted from GitHub, not a guess.
- `ticket_limits` (default 8 acceptance criteria, 10 Touches entries): `lint`
  refuses bigger slices and bugs, telling the planner to split them thinner.

## Harness locations

<!-- Filled in by the orchestrator at setup, one `- <Harness>: ...` line each
(`- OpenCode: not used` if so; setup check stops warning once it's there):
where the harness keeps its rules, hooks and session logs, and how the gh
guard is put first on its PATH. Claude Code (CLI and VS Code extension), with
no hooks needed: `python3 tools/agents/setup.py check --fix` sets `env.PATH`
in `.claude/settings.local.json` (machine-local, gitignored; verified to put
the shim first for the Bash tool); alternatively launch the CLI as
`PATH="$PWD/tools/agents/guard:$PATH" claude`. `CLAUDE_ENV_FILE` is for
hooks only, so it fails under a managed-hooks-only policy.
AGENT_SIGNATURE (`<role>`, e.g. `implementer#2`) is per session and per
sub-agent, set at launch or
passed as `--as`: record how this harness sets it for a sub-agent. Shell state
doesn't persist between tool calls, so a sub-agent exports it in every shell
command. -->

## Model proof

<!-- Written by the setup session, one `- <Role>: <harness>, <model> @ <effort>;
[verified: <command>]` line per role, quoting step 4's evidence, plus the interactive
orchestrator launch (guard first on PATH, `AGENT_SIGNATURE=orchestrator`). If the
harness has no sub-agent definition files, say so here and give the model and effort
in each sub-agent brief instead; leave `agent_file` unset in `project.json`. -->

## Extras

<!-- Optional extras the owner chose at setup, each enabled only in this project's own config (never
globally), one `- <Extra> [role, role]: <session-start line>` per extra and role set, written by
`python3 tools/agents/setup.py extras enable <Extra>`. Read your role's lines at session start
(bt-work "Starting any session"). The method never depends on an extra: with none enabled, nothing
changes. Rules: Playwright is for exploring, tests are the proof; RTK must never filter the verify
command's evidence. -->

## Smoke test results

<!-- Written by `python3 tools/agents/setup.py smoke --harness <name>`: one `- <Harness> verified <date>: ...`
line per harness, what the setup session checked from inside the harness's shell. -->

## Project-specific rules

<!-- Rules that apply only to this project, each naming the incident that
caused it. General rules go to the master copy instead. -->

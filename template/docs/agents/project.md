# Project settings and rules

Owned by this project; sync never overwrites it. Machine-readable settings
are in `project.json`.

## Settings

- `max_parallel_implementers` (default 3): the most implementer sub-agents
  running at once. `ticket.py batch start` prints it; `bt-implement-spec`
  keeps to it.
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
AGENT_SIGNATURE (`<role> · <harness> · <model>`, `<model>` a short display
name such as "Opus 5.5") is per session and per sub-agent, set at launch or
passed as `--as`: record how this harness sets it for a sub-agent. Shell state
doesn't persist between tool calls, so a sub-agent exports it in every shell
command. -->

## Project-specific rules

<!-- Rules that apply only to this project, each naming the incident that
caused it. General rules go to the master copy instead. -->

# Project settings and rules

Owned by this project; sync never overwrites it. Machine-readable settings
are in `project.json`.

## Settings

In `project.json`; the code reads them and prints what you need (`batch start`
prints `max_parallel_implementers`; `next` says when a survey, housekeeping, retro or
checkpoint is due). Setup writes `harness_commands`, the relay's headless command
per harness; `tools/agents/setup smoke` proves it.

- `install_command` (default empty, off): the project's dependency install. It runs in every scratch
  worktree (`ticket.py merge` and the revert check) before `verify_command`. Scratch worktrees live outside the main
  checkout and have no packages without it.
- `survey_every_merged_tickets` (default 0, off): a survey is due after each spec ships; above 0 it
  is also due after that many merged ticket PRs.
- `checkpoint_after_jobs` (default 8; projects set up earlier have it as
  `restart_after_jobs`, which is still read): after this many merges and review
  verdicts on open specs since the orchestrator's last `Report` note, `next`
  says "Checkpoint due": post a Report and keep working.
- `resume_command`: the line that starts a fresh orchestrator session resumed
  with `/bt-resume`, proved by setup; `watch.py` gives it to the owner. Empty:
  it says to start an orchestrator session and type `/bt-resume`.
- `watch_stale_minutes` (default 30, never below 10): `watch.py` treats the
  orchestrator's session as ended when `ticket.py next` hasn't stamped
  `.work/watch/heartbeat` for this long (`next --wait` stamps it at least every
  5 minutes), then tells the owner if work is still in flight.
- `stall_minutes` (default 60; 0 turns it off): the routine loop stops and hands
  back to the orchestrator when work is in flight and nothing has moved (the
  board, or any relay's files) for this long.
- `test_paths` (optional): globs for the test files `ticket.py revert-check`
  keeps as on the PR head. Unset: a path with a `test`, `tests`, `spec` or
  `__tests__` folder at any depth, or a file named `test_*`, `*_test.*`,
  `*.test.*` or `*.spec.*`.
- `keep_session_logs` (default 20): `ticket.py tidy` keeps this many newest
  relay sessions per identity.
- `ticket_limits` (default 8 acceptance criteria, 10 Touches entries): `lint`
  refuses bigger slices and bugs.

## Harness locations

<!-- Filled in at setup, one `- <Harness>: ...` line each (`- OpenCode: not used` if so; setup check
stops warning once it's there): where the harness keeps its rules, hooks and session logs, how the gh
guard is put first on its PATH, and how AGENT_SIGNATURE reaches a sub-agent's shell. The facts come
from the harness's profile in the Baton repo's `harnesses/`. -->

## Model proof

<!-- Written by the setup session, one `- <Role>: <harness>, <model> @ <effort>;
[verified: <command>]` line per role, quoting step 4's evidence, plus the interactive
orchestrator launch (guard first on PATH, `AGENT_SIGNATURE=orchestrator`). If the
harness has no sub-agent definition files, say so here and give the model and effort
in each sub-agent brief instead; leave `agent_file` unset in `project.json`. -->

## Extras

<!-- Optional extras the owner chose at setup, each enabled only in this project's own config (never
globally), one `- <Extra> [role, role]: <session-start line>` per extra and role set, written by
`python3 tools/agents/setup extras enable <Extra>`. Read your role's lines at session start
(bt-work Session start). The method never depends on an extra: with none enabled, nothing
changes. -->

## Smoke test results

<!-- Written by `python3 tools/agents/setup smoke --harness <name>`: one `- <Harness> verified <date>: ...`
line per harness, what the setup session checked from inside the harness's shell. -->

## Project-specific rules

<!-- Rules that apply only to this project, each naming the incident that
caused it. General rules go to the master copy instead. -->

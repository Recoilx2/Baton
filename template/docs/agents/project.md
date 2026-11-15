# Project settings and rules

Owned by this project; sync never overwrites it. Machine-readable settings
are in `project.json`.

## Settings

- `max_parallel_implementers` (default 3): the most implementer sub-agents
  running at once. `ticket.py batch start` prints it; `bt-implement-spec`
  keeps to it.
- `survey_every_merged_tickets` (default 10, 0 turns it off): once this many
  ticket PRs have merged since the last signed `Survey` note, `ticket.py next
  --role orchestrator` reports "Architecture survey due". Activity, not time.

## Harness locations

<!-- Filled in by the orchestrator at setup: where each harness keeps its
rules, hooks and session logs, and how the gh guard is put first on its PATH. -->

## Project-specific rules

<!-- Rules that apply only to this project, each naming the incident that
caused it. General rules go to the master copy instead. -->

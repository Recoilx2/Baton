---
name: bt-setup
description: Set Baton up in a project, or re-run setup when the harness lineup changes. Researches and proves every harness before recording the project's settings.
---

# Baton setup

Read by the **setup session**: a throwaway conversation in any coding CLI,
including one nobody has profiled yet. Any agent can read a file, even where
its CLI has no skills support. You are not the orchestrator yet. Work from the
project's root; report with `docs/agents/templates/report.md` after install.

## 1. Survey the machine

Run `python3 <path-to-baton>/template/tools/agents/setup.py survey` first. It is
read-only: one `OK`, `MISSING` or `WARN` line per item, with the platform package
manager's install hint. It installs nothing. Shape the questions below by what
it found, and ask before any machine-wide install. Keep the findings for the
report's **Machine** line.

## 2. Ask the owner one round of questions

Ask everything at once, each question with a recommended answer:

1. **Verify command:** how do we prove this project's code works? Recommend its
   existing test command.
2. **Notifications:** a command (for example `curl -d {message} ntfy.sh/<topic>`),
   or none? Recommend none unless they already use one.
3. **Sessions:** one session with sub-agents, or a separate implementer harness?
   It may be the same CLI as the orchestrator. Recommend one session unless
   they want parallel roles.
4. **Roles:** for orchestrator, implementer and reviewer, which harness, model
   and effort? Recommend a strong model for orchestrator and reviewer, and a
   capable coding model at high effort for the implementer. `default` is fine
   where effort is unknown.
5. **Extras:** which of RTK, Serena, Context7, DeepWiki and Playwright, for which
   roles? Recommend none unless they ask.

## 3. Install

Run from the master copy:

```
python3 <path-to-baton>/template/tools/agents/setup.py install \
  --project . --verify "<command>"
```

It copies the template, records the contract version and master commit in
`docs/agents/.contract-manifest.json`, creates and gitignores `.work/`, creates
the worktree folder, and runs the full check.

If an existing repo lists MIGRATION files, don't overwrite them. Read
`.work/migration.md`, map each file onto the contract, show the owner what would
change, and carry the move out as a cleanup ticket breakdown.

## 4. Prove every harness in use

For each harness a role uses, establish and test every fact below. Quote command
output as evidence; mark each fact `[verified: <command>]` or `[unverified]`.
Method: the CLI's `--help`, its docs on disk or online, then real trivial runs.
Start from `harnesses/<name>.md` in the master copy if it exists: it is a head
start, not a requirement. Write a new or updated profile back to `harnesses/`
in the master copy.

1. **Headless launch:** the exact argv that runs one prompt and exits.
2. **Model:** the exact argv words that choose a model.
3. **Effort:** how to set it and which values that model accepts. If it can't
   be set, effort is `default`.
4. **Sub-agents:** how they get their own model and effort. Find their agent
   definition files: where they live and their format.
5. **Model that ran:** how to confirm it from a run's output.
6. **Guard:** how `tools/agents/guard` goes first on PATH. It holds both the
   `gh` and `git` shims; prove both resolve to it.
7. **Allowlist:** which commands a session may run. Allowlist them narrowly;
   never blanket auto-approve for real work.
8. **Signature:** how `AGENT_SIGNATURE` reaches the harness's shell, per session
   and per sub-agent. It is role-only: `AGENT_SIGNATURE=orchestrator`.
9. **Logs:** where a headless run's output and session transcript go.

## 5. Record the results

- `docs/agents/project.json` `roles`: `harness`, `model` and `effort` for each
  of the three roles. For roles launched headless add `model_args`: the exact
  argv words proved in step 4, expanded by a whole `{model_args}` word in
  `harness_commands`. For sub-agent roles add `agent_file`, the path to their
  definition file.
- Write the implementer's and reviewer's agent definition files in the
  harness's own format, with their model, effort and a one-line purpose that
  points at `bt-work`.
- `harness_commands[<Harness>]`: the headless command from step 4, with
  `{prompt}` and `{model_args}` as separate words and a narrow allowlist.
- `docs/agents/project.md`: one Harness locations line per harness (rules,
  hooks, logs, guard on PATH, signature), and one `Model proof` line per role
  quoting the evidence. Add the verify command and `notify_command` (empty
  means none) to `project.json`.

## 6. Smoke-test, then finish the install

- Run `python3 tools/agents/setup.py smoke --harness <H> --role <role>` for
  each headless role; it must pass. It checks the guard, signature, allowlist,
  gh reads and guarded writes, logs and enabled extras from inside the
  harness's shell. Fix and re-run until it passes; a FAILED line is not proof.
- Apply the labels with `python3 tools/agents/setup.py check --fix`, then run
  `python3 tools/agents/ticket.py small-fixes`. It files the standing Small
  fixes spec and records its number as `small_fixes_spec` in `project.json`. It
  needs `main` on GitHub: in a new repo run it after the first push and commit
  `project.json` through a later PR.
- Enable chosen extras with `python3 tools/agents/setup.py extras enable <Extra>
  [--roles a,b]` in project-scope config only. Nothing goes global without the
  owner's OK; say so in the report. The Context7 key stays outside the repo.
- Commit: a brand-new repo gets the first commit on `main`; an existing repo
  gets a `setup/baton` branch and a PR from
  `docs/agents/templates/setup-pr.md`. The owner merges it; the contract
  applies once merged.

## 7. Report, then stop

- Write the setup report in the `docs/agents/templates/report.md` format. For
  each role, state its harness, model and effort, and what step 4 proved or
  could not prove.
- A newer contract arrives as a `setup/sync-<version>` PR the owner merges;
  then merge `main` into every open `spec/*` and `batch/*` branch so their
  worktrees read the new rules.
- End the report with this last line, using the launch line proved in step 4,
  then end this session: don't carry on as orchestrator in it.

open a fresh session as orchestrator: AGENT_SIGNATURE=orchestrator <launch line>

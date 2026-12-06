---
name: bt-setup
description: Set Baton up in a project, update it, or re-run setup when the harness lineup changes. Researches and proves every harness before recording the project's settings.
---

# Baton setup

Read by the **setup session**: a throwaway conversation in any coding CLI. Any agent can read a file. Report with `docs/agents/templates/report.md`.

Setup runs as the orchestrator role. Sign as orchestrator, but don't act as one: set `AGENT_SIGNATURE=orchestrator`, or run `ticket.py --as orchestrator <command>`.

If the harness refuses a command, never change its permission rules or settings to get that command through, and never run it another way. Give the owner the exact command and why. Stop if the step can't finish without it; otherwise report it and carry on. Whenever you stop for the owner, wait in this session and carry on from that step once they say it's done. When `setup.py check` names allowlist rules, add them to the file it names in the setup PR; the owner reviews them, then runs or approves the refused command.

## Baton home

Baton's hooks, guard and permission rules call `python3`, so `python3 --version` must work in the shell git uses (Git Bash on Windows; from PowerShell check with `& "$env:ProgramFiles\Git\bin\bash.exe" -c 'python3 --version'`, or if that file is missing the `bin\bash.exe` beside the `cmd\git.exe` that `(Get-Command git).Source` prints; a bare `bash` may be WSL's). If it fails, ask the owner, then install Python 3 with the platform's package manager (for example `apt install python3`, `brew install python`, `apk add python3` or `dnf install python3`). On Windows the Microsoft Store build provides `python3`: `winget search Python --source msstore`, then `winget install --id <ID from the search> --source msstore --accept-source-agreements --accept-package-agreements` for the newest Python 3. If `python3` still doesn't run, stop and tell the owner.

Run `python3 <the folder this SKILL.md is in>/home.py` (Claude Code fills that
in as `${CLAUDE_SKILL_DIR}` when it loads the skill). It finds or refreshes
Baton and prints its path last: use that as `<path-to-baton>` in every later command. If it says this skill differs from Baton's, read and follow the SKILL.md it names instead. If `home.py` fails, report that and stop.

**If the checkout has `docs/agents/.contract-manifest.json`, `install` already ran here: never run it again.** Run `git branch --list 'setup/*'`; if a local `setup/*` branch is ahead of origin's (or origin has none), check it out and push it now. Then run `python3 <path-to-baton>/template/tools/agents/setup.py progress --project .` (Baton's copy: the project's may be older), manifest or not, and follow its exit code: 0 (finished) is an update, as follows; 3 (unfinished): if a `setup/*` branch it lists has `setup_complete`, and no open PR has it as head (`gh pr list --head <branch> --state open`), open it (lint as in step 7); then tell the owner to merge that PR and stop; if one has none, check it out and resume there, carrying its PR on rather than opening another (of several, take `setup/small-fixes` if origin's default branch already has the manifest, else `setup/baton`; ignore `setup/sync-*`); with no setup branch it is a first setup, or, if origin's default branch has the manifest (a brand-new repo after its first push), check that branch out and resume. A resume re-runs step 1's survey (read-only), re-asks only the step 2 answers not already recorded, and redoes steps 4 to 7 (each is repeatable: proofs and smoke re-run, and `check --fix` and `small-fixes` do nothing twice); 2 (can't tell) means stop and report its message, and never treat it as unfinished.
On exit 0 this is an update. All its changes go on `setup/sync-<version>`, made from origin's default branch: first run the project's own `python3 tools/agents/setup.py survey` (read-only; OpenCode's
ask rule covers the project's copy). Ask before any install; carry on unless something
the project needs is missing; keep its MISSING and WARN items for the report's **Machine**
line. Then run `python3 tools/agents/setup.py sync --master <path-to-baton>` in the
project and follow its output (a MAJOR update waits for the owner's answer;
re-run with `--accept-major`). `sync` sets `setup_complete` on a finished older install, so an update needs no marker commit. Then run `python3 tools/agents/setup.py check --fix` (it writes the `.gitignore` exceptions and labels the update needs). If the owner asked to change tools,
models or roles, carry on with steps 2 and 4 to 6 on this same branch (not `setup/baton`). Commit and push, open the one PR with step 7's lint, then do step 7's last two bullets and stop. A fresh reviewer reviews it (`docs/agents/steps/review.md`); the orchestrator posts the verdict and merges.

If the harness refuses `survey`, `home.py` or `sync` in an OpenCode project set up before
7.2, it lacks the ask rules. Give the owner these to run themselves, with the path
filled in: `python3 tools/agents/setup.py survey` (update path), `python3 <the folder this SKILL.md is in>/home.py`, then
`python3 tools/agents/setup.py sync --master <the last line it prints>`. Ask the owner
for the output (any line before the printed path, any MAJOR prompt) and carry on once they say it is done.
Put these two rules in the `setup/sync-<version>` PR, after the broad shell
deny and before the `setup.py check *` allow:
`{"action": "shell", "resource": "python3 tools/agents/setup.py *", "effect": "ask"}` and
`{"action": "shell", "resource": "python3 *bt-setup/home.py*", "effect": "ask"}`.

No manifest means a first setup: start at step 1.

## 1. Survey the machine

Run `python3 <path-to-baton>/template/tools/agents/setup.py survey` (read-only): one `OK`, `MISSING` or `WARN` line per item. Ask before any machine-wide install; keep findings for the **Machine** line. Confirm `gh auth status` succeeds and an `origin`
remote exists. If either fails, stop and tell the owner exactly which is missing, pointing to the README's "Before you start" list; don't create repos, log in or change GitHub or git settings for them.

## 2. Ask the owner one round of questions

Ask everything at once, each question with a recommended answer:

1. **Verify command:** how do we prove this project's code works? Recommend
   chaining the linters, type checker and tests in the config files, for example
   `ruff check . && mypy . && pytest`, not tests alone. With
   the owner's OK, seed `CODING_STANDARDS.md` from those tools' configured
   rules as a short list; rules they don't enforce stay in `project.md`.
2. **Notifications:** a command (for example `curl -d {message} ntfy.sh/<topic>`),
   or none? Recommend none unless they already use one.
3. **Sessions:** one session with sub-agents, or a separate implementer harness?
   It may be the same CLI as the orchestrator. Recommend one session unless
   they want parallel roles.
4. **Roles:** for orchestrator, implementer and reviewer, which harness, model
   and effort? Choose from the harnesses the owner already uses. Recommend a
   strong model for orchestrator and reviewer, and a capable coding model at
   high effort for the implementer. Put the reviewer on a different model from the
   implementer, a different family where available. `default` is fine where
   effort is unknown. One reviewer, `roles.reviewer`: a
   sub-agent on the orchestrator's harness, else one headless run there per
   review (`relay.py review`; needs a `harness_commands` entry and a passing
   reviewer smoke, step 6). Say which. The owner can change roles, models and
   effort later in `docs/agents/project.json`; say so.
5. **Extras:** which of RTK, Serena, Context7, DeepWiki and Playwright, for which
   roles? Recommend none unless they ask. For an existing project (`setup_mode`
   existing), ask whether agents must run or test with any other tool, engine,
   testing setup or service, so setup adds it to the allowlist and verify
   command; none is a fine answer.

## 3. Install

Run from the master copy:

```
python3 <path-to-baton>/template/tools/agents/setup.py install \
  --project . --verify "<command>"
```

It copies the template, records the contract version and master commit in `docs/agents/.contract-manifest.json`, `main_branch` (origin's default branch) and `setup_mode` in `project.json`, creates and gitignores `.work/`, creates the worktree folder (not gitignored), then runs the full check. Its FAILs and WARNs that later steps clear: labels and `small_fixes_spec` (step 6), the harness hook and guard unverified (steps 4 and 5), and "guard not active in this session", expected here (step 6's smoke test proves the guard; with no headless role, step 7's report asks the owner to confirm it; don't restart), and "git push --dry-run works: skipped" (cleared by step 6's first commit). Fix anything else first, except a failing GitHub item (write permission, issues enabled, labels can be created, push): those are the owner's to fix, so stop, name it and point to the README's "Before you start" list.

If an existing repo lists MIGRATION files, don't overwrite them. Read
`.work/migration.md`, map each onto the contract, show the owner what would
change, and file the move as a cleanup ticket breakdown; promote none until the setup PR merges.

If the owner's main checkout is busy, set up in a worktree on `setup/baton`, made from origin's default branch, and add `--project <dir>` to `install`, `check`, `smoke` and `ci`.

## 4. Prove every harness in use

For each harness a role uses, establish and test every fact below. Quote output
as evidence; mark each `[verified: <command>]` or `[unverified]`.
Method: the CLI's `--help`, its docs on disk or online, then real trivial runs.
Start from `harnesses/<name>.md` in the master copy, if present: a head start, not a requirement. Re-check every fact it states. Write a new or updated profile back in its own worktree of the
master copy (`git -C <path-to-baton> worktree add <dir> -b profile/<harness>-<date>`),
commit there, and open a PR; the owner's checkout stays on its branch.

Change permission files only to record the roles' allowlist and setup's ask rules. On
"API rate limit exceeded", check `gh api rate_limit` and wait for its reset.

1. **Headless launch:** the exact argv that runs one prompt and exits.
2. **Model:** the exact argv words that choose a model.
3. **Effort:** how to set it and which values that model accepts. If it can't
   be set, effort is `default`.
4. **Sub-agents:** how they get their own model and effort. Find their agent
   definition files.
5. **Model that ran:** how to confirm it from a run's output.
6. **Guard:** how `tools/agents/guard` goes first on PATH; prove its `gh`
   and `git` shims both resolve to it.
7. **Allowlist:** which commands a session may run. Allowlist them narrowly;
   never blanket auto-approve. For OpenCode, start with the `*` deny-all, then
   allow what the roles need, plus setup's own `ask` rules and the worktree folder as an
   `external_directory` allow (`<folder>` and `<folder>/**`; `check` warns without it, since a
   relay implementer works in a worktree outside the checkout)
   (`harnesses/opencode.md`, Permission allowlist). Every role needs `python3
   tools/agents/ticket.py`, `python3 tools/agents/job.py`, `python3
   tools/agents/setup.py check`, `git`, the verify command, `gh`;
   the orchestrator also needs `python3 tools/agents/relay.py`; add the
   project's language tooling and run command, and any tools named in step 2. An extra or MCP server that can run shell
   commands or arbitrary code bypasses that
   list: deny that tool for every role, or leave the extra off, and prove the
   denial by hand with a real run; quote it.
8. **Signature:** how `AGENT_SIGNATURE` reaches the harness's shell, per session
   and per sub-agent, each with its own role's value (`orchestrator`, `implementer`, `reviewer`).
9. **Logs:** where a headless run's output and session transcript go.
10. **Interactive launch:** the exact argv that starts an interactive session with
    the guard first on PATH and `AGENT_SIGNATURE=orchestrator`. This is the line
    the report ends with.

For each headless role (step 6 smoke-tests it), still find how facts 6 to 8 are done, but mark them `[pending smoke]`: step 6 proves them by that role's smoke OK lines (`guard on path`, `git guard on path`, `guarded write refused`, `git write refused`, `allowlist allows ticket.py`, `allowlist refuses outside commands`, `signature set`; OpenCode also `unlisted tool refused`, `agent loaded`). Prove by hand what smoke doesn't run: the rest of the allowlist, logs (fact 9), a sub-agent's signature, and fact 10.

## 5. Record the results

- `docs/agents/project.json` `roles`: `harness`, `model` and `effort` for each
  of the three roles. For headless roles add `model_args`: the exact
  argv words from step 4, expanded by a whole `{model_args}` word in
  `harness_commands`. For sub-agent roles add `agent_file`, the path to their
  definition file.
- Write the implementer's and reviewer's agent definition files in the
  harness's own format, with their model, effort and a one-line purpose pointing
  at `bt-work`. If the harness has
  no sub-agent definition files, say so in `project.md`, give model and effort
  in each sub-agent brief, and leave `agent_file` unset. Baton's files, agent files included, stay tracked when the project ignores their folder: `check --fix` writes the exceptions.
- `harness_commands[<Harness>]`: the headless command from step 4, with
  `{prompt}` and `{model_args}` as separate words (and `{role}` for OpenCode's `--agent {role}`) and a narrow allowlist.
- `docs/agents/project.md`: one Harness locations line per harness (rules,
  hooks, logs, guard on PATH, signature), and one `Model proof` line per role
  quoting the evidence. Add the verify command and `notify_command` (empty
  means none) to `project.json`.

## 6. Smoke-test, then finish the install

`setup_mode` in `docs/agents/project.json` (recorded by install: `new` when origin had no branches then, else `existing`) says which path this is. Install ships a workflow file, so if any push is refused for a missing `workflow` scope, give the owner `gh auth refresh -s workflow` (with another credential helper, the same permission on its token) and stop; don't run it yourself.

- Run `python3 tools/agents/setup.py smoke --harness <H> --role <role>` for
  each headless role and a reviewer on another harness; it must pass. Each run checks only the extras enabled for that role. A FAIL line proves nothing. After each run, write its quoted OK lines into that role's Model proof in `docs/agents/project.md` and mark facts 6 to 8 `[verified: smoke]`; if smoke FAILs they become `[unverified]`.
- Apply the labels with `python3 tools/agents/setup.py check --fix`. When `setup_mode` is `new`,
  first commit the install and the records from step 5 and step 6's smoke runs on `main` and push it, before running
  `python3 tools/agents/ticket.py small-fixes` (it needs `main` there).
  `small-fixes` files the standing Small fixes spec and records its number as
  `small_fixes_spec` in `project.json`.
- Enable chosen extras with `python3 tools/agents/setup.py extras enable <Extra>
  [--roles a,b]` in project-scope config only. Nothing goes global without the
  owner's OK; say so in the report. Keep the Context7 key out of the repo.
- If the project has no CI, offer CI to the owner (recommended): a minimal `pull_request` workflow runs verify on every PR as independent proof. If they accept, run
  `python3 tools/agents/setup.py ci --write`, repeating `--setup-step "<yaml
  step>"` for language setup (for example `actions/setup-python` pinned to a SHA), then commit the workflow in the setup PR (below).
- Commit: when `setup_mode` is `new` the first commit on `main` holds the install and the records from step 5 and step 6's smoke runs; the `setup/small-fixes` PR then holds `small_fixes_spec`, extras config and the CI workflow, in this same session, before the report. Otherwise commit to a `setup/baton`
  branch. Push every setup commit as soon as it is made, so origin always holds the state; step 7 opens the PR.

## 7. Report, then stop

- Open the setup PR from the pushed setup branch (`setup/small-fixes` when `setup_mode` is `new`, else `setup/baton`). Use `docs/agents/templates/setup-pr.md`; check its body with `python3 tools/agents/ticket.py lint pr <file> --head setup/<branch>`, fixing and re-running until it passes, end it with `— orchestrator` as the last line, after any other footer. Then the last commit, pushed to that branch (the PR picks it up): set `setup_complete` in `docs/agents/project.json` to the contract version, for example `"7.7"`; `setup.py progress` reads it. The owner merges it.
- Write the setup report in the `docs/agents/templates/report.md` format. For
  each role, state its harness, model and effort, and what step 4 proved or
  could not prove.
- Under **Needs you**, with no headless role to smoke-test, ask the owner to confirm that the first orchestrator session's `check --quick` shows the guard OK.
- Tell the owner in the report that a newer contract arrives as a `setup/sync-<version>` PR (`main` is merged into open `spec/*` and `batch/*` branches).
- End the report with these two lines, using the launch line proved in step 4,
  then end this session: don't carry on as orchestrator.

Merge the setup PR first, then in the fresh session opened by the line below, type `/bt-think <your idea>`; the README's flow covers the rest.
open a fresh interactive session as orchestrator: AGENT_SIGNATURE=orchestrator PATH="<guard dir>:$PATH" <interactive launch line>

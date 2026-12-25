# Setup

`tools/agents/setup/` installs Baton into a project, checks it, and keeps it in sync. It runs
once per project, then now and then to check or sync. Nothing at runtime imports it; the
relay, job, watch and ticket code read `tools/agents/harness.py`.

Run it as a folder: `python3 tools/agents/setup <command>`. Standard library only; it prints
paths, never secret values.

## Commands

- `survey`: what this machine has for Baton. Read-only; it installs nothing.
- `install --project <dir> [--verify "<cmd>"] [--fix]`: run from the master copy
  (`<baton>/template/tools/agents/setup`). Copies the template in, writes
  `docs/agents/.contract-manifest.json`, then runs `check`. Existing files that differ are left
  alone and listed in `.work/migration.md`.
- `check`: verifies the project (below). `--quick` is the short session-start form,
  `--fix` applies the mechanical fixes, `--project <dir>` names the project.
- `smoke --harness <name> [--role <role>]`: runs a harness headless on a trivial job and checks
  the guard, signature, allowlist, logs and extras (for OpenCode, also that its plugin ran the guard). The result goes in `project.md`; the relay
  refuses a harness with no passing line.
- `progress`: read-only. Exit 0 when setup is finished on origin's default branch, 3 when not
  (it names the next step), 2 when git can't tell.
- `allowlist --harness <name>`: read-only; prints what that harness's permission config lets a headless role run
  as JSON rules (`[{"pattern": <glob>, "effect": allow|deny|ask}]`, last match wins, no match refused), or `null`.
  `ticket.py` runs it to check a ticket's Verify commands. `allowlist.py` has one adapter per harness; a project
  with a harness that has none declares `allowed_commands: {"<name>": [rules]}` in `project.json`.
- `permission-files [--project <dir>]`: read-only; prints as a JSON list the files a harness reads its permissions
  from (paths from the project root, globs allowed): each adapter's (`@adapter(name, files=...)`) plus the project's own
  `permission_files` list in `project.json`, which is how a harness with no adapter declares its files. `ticket.py`
  runs it once per command and leaves a ticket whose Touches or Exact targets name one of them for the orchestrator.
- `extras list|enable|disable <name>`: optional extras, project scope only.
- `sync [--master <dir>] [--accept-major]`: pulls a newer master contract. MINOR applies;
  MAJOR needs the owner's go-ahead, then `--accept-major`.
- `uninstall`: undoes `install` from the manifest and fixed rules. It deletes nothing that
  changed since install, and never touches GitHub or git history.

## What `check` verifies

- git: the repo's top level, an `origin` on GitHub, and `gh` authenticated with write
  permission, Issues enabled, label creation and `git push --dry-run` (full check only).
- Folders and ignores: `.work/`, the worktree folder, Baton's `.gitignore` blocks, and that every
  file Baton installs is committable (one managed block holds the exceptions).
- The contract: manifest, files edited by hand or missing, a newer master, labels, the
  Small fixes spec.
- Our skills installed (and Matt's originals not shadowing them), and `AGENTS.md` (a project's own file is noted, not changed).
- Harnesses: each headless command's binary resolves, the role table is usable, every harness with
  permission rules allows the commands each role needs and none that run anything (`ROLE_COMMANDS` and
  `NEVER` in `allowlist.py`), OpenCode's own rule shape (deny first, no `execute`, the worktree folder,
  sub-agent signatures), the OpenCode plugin file
  `.opencode/plugins/baton.js` for a project that uses OpenCode, extras and the Context7 key variable (never its value).
- The gh and git guards: first on PATH, or proved by the session hook.
- Secrets: `.env` files inside the repo.

Each line is OK, FIXED, WARN or FAIL; a FAIL makes the exit code 1.

## `check --fix`

Creates `.work/` and the worktree folder, adds Baton's `.gitignore` blocks, rewrites the managed
block, enables `core.hooksPath`, puts the guard first on PATH for Claude Code
(`.claude/settings.local.json`), and applies the labels. It never edits
a rule outside Baton's own markers.

## Sync

`sync` copies new and changed template files, removes files the master no longer ships (a file
you edited is kept and reported as a conflict), migrates `project.json` keys, and never touches
the project-owned files: `project.json`, `project.md` and `CODING_STANDARDS.md`. When setup's own
folder changed, it re-runs itself so the new steps apply. Baton installs no GitHub Actions workflow: sync
removes the `agents-contract.yml` and `verify.yml` an older Baton wrote when they are still its unedited
copies; one you edited by hand is left alone and reported.

A project installed before 8.0 has the old single-file setup program. The manifest lists it, the new
master doesn't ship it, so the first sync removes it and adds this folder. OpenCode allowlists that name
the old file need the new path; `check` warns and prints the rule to add.

## Uninstall

Run it from the main checkout, on a branch, and commit the result. It prints what it removed and
kept, warns about files Baton's `.gitignore` lines had hidden, and lists what it left on GitHub
(issues, labels, the Small fixes spec).

## Layout

`__main__.py` is the CLI; `lifecycle.py` install and sync; `uninstall.py`; `checks.py`, `guard.py`,
`gitignore.py`, `tracked.py`, `configs.py`, `extras.py` and `probes.py` the checks; `allowlist.py` the allowlist readers; `smoke.py`;
`survey.py`; `progress.py`; `project.py`; `report.py`; `base.py` shared helpers.

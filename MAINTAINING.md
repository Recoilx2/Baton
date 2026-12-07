# Maintaining baton

For people changing Baton itself: what an agent loads, how to change the rules, and how we know it works.

## How much an agent loads

Word counts of the template files. A test recomputes them, so the table fails
the suite when it goes stale:

| Layer | Loaded when | Words |
|---|---|---|
| AGENTS.md + CLAUDE.md, plus two lines from the hook (a third note while AGENTS.md is the project's own) | Always | 378 |
| `bt-work` (the router skill) | Starting any work | 607 |
| One step file | At that step | 201–1,166 each (12 files) |
| One `bt-` skill | When that step uses it | 38 (bt-architecture) to 2,104 (bt-wayfinder) |
| `orchestrator.md` | Orchestrator only | 1,195 |
| `contract.md` | Looking up a GitHub rule | 3,072 |
| `DESIGN.md` | Never | 23,576 |

Most rules are enforced by `ticket.py` and the guard, so agents don't have to
read them; the scripts refuse the wrong move and say what to do instead.

## Where the code lives

`template/tools/agents/ticket.py` is the entry point (`python3 tools/agents/ticket.py <command>`). It re-exports everything from the `ticketlib/` package next to it, so tests and `relay.py` still say `ticket.X`. Modules, bottom to top (each imports only from those above):

- `model.py`: constants, keywords, parsing, signatures, lint, labels; `approval.py`: approval and owner-gate checks.
- `github.py`: `Runner`, `Ctx`, gh access; `verify.py`: verify receipts and the merge proof.
- `claims.py`: claim, handoff, tried, release; `batch.py`: batches, integration, small-fixes; `nextjob.py`: what `next` offers (owner answers, due housekeeping).
- `decisions.py`: set, close, decide, paid-run; `review.py`; `merge.py`: merge, base merge, main into open branches, failing checks; `revert.py`: revert-check.
- `tickets.py`: lint, new, quick, check, block, note, labels, worktree, sync; `tidy.py`: tidy; `reports.py`: next, status, report, stale; `audit.py`; `cli.py`: parser and `main`.

A function looks names up in its own module, so a test that patches a name patches it where it is used. `mutation_check.py` targets the module the code sits in.

## Changing the rules

1. Edit `template/`.
2. Bump `Contract-Version` in `template/docs/agents/contract.md`:
   - **MINOR** for checks, template fixes and wording. Projects pick these
     up on their next `tools/agents/setup sync` (landed as a `setup/sync-<version>` PR
     the orchestrator merges after a fresh reviewer's verdict, which it may post itself), with one line in the next report.
   - **MAJOR** for roles, merging, spending or who decides what. Each
     project asks the owner before applying it.
3. Run the tests, then commit here. Each project records the commit it came
   from.

Project-specific rules never go in the template. They go in that project's
`docs/agents/project.md`.

## How we know it works

Five layers, each catching what the one before can't.

| Layer | What it answers | Where | Status (2026-12-06) |
|---|---|---|---|
| 1. Loop inventory | Are all the loops there, and do they connect? | `loops.json`, `tests/test_loops.py` | Built |
| 2. Simulations | Do the loops work end to end? | `tests/fake_github.py`, `tests/test_scenarios.py` | Built |
| 3. Contract audit | What actually happens on GitHub? | `ticket.py audit [--timeline]` | Built |
| Mutation check | Do the tests catch broken rules? | `python3 tests/mutation_check.py` | Full run on 7.1 (2026-11-23): 450 of 450 caught; the 25 entries whose files changed after that run were rerun on the release head and caught. 7.2 added 19 entries and changed 1 (contract version); all 20 were run with `--only` on the release head, each caught. 7.3 added 65 entries and changed 2 (contract version, the revert-check presence check); all 67 were run with `--only` on the release head, each caught. 7.4 added 25 entries and changed 2 (contract version, a skill refusal-rule line); all 27 were run with `--only` on the release head, each caught. 7.5 added 5 entries and changed 1 (contract version); all 6 were run with `--only` on the release head, each caught. 7.6 added 7 entries and changed 1 (contract version); all 8 were run with `--only` on the release head, each caught. 7.7 added 154 entries and changed 4 (contract version, the bt-work Extras-line target, the implementer-may-set target, the small-fixes branch target); the 158 were run with `--only` on the release head, each caught, and any timeout was rerun alone and caught. 7.8 added 60 entries and changed 2 (contract version, the finer-form target); the 55 were run with `-j 2 --only "7.8"`, and the 5 new ones with the changed target were run alone, each caught. A later 7.8 review added 16 entries for the CI manifest rule, the shared last-line helper and the restored text, dropped 4 whose targets were gone (the CI before/restore pair and two stale text targets), and changed 4 (CI recording, the last-line helper, the skill's next-step line and planning's tools pointer); the 20 new or changed ones were run with `-j 2 --only "<name>"`, each caught. A second 7.8 fix added 1 entry (the recorded-`after` exception) and changed 3 (the two `ci --write` targets and planning's tools pointer); the 4 new or changed ones were run with `--only "<name>"`, each caught. 7.9 added 25 entries and changed 2 (contract version, the 7.3 `exit 127` target); the 25 new ones were run with `--only "7.9"` and the two changed ones alone on the release head, each caught. 7.10 added 79 entries and changed 9 (contract version, the FAILED-smoke-line, any-harness smoke-line and smoke-record targets, the prompt_file placeholder target, the Serena-deny, no-matching-rule and rule-action-glob targets, and the setup skill's smoke-lines target), counted against the final 7.9; the 79 new ones were run with `-j 3 --only "7.10"` and the 9 changed ones each alone on the release head, and each was caught. The first run of the 79 had one setup failure (a target text a refactor had moved: "7.10 the AGENTS.md check needs no file"); it was retargeted and rerun alone, and caught. Earlier runs had two survivors ("7.10 review needs no brief file" and "7.10 an older smoke line's note no longer names its role"); a test was added for each and both were caught. "prompt_file placeholder ignored" and "7.10 an older smoke line verifies nobody" used to time out, because a `test_relay` SIGINT test waited forever for a child that never started; its waits are now bounded, so both are caught by a failing test, not by the 15-minute limit (each rerun alone finished in about the suite's own five minutes). 7.11 added 23 entries and changed 3 (contract version, the 7.7 worktree-folder target and the 7.10 first-rule target, both retargeted at the code that moved into `worktree_folder` and `first_is_deny`), counted against the final 7.10; the 23 new ones were run with `-j 3 --only "7.11"` and the 3 changed ones each alone on the release head, and each was caught (no survivors, no timeouts). 7.12 added 37 entries and changed 3 (contract version and the two 7.10 smoke targets, "smoke takes any first line as the loaded agent" and "smoke checks the implementer's agent for every role", both retargeted at the rewritten `agent loaded` check), counted against the final 7.11; the 37 new ones were run with `-j 3 --only "7.12"` and the 3 changed ones each alone on the release head, and each was caught. The first run of the 36 then written had one survivor ("7.12 smoke failure doesn't cut a long first line", because the long first line was only on stdout); the fake harness now prints a long first line on both streams, the entry was split into a stderr and a stdout one, and both were rerun and caught. 7.13 added 30 entries, changed 6 (contract version, the two 7.10 smoke targets again, and the three 7.12 profile-text targets) and dropped 1 (the 7.12 "finds the header anywhere in a stream", whose target is gone), counted against the final 7.12; the 30 new ones were run with `-j 3 --only "7.13"`, the 6 changed ones and the unchanged 7.12 smoke entries each alone, and all were caught. One new entry's target text was wrapped across two lines in DESIGN.md, which stopped that run with a setup error (not a survivor) after 23 were caught; the target was fixed and the 7 "7.13 DESIGN" entries rerun and caught. 7.14 added 48 entries, changed 3 (contract version, "serena cache not ignored" retargeted as "serena cache block no longer recognised by uninstall" at `RETIRED_IGNORED_DIRS`, and the 7.11 "smoke judges the implementer's extras for any role" target at the shorter `smoke_extras` call) and dropped 7 (the Serena/uv survey, RTK evidence, Serena session-start line, Claude RTK profile, OpenCode Serena session-start line, and the two 7.11 per-role-extras profile entries, whose targets are gone), counted against the final 7.13; the 48 new ones were run with `-j 3 --only "7.14"` and the 3 changed ones each alone, and all were caught (no survivors, no setup errors). 7.15 added 106 entries (58 "7.15 msg", 44 "7.15 watch", 4 "7.15 rel") and changed 21 (contract version, 18 messaging targets whose text moved, and the "pr list without --limit" and "7.3 resume skips the session start" targets the watcher moved), counted against the final 7.14; "7.15 msg" was run with `-j 2 --only "7.15 msg"` (52 of 52 caught, then the 6 added after the blind test and the entries they retargeted with `--only "7.15 msg reporting"`, 17 of 17, and `--only "7.15 msg skill's proposal"`, 6 of 6), "7.15 watch" with `-j 2` (42 of 42 caught, and the 2 added for the per-command wrapper guard each alone, caught), and the "7.15 rel" and changed ones each alone on the release head. 8.0 added 55 entries (the spec-approval go-ahead, the fresh breakdown review and its checklist, the optional walkthrough, the interpretation door rule, the told-not-asked message, the retired owner-approval wording, the major-bump refusal) and changed 2 (contract version and "7.15 msg planning shows tickets by number", retargeted at the new step 5), counted against the final 7.15; the 55 new ones were run with `-j 3 --only "8.0"` and the 2 changed ones each alone on the release head, and all were caught; after the final 7.15 was merged in, `-j 3 --only "8.0"` (55 of 55), `-j 3 --only "7.15 msg"` (58 of 58) and the contract version were rerun, all caught. |
| 4. Pilot | Do real agents follow it? | A throwaway private repo | Needs the owner's go-ahead |
| 5. Ongoing | Is it still working? | Housekeeping runs the audit at session start and after each ship or batch | Starts with the first project |

The mutation check runs its breaks in parallel (`-j N` / `--jobs N`, default
CPU count minus one); the full run took about 2 hours on the test container (2026-11-17), so
run it before a release, not on every change.

The tests run with a stub `gh` first on `PATH` (`tests/_tmp.py`), so they and the processes they start never reach GitHub; `gh auth status` alone would spend API quota on every run. A test that needs a working `gh` puts its own fake in front of the stub.

- **Layer 1** checks that every loop's doc exists and names its skills and
  commands. It also checks that every exit leads to a loop, the owner or an
  end; that every loop is reachable from a session start; that every owner
  interruption is on the agreed list; and that every cycle not passing through
  the owner has a limit.
- **Layer 2** plays both roles through whole loops with the real
  `ticket.py` against an in-memory GitHub:
  - plan → build → review (changes, then the round limit) → the owner
    answers → resume → merge → ship;
  - stuck and resumed;
  - a stale claim released (by activity: batch ended, relay halted, claimant moved on);
  - the relay run against a fake harness command, and `job.py` against real processes;
  - a batch run;
  - a merge that doesn't fast-forward;
  - wayfinder;
  - the close rules.

  Each scenario ends with a clean audit. A final scenario breaks each rule on
  purpose and checks the audit catches it.
- **Layer 3** reads a real repo's history and counts violations:
  - two statuses, or a spec with a status;
  - a status change with no signed comment;
  - an unsigned keyword comment;
  - `in-progress` with no claim, and stale claims;
  - template failures;
  - a slice closed without its commit on `main`;
  - a PR body failing the contract, or a merge without an `Approved`.

## Before using it on a real repo

Pilot it on a small throwaway repo, running through every lane once:

- plan
- batch
- a deliberate failure
- review
- a bug
- a paid-run request using a stub
- ship

Then migrate existing repos one at a time.

## Setting up a project

The setup session's full procedure is in [skills/bt-setup/SKILL.md](skills/bt-setup/SKILL.md):
survey, propose once, install, prove every harness, then close. Read it before
running setup; the session that runs it is throwaway and never becomes the
orchestrator.

## What's in a project after install

```
AGENTS.md                      always loaded: roles and pointers
CLAUDE.md                      @AGENTS.md
CODING_STANDARDS.md            the reviewer's rules (project-owned; empty at install)
.claude/settings.json          optional session-start and PreToolUse hooks (Claude Code)
.github/workflows/agents-contract.yml   flags issues and PRs that break the contract
docs/agents/
  contract.md                  the GitHub contract (versioned)
  labels.json                  label names, colours and allowed moves
  project.json, project.md     this project's settings and rules (project-owned)
  orchestrator.md              loaded by the orchestrator only
  reporting.md                 how to write to the owner
  steps/*.md                   one file per situation, loaded only when needed
  templates/*.md               ticket types, PR body, handoff, report formats
  issue-tracker.md, triage-labels.md, domain.md   the config our forked skills read
  skills.json                  our skills, their sources and superseded ones
.claude/skills/bt-*/, .agents/skills/bt-*/   our skills, one master copy installed for each harness
tools/agents/
  ticket.py                    every GitHub action, done the contract's way
  setup/                       the one-time setup program (install, check, sync; see its README.md)
  harness.py                   what relay, job, watch and ticket read at runtime: command templates, roles, extras
  job.py                       run a long command detached, wait for it in Python (capped output)
  relay.py                     starts headless implementer sessions for the jobs `next` names
  watch.py                     orchestrator only: tells the owner when the session ends with work in flight
  guard/gh                     allowlist: reads and the contract's raw writes pass, every other gh write is refused
  hooks/                       git hooks: no pushes to main or force-pushes, Refs #n, key scan
.work/                         scratch (gitignored); skills.json resolved by setup
```

## Our skills

**Skills are ours.** We take the best method from any source, change it
freely, and drop what we don't use. Where a skill came from is recorded in
its header and nowhere else.

The `bt-` skills in `template/skills/` are Matt Pocock's skills merged with
this system's rules, so an agent reads one coherent set of instructions instead
of his skill plus corrections. They're a fork, under his MIT licence:
`template/skills/LICENSE-mattpocock-skills` ships with them. Each `SKILL.md`
records the upstream path and hash it came from.

- `bt-diagnosing-bugs`, `bt-tdd` and `bt-code-review` also carry a few rules
  adapted from obra/superpowers (MIT), noted in their headers.
- `bt-work` is our own: the router every session starts from.
- Matt's `codebase-design`, `wait-what` and `writing-for-agents` are forked as
  `bt-codebase-design`, `bt-wait-what` and `bt-writing-for-agents`. Baton calls
  no outside skills: every instruction an agent loads is ours.
- His originals of the merged skills can stay installed. Setup warns when
  they're there, and agents are told to use the `bt-` ones.
- **When Matt updates a skill,** `tools/agents/setup check` warns that upstream changed
  (it compares `skills-lock.json` with the recorded hash). The lock file is in
  the project root, written by the skills installer; the check is skipped when
  it's absent, as it is in this master copy. Regenerate that
  `bt-` skill here from his new version, run the tests, and release it as a
  MINOR update.

## Relay and guard

These were in the README's Known limits.

- **How the relay works, and where it stops.** `ticket.py next --role …` names
  each role's next job; in two-harness mode `tools/agents/relay.py` starts the
  implementer's session for it. It is plain Python, not an agent: it waits for a
  job, claims a "Build #n" ticket (a refused claim is skipped), writes a prompt,
  runs the headless command from `project.json` `harness_commands`, and checks
  that the session left a signed comment or a commit. For an approved batch it
  runs one session for the whole batch ("Run the batch on spec #n"); the
  implementer's own sub-agents build the tickets. Each relay is one identity
  (`implementer#1`; its harness, model and effort come from `roles.implementer`), the orchestrator starts it once a fresh reviewer
  approves the breakdown (`relay.py start --detach --as implementer#1`), and your approval of the spec is the
  go-ahead for the spend. The method is the loop: the session follows `bt-work`,
  and a failure goes up the failure ladder and ends in a stuck handoff.
  - **Limits.** It halts and tells you (exit 3, `notify_command`) when a session
    ends with no progress or two sessions in a row fail; it never releases a
    claim itself. A halted relay leaves a signed `Relay halted` note, which makes
    its claim stale for `ticket.py stale --release`. It stops when the spec
    ships or you say stop (`relay.py stop`). A session that outlasts `--limit`
    (default 8h) is killed, logged and counted as failed, so a hung harness
    can't stall it. The session's output goes to
    `.work/relay/<identity>/<n>.log` only; the orchestrator never reads it,
    and after a halt a fresh sub-agent summarises it.
  - **Permissions are an allowlist, not `--auto`.** `harness_commands` names the
    tools a session may run (`ticket.py`, `git`, the verify command, the language
    tooling). The relay refuses a harness without a passing smoke test
    (`tools/agents/setup smoke`; see Smoke test results in `project.md`). Whether an
    enterprise policy restricts the CLI flags is unverified until that test runs.
    The orchestrator is interactive only: nothing starts it.
  - **Long commands.** `job.py run` starts a command detached and `job.py wait`
    waits for it in Python (one line out, capped tails), so no agent polls.
- **The guard works through PATH, in any harness, with no hooks.** `tools/agents/guard`
  (a `gh` shim and a `git` shim that refuses `--no-verify`) first on PATH is the primary route; for Claude Code, `tools/agents/setup check --fix` writes it
  to `.claude/settings.local.json` (empirically checked with the VS Code extension's
  binary; see DESIGN.md). Claude's PreToolUse hook is an optional second route and
  never runs under a managed-hooks-only policy. Both leave a marker in the git common
  dir, and `tools/agents/setup check` reports OK only when it sees the shim on PATH or the hook
  having run; otherwise it warns and prints how to fix it. Nothing is assumed.
- **One API call is best effort:** listing the issues a landed ticket blocks.
  If it fails, `merge` prints a note to remove those edges by hand.

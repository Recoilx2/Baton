# baton

The master copy of the owner's agent system. The owner stays the architect:
they say *what*, the agents work out *how*, and only architect-level decisions
come back to them.

## What it's for

1. **Everyone on the same page, anywhere.** GitHub is the one central place.
   Every ticket, decision, handoff and review lives there, so any LLM in any
   harness, pointed at the repo, can pick up where the last one stopped. With
   baton installed it understands the setup from `AGENTS.md` alone, and
   everything it writes to GitHub follows one contract that `ticket.py`
   enforces.
2. **It works like a good engineer, not a guesser.** It diagnoses a bug
   before fixing it, researches what it doesn't know, plans before building,
   writes the failing test first, proves "done" with fresh evidence, and stops
   and asks instead of repeating a fix that didn't work.

Two rules follow from these:

- **Roles, not harnesses.** An agent takes on a role (orchestrator or
  implementer) for a session. Which harness or model plays it changes from
  project to project.
- **Skills are ours.** We take the best method from any source, change it
  freely, and drop what we don't use. Where a skill came from is recorded in
  its header and nowhere else.

- **[DESIGN.md](DESIGN.md):** every decision and the reasoning behind it. For
  people. Agents never load it.
- **[template/](template/):** what gets copied into each project.
- **[loops.json](loops.json):** every loop in the system as data: trigger
  doc, skills, commands, exits and limits. The tests check it against
  `template/`.
- **[tests/](tests/):** run `python3 -m unittest discover -s tests`.

## For the owner

**New or existing project:** tell the orchestrator one sentence:

> Read <path-to-baton>/README.md and set this project up.

`<path-to-baton>` is wherever you cloned this repo.

It asks you a short round of questions, installs everything, and reports back.
In an existing repo it never overwrites the rules already there. It shows you
what would change and carries out the move as cleanup tickets.

**After that,** use plain requests. The orchestrator maps each one to the
right steps:

| You say | What happens |
|---|---|
| "Let's think about X" | A grill: every open question in one round, each with a recommended answer |
| "Plan it" | Spec and tickets, then a breakdown and batch proposal for you to approve |
| "Do this" / "Build it" | The work loop; you hear back when it's done or stuck |
| "X is broken" | The bug lane: root cause, then a fix with a test that reproduces it |
| "Where are we?" | Status: done, in progress, blocked, waiting on you |
| "Review it" | A review by the other role, running the code |
| "Ship it" | Final review, demo, then the merge to `main` after your go-ahead |
| "Look at the architecture" | A codebase survey, then a grill on the candidate you pick |
| "I don't follow" | The last point, re-explained |

Small changes ("fix this") don't each ask for a merge: they land on the
standing Small fixes spec's branch and ship to `main` together, with one go-ahead
from you. A PR that falls behind its base is brought up to date by `ticket.py
merge` itself when the merge is clean, the reviewed change is unchanged and
verify passes; the review stays valid. Evidence (test runs, revert proofs)
goes in the PR, not committed to the repo, unless the project sets
`evidence_dir`.

You're interrupted only to:

- approve a breakdown or batch;
- make your decisions;
- approve merges to `main`;
- approve paid runs;
- deal with stuck halts.

Everything else shows up in reports.

## For the orchestrator: setting up a project

Run these from the project's root. Report to the owner with the setup report
format (`template/docs/agents/templates/report.md`).

1. **Ask the owner, in one round:**
   - the project's verify command (how to prove the code works);
   - how they want to be notified (a command, or none); step 5 records it.
2. **Install:**
   ```
   python3 <path-to-baton>/template/tools/agents/setup.py install \
     --project . --verify "<command>"
   ```
   This does the following:
   - copies the template and records the contract version and master commit
     in `docs/agents/.contract-manifest.json`;
   - creates `.work/` and gitignores it;
   - creates the worktree folder `<workspace>/.worktrees/<repo>/`;
   - runs the full check.
3. **If it lists MIGRATION files** (an existing repo), don't overwrite them.
   Read `.work/migration.md`, map each file onto the contract, show the owner
   what changes, and carry out the move as a cleanup ticket breakdown.
4. **Apply the labels:** `python3 tools/agents/setup.py check --fix`. It
   creates or fixes the GitHub labels from `docs/agents/labels.json`. Then
   `python3 tools/agents/ticket.py small-fixes` (as the orchestrator): it files
   the standing "Small fixes" spec with its integration branch and records the
   number as `small_fixes_spec` in `docs/agents/project.json`, to be committed
   with the setup files. It needs `main` on GitHub: in a brand-new repo run it
   after the first push and commit `project.json` through a `setup/small-fixes`
   PR the owner merges.
5. **Look up the harness locations and record them** in
   `docs/agents/project.md`:
   - where each harness keeps its rules, hooks and session logs;
   - how `tools/agents/guard` is put first on each
     harness's PATH;
   - how each harness sets `AGENT_SIGNATURE` (`<role> · <harness> · <model>`).
     It's per session and per sub-agent, set at launch or passed as `--as`,
     not a fixed project setting. `<model>` is a short display name ("Opus
     5.5", "Sonnet 5.5"). Shell state doesn't persist between tool calls, so
     sub-agents export it in every shell command.

   Put one `- <Harness>: …` line per harness under Harness locations
   (`- OpenCode: not used` if so); setup check's OpenCode warnings clear once
   it's there.

   Record the owner's notification answer (step 1) as `notify_command` in
   `docs/agents/project.json` (for example `curl -d {message}
   ntfy.sh/<topic>`). Empty means no notifications.

   For Claude Code, the template's `.claude/settings.json` adds the
   session-start hook. For OpenCode, look the locations up; they're
   unverified.
6. **Commit the installed files:**
   - Brand-new repo (no `main` yet): commit them as the first commit on `main`
     and push (the pre-push hook allows creating `main`).
   - Existing repo: commit on a branch `setup/baton` and open a PR. The owner
     merges that one PR on GitHub themselves; the contract applies only once
     it's merged. Write its body from
     `docs/agents/templates/setup-pr.md`.
7. **Syncing a newer contract** lands the same way: commit on
   `setup/sync-<version>`, open a PR from the sync block of the setup-PR template, and the
   owner merges it on GitHub (audit exempts `setup/*`). Then merge `main` into
   every open `spec/*` and `batch/*` branch, so worktrees cut from them read
   the new rules; worktrees cut before a sync keep the old rules until their
   branch merges the base in.
8. **Every session after that:** the hook runs `setup.py check --quick`, and
   `docs/agents/orchestrator.md` takes over.

`CODING_STANDARDS.md` is empty at install, so the Standards review can give
only advisory smells until the owner adds rules or accepts the smell baseline;
the setup report asks.

## What's in a project after install

```
AGENTS.md                      always loaded: roles and pointers
CLAUDE.md                      @AGENTS.md
CODING_STANDARDS.md            the reviewer's rules (project-owned; empty at install)
.claude/settings.json          session-start hook (Claude Code)
.github/workflows/agents-contract.yml   flags issues and PRs that break the contract
docs/agents/
  contract.md                  the GitHub contract (versioned)
  labels.json                  label names, colours and allowed moves
  project.json, project.md     this project's settings and rules (project-owned)
  orchestrator.md              loaded by the orchestrator only
  reporting.md                 how to write to the owner
  steps/*.md                   one file per situation, loaded only when needed
  templates/*.md               ticket types, PR body, handoff, report formats
  issue-tracker.md, triage-labels.md, domain.md   the config Matt's skills read
  skills.json                  our skills, Matt's still used as-is, superseded and excluded ones
.claude/skills/bt-*/, .agents/skills/bt-*/   our skills, one master copy installed for each harness
tools/agents/
  ticket.py                    every GitHub action, done the contract's way
  setup.py                     install, check, sync
  guard/gh                     refuses raw merges, closes, approvals and status edits
  hooks/                       git hooks: no pushes to main or force-pushes, Refs #n, key scan
.work/                         scratch (gitignored); skills.json resolved by setup
```

## How much an agent loads

Word counts of the template files. A test recomputes them, so the table fails
the suite when it goes stale:

| Layer | Loaded when | Words |
|---|---|---|
| AGENTS.md + CLAUDE.md, plus two lines from the hook | Always | 284 |
| `bt-work` (the router skill) | Starting any work | 534 |
| One step file | At that step | 144–559 each (12 files) |
| One `bt-` skill | When that step uses it | 87 (bt-grill-with-docs) to 2,232 (bt-wayfinder) |
| `orchestrator.md` | Orchestrator only | 530 |
| `contract.md` | Looking up a GitHub rule | 2,101 |
| `DESIGN.md` | Never | 10,100 |

Most rules are enforced by `ticket.py` and the guard, so agents don't have to
read them; the scripts refuse the wrong move and say what to do instead.

## Our skills

The `bt-` skills in `template/skills/` are Matt Pocock's skills merged with
this system's rules, so an agent reads one coherent set of instructions instead
of his skill plus corrections. They're a fork, under his MIT licence:
`template/skills/LICENSE-mattpocock-skills` ships with them. Each `SKILL.md`
records the upstream path and hash it came from.

- `bt-diagnosing-bugs`, `bt-tdd` and `bt-code-review` also carry a few rules
  adapted from obra/superpowers (MIT), noted in their headers.
- `bt-work` is our own: the router every session starts from.
- Matt's `codebase-design`, `wait-what` and `writing-for-agents` are still
  used as they are. `wait-what` is now a required Matt skill, alongside the
  other two.
- His originals of the merged skills can stay installed. Setup warns when
  they're there, and agents are told to use the `bt-` ones.
- **When Matt updates a skill,** `setup.py check` warns that upstream changed
  (it compares `skills-lock.json` with the recorded hash). The lock file is in
  the project root, written by the skills installer; the check is skipped when
  it's absent, as it is in this master copy. Regenerate that
  `bt-` skill here from his new version, run the tests, and release it as a
  MINOR update.

## Changing the rules

1. Edit `template/`.
2. Bump `Contract-Version` in `template/docs/agents/contract.md`:
   - **MINOR** for checks, template fixes and wording. Projects pick these
     up on their next `setup.py sync` (landed as a `setup/sync-<version>` PR
     the owner merges), with one line in the next report.
   - **MAJOR** for roles, merging, spending or who decides what. Each
     project asks the owner before applying it.
3. Run the tests, then commit here. Each project records the commit it came
   from.

Project-specific rules never go in the template. They go in that project's
`docs/agents/project.md`.

## How we know it works

Five layers, each catching what the one before can't.

| Layer | What it answers | Where | Status (2026-11-15) |
|---|---|---|---|
| 1. Loop inventory | Are all the loops there, and do they connect? | `loops.json`, `tests/test_loops.py` | Built |
| 2. Simulations | Do the loops work end to end? | `tests/fake_github.py`, `tests/test_scenarios.py` | Built |
| 3. Contract audit | What actually happens on GitHub? | `ticket.py audit [--timeline]` | Built |
| Mutation check | Do the tests catch broken rules? | `python3 tests/mutation_check.py` | 130 of 130 deliberate breaks caught |
| 4. Pilot | Do real agents follow it? | A throwaway private repo | Needs the owner's go-ahead |
| 5. Ongoing | Is it still working? | Housekeeping runs the audit at session start and after each ship or batch | Starts with the first project |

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
  - a stale claim released;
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

## Known limits (as of 2026-11-15)

- **The `bt-` skills were merged by three agents working in parallel and
  checked by the tests** (frontmatter, references, paths, commands). The two
  real runs below are their first use in sessions.
- **Sandbox run on real GitHub (2026-11-15):** a spec with parallel
  implementers, a batch, the final review, the Cleanup gate and the ship.
- **Blind setup run on real GitHub (2026-11-15):** a fresh orchestrator given
  only "Read the README and set this project up", then a quick feature and the
  bug lane. Both runs' findings are fixed in contract 3.1 and 4.0.
  `ticket.py --dry-run <command>` prints every write without making it.
- **OpenCode is unverified:** its session-start hook, how to put the guard on
  its PATH, and where its session logs live. Setup records what it finds in
  `project.md`.
- **One API call is best effort:** listing the issues a landed ticket blocks.
  If it fails, `merge` prints a note to remove those edges by hand.
- **The guard is active in Claude Code** through a PreToolUse hook. For OpenCode, setup
  reports it until `tools/agents/guard` is on its PATH (recorded in `project.md`).
- **Owner approvals are typed text.** `--owner` and `--owner-go-ahead` record
  the owner's words as the agent typed them. On one shared account nothing can
  check that the owner said them.
- **Waking up is pull, not push.** `ticket.py next --role …` names each role's
  next job, but something still has to start a session: the owner, a
  harness's own loop, or a shell loop around its command-line mode.
- **Global rule files can contradict the contract.** If one does,
  `setup.py check` warns and prints the one line to add; whether to edit it is
  the owner's call.
- **The guard and hooks catch accidents, not deliberate bypass.** On private repos
  without GitHub Pro there's no branch protection, so the workflow can only
  flag and repair after the fact.
- **Notifications** go through `notify_command`, so they need one set up
  per project.

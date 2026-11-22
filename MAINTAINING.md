# Maintaining baton

For people changing Baton itself: what an agent loads, how to change the rules, and how we know it works.

## How much an agent loads

Word counts of the template files. A test recomputes them, so the table fails
the suite when it goes stale:

| Layer | Loaded when | Words |
|---|---|---|
| AGENTS.md + CLAUDE.md, plus two lines from the hook | Always | 330 |
| `bt-work` (the router skill) | Starting any work | 660 |
| One step file | At that step | 189–784 each (12 files) |
| One `bt-` skill | When that step uses it | 73 (bt-wait-what) to 2,330 (bt-wayfinder) |
| `orchestrator.md` | Orchestrator only | 1,007 |
| `contract.md` | Looking up a GitHub rule | 2,725 |
| `DESIGN.md` | Never | 15,620 |

Most rules are enforced by `ticket.py` and the guard, so agents don't have to
read them; the scripts refuse the wrong move and say what to do instead.

## Where the code lives

`template/tools/agents/ticket.py` is the entry point (`python3 tools/agents/ticket.py <command>`). It re-exports everything from the `ticketlib/` package next to it, so tests and `relay.py` still say `ticket.X`. Modules, bottom to top (each imports only from those above):

- `model.py`: constants, keywords, parsing, signatures, lint, labels; `approval.py`: approval and owner-gate checks.
- `github.py`: `Runner`, `Ctx`, gh access; `verify.py`: verify receipts and the merge proof.
- `claims.py`: claim, handoff, tried, release; `batch.py`: batches, integration, small-fixes; `nextjob.py`: what `next` offers (owner answers, due housekeeping).
- `decisions.py`: set, close, decide, paid-run; `review.py`; `merge.py`: merge, base merge, failing checks.
- `tickets.py`: lint, new, quick, check, block, note, labels, worktree, sync; `reports.py`: next, status, report, stale; `audit.py`; `cli.py`: parser and `main`.

A function looks names up in its own module, so a test that patches a name patches it where it is used. `mutation_check.py` targets the module the code sits in.

## Changing the rules

1. Edit `template/`.
2. Bump `Contract-Version` in `template/docs/agents/contract.md`:
   - **MINOR** for checks, template fixes and wording. Projects pick these
     up on their next `setup.py sync` (landed as a `setup/sync-<version>` PR
     the orchestrator merges after a fresh review), with one line in the next report.
   - **MAJOR** for roles, merging, spending or who decides what. Each
     project asks the owner before applying it.
3. Run the tests, then commit here. Each project records the commit it came
   from.

Project-specific rules never go in the template. They go in that project's
`docs/agents/project.md`.

## How we know it works

Five layers, each catching what the one before can't.

| Layer | What it answers | Where | Status (2026-11-16) |
|---|---|---|---|
| 1. Loop inventory | Are all the loops there, and do they connect? | `loops.json`, `tests/test_loops.py` | Built |
| 2. Simulations | Do the loops work end to end? | `tests/fake_github.py`, `tests/test_scenarios.py` | Built |
| 3. Contract audit | What actually happens on GitHub? | `ticket.py audit [--timeline]` | Built |
| Mutation check | Do the tests catch broken rules? | `python3 tests/mutation_check.py` | Full run on 6.11 (2026-11-22): 343 of 345 caught; the 2 gaps closed in 6.15. Mutations added since each proved caught. |
| 4. Pilot | Do real agents follow it? | A throwaway private repo | Needs the owner's go-ahead |
| 5. Ongoing | Is it still working? | Housekeeping runs the audit at session start and after each ship or batch | Starts with the first project |

The mutation check runs its breaks in parallel (`-j N` / `--jobs N`, default
CPU count minus one); the full run took about 2 hours on the test container (2026-11-17), so
run it before a release, not on every change.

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

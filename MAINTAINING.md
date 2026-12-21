# Maintaining baton

For people changing Baton itself. The design and its reasons are in [DESIGN.md](DESIGN.md); past decisions are in [CHANGELOG.md](CHANGELOG.md).

## How much an agent loads

Word counts (`wc -w`) of the current files:

| Layer | Loaded when | Words |
|---|---|---|
| `AGENTS.md` + `CLAUDE.md`, plus the session-start lines `ticket.py next` prints once | Always | 346 |
| `bt-work` (the orchestrator skill) | Starting any work | 714 |
| One `bt-` skill (its whole folder) | When that step uses it | 40 (bt-architecture) to 2,205 (bt-writing-for-agents, a maintainer's guide) |
| `DESIGN.md`, `CHANGELOG.md` | Never | 3,150 and 17,553 |

Most rules are enforced by `ticket.py` and the guard, so agents don't read them; the code refuses the wrong move and says what to do instead. Skills stay lean and self-contained: each is sized like Matt's (his `grilling` is 333 words), and the structural lint in the tests holds each to its target plus 15%.

## How to fix Baton

Faults come in families that share a cause. Patching only the case that failed leaves the rest of its family to fail next, and the code grows with every patch. So a fix starts from the family and should leave less code than it found.

1. **Reproduce it.** A dead end (`next` offers a step its command refuses, or a refusal no step clears) becomes a flow in `tests/test_flows.py`; anything else gets a regression test where that code's tests live. Run `tests/test_flows.py` first: its walker fails on dead ends nobody has filed yet. A check `next` runs per ticket or PR gets a test on a board of 20 or more that counts its calls.
2. **Name the family, and find every member before changing one.**
   - *A rule written twice:* something other than the step's blockers function decides whether the step is ready (`next`, `spec_stage`, `classify_flight`, a check inside the command), or two sentences in the skills state one rule differently.
   - *A refusal with no way out:* a blocker code with no `FIXES` entry, or a refusal that names an action no role is given.
   - *A fact kept in two places:* a copy that can go stale, or text one module writes and another re-parses.
   - *An assumption about where code runs:* the main checkout, the current directory.
   - *Leaning on one harness:* deciding what happened from a harness's exit code, output or settings.

   - *Waits that wait on each other:* a blocker that waits for work that itself waits on the blocked item.
   - *Cost that grows with the board:* a check run per ticket or PR that recomputes something shared.

   Finding every member means searching every call site of the code at fault, not judging that the family is covered: the PR lists the sites checked. A fault that fits none of these starts a new family; name it in the changelog entry.
3. **Fix the cause, by deleting where you can.** `merge`, `claim` and `check --promote` each have one `<step>_blockers` function; the command reads it, and so does everything that offers the step or asks the owner about it. Another step gets one before a second place checks it. A new precondition goes into that function, with a `FIXES` entry in `ticketlib/rules.py` naming who clears it, never into the command alone or `next` alone. A fact has one writer and one reader, or is computed from its source. Where clearing a blocker is mechanical and can be undone, the step does it instead of refusing.
4. **Fix it for every harness, or for none.** Tool knowledge lives only in setup and the harness profiles. A fault that only one harness shows is fixed where every harness meets Baton (`ticket.py`, the guards, the git hooks), and a run's outcome is read from what `ticket.py` recorded. What can't be fixed there is that harness's limit, not a Baton fault: say so on the ticket and close it.
5. **Judgment faults stay prose.** Change the sentence where it lives, and add no rule that another sentence already covers.
6. **Keep the code from growing.** A test caps the runtime code (`template/tools`, `setup/` excluded) beside the skills' word budgets. Stay under it by deleting code, never by packing it tighter. A fix that has to grow it raises the cap in the same commit and says why in its changelog entry.

## How to release

1. Edit `template/` (and the docs here).
2. Bump `Contract-Version` in `template/docs/agents/contract.md`. **MINOR** for checks, template fixes and wording: projects pick it up on their next `python3 tools/agents/setup sync`, landed as a PR the orchestrator merges after a fresh reviewer's verdict. **MAJOR** for roles, merging, spending or who decides what: each project asks its owner before applying it.
3. Add a CHANGELOG entry at the top: date, version, MINOR or MAJOR, why, what changed, in plain words.
4. Run the suite: `python3 -I -B -m unittest discover -s tests`. It runs with a stub `gh` first on `PATH` (`tests/_tmp.py`), so it never reaches GitHub.
5. For a release touching code or skills, do a sandbox run ([sandbox/README.md](sandbox/README.md)) before the PR and put its result row in the PR body; wording-only releases write "Sandbox: skipped (wording only)".
6. Run mutation checks for the gates the release changed, never the full list: `python3 tests/mutation_check.py -j 3 --only "<name>"`.
7. After the owner merges, tag the merge commit `v<version>`.

Project-specific rules never go in the template. They go in that project's `docs/agents/project.md`. The skills are forks of Matt Pocock's (MIT; the licence ships in `template/skills/`) plus a few rules adapted from obra/superpowers; each header records where it came from, and nothing is regenerated from upstream. Write skills and rules by `bt-writing-for-agents`.

## Testing policy

Write behaviour tests: run the real code against the in-memory GitHub (`tests/fake_github.py`) and assert what happened. Never pin wording, because a test that asserts a sentence only blocks improving it; the one document lint is structural (commands, flags and repo paths a skill names exist, and word budgets hold). Name test files for what they test, never for a release, and keep a regression test for every real bug fix. Mutation checks apply only to gating code: claims, approval, merge, verify and the revert check, the guard and hooks, setup's allowlist and safety checks, and the spec-approval and breakdown gates. Never target Markdown.

**Mutation status (2026-12-07):** the runner checks the unmutated suite first, counts only failing assertions as caught and runs only the modules for each file. The 8.0 entries are pruned to gating code; all 303 were caught on the 8.0 release head before it merged.

## Setup and harness profiles

`template/tools/agents/setup/` is the one-time setup program: `__main__.py` is the CLI, `lifecycle.py` install and sync, `uninstall.py`, the `checks`, `guard`, `gitignore`, `tracked`, `configs`, `extras` and `probes` modules the checks, plus `smoke.py`, `ci.py`, `survey.py`, `progress.py`, `project.py`, `report.py` and `base.py`. Its README documents commands and checks; keep it current when you change either. Runtime code (`relay.py`, `job.py`, `watch.py`, `ticket.py`) imports `harness.py`, never setup. The procedure the owner's agent follows is [skills/bt-setup/SKILL.md](skills/bt-setup/SKILL.md); setup's tests stay because setup is complex.

A harness profile (`harnesses/<name>.md`) holds what Baton needs to run in one tool and nothing else: launch and resume lines, headless command, model and effort, sub-agents, the permission allowlist, guard on `PATH`, signature, exit codes, logs, project config. Tag each fact `[v: <how>]` or `[?]` and let `setup smoke --harness <name>` verify it. Keep the dated history of how a fact was found in the changelog. Tool names appear only in profiles and setup; skills, `AGENTS.md` and the docs stay generic. To add a tool, follow [harnesses/README.md](harnesses/README.md).

## What's in a project after install

```
AGENTS.md, CLAUDE.md           always loaded: the owner model and "run ticket.py next"
CODING_STANDARDS.md            the reviewer's rules (project-owned; empty at install)
.github/workflows/agents-contract.yml   flags issues and PRs that break the contract
docs/agents/                   contract.md (version), labels.json, project.json, project.md
                               (project-owned), skills.json, templates/*.md
bt-* skills                    one master copy, installed into each tool's skills folder
tools/agents/                  ticket.py + ticketlib/, setup/, harness.py, job.py, relay.py,
                               watch.py, mirror.py, guard/, hooks/
.work/                         scratch (gitignored)
```

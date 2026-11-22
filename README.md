# baton

Baton is an agent contract that installs into a project. GitHub is the shared
record, so any agent in any harness can pick up where the last one stopped.
Agents work as orchestrator or implementer; you stay the architect and decide
only the big questions.

## What it does

- **One record on GitHub:** tickets, decisions, handoffs and reviews.
  `AGENTS.md` alone tells an agent the setup.
- **Engineer-like method:** diagnose first, test first, prove "done" with fresh
  evidence, and stop and ask instead of repeating a failed fix.
- **Enforced rules:** `ticket.py` makes every write follow one contract.
- **Review by a fresh reviewer,** running the code.
- **You decide what can't be undone:** one-way decisions (data, public
  interfaces, new dependencies, spending, security) and the paths you choose
  to review come to you. Agents decide what can be undone and list it under
  "Decided without you" in every report.
- **Where it stops:** at a merge to `main`. Deploying and running the software
  is yours.

## What you need

- `git`, with a GitHub remote named `origin`.
- Python 3, standard library only (tested on 3.14).
- `gh` (GitHub CLI), logged in (`gh auth status`); setup check fails without it.
- Claude Code. OpenCode is also supported, but unverified (see Known limits).

## Turn it on

1. Clone this repo anywhere.
2. Open your project in your coding CLI (Claude Code, OpenCode, or another).
3. Say:

   > Read <path-to-baton>/setup/SKILL.md and set this project up.

   `<path-to-baton>` is wherever you cloned this repo.
4. That session is the **setup session**, a throwaway: it asks a short round of
   questions, installs everything, researches and smoke-tests each harness you
   chose, and reports back. It ends with "open a fresh session as
   orchestrator: <launch line>"; its setup instructions are never loaded again.
   Run another setup session only when your harness lineup changes. In an
   existing repo it never overwrites the rules already there: it shows what
   would change and does the move as cleanup tickets, and the install lands as
   a setup PR you merge on GitHub. A brand-new repo gets it as its first
   commit. The contract applies once merged or committed.
5. Open a fresh session as orchestrator, using the launch line the setup report
   gave. Start each session with its role in its signature, `AGENT_SIGNATURE=<role>`:

   ```
   AGENT_SIGNATURE=orchestrator claude
   ```

   (or pass `--as` to `ticket.py`). Roles, not harnesses: which harness or
   model plays a role changes from project to project.
   - **Single-session mode:** one Claude Code session orchestrates and runs
     implementers and reviewers as sub-agents, each with its own signature.
   - **Two harnesses:** one session per role.

## Using it day to day

Use plain requests. The orchestrator maps each one to the right steps:

| You say | What happens |
|---|---|
| "Let's think about X" | A grill: every open question in one round, each with a recommended answer |
| "Plan it" | Spec and tickets, then a breakdown and batch proposal for you to approve |
| "Do this" / "Build it" | The work loop; you hear back when it's done or stuck |
| "X is broken" | The bug lane: root cause, then a fix with a test that reproduces it |
| "Where are we?" | Status: done, in progress, blocked, waiting on you |
| "Review it" | A review by a fresh reviewer, running the code |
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

## Keeping it up to date

A newer contract arrives as a `setup/sync-<version>` PR you merge on GitHub. A MINOR update (checks, template fixes, wording) gets one
line in the next report; a MAJOR one (roles, merging, spending, who decides what) is put to
you first. The steps are in `setup/SKILL.md`.

## Learn more

- **[DESIGN.md](DESIGN.md):** every decision and its reasoning. For people;
  agents never load it.
- **[MAINTAINING.md](MAINTAINING.md):** changing Baton itself.
- **[template/](template/):** what gets copied into each project.
- **[harnesses/](harnesses/):** one profile per harness (headless command, permission
  allowlist, guard on PATH, logs, extras). Knowledge only; the setup session reads it.
- **[loops.json](loops.json):** every loop as data (trigger doc, skills,
  commands, exits, limits), checked against `template/` by the tests.
- **[tests/](tests/):** run `python3 -m unittest discover -s tests`.

## Known limits

- **Tested on real GitHub:** see [DESIGN.md](DESIGN.md) for the runs and their
  fixes. `ticket.py --dry-run <command>` prints every write without making it.
- **OpenCode is unverified:** its session-start hook, how to put the guard on
  its PATH, and where its session logs live. Setup records what it finds in
  `project.md`.
- **The guard works through PATH, in any harness, with no hooks.** For Claude
  Code, `setup.py check --fix` writes it to `.claude/settings.local.json`; the
  session check warns and says how to fix it when the guard isn't active.
- **Owner approvals are typed text.** `--owner` and `--owner-go-ahead` record
  the owner's words as the agent typed them. On one shared account nothing can
  check that the owner said them. Owner approvals rest on trust; the guard
  keeps agents from posting them.
- **Global rule files can contradict the contract.** If one does,
  `setup.py check` warns and prints the one line to add; whether to edit it is
  the owner's call.
- **The guard and hooks catch accidents, not deliberate bypass.** On private repos
  without GitHub Pro there's no branch protection, so the workflow can only
  flag and repair after the fact.
- **Notifications** go through `notify_command`, so they need one set up
  per project.
- **Two-harness mode** runs a relay that starts the implementer's session; it
  halts and tells you when a session fails twice. How it works is in
  [MAINTAINING.md](MAINTAINING.md).

# baton

Baton is an agent contract that installs into a project. GitHub is the shared
record, so any agent in any coding tool can pick up where the last one stopped.
You stay the architect and decide only the questions that are yours.

## What it does

- **One record on GitHub:** tickets, decisions and reviews.
  `AGENTS.md` alone tells an agent the setup.
- **Engineer-like method:** diagnose first, test first, prove "done" with fresh
  evidence, and stop and ask instead of repeating a failed fix.
- **Enforced rules:** `ticket.py` makes every write follow one contract.
- **Review by a fresh reviewer,** running the code.
- **Decisions only you make:** anything that can't be undone (data, public
  interfaces, new dependencies, spending, security) and the work you choose
  to review comes to you. Agents decide what can be undone and list it under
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
   questions, installs everything, tests each coding tool you chose, and
   reports back. It ends with "open a fresh session as orchestrator: <launch
   line>" (the orchestrator is the agent that plans and reviews). Run another
   setup session only when your tools change. In an existing repo it never
   overwrites the rules already there: it shows what would change, and the
   install lands as a PR you merge on GitHub. A brand-new repo gets it as its
   first commit.
5. Open a fresh session with that launch line. It looks like this:

   ```
   AGENT_SIGNATURE=orchestrator claude
   ```

## Using it day to day

Use plain requests, or type the command (plain words still work):

| You say | What happens |
|---|---|
| "Let's think about X", or `/bt-think X` | Every open question in one round, each with a recommended answer |
| "Plan it", or `/bt-plan` | A spec and tickets, for you to approve |
| "Do this" / "Build it", or `/bt-build` | The work; you hear back when it's done or stuck |
| "X is broken", or `/bt-fix X` | Root cause first, then a fix with a test that reproduces it |
| "Where are we?", or `/bt-status` | Done, in progress, blocked, waiting on you |
| "Review it", or `/bt-review` | A review by a fresh reviewer, running the code |
| "Ship it", or `/bt-ship` | Final review, demo, then the merge to `main` after your go-ahead |
| "Look at the architecture", or `/bt-architecture` | A codebase survey, then questions on the candidate you pick |
| "I don't follow" | The last point, re-explained |

Small fixes don't each ask for a merge: they ship to `main` together, with one
go-ahead from you.

You're interrupted only to:

- approve a spec or plan;
- make your decisions;
- approve merges to `main`;
- approve anything that spends money;
- deal with a task the agents can't finish.

Everything else shows up in reports.

## Keeping it up to date

A newer contract arrives as a PR you merge on GitHub. Small updates get one
line in the next report; changes to who decides what are put to you first. The
steps are in `setup/SKILL.md`.

## Learn more

- **[DESIGN.md](DESIGN.md):** every decision and its reasoning. For people;
  agents never load it.
- **[MAINTAINING.md](MAINTAINING.md):** changing Baton itself.
- **[template/](template/):** what gets copied into each project.
- **[harnesses/](harnesses/):** one profile per coding tool. Knowledge only; the
  setup session reads it.
- **[loops.json](loops.json):** every loop as data, checked against
  `template/` by the tests.
- **[tests/](tests/):** run `python3 -m unittest discover -s tests`.

## Known limits

- **Tested on real GitHub:** see [DESIGN.md](DESIGN.md) for the runs and their
  fixes. `ticket.py --dry-run <command>` prints every write without making it.
- **OpenCode is unverified:** its session-start hook, how to put the guard on
  its PATH, and where its session logs live. Setup records what it finds in
  `project.md`.
- **The guard** (a wrapper that stops agents bypassing `ticket.py`) works
  through PATH, with no hooks. For Claude Code, `setup.py check --fix` writes it
  to `.claude/settings.local.json`; the session check warns when it isn't
  active.
- **Your approvals are typed text.** On one shared GitHub account nothing can
  check that you said them, so they rest on trust; the guard keeps agents from
  posting them.
- **Global rule files can contradict the contract.** If one does,
  `setup.py check` warns and prints the one line to add; whether to edit it is
  your call.
- **The guard catches accidents, not deliberate bypass.** On private repos
  without GitHub Pro there's no branch protection, so the workflow can only
  flag and repair after the fact.
- **Notifications** need a `notify_command` set up per project.

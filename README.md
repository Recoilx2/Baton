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

## For the orchestrator: setting up a project

The setup session's full procedure is in [setup/SKILL.md](setup/SKILL.md):
survey, ask once, install, prove every harness, then report. Read it before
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
  setup.py                     install, check, sync
  job.py                       run a long command detached, wait for it in Python (capped output)
  relay.py                     starts headless implementer sessions for the jobs `next` names
  guard/gh                     refuses raw merges, closes, approvals and status edits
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
- **When Matt updates a skill,** `setup.py check` warns that upstream changed
  (it compares `skills-lock.json` with the recorded hash). The lock file is in
  the project root, written by the skills installer; the check is skipped when
  it's absent, as it is in this master copy. Regenerate that
  `bt-` skill here from his new version, run the tests, and release it as a
  MINOR update.

## Known limits

- **Tested on real GitHub:** the `bt-` skills were merged by three agents
  working in parallel and checked by the tests (frontmatter, references, paths,
  commands), then used in a sandbox run and a blind setup run (2026-11-15). Both
  runs' findings, and a pre-deployment review's, are fixed; see [DESIGN.md](DESIGN.md).
  `ticket.py --dry-run <command>` prints every write without making it.
- **OpenCode is unverified:** its session-start hook, how to put the guard on
  its PATH, and where its session logs live. Setup records what it finds in
  `project.md`.
- **One API call is best effort:** listing the issues a landed ticket blocks.
  If it fails, `merge` prints a note to remove those edges by hand.
- **The guard works through PATH, in any harness, with no hooks.** `tools/agents/guard`
  (a `gh` shim and a `git` shim that refuses `--no-verify`) first on PATH is the primary route; for Claude Code, `setup.py check --fix` writes it
  to `.claude/settings.local.json` (empirically checked with the VS Code extension's
  binary; see DESIGN.md). Claude's PreToolUse hook is an optional second route and
  never runs under a managed-hooks-only policy. Both leave a marker in the git common
  dir, and `setup.py check` reports OK only when it sees the shim on PATH or the hook
  having run; otherwise it warns and prints how to fix it. Nothing is assumed.
- **Owner approvals are typed text.** `--owner` and `--owner-go-ahead` record
  the owner's words as the agent typed them. On one shared account nothing can
  check that the owner said them. Owner approvals rest on trust; the guard
  keeps agents from posting them.
- **How the relay works, and where it stops.** `ticket.py next --role …` names
  each role's next job; in two-harness mode `tools/agents/relay.py` starts the
  implementer's session for it. It is plain Python, not an agent: it waits for a
  job, claims a "Build #n" ticket (a refused claim is skipped), writes a prompt,
  runs the headless command from `project.json` `harness_commands`, and checks
  that the session left a signed comment or a commit. For an approved batch it
  runs one session for the whole batch ("Run the batch on spec #n"); the
  implementer's own sub-agents build the tickets. Each relay is one identity
  (`implementer#1`; its harness, model and effort come from `roles.implementer`), the orchestrator starts it after you
  approve a batch (`relay.py start --detach --as implementer#1`), and that approval is the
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
    (`setup.py smoke`; see Smoke test results in `project.md`). Whether an
    enterprise policy restricts the CLI flags is unverified until that test runs.
    The orchestrator is interactive only: nothing starts it.
  - **Long commands.** `job.py run` starts a command detached and `job.py wait`
    waits for it in Python (one line out, capped tails), so no agent polls.
- **Global rule files can contradict the contract.** If one does,
  `setup.py check` warns and prints the one line to add; whether to edit it is
  the owner's call.
- **The guard and hooks catch accidents, not deliberate bypass.** On private repos
  without GitHub Pro there's no branch protection, so the workflow can only
  flag and repair after the fact.
- **Notifications** go through `notify_command`, so they need one set up
  per project.

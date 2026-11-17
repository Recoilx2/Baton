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
- **Review by the other role,** running the code.
- **Few interruptions:** you're asked only for architect-level decisions.

## What you need

- `git`, with a GitHub remote named `origin`.
- Python 3, standard library only (tested on 3.14).
- `gh` (GitHub CLI), logged in (`gh auth status`); setup check fails without it.
- Claude Code. OpenCode is also supported, but unverified (see Known limits).

## Turn it on

1. Clone this repo anywhere.
2. Open your project in Claude Code.
3. Say:

   > Read <path-to-baton>/README.md and set this project up.

   `<path-to-baton>` is wherever you cloned this repo.
4. That session is the **setup session**, a throwaway: it asks a short round of
   questions, installs everything, smoke-tests each harness you chose, looks up
   what it needs, and reports back. It ends with "open a fresh session as
   orchestrator: <launch line>"; its setup instructions are never loaded again.
   Run another setup session only when your harness lineup changes. In an
   existing repo it never overwrites the rules already there: it shows you what would change and does the move as cleanup tickets.
   In an existing repo the install lands as a setup PR you merge on GitHub;
   the contract applies once it's merged. A brand-new repo gets it as its
   first commit.
5. Open a fresh session as orchestrator, using the launch line the setup report
   gave. Start each session with its role in its signature,
   `<role> · <harness> · <model>`:

   ```
   AGENT_SIGNATURE="orchestrator · Claude Code · Opus 5.5" claude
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

## Keeping it up to date

A newer contract arrives as a `setup/sync-<version>` PR you merge on GitHub. A MINOR update (checks, template fixes, wording) gets one
line in the next report; a MAJOR one (roles, merging, spending, who decides what) is put to
you first. The steps are in step 7 of "For the orchestrator" below.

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

This is the setup session: a throwaway session of its own. It asks, installs,
smoke-tests and reports, then ends; the owner opens a fresh session as
orchestrator. Run these from the project's root. Report to the owner with the
setup report format (`template/docs/agents/templates/report.md`).

1. **Survey the machine, then ask the owner, in one round.** First run
   `python3 <path-to-baton>/template/tools/agents/setup.py survey`: read-only,
   one line per item (OK, MISSING or WARN, with an install hint for the
   platform's package manager): Python, git, gh and its login, libc, the
   harnesses, and what each extra needs (for Playwright on musl, the system
   chromium and the `--executable-path` to use). It never installs anything.
   Shape the questions by what it found, and offer to install anything missing;
   installs are machine-wide, so ask before running one. The round covers:
   - the project's verify command (how to prove the code works);
   - how they want to be notified (a command, or none); step 5 records it;
   - one session with sub-agents, or a separate implementer harness? If
     separate, which one (OpenCode, Codex, Mistral Vibe, ...)? The answer
     drives the Harness locations in `project.md` and `harness_commands` in
     `project.json`;
   - which optional extras they want, if any (RTK, Serena, Context7, DeepWiki,
     Playwright), from the list in `harnesses/<harness>.md`, for which roles.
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
   - how `tools/agents/guard` is put first on each harness's PATH (the
     harness-agnostic protection; needs no hooks). For Claude Code, install
     and `setup.py check --fix` already set `env.PATH` in the gitignored
     `.claude/settings.local.json`, which the CLI and the VS Code extension
     both read; or launch the CLI as `PATH="$PWD/tools/agents/guard:$PATH"
     claude`;
   - how each harness sets `AGENT_SIGNATURE` (`<role> · <harness> · <model>`).
     It's per session and per sub-agent, set at launch or passed as `--as`,
     not a fixed project setting. `<model>` is a short display name ("Opus
     5.5", "Sonnet 5.5"). Shell state doesn't persist between tool calls, so
     sub-agents export it in every shell command.

   Put one `- <Harness>: …` line per harness under Harness locations
   (`- OpenCode: not used` if so); setup check's OpenCode warnings clear once
   it's there.

   Read `harnesses/<harness>.md` in the master copy for each harness in use:
   its headless command, permission allowlist, guard-on-PATH recipe, logs and
   extras. A harness with no profile: research it, smoke-test it, and write
   `harnesses/<name>.md` back to the master copy (`harnesses/README.md`).
   Record the headless command as `harness_commands[<Harness>]` in
   `docs/agents/project.json` (a list or string with `{prompt}` or
   `{prompt_file}`; narrow allowlist, never blanket auto-approve). Then
   smoke-test it:

   ```
   python3 tools/agents/setup.py smoke --harness "<Harness>"
   ```

   This launches the harness headless with a trivial job and checks, from
   inside its shell, that `gh` resolves to the guard, a `gh` read reaches the
   repo, a guarded write is refused, `AGENT_SIGNATURE` is set, the allowlist
   allows `ticket.py` and refuses something outside it, what the exit codes
   mean and where the logs go. It records the result as verified in
   `project.md`. Fix and re-run until it passes.

   Enable each extra the owner chose, in project-scope config only (Claude Code
   `.mcp.json`; OpenCode `opencode.json` or `.opencode/`), with
   `python3 tools/agents/setup.py extras enable <Extra> [--roles a,b]`, which
   lists it and its session-start lines under Extras in `project.md`. Never
   install an extra globally (for example `rtk init -g`) without the owner's
   explicit OK, and say so in the setup report. The smoke test checks every
   enabled extra again, even if it was already installed. The Context7 key
   stays outside the repo (a user-level environment variable; setup only
   checks that it is set, never its value). The method never depends on an
   extra.

   Record the owner's notification answer (step 1) as `notify_command` in
   `docs/agents/project.json` (for example `curl -d {message}
   ntfy.sh/<topic>`). Empty means no notifications.

   For Claude Code, the template's `.claude/settings.json` also adds a
   session-start hook and a PreToolUse hook; both are optional extras, since
   an enterprise managed-hooks-only policy never runs project hooks. For
   OpenCode, look the locations up; they're unverified.
6. **Commit the installed files:**
   - Brand-new repo (no `main` yet): commit them as the first commit on `main`
     and push (the pre-push hook allows creating `main`).
   - Existing repo: commit on a branch `setup/baton` and open a PR. The owner
     merges that one PR on GitHub themselves; the contract applies only once
     it's merged. Write its body from
     `docs/agents/templates/setup-pr.md`.

   Then write the setup report, and end the session with its last line, "open a
   fresh session as orchestrator: <launch line>". Don't carry on as
   orchestrator here.
7. **Syncing a newer contract** lands the same way: commit on
   `setup/sync-<version>`, open a PR from the sync block of the setup-PR template, and the
   owner merges it on GitHub (audit exempts `setup/*`). Then merge `main` into
   every open `spec/*` and `batch/*` branch, so worktrees cut from them read
   the new rules; worktrees cut before a sync keep the old rules until their
   branch merges the base in.
8. **Every session after that:** the first step is `python3 tools/agents/setup.py
   check --quick` (`AGENTS.md` and `bt-work` say so; the Claude hook also runs
   it where hooks work), and `docs/agents/orchestrator.md` takes over.

`CODING_STANDARDS.md` is empty at install, so the Standards review can give
only advisory smells until the owner adds rules or accepts the smell baseline;
the setup report asks.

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
  issue-tracker.md, triage-labels.md, domain.md   the config Matt's skills read
  skills.json                  our skills, Matt's still used as-is, superseded and excluded ones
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

## Known limits (as of 2026-11-15)

- **Tested on real GitHub:** the `bt-` skills were merged by three agents
  working in parallel and checked by the tests (frontmatter, references, paths,
  commands), then used in a sandbox run and a blind setup run (2026-11-15). Both
  runs' findings are fixed in contract 3.1 and 4.0; see [DESIGN.md](DESIGN.md).
  `ticket.py --dry-run <command>` prints every write without making it.
  `ticket.py --dry-run <command>` prints every write without making it.
- **OpenCode is unverified:** its session-start hook, how to put the guard on
  its PATH, and where its session logs live. Setup records what it finds in
  `project.md`.
- **One API call is best effort:** listing the issues a landed ticket blocks.
  If it fails, `merge` prints a note to remove those edges by hand.
- **The guard works through PATH, in any harness, with no hooks.** `tools/agents/guard`
  first on PATH is the primary route; for Claude Code, `setup.py check --fix` writes it
  to `.claude/settings.local.json` (empirically checked with the VS Code extension's
  binary; see DESIGN.md). Claude's PreToolUse hook is an optional second route and
  never runs under a managed-hooks-only policy. Both leave a marker in the git common
  dir, and `setup.py check` reports OK only when it sees the shim on PATH or the hook
  having run; otherwise it warns and prints how to fix it. Nothing is assumed.
- **Owner approvals are typed text.** `--owner` and `--owner-go-ahead` record
  the owner's words as the agent typed them. On one shared account nothing can
  check that the owner said them.
- **How the relay works, and where it stops.** `ticket.py next --role …` names
  each role's next job; in two-harness mode `tools/agents/relay.py` starts the
  implementer's session for it. It is plain Python, not an agent: it waits for a
  job, claims a "Build #n" ticket (a refused claim is skipped), writes a prompt,
  runs the headless command from `project.json` `harness_commands`, and checks
  that the session left a signed comment or a commit. For an approved batch it
  runs one session for the whole batch ("Run the batch on spec #n"); the
  implementer's own sub-agents build the tickets. Each relay is one identity
  (`implementer#1 · <Harness> · <Model>`), the orchestrator starts it after you
  approve a batch (`relay.py start --detach`), and that approval is the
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

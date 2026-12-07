# baton

Baton is an agent contract that installs into a project. GitHub is the shared
record (tickets, decisions, reviews), so any agent in any coding tool can pick
up where the last one stopped. You stay the architect and decide only the
questions that are yours.

## Install

**Before you start (yours to set up).** Baton needs:

- `git` installed, with `user.name` and `user.email` set.
- A GitHub repo for the project with Issues turned on, cloned locally, with
  `origin` pointing at it.
- `gh` installed and logged in (`gh auth status`) as an account with write
  access to that repo. Its token must read and write issues, pull requests and
  contents, and when git pushes over HTTPS with gh's token (`gh auth setup-git`)
  it needs the `workflow` scope, because install ships a workflow file. A
  default `gh auth login` token has the scopes `gist`, `read:org` and `repo`,
  so add it: `gh auth refresh -s workflow` (`gh auth status` lists the scopes).
  Pushes over SSH don't need it; with another credential helper, that token
  needs the same workflow permission.
- `git push` to `origin` works from this machine.
- Python 3 (standard library only), runnable as `python3`. Setup installs it if
  it's missing, after asking.
- If your copy of Baton is a private repo, `gh` (or `GITHUB_TOKEN`) can read it.

Creating the repo, signing in and choosing GitHub settings are your job;
`setup.py check` verifies the `gh` login, the `origin` remote, write permission,
Issues, label creation and `git push --dry-run`; it doesn't check `user.name`,
`user.email` or the `workflow` scope.

**Route A: as a skill** (needs Node, for `npx`). Get the skill once, then run it in each project.

```
npx skills add Recoilx2/baton --skill bt-setup -g
```

This installs only `bt-setup`, to `~/.agents/skills/bt-setup` (Codex, OpenCode,
Gemini CLI), with a link in `~/.claude/skills/bt-setup` (Claude Code). Then,
in your project:

- **Claude Code:** `/bt-setup`
- **Codex:** `$bt-setup`
- **OpenCode, Gemini CLI:** they pick skills when the model chooses, so say
  "set this project up with bt-setup".

The skill clones Baton to `~/.cache/baton` (set `BATON_HOME` to move it,
`BATON_REPO` to use a fork) and keeps it current.

**Route B: any tool, no skills.** Clone Baton anywhere, open your project in
your coding tool and say:

> Read <path-to-baton>/skills/bt-setup/SKILL.md and set this project up.

Both routes run the same procedure.

## What setup does

The agent in that session is the **setup session**, a throwaway. It surveys
your machine, then sends one proposal, each line with its reason: the verify
command, notifications, one session or two, which tool, model and effort for
each role, and optional extras. You confirm or change it in one reply. It
installs the contract, proves every coding tool you chose, and closes with what
you have now, what it couldn't do and what it needs from you.

You are left with `AGENTS.md`, `docs/agents/` (the contract version, project
settings), the `bt-` skills, a contract check on GitHub, and a report ending
with a launch line. The report ends with "open a fresh session as
orchestrator: <launch line>"; the orchestrator is the agent you talk to from
then on, for example `AGENT_SIGNATURE=orchestrator claude`. In an existing repo
nothing already there is overwritten: it shows what would change and the install
arrives as a PR you merge. A brand-new repo gets it as its first commit.

## The loop

```
idea → /bt-think → /bt-plan → you approve the spec → /bt-build → review → /bt-ship → you say go → done
```

You talk to the orchestrator. It plans and reviews; implementers (sub-agents or
a second tool) build. You can type the command or say the same thing in plain
words.

**1. Think.** `/bt-think <idea>`
- Agents: ask every open question in one round, numbered, each with a
  recommended answer; research or prototype when facts are missing.
- You: answer, or say "yes" to take the recommendations.

**2. Plan.** `/bt-plan`
- Agents: write a spec for you to approve, then tickets. A fresh reviewer checks
  the breakdown, and you are told, not asked, how it was split. They run it as
  a batch: tickets onto one branch, nothing needs you until the end.
- You decide: approve the spec. Nothing is built before that; you can still
  say stop afterwards.

**3. Build.** `/bt-build [ticket]`
- Agents: the implementer claims a ticket, works in its own worktree, writes
  tests first, runs verify and opens a PR with the proof. A small change with
  no spec goes through `/bt-build <change>` as a quick ticket.
- You: nothing; you hear back when it is done or stuck. In a batch you can
  leave until the final report.

**4. Review.** `/bt-review <pr>` (agents also do this on their own)
- Agents: a fresh reviewer, who didn't write the code, reads the diff and
  runs the product code. Cited findings go back to the implementer; a clean
  review merges the PR into the spec's branch. In a batch, implementers merge
  their own PRs after verify, and one fresh review covers the whole batch
  diff at the end.
- You decide: only changes to dependency manifests or paths you listed as
  yours to review.

**5. Ship.** `/bt-ship`
- Agents: bring `main` in, run a final review over the whole branch, demo
  the real product, open the PR to `main` stating whether it can be undone, and
  wait.
- You decide: say go. Then the agents merge it. A spec with nothing left open
  closes on its own; otherwise they name what is still open.

**Bugs.** `/bt-fix <issue or description>`
- Agents: reproduce, find the root cause first, write the failing test, fix,
  review and merge as above. They tell you why it broke and why the fix works.
- You: describe it. Three failed fixes start the failure ladder (fresh
  diagnosis, a harder role). You hear only if it ends in a stuck handoff.

**Anytime.** `/bt-status` for where things stand; "I don't follow" for the last
point re-explained.

**Restarts.** Start a fresh session whenever you like: use the launch line from
setup, then `/bt-resume`. Nothing is lost: the orchestrator posts a checkpoint
Report every N jobs (`checkpoint_after_jobs`, default 8) and GitHub holds the
rest.

Small fixes don't each ask for a merge: they ship to `main` together, on one
go-ahead.

| Command | Use it when |
|---|---|
| `/bt-think <topic>` | You have an idea and open questions |
| `/bt-plan` | The idea is settled; you want a spec and tickets |
| `/bt-build [ticket or change]` | A ticket is ready, or the change is small |
| `/bt-fix <issue or description>` | Something is broken |
| `/bt-review <pr>` | You want a PR reviewed by a fresh reviewer |
| `/bt-ship` | The work is ready to go to `main` |
| `/bt-status` | You want done, in progress, blocked and waiting on you |
| `/bt-resume` | You started a fresh session and want it to pick up where the last one left off |
| `/bt-architecture` | The code is getting hard to change; you want a survey |

## What only you decide

- Approving a spec. The breakdown and the batch are the agents' call.
- Anything that can't be undone: data, public interfaces, new dependencies,
  security.
- Anything that spends money (a paid run).
- The merge to `main`: nothing reaches it without your go-ahead.
- A task the agents can't finish.

Agents decide what can be undone and list it under "Decided without you" in
every report. Baton stops at the merge: deploying and running the software is
yours.

## Keeping it current

Run `/bt-setup` again, or `npx skills update -g` first and then `/bt-setup`
(Route B: `git pull` your clone first, then say the same sentence again; the
skill notes it if the clone is behind). It refreshes Baton's copy, then syncs
your project; to change tools, models or roles, say so and it asks again. The update is a pull request the agents review and merge. A
change to who decides what (a MAJOR contract update) asks you first.

## Removing Baton

Run `python3 tools/agents/setup.py uninstall` in the project's main checkout
(in a linked worktree it tells you to use the main checkout on a branch, because
git config such as `core.hooksPath` is shared with it). It removes what install
put there and keeps your files (`project.json`, `project.md`,
`CODING_STANDARDS.md`, anything git tracks under `.work/`, a `.work/` you had
before Baton, and any Baton file you changed); in
`.claude/settings.local.json` it takes out only the PATH entry it added, leaving
the rest as indented JSON: a tracked file stays, and an untracked one goes only
if nothing else is left in it. It prints what it removed, what it kept and why, and
one fixed sentence about what's left on GitHub (issues, labels from
`docs/agents/labels.json`, the Small fixes spec and its branch), which it never
touches. Read its **WARNING** first: files Baton's `.gitignore` lines had been
hiding (a `.env`, say) become visible to git, and you must not commit secrets.
It commits nothing: commit the result on a branch and open a PR.

## Learn more

- [DESIGN.md](DESIGN.md): every decision and its reasoning. For people;
  agents never load it.
- [MAINTAINING.md](MAINTAINING.md): changing Baton itself.
- [template/](template/): what gets copied into each project.
- [skills/bt-setup/SKILL.md](skills/bt-setup/SKILL.md): the setup procedure.
- [harnesses/](harnesses/): one profile per coding tool.
- Tests: `python3 -m unittest discover -s tests`.

## Known limits

- **Tested on real GitHub:** see [DESIGN.md](DESIGN.md). `ticket.py --dry-run
  <command>` prints every write without making it.
- **Verified tools:** Claude Code and OpenCode (smoke test and every lane
  piloted). For any other tool, setup reads its docs and proves it with the
  same smoke test before using it; what it finds goes in `project.md`.
- **The guard** (a wrapper that stops agents bypassing `ticket.py`) works
  through PATH, with no hooks. For Claude Code, `setup.py check --fix` writes
  it to `.claude/settings.local.json`; the session check warns when it isn't
  active.
- **Your approvals are typed text.** On one shared GitHub account nothing can
  check that you said them, so they rest on trust.
- **Global rule files can contradict the contract.** If one does,
  `setup.py check` warns and prints the line to add; editing it is your call.
- **The guard catches accidents, not deliberate bypass.** Private repos
  without GitHub Pro have no branch protection.
- **Notifications** need a `notify_command` set up per project.

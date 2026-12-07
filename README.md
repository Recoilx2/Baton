# baton

Baton lets coding agents plan, build, review and ship your project through
GitHub, the same way every time. You decide what gets built and why; the agents
do the rest, and they can keep going while you're away.

## What it is

Baton combines three things into one small install:

- **Lean skills** in the style of [Matt Pocock's skills](https://github.com/mattpocock/skills):
  a few short commands, each a few hundred words, that a frontier model can
  follow without a rulebook.
- **Engineering discipline** from [Superpowers](https://github.com/obra/superpowers):
  tests first, proof before "done", systematic debugging, and a fresh reviewer
  who didn't write the code.
- **GitHub as the one shared record.** Tickets, decisions, reviews and handoffs
  live in GitHub issues and PRs, and agents write them only through one script,
  `ticket.py`. It refuses wrong moves (claiming a blocked ticket, merging without
  a review, shipping without your go-ahead) and tells the agent what to do instead.

The last part is the point. When every agent writes to GitHub the same way, any
session in any coding tool (Claude Code, Codex, OpenCode and others) can pick up
where the last one stopped, and nothing ends up half-written or out of place.
You can run it in one session with sub-agents, or with two tools handing work
back and forth.

## Quick start

1. Check the [requirements](#before-you-start) below (git, a GitHub repo, `gh`, Python 3).
2. In your project folder, add the setup skill and run it:
   ```
   npx skills add Recoilx2/baton --skill bt-setup
   ```
   Then `/bt-setup` in Claude Code (`$bt-setup` in Codex; in other tools say
   "set this project up with bt-setup").
3. Answer setup's one proposal, merge the setup PR it opens, then start a new
   session and run `/bt-think <your idea>`.

From there it's a few commands: think, plan, approve the spec, build, ship.
See [The loop](#the-loop).

## Install

### Before you start

These are yours to set up. Baton needs:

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
- Python 3.9 or newer (standard library only), runnable as `python3`.
- If your copy of Baton is a private repo, `gh` (or `GITHUB_TOKEN`) can read it.

Creating the repo, signing in and choosing GitHub settings are your job.
`python3 tools/agents/setup check` verifies the `gh` login, the `origin` remote,
write permission, Issues, label creation and `git push --dry-run`; it doesn't
check `user.name`, `user.email` or the `workflow` scope.

### Route A: as a skill (needs Node, for `npx`)

Run this in your project folder:

```
npx skills add Recoilx2/baton --skill bt-setup
```

This installs only `bt-setup`, into this project's skills folders
(`.agents/skills/` for Codex, OpenCode and Gemini CLI; `.claude/skills/` for
Claude Code). To have it in every project instead, add `-g` to install it for
your user; that's your choice, not the default. Then, in your project:

- **Claude Code:** `/bt-setup`
- **Codex:** `$bt-setup`
- **OpenCode, Gemini CLI:** they pick skills when the model chooses, so say
  "set this project up with bt-setup".

The skill clones Baton to `~/.cache/baton` (set `BATON_HOME` to move it,
`BATON_REPO` to use a fork) and keeps it current.

### Route B: any tool, no skills

Clone Baton anywhere, open your project in your coding tool and say:

> Read <path-to-baton>/skills/bt-setup/SKILL.md and set this project up.

Both routes run the same procedure.

## What setup does

Setup runs once per project, from a throwaway session. It surveys your machine,
sends one proposal with a reason on each line (the verify command,
notifications, one session or two, which tool, model and effort for each role),
and you confirm or change it in one reply. It installs Baton, proves every tool
you chose, and closes with what you have now, what it couldn't do and what it
needs from you.

You are left with `AGENTS.md`, `docs/agents/` (the contract version and project
settings), the `bt-` skills, `tools/agents/`, a contract check on GitHub, and a
last line: start a new session and run `/bt-think`. In an existing repo nothing
already there is overwritten: the install arrives as a PR you merge. A new repo
gets it as its first commit.

Setup is a program you run as `python3 tools/agents/setup <command>` (`survey`,
`install`, `check`, `smoke`, `sync`, `uninstall` and a few more). Its commands,
what `check` verifies and how sync and uninstall behave are in
[template/tools/agents/setup/README.md](template/tools/agents/setup/README.md).

## The loop

```
idea → /bt-think → /bt-plan → you approve the spec → /bt-build → review → /bt-ship → you say go → done
```

You talk to the orchestrator, which plans and reviews; implementers (sub-agents
or a second tool) build. Type a command or say the same thing in plain words.
Every session, the agents start from one command, `ticket.py next`, which names
the next job and the skill for it.

**1. Think.** `/bt-think <idea>`: agents ask every open question in one round,
numbered, each with a recommended answer, and research or prototype when facts
are missing. You answer, or say "yes" to take the recommendations.

**2. Plan.** `/bt-plan`: agents write a spec for you to approve, then split it
into small tickets. A fresh reviewer checks the split, and you are told, not
asked, how it was cut. They run it as a batch with nothing needing you until the
end. You decide one thing: approve the spec. Nothing is built before that.

**3. Build.** `/bt-build [ticket]`: an implementer claims a ticket, works in its
own worktree, writes tests first, runs verify and opens a PR with the proof. A
small change with no spec is a quick ticket. You hear back when it's done or stuck.

**4. Review.** `/bt-review <pr>` (agents do this on their own too): a fresh
reviewer who didn't write the code reads the diff and runs it. Cited findings
go back to the implementer; a clean review merges. You decide only for changes
to dependency manifests or paths you listed as yours.

**5. Ship.** `/bt-ship`: agents bring `main` in, run a final review over the
whole branch, demo the real product, open the PR to `main` saying whether it
can be undone, and ask "Ship it?". You say go; they merge. A spec with nothing
left open closes on its own.

**Bugs.** `/bt-fix <issue or description>`: reproduce, find the root cause, write
the failing test, fix, review, merge. They tell you why it broke. Repeated failed
fixes go to a fresh diagnosis; you hear only if it ends stuck.

**Anytime.** `/bt-status` for where things stand, `/bt-architecture` for a
survey when the code is getting hard to change, and "I don't follow" for the
last point re-explained. **Restarts:** start a fresh session whenever you like,
run the launch line setup gave you, then `/bt-resume`. GitHub holds the rest.

| Command | Use it when |
|---|---|
| `/bt-think <topic>` | You have an idea and open questions |
| `/bt-plan` | The idea is settled; you want a spec and tickets |
| `/bt-build [ticket or change]` | A ticket is ready, or the change is small |
| `/bt-fix <issue or description>` | Something is broken |
| `/bt-review <pr>` | You want a PR reviewed by a fresh reviewer |
| `/bt-ship` | The work is ready to go to `main` |
| `/bt-status` | You want done, in progress, blocked and waiting on you |
| `/bt-resume` | A fresh session should pick up where the last one left off |
| `/bt-architecture` | The code is getting hard to change; you want a survey |

## What only you decide

- Approving a spec. The breakdown and the batch are the agents' call.
- Anything that can't be undone: data, public interfaces, new dependencies, security.
- Anything that spends money (a paid run).
- The merge to `main`: nothing reaches it without your go-ahead.
- A task the agents can't finish.

Agents decide what can be undone and list it under "Decided without you" in
every report. Baton stops at the merge: deploying and running the software is yours.

## Keeping it current

Run `/bt-setup` again, or `npx skills update` in the project first (add `-g`
if you installed it for your user) and then `/bt-setup` (Route B: `git pull`
your clone first). It refreshes Baton's copy, then syncs
your project as a PR the agents review and merge. A change to who decides what
(a MAJOR contract update) asks you first. To change tools, models or roles, say so.

## Removing Baton

Run `python3 tools/agents/setup uninstall` in the project's main checkout. It
commits nothing: commit the result on a branch and open a PR. What it removes,
keeps and leaves on GitHub is in the
[setup README](template/tools/agents/setup/README.md).

## Learn more

- [DESIGN.md](DESIGN.md): the design and why. [CHANGELOG.md](CHANGELOG.md): every decision, dated.
- [MAINTAINING.md](MAINTAINING.md): changing Baton itself.
- [template/](template/): what gets copied into each project.
- [skills/bt-setup/SKILL.md](skills/bt-setup/SKILL.md): the setup procedure.
- [harnesses/](harnesses/): one profile per coding tool.
- Tests: `python3 -m unittest discover -s tests`.

## Known limits

- `ticket.py --dry-run <command>` prints every write without making it.
- **Tools:** the profiles in [harnesses/](harnesses/) say which are verified. For
  any other, setup reads its docs and proves it with a smoke test before use.
- **The guard** (a wrapper that stops agents bypassing `ticket.py`) works through
  `PATH`, with no hooks. `python3 tools/agents/setup check --fix` puts it first
  where it can, and the session check warns when it isn't active. It catches
  accidents, not deliberate bypass, and private repos without GitHub Pro have no
  branch protection.
- **Your approvals are typed text.** On one shared GitHub account nothing can
  check that you said them, so they rest on trust.
- **Global rule files can contradict the contract.** If one does, `check` warns
  and prints the line to add; editing it is your call.
- **Notifications** need a `notify_command` set per project.

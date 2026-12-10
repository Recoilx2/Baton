<div align="center">

# Baton

[![HOL Guard](https://img.shields.io/endpoint?url=https%3A%2F%2Fhol.org%2Fapi%2Fregistry%2Fbadges%2Fplugin%3Fslug%3Drecoilx2%252Fbaton%26metric%3Drelease)](https://hol.org/registry/plugins/recoilx2%2Fbaton?utm_source=hol_marketplace&utm_medium=plugins_badge&utm_campaign=plugins&utm_content=recoilx2%2Fbaton&ref=plugin-author-5064e14f)

**Plan, build, review and ship a project with coding agents, through GitHub.**

![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)
![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)
![License: MIT](https://img.shields.io/badge/license-MIT-yellow)

</div>

You decide what gets built and why. Baton's agents turn an idea into an approved spec, cut it into small tickets, implement each one test-first, review it with a fresh reviewer and ship it. Every ticket, decision, review and report lives in GitHub issues and pull requests, so a new session — or a different coding tool — picks the work up exactly where the last one stopped.

Works with Claude Code, Codex, OpenCode and other coding tools.

**With thanks:** Baton is mostly [Matt Pocock's skills](https://github.com/mattpocock/skills), mixed with methodology from Anthropic's guidance on writing for agents and [Superpowers](https://github.com/obra/superpowers). Their work is the foundation; what Baton adds is GitHub as the one shared record, held to by `ticket.py`.

## Why Baton

What you get:

- **Any session can continue the work.** Tickets, specs, decisions, reviews and handoffs are GitHub issues and PRs, not chat history. Run it in one session with sub-agents, or with two tools handing work back and forth.
- **The rules are enforced, not suggested.** `ticket.py` refuses moves the contract forbids — claiming a blocked ticket, merging without a review, shipping without your go-ahead — and says what to do instead.
- **It keeps going while you're away.** Once you approve a spec, the batch builds ticket by ticket with nothing needing you until it is ready to ship.
- **You are asked only what is yours.** The spec, the merge to `main`, and anything one-way or that costs money.

## The loop

```mermaid
flowchart LR
    idea([idea]) --> think["/bt-think"]
    think --> plan["/bt-plan"]
    plan --> approve{"you approve the spec"}
    approve --> build["/bt-build"]
    build --> review["review"]
    review --> ship["/bt-ship"]
    ship --> go{"you say go"}
    go --> done([done])
```

An orchestrator plans and reviews, implementers build, and a fresh sub-agent reviews. Which tool fills which role is project data, so one session with sub-agents or two tools handing off both work. Every session starts from one command, `ticket.py next`, which names the next job and the skill for it.

- **Think.** `/bt-think <idea>`: agents ask every open question in one numbered round, each with a recommended answer, and research or prototype when facts are missing. You answer, or say "yes" to take the recommendations.
- **Plan.** `/bt-plan`: agents write a spec for you to approve, then split it into thin tickets. A fresh reviewer checks the split and you are told, not asked, how it was cut. You decide one thing: approve the spec.
- **Build.** `/bt-build [ticket]`: an implementer claims a ticket, works in its own worktree, writes tests first, runs verify and opens a PR with the proof. A small change with no spec is a quick ticket.
- **Review.** `/bt-review <pr>` (agents also do this on their own): a fresh reviewer who didn't write the code reads the diff and runs it. Cited findings go back to the implementer; a clean review merges. You decide only for dependency changes or paths you listed as yours.
- **Ship.** `/bt-ship`: agents bring `main` in, run a final review over the whole branch, demo the real product, open the PR to `main` saying whether it can be undone, and ask "Ship it?". You say go; they merge.
- **Fix.** `/bt-fix <issue or description>`: reproduce, find the root cause, write the failing test, fix, review, merge. They tell you why it broke.

Restarts are free: start a fresh session whenever you like, run the launch line setup gave you, then `/bt-resume`. GitHub holds the rest.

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

## Quick start

**1. Have the basics ready.** `git` (with `user.name` and `user.email` set), a GitHub repo for your project with Issues turned on, cloned locally with `origin` pointing at it, `gh` logged in with write access (`gh auth status`), Python 3.9+ runnable as `python3`, and Node if you install the skill with `npx`. If you push over HTTPS with gh's token, add the workflow scope: `gh auth refresh -s workflow`.

**2. Install the setup skill** in your project folder:

```bash
npx skills add Recoilx2/Baton --skill bt-setup
```

**3. Run setup.** `/bt-setup` in Claude Code, `$bt-setup` in Codex, or in other tools ask it to run the bt-setup skill. Setup surveys your machine, sends one proposal with a reason on each line, proves every tool you chose and opens a PR.

**4. Merge the PR**, start a new session, and run:

```bash
/bt-think <your idea>
```

> [!TIP]
> No skills support? Clone this repo and tell your tool: "Read `<path-to-baton>`/skills/bt-setup/SKILL.md and set this project up."

Setup can also run directly as `python3 tools/agents/setup <command>` (`survey`, `install`, `check`, `smoke`, `sync`, `uninstall` and more). `check` verifies the `gh` login, the remote, write permission, Issues, labels and a dry-run push; its commands and checks are in [template/tools/agents/setup/README.md](template/tools/agents/setup/README.md).

## What only you decide

- Approving a spec. The breakdown and the batch are the agents' call.
- Anything that can't be undone: data, public interfaces, new dependencies, security.
- Anything that spends money (a paid run).
- The merge to `main`: nothing reaches it without your go-ahead.
- A task the agents can't finish.

Agents decide what can be undone and list it under "Decided without you" in every report. Baton stops at the merge: deploying and running the software is yours.

## Day to day

| I want to... | Do this |
|---|---|
| Update Baton, or change tools, models or roles | Run `/bt-setup` again (`npx skills update` first if you installed via npx) |
| Remove Baton | `python3 tools/agents/setup uninstall` in the main checkout, then commit on a branch |
| Check the project | `python3 tools/agents/setup check` |
| Run the tests | `python3 -m unittest discover -s tests` |

## Learn more

- [DESIGN.md](DESIGN.md): the design and why. [CHANGELOG.md](CHANGELOG.md): every decision, dated.
- [MAINTAINING.md](MAINTAINING.md): changing Baton itself.
- [template/](template/): what gets copied into each project.
- [harnesses/](harnesses/): how Baton runs in each coding tool.
- [skills/bt-setup/SKILL.md](skills/bt-setup/SKILL.md): the setup procedure.

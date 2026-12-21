# Baton design

Status: current as of 8.0. This is the design and the reasons for it, for people. Agents never load it. What gets installed into a project is in `template/`; how to change it is in [MAINTAINING.md](MAINTAINING.md); every past decision, dated, is in [CHANGELOG.md](CHANGELOG.md).

## Goal

Baton is three things that were good on their own, put together so they stay good:

1. **Matt Pocock's skills.** Small, self-contained instructions for a capable model: grill the idea, write a spec, cut it into thin tickets, build, review. Baton forks them under his MIT licence (the licence ships in `template/skills/`) and keeps each "derived from" credit in the skill's header. They are ours to change; they are no longer regenerated from upstream.
2. **Superpowers' discipline.** Test first, and watch the test fail for the right reason. No "done" without evidence you ran just now. Diagnose before you fix, and stop instead of repeating a failed fix. A fresh reviewer who didn't write the code. These rules live in `bt-tdd`, `bt-diagnosing-bugs`, `bt-code-review` and `bt-implement`.
3. **Anthropic's guidance on writing for models.** Say the goal and the reason, not a stack of commands. Give examples. Write for a smart reader with no memory of this project. `bt-writing-for-agents` is the maintainer's style guide, and the skills follow it.

On top of those sits one rule: **GitHub is the only source of truth, and `ticket.py` keeps it honest.** Tickets, specs, decisions, reviews and reports all live in GitHub issues and pull requests, so any agent in any coding tool can pick up where the last one stopped, and the owner never has to read any of it. Agents write to GitHub only through `ticket.py`, which refuses what the contract forbids and prints what to do next.

Until 8.0 Baton had grown a rules layer of about 14,000 words between every owner command and the skill that did the job; an orchestrator read about 5,500 words before it began. 8.0 removed it. A skill is now the whole instruction, and anything that must happen is code.

## The owner model

The owner is a capable engineer who sits above the architect. They decide what gets built and why, in a conversation and a spec. They don't read tickets, branches or review threads, and they've never seen inside Baton. The orchestrator is the head programmer: it runs everything else and reports to the owner like a programmer reporting to a product manager.

The owner decides only:

- **The spec.** Approving it is the go-ahead for the breakdown and the whole batch. They are never asked to approve a breakdown or a batch proposal; they can't judge a split they can't see into, and asking would stop an unattended run at its start.
- **Shipping to `main`.** Always asked plainly: "X is ready. Here's what it does and how it was proved. Ship it?"
- **Anything that spends money,** such as a paid run.
- **One-way choices:** data, public interfaces, new dependencies, security.
- **Stuck work,** and reverts.

Everything else the agents decide, and they tell the owner afterwards, never once per ticket. Told, not asked: "I've split this into 7 pieces: ... Starting now; nothing needs you until it's ready to ship." Two-way decisions an agent makes itself are listed in the end report under "Decided without you", so the owner can veto any of them.

Talking to the owner follows from the same idea: the orchestrator reports like a colleague coming back to the engineer who handed them the job and has been on other things since. It works quietly, because the owner reads only the message a turn ends with; anything printed mid-turn scrolls away under tool output. That message stands alone: where the work sits in the bigger goal, what changed and when, what went wrong and what was decided without them, what comes next with a recommendation, and then either what needs them (numbered, each with a recommendation a bare "yes" accepts) or the exact thing to type and whether it goes in this session or a new one, since some tools show no history or context size. Tickets are the agents' shared language and record, so their numbers appear only in brackets. `ticket.py card` works out the facts from the board (counts, what waits on the owner, the clock, the next step) and the orchestrator writes from them: the code keeps them exact, the model makes them mean something. Every number comes from a command just run, or is written "unmeasured". The rule is an analogy, never sample wording, because models copy examples; `AGENTS.md` carries it because it is the only file loaded in every session.

Approvals are typed text. On one shared GitHub account nothing can prove the owner said it, so the record rests on trust.

## The loop

Every session, in either role, begins and continues with one command: `python3 tools/agents/ticket.py next --role <orchestrator|implementer>`. It names the one job that is this role's turn and the skill for it, or says to wait or stop. The agent does the job and runs it again.

1. **Think.** `bt-think`: grill the idea with `bt-grilling` and the project's glossary and decisions (`bt-domain-modeling`), research facts or prototype feel when needed, and write a spec (`bt-to-spec`) that names its verify command. The owner approves it.
2. **Break down.** The orchestrator cuts the spec into small tickets (`bt-to-tickets`), a fresh reviewer checks the split, and the owner is told.
3. **Build, one ticket at a time.** A fresh implementer claims a ticket, works test first in its own worktree, runs the verify command, opens a pull request with the proof and hands off (`bt-implement`). A fresh reviewer reads the diff and runs the code (`bt-code-review`). Findings go back, are fixed, and the ticket merges. A needed refactor or a stuck piece of work becomes its own ticket, so it runs in the same loop.
4. **Ship.** A final fresh review of the whole branch, cleanup tickets for what it finds, a demonstration, a pull request to `main`, and "X is ready. Ship it?". The merge needs the owner's go-ahead; the spec closes when nothing is left open.

Bugs run the same loop through `bt-fix`: reproduce, find the cause first, write the failing test, fix, review. Small changes with no spec go through `ticket.py quick`. The owner's nine commands (think, plan, build, fix, review, ship, status, resume, architecture) are one-hop entry points that name the skills to run; the owner can type one or say the same thing in plain words.

Two roles run the loop and a third reviews. They are separate from tools, because the owner won't always use the same ones. A project can run everything in one session, with the orchestrator spawning sub-agents for implementation and review, or two tools, with a relay starting the second one. Which tool fills which role is project data (`roles` in `project.json`); the loop doesn't change.

Nobody reviews their own work. Reviewers and implementers are fresh sub-agents given a short brief with the ticket body pasted in; they reply in 200 words or fewer, and the orchestrator checks their claims against the output they quote. Each sub-agent gets its own `AGENT_SIGNATURE` identity (`implementer#2`), so claims and review independence are decided by who actually did the work.

## Prose for judgment, code for what must happen

Prose tells a model how to think about a decision. It can't make anything happen: a model that is tired, rushed or confidently wrong skips the sentence. So the split is deliberate.

- **A skill says how to judge:** what to ask in a grill, how thin a ticket should be, what makes a finding critical, when a bug needs a fresh diagnosis. Skills are short, written for a smart model, and work on their own. Without `tools/agents/ticket.py` they fall back to plain git and `.scratch/` files.
- **Code does what must happen:** claims and handoffs, review independence, the spec-approval and breakdown gates, merging, proof that the verify command passed on the merged head, a revert check on each merged ticket, stale-claim release, and the guard that blocks raw GitHub writes. These are refusals, or steps that `next` prints, never reminders.

The test for any rule is whether a failure would be silent. If it would, it belongs in code. If a skill needs a long paragraph to keep an agent honest, that paragraph is evidence the rule should move into `ticket.py`. When a real incident in an installed project taught a rule, the rule stays in whichever place enforces it: the fix stays as code and its regression test stays, or the substance stays in the skill.

Every refusal says what to do instead, and reads GitHub directly, not the local copy. An agent that sees REFUSED follows the message and never reaches the same result another way.

`merge`, `claim` and `check --promote` each have one readiness function: the command refuses with its first blocker, and `next`, the ship stage and the owner list offer the step only when it finds none, so `next` never offers one of them that the command would refuse. Another step gets a readiness function of its own before a second place checks it. Each blocker has a code, and one table, `FIXES` in `ticketlib/rules.py`, says who clears it: a job `next` gives the orchestrator, an owner item, a note to act on and check again, or a wait for work already in flight. A refusal found only by acting, such as a merge conflict or a verify that fails in the scratch tree, stays in the command and says what to do. How to fix a fault without breaking this is in [MAINTAINING.md](MAINTAINING.md).

## Module map

All of it is standard-library Python, installed into `tools/agents/` in each project.

- **`ticket.py` and `ticketlib/`.** `ticket.py` is the entry point; it re-exports the `ticketlib/` package so callers say `ticket.X`. The modules build on each other in layers:
  - `model.py` (constants, keywords, parsing, signatures, lint, labels), `rules.py` (blocker codes and who clears each), `approval.py` (approval and owner-gate checks), `github.py` (the runner and `gh` access), `verify.py` (verify receipts and the merge proof);
  - `claims.py` (claim, handoff, release), `planning.py` (spec approval, breakdown verdicts, spec stage), `batch.py` (batches, integration branches, the Small fixes spec), `nextjob.py` (what `next` offers), `session.py` (session start and relay facts);
  - `decisions.py` (set, close, decide, paid runs), `review.py`, `merge.py` (merge, base merge, failing checks), `revert.py` (revert check);
  - `tickets.py` (lint, new, quick, check, block, note, worktree), `tidy.py`, `housekeep.py`, `reports.py`, `audit.py`, and `cli.py` (the parser and `main`).
- **`setup/`.** A folder, run once as `python3 tools/agents/setup <command>`. It surveys the machine, installs the template, checks the project, smoke-tests each harness, syncs a newer master and uninstalls. Nothing at runtime imports it, and it ends by telling the owner the result and "start a new session and run /bt-think". Its own README lists the commands and what `check` verifies.
- **`harness.py`.** What the runtime reads about harnesses: command templates, the role table, the Extras section of `project.md`, the smoke results and the git common directory. Setup imports from it; it imports nothing from setup.
- **`relay.py`.** In two-tool projects, starts headless implementer (or reviewer) sessions for the jobs `next` names. Plain Python with no judgment: it claims a ticket, writes a prompt, runs the configured command with the guard first on `PATH`, and checks the session left a signed comment or a commit. Its output goes to a log nobody reads; it halts on no progress, naming the log's last words, and a reviewer run counts only if its verdict is on the PR; a fresh sub-agent diagnoses a halt that those words don't explain. It refuses a harness with no passing smoke test.
- **`job.py`.** Runs a long command detached and waits for it in Python, so no agent polls or loses a verify run to a tool timeout. Outputs are one line or a capped tail.
- **`watch.py`.** Orchestrator only. Every `next` stamps a heartbeat; if the heartbeat goes stale, or the process the session runs under dies, while work is still in flight, the watcher tells the owner once in plain words with the line that resumes. It is harmless if it can't start.
- **`mirror.py`.** A disposable local copy of the GitHub tracker, kept current by cheap delta reads, so idle waiting and many parallel agents don't spend the API budget. It serves lists and reports. Every gate decision reads GitHub itself.
- **Guard and hooks.** `guard/gh` is an allowlist shim first on `PATH`: reads and the few raw writes the contract lists pass, every other `gh` write is refused. `guard/git` refuses `--no-verify`. `hooks/` are git hooks, so they work in any tool: no pushes to `main`, no force-pushes, no deleting `main`, spec or batch branches, no keys in commits, `Refs #n` on ticket branches. The guard catches accidents, not a deliberate bypass.

The data files an install carries are small: `contract.md` (a version line and one paragraph; setup and sync read the version), `labels.json`, `project.json`, `project.md` (the project's own settings and rules), `skills.json` (which skills are core and which are library), and `templates/` (skeletons read only while drafting).

## Planning gates

Spec to breakdown to batch is the part of the loop that runs unattended, so its gates are in code.

1. **Spec approval.** When the owner approves, the orchestrator records it: `ticket.py approve-spec <n> --owner "<their words>"` (or `--answer` with a link to their comment). It posts a reserved `Spec approved` note. `integration`, `check --promote` for the spec's tickets and `batch start` all refuse without it. A later edit to the spec doesn't require re-approval; the record is the go-ahead, not a hash. The standing Small fixes spec is a queue and is never approved.
2. **Breakdown review.** A fresh reviewer, a sub-agent that didn't write the split, checks every breakdown before the batch starts. It checks that each ticket is in scope and the spec is covered; that granularity is small (too coarse is the main failure, because small tickets suit model implementers, and tickets touching the same files serialize, so splitting buys parallelism only across different files); that the blocking order holds, including between tickets that touch the same files; that every ticket can run unattended (a verify command, no human, no paid calls); and that none holds an open owner question. It also lists every place the split interprets the spec instead of following it. It replies `approve` or `changes` in 200 words and posts nothing. The orchestrator records the verdict with `ticket.py breakdown <spec> approve|changes --file <verdict>`, naming the tickets it covered. After two rounds of changes the spec goes to the owner as stuck work. `batch start` refuses unless the latest verdict is `approve` and covers every ticket it starts.
3. **Interpretations.** A two-way one is decided by the orchestrator and listed in the told-not-asked message; a one-way one is an owner decision that parks only the tickets it affects. The rest of the batch runs.
4. **The walkthrough.** After the spec, while the owner is still in the conversation, the orchestrator offers once: "Want to go through how I'm splitting this, or should I break it down and start?" It is Matt's `to-tickets` quiz made optional and never a gate. The fresh review runs either way.
5. **Smaller tickets.** More, thinner tracer-bullet tickets, each verifiable alone, along the feature and never across layers.

`next` walks a spec through these stages from GitHub alone, so a restarted session resumes at the right step. A spec waiting on approval is an item that waits on the owner. An approved spec with no tickets reads "break down spec #n". Tickets without a verdict read "breakdown review". An approved breakdown with no batch reads "start the batch" (`batch start` runs `integration` and the promotion itself, and tells the owner). In a two-tool project with no live relay it says to start one. When all tickets have landed it says to ship, and when the ship pull request is approved it surfaces "Ship it?" to the owner.

## Session start, bookkeeping and housekeeping

Things that used to be rules for an agent to remember are now steps the code takes.

- **Session start.** The first `next` of a session runs the quick setup check, starts the watcher for the orchestrator, and prints the role line (model and effort, which the agent tells the owner), the latest checkpoint report, the project's own rules and the role's extras. Later calls print nothing extra.
- **Ship bookkeeping.** Merging to `main` posts `Shipped` itself, tidies merged worktrees and closed tickets' scratch, and stops the relays.
- **`ticket.py housekeep`.** One sweep: rebuild the local copy, release stale claims, promote tickets whose blockers landed, list raw issues for triage, tidy, count audit violations, close finished prototype and research branches and shipped specs left open. `next` offers it when it is due.

## Harness profiles

Baton coordinates several coding tools and enforces a way of working across them. It does not choose a tool's tokens, filters or navigation for the user, so machine-level helpers aren't part of the contract. What differs between tools is knowledge, not code, and it lives in two places only: `harnesses/<name>.md` and setup. Skills, `AGENTS.md`, the loop and this document never name a tool.

A profile is a plain file for the setup session to read: how to launch the tool interactively and headlessly, the resume line, how model and effort are chosen, how sub-agents get their own, how to allow commands narrowly (never a blanket auto mode), how the guard gets first on `PATH`, how `AGENT_SIGNATURE` reaches its shell, the exit codes, where logs and project config live. Each fact is tagged `[v: <how>]` when verified or `[?]` when not. A smoke test turns the second into the first: it runs the tool headless on a trivial job and checks the guard, the signature, the allowlist, the logs and that the right agent loaded. Setup records the passing result in `project.md`, and the relay refuses a tool without one.

Profiles hold only what Baton runs on. They keep three standing facts about code-navigation servers, because those can bypass an allowlist: their shell isn't covered by it, their shell tool must be denied, and their execute tool can reach other tools. Dated history of how a fact was found belongs in the changelog, not the profile.

A new tool needs three steps: research its facts, put a command entry in `project.json` and smoke-test it, then write the profile.

## Testing policy

- **Behaviour tests.** Tests run the real code against an in-memory GitHub (`tests/fake_github.py`), through whole loops: plan, build, review with its round limit, an owner answer, resume, merge, ship, a stuck ticket, a stale claim, a batch, a merge that doesn't fast-forward, wayfinding and the close rules. Each scenario ends with a clean audit. The relay runs against a fake harness command and `job.py` against real processes. The suite runs with a stub `gh` first on `PATH`, so it never reaches GitHub.
- **Never pin wording.** A test that asserts a sentence in a skill or document blocks improving the sentence and proves nothing about behaviour. The only document checks are structural: every `ticket.py` command and flag a skill names exists in the parser, every backticked repo path exists, and word budgets hold (skills at their target plus 15%, `AGENTS.md` at 350 or fewer).
- **Regression tests stay.** A test that guards a real bug fix, such as smoke reading each stream, three-dot diffs, merge re-checks or an approval surviving a base merge, is kept and moves to a domain module when files are reorganised. Test files are named for what they test, never for a release.
- **Mutation checks only on gating code.** `tests/mutation_check.py` makes one deliberate break at a time in a temp copy and runs the test modules for that file. It first requires the unmutated suite to be green. Only a failing assertion counts as caught; an import or syntax error is invalid, and a timeout isn't a catch. Targets are the code that gates: claims, approval, merge, verify and the revert check, the guard and hooks, setup's allowlist and safety checks, and the spec-approval and breakdown gates. No Markdown targets.

## Contract versions

`Contract-Version` in `template/docs/agents/contract.md` is read by setup and sync; MAINTAINING.md says how to bump it. `sync` refuses a MAJOR bump without the owner's go-ahead. 8.0 is a MAJOR because it changes who decides what: the owner approves the spec and is told, not asked, about the rest.

---
name: bt-implement-spec
description: "Run an owner-approved batch run: implement the named tickets of a spec onto the batch's target branch, frontier first, with one implementer subagent and one PR per ticket; each implementer merges its own PR on a green verify receipt. Use only when the orchestrator has started a batch (`ticket.py batch start`; each ticket carries a signed `Batch` comment naming the target), per docs/agents/steps/batch.md, or when the owner says to run implement-spec over named tickets. For a single ticket, use docs/agents/steps/build.md instead."
---
<!-- Derived from mattpocock/skills skills/engineering/implement-spec/SKILL.md (computedHash c3474ef32086), merged with the baton override card, 2026-11-13. Regenerate when upstream changes. 2026-11-21: dropped the merger subagent because ticket.py merge --batch lets the implementer merge its own PR; frontier and slots come from batch next, returns are capped at 200 words, and there is a no-sub-agents fallback. -->

You are running an approved batch run (`docs/agents/steps/batch.md`). The orchestrator has started it, and each ticket in the run carries a signed `Batch` comment naming the **target** branch and the tickets in the run. These tickets describe how to implement part of a spec.

The issue tracker is GitHub Issues via `gh` (`docs/agents/issue-tracker.md`). If the setup looks missing, run `python3 tools/agents/setup.py check`.

The goal is every ticket in the run merged into the target branch through its own PR and handed off, ready for the orchestrator to review the whole batch.

The tickets are not a list of steps. They are a **task graph** with blocking relationships between them (GitHub's native dependencies). This means there is always a **frontier** of tickets which are ready to be grabbed: those with no open blockers.

Start every subagent with a fresh context window. A subagent never starts subagents: only you dispatch them. Get the frontier and free slots from `python3 tools/agents/ticket.py batch next <spec>`; don't track blockers or slots yourself. Start a fresh implementer for each ticket it prints; resume an existing one only to finish its own ticket.

Communication to and from subagents should be sparse. Communicate primarily through **context pointers**: to the spec, tickets, research notes, and previous commits. Don't duplicate information already available via pointers.

**Implementer subagents** should be run in the background where possible, at most `max_parallel_implementers` at once (`docs/agents/project.json`, default 3); `claim` refuses past the cap. `ticket.py batch next <spec>` is read-only: it prints one `#<n> <title>` line per unclaimed frontier ticket and a `free slots: N` line. Re-run it after each merge to pick up the new frontier. Tag each implementer (`implementer#1`, `implementer#2`, …) in its signature, and have it export `AGENT_SIGNATURE` in every shell command (shell state doesn't persist between tool calls).

**Before running quick or fix tickets in parallel,** check they don't touch the same files (`--touches`). If they do, run them one after the other, or block one on the other (`ticket.py block`).

**What an implementer subagent returns to you:** at most **200 words** — the ticket, the PR, the head commit, **verify on one line** (`<command> → <receipt or last line>`), proof of each acceptance criterion, and **Concerns** (doubts about the work, or "none"). Nothing else: read the GitHub records when you need detail.

## No sub-agents available

With no sub-agents available, build the frontier tickets one at a time in your own context. Run `ticket.py batch next <spec>`, take the first ticket it prints, and follow the implementer steps below through its own PR and `ticket.py merge <pr> --batch`; then re-run `batch next` for the next ticket. The graph, the claim and the verify receipt are unchanged — only concurrency is lost.

## Steps

1. Read the spec and the tickets in the run to understand the task graph. Read the target branch from the tickets' `Batch` comment (`Target: <branch>`). It is the `batch/<spec>-<time>` branch the orchestrator's `ticket.py batch start` created from the integration branch. Use it as it is; never create one yourself.

2. (optional) Use an **exploration subagent** to conduct any exploration required by the tickets - relevant codebase files or external documentation. It saves its markdown notes in `.work/`, where all future subagents can read them. This lets **implementer subagents** focus on implementation rather than exploration.

3. Use a fresh **implementer subagent** for each frontier ticket, each in its own worktree on its own branch. Create ticket worktrees only with `ticket.py worktree`; don't also turn on the harness's own worktree isolation for implementers. Each implementer subagent:
   - claims the ticket with `python3 tools/agents/ticket.py claim <n>`, which prints the branch name;
   - creates its worktree with `python3 tools/agents/ticket.py worktree <branch> --create --base <target>`, confirms it contains the target's latest commit before starting, and if not merges it in (`git merge origin/<target>`; never reset a branch that has pushed commits);
   - builds it by `docs/agents/steps/build.md` steps 2–10, based on the target: clean baseline, `bt-implement` (which uses `bt-tdd`), commit, then self-check by running `bt-code-review`'s three sections in a fresh sub-agent when the harness allows one, inline otherwise (as `build.md` says), then verify, then one PR into the target written with `bt-pr`, proof of each acceptance criterion, then a `done` handoff;
   - keeps its notes and temp files in `.work/tickets/<n>/`;
   - follows `docs/agents/steps/failure-ladder.md` on an unexpected failure.

4. Once verify has passed on the PR's head (a passing `job.py` receipt; `Probes:` is required by lint, not a merge gate), the **implementer merges its own PR**: `python3 tools/agents/ticket.py merge <pr> --batch`. In a batch the code skips the orchestrator-role and separate-approval checks. It brings the target's latest commit in itself when the merge is clean, the diff unchanged and verify green; if it refuses, merge the target in (`git merge origin/<target>`, never a rebase), re-verify, push, update the PR's `Probes:` line and run it again.

5. Run `ticket.py batch next <spec>` again. If it shows new **frontier** tickets, kick off more **implementer subagents** while free slots remain. A stuck ticket stops only the tickets that depend on it; carry on with the rest.

6. Once every ticket is merged or stuck, stop building. Leave the batch end and review to the orchestrator (`ticket.py next --role orchestrator` names them once the Batch report of step 7 is posted), which reviews the whole batch diff (`docs/agents/steps/review.md`).

7. Resolve each ticket with a handoff (`python3 tools/agents/ticket.py handoff <n> --file .work/tickets/<n>/handoff.md`, from `docs/agents/templates/handoff.md`): merged tickets carry the `done` handoff from build step 10, and a ticket that hit the failure ladder already has its `stuck` one; post a handoff only on tickets still `in-progress`. Tickets stay open; the close rules belong to the orchestrator. Then tell the orchestrator with `python3 tools/agents/ticket.py note <spec> --keyword "Batch report" --file .work/batch-report.md`: what landed, what's stuck, the target branch, and every ticket's handoff **Decisions** entry, each with what it costs if wrong. That list is the only place the decisions you took on the owner's behalf reach them.

8. Clean up the worktrees of merged tickets: `git worktree remove <path>` (no force), then `git worktree prune`. Keep stuck tickets' worktrees, and name them in their handoffs.

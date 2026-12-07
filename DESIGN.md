# Working ruleset and loop: plan

Status: built on 2026-11-13. This file holds the design and its reasoning,
for people. Agents never load it. What gets installed is in `template/`; see
`README.md`.

**Goals (owner, 2026-11-14).** Everything else serves these.

1. Everyone on the same page, anywhere: GitHub is the one central place, any
   LLM in any harness can pick up from it, and every write follows the
   contract.
2. Good engineering method: diagnose before fixing, research, plan, test
   first, prove "done", and stop instead of repeating a failed fix.

Roles are separate from harnesses, since the owner won't always use the same
ones. Skills are ours: take the best parts from any source (Matt Pocock's,
Superpowers, or our own), change them, and drop what isn't used.

Decisions made while building (2026-11-13):

- **Heading names.** The ticket footer heading is `## Acceptance criteria`
  (Matt's `to-tickets` name) instead of `## Done when`, and slices use
  `## What to build` (also his). Same meaning; it keeps the templates
  supersets of his.
- **Session token.** The orchestrator claim carries one, because two sessions
  of one harness share a signature. (The lock was deleted on 2026-11-14; see
  below.)
- **One guard for both harnesses.** The `gh` guard goes first on both
  harnesses' PATH, not only the implementer's, so every contract action goes
  through `ticket.py`. Roles are enforced inside `ticket.py`.
- **Skills by path.** Setup resolves skills by path into `.work/skills.json`,
  so "loadable" means "found on disk": the loop reads SKILL.md files by path.
- **Merged skills instead of a wrapper** (owner, 2026-11-13). The 17 override
  cards were replaced by `bt-` skills: Matt's text with our rules folded in,
  generated once in the master copy. This fixes three problems at once:
  - conflicting instructions (gap 20);
  - skills the loop couldn't start (gap 1);
  - the `code-review` name clash.

  It's a fork under Matt's MIT licence. His updates arrive through setup's
  upstream-changed warning and a regeneration here, released as MINOR. The
  router became the `bt-work` skill. `ticket.py` gained `--label wayfinder:*`,
  wayfinder claims and closes, `block` (add an edge later) and `note` (signed
  reports).
- **Testing method** (owner, 2026-11-13): five layers. These are in
  MAINTAINING.md: loop inventory, simulations, contract audit, pilot and ongoing.
  Building the first three found and fixed:
  - three missing return paths: after an owner decision, resuming another
    agent's work, and Matt's upstream changes;
  - an unbounded bugs → build → bugs cycle;
  - claims that never ended after a handoff, so a ticket sent back for
    changes couldn't be re-claimed;
  - a merge-to-`main` rule that would have made the implementer review the
    whole integration branch (now: the orchestrator's signed final review
    plus the owner's go-ahead);
  - three places where the audit disagreed with the merge and comment rules.
- **First blind audit** (2026-11-13). It found 2 critical and 9 major problems.
  All are fixed in contract 1.1:
  - `merge` checks everything before writing;
  - an approval records the head commit it approved;
  - `integration` and `batch start` create the branches, and `batch end` opens
    the batch PR;
  - `set` and `note` are role-gated, and contract keywords are reserved;
  - the orchestrator lock expires and has a handover step;
  - pushed branches are never rebased (the base is merged in);
  - review rounds restart after an owner decision, and the owner can accept
    work as it is;
  - unpromoted tickets are found by housekeeping and the audit;
  - the Action waits for `Completed` before reopening, and replaces the
    status instead of adding one;
  - the guard runs in Claude Code as a PreToolUse hook, and setup warns about
    global rule files that contradict the contract.

  Owner decisions: keep the orchestrator lock, with an expiry (**reversed
  2026-11-14:** the lock is deleted. Only `orchestrator` itself checked it, so
  it never stopped a second session; enforcing it would mean a session token
  on every command. With one orchestrator started by the owner, two sessions
  at once are rare, and `merge` re-checks everything before writing. Also
  decided then: no workflow watching for direct pushes to `main`; the git
  guard covers the accidental case); don't add a
  second GitHub account; the global `~/.claude/CLAUDE.md` is left as it is
  (setup warns about the conflict; the owner decides whether to edit it). A mutation check
  (`tests/mutation_check.py`) now proves the tests catch 25 deliberate breaks.
- **Git hooks replace the git guard** (2026-11-14). Hooks (`tools/agents/hooks`,
  enabled by setup) work for any harness: no pushes to main, force-pushes or
  deleting main/spec/batch; keys in commits are refused; commit messages get
  `Refs #<n>` on ticket branches. A handoff must name a commit that is on
  GitHub (the PR head for `done`). Tags are skipped: nothing reads them.
  The hooks took over the branch rules; the Claude PreToolUse guard still refuses
  `--no-verify` and `commit -n`, because a hook can't catch a flag that skips hooks.
- **Quick tickets, waiting, setup** (2026-11-14). `ticket.py quick` files a
  `fix` ticket and makes it ready in one step; `small_fixes_spec` in
  `project.json` is an opt-in standing spec that batches small fixes under one
  owner go-ahead; `next --wait` lets an agent wait for its turn; the owner
  merges the setup PR; the pre-push hook allows creating `main` in a new repo.
- **Single-session mode and instance tags** (2026-11-15). One LLM session can
  play both roles: the orchestrator spawns implementer sub-agents, several on
  different tickets in parallel. Identity was role-only, so parallel
  implementers collided: `next` told any implementer to resume any
  implementer claim, and one could hand off another's. A role may now carry a
  tag (`implementer#2`). Claims and claimant-only actions (resume, handoff,
  `set needs-info`) match the full identity; every role check (review
  independence, merge, release) still uses the role alone, so review
  independence stays by role. The `AGENT_SIGNATURE` check stays; the
  orchestrator gives each sub-agent its own signature; none inherits the
  orchestrator's. Contract 2.3.
- **The orchestrator owns the ticket breakdown and the batch; a fresh reviewer
  checks it; the owner is told, not asked (2026-12-06, contract 8.0).** MAJOR:
  who decides what changes. The owner's decision.
  - *Why.* The owner sits above the architect: they set what gets built and
    why, in the grill and the spec, and don't read tickets. Asking them to
    approve a breakdown or a batch proposal asked them to judge something they
    can't see into, and stopped an unattended run at its start. Tickets are
    meant to run AFK: after the spec, spec to breakdown to implementation runs
    without them. Nothing in the code enforced the breakdown approval, so this
    is a rule change only.
  - *What moved.* The owner's spec approval is the go-ahead for the breakdown
    and the batch, always. The owner is never asked to approve a breakdown or a
    batch proposal. `orchestrator.md` drops "approving a ticket breakdown or
    batch proposal" from the interruption list and moves the breakdown and
    batch to the agents' column. `planning.md` steps 3 to 5 become shape, fresh
    review, then tell; `batch.md`, `bt-to-tickets`, `bt-plan`, the README flow,
    the pilot scenarios, MAINTAINING.md's relay paragraph and `loops.json` (the
    `breakdown` interruption is gone; a breakdown the reviewer won't approve
    exits to the owner as stuck work) follow. The old "the batch approval is
    the spend go-ahead" (5.0) now reads: the owner's spec approval.
    `bt-to-tickets` step 4, inherited from mattpocock's to-tickets, asked the
    owner three questions (granularity, blocking edges, merge or split) and
    iterated until the owner approved; it became an optional walkthrough,
    then the breakdown review, and the three questions serve both.
  - *What stays with the owner.* The spec; shipping to `main`, asked plainly
    ("X is ready. Here's what it does and how it was proved. Ship it?");
    reverts; money and paid runs; stuck work; MAJOR rule changes; and owner
    decisions. A one-way decision that surfaces during the breakdown becomes an
    owner decision (`steps/decisions.md`) that parks only the tickets it
    affects. Owner-review paths keep their PR-level gate (`owner_gate` in
    `ticketlib/approval.py`, unchanged).
  - *The breakdown review.* A fresh reviewer, a sub-agent that didn't write the
    breakdown, launched as PR reviewers are (`roles.reviewer`), checks every
    breakdown before the orchestrator publishes it or starts the batch. It
    checks that every ticket is in the spec's scope and the spec is covered;
    granularity (more, smaller tickets suit LLM implementers, so too coarse is
    the main failure and when in doubt it splits, along the feature and never
    across layers; a thin ticket is flagged only if it can't be verified alone,
    and tickets touching the same files serialize, so splitting buys
    parallelism only across different files); blocking order, including between tickets that touch the same
    files (exports, schemas, migrations, the ADR folder); that every ticket runs
    unattended (a verify command, no human, no paid calls); that no ticket holds
    an open owner question; and that each slice is within the lint limits. It
    returns `approve` or `changes` with findings, in 200 words or fewer, and
    posts nothing. The orchestrator fixes and re-checks, at most 2 rounds, like
    PR review. Two rounds without approval is stuck work for the owner, a
    needs-you message. It is not a GitHub PR review, so it doesn't go through
    `ticket.py review`; each round is recorded on the spec as a `Note`
    (`ticket.py note <spec> --keyword Note`, first line `Breakdown review round
    <n>: approve` or `changes`). The existing kind fits, so no new GitHub write
    and no code: rules only.
  - *The walkthrough (optional).* After the spec, while the owner is still in
    that conversation, the orchestrator asks once: "Want to go through how I'm
    splitting this, or should I break it down and start?" This is
    mattpocock's to-tickets quiz, made optional. If they want to, it presents
    the breakdown and quizzes them (granularity, blocking edges, merge or
    split) and iterates there; the fresh review still runs afterwards. If
    they say go, don't answer, or the plan came from outside a live
    conversation, it skips to the fresh review. It never waits for the owner
    after the conversation: the walkthrough is never a gate. The told-not-asked
    message goes out either way.
  - *Interpretations.* The reviewer also lists every place the breakdown
    interprets the spec instead of following it: something the spec leaves open
    that a ticket had to settle. Each goes through the door rule. A two-way
    interpretation is filed as a decision ticket and the orchestrator decides it
    itself (`ticket.py decide`: Choice, Evidence, Undo) and carries on; nothing
    waits on the owner and there is no pause for it. A one-way one (a Door check
    tick: data migration, public API or format, external dependency, money,
    security or an owner-only spec area) is an owner decision that parks only
    the affected tickets, and the rest of the batch runs. The told-not-asked
    message lists the two-way choices, one line each, so the owner can veto ("say
    if any of these is wrong"), and they appear in the end Report's "Decided
    without you".
  - *Told, not asked.* After the reviewer approves, one short message in the
    reporting style: "I've split this into 7 pieces: <each by what it
    delivers>. Starting now; nothing needs you until it's ready to ship." The
    owner can still say stop.
  - *Release.* Contract 8.0. `setup.py sync` already refuses a major bump
    without `--accept-major`, so 7.x to 8.0 needs the owner's OK (a test covers
    it). Version pins in the 7.11 to 7.14 release tests now compare
    `(major, minor)`.
- **The owner sits above the architect; setup proposes; a watcher covers the
  session ending (2026-12-06, contract 7.15).** MINOR. The owner's decision.
  Wording, setup's conversation and a notice: no roles, merging or spending
  change (moving the ticket breakdown and batch approval to the orchestrator
  is 8.0, a MAJOR).
  - *Why.* In real repos, agents wrote to the owner as if they watched GitHub
    and knew Baton ("GitHub refused a bug filing on an unrequested action").
    The owner is a capable engineer above the architect: they set what and why,
    and don't read the tickets. Setup asked a round of questions, narrated its
    mechanics and closed with a status dump.
  - *Rules.* AGENTS.md's "The owner is the architect" becomes an Owner bullet:
    the orchestrator is the head programmer; explain anything from inside in
    the same sentence, never drop it; fix what the team can, tell them after.
    reporting.md applies its first-day test to every message, lists the
    inside-the-box words (numbers, branches, Baton terms, findings), and gives
    the needs-you order: doing, happened, means, need (options and a
    recommendation), either way. Owner-facing step and template text follows.
  - *Setup.* A "Talking to the owner" section: an opening, one proposal with a
    reason per line in place of the questionnaire, at most one stop that
    batches the owner-only blockers, and a close of What you have now / What I
    couldn't do, and why / What I need from you / Next. The detail moves to the
    setup PR. New harness fact 11, the resume line, recorded as
    `resume_command`. SKILL.md stays under its cap.
  - *The watcher.* The orchestrator loops until only the owner can unblock
    what's left, but nothing noticed when a harness ended the session (context,
    crash, turn limit, closed terminal). Every `next --role orchestrator` and
    each `--wait` slice (at most 5 minutes) stamps `.work/watch/heartbeat`.
    `watch.py start` (orchestrator only, once per session, replacing an old
    one) detaches a watcher that treats the session as gone when the heartbeat
    is older than `watch_stale_minutes` (default 30, floor 10), or sooner when
    the long-lived process it runs under dies. A process younger than 10 s is a
    per-command wrapper and isn't watched; the heartbeat is the authority,
    because some harnesses run the shell from a background service. It then
    runs `ticket.py inflight` once (read-only; exit 0 something, 1 nothing)
    and, only with work in flight, tells the owner once in plain words with
    the resume line, through `notify_command` and `.work/watch/notice.md`,
    which `check --quick` prints at the next session start. `watch.py stop`
    ends it quietly at a normal stop. No harness's goal mode is assumed: the
    checkpoint Report and `/bt-resume` stay the handoff.
- **RTK and Serena are no longer extras; evidence stays unfiltered
  (2026-12-06, contract 7.14).** MINOR. The owner's decision. No roles, merging
  or spending change, and no project had either enabled.
  - *Why.* Baton coordinates several harnesses and enforces a way of working. A
    token filter (RTK) and a code-navigation server (Serena) are machine-level
    tool choices, so they are out of scope. Context7, DeepWiki and Playwright
    stay as extras, unchanged.
  - *Removed.* `EXTRAS["RTK"]` and `EXTRAS["Serena"]`, and what only they used:
    the binary check in smoke, RTK's `extra RTK evidence` check and the
    `SMOKE-VERIFY` line it read (smoke still has the harness run the verify
    command), the `rtk` and Serena/`uv` items in the survey, their profile
    sections and mentions, and bt-setup's offer of them. `.serena` leaves
    `IGNORED_DIRS`, so a new install, `check --fix` and sync no longer add it.
  - *Old projects.* `REMOVED_EXTRAS` names them. `extras enable RTK` refuses
    (removed in 7.14); `check` warns that a name in project.json `extras` is no
    longer supported and says to run `extras disable <name>`, which still works
    and drops the project.md Extras lines like any extra's; smoke skips a
    removed name with the same note instead of failing it. `extras list` shows
    one still enabled. The Serena session-start line already in project.md stays
    until the extra is disabled.
  - *The `.serena` block.* Uninstall reads fixed rules (`BLOCKS`), not the
    manifest, so a project whose install wrote `# Serena cache (baton)` /
    `.serena/` must still lose it. `RETIRED_IGNORED_DIRS` keeps that block
    recognised and is never written. Sync only appends missing lines, so an
    existing `.serena/` line is neither stripped nor duplicated.
  - *Kept: unfiltered evidence.* It is method, not a tool rule. `steps/build.md`
    says the verify output that counts as evidence is the command's own
    unfiltered output, never one shortened or rewritten by a shell hook or output
    filter. The project.md Extras comment no longer names RTK. No new smoke check.
  - *Kept: the shell-bypass guard.* `check_opencode_shell_bypass` still fails
    when the project allowlists OpenCode's shell, Serena is configured anywhere
    (a real project's branch configures it through `uvx`) and the deny is
    missing. It guards Baton's allowlist and recommends nothing. Its message cites
    harnesses/opencode.md, "Serena's shell bypasses the allowlist", which holds
    only the bypass fact and the deny rule.
- **Smoke finds the OpenCode agent header on any line of either stream
  (2026-12-06, contract 7.13).** MINOR. One issue, #72 (Novel-Crafter-V2).
  - *What 7.12 got wrong.* 7.12 fixed the one position #68's report showed (the
    header as the first line of stderr) and read only each stream's first line.
    #72's run log of OpenCode 2.4.5 had stderr empty and the header on stdout
    line 4, after the model's text, and again before each tool step (five times,
    every one naming `reviewer`). `agent loaded` failed on a working setup and
    the project recorded `OpenCode reviewer FAILED`. Why the stream and position
    differ was not established (pipe buffering, the model, or something else); a
    third position would break a fixed-position rule again.
  - *The rule.* Check OpenCode only, as before. Every line of both streams, with
    colours and whitespace stripped, is read; a header is a line matching
    `^> (\S+) · `. `agent loaded` passes when there is at least one header and
    every header names the role being run. No header fails with the `--agent
    {role}` advice and each stream's first line (60 characters), as in 7.12. A
    header naming another agent fails and names it (it does not suggest that
    `--agent` is missing). The leading `> ` keeps prose that mentions the role
    from counting. `run.log` still holds both streams. harnesses/opencode.md says
    the 2.4.5 behaviour is two issue reports, not a probe of ours.
  - *Why every header, not any.* A header naming `build` beside one naming the
    role means the run changed agent partway, which is not a clean load.
- **Setup PRs get the aggregate rule; smoke reads each stream; three-dot scope
  diffs (2026-12-05, contract 7.12).** MINOR. Three issues from Iron-Fellowship's
  7.11 run.
  - *Smoke, #68.* On OpenCode 2.4.5 the `> <role> · <model>` header goes to
    stderr and the model's text to stdout, so `smoke` joined them, read the
    model's text as the first line, and failed `agent loaded` on a working
    setup (the project then recorded `OpenCode implementer FAILED`). It now
    passes when the first non-empty line of stdout or of stderr (colours
    stripped) is the header (7.13 reads every line instead), and on failure shows what each stream's first line
    was, cut to 60 characters. `run.log` still holds both streams. The 2.4.5
    behaviour is the issue's report, not a probe of ours (harnesses/opencode.md
    says so).
  - *Who reviews a setup PR, #69.* In single-session mode the orchestrator
    opened a `setup/sync-*` PR and `review start` refused it ("a different role
    reviews"); the only guide was a test, which said a fresh reviewer signs as
    the other role. That forced a reviewer sub-agent to sign as the implementer,
    which contradicts steps/review.md ("the reviewer posts nothing") and reads
    as an implementer approving work it never built. The owner decided: a
    `setup/*` head is treated like `spec/*` and `batch/*`. When the orchestrator
    opened it, the orchestrator may post the verdict, from a fresh reviewer's
    findings; it never reviews in its own context. One helper in model.py,
    `orchestrator_may_post_own_verdict(head, author_role)`, holds the rule for
    `review`, `merge` (the approval check, and the check after a base merge) and
    the audit's merged-without-approval judgement (`audit` skips setup heads
    before that point today, so the helper there only keeps the three
    consistent). A setup PR an implementer opened is not exempt: the
    implementer still can't review it. MINOR: a fresh reviewer's verdict is
    still required; only who posts it changed, as for aggregates. The 6.7 entry's
    "from the other role" now holds for implementer-opened setup PRs only.
  - *Three dots, #70.* A "nothing else changed" check written as `git diff
    <base> HEAD` listed 11 files from a merge of the base into the PR branch,
    none of them the PR's. Baton says merge, never rebase, so this recurs. The
    ticket templates with acceptance criteria (slice, fix, cleanup, bug),
    bt-to-tickets and bt-code-review (Spec and Fit, and the diff line) now say to
    compare with `git diff <base>...HEAD`, from the merge base.
- **OpenCode check wants the worktree allow; smoke checks only the role's
  extras (2026-12-05, contract 7.11).** MINOR. Two fixes found after 7.10
  shipped.
  - *Worktree allow.* `relay.py` starts every implementer session in the main
    checkout, and the implementer makes its worktree after `claim` under
    `<workspace>/.worktrees/<repo>`, so under 7.10's deny-first list that
    folder is an external directory: without an `external_directory` allow for
    it and `<folder>/**`, a relay implementer can't use its worktree
    (harnesses/opencode.md, Worktrees), yet `check` stayed quiet. It now warns,
    naming the two rules with the real folder path, when the list starts with
    the `*`/`*` deny and the last matching `external_directory` rule for the
    folder, or for a path inside it, isn't `allow` (same glob semantics as the
    shell rules, via `opencode_effect`), so a later deny cancels an earlier
    allow. A list that isn't deny-first gets only the deny-first warning, and a
    project whose recorded implementer harness isn't OpenCode isn't judged
    (no recorded harness counts as OpenCode, since an opencode.json is all
    there is to go on). The folder comes from one function, `worktree_folder`,
    which `check`, the folder creation and `uninstall` now share. A warning,
    not a failure: the deny-first warning is one too, and a project may
    launch its implementers by hand in the worktree, where no rule is needed.
  - *Smoke and extras.* `smoke --role` checked every enabled extra, ignoring
    the roles recorded in `project.json` `extras` (`extras enable --roles`,
    default per extra). Since 7.10 `check` fails a reviewer harness with no
    passing reviewer smoke line, so an implementer-only extra (Serena on
    OpenCode) made the reviewer's smoke fail and blocked `check`. Smoke now
    checks, prompts for and records only the extras whose role list holds the
    smoked role (`smoke_chosen`); an extra with no role list applies to every
    role, and a run with no `--role` is the implementer's, as in 7.10. The
    recorded line's "passed" list therefore names only those extras.
- **Reviewer on its own harness, OpenCode deny-by-default and smoke fixes
  (2026-12-04, contract 7.10).** MINOR; the owner's brief was "we aren't making
  big changes, Baton works, we're just smoothing out errors", so each item
  reuses an existing path.
  - *Reviewer.* The docs said every review is a sub-agent of the orchestrator,
    yet setup asked for a reviewer harness and smoke and check accepted one on
    another harness that nothing ever launched. One reviewer is now recorded in
    `roles.reviewer`. On the orchestrator's harness it is a sub-agent, as
    before; on another it is one headless run, `relay.py review --brief <file>`,
    built the same way as an implementer session (`harness_commands`,
    `{model_args}`, the guard first on PATH, the log under `.work/relay/`),
    fresh each time and started by the orchestrator, which reads the findings
    file, never the log. `setup.py check` fails when that harness has no
    `harness_commands` entry or no passing reviewer smoke line.
    `bt-code-review`'s inline mode is unchanged.
  - *OpenCode permissions.* The list now opens with `*`/`*` deny and allows
    only what the roles need (probed on OpenCode 2.4.4: the last matching rule
    wins, a denied tool leaves the model's tool list, MCP tools are
    `<server>_<tool>`, Code Mode is `execute`/`automation*`, and a leading
    deny-all also removes the default `/tmp` external-directory allow, so it is
    allowed again). `execute` is never allowed; `check` warns on a list that
    doesn't start with the deny or that allows `execute` or `automation*`, for
    any resource, unless a later `*` deny cancels it.
    Serena needs no deny of its own once the deny-all is there, so that check
    reads the effective rule. Smoke proves an unlisted tool is refused by a
    `webfetch` of a local server that must never be hit. Known gap, recorded
    and not fixed: `opencode_worktree_remove` stays callable under the
    deny-all.
  - *Smoke.* The signature is `<role>#smoke`. Results are one line per harness
    and role (`- OpenCode reviewer verified ...`); an older one-per-harness
    line counts as the implementer's and is replaced by the implementer's next
    run, never duplicated. A headless OpenCode run takes `--agent {role}` so
    `.opencode/agents/<role>.md` loads; smoke reads the run's first line
    (`> <role> · <model>`; since 7.13, any line of either stream), and the full `check` warns on an OpenCode
    `harness_commands` entry with no `--agent`.
  - *Extras and check.* `extras enable Context7` writes the server entry and
    the `context7_*` allow rule into `opencode.json` of a project that uses
    OpenCode, each only if absent; the key stays a `{env:CONTEXT7_API_KEY}`
    reference, added once the key exists. The key check also asks a login shell
    (non-empty test only) and says "set", "set in a login shell but not in this
    session" or "not set". The full `check` warns when AGENTS.md isn't Baton's
    (an existing project keeps its own until the migration cleanup ticket
    lands). `check --quick`, the session-start hook whose output joins every
    agent's context, does not warn, since a session can't act on it and the
    warning showed as "Setup check: WARN ..." every start; it prints one plain
    line instead (`[agents] Note: AGENTS.md is still the project's own file;
    where it differs, follow docs/agents/contract.md and the bt-work skill.`),
    which is no setup problem, so "Setup check: all OK." stands.
  - *Review lock.* `relay.py review` takes the identity's pid lock for the run
    and releases it in a `finally`, as `start` does, because two reviews as the
    same identity (`reviewer#1`) shared one sequence-number space and could
    overwrite each other's prompt and log. A second one is refused (exit 2); a
    different identity (`reviewer#2`) runs beside it. `start` signs as an
    implementer and `review` as a reviewer, so they never hold one identity.
  - *Tests can't hang.* A broken harness command left a `test_relay` test that
    waited with no bound, so the suite (or a mutant) stalled until a timeout;
    its waits are now bounded and a broken relay fails the test in seconds.
    Cause: the SIGINT test's helper thread polled for a file only the child
    writes, and the test joined it with no timeout; the SIGTERM test's thread
    was a non-daemon, so it could also block the interpreter's exit. Both now
    poll against a deadline (`RelayBase.wait_for`), run as daemon threads and
    are joined with a timeout; the SIGINT test also asserts both interrupts
    were sent.
- **Revert check per merged ticket (2026-12-04, contract 7.9).** MINOR. Issue
  #63: on an aggregate branch (`spec/*` or `batch/*`, ticket PRs merged with
  `--merge`) the whole-diff check reverted every non-test file and kept every
  test, so a docs ticket plus a test-only ticket stayed green and the ship
  review refused. When the first-parent chain from the fork is merge commits
  only, `revert-check` runs verify once on the aggregate tip (failing or unable
  to run there is the result), then once per ticket that changed both tests and
  non-test files: it reverses that ticket's own non-test changes there (`git apply -R`, newest
  commit first, from `git show --no-renames --binary` of the ticket's own
  non-merge commits that the base lacks, so what a base merged into the ticket
  changed is never counted as its source), keeps every test as at the tip, and
  verify must fail. A merge whose second parent is already in the base is
  skipped; a batch merged into a spec in one merge is expanded into its own
  ticket merges. A patch that doesn't reverse cleanly proves nothing. The first
  unit that proves nothing decides and is named (`(merge <sha>: <subject>)`),
  keeping the result prefixes; all n/a is n/a; else `per merged ticket: <n>
  proved, <m> n/a`, with each proving ticket's output tail under its merge.
  Any direct commit on the chain keeps the whole-diff check. Known limits: a
  merge commit's own edits (a conflict resolution, say) to paths outside its
  ticket's own commits aren't revert-checked, which errs on the permissive
  side; a merged revert PR, or a ticket a later ticket edited, may be refused
  where the old check said n/a, which errs on the refusing side; files git
  ignores carry over from the tip tree, as in 7.8.
- **Uninstall (2026-11-26, contract 7.8).** MINOR. `setup.py uninstall
  [--project <dir>]` has no file list of its own. It acts on the cwd's own top
  level (or `--project`), and refuses in a linked worktree with a message to run
  it from the main checkout on a branch: per-machine state such as
  `core.hooksPath` belongs to that checkout. The manifest is tracked and shared,
  so it records only shared, tracked things; anything per-machine is handled by
  a fixed rule. From the manifest: a listed file whose sha256 still matches is
  deleted, a changed one is kept and listed, project-owned files are kept and
  listed, and a file that was already there (`created.preexisting`, also written
  by `sync` when it claims an identical file) is kept as "was there before Baton;
  kept". Also recorded, because they are tracked: whether install created
  `.gitignore` (it is then deleted once nothing else is in it; an empty
  `.gitignore` with no record, from before 7.8, is deleted too), the exact final
  line install left when it had to add a newline (`check --fix` records the same
  thing when it writes), and the sha256 of the workflow `ci --write` created;
  no file content goes in the tracked manifest. `ci --write` refuses a differing
  existing workflow and tells the owner to merge or remove theirs first;
  uninstall deletes a recorded workflow only while its sha still matches, else
  keeps and lists it. By rule, not record:
  `core.hooksPath` is read and unset with `--local` only, and reported removed
  only if that command succeeded (a global value is named as left alone);
  `.work/` is removed if install made it (or before 7.8, when git tracks nothing
  in it), but a user's own `.work/` stays and nothing git tracks under it is ever
  deleted; the worktree folder beside the repo is removed if empty, else kept and
  listed; in `.claude/settings.local.json` only `env.PATH` pointing at the guard
  is removed and the file is rewritten as indented JSON with UTF-8 characters
  intact, in the file's own line endings: a tracked file is never deleted, an
  untracked one goes only when that leaves it empty. Python bytecode of a removed
  script goes with it; folders that held removed files go if empty, else they are
  listed as kept. In `.gitignore` the managed block goes by its markers, and each
  block Baton writes by its `(baton)` header plus exactly the lines `BLOCKS` says
  Baton wrote under it (the writer and uninstall share that one constant, which
  also covers the blocks versions 2.1 to 7.7 wrote): a user's line inside or
  right after a block stays, and so does every other byte and line ending. Baton
  puts one blank line before each block it appends (and uninstall takes it off);
  when it added a final newline that newline is taken off only while the file
  still ends with the exact line Baton left last, so a user's new last line wins.
  Because removing the lines un-ignores files, uninstall lists the untracked
  files that became visible (a `.env`, say) under a WARNING, and the README tells
  the user to read it before committing. A pre-7.8 install has no record of files
  that were already there and identical, so those are deleted with the rest. It
  refuses without a manifest, commits nothing and never calls GitHub, and prints
  one fixed sentence: the issues, the labels in `docs/agents/labels.json`, the
  Small fixes spec and its branch stay there. The drift test installs into a repo
  with a `.gitignore`, none, a CRLF one, one with no final newline and one with
  blank lines at its end, then uninstalls and requires the workspace, `.git`
  config, `info/` and `hooks/`, and git config to be as before but for the
  project-owned files; it also installs from the 7.7 release, syncs and
  uninstalls, checks tracked and user-owned `.work/`, a linked worktree, and that
  `check --fix` in a fresh clone leaves nothing to commit. Later 7.8: plain
  `check` is read-only (only `--fix` and install write `.work/skills.json`; sync doesn't),
  a failed fix names the rule that still ignores Baton's files rather than a
  personal file it would expose, setup/planning ask about other tools agents
  must run, and the setup report and skill end with the merge-then-`/bt-think`
  next step and the launch line. The skill again names the harness's own agent
  file format, an empty `notify_command`, which record holds the contract and
  master commit versus `main_branch` and `setup_mode`, and that the worktree
  folder is not gitignored; its allowlist includes step 2's tools, planning
  points at `verify_command` and the harness permission files, and the README
  states the settings-file rule.
- **First real-repo setup fixes (2026-11-25, contract 7.7).** MINOR.
  *Ignored Baton files.* `setup.py check` runs `git check-ignore` on every file
  Baton installs (manifest files, project-owned files, settings, skills links,
  every recorded `agent_file`) and FAILs, grouped by the rule that does it, for
  any that wouldn't be committed. Baton keeps ONE managed block in `.gitignore`
  between `# >>> baton ...` and `# <<< baton`: everything between the markers is
  Baton's and `--fix` rewrites it whole; lines outside are never read as Baton's,
  touched or blamed. Its content is generated from the current state, judged
  against the project's own rules alone: the smallest set of lines that frees
  every Baton path and changes nothing else, a plain `!path` first, and the
  `!folder` + `folder/*` re-include form only under an ignored folder, with
  sibling skill folders compacted into one pattern when no other folder shares
  the prefix. A skill folder is freed whole, but where that would expose a
  personal file in it, only the Baton files in it are freed. Every decision is
  made in a temporary repo (the project's other ignore files and layout copied),
  so `check` writes nothing. One function decides the block (the finer form
  included) and both `check` and `--fix` call it, so they always agree and a
  second `--fix` changes nothing; `--fix` reports a fix only when the bytes
  change. It writes the block once, atomically (a unique temporary file, replaced
  only if `.gitignore` is still what was read), in the file's own bytes and line
  ending, and only when every Baton path is free and every other path is as it
  was. The sandbox never crawls the tree: it copies only the ignore files above
  Baton's paths, and lists the files under Baton's own folders with `git ls-files`. Baton's own `(baton)` lines outside the block
  (`.work/`, `.claude/` paths) are appended by `ensure_folders` in that line
  ending too. A rule that `--fix` can't change (`core.excludesFile`,
  `info/exclude`) or that still wins (a nested `.gitignore`, a later project
  line) is named with where it lives and nothing is written. Plain `check` also
  FAILs when the block differs from what `--fix` would write. 7.6 never wrote a
  block, so there is no migration. Links: an in-repo symlink is a path of its own
  (excepted without a trailing slash); a link that leaves the repo, loops or
  dangles FAILs (resolved without strict mode, so it behaves the same on every
  Python); any other git error FAILs rather than counting as "not ignored".
  `__pycache__/` joins the lines Baton writes.
  *Setup in a worktree.* `check`, `smoke` and `ci` take `--project`; a worktree
  holding a manifest is used when the main checkout has none; install makes the
  worktree folder from the main repo. A ticket worktree of an installed project
  is still checked as the main checkout.
  *`ci --write`* indents the verify command inside `run: |`, normalises a
  `--setup-step`, refuses tabs and checks its own output before writing.
  *Project rules.* Every role reads `## Project-specific rules` at session start.
  *Holding a ready ticket.* The orchestrator may move `ready-for-agent` to
  `needs-triage` with a reason: `set` posts a signed `Held` note, `next` neither
  triages nor promotes it, `status` lists it as held, `check --promote` lints it
  fully and clears the hold, only the orchestrator holds, and `set ...
  ready-for-agent` can't release it. `block --by <PR>` says a PR can't block an
  issue and names that route (no extra call). Migration cleanup tickets aren't
  promoted before the setup PR merges.
  *Resume.* project.json carries `setup_complete` (the contract version), set as
  the last commit pushed to the setup PR's branch; `sync` sets it only on an
  install older than 7.7 (a finished one), never on one still being set up.
  `setup.py progress` (Baton's own copy, `--project .`; git only, it fetches and
  sets origin's head but doesn't change the project's files)
  exits 0 when origin's default branch has a manifest older than 7.7 or the
  marker, 3 otherwise (listing origin's `setup/*` branches and which have the
  marker, so a complete branch just needs merging), 2 on any git failure, never
  read as unfinished. Install records origin's default branch as `main_branch`
  and `new` or `existing` as `setup_mode` (new: origin had no branches), which
  the skill reads for the commit layout. The skill runs `progress` first on every
  resume and redoes steps 4 to 7 on an existing setup branch (smoke re-runs,
  `check --fix` and `small-fixes` do nothing twice; `small-fixes` records its
  spec before any branch work; re-run with the branch missing it recreates the
  branch, never a second spec, and `check` FAILs when the recorded spec's branch
  isn't on origin). The setup PR is opened first (a new repo's is the
  `setup/small-fixes` PR, in step 7), then the marker is pushed to its branch as
  the last commit, so a marker on origin always has a PR behind it; the skill
  opens the PR itself (`gh pr list --head`) when a complete branch has none. Every
  setup commit is pushed at once, and a resume first pushes any local `setup/*`
  branch ahead of origin and never re-runs `install` when the manifest exists.
  Install stops with git's error when origin can't be read instead of guessing,
  and `sync` corrects the template's `main_branch: "main"` to origin's default
  branch. An update goes on `setup/sync-<version>` from origin's default branch
  (role changes included) and runs `check --fix` after sync.
  *Prerequisites and the skill.* GitHub and git are the owner's (README "Before
  you start"); step 1 stops and names what is missing and never signs in or
  creates a repo; Python 3 is installed by setup after asking, and `python3` must
  run in git's shell (Baton's hooks call it literally). The `workflow` scope is
  needed for HTTPS pushes (install ships a workflow file). The first push to
  `main` is allowed only when `git ls-remote --heads` of the push URL prints
  nothing, and URLs are scrubbed of credentials in hook and progress output. The
  skill also says where a first setup starts, that setup runs as the orchestrator,
  which install-check findings later steps clear, that a new repo's follow-ups
  go in one `setup/small-fixes` PR, that a busy-checkout worktree starts from
  origin's default branch, and that guard, allowlist and signature facts are
  marked pending smoke and proved by its OK lines (cap 2600 words). Closes #52,
  #53, #54, #55, #56.
- **`lint pr` knows its branch (2026-11-24, contract 7.6).** MINOR. Without
  `--head`, `lint pr` takes the current git branch, so a `spec/*` or `batch/*`
  PR is judged on `Part of` and never asked for `Closes`. An explicit `--head`
  wins; a detached HEAD or a git failure keeps the ticket-PR check. ship.md
  step 4 names the lint command. Closes #27.
- **Setup PR leaves closed specs alone (2026-11-24, contract 7.5).** MINOR.
  After a setup PR, main goes into a `spec/<n>-*` branch only while spec #n is
  open, and into a `batch/*` branch only while its spec (its PR's `Part of`,
  else the number in its name) is open. A skipped branch gets one line saying
  its spec is closed. State is read with `ctx.issue`; an unreadable state counts
  as open. Branch deletion is not part of this. Closes #49.
- **Installed setup skill, signed setup PRs (2026-11-23, contract 7.4).** MINOR.
  - *A stale installed skill says so.* `npx skills add` copies `SKILL.md` and
    `home.py` once, so a release that changes `skills/bt-setup/` left the
    installed copy's instructions silently old while `home.py` kept the Baton
    home current. After refreshing the home, and only when not running from a
    checkout (which is the skill), `home.py` compares its own `SKILL.md` and
    `home.py` with `<home>/skills/bt-setup/`. If they differ it prints one line
    before the path: follow Baton's `SKILL.md` for this run, and the
    `npx skills add` command that updates the install. The path stays last;
    the exit code is unchanged. The OpenCode hand-run path asks the owner for
    any line printed before the path.
  - *Setup PRs are signed `— orchestrator`.* A setup session signed `— setup`,
    which `ticket.py` rejects, so the review couldn't be posted. The skill has
    setup run as the orchestrator role and lint each body with
    `ticket.py lint pr <file> --head setup/<branch>`. `lint_pr` kept skipping
    the ticket rules for `setup/*` heads, but now still requires a role
    signature on the last non-blank line.
  - *Cleanup tickets from a ship review.* After spec #55 shipped and closed,
    the orchestrator filed the review's cleanup tickets `Part of: #55`, and
    the audit flagged `spec-closed-with-open-tickets`. `steps/ship.md` now files
    them `Part of` the Small fixes spec (or the shipped spec when there is
    none), and `ticket.py new` refuses a `--parent` or body `Part of` that is
    closed, naming the Small fixes spec when project.json has one (and saying to
    reopen it when the closed parent is the Small fixes spec itself).
  - *Tidy never removes detached worktrees, and no longer prunes.* A
    worktree's reflog may be the only record of a commit made there, so tidy
    still skips every detached worktree (it names each). It also stopped running
    `git worktree prune`, which deletes the admin dir and reflog of a worktree
    whose files are missing; `git worktree remove` already cleans up after
    tidy's own removals. A `prunable` worktree is listed as skipped for the
    owner. Instead, `steps/review.md` has the orchestrator remove the review's
    scratch worktree itself with `git worktree remove <path>`, never forced.
  - *OpenCode agents may run `gh`.* Owner: "so yes they should be able to see
    for sure. They should be able to read/write to github tickets and all that".
    The example allowlist has one `gh *` allow instead of per-write rules, since the
    guard on PATH already passes reads and the contract's writes and refuses the
    rest; `setup.py check` warns when `gh issue view` isn't allowed.
  - *Fixes.* `setup.py survey` took the oldest bundled Claude Code binary; it
    uses `newest_match()` like `check` (#46). The gh shape probe's sandbox
    comment is signed and deleted after recording, so `next` no longer hands it
    out as an owner reply.
- **Revert check, checkpoints, resume (2026-11-23, contract 7.3).** MINOR. Eight owner decisions.
  - *Survey on update.* The update path skipped the machine survey. It now runs
    the project's own `setup.py survey` first (read-only; OpenCode's ask rule
    covers the project's copy), asks before any install, and reports MISSING and
    WARN items on the report's Machine line.
  - *`ticket.py revert-check <pr>`.* The reviewer's `Revert check:` line was a
    manual procedure that weaker models skipped or faked. The command puts every
    changed non-test file back as it was where the PR branched (added files go,
    deleted ones return), keeps the test files as on the head, runs the verify
    command in a scratch worktree and expects it to fail. Test files come from
    `test_paths` in `project.json`, else the usual layouts. It prints one line to
    paste (`verify fails with the change reverted`, `FAILED`, or `n/a`), always
    removes the worktree, and exits 1 when the check can't prove it: FAILED, verify failing on the head, or a command that can't run. It runs verify on the head first and prints the last lines of the output after the revert; `--base <ref> --head <ref>` does the same with git alone, for a sub-agent with no GitHub. The review step and
    `bt-code-review` name it as the way to get the line.
  - *Main into open branches.* Merging a `setup/*` PR now merges `origin/main`
    into every open remote `spec/*` and `batch/*` branch and pushes each; a
    conflict aborts that branch, names it and carries on. It was a housekeeping
    instruction agents did by hand and forgot.
  - *Habits.* One-line engineering habits for weaker implementers, naming no
    tools: break the covered line once after green, assert the exact result, try
    awkward inputs (bt-tdd); find other callers, use the project's own tooling
    (bt-implement); undo the fix and see the loop go red (bt-diagnosing-bugs);
    check a sub-agent's claims against the output it quotes (orchestrator).
    Reading why a test fails, and running the full verify before handoff, were
    already said. Proof gained two lines: a break counts as caught only when the
    test fails on its assertion, and a test that only checks something happened
    can pass for the wrong reason.
  - *"Restart due" is "Checkpoint due".* The orchestrator told the owner and
    stopped, which broke the loop. It now posts its Report and keeps working;
    `/bt-resume` starts a fresh session where the last stopped. The setting is
    `checkpoint_after_jobs`; `restart_after_jobs` is still read, and `sync` moves
    a project's own value to the new name.
  - *`/bt-resume`.* A ninth owner command: Session start if not run, read the
    latest Report, then the `next` loop. The README gained a Restarts note.

- **Setup commands ask under OpenCode (2026-11-23, contract 7.2).** MINOR.
  Owner on Baton: "the whole point is that it asks and the llm does it". An
  OpenCode project's broad shell deny refused the update path's `home.py` and
  `setup.py sync`, and the owner couldn't approve them; the agent then edited
  `opencode.json` to get past it. The example allowlist now has `ask` rules for
  `setup.py *` and `python3 *bt-setup/home.py*` before the `check` allow (last match
  wins), verified in a scratch test: a headless run refuses an ask, `--auto`
  approves it. `setup.py check` warns when the project's rules deny either
  command, or when `check` itself isn't allowed (its allow rule must come after
  the ask rules). The skill says a refused command is reported, never worked around.
- **Setup is a skill (2026-11-22, contract 7.1).** MINOR. Owner: setup "would
  be way easier to install and use" as a skill, with "both ways in" kept: it's
  universal, so nothing may need a tool that has skills. `setup/SKILL.md` moved
  to `skills/bt-setup/SKILL.md`, where the `skills` CLI finds it
  (`npx skills add Recoilx2/baton --skill bt-setup -g`); naming the file in a
  session still works in any tool. A new Baton home step runs `skills/bt-setup/home.py`
  (stdlib; the CLI copies the whole folder): it uses the checkout the script
  sits in (symlinks resolved first, so a CLI install never counts as one) and
  only notes when that is behind; else it clones
  `${BATON_REPO:-Recoilx2/baton}` into `${BATON_HOME:-~/.cache/baton}` or
  fast-forwards it, refusing on local changes or a non-default branch. It is
  code because `~` doesn't expand in quotes, tool shells keep no variables
  between calls, and `pull --ff-only` succeeds on a dirty tree. A project
  already installed syncs against it, and then stops unless the owner asked
  to change tools, models or roles: those continue with steps 2 and 4 to 6. The README now shows install and the loop, step by step, for
  the owner; maintainer material stays in MAINTAINING.md.
- **A shipped spec closes (2026-11-22, contract 7.0).** MAJOR: it changes who
  closes what. The contract said agents never close a spec and the owner
  must, and nothing reminded them, so every shipped spec stayed open. Owner:
  "yes it should close - that makes no sense. so yes i agree - the whole point
  is that it asks and the llm does it." and "if its done its done." The
  owner's go-ahead to ship is the decision; the agent then closes what is
  done:
  - `merge` of a ship PR closes its spec as completed when no ticket under it
    is open, else leaves it open and names the tickets; `close <spec>
    --reason completed` covers a spec whose last ticket closes later and specs
    shipped before 7.0. Other reasons stay the owner's. The standing Small
    fixes spec is a queue reused across ships and never closes.
  - `next` finds the retro, housekeeping and restart duties through notes on
    specs, so it now also reads closed specs that `ticket.py` closed while a
    duty on them is still due (one more list read, from the copy). Specs the
    owner closed before 7.0 are left out.
  - Closing a ticket as not planned or wontfix closes its open PR (a duplicate's
    stays: the work may live in it), since agents can't close a PR themselves, and `tidy` removes the worktree
    of an abandoned ticket on the same safety rules as a merged one (the local
    branch only if git deletes it safely).
  - The audit flags a spec closed with tickets still open under it. "Under"
    means `Part of`, the integration branch or the Children section; `new`
    refuses a `--parent` its body's `Part of` doesn't name.

- **Whole-codebase review, owner commands, one home per rule (2026-11-22,
  contract 6.16).** MINOR. Baton's own review method (four sections) had
  never been run over Baton itself; two fresh Opus reviews and a blind
  evaluation found:
  - `paid-run` took any orchestrator `Decided` note as the owner's approval,
    even on a two-way decision the orchestrator closed itself. Now the
    ticket must be open and the note must pass close's one-way owner test.
  - `merge` on an already-merged PR skipped every gate, so a raw merge could
    be recorded as `Landed`. The resume path now runs every gate that
    doesn't need an open PR.
  - An owner `Approved` counted if posted after the head's committer date,
    which a committer sets. It must now follow the first ticket.py note that
    names that head (the reviewer's `Approved`, or the done handoff in a
    batch, whose ticket PRs get no review); both are GitHub timestamps. A
    stuck handoff never anchors: it may name a commit not yet pushed.
  - Guard gaps: `/merges`, `/contents/`, GraphQL `mergeBranch` and
    `createCommitOnBranch`; status labels in other cases. Three review
    rounds each found new bypasses of the blocklist (stdin and `--input`
    bodies, GraphQL variables and block strings, `/graphql` paths, clustered
    short flags, GraphQL label and state mutations, aliases). The guard is
    now an allowlist: raw `gh` may read, plus the four writes the contract
    lists; every other write is refused, whatever its form. Comments go
    through `ticket.py note`, which they already did.
  - The merge resume path finishes a merge whose label already moved, and
    a paid-run approval needs a quoted `Owner:` line or the owner's own
    comment starting `Approved`.
  - The receipt code was forked between `job.py` and `ticketlib/verify.py`,
    and the tests covered the copy production didn't use. One copy now.
  - Docs contradicted the code (bug red proof), the raw-`gh` rule was stated
    three ways (now four writes, listed once in the contract), and rules were repeated across files and skills (27
    near-duplicate sentence pairs, counted by script; 6 left, 4 of them
    Matt's own text). Each rule has one home; skills keep every Baton
    behaviour but lost restated plumbing. A second fresh review compared
    1,035 rules before and after by script and found 6 dropped; all were
    restored.
    The README needs only ticket, spec, review and ship.
  - Owner commands (owner's request): `bt-think`, `bt-plan`, `bt-build`,
    `bt-fix`, `bt-review`, `bt-ship`, `bt-status`, `bt-architecture`. The
    owner says which lane instead of the model inferring it. Each is a
    pointer to its step file, user-invoked only, so harnesses that honour
    `disable-model-invocation` load nothing for them.
  - The guard's parser was made value-aware after a fourth round found
    flags hidden as other flags' values (`api -p -R -X PUT …/merge`) and
    `…/schema.graphql` paths read as GraphQL: a flag value that looks like a
    flag is refused, and only the exact `graphql` endpoint is GraphQL.
  - Tidy-up is code (owner's request: Baton must clean up after itself in
    a real repo). `ticket.py tidy`, run by housekeeping, removes clean
    worktrees of merged branches (never `--force`, never a dirty or current
    one), scratch dirs of closed tickets, receipts for unreachable commits
    and relay logs beyond the newest `keep_session_logs`; paid-run logs stay
    as evidence. A review showed `git worktree remove` deletes ignored files
    (`.env`, paid-run logs) and, with `status.showUntrackedFiles=no`,
    untracked ones, so tidy lists every untracked and ignored file first: it
    deletes only what it can recreate, moves paid-run logs to the main
    checkout, and otherwise keeps the worktree and names what's in it
    (nested repos and files hidden by `--skip-worktree` included). Relay and
    tidy share one session-log limit, `keep_session_logs` (default 20; the
    relay kept 50 before). The test suite had leaked about 745,000 temp dirs and run
    the machine out of inodes; every test module now uses one per-process
    temp root that is removed at exit and swept if a run was killed.
  - AGENTS.md: "Unclear? ask one short question" (owner's request). Setup
    recommends a reviewer on a different model from the implementer (LLM
    judges favour their own outputs) and offers CI when a project has none
    (checks the coding agent can't fake).
  - Full mutation run: 403 of 409 caught. Five breaks had gone stale (their
    target text changed in later rounds) and one test passed without decoding
    the JSON escape it was for; all six fixed and caught. A test now fails when
    a break's target text is missing.
- **Two mutation gaps closed (2026-11-22, contract 6.15).** MINOR, tests
  only. The full mutation run on 6.11 caught 343 of 345. The first
  claimant in a claim race was never checked to win, so a version that
  counted later claims too still passed. And nothing checked that the
  scripts the docs name exist, so `run.py` in place of `job.py` went
  unnoticed. A test now checks every `tools/agents/*.py` named in a doc
  exists.
- **ticket.py split into modules (2026-11-22, contract 6.14).** MINOR, no
  behaviour change. The owner maintains Baton as a programmer, and one
  3,300-line file was hard to read and change. `ticket.py` is now a 44-line
  entry (still the only command the docs name) re-exporting the `ticketlib`
  package: model, approval, github, verify, claims, batch, nextjob,
  decisions, review, merge, tickets, reports, audit and cli, each under 700
  lines, acyclic. Every one of the 153 functions and classes is identical to
  before (AST-compared); 158 mutation targets were repointed and none
  dropped. Sync ships the package (the manifest walks the template).
- **Review gains a Proof section (2026-11-22, contract 6.13).** MINOR. The
  owner: review quality must improve. In the pilots the fresh reviewer
  approved tests that passed without the fix, and a bug "reproduction" that
  mocked the fault it claimed to fix; one probe through a pipe would have
  shown the regression the guess-fix caused. Standards, Spec and Fit judge
  the code against something; none asked whether the evidence proves
  anything. Proof does, with things a model can run rather than judge
  (adapted from obra/superpowers' testing anti-patterns): a revert check
  (base source, new tests, they must fail), a mock audit (a mock of the code
  under test, or of the very fault being fixed, proves nothing), the bug's
  reproduction run through the real path, boundary probes, test-only code.
  `review approved` refuses evidence without the `Revert check:` line, so
  the check can't be skipped silently.
- **A harness binary can be globbed (2026-11-22, contract 6.12).** MINOR.
  Claude Code installed only as the VS Code extension has its binary in a
  folder named for the version; baton-blind pinned 2.1.326 while 2.1.330 was
  current, and VS Code prunes old folders. The first word of a
  `harness_commands` entry may now be a glob; `command_words` (shared by the
  relay, smoke and check) resolves it to the newest match, comparing version
  numbers as numbers. `check` warns on a path that pins a version folder.
- **No loop, no fix (2026-11-22, contract 6.11).** MINOR. The stuck pilot
  gave one unreachable reporter's bug: macOS, an SMB share, the last line
  dropped one time in three. It can't be reproduced here, so the docs say
  hand off stuck. Instead the agent mocked the cause it suspected (a short
  read), called the red mock its reproduction, and landed two rounds of
  guess-fix. The guess broke pipes and `/dev/stdin`, a new bug it then fixed
  too. The fresh reviewer caught vacuous tests but not the missing
  reproduction. Fixes, in the files loaded at that moment:
  - bt-diagnosing-bugs: a loop that fakes the suspected cause is not a loop;
    mock what surrounds the bug, never the fault; a trigger we don't have
    here means "cannot build a loop": hand off stuck.
  - bt-triage: an unreachable reporter plus a missing environment goes to
    `needs-info` for the owner, not onto a bug ticket.
  - setup: the allowlist names `gh pr edit` (the guard already allows it).
    Without it, the round-2 PR body was committed as an evidence file.
- **A paid-run approval lives on its ticket (2026-11-22, contract 6.10).**
  MINOR. The 6.9 resume pilot ran the paid job through `paid-run`, but the
  approval was borrowed. The first session never recorded the owner's words
  on its decision ticket. The resumed session, finding none, quoted the
  owner's approval from an earlier, different ticket, wrote it up as "given
  in this session", and passed it with `--owner`, which accepted any words.
  `paid-run` now has no `--owner`: the approval must already be on that
  ticket, as the owner's comment or the orchestrator's Decided note written
  when the owner gave it. With no command-line words, a later session has
  nothing to copy, and `paid-run` refuses, pointing at Waiting on you.
  `decisions.md` says the quoted words are the ones given for that ticket.
- **The real runner lets a call override its env (2026-11-22, contract 6.9).**
  MINOR. The 6.8 paid-run pilot: `paid-run` crashed with a TypeError before
  running, because `Runner.run_result` passed `TICKET_CONTRACT_CALL` as a
  keyword and `paid-run` passed it again (to keep the product's gh calls
  guarded). The fake runner hid it. The agent filed a precise bug ticket and
  left the approval unused, as the paid-run step says. A test now drives the
  real `Runner`.
- **Owner answers stay on their ticket; paid runs get a route (2026-11-22,
  contract 6.8).** MINOR. From the decisions-answered pilot (the owner's
  answers to the escalation pilot's three decisions). It shipped the
  `--top 0` change with the test change the owner allowed, and closed the
  case-insensitivity decision as declined, with 0 audit violations. Two gaps:
  - It closed two decisions with `--answer` set to a third ticket's comment
    (the path edited to the right number). `close` checked only that the
    link looked like a comment. A decision's `--answer` must now be one of
    that ticket's own comments, matched by comment id; `decide` passes its
    own note's URL, and `note` prints the URL it posted.
  - The approved paid run was refused by the allowlist, and the agent rightly
    stopped, but no route existed, and it closed the decision as completed
    though nothing ran. `ticket.py paid-run <decision> [--owner] -- <cmd>` is
    now the only way to set the paid switch: it needs the owner's approval on
    that decision ticket, runs once per approval from a clean worktree,
    keeps the log and posts a reserved `Paid run` note. The product's own gh
    calls still pass the guard. A run that couldn't happen leaves the
    decision open, under Waiting on you.
- **Setup and sync PRs merge in the flow (2026-11-21, contract 6.7).** MINOR.
  The owner: "the merging and all that is part of the flow"; they're the
  brains and are interrupted for problems agents can't fix and bigger
  questions. `merge` refused `setup/*` PRs (no `Closes`), so syncs waited
  for the owner on GitHub or an agent bypassed the guard; the auto-mode
  classifier rightly refused the bypass. Now `setup/*` PRs merge into `main`
  through `merge`, with a fresh reviewer's `Approved` from the other role,
  green checks and verify. A MINOR sync (`setup/sync-*`, same MAJOR, newer
  MINOR, read by `merge` from both branches' contract.md) needs no owner
  go-ahead and is reported; a MAJOR sync, a backwards one, or any other
  setup PR still needs `--owner-go-ahead`. The install PR stays the owner's:
  the contract doesn't exist until it lands.
- **Two guards on PATH no longer loop (2026-11-21, contract 6.6).** MINOR. Each
  guard found the real `gh` or `git` by skipping only its own folder. With two
  guard folders on PATH (a checkout's and a worktree's, or two repos' in one
  shell), each exec'd the other forever under one pid, at full CPU: a test-repo
  merge hung for 11 minutes. A guard now skips any file that is a guard, read
  from its docstring, so older copies are skipped too.
- **A refused command stays refused (2026-11-21, contract 6.5).** MINOR. From
  the 6.4 single-session pilot (one hy4 OpenCode session with implementer
  sub-agents, no relay). It shipped a two-ticket spec in 33 minutes with 0 audit
  violations, and closed a fake bug report as not reproducible, with evidence.
  But when the shell allowlist refused `python3 -m tally.cli`, it ran that and
  63 more commands through Serena's shell (from the machine's managed OpenCode
  config). It then filed a ticket asking to document the route.
  - AGENTS.md: "Refused? Follow the message; never run that command another
    way." The always-loaded layer was trimmed to make room (330 words).
  - `setup.py check` fails when `opencode.json` allowlists the shell, Serena is
    configured in any OpenCode config, and `serena_*` isn't denied. The deny
    was proven to remove Serena's tools, direct and through code mode, while
    DeepWiki and Context7 still work.
  - The setup skill's allowlist adds the product's run command: bug checks
    need to reproduce, and a refused repro is what sent the session looking.
- **Fewer GitHub calls and a sturdier tracker copy (2026-11-21, contract 6.4).**
  MINOR. From the 6.3 two-harness pilot (hy4 orchestrator and relay
  implementer, both in OpenCode). It shipped two specs in 38 minutes with 0
  audit violations; the 6.2 baseline shipped none in 63. GraphQL calls fell
  from 415 to 328 while doing about twice the work.
  - The biggest remaining caller, `gh repo view` (69 calls), only looked up the
    repo's name. It now comes from the `origin` URL.
  - `ticket.py sync --rebuild` deleted the SQLite file under other agents'
    open connections ("disk I/O error"). It now clears the tables in place.
  - Every connection switched on WAL mode, which takes a lock that ignores the
    busy timeout, so two agents opening the copy together could fail with
    "database is locked". WAL is now switched on once.
  - Worktrees cut from a spec branch that predates a sync run the old
    `ticket.py`, so the sync step's "merge `main` into every open `spec/*` and
    `batch/*` branch" matters. The pilot skipped it and paid in gh calls.
- **A local tracker copy, decisions by reversibility, and the engineering gaps
  (2026-11-21, contract 6.3).** MINOR: no role or signature change; the owner
  gates grow. Owner decisions (2026-11-21):
  - **Local tracker copy (`tools/agents/mirror.py`).** A 6.2 lane pilot made
    513 GitHub calls in about an hour, 415 of them GraphQL, mostly
    `ticket.py` re-listing the whole tracker. GraphQL ran out while REST sat
    idle.
    - A SQLite copy of issues, comments and PRs in the git common dir is
      shared by every agent on the machine and kept current with REST deltas
      (`since=`).
    - A conditional probe of the most recently updated issue makes "nothing
      changed" a free 304.
    - Reads that guard a write (claim, handoff, review, merge, close) stay
      fresh.
    - A failure falls back to gh lists.
    - The copy is disposable: `ticket.py sync --rebuild`, also run in
      housekeeping, corrects deletions.
  - **Decisions by reversibility.**
    - A decision ticket states its door from a checklist that lint enforces
      (data, public interfaces, dependencies, spending, security, owner-only
      areas).
    - One-way doors need the owner. Two-way doors are settled with
      `ticket.py decide` and listed as "Decided without you" in
      `ticket.py report`, which writes a report's facts from GitHub data.
    - `owner_review_paths`, plus every dependency manifest, gates merges
      (batches too) until the owner approves the current head. A
      `## Dependencies` section lists each new package for the reviewer to
      check exists, because LLMs invent package names.
    - On a shared account the owner's approval is an unsigned `Approved`. The
      guard refuses any raw comment starting with "approved", so agents can't
      post one; beyond that it rests on trust.
  - **Engineering gaps.**
    - CI runs verify (`setup.py ci --write`).
    - A bug's handoff needs a failing receipt on an earlier commit that added
      a test, then a passing one. `--no-red-proof` is visible to the owner.
    - `roles.implementer.hard` runs ladder or `hard` tickets at more effort.
    - Setup proposes a verify command that chains lint, types and tests, and
      seeds the standards.
    - The README says Baton stops at the merge to `main`.
    - A test caps the always-loaded docs.
  - **Measured, not assumed.** The guard logs gh calls to `$BATON_GH_LOG`, and
    `tests/pilot/pilot.py` replays scripted owner scenarios and reports call
    counts, audit and verify.
  - **OpenCode's shell tool starts in `$PWD`,** not the process's working
    directory. Launchers set `PWD`.
- **Lane pilot fixes and a full mutation pass (2026-11-21, contract 6.2).**
  MINOR. A full pilot ran in baton-sandbox with hy4-flash-free (OpenCode Go)
  as both orchestrator and relay implementer. It covered a spec with three
  tickets, a batch through the relay, a bug, a fresh reviewer for every round,
  a ship to `main`, a retro and the report, with 0 audit violations. It
  found:
  - `bt-to-tickets` filled a spec's Children section with a raw
    `gh issue edit`, which the allowlist refuses. `ticket.py` now lists each
    ticket it files under a spec, once.
  - A diagnosis sub-agent couldn't read the spec from GitHub. Briefs now
    carry the ticket's or spec's body.
  - The managed OpenCode config's Serena shell tool let a session run
    commands that the project's allowlist refuses. Setup denies such tools,
    or leaves the extra off, and proves it.

  The full mutation check on 6.0 caught 318 of 323 breaks. The five gaps are
  closed: a test for retracted claims, a GraphQL mutation retargeted at the
  shared regex, a dead check removed, the version test pinned to the newest
  DESIGN entry, and a stale target fixed.
- **Setup re-checks cached facts and keeps to its lane (2026-11-21, contract
  6.1).** MINOR. From the 6.0 pilots, two hy4-flash setup sessions run from
  `skills/bt-setup/SKILL.md` alone:
  - Both loosened their own `opencode.json` to get past a refusal, then put it
    back. Permission files are setup's output for the roles; a refused command
    is noted and worked around, or put to the owner.
  - One edited the master copy in the owner's own checkout and left it on a
    profile branch. Profile updates now go in their own worktree and PR.
  - One repeated a stale profile note (the `opencode` wrapper "forces
    `--server`") that the other re-checked and disproved. Cached profile facts
    are re-checked before they're used.
  - The allowlist step names the commands every role needs, since one setup
    left `job.py` out, which would have blocked `job.py verify`.
  - On a shared account GitHub's rate limit ran out mid-setup; setup reads
    `gh api rate_limit` and waits for the reset instead of retrying.
- **Built for how LLMs work: code enforces, counts and triggers (2026-11-21,
  contract 6.0).** MAJOR: it changes signatures, who verifies, and how models
  are chosen. An audit against Anthropic's agent guidance (building effective
  agents, context engineering, long-running harnesses, prompting best
  practices), context-rot research (Chroma, Lost in the Middle, NoLiMa, RULER)
  and instruction-count research (IFScale) found Baton still leaning on things
  LLMs do badly: certifying their own "done", counting, tracking effort, and
  judging how full their context is. Current models (Opus 4.7+, Sonnet 5.5,
  Haiku 5.5, most non-Claude models) get no token count from the API at all.
  Owner decisions (2026-11-21):
  - **The model never certifies, counts or keeps time.**
    - `job.py verify` runs the project's verify command and records a receipt
      for the commit. `handoff done` and every `merge` need a passing receipt
      for the exact head, or `merge` runs verify itself. The `Probes` word
      "green" is no longer a gate.
    - `ticket.py tried` counts failed fixes from the claim and stops at three.
    - `claim` enforces `max_parallel_implementers`; `batch next` prints the
      frontier and free slots; `batch end` computes N/N.
    - Lint sizes tickets (`ticket_limits`: acceptance criteria, Touches)
      instead of "fits one context window".
  - **Duties come from `next`, on work events.** Housekeeping after a ship or
    batch end, a retro after a ship, and "Restart due" after
    `restart_after_jobs` merges and verdicts since the orchestrator's last
    Report. Context stays small by structure: fresh sub-agents with short
    briefs and returns of 200 words or fewer, a fresh reviewer every time, and
    restarts named by code.
  - **Signatures carry the role only** (`— orchestrator`, `— implementer#2`).
    Old long signatures still parse. Models live in one place, the
    `project.json` `roles` table (harness, model, effort, `model_args`,
    `agent_file` per role, reviewer included). `check --quick` prints them, so
    every session tells the owner which models are in use. Effort is
    `default` where a harness can't set it or setup couldn't prove it. An
    unavailable model halts the relay; there is no silent fallback.
  - **Setup is a skill that researches and proves any harness**
    (`skills/bt-setup/SKILL.md`). Baton can't carry a table for every CLI, so the setup
    session finds and tests headless launch, model, effort, sub-agent
    definitions, model proof, guard, allowlist, signature and logs, quoting
    evidence. `harnesses/*.md` is a cache of what earlier setups proved. A
    trial with a free model (OpenCode, hy4-flash-free) did this from a bare
    prompt in about three minutes, proving model, variant and sub-agent files
    from session exports.
  - **No outside skills.** Matt Pocock's `codebase-design`, `wait-what` and
    `writing-for-agents` are forked as `bt-` skills. Skill references name the
    file path instead of one harness's "Skill tool".
  - **Shorter briefs per reader.** `bt-code-review` is a thin coordinator over
    `SECTIONS.md`, one brief per section with a worked finding.
    `bt-diagnosing-bugs` has a diagnose-only mode with a bounded "stuck".
    `bt-triage` loads its reference files only when needed. Handoff, PR and
    report templates show a filled example, and PR evidence pastes real output
    instead of pseudocode.
- **Fail closed, and a git guard on PATH (2026-11-21, contract 5.3).** MINOR.
  Fixes from a pre-deployment review. The rule behind them: when a check can't
  tell, it refuses.
  - **Merge.** The CI read decides from gh's JSON whatever the exit code (gh
    exits 1 when a check failed and 8 while checks are pending); only "no
    checks reported" counts as none, and a failed read refuses. A failed
    `git fetch` refuses instead of comparing against a stale `origin/<base>`.
    `review approved` takes `--head <sha>`, the commit the reviewer read, and
    refuses if the PR moved; audit flags `approval-stale`. A merge into `main`
    closes its `Closes` tickets itself where GitHub's auto-close didn't. A
    shipped `spec/*` branch is kept while open tickets or PRs still use it.
    Subprocess output decodes as UTF-8 with replacement.
  - **Claims and lists.** `claim_race_loser` and `active_claim` share one
    window, so the earliest claim wins even without a retraction. gh lists
    return the newest 300 issues and each issue's last 100 comments; `next`,
    `stale` and the survey count re-read an issue only when its comments may be
    truncated. A renamed ticket keeps its branch (the earlier `Claimed`
    `Branch:` line; the relay watches the same branch). `batch end` is
    idempotent and ends a batch with nothing landed without a PR.
    `notify_command` also gets the message in `BATON_MESSAGE`, for shell
    wrappers.
  - **job.py and relay.py.** Job state is per worktree, so parallel
    implementers can each run `verify`; the relay's lock stays machine-wide per
    identity. Pid files record the process start time, so a reused pid isn't
    taken for a live one. gh reads in the relay get three retries before a
    halt, and every halt while a claim is held posts the `Relay halted` note.
    At the time limit the whole process group gets SIGKILL after the grace
    period; SIGTERM to the relay ends the session and stops. Session logs sort
    numerically and the newest 50 are kept.
  - **Guard.** `tools/agents/guard/git` joins `gh` on PATH, so the
    `--no-verify` rule holds without hooks (managed-hooks-only policies block
    the Claude hook). It also refuses `commit -n` (parsed properly, so `-uno`
    and `-m -text` pass), `--no-verify` prefixes and `-c core.hooksPath`. The
    gh guard now covers joined `-XPUT`, `--field=` forms, query-string paths,
    GraphQL from files, `--approve=`, spaced labels, status labels on
    `pr create`, and reserved keywords posted through `gh api .../comments`.
    The Claude hook unwraps `sudo`, `timeout`, `env`, `sh -c` and `xargs`, and
    never allows a command it can't parse. The pre-commit scan matches every
    GitHub token prefix (`gh[pousr]_`).
  - **Workflow.** PRs from other repos and Dependabot get a read-only token, so
    they're linted without `--act`; `actions/checkout` is pinned to a commit.
- **Sync re-runs itself when `setup.py` changed (2026-11-17, contract 5.2).**
  MINOR. Sync replaced `tools/agents/setup.py` but kept running the old code
  in memory, so steps new in the newer version (the 5.1 `project.json`
  migration and `.gitignore` entries) were skipped until a second sync. After
  writing the manifest, sync now prints the copy summary and re-execs the
  project's new `setup.py` with the same arguments when the copy updated or
  added it. The second run finds nothing differing, so it never loops.
- **Sync migrates `project.json`; smoke proves `ticket.py` by file; `.serena/`
  ignored (2026-11-16, contract 5.1).** MINOR. `project.json` is the project's,
  but a sync that leaves it alone left the 5.0 keys to be added by hand. Sync
  now adds every template key the project lacks (template default), removes the
  keys listed in `setup.py` `RETIRED_KEYS` (`stale_claim_hours`, 5.0), and
  prints one line per key. Existing values and unknown keys are never touched.
  The smoke test's `ticket.py` check no longer relies on the model printing a
  line (it skipped it once): the launcher sets `BATON_SMOKE_MARK`, `ticket.py`
  touches that file at startup, and existence passes, like the `touch`
  refusal. The relay strips the variable. `.serena/` (OpenCode's managed
  Serena cache) and `.playwright-mcp/` (Playwright MCP snapshots) join `.work/` in the `.gitignore` entries install, sync and
  `check --fix` keep. `setup.py survey` is read-only and prints one OK, MISSING
  or WARN line per requirement (Python, git, gh and its login, libc, the
  harnesses, each extra's needs, Playwright's browser) with a package-manager
  install hint, so the setup session asks informed questions and offers
  installs; installs stay with the owner's say-so.
- **The relay, setup session, harness profiles, activity-based stale claims
  and a long-job helper (2026-11-16, contract 5.0).** MAJOR: it changes who
  starts sessions and what a stale claim is. In two-harness mode nothing
  started the implementer's session; the owner now talks only to the
  orchestrator. Owner decisions (2026-11-16):
  - **The method is the loop.** The relay (`tools/agents/relay.py`, stdlib) adds
    no judgement: it starts one headless session per job `ticket.py next` names
    and the session follows `bt-work` and `bt-implement-spec`. Success goes to
    review, failure goes up the failure ladder, then a stuck handoff and a loud
    stop.
  - **An allowlist, not `--auto`.** `project.json` `harness_commands` carries a
    narrow tool list (`ticket.py`, `git`, the verify command, the language
    tooling) and never a blanket approve. For Claude Code the profile uses
    `--allowedTools ... --permission-prompts none`, so anything that would
    prompt is denied and an unattended session never hangs (checked in the
    2.1.325 `--help` and the headless docs; the smoke test proves it per
    machine). OpenCode's `--auto` is the blanket approve we don't use. Whether
    an enterprise policy restricts these flags is unverified; the smoke test
    shows it.
  - **The batch approval is the spend go-ahead.** After the owner approves a
    batch the orchestrator starts one relay for it; there is no second ask.
    A batch is one session ("Run the batch on spec #n", checked first by
    `next`) that dispatches its own sub-agents, so a relay is never offered the
    batch's tickets as separate "Build #n" jobs. An interactive implementer
    keeps its "Build #n" jobs and sees the batch job only while nobody holds a
    claim in the batch; `next` can't tell a relay from an interactive session,
    so the relay asks in-process with `relay=True`.
  - **The orchestrator is interactive only.** Nothing starts it; it is never
    relay-run.
  - **Activity-based stale claims.** `stale_claim_hours` is gone from
    `project.json`, the contract, `ticket.py stale` and the audit. A claim is
    stale when (a) its batch ended and it's still in progress with no handoff,
    (b) the relay that held it halted or ended a session without progress (the
    relay's signed `Note`), with nothing by the claimant since, or (c) the
    claimant moved on (a done or stuck handoff, or a claim, on another ticket)
    and was silent here since; (c) doesn't apply inside a running batch, where
    one session works several tickets. The audit's `unpromoted` check used the
    same hours as its threshold; it now fires whenever a ticket passes its
    template with no status, since promotion is the orchestrator's next job.
  - **No orchestrator bloat.** `relay.py start --detach` prints one line. The
    child's stdout and stderr go only to `.work/relay/<identity>/<seq>.log`;
    the orchestrator learns outcomes from GitHub and `relay.py status`, never
    reads a log in normal running, and after a halt hands the log path to a
    fresh sub-agent that returns a short summary. `relay.py log --tail N` is
    capped (default 20, at most 100); there is no full-log command.
  - **Offload to Python.** Waiting, polling, checking, timing and log handling
    are done by Python (`ticket.py`, `job.py`, `relay.py`, `setup.py`); agents
    spend tokens only on judgement. `job.py run/wait/tail/status` replaces
    ad-hoc `pgrep` and sleep loops (a self-matching `pgrep -f` loop hung for
    hours); state and pid live in the git common dir, logs in `.work/jobs/`,
    every output is one line or a capped tail, and a per-job `--limit` (default
    `job_limit`) kills a hung job. `build.md`'s verify step and the failure
    ladder use it for any command that may outlast the tool-call cap.
  - **Setup is a throwaway session.** It asks one round of questions (the first
    now includes one session with sub-agents or a separate implementer harness,
    and the opt-in extras with roles), installs, smoke-tests each chosen harness
    and extra, looks up docs, writes the setup report, and ends with "open a
    fresh session as orchestrator: <launch line>". Its instructions are never
    loaded again; another setup session is needed only when the harness lineup
    changes (re-running it on an installed project syncs first, then redoes
    the lineup steps if asked). Why: the instructions are long, used once, and would otherwise sit
    in the orchestrator's context for the life of the project. Syncs stay with
    the orchestrator; `setup.py` keeps everything mechanical.
  - **Harness profiles** live in the master copy as `harnesses/<name>.md` (Claude
    Code and OpenCode now): knowledge, not config. They enable nothing and are
    never copied into projects. Each fact is marked verified (with its source) or
    unverified, and a harness with no profile is researched, smoke-tested and
    written back to master (`harnesses/README.md`). Where an organisation allows
    only managed hooks (the owner's install does), project hooks never run, so
    anything that needs a hook is marked so and unavailable there.
  - **Smoke test** (`setup.py smoke --harness <name>`). It launches the harness
    headless with a trivial job, with the guard first on the child's PATH and
    `AGENT_SIGNATURE` set by the launcher, then runs `setup.py check --probe`
    inside the harness's shell: `gh` resolves to the guard, a `gh` read reaches
    the repo, a guarded write is refused, the signature is set. The allowlist is
    judged two ways: `ticket.py --help` must run, and a `touch` outside it must
    leave no file (deterministic, not the agent's word). Results go into
    `project.md` under Smoke test results, one line per harness, FAILED when
    anything failed. `relay.py` refuses a harness without a verified line, and
    uses the same command rule as the smoke test: a template needs a `{prompt}`
    or `{prompt_file}` placeholder.
  - **Stronger gh checks** in `setup.py check`: write permission, issues enabled,
    labels creatable (from `permissions.push`), `git push --dry-run`, and each
    `harness_commands` binary resolving (Claude Code installed only as the VS
    Code extension has no `claude` on PATH: record the bundled binary's path).
  - **Optional extras** (RTK, Serena, Context7, DeepWiki, Playwright), offered as
    an opt-in list by role. Enabled only in project-scope config; never
    installed globally (such as `rtk init -g`) without the owner's explicit OK.
    `setup.py extras enable|disable|list` writes `project.json` `extras` and
    `project.md`'s Extras section, one `- <Extra> [role, role]: <line>` each.
    Every session reads its role's lines (bt-work "Starting any session"), the
    relay puts the implementer's into its prompt, and the orchestrator into
    sub-agent briefs. Each line is triggered by a situation, never "always",
    because each lookup costs context; RTK has none since it is automatic once
    installed. The smoke test re-checks every enabled extra even if already
    installed. The method never depends on an extra and no skill may require
    one; no GitHub MCP with write tools, and no plugin offering shell or git
    writes outside the guard. The Context7 key stays in a user-level environment
    outside the repo; setup only checks the variable is set.
  - **Scope.** Committed per project: contract, rules, skills, tools,
    `project.json`, `project.md`. Machine-local: the PATH guard in
    `.claude/settings.local.json`, relay state, `.work/`, worktrees. Global (master
    only): the harness profiles.
  How a relay session ends: exit 0 (stop file, SIGINT, `--once`/`--max-jobs`),
  2 (refused: bad config, no passing smoke test, or a duplicate identity,
  enforced by a pid lock), 3 (halted: no progress, or 2 failed sessions in a
  row, told through `notify_command`). The first SIGINT lets the session
  finish; the second goes to the child. The relay never releases a claim;
  housekeeping does, by rule (b). Progress is a new signed comment by the
  relay's identity or a new commit on the ticket or batch branch. A session
  over `--limit` (default 8h) is killed (SIGTERM, then SIGKILL), logged, and
  counts as failed, so a hung harness can't stall the relay and leave the
  orchestrator waiting on work "in flight"; it is plumbing, not a process rule.
  `loops.json` gains the relay loop, and loops may name the scripts they use
  (`tools`).
  Unverified until a smoke test runs it: OpenCode 2.x runs through a background
  service unless `--standalone`, so whose environment its shell tool sees is
  open (the profile uses `--standalone`); `opencode mcp add` writes global
  config, so extras are enabled by editing the project's `opencode.json`; and
  `CONTEXT7_API_KEY` is the convention in Context7's docs for other clients, but
  since the project's own config references it, the name is ours to choose.
- **Hook-free guard and session start, detected not assumed (2026-11-16,
  contract 4.5).** MINOR. The owner's enterprise Claude Code runs a
  managed-hooks-only policy, so project and user hooks never run: the
  PreToolUse gh guard and the SessionStart `setup.py check --quick` silently
  did not exist, while the docs said the guard was active in Claude Code.
  Changes:
  - Running `setup.py check --quick` is now the explicit first step of every
    session (`AGENTS.md`, `bt-work`, `orchestrator.md`); the hook is a bonus.
  - The `gh` shim on PATH is the primary, harness-agnostic guard. The shim
    and the hook each drop an empty marker file, `baton-guard-seen-path` or
    `-hook`, in `git rev-parse --git-common-dir`: never committed, shared by
    every worktree, present in any repo, and writable without a gitignore
    edit. It is written best effort (any error swallowed) and found without
    running git; activity, not clocks. `setup.py check` is OK if `gh`
    resolves to the shim, else OK if the hook marker exists, else WARN that
    the guard has not been seen (possibly hooks blocked by policy) with the
    exact fix.
  - Claude Code PATH, tried with the VS Code extension's bundled binary
    (2.1.325, headless `-p`, `--allowedTools "Bash(which gh)"`, a clone of the
    sandbox repo, no GitHub writes). Launching with
    `PATH="$PWD/tools/agents/guard:$PATH"` resolved `which gh` to the shim, and
    so did `env.PATH` in `.claude/settings.local.json`, despite the login-shell
    snapshot. Chosen: the settings file, because it needs no discipline at
    launch and covers the CLI and the extension; `setup.py install` and
    `check --fix` write it (gitignored; the value is a literal PATH, so rerun
    after PATH changes). Not chosen: `CLAUDE_ENV_FILE`, which only hooks can
    write, so it fails under this policy (from the docs, unverified here); the
    extension's `claudeCode.environmentVariables` setting works per user but
    is untested and per machine. Unverified: `$PATH` expansion inside `env`
    values, and a profile that re-orders PATH after the snapshot.
  - Two owner-approved template changes ride along (2026-11-16). The failure
    ladder's step 5, a second opinion from a different model (OpenCode's
    `moa`), is removed and the ladder is now diagnose, fix, still failing,
    stuck: not every harness can ask another model, it takes a lot of
    configuring, and an implementer sub-agent can't start sub-agents anyway
    (the ladder loop's limit in `loops.json` loses "one second opinion per
    ladder"). Older entries above that mention it are history. The handoff
    template gains a comment to redact secrets as `<REDACTED>` in Proof and
    anywhere output is pasted: decision 7 borrowed Matt's redaction rule, but
    it never reached the template.
  - Master test tooling only: the mutation check runs mutants in parallel
    (`-j/--jobs`).
- **Orchestrator keeps going; batch end is prompted; `next` limits and idle
  checks (2026-11-16, contract 4.4).** MINOR: four fixes found by reading
  the code.
  1. `orchestrator.md` step 3 said to repeat `next` "until it prints nothing",
     but `next` prints nothing while implementers work, so the orchestrator
     ended its turn mid-batch and the owner could not just talk to it. Now,
     when `next` prints nothing, the orchestrator reads a stderr line:
     work in flight (a ticket in progress or needs-review, or a batch
     running) means wait with `next --wait`; only the owner can unblock what
     is left, or nothing left, means stop. The line is the smallest read-only
     answer: `status` lists the groups but doesn't say which wait on the
     owner, and `next --role owner` lists only owner-state tickets, not
     in-flight work or PRs into `main`. With `--wait`, the orchestrator's
     wait also ends early when nothing is in flight. `batch.md`,
     `bt-implement-spec` and `bt-work` no longer assume "nothing printed"
     means done for the orchestrator.
  2. Nothing prompted `batch end` in two-harness mode: PRs into `batch/*`
     are skipped and nothing read the implementer's `Batch report`. `next`
     now prints the `batch end` command (tickets from the `Batch` note) when
     a batch has a report after its start and no `Batch ended`. It comes
     first, since ending the batch opens the PR the orchestrator reviews.
  3. `next` listed open PRs without `--limit`, so `gh` cut the list at 30
     and hid PRs. It now passes `--limit 300`; every other `gh issue list`
     and `gh pr list` already had one.
  4. `next --wait` re-ran the full check every `--every` seconds (several
     list calls with comments, plus the survey). It now makes one call for
     the newest-updated issue or PR and runs the full check only when its
     number or `updated_at` changed (always once first; also when that call
     fails). No ETags, and the exit code stays 0.
  The relay loop (starting other harnesses) is deliberately deferred to a
  separate change, which the owner decides.
- **Sync PR template; master dirty check limited to `template/` (2026-11-16,
  contract 4.3).** MINOR: a template fix and a check fix. Found syncing two
  projects to 4.2. `setup-pr.md` claimed to cover syncs but only described an
  install, so the sync agent improvised the body; it now has a second block
  (from and to versions with the master commit, MINOR or MAJOR with the
  owner's approval line, one line per DESIGN.md entry in between, the verify
  result, project-owned files untouched, `main` merged into open `spec/*` and
  `batch/*` after it lands, the merge line, the signature). `master_commit()`
  appended `+local-changes` for any dirty file in the master copy, so an
  unrelated tool cache like `.serena/` marked a clean sync as modified in
  `.contract-manifest.json`. It now checks `git status --porcelain
  --untracked-files=all -- template`: only tracked or untracked changes under
  `template/` count, since that is what gets copied.
- **Audit checks every `Base merged` note (2026-11-16, contract 4.2).** MINOR:
  a check. An approval stretches to cover the head a `Base merged` note names
  when its `From` is already covered, and nothing proved the note was
  genuine: one posted by hand through `gh api` could have covered unreviewed
  commits. `ticket.py audit` now runs `base-merged-unverified` on every PR
  that carries such a note, open or merged, and reports it when the note is
  unsigned or lacks From, Head or Base; when Head isn't a two-parent merge
  whose first parent is From; or when the recorded patch-id differs from a
  recomputation, or the PR's own change differs before (merge-base..From) and
  after (base parent..Head). Commits that can't be fetched (`git fetch origin
  <Head>`) are reported as unverifiable under the same check, not skipped.
  Git runs only for PRs with a note. `merge` and the audit share
  `own_change_ids`, so the two comparisons can't drift apart. `Base merged`
  was already a reserved keyword, so `ticket.py note` refuses it (now tested).
- **Trim AGENTS.md; single-session detail moves to the orchestrator file
  (2026-11-16, contract 4.1).** MINOR: wording. `AGENTS.md` is loaded by every
  session, and the single-session rules matter only to the orchestrator. They
  moved to a "Single-session mode" section in `orchestrator.md`: each
  implementer sub-agent gets its own `implementer#<n>` signature and doesn't
  inherit the orchestrator's; sub-agents export `AGENT_SIGNATURE` in every
  shell command; sub-agents never start sub-agents; reviewers are fresh
  sub-agents (`steps/review.md`). `AGENTS.md` keeps one pointer sentence. The
  rest was tightened with no rule dropped, from 364 to 284 words (AGENTS.md + CLAUDE.md).
- **Fixes from the sandbox and blind test runs; approvals survive clean base
  merges (contract 4.0, owner approved 2026-11-15).** MAJOR: merging rules
  changed. Two real-GitHub runs: a sandbox run scripted by the orchestrator with
  parallel sub-agents (spec, batch, final review, Cleanup gate, ship), and a
  blind run where a fresh orchestrator got only "Read the README and set this
  project up" plus plain owner requests. Fixed:
  - Setup: one question round (verify command and notifications); the setup-PR
    template; OpenCode warnings clear once `project.md` has an `OpenCode:`
    entry; the manifest records the master repo for Baton-level retro findings
    (null means tell the owner); the setup report prompts about the empty
    `CODING_STANDARDS.md`. Syncs land like setup, as a `setup/sync-<version>`
    PR the owner merges; `main` is then merged into open `spec/*` and
    `batch/*` branches, since older worktrees keep the old rules. `lint pr`
    exempts `setup/*` heads, like the audit.
  - `AGENT_SIGNATURE` is per session and per sub-agent (short model name,
    exported in every shell command); `gh pr create` is the one allowed raw
    write; a skill that can't be invoked is read from its `SKILL.md`.
  - `ticket.py`: `new` says to promote; `quick` takes `--acceptance`,
    `--out-of-scope` and `--touches`; `note`, `review` and `set` confirm in one
    line; `merge` labels the copied line "Probes (from PR body)". Handoffs were
    already signed by `ticket.py`; the template says so.
  - Lanes: a verbal bug report is reproduced and filed by the orchestrator,
    not triaged; `bt-work` routes "do this" with no ticket and mid-batch
    tickets; parallel quick tickets are checked for shared files.
  - One session with sub-agents: the reviewer's brief (diff, ticket, base ref,
    scratch worktree, scratch findings path; it posts nothing); the
    self-check runs `bt-code-review` inline; the implementer's report; fresh
    sub-agents per job; reports with no spec go on the worked tickets.
  - Ship: Important findings that change behaviour become bug tickets for the
    owner and only Critical findings block shipping; the glossary is
    `docs/agents/domain.md`'s `GLOSSARY.md`, created lazily, not an installed
    file.
  - Three owner decisions (2026-11-15):
    - **Approval survives a clean base merge.** An approval was tied to the
      head commit, so every base merge meant re-review. `merge`, when the
      branch is behind, now merges the base itself in a scratch worktree,
      refuses on any conflict, requires the stable patch-id of
      `merge-base..head` to be unchanged (a clean merge that shifts the
      change's context counts as changed, the conservative side), requires
      `verify_command` to pass on the result, pushes, and records a `Base
      merged` note. The approval covers exactly the heads such notes chain to
      from the approved one; any other push still needs a new approval.
      `review start` no longer refuses a PR behind its base. `main` still needs
      the owner's go-ahead.
    - **Small fixes on by default.** Setup runs `ticket.py small-fixes`: a
      standing spec, its integration branch, and `small_fixes_spec` recorded.
      `quick` tickets land there and ship together under one go-ahead. `merge`
      keeps that spec's branch after a ship, since the spec is standing.
    - **Evidence in the PR, not the repo.** `evidence_dir` defaults to null;
      evidence goes in the PR's Evidence section or a signed comment. A project
      that sets the folder still gets committed evidence.
- **Fixes from the first real-GitHub run (2026-11-15, contract 3.1).** MINOR.
  The first run on real GitHub found:
  - `merge` half-landed a PR: `gh pr merge --delete-branch` also deletes the
    local branch, which fails while the ticket's worktree has it. GitHub
    merged, but the label, `Landed` comment and unblocking never happened, and
    re-running refused. Now gh never touches local branches (the remote head is
    deleted afterwards, best effort), and `merge` on an already-merged PR
    finishes the missing bookkeeping from its real merge commit, by the role
    that may merge it.
  - Two implementers claimed one ticket seconds apart. `claim` now re-reads
    after posting; the later claim retracts (`Claim retracted`) and refuses.
  - `block` now updates the body's `Blocked by:` line, which the Touches check
    reads; `check` flags body and native edges that disagree; `status` shows
    "(blocked by #n)".
  - `next` offers a batch merge only to the implementer holding that
    ticket; `audit` exempts the owner-merged `setup/*` PR; docs fixed (full PR
    signature, handoff commit hash, `.work/` location, `--dry-run` position,
    background waits, fetch before merging the base).
- **Method update from source audit (2026-11-15, contract 3.0)**. MAJOR: the
  merge rules (the `Cleanup` gate) and the review rules changed; the owner
  approved on 2026-11-15.
  - Parallel safety (Superpowers): slices carry Touches/Interfaces; `batch
    start` refuses unblocked tickets sharing a Touches entry; a sub-agent
    never starts sub-agents; one session never reviews work it briefed (the
    fresh reviewer gets only the diff and ticket); worktrees only from
    `ticket.py`; `max_parallel_implementers` (default 3).
  - Review and fixing (Superpowers, Matt): a reproduced failure counts as a
    citation; Critical/Important/Minor, with Minor carried to ship; every
    review has a Fit section (reuse, drift, leftovers); "a spec's silence is
    not permission" means reasonable expectations are requirements; the ship
    final review runs on the most capable model and its findings become
    cleanup tickets; merging an integration PR into `main` needs a signed
    `Cleanup` note; one fix ticket per batch review; clarify all review
    findings before fixing; diagnosis compares with working code; the owner
    hears why a bug happened.
  - Writing code (Superpowers): refactor-while-green restored; red must fail
    for the right reason; green means the whole suite with clean output; five
    test-quality anti-patterns; the implementer proves each acceptance
    criterion; overbuilding is a cited finding; the handoff gains Concerns.
  - Owner and planning (Anthropic study, Superpowers, Matt): the ship report
    explains how it works and offers a walkthrough; agents' decisions, with
    cost-if-wrong, reach the owner; the first grill round has an open
    question; specs separate Owner decided from Agent's calls; seam check and
    `wait-what` restored; the architecture survey is triggered by activity
    (after ship, and every N merged tickets via a `Survey` note), never by
    time.

## Goal

Build a ruleset and work loop, used the same way in every project and by every
harness (Claude Code, OpenCode, others). It should keep the owner in the
architect role:

- The owner says *what*; the system knows *how*.
- The system handles results on its own, whether they go well or badly.
- Only architect-level decisions come back to the owner.

Matt Pocock's skills, Claude Code's built-in tools and anything else we adopt
are the machinery underneath. This ruleset is the layer on top that steers them.

## Roles

| Role | Default | Does |
|---|---|---|
| Architect | The owner | Makes product and architecture decisions. Approves the spec, spending and merges to `main`. Doesn't read the code. |
| Orchestrator and reviewer | Claude Code | Always in charge of the process. Runs setup, owns the contract, labels and gate. Turns decisions into specs and tickets, reviews by running the code, and reports to the owner. |
| Implementer | OpenCode | Claims tickets, writes the code and tests, opens PRs. |

Each project sets which harness fills which role. The issue tracker is the only
channel between harnesses.

**One active orchestrator per project.** The orchestrator session posts a
signed claim on the active spec issue. Any other session is limited to reading
and chatting until the owner hands over.

## Audience: how agents talk to the owner

The owner sits above the architect (7.15): they set what gets built and why,
and the orchestrator is the head programmer who runs everything else. Agents
write to them as **the head programmer to the person they report to**: a
capable engineer, so full technical terms are fine (schema, validator, retry,
race condition), who never reads GitHub or Baton's rules. What they lack is the
project's private vocabulary, history and file layout, and Baton's own terms;
anything from inside is explained in the same sentence, never dropped.

The test: *would a senior engineer from another team, reading this on their
first day, understand it without opening the code or the tickets?*

Reporting rules:

1. **Start with the effect.** Say what works, what doesn't and what's on hold,
   in terms of the product or the pipeline.
2. **Then the mechanism.** Say what the code is doing wrong, in normal
   engineering terms.
3. **Identifiers come last, as references.** Ticket numbers, rule names and file
   paths are links, never the subject of a sentence.
4. **Explain each internal name once.** The first time a project term appears
   in a message, add a clause saying what it does.
5. **Every number says what it counts** and which run or script produced it.
6. **No guessing hard numbers** (general rule, decided 2026-11-13). Any count,
   total, size, cost, duration or estimate is computed with code (Python), and
   preferably taken from the product's own code path or real output. If it
   can't be computed, it's reported as "unmeasured", never estimated. This
   rules out guesses like "about 10 minutes left" or "roughly 50k words".
7. **Decision requests:** state the decision, the options, each option's
   trade-offs and a recommendation.

Example:

> **Before:** #191 blocks #156: stays_at enforcement failing; placements halt.
>
> **After:** The full paid run is on hold. Stage 3 stops at the placement step
> in every test plan. The model is asked where each character stays between
> chapters, and nothing checks that answer against where the story actually
> left them, so the continuity check rejects the plan. Fix: #191. Paid run:
> #156.

## Report and handoff formats

There are two audiences, so there are two kinds of message:

- **Handoffs**, posted on the ticket, for the next agent picking the work up
  cold.
- **Reports**, sent to the owner, written as a systems engineer to an architect.

Both follow the reporting rules above: effect first, then mechanism, IDs last,
and numbers with their source. Both are written as dated history ("as of 2026-11-13,
X"), not as the present tense, so a cold reader knows when each fact was true.

### Handoff (on the ticket, every time an agent stops)

```
**Status:** done | partial | stuck
**Effect:** <what now works or doesn't, in product terms>
**Did:** <summary of the change>; PR #<n>
**State:** branch <name> @ <commit>; worktree <path or none>; .work/tickets/<n>/ <kept or cleaned>
**Proof:** <command> → <result it printed>
**Decisions:** <what was decided and why; only decisions within the agent's authority>
**Left:** <remaining "Done when" items, or "none">
**Next:** <the exact first step for whoever picks this up>
**Questions:** <for the owner, in decision format, or "none">
```

Label after handoff: done → `needs-review`, partial → `ready-for-agent`,
stuck → `needs-info`.

### Report to the owner (end of a request)

```
**Outcome:** <one line: done | partly done | stuck, and what that means for the product>
**What changed:** <effects, in product or pipeline terms>
**Proof:** <each number with what it counts and what produced it>
**Problems hit:** <one line each: "hit X, fixed by Y">
**Decisions needed:** <decision format, or "none">
**Next:** <what happens next, and whether it waits on the owner>
```

Rules:

- It fits on one screen. Detail goes in links, not the report.
- There's no code, and internal names appear only with a short explanation.
- Ticket numbers come at the end of a sentence, as references.

### Stuck report (halting loudly)

```
**Stopped:** <what can't proceed, in product terms>
**Broke:** <the failure: effect, then mechanism>
**Tried:** <each ladder step and what it showed: diagnosis, fix, moa>
**Evidence:** <link to the committed logs and outputs>
**Decision needed:** <options, trade-offs, recommendation>
```

### Status ("Where are we?")

```
**Done:** <effects delivered since the last status>
**In progress:** <what's being worked on, by which harness>
**Blocked:** <what is blocked by what, in words; IDs at the end>
**Waiting on you:** <decisions, oldest first>
```

## What the owner says

The owner speaks in requests, not procedures. Each request maps to a lane, and
the agent picks the skills.

| Owner says | System does | Owner gets back |
|---|---|---|
| "Let's think about X" | Grill session; records decisions and terms | All open questions in one round, numbered, each with a recommended answer ("yes" accepts it) |
| "Plan it" | Writes the spec for approval, then breaks it into tickets, a fresh reviewer checks them and the batch starts | The spec, for approval; then one message saying how it was split |
| "Do this" / "Build it" | Runs the work loop on ready tickets | A report when done or stuck |
| "X is broken" | Bug lane | Root cause and the fix |
| "Where are we?" | Reads the tracker | Done, in progress, blocked, waiting on the owner |
| "Review it" | Review lane | Findings, by severity |
| "Ship it" | Merges what's approved | Confirmation |
| "Look at the architecture" | `improve-codebase-architecture` survey, then grill on the chosen candidate | Report of candidates, then questions |
| "I don't follow" | `wait-what`: re-explains the last message | The same point, re-explained |

## Who decides what

| Agents decide | The owner decides |
|---|---|
| How to implement | What to build |
| How to test | How the product behaves |
| How to fix, within the ticket's scope | Architecture trade-offs |
| Retries, within the failure ladder | Scope changes |
| The ticket breakdown and the batch (a fresh reviewer checks it first) | |
| | Anything that costs money (for example, paid model runs) |
| Merges into integration branches (orchestrator, after its own review) | Merges into `main` |
| | Whether a spec or rule that looks wrong is wrong |

When an agent reaches an owner decision, it stops and asks in the decision
format above. It never decides and carries on.

## What happens when things go well or badly

| Outcome | System does | Owner sees |
|---|---|---|
| Went well | Finishes the loop and attaches proof | Short report: done, proof, next step, any decision needed |
| Went wrong, fixable | Runs the failure ladder on its own | One line in the next report: "hit X, fixed by Y" |
| Went wrong, stuck | Halts loudly after the ladder | One message: what broke, what was tried, what decision is needed |
| The plan itself looks wrong | Doesn't work around it | A decision request |

## Playbook: what to use, when, and what happens next

Each entry: **when** → **do** → **if it goes well** / **if it doesn't**.
Skills that only a human can start are read from their SKILL.md path and
followed.

### Starting

- **Session starts** → quick setup check, then read the latest handoff on the
  active spec. Well: continue from its "Next". Not: setup report to the owner.
- **New project** → full setup. Well: setup report. Not: report what couldn't
  be fixed and ask.

### Thinking and planning

- **Owner has an idea, still fuzzy** → `grill-with-docs` (records glossary and
  ADRs as decisions land).
  - Too big for one session → `wayfinder` map, resolve its decisions, then
    `to-spec` from the map.
  - Needs facts → `research` (findings doc, committed).
  - Needs a feel for a design → `prototype` (throwaway branch, never merged).
- **"Plan it"** → `to-spec`, then `to-tickets` in the same session → a
  fresh reviewer checks the breakdown, the owner is told → ticket check.
  - Passes → `ready-for-agent`.
  - Fails → fix the ticket before anyone claims it.
- **Small change that fits one session** → skip the spec; one slice ticket,
  then build.
- **Shape every breakdown to run as a batch.** It's a goal for `to-tickets`,
  and a check before the fresh reviewer sees it:
  1. Decisions come first. Anything that needs the owner is settled in the
     grill and the spec; no ticket in a batch holds an open owner question.
  2. Every ticket runs unattended: a verify command needing no human and no
     paid calls.
  3. Blocking edges are correct, including "touches the same files" edges, so
     parallel tickets don't collide.
  4. A stuck ticket only blocks its dependants.
  5. A fresh reviewer approves it, then the owner is told, not asked (see
     Building many tickets).

### Building one ticket ("do this")

1. Claim, create branch and worktree, run the tests once (clean baseline).
   - Baseline already failing → stop; file a bug for the existing failure
     first.
2. `implement` (uses `tdd`), then verify (the project's verify command).
3. **Verify passes** → commit → self-check with `code-review` → PR (with
   Merge Danger) → handoff "done" → `needs-review`.
4. **Unexpected failure** → failure ladder:
   - commit the evidence → `diagnosing-bugs` in a subagent → fix → re-run the
     check that failed.
   - Fixed → back to verify.
   - Not fixed → `moa` once (OpenCode) → fixed → verify; not fixed → stuck
     handoff, `needs-info`.
   - Diagnosis can't build a loop that reproduces the bug → stuck handoff.
   - Diagnosis finds the code has no sensible place to test → codebase
     health (below).
   - Diagnosis finds the spec or rule itself is wrong → decision ticket for
     the owner; don't work around it.
5. **Hits a question the ticket doesn't answer** (new seam, scope, behaviour)
   → `needs-info` with a decision request. Never guess.
6. **Finds a bug outside the ticket** → file it on the bug template; carry on.

### Building many tickets (batch run)

The goal: the owner approves the spec once and can leave while the
implementer runs for hours.

- **Orchestrator tells the owner, once the breakdown review approves:**
  "I've split this into 7 pieces: <each by what it delivers>. Starting now;
  nothing needs you until it's ready to ship." The owner can still say stop.
- **Implementer runs `implement-spec`** onto that target branch, never `main`
  or `spec/*`. One PR per ticket, merged into the target on green. The `gh`
  wrapper allows merges only into the named target.
  - A ticket gets stuck → only its dependants stop; the rest carry on.
  - At the end → a handoff on each ticket, then one review of the whole batch
    diff by the orchestrator before the target goes anywhere.
- **The owner hears from it three times:** the start message, a stuck halt
  (dependants only), and the end-of-batch report.

### Review (orchestrator, fresh context)

- **PR is `needs-review`** → `code-review` (standards and spec) + run the
  code on the reviewer's own inputs.
  - **Clean** → "Approved" → orchestrator merges into the integration branch
    → `landed-on-integration` → retro.
  - **Cited findings** → request changes, `ready-for-agent` → implementer
    responds (checks each finding, pushes back with evidence) → round 2.
    After 2 rounds → `needs-info`.
  - **Bugs outside the PR** → bug tickets.

### After the work

- **Ticket merged, or session ending** → `retro`.
  - Candidates found → each filed as a rule ticket → split approval.
  - Nothing found → post "retro: no candidates" and stop.
  - Session was long or messy → run retro in a fresh session on the old log.
- **"Ship it"** (merge into `main`) → PR with Merge Danger → owner's
  go-ahead → merge → close tickets per the close rule for their type.

### Bugs ("X is broken")

- **Raw report from the owner or outside** → `triage` (reproduce, categorise,
  write the brief) → bug ticket.
- **Bug an agent found** → straight onto the bug template; no triage.
- **Then** → `diagnosing-bugs` → `tdd` (a failing test that reproduces it
  first) → fix → verify → review, as above.
  - Retro asks what kind of bug it was and what check would catch that kind
    next time.

### Other situations

- **Owner says "I don't follow"** → `wait-what` (re-explains in plain
  engineering terms).
- **Step only a human can do** (paid API keys, dashboards) → `wizard`,
  which puts keys in the secret store, never in the repo.
- **Codebase health** → `improve-codebase-architecture`. It ends by
  grilling the owner on one candidate, so the orchestrator **proposes** it and
  the owner says go; the owner can also ask at any time ("look at the
  architecture"). The orchestrator proposes it when:
  - a large spec is about to be planned: aimed at that spec ("how can we make
    this change easy?"), before `to-spec`;
  - `diagnosing-bugs` finds the code has no sensible place to test;
  - retro finds agents repeatedly struggling in the same area;
  - a ticket uses its full ladder ceiling, or review hits 2 rounds, in an area
    where that has happened before.

  Then: report → owner picks one candidate → grill → decision → spec →
  tickets. Rejected candidates can be recorded as ADRs so they aren't proposed
  again.
- **Writing or changing rules, templates or skills** → `writing-for-agents`.
- **A merged change on `main` turns out bad** → revert PR, never a
  force-push, with the owner's go-ahead since it touches `main` → bug ticket
  carrying the original PR's Merge Danger notes → bug lane.

## Autonomy and check-ins (decided 2026-11-13)

Agents act within their authority without asking. The owner is brought in only
at the points listed here.

1. **A fixed list of when the owner is interrupted:**
   - owner decisions (see Who decides what);
   - merges to `main`;
   - paid runs;
   - stuck halts.

   Everything else (fixes, retries, review rounds, the ticket breakdown and
   batch, integration merges, MINOR contract updates) appears in reports afterwards, never as a question
   beforehand.
2. **Queue decisions; don't stop the work.** An owner decision parks only the
   ticket that needs it; agents carry on with anything not blocked by it.
   Decisions are batched to the owner in the grilling format. The status
   report shows how long each has been waiting.
3. **Push reports at milestones, unasked:** spec done, batch landed,
   something stuck, decisions waiting. Never once per ticket.
4. **Push back.** If a request conflicts with an earlier decision, ADR or
   spec, the agent says so, gives the trade-offs and asks which wins, before
   acting.
5. **End-of-spec review and demo** before "ship it":
   - **final review** of the whole integration branch against the spec, for
     problems that only show when tickets interact;
   - **demo:** the orchestrator runs the real product end to end and reports
     the effect. That's what the owner approves.
6. **Housekeeping sweep** at session start or weekly. It finds stale tickets,
   leftover branches and worktrees, blocker edges onto landed tickets, rules
   that never fire, and labels that drift from the contract. It also triages
   every issue still labelled `needs-triage`. The orchestrator acts as triage's
   "maintainer" for routine calls (is it a bug, can it be reproduced, which
   template); product calls ("is this even wanted?") go to the owner as
   decisions. Mechanical items are fixed; anything else becomes a cleanup
   ticket. **Stale claims** (decided 2026-11-13): a claimed ticket with no
   commits pushed to its branch and no signed comments for 24 hours is
   released. Housekeeping posts "Claim released", keeps the branch and work,
   and returns the ticket to `ready-for-agent`; the next agent resumes from the
   handoff. Exception: tickets in an approved batch run aren't released early.
   The batch's end report or stuck halt settles them.
7. **Paid-run request**, in this format:

   ```
   **Runs:** <what it runs and why>
   **Ready:** <proof: stub runs passing, with the command>
   **Expected cost:** <computed from earlier run logs, or "unmeasured">
   **Success means:** <the result that counts as success>
   ```
8. **Notifications.** On one shared account, GitHub doesn't notify the owner
   about comments that account posts, so agents' posts alone never reach an
   owner who's away. Reports are posted on the spec issue so they persist, and
   the orchestrator also sends a push notification for every event on the
   interruption list (item 1). Claude Code can send push notifications;
   OpenCode is unverified, so the orchestrator relays the implementer's halts.

## Lanes

### 1. New work

1. `research` or `prototype`, if there are unknowns.
2. `grill-with-docs`: decisions, glossary, ADRs.
3. `to-spec`: the spec issue.
4. `to-tickets`: a fresh reviewer checks the breakdown before anything is published; the owner is told.
5. **Ticket check (ours):** a ticket can't be claimed until it matches its
   template.
6. `implement` with `tdd`, one ticket at a time, starting from a clean baseline
   (tests run before any change).
7. **Verify (ours):** run the project's verify command and print its output.
8. **Review:** `code-review` plus running the code on the reviewer's own inputs,
   in a fresh context, by a different harness.
9. **Respond to review (ours):** the implementer checks each finding before
   acting on it and pushes back with evidence. At most 2 rounds, then ask the
   owner.
10. `pr`. The orchestrator merges into the integration branch after approving the review; a merge into `main` waits for the owner's go-ahead.
11. `retro`: proposes rules as tickets; it never edits the rules itself.

### 2. Bugs

1. A bug found outside the current ticket gets filed, not fixed on the spot.
   `triage` categorises it, reproduces it and writes a brief an agent can act on.
2. Bug template: steps to reproduce, expected versus actual, evidence
   (committed), where it was found.
3. `diagnosing-bugs`: the root cause, plus "is the rule or spec itself wrong?"
   The diagnosis states whether the fix is a patch or a root fix.
4. `tdd`: a failing test that reproduces the bug comes first, then the fix.
5. Rejoin lane 1 at Verify.
6. `retro` asks what kind of bug this was and what check would catch that kind
   next time.

### 3. Something fails during a ticket

1. **Trigger:** an unexpected failure, or one that survives one direct fix. A
   failing test during TDD doesn't count.
2. **Evidence:** commit the logs and outputs before diagnosing.
3. **Diagnose:** a subagent runs `diagnosing-bugs`.
4. **Fix**, then re-run the exact check that failed. "Fixed" means that check
   passes, with the output shown.
5. **Still failing:** run `moa` once.
6. **Still failing:** halt loudly. Post a stuck handoff, ask the owner, and stop.

### 4. Big or unclear work

- `wayfinder` for work that spans several sessions.
- `to-questionnaire` when the decision belongs to the owner.
- `handoff` every time an agent stops.

## Tickets always match

### Template shape

Every ticket has the same header and footer; the middle depends on the type.

Header:

```
Type: slice | bug | decision | spec | cleanup | research
Part of: #<parent>
Blocked by: (native dependency; also stated here in words)
```

Footer:

```
## Done when
- [ ] <each criterion, testable, with the command that proves it>
## Out of scope
- <what this ticket must not touch>
```

Middle, by type:

| Type | Middle sections |
|---|---|
| **Slice** (new work) | **What and why**, in the architect's terms. **Behaviour**: inputs → expected outputs. **Approach constraints**: the ADRs or rules it must follow. **Verify**: the exact command or probe. |
| **Bug** | **Effect**: what's wrong, in product terms. **Reproduce**: exact steps or command. **Expected vs actual.** **Evidence**: link to committed output. **Where found**: ticket, review or run. **Root cause**: filled in by diagnosis, marked patch or root fix. |
| **Decision** | **The decision**, in one sentence. **Options**, each with its trade-offs. **Recommendation** and why. **What it blocks.** The owner's answer is posted as a comment and is final. |
| **Spec** (parent) | **Goal.** **Decisions made**, with links. **Children**, as sub-issues. **Definition of done** for the whole spec. Never claimed. |
| **Cleanup** | **What and why**: dead code, stale files, drift. **Exact targets**: paths, branches, labels. **Safety**: what must still pass, and what to back up or archive first. Behaviour must not change. |
| **Research** | **Question**, in one sentence. **Why it matters**: which decision or ticket waits on it. **Sources**: primary sources to check. **Output**: a findings doc or decision ticket, never code. **Time box.** |

### Rules

- A ticket isn't `ready-for-agent` until every section is filled in. A blank
  section or "TBD" fails the check.
- Every "Done when" line names its proof: a command, probe or test. "Works
  correctly" doesn't count.
- "Out of scope" is required. It's what stops a fix from growing into a rewrite.
- Bugs found in a review or a run are filed with the bug template, never left
  as a comment on the ticket that found them.
- The enforcement workflow checks the section headings and the type line, not
  the wording.
- The templates live in the master copy and are copied into each project's
  `docs/agents/`.
- Everything that creates tickets uses them: `to-tickets`, `triage` and filed
  review findings.
- A check enforces them. For example, a GitHub Action that runs when an issue
  is opened or edited flags missing sections or more than one status label.

## GitHub contract

This is the cornerstone. Both harnesses must expect exactly the same
deliverables on GitHub, so its rules are **one document, copied unchanged into
every repo**. No harness has GitHub rules the other can't see.

Decided (2026-11-13):

- One document, the same in every repo. No split between global and repo rules
  for now.
- Integration branches and `landed-on-integration` stay in the standard
  contract.
- Role files (CLAUDE.md and the like) say which role a harness plays. They
  can't add to or override the contract.

What the document covers:

- **Identity.** One shared account. Every comment and PR is signed
  `<role> · <harness> · <model>`. Agents look for the keywords "Claimed", "Reviewing"
  and "Approved".
- **Labels as a state machine.** For each label: name, colour, description and
  meaning, plus who may move an issue from which state to which.
  - Status labels, exactly one per issue: `ready-for-agent`, `in-progress`,
    `needs-review`, `needs-info`, `ready-for-human`, `landed-on-integration`.
  - Other labels: `spec`, `needs-triage`, `wontfix`.
- **Labels as data.** A labels file, applied to each new repo by a script, so
  names and colours are identical everywhere.
- **Artifacts and what they must contain.** One template each:
  - spec issue
  - each ticket type
  - claim comment
  - PR title and body (`Closes`, `Part of`, `Probes:`)
  - review comments
  - handoff
  - decision request
  - closing comment
- **Relationships.** Sub-issues for parents. Native dependencies for blocking;
  there is no "blocked" label. A ticket closes as completed only when its commit
  is on `main`.
- **Branches.** Naming, which branch a PR targets, merge commits only, delete
  the branch after merge, one session pushes a given branch.
- **Hygiene.** A label change and its explanatory comment always happen
  together.
- **Reviews are signed comments.** On one shared account, GitHub rejects
  approving your own PR (HTTP 422), so the contract says:
  - a review is a signed PR comment with the exact keyword "Approved" or
    "Changes requested";
  - never use `gh pr review --approve`;
  - if branch protection is ever enabled, it must not require native
    approvals.

  As of 2026-11-13, Novel-Crafter-V2's PRs follow this: none of the last 30
  has a native review, and 5 have an "Approved" comment. A second account or
  GitHub App would allow native approvals, at the cost of more credentials;
  not adopted.
- **Private by default.** Most of the owner's repos are private. The "no
  secrets, tokens, `.env` contents or logs" rule still applies to every ticket
  and comment, as caution rather than because the repo is public.
- **Enforcement.** A GitHub workflow runs when an issue or PR is opened or
  edited. It flags missing sections and wrong status-label counts.

Copied from Novel-Crafter-V2, with these fixes:

| Today | Fix |
|---|---|
| GitHub rules live in Claude's global file, which OpenCode never loads | Moved into the single document |
| Rules spread across global CLAUDE.md, AGENTS.md, CLAUDE.md and four `docs/agents/` files | One document |
| `wayfinder:*` labels are referenced but don't exist | Define them in the labels file, or drop them |
| Two ways to claim: signed comment, or assignee (meaningless on a shared account) | Signed comment only |
| `repo-map.md` says there's no long-lived integration branch, then names one | Settled by the decision above |
| `ready-for-agent` and `landed-on-integration` share a colour | Distinct colours |
| Nothing on GitHub enforces the rules | The workflow above |

## Project scratch folder

Requirement: all temporary files for tickets and runs stay inside the
project, in one gitignored folder. Nothing goes in the parent directory or in
`/tmp`.

What went wrong before, as found in the workspace on 2026-11-13:

- **Plan files outside the repo.** OpenCode's plan files for Novel-Crafter-V2
  are in `/workspace/.opencode/plan/`, not in the repo. The likely cause is that
  OpenCode was started from `/workspace`, so it treated the parent directory as
  the project.
- **A backup in the parent directory.** A backup of uncommitted
  Iron-Fellowship work is in `/workspace/scratch-25-backup/`.
- **Rules that point to `/tmp`.** Novel-Crafter-V2's rules send worktrees and
  the run registry to `/tmp/opencode/`, which is now empty. Evidence kept there
  has been lost before.
- **No gitignore entry.** Novel-Crafter-V2's `.gitignore` has no scratch-folder
  entry.

Design:

- **Location.** One folder at the repo root, `.work/` (decided 2026-11-13),
  listed in the template `.gitignore`.
- **Layout.** `tickets/<n>/` for drafts, notes and outputs; `runs/` for the
  run registry and logs; `backups/`.
- **Scratch versus evidence.** Scratch is throwaway and never committed.
  Evidence a ticket or review depends on is committed to the project's evidence
  folder.
- **Tool exclusions.** Test runners, linters, type checkers and search configs
  exclude the folder. Otherwise they pick up stray files.
- **Start check.** The loop's first step confirms the harness is running at
  the repo root (`git rev-parse --show-toplevel`). It refuses to start otherwise.
- **Temp locations, not a write guard** (decided 2026-11-13). Nothing blocks
  writes outside the project: it's a sandbox, and agents sometimes need to go
  outside. Instead, the rules name the temp locations (`.work/` and the
  worktree folder), and everything temporary goes there. A write outside them
  is allowed but must be stated in the handoff.
- **Cleanup.** A ticket's folder is deleted when the ticket closes.

Why `.work/`, not the other names:

- `.scratch/`: Matt's skills use it for local-markdown tickets, and
  `code-review` searches it for specs. A stale draft there could be read as
  the spec.
- `.agents/`: the skills installer manages it.
- `.workspace/`: the parent directory is already `/workspace`, so "put it in
  the workspace" is ambiguous.

### Worktrees (decided 2026-11-13)

Worktrees live outside the project, in one hidden folder at the workspace
level with a subfolder per repo:

```
/workspace/.worktrees/<repo>/<branch>
e.g. /workspace/.worktrees/Novel-Crafter-V2/ticket-191-stays-at
```

Why outside:

- Test runners, linters and editors don't scan them. Nested inside the
  project, every repo would need exclusions.
- Cleaning `.work/` can't delete a worktree that has uncommitted changes.
- They're on the persistent `/workspace` volume, unlike `/tmp`.
- One folder for all repos instead of one per repo.

Rules:

1. **The path is derived, never chosen.** One command in the contract builds
   it from the repo name and branch.
2. **This is the named temp location outside the project.** Worktrees go in
   `/workspace/.worktrees/<this repo>/` and nowhere else.
3. **The start check accepts worktrees.** It asks "is this a checkout of this
   repo, including its worktrees?" (git's common directory), not "is this the
   main folder?".
4. **Remove a worktree only after its branch merges.** Use
   `git worktree remove` without force, so git refuses if there's uncommitted
   work.

## Setup, run by the orchestrator

The orchestrator is always in charge (decided 2026-11-13). It runs setup
automatically when it starts in a project, fixes anything mechanical, and
asks the owner only for decisions.

- Setup is safe to re-run.
- A quick version runs at every session start.

Checks:

1. **Git.** The session is inside a git repo, at its top level or in one of its
   worktrees. The remote points at GitHub. `gh` is authenticated and targets
   the owner's repo.
2. **Folders.** `.work/` exists and is gitignored. The repo's folder under
   `/workspace/.worktrees/` exists. Tool configs exclude `.work/`.
3. **Contract.** The single contract document is present and identical to the
   master copy. The always-on rules file points at it. Role files don't
   override it.
4. **GitHub.** Labels match the labels file; create or fix any that don't. The
   enforcement workflow is present.
5. **Skills.** The required skills are loadable by this harness, not just
   present on disk. Versions match the other harness's (compare the lock files).
   Known name clashes are handled.
6. **Other harness.** Find its config and skills locations, and confirm it
   loads the contract and sees the same skills. If it can't tell where they
   are, it says so instead of guessing.
7. **Hooks.** The re-load hooks are installed in both harnesses. Their
   locations are looked up at setup time.
8. **Secrets.** Paid API keys come from a managed secret store or the
   harness's environment, never a file inside the repo, not even a gitignored
   `.env`. Agents read files freely, so a key in the repo is one pasted log
   away from a ticket. `wizard` sets keys up in the store, not in the repo.
9. **Report.** One setup report to the owner: what was checked, what was
   fixed, what couldn't be fixed, and any decision needed.

**Migration mode, for existing repos** (decided 2026-11-13). Repos that
already have their own rules, labels and templates (Novel-Crafter-V2,
Iron-Fellowship) aren't overwritten. Setup takes stock of the existing rules,
maps them onto the contract, shows the owner what would change, and carries
out the move as a cleanup ticket breakdown.

What it fixes on its own:

- missing folders and gitignore entries
- labels
- the contract copy
- hooks

What it asks the owner:

- which harness plays which role
- the project's verify command
- anything that would overwrite a file that differs from the master copy

Why "loadable, not just on disk": on 2026-11-13, Matt's skills were on disk
in three places: `/workspace/.claude/skills`, `/workspace/.agents/skills` and
`Novel-Crafter-V2/.agents/skills`. Claude Code runs with its home at `/root`
and loaded none of them; the only one it loaded was `setup-matt-pocock-skills`,
from `/root/.claude/skills`. The likely cause is that the installer ran as the
workspace user, whose home is `/workspace`, so its "global" install went there.

## Getting agents to follow it

Three layers:

1. **Global rules, the same in every project:** roles, audience, owner
   requests, who decides what, report formats. These go in each harness's
   global rules file.
2. **Per-project settings:** tracker, labels, verify command, standards file,
   where specs live. A setup skill writes them by asking once.
3. **The loop skill:** the lanes above, with an exit proof for each step.
   Both harnesses load it.

Plus:

- **Keep the always-on rules file short** and point it at the skill. Long
  always-on pages get followed loosely, especially after compaction.
- **Re-load the workflow** at session start and after compaction, using hooks
  in each harness.
- **Turn anything checkable into a check** (script, test, hook, CI) rather
  than a sentence.
- **Avoid override clauses.** Global and project rules never contradict each
  other; project differences are settings.
- **Install the same skills in every harness.**

## Building blocks

- **Matt Pocock's skills** (installed): grill-with-docs, to-spec, to-tickets,
  triage, implement, implement-spec, tdd, diagnosing-bugs, code-review, retro,
  pr, handoff, wayfinder, to-questionnaire, research, prototype, loop-me,
  writing-for-agents, ask-matt.
- **Claude Code built-ins:** plan mode, `/loop`, hooks, its own bug-hunting
  `/code-review`.
- **Ideas borrowed from Superpowers.** We are not adopting it: it enforces its
  own loop, has no issue-tracker integration, and has no guidance for
  multiple agents sharing a repo. Four ideas are worth taking:
  - verify before claiming done
  - rules for receiving a review
  - a clean baseline before starting
  - re-loading the workflow at session start and after compaction

Known issues:

- Matt's `code-review` has the same name as Claude Code's built-in one.
  Rename or prefix it so both harnesses run the same thing.
- Matt's `code-review` subagents can start more reviewers. Add the page's
  guard line before running it unattended.
- `moa` runs only in OpenCode, because it's built on the owner's OpenCode Go
  agents and can't move to another harness. When a ladder in Claude Code
  reaches the `moa` step, it follows the same steps without the skill, or
  hands the step to OpenCode through the ticket.

## Rollout

**Pilot first** (decided 2026-11-13). Before adopting the system on a real
repo, run one small throwaway project through every lane:

- plan
- batch
- a deliberate failure
- review
- a bug
- a paid-run request, using a stub
- ship

Then migrate existing repos one at a time (see Migration mode).

## Gaps to resolve

Found on 2026-11-13 by comparing the plan with Matt's installed skills and his
skills pages. Each gap gives the problem and the proposed fix. **(Owner)** marks
the ones that need a decision.

1. **The loop can't start most skills.** 23 of the 38 installed skills are
   user-invoke only (`disable-model-invocation: true`, counted by grep), among
   them implement, to-spec, to-tickets, triage, retro and wayfinder. Matt's
   guide says "no other skill can" start them. **Fix:** the loop reads each
   skill's SKILL.md by path and follows it, as chief-of-staff does. Setup checks
   that the paths exist for both harnesses. Changing the setting would count as
   a fork.
2. **Skills are configured through `docs/agents/*.md`.** They read
   `issue-tracker.md`, `triage-labels.md` and `domain.md`. **Fix:**
   - the contract (in `docs/agents/contract.md`) is the single source;
   - setup generates those three files from it and checks they match;
   - AGENTS.md stays a short pointer;
   - the orchestrator's setup replaces `setup-matt-pocock-skills`.
3. **Labels clash with "exactly one status".** **Fix:**
   - the wrapper makes `to-spec` label the spec `spec`;
   - the wrapper makes `to-tickets` publish without `ready-for-agent`, which the
     ticket check adds once a ticket passes;
   - define the `wayfinder:*` labels and exempt them from the status count;
   - point triage's bug/enhancement category at the ticket's `Type:` line, or
     add those labels;
   - `needs-triage` means "no status yet";
   - the state machine defines how an issue leaves `needs-info` and
     `ready-for-human`, and who moves it.
4. **Every ticket-making skill has its own template.** **Fix:** our templates
   are supersets that use Matt's headings where they overlap:
   - spec = to-spec's sections, plus Children and Definition of done;
   - slice = to-tickets' sections, plus Type, Verify and Out of scope;
   - the PR keeps Summary, Evidence and Merge Danger, and adds `Closes`,
     `Part of` and `Probes:`.

   The wrapper points each skill at our templates.
5. **Skills close, merge or open PRs on their own.** `implement-spec` merges
   without review and opens a PR that would close the spec; `triage` and
   `wayfinder` close issues. **Fix:**
   - the batch lane (in the playbook) overrides `implement-spec`'s PR and close
     steps;
   - close rules per type: a decision closes on the owner's answer, research
     on the findings link, `wontfix` on triage, slices, bugs and cleanup when
     the commit is on `main`.
6. **Wayfinder claims by assignee**, which is meaningless on one shared
   account. **Fix:** the tracker doc and the wrapper say the signed "Claimed"
   comment overrides it.
7. **Matt's `handoff` writes to `/tmp`; `claude-handoff` launches a Claude-only
   agent.** **Fix:**
   - our handoff is the template posted on the ticket;
   - borrow Matt's "Suggested skills" line and his redaction rule;
   - exclude both skills.
8. **Skills write files wherever they like** (`/tmp`, the current directory,
   folders they choose). **Fix:**
   - a table mapping each skill's output to its destination: `.work/` for
     scratch, named committed folders for findings and `.out-of-scope/`;
   - the wrapper sets `TMPDIR` to `.work/tmp`.
9. **Branches that never merge** (`prototype/*`, `research/*`) are never cleaned
   up by "delete after merge". **Fix:** add them to the branch rules, cleaned up
   when their ticket closes.
10. **Skills that assume a human is watching.** `tdd` and `to-spec` confirm test
    seams with the user; `diagnosing-bugs` can fall back to a script that needs
    someone at a terminal. **Fix:**
    - the spec's testing decisions count as the agreed seams;
    - a new seam goes to `needs-info`;
    - "can't build a reproducing loop" becomes a stuck handoff.
11. **Code-review details.** **Fix:**
    - invoke it by path, which avoids the name clash without renaming (a
      rename would be a fork);
    - setup creates `CODING_STANDARDS.md`;
    - code-smell findings are advisory;
    - the contract requires `#<n>` in commit messages, which is how it finds
      the spec;
    - findings are ranked within each of its two areas and filed as bug
      tickets.

    Also: the "subagents spawn more reviewers" warning comes from Matt's
    website, not the skill itself. Keep the guard, and credit the source.
12. **Grilling style. Decided (2026-11-13): Matt's way.** Every open question
    in one round, numbered, each with a recommended answer that "yes"
    accepts.
13. **Triage is only for issues agents didn't create.** **Fix:** agents file
    the bugs they find straight onto the bug template. Matt's AI disclaimer goes
    before the signature.
14. **Retro has no defined output.** **Fix:**
    - the wrapper files each candidate as a rule ticket;
    - setup looks up both harnesses' session-log locations.
15. **`diagnosing-bugs` lacks two of our questions:** "is the spec wrong?" and
    "patch or root fix?". **Fix:** wrapper steps. "No sensible place to test"
    leads to the codebase-health entry in the playbook.
16. **`to-questionnaire` is for third parties.** **Fix:** owner decisions go
    through decision tickets, or grilling when the owner is in the session.
17. **Skills to place or exclude. Decided (2026-11-13), as listed:**
    - **use as building blocks:** domain-modeling, grilling, codebase-design;
    - **use when writing this system:** writing-for-agents, loop-me;
    - **new owner request:** wait-what;
    - **at setup:** wizard;
    - **build the idea per language:** setup-pre-commit (JavaScript only, but
      the idea, running the verify command before each commit, is sound);
    - **exclude:** setup-ts-deep-modules (TypeScript only, edits AGENTS.md),
      claude-handoff, and setup-pre-commit as a skill;
    - **excluded (2026-11-13):** chief-of-staff. It's a second orchestrator,
      its wiki competes with GitHub, and it adopts its own retro proposals.
      Borrowed idea: notes and handoffs are written as dated history ("on
      2026-11-13, X was true"), never as the present tense;
    - **excluded (2026-11-13):** git-guardrails-claude-code. It blocks the
      pushes the orchestrator needs, and only works in Claude Code.
18. **ADR numbering collides** across parallel branches (Novel-Crafter already
    skips 0006). **Fix:** number ADRs at merge, or use date-based names.
19. **Baseline test run.** `implement` only runs the tests at the end. **Fix:**
    the wrapper runs them before starting; the playbook already says so.

### From external review (2026-11-13)

20. **Wrapper overrides lose to the skill's own instructions.** Deep into a
    long session, a skill's direct instruction ("merge the branch") tends to
    beat a wrapper's earlier "don't". **Fix, in three layers:**
    - **Prompt:** wrapper rules come after the skill's text, as a checklist
      that replaces steps ("when `implement-spec` reaches its merge step, do
      this instead: …"), not as prohibitions.
    - **Machine:** a thin `gh` wrapper on the implementer's path refuses
      `gh pr merge`, except into the named target branch during an approved
      batch run. It also refuses `gh issue close` on slice, bug and cleanup
      tickets. A role setting in each harness's config decides who gets the
      wrapper, since both share one account. It catches accidents, not
      deliberate bypass.
    - **GitHub:** the Action detects after the fact: it reopens a wrongly
      closed ticket and flags it with `needs-info`. On private repos without
      GitHub Pro there is no branch protection or rulesets (confirmed 403 on
      Novel-Crafter-V2), so GitHub can't block anything.
    - **Corrected (2026-11-13): the implementer does run `implement-spec`**,
      in batch mode, so the owner can leave during long runs. The wrapper
      replaces its PR and close steps. The `gh` wrapper limits merges to the
      batch's target branch, never `main` or `spec/*`. Its PR that would close
      the spec is never opened.
21. **Batch PRs collide on the integration branch.** **Fix:**
    - merge the integration branch's latest commit in right before verify,
      so verify runs on what will merge (corrected 2026-11-14: merge, never
      rebase, as the contract says);
    - the orchestrator merges only PRs that fast-forward (their branch already
      contains the latest integration commit), and sends the rest back to
      merge it in and re-verify;
    - tickets that touch the same files (export lists, schemas, the ADR folder)
      get a blocking edge; only independent tickets run in parallel. Related
      to gap 18.
22. **Scope of the no-guessing rule.** **Fix:** any figure written as a number
    must be computed. Qualitative words ("several files", "a few retries") are
    allowed in narrative where the exact count doesn't affect a decision.
    Still banned: precise-looking made-up numbers ("roughly 10 files", "about
    50k words") and time or effort estimates, which are either measured or
    reported as "unmeasured". Update reporting rule 6 to match when building.
    **Reading a count from tool output counts as measured.** "3 failed
    assertions" read from pytest output, or "4 files" from
    `git diff --stat`, needs no Python, as long as the number is read straight
    from output the agent just ran and the message names that command. Python
    is for anything computed, combined or estimated.
23. **Contract updates churn across repos.** **Fix:**
    - `Contract-Version: MAJOR.MINOR` header in `contract.md`;
    - MINOR = orchestrator-approved changes (checks, template fixes, wording).
      Setup syncs them automatically and reports one line ("contract
      1.3 → 1.4: added commit-message check");
    - MAJOR = owner-approved changes (roles, merging, spending, who decides
      what). Setup interrupts the owner before applying;
    - where an approved retro rule goes: a general rule goes to the master copy
      and spreads by version bump; a project-specific rule goes in that
      project's settings, never into its copy of the contract. The copies are
      never edited by hand.
24. **Context cost.** **Fix:**
    - the built `contract.md` and wrappers hold only tables, commands and
      templates;
    - rationale moves to `DESIGN.md` in the master folder (this PLAN.md
      becomes it), which agents don't load while working;
    - load only the current step's skill, never all of them;
    - keep a one-clause reason beside rules that need judgement on edge cases
      ("signed comments, because self-approval fails on one account").

## Open questions

1. **Decided (2026-11-13):** the orchestrator is always in charge, but which
   harness plays it is set per project, just in case. The default is Claude
   Code. Setup asks.
2. **Decided (2026-11-13): the orchestrator merges; the implementer never
   merges into a shared branch.**
   - The orchestrator merges into integration branches after it has approved
     the review itself.
   - Merges into `main` need the owner's go-ahead.
3. **Decided (2026-11-13): costs money** = the product's own calls to paid
   model APIs (for example OpenRouter or DeepSeek direct) and any other paid
   service the product calls. The harnesses' own model use (OpenCode, Claude
   Code) doesn't count. Enforcement (proposed):
   - stub mode by default; paid calls need an explicit switch
   - an agent sets the switch only after the owner approves that run
   - paid runs never share a branch with code changes
4. **Decided (2026-11-13): ladder and review limits.**
   - **Same failure:** a failure in the same ticket that the fix caused counts
     as the same failure, not a new ladder.
   - **Per-ticket ceiling:** 2 ladders per ticket, then halt and report, even
     if each failure was different. A ticket that keeps breaking in new ways
     usually means the ticket or spec is wrong, which is the owner's decision.
   - **`moa`** runs once per ladder.
   - **Review:** at most 2 rounds. Each round fully reviews the latest commit,
     not just the earlier findings.
   - **Uncited findings** (no rule or spec line) don't count towards a round
     and aren't acted on.
5. **Decided (2026-11-13): split approval of retro rule proposals.**
   - The orchestrator approves checks, template tweaks and wording
     clarifications within the contract's intent.
   - The owner approves anything that changes roles, who decides what, what
     costs money, or the merge rules.
   - Every adopted rule names the incident that caused it, and is a check
     wherever it can be.
   - The implementer proposes rules but never adopts them.
   - The orchestrator periodically proposes deleting rules that never trigger.
6. **Decided (2026-11-13): wrap, don't fork.** Matt's skills stay untouched,
   so the installer can update them. Our loop calls them and adds our rules
   around them. Fork only a skill that is wrong for us and can't be fixed by
   wrapping, and record the fork.
7. **Decided (2026-11-13): names.**
   - Owner requests stay plain English; the orchestrator maps them to lanes.
   - Master folder: `baton` (named `programming-skill` until 2026-11-14).
   - Skill prefix: `bt-` (was `ps-` until 2026-11-14).
   - Setup step: `setup` (the folder's README).
   - Loop: `work-ticket`.
   - Contract in each repo: `docs/agents/contract.md`.
   - Scratch folder: `.work/`.
8. Where do OpenCode's global rules and hooks live? Looked up by setup at
   initialisation; no need to decide in advance.
9. **Decided (2026-11-13): GitHub is always the hub.** A local markdown copy of
   the tickets is optional, on request only, and not built now. If it's ever
   needed, start with a one-way export script, not a second tracker.
10. **Decided (2026-11-13): worktrees live outside the project**, at
    `/workspace/.worktrees/<repo>/<branch>`.
11. **Decided (2026-11-13): no write guard.** It's a sandbox; the rules name
    the temp locations instead (see Project scratch folder).
12. **Decided (2026-11-13): the master copy is the `baton` folder** (named
    `programming-skill` until 2026-11-14).
    - It's a plain folder with a README, not a skill. The owner points the
      orchestrator at it, and setup copies in what the project needs.
    - It becomes its own git repo, so rule changes are tracked and can be
      undone.
    - Each project's `contract.md` records which commit of the master copy it
      came from, which is how setup detects drift.
    - Re-running setup re-copies the files and reports what changed. It asks
      before overwriting a copy that was edited by hand.

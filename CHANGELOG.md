# Changelog

The dated decision log, newest first, moved here unchanged from DESIGN.md; the 8.0 entry is the first one.

- **Baton 8.96.1: the verify run just before a merge gets its own user-data folder too (2026-12-25, contract 8.96.1).**
  PATCH. The 8.96 entry says every scratch verify runs with its own `XDG_DATA_HOME` under the scratch worktree. One
  did not: `merge_base_in`, which merges the base into a PR's branch and verifies the result just before the merge,
  ran the project's verify command with a bare `sh -c` and so shared the user's save folder with any other run at
  the time. It now passes the same private folder as `run_verify_in`. A test runs it and checks where the folder is.
  Runtime code stays 8,988 lines: the call gained an argument, not a line.

- **Baton 8.96: the open issues cleared at four shared causes, then every harness's shell permissions made one thing (2026-12-25, contract 8.96).**
  MINOR. The owner asked for the whole board cleared (issues #62 to #72) after the 8.95 freeze. Eleven issues
  came down to four causes, fixed once each. A sandbox run on the result then stalled in setup, and the owner asked
  why a program that should be simple is so complicated: the last two sections below are the answer.
  - A scratch verify's evidence was weak (#62, #63, #64):
    - Every scratch verify runs with its own private user-data folder (`XDG_DATA_HOME` under the scratch
      worktree), so two verifies at once no longer overwrite each other's save file. That shared file was what made
      a flaky failure look like proof in a revert check.
    - A merge refused for a failing verify shows the output's `FAIL` lines and its last line, not only the tail.
    - A script or parse error in a reverted run is treated like a build error: inconclusive, not proved. An
      assertion failure in the same run still proves.
    - `bt-to-tickets` asks a ticket that retires something for a committed test that it stays gone, and
      `bt-code-review` no longer lets `Revert check: n/a` stand for a deletion.
  - Work only the orchestrator can do reached an implementer (#65, #66):
    - One check in `lint_ticket` leaves a ticket for the orchestrator when it asks for `setup smoke` or
      `setup sync`.
    - A second check, in `ticket_problems` (every path that promotes or files a ticket has a context for it),
      leaves a ticket for the orchestrator when its Touches or Exact targets name a permission file a harness
      reads. The files come from `python3 tools/agents/setup permission-files`: each harness reader in setup
      declares its own, and a project lists any other harness's under `permission_files` in `project.json`. They
      are read once per command, and only when a ticket names a path. `ticket.py lint` stays offline, so it
      reports only the first check.
  - The model assumed every ticket changes a file (#72):
    - A ticket whose Safety section says no file changes is handed off done with no PR and closed as completed on
      the URL of its note, with no `--commit`. One function reads that marker. `next` hands a no-file ticket in
      review to the orchestrator to close, and the audit no longer flags such a close.
    - The empty-diff refusal in `merge` was never on this path, so `merge` is unchanged.
  - Four commands acted without checking a related fact (#66, #67, #68, #69, #70, #71):
    - `batch start` checks that every ticket can be made ready before it writes anything, then posts the batch
      target before it makes them ready, so a ticket claimed at once has the batch branch as its base and a
      refusal leaves no half-started batch.
    - The watcher counts a live relay loop as the session being alive, so a long job no longer ends the session
      falsely.
    - After a merge into main the local main checkout is fast-forwarded when it is on main and clean, and `next`
      warns when it is behind in `docs/agents/` and cannot be.
    - `ticket.py close` ends a live claim itself, without making the ticket ready, and says who held it; that
      session may still run to a handoff, which nothing in Baton can stop.
    - `bt-to-tickets` sweeps sibling tickets for each review finding's shape; `bt-work` names the reviewer's own
      harness and the second reviewer.
  - Any harness works (owner's rule: Baton is agnostic, and the shared code names no harness):
    - The check that a ticket's Verify commands are ones its role's harness may run no longer reads OpenCode's or
      Claude Code's config in shared code, and no longer skips every other harness without a word. The shared
      check judges a list of rules (the last match wins; no match is refused) that it gets from
      `python3 tools/agents/setup allowlist --harness <name>`. Setup holds one small reader per harness it knows;
      a project can instead declare any harness's rules as `allowed_commands` in `project.json`; a harness with
      neither is skipped without a word at runtime, and a full `setup check` says so once. Adding a harness changes nothing in the shared code.
    - The rules are read once per command (and once per pass of the routine loop), not once per ticket.
    - The guard's hook is `guard/tool_call_hook.py` (was named for one harness; more than one uses it).
    - A test fails if any file under `template/tools` outside `setup/` names a harness.
    - Not changed: `setup/`, the harness profiles and the installed per-harness config files still name their
      harnesses, since that is where per-harness knowledge lives.
  - The guard (`guard/tool_call_hook.py`):
    - It refuses a shell command that gives `AGENT_SIGNATURE` an identity other than the session's own (role and
      instance), through the plain prefix, `env`, `export`/`declare`/`typeset`, `sh -c`, `xargs`, or unsetting it.
      A harness that drops that label before checking its allowlist could otherwise let an implementer act as a
      reviewer or the orchestrator. It does not judge an orchestrator session, whose sub-agents label their commands
      with other identities on purpose, or an unlabelled one. `eval`, scripts, `python -c` and `env --unset=` are
      not seen, and the `gh` and `git` shims cannot see the command text at all: the guard catches accidents. A
      launch-time marker that `ticket.py` compares would close the shim route; it changes every launch line, so it
      is not part of this release.
    - It judges any tool call that carries a shell command string (under `tool_input`, `input`, `args`,
      `arguments`, `parameters` or the top level), whatever the tool is called, not only one harness's shape.
    - Its tokeniser no longer treats `#` as a comment: `echo a#1 && gh pr merge 5` passed the whole guard, and a
      label such as `implementer#1` was cut to `implementer`.
  - The sandbox run stalled because the orchestrator was refused every shell command; the permission handling was the
    most tangled part of Baton. The OpenCode example allowlist had no `relay.py` rule while `bt-work` tells the
    orchestrator to run it, and the Claude Code example refused `job.py`, `relay.py` and `watch.py` too. The list of
    commands a role must be allowed was written by hand in seven places, and only one was ever compared with the
    skills. Fixed once, for every harness:
    - One table in setup (`ROLE_COMMANDS`) lists what Baton's skills hand each role. `setup check` compares it with
      any harness's rules and warns when a rule refuses one of those commands, allows one that changes the setup
      (`NEVER`: `setup install`, `sync`, `uninstall`, `smoke`, `extras`, `survey`, `bt-setup/home.py`) or denies
      setup commands outright. A harness is judged only when a role or a headless command names it, and a missing
      Claude Code session-start hook is reported on the same terms. The attended orchestrator is refused only by an
      explicit deny (a list of approvals, like Claude Code's `permissions.allow`, only makes it ask); a headless
      role is refused by whatever no rule allows. Checked against the three live projects' config: no new warning
      for two, and for the third only the wildcard one below.
    - `job.py` has no `run` or `list` command now, so one `job.py *` rule covers it. Both example allowlists allow
      `job.py`, `relay.py` and `watch.py`.
    - `bt-work` says one plain command per call: a harness that allowlists shell commands checks every part of a
      chained one (`;`, `&&`, `|`). `bt-setup` says a permission file applies to the session the moment it is
      written, so it is written after setup's other edits.
    - `check` warns when a rule allows every tool of an MCP server by wildcard, since a browser server's code
      runner is one and runs outside the shell list; the Playwright profile says to allow tools by name.
    - `ticket.py claim` prints the ticket it hands over. A weak model in the sandbox spent 16 minutes finding out
      how to read what it was to build; nothing in Baton printed it.
    - `bt-retro` says Baton's own tools and skills are never a retro candidate. A sandbox retro filed a ticket to edit the
      project's copy of `tidy.py`; a project that edits its copy is left behind by the next `setup sync`.
    - `ticket.py tidy` treats `.work/` as the scratch folder AGENTS.md says it is. It kept any worktree holding a file
      there other than a closed ticket's folder or a job log, so one handoff or PR-body draft kept a merged ticket's
      worktree for good: the sandbox batch skipped six of six, and the three live projects hold 92 merged-ticket
      worktrees that could never go (a read-only count; every one held only `.work/` files and bytecode). Everything in a
      merged or abandoned ticket's `.work/` now goes with it, except paid-run logs (moved to the main worktree) and an
      open ticket's `.work/tickets/<n>/`; a `.env` or any other ignored file still keeps the worktree. The first
      `ticket.py tidy` after the upgrade clears them: `ticket.py tidy --dry-run` shows what it will remove.
    - A refused done handoff no longer says "CI would fail it": nothing has run the lint in CI since the Actions were
      dropped, so the clause only misled.
  - One reader per fact, one place per rule:
    - Setup lost the checks only one harness got: OpenCode's `gh` read and `job.py run` checks, the setup ask or
      allow branch, three "record it" reminders, the Serena guard and the skills resolver (`.work/skills.json` is
      now only `ours` and `superseded`). Setup's own code spells a harness name with one `harness_key`; the runtime's
      `role_harness` and the `harness_commands` lookup keep theirs (see "Tried and undone").
    - `spec_of(body)` reads "Part of #n" (seven copies were); the ship PR, the Small fixes spec (`standing_spec`,
      `is_standing`) and a spec's children each have one reader too. A Small fixes spec that is not a whole number
      raises the one error everywhere.
    - `report`'s waiting list comes from `classify_flight`, as `next` and `card` do; its lines lose the "(stuck, ...)"
      and "(one-way decision)" suffixes.
    - `harness.role_harness` says which harness a role is on (`two_harness` compared names case-sensitively, which
      was a latent bug), and `job.live_pid` is the one pid-file parser.
    - Retired, and removed by `setup sync` with a line saying so: the keys `evidence_dir`, `job_limit`,
      `keep_session_logs` and `mirror` (the `BATON_MIRROR=0` environment variable stays), and the
      `restart_after_jobs` fallback.
  - Found by the release audit (a read-only model review of the diff, then another on the result) and fixed here:
    - `ticket.py close` posted "Released by the close" before its checks ran, so a refused close (a slice with no
      on-main `--commit`, a spec not yet done) left the claimant without a claim. The release now follows every
      check, as with every other command: write only when all checks pass.
    - The revert check counted any `FAIL` word as an assertion failure after the script-error fix widened it, so a
      Jest, Vitest or Go build failure (each prints a bare `FAIL` line) counted as proof. A bare `FAIL` is no
      assertion again; `FAIL:` and the custom runner's `FAIL <name> ::` still are.
    - The retired `keep_session_logs` key's parameter chain is gone; the PR-body lint reads `Part of #n` through
      `spec_of`, and setup reads opencode.json's permissions in one place.
    - Tried and undone: one `harness_key` for runtime and setup. The second reviewer found it broke
      `relay.py review` for a harness whose name has a space (`Claude Code`): the smoke line in project.md is matched
      by name, so `claudecode` never found it. A test now pins that path. Harness names are still compared three
      ways (as recorded, lower-cased, spaces removed); one spelling means changing the smoke-line, command and role
      lookups together.
  - Upgrading from 8.95: the guard hook was renamed to `guard/tool_call_hook.py`, and a session opened before the
    upgrade keeps calling the old name (`claude_pretooluse.py`) because a harness cannot reload its hook settings
    mid-session. `setup sync` removed the retired file, python exits 2 on a missing script, and the guard reads exit 2
    as a refusal: every tool call in that session was blocked until a restart, the orchestrator running the sync
    included. The old name stays as a six-line forwarder to the hook, and a test pins that it answers as the hook
    does. Delete it in a later release.
  - Runtime code: 8,988 lines (8.95: 8,943); setup: 2,658 (8.95: 2,586). The four fixes, the permission files and
    the guard first took the runtime to 9,062; the second half took 74 away (six of them are the forwarder) and the
    cap is set to what is left. Skills, profiles and docs are 83 lines shorter than in 8.95.
- **Baton 8.95: the last batch before a freeze; two runs never share a file, only a real proof counts, and projects stop reporting Baton (2026-12-21, contract 8.95).**
  MINOR. Baton shipped 37 releases in 14 days, and projects filed every rough edge they hit as a Baton fault. This
  release fixes the faults still open and closes the rest. It also sets a standing rule: Baton releases only when a
  project is stuck with no workaround, or money or data is at risk (MAINTAINING.md, "When to release").
  - AGENTS.md: a project works around Baton within the rules and raises it with the owner only when the work is
    stuck. It no longer suggests filing faults on Baton's repo.
  - Two runs never share a file:
    - Each reviewer identity writes its own diff, brief and findings (`<name>-reviewer<n>-r<round>`), and the brief
      is written only once the reviewer identity's lock is held.
    - `job.py revert-check <pr>` runs as a job named `revert-check-<pr>`, so reviews of different PRs don't wait on
      each other. The second reviewer of the same PR is told to wait on that job and use its result (#50).
    - The scratch worktree's name carries the process id, and only a dead process's leftovers are removed, so one
      reviewer's revert check can't delete the other's tree mid-run.
  - A paid run is recorded before it runs. A marker, `baton/paid-runs/<n>.started` in the git common dir (every
    worktree of the repo sees it), is created exclusively and the `Paid run` note is posted first; the result
    follows as a Note. Two calls at once, or a crash and a retry, can't spend
    twice on one approval.
  - The revert check:
    - One function splits a change into tests, generated files and source, for both the single-PR and the
      per-ticket paths. The single-PR path had counted generated files as source.
    - Only the line `revert-check` prints for a proof counts as one. Any other `Revert check:` line is refused when
      a reviewer records an approval; before, it counted as proved.
  - `--answer` must link the owner's own unsigned comment on that ticket. Before, it could link any comment as long
    as some unsigned one existed.
  - The orchestrator's note of the owner's words (`review --owner`) no longer counts as a reviewer's verdict on an
    implementer's PR. On the PRs the orchestrator opens, it still counts, as before.
  - A ticket filed from a PR isn't held by that PR when the PR's own ticket is blocked by it (`ticket.py block`), and
    the refusal says how to record that (#48).
  - While an implementer relay runs, `next`, `card` and `inflight` stop checking ready tickets once one is claimable.
    Before, they spent minutes on GitHub calls on a big board (#56).
  - `setup sync` refreshes a project's checked-in copy of the setup skill (#57).
  - Removed:
    - the mutation checks (`tests/mutation_check.py`, entries pinned to exact source lines; each fix keeps its
      regression test instead);
    - the word counts and other numbers in the docs that drifted every release.
  - Runtime code: 8,943 lines (was 8,971); the cap drops to match, from 8,972 to 8,943.

- **Baton 8.94.3: verify runs in a scratch worktree outside the checkout, and always installs; a Baton update merges with no review (2026-12-21, contract 8.94.3).**
  PATCH. Before a merge and in the revert check, verify ran in a scratch worktree under the main checkout's `.work/tmp`.
  With no packages of its own it silently borrowed the checkout's (Node resolves `node_modules` upward), which gave
  stale packages when the base added a dependency (#55) and made a bundler fail on a package file outside its root, so
  verify failed there and passed in any real checkout (#58). The earlier narrow fixes (#28, #45) compared dependency
  manifests to guess when an install was due. The scratch worktree now sits beside the agents' worktrees
  (`.worktrees/<repo>/.scratch-<checkout>-<name>`; a branch name can't start with a dot) and `install_command` runs in it every
  time, so nothing is borrowed and nothing is guessed. The manifest comparison and its `refs` argument are removed.
  The cost: every scratch verify now runs `install_command` when a project sets one; without it the failure says the
  scratch worktree has no packages, the revert check's too (it dropped that note). The folder also carries the calling
  checkout's name (`.scratch-<checkout>-<name>`): it is now shared ground, and both reviewers run the revert check
  on the same PR at once, so one name each would let one delete the other's tree mid-run. AGENTS.md also tells the orchestrator to establish whether Baton or the project
  causes a failure before calling it Baton's, and never to file it itself. The owner rule now has the orchestrator
  report as the owner's head engineer: the old text said the owner "knows the product and specs", so a stop message
  named work by spec number, code modules and Baton's own steps, words the owner never used. Names from inside the
  work now get said as what the thing does, changes are told by their effect on the product, and each ask says what
  it gets the owner. AGENTS.md word budget 379 → 429.
  A Baton update (`setup/sync-*`) now merges with no review: the owner wants an update to be like any skill's,
  updated and done, and a fresh reviewer reading the whole Baton diff cost a long loop for nothing they decide.
  `merge` asks no approval of a sync PR; it still runs verify, still needs the owner's words for a MAJOR one, and
  still merges main into the open spec and batch branches. bt-setup merges the sync PR in the same session. The
  first setup PR is unchanged: the owner merges it.
  - Runtime code: 8,971 lines (was 8,971).
- **Baton 8.94.2: no Baton-fault reporting; Claude Code roles can edit tickets (2026-12-21, contract 8.94.2).**
  PATCH. Agents filed faults in Baton itself as `baton` tickets in the project and offered upstream reports, which
  mixed up the two repos: agents put those reports in other places. All of it is removed: the `baton` label, the
  AGENTS.md line, bt-retro's and the report template's upstream offer, and `ticket.py`'s handling of the label.
  The Claude Code headless allowlist had no `gh` entry, so `gh issue edit` (a ticket's body or title, which the
  contract allows) was denied; it now allows `Bash(gh *)` as OpenCode's does, and the guard hook still decides
  which gh writes pass.
- **Baton 8.94.1: generated files don't count as a ticket's code in the revert check (2026-12-21, contract 8.94.1).**
  PATCH. The revert check split a ticket's files into test and source only, so a Godot `.uid` file beside a new test
  made a test-only ticket count as changing code: reverting the `.uid` left verify green and the check said FAILED,
  which blocks approval (anime-puzzle-game #76). Files the checkout's `.gitattributes` marks `linguist-generated`
  are now neither test nor source. A project marks its generated files once (`*.uid linguist-generated`); Baton keeps
  no list of engines or generators.
  - Runtime code: 8,972 lines (was 8,959); the line budget is raised to match.
- **Baton 8.94: the orchestrator reports like a colleague (2026-12-21, contract 8.94).**
  MINOR. Nothing about how the work runs changes; this is how it talks to the owner. The owner reads only the message
  a turn ends with, often hours later after other work; anything printed mid-turn scrolls away under tool output.
  Those messages came back in fragments and ticket numbers (the card pasted as printed, "Still working; nothing
  needs you yet."), with no link to the bigger goal and no say on what to do next or where.
  - *`AGENTS.md`, "Talking to the owner"* is rewritten around one analogy, never sample wording: report like a
    colleague to the engineer who handed them the job this morning and has been elsewhere since. Work quietly; the
    turn's last message stands alone, in full sentences: where this sits in the bigger goal, what changed and when
    (ticket numbers only in brackets: tickets are the agents' language), what went wrong and what was decided
    alone, what's next with a recommendation and why. It ends with what needs the owner, numbered, or the exact
    thing to type and whether it goes in this session or a new one. Same length (177 words, was 179).
  - *The card is facts, not a message.* `ticket.py card` is written from, never pasted. It gains a Clock line (when
    this session started, how long it has run, when the last piece landed), from times Baton already records, so
    it works in every harness; context size isn't shown, since not every harness exposes it. Its Next names the
    session (`/bt-think` goes in a new one), and owner items held during a build are asked when it stops, not
    mid-build: the card had said "answer what waits on you" while the loop said to hold them.
  - *Every turn-ending message is a status.* The fixed wait line ("Still working; …") and its once-only file are
    gone: a turn that ends while work runs ends with the owner message, written from the card.
  - *No owner lines mid-turn.* The batch-start "Tell the owner" cue and the batch-merged cue are removed; what they
    said reaches the owner in the next message that ends a turn.
  - *Openings and endings.* `/bt-resume` opens with a full recap for someone back after hours (where the work stands
    in the goal, what the last session did, what this one runs and where it stops), not "a line or two". `/bt-status`
    answers in the same voice from the card. After a wayfinder map, `/bt-think`'s ending names the specs it leads to
    and their order. The Report template gains "Where this sits", since the next session's recap starts from it.
  - Runtime code: 8,959 lines (was 8,991); the line budget is lowered to match.
- **Baton 8.93.2: Baton installs no GitHub Actions (2026-12-21, contract 8.93.2).**
  PATCH. Setup turned GitHub Actions on for a project without asking, and Actions minutes can cost money on a private
  repo; nobody had decided that. Both workflows only repeated what Baton already does locally: `ticket.py` lints what it
  writes and the `gh` guard refuses agents' direct writes, and `merge` runs verify on the merged result. Baton also no
  longer needs the Actions API: the owner's token will have no Actions permission.
  - Removed: the `agents-contract.yml` workflow, the `verify.yml.example` template, `setup ci` (`setup/ci.py`, its
    `--setup-step` and the `ci_setup_steps` key in `project.json`), the check that required the contract workflow,
    `ticket.py lint-event`, the `rerun` command with its `CI re-run` note, and the Actions-runs fallback in `merge`'s
    CI read. The setup skill no longer proposes a CI workflow or the `workflow` token scope.
  - Sync on an existing project removes `.github/workflows/agents-contract.yml` and `.github/workflows/verify.yml`
    when they are still the copies Baton wrote, with the folders they leave empty; one edited by hand stays and is
    reported. It also drops the `ci_setup_steps` key. GitHub refuses a push that changes a workflow file without the
    token's Workflows permission, so keep it until that sync is pushed, then remove it.
  - `merge` still reads `gh pr checks`, so a project's own red CI blocks it. No checks at all, or a token that
    cannot read them, no longer blocks or errors: local verify is the gate. A red check is fixed on the branch, or
    run again by the owner in GitHub.
  - Runtime code: 8,991 lines (was 9,128); the line budget is lowered to match.
- **Baton 8.93.1: `next` stays fast on big specs, and seven more dead ends from real runs are closed (2026-12-21, contract 8.93.1).**
  PATCH. Faults filed against 8.93: one regression it caused, two fixes it made for only part of their family, four
  dead ends in places its one-check-per-step design hadn't reached, and three older faults.
  - `next` works out each spec's stage once per call. 8.93 recomputed it for every ticket waiting on a `batch start`,
    so a spec of 31 tickets made one `next` take 23 minutes.
  - A PR GitHub reports as conflicting is a `conflict` blocker: the orchestrator's job, so a spec isn't called ready
    to ship and the owner isn't asked while its branch conflicts.
  - After Changes requested on a ship or batch PR, `next` names the fix-ticket job (`Changes requested` notes now
    carry the head) and offers no new review until the head moves; while the fix ticket is open, the PR waits on it.
  - With an implementer relay running, a ready ticket it will claim counts as work in flight, so `next` says to wait
    instead of "Report and stop".
  - A `Type: fix` ticket filed from a PR is no longer held until that PR merges: it fixes what the PR exposed, and
    the PR's merge may be waiting on it.
  - With one harness, a ready ticket outside any batch (a fix filed from a ship review, or one sent back for a
    conflict) is dispatched to an `implementer#1` sub-agent, where `next` said nothing was left.
  - Starting a review on a ship PR whose body has no signature line no longer crashes; its Dependencies section
    goes at the end.
  - Every scratch tree that runs verify (`merge`'s own run and the revert check, as well as the base merge) installs
    a PR's new packages first, through one routine.
  - A ship PR's `## Dependencies` section is filled from the landed PRs when its review starts, by the same code as
    a batch PR's, so it no longer reaches `merge` without one.
  - The revert check keeps the script the verify command runs at the PR head, so a gate added to it counts as proof.
  - Housekeeping removes prunable worktrees that are on a branch (every commit stays on it) and lists a detached one
    once, under waiting on the owner, instead of repeating a skip line every run.
  - Ticket lint warns when a test in `## Verify` is one the project's verify command never runs, since the revert
    check runs only that.
  - MAINTAINING.md's fix procedure adds two families, waits that wait on each other and cost that grows with the
    board, and finding a family's members now means searching every call site, listed in the PR. A check `next` runs
    per ticket or PR gets a test on a board of 20 or more that counts its calls.
  - The runtime cap goes from 8,983 to 9,128 lines: the conflict and changes blockers, the relay wait, dispatching
    a ticket outside a batch, the shared
    install routine and Dependencies code, tidy's owner items and the lint warning.
- **Baton 8.93: one check per step, so `next` never offers what a command refuses, and a written way to fix Baton (2026-12-19, contract 8.93).**
  MINOR. Most Baton faults since 8.0 have been dead ends: `next` offered a step and its command refused it, or a
  command refused and no step was anyone's to clear it. The cause was one rule written twice, once where `next`
  (or the ship stage, or the owner list) decided a step was ready and again where the command checked it, and each
  fix taught `next` one more condition. Runtime code grew at 22 of 26 releases since 8.0, and faults kept arriving at
  about one per five merged PRs in the projects that run Baton. 8.92 shared three of `merge`'s checks with `next`;
  this release does it for every check `merge`, `claim` and `check --promote` can read without acting, fixes the
  open faults from real runs, and writes down how to fix Baton so that the count falls.
  - `ticketlib/rules.py` (new): a refusal `next` has to know about is a `Blocker` with a code, and one table,
    `FIXES`, says who clears each code: a job `next` gives the orchestrator (its sentence lives in the table), an
    owner item, a note to act on and check again, a wait for work already in flight, or never. `tests/test_rules.py`
    reads the source and fails on a code with no row, or a row no code uses.
  - `merge_blockers` now holds all of `merge`'s read-only checks: the verify command, the tickets' status, the PR
    body, the owner's go-ahead and owner-review files, the batch target, the verdict, the base, the ship's Cleanup
    note and red CI. `merge` refuses with the first; `next`, the ship stage and the owner list read the same list,
    and their own copies (`ready_for_review`, `handed_off_done`, `planning_pending`, `owner_blocker`,
    `verdict_blocker`, the ship stage's Cleanup check, the owner list's own test) are deleted. Fixed with it:
    - A reviewed ship PR still missing its Cleanup note was listed as waiting on the owner, so the owner's yes met
      a refusal; it is now only the orchestrator's close-out job.
    - A PR that `merge` would refuse for its body is the orchestrator's job to fix (or to send back to its
      implementer, when it closes a ticket), never offered as a merge. A ticket PR whose `Closes` names a ticket that
      can't be read is one of these; `merge` used to stop with a GitHub error there.
    - A PR, into any branch, is an owner item only when only the owner can clear what blocks it, so an unreviewed one
      gets its review first; the owner list's text comes from the `FIXES` row. A PR from a branch that isn't a
      ticket's (the owner's, or a bot's), whatever its body says, and a setup PR not into main are owner items: agents
      can't close them, and no edit to a body changes a base. A ticket PR into the wrong base can't be retargeted
      either, and `handoff` now refuses one: when it is its ticket's own PR the orchestrator sends the ticket back
      so its implementer opens a new one, and when a later handoff has replaced it, it is the owner's to close.
      `own_pr` is the one answer to which PR is a ticket's own: it is, unless a done handoff posted after the PR
      opened names another (the first `PR #<n>` in its `Did:`, the one `handoff` checked). A stuck or partial
      handoff, or a claim released before its handoff, no longer changes the answer. `merge_blockers` asks it
      before the ticket's status, so a replaced PR stays the owner's to close after its ticket lands, and its
      ticket is never listed as waiting on the owner for it. A done handoff must also come from the branch its
      claim names, so every PR `handoff` admits is one `merge` reads as the ticket's. The
      Small fixes ship PR gets its review, Cleanup and merge from `merge_blockers` like any PR, and each later ship
      of that standing spec needs a Cleanup note newer than the spec's last Shipped note.
    - One function, `closing_issues`, lists a PR's tickets for `merge`, `next` and the owner list, closed ones
      included, and a setup PR's Baton faults left out. A setup PR that fixes a Baton fault was neither reviewed nor
      merged, because `next` waited on the fault's status; it now gets its review and merge jobs. A PR whose ticket
      was closed (a duplicate, say) was offered as a merge that `merge` refused; it is now an owner item ("its ticket
      is closed: reopen it, or close the PR"), since agents can do neither.
    - `next` never offers the orchestrator the merge of a ticket PR into a batch/* branch, which is its
      implementer's (`merge --batch`), but does give it what blocks such a PR that only it can clear. A stale one from
      an ended batch is sent back once, and no longer comes back as a job again and again.
  - `claim_blockers` and `promote_blockers` do the same for `claim` and `check --promote`, and `next` offers Build and
    Promote from them. A ticket that fails its template check is now a job for the orchestrator instead of sitting
    unpromoted with nothing said; a ticket that must still wait is told to wait first. A blockers function never
    raises on a ticket's own data, since `next` runs them for every open ticket and PR and one raise failed it for
    every role. A ticket with two status labels, added by hand, raised in all three, and `set` raised on it too, so
    nothing could repair it; it is now an orchestrator job, and `set` (orchestrator only) keeps one of the statuses
    the ticket has, even `in-progress` or `landed-on-integration`, drops the others and records which it had.
    Keeping `in-progress` or needs-info records a plain note, so a live claim survives the repair; any other kept
    status ends the claim, as every orchestrator status change does, and `in-progress` with no live claim can't be
    kept, since nothing could hand it off. Leaving an owner stop for another status takes the owner's words, as
    leaving one does; keeping either of two owner stops takes none. A `Blocked by:` line naming
    an issue that doesn't exist blocks nothing, and is a problem `check` reports, where it raised. `open_blockers` is
    the one place a ticket's blockers are resolved: `claim`, the batch frontier, the spec stage's wait list and
    `batch start`'s refusal all read the numbers it returns, where the last two read the body line and raised on a
    missing issue. A ship PR whose `Part of` names an issue that doesn't exist is a body job, where it raised in
    `next` and `card`. A spec named by a closing word is a body job, never a wrong base.
  - A Small fixes ticket whose branch was still behind main after a ship was refused at `claim` with "the
    orchestrator merges main into it", which no step did. `claim` now brings main into that branch itself (an open PR
    on it keeps its approval through a `Base merged` note) and prints what it did; a conflict still refuses, and the
    refusal says what to do first and then carries the merge's own line, since a relay keeps only a clipped refusal.
  - `merge` decided whether to run `install_command` by comparing the merged result with the caller's checkout
    alone. It now runs it when a dependency manifest differs from the PR's base or from the caller's checkout, whose
    packages the scratch tree borrows.
  - `next` reads each PR's changed files and each spec's integration branch once per run, where it asked GitHub
    again for every check that needed them.
  - The revert check's result word has one meaning, decided in one place: `revert_result` in `revert.py`, which the
    approval gate reads. The gate refused `n/a (verify can't run with the change reverted)`, a line the check itself
    printed; that result is now written inconclusive (the reviewer judges the PR's `Red run:`, as for a reverted tree
    that doesn't build), and a head that fails verify is written FAILED. The exit code agrees: 1 only for FAILED. In
    a batch, a ticket whose verify can't run no longer ends the check: the other tickets are still checked, so one
    that fails is still caught.
  - `handoff` works out a bug ticket's red proof itself. `--no-red-proof` given on a branch that already has its
    failing-test commit is dropped with a note, instead of being recorded and shown to the owner as missing proof.
  - The relay judges a run by what `ticket.py` recorded, never by the harness's exit code. `relay.py review` exits 0
    only when a new verdict signed by its identity is on the PR; otherwise it exits 3 and shows the run's last words
    (its last `REFUSED:` line and its last line). A halt for no progress carries those words to `next` and the state
    file, never to GitHub or the owner's notifier, which gets the reason and the log's path. When the routine loop
    stops on a review run, its Note names `relay.py log` instead of copying the run's output. The "2 sessions in a
    row failed" halt is gone: a session that made progress isn't a failure because its harness exited non-zero.
    `review --brief` is gone (`--pr` writes the brief).
  - Smaller fixes: `closing_issues` skips only a ticket GitHub can't find, so a failed read no longer turns a valid PR
    into a body job or drops a ticket on `merge`'s resume; the batch revert check no longer reads an arrow in a merged
    PR's title as a result; a changes verdict on a setup PR leaves its Baton fault's status alone; `review` reads the
    owner's rulings from the tickets it already loaded, so a `Closes` number GitHub can't find no longer raises there.
  - Skills: `bt-to-tickets` has a ticket that deletes or moves something name every reader it leaves without a source
    (and the fresh review checks it), and settles open tickets from before the spec that touch what the spec
    deletes, renames or reworks. `bt-code-review` gives a copy of existing code one reading, Important as a Fit
    **Reuse** finding, where it said both Important and always advisory, and a Fit finding counts by citing the
    existing code. `bt-implement` acts on findings cited as `bt-code-review` defines, and takes the red proof once per
    branch.
  - `ticket.py block <n> --by <m> --remove` drops a blocking edge that gates nothing, from GitHub's edge and the
    body's `Blocked by:` line together (orchestrator only). It refuses when that would leave two tickets touching the
    same file with neither waiting on the other. Nothing could remove an edge before, so a review's finding that
    one gates nothing couldn't be acted on.
  - AGENTS.md: a question still unanswered is asked again in full at the end of the orchestrator's last message only
    if the owner has written since it was asked; otherwise one line points at it, since it is still the last thing
    the owner read. AGENTS.md grows by 10 words; its budget goes from 370 to 379.
  - MAINTAINING.md has "How to fix Baton": reproduce it, name the family and find every member, fix the cause by
    deleting, fix it for every harness or for none, keep judgment faults in prose, and keep the code from growing.
    `tests/test_contract.py` caps the runtime code (`template/tools`, `setup/` excluded). This release sets the cap at
    8,983 lines, up from 8,836. `next`, `review`, `housekeep` and `watch` lost 52 lines of copied checks.
    The new table (57 lines), the relay's verdict read and last words, the revert check's one result word, `claim`'s
    merge of main, and the review fixes (one base rule, who owns a replaced PR, owner items for PRs nobody else can
    clear, a closed spec's tickets, a failed read never taken for a missing ticket, two status labels that keep a live
    claim, a missing blocker, a PR replaced only by a done handoff) and removing a blocking edge added 199. A later
    release that needs room deletes code first.
- **Baton 8.92.2: a landed blocker no longer stalls a batch, a mid-batch report no longer ends it, and two checks stop misreporting (2026-12-19, contract 8.92.2).**
  PATCH. Four dead ends from real runs.
  - A batch stalled on a blocker that had already landed, and could not resume after a mid-batch report. A landed
    ticket stays open until the ship, and `merge` removed the blocking edges it held, but GitHub could gain an
    edge onto it afterwards, and then `claim`, `batch next` and `batch start` counted it as open. One helper,
    `blocker_done` in `model.py`, now says when a blocker no longer holds its dependant back: it is closed, or
    landed on the integration branch of the dependant's own spec (under another spec the code isn't on the
    dependant's base until the ship, so it still blocks). `open_blockers` reads the native edges and applies it,
    with the body's `Blocked by:` line as the fallback; the check, the waits lists in `batch` and `next` use the
    same helper. `unblock_dependants`, its call in `merge` and housekeep's edge-clearing step are deleted: the edges
    no longer need removing.
  - An implementer's `Batch report` posted midway (a session ending with work still ready) counted as the end of
    the batch, so `next` told the orchestrator to end it and offered the implementer nothing. A report now ends a
    batch only when nothing in it can be claimed; until then the batch job is still offered.
  - The revert check could never pass for a ticket that a later ticket overwrote. Where it won't reverse at the tip
    it checks the ticket in its own merge commit, but a green verify there says nothing, because nothing at the
    tip can change that old tree, and it was reported as FAILED. It is now inconclusive (exit 0). A ticket that
    reverses at the tip and still passes verify reverted fails as before.
  - `batch end` rewrote the test count the orchestrator gave in `--probes`, replacing a trailing `N/M` with
    the landed count. It now keeps `--probes` as given on the PR's Probes line; the landed count is in the
    Summary ("landed N/M: ...").
- **Baton 8.92.1: a late fix that adds a dependency no longer leaves the batch PR unmergeable (2026-12-19, contract 8.92.1).**
  PATCH. A dead end. A finding on the open batch PR is filed as a fix that joins the batch. If that fix added a
  dependency, the batch PR's diff then changed a manifest, but its body listed none of the new dependency, so
  `merge` refused the batch PR ("needs a filled-in `## Dependencies` section") and nothing said who should fix
  the body. The cause: `batch end` wrote the batch PR's body once, with the dependencies of the tickets merged
  by then, and on a rerun it only said "already exists; reusing it" and never touched the body. The rerun is
  real, since `next` offers `batch end` again once the fix has landed. Now that path calls one helper,
  `refresh_batch_dependencies`, which sets the open batch PR's `## Dependencies` section to what the merged
  tickets list (the rest of the body and the signature line stay as they were) and edits the PR only when the
  section changed.
- **Baton 8.92: one answer to "what kind of PR is this?", and `next` asks the gate `merge` asks (2026-12-19, contract 8.92).**
  MINOR. Two dead ends the 8.91 walker found: `next` asked the owner "ready to ship?" while the ship PR's CI was
  red, so `merge` refused after their yes and nothing pointed at `ticket.py rerun`; and `next` never offered a
  review or a merge for any PR into main, so a setup or sync PR sat with no job (and the idle note said only the
  owner could move it, even for a MINOR sync that merges without them). Both had one cause: about 45 checks
  across `approval`, `merge`, `nextjob`, `planning`, `review`, `tickets`, `audit`, `model` and `relay.py` each
  answered "what kind of PR is this?" with their own branch-prefix test, and `next` kept its own approximation
  of `merge`'s gates. Where they disagreed, `next` could offer what `merge` then refused (the orchestrator's
  own verdict on its setup PR was valid to `merge`, not to `next`).
  - `model.py` now holds one table, `Kind` and `pr_kind(branch)`: ticket, batch, ship and setup PRs, each with
    who opens it, whether the orchestrator may post its own verdict, whether a configured second reviewer is
    needed, what its body carries (`Closes`, `Part of` or only a signature), whether a test change needs a
    `Red run:`, and whether it merges into main only. Every prefix test reads it; `is_aggregate`,
    `orchestrator_may_post_own_verdict`, `AGGREGATE_PREFIXES` and `SETUP_PREFIX` are gone.
  - `merge.py` has the readiness check as one set of functions: `owner_blocker`, `verdict_blocker` and the CI
    refusal, composed by `merge_blockers`. `merge` raises the same messages at the same steps; `next` and the
    spec's ship stage read the same blockers. `next` offers "Merge PR" only when nothing blocks it, names a
    review for a PR with no valid verdict (setup PRs into main included), and puts red CI on the ship PR into
    its existing red-CI line (`ticket.py rerun <pr>`) before the owner is asked to ship. A PR into main that
    needs the go-ahead (a MAJOR sync, a ship PR) is an owner item, unless its CI is red; a MINOR sync never is.
    Red CI is the orchestrator's to act on, so the idle note says to act on it and check again, and no longer
    says to stop or that only the owner can move it.
  - The two walker dead ends are now ordinary passing tests in `tests/test_flows.py`, and a MAJOR sync is
    walked there too. New regression tests cover the red ship PR, the review and merge of a setup PR (also on the
    orchestrator's own verdict) and the owner items; mutation entries cover each readiness branch.

- **Baton 8.91: a test that walks whole specs looking for dead ends, and commands cleared at planning (2026-12-19, contract 8.91).**
  MINOR. Most recent bugs were dead ends: Baton told a role to do a step and another part of Baton refused
  it, or nothing could do it. Each part was right alone; nothing checked that what Baton asks for is accepted.
  - New `tests/test_flows.py`: it plays the orchestrator, implementer, reviewers and owner through whole
    specs against the fake GitHub, doing exactly what `next` says through the real commands. It fails on a
    refused step, a stall with the spec unshipped, a loop, or the owner being asked anything between approving
    the spec and the ship question. Flows: a plain spec, changes requested, findings on the batch and the ship
    PR, CI failing once, a second reviewer, owner-review files and dependencies cleared or not, setup PRs. A
    job sentence it doesn't know fails the test, so a new kind of job must be taught to it. It caught #34
    before the 8.90.2 fix, and three dead ends nobody had reported, fixed here:
    - `housekeep` couldn't record the note `next` asked for once the last spec had shipped and closed, so
      "Housekeeping due" repeated for ever. Both now name the spec from the same list.
    - A batch whose tickets changed a dependency manifest could never merge: the batch PR's body listed no
      dependencies and `merge` refused it. `batch end` now copies its ticket PRs' Dependencies lines.
    - The ship question counted the PR's signature line as an uncleared dependency when Dependencies was the
      body's last section. The lint, the ship question and the batch PR now read those lines through one
      function.
  - A ticket's Verify is checked when it is filed or made ready (`new`, `quick`, `check`, `check --promote`):
    each command a headless role's harness allowlist refuses (OpenCode's `permissions`; Claude Code's
    `--allowedTools` and `permissions.allow`) is reported, naming the role. What a role may run is fixed at
    setup and the Verify is written at planning; before, they first met mid-build, where neither the
    implementer nor the reviewer could run the ticket's checks. The way out is a Verify the roles may run, or
    the command cleared in the spec's Owner clearances (`Commands:`) and its allowlist rule added in a setup
    PR. The project's verify command is exempt, and `job.py run` stays refused. Setup and `ticket.py` share
    one permission matcher, moved into `harness.py`. A test checks that every `ticket.py` and `job.py`
    command the skills name is allowed by the sample OpenCode allowlist (Fixes #35).
  - Two dead ends the walker found are marked as expected failures until 8.92: the owner is asked to ship
    while the ship PR's CI is red, and `next` offers no review or merge for setup PRs into main.
- **Baton 8.90.2: a fix from a ship PR's final review no longer waits for the ship (2026-12-19, contract 8.90.2).**
  PATCH. A fix ticket filed from a ship PR's final review (`new --from <ship pr> --parent <spec>`) could not
  be promoted until the ship PR merged, so the owner's wish to fix review findings before shipping deadlocked:
  the fix waited for the ship and the ship waited for the fix. The cause is one rule with two callers: a
  ticket filed from an open PR waits for it, because its base branch lacks that PR's code. But a ship PR's
  head is the spec's integration branch, the very branch the fix builds on, so its code is already there. 8.8
  had patched the same fault for batch PRs with a separate exception at each of the two places that ask
  (`check --promote` and `next`/`housekeep`). Now `source_pr` itself ignores an open PR whose head is the
  branch the ticket builds on (its batch branch, else its spec's integration branch), so both places agree
  and the two batch exceptions are gone. A fix filed from a ticket PR still waits for that PR to merge
  (Fixes #34).
- **Baton 8.90.1: re-running a flaky CI job, and a relay that wakes on a push (2026-12-18, contract 8.90.1).**
  PATCH. Two faults from real runs.
  - New `ticket.py rerun <pr>` (orchestrator only). `next` told the orchestrator that a PR whose CI itself
    failed "merges once CI is re-run", but no agent could re-run CI: the gh guard refuses `gh run rerun`.
    The command runs only the failed jobs of the workflow runs at the PR's current head commit, through the
    contract path. It works once per head commit: it posts a signed `CI re-run` note naming the commit and
    the workflows, and a second call at the same commit is refused, because a second failure there is real.
    With nothing failed it refuses. The PR comment is the only record (Fixes #30).
  - An implementer relay could sit idle with a ready ticket (issue #31). It ran a full `next`, and retried
    a refused claim, only when the board's newest-updated issue or PR changed. A claim can be refused for a
    reason that clears with no board change at all: "the spec branch is behind main" clears when main is
    merged into it and pushed. The relay's "has anything changed?" stamp now also holds the heads of origin's
    branches (one `git ls-remote`, no GitHub API budget), so a push anywhere counts as a change, both for a
    full check and for retrying a refused claim. The issue's guess, a probe tag shared with other processes,
    was not the cause: the relay keeps its own tag. `latest_update`'s docstring said otherwise and is fixed
    (Fixes #31).

- **Baton 8.90: one place for each rule, the worktree you're in, and end-to-end tests (2026-12-17, contract 8.90).**
  MINOR. The recent bugs came in families: copies of one rule drifting apart, code assuming the main
  checkout is the project, and no test walking a real path from start to finish.
  - How a role is launched is now one function (`harness.role_command`): the relay's implementer
    sessions, `relay.py review` and `setup smoke` all build their command through it, so a smoke test
    proves the argv the relay really uses. Role names come from one list.
  - "Find the project" picks the worktree you're in when it is installed, else the main checkout, as
    the help always said. The one-off patches in `setup extras` are gone. `setup check` run in a linked
    worktree no longer fails on a missing `.work/`, which is made there when first used.
  - New `install_command` in `project.json` (default empty, off): `ticket.py merge` runs it in its scratch
    worktree before `verify_command` when the PR changes a dependency file, so a PR that adds a package
    no longer fails verify on the main checkout's old `node_modules` (issue #28). The refusal now says
    verify failed in a scratch worktree with the base merged in.
  - `tests/test_end_to_end.py`: real git, only GitHub faked, for a second-reviewer review, setup run from a
    linked worktree, and a package-adding merge.

- **Baton 8.89.1: the owner's words from chat approve owner-review changes (2026-12-17, contract 8.89.1).**
  PATCH. A PR into main that changes owner-review files (the project's settings, dependency
  manifests, paths the owner listed) waits for the owner's approval. The built-in way to give it
  from chat, `ticket.py review <pr> approved --owner '<their words>'` recorded by the orchestrator,
  never worked on a PR the orchestrator opened (every setup PR, and ship PRs before 8.88): `merge`
  took it for the orchestrator approving its own work, and recording it demanded a `Revert check:`
  line, which is a reviewer's test evidence. Both are fixed, so only a comment posted on GitHub
  is no longer the sole way. The owner's words are still required.

- **Baton 8.89: the status card (2026-12-17, contract 8.89).**
  MINOR. Released together with 8.88. The owner's request: every start and end should be as
  plain as a program's, and they should never need to remember a skill name.
  - *`ticket.py card`.* A few fixed lines worked out from the board: Done (specs shipped this
    session, tickets landed), Left (each spec as "spec k of N" with where it is), Waiting on you
    (numbered), Stopped (only when a relay has), and Next (the exact thing to do or type, such as
    `/bt-resume` in a new session, carrying on here, or `/bt-think` when nothing is left).
  - *Where it shows.* Every stage's end and every stop closes with the card exactly as printed
    (AGENTS.md), and `/bt-status` now shows it. The agent's own explanation stays above it.

- **Baton 8.88: the owner is asked at the start and the end, not the middle (2026-12-17, contract 8.88).**
  MINOR.
  - *No owner approvals mid-build.* A PR into a spec's integration branch no longer waits for the owner
    when it touches owner-review files or dependency manifests: it merges after the reviewer's Approved.
    PRs into main are gated as before.
  - *Clearances at the start.* Before the owner says go, the spec lists what the build would need them
    for (new dependencies, owner-review paths, money, one-way choices) in `## Owner clearances`, with
    `Dependencies:` and `Paths:` lines naming what is cleared. Approving the spec covers them.
  - *The ship lists the rest.* The ship question names the owner-review files and new dependencies the
    spec did not clear, and the owner's go-ahead to ship covers them.
  - *Owner-gated PRs get reviewed.* `next` skipped a PR that touched owner-review files, so it never got
    its review (issue #21). It is now offered for review like any other.
  - *Minor findings carried forward.* Minor-only findings never block an approval and never become a fix
    ticket; they go to the final branch review (issue #23).
  - *Survey after each ship.* The architecture survey is due once a spec has shipped, after the retro,
    and names that spec (issue #25). `survey_every_merged_tickets` is opt-in, default 0.
  - Declined: a fallback provider (issue #24).

- **Baton 8.87.3: four small fixes (2026-12-16, contract 8.87.3).**
  PATCH.
  - *reviewer2 gets the extras the first reviewer gets.* `setup extras enable Playwright --roles
    implementer,reviewer,reviewer2` stored reviewer2 but left it out of the Extras section that
    sessions read, so the second reviewer never got the line. It now does, and `setup check` warns
    when a role chosen for an extra is missing from that section.
  - *A bad `stall_minutes` can't break the loop.* An empty or non-number value now means the
    default 60, and a negative one means off.
  - *The stage-boundary message names the spec that shipped last,* not the highest-numbered one,
    when two ship in one session.
  - *`setup progress` reads all three parts of a version,* finishing the switch 8.87.1 started.

- **Baton 8.87.2: setup no longer suggests Playwright (2026-12-16, contract 8.87.2).**
  PATCH. The owner's decision. Setup's extras question now offers Context7 or DeepWiki only,
  the machine survey no longer checks for node, npx or a browser for Playwright, and the
  project profile's note on Playwright is gone. Nothing new is suggested in its place. The
  extra itself stays, so a project that already enabled it keeps it.

- **Baton 8.87.1: a stopped implementer is noticed, and three small fixes (2026-12-16, contract 8.87.1).**
  PATCH. The first release with a third version number, for small fixes between minor releases.
  - *The second reviewer runs as itself.* `relay.py review --role reviewer2` used reviewer2's
    model but launched with the role name "reviewer", so on OpenCode it loaded the first
    reviewer's agent file. It now launches with the role it was given.
  - *`setup extras` changes the worktree it runs in.* Run from a worktree, it wrote the main
    checkout's `project.json` and said it had worked. It now writes the worktree it runs in.
  - *The setup check knows Baton's own hooks folder by its full path.* A hooks path written in
    full was called "another hook manager". It now counts as Baton's own; `--fix` rewrites it
    to the short form, so each worktree runs its own copy. A real other manager still warns.
  - *A stopped implementer can't go unnoticed.* A relay that halted mid-ticket left its ticket
    claimed, so `next` counted it as work in progress and the routine loop waited out its time
    limit. Now `next` names any halt first, as the orchestrator's job; a relay whose process died
    without saying so counts as halted; the loop exits on a halt, which wakes the orchestrator
    that started it; and with work in flight and nothing moving for `stall_minutes` (default 60)
    the loop stops with a note. These are plain checks of files and the board, no model reads
    anything, and the orchestrator gets one line. `relay.py stop` clears a halt that shouldn't restart.
  - *Three-part versions.* Setup and `merge` read `a.b.c`; a patch sync merges as routine.
    Projects still on 8.87 or earlier run the old reader once: their sync to 8.87.1 needs the
    owner's go-ahead to merge, and their `setup check` won't flag it as available.

- **Baton 8.87: clear stages, and plain talk with the owner (2026-12-15, contract 8.87).**
  MINOR. Nothing about how the work runs changes; this is about knowing where you are.
  - *Stages.* Work runs in three stages: think, plan, and build one spec. Each now says
    when it starts what it does, what it won't do and what comes next, and when it ends
    what's done and how to start the next. `/bt-think`, `/bt-plan` and `/bt-resume` open
    that way, and no stage starts the next one by itself.
  - *One spec at a time.* `next` used to start the next spec's batch while the last one
    was still building or waiting for "ship it", so the owner's "ship it?" came only once
    everything else was idle. Now no batch starts while another spec builds or waits to
    ship. The first batch after a ship in the same session is a stage boundary: the
    orchestrator tells the owner the spec is live and which comes next, and asks whether
    to carry on here or in a new session with `/bt-resume`.
  - *Talking to the owner.* One principle in place of a list: write for someone who knows
    the product and the specs but has never seen the code or the board, so every word must
    mean something to them. Questions go at the end of its last message, and asking ends its turn, so a question
    is never buried under more work; one still unanswered is asked again there in full.
    After a question from the owner it answers, then goes back to the stage's work, and
    what the owner says wins. AGENTS.md grows by 23 words; its budget goes from 350 to 370.
- **Baton 8.86: three faults from the live projects (2026-12-15, contract 8.86).**
  MINOR.
  - *A big ship couldn't merge.* `merge` read the PR's changed files from
    GitHub's diff, which GitHub refuses past 20,000 lines or 300 files. It now
    reads the paged list of changed files when the diff is refused.
  - *The `.gitignore` check differed between machines.* `setup check --fix`
    folded the skill folders into one `bt-*` line only when no other folder
    on disk shared the prefix, so an untracked local skill folder changed the
    block, and a clean checkout then failed the check. The block now always
    names each folder, so it is the same everywhere.
  - *Small fixes work on a stale branch.* `claim` now refuses a Small fixes
    ticket while that branch is behind main (the merge after a ship didn't
    reach it, say from a conflict), and says to merge main into it first.

- **Baton 8.85: the rest of 8.84 (2026-12-15, contract 8.85).**
  MINOR. 8.84 stopped `next` offering to promote a `baton` issue, but the
  routine loop's `housekeep` still promoted it by itself, and `check --promote`
  accepted it. Both now leave it alone: `check --promote` refuses it.

- **Baton 8.84: Baton faults filed in a project stay out of its work (2026-12-14, contract 8.84).**
  MINOR. A project files a fault in Baton itself as a `baton`-labelled issue,
  for the owner to report upstream. Two things went wrong with it:
  - *Merging the sync that fixes it.* A `setup/sync-*` PR whose description
    said "fixes #5" couldn't merge: `merge` took #5 as its ticket and refused
    because #5 never had a handoff. A `setup/*` PR now ignores the `baton`
    issues it names, and GitHub closes them when it merges into main.
  - *`next` offered to promote it* to the project's implementer. It no longer
    does; a `baton` issue isn't the project's work.

- **Baton 8.83: a ship PR's revert check survives conflict-resolving merges (2026-12-14, contract 8.83).**
  MINOR. On a spec of 19 tickets, one ticket's merge had resolved a conflict, so
  its changes reversed neither at the tip nor at its own merge. The whole check
  then failed, and the approval gate refused its line. That ticket now counts as
  n/a (its ticket PR carried its own Red run) and the check goes on. With no
  ticket checkable at all, the line says "inconclusive", which the gate accepts.

- **Baton 8.82: two leftovers from issue #6 (2026-12-12, contract 8.82).**
  MINOR.
  - *`next` and red CI.* `next` offered "Merge PR #n" for an approved PR whose
    CI had failed, though `merge` refuses it, so the orchestrator got the same
    impossible job again and again. It now skips that PR and says CI is red,
    why to look, and what to do.
  - *A rewritten upstream.* `home.py` stopped when Baton's history was
    rewritten, because a fast-forward can't follow it. The cache is never worked
    in, so it now moves to upstream and keeps the old tip on a
    `before-rewrite-<sha>` branch.

- **Baton 8.81: `setup sync` stays in its own checkout (2026-12-12, contract 8.81).**
  MINOR. Run in a linked worktree, `sync` wrote the update into the main
  checkout instead, on top of the owner's uncommitted edits (issue #6). It now
  writes to the checkout it runs in. Contract versions are major.minor whole
  numbers, so 8.81 follows 8.8.

- **Baton 8.8: the routine loop, a second reviewer and proof of red (2026-12-10, contract 8.8).**
  MINOR. Proved in the sandbox before any project uses it.
  - *`relay.py loop`.* In the pilot the orchestrator spent most of a long session
    on steps that need no judgement, and wrote its own script to do them. The
    loop now does only those: merge an approved PR, promote, housekeep, end a
    batch where nothing landed, start a relay, and review a ticket PR when the
    reviewer runs on another harness. Any other job stops it, printed as `next`
    printed it, for the orchestrator to do. An unexpected outcome stops it with
    a signed "Loop stopped" note on the spec, which the retro reads. Nobody
    starts it by choice: when `next` prints a routine job it adds a line saying
    to start the loop instead, and while the loop runs (a pid lock) `next` hands
    out nothing.
  - *`relay.py review --pr <n>`* writes the review brief itself (the diff from
    `git diff base...head`, the tickets, the round, the findings path).
    `--role reviewer2` launches the second reviewer on its own harness.
  - *A second reviewer, opt-in.* With `roles.reviewer2` set, batch and ship PRs,
    where one review is the only gate, need an approval from each role, by two
    different reviewers (`review <pr> approved --second`). Unset, nothing changes.
  - *The red run.* A ticket PR that changes tests needs a `Red run:` line: the failing
    output from before the fix, or `n/a (<why>)`. Checked at merge and handoff.
    A batch or spec PR needs none: its tickets' PRs carried theirs.
  - *OpenCode sub-agents sign as themselves.* A sub-agent's shell inherits the
    orchestrator's `AGENT_SIGNATURE`, and the allowlist refused a `VAR=` prefix,
    so a reviewer sub-agent couldn't record its verdict. The profile allows
    `AGENT_SIGNATURE=<id> python3 tools/agents/ticket.py *` for implementer#1,
    reviewer#1 and reviewer#2 by name; `check` warns when one is missing.
  - *Sandbox fixes.* A batch's revert check proves a ticket whose lines a later
    ticket edited at that ticket's own merge, not n/a. `next --fresh` (bt-resume)
    starts a session even right after the last one. `relay.py stop --all` with
    no relays prints "no relays", not REFUSED.
  - *Merge with a fine-grained token.* Such a token can't be given the Checks API,
    so `merge` couldn't read CI and refused every PR. When GitHub refuses that
    read, `merge` reads the head's Actions runs and commit statuses instead
    (other apps' check runs aren't seen); if those fail too, it names the
    permissions to add.
  - *Sandbox run 4.* A fix ticket filed from an open batch PR joins that batch
    and builds on its branch: before, it waited for the batch PR to merge, which
    its own review blocked. After `/bt-resume`, a batch held only by claims from
    before it gets a `next` job to release them, so the batch can be dispatched
    again (the sub-agents holding them ended with the last session).
  - *Revert check: inconclusive.* When the reverted code doesn't build (a type
    error, a missing import), the check says so instead of counting it as
    caught; the reviewer then looks at the Red run.
  - *A fresh session at a natural break.* After a batch ends or a spec ships, if
    this orchestrator session has posted three Reports, `next` says to offer the
    owner a fresh session with `/bt-resume` in the next Report. No takeover
    guard: nothing identifies a session reliably across harnesses.
  - *The sandbox* (`sandbox/`, outside `template/`, never installed): a public
    test repo, `baton-pantry`, a seed project, two fixed specs, an owner bot,
    counts and one command (`sandbox/run.sh <branch>`) to run a release
    candidate end to end on free or cheap models. The agents set up from a
    sparse checkout without `sandbox/`. `MAINTAINING.md` makes it a release step.

- **Baton 8.7: fixes from a two-day pilot run (2026-12-10, contract 8.7).**
  MINOR. Each item is a fault seen in a real run, fixed with the smallest change
  and one regression test; no new settings, modules or mutation entries.
  - *Stale board copy.* `next` kept naming jobs already done (housekeeping right
    after `housekeep`), because the local copy's cheap "anything changed?" probe
    to GitHub lags a write by seconds. Any `gh` write through `ticket.py` now
    marks the copy, and the next sync fetches regardless of the probe.
  - *Batches with nothing claimable.* Builders were sent to batches whose every
    ticket waited on an open blocker elsewhere; six batches ended empty. `next`
    no longer hands out or offers to start such a batch, `batch start` refuses
    and names what it waits on, the idle note says which spec waits on which
    blocker, and ending a batch where nothing landed needs no `--probes`.
  - *Fix tickets from an open PR.* A fix filed with `new --from <pr>` became
    claimable before that PR merged, so it was built on a branch without the
    code it fixes. It now waits, and `check --promote` names the PR.
  - *`block` repairs the body* when GitHub already has the link; `batch start`
    had refused 14 times and the body was patched by hand.
  - *Retro before the survey.* `next` offered the architecture survey ahead of
    the retro; with the survey ignored, the retro never ran after a ship.
  - *Merge waits on pending CI checks* instead of refusing; a failure still
    refuses.
  - *`setup ci --write` keeps the recorded setup steps* when none are passed; it
    used to drop them and record none.
  - *Draft placeholders.* `lint ticket` accepts `#NN01` for a ticket not yet
    filed; filing still refuses it.
  - *Guard.* `gh issue edit --title` is allowed. Raw `gh issue create` is refused
    in every form: agents no longer file issues on the Baton repo. A fault in
    Baton itself is filed in the project with the `baton` label (`new --label baton`), and the owner
    is offered a short report to file upstream if they choose.
  - *OpenCode builders can start a sub-agent* for `bt-implement`'s fresh
    self-check: the profile's allowlist never allowed `subagent`, so the tool was
    removed and builders reviewed their own work [v: probe v2.5.1].
  - *Talking to the owner.* `AGENTS.md` now speaks at two moments: after a spec
    is approved (what runs, where they'll be needed, that they can go) and when
    work is done or needs them (done, numbered asks with a recommendation, what
    follows), silent in between; a check-in gets an answer plus what's held. The
    wait line is asked for once, not every cycle. The Report template has the
    same Done / Needs you / Then shape.
  - *Breakdowns.* The orchestrator decides the slicing; a sub-agent on its own
    model drafts, lints and files the tickets and applies the review's fixes.
    Edges block only on real dependencies, never the plan's order.

- **Baton 8.6: cut the Actions minutes (2026-12-09, contract 8.6).**
  MINOR. In the pilot project GitHub billed 3,023 Linux minutes in a month over
  1,676 runs. The contract check (`agents-contract`) ran 841 times in about 36
  hours, each run 5 to 17 seconds but billed a full minute. Most came in pairs:
  one `ticket.py` status change is a single `gh issue edit --add-label
  --remove-label`, and GitHub fires `labeled` and `unlabeled` for it. The
  `verify` workflow ran 2 to 3 minutes on every PR push, and a run for an old
  commit kept going after a newer push.
  - *`agents-contract.yml`* now watches issues only when they are `opened` or
    `closed`, not on label or body edits. Every `ticket.py` write already checks
    itself, and `ticket.py audit` catches a hand edit (two statuses, a failed
    template, an unsigned comment, closed without its commit). `opened` stays
    so a raw issue still gets `needs-triage`; `closed` stays so a completed
    ticket without its commit on main is still reopened. A close that isn't
    "completed" is skipped by a job-level `if:`, which bills nothing. PR
    triggers are unchanged, since `merge` waits on PR checks and a PR fixed by
    editing its body must re-run. It still has no `concurrency:` group.
  - *`verify.yml.example`* has a `concurrency:` block per PR number with
    `cancel-in-progress`, so a new push cancels the run on the old head. `merge`
    reads only the head commit's checks, so a cancelled old run can't block it.
  - *`setup sync`* used to update only the `.example`, so a project's own
    `verify.yml` never changed. Sync now re-renders `verify.yml` from the
    example, with the setup steps and verify command recorded in
    `project.json`, when it is still the copy `ci --write` made. One edited by
    hand is left alone and reported, and so is one that no longer matches
    `project.json` (a project that ran `ci --write` before it recorded its
    steps, or with `--verify`). For those, re-run `ci --write` with the same
    options, or copy the `concurrency:` block in by hand.

- **Baton 8.5: claim races between same-signature harnesses (2026-12-08, contract 8.5).**
  MINOR. Two harnesses signing the same identity could both win a
  near-simultaneous claim: each took the other's claim for its own and neither
  backed off. And a loser's retraction, matched by identity and the claim's
  second-resolution time, could cancel the winner's claim posted in the same
  second.
  - *`ticket.py claim`* puts a random `Claim-Id` in the Claimed note. The race
    check finds its own claim by that id, not by signature, and loses to any
    earlier live claim, whoever signed it, except a claim of its own identity
    that was already on the issue before it posted (a stale one, as after a
    manual relabel).
  - *The retraction* names the `Claim-Id`, and a claim is dropped only by that
    id. Old comments work as before: claims without an id, and retractions that
    name the claim's time.

- **Baton 8.4: the orchestrator talks to the owner in specs (2026-12-08, contract 8.4).**
  MINOR. In a pilot run the orchestrator sent the owner 29 messages while
  breaking down one spec: step-by-step narration, bare ticket numbers and a
  mid-work question, to an owner who has seen only the specs, their breakdowns
  and the running product. Code can't check free text, so `ticket.py` now says
  *when* to talk and hands over the words; the rules say *how*.
  - *`AGENTS.md`, "Talking to the owner"* rests on one test: every message must
    make sense from the specs, breakdowns and product alone. Talk in specs and
    breakdown pieces (a ticket number beside the piece is fine), don't narrate,
    and a question from the owner is not a change of plan: answer it, then carry
    on. Shorter than before (341 words, was 346).
  - *Cues at the moments that matter.* `batch start` prints what the spec splits
    into; merging a batch PR with more of the spec left prints a one-line
    milestone with its Decisions entries; the ship text adds how the owner can
    try it. `bt-work` and `bt-to-tickets` drop the prose these replace.
  - *Waiting says one line.* With work in flight, `next` gives the whole message
    for a turn that ends to wait: "Still working; nothing needs you yet.", or
    "one thing will need you when this is done" when owner items are held for
    the Report instead of asked now. `bt-work` loses its duplicate line.
  - *Titles beside ticket numbers* in `next` and `ticket.py report`, so the plain
    words are what gets repeated to the owner.
  - *OpenCode plugin* (`.opencode/plugins/baton.js`): the guard checks each shell
    call and the session-start check reaches the model, as Claude Code's hooks
    do. `check` reports it; `setup smoke` proves it fires. A Stop-style hook was
    considered for the reporting problem and dropped: it runs after the message
    is written.
  - *Checked blind:* six situations from the pilot, written under 8.3 and 8.4
    rules with each version's real tool output, judged unlabelled against the
    owner's own words. 8.4 won 4, lost 1, tied 1; the loss (a false "nothing
    needs you" while a ticket waited on the owner) is fixed above.

- **Baton 8.3: reviewers record their own verdicts (2026-12-08, contract 8.3).**
  MINOR (the owner's call). From the Iron-Fellowship retro of spec #246.
  - *A reviewer records its own verdict (#89).* `ticket.py review` takes
    `start`, `approved` and `changes` only from a `reviewer#<n>`; the relay's
    reviewer now records its verdict instead of posting nothing. When
    `roles.reviewer` runs on another harness, the verdict must come from a
    relay-launched reviewer (`BATON_HARNESS`), so a sub-agent on the
    orchestrator's harness can't stand in. The orchestrator records only the
    owner's own words (`approved --owner`).
  - *A PR's opener comes from its claim (#90, the owner chose option B).* A
    ticket PR's opener is the role in the ticket's signed claim; spec, batch and
    setup PRs are the orchestrator's. The body signature is still linted but no
    longer decides who may review.
  - *Each criterion tested through its entry point (#91):* one reviewer rule in
    `bt-code-review`, not a new check.
  - *Fresh sessions at the natural breaks.* `/bt-plan` ends by telling the
    owner to start a new session with `/bt-resume`; when work runs out,
    `bt-work` says new work starts in a new session with `/bt-think`.

- **Baton 8.2: more fixes from the pilot (2026-12-08, contract 8.2).** MINOR.
  Seven bugs from the Iron-Fellowship retro of spec #246, each fixed in code.
  - *`bt-work` reloaded (#84).* The orchestrator ran a whole program without
    loading it. The session-start check (startup, resume, clear, compact) now
    prints its rules for the orchestrator's session; `/bt-think` and `/bt-plan`
    name it as the next step.
  - *Done handoff lints the PR body (#88),* so a failing body can't sit unseen.
  - *One parser for GitHub's closing keywords (#85).* "Small fixes #264" in a
    ship PR closed the standing spec; lint and `merge` now see every keyword
    GitHub acts on, anywhere in the body.
  - *Ship deletes the spec branch (#93)* after closing its landed tickets.
  - *A resumed MINOR sync finishes (#87):* a merged PR's versions are read from
    its merge commit, not the branch tips.
  - *`merge` runs as a job (#92):* `job.py merge <pr> ...`, so a 2-minute tool
    call can't cut its bookkeeping short.
  - *Ship follow-ups wait for the ship (#86):* they are filed blocked by the
    spec, a ship brings main into the other open spec branches, and a landed
    ticket keeps its edges onto other specs' tickets.

- **Baton 8.1: fixes from the first real pilot (2026-12-07, contract 8.1).** MINOR.
  Five errors from a real spec run (Iron-Fellowship, spec #224 and batch PR #261),
  each fixed in code where it can be.
  - *Research findings kept (#78).* `housekeep` deleted closed `research/*`
    branches whose `docs/research/` files never reached main. It now leaves such
    a branch and says why; `bt-wayfinder` cherry-picks a finding onto the next
    spec branch instead of deleting the branch.
  - *`job.py run` is not an agent command (#79).* The allowlist setup writes
    names `job.py` verify, wait, tail, status and revert-check, never `run`, which
    runs anything. `setup check` warns when an OpenCode allowlist permits it.
  - *One plain command per call (#80).* The allowlist checks each part of a
    compound command, so relay prompts and the OpenCode agent files say so.
  - *Waits fit a 2-minute tool timeout (#81).* `job.py wait --max 100s` (repeat
    while running) replaces `9m`; `job.py revert-check` runs the revert check as
    a job so its output isn't lost to a backgrounded shell.
  - *Audit skips pre-install history (#82).* Closed issues and PRs created before
    the manifest's `installed` time are counted in one line, not listed, so a new
    violation shows.

- **Baton 8.0: lean skills, setup in its own folder, the rules layer deleted
  (2026-12-07, contract 8.0).** MAJOR. The owner's decision. It also carries the
  earlier "8.0 orchestrator owns the breakdown" change (the owner approves the
  spec and is told, not asked, about the split), which had not been merged yet;
  that change is part of this release and has no separate version.
  - *Why.* Baton had grown a rules layer of about 14,000 words between every
    owner command and the skill doing the work. An orchestrator read about 5,500
    words before it did anything. The goal is back to what it started as: good
    skills, the discipline of test first and proof before "done", and GitHub as
    the one honest record, kept honest by `ticket.py`.
  - *Setup is its own folder.* It lives in `tools/agents/setup/`, runs once as
    `python3 tools/agents/setup <command>`, tells the owner the result and ends
    with "start a new session and run /bt-think". The old single `setup.py` is
    removed on upgrade.
  - *The rules layer is gone.* The files under `docs/agents/` that told agents
    how to work (the orchestrator, reporting, issue-tracker, domain and
    triage-label files, and every step file) are deleted. What matters was
    folded into the skills or is enforced by `ticket.py`. `AGENTS.md` is about
    300 words. `contract.md` is a version line and a short paragraph.
  - *Lean skills.* Each skill is self-contained and sized like Matt's: the
    credits stay, the upstream-hash check and its warning are gone, and every
    skill works on its own, falling back to plain git and `.scratch/` files when
    `tools/agents/ticket.py` is missing. `skills.json` marks which are core.
  - *Gates in code.* The owner's spec approval is recorded
    (`ticket.py approve-spec`) and the batch, the integration branch and
    promotion all refuse without it. The breakdown review verdict is recorded
    (`ticket.py breakdown`), at most two rounds, then the spec goes to the
    owner as stuck work; `batch start` refuses without an approving verdict
    that covers every ticket in the batch. Refusals read GitHub directly.
  - *`next` covers planning.* It says when a spec waits on the owner, needs a
    breakdown, needs its breakdown reviewed, is ready to start, needs the relay,
    is ready to ship, and when a ship PR waits for "Ship it?".
  - *Session start.* The first `next` of a session runs the quick setup check,
    starts the watcher for the orchestrator, and prints the role line, the
    latest report and the project rules.
  - *Bookkeeping.* Merging to `main` posts `Shipped`, tidies and stops relays
    itself. `ticket.py housekeep` does the clean-up sweep (sync, stale claims,
    promotion, triage list, tidy, audit counts, landed blockers, closed
    prototype and research branches, shipped specs left open).
  - *Tests.* Tests that pinned wording are gone. The mutation runner checks the
    unmutated suite first, counts only real failures as caught, runs only the
    tests for each file, and targets gating code only; Markdown targets are
    gone. The release-named test files were folded into domain modules, and
    every regression test for a real bug fix moved with them.
  - *Smaller changes.* Harness profiles are trimmed to what Baton runs on.
    DESIGN.md is the current design (about 3,000 words); this file holds the
    history. README says Python 3.9 or newer. Releases are tagged `v<version>`
    after the owner merges.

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
- **Quick tickets, waiting, setup** (2026-11-14). `ticket.py quick` files a
  `fix` ticket and makes it ready in one step; `small_fixes_spec` in
  `project.json` is an opt-in standing spec that batches small fixes under one
  owner go-ahead; `next --wait` lets an agent wait for its turn; the owner
  merges the setup PR; the pre-push hook allows creating `main` in a new repo.
- **Git hooks replace the git guard** (2026-11-14). Hooks (`tools/agents/hooks`,
  enabled by setup) work for any harness: no pushes to main, force-pushes or
  deleting main/spec/batch; keys in commits are refused; commit messages get
  `Refs #<n>` on ticket branches. A handoff must name a commit that is on
  GitHub (the PR head for `done`). Tags are skipped: nothing reads them.
  The hooks took over the branch rules; the Claude PreToolUse guard still refuses
  `--no-verify` and `commit -n`, because a hook can't catch a flag that skips hooks.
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
- **Skills by path.** Setup resolves skills by path into `.work/skills.json`,
  so "loadable" means "found on disk": the loop reads SKILL.md files by path.
- **One guard for both harnesses.** The `gh` guard goes first on both
  harnesses' PATH, not only the implementer's, so every contract action goes
  through `ticket.py`. Roles are enforced inside `ticket.py`.
- **Session token.** The orchestrator claim carries one, because two sessions
  of one harness share a signature. (The lock was deleted on 2026-11-14; see
  below.)
- **Heading names.** The ticket footer heading is `## Acceptance criteria`
  (Matt's `to-tickets` name) instead of `## Done when`, and slices use
  `## What to build` (also his). Same meaning; it keeps the templates
  supersets of his.

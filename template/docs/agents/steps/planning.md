# Planning (orchestrator)

1. **Fuzzy idea** → `bt-grill-with-docs`, grilling style: every open question in
   one round, numbered, each with a recommended answer that "yes" accepts.
   It records glossary terms and ADRs as decisions land. For a new project
   (`setup_mode` new in `docs/agents/project.json`), once the stack is chosen,
   have the owner name any tools, engines, testing setups or services agents
   will need, and record them in the verify command (`verify_command` in
   `docs/agents/project.json`); the allowlist change goes through setup
   (`python3 tools/agents/setup.py` in a setup PR), since only setup edits
   permission files.
   - Needs facts → `bt-research`. Needs a feel for a design → `bt-prototype`.
   - More than one spec's worth of decisions, or more slices than the lint
     limits allow in one spec → `bt-wayfinder` map; resolve its decisions; then
     `bt-to-spec` from the map.
   - A large spec coming → offer `bt-improve-codebase-architecture` aimed at it
     first (`steps/architecture.md`).
2. **"Plan it"** → `bt-to-spec`, then `bt-to-tickets`, in the same session. The
   owner approves the spec (what gets built and why); that approval is the
   go-ahead for the breakdown and the batch, always. Draft each in `.work/`, run
   `ticket.py lint ticket <file>`; file with `ticket.py new --title … --file
   <file>` after step 4.
3. **Shape the breakdown for a batch run.** Never ask the owner to approve it
   or the batch:
   - every owner decision is settled in the grill and spec; no ticket holds
     an open owner question. A one-way decision that surfaces now is an owner
     decision (`steps/decisions.md`) that parks only the tickets it affects;
   - every ticket runs unattended: a verify command, no human, no paid calls;
   - blocking edges are correct, including between tickets that touch the
     same files (export lists, schemas, migrations, the ADR folder);
   - a stuck ticket blocks only its dependants.
4. **Walkthrough (optional), then a fresh review.** While the owner is still in
   the conversation, ask once: "Want to go through how I'm splitting this, or
   should I break it down and start?" If they do, present the breakdown and take
   their questions (granularity, blocking edges, merge or split); iterate there.
   If they say go, don't answer, or the plan didn't come from a live
   conversation, skip it; never wait for the owner afterwards, it is never a
   gate. Either way **a fresh reviewer checks the breakdown** before you publish
   or start the batch (`steps/review.md`, Breakdown review). Fix its findings and
   re-check, at most 2 rounds. File each interpretation it lists as a decision ticket and
   apply the door rule (`steps/decisions.md`): two-way, `ticket.py decide` it
   and carry on, never pausing for the owner; one-way, park only the tickets it
   affects. Not approved after 2 rounds: publish nothing; stuck work for the
   owner (`reporting.md`, a needs-you message).
5. **Approved:** tell the owner (`reporting.md`, Told, not asked), walkthrough
   or not. Then
   `ticket.py integration --spec <n>` (once per spec; it creates
   `spec/<n>-<slug>`), publish the tickets (blockers first), run
   `ticket.py check <n> --promote` on each (`new` leaves no status), then
   `ticket.py batch start --tickets … --spec <n>` (`steps/batch.md`).
6. **Small change within the size limits:** the lint limits apply to slice and
   bug tickets (at most 8 acceptance criteria and 10 Touches entries); one seam;
   one verify command. Skip the spec:
   `ticket.py quick --title … --what … --verify "<command>"`
   files one `fix` ticket and makes it ready. It lands on the Small fixes
   spec's branch (`small_fixes_spec`), shipping with the other small fixes
   under one owner go-ahead. Options: `--acceptance` (a
   criterion naming its proof), `--out-of-scope` and `--touches`, each
   repeatable. A feature needing more than that uses the slice template.
   **Quick or fix tickets in parallel:** first check they don't touch the same
   files (`--touches`). If they do, run them one after the other, or block one
   on the other (`ticket.py block`).

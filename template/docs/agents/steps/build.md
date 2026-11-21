# Build one ticket

1. `ticket.py claim <n>`. It prints the branch, its **Base** (the spec's
   integration branch, or `main`), the worktree path and the verify command.
   If the ticket has an earlier handoff (a released claim, `partial`, a
   resumed `stuck`, or changes requested), it also prints that handoff's
   **Next**: start there, on the same branch.
2. `ticket.py worktree <branch> --create --base <Base>`; work there. It reuses
   the branch if it already exists locally or on origin. `.work/tickets/<n>/`
   lives in this worktree (gitignored).
3. **Clean baseline:** run the verify command before changing anything.
   - Already failing, and this ticket is the bug for that failure → expected:
     it's your failing test. Carry on.
   - Already failing otherwise → stop. One bug per failure: if an open bug
     already covers it, block on it (`ticket.py block <n> --by <bug>`);
     otherwise file one (`ticket.py new --from <n>`). Hand off `partial`.
4. `bt-implement`, which uses `bt-tdd`. The spec's testing decisions and the
   ticket's Behaviour and Verify sections are the agreed seams. A new seam →
   `ticket.py set <n> needs-info --note "<the question>"`.
5. If the base moved while you worked and `merge` refused it (conflict,
   changed diff or failing verify), or you need its code: `git fetch`, then
   `git merge origin/<Base>` (never rebase or force-push a pushed branch).
   Then **verify**. Print the output. "Done" needs fresh
   evidence: run the check now and read it; never claim from memory or a
   subagent's report. Verify runs the whole suite, and new warnings count as
   failures. A command that may outlast the harness's tool-call cap (a long
   suite) runs as `python3 tools/agents/job.py run --name verify -- <command>`,
   then `job.py wait verify --max 9m` (one line; repeat while it says
   "running"), then `job.py tail verify -n 40` for the output. `job.py wait`
   prints a receipt line; a `done` handoff needs a passing one for the PR head.
   No sleep or
   `pgrep` loops. For a bug fix, also prove the test catches the bug:
   revert the fix, watch the test fail, restore it. Put both runs in the PR body's
   Evidence (a signed comment if long; committed only if `evidence_dir` is
   set) and the handoff's Proof. After merging the base in and
   re-verifying, update the PR body's `Probes:` line (`gh pr edit <pr>
   --body-file`; `merge` copies it into the Landed note).
   - Passes → step 6.
   - Unexpected failure → `steps/failure-ladder.md`.
6. Commit (messages include `#<n>`), then a self-check: run `bt-code-review`'s
   three sections inline, following its SKILL.md (inside a sub-agent too; not
   "a manual look").
   Act only on findings that cite a rule or spec line; smells are advisory.
   Build only what the ticket's Behaviour asks and nothing from Out of scope;
   don't restructure outside the task. This doesn't replace the review in
   `steps/review.md`.
7. Push. If the ticket already has an open PR, pushing updates it; otherwise
   open one with `bt-pr` (body from `templates/pr.md`; `ticket.py lint pr
   <file>` first), based on Base.
8. **Prove the acceptance criteria.** Run each criterion's named proof (see
   the ticket's Acceptance criteria) now, and put every result in the
   handoff's Proof. Passing tests alone aren't enough. Anything you're unsure
   of goes in **Concerns**.
9. `ticket.py handoff <n> --file <handoff>` with Status `done`; it needs the
   passing verify receipt for the PR head. If the ticket
   is in a batch, go on to `steps/batch.md` step 3 (merge your own PR).

Temp files: `.work/tickets/<n>/`. Name anything written elsewhere in the
handoff.

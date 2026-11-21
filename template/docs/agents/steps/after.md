# After the work

When a ticket merges, or before a session ends:

1. `bt-retro`. Each candidate rule is filed as a ticket
   (`Type: cleanup` for checks and wording; `Type: decision` if it changes
   roles, merging, spending or who decides what). Nothing found → post "retro:
   no candidates". A candidate about Baton itself (not this project) goes to
   the master copy's issue tracker: `master_repo` in
   `.contract-manifest.json`; if that's null, tell the owner.
2. When `next` says Restart due → run retro in a fresh session on the old
   session's log.
3. Remove worktrees whose branches have merged (`git worktree remove`, no
   force; then `git worktree prune`). Clean `.work/tickets/<n>/` for closed
   tickets.
4. Hand off: the implementer with `ticket.py handoff` on its ticket. The
   orchestrator holds no ticket, so it posts its session-end report on the
   open spec instead (`ticket.py note <spec> --keyword Report --file
   <report>`); with no open spec, on the ticket(s) the session worked on. The
   next session reads it.

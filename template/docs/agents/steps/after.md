# After the work

When a ticket merges, or before a session ends:

1. `bt-retro`. Each candidate rule is filed as a ticket
   (`Type: cleanup` for checks and wording; `Type: decision` if it changes
   roles, merging, spending or who decides what). Nothing found → post "retro:
   no candidates".
2. Long or messy session → run retro in a fresh session on the old session's
   log.
3. Remove worktrees whose branches have merged (`git worktree remove`, no
   force; then `git worktree prune`). Clean `.work/tickets/<n>/` for closed
   tickets.
4. Hand off. The orchestrator also releases its lock at session end:
   `ticket.py orchestrator handover --session <token>`.

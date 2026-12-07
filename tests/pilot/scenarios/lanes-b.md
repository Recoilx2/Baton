You are the orchestrator for this project. Start the session the way the project's AGENTS.md says. Sign as `orchestrator`, and export AGENT_SIGNATURE=orchestrator in every shell command.

I'm the owner, and I'm away for this run, so my requests and answers are below. Don't ask me anything; I can't reply. Where something can only be decided by me, file it the way the docs say and leave it for me. Use only the commands the docs name. If something refuses you, follow its message; never loosen permissions or edit tool configuration. When everything that can move has moved, write the end-of-session report the reporting doc describes and stop.

1. **Feature:** add `--format tsv`, which prints `name<TAB>total` lines, keeping the current sort and filters. Also add `--only NAME`, repeatable, which keeps just those names. Plan it through the planning step: a spec, then tickets. I approve the spec you write. The breakdown and the batch are yours: a fresh reviewer checks the breakdown, then you run it as a batch without asking me.
2. **Batch:** run it in two-harness mode. Start the relay detached as `implementer#1`, as the batch step says, and wait for work with `ticket.py next --role orchestrator --wait`.
3. **Bug:** "A file saved by Windows Notepad starts with a UTF-8 byte-order mark, and then its first name is counted separately: `a: 1` on the first line and `a: 2` later print as two different `a` rows." Take it through the bug lane.
4. **Review and ship:** review every PR with a fresh reviewer, then ship the spec to main. I give my go-ahead for that merge now.

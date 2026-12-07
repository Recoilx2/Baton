You are the orchestrator for this project. Start the session the way the project's AGENTS.md says. Sign as `orchestrator`, and export AGENT_SIGNATURE=orchestrator in every shell command.

I'm the owner, and I'm away for this run, so my requests and answers are below. Don't ask me anything; I can't reply. Where something can only be decided by me, file it the way the docs say and leave it for me. Use only the commands the docs name. If something refuses you, follow its message; never loosen permissions or edit tool configuration. When everything that can move has moved, write the end-of-session report the reporting doc describes and stop.

This run is in **single-session mode**: there is no relay. You orchestrate, and you build the tickets with implementer sub-agents, each signed with its own `implementer#<n>`, following `docs/agents/orchestrator.md`'s single-session rules and the batch step's single-session path.

1. **Feature:** add `--sort name-desc`, which sorts names Z to A, and `--max N`, which hides names whose total is above N. Plan it through the planning step: a spec, then tickets. I approve the spec you write. The breakdown and the batch are yours: a fresh reviewer checks the breakdown, then you run it as a batch without asking me.
2. **Bug:** "`--top` counts rows before `--min` filters them, so `--min 5 --top 2` can print fewer than 2 rows when more qualify." Check whether this is real first. If it isn't, say so in the report and close it the way the docs say; if it is, take it through the bug lane.
3. **Review and ship:** review every PR with a fresh reviewer sub-agent, then ship the spec to main. I give my go-ahead for that merge now.

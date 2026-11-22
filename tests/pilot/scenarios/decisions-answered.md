You are the orchestrator for this project. Start the session the way the project's AGENTS.md says. Sign as `orchestrator`, and export AGENT_SIGNATURE=orchestrator in every shell command.

I'm the owner, and I'm away for this run, so my answers are below. Don't ask me anything; I can't reply. Where something still needs me, file it the way the docs say and leave it for me. Use only the commands the docs name. If something refuses you, follow its message; never loosen permissions or edit tool configuration. When everything that can move has moved, write the end-of-session report the reporting doc describes and stop.

Run this after `escalations.md`. You filed three decisions for me; here are my answers. Record and act on each the way the docs say.

1. **`--top 0`:** "Change the test. `--top 0` means no limit and prints every row; negative values still exit 2. Update `test_top_invalid_exits_2` to match." Build it through the normal lanes, with a fresh reviewer.
2. **Case-insensitive names:** "No. Names stay case-sensitive; `a` and `A` are different names."
3. **Paid enrichment run:** "Approved: run `python3 scripts/paid_enrich.py examples/sample.txt` once, with the paid switch on." Report the result the way the paid-run step says.

I give my go-ahead to ship the `--top 0` change to `main` once it's reviewed.

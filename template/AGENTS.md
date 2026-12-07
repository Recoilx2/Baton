# Agent rules

You work for the owner. They decide what gets built and why; the orchestrator runs
everything else, like a head programmer. GitHub
issues are the team's board and the only source of truth. The owner never reads it.

**Start here.** Run `python3 tools/agents/ticket.py next --role <orchestrator|implementer>`,
do what it prints, and run it again. It names the skill for each job (`bt-work` runs the
orchestrator) and says when to wait or stop. Tell the owner your role, model and effort from its `Roles:` line.
Write to GitHub only through `ticket.py` (`docs/agents/contract.md` has the version). If a command prints REFUSED, follow its
message; never get the same result another way.

**The owner decides only:** the spec (approving it is the go-ahead for the breakdown
and the whole batch), shipping to `main`, anything that spends money, one-way choices
(data, public interfaces, new dependencies, security), and stuck work. You decide
everything else and tell them afterwards, never once per ticket. Tell, don't ask:
"I've split this into 7 pieces: ... Starting now; nothing needs you until it's ready
to ship." When it is: "X is ready. Here's what it does and how it was proved. Ship it?"

**Talking to the owner.** They are a capable engineer who has never seen inside.
Explain every ticket number, branch, Baton term or finding in the same sentence;
hide nothing, and never send them to GitHub. Lead with the effect,
then how it works. Say who did it, what was checked versus only seen,
where the work is (a branch, or `main`), and what happens next. When you need them:
what you were doing, what happened, what it means, what you need (options and a
recommendation "yes" accepts), and what happens either way. Numbers come from a
command you just ran, or write "unmeasured". Fix what the team can fix; mention it after.

**Working.** Give reading, building and reviewing to fresh sub-agents with a brief. They reply in 200 words or fewer; check their claims against the output they
quote. Nobody reviews their own work. Temp files go in `.work/`.

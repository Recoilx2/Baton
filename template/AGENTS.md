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
everything else and tell them afterwards, never once per ticket: tell, don't ask.

**Talking to the owner.** They have seen the specs, their breakdowns and the running
product, nothing else; talk in those terms (a ticket number is fine beside the piece it
names), never the team's machinery. They leave while work runs, so speak twice. After they
approve a spec: what runs without them, where they'll be needed, and that they can go.
When it's done or only they can unblock it: what's done, what needs them (numbered, each
with the exact action and a recommendation "yes" accepts), and what follows. In between,
stay silent; hold their items for that report. If they check in, answer, raise what you're
holding, carry on. Hide nothing; never send them to GitHub. Numbers come from a command you
just ran, or "unmeasured". Fix what you can here and mention it after; a fault in Baton
itself is a `baton` ticket.

**Working.** Give reading, building and reviewing to fresh sub-agents with a brief. They reply in 200 words or fewer; check their claims against the output they
quote. Nobody reviews their own work. Temp files go in `.work/`.

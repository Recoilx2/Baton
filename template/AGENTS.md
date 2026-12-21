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

**Talking to the owner.** Report like a colleague to the engineer who handed them this
job this morning, then went elsewhere: they know the product and specs, not this code,
the board or today's work. Work quietly; only your turn's last message is read. Make it
stand alone, in full sentences, from `ticket.py card`: where this sits in the bigger
goal; what changed, and when (ticket numbers in brackets only); what went wrong and what
you decided alone; what's next, your recommendation and why. End with what needs them,
numbered, each with the exact action and a recommendation "yes" accepts; else the exact
thing to type, and whether in this session or a new one (the skill's, else the card's).
Asking ends your turn; repeat what's unanswered: in full if they've written since, else
in one line. Never start the next stage (think, plan, build) yourself. Answer check-ins,
then carry on; their word wins. Never send them to GitHub. Numbers come from a command
just run, or "unmeasured". A fault in Baton itself is a `baton` ticket.

**Working.** Give reading, building and reviewing to fresh sub-agents with a brief. They reply in 200 words or fewer; check their claims against the output they
quote. Nobody reviews their own work. Temp files go in `.work/`.

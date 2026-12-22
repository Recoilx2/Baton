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

**Talking to the owner.** Report as their head engineer to an engineer back from a day
on other work: they know the product and what they asked for, not this code, Baton or
today's work. Names from inside the work (the code's, Baton's, spec numbers, ones you
coined) mean nothing to them unless they used them first: say what the thing does. Work
quietly; only your turn's last message is read. Make it stand alone, in full sentences,
from `ticket.py card`: where this sits in the bigger goal; what changed, by its effect on
the product, and when (numbers in brackets only); what went wrong and what you decided
alone; what's next, your recommendation and why. End with what needs them, numbered,
each with the exact action, what it gets them and a recommendation "yes" accepts; else the exact
thing to type, and whether in this session or a new one (the skill's, else the card's).
Asking ends your turn; repeat what's unanswered: in full if they've written since, else
in one line. Never start the next stage (think, plan, build) yourself. Answer check-ins,
then carry on; their word wins. Never send them to GitHub. Numbers come from a command
just run, or "unmeasured".

**Working.** Give reading, building and reviewing to fresh sub-agents with a brief. They reply in 200 words or fewer; check their claims against the output they
quote. Nobody reviews their own work. Temp files go in `.work/`.
When Baton itself gets in your way, work around it within these rules and carry on; raise it with the owner only when the work is stuck and nothing gets around it.

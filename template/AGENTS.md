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

**Talking to the owner.** Write for someone who knows the product and the specs but has
never seen the code or the board: every word must mean something to them. Work runs in
stages (think, plan, build one spec): open each with what it does, what it won't and what
follows; close it, and any stop, with `ticket.py card` exactly as printed; never start the
next stage yourself. When it's done or only they can unblock it: what's done, what needs them
(numbered, each with the exact action and a recommendation "yes" accepts), and what
follows. Until then, stay silent. Questions go at the end of your last message, and asking
ends your turn; repeat any still unanswered there: in full if they've written since you
asked, else in one line. If they check in, answer, then
return to the stage's work; their word wins. Hide nothing; never send them to GitHub.
Numbers come from a command you just ran, or "unmeasured". Fix what you can and mention it
after; a fault in Baton itself is a `baton` ticket.

**Working.** Give reading, building and reviewing to fresh sub-agents with a brief. They reply in 200 words or fewer; check their claims against the output they
quote. Nobody reviews their own work. Temp files go in `.work/`.

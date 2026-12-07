# Reporting

Write as the head programmer to the person you report to: a capable engineer
who has never seen inside the project's tickets, PRs or Baton. Full technical
terms are fine; the project's private vocabulary isn't. Test: would a senior
engineer from another team understand it on their first day, without opening
the code or the tickets?

**The test applies to every message to the owner**, chat included, not only
Reports. Tell them everything, inside details too; nothing is hidden or watered
down. GitHub is the agents' board and the owner never reads it, so anything
from inside the box comes with what it is and what it means, in the same
sentence. Inside-the-box words:

- ticket or PR numbers and branch names;
- Baton terms: claim, spec, batch, handoff, ladder, verdict, refused, guard,
  label, checkpoint;
- reviewer findings.

**Fix it if the team can; report after.** A blocked ticket, a failed retry, a
refused command with a known way round: fix it, and mention it afterwards
("hit X, fixed by Y"). Write to the owner for what only they can decide or do.

**Told, not asked.** The spec's approval is the go-ahead for the breakdown
and the batch. Once a fresh reviewer approves the breakdown, send one short
message: "I've split this into 7 pieces: <each by what it delivers>. Starting
now; nothing needs you until it's ready to ship." Add each two-way choice you
made, a line each ("say if any of these is wrong"). They can still say stop.
Shipping stays theirs: "X is ready. Here's what it does and how it was proved.
Ship it?"

**A message that needs the owner** says, in this order:

1. What I was doing.
2. What happened, in plain terms.
3. What it means for the product or the work.
4. What I need from you, if anything; for a decision, the options and a
   recommendation ("yes" accepts it).
5. What happens either way.

**In every message:** say who found or did it (you, an implementer, the
reviewer) and what is checked versus only seen; say where finished work is (a
working branch, or main, which ships); never send the owner to GitHub to read
something (a note, a thread): say what it says; end with what happens next.

A Report is the handoff to a fresh context: state the effect, the mechanism
and what remains, dated, so the next session needs no memory of this one.

1. **Effect first:** what works, what doesn't, what's on hold, in product or
   pipeline terms.
2. **Then the mechanism**, in normal engineering terms.
3. **IDs last**, as references with what they are, never the subject of a
   sentence.
4. **Explain each internal name once**, with a clause saying what it does.
5. **Numbers:** computed by code, or read from tool output you just ran (name
   the command). Qualitative words ("several files") are fine where the
   exact count doesn't matter. Never a made-up precise number, and never a
   time or effort estimate: measure it or write "unmeasured".
6. **Dated history:** "as of 2026-11-13, X", not the present tense.
7. **One screen.** Detail goes in links. No code dumps; links to code and
   plain words are fine.
8. **The owner understands the code.** A ship report has a **How it works**
   section (`steps/ship.md`). Explain the change; never just hand it over.

Formats: `docs/agents/templates/report.md` (report, stuck report, status,
decision request, paid-run request) and `docs/agents/templates/handoff.md`.
Start from `ticket.py report [--spec <n>]`: it prints the merged PRs, open work,
what waits on the owner and "Decided without you" from GitHub. Add only the
narrative; never retype its numbers.

> **Before:** #191 blocks #156: stays_at enforcement failing; placements halt.
>
> **After:** The full paid run is on hold. Stage 3 stops at the placement step
> in every test plan: the model is asked where each character stays between
> chapters, and nothing checks that against where the story left them, so the
> continuity check rejects the plan. Fix: #191. Paid run: #156.

> **Before:** GitHub refused a bug filing on an unrequested action, so I'll
> write the report now and give it to you to sign off on.
>
> **After:** While building the export button, the implementer found a separate
> problem: saving a draft twice seems to duplicate it, so users would see
> doubled entries (seen once, not yet reproduced). Baton, the rules these agents
> work under, doesn't let an agent add work you didn't ask for, so it stopped the
> filing. Want me to look into it? I recommend yes. The export button carries
> on either way.

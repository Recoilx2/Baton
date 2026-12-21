"""One readiness check per step `next` offers: `<step>_blockers` reads what its command can refuse without changing anything.
The command refuses with the first blocker's `why`; `next`, `spec_stage` and `classify_flight` offer the step only when the
list is empty. `FIXES` says who clears each code."""
from __future__ import annotations

from typing import NamedTuple


class Blocker(NamedTuple):
    code: str                       # a key of FIXES
    why: str                        # the command's own refusal
    red: str = ""                   # "ci": the red-CI line's name for it, "PR #n (check (fail))"
    fields: dict | None = None      # what `how` is formatted with (pr, title, spec, ticket, branch, second, source; and why)


class Fix(NamedTuple):
    role: str       # orchestrator: `next` gives `how`; note: the idle note names it; owner: an owner item, `how` finishing
    how: str = ""   # "PR #n <title> (...)"; wait: clears by itself; none: never this step's


BACK = "send the ticket back so its implementer fixes it: `ticket.py set {ticket} ready-for-agent --note \"<why>\"`"
FIXES = {
    **{code: Fix("owner", "into {base}") for code in ("owner", "owner-files")},
    "closed": Fix("owner", "its ticket is closed: reopen it, or close the PR"),
    "stray": Fix("owner", "{why}: only you can close it"),
    "foreign": Fix("owner", "not a ticket's PR, into {base}: yours to merge or close"),
    **{code: Fix("wait") for code in ("status", "source", "unapproved", "planning", "claimed", "not-ready", "open-blockers", "cap", "fixing")},
    "never": Fix("none"), "ci": Fix("note"),
    "base": Fix("orchestrator", "{why}. A PR can't be retargeted: " + BACK +
                               "; its implementer then opens a new PR into that base (`handoff` takes no other)."),
    "labels": Fix("orchestrator", "{why}. Run `ticket.py set {ticket} <the one of them it should keep> --note \"<why>\"`: it drops the others; "
                                  "leaving an owner stop (needs-info or ready-for-human) for another status takes `--owner \"<their words>\"`, and any other move is a `set` after that."),
    "config": Fix("orchestrator", "Merging needs verify_command, which docs/agents/project.json lacks: set it through bt-setup, then `next` again."),
    "body": Fix("orchestrator", "PR #{pr} ({title}) can't merge: {why}. Fix its body with `gh pr edit {pr} --body-file <file>`{back}."),
    "batch-target": Fix("orchestrator", "PR #{pr} ({title}) can't merge into its batch: {why}. Next, " + BACK + "."),
    "cleanup": Fix("orchestrator", "Close out the final review of spec #{spec}: file its findings as cleanup tickets (bt-ship), then "
                                   "`ticket.py note {spec} --keyword Cleanup --file <the tickets filed, or 'none found'>`; merge refuses without it."),
    "verdict": Fix("orchestrator", "Review PR #{pr} ({title}): run bt-code-review in a fresh reviewer#<n> (sub-agent or `relay.py review`); "
                                   "it records its verdict: `ticket.py review {pr} start`, then `approved --head <sha> --file <review>` "
                                   "or `changes --file <findings>`.{second}"),
    "ship-verdict": Fix("orchestrator", "Review ship PR #{pr} of spec #{spec}: bt-ship's final review (bt-code-review in a fresh sub-agent over "
                                        "the whole branch) as reviewer#<n>, which records its verdict: `ticket.py review {pr} start`, then "
                                        "`approved --head <sha> --file <review>`.{second}"),
    "conflict": Fix("orchestrator", "PR #{pr} ({title}) can't merge: {why}"),
    "changes": Fix("orchestrator", "File the fix for PR #{pr} ({title}): its latest review asked for changes at its current head and no ticket has been "
                                   "filed from it since (the findings are in its latest Changes requested note). File its Critical and Important "
                                   "findings as one fix ticket under spec #{spec}: `ticket.py new --from {pr} --parent {spec} --file <ticket>` "
                                   "(Type: fix), then `ticket.py check <that ticket> --promote`. It isn't reviewed again until its head moves."),
    "lint": Fix("orchestrator", "{why}. Fix the ticket as that says, then run `ticket.py check {ticket} --promote`."),
}


def fix_job(b: Blocker) -> str:
    return FIXES[b.code].how.format(**{**(b.fields or {}), "why": b.why})


def owner_only(blockers: list[Blocker]) -> bool:      # something blocks, and only the owner can clear every blocker
    return bool(blockers) and all(FIXES[b.code].role == "owner" for b in blockers)


def to_fix(blockers: list[Blocker]) -> Blocker | None:      # the first one anyone but the owner clears
    return next((b for b in blockers if FIXES[b.code].role != "owner"), None)

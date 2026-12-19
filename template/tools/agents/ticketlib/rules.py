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
    role: str       # orchestrator: `next` gives `how`; note: the idle note names it; owner: an owner item;
    how: str = ""   # wait: clears by itself; none: never this step's


BACK = "send the ticket back so its implementer fixes it: `ticket.py set {ticket} ready-for-agent --note \"<why>\"`"
FIXES = {
    **{code: Fix("owner") for code in ("owner", "owner-files", "closed")},   # closed: the PR's ticket is; agents can't reopen it or close the PR
    **{code: Fix("wait") for code in ("status", "source", "unapproved", "planning", "claimed", "not-ready", "open-blockers", "cap")},
    "never": Fix("none"), "ci": Fix("note"),
    "config": Fix("orchestrator", "Merging needs verify_command, which docs/agents/project.json lacks: set it through bt-setup, then `next` again."),
    "body": Fix("orchestrator", "PR #{pr} ({title}) can't merge: {why}. Fix its body with `gh pr edit {pr} --body-file <file>`{back}."),
    "base": Fix("orchestrator", "PR #{pr} ({title}) can't merge: {why}. A PR can't be retargeted, so " + BACK + "."),
    "batch-target": Fix("orchestrator", "PR #{pr} ({title}) can't merge into its batch: {why}. Next, " + BACK + "."),
    "cleanup": Fix("orchestrator", "Close out the final review of spec #{spec}: file its findings as cleanup tickets (bt-ship), then "
                                   "`ticket.py note {spec} --keyword Cleanup --file <the tickets filed, or 'none found'>`; merge refuses without it."),
    "verdict": Fix("orchestrator", "Review PR #{pr} ({title}): run bt-code-review in a fresh reviewer#<n> (sub-agent or `relay.py review`); "
                                   "it records its verdict: `ticket.py review {pr} start`, then `approved --head <sha> --file <review>` "
                                   "or `changes --file <findings>`.{second}"),
    "ship-verdict": Fix("orchestrator", "Review ship PR #{pr} of spec #{spec}: bt-ship's final review (bt-code-review in a fresh sub-agent over "
                                        "the whole branch) as reviewer#<n>, which records its verdict: `ticket.py review {pr} start`, then "
                                        "`approved --head <sha> --file <review>`.{second}"),
    "lint": Fix("orchestrator", "Fix #{ticket}: {why}. Edit it with `gh issue edit {ticket} --body-file <file>`, then `ticket.py check {ticket} --promote`."),
}


def fix_job(b: Blocker) -> str:
    return FIXES[b.code].how.format(**{**(b.fields or {}), "why": b.why})


def owner_only(blockers: list[Blocker]) -> bool:      # something blocks, and only the owner can clear every blocker
    return bool(blockers) and all(FIXES[b.code].role == "owner" for b in blockers)


def to_fix(blockers: list[Blocker]) -> Blocker | None:      # the first one anyone but the owner clears
    return next((b for b in blockers if FIXES[b.code].role != "owner"), None)

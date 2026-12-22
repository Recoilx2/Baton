"""Planning, in code: the owner's spec approval, the breakdown reviewer's verdict, and the stage a spec
is at, read only from GitHub (notes on the spec, its tickets, branches and PRs), so a restarted session
resumes at the right step. `next` names the job for each stage; `batch start`, `integration` and
`check --promote` refuse a spec that has not passed its stage."""
from __future__ import annotations

import re

from .model import (
    ContractError, KW_BATCH, KW_BREAKDOWN, KW_SHIPPED, KW_SPEC_APPROVED, UNCLAIMABLE,
    active_batch, blocked_by_line, closing_refs, dependency_entries, integration_branch, is_wayfinder, keyword_comments, label_names, lint_ticket, parent_of,
    parse_body, path_matches, review_file_groups, status_of, strip_comments, ticket_type, touch_clashes,
)
from .approval import pr_files
from .claims import batch_frontier
from .rules import Blocker, fix_job, to_fix

BREAKDOWN_ROUNDS = 2                    # reviewer rounds on one breakdown; then the owner decides, never a third
OWNER_WORDS = re.compile(r'^Owner: "(.*\S.*)"[ \t]*$', re.M)


def is_standing(ctx, number: int) -> bool:
    """The Small fixes spec is a queue reused across ships: no approval, no breakdown review."""
    return ctx.project.get("small_fixes_spec") == number


def spec_approval(comments: list[dict]) -> dict | None:
    """The latest `Spec approved` note: the owner's go-ahead for the breakdown and the whole batch."""
    notes = keyword_comments(comments, KW_SPEC_APPROVED, by="orchestrator")
    return notes[-1] if notes else None


def require_spec_approved(ctx, spec: dict, what: str):
    if is_standing(ctx, spec["number"]) or spec_approval(spec["comments"]):
        return
    n = spec["number"]
    raise ContractError(f"Spec #{n} has no recorded approval, and the owner's approval of the spec is the go-ahead for {what}. "
                        f"Once they approve it, record their words: `ticket.py approve-spec {n} --owner \"<their words>\"`")


def breakdown_notes(comments: list[dict]) -> list[dict]:
    return keyword_comments(comments, KW_BREAKDOWN, by="orchestrator")


def verdict_of(note: dict) -> str:
    m = re.search(r"^Verdict:\s*(approve|changes)\b", note["body"], re.M | re.I)
    return m.group(1).lower() if m else ""


def tickets_of(note: dict) -> set[int]:
    m = re.search(r"^Tickets:\s*(.+)$", note["body"], re.M)
    return {int(n) for n in re.findall(r"#(\d+)", m.group(1))} if m else set()


def rounds_used(comments: list[dict]) -> int:
    """Reviewer rounds spent in the current cycle: notes since the last approve or owner ruling."""
    used = 0
    for note in breakdown_notes(comments):
        used = 0 if verdict_of(note) == "approve" or OWNER_WORDS.search(note["body"]) else used + 1
    return used


def breakdown_state(comments: list[dict]) -> tuple[str, int, dict | None]:
    """(state, rounds used, latest note): state is none, approve, changes, or stuck (two rounds of changes)."""
    notes = breakdown_notes(comments)
    used = rounds_used(comments)
    if not notes:
        return "none", used, None
    last = notes[-1]
    if verdict_of(last) == "approve":
        return "approve", used, last
    return ("stuck" if used >= BREAKDOWN_ROUNDS else "changes"), used, last


def require_breakdown_approved(ctx, spec: dict, nums: list[int]):
    """`batch start` needs the latest breakdown verdict to be approve, covering every ticket it starts."""
    if is_standing(ctx, spec["number"]):
        return
    n = spec["number"]
    state, used, last = breakdown_state(spec["comments"])
    if state != "approve":
        why = {"none": "no fresh reviewer has checked its breakdown",
               "changes": f"the reviewer asked for changes (round {used} of {BREAKDOWN_ROUNDS})",
               "stuck": f"the reviewer asked for changes in {used} rounds, so the owner decides"}[state]
        raise ContractError(f"Spec #{n}'s breakdown isn't approved: {why}. A fresh reviewer checks the tickets, then "
                            f"`ticket.py breakdown {n} approve|changes --file <verdict>`")
    missing = sorted(set(nums) - tickets_of(last))
    if missing:
        raise ContractError(f"The approved breakdown of spec #{n} doesn't cover {', '.join(f'#{m}' for m in missing)}: "
                            f"have a fresh reviewer check them, then `ticket.py breakdown {n} approve|changes --file <verdict>`")


def breakdown_problems(issues: list[dict], limits: dict | None) -> list[str]:
    """What stops tickets from starting together: a template miss, or two unblocked tickets on the same files."""
    out = []
    for i in issues:
        out += [f"#{i['number']}: {p}" for p in lint_ticket(i["body"], limits)]
    for a, b, shared in touch_clashes({i["number"]: i["body"] for i in issues}):
        out.append(f"#{a} and #{b} are both unblocked and both touch {', '.join(sorted(shared))}; "
                   "add a blocking edge (`ticket.py block`) so one waits for the other")
        break
    return out


# `approve-spec` and `breakdown` ----------------------------------------------------------------------

def cmd_approve_spec(ctx, a):
    """Record the owner's approval of a spec. It is the go-ahead for the breakdown and the whole batch."""
    from .nextjob import owner_answer_ok          # nextjob imports this module
    ctx.need_role("orchestrator", "record the owner's approval of a spec")
    spec = ctx.issue(a.number)
    if "spec" not in label_names(spec["labels"]):
        raise ContractError(f"#{a.number} isn't a spec")
    if spec["state"] != "OPEN":
        raise ContractError(f"Spec #{a.number} is closed")
    if is_standing(ctx, a.number):
        raise ContractError(f"#{a.number} is the standing Small fixes spec: a queue, never approved")
    if bool(a.owner) == bool(a.answer):
        raise ContractError("Give the owner's approval exactly one way: --owner \"<their words>\", "
                            "or --answer <URL of their unsigned comment on the spec>")
    if a.owner is not None and not a.owner.strip():
        raise ContractError("--owner needs their actual words")
    if a.answer and not owner_answer_ok(a.answer, spec["comments"]):
        raise ContractError(f"--answer must link the owner's own (unsigned) comment on #{a.number}")
    existing = spec_approval(spec["comments"])
    if existing:
        print(f"Spec #{a.number} is already approved ({existing['createdAt']}); nothing to do.")
        return 0
    line = f'Owner: "{a.owner.strip()}"' if a.owner else f"Answer: {a.answer}"
    ctx.comment("issue", a.number, KW_SPEC_APPROVED,
                f"{line}\n\nThe breakdown and the batch may now go ahead; the owner is told, not asked.")
    print(f"Recorded the owner's approval of spec #{a.number}. Next: `ticket.py next --role orchestrator`.")
    return 0


def cmd_breakdown(ctx, a):
    """Record a fresh breakdown reviewer's verdict on the spec's open tickets. Two rounds, then the owner decides."""
    ctx.need_role("orchestrator", "record a breakdown verdict")
    from .github import read_file
    spec = ctx.issue(a.number)
    if "spec" not in label_names(spec["labels"]) or spec["state"] != "OPEN":
        raise ContractError(f"#{a.number} isn't an open spec")
    if is_standing(ctx, a.number):
        raise ContractError(f"#{a.number} is the standing Small fixes spec: its tickets have no breakdown review")
    require_spec_approved(ctx, spec, "the breakdown")
    body = read_file(a.file)
    if not body.strip():
        raise ContractError("A verdict needs --file with the reviewer's findings (and the interpretations it listed)")
    used = rounds_used(spec["comments"])
    if used >= BREAKDOWN_ROUNDS and not a.owner:
        raise ContractError(f"Spec #{a.number}'s breakdown has had {used} rounds of changes; there is no third round. "
                            "The owner decides: tell them what the reviewer keeps finding, then record their ruling with "
                            f"`ticket.py breakdown {a.number} approve|changes --file <f> --owner \"<their words>\"`")
    if a.owner is not None and not a.owner.strip():
        raise ContractError("--owner needs their actual words")
    issues = ctx.r.json(["gh", "issue", "list", "--state", "open", "--limit", "300", "--json",
                         "number,title,body,labels,comments,state"]) or []          # live: the verdict is a gate
    mine = sorted((i for i in issues if parent_of(i["body"]) == a.number and "spec" not in label_names(i["labels"])
                   and not is_wayfinder(i["labels"]) and ticket_type(i["body"]) not in UNCLAIMABLE),
                  key=lambda i: i["number"])
    if a.tickets:
        want = {int(x) for x in a.tickets.split(",") if x.strip()}
        if want - {i["number"] for i in mine}:
            raise ContractError(f"--tickets names {', '.join(f'#{n}' for n in sorted(want - {i['number'] for i in mine}))}, "
                                f"which aren't open tickets under spec #{a.number}")
        mine = [i for i in mine if i["number"] in want]
    if a.verdict == "approve":
        if not mine:
            raise ContractError(f"Spec #{a.number} has no open tickets to approve; file them with bt-to-tickets first")
        problems = breakdown_problems(mine, ctx.project.get("ticket_limits"))
        if problems:
            raise ContractError("Can't approve this breakdown yet: " + "; ".join(problems))
    rnd = 1 if a.owner and used >= BREAKDOWN_ROUNDS else used + 1
    listing = ", ".join(f"#{i['number']}" for i in mine)
    head = f"Round: {rnd}\nVerdict: {a.verdict}\nTickets: {listing}"
    if a.owner:
        head += f'\nOwner: "{a.owner.strip()}"'
    ctx.comment("issue", a.number, KW_BREAKDOWN, f"{head}\n\n{body.strip()}")
    print(f"Breakdown of spec #{a.number}, round {rnd}: {a.verdict} ({listing or 'no tickets'}).")
    if a.verdict == "changes" and not a.owner and used + 1 >= BREAKDOWN_ROUNDS:
        ctx.notify(f"{ctx.repo()} spec #{a.number} ({spec.get('title', '')}): the breakdown reviewer still asked for "
                   f"changes after {BREAKDOWN_ROUNDS} rounds; it waits on you")
        print(f"Two rounds of changes: nothing is published. Tell the owner what the reviewer keeps finding and what "
              f"you recommend; their ruling goes in with `ticket.py breakdown {a.number} approve|changes --file <f> --owner \"<words>\"`.")
    elif a.verdict == "changes":
        print("Fix the tickets, then a fresh reviewer checks them again (round "
              f"{rnd + 1} of {BREAKDOWN_ROUNDS}).")
    else:
        print(f"Next: `ticket.py batch start --tickets {','.join(str(i['number']) for i in mine)} --spec {a.number}`.")
    return 0


# the stage of each spec, for `next` --------------------------------------------------------------------

def spec_children(spec: dict, issues: list[dict]) -> list[dict]:
    """Open tickets under the spec that an implementer builds (not decisions or wayfinder tickets)."""
    return sorted((i for i in issues if parent_of(i["body"]) == spec["number"] and "spec" not in label_names(i["labels"])
                   and not is_wayfinder(i["labels"]) and ticket_type(i["body"]) not in UNCLAIMABLE),
                  key=lambda i: i["number"])


def ship_pr_of(ctx, spec: dict, prs: list[dict]) -> dict | None:
    n, integ = spec["number"], integration_branch(spec["comments"])
    for p in prs:
        head = p.get("headRefName") or ""
        if p.get("baseRefName") == ctx.main and (head.startswith(f"spec/{n}-") or head == integ) \
                and re.search(rf"^\s*Part of\s+#{n}\b", strip_comments(p.get("body") or ""), re.M | re.I):
            return p
    return None


def uncleared(ctx, spec: dict, ship: dict) -> list[str]:
    """What the ship PR changes that the spec's `## Owner clearances` (`Dependencies:` and `Paths:` lines) did not
    clear: owner-review files, and dependencies named in the PR's `## Dependencies`. The owner meets these at the ship."""
    given = parse_body(spec.get("body") or "")["sections"].get("owner clearances", "")
    cleared = {}
    for k, v in re.findall(r"^\s*(Dependencies|Paths):(.*)$", given, re.M | re.I):
        cleared.setdefault(k.lower(), []).extend(x.strip("`").lower() for x in re.split(r"[,\s]+", v) if x)
    matched, _ = review_file_groups(ctx, pr_files(ctx, ship))
    files = [f for f in matched if not any(path_matches(f, g) for g in cleared.get("paths", []))]
    deps = []
    for line in dependency_entries(ship.get("body")):
        name = (line.lstrip("-*").split() or [""])[0].strip("`").lower()
        if name and name not in cleared.get("dependencies", []):
            deps.append(name)
    return [f"{what} {', '.join(names)}" for what, names in (("owner-review files", files), ("new dependencies", deps)) if names]


def spec_stage(ctx, spec: dict, issues: list[dict], prs: list[dict]) -> dict:
    """Where an open spec is: {stage, job, owner, ship}. `job` is what the orchestrator does now (None when it
    waits on someone else); `owner` is a short label when only the owner can move it."""
    n, title, comments = spec["number"], spec.get("title", ""), spec["comments"]
    done = {"stage": "", "job": None, "owner": None, "ship": None}
    if is_standing(ctx, n) or keyword_comments(comments, KW_SHIPPED):
        return {**done, "stage": "shipped" if keyword_comments(comments, KW_SHIPPED) else "standing"}
    if not spec_approval(comments):
        return {**done, "stage": "approval", "owner": f"spec #{n} {title[:60]} (approval)"}
    kids = spec_children(spec, issues)
    if not kids:
        return {**done, "stage": "breakdown", "job":
                f"Break down spec #{n} ({title}): run bt-to-tickets and file each ticket with `ticket.py new --parent {n}`; "
                f"then a fresh sub-agent reviews the breakdown and you record its verdict with "
                f"`ticket.py breakdown {n} approve|changes --file <verdict>`."}
    nums = [i["number"] for i in kids]
    progressed = any(keyword_comments(i["comments"], KW_BATCH, by=ctx.orch) or status_of(i["labels"], ctx.labels)
                     for i in kids)                         # published: a ticket with a status is on the board
    if not progressed:
        state, used, last = breakdown_state(comments)
        listing = ", ".join(f"#{x}" for x in nums)
        if state == "stuck":
            return {**done, "stage": "stuck", "owner": f"spec #{n} {title[:60]} (breakdown)"}
        if state == "changes":
            return {**done, "stage": "revise", "job":
                    f"Revise the breakdown of spec #{n}: the reviewer asked for changes (round {used} of {BREAKDOWN_ROUNDS}; "
                    f"its findings are in the latest Breakdown review note on the spec). Fix the tickets with bt-to-tickets, "
                    f"then a fresh sub-agent reviews them again and `ticket.py breakdown {n} approve|changes --file <verdict>`."}
        if state == "none" or set(nums) - tickets_of(last):
            return {**done, "stage": "review", "job":
                    f"Review the breakdown of spec #{n} ({title}): a fresh sub-agent checks {listing} with the breakdown "
                    f"reviewer brief in bt-to-tickets, then `ticket.py breakdown {n} approve|changes --file <verdict>`."}
        if not batch_frontier(ctx, kids):                   # `batch start` would refuse: wait for a blocker to close
            waits = sorted({b for i in kids for b in ctx.open_blockers(i) if b not in nums})
            return {**done, "stage": "batch", "waits": f"spec #{n} {title[:60]} (waits on {', '.join(f'#{b}' for b in waits)})"}
        return {**done, "stage": "batch", "job":
                f"Start the batch on spec #{n} ({title}): `ticket.py batch start --tickets {','.join(map(str, nums))} --spec {n}`. "
                "It makes the integration branch, makes the tickets ready and notifies the owner, then prints what to tell them."}
    if any(active_batch(i["comments"], ctx.orch) for i in kids):
        return {**done, "stage": "building"}
    if any(status_of(i["labels"], ctx.labels) != ["landed-on-integration"] for i in kids):
        return {**done, "stage": "building"}
    integ = integration_branch(comments)
    if any(p.get("baseRefName") == integ for p in prs):             # a batch PR into the branch is still open
        return {**done, "stage": "building"}
    ship = ship_pr_of(ctx, spec, prs)
    if not ship:
        return {**done, "stage": "ship", "job":
                f"Ship spec #{n} ({title}): every ticket has landed on {integ}. Run bt-ship: bring {ctx.main} in, a fresh "
                f"final review of the whole branch, the demo and its PR to {ctx.main} (`Part of #{n}`)."}
    from .merge import merge_blockers                               # merge imports this module
    b = to_fix(merge_blockers(ctx, ship, []))                       # the ship PR is `merge`'s too: ask the same gate
    if not b:                                                       # only the owner's yes is left
        return {**done, "stage": "ready", "owner": f"spec #{n} {title[:60]} (ship PR #{ship['number']})",
                "ship": {"spec": n, "pr": ship["number"], "title": title, "uncleared": uncleared(ctx, spec, ship)}}
    if b.code == "ci":                                              # the owner's yes would meet a refusal
        return {**done, "stage": "ship-review", "red": b.red}
    return {**done, "stage": "cleanup" if b.code == "cleanup" else "ship-review", "job": fix_job(b)}


def source_pr(ctx, ticket: dict, prs: list[dict], issues: list[dict]) -> int | None:
    """The open PR this ticket was filed from (`new --from`; the PR holds a Filed note naming it), unless that
    PR is the branch the ticket builds on: its code is already there. Otherwise the base branch lacks that PR's
    code until it merges, so the ticket can't be built before. A `Type: fix` ticket, or one the PR's own ticket
    is blocked by (`ticket.py block`), never waits: it may be the very thing that PR's merge needs."""
    if ticket_type(ticket["body"]) == "fix":
        return None
    for p in prs:
        if any(re.match(rf"Filed\s+#{ticket['number']}:", c.get("body") or "") for c in p.get("comments") or []):
            needed = any(i["number"] in closing_refs(p.get("body") or "") and ticket["number"] in blocked_by_line(i["body"]) for i in issues)
            if p.get("headRefName") != ctx.spec_branch(ticket) and not needed:
                return p["number"]
    return None


def stage_of(ctx, spec: dict, issues: list[dict], prs: list[dict], memo: dict) -> dict:
    """`spec_stage`, worked out once per spec for one pass over the board: `memo` holds each answer by spec number."""
    if spec["number"] not in memo:
        memo[spec["number"]] = spec_stage(ctx, spec, issues, prs)
    return memo[spec["number"]]


def promote_blockers(ctx, ticket: dict, issues: list[dict], prs: list[dict], stages: dict | None = None) -> list[Blocker]:
    """What stops `check --promote`; `stages` (a `stage_of` memo, for `next` and `housekeep`) also waits while its spec is in planning:
    `batch start` readies those."""
    n, names, typ = ticket["number"], label_names(ticket["labels"]), ticket_type(ticket["body"])
    have = status_of(names, ctx.labels)
    never = ("A spec is never promoted; it carries 'spec' only" if typ == "spec" or "spec" in names else
             f"#{n} already has status '{have[0]}'" if len(have) == 1 else
             f"#{n} is not a ticket an implementer builds" if is_wayfinder(names) or not typ else "")
    if never:
        return [Blocker("never", never)]
    if len(have) > 1:
        return [Blocker("labels", f"#{n} has more than one status: {have}", fields={"ticket": n})]
    from .tickets import check_problems                     # tickets imports this module

    def lint():                                             # last: it reads GitHub, and a ticket that must wait needs none of it
        problems = check_problems(ctx, ticket)
        return [Blocker("lint", f"#{n} can't be promoted yet: " + "; ".join(problems), fields={"ticket": n})] if problems else []
    if typ in UNCLAIMABLE:                                  # a decision waits on the owner whatever stage the spec is at
        return lint()
    if waits := source_pr(ctx, ticket, prs, issues):
        return [Blocker("source", f"#{n} was filed from #{waits}, which is still open; its code isn't on the branch this ticket builds on. "
                            f"Promote it after #{waits} merges, or `ticket.py block <#{waits}'s ticket> --by {n}` if its merge needs this ticket")]
    parent = parent_of(ticket["body"])
    spec = next((i for i in issues if i["number"] == parent), None) or (ctx.find_issue(parent) if parent else None)   # closed: not in `issues`
    spec = spec if spec and "spec" in label_names(spec["labels"]) else None
    try:
        if spec:
            require_spec_approved(ctx, spec, "making its tickets ready")
    except ContractError as e:
        return [Blocker("unapproved", str(e))]
    if spec and stages is not None and stage_of(ctx, spec, issues, prs, stages)["stage"] in ("breakdown", "review", "revise", "stuck", "batch"):
        return [Blocker("planning", f"#{n} is one of spec #{spec['number']}'s tickets, which `batch start` makes ready once its "
                              "breakdown is approved; it is never promoted one by one")]
    return lint()          # a wait comes first: the fix to the template can't promote a ticket that is still waiting

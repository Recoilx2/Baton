from __future__ import annotations

import calendar
import re
import sqlite3
import sys
import time

import mirror

from .model import (
    BATCH, COMMENT_URL, SHIP, ContractError, IDENTITY, closing_refs, KW_APPROVED, is_held, KW_BATCH, KW_BATCH_END, KW_CHANGES,
    KW_HOUSEKEEPING, KW_LANDED, KW_RETRO, KW_SHIPPED, KW_SURVEY, LIST_COMMENTS_CAP, OWNER_STATES, active_batch, active_claim,
    door_field, field, first_line, identity_of, is_wayfinder, keyword_comments, label_names,
    live_claims, no_file_change, parent_of, parse_signature, pr_kind, role_of, status_of, strip_comments, ticket_type,
)
from .approval import closing_issues, own_pr
from .claims import batch_frontier, claim_blockers
from .planning import promote_blockers, spec_stage, stage_of
from .rules import FIXES, fix_job, owner_only, to_fix
from .session import halted_relays, live_relays, resumed_at, session_identity, started_at, started_ts, two_harness


def owner_answered(comments: list[dict]) -> bool:
    """An unsigned comment after the last signed one. Agents always sign
    (ticket.py does it), so on one shared account that's the owner."""
    last = max((c["createdAt"] for c in comments or [] if parse_signature(c.get("body"))), default="")
    return any(not parse_signature(c.get("body")) and c["createdAt"] > last for c in comments or [])


def ticket_comment(answer: str, comments: list[dict]) -> dict | None:
    """The comment of this ticket that `answer` links, matched by the id after `#issuecomment-`: a link to another
    ticket's comment (even with this ticket's number in the path) finds nothing."""
    m = re.search(r"#issuecomment-(\d+)\s*$", answer or "")
    return next((c for c in comments or [] if m and re.search(rf"#issuecomment-{m.group(1)}$", c.get("url") or "")), None)


def owner_answer_ok(answer: str, comments: list[dict], words: str | None = None) -> bool:
    """A one-way decision's --answer is a comment URL for the owner's word: the
    orchestrator quotes the owner with --owner, or the URL is that unsigned comment."""
    c = ticket_comment(answer, comments)
    return bool(COMMENT_URL.search(answer or "")) if words and words.strip() else bool(c) and not parse_signature(c.get("body"))


def comments_truncated(issue: dict) -> bool:
    """Might a listed issue's comments be cut off? Only then is a `view` worth it."""
    return len(issue.get("comments") or []) >= LIST_COMMENTS_CAP


def full_comment_issues(ctx, issues: list[dict], by_n: dict | None = None) -> list[dict]:
    """Re-read only the listed issues whose comments decide a job. A gh list's
    `--json comments` holds the last 100, which can hide a claim or a Batch;
    the copy holds every comment, so this is for the fallback path only."""
    out = []
    for i in issues:
        statuses = status_of(i.get("labels"), ctx.labels)
        relevant = "spec" in label_names(i["labels"]) or any(
            s in OWNER_STATES or s in ("in-progress", "needs-review", "landed-on-integration")
            for s in statuses)
        if relevant and comments_truncated(i):
            try:
                i = ctx.issue(i["number"])
            except (ContractError, KeyError):        # a stale list row must not break `next`
                pass
            else:
                if by_n is not None:
                    by_n[i["number"]] = i
        out.append(i)
    return out


def load_issues(ctx) -> tuple[list[dict], dict]:
    """Every open issue, by number, with the comments that decide a job in full; and the same rows by number."""
    issues = sorted(ctx.mirror_or_gh(lambda m: m.issues("open", limit=300),
                                     ["gh", "issue", "list", "--state", "open", "--limit", "300", "--json",
                                      "number,title,body,labels,comments,state,createdAt"]),
                    key=lambda i: i["number"])
    by_n = {i["number"]: i for i in issues}
    if not ctx.using_copy():
        issues = full_comment_issues(ctx, issues, by_n)
    return issues, by_n


def load_prs(ctx) -> list[dict]:
    return sorted(ctx.mirror_or_gh(lambda m: m.prs("open", limit=300),
                                   ["gh", "pr", "list", "--state", "open", "--limit", "300", "--json",
                                    "number,title,body,comments,headRefName,headRefOid,baseRefName,state,createdAt"]),
                  key=lambda p: p["number"])


def next_job(ctx, role: str, info: dict | None = None, relay: bool = False) -> str | None:
    """The one job that is `role`'s turn, as an instruction any agent can follow.
    `info`, if given, is filled in for the orchestrator with what is still in
    flight and what waits on the owner (see `idle_note`). `relay` is set only by
    relay.py: its session runs a whole batch itself, so a batch's tickets are
    never offered to it as separate jobs. Interactive implementers keep being
    offered each ready batch ticket, and the batch job only while nobody holds
    a claim in it."""
    issues, by_n = load_issues(ctx)

    def st(i):
        s = status_of(i.get("labels"), ctx.labels)
        return s[0] if len(s) == 1 else ""

    prs = load_prs(ctx)
    if role == "owner":
        waiting = [f"#{i['number']} waits on you ({st(i)}): {i['title']}" for i in issues if st(i) in OWNER_STATES]
        return "\n".join(waiting + planning_owner_lines(ctx, issues, prs)) or None

    from .merge import merge_blockers                   # merge imports this module through decisions
    closing = lambda p: closing_issues(ctx, p, by_n)    # the tickets a PR closes, closed ones too

    if role == "implementer":
        me = ctx.identity() if role_of(ctx.sig) == "implementer" and IDENTITY.match(identity_of(ctx.sig)) else "implementer"
        runs = batch_runs(ctx, issues, by_n)
        in_batch = {i["number"] for r in runs for i in r["members"]} if relay else set()
        batch_job = None                                # one session runs the whole batch
        for r in runs:
            held = [i for i in r["members"] if st(i) == "in-progress" and active_claim(i["comments"])]
            if r["open"] and (relay or not held):       # interactive: only while nobody is running it
                batch_job = (f"Run the batch on spec #{r['spec']} (target {r['target']}): "
                             f"run bt-implement-spec (`ticket.py batch next {r['spec']}` lists the frontier).")
                break
        if batch_job and relay:                         # a relay session does it all, so this comes first
            return batch_job
        for i in issues:
            if i["number"] in in_batch:
                continue
            c = active_claim(i["comments"]) if st(i) == "in-progress" else None
            if c and identity_of(parse_signature(c["body"])) == me:
                return f"Resume #{i['number']} ({i['title']}): you hold its claim. Run bt-implement."
        def mine(p):                                    # merge your own ticket's PR, never another implementer's
            held = [live_claims(i["comments"]) for i in closing(p)]
            return bool(held) and all(c and identity_of(parse_signature(c[-1]["body"])) == me for c in held)

        for p in prs:                                   # batch run: the implementer merges into batch/*
            if pr_kind(p["baseRefName"]) is BATCH and mine(p) and not merge_blockers(ctx, p, closing(p), batch=True):
                return f"Merge PR #{p['number']} into {p['baseRefName']}: `job.py merge {p['number']} --batch` (bt-implement-spec)."
        if batch_job:                                   # interactive: after your own resume and merge
            return batch_job
        i = buildable(ctx, issues, in_batch)           # the batch session builds its own tickets
        return f"Build #{i['number']} ({i['title']}): `ticket.py claim {i['number']}`, then run bt-implement." if i else None
    if info is not None:
        info.update(in_flight_and_owner(ctx, issues, prs))
    closed_specs = agent_closed_specs(ctx)
    issues_and_shipped = with_shipped(ctx, issues, closed_specs)     # closing a spec must not lose its duties
    duty = housekeeping_due(ctx, issues_and_shipped)
    if duty:                                        # first: it unblocks stale claims
        return duty
    job = batch_end_job(ctx, issues, by_n)
    if job:                                             # ends the batch, which opens the PR to review
        return job
    from .batch import standing_branch                  # batch imports this module
    standing = standing_branch(ctx)
    for p in prs:                                       # orchestrator
        batch = pr_kind(p["baseRefName"]) is BATCH      # its implementer merges it (`merge --batch`): the orchestrator only fixes what blocks it
        if not batch and pr_kind(p["headRefName"]) is SHIP and p["baseRefName"] == ctx.main and p["headRefName"] != standing:
            continue                                    # a spec's ship PR is planning's (spec_stage); the standing spec's isn't
        blockers = merge_blockers(ctx, p, closing(p), batch=batch)
        if not blockers and not batch:
            return f"Merge PR #{p['number']}: `job.py merge {p['number']}`."
        if b := to_fix(blockers):
            if FIXES[b.code].role == "orchestrator":
                return fix_job(b)
            if b.red and info is not None and not batch:    # red CI: merge would refuse it, so don't offer it again and again
                info.setdefault("red", []).append(b.red)
    for i in issues:
        if ticket_type(i["body"]) == "decision" and door_field(i["body"]) == "two-way":
            return (f"Decide #{i['number']} ({i['title']}): it is a two-way door, so choose the recommended option and "
                    f"`ticket.py decide {i['number']} --file <Choice, Evidence and Undo lines>`; tell the owner after.")
    for i in issues:
        if st(i) in OWNER_STATES and owner_answered(i["comments"]):
            return (f"#{i['number']} has an unsigned reply, likely the owner's: record it with `ticket.py note {i['number']} "
                    f"--keyword Decided --file <their words>`, then act on it (`ticket.py set {i['number']} ready-for-agent "
                    f"--note <why> --owner \"<their words>\"`, or `ticket.py close`).")
    for i in issues:                                    # a handed-off ticket that changes no file has no PR to merge
        if st(i) == "needs-review" and no_file_change(i["body"]) and not any(i["number"] in closing_refs(p["body"]) for p in prs):
            return (f"Close #{i['number']} ({i['title']}): it changes no file, so its Handoff is the review. Check its **Did:**, "
                    f"then `ticket.py close {i['number']} --reason completed --note <URL of what it filed>`.")
    stages = {}                                         # each spec's stage, worked out once for this `next`
    for i in issues:
        names = label_names(i["labels"])
        if is_held(names, i["comments"]):
            continue                                 # held on purpose: neither triaged nor promoted
        if "needs-triage" in names:
            return f"Triage #{i['number']} ({i['title']}): run bt-triage."
        blockers = promote_blockers(ctx, i, issues, prs, stages)
        if not blockers:
            return f"Promote #{i['number']}: `ticket.py check {i['number']} --promote`."
        if FIXES[blockers[0].code].role == "orchestrator":
            return fix_job(blockers[0])
    chore = retro_due(ctx, issues_and_shipped) or checkpoint_due(ctx, issues_and_shipped, closed_specs, info) \
        or survey_due(ctx)                   # the survey is a proposal: it never hides a retro or checkpoint
    return chore or planning_job(ctx, issues, prs, info, closed_specs, stages) or relay_job(ctx) \
        or batch_dispatch_job(ctx, issues, by_n)


def planning_job(ctx, issues: list[dict], prs: list[dict], info: dict | None, closed: list[dict], stages: dict) -> str | None:
    """The first open spec with planning or shipping work for the orchestrator. A spec that waits on the owner
    (approval, a stuck breakdown, "ship it") is noted in `info` and the next spec is tried. One spec builds at a
    time: no batch starts while another spec is building or waits to ship, and the first after a ship in this
    session is a stage boundary, so the owner chooses to carry on here or in a new session."""
    specs = [(i, stage_of(ctx, i, issues, prs, stages)) for i in issues if "spec" in label_names(i["labels"])]
    busy = any(s["stage"] in ("building", "ship", "ship-review", "cleanup", "ready") for _, s in specs)
    since = started_at(ctx.root, session_identity(ctx, "orchestrator"))
    shipped = lambda i: max((c["createdAt"] for c in keyword_comments(i["comments"], KW_SHIPPED)), default="")
    live = sorted((i for i in [*issues, *closed] if "spec" in label_names(i["labels"]) and since
                   and shipped(i) >= since), key=shipped)          # live[-1]: the latest to ship
    for spec, s in specs:
        if s["stage"] == "batch" and s["job"]:
            if busy:
                continue
            if live:
                return (f"End of a stage: spec #{live[-1]['number']} ({live[-1]['title']}) shipped in this session. Tell the "
                        f"owner it is live and that spec #{spec['number']} ({spec['title']}) is next, and ask whether to carry "
                        f"on here or in a new session with `/bt-resume`. Once they say carry on: " + s["job"])
        if s["job"]:
            return s["job"]
        if s["owner"] and info is not None:
            info["owner"] = sorted(set(info["owner"] + [s["owner"]]))
        if s["ship"] and info is not None:
            info.setdefault("ship", []).append(s["ship"])
        if s.get("red") and info is not None:
            info.setdefault("red", []).append(s["red"])
        if s.get("waits") and info is not None:
            info.setdefault("waits", []).append(s["waits"])
    return None


def planning_owner_lines(ctx, issues: list[dict], prs: list[dict]) -> list[str]:
    """What only the owner can move in the planning flow, for `next --role owner`."""
    out = []
    for spec in (i for i in issues if "spec" in label_names(i["labels"])):
        s = spec_stage(ctx, spec, issues, prs)
        n, title = spec["number"], spec["title"]
        if s["stage"] == "approval":
            out.append(f"spec #{n} waits on your approval: {title}")
        elif s["stage"] == "stuck":
            out.append(f"spec #{n}'s breakdown wasn't approved after two rounds; it waits on your ruling: {title}")
        elif s["stage"] == "ready":
            out.append(f"spec #{n} is ready: PR #{s['ship']['pr']} waits on your go-ahead to ship: {title}")
    return out


def relay_job(ctx) -> str | None:
    """Two harnesses: the implementer's session starts only when the orchestrator starts a relay for it."""
    if not two_harness(ctx) or any(role_of(i) != "orchestrator" for i in live_relays(ctx)):   # the routine loop isn't a relay for it
        return None
    halted = halted_relays(ctx)                  # first, even with its ticket still claimed: nothing else will move it
    if halted:
        who, why = halted[0]
        return (f"Relay {who} halted: {why}. If that doesn't already name the cause, dispatch a fresh sub-agent with bt-diagnosing-bugs "
                f"to read `relay.py log --as {who} --tail 100` and name it; fix what the team can, tell the owner "
                f"what stopped, then restart with `python3 tools/agents/relay.py start --detach --as {who}` "
                f"(or clear it with `relay.py stop --as {who}` if it shouldn't run again).")
    if not next_job(ctx, "implementer", relay=True):
        return None
    return ("Start the implementer relay: `python3 tools/agents/relay.py start --detach --as implementer#1` "
            "(`relay.py status` shows whether one is running); never read its logs.")


def buildable(ctx, issues: list[dict], skip: set) -> dict | None:
    """The first ticket outside `skip` that `claim` would accept: what `Build` offers an implementer."""
    return next((i for i in issues if i["number"] not in skip and not is_wayfinder(i["labels"])
                 and not claim_blockers(ctx, i, issues)), None)


def batch_dispatch_job(ctx, issues: list[dict], by_n: dict) -> str | None:
    """One harness: no relay will run an active batch, so the orchestrator gives it to an `implementer#1` sub-agent.
    Offered while the batch has work and nobody holds a claim in it, which also re-dispatches after a restart. A
    claim from before the orchestrator's last `/bt-resume` (`next --fresh`) is a sub-agent that ended with the last
    session: released first. A ready ticket outside any batch gets the same sub-agent, as no relay will build it."""
    if two_harness(ctx):
        return None
    since = resumed_at(ctx.root)
    runs = batch_runs(ctx, issues, by_n)
    for r in runs:
        claims = [(i["number"], c) for i in r["members"] if (status_of(i["labels"], ctx.labels) or [""])[0] == "in-progress"
                  and (c := active_claim(i["comments"]))]
        dead = [n for n, c in claims if since and c["createdAt"] < since]
        if claims and len(dead) == len(claims):
            return (f"Release #{dead[0]}: its claim is from before this session's `/bt-resume`, so the sub-agent holding it "
                    f"ended with the last session. `ticket.py release {dead[0]} --reason \"its implementer ended with the last "
                    f"session\"`, then `next` again.")
        if r["open"] and not claims:
            return (f"Dispatch the batch on spec #{r['spec']} (target {r['target']}): a fresh sub-agent as `implementer#1` "
                    f"runs bt-implement-spec (`ticket.py batch next {r['spec']}` lists the frontier). It claims within minutes: "
                    f"dispatch once, then wait on `next`.")
    i = buildable(ctx, issues, {m["number"] for r in runs for m in r["members"]})
    if i:
        return (f"Dispatch #{i['number']} ({i['title']}): a fresh sub-agent as `implementer#1` runs bt-implement on it "
                f"(`ticket.py claim {i['number']}`). It claims within minutes: dispatch once, then wait on `next`.")
    return None


def agent_closed_specs(ctx) -> list[dict]:
    """Closed specs the orchestrator signed a Closed note on (so not those the owner closed earlier)."""
    rows = ctx.mirror_or_gh(lambda m: m.issues("closed", label="spec", limit=100),
                            ["gh", "issue", "list", "--state", "closed", "--label", "spec", "--limit", "100",
                             "--json", "number,title,body,labels,comments,state,createdAt"])
    return [r for r in rows if keyword_comments(r["comments"], "Closed", by=ctx.orch)]


def shipped_closed_specs(ctx, issues: list[dict], rows: list[dict]) -> list[dict]:
    """Of the specs `ticket.py` closed, those with a duty still due: their last Shipped note has
    no later Retro, or is newer than the latest Housekeeping note."""
    if not rows:
        return []
    housekept = max((c["createdAt"] for i in issues + rows for c in
                     keyword_comments(i["comments"], KW_HOUSEKEEPING, by=ctx.orch)), default="")
    out = []
    for r in rows:
        shipped = keyword_comments(r["comments"], KW_SHIPPED)
        retros = keyword_comments(r["comments"], KW_RETRO)
        if shipped and (not retros or retros[-1]["createdAt"] <= shipped[-1]["createdAt"]
                        or shipped[-1]["createdAt"] > housekept):
            out.append(r)
    return sorted(out, key=lambda i: i["number"])


def with_shipped(ctx, issues: list[dict], closed_specs: list[dict] | None = None) -> list[dict]:
    """The open issues and the closed specs a duty is still due on. `next` and `housekeep` both name the spec that
    carries the Housekeeping note from this list, so the note `next` asks for can always be written."""
    return issues + shipped_closed_specs(ctx, issues, agent_closed_specs(ctx) if closed_specs is None else closed_specs)


def housekeeping_target(ctx, issues: list[dict]) -> dict | None:
    """The spec that carries the Housekeeping note: the Small fixes spec, else the first open spec."""
    specs = [i for i in issues if "spec" in label_names(i["labels"])]
    if not specs:
        return None
    want = ctx.project.get("small_fixes_spec")
    return next((i for i in specs if i["number"] == want), specs[0])


def housekeeping_due(ctx, issues: list[dict]) -> str | None:
    """A Shipped note or an ended batch with no later Housekeeping note on the
    Small fixes spec (or the open spec) leaves stale claims to clear. With no
    note at all, housekeeping is due once there is a spec to record it on."""
    target = housekeeping_target(ctx, issues)
    if not target:
        return None
    notes = keyword_comments(target["comments"], KW_HOUSEKEEPING, by=ctx.orch)
    activity = [c["createdAt"] for i in issues for c in i["comments"]
                if first_line(c["body"]) in (KW_SHIPPED, KW_BATCH_END)]
    if not notes or (activity and max(n["createdAt"] for n in notes) <= max(activity)):
        return (f"Housekeeping due: run `ticket.py housekeep` (it records the Housekeeping note on spec "
                f"#{target['number']} itself).")
    return None


def retro_due(ctx, issues: list[dict]) -> str | None:
    """A spec that shipped with no Retro note since it names the retro job."""
    for i in issues:
        if "spec" not in label_names(i["labels"]):
            continue
        shipped = keyword_comments(i["comments"], KW_SHIPPED)
        if not shipped:
            continue
        retros = keyword_comments(i["comments"], KW_RETRO)
        if retros and retros[-1]["createdAt"] > shipped[-1]["createdAt"]:
            continue
        return (f"Retro due on spec #{i['number']}: run bt-retro in a fresh sub-agent, "
                f"then ticket.py note {i['number']} --keyword Retro")
    return None


def checkpoint_due(ctx, issues: list[dict], closed_specs: list[dict] = (), info: dict | None = None) -> str | None:
    """After this many merges and review verdicts on open specs since the
    orchestrator's last Report note, post a Report and keep working. Counted from
    GitHub activity, not from a model's guess at how full its context is.
    `restart_after_jobs` is the old name of the setting; existing projects still have it."""
    every = int(ctx.project.get("checkpoint_after_jobs", ctx.project.get("restart_after_jobs", 8)))
    if every < 1:
        return None
    spec_issues = [i for i in issues if "spec" in label_names(i["labels"])]
    if not spec_issues:
        return None
    specs = {i["number"] for i in spec_issues}
    reports = [c["createdAt"] for i in spec_issues
               for c in keyword_comments(i["comments"], "Report", by=ctx.orch)]
    reports += [c["createdAt"] for i in closed_specs                # a Report on a spec closed since still counts
                for c in keyword_comments(i["comments"], "Report", by=ctx.orch)]
    since = max(reports, default="")
    prs = ctx.mirror_or_gh(lambda m: m.prs("all", limit=100),
                           ["gh", "pr", "list", "--state", "all", "--limit", "100", "--json",
                            "number,body,comments,headRefName,baseRefName,state,mergedAt"])
    events = []
    for p in prs:
        m = re.search(r"^\s*Part of\s+#(\d+)", strip_comments(p.get("body") or ""), re.M | re.I)
        if not m or int(m.group(1)) not in specs:
            continue
        if (p.get("mergedAt") or "") > since and pr_kind(p.get("baseRefName")) is not BATCH:
            events.append(p["mergedAt"])            # the orchestrator's merge
        for kw in (KW_APPROVED, KW_CHANGES):
            events += [c["createdAt"] for by in (ctx.orch, "reviewer") for c in keyword_comments(p.get("comments"), kw, by=by)
                       if c["createdAt"] > since]
    if info is not None:
        info["unreported"] = len(events)            # `idle_note` says "Report due" before the orchestrator stops
    if len(events) >= every:
        return ("Checkpoint due: post your Report on the open spec (`ticket.py report` has the facts; "
                "`ticket.py note <spec> --keyword Report --file <report>`) and keep working")
    return None


def batch_runs(ctx, issues: list[dict], by_n: dict) -> list[dict]:
    """Active batches (an orchestrator `Batch` start with no `Batch ended` after it), by target:
    {target, spec, members (open tickets), reported (an implementer `Batch report` on the spec after
    the start, and no member can be claimed now: a report posted while work is still claimable
    doesn't end the batch), open (not reported, and some member is neither landed nor waiting on
    the owner, and something can be claimed or is already under way: there is work for a batch session)}."""
    batches: dict[str, list[dict]] = {}
    for i in issues:
        target = active_batch(i["comments"], ctx.orch)
        if target:
            batches.setdefault(target, []).append(i)
    out = []
    for target, members in sorted(batches.items()):
        spec = parent_of(members[0]["body"])
        started = max(c["createdAt"] for i in members
                      for c in keyword_comments(i["comments"], KW_BATCH, by=ctx.orch) if field(c["body"], "Target") == target)
        reports = keyword_comments(by_n.get(spec, {}).get("comments", []), "Batch report", by="implementer")
        todo = [i for i in members if (status_of(i["labels"], ctx.labels) or [""])[0]
                not in ({"landed-on-integration"} | OWNER_STATES)]
        claimable = batch_frontier(ctx, todo)
        reported = any(c["createdAt"] > started for c in reports) and not claimable
        stuck = all(status_of(i["labels"], ctx.labels) == ["ready-for-agent"] for i in todo) \
            and not claimable                           # everything left is blocked: no session can claim anything
        out.append({"target": target, "spec": spec, "members": members, "reported": reported,
                    "open": spec is not None and not reported and bool(todo) and not stuck})
    return out


def batch_end_job(ctx, issues: list[dict], by_n: dict) -> str | None:
    """A batch whose implementer has posted the `Batch report` and which the
    orchestrator hasn't ended: `batch end` is the orchestrator's turn."""
    for run in batch_runs(ctx, issues, by_n):
        target, spec, members = run["target"], run["spec"], run["members"]
        if spec is None or not run["reported"]:
            continue
        listed = [c for c in keyword_comments(members[0]["comments"], KW_BATCH, by=ctx.orch)
                  if field(c["body"], "Target") == target]
        m = re.search(r"^Tickets:\s*(.+)$", listed[-1]["body"], re.M)
        nums = ",".join(re.findall(r"\d+", m.group(1))) if m else ",".join(str(i["number"]) for i in members)
        landed = any(status_of(i["labels"], ctx.labels) == ["landed-on-integration"] for i in members)
        probes = ' --probes "<command> green N/N"' if landed else ""      # an empty batch needs no checks
        return (f"End batch on spec #{spec}: `ticket.py batch end --tickets {nums} --spec {spec}{probes}`, then review the batch PR "
                f"it opens (bt-code-review in a fresh sub-agent) and `job.py merge` it.")
    return None


def classify_flight(ctx, issues: list[dict], prs: list[dict]) -> tuple[list[tuple[dict, str]], list[str]]:
    """(in flight as (issue, status or ""), owner items): the one place that says which is which. With an implementer relay
    running, a ready ticket it can claim is work in flight too: the relay picks it up within minutes."""
    from .merge import merge_blockers                   # merge imports this module through decisions
    by_n, flight, owner, asked = {i["number"]: i for i in issues}, [], [], set()
    relay = two_harness(ctx) and any(role_of(r) == "implementer" for r in live_relays(ctx))
    for p in prs:                                       # a PR waits on the owner when only the owner can clear it
        tickets = closing_issues(ctx, p, by_n)
        if owner_only(blockers := merge_blockers(ctx, p, tickets)):
            owner.append(f"{numbered(p, 'PR ')} ({fix_job(blockers[0])})")
            asked |= {i["number"] for i in tickets if own_pr(i, p)}
    for i in issues:
        names = label_names(i["labels"])
        s = status_of(names, ctx.labels)
        s = s[0] if len(s) == 1 else ""
        if "spec" in names:
            continue
        if s in OWNER_STATES or (s == "needs-review" and i["number"] in asked):
            owner.append(numbered(i))
        elif s in ("in-progress", "needs-review") or active_batch(i["comments"], ctx.orch):
            flight.append((i, s if s != "ready-for-agent" else ""))      # a ready batch member is "in a batch"
        elif relay and s == "ready-for-agent" and not claim_blockers(ctx, i, issues):
            flight.append((i, s))
            relay = False                   # one claimable ticket is work in flight; asking about the rest costs GitHub calls each
        if ticket_type(i["body"]) == "decision" and door_field(i["body"]) == "one-way":
            owner.append(numbered(i))
    return flight, sorted(set(owner))


def in_flight_and_owner(ctx, issues: list[dict], prs: list[dict]) -> dict:
    """What keeps the orchestrator working (in-progress or needs-review tickets,
    a running batch) and what only the owner can move (owner states; PRs into main)."""
    flight, owner = classify_flight(ctx, issues, prs)
    return {"flight": [f"{numbered(i)} ({FLIGHT_WORDS.get(s, 'in a batch')})" for i, s in flight], "owner": owner}


FLIGHT_WORDS = {"in-progress": "in progress", "needs-review": "in review", "ready-for-agent": "ready for the implementer relay"}   # any other status here means "in a batch"
FLIGHT_SHOWN = 5                    # items named in the line; the rest are counted
FLIGHT_TITLE = 60


def short_title(row: dict, limit: int = FLIGHT_TITLE) -> str:
    return " ".join((row.get("title") or "").split())[:limit]


def numbered(row: dict, kind: str = "") -> str:
    """"#2 Add login": the number with the title beside it, so the plain words are what gets repeated to the owner."""
    return f"{kind}#{row['number']} {short_title(row)}".rstrip()


def inflight_line(ctx) -> tuple[str, bool]:
    """(one line saying what is in flight, whether anything is). Read-only: `ticket.py inflight`."""
    issues, _ = load_issues(ctx)
    flight, _owner = classify_flight(ctx, issues, load_prs(ctx))
    if not flight:
        return "Nothing is in flight.", False
    counts: dict[str, int] = {}
    for _, s in flight:
        word = FLIGHT_WORDS.get(s, "in a batch")
        counts[word] = counts.get(word, 0) + 1
    n = len(flight)
    items = [f'ticket #{i["number"]} "{short_title(i)}" ({FLIGHT_WORDS.get(s, "in a batch")})'
             for i, s in flight[:FLIGHT_SHOWN]]
    if n > FLIGHT_SHOWN:
        items.append(f"and {n - FLIGHT_SHOWN} more")
    return (f"{n} {'ticket' if n == 1 else 'tickets'} in flight ({', '.join(f'{c} {w}' for w, c in counts.items())}): "
            + "; ".join(items) + ".", True)


def listed(items: list[str]) -> str:
    """The items, at most FLIGHT_SHOWN named and the rest counted."""
    more = [f"and {len(items) - FLIGHT_SHOWN} more"] if len(items) > FLIGHT_SHOWN else []
    return "; ".join(items[:FLIGHT_SHOWN] + more)


def idle_note(info: dict) -> str:
    """The sentence after "Nothing for the orchestrator": keep going, or stop."""
    ship = "".join(f' Spec #{s["spec"]} is ready to ship (PR #{s["pr"]}): tell the owner "{s["title"]} is ready. Here is what '
                   f'it does and how it was proved. Ship it?" Before the question, say how they can try it themselves: what to '
                   f'run or open, in plain words (the project records no run command). Merge with `job.py merge {s["pr"]} --owner-go-ahead '
                   f'"<their words>"` once they say yes.' + (f" Say that this ship also brings {'; '.join(s['uncleared'])}, which the spec's "
                   f"Owner clearances did not cover; their go-ahead covers them." if s.get("uncleared") else "") for s in info.get("ship", []))
    due = (f" Report due: {info['unreported']} merges and verdicts are unreported; post one (`ticket.py report`) before you stop."
           if info.get("unreported") else "")
    red = (f" CI is red on approved {listed(info['red'])}: if the code broke it, fix it on the branch. "
             "If CI itself failed (an outage), it is the owner's to run again in GitHub. Say so in the Report."
             if info.get("red") else "")
    ship += red
    if info["flight"]:
        return (f"{ship} Work is still in flight: {listed(info['flight'])}. Don't end your turn: "
                f"`ticket.py next --role orchestrator --wait 4h`, in the background if you can. "
                "If you must end your turn to wait, end it with your message to the owner (`AGENTS.md`), written from `ticket.py card`."
                + (f" The owner is also holding up {listed(info['owner'])}: keep that for the Report, don't ask now."
                   if info["owner"] else ""))
    if info.get("red"):                             # the orchestrator's to act on, never a reason to stop
        return (f"{red} Act on it, then run `ticket.py next --role orchestrator` again."
                + (f" The owner is also holding up {listed(info['owner'])}: keep that for the Report, don't ask now."
                   if info["owner"] else "") + due)
    if info["owner"]:
        return f"{ship} Only the owner can unblock what is left: {listed(info['owner'])}.{due} Report and stop."
    waits = f" Still waiting on blockers outside their spec: {listed(info['waits'])}." if info.get("waits") else ""
    return f"{red} Nothing is left.{waits}{due}"


def survey_due(ctx) -> str | None:
    """Architecture survey due once a spec has shipped (a Shipped note) after the last signed Survey note; it names
    that spec. `survey_every_merged_tickets` above 0 also triggers it after that many merged ticket PRs."""
    every = int(ctx.project.get("survey_every_merged_tickets", 0))
    # The note can be on any spec, not just one a merged PR happens to name.
    rows = ctx.mirror_or_gh(lambda m: m.issues("all", label="spec", limit=100),
                            ["gh", "issue", "list", "--label", "spec", "--state", "all", "--limit", "100",
                             "--json", "number,title,comments"])
    notes = [c for row in rows for c in keyword_comments(row.get("comments"), KW_SURVEY, by=ctx.orch)]
    last = max((c["createdAt"] for c in notes), default="")
    how = ("post its `Survey` note (`ticket.py note <spec> --keyword Survey --file <report>`) to reset it.")
    ships = sorted((c["createdAt"], row) for row in rows for c in keyword_comments(row.get("comments"), KW_SHIPPED)
                   if c["createdAt"] > last)
    if ships:
        row = ships[-1][1]
        return (f"Architecture survey due: spec #{row['number']} ({row.get('title', '')}) shipped since the last Survey note. "
                f"Propose it to the owner: bt-improve-codebase-architecture on the areas that spec changed, delivered as a report, "
                f"not an interruption; {how}")
    if every < 1:
        return None
    prs = ctx.mirror_or_gh(lambda m: m.prs("merged", limit=300),
                           ["gh", "pr", "list", "--state", "merged", "--limit", "300", "--json",
                            "number,body,headRefName,mergedAt"])
    merged = [p for p in prs if p.get("mergedAt", "") > last and not pr_kind(p["headRefName"]).aggregate]
    if len(merged) >= every:
        return (f"Architecture survey due: {len(merged)} ticket PRs merged since the last Survey note "
                f"(every {every}). Propose it to the owner: bt-improve-codebase-architecture "
                f"on the areas the last specs touched, delivered as a report, not an interruption; {how}")
    return None


def latest_update(ctx):
    """(number, updated_at) of the repo's most recently updated issue or PR,
    mirror.UNCHANGED on a 304, or None if the probe can't be read. One conditional
    request, with a tag this process keeps for itself (not `sync`'s stored one, so another
    agent's sync can't hide a change), keeps idle polls free of GraphQL."""
    try:
        p = mirror.probe(ctx.r, ctx.repo(), root=ctx.root, local=True)
        if p.stamp != mirror.UNCHANGED:
            ctx.refresh_tracker()          # the copy is stale: re-sync on the full check
        return p.stamp
    except (mirror.MirrorError, ContractError, sqlite3.Error, OSError, ValueError) as e:
        print(f"note: tracker probe failed ({e}); checking in full", file=sys.stderr)
        ctx.refresh_tracker()              # a failed probe must never reuse an old snapshot
        return None


STAGE_WORDS = {"approval": "waits on your approval", "breakdown": "being planned", "review": "being planned",
               "revise": "being planned", "stuck": "stuck on its breakdown", "batch": "not started", "building": "being built",
               "ship": "in final review", "ship-review": "in final review", "cleanup": "in final review", "ready": "ready to ship"}


def card(ctx) -> str:
    """The facts the orchestrator writes the owner's message from, at any stop and for `/bt-status`, worked out from
    the board so the counts and the next step are exact. Done, Left, Waiting on you, Stopped (only when a relay has),
    Clock (only when this session's start is known), Next."""
    issues, _ = load_issues(ctx)
    prs = load_prs(ctx)
    since = started_at(ctx.root, session_identity(ctx, "orchestrator"))
    when = lambda i: max((c["createdAt"] for c in keyword_comments(i["comments"], KW_SHIPPED)), default="")
    closed = agent_closed_specs(ctx)
    shipped = sorted((i for i in issues + closed if "spec" in label_names(i["labels"]) and since
                      and when(i) >= since), key=when)
    left = [(i, s) for i in issues if "spec" in label_names(i["labels"])
            for s in [spec_stage(ctx, i, issues, prs)] if s["stage"] in STAGE_WORDS]
    total = len(shipped) + len(left)
    pos = {i["number"]: k for k, (i, _) in enumerate(left, len(shipped) + 1)}

    def spec(i, words=""):
        return f"spec {pos.get(i['number'], '?')} of {total} ({short_title(i)}{', ' + words if words else ''})"

    done = [f"spec {k} of {total} ({short_title(i)}) shipped" for k, i in enumerate(shipped, 1)]
    for i, s in left:
        kids = [c for c in issues if parent_of(c.get("body") or "") == i["number"]]
        landed = [c for c in kids if "landed-on-integration" in label_names(c["labels"])]
        if s["stage"] == "building" and kids:
            done.append(f"{len(landed)} of {len(kids)} tickets of {spec(i)} landed")
    owner = sorted(set(classify_flight(ctx, issues, prs)[1] + [s["owner"] for _, s in left if s["owner"]]))
    halted = halted_relays(ctx)
    busy = [i for i, s in left if s["stage"] in ("building", "ship", "ship-review", "cleanup")]
    planning = [i for i, s in left if s["stage"] in ("breakdown", "review", "revise")]
    resumed = resumed_at(ctx.root)
    if owner and not (busy or planning):
        nxt = "answer what waits on you, above, here in this session; the work carries on once you do."
    elif halted:
        nxt = "nothing for you: the orchestrator is finding out why it stopped."
    elif not left:
        nxt = "start a new session and type `/bt-think` for new work."
    elif busy or planning:
        nxt = ("nothing for you yet: the work carries on, and what waits on you, above, is asked when it stops." if owner
               else "nothing for you yet: the work carries on and stops when it needs you.")
    elif shipped:
        nxt = f"carry on here with {spec(left[0][0])}, or start a new session and type `/bt-resume`."
    elif resumed and since and resumed >= since:
        nxt = f"nothing for you: this session builds {spec(left[0][0])} now."
    else:
        nxt = f"start a new session and type `/bt-resume`; it builds {spec(left[0][0])}."
    lines = [f"Done: {'; '.join(done) or 'nothing yet in this session'}.",
             f"Left: {'; '.join(spec(i, STAGE_WORDS[s['stage']]) for i, s in left) or 'nothing'}.",
             f"Waiting on you: {'; '.join(f'{k}. {o}' for k, o in enumerate(owner, 1)) or 'nothing'}."]
    lines += [f"Stopped: relay {who} halted: {why}." for who, why in halted]
    began = started_ts(ctx.root, session_identity(ctx, "orchestrator"))
    if began is not None:
        clock = lambda ts: time.strftime("%a %d %b %H:%M %Z", time.localtime(ts))
        mins = max(0, int((time.time() - began) // 60))
        ran = f"{mins // 60} h {mins % 60} min" if mins >= 60 else f"{mins} min"
        landed = [calendar.timegm(time.strptime(c["createdAt"], "%Y-%m-%dT%H:%M:%SZ")) for i in issues + closed
                  for kw in (KW_LANDED, KW_SHIPPED) for c in keyword_comments(i["comments"], kw)]
        lines.append(f"Clock: this session started {clock(began)} and has run {ran}"
                     + (f"; the last piece landed {clock(max(landed))}." if landed else "."))
    return "\n".join(lines + [f"Next: {nxt}"])

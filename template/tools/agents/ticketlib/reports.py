from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sys
import time
from pathlib import Path

import mirror

from .model import (
    ContractError, KW_BATCH_END, KW_CLAIMED, KW_DECIDED, KW_HANDOFF, KW_LANDED, OWNER_STATES, is_held,
    active_batch, active_claim, blocked_by_line, door_field, first_line, handoff_fields,
    hours_since, identity_of, keyword_comments, label_names, now, parent_of, parse_duration,
    parse_signature, status_of, strip_comments, ticket_type, to_time,
)
from .approval import owner_gate
from .claims import batch_active, cmd_release
from .nextjob import card, comments_truncated, idle_note, inflight_line, latest_update, next_job, numbered
from .session import fresh_session_offer, loop_does, running_loop, session_identity, session_start, stamp_session


HEARTBEAT_EVERY = 300       # the longest the orchestrator's heartbeat goes unrefreshed while `next --wait` runs (seconds)


def heartbeat_file(root: Path) -> Path:
    return Path(root) / ".work" / "watch" / "heartbeat"


def beat(root: Path):
    """Stamp .work/watch/heartbeat with the time: how watch.py knows the orchestrator's session is alive.
    A local file write, never a GitHub call, and never a reason for `next` to fail."""
    path = heartbeat_file(root)
    tmp = path.with_name(f"heartbeat.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(f"{time.time():.3f}\n")
        os.replace(tmp, path)
    except OSError:
        pass


def read_beat(root: Path) -> float | None:
    """The heartbeat's time (seconds since the epoch), or None when there is none."""
    try:
        return float(heartbeat_file(root).read_text().strip())
    except (OSError, ValueError):
        return None


def nap(root: Path, role: str, seconds: float):
    """Sleep `seconds`; the orchestrator's heartbeat is stamped after each slice of at most HEARTBEAT_EVERY."""
    while seconds > 0:
        step = min(seconds, HEARTBEAT_EVERY) if role == "orchestrator" else seconds
        time.sleep(step)
        seconds -= step
        if role == "orchestrator":
            beat(root)


def cmd_inflight(ctx, a):
    """Print what is in flight in one line. Exit 0 when something is, 1 when nothing is, 2 on error. Read-only."""
    line, anything = inflight_line(ctx)
    print(line)
    return 0 if anything else 1


LOOP_LINE = ("A routine job: don't do it by hand, start `python3 tools/agents/relay.py loop` in the background. "
             "It does this job and each routine one after it, and stops on the first that needs you.")


def stale_settings(ctx) -> str:
    """A warning when origin/main holds a change to docs/agents/ this checkout's main lacks: `next` reads its settings
    from the working tree. Local refs only, so it costs no network call."""
    code, out, _ = ctx.r.run_result(["git", "diff", "--name-only", f"{ctx.main}...origin/{ctx.main}", "--", "docs/agents"])
    if code or not out.strip():
        return ""
    return (f"warning: origin/{ctx.main} changed docs/agents/ and this checkout's {ctx.main} is behind it, so these settings "
            f"may be out of date. From a clean checkout on {ctx.main}: `git merge --ff-only origin/{ctx.main}`.")


def cmd_next(ctx, a):
    """Print the job that is this role's turn; print nothing if none. Read-only, apart from the session
    marker and, on the first call of a session, what `session_start` runs (setup's check, the watcher).
    With --wait, poll until one appears or the time is up. A poll is one cheap
    call; the full check runs again only when something in the repo changed."""
    deadline = now() + dt.timedelta(seconds=parse_duration(a.wait, "--wait")) if a.wait else None
    seen, checked, info = None, False, {}
    if a.role == "orchestrator" and (stale := stale_settings(ctx)):
        print(stale, file=sys.stderr)
    if a.role != "owner":                   # the first call of a session: check setup, start the watcher, brief the agent
        for line in session_start(ctx, a.role, a.fresh):
            print(line, file=sys.stderr)
    if a.role == "orchestrator" and (loop := running_loop(ctx)):
        print(f"The routine loop ({loop}) is running: wait for it to stop, then do the job it printed.", file=sys.stderr)
        return 0
    while True:
        if a.role == "orchestrator":
            beat(ctx.root)                  # every run and every --wait poll: watch.py reads it
        stamp = latest_update(ctx) if deadline else None
        if not checked or stamp is None or (stamp != mirror.UNCHANGED and stamp != seen):
            info = {}
            job = next_job(ctx, a.role, info)
            seen, checked = stamp, True
            if job:
                print(job)
                if a.role == "orchestrator" and loop_does(ctx, job):
                    print(LOOP_LINE)
                if a.role == "orchestrator" and (offer := fresh_session_offer(ctx)):
                    print(offer)
                return 0
        note = lambda: idle_note(info) if a.role == "orchestrator" else ""
        if deadline is None:
            print(f"Nothing for the {a.role} right now.{note()}", file=sys.stderr)
            return 0
        if now() >= deadline:
            print(f"Nothing for the {a.role} after {a.wait}.{note()}", file=sys.stderr)
            return 0
        if a.role == "orchestrator" and not info["flight"]:
            print(f"Nothing for the orchestrator.{note()}", file=sys.stderr)
            return 0
        nap(ctx.root, a.role, max(1.0, a.every))
        if a.role != "owner":
            stamp_session(ctx.root, session_identity(ctx, a.role))


def cmd_card(ctx, a):
    """Print the status card (see nextjob.card). Read-only."""
    print(card(ctx))
    return 0


def cmd_status(ctx, a):
    issues = ctx.mirror_or_gh(lambda m: m.issues("open", limit=300),
                              ["gh", "issue", "list", "--state", "open", "--limit", "300",
                               "--json", "number,title,body,labels,comments,updatedAt"])
    holding = {i["number"] for i in issues if "landed-on-integration" not in label_names(i["labels"])}
    groups: dict[str, list] = {}
    for i in issues:
        names = label_names(i["labels"])
        key = "spec" if "spec" in names else (status_of(names, ctx.labels) or
                                              ["held" if is_held(names, i["comments"]) else "needs-triage" if "needs-triage" in names else "no status"])[0]
        groups.setdefault(key, []).append(i)
    order = ["needs-info", "ready-for-human", "in-progress", "needs-review",
             "ready-for-agent", "landed-on-integration", "held", "needs-triage", "no status", "spec"]
    for key in order + [k for k in groups if k not in order]:
        if key not in groups:
            continue
        print(f"{key} ({len(groups[key])})")
        for i in sorted(groups[key], key=lambda i: i["updatedAt"]):
            extra = ""
            if key == "in-progress":
                c = active_claim(i["comments"])
                extra = f" · claimed by {parse_signature(c['body'])}" if c else " · no signed claim"
            if key in ("needs-info", "ready-for-human"):
                extra = f" · last update {hours_since(i['updatedAt']):.0f} h ago"
            waiting = [b for b in blocked_by_line(i.get("body", "")) if b in holding]
            if waiting:
                extra += " (blocked by " + ", ".join(f"#{b}" for b in waiting) + ")"
            print(f"  #{i['number']} {i['title']}{extra}")
    return 0


def full_listed_issues(ctx, rows: list[dict], copy: bool) -> list[dict]:
    """On the gh-list fallback, re-read only rows whose comments may be cut off.
    The copy holds every comment, so it never needs this safety net."""
    if copy:
        return rows
    out = []
    for row in rows:
        if comments_truncated(row):
            try:
                row = ctx.issue(row["number"])
            except (ContractError, KeyError):    # a stale list row must not break a report
                pass
        out.append(row)
    return out


def report_last(ctx, spec: int | None) -> str:
    """Time of the orchestrator's last Report note, on the spec or anywhere."""
    copy = ctx.using_copy()
    rows = ctx.mirror_or_gh(lambda m: m.issues("all", limit=300),
                            ["gh", "issue", "list", "--state", "all", "--limit", "300",
                             "--json", "number,comments"])
    rows = full_listed_issues(ctx, rows, copy)
    times = []
    for row in rows:
        n = row.get("number")
        if not isinstance(n, int) or spec and n != spec:
            continue
        times += [c["createdAt"] for c in keyword_comments(row.get("comments"), "Report", by=ctx.orch)]
    return max(times, default="")


def verify_receipt_line(body: str) -> str:
    """The verify line a Landed or Completed note carries, if any."""
    m = re.search(r"(Verify: pass[^\n]*|verify passed with[^\n]*)", body or "")
    return m.group(1).strip() if m else ""


def report_merged(ctx, since: str, spec: int | None, repo: str):
    """Merged PRs since the last Report, with each verify receipt from its ticket."""
    print("## Merged since the last Report")
    copy = ctx.using_copy()
    prs = ctx.mirror_or_gh(lambda m: m.prs("merged", limit=300),
                           ["gh", "pr", "list", "--state", "merged", "--limit", "300", "--json",
                            "number,title,body,comments,headRefName,mergedAt"])
    issues = full_listed_issues(ctx, ctx.mirror_or_gh(
        lambda m: m.issues("all", limit=300),
        ["gh", "issue", "list", "--state", "all", "--limit", "300", "--json", "number,comments"]), copy)
    receipts = {}
    for i in issues:
        for kw in (KW_LANDED, "Completed"):
            for c in keyword_comments(i["comments"], kw):
                m = re.search(r"PR #(\d+) merged", c["body"])
                line = verify_receipt_line(c["body"])
                if m and line:
                    receipts[int(m.group(1))] = line
    for p in sorted(prs, key=lambda p: p.get("mergedAt") or ""):
        if (p.get("mergedAt") or "") <= since or spec and not re.search(
                rf"^\s*Part of\s+#{spec}\b", strip_comments(p.get("body") or ""), re.M | re.I):
            continue
        print(f"- PR #{p['number']} {p['title']} — {repo}/pull/{p['number']}")
        line = verify_receipt_line(" ".join(c["body"] for c in p.get("comments") or [])) \
            or receipts.get(p["number"], "")
        if line:
            print(f"  {line}")


def report_open(ctx, spec: int | None) -> list[dict]:
    """Open work grouped by status; the same list feeds 'waiting on you'."""
    copy = ctx.using_copy()
    issues = ctx.mirror_or_gh(lambda m: m.issues("open", limit=300),
                              ["gh", "issue", "list", "--state", "open", "--limit", "300", "--json",
                               "number,title,body,labels,comments,state,createdAt"])
    issues = full_listed_issues(ctx, issues, copy)
    if spec:
        issues = [i for i in issues if i["number"] == spec or parent_of(i["body"]) == spec]
    print("\n## Open work")
    groups: dict[str, list[str]] = {}
    for i in issues:
        names = label_names(i["labels"])
        key = "spec" if "spec" in names else (status_of(names, ctx.labels) or ["no status"])[0]
        groups.setdefault(key, []).append(numbered(i))
    for key in sorted(groups):
        print(f"{key} ({len(groups[key])}): {'; '.join(groups[key])}")
    return issues


def report_waiting(ctx, issues: list[dict]):
    """One-way decisions, owner-review PRs and stuck tickets: only the owner moves them."""
    print("\n## Waiting on you")
    waiting = []
    for i in issues:
        statuses = status_of(i["labels"], ctx.labels)
        if ticket_type(i["body"]) == "decision" and door_field(i["body"]) == "one-way":
            waiting.append(f"{numbered(i)} (one-way decision)")
        elif any(s in OWNER_STATES for s in statuses):
            waiting.append(f"{numbered(i)} (stuck, {statuses[0]})")
        for c in keyword_comments(i.get("comments"), KW_HANDOFF):
            m = re.search(r"^No red proof:\s*(.+)$", c["body"], re.M | re.I)
            if m:
                waiting.append(f"{numbered(i)} (handed off without red proof): {m.group(1).strip()}")
    prs = ctx.mirror_or_gh(lambda m: m.prs("open", limit=300),
                           ["gh", "pr", "list", "--state", "open", "--limit", "300", "--json",
                            "number,title,body,comments,headRefName,headRefOid,baseRefName,state"])
    for p in prs:
        try:
            matched, manifests, approved = owner_gate(ctx, p)
        except ContractError:                   # an unreadable gate is reported, not silently passed
            matched, manifests, approved = [], [], False
        if (matched or manifests) and not approved:
            waiting.append(f"{numbered(p, 'PR ')} waits on approval: {', '.join(matched + manifests)}")
    print("\n".join(f"- {w}" for w in waiting) or "- none")


def report_decided(ctx, since: str, spec: int | None, repo: str):
    """Two-way decisions the orchestrator made since the last Report."""
    print("\n## Decided without you")
    copy = ctx.using_copy()
    listed = full_listed_issues(ctx, ctx.mirror_or_gh(
        lambda m: m.issues("all", limit=300),
        ["gh", "issue", "list", "--state", "all", "--limit", "300", "--json",
         "number,body,comments"]), copy)
    rows = []
    for i in listed:
        if spec and parent_of(i["body"]) != spec or door_field(i["body"]) != "two-way":
            continue
        for c in keyword_comments(i["comments"], KW_DECIDED, by=ctx.orch):
            if c["createdAt"] <= since:
                continue
            choice = next((l.strip() for l in c["body"].splitlines()
                           if re.match(r"^\s*Choice:\s*\S", l, re.I)), first_line(c["body"]))
            rows.append((c["createdAt"], f"- {choice} — {repo}/issues/{i['number']}"))
    for _, line in sorted(rows):
        print(line)
    if not rows:
        print("- none")


def report_handoff_decisions(ctx, since: str, spec: int | None, repo: str):
    """The calls implementers made within their authority (a handoff's Decisions entry), for the owner."""
    print("\n## Implementer decisions")
    listed = full_listed_issues(ctx, ctx.mirror_or_gh(
        lambda m: m.issues("all", limit=300),
        ["gh", "issue", "list", "--state", "all", "--limit", "300", "--json", "number,body,comments"]), ctx.using_copy())
    rows = []
    for i in listed:
        if spec and parent_of(i["body"]) != spec:
            continue
        for c in keyword_comments(i["comments"], KW_HANDOFF):
            text = handoff_fields(c["body"]).get("Decisions", "")
            if c["createdAt"] > since and text and text.lower().rstrip(".") != "none":
                rows.append((c["createdAt"], f"- #{i['number']}: {text} — {repo}/issues/{i['number']}"))
    for _, line in sorted(rows):
        print(line)
    if not rows:
        print("- none")


def cmd_report(ctx, a):
    """The factual part of a report from GitHub; the agent adds only the narrative."""
    ctx.need_role("orchestrator", "report")
    spec, since, repo = a.spec, report_last(ctx, a.spec), ctx.repo()
    report_merged(ctx, since, spec, repo)
    report_waiting(ctx, report_open(ctx, spec))
    report_decided(ctx, since, spec, repo)
    report_handoff_decisions(ctx, since, spec, repo)
    return 0


RELAY_NOTES = ("Relay session ended without progress", "Relay halted")   # relay.py's signed Notes


def is_relay_note(c: dict) -> bool:
    """A signed Note whose text starts with one of RELAY_NOTES: the relay ended its work here."""
    if first_line(c.get("body", "")) != "Note" or not parse_signature(c.get("body")):
        return False
    lines = [l.strip() for l in c["body"].splitlines() if l.strip()]
    return len(lines) > 1 and lines[1].startswith(RELAY_NOTES)


def stale_reason(issue: dict, claim: dict, others: list[dict], last_commit: dt.datetime | None,
                 orchestrator: str | None) -> str | None:
    """Why `claim` on an in-progress ticket is stale, or None. Activity, never elapsed time:
    (a) its batch ended and the ticket is still in progress with no handoff;
    (b) the relay that held it halted, or its session ended without progress (a signed relay
        Note after the claim), and nothing by the claimant or on the branch since;
    (c) the claimant moved on (a done or stuck handoff, or a claim, on another ticket) and has
        made no signed comment or commit here since. Not applied inside an active batch."""
    comments, at = issue["comments"], claim["createdAt"]
    who = identity_of(parse_signature(claim["body"]))
    batch_active = bool(active_batch(comments, orchestrator))
    if not batch_active and any(e["createdAt"] > at for e in keyword_comments(comments, KW_BATCH_END, by=orchestrator)):
        return "(a) its batch ended and it is still in progress with no handoff"
    mine = [c["createdAt"] for c in comments if parse_signature(c.get("body"))
            and identity_of(parse_signature(c["body"])) == who and c["createdAt"] > at]
    halts = [c for c in comments if is_relay_note(c) and c["createdAt"] > at]
    if halts:
        halted = to_time(halts[-1]["createdAt"])
        if not any(to_time(t) > halted for t in mine) and not (last_commit and last_commit > halted):
            return "(b) the relay that held it halted or ended its session without progress"
    if batch_active:
        return None
    moved = []
    for j in others:
        if j["number"] == issue["number"]:
            continue
        for c in keyword_comments(j["comments"], KW_CLAIMED) + keyword_comments(j["comments"], KW_HANDOFF):
            if identity_of(parse_signature(c["body"])) != who or c["createdAt"] <= at:
                continue
            if first_line(c["body"]) == KW_HANDOFF and (handoff_fields(c["body"]).get("Status") or "").lower() not in ("done", "stuck"):
                continue
            moved.append(to_time(c["createdAt"]))
    if moved:
        since = min(moved)
        if not any(to_time(t) > since for t in mine) and not (last_commit and last_commit > since):
            return "(c) the claimant moved on to other work and has been silent here since"
    return None


def cmd_stale(ctx, a):
    # No label filter: rule (c) reads claims and handoffs on other tickets too.
    listed = ctx.mirror_or_gh(lambda m: m.issues("open", limit=300),
                              ["gh", "issue", "list", "--state", "open", "--limit", "300",
                               "--json", "number,title,labels,comments,state"])
    # A done handoff may sit on a ticket that has since closed; rule (c) still
    # needs to see it, so read the most recently updated closed tickets as well.
    closed = ctx.mirror_or_gh(lambda m: m.issues("closed", order="updated", limit=100),
                              ["gh", "issue", "list", "--state", "closed", "--limit", "100",
                               "--json", "number,comments", "--search", "sort:updated-desc"])
    issues = listed
    others = issues + closed
    heads = [l.split("\t")[-1].removeprefix("refs/heads/") for l in
             ctx.r.run(["git", "ls-remote", "--heads", "origin"], check=False).splitlines() if "\t" in l]
    stale = []
    for i in issues:
        if i.get("state", "OPEN") != "OPEN" or "in-progress" not in label_names(i["labels"]):
            continue
        claim = active_claim(i["comments"])
        if not claim:
            print(f"#{i['number']} {i['title']} · in-progress with no active claim (skipped; audit flags it)")
            continue
        times = []
        for branch in [h for h in heads if h.startswith(f"ticket/{i['number']}-")]:
            ctx.r.run(["git", "fetch", "--quiet", "origin", branch], check=False)
            ct = ctx.r.run(["git", "log", "-1", "--format=%cI", "FETCH_HEAD"], check=False).strip()
            if ct:
                times.append(to_time(ct))
        why = stale_reason(i, claim, others, max(times, default=None), ctx.orch)
        if why:
            stale.append((i, why))
    for i, why in stale:
        print(f"#{i['number']} {i['title']} · stale {why}")
        if a.release:
            try:
                cmd_release(ctx, argparse.Namespace(number=i["number"], reason=f"Stale claim: {why}."))
            except ContractError as e:
                print(f"  not released: {e}")
    if not stale:
        print("No stale claims.")
    return 0

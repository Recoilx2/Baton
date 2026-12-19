from __future__ import annotations

import argparse
import contextlib
import io

from .model import (
    ContractError, KW_HOUSEKEEPING, is_held, is_wayfinder, label_names, lint_ticket, status_of, ticket_type,
)
from .decisions import cmd_close, spec_state, unblock_dependants
from .merge import delete_remote_head
from .nextjob import housekeeping_target, load_issues, load_prs, next_job, with_shipped
from .planning import planning_pending
from .audit import cmd_audit
from .reports import cmd_stale
from .tickets import check_problems, cmd_sync, promote_issue
from .tidy import cmd_tidy


def step(ctx, lines: list[str], title: str, fn):
    """Run one housekeeping step; a failure is recorded and the others still run."""
    print(f"## {title}")
    try:
        got = fn()
    except (ContractError, OSError, ValueError) as e:
        got = [f"FAILED: {' '.join(str(e).split())[-300:]}"]
    for line in got or []:
        print(f"  {line}")
    lines.append(f"{title}: " + ("; ".join(got) if got else "nothing to do"))


def quiet(fn, *args) -> list[str]:
    """Run a command that prints; return its output lines (the steps below report them in the note)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        fn(*args)
    return [l.strip() for l in out.getvalue().splitlines() if l.strip()]


def promote_step(ctx, issues, prs) -> list[str]:
    """Tickets that pass their template but have no status (filed by agents or a retro). A spec's own tickets
    start with `batch start`, after the breakdown review, so they are left alone."""
    out = []
    for i in issues:
        names = label_names(i["labels"])
        if status_of(names, ctx.labels) or "spec" in names or "baton" in names or is_wayfinder(names) or is_held(names, i["comments"]) \
                or "needs-triage" in names or not ticket_type(i["body"]) \
                or lint_ticket(i["body"], ctx.project.get("ticket_limits")) or planning_pending(ctx, i, issues, prs):
            continue
        problems = check_problems(ctx, i)
        if problems:
            out.append(f"#{i['number']} not promoted: {problems[0]}")
            continue
        try:
            promote_issue(ctx, i)
            out.append(f"promoted #{i['number']}")
        except ContractError as e:
            out.append(f"#{i['number']} not promoted: {' '.join(str(e).split())[:160]}")
    return out


def triage_step(ctx, issues) -> list[str]:
    return [f"#{i['number']} {i['title']}: run bt-triage" for i in issues
            if "needs-triage" in label_names(i["labels"]) and not is_held(label_names(i["labels"]), i["comments"])]


def landed_edges_step(ctx, issues) -> list[str]:
    """A landed ticket stays open, so the blocking edges it holds onto other tickets are removed."""
    landed = [i for i in issues if "landed-on-integration" in label_names(i["labels"])]
    for i in landed:
        unblock_dependants(ctx, i["number"])
    return [f"cleared the blocking edges held by landed " + ", ".join(f"#{i['number']}" for i in landed)] if landed else []


def unlanded_findings(ctx, b: str) -> list[str]:
    """The `docs/research/` files a research branch adds or changes that origin/<main> doesn't have."""
    main = f"origin/{ctx.main}"
    ctx.r.run(["git", "fetch", "--quiet", "origin", ctx.main, b], check=False)
    files = ctx.r.run(["git", "diff", "--name-only", "--diff-filter=AM", f"{main}...origin/{b}", "--", "docs/research/"])
    return [f for f in files.splitlines() if f and not ctx.r.ok(["git", "cat-file", "-e", f"{main}:{f}"])]


def side_branches_step(ctx) -> list[str]:
    """`prototype/*` and `research/*` branches are never merged; they go when the ticket that names them has closed
    (a research branch only once its findings are on main)."""
    out = ctx.r.run(["git", "ls-remote", "--heads", "origin", "prototype/*", "research/*"], check=False)
    names = [l.split("\trefs/heads/", 1)[1] for l in out.splitlines() if "\trefs/heads/" in l]
    if not names:
        return []
    rows = ctx.mirror_or_gh(lambda m: m.issues("all", limit=300),
                            ["gh", "issue", "list", "--state", "all", "--limit", "300", "--json", "number,body,comments,state"])
    res = []
    for b in sorted(names):
        mentions = [i for i in rows if b in (i.get("body") or "") or any(b in (c.get("body") or "") for c in i.get("comments") or [])]
        if not mentions:
            res.append(f"{b}: no ticket names it; left alone")
        elif all(str(i.get("state", "")).upper() == "CLOSED" for i in mentions):
            if b.startswith("research/") and unlanded_findings(ctx, b):
                res.append(f"{b}: findings not on {ctx.main}; left alone")
            elif ctx.r.dry_run:
                res.append(f"would delete {b} (its ticket closed)")
            else:
                delete_remote_head(ctx, b)
                res.append(f"deleted {b} (its ticket closed)")
    return res


def shipped_specs_step(ctx, issues) -> list[str]:
    """A spec whose ship PR merged but that is still open: close it when nothing under it is open, else say what is."""
    res = []
    for spec in (i for i in issues if "spec" in label_names(i["labels"])):
        if ctx.project.get("small_fixes_spec") == spec["number"]:
            continue
        ship, still_open = spec_state(ctx, spec)
        if not ship:
            continue
        if still_open:
            res.append(f"spec #{spec['number']} shipped (PR #{ship['number']}) but " + ", ".join(f"#{n}" for n in still_open) + " are still open under it")
        elif ctx.r.dry_run:
            res.append(f"would close spec #{spec['number']} (shipped in PR #{ship['number']})")
        else:
            cmd_close(ctx, argparse.Namespace(number=spec["number"], reason="completed", commit=None, answer=None,
                                              findings=None, note=None, owner=None, skip_note=False, ship_pr=ship))
            res.append(f"closed spec #{spec['number']} (shipped in PR #{ship['number']})")
    return res


def audit_step(ctx) -> list[str]:
    out = quiet(cmd_audit, ctx, argparse.Namespace(limit=200, timeline=False))
    return [l for l in out if not l.startswith("- [") and not l.startswith("(")][:12]


def cmd_housekeep(ctx, a):
    """Everything the orchestrator tidies between jobs, in one command, ending with the `Housekeeping` note
    that clears `next`'s "Housekeeping due"."""
    ctx.need_role("orchestrator", "run housekeeping")
    lines: list[str] = []
    step(ctx, lines, "tracker copy", lambda: quiet(cmd_sync, ctx, argparse.Namespace(status=False, rebuild=True)))
    ctx.refresh_tracker()
    step(ctx, lines, "stale claims", lambda: quiet(cmd_stale, ctx, argparse.Namespace(release=True)))
    issues, _ = load_issues(ctx)
    prs = load_prs(ctx)
    step(ctx, lines, "promote", lambda: promote_step(ctx, issues, prs))
    step(ctx, lines, "triage", lambda: triage_step(ctx, issues))
    step(ctx, lines, "blocker edges on landed tickets", lambda: landed_edges_step(ctx, issues))
    step(ctx, lines, "tidy", lambda: quiet(cmd_tidy, ctx, argparse.Namespace(tidy_dry=False)))
    step(ctx, lines, "prototype and research branches", lambda: side_branches_step(ctx))
    step(ctx, lines, "shipped specs left open", lambda: shipped_specs_step(ctx, issues))
    step(ctx, lines, "audit", lambda: audit_step(ctx))
    waiting = next_job(ctx, "owner")
    lines.append("waiting on the owner: " + (waiting.replace("\n", "; ") if waiting else "nothing"))
    print(f"## waiting on the owner\n  {waiting or 'nothing'}")
    target = housekeeping_target(ctx, with_shipped(ctx, issues))     # the spec `next` named, even one just closed by the ship
    if not target:
        print("No open spec to record the Housekeeping note on; nothing else to do.")
        return 0
    ctx.comment("issue", target["number"], KW_HOUSEKEEPING, "\n".join(f"- {l}" for l in lines))
    print(f"Housekeeping recorded on spec #{target['number']}.")
    return 0

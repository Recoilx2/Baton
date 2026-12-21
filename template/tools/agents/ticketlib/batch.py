from __future__ import annotations

import argparse
import json
import re
import sys

from .model import (
    ContractError, KW_BATCH, KW_BATCH_END, KW_INTEGRATION, active_batch, active_claim,
    batch_branch_has_commits, batch_pr_heads, ended_batch_targets, integration_branch, label_names,
    SIG_LINE, dependency_entries, lint_ticket, now, parent_of, slug, touch_clashes,
)
from .github import file_ticket, report
from .claims import batch_active, batch_frontier
from .nextjob import load_prs
from .planning import breakdown_problems, require_breakdown_approved, require_spec_approved
from .tickets import check_problems, promote_issue


def make_integration(ctx, n: int, spec: dict) -> str:
    """Create spec #n's integration branch from main and record it on the spec."""
    branch = f"spec/{n}-{slug(spec['title'])}"
    ctx.create_branch(branch, ctx.main)
    ctx.comment("issue", n, KW_INTEGRATION, f"Branch: {branch}\nTickets in this spec are cut from it.")
    return branch


def cmd_integration(ctx, a):
    """Create the spec's integration branch from main and record it on the spec. Needs the owner's approval of the spec."""
    ctx.need_role("orchestrator", "create an integration branch")
    spec = ctx.issue(a.spec)
    if "spec" not in label_names(spec["labels"]):
        raise ContractError(f"#{a.spec} isn't a spec")
    existing = integration_branch(spec["comments"])
    if existing:
        raise ContractError(f"#{a.spec} already has integration branch {existing}")
    require_spec_approved(ctx, spec, "its integration branch")
    print(make_integration(ctx, a.spec, spec))
    return 0


SMALL_FIXES_SPEC = """Type: spec
Part of: none
Blocked by: none

## Problem Statement
Small fixes (`ticket.py quick`) need somewhere to land other than `main` one at a time.

## Solution
This standing spec's integration branch collects them. They ship to `main` together, with one owner go-ahead, through the normal ship flow.

## User Stories
1. As the owner, I approve small fixes together, not one merge each.

## Implementation Decisions
`small_fixes_spec` in `docs/agents/project.json` names this spec; `quick` files under it by default.

## Testing Decisions
Each ticket's own Verify command.

## Children
Pending to-tickets.

## Acceptance criteria
- [ ] `ticket.py status` shows no unshipped small fixes after a ship

## Out of scope
Anything that needs its own spec.
"""


def cmd_small_fixes(ctx, a):
    """Set up the standing "Small fixes" spec and its integration branch; record it in project.json."""
    ctx.need_role("orchestrator", "set up the Small fixes spec")
    existing = ctx.project.get("small_fixes_spec")
    if isinstance(existing, int):
        branch = integration_branch(ctx.issue(existing)["comments"])
        if branch and ctx.branch_exists(branch):
            print(f"The Small fixes spec is #{existing} ({branch}); nothing to do.")
            return 0
        if branch:                                       # recorded, but the branch itself is gone: make it again
            ctx.create_branch(branch, ctx.main)
            print(f"Recreated {branch} for the Small fixes spec #{existing}.")
            return 0
        print(make_integration(ctx, existing, ctx.issue(existing)))
        return 0
    url = file_ticket(ctx, "Small fixes", SMALL_FIXES_SPEC)
    if not url:
        return 0                                        # dry run
    n = int(url.rstrip("/").split("/")[-1])
    pj = ctx.root / "docs/agents/project.json"
    cfg = json.loads(pj.read_text()) if pj.exists() else {}
    cfg["small_fixes_spec"] = n               # recorded the moment the issue exists, so a failed branch step never files a second spec
    pj.write_text(json.dumps(cfg, indent=2) + "\n")
    print(make_integration(ctx, n, ctx.issue(n)))
    print(f"Recorded small_fixes_spec = {n} in docs/agents/project.json; commit it with the setup files.")
    return 0


def standing_branch(ctx) -> str | None:
    """The Small fixes spec's integration branch: it outlives each ship, so merge keeps it."""
    n = ctx.project.get("small_fixes_spec")
    return integration_branch(ctx.issue(n)["comments"]) if isinstance(n, int) else None


def cmd_batch_next(ctx, a):
    """Frontier tickets of a batch and how many implementer slots are free. Read-only."""
    spec = a.spec or a.spec_pos
    if spec is None:
        raise ContractError("batch next needs a spec number: `ticket.py batch next <spec>`")
    issues = ctx.mirror_or_gh(lambda m: m.issues("open", limit=300),
                              ["gh", "issue", "list", "--state", "open", "--limit", "300",
                               "--json", "number,title,body,labels,comments,state"])
    members = [i for i in issues if parent_of(i["body"]) == spec and active_batch(i["comments"], ctx.orch)]
    if not members:
        raise ContractError(f"#{spec} has no active batch")
    target = active_batch(members[0]["comments"], ctx.orch)
    mine = [i for i in members if active_batch(i["comments"], ctx.orch) == target and ctx.status(i) == "ready-for-agent"]
    for i in sorted(batch_frontier(ctx, mine), key=lambda i: i["number"]):
        print(f"#{i['number']} {i['title']}")
    cap = int(ctx.project.get("max_parallel_implementers", 3))
    print(f"free slots: {cap - batch_active(ctx, target, issues)}")
    return 0


def landed_dependencies(ctx, target: str) -> str:
    """The `## Dependencies` lines of the ticket PRs merged into the batch branch. The batch PR's diff holds the same
    manifest change, and merge refuses a manifest change whose PR body lists none."""
    rows = ctx.mirror_or_gh(lambda m: m.prs("merged", limit=300),
                            ["gh", "pr", "list", "--state", "merged", "--limit", "300", "--json", "baseRefName,body"])
    lines = [l for p in rows if p.get("baseRefName") == target for l in dependency_entries(p.get("body"))]
    return "\n".join(dict.fromkeys(lines))


def dependencies_section(deps: str) -> str:
    return f"## Dependencies\n{deps}\n\n" if deps else ""


def refresh_dependencies(ctx, target: str):
    """The open PR from `target` (a batch PR, or the ship PR from the spec's branch) gets the `## Dependencies` lines of the
    ticket PRs merged into `target` that its section lacks: a late fix that adds a dependency must not leave the body short
    of its own diff, and a line written by hand stays. Edits only on a change."""
    prs = ctx.r.json(["gh", "pr", "list", "--state", "open", "--limit", "300", "--json", "number,headRefName,body"]) or []
    pr = next((p for p in prs if p["headRefName"] == target), None)
    have = dependency_entries(pr["body"]) if pr else []
    missing = [l for l in landed_dependencies(ctx, target).splitlines() if l not in have]
    if pr is None or not missing:
        return
    rest = re.sub(r"^## Dependencies[ \t]*$.*?(?=^## |^\s*\u2014|\Z)", "", pr["body"] or "", flags=re.M | re.S)
    sig = [m.start() for m in SIG_LINE.finditer(rest)]      # an unsigned body gets the section at its end
    at = sig[-1] if sig else len(rest)
    body = (f"{rest[:at].rstrip()}\n\n" + dependencies_section("\n".join(have + missing)) + rest[at:].strip()).rstrip()
    ctx.r.run(["gh", "pr", "edit", str(pr["number"]), "--body-file", "-"], write=True, input=body)
    print(f"Updated the Dependencies of PR #{pr['number']}.")


def cmd_batch(ctx, a):
    if a.action == "next":
        return cmd_batch_next(ctx, a)
    if not a.tickets or a.spec is None:
        raise ContractError("batch start/end needs --tickets <list> and --spec <spec>")
    ctx.need_role("orchestrator", "start or end a batch")
    nums = [int(x) for x in a.tickets.split(",") if x.strip()]
    spec = ctx.issue(a.spec)
    integ = integration_branch(spec["comments"])
    issues = [ctx.issue(n) for n in nums]
    if a.action == "start":
        if "spec" not in label_names(spec["labels"]):
            raise ContractError(f"#{a.spec} isn't a spec")
        require_spec_approved(ctx, spec, "the batch")
        require_breakdown_approved(ctx, spec, nums)
        for i in issues:
            problems = lint_ticket(i["body"], ctx.project.get("ticket_limits"))
            if problems:
                report(problems, f"#{i['number']}")
                raise ContractError(f"#{i['number']} isn't batch-ready")
            if parent_of(i["body"]) != a.spec:
                raise ContractError(f"#{i['number']} isn't part of spec #{a.spec}")
            if active_batch(i["comments"], ctx.orch):
                raise ContractError(f"#{i['number']} is already in batch {active_batch(i['comments'], ctx.orch)}")
            if ctx.status(i) not in ("", "ready-for-agent"):
                raise ContractError(f"#{i['number']} is '{ctx.status(i)}'; only a new or ready ticket starts in a batch")
        clashes = touch_clashes({i["number"]: i["body"] for i in issues})
        if clashes:
            a1, b1, shared = clashes[0]
            raise ContractError(f"#{a1} and #{b1} are both unblocked and both touch {', '.join(sorted(shared))}; "
                                f"add a blocking edge (`ticket.py block`) so one waits for the other")
        fresh = [i for i in issues if not ctx.status(i)]
        for i in fresh:                                 # every ticket must pass before anything is written
            problems = check_problems(ctx, i)
            if problems:
                report(problems, f"#{i['number']}")
                raise ContractError(f"#{i['number']} fails its check; fix it before the batch starts")
        if not batch_frontier(ctx, issues):
            waits = sorted({b for i in issues for b in ctx.open_blockers(i)})
            raise ContractError(f"Nothing in the batch can be claimed yet: every ticket waits on an open "
                                f"{', '.join(f'#{b}' for b in waits) or 'blocker'}")
        if not integ:
            integ = make_integration(ctx, a.spec, spec)
            print(f"Created {integ} for spec #{a.spec}.", file=sys.stderr)
        prs = load_prs(ctx)
        for i in fresh:
            promote_issue(ctx, i, [spec], prs)
        target = f"batch/{a.spec}-{now().strftime('%Y%m%d%H%M')}"
        ctx.create_branch(target, integ)
        listing = ", ".join(f"#{n}" for n in nums)
        for n in nums:
            ctx.comment("issue", n, KW_BATCH, f"Target: {target}\nTickets: {listing}")
        ctx.comment("issue", a.spec, "Report", f"Batch started on {target}: {listing}.")
        ctx.notify(f"{ctx.repo()} spec #{a.spec} ({spec.get('title', '')}) is split into {len(nums)} "
                   f"{'piece' if len(nums) == 1 else 'pieces'} ({listing}) and building on {target}; "
                   "nothing needs you until it is ready to ship")
        cap = ctx.project.get("max_parallel_implementers", 3)
        print(target)
        pieces = "; ".join(f"{' '.join(i['title'].split())[:60]} (#{i['number']})" for i in issues)
        print(f"Tell the owner: spec '{spec.get('title', '')}' splits into {len(nums)} "
              f"{'piece' if len(nums) == 1 else 'pieces'} by what they do: {pieces}. Building starts now; "
              "nothing needs them until it is ready.", file=sys.stderr)
        print(f"Run at most {cap} implementers at once (max_parallel_implementers).", file=sys.stderr)
        return 0
    if not integ:
        raise ContractError(f"Spec #{a.spec} has no integration branch; `ticket.py batch start` makes it")
    targets = {active_batch(i["comments"], ctx.orch) for i in issues} - {None}
    if not targets:
        # A rerun after Batch ended was posted but the PR couldn't be created.
        # Keep the target even when the PR now exists, so the notes still post.
        targets = {t for i in issues for t in ended_batch_targets(i["comments"], ctx.orch)}
    if len(targets) != 1:
        raise ContractError(f"Tickets aren't in one active batch: {targets or 'none'}")
    target = targets.pop()
    if (not a.probes or not re.search(r"\b(green|red)\b", a.probes, re.I)) and batch_branch_has_commits(ctx, target, integ):
        raise ContractError("batch end needs --probes '<command> green|red ...' for the batch PR")
    landed = [f"#{i['number']}" for i in issues if ctx.status(i) == "landed-on-integration"]
    stuck = [f"#{i['number']}" for i in issues if ctx.status(i) != "landed-on-integration"]
    count = f"{len(landed)}/{len(issues)}"
    probes = (a.probes or "").strip()
    deps = landed_dependencies(ctx, target)
    body = (f"Part of #{a.spec}\nProbes: {probes}\n\n## Summary\nBatch {target}: landed {count}: "
            f"{', '.join(landed) or 'none'}; not landed {', '.join(stuck) or 'none'}.\n\n## Evidence\n"
            f"Each ticket's PR carries its own Probes line; this PR's: {probes}.\n\n## Merge Danger\n"
            f"Two-way door: a merge commit into {integ}, revertible. Reaches every ticket listed above.\n\n"
            + dependencies_section(deps) + f"— {ctx.need_sig()}")
    if target in batch_pr_heads(ctx):
        print(f"Batch PR for {target} already exists; reusing it.")
        refresh_dependencies(ctx, target)
    elif not batch_branch_has_commits(ctx, target, integ):
        print("Nothing landed in the batch; no PR was opened.")
    else:
        out = ctx.r.run(["gh", "pr", "create", "--base", integ, "--head", target, "--title",
                         f"{target}: batch for #{a.spec}", "--body-file", "-"], write=True, input=body)
        print(out.strip() or "(dry run: batch PR not opened)")
    # Post only the notes this run still owes: a retry after a partial failure
    # must finish the job without adding a second note to every ticket.
    for i in issues:
        if target not in ended_batch_targets(i["comments"], ctx.orch):
            ctx.comment("issue", i["number"], KW_BATCH_END, (a.note or "Batch run finished.") + f" Landed {count}.")
    ctx.notify(f"{ctx.repo()} batch {target} ended: landed {', '.join(landed) or 'none'}; "
               f"not landed {', '.join(stuck) or 'none'}")
    return 0

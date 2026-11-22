from __future__ import annotations

import re
import shutil
from pathlib import Path

from .model import ContractError
from .verify import receipts_dir

KEEP_SESSION_LOGS = 20          # project.json keep_session_logs overrides


def _git(ctx, *args: str) -> tuple[int, str]:
    code, out, err = ctx.r.run_result(["git", *args])
    return code, (out if code == 0 else err or out)


def worktrees(ctx) -> list[dict]:
    """`git worktree list --porcelain` as dicts: path, head, branch (None when detached)."""
    code, out = _git(ctx, "worktree", "list", "--porcelain")
    if code:
        raise ContractError(f"git worktree list failed: {out.strip()}")
    found = []
    for block in out.strip().split("\n\n"):
        row = {"path": "", "head": "", "branch": None}
        for line in block.splitlines():
            key, _, val = line.partition(" ")
            if key == "worktree":
                row["path"] = val
            elif key == "HEAD":
                row["head"] = val
            elif key == "branch":
                row["branch"] = val.removeprefix("refs/heads/")
        if row["path"]:
            found.append(row)
    return found


def merged_pr_heads(ctx) -> dict[str, set[str]]:
    """Head branch -> the head commits of its merged PRs."""
    prs = ctx.mirror_or_gh(lambda m: m.prs("merged", limit=300),
                           ["gh", "pr", "list", "--state", "merged", "--limit", "300", "--json",
                            "headRefName,headRefOid"])
    heads: dict[str, set[str]] = {}
    for p in prs:
        heads.setdefault(p["headRefName"], set()).add(p.get("headRefOid") or "")
    return heads


def base_branches(ctx, branch: str) -> list[str]:
    """main, plus the branch a ticket branch was cut from when its ticket says so."""
    bases = [ctx.main]
    m = re.match(r"ticket/(\d+)-", branch)
    if m:
        try:
            base = ctx.spec_branch(ctx.issue(int(m.group(1))))
        except ContractError:
            return bases
        if base not in bases:
            bases.append(base)
    return bases


def has_own_work(ctx, branch: str) -> bool:
    """A branch whose reflog says more than 'created' has been committed to or moved. A branch
    cut and never touched sits inside main's history too, so ancestry alone proves nothing for it."""
    code, out = _git(ctx, "reflog", "show", "--format=%H", f"refs/heads/{branch}")
    return code == 0 and len(out.split()) > 1


def merged_reason(ctx, row: dict, pr_heads: dict[str, set[str]]) -> str | None:
    branch, tip = row["branch"], row["head"]
    if tip in pr_heads.get(branch, ()):
        return "its PR merged"
    if has_own_work(ctx, branch):
        for base in base_branches(ctx, branch):
            if _git(ctx, "merge-base", "--is-ancestor", tip, f"origin/{base}")[0] == 0:
                return f"merged into {base}"
    return None


def tidy_worktrees(ctx, dry: bool) -> tuple[list[str], list[str], list[str]]:
    """(removed, skipped, detail lines). Never --force, never the current worktree."""
    ctx.r.run(["git", "fetch", "--quiet", "origin"], check=False)
    rows = worktrees(ctx)
    code, top = _git(ctx, "rev-parse", "--show-toplevel")
    here = Path(top.strip()).resolve() if code == 0 and top.strip() else Path(ctx.root).resolve()
    pr_heads = merged_pr_heads(ctx)
    removed, skipped, lines = [], [], []

    def skip(row, why):
        skipped.append(row["path"])
        lines.append(f"  skipped {row['path']}: {why}")

    for row in rows[1:]:                                  # the first entry is the main checkout
        if Path(row["path"]).resolve() == here:
            skip(row, "the current worktree")
        elif not row["branch"]:
            skip(row, "detached HEAD, no branch to judge")
        elif row["branch"] == ctx.main:
            skip(row, f"it holds {ctx.main}")
        elif not (why := merged_reason(ctx, row, pr_heads)):
            continue                                       # unmerged work: left alone, not news
        else:
            code, out = _git(ctx, "-C", row["path"], "status", "--porcelain")
            if code or out.strip():
                skip(row, f"uncommitted changes, or unreadable ({row['branch']}, {why})")
            elif dry:
                removed.append(row["path"])
                lines.append(f"  would remove {row['path']} ({row['branch']}: {why})")
            else:
                code, out = _git(ctx, "worktree", "remove", row["path"])     # no --force
                if code:
                    skip(row, f"git refused: {out.strip()}")
                else:
                    removed.append(row["path"])
                    lines.append(f"  removed {row['path']} ({row['branch']}: {why})")
    if not dry:
        ctx.r.run(["git", "worktree", "prune"], write=True, check=False)
    return removed, skipped, lines


def tidy_ticket_dirs(ctx, dry: bool) -> tuple[list[str], list[str], list[str]]:
    base = ctx.root / ".work" / "tickets"
    removed, kept, lines = [], [], []
    for d in sorted(base.iterdir()) if base.is_dir() else []:
        if not (d.is_dir() and d.name.isdigit()):
            continue
        try:
            state = (ctx.issue(int(d.name)).get("state") or "").upper()
        except ContractError as e:
            kept.append(d.name)
            lines.append(f"  skipped {d}: can't read #{d.name} ({e})")
            continue
        if state != "CLOSED":
            kept.append(d.name)
            continue
        removed.append(d.name)
        lines.append(f"  {'would remove' if dry else 'removed'} {d}")
        if not dry:
            shutil.rmtree(d)
    return removed, kept, lines


def tidy_receipts(ctx, dry: bool) -> tuple[list[str], list[str], list[str]]:
    removed, kept, lines = [], [], []
    for p in sorted(receipts_dir(ctx.root).glob("*.json")):
        sha = p.stem
        if not re.fullmatch(r"[0-9a-f]{7,64}", sha):
            kept.append(sha)
            continue
        if _git(ctx, "cat-file", "-e", f"{sha}^{{commit}}")[0] == 0:
            code, out = _git(ctx, "for-each-ref", "--contains", sha, "--format=%(refname)",
                             "refs/heads", "refs/remotes/origin")
            if code or out.strip():
                kept.append(sha)
                if code:
                    lines.append(f"  skipped receipt {sha[:12]}: can't tell if it is reachable ({out.strip()})")
                continue
        removed.append(sha)
        lines.append(f"  {'would remove' if dry else 'removed'} receipt {sha[:12]}")
        if not dry:
            p.unlink(missing_ok=True)
    return removed, kept, lines


def tidy_relay_logs(ctx, dry: bool, keep: int) -> tuple[list[str], list[str]]:
    """Keep the newest `keep` sessions (by sequence number) per identity; relay.log is the relay's own."""
    removed, lines = [], []
    base = ctx.root / ".work" / "relay"
    for ident in sorted(base.iterdir()) if base.is_dir() else []:
        if not ident.is_dir():
            continue
        files = [p for p in sorted(ident.iterdir()) if p.suffix in (".md", ".log") and p.stem.isdigit()]
        old = set(sorted({int(p.stem) for p in files})[:-keep])
        for p in files:
            if int(p.stem) in old:
                removed.append(str(p))
                lines.append(f"  {'would remove' if dry else 'removed'} {p}")
                if not dry:
                    p.unlink(missing_ok=True)
    return removed, lines


def cmd_tidy(ctx, a):
    """Clean what Baton leaves behind (steps/after.md). Every skip is reported."""
    dry = bool(ctx.r.dry_run or getattr(a, "tidy_dry", False))
    keep = ctx.project.get("keep_session_logs", KEEP_SESSION_LOGS)
    if isinstance(keep, bool) or not isinstance(keep, int) or keep < 1:
        raise ContractError("project.json keep_session_logs must be a whole number of at least 1")
    verb = "would remove" if dry else "removed"
    wt, wt_skip, wt_lines = tidy_worktrees(ctx, dry)
    td, td_kept, td_lines = tidy_ticket_dirs(ctx, dry)
    rc, rc_kept, rc_lines = tidy_receipts(ctx, dry)
    rl, rl_lines = tidy_relay_logs(ctx, dry, keep)
    paid = ctx.root / ".work" / "paid-runs"
    n_paid = len(list(paid.glob("*.log"))) if paid.is_dir() else 0
    print("\n".join([
        f"worktrees: {verb} {len(wt)}, skipped {len(wt_skip)}", *wt_lines,
        f"ticket dirs: {verb} {len(td)} (closed tickets), kept {len(td_kept)}", *td_lines,
        f"verify receipts: {verb} {len(rc)} (commit on no local or origin branch), kept {len(rc_kept)}", *rc_lines,
        f"relay session logs: {verb} {len(rl)} files, newest {keep} sessions per identity kept", *rl_lines,
        f"paid-run logs: kept {n_paid} (evidence)",
    ]))
    return 0

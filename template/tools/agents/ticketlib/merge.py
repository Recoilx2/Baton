from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shlex
import time
from contextlib import suppress
from functools import partial
from pathlib import Path

from .model import (
    BATCH, DEPENDENCY_MANIFESTS, SETUP, SHIP, ContractError, KW_BASE_MERGED, KW_CLEANUP, KW_LANDED, KW_RERUN, KW_SHIPPED,
    TICKET, active_batch, closing_refs, field, keyword_comments, label_names, lint_pr, parse_duration, path_matches, pr_kind, status_of, strip_comments,
)
from .approval import (
    base_mismatch, changes_at_head, closing_issues, own_pr, owner_gate, owner_gate_refusal, pr_conflicts, pr_files, valid_approval, wants_second,
)
from .verify import passing_receipt, scratch_worktree, verify_for_merge, verify_hint, write_receipt
from .batch import standing_branch
from .planning import spec_children
from .rules import BACK, FIXES, Blocker
from .session import run_tool
from .tidy import cmd_tidy
from .decisions import (
    close_landed, close_landed_on_main, close_spec_if_done, open_tickets_under,
)

CHECKS_POLL = 30        # seconds between looks at CI checks that are still pending


def landing_recorded(issue: dict, n: int) -> bool:
    """Does the ticket already carry the Landed/Completed note for PR #n?"""
    return any(re.search(rf"PR #{n} merged", c.get("body", ""))
               for kw in (KW_LANDED, "Completed") for c in keyword_comments(issue["comments"], kw))


def delete_remote_head(ctx, head: str):
    """Delete the merged PR's branch on GitHub. Best effort: local branches and
    worktrees are left to `ticket.py tidy`, and a failure here is only a note."""
    try:
        ctx.r.run(["gh", "api", "--method", "DELETE", f"repos/{ctx.repo()}/git/refs/heads/{head}"], write=True)
    except (ContractError, OSError) as e:
        print(f"note: couldn't delete the remote branch '{head}' ({e}); delete it on GitHub if it's still there")


def spec_branch_in_use(ctx, branch: str, spec: int | None) -> str:
    """Why a just-merged spec branch is still needed, or '' if it can go. An
    open PR may still target it, and open children are still cut from it."""
    prs = ctx.r.json(["gh", "pr", "list", "--state", "open", "--limit", "300", "--json", "baseRefName"]) or []   # live
    if any(p.get("baseRefName") == branch for p in prs):
        return "open PRs still use it as their base"
    if open_tickets_under(ctx, branch, spec, fresh=True):
        return f"spec #{spec} still has open tickets" if spec else "open tickets still use it"
    return ""


def patch_id(r, wt: Path, a: str, b: str) -> str:
    """The stable patch-id of `git diff a..b`: the same change, wherever it sits on the base."""
    diff = r.run(["git", "-C", str(wt), "diff", f"{a}..{b}"])
    out = r.run(["git", "patch-id", "--stable"], input=diff).split()
    if not out:
        raise ContractError(f"The diff {a}..{b} is empty; nothing to compare")
    return out[0]


def own_change_ids(r, wt: Path, old: str, new: str, base_tip: str) -> tuple[str, str]:
    """The PR's own change before and after a base merge: the patch-id of merge-base(old, base_tip)..old
    and of base_tip..new. Equal means the merge left the reviewed diff alone. `base_tip` is the base
    commit merged in: origin/<base> when merging, the merge commit's second parent when auditing.
    The one comparison both merge_base_in and the audit make."""
    old_base = r.run(["git", "-C", str(wt), "merge-base", old, base_tip]).strip()
    return patch_id(r, wt, old_base, old), patch_id(r, wt, base_tip, new)


def conflict_how(base: str, head: str, ticket="<n>") -> str:
    """Who clears a conflict between a PR's head and its base, and how: the one sentence `merge_base_in` and `merge_blockers` give."""
    return (f"merge origin/{base} into {head} in its worktree, fix the conflicts, verify, push, then get a fresh review"
            if pr_kind(head).aggregate else
            f"send the ticket back so its implementer merges it in: `ticket.py set {ticket} ready-for-agent --note ...`")


def merge_base_in(ctx, pr: dict) -> tuple[str, str]:
    """Merge the PR's base into its branch in a scratch worktree (never the implementer's),
    and push the merge commit. Refuses on any conflict, if the PR's own change differs
    after the merge (patch-id of merge-base..head before and after), or if the project's
    verify command fails on the merged result. Returns (new head, patch-id)."""
    n, base, head, old = pr["number"], pr["baseRefName"], pr["headRefName"], pr["headRefOid"]
    verify = (ctx.project.get("verify_command") or "").strip()   # cmd_merge refuses an empty one
    r = ctx.r
    wt = ctx.root / ".work" / "tmp" / f"merge-pr{n}"
    wt.parent.mkdir(parents=True, exist_ok=True)
    r.run(["git", "worktree", "remove", "--force", str(wt)], check=False)
    r.run(["git", "worktree", "add", "--detach", str(wt), f"origin/{head}"])
    try:
        if not r.ok(["git", "-C", str(wt), "merge", "--no-edit", f"origin/{base}"]):
            r.run(["git", "-C", str(wt), "merge", "--abort"], check=False)
            raise ContractError(f"Merging '{base}' into '{head}' conflicts; {conflict_how(base, head)}")
        new = r.run(["git", "-C", str(wt), "rev-parse", "HEAD"]).strip()
        before, after = own_change_ids(r, wt, old, new, f"origin/{base}")
        if before != after:
            raise ContractError(f"After merging '{base}', PR #{n}'s own change is no longer the approved diff "
                                f"(patch-id {before} → {after}); it needs a new review")
        install = (ctx.project.get("install_command") or "").strip()
        deps = [f for ref in (f"origin/{base}", r.run(["git", "rev-parse", "HEAD"]).strip())   # the scratch tree borrows the caller's packages
                for f in r.run(["git", "-C", str(wt), "diff", "--name-only", ref, new]).split()
                if any(path_matches(f, p) for p in DEPENDENCY_MANIFESTS)]
        try:
            if install and deps:     # the scratch tree has no packages of its own
                r.run(["sh", "-c", f"cd {shlex.quote(str(wt))} && {install}"])
            r.run(["sh", "-c", f"cd {shlex.quote(str(wt))} && {verify}"])
        except ContractError as e:
            more = "; set install_command in project.json so the scratch tree gets the PR's dependencies" if deps and not install else ""
            raise ContractError(f"Verify failed in a scratch worktree of '{head}' with '{base}' merged in; not merged: "
                                f"{str(e)[-500:]}{more}\n{verify_hint()}")
        r.run(["git", "-C", str(wt), "push", "origin", f"HEAD:refs/heads/{head}"], write=True)
        write_receipt(ctx.root, {"sha": new, "command": verify, "exit": 0, "dirty": False,
                                 "finished": dt.datetime.now(dt.timezone.utc).isoformat(),
                                 "last_line": f"verify passed with '{base}' merged in", "worktree": str(ctx.root)})
        return new, after
    finally:
        r.run(["git", "worktree", "remove", "--force", str(wt)], check=False)


def minor_sync(ctx, pr: dict) -> str:
    """'a.b → a.c' when this `setup/sync-*` PR moves the contract forward within one MAJOR version,
    read from both branches' contract.md on origin (a merged PR: its merge commit and that commit's first parent); '' otherwise, or if anything can't be read.
    A MINOR sync is routine (one line in the next report); a MAJOR one needs the owner."""
    head, base = pr["headRefName"], pr["baseRefName"]
    if not head.startswith(SETUP.prefix + "sync-"):
        return ""
    if ctx.r.run_result(["git", "fetch", "--quiet", "origin", base, head])[0]:
        return ""
    sha = (pr.get("mergeCommit") or {}).get("oid") if pr.get("state") == "MERGED" else None   # after the merge the tips agree
    vers = []
    for ref in ((f"{sha}^1", sha) if sha else (f"origin/{base}", f"origin/{head}")):
        code, out, _ = ctx.r.run_result(["git", "show", f"{ref}:docs/agents/contract.md"])
        m = re.search(r"^Contract-Version:\s*(\d+)\.(\d+(?:\.\d+)?)\s*$", out, re.M) if code == 0 else None
        if not m:
            return ""
        vers.append((int(m.group(1)), tuple(map(int, m.group(2).split("."))), f"{m.group(1)}.{m.group(2)}"))
    (bM, bm, bs), (hM, hm, hs) = vers
    return f"{bs} → {hs}" if hM == bM and hm > bm else ""


def ci_refusal(n: int, failing: list[str]) -> str:
    return f"PR #{n} has checks that aren't green: {', '.join(failing)}"


def fix_filed_since(ctx, pr: dict, note: dict) -> bool:
    """Is a ticket filed `--from` the PR after `note` still open? Then its findings are being fixed."""
    for c in pr.get("comments") or []:
        found = re.match(r"Filed\s+#(\d+):", c.get("body") or "")
        if found and c["createdAt"] > note["createdAt"] and (t := ctx.find_issue(int(found.group(1)))) and t["state"] == "OPEN":
            return True
    return False


def merge_blockers(ctx, pr: dict, issues: list[dict], go_ahead: str = "", batch: bool = False, done: bool = False) -> list[Blocker]:
    """What stops `merge <pr>` that can be read without changing anything, in the order `merge` refuses it, up to the first one
    an agent clears. `issues`: the tickets the PR closes; `batch`: `merge --batch`; `done`: a resume of a merged PR. A pending
    check is `merge`'s to wait for."""
    n, base, head = pr["number"], pr["baseRefName"], pr["headRefName"]
    kind = pr_kind(head)
    spec = re.search(r"^\s*Part of\s+#(\d+)", strip_comments(pr["body"] or ""), re.M | re.I)
    second = " roles.reviewer2 is set: a second reviewer also records `approved --second`." if wants_second(ctx, pr) else ""
    fields = {"pr": n, "base": base, "title": pr.get("title", ""), "spec": spec.group(1) if spec else "", "second": second,
              "ticket": issues[0]["number"] if issues else "<n>",
              "back": f", or, if its implementer must fix it, {BACK.format(ticket=issues[0]['number'])}" if issues else ""}
    B = partial(Blocker, fields=fields)

    def checks():
        if not (ctx.project.get("verify_command") or "").strip():
            yield B("config", "set verify_command in docs/agents/project.json; merge needs it to prove the head")
        if kind is TICKET and not head.startswith(TICKET.prefix):   # the owner's or a bot's PR, whatever its body says: nothing in it for an agent to fix
            yield B("foreign", f"PR #{n} is no ticket's: its branch isn't {TICKET.prefix}*")
            return
        if kind.body == "closes" and not closing_refs(pr["body"]):    # a ticket PR names its ticket before it is anyone's to merge
            yield B("status", "A ticket PR must say 'Closes #<n>'")
        if kind.body == "closes" and not done and (lost := sorted(set(closing_refs(pr["body"])) - {i["number"] for i in issues})):
            yield B("body", f"PR #{n} closes {', '.join(f'#{r}' for r in lost)}, which GitHub can't find")
        for issue in issues:
            states = status_of(issue["labels"], ctx.labels)
            have = states[0] if len(states) == 1 else ""    # resuming, the ticket may already be where this merge leaves it
            already = done and (issue["state"] == "CLOSED" if base == ctx.main else have == "landed-on-integration")
            if "spec" in label_names(issue["labels"]) or already:    # a spec is for the body rules
                continue
            if not own_pr(issue, pr):
                yield B("stray", f"#{issue['number']} was handed off with another PR after PR #{n} was opened")
                return                          # nothing else matters: only the owner can close a PR its ticket has replaced
            if issue["state"] != "OPEN" and not done:
                yield B("closed", f"#{issue['number']} is closed; a PR can't land a closed ticket")
                return                          # nothing else matters: only the owner can reopen the ticket or close the PR
            if len(states) > 1:
                yield Blocker("labels", f"#{issue['number']} has more than one status: {states}", fields={**fields, "ticket": issue["number"]})
                return                          # nothing else can be read until the orchestrator sets the one it should have
            if have != "needs-review":
                yield B("status", f"#{issue['number']} is '{have or 'no status'}', not needs-review; "
                                  "finish the handoff (or review round) first")
        if kind.main_only and base != ctx.main:
            yield B("stray", f"A setup/* PR merges into {ctx.main} only, not '{base}'")
            return                              # nothing else matters: only the owner can close a PR into the wrong branch
        for issue in issues:
            if msg := base_mismatch(ctx, pr, issue):
                yield Blocker("base", msg, fields={**fields, "ticket": issue["number"]})
                return                          # nothing else matters: a PR can't be retargeted, so the ticket goes back
        files = pr_files(ctx, pr)
        problems = [] if done else lint_pr(pr["body"], head, files, base, ctx.main, ctx.project)
        if problems:
            yield B("body", "PR body doesn't match the contract: " + "; ".join(problems))
        yield from (B("body", f"PR #{n} would close spec #{i['number']}; use 'Part of', never 'Closes', for a spec")
                    for i in issues if "spec" in label_names(i["labels"]))
        if base == ctx.main and not go_ahead and not minor_sync(ctx, pr):
            yield B("owner", "Merging into main needs --owner-go-ahead '<the owner's words>' "
                             "(only a MINOR contract sync, setup/sync-*, merges without it)")
        matched, manifests, approved = owner_gate(ctx, pr, files)
        if not approved and not (go_ahead and kind is SHIP):     # the ship's go-ahead covers what the spec didn't clear
            yield B("owner-files", owner_gate_refusal(n, matched, manifests))
        if not done and pr_conflicts(ctx, pr):
            yield B("conflict", f"PR #{n} conflicts with '{base}' on GitHub; {conflict_how(base, head, fields['ticket'])}")
        if batch:
            targets = {active_batch(i["comments"], ctx.orch) for i in issues}
            if pr_kind(base) is not BATCH:
                yield B("batch-target", f"Batch merges go into a batch/* branch only, not '{base}'")
            if not issues or targets != {base}:
                yield B("batch-target", f"Batch merge only into the batch's target; PR base is '{base}', "
                                        f"tickets' batch targets (set by the orchestrator) {targets or '{}'}")
        elif not valid_approval(pr, kind.own_verdict, issues, bool(second)):
            if asked := changes_at_head(pr) if kind.aggregate else None:    # asked for changes, and the head hasn't moved since
                yield B("fixing" if fix_filed_since(ctx, pr, asked) else "changes",
                        f"PR #{n}'s latest review asked for changes at its current head; a new review waits for the head to move")
            else:
                yield B("ship-verdict" if kind is SHIP else "verdict",
                        "No valid Approved: it must be the latest review, after any Changes requested, "
                        "for the PR's current head commit"
                        + ("" if kind.own_verdict else ", from a different role than the author")
                        + (", from each of two reviewers (roles.reviewer2 is set; the second records `--second`)" if second else ""))
        if base == ctx.main and kind is SHIP and spec and not done:      # a spec that ships again (the standing Small fixes) closes out each ship
            found = ctx.find_issue(int(spec.group(1)))
            if not found:
                yield B("body", f"PR #{n} is part of #{spec.group(1)}, which GitHub can't find")
            else:
                since = max((c["createdAt"] for c in keyword_comments(found["comments"], KW_SHIPPED)), default="")
                if not any(c["createdAt"] > since for c in keyword_comments(found["comments"], KW_CLEANUP)):
                    yield B("cleanup", f"Spec #{spec.group(1)} has no Cleanup note{' since its last ship' if since else ''}: after the final review, "
                                       "`ticket.py note <spec> --keyword Cleanup --file f` listing the cleanup "
                                       "tickets filed, or 'none found'")
        with suppress(ContractError):                   # an unreadable CI read is left for `merge` to explain
            red = [] if done else [c for c in failing_checks(ctx, n) if not c.endswith("(pending)")]
            if red:
                yield B("ci", ci_refusal(n, red), f"PR #{n} ({', '.join(red)})")

    out = []
    for b in checks():
        out.append(b)
        if FIXES[b.code].role != "owner":
            break
    return out


def open_integration_branches(ctx) -> list[str]:
    """Every spec/* and batch/* branch that exists on origin."""
    out = ctx.r.run(["git", "ls-remote", "--heads", "origin", "spec/*", "batch/*"])
    names = [line.split("\trefs/heads/", 1)[1] for line in out.splitlines() if "\trefs/heads/" in line]
    return sorted(n for n in names if pr_kind(n) in (SHIP, BATCH))


def merge_base_into_branch(ctx, b: str, base: str, pr: dict | None):
    """Bring `base` into the remote branch `b`, one result line. A branch that heads an open PR goes through
    `merge_base_in` and gets its `Base merged` note, so the PR's approval still covers the new head."""
    r = ctx.r
    code, _, err = r.run_result(["git", "fetch", "--quiet", "origin", base, b])
    if code:
        print(f"{b}: FAILED fetching ({err.strip()[-200:] or f'git exited {code}'}); nothing pushed. Merge {base} into it by hand")
        return
    if r.ok(["git", "merge-base", "--is-ancestor", f"origin/{base}", f"origin/{b}"]):
        print(f"{b}: already has {base}")
        return
    try:
        if pr:
            pr = dict(pr, headRefOid=r.run(["git", "rev-parse", f"origin/{b}"]).strip())
            new, pid = merge_base_in(ctx, pr)
            try:
                ctx.comment("pr", pr["number"], KW_BASE_MERGED,
                            f"From: {pr['headRefOid']}\nHead: {new}\nBase: {base}\nPatch-id: {pid}\nVerify: green")
            except (ContractError, OSError) as e:
                print(f"{b}: merged {base} and PUSHED {new[:7]}, but the Base merged note wasn't posted "
                      f"({' '.join(str(e).split())[-200:]}). PR #{pr['number']}'s approval needs that note and no "
                      f"ticket.py command posts it: ask for a fresh review of the new head")
                return
            print(f"{b}: merged {base} and pushed; PR #{pr['number']}'s approval still holds (Base merged noted)")
            return
        with scratch_worktree(ctx, "main-into-" + b.replace("/", "-"), f"origin/{b}") as wt:
            code, _, err = r.run_result(["git", "-C", str(wt), "merge", "--no-edit", f"origin/{base}"])
            if code:
                conflicted = r.run(["git", "-C", str(wt), "diff", "--name-only", "--diff-filter=U"], check=False).strip()
                r.run(["git", "-C", str(wt), "merge", "--abort"], check=False)
                if not conflicted:
                    print(f"{b}: FAILED merging {base} ({err.strip()[-300:] or f'git exited {code}'}); nothing pushed. "
                          f"Merge origin/{base} into it by hand")
                    return
                print(f"{b}: CONFLICT merging {base}; nothing pushed. Resolve it: merge origin/{base} "
                      f"into {b} in its worktree, fix the conflicts, verify, push")
                return
            r.run(["git", "-C", str(wt), "push", "origin", f"HEAD:refs/heads/{b}"], write=True)
        print(f"{b}: merged {base} and pushed")
    except ContractError as e:
        word = "CONFLICT" if "conflicts" in str(e) else "FAILED"
        print(f"{b}: {word} ({' '.join(str(e).split())[-300:]}); nothing pushed. Merge {base} into it by hand")


def closed_spec_of(ctx, b: str, pr: dict | None, seen: dict) -> int | None:
    """The number of the closed spec a spec/* or batch/* branch belongs to, else None. A batch's spec is its
    PR's `Part of`, else the number in its name. A spec whose state can't be read counts as open."""
    n = None
    if pr_kind(b) is BATCH and pr:
        m = re.search(r"^\s*Part of\s+#(\d+)", strip_comments(pr.get("body") or ""), re.M | re.I)
        n = int(m.group(1)) if m else None
    if n is None:
        m = re.match(r"^(?:spec|batch)/(\d+)-", b)
        n = int(m.group(1)) if m else None
    if n is None:
        return None
    if n not in seen:
        try:
            seen[n] = str(ctx.issue(n).get("state", "")).upper() == "CLOSED"
        except (ContractError, OSError, ValueError):
            seen[n] = False
    return n if seen[n] else None


def main_into_open_branches(ctx):
    """After a setup PR lands or a spec ships: bring main into every spec/* branch whose spec is open, then each batch/* branch gets its own
    base (its PR's base, else its spec branch, which now has main), so no batch ends up with two merge-bases.
    A branch that heads an open PR keeps its approval (see `merge_base_into_branch`). A conflict aborts that
    branch (it is named for a human or agent to resolve) and the others carry on. One line per branch."""
    r, main = ctx.r, ctx.main
    if r.dry_run:
        print(f"DRY-RUN: would merge origin/{main} into every open spec/* branch, then each batch/* branch's base, and push each")
        return
    try:
        branches = open_integration_branches(ctx)
    except ContractError as e:
        print(f"{main} into open branches: FAILED, couldn't list the branches ({' '.join(str(e).split())[-300:]}); "
              f"merge {main} into each spec/* and batch/* branch by hand")
        return
    if not branches:
        print(f"{main} into open branches: no open spec/* or batch/* branches")
        return
    code, _, err = r.run_result(["git", "fetch", "--quiet", "origin", main, *branches])
    if code:
        print(f"{main} into open branches: FAILED, fetching from origin failed ({err.strip() or f'git exited {code}'}); "
              f"merge {main} into each spec/* and batch/* branch by hand")
        return
    try:
        prs = ctx.mirror_or_gh(lambda m: m.prs("open", limit=300),
                               ["gh", "pr", "list", "--state", "open", "--limit", "300", "--json",
                                "number,headRefName,headRefOid,baseRefName,body"])
    except (ContractError, OSError, ValueError) as e:
        print(f"{main} into open branches: FAILED, couldn't list the open PRs ({' '.join(str(e).split())[-300:]}); "
              f"merge {main} into each spec/* and batch/* branch by hand")
        return
    by_head = {p["headRefName"]: p for p in prs}
    specs = [b for b in branches if pr_kind(b) is SHIP]
    closed: dict = {}
    for b in specs + [b for b in branches if pr_kind(b) is BATCH]:
        pr = by_head.get(b)
        n = closed_spec_of(ctx, b, pr, closed)
        if n is not None:
            print(f"{b}: skipped, spec #{n} is closed")
            continue
        base = pr["baseRefName"] if pr else main
        if not pr and pr_kind(b) is BATCH:
            mine = [s for s in specs if s.startswith(f"spec/{b.split('/', 1)[1].split('-', 1)[0]}-")]
            base = mine[0] if len(mine) == 1 else main
        merge_base_into_branch(ctx, b, base, pr)


def cmd_merge(ctx, a):
    pr = ctx.pr(a.number)
    if pr["state"] not in ("OPEN", "MERGED"):
        raise ContractError(f"PR #{a.number} isn't open: it was closed without merging")
    # MERGED: an earlier run merged on GitHub but stopped before the bookkeeping.
    done = pr["state"] == "MERGED"
    base_merged = ""
    base, head = pr["baseRefName"], pr["headRefName"]
    refs, issues = closing_refs(pr["body"]), closing_issues(ctx, pr)    # a setup PR may close the Baton faults it fixes: no tickets of its own
    kind = pr_kind(head)
    spec = re.search(r"^\s*Part of\s+#(\d+)", strip_comments(pr["body"] or ""), re.M | re.I)
    if base == ctx.main or not a.batch:
        ctx.need_role("orchestrator", "merge into main" if base == ctx.main else "merge outside a batch run")
    if done:
        issues = [i for i in issues if not landing_recorded(i, a.number)]
        if not issues and base != ctx.main:
            raise ContractError(f"PR #{a.number} is already merged and its tickets are recorded; nothing to do")
    if blockers := merge_blockers(ctx, pr, issues, a.owner_go_ahead, a.batch, done):
        raise ContractError(blockers[0].why)
    sync = minor_sync(ctx, pr) if base == ctx.main and not a.owner_go_ahead else ""    # what let it in without the go-ahead
    for issue in [] if base == ctx.main else issues:
        ctx.check_move(issue, "landed-on-integration")
    if done:
        if not passing_receipt(ctx.root, pr["headRefOid"]):
            raise ContractError(f"PR #{a.number} was merged without verify passing on its head "
                                f"{(pr['headRefOid'] or '')[:7]}: no passing verify receipt here, so it isn't recorded "
                                f"as landed.\n{verify_hint()}")
        print(f"finishing bookkeeping for already-merged PR #{a.number}")
    else:
        failing = failing_checks(ctx, a.number)
        give_up = time.monotonic() + parse_duration(ctx.project.get("job_limit") or "2h")   # job.py's own limit
        while failing and all(f.endswith("(pending)") for f in failing) and time.monotonic() < give_up:
            print(f"waiting for CI: {', '.join(failing)}")
            time.sleep(CHECKS_POLL)
            failing = failing_checks(ctx, a.number)
        if failing:
            raise ContractError(ci_refusal(a.number, failing))
        code, _, err = ctx.r.run_result(["git", "fetch", "--quiet", "origin", base, head])
        if code:
            detail = err.strip() or f"git exited {code}"
            raise ContractError(f"PR #{a.number}: fetching '{base}' and '{head}' from origin failed: {detail}. "
                                "Fix git credentials and rerun.")
        if not ctx.r.ok(["git", "merge-base", "--is-ancestor", f"origin/{base}", f"origin/{head}"]):
            if ctx.r.dry_run:
                print(f"DRY-RUN: would merge origin/{base} into {head}, compare patch-ids, verify, push")
            else:
                old = pr["headRefOid"]
                new, pid = merge_base_in(ctx, pr)
                ctx.comment("pr", a.number, KW_BASE_MERGED,
                            f"From: {old}\nHead: {new}\nBase: {base}\nPatch-id: {pid}\nVerify: green")
                pr = ctx.pr(a.number)                   # the new head, for --match-head-commit
                pr["headRefOid"] = new                  # GitHub can lag a moment behind the push
                if not kind.aggregate and not a.batch and not valid_approval(pr, kind.own_verdict, issues):
                    raise ContractError(f"PR #{a.number}'s approval doesn't cover the merged head")
                base_merged = (f"\nBase merged by ticket.py; approved diff unchanged (patch-id {pid}); "
                               "verify green.")
    # No receipt for the exact head (including a new one from a base merge) means
    # verify never passed on this machine: run it now, or refuse. The Probes line
    # is only a PR field, never a gate.
    verify_note = ""
    if not done:
        last_line = verify_for_merge(ctx, pr["headRefOid"])
        verify_note = f" Verify: pass on {pr['headRefOid'][:7]} ({last_line})"
    m = re.search(r"^\s*Probes:.*$", pr["body"] or "", re.M | re.I)
    probes = m.group(0).strip() if m else ""
    probes_note = re.sub(r"^Probes:", "Probes (from PR body):", probes, flags=re.I)
    if not done:
        # Every check has passed: now write. --match-head-commit: a push after these
        # checks makes GitHub refuse the merge. No --delete-branch: gh would also delete
        # the local branch, which fails while the ticket's worktree has it checked out.
        try:
            ctx.r.run(["gh", "pr", "merge", str(a.number), "--merge", "--subject", pr["title"],
                       "--body", probes, "--match-head-commit", pr["headRefOid"]], write=True)
        except ContractError as e:
            if "head branch was modified" in str(e).lower():
                raise ContractError(f"PR #{a.number}: its head changed after the checks, so GitHub refused the "
                                    "merge. Re-verify (`git fetch`, merge origin/" + base + ", verify, push), "
                                    f"then retry. ({e})")
            raise
        merged = {"mergeCommit": {"oid": "<merge-commit>"}} if ctx.r.dry_run else ctx.pr(a.number)
    else:
        merged = pr
    sha = (merged.get("mergeCommit") or {}).get("oid")
    if not sha:
        raise ContractError(f"PR #{a.number} is merged but GitHub gave no merge commit; can't record it")
    note = f"PR #{a.number} merged into {base} as {sha}. {probes_note}{verify_note}{base_merged}"
    if a.owner_go_ahead:
        note += f"\nOwner go-ahead: \"{a.owner_go_ahead}\""
    elif base == ctx.main and sync:
        note += f"\nMINOR contract sync {sync}: no owner go-ahead needed; one line in the next report."
    for issue in issues:
        if base == ctx.main:
            ctx.comment("issue", issue["number"], "Completed", f"Completed in {sha} on {ctx.main}. {note}")
        else:
            ctx.transition(issue, "landed-on-integration", KW_LANDED, note)
    shipped = False
    if base == ctx.main:
        close_landed(ctx)
        close_landed_on_main(ctx, refs, sha)
        if spec and kind is SHIP:
            post_shipped(ctx, int(spec.group(1)), a.number, sha, a.owner_go_ahead)
            close_spec_if_done(ctx, int(spec.group(1)), pr)
            shipped = True
    if not done:        # after the bookkeeping: landed tickets are closed by now, so they don't hold the branch
        keep = (spec_branch_in_use(ctx, head, int(spec.group(1)) if spec else None)
                if kind is SHIP else "")
        if head == standing_branch(ctx) or keep:
            if keep:
                print(f"note: kept remote branch '{head}': {keep}")
        else:
            delete_remote_head(ctx, head)
    print(note)
    if kind is BATCH and base != ctx.main and spec:
        batch_merged_cue(ctx, int(spec.group(1)))
    if shipped:
        after_ship(ctx)
    if shipped or kind is SETUP:
        main_into_open_branches(ctx)
    return 0


def batch_merged_cue(ctx, spec_n: int):
    """After a batch PR lands on the spec's branch with more of the spec still to build: what to tell the owner.
    Printing never fails the merge, and the last batch gets none (the ship text says it is ready)."""
    try:
        issues = ctx.mirror_or_gh(lambda m: m.issues("open", limit=300),
                                  ["gh", "issue", "list", "--state", "open", "--limit", "300",
                                   "--json", "number,title,body,labels,comments,state"])
        spec = ctx.issue(spec_n)
        left = [i for i in spec_children(spec, issues) if ctx.status(i) != "landed-on-integration"]
    except (ContractError, OSError, KeyError):
        return
    if not left:
        return
    names = "; ".join(" ".join(i["title"].split())[:60] for i in left[:3]) + (f"; and {len(left) - 3} more" if len(left) > 3 else "")
    print(f"Tell the owner: in one or two lines, what now works for spec '{spec['title']}' and what is next ({names}). "
          "Add every Decisions entry from the Batch report (`ticket.py report` lists them), each with what it costs if wrong.")


def post_shipped(ctx, spec_n: int, pr_n: int, sha: str, words: str | None):
    """The `Shipped` note on the spec: `next` reads it to name housekeeping and the retro. Posted once per ship PR."""
    spec = ctx.issue(spec_n)
    if any(f"PR #{pr_n} " in c["body"] for c in keyword_comments(spec["comments"], KW_SHIPPED)):
        return
    body = f"PR #{pr_n} merged into {ctx.main} as {sha}."
    if words:
        body += f'\nOwner go-ahead: "{words}"'
    ctx.comment("issue", spec_n, KW_SHIPPED, body)


def after_ship(ctx):
    """A ship leaves worktrees, receipts and relays behind: tidy them, and stop the relays when no batch still runs.
    Bookkeeping after the merge never fails the merge; a miss is named with its command."""
    try:
        cmd_tidy(ctx, argparse.Namespace(tidy_dry=False))
    except (ContractError, OSError) as e:
        print(f"note: tidy didn't finish ({' '.join(str(e).split())[-200:]}); run `ticket.py tidy`")
    try:
        open_issues = ctx.mirror_or_gh(lambda m: m.issues("open", limit=300),
                                       ["gh", "issue", "list", "--state", "open", "--limit", "300", "--json", "number,comments"])
        if any(active_batch(i["comments"], ctx.orch) for i in open_issues):
            print("note: relays kept, because another spec's batch is still running")
            return
        if ctx.r.dry_run:
            print("DRY-RUN: would run relay.py stop --all")
            return
        got = run_tool(ctx.root, ["tools/agents/relay.py", "stop", "--all"], role="orchestrator")
        if got is not None:
            print(got[1] or "relays: none were running")
    except (ContractError, OSError) as e:
        print(f"note: couldn't stop the relays ({' '.join(str(e).split())[-200:]}); run `python3 tools/agents/relay.py stop --all`")


def failing_checks(ctx, n: int) -> list[str]:
    """CI checks on the PR that failed, were cancelled or are still running.
    gh exits 1 when a check failed and 8 while checks are pending, still
    printing the JSON, so the JSON decides whatever the exit code. Only gh's
    'no checks reported' message counts as no checks: a failed call or
    unreadable output must never be mistaken for green."""
    code, out, err = ctx.r.run_result(["gh", "pr", "checks", str(n), "--json", "name,bucket"])
    try:
        checks = json.loads(out) if out.strip() else None
    except ValueError:
        checks = None
    if isinstance(checks, list):
        return [f"{c.get('name')} ({c.get('bucket')})" for c in checks
                if c.get("bucket") in ("fail", "pending", "cancel")]
    if "no checks reported" in f"{err} {out}".lower():
        return []
    if "not accessible by personal access token" in f"{err} {out}".lower():
        return failing_runs(ctx, n)
    reason = err.strip() or out.strip() or f"gh exited {code}"
    raise ContractError(f"couldn't read CI checks for PR #{n}: {reason}. Fix gh auth or the network, then rerun.")


def read_json(ctx, args: list[str]):
    """A gh read's JSON, or None when the call failed or its output isn't JSON."""
    code, out, err = ctx.r.run_result(args)
    try:
        return json.loads(out) if not code else None
    except ValueError:
        return None


def head_runs(ctx, sha: str):
    """The GitHub Actions runs on a commit ({"workflow_runs": [...]}), or None if they can't be read."""
    return read_json(ctx, ["gh", "api", f"repos/{{owner}}/{{repo}}/actions/runs?head_sha={sha}&per_page=100"])


def run_bucket(r: dict) -> str | None:
    """How `failing_checks` names a workflow run: pending, cancel or fail; None when it is fine."""
    return ("pending" if r.get("status") != "completed" else "cancel" if r.get("conclusion") == "cancelled"
            else None if r.get("conclusion") in ("success", "skipped", "neutral") else "fail")


def failing_runs(ctx, n: int) -> list[str]:
    """`failing_checks` for a fine-grained token, which can't be given the Checks API: the PR head's GitHub Actions
    runs and commit statuses, read the same way (failed, cancelled or still running). Check runs from other apps
    aren't seen."""
    pr = read_json(ctx, ["gh", "pr", "view", str(n), "--json", "headRefOid"]) or {}
    sha = pr.get("headRefOid") if isinstance(pr, dict) else None
    runs = sha and head_runs(ctx, sha)
    status = sha and read_json(ctx, ["gh", "api", f"repos/{{owner}}/{{repo}}/commits/{sha}/status"])
    if not isinstance(runs, dict) or not isinstance(status, dict):
        raise ContractError(f"couldn't read CI checks for PR #{n}: the token can't read the Checks API, and reading "
                            "Actions runs and commit statuses failed too. Give the token Actions: Read-only and "
                            "Commit statuses: Read-only, then rerun.")
    out = []
    for r in runs.get("workflow_runs") or []:
        if bucket := run_bucket(r):
            out.append(f"{r.get('name')} ({bucket})")
    for s in status.get("statuses") or []:
        bucket = {"pending": "pending", "failure": "fail", "error": "fail"}.get(s.get("state"))
        if bucket:
            out.append(f"{s.get('context')} ({bucket})")
    return out


def cmd_rerun(ctx, a):
    """Run the failed CI jobs at a PR's head again (orchestrator), once per head commit: a second failure at
    the same commit is real. The signed note on the PR is the only record."""
    ctx.need_role("orchestrator", "re-run CI")
    pr = ctx.pr(a.number)
    sha = pr["headRefOid"]
    if any(field(c["body"], "Head") == sha for c in keyword_comments(pr["comments"], KW_RERUN)):
        raise ContractError(f"PR #{a.number}: CI was already re-run at {sha[:7]}, so a second failure there is real: "
                            "read it (`gh run view <run> --log-failed`) and fix it on the branch")
    runs = head_runs(ctx, sha)
    if not isinstance(runs, dict):
        raise ContractError(f"couldn't read the Actions runs at {sha[:7]} on PR #{a.number}: fix gh auth or the network "
                            "(a fine-grained token needs Actions: Read-only), then rerun")
    failed = [r for r in runs.get("workflow_runs") or [] if run_bucket(r) in ("fail", "cancel")]
    if not failed:
        raise ContractError(f"PR #{a.number}: no failed CI run at {sha[:7]} to re-run")
    for r in failed:
        ctx.r.run(["gh", "run", "rerun", str(r["id"]), "--failed"], write=True)
    names = ", ".join(r.get("name") or str(r["id"]) for r in failed)
    ctx.comment("pr", a.number, KW_RERUN, f"Head: {sha}\nRe-ran the failed jobs of: {names}")
    print(f"re-ran the failed jobs of {names} on PR #{a.number} at {sha[:7]}")

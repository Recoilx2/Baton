from __future__ import annotations

import os

from .model import (
    ContractError, KW_APPROVED, KW_CHANGES, KW_DECIDED, KW_REVIEWING,
    keyword_comments, parse_signature, pr_kind, role_of,
)
from .approval import closing_issues, pr_author_role, wants_second
from .batch import refresh_dependencies
from .github import read_file
from .revert import revert_result


def review_rounds(pr: dict, since: str = "") -> int:
    """Changes requested on the PR since the owner last decided."""
    return len([c for c in keyword_comments(pr["comments"], KW_CHANGES) if c["createdAt"] > since])


def last_decided(ctx, issues: list[dict]) -> str:
    times = [c["createdAt"] for i in issues for c in keyword_comments(i["comments"], KW_DECIDED, by=ctx.orch)]
    return max(times, default="")


def reviewer_allowed(ctx, pr: dict, issues: list[dict]) -> bool:
    """A different role reviews than opened the PR (its claim and branch, see pr_author_role). The orchestrator
    may also post the verdict on its own PR when its kind allows (`Kind.own_verdict`); a fresh reviewer still reviews."""
    me, author = ctx.role(), pr_author_role(pr, issues)
    if author is None:
        raise ContractError(f"PR #{pr['number']} body has no signature line ('— <role>')")
    return author != me or pr_kind(pr["headRefName"]).own_verdict


def need_reviewer(ctx, owner_words: bool, second: bool = False):
    """A verdict is recorded by a reviewer#<n> (the orchestrator only with --owner, for the owner's words). A
    reviewer whose harness differs from the orchestrator's must be one relay.py launched there (BATON_HARNESS).
    `second` is roles.reviewer2's verdict."""
    if owner_words:
        ctx.need_role("orchestrator", "record the owner's words on a review")
        return
    if ctx.role() != "reviewer":
        raise ContractError(f"A reviewer records its own verdict: run the review as reviewer#<n> (a sub-agent with "
                            f"that identity, or `relay.py review`), not as {ctx.role()}")
    roles = ctx.project.get("roles") or {}
    role = "reviewer2" if second else "reviewer"
    harness = {r: str((roles.get(r) or {}).get("harness") or "").strip().lower()
               for r in (role, "orchestrator") if isinstance(roles.get(r), dict)}
    want = harness.get(role)
    if want and want != harness.get("orchestrator") and os.environ.get("BATON_HARNESS", "").strip().lower() != want:
        raise ContractError(f"roles.{role} is on {want}: its verdict comes from a reviewer `relay.py review` launched there")


def cmd_review(ctx, a):
    pr = ctx.pr(a.number)
    if pr["state"] != "OPEN":
        raise ContractError(f"PR #{a.number} isn't open")
    issues = closing_issues(ctx, pr)
    if not reviewer_allowed(ctx, pr, issues):
        raise ContractError(f"PR #{a.number} was opened by {pr_author_role(pr, issues)}; a different role reviews")
    owner = bool(a.owner) and a.action == "approved"
    second = bool(a.second) and a.action == "approved"
    if second and not wants_second(ctx, pr):
        raise ContractError(f"--second is for a batch or ship PR when roles.reviewer2 is set; PR #{a.number} isn't one")
    need_reviewer(ctx, owner, second)
    me = ctx.role()
    reviewing = keyword_comments(pr["comments"], KW_REVIEWING)
    since = last_decided(ctx, issues)
    if a.action == "start":
        others = [c for c in reviewing if role_of(parse_signature(c["body"])) != me]
        if others:
            raise ContractError(f"Already being reviewed by {parse_signature(others[-1]['body'])}; back off")
        if pr_kind(pr["headRefName"]).aggregate:     # a ship PR's body is agent-written: its Dependencies come from the landed PRs, as a batch PR's do
            refresh_dependencies(ctx, pr["headRefName"])
        ctx.comment("pr", a.number, KW_REVIEWING, f"Round {review_rounds(pr, since) + 1}.")
        print(f"Started review of PR #{a.number} (round {review_rounds(pr, since) + 1})")
        return 0
    if not owner and not [c for c in reviewing if role_of(parse_signature(c["body"])) == me]:
        raise ContractError("Post `review <pr> start` first")
    if a.action == "approved":
        given = a.head
        if not given or len(given) < 7:
            raise ContractError("`review <pr> approved` needs --head <sha>: the commit you read (7+ characters)")
        if not pr["headRefOid"].startswith(given):
            raise ContractError(f"PR #{a.number} head moved to {pr['headRefOid'][:7]} since {given}; "
                                "review the new commit")
        body = read_file(a.file)
        results = [revert_result(l) for l in body.splitlines()]
        if not owner and not any(results):   # the owner's words aren't test evidence
            raise ContractError("The approval evidence needs a `Revert check:` line (bt-code-review, Proof): the "
                                "new or changed tests run against the base's source files and fail, with the command "
                                "and result; or `Revert check: n/a (<why: no tests, docs only>)`")
        if not owner and "failed" in results:
            raise ContractError("The `Revert check:` line says the check didn't prove the tests: FAILED, still green, or "
                                "verify failing on the head. Fix that (the tests must fail with the change reverted) "
                                "and run `ticket.py revert-check` again before approving")
        if owner:
            body = f"{body}\n\nOwner: \"{a.owner}\""
        role = "\nRole: reviewer2" if second else ""
        ctx.comment("pr", a.number, KW_APPROVED, f"Head: {pr['headRefOid']}{role}\n\n{body}")
        print(f"Approved PR #{a.number} at {pr['headRefOid'][:7]}")
        return 0
    body = read_file(a.file)
    if not body.strip():
        raise ContractError("Changes requested needs --file with the cited findings")
    rounds = review_rounds(pr, since) + 1
    limit = int(ctx.project.get("review_rounds", 2))
    dst = "needs-info" if rounds >= limit else "ready-for-agent"
    for issue in issues:
        ctx.check_move(issue, dst)
    ctx.comment("pr", a.number, KW_CHANGES, f"Head: {pr['headRefOid']}\nRound {rounds}.\n\n{body}")
    for issue in issues:
        why = (f"→ needs-info: review hit {rounds} rounds on PR #{a.number}; owner decides." if dst == "needs-info"
               else f"→ ready-for-agent: changes requested on PR #{a.number} (round {rounds}).")
        ctx.transition(issue, dst, "Status", why)
    print(f"Requested changes on PR #{a.number} (round {rounds}); "
          + ", ".join(f"#{i['number']} → {dst}" for i in issues))
    return 0

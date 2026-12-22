from __future__ import annotations

import re

from .model import (
    TICKET, ContractError, KW_APPROVED, KW_BASE_MERGED, KW_CHANGES, KW_HANDOFF,
    closing_refs, field, first_line, handoff_fields, handoff_pr, identity_of, keyword_comments, label_names, live_claims, parse_signature,
    pr_kind, review_file_groups, role_of,
)


def pr_author_role(pr: dict, issues: list[dict] | None = None) -> str | None:
    """Who opened the PR: its kind's author (the orchestrator for a spec/*, batch/* or setup/* head); for a ticket/*
    head, the role of the latest live claim on the tickets it closes (`issues`); else the body's signature line,
    which anyone can edit, so it only decides when there is no claim to read."""
    head = pr.get("headRefName") or ""
    if author := pr_kind(head).author:
        return author
    if head.startswith(TICKET.prefix):
        for issue in issues or []:
            claims = live_claims(issue["comments"])
            if claims:
                return role_of(parse_signature(claims[-1]["body"]))
    return role_of(parse_signature(pr.get("body", "")))


def closing_issues(ctx, pr: dict, known: dict | None = None) -> list[dict]:
    """The tickets the PR closes, open or closed (`known`: open ones already loaded; one GitHub can't find is left out, and
    `merge_blockers` refuses a ticket PR for it; any other read failure raises)."""
    out = [(known or {}).get(n) or ctx.find_issue(n) for n in closing_refs(pr.get("body") or "")]
    return [i for i in out if i]


def base_mismatch(ctx, pr: dict, issue: dict) -> str:
    """Why `pr` is aimed at the wrong branch for `issue`, or "": a ticket PR goes into its ticket's base (the Base line
    `claim` printed), an aggregate PR has none. `handoff` and `merge_blockers` both ask."""
    base = pr["baseRefName"]
    if pr_kind(pr["headRefName"]).aggregate or "spec" in label_names(issue["labels"]) or base == (expected := ctx.spec_branch(issue)):
        return ""
    return f"PR #{pr['number']} targets '{base}', but #{issue['number']}'s base is '{expected}'"


def own_pr(issue: dict, pr: dict) -> bool:
    """The one answer to "is `pr` the ticket's own?": yes, unless the latest done handoff posted after it opened names
    another PR (the first `PR #<n>` in its `Did:`, the one `handoff` checked). A PR opened after it is the ticket's own."""
    done = [handoff_pr(c["body"]) for c in keyword_comments(issue["comments"], KW_HANDOFF)
            if handoff_fields(c["body"]).get("Status", "").lower() == "done" and c["createdAt"] > pr["createdAt"]]
    return not done or done[-1] in (None, pr["number"])


def approved_heads(approval: dict, comments: list[dict] | None) -> set[str | None]:
    """The commits an approval covers: the head it names, plus each head `merge` made
    afterwards by merging the base into an approved head (a `Base merged` note whose
    From is already covered). Only ticket.py writes that note."""
    heads = {field(approval["body"], "Head")}
    for c in keyword_comments(comments, KW_BASE_MERGED):
        if c["createdAt"] >= approval["createdAt"] and field(c["body"], "From") in heads:
            heads.add(field(c["body"], "Head"))
    return heads


def wants_second(ctx, pr: dict) -> bool:
    """A PR whose kind takes a second reviewer (a batch or ship PR: there one review is the only gate) needs that
    approval when project.json sets `roles.reviewer2`."""
    roles = ctx.project.get("roles")
    return isinstance(roles, dict) and bool(roles.get("reviewer2")) and pr_kind(pr.get("headRefName")).second


def is_owner_note(c: dict) -> bool:
    """The orchestrator's `Approved` quoting the owner's words (`review --owner`)."""
    return role_of(parse_signature(c["body"])) == "orchestrator" and bool(re.search(r"^Owner:\s*\S", c["body"], re.M | re.I))


def valid_approval(pr: dict, author_may_approve: bool, issues: list[dict] | None = None,
                   second: bool = False) -> dict | None:
    """The approval a merge relies on: the latest Approved, after any later
    Changes requested, for the PR's current head commit, and (unless the
    author may approve) from a role other than the PR's author's. With `second`
    (see wants_second) that holds for the `Role: reviewer2` approvals and the others
    alike, from two different reviewer identities."""
    if second:
        approved = keyword_comments(pr.get("comments"), KW_APPROVED)
        got = [valid_approval({**pr, "comments": [c for c in pr["comments"] if c not in approved
                                                  or (field(c["body"], "Role") == "reviewer2") == two]},
                              author_may_approve, issues) for two in (False, True)]
        return got[1] if all(got) and len({identity_of(parse_signature(c["body"])) for c in got}) == 2 else None
    approvals = [c for c in keyword_comments(pr.get("comments"), KW_APPROVED)
                 if author_may_approve or not is_owner_note(c)]    # the owner's words never stand in for a reviewer on a PR the orchestrator didn't open
    changes = keyword_comments(pr.get("comments"), KW_CHANGES)
    if not approvals:
        return None
    last = approvals[-1]
    if changes and changes[-1]["createdAt"] > last["createdAt"]:
        return None
    if pr.get("headRefOid") not in approved_heads(last, pr.get("comments")):
        return None
    if not author_may_approve and role_of(parse_signature(last["body"])) == pr_author_role(pr, issues):
        return None
    return last


def changes_at_head(pr: dict) -> dict | None:
    """The `Changes requested` note that is the PR's latest verdict and covers its current head (the one it names, or one
    a base merge made from it), else None. A note from before it named a head never covers one."""
    approvals = keyword_comments(pr.get("comments"), KW_APPROVED)
    changes = keyword_comments(pr.get("comments"), KW_CHANGES)
    if not changes or (approvals and approvals[-1]["createdAt"] >= changes[-1]["createdAt"]):
        return None
    head = pr.get("headRefOid")
    return changes[-1] if head and head in approved_heads(changes[-1], pr.get("comments")) else None


def covered_heads(pr: dict) -> set[str | None]:
    """The PR's current head, plus every earlier head it came from by `Base merged` notes
    (ticket.py attests the approved diff is unchanged across each)."""
    heads = {pr.get("headRefOid")}
    notes = keyword_comments(pr.get("comments"), KW_BASE_MERGED)
    grew = True
    while grew:
        grew = False
        for c in notes:
            if field(c["body"], "Head") in heads and field(c["body"], "From") not in heads:
                heads.add(field(c["body"], "From"))
                grew = True
    return heads


def head_anchor(pr: dict, handoffs: list[dict] | None = None) -> str | None:
    """When ticket.py first wrote down the PR's current head: the earliest server-stamped note that
    names it. That is a reviewer's `Approved` (Head: line) on the PR, or the implementer's `Status: done`
    `Handoff` (State: branch X @ <commit>) on the ticket the PR closes; a batch PR gets no review,
    so the handoff is its anchor. None when nothing names the head."""
    heads = {h for h in covered_heads(pr) if h}
    times = [c["createdAt"] for c in keyword_comments(pr.get("comments"), KW_APPROVED)
             if field(c["body"], "Head") in heads]
    for c in keyword_comments(handoffs, KW_HANDOFF):
        fields = handoff_fields(c["body"])
        if fields.get("Status", "").lower() != "done":
            continue                                    # a stuck handoff may name a commit never pushed
        m = re.search(r"branch\s+\S+\s+@\s+([0-9a-f]{7,40})", fields.get("State", ""))
        if m and any(h.startswith(m.group(1)) for h in heads):
            times.append(c["createdAt"])
    return min(times) if times else None


def owner_approval(pr: dict, handoffs: list[dict] | None = None, issues: list[dict] | None = None) -> dict | None:
    """An owner approval of the PR's current head: an unsigned 'Approved' line posted after the
    earliest ticket.py note that names that head (see head_anchor), or an orchestrator's Approved
    note quoting --owner. `handoffs` are the comments of the tickets the PR closes.

    The anchor is a ticket.py note, not the head commit's date: GitHub stamps the note, while a
    committer picks the commit date (and can backdate it). A push leaves no note naming the new
    head, so an older owner comment can't carry over to it. The earliest note counts, so a second
    review of the same head doesn't cancel an owner approval already given."""
    comments = pr.get("comments") or []
    changes = keyword_comments(comments, KW_CHANGES)
    anchor = head_anchor(pr, handoffs)
    for c in comments:
        if parse_signature(c.get("body")):
            continue
        if first_line(c.get("body", "")).lower() not in ("approved", "approved."):
            continue
        if not anchor or c["createdAt"] <= anchor \
                or (changes and changes[-1]["createdAt"] > c["createdAt"]):
            continue
        return c
    note = valid_approval(pr, author_may_approve=True, issues=issues)   # the orchestrator passing on the owner's words, even on its own PR
    return note if note and is_owner_note(note) else None


def pr_files(ctx, pr: dict) -> list[str]:
    """Every changed path: `gh pr diff --name-only` has no 100-file cap, unlike
    `pr view`'s files field, which can hide an owner-review file."""
    key = (pr["number"], pr.get("headRefOid"))             # read once per process: `next` asks for every PR more than once
    if key not in (seen := ctx.__dict__.setdefault("_pr_files", {})):
        try:
            out = ctx.r.run(["gh", "pr", "diff", str(pr["number"]), "--name-only"])
        except ContractError:        # GitHub refuses a diff past 20,000 lines or 300 files; the files list pages instead
            out = ctx.r.run(["gh", "api", "--paginate", f"repos/{{owner}}/{{repo}}/pulls/{pr['number']}/files",
                             "--jq", ".[].filename"])
        seen[key] = [line.strip() for line in out.splitlines() if line.strip()]
    return seen[key]


def pr_conflicts(ctx, pr: dict) -> bool:
    """Does GitHub say the PR conflicts with its base? Read from GitHub (the copy's PR list lacks `mergeable`), once per PR and head
    until the copy is read again; `UNKNOWN`, GitHub still working it out, isn't a conflict."""
    key = (pr["number"], pr.get("headRefOid"))
    if key not in (seen := ctx.__dict__.setdefault("_conflicts", {})):
        seen[key] = (ctx.r.json(["gh", "pr", "view", str(pr["number"]), "--json", "mergeable"]) or {}).get("mergeable") == "CONFLICTING"
    return seen[key]


def owner_gate(ctx, pr: dict, files: list[str] | None = None) -> tuple[list[str], list[str], bool]:
    """Owner-review files and whether the head is approved for them. Only a PR into main is gated: the owner
    clears the rest at the start (the spec's `## Owner clearances`) or at the ship."""
    if pr.get("baseRefName", ctx.main) != ctx.main:
        return [], [], True
    matched, manifests = review_file_groups(ctx, pr_files(ctx, pr) if files is None else files)
    if not (matched or manifests):
        return matched, manifests, True
    issues = closing_issues(ctx, pr)                    # a ticket GitHub can't find: its anchor is simply missing
    handoffs = [c for i in issues for c in i["comments"]]
    return matched, manifests, bool(owner_approval(pr, handoffs, issues))


def owner_gate_refusal(n: int, matched: list[str], manifests: list[str]) -> str:
    """Where the owner, not an agent, must supply an approval."""
    names = ", ".join(sorted(set(matched + manifests)))
    return (f"PR #{n} changes owner-review files ({names}): ask the owner to approve it on GitHub "
            "(a comment `Approved` on the PR page: after the reviewer's Approved for its current head, or, in a "
            "batch, where there is no review, after the implementer's done handoff naming that head), "
            "or record their words with "
            "`ticket.py review <pr> approved --head <sha> --owner '<their words>'` as the orchestrator.")

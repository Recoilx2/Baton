#!/usr/bin/env python3
"""ticket.py: the GitHub contract as one command.

Every label change, claim, handoff, review, merge and close goes through this
script, so every harness does them the same way. Standard library only; it
shells out to `gh` and `git`. Run `ticket.py -h` for the commands.

Signature: pass --as "<role>" or set AGENT_SIGNATURE (role may carry an
instance tag, implementer#2, for parallel sub-agents). Old long signatures
("<role> · <harness> · <model>") still parse; writing uses the role alone.
Role: orchestrator or implementer. Roles aren't tied to harnesses: which
harness and model plays a role is recorded in project.json's `roles` table.
Every command checks everything first and writes only when all checks pass.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mirror  # noqa: E402  (the disposable local tracker copy)

# --------------------------------------------------------------------------
# Data: templates and keywords
# --------------------------------------------------------------------------

TYPES = {
    "slice": ["What to build", "Behaviour", "Approach constraints", "Verify",
              "Acceptance criteria", "Out of scope"],
    "bug": ["Effect", "Reproduce", "Expected vs actual", "Evidence",
            "Where found", "Root cause", "Acceptance criteria", "Out of scope"],
    "decision": ["The decision", "Options", "Recommendation", "What it blocks",
                 "Door check", "Acceptance criteria", "Out of scope"],
    "spec": ["Problem Statement", "Solution", "User Stories",
             "Implementation Decisions", "Testing Decisions", "Children",
             "Acceptance criteria", "Out of scope"],
    "cleanup": ["What and why", "Exact targets", "Safety",
                "Acceptance criteria", "Out of scope"],
    "fix": ["What and why", "Verify", "Acceptance criteria", "Out of scope"],
    "research": ["Question", "Why it matters", "Sources", "Output", "Time box",
                 "Acceptance criteria", "Out of scope"],
}
# Sections that may hold a fixed "not yet" phrase when a ticket is filed.
ALLOWED_PENDING = {
    ("bug", "root cause"): "pending diagnosis.",
    ("spec", "children"): "pending to-tickets.",
}
CLOSE_ON_MAIN = {"slice", "bug", "cleanup", "fix"}
UNCLAIMABLE = {"spec", "decision"}           # the owner answers decisions
PR_HEADINGS = ["Summary", "Evidence", "Merge Danger"]
HANDOFF_FIELDS = ["Status", "Effect", "Did", "State", "Proof", "Decisions",
                  "Left", "Next", "Questions"]
HANDOFF_LABEL = {"done": "needs-review", "partial": "ready-for-agent",
                 "stuck": "needs-info"}
# What counts as naming a proof in an acceptance criterion: a `command`, or a
# test or probe. Decisions are proved by the owner's answer; research by findings.
PROOF = re.compile(r"`|\b(tests?|probes?|ci|pytest|unittest)\b", re.I)
PROOF_BY_TYPE = {"decision": re.compile(r"\b(answer|comment)\b", re.I),
                 "research": re.compile(r"\b(findings|link)\b", re.I)}
PLACEHOLDER = re.compile(r"^\s*[-*]?\s*(TBD|TODO)\s*[:.…]*\s*$|^\s*[-*]?\s*<[^>\n]+>\s*$", re.M | re.I)
INLINE_PLACEHOLDER = re.compile(r"<[^>\n]+>")
# `— implementer#2`, or the pre-6.0 long form `— implementer#2 · <harness> · <model>`,
# whose tail is ignored. Only a role starts a signature, so an em-dash line in prose isn't one.
SIG_LINE = re.compile(r"^\s*—\s*(?P<sig>(?:orchestrator|implementer)(?:#[A-Za-z0-9_-]+)?(?:\s·\s[^\n]+?)?)\s*$", re.M)

KW_CLAIMED, KW_RELEASED = "Claimed", "Claim released"
KW_RETRACTED = "Claim retracted"   # a claimant that lost a claim race withdraws its own claim
KW_HANDOFF, KW_REVIEWING = "Handoff", "Reviewing"
KW_APPROVED, KW_CHANGES = "Approved", "Changes requested"
KW_BATCH, KW_BATCH_END = "Batch", "Batch ended"
KW_LANDED, KW_TRIED = "Landed", "Tried"
TRIED_LIMIT = 3
FAILURE_LADDER_DOC = "docs/agents/steps/failure-ladder.md"
KW_CLEANUP = "Cleanup"
KW_INTEGRATION, KW_DECIDED, KW_LADDER = "Integration", "Decided", "Ladder"
KW_SURVEY = "Survey"
KW_HOUSEKEEPING, KW_RETRO, KW_SHIPPED = "Housekeeping", "Retro", "Shipped"
KW_BASE_MERGED = "Base merged"      # ticket.py merged the base into a PR branch; the approval carries over
KW_PAID_RUN = "Paid run"            # ticket.py ran an owner-approved paid run; one per approval
# Keywords only ticket.py writes, and who may write the free-form notes.
RESERVED = {KW_CLAIMED, KW_RELEASED, KW_RETRACTED, KW_HANDOFF, KW_REVIEWING, KW_APPROVED, KW_CHANGES,
            KW_BATCH, KW_BATCH_END, KW_LANDED, KW_TRIED, KW_INTEGRATION, KW_BASE_MERGED, KW_PAID_RUN, "Completed",
            "Closed", "Ready", "Status", "Filed", "Blocked", "Resolved"}
NOTE_KEYWORDS = {"Note": "any", "Resolution": "any", "Batch report": "implementer",
                 KW_LADDER: "implementer", "Report": "orchestrator", KW_DECIDED: "orchestrator",
                 KW_HOUSEKEEPING: "orchestrator", KW_RETRO: "orchestrator", KW_SHIPPED: "orchestrator",
                 KW_CLEANUP: "orchestrator", KW_SURVEY: "orchestrator"}
# Ticket-size limits from project.json, used when linting without a project (offline, audit).
DEFAULT_TICKET_LIMITS = {"acceptance_criteria": 8, "touches": 10}
AGGREGATE_PREFIXES = ("spec/", "batch/")    # branches made of already-handled tickets
SETUP_PREFIX = "setup/"                     # setup and sync PRs: no ticket; the install PR the owner merges
OWNER_STATES = {"needs-info", "ready-for-human"}  # entering one notifies the owner
# Dependency manifests are owner-review files even when owner_review_paths is empty.
DEPENDENCY_MANIFESTS = ("package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock",
                        "requirements*.txt", "pyproject.toml", "poetry.lock", "Pipfile*",
                        "go.mod", "go.sum", "Cargo.toml", "Cargo.lock", "Gemfile*",
                        "composer.json", "*.csproj", "pom.xml", "build.gradle*")
COMMENT_URL = re.compile(r"#(?:issuecomment|discussion_r|pullrequestreview)-\d+")
LIST_COMMENTS_CAP = 100       # a gh list's `--json comments` holds at most the last 100
TEST_NAME_PATTERNS = ("test_*", "*_test.*", "*.test.*", "*.spec.*")
TEST_PATH_PARTS = {"test", "tests", "spec", "__tests__"}


class ContractError(Exception):
    """A contract rule refused the action. The message says which and why."""


# --------------------------------------------------------------------------
# Pure helpers (unit-tested; no I/O)
# --------------------------------------------------------------------------

def strip_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def parse_body(text: str) -> dict:
    """Split an issue body into header lines and `## ` sections."""
    text = strip_comments(text or "")
    head, sections, current = [], {}, None
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            current = m.group(1).strip().lower()
            sections[current] = []
        elif current is None:
            head.append(line)
        else:
            sections[current].append(line)
    header = {}
    for line in head:
        m = re.match(r"^\s*(Type|Part of|Blocked by|Door)\s*:\s*(.*?)\s*$", line, re.I)
        if m:
            header[m.group(1).lower()] = m.group(2)
    return {"header": header,
            "sections": {k: "\n".join(v).strip() for k, v in sections.items()}}


def ticket_type(text: str) -> str | None:
    t = parse_body(text)["header"].get("type")
    return t.strip().lower() if t else None


def parent_of(text: str) -> int | None:
    m = re.fullmatch(r"#(\d+)", (parse_body(text)["header"].get("part of") or "").strip())
    return int(m.group(1)) if m else None


def add_blocker_line(body: str, by: int) -> str:
    """The body with `#<by>` on its header `Blocked by:` line: `none` is replaced,
    existing entries kept. Unchanged if there's no such line or it already names it."""
    cut = re.search(r"^##\s", body or "", re.M)
    limit = cut.start() if cut else len(body or "")
    comments = [m.span() for m in re.finditer(r"<!--.*?-->", body or "", re.S)]
    for m in re.finditer(r"^([ \t]*Blocked by[ \t]*:[ \t]*)(.*?)[ \t]*$", body or "", re.I | re.M):
        if m.start() >= limit or any(a <= m.start() < b for a, b in comments):
            continue
        if f"#{by}" in re.findall(r"#\d+\b", m.group(2)):
            return body
        value = f"#{by}" if re.fullmatch(r"none", m.group(2), re.I) or not m.group(2) else f"{m.group(2)}, #{by}"
        return body[:m.start()] + m.group(1) + value + body[m.end():]
    return body


def add_child_line(body: str, child: int, title: str) -> str:
    """The spec body with `- #<child> <title>` in its `## Children` section.

    The first child replaces the 'Pending to-tickets.' line; later ones append
    after the existing entries. A child already listed leaves the body alone,
    so a retried filing never lists it twice."""
    m = re.search(r"^##[ \t]+Children[ \t]*$", body or "", re.I | re.M)
    if not m:
        return body
    nxt = re.search(r"^##[ \t]", body[m.end():], re.M)
    end = m.end() + nxt.start() if nxt else len(body)
    section = body[m.start():end]
    if re.search(rf"^[ \t]*(?:[-*][ \t]*)?#{child}\b", section, re.M):
        return body
    lines = section.split("\n")
    placeholder = re.compile(r"^[ \t]*Pending to-tickets\.[ \t]*$", re.I)
    for i, line in enumerate(lines):
        if placeholder.match(line):
            lines[i] = f"- #{child} {title}"
            break
    else:
        insert = 1
        for i in range(len(lines) - 1, 0, -1):
            if lines[i].strip():
                insert = i + 1
                break
        lines.insert(insert, f"- #{child} {title}")
    return body[:m.start()] + "\n".join(lines) + body[end:]


def blocked_by_line(text: str) -> list[int]:
    return [int(n) for n in re.findall(r"#(\d+)", parse_body(text)["header"].get("blocked by") or "")]


def door_field(text: str) -> str:
    """The decision's stated door: 'one-way' (owner) or 'two-way' (orchestrator)."""
    return (parse_body(text)["header"].get("door") or "").strip().lower()


def one_way_ticks(text: str) -> list[str]:
    """Ticked boxes in a decision's Door check list; any one makes the door one-way."""
    section = parse_body(text)["sections"].get("door check", "")
    return [l for l in section.splitlines() if re.match(r"^\s*-\s*\[[xX]\]", l)]


def decision_note_problems(text: str) -> list[str]:
    """A two-way decision's note must say the choice, its evidence and how to undo it."""
    return [f"Decided note needs '{name}: ...'" for name in ("Choice", "Evidence", "Undo")
            if not re.search(rf"^\s*{name}:\s*\S", text or "", re.M | re.I)]


def touch_entries(text: str) -> list[str]:
    """Every entry in a ticket's optional `## Touches` section, duplicates included.

    The size lint counts entries, not distinct modules: listing one file ten
    times is still ten lines a reader has to keep in their head."""
    body = parse_body(text)["sections"].get("touches", "")
    items = (re.sub(r"^[-*]\s*", "", p.strip()).strip("` ").lower()
             for line in body.splitlines() for p in line.split(","))
    return [i for i in items if i and i != "none"]


def touches_of(text: str) -> set[str]:
    """Distinct entries in a ticket's optional `## Touches` section (modules or shared files)."""
    return set(touch_entries(text))


def touch_clashes(tickets: dict[int, str]) -> list[tuple[int, int, set[str]]]:
    """Pairs of tickets sharing a Touches entry with no blocking path (by their
    `Blocked by` lines) between them; those could run in parallel and collide."""
    edges = {n: set(blocked_by_line(b)) for n, b in tickets.items()}

    def gated(a: int, b: int) -> bool:          # does a wait on b, directly or not?
        seen, todo = set(), [a]
        while todo:
            for x in edges.get(todo.pop(), ()):
                if x == b:
                    return True
                if x not in seen:
                    seen.add(x)
                    todo.append(x)
        return False

    touches = {n: touches_of(b) for n, b in tickets.items()}
    ns = sorted(tickets)
    return [(a, b, touches[a] & touches[b]) for i, a in enumerate(ns) for b in ns[i + 1:]
            if touches[a] & touches[b] and not gated(a, b) and not gated(b, a)]


def lint_ticket(text: str, limits: dict | None = None) -> list[str]:
    """Problems with a ticket body; empty list means it matches its template.

    `limits` is project.json's ticket_limits; offline callers get the defaults.
    Sizing is observable, so a model never has to judge what fits one session."""
    parsed = parse_body(text)
    header, sections, problems = parsed["header"], parsed["sections"], []
    ttype = (header.get("type") or "").strip().lower()
    if ttype not in TYPES:
        return [f"Type line missing or unknown (expected one of: {', '.join(TYPES)})"]
    part_of = header.get("part of")
    if part_of is None:
        problems.append("Part of line missing (use '#<n>' or 'none')")
    elif not re.fullmatch(r"(#\d+|none)", part_of.strip(), re.I):
        problems.append(f"Part of must be '#<n>' or 'none', got '{part_of}'")
    blocked = header.get("blocked by")
    if blocked is None:
        problems.append("Blocked by line missing (use 'none' or '#<n>, #<n>')")
    elif not re.match(r"^(none|#\d+(\s*,\s*#\d+)*)\b", blocked.strip(), re.I):
        problems.append(f"Blocked by must start with 'none' or '#<n>', got '{blocked}'")
    if ttype == "decision":
        door = door_field(text)
        if not door:
            problems.append("Decision needs 'Door: one-way' or 'Door: two-way'")
        elif door not in ("one-way", "two-way"):
            problems.append(f"Door must be 'one-way' or 'two-way', got '{door}'")
        ticks = one_way_ticks(text)
        if ticks and door == "two-way":
            problems.append(f"Door is two-way but {len(ticks)} one-way box(es) are ticked; "
                            "tick none or set 'Door: one-way'")
    for name in TYPES[ttype]:
        key = name.lower()
        if key not in sections:
            problems.append(f"Section missing: ## {name}")
            continue
        body = sections[key]
        pending = ALLOWED_PENDING.get((ttype, key))
        if pending and body.strip().lower() == pending:
            continue
        if not body:
            problems.append(f"Section empty: ## {name}")
        elif PLACEHOLDER.search(body):
            problems.append(f"Section has a placeholder (a TBD/TODO line or <...>): ## {name}")
    criteria = sections.get("acceptance criteria", "")
    items = [l for l in criteria.splitlines() if re.match(r"^\s*-\s*\[[ xX]\]", l)]
    if "acceptance criteria" in sections and not items:
        problems.append("Acceptance criteria has no '- [ ]' items")
    extra = PROOF_BY_TYPE.get(ttype)
    for item in items:
        if not (PROOF.search(item) or (extra and extra.search(item))):
            problems.append(f"Criterion names no proof (a `command`, test or probe): {item.strip()}")
    if ttype in ("slice", "bug"):
        lim = limits or DEFAULT_TICKET_LIMITS
        max_criteria = int(lim.get("acceptance_criteria", DEFAULT_TICKET_LIMITS["acceptance_criteria"]))
        if len(items) > max_criteria:
            problems.append(f"{len(items)} acceptance criteria (max {max_criteria}); "
                            "split the ticket into thinner slices")
        max_touches = int(lim.get("touches", DEFAULT_TICKET_LIMITS["touches"]))
        entries = touch_entries(text)
        if len(entries) > max_touches:
            problems.append(f"{len(entries)} Touches entries (max {max_touches}); "
                            "split the ticket into thinner slices")
    return problems


def is_aggregate(head: str | None) -> bool:
    return bool(head) and head.startswith(AGGREGATE_PREFIXES)


def path_matches(path: str, pattern: str) -> bool:
    """A glob matches the path or its file name, so 'package.json' catches a
    manifest in a subdirectory without listing every directory."""
    return fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(path.rsplit("/", 1)[-1], pattern)


def is_test_path(path: str) -> bool:
    """A test path has a test directory segment or a test-shaped file name. A
    bare 'test' inside a word (latest.md, attestation.py) proves nothing."""
    parts = [p for p in re.split(r"[/\\]", path.strip()) if p]
    if any(p.lower() in TEST_PATH_PARTS for p in parts):
        return True
    name = parts[-1].lower() if parts else ""
    return any(fnmatch.fnmatchcase(name, pat) for pat in TEST_NAME_PATTERNS)


def review_file_groups(ctx, files: list[str]) -> tuple[list[str], list[str]]:
    """(owner-path matches, dependency manifests) among a PR's changed files.
    Manifests are returned apart, but merge treats both groups as owner-review."""
    patterns = [p for p in (ctx.project.get("owner_review_paths") or []) if isinstance(p, str)]
    matched = [f for f in files if any(path_matches(f, p) for p in patterns)]
    manifests = [f for f in files if any(path_matches(f, p) for p in DEPENDENCY_MANIFESTS)]
    return sorted(set(matched)), sorted(set(manifests))


def lint_pr(text: str, head: str | None = None, files: list[str] | None = None) -> list[str]:
    """PR body problems. A PR of one ticket must close it; an aggregate
    (spec/* or batch/* head) names its spec with 'Part of'. A manifest change
    lists its new dependencies, with registry URLs, under '## Dependencies'."""
    if (head or "").startswith(SETUP_PREFIX):       # setup and sync PRs carry no ticket
        return []
    text = strip_comments(text or "")
    problems = []
    if is_aggregate(head):
        if not re.search(r"^\s*Part of\s+#\d+", text, re.M | re.I):
            problems.append("An integration or batch PR needs 'Part of #<spec>'")
    elif not re.search(r"^\s*Closes\s+#\d+", text, re.M | re.I):
        problems.append("PR body needs 'Closes #<n>' (and 'Part of #<parent>')")
    probes = re.search(r"^\s*Probes:\s*(.+)$", text, re.M | re.I)
    if not probes or INLINE_PLACEHOLDER.search(probes.group(1)) or \
            not re.search(r"\b(green|red)\b", probes.group(1), re.I):
        problems.append("PR body needs a filled-in 'Probes: <command> green|red' line")
    sections = parse_body(text)["sections"]
    for h in PR_HEADINGS:
        body = sections.get(h.lower())
        if body is None:
            problems.append(f"PR body section missing: ## {h}")
        elif not SIG_LINE.sub("", body).strip():
            problems.append(f"PR body section empty: ## {h}")
    if any(path_matches(f, p) for f in files or [] for p in DEPENDENCY_MANIFESTS):
        deps = sections.get("dependencies", "")
        entries = [l.strip() for l in deps.splitlines()
                   if l.strip() and not SIG_LINE.match(l)]
        if not entries:
            problems.append("PR body needs a filled-in '## Dependencies' section for a manifest change")
        elif not all(re.search(r"https?://\S+", e) for e in entries):
            problems.append("Each line in '## Dependencies' needs the new dependency's registry URL")
    sig = parse_signature(text)
    if not sig or INLINE_PLACEHOLDER.search(sig):
        problems.append("PR body needs a signature line: — <role>")
    return problems


def handoff_fields(text: str) -> dict:
    fields = {}
    for m in re.finditer(r"^\s*\*\*(?P<k>[A-Za-z ]+):\*\*\s*(?P<v>.*)$", text or "", re.M):
        fields[m.group("k").strip()] = m.group("v").strip()
    return fields


def lint_handoff(text: str) -> list[str]:
    fields, problems = handoff_fields(strip_comments(text)), []
    for f in HANDOFF_FIELDS:
        if not fields.get(f):
            problems.append(f"Handoff field missing or empty: **{f}:**")
        elif INLINE_PLACEHOLDER.search(fields[f]):
            problems.append(f"Handoff field still has a <placeholder>: **{f}:**")
    status = fields.get("Status", "").lower()
    if status and status not in HANDOFF_LABEL:
        problems.append(f"Status must be one of done, partial, stuck; got '{status}'")
    return problems


def parse_signature(body: str) -> str | None:
    found = SIG_LINE.findall(body or "")
    return found[-1].strip() if found else None


IDENTITY = re.compile(r"^(orchestrator|implementer)(#[A-Za-z0-9_-]+)?$")


def identity_of(sig: str | None) -> str | None:
    """Who signed, exactly: the first part, with any instance tag ('implementer#2').

    New signatures have only this part; old long ones keep it before the first
    ' · ', so both forms read the same way."""
    return sig.split(" · ", 1)[0].strip() if sig else None


def role_of(sig: str | None) -> str | None:
    """The actor a signature speaks for: its role, without any instance tag.
    Every role check (review independence, who may merge) uses this."""
    ident = identity_of(sig)
    return ident.split("#", 1)[0] if ident else None


def first_line(body: str) -> str:
    for line in (body or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def keyword_comments(comments: list[dict], keyword: str, by: str | None = None) -> list[dict]:
    """Signed comments whose first line is exactly `keyword`, oldest first.
    With `by`, only those signed by that role."""
    out = []
    for c in comments or []:
        sig = parse_signature(c.get("body"))
        if first_line(c.get("body", "")) == keyword and sig and (by is None or role_of(sig) == by):
            out.append(c)
    return sorted(out, key=lambda c: c.get("createdAt", ""))


def field(body: str, name: str) -> str | None:
    m = re.search(rf"^{re.escape(name)}:\s*(\S+)", body or "", re.M)
    return m.group(1) if m else None


def live_claims(comments: list[dict]) -> list[dict]:
    """Claimed comments, oldest first, minus those their own claimant retracted."""
    gone = {(identity_of(parse_signature(c["body"])), field(c["body"], "Claim"))
            for c in keyword_comments(comments, KW_RETRACTED)}
    return [c for c in keyword_comments(comments, KW_CLAIMED)
            if (identity_of(parse_signature(c["body"])), c["createdAt"]) not in gone]


def claim_window(comments: list[dict]) -> list[dict]:
    """Live claims after the last release, handoff or orchestrator Status note.
    The race check and the holder check share this window so they name the same
    winner. A claimant's own `set needs-info` Status note keeps its claim: it
    must still be able to hand off 'stuck' while the owner answers."""
    ends = [c["createdAt"] for kw in (KW_RELEASED, KW_HANDOFF) for c in keyword_comments(comments, kw)]
    ends += [c["createdAt"] for c in keyword_comments(comments, "Status", by="orchestrator")]
    return [c for c in live_claims(comments) if not ends or c["createdAt"] > max(ends)]


def claim_race_loser(comments: list[dict], me: str) -> tuple[dict, dict] | None:
    """(my claim, the earlier claim by someone else) when two claimants raced:
    both claims sit after the last release, handoff or status change, and
    theirs came first. None when mine is first or there is no claim of mine."""
    window = claim_window(comments)
    mine = [c for c in window if identity_of(parse_signature(c["body"])) == me]
    if not mine:
        return None
    for c in window[:window.index(mine[-1])]:
        if identity_of(parse_signature(c["body"])) != me:
            return mine[-1], c
    return None


def active_claim(comments: list[dict]) -> dict | None:
    """The earliest live claim in the current window: if two agents raced, the
    first claimant holds the ticket even when the loser never retracted.

    A release, handoff or orchestrator Status note ends the window, so the
    ticket can be claimed again after changes are requested or a stuck
    ticket is resumed.
    """
    claims = claim_window(comments)
    return claims[0] if claims else None


def claimed_branch(comments: list[dict]) -> str | None:
    """The branch an earlier Claimed note named, so a rename keeps its work."""
    return next((b for c in keyword_comments(comments, KW_CLAIMED)
                 if (b := field(c["body"], "Branch"))), None)


def active_batch(comments: list[dict], orchestrator: str | None = None) -> str | None:
    """Target branch of the latest Batch comment (signed by the orchestrator,
    if named) not followed by Batch ended."""
    starts = keyword_comments(comments, KW_BATCH, by=orchestrator)
    ends = keyword_comments(comments, KW_BATCH_END, by=orchestrator)
    if not starts or (ends and ends[-1]["createdAt"] > starts[-1]["createdAt"]):
        return None
    return field(starts[-1]["body"], "Target")


def batch_target_before(comments: list[dict], orchestrator: str | None, at: str) -> set[str]:
    """Every batch target the orchestrator set on this ticket before `at`."""
    return {field(c["body"], "Target") for c in keyword_comments(comments, KW_BATCH, by=orchestrator)
            if c["createdAt"] <= at} - {None}


def ended_batch_targets(comments: list[dict], orchestrator: str | None) -> set[str]:
    """Batch targets whose Batch ended was posted after the start: a run that
    may still need its PR (the comment used to come before `gh pr create`)."""
    ends = keyword_comments(comments, KW_BATCH_END, by=orchestrator)
    return {field(c["body"], "Target") for c in keyword_comments(comments, KW_BATCH, by=orchestrator)
            if field(c["body"], "Target") and any(e["createdAt"] > c["createdAt"] for e in ends)}


def batch_pr_heads(ctx) -> set[str]:
    """Branches that already have a PR, so a retry doesn't open a second one."""
    prs = ctx.mirror_or_gh(lambda m: m.prs("all", limit=300),
                           ["gh", "pr", "list", "--state", "all", "--limit", "300", "--json", "headRefName"])
    return {p["headRefName"] for p in prs}


def batch_branch_has_commits(ctx, head: str, base: str) -> bool:
    """GitHub refuses a PR whose head has no commit beyond its base: an empty batch."""
    ctx.r.run(["git", "fetch", "--quiet", "origin", base, head], check=False)
    code, out, err = ctx.r.run_result(["git", "rev-list", "--count", f"origin/{base}..origin/{head}"])
    if code or not out.strip().isdigit():
        raise ContractError(f"Can't tell whether {head} has commits beyond {base}: "
                            f"{err.strip() or out.strip()}")
    return int(out.strip()) > 0


def integration_branch(comments: list[dict]) -> str | None:
    found = keyword_comments(comments, KW_INTEGRATION)
    return field(found[-1]["body"], "Branch") if found else None


def format_comment(keyword: str, body: str, sig: str) -> str:
    parts = [keyword]
    if body and body.strip():
        parts.append(body.strip())
    parts.append(f"— {sig}")
    return "\n\n".join(parts)


def label_names(labels) -> list[str]:
    return [l["name"] if isinstance(l, dict) else l for l in labels or []]


def is_wayfinder(labels) -> bool:
    return any(n.startswith("wayfinder:") for n in label_names(labels))


def status_of(labels, cfg: dict) -> list[str]:
    statuses = {s["name"] for s in cfg["status"]}
    return [l for l in label_names(labels) if l in statuses]


def label_problems(labels, cfg: dict, state: str = "OPEN", require_status: bool = True) -> list[str]:
    names = label_names(labels)
    statuses = status_of(names, cfg)
    problems = []
    if any(n.startswith(p) for n in names for p in cfg.get("exempt_prefixes", [])):
        return problems
    if "spec" in names:
        if statuses:
            problems.append(f"A spec carries 'spec' only, not {statuses}")
        return problems
    if len(statuses) > 1:
        problems.append(f"More than one status label: {statuses}")
    if require_status and state == "OPEN" and not statuses and "needs-triage" not in names and "wontfix" not in names:
        problems.append("No status label (use needs-triage if it isn't triaged yet)")
    if statuses and "needs-triage" in names:
        problems.append("needs-triage means 'no status yet' but a status is set")
    return problems


def allowed(src: str, dst: str, cfg: dict) -> bool:
    return dst in cfg["transitions"].get(src, [])


def worktree_path(repo_top: Path, branch: str) -> Path:
    """<workspace>/.worktrees/<repo>/<branch, slashes as dashes>, also when
    called from inside one of the repo's worktrees."""
    top = Path(repo_top).resolve()
    if top.parent.parent.name == ".worktrees":      # <ws>/.worktrees/<repo>/<branch>
        ws, repo = top.parent.parent.parent, top.parent.name
    else:
        ws, repo = top.parent, top.name
    return ws / ".worktrees" / repo / branch.replace("/", "-")


def closing_refs(pr_body: str) -> list[int]:
    return [int(n) for n in re.findall(r"^\s*Closes\s+#(\d+)", pr_body or "", re.M | re.I)]


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40]


def now() -> dt.datetime:
    """The current time; tests replace this to drive the clock."""
    return dt.datetime.now(dt.timezone.utc)


def to_time(iso: str) -> dt.datetime:
    """Parse ISO times from GitHub (Z) and git (%cI, any offset) to aware UTC."""
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(dt.timezone.utc)


def hours_since(iso: str, at: dt.datetime | None = None) -> float:
    return ((at or now()) - to_time(iso)).total_seconds() / 3600


def pr_author_role(pr: dict) -> str | None:
    return role_of(parse_signature(pr.get("body", "")))


def approved_heads(approval: dict, comments: list[dict] | None) -> set[str | None]:
    """The commits an approval covers: the head it names, plus each head `merge` made
    afterwards by merging the base into an approved head (a `Base merged` note whose
    From is already covered). Only ticket.py writes that note."""
    heads = {field(approval["body"], "Head")}
    for c in keyword_comments(comments, KW_BASE_MERGED):
        if c["createdAt"] >= approval["createdAt"] and field(c["body"], "From") in heads:
            heads.add(field(c["body"], "Head"))
    return heads


def valid_approval(pr: dict, author_may_approve: bool) -> dict | None:
    """The approval a merge relies on: the latest Approved, after any later
    Changes requested, for the PR's current head commit, and (unless the
    author may approve) from a role other than the PR's author's."""
    approvals = keyword_comments(pr.get("comments"), KW_APPROVED)
    changes = keyword_comments(pr.get("comments"), KW_CHANGES)
    if not approvals:
        return None
    last = approvals[-1]
    if changes and changes[-1]["createdAt"] > last["createdAt"]:
        return None
    if pr.get("headRefOid") not in approved_heads(last, pr.get("comments")):
        return None
    if not author_may_approve and role_of(parse_signature(last["body"])) == pr_author_role(pr):
        return None
    return last


def pr_head_time(ctx, pr: dict) -> str:
    """When the PR's current head was committed, so an owner approval must follow it.

    A failed read refuses: returning '' here would skip the time check and let
    an approval from before the head count as one after it.
    """
    sha = pr.get("headRefOid") or ""
    if not sha:
        raise ContractError("couldn't read the head commit's time; retry")
    try:
        at = ctx.r.run(["gh", "api", f"repos/{ctx.repo()}/commits/{sha}",
                        "--jq", ".commit.committer.date"]).strip()
    except (ContractError, KeyError, TypeError) as e:
        raise ContractError("couldn't read the head commit's time; retry") from e
    if not at:
        raise ContractError("couldn't read the head commit's time; retry")
    return at


def owner_approval(pr: dict, head_at: str = "") -> dict | None:
    """An owner approval of the PR's current head: an unsigned 'Approved' line
    posted after that commit, or an orchestrator's Approved note quoting --owner."""
    comments = pr.get("comments") or []
    changes = keyword_comments(comments, KW_CHANGES)
    for c in comments:
        if parse_signature(c.get("body")):
            continue
        if first_line(c.get("body", "")).lower() not in ("approved", "approved."):
            continue
        if (head_at and c["createdAt"] <= head_at) or changes and changes[-1]["createdAt"] > c["createdAt"]:
            continue
        return c
    note = valid_approval(pr, author_may_approve=False)
    if not note or role_of(parse_signature(note["body"])) != "orchestrator":
        return None
    return note if re.search(r"^Owner:\s*\S", note["body"], re.M | re.I) else None


def pr_files(ctx, pr: dict) -> list[str]:
    """Every changed path: `gh pr diff --name-only` has no 100-file cap, unlike
    `pr view`'s files field, which can hide an owner-review file."""
    out = ctx.r.run(["gh", "pr", "diff", str(pr["number"]), "--name-only"])
    return [line.strip() for line in out.splitlines() if line.strip()]


def owner_gate(ctx, pr: dict) -> tuple[list[str], list[str], bool]:
    """Owner-review files and whether the head is approved for them. Used by
    merge and by `next`, so a PR the merge would refuse is never offered."""
    matched, manifests = review_file_groups(ctx, pr_files(ctx, pr))
    if not (matched or manifests):
        return matched, manifests, True
    return matched, manifests, bool(owner_approval(pr, pr_head_time(ctx, pr)))


def owner_gate_refusal(n: int, matched: list[str], manifests: list[str]) -> str:
    """Where the owner, not an agent, must supply an approval."""
    names = ", ".join(sorted(set(matched + manifests)))
    return (f"PR #{n} changes owner-review files ({names}): ask the owner to approve it on GitHub "
            "(a comment `Approved` on the PR page), or record their words with "
            "`ticket.py review <pr> approved --head <sha> --owner '<their words>'` as the orchestrator.")


def probes_green(pr_body: str) -> bool:
    m = re.search(r"^\s*Probes:\s*(.+)$", pr_body or "", re.M | re.I)
    return bool(m and re.search(r"\bgreen\b", m.group(1), re.I) and not re.search(r"\bred\b", m.group(1), re.I))


# --------------------------------------------------------------------------
# I/O: running gh and git
# --------------------------------------------------------------------------

class Runner:
    """Runs gh and git. With dry_run, write commands are printed, not run."""

    def __init__(self, cwd: Path, dry_run: bool = False):
        self.cwd, self.dry_run = cwd, dry_run

    def run_result(self, args: list[str], input: str | None = None,
                   env_extra: dict | None = None) -> tuple[int, str, str]:
        """Run a command without raising, returning (exit code, stdout, stderr).
        Some checks need the failure detail that `run` turns into an exception."""
        env = {**os.environ, "TICKET_CONTRACT_CALL": "1", **(env_extra or {})}   # env_extra may override
        r = subprocess.run(args, cwd=self.cwd, encoding="utf-8", errors="replace",
                           capture_output=True, input=input, env=env)
        return r.returncode, r.stdout, r.stderr

    def run(self, args: list[str], write: bool = False, check: bool = True,
            input: str | None = None, env_extra: dict[str, str] | None = None) -> str:
        if write and self.dry_run:
            print("DRY-RUN:", shlex.join(args))
            return ""
        code, out, err = self.run_result(args, input, env_extra)
        if check and code != 0:
            raise ContractError(f"`{shlex.join(args[:3])} …` failed: {err.strip() or out.strip()}")
        return out

    def json(self, args: list[str]):
        out = self.run(args)
        return json.loads(out) if out.strip() else None

    def ok(self, args: list[str]) -> bool:
        return subprocess.run(args, cwd=self.cwd, capture_output=True).returncode == 0


class Ctx:
    def __init__(self, root: Path, runner: Runner, sig: str | None):
        self.root, self.r, self.sig = root, runner, sig
        self.labels = json.loads((root / "docs/agents/labels.json").read_text())
        pj = root / "docs/agents/project.json"
        self.project = json.loads(pj.read_text()) if pj.exists() else {}

    # identity -------------------------------------------------------------
    def need_sig(self) -> str:
        """The identity to write: old long signatures are stripped to the role, not re-signed verbatim."""
        sig = identity_of(self.sig) or ""
        if not IDENTITY.match(sig):
            raise ContractError('Signature needed: --as "<role>" (role: orchestrator or implementer, '
                                'optionally tagged: implementer#2) or AGENT_SIGNATURE; '
                                'e.g. --as implementer#2, written as — implementer#2')
        return sig

    def harness(self) -> str:
        """Who is acting, for "same actor?" checks: the role."""
        return role_of(self.need_sig())

    def role(self) -> str:
        return role_of(self.need_sig())

    def identity(self) -> str:
        """Role plus instance tag: who holds a claim (parallel implementers differ by tag)."""
        return identity_of(self.need_sig())

    def need_role(self, role: str, what: str):
        if self.role() != role:
            raise ContractError(f"Only the {role} may {what}")

    def mirror_enabled(self) -> bool:
        """project.json's `mirror` is on by default; BATON_MIRROR=0 is the escape hatch."""
        return (self.project.get("mirror", True) is not False
                and os.environ.get("BATON_MIRROR", "1") != "0")

    def tracker(self):
        """The local tracker copy, synced once per process. None means read
        GitHub directly: switched off, or a failed sync (never fail on a cache)."""
        if hasattr(self, "_tracker"):
            return self._tracker
        self._tracker = None
        if self.mirror_enabled():
            try:
                self._tracker = mirror.sync(self.r, self.repo(), root=self.root)
            except (mirror.MirrorError, ContractError, sqlite3.Error, OSError, ValueError) as e:
                print(f"note: tracker copy unavailable ({e}); reading GitHub directly", file=sys.stderr)
        return self._tracker

    def refresh_tracker(self):
        """A change in GitHub means this process's copy must be read again on
        its next full check (a long `next --wait` keeps the same Ctx)."""
        self._tracker = None

    def using_copy(self) -> bool:
        """Whether list reads come from the copy, whose comments are complete."""
        return self.tracker() is not None

    def mirror_or_gh(self, getter, args: list[str]) -> list[dict]:
        """Lists come from the copy when it works; the original gh list call is
        the fallback, with exactly the fields and limits that call expected.
        A broken cache falls back too: a cache must never fail a contract read."""
        m = self.tracker()
        if m is not None:
            try:
                return getter(m)
            except (mirror.MirrorError, ContractError, sqlite3.Error, OSError, ValueError) as e:
                print(f"note: tracker copy unreadable ({e}); reading GitHub directly", file=sys.stderr)
        return self.r.json(args) or []

    @property
    def main(self) -> str:
        return self.project.get("main_branch", "main")

    @property
    def orch(self) -> str:
        return "orchestrator"

    # GitHub ---------------------------------------------------------------
    def repo(self) -> str:
        """owner/name from the origin remote's URL: no API call. gh is the fallback
        for a remote it can't parse (an SSH alias, say)."""
        if not hasattr(self, "_repo"):
            url = self.r.run(["git", "remote", "get-url", "origin"], check=False).strip()
            m = re.search(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", url)
            self._repo = (f"{m.group(1)}/{m.group(2)}" if m else
                          self.r.json(["gh", "repo", "view", "--json", "nameWithOwner"])["nameWithOwner"])
        return self._repo

    def issue(self, n: int) -> dict:
        return self.r.json(["gh", "issue", "view", str(n), "--json",
                            "number,title,body,labels,comments,state,createdAt"])

    def pr(self, n: int) -> dict:
        return self.r.json(["gh", "pr", "view", str(n), "--json",
                            "number,title,body,comments,files,headRefName,headRefOid,baseRefName,state,mergeCommit"])

    def comment(self, kind: str, n: int, keyword: str, body: str = "") -> str:
        """Post a signed keyword comment; returns its URL (gh prints it), or '' in a dry run."""
        text = format_comment(keyword, body, self.need_sig())
        out = self.r.run(["gh", kind, "comment", str(n), "--body-file", "-"], write=True, input=text) or ""
        return out.strip().splitlines()[-1] if out.strip() else ""

    def status(self, issue: dict) -> str:
        s = status_of(issue["labels"], self.labels)
        if len(s) > 1:
            raise ContractError(f"#{issue['number']} has more than one status: {s}. The orchestrator fixes it with `set`.")
        return s[0] if s else ""

    def check_move(self, issue: dict, dst: str):
        src = self.status(issue)
        if src != dst and not allowed(src, dst, self.labels):
            raise ContractError(f"#{issue['number']}: '{src or 'no status'}' → '{dst}' isn't an allowed move")

    def transition(self, issue: dict, dst: str, keyword: str, body: str):
        """Move to `dst` (checked first) and post the signed comment with it."""
        self.check_move(issue, dst)
        src = self.status(issue)
        if src != dst:
            args = ["gh", "issue", "edit", str(issue["number"]), "--add-label", dst]
            if src:
                args += ["--remove-label", src]
            if "needs-triage" in label_names(issue["labels"]):
                args += ["--remove-label", "needs-triage"]
            self.r.run(args, write=True)
        self.comment("issue", issue["number"], keyword, body)
        if src != dst and dst in OWNER_STATES:
            self.notify(f"{self.repo()}#{issue['number']} waits on you ({dst}): {issue.get('title', '')}")

    def notify(self, message: str):
        """Tell the owner through project.json's notify_command, whichever harness
        made the move. `{message}` in the command is replaced, and the message is
        also in BATON_MESSAGE: a shell wrapper must read that, not interpolate a
        title into its code. No command, no-op."""
        cmd = self.project.get("notify_command") or ""
        if not cmd.strip():
            return
        args = [t.replace("{message}", message) for t in shlex.split(cmd)]
        if "{message}" not in cmd:
            args.append(message)
        try:
            self.r.run(args, write=True, check=False, env_extra={"BATON_MESSAGE": message})
        except OSError as e:
            print(f"note: notify_command failed ({e}); the owner wasn't notified")

    def open_blockers(self, issue: dict) -> int:
        """Open native blockers; if the API can't say, the Blocked by line decides."""
        n = issue["number"]
        try:
            out = self.r.run(["gh", "api", f"repos/{self.repo()}/issues/{n}",
                              "--jq", ".issue_dependencies_summary.blocked_by // empty"])
            if out.strip():
                return int(out.strip())
        except (ContractError, ValueError):
            pass
        return sum(1 for b in blocked_by_line(issue["body"]) if self.issue(b)["state"] == "OPEN")

    def spec_branch(self, issue: dict) -> str:
        """The branch a ticket is cut from: its active batch's branch, else its
        spec's integration branch, else main."""
        batch = active_batch(issue.get("comments"), self.orch)
        if batch:
            return batch
        p = parent_of(issue.get("body", ""))
        if p:
            branch = integration_branch(self.issue(p)["comments"])
            if branch:
                return branch
        return self.main

    # git ------------------------------------------------------------------
    def on_branch(self, commit: str, branch: str) -> bool:
        self.r.run(["git", "fetch", "--quiet", "origin", branch], check=False)
        return self.r.ok(["git", "merge-base", "--is-ancestor", commit, f"origin/{branch}"])

    def create_branch(self, name: str, base: str):
        sha = self.r.run(["gh", "api", f"repos/{self.repo()}/git/ref/heads/{base}", "--jq", ".object.sha"]).strip()
        self.r.run(["gh", "api", "--method", "POST", f"repos/{self.repo()}/git/refs",
                    "-f", f"ref=refs/heads/{name}", "-f", f"sha={sha}"], write=True)


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------

def read_file(path: str | None) -> str:
    if not path:
        return ""
    return sys.stdin.read() if path == "-" else Path(path).read_text()


def report(problems: list[str], what: str):
    if problems:
        print(f"FAIL {what}")
        for p in problems:
            print(f"  - {p}")
    else:
        print(f"OK   {what}")


def cmd_lint(ctx, a):
    text = read_file(a.file)
    if a.kind == "pr":
        problems = lint_pr(text, a.head)
    elif a.kind == "ticket":
        problems = lint_ticket(text, ctx.project.get("ticket_limits") if ctx else None)
    else:
        problems = lint_handoff(text)
    report(problems, f"{a.kind} {a.file}")
    return 1 if problems else 0


def add_child(ctx, parent: int, child: int, title: str):
    """List a filed ticket in its spec's Children section, using the guarded body edit."""
    spec = ctx.issue(parent)
    if ticket_type(spec["body"]) != "spec":
        return
    new = add_child_line(spec["body"], child, title)
    if new != spec["body"]:
        ctx.r.run(["gh", "issue", "edit", str(parent), "--body-file", "-"], write=True, input=new)


def file_ticket(ctx, title: str, body: str, parent=None, blocked_by=None, label=None, from_issue=None) -> str:
    """File a ticket (body already linted by the caller); print and return its URL."""
    ctx.need_sig()
    args = ["gh", "issue", "create", "--title", title, "--body-file", "-"]
    if parent:
        args += ["--parent", str(parent)]
    if blocked_by:
        args += ["--blocked-by", blocked_by]
    if ticket_type(body) == "spec":
        args += ["--label", "spec"]
    if label:
        args += ["--label", label]
    out = ctx.r.run(args, write=True, input=body).strip()
    print(out or "(dry run: not created)")
    if out and parent:
        add_child(ctx, parent, int(out.rstrip('/').split('/')[-1]), title)
    if from_issue and out:
        ctx.comment("issue", from_issue, "Filed", f"#{out.rstrip('/').split('/')[-1]}: {title}")
    return out


def cmd_new(ctx, a):
    body = read_file(a.file)
    if a.label and not a.label.startswith("wayfinder:"):
        raise ContractError("--label is only for wayfinder:* labels; statuses come from check --promote")
    problems = [] if a.label else lint_ticket(body, ctx.project.get("ticket_limits"))
    if problems:
        report(problems, a.file)
        raise ContractError("Ticket body doesn't match its template; not filed")
    url = file_ticket(ctx, a.title, body, a.parent, a.blocked_by, a.label, a.from_issue)
    if url and not a.label and ticket_type(body) != "spec":
        print(f"Next: `ticket.py check {url.rstrip('/').split('/')[-1]} --promote` to make it ready")
    return 0


def cmd_quick(ctx, a):
    """File a small fix and make it startable at once; the body is valid by construction."""
    ctx.need_sig()
    parent = a.parent if a.parent is not None else ctx.project.get("small_fixes_spec")
    if parent is not None and not isinstance(parent, int):
        raise ContractError("project.json small_fixes_spec must be an issue number or null")
    verify = a.verify.strip()
    if not verify or "`" in verify or "\n" in verify:
        raise ContractError("--verify must be one command, without backticks or newlines")
    extras = [x.strip() for x in (a.acceptance or []) + (a.out_of_scope or []) + (a.touches or [])]
    if any(not x or "\n" in x for x in extras):
        raise ContractError("--acceptance, --out-of-scope and --touches take one non-empty line each")
    criteria = "".join(f"- [ ] {x.strip()}\n" for x in a.acceptance or [])
    scope = "".join(f"- {x.strip()}\n" for x in a.out_of_scope or []) or \
        "Anything beyond What and why; file a new ticket.\n"
    touches = f"\n## Touches\n{', '.join(x.strip() for x in a.touches)}\n" if a.touches else ""
    body = (f"Type: fix\nPart of: {'#' + str(parent) if parent else 'none'}\nBlocked by: none\n\n"
            f"## What and why\n{a.what.strip()}\n\n## Verify\n`{verify}`\n\n"
            f"## Acceptance criteria\n- [ ] `{verify}` passes\n{criteria}\n"
            f"## Out of scope\n{scope}{touches}")
    problems = lint_ticket(body, ctx.project.get("ticket_limits"))
    if problems:
        report(problems, "quick ticket")
        raise ContractError("The quick ticket doesn't match its template; not filed")
    url = file_ticket(ctx, a.title, body, parent)
    if not url:
        return 0                                        # dry run
    num = int(url.rstrip("/").split("/")[-1])
    issue = ctx.issue(num)
    ctx.transition(issue, "ready-for-agent", "Ready", "Quick fix; its body matches the template by construction.")
    if ctx.role() == "implementer":
        a.number = num
        return cmd_claim(ctx, a)
    print(f"#{num} is ready; the implementer picks it up with `next --role implementer`.")
    return 0


def blocked_mismatch(ctx, issue: dict) -> list[str]:
    """Native blocked-by edges the body's `Blocked by:` line doesn't name, and
    open blockers the body names that have no edge. Empty if the API can't say.
    (An edge is removed when its blocker lands, so a landed blocker isn't a mismatch.)"""
    n = issue["number"]
    try:
        edges = {int(d["number"]) for d in
                 ctx.r.json(["gh", "api", f"repos/{ctx.repo()}/issues/{n}/dependencies/blocked_by"]) or []}
    except (ContractError, TypeError, KeyError, ValueError):
        return []
    body = set(blocked_by_line(issue["body"]))
    out = []
    if edges - body:
        out.append("GitHub says blocked by " + ", ".join(f"#{b}" for b in sorted(edges - body)) +
                   ", but the body's 'Blocked by:' line doesn't name it; `ticket.py block` updates both")
    stale = []
    for b in sorted(body - edges):
        other = ctx.issue(b)
        if other["state"] == "OPEN" and "landed-on-integration" not in label_names(other["labels"]):
            stale.append(b)
    if stale:
        out.append("the body's 'Blocked by:' names " + ", ".join(f"#{b}" for b in stale) +
                   ", but GitHub has no blocking edge for it; `ticket.py block` adds it")
    return out


def cmd_check(ctx, a):
    issue = ctx.issue(a.number)
    names = label_names(issue["labels"])
    # No status yet is normal for a new ticket: it waits for --promote.
    problems = label_problems(names, ctx.labels, issue["state"], require_status=False)
    exempt = "needs-triage" in names or is_wayfinder(names)
    if not exempt:
        problems = lint_ticket(issue["body"], ctx.project.get("ticket_limits")) + blocked_mismatch(ctx, issue) + problems
    report(problems, f"#{a.number}")
    if problems or not a.promote:
        return 1 if problems else 0
    ctx.need_role("orchestrator", "promote a ticket to ready-for-agent")
    if ticket_type(issue["body"]) == "spec":
        raise ContractError("A spec is never promoted; it carries 'spec' only")
    if ctx.status(issue):
        raise ContractError(f"#{a.number} already has status '{ctx.status(issue)}'")
    if ticket_type(issue["body"]) == "decision":
        # Agents never claim a decision; it waits on the owner.
        ctx.transition(issue, "needs-info", "Ready", "Matches its template; waiting on the owner's decision.")
    else:
        ctx.transition(issue, "ready-for-agent", "Ready", "Matches its template; startable once no open blockers.")
    return 0


def batch_active(ctx, target: str, issues: list[dict]) -> int:
    """Tickets of `target` in progress under a live claim (the parallel cap's count)."""
    return len([i for i in issues if active_batch(i["comments"], ctx.orch) == target
                and ctx.status(i) == "in-progress" and active_claim(i["comments"])])


def cmd_claim(ctx, a):
    ctx.need_sig()
    issue = ctx.issue(a.number)
    names = label_names(issue["labels"])
    if issue["state"] != "OPEN":
        raise ContractError(f"#{a.number} is closed")
    ttype = ticket_type(issue["body"])
    if "spec" in names or ttype in UNCLAIMABLE:
        raise ContractError(f"A {'spec' if 'spec' in names else ttype} is never claimed")
    wayfinder = is_wayfinder(names)
    # A claim lasts while the ticket is in-progress; once the orchestrator moves
    # it back (an owner decision, a release), the old claim is over.
    holder = active_claim(issue["comments"]) if (wayfinder or ctx.status(issue) == "in-progress") else None
    if holder:
        raise ContractError(f"#{a.number} is already claimed by {parse_signature(holder['body'])}; back off")
    if not wayfinder and ctx.status(issue) != "ready-for-agent":
        raise ContractError(f"#{a.number} is '{ctx.status(issue) or 'no status'}', not ready-for-agent")
    blockers = ctx.open_blockers(issue)
    if blockers:
        raise ContractError(f"#{a.number} has {blockers} open blocker(s)")
    batch = active_batch(issue["comments"], ctx.orch)
    if batch:
        cap = int(ctx.project.get("max_parallel_implementers", 3))
        listed = ctx.mirror_or_gh(lambda m: m.issues("open", limit=300),
                                  ["gh", "issue", "list", "--state", "open", "--limit", "300",
                                   "--json", "number,body,labels,comments,state"])
        active = batch_active(ctx, batch, listed)
        if active >= cap:
            raise ContractError(f"Batch #{parent_of(issue['body'])} is at its parallel cap ({active}/{cap}). "
                                "Next: wait for a ticket to land (ticket.py next --role implementer --wait 4h)")
    branch = claimed_branch(issue["comments"]) or f"ticket/{a.number}-{slug(issue['title'])}"
    base = ctx.spec_branch(issue)
    lines = [f"Branch: {branch}", f"Base: {base}", f"Worktree: {worktree_path(ctx.root, branch)}"]
    if ctx.project.get("verify_command"):
        lines.append(f"Verify: {ctx.project['verify_command']}")
    handoffs = keyword_comments(issue["comments"], KW_HANDOFF)
    if handoffs:
        nxt = handoff_fields(handoffs[-1]["body"]).get("Next")
        lines.append(f"Resume from the last handoff. Next: {nxt}")
    note = "\n".join(lines)
    if wayfinder:
        ctx.comment("issue", a.number, KW_CLAIMED, note)  # wayfinder tickets never get a status label
    else:
        ctx.transition(issue, "in-progress", KW_CLAIMED, note)
    # Two claimants can pass the checks above together; the earlier claim comment wins.
    lost = claim_race_loser(ctx.issue(a.number)["comments"], ctx.identity())
    if lost:
        mine, first = lost
        winner = parse_signature(first["body"])
        ctx.comment("issue", a.number, KW_RETRACTED, f"Claim: {mine['createdAt']}\nClaimed first by {winner}.")
        raise ContractError(f"#{a.number} was claimed first by {winner}; run `ticket.py next` for another job")
    print(note)
    return 0


def cmd_handoff(ctx, a):
    text = read_file(a.file)
    problems = lint_handoff(text)
    if problems:
        report(problems, a.file)
        raise ContractError("Handoff incomplete; not posted")
    no_red = getattr(a, "no_red_proof", None)
    if no_red is not None and not no_red.strip():
        raise ContractError("--no-red-proof needs a reason: --no-red-proof '<why>'")
    status = handoff_fields(text)["Status"].lower()
    issue = ctx.issue(a.number)
    claim = active_claim(issue["comments"])
    if not claim:
        raise ContractError(f"#{a.number} has no active claim; claim it before handing off")
    if identity_of(parse_signature(claim["body"])) != ctx.identity():
        raise ContractError(f"#{a.number} is claimed by {parse_signature(claim['body'])}; only the claimant hands off")
    if is_wayfinder(issue["labels"]):
        ctx.comment("issue", a.number, KW_HANDOFF, text)
        return 0
    # A handoff moves the claimant's own in-progress ticket. After the claimant
    # asked the owner (`set needs-info`), only a stuck handoff may follow: it
    # records where things stand without leaving needs-info, which takes the owner.
    current = ctx.status(issue)
    if current == "needs-info" and status != "stuck":
        raise ContractError(f"#{a.number} is waiting on the owner (needs-info); hand off 'stuck', "
                            "or wait for the orchestrator to move it with the owner's answer")
    if current not in ("in-progress", "needs-info"):
        raise ContractError(f"#{a.number} is '{current or 'no status'}', not in-progress; nothing to hand off")
    if status == "done":
        # needs-review means there is something to review: an open PR that closes this ticket.
        m = re.search(r"PR #(\d+)", handoff_fields(text).get("Did", ""))
        try:
            pr = ctx.pr(int(m.group(1))) if m else None
        except ContractError:
            pr = None
        if not pr or pr["state"] != "OPEN" or a.number not in closing_refs(pr["body"]):
            raise ContractError(f"A done handoff names its open PR in **Did:** ('PR #<n>'), and that PR says "
                                f"'Closes #{a.number}'")
        verify = (ctx.project.get("verify_command") or "").strip()
        if not verify:
            raise ContractError("set verify_command in docs/agents/project.json; merge needs it to prove the head")
        if not passing_receipt(ctx.root, pr["headRefOid"]):
            short = pr["headRefOid"][:7]
            rec = read_receipt(ctx.root, pr["headRefOid"])
            if rec is None:
                why = f"no receipt for {short}"
            elif rec.get("dirty"):
                files = ", ".join(rec.get("dirty_files") or []) or "(none listed)"
                why = (f"worktree was dirty on {short} ({files}); commit them, delete them or add them to "
                       ".gitignore, then run `job.py verify` again")
            else:
                why = f"verify failed on {short}: {rec.get('last_line') or '(no output)'}"
            raise ContractError(f"#{a.number}: {why}.\n{verify_hint()}")
        if ticket_type(issue["body"]) == "bug" and not no_red:
            missing = failing_test_proof(ctx, a.number, pr, claim)
            if missing:
                base = field(claim["body"], "Base") or pr["baseRefName"]
                raise ContractError(f"#{a.number}: no failing-test proof on {pr['headRefName']} after {base}. "
                                    f"{missing}\n{verify_hint()}")
    # The handed-off commit must be on GitHub, where the next agent starts from.
    st = re.search(r"branch\s+(\S+)\s+@\s+([0-9a-f]{7,40})", handoff_fields(text).get("State", ""))
    if not st:
        raise ContractError("State must name `branch <name> @ <commit>`")
    branch, commit = st.groups()
    problems = []
    if not ctx.on_branch(commit, branch):
        problems.append(f"commit {commit} isn't on origin/{branch}; push it")
    elif status == "done" and not pr["headRefOid"].startswith(commit):
        problems.append(f"State commit {commit} isn't PR #{pr['number']}'s head ({pr['headRefOid'][:7]}); "
                        "the reviewer sees the head")
    wt = worktree_path(ctx.root, branch)
    if wt.exists() and ctx.r.run(["git", "-C", str(wt), "status", "--porcelain"], check=False).strip():
        problems.append(f"{wt} has uncommitted changes; commit and push them, or say so in Left")
    if problems and status == "stuck":
        print("Note: " + "; ".join(problems))
    elif problems:
        raise ContractError("; ".join(problems))
    if no_red:
        text += f"\nNo red proof: {no_red}\n"
    ctx.transition(issue, HANDOFF_LABEL[status], KW_HANDOFF, text)
    return 0


def cmd_tried(ctx, a):
    """A claimant's numbered fix attempt; the last ladder restarts the count."""
    ctx.need_sig()
    issue = ctx.issue(a.number)
    claim = active_claim(issue["comments"])
    if not claim:
        raise ContractError(f"#{a.number} has no active claim; claim it before posting a Tried")
    if identity_of(parse_signature(claim["body"])) != ctx.identity():
        raise ContractError(f"#{a.number} is claimed by {parse_signature(claim['body'])}; "
                            "only the claimant posts a Tried")
    body = read_file(a.file)
    if not body.strip():
        raise ContractError("A Tried needs --file with the hypothesis and result")
    me = ctx.identity()
    ladders = keyword_comments(issue["comments"], KW_LADDER)
    since = max([claim["createdAt"]] + [c["createdAt"] for c in ladders])
    used = [c for c in keyword_comments(issue["comments"], KW_TRIED)
            if c["createdAt"] > since and identity_of(parse_signature(c["body"])) == me]
    attempt = len(used) + 1
    stop = ("Three fixes have failed since the last ladder: climb the failure ladder "
            f"({FAILURE_LADDER_DOC}).")
    if attempt > TRIED_LIMIT:
        raise ContractError(stop)
    ctx.comment("issue", a.number, KW_TRIED, f"Attempt {attempt}.\n\n{body}")
    if attempt == TRIED_LIMIT:
        print(stop)
    return 0


def cmd_release(ctx, a):
    ctx.need_role("orchestrator", "release a claim")
    issue = ctx.issue(a.number)
    if not active_claim(issue["comments"]):
        raise ContractError(f"#{a.number} has no active claim")
    body = (a.reason or "Released by the orchestrator.") + \
        " Branch and work are kept; resume from the last handoff."
    if is_wayfinder(issue["labels"]):
        ctx.comment("issue", a.number, KW_RELEASED, body)
    else:
        ctx.transition(issue, "ready-for-agent", KW_RELEASED, body)
    return 0


# Moves made only by their own commands, never by `set`.
OWN_COMMAND = {"in-progress": "claim", "landed-on-integration": "merge"}


def cmd_set(ctx, a):
    if not a.note:
        raise ContractError("--note is required: a label change always comes with its reason")
    issue = ctx.issue(a.number)
    src, dst = ctx.status(issue), a.status
    if dst in OWN_COMMAND:
        raise ContractError(f"'{dst}' is set by `ticket.py {OWN_COMMAND[dst]}`, never by `set`")
    role = ctx.role()
    if role == "implementer":
        claim = active_claim(issue["comments"])
        if not (src == "in-progress" and dst == "needs-info" and claim
                and identity_of(parse_signature(claim["body"])) == ctx.identity()):
            raise ContractError("The implementer may only move its own in-progress ticket to needs-info "
                                "(a question for the owner); other moves are the orchestrator's")
    if src in ("needs-info", "ready-for-human") and not a.owner:
        raise ContractError(f"Leaving '{src}' needs the owner's answer: --owner \"<their words>\"")
    if dst == "needs-review" and src != "needs-info":
        raise ContractError("needs-review comes from a done handoff; `set` reaches it only when the "
                            "owner accepts work as it is (from needs-info)")
    note = f"→ {dst}: {a.note}" + (f"\nOwner: \"{a.owner}\"" if a.owner else "")
    ctx.transition(issue, dst, "Status", note)
    print(f"#{a.number} → {dst}")
    return 0


def review_rounds(pr: dict, since: str = "") -> int:
    """Changes requested on the PR since the owner last decided."""
    return len([c for c in keyword_comments(pr["comments"], KW_CHANGES) if c["createdAt"] > since])


def last_decided(ctx, refs: list[int]) -> str:
    times = [c["createdAt"] for n in refs
             for c in keyword_comments(ctx.issue(n)["comments"], KW_DECIDED, by=ctx.orch)]
    return max(times, default="")


def reviewer_allowed(ctx, pr: dict) -> bool:
    """A different role reviews. The orchestrator may also review its own
    PR when it only aggregates already-handled tickets (spec/* or batch/*)."""
    me, author = ctx.harness(), pr_author_role(pr)
    if author is None:
        raise ContractError(f"PR #{pr['number']} body has no signature line ('— <role>')")
    return author != me or (is_aggregate(pr["headRefName"]) and ctx.role() == "orchestrator")


def cmd_review(ctx, a):
    pr = ctx.pr(a.number)
    if pr["state"] != "OPEN":
        raise ContractError(f"PR #{a.number} isn't open")
    if not reviewer_allowed(ctx, pr):
        raise ContractError(f"PR #{a.number} was opened by {pr_author_role(pr)}; a different role reviews")
    me = ctx.harness()
    reviewing = keyword_comments(pr["comments"], KW_REVIEWING)
    refs = closing_refs(pr["body"])
    since = last_decided(ctx, refs)
    if a.action == "start":
        others = [c for c in reviewing if role_of(parse_signature(c["body"])) != me]
        if others:
            raise ContractError(f"Already being reviewed by {parse_signature(others[-1]['body'])}; back off")
        ctx.comment("pr", a.number, KW_REVIEWING, f"Round {review_rounds(pr, since) + 1}.")
        print(f"Started review of PR #{a.number} (round {review_rounds(pr, since) + 1})")
        return 0
    if not [c for c in reviewing if role_of(parse_signature(c["body"])) == me]:
        raise ContractError("Post `review <pr> start` first")
    if a.action == "approved":
        given = a.head
        if not given or len(given) < 7:
            raise ContractError("`review <pr> approved` needs --head <sha>: the commit you read (7+ characters)")
        if not pr["headRefOid"].startswith(given):
            raise ContractError(f"PR #{a.number} head moved to {pr['headRefOid'][:7]} since {given}; "
                                "review the new commit")
        body = read_file(a.file)
        if not re.search(r"^\W*Revert check:\s*\S", body, re.M | re.I):
            raise ContractError("The approval evidence needs a `Revert check:` line (bt-code-review, Proof): the "
                                "new or changed tests run against the base's source files and fail, with the command "
                                "and result; or `Revert check: n/a (<why: no tests, docs only>)`")
        if a.owner:
            ctx.need_role("orchestrator", "record the owner's words on a review")
            body = f"{body}\n\nOwner: \"{a.owner}\""
        ctx.comment("pr", a.number, KW_APPROVED, f"Head: {pr['headRefOid']}\n\n{body}")
        print(f"Approved PR #{a.number} at {pr['headRefOid'][:7]}")
        return 0
    body = read_file(a.file)
    if not body.strip():
        raise ContractError("Changes requested needs --file with the cited findings")
    rounds = review_rounds(pr, since) + 1
    limit = int(ctx.project.get("review_rounds", 2))
    dst = "needs-info" if rounds >= limit else "ready-for-agent"
    issues = [ctx.issue(n) for n in refs]
    for issue in issues:
        ctx.check_move(issue, dst)
    ctx.comment("pr", a.number, KW_CHANGES, f"Round {rounds}.\n\n{body}")
    for issue in issues:
        why = (f"→ needs-info: review hit {rounds} rounds on PR #{a.number}; owner decides." if dst == "needs-info"
               else f"→ ready-for-agent: changes requested on PR #{a.number} (round {rounds}).")
        ctx.transition(issue, dst, "Status", why)
    print(f"Requested changes on PR #{a.number} (round {rounds}); "
          + ", ".join(f"#{i['number']} → {dst}" for i in issues))
    return 0


def landing_recorded(issue: dict, n: int) -> bool:
    """Does the ticket already carry the Landed/Completed note for PR #n?"""
    return any(re.search(rf"PR #{n} merged", c.get("body", ""))
               for kw in (KW_LANDED, "Completed") for c in keyword_comments(issue["comments"], kw))


def delete_remote_head(ctx, head: str):
    """Delete the merged PR's branch on GitHub. Best effort: local branches and
    worktrees are left to steps/after.md, and a failure here is only a note."""
    try:
        ctx.r.run(["gh", "api", "--method", "DELETE", f"repos/{ctx.repo()}/git/refs/heads/{head}"], write=True)
    except (ContractError, OSError) as e:
        print(f"note: couldn't delete the remote branch '{head}' ({e}); delete it on GitHub if it's still there")


def spec_branch_in_use(ctx, branch: str, spec: int | None) -> str:
    """Why a just-merged spec branch is still needed, or '' if it can go. An
    open PR may still target it, and open children are still cut from it."""
    prs = ctx.mirror_or_gh(lambda m: m.prs("open", limit=300),
                           ["gh", "pr", "list", "--state", "open", "--limit", "300", "--json", "baseRefName"])
    if any(p.get("baseRefName") == branch for p in prs):
        return "open PRs still use it as their base"
    issues = ctx.mirror_or_gh(lambda m: m.issues("open", limit=300),
                              ["gh", "issue", "list", "--state", "open", "--limit", "300",
                               "--json", "number,body,comments"])
    if any(ctx.spec_branch(i) == branch for i in issues):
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


def receipts_dir(root: Path) -> Path:
    """Receipts live under the git common dir so every worktree reads the same ones."""
    try:
        r = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           cwd=root, text=True, capture_output=True)
        base = Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else root / ".git"
    except OSError:
        base = root / ".git"
    d = base / "baton" / "receipts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_receipt(root: Path, rec: dict):
    (receipts_dir(root) / f"{rec['sha']}.json").write_text(json.dumps(rec))


def read_receipt(root: Path, sha: str | None) -> dict | None:
    """The raw receipt for a (possibly short) sha, whatever its result."""
    if not sha:
        return None
    for p in sorted(receipts_dir(root).glob("*.json")):
        try:
            rec = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if rec.get("sha", "").startswith(sha):
            return rec
    return None


def verify_command(root: Path) -> str:
    """The current verify command, read from disk: receipts outlive one session."""
    pj = root / "docs/agents/project.json"
    try:
        return str(json.loads(pj.read_text()).get("verify_command") or "") if pj.exists() else ""
    except (OSError, ValueError):
        return ""


def verify_hint() -> str:
    """The two commands that leave a passing receipt, and where to run them."""
    return ("  python3 tools/agents/job.py verify\n"
            "  python3 tools/agents/job.py wait verify\n"
            "Run them in the PR's worktree at its head commit.")


def passing_receipt(root: Path, sha: str | None) -> dict | None:
    """The receipt for sha only when the current verify passed on a clean worktree."""
    rec = read_receipt(root, sha)
    if not rec or rec.get("exit") != 0 or rec.get("dirty") is not False:
        return None
    want = " ".join(verify_command(root).split())
    got = " ".join(str(rec.get("command") or "").split())
    return rec if got == want else None


def failing_test_proof(ctx, n: int, pr: dict, claim: dict) -> str | None:
    """Bug tickets need a failing receipt on an earlier, test-changing commit.

    A passing receipt on the head only proves the final state. The earlier
    commit must sit on this branch, after its base, and its diff must touch a
    test path: that is proof the new test can fail. The return value is None
    when proved, else the exact instruction for the implementer.
    """
    instruction = ("Commit the failing test first, run `python3 tools/agents/job.py verify` "
                   "(it fails, and that's recorded), then commit the fix and verify again. "
                   "If the test and fix already share a commit, either split them (commit the "
                   "test alone first), or hand off with --no-red-proof '<why>'; the owner sees it.")
    root, r = ctx.root, ctx.r
    head = pr.get("headRefOid") or ""
    if not head:
        return instruction
    verify = " ".join(verify_command(root).split())
    base = field(claim["body"], "Base") or pr["baseRefName"]
    r.run(["git", "fetch", "--quiet", "origin", base, pr["headRefName"]], check=False)
    for p in sorted(receipts_dir(root).glob("*.json")):
        try:
            rec = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        sha = rec.get("sha") or ""
        if not sha or sha == head or rec.get("exit") in (None, 0) or rec.get("dirty") is not False:
            continue
        if " ".join(str(rec.get("command") or "").split()) != verify:
            continue
        if not r.ok(["git", "merge-base", "--is-ancestor", sha, head]):
            continue
        if r.ok(["git", "merge-base", "--is-ancestor", sha, f"origin/{base}"]):
            continue                            # already on the base: not this branch's work
        changed = r.run(["git", "diff", "--name-only", f"{sha}^", sha], check=False)
        if any(is_test_path(line) for line in changed.splitlines()):
            return None
    return instruction


def verify_at_head(ctx, head: str) -> str:
    """Run verify at `head` in a scratch worktree; record the result and return its last line."""
    verify = (ctx.project.get("verify_command") or "").strip()
    if not verify or ctx.r.dry_run:
        return ""
    r = ctx.r
    wt = ctx.root / ".work" / "tmp" / f"verify-{head[:12]}"
    wt.parent.mkdir(parents=True, exist_ok=True)
    r.run(["git", "worktree", "remove", "--force", str(wt)], check=False)
    r.run(["git", "worktree", "add", "--detach", str(wt), head])
    try:
        out = r.run(["sh", "-c", f"cd {shlex.quote(str(wt))} && ({verify}) 2>&1"])  # test runners report on stderr
    except ContractError as e:
        raise ContractError(f"Verify fails on {head[:7]}; not merged: {str(e)[-500:]}\n{verify_hint()}")
    finally:
        r.run(["git", "worktree", "remove", "--force", str(wt)], check=False)
    lines = [l.strip() for l in (out or "").splitlines() if l.strip()]
    last = lines[-1] if lines else ""
    write_receipt(ctx.root, {"sha": head, "command": verify, "exit": 0, "dirty": False,
                             "finished": dt.datetime.now(dt.timezone.utc).isoformat(),
                             "last_line": last, "worktree": str(ctx.root)})
    return last


def verify_for_merge(ctx, head: str) -> str:
    """Passing verify's last line for `head`, from a receipt or by running verify here."""
    rec = passing_receipt(ctx.root, head)
    return rec.get("last_line", "") if rec else verify_at_head(ctx, head)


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
            raise ContractError(f"Merging '{base}' into '{head}' conflicts; send the ticket back so its "
                                f"implementer merges it in: `ticket.py set <n> ready-for-agent --note ...`")
        new = r.run(["git", "-C", str(wt), "rev-parse", "HEAD"]).strip()
        before, after = own_change_ids(r, wt, old, new, f"origin/{base}")
        if before != after:
            raise ContractError(f"After merging '{base}', PR #{n}'s own change is no longer the approved diff "
                                f"(patch-id {before} → {after}); it needs a new review")
        try:
            r.run(["sh", "-c", f"cd {shlex.quote(str(wt))} && {verify}"])
        except ContractError as e:
            raise ContractError(f"Verify fails on '{head}' with '{base}' merged in; not merged: "
                                f"{str(e)[-500:]}\n{verify_hint()}")
        r.run(["git", "-C", str(wt), "push", "origin", f"HEAD:refs/heads/{head}"], write=True)
        write_receipt(ctx.root, {"sha": new, "command": verify, "exit": 0, "dirty": False,
                                 "finished": dt.datetime.now(dt.timezone.utc).isoformat(),
                                 "last_line": f"verify passed with '{base}' merged in", "worktree": str(ctx.root)})
        return new, after
    finally:
        r.run(["git", "worktree", "remove", "--force", str(wt)], check=False)


def minor_sync(ctx, pr: dict) -> str:
    """'a.b → a.c' when this `setup/sync-*` PR moves the contract forward within one MAJOR version,
    read from both branches' contract.md on origin; '' otherwise, or if anything can't be read.
    A MINOR sync is routine (one line in the next report); a MAJOR one needs the owner."""
    head, base = pr["headRefName"], pr["baseRefName"]
    if not head.startswith(SETUP_PREFIX + "sync-"):
        return ""
    if ctx.r.run_result(["git", "fetch", "--quiet", "origin", base, head])[0]:
        return ""
    vers = []
    for ref in (base, head):
        code, out, _ = ctx.r.run_result(["git", "show", f"origin/{ref}:docs/agents/contract.md"])
        m = re.search(r"^Contract-Version:\s*(\d+)\.(\d+)\s*$", out, re.M) if code == 0 else None
        if not m:
            return ""
        vers.append((int(m.group(1)), int(m.group(2))))
    (bM, bm), (hM, hm) = vers
    return f"{bM}.{bm} → {hM}.{hm}" if hM == bM and hm > bm else ""


def cmd_merge(ctx, a):
    pr = ctx.pr(a.number)
    if not (ctx.project.get("verify_command") or "").strip():
        raise ContractError("set verify_command in docs/agents/project.json; merge needs it to prove the head")
    if pr["state"] not in ("OPEN", "MERGED"):
        raise ContractError(f"PR #{a.number} isn't open: it was closed without merging")
    # MERGED: an earlier run merged on GitHub but stopped before the bookkeeping.
    done = pr["state"] == "MERGED"
    base_merged = ""
    base, head = pr["baseRefName"], pr["headRefName"]
    files = pr_files(ctx, pr)
    if not done:
        problems = lint_pr(pr["body"], head, files)
        if problems:
            report(problems, f"PR #{a.number}")
            raise ContractError("PR body doesn't match the contract")
    refs = closing_refs(pr["body"])
    issues = [ctx.issue(n) for n in refs]
    # A spec/* head may merge into an integration branch, not just main: bind it
    # before the base-specific rules so the later bookkeeping can always use it.
    spec = re.search(r"^\s*Part of\s+#(\d+)", strip_comments(pr["body"] or ""), re.M | re.I)
    for issue in issues:
        if "spec" in label_names(issue["labels"]):
            raise ContractError(f"PR #{a.number} would close spec #{issue['number']}; use 'Part of', never 'Closes', for a spec")
    if base == ctx.main:
        ctx.need_role("orchestrator", "merge into main")
        sync = "" if a.owner_go_ahead else minor_sync(ctx, pr)
        if not a.owner_go_ahead and not sync:
            raise ContractError("Merging into main needs --owner-go-ahead '<the owner's words>' "
                                "(only a MINOR contract sync, setup/sync-*, merges without it)")
        if not done and head.startswith("spec/") and spec and not keyword_comments(ctx.issue(int(spec.group(1)))["comments"], KW_CLEANUP):
            raise ContractError(f"Spec #{spec.group(1)} has no Cleanup note: after the final review, "
                                "`ticket.py note <spec> --keyword Cleanup --file f` listing the cleanup "
                                "tickets filed, or 'none found'")
    if not done:
        matched, manifests, approved = owner_gate(ctx, pr)
        if not approved:
            raise ContractError(owner_gate_refusal(a.number, matched, manifests))
    if a.batch:
        if not base.startswith("batch/"):
            raise ContractError(f"Batch merges go into a batch/* branch only, not '{base}'")
        targets = {active_batch(i["comments"], ctx.orch) for i in issues}
        if not issues or targets != {base}:
            raise ContractError(f"Batch merge only into the batch's target; PR base is '{base}', "
                                f"tickets' batch targets (set by the orchestrator) {targets or '{}'}")
    else:
        ctx.need_role("orchestrator", "merge outside a batch run")
        author_may = is_aggregate(head)
        if not done and not valid_approval(pr, author_may_approve=author_may):
            raise ContractError("No valid Approved: it must be the latest review, after any Changes requested, "
                                "for the PR's current head commit"
                                + ("" if author_may else ", from a different role than the author"))
    if head.startswith(SETUP_PREFIX) and base != ctx.main:
        raise ContractError(f"A setup/* PR merges into {ctx.main} only, not '{base}'")
    if not is_aggregate(head) and not head.startswith(SETUP_PREFIX) and not refs:
        raise ContractError("A ticket PR must say 'Closes #<n>'")
    if done:
        issues = [i for i in issues if not landing_recorded(i, a.number)]
        if not issues and base != ctx.main:
            raise ContractError(f"PR #{a.number} is already merged and its tickets are recorded; nothing to do")
        print(f"finishing bookkeeping for already-merged PR #{a.number}")
    else:
        for issue in issues:
            if ctx.status(issue) != "needs-review":
                raise ContractError(f"#{issue['number']} is '{ctx.status(issue) or 'no status'}', not needs-review; "
                                    "finish the handoff (or review round) first")
            expected = ctx.spec_branch(issue)
            if not is_aggregate(head) and base != expected:
                raise ContractError(f"PR #{a.number} targets '{base}', but #{issue['number']}'s base is '{expected}' "
                                    "(the Base line `claim` printed); retarget the PR")
            if base != ctx.main:
                ctx.check_move(issue, "landed-on-integration")
        failing = failing_checks(ctx, a.number)
        if failing:
            raise ContractError(f"PR #{a.number} has checks that aren't green: {', '.join(failing)}")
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
                if not is_aggregate(head) and not a.batch and not valid_approval(pr, False):
                    raise ContractError(f"PR #{a.number}'s approval doesn't cover the merged head")
                base_merged = (f"\nBase merged by ticket.py; approved diff unchanged (patch-id {pid}); "
                               "verify green.")
    # No receipt for the exact head (including a new one from a base merge) means
    # verify never passed on this machine: run it now, or refuse. The Probes line
    # is only a PR field, never a gate.
    verify_note = ""
    if not done and (ctx.project.get("verify_command") or "").strip():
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
        keep = (spec_branch_in_use(ctx, head, int(spec.group(1)) if spec else None)
                if head.startswith("spec/") else "")
        if head == standing_branch(ctx) or keep:
            if keep:
                print(f"note: kept remote branch '{head}': {keep}")
        else:
            delete_remote_head(ctx, head)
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
            unblock_dependants(ctx, issue["number"])
    if base == ctx.main:
        close_landed(ctx)
        close_landed_on_main(ctx, refs, sha)
    print(note)
    return 0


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
    reason = err.strip() or out.strip() or f"gh exited {code}"
    raise ContractError(f"couldn't read CI checks for PR #{n}: {reason}. Fix gh auth or the network, then rerun.")


def unblock_dependants(ctx, n: int):
    """A landed ticket stays open, so remove its edges onto tickets it blocks."""
    try:
        blocker_id = ctx.r.json(["gh", "api", f"repos/{ctx.repo()}/issues/{n}", "--jq", "{id: .id}"])["id"]
        deps = ctx.r.json(["gh", "api", f"repos/{ctx.repo()}/issues/{n}/dependencies/blocking"]) or []
    except (ContractError, TypeError, KeyError):
        print(f"note: couldn't list issues blocked by #{n}; remove those edges by hand")
        return
    for d in deps:
        ctx.r.run(["gh", "api", "--method", "DELETE",
                   f"repos/{ctx.repo()}/issues/{d['number']}/dependencies/blocked_by/{blocker_id}"],
                  write=True, check=False)


def close_landed(ctx):
    """After a merge into main, close landed tickets whose commit is now on main."""
    issues = ctx.mirror_or_gh(lambda m: m.issues("open", label="landed-on-integration", limit=200),
                              ["gh", "issue", "list", "--state", "open", "--label",
                               "landed-on-integration", "--json", "number,comments", "--limit", "200"])
    for i in issues:
        landed = keyword_comments(i["comments"], KW_LANDED)
        m = re.search(r"as ([0-9a-f]{7,40})", landed[-1]["body"]) if landed else None
        if m and ctx.on_branch(m.group(1), ctx.main):
            ctx.comment("issue", i["number"], "Completed", f"Completed in {m.group(1)}, now on {ctx.main}.")
            ctx.r.run(["gh", "issue", "close", str(i["number"]), "--reason", "completed"], write=True)


def cmd_close(ctx, a):
    ctx.need_role("orchestrator", "close tickets")
    issue = ctx.issue(a.number)
    ttype = ticket_type(issue["body"])
    if "spec" in label_names(issue["labels"]):
        raise ContractError("Agents never close a spec; the owner does")
    if a.reason == "completed" and is_wayfinder(issue["labels"]) and ttype is None:
        if not (a.answer or a.findings):
            raise ContractError("A wayfinder ticket resolves on its answer: --answer <comment URL> "
                                "(or --findings for research)")
        note = f"Resolved: {a.answer or a.findings}"
    elif a.reason == "completed":
        if ttype in CLOSE_ON_MAIN:
            if not a.commit or not ctx.on_branch(a.commit, ctx.main):
                raise ContractError(f"A {ttype} closes as completed only when --commit is on {ctx.main}")
            note = f"Completed in {a.commit} on {ctx.main}."
        elif ttype == "decision":
            if not a.answer:
                raise ContractError("A decision closes on the owner's answer: --answer <comment URL>")
            words = getattr(a, "owner", None)
            if not answer_on_ticket(a.answer, issue["comments"]):
                raise ContractError(f"--answer must link a comment on #{a.number} itself (its `#issuecomment-` URL): "
                                    "the owner's comment there, or the Decided note you posted there with "
                                    f"`ticket.py note {a.number} --keyword Decided --file <f>`")
            if door_field(issue["body"]) == "one-way" and not owner_answer_ok(a.answer, issue["comments"], words):
                raise ContractError("A one-way decision needs the owner's answer: --answer <comment URL> "
                                    "for an unsigned comment, or --owner \"<their words>\"")
            note = f"Decided: {a.answer}" + (f"\nOwner: \"{words}\"" if words else "")
        elif ttype == "research":
            if not a.findings:
                raise ContractError("Research closes on its findings: --findings <link>")
            note = f"Findings: {a.findings}"
        else:
            raise ContractError(f"Unknown ticket type '{ttype}'")
    else:
        if not a.note:
            raise ContractError(f"Closing as {a.reason} needs --note with the reason and what it points at")
        note = f"Closed as {a.reason}: {a.note}"
    if not getattr(a, "skip_note", False):          # merge already posted Completed; don't say it twice
        ctx.comment("issue", a.number, "Closed", note)
    gh_reason = "completed" if a.reason == "completed" else "not planned"
    ctx.r.run(["gh", "issue", "close", str(a.number), "--reason", gh_reason], write=True)
    return 0


def cmd_decide(ctx, a):
    """A two-way decision: the orchestrator records its reasoning and closes the ticket."""
    ctx.need_role("orchestrator", "decide")
    issue = ctx.issue(a.number)
    if issue["state"] != "OPEN":
        raise ContractError(f"#{a.number} isn't open")
    if ticket_type(issue["body"]) != "decision":
        raise ContractError(f"#{a.number} isn't a decision ticket")
    if door_field(issue["body"]) != "two-way":
        raise ContractError(f"#{a.number} is one-way: only the owner's answer closes it")
    body = read_file(a.file)
    problems = decision_note_problems(body)
    if problems:
        report(problems, f"Decided note for #{a.number}")
        raise ContractError("A two-way decision needs its choice, evidence and how to undo it")
    url = ctx.comment("issue", a.number, KW_DECIDED, body)
    cmd_close(ctx, argparse.Namespace(number=a.number, reason="completed", commit=None,
                                      answer=url, findings=None, note=None,
                                      owner=None, skip_note=False))
    print(f"Decided #{a.number} and closed it")
    return 0


def cmd_paid_run(ctx, a):
    """Run an owner-approved paid run: the one route that sets the paid switch.
    Code checks what the model can't be trusted to: the owner approved on this
    decision ticket, the approval hasn't been used, and the worktree is clean
    (paid runs never share a branch with code changes)."""
    ctx.need_role("orchestrator", "start a paid run")
    switch = (ctx.project.get("paid_run_switch") or "").strip()
    if not switch:
        raise ContractError("set paid_run_switch in docs/agents/project.json (the variable that turns paid calls on)")
    command = list(a.command or [])
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        raise ContractError("give the command after --: ticket.py paid-run <n> -- <command...>")
    issue = ctx.issue(a.number)
    if ticket_type(issue["body"]) != "decision":
        raise ContractError(f"#{a.number} isn't a decision ticket: ask for the paid run with one "
                            "(templates/report.md, paid-run request), and run it once the owner approves there")
    if keyword_comments(issue["comments"], KW_PAID_RUN):
        raise ContractError(f"#{a.number}'s approval was already used: one paid run per approval. "
                            "Ask the owner again on a new decision ticket")
    # The approval must already be on this ticket: the owner's own comment, or the orchestrator's Decided
    # note written in the session where the owner gave it. No words on the command line: a later session
    # could only copy them from somewhere else (the 6.9 pilot copied another ticket's approval).
    decided = [c for c in keyword_comments(issue["comments"], KW_DECIDED) if role_of(parse_signature(c["body"])) == "orchestrator"]
    if not (decided or owner_answered(issue["comments"])):
        raise ContractError(f"#{a.number} has no owner approval on it: the owner's comment there, or, when they "
                            f"approved in your session, `ticket.py note {a.number} --keyword Decided --file <f>` "
                            "quoting their words for this run. Never reuse an approval from another ticket or an "
                            "earlier session; with none, leave it under Waiting on you")
    dirty = [l[3:] for l in ctx.r.run(["git", "status", "--porcelain"], check=False).splitlines()
             if l.strip() and not l[3:].startswith(".work/")]
    if dirty:
        raise ContractError("the worktree has changes (" + ", ".join(dirty[:5]) + "): paid runs never share a "
                            "branch with code changes; run from a clean checkout")
    if ctx.r.dry_run:
        print(f"DRY-RUN: would run {' '.join(command)} with {switch}=1 and record it on #{a.number}")
        return 0
    # TICKET_CONTRACT_CALL=0: the product's own gh calls, if any, still go through the guard.
    code, out, err = ctx.r.run_result(command, env_extra={switch: "1", "TICKET_CONTRACT_CALL": "0"})
    log_dir = ctx.root / ".work" / "paid-runs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / f"{a.number}-{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.log"
    log.write_text(f"$ {switch}=1 {' '.join(command)}\nexit {code}\n--- stdout\n{out}\n--- stderr\n{err}\n")
    tail = "\n".join((out + err).strip().splitlines()[-10:]) or "(no output)"
    approval = "Approval: the Decided note above" if decided else "Approval: the owner's comment above"
    ctx.comment("issue", a.number, KW_PAID_RUN,
                f"Ran: `{switch}=1 {' '.join(command)}`\nExit: {code}\nLog: {log.relative_to(ctx.root)}\n"
                f"{approval}\n\nLast lines:\n```\n{tail}\n```\n\nCost and result: report them from the log "
                "(steps/paid-run.md). This approval is now used.")
    print(f"paid run on #{a.number}: exit {code}; log {log}")
    return 0 if code == 0 else 1


def close_landed_on_main(ctx, refs: list[int], sha: str):
    """Make a merge into main close its Closes tickets even where GitHub's
    auto-close didn't. `merge` already posted Completed, so cmd_close only does
    the close itself here; skips tickets GitHub already closed."""
    for n in refs:
        issue = ctx.issue(n)
        if issue["state"] != "OPEN" or ticket_type(issue["body"]) not in CLOSE_ON_MAIN:
            continue
        if ctx.r.dry_run:
            print(f"DRY-RUN: would close #{n} as completed")
            continue
        cmd_close(ctx, argparse.Namespace(number=n, reason="completed", commit=sha,
                                          answer=None, findings=None, note=None, skip_note=True))


def cmd_block(ctx, a):
    """Add a native blocking edge after both issues exist: <n> is blocked by --by."""
    ctx.need_sig()
    ctx.r.run(["gh", "issue", "edit", str(a.number), "--add-blocked-by", str(a.by)], write=True)
    # The Blocked by line is what the Touches clash check reads, so keep it in step.
    body = ctx.issue(a.number)["body"]
    new = add_blocker_line(body, a.by)
    if new != body:
        ctx.r.run(["gh", "issue", "edit", str(a.number), "--body-file", "-"], write=True, input=new)
    ctx.comment("issue", a.number, "Blocked", f"Blocked by #{a.by}.")
    return 0


def cmd_note(ctx, a):
    """A signed comment with a free-form keyword: reports, notes, ladder starts."""
    if a.keyword in RESERVED:
        raise ContractError(f"'{a.keyword}' is written only by its own ticket.py command")
    who = NOTE_KEYWORDS.get(a.keyword)
    if who is None:
        raise ContractError(f"Unknown note keyword '{a.keyword}'; use one of {sorted(NOTE_KEYWORDS)}")
    if who != "any":
        ctx.need_role(who, f"post a '{a.keyword}' note")
    body = read_file(a.file)
    if not body.strip():
        raise ContractError("A note needs --file with its text")
    if a.keyword == KW_LADDER:
        issue = ctx.issue(a.number)
        limit = int(ctx.project.get("ladders_per_ticket", 2))
        used = len(keyword_comments(issue["comments"], KW_LADDER))
        if used >= limit:
            raise ContractError(f"#{a.number} has used its {limit} failure ladders; hand off stuck")
        body = f"Ladder {used + 1} of {limit}.\n\n{body}"
    url = ctx.comment("issue", a.number, a.keyword, body)
    print(f"Posted {a.keyword} note on #{a.number}" + (f": {url}" if url else ""))
    return 0


def cmd_integration(ctx, a):
    """Create the spec's integration branch from main and record it on the spec."""
    ctx.need_role("orchestrator", "create an integration branch")
    spec = ctx.issue(a.spec)
    if "spec" not in label_names(spec["labels"]):
        raise ContractError(f"#{a.spec} isn't a spec")
    existing = integration_branch(spec["comments"])
    if existing:
        raise ContractError(f"#{a.spec} already has integration branch {existing}")
    branch = f"spec/{a.spec}-{slug(spec['title'])}"
    ctx.create_branch(branch, ctx.main)
    ctx.comment("issue", a.spec, KW_INTEGRATION, f"Branch: {branch}\nTickets in this spec are cut from it.")
    print(branch)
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
        if branch:
            print(f"The Small fixes spec is #{existing} ({branch}); nothing to do.")
            return 0
        return cmd_integration(ctx, argparse.Namespace(spec=existing))
    url = file_ticket(ctx, "Small fixes", SMALL_FIXES_SPEC)
    if not url:
        return 0                                        # dry run
    n = int(url.rstrip("/").split("/")[-1])
    cmd_integration(ctx, argparse.Namespace(spec=n))
    pj = ctx.root / "docs/agents/project.json"
    cfg = json.loads(pj.read_text()) if pj.exists() else {}
    cfg["small_fixes_spec"] = n
    pj.write_text(json.dumps(cfg, indent=2) + "\n")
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
    for i in sorted(members, key=lambda i: i["number"]):
        if active_batch(i["comments"], ctx.orch) == target and ctx.status(i) == "ready-for-agent" \
                and not ctx.open_blockers(i) and not active_claim(i["comments"]):
            print(f"#{i['number']} {i['title']}")
    cap = int(ctx.project.get("max_parallel_implementers", 3))
    print(f"free slots: {cap - batch_active(ctx, target, issues)}")
    return 0


def cmd_batch(ctx, a):
    if a.action == "next":
        return cmd_batch_next(ctx, a)
    if not a.tickets or a.spec is None:
        raise ContractError("batch start/end needs --tickets <list> and --spec <spec>")
    ctx.need_role("orchestrator", "start or end a batch")
    nums = [int(x) for x in a.tickets.split(",") if x.strip()]
    spec = ctx.issue(a.spec)
    integ = integration_branch(spec["comments"])
    if not integ:
        raise ContractError(f"Spec #{a.spec} has no integration branch; run `ticket.py integration --spec {a.spec}`")
    issues = [ctx.issue(n) for n in nums]
    if a.action == "start":
        for i in issues:
            problems = lint_ticket(i["body"], ctx.project.get("ticket_limits"))
            if problems:
                report(problems, f"#{i['number']}")
                raise ContractError(f"#{i['number']} isn't batch-ready")
            if parent_of(i["body"]) != a.spec:
                raise ContractError(f"#{i['number']} isn't part of spec #{a.spec}")
            if active_batch(i["comments"], ctx.orch):
                raise ContractError(f"#{i['number']} is already in batch {active_batch(i['comments'], ctx.orch)}")
        clashes = touch_clashes({i["number"]: i["body"] for i in issues})
        if clashes:
            a1, b1, shared = clashes[0]
            raise ContractError(f"#{a1} and #{b1} are both unblocked and both touch {', '.join(sorted(shared))}; "
                                f"add a blocking edge (`ticket.py block`) so one waits for the other")
        target = f"batch/{a.spec}-{now().strftime('%Y%m%d%H%M')}"
        ctx.create_branch(target, integ)
        listing = ", ".join(f"#{n}" for n in nums)
        for n in nums:
            ctx.comment("issue", n, KW_BATCH, f"Target: {target}\nTickets: {listing}")
        ctx.comment("issue", a.spec, "Report", f"Batch started on {target}: {listing}.")
        cap = ctx.project.get("max_parallel_implementers", 3)
        print(target)
        print(f"Run at most {cap} implementers at once (max_parallel_implementers).", file=sys.stderr)
        return 0
    targets = {active_batch(i["comments"], ctx.orch) for i in issues} - {None}
    if not targets:
        # A rerun after Batch ended was posted but the PR couldn't be created.
        # Keep the target even when the PR now exists, so the notes still post.
        targets = {t for i in issues for t in ended_batch_targets(i["comments"], ctx.orch)}
    if len(targets) != 1:
        raise ContractError(f"Tickets aren't in one active batch: {targets or 'none'}")
    if not a.probes or not re.search(r"\b(green|red)\b", a.probes, re.I):
        raise ContractError("batch end needs --probes '<command> green|red ...' for the batch PR")
    target = targets.pop()
    landed = [f"#{i['number']}" for i in issues if ctx.status(i) == "landed-on-integration"]
    stuck = [f"#{i['number']}" for i in issues if ctx.status(i) != "landed-on-integration"]
    count = f"{len(landed)}/{len(issues)}"
    probes = re.sub(r"\s+\d+/\d+\s*$", "", a.probes.strip()) + " " + count
    body = (f"Part of #{a.spec}\nProbes: {probes}\n\n## Summary\nBatch {target}: landed "
            f"{', '.join(landed) or 'none'}; not landed {', '.join(stuck) or 'none'}.\n\n## Evidence\n"
            f"Each ticket's PR carries its own Probes line; this PR's: {probes}.\n\n## Merge Danger\n"
            f"Two-way door: a merge commit into {integ}, revertible. Reaches every ticket listed above.\n\n"
            f"— {ctx.need_sig()}")
    if target in batch_pr_heads(ctx):
        print(f"Batch PR for {target} already exists; reusing it.")
    elif not batch_branch_has_commits(ctx, target, integ):
        print("Nothing landed in the batch; no PR was opened.")
    else:
        out = ctx.r.run(["gh", "pr", "create", "--base", integ, "--head", target, "--title",
                         f"{target}: batch for #{a.spec}", "--body-file", "-"], write=True, input=body)
        print(out.strip() or "(dry run: batch PR not opened)")
    print(f"Probes count is now computed by ticket.py: {count}.")
    # Post only the notes this run still owes: a retry after a partial failure
    # must finish the job without adding a second note to every ticket.
    for i in issues:
        if target not in ended_batch_targets(i["comments"], ctx.orch):
            ctx.comment("issue", i["number"], KW_BATCH_END, (a.note or "Batch run finished.") + f" Landed {count}.")
    ctx.notify(f"{ctx.repo()} batch {target} ended: landed {', '.join(landed) or 'none'}; "
               f"not landed {', '.join(stuck) or 'none'}")
    return 0


def owner_answered(comments: list[dict]) -> bool:
    """An unsigned comment after the last signed one. Agents always sign
    (ticket.py does it), so on one shared account that's the owner."""
    last = max((c["createdAt"] for c in comments or [] if parse_signature(c.get("body"))), default="")
    return any(not parse_signature(c.get("body")) and c["createdAt"] > last for c in comments or [])


def answer_on_ticket(answer: str, comments: list[dict]) -> bool:
    """Is `answer` the URL of one of this ticket's own comments? Matched by the
    comment id GitHub puts after `#issuecomment-`, so a link to another
    ticket's comment (even with this ticket's number in the path) fails."""
    m = re.search(r"#issuecomment-(\d+)\s*$", answer or "")
    if not m:
        return False
    return any(re.search(rf"#issuecomment-{m.group(1)}$", c.get("url") or "") for c in comments or [])


def owner_answer_ok(answer: str, comments: list[dict], words: str | None = None) -> bool:
    """A one-way decision's --answer is a comment URL for the owner's word: the
    comment is unsigned, or the orchestrator quotes the owner with --owner."""
    if not COMMENT_URL.search(answer or ""):
        return False
    return bool(words and words.strip()) or owner_answered(comments)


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


def next_job(ctx, role: str, info: dict | None = None, relay: bool = False) -> str | None:
    """The one job that is `role`'s turn, as an instruction any agent can follow.
    `info`, if given, is filled in for the orchestrator with what is still in
    flight and what waits on the owner (see `idle_note`). `relay` is set only by
    relay.py: its session runs a whole batch itself, so a batch's tickets are
    never offered to it as separate jobs. Interactive implementers keep being
    offered each ready batch ticket, and the batch job only while nobody holds
    a claim in it."""
    issues = sorted(ctx.mirror_or_gh(lambda m: m.issues("open", limit=300),
                                     ["gh", "issue", "list", "--state", "open", "--limit", "300", "--json",
                                      "number,title,body,labels,comments,state,createdAt"]),
                    key=lambda i: i["number"])
    by_n = {i["number"]: i for i in issues}
    if not ctx.using_copy():
        issues = full_comment_issues(ctx, issues, by_n)

    def st(i):
        s = status_of(i.get("labels"), ctx.labels)
        return s[0] if len(s) == 1 else ""

    if role == "owner":
        waiting = [f"#{i['number']} waits on you ({st(i)}): {i['title']}" for i in issues if st(i) in OWNER_STATES]
        return "\n".join(waiting) or None
    prs = sorted(ctx.mirror_or_gh(lambda m: m.prs("open", limit=300),
                                  ["gh", "pr", "list", "--state", "open", "--limit", "300", "--json",
                                   "number,title,body,comments,headRefName,headRefOid,baseRefName,state"]),
                 key=lambda p: p["number"])

    def ready_for_review(p):
        refs = closing_refs(p["body"])
        return bool(refs) and all(st(by_n.get(r, {})) == "needs-review" for r in refs)

    def handed_off_done(issue):
        notes = keyword_comments(issue.get("comments"), KW_HANDOFF)
        return bool(notes) and handoff_fields(notes[-1]["body"]).get("Status", "").lower() == "done"

    if role == "implementer":
        me = ctx.identity() if role_of(ctx.sig) == "implementer" and IDENTITY.match(identity_of(ctx.sig)) else "implementer"
        runs = batch_runs(ctx, issues, by_n)
        in_batch = {i["number"] for r in runs for i in r["members"]} if relay else set()
        batch_job = None                                # one session runs the whole batch
        for r in runs:
            held = [i for i in r["members"] if st(i) == "in-progress" and active_claim(i["comments"])]
            if r["open"] and (relay or not held):       # interactive: only while nobody is running it
                batch_job = (f"Run the batch on spec #{r['spec']} (target {r['target']}): "
                             f"bt-work → bt-implement-spec (steps/batch.md).")
                break
        if batch_job and relay:                         # a relay session does it all, so this comes first
            return batch_job
        for i in issues:
            if i["number"] in in_batch:
                continue
            c = active_claim(i["comments"]) if st(i) == "in-progress" else None
            if c and identity_of(parse_signature(c["body"])) == me:
                return f"Resume #{i['number']} ({i['title']}): you hold its claim. bt-work → steps/build.md."
        def mine(p):                                    # merge your own ticket's PR, never another implementer's
            refs = closing_refs(p["body"])
            held = [live_claims(by_n.get(r, {}).get("comments")) for r in refs]
            return bool(refs) and all(c and identity_of(parse_signature(c[-1]["body"])) == me for c in held)

        for p in prs:                                   # batch run: the implementer merges into batch/*
            if p["baseRefName"].startswith("batch/") and ready_for_review(p) and mine(p) \
                    and all(handed_off_done(by_n.get(r, {})) for r in closing_refs(p["body"])):
                return f"Merge PR #{p['number']} into {p['baseRefName']}: steps/batch.md step 3."
        if batch_job:                                   # interactive: after your own resume and merge
            return batch_job
        for i in issues:
            if i["number"] in in_batch:                 # the batch session builds these
                continue
            if st(i) != "ready-for-agent" or is_wayfinder(i["labels"]) or ticket_type(i["body"]) in UNCLAIMABLE:
                continue
            if not ctx.open_blockers(i):
                return f"Build #{i['number']} ({i['title']}): `ticket.py claim {i['number']}`, then steps/build.md."
        return None
    if info is not None:
        info.update(in_flight_and_owner(ctx, issues, prs))
    duty = housekeeping_due(ctx, issues)
    if duty:                                        # first: it unblocks stale claims
        return duty
    job = batch_end_job(ctx, issues, by_n)
    if job:                                             # ends the batch, which opens the PR to review
        return job
    for p in prs:                                       # orchestrator
        if p["baseRefName"] == ctx.main or p["baseRefName"].startswith("batch/"):
            continue                                    # main waits for "ship it"; batch/* is the implementer's
        if not (is_aggregate(p["headRefName"]) or ready_for_review(p)):
            continue
        try:
            _, _, approved = owner_gate(ctx, p)
        except ContractError:                       # an unreadable gate is not a merge job
            approved = False
        if not approved:
            if info is not None:
                info["owner"] = sorted(set(info["owner"] + [f"PR #{p['number']}"]))
            continue                                 # only the owner can approve it; do the next job
        if valid_approval(p, author_may_approve=is_aggregate(p["headRefName"])):
            return f"Merge PR #{p['number']}: `ticket.py merge {p['number']}` (steps/review.md)."
        return f"Review PR #{p['number']} ({p['title']}): steps/review.md."
    for i in issues:
        if ticket_type(i["body"]) == "decision" and door_field(i["body"]) == "two-way":
            return (f"Decide #{i['number']} ({i['title']}): steps/decisions.md, then "
                    f"`ticket.py decide {i['number']} --file <choice, evidence, undo>`.")
    for i in issues:
        if st(i) in OWNER_STATES and owner_answered(i["comments"]):
            return f"#{i['number']} has an unsigned reply, likely the owner's: steps/decisions.md."
    for i in issues:
        names = label_names(i["labels"])
        if "needs-triage" in names:
            return f"Triage #{i['number']} ({i['title']}): steps/bugs.md."
        if not st(i) and "spec" not in names and not is_wayfinder(names) and ticket_type(i["body"]) \
                and not lint_ticket(i["body"], ctx.project.get("ticket_limits")):
            return f"Promote #{i['number']}: `ticket.py check {i['number']} --promote`."
    survey = survey_due(ctx)
    if survey:
        return survey
    return retro_due(ctx, issues) or restart_due(ctx, issues)


def housekeeping_due(ctx, issues: list[dict]) -> str | None:
    """A Shipped note or an ended batch with no later Housekeeping note on the
    Small fixes spec (or the open spec) leaves stale claims to clear. With no
    note at all, housekeeping is due once there is a spec to record it on."""
    specs = [i for i in issues if "spec" in label_names(i["labels"])]
    if not specs:
        return None
    want = ctx.project.get("small_fixes_spec")
    target = next((i for i in specs if i["number"] == want), specs[0])
    notes = keyword_comments(target["comments"], KW_HOUSEKEEPING, by=ctx.orch)
    activity = [c["createdAt"] for i in issues for c in i["comments"]
                if first_line(c["body"]) in (KW_SHIPPED, KW_BATCH_END)]
    if not notes or (activity and max(n["createdAt"] for n in notes) <= max(activity)):
        return (f"Housekeeping due: docs/agents/steps/housekeeping.md, then "
                f"ticket.py note {target['number']} --keyword Housekeeping")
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


def restart_due(ctx, issues: list[dict]) -> str | None:
    """After this many merges and review verdicts on open specs since the
    orchestrator's last Report note, start a fresh session. Counted from GitHub
    activity, not from a model's guess at how full its context is."""
    every = int(ctx.project.get("restart_after_jobs", 8))
    if every < 1:
        return None
    spec_issues = [i for i in issues if "spec" in label_names(i["labels"])]
    if not spec_issues:
        return None
    specs = {i["number"] for i in spec_issues}
    reports = [c["createdAt"] for i in spec_issues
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
        if (p.get("mergedAt") or "") > since and not (p.get("baseRefName") or "").startswith("batch/"):
            events.append(p["mergedAt"])            # the orchestrator's merge
        for kw in (KW_APPROVED, KW_CHANGES):
            events += [c["createdAt"] for c in keyword_comments(p.get("comments"), kw, by=ctx.orch)
                       if c["createdAt"] > since]
    if len(events) >= every:
        return ("Restart due: post your Report (docs/agents/templates/report.md), "
                "tell the owner, and continue in a fresh session")
    return None


def batch_runs(ctx, issues: list[dict], by_n: dict) -> list[dict]:
    """Active batches (an orchestrator `Batch` start with no `Batch ended` after it), by target:
    {target, spec, members (open tickets), reported (an implementer `Batch report` on the spec
    after the start), open (not reported, and some member is neither landed nor waiting on
    the owner: there is still work for a batch session)}."""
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
        reported = any(c["createdAt"] > started for c in reports)
        todo = [i for i in members if (status_of(i["labels"], ctx.labels) or [""])[0]
                not in ({"landed-on-integration"} | OWNER_STATES)]
        out.append({"target": target, "spec": spec, "members": members, "reported": reported,
                    "open": spec is not None and not reported and bool(todo)})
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
        return (f"End batch on spec #{spec}: `ticket.py batch end --tickets {nums} --spec {spec} "
                f"--probes \"<command> green N/N\"`, then steps/batch.md (Orchestrator, at the end).")
    return None


def in_flight_and_owner(ctx, issues: list[dict], prs: list[dict]) -> dict:
    """What keeps the orchestrator working (in-progress or needs-review tickets,
    a running batch) and what only the owner can move (owner states; PRs into main)."""
    into_main: set[int] = set()
    for p in prs:
        if p["baseRefName"] == ctx.main:
            into_main |= set(closing_refs(p["body"]))
    flight, owner = [], []
    for i in issues:
        names = label_names(i["labels"])
        s = status_of(names, ctx.labels)
        s = s[0] if len(s) == 1 else ""
        if "spec" in names:
            continue
        if s in OWNER_STATES or (s == "needs-review" and i["number"] in into_main):
            owner.append(f"#{i['number']}")
        elif s in ("in-progress", "needs-review") or active_batch(i["comments"], ctx.orch):
            flight.append(f"#{i['number']} {s or 'in a batch'}")
    for i in issues:
        if ticket_type(i["body"]) == "decision" and door_field(i["body"]) == "one-way":
            owner.append(f"#{i['number']}")
    owner += [f"PR #{p['number']} (into {ctx.main})" for p in prs if p["baseRefName"] == ctx.main]
    return {"flight": flight, "owner": sorted(set(owner))}


def idle_note(info: dict) -> str:
    """The sentence after "Nothing for the orchestrator": keep going, or stop."""
    if info["flight"]:
        return (f" Work is still in flight ({', '.join(info['flight'])}). Don't end your turn: "
                f"`ticket.py next --role orchestrator --wait 4h`, in the background if you can."
                + (f" Only the owner can unblock what is left: {', '.join(info['owner'])}."
                   if info["owner"] else ""))
    if info["owner"]:
        return f" Only the owner can unblock what is left: {', '.join(info['owner'])}. Report and stop."
    return " Nothing is left."


def survey_due(ctx) -> str | None:
    """Architecture survey due once survey_every_merged_tickets ticket PRs (not
    spec/batch merges) have merged since the last signed Survey note. 0 turns it off."""
    every = int(ctx.project.get("survey_every_merged_tickets", 10))
    if every < 1:
        return None
    prs = ctx.mirror_or_gh(lambda m: m.prs("merged", limit=300),
                           ["gh", "pr", "list", "--state", "merged", "--limit", "300", "--json",
                            "number,body,headRefName,mergedAt"])
    # The note can be on any spec, not just one a merged PR happens to name.
    rows = ctx.mirror_or_gh(lambda m: m.issues("all", label="spec", limit=100),
                            ["gh", "issue", "list", "--label", "spec", "--state", "all", "--limit", "100",
                             "--json", "number,comments"])
    notes = [c for row in rows for c in keyword_comments(row.get("comments"), KW_SURVEY, by=ctx.orch)]
    last = max((c["createdAt"] for c in notes), default="")
    merged = [p for p in prs if p.get("mergedAt", "") > last and not is_aggregate(p["headRefName"])]
    if len(merged) >= every:
        return (f"Architecture survey due: {len(merged)} ticket PRs merged since the last Survey note "
                f"(every {every}). Propose it to the owner: steps/architecture.md.")
    return None


def parse_duration(text: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([smh]?)", text.strip())
    if not m:
        raise ContractError(f"--wait must look like 90s, 30m, 4h or plain seconds, got '{text}'")
    return float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[m.group(2)]


def latest_update(ctx):
    """(number, updated_at) of the repo's most recently updated issue or PR,
    mirror.UNCHANGED on a 304, or None if the probe can't be read. One conditional
    request, shared with `sync`'s stored tag, keeps idle polls free of GraphQL."""
    try:
        p = mirror.probe(ctx.r, ctx.repo(), root=ctx.root, local=True)
        if p.stamp != mirror.UNCHANGED:
            ctx.refresh_tracker()          # the copy is stale: re-sync on the full check
        return p.stamp
    except (mirror.MirrorError, ContractError, sqlite3.Error, OSError, ValueError) as e:
        print(f"note: tracker probe failed ({e}); checking in full", file=sys.stderr)
        ctx.refresh_tracker()              # a failed probe must never reuse an old snapshot
        return None


def cmd_next(ctx, a):
    """Print the job that is this role's turn; print nothing if none. Read-only.
    With --wait, poll until one appears or the time is up. A poll is one cheap
    call; the full check runs again only when something in the repo changed."""
    deadline = now() + dt.timedelta(seconds=parse_duration(a.wait)) if a.wait else None
    seen, checked, info = None, False, {}
    while True:
        stamp = latest_update(ctx) if deadline else None
        if not checked or stamp is None or (stamp != mirror.UNCHANGED and stamp != seen):
            info = {}
            job = next_job(ctx, a.role, info)
            seen, checked = stamp, True
            if job:
                print(job)
                return 0
        note = idle_note(info) if a.role == "orchestrator" else ""
        if deadline is None:
            print(f"Nothing for the {a.role} right now.{note}", file=sys.stderr)
            return 0
        if now() >= deadline:
            print(f"Nothing for the {a.role} after {a.wait}.{note}", file=sys.stderr)
            return 0
        if a.role == "orchestrator" and not info["flight"]:
            print(f"Nothing for the orchestrator.{note}", file=sys.stderr)
            return 0
        time.sleep(max(1.0, a.every))


def cmd_status(ctx, a):
    issues = ctx.mirror_or_gh(lambda m: m.issues("open", limit=300),
                              ["gh", "issue", "list", "--state", "open", "--limit", "300",
                               "--json", "number,title,body,labels,comments,updatedAt"])
    holding = {i["number"] for i in issues if "landed-on-integration" not in label_names(i["labels"])}
    groups: dict[str, list] = {}
    for i in issues:
        names = label_names(i["labels"])
        key = "spec" if "spec" in names else (status_of(names, ctx.labels) or ["needs-triage" if "needs-triage" in names else "no status"])[0]
        groups.setdefault(key, []).append(i)
    order = ["needs-info", "ready-for-human", "in-progress", "needs-review",
             "ready-for-agent", "landed-on-integration", "needs-triage", "no status", "spec"]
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
        groups.setdefault(key, []).append(f"#{i['number']}")
    for key in sorted(groups):
        print(f"{key} ({len(groups[key])}): {', '.join(groups[key])}")
    return issues


def report_waiting(ctx, issues: list[dict]):
    """One-way decisions, owner-review PRs and stuck tickets: only the owner moves them."""
    print("\n## Waiting on you")
    waiting = []
    for i in issues:
        statuses = status_of(i["labels"], ctx.labels)
        if ticket_type(i["body"]) == "decision" and door_field(i["body"]) == "one-way":
            waiting.append(f"#{i['number']} one-way decision: {i['title']}")
        elif any(s in OWNER_STATES for s in statuses):
            waiting.append(f"#{i['number']} stuck ({statuses[0]}): {i['title']}")
        for c in keyword_comments(i.get("comments"), KW_HANDOFF):
            m = re.search(r"^No red proof:\s*(.+)$", c["body"], re.M | re.I)
            if m:
                waiting.append(f"#{i['number']} handed off without red proof: {m.group(1).strip()}")
    prs = ctx.mirror_or_gh(lambda m: m.prs("open", limit=300),
                           ["gh", "pr", "list", "--state", "open", "--limit", "300", "--json",
                            "number,title,body,comments,headRefName,headRefOid,baseRefName,state"])
    for p in prs:
        try:
            matched, manifests, approved = owner_gate(ctx, p)
        except ContractError:                   # an unreadable gate is reported, not silently passed
            matched, manifests, approved = [], [], False
        if (matched or manifests) and not approved:
            waiting.append(f"PR #{p['number']} waits on approval: {', '.join(matched + manifests)}")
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


def cmd_report(ctx, a):
    """The factual part of a report from GitHub; the agent adds only the narrative."""
    ctx.need_role("orchestrator", "report")
    spec, since, repo = a.spec, report_last(ctx, a.spec), ctx.repo()
    report_merged(ctx, since, spec, repo)
    report_waiting(ctx, report_open(ctx, spec))
    report_decided(ctx, since, spec, repo)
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


def cmd_labels(ctx, a):
    want = {l["name"]: l for l in ctx.labels["status"] + ctx.labels["other"]}
    have = {l["name"]: l for l in ctx.r.json(["gh", "label", "list", "--limit", "200",
                                               "--json", "name,color,description"]) or []}
    diffs = []
    for name, l in want.items():
        h = have.get(name)
        if not h:
            diffs.append((name, "missing"))
        elif h["color"].lower() != l["color"].lower() or (h.get("description") or "") != l["description"]:
            diffs.append((name, "differs"))
    for name, why in diffs:
        print(f"{why:8} {name}")
        if a.apply:
            l = want[name]
            ctx.r.run(["gh", "label", "create", name, "--color", l["color"],
                       "--description", l["description"], "--force"], write=True)
    if not diffs:
        print("Labels match docs/agents/labels.json.")
    return 1 if diffs and not a.apply else 0


def cmd_worktree(ctx, a):
    """Print the worktree path for a branch; with --create, make the worktree,
    reusing the branch if it already exists locally or on origin."""
    path = worktree_path(ctx.root, a.branch)
    print(path)
    if not a.create:
        return 0
    if path.exists():
        raise ContractError(f"{path} already exists; work there")
    path.parent.mkdir(parents=True, exist_ok=True)
    ctx.r.run(["git", "fetch", "--quiet", "origin"], check=False)
    local = ctx.r.ok(["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{a.branch}"])
    remote = ctx.r.ok(["git", "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{a.branch}"])
    if local:
        ctx.r.run(["git", "worktree", "add", str(path), a.branch], write=True)
    elif remote:
        ctx.r.run(["git", "worktree", "add", "--track", "-b", a.branch, str(path), f"origin/{a.branch}"], write=True)
    else:
        if not a.base:
            raise ContractError("New branch: pass --base (the Base line `claim` printed)")
        ctx.r.run(["git", "worktree", "add", "-b", a.branch, str(path), f"origin/{a.base}"], write=True)
    return 0


def cmd_lint_event(ctx, a):
    """For the GitHub Action: check the issue or PR that triggered the event."""
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    name = os.environ.get("GITHUB_EVENT_NAME", "")
    sig = "Contract check · GitHub Action"
    problems, num, kind = [], None, "issue"
    if name == "issues":
        issue, action = event["issue"], event.get("action")
        num, names = issue["number"], label_names(issue.get("labels"))
        if issue.get("pull_request"):
            return 0
        body = issue.get("body") or ""
        if action == "closed":
            ttype = ticket_type(body)
            if ttype in CLOSE_ON_MAIN and issue.get("state_reason") == "completed":
                # GitHub closes a 'Closes #n' ticket the moment its PR merges into main,
                # just before ticket.py posts 'Completed in <sha>'. Wait for it.
                waits = int(os.environ.get("TICKET_EVENT_RETRIES", "6"))
                pause = float(os.environ.get("TICKET_EVENT_RETRY_SECONDS", "20"))
                ok = False
                for attempt in range(waits + 1):
                    comments = ctx.r.json(["gh", "issue", "view", str(num), "--json", "comments"])["comments"]
                    done = [c for c in comments if first_line(c["body"]) in ("Completed", "Closed")]
                    m = re.search(r"Completed in ([0-9a-f]{7,40})", done[-1]["body"]) if done else None
                    if m and ctx.on_branch(m.group(1), ctx.main):
                        ok = True
                        break
                    if attempt < waits:
                        time.sleep(pause)
                if not ok:
                    problems.append(f"A {ttype} was closed as completed without its commit on {ctx.main}")
                    if a.act:
                        args = ["gh", "issue", "edit", str(num), "--add-label", "needs-info"]
                        for s in status_of(names, ctx.labels):
                            if s != "needs-info":
                                args += ["--remove-label", s]
                        ctx.r.run(["gh", "issue", "reopen", str(num)], write=True)
                        ctx.r.run(args, write=True)
        elif not ticket_type(body) and not names:
            # A raw issue (the owner's or an outsider's): mark it for triage, don't scold it.
            if a.act:
                ctx.r.run(["gh", "issue", "edit", str(num), "--add-label", "needs-triage"], write=True)
            report([], f"issue #{num} (raw; marked needs-triage)")
            return 0
        else:
            exempt = "needs-triage" in names or is_wayfinder(names)
            if not exempt:
                problems += lint_ticket(body)
            # New tickets wait for `check --promote` with no status; don't flag that.
            problems += label_problems(names, ctx.labels, "OPEN", require_status=False)
    elif name == "pull_request":
        p = event["pull_request"]
        kind, num = "pr", p["number"]
        problems += lint_pr(p.get("body") or "", (p.get("head") or {}).get("ref"))
    report(problems, f"{kind} #{num}")
    if problems and a.act and num:
        text = format_comment("Contract check failed", "\n".join(f"- {p}" for p in problems), sig)
        prev = ctx.r.json(["gh", kind, "view", str(num), "--json", "comments"])["comments"]
        if not prev or prev[-1]["body"].strip() != text.strip():
            ctx.r.run(["gh", kind, "comment", str(num), "--body-file", "-"], write=True, input=text)
    return 1 if problems else 0


# --------------------------------------------------------------------------
# Audit: count contract violations in a repo's history
# --------------------------------------------------------------------------

LABEL_COMMENT_WINDOW_MIN = 5  # a status change and its signed comment land together


def audit_issue(issue: dict, cfg: dict, at: dt.datetime,
                events: list[dict] | None = None, orchestrator: str | None = None) -> list[tuple[str, str]]:
    """Contract violations on one issue, as (check, detail) pairs."""
    out, n = [], issue["number"]
    names = label_names(issue.get("labels"))
    statuses = status_of(names, cfg)
    comments = issue.get("comments") or []
    body = issue.get("body", "")
    open_ = issue.get("state", "OPEN").upper() == "OPEN"
    exempt = "needs-triage" in names or is_wayfinder(names)
    if open_:
        if len(statuses) > 1:
            out.append(("two-statuses", f"#{n} has {statuses}"))
        if "spec" in names and statuses:
            out.append(("spec-with-status", f"#{n} is a spec with {statuses}"))
        if not exempt and "spec" not in names and not statuses:
            if lint_ticket(body):
                out.append(("no-status", f"#{n} has no status and doesn't pass its template"))
            else:
                out.append(("unpromoted", f"#{n} passes its template but has no status (not promoted yet)"))
        if not exempt and ticket_type(body) and lint_ticket(body):
            out.append(("template", f"#{n}: " + "; ".join(lint_ticket(body)[:2])))
        if "in-progress" in statuses and not active_claim(comments):
            out.append(("in-progress-unclaimed", f"#{n} is in-progress with no active signed claim"))
    for c in comments:
        if first_line(c.get("body", "")) in RESERVED | set(NOTE_KEYWORDS) and not parse_signature(c.get("body")):
            out.append(("unsigned", f"#{n}: '{first_line(c['body'])}' comment without a signature"))
    if orchestrator:
        for c in keyword_comments(comments, KW_BATCH):
            if role_of(parse_signature(c["body"])) != orchestrator:
                out.append(("batch-by-non-orchestrator", f"#{n}: a Batch comment not signed by {orchestrator}"))
    if not open_ and (issue.get("stateReason") or "").upper() == "COMPLETED" and ticket_type(body) in CLOSE_ON_MAIN:
        if not any(re.search(r"Completed in [0-9a-f]{7,40}", c.get("body", "")) for c in comments):
            out.append(("closed-without-commit", f"#{n} closed as completed with no 'Completed in <sha>'"))
    statusset = {x["name"] for x in cfg["status"]}
    signed_times = [to_time(c["createdAt"]) for c in comments if parse_signature(c.get("body"))]
    for e in events or []:
        if e.get("event") in ("labeled", "unlabeled") and (e.get("label") or {}).get("name") in statusset:
            when = to_time(e["created_at"])
            # ticket.py changes the label, then posts the signed comment.
            if not any(0 <= (t - when).total_seconds() <= LABEL_COMMENT_WINDOW_MIN * 60 for t in signed_times):
                out.append(("label-without-comment",
                            f"#{n}: '{e['label']['name']}' {e['event']} with no signed comment in the next "
                            f"{LABEL_COMMENT_WINDOW_MIN} min"))
    return out


FULL_SHA = re.compile(r"[0-9a-f]{40}")


def audit_base_merged(pr: dict, r) -> list[tuple[str, str]]:
    """Check every `Base merged` note on a PR is one `merge` wrote: signed, with From/Head/Base,
    Head a two-parent merge whose first parent is From, and the recorded patch-id equal to a
    recomputation, with the PR's own change the same before and after. Without it, anyone could
    post the note and stretch an approval to unreviewed commits. Git runs only for PRs with a note;
    commits that can't be fetched are reported as unverifiable. With r=None, only the checks that
    need no git run."""
    out, n = [], pr["number"]
    for c in pr.get("comments") or []:
        if first_line(c.get("body", "")) != KW_BASE_MERGED:
            continue
        body, label = c.get("body", ""), f"PR #{n}: '{KW_BASE_MERGED}' note of {c.get('createdAt', '?')}"

        def bad(reason, unverifiable=False):
            out.append(("base-merged-unverified",
                        f"{label} is unverifiable: {reason}" if unverifiable else f"{label} {reason}"))
        if not parse_signature(body):
            bad("is not signed")
            continue
        frm, head, base = field(body, "From"), field(body, "Head"), field(body, "Base")
        if not (frm and head and base):
            bad("lacks From, Head or Base")
            continue
        if r is None:
            continue
        if not (FULL_SHA.fullmatch(frm) and FULL_SHA.fullmatch(head)):
            bad("has a From or Head that isn't a full commit SHA")
            continue
        try:
            for sha in (head, frm):                 # Head first: fetching it brings From with it
                if not r.ok(["git", "cat-file", "-e", f"{sha}^{{commit}}"]):
                    r.ok(["git", "fetch", "--quiet", "origin", sha])
                    if not r.ok(["git", "cat-file", "-e", f"{sha}^{{commit}}"]):
                        raise ContractError(f"commit {sha[:12]} can't be fetched from origin")
            parents = r.run(["git", "rev-list", "--parents", "-n", "1", head]).split()[1:]
            if len(parents) != 2 or parents[0] != frm:
                bad(f"Head {head[:12]} isn't a merge commit whose first parent is From {frm[:12]}")
                continue
            before, after = own_change_ids(r, r.cwd, frm, head, parents[1])
        except (ContractError, OSError) as e:
            bad(str(e)[:200], unverifiable=True)
            continue
        recorded = field(body, "Patch-id")
        if before != after:
            bad(f"changes the PR's own diff (patch-id {before} before the merge, {after} after)")
        elif recorded != after:
            bad(f"records patch-id {recorded}, but recomputing gives {after}")
    return out


def audit_pr(pr: dict, issues_by_number: dict, main_branch: str = "main",
             orchestrator: str | None = None, runner=None) -> list[tuple[str, str]]:
    out, n = [], pr["number"]
    merged = bool(pr.get("mergedAt"))
    head = pr.get("headRefName")
    if (head or "").startswith(SETUP_PREFIX):       # no ticket; merge gates checked by `merge` itself
        return out
    if pr.get("state", "").upper() == "OPEN" or merged:
        problems = lint_pr(pr.get("body", ""), head)
        if problems:
            out.append(("pr-body", f"PR #{n}: " + "; ".join(problems[:2])))
    for r in closing_refs(pr.get("body", "")):
        if "spec" in label_names((issues_by_number.get(r) or {}).get("labels")):
            out.append(("pr-closes-spec", f"PR #{n} says 'Closes' a spec (#{r})"))
    if merged:
        # Judge the merge by the rule that applied when it happened (cmd_merge).
        author = pr_author_role(pr)
        author_may = is_aggregate(head)
        approvals = [c for c in keyword_comments(pr.get("comments"), KW_APPROVED)
                     if c["createdAt"] <= pr["mergedAt"]]
        changes = [c for c in keyword_comments(pr.get("comments"), KW_CHANGES) if c["createdAt"] <= pr["mergedAt"]]
        good = bool(approvals) and not (changes and changes[-1]["createdAt"] > approvals[-1]["createdAt"]) \
            and (author_may or role_of(parse_signature(approvals[-1]["body"])) != author)
        batch = pr.get("baseRefName", "").startswith("batch/") and any(
            pr.get("baseRefName") in batch_target_before((issues_by_number.get(r) or {}).get("comments", []),
                                                         orchestrator, pr["mergedAt"])
            for r in closing_refs(pr.get("body", "")))
        if not good and not batch:
            out.append(("merged-without-approval", f"PR #{n} merged without a valid signed Approved "
                        "and not in an orchestrator's batch run"))
        if approvals and good and not batch:
            covered = set()
            for ap in approvals:
                covered |= approved_heads(ap, pr.get("comments"))
            final = pr.get("headRefOid") or "?"
            if final not in covered:
                out.append(("approval-stale", f"PR #{n} merged with final head {final[:7]}, "
                            "not among its approved heads"))
    return out + audit_base_merged(pr, runner)


def summarise(violations: list[tuple[str, str]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for check, _ in violations:
        counts[check] = counts.get(check, 0) + 1
    return counts


def cmd_audit(ctx, a):
    issues = ctx.mirror_or_gh(lambda m: m.issues("all", limit=a.limit),
                              ["gh", "issue", "list", "--state", "all", "--limit", str(a.limit), "--json",
                               "number,title,body,labels,comments,state,stateReason,createdAt"])
    prs = ctx.mirror_or_gh(lambda m: m.prs("all", limit=a.limit),
                           ["gh", "pr", "list", "--state", "all", "--limit", str(a.limit), "--json",
                            "number,body,comments,state,baseRefName,headRefName,headRefOid,mergedAt"])
    by_number = {i["number"]: i for i in issues}
    at = now()
    found = []
    for i in issues:
        events = None
        if a.timeline:
            events = ctx.r.json(["gh", "api", f"repos/{ctx.repo()}/issues/{i['number']}/timeline",
                                 "--paginate"]) or []
        found += audit_issue(i, ctx.labels, at, events, ctx.orch)
    for p in prs:
        found += audit_pr(p, by_number, ctx.main, ctx.orch, ctx.r)
    counts = summarise(found)
    print(f"Audit of {len(issues)} issues and {len(prs)} PRs: {len(found)} violation(s)")
    for check, count in sorted(counts.items()):
        print(f"  {count:4}  {check}")
    for check, detail in found:
        print(f"    - [{check}] {detail}")
    if not a.timeline:
        print("  (label-without-comment not checked; add --timeline)")
    print("  (stale claims: see `ticket.py stale`, which also reads branch commits)")
    return 1 if found else 0


def cmd_sync(ctx, a):
    """Refresh, rebuild or describe the disposable local tracker copy."""
    if a.status:
        mirror.print_status(ctx.root)
        return 0
    m = mirror.rebuild(ctx.r, ctx.repo(), root=ctx.root) if a.rebuild \
        else mirror.sync(ctx.r, ctx.repo(), root=ctx.root)
    s = m.stats()
    print(f"Tracker: {s['issues']} issues, {s['comments']} comments, {s['pulls']} PRs; "
          f"last sync {s['last_sync']}")
    return 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def find_root(start: Path) -> Path:
    for q in [start, *start.parents]:
        if (q / "docs/agents/labels.json").exists():
            return q
    raise ContractError("No docs/agents/labels.json found here or above; run from a set-up project")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ticket.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--as", dest="sig", help='identity "<role>", e.g. implementer#2 (or AGENT_SIGNATURE)')
    p.add_argument("--dry-run", action="store_true", help="print write commands instead of running them")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("lint", help="check a draft body file offline")
    s.add_argument("kind", choices=["ticket", "pr", "handoff"]); s.add_argument("file")
    s.add_argument("--head", help="for a PR: its head branch (spec/* and batch/* use 'Part of')")
    s.set_defaults(fn=cmd_lint)

    s = sub.add_parser("new", help="file a ticket from a body file (linted first)")
    s.add_argument("--title", required=True); s.add_argument("--file", required=True)
    s.add_argument("--parent", type=int); s.add_argument("--blocked-by")
    s.add_argument("--from", dest="from_issue", type=int, help="ticket or PR where it was found")
    s.add_argument("--label", help="wayfinder:* only (maps and their tickets skip the template check)")
    s.set_defaults(fn=cmd_new)

    s = sub.add_parser("quick", help="file a small fix and make it ready (claimed too, if you are the implementer)")
    s.add_argument("--title", required=True); s.add_argument("--what", required=True)
    s.add_argument("--verify", required=True, help="the command that proves it")
    s.add_argument("--parent", type=int, help="default: project.json small_fixes_spec (the Small fixes spec), else none")
    s.add_argument("--acceptance", action="append", help="an extra criterion naming its proof (repeatable)")
    s.add_argument("--out-of-scope", action="append", help="something this must not touch (repeatable)")
    s.add_argument("--touches", action="append", help="a file or module it touches (repeatable, or comma-separated)")
    s.set_defaults(fn=cmd_quick)

    s = sub.add_parser("check", help="check a ticket against its template and labels")
    s.add_argument("number", type=int); s.add_argument("--promote", action="store_true")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("claim", help="claim a ready ticket"); s.add_argument("number", type=int)
    s.set_defaults(fn=cmd_claim)

    s = sub.add_parser("handoff", help="post a handoff (claimant only) and set the label from its Status")
    s.add_argument("number", type=int); s.add_argument("--file", required=True)
    s.add_argument("--no-red-proof", help="bug handoff whose test and fix share a commit; the owner sees why")
    s.set_defaults(fn=cmd_handoff)

    s = sub.add_parser("release", help="release a stale claim (orchestrator)")
    s.add_argument("number", type=int); s.add_argument("--reason")
    s.set_defaults(fn=cmd_release)

    s = sub.add_parser("set", help="move a ticket to another status, with a reason")
    s.add_argument("number", type=int); s.add_argument("status"); s.add_argument("--note")
    s.add_argument("--owner", help="the owner's words, needed to leave needs-info or ready-for-human")
    s.set_defaults(fn=cmd_set)

    s = sub.add_parser("review", help="review a PR: start, approved, or changes")
    s.add_argument("number", type=int); s.add_argument("action", choices=["start", "approved", "changes"])
    s.add_argument("--file")
    s.add_argument("--head", help="for approved: the commit SHA you read (7+ characters)")
    s.add_argument("--owner", help="for approved on an owner-review PR: the owner's words")
    s.set_defaults(fn=cmd_review)

    s = sub.add_parser("merge", help="merge a PR under the contract's rules")
    s.add_argument("number", type=int); s.add_argument("--batch", action="store_true")
    s.add_argument("--owner-go-ahead"); s.set_defaults(fn=cmd_merge)

    s = sub.add_parser("close", help="close a ticket under its type's close rule (orchestrator)")
    s.add_argument("number", type=int)
    s.add_argument("--reason", required=True, choices=["completed", "not-planned", "duplicate", "wontfix"])
    s.add_argument("--commit"); s.add_argument("--answer"); s.add_argument("--findings"); s.add_argument("--note")
    s.add_argument("--owner", help="the owner's words, when closing a one-way decision")
    s.set_defaults(fn=cmd_close)

    s = sub.add_parser("decide", help="orchestrator decides a two-way ticket and closes it")
    s.add_argument("number", type=int); s.add_argument("--file", required=True)
    s.set_defaults(fn=cmd_decide)

    s = sub.add_parser("paid-run", help="run an owner-approved paid run once, with the paid switch on (orchestrator)")
    s.add_argument("number", type=int, help="the decision ticket the owner approved it on")
    s.add_argument("command", nargs="*", help="-- then the command")
    s.set_defaults(fn=cmd_paid_run)

    s = sub.add_parser("note", help="post a signed note (reports, decisions, ladder starts)")
    s.add_argument("number", type=int); s.add_argument("--keyword", default="Note")
    s.add_argument("--file", required=True); s.set_defaults(fn=cmd_note)

    s = sub.add_parser("tried", help="post a numbered fix attempt (claimant only)")
    s.add_argument("number", type=int); s.add_argument("--file", required=True)
    s.set_defaults(fn=cmd_tried)

    s = sub.add_parser("block", help="add a blocking edge: <n> is blocked by --by")
    s.add_argument("number", type=int); s.add_argument("--by", type=int, required=True)
    s.set_defaults(fn=cmd_block)

    s = sub.add_parser("integration", help="create a spec's integration branch (orchestrator)")
    s.add_argument("--spec", type=int, required=True); s.set_defaults(fn=cmd_integration)

    s = sub.add_parser("small-fixes", help="create the standing Small fixes spec and its branch (orchestrator)")
    s.set_defaults(fn=cmd_small_fixes)

    s = sub.add_parser("batch", help="start a batch, end it, or list its frontier")
    s.add_argument("action", choices=["start", "end", "next"]); s.add_argument("spec_pos", nargs="?", type=int)
    s.add_argument("--tickets"); s.add_argument("--spec", type=int); s.add_argument("--probes")
    s.add_argument("--note"); s.set_defaults(fn=cmd_batch)

    s = sub.add_parser("status", help="open tickets grouped by status"); s.set_defaults(fn=cmd_status)

    s = sub.add_parser("report", help="print the factual part of a report from GitHub")
    s.add_argument("--spec", type=int, help="limit to one spec's tickets and PRs")
    s.set_defaults(fn=cmd_report)

    s = sub.add_parser("next", help="the one job that is this role's turn (prints nothing if none)")
    s.add_argument("--role", required=True, choices=["implementer", "orchestrator", "owner"])
    s.add_argument("--wait", help="keep checking for this long (90s, 30m, 4h or seconds)")
    s.add_argument("--every", type=float, default=120, help="seconds between checks with --wait (default 120)")
    s.set_defaults(fn=cmd_next)

    s = sub.add_parser("stale", help="list (and optionally release) stale claims: activity, not time")
    s.add_argument("--release", action="store_true")
    s.set_defaults(fn=cmd_stale)

    s = sub.add_parser("labels", help="compare repo labels with labels.json")
    s.add_argument("--apply", action="store_true"); s.set_defaults(fn=cmd_labels)

    s = sub.add_parser("worktree", help="print (or create) the worktree path for a branch")
    s.add_argument("branch"); s.add_argument("--create", action="store_true"); s.add_argument("--base")
    s.set_defaults(fn=cmd_worktree)

    s = sub.add_parser("sync", help="refresh the local tracker copy (a disposable GitHub cache)")
    s.add_argument("--rebuild", action="store_true", help="delete the copy and fetch everything again")
    s.add_argument("--status", action="store_true", help="print counts, last sync and file size; no network")
    s.set_defaults(fn=cmd_sync)

    s = sub.add_parser("audit", help="count contract violations in this repo's history")
    s.add_argument("--limit", type=int, default=200)
    s.add_argument("--timeline", action="store_true", help="also check label changes (one API call per issue)")
    s.set_defaults(fn=cmd_audit)

    s = sub.add_parser("lint-event", help="GitHub Action entry point")
    s.add_argument("--act", action="store_true"); s.set_defaults(fn=cmd_lint_event)
    return p


def main(argv: list[str] | None = None, runner_factory=Runner) -> int:
    if os.environ.get("BATON_SMOKE_MARK"):                  # setup.py smoke's proof that ticket.py ran
        Path(os.environ["BATON_SMOKE_MARK"]).touch()
    a = build_parser().parse_args(argv)
    try:
        if a.cmd == "lint":
            return cmd_lint(None, a)
        env_sig = os.environ.get("AGENT_SIGNATURE")
        if a.sig and env_sig and identity_of(a.sig) != identity_of(env_sig):
            raise ContractError(f"--as says '{a.sig}' but this session is '{env_sig}' (AGENT_SIGNATURE); "
                                "sign as the role, harness and model you are")
        root = find_root(Path.cwd().resolve())
        ctx = Ctx(root, runner_factory(root, a.dry_run), a.sig or env_sig)
        return a.fn(ctx, a) or 0
    except ContractError as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

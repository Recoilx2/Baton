"""Layer 2: whole loops run end to end through ticket.py against a fake GitHub.

Each scenario plays the orchestrator (Claude Code) and the implementer
(OpenCode) through a loop, checks the state GitHub ends in, and ends with the
contract audit (layer 3) over the whole history: zero violations. Scenarios
named after an audit finding (C1, M1, ...) reproduce that finding and prove
it's fixed. The last class breaks rules on purpose and checks the audit
catches each break.
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import re
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import LABELS, PR, SIG_CC, SIG_OC, SIG_RV, SLICE, TPL, mirror, ticket  # noqa: E402
from fake_github import FakeGitHub, FakeGitHubRunner  # noqa: E402

reports = sys.modules["ticketlib.reports"]   # cmd_next looks next_job and latest_update up here

PROJECT = {"main_branch": "main",
           "review_rounds": 2, "job_limit": "2h", "ladders_per_ticket": 2,
           "verify_command": "pytest -q"}

SPEC = """Type: spec
Part of: none
Blocked by: none

## Problem Statement
Books come out with far too few chapters.

## Solution
Cut chapters from story units.

## User Stories
1. As the owner, a standard book has 50 to 60 chapters.

## Implementation Decisions
ADR 0009: Python derives chapter counts.

## Testing Decisions
The planner's plan output is the seam.

## Children
Pending to-tickets.

## Acceptance criteria
- [ ] gate run shows chapter counts in band (probe)

## Out of scope
Stage 4 prose.
"""
DECISION = """Type: decision
Part of: #1
Blocked by: none
Door: one-way

## The decision
Keep or drop the weight field.

## Door check
- [x] the spec marks this area owner-only
- [ ] deletes or migrates data
- [ ] changes a public API, CLI behaviour or file format others rely on
- [ ] adds an external dependency or service
- [ ] spends money
- [ ] changes security, permissions or secrets

## Options
Keep it (no migration); drop it (one fewer rule).

## Recommendation
Drop it.

## What it blocks
#3.

## Acceptance criteria
- [ ] Owner's answer posted as a comment

## Out of scope
Other fields.
"""
SPEC_BRANCH = "spec/1-chapters-from-units"


def handoff(status: str, pr: int | None = None, nxt: str = "Review the PR.",
            state: str = "branch ticket/x @ abc1234") -> str:
    return f"""**Status:** {status}
**Effect:** Plans cut one chapter per story unit.
**Did:** The change; PR #{pr or 0}
**State:** {state}; worktree none; .work/tickets/x/ cleaned; written outside the project: none
**Proof:** pytest tests/ → 41 passed
**Decisions:** none
**Left:** none
**Next:** {nxt}
**Questions:** none
**Suggested skills:** bt-code-review
"""


def pr_body(closes: int | None, part_of: int, sig: str = SIG_OC) -> str:
    body = PR.replace("Part of #10", f"Part of #{part_of}").replace(
        "— implementer", f"— {ticket.identity_of(sig) or sig}")
    return body.replace("Closes #12", f"Closes #{closes}") if closes else body.replace("Closes #12\n", "")


class Sim(unittest.TestCase):
    def setUp(self):
        self.g = FakeGitHub()
        self.project = PROJECT
        self.tmp = Path(tempfile.mkdtemp())
        # `now` is looked up in each ticketlib module that calls it (and ticket re-exports it)
        self._now = {m: m.now for m in self.now_modules()}
        for m in self._now:
            m.now = lambda: self.g.now

    @staticmethod
    def now_modules():
        return [ticket] + [m for k, m in sys.modules.items() if k.startswith("ticketlib.") and hasattr(m, "now")]

    def tearDown(self):
        for m, f in self._now.items():
            m.now = f

    def file(self, text: str) -> str:
        p = self.tmp / f"f{len(list(self.tmp.iterdir()))}.md"
        p.write_text(text)
        return str(p)

    def run_as(self, sig: str, *argv: str, project=None, root=None):
        a = ticket.build_parser().parse_args(list(argv))
        ctx = ticket.Ctx.__new__(ticket.Ctx)
        ctx.root, ctx.sig = root or self.tmp / "workspace" / "demo", sig
        ctx.r = self.make_runner(ctx.root) if getattr(self, "make_runner", None) else FakeGitHubRunner(self.g)
        ctx.labels, ctx.project = LABELS, project or self.project
        if a.cmd == "next" and a.role != "owner" and not getattr(self, "fresh_session", False):
            ticket.stamp_session(ctx.root, ticket.session_identity(ctx, a.role))     # not the first `next` of a session
        cfg = ctx.root / "docs/agents/project.json"       # receipts name the current verify command
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(json.dumps(ctx.project))
        out = StringIO()
        try:
            with redirect_stdout(out):
                rc = a.fn(ctx, a)
        finally:
            self.last_output = out.getvalue()
        return rc

    def cc(self, *a): return self.run_as(SIG_CC, *a)
    def oc(self, *a): return self.run_as(SIG_OC, *a)
    def rv(self, *a): return self.run_as(SIG_RV, *a)

    def stale_copy(self):
        """A second worktree whose tracker copy is taken now: later writes never reach it."""
        other = self.tmp / "other" / "demo"
        (other / "docs/agents").mkdir(parents=True, exist_ok=True)
        mirror.sync(FakeGitHubRunner(self.g), "o/demo", root=other)
        return other

    def run_stale(self, other, sig, *argv, **kw):
        """Run a command whose tracker copy is the stale one: a refusal that read the copy would be wrong."""
        real = mirror.sync
        mirror.sync = lambda runner, repo, root=None: mirror.Mirror(mirror.mirror_path(other))
        try:
            return self.run_as(sig, *argv, root=other, **kw)
        finally:
            mirror.sync = real

    def status(self, n: int) -> list:
        return ticket.status_of(self.g.items[n]["labels"], LABELS)

    def audit(self) -> list:
        g, found = self.g, []
        issues = [g.issue_view(i) for i, x in g.items.items() if x["kind"] == "issue"]
        by_number = {i["number"]: i for i in issues}
        for i in issues:
            found += ticket.audit_issue(i, LABELS, g.now, g.items[i["number"]]["events"], "orchestrator")
        for n, x in g.items.items():
            if x["kind"] == "pr":
                found += ticket.audit_pr(g.pr_view(n), by_number, "main", "orchestrator")
        return found + ticket.audit_closed_specs(issues)

    def assert_clean(self):
        self.assertEqual(self.audit(), [], "audit found contract violations")

    # building blocks ------------------------------------------------------
    def housekeep(self, n: int = 1):
        """The session-start duty: housekeeping done and recorded on the spec."""
        self.cc("note", str(n), "--keyword", "Housekeeping", "--file", self.file("Housekeeping done."))

    def approve_spec(self, n: int = 1):
        """The owner's go-ahead on the spec, recorded as ticket.py requires before any breakdown or batch."""
        self.cc("approve-spec", str(n), "--owner", "Yes, build it")

    def approve_breakdown(self, n: int = 1):
        """A fresh reviewer approved the spec's open tickets."""
        self.cc("breakdown", str(n), "approve", "--file", self.file("approve: scope, order and size are right"))

    def batch_start(self, tickets: str, spec: str = "1"):
        """`batch start`, after the breakdown verdict it requires (recorded here unless one already covers the tickets)."""
        n = int(spec)
        state, _, last = ticket.breakdown_state(self.g.issue_view(n)["comments"])
        if state != "approve" or {int(t) for t in tickets.split(",")} - ticket.tickets_of(last):
            self.approve_breakdown(n)
        self.cc("batch", "start", "--tickets", tickets, "--spec", spec)

    def plan(self):
        """Orchestrator: spec with its integration branch, two slices (#3 blocked by #2), promoted."""
        self.cc("new", "--title", "Chapters from units", "--file", self.file(SPEC))
        self.approve_spec()
        self.cc("integration", "--spec", "1")
        self.assertIn(SPEC_BRANCH, self.g.branches)
        self.cc("new", "--title", "Cut chapters", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.cc("new", "--title", "Delete phase-size rules",
                "--file", self.file(SLICE.replace("#10", "#1").replace("Blocked by: none", "Blocked by: #2")),
                "--parent", "1", "--blocked-by", "2")
        self.cc("check", "2", "--promote")
        self.cc("check", "3", "--promote")
        self.housekeep()                                    # a session starts with housekeeping

    def next_for(self, sig, role):
        self.run_as(sig, "next", "--role", role)
        return self.last_output.strip()

    def next_err(self, sig, role, *extra):
        err = StringIO()
        with redirect_stderr(err):
            self.run_as(sig, "next", "--role", role, *extra)
        return self.last_output.strip(), err.getvalue()

    def branch_of(self, n: int) -> str:
        return f"ticket/{n}-{ticket.slug(self.g.items[n]['title'])}"

    def claim_and_pr(self, n: int, handoff_now: bool = True) -> int:
        self.oc("claim", str(n))
        self.oc_claim_output = self.last_output
        base = [l.split(": ", 1)[1] for l in self.last_output.splitlines() if l.startswith("Base:")][0]
        branch = self.branch_of(n)
        self.oc("worktree", branch, "--create", "--base", base)
        if ticket.ticket_type(self.g.items[n]["body"]) in ("bug", "fix"):
            self.g.commit(branch, base, files=["tests/test_typo.py"])  # the failing test, committed first
            self.receipt(self.g.heads[branch], exit=3, last_line="1 failed, 40 passed")
            self.g.commit(branch)                                       # then the fix
        else:
            self.g.commit(branch, base)
        pr = self.g.open_pr(f"{branch}: change", pr_body(n, 1), branch, base)
        if handoff_now:
            self.oc("handoff", str(n), "--file", self.file(self.done(pr)))
        return pr

    def gated_pr(self, files=("src/engine.py",)) -> int:
        """A reviewer-approved setup PR into main that changes `files`: the owner gate applies to a PR into main."""
        self.g.commit("setup/sync-9.9")
        pr = self.g.open_pr("Sync Baton contract 9.9", "Syncs 9.8 to 9.9.\n\n— " + (ticket.identity_of(SIG_OC) or SIG_OC),
                            "setup/sync-9.9", "main")
        self.g.items[pr]["files"] = list(files)
        self.receipt(self.g.heads["setup/sync-9.9"])
        self.approve(pr)
        return pr

    def go(self, pr: int):
        self.cc("merge", str(pr), "--owner-go-ahead", "ok")

    def receipt(self, sha: str, exit: int = 0, dirty: bool = False,
                last_line: str = "pytest -q: 41 passed"):
        """The verify receipt job.py would have left for a clean, passing run at sha."""
        root = self.tmp / "workspace" / "demo"
        d = root / ".git" / "baton" / "receipts"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{sha}.json").write_text(json.dumps({
            "sha": sha, "command": "pytest -q", "exit": exit, "dirty": dirty,
            "finished": "2026-11-21T00:00:00+00:00", "last_line": last_line, "worktree": str(root)}))

    def done(self, pr: int, commit: str | None = None) -> str:
        """A done handoff whose State names the PR's branch and, by default, its pushed head."""
        branch = self.g.items[pr]["headRefName"]
        self.receipt(self.g.heads[branch])          # code-side proof verify ran at this head
        return handoff("done", pr, state=f"branch {branch} @ {commit or self.g.heads[branch]}")

    def head_of(self, pr: int) -> str:
        return self.g.pr_view(pr)["headRefOid"]

    def approve(self, pr: int, sig=SIG_RV):
        self.run_as(sig, "review", str(pr), "start")
        self.run_as(sig, "review", str(pr), "approved", "--head", self.head_of(pr),
                    "--file", self.file("Ran it on my own inputs.\nRevert check: new tests red on the base source."))


    def approve_with_owner_words(self, pr: int):
        """The orchestrator's own verdict: it records the owner's words (no start, no reviewer)."""
        self.cc("review", str(pr), "approved", "--head", self.head_of(pr), "--owner", "the owner said ship",
                "--file", self.file("Ran it.\nRevert check: n/a (no tests changed)."))


class MainLoop(Sim):
    def test_plan_build_review_ship(self):
        self.plan()
        self.assertEqual(self.g.items[1]["labels"], {"spec"})
        with self.assertRaisesRegex(ticket.ContractError, "open blocker"):
            self.oc("claim", "3")

        # Ticket 2: one round of changes, then approved and merged.
        pr = self.claim_and_pr(2)
        self.assertIn(f"Base: {SPEC_BRANCH}", self.g.items[2]["comments"][-2]["body"])
        self.rv("review", str(pr), "start")
        self.rv("review", str(pr), "changes", "--file", self.file("- Breaks ADR 0009 (spec line 4)."))
        self.assertEqual(self.status(2), ["ready-for-agent"])
        self.oc("claim", "2")                                    # receiving the review: claim again
        self.assertIn("Resume from the last handoff", self.last_output)
        self.g.commit(self.branch_of(2))                         # push to the open PR
        self.oc("handoff", "2", "--file", self.file(self.done(pr)))
        with self.assertRaisesRegex(ticket.ContractError, "No valid Approved"):
            self.cc("merge", str(pr))
        self.approve(pr)
        self.cc("merge", str(pr))
        self.assertEqual(self.status(2), ["landed-on-integration"])

        # Ticket 3: hits the review limit, the owner decides, it resumes.
        pr3 = self.claim_and_pr(3)
        for rnd in (1, 2):
            self.rv("review", str(pr3), "start")
            self.rv("review", str(pr3), "changes", "--file", self.file(f"- Round {rnd} finding (rule 2)."))
            if rnd == 1:
                self.oc("claim", "3"); self.g.commit(self.branch_of(3))
                self.oc("handoff", "3", "--file", self.file(self.done(pr3)))
        self.assertEqual(self.status(3), ["needs-info"], "2 rounds → owner")
        with self.assertRaisesRegex(ticket.ContractError, "owner's answer"):
            self.cc("set", "3", "ready-for-agent", "--note", "resume")
        self.cc("note", "3", "--keyword", "Decided", "--file", self.file("Owner: \"keep the old field\"."))
        self.cc("set", "3", "ready-for-agent", "--note", "Owner decided; resume", "--owner", "keep the old field")
        self.oc("claim", "3")
        self.g.merge_in(self.branch_of(3), SPEC_BRANCH)          # bring the base in, never rebase
        self.oc("handoff", "3", "--file", self.file(self.done(pr3)))
        self.rv("review", str(pr3), "start")
        self.assertIn("Round 1.", self.g.items[pr3]["comments"][-1]["body"], "rounds restart after the owner decides")
        self.rv("review", str(pr3), "approved", "--head", self.head_of(pr3), "--file", self.file("Ran it.\nRevert check: new tests red on the base source."))
        self.cc("merge", str(pr3))
        self.assertEqual(self.status(3), ["landed-on-integration"])

        # Ship: final review on the integration PR, owner's go-ahead, landed tickets close on main.
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.approve(ship)                                       # the orchestrator's own final review
        with self.assertRaisesRegex(ticket.ContractError, "owner-go-ahead"):
            self.cc("merge", str(ship))
        with self.assertRaisesRegex(ticket.ContractError, "Only the orchestrator"):
            self.oc("merge", str(ship), "--owner-go-ahead", "ship it")
        with self.assertRaisesRegex(ticket.ContractError, "no Cleanup note"):
            self.cc("merge", str(ship), "--owner-go-ahead", "ship it")
        with self.assertRaisesRegex(ticket.ContractError, "orchestrator"):
            self.oc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.cc("merge", str(ship), "--owner-go-ahead", "ship it")
        self.assertEqual(self.g.items[2]["state"], "CLOSED")
        self.assertEqual(self.g.items[3]["state"], "CLOSED")
        self.assertEqual((self.g.items[1]["state"], self.g.items[1]["stateReason"]), ("CLOSED", "COMPLETED"),
                         "the spec is done, so merge closes it")
        closed = ticket.keyword_comments(self.g.items[1]["comments"], "Closed")[-1]["body"]
        self.assertIn(f"ship PR #{ship}", closed)
        self.assert_clean()

    def test_filing_tickets_lists_children_once_each(self):
        self.plan()                                  # files #2 and #3 under the spec #1
        body = self.g.items[1]["body"]
        children = ticket.parse_body(body)["sections"]["children"]
        self.assertEqual([l.strip() for l in children.splitlines() if l.strip()],
                         ["- #2 Cut chapters", "- #3 Delete phase-size rules"])
        self.assertNotIn("Pending to-tickets.", body)
        self.assertEqual(children.count("#2"), 1)
        self.assertEqual(children.count("#3"), 1)
        self.assert_clean()

    def test_batch_run_to_integration(self):
        self.plan()
        with self.assertRaisesRegex(ticket.ContractError, "Only the orchestrator"):
            self.oc("batch", "start", "--tickets", "2,3", "--spec", "1")
        self.batch_start("2,3")
        target = self.last_output.strip()
        self.assertTrue(target.startswith("batch/1-") and target in self.g.branches)
        pr = self.claim_and_pr(2)
        self.assertIn(f"Base: {target}", self.oc_claim_output)     # claim points batch tickets at the batch branch
        self.assertEqual(self.g.items[pr]["baseRefName"], target)
        self.oc("merge", str(pr), "--batch")                     # no Approved needed inside a batch
        self.assertEqual(self.status(2), ["landed-on-integration"])
        pr3 = self.claim_and_pr(3)
        self.g.items[pr3]["baseRefName"] = SPEC_BRANCH           # a PR opened against the spec branch by mistake
        with self.assertRaises(ticket.ContractError):            # the ticket's base is its batch's branch
            self.oc("merge", str(pr3), "--batch")
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 41/41")
        bpr = max(n for n, x in self.g.items.items() if x["kind"] == "pr")
        self.assertEqual((self.g.items[bpr]["headRefName"], self.g.items[bpr]["baseRefName"]), (target, SPEC_BRANCH))
        self.approve(bpr)                                        # the orchestrator reviews the whole batch
        self.cc("merge", str(bpr))
        self.assertEqual(self.g.items[bpr]["state"], "MERGED")
        self.assert_clean()


    def test_a_batch_pr_needs_both_reviewer_roles_when_reviewer2_is_set(self):
        self.plan()
        self.batch_start("2")
        self.oc("merge", str(self.claim_and_pr(2)), "--batch")
        self.cc("batch", "end", "--tickets", "2", "--spec", "1", "--probes", "pytest -q green 1/1")
        bpr = max(n for n, x in self.g.items.items() if x["kind"] == "pr")
        second = ("review", str(bpr), "approved", "--second", "--head", self.head_of(bpr),
                  "--file", self.file("Ran it.\nRevert check: n/a (no tests changed)."))
        with self.assertRaisesRegex(ticket.ContractError, "reviewer2"):
            self.run_as("reviewer#2", *second)                       # unset: there is no second role to record
        self.project = dict(PROJECT, roles={"reviewer2": {"model": "other family"}})
        self.housekeep()
        self.approve(bpr)                                            # the first reviewer alone
        with self.assertRaisesRegex(ticket.ContractError, "No valid Approved"):
            self.cc("merge", str(bpr))
        self.assertNotIn("Merge PR", self.next_for(SIG_CC, "orchestrator"))
        self.run_as(SIG_RV, *second)                                 # the same identity can't be both
        with self.assertRaisesRegex(ticket.ContractError, "No valid Approved"):
            self.cc("merge", str(bpr))
        self.run_as("reviewer#2", *second)
        self.assertIn(f"Merge PR #{bpr}", self.next_for(SIG_CC, "orchestrator"))
        self.cc("merge", str(bpr))
        self.assertEqual(self.g.items[bpr]["state"], "MERGED")

    def test_batch_start_cue_names_the_spec_and_its_pieces(self):
        self.plan()
        err = StringIO()
        with redirect_stderr(err):
            self.batch_start("2,3")
        cue = [l for l in err.getvalue().splitlines() if l.startswith("Tell the owner")]
        self.assertEqual(len(cue), 1, err.getvalue())
        self.assertIn("Chapters from units", cue[0])
        self.assertIn("Cut chapters (#2)", cue[0])

    def test_merging_a_batch_pr_with_more_of_the_spec_left_says_what_to_tell_the_owner(self):
        self.plan()
        self.batch_start("2")
        pr = self.claim_and_pr(2)
        self.oc("merge", str(pr), "--batch")
        self.assertNotIn("Tell the owner", self.last_output, "a ticket PR in a batch carries no cue")
        self.cc("batch", "end", "--tickets", "2", "--spec", "1", "--probes", "pytest -q green 1/1")
        bpr = max(n for n, x in self.g.items.items() if x["kind"] == "pr")
        self.approve(bpr)
        self.cc("merge", str(bpr))
        self.assertIn("Tell the owner", self.last_output)
        self.assertIn("Chapters from units", self.last_output)
        self.assertIn("Delete phase-size rules", self.last_output)      # what is next
        self.assertIn("Decisions", self.last_output)

    def test_merging_the_last_batch_pr_gives_no_cue_because_ship_says_it_is_ready(self):
        self.plan()
        self.batch_start("2,3")
        for n in (2, 3):
            self.oc("merge", str(self.claim_and_pr(n)), "--batch")
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 2/2")
        bpr = max(n for n, x in self.g.items.items() if x["kind"] == "pr")
        self.approve(bpr)
        self.cc("merge", str(bpr))
        self.assertNotIn("Tell the owner", self.last_output)

    def test_report_puts_titles_beside_open_and_waiting_tickets(self):
        self.plan()
        self.oc("claim", "2")
        self.oc("set", "2", "needs-info", "--note", "Which API do we stub?")
        self.cc("report")
        self.assertIn("#2 Cut chapters", self.last_output.split("## Waiting on you")[0])
        self.assertIn("#2 Cut chapters (stuck, needs-info)", self.last_output)


class RealRunner(unittest.TestCase):
    """The fake runner hid this: the real Runner built env with a keyword, so an env_extra naming
    TICKET_CONTRACT_CALL raised TypeError (6.8 pilot: `paid-run` crashed before running)."""

    def test_env_extra_overrides_the_contract_call_flag(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        code, out, _ = ticket.Runner(tmp).run_result(
            [sys.executable, "-c", "import os; print(os.environ['TICKET_CONTRACT_CALL'], os.environ['PAID_RUN'])"],
            env_extra={"PAID_RUN": "1", "TICKET_CONTRACT_CALL": "0"})
        self.assertEqual((code, out.split()), (0, ["0", "1"]))
        code, out, _ = ticket.Runner(tmp).run_result(
            [sys.executable, "-c", "import os; print(os.environ['TICKET_CONTRACT_CALL'])"])
        self.assertEqual(out.strip(), "1")


class GitRunner(FakeGitHubRunner):
    """gh answers from the fake; git runs for real in the project's checkout, and its commands are recorded."""

    def __init__(self, gh, root):
        super().__init__(gh)
        self.real, self.git_calls = ticket.Runner(root), []

    def run_result(self, args, input=None, env_extra=None):
        if args[0] == "git":
            self.git_calls.append(list(args))
            return self.real.run_result(args, input, env_extra)
        return super().run_result(args, input, env_extra)

    def run(self, args, write=False, check=True, input=None, env_extra=None):
        if args[0] == "git":
            self.git_calls.append(list(args))
            return self.real.run(args, write, check, input, env_extra)
        return super().run(args, write, check, input, env_extra)


def run_git(*args, cwd) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Tidy(Sim):
    """`ticket.py tidy` against a real repo (bare origin and a clone) and the fake GitHub."""

    def setUp(self):
        super().setUp()
        origin, self.root = self.tmp / "origin.git", self.tmp / "workspace" / "demo"
        run_git("init", "-q", "--bare", "-b", "main", str(origin), cwd=self.tmp)
        run_git("clone", "-q", str(origin), str(self.root), cwd=self.tmp)
        for k, v in (("user.name", "t"), ("user.email", "t@t")):
            run_git("config", k, v, cwd=self.root)
        (self.root / "a.txt").write_text("a\n")
        run_git("add", "-A", cwd=self.root)
        run_git("commit", "-q", "-m", "init", cwd=self.root)
        run_git("push", "-q", "origin", "main", cwd=self.root)
        self.runners = []
        self.make_runner = lambda root: self.runners.append(GitRunner(self.g, root)) or self.runners[-1]

    def wt(self, branch, commit=True, dirty=False) -> Path:
        path = self.tmp / ".worktrees" / "demo" / branch.replace("/", "-")
        run_git("worktree", "add", "-q", "-b", branch, str(path), "main", cwd=self.root)
        if commit:
            (path / f"{path.name}.txt").write_text("work\n")
            run_git("add", "-A", cwd=path)
            run_git("commit", "-q", "-m", branch, cwd=path)
        if dirty:
            (path / "scratch.txt").write_text("unsaved\n")
        return path

    def land(self, branch):
        """Merge a branch into main the way GitHub's merge button does, and push."""
        run_git("merge", "-q", "--no-ff", "-m", f"Merge {branch}", branch, cwd=self.root)
        run_git("push", "-q", "origin", "main", cwd=self.root)

    def tidy(self, *flags, root=None, project=None):
        self.cc_root = root
        self.run_as(SIG_CC, "tidy", *flags, root=root, project=project)
        return self.last_output

    def git_words(self):
        return [w for c in self.runners[-1].git_calls for w in c]

    # -- worktrees ----------------------------------------------------------
    def test_a_merged_branchs_clean_worktree_is_removed_and_the_rest_stay(self):
        merged, unmerged, fresh = self.wt("feat/merged"), self.wt("feat/open"), self.wt("feat/fresh", commit=False)
        self.land("feat/merged")
        (self.root / "b.txt").write_text("b\n")
        run_git("add", "-A", cwd=self.root); run_git("commit", "-q", "-m", "main moves", cwd=self.root)
        run_git("push", "-q", "origin", "main", cwd=self.root)
        out = self.tidy()
        self.assertFalse(merged.exists())
        self.assertTrue(unmerged.exists(), "unmerged work stays")
        self.assertTrue(fresh.exists(), "a branch cut and never committed to sits inside main's history; it stays")
        self.assertIn("worktrees: removed 1, skipped 0", out)
        self.assertIn("merged into main", out)

    def test_a_dirty_merged_worktree_is_skipped_and_reported(self):
        wt = self.wt("feat/dirty", dirty=True)
        self.land("feat/dirty")
        out = self.tidy()
        self.assertTrue(wt.exists())
        self.assertIn("worktrees: removed 0, skipped 1", out)
        self.assertIn("scratch.txt", out)

    # -- detached and prunable worktrees ------------------------------------
    def test_a_detached_worktree_is_never_removed_and_is_named(self):
        wt = self.tmp / ".worktrees" / "demo" / "review-1"
        run_git("worktree", "add", "-q", "--detach", str(wt), "main", cwd=self.root)
        out = self.tidy()
        self.assertTrue(wt.exists())
        self.assertIn("worktrees: removed 0, skipped 1", out)
        self.assertIn("detached HEAD, no branch to judge", out)

    def prunable(self, branch="feat/gone", detach=False) -> Path:
        """A worktree on `branch` (or detached from it, with a commit of its own) whose directory is gone."""
        wt = self.wt(branch)
        if detach:
            run_git("checkout", "-q", "--detach", cwd=wt)
            (wt / "more.txt").write_text("more\n")
            run_git("add", "-A", cwd=wt); run_git("commit", "-q", "-m", "more", cwd=wt)
        shutil.rmtree(wt)
        return wt

    def test_a_prunable_worktree_at_its_branchs_tip_is_removed_and_the_branch_kept(self):
        wt = self.prunable()
        out = self.tidy()
        self.assertIn("worktrees: removed 1, skipped 0", out)
        self.assertNotIn(str(wt), run_git("worktree", "list", cwd=self.root))
        self.assertIn("feat/gone", run_git("branch", "--list", "feat/gone", cwd=self.root))
        self.assertNotIn("waiting on the owner", out)

    def test_a_detached_prunable_worktree_is_kept_and_goes_to_the_owner_once(self):
        gone = [self.prunable("feat/a", detach=True), self.prunable("feat/b", detach=True)]
        admin = [Path(run_git("rev-parse", "--absolute-git-dir", cwd=self.root)) / "worktrees" / w.name for w in gone]
        out = self.tidy()
        self.assertIn("worktrees: removed 0, skipped 0", out)
        for w, a in zip(gone, admin):
            self.assertIn(str(w), run_git("worktree", "list", cwd=self.root))
            self.assertTrue((a / "logs" / "HEAD").is_file(), "its reflog survives")
            self.assertEqual(out.count(f"waiting on the owner: `git worktree remove --force {w}`"), 1)
        self.assertNotIn("prune", self.git_words())

    def test_housekeeping_lists_a_detached_prunable_worktree_under_waiting_on_the_owner(self):
        gone = self.prunable("feat/a", detach=True)
        self.plan()
        self.cc("housekeep")
        note = [c["body"] for c in self.g.items[1]["comments"] if c["body"].startswith("Housekeeping")][-1]
        self.assertIn(f"waiting on the owner: `git worktree remove --force {gone}`", note)
        self.assertIn("worktrees: removed 0, skipped 0", note)

    # -- abandoned tickets --------------------------------------------------
    def abandoned(self, commit=True, dirty=False, reason="NOT_PLANNED"):
        self.cc("new", "--title", "Chapters", "--file", self.file(SPEC))          # ticket #1
        self.g.items[1].update(state="CLOSED", stateReason=reason)
        return self.wt("ticket/1-chapters", commit=commit, dirty=dirty)

    def test_an_abandoned_tickets_worktree_goes_and_git_keeps_unmerged_work_on_its_branch(self):
        wt = self.abandoned()
        out = self.tidy()
        self.assertFalse(wt.exists())
        self.assertIn("worktrees: removed 1, skipped 0", out)
        self.assertIn("ticket #1 was closed as not planned", out)
        self.assertIn("kept branch ticket/1-chapters: git won't delete it safely", out)
        self.assertIn("ticket/1-chapters", run_git("branch", "--list", "ticket/1-chapters", cwd=self.root))
        self.assertNotIn("--force", self.git_words())
        self.assertNotIn("push", self.git_words())

    def test_an_abandoned_branch_with_nothing_on_it_is_deleted_safely(self):
        wt = self.abandoned(commit=False)
        out = self.tidy()
        self.assertFalse(wt.exists())
        self.assertIn("deleted branch ticket/1-chapters", out)
        self.assertEqual(run_git("branch", "--list", "ticket/1-chapters", cwd=self.root), "")

    def test_an_abandoned_worktree_whose_pr_closed_unmerged_goes(self):
        wt = self.abandoned()
        pr = self.g.open_pr("ticket/1-chapters: x", pr_body(1, 1), "ticket/1-chapters", "main")
        self.g.items[pr]["state"] = "CLOSED"
        self.tidy()
        self.assertFalse(wt.exists())

    def test_an_abandoned_worktree_whose_pr_is_still_open_stays(self):
        wt = self.abandoned()
        self.g.open_pr("ticket/1-chapters: x", pr_body(1, 1), "ticket/1-chapters", "main")
        self.tidy()
        self.assertTrue(wt.exists())

    def test_a_ticket_closed_as_completed_keeps_its_worktree(self):
        wt = self.abandoned(reason="COMPLETED")
        self.tidy()
        self.assertTrue(wt.exists())

    def test_a_ticket_still_open_keeps_its_worktree(self):
        wt = self.abandoned()
        self.g.items[1].update(state="OPEN", stateReason=None)
        self.tidy()
        self.assertTrue(wt.exists())

    def test_an_abandoned_worktree_with_unsaved_files_stays_and_says_why(self):
        wt = self.abandoned(dirty=True)
        out = self.tidy()
        self.assertTrue(wt.exists())
        self.assertIn("worktrees: removed 0, skipped 1", out)
        wt2 = self.tmp / ".worktrees" / "demo" / "ticket-1-chapters"
        self.assertIn(str(wt2), out)

    def test_dry_run_leaves_an_abandoned_worktree_and_its_branch(self):
        wt = self.abandoned()
        out = self.tidy("--dry-run")
        self.assertTrue(wt.exists())
        self.assertIn("would remove", out)
        self.assertNotIn("deleted branch", out)

    # -- files git can't bring back -----------------------------------------
    def merged_wt(self, name="feat/x"):
        wt = self.wt(name)
        self.land(name)
        return wt

    def put(self, wt, rel, text="data"):
        f = wt / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        return f

    def test_ignored_files_keep_the_worktree(self):
        wt = self.merged_wt()
        self.cc("new", "--title", "Chapters", "--file", self.file(SPEC))
        (self.root / ".git/info/exclude").write_text(".env\n.work/\n")
        for rel in (".env", ".work/paid-runs/7-x.log", ".work/tickets/1/handoff.md"):
            self.put(wt, rel)
        out = self.tidy()
        self.assertTrue(wt.exists())
        self.assertIn("worktrees: removed 0, skipped 1", out)
        self.assertIn(".env", out)
        self.assertTrue((wt / ".work/paid-runs/7-x.log").exists())

    def test_untracked_files_hidden_by_config_keep_the_worktree(self):
        wt = self.merged_wt()
        run_git("config", "status.showUntrackedFiles", "no", cwd=self.root)
        run_git("config", "status.showUntrackedFiles", "no", cwd=wt)
        self.put(wt, "precious.txt")
        out = self.tidy()
        self.assertTrue((wt / "precious.txt").exists())
        self.assertIn("precious.txt", out)

    def test_paid_run_logs_move_to_the_main_worktree_before_removal(self):
        wt = self.merged_wt()
        self.put(wt, ".work/paid-runs/7-x.log", "evidence")
        out = self.tidy()
        self.assertFalse(wt.exists())
        self.assertEqual((self.root / ".work/paid-runs/7-x.log").read_text(), "evidence")
        self.assertIn("worktrees: removed 1", out)

    def test_a_paid_run_log_name_clash_skips_the_worktree_and_overwrites_nothing(self):
        wt = self.merged_wt()
        self.put(wt, ".work/paid-runs/7-x.log", "new")
        self.put(self.root, ".work/paid-runs/7-x.log", "old")
        self.tidy()
        self.assertTrue((wt / ".work/paid-runs/7-x.log").exists())
        self.assertEqual((self.root / ".work/paid-runs/7-x.log").read_text(), "old")

    def test_disposable_leftovers_do_not_stop_removal(self):
        wt = self.merged_wt()
        self.cc("new", "--title", "Chapters", "--file", self.file(SPEC))
        self.g.items[1]["state"] = "CLOSED"
        self.put(wt, ".work/tickets/1/body.md")
        self.put(wt, ".work/jobs/a.log")
        self.put(wt, "pkg/__pycache__/m.cpython-312.pyc")
        self.put(wt, "stray.pyc")
        self.tidy()
        self.assertFalse(wt.exists())

    def test_a_modified_tracked_file_keeps_the_worktree_even_where_the_name_looks_disposable(self):
        wt = self.wt("feat/x")
        self.put(wt, "fixture.pyc", "v1")
        run_git("add", "-A", cwd=wt); run_git("commit", "-q", "-m", "pyc", cwd=wt)
        self.land("feat/x")
        self.put(wt, "fixture.pyc", "v2")
        self.tidy()
        self.assertEqual((wt / "fixture.pyc").read_text(), "v2")

    def test_a_nested_repo_keeps_the_worktree_and_tidy_goes_on(self):
        wt, other = self.merged_wt("feat/x"), self.merged_wt("feat/y")
        self.cc("new", "--title", "Chapters", "--file", self.file(SPEC))
        self.g.items[1]["state"] = "CLOSED"
        for d, rel in ((wt, ".work/jobs/clone"), (wt, ".work/tickets/1/repo")):
            run_git("init", "-q", str(d / rel), cwd=self.tmp)
            self.put(d, rel + "/f.txt")
            run_git("-c", "user.name=t", "-c", "user.email=t@t", "add", "-A", cwd=d / rel)
            run_git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "n", cwd=d / rel)
        out = self.tidy()
        self.assertTrue(wt.exists(), "a nested repo can't be recreated")
        self.assertIn(".work/jobs/clone/", out)
        self.assertFalse(other.exists(), "tidy went on to the next worktree")

    def test_an_error_clearing_one_worktree_keeps_it_and_tidy_goes_on(self):
        wt, other = self.merged_wt("feat/x"), self.merged_wt("feat/y")
        f = self.put(wt, ".work/jobs/a.log")
        real = Path.unlink

        def flaky(p, *a, **k):
            if p == f:
                raise PermissionError("denied")
            return real(p, *a, **k)
        with mock.patch.object(Path, "unlink", flaky):
            out = self.tidy()
        self.assertTrue(wt.exists())
        self.assertIn("denied", out)
        self.assertFalse(other.exists())

    def test_only_bytecode_files_are_disposable_under_pycache(self):
        wt = self.merged_wt()
        self.put(wt, "data/__pycache__/notes.txt")
        self.tidy()
        self.assertTrue((wt / "data/__pycache__/notes.txt").exists())

    def test_a_skip_worktree_or_assume_unchanged_edit_keeps_the_worktree(self):
        for flag in ("--skip-worktree", "--assume-unchanged"):
            with self.subTest(flag=flag):
                name = flag[2:6] + ".txt"
                wt = self.wt("feat/" + flag[2:6])
                self.put(wt, name, "v1")
                run_git("add", "-A", cwd=wt); run_git("commit", "-q", "-m", "t", cwd=wt)
                self.land("feat/" + flag[2:6])
                run_git("update-index", flag, name, cwd=wt)
                self.put(wt, name, "v2")
                out = self.tidy()
                self.assertEqual((wt / name).read_text(), "v2")
                self.assertIn(name, out)

    def test_an_open_tickets_dir_keeps_the_worktree(self):
        wt = self.merged_wt()
        self.cc("new", "--title", "Chapters", "--file", self.file(SPEC))
        self.put(wt, ".work/tickets/1/handoff.md")
        self.tidy()
        self.assertTrue((wt / ".work/tickets/1/handoff.md").exists())

    def test_removal_never_forces(self):
        self.wt("feat/a"); self.land("feat/a")
        self.tidy()
        self.assertIn("remove", self.git_words())
        self.assertNotIn("--force", self.git_words())
        self.assertNotIn("-f", self.git_words())
        self.assertNotIn("prune", self.git_words(), "git worktree remove cleans up after itself; tidy never prunes")

    def test_the_current_worktree_is_never_removed(self):
        here = self.wt("feat/here"); self.land("feat/here")
        out = self.tidy(root=here)
        self.assertTrue(here.exists())
        self.assertIn("the current worktree", out)

    def test_a_branch_whose_pr_merged_is_removed_only_if_it_has_nothing_newer(self):
        squashed, extended = self.wt("feat/squashed"), self.wt("feat/extended")
        for path, branch in ((squashed, "feat/squashed"), (extended, "feat/extended")):
            self.g.commit(branch)
            pr = self.g.open_pr(f"{branch}: change", "Closes #99", branch, "main")
            self.g.heads[branch] = run_git("rev-parse", "HEAD", cwd=path)
            self.g.items[pr].update(state="MERGED", mergedAt=self.g.iso())
        (extended / "later.txt").write_text("after the merge\n")
        run_git("add", "-A", cwd=extended); run_git("commit", "-q", "-m", "later", cwd=extended)
        self.tidy()
        self.assertFalse(squashed.exists())
        self.assertTrue(extended.exists(), "commits newer than the merged PR's head stay")

    def test_dry_run_removes_nothing_and_says_what_it_would(self):
        wt = self.wt("feat/a"); self.land("feat/a")
        out = self.tidy("--dry-run")
        self.assertTrue(wt.exists())
        self.assertIn("worktrees: would remove 1", out)
        self.assertIn("would remove", out)
        self.assertNotIn("prune", self.git_words())

    # -- ticket dirs, receipts, logs ----------------------------------------
    def test_only_closed_tickets_lose_their_work_dir(self):
        self.cc("new", "--title", "Chapters", "--file", self.file(SPEC))
        self.cc("new", "--title", "Other", "--file", self.file(SPEC))
        for n in (1, 2):
            d = self.root / ".work" / "tickets" / str(n)
            d.mkdir(parents=True); (d / "body.md").write_text("x")
        self.g.items[1]["state"] = "CLOSED"
        out = self.tidy()
        self.assertFalse((self.root / ".work/tickets/1").exists())
        self.assertTrue((self.root / ".work/tickets/2").exists(), "an open ticket's dir stays")
        self.assertIn("ticket dirs: removed 1", out)

    def test_receipts_of_unreachable_commits_go(self):
        tip = run_git("rev-parse", "HEAD", cwd=self.root)
        run_git("checkout", "-q", "-b", "gone", cwd=self.root)
        (self.root / "g.txt").write_text("g\n")
        run_git("add", "-A", cwd=self.root); run_git("commit", "-q", "-m", "orphan", cwd=self.root)
        orphan = run_git("rev-parse", "HEAD", cwd=self.root)
        run_git("checkout", "-q", "main", cwd=self.root)
        run_git("branch", "-q", "-D", "gone", cwd=self.root)
        absent = "ab" * 20
        for sha in (tip, orphan, absent):
            self.receipt(sha)
        out = self.tidy()
        left = {p.stem for p in (self.root / ".git/baton/receipts").glob("*.json")}
        self.assertEqual(left, {tip})
        self.assertIn("verify receipts: removed 2", out)

    def test_a_receipt_for_a_commit_a_tag_or_detached_worktree_reaches_stays(self):
        def orphan(name):
            run_git("checkout", "-q", "-b", name, cwd=self.root)
            (self.root / f"{name}.txt").write_text(name)
            run_git("add", "-A", cwd=self.root); run_git("commit", "-q", "-m", name, cwd=self.root)
            sha = run_git("rev-parse", "HEAD", cwd=self.root)
            run_git("checkout", "-q", "main", cwd=self.root)
            run_git("branch", "-q", "-D", name, cwd=self.root)
            return sha
        tagged, detached, gone = orphan("t1"), orphan("t2"), orphan("t3")
        run_git("tag", "keepme", tagged, cwd=self.root)
        run_git("worktree", "add", "-q", "--detach", str(self.tmp / "det"), detached, cwd=self.root)
        for sha in (tagged, detached, gone):
            self.receipt(sha)
        self.tidy()
        left = {p.stem for p in (self.root / ".git/baton/receipts").glob("*.json")}
        self.assertEqual(left, {tagged, detached})

    def test_relay_logs_keep_the_newest_n_per_identity_and_paid_runs_stay(self):
        relay = self.root / ".work" / "relay" / "implementer"
        relay.mkdir(parents=True)
        for i in range(1, 26):
            (relay / f"{i:03d}.md").write_text("p"); (relay / f"{i:03d}.log").write_text("l")
        (relay / "relay.log").write_text("the relay's own")
        paid = self.root / ".work" / "paid-runs"
        paid.mkdir(parents=True); (paid / "7-20261121T000000Z.log").write_text("evidence")
        out = self.tidy()
        self.assertEqual(sorted(p.name for p in relay.glob("*.md"))[0], "006.md")
        self.assertEqual(len(list(relay.glob("*.log"))), 21, "20 session logs and relay.log")
        self.assertTrue((paid / "7-20261121T000000Z.log").exists())
        self.assertIn("relay session logs: removed 10 files", out)
        self.assertIn("paid-run logs: kept 1", out)
        self.tidy(project=dict(PROJECT, keep_session_logs=3))
        self.assertEqual(len(list(relay.glob("*.md"))), 3)
        with self.assertRaisesRegex(ticket.ContractError, "keep_session_logs"):
            self.tidy(project=dict(PROJECT, keep_session_logs=0))


class SetupPRs(Sim):
    """Sync and setup PRs (setup/*) carry no ticket but merge through `merge` like any PR into main."""

    def open_setup(self, base="main"):
        self.g.commit("setup/sync-9.9")
        return self.g.open_pr("Sync Baton contract 9.9", "Syncs 9.8 to 9.9.\n\n— " + (ticket.identity_of(SIG_CC) or SIG_CC), "setup/sync-9.9", base)

    def test_setup_pr_merges_with_review_verify_and_go_ahead(self):
        pr = self.open_setup()
        with self.assertRaisesRegex(ticket.ContractError, "No valid Approved"):
            self.cc("merge", str(pr), "--owner-go-ahead", "ok")
        self.approve(pr)                                         # 7.12: the orchestrator posts a fresh reviewer's verdict on its own setup PR
        with self.assertRaisesRegex(ticket.ContractError, "owner-go-ahead"):
            self.cc("merge", str(pr))
        with self.assertRaisesRegex(ticket.ContractError, "Only the orchestrator"):
            self.oc("merge", str(pr), "--owner-go-ahead", "ok")
        self.cc("merge", str(pr), "--owner-go-ahead", "land the sync")
        self.assertEqual(self.g.items[pr]["state"], "MERGED")
        self.assertIn('Owner go-ahead: "land the sync"', self.last_output)

    def sync_versions(self, old: str, new: str):
        self.g.contract_versions.update({"main": old, "setup/sync-9.9": new})

    def test_next_offers_a_review_of_an_unreviewed_setup_pr_and_then_its_merge_when_the_sync_is_minor(self):
        self.sync_versions("9.8", "9.9")
        pr = self.open_setup()
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith(f"Review PR #{pr} "))
        self.approve(pr)
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith(f"Merge PR #{pr}:"))
        self.cc("merge", str(pr))
        self.assertEqual(self.g.items[pr]["state"], "MERGED")

    def test_next_offers_the_merge_of_a_minor_sync_the_orchestrator_approved_on_its_own_pr(self):
        self.sync_versions("9.8", "9.9")
        pr = self.open_setup()
        self.approve_with_owner_words(pr)                       # the orchestrator's own verdict, from the owner's words
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith(f"Merge PR #{pr}:"))
        self.cc("merge", str(pr))
        self.assertEqual(self.g.items[pr]["state"], "MERGED")

    def test_a_major_sync_is_reviewed_and_then_waits_on_the_owner_not_in_a_merge_job(self):
        self.sync_versions("9.8", "10.0")
        pr = self.open_setup()
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith(f"Review PR #{pr} "))
        self.approve(pr)
        out, err = self.next_err(SIG_CC, "orchestrator")
        self.assertEqual(out, "")
        self.assertIn(f"Only the owner can unblock what is left: PR #{pr} Sync Baton contract 9.9 (into main)", err)

    def test_the_card_lists_a_major_sync_as_waiting_on_the_owner_and_a_minor_one_not(self):
        pr = self.open_setup()
        self.approve(pr)
        for new, waits in (("9.9", False), ("10.0", True)):
            self.sync_versions("9.8", new)
            self.run_as(SIG_CC, "card")
            self.assertEqual(f"PR #{pr} Sync Baton contract 9.9 (into main)" in self.last_output, waits, self.last_output)

    def test_a_sync_that_fixes_a_baton_fault_merges_and_next_never_promotes_the_fault(self):
        self.cc("new", "--title", "A Baton fault", "--file", self.file(SLICE.replace("Part of: #10", "Part of: none")),
                "--label", "baton")
        fault = max(self.g.items)
        self.assertNotIn(f"Promote #{fault}", self.next_for(SIG_CC, "orchestrator"))
        self.cc("housekeep")
        self.assertEqual(self.status(fault), [], "the routine loop leaves it alone too")
        with self.assertRaisesRegex(ticket.ContractError, "never promoted"):
            self.cc("check", str(fault), "--promote")
        self.g.commit("setup/sync-9.9")
        pr = self.g.open_pr("Sync Baton contract 9.9", f"Syncs 9.8 to 9.9 (fixes #{fault}).\n\n— "
                            + (ticket.identity_of(SIG_CC) or SIG_CC), "setup/sync-9.9", "main")
        self.approve(pr)
        self.cc("merge", str(pr), "--owner-go-ahead", "land the sync")
        self.assertEqual(self.g.items[pr]["state"], "MERGED")

    def test_next_reviews_and_then_merges_a_sync_that_fixes_a_baton_fault(self):
        self.cc("new", "--title", "A Baton fault", "--file", self.file(SLICE.replace("Part of: #10", "Part of: none")),
                "--label", "baton")
        fault = max(self.g.items)
        self.sync_versions("9.8", "9.9")
        self.g.commit("setup/sync-9.9")
        pr = self.g.open_pr("Sync Baton contract 9.9", f"Syncs 9.8 to 9.9 (fixes #{fault}).\n\n\u2014 "
                            + (ticket.identity_of(SIG_CC) or SIG_CC), "setup/sync-9.9", "main")
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith(f"Review PR #{pr} "), "the fault has no status to wait on")
        self.approve(pr)
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith(f"Merge PR #{pr}:"))

    def test_a_changes_verdict_on_a_sync_that_fixes_a_baton_fault_leaves_the_fault_alone(self):
        self.cc("new", "--title", "A Baton fault", "--file", self.file(SLICE.replace("Part of: #10", "Part of: none")),
                "--label", "baton")
        fault = max(self.g.items)
        self.g.commit("setup/sync-9.9")
        pr = self.g.open_pr("Sync Baton contract 9.9", f"Syncs 9.8 to 9.9 (fixes #{fault}).\n\n\u2014 "
                            + (ticket.identity_of(SIG_CC) or SIG_CC), "setup/sync-9.9", "main")
        self.rv("review", str(pr), "start")
        self.rv("review", str(pr), "changes", "--file", self.file("- The version line is wrong."))
        self.assertTrue(ticket.keyword_comments(self.g.items[pr]["comments"], ticket.KW_CHANGES), "the verdict is recorded")
        self.assertEqual(self.status(fault), [], "a Baton fault never goes through a review")
        self.assertEqual(ticket.keyword_comments(self.g.items[fault]["comments"], "Status"), [])

    def test_the_body_job_offers_sending_a_ticket_back_only_for_a_pr_that_closes_one(self):
        pr = self.open_setup(base=SPEC_BRANCH)                   # a setup PR merges into main only: a body problem, no ticket
        self.approve(pr)
        self.assertNotIn("ready-for-agent", self.next_for(SIG_CC, "orchestrator"))

    def counted(self, count, run):
        """The gh calls (their first four words) `run()` makes."""
        seen, real = [], FakeGitHubRunner.run

        def counting(runner, args, *a, **k):
            seen.append(tuple(args[:count]))
            return real(runner, args, *a, **k)
        FakeGitHubRunner.run = counting
        try:
            run()
        finally:
            FakeGitHubRunner.run = real
        return seen

    def test_next_reads_a_prs_files_once_though_the_idle_note_asks_about_it_again(self):
        self.sync_versions("9.8", "10.0")                         # a MAJOR sync: only the owner's yes is left, which the note names
        pr = self.open_setup()
        self.approve(pr)
        seen = self.counted(4, lambda: self.next_err(SIG_CC, "orchestrator"))
        self.assertEqual(seen.count(("gh", "pr", "diff", str(pr))), 1)

    def test_a_specs_branch_is_read_once_per_process_however_many_of_its_tickets_ask(self):
        self.plan()
        ctx = ticket.Ctx.__new__(ticket.Ctx)
        ctx.root, ctx.sig, ctx.r, ctx.labels, ctx.project = self.tmp / "workspace" / "demo", SIG_CC, FakeGitHubRunner(self.g), LABELS, self.project
        tickets = [ctx.issue(2), ctx.issue(3)]
        seen = self.counted(4, lambda: [ctx.spec_branch(t) for t in tickets * 2])
        self.assertEqual(seen.count(("gh", "issue", "view", "1")), 1)

    def test_the_other_role_may_still_review_it(self):
        pr = self.open_setup()
        self.approve(pr)
        self.cc("merge", str(pr), "--owner-go-ahead", "ok")
        self.assertEqual(self.g.items[pr]["state"], "MERGED")
        self.assert_clean()

    def test_an_implementer_cannot_review_a_setup_pr(self):
        self.g.commit("setup/profile")
        pr = self.g.open_pr("Profile", "Fix.\n\n— " + (ticket.identity_of(SIG_OC) or SIG_OC), "setup/profile", "main")
        with self.assertRaisesRegex(ticket.ContractError, "records its own verdict"):
            self.approve(pr, sig=SIG_OC)
        self.approve(pr)                                         # a reviewer may
        self.cc("merge", str(pr), "--owner-go-ahead", "ok")
        self.assert_clean()

    def test_a_base_merge_keeps_the_orchestrators_own_verdict(self):
        pr = self.open_setup()
        self.approve_with_owner_words(pr)
        self.g.commit("main")                                    # main moved on
        self.cc("merge", str(pr), "--owner-go-ahead", "ok")
        self.assertIn("Base merged by ticket.py", self.last_output)
        self.assertEqual(self.g.items[pr]["state"], "MERGED")

    def test_a_minor_sync_needs_no_go_ahead_but_a_major_one_does(self):
        pr = self.open_setup()
        self.approve(pr)
        self.g.contract_versions.update({"main": "9.8", "setup/sync-9.9": "10.0"})
        with self.assertRaisesRegex(ticket.ContractError, "owner-go-ahead"):
            self.cc("merge", str(pr))                            # MAJOR: the owner decides
        self.g.contract_versions["setup/sync-9.9"] = "9.7"
        with self.assertRaisesRegex(ticket.ContractError, "owner-go-ahead"):
            self.cc("merge", str(pr))                            # backwards is never routine
        self.g.contract_versions["setup/sync-9.9"] = "9.8.1"
        self.cc("merge", str(pr))                                # a patch release is routine too
        self.assertEqual(self.g.items[pr]["state"], "MERGED")
        self.assertIn("MINOR contract sync 9.8 → 9.8.1", self.last_output)

    def resume_sync(self, before: str, after: str, go_ahead=None):
        """A sync PR merged on GitHub; the bookkeeping stopped. Both branch tips now show the new version."""
        pr = self.open_setup()
        self.approve(pr)
        self.g.contract_versions.update({"main": before, "setup/sync-9.9": after})
        with mock.patch("ticketlib.merge.main_into_open_branches"):
            self.cc("merge", str(pr), "--owner-go-ahead", go_ahead or "ok")
        sha = self.g.items[pr]["mergeCommit"]["oid"]
        self.g.contract_versions.update({"main": after, f"{sha}^1": before, sha: after})
        return pr

    def test_a_resumed_minor_sync_finishes_without_a_go_ahead(self):
        pr = self.resume_sync("9.8", "9.9")
        with mock.patch("ticketlib.merge.main_into_open_branches") as called:
            self.cc("merge", str(pr))
        called.assert_called_once()
        self.assertIn("MINOR contract sync 9.8 → 9.9", self.last_output)

    def test_a_resumed_major_sync_still_needs_the_go_ahead(self):
        pr = self.resume_sync("9.8", "10.0")
        with self.assertRaisesRegex(ticket.ContractError, "owner-go-ahead"):
            self.cc("merge", str(pr))

    def test_merging_a_setup_pr_merges_main_into_the_open_branches(self):
        pr = self.open_setup()
        self.approve(pr)
        with mock.patch("ticketlib.merge.main_into_open_branches") as called:
            self.cc("merge", str(pr), "--owner-go-ahead", "land it")
        called.assert_called_once()

    def test_only_sync_branches_skip_the_go_ahead(self):
        self.g.commit("setup/profile")
        pr = self.g.open_pr("Profile fix", "Fix.\n\n— " + (ticket.identity_of(SIG_CC) or SIG_CC), "setup/profile", "main")
        self.approve(pr)
        self.g.contract_versions.update({"main": "9.8", "setup/profile": "9.9"})
        with self.assertRaisesRegex(ticket.ContractError, "owner-go-ahead"):
            self.cc("merge", str(pr))

    def test_setup_pr_merges_into_main_only(self):
        pr = self.open_setup(base=SPEC_BRANCH)
        self.approve(pr)
        with self.assertRaisesRegex(ticket.ContractError, "merges into main only"):
            self.cc("merge", str(pr))


class AuditFindingsFixed(Sim):
    def test_C1_merge_checks_before_writing(self):
        self.plan()
        pr = self.claim_and_pr(2, handoff_now=False)            # PR open, ticket still in-progress
        self.approve(pr)
        with self.assertRaisesRegex(ticket.ContractError, "not needs-review"):
            self.cc("merge", str(pr))
        self.assertEqual(self.g.items[pr]["state"], "OPEN", "nothing was merged")

    def test_next_offers_no_merge_that_merge_refuses_for_the_body_and_says_what_merge_says(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith(f"Merge PR #{pr}:"))
        self.g.items[pr]["body"] = "Closes #2"                  # edited after the review: no longer a PR body the contract takes
        self.g.raw_comment(pr, "Note\n\nunrelated activity")      # the copy re-reads the PR
        with self.assertRaisesRegex(ticket.ContractError, "doesn.t match the contract") as refused:
            self.cc("merge", str(pr))
        job = self.next_for(SIG_CC, "orchestrator")
        self.assertFalse(job.startswith("Merge PR"))
        self.assertIn(str(refused.exception), job, "the job carries merge's own refusal")

    def test_a_stale_pr_into_an_ended_batch_neither_repeats_a_job_nor_hides_another_prs_review(self):
        self.plan()
        stale = self.claim_and_pr(2)
        self.g.items[stale]["baseRefName"] = "batch/1-20260101"   # its batch ended; the ticket is no longer in one
        self.cc("new", "--title", "Fourth", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        fourth = max(k for k, v in self.g.items.items() if v["kind"] == "issue")
        self.cc("check", str(fourth), "--promote")
        pr = self.claim_and_pr(fourth)
        self.assertIn("ticket.py set 2 ready-for-agent", self.next_for(SIG_CC, "orchestrator"), "the stale PR is its ticket's own: sent back")
        self.cc("set", "2", "ready-for-agent", "--note", "its PR is into an ended batch")
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith(f"Review PR #{pr} "))
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith(f"Review PR #{pr} "), "and the send-back doesn't come again")

    def test_C1_changes_after_approval_block_merge(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.rv("review", str(pr), "changes", "--file", self.file("- Late finding (rule 1)."))
        with self.assertRaisesRegex(ticket.ContractError, "not needs-review"):     # the changes verdict sent the ticket back
            self.cc("merge", str(pr))
        labels = self.g.items[2]["labels"]                        # back in review by hand, on the same head: only the verdict rule is left
        labels.discard("ready-for-agent"), labels.add("needs-review")
        with self.assertRaisesRegex(ticket.ContractError, "No valid Approved"):
            self.cc("merge", str(pr))

    def test_M4_approval_is_for_one_commit(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.commit(self.branch_of(2))                          # pushed after the approval
        with self.assertRaisesRegex(ticket.ContractError, "No valid Approved"):
            self.cc("merge", str(pr))

    def test_a_clean_base_merge_keeps_the_approval(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.commit(SPEC_BRANCH)                                # the base moved on
        old, moved = self.g.heads[self.branch_of(2)], set(self.g.branches[SPEC_BRANCH])
        self.cc("merge", str(pr))
        self.assertIn("Base merged by ticket.py; approved diff unchanged (patch-id ", self.last_output)
        self.assertIn("verify green", self.last_output)
        self.assertNotEqual(self.g.heads[self.branch_of(2)], old, "ticket.py pushed the merge commit")
        self.assertTrue(moved <= self.g.branches[self.branch_of(2)])
        self.assertEqual(self.status(2), ["landed-on-integration"])
        note = ticket.keyword_comments(self.g.items[pr]["comments"], "Base merged")[-1]["body"]
        self.assertIn(f"From: {old}", note)
        self.assert_clean()

    def test_base_merge_conflict_is_refused(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.commit(SPEC_BRANCH)
        self.g.merge_conflict = True
        with self.assertRaisesRegex(ticket.ContractError, "conflicts"):
            self.cc("merge", str(pr))
        self.assertEqual(self.status(2), ["needs-review"])

    def test_base_merge_that_changes_the_diff_needs_a_new_review(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.commit(SPEC_BRANCH)
        self.g.merge_alters_patch = True
        old = self.g.heads[self.branch_of(2)]
        with self.assertRaisesRegex(ticket.ContractError, "no longer the approved diff"):
            self.cc("merge", str(pr))
        self.assertEqual(self.g.heads[self.branch_of(2)], old, "nothing was pushed")

    def test_base_merge_with_failing_verify_is_refused(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.commit(SPEC_BRANCH)
        self.g.verify_fails = True
        old = self.g.heads[self.branch_of(2)]
        with self.assertRaisesRegex(ticket.ContractError, "Verify failed in a scratch worktree"):
            self.cc("merge", str(pr))
        self.assertEqual(self.g.heads[self.branch_of(2)], old)
        self.g.verify_fails = False
        with self.assertRaisesRegex(ticket.ContractError, "set verify_command"):
            self.run_as(SIG_CC, "merge", str(pr), project=dict(PROJECT, verify_command=""))

    def test_a_base_merge_not_made_by_ticket_py_voids_the_approval(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.commit(SPEC_BRANCH)
        self.g.merge_in(self.branch_of(2), SPEC_BRANCH)           # the implementer's own merge: a new head
        with self.assertRaisesRegex(ticket.ContractError, "No valid Approved"):
            self.cc("merge", str(pr))
        self.approve(pr)
        self.cc("merge", str(pr))
        self.assert_clean()

    def test_approval_covers_only_heads_from_notes_chained_to_it(self):
        pr = {"headRefOid": "h2", "body": "— implementer · OpenCode · X", "comments": [
            {"body": "Approved\n\nHead: h0\n\n— orchestrator · Claude Code · Y", "createdAt": "2026-01-01T00:00:01Z"},
            {"body": "Base merged\n\nFrom: h0\nHead: h1\n\n— orchestrator · Claude Code · Y", "createdAt": "2026-01-01T00:00:02Z"},
            {"body": "Base merged\n\nFrom: h1\nHead: h2\n\n— orchestrator · Claude Code · Y", "createdAt": "2026-01-01T00:00:03Z"}]}
        self.assertTrue(ticket.valid_approval(pr, False))
        pr["comments"][1]["body"] = pr["comments"][1]["body"].replace("From: h0", "From: hX")
        self.assertIsNone(ticket.valid_approval(pr, False))

    def test_batch_merge_brings_the_base_in_itself(self):
        self.plan()
        self.batch_start("2")
        target = [b for b in self.g.branches if b.startswith("batch/")][0]
        pr = self.claim_and_pr(2)
        self.g.commit(target)                                     # a sibling landed first
        self.oc("merge", str(pr), "--batch")
        self.assertIn("Base merged by ticket.py", self.last_output)
        self.assertEqual(self.status(2), ["landed-on-integration"])

    def test_M1_forged_moves_are_refused(self):
        self.plan()
        pr = self.claim_and_pr(2)
        with self.assertRaisesRegex(ticket.ContractError, "set by `ticket.py merge`"):
            self.oc("set", "2", "landed-on-integration", "--note", "x")
        with self.assertRaisesRegex(ticket.ContractError, "set by `ticket.py claim`"):
            self.cc("set", "3", "in-progress", "--note", "x")
        with self.assertRaisesRegex(ticket.ContractError, "written only by its own"):
            self.oc("note", "2", "--keyword", "Batch", "--file", self.file("Target: spec/1-x"))
        for who in (self.cc, self.oc):                            # a hand-written Base merged note is refused too
            with self.assertRaisesRegex(ticket.ContractError, "written only by its own"):
                who("note", "2", "--keyword", "Base merged", "--file", self.file("From: a\nHead: b\nBase: main"))
        with self.assertRaisesRegex(ticket.ContractError, "Only the orchestrator"):
            self.oc("note", "2", "--keyword", "Decided", "--file", self.file("I decided."))
        with self.assertRaisesRegex(ticket.ContractError, "batch/\\* branch only"):
            self.oc("merge", str(pr), "--batch")
        self.rv("review", str(pr), "start")
        self.rv("review", str(pr), "changes", "--file", self.file("- x (rule 1)."))
        self.oc("claim", "2")
        with self.assertRaisesRegex(ticket.ContractError, "only the claimant hands off"):
            self.cc("handoff", "2", "--file", self.file(self.done(pr)))
        with self.assertRaisesRegex(ticket.ContractError, "implementer may only"):
            self.oc("set", "3", "needs-info", "--note", "x")
        self.assert_clean()

    def test_M3_worktree_reuses_existing_branches(self):
        self.plan()
        self.g.branches["ticket/2-cut-chapters"] = set(self.g.branches["main"])  # on origin only
        self.oc("worktree", "ticket/2-cut-chapters", "--create")
        self.assertIn("--track", self.g.worktrees[-1][1])
        self.g.local_branches.add("ticket/9-x")
        self.oc("worktree", "ticket/9-x", "--create")
        self.assertNotIn("-b", self.g.worktrees[-1][1].split())
        with self.assertRaisesRegex(ticket.ContractError, "pass --base"):
            self.oc("worktree", "ticket/10-new", "--create")

    def test_M6_unpromoted_tickets_are_found(self):
        self.plan()
        self.oc("new", "--title", "Bug found", "--file", self.file(SLICE.replace("#10", "#1")), "--from", "2")
        self.g.tick(25 * 60)
        self.assertIn("unpromoted", [c for c, _ in self.audit()])
        self.cc("check", "4", "--promote")
        self.assertNotIn("unpromoted", [c for c, _ in self.audit()])

    def test_M9_rounds_restart_after_owner_decides(self):
        self.plan()
        pr = self.claim_and_pr(2)
        for _ in range(2):
            self.rv("review", str(pr), "start")
            self.rv("review", str(pr), "changes", "--file", self.file("- y (rule 1)."))
            if self.status(2) == ["ready-for-agent"]:
                self.oc("claim", "2"); self.g.commit(self.branch_of(2))
                self.oc("handoff", "2", "--file", self.file(self.done(pr)))
        self.assertEqual(self.status(2), ["needs-info"])
        self.cc("note", "2", "--keyword", "Decided", "--file", self.file("Owner: \"accept as is\"."))
        self.cc("set", "2", "needs-review", "--note", "Owner accepts as is", "--owner", "accept as is")
        self.approve(pr)
        self.cc("merge", str(pr))
        self.assertEqual(self.status(2), ["landed-on-integration"])
        self.assert_clean()

    def test_ladder_ceiling(self):
        self.plan()
        self.oc("claim", "2")
        self.oc("note", "2", "--keyword", "Ladder", "--file", self.file("pytest red: test_cut"))
        self.oc("note", "2", "--keyword", "Ladder", "--file", self.file("pytest red: test_cut again"))
        with self.assertRaisesRegex(ticket.ContractError, "used its 2 failure ladders"):
            self.oc("note", "2", "--keyword", "Ladder", "--file", self.file("third"))

    def test_decisions_are_not_claimable(self):
        self.plan()
        self.cc("new", "--title", "Weight field", "--file", self.file(DECISION))
        self.cc("check", "4", "--promote")
        self.assertEqual(self.status(4), ["needs-info"], "a decision waits on the owner, not on an agent")
        with self.assertRaisesRegex(ticket.ContractError, "decision is never claimed"):
            self.oc("claim", "4")

    def test_handoff_cannot_leave_needs_info(self):
        self.plan()
        self.oc("claim", "2")
        self.oc("set", "2", "needs-info", "--note", "Which API do we stub?")
        for status in ("partial", "done"):
            with self.subTest(status=status), self.assertRaisesRegex(ticket.ContractError, "waiting on the owner"):
                self.oc("handoff", "2", "--file", self.file(handoff(status, 9)))
        self.assertEqual(self.status(2), ["needs-info"])
        self.oc("handoff", "2", "--file", self.file(handoff("stuck", nxt="Stub the API once the owner picks one.")))
        self.assertEqual(self.status(2), ["needs-info"])
        self.assert_clean()

    def test_stale_skips_unclaimed_and_ignores_elapsed_time(self):
        self.plan()
        self.oc("claim", "2")
        self.g.raw_label(3, "in-progress")                        # broken: in-progress, no claim
        self.g.tick(25 * 60)                                      # time alone never makes a claim stale
        self.cc("stale", "--release")
        self.assertIn("no active claim (skipped", self.last_output)
        self.assertEqual(self.status(2), ["in-progress"])

    def test_stale_reads_all_comments_from_the_copy_without_gh_lists(self):
        self.plan()
        self.oc("claim", "2")
        for _ in range(101):                                      # push the Claimed note out of list's last 100
            self.g.raw_comment(2, "Note\n\nunrelated activity")
        real, calls = FakeGitHubRunner.json, []
        def record(runner, args):
            if args[1:3] == ["issue", "list"]:
                calls.append(args)
            return real(runner, args)
        FakeGitHubRunner.json = record
        try:
            self.cc("stale")
        finally:
            FakeGitHubRunner.json = real
        self.assertEqual(calls, [])             # the copy holds open and closed tickets and all comments
        self.assertNotIn("no active claim", self.last_output)
        self.assertIn("No stale claims.", self.last_output)

    def test_renamed_ticket_keeps_the_branch_from_its_first_claim(self):
        self.plan()
        self.oc("claim", "2")
        self.assertIn("ticket/2-cut-chapters", self.last_output)
        self.cc("release", "2")
        self.g.items[2]["title"] = "Cut chapters from units again"
        self.oc("claim", "2")
        self.assertIn("ticket/2-cut-chapters", self.last_output)
        self.assertNotIn("ticket/2-cut-chapters-from-units-again", self.last_output)
        self.assert_clean()

    def test_notify_gives_a_shell_wrapper_the_message_in_its_environment(self):
        project = dict(PROJECT, notify_command="notify-test {message}")
        self.plan()
        self.run_as(SIG_OC, "claim", "2", project=project)
        self.run_as(SIG_OC, "set", "2", "needs-info", "--note", "Which API?", project=project)
        self.assertEqual(len(self.g.notifications), 1)
        self.assertEqual(len(self.g.notify_env), 1)
        self.assertIn("#2 waits on you (needs-info)", self.g.notify_env[0])
        self.assertEqual(self.g.notifications[0], self.g.notify_env[0])

    def test_stuck_then_owner_answers(self):
        self.plan()
        self.oc("claim", "2")
        self.oc("handoff", "2", "--file", self.file(handoff("stuck", nxt="Use the stub for the API.")))
        self.assertEqual(self.status(2), ["needs-info"])
        with self.assertRaisesRegex(ticket.ContractError, "implementer may only"):
            self.oc("set", "2", "ready-for-agent", "--note", "x", "--owner", "x")
        self.cc("note", "2", "--keyword", "Decided", "--file", self.file("Owner: \"use the stub\"."))
        self.cc("set", "2", "ready-for-agent", "--note", "resume", "--owner", "use the stub")
        self.oc("claim", "2")
        self.assertIn("Next: Use the stub for the API.", self.last_output)
        self.assert_clean()

    def test_wayfinder(self):
        self.cc("new", "--title", "Map: storage", "--file", self.file("## Notes\nPick a store.\n"),
                "--label", "wayfinder:map")
        self.cc("new", "--title", "Which store?", "--file", self.file("## Question\nWhich store?\n"),
                "--parent", "1", "--label", "wayfinder:research")
        self.oc("claim", "2")
        self.assertEqual(self.status(2), [], "wayfinder tickets never get a status")
        self.oc("handoff", "2", "--file", self.file(handoff("partial")))
        self.assertEqual(self.status(2), [])
        self.cc("close", "2", "--reason", "completed", "--findings", "docs/research/store.md")
        self.assertEqual(self.g.items[2]["state"], "CLOSED")
        self.assert_clean()

    def test_close_rules_and_spec_protection(self):
        self.plan()
        with self.assertRaisesRegex(ticket.ContractError, "only when --commit is on main"):
            self.cc("close", "2", "--reason", "completed", "--commit", "deadbee")
        sha = self.g.commit("main")
        self.cc("close", "2", "--reason", "completed", "--commit", sha)
        self.g.merge_in(SPEC_BRANCH, "main")
        ship = self.g.open_pr("x", pr_body(1, 1, SIG_CC), SPEC_BRANCH, "main")
        self.approve(ship)
        with self.assertRaisesRegex(ticket.ContractError, "doesn.t match the contract"):
            self.cc("merge", str(ship), "--owner-go-ahead", "ok")

    def test_merge_refuses_to_close_a_spec(self):
        self.plan()
        self.batch_start("2")
        base = self.last_output.strip()
        self.claim_and_pr(2)
        self.g.commit(SPEC_BRANCH)
        for head, into in ((self.branch_of(2), "main"), (SPEC_BRANCH, base)):
            with self.subTest(head=head):
                pr = self.g.open_pr("x", pr_body(1, 1), head, into)
                self.approve(pr)
                with self.assertRaisesRegex(ticket.ContractError, "would close spec"):
                    self.cc("merge", str(pr), "--owner-go-ahead", "ok")

    def test_a_pr_closing_a_spec_is_refused_for_its_body_before_it_is_reviewed(self):
        self.plan()
        self.claim_and_pr(2)
        pr = self.g.open_pr("x", pr_body(1, 1), self.branch_of(2), "main")      # no review, no go-ahead
        with self.assertRaisesRegex(ticket.ContractError, "would close spec"):
            self.cc("merge", str(pr))

    def test_orchestrator_cannot_review_its_own_ticket_pr(self):
        self.plan()
        self.cc("claim", "2")
        pr = self.g.open_pr("t", pr_body(2, 1, SIG_CC), self.branch_of(2), "main")
        with self.assertRaisesRegex(ticket.ContractError, "a different role reviews"):
            self.cc("review", str(pr), "start", "--owner", "the owner said go")      # the opener, whatever the owner's words
        self.rv("review", str(pr), "start")


class WhoClearsAPr(Sim):
    """A PR nobody in the loop can fix is the owner's, listed once; one an agent can fix is that agent's job."""

    def owner_items(self) -> tuple[str, str]:
        """(the orchestrator's job, the idle note naming what waits on the owner)."""
        return self.next_err(SIG_CC, "orchestrator")

    def test_a_done_handoff_refuses_a_pr_into_the_wrong_base(self):
        self.plan()
        pr = self.claim_and_pr(2, handoff_now=False)
        self.g.items[pr]["baseRefName"] = "main"                 # the ticket's base is its spec's branch
        with self.assertRaises(ticket.ContractError):
            self.oc("handoff", "2", "--file", self.file(self.done(pr)))
        self.assertEqual(self.status(2), ["in-progress"])
        self.g.items[pr]["baseRefName"] = SPEC_BRANCH
        self.oc("handoff", "2", "--file", self.file(self.done(pr)))
        self.assertEqual(self.status(2), ["needs-review"])

    def test_a_wrong_base_pr_that_is_its_tickets_own_is_sent_back_never_reviewed_or_merged(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.g.items[pr]["baseRefName"] = "main"
        job, note = self.owner_items()
        self.assertIn("ticket.py set 2 ready-for-agent", job, "a PR can't be retargeted: the ticket goes back")
        self.assertNotIn(f"PR #{pr}", note, "not an owner item: the orchestrator sends it back")
        with self.assertRaises(ticket.ContractError):
            self.cc("merge", str(pr), "--owner-go-ahead", "ok")
        self.approve(pr)                                         # a verdict doesn't change whose it is
        self.assertIn("ticket.py set 2 ready-for-agent", self.owner_items()[0])
        self.cc("set", "2", "ready-for-agent", "--note", "its PR is into the wrong base")
        job, note = self.owner_items()
        self.assertNotIn(f"PR #{pr}", job + note, "sent back once; the PR waits for its ticket's next handoff")

    def test_a_wrong_base_pr_its_ticket_has_since_replaced_is_the_owners_and_the_new_pr_gets_its_jobs(self):
        self.plan()
        stray = self.claim_and_pr(2)
        self.g.items[stray]["baseRefName"] = "main"
        self.cc("set", "2", "ready-for-agent", "--note", "its PR is into the wrong base")
        self.oc("claim", "2")
        branch = self.branch_of(2)
        right = self.g.open_pr(f"{branch}: change", pr_body(2, 1), branch, SPEC_BRANCH)
        self.oc("handoff", "2", "--file", self.file(self.done(right)))
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith(f"Review PR #{right} "))
        self.run_as(SIG_CC, "card")
        self.assertIn(f"PR #{stray}", self.last_output, "the replaced PR waits on the owner to close it")
        self.approve(right)
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith(f"Merge PR #{right}:"))

    def replaced_pr_in_a_batch(self):
        """#2 is in a batch. Its first PR went into the spec branch by mistake, `handoff` refused it, and a second PR
        into the batch target from the same branch replaced it. Returns (target, the stray PR, the ticket's own PR)."""
        self.plan()
        self.batch_start("2,3")
        target = self.last_output.strip()
        self.oc("claim", "2")
        branch = self.branch_of(2)
        self.oc("worktree", branch, "--create", "--base", target)
        self.g.commit(branch, target)
        stray = self.g.open_pr(f"{branch}: change", pr_body(2, 1), branch, SPEC_BRANCH)
        with self.assertRaises(ticket.ContractError):
            self.oc("handoff", "2", "--file", self.file(self.done(stray)))
        right = self.g.open_pr(f"{branch}: change", pr_body(2, 1), branch, target)
        self.oc("handoff", "2", "--file", self.file(self.done(right)))
        return target, stray, right

    def waiting_on_you(self) -> str:
        self.run_as(SIG_CC, "card")
        return next(l for l in self.last_output.splitlines() if l.startswith("Waiting on you"))

    def test_a_replaced_pr_is_an_owner_item_while_its_ticket_is_in_review_and_after_it_landed(self):
        target, stray, right = self.replaced_pr_in_a_batch()
        waiting = self.waiting_on_you()
        self.assertIn(f"PR #{stray}", waiting)
        self.assertNotIn("#2 Cut chapters", waiting, "#2 is in review with its own PR: the owner isn't asked about it")
        self.run_as(SIG_CC, "inflight")
        self.assertIn('ticket #2 "Cut chapters" (in review)', self.last_output)
        self.oc("merge", str(right), "--batch")
        self.assertEqual(self.status(2), ["landed-on-integration"])
        self.assertIn(f"PR #{stray}", self.waiting_on_you(), "the replaced PR must not drop off the list once its ticket landed")
        self.oc("merge", str(self.claim_and_pr(3)), "--batch")
        self.oc("note", "1", "--keyword", "Batch report", "--file", self.file("Done."))
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 2/2")
        self.housekeep()
        batch_pr = max(n for n, x in self.g.items.items() if x["kind"] == "pr")
        self.approve(batch_pr)
        self.cc("merge", str(batch_pr))
        self.housekeep()
        job, note = self.next_err(SIG_CC, "orchestrator")
        self.assertFalse(job.startswith("Ship spec"), "the stray PR into the spec branch still holds the spec in building")
        self.assertIn(f"PR #{stray}", note, "the idle note names it for the owner, not 'Nothing is left'")
        self.assertIn(f"PR #{stray}", self.waiting_on_you())
        self.g.items[stray]["state"] = "CLOSED"                   # the owner closes it on GitHub
        self.g.raw_comment(stray, "Note\n\nclosed by the owner")
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith("Ship spec #1"))

    def test_a_replaced_pr_is_read_the_same_when_the_open_prs_come_from_github_not_the_copy(self):
        self.project = dict(PROJECT, mirror=False)
        target, stray, right = self.replaced_pr_in_a_batch()
        waiting = self.waiting_on_you()
        self.assertIn(f"PR #{stray}", waiting)
        self.assertNotIn(f"PR #{right}", waiting)

    def test_a_pr_its_implementer_opened_after_changes_were_requested_is_not_an_owner_item_before_its_handoff(self):
        self.plan()
        first = self.claim_and_pr(2)
        self.rv("review", str(first), "start")
        self.rv("review", str(first), "changes", "--file", self.file("- Fix it (spec line 4)."))
        self.oc("claim", "2")                                    # claimed again: its next handoff may name any PR
        branch = self.branch_of(2)
        second = self.g.open_pr(f"{branch}: change again", pr_body(2, 1), branch, SPEC_BRANCH)
        self.g.items[first]["state"] = "CLOSED"
        self.g.raw_comment(second, "Note\n\nunrelated activity")
        self.assertNotIn(f"PR #{second}", self.waiting_on_you())
        self.assertNotIn(f"PR #{second}", self.next_err(SIG_CC, "orchestrator")[1])
        self.oc("handoff", "2", "--file", self.file(self.done(second)))
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith(f"Review PR #{second} "))

    def handoff_naming_another_pr_first(self, status: str) -> int:
        """#2's PR got changes; its implementer claims again and hands off `status` with a Did naming a helper PR first."""
        self.plan()
        pr = self.claim_and_pr(2)
        self.rv("review", str(pr), "start")
        self.rv("review", str(pr), "changes", "--file", self.file("- Fix it (spec line 4)."))
        self.oc("claim", "2")
        branch = self.branch_of(2)
        text = handoff(status, pr, state=f"branch {branch} @ {self.g.heads[branch]}")
        self.oc("handoff", "2", "--file", self.file(text.replace("**Did:** The change;", "**Did:** Rebased on PR #7's helper;")))
        return pr

    def test_a_stuck_handoff_naming_another_pr_does_not_make_the_tickets_pr_an_owner_item(self):
        pr = self.handoff_naming_another_pr_first("stuck")
        self.assertEqual(self.status(2), ["needs-info"])
        self.assertNotIn(f"PR #{pr}", self.waiting_on_you())
        self.cc("set", "2", "ready-for-agent", "--note", "the owner answered", "--owner", "go on")
        self.assertNotIn(f"PR #{pr}", self.waiting_on_you())
        self.assertNotIn(f"PR #{pr}", "".join(self.next_err(SIG_CC, "orchestrator")))

    def test_a_partial_handoff_naming_another_pr_does_not_make_the_tickets_pr_an_owner_item(self):
        pr = self.handoff_naming_another_pr_first("partial")
        self.assertEqual(self.status(2), ["ready-for-agent"])
        self.assertNotIn(f"PR #{pr}", self.waiting_on_you())
        self.assertNotIn(f"PR #{pr}", "".join(self.next_err(SIG_CC, "orchestrator")))
        self.assertIn("#2", self.next_for(SIG_OC, "implementer"))

    def test_a_pr_replaced_after_its_claim_was_released_is_the_owners_only_once_a_done_handoff_names_the_new_one(self):
        self.plan()
        self.batch_start("2,3")
        old = self.claim_and_pr(2)                               # into the batch target
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1")
        self.cc("set", "2", "ready-for-agent", "--note", "its PR is into an ended batch")
        self.oc("claim", "2")
        base = [l.split(": ", 1)[1] for l in self.last_output.splitlines() if l.startswith("Base:")][0]
        branch = self.branch_of(2)
        self.g.commit(branch)
        new = self.g.open_pr(f"{branch}: change", pr_body(2, 1), branch, base)
        self.cc("release", "2", "--reason", "Stale claim: no activity")
        for pr in (old, new):
            self.assertNotIn(f"PR #{pr}", self.waiting_on_you())
            self.assertNotIn(f"PR #{pr}", "".join(self.next_err(SIG_CC, "orchestrator")))
        self.oc("claim", "2")
        self.oc("handoff", "2", "--file", self.file(self.done(new)))
        waiting = self.waiting_on_you()
        self.assertIn(f"PR #{old}", waiting)
        self.assertNotIn(f"PR #{new}", waiting)

    def test_a_clean_ticket_pr_into_a_live_batch_is_neither_the_orchestrators_merge_nor_its_review(self):
        self.plan()
        self.batch_start("2,3")
        pr = self.claim_and_pr(2)                                # into batch/*, handed off, nothing blocks it
        job = self.next_for(SIG_CC, "orchestrator")
        self.assertFalse(job.startswith(f"Merge PR #{pr}") or job.startswith(f"Review PR #{pr} "), job)
        with self.assertRaises(ticket.ContractError):
            self.cc("merge", str(pr))                            # the orchestrator may not: it is its implementer's `merge --batch`
        self.assertIn(f"job.py merge {pr} --batch", self.next_for(SIG_OC, "implementer"))

    def test_the_orchestrator_is_not_told_about_red_ci_on_an_implementers_pr_into_a_live_batch(self):
        self.plan()
        self.cc("new", "--title", "Third slice", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.cc("check", "4", "--promote")
        self.batch_start("2,3,4")
        pr = self.claim_and_pr(2)                                # into batch/*, handed off, approved
        self.approve(pr)
        self.oc("claim", "4")                                    # a live claim in the batch: no dispatch job, so `next` goes idle
        self.g.checks[pr] = [{"name": "stack", "bucket": "fail"}]
        job, note = self.next_err(SIG_CC, "orchestrator")
        self.assertNotIn(f"PR #{pr}", job + note)

    def test_a_done_handoff_must_come_from_the_branch_its_claim_names(self):
        self.plan()
        self.oc("claim", "2")
        self.g.commit("fix/2-cut-chapters", SPEC_BRANCH)
        wrong = self.g.open_pr("fix/2-cut-chapters: change", pr_body(2, 1), "fix/2-cut-chapters", SPEC_BRANCH)
        with self.assertRaises(ticket.ContractError):
            self.oc("handoff", "2", "--file", self.file(self.done(wrong)))
        self.assertEqual(self.status(2), ["in-progress"])
        branch = self.branch_of(2)
        self.g.commit(branch, SPEC_BRANCH)
        right = self.g.open_pr(f"{branch}: change", pr_body(2, 1), branch, SPEC_BRANCH)
        self.oc("handoff", "2", "--file", self.file(self.done(right)))
        self.assertEqual(self.status(2), ["needs-review"])
        self.approve(right)
        self.cc("merge", str(right))
        self.assertEqual(self.status(2), ["landed-on-integration"])

    def test_a_setup_pr_into_a_spec_branch_is_the_owners_not_a_body_job_that_repeats(self):
        pr = SetupPRs.open_setup(self, base=SPEC_BRANCH)
        self.approve(pr)
        for _ in range(2):
            job, note = self.owner_items()
            self.assertEqual(job, "", "no edit to its body can change its base")
            self.assertIn(f"PR #{pr}", note)

    def test_a_ticket_pr_into_its_spec_branch_that_closes_the_spec_gets_the_body_job_not_an_owner_item(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.items[pr]["body"] += "\nFixes #1\n"
        self.g.raw_comment(pr, "Note\n\nunrelated activity")      # the copy re-reads the PR
        job, note = self.owner_items()
        self.assertIn(f"gh pr edit {pr} ", job)
        self.assertNotIn(f"PR #{pr}", note)

    def test_the_owners_own_branch_is_foreign_whatever_its_body_says(self):
        self.plan()
        self.oc("claim", "2")                                    # held (#3 waits on it): nothing is left to dispatch
        self.g.commit("owner/tweak")
        pr = self.g.open_pr("Tweak the readme", "Fixes #3", "owner/tweak", "main")        # #3 is ready-for-agent
        job, note = self.owner_items()
        self.assertNotIn(f"PR #{pr}", job)
        self.assertIn(f"PR #{pr}", note)

    def test_the_small_fixes_ship_pr_is_reviewed_cleaned_up_and_then_waits_on_the_owner(self):
        self.plan()
        self.project = dict(PROJECT, small_fixes_spec=1)
        self.oc("claim", "2")                                    # held (#3 waits on it): nothing is left to dispatch
        self.g.commit(SPEC_BRANCH)
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith(f"Review ship PR #{ship} "))
        self.approve(ship)
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith("Close out the final review of spec #1"))
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        job, note = self.owner_items()
        self.assertNotIn(f"PR #{ship}", job)
        self.assertIn(f"PR #{ship}", note)

    def test_a_pr_into_main_from_a_branch_that_is_no_tickets_and_closes_nothing_is_the_owners(self):
        self.plan()
        self.oc("claim", "2")                                    # held (#3 waits on it): nothing is left to dispatch
        self.g.commit("owner/tweak")
        pr = self.g.open_pr("Tweak the readme", "A small tweak.", "owner/tweak", "main")
        job, note = self.owner_items()
        self.assertNotIn(f"PR #{pr}", job, "nothing in it for the orchestrator to edit or review")
        self.assertIn(f"PR #{pr}", note)
        with self.assertRaises(ticket.ContractError):
            self.cc("merge", str(pr), "--owner-go-ahead", "ok")
        self.g.commit("owner/other")                             # the owner's PR into a spec's branch is theirs too
        other = self.g.open_pr("Other", "Another tweak.", "owner/other", SPEC_BRANCH)
        self.assertIn(f"PR #{other}", self.owner_items()[1])
        self.g.commit("ticket/9-unfinished")                     # a ticket branch's PR still being written is its implementer's
        wip = self.g.open_pr("ticket/9-unfinished: change", "Work in progress.", "ticket/9-unfinished", SPEC_BRANCH)
        self.assertNotIn(f"PR #{wip}", self.owner_items()[1])


class BlockersNeverRaiseOnTicketData(Sim):
    """`next` runs the blockers functions for every open ticket and PR: a ticket's own data comes out as a blocker someone clears."""

    def test_a_ticket_with_two_statuses_is_repaired_by_the_orchestrators_set_and_next_works_meanwhile(self):
        self.plan()
        self.g.raw_label(2, "needs-info")                        # added by hand beside ready-for-agent
        self.assertIn("ticket.py set 2 ", self.next_for(SIG_CC, "orchestrator"))
        self.next_for(SIG_OC, "implementer")                     # no raise
        with self.assertRaises(ticket.ContractError):
            self.oc("set", "2", "ready-for-agent", "--note", "x")
        with self.assertRaises(ticket.ContractError):
            self.cc("set", "2", "no-such-status", "--note", "x")
        with self.assertRaises(ticket.ContractError):
            self.cc("set", "2", "ready-for-agent", "--note", "a second label was added by hand")   # drops the owner's stop: their words
        self.cc("set", "2", "ready-for-agent", "--note", "a second label was added by hand", "--owner", "ignore that label")
        self.assertEqual(self.status(2), ["ready-for-agent"])
        notes = ticket.keyword_comments(self.g.items[2]["comments"], "Status")
        self.assertIn("needs-info", notes[-1]["body"])
        self.assertNotIn("ticket.py set 2 ", self.next_for(SIG_CC, "orchestrator"))

    def test_a_batch_ticket_with_two_statuses_does_not_stop_next_for_either_role(self):
        self.plan()
        self.batch_start("2,3")
        self.g.raw_label(2, "in-progress")                       # beside ready-for-agent
        self.assertIn("ticket.py set 2 ", self.next_for(SIG_CC, "orchestrator"))
        self.next_for(SIG_OC, "implementer")                     # the batch's frontier and cap count it as no one's to claim

    def test_a_pr_whose_ticket_has_two_statuses_gets_the_set_job_for_that_ticket_and_merge_refuses(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.raw_label(2, "ready-for-agent")                   # beside needs-review
        self.assertIn("ticket.py set 2 ", self.next_for(SIG_CC, "orchestrator"))
        with self.assertRaises(ticket.ContractError):
            self.cc("merge", str(pr))
        self.cc("set", "2", "needs-review", "--note", "a second label was added by hand")
        self.assertEqual(self.status(2), ["needs-review"])
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith(f"Merge PR #{pr}:"))

    def test_a_ticket_whose_part_of_names_an_issue_that_does_not_exist_leaves_next_working(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.items[2]["body"] = self.g.items[2]["body"].replace("Part of: #1", "Part of: #999")
        job = self.next_for(SIG_CC, "orchestrator")             # no raise: its base is main now, so its PR goes back
        self.assertIn("ticket.py set 2 ready-for-agent", job)
        self.next_for(SIG_OC, "implementer")

    def test_a_blocked_by_line_naming_an_issue_that_does_not_exist_is_a_job_for_that_ticket(self):
        self.cc("new", "--title", "Loose fix", "--file", self.file(SLICE.replace("Part of: #10", "Part of: none")))
        loose = max(self.g.items)
        self.g.items[loose]["body"] = self.g.items[loose]["body"].replace("Blocked by: none", "Blocked by: #999")
        self.g.raw_comment(loose, "Note\n\nunrelated activity")   # the copy re-reads the ticket
        self.assertIn(f"#{loose} ", self.next_for(SIG_CC, "orchestrator"))


    def blocked_by_a_missing_issue(self, promoted: bool):
        """Spec #1 with #3 under it; #2 is a ticket outside the spec, open. #3 waits on #2, and its line names #999 too.
        Unpromoted, the spec is at its batch stage; promoted, #3 has a status of its own."""
        self.cc("new", "--title", "Chapters from units", "--file", self.file(SPEC))
        self.approve_spec()
        self.cc("integration", "--spec", "1")
        self.cc("new", "--title", "Outside", "--file", self.file(SLICE.replace("Part of: #10", "Part of: none")))
        self.cc("check", "2", "--promote")
        self.cc("new", "--title", "Cut chapters",
                "--file", self.file(SLICE.replace("#10", "#1").replace("Blocked by: none", "Blocked by: #2")),
                "--parent", "1", "--blocked-by", "2")
        if promoted:
            self.cc("check", "3", "--promote")
        self.g.items[3]["body"] = self.g.items[3]["body"].replace("Blocked by: #2", "Blocked by: #2, #999")
        self.g.raw_comment(3, "Note\n\nunrelated activity")      # the copy re-reads the ticket
        self.approve_breakdown(1)
        self.housekeep()

    def test_a_spec_whose_tickets_all_wait_on_blockers_works_when_one_names_a_missing_issue(self):
        self.blocked_by_a_missing_issue(promoted=False)
        self.oc("claim", "2")                                    # held, so no dispatch job hides the wait list
        job, note = self.next_err(SIG_CC, "orchestrator")        # no raise
        self.assertFalse(job.startswith("Start the batch"), "every ticket is blocked")
        self.assertIn("#2", note, "the wait list names the real blocker")
        self.assertNotIn("#999", note)
        self.next_for(SIG_CC, "owner")
        self.run_as(SIG_CC, "card")

    def test_batch_start_on_tickets_that_all_wait_refuses_naming_the_real_blocker_not_a_github_error(self):
        self.blocked_by_a_missing_issue(promoted=True)
        with self.assertRaises(ticket.ContractError) as e:
            self.cc("batch", "start", "--tickets", "3", "--spec", "1")
        self.assertIn("#2", str(e.exception))
        self.assertNotIn("999", str(e.exception))
        self.assertEqual(self.status(3), ["ready-for-agent"])
        self.assertIsNone(ticket.active_batch(self.g.items[3]["comments"], "orchestrator"))

    def test_a_ship_pr_whose_part_of_names_a_missing_issue_is_a_body_job_and_next_works(self):
        self.plan()
        self.project = dict(PROJECT, small_fixes_spec=1)
        self.g.commit(SPEC_BRANCH)
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC).replace("Part of #1", "Part of #999"), SPEC_BRANCH, "main")
        self.approve(ship)
        job = self.next_for(SIG_CC, "orchestrator")             # no raise
        self.assertIn(f"gh pr edit {ship} ", job)
        self.next_for(SIG_CC, "owner")
        self.run_as(SIG_CC, "card")
        with self.assertRaises(ticket.ContractError):
            self.cc("merge", str(ship), "--owner-go-ahead", "ok")

    def test_a_ticket_blocked_by_a_missing_issue_is_claimed_and_next_works_while_the_dependencies_api_fails(self):
        self.plan()
        self.g.items[2]["body"] = self.g.items[2]["body"].replace("Blocked by: none", "Blocked by: #999")
        self.g.raw_comment(2, "Note\n\nunrelated activity")
        self.g.dependencies_fail = True
        self.assertTrue(self.next_for(SIG_OC, "implementer").startswith("Build #2"))
        self.next_for(SIG_CC, "orchestrator")
        self.oc("claim", "2")
        self.assertEqual(self.status(2), ["in-progress"])
        self.assertTrue(self.next_for(SIG_OC, "implementer").startswith("Resume #2"))


class TwoStatusRepair(Sim):
    """`set` on a ticket with two status labels only drops the extras: the one kept is one it has, and an owner's stop
    is dropped only with the owner's words."""

    def test_the_status_a_claimed_ticket_has_is_kept_though_set_never_moves_to_in_progress(self):
        self.plan()
        self.oc("claim", "2")
        self.g.raw_label(2, "ready-for-agent")
        self.cc("set", "2", "in-progress", "--note", "its claim is live")
        self.assertEqual(self.status(2), ["in-progress"])
        with self.assertRaises(ticket.ContractError):
            self.cc("set", "2", "in-progress", "--note", "now it has the one status: still claim's alone")

    def test_keeping_in_progress_keeps_the_live_claim_so_the_implementer_resumes_and_hands_off(self):
        self.plan()
        self.oc("claim", "2")
        self.g.raw_label(2, "ready-for-agent")
        self.cc("set", "2", "in-progress", "--note", "its claim is live")
        self.assertIsNotNone(ticket.active_claim(self.g.items[2]["comments"]))
        self.assertTrue(self.next_for(SIG_OC, "implementer").startswith("Resume #2"))
        branch = self.branch_of(2)
        self.oc("worktree", branch, "--create", "--base", SPEC_BRANCH)
        self.g.commit(branch, SPEC_BRANCH)
        pr = self.g.open_pr(f"{branch}: change", pr_body(2, 1), branch, SPEC_BRANCH)
        self.oc("handoff", "2", "--file", self.file(self.done(pr)))
        self.assertEqual(self.status(2), ["needs-review"])

    def test_keeping_any_other_status_ends_the_claim_as_every_orchestrator_status_change_does(self):
        self.plan()
        self.oc("claim", "2")
        self.g.raw_label(2, "ready-for-agent")
        self.cc("set", "2", "ready-for-agent", "--note", "send it back")
        self.assertEqual(self.status(2), ["ready-for-agent"])
        self.assertIsNone(ticket.active_claim(self.g.items[2]["comments"]))
        self.oc("claim", "2")

    def test_in_progress_without_a_live_claim_is_not_kept_and_the_other_status_makes_the_ticket_claimable(self):
        self.plan()
        self.oc("claim", "2")
        self.cc("release", "2", "--reason", "Stale claim: no activity")
        self.g.raw_label(2, "in-progress")                       # by hand: no claim stands behind it
        self.assertIn("ticket.py set 2 ", self.next_for(SIG_CC, "orchestrator"))
        with self.assertRaises(ticket.ContractError):
            self.cc("set", "2", "in-progress", "--note", "keep it")
        self.assertEqual(sorted(self.status(2)), ["in-progress", "ready-for-agent"])
        self.cc("set", "2", "ready-for-agent", "--note", "no claim stands behind in-progress")
        self.assertEqual(self.status(2), ["ready-for-agent"])
        self.oc("claim", "2")
        self.assertEqual(self.status(2), ["in-progress"])

    def test_a_stuck_ticket_given_in_progress_by_hand_keeps_its_owner_stop(self):
        self.plan()
        self.oc("claim", "2")
        branch = self.branch_of(2)
        self.oc("worktree", branch, "--create", "--base", SPEC_BRANCH)
        self.g.commit(branch, SPEC_BRANCH)
        self.oc("handoff", "2", "--file", self.file(handoff("stuck", state=f"branch {branch} @ {self.g.heads[branch]}")))
        self.g.raw_label(2, "in-progress")
        with self.assertRaises(ticket.ContractError):
            self.cc("set", "2", "in-progress", "--note", "keep it", "--owner", "go on")     # their words aren't what is missing
        self.assertEqual(sorted(self.status(2)), ["in-progress", "needs-info"])
        self.cc("set", "2", "needs-info", "--note", "the handoff's stop stands")
        self.assertEqual(self.status(2), ["needs-info"])
        self.assertIn("#2", self.next_for(SIG_CC, "owner"))

    def test_a_ticket_with_both_owner_stops_keeps_either_without_the_owners_words(self):
        self.plan()
        self.oc("claim", "2")
        self.oc("set", "2", "needs-info", "--note", "a question for the owner")
        for keep in ("needs-info", "ready-for-human"):
            with self.subTest(keep=keep):
                self.g.raw_label(2, "needs-info")
                self.g.raw_label(2, "ready-for-human")           # the owner stops it by hand too
                self.assertEqual(len(self.status(2)), 2)
                self.cc("set", "2", keep, "--note", "keep one owner stop")
                self.assertEqual(self.status(2), [keep])
                self.assertIn("#2", self.next_for(SIG_CC, "owner"))

    def test_a_landed_ticket_keeps_landed_on_integration(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.cc("merge", str(pr))
        self.g.raw_label(2, "ready-for-agent")
        self.assertIn("ticket.py set 2 ", self.next_for(SIG_CC, "orchestrator"))
        self.cc("set", "2", "landed-on-integration", "--note", "it landed")
        self.assertEqual(self.status(2), ["landed-on-integration"])
        self.assertNotIn("ticket.py set 2 ", self.next_for(SIG_CC, "orchestrator"))

    def test_dropping_the_owners_stop_takes_their_words_and_keeping_it_does_not(self):
        self.plan()
        self.g.raw_label(3, "ready-for-human")                   # the owner stops #3 by hand, beside ready-for-agent
        with self.assertRaises(ticket.ContractError):
            self.cc("set", "3", "ready-for-agent", "--note", "a second label was added")
        self.assertEqual(sorted(self.status(3)), ["ready-for-agent", "ready-for-human"])
        self.cc("set", "3", "ready-for-agent", "--note", "the owner cleared it", "--owner", "go on")
        self.assertEqual(self.status(3), ["ready-for-agent"])
        self.assertIn("go on", ticket.keyword_comments(self.g.items[3]["comments"], "Status")[-1]["body"])
        self.g.raw_label(3, "ready-for-human")
        self.cc("set", "3", "ready-for-human", "--note", "keep the owner's stop")
        self.assertEqual(self.status(3), ["ready-for-human"])

    def test_a_status_the_ticket_does_not_have_is_refused(self):
        self.plan()
        self.oc("claim", "2")
        self.g.raw_label(2, "ready-for-agent")
        for dst in ("needs-review", "ready-for-human", "no-such-status"):
            with self.subTest(dst=dst), self.assertRaises(ticket.ContractError):
                self.cc("set", "2", dst, "--note", "not one it has")
        self.assertEqual(sorted(self.status(2)), ["in-progress", "ready-for-agent"])


class ReviewFindingsFixed(Sim):
    """Fixes from the 2026-11-14 gap review."""

    def test_a_ticket_pr_closing_a_ticket_that_cant_be_read_is_a_body_job_and_merge_refuses_it(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.items[pr]["body"] = self.g.items[pr]["body"].replace("Closes #2", "Closes #2\nCloses #999")
        self.assertIn("#999", self.next_for(SIG_CC, "orchestrator"))
        with self.assertRaisesRegex(ticket.ContractError, "#999"):
            self.cc("merge", str(pr))
        self.assertEqual(self.g.items[pr]["state"], "OPEN")

    def test_done_handoff_needs_its_open_pr(self):
        self.plan()
        self.oc("claim", "2")
        with self.assertRaisesRegex(ticket.ContractError, "names its open PR"):
            self.oc("handoff", "2", "--file", self.file(handoff("done")))
        self.assertEqual(self.status(2), ["in-progress"])

    def test_handoff_commit_must_be_on_github(self):
        self.plan()
        pr = self.claim_and_pr(2, handoff_now=False)
        branch = self.branch_of(2)
        self.receipt(self.g.heads[branch])                         # the gate is about receipts, not State's shape
        with self.assertRaisesRegex(ticket.ContractError, "State must name"):
            self.oc("handoff", "2", "--file", self.file(handoff("done", pr, state="no branch here")))
        with self.assertRaisesRegex(ticket.ContractError, "isn't on origin"):
            self.oc("handoff", "2", "--file", self.file(self.done(pr, commit="abc1234")))
        old = self.g.heads[branch]
        self.g.commit(branch)                                     # PR head moves past the handed-off commit
        with self.assertRaisesRegex(ticket.ContractError, "isn't PR #\\d+'s head"):
            self.oc("handoff", "2", "--file", self.file(self.done(pr, commit=old)))
        self.assertEqual(self.status(2), ["in-progress"])
        self.oc("handoff", "2", "--file", self.file(self.done(pr)))
        self.assertEqual(self.status(2), ["needs-review"])

    def test_handoff_refuses_a_dirty_worktree(self):
        self.plan()
        pr = self.claim_and_pr(2, handoff_now=False)
        (self.tmp / "workspace/.worktrees/demo" / self.branch_of(2).replace("/", "-")).mkdir(parents=True)
        self.g.dirty = " M file.py\n"
        with self.assertRaisesRegex(ticket.ContractError, "uncommitted changes"):
            self.oc("handoff", "2", "--file", self.file(self.done(pr)))
        self.g.dirty = ""
        self.oc("handoff", "2", "--file", self.file(self.done(pr)))

    def test_stuck_handoff_notes_a_missing_commit(self):
        self.plan()
        self.oc("claim", "2")
        self.oc("handoff", "2", "--file", self.file(handoff("stuck", state="branch ticket/2-x @ abc1234")))
        self.assertIn("isn't on origin/ticket/2-x", self.last_output)
        self.assertEqual(self.status(2), ["needs-info"])

    def test_review_start_accepts_a_pr_behind_its_base(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.g.commit(SPEC_BRANCH)                                # another ticket landed
        self.rv("review", str(pr), "start")                       # merge brings the base in itself

    def test_merge_checks_base_ci_and_head(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.items[pr]["baseRefName"] = "main"
        with self.assertRaisesRegex(ticket.ContractError, "targets .main., but #2.s base"):
            self.cc("merge", str(pr), "--owner-go-ahead", "go")
        self.g.items[pr]["baseRefName"] = SPEC_BRANCH
        self.g.checks[pr] = [{"name": "agents-contract", "bucket": "fail"}]
        with self.assertRaisesRegex(ticket.ContractError, "aren't green: agents-contract"):
            self.cc("merge", str(pr))
        self.g.checks[pr] = [{"name": "agents-contract", "bucket": "pass"}]
        real = FakeGitHubRunner._pr
        def push_during_merge(runner, verb, rest, input):
            if verb == "merge":                           # someone pushes between the checks and the merge
                self.g.commit(self.g.items[pr]["headRefName"])
            return real(runner, verb, rest, input)
        FakeGitHubRunner._pr = push_during_merge
        try:
            with self.assertRaisesRegex(ticket.ContractError, "head branch was modified"):
                self.cc("merge", str(pr))
        finally:
            FakeGitHubRunner._pr = real
        self.assertEqual(self.g.items[pr]["state"], "OPEN")

    def test_merge_waits_for_pending_checks_then_follows_their_result(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)

        def pending_then(outcome):
            self.g.checks[pr] = [{"name": "static", "bucket": "pending"}]
            settle = lambda seconds: self.g.checks.__setitem__(pr, [{"name": "static", "bucket": outcome}])
            return mock.patch("time.sleep", side_effect=settle)

        with pending_then("fail") as slept, self.assertRaisesRegex(ticket.ContractError, "aren't green: static"):
            self.cc("merge", str(pr))
        self.assertEqual(slept.call_count, 1)
        self.assertEqual(self.g.items[pr]["state"], "OPEN")
        with pending_then("pass") as slept:
            self.cc("merge", str(pr))
        self.assertEqual(slept.call_count, 1)
        self.assertEqual(self.g.items[pr]["state"], "MERGED")

    def test_next_still_offers_the_merge_while_checks_are_pending(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.checks[pr] = [{"name": "static", "bucket": "pending"}]
        out, err = self.next_err(SIG_CC, "orchestrator")
        self.assertTrue(out.startswith(f"Merge PR #{pr}:"), out)
        self.assertNotIn("CI is red", err)

    def test_owner_is_notified_by_whichever_harness_moves(self):
        project = dict(PROJECT, notify_command="notify-test {message}")
        self.plan()
        self.run_as(SIG_OC, "claim", "2", project=project)
        self.run_as(SIG_OC, "set", "2", "needs-info", "--note", "Which API?", project=project)
        self.assertEqual(len(self.g.notifications), 1)
        self.assertIn("#2 waits on you (needs-info)", self.g.notifications[0])
        self.run_as(SIG_OC, "handoff", "2", "--file", self.file(handoff("stuck")), project=project)
        self.assertEqual(len(self.g.notifications), 1, "no second notice when the status doesn't change")

    def test_signature_must_match_the_harness(self):
        old = os.environ.get("AGENT_SIGNATURE")
        os.environ["AGENT_SIGNATURE"] = SIG_OC
        err = StringIO()
        try:
            with redirect_stderr(err):
                rc = ticket.main(["--as", SIG_CC, "status"])
        finally:
            os.environ.pop("AGENT_SIGNATURE") if old is None else os.environ.__setitem__("AGENT_SIGNATURE", old)
        self.assertEqual(rc, 2)
        self.assertIn("sign as the role you are", err.getvalue())

    def test_roles_not_harnesses(self):
        self.plan()
        with self.assertRaisesRegex(ticket.ContractError, "role: orchestrator, implementer or reviewer"):
            self.run_as("OpenCode · Muse", "claim", "2")             # an old-style signature has no role
        same_model = "reviewer · OpenCode · Muse Contributor 1.3"  # the implementer's own model, as the reviewer
        pr = self.claim_and_pr(2)
        self.run_as(same_model, "review", str(pr), "start")
        self.run_as(same_model, "review", str(pr), "approved", "--head", self.head_of(pr),
                    "--file", self.file("Ran it.\nRevert check: new tests red on the base source."))
        approved = [c for c in self.g.items[pr]["comments"] if c["body"].startswith("Approved")][-1]
        self.assertNotIn("Same harness and model as the author", approved["body"],
                         "review independence is by role, not by model")
        self.assertNotIn(" · ", ticket.parse_signature(approved["body"]),
                         "ticket.py writes the role alone, not the long form it was given")
        self.run_as(same_model.replace("reviewer", "orchestrator"), "merge", str(pr))
        self.assertEqual(self.status(2), ["landed-on-integration"])

    def test_an_approved_pr_with_red_ci_is_not_offered_for_merge(self):
        self.plan()
        self.oc("claim", "2")
        branch = self.branch_of(2)
        self.g.commit(branch, SPEC_BRANCH)
        pr = self.g.open_pr(f"{branch}: change", pr_body(2, 1), branch, SPEC_BRANCH)
        self.oc("handoff", "2", "--file", self.file(self.done(pr)))
        self.approve(pr)
        self.g.checks[pr] = [{"name": "stack", "bucket": "fail"}]
        err = StringIO()
        with redirect_stderr(err):
            self.assertNotIn(f"Merge PR #{pr}", self.next_for(SIG_CC, "orchestrator"))
        self.assertIn(f"PR #{pr} (stack (fail))", err.getvalue())
        self.g.checks[pr] = [{"name": "stack", "bucket": "pass"}]
        self.assertIn(f"Merge PR #{pr}", self.next_for(SIG_CC, "orchestrator"))

    def red_pr(self, *runs):
        """A PR whose head has these Actions runs, as (id, name, status, conclusion)."""
        self.plan()
        pr = self.claim_and_pr(2)
        self.g.runs[self.g.heads[self.branch_of(2)]] = [
            {"id": i, "name": n, "status": s, "conclusion": c} for i, n, s, c in runs]
        return pr

    def test_rerun_runs_each_failed_run_at_the_head_once_and_notes_it(self):
        pr = self.red_pr((11, "verify", "completed", "failure"), (12, "lint", "completed", "success"),
                         (13, "docs", "completed", "cancelled"), (14, "deploy", "in_progress", None))
        self.cc("rerun", str(pr))
        self.assertEqual(self.g.reruns, ["11", "13"])
        note = self.g.items[pr]["comments"][-1]["body"]
        self.assertEqual(note.splitlines()[0], "CI re-run")
        self.assertIn(f"Head: {self.g.heads[self.branch_of(2)]}", note)
        self.assertIn("verify, docs", note)
        self.assertEqual(ticket.parse_signature(note), "orchestrator")
        with self.assertRaisesRegex(ticket.ContractError, "second failure there is real"):
            self.cc("rerun", str(pr))
        self.assertEqual(self.g.reruns, ["11", "13"], "the second failure at the same commit is not run again")

    def test_rerun_is_allowed_again_at_a_new_head(self):
        pr = self.red_pr((11, "verify", "completed", "failure"))
        self.cc("rerun", str(pr))
        self.g.commit(self.branch_of(2))
        self.g.runs[self.g.heads[self.branch_of(2)]] = [{"id": 21, "name": "verify", "status": "completed", "conclusion": "failure"}]
        self.cc("rerun", str(pr))
        self.assertEqual(self.g.reruns, ["11", "21"])

    def test_rerun_with_nothing_failed_or_not_the_orchestrator_is_refused(self):
        pr = self.red_pr((11, "verify", "completed", "success"), (12, "lint", "in_progress", None))
        with self.assertRaisesRegex(ticket.ContractError, "no failed CI run"):
            self.cc("rerun", str(pr))
        self.g.runs[self.g.heads[self.branch_of(2)]][0]["conclusion"] = "failure"
        for who in (self.oc, self.rv):
            with self.assertRaisesRegex(ticket.ContractError, "Only the orchestrator"):
                who("rerun", str(pr))
        self.assertEqual(self.g.reruns, [])

    def test_next_hands_each_role_its_turn(self):
        self.plan()
        self.assertIn("Build #2", self.next_for(SIG_OC, "implementer"))   # #3 is blocked by #2
        self.oc("claim", "2")
        self.assertIn("Resume #2", self.next_for(SIG_OC, "implementer"))
        self.assertEqual(self.next_for(SIG_CC, "orchestrator"), "")
        branch = self.branch_of(2)
        self.g.commit(branch, SPEC_BRANCH)
        pr = self.g.open_pr(f"{branch}: change", pr_body(2, 1), branch, SPEC_BRANCH)
        self.oc("handoff", "2", "--file", self.file(self.done(pr)))
        self.assertEqual(self.next_for(SIG_OC, "implementer"), "", "#3 is still blocked")
        self.assertIn(f"Review PR #{pr}", self.next_for(SIG_CC, "orchestrator"))
        self.approve(pr)
        self.assertIn(f"Merge PR #{pr}", self.next_for(SIG_CC, "orchestrator"))
        self.cc("merge", str(pr))
        self.assertIn("Build #3", self.next_for(SIG_OC, "implementer"))
        self.oc("claim", "3")
        self.oc("set", "3", "needs-info", "--note", "Which API?")
        self.assertIn("#3 waits on you", self.next_for(SIG_CC, "owner"))
        self.assertEqual(self.next_for(SIG_CC, "orchestrator"), "")
        self.g.tick(); self.g.items[3]["comments"].append({"body": "Use the stub.", "createdAt": self.g.iso()})
        self.assertIn("#3 has an unsigned reply", self.next_for(SIG_CC, "orchestrator"))


class ParallelImplementers(Sim):
    """One session playing both roles: implementer sub-agents tagged #1, #2 work tickets in parallel."""
    I1 = "implementer#1 · Claude Code · Sonnet 5.5"
    I2 = "implementer#2 · Claude Code · Sonnet 5.5"

    def two_ready(self):
        self.plan()
        self.cc("new", "--title", "Trim titles", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.cc("check", "4", "--promote")

    def build(self, sig: str, n: int) -> int:
        self.run_as(sig, "claim", str(n))
        branch = self.branch_of(n)
        self.g.commit(branch, SPEC_BRANCH)
        return self.g.open_pr(f"{branch}: change", pr_body(n, 1, sig), branch, SPEC_BRANCH)

    def test_tagged_implementers_claim_in_parallel_and_resume_their_own(self):
        self.two_ready()
        self.run_as(self.I1, "claim", "2")
        self.run_as(self.I2, "claim", "4")
        self.assertEqual(self.status(2), ["in-progress"])
        self.assertEqual(self.status(4), ["in-progress"])
        self.assertIn("Resume #2", self.next_for(self.I1, "implementer"))
        self.assertIn("Resume #4", self.next_for(self.I2, "implementer"))
        self.assertNotIn("#4", self.next_for(self.I1, "implementer"))
        self.assertNotIn("#2", self.next_for(self.I2, "implementer"))
        self.assertNotIn("Resume", self.next_for(SIG_OC, "implementer"), "an untagged implementer holds neither")
        with self.assertRaisesRegex(ticket.ContractError, "already claimed by implementer#1"):
            self.run_as(self.I2, "claim", "2")

    def test_next_skips_tickets_claimed_by_another_implementer(self):
        self.two_ready()
        self.run_as(self.I1, "claim", "2")
        self.assertIn("Build #4", self.next_for(self.I2, "implementer"))   # not the one #1 holds
        self.run_as(self.I2, "claim", "4")
        self.assertIn("Resume #2", self.next_for(self.I1, "implementer"))
        self.assertNotIn("Build", self.next_for(SIG_OC, "implementer"), "both tickets are claimed; nothing to build")

    def test_one_tagged_implementer_cannot_hand_off_anothers_claim(self):
        self.two_ready()
        pr = self.build(self.I1, 2)
        self.run_as(self.I2, "claim", "4")
        with self.assertRaisesRegex(ticket.ContractError, "only the claimant hands off"):
            self.run_as(self.I2, "handoff", "2", "--file", self.file(self.done(pr)))
        with self.assertRaisesRegex(ticket.ContractError, "only the claimant hands off"):
            self.oc("handoff", "2", "--file", self.file(self.done(pr)))      # untagged vs tagged
        with self.assertRaisesRegex(ticket.ContractError, "may only move its own"):
            self.run_as(self.I2, "set", "2", "needs-info", "--note", "Which API?")
        self.run_as(self.I1, "handoff", "2", "--file", self.file(self.done(pr)))
        self.assertEqual(self.status(2), ["needs-review"])

    def test_untagged_cannot_take_over_a_tagged_claim_or_the_reverse(self):
        self.two_ready()
        self.oc("claim", "2")
        self.run_as(self.I1, "claim", "4")
        self.g.commit(self.branch_of(2), SPEC_BRANCH)
        pr2 = self.g.open_pr("t", pr_body(2, 1), self.branch_of(2), SPEC_BRANCH)
        with self.assertRaisesRegex(ticket.ContractError, "only the claimant hands off"):
            self.run_as(self.I1, "handoff", "2", "--file", self.file(self.done(pr2)))
        self.g.commit(self.branch_of(4), SPEC_BRANCH)
        pr4 = self.g.open_pr("t4", pr_body(4, 1, self.I1), self.branch_of(4), SPEC_BRANCH)
        with self.assertRaisesRegex(ticket.ContractError, "only the claimant hands off"):
            self.oc("handoff", "4", "--file", self.file(self.done(pr4)))
        self.cc("release", "2", "--reason", "stale")                        # the orchestrator's path still works
        self.cc("release", "4", "--reason", "stale")

    def test_tagged_implementer_cannot_review_another_tagged_implementers_pr(self):
        self.two_ready()
        pr = self.build(self.I2, 4)
        with self.assertRaisesRegex(ticket.ContractError, "a different role reviews"):
            self.run_as(self.I1, "review", str(pr), "start")
        self.run_as(SIG_RV, "review", str(pr), "start")                     # the orchestrator may

    def test_tagged_pr_cannot_be_approved_by_the_same_role(self):
        self.two_ready()
        pr = self.build(self.I1, 2)
        self.run_as(self.I1, "handoff", "2", "--file", self.file(self.done(pr)))
        self.approve(pr)
        approval = ticket.valid_approval(self.g.pr_view(pr), author_may_approve=False)
        self.assertIsNotNone(approval)
        self.assertIsNone(ticket.valid_approval(
            dict(self.g.pr_view(pr), body=pr_body(2, 1, SIG_RV)), author_may_approve=False))

    def test_bad_tags_are_refused(self):
        self.two_ready()
        for sig in ("implementer# · X · Y", "implementer#a b · X · Y", "implementer#1#2 · X · Y"):
            with self.assertRaisesRegex(ticket.ContractError, "Signature needed"):
                self.run_as(sig, "claim", "2")

    def test_env_signature_still_rules_so_sub_agents_set_their_own(self):
        old = os.environ.get("AGENT_SIGNATURE")
        os.environ["AGENT_SIGNATURE"] = SIG_CC
        err = StringIO()
        try:
            with redirect_stderr(err):
                rc = ticket.main(["--as", self.I1, "status"])
        finally:
            os.environ.pop("AGENT_SIGNATURE") if old is None else os.environ.__setitem__("AGENT_SIGNATURE", old)
        self.assertEqual(rc, 2)
        self.assertIn("sign as the role you are", err.getvalue())

    def test_untagged_flow_is_unchanged(self):
        self.plan()
        self.assertIn("Build #2", self.next_for(SIG_OC, "implementer"))
        pr = self.claim_and_pr(2)
        self.assertEqual(self.status(2), ["needs-review"])
        with self.assertRaisesRegex(ticket.ContractError, "a different role reviews"):
            self.oc("review", str(pr), "start")
        self.approve(pr)
        self.cc("merge", str(pr))
        self.assertIn("Build #3", self.next_for(SIG_OC, "implementer"))
        self.assert_clean()


class VerdictRecorders(Sim):
    """#89: only a reviewer#<n> records a verdict, from its relay when it runs on another harness.
    #90: a ticket PR's opener is its claimant, not whoever signed the editable body."""
    I2 = "implementer#2 · Claude Code · Sonnet 5.5"
    FINDINGS = "Ran it.\nRevert check: new tests red on the base source."

    def ticket_pr(self, body_sig=SIG_OC, head=None):
        self.plan()
        self.run_as(self.I2, "claim", "2")
        branch = head or self.branch_of(2)
        self.g.commit(branch, SPEC_BRANCH)
        return self.g.open_pr(f"{branch}: change", pr_body(2, 1, body_sig), branch, SPEC_BRANCH)

    def approved(self, who, pr):
        return who("review", str(pr), "approved", "--head", self.head_of(pr), "--file", self.file(self.FINDINGS))

    def test_the_orchestrator_cannot_record_a_verdict_but_a_reviewer_can(self):
        pr = self.ticket_pr()
        with self.assertRaisesRegex(ticket.ContractError, "reviewer#<n>"):
            self.cc("review", str(pr), "start")
        self.rv("review", str(pr), "start")
        with self.assertRaisesRegex(ticket.ContractError, "reviewer#<n>"):
            self.approved(self.cc, pr)
        self.assertFalse(ticket.keyword_comments(self.g.items[pr]["comments"], "Approved"))
        self.approved(self.rv, pr)
        approval = ticket.keyword_comments(self.g.items[pr]["comments"], "Approved")[-1]
        self.assertEqual(ticket.role_of(ticket.parse_signature(approval["body"])), "reviewer")

    def test_a_reviewer_on_another_harness_must_come_from_its_relay(self):
        pr = self.ticket_pr()
        self.project = dict(PROJECT, roles={"orchestrator": {"harness": "Claude Code"}, "reviewer": {"harness": "OpenCode"}})
        for env in ({}, {"BATON_HARNESS": "Claude Code"}):
            with mock.patch.dict(os.environ, env), self.assertRaisesRegex(ticket.ContractError, "relay.py review"):
                self.rv("review", str(pr), "start")
        with mock.patch.dict(os.environ, {"BATON_HARNESS": "OpenCode"}):
            self.rv("review", str(pr), "start")
            self.approved(self.rv, pr)
        self.assertTrue(ticket.keyword_comments(self.g.items[pr]["comments"], "Approved"))

    def test_a_reviewer_on_the_orchestrators_harness_needs_no_relay(self):
        pr = self.ticket_pr()
        self.project = dict(PROJECT, roles={"orchestrator": {"harness": "Claude Code"}, "reviewer": {"harness": "claude code"}})
        with mock.patch.dict(os.environ):
            os.environ.pop("BATON_HARNESS", None)
            self.rv("review", str(pr), "start")

    def test_a_ticket_prs_opener_is_its_claimant_whatever_its_body_says(self):
        pr = self.ticket_pr(body_sig=SIG_CC)                         # the body is signed — orchestrator
        with self.assertRaisesRegex(ticket.ContractError, "opened by implementer; a different role reviews"):
            self.run_as(self.I2, "review", str(pr), "start")
        self.rv("review", str(pr), "start")
        self.g.items[pr]["body"] = pr_body(2, 1, SIG_RV)             # re-signed as another role: the opener is the same
        with self.assertRaisesRegex(ticket.ContractError, "opened by implementer; a different role reviews"):
            self.run_as(self.I2, "review", str(pr), "start")
        self.approved(self.rv, pr)

    def test_a_pr_with_no_claim_to_read_is_judged_by_its_body(self):
        pr = self.ticket_pr(head="fix/by-hand")                      # not a ticket/* head: the body's signature decides
        with self.assertRaisesRegex(ticket.ContractError, "opened by implementer; a different role reviews"):
            self.oc("review", str(pr), "start")
        self.rv("review", str(pr), "start")


class RulesHold(Sim):
    """One scenario per rule that the mutation check showed was untested."""

    def test_state_machine_refuses_moves_out_of_landed(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.cc("merge", str(pr))
        with self.assertRaisesRegex(ticket.ContractError, "isn't an allowed move"):
            self.cc("set", "2", "ready-for-agent", "--note", "reopen it")

    def test_batch_merge_needs_a_verify_receipt_not_a_green_probes_line(self):
        self.plan()
        self.batch_start("2")
        target = self.last_output.strip()
        pr = self.claim_and_pr(2)
        self.g.items[pr]["baseRefName"] = target
        self.g.items[pr]["body"] = self.g.items[pr]["body"].replace("green 41/41", "red: 2 failing")
        for p in (self.tmp / "workspace/demo/.git/baton/receipts").glob("*.json"):
            p.unlink()                                            # no code-side proof verify ran
        self.g.verify_fails = True
        with self.assertRaisesRegex(ticket.ContractError, "Verify fails"):
            self.oc("merge", str(pr), "--batch")
        self.assertEqual(self.g.items[pr]["state"], "OPEN", "a red Probes line alone doesn't decide a merge")
        self.g.verify_fails = False
        self.g.verify_output = "pytest -q: 41 passed"
        self.oc("merge", str(pr), "--batch")                      # ticket.py verifies the head itself
        self.assertIn(f"Verify: pass on {self.head_of(pr)[:7]} (pytest -q: 41 passed)", self.last_output)

    def touching(self, title, touches, blocked=""):
        body = SLICE.replace("#10", "#1").replace("## Verify", f"## Touches\n{touches}\n\n## Verify")
        if blocked:
            body = body.replace("Blocked by: none", f"Blocked by: #{blocked}")
        self.cc("new", "--title", title, "--file", self.file(body), "--parent", "1",
                *(["--blocked-by", blocked] if blocked else []))

    def test_batch_start_refuses_unblocked_tickets_that_share_a_touch(self):
        self.cc("new", "--title", "Chapters from units", "--file", self.file(SPEC))
        self.approve_spec()
        self.cc("integration", "--spec", "1")
        self.touching("One", "- `planner`\n- Shared Config")
        self.touching("Two", "shared config, cache")
        with self.assertRaisesRegex(ticket.ContractError, "#2 and #3 .*shared config.*blocking edge"):
            self.batch_start("2,3")
        self.assertFalse([b for b in self.g.branches if b.startswith("batch/")])

    def test_batch_start_allows_blocked_or_disjoint_touches_and_reports_the_cap(self):
        self.cc("new", "--title", "Chapters from units", "--file", self.file(SPEC))
        self.approve_spec()
        self.cc("integration", "--spec", "1")
        self.touching("One", "planner")
        self.touching("Two", "planner", blocked="2")       # blocked: serial, so fine
        self.touching("Three", "cache")                    # disjoint
        self.touching("Four", "planner", blocked="3")      # blocked by #3 which is blocked by #2: transitive
        for n in (2, 3, 4, 5):
            self.cc("check", str(n), "--promote")
        self.batch_start("2,3,4,5")
        self.assertTrue(self.last_output.strip().startswith("batch/1-"))

    def test_tickets_without_touches_are_not_checked(self):
        self.plan()
        self.batch_start("2")

    def test_stale_skips_tickets_in_a_batch(self):
        self.plan()
        self.batch_start("2")
        self.oc("claim", "2")
        self.g.tick(25 * 60)
        self.cc("stale", "--release")
        self.assertEqual(self.status(2), ["in-progress"], "a batch's tickets aren't released early")

    def test_closed_tickets_cant_be_claimed(self):
        self.plan()
        self.cc("close", "2", "--reason", "not-planned", "--note", "superseded by #3")
        with self.assertRaisesRegex(ticket.ContractError, "is closed"):
            self.oc("claim", "2")

    def test_handoff_is_linted(self):
        self.plan()
        self.oc("claim", "2")
        with self.assertRaisesRegex(ticket.ContractError, "Handoff incomplete"):
            self.oc("handoff", "2", "--file", self.file("**Status:** done\n"))
        self.assertEqual(self.status(2), ["in-progress"])

    def test_set_needs_a_reason(self):
        self.plan()
        with self.assertRaisesRegex(ticket.ContractError, "--note is required"):
            self.cc("set", "2", "needs-info")


class QuickAndWait(Sim):
    def quick(self, who, *extra, project=None):
        self.run_as(who, "quick", "--title", "Fix typo", "--what", "The README says 'teh'.",
                    "--verify", "grep -c teh README.md", *extra, project=project)

    def test_orchestrator_quick_is_ready_and_unclaimed(self):
        self.quick(SIG_CC)
        t = self.g.items[1]
        self.assertEqual(ticket.ticket_type(t["body"]), "fix")
        self.assertEqual(ticket.lint_ticket(t["body"]), [])
        self.assertIn("Part of: none", t["body"])
        self.assertEqual(self.status(1), ["ready-for-agent"])
        self.assertFalse(ticket.active_claim(t["comments"]))
        self.assertTrue(any(c["body"].startswith("Ready") for c in t["comments"]))
        self.assertIn("next --role implementer", self.last_output)
        self.assertIn("Build #1", self.next_for(SIG_OC, "implementer"))

    def test_implementer_quick_is_claimed(self):
        self.quick(SIG_OC)
        self.assertEqual(self.status(1), ["in-progress"])
        claim = ticket.active_claim(self.g.items[1]["comments"])
        self.assertEqual(ticket.role_of(ticket.parse_signature(claim["body"])), "implementer")
        self.assertIn("Base: main", self.last_output)

    def test_small_fixes_spec_is_the_default_parent(self):
        self.plan()
        project = dict(PROJECT, small_fixes_spec=1)
        self.quick(SIG_OC, project=project)
        n = max(self.g.items)
        self.assertIn("Part of: #1", self.g.items[n]["body"])
        self.assertIn(f"Base: {SPEC_BRANCH}", self.last_output)
        self.quick(SIG_CC, "--parent", "1", project=dict(PROJECT, small_fixes_spec=None))
        self.assertIn("Part of: #1", self.g.items[max(self.g.items)]["body"])
        self.quick(SIG_CC, project=dict(PROJECT, small_fixes_spec=None))
        self.assertIn("Part of: none", self.g.items[max(self.g.items)]["body"])

    def test_quick_builds_reviews_and_merges_into_the_spec(self):
        self.plan()
        self.quick(SIG_CC, project=dict(PROJECT, small_fixes_spec=1))
        n = max(self.g.items)
        pr = self.claim_and_pr(n)
        self.approve(pr)
        self.cc("merge", str(pr))
        self.assertEqual(self.status(n), ["landed-on-integration"])
        self.assertEqual(self.audit(), [])

    def test_a_pr_too_big_for_githubs_diff_still_merges(self):
        self.plan()
        self.quick(SIG_CC, project=dict(PROJECT, small_fixes_spec=1))
        n = max(self.g.items)
        pr = self.claim_and_pr(n)
        self.g.items[pr]["diff_capped"] = True                 # GitHub's 406 past 20,000 lines or 300 files
        self.approve(pr)
        self.cc("merge", str(pr))
        self.assertEqual(self.status(n), ["landed-on-integration"])

    def test_a_small_fixes_ticket_is_claimed_once_claim_brings_main_into_its_branch(self):
        self.plan()
        self.project = dict(PROJECT, small_fixes_spec=1)
        self.quick(SIG_CC)
        n = max(self.g.items)
        self.g.commit("main")                                   # a ship whose merge into Small fixes didn't happen
        self.oc("claim", str(n))
        self.assertIn(f"Base: {SPEC_BRANCH}", self.last_output)
        self.assertLessEqual(self.g.branches["main"], self.g.branches[SPEC_BRANCH], "main is in the branch now")
        self.assertIn("merged main and pushed", self.last_output, "claim shows what it did to the branch")

    def test_claim_bringing_main_into_a_small_fixes_branch_keeps_its_open_ship_pr_approved(self):
        self.plan()
        self.project = dict(PROJECT, small_fixes_spec=1)
        self.quick(SIG_CC)
        n = max(self.g.items)
        self.g.commit(SPEC_BRANCH)
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.approve(ship)
        old = self.head_of(ship)
        self.g.commit("main")
        self.oc("claim", str(n))
        self.assertNotEqual(self.head_of(ship), old, "main went into the ship PR's branch")
        self.assertTrue(ticket.valid_approval(self.g.pr_view(ship), False), "and the approval still holds")

    def test_a_small_fixes_ticket_stays_unclaimed_when_main_conflicts_with_its_branch(self):
        self.plan()
        self.project = dict(PROJECT, small_fixes_spec=1)
        self.quick(SIG_CC)
        n = max(self.g.items)
        self.g.commit("main")
        self.g.merge_conflict = True
        with self.assertRaises(ticket.ContractError) as refused:
            self.oc("claim", str(n))
        self.assertEqual(self.status(n), ["ready-for-agent"])
        first = str(refused.exception).splitlines()[0]               # a relay clips the refusal: the first line must carry the instruction
        self.assertIn(SPEC_BRANCH, first)
        self.assertIn("orchestrator", first)

    def test_quick_refuses_bad_verify(self):
        for bad in ("", "a `b`"):
            with self.assertRaises(ticket.ContractError):
                self.run_as(SIG_CC, "quick", "--title", "x", "--what", "y", "--verify", bad)
        self.assertEqual(self.g.items, {})

    def wait(self, *extra, create_on_sleep=False):
        sleeps, real = [], ticket.time.sleep

        def fake_sleep(seconds):
            sleeps.append(seconds)
            self.g.tick(seconds / 60)
            if create_on_sleep and len(sleeps) == 1:
                self.quick(SIG_CC)

        ticket.time.sleep = fake_sleep
        err = StringIO()
        try:
            with redirect_stderr(err):
                self.run_as(SIG_OC, "next", "--role", "implementer", *extra)
        finally:
            ticket.time.sleep = real
        return sleeps, err.getvalue()

    def test_next_wait_wakes_when_a_job_appears(self):
        sleeps, _ = self.wait("--wait", "1h", "--every", "30", create_on_sleep=True)
        self.assertEqual(sleeps, [30])
        self.assertIn("Build #1", self.last_output)

    def test_next_wait_times_out_quietly(self):
        sleeps, err = self.wait("--wait", "90s", "--every", "30")
        self.assertEqual(self.last_output, "")
        self.assertEqual(len(sleeps), 3)
        self.assertIn("Nothing for the implementer after 90s.", err)

    def test_next_wait_rejects_bad_duration(self):
        with self.assertRaises(ticket.ContractError):
            self.run_as(SIG_OC, "next", "--role", "implementer", "--wait", "soon")


class NextLoops(Sim):
    """`next` for the orchestrator: batch end, in-flight work, the list limit, cheap idle checks."""

    def start_batch(self, tickets="2,3"):
        self.batch_start(tickets)
        return self.last_output.strip()

    def test_batch_report_prompts_batch_end_once(self):
        self.plan()
        self.start_batch()
        self.assertNotIn("End batch", self.next_for(SIG_CC, "orchestrator"))
        self.g.items[2]["labels"] = {"landed-on-integration"}
        self.g.items[3]["labels"] = {"needs-info"}             # handed off stuck: nothing is left to claim
        self.oc("note", "1", "--keyword", "Batch report", "--file", self.file("Landed #2; #3 stuck."))
        job = self.next_for(SIG_CC, "orchestrator")
        self.assertIn("`ticket.py batch end --tickets 2,3 --spec 1", job)
        self.assertEqual(self.next_for(SIG_OC, "implementer"), "")
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 41/41")
        self.assertNotIn("End batch", self.next_for(SIG_CC, "orchestrator"))

    def test_a_report_posted_while_work_is_still_claimable_does_not_end_the_batch(self):
        self.plan()
        self.start_batch()
        self.oc("note", "1", "--keyword", "Batch report", "--file", self.file("Midway: #2 built."))
        self.assertNotIn("End batch", self.next_for(SIG_CC, "orchestrator"))
        self.assertIn("Run the batch on spec #1", self.next_for(SIG_OC, "implementer"))
        self.g.items[2]["labels"] = {"landed-on-integration"}
        self.g.items[2]["touched"] = self.g.iso()
        self.assertNotIn("End batch", self.next_for(SIG_CC, "orchestrator"), "#3 is claimable now that #2 landed")
        self.g.tick()
        self.g.items[3]["labels"] = {"needs-info"}
        self.g.items[3]["touched"] = self.g.iso()
        self.assertIn("End batch", self.next_for(SIG_CC, "orchestrator"))

    def test_batch_end_waits_for_a_report_after_the_start(self):
        self.plan()
        self.start_batch()
        self.g.items[2]["labels"] = {"landed-on-integration"}
        self.g.items[3]["labels"] = {"needs-info"}             # handed off stuck: nothing is left to claim
        self.oc("note", "1", "--keyword", "Batch report", "--file", self.file("First run."))
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 1/1")
        self.housekeep()                                # clear the duty the batch end raised
        self.g.items[2]["labels"] = {"ready-for-agent"}
        self.start_batch("2")                           # a second run: the old report doesn't count
        self.assertNotIn("End batch", self.next_for(SIG_CC, "orchestrator"))
        self.g.items[2]["labels"] = {"needs-info"}      # the second run ends too
        self.oc("note", "1", "--keyword", "Batch report", "--file", self.file("Second run."))
        self.assertIn("--tickets 2 --spec 1", self.next_for(SIG_CC, "orchestrator"))

    def test_batch_end_lists_the_tickets_the_start_note_recorded(self):
        self.plan()
        self.start_batch()
        self.g.items[3]["state"] = "CLOSED"             # no longer in the open list, still in the batch
        self.g.items[2]["labels"] = {"landed-on-integration"}
        self.oc("note", "1", "--keyword", "Batch report", "--file", self.file("Done."))
        self.assertIn("--tickets 2,3 --spec 1", self.next_for(SIG_CC, "orchestrator"))

    def test_next_resumes_a_claim_hidden_by_the_comment_list_limit(self):
        self.plan()
        self.oc("claim", "2")
        for _ in range(101):                                      # the list's last 100 comments have no claim
            self.g.raw_comment(2, "Note\n\nunrelated activity")
        self.assertIn("Resume #2", self.next_for(SIG_OC, "implementer"))

    def test_next_still_sees_a_batch_hidden_by_the_comment_list_limit(self):
        self.plan()
        self.start_batch()
        for _ in range(101):                                      # the Batch note is no longer in the last 100
            self.g.raw_comment(2, "Note\n\nunrelated activity")
        self.g.items[2]["labels"] = {"landed-on-integration"}
        self.g.items[3]["labels"] = {"needs-info"}             # handed off stuck: nothing is left to claim
        self.oc("note", "1", "--keyword", "Batch report", "--file", self.file("Done."))
        self.assertIn("End batch", self.next_for(SIG_CC, "orchestrator"))

    def test_batch_end_creates_the_pr_before_posting_batch_ended(self):
        self.plan()
        target = self.start_batch()
        self.g.commit(target, SPEC_BRANCH)                        # something landed, so GitHub allows a PR
        real = FakeGitHubRunner._pr
        def fail_create(runner, verb, rest, input):
            if verb == "create":
                raise ticket.ContractError("gh pr create failed")
            return real(runner, verb, rest, input)
        FakeGitHubRunner._pr = fail_create
        try:
            with self.assertRaisesRegex(ticket.ContractError, "pr create failed"):
                self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 41/41")
        finally:
            FakeGitHubRunner._pr = real
        self.assertFalse(any(c["body"].startswith(ticket.KW_BATCH_END)
                             for c in self.g.items[2]["comments"]))
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 41/41")
        self.assertEqual(len([i for i in self.g.items.values() if i["kind"] == "pr"]), 1)
        self.assertTrue(any(c["body"].startswith(ticket.KW_BATCH_END)
                            for c in self.g.items[2]["comments"]))
        self.assert_clean()

    def test_batch_end_retries_when_batch_ended_had_no_pr(self):
        self.plan()
        target = self.start_batch()
        self.g.commit(target, SPEC_BRANCH)                        # the retry can open a PR for this work
        for n in (2, 3):                                          # an older run posted the comment before the PR
            self.g.raw_comment(n, ticket.format_comment(ticket.KW_BATCH_END, "Batch run finished.", SIG_CC))
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 41/41")
        prs = [i for i in self.g.items.values() if i["kind"] == "pr" and i["headRefName"].startswith("batch/")]
        self.assertEqual(len(prs), 1)

    def test_batch_end_with_no_commits_skips_the_pr_and_is_idempotent(self):
        self.plan()
        target = self.start_batch()
        args = ("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 41/41")
        self.cc(*args)
        self.assertIn("Nothing landed in the batch; no PR was opened.", self.last_output)
        self.assertEqual([i for i in self.g.items.values() if i["kind"] == "pr" and i["headRefName"] == target], [])
        counts = lambda: [sum(c["body"].startswith(ticket.KW_BATCH_END) for c in self.g.items[n]["comments"])
                          for n in (2, 3)]
        self.assertEqual(counts(), [1, 1])
        self.cc(*args)
        self.assertEqual(counts(), [1, 1], "a second end changes nothing")
        self.assertIn("Nothing landed in the batch", self.last_output)

    def test_batch_end_reuses_the_pr_after_a_partial_failure(self):
        self.plan()
        target = self.start_batch()
        self.g.commit(target, SPEC_BRANCH)
        real, calls = FakeGitHubRunner.run, [0]
        def fail_second_note(runner, args, **kw):
            if args[:3] == ["gh", "issue", "comment"]:
                calls[0] += 1
                if calls[0] == 2:
                    raise ticket.ContractError("comment failed")
            return real(runner, args, **kw)
        FakeGitHubRunner.run = fail_second_note
        try:
            with self.assertRaisesRegex(ticket.ContractError, "comment failed"):
                self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 41/41")
        finally:
            FakeGitHubRunner.run = real
        prs = [i for i in self.g.items.values() if i["kind"] == "pr" and i["headRefName"] == target]
        self.assertEqual(len(prs), 1, "the PR was created before the comment failed")
        self.assertTrue(any(c["body"].startswith(ticket.KW_BATCH_END) for c in self.g.items[2]["comments"]))
        self.assertFalse(any(c["body"].startswith(ticket.KW_BATCH_END) for c in self.g.items[3]["comments"]))
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 41/41")
        self.assertIn("already exists", self.last_output)
        self.assertEqual(len([i for i in self.g.items.values() if i["kind"] == "pr" and i["headRefName"] == target]), 1)
        self.assertTrue(any(c["body"].startswith(ticket.KW_BATCH_END) for c in self.g.items[3]["comments"]),
                        "the remaining note is posted on the retry")
        before = [sum(c["body"].startswith(ticket.KW_BATCH_END) for c in self.g.items[n]["comments"]) for n in (2, 3)]
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 41/41")
        self.assertEqual([sum(c["body"].startswith(ticket.KW_BATCH_END) for c in self.g.items[n]["comments"])
                          for n in (2, 3)], before, "a clean rerun adds no notes")

    def test_batch_end_comes_before_other_orchestrator_jobs(self):
        self.plan()
        self.start_batch()
        self.cc("new", "--title", "Loose", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.g.items[2]["labels"] = {"landed-on-integration"}
        self.g.items[3]["labels"] = {"needs-info"}             # handed off stuck: nothing is left to claim
        self.oc("note", "1", "--keyword", "Batch report", "--file", self.file("Done."))
        self.g.raw_label(4, "needs-triage")
        self.assertIn("End batch", self.next_for(SIG_CC, "orchestrator"))

    def test_a_batch_with_nothing_claimable_is_not_offered_until_a_blocker_closes(self):
        self.cc("new", "--title", "Chapters from units", "--file", self.file(SPEC))
        self.approve_spec()
        self.cc("integration", "--spec", "1")
        self.cc("new", "--title", "Elsewhere", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        blocked = SLICE.replace("#10", "#1").replace("Blocked by: none", "Blocked by: #2")
        for title in ("Cut chapters", "Trim titles"):
            self.cc("new", "--title", title, "--file", self.file(blocked), "--parent", "1", "--blocked-by", "2")
        with self.assertRaises(ticket.ContractError):
            self.batch_start("3,4")                     # every ticket waits on open #2: no batch starts
        self.g.items[2]["state"] = "CLOSED"
        self.batch_start("3,4")
        self.g.items[2]["state"] = "OPEN"               # the blocker is open again: the batch has nothing to claim
        self.assertNotIn("Run the batch", self.next_for(SIG_OC, "implementer"))
        self.g.items[2]["state"] = "CLOSED"
        self.assertIn("Run the batch", self.next_for(SIG_OC, "implementer"))

    def test_no_start_job_while_every_ticket_waits_on_a_blocker_outside_the_spec(self):
        self.cc("new", "--title", "Chapters from units", "--file", self.file(SPEC))
        self.approve_spec()
        self.cc("integration", "--spec", "1")
        self.cc("new", "--title", "Elsewhere", "--file", self.file(SLICE.replace("Part of: #10", "Part of: none")))
        blocked = SLICE.replace("#10", "#1").replace("Blocked by: none", "Blocked by: #2")
        for title in ("Cut chapters", "Trim titles"):
            self.cc("new", "--title", title, "--file", self.file(blocked), "--parent", "1", "--blocked-by", "2")
        self.approve_breakdown()
        self.cc("check", "2", "--promote")
        self.housekeep()
        self.assertNotIn("Start the batch", self.next_for(SIG_CC, "orchestrator"))
        self.oc("claim", "2")                                    # held, so no dispatch job hides the idle note
        self.assertIn("#2", self.next_err(SIG_CC, "orchestrator")[1])      # the idle note names what it waits on
        self.g.items[2]["state"] = "CLOSED"
        self.assertIn("Start the batch", self.next_for(SIG_CC, "orchestrator"))

    def test_batch_end_needs_no_probes_when_nothing_landed(self):
        self.plan()
        self.start_batch()
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1")
        self.assertEqual([sum(c["body"].startswith(ticket.KW_BATCH_END) for c in self.g.items[n]["comments"])
                          for n in (2, 3)], [1, 1])

    def test_the_batch_pr_lists_the_dependencies_its_tickets_added_so_it_can_merge(self):
        self.plan()
        self.start_batch()
        pr = self.claim_and_pr(2)
        self.g.items[pr]["body"] = self.g.items[pr]["body"].replace(
            "\n\n\u2014 ", "\n\n## Dependencies\n- widget \u2014 https://registry.npmjs.org/widget\n\n\u2014 ")
        self.g.items[pr]["files"] = ["web/package.json"]
        self.oc("merge", str(pr), "--batch")
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 1/2")
        bpr = max(n for n, x in self.g.items.items() if x["kind"] == "pr")
        self.assertIn("## Dependencies\n- widget \u2014 https://registry.npmjs.org/widget\n", self.g.items[bpr]["body"])
        self.g.items[bpr]["files"] = ["web/package.json"]            # the same manifest change is in the batch PR's diff
        self.approve(bpr)
        self.cc("merge", str(bpr))                                   # lint wants the Dependencies section
        self.assertEqual(self.g.items[bpr]["state"], "MERGED")

    def test_the_ship_pr_gets_its_dependencies_from_the_landed_prs_when_its_review_starts(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.g.items[pr]["body"] = self.g.items[pr]["body"].replace(
            "\n\n\u2014 ", "\n\n## Dependencies\n- widget \u2014 https://registry.npmjs.org/widget\n\n\u2014 ")
        self.g.items[pr]["files"] = ["web/package.json"]
        self.approve(pr)
        self.cc("merge", str(pr))
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.g.items[ship]["files"] = ["web/package.json"]
        self.assertTrue(any("Dependencies" in p for p in ticket.lint_pr(
            self.g.items[ship]["body"], SPEC_BRANCH, ["web/package.json"])))
        self.run_as(SIG_RV, "review", str(ship), "start")
        self.assertEqual([p for p in ticket.lint_pr(self.g.items[ship]["body"], SPEC_BRANCH, ["web/package.json"])
                          if "Dependencies" in p], [])
        self.assertIn("widget", self.g.items[ship]["body"])

    def test_an_unsigned_ship_pr_body_still_gets_its_dependencies_when_its_review_starts(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.g.items[pr]["body"] = self.g.items[pr]["body"].replace(
            "\n\n\u2014 ", "\n\n## Dependencies\n- widget \u2014 https://registry.npmjs.org/widget\n\n\u2014 ")
        self.g.items[pr]["files"] = ["web/package.json"]
        self.approve(pr)
        self.cc("merge", str(pr))
        ship = self.g.open_pr("spec/1: chapters", "## Summary\nChapters.", SPEC_BRANCH, "main")      # no signature line
        self.run_as(SIG_RV, "review", str(ship), "start")
        self.assertEqual(self.g.items[ship]["body"].count("## Dependencies"), 1)
        self.assertIn("widget", self.g.items[ship]["body"])

    def test_the_batch_pr_dependencies_follow_a_late_ticket_and_are_edited_only_when_they_change(self):
        self.plan()
        self.start_batch()
        self.oc("merge", str(self.claim_and_pr(2)), "--batch")
        end = ("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 1/2")
        self.cc(*end)
        bpr = max(n for n, x in self.g.items.items() if x["kind"] == "pr")
        self.cc(*end)
        self.assertNotIn("Updated the Dependencies", self.last_output, "nothing changed: no edit")
        self.cc("new", "--title", "Fix from review", "--file", self.file(SLICE.replace("#10", "#1")),
                "--parent", "1", "--from", str(bpr))                  # a finding on the open batch PR joins the batch
        fix = max(self.g.items)
        self.cc("check", str(fix), "--promote")
        late = self.claim_and_pr(fix)
        self.g.items[late]["body"] = self.g.items[late]["body"].replace(
            "\n\n\u2014 ", "\n\n## Dependencies\n- widget \u2014 https://registry.npmjs.org/widget\n\n\u2014 ")
        self.oc("merge", str(late), "--batch")
        self.cc("batch", "end", "--tickets", str(fix), "--spec", "1", "--probes", "pytest -q green 1/1")
        self.assertIn("Updated the Dependencies", self.last_output)
        body = self.g.items[bpr]["body"]
        self.assertEqual(body.count("## Dependencies"), 1)
        self.assertTrue(body.endswith("## Dependencies\n- widget \u2014 https://registry.npmjs.org/widget\n\n\u2014 orchestrator"), body)
        self.assertIn("## Merge Danger\n", body)
        self.cc("batch", "end", "--tickets", str(fix), "--spec", "1", "--probes", "pytest -q green 1/1")
        self.assertNotIn("Updated the Dependencies", self.last_output)

    def test_the_owner_wait_message_is_asked_for_only_when_it_changes(self):
        self.plan()
        self.cc("new", "--title", "Loose slice", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.cc("check", "4", "--promote")
        self.oc("claim", "2")
        self.oc("claim", "4")
        self.oc("set", "4", "needs-info", "--note", "Which API do we stub?")
        first = self.next_err(SIG_CC, "orchestrator")[1]
        again = self.next_err(SIG_CC, "orchestrator")[1]
        self.assertIn(ticket.wait_message(1), first)
        self.assertNotIn(ticket.wait_message(1), again)
        self.cc("new", "--title", "Another slice", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.cc("check", "5", "--promote")
        self.oc("claim", "5")
        self.oc("set", "5", "needs-info", "--note", "Which API do we stub?")
        changed = self.next_err(SIG_CC, "orchestrator")[1]
        self.assertIn(ticket.wait_message(2), changed)

    def test_a_verify_test_the_project_verify_never_runs_is_warned_about_not_refused(self):
        script = self.tmp / "workspace" / "demo" / "tools" / "verify.sh"
        script.parent.mkdir(parents=True, exist_ok=True)
        project = dict(self.project, verify_command="sh tools/verify.sh")
        body = self.file(SLICE.replace("#10", "#1"))
        script.write_text("python3 -m pytest tests/test_other.py\n")
        self.assertEqual(self.run_as(SIG_CC, "lint", "ticket", body, project=project), 0)
        self.assertIn("WARN tests/test_chapters.py", self.last_output)
        self.cc("new", "--title", "Chapters", "--file", self.file(SPEC))
        self.run_as(SIG_CC, "new", "--title", "Cut", "--file", body, "--parent", "1", project=project)
        self.assertIn("WARN tests/test_chapters.py", self.last_output)
        self.assertEqual(len(self.g.items), 2, "filed anyway")
        script.write_text("python3 -m pytest tests/test_chapters.py\n")
        self.run_as(SIG_CC, "lint", "ticket", body, project=project)
        self.assertNotIn("WARN", self.last_output)
        own = self.file(SLICE.replace("#10", "#1").replace("`python3 -m pytest tests/test_chapters.py`", "`sh tools/verify.sh`"))
        script.write_text("true\n")
        self.run_as(SIG_CC, "lint", "ticket", own, project=project)
        self.assertNotIn("WARN", self.last_output)

    def test_a_draft_may_name_unfiled_tickets_but_filing_may_not(self):
        draft = SLICE.replace("#10", "#1").replace("Blocked by: none", "Blocked by: #NN01, #2")
        self.assertEqual(self.cc("lint", "ticket", self.file(draft)), 0)
        self.cc("new", "--title", "Chapters from units", "--file", self.file(SPEC))
        with self.assertRaises(ticket.ContractError):
            self.cc("new", "--title", "Draft", "--file", self.file(draft), "--parent", "1")
        self.assertEqual(len(self.g.items), 1)

    def test_idle_orchestrator_says_whether_to_keep_going(self):
        out, err = self.next_err(SIG_CC, "orchestrator")
        self.assertEqual((out, "Nothing is left." in err), ("", True))
        self.plan()
        self.oc("claim", "2")
        out, err = self.next_err(SIG_CC, "orchestrator")
        self.assertEqual(out, "")
        self.assertIn("still in flight: #2 Cut chapters (in progress)", err)
        self.assertIn("--wait", err)
        self.oc("set", "2", "needs-info", "--note", "Which API do we stub?")
        out, err = self.next_err(SIG_CC, "orchestrator")
        self.assertIn("Only the owner can unblock what is left: #2 Cut chapters", err)
        self.assertNotIn("in flight", err)

    def test_in_flight_work_and_an_owner_item_hold_the_owner_item_for_the_report(self):
        self.plan()
        self.cc("new", "--title", "Loose slice", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.cc("check", "4", "--promote")
        self.oc("claim", "2")
        self.oc("claim", "4")
        self.oc("set", "4", "needs-info", "--note", "Which API do we stub?")
        out, err = self.next_err(SIG_CC, "orchestrator")
        self.assertEqual(out, "")
        self.assertIn("in flight: #2 Cut chapters (in progress)", err)
        self.assertIn("--wait", err)
        self.assertIn("#4 Loose slice", err)
        self.assertIn("Report", err)
        self.assertIn("one thing will need you", err)
        self.assertNotIn("nothing needs you", err)
        self.assertNotIn("Only the owner can unblock", err)

    def test_needs_review_with_no_reviewable_pr_yet_is_in_flight(self):
        self.plan()
        self.oc("claim", "2")
        self.g.items[2]["labels"] -= {"in-progress"}
        self.g.items[2]["labels"] |= {"needs-review"}
        out, err = self.next_err(SIG_CC, "orchestrator")
        self.assertEqual(out, "")
        self.assertIn("still in flight: #2 Cut chapters (in review)", err)

    def test_pr_into_main_waits_on_the_owner_not_in_flight(self):
        self.plan()
        self.oc("claim", "2")                                    # held (#3 waits on it): nothing is left to dispatch
        self.g.commit(SPEC_BRANCH)
        pr = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.approve(pr)
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))   # reviewed and closed out: only the go-ahead is left
        _, err = self.next_err(SIG_CC, "orchestrator")
        self.assertIn("PR #4 spec/1: chapters (into main)", err)            # held for the Report while #2 is in flight

    def test_orchestrator_wait_stops_when_nothing_is_in_flight(self):
        sleeps, real = [], ticket.time.sleep

        def bounded_sleep(seconds):                     # a broken exit fails here instead of spinning
            sleeps.append(seconds)
            self.g.tick(seconds / 60)
            if len(sleeps) > 5:
                raise AssertionError("next --wait kept waiting with nothing in flight")

        ticket.time.sleep = bounded_sleep
        try:
            _, err = self.next_err(SIG_CC, "orchestrator", "--wait", "1h", "--every", "30")
        finally:
            ticket.time.sleep = real
        self.assertEqual(sleeps, [])
        self.assertIn("Nothing is left.", err)

    def test_pr_and_issue_lists_are_not_cut_at_30(self):
        self.plan()
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.g.items[ship]["baseRefName"] = "spec/other"      # an integration PR to review, the oldest open PR
        self.g.branches["spec/other"] = {"c0"}
        for k in range(31):
            self.g.open_pr(f"junk {k}", "no closing line", f"junk/{k}", "main")
        self.assertRegex(self.next_for(SIG_CC, "orchestrator"), rf"Review (ship )?PR #{ship}\b")

    # idle checks: one cheap call per poll, a full check only when the repo changed
    def waiting(self, on_sleep=None, wait="90s", role="implementer"):
        calls, sleeps = [], []
        real_job, real_sleep = reports.next_job, ticket.time.sleep

        def counting(ctx, r, info=None):
            calls.append(1)
            return real_job(ctx, r, info)

        def fake_sleep(seconds):
            sleeps.append(seconds)
            self.g.tick(seconds / 60)
            if on_sleep and len(sleeps) == 1:
                on_sleep()

        reports.next_job, ticket.time.sleep = counting, fake_sleep
        try:
            self.g.probes = 0
            self.next_err(SIG_OC, role, "--wait", wait, "--every", "30")
        finally:
            reports.next_job, ticket.time.sleep = real_job, real_sleep
        return len(calls), len(sleeps)

    def spec_only(self):
        self.cc("new", "--title", "Chapters from units", "--file", self.file(SPEC))

    def test_idle_polls_skip_the_full_check_while_nothing_changes(self):
        self.spec_only()
        full, slept = self.waiting()
        self.assertEqual((full, slept, self.g.probes), (1, 3, 4))

    def test_fallback_pr_list_is_not_cut_at_30(self):
        self.spec_only()
        self.housekeep()
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.g.items[ship]["baseRefName"] = "spec/other"      # an integration PR to review, the oldest open PR
        self.g.branches["spec/other"] = {"c0"}
        for k in range(31):
            self.g.open_pr(f"junk {k}", "no closing line", f"junk/{k}", "main")
        self.run_as(SIG_CC, "next", "--role", "orchestrator", project=dict(PROJECT, mirror=False))
        self.assertRegex(self.last_output, rf"Review (ship )?PR #{ship}\b")

    def test_second_next_uses_no_graphql_lists_and_one_conditional_probe(self):
        self.spec_only()
        self.next_err(SIG_OC, "implementer")
        self.g.list_calls, self.g.probes = 0, 0
        self.next_err(SIG_OC, "implementer")
        self.assertEqual(self.g.list_calls, 0)
        self.assertEqual(self.g.probes, 1)

    def test_a_change_triggers_one_more_full_check(self):
        self.spec_only()
        full, slept = self.waiting(on_sleep=lambda: self.g.raw_comment(1, "A note from the owner."),
                                   wait="3m")                   # the comment itself takes a minute of fake time
        self.assertEqual((full, slept), (2, 4))

    def test_a_job_found_after_a_change_is_printed(self):
        self.spec_only()                                    # nothing for the implementer yet
        sleeps = []
        real = ticket.time.sleep

        def fake_sleep(seconds):
            sleeps.append(seconds)
            self.g.tick(seconds / 60)
            if len(sleeps) == 1:
                self.quick(SIG_CC)

        ticket.time.sleep = fake_sleep
        try:
            out, _ = self.next_err(SIG_OC, "implementer", "--wait", "1h", "--every", "30")
        finally:
            ticket.time.sleep = real
        self.assertEqual(sleeps, [30])
        self.assertIn("Build #2", out)

    def quick(self, who):
        self.run_as(who, "quick", "--title", "Fix typo", "--what", "The README says 'teh'.",
                    "--verify", "grep -c teh README.md")

    def test_an_unreadable_probe_falls_back_to_full_checks(self):
        self.spec_only()
        real = reports.latest_update
        reports.latest_update = lambda ctx: None
        try:
            full, slept = self.waiting()
        finally:
            reports.latest_update = real
        self.assertEqual((full, slept), (4, 3))


class MirrorRaces(Sim):
    """The copy can lag; a read that guards a write cannot."""

    def test_claim_rechecks_fresh_even_when_the_copy_is_stale(self):
        self.plan()
        other = self.stale_copy()
        self.oc("claim", "2")                       # agent A claims
        stale = mirror.Mirror(mirror.mirror_path(other))
        self.assertFalse(any(ticket.active_claim(i["comments"])
                             for i in stale.issues("open") if i["number"] == 2))
        with self.assertRaisesRegex(ticket.ContractError, "already claimed"):
            self.run_stale(other, SIG_OC, "claim", "2")           # agent B, stale copy

    def test_handoff_right_after_a_claim_sees_the_claim(self):
        self.plan()
        self.oc("claim", "2")
        self.oc("handoff", "2", "--file", self.file(handoff("stuck")))
        self.assertEqual(self.status(2), ["needs-info"])


class Survey(Sim):
    def land(self, n: int):
        pr = self.claim_and_pr(n)
        self.approve(pr)
        self.cc("merge", str(pr))

    def test_survey_due_by_merged_tickets_not_time(self):
        project = dict(PROJECT, survey_every_merged_tickets=2)
        self.plan()
        self.land(2)
        self.g.tick(60 * 24 * 30)                       # a month passing changes nothing
        self.run_as(SIG_CC, "next", "--role", "orchestrator", project=project)
        self.assertNotIn("survey", self.last_output.lower())
        self.land(3)
        self.run_as(SIG_CC, "next", "--role", "orchestrator", project=project)
        self.assertIn("Architecture survey due: 2 ticket PRs", self.last_output)
        self.cc("note", "1", "--keyword", "Survey", "--file", self.file("Surveyed the cut-chapters area."))
        self.run_as(SIG_CC, "next", "--role", "orchestrator", project=project)
        self.assertNotIn("survey", self.last_output.lower())

    def test_a_due_retro_comes_before_a_due_survey(self):
        project = dict(PROJECT, survey_every_merged_tickets=1)
        self.plan()
        self.land(2)
        self.cc("note", "1", "--keyword", "Shipped", "--file", self.file("Shipped to main."))
        self.housekeep()
        self.run_as(SIG_CC, "next", "--role", "orchestrator", project=project)
        self.assertTrue(self.last_output.startswith("Retro due"), self.last_output)
        self.cc("note", "1", "--keyword", "Retro", "--file", self.file("retro: none"))
        self.run_as(SIG_CC, "next", "--role", "orchestrator", project=project)
        self.assertIn("Architecture survey due", self.last_output)

    def test_a_survey_note_older_than_the_comment_list_limit_still_counts(self):
        project = dict(PROJECT, survey_every_merged_tickets=2)
        self.plan()
        self.land(2)
        self.cc("note", "1", "--keyword", "Survey", "--file", self.file("Surveyed the cut-chapters area."))
        for _ in range(101):                                      # push the Survey note out of list's last 100
            self.g.raw_comment(1, "Note\n\nunrelated activity")
        self.land(3)
        self.run_as(SIG_CC, "next", "--role", "orchestrator", project=project)
        self.assertNotIn("survey", self.last_output.lower())

    def test_survey_by_count_is_off_by_default(self):
        self.plan()
        self.land(2)
        self.land(3)
        self.run_as(SIG_CC, "next", "--role", "orchestrator")
        self.assertNotIn("survey", self.last_output.lower())
        self.run_as(SIG_CC, "next", "--role", "orchestrator", project=dict(PROJECT, survey_every_merged_tickets=1))
        self.assertIn("Architecture survey due", self.last_output)
        self.run_as(SIG_CC, "next", "--role", "orchestrator", project=dict(PROJECT, survey_every_merged_tickets=0))
        self.assertNotIn("survey", self.last_output.lower())

    def test_only_the_orchestrator_signs_a_survey(self):
        self.plan()
        with self.assertRaises(ticket.ContractError):
            self.oc("note", "1", "--keyword", "Survey", "--file", self.file("x"))


class Duties(Sim):
    """`next` names the duties a model would skip: activity, never a time guess."""

    def next_with(self, project, sig=SIG_CC):
        self.run_as(sig, "next", "--role", "orchestrator", project=project)
        return self.last_output.strip()

    def start_batch(self, tickets="2,3"):
        self.batch_start(tickets)

    def test_housekeeping_due_after_a_batch_end_until_the_note(self):
        self.plan()                                     # posts the session-start Housekeeping note
        self.start_batch()
        self.assertNotIn("Housekeeping due", self.next_for(SIG_CC, "orchestrator"))
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 2/2")
        self.assertEqual(self.next_for(SIG_CC, "orchestrator").splitlines(),
                         ["Housekeeping due: run `ticket.py housekeep` (it records the Housekeeping note on spec #1 itself).",
                          ticket.LOOP_LINE], "a routine job: the loop does it")
        self.housekeep()
        self.assertNotIn("Housekeeping due", self.next_for(SIG_CC, "orchestrator"))

    def test_housekeeping_due_with_no_note_and_targets_small_fixes_spec(self):
        self.cc("new", "--title", "Chapters from units", "--file", self.file(SPEC))
        self.assertIn("Housekeeping due: run `ticket.py housekeep`", self.next_for(SIG_CC, "orchestrator"))
        self.assertIn("on spec #1", self.next_for(SIG_CC, "orchestrator"))
        self.cc("new", "--title", "Another spec", "--file", self.file(SPEC))
        project = dict(PROJECT, small_fixes_spec=2)
        self.cc("note", "1", "--keyword", "Housekeeping", "--file", self.file("done"))
        self.assertIn("on spec #2", self.next_with(project))
        self.cc("note", "2", "--keyword", "Housekeeping", "--file", self.file("done"))
        self.assertNotIn("Housekeeping due", self.next_with(project))

    def test_retro_due_after_ship_until_the_retro_note(self):
        self.plan()
        self.cc("note", "1", "--keyword", "Shipped", "--file", self.file("Shipped to main."))
        self.assertIn("Housekeeping due", self.next_for(SIG_CC, "orchestrator"))
        self.housekeep()
        self.assertEqual(self.next_for(SIG_CC, "orchestrator"),
                         "Retro due on spec #1: run bt-retro in a fresh sub-agent, "
                         "then ticket.py note 1 --keyword Retro")
        self.cc("note", "1", "--keyword", "Retro", "--file", self.file("retro: no candidates"))
        self.assertNotIn("Retro due", self.next_for(SIG_CC, "orchestrator"))

    def test_checkpoint_due_counts_merges_and_verdicts_since_the_report(self):
        project = dict(PROJECT, checkpoint_after_jobs=3)
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.cc("merge", str(pr))
        self.assertNotIn("Checkpoint due", self.next_with(project))    # one merge and one verdict
        pr2 = self.claim_and_pr(3)
        self.approve(pr2)
        self.cc("merge", str(pr2))
        self.assertIn("Checkpoint due: post your Report on the open spec (`ticket.py report` has the facts; "
                      "`ticket.py note <spec> --keyword Report --file <report>`) and keep working", self.next_with(project))
        self.cc("note", "1", "--keyword", "Report", "--file", self.file("session report"))
        self.assertNotIn("Checkpoint due", self.next_with(project))

    def test_a_fresh_session_is_offered_after_a_ship_once_this_session_posted_three_reports(self):
        self.plan()
        root = self.tmp / "workspace" / "demo"
        began = ticket.marker(root, "orchestrator")
        began.parent.mkdir(parents=True, exist_ok=True)
        began.write_text(f"{self.g.now.timestamp():.3f}\n")      # this session began now
        report = lambda: self.cc("note", "1", "--keyword", "Report", "--file", self.file("session report"))
        shipped = lambda: self.cc("note", "1", "--keyword", "Shipped", "--file", self.file("Shipped to main."))
        offered = lambda: "offer the owner a fresh session" in self.next_for(SIG_CC, "orchestrator")
        report(); report(); shipped()
        self.assertFalse(offered(), "two Reports are too few")
        report()
        self.assertFalse(offered(), "the ship is older than the latest Report")
        shipped()
        self.assertTrue(offered())
        report()
        self.assertFalse(offered(), "the offer ends with the Report that makes it")

    def test_a_ticket_pr_merge_does_not_merge_main_into_the_open_branches(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        with mock.patch("ticketlib.merge.main_into_open_branches") as called:
            self.cc("merge", str(pr))
        called.assert_not_called()

    def test_the_old_restart_setting_is_still_read_and_the_new_one_wins(self):
        self.plan()
        pr = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.g.raw_comment(pr, ticket.format_comment(ticket.KW_APPROVED, "Head: aaaaaaa", SIG_CC))
        self.assertIn("Checkpoint due", self.next_with(dict(PROJECT, restart_after_jobs=1)))
        self.assertNotIn("Checkpoint due", self.next_with(dict(PROJECT, restart_after_jobs=1, checkpoint_after_jobs=2)))
        self.assertNotIn("Checkpoint due", self.next_with(dict(PROJECT, restart_after_jobs=1, checkpoint_after_jobs=0)))

    def test_checkpoint_counts_only_orchestrator_and_reviewer_verdicts_and_zero_turns_it_off(self):
        self.plan()
        pr = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.g.raw_comment(pr, ticket.format_comment(ticket.KW_APPROVED, "Head: aaaaaaa", SIG_RV))
        self.assertIn("Checkpoint due", self.next_with(dict(PROJECT, checkpoint_after_jobs=1)))
        other = self.g.open_pr("another", pr_body(None, 1, SIG_OC), "ticket/x", "main")
        self.g.raw_comment(other, ticket.format_comment(ticket.KW_APPROVED, "Head: bbbbbbb", SIG_OC))
        self.assertNotIn("Checkpoint due", self.next_with(dict(PROJECT, checkpoint_after_jobs=2)))
        self.assertNotIn("Checkpoint due", self.next_with(dict(PROJECT, checkpoint_after_jobs=0)))

    def test_duties_are_ordered_housekeeping_then_retro_then_checkpoint(self):
        project = dict(PROJECT, checkpoint_after_jobs=1)
        self.plan()
        self.cc("note", "1", "--keyword", "Shipped", "--file", self.file("shipped"))
        pr = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.g.raw_comment(pr, ticket.format_comment(ticket.KW_APPROVED, "Head: aaaaaaa", SIG_CC))
        self.assertTrue(self.next_with(project).startswith("Housekeeping due"))
        self.housekeep()
        self.assertTrue(self.next_with(project).startswith("Retro due"))
        self.cc("note", "1", "--keyword", "Retro", "--file", self.file("done"))
        self.assertTrue(self.next_with(project).startswith("Checkpoint due"))


class SpecCloses(Sim):
    """A shipped spec closes: `merge` does it when the spec is done, `close` for the rest."""

    def land(self, n: int):
        pr = self.claim_and_pr(n)
        self.approve(pr)
        self.cc("merge", str(pr))

    def ship(self, project=None, tickets=(2, 3)):
        self.plan()
        for n in tickets:
            self.land(n)
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.approve(ship)
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.run_as(SIG_CC, "merge", str(ship), "--owner-go-ahead", "ship it", project=project)
        return ship

    def test_shipping_deletes_the_spec_branch_once_its_landed_tickets_close(self):
        self.g.commit(SPEC_BRANCH)                                 # a full-length head sha
        self.ship()
        self.assertIn(SPEC_BRANCH, self.g.deleted_remote)
        self.assertNotIn("kept remote branch", self.last_output)

    def test_shipping_keeps_the_spec_branch_for_a_ticket_not_yet_landed(self):
        self.ship(tickets=(2,))
        self.assertNotIn(SPEC_BRANCH, self.g.deleted_remote)
        self.assertIn("kept remote branch", self.last_output)

    def test_shipping_a_spec_merges_main_into_the_other_open_spec_branches(self):
        self.g.branches["spec/3-other"], self.g.heads["spec/3-other"] = {"other"}, "other"   # #3 stays open
        self.ship(tickets=(2,))
        self.assertEqual(self.last_output.count("spec/3-other:"), 1)
        self.assertIn("spec/3-other: merged main and pushed", self.last_output)

    def test_merge_leaves_the_spec_open_and_names_what_keeps_it_open(self):
        self.ship(tickets=(2,))
        self.assertEqual(self.g.items[1]["state"], "OPEN")
        self.assertIn("Spec #1 stays open: #3 still open", self.last_output)

    def test_close_refuses_a_spec_with_open_tickets_then_allows_it_once_they_close(self):
        self.ship(tickets=(2,))
        with self.assertRaisesRegex(ticket.ContractError, "still open under it: #3"):
            self.cc("close", "1", "--reason", "completed")
        self.cc("close", "3", "--reason", "not-planned", "--note", "no longer needed")
        self.cc("close", "1", "--reason", "completed")
        self.assertEqual((self.g.items[1]["state"], self.g.items[1]["stateReason"]), ("CLOSED", "COMPLETED"))
        self.assertIn("Closed", self.g.items[1]["comments"][-1]["body"])
        self.assert_clean()

    def test_close_refuses_a_spec_before_its_ship_pr_merges(self):
        self.plan()
        with self.assertRaisesRegex(ticket.ContractError, "ship PR .* hasn't merged"):
            self.cc("close", "1", "--reason", "completed")

    def test_a_ship_pr_merged_after_the_copy_was_taken_still_lets_the_spec_close(self):
        self.plan()
        other = self.stale_copy()
        for n in (2, 3):
            self.g.items[n]["state"] = "CLOSED"
        pr = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.g.items[pr].update(state="MERGED", mergedAt=self.g.iso())
        self.run_stale(other, SIG_CC, "close", "1", "--reason", "completed")      # live: the merged ship PR is seen
        self.assertEqual(self.g.items[1]["state"], "CLOSED")

    def test_a_pr_that_only_names_the_spec_is_no_ship_pr(self):
        self.plan()
        pr = self.g.open_pr("batch", pr_body(None, 1, SIG_CC), "batch/1-x", "main")
        self.g.items[pr].update(state="MERGED", mergedAt=self.g.iso())
        with self.assertRaisesRegex(ticket.ContractError, "ship PR .* hasn't merged"):
            self.cc("close", "1", "--reason", "completed")

    def test_other_reasons_and_the_implementer_cannot_close_a_spec(self):
        self.ship(tickets=(2,))
        for reason in ("not-planned", "duplicate", "wontfix"):
            with self.assertRaisesRegex(ticket.ContractError, "only as completed"):
                self.cc("close", "1", "--reason", reason, "--note", "x")
        with self.assertRaises(ticket.ContractError):
            self.oc("close", "1", "--reason", "completed")

    def test_the_small_fixes_spec_never_closes(self):
        project = dict(PROJECT, small_fixes_spec=1)
        self.ship(project=project)
        self.assertEqual(self.g.items[1]["state"], "OPEN")
        with self.assertRaisesRegex(ticket.ContractError, "Small fixes spec"):
            self.run_as(SIG_CC, "close", "1", "--reason", "completed", project=project)

    def test_a_ship_pr_into_another_base_does_not_make_the_spec_done(self):
        self.plan()
        pr = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "release")
        self.g.items[pr].update(state="MERGED", mergedAt=self.g.iso())
        with self.assertRaisesRegex(ticket.ContractError, "ship PR .* hasn't merged"):
            self.cc("close", "1", "--reason", "completed")

    def test_a_ticket_listed_in_children_keeps_the_spec_open_though_its_body_says_part_of_none(self):
        self.plan()
        self.g.items[3]["body"] = self.g.items[3]["body"].replace("Part of: #1", "Part of: none")
        self.land(2)
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.approve(ship)
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.cc("merge", str(ship), "--owner-go-ahead", "ship it")
        self.assertEqual(self.g.items[1]["state"], "OPEN")
        self.assertIn("#3 still open", self.last_output)
        self.g.items[1]["state"] = "CLOSED"
        self.g.items[1]["stateReason"] = "COMPLETED"
        self.assertEqual([c for c, _ in self.audit()], ["spec-closed-with-open-tickets"])

    def test_new_refuses_a_parent_the_body_does_not_name(self):
        self.plan()
        for body in (SLICE.replace("#10", "#1").replace("Part of: #1", "Part of: none"),
                     SLICE.replace("#10", "#5")):
            with self.assertRaisesRegex(ticket.ContractError, "make them agree"):
                self.cc("new", "--title", "Loose", "--file", self.file(body), "--parent", "1")

    def test_new_refuses_a_closed_parent_and_names_the_small_fixes_spec(self):
        self.plan()
        body = SLICE.replace("#10", "#1")
        self.cc("new", "--title", "Under an open spec", "--file", self.file(body), "--parent", "1")   # open: accepted
        self.g.items[1].update(state="CLOSED", stateReason="COMPLETED")
        before = len(self.g.items)
        with self.assertRaisesRegex(ticket.ContractError, r"#1 is closed.*pick an open parent") as e:
            self.cc("new", "--title", "Late", "--file", self.file(body), "--parent", "1")
        self.assertNotIn("Small fixes", str(e.exception))
        with self.assertRaisesRegex(ticket.ContractError, "#1 is closed"):                         # the body's Part of alone
            self.cc("new", "--title", "Late", "--file", self.file(body))
        project = dict(self.project, small_fixes_spec=7)
        with self.assertRaisesRegex(ticket.ContractError, r"#1 is closed.*--parent 7"):
            self.run_as(SIG_CC, "new", "--title", "Late", "--file", self.file(body), "--parent", "1", project=project)
        project = dict(self.project, small_fixes_spec=1)
        with self.assertRaisesRegex(ticket.ContractError, r"Small fixes spec, which should never be closed: reopen it") as e:
            self.run_as(SIG_CC, "new", "--title", "Late", "--file", self.file(body), "--parent", "1", project=project)
        self.assertNotIn("--parent 1", str(e.exception))
        self.assertEqual(len(self.g.items), before, "nothing was filed")

    def test_checkpoint_counts_a_report_on_a_spec_closed_since(self):
        project = dict(PROJECT, checkpoint_after_jobs=2)
        self.ship()
        self.cc("note", "1", "--keyword", "Retro", "--file", self.file("retro: no candidates"))   # merge posted Shipped
        self.cc("new", "--title", "Next spec", "--file", self.file(SPEC))
        n = max(k for k, v in self.g.items.items() if v["kind"] == "issue")
        self.housekeep(n)
        self.cc("note", str(n), "--keyword", "Report", "--file", self.file("old report"))
        pr = self.g.open_pr("spec/x", pr_body(None, n, SIG_CC), "spec/x", "main")
        for h in ("aaaaaaa", "bbbbbbb"):
            self.g.raw_comment(pr, ticket.format_comment(ticket.KW_APPROVED, f"Head: {h}", SIG_CC))
        self.run_as(SIG_CC, "next", "--role", "orchestrator", project=project)
        self.assertIn("Checkpoint due", self.last_output)
        self.cc("note", "1", "--keyword", "Report", "--file", self.file("report on the closed spec"))
        self.run_as(SIG_CC, "next", "--role", "orchestrator", project=project)
        self.assertNotIn("Checkpoint due", self.last_output)

    def test_next_still_names_housekeeping_then_retro_after_the_spec_closed(self):
        self.ship()
        self.assertEqual(self.g.items[1]["state"], "CLOSED")
        self.cc("note", "1", "--keyword", "Shipped", "--file", self.file("Shipped to main."))
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith("Housekeeping due"))
        self.housekeep()
        self.assertEqual(self.next_for(SIG_CC, "orchestrator"),
                         "Retro due on spec #1: run bt-retro in a fresh sub-agent, "
                         "then ticket.py note 1 --keyword Retro")
        self.cc("note", "1", "--keyword", "Retro", "--file", self.file("retro: none"))
        self.assertNotIn("Retro due", self.next_for(SIG_CC, "orchestrator"))
        self.assertNotIn("Housekeeping due", self.next_for(SIG_CC, "orchestrator"))

    def test_housekeep_records_its_note_on_the_spec_next_named_after_the_last_spec_closed(self):
        self.ship()
        self.assertEqual(self.g.items[1]["state"], "CLOSED")
        self.cc("note", "1", "--keyword", "Shipped", "--file", self.file("Shipped to main."))
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith("Housekeeping due"))
        self.cc("housekeep")                                   # the command next names, not a hand-written note
        self.assertIn("Housekeeping recorded on spec #1", self.last_output)
        self.assertFalse(self.next_for(SIG_CC, "orchestrator").startswith("Housekeeping due"))

    def test_housekeeping_stays_due_when_the_retro_was_posted_first(self):
        self.ship()
        self.cc("note", "1", "--keyword", "Shipped", "--file", self.file("Shipped to main."))
        self.cc("note", "1", "--keyword", "Retro", "--file", self.file("retro: none"))
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith("Housekeeping due"))
        self.housekeep()
        self.assertNotIn("Housekeeping due", self.next_for(SIG_CC, "orchestrator"))

    def test_a_spec_the_owner_closed_leaves_no_duty(self):
        self.plan()
        self.cc("note", "1", "--keyword", "Shipped", "--file", self.file("Shipped."))
        self.housekeep()
        self.g.items[1]["state"] = "CLOSED"
        self.assertNotIn("Retro due", self.next_for(SIG_CC, "orchestrator"))

    def test_audit_flags_a_spec_closed_with_open_tickets_but_not_one_merge_closed(self):
        self.ship()
        self.assert_clean()
        self.g.items[3]["state"] = "OPEN"
        self.assertEqual([c for c, _ in self.audit()], ["spec-closed-with-open-tickets"])


class AbandonedTickets(Sim):
    """A ticket closed as not planned takes its open PR with it."""

    def test_closing_not_planned_closes_the_tickets_open_pr_and_no_other(self):
        self.plan()
        pr2, pr3 = self.claim_and_pr(2), None
        self.g.items[3]["state"] = "OPEN"
        other = self.g.open_pr("ticket/3-x", pr_body(3, 1), "ticket/3-delete-phase-size-rules", SPEC_BRANCH)
        self.cc("close", "2", "--reason", "not-planned", "--note", "dropped")
        self.assertEqual(self.g.items[pr2]["state"], "CLOSED")
        self.assertIn("Ticket #2 was closed", self.g.items[pr2]["comments"][-1]["body"])
        self.assertEqual(self.g.items[other]["state"], "OPEN")

    def test_a_duplicate_keeps_its_pr_open_and_says_so_but_wontfix_closes_it(self):
        self.plan()
        pr2 = self.claim_and_pr(2)
        self.cc("close", "2", "--reason", "duplicate", "--note", "same as #3")
        self.assertEqual(self.g.items[pr2]["state"], "OPEN")
        self.assertIn(f"left PR #{pr2} open", self.last_output)
        self.cc("new", "--title", "Third", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        t = max(k for k, v in self.g.items.items() if v["kind"] == "issue")
        other = self.g.open_pr(f"ticket/{t}-third", pr_body(t, 1), f"ticket/{t}-third", SPEC_BRANCH)
        self.cc("close", str(t), "--reason", "wontfix", "--note", "no")
        self.assertEqual(self.g.items[other]["state"], "CLOSED")

    def test_a_duplicates_open_pr_is_no_job_but_an_owner_item_and_merge_says_the_ticket_is_closed(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.cc("close", "2", "--reason", "duplicate", "--note", "same as #3")
        self.oc("claim", "3")                                    # held: nothing is left to dispatch
        for approved in (False, True):                            # reviewed or not, nobody but the owner can clear it
            if approved:
                self.approve(pr)
            out, err = self.next_err(SIG_CC, "orchestrator")
            self.assertNotIn(f"PR #{pr}", out, "neither its review nor its merge is offered")
            self.assertRegex(err, rf"PR #{pr} [^;]*its ticket is closed")
        with self.assertRaisesRegex(ticket.ContractError, "#2 is closed"):
            self.cc("merge", str(pr))

    def test_closing_a_ticket_with_no_pr_still_works(self):
        self.plan()
        self.cc("close", "2", "--reason", "duplicate", "--note", "same as #3")
        self.assertEqual(self.g.items[2]["state"], "CLOSED")


class ActionAndCli(Sim):
    def event(self, name: str, payload: dict) -> int:
        path = self.tmp / "event.json"
        path.write_text(json.dumps(payload))
        env = {"GITHUB_EVENT_PATH": str(path), "GITHUB_EVENT_NAME": name, "TICKET_EVENT_RETRIES": "0"}
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            return self.cc("lint-event", "--act")
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def test_raw_issue_is_marked_for_triage(self):
        self.g.items[1] = {"kind": "issue", "number": 1, "title": "It crashes", "body": "Pressing go crashes it.",
                           "state": "OPEN", "labels": set(), "comments": [], "blocked_by": set(),
                           "events": [], "createdAt": self.g.iso()}
        self.g.next = 2
        self.assertEqual(self.event("issues", {"action": "opened", "issue": {"number": 1, "body": "Pressing go crashes it.", "labels": []}}), 0)
        self.assertIn("needs-triage", self.g.items[1]["labels"])
        self.assertEqual(self.g.items[1]["comments"], [], "a raw issue isn't scolded")

    def test_bad_ticket_gets_one_comment(self):
        self.plan()
        body = "Type: slice\nPart of: #1\nBlocked by: none\n"
        payload = {"action": "edited", "issue": {"number": 2, "body": body, "labels": [{"name": "ready-for-agent"}]}}
        self.assertEqual(self.event("issues", payload), 1)
        self.assertEqual(self.event("issues", payload), 1)
        fails = [c for c in self.g.items[2]["comments"] if c["body"].startswith("Contract check failed")]
        self.assertEqual(len(fails), 1, "no duplicate comments")

    def test_closed_without_commit_is_reopened_with_one_status(self):
        self.plan()
        self.g.items[2]["labels"] = {"needs-review"}
        payload = {"action": "closed", "issue": {"number": 2, "body": self.g.items[2]["body"],
                   "labels": [{"name": "needs-review"}], "state_reason": "completed"}}
        self.g.items[2]["state"] = "CLOSED"
        self.assertEqual(self.event("issues", payload), 1)
        self.assertEqual(self.g.items[2]["state"], "OPEN")
        self.assertEqual(self.status(2), ["needs-info"], "old status replaced, not added to")

    def test_pr_event_lint(self):
        self.plan()
        bad = {"number": 9, "body": "no closes", "head": {"ref": "ticket/2-x"}}
        self.g.items[9] = {"kind": "pr", "number": 9, "title": "x", "body": "no closes", "state": "OPEN",
                           "headRefName": "ticket/2-x", "baseRefName": SPEC_BRANCH, "comments": [],
                           "mergeCommit": None, "mergedAt": None}
        self.assertEqual(self.event("pull_request", {"pull_request": bad}), 1)
        good = {"number": 9, "body": pr_body(2, 1), "head": {"ref": "ticket/2-x"}}
        self.assertEqual(self.event("pull_request", {"pull_request": good}), 0)
        setup_pr = {"number": 9, "body": "Installs the contract.\n\n— orchestrator", "head": {"ref": "setup/sync-3.2"}}
        self.assertEqual(self.event("pull_request", {"pull_request": setup_pr}), 0, "setup and sync PRs carry no ticket")
        setup_pr["body"] = "Installs the contract.\n\n— setup"
        self.assertEqual(self.event("pull_request", {"pull_request": setup_pr}), 1, "but they are signed by a role")

    def test_main_cli_status_audit_dry_run(self):
        proj = self.tmp / "proj"
        (proj / "docs/agents").mkdir(parents=True)
        for f in ("labels.json", "project.json"):
            (proj / "docs/agents" / f).write_text((TPL / "docs/agents" / f).read_text())
        self.plan()
        self.oc("claim", "2")
        cwd = os.getcwd()
        os.chdir(proj)
        try:
            factory = lambda root, dry: FakeGitHubRunner(self.g, dry)
            out = StringIO()
            with redirect_stdout(out):
                self.assertEqual(ticket.main(["status"], factory), 0)
                self.assertEqual(ticket.main(["audit", "--timeline"], factory), 0)
                before = len(self.g.items[3]["comments"])
                self.assertEqual(ticket.main(["--as", SIG_OC, "--dry-run", "claim", "3"], factory), 2)  # blocked
                self.assertEqual(ticket.main(["--as", SIG_CC, "--dry-run", "check", "3"], factory), 0)
            self.assertIn("in-progress (1)", out.getvalue())
            self.assertIn("0 violation(s)", out.getvalue())
            self.assertEqual(len(self.g.items[3]["comments"]), before, "dry run wrote nothing")
        finally:
            os.chdir(cwd)


class RealRunFindings(Sim):
    """Bugs found by the first real-GitHub run (contract 3.1)."""
    I1 = "implementer#1 · Claude Code · Sonnet 5.5"
    I2 = "implementer#2 · Claude Code · Sonnet 5.5"

    def ready_pr(self, n: int = 2) -> int:
        pr = self.claim_and_pr(n)
        self.approve(pr)
        return pr

    # P1 ----------------------------------------------------------------
    def test_P1_merge_leaves_local_branches_and_deletes_the_remote_head(self):
        self.plan()
        pr = self.ready_pr()
        branch = self.branch_of(2)
        self.g.local_branches.add(branch)                    # the ticket's worktree has it checked out
        self.cc("merge", str(pr))                            # the fake refuses --delete-branch
        self.assertEqual(self.g.deleted_remote, [branch])
        self.assertIn(branch, self.g.local_branches)
        self.assertEqual(self.status(2), ["landed-on-integration"])

    def test_P1_remote_delete_failure_is_a_note_not_an_error(self):
        self.plan()
        pr = self.ready_pr()
        self.g.delete_fails = True
        self.cc("merge", str(pr))
        self.assertIn("note: couldn't delete the remote branch", self.last_output)
        self.assertEqual(self.status(2), ["landed-on-integration"])

    def test_a_ticket_blocked_by_an_open_spec_is_not_offered_until_the_spec_closes(self):
        self.plan()
        for n in (2, 3):
            self.g.items[n]["state"] = "CLOSED"
        self.cc("new", "--title", "Cleanup", "--file", self.file(SLICE.replace("#10", "#1").replace("Blocked by: none", "Blocked by: #1")),
                "--parent", "1", "--blocked-by", "1")
        self.cc("check", "4", "--promote")
        self.assertNotIn("Build #4", self.next_for(SIG_OC, "implementer"))
        self.g.items[1]["state"] = "CLOSED"
        self.assertIn("Build #4", self.next_for(SIG_OC, "implementer"))

    def test_a_landed_blocker_no_longer_blocks_its_own_spec_even_for_an_edge_added_after_landing(self):
        self.plan()
        self.g.items[3]["blocked_by"].clear()
        self.batch_start("2,3")
        self.oc("merge", str(self.ready_pr()), "--batch")
        self.g.items[3]["blocked_by"].add(2)                 # an edge GitHub gained after #2 landed
        self.oc("batch", "next", "1")
        self.assertIn("#3", self.last_output)
        self.oc("claim", "3")
        self.assertEqual(self.status(3), ["in-progress"])

    def test_a_landed_blocker_still_blocks_a_ticket_of_another_spec(self):
        self.plan()
        self.cc("new", "--title", "Other spec", "--file", self.file(SPEC))                     # #4
        self.approve_spec(4)
        self.cc("new", "--title", "Other slice", "--file", self.file(SLICE.replace("#10", "#4")), "--parent", "4")   # #5
        self.cc("check", "5", "--promote")
        self.g.items[5]["blocked_by"].add(2)
        self.cc("merge", str(self.ready_pr()))
        with self.assertRaisesRegex(ticket.ContractError, "open blocker"):
            self.oc("claim", "5")

    def half_land(self, pr: int):
        """GitHub merged the PR; ticket.py stopped before the bookkeeping."""
        FakeGitHubRunner(self.g).run(["gh", "pr", "merge", str(pr), "--merge"], write=True)

    def test_P1_merge_finishes_bookkeeping_for_an_already_merged_pr(self):
        self.plan()
        pr = self.ready_pr()
        self.g.checks[pr] = [{"name": "ci", "bucket": "fail"}]   # CI needs an open PR, so it isn't asked again
        self.half_land(pr)
        sha = self.g.items[pr]["mergeCommit"]["oid"]
        with self.assertRaisesRegex(ticket.ContractError, "Only the orchestrator"):
            self.oc("merge", str(pr))
        self.cc("merge", str(pr))
        self.assertIn(f"finishing bookkeeping for already-merged PR #{pr}", self.last_output)
        self.assertEqual(self.status(2), ["landed-on-integration"])
        landed = ticket.keyword_comments(self.g.items[2]["comments"], ticket.KW_LANDED)
        self.assertIn(f"as {sha}", landed[-1]["body"])
        with self.assertRaisesRegex(ticket.ContractError, "already merged and its tickets are recorded"):
            self.cc("merge", str(pr))

    def test_a_transient_read_error_makes_the_resume_refuse_and_never_drops_the_ticket(self):
        self.plan()
        pr = self.ready_pr()
        self.half_land(pr)
        real, failed = FakeGitHubRunner.run, []

        def flaky(runner, args, *a, **k):
            if list(args[:4]) == ["gh", "issue", "view", "2"] and not failed:
                failed.append(1)
                raise ticket.ContractError("gh: HTTP 502 Bad Gateway")
            return real(runner, args, *a, **k)
        FakeGitHubRunner.run = flaky
        try:
            with self.assertRaises(ticket.ContractError) as refused:
                self.cc("merge", str(pr))
        finally:
            FakeGitHubRunner.run = real
        self.assertIn("502", str(refused.exception), "the failure is what is reported, not 'nothing to do'")
        self.assertEqual(self.status(2), ["needs-review"])
        self.cc("merge", str(pr))
        self.assertEqual(self.status(2), ["landed-on-integration"])

    def test_resume_after_the_label_moved_but_the_note_is_missing(self):
        """transition moves the label, then posts Landed; a death between left every rerun refusing."""
        self.plan()
        pr = self.ready_pr()
        self.half_land(pr)
        self.g.items[2]["labels"].discard("needs-review")
        self.g.raw_label(2, "landed-on-integration")         # the state ticket.py itself left behind
        self.cc("merge", str(pr))
        landed = ticket.keyword_comments(self.g.items[2]["comments"], ticket.KW_LANDED)
        self.assertEqual(len(landed), 1)
        self.assertEqual(self.status(2), ["landed-on-integration"])
        with self.assertRaisesRegex(ticket.ContractError, "already merged and its tickets are recorded"):
            self.cc("merge", str(pr))                        # no second Landed note
        self.assertEqual(len(ticket.keyword_comments(self.g.items[2]["comments"], ticket.KW_LANDED)), 1)

    def test_resume_into_main_after_github_closed_the_ticket_and_it_lost_its_status(self):
        self.cc("new", "--title", "Cut chapters", "--file", self.file(SLICE.replace("#10", "#1").replace("Part of: #1", "Part of: none")))
        self.cc("check", "1", "--promote")
        pr = self.ready_pr(1)
        self.half_land(pr)                                   # GitHub merged into main and closed #1
        self.assertEqual(self.g.items[1]["state"], "CLOSED")
        self.g.items[1]["labels"].discard("needs-review")
        self.cc("merge", str(pr), "--owner-go-ahead", "ship it")
        self.assertEqual(len(ticket.keyword_comments(self.g.items[1]["comments"], "Completed")), 1)

    def test_resume_still_refuses_a_ticket_in_any_other_state(self):
        self.plan()
        pr = self.ready_pr()
        self.half_land(pr)
        self.g.items[2]["labels"].discard("needs-review")
        self.g.raw_label(2, "in-progress")
        with self.assertRaisesRegex(ticket.ContractError, "not needs-review"):
            self.cc("merge", str(pr))

    def test_a_raw_merge_is_not_laundered_by_the_resume_path(self):
        """A PR merged outside ticket.py still needs the gates that don't need an open PR."""
        self.plan()
        pr = self.claim_and_pr(2)                            # never approved
        self.half_land(pr)
        with self.assertRaisesRegex(ticket.ContractError, "No valid Approved"):
            self.cc("merge", str(pr))
        self.assertEqual(self.status(2), ["needs-review"])

    def test_the_resume_path_pins_the_approval_to_the_head(self):
        self.plan()
        pr = self.ready_pr()
        self.g.commit(self.g.items[pr]["headRefName"])       # pushed after the approval
        self.half_land(pr)
        with self.assertRaisesRegex(ticket.ContractError, "No valid Approved"):
            self.cc("merge", str(pr))

    def test_the_resume_path_needs_a_passing_receipt_for_the_head(self):
        self.plan()
        pr = self.ready_pr()
        (self.tmp / "workspace/demo/.git/baton/receipts" / f"{self.head_of(pr)}.json").unlink()
        self.half_land(pr)
        with self.assertRaisesRegex(ticket.ContractError, "no passing verify receipt"):
            self.cc("merge", str(pr))
        self.assertEqual(self.status(2), ["needs-review"])

    def test_the_resume_path_keeps_the_owner_gate(self):
        self.project = dict(PROJECT, owner_review_paths=["src/**"])
        pr = self.gated_pr()
        self.half_land(pr)
        with self.assertRaisesRegex(ticket.ContractError, "owner-review files"):
            self.go(pr)
        self.g.raw_comment(pr, "Approved")
        self.go(pr)
        self.assertEqual(self.g.items[pr]["state"], "MERGED")

    def test_P1_a_pr_closed_without_merging_is_still_refused(self):
        self.plan()
        pr = self.ready_pr()
        self.g.items[pr]["state"] = "CLOSED"
        with self.assertRaisesRegex(ticket.ContractError, "closed without merging"):
            self.cc("merge", str(pr))

    def test_P1_batch_merge_recovers_for_the_batch_implementer(self):
        self.plan()
        self.batch_start("2")
        pr = self.claim_and_pr(2)
        self.half_land(pr)
        self.oc("merge", str(pr), "--batch")
        self.assertEqual(self.status(2), ["landed-on-integration"])

    def test_P1_head_modified_says_to_reverify_and_retry(self):
        self.plan()
        pr = self.ready_pr()
        real = FakeGitHubRunner._pr
        def push_during_merge(runner, verb, rest, input):
            if verb == "merge":
                self.g.commit(self.g.items[pr]["headRefName"])
            return real(runner, verb, rest, input)
        FakeGitHubRunner._pr = push_during_merge
        try:
            with self.assertRaisesRegex(ticket.ContractError, "(?s)Re-verify.*retry"):
                self.cc("merge", str(pr))
        finally:
            FakeGitHubRunner._pr = real

    # P2 ----------------------------------------------------------------
    def test_P2_double_claim_first_wins_and_the_loser_retracts(self):
        self.plan()
        stale = self.g.issue_view(2)                         # what the second claimant read before the first claimed
        self.run_as(self.I1, "claim", "2")
        real, seen = ticket.Ctx.issue, []
        def stale_first(ctx, n):
            if not seen:
                seen.append(n)
                return stale
            return real(ctx, n)
        ticket.Ctx.issue = stale_first
        try:
            with self.assertRaisesRegex(ticket.ContractError,
                                        r"#2 was claimed first by implementer#1; run `ticket.py next` for another job"):
                self.run_as(self.I2, "claim", "2")
        finally:
            ticket.Ctx.issue = real
        comments = self.g.items[2]["comments"]
        self.assertEqual(len(ticket.keyword_comments(comments, ticket.KW_CLAIMED)), 2)
        self.assertEqual(len(ticket.keyword_comments(comments, ticket.KW_RETRACTED)), 1)
        holder = ticket.active_claim(comments)
        self.assertEqual(ticket.identity_of(ticket.parse_signature(holder["body"])), "implementer#1")
        self.assertIn("Resume #2", self.next_for(self.I1, "implementer"))
        self.assertNotIn("Resume", self.next_for(self.I2, "implementer"))
        self.assert_clean()

    def test_P2_double_claim_by_the_same_identity_still_has_one_winner(self):
        self.plan()
        stale = self.g.issue_view(2)                         # what the second harness read before the first claimed
        self.run_as(self.I1, "claim", "2")
        real, seen = ticket.Ctx.issue, []
        def stale_first(ctx, n):
            if not seen:
                seen.append(n)
                return stale
            return real(ctx, n)
        ticket.Ctx.issue = stale_first
        try:
            with self.assertRaisesRegex(ticket.ContractError, "was claimed first by implementer#1"):
                self.run_as(self.I1, "claim", "2")           # a second harness signing the same identity
        finally:
            ticket.Ctx.issue = real
        comments = self.g.items[2]["comments"]
        claims = ticket.keyword_comments(comments, ticket.KW_CLAIMED)
        self.assertEqual(len(claims), 2)
        self.assertEqual(ticket.live_claims(comments), claims[:1], "the loser's claim is retracted, the winner's stands")
        self.assertEqual(ticket.active_claim(comments), claims[0])

    def test_a_stale_claim_of_my_own_does_not_make_me_lose_to_myself(self):
        self.plan()
        self.run_as(self.I1, "claim", "2")
        self.g.tick()
        self.g.items[2]["labels"] -= {"in-progress"}
        self.g.items[2]["labels"] |= {"ready-for-agent"}  # relabelled on GitHub, no Status comment
        self.g.items[2]["comments"][:] = [c for c in self.g.items[2]["comments"]
                                          if not c["body"].startswith("Status")]
        self.run_as(self.I1, "claim", "2")
        comments = self.g.items[2]["comments"]
        self.assertEqual(ticket.keyword_comments(comments, ticket.KW_RETRACTED), [])

    def test_two_unretracted_claims_let_the_first_claimant_hand_off(self):
        self.plan()
        self.run_as(self.I1, "claim", "2")
        self.g.tick()
        self.g.items[2]["comments"].append(
            {"body": ticket.format_comment(ticket.KW_CLAIMED, "Branch: ticket/2-rival", self.I2),
             "createdAt": self.g.iso()})
        comments = self.g.items[2]["comments"]
        self.assertEqual(ticket.keyword_comments(comments, ticket.KW_RETRACTED), [])
        holder = ticket.active_claim(comments)
        self.assertEqual(ticket.identity_of(ticket.parse_signature(holder["body"])), "implementer#1")
        self.run_as(self.I1, "handoff", "2", "--file", self.file(handoff("stuck")))
        self.assertEqual(self.status(2), ["needs-info"])
        with self.assertRaisesRegex(ticket.ContractError, "no active claim"):
            self.run_as(self.I2, "handoff", "2", "--file", self.file(handoff("stuck")))

    def test_P2_the_earlier_claim_proceeds_when_a_later_one_lands_before_its_re_read(self):
        self.plan()
        real = FakeGitHubRunner._issue
        def rival_posts(runner, verb, rest, input):
            out = real(runner, verb, rest, input)
            if verb == "comment" and (input or "").startswith("Claimed") and self.I1 in input:
                self.g.tick()
                self.g.items[2]["comments"].append(
                    {"body": ticket.format_comment("Claimed", "Branch: x", self.I2), "createdAt": self.g.iso()})
            return out
        FakeGitHubRunner._issue = rival_posts
        try:
            self.run_as(self.I1, "claim", "2")               # no refusal: its claim is first
        finally:
            FakeGitHubRunner._issue = real
        self.assertIn("Branch:", self.last_output)

    # P3 ----------------------------------------------------------------
    def touching(self, title, touches):
        body = SLICE.replace("#10", "#1").replace("## Verify", f"## Touches\n{touches}\n\n## Verify")
        self.cc("new", "--title", title, "--file", self.file(body), "--parent", "1")

    def test_P3_block_updates_the_body_so_the_touches_check_passes(self):
        self.cc("new", "--title", "Chapters from units", "--file", self.file(SPEC))
        self.approve_spec()
        self.cc("integration", "--spec", "1")
        self.touching("One", "planner")
        self.touching("Two", "planner")
        for n in (2, 3):
            self.cc("check", str(n), "--promote")
        with self.assertRaisesRegex(ticket.ContractError, "blocking edge"):
            self.batch_start("2,3")
        self.cc("block", "3", "--by", "2")
        self.assertIn("Blocked by: #2\n", self.g.items[3]["body"])
        self.batch_start("2,3")
        self.cc("block", "3", "--by", "2")                   # again: body unchanged
        self.assertEqual(self.g.items[3]["body"].count("#2"), 1)

    def test_block_repairs_the_body_when_github_already_has_the_link(self):
        self.plan()
        self.g.items[3]["body"] = self.g.items[3]["body"].replace("Blocked by: #2", "Blocked by: none")
        self.assertIn(2, self.g.items[3]["blocked_by"])      # the edge is there, the body line isn't
        self.cc("block", "3", "--by", "2")
        self.assertIn("Blocked by: #2\n", self.g.items[3]["body"])

    def test_a_fix_filed_from_an_open_batch_pr_joins_its_batch_and_builds_on_it(self):
        self.plan()
        pr = self.g.open_pr("Batch for #1", "Part of #1", "batch/1", SPEC_BRANCH)
        self.cc("new", "--title", "Fix from review", "--file", self.file(SLICE.replace("#10", "#1")),
                "--parent", "1", "--from", str(pr))
        fix = max(self.g.items)
        self.cc("check", str(fix), "--promote")                # no waiting on the PR whose reviewers asked for it
        self.assertEqual(self.status(fix), ["ready-for-agent"])
        self.assertEqual(ticket.active_batch(self.g.items[fix]["comments"]), "batch/1", "it is cut from the batch branch")
        self.oc("claim", str(fix))
        self.assertIn("Base: batch/1", self.last_output)

    def test_a_fix_filed_from_an_open_pr_is_not_promotable_until_that_pr_merges(self):
        self.plan()
        pr = self.g.open_pr("Ticket 2", "Closes #2", "ticket/2-x", SPEC_BRANCH)
        self.cc("new", "--title", "Fix from review", "--file", self.file(SLICE.replace("#10", "#1")),
                "--parent", "1", "--from", str(pr))
        fix = max(self.g.items)
        with self.assertRaisesRegex(ticket.ContractError, f"#{pr}"):
            self.cc("check", str(fix), "--promote")
        self.cc("housekeep")                                 # which promotes whatever is promotable
        self.assertEqual(self.status(fix), [])
        self.g.tick()
        self.g.items[pr].update(state="MERGED", mergedAt=self.g.iso())
        self.assertIn(f"Promote #{fix}", self.next_for(SIG_CC, "orchestrator"))
        self.cc("check", str(fix), "--promote")
        self.assertEqual(self.status(fix), ["ready-for-agent"])

    def test_a_fix_ticket_filed_from_a_pr_that_needs_it_is_promotable_at_once(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.checks[pr] = [{"name": "e2e", "bucket": "fail"}]       # the PR's merge is refused until the fix lands
        self.cc("new", "--title", "Fix the console error", "--file", self.file(BugFixProof.FIX), "--parent", "1", "--from", str(pr))
        fix = max(self.g.items)
        self.assertIn(f"Promote #{fix}:", self.next_for(SIG_CC, "orchestrator"))
        self.cc("check", str(fix), "--promote")
        self.assertEqual(self.status(fix), ["ready-for-agent"])

    def test_a_fix_filed_from_an_open_ship_pr_is_promotable_at_once(self):
        self.plan()
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.cc("new", "--title", "Fix from final review", "--file", self.file(SLICE.replace("#10", "#1")),
                "--parent", "1", "--from", str(ship))
        fix = max(self.g.items)
        self.cc("housekeep")                                 # the ship PR's head is the branch the fix builds on
        self.assertEqual(self.status(fix), ["ready-for-agent"])
        self.cc("new", "--title", "Second fix", "--file", self.file(SLICE.replace("#10", "#1")),
                "--parent", "1", "--from", str(ship))
        again = max(self.g.items)
        self.cc("check", str(again), "--promote")            # no waiting for the ship that reviewers asked it to fix
        self.assertEqual(self.status(again), ["ready-for-agent"])

    def test_P3_block_keeps_existing_entries_and_ignores_comments_and_sections(self):
        body = "<!-- Blocked by: none -->\nType: slice\nBlocked by: #4\n\n## What\nBlocked by: none\n"
        self.assertEqual(ticket.add_blocker_line(body, 7),
                         "<!-- Blocked by: none -->\nType: slice\nBlocked by: #4, #7\n\n## What\nBlocked by: none\n")
        self.assertEqual(ticket.add_blocker_line("Blocked by: none\n", 7), "Blocked by: #7\n")
        self.assertEqual(ticket.add_blocker_line("Type: slice\n", 7), "Type: slice\n")

    def test_P3_check_flags_body_and_native_edges_that_disagree(self):
        self.plan()
        self.cc("check", "3")
        self.assertIn("OK", self.last_output)
        self.g.items[2]["blocked_by"].add(3)                 # an edge the body never names
        self.assertEqual(self.cc("check", "2"), 1)
        self.assertIn("GitHub says blocked by #3", self.last_output)
        self.g.items[2]["blocked_by"].clear()
        self.g.items[3]["blocked_by"].clear()                # the body names open #2 but there's no edge
        self.assertEqual(self.cc("check", "3"), 1)
        self.assertIn("no blocking edge", self.last_output)
        self.g.items[2]["labels"].add("landed-on-integration")   # a landed blocker lost its edge on purpose
        self.assertEqual(self.cc("check", "3"), 0)

    def test_P3_status_shows_what_blocks_a_ticket(self):
        self.plan()
        self.cc("status")
        self.assertIn("#3 Delete phase-size rules (blocked by #2)", self.last_output)
        self.assertNotIn("#2 Cut chapters (blocked", self.last_output)
        self.cc("merge", str(self.ready_pr()))
        self.cc("status")
        self.assertNotIn("blocked by", self.last_output)

    # P4 ----------------------------------------------------------------
    def test_P4_next_offers_a_batch_merge_only_for_the_callers_own_ticket(self):
        self.plan()
        self.cc("new", "--title", "Trim titles", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.cc("check", "4", "--promote")
        self.batch_start("2,4")
        target = self.last_output.strip()
        prs = {}
        for sig, n in ((self.I1, 2), (self.I2, 4)):
            self.run_as(sig, "claim", str(n))
            branch = self.branch_of(n)
            self.g.commit(branch, target)
            prs[n] = self.g.open_pr(f"{branch}: change", pr_body(n, 1, sig), branch, target)
            self.run_as(sig, "handoff", str(n), "--file", self.file(self.done(prs[n])))
        self.assertIn(f"Merge PR #{prs[2]} ", self.next_for(self.I1, "implementer"))
        self.assertIn(f"Merge PR #{prs[4]} ", self.next_for(self.I2, "implementer"))
        self.assertNotIn("Merge PR", self.next_for(SIG_OC, "implementer"), "an untagged implementer holds neither")

    # P6 ----------------------------------------------------------------
    def test_P6_audit_exempts_the_owner_merged_setup_pr(self):
        for head, expect_clean in (("setup/baton", True), ("feature/x", False)):
            g = self.g = FakeGitHub()
            n = g.open_pr("Set up baton", "Installs the files.", head, "main")
            g.items[n].update(state="MERGED", mergedAt=g.iso())
            self.assertEqual(self.audit() == [], expect_clean, head)


class RemovingABlockingEdge(Sim):
    I1 = "implementer#1 · Claude Code · Sonnet 5.5"

    def share_a_touch(self):
        for n in (2, 3):
            self.g.items[n]["body"] = self.g.items[n]["body"].replace("## Verify", "## Touches\nplanner\n\n## Verify")

    def test_removing_an_edge_that_gates_nothing_frees_the_ticket_in_both_places(self):
        self.plan()
        with self.assertRaises(ticket.ContractError):
            self.oc("claim", "3")                            # held back by #2 until the edge goes
        self.cc("block", "3", "--by", "2", "--remove")
        self.assertEqual(self.g.items[3]["blocked_by"], set())
        self.assertIn("Blocked by: none\n", self.g.items[3]["body"])
        self.assertEqual(self.cc("check", "3"), 0)           # no mismatch between the edge and the body
        self.oc("claim", "3")
        self.assertEqual(self.status(3), ["in-progress"])

    def test_removing_an_edge_between_tickets_sharing_a_touch_is_refused_and_changes_nothing(self):
        self.plan()
        self.share_a_touch()
        before = (set(self.g.items[3]["blocked_by"]), self.g.items[3]["body"], len(self.g.items[3]["comments"]))
        with self.assertRaises(ticket.ContractError) as e:
            self.cc("block", "3", "--by", "2", "--remove")
        self.assertIn("planner", str(e.exception))
        self.assertEqual((set(self.g.items[3]["blocked_by"]), self.g.items[3]["body"], len(self.g.items[3]["comments"])), before)

    def test_a_clash_already_there_does_not_stop_removing_an_unrelated_edge(self):
        self.plan()
        self.cc("new", "--title", "Third", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1", "--blocked-by", "2")
        self.g.items[2]["body"] = self.g.items[2]["body"].replace("## Verify", "## Touches\nplanner\n\n## Verify")
        self.g.items[3]["body"] = self.g.items[3]["body"].replace("## Verify", "## Touches\nplanner\n\n## Verify")
        self.g.items[3]["body"] = self.g.items[3]["body"].replace("Blocked by: #2", "Blocked by: none")
        self.g.items[3]["blocked_by"].clear()                # #2 and #3 now clash, before anything is removed
        self.cc("block", "4", "--by", "2", "--remove")       # #4 shares nothing; #2 and #3 stay gated as they were
        self.assertEqual(self.g.items[4]["blocked_by"], set())

    def test_an_implementer_cannot_remove_an_edge(self):
        self.plan()
        with self.assertRaises(ticket.ContractError):
            self.run_as(self.I1, "block", "3", "--by", "2", "--remove")
        self.assertEqual(self.g.items[3]["blocked_by"], {2})
        self.assertIn("Blocked by: #2\n", self.g.items[3]["body"])

    def test_removing_the_same_edge_twice_changes_nothing_the_second_time(self):
        self.plan()
        self.cc("block", "3", "--by", "2", "--remove")
        after = (self.g.items[3]["body"], len(self.g.items[3]["comments"]), set(self.g.items[3]["blocked_by"]))
        self.cc("block", "3", "--by", "2", "--remove")
        self.assertEqual((self.g.items[3]["body"], len(self.g.items[3]["comments"]), set(self.g.items[3]["blocked_by"])), after)

    def test_only_the_named_blocker_leaves_the_body_line(self):
        body = "Type: slice\nBlocked by: #4, #7, #9\n\n## What\nBlocked by: #7\n"
        self.assertEqual(ticket.add_blocker_line(body, 7, True), "Type: slice\nBlocked by: #4, #9\n\n## What\nBlocked by: #7\n")
        self.assertEqual(ticket.add_blocker_line("Blocked by: #7\n", 7, True), "Blocked by: none\n")
        self.assertEqual(ticket.add_blocker_line("Blocked by: #4\n", 7, True), "Blocked by: #4\n")
        self.assertEqual(ticket.add_blocker_line("Blocked by: #4, #7 (its API)\n", 7, True), "Blocked by: #4\n")

    def test_a_pr_is_replaced_only_by_the_latest_done_handoff_since_it_opened(self):
        done = lambda pr, t: {"body": f"Handoff\n\n**Status:** done\n**Did:** PR #{pr}\n\n— implementer", "createdAt": t}
        issue = {"comments": [done(4, "2026-01-03"), done(3, "2026-01-04")]}      # #4 handed off, then #3 again
        self.assertTrue(ticket.own_pr(issue, {"number": 3, "createdAt": "2026-01-01"}))
        self.assertFalse(ticket.own_pr(issue, {"number": 4, "createdAt": "2026-01-02"}))
        self.assertTrue(ticket.own_pr(issue, {"number": 5, "createdAt": "2026-01-05"}))   # opened after both


class TestRunFindings(Sim):
    """Findings from the sandbox and blind runs (contract 3.2)."""

    def quick(self, who, *extra):
        self.run_as(who, "quick", "--title", "Fix typo", "--what", "The README says 'teh'.",
                    "--verify", "grep -c teh README.md", *extra)

    def test_new_says_how_to_make_the_ticket_ready_except_specs_and_maps(self):
        self.cc("new", "--title", "Chapters", "--file", self.file(SPEC))
        self.assertNotIn("check 1 --promote", self.last_output)
        self.cc("new", "--title", "Cut chapters", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.assertIn("Next: `ticket.py check 2 --promote` to make it ready", self.last_output)
        self.cc("new", "--title", "Map", "--file", self.file("A map."), "--label", "wayfinder:map")
        self.assertNotIn("--promote", self.last_output)

    def test_new_files_a_ticket_with_the_baton_label_and_refuses_other_labels(self):
        loose = SLICE.replace("Part of: #10", "Part of: none")
        with self.assertRaises(ticket.ContractError):
            self.cc("new", "--title", "Odd", "--file", self.file(loose), "--label", "bug")
        self.assertEqual(self.g.next, 1)
        self.cc("new", "--title", "A Baton fault", "--file", self.file(loose), "--label", "baton")
        self.assertIn("baton", self.g.items[1]["labels"])

    def test_quick_takes_acceptance_out_of_scope_and_touches(self):
        self.quick(SIG_CC, "--acceptance", "`grep -c teh README.md` prints 0",
                   "--acceptance", "a test covers the typo", "--out-of-scope", "Other docs",
                   "--touches", "README.md", "--touches", "docs/a.md, docs/b.md")
        body = self.g.items[1]["body"]
        self.assertEqual(ticket.lint_ticket(body), [])
        self.assertIn("- [ ] `grep -c teh README.md` passes\n- [ ] `grep -c teh README.md` prints 0\n"
                      "- [ ] a test covers the typo", body)
        self.assertIn("- Other docs", body)
        self.assertEqual(ticket.touches_of(body), {"readme.md", "docs/a.md", "docs/b.md"})
        with self.assertRaises(ticket.ContractError):
            self.quick(SIG_CC, "--acceptance", "it looks right")      # names no proof
        self.assertEqual(len(self.g.items), 1)

    def test_commands_confirm_success_in_one_line(self):
        self.plan()
        self.oc("claim", "2")
        self.oc("set", "2", "needs-info", "--note", "Which seam?")
        self.assertEqual(self.last_output.strip(), "#2 → needs-info")
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.assertRegex(self.last_output.strip(), r"^Posted Cleanup note on #1: https://github\.com/\S+#issuecomment-\d+$")
        self.cc("set", "2", "ready-for-agent", "--note", "Answered", "--owner", "use the seam")
        pr = self.claim_and_pr(2)
        self.rv("review", str(pr), "start")
        self.assertIn(f"Started review of PR #{pr}", self.last_output)
        self.rv("review", str(pr), "changes", "--file", self.file("- Breaks ADR 0009 (spec line 4)."))
        self.assertIn(f"Requested changes on PR #{pr} (round 1)", self.last_output)
        self.oc("claim", "2")
        self.oc("handoff", "2", "--file", self.file(self.done(pr)))
        self.rv("review", str(pr), "start")
        self.rv("review", str(pr), "approved", "--head", self.head_of(pr), "--file", self.file("Ran it.\nRevert check: new tests red on the base source."))
        self.assertIn(f"Approved PR #{pr} at ", self.last_output)

    def test_merge_note_labels_the_probes_line_as_copied(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.cc("merge", str(pr))
        self.assertIn("Probes (from PR body): pytest tests/ green 41/41", self.last_output)
        landed = [c["body"] for c in self.g.items[2]["comments"] if c["body"].startswith("Landed")][-1]
        self.assertIn("Probes (from PR body):", landed)


class SmallFixesAndEvidence(Sim):
    """Contract 4.0: the standing Small fixes spec, and evidence in the PR."""

    def test_small_fixes_creates_the_spec_and_branch_and_records_the_number(self):
        root = self.tmp / "workspace" / "demo"
        (root / "docs/agents").mkdir(parents=True)
        pj = root / "docs/agents/project.json"
        pj.write_text(json.dumps(dict(PROJECT, small_fixes_spec=None)))
        with self.assertRaises(ticket.ContractError):
            self.oc("small-fixes")
        self.cc("small-fixes")
        spec = self.g.items[1]
        self.assertEqual(spec["labels"], {"spec"})
        self.assertEqual(ticket.lint_ticket(spec["body"]), [])
        self.assertIn("spec/1-small-fixes", self.g.branches)
        self.assertEqual(json.loads(pj.read_text())["small_fixes_spec"], 1)
        # quick then lands on that branch, and a second run changes nothing
        self.run_as(SIG_CC, "quick", "--title", "Fix typo", "--what", "teh", "--verify", "grep -c teh README.md",
                    project=dict(PROJECT, small_fixes_spec=1))
        self.assertIn("Part of: #1", self.g.items[2]["body"])
        self.assertEqual(self.g.items[2]["labels"] - {"fix"}, {"ready-for-agent"})
        self.run_as(SIG_CC, "small-fixes", project=dict(PROJECT, small_fixes_spec=1))
        self.assertIn("nothing to do", self.last_output)
        self.assertEqual(len([i for i in self.g.items.values() if i["title"] == "Small fixes"]), 1)

    def test_small_fixes_recreates_a_recorded_specs_missing_branch_and_files_no_second_spec(self):
        root = self.tmp / "workspace" / "demo"
        (root / "docs/agents").mkdir(parents=True)
        (root / "docs/agents/project.json").write_text(json.dumps(dict(PROJECT, small_fixes_spec=None)))
        self.cc("small-fixes")
        del self.g.branches["spec/1-small-fixes"], self.g.heads["spec/1-small-fixes"]
        self.run_as(SIG_CC, "small-fixes", project=dict(PROJECT, small_fixes_spec=1))
        self.assertIn("Recreated spec/1-small-fixes", self.last_output)
        self.assertIn("spec/1-small-fixes", self.g.branches)
        self.assertEqual(len([i for i in self.g.items.values() if i["title"] == "Small fixes"]), 1)

    def ship(self, project):
        self.plan()
        for n in (2, 3):                                           # no open children hold the branch
            self.g.items[n]["state"] = "CLOSED"
        self.g.commit(SPEC_BRANCH)                                 # a full-length head sha
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.approve(ship)
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.run_as(SIG_CC, "merge", str(ship), "--owner-go-ahead", "ship it", project=project)

    def test_shipping_the_standing_spec_keeps_its_branch(self):
        self.ship(dict(PROJECT, small_fixes_spec=1))
        self.assertNotIn(SPEC_BRANCH, self.g.deleted_remote)

    def test_shipping_another_spec_deletes_its_branch(self):
        self.ship(dict(PROJECT, small_fixes_spec=None))
        self.assertIn(SPEC_BRANCH, self.g.deleted_remote)

    def test_each_ship_of_the_standing_spec_is_closed_out_again(self):
        self.ship(dict(PROJECT, small_fixes_spec=1))
        self.project = dict(PROJECT, small_fixes_spec=1)
        self.housekeep()                                           # the first ship's duty, so the close-out is the next job
        self.g.commit(SPEC_BRANCH)
        second = self.g.open_pr("spec/1: more fixes", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.approve(second)
        self.assertTrue(self.next_for(SIG_CC, "orchestrator").startswith("Close out the final review of spec #1"))
        with self.assertRaisesRegex(ticket.ContractError, "Cleanup"):
            self.cc("merge", str(second), "--owner-go-ahead", "ship it")
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.assertFalse(self.next_for(SIG_CC, "orchestrator").startswith("Close out"))


class MergeSafety(Sim):
    """A merge must not trust a stale fetch, a stale approval, or a deleted branch."""

    def test_a_failed_fetch_refuses_the_merge(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.fetch_fails = True
        with self.assertRaisesRegex(ticket.ContractError,
                                    "fetching 'spec/1-chapters-from-units' and '.+' from origin failed:"
                                    ".+Fix git credentials and rerun"):
            self.cc("merge", str(pr))
        self.assertEqual(self.g.items[pr]["state"], "OPEN")
        self.assertEqual(self.status(2), ["needs-review"])

    def test_approved_names_the_commit_the_reviewer_read(self):
        self.plan()
        pr = self.claim_and_pr(2)
        head = self.head_of(pr)
        self.rv("review", str(pr), "start")
        for given in (None, head[:6]):
            args = ["review", str(pr), "approved", "--file", self.file("Ran it.\nRevert check: new tests red on the base source.")]
            if given:
                args += ["--head", given]
            with self.subTest(given=given):
                with self.assertRaisesRegex(ticket.ContractError, "needs --head"):
                    self.rv(*args)
        with self.assertRaisesRegex(ticket.ContractError,
                                    f"PR #{pr} head moved to {head[:7]} since {'0' * 7}; review the new commit"):
            self.rv("review", str(pr), "approved", "--head", "0" * 7, "--file", self.file("Ran it.\nRevert check: new tests red on the base source."))
        self.rv("review", str(pr), "approved", "--head", head[:7], "--file", self.file("Ran it.\nRevert check: new tests red on the base source."))
        approved = ticket.keyword_comments(self.g.items[pr]["comments"], "Approved")[-1]
        self.assertIn(f"Head: {head}", approved["body"])
        self.assert_clean()

    def test_main_merge_closes_its_closes_tickets_without_auto_close(self):
        self.run_as(SIG_CC, "new", "--title", "Fix it", "--file", self.file(SLICE.replace("#10", "none")))
        self.cc("check", "1", "--promote")
        self.oc("claim", "1")
        branch = self.branch_of(1)
        self.oc("worktree", branch, "--create", "--base", "main")
        self.g.commit(branch, "main")
        pr = self.g.open_pr("fix", pr_body(1, 0), branch, "main")
        self.oc("handoff", "1", "--file", self.file(self.done(pr)))
        self.approve(pr)
        self.g.auto_close = False
        self.cc("merge", str(pr), "--owner-go-ahead", "ship it")
        self.assertEqual(self.g.items[1]["state"], "CLOSED")
        self.assertEqual(self.g.items[1]["stateReason"], "COMPLETED")
        notes = [c["body"] for c in self.g.items[1]["comments"]]
        self.assertEqual(len([b for b in notes if b.startswith("Completed") and "Completed in" in b]), 1)
        self.assertFalse(any(b.startswith("Closed") for b in notes), "merge already posted Completed; no second note")
        self.assert_clean()

    def test_shipping_a_spec_keeps_the_branch_while_children_are_open(self):
        self.plan()
        self.g.commit(SPEC_BRANCH)                                 # a full-length head sha
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.approve(ship)
        self.cc("merge", str(ship), "--owner-go-ahead", "ship it")
        self.assertNotIn(SPEC_BRANCH, self.g.deleted_remote)
        self.assertIn("kept remote branch", self.last_output)
        self.assertIn("still has open tickets", self.last_output)
        self.assert_clean()

    def test_shipping_a_spec_keeps_the_branch_while_an_open_pr_bases_on_it(self):
        self.plan()
        self.g.commit(SPEC_BRANCH)                                 # a full-length head sha
        for n in (2, 3):
            self.g.items[n]["state"] = "CLOSED"
        self.g.open_pr("other", pr_body(2, 1), self.branch_of(2), SPEC_BRANCH)
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.approve(ship)
        self.cc("merge", str(ship), "--owner-go-ahead", "ship it")
        self.assertNotIn(SPEC_BRANCH, self.g.deleted_remote)
        self.assertIn("open PRs still use it as their base", self.last_output)

    def test_the_spec_branch_is_kept_for_a_pr_opened_after_the_copy_was_taken(self):
        self.plan()
        self.g.commit(SPEC_BRANCH)
        for n in (2, 3):
            self.g.items[n]["state"] = "CLOSED"
        other = self.stale_copy()                       # no open PR on the spec branch yet
        self.g.open_pr("other", pr_body(2, 1), self.branch_of(2), SPEC_BRANCH)
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.approve(ship)
        self.run_stale(other, SIG_CC, "merge", str(ship), "--owner-go-ahead", "ship it")
        self.assertNotIn(SPEC_BRANCH, self.g.deleted_remote)
        self.assertIn("open PRs still use it as their base", self.last_output)

    def test_the_spec_branch_is_kept_for_a_ticket_filed_after_the_copy_was_taken(self):
        self.plan()
        self.g.commit(SPEC_BRANCH)
        for n in (2, 3):
            self.g.items[n]["state"] = "CLOSED"
        other = self.stale_copy()
        self.cc("new", "--title", "Late", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.approve(ship)
        self.run_stale(other, SIG_CC, "merge", str(ship), "--owner-go-ahead", "ship it")
        self.assertNotIn(SPEC_BRANCH, self.g.deleted_remote)
        self.assertIn("still has open tickets", self.last_output)


class ReviewFixes(Sim):
    """Defects found on the 5.3 release."""

    def run_dry(self, *argv):
        """Run a command with a dry runner, returning its printed output."""
        a = ticket.build_parser().parse_args(list(argv))
        ctx = ticket.Ctx.__new__(ticket.Ctx)
        ctx.root, ctx.sig = self.tmp / "workspace" / "demo", SIG_CC
        ctx.r = FakeGitHubRunner(self.g, dry_run=True)
        ctx.labels, ctx.project = LABELS, PROJECT
        out = StringIO()
        with redirect_stdout(out):
            rc = a.fn(ctx, a)
        return rc, out.getvalue()

    def test_dry_run_merge_into_main_says_what_it_would_close(self):
        self.run_as(SIG_CC, "new", "--title", "Fix it", "--file", self.file(SLICE.replace("#10", "none")))
        self.cc("check", "1", "--promote")
        self.oc("claim", "1")
        branch = self.branch_of(1)
        self.oc("worktree", branch, "--create", "--base", "main")
        self.g.commit(branch, "main")
        pr = self.g.open_pr("fix", pr_body(1, 0), branch, "main")
        self.oc("handoff", "1", "--file", self.file(self.done(pr)))
        self.approve(pr)
        rc, out = self.run_dry("--dry-run", "merge", str(pr), "--owner-go-ahead", "ship it")
        self.assertEqual(rc, 0)
        self.assertIn(f"DRY-RUN: would close #1 as completed", out)
        self.assertEqual(self.g.items[1]["state"], "OPEN", "a dry run writes nothing")
        self.assertFalse(any(c["body"].startswith("Closed") for c in self.g.items[1]["comments"]))

    def test_stale_rule_c_sees_a_done_handoff_on_a_closed_ticket(self):
        self.plan()
        self.cc("new", "--title", "Other work", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.cc("check", "4", "--promote")
        self.oc("claim", "2")
        self.claim_and_pr(4)                              # the same identity hands off done on #4
        self.g.items[4]["state"] = "CLOSED"
        self.g.tick()
        self.cc("stale")
        self.assertIn("(c) the claimant moved on", self.last_output)

    def test_survey_uses_notes_on_specs_no_merged_pr_names(self):
        self.plan()
        self.cc("new", "--title", "Other spec", "--file", self.file(SPEC.replace("Chapters", "Pages")))
        pr = self.g.open_pr("merged ticket", pr_body(2, 1), self.branch_of(2), SPEC_BRANCH)
        self.g.items[pr].update(state="MERGED", mergedAt=self.g.iso())
        self.cc("note", "4", "--keyword", "Survey", "--file", self.file("Looked at the architecture."))
        a = ticket.build_parser().parse_args(["next", "--role", "orchestrator"])
        ctx = ticket.Ctx.__new__(ticket.Ctx)
        ctx.root, ctx.sig = self.tmp / "workspace" / "demo", SIG_CC
        ctx.r = FakeGitHubRunner(self.g)
        ctx.labels, ctx.project = LABELS, dict(PROJECT, survey_every_merged_tickets=1)
        out = StringIO()
        with redirect_stdout(out):
            a.fn(ctx, a)
        self.assertNotIn("Architecture survey due", out.getvalue())

    def test_survey_survives_a_bad_spec_number_and_a_missing_one(self):
        self.plan()
        pr = self.g.open_pr("merged ticket", "Part of #999\n", self.branch_of(2), SPEC_BRANCH)
        self.g.items[pr].update(state="MERGED", mergedAt=self.g.iso())
        real = FakeGitHubRunner.json
        def rows(runner, args):
            if args[:3] == ["gh", "issue", "list"] and "spec" in args:
                return [{"comments": []}, {"number": None, "comments": []},
                        {"number": 999, "comments": [{}] * 100}, {"number": 1, "comments": []}]
            return real(runner, args)
        FakeGitHubRunner.json = rows
        try:
            self.run_as(SIG_CC, "next", "--role", "orchestrator",
                        project=dict(PROJECT, survey_every_merged_tickets=1))
        finally:
            FakeGitHubRunner.json = real
        self.assertNotIn("Traceback", self.last_output)

    def test_spec_head_merges_into_a_non_main_base(self):
        self.plan()
        self.batch_start("2")
        base = self.last_output.strip()
        self.g.commit(SPEC_BRANCH)                        # a full-length head sha for the approval
        pr = self.g.open_pr("spec into integration", pr_body(None, 1, SIG_CC), SPEC_BRANCH, base)
        self.approve(pr)
        self.cc("merge", str(pr))
        self.assertEqual(self.g.items[pr]["state"], "MERGED")


class AuditCatchesBreaks(Sim):
    def test_each_break_is_found(self):
        self.plan()
        self.g.raw_label(2, "in-progress")               # status change with no comment, and two statuses
        self.g.raw_comment(3, "Claimed")                 # unsigned keyword comment
        self.g.items[3]["state"], self.g.items[3]["stateReason"] = "CLOSED", "COMPLETED"  # closed, no commit
        self.g.commit("ticket/9-x", SPEC_BRANCH)
        pr = self.g.open_pr("ticket/9: x", pr_body(2, 1), "ticket/9-x", SPEC_BRANCH)
        self.g.items[pr].update(state="MERGED", mergedAt=self.g.iso())  # merged with no Approved
        self.g.tick(10)
        self.g.raw_comment(2, f"Batch\n\nTarget: batch/1-x\n\n— {SIG_OC}")  # batch claimed by the implementer
        pr2 = self.g.open_pr("ship", pr_body(1, 1, SIG_CC), SPEC_BRANCH, "main")  # closes the spec
        found = {c for c, _ in self.audit()}
        for check in ("label-without-comment", "two-statuses", "unsigned", "closed-without-commit",
                      "merged-without-approval", "in-progress-unclaimed", "batch-by-non-orchestrator",
                      "pr-closes-spec"):
            with self.subTest(check=check):
                self.assertIn(check, found)
        del pr2


class VerifyReceiptsAndCounters(Sim):
    """Contract 6.0: code, not the model, certifies 'done' and counts attempts."""

    I1 = "implementer#1 · Claude Code · Sonnet 5.5"
    I2 = "implementer#2 · Claude Code · Sonnet 5.5"
    I3 = "implementer#3 · Claude Code · Sonnet 5.5"

    def done_text(self, pr: int) -> str:
        branch = self.g.items[pr]["headRefName"]
        return handoff("done", pr, state=f"branch {branch} @ {self.g.heads[branch]}")

    def three_unblocked(self):
        self.cc("new", "--title", "Chapters from units", "--file", self.file(SPEC))
        self.approve_spec()
        self.cc("integration", "--spec", "1")
        for title in ("One", "Two", "Three"):
            self.cc("new", "--title", title, "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
            n = max(self.g.items)
            self.cc("check", str(n), "--promote")

    def test_done_handoff_needs_a_receipt_for_the_pr_head(self):
        self.plan()
        pr = self.claim_and_pr(2, handoff_now=False)
        with self.assertRaisesRegex(ticket.ContractError, r"python3 tools/agents/job\.py verify") as cm:
            self.oc("handoff", "2", "--file", self.file(self.done_text(pr)))
        msg = str(cm.exception)
        self.assertIn(f"no receipt for {self.head_of(pr)[:7]}", msg)
        self.assertIn("python3 tools/agents/job.py wait verify", msg)
        self.assertIn("PR's worktree at its head commit", msg)
        self.assertEqual(self.status(2), ["in-progress"], "the refusal wrote nothing")
        self.receipt(self.head_of(pr), last_line="41 passed")
        self.oc("handoff", "2", "--file", self.file(self.done_text(pr)))
        self.assertEqual(self.status(2), ["needs-review"])

    def test_done_handoff_refuses_a_pr_body_that_fails_the_lint(self):
        self.plan()
        pr = self.claim_and_pr(2, handoff_now=False)
        self.receipt(self.head_of(pr))
        good = self.g.items[pr]["body"]
        self.g.items[pr]["body"] = good.replace("green 41/41", "→ pass").rstrip().rsplit("\n", 1)[0] + "\n"
        with self.assertRaisesRegex(ticket.ContractError, r"(?s)Probes.*signature.*gh pr edit"):
            self.oc("handoff", "2", "--file", self.file(self.done_text(pr)))
        self.assertEqual(self.status(2), ["in-progress"])
        self.g.items[pr]["body"] = good
        self.oc("handoff", "2", "--file", self.file(self.done_text(pr)))
        self.assertEqual(self.status(2), ["needs-review"])

    def test_done_handoff_with_no_verify_command_is_refused(self):
        self.plan()
        pr = self.claim_and_pr(2, handoff_now=False)
        with self.assertRaisesRegex(ticket.ContractError,
                                    "set verify_command in docs/agents/project.json; merge needs it to prove the head"):
            self.run_as(SIG_OC, "handoff", "2", "--file", self.file(self.done_text(pr)),
                        project=dict(PROJECT, verify_command=""))
        self.assertEqual(self.status(2), ["in-progress"])

    def test_done_handoff_refusal_names_a_failed_verify_and_its_last_line(self):
        self.plan()
        pr = self.claim_and_pr(2, handoff_now=False)
        self.receipt(self.head_of(pr), exit=3, last_line="2 failed, 39 passed")
        with self.assertRaisesRegex(ticket.ContractError,
                                    rf"verify failed on {self.head_of(pr)[:7]}: 2 failed, 39 passed") as cm:
            self.oc("handoff", "2", "--file", self.file(self.done_text(pr)))
        self.assertIn("python3 tools/agents/job.py verify", str(cm.exception))
        self.assertEqual(self.status(2), ["in-progress"])

    def test_done_handoff_refusal_lists_the_dirty_files(self):
        self.plan()
        pr = self.claim_and_pr(2, handoff_now=False)
        self.receipt(self.head_of(pr), dirty=True, last_line="41 passed")
        rec_file = self.tmp / "workspace/demo/.git/baton/receipts" / f"{self.head_of(pr)}.json"
        rec = json.loads(rec_file.read_text())
        rec["dirty_files"] = ["src/a.py", "tests/b_test.py"]
        rec_file.write_text(json.dumps(rec))
        with self.assertRaisesRegex(ticket.ContractError,
                                    rf"worktree was dirty on {self.head_of(pr)[:7]} \(src/a.py, tests/b_test.py\)") as cm:
            self.oc("handoff", "2", "--file", self.file(self.done_text(pr)))
        self.assertIn("commit them, delete them or add them to .gitignore, then run `job.py verify` again",
                      str(cm.exception))

    def test_tried_is_counted_from_the_claim_and_stops_after_three(self):
        self.plan()
        self.oc("claim", "2")
        for n in (1, 2, 3):
            self.oc("tried", "2", "--file", self.file(f"hypothesis {n}; result {n}"))
            last = self.g.items[2]["comments"][-1]
            self.assertIn(f"Attempt {n}.", last["body"])
            self.assertEqual(ticket.identity_of(ticket.parse_signature(last["body"])), ticket.identity_of(SIG_OC))
            self.assertEqual(ticket.keyword_comments(self.g.items[2]["comments"], "Tried")[-1], last)
        self.assertEqual(self.last_output.strip(),
                         "Three fixes have failed since the last ladder: stop guessing and run bt-diagnosing-bugs "
                         "in a fresh sub-agent (it names the ladder's steps).")
        with self.assertRaisesRegex(ticket.ContractError,
                                    "Three fixes have failed since the last ladder: stop guessing and run bt-diagnosing-bugs"):
            self.oc("tried", "2", "--file", self.file("one too many"))
        self.assertEqual(len(ticket.keyword_comments(self.g.items[2]["comments"], "Tried")), 3)

    def test_tried_starts_again_at_one_after_a_handoff(self):
        self.plan()
        self.oc("claim", "2")
        for n in (1, 2):
            self.oc("tried", "2", "--file", self.file(f"try {n}"))
        self.cc("release", "2")
        self.oc("claim", "2")
        self.oc("tried", "2", "--file", self.file("after the handoff"))
        self.assertIn("Attempt 1.", self.g.items[2]["comments"][-1]["body"])
        self.assertEqual(len(ticket.keyword_comments(self.g.items[2]["comments"], "Tried")), 3)

    def test_tried_restarts_at_one_after_a_ladder_note(self):
        self.plan()
        self.oc("claim", "2")
        for n in (1, 2, 3):
            self.oc("tried", "2", "--file", self.file(f"try {n}"))
        with self.assertRaisesRegex(ticket.ContractError, "Three fixes have failed since the last ladder"):
            self.oc("tried", "2", "--file", self.file("one too many"))
        self.oc("note", "2", "--keyword", "Ladder", "--file", self.file("four diagnosis answers"))
        self.oc("tried", "2", "--file", self.file("after the ladder"))
        self.assertIn("Attempt 1.", self.g.items[2]["comments"][-1]["body"])
        self.assertEqual(len(ticket.keyword_comments(self.g.items[2]["comments"], "Tried")), 4)

    def test_tried_is_only_for_the_claimant(self):
        self.plan()
        self.oc("claim", "2")
        with self.assertRaisesRegex(ticket.ContractError, "only the claimant"):
            self.cc("tried", "2", "--file", self.file("not mine"))
        with self.assertRaisesRegex(ticket.ContractError, "no active claim"):
            self.oc("tried", "3", "--file", self.file("not claimed"))

    def test_claim_refuses_at_the_batches_parallel_cap(self):
        self.three_unblocked()
        self.batch_start("2,3,4")
        project = dict(PROJECT, max_parallel_implementers=2)
        self.run_as(self.I1, "claim", "2", project=project)
        self.run_as(self.I2, "claim", "3", project=project)
        with self.assertRaisesRegex(ticket.ContractError,
                                    r"Batch #1 is at its parallel cap \(2/2\)\. Next: wait for a ticket to land "
                                    r"\(ticket\.py next --role implementer --wait 4h\)"):
            self.run_as(self.I3, "claim", "4", project=project)
        self.assertEqual(self.status(4), ["ready-for-agent"])

    def test_the_parallel_cap_is_read_from_github_not_a_stale_copy(self):
        self.three_unblocked()
        self.batch_start("2,3,4")
        project = dict(PROJECT, max_parallel_implementers=2)
        other = self.stale_copy()                       # taken before any claim
        self.run_as(self.I1, "claim", "2", project=project)
        self.run_as(self.I2, "claim", "3", project=project)
        with self.assertRaisesRegex(ticket.ContractError, r"parallel cap \(2/2\)"):
            self.run_stale(other, self.I3, "claim", "4", project=project)
        self.assertEqual(self.status(4), ["ready-for-agent"])

    def test_batch_next_names_the_free_frontier_and_writes_nothing(self):
        self.three_unblocked()
        self.batch_start("2,3,4")
        self.oc("claim", "2")
        before = len(self.g.items[2]["comments"])
        self.oc("batch", "next", "1")
        lines = self.last_output.strip().splitlines()
        self.assertEqual([l.split()[0] for l in lines[:-1]], ["#3", "#4"])
        self.assertEqual(lines[-1], "free slots: 2")
        self.assertEqual(len(self.g.items[2]["comments"]), before, "batch next is read-only")
        self.oc("batch", "next", "--spec", "1")
        self.assertIn("free slots: 2", self.last_output)

    def test_batch_end_keeps_the_probes_text_as_given_and_notes_the_landed_count(self):
        self.plan()
        self.batch_start("2")
        pr = self.claim_and_pr(2)
        self.oc("merge", str(pr), "--batch")
        self.cc("batch", "end", "--tickets", "2", "--spec", "1", "--probes", "pytest -q green TESTS 1906/1906")
        bpr = max(n for n, x in self.g.items.items() if x["kind"] == "pr")
        self.assertIn("Probes: pytest -q green TESTS 1906/1906\n", self.g.items[bpr]["body"])
        self.assertIn("landed 1/1", self.g.items[bpr]["body"])
        note = [c for c in self.g.items[2]["comments"] if c["body"].startswith("Batch ended")][-1]["body"]
        self.assertIn("Landed 1/1.", note)

    def test_merge_note_records_the_receipt_head_and_last_line(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.cc("merge", str(pr))
        landed = [c["body"] for c in self.g.items[2]["comments"] if c["body"].startswith("Landed")][-1]
        self.assertIn(f"Verify: pass on {self.g.heads[self.branch_of(2)][:7]} (pytest -q: 41 passed)", landed)

    def test_bookkeeping_on_an_already_merged_pr_does_not_rerun_verify(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        FakeGitHubRunner(self.g).run(["gh", "pr", "merge", str(pr), "--merge"], write=True)
        self.g.verify_fails = True
        self.cc("merge", str(pr))
        self.assertEqual(self.status(2), ["landed-on-integration"])
        self.assertNotIn("Verify: pass", self.last_output)

    def test_merge_refuses_an_empty_verify_command(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        with self.assertRaisesRegex(ticket.ContractError,
                                    "set verify_command in docs/agents/project.json; merge needs it to prove the head"):
            self.run_as(SIG_CC, "merge", str(pr), project=dict(PROJECT, verify_command=""))
        self.assertEqual(self.g.items[pr]["state"], "OPEN")

    def test_batch_next_excludes_tickets_already_handed_off_or_landed(self):
        self.three_unblocked()
        self.batch_start("2,3,4")
        self.claim_and_pr(3)                                # a done handoff leaves #3 needs-review
        self.assertEqual(self.status(3), ["needs-review"])
        self.g.items[4]["labels"].discard("ready-for-agent")
        self.g.raw_label(4, "landed-on-integration")
        self.oc("batch", "next", "1")
        lines = self.last_output.strip().splitlines()
        self.assertEqual([l.split()[0] for l in lines[:-1]], ["#2"])
        self.assertEqual(lines[-1], "free slots: 3")

    def test_interactive_implementer_is_offered_a_batch_merge_after_a_done_handoff(self):
        self.plan()
        self.batch_start("2")
        target = self.last_output.strip()
        pr = self.claim_and_pr(2)
        self.g.items[pr]["baseRefName"] = target
        self.g.items[pr]["body"] = self.g.items[pr]["body"].replace("green 41/41", "red: 2 failing")
        self.assertNotIn("green 41/41", self.g.items[pr]["body"])
        offered = self.next_for(SIG_OC, "implementer")
        self.assertIn(f"Merge PR #{pr} into {target}", offered)


class BugFixProof(Sim):
    """Contract 6.3: a bug must prove its new test can fail before handoff done."""

    FIX = """Type: fix
Part of: #1
Blocked by: none

## What and why
Chapters regress after the last change.

## Verify
`pytest -q tests/test_chapters.py`

## Acceptance criteria
- [ ] `pytest -q tests/test_chapters.py` passes

## Out of scope
Other stages.
"""

    BUG = """Type: bug
Part of: #1
Blocked by: none

## Effect
Chapters regress.

## Reproduce
Run the gate.

## Expected vs actual
55, not 42.

## Evidence
`pytest -q tests/test_chapters.py` fails.

## Where found
The gate.

## Root cause
Off by one.

## Acceptance criteria
- [ ] `pytest -q tests/test_chapters.py` passes

## Out of scope
Other stages.
"""

    def filed(self, body, title):
        self.plan()                                      # spec #1 and its integration branch
        self.cc("new", "--title", title, "--file", self.file(body), "--parent", "1")
        n = max(self.g.items)
        self.cc("check", str(n), "--promote")
        self.assertEqual(self.status(n), ["ready-for-agent"])
        return n

    def branch_with_test_then_fix(self, n):
        self.oc("claim", str(n))
        base = [l.split(": ", 1)[1] for l in self.last_output.splitlines() if l.startswith("Base:")][0]
        branch = f"ticket/{n}-{ticket.slug(self.g.items[n]['title'])}"
        self.oc("worktree", branch, "--create", "--base", base)
        self.g.commit(branch, base, files=["tests/test_chapters.py"])
        test_sha = self.g.heads[branch]
        self.g.commit(branch, files=["src/chapters.py"])
        pr = self.g.open_pr(f"{branch}: change", pr_body(n, 1), branch, base)
        self.receipt(test_sha, exit=3, last_line="1 failed, 40 passed")
        self.receipt(self.g.heads[branch], last_line="41 passed")
        return pr, branch, test_sha

    def text(self, pr):
        return handoff("done", pr, state=f"branch {self.g.items[pr]['headRefName']} @ "
                                        f"{self.g.heads[self.g.items[pr]['headRefName']]}")

    def test_done_handoff_on_a_fix_needs_no_failing_test_receipt(self):
        n = self.filed(self.FIX, "Chapters regress")
        pr, _, test_sha = self.branch_with_test_then_fix(n)
        (self.tmp / "workspace/demo/.git/baton/receipts" / f"{test_sha}.json").unlink()
        self.oc("handoff", str(n), "--file", self.file(self.text(pr)))
        self.assertEqual(self.status(n), ["needs-review"], "a fix may be docs or config")

    def test_done_handoff_on_a_bug_needs_the_same_proof(self):
        n = self.filed(self.BUG, "Chapters regress")
        pr, branch, test_sha = self.branch_with_test_then_fix(n)
        (self.tmp / "workspace/demo/.git/baton/receipts" / f"{test_sha}.json").unlink()
        with self.assertRaisesRegex(ticket.ContractError, "no failing-test proof") as cm:
            self.oc("handoff", str(n), "--file", self.file(self.text(pr)))
        msg = str(cm.exception)
        self.assertIn("Commit the failing test first, run `python3 tools/agents/job.py verify` "
                      "(it fails, and that's recorded), then commit the fix and verify again.", msg)
        self.assertIn("--no-red-proof '<why>'; the owner sees it", msg)
        self.assertIn(branch, msg)
        self.assertEqual(self.status(n), ["in-progress"], "the refusal wrote nothing")
        self.receipt(test_sha, exit=3, last_line="1 failed, 40 passed")
        self.oc("handoff", str(n), "--file", self.file(self.text(pr)))
        self.assertEqual(self.status(n), ["needs-review"])

    def test_a_failing_receipt_must_change_a_test_file_after_the_base(self):
        n = self.filed(self.BUG, "Chapters regress")
        pr, branch, test_sha = self.branch_with_test_then_fix(n)
        d = self.tmp / "workspace/demo/.git/baton/receipts"
        (d / f"{test_sha}.json").unlink()
        # A failing commit that only changes product code is not proof.
        self.g.commit_files[test_sha] = ["src/chapters.py"]
        self.receipt(test_sha, exit=3)
        with self.assertRaisesRegex(ticket.ContractError, "no failing-test proof"):
            self.oc("handoff", str(n), "--file", self.file(self.text(pr)))
        # A passing receipt on the test commit is not proof either.
        self.g.commit_files[test_sha] = ["tests/test_chapters.py"]
        self.receipt(test_sha, exit=0)
        with self.assertRaisesRegex(ticket.ContractError, "no failing-test proof"):
            self.oc("handoff", str(n), "--file", self.file(self.text(pr)))
        # Nor is a failing receipt for another verify command.
        self.receipt(test_sha, exit=3)
        rec_file = d / f"{test_sha}.json"
        rec = json.loads(rec_file.read_text())
        rec["command"] = "echo unrelated"
        rec_file.write_text(json.dumps(rec))
        with self.assertRaisesRegex(ticket.ContractError, "no failing-test proof"):
            self.oc("handoff", str(n), "--file", self.file(self.text(pr)))
        self.receipt(test_sha, exit=3)
        self.oc("handoff", str(n), "--file", self.file(self.text(pr)))
        self.assertEqual(self.status(n), ["needs-review"])

    def test_a_slices_handoff_does_not_need_a_failing_test_receipt(self):
        self.plan()
        pr = self.claim_and_pr(2, handoff_now=False)
        self.oc("handoff", "2", "--file", self.file(self.done(pr)))
        self.assertEqual(self.status(2), ["needs-review"])

    def test_no_red_proof_handoff_is_recorded_and_shown_in_report(self):
        n = self.filed(self.BUG, "Chapters regress")
        pr, _, test_sha = self.branch_with_test_then_fix(n)
        (self.tmp / "workspace/demo/.git/baton/receipts" / f"{test_sha}.json").unlink()
        self.oc("handoff", str(n), "--file", self.file(self.text(pr)),
                "--no-red-proof", "test and fix share one commit")
        self.assertEqual(self.status(n), ["needs-review"])
        self.assertIn("No red proof: test and fix share one commit",
                      self.g.items[n]["comments"][-1]["body"])
        self.cc("report")
        self.assertIn(f"#{n} Chapters regress (handed off without red proof): test and fix share one commit",
                      self.last_output)
        self.assertIn("## Waiting on you", self.last_output)

    def test_no_red_proof_is_dropped_when_the_branch_has_its_proof(self):
        n = self.filed(self.BUG, "Chapters regress")
        pr, _, _ = self.branch_with_test_then_fix(n)
        self.oc("handoff", str(n), "--file", self.file(self.text(pr)), "--no-red-proof", "second round, same branch")
        self.assertEqual(self.status(n), ["needs-review"])
        self.assertIn("already has its failing-test proof", self.last_output)
        self.assertNotIn("No red proof", self.g.items[n]["comments"][-1]["body"])
        self.cc("report")
        self.assertNotIn("handed off without red proof", self.last_output)

    def test_no_red_proof_needs_a_reason(self):
        n = self.filed(self.BUG, "Chapters regress")
        pr, _, test_sha = self.branch_with_test_then_fix(n)
        (self.tmp / "workspace/demo/.git/baton/receipts" / f"{test_sha}.json").unlink()
        with self.assertRaisesRegex(ticket.ContractError, "--no-red-proof needs a reason"):
            self.oc("handoff", str(n), "--file", self.file(self.text(pr)), "--no-red-proof", "  ")
        self.assertEqual(self.status(n), ["in-progress"])


class DecisionDoorsAndReports(Sim):
    """Reversibility, owner review paths and the factual report."""

    def file_decision(self, door="two-way", tick=False):
        body = DECISION.replace("Door: one-way", f"Door: {door}")
        if not tick:
            body = body.replace("- [x] the spec marks this area owner-only",
                                "- [ ] the spec marks this area owner-only")
        n = self.g.next
        self.cc("new", "--title", "Weight field", "--file", self.file(body))
        self.cc("check", str(n), "--promote")
        return n

    def decide_file(self, choice):
        return self.file(f"Choice: {choice}\nEvidence: probe green\nUndo: restore the field\n")

    def test_one_way_decision_needs_the_owner(self):
        self.plan()
        self.oc("claim", "2")                                    # held (#3 waits on it): nothing is left to dispatch
        n = self.file_decision("one-way", tick=True)
        self.cc("note", str(n), "--keyword", "Decided", "--file", self.file("Asked the owner."))
        url = self.g.items[n]["comments"][-1]["url"]
        with self.assertRaisesRegex(ticket.ContractError, "one-way decision needs the owner"):
            self.cc("close", str(n), "--reason", "completed", "--answer", url)
        self.assertEqual(self.g.items[n]["state"], "OPEN")
        err = StringIO()
        with redirect_stderr(err):
            self.cc("next", "--role", "orchestrator")
        self.assertIn(f"#{n}", err.getvalue(), "idle note names the one-way decision as waiting on the owner")
        self.g.raw_comment(n, "Owner: drop the field.")
        url = self.g.items[n]["comments"][-1]["url"]
        self.cc("close", str(n), "--reason", "completed", "--answer", url)
        self.assertEqual(self.g.items[n]["state"], "CLOSED")
        self.assertIn(url, self.g.items[n]["comments"][-1]["body"])

        other = self.file_decision("one-way", tick=True)
        # The pilot's slip: another ticket's comment, with this ticket's number put in the path.
        forged = re.sub(r"/issues/\d+#", f"/issues/{other}#", url)
        with self.assertRaisesRegex(ticket.ContractError, f"comment on #{other} itself"):
            self.cc("close", str(other), "--reason", "completed", "--answer", forged, "--owner", "drop it")
        self.cc("note", str(other), "--keyword", "Decided", "--file", self.file('Owner (chat): "drop it as the spec says".'))
        other_url = self.g.items[other]["comments"][-1]["url"]
        self.cc("close", str(other), "--reason", "completed", "--answer", other_url,
                "--owner", "drop it as the spec says")
        self.assertIn('Owner: "drop it as the spec says"', self.g.items[other]["comments"][-1]["body"])
        self.assert_clean()

    def test_paid_run_needs_approval_runs_once_and_is_recorded(self):
        self.plan()
        project = dict(self.project, paid_run_switch="PAID_RUN")
        n = self.file_decision("one-way", tick=True)
        run = lambda sig=SIG_CC, num=n: self.run_as(sig, "paid-run", str(num), "--", "paid-job", "examples/sample.txt",
                                                    project=project)
        with self.assertRaisesRegex(ticket.ContractError, "no owner approval on it"):
            run()
        # The 6.9 pilot's slip: an approval recorded on another decision doesn't carry over.
        other = self.file_decision("one-way", tick=True)
        self.cc("note", str(other), "--keyword", "Decided", "--file", self.file('Owner: "approved, one run".'))
        with self.assertRaisesRegex(ticket.ContractError, "never reuse an approval|Never reuse an approval"):
            run()
        with self.assertRaisesRegex(SystemExit, "2"):
            with redirect_stderr(StringIO()):
                self.run_as(SIG_CC, "paid-run", str(n), "--owner", "ok", "--", "paid-job", project=project)
        self.cc("note", str(n), "--keyword", "Decided", "--file", self.file('Owner: "run it once"'))
        with self.assertRaisesRegex(ticket.ContractError, "Only the orchestrator"):
            run(sig=SIG_OC)
        self.g.dirty = " M tally/cli.py\n"
        with self.assertRaisesRegex(ticket.ContractError, "never share a branch with code changes"):
            run()
        self.g.dirty = ""
        self.assertEqual(getattr(self.g, "paid_runs", []), [], "nothing ran before every check passed")
        run()
        (argv, env), = self.g.paid_runs
        self.assertEqual((argv, env.get("PAID_RUN"), env.get("TICKET_CONTRACT_CALL")), (["examples/sample.txt"], "1", "0"))
        note = self.g.items[n]["comments"][-1]["body"]
        self.assertTrue(note.startswith("Paid run"))
        self.assertIn("Approval: the Decided note above", note)
        self.assertIn("enriched 4 lines", note)
        with self.assertRaisesRegex(ticket.ContractError, "already used"):
            run()
        with self.assertRaisesRegex(ticket.ContractError, "isn't a decision"):
            run(num=2)
        self.assert_clean()

    def test_a_paid_run_needs_an_open_ticket_and_a_note_with_the_owner_in_it(self):
        self.plan()
        project = dict(self.project, paid_run_switch="PAID_RUN")
        run = lambda num: self.run_as(SIG_CC, "paid-run", str(num), "--", "paid-job", project=project)
        two_way = self.file_decision("two-way")
        self.cc("decide", str(two_way), "--file", self.decide_file("run it"))   # the orchestrator's own Decided note
        with self.assertRaisesRegex(ticket.ContractError, "isn't open"):
            run(two_way)
        n = self.file_decision("one-way", tick=True)
        self.cc("note", str(n), "--keyword", "Decided", "--file", self.file("Asked the owner."))
        with self.assertRaisesRegex(ticket.ContractError, "no owner approval on it"):
            run(n)
        self.assertEqual(getattr(self.g, "paid_runs", []), [])
        self.cc("note", str(n), "--keyword", "Decided", "--file", self.file('Owner: "run it once"'))
        run(n)
        self.assertEqual(len(self.g.paid_runs), 1)

    def test_a_second_review_of_the_same_head_keeps_the_owners_approval(self):
        self.project = dict(PROJECT, owner_review_paths=["src/**"])
        pr = self.gated_pr()
        self.g.raw_comment(pr, "Approved")
        self.approve(pr)                                 # another review round on the same head
        self.go(pr)
        self.assertEqual(self.g.items[pr]["state"], "MERGED")

    def test_an_owner_comment_before_any_note_names_the_head_does_not_count(self):
        self.project = dict(PROJECT, owner_review_paths=["src/**"])
        self.g.commit("setup/sync-9.9")
        pr = self.g.open_pr("Sync Baton contract 9.9", "Syncs 9.8 to 9.9.\n\n— " + (ticket.identity_of(SIG_CC) or SIG_CC),
                            "setup/sync-9.9", "main")
        self.g.items[pr]["files"] = ["src/engine.py"]
        self.g.raw_comment(pr, "Approved")              # before the review names this head
        self.approve(pr)
        self.g.commit_time[self.head_of(pr)] = "2000-01-01T00:00:00Z"   # a committer can backdate this
        with self.assertRaisesRegex(ticket.ContractError, "ask the owner to approve it on GitHub"):
            self.go(pr)
        self.g.raw_comment(pr, "Approved")              # GitHub's clock puts this after the review
        self.go(pr)
        self.assertEqual(self.g.items[pr]["state"], "MERGED")

    def test_only_a_quoted_owner_line_or_an_approved_comment_approves_a_paid_run(self):
        self.plan()
        project = dict(self.project, paid_run_switch="PAID_RUN")
        n = self.file_decision("one-way", tick=True)
        run = lambda: self.run_as(SIG_CC, "paid-run", str(n), "--", "paid-job", project=project)
        for text in ("Owner input: none needed", 'Owner: ""', "Owner:   ", "Owner: run it (unquoted)", "Asked the owner."):
            self.cc("note", str(n), "--keyword", "Decided", "--file", self.file(text))
            self.g.raw_comment(n, "No, don't run it")          # any unsigned comment after the note
            with self.assertRaisesRegex(ticket.ContractError, "no owner approval on it"):
                run()
        self.assertEqual(getattr(self.g, "paid_runs", []), [])
        self.g.raw_comment(n, "approved, one run")
        run()
        self.assertIn("Approval: the owner's comment above", self.g.items[n]["comments"][-1]["body"])

    def test_paid_run_on_the_owners_own_comment(self):
        self.plan()
        project = dict(self.project, paid_run_switch="PAID_RUN")
        n = self.file_decision("one-way", tick=True)
        self.g.raw_comment(n, "Approved, run it once.")
        self.run_as(SIG_CC, "paid-run", str(n), "--", "paid-job", project=project)
        self.assertIn("Approval: the owner's comment above", self.g.items[n]["comments"][-1]["body"])

    def test_two_way_decision_can_be_decided(self):
        self.plan()
        one_way = self.file_decision("one-way", tick=True)
        with self.assertRaisesRegex(ticket.ContractError, "one-way"):
            self.cc("decide", str(one_way), "--file", self.decide_file("drop it"))
        n = self.file_decision("two-way")
        self.assertIn(f"Decide #{n}", self.next_for(SIG_CC, "orchestrator"))
        with self.assertRaisesRegex(ticket.ContractError, "choice, evidence and how to undo"):
            self.cc("decide", str(n), "--file", self.file("Choice: drop it\n"))
        self.cc("decide", str(n), "--file", self.decide_file("drop the field"))
        note = self.g.items[n]["comments"][-2]["body"]
        self.assertTrue(note.startswith("Decided\n"))
        self.assertIn("Choice: drop the field", note)
        self.assertIn("Evidence: probe green", note)
        self.assertIn("Undo: restore the field", note)
        self.assertIn("— orchestrator", note)
        self.assertEqual(self.g.items[n]["state"], "CLOSED")
        self.assert_clean()

    def test_owner_review_path_blocks_merge_then_owner_approves(self):
        self.project = dict(PROJECT, owner_review_paths=["src/**"])
        pr = self.gated_pr()
        with self.assertRaisesRegex(ticket.ContractError, "owner-review files \\(src/engine.py\\)"):
            self.go(pr)
        self.assertEqual(self.g.items[pr]["state"], "OPEN")
        with self.assertRaisesRegex(ticket.ContractError, "ask the owner to approve it on GitHub"):
            self.go(pr)
        self.g.raw_comment(pr, "Approved: checked the engine change")   # a variant is not enough
        with self.assertRaisesRegex(ticket.ContractError, "ask the owner to approve it on GitHub"):
            self.go(pr)
        self.g.raw_comment(pr, "APPROVED.\n\nI checked the engine change myself.")
        self.go(pr)
        self.assertEqual(self.g.items[pr]["state"], "MERGED")
        self.assert_clean()

    def test_an_approval_needs_a_revert_check(self):
        # Pilots: a reviewer approved tests that passed without the fix, and a "reproduction" that mocked the fault.
        self.plan()
        pr = self.claim_and_pr(2)
        self.rv("review", str(pr), "start")
        with self.assertRaisesRegex(ticket.ContractError, "Revert check:"):
            self.rv("review", str(pr), "approved", "--head", self.head_of(pr), "--file", self.file("Looks good."))
        self.rv("review", str(pr), "approved", "--head", self.head_of(pr),
                "--file", self.file("- Revert check: `git checkout origin/spec/1 -- src/` then tests → 2 failed (red)."))
        self.assertTrue(self.g.items[pr]["comments"][-1]["body"].startswith("Approved"))

    def test_an_approval_refuses_a_revert_check_that_proved_nothing(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.rv("review", str(pr), "start")
        for line in ("Revert check: FAILED: verify passes with the change reverted",
                     "Revert check: FAILED: verify fails on the head (exit 2)",
                     "Revert check: n/a (verify fails on the head: exit 2)"):
            with self.subTest(line=line), self.assertRaisesRegex(ticket.ContractError, "didn't prove the tests"):
                self.rv("review", str(pr), "approved", "--head", self.head_of(pr), "--file", self.file(f"Ran it.\n{line}"))
        for line in ("- **Revert check:** FAILED: verify passes with the change reverted",
                     "Revert check: `FAILED: verify passes with the change reverted`",
                     "1. _Revert check:_ FAILED: verify fails on the head (exit 127)",
                     "* Revert check: `n/a (verify fails on the head: exit 2)`",
                     "Revert check: git checkout origin/spec/1 -- src/; python3 -m unittest → still green",
                     "> **Revert check:** `python3 -m unittest` → Still Green",
                     "Revert check: verify passes with the change reverted",
                     "Revert check: python3 -m unittest → passes",
                     "Revert check: FAILED (verify exited 0)"):
            with self.subTest(line=line), self.assertRaisesRegex(ticket.ContractError, "didn't prove the tests"):
                self.rv("review", str(pr), "approved", "--head", self.head_of(pr), "--file", self.file(f"Ran it.\n{line}"))
        self.assertFalse(self.g.items[pr]["comments"][-1]["body"].startswith("Approved"))
        for line in ("Revert check: n/a (no test files changed)", "Revert check: n/a (no non-test files changed)",
                     "- **Revert check:** `ticket.py revert-check 12` → 3 failed; the untouched tests still green",
                     "Revert check: n/a (docs only; the other suites are still green)",
                     "Revert check: verify fails with the change reverted (exit 1)",
                     "Revert check: inconclusive (verify can't run with the change reverted: exit 127)",
                     "Revert check: inconclusive (the reverted code didn't build: error TS2304)",
                     "Revert check: inconclusive (it won't reverse at the tip, and where it merged verify still passed without it (merge abc1234: x))",
                     "Revert check: n/a (verify can't run here; the PR's Red run is the proof)"):
            self.rv("review", str(pr), "approved", "--head", self.head_of(pr), "--file", self.file(f"Ran it.\n{line}"))

    def test_only_the_orchestrator_may_record_the_owners_words(self):
        self.plan()
        self.g.commit(SPEC_BRANCH)
        pr = self.g.open_pr("orchestrator PR", pr_body(2, 1, SIG_CC), SPEC_BRANCH, "main")
        self.rv("review", str(pr), "start")
        with self.assertRaisesRegex(ticket.ContractError, "Only the orchestrator may record"):
            self.oc("review", str(pr), "approved", "--head", self.head_of(pr),
                    "--file", self.file("Reviewed it.\nRevert check: n/a (no tests changed)."), "--owner", "the owner said ship")
        self.assertFalse(ticket.keyword_comments(self.g.items[pr]["comments"], "Approved"))

    def test_a_gated_pr_does_not_jam_the_orchestrator_queue(self):
        self.project = dict(PROJECT, owner_review_paths=["src/**"])
        self.plan()
        pr = self.claim_and_pr(2)
        self.g.items[pr]["files"] = ["src/engine.py"]
        self.approve(pr)
        self.assertIn(f"Merge PR #{pr}", self.next_for(SIG_CC, "orchestrator"))   # not gated: it is into the spec's branch

    def test_a_pr_that_touches_owner_review_files_is_offered_for_review(self):
        self.project = dict(PROJECT, owner_review_paths=["src/**"])
        self.plan()
        pr = self.claim_and_pr(2)
        self.g.items[pr]["files"] = ["src/engine.py"]
        self.assertIn(f"Review PR #{pr}", self.next_for(SIG_CC, "orchestrator"))

    def test_a_gated_pr_is_listed_as_waiting_on_the_owner(self):
        self.project = dict(PROJECT, owner_review_paths=["src/**"])
        pr = self.gated_pr()
        err = StringIO()
        with redirect_stderr(err):
            self.cc("report")
        self.assertIn(f"PR #{pr}", self.last_output)

    def test_the_owners_words_recorded_by_the_orchestrator_approve_its_own_pr(self):
        self.project = dict(PROJECT, owner_review_paths=["src/**"])
        pr = self.gated_pr()
        self.g.items[pr]["body"] = self.g.items[pr]["body"].replace(ticket.identity_of(SIG_OC) or SIG_OC, ticket.identity_of(SIG_CC) or SIG_CC)
        head = self.head_of(pr)
        self.cc("review", str(pr), "approved", "--head", head, "--owner", "ship it", "--file", self.file("The owner approved in chat."))
        self.go(pr)
        self.assertEqual(self.g.items[pr]["state"], "MERGED")

    def test_owner_gate_refusal_says_only_the_owner_posts_the_comment(self):
        self.project = dict(PROJECT, owner_review_paths=["src/**"])
        pr = self.gated_pr()
        with self.assertRaisesRegex(ticket.ContractError, "ask the owner to approve it on GitHub") as cm:
            self.go(pr)
        msg = str(cm.exception)
        self.assertIn("a comment `Approved` on the PR page", msg)
        self.assertIn("as the orchestrator", msg)
        self.assertNotIn("unsigned comment starting", msg)

    def test_owner_review_path_does_not_gate_a_batch_pr(self):
        self.project = dict(PROJECT, owner_review_paths=["src/**"])
        self.plan()
        self.batch_start("2")
        pr = self.claim_and_pr(2)
        self.g.items[pr]["files"] = ["src/engine.py"]
        self.oc("merge", str(pr), "--batch")
        self.assertEqual(self.g.items[pr]["state"], "MERGED")

    def test_manifest_pr_needs_dependencies_and_owner_approval(self):
        pr = self.gated_pr(["web/package.json"])
        body = self.g.items[pr]["body"].replace("\n\n— ", "\n\n## Dependencies\n- widget — https://registry.npmjs.org/widget\n\n— ")
        self.g.items[pr]["body"] = body
        with self.assertRaisesRegex(ticket.ContractError, "owner-review files \\(web/package.json\\)"):
            self.go(pr)
        self.g.raw_comment(pr, "Approved.\n\nWidget exists and is maintained.")
        self.go(pr)
        self.assertEqual(self.g.items[pr]["state"], "MERGED")
        self.assert_clean()

    def test_report_shows_decided_without_you(self):
        self.plan()
        first = self.file_decision("two-way")
        self.cc("decide", str(first), "--file", self.decide_file("drop the old field"))
        self.cc("note", "1", "--keyword", "Report", "--file", self.file("Earlier report."))
        second = self.file_decision("two-way")
        self.cc("decide", str(second), "--file", self.decide_file("keep the legacy flag"))
        self.file_decision("one-way", tick=True)
        self.cc("report")
        out = self.last_output
        self.assertIn("## Decided without you", out)
        self.assertIn("Choice: keep the legacy flag", out)
        self.assertIn(f"o/demo/issues/{second}", out)
        self.assertNotIn("drop the old field", out)
        self.assertIn("one-way decision", out)
        self.assertIn("## Waiting on you", out)
        self.assertIn("## Open work", out)
        self.assertIn("## Merged since the last Report", out)
        self.cc("report", "--spec", "1")
        self.assertIn("Choice: keep the legacy flag", self.last_output)

    def test_report_lists_merged_prs_with_their_verify_receipt(self):
        self.plan()
        self.cc("note", "1", "--keyword", "Report", "--file", self.file("Earlier report."))
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.cc("merge", str(pr))
        self.cc("report")
        out = self.last_output
        self.assertIn(f"o/demo/pull/{pr}", out)
        self.assertIn("Verify: pass on", out)
        self.assertEqual(out.count("Verify: pass on"), 1)

    def test_report_reads_lists_from_the_copy_without_graphql(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.cc("merge", str(pr))
        self.g.list_calls = 0
        self.cc("report")
        self.assertEqual(self.g.list_calls, 0)
        self.assertIn("## Merged since the last Report", self.last_output)

    def test_a_corrupt_copy_does_not_stop_next(self):
        self.plan()
        n = self.file_decision("two-way")
        p = self.tmp / "workspace/demo/.work/baton/mirror.sqlite3"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("not a sqlite database")
        with redirect_stderr(StringIO()):
            job = self.next_for(SIG_CC, "orchestrator")
        self.assertIn(f"Decide #{n}", job)


class VerifyNeedsAllowedCommands(Sim):
    """A ticket's Verify must name only commands the headless roles' harnesses let them run (issue #35)."""
    LOOSE = SLICE.replace("Part of: #10", "Part of: none")
    GATE = "python3 -m gate.run_gate --seeds 20"
    RULES = [{"action": "*", "resource": "*", "effect": "deny"},
             {"action": "shell", "resource": "python3 tools/agents/ticket.py *", "effect": "allow"},
             {"action": "shell", "resource": "pytest -q *", "effect": "allow"}]

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "workspace" / "demo"
        self.root.mkdir(parents=True)
        self.project = dict(PROJECT, roles={"orchestrator": {"harness": "Claude Code"}, "implementer": {"harness": "OpenCode"},
                                            "reviewer": {"harness": "OpenCode"}})

    def body(self, verify):
        return self.LOOSE.replace("`python3 -m pytest tests/test_chapters.py`", verify)

    def opencode(self, rules):
        (self.root / "opencode.json").write_text(json.dumps({"permissions": rules}))

    def filed(self, verify):
        """File a ticket while nothing is allowlisted, as when the allowlist is tightened after planning."""
        self.cc("new", "--title", "Chapters", "--file", self.file(self.body(verify)))
        return len(self.g.items)

    def problems(self, n, *argv):
        rc = self.cc("check", str(n), *argv)
        return rc, self.last_output

    def test_a_verify_command_the_implementer_cannot_run_is_reported_at_check_and_promote(self):
        n = self.filed(f"`{self.GATE}`")
        self.opencode(self.RULES)
        rc, err = self.problems(n)
        self.assertEqual(rc, 1)
        self.assertIn(f"Verify names `{self.GATE}`, which the implementer and reviewer harness (OpenCode) refuses", err)
        self.assertEqual(self.problems(n, "--promote")[0], 1)
        self.assertEqual(self.status(n), [])

    def test_a_command_the_allowlist_only_asks_about_is_refused_too(self):
        n = self.filed(f"`{self.GATE}`")
        self.opencode(self.RULES + [{"action": "shell", "resource": self.GATE + " *", "effect": "ask"}])    # a headless run rejects an ask
        self.assertEqual(self.problems(n)[0], 1)

    def test_new_refuses_such_a_ticket(self):
        self.opencode(self.RULES)
        with redirect_stderr(StringIO()), self.assertRaisesRegex(ticket.ContractError, "doesn't match its template"):
            self.filed(f"`{self.GATE}`")

    def test_the_same_ticket_passes_once_the_allowlist_allows_the_command(self):
        n = self.filed(f"`{self.GATE}`")
        self.opencode(self.RULES + [{"action": "shell", "resource": self.GATE + " *", "effect": "allow"}])
        self.assertEqual(self.problems(n, "--promote")[0], 0)
        self.assertEqual(self.status(n), ["ready-for-agent"])

    def test_the_verify_command_passes_and_each_part_of_a_compound_line_is_judged(self):
        plain = self.filed("`pytest -q`")                                   # the project's verify command: job.py verify runs it
        compound = self.filed(f"`python3 tools/agents/ticket.py status && {self.GATE}`")
        self.opencode(self.RULES[:2])
        self.assertEqual(self.problems(plain)[0], 0)
        rc, err = self.problems(compound)
        self.assertEqual(rc, 1)
        self.assertIn(self.GATE, err)

    def test_fenced_commands_are_read_and_single_words_are_not_commands(self):
        fenced = self.filed(f"```\n$ {self.GATE}\n```")
        word = self.filed("`probe.py` and `pytest`")
        self.opencode(self.RULES)
        rc, err = self.problems(fenced)
        self.assertEqual(rc, 1)
        self.assertIn(f"`{self.GATE}`", err)
        self.assertEqual(self.problems(word)[0], 0)

    def test_a_claude_code_role_is_checked_against_its_allowed_tools(self):
        self.project["roles"]["implementer"] = {"harness": "Claude Code"}
        n = self.filed(f"`{self.GATE}`")
        self.project["harness_commands"] = {"Claude Code": ["claude", "-p", "{prompt}", "--allowedTools",
                                                            "Bash(python3 tools/agents/ticket.py *),Bash(pytest -q *),Read,Edit"]}
        rc, err = self.problems(n)
        self.assertEqual(rc, 1)
        self.assertIn("implementer harness (Claude Code) refuses", err)
        settings = self.root / ".claude/settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"permissions": {"allow": [f"Bash({self.GATE} *)"]}}))
        self.assertEqual(self.problems(n)[0], 0)

    def test_a_project_with_no_allowlist_is_unaffected(self):
        n = self.filed(f"`{self.GATE}`")
        self.assertEqual(self.problems(n)[0], 0)                            # OpenCode roles, no opencode.json
        self.opencode([{"action": "shell", "resource": "git *", "effect": "allow"}])
        self.assertEqual(self.problems(n)[0], 0)                            # permissions with no broad deny
        self.project["roles"] = {"implementer": {"harness": "Claude Code"}}
        self.assertEqual(self.problems(n)[0], 0)                            # Claude Code with no allowed tools


if __name__ == "__main__":
    unittest.main()

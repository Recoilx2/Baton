"""No dead ends: every role (and the owner) walked through whole specs against the fake GitHub.

The walker asks `next` for each role, does exactly what the sentence says through the real commands, and fails
the moment Baton asks for something Baton then refuses, goes quiet with the spec unshipped, offers the same job
over and over, or asks the owner anything between approving the spec and the ship question.

To add a flow: describe it in a `Policy` (what the reviewer says, which files a ticket touches, where CI fails)
and write a test that calls `self.walk(policy)`. To teach the walker a new kind of job (it fails loudly, naming
the sentence, on one it doesn't know), add a row to `JOBS` (what `next` tells a role) or `IDLE` (what the
orchestrator's idle note asks for) and the method it names.
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import re
import sys
import unittest
from contextlib import redirect_stderr
from dataclasses import dataclass, field
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_scenarios import PROJECT, SIG_CC, SIG_OC, SIG_RV, SLICE, SPEC, Sim, pr_body, ticket  # noqa: E402

SECOND = "reviewer#2"
BUDGET = 80          # jobs a scenario may take before it counts as lost
SAME_JOB = 3         # the same job, to the same role, with nothing changed on the board, this many times: a loop
PROBES = 'pytest -q green 1/1'
EVIDENCE = "Ran it on my own inputs.\nRevert check: n/a (no tests changed)."


@dataclass
class Policy:
    """The choices a scenario makes for the people in it."""
    clearances: str = ""                                   # the spec's `## Owner clearances` lines
    changes: dict = field(default_factory=dict)            # head prefix -> rounds of "changes requested" before approval
    files: dict = field(default_factory=dict)              # ticket number -> files its PR changes
    deps: dict = field(default_factory=dict)               # ticket number -> the dependency its PR adds
    ci_fails_once: tuple = ()                              # head prefixes whose approved PR meets an outside CI failure
    follow_up: bool = False                                # the first batch review turns up one more ticket under the spec
    owner_words: str = "Yes, ship it"
    owner_may_be_asked: tuple = ()                         # regexes for owner lines this scenario expects (a decision ticket)
    wrong_base: tuple = ()                                 # tickets whose implementer first opens its PR into the wrong base, and hands off with a second


class Flow(Sim):
    """The walker. Subclasses are the scenarios."""
    idle = None                  # the idle notes this flow answers; None: IDLE

    def setUp(self):
        super().setUp()
        self.policy = Policy()
        self.log, self.ticks, self.recent, self.approved_at = ["the walk begins"], 0, [], None
        self.rounds, self.red, self.had_red, self.asked_to_ship, self.followed = {}, {}, set(), None, False
        self.strays, self.owner_closed = set(), []              # PRs a handoff refused, and the ones the owner then closed

    # the board ------------------------------------------------------------
    def board(self) -> str:
        rows = []
        for n, x in sorted(self.g.items.items()):
            if x["kind"] == "issue":
                rows.append(f"  #{n} {x['state']} [{', '.join(sorted(x['labels'])) or 'no labels'}] {x['title']}")
            else:
                verdicts = [c["body"].splitlines()[0] for c in x["comments"]
                            if c["body"].split("\n", 1)[0] in ("Approved", "Changes requested", "Reviewing")]
                rows.append(f"  PR #{n} {x['state']} {x['headRefName']} -> {x['baseRefName']} {verdicts[-3:]}")
        return "\n".join(rows)

    def fingerprint(self):
        return json.dumps([[n, x["state"], sorted(x.get("labels", ())), len(x["comments"]), self.g.heads.get(x.get("headRefName"))]
                           for n, x in sorted(self.g.items.items())], default=str)

    def dead_end(self, what: str):
        self.fail(f"DEAD END: {what}\nJobs so far:\n  " + "\n  ".join(self.log[-12:]) + f"\nBoard:\n{self.board()}")

    # asking and doing -------------------------------------------------------
    def run_as(self, sig, *argv, **kw):
        err = StringIO()
        try:
            with redirect_stderr(err):
                return super().run_as(sig, *argv, **kw)
        finally:
            self.last_stderr = err.getvalue()

    def ask(self, sig, role) -> tuple[str, str]:
        self.run_as(sig, "next", "--role", role)
        return self.last_output.strip(), self.last_stderr

    def do(self, sig, *argv):
        """A command the current job asked for. A refusal is a dead end: `next` offered what the contract forbids."""
        try:
            return self.run_as(sig, *argv)
        except ticket.ContractError as e:
            self.dead_end(f"`ticket.py {' '.join(argv)}` was refused while doing \"{self.log[-1]}\": {e} {(self.last_output + self.last_stderr).strip()}")

    def cc(self, *a): return self.do(SIG_CC, *a)
    def oc(self, *a): return self.do(SIG_OC, *a)
    def rv(self, *a): return self.do(SIG_RV, *a)

    def perform(self, text: str, table, who: str):
        self.log.append(f"{who}: {text[:110]}")
        for pattern, method in table:
            m = re.match(pattern, text)
            if m:
                return getattr(self, method)(**m.groupdict())
        self.fail(f"{who} was offered a job the walker doesn't know: {text!r}\nTeach it in JOBS/IDLE in tests/test_flows.py.")

    # the walk ---------------------------------------------------------------
    def walk(self, policy: Policy = None):
        self.policy = policy or self.policy
        self.start()
        for _ in range(BUDGET):
            if not self.round() and self.finished():
                return self.finish()
        self.dead_end(f"the walk didn't end within {BUDGET} jobs")

    def start(self):
        self.cc("new", "--title", "Chapters from units", "--file", self.file(self.spec_text()))

    def spec_text(self) -> str:
        return SPEC.replace("## Children", f"## Owner clearances\n{self.policy.clearances or 'Dependencies: none'}\n\n## Children")

    def finish(self):
        self.assertEqual(self.ship_pr()["state"], "MERGED")
        self.assert_clean()

    def spec(self):
        return self.g.items[1]

    def ship_pr(self):
        return next((p for p in self.g.items.values() if p["kind"] == "pr" and p["baseRefName"] == "main"
                     and p["headRefName"].startswith("spec/")), None)

    def finished(self) -> bool:
        """The spec is shipped: its ship PR merged."""
        return bool(ticket.keyword_comments(self.spec()["comments"], "Shipped"))

    def round(self) -> bool:
        """Each role in turn takes its job; True if any did. With none, the owner and the idle note are asked."""
        did, notes = False, {}
        for role, sig in (("implementer", SIG_OC), ("orchestrator", SIG_CC)):
            text, notes[role] = self.ask(sig, role)
            self.owner_asked_nothing(notes[role])
            if text:
                self.not_a_loop(role, text)
                self.perform(text, JOBS, role)
                self.simulate_github()
                did = True
        if did:
            return True
        note = notes["orchestrator"]
        self.run_as(SIG_CC, "next", "--role", "owner")
        waiting = self.last_output.strip()
        if "waits on your approval" in waiting:
            return self.owner_approves(waiting) or True
        for pattern, method in (IDLE if self.idle is None else self.idle):
            if re.search(pattern, note):
                self.not_a_loop("orchestrator", note)
                self.log.append(f"orchestrator idle: {note.strip()[:110]}")
                getattr(self, method)(note)
                self.simulate_github()
                return True
        if not self.finished():
            self.dead_end("nothing is offered to any role, nothing is in flight, and the walk isn't done. "
                          f"The orchestrator's idle note: {note.strip()!r}; the owner's: {waiting!r}")
        return False

    # assertions -------------------------------------------------------------
    def not_a_loop(self, role, text):
        self.ticks += 1
        self.recent = (self.recent + [(role, text, self.fingerprint())])[-SAME_JOB:]
        if len(self.recent) == SAME_JOB and len(set(self.recent)) == 1:
            self.dead_end(f"{role} was offered the same job {SAME_JOB} times with nothing changed on the board: {text[:120]!r}")

    def owner_asked_nothing(self, note: str = ""):
        """After the spec is approved the owner hears nothing until the ship question (or what the scenario expects)."""
        if self.approved_at is None:
            return
        self.run_as(SIG_CC, "next", "--role", "owner")
        lines = [l for l in self.last_output.strip().splitlines() if l]
        held = re.search(r"Only the owner can unblock what is left: (.*?)\.(?: Report| Report due)", note)
        lines += (held.group(1).split("; ") if held else [])
        allowed = (r"spec #\d+ is ready: PR #\d+ waits on your go-ahead", r"spec #\d+ .*\(ship PR #\d+\)",
                   r"PR #\d+ .*\(into main\)") + tuple(self.policy.owner_may_be_asked)
        for line in lines:
            if not any(re.match(p, line) for p in allowed):
                self.dead_end(f"the owner is asked something before the ship question: {line!r}")

    def simulate_github(self):
        """What GitHub does between the agents' steps: the PR's changed files, and CI passing after a re-run."""
        g = self.g
        for p in g.items.values():
            if p["kind"] == "pr" and p["state"] == "OPEN":
                p["files"] = self.files_of(p)
        for pr, head in list(self.red.items()):
            if any(r in g.reruns for r in [str(run["id"]) for run in g.runs[head]]):
                g.checks[pr] = [{"name": "verify", "bucket": "pass"}]
                g.runs[head] = [{**run, "conclusion": "success"} for run in g.runs[head]]
                del self.red[pr]

    def files_of(self, pr: dict) -> list[str]:
        """A ticket PR changes what its ticket's policy says; a batch or ship PR, whatever landed on its branch."""
        refs = ticket.closing_refs(pr["body"])
        if refs:
            return sorted({f for n in refs for f in self.policy.files.get(n, [])})
        landed = lambda branch: {f for q in self.g.items.values() if q["kind"] == "pr" and q["state"] == "MERGED"
                                 and q["baseRefName"] == branch for f in [*q.get("files", []), *landed(q["headRefName"])]}
        return sorted(landed(pr["headRefName"]))

    # ticket PRs ---------------------------------------------------------------
    def pr_of(self, n: int):
        return next((p["number"] for p in self.g.items.values() if p["kind"] == "pr" and p["state"] == "OPEN"
                     and p["number"] not in self.strays and n in ticket.closing_refs(p["body"])), None)

    def first_pr_into_the_wrong_base(self, n: int) -> int:
        """bt-implement with a slip: the PR goes into the spec's branch, not the ticket's own base, and `handoff` refuses it.
        The implementer then opens the right one from the same branch. Returns the right PR."""
        self.oc("claim", str(n))
        base = re.search(r"^Base: (\S+)", self.last_output, re.M).group(1)
        branch = self.branch_of(n)
        self.oc("worktree", branch, "--create", "--base", base)
        self.g.commit(branch, base)
        stray = self.g.open_pr(f"{branch}: change", pr_body(n, 1), branch, self.integration())
        self.strays.add(stray)
        with self.assertRaises(ticket.ContractError):
            self.run_as(SIG_OC, "handoff", str(n), "--file", self.file(self.done(stray)))
        return self.g.open_pr(f"{branch}: change", pr_body(n, 1), branch, base)

    def decorate(self, pr: int, n: int):
        """The dependency a ticket's PR adds is listed under its `## Dependencies`, as bt-pr says."""
        dep = self.policy.deps.get(n)
        if dep:
            self.g.items[pr]["body"] = self.g.items[pr]["body"].replace(
                "\n\n— ", f"\n\n## Dependencies\n- {dep} — https://registry.npmjs.org/{dep}\n\n— ")
        self.g.items[pr]["files"] = self.files_of(self.g.items[pr])

    def build_ticket(self, n: int) -> int:
        """bt-implement: claim, build on the ticket's branch, open the PR, record verify, hand off. A second time
        (changes were requested) it pushes to the open PR and hands off again."""
        pr = self.pr_of(n)
        if pr is None:
            slip = n in self.policy.wrong_base and not self.strays
            pr = self.first_pr_into_the_wrong_base(n) if slip else self.claim_and_pr(n, handoff_now=False)
            self.decorate(pr, n)
        else:
            self.oc("claim", str(n))
            self.g.commit(self.branch_of(n))
        self.oc("handoff", str(n), "--file", self.file(self.done(pr)))
        return pr

    # jobs, in the words of nextjob.py --------------------------------------------
    def housekeeping(self):
        self.cc("housekeep")

    def promote(self, n):
        self.cc("check", n, "--promote")

    def break_down(self, spec):
        self.cc("new", "--title", "Cut chapters", "--file", self.file(SLICE.replace("#10", f"#{spec}")), "--parent", spec)
        self.cc("new", "--title", "Delete phase-size rules", "--parent", spec, "--blocked-by", str(self.g.next - 1),
                "--file", self.file(SLICE.replace("#10", f"#{spec}").replace("Blocked by: none", f"Blocked by: #{self.g.next - 1}")))

    def review_breakdown(self, spec):
        self.cc("breakdown", spec, "approve", "--file", self.file("approve: scope, order and size are right"))

    def start_batch(self, tickets, spec):
        self.cc("batch", "start", "--tickets", tickets, "--spec", spec)

    def build(self, n):
        self.build_ticket(int(n))

    def run_batch(self, spec):
        """bt-implement-spec: build what `batch next` lists, merge each into the batch, then report."""
        for _ in range(20):
            self.oc("batch", "next", spec)
            frontier = re.findall(r"^#(\d+) ", self.last_output, re.M)
            if not frontier:
                break
            for n in frontier:
                self.oc("merge", str(self.build_ticket(int(n))), "--batch")
        self.oc("note", spec, "--keyword", "Batch report", "--file", self.file("Landed what could be built."))

    def merge_into_batch(self, pr):
        self.oc("merge", pr, "--batch")

    def end_batch(self, spec, tickets):
        self.cc("batch", "end", "--tickets", tickets, "--spec", spec, "--probes", PROBES)

    def merge(self, pr):
        self.cc("merge", pr)

    def review(self, pr):
        """bt-code-review in a fresh reviewer: its verdict (the orchestrator files a fix for any findings, see `file_fix`)."""
        n, head = int(pr), self.g.items[int(pr)]["headRefName"]
        key = next((k for k in self.policy.changes if head.startswith(k)), None)
        self.rounds[n] = self.rounds.get(n, 0) + 1
        self.rv("review", pr, "start")
        if key and self.rounds[n] <= self.policy.changes[key]:
            self.rv("review", pr, "changes", "--file", self.file(f"- Important: round {self.rounds[n]} finding (cite the spec)."))
            return
        sha = self.head_of(n)
        if self.policy.follow_up and head.startswith("batch/") and not self.followed:
            self.followed = True
            self.cc("new", "--title", "Follow-up", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.rv("review", pr, "approved", "--head", sha, "--file", self.file(EVIDENCE))
        if "roles" in self.project and ticket.pr_kind(head).second:
            self.run_as(SECOND, "review", pr, "approved", "--second", "--head", sha, "--file", self.file(EVIDENCE))
        if any(head.startswith(k) for k in self.policy.ci_fails_once) and n not in self.had_red:
            self.had_red.add(n)
            self.g.checks[n] = [{"name": "verify", "bucket": "fail"}]
            self.g.runs[sha] = [{"id": 100 + n, "name": "verify", "status": "completed", "conclusion": "failure"}]
            self.red[n] = sha

    def file_fix(self, pr):
        """The orchestrator turns a PR's findings into one fix ticket under the spec, and promotes it."""
        self.cc("new", "--title", "Fix from review", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1", "--from", pr)
        self.cc("check", str(max(self.g.items)), "--promote")

    def ship(self, spec):
        """bt-ship: the PR from the integration branch to main, with the dependencies it brings."""
        deps = "".join(f"- {d} — https://registry.npmjs.org/{d}\n" for d in sorted(set(self.policy.deps.values())))
        body = pr_body(None, int(spec), SIG_CC)
        if deps:
            body = body.replace("\n\n— ", f"\n\n## Dependencies\n{deps}\n— ", 1)
        pr = self.g.open_pr("spec/1: chapters", body, self.integration(), "main")
        self.g.items[pr]["files"] = self.files_of(self.g.items[pr])

    def integration(self) -> str:
        return ticket.integration_branch(self.spec()["comments"])

    def close_out(self, spec):
        self.cc("note", spec, "--keyword", "Cleanup", "--file", self.file("none found"))

    def retro(self, spec):
        self.cc("note", spec, "--keyword", "Retro", "--file", self.file("Retro done."))

    def survey(self):
        self.cc("note", "1", "--keyword", "Survey", "--file", self.file("Survey done."))

    def report(self, *_):
        self.cc("report")
        self.cc("note", "1", "--keyword", "Report", "--file", self.file("Report."))

    def relay(self):
        pass                                            # the relay runs the implementer, which the walker plays anyway

    # idle notes: what the orchestrator is told when it has no job -----------------
    def ask_owner_to_ship(self, note):
        spec, pr = (int(x) for x in re.search(r"Spec #(\d+) is ready to ship \(PR #(\d+)\)", note).groups())
        uncleared = re.search(r"also brings ([^,]*(?:, [^,]*)*), which the spec", note)
        self.asked_to_ship = uncleared.group(1) if uncleared else ""
        self.cc("merge", str(pr), "--owner-go-ahead", self.policy.owner_words)

    def rerun(self, note):
        for pr in re.findall(r"PR #(\d+)", note.split("CI is red on approved", 1)[1].split(":")[0]):
            self.cc("rerun", pr)

    def owner_closes(self, note):
        """The owner closes each PR the idle note lists as only theirs to close."""
        items = re.search(r"unblock what is left: (.*?)\.(?: Report| Report due)", note).group(1).split("; ")
        for item in items:
            if "only you can close it" in item:
                pr = int(re.match(r"PR #(\d+)", item).group(1))
                self.g.items[pr]["state"] = "CLOSED"
                self.g.raw_comment(pr, "Closed by the owner.")
                self.owner_closed.append(pr)

    def owner_approves(self, waiting):
        self.cc("approve-spec", "1", "--owner", "Yes, build it")
        self.approved_at = self.ticks


# what `next` says -> what the walker does. First match wins.
JOBS = [
    (r"Housekeeping due", "housekeeping"),
    (r"End batch on spec #(?P<spec>\d+): `ticket\.py batch end --tickets (?P<tickets>[\d,]+) ", "end_batch"),
    (r"Merge PR #(?P<pr>\d+) into batch/", "merge_into_batch"),
    (r"Merge PR #(?P<pr>\d+):", "merge"),
    (r"File the fix for PR #(?P<pr>\d+) ", "file_fix"),
    (r"Review PR #(?P<pr>\d+) ", "review"),
    (r"Review ship PR #(?P<pr>\d+) of spec", "review"),
    (r"Promote #(?P<n>\d+):", "promote"),
    (r"Break down spec #(?P<spec>\d+) ", "break_down"),
    (r"Review the breakdown of spec #(?P<spec>\d+) ", "review_breakdown"),
    (r"Start the batch on spec #(?P<spec>\d+) .*`ticket\.py batch start --tickets (?P<tickets>[\d,]+) --spec", "start_batch"),
    (r"(?:Dispatch|Run) the batch on spec #(?P<spec>\d+) ", "run_batch"),
    (r"Build #(?P<n>\d+) ", "build"),
    (r"Resume #(?P<n>\d+) ", "build"),
    (r"Ship spec #(?P<spec>\d+) ", "ship"),
    (r"Close out the final review of spec #(?P<spec>\d+)", "close_out"),
    (r"Retro due on spec #(?P<spec>\d+)", "retro"),
    (r"Checkpoint due", "report"),
    (r"Architecture survey due", "survey"),
    (r"Start the implementer relay", "relay"),
]
IDLE = [
    (r"CI is red on approved .*`ticket\.py rerun <pr>`", "rerun"),
    (r"Spec #\d+ is ready to ship \(PR #\d+\)", "ask_owner_to_ship"),
    (r"Report due: ", "report"),
    (r"Only the owner can unblock what is left: .*only you can close it", "owner_closes"),
]



class Specs(Flow):
    def test_two_tickets_one_blocked_by_the_other_through_ship(self):
        self.walk()
        self.assertEqual(self.asked_to_ship, "", "nothing was left for the owner to clear")

    def test_a_follow_up_ticket_is_built_and_reviewed_with_changes_requested_once(self):
        self.walk(Policy(follow_up=True, changes={"ticket/": 1}))
        self.assertEqual(sorted(self.rounds.values()), [1, 1, 2], "the batch PR and the ship PR once, the follow-up's PR twice")

    def test_a_finding_on_the_batch_pr_is_filed_as_a_fix_that_joins_the_batch(self):
        self.walk(Policy(changes={"batch/": 1}))
        fix = next(n for n, x in self.g.items.items() if x["kind"] == "issue" and x["title"] == "Fix from review")
        self.assertEqual(self.g.items[fix]["state"], "CLOSED", "built into the batch and shipped with it")
        self.assertEqual(sorted(self.rounds.values()), [1, 2], "the ship PR once, the batch PR twice")

    def test_a_fix_for_the_batch_pr_that_adds_a_dependency_lets_the_batch_pr_merge(self):
        self.walk(Policy(changes={"batch/": 1}, files={7: ["package.json"]}, deps={7: "gadget"},
                         clearances="Dependencies: gadget\nPaths: none"))
        self.assertEqual(self.asked_to_ship, "")

    def test_an_important_finding_on_the_ship_pr_is_fixed_before_the_ship_merges(self):
        self.walk(Policy(changes={"spec/": 1}))
        fix = next(n for n, x in self.g.items.items() if x["kind"] == "issue" and x["title"] == "Fix from review")
        self.assertEqual(self.g.items[fix]["state"], "CLOSED", "built into the spec's branch before the ship merged")
        self.assertEqual(self.rounds[self.ship_pr()["number"]], 2, "reviewed again only once the fix had moved the head")

    def test_a_ci_failure_outside_the_code_is_re_run_and_the_pr_merges(self):
        self.walk(Policy(ci_fails_once=("batch/",)))
        self.assertEqual(self.g.reruns, ["106"], "the failed run of the batch PR was run again, once")

    def test_a_ci_failure_outside_the_code_on_the_ship_pr_is_re_run_and_the_spec_ships(self):
        self.walk(Policy(ci_fails_once=("spec/",)))

    def test_a_second_reviewer_is_asked_for_on_the_batch_and_ship_prs(self):
        self.project = dict(PROJECT, roles={"reviewer2": {"model": "other family"}})
        self.walk()
        seconds = [p["number"] for p in self.g.items.values() if p["kind"] == "pr"
                   and any("Role: reviewer2" in c["body"] for c in p["comments"])]
        self.assertEqual(len(seconds), 2, "the batch PR and the ship PR each got a second approval")


    def test_a_pr_opened_into_the_wrong_base_and_replaced_is_closed_by_the_owner_and_the_spec_ships(self):
        self.walk(Policy(wrong_base=(2,), owner_may_be_asked=(r"PR #\d+ .*only you can close it",)))
        self.assertEqual(self.owner_closed, sorted(self.strays), "the owner was asked to close the refused PR, and nothing else")
        self.assertEqual(self.asked_to_ship, "")


class OwnerClearances(Flow):
    """What the spec's `## Owner clearances` cover is settled at planning; the rest is listed in the ship question."""

    def setUp(self):
        super().setUp()
        self.project = dict(PROJECT, owner_review_paths=["src/**"])

    def test_an_owner_review_file_cleared_at_planning_merges_without_asking_the_owner(self):
        self.walk(Policy(files={2: ["src/engine.py"]}, clearances="Dependencies: none\nPaths: src/**"))
        self.assertEqual(self.asked_to_ship, "")

    def test_an_owner_review_file_not_cleared_is_listed_in_the_ship_question(self):
        self.walk(Policy(files={2: ["src/engine.py"]}))
        self.assertEqual(self.asked_to_ship, "owner-review files src/engine.py")

    def test_a_dependency_cleared_at_planning_merges_without_asking_the_owner(self):
        self.walk(Policy(files={2: ["package.json"]}, deps={2: "widget"},
                         clearances="Dependencies: widget\nPaths: none"))
        self.assertEqual(self.asked_to_ship, "")



class SetupPr(Flow):
    """A MINOR setup/sync PR the orchestrator opened: no spec, no ticket, into main. A fresh reviewer's verdict, then
    the orchestrator merges it without the owner."""
    idle = []
    versions = ("9.8", "9.9")
    fixes = ""                   # what the PR body says it fixes

    def start(self):
        old, new = self.versions
        head = f"setup/sync-{new}"
        self.g.commit(head)
        self.g.contract_versions = {"main": old, head: new}
        self.pr = self.g.open_pr(f"Sync Baton contract {new}", f"Syncs {old} to {new}{self.fixes}.\n\n\u2014 {ticket.identity_of(SIG_CC) or SIG_CC}",
                                 head, "main")

    def finished(self) -> bool:
        return self.g.items[self.pr]["state"] == "MERGED"

    def finish(self):
        self.assertTrue(self.finished())

    def test_a_fresh_reviewers_verdict_is_asked_for_and_the_pr_merges(self):
        self.walk()


class SetupPrFixingABatonFault(SetupPr):
    """The sync closes a Baton fault. The fault has no status and never goes through a review, but the PR does."""
    test_a_fresh_reviewers_verdict_is_asked_for_and_the_pr_merges = None

    def start(self):
        self.cc("new", "--title", "A Baton fault", "--file", self.file(SLICE.replace("Part of: #10", "Part of: none")), "--label", "baton")
        self.fixes = f" (fixes #{max(self.g.items)})"
        super().start()

    def test_the_pr_is_reviewed_and_merged_though_it_closes_a_fault(self):
        self.walk()


class StandingShipPr(SetupPr):
    """The Small fixes spec ships through a PR of its own, which is reviewed, closed out and then the owner's like any ship."""
    idle = [(r"Only the owner can unblock what is left: .*PR #\d+ [^;]*\(into main\)", "owner_go_ahead")]
    test_a_fresh_reviewers_verdict_is_asked_for_and_the_pr_merges = None

    def setUp(self):
        super().setUp()
        self.project = dict(PROJECT, small_fixes_spec=1)

    def start(self):
        self.cc("new", "--title", "Small fixes", "--file", self.file(SPEC))
        self.cc("integration", "--spec", "1")
        self.g.commit(self.integration())
        self.pr = self.g.open_pr("spec/1: small fixes", pr_body(None, 1, SIG_CC), self.integration(), "main")

    def owner_go_ahead(self, note):
        self.cc("merge", str(self.pr), "--owner-go-ahead", self.policy.owner_words)

    def test_the_ship_pr_gets_its_review_and_cleanup_and_waits_for_the_owner(self):
        self.walk()
        self.assertTrue(ticket.keyword_comments(self.g.items[1]["comments"], "Cleanup"))


class SetupPrOwnerWords(SetupPr):
    """A MAJOR sync is reviewed like any, then the idle note names the PR as the owner's; their words, recorded by the
    orchestrator, are accepted."""
    versions = ("9.8", "10.0")
    idle = [(r"Only the owner can unblock what is left: .*PR #\d+ [^;]*\(into main\)", "owner_words_on_the_setup_pr")]

    def owner_words_on_the_setup_pr(self, note):
        pr = int(re.search(r"PR #(\d+) [^;]*\(into main\)", note).group(1))
        self.cc("review", str(pr), "approved", "--head", self.head_of(pr), "--owner", self.policy.owner_words,
                "--file", self.file("The owner said so in chat."))
        self.cc("merge", str(pr), "--owner-go-ahead", self.policy.owner_words)

    def test_the_owners_words_recorded_by_the_orchestrator_merge_it(self):
        self.walk(Policy(owner_words="Yes, merge the sync"))
        self.assertIn('Owner: "Yes, merge the sync"', self.g.items[self.pr]["comments"][-1]["body"])

    test_a_fresh_reviewers_verdict_is_asked_for_and_the_pr_merges = None


class TheWalkerItself(Flow):
    """Each guard fails when it should: a walker that can't fail proves nothing."""

    def test_a_job_it_does_not_know_fails_naming_it(self):
        with self.assertRaisesRegex(AssertionError, "Frobnicate #9"):
            self.perform("Frobnicate #9 now.", JOBS, "implementer")

    def test_a_quiet_board_with_the_spec_unshipped_is_a_stall(self):
        self.start()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.ask = lambda sig, role: ("", "Nothing for the orchestrator. Nothing is left.")
        with self.assertRaisesRegex(AssertionError, "nothing is offered to any role"):
            self.round()

    def test_the_same_job_again_with_nothing_changed_is_a_loop(self):
        for _ in range(SAME_JOB - 1):
            self.not_a_loop("orchestrator", "Merge PR #3: again")
        with self.assertRaisesRegex(AssertionError, "same job"):
            self.not_a_loop("orchestrator", "Merge PR #3: again")

    def test_asking_the_owner_between_the_approval_and_the_ship_is_a_dead_end(self):
        self.start()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.approved_at = 0
        with self.assertRaisesRegex(AssertionError, "owner is asked something"):
            self.owner_asked_nothing("Only the owner can unblock what is left: #5 Cut chapters (needs-info). Report and stop.")
        self.owner_asked_nothing("Only the owner can unblock what is left: PR #7 Chapters (into main). Report and stop.")



if __name__ == "__main__":
    unittest.main()

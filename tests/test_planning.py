"""What must happen is enforced by ticket.py, as a refusal or a `next` step.

The owner's approval of a spec, the breakdown reviewer's verdict (two rounds, then the owner), `next`
walking a spec from unapproved to shipped (derived from GitHub only), the session-start briefing,
`merge` posting `Shipped`, and `housekeep`."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import shutil
import sys
import textwrap
import time
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import SIG_CC, SIG_OC, SLICE, ticket  # noqa: E402
from test_scenarios import DECISION, PROJECT, SPEC, SPEC_BRANCH, FakeGitHubRunner, Sim, pr_body  # noqa: E402

session = sys.modules["ticketlib.session"]
AGENTS = Path(__file__).resolve().parents[1] / "template" / "tools" / "agents"
NOTIFY = dict(PROJECT, notify_command="notify-test {message}")


class Planning(Sim):
    """A spec with two tickets filed, not promoted: the state `bt-to-tickets` leaves behind."""

    def setUp(self):
        super().setUp()
        self.project = NOTIFY

    def spec(self):
        self.cc("new", "--title", "Chapters from units", "--file", self.file(SPEC))

    def tickets(self, blocked_two=True):
        self.cc("new", "--title", "Cut chapters", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        body = SLICE.replace("#10", "#1").replace("Blocked by: none", "Blocked by: #2" if blocked_two else "Blocked by: none")
        self.cc("new", "--title", "Delete phase-size rules", "--file", self.file(body), "--parent", "1",
                *(["--blocked-by", "2"] if blocked_two else []))

    def err_of(self, role="orchestrator", sig=SIG_CC):
        err = StringIO()
        with redirect_stderr(err):
            self.run_as(sig, "next", "--role", role)
        return self.last_output.strip(), err.getvalue()

    def job(self):
        return self.err_of()[0]

    def verdict(self, which="approve", *extra):
        self.cc("breakdown", "1", which, "--file", self.file(f"{which}: scope, order and size.\nInterpretations: none"), *extra)

    def notes(self, kw, n=1):
        return ticket.keyword_comments(self.g.items[n]["comments"], kw)

    def land(self, n):
        pr = self.claim_and_pr(n)
        self.approve(pr)
        self.cc("merge", str(pr))


class SpecApproval(Planning):
    def test_integration_refuses_without_the_owners_approval(self):
        self.spec()
        with self.assertRaisesRegex(ticket.ContractError, r"no recorded approval.*approve-spec 1 --owner"):
            self.cc("integration", "--spec", "1")
        self.assertNotIn(SPEC_BRANCH, self.g.branches)
        self.cc("approve-spec", "1", "--owner", "Yes, build it")
        self.cc("integration", "--spec", "1")
        self.assertIn(SPEC_BRANCH, self.g.branches)

    def test_a_ticket_of_a_spec_in_its_breakdown_is_not_sent_to_a_template_fix_that_would_promote_it(self):
        self.spec()
        self.cc("approve-spec", "1", "--owner", "go")
        self.tickets(blocked_two=False)
        self.g.items[2]["body"] = self.g.items[2]["body"].replace("## Verify", "## Check")      # a ticket the template rejects
        self.g.raw_comment(2, "Note\n\nunrelated activity")           # the tracker copy re-reads the ticket
        self.housekeep()
        self.assertNotIn("check 2 --promote", self.job(), "the lint's fix ends in the command that would promote it")
        self.assertEqual(self.status(2), [])

    def test_promote_refuses_a_spec_ticket_until_approved_but_not_decisions_or_loose_tickets(self):
        self.spec()
        self.tickets()
        with self.assertRaisesRegex(ticket.ContractError, "no recorded approval"):
            self.cc("check", "2", "--promote")
        self.assertEqual(self.status(2), [])
        self.cc("new", "--title", "Weight field", "--file", self.file(DECISION), "--parent", "1")
        self.cc("check", "4", "--promote")                                 # a decision only waits on the owner
        self.assertEqual(self.status(4), ["needs-info"])
        self.cc("approve-spec", "1", "--owner", "go")
        self.cc("check", "2", "--promote")
        self.assertEqual(self.status(2), ["ready-for-agent"])

    def test_a_ticket_under_a_spec_closed_without_approval_is_never_promoted(self):
        self.spec()
        self.tickets(blocked_two=False)
        self.g.items[1]["state"] = "CLOSED"                               # the owner closed the spec; nothing approved it
        with self.assertRaisesRegex(ticket.ContractError, "no recorded approval"):
            self.cc("check", "2", "--promote")
        self.assertEqual(self.status(2), [])
        self.assertFalse(self.job().startswith("Promote"))

    def test_batch_start_refuses_without_approval_and_writes_nothing(self):
        self.spec()
        self.tickets(blocked_two=False)
        with self.assertRaisesRegex(ticket.ContractError, "no recorded approval"):
            self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")
        self.assertEqual([b for b in self.g.branches if b != "main"], [])
        self.assertEqual((self.status(2), self.status(3)), ([], []))

    def test_the_standing_small_fixes_spec_needs_no_approval(self):
        self.project = dict(NOTIFY, small_fixes_spec=1)
        self.spec()
        self.cc("integration", "--spec", "1")
        self.assertIn(SPEC_BRANCH, self.g.branches)
        self.tickets(blocked_two=False)
        self.cc("check", "2", "--promote")
        with self.assertRaisesRegex(ticket.ContractError, "standing Small fixes spec"):
            self.cc("approve-spec", "1", "--owner", "go")

    def test_approve_spec_records_the_owners_words_once(self):
        self.spec()
        with self.assertRaisesRegex(ticket.ContractError, "Only the orchestrator"):
            self.oc("approve-spec", "1", "--owner", "go")
        with self.assertRaisesRegex(ticket.ContractError, "exactly one way"):
            self.cc("approve-spec", "1")
        with self.assertRaisesRegex(ticket.ContractError, "actual words"):
            self.cc("approve-spec", "1", "--owner", "  ")
        self.cc("approve-spec", "1", "--owner", "Yes, build it")
        note = self.notes("Spec approved")[0]["body"]
        self.assertIn('Owner: "Yes, build it"', note)
        self.cc("approve-spec", "1", "--owner", "again")
        self.assertIn("already approved", self.last_output)
        self.assertEqual(len(self.notes("Spec approved")), 1)

    def test_the_approval_note_is_reserved(self):
        self.spec()
        for kw in ("Spec approved", "Breakdown review"):
            with self.assertRaisesRegex(ticket.ContractError, "written only by its own ticket.py command"):
                self.cc("note", "1", "--keyword", kw, "--file", self.file("approved"))

    def test_approve_spec_accepts_the_owners_own_comment_and_never_an_agents(self):
        self.spec()
        self.cc("note", "1", "--keyword", "Note", "--file", self.file("Please approve."))
        agent_url = self.g.items[1]["comments"][-1]["url"]
        with self.assertRaisesRegex(ticket.ContractError, "owner's own"):
            self.cc("approve-spec", "1", "--answer", agent_url)
        self.g.raw_comment(1, "Approved, go.")                        # unsigned, after the agent's note: the owner's
        owner = self.g.items[1]["comments"][-1]["url"]
        self.cc("approve-spec", "1", "--answer", owner)
        self.assertIn(f"Answer: {owner}", self.notes("Spec approved")[0]["body"])

    def test_an_implementers_note_with_the_same_words_is_no_approval(self):
        self.spec()
        self.g.raw_comment(1, ticket.format_comment("Spec approved", 'Owner: "go"', SIG_OC))
        with self.assertRaisesRegex(ticket.ContractError, "no recorded approval"):
            self.cc("integration", "--spec", "1")

    def test_approve_spec_refuses_what_is_not_an_open_spec(self):
        self.spec()
        self.tickets()
        with self.assertRaisesRegex(ticket.ContractError, "isn't a spec"):
            self.cc("approve-spec", "2", "--owner", "go")
        self.g.items[1]["state"] = "CLOSED"
        with self.assertRaisesRegex(ticket.ContractError, "closed"):
            self.cc("approve-spec", "1", "--owner", "go")


class BreakdownVerdict(Planning):
    def setUp(self):
        super().setUp()
        self.spec()
        self.cc("approve-spec", "1", "--owner", "go")
        self.tickets(blocked_two=False)
        self.housekeep()

    def test_batch_start_refuses_without_an_approving_verdict(self):
        with self.assertRaisesRegex(ticket.ContractError, r"breakdown isn't approved.*breakdown 1 approve\|changes"):
            self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")
        self.assertEqual((self.status(2), self.status(3)), ([], []), "nothing was written")
        self.verdict("changes")
        with self.assertRaisesRegex(ticket.ContractError, r"asked for changes \(round 1 of 2\)"):
            self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")

    def test_the_verdict_names_the_tickets_it_covers_and_batch_start_needs_all_of_them(self):
        self.verdict("approve", "--tickets", "2")
        note = self.notes("Breakdown review")[0]["body"]
        self.assertIn("Verdict: approve", note)
        self.assertIn("Tickets: #2", note)
        with self.assertRaisesRegex(ticket.ContractError, "doesn't cover #3"):
            self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")
        self.cc("batch", "start", "--tickets", "2", "--spec", "1")

    def test_by_default_a_verdict_covers_every_open_ticket_under_the_spec(self):
        self.verdict("approve")
        self.assertIn("Tickets: #2, #3", self.notes("Breakdown review")[0]["body"])
        self.assertIn("Round: 1", self.notes("Breakdown review")[0]["body"])

    def test_a_ticket_filed_after_the_verdict_is_not_covered(self):
        self.verdict("approve")
        self.cc("new", "--title", "Late", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        with self.assertRaisesRegex(ticket.ContractError, "doesn't cover #4"):
            self.cc("batch", "start", "--tickets", "2,3,4", "--spec", "1")

    def test_the_default_ticket_list_is_read_from_github_not_a_stale_copy(self):
        other = self.stale_copy()                       # taken before ticket 4 was filed
        self.cc("new", "--title", "Late", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.run_stale(other, SIG_CC, "breakdown", "1", "approve", "--file", self.file("approve: fine"))
        self.assertIn("Tickets: #2, #3, #4", self.notes("Breakdown review")[0]["body"])

    def test_a_later_changes_verdict_withdraws_the_approval(self):
        self.verdict("approve")
        self.verdict("changes")
        with self.assertRaisesRegex(ticket.ContractError, "asked for changes"):
            self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")

    def test_approve_refuses_an_unbatchable_breakdown(self):
        touching = SLICE.replace("#10", "#1").replace("## Verify", "## Touches\nplanner\n\n## Verify")
        self.cc("new", "--title", "One", "--file", self.file(touching), "--parent", "1")
        self.cc("new", "--title", "Two", "--file", self.file(touching), "--parent", "1")
        with self.assertRaisesRegex(ticket.ContractError, "Can't approve this breakdown yet.*#4 and #5.*blocking edge"):
            self.verdict("approve", "--tickets", "4,5")
        self.assertEqual(self.notes("Breakdown review"), [])

    def test_approve_needs_tickets_and_only_the_orchestrator_records_it(self):
        with self.assertRaisesRegex(ticket.ContractError, "Only the orchestrator"):
            self.oc("breakdown", "1", "approve", "--file", self.file("ok"))
        with self.assertRaisesRegex(ticket.ContractError, "aren't open tickets under spec #1"):
            self.verdict("approve", "--tickets", "9")
        with self.assertRaisesRegex(ticket.ContractError, "--file with the reviewer's findings"):
            self.cc("breakdown", "1", "approve", "--file", self.file("  "))

    def test_the_breakdown_needs_the_spec_approved_first(self):
        self.cc("new", "--title", "Other spec", "--file", self.file(SPEC))
        with self.assertRaisesRegex(ticket.ContractError, "no recorded approval"):
            self.cc("breakdown", "4", "approve", "--file", self.file("ok"))

    def test_two_rounds_of_changes_then_the_owner_decides_and_is_notified(self):
        self.verdict("changes")
        self.assertEqual(self.g.notifications, [])
        self.verdict("changes")
        self.assertEqual(len(self.g.notifications), 1)
        self.assertIn("waits on you", self.g.notifications[0])
        self.assertIn("nothing is published", self.last_output)
        with self.assertRaisesRegex(ticket.ContractError, r"no third round.*--owner"):
            self.verdict("approve")
        with self.assertRaisesRegex(ticket.ContractError, "no third round"):
            self.verdict("changes")
        self.assertEqual(len(self.notes("Breakdown review")), 2)

    def test_the_owners_ruling_after_two_rounds_approves_and_resets_the_count(self):
        self.verdict("changes")
        self.verdict("changes")
        self.verdict("approve", "--owner", "Fine as it is")
        note = self.notes("Breakdown review")[-1]["body"]
        self.assertIn('Owner: "Fine as it is"', note)
        self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")
        self.assertTrue(self.last_output.startswith("batch/1-"))

    def test_the_owner_can_send_it_back_for_two_fresh_rounds(self):
        self.verdict("changes")
        self.verdict("changes")
        self.verdict("changes", "--owner", "Split #3 first")
        self.verdict("changes")
        self.assertEqual(self.job().split(":")[0], "Revise the breakdown of spec #1")


class BatchStart(Planning):
    def setUp(self):
        super().setUp()
        self.spec()
        self.cc("approve-spec", "1", "--owner", "go")
        self.tickets()
        self.verdict("approve")

    def test_batch_start_makes_the_branch_promotes_the_tickets_and_tells_the_owner(self):
        self.assertNotIn(SPEC_BRANCH, self.g.branches)
        self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")
        target = self.last_output.strip()
        self.assertIn(SPEC_BRANCH, self.g.branches)
        self.assertEqual(ticket.integration_branch(self.g.items[1]["comments"]), SPEC_BRANCH)
        self.assertEqual((self.status(2), self.status(3)), (["ready-for-agent"], ["ready-for-agent"]))
        self.assertTrue(target.startswith("batch/1-") and target in self.g.branches)
        report = ticket.keyword_comments(self.g.items[1]["comments"], "Report")[-1]["body"]
        self.assertIn(f"Batch started on {target}: #2, #3", report)
        self.assertEqual(len(self.g.notifications), 1)
        self.assertRegex(self.g.notifications[0], r"spec #1 .* is split into 2 pieces .*nothing needs you until it is ready to ship")

    def test_a_ticket_that_fails_its_check_stops_everything_before_any_write(self):
        self.g.items[3]["body"] = self.g.items[3]["body"].replace("## Verify", "## Verify (gone)")
        with self.assertRaisesRegex(ticket.ContractError, "isn't batch-ready"):
            self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")
        self.assertNotIn(SPEC_BRANCH, self.g.branches)
        self.assertEqual(self.status(2), [])
        self.assertEqual(self.g.notifications, [])

    def test_two_unblocked_tickets_on_the_same_files_stop_the_batch(self):
        for n in (2, 3):                                # the verdict was given while #3 waited on #2
            self.g.items[n]["body"] = self.g.items[n]["body"].replace("## Verify", "## Touches\nplanner\n\n## Verify")
        self.g.items[3]["body"] = self.g.items[3]["body"].replace("Blocked by: #2", "Blocked by: none")
        with self.assertRaisesRegex(ticket.ContractError, "#2 and #3 are both unblocked and both touch planner"):
            self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")
        self.assertNotIn(SPEC_BRANCH, self.g.branches)

    def test_only_a_new_or_ready_ticket_starts_in_a_batch(self):
        self.g.raw_label(3, "needs-info")
        with self.assertRaisesRegex(ticket.ContractError, "#3 is 'needs-info'"):
            self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")


class NextWalksASpec(Planning):
    """`next` names the job for each stage of a spec, read from GitHub only: a restarted session resumes there."""

    def setUp(self):
        super().setUp()
        self.fresh = False

    def test_from_unapproved_to_shipped(self):
        self.spec()
        self.housekeep()
        out, err = self.err_of()
        self.assertEqual(out, "")
        self.assertIn("Only the owner can unblock what is left: spec #1 Chapters from units (approval)", err)
        self.run_as(SIG_CC, "next", "--role", "owner")
        self.assertEqual(self.last_output.strip(), "spec #1 waits on your approval: Chapters from units")

        self.cc("approve-spec", "1", "--owner", "Yes")
        job = self.job()
        self.assertTrue(job.startswith("Break down spec #1 (Chapters from units): run bt-to-tickets"), job)
        self.assertIn("ticket.py breakdown 1 approve|changes --file", job)

        self.tickets()
        job = self.job()
        self.assertTrue(job.startswith("Review the breakdown of spec #1"), job)
        self.assertIn("#2, #3", job)
        self.assertIn("bt-to-tickets", job)

        self.verdict("changes")
        job = self.job()
        self.assertTrue(job.startswith("Revise the breakdown of spec #1: the reviewer asked for changes (round 1 of 2"), job)

        self.verdict("approve")
        job = self.job()
        self.assertTrue(job.startswith("Start the batch on spec #1"), job)
        self.assertIn("`ticket.py batch start --tickets 2,3 --spec 1`", job)

        self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")
        target = self.last_output.strip()
        self.assertTrue(self.job().startswith("Dispatch the batch on spec #1"), "one harness: a sub-agent runs the batch")
        pr = self.claim_and_pr(2)
        self.oc("merge", str(pr), "--batch")
        pr3 = self.claim_and_pr(3)
        self.oc("merge", str(pr3), "--batch")
        self.assertEqual(self.job(), "", "every ticket landed, but the batch isn't ended: nothing to ship yet")
        self.oc("note", "1", "--keyword", "Batch report", "--file", self.file("Landed 2 and 3."))
        self.assertTrue(self.job().startswith("End batch on spec #1"))
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 2/2")
        bpr = max(n for n, x in self.g.items.items() if x["kind"] == "pr")
        self.housekeep()
        self.assertTrue(self.job().startswith(f"Review PR #{bpr} "), "the batch PR is reviewed before the spec can ship")
        self.approve(bpr)
        self.cc("merge", str(bpr))
        self.housekeep()

        job = self.job()
        self.assertTrue(job.startswith("Ship spec #1 (Chapters from units): every ticket has landed on " + SPEC_BRANCH), job)
        self.assertIn("bt-ship", job)

        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        job = self.job()
        self.assertTrue(job.startswith(f"Review ship PR #{ship} of spec #1"), job)
        self.assertIn(f"`approved --head <sha> --file <review>`", job)

        self.approve(ship)
        job = self.job()
        self.assertTrue(job.startswith("Close out the final review of spec #1"), job)
        self.assertIn("`ticket.py note 1 --keyword Cleanup --file", job)

        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        out, err = self.err_of()
        self.assertEqual(out, "")
        self.assertIn(f'Spec #1 is ready to ship (PR #{ship}): tell the owner "Chapters from units is ready.', err)
        self.assertIn("Ship it?", err)
        self.assertIn("try it themselves", err)
        self.assertIn(f"`job.py merge {ship} --owner-go-ahead", err)
        self.run_as(SIG_CC, "next", "--role", "owner")
        self.assertEqual(self.last_output.strip(),
                         f"spec #1 is ready: PR #{ship} waits on your go-ahead to ship: Chapters from units")

        self.cc("merge", str(ship), "--owner-go-ahead", "Ship it")
        shipped = self.notes("Shipped")
        self.assertEqual(len(shipped), 1)
        self.assertIn(f"PR #{ship} merged into main", shipped[0]["body"])
        self.assertIn('Owner go-ahead: "Ship it"', shipped[0]["body"])
        self.assertTrue(self.job().startswith("Housekeeping due"))
        self.housekeep()
        self.assertTrue(self.job().startswith("Retro due on spec #1"))

    def test_one_spec_builds_at_a_time_and_its_ship_is_a_stage_boundary(self):
        self.landed_spec()
        self.cc("new", "--title", "Second spec", "--file", self.file(SPEC))
        two = str(max(self.g.items))
        self.cc("approve-spec", two, "--owner", "Yes")
        self.cc("new", "--title", "Other", "--file", self.file(SLICE.replace("#10", "#" + two)), "--parent", two)
        self.cc("breakdown", two, "approve", "--file", self.file("approve: scope, order and size.\nInterpretations: none"))
        self.g.open_pr("late fix", "no closing line", "ticket/late", SPEC_BRANCH)              # spec #1 is still building
        self.assertEqual(self.job(), "", "no batch starts while another spec builds")
        root = self.tmp / "workspace" / "demo"
        ticket.marker(root, "orchestrator").write_text(f"{self.g.now.timestamp():.3f}\n")   # this session began before the ship
        self.cc("new", "--title", "Earlier spec", "--file", self.file(SPEC))
        early = str(max(self.g.items))                     # a higher number that shipped first in this session
        for n in (early, "1"):
            for kw in ("Shipped", "Housekeeping", "Retro", "Survey"):
                self.cc("note", n, "--keyword", kw, "--file", self.file(kw))
        job = self.job()
        self.assertTrue(job.startswith("End of a stage: spec #1 (Chapters from units) shipped in this session"), job)
        self.assertIn(f"Start the batch on spec #{two}", job)
        self.cc("card")
        self.assertEqual([l for l in self.last_output.splitlines() if not l.startswith("Clock:")], [
            "Done: spec 1 of 3 (Earlier spec) shipped; spec 2 of 3 (Chapters from units) shipped.",
            "Left: spec 3 of 3 (Second spec, not started).", "Waiting on you: nothing.",
            "Next: carry on here with spec 3 of 3 (Second spec), or start a new session and type `/bt-resume`."])
        ticket.marker(root, "orchestrator").write_text(f"{self.g.now.timestamp() + 60:.3f}\n")   # a new session
        self.assertTrue(self.job().startswith(f"Start the batch on spec #{two}"))
        self.cc("card")
        self.assertIn("Next: start a new session and type `/bt-resume`; it builds spec 1 of 1 (Second spec).", self.last_output)

    def test_a_ticket_filed_after_the_verdict_sends_the_breakdown_back_to_review(self):
        self.spec()
        self.housekeep()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.tickets()
        self.verdict("approve")
        self.assertTrue(self.job().startswith("Start the batch on spec #1"))
        self.cc("new", "--title", "Late", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        job = self.job()
        self.assertTrue(job.startswith("Review the breakdown of spec #1"), job)
        self.assertIn("#2, #3, #4", job)

    def landed_spec(self):
        """Both tickets landed on the spec branch (no batch), the spec approved: only shipping is left."""
        self.spec()
        self.housekeep()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.cc("integration", "--spec", "1")
        self.tickets(blocked_two=False)
        for n in (2, 3):
            self.cc("check", str(n), "--promote")
            self.land(n)

    def test_an_open_pr_into_the_spec_branch_holds_the_ship_job_back(self):
        self.landed_spec()
        self.assertTrue(self.job().startswith("Ship spec #1"))
        self.g.open_pr("late fix", "no closing line", "ticket/late", SPEC_BRANCH)
        self.assertEqual(self.job(), "")

    def test_a_reviewed_ship_pr_with_no_cleanup_note_is_the_close_out_job_not_a_question_for_the_owner(self):
        self.landed_spec()
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.approve(ship)
        self.assertTrue(self.job().startswith("Close out the final review of spec #1"))
        self.cc("card")
        self.assertNotIn(f"PR #{ship}", self.last_output.split("Waiting on you:")[1], "merge would refuse it: not the owner's yet")
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.assertEqual(self.job(), "")
        self.cc("card")
        self.assertIn("ship PR", self.last_output.split("Waiting on you:")[1])

    def test_a_shipped_spec_is_never_shipped_again(self):
        self.landed_spec()
        self.cc("note", "1", "--keyword", "Shipped", "--file", self.file("Shipped."))
        self.cc("note", "1", "--keyword", "Housekeeping", "--file", self.file("done"))
        self.cc("note", "1", "--keyword", "Retro", "--file", self.file("retro: none"))
        self.cc("note", "1", "--keyword", "Survey", "--file", self.file("survey: none"))
        self.assertEqual(self.job(), "")

    def test_the_card_names_what_waits_on_the_owner_and_says_bt_think_when_nothing_is_left(self):
        self.cc("card")
        self.assertIn("Left: nothing.", self.last_output)
        self.assertIn("Next: start a new session and type `/bt-think` for new work.", self.last_output)
        self.spec()
        self.housekeep()
        self.cc("card")
        self.assertIn("Waiting on you: 1. spec #1 Chapters from units (approval).", self.last_output)
        self.assertIn("Next: answer what waits on you", self.last_output)

    def test_the_card_does_not_ask_the_owner_now_while_something_is_building(self):
        self.landed_spec()                                              # spec #1 is in its ship stage: building
        self.cc("new", "--title", "Second spec", "--file", self.file(SPEC))
        self.cc("card")
        self.assertIn("Second spec (approval)", self.last_output.split("Waiting on you:")[1], "it still lists what waits on the owner")
        nxt = self.last_output.split("Next:")[1]
        self.assertIn("when it stops", nxt)
        self.assertNotIn("answer what waits on you", nxt)

    def test_the_card_has_a_clock_line_only_when_the_session_start_is_known(self):
        self.landed_spec()
        self.cc("note", "1", "--keyword", "Shipped", "--file", self.file("Shipped."))
        self.cc("card")
        self.assertFalse([l for l in self.last_output.splitlines() if l.startswith("Clock:")], "no session marker, no clock")
        mark = ticket.marker(self.tmp / "workspace" / "demo", "orchestrator")
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(f"{time.time() - 3 * 3600:.3f}\n")
        self.cc("card")
        clock = [l for l in self.last_output.splitlines() if l.startswith("Clock:")]
        self.assertEqual(len(clock), 1, self.last_output)
        self.assertIn("3 h", clock[0])
        self.assertIn("last piece landed", clock[0])
        self.assertLess(self.last_output.index("Clock:"), self.last_output.index("Next:"))

    def test_the_ship_question_lists_what_the_spec_did_not_clear(self):
        self.project = dict(NOTIFY, owner_review_paths=["src/**"])
        self.landed_spec()
        deps = "\n## Dependencies\n- widget \u2014 https://registry.npmjs.org/widget\n- gadget \u2014 https://registry.npmjs.org/gadget\n"
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC) + deps, SPEC_BRANCH, "main")
        self.g.items[ship]["files"] = ["src/engine.py", "web/package.json"]
        self.approve(ship)
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        _, err = self.err_of()
        self.assertIn("owner-review files src/engine.py", err)
        self.assertIn("new dependencies widget, gadget", err)
        self.g.items[1]["body"] += "\n## Owner clearances\nDependencies: widget\nPaths: src/**\n"
        self.g.raw_comment(1, "Note\n\nunrelated activity")     # the copy re-reads the spec
        _, err = self.err_of()
        self.assertNotIn("owner-review files", err)
        self.assertIn("new dependencies gadget,", err)
        self.assertNotIn("widget", err)

    def test_a_cleared_dependency_in_a_ship_body_that_ends_with_its_signature_leaves_nothing_uncleared(self):
        self.landed_spec()
        self.g.items[1]["body"] += "\n## Owner clearances\nDependencies: widget\nPaths: none\n"
        body = pr_body(None, 1, SIG_CC).replace("\n\n\u2014 ", "\n\n## Dependencies\n- widget \u2014 https://registry.npmjs.org/widget\n\n\u2014 ")
        ship = self.g.open_pr("spec/1: chapters", body, SPEC_BRANCH, "main")
        self.approve(ship)
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        _, err = self.err_of()
        self.assertIn("is ready to ship", err)
        self.assertNotIn("also brings", err)

    def test_next_does_not_ask_the_owner_to_ship_while_the_ship_prs_ci_is_red(self):
        self.landed_spec()
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.approve(ship)
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.g.checks[ship] = [{"name": "verify", "bucket": "fail"}]
        _, err = self.err_of()
        self.assertIn(f"CI is red on approved PR #{ship} (verify (fail))", err)
        self.assertIn("fix it on the branch", err)
        self.assertNotIn("is ready to ship", err)
        self.assertNotIn("Only the owner can unblock", err, "red CI is the orchestrator's to act on")
        self.assertIn("run `ticket.py next --role orchestrator` again", err, "and no reason to stop")
        self.run_as(SIG_CC, "card")
        self.assertIn("Waiting on you: nothing", self.last_output, "the ship PR doesn't wait on the owner while its CI is red")
        self.run_as(SIG_CC, "next", "--role", "owner")
        self.assertEqual(self.last_output.strip(), "", "the owner is not asked while merge would refuse")
        with self.assertRaisesRegex(ticket.ContractError, "aren't green: verify"):
            self.cc("merge", str(ship), "--owner-go-ahead", "Ship it")
        self.g.checks[ship] = [{"name": "verify", "bucket": "pass"}]
        _, err = self.err_of()
        self.assertIn("is ready to ship", err)
        self.assertNotIn("CI is red", err)

    def shippable(self):
        """Spec #1 landed, its ship PR approved and closed out: only the owner's go-ahead is left."""
        self.landed_spec()
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.approve(ship)
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        return ship

    def test_a_ship_pr_github_says_conflicts_is_the_orchestrators_to_resolve_before_the_owner_is_asked(self):
        ship = self.shippable()
        self.g.items[ship]["mergeable"] = "CONFLICTING"
        job, err = self.err_of()
        self.assertIn(f"PR #{ship}", job)
        self.assertIn(f"merge origin/main into {SPEC_BRANCH}", job, "the orchestrator merges the base in, then asks for a fresh review")
        self.assertNotIn("is ready to ship", err)
        self.run_as(SIG_CC, "next", "--role", "owner")
        self.assertEqual(self.last_output.strip(), "", "the owner is not asked while merge would refuse")
        self.run_as(SIG_CC, "card")
        self.assertIn("Waiting on you: nothing", self.last_output)
        with self.assertRaisesRegex(ticket.ContractError, "conflicts"):
            self.cc("merge", str(ship), "--owner-go-ahead", "Ship it")
        self.g.items[ship]["mergeable"] = "UNKNOWN"          # GitHub hasn't worked it out: not a conflict
        self.assertIn("is ready to ship", self.err_of()[1])

    def test_a_conflicting_ticket_pr_is_sent_back_not_merged(self):
        self.spec()
        self.housekeep()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.cc("integration", "--spec", "1")
        self.tickets(blocked_two=False)
        self.cc("check", "2", "--promote")
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.assertTrue(self.job().startswith(f"Merge PR #{pr}:"))
        self.g.items[pr]["mergeable"] = "CONFLICTING"
        job = self.job()
        self.assertIn(f"PR #{pr}", job)
        self.assertIn("`ticket.py set 2 ready-for-agent", job, "its implementer merges the base in")

    def test_changes_requested_on_the_ship_pr_is_a_fix_ticket_job_not_another_review(self):
        ship = self.shippable()
        self.rv("review", str(ship), "start")
        self.rv("review", str(ship), "changes", "--file", self.file("- Important: the demo path breaks (cite the spec)."))
        job = self.job()
        self.assertTrue(job.startswith(f"File the fix for PR #{ship}"), job)
        self.assertIn(f"`ticket.py new --from {ship} --parent 1", job)
        self.cc("new", "--title", "Fix from final review", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1", "--from", str(ship))
        fix = max(self.g.items)
        self.cc("check", str(fix), "--promote")
        self.assertFalse(self.job().startswith(("File the fix", "Review ship PR")), "the fix is in the works: no new review on an unchanged head")
        self.g.tick()
        self.g.items[fix].update(state="CLOSED", touched=self.g.iso())      # closed without landing: the findings still stand
        self.assertTrue(self.job().startswith(f"File the fix for PR #{ship}"))
        self.g.commit(SPEC_BRANCH)                            # a fix landed (the ticket is closed): the head moved
        self.g.items[ship]["touched"] = self.g.iso()
        self.assertTrue(self.job().startswith(f"Review ship PR #{ship} of spec #1"))

    def dispatched(self, n):
        """The orchestrator's job once promotions are done: with one harness, a ready ticket outside any batch goes to a sub-agent."""
        for _ in range(4):
            job = self.job()
            if not job.startswith("Promote #"):
                break
            self.cc("check", job.split("#")[1].split(":")[0], "--promote")
        self.assertTrue(job.startswith(f"Dispatch #{n} "), job)
        self.assertIn("implementer#1", job)
        self.run_as(SIG_OC, "next", "--role", "implementer")
        self.assertIn(f"Build #{n} ", self.last_output, "the implementer is offered what the orchestrator dispatches")

    def test_one_harness_dispatches_the_fix_ticket_a_ship_review_asked_for(self):
        ship = self.shippable()
        self.rv("review", str(ship), "start")
        self.rv("review", str(ship), "changes", "--file", self.file("- Important: the demo path breaks (cite the spec)."))
        self.cc("new", "--title", "Fix from final review", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1", "--from", str(ship))
        fix = max(self.g.items)
        self.cc("check", str(fix), "--promote")
        self.dispatched(fix)
        self.oc("claim", str(fix))
        self.assertEqual(self.job(), "", "claimed: the orchestrator waits")

    def test_one_harness_dispatches_a_ticket_sent_back_for_a_conflict(self):
        self.spec()
        self.housekeep()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.cc("integration", "--spec", "1")
        self.tickets(blocked_two=False)
        self.cc("check", "2", "--promote")
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.items[pr]["mergeable"] = "CONFLICTING"
        self.cc("set", "2", "ready-for-agent", "--note", "conflicts with its base")
        self.dispatched(2)

    def test_a_base_merge_after_changes_requested_does_not_bring_the_review_back(self):
        ship = self.shippable()
        self.rv("review", str(ship), "start")
        self.rv("review", str(ship), "changes", "--file", self.file("- Important: the demo path breaks (cite the spec)."))
        old = self.head_of(ship)
        self.g.commit(SPEC_BRANCH)                            # housekeep merged main in: same product diff
        self.g.raw_comment(ship, f"Base merged\n\nFrom: {old}\nHead: {self.head_of(ship)}\n\n\u2014 {SIG_CC}")
        self.assertTrue(self.job().startswith(f"File the fix for PR #{ship}"))

    def test_a_shipped_spec_makes_the_survey_due_and_names_it(self):
        self.landed_spec()
        self.cc("note", "1", "--keyword", "Shipped", "--file", self.file("Shipped."))
        self.cc("note", "1", "--keyword", "Housekeeping", "--file", self.file("done"))
        self.assertTrue(self.job().startswith("Retro due"), "the retro comes first")
        self.cc("note", "1", "--keyword", "Retro", "--file", self.file("retro: none"))
        self.assertIn("survey due: spec #1 (Chapters from units) shipped", self.job())
        self.cc("note", "1", "--keyword", "Survey", "--file", self.file("survey: none"))
        self.assertEqual(self.job(), "")

    def test_a_stuck_breakdown_waits_on_the_owner_with_no_job(self):
        self.spec()
        self.housekeep()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.tickets()
        self.verdict("changes")
        self.verdict("changes")
        out, err = self.err_of()
        self.assertEqual(out, "")
        self.assertIn("spec #1 Chapters from units (breakdown)", err)
        self.run_as(SIG_CC, "next", "--role", "owner")
        self.assertIn("breakdown wasn't approved after two rounds", self.last_output)

    def test_a_spec_whose_tickets_are_on_the_board_is_not_planned_again(self):
        self.spec()
        self.housekeep()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.tickets()
        self.cc("check", "2", "--promote")
        self.cc("check", "3", "--promote")
        self.assertFalse(self.job().startswith(("Plan", "Triage", "Promote")))       # on the board: nothing to plan or promote

    def test_a_loose_ticket_that_check_would_refuse_is_a_fix_job_never_a_promote_that_loops(self):
        self.cc("new", "--title", "First", "--file", self.file(SLICE.replace("#10", "none")))
        self.cc("new", "--title", "Second", "--file", self.file(SLICE.replace("#10", "none").replace("Blocked by: none", "Blocked by: #1")))
        self.cc("check", "1", "--promote")
        self.assertEqual(self.g.items[2]["blocked_by"], set(), "its body names a blocker GitHub has no edge for")
        job = self.job()
        self.assertFalse(job.startswith("Promote"), job)
        self.assertIn("#2", job)
        self.assertEqual(self.cc("check", "2", "--promote"), 1)
        self.assertEqual(self.status(2), [])
        self.cc("block", "2", "--by", "1")                                # the fix the job names
        self.assertTrue(self.job().startswith("Promote #2"))
        self.cc("check", "2", "--promote")
        self.assertEqual(self.status(2), ["ready-for-agent"])

    def test_loose_tickets_under_a_spec_in_planning_are_not_promoted_one_by_one(self):
        self.spec()
        self.housekeep()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.tickets()
        self.assertFalse(self.job().startswith("Promote"))
        self.cc("new", "--title", "Loose", "--file", self.file(SLICE.replace("#10", "none")))
        self.assertTrue(self.job().startswith("Promote #4"))


    def test_a_spec_with_many_tickets_waiting_for_batch_start_has_its_stage_worked_out_once_per_next(self):
        self.spec()
        self.housekeep()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.tickets(blocked_two=False)
        for _ in range(22):
            self.cc("new", "--title", "More chapters", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.verdict("approve")
        planning, nextjob = sys.modules["ticketlib.planning"], sys.modules["ticketlib.nextjob"]
        real, calls = planning.spec_stage, []
        counted = lambda *a, **k: calls.append(a[1]["number"]) or real(*a, **k)
        planning.spec_stage = nextjob.spec_stage = counted
        try:
            job = self.job()
        finally:
            planning.spec_stage = nextjob.spec_stage = real
        self.assertTrue(job.startswith("Start the batch on spec #1"), job)
        self.assertEqual(calls, [1], "one spec, one stage, however many tickets wait")

    def test_housekeep_works_out_a_specs_stage_once_for_all_its_waiting_tickets(self):
        self.spec()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.tickets(blocked_two=False)
        for _ in range(5):
            self.cc("new", "--title", "More chapters", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.verdict("approve")
        planning = sys.modules["ticketlib.planning"]
        real, calls = planning.spec_stage, []
        planning.spec_stage = lambda *a, **k: calls.append(a[1]["number"]) or real(*a, **k)
        try:
            self.cc("housekeep")
        finally:
            planning.spec_stage = real
        self.assertEqual(calls, [1])
        self.assertEqual(self.status(2), [], "left for batch start, as before")


class TwoHarnesses(Planning):
    def setUp(self):
        super().setUp()
        roles = {"orchestrator": {"harness": "alpha", "model": "m", "effort": "high"},
                 "implementer": {"harness": "beta", "model": "n", "effort": "high"}}
        self.project = dict(NOTIFY, roles=roles)
        self.spec()
        self.housekeep()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.tickets()
        self.verdict("approve")
        self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")
        self.live = []
        self._real = session.live_relays
        session.live_relays = lambda ctx: self.live
        sys.modules["ticketlib.nextjob"].live_relays = session.live_relays

    def tearDown(self):
        session.live_relays = self._real
        sys.modules["ticketlib.nextjob"].live_relays = self._real
        super().tearDown()

    def test_no_live_relay_means_start_one(self):
        job = self.job()
        self.assertTrue(job.startswith("Start the implementer relay: `python3 tools/agents/relay.py start --detach --as implementer#1`"), job)

    def test_a_routine_job_hands_the_orchestrator_the_loop(self):
        self.assertIn(ticket.LOOP_LINE, self.job())

    def test_while_the_loop_runs_next_hands_out_nothing(self):
        self.live = ["orchestrator#loop"]
        job, err = self.err_of()
        self.assertEqual(job, "")
        self.assertIn("orchestrator#loop", err, "it names what runs")

    def test_the_routine_loop_is_not_a_relay_for_the_implementer(self):
        sys.modules["ticketlib.nextjob"].live_relays = lambda ctx: ["orchestrator#loop"]
        self.assertTrue(self.job().startswith("Start the implementer relay"))

    def test_a_live_relay_means_nothing_to_do(self):
        self.live = ["implementer#1"]
        self.assertEqual(self.job(), "")

    def test_no_work_for_an_implementer_means_no_relay(self):
        for n in (2, 3):                                      # both wait on the owner: nothing for an implementer to run
            self.g.items[n]["labels"] -= {"ready-for-agent"}
            self.g.raw_label(n, "needs-info")
        self.assertEqual(self.job(), "")

    def test_an_unapproved_spec_alone_never_starts_a_relay(self):
        self.cc("new", "--title", "Another spec", "--file", self.file(SPEC))
        for n in (1, 2, 3):
            self.g.items[n]["state"] = "CLOSED"
        self.housekeep(4)
        self.assertEqual(self.job(), "")

    def test_one_harness_never_needs_a_relay(self):
        self.project = dict(NOTIFY, roles={"orchestrator": {"harness": "alpha"}, "implementer": {"harness": "alpha"}})
        self.assertFalse(self.job().startswith("Start the implementer relay"))

    def test_a_reported_batch_needs_no_relay(self):
        self.g.items[2]["labels"] = {"landed-on-integration"}
        self.g.items[3]["labels"] = {"needs-info"}             # handed off stuck: nothing is left to claim
        self.oc("note", "1", "--keyword", "Batch report", "--file", self.file("Landed 2 and 3."))
        self.assertTrue(self.job().startswith("End batch on spec #1"))
    def test_a_halted_relay_is_diagnosed_before_it_is_restarted(self):
        self._halted = session.halted_relays
        session.halted_relays = lambda ctx: [("implementer#1", "3 sessions in a row failed")]
        sys.modules["ticketlib.nextjob"].halted_relays = session.halted_relays
        try:
            job = self.job()
        finally:
            session.halted_relays = self._halted
            sys.modules["ticketlib.nextjob"].halted_relays = self._halted
        self.assertIn("implementer#1 halted: 3 sessions in a row failed", job)
        self.assertIn("bt-diagnosing-bugs", job)
        self.assertLess(job.index("bt-diagnosing-bugs"), job.index("relay.py start"))

    def test_the_halt_reason_comes_from_the_relay_state_file(self):
        import subprocess
        import tempfile
        from types import SimpleNamespace
        root = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        state = root / ".git" / "baton" / "relay"
        state.mkdir(parents=True)
        (state / "implementer#1.state").write_text(json.dumps({"state": "halted", "result": "session ended without progress"}))
        (state / "implementer#2.state").write_text(json.dumps({"state": "running", "last": "session 3: exit 0, progress"}))
        (state / "implementer#3.state").write_text(json.dumps({"state": "stopped"}))
        (state / "orchestrator#loop.state").write_text(json.dumps({"state": "idle"}))
        self.assertEqual(session.halted_relays(SimpleNamespace(root=root)),
                         [("implementer#1", "session ended without progress"),
                          ("implementer#2", "its process died (session 3: exit 0, progress)")], "no pid: not running")

    def test_a_halt_is_named_even_while_its_ticket_is_claimed(self):
        nj = sys.modules["ticketlib.nextjob"]
        orig_next, orig_halted = nj.next_job, nj.halted_relays
        nj.next_job = lambda ctx, role, *a, **k: "" if role == "implementer" else orig_next(ctx, role, *a, **k)
        nj.halted_relays = lambda ctx: [("implementer#1", "its process died (no session finished)")]
        try:
            job = self.job()
        finally:
            nj.next_job, nj.halted_relays = orig_next, orig_halted
        self.assertIn("implementer#1 halted: its process died", job, "no new implementer job: the halt still comes first")


class RelayWaits(Planning):
    """Two harnesses: with an implementer relay running, a ticket it will claim is work in flight, never "nothing is left"."""

    def setUp(self):
        super().setUp()
        roles = {"orchestrator": {"harness": "alpha", "model": "m", "effort": "high"},
                 "implementer": {"harness": "beta", "model": "n", "effort": "high"}}
        self.project = dict(NOTIFY, roles=roles)
        self.live = ["implementer#1"]
        self._real = session.live_relays
        sys.modules["ticketlib.nextjob"].live_relays = lambda ctx: self.live

    def tearDown(self):
        sys.modules["ticketlib.nextjob"].live_relays = self._real
        super().tearDown()

    def loose(self, blocked_by: str = ""):
        body = SLICE.replace("#10", "none")
        if blocked_by:
            body = body.replace("Blocked by: none", f"Blocked by: #{blocked_by}")
        self.cc("new", "--title", "Loose fix", "--file", self.file(body), *(["--blocked-by", blocked_by] if blocked_by else []))
        n = max(self.g.items)
        self.g.raw_label(n, "ready-for-agent")
        return n

    def test_a_ready_ticket_the_relay_will_claim_is_work_in_flight(self):
        self.loose()
        job, note = self.err_of()
        self.assertEqual(job, "")
        self.assertIn("Work is still in flight", note)
        self.assertIn("--wait", note)
        self.assertNotIn("Report and stop", note)
        self.assertNotIn("Nothing is left", note)

    def test_a_ready_ticket_still_blocked_is_not_in_flight(self):
        first = self.loose()
        self.g.items[first]["labels"] = {"needs-info"}
        self.loose(blocked_by=str(first))
        note = self.err_of()[1]
        self.assertNotIn("Work is still in flight", note)
        self.assertIn("Only the owner can unblock", note)

    def test_a_board_of_ready_tickets_costs_the_same_few_calls_with_a_relay_live(self):
        done = self.loose()
        self.g.items[done]["state"] = "CLOSED"
        for _ in range(24):
            self.loose(blocked_by=str(done))
        seen, real = [], FakeGitHubRunner.run

        def counting(runner, args, *a, **k):
            seen.append(tuple(args))
            return real(runner, args, *a, **k)
        FakeGitHubRunner.run = counting
        try:
            note = self.err_of()[1]
        finally:
            FakeGitHubRunner.run = real
        self.assertIn("Work is still in flight", note)
        blockers = [c for c in seen if any("dependencies" in w or w == "view" for w in c)]
        self.assertLessEqual(len(blockers), 6, "each ready ticket's blockers were asked about")

    def test_without_a_live_implementer_relay_a_ready_ticket_is_not_in_flight(self):
        self.loose()
        self.live = ["reviewer#1"]
        self.assertNotIn("Work is still in flight", self.err_of()[1])


class OneHarness(Planning):
    """No relay is configured: the orchestrator gives an active batch to an `implementer#1` sub-agent."""

    def setUp(self):
        super().setUp()
        self.spec()
        self.housekeep()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.tickets()
        self.verdict("approve")
        self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")

    def test_an_active_batch_with_no_claim_is_dispatched_to_a_sub_agent(self):
        job = self.job()
        self.assertTrue(job.startswith("Dispatch the batch on spec #1 (target batch/1-"), job)
        self.assertIn("`implementer#1` runs bt-implement-spec", job)

    def test_a_held_claim_means_wait_and_a_lost_one_means_dispatch_again(self):
        self.oc("claim", "2")
        self.assertEqual(self.job(), "")
        self.cc("set", "2", "ready-for-agent", "--note", "the session restarted")      # the claim ended with the restart
        self.assertTrue(self.job().startswith("Dispatch the batch on spec #1"))

    def test_a_claim_from_before_bt_resume_is_released_then_the_batch_dispatched(self):
        self.oc("claim", "2")
        self.assertEqual(self.job(), "", "a live sub-agent's claim: wait")
        resumed = session.resumed(self.tmp / "workspace" / "demo")
        resumed.parent.mkdir(parents=True, exist_ok=True)
        resumed.write_text(f"{self.g.now.timestamp() + 60}\n")                       # /bt-resume after the claim
        self.assertIn("ticket.py release 2", self.job())
        self.cc("release", "2", "--reason", "its implementer ended with the last session")
        self.assertTrue(self.job().startswith("Dispatch the batch on spec #1"))

    def test_a_reported_batch_is_ended_not_dispatched(self):
        self.g.items[2]["labels"] = {"landed-on-integration"}
        self.g.items[3]["labels"] = {"needs-info"}             # handed off stuck: nothing is left to claim
        self.oc("note", "1", "--keyword", "Batch report", "--file", self.file("Landed 2 and 3."))
        self.assertTrue(self.job().startswith("End batch on spec #1"))


class ReportDue(Planning):
    def test_the_idle_path_says_report_due_while_merges_are_unreported_and_stays_quiet_after(self):
        self.spec()
        self.housekeep()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.tickets(blocked_two=False)
        self.verdict("approve")
        self.cc("check", "2", "--promote")
        self.cc("check", "3", "--promote")
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.cc("merge", str(pr), "--owner-go-ahead", "ship it")
        self.cc("set", "3", "needs-info", "--note", "which units?")  # only the owner can move what is left
        err = self.err_of()[1]
        self.assertIn("Report due: 2 merges and verdicts are unreported", err)
        self.cc("note", "1", "--keyword", "Report", "--file", self.file("Session report."))
        self.assertNotIn("Report due", self.err_of()[1])


class ReportDecisions(Planning):
    def test_report_lists_implementer_decisions_from_handoffs_but_not_none(self):
        from test_scenarios import handoff
        self.spec()
        self.housekeep()
        self.cc("approve-spec", "1", "--owner", "Yes")
        self.tickets(blocked_two=False)
        self.verdict("approve")
        self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")
        self.oc("claim", "2")
        self.oc("handoff", "2", "--file", self.file(handoff("stuck").replace(
            "**Decisions:** none", "**Decisions:** kept the old column; costs a migration later if wrong")))
        self.oc("claim", "3")
        self.oc("handoff", "3", "--file", self.file(handoff("stuck")))
        self.cc("report")
        out = self.last_output
        self.assertIn("## Implementer decisions", out)
        self.assertIn("#2: kept the old column; costs a migration later if wrong", out)
        self.assertNotIn("#3:", out.split("## Implementer decisions")[1])


class SessionStart(Planning):
    """The first `next` of a session: setup's quick check, the watcher, the Roles line, the last Report, the rules."""

    def setUp(self):
        super().setUp()
        self.fresh_session = True
        self.root = self.tmp / "workspace" / "demo"
        agents = self.root / "tools" / "agents"
        agents.mkdir(parents=True)
        (agents / "setup").mkdir()
        (agents / "setup" / "__main__.py").write_text(textwrap.dedent("""
            import sys
            print("[agents] Contract 8.0. quick check args:", " ".join(sys.argv[1:]))
            print("[agents] Roles: orchestrator Opus (effort high, alpha); implementer Sonnet (effort high, beta)")
            print("[agents] Setup check: all OK.")
        """))
        (agents / "watch.py").write_text(textwrap.dedent("""
            import os, sys
            print("watcher started as", os.environ.get("AGENT_SIGNATURE"), "with", " ".join(sys.argv[1:]))
        """))
        docs = self.root / "docs" / "agents"
        docs.mkdir(parents=True)
        (docs / "project.md").write_text(textwrap.dedent("""
            # Project

            ## Extras

            - Context7 [orchestrator]: Check docs with Context7 first.
            - Playwright [implementer, reviewer]: Prove UI changes with a Playwright test.
            - Quiet [orchestrator]: none

            ## Project-specific rules

            <!-- a comment that must not show -->
            Never touch the vendored folder (the 7.2 incident).
        """))
        (docs / "labels.json").write_text("{}")

    def next_stderr(self, role="orchestrator", sig=SIG_CC):
        err = StringIO()
        with redirect_stderr(err):
            self.run_as(sig, "next", "--role", role)
        return err.getvalue()

    def test_the_first_call_briefs_the_orchestrator(self):
        self.spec()
        self.cc("note", "1", "--keyword", "Report", "--file", self.file("Session report."))
        report_url = self.g.items[1]["comments"][-1]["url"]
        err = self.next_stderr()
        self.assertIn("[session start]", err)
        self.assertIn("quick check args: check --quick", err)
        self.assertIn("[agents] Roles: orchestrator Opus", err)
        self.assertIn("watcher started as orchestrator with start", err)
        self.assertIn(f"Last report: {report_url}", err)
        self.assertIn("Never touch the vendored folder (the 7.2 incident).", err)
        self.assertNotIn("a comment that must not show", err)
        self.assertIn("Check docs with Context7 first.", err)
        self.assertNotIn("Playwright", err)
        self.assertNotIn("Quiet", err)

    def test_the_second_call_of_the_session_prints_nothing_more(self):
        self.next_stderr()
        self.assertNotIn("[session start]", self.next_stderr())

    def test_a_stale_marker_is_a_new_session(self):
        import os
        import time
        self.next_stderr()
        marker = session.marker(self.root, "orchestrator")
        old = time.time() - 3 * 3600
        os.utime(marker, (old, old))
        self.assertIn("[session start]", self.next_stderr())

    def test_fresh_starts_a_session_however_soon_after_the_last(self):
        self.next_stderr()
        err = StringIO()
        with redirect_stderr(err):
            self.run_as(SIG_CC, "next", "--role", "orchestrator", "--fresh")
        self.assertIn("[session start]", err.getvalue())
        self.assertTrue(session.resumed_at(self.root), "a claim older than this is a sub-agent of the last session")

    def test_the_implementer_gets_its_own_extras_and_no_watcher(self):
        err = self.next_stderr("implementer", SIG_OC)
        self.assertIn("Prove UI changes with a Playwright test.", err)
        self.assertNotIn("Context7", err)
        self.assertNotIn("watcher started", err)
        self.assertNotIn("Last report", err)
        self.assertIn("quick check args", err)

    def test_the_owner_gets_no_briefing(self):
        self.assertNotIn("[session start]", self.next_stderr("owner"))

    def test_without_setup_installed_the_briefing_says_so(self):
        shutil.rmtree(self.root / "tools" / "agents" / "setup")
        self.assertIn("Setup check not run: tools/agents/setup isn't in this project.", self.next_stderr())

    def test_the_setup_check_is_one_repointable_path(self):
        (self.root / "tools" / "agents" / "moved").mkdir()
        (self.root / "tools" / "agents" / "moved" / "__main__.py").write_text('print("moved setup says hi")')
        real = session.SETUP_QUICK_CHECK
        session.SETUP_QUICK_CHECK = ["tools/agents/moved", "check", "--quick"]
        try:
            self.assertIn("moved setup says hi", self.next_stderr())
        finally:
            session.SETUP_QUICK_CHECK = real

    def test_a_failing_check_is_shown_not_hidden(self):
        (self.root / "tools" / "agents" / "setup" / "__main__.py").write_text('import sys\nprint("WARN gh guard not seen")\nsys.exit(1)')
        self.assertIn("WARN gh guard not seen", self.next_stderr())


class ShipBookkeeping(Planning):
    """`merge` into main posts Shipped itself, tidies, and stops the relays when no batch is still running."""

    def ship(self, tickets=(2, 3), relays=True):
        self.plan()
        root = self.tmp / "workspace" / "demo"
        agents = root / "tools" / "agents"
        agents.mkdir(parents=True, exist_ok=True)
        (agents / "relay.py").write_text('import sys\nopen(sys.argv[0] + ".ran", "w").write(" ".join(sys.argv[1:]))\nprint("stop requested")')
        for n in tickets:
            self.land(n)
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.approve(ship)
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.cc("merge", str(ship), "--owner-go-ahead", "ship it")
        return ship, agents / "relay.py.ran"

    def test_merge_posts_shipped_on_the_spec_once(self):
        ship, _ = self.ship()
        shipped = self.notes("Shipped")
        self.assertEqual(len(shipped), 1)
        self.assertIn(f"PR #{ship} merged into main as ", shipped[0]["body"])
        self.assertIn("worktrees:", self.last_output)                     # tidy ran
        self.assertTrue(ticket.parse_signature(shipped[0]["body"]) == "orchestrator")
        self.receipt(self.head_of(ship))
        self.cc("merge", str(ship), "--owner-go-ahead", "ship it")        # the resume path posts nothing again
        self.assertEqual(len(self.notes("Shipped")), 1)

    def test_merge_stops_the_relays(self):
        _, ran = self.ship()
        self.assertEqual(ran.read_text(), "stop --all")
        self.assertIn("stop requested", self.last_output)

    def test_relays_stay_when_another_batch_is_running(self):
        self.plan()
        self.cc("new", "--title", "Elsewhere", "--file", self.file(SLICE.replace("#10", "none")))
        other = max(k for k, v in self.g.items.items() if v["kind"] == "issue")
        self.g.raw_comment(other, ticket.format_comment("Batch", f"Target: batch/9-x\nTickets: #{other}", "orchestrator"))
        root = self.tmp / "workspace" / "demo"
        agents = root / "tools" / "agents"
        agents.mkdir(parents=True, exist_ok=True)
        (agents / "relay.py").write_text('open(__file__ + ".ran", "w").write("x")')
        self.g.commit(SPEC_BRANCH)
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.g.items[2]["state"] = self.g.items[3]["state"] = "CLOSED"
        self.approve(ship)
        self.cc("note", "1", "--keyword", "Cleanup", "--file", self.file("none found"))
        self.cc("merge", str(ship), "--owner-go-ahead", "ship it")
        self.assertIn("relays kept", self.last_output)
        self.assertFalse((agents / "relay.py.ran").exists())

    def test_a_tidy_failure_never_fails_the_merge(self):
        real = sys.modules["ticketlib.merge"].cmd_tidy

        def broken(ctx, a):
            raise ticket.ContractError("git worktree list failed")

        sys.modules["ticketlib.merge"].cmd_tidy = broken
        try:
            ship, _ = self.ship()
        finally:
            sys.modules["ticketlib.merge"].cmd_tidy = real
        self.assertEqual(self.g.items[ship]["state"], "MERGED")
        self.assertIn("note: tidy didn't finish", self.last_output)
        self.assertEqual(len(self.notes("Shipped")), 1)

    def test_a_merge_that_is_not_a_ship_posts_no_shipped_note(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.cc("merge", str(pr))
        self.assertEqual(self.notes("Shipped"), [])


class Housekeep(Planning):
    def setUp(self):
        super().setUp()
        self.spec()
        self.cc("approve-spec", "1", "--owner", "go")

    def test_housekeep_does_the_chores_and_records_the_note_that_clears_the_duty(self):
        self.tickets(blocked_two=False)
        self.verdict("approve")
        self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")
        self.cc("new", "--title", "Loose fix", "--file", self.file(SLICE.replace("#10", "none")))     # no status yet
        loose = max(k for k, v in self.g.items.items() if v["kind"] == "issue")
        self.cc("new", "--title", "Raw idea", "--file", self.file(SLICE.replace("#10", "none")))
        raw = max(k for k, v in self.g.items.items() if v["kind"] == "issue")
        self.g.items[raw]["body"] = "A raw issue, no template."
        self.g.raw_label(raw, "needs-triage")
        self.assertTrue(self.job().startswith("Housekeeping due: run `ticket.py housekeep`"))
        self.cc("housekeep")
        out = self.last_output
        self.assertIn("## tracker copy", out)
        self.assertIn("## stale claims", out)
        self.assertIn(f"promoted #{loose}", out)
        self.assertEqual(self.status(loose), ["ready-for-agent"])
        self.assertIn(f"#{raw} Raw idea: run bt-triage", out)
        self.assertIn("## tidy", out)
        self.assertIn("## audit", out)
        self.assertIn("## waiting on the owner", out)
        self.assertIn("Housekeeping recorded on spec #1.", out)
        note = self.notes("Housekeeping")[-1]["body"]
        self.assertIn("promote: promoted #", note)
        self.assertNotIn("Housekeeping due", self.job())

    def test_housekeep_leaves_a_planned_specs_tickets_for_batch_start(self):
        self.tickets()
        self.cc("housekeep")
        self.assertEqual((self.status(2), self.status(3)), ([], []))

    def test_housekeep_releases_a_claim_whose_batch_ended(self):
        self.tickets(blocked_two=False)
        self.verdict("approve")
        self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")
        self.oc("claim", "2")
        self.cc("batch", "end", "--tickets", "2,3", "--spec", "1", "--probes", "pytest -q green 0/2")
        self.assertEqual(self.status(2), ["in-progress"])
        self.cc("housekeep")
        self.assertIn("#2 Cut chapters · stale (a) its batch ended", self.last_output)
        self.assertEqual(self.status(2), ["ready-for-agent"])

    def test_housekeep_closes_a_spec_whose_ship_pr_merged(self):
        self.tickets(blocked_two=False)
        self.cc("integration", "--spec", "1")
        for n in (2, 3):
            self.g.items[n]["state"] = "CLOSED"
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.g.items[ship].update(state="MERGED", mergedAt=self.g.iso())
        self.cc("housekeep")
        self.assertIn("closed spec #1 (shipped in PR", self.last_output)
        self.assertEqual(self.g.items[1]["state"], "CLOSED")

    def test_housekeep_names_a_shipped_spec_that_still_has_open_tickets(self):
        self.tickets(blocked_two=False)
        self.cc("integration", "--spec", "1")
        ship = self.g.open_pr("spec/1: chapters", pr_body(None, 1, SIG_CC), SPEC_BRANCH, "main")
        self.g.items[ship].update(state="MERGED", mergedAt=self.g.iso())
        self.cc("housekeep")
        self.assertRegex(self.last_output, r"spec #1 shipped \(PR #\d+\) but #2, #3 are still open under it")
        self.assertEqual(self.g.items[1]["state"], "OPEN")

    def test_housekeep_deletes_a_prototype_branch_whose_ticket_closed(self):
        for b in ("prototype/ui", "prototype/live", "research/orphan"):
            self.g.branches[b] = {"c0"}
            self.g.heads[b] = "c0"
        for title, branch in (("Feel of the UI", "prototype/ui"), ("Live prototype", "prototype/live")):
            self.cc("new", "--title", title, "--file", self.file(SLICE.replace("#10", "none")))
            n = max(k for k, v in self.g.items.items() if v["kind"] == "issue")
            self.g.items[n]["body"] += f"\nBranch: {branch}\n"
            if branch == "prototype/ui":
                self.g.items[n]["state"] = "CLOSED"
        self.cc("housekeep")
        self.assertIn("deleted prototype/ui (its ticket closed)", self.last_output)
        self.assertIn("research/orphan: no ticket names it; left alone", self.last_output)
        self.assertEqual(self.g.deleted_remote, ["prototype/ui"])

    def test_housekeep_keeps_a_research_branch_whose_findings_are_not_on_main(self):
        for name, on_main in (("research/lost", False), ("research/landed", True)):
            self.g.branches[name] = {"c0"}
            self.g.heads[name] = "c0"
            self.g.branch_files[name] = [f"docs/research/{name.split('/')[1]}.md"]
            if on_main:
                self.g.main_files |= set(self.g.branch_files[name])
            self.cc("new", "--title", name, "--file", self.file(SLICE.replace("#10", "none")))
            n = max(k for k, v in self.g.items.items() if v["kind"] == "issue")
            self.g.items[n]["body"] += f"\nBranch: {name}\n"
            self.g.items[n]["state"] = "CLOSED"
        self.cc("housekeep")
        self.assertIn("research/lost: findings not on main; left alone", self.last_output)
        self.assertEqual(self.g.deleted_remote, ["research/landed"])

    def installed(self, when: str | None):
        manifest = self.tmp / "workspace" / "demo" / "docs" / "agents" / ".contract-manifest.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        if when:
            manifest.write_text(json.dumps({"installed": when}))
        else:
            manifest.unlink(missing_ok=True)

    def two_old_prs(self):
        """A merged and an open PR from before install, both with a body that breaks the contract."""
        merged = self.g.open_pr("old", "", "feat/old", "main")
        self.g.items[merged].update(state="MERGED", mergedAt=self.g.iso())
        self.g.open_pr("older", "", "feat/older", "main")
        self.g.tick(60 * 24)

    def audited(self) -> set[str]:
        self.cc("audit")
        return {f"#{n}" for n in range(1, self.g.next) if f"PR #{n}:" in self.last_output}

    def test_audit_skips_closed_work_from_before_install_but_not_open_work(self):
        self.two_old_prs()
        self.installed(self.g.iso())
        self.assertEqual(self.audited(), {"#3"})
        self.assertIn("1 closed issues/PRs from before install", self.last_output)

    def test_audit_without_a_manifest_audits_everything(self):
        self.two_old_prs()
        self.installed(None)
        self.assertEqual(self.audited(), {"#2", "#3"})
        self.assertNotIn("before install", self.last_output)

    def test_one_failing_chore_does_not_stop_the_others(self):
        real = sys.modules["ticketlib.housekeep"].cmd_stale

        def broken(ctx, a):
            raise ticket.ContractError("gh is down")

        sys.modules["ticketlib.housekeep"].cmd_stale = broken
        try:
            self.cc("housekeep")
        finally:
            sys.modules["ticketlib.housekeep"].cmd_stale = real
        self.assertIn("FAILED: gh is down", self.last_output)
        self.assertIn("Housekeeping recorded on spec #1.", self.last_output)

    def test_only_the_orchestrator_runs_it(self):
        with self.assertRaisesRegex(ticket.ContractError, "Only the orchestrator"):
            self.oc("housekeep")


class LiveRelays(unittest.TestCase):
    """The relay's pid files live under the git common dir; a running process is a live relay."""

    def test_only_a_running_relay_counts(self):
        import os
        import subprocess
        import tempfile
        from types import SimpleNamespace
        root = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        state = root / ".git" / "baton" / "relay"
        state.mkdir(parents=True)
        import job
        (state / "implementer#1.pid").write_text(json.dumps({"pid": os.getpid(), "start": job.process_start(os.getpid())}))
        (state / "implementer#2.pid").write_text(json.dumps({"pid": 2 ** 22 + 12345, "start": None}))
        (state / "implementer#3.pid").write_text("not json")
        ctx = SimpleNamespace(root=root)
        self.assertEqual(session.live_relays(ctx), ["implementer#1"])


class CodeStringsNameSkills(unittest.TestCase):
    """The rules prose is gone: no string in the code points at a step file, a template or a section of bt-work."""

    FILES = sorted(AGENTS.glob("ticketlib/*.py")) + [AGENTS / n for n in ("relay.py", "job.py", "watch.py", "ticket.py", "mirror.py")]
    BANNED = ("steps/", "orchestrator.md", "reporting.md", "docs/agents/templates", "issue-tracker.md", "triage-labels.md",
              "domain.md", "failure-ladder", "bt-work →")

    def test_no_code_string_names_a_rules_file(self):
        for f in self.FILES:
            text = f.read_text()
            for word in self.BANNED:
                with self.subTest(file=f.name, word=word):
                    self.assertNotIn(word, text)

    def test_the_jobs_name_the_skill_to_run(self):
        issues = ("bt-implement", "bt-implement-spec", "bt-code-review", "bt-triage", "bt-ship", "bt-to-tickets",
                  "bt-diagnosing-bugs", "bt-retro")
        text = (AGENTS / "ticketlib" / "nextjob.py").read_text() + (AGENTS / "ticketlib" / "planning.py").read_text() \
            + (AGENTS / "ticketlib" / "claims.py").read_text() + (AGENTS / "ticketlib" / "model.py").read_text()
        for skill in issues:
            with self.subTest(skill=skill):
                self.assertIn(skill, text)


class ProjectRoot(unittest.TestCase):
    """Skills look for tools/agents/ticket.py; ticket.py finds its project through labels.json."""

    def test_the_root_is_the_nearest_folder_with_labels_json(self):
        import tempfile
        root = Path(tempfile.mkdtemp())
        (root / "docs" / "agents").mkdir(parents=True)
        (root / "docs" / "agents" / "labels.json").write_text("{}")
        deep = root / "a" / "b"
        deep.mkdir(parents=True)
        self.assertEqual(ticket.find_root(deep), root)
        with self.assertRaisesRegex(ticket.ContractError, "labels.json"):
            ticket.find_root(Path(tempfile.mkdtemp()))


if __name__ == "__main__":
    unittest.main()

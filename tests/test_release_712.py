"""7.12: smoke reads each stream's first line (#68), the orchestrator may post the verdict on its own setup PR (#69),
and scope diffs against the base use three dots (#70).

The smoke tests run a fake OpenCode against a throwaway project, like test_release_710 (whose Base they reuse).
"""
import _tmp  # (first: temp files go under one root removed at exit)
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_setup_session import MASTER, TPL  # noqa: E402
from test_release_710 import Base, OC_HARNESS  # noqa: E402
from test_contract import SIG_CC, SIG_OC, ticket  # noqa: E402
from test_scenarios import Sim  # noqa: E402

HEADER = '''    print(f"> {agent.group(1) if agent else 'build'} · fake-model")'''
STREAMS = '''    hdr = f"\\x1b[0m> {agent.group(1) if agent else 'build'} · fake-model"
    if "stderr" in mode:        # OpenCode 2.4.5: the header on stderr, the model's text on stdout
        print("I'll start with the bt-work skill", flush=True)
        print(hdr, file=sys.stderr, flush=True)
    elif "late" in mode:        # the header is there, but not first on either stream
        print("I'll start with the bt-work skill", flush=True)
        print(hdr, flush=True)
    elif "long" in mode:        # no header; a very long first line
        print("x" * 300, flush=True)
        print("y" * 300, file=sys.stderr, flush=True)
    elif "wrongrole" in mode:
        print("> implementer · fake-model", file=sys.stderr, flush=True)
    else:
        print(hdr)'''
assert HEADER in OC_HARNESS


# ------------------------------------------------------------------ #68: which stream holds the header

class SmokeStreams(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.oc.write_text(OC_HARNESS.replace(HEADER, STREAMS))

    def smoke_oc(self, mode, role="implementer"):
        self.set_config(harness_commands={"OpenCode": [sys.executable, str(self.oc), "--agent", "{role}", "{prompt}"]})
        self.roles(**{role: {"harness": "OpenCode"}})
        return self.py("smoke", "--harness", "OpenCode", "--role", role, "--timeout", "60", extra_env={"FAKE_OC": mode})

    def test_a_header_on_stderr_alone_is_ok(self):
        r = self.smoke_oc("stderr")
        self.assertEqual(self.level(r, "agent loaded:"), "OK", r.stdout)

    def test_a_header_on_stdout_is_ok(self):
        r = self.smoke_oc("")
        self.assertEqual(self.level(r, "agent loaded:"), "OK", r.stdout)

    def test_a_header_on_neither_stream_fails_and_shows_each_first_line(self):
        r = self.smoke_oc("noagent")
        self.assertEqual(self.level(r, "agent loaded:"), "FAIL", r.stdout)
        line = next(l for l in r.stdout.splitlines() if "agent loaded:" in l)
        self.assertIn("stdout:", line)
        self.assertIn("stderr:", line)
        self.assertIn("--agent {role}", line)

    def test_a_header_that_is_not_first_on_its_stream_fails(self):
        r = self.smoke_oc("late")
        self.assertEqual(self.level(r, "agent loaded:"), "FAIL", r.stdout)
        self.assertIn("I'll start with the bt-work skill", r.stdout)

    def test_the_failure_shows_the_first_line_of_each_stream_cut_short(self):
        r = self.smoke_oc("wrongrole", role="reviewer")
        self.assertEqual(self.level(r, "agent loaded:"), "FAIL", r.stdout)
        line = next(l for l in r.stdout.splitlines() if "agent loaded:" in l)
        self.assertIn("stderr: '> implementer · fake-model'", line)

    def test_the_header_must_name_the_role_being_run(self):
        r = self.smoke_oc("wrongrole", role="reviewer")
        self.assertEqual(self.level(r, "agent loaded:"), "FAIL", r.stdout)

    def test_the_run_log_holds_both_streams(self):
        self.smoke_oc("stderr")
        log = (self.proj / ".work/smoke/opencode/run.log").read_text()
        self.assertIn("I'll start with the bt-work skill", log)
        self.assertIn("> implementer · fake-model", log)

    def test_a_long_first_line_is_cut(self):
        r = self.smoke_oc("long")
        line = next(l for l in r.stdout.splitlines() if "agent loaded:" in l)
        for ch in "xy":
            self.assertIn(ch * 60, line)
            self.assertNotIn(ch * 61, line)


# ------------------------------------------------------------------ #69: a setup PR's verdict

class SetupVerdict(Sim):
    def open_setup(self, sig, head="setup/sync-9.9"):
        self.g.commit(head)
        return self.g.open_pr("Sync", "Syncs.\n\n— " + (ticket.identity_of(sig) or sig), head, "main")

    # review
    def test_the_orchestrator_may_review_its_own_setup_pr(self):
        pr = self.open_setup(SIG_CC)
        self.approve(pr)                                          # review start and approved, both as the author's role
        self.assertTrue(ticket.valid_approval(self.g.pr_view(pr), author_may_approve=True))

    def test_an_implementer_may_not_review_its_own_setup_pr(self):
        pr = self.open_setup(SIG_OC)
        with self.assertRaisesRegex(ticket.ContractError, rf"PR #{pr} was opened by implementer; a different role reviews"):
            self.oc("review", str(pr), "start")
        self.assertEqual(self.g.items[pr]["comments"], [])

    def test_the_orchestrator_may_review_an_implementers_setup_pr(self):
        pr = self.open_setup(SIG_OC)
        self.approve(pr)

    def test_the_orchestrator_may_still_not_review_its_own_ticket_pr(self):
        pr = self.open_setup(SIG_CC, head="ticket/9-x")
        with self.assertRaisesRegex(ticket.ContractError, rf"PR #{pr} was opened by orchestrator; a different role reviews"):
            self.cc("review", str(pr), "start")

    def test_a_head_that_only_looks_like_setup_is_not_exempt(self):
        pr = self.open_setup(SIG_CC, head="setup-notes")
        with self.assertRaisesRegex(ticket.ContractError, "a different role reviews"):
            self.cc("review", str(pr), "start")

    def test_the_aggregate_exception_is_unchanged(self):
        pr = self.open_setup(SIG_CC, head="batch/x-1")
        self.cc("review", str(pr), "start")
        pr2 = self.open_setup(SIG_OC, head="spec/y")
        with self.assertRaisesRegex(ticket.ContractError, "a different role reviews"):
            self.oc("review", str(pr2), "start")

    # merge
    def test_the_orchestrator_merges_its_own_setup_pr_on_its_own_verdict(self):
        pr = self.open_setup(SIG_CC)
        self.approve(pr)
        self.cc("merge", str(pr), "--owner-go-ahead", "ok")
        self.assertEqual(self.g.items[pr]["state"], "MERGED")

    def test_merge_refuses_a_setup_pr_whose_only_approval_is_its_implementer_authors_own(self):
        pr = self.open_setup(SIG_OC)
        self.approve(pr)                                          # a valid verdict, from the orchestrator ...
        for c in self.g.items[pr]["comments"]:                    # ... re-signed as the author, as a hand-posted comment could be
            c["body"] = c["body"].replace("— orchestrator", "— implementer")
        with self.assertRaisesRegex(ticket.ContractError, "from a different role than the author"):
            self.cc("merge", str(pr), "--owner-go-ahead", "ok")
        self.assertEqual(self.g.items[pr]["state"], "OPEN")

    def test_merge_refuses_the_orchestrators_own_ticket_pr_on_its_own_approval(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)                                          # valid while the implementer is the author ...
        body = self.g.items[pr]["body"]
        self.g.items[pr]["body"] = body.replace("— implementer", "— orchestrator")   # ... and not once the author is the orchestrator
        self.assertNotEqual(body, self.g.items[pr]["body"])
        with self.assertRaisesRegex(ticket.ContractError, "No valid Approved"):
            self.cc("merge", str(pr))

    def test_the_approval_after_a_base_merge_still_counts_for_the_orchestrators_setup_pr(self):
        pr = self.open_setup(SIG_CC)
        self.approve(pr)
        self.g.commit("main")                                     # main moved on, so merge brings it in first
        self.cc("merge", str(pr), "--owner-go-ahead", "ok")
        self.assertIn("Base merged by ticket.py", self.last_output)
        self.assertEqual(self.g.items[pr]["state"], "MERGED")

    # the helper and the audit
    def test_the_helper_says_who_may_post_the_verdict(self):
        f = ticket.orchestrator_may_post_own_verdict
        self.assertTrue(f("setup/sync-9.9", "orchestrator"))
        self.assertTrue(f("setup/baton", "orchestrator"))
        self.assertFalse(f("setup/sync-9.9", "implementer"))
        self.assertFalse(f("setup/sync-9.9", None))
        self.assertTrue(f("spec/x", "orchestrator"))
        self.assertTrue(f("batch/x-1", "orchestrator"))
        self.assertFalse(f("ticket/9-x", "orchestrator"))
        self.assertFalse(f("setup-notes", "orchestrator"))
        self.assertFalse(f(None, "orchestrator"))

    def test_the_audit_counts_neither_setup_pr_as_a_violation(self):
        for sig in (SIG_CC, SIG_OC):
            pr = self.open_setup(sig, head=f"setup/sync-{sig[:3]}")
            self.approve(pr)
            self.cc("merge", str(pr), "--owner-go-ahead", "ok")
        self.assertEqual(self.audit(), [])

    def test_the_audit_judges_a_merged_aggregate_by_the_helper(self):
        for head in ("spec/x", "batch/y-1"):
            self.g.commit(head)
            pr = self.g.open_pr("Agg", "Part of #1\n\n— orchestrator", head, "main")
            self.g.items[pr].update(state="MERGED", mergedAt=self.g.iso(), headRefOid=self.g.heads[head])
            self.g.items[pr]["comments"].append({"body": f"Approved\n\nHead: {self.g.heads[head]}\n\n— orchestrator · Claude Code · Y",
                                                 "createdAt": self.g.iso()})
        self.g.tick()
        found = [f for f in self.audit() if f[0] == "merged-without-approval"]
        self.assertEqual(found, [])


# ------------------------------------------------------------------ the docs say it

class DocsSayIt(unittest.TestCase):
    def doc(self, path):
        return " ".join(path.read_text().split())

    def test_review_step_1_lists_setup_prs_among_the_exceptions(self):
        text = self.doc(TPL / "docs/agents/steps/review.md")
        self.assertIn("(except an integration, batch or setup/sync PR the orchestrator opened,", text)

    def test_the_contract_says_who_approves_a_setup_pr(self):
        text = self.doc(TPL / "docs/agents/contract.md")
        self.assertIn("Setup and sync PRs (`setup/*` heads) the orchestrator opened: the same,", text)
        self.assertIn("A setup PR an implementer opened is reviewed by the other role.", text)
        self.assertIn("Contract-Version: 7.12", text)

    def test_the_setup_skill_says_who_reviews_a_sync_pr(self):
        text = self.doc(MASTER / "skills/bt-setup/SKILL.md")
        self.assertIn("A fresh reviewer reviews it (`docs/agents/steps/review.md`); the orchestrator posts the verdict and merges.", text)

    def test_maintaining_says_the_orchestrator_may_post_the_verdict(self):
        self.assertIn("after a fresh reviewer's verdict, which it may post itself", self.doc(MASTER / "MAINTAINING.md"))

    def test_the_profile_says_which_stream_holds_the_header_and_that_it_is_a_report(self):
        text = self.doc(MASTER / "harnesses/opencode.md")
        self.assertIn("On 2.4.5 the header is on stderr", text)
        self.assertIn("issue report #68 from Iron-Fellowship, 2026-12-05; not a probe we ran", text)
        self.assertIn("`setup.py smoke` checks the first line of each stream", text)

    def test_no_text_still_says_smoke_reads_the_joined_first_line(self):
        for p in (MASTER / "harnesses/opencode.md", MASTER / "skills/bt-setup/SKILL.md", MASTER / "DESIGN.md"):
            self.assertNotIn("`setup.py smoke` reads that first line", self.doc(p), p)

    def test_the_ticket_templates_with_acceptance_criteria_say_three_dots(self):
        for name in ("slice", "fix", "cleanup", "bug"):
            with self.subTest(name=name):
                self.assertIn("`git diff <base>...HEAD` (three dots)", self.doc(TPL / f"docs/agents/templates/{name}.md"))

    def test_bt_to_tickets_says_three_dots(self):
        self.assertIn('"nothing else changed" acceptance check as `git diff <base>...HEAD` (three dots, from the merge base)',
                      self.doc(TPL / "skills/bt-to-tickets/SKILL.md"))

    def test_bt_code_review_says_three_dots_in_spec_and_fit(self):
        sections = self.doc(TPL / "skills/bt-code-review/SECTIONS.md")
        spec = sections.split("## Spec")[1].split("## Fit")[0]
        fit = sections.split("## Fit")[1].split("## Proof")[0]
        self.assertIn("`git diff <base>...HEAD` (three dots, from the merge base), not two dots", spec)
        self.assertIn("The diff is the three-dot one (`git diff <base>...HEAD`)", fit)
        self.assertIn("aren't the PR's changes", self.doc(TPL / "skills/bt-code-review/SKILL.md"))

    def test_no_template_text_guides_a_two_dot_scope_diff(self):
        for p in (TPL).rglob("*.md"):
            text = p.read_text()
            self.assertIsNone(re.search(r"git diff[^`\n]*(?:<base>|origin/\S+)\s+HEAD", text), p)
            self.assertIsNone(re.search(r"git diff[^`\n]*\.\.HEAD", text.replace("...HEAD", "")), p)

    def test_design_records_the_release(self):
        text = self.doc(MASTER / "DESIGN.md")
        self.assertIn("(2026-12-05, contract 7.12).** MINOR.", text)
        self.assertIn("`orchestrator_may_post_own_verdict(head, author_role)`", text)


if __name__ == "__main__":
    unittest.main()

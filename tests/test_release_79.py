"""7.9: revert-check judges an aggregate branch (spec/* or batch/*, one merge commit per ticket PR) per merged ticket.

Runs against real git: a bare origin and a clone, with the aggregate built from real merge commits.
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_release_73 import RealRepo, git  # noqa: E402
from test_contract import ticket  # noqa: E402

VERIFY = "grep -q 'VALUE = 2' src/app.py"       # green only once the proving ticket's source is in
PROVING = {"src/app.py": "VALUE = 2\n", "tests/test_app.py": "new test\n"}
DOCS = {"notes.md": "more notes\n"}
TEST_ONLY = {"tests/test_other.py": "only a test\n"}
SOURCE_AND_TEST = {"src/other.py": "OTHER = 1\n", "tests/test_other.py": "t\n"}   # verify never looks at these


class Aggregate(RealRepo):
    def start(self, name="spec/1-a"):
        git("checkout", "-q", "-b", name, "main", cwd=self.clone)
        self.agg = name

    def merge_ticket(self, n, edits):
        """A ticket branch from the aggregate's tip, one commit, merged with a real merge commit (gh pr merge --merge)."""
        git("checkout", "-q", "-b", f"ticket/{n}", self.agg, cwd=self.clone)
        for rel, text in edits.items():
            self.write(rel, text)
        self.commit(f"ticket {n}")
        git("checkout", "-q", self.agg, cwd=self.clone)
        git("merge", "-q", "--no-ff", "-m", f"Merge ticket {n}", f"ticket/{n}", cwd=self.clone)

    def check(self, verify=VERIFY):
        return ticket.revert_check_refs(self.ctx({"verify_command": verify}), "main", self.agg, "agg")


class PerMergedTicket(Aggregate):
    def test_docs_only_and_test_only_merges_are_n_a(self):
        self.start()
        self.merge_ticket(1, DOCS)
        self.merge_ticket(2, {"docs/a.md": "a\n"})
        self.merge_ticket(3, TEST_ONLY)
        code, line, tail = self.check(verify="true")
        self.assertEqual(code, 0)
        self.assertTrue(line.startswith("Revert check: n/a (every merged ticket"), line)
        self.assertEqual(tail, [])
        self.assertFalse(ticket.revert_check_proved_nothing(line))

    def test_the_whole_diff_would_have_failed_this_aggregate(self):
        self.start()
        self.merge_ticket(1, DOCS)
        self.merge_ticket(2, TEST_ONLY)
        code, line, _ = ticket.revert_check_refs(self.ctx({"verify_command": "true"}), "main", self.agg, "whole")
        self.assertEqual(code, 0, "per-ticket makes it n/a")
        self.assertIn("every merged ticket", line)

    def test_a_ticket_whose_tests_dont_fail_with_its_source_reverted_fails_the_aggregate_and_is_named(self):
        self.start()
        self.merge_ticket(1, PROVING)
        self.merge_ticket(2, DOCS)
        self.merge_ticket(3, SOURCE_AND_TEST)
        sha = git("rev-parse", "--short=7", "HEAD", cwd=self.clone)
        code, line, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(line, f"Revert check: FAILED: verify passes with the change reverted (merge {sha}: Merge ticket 3)")
        self.assertTrue(ticket.revert_check_proved_nothing(line))

    def test_verify_failing_on_the_tip_is_refused_once_and_names_no_ticket(self):
        self.start()
        self.merge_ticket(1, SOURCE_AND_TEST)
        self.merge_ticket(2, PROVING)
        code, line, _ = self.check(verify="test ! -e src/other.py")
        self.assertEqual((code, line), (1, "Revert check: n/a (verify fails on the head: exit 1)"))

    def branch_from(self, n, edits):
        """A ticket branch from the aggregate's tip that is not merged yet (so two can run in parallel)."""
        git("checkout", "-q", "-b", f"ticket/{n}", self.agg, cwd=self.clone)
        for rel, text in edits.items():
            self.write(rel, text)
        self.commit(f"ticket {n}")
        git("checkout", "-q", self.agg, cwd=self.clone)

    def land(self, n):
        git("merge", "-q", "--no-ff", "-m", f"Merge ticket {n}", f"ticket/{n}", cwd=self.clone)

    def test_a_later_test_only_ticket_that_neuters_an_earlier_test_is_refused(self):
        self.start()
        self.merge_ticket(1, {"src/app.py": "VALUE = 2\n", "tests/check.sh": "grep -q 'VALUE = 2' src/app.py\n"})
        self.merge_ticket(2, {"tests/check.sh": "true\n"})
        sha = git("rev-parse", "--short=7", "HEAD~1", cwd=self.clone)
        code, line, _ = self.check(verify="sh tests/check.sh")
        self.assertEqual((code, line), (1, f"Revert check: FAILED: verify passes with the change reverted (merge {sha}: Merge ticket 1)"))

    def test_two_parallel_tickets_that_fail_together_on_the_tip_are_refused(self):
        self.start()
        self.branch_from("a", {"src/a.py": "a\n", "tests/ta": "x\n"})
        self.branch_from("b", {"src/b.py": "b\n", "tests/tb": "x\n"})
        self.land("a")
        self.land("b")
        verify = ("! { [ -e src/a.py ] && [ -e src/b.py ]; } && { [ ! -e tests/ta ] || [ -e src/a.py ]; } "
                  "&& { [ ! -e tests/tb ] || [ -e src/b.py ]; }")
        code, line, _ = self.check(verify=verify)
        self.assertEqual((code, line), (1, "Revert check: n/a (verify fails on the head: exit 1)"))

    def test_verify_runs_once_on_the_tip_and_once_per_mixed_ticket(self):
        self.start()
        self.merge_ticket(1, DOCS)
        self.merge_ticket(2, PROVING)
        self.merge_ticket(3, TEST_ONLY)
        self.merge_ticket(4, {"src/old.py": "OLD = 2\n", "tests/test_b.py": "b\n"})
        verify = "echo x >> ../runs.log; grep -q 'VALUE = 2' src/app.py && { [ ! -e tests/test_b.py ] || grep -q 'OLD = 2' src/old.py; }"
        code, line, _ = self.check(verify=verify)
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 2 proved, 2 n/a)"))
        self.assertEqual((self.clone / ".work/tmp/runs.log").read_text().count("x"), 3, "tip plus two mixed tickets")

    def test_the_tail_is_the_last_proving_tickets(self):
        self.start()
        self.merge_ticket(1, PROVING)
        self.merge_ticket(2, {"src/old.py": "OLD = 2\n", "tests/test_b.py": "b\n"})
        verify = ("echo \"app=$(cat src/app.py) old=$(cat src/old.py)\"; grep -q 'VALUE = 2' src/app.py "
                  "&& { [ ! -e tests/test_b.py ] || grep -q 'OLD = 2' src/old.py; }")
        code, line, tail = self.check(verify=verify)
        self.assertEqual(code, 0)
        self.assertEqual(tail, ["app=VALUE = 2 old=OLD = 1"])

    def test_a_ticket_that_merged_a_newer_main_does_not_count_mains_source_as_its_own(self):
        self.start()
        self.merge_ticket(1, PROVING)
        git("checkout", "-q", "main", cwd=self.clone)
        self.write("src/main_only.py", "M\n")
        self.commit("main moves")
        self.branch_from(2, TEST_ONLY)
        git("checkout", "-q", "ticket/2", cwd=self.clone)
        git("merge", "-q", "--no-ff", "-m", "main into ticket", "main", cwd=self.clone)
        git("checkout", "-q", self.agg, cwd=self.clone)
        self.land(2)
        code, line, _ = self.check()
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 1 proved, 1 n/a)"))

    def test_a_ticket_whose_changes_were_edited_by_a_later_ticket_cannot_be_reversed_and_is_refused(self):
        self.start()
        self.merge_ticket(1, PROVING)
        self.merge_ticket(2, {"src/app.py": "VALUE = 3\n", "tests/test_two.py": "two\n"})
        sha = git("rev-parse", "--short=7", "HEAD~1", cwd=self.clone)
        code, line, _ = self.check(verify="grep -q 'VALUE = [23]' src/app.py")
        self.assertEqual(code, 1)
        self.assertEqual(line, "Revert check: n/a (verify can't run with the change reverted: the ticket's changes "
                               f"don't reverse cleanly at the tip) (merge {sha}: Merge ticket 1)")
        self.assertTrue(ticket.revert_check_proved_nothing(line))

    def test_a_command_that_cannot_run_with_a_ticket_reverted_proves_nothing(self):
        self.start()
        self.merge_ticket(1, PROVING)
        sha = git("rev-parse", "--short=7", "HEAD", cwd=self.clone)
        code, line, _ = self.check(verify="grep -q 'VALUE = 2' src/app.py || exit 127")
        self.assertEqual((code, line), (1, f"Revert check: n/a (verify can't run with the change reverted: exit 127) (merge {sha}: Merge ticket 1)"))

    def test_a_revert_of_a_ticket_is_refused_not_passed(self):
        self.start()
        self.merge_ticket(1, PROVING)
        m1 = git("rev-parse", "HEAD", cwd=self.clone)
        git("checkout", "-q", "-b", "revert-1", self.agg, cwd=self.clone)
        git("revert", "--no-edit", "-m", "1", m1, cwd=self.clone)
        git("checkout", "-q", self.agg, cwd=self.clone)
        git("merge", "-q", "--no-ff", "-m", "Merge revert", "revert-1", cwd=self.clone)
        code, line, _ = self.check(verify="! grep -q 'new test' tests/test_app.py || grep -q 'VALUE = 2' src/app.py")
        self.assertEqual(code, 1)
        self.assertTrue(ticket.revert_check_proved_nothing(line), line)

    def test_a_batch_merged_into_a_spec_is_judged_by_its_own_tickets(self):
        self.start("spec/1-a")
        git("checkout", "-q", "-b", "batch/1", "spec/1-a", cwd=self.clone)
        self.agg = "batch/1"
        self.merge_ticket(1, PROVING)
        self.merge_ticket(2, DOCS)
        git("checkout", "-q", "spec/1-a", cwd=self.clone)
        git("merge", "-q", "--no-ff", "-m", "Merge batch", "batch/1", cwd=self.clone)
        self.agg = "spec/1-a"
        self.assertEqual(len(ticket.expand_merges(self.ctx().r, ticket.aggregate_merges(self.ctx().r, "main", "HEAD"))), 2)
        code, line, _ = self.check()
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 1 proved, 1 n/a)"))

    def test_one_proving_ticket_and_the_rest_n_a_is_proved_per_merged_ticket(self):
        self.start()
        self.merge_ticket(1, DOCS)
        self.merge_ticket(2, PROVING)
        self.merge_ticket(3, TEST_ONLY)
        code, line, _ = self.check()
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 1 proved, 2 n/a)"))
        self.assertFalse(ticket.revert_check_proved_nothing(line))

    def test_two_proving_tickets_are_counted(self):
        self.start()
        self.merge_ticket(1, PROVING)
        self.merge_ticket(2, {"src/old.py": "OLD = 2\n", "tests/test_b.py": "b\n"})
        verify = "grep -q 'VALUE = 2' src/app.py && { [ ! -e tests/test_b.py ] || grep -q 'OLD = 2' src/old.py; }"
        code, line, _ = self.check(verify=verify)
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 2 proved, 0 n/a)"))

    def test_the_base_merged_in_is_skipped(self):
        self.start()
        self.merge_ticket(1, PROVING)
        git("checkout", "-q", "main", cwd=self.clone)
        self.write("notes.md", "main moved\n")
        self.write("src/main_only.py", "M = 1\n")
        self.commit("main moves")
        git("checkout", "-q", self.agg, cwd=self.clone)
        git("merge", "-q", "--no-ff", "-m", "Merge main into spec", "main", cwd=self.clone)
        self.assertEqual(len(ticket.aggregate_merges(self.ctx().r, "main", "HEAD")), 1, "only the ticket merge")
        # judged as a unit, the base merge would bring source (main_only.py) with no test: the whole-diff check would too
        code, line, _ = self.check()
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 1 proved, 0 n/a)"))

    def test_a_branch_with_no_merges_has_no_per_ticket_path(self):
        self.start()
        git("checkout", "-q", "main", cwd=self.clone)
        self.write("notes.md", "main moved\n")
        self.commit("main moves")
        git("checkout", "-q", self.agg, cwd=self.clone)
        self.write("notes.md", "spec note\n")
        self.commit("spec direct")
        self.assertEqual(ticket.aggregate_merges(self.ctx().r, "main", "HEAD"), [])

    def test_a_non_merge_commit_on_the_chain_falls_back_to_the_whole_diff(self):
        self.start()
        self.merge_ticket(1, DOCS)
        self.write("tests/test_direct.py", "direct\n")
        self.commit("a direct commit")
        self.assertEqual(ticket.aggregate_merges(self.ctx().r, "main", "HEAD"), [])
        code, line, _ = self.check(verify="true")
        self.assertEqual((code, line), (1, "Revert check: FAILED: verify passes with the change reverted"),
                         "whole diff has docs and a test, and verify stays green: no merge named")

    def test_a_plain_ticket_branch_is_judged_on_its_whole_diff(self):
        self.push_branch("ticket/9-x", PROVING)
        code, line, _ = ticket.revert_check_refs(self.ctx({"verify_command": VERIFY}), "main", "origin/ticket/9-x", "t")
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (exit 1)"))

    def test_review_approved_takes_the_new_lines_and_refuses_the_named_failure(self):
        for line in ("Revert check: n/a (every merged ticket: no test files or no non-test files changed)",
                     "Revert check: verify fails with the change reverted (per merged ticket: 1 proved, 2 n/a)",
                     "- **Revert check:** `verify fails with the change reverted (per merged ticket: 3 proved, 0 n/a)`"):
            with self.subTest(line=line):
                self.assertFalse(ticket.revert_check_proved_nothing(line))
        for line in ("Revert check: FAILED: verify passes with the change reverted (merge abc1234: Merge pull request #4)",
                     "Revert check: n/a (verify fails on the head: exit 1) (merge abc1234: x)",
                     "Revert check: n/a (verify can't run with the change reverted: exit 127) (merge abc1234: x)"):
            with self.subTest(line=line):
                self.assertTrue(ticket.revert_check_proved_nothing(line))


if __name__ == "__main__":
    unittest.main()

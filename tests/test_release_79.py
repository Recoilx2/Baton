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

    def test_a_ticket_whose_head_fails_verify_is_named_too(self):
        self.start()
        self.merge_ticket(1, SOURCE_AND_TEST)
        self.merge_ticket(2, PROVING)
        code, line, _ = self.check(verify="test ! -e src/other.py")
        self.assertEqual(code, 1)
        self.assertRegex(line, r"^Revert check: n/a \(verify fails on the head: exit 1\) \(merge [0-9a-f]{7}: Merge ticket 1\)$")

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

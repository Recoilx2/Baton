"""A ticket that declares it changes no file (its Safety section) is handed off, reviewed and closed with no PR."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_scenarios import SIG_CC, Sim, pr_body, ticket  # noqa: E402

REPORT = "https://github.com/o/baton/issues/72"

CLEANUP = """Type: cleanup
Part of: none
Blocked by: none

## What and why
The retro found a fault in a Baton-owned file; file it upstream and link it.

## Exact targets
The upstream issue tracker.

## Safety
{safety}

## Acceptance criteria
- [ ] The report is filed and linked (proof: `gh issue view` shows it)

## Out of scope
Any file in this repository.
"""
NO_FILES = "No file changes."
EDITS = "Back up the old file first."
NOTE = "**Status:** done\n**Effect:** The report is filed.\n**Did:** Filed " + REPORT + "\n**State:** no file changed\n" \
       "**Proof:** the issue exists\n**Decisions:** none\n**Left:** none\n**Next:** Close it.\n**Questions:** none\n"


class NoFileChange(Sim):
    def filed(self, safety: str) -> int:
        self.cc("new", "--title", "File the report", "--file", self.file(CLEANUP.format(safety=safety)))
        n = max(self.g.items)
        self.cc("check", str(n), "--promote")
        self.oc("claim", str(n))
        return n

    def empty_pr(self, n: int) -> int:
        branch = self.branch_of(n)
        self.g.commit(branch, "main")
        return self.g.open_pr(f"{branch}: nothing", pr_body(n, 1).replace("Part of #1", "Part of none"), branch, "main")

    # the one function ----------------------------------------------------------
    def test_the_declaration_is_read_from_the_safety_section_of_a_file_changing_type(self):
        self.assertTrue(ticket.no_file_change(CLEANUP.format(safety=NO_FILES)))
        self.assertTrue(ticket.no_file_change(CLEANUP.format(safety="- no file change at all")))
        self.assertFalse(ticket.no_file_change(CLEANUP.format(safety=EDITS)))
        self.assertFalse(ticket.no_file_change(CLEANUP.format(safety=EDITS).replace("Any file", "No file changes. Any file")))
        self.assertFalse(ticket.no_file_change(CLEANUP.format(safety=NO_FILES).replace("Type: cleanup", "Type: decision")))

    # handoff -------------------------------------------------------------------
    def test_done_handoff_with_no_pr_is_accepted(self):
        n = self.filed(NO_FILES)
        self.oc("handoff", str(n), "--file", self.file(NOTE))
        self.assertEqual(self.status(n), ["needs-review"])

    def test_done_handoff_with_no_pr_is_refused_for_a_ticket_that_changes_files(self):
        n = self.filed(EDITS)
        with self.assertRaises(ticket.ContractError):
            self.oc("handoff", str(n), "--file", self.file(NOTE))
        self.assertEqual(self.status(n), ["in-progress"])

    # close ---------------------------------------------------------------------
    def test_orchestrator_is_told_to_close_it_and_closes_it_on_the_note(self):
        n = self.filed(NO_FILES)
        self.oc("handoff", str(n), "--file", self.file(NOTE))
        self.assertIn(f"ticket.py close {n} --reason completed", self.next_for(SIG_CC, "orchestrator"))
        self.cc("close", str(n), "--reason", "completed", "--note", REPORT)
        self.assertEqual(self.g.items[n]["state"], "CLOSED")
        self.assertEqual(self.g.items[n]["stateReason"], "COMPLETED")
        self.assertIn(REPORT, self.g.items[n]["comments"][-1]["body"])
        self.assertNotIn(f"Close #{n}", self.next_for(SIG_CC, "orchestrator"))
        self.assert_clean()

    def test_close_needs_the_url_of_the_note(self):
        n = self.filed(NO_FILES)
        self.oc("handoff", str(n), "--file", self.file(NOTE))
        with self.assertRaises(ticket.ContractError):
            self.cc("close", str(n), "--reason", "completed")
        self.assertEqual(self.g.items[n]["state"], "OPEN")

    def test_a_ticket_that_changes_files_still_needs_a_commit_on_main(self):
        n = self.filed(EDITS)
        with self.assertRaises(ticket.ContractError):
            self.cc("close", str(n), "--reason", "completed", "--note", REPORT)
        self.assertEqual(self.g.items[n]["state"], "OPEN")

    # an empty PR ---------------------------------------------------------------
    def test_an_empty_pr_does_not_block_closing_and_goes_with_the_ticket(self):
        n = self.filed(NO_FILES)
        pr = self.empty_pr(n)
        self.oc("handoff", str(n), "--file", self.file(self.done(pr)))
        self.cc("close", str(n), "--reason", "completed", "--note", REPORT)
        self.assertEqual(self.g.items[n]["state"], "CLOSED")
        self.assertEqual(self.g.items[pr]["state"], "CLOSED")


if __name__ == "__main__":
    unittest.main()

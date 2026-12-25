"""`report` tells the owner the same things `card` does, and project.json's Small fixes spec is read one way."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import ticket  # noqa: E402
from test_scenarios import PROJECT, SIG_CC, Sim  # noqa: E402


class ReportWaiting(Sim):
    def waiting(self, text):
        return text.split("## Waiting on you")[1].split("##")[0]

    def test_report_and_card_name_the_same_stuck_ticket(self):
        self.plan()
        self.oc("claim", "2")
        self.oc("set", "2", "needs-info", "--note", "Which API do we stub?")
        self.cc("card")
        card = self.last_output
        self.cc("report")
        self.assertIn("#2 Cut chapters", card)
        self.assertIn("#2 Cut chapters", self.waiting(self.last_output))

    def test_report_still_lists_a_handoff_without_red_proof(self):
        self.plan()
        self.g.raw_comment(2, ticket.format_comment("Handoff", "Next: review\nNo red proof: test and fix share one commit", SIG_CC))
        self.cc("report")
        self.assertIn("test and fix share one commit", self.waiting(self.last_output))


class StandingSpecInProjectJson(Sim):
    def test_a_boolean_is_not_an_issue_number(self):
        with self.assertRaisesRegex(ticket.ContractError, "small_fixes_spec must be an issue number"):
            self.run_as(SIG_CC, "quick", "--title", "Fix typo", "--what", "The README says 'teh'.",
                        "--verify", "grep -c teh README.md", project=dict(PROJECT, small_fixes_spec=True))


if __name__ == "__main__":
    unittest.main()

"""`ticket.py close` on a ticket with a live claim ends the claim itself and never makes the ticket ready (Baton issue #66)."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import ticket  # noqa: E402
from test_scenarios import Sim  # noqa: E402


class CloseLiveClaim(Sim):
    def state(self, n):
        return self.g.items[n]["state"]

    def test_closing_a_ticket_with_a_live_claim_releases_it_without_making_it_ready(self):
        self.plan()
        self.oc("claim", "2")
        self.cc("close", "2", "--reason", "not-planned", "--note", "not needed")
        self.assertIn("had a live claim", self.last_output)
        self.assertIn("implementer", self.last_output, "names who held the claim")
        self.assertEqual(self.state(2), "CLOSED")
        self.assertEqual(len(ticket.keyword_comments(self.g.items[2]["comments"], "Claim released")), 1)
        self.assertNotIn("ready-for-agent", self.status(2), "a loop must not be able to re-dispatch it")
        self.assertIsNone(ticket.active_claim(self.g.items[2]["comments"]))

    def test_a_refused_close_leaves_the_claim_alone(self):
        self.plan()
        self.oc("claim", "2")
        with self.assertRaisesRegex(ticket.ContractError, "closes as completed only when --commit is on"):
            self.cc("close", "2", "--reason", "completed")
        self.assertEqual(self.state(2), "OPEN")
        self.assertEqual(ticket.keyword_comments(self.g.items[2]["comments"], "Claim released"), [])
        self.assertIsNotNone(ticket.active_claim(self.g.items[2]["comments"]), "the claimant can still hand off")

    def test_a_ticket_nobody_holds_closes_as_before(self):
        self.plan()
        self.cc("close", "3", "--reason", "wontfix", "--note", "not needed")
        self.assertEqual(self.state(3), "CLOSED")


if __name__ == "__main__":
    unittest.main()

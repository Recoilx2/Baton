"""`ticket.py close` refuses a ticket whose claim is live, so no session runs on after its ticket is closed (Baton issue #66)."""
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

    def test_a_ticket_with_a_live_claim_is_not_closed_and_the_refusal_names_the_release(self):
        self.plan()
        self.oc("claim", "2")
        with self.assertRaises(ticket.ContractError) as e:
            self.cc("close", "2", "--reason", "not-planned", "--note", "not needed")
        self.assertIn("ticket.py release 2", str(e.exception))
        self.assertIn("implementer", str(e.exception), "names who holds the claim")
        self.assertEqual((self.state(2), self.status(2)), ("OPEN", ["in-progress"]))
        self.assertEqual(ticket.keyword_comments(self.g.items[2]["comments"], "Closed"), [], "nothing was written")

    def test_after_the_release_the_close_goes_through(self):
        self.plan()
        self.oc("claim", "2")
        self.cc("release", "2")
        self.cc("close", "2", "--reason", "not-planned", "--note", "not needed")
        self.assertEqual(self.state(2), "CLOSED")

    def test_a_ticket_nobody_holds_closes_as_before(self):
        self.plan()
        self.cc("close", "3", "--reason", "wontfix", "--note", "not needed")
        self.assertEqual(self.state(3), "CLOSED")


if __name__ == "__main__":
    unittest.main()

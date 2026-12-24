"""`batch start` records the batch target on its tickets before any of them can be claimed (Baton issue #69)."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import SLICE  # noqa: E402
from test_scenarios import SPEC, SPEC_BRANCH, Sim  # noqa: E402

batch = sys.modules["ticketlib.batch"]


class BatchStartOrder(Sim):
    def setUp(self):
        super().setUp()
        self.cc("new", "--title", "Chapters from units", "--file", self.file(SPEC))
        self.approve_spec()
        self.cc("integration", "--spec", "1")
        self.cc("new", "--title", "Cut chapters", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.claimed_at = []

    def claim_the_moment_it_is_promoted(self):
        """An implementer claiming #2 in the instant `batch start` makes it ready, as a relay's poll does."""
        real = batch.promote_issue

        def promote_then_claim(ctx, issue, *rest):
            real(ctx, issue, *rest)
            self.oc("claim", str(issue["number"]))
            self.claimed_at.append(dict(l.split(": ", 1) for l in self.last_output.splitlines() if ": " in l))
        return mock.patch.object(batch, "promote_issue", promote_then_claim)

    def test_a_ticket_claimed_at_once_has_the_batch_branch_as_its_base(self):
        with self.claim_the_moment_it_is_promoted():
            self.batch_start("2")
        target = self.last_output.strip()
        self.assertTrue(target.startswith("batch/1-"), target)
        self.assertEqual([c["Base"] for c in self.claimed_at], [target])
        self.assertNotEqual(self.claimed_at[0]["Base"], SPEC_BRANCH)


if __name__ == "__main__":
    unittest.main()

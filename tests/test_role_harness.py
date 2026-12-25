"""One reader for "which harness does this role run on", and the relay pid file that says who is alive."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import ticket  # noqa: E402  (puts the template's agents folder on sys.path)

import harness  # noqa: E402
import job  # noqa: E402

session = sys.modules["ticketlib.session"]


class Ctx:
    def __init__(self, roles, root=None):
        self.project, self.root = {"roles": roles}, root


class RoleHarness(unittest.TestCase):
    def test_it_is_lower_cased_and_empty_when_unset(self):
        roles = {"orchestrator": {"harness": " Claude Code "}, "reviewer": {"model": "m"}, "implementer": "oops"}
        for source in (roles, {"roles": roles}):
            self.assertEqual(harness.role_harness(source, "orchestrator"), "claudecode")
            for role in ("reviewer", "implementer", "reviewer2"):
                self.assertEqual(harness.role_harness(source, role), "")
        self.assertEqual(harness.role_harness({"roles": None}, "orchestrator"), "")

    def test_the_implementer_is_on_another_harness_whatever_the_case(self):
        for spelled in ("claude code", "ClaudeCode", " claudecode "):
            self.assertFalse(session.two_harness(Ctx({"orchestrator": {"harness": "Claude Code"},
                                                      "implementer": {"harness": spelled}})), spelled)
        self.assertTrue(session.two_harness(Ctx({"orchestrator": {"harness": "Claude Code"},
                                                 "implementer": {"harness": "OpenCode"}})))
        self.assertFalse(session.two_harness(Ctx({"orchestrator": {"harness": "Claude Code"}})), "no implementer harness")


class RelayPidFile(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.root)
        self.state = job.state_dir(self.root, "relay", per_worktree=False)

    def test_a_pid_file_counts_only_while_its_process_is_the_one_that_wrote_it(self):
        mine = self.state / "implementer#1.pid"
        mine.write_text(json.dumps({"pid": os.getpid(), "start": job.process_start(os.getpid())}))
        reused = self.state / "implementer#2.pid"
        reused.write_text(json.dumps({"pid": os.getpid(), "start": "another process"}))
        for name, text in (("implementer#3.pid", "not json"), ("implementer#4.pid", str(os.getpid())),
                           ("implementer#5.pid", json.dumps({"pid": 2 ** 22 + 12345}))):
            (self.state / name).write_text(text)
        self.assertEqual(job.live_pid(mine), os.getpid())
        self.assertEqual(session.live_relays(Ctx({}, self.root)), ["implementer#1"])
        for dead in (reused, *(self.state / f"implementer#{n}.pid" for n in (3, 4, 5)), self.state / "none.pid"):
            self.assertIsNone(job.live_pid(dead), dead.name)


if __name__ == "__main__":
    unittest.main()

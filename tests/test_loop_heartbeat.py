"""A session whose routine loop is alive is not a session that ended, however long the loop's job runs (Baton issue #70)."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import test_relay  # noqa: E402  (a module, not its names: its tests are not collected here)
from test_contract import TPL, load  # noqa: E402

relay = test_relay.relay
watch = load("watch", TPL / "tools/agents/watch.py")
reports = sys.modules["ticketlib.reports"]
STALE = 30.0        # seconds: what a project's watch_stale_minutes comes to, in this test


class LoopKeepsTheSessionAlive(test_relay.RelayBase):
    def setUp(self):
        super().setUp()
        reports.heartbeat_file(self.proj).parent.mkdir(parents=True, exist_ok=True)
        reports.heartbeat_file(self.proj).write_text(f"{time.time() - 10 * STALE:.3f}\n")     # a job has run far past the threshold

    def gone(self):
        return watch.session_gone(self.proj, {}, STALE, time.time() - 10 * STALE)

    def test_a_stale_heartbeat_with_no_loop_is_a_session_that_ended(self):
        self.assertIn("no heartbeat", self.gone())

    def test_a_stale_heartbeat_while_the_loop_is_alive_is_not(self):
        loop = relay.Files(self.proj, relay.LOOP_ID)
        loop.lock()
        self.addCleanup(loop.unlock)
        self.assertIsNone(self.gone())
        loop.unlock()
        self.assertIn("no heartbeat", self.gone(), "the loop ended with the session")

    def test_a_loop_that_died_leaves_its_pid_file_but_keeps_nothing_alive(self):
        loop = relay.Files(self.proj, relay.LOOP_ID)
        loop.pid.write_text('{"pid": 999999999, "start": "1"}')
        self.assertIn("no heartbeat", self.gone())

    def test_a_dead_watched_process_ends_the_session_loop_or_not(self):
        loop = relay.Files(self.proj, relay.LOOP_ID)
        loop.lock()
        self.addCleanup(loop.unlock)
        dead = {"ancestor": {"pid": 999999999, "start": "1", "comm": "claude"}}
        self.assertIn("ended", watch.session_gone(self.proj, dead, STALE, time.time()))


if __name__ == "__main__":
    unittest.main()

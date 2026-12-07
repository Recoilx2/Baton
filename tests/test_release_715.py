"""7.15: the release itself: version, design record, and the pieces that join the messaging and watcher halves.

The halves have their own files: test_release_715_messaging.py and test_release_715_watcher.py.
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_setup_session import MASTER, TPL  # noqa: E402


def doc(p) -> str:
    return " ".join(Path(p).read_text().split())


class Release(unittest.TestCase):
    def test_the_contract_is_7_15_or_later(self):
        m = re.search(r"Contract-Version: (\d+)\.(\d+)", (TPL / "docs/agents/contract.md").read_text())
        self.assertTrue(m and (int(m.group(1)), int(m.group(2))) >= (7, 15))

    def test_design_records_the_release(self):
        text = doc(MASTER / "DESIGN.md")
        self.assertIn("The owner sits above the architect; setup proposes; a watcher covers the session ending "
                      "(2026-12-06, contract 7.15).** MINOR.", text)
        self.assertIn("moving the ticket breakdown and batch approval to the orchestrator is 8.0, a MAJOR", text)
        self.assertIn("A process younger than 10 s is a per-command wrapper and isn't watched", text)
        self.assertIn("No harness's goal mode is assumed", text)

    def test_design_audience_is_the_owner_above_the_architect(self):
        text = doc(MASTER / "DESIGN.md")
        self.assertNotIn("a systems engineer talking to an architect", text)
        self.assertIn("**the head programmer to the person they report to**", text)
        self.assertIn("anything from inside is explained in the same sentence, never dropped", text)


class Joined(unittest.TestCase):
    """What neither half could do alone."""

    def test_project_json_carries_both_new_keys(self):
        cfg = json.loads((TPL / "docs/agents/project.json").read_text())
        self.assertEqual(cfg["resume_command"], "")
        self.assertEqual(cfg["watch_stale_minutes"], 30)

    def test_project_md_explains_resume_command(self):
        text = doc(TPL / "docs/agents/project.md")
        self.assertIn("`resume_command`: the line that starts a fresh orchestrator session resumed with `/bt-resume`", text)
        self.assertIn("`watch.py` gives it to the owner", text)

    def test_setup_allowlists_the_watcher_for_the_orchestrator(self):
        text = doc(MASTER / "skills/bt-setup/SKILL.md")
        self.assertIn("the orchestrator also needs `python3 tools/agents/relay.py` and `python3 tools/agents/watch.py`", text)

    def test_setup_proposes_notifications_for_the_watcher(self):
        text = doc(MASTER / "skills/bt-setup/SKILL.md")
        self.assertIn("recommend a command, so the owner hears when the orchestrator's session ends with work still going", text)


if __name__ == "__main__":
    unittest.main()

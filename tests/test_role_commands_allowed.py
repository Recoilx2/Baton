"""`setup check` warns when a harness with permission rules refuses a command Baton's skills hand one of its roles.

The commands each role runs are Baton's own knowledge; the rules are the harness's. The check holds for any harness
whose rules setup can read (an adapter, or `allowed_commands` in project.json); a harness with no rules is skipped."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_contract import TPL

SETUP = TPL / "tools/agents/setup"
RULE = lambda p, effect="allow": {"action": "shell", "resource": p, "effect": effect}
DENY = {"action": "*", "resource": "*", "effect": "deny"}
OPENCODE = [DENY, RULE("python3 tools/agents/ticket.py *"), RULE("python3 tools/agents/watch.py *"),
            RULE("python3 tools/agents/job.py verify *"), RULE("python3 tools/agents/job.py wait *"),
            RULE("git *"), RULE("gh *")]
RELAY = RULE("python3 tools/agents/relay.py *")


class RoleCommandsAllowed(unittest.TestCase):
    def project(self, harness, **extra):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / "docs/agents").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        (root / "docs/agents/.contract-manifest.json").write_text(json.dumps({"files": {}, "master_commit": "x"}))
        roles = {r: {"harness": harness, "model": "m", "effort": "high"} for r in ("orchestrator", "implementer", "reviewer")}
        (root / "docs/agents/project.json").write_text(json.dumps({"roles": roles, **extra}))
        return root

    def warnings(self, root):
        r = subprocess.run([sys.executable, str(SETUP), "check", "--quick", "--project", str(root)],
                           capture_output=True, text=True, cwd=root, timeout=120)
        line = next((l for l in r.stdout.splitlines() if l.startswith("[agents] Setup check:")), None)
        self.assertIsNotNone(line, r.stdout + r.stderr)
        return [w for w in line.split("; ") if "refuses" in w]

    def test_opencode_without_a_relay_rule_warns_and_the_rule_clears_it(self):
        root = self.project("OpenCode")
        (root / "opencode.json").write_text(json.dumps({"permissions": OPENCODE}))
        got = self.warnings(root)
        self.assertTrue(any("relay.py" in l and "orchestrator" in l for l in got), got)
        self.assertFalse(any("relay.py" in l and "implementer" in l for l in got), got)
        (root / "opencode.json").write_text(json.dumps({"permissions": OPENCODE + [RELAY]}))
        self.assertEqual(self.warnings(root), [])

    def test_a_harness_with_no_adapter_is_judged_by_the_rules_the_project_declares(self):
        allow = lambda p: {"pattern": p, "effect": "allow"}
        rules = [{"pattern": "*", "effect": "deny"}, allow("python3 tools/agents/ticket.py *"), allow("git *"), allow("gh *"),
                 allow("python3 tools/agents/job.py *"), allow("python3 tools/agents/watch.py *")]
        root = self.project("Muse Ember", allowed_commands={"muse ember": rules})
        got = self.warnings(root)
        self.assertTrue(any("relay.py" in l and "Muse Ember" in l for l in got), got)
        root = self.project("Muse Ember", allowed_commands={"muse ember": rules + [allow("python3 tools/agents/relay.py *")]})
        self.assertEqual(self.warnings(root), [])

    def test_a_harness_with_no_rules_is_not_warned_about(self):
        self.assertEqual(self.warnings(self.project("Muse Ember")), [])


if __name__ == "__main__":
    unittest.main()

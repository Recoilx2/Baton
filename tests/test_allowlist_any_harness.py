"""A ticket's Verify commands are checked against any harness's allowlist, and the shared code names no harness.

The shared check asks `setup allowlist` for each headless role's harness rules (an ordered list, the last match
winning, no match refused). A harness setup has no reader for is skipped, with setup saying so, unless the project
declares its rules as `allowed_commands` in project.json."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import re
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import SLICE, TPL  # noqa: E402
from test_scenarios import PROJECT, Sim  # noqa: E402

import harness  # noqa: E402  (test_contract puts the template's agents folder on sys.path)

SETUP = TPL / "tools/agents/setup"
GATE = "python3 -m gate.run_gate --seeds 20"
ALLOW = lambda p: {"pattern": p, "effect": "allow"}


def allowlist(root, name):
    r = subprocess.run([sys.executable, str(SETUP), "allowlist", "--harness", name, "--project", str(root)],
                       capture_output=True, text=True)
    return json.loads(r.stdout), r.stderr


class ThirdHarness(Sim):
    LOOSE = SLICE.replace("Part of: #10", "Part of: none")

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "workspace" / "demo"
        self.root.mkdir(parents=True)
        self.roles = {"orchestrator": {"harness": "Muse Ember"}, "implementer": {"harness": "Muse Ember"},
                      "reviewer": {"harness": "Muse Ember"}}

    def declare(self, rules):
        self.project = dict(PROJECT, roles=self.roles, allowed_commands=rules)

    def filed(self, verify):
        self.project = dict(PROJECT, roles=self.roles)                      # filed before anything is allowlisted
        body = self.LOOSE.replace("`python3 -m pytest tests/test_chapters.py`", verify)
        self.cc("new", "--title", "Chapters", "--file", self.file(body))
        return len(self.g.items)

    def problems(self, n):
        return self.cc("check", str(n)), self.last_output

    def test_rules_declared_in_project_json_judge_a_harness_setup_has_no_reader_for(self):
        out, ins = self.filed(f"`{GATE}`"), None
        ins = self.filed("`pytest -q tests/x.py`")
        self.declare({"muse ember": [{"pattern": "*", "effect": "deny"}, ALLOW("pytest -q *"),
                                     ALLOW("python3 tools/agents/ticket.py *")]})
        rc, err = self.problems(out)
        self.assertEqual(rc, 1)
        self.assertIn(f"Verify names `{GATE}`", err)
        self.assertIn("(Muse Ember)", err)
        self.assertEqual(self.problems(ins)[0], 0)

    def test_the_last_matching_rule_wins_and_an_ask_is_a_refusal(self):
        n = self.filed(f"`{GATE}`")
        gate = GATE + " *"
        self.declare({"Muse Ember": [ALLOW(gate), {"pattern": gate, "effect": "ask"}]})
        self.assertEqual(self.problems(n)[0], 1)
        self.declare({"Muse Ember": [{"pattern": gate, "effect": "deny"}, ALLOW(gate)]})
        self.assertEqual(self.problems(n)[0], 0)

    def test_each_part_of_a_compound_line_is_judged(self):
        n = self.filed(f"`pytest -q && {GATE}`")
        self.declare({"Muse Ember": [ALLOW("pytest -q *")]})
        rc, err = self.problems(n)
        self.assertEqual(rc, 1)
        self.assertIn(GATE, err)

    def test_a_harness_with_nothing_declared_is_skipped_quietly_and_setup_says_why(self):
        n = self.filed(f"`{GATE}`")
        self.project = dict(PROJECT, roles=self.roles)
        self.assertEqual(self.problems(n)[0], 0)
        rules, why = allowlist(self.root, "Muse Ember")
        self.assertIsNone(rules)
        self.assertRegex(why, r"no allowlist reader exists for harness 'Muse Ember'")
        harness.forget_rules()                                              # the check above already read them
        with redirect_stderr(StringIO()) as err:
            self.assertEqual(harness.refused_commands(self.root, [GATE]), [])
        self.assertEqual(err.getvalue(), "", "the runtime stays quiet: setup check says it once")

    def reads(self):
        calls = []
        real = harness._read_rules
        harness._read_rules = lambda root, name: calls.append(name) or [{"pattern": "*", "effect": "allow"}]
        self.addCleanup(setattr, harness, "_read_rules", real)
        return calls

    def test_twenty_tickets_in_one_command_read_the_rules_once(self):
        calls = self.reads()
        harness.forget_rules()
        for _ in range(20):
            harness.harness_rules(self.root, "Muse Ember")
        self.assertEqual(calls, ["Muse Ember"])

    def test_the_next_command_reads_again(self):
        self.filed("`pytest -q tests/a.py`")
        calls = self.reads()
        self.cc("check", "1")
        self.cc("check", "1")
        self.assertEqual(len(calls), 2)


class KnownHarnesses(unittest.TestCase):
    """OpenCode-shaped and Claude-shaped config give the refusals they always did (the ticket-level cases are in
    test_scenarios.py, VerifyNeedsAllowedCommands)."""

    def setUp(self):
        self.root = Path(__import__("tempfile").mkdtemp())

    def project(self, **kw):
        (self.root / "docs/agents").mkdir(parents=True, exist_ok=True)
        (self.root / "docs/agents/project.json").write_text(json.dumps(kw))

    def test_opencode_rules_are_read_in_the_generic_shape(self):
        (self.root / "opencode.json").write_text(json.dumps({"permissions": [
            {"action": "*", "resource": "*", "effect": "deny"},
            {"action": "shell", "resource": "pytest *", "effect": "allow"},
            {"action": "edit", "resource": "*", "effect": "allow"}]}))
        rules, why = allowlist(self.root, "OpenCode")
        self.assertEqual(why, "")
        self.assertEqual(rules, [{"pattern": "*", "effect": "deny"}, {"pattern": "pytest *", "effect": "allow"}])
        self.project(roles={"implementer": {"harness": "OpenCode"}})
        got = harness.refused_commands(self.root, ["pytest -q", "make all", "pytest -q && make all"])
        self.assertEqual(got, [("OpenCode", ["implementer"], "make all"), ("OpenCode", ["implementer"], "pytest -q && make all")])

    def test_opencode_without_a_broad_deny_is_not_allowlisted(self):
        (self.root / "opencode.json").write_text(json.dumps({"permissions": [
            {"action": "shell", "resource": "git *", "effect": "allow"}]}))
        self.assertEqual(allowlist(self.root, "opencode"), (None, ""))

    def test_claude_patterns_from_the_command_and_the_settings_file(self):
        self.project(roles={"implementer": {"harness": "Claude Code"}, "reviewer": {"harness": "Claude Code"}},
                     harness_commands={"Claude Code": ["claude", "-p", "{prompt}", "--allowedTools", "Bash(pytest:*),Read"]})
        (self.root / ".claude").mkdir()
        (self.root / ".claude/settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(make all)"]}}))
        rules, _ = allowlist(self.root, "Claude Code")
        self.assertEqual(rules, [ALLOW("pytest *"), ALLOW("make all")])
        got = harness.refused_commands(self.root, ["pytest", "make all", "rm -rf x"])
        self.assertEqual(got, [("Claude Code", ["implementer", "reviewer"], "rm -rf x")])

    def test_claude_with_no_allowed_tools_refuses_nothing(self):
        self.project(roles={"implementer": {"harness": "Claude Code"}})
        self.assertEqual(allowlist(self.root, "Claude Code"), (None, ""))
        self.assertEqual(harness.refused_commands(self.root, ["anything"]), [])


class SharedCodeNamesNoHarness(unittest.TestCase):
    def test_nothing_under_tools_outside_setup_names_a_harness(self):
        hits = [f"{p.relative_to(TPL)}:{i}" for p in sorted((TPL / "tools").rglob("*"))
                if p.is_file() and SETUP not in p.parents and "__pycache__" not in p.parts
                for i, l in enumerate(p.read_text(errors="replace").splitlines(), 1)
                if re.search(r"opencode|claude", l, re.I)]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()

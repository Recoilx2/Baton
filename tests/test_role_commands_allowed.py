"""`setup check` judges any harness's permission rules by one table: `ROLE_COMMANDS` (what each role must be allowed to
run) and `NEVER` (what no headless role may be allowed, because it changes the setup).

The commands are Baton's own knowledge; the rules are the harness's. The check holds for any harness whose rules setup
can read (an adapter, or `allowed_commands` in project.json); a harness with no rules is skipped. Each profile's example
allowlist must pass it."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_contract import MASTER, TPL, setup  # noqa: F401

import harness
from setup import allowlist as al

SETUP = TPL / "tools/agents/setup"
ALLOW = lambda p, effect="allow": {"pattern": p, "effect": effect}
DENY_ALL = ALLOW("*", "deny")
ROWS = sorted({c for rows in al.ROLE_COMMANDS.values() for c in rows})
RELAY = "python3 tools/agents/relay.py"
ASKS = [ALLOW("python3 tools/agents/setup *", "ask"), ALLOW("python3 *bt-setup/home.py*", "ask")]   # setup is attended
EVERYTHING = [DENY_ALL, *ASKS] + [ALLOW(c) for c in ROWS]


def jsonc(block):
    return json.loads("\n".join(re.sub(r"\s+//.*$", "", l) for l in block.splitlines() if not l.lstrip().startswith("//")))


class RoleCommandsAllowed(unittest.TestCase):
    def project(self, harness_name, rules=None, roles=("orchestrator", "implementer", "reviewer"), **extra):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / "docs/agents").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        (root / "docs/agents/.contract-manifest.json").write_text(json.dumps({"files": {}, "master_commit": "x"}))
        table = {r: {"harness": harness_name, "model": "m", "effort": "high"} for r in roles}
        declared = {"allowed_commands": {harness_name.lower(): rules}} if rules is not None else {}
        (root / "docs/agents/project.json").write_text(json.dumps({"roles": table, **declared, **extra}))
        return root

    def warnings(self, root):
        r = subprocess.run([sys.executable, str(SETUP), "check", "--quick", "--project", str(root)],
                           capture_output=True, text=True, cwd=root, timeout=120)
        line = next((l for l in r.stdout.splitlines() if l.startswith("[agents] Setup check:")), None)
        self.assertIsNotNone(line, r.stdout + r.stderr)
        return [w for w in line.split("; ") if re.search(r"refuses|rules allow|rules deny", w)]

    def test_a_missing_rule_warns_for_the_roles_that_need_it_and_the_rule_clears_it(self):
        rules = [r for r in EVERYTHING if RELAY not in r["pattern"]]
        got = self.warnings(self.project("Muse Ember", rules))
        self.assertTrue(any("relay.py" in l and "orchestrator" in l for l in got), got)
        self.assertFalse(any("relay.py" in l and "implementer" in l for l in got), got)
        self.assertEqual(self.warnings(self.project("Muse Ember", rules + [ALLOW(RELAY + " *")])), [])

    def test_an_allow_only_list_refuses_the_headless_roles_but_only_asks_the_attended_orchestrator(self):
        # Claude Code's permissions.allow is a list of approvals, not a deny-by-default list: unlisted commands ask.
        got = self.warnings(self.project("Muse Ember", [ALLOW("gh issue edit *")]))
        self.assertFalse(any("orchestrator" in l for l in got), got)
        self.assertTrue(any("implementer" in l for l in got) and any("reviewer" in l for l in got), got)
        explicit = self.warnings(self.project("Muse Ember", [ALLOW("gh issue edit *"), ALLOW(RELAY + " *", "deny")]))
        self.assertTrue(any("orchestrator" in l and "relay.py" in l for l in explicit), explicit)

    def test_every_row_is_needed_by_some_role_so_each_one_warns_when_refused(self):
        for row in ROWS:
            with self.subTest(row=row):
                rules = [r for r in EVERYTHING if r["pattern"] != row]
                self.assertTrue(any(f"`{row}`" in w for w in self.warnings(self.project("Muse Ember", rules))))

    def test_the_gh_reads_and_setup_check_are_rows_and_order_decides(self):
        base = [r for r in EVERYTHING if not r["pattern"].startswith("gh ")]
        gh_warns = lambda rules: any("gh pr view" in w for w in self.warnings(self.project("Muse Ember", rules)))
        self.assertTrue(gh_warns(base))
        self.assertTrue(gh_warns(base + [ALLOW("gh *", "ask")]))
        self.assertTrue(gh_warns([ALLOW("gh *")] + base), "a deny after the allow wins: the last matching rule decides")
        self.assertFalse(gh_warns(base + [ALLOW("gh *")]))
        rest = [r for r in EVERYTHING[3:] if "setup check" not in r["pattern"]]
        check = ALLOW("python3 tools/agents/setup check *")
        self.assertEqual(self.warnings(self.project("Muse Ember", [DENY_ALL, *ASKS, check, *rest])), [])
        got = self.warnings(self.project("Muse Ember", [DENY_ALL, check, *ASKS, *rest]))
        self.assertTrue(any("setup check" in w for w in got), got)

    def test_a_rule_that_changes_the_setup_warns_for_any_harness(self):
        for pattern in ("python3 tools/agents/setup *", "python3 *bt-setup/home.py*", "*"):
            with self.subTest(pattern):
                got = self.warnings(self.project("Muse Ember", EVERYTHING + [ALLOW(pattern)]))
                self.assertEqual(len(got), 1, got)
                self.assertIn("Muse Ember's rules allow", got[0])
        whole_job = [ALLOW("python3 tools/agents/job.py *")]   # job.py has no command that runs anything: one rule is enough
        self.assertEqual(self.warnings(self.project("Muse Ember", EVERYTHING + whole_job)), [])

    def test_a_deny_of_setups_commands_warns_and_an_ask_does_not(self):
        got = self.warnings(self.project("Muse Ember", EVERYTHING + [ALLOW("python3 tools/agents/setup sync *", "deny")]))
        self.assertTrue(any("can't approve" in w for w in got), got)
        self.assertEqual(self.warnings(self.project("Muse Ember", EVERYTHING)), [], "the deny-all then asks is fine")
        self.assertTrue(any("can't approve" in w for w in self.warnings(self.project("Muse Ember", EVERYTHING[:1] + EVERYTHING[3:]))))

    def test_a_harness_is_judged_when_a_role_or_harness_commands_names_it_and_only_then(self):
        loose = EVERYTHING + [ALLOW("python3 tools/agents/setup *")]
        root = self.project("Muse Ember", loose, roles=("orchestrator",))
        self.assertEqual(len(self.warnings(root)), 1)
        root = self.project("Muse Ember", loose, roles=(), harness_commands={"Muse Ember": ["ember", "{prompt}"]})
        self.assertEqual(len(self.warnings(root)), 1)
        root = self.project("Muse Ember", loose, roles=())
        self.assertEqual(self.warnings(root), [])

    def test_a_harness_with_no_reader_gets_one_note_for_the_full_check_and_no_warning(self):
        from setup.report import Report
        root = self.project("Muse Ember")
        rep = Report()
        al.check_role_commands(root, rep)
        self.assertEqual([lvl for lvl, _ in rep.lines], ["OK"])
        self.assertIn("Muse Ember: setup has no permission reader", rep.lines[0][1])

    def test_a_harness_with_no_rules_is_not_warned_about(self):
        self.assertEqual(self.warnings(self.project("Muse Ember")), [])

    def test_opencode_rules_are_read_from_opencode_json(self):
        root = self.project("OpenCode")
        rule = lambda p, e="allow": {"action": "shell", "resource": p, "effect": e}
        (root / "opencode.json").write_text(json.dumps({"permissions": [
            {"action": "*", "resource": "*", "effect": "deny"}, *[rule(a["pattern"], "ask") for a in ASKS],
            *[rule(c) for c in ROWS], rule("python3 tools/agents/setup *")]}))
        self.assertEqual(len(self.warnings(root)), 1)

    def test_claude_codes_bare_bash_allow_runs_anything(self):
        root = self.project("Claude Code")
        (root / ".claude").mkdir()
        (root / ".claude/settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash"]}}))
        self.assertEqual(len(self.warnings(root)), 1)

    def test_each_profile_example_allowlist_allows_every_row_and_every_command_the_skills_name(self):
        """A skill that sends a headless role to a command its profile's own example refuses is a dead end (issue #35)."""
        spans = {s for f in (TPL / "skills").glob("*/SKILL.md") for s in re.findall(r"`([^`\n]+)`", f.read_text())}
        named = sorted({re.sub(r"^(?:python3 tools/agents/)?(?=(?:ticket|job)\.py\b)", "python3 tools/agents/", s)
                        for s in spans if re.match(r"(?:python3 tools/agents/)?(?:ticket|job)\.py \S", s)})
        self.assertTrue(named, "the skills name ticket.py and job.py commands")
        oc = (MASTER / "harnesses/opencode.md").read_text()
        perms = jsonc(re.search(r"```jsonc\n(.*?)```", oc, re.S).group(1))["permissions"]
        cc = (MASTER / "harnesses/claude-code.md").read_text()
        entry = jsonc(re.search(r"```json\n(\"Claude Code\".*?)```", cc, re.S).group(1).join("{}"))["Claude Code"]
        root = self.project("Claude Code", harness_commands={"Claude Code": entry})
        examples = {"OpenCode": al.opencode_generic(perms), "Claude Code": al.claude_rules(root, "Claude Code")}
        for name, rules in examples.items():
            with self.subTest(profile=name):
                self.assertTrue(rules, name)
                refused = [c for c in [*ROWS, *named] if not harness.allowed(rules, c)]
                self.assertEqual(refused, [])
                self.assertEqual([c for c in al.NEVER if harness.allowed(rules, c)], [])


if __name__ == "__main__":
    unittest.main()

"""Baton's OpenCode plugin: setup delivers it, `check` says whether it is there, and what it calls exists.

The plugin itself is JavaScript run by OpenCode; the smoke test (test_smoke.py, and a real run on every
release) proves it fires. These tests cover the Python around it.
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_install import FixHelpers, InstalledProject, git  # noqa: E402
from setup_ns import setup  # noqa: E402

PLUGIN = ".opencode/plugins/baton.js"
TEMPLATE = Path(__file__).resolve().parent.parent / "template"


class Delivery(FixHelpers, InstalledProject):
    def sync(self):
        return self.py(self.proj / "tools/agents/setup", "sync", "--master", self.master, cwd=self.proj)

    def manifest(self):
        return json.loads((self.proj / "docs/agents/.contract-manifest.json").read_text())["files"]

    def test_install_delivers_the_plugin_and_records_it(self):
        self.install()
        self.assertEqual((self.proj / PLUGIN).read_bytes(), (TEMPLATE / PLUGIN).read_bytes())
        self.assertIn(PLUGIN, self.manifest())

    def test_sync_restores_a_missing_plugin_and_updates_an_unedited_one(self):
        self.install()
        (self.proj / PLUGIN).unlink()
        self.sync()
        self.assertTrue((self.proj / PLUGIN).is_file())
        shipped = self.master / "template" / PLUGIN
        shipped.write_text(shipped.read_text() + "// newer\n")
        self.sync()
        self.assertTrue((self.proj / PLUGIN).read_text().endswith("// newer\n"))

    def test_sync_leaves_an_edited_plugin_alone(self):
        self.install()
        (self.proj / PLUGIN).write_text("// mine\n")
        shipped = self.master / "template" / PLUGIN
        shipped.write_text(shipped.read_text() + "// newer\n")
        self.sync()
        self.assertEqual((self.proj / PLUGIN).read_text(), "// mine\n")

    def test_a_project_that_ignores_dot_opencode_gets_the_plugin_tracked(self):
        (self.proj / ".gitignore").write_text(".opencode/*\n")
        self.install()
        self.assertTrue(self.ignored(PLUGIN), "before the fix the rule hides it")
        self.assertNotIn("FAIL", self.fix())
        self.assertFalse(self.ignored(PLUGIN))
        self.assertIn(f"!{PLUGIN}", setup.block_lines(self.gitignore(), setup.managed_span(self.gitignore())))
        (self.proj / ".opencode/agents").mkdir(parents=True, exist_ok=True)
        (self.proj / ".opencode/agents/personal.md").write_text("mine\n")
        self.assertTrue(self.ignored(".opencode/agents/personal.md"), "the rest of the folder stays ignored")
        git("add", "-A", cwd=self.proj)
        self.assertEqual(git("ls-files", ".opencode", cwd=self.proj).stdout.split(), [PLUGIN])

    def test_a_plugin_hidden_by_the_ignore_rule_is_reported_before_the_fix(self):
        (self.proj / ".gitignore").write_text(".opencode/*\n")
        self.install()
        self.assertIn(PLUGIN, self.check())

    def test_check_reports_a_missing_plugin_only_for_a_project_on_opencode(self):
        self.install()
        (self.proj / PLUGIN).unlink()
        self.assertNotIn("OpenCode plugin missing", self.check())
        (self.proj / "opencode.json").write_text("{}")
        self.assertIn("OpenCode plugin missing", self.check())
        self.sync()
        self.assertNotIn("OpenCode plugin missing", self.check())

    def test_uninstall_removes_the_unedited_plugin(self):
        self.install()
        self.py(self.proj / "tools/agents/setup", "uninstall", cwd=self.proj)
        self.assertFalse((self.proj / PLUGIN).exists())


class HookLine(FixHelpers, InstalledProject):
    """`check` names Claude Code's session-start hook only for a project that uses Claude Code."""

    HOOK = "Claude Code session-start hook"

    def role_on(self, harness):
        pj = self.proj / "docs/agents/project.json"
        cfg = json.loads(pj.read_text())
        cfg["roles"] = {"implementer": {"harness": harness}}
        pj.write_text(json.dumps(cfg))

    def test_a_missing_hook_is_reported_only_for_a_project_on_claude_code(self):
        self.install()
        settings = self.proj / ".claude/settings.json"
        settings.unlink(missing_ok=True)
        self.role_on("OpenCode")
        self.assertNotIn(self.HOOK, self.check())
        self.role_on("Claude Code")
        self.assertIn(f"{self.HOOK} missing", self.check())

    def test_a_settings_file_without_the_hook_is_reported_for_a_project_on_claude_code(self):
        self.install()
        self.role_on("Claude Code")
        self.assertNotIn(f"{self.HOOK} missing", self.check())
        (self.proj / ".claude/settings.json").write_text("{}")
        self.assertIn(f"{self.HOOK} missing", self.check())


class PluginLine(unittest.TestCase):
    """`check` names the plugin only for a project that uses OpenCode, like the Claude Code hook line."""

    def setUp(self):
        import shutil
        import tempfile
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "docs/agents").mkdir(parents=True)
        (self.root / "docs/agents/project.json").write_text("{}")

    def lines(self):
        rep = setup.Report()
        setup.check_opencode_plugin(self.root, rep)
        return rep.lines

    def plugin(self, text="python3 tools/agents/setup check\n"):
        (self.root / PLUGIN).parent.mkdir(parents=True, exist_ok=True)
        (self.root / PLUGIN).write_text(text)

    def test_a_project_with_no_sign_of_opencode_gets_no_line_even_with_the_plugin(self):
        self.assertEqual(self.lines(), [])
        self.plugin()
        self.assertEqual(self.lines(), [], "sync puts the file in every project, so it proves nothing")
        self.assertFalse(setup.opencode_used(self.root))

    def test_opencode_json_makes_it_used_and_a_present_plugin_is_ok(self):
        (self.root / "opencode.json").write_text("{}")
        self.plugin()
        self.assertEqual([l for l, _ in self.lines()], ["OK"])

    def test_a_used_project_without_the_plugin_warns_and_names_the_fix(self):
        (self.root / "opencode.json").write_text("{}")
        (level, msg), = self.lines()
        self.assertEqual(level, "WARN")
        self.assertIn(PLUGIN, msg)
        self.assertIn("sync", msg)

    def test_an_emptied_or_foreign_plugin_file_does_not_count_as_present(self):
        (self.root / "opencode.json").write_text("{}")
        self.plugin("")
        self.assertEqual([l for l, _ in self.lines()], ["WARN"])

    def test_a_role_on_opencode_makes_it_used(self):
        (self.root / "docs/agents/project.json").write_text(json.dumps({"roles": {"implementer": {"harness": "OpenCode"}}}))
        self.assertEqual([l for l, _ in self.lines()], ["WARN"])

    def test_a_headless_command_on_opencode_makes_it_used(self):
        (self.root / "docs/agents/project.json").write_text(json.dumps({"harness_commands": {"OpenCode": ["opencode", "run"]}}))
        self.plugin()
        self.assertEqual([l for l, _ in self.lines()], ["OK"])


class WhatThePluginCalls(unittest.TestCase):
    """A structural lint, like the skills': every Baton path the plugin runs is a file the template ships."""

    def test_the_scripts_it_runs_exist(self):
        text = (TEMPLATE / PLUGIN).read_text()
        paths = re.findall(r'"(tools/agents/[\w/.]+)"', text)
        self.assertTrue(paths)
        for rel in paths:
            self.assertTrue((TEMPLATE / rel).exists(), rel)

    def test_the_hook_script_refuses_claude_shaped_json_the_plugin_sends(self):
        import subprocess
        call = json.dumps({"tool_name": "Bash", "tool_input": {"command": "gh pr merge 1"}, "cwd": str(TEMPLATE)})
        r = subprocess.run([sys.executable, "-B", str(TEMPLATE / "tools/agents/guard/tool_call_hook.py")],
                           input=call, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.strip())


if __name__ == "__main__":
    unittest.main()

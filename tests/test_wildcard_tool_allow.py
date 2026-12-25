"""`setup check` warns when OpenCode's rules allow every tool of an MCP server (or any other wildcard action): one of
those tools can run code outside the shell allowlist (a browser's code runner is one). Naming the tools is fine, and so
is the one wildcard the profile itself writes (Context7's)."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import tempfile
import unittest
from pathlib import Path

from test_contract import setup  # noqa: F401

DENY = {"action": "*", "resource": "*", "effect": "deny"}
allow = lambda action: {"action": action, "resource": "*", "effect": "allow"}
BASE = [DENY] + [allow(a) for a in ("read", "edit", "write", "glob", "grep", "skill")] + [
    {"action": "external_directory", "resource": r, "effect": "allow"} for r in ("*/.worktrees/*", "*/.worktrees/*/**")]


class WildcardToolAllow(unittest.TestCase):
    def check(self, rules):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "opencode.json").write_text(json.dumps({"permissions": rules}))
            rep = setup.Report()
            setup.check_opencode_permissions(root, rep)
            return [m for _, m in rep.lines]

    def test_a_wildcard_over_an_mcp_servers_tools_warns(self):
        for action in ("playwright_*", "browser*", "serena_*"):
            with self.subTest(action):
                got = self.check(BASE + [allow(action)])
                self.assertEqual(len(got), 1, got)
                self.assertIn(f"`{action}`", got[0])

    def test_naming_the_tools_and_the_profiles_own_wildcard_are_quiet(self):
        named = [allow(f"playwright_browser_{t}") for t in ("navigate", "click", "snapshot")]
        self.assertEqual(self.check(BASE + named + [allow("context7_*")]), [])

    def test_a_later_deny_of_the_same_wildcard_cancels_the_allow(self):
        self.assertEqual(self.check(BASE + [allow("playwright_*"), {**allow("playwright_*"), "effect": "deny"}]), [])

    def test_the_catch_all_allow_gets_the_code_mode_warning_only(self):
        got = self.check(BASE + [allow("*")])
        self.assertTrue(any("`execute`" in m for m in got), got)
        self.assertFalse(any("every tool matching" in m for m in got), got)


if __name__ == "__main__":
    unittest.main()

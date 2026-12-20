"""One readiness check per step: every blocker code ticket.py can raise has a row in FIXES saying who clears it."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import ast
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import TPL, ticket  # noqa: E402,F401  (importing ticket.py puts ticketlib on the path)
from ticketlib import rules  # noqa: E402

ROLES = {"orchestrator", "note", "owner", "wait", "none"}
STANDARD_FIELDS = ("pr", "title", "spec", "ticket", "branch", "why", "second", "source", "back", "base")


def codes_used() -> set[str]:
    """Every code a `Blocker("<code>", ...)` (or the `B("<code>", ...)` of merge_blockers) is built with."""
    used = set()
    for path in (TPL / "tools/agents").rglob("*.py"):
        if "setup" in path.relative_to(TPL / "tools/agents").parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("Blocker", "B") and node.args:
                used |= {c.value for c in ast.walk(node.args[0]) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
    return used


class FixesTable(unittest.TestCase):
    def test_every_code_in_use_has_a_row_and_every_row_is_in_use(self):
        used = codes_used()
        self.assertTrue(used, "the scan found no blockers")
        self.assertEqual(used - set(rules.FIXES), set(), "a blocker code with no FIXES row")
        self.assertEqual(set(rules.FIXES) - used, set(), "a FIXES row no blocker uses")

    def test_every_role_is_one_of_the_five_and_only_the_orchestrator_and_the_owner_have_a_sentence(self):
        for code, fix in rules.FIXES.items():
            self.assertIn(fix.role, ROLES, code)
            self.assertEqual(bool(fix.how), fix.role in ("orchestrator", "owner"), f"{code}: a sentence is for a job or an owner item")

    def test_every_job_sentence_formats_with_the_standard_fields(self):
        for code, fix in rules.FIXES.items():
            self.assertTrue(fix.how.format(**{f: "x" for f in STANDARD_FIELDS}) or fix.role not in ("orchestrator", "owner"), code)

    def test_a_blocker_with_no_fields_still_makes_its_job(self):
        self.assertEqual(rules.fix_job(rules.Blocker("status", "still being written")), "")
        self.assertIn("needs the go-ahead", rules.fix_job(rules.Blocker("batch-target", "needs the go-ahead", fields={
            "pr": 4, "title": "t", "ticket": 2})))

    def test_owner_only_means_something_blocks_and_only_the_owner_clears_it(self):
        owner, wait = rules.Blocker("owner", "a"), rules.Blocker("status", "b")
        self.assertFalse(rules.owner_only([]))
        self.assertTrue(rules.owner_only([owner, rules.Blocker("owner-files", "c")]))
        self.assertFalse(rules.owner_only([owner, wait]))
        self.assertEqual(rules.to_fix([owner, wait]), wait)
        self.assertIsNone(rules.to_fix([owner]))


if __name__ == "__main__":
    unittest.main()

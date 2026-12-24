"""A ticket that asks for work only the orchestrator's session can do is never made ready: the one ticket check
(`lint_ticket`, reached by `lint`, `new`, `check --promote`, `housekeep` and `next`) names it and leaves it for the orchestrator."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import SIG_CC, SLICE, ticket  # noqa: E402
from test_scenarios import DECISION, Sim  # noqa: E402

LOOSE = SLICE.replace("#10", "none")
CLEANUP = """Type: cleanup
Part of: none
Blocked by: none

## What and why
Retire a stale file.

## Exact targets
tools/old.py

## Safety
`pytest tests/` still passes.

## Acceptance criteria
- [ ] `pytest tests/` passes

## Out of scope
Anything else.
"""
SMOKE = "`python3 tools/agents/setup smoke --role reviewer` passes"
PERMISSION_FILES = ("opencode.json", ".claude/settings.json", ".claude/settings.local.json")


def with_criterion(body: str, line: str) -> str:
    return body.replace("## Out of scope", f"- [ ] {line}\n\n## Out of scope")


class Lint(unittest.TestCase):
    def problems(self, body: str) -> list[str]:
        return ticket.lint_ticket(body)

    def test_a_criterion_that_runs_setup_smoke_or_sync_is_flagged(self):
        for run in ("smoke", "sync"):
            with self.subTest(run=run):
                got = self.problems(LOOSE.replace("- [ ] gate run", f"- [ ] `python3 tools/agents/setup {run}` passes (probe)\n- [ ] gate run"))
                self.assertEqual(len(got), 1, got)
                self.assertIn(f"setup {run}", got[0])

    def test_safety_and_exact_targets_are_read_too(self):
        self.assertEqual(self.problems(CLEANUP), [])
        for section in ("Safety", "Exact targets"):
            with self.subTest(section=section):
                body = CLEANUP.replace(f"## {section}\n", f"## {section}\nRun {SMOKE}.\n")
                self.assertEqual(len(self.problems(body)), 1, section)

    def test_a_ticket_that_does_not_name_them_lints_clean(self):
        self.assertEqual(self.problems(LOOSE), [])
        self.assertEqual(self.problems(LOOSE.replace("Stage 4 prose.", f"Never {SMOKE}; setup is the orchestrator's.")), [], "Out of scope is not read")
        self.assertEqual(self.problems(LOOSE.replace("`python3 -m pytest tests/test_chapters.py`", "`python3 -m pytest tests/test_setup.py`")), [])

    def test_a_permission_file_in_touches_or_exact_targets_is_flagged(self):
        for path in PERMISSION_FILES:
            with self.subTest(path=path):
                got = self.problems(LOOSE + f"\n## Touches\nsrc/chapters.py, {path}\n")
                self.assertEqual(len(got), 1, got)
                self.assertIn(path, got[0])
                self.assertEqual(len(self.problems(CLEANUP.replace("tools/old.py", f"`{path}`"))), 1)
        self.assertEqual(len(self.problems(LOOSE + "\n## Touches\n.claude/settings*.json\n")), 1, "a glob over them names them")

    def test_other_files_are_not_permission_files(self):
        for path in ("package.json", "src/opencode.jsonc", ".claude/commands/x.md", "docs/settings.json", "tools/agents/guard/gh"):
            with self.subTest(path=path):
                self.assertEqual(self.problems(LOOSE + f"\n## Touches\n{path}\n"), [], path)

    def test_a_decision_is_the_owners_and_never_flagged(self):
        self.assertEqual(self.problems(DECISION.replace("Other fields.", f"Run {SMOKE}.")), [])


class Promotion(Sim):
    def file_both(self):
        """An ordinary ticket (#1) and one whose body asks for orchestrator-only work (#2, edited in after filing)."""
        self.cc("new", "--title", "Ordinary", "--file", self.file(LOOSE))
        self.cc("new", "--title", "Allowlist", "--file", self.file(LOOSE))
        self.g.items[2]["body"] = LOOSE + "\n## Touches\nopencode.json\n"
        self.g.raw_comment(2, "Note\n\nunrelated activity")           # the tracker copy re-reads the ticket

    def test_lint_flags_it_offline(self):
        self.assertEqual(self.cc("lint", "ticket", self.file(LOOSE)), 0)
        self.assertEqual(self.cc("lint", "ticket", self.file(with_criterion(LOOSE, f"{SMOKE} (probe)"))), 1)

    def test_new_refuses_it_and_files_nothing(self):
        with self.assertRaises(ticket.ContractError):
            self.cc("new", "--title", "Smoke", "--file", self.file(with_criterion(LOOSE, f"{SMOKE} (probe)")))
        self.assertEqual([k for k, v in self.g.items.items() if v["kind"] == "issue"], [])

    def test_check_promote_refuses_it_and_promotes_an_ordinary_ticket(self):
        self.file_both()
        self.assertEqual(self.cc("check", "2", "--promote"), 1)
        self.assertEqual(self.status(2), [])
        self.cc("check", "1", "--promote")
        self.assertEqual(self.status(1), ["ready-for-agent"])

    def test_the_routine_loop_leaves_it_unpromoted_and_names_the_reason_while_promoting_the_ordinary_ticket(self):
        self.file_both()
        self.cc("housekeep")
        self.assertIn("promoted #1", self.last_output)
        self.assertIn("#2 can't be promoted yet", self.last_output)
        self.assertEqual((self.status(1), self.status(2)), (["ready-for-agent"], []))

    def test_next_hands_it_to_the_orchestrator_with_the_reason(self):
        self.file_both()
        self.cc("housekeep")
        job = self.next_for(SIG_CC, "orchestrator")
        self.assertIn("#2", job)
        self.assertNotIn("Promote #2", job)
        self.assertEqual(self.status(2), [])


if __name__ == "__main__":
    unittest.main()

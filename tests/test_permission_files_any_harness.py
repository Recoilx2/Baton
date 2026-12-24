"""A ticket that changes a file a harness reads its permissions from is left for the orchestrator, for any harness.

Setup says which files those are (`setup permission-files`: each adapter's, plus `permission_files` in project.json
for a harness with no adapter); the shared ticket check reads that list once per command and flags a ticket whose
Touches or Exact targets match one. Every promotion path reaches it: `new`, `check --promote`, the routine loop,
`batch start`, `next`."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import SIG_CC, SLICE, TPL, ticket  # noqa: E402
from test_scenarios import PROJECT, Sim  # noqa: E402

import harness  # noqa: E402  (test_contract puts the template's agents folder on sys.path)

SETUP = TPL / "tools/agents/setup"
LOOSE = SLICE.replace("Part of: #10", "Part of: none")
THIRD = ["muse/permissions.toml", "muse/rules/*.toml"]        # a harness setup has no adapter for
KNOWN = ["opencode.json", ".claude/settings.json", ".claude/settings.local.json"]


def touching(path: str) -> str:
    return LOOSE + f"\n## Touches\n{path}\n"


def listed(root, **project):
    (root / "docs/agents").mkdir(parents=True, exist_ok=True)
    (root / "docs/agents/project.json").write_text(json.dumps(project))
    r = subprocess.run([sys.executable, str(SETUP), "permission-files", "--project", str(root)], capture_output=True, text=True)
    return json.loads(r.stdout)


class Listing(unittest.TestCase):
    def setUp(self):
        self.root = Path(__import__("tempfile").mkdtemp())

    def test_every_adapters_files_and_the_projects_own_are_listed_once(self):
        got = listed(self.root, permission_files=["muse/permissions.toml", "opencode.json"])
        self.assertTrue(set(KNOWN) <= set(got), got)
        self.assertIn("muse/permissions.toml", got)
        self.assertEqual(len(got), len(set(got)))

    def test_a_missing_or_malformed_project_list_adds_nothing(self):
        base = listed(self.root)
        self.assertEqual(sorted(base), sorted(KNOWN))
        self.assertEqual(listed(self.root, permission_files="muse.toml"), base)
        self.assertEqual(listed(self.root, permission_files=[3, None]), base)


class Refusal(Sim):
    def declare(self, files):
        self.project = dict(PROJECT, permission_files=files)

    def new(self, body):
        return self.cc("new", "--title", "T", "--file", self.file(body))

    def issues(self):
        return [k for k, v in self.g.items.items() if v["kind"] == "issue"]

    def test_a_third_harness_declaring_its_files_has_a_ticket_on_one_refused_and_an_ordinary_one_promoted(self):
        self.declare(THIRD)
        for path in ("muse/permissions.toml", "muse/rules/shell.toml", "muse/rules/*.toml", "./muse/permissions.toml"):
            with self.subTest(path=path):
                with self.assertRaises(ticket.ContractError):
                    self.new(touching(path))
                self.assertEqual(self.issues(), [])
        self.project = PROJECT                                         # filed before the file was declared
        self.new(LOOSE)
        self.new(touching("muse/permissions.toml"))
        self.declare(THIRD)
        self.assertEqual(self.cc("check", "2", "--promote"), 1)
        self.assertEqual(self.status(2), [])
        self.assertEqual(self.cc("check", "1", "--promote"), 0)
        self.assertEqual(self.status(1), ["ready-for-agent"])

    def test_the_files_of_the_known_adapters_are_flagged_with_no_declaration(self):
        for path in (*KNOWN, ".claude/settings*.json", "*.json"):
            with self.subTest(path=path):
                with self.assertRaises(ticket.ContractError):
                    self.new(touching(path))
        self.assertEqual(self.issues(), [])

    def test_exact_targets_are_read_too(self):
        body = """Type: cleanup
Part of: none
Blocked by: none

## What and why
Retire a stale file.

## Exact targets
`opencode.json`

## Safety
`pytest tests/` still passes.

## Acceptance criteria
- [ ] `pytest tests/` passes

## Out of scope
Anything else.
"""
        with self.assertRaises(ticket.ContractError):
            self.new(body)
        self.new(body.replace("opencode.json", "tools/old.py"))

    def test_other_files_and_other_sections_are_not_permission_files(self):
        self.declare(THIRD)
        for path in ("package.json", "src/opencode.jsonc", ".claude/commands/x.md", "docs/settings.json", "muse/readme.md"):
            with self.subTest(path=path):
                self.new(touching(path))
        self.new(LOOSE.replace("Stage 4 prose.", "Never touch opencode.json or muse/permissions.toml."))
        self.assertEqual(len(self.issues()), 6)

    def test_a_decision_is_the_owners_and_not_flagged(self):
        from test_scenarios import DECISION
        self.new(DECISION.replace("Part of: #1", "Part of: none") + "\n## Touches\nopencode.json\n")


class Loop(Sim):
    def file_both(self):
        """An ordinary ticket (#1) and one on a permission file (#2, edited in after filing)."""
        self.cc("new", "--title", "Ordinary", "--file", self.file(LOOSE))
        self.cc("new", "--title", "Allowlist", "--file", self.file(LOOSE))
        self.g.items[2]["body"] = touching("muse/permissions.toml")
        self.g.raw_comment(2, "Note\n\nunrelated activity")           # the tracker copy re-reads the ticket
        self.project = dict(PROJECT, permission_files=THIRD)

    def test_the_routine_loop_leaves_it_unpromoted_with_the_reason_and_promotes_the_other(self):
        self.file_both()
        self.cc("housekeep")
        self.assertIn("promoted #1", self.last_output)
        self.assertIn("#2 can't be promoted yet", self.last_output)
        self.assertIn("muse/permissions.toml", self.last_output)
        self.assertEqual((self.status(1), self.status(2)), (["ready-for-agent"], []))

    def test_next_hands_it_to_the_orchestrator_and_never_offers_it_for_promotion(self):
        self.file_both()
        self.cc("housekeep")
        job = self.next_for(SIG_CC, "orchestrator")
        self.assertIn("#2", job)
        self.assertNotIn("Promote #2", job)
        self.assertEqual(self.status(2), [])

    def test_batch_start_refuses_it(self):
        self.file_both()
        with self.assertRaises(ticket.ContractError):
            self.cc("batch", "start", "--tickets", "2", "--spec", "1")
        self.assertEqual(self.status(2), [])


class Cost(Sim):
    def reads(self):
        calls = []
        real = harness._setup_json
        harness._setup_json = lambda root, *args: calls.append(args[0]) or real(root, *args)
        self.addCleanup(setattr, harness, "_setup_json", real)
        return calls

    def board(self, n=20):
        for i in range(n):
            self.cc("new", "--title", f"T{i}", "--file", self.file(touching(f"src/mod{i}.py")))

    def test_a_board_of_twenty_reads_the_list_once_per_command(self):
        self.board()
        self.project = dict(PROJECT, permission_files=THIRD)
        calls = self.reads()
        self.cc("housekeep")
        self.assertEqual(calls.count("permission-files"), 1)
        self.assertEqual([self.status(n) for n in range(1, 21)], [["ready-for-agent"]] * 20)
        self.cc("check", "1")                                           # the next command reads afresh
        self.assertEqual(calls.count("permission-files"), 2)

    def test_a_command_with_no_path_in_its_tickets_reads_nothing(self):
        calls = self.reads()
        self.cc("new", "--title", "T", "--file", self.file(LOOSE))
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()

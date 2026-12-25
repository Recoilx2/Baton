"""What a scratch verify run counts as evidence: each run has a private user-data folder, a refused merge names the
failing tests, and a script error in a reverted run is no proof."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import ticket  # noqa: E402
from test_merge import RealRepo  # noqa: E402


class PrivateUserData(RealRepo):
    # writes a save file into the user-data folder, waits for the other run to write its own, then reads it back
    SAVE = ('d="${XDG_DATA_HOME:-$HOME/.local/share}/game"; mkdir -p "$d"; echo $$ > "$d/save.json"; sleep 1; '
            'test "$(cat "$d/save.json")" = "$$"')

    def test_parallel_scratch_verifies_do_not_share_their_save_file(self):
        shared_home = self.tmp / "home"
        shared_home.mkdir()
        wts = [self.tmp / "wt-a", self.tmp / "wt-b"]
        for wt in wts:
            wt.mkdir()
        results = {}
        env = {k: v for k, v in os.environ.items() if k != "XDG_DATA_HOME"} | {"HOME": str(shared_home)}
        with mock.patch.dict(os.environ, env, clear=True):
            runs = [threading.Thread(target=lambda wt=wt: results.update({wt.name: ticket.run_verify_in(
                ticket.Runner(self.clone), wt, self.SAVE)[0]})) for wt in wts]
            [t.start() for t in runs]
            [t.join() for t in runs]
        self.assertEqual(results, {"wt-a": 0, "wt-b": 0})

    def test_the_folder_is_inside_the_scratch_worktree_whatever_verify_says_about_home(self):
        self.push_branch("ticket/1-x", {"src/app.py": "VALUE = 2\n"})
        seen = self.tmp / "seen"
        verify = f'echo "$XDG_DATA_HOME" > {seen}'
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.tmp / "users")}):
            ticket.verify_at_head(self.ctx({"verify_command": verify}), self.pr("ticket/1-x")["headRefOid"])
        where = Path(seen.read_text().strip()).resolve()
        self.assertTrue(where.is_relative_to(self.scratch_home().resolve()), where)


class MergeRefusal(RealRepo):
    def test_a_refused_merge_names_the_failing_tests_and_the_final_count(self):
        self.push_branch("ticket/1-x", {"src/app.py": "VALUE = 2\n"})
        verify = ("echo 'FAIL suite.first :: want 1'; echo 'FAIL suite.second :: want 2'; "
                  "for i in $(seq 1 60); do echo \"leaked object $i of the engine's exit report\"; done; "
                  "echo 'TESTS 5/7'; exit 1")
        with self.assertRaises(ticket.ContractError) as e:
            ticket.verify_at_head(self.ctx({"verify_command": verify}), self.pr("ticket/1-x")["headRefOid"])
        for want in ("FAIL suite.first", "FAIL suite.second", "TESTS 5/7"):
            self.assertIn(want, str(e.exception))

    def test_a_failure_with_no_fail_line_still_shows_the_tail(self):
        self.push_branch("ticket/1-x", {"src/app.py": "VALUE = 2\n"})
        with self.assertRaisesRegex(ticket.ContractError, "the runner crashed"):
            ticket.verify_at_head(self.ctx({"verify_command": "echo the runner crashed; exit 3"}),
                                  self.pr("ticket/1-x")["headRefOid"])


class ScriptErrorIsNoProof(RealRepo):
    ERRORS = {
        "gdscript": "SCRIPT ERROR: Parse Error: Identifier \"best_move\" not declared in the current scope.",
        "shell": "sh: 1: Syntax error: \"(\" unexpected",
        "python": "Traceback (most recent call last):\n  File \"t.py\", line 3, in <module>\nNameError: name 'x' is not defined",
    }

    def test_a_script_or_parse_error_is_a_build_failure(self):
        for kind, tail in self.ERRORS.items():
            with self.subTest(kind):
                self.assertTrue(ticket.didnt_build(f"TESTS 0/0\n{tail}\n"))

    def test_an_assertion_failure_next_to_a_script_error_is_still_a_proof(self):
        self.assertEqual(ticket.didnt_build("SCRIPT ERROR: Parse Error: x\nFAIL suite.case :: want 1\n"), "")
        self.assertEqual(ticket.didnt_build("Traceback (most recent call last):\nAssertionError: 1 != 2\n"), "")

    def test_a_bare_fail_line_is_no_assertion(self):
        # Jest and Vitest print `FAIL <file>` for a suite that failed to build; Go prints `FAIL <pkg> [build failed]`.
        jest = "FAIL  src/a.test.ts\n  Test suite failed to run\n    src/a.test.ts:3:10 - error TS2305: no exported member 'x'.\n"
        self.assertTrue(ticket.didnt_build(jest))
        self.assertEqual(ticket.didnt_build(jest + "FAIL  src/b.test.ts\n  Expected: 2\n"), "", "a real assertion still proves")

    def test_a_reverted_run_ending_in_a_script_error_is_inconclusive(self):
        self.push_branch("ticket/1-x", {"src/app.py": "VALUE = 2\n", "tests/test_app.py": "new test\n"})
        verify = "grep -q 'VALUE = 2' src/app.py || { echo 'SCRIPT ERROR: Parse Error: gone'; exit 1; }"
        code, line, _ = ticket.revert_check(self.ctx({"verify_command": verify}), self.pr("ticket/1-x"))
        self.assertEqual(code, 0)
        self.assertEqual(ticket.revert_result(line), "inconclusive", line)


if __name__ == "__main__":
    unittest.main()

"""Unit tests for tests/pilot/pilot.py: no gh, no harness, no network.

Only the pure parts are tested here: aggregation, rate-limit arithmetic, result
building, compare, and command building against a sample project.json with a
`python3 -c ...` stand-in for the harness.
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_contract import TPL, load  # noqa: E402

pilot = load("pilot", Path(__file__).resolve().parent / "pilot" / "pilot.py")


def make_result():
    return pilot.build_result(
        {"total": 4, "by_api": {"graphql": 3, "rest": 1}, "by_caller": {"agent": 3, "ticket.py": 1},
         "top_cmds": [["issue view 5", 2]]},
        {"core": {"used": 10, "reset_in_between": False},
         "graphql": {"used": 20, "reset_in_between": False}},
        42.5, 3, {"exit": 0, "last_line": "41 passed"}, [8, 9], [7], True, 1, "plan.md")


class LogAggregation(unittest.TestCase):
    def make_log(self, text):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        log = tmp / "gh.log"
        log.write_text(text)
        return log

    def entries(self, *entries):
        return "".join(json.dumps(e) + "\n" for e in entries)

    def test_counts_total_api_caller_and_top_cmds(self):
        log = self.make_log(self.entries(
            {"t": 1, "api": "rest", "cmd": "api repos/o/r/issues", "pid": 1, "caller": "agent"},
            {"t": 2, "api": "graphql", "cmd": "issue view 5", "pid": 1, "caller": "ticket.py"},
            {"t": 3, "api": "graphql", "cmd": "issue view 6", "pid": 2, "caller": "agent"},
            {"t": 4, "api": "rest", "cmd": "api repos/o/r/issues", "pid": 2, "caller": "ticket.py"},
        ))
        got = pilot.aggregate_calls(log)
        self.assertEqual(got["total"], 4)
        self.assertEqual(got["by_api"], {"graphql": 2, "rest": 2})
        self.assertEqual(got["by_caller"], {"agent": 2, "ticket.py": 2})
        self.assertEqual(got["top_cmds"], [["api repos/o/r/issues", 2], ["issue view 5", 1], ["issue view 6", 1]])

    def test_bad_lines_and_a_missing_log_are_ignored(self):
        log = self.make_log("not json\n[]\n" + json.dumps({"api": "rest", "cmd": "api x", "caller": "agent"}) + "\n")
        got = pilot.aggregate_calls(log)
        self.assertEqual(got["total"], 1)
        self.assertEqual(got["by_api"]["rest"], 1)
        missing = pilot.aggregate_calls(log.parent / "absent.log")
        self.assertEqual((missing["total"], missing["top_cmds"]), (0, []))

    def test_top_cmds_are_capped_at_ten(self):
        log = self.make_log(self.entries(*({"cmd": f"cmd {i}", "api": "rest", "caller": "agent"}
                                           for i in range(12))))
        self.assertEqual(len(pilot.aggregate_calls(log)["top_cmds"]), 10)


class RateLimit(unittest.TestCase):
    def test_parse_rate_limit_and_audit_summary(self):
        text = json.dumps({"resources": {"core": {"remaining": 4999, "reset": 100},
                                         "graphql": {"remaining": 4998, "reset": 200}}})
        self.assertEqual(pilot.parse_rate_limit(text),
                         {"core": {"remaining": 4999, "reset": 100},
                          "graphql": {"remaining": 4998, "reset": 200}})
        self.assertEqual(pilot.parse_rate_limit("not json"), {})
        self.assertEqual(pilot.audit_violation_count("Audit of 3 issues and 2 PRs: 7 violation(s)\n  x"), 7)
        self.assertEqual(pilot.audit_violation_count("no summary here"), 0)

    def test_used_from_two_readings(self):
        before = {"core": {"remaining": 5000, "reset": 100}, "graphql": {"remaining": 4000, "reset": 100}}
        after = {"core": {"remaining": 4990, "reset": 100}, "graphql": {"remaining": 3995, "reset": 100}}
        self.assertEqual(pilot.rate_limit_used(before, after),
                         {"core": {"used": 10, "reset_in_between": False},
                          "graphql": {"used": 5, "reset_in_between": False}})

    def test_a_reset_in_between_is_not_a_spend(self):
        before = {"core": {"remaining": 10, "reset": 100}, "graphql": {"remaining": 4000, "reset": 100}}
        after = {"core": {"remaining": 4999, "reset": 700}, "graphql": {"remaining": 3900, "reset": 100}}
        got = pilot.rate_limit_used(before, after)
        self.assertEqual(got["core"], {"used": None, "reset_in_between": True})
        self.assertEqual(got["graphql"], {"used": 100, "reset_in_between": False})


class ResultBuilding(unittest.TestCase):
    def test_every_measured_field_is_recorded(self):
        r = make_result()
        self.assertEqual(r["gh_calls"]["total"], 4)
        self.assertEqual(r["rate_limit_used"]["graphql"]["used"], 20)
        self.assertEqual((r["wall_time"], r["audit_violations"]), (42.5, 3))
        self.assertEqual(r["verify"], {"exit": 0, "last_line": "41 passed"})
        self.assertEqual((r["new_issues"], r["new_prs"]), ([8, 9], [7]))
        self.assertEqual((r["main_moved"], r["exit_code"], r["scenario"]), (True, 1, "plan.md"))
        json.dumps(r)                                    # result.json must be serialisable

    def test_summary_is_ten_lines(self):
        lines = pilot.summary(make_result())
        self.assertEqual(len(lines), 10)
        self.assertIn("Pilot: plan.md", lines[0])
        self.assertIn("4 total", lines[3])
        self.assertIn("ticket.py 1", lines[4])
        self.assertIn("3", lines[7])


class Compare(unittest.TestCase):
    def test_prints_before_and_after_counts_side_by_side(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        before, after = tmp / "before.json", tmp / "after.json"
        a, b = make_result(), make_result()
        a["gh_calls"]["total"] = 4
        b["gh_calls"]["total"] = 9
        b["gh_calls"]["by_api"]["graphql"] = 7
        before.write_text(json.dumps(a))
        after.write_text(json.dumps(b))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rows = pilot.compare(str(before), str(after))
        text = out.getvalue()
        self.assertIn("before", text)
        self.assertIn("after", text)
        self.assertIn("delta", text)
        self.assertIn(("gh calls", 4, 9), rows)
        self.assertIn(("  graphql", 3, 7), rows)


class CommandBuilding(unittest.TestCase):
    def make_repo(self, template=None):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        repo = tmp / "repo"
        (repo / "docs/agents").mkdir(parents=True)
        (repo / "tools/agents").mkdir(parents=True)
        shutil.copy2(TPL / "tools/agents/harness.py", repo / "tools/agents/harness.py")
        cmd = template or [sys.executable, "-c", "import sys; print(sys.argv[1:])", "{model_args}", "{prompt}"]
        cfg = {
            "main_branch": "main",
            "roles": {"orchestrator": {"harness": "Fake", "model": "m", "effort": "high",
                                       "model_args": ["--fast"]}},
            "harness_commands": {"Fake": cmd},
        }
        (repo / "docs/agents/project.json").write_text(json.dumps(cfg))
        return repo

    def test_build_command_is_imported_from_the_repo_under_test(self):
        repo = self.make_repo()
        mod = pilot.load_harness(repo)
        self.assertEqual(Path(mod.__file__).resolve(), (repo / "tools/agents/harness.py").resolve())
        self.assertTrue(callable(mod.build_command))

    def test_model_args_and_prompt_are_filled(self):
        repo = self.make_repo()
        self.assertEqual(pilot.orchestrator_command(repo, "Plan it"),
                         [sys.executable, "-c", "import sys; print(sys.argv[1:])", "--fast", "Plan it"])

    def test_prompt_file_placeholder_is_filled_too(self):
        repo = self.make_repo([sys.executable, "-c", "pass", "{prompt_file}", "{model_args}", "{prompt}"])
        self.assertEqual(pilot.orchestrator_command(repo, "Do it", "/tmp/p.md"),
                         [sys.executable, "-c", "pass", "/tmp/p.md", "--fast", "Do it"])

    def test_a_role_without_a_harness_command_is_reported(self):
        repo = self.make_repo()
        cfg = json.loads((repo / "docs/agents/project.json").read_text())
        cfg["harness_commands"] = {}
        (repo / "docs/agents/project.json").write_text(json.dumps(cfg))
        with self.assertRaisesRegex(ValueError, "no harness_commands entry"):
            pilot.orchestrator_command(repo, "Do it")

    def test_duration_and_scenario_name(self):
        self.assertEqual(pilot.parse_duration("3h"), 10800)
        self.assertEqual(pilot.parse_duration("90s"), 90)
        self.assertEqual(pilot.scenario_path("plan.md"), pilot.HERE / "scenarios" / "plan.md")


if __name__ == "__main__":
    unittest.main()

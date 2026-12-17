"""Real git, only GitHub faked: the paths that broke when each piece was tested alone."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_merge import RealRepo, git, ticket  # noqa: E402
from test_setup_session import SmokeBase, git as sgit  # noqa: E402

ARGV_SCRIPT = "import json, sys\njson.dump(sys.argv[2:], open(sys.argv[1], 'w'))\n"


class SecondReviewerLaunch(SmokeBase):
    """`relay.py review --role reviewer2` and `setup smoke --role reviewer2` launch through one function."""

    def test_both_build_the_same_argv_for_the_role(self):
        script, argv_file = self.tmp / "argv_harness.py", self.tmp / "argv.json"
        script.write_text(ARGV_SCRIPT)
        self.set_config(harness_commands={"Fake": [sys.executable, str(script), str(argv_file), "--agent", "{role}",
                                                   "{model_args}", "{prompt}"]},
                        roles={"orchestrator": {"harness": "Claude Code"},
                               "reviewer": {"harness": "Fake", "model_args": ["-m", "one"]},
                               "reviewer2": {"harness": "Fake", "model_args": ["-m", "two"]}})
        (self.proj / "docs/agents/project.md").write_text(
            "# Project\n\n## Smoke test results\n\n- Fake reviewer2 verified 2026-12-04: ok\n")
        brief = self.tmp / "brief.md"
        brief.write_text("Review it.\n")
        r = subprocess.run([sys.executable, str(self.proj / "tools/agents/relay.py"), "review", "--brief", str(brief),
                            "--role", "reviewer2"], cwd=self.proj, env=dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ["PATH"]),
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        relay_argv = json.loads(argv_file.read_text())
        argv_file.unlink()
        self.py("smoke", "--harness", "Fake", "--role", "reviewer2", "--timeout", "30")
        smoke_argv = json.loads(argv_file.read_text())
        self.assertEqual(relay_argv[:4], ["--agent", "reviewer2", "-m", "two"])
        self.assertEqual(smoke_argv[:4], relay_argv[:4], "the prompts differ; the role and model words are the same")

    def test_a_smoke_with_no_role_borrows_no_model_args(self):
        script, argv_file = self.tmp / "argv_harness.py", self.tmp / "argv.json"
        script.write_text(ARGV_SCRIPT)
        self.set_config(harness_commands={"Fake": [sys.executable, str(script), str(argv_file), "--agent", "{role}",
                                                   "{model_args}", "{prompt}"]},
                        roles={"orchestrator": {"harness": "Claude Code"},
                               "implementer": {"harness": "OpenCode", "model_args": ["-m", "imp"]}})
        self.py("smoke", "--harness", "Fake", "--timeout", "30")
        self.assertNotIn("-m", json.loads(argv_file.read_text()), "another harness's model words never reach this one")


class SetupInALinkedWorktree(SmokeBase):
    """Setup commands run from an installed linked worktree work on that worktree, never the main checkout."""

    def test_extras_and_ci_use_the_worktree(self):
        wt = self.proj.parent / ".worktrees" / "demo" / "ticket-1"
        wt.parent.mkdir(parents=True)
        sgit("worktree", "add", "-q", str(wt), "-b", "ticket/1", cwd=self.proj)
        main_json = (self.proj / "docs/agents/project.json").read_text()
        r = self.py("extras", "enable", "Context7", cwd=wt)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads((wt / "docs/agents/project.json").read_text())["extras"],
                         {"Context7": ["orchestrator", "implementer"]})
        self.assertEqual((self.proj / "docs/agents/project.json").read_text(), main_json)
        r = self.py("ci", "--write", "--verify", "true", cwd=wt)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((wt / ".github/workflows/verify.yml").exists())
        self.assertFalse((self.proj / ".github/workflows/verify.yml").exists())


class PackageAddingMerge(RealRepo):
    """merge_base_in with a PR that adds a package: the scratch tree has none until install_command runs."""

    def merge(self, branch_files, install):
        self.push_branch("ticket/1-x", branch_files)
        self.write("notes.md", "main moves\n")
        self.commit("base moves")
        git("push", "-q", "origin", "main", cwd=self.clone)
        project = {"verify_command": "test ! -f package.json || test -d node_modules/newpkg"}
        if install:
            project["install_command"] = f"touch {self.tmp}/installed; mkdir -p node_modules/newpkg"
        return ticket.merge_base_in(self.ctx(project), self.pr("ticket/1-x"))

    def test_a_dependency_change_runs_the_install_before_verify(self):
        self.merge({"package.json": '{"dependencies": {"newpkg": "1"}}\n'}, install=True)
        self.assertTrue((self.tmp / "installed").exists())

    def test_without_an_install_command_it_is_refused_and_says_so(self):
        with self.assertRaisesRegex(ticket.ContractError, "scratch worktree.*install_command"):
            self.merge({"package.json": '{"dependencies": {"newpkg": "1"}}\n'}, install=False)

    def test_no_dependency_change_runs_no_install(self):
        self.merge({"src/app.py": "VALUE = 2\n"}, install=True)
        self.assertFalse((self.tmp / "installed").exists())


if __name__ == "__main__":
    unittest.main()

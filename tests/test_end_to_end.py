"""Real git, only GitHub faked: the paths that broke when each piece was tested alone."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_merge import RealRepo, git, ticket  # noqa: E402
from test_relay import RELAY_SIG, relay  # noqa: E402
from test_scenarios import LABELS, PROJECT, SPEC_BRANCH, GitRunner, Sim, run_git  # noqa: E402
from test_setup_session import SmokeBase, git as sgit  # noqa: E402

ARGV_SCRIPT = "import json, sys\njson.dump(sys.argv[2:], open(sys.argv[1], 'w'))\n"


class RealGitRunner(GitRunner):
    """GitRunner, with `ok` (merge-base, rev-parse) answered by real git too."""

    def ok(self, args):
        return self.real.ok(args) if args[0] == "git" else super().ok(args)


class RelayAfterAPush(Sim):
    """A claim refused for a reason only a git push clears must be retried with no change on the board."""

    def setUp(self):
        super().setUp()
        origin, self.root = self.tmp / "origin.git", self.tmp / "workspace" / "demo"
        run_git("init", "-q", "--bare", "-b", "main", str(origin), cwd=self.tmp)
        run_git("clone", "-q", str(origin), str(self.root), cwd=self.tmp)
        for k, v in (("user.name", "t"), ("user.email", "t@t")):
            run_git("config", k, v, cwd=self.root)
        self.commit_on_main("init")
        run_git("push", "-q", "origin", f"main:refs/heads/{SPEC_BRANCH}", cwd=self.root)
        self.commit_on_main("main moves past the spec branch")
        self.make_runner = lambda root: RealGitRunner(self.g, root)
        (self.root / "docs/agents").mkdir(parents=True)
        (self.root / "docs/agents/labels.json").write_text(json.dumps(LABELS))
        self.plan()                                              # the spec's branch exists on the fake GitHub too
        self.project = dict(PROJECT, small_fixes_spec=1)         # then it becomes the standing spec: claims check its branch
        (self.root / "docs/agents/project.json").write_text(json.dumps(self.project))
        self.ctx = ticket.Ctx(self.root, RealGitRunner(self.g, self.root), RELAY_SIG)
        self.relay = relay.Relay(self.ctx, relay.Files(self.root, "implementer#1"), RELAY_SIG, 0.01)

    def commit_on_main(self, message):
        (self.root / "n.txt").write_text(message)
        run_git("add", "n.txt", cwd=self.root)
        run_git("commit", "-q", "-m", message, cwd=self.root)
        run_git("push", "-q", "origin", "main", cwd=self.root)

    def merge_main_into_the_spec_branch(self):
        run_git("checkout", "-q", "-b", SPEC_BRANCH, f"origin/{SPEC_BRANCH}", cwd=self.root)
        run_git("merge", "-q", "--no-edit", "-X", "ours", "main", cwd=self.root)
        run_git("push", "-q", "origin", SPEC_BRANCH, cwd=self.root)
        run_git("checkout", "-q", "main", cwd=self.root)

    def claim(self):
        with contextlib.redirect_stdout(io.StringIO()):
            ticket.cmd_claim(self.ctx, argparse.Namespace(number=2))

    def test_a_claim_refused_over_a_conflict_with_main_is_retried_once_it_is_resolved(self):
        run_git("checkout", "-q", "-b", SPEC_BRANCH, f"origin/{SPEC_BRANCH}", cwd=self.root)
        (self.root / "n.txt").write_text("the spec branch's own")   # main's n.txt can't merge in cleanly
        run_git("add", "n.txt", cwd=self.root)
        run_git("commit", "-q", "-m", "spec side", cwd=self.root)
        run_git("push", "-q", "origin", SPEC_BRANCH, cwd=self.root)
        run_git("checkout", "-q", "main", cwd=self.root)
        run_git("branch", "-q", "-D", SPEC_BRANCH, cwd=self.root)
        refused = {}
        job, stamp = self.relay.wait_for_job(refused)
        self.assertIn("Build #2", job)
        with self.assertRaisesRegex(ticket.ContractError, "still behind main"):
            self.claim()
        refused[job] = stamp
        polls = []

        def sleep(seconds):                                      # idle: the first sleep is when the merge is pushed
            polls.append(seconds)
            if len(polls) == 1:
                self.merge_main_into_the_spec_branch()           # git only: nothing on the board changes
            elif len(polls) > 3:
                self.relay.files.stop.parent.mkdir(parents=True, exist_ok=True)
                self.relay.files.stop.write_text("stop")
        self.relay.sleep = sleep
        again, _ = self.relay.wait_for_job(refused)
        self.assertEqual(again, job, "the relay stayed idle with a ready ticket")
        self.claim()
        self.assertEqual(self.status(2), ["in-progress"])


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
        cfg = json.loads((self.proj / "docs/agents/project.json").read_text())
        relay_argv = relay.launch(SimpleNamespace(project=cfg), "reviewer2", "Review it.")[3:]     # past python, script, argv file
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

    def merge(self, branch_files, install, detached=False):
        self.push_branch("ticket/1-x", branch_files)
        self.write("notes.md", "main moves\n")
        self.commit("base moves")
        git("push", "-q", "origin", "main", cwd=self.clone)
        if detached:                                             # the caller's checkout is on the PR's own head
            git("checkout", "-q", "--detach", "origin/ticket/1-x", cwd=self.clone)
        project = {"verify_command": "test ! -f package.json || test -d node_modules/newpkg"}
        if install:
            project["install_command"] = f"touch {self.tmp}/installed; mkdir -p node_modules/newpkg"
        return ticket.merge_base_in(self.ctx(project), self.pr("ticket/1-x"))

    def test_a_dependency_change_runs_the_install_before_verify(self):
        self.merge({"package.json": '{"dependencies": {"newpkg": "1"}}\n'}, install=True)
        self.assertTrue((self.tmp / "installed").exists())

    def test_the_install_is_judged_by_the_scratch_tree_not_the_callers_checkout(self):
        self.merge({"package.json": '{"dependencies": {"newpkg": "1"}}\n'}, install=True, detached=True)
        self.assertTrue((self.tmp / "installed").exists())

    def test_a_dependency_the_base_gained_is_installed_when_the_callers_checkout_lacks_it(self):
        self.push_branch("ticket/1-x", {"src/app.py": "VALUE = 2\n"})        # the PR adds no package
        self.write("package.json", '{"dependencies": {"newpkg": "1"}}\n')
        self.commit("base gains a dependency")
        git("push", "-q", "origin", "main", cwd=self.clone)
        git("reset", "-q", "--hard", "HEAD~1", cwd=self.clone)               # the orchestrator's checkout is still without it
        project = {"verify_command": "test ! -f package.json || test -d node_modules/newpkg",
                   "install_command": f"touch {self.tmp}/installed; mkdir -p node_modules/newpkg"}
        ticket.merge_base_in(self.ctx(project), self.pr("ticket/1-x"))
        self.assertTrue((self.tmp / "installed").exists())

    def test_without_an_install_command_it_is_refused_and_says_so(self):
        with self.assertRaisesRegex(ticket.ContractError, "scratch worktree.*install_command"):
            self.merge({"package.json": '{"dependencies": {"newpkg": "1"}}\n'}, install=False)

    def test_verify_at_head_and_the_revert_check_install_a_pr_added_package_first(self):
        self.push_branch("ticket/1-x", {"package.json": '{"dependencies": {"newpkg": "1"}}\n', "tests/test_app.py": "new\n",
                                        "src/app.py": "VALUE = 2\n"})
        verify = "grep -q 'VALUE = 2' src/*.py && { test -z \"$(ls package.js* 2>/dev/null)\" || test -d node_modules/newpkg; }"
        project = {"verify_command": verify, "install_command": f"touch {self.tmp}/installed; mkdir -p node_modules/newpkg"}
        pr = self.pr("ticket/1-x")
        ticket.verify_at_head(self.ctx(project), pr["headRefOid"])
        self.assertTrue((self.tmp / "installed").exists())
        (self.tmp / "installed").unlink()
        code, line, _ = ticket.revert_check_unit(self.ctx(project), "main", "origin/ticket/1-x", "t")
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (exit 1)"))
        self.assertTrue((self.tmp / "installed").exists())
        with self.assertRaisesRegex(ticket.ContractError, "Verify fails.*install_command"):
            ticket.verify_at_head(self.ctx({"verify_command": verify}), pr["headRefOid"])

    def test_no_dependency_change_runs_no_install(self):
        self.merge({"src/app.py": "VALUE = 2\n"}, install=True)
        self.assertFalse((self.tmp / "installed").exists())


if __name__ == "__main__":
    unittest.main()

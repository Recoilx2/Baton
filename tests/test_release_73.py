"""7.3: revert-check, main into open branches after a setup PR, /bt-resume, the checkpoint setting, the new habits.

The git ones run against real git: a bare origin and a clone.
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import MASTER, SIG_CC, SKILLS, TPL, ticket, frontmatter  # noqa: E402


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class RealRepo(unittest.TestCase):
    """A bare origin and a clone with `main`; helpers to branch, commit and build a ctx."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.origin, self.clone = self.tmp / "origin.git", self.tmp / "clone"
        git("init", "-q", "--bare", "-b", "main", str(self.origin), cwd=self.tmp)
        git("clone", "-q", str(self.origin), str(self.clone), cwd=self.tmp)
        for k, v in (("user.name", "t"), ("user.email", "t@t")):
            git("config", k, v, cwd=self.clone)
        self.write("src/app.py", "VALUE = 1\n")
        self.write("src/old.py", "OLD = 1\n")
        self.write("tests/test_app.py", "ok\n")
        self.write("notes.md", "n\n")
        self.commit("init")
        git("push", "-q", "origin", "main", cwd=self.clone)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, rel, text):
        p = self.clone / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def commit(self, msg):
        git("add", "-A", cwd=self.clone)
        git("commit", "-q", "-m", msg, cwd=self.clone)

    def push_branch(self, name, edits, deletes=()):
        """Branch from main, apply edits ({path: text}) and deletes, push, return to main."""
        git("checkout", "-q", "-b", name, "main", cwd=self.clone)
        for rel, text in edits.items():
            self.write(rel, text)
        for rel in deletes:
            (self.clone / rel).unlink()
        self.commit(f"work on {name}")
        git("push", "-q", "origin", name, cwd=self.clone)
        git("checkout", "-q", "main", cwd=self.clone)

    def ctx(self, project=None):
        ctx = ticket.Ctx.__new__(ticket.Ctx)
        ctx.root, ctx.r, ctx.sig = self.clone, ticket.Runner(self.clone), SIG_CC
        ctx.project = dict({"main_branch": "main", "verify_command": "true"}, **(project or {}))
        ctx.open_prs = []
        ctx.mirror_or_gh = lambda getter, args: ctx.open_prs
        ctx.comment = mock.Mock(return_value="")
        return ctx

    def pr(self, branch):
        git("fetch", "-q", "origin", cwd=self.clone)
        return {"number": 5, "baseRefName": "main", "headRefName": branch,
                "headRefOid": git("rev-parse", f"origin/{branch}", cwd=self.clone)}

    def scratch_dirs(self):
        return list((self.clone / ".work/tmp").glob("*")) if (self.clone / ".work/tmp").exists() else []

    def worktrees(self):
        return git("worktree", "list", cwd=self.clone).splitlines()


class RevertCheck(RealRepo):
    FIX = {"src/app.py": "VALUE = 2\n", "tests/test_app.py": "new test\n"}

    def check(self, branch="ticket/1-x", **project):
        return ticket.revert_check(self.ctx(dict({"verify_command": "grep -q 'VALUE = 2' src/app.py"}, **project)),
                                   self.pr(branch))

    def test_verify_failing_with_the_change_reverted_is_the_proof(self):
        self.push_branch("ticket/1-x", self.FIX)
        code, line, tail = self.check()
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (exit 1)"))

    def test_verify_passing_with_the_change_reverted_fails_the_check(self):
        self.push_branch("ticket/1-x", self.FIX)
        code, line, _ = ticket.revert_check(self.ctx({"verify_command": "true"}), self.pr("ticket/1-x"))
        self.assertEqual((code, line), (1, "Revert check: FAILED: verify passes with the change reverted"))

    def test_no_test_files_changed_is_n_a(self):
        self.push_branch("ticket/1-x", {"src/app.py": "VALUE = 2\n"})
        self.assertEqual(self.check(), (0, "Revert check: n/a (no test files changed)", []))

    def test_no_non_test_files_changed_is_n_a(self):
        self.push_branch("ticket/1-x", {"tests/test_app.py": "more\n"})
        self.assertEqual(self.check(), (0, "Revert check: n/a (no non-test files changed)", []))

    def test_added_files_are_removed_and_deleted_ones_restored_while_tests_stay_as_on_the_head(self):
        self.push_branch("ticket/1-x", {"src/new.py": "NEW = 1\n", "tests/test_new.py": "t\n"}, deletes=["src/old.py"])
        tree = "test ! -e src/new.py && test -e src/old.py && grep -q t tests/test_new.py && grep -q 'VALUE = 1' src/app.py"
        code, line, _ = ticket.revert_check(self.ctx({"verify_command": f"{tree} && exit 3; exit 0"}), self.pr("ticket/1-x"))
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (exit 3)"),
                         "exit 3 only when the tree is exactly: new file gone, old file back, new test kept, source as on the base")

    def test_the_command_runs_in_the_reverted_tree_and_its_exit_code_is_reported(self):
        self.push_branch("ticket/1-x", self.FIX)
        verify = "grep -q 'VALUE = 2' src/app.py || { echo 'FAIL: assertion x'; exit 7; }"
        code, line, tail = ticket.revert_check(self.ctx({"verify_command": verify}), self.pr("ticket/1-x"))
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (exit 7)"))
        self.assertEqual(tail, ["FAIL: assertion x"], "the output's last lines go with the line")

    def test_verify_failing_on_the_head_is_n_a_and_non_zero(self):
        self.push_branch("ticket/1-x", self.FIX)
        code, line, tail = ticket.revert_check(self.ctx({"verify_command": "exit 4"}), self.pr("ticket/1-x"))
        self.assertEqual((code, line, tail), (1, "Revert check: n/a (verify fails on the head: exit 4)", []))

    def test_a_command_that_cannot_run_proves_nothing(self):
        self.push_branch("ticket/1-x", self.FIX)
        verify = "grep -q 'VALUE = 2' src/app.py && exit 0; exit 127"
        code, line, _ = ticket.revert_check(self.ctx({"verify_command": verify}), self.pr("ticket/1-x"))
        self.assertEqual((code, line), (1, "Revert check: n/a (verify can't run with the change reverted: exit 127)"))

    def test_a_path_with_pathspec_characters_is_restored_literally(self):
        self.write("app/[id].tsx", "A\n")
        self.write("app/i.tsx", "B\n")
        self.commit("routes")
        git("push", "-q", "origin", "main", cwd=self.clone)
        self.push_branch("ticket/1-x", {"app/[id].tsx": "A2\n", "app/i.tsx": "B2\n"})
        verify = "grep -q A2 'app/[id].tsx' && exit 0; grep -q B2 app/i.tsx && grep -qx A 'app/[id].tsx' && exit 5; exit 6"
        code, line, _ = ticket.revert_check(self.ctx({"verify_command": verify, "test_paths": ["app/i.tsx"]}), self.pr("ticket/1-x"))
        self.assertEqual(line, "Revert check: verify fails with the change reverted (exit 5)")

    def test_custom_test_paths_decide_what_is_a_test(self):
        self.push_branch("ticket/1-x", {"src/app.py": "VALUE = 2\n", "checks/one.sh": "x\n"})
        self.assertEqual(self.check(), (0, "Revert check: n/a (no test files changed)", []))
        code, line, _ = self.check(test_paths=["checks/**"], verify_command="grep -q 'VALUE = 2' src/app.py || exit 1")
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (exit 1)"))

    def test_default_test_paths_know_nested_test_folders(self):
        for p in ("tests/a.py", "test/a.py", "spec/a.rb", "__tests__/a.js", "pkg/test_a.py", "test_a.py",
                  "pkg/a_test.go", "src/a.test.ts", "src/a.spec.ts", "src/test/java/x/FooTest.java",
                  "pkg/tests/conftest.py", "src/__tests__/setup.js"):
            with self.subTest(path=p):
                self.assertTrue(ticket.is_test_file(p, {}))
        for p in ("src/app.py", "latest.md", "src/testing.py"):
            with self.subTest(path=p):
                self.assertFalse(ticket.is_test_file(p, {}))
        self.assertTrue(ticket.is_test_file("checks/one.sh", {"test_paths": ["checks/**"]}))
        self.assertFalse(ticket.is_test_file("tests/a.py", {"test_paths": ["checks/**"]}), "test_paths replaces the defaults")

    def test_a_nested_test_helper_is_kept_not_deleted(self):
        self.push_branch("ticket/1-x", {"src/app.py": "VALUE = 2\n", "pkg/tests/conftest.py": "helper\n"})
        verify = "grep -q 'VALUE = 2' src/app.py && exit 0; test -e pkg/tests/conftest.py && exit 8; exit 9"
        self.assertEqual(self.check(verify_command=verify)[1], "Revert check: verify fails with the change reverted (exit 8)")

    def test_the_scratch_worktree_is_removed_after_a_run_and_after_an_error(self):
        self.push_branch("ticket/1-x", self.FIX)
        self.check()
        self.assertEqual(self.scratch_dirs(), [])
        self.assertEqual(len(self.worktrees()), 1)
        with mock.patch("ticketlib.revert.restore_base_files", side_effect=ticket.ContractError("boom")):
            with self.assertRaisesRegex(ticket.ContractError, "boom"):
                self.check()
        self.assertEqual(self.scratch_dirs(), [])
        self.assertEqual(len(self.worktrees()), 1, "git forgot the worktree too")

    def test_the_command_prints_the_line_and_exits_with_its_code(self):
        self.push_branch("ticket/1-x", self.FIX)
        for verify, want in (("grep -q 'VALUE = 2' src/app.py || { echo 'AssertionError: VALUE'; exit 1; }", 0), ("true", 1)):
            ctx = self.ctx({"verify_command": verify})
            ctx.pr = lambda n: self.pr("ticket/1-x")
            a = ticket.build_parser().parse_args(["revert-check", "5"])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = a.fn(ctx, a)
            self.assertEqual(rc, want)
            self.assertTrue(out.getvalue().startswith("Revert check: "))
            if want:
                self.assertEqual(len(out.getvalue().splitlines()), 1, "FAILED is one line")
            else:
                self.assertIn("Last lines of verify's output", out.getvalue())

    def test_it_needs_a_verify_command(self):
        self.push_branch("ticket/1-x", self.FIX)
        with self.assertRaisesRegex(ticket.ContractError, "verify_command"):
            ticket.revert_check(self.ctx({"verify_command": ""}), self.pr("ticket/1-x"))

    def test_a_base_that_moved_on_is_not_reverted_into_the_pr(self):
        self.push_branch("ticket/1-x", self.FIX)
        self.write("src/app.py", "VALUE = 9\n")
        self.commit("base moves")
        git("push", "-q", "origin", "main", cwd=self.clone)
        code, _, _ = ticket.revert_check(self.ctx({"verify_command": "grep -q 'VALUE = 2' src/app.py && exit 0; grep -q 'VALUE = 1' src/app.py && exit 0; exit 3"}), self.pr("ticket/1-x"))
        self.assertEqual(code, 1, "the file goes back to where the PR branched (VALUE = 1), not to the base's newer VALUE = 9")


class MainIntoOpenBranches(RealRepo):
    def advance_main(self, rel="notes.md", text="main moves\n"):
        self.write(rel, text)
        self.commit("setup lands")
        git("push", "-q", "origin", "main", cwd=self.clone)

    def run_it(self, ctx=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ticket.main_into_open_branches(ctx or self.ctx())
        return out.getvalue().splitlines()

    def remote_has_main(self, branch):
        git("fetch", "-q", "origin", cwd=self.clone)
        return subprocess.run(["git", "merge-base", "--is-ancestor", "origin/main", f"origin/{branch}"],
                              cwd=self.clone).returncode == 0

    def test_clean_branches_get_main_and_one_line_each(self):
        self.push_branch("spec/1-a", {"src/a.py": "A\n"})
        self.push_branch("batch/1-a", {"src/b.py": "B\n"})
        self.push_branch("ticket/2-x", {"src/c.py": "C\n"})
        self.push_branch("other/spec/9", {"src/d.py": "D\n"})
        self.advance_main()
        lines = self.run_it()
        self.assertEqual(lines, ["batch/1-a: merged main and pushed", "spec/1-a: merged main and pushed"])
        self.assertFalse(self.remote_has_main("other/spec/9"), "a branch only ending in spec/* is no spec branch")
        self.assertTrue(self.remote_has_main("spec/1-a") and self.remote_has_main("batch/1-a"))
        self.assertFalse(self.remote_has_main("ticket/2-x"), "only spec/* and batch/* branches")
        self.assertEqual(self.scratch_dirs(), [])

    def test_a_conflict_aborts_that_branch_names_it_and_the_others_carry_on(self):
        self.push_branch("spec/1-a", {"src/app.py": "VALUE = 'spec'\n"})
        self.push_branch("spec/2-b", {"src/b.py": "B\n"})
        before = git("rev-parse", "origin/spec/1-a", cwd=self.clone)
        self.advance_main("src/app.py", "VALUE = 'main'\n")
        lines = self.run_it()
        self.assertEqual(len(lines), 2)
        self.assertRegex(lines[0], r"^spec/1-a: CONFLICT merging main; nothing pushed\. Resolve it")
        self.assertEqual(lines[1], "spec/2-b: merged main and pushed")
        self.assertEqual(git("rev-parse", "origin/spec/1-a", cwd=self.clone), before, "nothing pushed to the conflicted branch")
        self.assertTrue(self.remote_has_main("spec/2-b"))
        self.assertEqual(self.scratch_dirs(), [])
        self.assertEqual(len(self.worktrees()), 1)

    def test_a_branch_that_heads_an_open_pr_keeps_its_approval_through_a_base_merged_note(self):
        self.push_branch("spec/1-a", {"src/a.py": "A\n"})
        self.advance_main()
        git("fetch", "-q", "origin", cwd=self.clone)
        old = git("rev-parse", "origin/spec/1-a", cwd=self.clone)
        ctx = self.ctx()
        ctx.open_prs = [{"number": 5, "headRefName": "spec/1-a", "baseRefName": "main", "headRefOid": old}]
        self.assertEqual(self.run_it(ctx), ["spec/1-a: merged main and pushed; PR #5's approval still holds (Base merged noted)"])
        ctx.comment.assert_called_once()
        kind, n, keyword, body = ctx.comment.call_args.args
        self.assertEqual((kind, n, keyword), ("pr", 5, ticket.KW_BASE_MERGED))
        new = git("rev-parse", "origin/spec/1-a", cwd=self.clone) if git("fetch", "-q", "origin", cwd=self.clone) is not None else ""
        self.assertIn(f"From: {old}\nHead: {new}\nBase: main\nPatch-id: ", body)
        self.assertNotEqual(new, old)

    def test_an_open_pr_branch_whose_verify_fails_is_not_pushed(self):
        self.push_branch("spec/1-a", {"src/a.py": "A\n"})
        self.advance_main()
        git("fetch", "-q", "origin", cwd=self.clone)
        old = git("rev-parse", "origin/spec/1-a", cwd=self.clone)
        ctx = self.ctx({"verify_command": "false"})
        ctx.open_prs = [{"number": 5, "headRefName": "spec/1-a", "baseRefName": "main", "headRefOid": old}]
        lines = self.run_it(ctx)
        self.assertRegex(lines[0], r"(?s)^spec/1-a: FAILED \(.*\); nothing pushed")
        self.assertEqual(git("rev-parse", "origin/spec/1-a", cwd=self.clone), old)
        ctx.comment.assert_not_called()

    def test_a_failure_that_is_not_a_conflict_is_not_called_one(self):
        self.push_branch("spec/1-a", {"src/a.py": "A\n"})
        self.advance_main()
        hook = self.clone / ".git/hooks/pre-merge-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        lines = self.run_it()
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"^spec/1-a: FAILED merging main \(.*\); nothing pushed\. Merge origin/main into it by hand")
        self.assertNotIn("CONFLICT", lines[0])

    def test_a_listing_or_fetch_failure_is_a_clear_line_not_a_traceback(self):
        self.push_branch("spec/1-a", {"src/a.py": "A\n"})
        self.advance_main()
        git("remote", "set-url", "origin", str(self.tmp / "gone.git"), cwd=self.clone)
        lines = self.run_it()
        self.assertRegex(lines[0], r"^main into open branches: FAILED, couldn't list the branches")
        with mock.patch("ticketlib.merge.open_integration_branches", return_value=["spec/1-a"]):
            lines = self.run_it()
        self.assertRegex(lines[0], r"^main into open branches: FAILED, fetching from origin failed")

    def test_a_push_failure_is_reported_and_the_others_carry_on(self):
        self.push_branch("spec/1-a", {"src/a.py": "A\n"})
        self.push_branch("spec/2-b", {"src/b.py": "B\n"})
        self.advance_main()
        hook = self.origin / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\nwhile read old new ref; do case $ref in *spec/1-a) exit 1;; esac; done\n")
        hook.chmod(0o755)
        lines = self.run_it()
        self.assertRegex(lines[0], r"(?s)^spec/1-a: FAILED \(.*\); nothing pushed")
        self.assertEqual(lines[1], "spec/2-b: merged main and pushed")

    def test_a_branch_that_already_has_main_is_left_alone(self):
        self.push_branch("spec/1-a", {"src/a.py": "A\n"})
        self.assertEqual(self.run_it(), ["spec/1-a: already has main"])

    def test_no_branches_says_so(self):
        self.push_branch("ticket/2-x", {"src/c.py": "C\n"})
        self.advance_main()
        self.assertEqual(self.run_it(), ["main into open branches: no open spec/* or batch/* branches"])

    def test_a_dry_run_changes_nothing(self):
        self.push_branch("spec/1-a", {"src/a.py": "A\n"})
        self.advance_main()
        ctx = self.ctx()
        ctx.r = ticket.Runner(self.clone, dry_run=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ticket.main_into_open_branches(ctx)
        self.assertIn("DRY-RUN: would merge origin/main into every open spec/* and batch/* branch", out.getvalue())
        self.assertFalse(self.remote_has_main("spec/1-a"))


class ResumeAndCheckpoint(unittest.TestCase):
    def test_bt_resume_is_an_owner_command_in_both_skill_folders_after_install(self):
        text = (SKILLS / "bt-resume/SKILL.md").read_text()
        fm = frontmatter(text)
        self.assertEqual(fm["name"], "bt-resume")
        self.assertEqual(fm["description"], "Owner command: pick up where the last session left off.")
        self.assertEqual(fm["disable-model-invocation"], "true")
        flat = " ".join(text.split())
        for want in ("`bt-work`'s Session start", "latest `Report` note", "docs/agents/orchestrator.md",
                     "`ticket.py next --role orchestrator`", "stopping only where it says to"):
            self.assertIn(want, flat)
        tmp = Path(tempfile.mkdtemp())
        try:
            proj = tmp / "proj"
            proj.mkdir()
            git("init", "-q", cwd=proj)
            subprocess.run([sys.executable, str(TPL / "tools/agents/setup.py"), "install", "--project", str(proj)],
                           cwd=proj, check=False, capture_output=True, text=True)
            for d in (".claude", ".agents"):
                self.assertEqual((proj / d / "skills/bt-resume/SKILL.md").read_text(), text, d)
        finally:
            shutil.rmtree(tmp)

    def test_every_place_that_lists_owner_commands_has_it(self):
        self.assertIn("bt-resume", json.loads((TPL / "docs/agents/skills.json").read_text())["ours"])
        self.assertIn("bt-resume", json.loads((MASTER / "loops.json").read_text())["loops"]["router"]["skills"])
        self.assertIn("`bt-resume`", (SKILLS / "bt-work/SKILL.md").read_text())
        self.assertIn("`/bt-resume`", (MASTER / "README.md").read_text())

    def test_readme_explains_restarts(self):
        flat = " ".join((MASTER / "README.md").read_text().split())
        for want in ("Start a fresh session whenever you like", "then `/bt-resume`", "Nothing is lost",
                     "checkpoint Report every N jobs", "`checkpoint_after_jobs`", "GitHub holds the rest"):
            self.assertIn(want, flat, "README: Restarts")

    def test_no_doc_still_tells_the_orchestrator_to_restart(self):
        for p in [TPL / "AGENTS.md", *(TPL / "docs/agents").rglob("*.md")]:
            with self.subTest(file=p.name):
                self.assertNotRegex(p.read_text(), r"Restart due|tell the owner, and continue in a fresh")
        for p in (TPL / "docs/agents/steps/after.md", TPL / "docs/agents/orchestrator.md", TPL / "docs/agents/project.md"):
            self.assertIn("Checkpoint due" if p.name != "orchestrator.md" else "checkpoint", p.read_text())


class SettingsAndSetup(unittest.TestCase):
    def test_sync_renames_the_old_setting_and_keeps_the_projects_value(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            master = tmp / "master"
            (master / "template/docs/agents").mkdir(parents=True)
            shutil.copy(TPL / "docs/agents/project.json", master / "template/docs/agents/project.json")
            proj = tmp / "proj"
            (proj / "docs/agents").mkdir(parents=True)
            (proj / "docs/agents/project.json").write_text(json.dumps({"restart_after_jobs": 3, "mine": 1}))
            setup = sys.modules["agents_setup"]
            lines = setup.migrate_project_json(proj, master)
            after = json.loads((proj / "docs/agents/project.json").read_text())
            self.assertEqual((after["checkpoint_after_jobs"], "restart_after_jobs" in after, after["mine"]), (3, False, 1))
            self.assertTrue(any("renamed restart_after_jobs to checkpoint_after_jobs" in l for l in lines))
            self.assertEqual(setup.migrate_project_json(proj, master), [], "a second sync changes nothing")
        finally:
            shutil.rmtree(tmp)

    def test_the_update_path_surveys_first_with_the_projects_own_copy(self):
        flat = " ".join((MASTER / "skills/bt-setup/SKILL.md").read_text().split())
        update = flat.split("this is an update.", 1)[1] if "this is an update." in flat else flat.split("this is an update:", 1)[1]
        for want in ("first run the project's own `python3 tools/agents/setup.py survey`", "read-only",
                     "OpenCode's ask rule covers the project's copy", "Ask before any install",
                     "carry on unless something the project needs is missing", "MISSING and WARN items",
                     "report's **Machine** line"):
            self.assertIn(want, update)
        fallback = flat.split("set up before 7.2", 1)[1].split("Put these two rules", 1)[0]
        self.assertIn("`python3 tools/agents/setup.py survey` (update path), `python3 <the folder", fallback)
        self.assertLess(update.index("survey"), update.index("`python3 tools/agents/setup.py sync"))


class Habits(unittest.TestCase):
    def read(self, rel):
        return " ".join((TPL / rel).read_text().split())

    def test_each_habit_is_where_that_agent_will_be(self):
        tdd = self.read("skills/bt-tdd/SKILL.md")
        for want in ("**Assert the exact result.**", "not only that something happened",
                     "**Break it once.**", "break the line it covers, confirm the test fails, then restore the line",
                     "**Try the awkward inputs.**", "names or paths with spaces"):
            self.assertIn(want, tdd)
        impl = self.read("skills/bt-implement/SKILL.md")
        for want in ("the project's own linters, type checker, test runner and debugger", "the extras set up for your role",
                     "Before changing a function, find its other callers."):
            self.assertIn(want, impl)
        self.assertIn("Run typechecking and single test files regularly, using the project's own", impl)
        self.assertEqual(impl.count("single test files"), 1)
        self.assertIn("check message wording only where the wording is the behaviour", tdd)
        self.assertNotIn("check the exact message", tdd)
        self.assertIn("Undo the fix once and watch the loop go red again, then restore it.",
                      self.read("skills/bt-diagnosing-bugs/SKILL.md"))
        self.assertIn("Check a sub-agent's claims (counts, exit codes, \"all pass\") against the tool output it quotes, not its summary.",
                      self.read("docs/agents/orchestrator.md"))

    def test_habits_name_no_tools_or_versions(self):
        for rel in ("skills/bt-tdd/SKILL.md", "skills/bt-implement/SKILL.md"):
            text = self.read(rel)
            for line in re.findall(r"- \*\*(?:Assert the exact result|Break it once|Try the awkward inputs)\.\*\*[^-]*", text):
                self.assertNotRegex(line, r"pytest|jest|unittest|npm|\d+\.\d+")

    def test_proof_has_the_two_review_lines(self):
        proof = self.read("skills/bt-code-review/SECTIONS.md").split("## Proof", 1)[1]
        for want in ("A break counts as caught only when the test for that rule fails on its assertion",
                     "A crash, parse error or timeout doesn't show the test checks the rule",
                     "A test that only checks that something happened (any warning, any error, a non-empty result) can pass for the wrong reason",
                     "look for an assertion on the specific outcome"):
            self.assertIn(want, proof)

    def test_review_docs_point_at_revert_check(self):
        for rel in ("docs/agents/steps/review.md", "skills/bt-code-review/SKILL.md", "skills/bt-code-review/SECTIONS.md"):
            with self.subTest(file=rel):
                self.assertIn("ticket.py revert-check <pr>", self.read(rel))

    def test_housekeeping_says_merge_does_the_branch_merge(self):
        flat = self.read("docs/agents/steps/housekeeping.md")
        self.assertIn("Merging a `setup/*` PR merges `main` into every open `spec/*` and `batch/*` branch and pushes each", flat)
        self.assertNotIn("Once it lands, merge `main` into every open", flat)


if __name__ == "__main__":
    unittest.main()

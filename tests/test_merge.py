"""The merge-side checks that run against real git (a bare origin and a clone): revert-check on a ticket and on an
aggregate branch (spec/* or batch/*, one merge commit per ticket PR), and main merged into the open branches."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import contextlib
import io
import multiprocessing
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import SIG_CC, ticket  # noqa: E402

def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


# what a scratch-tree failure adds when project.json sets no install_command
NO_INSTALL = "; the scratch worktree has no packages of its own unless install_command in project.json installs them"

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

    def push_branch(self, name, edits, deletes=(), base="main"):
        """Branch from `base`, apply edits ({path: text}) and deletes, push, return to main."""
        git("checkout", "-q", "-b", name, base, cwd=self.clone)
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
        ctx.closed_specs = set()
        ctx.issue = lambda n: {"number": n, "state": "CLOSED" if n in ctx.closed_specs else "OPEN"}
        return ctx

    def pr(self, branch):
        git("fetch", "-q", "origin", cwd=self.clone)
        return {"number": 5, "baseRefName": "main", "headRefName": branch,
                "headRefOid": git("rev-parse", f"origin/{branch}", cwd=self.clone)}

    def scratch_dirs(self):
        return list(self.scratch_home().glob(".scratch-*"))

    def scratch_home(self):
        return self.tmp / ".worktrees" / "clone"

    def worktrees(self):
        return git("worktree", "list", cwd=self.clone).splitlines()


def exits_one_when_failed(outcome):
    """The writers' (code, line, tail): the exit code and the result word say one thing."""
    code, line, _ = outcome
    assert (code == 1) == (ticket.revert_result(line) == "failed"), outcome
    return outcome


class RevertCheck(RealRepo):
    FIX = {"src/app.py": "VALUE = 2\n", "tests/test_app.py": "new test\n"}

    def check(self, branch="ticket/1-x", **project):
        return exits_one_when_failed(ticket.revert_check(
            self.ctx(dict({"verify_command": "grep -q 'VALUE = 2' src/app.py"}, **project)), self.pr(branch)))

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

    def test_a_reverted_run_that_did_not_build_is_inconclusive_not_a_proof(self):
        self.push_branch("ticket/1-x", self.FIX)
        build = "grep -q 'VALUE = 2' src/app.py || { echo 'tests/test_app.py(3,5): error TS2304: Cannot find name x'; exit 2; }"
        code, line, _ = ticket.revert_check(self.ctx({"verify_command": build}), self.pr("ticket/1-x"))
        self.assertEqual(code, 0, "inconclusive is not FAILED")
        self.assertTrue(line.startswith("Revert check: inconclusive") and "error TS2304" in line, line)
        mixed = "grep -q 'VALUE = 2' src/app.py || { echo 'error TS2554: Expected 2 arguments'; echo 'AssertionError: 1 != 2'; exit 2; }"
        code, line, _ = ticket.revert_check(self.ctx({"verify_command": mixed}), self.pr("ticket/1-x"))
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (exit 2)"), "an assertion failed too")

    def test_verify_failing_on_the_head_is_n_a_and_non_zero(self):
        self.push_branch("ticket/1-x", self.FIX)
        code, line, tail = ticket.revert_check(self.ctx({"verify_command": "exit 4"}), self.pr("ticket/1-x"))
        self.assertEqual((code, line, tail), (1, "Revert check: FAILED: verify fails on the head (exit 4)" + NO_INSTALL, []))

    def test_a_command_that_cannot_run_proves_nothing(self):
        self.push_branch("ticket/1-x", self.FIX)
        verify = "grep -q 'VALUE = 2' src/app.py && exit 0; exit 127"
        code, line, _ = ticket.revert_check(self.ctx({"verify_command": verify}), self.pr("ticket/1-x"))
        self.assertEqual((code, line), (0, "Revert check: inconclusive (verify can't run with the change reverted: exit 127)"))
        self.assertEqual(ticket.revert_result(line), "inconclusive")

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

    def test_the_verify_script_the_command_names_stays_at_the_head_like_a_test(self):
        self.write("tools/verify.sh", "exit 0\n")
        self.commit("a verify script")
        git("push", "-q", "origin", "main", cwd=self.clone)
        self.push_branch("ticket/1-x", {"src/app.py": "VALUE = 2\n",
                                        "tools/verify.sh": "grep -q 'VALUE = 2' src/app.py || exit 1\n"})
        code, line, _ = ticket.revert_check_unit(self.ctx({"verify_command": "sh tools/verify.sh"}), "main", "origin/ticket/1-x", "t")
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (exit 1)"),
                         "the gate the PR added to the script is still there when the source is reverted")
        for command in ("sh ./tools/verify.sh", "sh tools/verify.sh --all"):
            with self.subTest(command=command):
                self.assertTrue(ticket.is_test_file("tools/verify.sh", {"verify_command": command}))
        self.assertFalse(ticket.is_test_file("tools/verify.sh", {"verify_command": "npm test"}), "a command naming no such file")
        self.assertFalse(ticket.is_test_file("src/app.py", {"verify_command": "sh tools/verify.sh"}))
        self.push_branch("ticket/2-y", {"tools/verify.sh": "exit 0\n# only the script changed\n"})
        self.assertEqual(ticket.revert_check_unit(self.ctx({"verify_command": "sh tools/verify.sh"}), "main", "origin/ticket/2-y", "u")[1],
                         "Revert check: n/a (no non-test files changed)")

    def test_tests_and_a_generated_file_are_test_only_on_a_single_pr_too(self):
        self.write(".gitattributes", "*.uid linguist-generated\n")
        self.commit("mark generated files")
        git("push", "-q", "origin", "main", cwd=self.clone)
        self.push_branch("ticket/1-x", {"tests/test_app.py": "more\n", "src/app.uid": "uid://abc\n"})
        self.assertEqual(self.check(verify_command="true"), (0, "Revert check: n/a (no non-test files changed)", []))

    def test_two_runs_on_one_pr_from_one_checkout_never_remove_each_others_scratch_worktree(self):
        # both reviewers' revert checks of one PR run from the same main checkout, at the same time
        self.push_branch("ticket/1-x", self.FIX)
        pr = self.pr("ticket/1-x")
        ctx = self.ctx({"verify_command": "sleep 2; grep -q 'VALUE = 2' src/app.py"})
        done = multiprocessing.get_context("fork").Queue()

        def run():
            try:
                done.put(ticket.revert_check_refs(ctx, "origin/main", pr["headRefOid"], "pr5")[:2])
            except Exception as e:   # reported to the parent, which fails the test on it
                done.put(repr(e))

        dead = subprocess.Popen(["true"])
        dead.wait()
        git("worktree", "add", "--detach", str(self.scratch_home() / f".scratch-clone-revert-check-pr5-{dead.pid}"),
            pr["headRefOid"], cwd=self.clone)
        first = multiprocessing.get_context("fork").Process(target=run)
        first.start()
        deadline = time.time() + 20
        while len(self.worktrees()) < 2 and time.time() < deadline:
            time.sleep(0.05)
        second = multiprocessing.get_context("fork").Process(target=run)
        second.start()
        for proc in (first, second):
            proc.join(60)
        want = (0, "Revert check: verify fails with the change reverted (exit 1)")
        self.assertEqual([done.get(timeout=5), done.get(timeout=5)], [want, want])
        self.assertEqual(self.scratch_dirs(), [], "a crashed run's leftover went, and each run removed its own")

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

    def run_cli(self, *argv, project=None):
        ctx = self.ctx(project or {"verify_command": "grep -q 'VALUE = 2' src/app.py"})
        ctx.pr = mock.Mock(side_effect=AssertionError("local mode must not ask GitHub"))
        a = ticket.build_parser().parse_args(["revert-check", *argv])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = a.fn(ctx, a)
        return rc, out.getvalue()

    def test_local_mode_uses_git_and_verify_only(self):
        self.push_branch("ticket/1-x", self.FIX)
        git("fetch", "-q", "origin", cwd=self.clone)
        rc, out = self.run_cli("--base", "origin/main", "--head", "origin/ticket/1-x")
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("Revert check: verify fails with the change reverted (exit 1)\n"))
        rc, out = self.run_cli("--base", "origin/main", "--head", "origin/ticket/1-x", project={"verify_command": "true"})
        self.assertEqual((rc, out), (1, "Revert check: FAILED: verify passes with the change reverted\n"))
        self.assertEqual(self.scratch_dirs(), [])

    def test_local_mode_takes_any_ref_for_the_head(self):
        self.push_branch("ticket/1-x", self.FIX)
        git("checkout", "-q", "ticket/1-x", cwd=self.clone)
        rc, out = self.run_cli("--base", "main", "--head", "HEAD")
        self.assertEqual(rc, 0)
        self.assertIn("verify fails with the change reverted", out)

    def test_it_needs_a_pr_or_both_refs(self):
        for argv in ((), ("--base", "main"), ("--head", "HEAD")):
            with self.subTest(argv=argv), self.assertRaisesRegex(ticket.ContractError, "PR number, or --base"):
                self.run_cli(*argv)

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
        self.assertEqual(lines, ["spec/1-a: merged main and pushed", "batch/1-a: merged spec/1-a and pushed"],
                         "specs first; a batch with no PR gets its spec branch, which now has main")
        self.assertEqual(git("merge-base", "--all", "origin/spec/1-a", "origin/batch/1-a", cwd=self.clone).count("\n"), 0,
                         "one merge-base between the batch and its spec")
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

    def approved_pr(self, ctx, n, branch, base, role="implementer"):
        """An open PR for `branch` with an Approved on its current head; ctx.comment records Base merged notes on it."""
        git("fetch", "-q", "origin", cwd=self.clone)
        head = git("rev-parse", f"origin/{branch}", cwd=self.clone)
        comments = [{"body": ticket.format_comment(ticket.KW_APPROVED, f"Head: {head}", role),
                     "createdAt": "2026-11-23T10:00:00Z"}]
        ctx.open_prs.append({"number": n, "headRefName": branch, "baseRefName": base, "headRefOid": head})
        notes = ctx.notes = getattr(ctx, "notes", {})
        notes[n] = comments

        def post(kind, number, keyword, body=""):
            comments.append({"body": ticket.format_comment(keyword, body, "orchestrator"),
                             "createdAt": f"2026-11-23T11:00:{len(comments):02d}Z"})
            return ""
        ctx.comment = mock.Mock(side_effect=post) if not isinstance(ctx.comment, mock.Mock) or not ctx.comment.side_effect else ctx.comment
        return head

    def still_approved(self, ctx, n, branch):
        git("fetch", "-q", "origin", cwd=self.clone)
        pr = {"headRefOid": git("rev-parse", f"origin/{branch}", cwd=self.clone), "comments": ctx.notes[n],
              "body": "Part of #1\n\n— orchestrator"}
        return ticket.valid_approval(pr, author_may_approve=False)

    def test_spec_and_batch_prs_keep_their_approvals_whatever_their_base(self):
        self.push_branch("spec/1-a", {"src/a.py": "A\n"})
        self.push_branch("batch/1-a", {"src/b.py": "B\n"}, base="spec/1-a")
        self.advance_main()
        ctx = self.ctx()
        posts = []
        ctx.comment = mock.Mock(side_effect=lambda *a: posts.append(a) or "")
        spec_old = self.approved_pr(ctx, 5, "spec/1-a", "main")
        batch_old = self.approved_pr(ctx, 6, "batch/1-a", "spec/1-a")
        ctx.comment = mock.Mock(side_effect=lambda kind, n, kw, body="": ctx.notes[n].append(
            {"body": ticket.format_comment(kw, body, "orchestrator"), "createdAt": f"2026-11-23T11:00:{len(ctx.notes[n]):02d}Z"}) or "")
        lines = self.run_it(ctx)
        self.assertEqual(lines, ["spec/1-a: merged main and pushed; PR #5's approval still holds (Base merged noted)",
                                 "batch/1-a: merged spec/1-a and pushed; PR #6's approval still holds (Base merged noted)"])
        self.assertEqual([c.args[1] for c in ctx.comment.call_args_list], [5, 6], "a note on each PR, spec first")
        self.assertTrue(self.still_approved(ctx, 5, "spec/1-a"), "spec PR approval holds")
        self.assertTrue(self.still_approved(ctx, 6, "batch/1-a"), "batch PR approval holds")
        self.assertNotEqual(git("rev-parse", "origin/batch/1-a", cwd=self.clone), batch_old)
        self.assertTrue(self.remote_has_main("batch/1-a"))
        self.assertEqual(git("merge-base", "--all", "origin/spec/1-a", "origin/batch/1-a", cwd=self.clone).count("\n"), 0)
        # the note is what keeps the approval: without it the new head isn't covered
        bare = {"headRefOid": git("rev-parse", "origin/batch/1-a", cwd=self.clone), "comments": ctx.notes[6][:1],
                "body": "Part of #1\n\n— orchestrator"}
        self.assertIsNone(ticket.valid_approval(bare, author_may_approve=False))
        self.assertNotEqual(spec_old, git("rev-parse", "origin/spec/1-a", cwd=self.clone))

    def test_a_conflict_on_a_spec_pr_names_the_right_next_step(self):
        self.push_branch("spec/1-a", {"src/app.py": "VALUE = 'spec'\n"})
        self.advance_main("src/app.py", "VALUE = 'main'\n")
        ctx = self.ctx()
        ctx.comment = mock.Mock()
        self.approved_pr(ctx, 5, "spec/1-a", "main")
        line = self.run_it(ctx)[0]
        self.assertIn("CONFLICT", line)
        self.assertIn("fresh review", line)
        self.assertNotIn("ready-for-agent", line)

    def test_a_note_that_fails_to_post_after_the_push_is_said_plainly(self):
        self.push_branch("spec/1-a", {"src/a.py": "A\n"})
        self.advance_main()
        ctx = self.ctx()
        self.approved_pr(ctx, 5, "spec/1-a", "main")
        ctx.comment = mock.Mock(side_effect=ticket.ContractError("gh is down"))
        line = self.run_it(ctx)[0]
        self.assertRegex(line, r"^spec/1-a: merged main and PUSHED [0-9a-f]{7}, but the Base merged note wasn't posted \(gh is down\)")
        self.assertIn("approval needs that note", line)
        self.assertNotIn("nothing pushed", line)
        self.assertTrue(self.remote_has_main("spec/1-a"))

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

    def test_a_closed_specs_branch_is_skipped_and_not_pushed_an_open_ones_is_merged(self):
        self.push_branch("spec/1-a", {"src/a.py": "A\n"})
        self.push_branch("spec/2-b", {"src/b.py": "B\n"})
        self.advance_main()
        before = git("rev-parse", "origin/spec/1-a", cwd=self.clone)
        ctx = self.ctx()
        ctx.closed_specs = {1}
        lines = self.run_it(ctx)
        self.assertEqual(lines, ["spec/1-a: skipped, spec #1 is closed", "spec/2-b: merged main and pushed"])
        self.assertEqual(git("rev-parse", "origin/spec/1-a", cwd=self.clone), before)
        self.assertFalse(self.remote_has_main("spec/1-a"))
        self.assertTrue(self.remote_has_main("spec/2-b"))

    def test_a_batch_under_a_closed_spec_is_skipped_by_name_or_by_its_prs_part_of(self):
        self.push_branch("batch/1-a", {"src/a.py": "A\n"})
        self.push_branch("batch/x", {"src/b.py": "B\n"})
        self.push_branch("batch/2-c", {"src/c.py": "C\n"})
        self.advance_main()
        ctx = self.ctx()
        ctx.closed_specs = {1, 7}
        ctx.open_prs = [dict(self.pr("batch/x"), body="Part of #7\n")]
        lines = self.run_it(ctx)
        self.assertIn("batch/1-a: skipped, spec #1 is closed", lines)
        self.assertIn("batch/x: skipped, spec #7 is closed", lines)
        self.assertEqual(len(lines), 3)
        self.assertFalse(self.remote_has_main("batch/1-a") or self.remote_has_main("batch/x"))
        self.assertTrue(self.remote_has_main("batch/2-c"))

    def test_a_spec_whose_state_cannot_be_read_counts_as_open(self):
        self.push_branch("spec/1-a", {"src/a.py": "A\n"})
        self.advance_main()
        ctx = self.ctx()
        ctx.issue = mock.Mock(side_effect=ticket.ContractError("gh failed"))
        self.assertEqual(self.run_it(ctx), ["spec/1-a: merged main and pushed"])
        self.assertTrue(self.remote_has_main("spec/1-a"))

    def test_a_prs_part_of_beats_the_batch_name_both_ways(self):
        self.push_branch("batch/1-a", {"src/a.py": "A\n"})
        self.push_branch("batch/2-b", {"src/b.py": "B\n"})
        self.advance_main()
        ctx = self.ctx()
        ctx.closed_specs = {2}
        ctx.open_prs = [dict(self.pr("batch/1-a"), number=5, body="Part of #2\n"),
                        dict(self.pr("batch/2-b"), number=6, body="Part of #1\n")]
        lines = self.run_it(ctx)
        self.assertEqual(lines[0], "batch/1-a: skipped, spec #2 is closed")
        self.assertRegex(lines[1], r"^batch/2-b: merged main and pushed")
        self.assertFalse(self.remote_has_main("batch/1-a"))
        self.assertTrue(self.remote_has_main("batch/2-b"))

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
        self.assertIn("DRY-RUN: would merge origin/main into every open spec/* branch, then each batch/* branch's base", out.getvalue())
        self.assertFalse(self.remote_has_main("spec/1-a"))


VERIFY = "grep -q 'VALUE = 2' src/app.py"       # green only once the proving ticket's source is in


PROVING = {"src/app.py": "VALUE = 2\n", "tests/test_app.py": "new test\n"}


DOCS = {"notes.md": "more notes\n"}


TEST_ONLY = {"tests/test_other.py": "only a test\n"}


GEN_LEFT = "ls src/gen/f*.py >/dev/null 2>&1"   # green while any generated file is left: red only once every chunk is reversed


SOURCE_AND_TEST = {"src/other.py": "OTHER = 1\n", "tests/test_other.py": "t\n"}   # verify never looks at these


class Aggregate(RealRepo):
    def start(self, name="spec/1-a"):
        git("checkout", "-q", "-b", name, "main", cwd=self.clone)
        self.agg = name

    def merge_ticket(self, n, edits):
        """A ticket branch from the aggregate's tip, one commit, merged with a real merge commit (gh pr merge --merge)."""
        git("checkout", "-q", "-b", f"ticket/{n}", self.agg, cwd=self.clone)
        for rel, text in edits.items():
            self.write(rel, text)
        self.commit(f"ticket {n}")
        git("checkout", "-q", self.agg, cwd=self.clone)
        git("merge", "-q", "--no-ff", "-m", f"Merge ticket {n}", f"ticket/{n}", cwd=self.clone)

    def land(self, n):
        git("merge", "-q", "--no-ff", "-m", f"Merge ticket {n}", f"ticket/{n}", cwd=self.clone)

    def check(self, verify=VERIFY):
        return exits_one_when_failed(ticket.revert_check_refs(self.ctx({"verify_command": verify}), "main", self.agg, "agg"))


class PerMergedTicket(Aggregate):
    def test_docs_only_and_test_only_merges_are_n_a(self):
        self.start()
        self.merge_ticket(1, DOCS)
        self.merge_ticket(2, {"docs/a.md": "a\n"})
        self.merge_ticket(3, TEST_ONLY)
        code, line, tail = self.check(verify="true")
        self.assertEqual(code, 0)
        self.assertTrue(line.startswith("Revert check: n/a (every merged ticket"), line)
        self.assertEqual(tail, [])
        self.assertEqual(ticket.revert_result(line), "n/a")

    def test_a_ticket_of_tests_and_generated_files_is_test_only(self):
        # anime-puzzle-game #76: a Godot .uid beside a test made the ticket mixed, and the check FAILED
        self.start()
        self.merge_ticket(1, {".gitattributes": "*.uid linguist-generated\n"})
        self.merge_ticket(2, {"tests/test_goal.gd": "t\n", "scripts/goal_set.gd.uid": "uid://abc\n"})
        code, line, _ = self.check(verify="true")
        self.assertEqual(code, 0, line)
        self.assertTrue(line.startswith("Revert check: n/a (every merged ticket"), line)

    def test_the_whole_diff_would_have_failed_this_aggregate(self):
        self.start()
        self.merge_ticket(1, DOCS)
        self.merge_ticket(2, TEST_ONLY)
        tip = git("rev-parse", "HEAD", cwd=self.clone)
        code, line, _ = ticket.revert_check_unit(self.ctx({"verify_command": "true"}), "main", tip, "whole")
        self.assertEqual((code, line), (1, "Revert check: FAILED: verify passes with the change reverted"))
        code, line, _ = self.check(verify="true")
        self.assertEqual(code, 0, "per ticket makes it n/a")
        self.assertIn("every merged ticket", line)

    def test_a_ticket_whose_tests_dont_fail_with_its_source_reverted_fails_the_aggregate_and_is_named(self):
        self.start()
        self.merge_ticket(1, PROVING)
        self.merge_ticket(2, DOCS)
        self.merge_ticket(3, SOURCE_AND_TEST)
        sha = git("rev-parse", "--short=7", "HEAD", cwd=self.clone)
        code, line, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(line, f"Revert check: FAILED: verify passes with the change reverted (merge {sha}: Merge ticket 3)")
        self.assertEqual(ticket.revert_result(line), "failed")

    def test_verify_failing_on_the_tip_is_refused_once_and_names_no_ticket(self):
        self.start()
        self.merge_ticket(1, SOURCE_AND_TEST)
        self.merge_ticket(2, PROVING)
        code, line, _ = self.check(verify="test ! -e src/other.py")
        self.assertEqual((code, line), (1, "Revert check: FAILED: verify fails on the head (exit 1)" + NO_INSTALL))

    def branch_from(self, n, edits):
        """A ticket branch from the aggregate's tip that is not merged yet (so two can run in parallel)."""
        git("checkout", "-q", "-b", f"ticket/{n}", self.agg, cwd=self.clone)
        for rel, text in edits.items():
            self.write(rel, text)
        self.commit(f"ticket {n}")
        git("checkout", "-q", self.agg, cwd=self.clone)

    def test_a_later_test_only_ticket_that_neuters_an_earlier_test_is_refused(self):
        self.start()
        self.merge_ticket(1, {"src/app.py": "VALUE = 2\n", "tests/check.sh": "grep -q 'VALUE = 2' src/app.py\n"})
        self.merge_ticket(2, {"tests/check.sh": "true\n"})
        sha = git("rev-parse", "--short=7", "HEAD~1", cwd=self.clone)
        code, line, _ = self.check(verify="sh tests/check.sh")
        self.assertEqual((code, line), (1, f"Revert check: FAILED: verify passes with the change reverted (merge {sha}: Merge ticket 1)"))

    def test_two_parallel_tickets_that_fail_together_on_the_tip_are_refused(self):
        self.start()
        self.branch_from("a", {"src/a.py": "a\n", "tests/ta": "x\n"})
        self.branch_from("b", {"src/b.py": "b\n", "tests/tb": "x\n"})
        self.land("a")
        self.land("b")
        verify = ("! { [ -e src/a.py ] && [ -e src/b.py ]; } && { [ ! -e tests/ta ] || [ -e src/a.py ]; } "
                  "&& { [ ! -e tests/tb ] || [ -e src/b.py ]; }")
        code, line, _ = self.check(verify=verify)
        self.assertEqual((code, line), (1, "Revert check: FAILED: verify fails on the head (exit 1)" + NO_INSTALL))

    def test_verify_runs_once_on_the_tip_and_once_per_mixed_ticket(self):
        self.start()
        self.merge_ticket(1, DOCS)
        self.merge_ticket(2, PROVING)
        self.merge_ticket(3, TEST_ONLY)
        self.merge_ticket(4, {"src/old.py": "OLD = 2\n", "tests/test_b.py": "b\n"})
        verify = f"echo x >> {self.tmp}/runs.log; " + "grep -q 'VALUE = 2' src/app.py && { [ ! -e tests/test_b.py ] || grep -q 'OLD = 2' src/old.py; }"
        code, line, _ = self.check(verify=verify)
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 2 proved, 2 n/a)"))
        self.assertEqual((self.tmp / "runs.log").read_text().count("x"), 3, "tip plus two mixed tickets")

    def test_every_proving_tickets_tail_is_shown_under_its_merge(self):
        self.start()
        self.merge_ticket(1, PROVING)
        sha1 = git("rev-parse", "--short=7", "HEAD", cwd=self.clone)
        self.merge_ticket(2, {"src/old.py": "OLD = 2\n", "tests/test_b.py": "b\n"})
        sha2 = git("rev-parse", "--short=7", "HEAD", cwd=self.clone)
        verify = ("echo \"app=$(cat src/app.py) old=$(cat src/old.py)\"; grep -q 'VALUE = 2' src/app.py "
                  "&& { [ ! -e tests/test_b.py ] || grep -q 'OLD = 2' src/old.py; }")
        code, line, tail = self.check(verify=verify)
        self.assertEqual(code, 0)
        self.assertEqual(tail, [f"merge {sha1}: Merge ticket 1:", "app=VALUE = 1 old=OLD = 2",
                                f"merge {sha2}: Merge ticket 2:", "app=VALUE = 2 old=OLD = 1"])

    def test_a_ticket_that_merged_a_newer_main_does_not_count_mains_source_as_its_own(self):
        self.start()
        self.merge_ticket(1, PROVING)
        git("checkout", "-q", "main", cwd=self.clone)
        self.write("src/main_only.py", "M\n")
        self.commit("main moves")
        self.branch_from(2, TEST_ONLY)
        git("checkout", "-q", "ticket/2", cwd=self.clone)
        git("merge", "-q", "--no-ff", "-m", "main into ticket", "main", cwd=self.clone)
        git("checkout", "-q", self.agg, cwd=self.clone)
        self.land(2)
        code, line, _ = self.check()
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 1 proved, 1 n/a)"))

    def test_a_ticket_whose_changes_a_later_ticket_edited_is_proved_where_it_merged(self):
        self.start()
        self.merge_ticket(1, PROVING)
        self.merge_ticket(2, {"src/app.py": "VALUE = 3\n", "tests/test_two.py": "two\n"})
        verify = "grep -q 'VALUE = [23]' src/app.py && { [ ! -e tests/test_two.py ] || grep -q 'VALUE = 3' src/app.py; }"
        code, line, _ = self.check(verify=verify)
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 2 proved, 0 n/a)"))

    def test_a_ticket_a_later_one_overwrote_whose_tests_pass_without_it_where_it_merged_is_inconclusive_not_failed(self):
        self.start()
        self.merge_ticket(1, {"src/app.py": "VALUE = 2\n", "tests/test_one.py": "one\n"})
        self.merge_ticket(2, {"src/app.py": "VALUE = 3\n"})
        code, line, _ = self.check(verify="true")
        self.assertEqual(code, 0, "it won't reverse at the tip, and nothing at the tip can change that old tree")
        self.assertTrue(line.startswith("Revert check: inconclusive"), line)
        self.assertEqual(ticket.revert_result(line), "inconclusive")

    def test_a_ticket_that_cannot_be_checked_where_it_merged_is_na_and_the_gate_takes_the_line(self):
        self.start()
        self.merge_ticket(1, PROVING)
        self.merge_ticket(2, {"src/app.py": "VALUE = 3\n", "tests/test_two.py": "two\n"})
        code, line, _ = self.check(verify="[ -e tests/test_two.py ] && grep -q 'VALUE = 3' src/app.py")
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 1 proved, 1 n/a)"))
        self.assertEqual(ticket.revert_result(line), "proved")

    def test_no_ticket_that_can_be_checked_is_inconclusive_and_the_gate_takes_the_line(self):
        self.start()
        self.merge_ticket(1, PROVING)
        self.merge_ticket(2, {"src/app.py": "VALUE = 3\n"})          # rewrites #1's line; no tests of its own
        sha = git("rev-parse", "--short=7", "HEAD~1", cwd=self.clone)
        code, line, _ = self.check(verify="grep -q 'VALUE = 3' src/app.py")
        self.assertEqual(code, 0)
        self.assertTrue(line.startswith("Revert check: inconclusive"), line)
        self.assertIn(f"(merge {sha}: Merge ticket 1)", line)
        self.assertEqual(ticket.revert_result(line), "inconclusive")

    def test_a_command_that_cannot_run_with_a_ticket_reverted_proves_nothing(self):
        self.start()
        self.merge_ticket(1, PROVING)
        sha = git("rev-parse", "--short=7", "HEAD", cwd=self.clone)
        code, line, _ = self.check(verify="grep -q 'VALUE = 2' src/app.py || exit 127")
        self.assertEqual((code, line), (0, f"Revert check: inconclusive (verify can't run with the change reverted: exit 127) (merge {sha}: Merge ticket 1)"))
        self.assertEqual(ticket.revert_result(line), "inconclusive")

    def test_an_arrow_in_a_merged_prs_title_is_not_read_as_a_result(self):
        title = "(merge abc1234: Move login -> passwordless)"
        self.assertEqual(ticket.revert_result(f"Revert check: inconclusive (verify can't run with the change reverted: exit 127) {title}"),
                         "inconclusive")
        self.assertEqual(ticket.revert_result(f"Revert check: FAILED: verify passes with the change reverted {title}"), "failed")
        self.assertEqual(ticket.revert_result("Revert check: tests red → green, with it → pass"), "failed", "an arrow in the result still counts")

    def test_a_ticket_that_cannot_run_does_not_hide_a_later_one_that_fails(self):
        self.start()
        self.merge_ticket(1, PROVING)
        self.merge_ticket(2, SOURCE_AND_TEST)            # verify never looks at these: green with them reverted
        sha = git("rev-parse", "--short=7", "HEAD", cwd=self.clone)
        code, line, _ = self.check(verify="grep -q 'VALUE = 2' src/app.py || exit 127")
        self.assertEqual((code, line), (1, f"Revert check: FAILED: verify passes with the change reverted (merge {sha}: Merge ticket 2)"))
        self.assertEqual(ticket.revert_result(line), "failed")

    def test_a_revert_of_a_ticket_is_refused_not_passed(self):
        self.start()
        self.merge_ticket(1, PROVING)
        m1 = git("rev-parse", "HEAD", cwd=self.clone)
        git("checkout", "-q", "-b", "revert-1", self.agg, cwd=self.clone)
        git("revert", "--no-edit", "-m", "1", m1, cwd=self.clone)
        git("checkout", "-q", self.agg, cwd=self.clone)
        git("merge", "-q", "--no-ff", "-m", "Merge revert", "revert-1", cwd=self.clone)
        code, line, _ = self.check(verify="! grep -q 'new test' tests/test_app.py || grep -q 'VALUE = 2' src/app.py")
        self.assertEqual(code, 1)
        self.assertEqual(ticket.revert_result(line), "failed", line)

    def test_a_rename_is_reversed_as_a_delete_and_an_add_not_proved_by_a_crash(self):
        self.write("src/util.py", "".join(f"line {i}\n" for i in range(20)))
        self.write("src/main.py", "util\n")
        self.commit("util")
        git("push", "-q", "origin", "main", cwd=self.clone)
        self.start()
        git("checkout", "-q", "-b", "ticket/1", self.agg, cwd=self.clone)
        git("mv", "src/util.py", "src/helpers.py", cwd=self.clone)
        with open(self.clone / "src/helpers.py", "a") as f:
            f.write("NEW untested\n")
        self.write("src/main.py", "helpers\n")
        self.write("tests/t.txt", "trivial\n")
        self.commit("rename")
        git("checkout", "-q", self.agg, cwd=self.clone)
        self.land(1)
        code, line, _ = self.check(verify='test -e "src/$(cat src/main.py).py"')
        self.assertEqual(code, 1, "the old name comes back with the reversal, so verify passes and the tests prove nothing")
        self.assertRegex(line, r"^Revert check: FAILED: verify passes with the change reverted \(merge [0-9a-f]{7}: ")

    def test_what_a_base_merged_into_the_ticket_changed_is_not_reversed_with_the_ticket(self):
        self.write("src/p.py", "a = 0\n" + "".join(f"x{i}\n" for i in range(10)) + "z = 0\n")
        self.commit("p")
        git("push", "-q", "origin", "main", cwd=self.clone)
        self.start()
        git("checkout", "-q", "-b", "ticket/1", self.agg, cwd=self.clone)
        git("checkout", "-q", "main", cwd=self.clone)
        self.write("src/p.py", (self.clone / "src/p.py").read_text().replace("a = 0", "a = 1"))
        self.commit("main: a = 1")
        git("checkout", "-q", "ticket/1", cwd=self.clone)
        self.write("src/p.py", (self.clone / "src/p.py").read_text().replace("z = 0", "z = 1 untested"))
        self.write("tests/t.txt", "trivial\n")
        self.commit("ticket: z")
        git("merge", "-q", "--no-ff", "-m", "main into ticket", "main", cwd=self.clone)
        git("checkout", "-q", self.agg, cwd=self.clone)
        self.land(1)
        code, line, _ = self.check(verify="grep -q 'a = 1' src/p.py")
        self.assertEqual(code, 1, "main's a = 1 stays; the ticket's own z change doesn't affect verify")
        self.assertIn("FAILED", line)

    def test_a_latin_1_file_is_reversed_byte_for_byte(self):
        (self.clone / "src/l.txt").write_bytes(b"caf\xe9 0\n")
        self.commit("l")
        git("push", "-q", "origin", "main", cwd=self.clone)
        self.start()
        git("checkout", "-q", "-b", "ticket/1", self.agg, cwd=self.clone)
        (self.clone / "src/l.txt").write_bytes(b"caf\xe9 1\n")
        self.write("tests/t.txt", "t\n")
        self.commit("l1")
        git("checkout", "-q", self.agg, cwd=self.clone)
        self.land(1)
        code, line, _ = self.check(verify="grep -q 1 src/l.txt")
        self.assertEqual(code, 0, line)
        self.assertIn("1 proved", line)

    def test_a_ticket_with_two_commits_on_the_same_lines_is_reversed_newest_first(self):
        self.start()
        git("checkout", "-q", "-b", "ticket/1", self.agg, cwd=self.clone)
        self.write("src/app.py", "VALUE = 2\n")
        self.commit("first")
        self.write("src/app.py", "VALUE = 3\n")
        self.write("tests/t.txt", "t\n")
        self.commit("second")
        git("checkout", "-q", self.agg, cwd=self.clone)
        self.land(1)
        code, line, _ = self.check(verify="grep -q 'VALUE = 3' src/app.py")
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 1 proved, 0 n/a)"))

    def test_a_ticket_with_many_paths_is_patched_in_chunks(self):
        self.start()
        edits = {f"src/gen/f{i}.py": f"{i}\n" for i in range(450)}
        edits["tests/t.txt"] = "t\n"
        self.merge_ticket(1, edits)
        code, line, _ = self.check(verify=GEN_LEFT)
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 1 proved, 0 n/a)"))

    def test_every_chunk_of_a_commits_paths_is_reversed(self):
        self.start()
        edits = {f"src/gen/f{i}.py": f"{i}\n" for i in range(7)}
        edits["tests/t.txt"] = "t\n"
        self.merge_ticket(1, edits)
        with mock.patch("ticketlib.revert.PATHSPEC_CHUNK", 3):          # 7 paths: chunks of 3, 3 and 1
            code, line, _ = self.check(verify=GEN_LEFT)
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 1 proved, 0 n/a)"),
                         "a file left behind by a missed chunk would keep verify green")

    def test_a_batch_merged_into_a_spec_is_judged_by_its_own_tickets(self):
        self.start("spec/1-a")
        git("checkout", "-q", "-b", "batch/1", "spec/1-a", cwd=self.clone)
        self.agg = "batch/1"
        self.merge_ticket(1, PROVING)
        self.merge_ticket(2, DOCS)
        git("checkout", "-q", "spec/1-a", cwd=self.clone)
        git("merge", "-q", "--no-ff", "-m", "Merge batch", "batch/1", cwd=self.clone)
        self.agg = "spec/1-a"
        self.assertEqual(len(ticket.expand_merges(self.ctx().r, ticket.aggregate_merges(self.ctx().r, "main", "HEAD"))), 2)
        code, line, _ = self.check()
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 1 proved, 1 n/a)"))

    def test_one_proving_ticket_and_the_rest_n_a_is_proved_per_merged_ticket(self):
        self.start()
        self.merge_ticket(1, DOCS)
        self.merge_ticket(2, PROVING)
        self.merge_ticket(3, TEST_ONLY)
        code, line, _ = self.check()
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 1 proved, 2 n/a)"))
        self.assertEqual(ticket.revert_result(line), "proved")

    def test_two_proving_tickets_are_counted(self):
        self.start()
        self.merge_ticket(1, PROVING)
        self.merge_ticket(2, {"src/old.py": "OLD = 2\n", "tests/test_b.py": "b\n"})
        verify = "grep -q 'VALUE = 2' src/app.py && { [ ! -e tests/test_b.py ] || grep -q 'OLD = 2' src/old.py; }"
        code, line, _ = self.check(verify=verify)
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 2 proved, 0 n/a)"))

    def test_the_base_merged_in_is_skipped(self):
        self.start()
        self.merge_ticket(1, PROVING)
        git("checkout", "-q", "main", cwd=self.clone)
        self.write("notes.md", "main moved\n")
        self.write("src/main_only.py", "M = 1\n")
        self.commit("main moves")
        git("checkout", "-q", self.agg, cwd=self.clone)
        git("merge", "-q", "--no-ff", "-m", "Merge main into spec", "main", cwd=self.clone)
        self.assertEqual(len(ticket.aggregate_merges(self.ctx().r, "main", "HEAD")), 1, "only the ticket merge")
        # judged as a unit, the base merge would bring source (main_only.py) with no test: the whole-diff check would too
        code, line, _ = self.check()
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (per merged ticket: 1 proved, 0 n/a)"))

    def test_a_branch_with_no_merges_has_no_per_ticket_path(self):
        self.start()
        git("checkout", "-q", "main", cwd=self.clone)
        self.write("notes.md", "main moved\n")
        self.commit("main moves")
        git("checkout", "-q", self.agg, cwd=self.clone)
        self.write("notes.md", "spec note\n")
        self.commit("spec direct")
        self.assertEqual(ticket.aggregate_merges(self.ctx().r, "main", "HEAD"), [])

    def test_a_non_merge_commit_on_the_chain_falls_back_to_the_whole_diff(self):
        self.start()
        self.merge_ticket(1, DOCS)
        self.write("tests/test_direct.py", "direct\n")
        self.commit("a direct commit")
        self.assertEqual(ticket.aggregate_merges(self.ctx().r, "main", "HEAD"), [])
        tip = git("rev-parse", "HEAD", cwd=self.clone)
        whole = ticket.revert_check_unit(self.ctx({"verify_command": "true"}), "main", tip, "whole")
        self.assertEqual(whole[:2], (1, "Revert check: FAILED: verify passes with the change reverted"),
                         "whole diff has docs and a test, and verify stays green: no merge named")
        self.assertEqual(self.check(verify="true"), whole, "revert_check_refs takes the whole-diff path for this branch")

    def test_a_plain_ticket_branch_is_judged_on_its_whole_diff(self):
        self.push_branch("ticket/9-x", PROVING)
        code, line, _ = ticket.revert_check_refs(self.ctx({"verify_command": VERIFY}), "main", "origin/ticket/9-x", "t")
        self.assertEqual((code, line), (0, "Revert check: verify fails with the change reverted (exit 1)"))

    def test_revert_result_says_what_each_line_means(self):
        for line, want in (
                ("Revert check: n/a (every merged ticket: no test files or no non-test files changed)", "n/a"),
                ("Revert check: n/a (no test files changed)", "n/a"),
                ("Revert check: verify fails with the change reverted (per merged ticket: 1 proved, 2 n/a)", "proved"),
                ("- **Revert check:** `verify fails with the change reverted (per merged ticket: 3 proved, 0 n/a)`", "proved"),
                ("Revert check: verify fails with the change reverted (exit 1)", "proved"),
                ("Revert check: inconclusive (the reverted code didn't build: error TS2304)", "inconclusive"),
                ("Revert check: inconclusive (verify can't run with the change reverted: exit 127) (merge abc1234: x)", "inconclusive"),
                ("Revert check: inconclusive (it won't reverse at the tip, and where it merged verify still passed without it (merge abc1234: x))", "inconclusive"),
                ("Revert check: FAILED: verify passes with the change reverted (merge abc1234: Merge pull request #4)", "failed"),
                ("Revert check: FAILED: verify fails on the head (exit 1) (merge abc1234: x)", "failed"),
                ("Revert check: not run", "unrecognized"), ("Revert check: done", "unrecognized"),
                ("Revert check:", None), ("Ran it.", None)):
            with self.subTest(line=line):
                self.assertEqual(ticket.revert_result(line), want)


if __name__ == "__main__":
    unittest.main()

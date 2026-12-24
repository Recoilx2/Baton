"""After a merge into main the main checkout follows origin/main when it safely can, and `next` warns when it cannot
and the change was to docs/agents/ (Baton issue #71). Real git: a bare origin, a clone, and a second clone that
stands in for GitHub's merge."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import contextlib
import io
import json
import subprocess
import sys
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import SIG_CC, ticket  # noqa: E402
from test_merge import RealRepo, git  # noqa: E402
from test_scenarios import GitRunner, Sim, run_git  # noqa: E402

merge = sys.modules["ticketlib.merge"]
reports = sys.modules["ticketlib.reports"]
OLD, NEW = {"roles": {"reviewer2": {"harness": "Fake"}}}, {"roles": {}}


class MainSync(RealRepo):
    def setUp(self):
        super().setUp()
        self.write("docs/agents/project.json", json.dumps(OLD))
        self.commit("settings")
        git("push", "-q", "origin", "main", cwd=self.clone)
        self.github = self.tmp / "github"
        git("clone", "-q", str(self.origin), str(self.github), cwd=self.tmp)
        for k, v in (("user.name", "t"), ("user.email", "t@t")):
            git("config", k, v, cwd=self.github)

    def merged_on_github(self, rel, text):
        """What GitHub did: a commit on origin's main that the clone has not seen."""
        p = self.github / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        git("add", "-A", cwd=self.github)
        git("commit", "-q", "-m", f"merge {rel}", cwd=self.github)
        git("push", "-q", "origin", "main", cwd=self.github)

    def sync(self):
        ctx, out = self.ctx(), io.StringIO()
        with contextlib.redirect_stdout(out):
            merge.sync_main_checkout(ctx)
        return out.getvalue(), reports.stale_settings(ctx)

    def settings(self):
        return ticket.read_config(self.clone, "project.json")

    def test_a_clean_main_checkout_follows_the_merge_and_says_so(self):
        self.merged_on_github("docs/agents/project.json", json.dumps(NEW))
        said, warning = self.sync()
        self.assertIn("origin/main", said)
        self.assertEqual((self.settings(), warning), (NEW, ""))

    def test_a_dirty_checkout_is_left_alone_and_next_warns(self):
        self.merged_on_github("docs/agents/project.json", json.dumps(NEW))
        self.write("notes.md", "unsaved\n")
        said, warning = self.sync()
        self.assertEqual((said, self.settings()), ("", OLD))
        self.assertIn("docs/agents", warning)
        self.assertEqual((self.clone / "notes.md").read_text(), "unsaved\n")

    def test_a_checkout_off_main_is_left_alone_and_next_warns(self):
        self.merged_on_github("docs/agents/project.json", json.dumps(NEW))
        git("checkout", "-q", "-b", "elsewhere", cwd=self.clone)
        before = git("rev-parse", "HEAD", cwd=self.clone)
        said, warning = self.sync()
        self.assertEqual((said, git("rev-parse", "HEAD", cwd=self.clone), self.settings()), ("", before, OLD))
        self.assertIn("docs/agents", warning)

    def test_a_merge_that_leaves_docs_agents_alone_gives_no_warning(self):
        self.merged_on_github("src/app.py", "VALUE = 2\n")
        self.write("notes.md", "unsaved\n")
        self.assertEqual(self.sync(), ("", ""))


class MergeSyncs(Sim):
    """`merge` syncs the checkout after a merge into main, never after one into a spec's branch."""

    def merge_and_count(self, pr):
        with mock.patch.object(merge, "sync_main_checkout") as sync:
            self.cc("merge", str(pr), "--owner-go-ahead", "ok")
        return sync.call_count

    def test_a_merge_into_main_syncs_the_checkout_once(self):
        self.plan()
        self.assertEqual(self.merge_and_count(self.gated_pr()), 1)

    def test_a_merge_into_a_spec_branch_does_not(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.assertEqual(self.merge_and_count(pr), 0)


class NextWarns(Sim):
    """The warning reaches `ticket.py next` as the orchestrator, and nobody else."""

    def setUp(self):
        super().setUp()
        origin, self.root = self.tmp / "origin.git", self.tmp / "workspace" / "demo"
        run_git("init", "-q", "--bare", "-b", "main", str(origin), cwd=self.tmp)
        run_git("clone", "-q", str(origin), str(self.root), cwd=self.tmp)
        run_git("clone", "-q", str(origin), str(self.tmp / "github"), cwd=self.tmp)
        for where in (self.root, self.tmp / "github"):
            for k, v in (("user.name", "t"), ("user.email", "t@t")):
                run_git("config", k, v, cwd=where)
        (self.root / "a.txt").write_text("a\n")
        run_git("add", "-A", cwd=self.root)
        run_git("commit", "-q", "-m", "init", cwd=self.root)
        run_git("push", "-q", "origin", "main", cwd=self.root)
        self.make_runner = lambda root: GitRunner(self.g, root)

    def merged_on_github(self, rel):
        run_git("pull", "-q", "origin", "main", cwd=self.tmp / "github")
        p = self.tmp / "github" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("changed\n")
        run_git("add", "-A", cwd=self.tmp / "github")
        run_git("commit", "-q", "-m", "merge", cwd=self.tmp / "github")
        run_git("push", "-q", "origin", "main", cwd=self.tmp / "github")
        run_git("fetch", "-q", "origin", cwd=self.root)

    def test_next_warns_the_orchestrator_only_when_the_change_was_to_docs_agents(self):
        self.merged_on_github("src/other.py")
        self.assertNotIn("docs/agents", self.next_err(SIG_CC, "orchestrator")[1])
        self.merged_on_github("docs/agents/project.json")
        self.assertIn("docs/agents", self.next_err(SIG_CC, "orchestrator")[1])


if __name__ == "__main__":
    unittest.main()

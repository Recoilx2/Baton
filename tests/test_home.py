"""skills/bt-setup/home.py: finds or refreshes the Baton checkout, prints its path last."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MASTER = Path(__file__).resolve().parents[1]
HOME_PY = MASTER / "skills/bt-setup/home.py"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main"]


def sh(*args, cwd=None):
    subprocess.run([*GIT, *args], cwd=cwd, check=True, capture_output=True)


class HomeScript(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        seed = self.tmp / "seed"
        seed.mkdir()
        (seed / "f.txt").write_text("1\n")
        sh("init", cwd=seed)
        sh("add", ".", cwd=seed)
        sh("commit", "-m", "one", cwd=seed)
        self.remote = self.tmp / "remote.git"
        sh("clone", "--bare", str(seed), str(self.remote))
        self.seed = seed
        sh("remote", "add", "origin", str(self.remote), cwd=seed)
        sh("push", "origin", "main", cwd=seed)
        self.cache = self.tmp / "cache"
        self.env = {**os.environ, "BATON_HOME": str(self.cache), "BATON_REPO": str(self.remote),
                    "BATON_CLONE_CMD": "git clone", "HOME": str(self.tmp / "home")}

    def run_home(self, script=None, env=None):
        if script is None:                                  # a copy outside any checkout, like a plain install
            script = self.tmp / "plain/skills/bt-setup/home.py"
            script.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(HOME_PY, script)
        return subprocess.run([sys.executable, "-I", str(script)], capture_output=True, text=True,
                              env=env or self.env, cwd=self.tmp)

    def push_new_commit(self):
        (self.seed / "f.txt").write_text("2\n")
        sh("commit", "-am", "two", cwd=self.seed)
        sh("push", "origin", "main", cwd=self.seed)

    def fake_checkout(self, name="co"):
        root = self.tmp / name
        (root / "template").mkdir(parents=True)
        (root / "skills/bt-setup").mkdir(parents=True)
        shutil.copy(HOME_PY, root / "skills/bt-setup/home.py")
        return root

    def test_absent_clones_and_prints_the_path_last(self):
        r = self.run_home()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1], str(self.cache.resolve()))
        self.assertTrue((self.cache / "f.txt").exists())

    def test_baton_home_tilde_is_expanded_and_absolute(self):
        env = {**self.env, "BATON_HOME": "~/bh"}
        (self.tmp / "home").mkdir()
        r = self.run_home(env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        want = (self.tmp / "home" / "bh").resolve()
        self.assertEqual(r.stdout.strip().splitlines()[-1], str(want))
        self.assertTrue((want / "f.txt").exists())
        self.assertFalse((self.tmp / "~").exists())

    def test_undeterminable_default_branch_says_so(self):
        self.run_home()
        sh("remote", "set-head", "origin", "-d", cwd=self.cache)
        sh("update-ref", "-d", "refs/remotes/origin/main", cwd=self.cache)
        r = self.run_home()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("could not determine the default branch", r.stderr)
        self.assertIn("remote set-head origin --auto", r.stderr)
        self.assertNotIn("None", r.stderr)

    def test_clean_checkout_on_default_branch_pulls(self):
        self.run_home()
        self.push_new_commit()
        r = self.run_home()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.cache / "f.txt").read_text(), "2\n")
        self.assertEqual(r.stdout.strip().splitlines()[-1], str(self.cache.resolve()))

    def test_rewritten_upstream_history_moves_the_copy_and_keeps_the_old_tip(self):
        self.run_home()
        old = subprocess.run(["git", "-C", str(self.cache), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        (self.seed / "f.txt").write_text("rewritten\n")
        sh("commit", "-a", "--amend", "-m", "one, rewritten", cwd=self.seed)
        sh("push", "--force", "origin", "main", cwd=self.seed)
        r = self.run_home()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.cache / "f.txt").read_text(), "rewritten\n")
        kept = subprocess.run(["git", "-C", str(self.cache), "rev-parse", f"before-rewrite-{old[:7]}"],
                              capture_output=True, text=True).stdout.strip()
        self.assertEqual(kept, old, "the old tip is kept on a branch")

    def test_dirty_tree_refuses_without_pulling(self):
        self.run_home()
        self.push_new_commit()
        (self.cache / "scratch.txt").write_text("x")
        r = self.run_home()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("local changes", r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)
        self.assertEqual((self.cache / "f.txt").read_text(), "1\n")

    def test_wrong_branch_refuses_without_pulling(self):
        self.run_home()
        sh("checkout", "-b", "topic", "--track", "origin/main", cwd=self.cache)
        self.push_new_commit()
        r = self.run_home()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not the default branch", r.stderr)
        self.assertEqual((self.cache / "f.txt").read_text(), "1\n")

    def test_checkout_it_sits_in_is_used_and_not_pulled(self):
        co = self.fake_checkout()
        r = self.run_home(co / "skills/bt-setup/home.py", {**self.env, "BATON_HOME": str(self.tmp / "unused")})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1], str(co.resolve()))
        self.assertFalse((self.tmp / "unused").exists())

    def test_symlinked_install_is_not_a_checkout(self):
        # a CLI install: <home>/.agents/skills/bt-setup holds the files, <home>/.claude/skills/bt-setup links to it
        agents = self.tmp / "home/.agents/skills/bt-setup"
        agents.mkdir(parents=True)
        shutil.copy(HOME_PY, agents / "home.py")
        link = self.tmp / "home/.claude/skills/bt-setup"
        link.parent.mkdir(parents=True)
        link.symlink_to(agents)
        for decoy in ("home/.claude",):                      # two levels up from the unresolved link
            (self.tmp / decoy / "template").mkdir(exist_ok=True)
        for via in (agents, link):
            r = self.run_home(via / "home.py")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip().splitlines()[-1], str(self.cache.resolve()))
        # a link from an install into a real checkout resolves to that checkout
        co = self.fake_checkout("co2")
        via = self.tmp / "link2"
        via.symlink_to(co / "skills/bt-setup")
        r = self.run_home(via / "home.py")
        self.assertEqual(r.stdout.strip().splitlines()[-1], str(co.resolve()))

    def test_symlinked_install_with_a_stale_copy_gets_the_differs_line(self):
        agents = self.tmp / "home/.agents/skills/bt-setup"
        agents.mkdir(parents=True)
        shutil.copy(HOME_PY, agents / "home.py")
        (agents / "SKILL.md").write_text("stale\n")
        link = self.tmp / "home/.claude/skills/bt-setup"
        link.parent.mkdir(parents=True)
        link.symlink_to(agents)
        self.publish_skill(home=HOME_PY.read_text())
        for via in (agents, link):
            lines = self.run_home(via / "home.py").stdout.strip().splitlines()
            self.assertEqual(len(lines), 2, lines)
            self.assertIn(f"follow {self.cache.resolve()}/skills/bt-setup/SKILL.md", lines[0])
            self.assertEqual(lines[1], str(self.cache.resolve()))

    def test_behind_checkout_prints_a_note_but_never_fails(self):
        co = self.tmp / "co3"
        sh("clone", str(self.remote), str(co))
        (co / "template").mkdir()
        (co / "skills/bt-setup").mkdir(parents=True)
        shutil.copy(HOME_PY, co / "skills/bt-setup/home.py")
        self.push_new_commit()
        r = self.run_home(co / "skills/bt-setup/home.py")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("behind", r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1], str(co.resolve()))
        sh("remote", "set-url", "origin", str(self.tmp / "gone.git"), cwd=co)      # offline: still no failure
        self.assertEqual(self.run_home(co / "skills/bt-setup/home.py").returncode, 0)

    def publish_skill(self, skill="s\n", home="h\n"):
        """Put skills/bt-setup into the remote, so a clone of it has Baton's own copy."""
        d = self.seed / "skills/bt-setup"
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(skill)
        (d / "home.py").write_text(home)
        sh("add", ".", cwd=self.seed)
        sh("commit", "-m", "skill", cwd=self.seed)
        sh("push", "origin", "main", cwd=self.seed)

    def plain_install(self, skill="s\n", home=None):
        d = self.tmp / "plain/skills/bt-setup"
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(skill)
        shutil.copy(HOME_PY, d / "home.py")
        return d / "home.py"

    def test_same_skill_files_print_no_differs_line(self):
        script = self.plain_install()
        self.publish_skill(home=script.read_text())
        r = self.run_home(script)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().splitlines(), [str(self.cache.resolve())])

    def test_different_skill_prints_one_line_with_path_and_repo_before_the_path(self):
        script = self.plain_install(skill="old\n")
        self.publish_skill(home=script.read_text())
        r = self.run_home(script)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.strip().splitlines()
        home = self.cache.resolve()
        self.assertEqual(lines, [
            f"This installed bt-setup differs from Baton's: follow {home}/skills/bt-setup/SKILL.md for this run, "
            f"and update the install with: npx skills add {self.remote} --skill bt-setup -g",
            str(home)])

    def test_different_home_py_alone_prints_the_line(self):
        script = self.plain_install()
        self.publish_skill(home="newer\n")
        self.assertIn("differs from Baton's", self.run_home(script).stdout)

    def test_default_repo_is_named_when_baton_repo_is_unset(self):
        script = self.plain_install(skill="old\n")
        self.publish_skill(home=script.read_text())
        self.run_home(script)                                # clone it first
        env = {k: v for k, v in self.env.items() if k != "BATON_REPO"}
        r = self.run_home(script, env)
        self.assertIn("npx skills add Recoilx2/Baton --skill bt-setup -g", r.stdout)
        self.assertEqual(r.stdout.strip().splitlines()[-1], str(self.cache.resolve()))

    def test_checkout_prints_no_differs_line(self):
        co = self.fake_checkout()
        (co / "skills/bt-setup/SKILL.md").write_text("mine\n")
        self.publish_skill(skill="other\n")
        r = self.run_home(co / "skills/bt-setup/home.py", {**self.env, "BATON_HOME": str(self.tmp / "unused")})
        self.assertEqual(r.stdout.strip().splitlines(), [str(co.resolve())])


if __name__ == "__main__":
    unittest.main()

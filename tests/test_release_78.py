"""7.8: uninstall removes what install recorded, and nothing else."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_release_77 import InstalledProject, git  # noqa: E402
from test_contract import MASTER, TPL, setup  # noqa: E402


def snapshot(ws: Path) -> dict:
    """Every file (bytes) and folder under the workspace except the repo's .git, so a stray folder shows up too."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(ws):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for d in dirnames:
            out[os.path.relpath(os.path.join(dirpath, d), ws) + "/"] = None
        for f in filenames:
            p = Path(dirpath) / f
            out[os.path.relpath(p, ws)] = p.read_bytes() if not p.is_symlink() else os.readlink(p)
    return out


class Uninstall78(InstalledProject):
    def setUp(self):
        super().setUp()
        (self.proj / "src").mkdir()
        (self.proj / "src/app.py").write_text("print(1)\n")

    def commit(self):
        git("add", "-A", cwd=self.proj)
        git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty", "-m", "i", cwd=self.proj)

    def uninstall(self, *args, cwd=None):
        return self.py(self.proj / "tools/agents/setup.py", "uninstall", *args, cwd=cwd or self.proj)

    def config(self):
        return git("config", "--local", "--list", cwd=self.proj).stdout

    def drift(self, gitignore):
        """install then uninstall leaves the workspace and git config as they were, but for the project-owned files."""
        if gitignore is not None:
            (self.proj / ".gitignore").write_bytes(gitignore)
        self.commit()
        before, conf = snapshot(self.ws), self.config()
        r = self.install()
        self.assertEqual(r.returncode, 0 if "FAIL" not in r.stdout else r.returncode)
        self.assertTrue((self.proj / "docs/agents/.contract-manifest.json").exists(), r.stdout + r.stderr)
        u = self.uninstall()
        self.assertEqual(u.returncode, 0, u.stdout + u.stderr)
        after = snapshot(self.ws)
        owned = {d for rel in setup.PROJECT_OWNED for d in setup.destinations(rel)}
        for rel in owned:
            after.pop(f"demo/{rel}", None)
        extra = {k: v for k, v in after.items() if k not in before}
        extra = {k: v for k, v in extra.items() if not (k.endswith("/") and any(o.startswith(k[len("demo/"):]) for o in owned))}
        self.maxDiff = None
        self.assertEqual(sorted(extra), [], "install wrote what uninstall didn't remove:\n" + u.stdout)
        self.assertEqual({k: v for k, v in before.items() if after.get(k, "gone") != v}, {}, "uninstall changed or removed what was there")
        self.assertEqual(self.config(), conf, "git config is as before")
        return u

    def test_an_existing_gitignore_comes_back_byte_for_byte(self):
        self.drift(b"node_modules/\n*.log\n")

    def test_a_repo_without_a_gitignore_ends_without_one(self):
        self.drift(None)

    def test_a_crlf_gitignore_comes_back_byte_for_byte(self):
        self.drift(b"node_modules/\r\n*.log\r\n")

    def test_there_is_no_manifest_so_uninstall_refuses_and_touches_nothing(self):
        self.commit()
        before = snapshot(self.ws)
        u = self.py(self.setup_py, "uninstall", cwd=self.proj)
        self.assertNotEqual(u.returncode, 0)
        self.assertIn("Baton isn't installed here", u.stdout + u.stderr)
        self.assertEqual(snapshot(self.ws), before)

    def test_a_file_changed_since_install_is_kept_and_listed(self):
        self.install()
        f = self.proj / "docs/agents/contract.md"
        f.write_text(f.read_text() + "\nmine\n")
        u = self.uninstall()
        self.assertIn("docs/agents/contract.md: changed since install; delete it yourself if you want", u.stdout)
        self.assertTrue(f.exists())
        self.assertFalse((self.proj / "docs/agents/.contract-manifest.json").exists())

    def test_the_project_owned_files_are_kept_and_listed(self):
        self.install()
        u = self.uninstall()
        for rel in sorted(setup.PROJECT_OWNED):
            self.assertTrue((self.proj / rel).exists(), rel)
            self.assertIn(f"{rel}: the project's own (project-owned)", u.stdout)

    def test_a_file_that_was_already_there_and_identical_is_not_ours_to_delete(self):
        mine = self.proj / "docs/agents/steps"
        mine.mkdir(parents=True)
        src = next((TPL / "docs/agents/steps").glob("*.md"))
        (mine / src.name).write_bytes(src.read_bytes())
        self.commit()
        self.install()
        u = self.uninstall()
        self.assertTrue((mine / src.name).exists())
        self.assertIn(f"docs/agents/steps/{src.name}: was already there, identical, before install", u.stdout)

    def test_an_existing_empty_gitignore_is_kept_and_a_users_own_lines_stay(self):
        (self.proj / ".gitignore").write_bytes(b"")
        self.install()
        with open(self.proj / ".gitignore", "a") as f:
            f.write("dist/\n")
        self.uninstall()
        self.assertEqual((self.proj / ".gitignore").read_text(), "dist/\n")
        (self.proj / ".gitignore").write_text("")
        self.install()
        self.assertIn("(baton)", (self.proj / ".gitignore").read_text())
        self.uninstall()
        self.assertEqual((self.proj / ".gitignore").read_text(), "", "nothing else was left, and the file is kept")

    def test_a_settings_file_that_was_there_comes_back_as_it_was(self):
        (self.proj / ".claude").mkdir()
        original = '{"permissions": {"allow": ["Bash(ls)"]}}\n'
        (self.proj / ".claude/settings.local.json").write_text(original)
        self.install()
        self.assertNotEqual((self.proj / ".claude/settings.local.json").read_text(), original)
        u = self.uninstall()
        self.assertEqual((self.proj / ".claude/settings.local.json").read_text(), original)
        self.assertIn(".claude/settings.local.json (put back as it was before install)", u.stdout)

    def test_a_settings_file_edited_after_install_is_kept(self):
        self.install()
        f = self.proj / ".claude/settings.local.json"
        f.write_text(f.read_text() + "\n")
        u = self.uninstall()
        self.assertTrue(f.exists())
        self.assertIn(".claude/settings.local.json: changed since setup wrote it", u.stdout)

    def test_hooks_path_is_unset_only_when_install_set_it_and_it_is_still_batons(self):
        self.commit()
        self.install()
        self.assertEqual(git("config", "core.hooksPath", cwd=self.proj).stdout.strip(), setup.HOOKS)
        git("config", "core.hooksPath", "elsewhere/hooks", cwd=self.proj)
        u = self.uninstall()
        self.assertEqual(git("config", "core.hooksPath", cwd=self.proj).stdout.strip(), "elsewhere/hooks")
        self.assertIn("git config core.hooksPath: no longer Baton's value", u.stdout)

    def test_a_hooks_path_the_user_already_had_is_never_unset(self):
        git("config", "core.hooksPath", setup.HOOKS, cwd=self.proj)
        self.install()
        self.uninstall()
        self.assertEqual(git("config", "core.hooksPath", cwd=self.proj).stdout.strip(), setup.HOOKS)

    def test_files_sync_and_ci_add_later_are_recorded_and_removed_too(self):
        self.install()
        new = self.master / "template/skills/bt-newskill/SKILL.md"
        new.parent.mkdir(parents=True)
        new.write_text("# new\n")
        src = self.master / "template/tools/agents/setup.py"
        src.write_text(src.read_text() + "\n# newer\n")        # sync then re-runs itself: what the first run added must already be recorded
        sync = self.py(self.proj / "tools/agents/setup.py", "sync", "--master", self.master, cwd=self.proj)
        self.assertEqual(sync.returncode, 0, sync.stderr)
        self.assertTrue((self.proj / ".claude/skills/bt-newskill/SKILL.md").exists())
        ci = self.py(self.proj / "tools/agents/setup.py", "ci", "--write", cwd=self.proj)
        self.assertEqual(ci.returncode, 0, ci.stdout + ci.stderr)
        self.assertTrue((self.proj / ".github/workflows/verify.yml").exists())
        self.uninstall()
        self.assertFalse((self.proj / ".claude").exists())
        self.assertFalse((self.proj / ".agents").exists())
        self.assertFalse((self.proj / ".github").exists())

    def test_it_never_touches_github_and_says_what_is_left_there(self):
        spy = self.tmp / "spy"
        spy.mkdir()
        (spy / "gh").write_text(f"#!/bin/sh\necho called >> {self.tmp}/gh-called\nexit 1\n")
        (spy / "gh").chmod(0o755)
        self.install()
        pj = self.proj / "docs/agents/project.json"
        pj.write_text(json.dumps(dict(json.loads(pj.read_text()), small_fixes_spec=4)))
        env = dict(os.environ, PATH=f"{spy}:{os.environ['PATH']}")
        u = subprocess.run([sys.executable, str(self.proj / "tools/agents/setup.py"), "uninstall"], cwd=self.proj, capture_output=True,
                           text=True, env=env)
        self.assertFalse((self.tmp / "gh-called").exists(), "uninstall never calls gh")
        self.assertIn("Left on GitHub (never touched here): the 17 labels", u.stdout)
        self.assertIn("the Small fixes spec #4 and its branch spec/4-small-fixes", u.stdout)

    def test_project_picks_the_folder_from_anywhere(self):
        self.install()
        script = self.proj / "tools/agents/setup.py"
        u = self.py(script, "uninstall", "--project", self.proj, cwd=self.tmp)
        self.assertEqual(u.returncode, 0, u.stdout + u.stderr)
        self.assertFalse((self.proj / "docs/agents/.contract-manifest.json").exists())

    def test_a_manifest_without_a_record_still_removes_its_files_and_their_folders(self):
        self.install()
        mp = self.proj / "docs/agents/.contract-manifest.json"
        man = json.loads(mp.read_text())
        man.pop("created")                                  # installed before 7.8
        mp.write_text(json.dumps(man))
        self.uninstall()
        self.assertEqual(sorted(p.name for p in (self.proj / ".claude").iterdir()), ["settings.local.json"], "no record of it")
        self.assertFalse((self.proj / ".agents").exists())
        self.assertFalse((self.proj / "tools").exists())

    def test_a_managed_block_written_by_check_fix_comes_out_with_the_rest(self):
        self.drift_with_fix(b".claude/*\n")

    def drift_with_fix(self, gitignore):
        (self.proj / ".gitignore").write_bytes(gitignore)
        self.commit()
        before, conf = snapshot(self.ws), self.config()
        self.install()
        fix = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", "--fix", cwd=self.proj).stdout
        self.assertIn("managed block in .gitignore", fix)
        self.uninstall()
        self.assertEqual((self.proj / ".gitignore").read_bytes(), gitignore)
        after = snapshot(self.ws)
        for rel in {d for r in setup.PROJECT_OWNED for d in setup.destinations(r)}:
            after.pop(f"demo/{rel}", None)
        left = [k for k in after if k not in before and not k.startswith(("demo/docs/",)) and k != "demo/docs/"]
        self.assertEqual(left, [])
        self.assertEqual(self.config(), conf)

    def test_folders_that_check_fix_recreates_later_are_recorded_too(self):
        self.commit()
        before = snapshot(self.ws)
        self.install()
        for d in (self.proj / ".work", self.ws / ".worktrees"):
            shutil.rmtree(d)
        self.py(self.proj / "tools/agents/setup.py", "check", "--quick", "--fix", cwd=self.proj)
        self.assertTrue((self.proj / ".work").is_dir())
        self.assertTrue((self.ws / ".worktrees/demo").is_dir())
        self.uninstall()
        owned = {f"demo/{d}" for r in setup.PROJECT_OWNED for d in setup.destinations(r)}
        left = [k for k in snapshot(self.ws) if k not in before and k not in owned and not k.startswith("demo/docs")]
        self.assertEqual(left, [])

    def test_a_gitignore_without_a_final_newline_gets_its_own_line_for_batons_first_block(self):
        (self.proj / ".gitignore").write_bytes(b"node_modules/")
        self.install()
        self.assertTrue((self.proj / ".gitignore").read_text().startswith("node_modules/\n# "))

    def test_a_hooks_path_that_check_fix_sets_later_is_recorded_too(self):
        self.commit()
        git("config", "core.hooksPath", "other/hooks", cwd=self.proj)
        conf_before = self.config()
        self.install()
        git("config", "--unset", "core.hooksPath", cwd=self.proj)
        self.py(self.proj / "tools/agents/setup.py", "check", "--quick", "--fix", cwd=self.proj)
        self.assertEqual(git("config", "core.hooksPath", cwd=self.proj).stdout.strip(), setup.HOOKS)
        self.uninstall()
        self.assertEqual(git("config", "--get", "core.hooksPath", cwd=self.proj, check=False).stdout.strip(), "")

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


GIT_VOLATILE = {"objects", "refs", "logs", "index", "HEAD", "ORIG_HEAD", "FETCH_HEAD", "packed-refs", "worktrees"}


def snapshot(ws: Path) -> dict:
    """Every file (bytes) and folder under the workspace, including each repo's .git config, info/ and hooks/ (but not
    its objects, refs, logs, index or HEAD), so a stray folder or a line in .git/info/exclude shows up too."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(ws):
        if Path(dirpath).name == ".git":
            dirnames[:] = [d for d in dirnames if d not in GIT_VOLATILE]
            filenames = [f for f in filenames if f not in GIT_VOLATILE]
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
        mine = self.proj / "docs/agents/templates"
        mine.mkdir(parents=True)
        src = next((TPL / "docs/agents/templates").glob("*.md"))
        (mine / src.name).write_bytes(src.read_bytes())
        self.commit()
        self.install()
        u = self.uninstall()
        self.assertTrue((mine / src.name).exists())
        self.assertIn(f"docs/agents/templates/{src.name}: was there before Baton; kept", u.stdout)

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
        line = next(l for l in u.stdout.splitlines() if "Left on GitHub" in l)
        self.assertIn("the labels in docs/agents/labels.json", line)
        self.assertIn("the Small fixes spec and its branch", line)
        self.assertNotIn("#", line)

    def test_project_picks_the_folder_from_anywhere(self):
        self.install()
        script = self.proj / "tools/agents/setup.py"
        u = self.py(script, "uninstall", "--project", self.proj, cwd=self.tmp)
        self.assertEqual(u.returncode, 0, u.stdout + u.stderr)
        self.assertFalse((self.proj / "docs/agents/.contract-manifest.json").exists())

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

    def settings_original(self, nl="\n"):
        text = json.dumps({"permissions": {"allow": ["Bash(ls)"]}}, indent=2) + "\n"
        return text.replace("\n", nl).encode()

    def test_a_settings_file_that_was_there_loses_only_the_key_baton_added(self):
        (self.proj / ".claude").mkdir()
        original = self.settings_original()
        (self.proj / ".claude/settings.local.json").write_bytes(original)
        self.install()
        installed = json.loads((self.proj / ".claude/settings.local.json").read_text())
        self.assertIn("PATH", installed["env"])
        u = self.uninstall()
        self.assertEqual((self.proj / ".claude/settings.local.json").read_bytes(), original)
        self.assertIn(".claude/settings.local.json: env.PATH (the rest is yours and stays)", u.stdout)

    def test_a_crlf_settings_file_stays_crlf_through_install_and_uninstall(self):
        (self.proj / ".claude").mkdir()
        original = self.settings_original("\r\n")
        (self.proj / ".claude/settings.local.json").write_bytes(original)
        self.install()
        installed = (self.proj / ".claude/settings.local.json").read_bytes()
        self.assertEqual(installed.count(b"\n"), installed.count(b"\r\n"), "install wrote no bare LF")
        self.uninstall()
        self.assertEqual((self.proj / ".claude/settings.local.json").read_bytes(), original)

    def test_a_key_the_user_added_to_the_settings_file_after_install_stays(self):
        self.install()
        f = self.proj / ".claude/settings.local.json"
        cfg = json.loads(f.read_text())
        cfg["model"] = "mine"
        f.write_text(json.dumps(cfg, indent=2) + "\n")
        self.uninstall()
        self.assertEqual(json.loads(f.read_text()), {"model": "mine"})

    def test_the_settings_file_goes_when_baton_was_all_it_held(self):
        self.install()
        self.uninstall()
        self.assertFalse((self.proj / ".claude").exists())

    def test_hooks_path_is_unset_whenever_it_is_batons_value_and_left_when_it_is_not(self):
        self.commit()
        git("config", "core.hooksPath", setup.HOOKS, cwd=self.proj)          # even one that was there before
        self.install()
        u = self.uninstall()
        self.assertEqual(git("config", "--get", "core.hooksPath", cwd=self.proj, check=False).stdout.strip(), "")
        removed = u.stdout.split("Removed (")[1].split("Kept (")[0]
        self.assertIn("git config core.hooksPath", removed)
        git("config", "core.hooksPath", "elsewhere/hooks", cwd=self.proj)
        self.install()
        self.uninstall()
        self.assertEqual(git("config", "core.hooksPath", cwd=self.proj).stdout.strip(), "elsewhere/hooks")

    def test_work_and_the_worktree_folder_go_by_rule_and_a_busy_worktree_folder_is_listed(self):
        self.commit()
        self.install()
        (self.proj / ".work/mine.txt").write_text("scratch\n")
        wt = self.ws / ".worktrees/demo/feature"
        wt.mkdir(parents=True)
        (wt / "f").write_text("x")
        u = self.uninstall()
        self.assertFalse((self.proj / ".work").exists())
        self.assertTrue(wt.exists())
        self.assertIn("not empty (worktrees of this project)", u.stdout)
        shutil.rmtree(self.ws / ".worktrees/demo/feature")
        self.install()
        self.uninstall()
        self.assertFalse((self.ws / ".worktrees").exists())

    def test_a_folder_kept_because_it_holds_the_users_files_is_listed(self):
        self.install()
        (self.proj / "tools/mine.sh").write_text("echo\n")
        u = self.uninstall()
        self.assertIn("tools/: not empty (it holds files that aren't Baton's)", u.stdout)

    def test_files_that_become_visible_to_git_are_warned_about(self):
        (self.proj / ".gitignore").write_text("node_modules/\n")
        self.commit()
        self.install()
        (self.proj / ".env").write_text("API_KEY=x\n")
        (self.proj / "notes.txt").write_text("fine\n")
        u = self.uninstall()
        self.assertIn("WARNING: now visible to git (1)", u.stdout)
        self.assertIn("  .env", u.stdout)
        self.assertNotIn("  notes.txt", u.stdout)
        self.assertIn("don't commit secrets such as .env", u.stdout)

    def gitignore_after_install(self, original):
        (self.proj / ".gitignore").write_bytes(original)
        self.commit()
        self.install()
        return (self.proj / ".gitignore").read_bytes()

    def test_a_gitignore_without_a_final_newline_comes_back_without_one(self):
        for original in (b"node_modules/", b"a\r\nnode_modules/"):
            with self.subTest(original=original):
                self.setUp()
                installed = self.gitignore_after_install(original)
                self.assertTrue(installed.startswith(original + (b"\r\n" if b"\r" in original else b"\n")))
                self.uninstall()
                self.assertEqual((self.proj / ".gitignore").read_bytes(), original)

    def test_a_user_line_right_after_the_last_block_stays_even_with_the_trailing_blank_stripped(self):
        installed = self.gitignore_after_install(b"node_modules/\n")
        (self.proj / ".gitignore").write_bytes(installed.rstrip(b"\n") + b"\ndist/\n")
        self.uninstall()
        self.assertEqual((self.proj / ".gitignore").read_bytes(), b"node_modules/\ndist/\n")

    def test_a_user_line_inside_a_block_stays(self):
        installed = self.gitignore_after_install(b"node_modules/\n")
        mine = installed.replace(b"!.env.template\n", b"!.env.template\nsecrets.json\n")
        self.assertNotEqual(mine, installed)
        (self.proj / ".gitignore").write_bytes(mine)
        self.uninstall()
        self.assertEqual((self.proj / ".gitignore").read_bytes(), b"node_modules/\nsecrets.json\n")

    def test_a_user_blank_line_before_the_first_block_stays(self):
        self.gitignore_after_install(b"a\n\n")
        self.uninstall()
        self.assertEqual((self.proj / ".gitignore").read_bytes(), b"a\n\n")

    def test_a_clone_running_check_fix_has_nothing_to_commit(self):
        self.commit()
        origin = self.tmp / "shared.git"
        git("init", "-q", "--bare", str(origin), cwd=self.tmp)
        self.install()
        self.commit()
        git("-c", "core.hooksPath=/dev/null", "push", "-q", str(origin), "HEAD:refs/heads/main", cwd=self.proj)
        other = self.tmp / "clone"
        other.mkdir()
        git("clone", "-q", "-b", "main", str(origin), "demo", cwd=other)
        mine = other / "demo"
        self.py(mine / "tools/agents/setup.py", "check", "--quick", "--fix", cwd=mine)
        self.assertEqual(git("diff", cwd=mine).stdout, "")
        self.assertEqual(git("status", "--porcelain", cwd=mine).stdout, "")

    def test_an_install_from_before_7_8_comes_clean_after_sync_and_uninstall(self):
        old = self.tmp / "old-baton"
        old.mkdir()
        archive = subprocess.run(["git", "archive", "09dbe2e", "template", "skills", "harnesses", "loops.json"], cwd=MASTER,
                                 capture_output=True)
        if archive.returncode != 0:
            self.skipTest("the 7.7 release commit isn't in this checkout")
        subprocess.run(["tar", "-x", "-C", str(old)], input=archive.stdout, check=True)
        (self.proj / ".gitignore").write_bytes(b"node_modules/\n")
        self.commit()
        before, conf = snapshot(self.ws), self.config()
        r = self.py(old / "template/tools/agents/setup.py", "install", "--project", self.proj, "--verify", "true", cwd=self.proj)
        self.assertTrue((self.proj / "docs/agents/.contract-manifest.json").exists(), r.stdout + r.stderr)
        self.assertEqual(json.loads((self.proj / "docs/agents/.contract-manifest.json").read_text())["contract_version"], "7.7")
        s = self.py(self.proj / "tools/agents/setup.py", "sync", "--master", self.master, "--accept-major", cwd=self.proj)
        self.assertEqual(s.returncode, 0, s.stderr)
        u = self.uninstall()
        self.assertEqual(u.returncode, 0, u.stdout + u.stderr)
        after = snapshot(self.ws)
        owned = {f"demo/{d}" for rel in setup.PROJECT_OWNED for d in setup.destinations(rel)}
        extra = [k for k in after if k not in before and k not in owned and not k.startswith("demo/docs")]
        self.assertEqual(extra, [])
        self.assertEqual({k: v for k, v in before.items() if after.get(k, "gone") != v}, {})
        self.assertEqual(self.config(), conf, "hooksPath is gone")
        self.assertFalse((self.ws / ".worktrees").exists())

    def test_ci_write_refuses_a_differing_workflow_it_didnt_create(self):
        self.install()
        wf = self.proj / ".github/workflows/verify.yml"
        wf.parent.mkdir(parents=True, exist_ok=True)
        original = "name: local draft\nenv:\n  TOKEN: FAKE-SECRET-XYZ\n"
        wf.write_text(original)
        r = self.py(self.proj / "tools/agents/setup.py", "ci", "--write", cwd=self.proj)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("merge or remove it first", r.stdout + r.stderr)
        self.assertEqual(wf.read_text(), original)
        man = (self.proj / "docs/agents/.contract-manifest.json").read_text()
        self.assertNotIn("FAKE-SECRET-XYZ", man)
        self.assertNotIn(".github/workflows/verify.yml", json.loads(man)["created"].get("files", {}))

    def test_ci_write_updates_its_own_workflow_when_the_setup_step_changes(self):
        self.install()
        script = self.proj / "tools/agents/setup.py"
        mp = self.proj / "docs/agents/.contract-manifest.json"
        rel = ".github/workflows/verify.yml"
        first = "- uses: actions/setup-python@v5"
        second = "- uses: actions/setup-node@v4"
        r = self.py(script, "ci", "--write", "--setup-step", first, cwd=self.proj)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        wf = self.proj / rel
        before = wf.read_text()
        self.assertEqual(json.loads(mp.read_text())["created"]["files"][rel], {"after": setup.sha(wf)})

        r = self.py(script, "ci", "--write", "--setup-step", second, cwd=self.proj)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("actions/setup-node@v4", wf.read_text())
        self.assertNotEqual(wf.read_text(), before)
        self.assertEqual(json.loads(mp.read_text())["created"]["files"][rel], {"after": setup.sha(wf)})

        u = self.uninstall()
        self.assertEqual(u.returncode, 0, u.stdout + u.stderr)
        self.assertFalse(wf.exists(), u.stdout)

    def test_the_manifest_records_only_a_sha_for_a_workflow_ci_created(self):
        self.install()
        r = self.py(self.proj / "tools/agents/setup.py", "ci", "--write", cwd=self.proj)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        wf = self.proj / ".github/workflows/verify.yml"
        man = (self.proj / "docs/agents/.contract-manifest.json").read_text()
        rec = json.loads(man)["created"]["files"][".github/workflows/verify.yml"]
        self.assertEqual(rec, {"after": setup.sha(wf)})
        for content in ("name: ", "on:", "jobs:", "run:", "pull_request", "# No language setup steps"):
            with self.subTest(content=content):
                self.assertNotIn(content, man, "the tracked manifest holds file content")

    def test_ci_write_without_a_manifest_skips_recording(self):
        self.install()
        mp = self.proj / "docs/agents/.contract-manifest.json"
        mp.unlink()
        r = self.py(self.proj / "tools/agents/setup.py", "ci", "--write", cwd=self.proj)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.proj / ".github/workflows/verify.yml").exists())
        self.assertFalse(mp.exists(), "no manifest was created just to record a workflow")

    def test_ci_write_leaves_an_identical_existing_workflow_unrecorded(self):
        self.install()
        script = self.proj / "tools/agents/setup.py"
        self.py(script, "ci", "--write", cwd=self.proj)
        mp = self.proj / "docs/agents/.contract-manifest.json"
        man = json.loads(mp.read_text())
        del man["created"]["files"][".github/workflows/verify.yml"]
        mp.write_text(json.dumps(man, indent=2) + "\n")
        r = self.py(script, "ci", "--write", cwd=self.proj)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn(".github/workflows/verify.yml",
                         json.loads(mp.read_text())["created"].get("files", {}))

    def test_uninstall_deletes_an_unchanged_workflow_ci_created(self):
        self.install()
        r = self.py(self.proj / "tools/agents/setup.py", "ci", "--write", cwd=self.proj)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        u = self.uninstall()
        self.assertFalse((self.proj / ".github/workflows/verify.yml").exists())
        self.assertIn(".github/workflows/verify.yml", u.stdout)

    def test_a_ci_workflow_edited_since_it_was_written_is_kept(self):
        self.install()
        self.py(self.proj / "tools/agents/setup.py", "ci", "--write", cwd=self.proj)
        wf = self.proj / ".github/workflows/verify.yml"
        wf.write_text(wf.read_text() + "# mine\n")
        u = self.uninstall()
        self.assertTrue(wf.exists())
        self.assertIn(".github/workflows/verify.yml: changed since setup wrote it", u.stdout)

    # 1. .work/ is per-machine: install records only whether it made it; git decides what is tracked.
    def test_install_records_having_made_work_and_uninstall_takes_it_away(self):
        self.install()
        man = json.loads((self.proj / "docs/agents/.contract-manifest.json").read_text())
        self.assertTrue(man["created"]["work_created"])
        u = self.uninstall()
        self.assertIn(".work/ (agent scratch)", u.stdout)
        self.assertFalse((self.proj / ".work").exists())

    def test_a_work_folder_the_user_had_is_not_deleted(self):
        self.commit()
        work = self.proj / ".work"
        work.mkdir()
        (work / "mine.txt").write_text("mine\n")
        self.install()
        man = json.loads((self.proj / "docs/agents/.contract-manifest.json").read_text())
        self.assertFalse(man["created"]["work_created"])
        u = self.uninstall()
        self.assertTrue((work / "mine.txt").exists())
        self.assertIn(".work/: was there before Baton; kept", u.stdout)

    def test_tracked_files_under_work_are_never_deleted(self):
        self.commit()
        work = self.proj / ".work"
        work.mkdir()
        mine = work / "keep.txt"
        mine.write_text("tracked scratch\n")
        git("add", "-f", ".work/keep.txt", cwd=self.proj)
        git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null",
            "commit", "-q", "-m", "work", cwd=self.proj)
        self.install()
        u = self.uninstall()
        self.assertTrue(mine.exists())
        self.assertEqual(mine.read_text(), "tracked scratch\n")
        self.assertIn(".work/: holds files git tracks", u.stdout)

    # 2. uninstall acts on this top level and refuses a linked worktree.
    def test_uninstall_uses_the_cwd_top_level_and_refuses_a_linked_worktree(self):
        self.commit()
        self.install()
        wt = self.ws / ".worktrees/demo/feature"
        git("worktree", "add", "-q", "-b", "feature", str(wt), cwd=self.proj)
        before = snapshot(self.ws)
        u = self.py(self.proj / "tools/agents/setup.py", "uninstall", cwd=wt)
        self.assertNotEqual(u.returncode, 0)
        msg = u.stdout + u.stderr
        self.assertIn("linked worktree", msg)
        self.assertIn("main checkout", msg)
        self.assertIn("branch", msg)
        self.assertEqual(snapshot(self.ws), before)
        self.assertTrue((self.proj / "docs/agents/.contract-manifest.json").exists())
        u = self.py(self.setup_py, "uninstall", "--project", wt, cwd=self.tmp)
        self.assertNotEqual(u.returncode, 0)
        u = self.py(self.proj / "tools/agents/setup.py", "uninstall", cwd=self.proj / "src")
        self.assertEqual(u.returncode, 0, u.stdout + u.stderr)
        self.assertFalse((self.proj / "docs/agents/.contract-manifest.json").exists())

    # 3. only undo a final newline while the last line setup left is still last.
    def test_install_records_its_last_line_and_uninstall_keeps_a_users_new_last_line(self):
        installed = self.gitignore_after_install(b"node_modules/")
        man = json.loads((self.proj / "docs/agents/.contract-manifest.json").read_text())
        self.assertEqual(man["created"]["gitignore_last_line"], ".claude/settings.local.json\n")
        (self.proj / ".gitignore").write_bytes(installed + b"dist/\n")
        self.uninstall()
        self.assertEqual((self.proj / ".gitignore").read_bytes(), b"node_modules/\ndist/\n")

    # 4. check --fix records the newline it adds, and a no-op changes no bytes at all.
    def test_check_fix_records_its_final_newline_and_a_no_op_changes_nothing(self):
        original = (b".work/\n.serena/\n__pycache__/\n.playwright-mcp/\n.env\n"
                    b".claude/settings.local.json\n.claude/*")
        (self.proj / ".gitignore").write_bytes(original)
        self.commit()
        self.install()
        mp = self.proj / "docs/agents/.contract-manifest.json"
        self.assertNotIn("gitignore_newline", json.loads(mp.read_text())["created"])
        fix = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", "--fix", cwd=self.proj)
        self.assertIn("managed block in .gitignore written", fix.stdout)
        man = json.loads(mp.read_text())
        self.assertTrue(man["created"]["gitignore_newline"])
        self.assertEqual(man["created"]["gitignore_last_line"], "# <<< baton\n")
        gi = self.proj / ".gitignore"
        fixed_gi, fixed_man = gi.read_bytes(), mp.read_bytes()
        self.py(self.proj / "tools/agents/setup.py", "check", "--quick", "--fix", cwd=self.proj)
        self.assertEqual(gi.read_bytes(), fixed_gi)
        self.assertEqual(mp.read_bytes(), fixed_man)
        self.uninstall()
        self.assertEqual(gi.read_bytes(), original)

    # 5. README and DESIGN match what uninstall does to the settings file and what writes the skills map.
    def test_readme_matches_design_on_the_settings_file(self):
        readme = " ".join((MASTER / "README.md").read_text().split())
        design = " ".join((MASTER / "DESIGN.md").read_text().split())
        for want in ("PATH entry it added", "a tracked file stays",
                     "an untracked one goes only if nothing else is left in it"):
            with self.subTest(want=want):
                self.assertIn(want, readme)
        self.assertIn("untracked one goes only when that leaves it empty", design)

    def test_design_names_the_writers_of_the_skills_map(self):
        design = (MASTER / "DESIGN.md").read_text()
        self.assertIn("only `--fix` and install write `.work/skills.json`", design)
        self.assertNotIn("only `--fix`, install and sync write `.work/skills.json`", design)

    def test_design_says_ci_refuses_a_differing_workflow(self):
        design = " ".join((MASTER / "DESIGN.md").read_text().split())
        self.assertIn("`ci --write` refuses a differing existing workflow", design)
        self.assertIn("no file content goes in the tracked manifest", design)

    # 6. settings.local.json: UTF-8 indented JSON; git, not a record, says whether it is the user's.
    def test_settings_is_indented_utf8_and_keeps_the_users_other_keys(self):
        (self.proj / ".claude").mkdir()
        f = self.proj / ".claude/settings.local.json"
        original = '{"env": {"FOO": "caf\u00e9"}}\n'.encode()
        f.write_bytes(original)
        git("add", "-f", ".claude/settings.local.json", cwd=self.proj)
        git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null",
            "commit", "-q", "-m", "settings", cwd=self.proj)
        self.install()
        self.assertIn("café".encode(), f.read_bytes())
        self.assertNotIn(b"\\u00e9", f.read_bytes())
        u = self.uninstall()
        self.assertEqual(f.read_bytes().decode(), '{\n  "env": {\n    "FOO": "café"\n  }\n}\n')
        self.assertIn("env.PATH", u.stdout)

    def test_a_tracked_empty_settings_file_is_kept_but_an_untracked_one_goes(self):
        (self.proj / ".claude").mkdir()
        f = self.proj / ".claude/settings.local.json"
        f.write_bytes(b"{}\n")
        git("add", "-f", ".claude/settings.local.json", cwd=self.proj)
        git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null",
            "commit", "-q", "-m", "settings", cwd=self.proj)
        self.install()
        u = self.uninstall()
        self.assertTrue(f.exists())
        self.assertEqual(json.loads(f.read_bytes()), {})
        self.assertIn(".claude/settings.local.json: was there before Baton; kept", u.stdout)

    def test_design_says_the_settings_file_is_rewritten_as_indented_json(self):
        design = (MASTER / "DESIGN.md").read_text()
        self.assertIn("indented JSON", design)

    # 7. git config: read and unset --local only; report only what succeeded.
    def test_a_global_hooks_path_is_left_alone_and_not_reported_as_removed(self):
        self.commit()
        home = self.tmp / "home"
        home.mkdir()
        env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"))
        subprocess.run(["git", "config", "--global", "core.hooksPath", setup.HOOKS], env=env, check=True,
                       capture_output=True)
        subprocess.run([sys.executable, str(self.setup_py), "install", "--project", str(self.proj),
                        "--verify", "true"], cwd=self.proj, env=env, capture_output=True, text=True)
        self.assertTrue((self.proj / "docs/agents/.contract-manifest.json").exists())
        u = subprocess.run([sys.executable, str(self.proj / "tools/agents/setup.py"), "uninstall"],
                           cwd=self.proj, env=env, capture_output=True, text=True)
        self.assertEqual(u.returncode, 0, u.stdout + u.stderr)
        removed = u.stdout.split("Removed (")[1].split("Kept (")[0]
        self.assertNotIn("core.hooksPath", removed)
        self.assertIn("set outside this repo", u.stdout)
        self.assertEqual(subprocess.run(["git", "config", "--global", "--get", "core.hooksPath"], env=env,
                                        capture_output=True, text=True).stdout.strip(), setup.HOOKS)

    # 8. pre-7.8 leftovers and preexisting files.
    def old_master(self):
        old = self.tmp / "old-baton"
        old.mkdir()
        archive = subprocess.run(["git", "archive", "09dbe2e", "template", "skills", "harnesses", "loops.json"],
                                 cwd=MASTER, capture_output=True)
        if archive.returncode != 0:
            self.skipTest("the 7.7 release commit isn't in this checkout")
        subprocess.run(["tar", "-x", "-C", str(old)], input=archive.stdout, check=True)
        return old / "template/tools/agents/setup.py"

    def test_a_pre_7_8_install_without_a_gitignore_ends_without_one(self):
        old = self.old_master()
        self.commit()
        r = self.py(old, "install", "--project", self.proj, "--verify", "true", cwd=self.proj)
        self.assertTrue((self.proj / "docs/agents/.contract-manifest.json").exists(), r.stdout + r.stderr)
        u = self.py(self.setup_py, "uninstall", cwd=self.proj)   # 7.7's setup.py has no uninstall command
        self.assertFalse((self.proj / ".gitignore").exists())
        self.assertIn(".gitignore (install created it", u.stdout)

    def test_a_manifest_without_a_created_record_leaves_no_empty_gitignore(self):
        self.commit()                                   # no .gitignore before install
        self.install()
        mp = self.proj / "docs/agents/.contract-manifest.json"
        man = json.loads(mp.read_text())
        del man["created"]                             # what a pre-7.8 install left behind
        mp.write_text(json.dumps(man, indent=2) + "\n")
        self.uninstall()
        self.assertFalse((self.proj / ".gitignore").exists())

    def test_sync_records_an_already_identical_new_file_as_preexisting(self):
        self.install()
        new = self.master / "template/docs/agents/templates/new.md"
        new.write_text("# new\n")
        dst = self.proj / "docs/agents/templates/new.md"
        dst.write_bytes(new.read_bytes())          # already there, identical, before sync
        s = self.py(self.proj / "tools/agents/setup.py", "sync", "--master", self.master, cwd=self.proj)
        self.assertEqual(s.returncode, 0, s.stderr)
        man = json.loads((self.proj / "docs/agents/.contract-manifest.json").read_text())
        self.assertIn("docs/agents/templates/new.md", man["created"]["preexisting"])
        u = self.uninstall()
        self.assertTrue(dst.exists())
        self.assertIn("docs/agents/templates/new.md: was there before Baton; kept", u.stdout)

    # 9. no hand-kept state and one fixed GitHub sentence.
    def test_fix_names_the_nested_rule_not_a_personal_file_it_would_expose(self):
        (self.proj / ".gitignore").write_text(".claude/*\n")
        self.commit()
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude/.gitignore").write_text("settings.json\n")
        skill = self.proj / ".claude/skills/bt-work"
        skill.mkdir(parents=True)
        (skill / ".DS_Store").write_text("x\n")
        self.install()
        out = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", "--fix", cwd=self.proj).stdout
        self.assertIn("the nested .claude/.gitignore:1 `settings.json` still ignores .claude/settings.json", out)
        self.assertNotIn("it would expose", out)

    def test_plain_check_never_rewrites_the_skills_map(self):
        self.install()
        out = self.proj / ".work/skills.json"
        self.assertTrue(out.exists(), "install writes it")
        out.unlink()
        plain = self.py(self.proj / "tools/agents/setup.py", "check", cwd=self.proj)
        self.assertIn("skills resolved by path", plain.stdout)
        self.assertFalse(out.exists(), "plain check is read-only")
        self.py(self.proj / "tools/agents/setup.py", "check", "--quick", cwd=self.proj)
        self.assertFalse(out.exists())
        self.py(self.proj / "tools/agents/setup.py", "check", "--quick", "--fix", cwd=self.proj)
        self.assertTrue(out.exists())

    def test_setup_has_no_module_level_record_or_file_list(self):
        src = (TPL / "tools/agents/setup.py").read_text()
        for gone in ("_REC", "note_file", "flush_record", "label_names"):
            self.assertNotIn(gone, src)
        self.install()
        u = self.uninstall()
        line = next(l for l in u.stdout.splitlines() if "Left on GitHub" in l)
        self.assertIn("docs/agents/labels.json", line)
        self.assertIn("the issues", line)
        self.assertIn("the Small fixes spec and its branch", line)
        self.assertNotIn("#", line)

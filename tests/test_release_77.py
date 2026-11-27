"""7.7: gitignored Baton files, setup in a worktree, a valid verify workflow, project rules for every role, holding a ready ticket."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import argparse
import contextlib
import datetime as dt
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
from test_contract import LABELS, MASTER, SIG_CC, SIG_OC, SLICE, TPL, setup, ticket  # noqa: E402
from fake_github import FakeGitHub, FakeGitHubRunner  # noqa: E402


try:
    import yaml
except ImportError:
    yaml = None


def git(*args, cwd, check=True):
    return subprocess.run(["git", *args], cwd=cwd, check=check, capture_output=True, text=True)


class InstalledProject(unittest.TestCase):
    """A throwaway project and a copy of the master's template to install from."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.ws = self.tmp / "workspace"
        self.proj = self.ws / "demo"
        self.proj.mkdir(parents=True)
        git("init", "-q", "-b", "main", cwd=self.proj)
        git("remote", "add", "origin", "https://github.com/o/demo.git", cwd=self.proj)
        self.master = self.tmp / "baton"
        shutil.copytree(TPL, self.master / "template")
        self.setup_py = self.master / "template/tools/agents/setup.py"

    def py(self, *args, cwd):
        return subprocess.run([sys.executable, *map(str, args)], cwd=cwd, capture_output=True, text=True)

    def install(self, proj=None):
        proj = proj or self.proj
        return self.py(self.setup_py, "install", "--project", proj, "--verify", "true", cwd=proj)

    def ignored(self, rel, cwd=None):
        return git("check-ignore", "-q", rel, cwd=cwd or self.proj, check=False).returncode == 0

    def commit_all(self, cwd=None):
        cwd = cwd or self.proj
        git("add", "-A", cwd=cwd)
        git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "gc.auto=0", "-c", "core.hooksPath=/dev/null",
            "commit", "-q", "--allow-empty", "-m", "x", cwd=cwd)


class GitignoredFiles52(InstalledProject):
    def test_a_claude_star_rule_fails_naming_the_line_then_fix_tracks_baton_only(self):
        (self.proj / ".gitignore").write_text("node_modules/\n.claude/*\n")
        out = self.install().stdout
        fails = [l for l in out.splitlines() if "FAIL" in l and "gitignored by" in l]
        self.assertTrue(fails, out)
        self.assertTrue(all(".gitignore:2" in l and "`.claude/*`" in l for l in fails), fails)
        self.assertLess(len(fails), 4, "grouped by rule, not one line per file")
        self.assertTrue(self.ignored(".claude/skills/bt-work/SKILL.md"))

        fixed = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", "--fix", cwd=self.proj)
        self.assertNotIn("gitignored by", fixed.stdout)
        self.assertIn("exceptions added to .gitignore", fixed.stdout)
        text = (self.proj / ".gitignore").read_text()
        self.assertTrue(text.startswith("node_modules/\n.claude/*\n"), "the project's own rules stay")
        for rel in (".claude/settings.json", ".claude/skills/bt-work/SKILL.md", ".claude/skills/LICENSE-mattpocock-skills"):
            self.assertFalse(self.ignored(rel), rel)
        for rel in (".claude/skills/mine/SKILL.md", ".claude/settings.local.json"):
            self.assertTrue(self.ignored(rel), f"{rel} is personal and stays ignored")
        again = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", "--fix", cwd=self.proj)
        self.assertEqual((self.proj / ".gitignore").read_text(), text, "nothing appended when nothing is needed")
        self.assertNotIn("gitignored by", again.stdout)

    def test_agents_star_is_handled_too_and_a_clean_project_gets_no_block(self):
        (self.proj / ".gitignore").write_text(".agents/*\n")
        self.install()
        self.py(self.proj / "tools/agents/setup.py", "check", "--quick", "--fix", cwd=self.proj)
        self.assertFalse(self.ignored(".agents/skills/bt-work/SKILL.md"))
        self.assertTrue(self.ignored(".agents/skills/mine/SKILL.md"))
        clean = self.tmp / "clean"
        clean.mkdir()
        git("init", "-q", "-b", "main", cwd=clean)
        git("remote", "add", "origin", "https://github.com/o/clean.git", cwd=clean)
        self.install(clean)
        self.assertNotIn("Baton's files stay tracked", (clean / ".gitignore").read_text())

    def test_a_dir_rule_cant_be_excepted_so_it_keeps_failing(self):
        (self.proj / ".gitignore").write_text(".claude\n")
        self.install()
        out = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", "--fix", cwd=self.proj).stdout
        self.assertIn("gitignored by .gitignore:1 `.claude`", out)

    def test_tracked_files_are_fine_whatever_the_rules_say(self):
        self.install()
        self.commit_all()
        (self.proj / ".gitignore").write_text(".claude/*\n")
        out = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", cwd=self.proj).stdout
        self.assertNotIn("gitignored by", out)

    def test_pycache_is_among_the_ignore_lines_baton_writes(self):
        self.install()
        self.assertIn("__pycache__/", (self.proj / ".gitignore").read_text().splitlines())


class FixHelpers:

    def fix(self):
        return self.py(self.proj / "tools/agents/setup.py", "check", "--quick", "--fix", cwd=self.proj).stdout

    def gitignore(self):
        p = self.proj / ".gitignore"
        return p.read_text() if p.exists() else ""

    def personal(self):
        for rel in (".claude/commands/deploy.md", ".agents/rules/x.md"):
            (self.proj / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.proj / rel).write_text("mine\n")

    def unfixable(self, out, where):
        self.assertIn("gitignored by", out)
        self.assertIn(where, out)
        self.assertNotIn("Baton's files stay tracked", self.gitignore(), "nothing is written when it can't work")

class FixSafety52(FixHelpers, InstalledProject):
    """--fix only ever makes Baton's files tracked; it never hides another path, and never repeats itself."""

    def test_a_fixable_rule_gets_one_block_however_often_fix_runs(self):
        (self.proj / ".gitignore").write_text(".claude/*\n")
        self.install()
        self.personal()
        self.fix()
        once = self.gitignore()
        self.assertEqual(once.count("Baton's files stay tracked"), 1)
        self.fix()
        self.assertEqual(self.gitignore(), once)
        self.assertTrue(self.ignored(".claude/commands/deploy.md"), "already ignored by the project's own rule")
        self.assertFalse(self.ignored(".claude/skills/bt-work/SKILL.md"))

    def test_a_double_star_skills_rule_cant_be_fixed_without_hiding_other_files(self):
        (self.proj / ".gitignore").write_text("**/skills\n")
        self.install()
        self.personal()
        before = (self.ignored(".claude/commands/deploy.md"), self.ignored(".agents/rules/x.md"))
        out = self.fix()
        self.unfixable(out, "the project's .gitignore")
        once = self.gitignore()
        self.assertTrue(once.startswith("**/skills\n"))
        self.fix()
        self.assertEqual(self.gitignore(), once)
        self.assertEqual((self.ignored(".claude/commands/deploy.md"), self.ignored(".agents/rules/x.md")), before)
        self.assertEqual(before, (False, False))

    def test_dir_rules_repeat_nothing_and_name_where_the_rule_is(self):
        for rule in (".claude/", ".claude"):
            with self.subTest(rule=rule):
                shutil.rmtree(self.proj)
                self.proj.mkdir()
                git("init", "-q", "-b", "main", cwd=self.proj)
                git("remote", "add", "origin", "https://github.com/o/demo.git", cwd=self.proj)
                (self.proj / ".gitignore").write_text(rule + "\n")
                self.install()
                self.unfixable(self.fix(), f".gitignore:1 `{rule}`")
                self.fix()
                self.assertNotIn("Baton's files stay tracked", self.gitignore())

    def test_a_nested_gitignore_is_named(self):
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude/.gitignore").write_text("skills/\n")
        self.install()
        out = self.fix()
        self.unfixable(out, "the nested .claude/.gitignore")

    def test_core_excludes_file_is_named_and_not_copied_into_the_project(self):
        glob = self.tmp / "global-ignore"
        glob.write_text(".claude/\n")
        git("config", "core.excludesFile", str(glob), cwd=self.proj)
        self.install()
        out = self.fix()
        self.unfixable(out, "core.excludesFile")
        self.fix()
        self.assertEqual(self.gitignore().count("Baton's files stay tracked"), 0)

    def test_a_global_claude_star_rule_isnt_copied_into_the_project_either(self):
        glob = self.tmp / "global-ignore"
        glob.write_text(".claude/*\n")
        git("config", "core.excludesFile", str(glob), cwd=self.proj)
        self.install()
        self.personal()
        self.unfixable(self.fix(), "core.excludesFile")
        self.assertFalse(self.ignored(".agents/rules/x.md"))

    def test_an_earlier_block_that_doesnt_work_is_reported_not_repeated(self):
        (self.proj / ".gitignore").write_text(".claude/*\n" + setup.keep_tracked_block([".claude"]) + ".claude/skills/bt-work\n")
        self.install()
        before = self.gitignore()
        out = self.fix()
        self.assertIn("the exceptions Baton added earlier don't un-ignore them", out)
        self.assertEqual(self.gitignore(), before)


class FixRound2(FixHelpers, InstalledProject):
    def test_a_symlinked_skills_folder_is_checked_through_its_target(self):
        (self.proj / ".gitignore").write_text(".claude/*\n")
        (self.proj / ".claude/skills").mkdir(parents=True)
        (self.proj / ".agents").mkdir()
        (self.proj / ".agents/skills").symlink_to("../.claude/skills")
        self.install()
        check = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", cwd=self.proj).stdout
        self.assertIn("gitignored by .gitignore:1 `.claude/*`", check)
        self.assertNotIn("git check-ignore failed", check)
        out = self.fix()
        self.assertNotIn("gitignored by", out)
        self.assertNotIn("git check-ignore failed", out)
        self.assertNotIn("through the symlink", out, "a link whose target is inside the repo is fine")
        self.assertFalse(self.ignored(".claude/skills/bt-work/SKILL.md"))

    def test_a_git_error_is_a_failure_never_not_ignored(self):
        root = self.tmp / "r"
        (root / "docs/agents").mkdir(parents=True)
        (root / "docs/agents/project.json").write_text("{}")
        bad = subprocess.CompletedProcess([], 128, "", "fatal: pathspec is beyond a symbolic link")
        with mock.patch.object(setup.subprocess, "run", return_value=bad):
            with self.assertRaises(setup.GitError):
                setup.ignored_files(root, ["docs/agents/project.json"])
            rep = setup.Report()
            setup.check_tracked(root, rep, {"files": {}}, fix=True)
        self.assertEqual([l for l, _ in rep.lines], ["FAIL"])
        self.assertIn("beyond a symbolic link", rep.lines[0][1])

    def test_the_block_unignores_only_what_baton_installs(self):
        (self.proj / ".gitignore").write_text(".claude/*\n")
        (self.proj / ".claude/agents").mkdir(parents=True)
        (self.proj / ".claude/agents/personal.md").write_text("mine\n")
        self.install()
        self.fix()
        self.assertNotIn("!.claude/agents/", self.gitignore())
        for rel in (".claude/agents/personal.md", ".claude/agents/other.md", ".claude/skills/mine/SKILL.md"):
            self.assertTrue(self.ignored(rel), rel)
        self.assertFalse(self.ignored(".claude/skills/bt-work/SKILL.md"))

    def test_a_block_that_would_free_a_personal_file_is_refused(self):
        (self.proj / ".gitignore").write_text(".claude/*\n")
        (self.proj / ".claude/skills/bt-mine").mkdir(parents=True)
        (self.proj / ".claude/skills/bt-mine/SKILL.md").write_text("mine\n")
        self.install()
        before = self.gitignore()
        out = self.fix()
        self.assertEqual(self.gitignore(), before)
        self.assertIn("would also change which other files", out)
        self.assertTrue(self.ignored(".claude/skills/bt-mine/SKILL.md"))

    def test_crlf_gitignore_keeps_its_line_endings_on_success_and_refusal(self):
        raw = b"node_modules/\r\n.claude/*\r\n"
        (self.proj / ".gitignore").write_bytes(raw)
        self.install()
        mid = (self.proj / ".gitignore").read_bytes()
        self.fix()
        text = (self.proj / ".gitignore").read_bytes()
        self.assertTrue(text.startswith(mid))
        self.assertGreater(text.count(b"\r\n"), mid.count(b"\r\n"))
        added = text[len(mid):]
        self.assertEqual(added.count(b"\n"), added.count(b"\r\n"), "no bare LF was written")
        shutil.rmtree(self.proj)
        self.proj.mkdir()
        git("init", "-q", "-b", "main", cwd=self.proj)
        git("remote", "add", "origin", "https://github.com/o/demo.git", cwd=self.proj)
        (self.proj / ".gitignore").write_bytes(b"node_modules/\r\n.claude/\r\n")
        self.install()
        mid = (self.proj / ".gitignore").read_bytes()
        self.fix()
        self.assertEqual((self.proj / ".gitignore").read_bytes(), mid)

    def test_an_error_during_the_trial_leaves_gitignore_as_it_was(self):
        (self.proj / ".gitignore").write_bytes(b".claude/*\r\n")
        self.install()
        before = (self.proj / ".gitignore").read_bytes()
        real, calls = setup.ignored_files, []

        def flaky(root, rels, by_rules=False):
            calls.append(1)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return real(root, rels, by_rules)
        with mock.patch.object(setup, "ignored_files", flaky):
            with self.assertRaises(KeyboardInterrupt):
                setup.try_keep_tracked(self.proj, [".claude/settings.json"], [".claude"])
        self.assertEqual((self.proj / ".gitignore").read_bytes(), before)
        self.assertNotIn(setup.KEEP_MARKER, (self.proj / ".gitignore").read_text())

    def test_a_wider_rule_is_left_alone_not_half_fixed(self):
        (self.proj / ".gitignore").write_text(".claude/*\ntools/\n")
        self.install()
        before = self.gitignore()
        out = self.fix()
        self.assertEqual(self.gitignore(), before)
        self.assertIn("--fix only handles .claude/ and .agents/", out)

    def test_the_reverse_symlink_layout_is_fixed_too(self):
        (self.proj / ".gitignore").write_text(".claude/*\n")
        (self.proj / ".agents/skills").mkdir(parents=True)
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude/skills").symlink_to("../.agents/skills")
        self.install()
        out = self.fix()
        self.assertNotIn("git check-ignore failed", out)
        self.assertNotIn("gitignored by", out)
        self.assertNotIn("through the symlink", out, "a link whose target is inside the repo is fine")
        self.assertIn("exceptions added to .gitignore", out + self.fix() + self.gitignore())
        self.assertFalse(self.ignored(".claude/settings.json"))
        self.assertFalse(self.ignored(".claude/skills"), "the link itself is a path git commits")
        git("add", "-A", cwd=self.proj)
        staged = git("ls-files", "-s", ".claude/skills", ".claude/settings.json", cwd=self.proj).stdout
        self.assertIn("120000", staged)
        self.assertIn(".claude/settings.json", staged)

    OLD_BLOCK = (setup.KEEP_MARKER + "\n.claude/*\n!.claude/settings.json\n{agents}!.claude/skills/\n.claude/skills/*\n"
                 "!.claude/skills/bt-*/\n!.claude/skills/LICENSE-mattpocock-skills\n")

    def test_a_broken_file_symlink_out_of_the_repo_is_a_failure_too(self):
        self.install()
        (self.proj / ".claude/settings.json").unlink()
        (self.proj / ".claude/settings.json").symlink_to("/nonexistent/baton-x")
        out = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", cwd=self.proj).stdout
        self.assertIn("through the symlink .claude/settings.json", out)

    def test_an_in_repo_link_is_checked_as_a_path_of_its_own(self):
        (self.proj / ".gitignore").write_text(".claude/skills\n")
        (self.proj / ".agents/skills").mkdir(parents=True)
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude/skills").symlink_to("../.agents/skills")
        self.install()
        out = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", cwd=self.proj).stdout
        self.assertIn("gitignored by .gitignore:1 `.claude/skills`", out)
        self.assertIn("(.claude/skills)", out)

    def test_a_file_symlink_out_of_the_repo_is_a_failure_naming_the_link(self):
        away = self.tmp / "dot"
        away.mkdir()
        (away / "settings.json").write_text("{}\n")
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude/settings.json").symlink_to(away / "settings.json")
        out = self.install().stdout
        self.assertIn("through the symlink .claude/settings.json", out)
        self.assertIn("outside the repo", out)

    def test_plain_check_gives_the_real_cause_for_a_rule_fix_cant_touch(self):
        self.install()
        (self.proj / ".git/info/exclude").write_text(".claude/*\n")
        out = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", cwd=self.proj).stdout
        self.assertIn("--fix only edits the project's .gitignore; the rule is in .git/info/exclude", out)
        self.assertNotIn("run setup.py check --fix", out)

    def test_an_earlier_block_beats_the_will_handle_promise(self):
        (self.proj / ".gitignore").write_text(".claude/*\n")
        self.install()
        self.fix()
        with open(self.proj / ".gitignore", "a") as f:
            f.write(".claude/\n")
        (self.proj / ".git/info/exclude").write_text("tools/\n")
        out = self.fix()
        self.assertIn("the exceptions Baton added earlier don't un-ignore them", out)
        self.assertNotIn("--fix will handle this .gitignore rule", out)

    def test_a_symlink_out_of_the_repo_is_a_failure_not_a_silent_skip(self):
        away = self.tmp / "dotfiles"
        away.mkdir()
        (self.proj / ".claude").symlink_to(away)
        self.install()
        out = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", cwd=self.proj).stdout
        self.assertIn("through the symlink .claude", out)
        self.assertIn("outside the repo", out)

    def test_each_hit_gets_its_own_cause_when_causes_are_mixed(self):
        glob = self.tmp / "g"
        glob.write_text("tools/\n")
        git("config", "core.excludesFile", str(glob), cwd=self.proj)
        (self.proj / ".gitignore").write_text(".claude/*\n")
        self.install()
        out = self.fix()
        self.assertIn("--fix will handle this .gitignore rule once the other rule(s) listed here are dealt with", out)
        self.assertIn("core.excludesFile", out)
        self.assertNotIn("would also change which other files", out)
        self.assertNotIn("Baton's files stay tracked", self.gitignore())

    def test_each_cause_gets_its_own_message(self):
        (self.proj / ".gitignore").write_text("tools/\n")
        self.install()
        out = self.fix()
        self.assertIn("--fix only handles .claude/ and .agents/", out)
        self.assertNotIn("without ignoring other files", out)
        glob = self.tmp / "g"
        glob.write_text(".claude/\n")
        shutil.rmtree(self.proj)
        self.proj.mkdir()
        git("init", "-q", "-b", "main", cwd=self.proj)
        git("remote", "add", "origin", "https://github.com/o/demo.git", cwd=self.proj)
        git("config", "core.excludesFile", str(glob), cwd=self.proj)
        self.install()
        out = self.fix()
        self.assertIn("--fix only edits the project's .gitignore; the rule is in core.excludesFile", out)


class FirstPushToMain(unittest.TestCase):
    """The first push to main is allowed only when origin lists no branches at all."""
    HOOK = TPL / "tools/agents/hooks/pre-push"
    ZERO = "0" * 40

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.origin, self.repo = self.tmp / "origin.git", self.tmp / "repo"
        git("init", "-q", "--bare", str(self.origin), cwd=self.tmp)
        git("init", "-q", "-b", "main", str(self.repo), cwd=self.tmp)
        git("remote", "add", "origin", str(self.origin), cwd=self.repo)
        git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty",
            "-m", "x", cwd=self.repo)
        self.sha = git("rev-parse", "HEAD", cwd=self.repo).stdout.strip()

    def push(self, remote="origin", url=None):
        return subprocess.run([sys.executable, str(self.HOOK), remote, url or str(self.origin)], cwd=self.repo, capture_output=True,
                              text=True, input=f"refs/heads/main {self.sha} refs/heads/main {self.ZERO}\n")

    def test_an_empty_origin_allows_creating_main(self):
        self.assertEqual(self.push().returncode, 0)

    def test_an_origin_with_any_branch_refuses_it_even_when_it_has_no_main(self):
        git("push", "-q", "origin", f"{self.sha}:refs/heads/master", cwd=self.repo)
        r = self.push()
        self.assertEqual(r.returncode, 1)
        self.assertIn("already has branches, so this isn't a brand-new repo", r.stderr)

    def test_the_push_url_is_asked_not_the_fetch_url(self):
        other = self.tmp / "other.git"
        git("init", "-q", "--bare", str(other), cwd=self.tmp)
        git("push", "-q", str(other), f"{self.sha}:refs/heads/master", cwd=self.repo)
        r = subprocess.run([sys.executable, str(self.HOOK), "origin", str(other)], cwd=self.repo, capture_output=True,
                           text=True, input=f"refs/heads/main {self.sha} refs/heads/main {self.ZERO}\n")
        self.assertEqual(r.returncode, 1, "origin's fetch URL is empty, but the push URL has a branch")
        self.assertIn("already has branches", r.stderr)

    def test_an_unreachable_origin_refuses_rather_than_guessing(self):
        r = self.push(url=str(self.tmp / "nowhere.git"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("can't tell whether this is a brand-new repo", r.stderr)


class BlockAndLinkEdges(FixHelpers, InstalledProject):
    """The project's own lines next to Baton's block are never Baton's; update in place; odd links."""
    OLD = FixRound2.OLD_BLOCK

    def test_a_project_line_that_looks_like_batons_is_never_called_out_of_date_or_deleted(self):
        (self.proj / ".gitignore").write_text(".claude/*\n" + setup.keep_tracked_block([".claude"]) + ".claude/settings.json\n")
        self.install()
        before = self.gitignore()
        check = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", cwd=self.proj).stdout
        self.assertNotIn("out of date", check)
        self.assertIn("the exceptions Baton added earlier don't un-ignore them", check)
        self.fix()
        self.assertEqual(self.gitignore(), before)

    def test_a_project_line_after_the_block_is_kept_and_never_blamed(self):
        (self.proj / ".claude/agents").mkdir(parents=True)
        (self.proj / ".claude/agents/personal.md").write_text("mine\n")
        (self.proj / ".gitignore").write_text(".claude/*\n" + setup.keep_tracked_block([".claude"]) + "!.claude/agents/\n")
        self.install()
        before = self.gitignore()
        check = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", cwd=self.proj).stdout
        self.assertNotIn("edited", check)
        self.fix()
        self.assertEqual(self.gitignore(), before, "the project's own line is never touched")
        self.assertFalse(self.ignored(".claude/agents/personal.md"), "the project's own line still frees it")

    def test_a_block_is_the_marker_plus_the_current_exact_lines_or_it_is_absent(self):
        cur = setup.keep_tracked_block([".claude", ".agents"])
        self.assertEqual(setup.block_state("a\n" + cur + "b\n", setup.KEEP_MARKER, setup.BLOCK_RE)[0], "ok")
        for extra in ("!.claude/agents/\n", ".claude/settings.json\n", ".claude/agents/\n", "!.agents/skills/mine/\n"):
            state, (a, b) = setup.block_state(cur + extra, setup.KEEP_MARKER, setup.BLOCK_RE)
            self.assertEqual((state, (cur + extra)[a:b]), ("ok", cur), extra)
        self.assertEqual(setup.block_state("a\n", setup.KEEP_MARKER, setup.BLOCK_RE)[0], "absent")
        for edited in (self.OLD.format(agents=""), setup.KEEP_MARKER + "\n.claude/*\n",
                       setup.keep_tracked_block([".claude"]).replace("bt-*/", "bt-x/")):
            self.assertEqual(setup.block_state(edited, setup.KEEP_MARKER, setup.BLOCK_RE)[0], "edited", edited)

    def test_an_edited_block_fails_and_fix_leaves_it_alone(self):
        (self.proj / ".gitignore").write_text(".claude/*\n" + self.OLD.format(agents=""))
        self.install()
        before = self.gitignore()
        check = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", cwd=self.proj).stdout
        self.assertIn("Baton's block in .gitignore was edited; restore it or remove it", check)
        self.fix()
        self.assertEqual(self.gitignore(), before)

    def test_real_loops_and_dangling_links_fail_on_every_python(self):
        root = self.tmp / "loop"
        (root / ".claude").mkdir(parents=True)
        git("init", "-q", cwd=root)
        (root / ".claude/settings.json").symlink_to("settings.json")      # a real loop
        (root / ".claude/skills").symlink_to("gone")                     # a real dangling link
        self.assertTrue(setup.points_outside(root, root / ".claude/settings.json"))
        self.assertTrue(setup.points_outside(root, root / ".claude/skills"))
        self.assertIn("can't be resolved", setup.describe_link(root / ".claude/settings.json"))
        rep = setup.Report()
        setup.check_tracked(root, rep, {"files": {".claude/skills/bt-x/SKILL.md": "x"}}, fix=False)
        msgs = " ".join(m for l, m in rep.lines if l == "FAIL")
        self.assertIn("through the symlink .claude/settings.json", msgs)

    def recorded(self, *roles):
        pj = self.proj / "docs/agents/project.json"
        cfg = json.loads(pj.read_text())
        cfg["roles"] = {}
        for name in roles:
            (self.proj / f".claude/agents/{name}.md").parent.mkdir(parents=True, exist_ok=True)
            (self.proj / f".claude/agents/{name}.md").write_text(f"# {name}\n")
            cfg["roles"][name] = {"harness": "Claude Code", "model": "m", "effort": "high", "agent_file": f".claude/agents/{name}.md"}
        pj.write_text(json.dumps(cfg))

    def test_recorded_agent_files_are_required_and_fix_frees_only_those(self):
        (self.proj / ".gitignore").write_text(".claude/*\n")
        self.install()
        self.recorded("implementer")
        (self.proj / ".claude/agents/personal.md").write_text("mine\n")
        check = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", cwd=self.proj).stdout
        self.assertIn(".claude/agents/implementer.md", check)
        out = self.fix()
        self.assertIn("agent files .claude/agents/implementer.md now tracked", out)
        self.assertFalse(self.ignored(".claude/agents/implementer.md"))
        self.assertTrue(self.ignored(".claude/agents/personal.md"), "personal agents stay ignored")
        text = self.gitignore()
        self.assertEqual(text.count(setup.AGENT_MARKER), 1)
        self.assertEqual(text.count(setup.KEEP_MARKER), 1)
        git("add", "-A", cwd=self.proj)
        staged = git("ls-files", ".claude/agents", cwd=self.proj).stdout.split()
        self.assertEqual(staged, [".claude/agents/implementer.md"])
        self.fix()
        self.assertEqual(self.gitignore(), text, "a second --fix is a no-op")

    def test_the_agent_block_is_regenerated_when_project_json_records_another_file(self):
        (self.proj / ".gitignore").write_text(".claude/*\n")
        self.install()
        self.recorded("implementer")
        self.fix()
        self.recorded("implementer", "reviewer")
        out = self.fix()
        self.assertIn("exceptions updated in .gitignore", out)
        text = self.gitignore()
        self.assertEqual(text.count(setup.AGENT_MARKER), 1)
        for role in ("implementer", "reviewer"):
            self.assertFalse(self.ignored(f".claude/agents/{role}.md"))
        self.assertIn("!.claude/agents/reviewer.md", text)

    def test_an_edited_agent_block_fails_and_is_left_alone(self):
        (self.proj / ".gitignore").write_text(".claude/*\n")
        self.install()
        self.recorded("implementer")
        self.fix()
        edited = self.gitignore().replace("!.claude/agents\n", "", 1)       # the files stay ignored, the block is edited
        (self.proj / ".gitignore").write_text(edited)
        self.recorded("implementer", "reviewer")
        check = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", "--fix", cwd=self.proj).stdout
        self.assertIn("Baton's agent block in .gitignore was edited", check)
        self.assertEqual(self.gitignore(), edited)

    def test_credentials_in_a_push_url_are_not_printed(self):
        hook = TPL / "tools/agents/hooks/pre-push"
        repo = self.tmp / "r"
        git("init", "-q", "-b", "main", str(repo), cwd=self.tmp)
        r = subprocess.run([sys.executable, str(hook), "origin", "https://user:secret-token@127.0.0.1:9/x.git"], cwd=repo,
                           capture_output=True, text=True, input=f"refs/heads/main {'1' * 40} refs/heads/main {'0' * 40}\n")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("secret-token", r.stderr + r.stdout)
        self.assertNotIn("user:", r.stderr)
        self.assertIn("https://127.0.0.1:9/x.git", r.stderr)


class Progress(unittest.TestCase):
    """`setup.py progress`: 0 finished, 3 unfinished (names the step), 2 can't tell."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.origin, self.work = self.tmp / "o.git", self.tmp / "w"
        git("init", "-q", "--bare", "-b", "main", str(self.origin), cwd=self.tmp)
        git("clone", "-q", str(self.origin), str(self.work), cwd=self.tmp)
        self.labels, self.prs = ("ok", ""), []
        self.cfg = {"roles": {n: {"harness": "H", "model": "m", "effort": "high"} for n in setup.ROLE_NAMES},
                    "harness_commands": {"H": "x"}, "small_fixes_spec": 9, "ci_setup_steps": []}
        self.md = ("# Project\n\n## Model proof\n\n- orchestrator: m [verified: smoke]\n\n"
                   "## Smoke test results\n\n- H verified 2026-11-26: passed all\n")
        self.version = "7.7"
        self.files = {}

    def push(self, with_manifest=True, md=True, branch="main"):
        quiet = ("-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null")
        files = dict(self.files)
        if with_manifest:
            files["docs/agents/.contract-manifest.json"] = json.dumps({"contract_version": self.version})
            files["docs/agents/project.json"] = json.dumps(self.cfg)
            if md:
                files["docs/agents/project.md"] = self.md
        files.setdefault("README.md", "x\n")
        for rel, text in files.items():
            (self.work / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.work / rel).write_text(text)
        git("add", "-A", cwd=self.work)
        git(*quiet, "commit", "-q", "--allow-empty", "-m", "x", cwd=self.work)
        git("push", "-q", "-f", "origin", f"HEAD:refs/heads/{branch}", cwd=self.work)

    def run_progress(self):
        out = io.StringIO()
        with mock.patch.object(setup, "labels_state", lambda root: self.labels), \
                mock.patch.object(setup, "open_setup_prs", lambda root: self.prs), \
                contextlib.redirect_stdout(out):
            rc = setup.cmd_progress(argparse.Namespace(project=str(self.work)))
        return rc, out.getvalue()

    def test_an_empty_origin_is_unfinished_at_the_install_and_first_push(self):
        rc, out = self.run_progress()
        self.assertEqual(rc, 3)
        self.assertIn("unfinished: resume at step 3", out)
        self.assertIn("origin has no branches yet", out)

    def test_main_without_the_manifest_is_unfinished_at_step_3(self):
        self.push(with_manifest=False)
        rc, out = self.run_progress()
        self.assertEqual(rc, 3)
        self.assertIn("resume at step 3", out)
        self.assertIn("no docs/agents/.contract-manifest.json", out)

    def test_a_manifest_without_step_5_records_is_unfinished_at_step_5(self):
        self.cfg["roles"] = {}
        self.push()
        rc, out = self.run_progress()
        self.assertEqual(rc, 3)
        self.assertIn("resume at step 5", out)
        self.cfg["roles"] = {n: {"harness": "H", "model": "m", "effort": "high"} for n in setup.ROLE_NAMES}
        self.md = "# Project\n\n## Model proof\n\n## Smoke test results\n"
        self.push()
        rc, out = self.run_progress()
        self.assertEqual((rc, "step 5" in out, "Model proof" in out), (3, True, True), out)

    def test_a_brand_new_setup_stopped_after_its_first_push_resumes_at_small_fixes(self):
        self.cfg["small_fixes_spec"] = None
        self.push()
        rc, out = self.run_progress()
        self.assertEqual(rc, 3)
        self.assertIn("resume at step 6 (small-fixes)", out)
        self.assertNotIn("open setup PR", out)

    def test_an_open_setup_pr_is_judged_on_its_own_head(self):
        self.cfg["small_fixes_spec"] = None
        self.push()                                       # main: first push, no small-fixes yet
        self.prs = [(12, "setup/small-fixes")]
        self.cfg["small_fixes_spec"] = None
        self.push(branch="setup/small-fixes")
        rc, out = self.run_progress()
        self.assertEqual(rc, 3)
        self.assertIn("resume at step 6 (small-fixes)", out)
        self.assertIn("open setup PR #12 (setup/small-fixes): carry it on, work on branch setup/small-fixes, don't open another", out)
        self.cfg["small_fixes_spec"] = 9
        self.push(branch="setup/small-fixes")
        rc, out = self.run_progress()
        self.assertEqual(rc, 3)
        self.assertIn("setup PR #12 (setup/small-fixes) is open and holds everything: get it merged, then setup is finished", out)
        self.assertNotIn("resume at", out)

    def test_an_open_sync_pr_on_a_pre_7_7_project_does_not_make_it_unfinished(self):
        self.version = "7.6"
        self.cfg = {"roles": {}}
        self.push(md=False)
        self.prs = [(7, "setup/sync-7.7")]
        self.version = "7.7"
        self.push(md=False, branch="setup/sync-7.7")
        rc, out = self.run_progress()
        self.assertEqual(rc, 0, out)

    def test_missing_smoke_labels_and_ci_are_each_the_next_step(self):
        self.md = "# Project\n\n## Model proof\n\n- orchestrator: m\n\n## Smoke test results\n"
        self.push()
        self.assertIn("step 6 (smoke test)", self.run_progress()[1])
        self.md = "# Project\n\n## Model proof\n\n- o: m\n\n## Smoke test results\n\n- H verified 2026-11-26: passed all\n"
        self.push()
        self.labels = ("missing", "differs")
        self.assertIn("step 6 (labels)", self.run_progress()[1])
        self.labels = ("ok", "")
        self.cfg["ci"] = True
        self.push()
        rc, out = self.run_progress()
        self.assertEqual((rc, "step 6 (CI)" in out), (3, True), out)
        self.files[".github/workflows/verify.yml"] = "name: verify\n"
        self.push()
        self.assertEqual(self.run_progress()[0], 0)
        self.cfg["ci"], self.cfg["ci_setup_steps"] = None, ["- uses: x"]
        del self.files[".github/workflows/verify.yml"]
        (self.work / ".github/workflows/verify.yml").unlink()
        self.push()
        self.assertIn("step 6 (CI)", self.run_progress()[1], "a legacy ci_setup_steps still counts as chosen")
        self.cfg["ci_setup_steps"], self.cfg["ci"] = [], False
        self.push()
        self.assertEqual(self.run_progress()[0], 0, "CI declined: nothing to check")

    def test_an_enabled_extra_needs_its_roles_harness_smoke_verified(self):
        self.cfg["harness_commands"] = {}
        self.cfg["roles"]["implementer"]["harness"] = "Other"
        self.cfg["extras"] = {"Serena": ["implementer"]}
        self.push()
        rc, out = self.run_progress()
        self.assertEqual((rc, "no passing smoke result recorded for Other" in out), (3, True), out)
        self.md += "- Other verified 2026-11-26: passed all\n"
        self.push()
        self.assertEqual(self.run_progress()[0], 0)

    def test_a_7_6_shaped_project_through_the_real_cli_with_batons_own_copy_is_finished(self):
        self.version = "7.6"
        self.cfg = {"roles": {}}
        self.push(md=False)
        r = subprocess.run([sys.executable, str(TPL / "tools/agents/setup.py"), "progress", "--project", "."],
                           cwd=self.work, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("finished:"), r.stdout)
        self.assertFalse((self.work / "tools/agents/setup.py").exists(), "the project has no setup.py of its own")

    def test_a_finished_setup_exits_0(self):
        self.push()
        rc, out = self.run_progress()
        self.assertEqual((rc, out.split(":")[0]), (0, "finished"))

    def test_a_project_finished_under_7_6_comes_out_finished(self):
        self.version = "7.6"
        self.cfg = {"roles": {}, "small_fixes_spec": None}
        self.push(md=False)
        rc, out = self.run_progress()
        self.assertEqual(rc, 0, out)
        self.assertIn("set up under contract 7.6", out)

    def test_a_failing_fetch_or_unreadable_origin_is_cant_tell_never_unfinished(self):
        self.push()
        git("remote", "set-url", "origin", str(self.tmp / "nowhere.git"), cwd=self.work)
        rc, out = self.run_progress()
        self.assertEqual(rc, 2)
        self.assertTrue(out.startswith("can't tell:"), out)

    def test_a_fetch_that_fails_after_a_good_listing_is_cant_tell(self):
        self.push()
        real = setup.run

        def run(args, cwd=None):
            return (1, "fatal: unable to access") if args[:3] == ["git", "fetch", "origin"] else real(args, cwd=cwd)
        with mock.patch.object(setup, "run", run):
            rc, out = self.run_progress()
        self.assertEqual(rc, 2)
        self.assertIn("git fetch origin failed", out)

    def test_labels_that_cant_be_read_are_cant_tell(self):
        self.push()
        self.labels = ("unknown", "gh: not logged in")
        rc, out = self.run_progress()
        self.assertEqual((rc, out.startswith("can't tell: checking labels")), (2, True), out)

    def test_credentials_in_git_s_own_error_text_are_scrubbed(self):
        real = setup.run

        def run(args, cwd=None):
            if args[:3] == ["git", "ls-remote", "--heads"]:
                return 128, "fatal: unable to access 'https://user:secret-token@host.example/x.git/': refused"
            return real(args, cwd=cwd)
        with mock.patch.object(setup, "run", run):
            rc, out = self.run_progress()
        self.assertEqual(rc, 2)
        self.assertNotIn("secret-token", out)
        self.assertIn("https://host.example/x.git/", out)

    def test_a_url_with_credentials_is_scrubbed_from_the_message(self):
        git("remote", "set-url", "origin", "https://user:secret-token@127.0.0.1:9/x.git", cwd=self.work)
        rc, out = self.run_progress()
        self.assertEqual(rc, 2)
        self.assertNotIn("secret-token", out)

    def test_the_skill_follows_the_exit_codes(self):
        flat = " ".join((MASTER / "skills/bt-setup/SKILL.md").read_text().split())
        rule = ("If `docs/agents/.contract-manifest.json` already exists, first run `python3 <path-to-baton>/template/tools/agents/setup.py "
                "progress --project .` (Baton's copy: the project's may be older) and follow its exit code: 0 (finished) is an "
                "update, as follows; 3 (unfinished) names the first step whose result is missing, judged on an open `setup/*` PR's "
                "head if there is one (carry that PR on, on its branch, rather than opening another; if it says the PR only needs "
                "merging, tell the owner and stop): re-run step 1's survey (read-only), re-ask only the step 2 answers not already "
                "recorded, never re-run `install` while the manifest exists locally, then continue from that step; 2 (can't tell) "
                "means stop and report its message, and never treat it as unfinished.")
        self.assertIn(rule, flat)
        self.assertLess(flat.index(rule), flat.index("setup.py sync --master <path-to-baton>"))
        self.assertNotIn("set-head origin -a", flat)
        self.assertNotIn("run `python3 tools/agents/setup.py progress`", flat, "an older project has no progress command")
        self.assertIn("`ci --write` records `ci` as true in project.json; if the owner declines, set it to false.", flat)
        self.assertIn("Files under `.claude/agents/` stay tracked when the project ignores `.claude/`: `check --fix` adds their exceptions.", flat)


class Worktree53(InstalledProject):
    def setUp(self):
        super().setUp()
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init", cwd=self.proj)
        self.wt = self.ws / "setup-baton"
        git("worktree", "add", "-q", str(self.wt), "-b", "setup/baton", cwd=self.proj)

    def test_install_into_a_linked_worktree_makes_no_stray_worktree_folder(self):
        r = self.install(self.wt)
        self.assertTrue((self.wt / "docs/agents/.contract-manifest.json").exists(), r.stdout + r.stderr)
        self.assertTrue((self.ws / ".worktrees/demo").is_dir())
        self.assertFalse((self.ws / ".worktrees/setup-baton").exists())
        self.assertFalse((self.tmp / ".worktrees").exists())

    def test_check_from_the_worktree_inspects_the_worktree(self):
        self.install(self.wt)
        out = self.py(self.wt / "tools/agents/setup.py", "check", "--quick", cwd=self.wt).stdout
        self.assertNotIn("no contract manifest", out)
        self.assertIn("[agents] Contract", out)

    def test_project_flag_picks_the_folder_for_check_smoke_and_ci(self):
        self.install(self.wt)
        script = self.wt / "tools/agents/setup.py"
        elsewhere = self.tmp
        r = self.py(script, "check", "--quick", "--project", self.wt, cwd=elsewhere)
        self.assertIn("[agents] Contract", r.stdout, r.stdout + r.stderr)
        r = self.py(script, "smoke", "--harness", "nope", "--project", self.wt, cwd=elsewhere)
        self.assertIn("no headless command for nope", r.stdout + r.stderr)
        r = self.py(script, "ci", "--write", "--project", self.wt, cwd=elsewhere)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.wt / ".github/workflows/verify.yml").exists())
        self.assertFalse((self.proj / ".github/workflows/verify.yml").exists())
        r = self.py(script, "check", "--quick", "--project", self.tmp, cwd=elsewhere)
        self.assertIn("isn't the top level of a git repo", r.stdout + r.stderr)

    def test_check_in_a_ticket_worktree_is_as_clean_as_in_the_main_checkout(self):
        self.install(self.proj)
        self.commit_all()
        wt = self.ws / ".worktrees/demo/ticket-1-x"
        wt.parent.mkdir(parents=True, exist_ok=True)
        git("worktree", "add", "-q", str(wt), "-b", "ticket/1-x", cwd=self.proj)
        self.assertTrue((wt / "docs/agents/.contract-manifest.json").exists())
        out = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", cwd=wt).stdout
        self.assertNotIn(".work/ missing", out)
        self.assertNotIn("running in", out)
        self.assertFalse((wt / ".work").exists(), "the check looked at the main checkout, not the worktree")

    def test_an_explicit_project_gets_no_not_at_warning(self):
        self.install(self.wt)
        out = self.py(self.wt / "tools/agents/setup.py", "check", "--quick", "--project", self.wt, cwd=self.proj).stdout
        self.assertNotIn("running in", out)
        self.assertNotIn("not at", out)

    def test_without_a_manifest_here_the_main_checkout_is_still_used(self):
        self.install(self.proj)
        sub = self.ws / "plain-wt"
        git("worktree", "add", "-q", str(sub), "-b", "other", cwd=self.proj)
        out = self.py(self.proj / "tools/agents/setup.py", "check", "--quick", cwd=sub).stdout
        self.assertIn("[agents] Contract", out)
        self.assertNotIn("no contract manifest", out)

    def test_the_skill_names_exactly_the_commands_that_take_project(self):
        for cmd in ("install", "check", "smoke", "ci"):
            self.assertIn("--project", self.py(TPL / "tools/agents/setup.py", cmd, "--help", cwd=self.tmp).stdout, cmd)
        for cmd in ("extras", "survey", "sync"):
            self.assertNotIn("--project", self.py(TPL / "tools/agents/setup.py", cmd, "--help", cwd=self.tmp).stdout, cmd)

    def test_skill_says_where_to_run_setup_when_the_main_checkout_is_busy(self):
        flat = " ".join((MASTER / "skills/bt-setup/SKILL.md").read_text().split())
        self.assertIn("If the owner's main checkout is busy, set up in a worktree on `setup/baton`, made from "
                      "origin's default branch, and add `--project <dir>` to `install`, `check`, `smoke` and `ci`.", flat)


def structure(text):
    """(indent, stripped text) of each non-blank, non-comment line: a tiny YAML shape checker."""
    return [(len(l) - len(l.lstrip()), l.strip()) for l in text.splitlines() if l.strip() and not l.strip().startswith("#")]


class VerifyWorkflow54(InstalledProject):
    def write_ci(self, *args, verify="npm run lint && npm test"):
        self.install()
        r = self.py(self.proj / "tools/agents/setup.py", "ci", "--write", "--verify", verify, *args, cwd=self.proj)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return structure((self.proj / ".github/workflows/verify.yml").read_text())

    def run_block(self, rows):
        i = next(i for i, (ind, t) in enumerate(rows) if t == "run: |")
        return rows[i], rows[i + 1:]

    def test_verify_lines_sit_inside_the_run_block(self):
        rows = self.write_ci(verify="npm run lint &&\nnpm test")
        (run_indent, _), rest = self.run_block(rows)
        self.assertEqual(run_indent, 8)
        self.assertEqual([(ind, t) for ind, t in rest], [(10, "npm run lint &&"), (10, "npm test")])

    def test_a_setup_step_lands_at_the_step_depth_pre_indented_or_not(self):
        bare = "- uses: actions/setup-node@abc\n  with:\n    node-version: 20"
        pre = "\n".join("      " + l for l in bare.splitlines())
        for step in (bare, pre, "\n" + bare + "\n"):
            with self.subTest(step=step):
                rows = self.write_ci("--setup-step", step)
                at = next(i for i, (_, t) in enumerate(rows) if t == "- uses: actions/setup-node@abc")
                self.assertEqual(rows[at][0], 6)
                self.assertEqual(rows[at + 1:at + 3], [(8, "with:"), (10, "node-version: 20")])
                checkout = next(i for i, (_, t) in enumerate(rows) if t.startswith("- uses: actions/checkout"))
                self.assertEqual(rows[checkout][0], 6)
                shutil.rmtree(self.proj / ".github")
                (self.proj / "docs/agents/.contract-manifest.json").unlink()

    def test_odd_steps_are_normalised_or_refused(self):
        wide = "- uses: actions/setup-node@abc\n        with:\n          node-version: 20"   # bare first line, rest as in the workflow
        rows = self.write_ci("--setup-step", wide)
        at = next(i for i, (_, t) in enumerate(rows) if t == "- uses: actions/setup-node@abc")
        self.assertEqual(rows[at:at + 3], [(6, "- uses: actions/setup-node@abc"), (8, "with:"), (10, "node-version: 20")])
        tabbed = self.py(self.proj / "tools/agents/setup.py", "ci", "--write", "--setup-step", "- uses: x\n\twith: y", cwd=self.proj)
        self.assertEqual(tabbed.returncode, 1)
        self.assertIn("tabs", tabbed.stderr)
        for bad in ("uses: x", "- uses: x\n with: y"):
            with self.subTest(step=bad):
                r = self.py(self.proj / "tools/agents/setup.py", "ci", "--write", "--setup-step", bad, cwd=self.proj)
                self.assertEqual(r.returncode, 1, r.stdout)

    def test_a_workflow_that_isnt_structurally_valid_is_not_written(self):
        good = (TPL / ".github/workflows/verify.yml.example").read_text().replace("{{SETUP_STEPS}}", "      - uses: a/b@c").replace("{{VERIFY}}", "          make")
        self.assertEqual(setup.workflow_problems(good), [])
        for bad, want in ((good.replace("          make", "        make"), "body must be indented more than `run:`"),
                          (good.replace("      - uses: a/b@c", "       - uses: a/b@c"), "between the step marker"),
                          (good.replace("      - uses: a/b@c", "      uses: a/b@c"), "must start with `- `"),
                          (good.replace("    steps:", "    stepz:"), "no `steps:`")):
            with self.subTest(want=want):
                self.assertTrue(any(want in p for p in setup.workflow_problems(bad)), setup.workflow_problems(bad))

    @unittest.skipIf(yaml is None, "PyYAML isn't installed")
    def test_the_workflow_parses_with_a_real_yaml_parser(self):
        self.write_ci("--setup-step", "- uses: actions/setup-node@abc\n  with:\n    node-version: 20", verify="npm run lint &&\nnpm test")
        doc = yaml.safe_load((self.proj / ".github/workflows/verify.yml").read_text())
        steps = doc["jobs"]["verify"]["steps"]
        self.assertEqual(steps[1], {"uses": "actions/setup-node@abc", "with": {"node-version": 20}})
        self.assertEqual(steps[-1]["run"].split(), ["npm", "run", "lint", "&&", "npm", "test"])

    def test_chomped_and_indented_block_steps_keep_their_shape(self):
        for first in ("- run: |-", "- run: |+", "- run: >-", "- run: >+", "- run: |2"):
            with self.subTest(first=first):
                self.assertEqual(setup.normalise_step(first + "\n    echo hi"), first + "\n    echo hi")
                self.assertEqual(setup.normalise_step("      " + first + "\n          echo hi"), first + "\n    echo hi")

    def test_two_steps_in_one_option_are_refused(self):
        for text in ("- uses: a/b@c\n- uses: d/e@f", "      - uses: a/b@c\n      - run: x", "- name: a\n  run: x\n- name: b\n  run: y"):
            with self.subTest(text=text):
                with self.assertRaises(SystemExit) as e:
                    setup.normalise_step(text)
                self.assertIn("one step", str(e.exception))
        self.assertEqual(setup.normalise_step("- uses: a\n  with:\n    paths:\n      - x\n      - y"),
                         "- uses: a\n  with:\n    paths:\n      - x\n      - y")

    def test_ci_write_records_the_choice_and_the_template_leaves_it_unset(self):
        self.write_ci()
        self.assertIs(json.loads((self.proj / "docs/agents/project.json").read_text())["ci"], True)
        self.assertIsNone(json.loads((TPL / "docs/agents/project.json").read_text())["ci"])

    def test_help_says_which_step_text_it_takes(self):
        r = self.py(TPL / "tools/agents/setup.py", "ci", "--help", cwd=self.tmp)
        flat = " ".join(r.stdout.split())
        self.assertIn("starting with `- uses:` or `- name:`", flat)


class ProjectRules55(unittest.TestCase):
    def test_every_role_reads_the_project_specific_rules_at_session_start(self):
        text = " ".join((TPL / "skills/bt-work/SKILL.md").read_text().split())
        step1 = text.split("## Session start", 1)[1].split("2. **Orchestrator:**", 1)[0]
        self.assertIn("**Both roles:**", step1)
        self.assertIn("read `## Project-specific rules` and the lines for your role under Extras in "
                      "`docs/agents/project.md`, and follow them", step1)
        self.assertIn("## Project-specific rules", (TPL / "docs/agents/project.md").read_text())
        self.assertLessEqual(len((TPL / "skills/bt-work/SKILL.md").read_text().split()), 680)


class HoldReadyTicket56(unittest.TestCase):
    def setUp(self):
        self.g = FakeGitHub()
        self.runner = FakeGitHubRunner(self.g)
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.runner.run(["gh", "issue", "create", "--title", "T", "--body-file", "-"], input=SLICE)
        self.issue = self.g.next - 1
        self.g.raw_label(self.issue, "ready-for-agent")

    def ctx(self, sig):
        c = ticket.Ctx.__new__(ticket.Ctx)
        c.root, c.r, c.sig = self.tmp, self.runner, sig
        c.labels, c.project = LABELS, {"main_branch": "main", "mirror": False}
        return c

    def labels(self):
        return sorted(self.g.items[self.issue]["labels"])

    def set(self, sig, status="needs-triage", note="waits for the setup PR"):
        return ticket.cmd_set(self.ctx(sig), argparse.Namespace(number=self.issue, status=status, note=note, owner=None))

    def test_the_move_is_allowed_only_from_ready_for_agent(self):
        self.assertTrue(ticket.allowed("ready-for-agent", "needs-triage", LABELS))
        for src in ("in-progress", "needs-review", "needs-info", "ready-for-human", ""):
            with self.subTest(src=src):
                self.assertFalse(ticket.allowed(src, "needs-triage", LABELS))

    def test_the_orchestrator_holds_a_ready_ticket_with_a_reason(self):
        self.assertEqual(self.set(SIG_CC), 0)
        self.assertEqual(self.labels(), ["needs-triage"])
        comment = self.g.items[self.issue]["comments"][-1]["body"]
        self.assertIn("→ needs-triage: waits for the setup PR", comment)
        with self.assertRaises(ticket.ContractError) as e:
            self.set(SIG_CC, note="")
        self.assertIn("--note is required", str(e.exception))

    def test_only_the_orchestrator_may_hold(self):
        with self.assertRaises(ticket.ContractError) as e:
            self.set(SIG_OC)
        self.assertEqual(str(e.exception), "Only the orchestrator may hold a ticket (`set <n> needs-triage --note <why>`)")

    def test_set_cannot_release_a_held_ticket_around_the_promote_checks(self):
        item = self.held()
        with self.assertRaises(ticket.ContractError) as e:
            self.set(SIG_CC, status="ready-for-agent", note="back")
        self.assertIn("check %d --promote" % self.issue, str(e.exception))
        self.assertEqual(sorted(item["labels"]), ["needs-triage"])

    def test_same_second_notes_are_read_in_the_api_order(self):
        def note(kw):
            return {"body": f"{kw}\n\n— orchestrator", "createdAt": "2026-11-25T10:00:00Z"}
        self.assertTrue(ticket.is_held(["needs-triage"], [note("Ready"), note("Held")]))
        self.assertTrue(ticket.is_held(["needs-triage"], [note("Status"), note("Held")]))
        self.assertFalse(ticket.is_held(["needs-triage"], [note("Held"), note("Ready")]))
        self.assertFalse(ticket.is_held(["needs-triage"], [note("Held"), note("Status")]))

    def test_a_held_ticket_can_be_promoted_again(self):
        self.set(SIG_CC)
        ticket.cmd_check(self.ctx(SIG_CC), argparse.Namespace(number=self.issue, promote=True))
        self.assertEqual(self.labels(), ["ready-for-agent"])

    def test_an_implementer_cannot_hold_it(self):
        with self.assertRaises(ticket.ContractError) as e:
            self.set(SIG_OC)
        self.assertIn("Only the orchestrator may hold a ticket", str(e.exception))
        self.assertEqual(self.labels(), ["ready-for-agent"])

    def held(self):
        self.set(SIG_CC)
        return self.g.items[self.issue]

    def test_holding_posts_a_held_note_not_a_status_note(self):
        item = self.held()
        self.assertEqual(item["comments"][-1]["body"].splitlines()[0], "Held")
        self.assertTrue(ticket.is_held(item["labels"], item["comments"]))
        self.assertFalse(ticket.is_held(["needs-triage"], []), "a raw needs-triage issue isn't held")
        self.assertIn("Held", ticket.RESERVED)
        note = self.tmp / "note.md"
        note.write_text("why\n")
        with self.assertRaises(ticket.ContractError):
            ticket.cmd_note(self.ctx(SIG_CC), argparse.Namespace(number=self.issue, keyword="Held", file=str(note)))

    def test_a_later_status_or_ready_note_ends_the_hold(self):
        for kw in ("Ready", "Status"):
            with self.subTest(kw=kw):
                item = self.held()
                self.assertTrue(ticket.is_held(item["labels"], item["comments"]))
                self.ctx(SIG_CC).comment("issue", self.issue, kw, "back in the queue")
                self.assertIn("needs-triage", item["labels"])
                self.assertFalse(ticket.is_held(item["labels"], item["comments"]))
                self.g.tick()
                item["labels"].discard("needs-triage")
                item["labels"].add("ready-for-agent")

    def test_next_skips_a_held_ticket_but_triages_a_raw_one(self):
        self.runner.run(["gh", "issue", "create", "--title", "Raw", "--body-file", "-"], input="raw words")
        raw = self.g.next - 1
        self.g.raw_label(raw, "needs-triage")
        self.held()
        job = ticket.next_job(self.ctx(SIG_CC), "orchestrator")
        self.assertIn(f"Triage #{raw}", job)
        self.assertNotIn(f"#{self.issue}", job)
        self.g.items[raw]["labels"].discard("needs-triage")
        job = ticket.next_job(self.ctx(SIG_CC), "orchestrator")
        self.assertNotIn(f"#{self.issue}", job or "", "not triaged and not promoted either")

    def test_status_lists_it_as_held(self):
        self.held()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ticket.cmd_status(self.ctx(SIG_CC), argparse.Namespace())
        self.assertIn("held (1)", out.getvalue())
        self.assertNotIn("needs-triage (", out.getvalue())

    def test_promoting_clears_the_hold_after_the_full_checks(self):
        item = self.held()
        item["body"] = "just words"
        with contextlib.redirect_stdout(io.StringIO()):
            rc = ticket.cmd_check(self.ctx(SIG_CC), argparse.Namespace(number=self.issue, promote=True))
        self.assertEqual(rc, 1, "a held ticket is linted like any other")
        self.assertEqual(sorted(item["labels"]), ["needs-triage"])
        item["body"] = SLICE
        with contextlib.redirect_stdout(io.StringIO()):
            rc = ticket.cmd_check(self.ctx(SIG_CC), argparse.Namespace(number=self.issue, promote=True))
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(item["labels"]), ["ready-for-agent"])
        self.assertFalse(ticket.is_held(item["labels"], item["comments"]))

    def test_the_audit_accepts_the_hold(self):
        self.held()
        view = self.g.issue_view(self.issue)
        found = ticket.audit_issue(view, LABELS, dt.datetime.now(dt.timezone.utc), self.g.items[self.issue]["events"], "orchestrator")
        self.assertEqual(found, [])
        self.assertEqual(ticket.label_problems(view["labels"], LABELS), [])

    def test_block_by_a_pr_is_refused_with_the_way_out(self):
        pr = self.g.open_pr("A PR", "Closes #99", "ticket/9-x", "main")
        with self.assertRaises(ticket.ContractError) as e:
            ticket.cmd_block(self.ctx(SIG_CC), argparse.Namespace(number=self.issue, by=pr))
        self.assertEqual(str(e.exception), f"#{pr} is a PR, and a PR can't block an issue on GitHub; name an issue, or hold "
                         f"the ticket with `ticket.py set {self.issue} needs-triage --note <why>`")
        self.assertEqual(self.g.items[self.issue]["comments"], [])

    def test_block_by_an_issue_makes_no_extra_call(self):
        self.runner.run(["gh", "issue", "create", "--title", "Blocker", "--body-file", "-"], input=SLICE)
        blocker = self.g.next - 1
        calls, real = [], self.runner.run

        def spy(args, **kw):
            calls.append(args[:3])
            return real(args, **kw)
        self.runner.run = spy
        ticket.cmd_block(self.ctx(SIG_CC), argparse.Namespace(number=self.issue, by=blocker))
        self.assertNotIn(["gh", "pr", "view"], calls)
        self.assertFalse([c for c in calls if c[:2] == ["gh", "api"]], calls)

    def test_block_by_an_issue_still_works(self):
        self.runner.run(["gh", "issue", "create", "--title", "Blocker", "--body-file", "-"], input=SLICE)
        blocker = self.g.next - 1
        self.assertEqual(ticket.cmd_block(self.ctx(SIG_CC), argparse.Namespace(number=self.issue, by=blocker)), 0)
        self.assertIn(blocker, self.g.items[self.issue]["blocked_by"])

    def test_the_contract_table_and_setup_skill_say_so(self):
        contract = (TPL / "docs/agents/contract.md").read_text()
        self.assertIn("| `ready-for-agent` | `in-progress` (`claim`), `needs-info`, `ready-for-human`, `needs-triage` "
                      "(orchestrator `set`, to hold it; the note gives the reason) |", contract)
        flat = " ".join((MASTER / "skills/bt-setup/SKILL.md").read_text().split())
        self.assertIn("promote none until the setup PR merges", flat)


class FirstSetupSkill77(unittest.TestCase):
    """A less capable model has to be told where to start, who it is, what the first check may say, and what smoke proves."""

    def setUp(self):
        self.flat = " ".join((MASTER / "skills/bt-setup/SKILL.md").read_text().split())

    def test_a_missing_manifest_means_start_at_step_1(self):
        self.assertIn("No manifest means a first setup: start at step 1.", self.flat)
        self.assertLess(self.flat.index("No manifest means"), self.flat.index("## 1. Survey the machine"))

    def test_the_orchestrator_rule_comes_before_step_3_with_its_how(self):
        rule = ("Setup runs as the orchestrator role. Sign as orchestrator, but don't act as one: "
                "set `AGENT_SIGNATURE=orchestrator`, or run `ticket.py --as orchestrator <command>`.")
        self.assertEqual(self.flat.count("Setup runs as the orchestrator role."), 1)
        self.assertIn(rule, self.flat)
        self.assertLess(self.flat.index(rule), self.flat.index("## Baton home"))

    def test_the_install_check_says_which_step_clears_each_finding(self):
        for want in ("labels and `small_fixes_spec` (step 6)", "the harness hook and guard unverified (steps 4 and 5)",
                     "\"guard not active in this session\", expected here (step 6's smoke test proves the guard; with no headless role, "
                     "step 7's report asks the owner to confirm it; don't restart)",
                     "\"git push --dry-run works: skipped\" (cleared by step 6's first commit)",
                     "Fix anything else first, except a failing GitHub item (write permission, issues enabled, labels can be created, push)"):
            self.assertIn(want, self.flat)
        step3 = self.flat.split("## 3. Install", 1)[1].split("## 4.", 1)[0]
        self.assertIn("Its FAILs and WARNs that later steps clear", step3)
        self.assertIn("those are the owner's to fix, so stop, name it and point to the README's \"Before you start\" list", step3)

    def test_a_new_repo_is_defined_once_and_its_two_commits_are_spelled_out(self):
        step6 = self.flat.split("## 6. Smoke-test", 1)[1].split("## 7.", 1)[0]
        defn = ("Brand new means `git ls-remote --heads origin` prints nothing; any other repo, even one with just a README "
                "or a `master`, isn't.")
        self.assertEqual(self.flat.count("Brand new means"), 1)
        self.assertIn(defn, step6)
        self.assertLess(step6.index(defn), step6.index("In a brand-new repo, first commit"))
        self.assertLess(step6.index("if any push is refused for a missing `workflow` scope"), step6.index("In a brand-new repo, first commit"),
                        "the first push carries the workflow file, so the scope instruction comes before it")
        self.assertIn("in a brand-new repo the first commit on `main` holds the install and the records from step 5 and step 6's smoke runs; the "
                      "`setup/small-fixes` PR then holds `small_fixes_spec`, extras config and the CI workflow", step6)
        self.assertIn("Any other repo gets a `setup/baton` branch", step6)
        self.assertIn("then commit the workflow in the setup PR (below)", step6)

    def test_python3_must_run_in_gits_shell_and_is_installed_before_home_py_runs(self):
        rule = ("Baton's hooks, guard and permission rules call `python3`, so `python3 --version` must work in the shell git uses "
                "(Git Bash on Windows; from PowerShell check with `& \"$env:ProgramFiles\\Git\\bin\\bash.exe\" -c 'python3 --version'`, since a bare `bash` may be WSL's). If it fails, ask the owner, then install Python 3 with the platform's package manager "
                "(for example `apt install python3`, `brew install python`, `apk add python3` or `dnf install python3`). "
                "On Windows the Microsoft Store build provides `python3`: `winget search Python --source msstore`, then `winget install "
                "--id <ID from the search> --source msstore --accept-source-agreements --accept-package-agreements` for the "
                "newest Python 3. If `python3` still doesn't run, stop and tell the owner.")
        self.assertIn(rule, self.flat)
        self.assertLess(self.flat.index(rule), self.flat.index("/home.py` (Claude Code fills"))
        self.assertNotIn("py -3", self.flat)
        self.assertNotIn("in place of `python3`", self.flat)

    def test_step_1_stops_when_a_github_prerequisite_is_missing(self):
        step1 = self.flat.split("## 1. Survey the machine", 1)[1].split("## 2.", 1)[0]
        self.assertIn("If either fails, stop and tell the owner exactly which is missing, pointing to the README's "
                      "\"Before you start\" list; don't create repos, log in or change GitHub or git settings for them.", step1)
        self.assertNotIn("install's check", step1, "install's check only runs in step 3")

    def test_readme_lists_what_the_owner_sets_up_and_nothing_unconfirmed(self):
        readme = " ".join((MASTER / "README.md").read_text().split())
        install = readme.split("## Install", 1)[1].split("**Route A", 1)[0]
        for want in ("**Before you start (yours to set up).**", "`git` installed, with `user.name` and `user.email` set.",
                     "Issues turned on, cloned locally, with `origin` pointing at it.",
                     "when git pushes over HTTPS with gh's token (`gh auth setup-git`) it needs the `workflow` scope, because install ships a workflow file. A default `gh auth login` token has the scopes `gist`, `read:org` and `repo`, so add it: `gh auth refresh -s workflow`",
                     "Pushes over SSH don't need it; with another credential helper, that token needs the same workflow permission.",
                     "`setup.py check` verifies the `gh` login, the `origin` remote, write permission, Issues, label creation and `git push --dry-run`; it doesn't check `user.name`, `user.email` or the `workflow` scope.",
                     "`git push` to `origin` works from this machine.",
                     "Creating the repo, signing in and choosing GitHub settings are your job;",
                     "Python 3 (standard library only), runnable as `python3`. Setup installs it if it's missing, after asking."):
            self.assertIn(want, install)
        self.assertNotIn("For CI it must also", install)
        self.assertIn("**Route A: as a skill** (needs Node, for `npx`).", readme)

    def test_any_refused_push_for_the_workflow_scope_gets_the_command_and_a_stop(self):
        step6 = self.flat.split("## 6. Smoke-test", 1)[1].split("## 7.", 1)[0]
        self.assertIn("Install ships a workflow file, so if any push is refused for a missing `workflow` scope, give the owner "
                      "`gh auth refresh -s workflow` (with another credential helper, the same permission on its token) "
                      "and stop; don't run it yourself.", step6)
        commit = step6.split("- Commit:", 1)[1]
        self.assertNotIn("workflow` scope", commit)

    def test_a_stop_is_a_wait_in_the_same_session(self):
        self.assertIn("Whenever you stop for the owner, wait in this session and carry on from that step once they say it's done.", self.flat)

    def test_the_report_asks_for_the_guard_confirmation_when_smoke_cant(self):
        step7 = self.flat.split("## 7. Report, then stop", 1)[1]
        self.assertIn("Under **Needs you**, with no headless role to smoke-test, ask the owner to confirm that the first "
                      "orchestrator session's `check --quick` shows the guard OK.", step7)
        report = " ".join((TPL / "docs/agents/templates/report.md").read_text().split())
        self.assertIn("with no headless role to smoke-test, confirm the first orchestrator session's `check --quick` shows the guard OK",
                      report)

    def test_the_signature_fact_names_each_roles_own_value(self):
        step4 = self.flat.split("## 4. Prove every harness in use", 1)[1].split("## 5.", 1)[0]
        self.assertIn("each with its own role's value (`orchestrator`, `implementer`, `reviewer`)", step4)
        self.assertNotIn("It is role-only: `AGENT_SIGNATURE=orchestrator`", step4)

    def test_step_7_says_to_tell_the_owner_about_newer_contracts(self):
        self.assertIn("Tell the owner in the report that a newer contract arrives as a `setup/sync-<version>` PR", self.flat)

    def test_smoke_proves_guard_allowlist_and_signature_for_a_headless_role_in_step_order(self):
        step4 = self.flat.split("## 4. Prove every harness in use", 1)[1].split("## 5.", 1)[0]
        step6 = self.flat.split("## 6. Smoke-test", 1)[1].split("## 7.", 1)[0]
        self.assertIn("For each headless role (step 6 smoke-tests it), still find how facts 6 to 8 are done, but mark them `[pending smoke]`", step4)
        self.assertIn("Prove by hand what smoke doesn't run: the rest of the allowlist, logs (fact 9), "
                      "a sub-agent's signature, and fact 10.", step4)
        self.assertIn("After each run, write its quoted OK lines into that role's Model proof in `docs/agents/project.md` "
                      "and mark facts 6 to 8 `[verified: smoke]`; if smoke FAILs they become `[unverified]`.", step6)
        self.assertIn("A FAIL line proves nothing.", step6)
        self.assertNotIn("FAILED", step6)
        self.assertNotIn("PASS lines", self.flat)
        self.assertNotIn("`log location`", step4, "smoke only shows setup.py captured output, not where the harness logs")
        # only what cmd_smoke and probe_results really check may be claimed
        src = (TPL / "tools/agents/setup.py").read_text()
        for line in ("guard on path", "git guard on path", "guarded write refused", "git write refused",
                     "allowlist allows ticket.py", "allowlist refuses outside commands", "signature set"):
            self.assertIn(f"`{line}`", step4)
            probe = line.replace(" ", "_")
            self.assertTrue(f'"{line}"' in src or f'"{probe}"' in src, line)

    def test_shell_capable_extras_are_denied_and_proved_by_hand(self):
        self.assertIn("and prove the denial by hand with a real run; quote it.", self.flat)
        self.assertNotIn("prove the denial in the smoke test", self.flat)
        self.assertNotIn("denial", (TPL / "tools/agents/setup.py").read_text().split("def smoke_extras")[1].split("def smoke_verified")[0])

    def test_as_goes_before_the_subcommand(self):
        r = subprocess.run([sys.executable, str(TPL / "tools/agents/ticket.py"), "--as", "orchestrator", "next", "-h"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ticket.py --as orchestrator <command>", self.flat)

    def test_the_guard_check_in_a_fresh_claude_code_session_is_a_warn_not_a_fail(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        git("init", "-q", cwd=root)
        rep = setup.Report()
        setup.check_guard(root, rep, "Claude Code", False)
        self.assertEqual({l for l, m in rep.lines if "guard" in m}, {"WARN"})
        rep = setup.Report()
        setup.check_guard(root, rep, "OpenCode", False)
        self.assertEqual({l for l, m in rep.lines if "guard" in m}, {"FAIL"})


if __name__ == "__main__":
    unittest.main()

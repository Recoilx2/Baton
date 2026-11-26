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


class FixSafety52(InstalledProject):
    """--fix only ever makes Baton's files tracked; it never hides another path, and never repeats itself."""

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
        self.assertIn("exceptions Baton added to .gitignore earlier don't un-ignore", out)
        self.assertEqual(self.gitignore(), before)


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

    def test_skill_says_where_to_run_setup_when_the_main_checkout_is_busy(self):
        flat = " ".join((MASTER / "skills/bt-setup/SKILL.md").read_text().split())
        self.assertIn("If the owner's main checkout is busy, set up in a worktree on `setup/baton` and add "
                      "`--project <dir>` to each `setup.py` command.", flat)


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

    def test_a_held_ticket_can_be_promoted_again(self):
        self.set(SIG_CC)
        ticket.cmd_check(self.ctx(SIG_CC), argparse.Namespace(number=self.issue, promote=True))
        self.assertEqual(self.labels(), ["ready-for-agent"])

    def test_an_implementer_cannot_hold_it(self):
        with self.assertRaises(ticket.ContractError) as e:
            self.set(SIG_OC)
        self.assertIn("only move its own in-progress ticket", str(e.exception))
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


if __name__ == "__main__":
    unittest.main()

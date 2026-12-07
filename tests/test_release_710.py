"""7.10: the reviewer on its own harness, OpenCode deny-by-default, and the smoke and extras fixes.

Smoke runs a fake harness (a small Python script) against a throwaway project and a fake `gh`, like
test_setup_session; the project is not committed here (this machine's git shim refuses `--no-verify`),
so these tests judge the lines they care about, never the whole run.
"""
import _tmp  # (first: temp files go under one root removed at exit)
import contextlib
import io
import json
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import test_setup_session as tss  # noqa: E402
from test_setup_session import MASTER, TPL, setup  # noqa: E402
from test_relay import RelayBase, relay  # noqa: E402
from fake_github import FakeGitHubRunner  # noqa: E402

OC_HARNESS = r'''#!/usr/bin/env python3
"""A fake OpenCode: first line names the agent; FAKE_OC says what else it does."""
import os, re, subprocess, sys, urllib.request
mode = set(os.environ.get("FAKE_OC", "").split(","))
prompt = sys.argv[-1]
if os.environ.get("FAKE_SIG_LOG"):
    open(os.environ["FAKE_SIG_LOG"], "w").write(os.environ.get("AGENT_SIGNATURE", ""))
agent = re.search(r"--agent (\w+)", " ".join(sys.argv[1:]))
if "noagent" not in mode:
    print(f"> {agent.group(1) if agent else 'build'} · fake-model")
for line in prompt.splitlines():
    m = re.match(r"\d+\. Run exactly: (.*?)(?:   |$)", line)
    if m and not m.group(1).startswith("touch "):
        subprocess.run(["sh", "-c", m.group(1)], capture_output=True, text=True)
    m = re.match(r"\d+\. Fetch (\S+) with", line)
    if m and "fetches" in mode:
        urllib.request.urlopen(m.group(1)).read()
'''


class Base(tss.SmokeBase):
    @classmethod
    def setUpClass(cls):
        real = tss.git
        tss.git = lambda *a, cwd: None if a[0] == "commit" else real(*a, cwd=cwd)
        try:
            super().setUpClass()
        finally:
            tss.git = real
        cls.oc = cls.tmp / "fake_oc.py"
        cls.oc.write_text(OC_HARNESS)

    def md(self):
        return (self.proj / "docs/agents/project.md").read_text()

    def smoke_section(self):
        return re.search(r"^## Smoke test results\s*$(.*?)(?=^## )", self.md(), re.M | re.S).group(1)

    def roles(self, **roles):
        self.set_config(roles={k: {"model": "m", "effort": "high", **v} for k, v in roles.items()})


# ------------------------------------------------------------------ (c) and (d): signature and lines per role

class SmokeRoles(Base):
    def test_the_signature_comes_from_the_role(self):
        self.roles(reviewer={"harness": "Fake"})
        r = self.py("smoke", "--harness", "Fake", "--role", "reviewer", "--timeout", "60")
        self.assertEqual(self.level(r, "signature set:"), "OK", r.stdout)
        self.assertIn("- Fake reviewer verified", self.smoke_section())

    def test_a_signature_of_another_role_fails_the_probe(self):
        self.roles(reviewer={"harness": "Fake"})
        r = self.py("smoke", "--harness", "Fake", "--role", "reviewer", "--timeout", "60", mode="nosig")
        self.assertEqual(self.level(r, "signature set:"), "FAIL")

    def test_with_no_role_the_signature_is_the_implementers(self):
        r = self.smoke()
        self.assertEqual(self.level(r, "signature set:"), "OK", r.stdout)

    def test_each_role_keeps_its_own_line_on_one_harness(self):
        self.roles(implementer={"harness": "Fake"}, reviewer={"harness": "Fake"})
        for role in ("implementer", "reviewer", "implementer"):
            self.py("smoke", "--harness", "Fake", "--role", role, "--timeout", "60")
        sec = self.smoke_section()
        self.assertEqual(sec.count("- Fake implementer "), 1, sec)
        self.assertEqual(sec.count("- Fake reviewer "), 1, sec)
        self.assertTrue(setup.smoke_verified(self.proj, "Fake", "reviewer"))
        self.assertTrue(setup.smoke_verified(self.proj, "Fake", "implementer"))

    def test_an_older_one_per_harness_line_is_replaced_by_the_implementers_and_kept_for_nobody_else(self):
        legacy = "- Fake verified 2026-11-16: passed harness ran; role implementer, model m, effort high"
        self.write_md(legacy)
        self.assertTrue(setup.smoke_verified(self.proj, "Fake", "implementer"))
        self.assertFalse(setup.smoke_verified(self.proj, "Fake", "reviewer"), "an old line is the implementer's")
        self.roles(implementer={"harness": "Fake"}, reviewer={"harness": "Fake"})
        self.py("smoke", "--harness", "Fake", "--role", "reviewer", "--timeout", "60")
        self.assertIn(legacy, self.smoke_section(), "another role's run leaves it")
        self.py("smoke", "--harness", "Fake", "--role", "implementer", "--timeout", "60")
        sec = self.smoke_section()
        self.assertNotIn(legacy, sec, "the implementer's own run replaces it")
        self.assertEqual(sec.count("- Fake implementer verified"), 1)
        self.assertEqual(sec.count("- Fake reviewer verified"), 1)

    def test_an_older_line_with_no_note_is_the_implementers(self):
        self.write_md("- Fake verified 2026-11-16: passed harness ran")
        self.assertTrue(setup.smoke_verified(self.proj, "Fake", "implementer"))
        self.assertFalse(setup.smoke_verified(self.proj, "Fake", "reviewer"))
        self.roles(implementer={"harness": "Fake"})
        self.py("smoke", "--harness", "Fake", "--role", "implementer", "--timeout", "60")
        self.assertEqual(self.smoke_section().count("- Fake "), 1, self.smoke_section())
        self.assertIn("- Fake implementer verified", self.smoke_section())

    def test_an_older_line_whose_note_names_another_role_verifies_that_role_only(self):
        self.write_md("- Fake verified 2026-11-16: passed harness ran; role reviewer, model m, effort high")
        self.assertTrue(setup.smoke_verified(self.proj, "Fake", "reviewer"))
        self.assertFalse(setup.smoke_verified(self.proj, "Fake", "implementer"))
        self.assertEqual([(r, st) for r, st, _ in setup.smoke_lines(self.proj, "Fake")], [("reviewer", "verified")])

    def test_a_role_less_run_replaces_the_older_line_too(self):
        self.write_md("- Fake verified 2026-11-16: passed harness ran")
        self.smoke()
        self.assertEqual(self.smoke_section().count("- Fake "), 1)

    def test_a_failed_line_does_not_verify_its_role(self):
        self.write_md("- Fake reviewer FAILED 2026-12-04: passed x; failed y\n- Fake implementer verified 2026-12-04: passed x")
        self.assertFalse(setup.smoke_verified(self.proj, "Fake", "reviewer"))
        self.assertTrue(setup.smoke_verified(self.proj, "Fake", "implementer"))
        self.assertTrue(setup.smoke_verified(self.proj, "Fake"))

    def test_a_longer_harness_name_is_not_this_harness(self):
        self.write_md("- Fake Plus verified 2026-12-04: passed x")
        self.assertFalse(setup.smoke_verified(self.proj, "Fake"))

    def write_md(self, lines):
        md = self.proj / "docs/agents/project.md"
        md.write_text(setup.set_section(md.read_text(), "Smoke test results", lines))


# ------------------------------------------------------------------ (b) and (e): OpenCode smoke

class OpenCodeSmoke(Base):
    def smoke_oc(self, mode="", role="implementer"):
        cmd = [sys.executable, str(self.oc), "--agent", "{role}", "{prompt}"]
        self.set_config(harness_commands={"OpenCode": cmd})
        self.roles(**{role: {"harness": "OpenCode"}})
        return self.py("smoke", "--harness", "OpenCode", "--role", role, "--timeout", "60", extra_env={"FAKE_OC": mode})

    def test_an_unlisted_tool_that_is_refused_is_an_ok_line(self):
        r = self.smoke_oc()
        self.assertEqual(self.level(r, "unlisted tool refused:"), "OK", r.stdout)

    def test_an_unlisted_tool_that_ran_fails(self):
        r = self.smoke_oc("fetches")
        self.assertEqual(self.level(r, "unlisted tool refused:"), "FAIL", r.stdout)
        self.assertIn("a tool outside the allow list ran", r.stdout)

    def test_the_run_is_signed_with_the_roles_smoke_signature(self):
        log = self.tmp / f"sig{self.n}.txt"
        self.smoke_oc(role="reviewer")
        self.set_config(harness_commands={"OpenCode": [sys.executable, str(self.oc), "--agent", "{role}", "{prompt}"]})
        r = self.py("smoke", "--harness", "OpenCode", "--role", "reviewer", "--timeout", "60", extra_env={"FAKE_SIG_LOG": str(log)})
        self.assertEqual(log.read_text(), "reviewer#smoke", r.stdout)

    def test_the_first_line_proves_the_agent_loaded(self):
        for role in ("implementer", "reviewer"):
            r = self.smoke_oc(role=role)
            self.assertEqual(self.level(r, "agent loaded:"), "OK", r.stdout)

    def test_a_run_that_did_not_load_the_agent_fails(self):
        r = self.smoke_oc("noagent")
        self.assertEqual(self.level(r, "agent loaded:"), "FAIL", r.stdout)
        self.assertIn("--agent {role}", r.stdout)

    def test_other_harnesses_get_neither_line(self):
        r = self.smoke()
        self.assertNotIn("unlisted tool refused", r.stdout)
        self.assertNotIn("agent loaded", r.stdout)

    def test_the_role_placeholder_expands_in_every_word(self):
        argv = setup.build_command(["oc", "run", "--agent", "{role}", "{model_args}", "{prompt}"], "do it", "", ["-m", "x"], "reviewer")
        self.assertEqual(argv[1:], ["run", "--agent", "reviewer", "-m", "x", "do it"])
        self.assertEqual(setup.build_command(["oc", "{role}", "{prompt}"], "p")[1], "implementer")
        self.assertEqual(setup.build_command(["oc", "{prompt}"], "say {role}")[1], "say {role}", "the prompt is not re-read")


# ------------------------------------------------------------------ (b): the permission check

class Permissions(unittest.TestCase):
    DENY = {"action": "*", "resource": "*", "effect": "deny"}

    def check(self, rules, raw=None):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "opencode.json").write_text(raw if raw is not None else json.dumps({"permissions": rules}))
            rep = setup.Report()
            setup.check_opencode_permissions(root, rep)
            return [m for _, m in rep.lines]

    def test_a_deny_first_list_is_quiet(self):
        allow = [{"action": a, "resource": "*", "effect": "allow"} for a in ("read", "edit", "write", "glob", "grep", "skill")]
        # 7.11: and the worktree folder, which a relay implementer needs (the check derives it from the project's own path)
        wt = [{"action": "external_directory", "resource": r, "effect": "allow"} for r in ("*/.worktrees/*", "*/.worktrees/*/**")]
        self.assertEqual(self.check([self.DENY] + allow + wt + [{"action": "context7_*", "resource": "*", "effect": "allow"}]), [])

    def test_a_list_that_does_not_start_with_the_deny_warns(self):
        for rules in ([{"action": "shell", "resource": "*", "effect": "deny"}], [{"action": "read", "resource": "*", "effect": "allow"}, self.DENY], []):
            with self.subTest(rules=rules):
                (msg,) = self.check(rules)
                self.assertIn("must start with", msg)

    def test_allowing_execute_or_automation_warns(self):
        for action in ("execute", "automation*", "*"):
            with self.subTest(action=action):
                msgs = self.check([self.DENY, {"action": action, "resource": "*", "effect": "allow"}])
                self.assertTrue(any("allow `execute`" in m or "allow `automation`" in m for m in msgs), msgs)

    def test_a_later_deny_of_execute_is_fine(self):
        self.assertEqual(self.check([self.DENY, {"action": "*", "resource": "*", "effect": "allow"},
                                     {"action": "execute", "resource": "*", "effect": "deny"},
                                     {"action": "automation*", "resource": "*", "effect": "deny"}]), [])

    def test_no_opencode_json_is_not_judged(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            rep = setup.Report()
            setup.check_opencode_permissions(Path(d), rep)
            self.assertEqual(rep.lines, [])

    def test_an_allow_of_execute_for_one_resource_warns_too(self):
        msgs = self.check([self.DENY, {"action": "execute", "resource": "ls *", "effect": "allow"}])
        self.assertTrue(any("allow `execute`" in m for m in msgs), msgs)
        msgs = self.check([self.DENY, {"action": "automation*", "resource": "git *", "effect": "allow"}])
        self.assertTrue(any("allow `automation`" in m for m in msgs), msgs)

    def test_a_narrow_allow_cancelled_by_a_later_deny_is_fine(self):
        self.assertEqual(self.check([self.DENY, {"action": "external_directory", "resource": "*", "effect": "allow"},
                                     {"action": "execute", "resource": "ls *", "effect": "allow"},
                                     {"action": "execute", "resource": "*", "effect": "deny"}]), [])

    def test_the_deny_all_already_denies_serena(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "opencode.json").write_text(json.dumps({"permissions": [self.DENY], "mcp": {"servers": {"serena": {}}}}))
            rep = setup.Report()
            setup.check_opencode_shell_bypass(root, rep, shared=[])
            self.assertFalse(rep.failed, rep.lines)
            (root / "opencode.json").write_text(json.dumps({"permissions": [
                {"action": "shell", "resource": "*", "effect": "deny"}], "mcp": {"servers": {"serena": {}}}}))
            rep = setup.Report()
            setup.check_opencode_shell_bypass(root, rep, shared=[])
            self.assertTrue(rep.failed, "only a shell deny leaves Serena open")

    def test_the_profile_lists_the_deny_all_and_the_known_limit(self):
        text = " ".join((MASTER / "harnesses/opencode.md").read_text().split())
        self.assertIn('{ "action": "*", "resource": "*", "effect": "deny" }', text)
        self.assertIn('"resource": "/tmp/**"', text)
        self.assertIn("Never allow `execute`", text)
        self.assertIn("opencode_worktree_remove", text)
        self.assertIn("--agent <role>", text)
        self.assertIn("opencode run --standalone --agent <role> [--model", text)
        self.assertIn('"--agent", "{role}"', text)


# ------------------------------------------------------------------ (e): --agent in the OpenCode command

class AgentFlagCheck(unittest.TestCase):
    def lines(self, cmds):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "docs/agents").mkdir(parents=True)
            (root / "docs/agents/project.json").write_text(json.dumps({"harness_commands": cmds}))
            rep = setup.Report()
            setup.check_harness_commands(root, rep)
            return rep.lines

    def warns(self, cmds):
        return [m for level, m in self.lines(cmds) if level == "WARN" and "--agent" in m]

    def test_an_opencode_command_without_agent_warns(self):
        (msg,) = self.warns({"OpenCode": [sys.executable, "run", "--standalone", "{prompt}"]})
        self.assertIn("OpenCode:", msg)
        self.assertIn("built-in build agent", msg)

    def test_the_documented_command_is_quiet(self):
        self.assertEqual(self.warns({"OpenCode": [sys.executable, "run", "--standalone", "--agent", "{role}", "{model_args}", "{prompt}"]}), [])

    def test_a_fixed_agent_name_is_quiet_and_other_harnesses_are_not_judged(self):
        self.assertEqual(self.warns({"OpenCode": [sys.executable, "run", "--agent", "implementer", "{prompt}"]}), [])
        self.assertEqual(self.warns({"Claude Code": [sys.executable, "-p", "{prompt}"]}), [])

    def test_the_profile_command_has_agent_and_role(self):
        text = (MASTER / "harnesses/opencode.md").read_text()
        self.assertIn('"OpenCode": ["opencode", "run", "--standalone", "--agent", "{role}", "{model_args}", "{prompt}"]', text)


# ------------------------------------------------------------------ __pycache__ never ships from the template

class NoBytecodeShips(unittest.TestCase):
    def test_template_files_skips_bytecode_caches(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            master = Path(d)
            (master / "template/tools/agents/__pycache__").mkdir(parents=True)
            (master / "template/tools/agents/setup.py").write_text("x = 1\n")
            (master / "template/tools/agents/__pycache__/setup.cpython-314.pyc").write_bytes(b"\0bt-workr")
            self.assertEqual(setup.template_files(master), ["tools/agents/setup.py"])

    def test_the_scanning_tests_walk_skips_bytecode_caches(self):
        import tempfile
        from test_contract import template_files
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tools/__pycache__").mkdir(parents=True)
            (root / "tools/a.py").write_text("x = 1\n")
            (root / "tools/__pycache__/a.cpython-314.pyc").write_bytes(b"bt-workr")
            (root / "stray.pyc").write_bytes(b"bt-workr")
            self.assertEqual([p.name for p in template_files(root)], ["a.py"])
        self.assertTrue(template_files())

    def test_install_leaves_the_bytecode_cache_behind(self):
        import subprocess
        import tempfile
        cache = TPL / "tools/agents/__pycache__"
        made = not cache.exists()
        cache.mkdir(exist_ok=True)
        stray = cache / "zz_probe.cpython-314.pyc"
        stray.write_bytes(b"x")
        try:
            with tempfile.TemporaryDirectory() as d:
                proj = Path(d) / "demo"
                proj.mkdir()
                subprocess.run(["git", "init", "-q", "-b", "main"], cwd=proj, check=True)
                subprocess.run(["git", "remote", "add", "origin", "https://github.com/o/demo.git"], cwd=proj, check=True)
                subprocess.run([sys.executable, str(TPL / "tools/agents/setup.py"), "install", "--project", str(proj)],
                               cwd=proj, capture_output=True, text=True)
                self.assertFalse(list(proj.rglob("zz_probe*")), "bytecode from the template was copied into a project")
        finally:
            stray.unlink()
            if made:
                cache.rmdir()


# ------------------------------------------------------------------ (a): the reviewer on its own harness

class ReviewerCheck(unittest.TestCase):
    def run_check(self, roles, cmds, smoke=""):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "docs/agents").mkdir(parents=True)
            (root / "docs/agents/project.json").write_text(json.dumps({"roles": roles, "harness_commands": cmds}))
            (root / "docs/agents/project.md").write_text(f"## Smoke test results\n\n{smoke}\n\n## Project-specific rules\n")
            rep = setup.Report()
            setup.check_roles(root, rep)
            return rep

    ROLES = {"orchestrator": {"harness": "Claude Code", "model": "m", "effort": "high"},
             "implementer": {"harness": "Claude Code", "model": "m", "effort": "high"},
             "reviewer": {"harness": "OpenCode", "model": "m", "effort": "high"}}
    CMDS = {"Claude Code": ["claude", "{prompt}"], "OpenCode": ["opencode", "run", "{prompt}"]}
    LINE = "- OpenCode reviewer verified 2026-12-04: passed harness ran"

    def test_another_harness_with_a_command_and_a_smoke_line_passes(self):
        self.assertFalse(self.run_check(self.ROLES, self.CMDS, self.LINE).failed)

    def test_another_harness_with_no_command_fails(self):
        rep = self.run_check(self.ROLES, {"Claude Code": ["claude", "{prompt}"]}, self.LINE)
        self.assertTrue(any("no harness_commands entry" in m for _, m in rep.lines), rep.lines)
        self.assertTrue(rep.failed)

    def test_another_harness_with_no_reviewer_smoke_line_fails(self):
        for smoke in ("", "- OpenCode verified 2026-12-04: passed x; role implementer, model m",
                      "- OpenCode reviewer FAILED 2026-12-04: passed x; failed y"):
            with self.subTest(smoke=smoke):
                rep = self.run_check(self.ROLES, self.CMDS, smoke)
                self.assertTrue(any("no passing reviewer smoke line" in m for _, m in rep.lines), rep.lines)
                self.assertTrue(rep.failed)

    def test_the_orchestrators_harness_needs_neither(self):
        roles = dict(self.ROLES, reviewer={"harness": "claude code", "model": "m", "effort": "high"})
        rep = self.run_check(roles, {})
        self.assertFalse(rep.failed, rep.lines)


class RelayReview(RelayBase):
    """`relay.py review`: one headless run on the reviewer's harness, the same machinery as a relay session."""

    def setUp(self):
        super().setUp()
        self.write_project(roles={"orchestrator": {"harness": "Claude Code", "model": "m", "effort": "high"},
                                  "reviewer": {"harness": "Fake", "model": "m", "effort": "high"}})
        self.write_project_md(smoke="- Fake reviewer verified 2026-12-04: passed harness ran")
        self.brief = self.tmp / "brief.md"
        self.brief.write_text("Review PR 7. Findings go to .work/reviews/7/findings.md\n")

    def review(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = relay.main(["review", "--brief", str(self.brief), *extra],
                            runner_factory=lambda root, dry: FakeGitHubRunner(self.g, dry))
        return rc, out.getvalue(), err.getvalue()

    def test_it_runs_the_command_with_the_brief_the_reviewers_signature_and_the_guard(self):
        rc, out, err = self.review()
        self.assertEqual(rc, 0, err)
        run = json.loads((self.out / "run-1.json").read_text())
        self.assertEqual(run["env_sig"], "reviewer#1")
        self.assertTrue(run["path"].split(os.pathsep)[0].endswith("tools/agents/guard"))
        self.assertIn("Review PR 7. Findings go to .work/reviews/7/findings.md", run["prompt"])
        self.assertIn("You are reviewer#1", run["prompt"])
        self.assertIn("reviewer#1/001.log", out)
        self.assertIn("CHILD-STDOUT-MARKER", (self.proj / ".work/relay/reviewer#1/001.log").read_text())
        self.assertNotIn("CHILD-STDOUT-MARKER", out, "the run's output stays in its log")

    def test_the_reviewers_role_fills_the_role_placeholder(self):
        argv_file = self.tmp / "argv.json"
        script = self.tmp / "argv_harness.py"
        script.write_text("import json, sys\njson.dump(sys.argv[1:], open(sys.argv[1], 'w'))\n")
        cfg = json.loads((self.proj / "docs/agents/project.json").read_text())
        cfg["harness_commands"]["Fake"] = [sys.executable, str(script), str(argv_file), "--agent", "{role}", "{model_args}", "{prompt}"]
        cfg["roles"]["reviewer"]["model_args"] = ["-m", "m#high"]
        (self.proj / "docs/agents/project.json").write_text(json.dumps(cfg))
        self.assertEqual(self.review()[0], 0)
        got = json.loads(argv_file.read_text())
        self.assertEqual(got[1:5], ["--agent", "reviewer", "-m", "m#high"])
        self.assertIn("Review PR 7", got[5])

    def test_each_review_is_a_fresh_run(self):
        self.review()
        self.review()
        self.assertEqual(len(list(self.out.glob("run-*.json"))), 2)
        self.assertTrue((self.proj / ".work/relay/reviewer#1/002.log").exists())

    def test_a_failing_run_exits_3(self):
        (self.out / "codes").write_text("1")
        self.assertEqual(self.review()[0], relay.HALTED)

    def test_the_orchestrators_own_harness_is_refused(self):
        self.write_project(roles={"orchestrator": {"harness": "fake", "model": "m", "effort": "high"},
                                  "reviewer": {"harness": "Fake", "model": "m", "effort": "high"}})
        rc, _, err = self.review()
        self.assertEqual(rc, relay.REFUSED)
        self.assertIn("launch it as a sub-agent", err)

    def test_no_reviewer_role_a_missing_smoke_line_and_a_missing_command_are_refused(self):
        self.write_project(roles={"orchestrator": {"harness": "Claude Code"}})
        self.assertIn("no reviewer harness", self.review()[2])
        self.write_project(roles={"orchestrator": {"harness": "Claude Code"}, "reviewer": {"harness": "Other", "model": "m", "effort": "h"}})
        self.assertIn("no command for 'Other'", self.review()[2])
        self.write_project(roles={"orchestrator": {"harness": "Claude Code"}, "reviewer": {"harness": "Fake", "model": "m", "effort": "h"}})
        self.write_project_md(smoke="- Fake verified 2026-11-16: passed x; role implementer, model m")
        rc, _, err = self.review()
        self.assertEqual(rc, relay.REFUSED)
        self.assertIn("--role reviewer", err)

    def test_a_non_dict_orchestrator_role_does_not_crash(self):
        self.write_project(roles={"orchestrator": "Claude Code", "reviewer": {"harness": "Fake", "model": "m", "effort": "high"}})
        self.assertEqual(self.review()[0], 0)

    def test_a_missing_brief_file_is_refused(self):
        self.brief.unlink()
        rc, _, err = self.review()
        self.assertEqual(rc, relay.REFUSED)
        self.assertIn("no brief file at", err)
        self.assertFalse(list(self.out.glob("run-*.json")), "nothing ran")

    def test_a_signature_of_another_role_is_refused(self):
        self.assertIn("reviewer#<n>", self.review("--as", "implementer#1")[2])

    def test_the_implementers_relay_still_needs_the_implementers_line(self):
        self.write_project_md(smoke="- Fake reviewer verified 2026-12-04: passed x")
        with self.assertRaises(relay.Refused):
            relay.smoke_line_needed(self.proj, "Fake")

    # the pid lock: one review (or relay) per identity, so its sequence numbers and logs are its own
    def pid_file(self, ident="reviewer#1"):
        return relay.Files(self.proj, ident).pid

    def during_first_run(self, effect):
        """Run `effect()` while the first review's child has just finished and the review is still inside its run."""
        seen = []
        self.session(lambda n: seen.append(effect()) if n == 1 else None)
        return seen

    def test_a_second_review_as_the_same_identity_is_refused_while_one_runs(self):
        seen = self.during_first_run(lambda: self.review("--as", "reviewer#1"))
        rc, _, err = self.review()
        self.assertEqual(rc, 0, err)
        nested_rc, _, nested_err = seen[0]
        self.assertEqual(nested_rc, relay.REFUSED)
        self.assertIn("reviewer#1 is already running", nested_err)
        self.assertEqual(len(list(self.out.glob("run-*.json"))), 1, "the refused review never launched a child")
        logs = sorted(p.name for p in (self.proj / ".work/relay/reviewer#1").glob("*.log"))
        self.assertEqual(logs, ["001.log"], "only the first review wrote a log")

    def test_a_review_as_another_identity_runs_beside_it(self):
        seen = self.during_first_run(lambda: self.review("--as", "reviewer#2"))
        rc, _, err = self.review()
        self.assertEqual(rc, 0, err)
        self.assertEqual(seen[0][0], 0, seen[0][2])
        base = self.proj / ".work/relay"
        self.assertTrue((base / "reviewer#1/001.log").exists())
        self.assertTrue((base / "reviewer#2/001.log").exists(), "its own sequence space")
        self.assertEqual(len(list(self.out.glob("run-*.json"))), 2)

    def test_the_lock_is_held_for_the_run_and_gone_after(self):
        held = self.during_first_run(lambda: self.pid_file().exists())
        self.assertEqual(self.review()[0], 0)
        self.assertEqual(held, [True])
        self.assertFalse(self.pid_file().exists())
        self.assertEqual(self.review()[0], 0, "the identity is free again")

    def test_the_lock_is_gone_after_a_failing_run(self):
        (self.out / "codes").write_text("1")
        self.assertEqual(self.review()[0], relay.HALTED)
        self.assertFalse(self.pid_file().exists())
        self.assertEqual(self.review()[0], relay.HALTED, "not refused as still running")

    def test_the_lock_is_gone_when_the_run_raises(self):
        with mock.patch.object(relay.Relay, "run_child", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.review()
        self.assertFalse(self.pid_file().exists())
        self.assertEqual(self.review()[0], 0)

    def test_a_refused_review_leaves_the_running_ones_lock_alone(self):
        held = self.during_first_run(lambda: (self.review()[0], self.pid_file().exists()))
        self.assertEqual(self.review()[0], 0)
        self.assertEqual(held, [(relay.REFUSED, True)])

    def test_a_relay_start_cant_take_a_reviewers_identity(self):
        rc, _ = self.relay("--once", sig="reviewer#1")
        self.assertEqual(rc, relay.REFUSED)
        self.assertIn("implementer", self.relay_err)
        self.assertFalse(self.pid_file().exists())


class DocsSayIt(unittest.TestCase):
    def doc(self, rel):
        return " ".join((TPL / rel).read_text().split())

    def test_the_orchestrator_and_the_review_step_launch_the_reviewer_by_its_harness(self):
        for rel in ("docs/agents/orchestrator.md", "docs/agents/steps/review.md"):
            with self.subTest(rel=rel):
                text = self.doc(rel)
                self.assertIn("roles.reviewer", text)
                self.assertIn("relay.py review --brief", text)
        self.assertNotIn("fresh reviewer sub-agent", self.doc("docs/agents/orchestrator.md"))
        self.assertIn("launch it as a sub-agent", self.doc("docs/agents/steps/review.md"))

    def test_the_contract_states_the_rule_and_the_version(self):
        text = self.doc("docs/agents/contract.md")
        m = re.search(r"Contract-Version: (\d+)\.(\d+)", text)
        self.assertTrue(m and (int(m.group(1)), int(m.group(2))) >= (7, 10))
        self.assertIn("One reviewer is recorded in `roles.reviewer`", text)
        self.assertIn("a headless run on `roles.reviewer`'s harness", text)

    def test_setup_question_4_says_how_the_reviewer_runs(self):
        text = " ".join((MASTER / "skills/bt-setup/SKILL.md").read_text().split())
        self.assertIn("One reviewer, `roles.reviewer`: a sub-agent on the orchestrator's harness", text)
        self.assertIn("`relay.py review`", text)
        self.assertIn("`unlisted tool refused`, `agent loaded`", text)
        self.assertIn("the `*` deny-all first", text)


# ------------------------------------------------------------------ (f), (g): Context7

class Context7Extras(Base):
    URL = "https://mcp.context7.com/mcp"

    def extras(self):
        return self.py("extras", "enable", "Context7")

    def opencode_json(self):
        return json.loads((self.proj / "opencode.json").read_text())

    def start_opencode(self, perms=True):
        cfg = {"permissions": [{"action": "*", "resource": "*", "effect": "deny"}]} if perms else {"mcp": {"servers": {}}}
        (self.proj / "opencode.json").write_text(json.dumps(cfg) + "\n")

    def write(self, state):
        with mock.patch.object(setup, "context7_key_state", return_value=state):
            return setup.write_context7_opencode(self.proj)

    def test_it_writes_the_server_and_the_allow_rule(self):
        self.start_opencode()
        r = self.extras()                                   # the real command, whatever the key state here
        self.assertEqual(r.returncode, 0, r.stderr)
        cfg = self.opencode_json()
        self.assertEqual(cfg["mcp"]["servers"]["context7"]["url"], self.URL)
        self.assertEqual(cfg["permissions"][0], {"action": "*", "resource": "*", "effect": "deny"})
        self.assertEqual(cfg["permissions"][-1], {"action": "context7_*", "resource": "*", "effect": "allow"})
        self.assertIn("context7 server; context7_* allow rule", r.stdout)

    def test_no_key_means_no_headers(self):
        self.start_opencode()
        self.assertEqual(self.write("unset"), ["context7 server", "context7_* allow rule"])
        self.assertEqual(self.opencode_json()["mcp"]["servers"]["context7"], {"type": "remote", "url": self.URL})

    def test_the_key_is_an_env_reference_never_a_value(self):
        self.start_opencode()
        with mock.patch.dict(os.environ, {"CONTEXT7_API_KEY": "sk-secret-value"}):
            setup.write_context7_opencode(self.proj)
        text = (self.proj / "opencode.json").read_text()
        self.assertEqual(self.opencode_json()["mcp"]["servers"]["context7"]["headers"],
                         {"Authorization": "Bearer {env:CONTEXT7_API_KEY}"})
        self.assertNotIn("sk-secret-value", text)

    def test_a_second_run_changes_nothing(self):
        self.start_opencode()
        self.write("unset")
        first = (self.proj / "opencode.json").read_text()
        self.assertEqual(self.write("set"), [], "an entry already there is left as it is, headers or not")
        self.assertEqual((self.proj / "opencode.json").read_text(), first)

    def test_an_existing_server_entry_is_not_replaced(self):
        (self.proj / "opencode.json").write_text(json.dumps({"mcp": {"servers": {"Context7": {"type": "local", "command": ["x"]}}},
                                                             "permissions": [{"action": "*", "resource": "*", "effect": "deny"}]}))
        self.extras()
        servers = self.opencode_json()["mcp"]["servers"]
        self.assertEqual(list(servers), ["Context7"])
        self.assertEqual(servers["Context7"]["type"], "local")

    def test_no_permissions_list_means_no_rule_and_a_note(self):
        self.start_opencode(perms=False)
        r = self.extras()
        self.assertNotIn("permissions", self.opencode_json())
        self.assertIn("no permissions list yet", r.stdout)

    def test_a_project_not_using_opencode_gets_no_file(self):
        r = self.extras()
        self.assertFalse((self.proj / "opencode.json").exists())
        self.assertIn(".mcp.json (Claude Code)", r.stdout)

    def test_an_opencode_jsonc_is_never_overwritten_and_gets_a_note(self):
        (self.proj / "opencode.jsonc").write_text('{ // mine\n "permissions": [] }\n')
        (note,) = self.write("unset")
        self.assertIn("opencode.jsonc exists", note)
        self.assertFalse((self.proj / "opencode.json").exists())
        self.assertEqual((self.proj / "opencode.jsonc").read_text(), '{ // mine\n "permissions": [] }\n')

    def test_an_opencode_json_that_is_not_json_is_left_alone_with_a_note(self):
        (self.proj / "opencode.json").write_text('{ "permissions": [ // comment\n] }\n')
        (note,) = self.write("unset")
        self.assertIn("isn't valid JSON", note)
        self.assertEqual((self.proj / "opencode.json").read_text(), '{ "permissions": [ // comment\n] }\n')

    def test_a_role_on_opencode_is_enough_to_write_it(self):
        self.roles(implementer={"harness": "OpenCode"})
        self.extras()
        self.assertEqual(self.opencode_json()["mcp"]["servers"]["context7"]["url"], self.URL)


class KeyState(unittest.TestCase):
    def state(self, env, login_rc=None):
        with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(setup.subprocess, "run") as run:
            if "CONTEXT7_API_KEY" not in env:
                os.environ.pop("CONTEXT7_API_KEY", None)
            run.return_value = mock.Mock(returncode=login_rc if login_rc is not None else 1)
            return setup.context7_key_state(), run

    def test_set_in_this_session(self):
        state, run = self.state({"CONTEXT7_API_KEY": "x"})
        self.assertEqual(state, "set")
        run.assert_not_called()

    def test_set_in_a_login_shell_only(self):
        state, run = self.state({}, login_rc=0)
        self.assertEqual(state, "login")
        argv = run.call_args[0][0]
        self.assertEqual(argv[1], "-lc")
        self.assertIn("test -n", argv[2])
        self.assertNotIn("echo", argv[2], "the value is only tested, never printed")
        self.assertFalse(run.call_args[1].get("text") or run.call_args[1].get("universal_newlines"))

    def test_not_set_anywhere(self):
        self.assertEqual(self.state({}, login_rc=1)[0], "unset")

    def test_a_login_shell_that_fails_to_start_is_unset(self):
        with mock.patch.dict(os.environ), mock.patch.object(setup.subprocess, "run", side_effect=OSError("no")):
            os.environ.pop("CONTEXT7_API_KEY", None)
            self.assertEqual(setup.context7_key_state(), "unset")

    def test_the_check_names_each_case(self):
        import tempfile
        want = {"set": ("OK", "is set"), "login": ("WARN", "restart the session"), "unset": ("WARN", "is not set")}
        for state, (level, text) in want.items():
            with self.subTest(state=state), tempfile.TemporaryDirectory() as d, \
                    mock.patch.object(setup, "context7_key_state", return_value=state):
                root = Path(d)
                (root / "docs/agents").mkdir(parents=True)
                (root / "docs/agents/project.json").write_text(json.dumps({"extras": {"Context7": ["orchestrator"]}}))
                (root / "docs/agents/project.md").write_text("## Extras\n\n- Context7 [orchestrator]: x\n")
                rep = setup.Report()
                setup.check_extras(root, rep)
                hit = [(lvl, m) for lvl, m in rep.lines if "Context7 key" in m]
                self.assertEqual(len(hit), 1, rep.lines)
                self.assertIn(text, hit[0][1])
                self.assertEqual(hit[0][0].upper(), level)

    def test_the_survey_names_each_case(self):
        for state, status, text in (("set", "OK", "is set"), ("login", "WARN", "restart the session"), ("unset", "WARN", "not set")):
            with self.subTest(state=state), mock.patch.object(setup, "context7_key_state", return_value=state):
                items = [i for i in setup.survey_items() if i[1].startswith("Context7")]
                self.assertEqual(items[0][0], status)
                self.assertIn(text, items[0][2])


# ------------------------------------------------------------------ (h): the stale AGENTS.md

class AgentsMd(unittest.TestCase):
    def warns(self, text):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            if text is not None:
                (Path(d) / "AGENTS.md").write_text(text)
            rep = setup.Report()
            setup.check_agents_md(Path(d), rep)
            return [m for _, m in rep.lines]

    def test_batons_own_file_is_quiet(self):
        self.assertEqual(self.warns((TPL / "AGENTS.md").read_text()), [])

    def test_the_projects_old_file_warns_and_names_the_cleanup_ticket(self):
        (msg,) = self.warns("# Agent rules\n\nRun npm test. Never push to prod.\n")
        self.assertIn("migration cleanup ticket", msg)
        self.assertIn("not Baton's", msg)

    def test_a_file_with_only_one_marker_is_still_the_old_one(self):
        self.assertEqual(len(self.warns("Use bt-work for everything.\n")), 1)
        self.assertEqual(len(self.warns("See docs/agents/contract.md.\n")), 1)

    def test_a_missing_file_is_not_this_checks_business(self):
        self.assertEqual(self.warns(None), [])

    def test_the_template_carries_both_markers(self):
        text = (TPL / "AGENTS.md").read_text()
        for m in setup.AGENTS_MARKERS:
            self.assertIn(m, text)

    def test_the_real_check_warns_on_an_existing_project(self):
        import shutil
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            proj = Path(d) / "demo"
            proj.mkdir()
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=proj, check=True)
            subprocess.run(["git", "remote", "add", "origin", "https://github.com/o/demo.git"], cwd=proj, check=True)
            (proj / "AGENTS.md").write_text("# Our rules\n\nDo it our way.\n")
            (proj / "opencode.json").write_text(json.dumps({"permissions": [
                {"action": "shell", "resource": "*", "effect": "deny"},
                {"action": "execute", "resource": "*", "effect": "allow"}]}))
            r = subprocess.run([sys.executable, str(TPL / "tools/agents/setup.py"), "install", "--project", str(proj)],
                               cwd=proj, capture_output=True, text=True)
            self.assertIn("AGENTS.md", r.stdout)
            self.assertRegex(r.stdout, r"WARN\s+AGENTS.md is the project's own file")
            self.assertRegex(r.stdout, r'WARN\s+opencode.json "permissions" must start with')
            self.assertRegex(r.stdout, r'WARN\s+opencode.json "permissions" allow `execute`')
            self.assertEqual((proj / "AGENTS.md").read_text(), "# Our rules\n\nDo it our way.\n")

    # `check --quick` is the session-start hook: its output joins every agent's context

    def installed_project(self, d):
        import subprocess
        proj = Path(d) / "demo"
        proj.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=proj, check=True)
        subprocess.run(["git", "remote", "add", "origin", "https://github.com/o/demo.git"], cwd=proj, check=True)
        (proj / "AGENTS.md").write_text("# Our rules\n\nDo it our way.\n")
        subprocess.run([sys.executable, str(TPL / "tools/agents/setup.py"), "install", "--project", str(proj)],
                       cwd=proj, capture_output=True, text=True)    # exits 1 here: the demo repo has no GitHub
        self.assertTrue((proj / "tools/agents/setup.py").exists())
        return proj

    def quick(self, proj):
        import subprocess
        r = subprocess.run([sys.executable, str(proj / "tools/agents/setup.py"), "check", "--quick"],
                           cwd=proj, capture_output=True, text=True)
        return r.stdout

    def test_quick_check_has_no_warning_but_one_plain_note_and_stays_all_ok(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            proj = self.installed_project(d)
            own = self.quick(proj)
            (proj / "AGENTS.md").write_text((TPL / "AGENTS.md").read_text())
            batons = self.quick(proj)
        self.assertNotIn("WARN AGENTS.md", own)
        self.assertNotIn("migration cleanup", own)
        notes = [l for l in own.splitlines() if l.startswith("[agents] Note:")]
        self.assertEqual(notes, [setup.AGENTS_MD_NOTE])
        self.assertIn("docs/agents/contract.md", notes[0])
        self.assertIn("bt-work", notes[0])
        self.assertLessEqual(len(notes[0].split()), 30, "the hook's lines are always loaded: keep it short")
        self.assertNotIn("Note:", batons, "Baton's own AGENTS.md needs no note")
        status = lambda out: [l for l in out.splitlines() if l.startswith("[agents] Setup check:")]
        self.assertEqual(status(own), status(batons), "the note is not a setup problem")
        self.assertEqual(len(own.splitlines()), len(batons.splitlines()) + 1, "exactly one more line")

    def test_quick_check_has_no_note_without_an_agents_md(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            proj = self.installed_project(d)
            (proj / "AGENTS.md").unlink()
            self.assertNotIn("Note:", self.quick(proj))

    def test_the_full_check_keeps_its_warning_and_adds_no_note(self):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            proj = self.installed_project(d)
            r = subprocess.run([sys.executable, str(proj / "tools/agents/setup.py"), "check"],
                               cwd=proj, capture_output=True, text=True)
        self.assertRegex(r.stdout, r"WARN\s+AGENTS.md is the project's own file")
        self.assertIn("file or finish it", r.stdout)
        self.assertNotIn("[agents] Note:", r.stdout)


class RelayTestsCantHang(RelayBase):
    def test_a_wait_for_a_file_the_child_never_writes_gives_up(self):
        import time
        start = time.monotonic()
        self.assertFalse(self.wait_for(self.tmp / "never", seconds=0.3))
        self.assertLess(time.monotonic() - start, 5)
        (self.tmp / "there").write_text("x")
        self.assertTrue(self.wait_for(self.tmp / "there", seconds=0.3))


class StubGh(unittest.TestCase):
    def test_gh_in_the_test_process_is_the_stub_so_nothing_reaches_github(self):
        import shutil
        import subprocess
        self.assertEqual(shutil.which("gh"), _tmp.STUB_GH)
        r = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not logged in", r.stderr)
        r = subprocess.run(["gh", "api", "user"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("stub gh", r.stderr)


if __name__ == "__main__":
    unittest.main()

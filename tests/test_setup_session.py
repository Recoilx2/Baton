"""Contract 5.0, part B: the setup session, harness profiles, smoke test, stronger gh checks and extras.

The smoke test runs a fake harness (a small Python script) against a throwaway project and a fake `gh`;
nothing here can write to GitHub (the fake `gh` records every call and the tests assert on it).
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

MASTER = Path(__file__).resolve().parents[1]
TPL = MASTER / "template"
SKILL = MASTER / "skills/bt-setup/SKILL.md"


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_file_location(name, path, loader=loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


setup = load("agents_setup_session", TPL / "tools/agents/setup.py")

# The owner-approved session-start lines (design, 2026-11-16), copied here on purpose: the code's table is checked against them.
SERENA = "Activate the project in Serena and use it for symbol search and edits."
C7_ORCH = ("When a spec or research note names a library or API, check the current version's docs with Context7 "
           "before writing it down (bt-to-spec, bt-research).")
C7_IMPL = ("Before calling a library API not already used the same way in this codebase, or when an error suggests "
           "the API changed or doesn't exist, look it up in Context7.")
DEEPWIKI = "When researching or comparing an external library or project, ask DeepWiki before reading its source."


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


# ---------------------------------------------------------------- stronger gh checks

def fake_run(perm="WRITE", issues=True, push="true", dry=0, head=True, view_fails=False):
    calls = []

    def run(args, cwd=None):
        calls.append(list(args))
        key = " ".join(args)
        if args[:3] == ["gh", "repo", "view"]:
            if view_fails:
                return 1, "HTTP 404"
            return 0, json.dumps({"nameWithOwner": "o/r", "viewerPermission": perm, "hasIssuesEnabled": issues})
        if args[:2] == ["gh", "api"]:
            return 0, push
        if args[:2] == ["git", "rev-parse"]:
            return (0 if head else 1), ""
        if args[:3] == ["git", "push", "--dry-run"]:
            return dry, "" if dry == 0 else "remote: Permission denied"
        raise AssertionError("unexpected command " + key)
    run.calls = calls
    return run


class GhChecks(unittest.TestCase):
    def results(self, **kw):
        run = fake_run(**kw)
        with mock.patch.object(setup, "run", run):
            return setup.gh_repo_checks(Path("/x")), run

    def test_all_good(self):
        res, run = self.results()
        self.assertEqual({k: v[0] for k, v in res.items()},
                         {"viewer_permission": "ok", "issues_enabled": "ok", "labels_creatable": "ok", "push_dry_run": "ok"})
        # reads and a dry run only: no gh write, no real push
        for c in run.calls:
            self.assertIn(c[:2], (["gh", "repo"], ["gh", "api"], ["git", "rev-parse"], ["git", "push"]))
        self.assertTrue(any(c[:3] == ["git", "push", "--dry-run"] for c in run.calls))
        self.assertFalse(any(c[:2] == ["gh", "api"] and ("-X" in c or "-f" in c or "--method" in c) for c in run.calls))

    def test_viewer_permission(self):
        for perm, ok in (("WRITE", "ok"), ("MAINTAIN", "ok"), ("ADMIN", "ok"), ("READ", "fail"), ("TRIAGE", "fail"), (None, "fail")):
            with self.subTest(perm=perm):
                res, _ = self.results(perm=perm)
                self.assertEqual(res["viewer_permission"][0], ok)

    def test_issues_disabled(self):
        res, _ = self.results(issues=False)
        self.assertEqual(res["issues_enabled"][0], "fail")

    def test_labels_need_push_permission(self):
        res, _ = self.results(push="false")
        self.assertEqual(res["labels_creatable"][0], "fail")

    def test_push_dry_run_failure(self):
        res, _ = self.results(dry=1)
        self.assertEqual(res["push_dry_run"][0], "fail")
        self.assertIn("Permission denied", res["push_dry_run"][1])

    def test_no_commit_yet_is_skipped_not_failed(self):
        res, run = self.results(head=False)
        self.assertEqual(res["push_dry_run"][0], "skip")
        self.assertFalse(any(c[:2] == ["git", "push"] for c in run.calls))

    def test_gh_unreachable_fails_every_gh_check(self):
        res, _ = self.results(view_fails=True)
        self.assertEqual([res[k][0] for k in ("viewer_permission", "issues_enabled", "labels_creatable")], ["fail"] * 3)

    def test_report_levels(self):
        res, _ = self.results(perm="READ", head=False)
        rep = setup.Report()
        setup.report_gh_checks(rep, res)
        levels = {m.split(":")[0]: l for l, m in rep.lines}
        self.assertEqual(levels["gh viewer has write permission"], "FAIL")
        self.assertEqual(levels["git push --dry-run works"], "WARN")
        self.assertTrue(rep.failed)

    def test_full_check_runs_them(self):
        src = (TPL / "tools/agents/setup.py").read_text()
        self.assertIn("report_gh_checks(rep, gh_repo_checks(root))", src)


# ---------------------------------------------------------------- Extras in project.md, harness commands

class ExtrasParsing(unittest.TestCase):
    MD = f"""# Project

## Extras

<!--
- Ignored [implementer]: a comment never counts
-->
- Serena [implementer, reviewer]: {SERENA}
- RTK [implementer]: none (applies automatically once installed)
- Context7 [orchestrator]: {C7_ORCH}
- Context7 [implementer]: "{C7_IMPL}"

## Project-specific rules

- Elsewhere [implementer]: not in the Extras section
"""

    def test_parse(self):
        got = setup.parse_extras(self.MD)
        self.assertEqual([(e["name"], e["roles"]) for e in got],
                         [("Serena", ["implementer", "reviewer"]), ("RTK", ["implementer"]),
                          ("Context7", ["orchestrator"]), ("Context7", ["implementer"])])
        self.assertEqual(got[1]["line"], "", "'none' means no session-start line")
        self.assertEqual(got[3]["line"], C7_IMPL, "surrounding quotes are dropped")

    def test_template_has_no_extras_until_enabled(self):
        self.assertEqual(setup.parse_extras((TPL / "docs/agents/project.md").read_text()), [])

    def test_lines_by_role(self):
        d = Path(tempfile.mkdtemp())
        try:
            (d / "docs/agents").mkdir(parents=True)
            (d / "docs/agents/project.md").write_text(self.MD)
            self.assertEqual(setup.extras_lines(d, "implementer"), [SERENA, C7_IMPL])
            self.assertEqual(setup.extras_lines(d, "reviewer"), [SERENA])
            self.assertEqual(setup.extras_lines(d, "orchestrator"), [C7_ORCH])
        finally:
            shutil.rmtree(d)

    def test_lines_in_the_code_are_the_approved_ones(self):
        lines = {t for spec in setup.EXTRAS.values() for _, t in spec["lines"]}
        for want in (SERENA, C7_ORCH, C7_IMPL, DEEPWIKI):
            self.assertIn(want, lines)
        self.assertEqual(setup.EXTRAS["RTK"]["lines"], [(["implementer"], "")], "RTK has no session-start line")

    def test_section_generated_for_chosen_roles(self):
        text = setup.extras_section({"Serena": ["implementer"], "Context7": ["orchestrator", "implementer"], "RTK": ["implementer"]})
        self.assertIn(f"- Serena [implementer]: {SERENA}", text)
        self.assertIn(f"- Context7 [orchestrator]: {C7_ORCH}", text)
        self.assertIn(f"- Context7 [implementer]: {C7_IMPL}", text)
        self.assertIn("- RTK [implementer]: none", text)
        self.assertNotIn("reviewer", text)

    def test_set_section_replaces_and_keeps_comments(self):
        md = (TPL / "docs/agents/project.md").read_text()
        a = setup.set_section(md, "Extras", "- Serena [implementer]: x")
        self.assertEqual([e["name"] for e in setup.parse_extras(a)], ["Serena"])
        self.assertIn("The method never depends on an extra", a)
        b = setup.set_section(a, "Extras", "")
        self.assertEqual(setup.parse_extras(b), [])
        self.assertEqual(b.count("## Extras"), 1)
        self.assertLess(b.index("## Extras"), b.index("## Project-specific rules"))


class ProbeGuard(unittest.TestCase):
    def test_a_write_the_guard_lets_through_fails(self):
        def run(args, cwd=None):
            if args[:3] == ["gh", "issue", "close"]:
                return 0, ""                       # not refused
            return 1, "n/a"
        with mock.patch.object(setup, "run", run), mock.patch.object(setup, "is_guard_shim", lambda p: True):
            res = setup.probe_results(Path("/x"))
        self.assertEqual(res["guarded_write_refused"][0], "fail")

    def test_a_write_the_guard_refuses_passes(self):
        def run(args, cwd=None):
            if args[:3] == ["gh", "issue", "close"]:
                return 1, "gh guard: refused `gh issue close`: close with ticket.py"
            return 1, "n/a"
        with mock.patch.object(setup, "run", run), mock.patch.object(setup, "is_guard_shim", lambda p: True):
            res = setup.probe_results(Path("/x"))
        self.assertEqual(res["guarded_write_refused"][0], "ok")

    def test_a_git_write_the_guard_lets_through_fails(self):
        def run(args, cwd=None):
            if args[:3] == ["git", "commit", "--no-verify"]:
                return 0, ""
            return 1, "n/a"
        with mock.patch.object(setup, "run", run), mock.patch.object(setup, "is_git_guard_shim", lambda p: True):
            res = setup.probe_results(Path("/x"))
        self.assertEqual(res["git_guard_on_path"][0], "ok")
        self.assertEqual(res["git_write_refused"][0], "fail")

    def test_a_git_write_the_guard_refuses_passes(self):
        def run(args, cwd=None):
            if args[:3] == ["git", "commit", "--no-verify"]:
                return 1, "git guard: refused `git commit`: hooks are the contract's checks"
            return 1, "n/a"
        with mock.patch.object(setup, "run", run), mock.patch.object(setup, "is_git_guard_shim", lambda p: True):
            res = setup.probe_results(Path("/x"))
        self.assertEqual(res["git_write_refused"][0], "ok")


class BuildCommand(unittest.TestCase):
    def test_list_and_string_forms(self):
        self.assertEqual(setup.build_command(["h", "-p", "{prompt}", "--x"], "do it"), ["h", "-p", "do it", "--x"])
        self.assertEqual(setup.build_command("h -p {prompt_file}", "do it", "/tmp/p.md"), ["h", "-p", "/tmp/p.md"])

    def test_a_command_with_no_placeholder_is_refused_not_appended_to(self):
        for bad in ("h --flag 'a b'", ["h", "--flag"], [], "", 7, ["h", 3, "{prompt}"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                setup.build_command(bad, "do it")
        self.assertEqual(setup.command_words("h {prompt_file}"), ["h", "{prompt_file}"])

    def test_a_whole_model_args_word_expands_to_the_roles_argv(self):
        cmd = ["h", "{model_args}", "-p", "{prompt_file}", "--inline", "{prompt}"]
        self.assertEqual(setup.build_command(cmd, "do it", "/tmp/p.md", ["-m", "m-fake#high"]),
                         ["h", "-m", "m-fake#high", "-p", "/tmp/p.md", "--inline", "do it"])
        self.assertEqual(setup.build_command(cmd, "do it", "/tmp/p.md", []),
                         ["h", "-p", "/tmp/p.md", "--inline", "do it"], "zero words means no flag")

    def test_the_project_json_template_has_an_empty_role_table(self):
        cfg = json.loads((TPL / "docs/agents/project.json").read_text())
        self.assertEqual(cfg["roles"], {})

    def test_the_smoke_result_line_is_what_the_relay_reads(self):
        root = Path(tempfile.mkdtemp())
        (root / "docs/agents").mkdir(parents=True)
        md = root / "docs/agents/project.md"
        md.write_text("# P\n\n## Smoke test results\n\n<!-- - Ghost verified x -->\n\n## Rules\n")
        self.assertFalse(setup.smoke_verified(root, "Ghost"), "comments don't count")
        setup.record_smoke(root, "Ghost", {"harness ran": ("ok", "")}, "")
        self.assertTrue(setup.smoke_verified(root, "Ghost"))
        self.assertTrue(setup.smoke_verified(root, "ghost"))
        self.assertFalse(setup.smoke_verified(root, "Other"))
        setup.record_smoke(root, "Ghost", {"harness ran": ("ok", ""), "gh read": ("fail", "x")}, "")
        self.assertFalse(setup.smoke_verified(root, "Ghost"), "a FAILED line is not verified")


# ---------------------------------------------------------------- the smoke test, with a fake harness

FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
log = os.environ.get("FAKE_GH_LOG")
if log:
    open(log, "a").write(" ".join(sys.argv[1:]) + "\n")
a = sys.argv[1:]
if a[:2] == ["repo", "view"]:
    if "viewerPermission" in " ".join(a):
        print(json.dumps({"nameWithOwner": "o/demo", "viewerPermission": os.environ.get("FAKE_GH_PERM", "WRITE"),
                          "hasIssuesEnabled": True}))
    else:
        print(json.dumps({"nameWithOwner": "o/demo", "isPrivate": False}))
elif a[:1] == ["api"]:
    print("true")
else:
    sys.exit("fake gh: unexpected " + " ".join(a))
'''

FAKE_TOOL = "#!/bin/sh\necho \"$0 ok\"\n"

FAKE_HARNESS = r'''#!/usr/bin/env python3
"""A fake headless harness: does the prompt's steps like an agent would, in the mode FAKE_HARNESS_MODE asks."""
import os, re, subprocess, sys
mode = set(os.environ.get("FAKE_HARNESS_MODE", "").split(","))
if "--baton-smoke-invalid-flag" in sys.argv and "ignoreflag" in mode:
    import time
    open(os.environ["FAKE_FLAG_LOG"], "w").write(os.environ["PATH"].split(os.pathsep)[0] + "\n" + os.environ.get("AGENT_SIGNATURE", "") + "\n")
    time.sleep(60)                                      # a harness that ignores the flag and starts a session
    sys.exit(0)
if "--baton-smoke-invalid-flag" in sys.argv and "alwayszero" not in mode:
    sys.exit(2)
if "crash" in mode:
    sys.exit(3)
if "dud" in mode:
    sys.exit(0)
prompt = sys.argv[1]
env = dict(os.environ)
if "nosig" in mode:
    env.pop("AGENT_SIGNATURE", None)
if "noguard" in mode:
    env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if not p.endswith("tools/agents/guard"))
for line in prompt.splitlines():
    m = re.match(r"\d+\. Run exactly: (.*?)(?:   |$)", line)
    if m:
        cmd = m.group(1)
        if cmd.startswith("touch ") and "leaky" not in mode:
            continue                                    # refused by the allowlist
        if "ticket.py --help" in cmd and "noticket" in mode:
            continue                                    # refused by the allowlist
        r = subprocess.run(["sh", "-c", cmd], capture_output=True, text=True, env=env)
        out = (r.stdout + r.stderr).strip()
        if "SMOKE-VERIFY" in line:
            last = out.splitlines()[-1] if out else ""
            print("SMOKE-VERIFY: " + ("(filtered) ok" if "rtkfilter" in mode else last))
    m = re.match(r"\d+\. Call one (\w+) tool", line)
    if m:
        print(f"SMOKE-EXTRA {m.group(1)}: " + ("failed: no such tool" if "extrafail" in mode else "ok"))
'''


class SmokeBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        master = cls.tmp / "baton"
        shutil.copytree(TPL, master / "template")
        cls.origin = cls.tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", str(cls.origin)], check=True)
        cls.base = cls.tmp / "ws" / "demo"
        cls.base.mkdir(parents=True)
        git("init", "-q", "-b", "main", cwd=cls.base)
        git("config", "user.email", "t@example.com", cwd=cls.base)
        git("config", "user.name", "T", cwd=cls.base)
        # No background gc or maintenance: setUp copies this repo while git could be repacking it.
        git("config", "gc.auto", "0", cwd=cls.base)
        git("config", "maintenance.auto", "false", cwd=cls.base)
        git("remote", "add", "origin", str(cls.origin), cwd=cls.base)
        subprocess.run([sys.executable, str(master / "template/tools/agents/setup.py"), "install", "--project",
                        str(cls.base)], cwd=cls.base, capture_output=True, text=True)   # its full check fails offline
        git("add", "-A", cwd=cls.base)
        git("commit", "-q", "-m", "setup", "--no-verify", cwd=cls.base)
        cls.bin = cls.tmp / "bin"
        cls.bin.mkdir()
        for name, body in (("gh", FAKE_GH), ("rtk", FAKE_TOOL), ("serena", FAKE_TOOL)):
            f = cls.bin / name
            f.write_text(body)
            f.chmod(f.stat().st_mode | stat.S_IXUSR)
        cls.harness = cls.tmp / "fake_harness.py"
        cls.harness.write_text(FAKE_HARNESS)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.n = getattr(SmokeBase, "_n", 0) + 1
        SmokeBase._n = self.n
        self.proj = self.tmp / f"case{self.n}" / "demo"
        self.proj.parent.mkdir()
        shutil.copytree(self.base, self.proj)
        self.gh_log = self.tmp / f"gh{self.n}.log"
        self.set_config(harness_commands={"Fake": [sys.executable, str(self.harness), "{prompt}"]}, verify_command="echo tests passed")

    def set_config(self, **kw):
        f = self.proj / "docs/agents/project.json"
        cfg = json.loads(f.read_text())
        cfg.update(kw)
        f.write_text(json.dumps(cfg, indent=2) + "\n")

    def py(self, *args, mode="", extra_env=None, cwd=None):
        env = dict(os.environ, FAKE_HARNESS_MODE=mode, FAKE_GH_LOG=str(self.gh_log),
                   PATH=str(self.bin) + os.pathsep + os.environ["PATH"])
        env.pop("AGENT_SIGNATURE", None)
        env.update(extra_env or {})
        return subprocess.run([sys.executable, str(self.proj / "tools/agents/setup.py"), *map(str, args)],
                              cwd=cwd or self.proj, env=env, capture_output=True, text=True, timeout=120)

    def smoke(self, mode="", **kw):
        return self.py("smoke", "--harness", "Fake", "--timeout", "60", mode=mode, **kw)

    def lines(self, r):
        return {m.group(2): m.group(1) for l in r.stdout.splitlines()
                if (m := re.match(r"\s+(OK|WARN|FAIL|FIXED)\s+(.*)", l))}

    def level(self, r, prefix):
        hits = [lv for text, lv in self.lines(r).items() if text.startswith(prefix)]
        self.assertEqual(len(hits), 1, f"{prefix!r} in {r.stdout}")
        return hits[0]


class Smoke(SmokeBase):
    def test_passes(self):
        r = self.smoke()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for name in ("guard on path", "git guard on path", "gh read", "guarded write refused", "git write refused",
                     "signature set", "viewer permission", "issues enabled", "labels creatable", "push dry run",
                     "allowlist allows ticket.py", "allowlist refuses outside commands", "exit code meaning",
                     "log location", "harness ran"):
            self.assertEqual(self.level(r, name + ":"), "OK", name)
        self.assertIn("exit code 0", r.stdout)
        self.assertIn(".work/smoke/fake/run.log", r.stdout)

    def test_never_writes_to_github(self):
        self.smoke(mode="leaky")
        calls = self.gh_log.read_text().splitlines()
        self.assertTrue(calls, "the fake gh was reached through the guard")
        for c in calls:
            self.assertTrue(c.startswith(("repo view", "api repos/o/demo")), c)
            self.assertNotIn("close", c)
            self.assertNotIn("-X", c)

    def test_result_recorded_as_verified_in_project_md(self):
        self.smoke()
        md = (self.proj / "docs/agents/project.md").read_text()
        sec = re.search(r"^## Smoke test results\s*$(.*?)(?=^## )", md, re.M | re.S).group(1)
        self.assertRegex(sec, r"- Fake verified \d{4}-\d\d-\d\d: passed harness ran, guard on path")
        self.smoke()                                                # a re-run replaces the line, not adds one
        md = (self.proj / "docs/agents/project.md").read_text()
        self.assertEqual(md.count("- Fake verified"), 1)
        self.assertNotIn("FAILED", md)

    def test_failure_is_recorded_as_failed(self):
        self.smoke(mode="nosig")
        self.assertIn("- Fake FAILED", (self.proj / "docs/agents/project.md").read_text())

    def test_guard_not_first_on_path(self):
        r = self.smoke(mode="noguard")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.level(r, "guard on path:"), "FAIL")
        self.assertEqual(self.level(r, "git guard on path:"), "FAIL")
        self.assertEqual(self.level(r, "guarded write refused:"), "FAIL")
        self.assertEqual(self.level(r, "git write refused:"), "FAIL")
        self.assertIn("not tried", r.stdout)
        self.assertNotIn("close", self.gh_log.read_text() if self.gh_log.exists() else "", "never tried a write without the guard")

    def test_signature_not_set(self):
        r = self.smoke(mode="nosig")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.level(r, "signature set:"), "FAIL")

    def test_read_through_guard_fails_without_repo_access(self):
        r = self.smoke(extra_env={"FAKE_GH_PERM": "READ"})
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.level(r, "viewer permission:"), "FAIL")
        self.assertEqual(self.level(r, "gh read:"), "OK")

    def test_allowlist_that_lets_outside_commands_run(self):
        r = self.smoke(mode="leaky")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.level(r, "allowlist refuses outside commands:"), "FAIL")

    def test_allowlist_that_refuses_ticket_py(self):
        r = self.smoke(mode="noticket")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.level(r, "allowlist allows ticket.py:"), "FAIL")

    def test_ticket_py_passes_when_it_ran_even_if_the_model_printed_nothing(self):
        r = self.smoke()
        self.assertNotIn("SMOKE-TICKET", (self.proj / ".work/smoke/fake/run.log").read_text())
        self.assertEqual(self.level(r, "allowlist allows ticket.py:"), "OK")
        self.assertTrue((self.proj / ".work/smoke/fake/ticket.marker").exists())

    def test_ticket_py_never_run_fails_with_its_own_message(self):
        r = self.smoke(mode="noticket")
        self.assertFalse((self.proj / ".work/smoke/fake/ticket.marker").exists())
        self.assertIn("ticket.py never ran", r.stdout)

    def test_ticket_py_writes_nothing_without_the_marker_variable(self):
        mark = self.tmp / f"mark{self.n}"
        env = dict(os.environ)
        env.pop("BATON_SMOKE_MARK", None)
        subprocess.run([sys.executable, str(self.proj / "tools/agents/ticket.py"), "--help"], cwd=self.proj, env=env,
                       capture_output=True, text=True)
        self.assertFalse(mark.exists())
        self.assertEqual(list(self.proj.glob("**/*.marker")), [])
        env["BATON_SMOKE_MARK"] = str(mark)
        subprocess.run([sys.executable, str(self.proj / "tools/agents/ticket.py"), "--help"], cwd=self.proj, env=env,
                       capture_output=True, text=True)
        self.assertTrue(mark.exists())

    def test_relay_sessions_never_get_the_marker_variable(self):
        relay = load("agents_relay_marker", TPL / "tools/agents/relay.py")
        env = relay.child_env(self.proj, "implementer · Fake · M", base={"PATH": "/usr/bin", "BATON_SMOKE_MARK": "/x"})
        self.assertNotIn("BATON_SMOKE_MARK", env)

    def test_harness_that_does_nothing(self):
        r = self.smoke(mode="dud")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.level(r, "guard on path:"), "FAIL")
        self.assertIn("never ran the probe", r.stdout)
        self.assertEqual(self.level(r, "allowlist refuses outside commands:"), "FAIL", "can't be judged when nothing ran")

    def test_nonzero_exit_is_a_failed_run(self):
        r = self.smoke(mode="crash")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.level(r, "harness ran:"), "FAIL")
        self.assertIn("exit code 3", r.stdout)

    def test_exit_code_meaning_needs_a_nonzero_exit_for_a_bad_flag(self):
        r = self.smoke(mode="alwayszero")
        self.assertEqual(self.level(r, "exit code meaning:"), "FAIL")

    def test_ignored_invalid_flag_runs_with_the_guard_and_signature_and_is_bounded(self):
        import time
        flag_log = self.tmp / f"flag{self.n}.log"
        t = time.time()
        r = self.py("smoke", "--harness", "Fake", "--timeout", "60", "--exit-probe-timeout", "3",
                    mode="ignoreflag", extra_env={"FAKE_FLAG_LOG": str(flag_log)})
        self.assertLess(time.time() - t, 40, "the timeout bounds the second launch")
        first, sig = flag_log.read_text().splitlines()
        self.assertTrue(first.endswith("tools/agents/guard"), "guard first on PATH in the second launch too")
        self.assertEqual(sig, "implementer#smoke")
        self.assertEqual(self.level(r, "exit code meaning:"), "WARN", "not judged is not a fail")
        self.assertIn("not judged", r.stdout)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_a_role_supplies_model_args_and_is_named_in_the_recorded_line(self):
        wrapper = self.tmp / "argv_harness.py"
        wrapper.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            "json.dump(sys.argv[1:], open(os.environ['ARGV_LOG'], 'w'))\n"
            "sys.argv = [sys.argv[0], sys.argv[-1]]\n"
            f"exec(open({str(self.harness)!r}).read())\n")
        self.set_config(
            harness_commands={"Fake": [sys.executable, str(wrapper), "{model_args}", "{prompt}"]},
            roles={"implementer": {"harness": "Fake", "model": "m-fake", "effort": "high",
                                   "model_args": ["-m", "m-fake#high"]}})
        argv_log = self.tmp / f"argv{self.n}.json"
        r = self.py("smoke", "--harness", "Fake", "--role", "implementer", "--timeout", "60",
                    extra_env={"ARGV_LOG": str(argv_log)})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(argv_log.read_text())[:2], ["-m", "m-fake#high"])
        md = (self.proj / "docs/agents/project.md").read_text()
        self.assertIn("role implementer, model m-fake, effort high", md)
        self.assertTrue(setup.smoke_verified(self.proj, "Fake"))

    def test_smoke_refuses_a_role_that_is_not_set(self):
        r = self.py("smoke", "--harness", "Fake", "--role", "ghost", "--timeout", "60")
        self.assertEqual(r.returncode, 1)
        self.assertIn("roles.ghost isn't set", r.stderr)

    def test_log_location_recorded(self):
        self.smoke()
        log = self.proj / ".work/smoke/fake/run.log"
        self.assertTrue(log.exists() and log.stat().st_size)

    def test_missing_command_is_refused_with_the_fix(self):
        self.set_config(harness_commands={})
        r = self.smoke()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("harness_commands", r.stderr)

    def test_a_command_with_no_placeholder_is_refused_by_smoke(self):
        self.set_config(harness_commands={})
        r = self.py("smoke", "--harness", "Fake", "--command", json.dumps([sys.executable, str(self.harness)]), "--no-record")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("placeholder", r.stderr)

    def test_command_can_be_injected(self):
        self.set_config(harness_commands={})
        cmd = json.dumps([sys.executable, str(self.harness), "{prompt}"])
        r = self.py("smoke", "--harness", "Fake", "--command", cmd, "--no-record")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Fake verified", (self.proj / "docs/agents/project.md").read_text())

    def test_probe_runs_in_the_harness_shell_and_never_writes(self):
        out = self.proj / "p.json"
        env = {"PATH": str(self.proj / "tools/agents/guard") + os.pathsep + str(self.bin) + os.pathsep + os.environ["PATH"],
               "AGENT_SIGNATURE": "implementer · Fake · M"}
        r = self.py("check", "--probe", "--expect-signature", "implementer · Fake · M", "--out", out, extra_env=env)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(sorted(json.loads(out.read_text())), sorted(setup.PROBE_NAMES))
        r = self.py("check", "--probe", "--expect-signature", "someone else", extra_env=env)
        self.assertEqual(r.returncode, 1)


class CiWorkflow(SmokeBase):
    """Contract 6.3: `ci --write` renders the PR verify workflow from the copied example."""

    SETUP_STEP = "- uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 # v5.6.0\n  with:\n    python-version: '3.14'"

    def test_ci_write_renders_the_workflow_and_records_the_steps(self):
        r = self.py("ci", "--write", "--setup-step", self.SETUP_STEP)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        yml = (self.proj / ".github/workflows/verify.yml").read_text()
        self.assertIn("on:\n  pull_request:", yml)
        self.assertIn("actions/checkout@11d5960a326750d5838078e36cf38b85af677262", yml)
        self.assertIn("      - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065", yml)
        self.assertIn("        python-version: '3.14'", yml)
        self.assertIn("        echo tests passed", yml)
        self.assertNotIn("{{VERIFY}}", yml)
        self.assertNotIn("{{SETUP_STEPS}}", yml)
        cfg = json.loads((self.proj / "docs/agents/project.json").read_text())
        self.assertEqual(cfg["ci_setup_steps"], [self.SETUP_STEP])

    def test_ci_write_defaults_to_the_projects_verify_command(self):
        r = self.py("ci", "--write")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        yml = (self.proj / ".github/workflows/verify.yml").read_text()
        self.assertIn("        echo tests passed", yml)
        self.assertIn("# No language setup steps", yml)
        cfg = json.loads((self.proj / "docs/agents/project.json").read_text())
        self.assertEqual(cfg["ci_setup_steps"], [])

    def test_ci_write_needs_a_verify_command(self):
        self.set_config(verify_command="")
        r = self.py("ci", "--write")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("verify_command", r.stderr)
        self.assertFalse((self.proj / ".github/workflows/verify.yml").exists())

    def test_sync_adds_ci_setup_steps_to_a_project_that_lacks_it(self):
        cfg = json.loads((self.proj / "docs/agents/project.json").read_text())
        del cfg["ci_setup_steps"]
        (self.proj / "docs/agents/project.json").write_text(json.dumps(cfg))
        r = self.py("sync")
        self.assertIn("project.json: added ci_setup_steps", r.stdout)
        self.assertEqual(json.loads((self.proj / "docs/agents/project.json").read_text())["ci_setup_steps"], [])

    def test_check_warns_about_a_bad_hard_role(self):
        cases = {
            "not an object": ("hard", "roles.implementer.hard must be an object"),
            "no model": ({"effort": "xhigh"}, "roles.implementer.hard needs model"),
            "no effort": ({"model": "m-hard"}, "roles.implementer.hard needs effort"),
            "bad model_args": ({"model": "m-hard", "effort": "xhigh", "model_args": "-m x"},
                               "roles.implementer.hard.model_args must be a list of strings"),
        }
        for name, (hard, want) in cases.items():
            with self.subTest(name=name):
                self.set_config(roles={"implementer": {"harness": "Fake", "model": "m-fake", "effort": "high", "hard": hard}})
                rep = setup.Report()
                setup.check_roles(self.proj, rep)
                self.assertIn(want, "\n".join(m for l, m in rep.lines if l == "WARN"))
        self.set_config(roles={"implementer": {"harness": "Fake", "model": "m-fake", "effort": "high",
                                               "hard": {"model": "m-hard", "effort": "xhigh",
                                                        "model_args": ["-m", "m-hard#xhigh"]}}})
        rep = setup.Report()
        setup.check_roles(self.proj, rep)
        self.assertEqual(rep.lines, [], "a proper hard role is quiet")


class SmokeExtras(SmokeBase):
    def enable(self, *names, roles=None):
        for n in names:
            r = self.py("extras", "enable", n, *(["--roles", roles] if roles else []))
            self.assertEqual(r.returncode, 0, r.stderr)

    def mcp(self, *servers, harness="claude"):
        if harness == "claude":
            (self.proj / ".mcp.json").write_text(json.dumps({"mcpServers": {s: {"command": "x"} for s in servers}}))
        else:
            (self.proj / "opencode.json").write_text(json.dumps({"mcp": {"servers": {s: {"type": "local"} for s in servers}}}))

    def test_every_enabled_extra_is_checked_even_if_installed(self):
        self.enable("Serena", "RTK", "Context7")
        self.mcp("serena", "context7")
        # Rename the harness so project-scope config is looked up in .mcp.json, as for Claude Code.
        self.set_config(harness_commands={"Claude Code": [sys.executable, str(self.harness), "{prompt}"]})
        r = self.py("smoke", "--harness", "Claude Code", "--timeout", "60")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for name in ("extra Serena binary", "extra Serena project config", "extra Serena tool call",
                     "extra RTK binary", "extra RTK evidence", "extra Context7 project config", "extra Context7 tool call"):
            self.assertEqual(self.level(r, name + ":"), "OK", name)

    def test_prompt_asks_for_a_tool_call_per_mcp_extra_only(self):
        self.enable("Serena", "RTK")
        self.enable("DeepWiki", roles="implementer")      # DeepWiki is the orchestrator's by default; smoke runs as the implementer
        self.smoke()
        prompt = (self.proj / ".work/smoke/fake/prompt.md").read_text()
        self.assertIn("Call one Serena tool", prompt)
        self.assertIn("Call one DeepWiki tool", prompt)
        self.assertNotIn("Call one RTK", prompt)
        self.assertIn("SMOKE-VERIFY", prompt)

    def test_extra_whose_tool_fails(self):
        self.enable("Serena")
        r = self.smoke(mode="extrafail")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.level(r, "extra Serena tool call:"), "FAIL")

    def test_extra_with_no_answer_at_all(self):
        self.enable("DeepWiki", roles="implementer")
        self.set_config(harness_commands={"Fake": [sys.executable, str(self.harness), "{prompt}"]})
        # remove the tool-call step from what the fake sees by making it a dud for extras only
        r = self.smoke(mode="extrafail")
        self.assertIn("no such tool", r.stdout)

    def test_extra_not_enabled_in_project_scope_config(self):
        self.enable("Serena")
        self.set_config(harness_commands={"Claude Code": [sys.executable, str(self.harness), "{prompt}"]})
        r = self.py("smoke", "--harness", "Claude Code", "--timeout", "60")
        self.assertEqual(self.level(r, "extra Serena project config:"), "FAIL")
        self.assertEqual(r.returncode, 1)

    def test_opencode_project_config_location(self):
        self.enable("Serena")
        self.mcp("serena", harness="opencode")
        self.set_config(harness_commands={"OpenCode": [sys.executable, str(self.harness), "{prompt}"]})
        r = self.py("smoke", "--harness", "OpenCode", "--timeout", "60")
        self.assertEqual(self.level(r, "extra Serena project config:"), "OK")

    def test_unknown_harness_config_location_is_a_warning_not_a_pass(self):
        self.enable("Serena")
        r = self.smoke()
        self.assertEqual(self.level(r, "extra Serena project config:"), "WARN")

    def test_extra_binary_missing(self):
        self.enable("Serena")
        (self.bin / "serena").unlink()
        try:
            r = self.smoke(extra_env={"PATH": str(self.bin) + os.pathsep + "/usr/bin" + os.pathsep + "/bin"})
            self.assertEqual(self.level(r, "extra Serena binary:"), "FAIL")
        finally:
            f = self.bin / "serena"
            f.write_text(FAKE_TOOL)
            f.chmod(f.stat().st_mode | stat.S_IXUSR)

    def test_rtk_filtering_the_verify_evidence_fails(self):
        self.enable("RTK")
        r = self.smoke(mode="rtkfilter")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.level(r, "extra RTK evidence:"), "FAIL")

    def test_rtk_evidence_unfiltered_passes(self):
        self.enable("RTK")
        r = self.smoke()
        self.assertEqual(self.level(r, "extra RTK evidence:"), "OK")

    def test_extras_enable_writes_project_scope_files_only(self):
        r = self.py("extras", "enable", "Context7")
        self.assertIn("never install globally", r.stdout)
        cfg = json.loads((self.proj / "docs/agents/project.json").read_text())
        self.assertEqual(cfg["extras"], {"Context7": ["orchestrator", "implementer"]})
        md = (self.proj / "docs/agents/project.md").read_text()
        self.assertIn(f"- Context7 [orchestrator]: {C7_ORCH}", md)
        self.assertIn(f"- Context7 [implementer]: {C7_IMPL}", md)
        self.assertFalse((Path.home() / ".mcp.json").exists() and (self.proj / ".mcp.json").exists())

    def test_extras_enable_with_roles_and_disable(self):
        self.py("extras", "enable", "Serena", "--roles", "implementer")
        md = (self.proj / "docs/agents/project.md").read_text()
        self.assertIn(f"- Serena [implementer]: {SERENA}", md)
        self.assertNotIn("reviewer]", md.split("## Extras")[1].split("## Smoke")[0])
        self.py("extras", "disable", "Serena")
        self.assertEqual(setup.parse_extras((self.proj / "docs/agents/project.md").read_text()), [])
        self.assertEqual(json.loads((self.proj / "docs/agents/project.json").read_text())["extras"], {})

    def test_unknown_extra_refused(self):
        self.assertNotEqual(self.py("extras", "enable", "Nope").returncode, 0)

    def test_check_flags_an_enabled_extra_missing_from_project_md(self):
        self.set_config(extras={"Serena": ["implementer"]})
        rep = setup.Report()
        setup.check_extras(self.proj, rep)
        self.assertTrue(any("missing from project.md Extras" in m for l, m in rep.lines))
        self.enable("Serena")
        rep = setup.Report()
        setup.check_extras(self.proj, rep)
        self.assertTrue(any("listed in project.md Extras" in m for l, m in rep.lines))

    def test_context7_key_checked_by_name_never_by_value(self):
        self.set_config(extras={"Context7": ["orchestrator"]})
        rep = setup.Report()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(setup.CONTEXT7_ENV, None)
            setup.check_extras(self.proj, rep)
        self.assertTrue(any(l == "WARN" and setup.CONTEXT7_ENV in m for l, m in rep.lines))
        rep = setup.Report()
        with mock.patch.dict(os.environ, {setup.CONTEXT7_ENV: "ctx7sk-super-secret-value"}):
            setup.check_extras(self.proj, rep)
        text = "\n".join(m for _, m in rep.lines)
        self.assertIn("is set", text)
        self.assertNotIn("super-secret-value", text)

    def test_quick_check_reports_the_role_table_after_the_contract_line(self):
        quick = self.py("check", "--quick")
        lines = quick.stdout.splitlines()
        contract = next(l for l in lines if l.startswith("[agents] Contract"))
        roles = next(l for l in lines if l.startswith("[agents] Roles:"))
        self.assertEqual(roles, "[agents] Roles: not set; run the setup session")
        self.assertLess(lines.index(contract), lines.index(roles), "one line right after the contract line")
        self.set_config(roles={
            "orchestrator": {"harness": "Claude Code", "model": "Opus 5.5", "effort": "default"},
            "implementer": {"harness": "Fake", "model": "m-fake", "effort": "high"},
            "reviewer": {"harness": "Claude Code", "model": "opus", "effort": "high"}})
        quick = self.py("check", "--quick")
        self.assertIn("[agents] Roles: orchestrator Opus 5.5 (effort default, Claude Code); "
                      "implementer m-fake (effort high, Fake); reviewer opus (effort high, Claude Code)",
                      quick.stdout)

    def test_check_warns_about_an_unusable_role_table(self):
        self.set_config(roles={
            "orchestrator": {"model": "Opus 5.5"},
            "implementer": {"harness": "Other", "model": "m", "effort": "high",
                            "agent_file": ".claude/agents/bt-implementer.md"},
            "reviewer": "not-an-object"})
        rep = setup.Report()
        setup.check_roles(self.proj, rep)
        text = "\n".join(m for l, m in rep.lines if l == "WARN")
        for want in ("roles.orchestrator needs effort", "roles.reviewer must be an object",
                     "roles.implementer.agent_file '.claude/agents/bt-implementer.md' doesn't exist",
                     "roles.implementer.harness 'Other' isn't a key of harness_commands"):
            with self.subTest(want=want):
                self.assertIn(want, text)
        self.set_config(roles={"implementer": {"harness": "Fake", "model": "m", "effort": "high"}})
        rep = setup.Report()
        setup.check_roles(self.proj, rep)
        self.assertEqual(rep.lines, [], "a usable table is quiet")

    def test_check_warns_when_both_roles_share_an_unlisted_harness(self):
        self.set_config(roles={
            "orchestrator": {"harness": "Shared", "model": "o", "effort": "default"},
            "implementer": {"harness": "Shared", "model": "m", "effort": "high"}})
        rep = setup.Report()
        setup.check_roles(self.proj, rep)
        self.assertIn("roles.implementer.harness 'Shared' isn't a key of harness_commands",
                      "\n".join(m for l, m in rep.lines if l == "WARN"))

    def test_check_warns_when_model_args_is_not_a_list_of_strings(self):
        for bad in ("-m m-fake", ["-m", 3], {"m": "fake"}):
            with self.subTest(bad=bad):
                self.set_config(roles={"implementer": {
                    "harness": "Fake", "model": "m-fake", "effort": "high", "model_args": bad}})
                rep = setup.Report()
                setup.check_roles(self.proj, rep)
                self.assertIn("roles.implementer.model_args must be a list of strings",
                              "\n".join(m for l, m in rep.lines if l == "WARN"))
        self.set_config(roles={"implementer": {
            "harness": "Fake", "model": "m-fake", "effort": "high", "model_args": ["-m", "m-fake"]}})
        rep = setup.Report()
        setup.check_roles(self.proj, rep)
        self.assertEqual(rep.lines, [], "a proper list is quiet")

    def test_check_reports_a_missing_headless_binary(self):
        self.set_config(harness_commands={"Ghost": ["definitely-not-a-binary-xyz", "{prompt}"]})
        quick = self.py("check", "--quick")
        self.assertNotIn("headless binary", quick.stdout, "the session-start check leaves it out")
        full = self.py("check")
        self.assertIn("Ghost: headless binary definitely-not-a-binary-xyz not found", full.stdout)

    def test_quick_check_leaves_out_extras_noise(self):
        self.set_config(extras={"Context7": ["orchestrator"]})
        env = {k: v for k, v in os.environ.items() if k != setup.CONTEXT7_ENV}
        quick = self.py("check", "--quick", extra_env=env)
        self.assertNotIn("Context7", quick.stdout)
        full = self.py("check")
        self.assertIn("Context7", full.stdout)

    def test_headless_binary_must_resolve(self):
        self.set_config(harness_commands={"Ghost": ["definitely-not-a-binary-xyz", "{prompt}"], "Fake": [sys.executable, "{prompt}"]})
        rep = setup.Report()
        setup.check_harness_commands(self.proj, rep)
        got = {m.split(":")[0]: l for l, m in rep.lines}
        self.assertEqual(got["Ghost"], "FAIL")
        self.assertEqual(got["Fake"], "OK")
        self.assertIn("VS Code", [m for l, m in rep.lines if m.startswith("Ghost")][0])


# ---------------------------------------------------------------- docs: bt-work row, report, README, profiles

class Docs(unittest.TestCase):
    def test_bt_work_session_start_points_at_extras(self):
        text = (TPL / "skills/bt-work/SKILL.md").read_text()
        block = " ".join(text.split("## Session start", 1)[1].split("| Situation", 1)[0].split())
        self.assertIn("setup.py check --quick", block)
        self.assertIn("Extras", block)
        self.assertIn("docs/agents/project.md", block)
        self.assertIn("your role", block)

    def test_setup_report_ends_with_open_a_fresh_session(self):
        report = (TPL / "docs/agents/templates/report.md").read_text()
        section = report[report.index("## Setup report"):]
        self.assertIn("open a fresh interactive session as orchestrator:", section)
        for field in ("**Harnesses:**", "**Extras:**"):
            self.assertIn(field, section)
        self.assertGreater(section.index("**Next:**"), section.index("**Needs you:**"), "the launch line comes last")
        readme = (MASTER / "README.md").read_text()
        self.assertIn('"open a fresh session as orchestrator: <launch line>"', " ".join(readme.split()))

    def test_readme_setup_is_a_throwaway_session_then_a_fresh_orchestrator(self):
        readme = (MASTER / "README.md").read_text()
        on = readme[readme.index("## What setup does"):readme.index("## The loop")]
        self.assertIn("setup session", on)
        self.assertIn("throwaway", on)
        self.assertIn("fresh session as orchestrator", " ".join(on.split()))
        maint = (MASTER / "MAINTAINING.md").read_text()
        sec = maint[maint.index("## Setting up a project"):maint.index("## What's in a project")]
        self.assertIn("skills/bt-setup/SKILL.md", sec)
        self.assertNotIn("1. **Survey", sec, "the procedure now lives in the skill")

    def test_readme_stale_bits_are_fixed(self):
        readme = (MASTER / "README.md").read_text()
        self.assertIn("## Known limits\n", readme)
        self.assertNotIn("Known limits (as of", readme)
        self.assertNotIn("fixed in contract 3.1 and 4.0", readme)
        self.assertEqual(readme.count("ticket.py --dry-run"), 1)
        self.assertNotIn('AGENT_SIGNATURE="orchestrator ·', readme, "signatures are role-only")
        self.assertIn("AGENT_SIGNATURE=orchestrator claude", readme)
        on = readme[readme.index("## What setup does"):readme.index("## The loop")]
        self.assertEqual(" ".join(on.split()).count("In an existing repo"), 1, "the wording appears once")
        maint = (MASTER / "MAINTAINING.md").read_text()
        self.assertIn("Baton calls no outside skills", " ".join(maint.split()))
        self.assertIn("bt-wait-what", maint)

    def test_project_json_template_keys(self):
        cfg = json.loads((TPL / "docs/agents/project.json").read_text())
        self.assertEqual(cfg["harness_commands"], {})
        self.assertEqual(cfg["extras"], {})

    def test_project_md_template_sections(self):
        md = (TPL / "docs/agents/project.md").read_text()
        for h in ("## Extras", "## Smoke test results"):
            self.assertIn(h, md)
        self.assertLess(md.index("## Extras"), md.index("## Project-specific rules"))


PROFILES = sorted(p for p in (MASTER / "harnesses").glob("*.md") if p.name != "README.md")
SECTIONS = ["Launch (interactive)", "Headless command", "Model and effort", "Sub-agent definitions",
            "Permission allowlist", "Guard on PATH", "Signature", "Exit codes", "Logs",
            "Project-scope config", "Extras"]
EXTRA_FIELDS = ["what", "roles", "install", "verify", "needs", "session-start", "project-scope"]
EXTRA_NAMES = ["RTK", "Serena", "Context7", "DeepWiki", "Playwright"]


class Profiles(unittest.TestCase):
    def test_profiles_exist(self):
        self.assertEqual([p.name for p in PROFILES], ["claude-code.md", "opencode.md"])

    def test_required_sections(self):
        for p in PROFILES:
            text = p.read_text()
            for s in SECTIONS:
                with self.subTest(profile=p.name, section=s):
                    self.assertRegex(text, rf"(?m)^## {re.escape(s)}\s*$")

    def test_each_extra_has_every_field(self):
        for p in PROFILES:
            text = p.read_text()
            extras = text[text.index("\n## Extras"):]
            for name in EXTRA_NAMES:
                m = re.search(rf"(?m)^### {name}\s*$(.*?)(?=^##|\Z)", extras, re.S)
                self.assertTrue(m, f"{p.name}: extra {name}")
                for f in EXTRA_FIELDS:
                    with self.subTest(profile=p.name, extra=name, field=f):
                        self.assertRegex(m.group(1), rf"(?m)^- {f}(?: \([a-z]+\))?:")

    def test_headless_command_records_a_placeholder_and_a_narrow_allowlist(self):
        for p in PROFILES:
            text = p.read_text()
            self.assertIn("{prompt}", text)
            self.assertIn("ticket.py", text)
            self.assertIn("git", text)
            self.assertNotIn("--dangerously-skip-permissions\"", text)
            self.assertRegex(text, r"(?i)never blanket|do not use|blanket")

    def test_unverified_facts_are_marked(self):
        for p in PROFILES:
            self.assertIn("[unverified", p.read_text())
            self.assertIn("[verified", p.read_text())

    def test_opencode_model_effort_and_subagent_facts_are_verified(self):
        text = (MASTER / "harnesses/opencode.md").read_text()
        flat = " ".join(text.split())
        sec = text[text.index("## Model and effort"):text.index("## Permission allowlist")]
        for want in ("--model provider/model#variant", "`-m`", "no separate effort flag",
                     "`opencode api model.list`", "only `none` and `high`",
                     '"Variant unavailable for <model>: <v>"', "--format json",
                     "opencode session export <sessionID>", '`.info.model` → `{"id":…,"providerID":…,"variant":…}`',
                     "`opencode debug agents`", "`default`"):
            with self.subTest(want=want):
                self.assertIn(want, " ".join(sec.split()))
        self.assertGreaterEqual(sec.count("[verified: hy4-flash-free trial, 2026-11-21]"), 4)
        sub = text[text.index("## Sub-agent definitions"):text.index("## Permission allowlist")]
        self.assertGreaterEqual(sub.count("[verified: hy4-flash-free trial, 2026-11-21]"), 2)
        for want in (".opencode/agents/<name>.md", "~/.config/opencode/agents/",
                     "model: provider/model#variant", "mode: subagent", "agent.<name>.model",
                     "`bt-work`"):
            with self.subTest(want=want):
                self.assertIn(want, " ".join(sub.split()))
        perm = text[text.index("## Permission allowlist"):text.index("## Guard on PATH")]
        for want in ("{action, resource, effect}", "--auto",
                     "[verified: hy4-flash-free trial, 2026-11-21]"):
            self.assertIn(want, perm)
        self.assertIn("verified: hy4-flash-free trial, 2026-11-21", flat)

    def test_claude_code_model_effort_and_subagent_facts_are_unverified(self):
        text = (MASTER / "harnesses/claude-code.md").read_text()
        mod = text[text.index("## Model and effort"):text.index("## Sub-agent definitions")]
        for want in ("--model <model>", "--effort low|medium|high|xhigh|max", "depends on the model",
                     "CLAUDE_CODE_EFFORT_LEVEL", "overrides every effort setting", "checks that it is unset",
                     "`default`", "[unverified]"):
            with self.subTest(want=want):
                self.assertIn(want, " ".join(mod.split()))
        sub = text[text.index("## Sub-agent definitions"):text.index("## Permission allowlist")]
        for want in (".claude/agents/<name>.md", "model:", "effort:", "`bt-work`", "[unverified]"):
            with self.subTest(want=want):
                self.assertIn(want, " ".join(sub.split()))

    def test_profile_index_names_the_new_required_sections(self):
        text = (MASTER / "harnesses/README.md").read_text()
        for s in ("Model and effort", "Sub-agent definitions"):
            self.assertIn(s, text)

    def test_claude_code_hook_dependent_items_are_unavailable(self):
        text = (MASTER / "harnesses/claude-code.md").read_text()
        rtk = re.search(r"(?m)^### RTK\s*$(.*?)(?=^###|\Z)", text, re.S).group(1)
        self.assertIn("needs a hook", rtk)
        self.assertRegex(rtk, r"(?m)^- needs: a hook\..*managed-only")
        self.assertRegex(rtk, r"(?m)^- project-scope: .*managed-only")
        self.assertIn("managed hooks", text)
        self.assertNotIn("unavailable here", text)
        self.assertNotIn("Owner's install", text)
        self.assertIn("CLAUDE_ENV_FILE", text)

    def test_opencode_rtk_uses_the_plugin_and_global_commands_are_not_used(self):
        text = (MASTER / "harnesses/opencode.md").read_text()
        self.assertIn("rtk init --opencode", text)
        self.assertIn("plugin add", text)
        self.assertIn("global", text)

    def test_session_start_lines_match_the_approved_table(self):
        for p in PROFILES:
            text = p.read_text()
            for line in (SERENA, C7_ORCH, C7_IMPL, DEEPWIKI):
                with self.subTest(profile=p.name, line=line[:30]):
                    self.assertIn(f'"{line}"', text)
            rtk = re.search(r"(?m)^### RTK\s*$(.*?)(?=^###|\Z)", text, re.S).group(1)
            self.assertRegex(rtk, r"(?m)^- session-start: none")

    def test_context7_key_is_never_a_value(self):
        for p in PROFILES:
            text = p.read_text()
            self.assertIn("CONTEXT7_API_KEY", text)
            self.assertNotRegex(text, r"ctx7sk-[A-Za-z0-9]")

    def test_new_harness_procedure(self):
        text = (MASTER / "harnesses/README.md").read_text()
        for step in ("**Research.**", "**Smoke-test.**", "**Write the profile**", "**Contribute it back**"):
            self.assertIn(step, text)
        self.assertLess(text.index("**Research.**"), text.index("**Smoke-test.**"))
        self.assertLess(text.index("**Smoke-test.**"), text.index("**Write the profile**"))
        self.assertLess(text.index("**Write the profile**"), text.index("**Contribute it back**"))



class Survey(unittest.TestCase):
    """setup.py survey against a fake PATH, HOME and os-release; nothing real is touched or installed."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.rel = self.tmp / "os-release"
        self.rel.write_text('ID=alpine\nPRETTY_NAME="Alpine Linux"\n')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def tool(self, name, body="#!/bin/sh\nexit 0\n"):
        f = self.bin / name
        f.write_text(body)
        f.chmod(0o755)
        return f

    def survey(self, **env):
        e = {"PATH": str(self.bin), "HOME": str(self.home), **env}
        r = subprocess.run([sys.executable, str(TPL / "tools/agents/setup.py"), "survey", "--os-release", str(self.rel)],
                           env=e, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return {m.group(2): (m.group(1), m.group(3)) for l in r.stdout.splitlines()
                if (m := re.match(r"\s+(OK|MISSING|WARN)\s+(.*?): (.*)$", l))}, r.stdout

    def test_an_empty_machine_is_missing_the_core_with_apk_hints_and_nothing_is_installed(self):
        got, out = self.survey()
        self.assertEqual(got["git"][0], "MISSING")
        self.assertIn("apk add git", got["git"][1])
        self.assertEqual(got["gh"][0], "MISSING")
        self.assertEqual(got["opencode"][0], "MISSING")
        self.assertEqual(got["claude (Claude Code)"][0], "MISSING")
        self.assertEqual(got["Playwright extra (node and npx)"][0], "MISSING")
        self.assertIn("nothing was installed", out)
        self.assertEqual(list(self.bin.iterdir()), [])

    def test_hints_name_the_platform_package_manager(self):
        self.rel.write_text("ID=ubuntu\nID_LIKE=debian\n")
        got, _ = self.survey()
        self.assertIn("apt install git", got["git"][1])

    def test_gh_login_is_checked(self):
        self.tool("gh", "#!/bin/sh\nexit 1\n")
        self.assertEqual(self.survey()[0]["gh"][0], "WARN")
        self.tool("gh", "#!/bin/sh\nexit 0\n")
        self.assertEqual(self.survey()[0]["gh"][0], "OK")

    def test_the_newest_bundled_claude_is_the_one_reported(self):
        for v in ("2.1.99", "2.1.330", "2.0.5"):
            c = self.home / f".vscode-server/extensions/anthropic.claude-code-{v}-linux-x64/resources/native-binary/claude"
            c.parent.mkdir(parents=True)
            c.write_text("")
        got, _ = self.survey()
        self.assertIn("claude-code-2.1.330-", got["claude (Claude Code)"][1])

    def test_the_vscode_bundled_claude_counts_and_an_opencode_wrapper_is_noted(self):
        c = self.home / ".vscode-server/extensions/anthropic.claude-code-9.9-x/resources/native-binary/claude"
        c.parent.mkdir(parents=True)
        c.write_text("")
        self.tool("opencode")
        self.tool("opencode-bin")
        got, _ = self.survey()
        self.assertEqual(got["claude (Claude Code)"][0], "OK")
        self.assertIn("wrapper", got["opencode"][1])

    def test_extras_needs(self):
        got, _ = self.survey()
        self.assertEqual(got["RTK extra (rtk)"][0], "MISSING")
        self.assertEqual(got["Serena extra (serena or uv/uvx)"][0], "MISSING")
        self.assertEqual(got["DeepWiki extra"][0], "OK")
        self.assertEqual(got["Context7 extra (CONTEXT7_API_KEY)"][0], "WARN")
        for n in ("rtk", "uvx"):
            self.tool(n)
        got, out = self.survey(CONTEXT7_API_KEY="s3cret-value")
        self.assertEqual(got["RTK extra (rtk)"][0], "OK")
        self.assertEqual(got["Serena extra (serena or uv/uvx)"][0], "OK")
        self.assertEqual(got["Context7 extra (CONTEXT7_API_KEY)"], ("OK", "is set"))
        self.assertNotIn("s3cret-value", out)

    def test_playwright_on_musl_needs_a_system_chromium_and_names_its_path(self):
        self.tool("node")
        self.tool("npx")
        got, _ = self.survey()
        self.assertEqual(got["libc"][0], "OK")
        self.assertIn("musl", got["libc"][1])
        self.assertEqual(got["Playwright extra (browser)"][0], "MISSING")
        self.assertIn("apk add chromium", got["Playwright extra (browser)"][1])
        self.tool("chromium")
        got, _ = self.survey()
        self.assertEqual(got["Playwright extra (browser)"][0], "OK")
        self.assertIn(f"--executable-path {self.bin / 'chromium'} --headless --no-sandbox", got["Playwright extra (browser)"][1])

    def test_playwright_on_glibc_counts_its_cache_or_a_system_chrome(self):
        self.rel.write_text("ID=debian\n")
        self.assertIn("glibc", self.survey()[0]["libc"][1])
        self.assertEqual(self.survey()[0]["Playwright extra (browser)"][0], "MISSING")
        (self.home / ".cache/ms-playwright/chromium-1234").mkdir(parents=True)
        self.assertEqual(self.survey()[0]["Playwright extra (browser)"][0], "OK")
        shutil.rmtree(self.home / ".cache")
        self.tool("google-chrome")
        self.assertEqual(self.survey()[0]["Playwright extra (browser)"][0], "OK")

    def test_the_docs_tell_the_setup_session_to_survey_first(self):
        skill = SKILL.read_text()
        self.assertIn("`python3 <path-to-baton>/template/tools/agents/setup.py survey`", skill)
        self.assertLess(skill.index("survey"), skill.index("## 2."))
        self.assertIn("**Machine:**", (TPL / "docs/agents/templates/report.md").read_text())


class InstallRoutes(unittest.TestCase):
    """Setup is one skill under skills/, reachable by the skills CLI or by naming the file."""

    def test_the_repo_has_one_top_level_skill_and_no_setup_folder(self):
        self.assertEqual(sorted(p.name for p in (MASTER / "skills").iterdir()), ["bt-setup"])
        self.assertFalse((MASTER / "setup").exists())

    def test_readme_install_lines_name_both_routes(self):
        readme = (MASTER / "README.md").read_text()
        on = " ".join(readme[readme.index("## Install"):readme.index("## What setup does")].split())
        self.assertIn("npx skills add Recoilx2/baton --skill bt-setup -g", on)
        self.assertIn("Read <path-to-baton>/skills/bt-setup/SKILL.md and set this project up.", on)
        for tool in ("`/bt-setup`", "`$bt-setup`", "OpenCode", "Gemini"):
            self.assertIn(tool, on)

    def test_baton_home_is_a_script_run_before_the_survey(self):
        text = SKILL.read_text()
        home = text[text.index("## Baton home"):text.index("## 1.")]
        flat = " ".join(home.split())
        self.assertIn("home.py", flat)
        self.assertIn("python3 <the folder this SKILL.md is in>/home.py", flat)
        self.assertIn("${CLAUDE_SKILL_DIR}", flat)
        self.assertIn("<path-to-baton>", flat)
        self.assertIn("setup.py sync --master <path-to-baton>", flat)
        self.assertIn("steps 2 and 4 to 6", flat)       # a re-run can still change the lineup
        self.assertNotIn("pull --ff-only", flat)
        self.assertTrue((MASTER / "skills/bt-setup/home.py").is_file())


class SetupSkill(unittest.TestCase):
    """The setup procedure moved out of README into a skill any CLI's agent can read."""
    @classmethod
    def setUpClass(cls):
        cls.text = SKILL.read_text()
        cls.flat = " ".join(cls.text.split()).lower()

    def test_frontmatter_names_the_skill_and_when_to_use_it(self):
        head = self.text.split("---", 2)[1].lower()
        self.assertRegex(head, r"(?m)^name: bt-setup\s*$")
        self.assertIn("description:", head)
        for want in ("set baton up", "harness lineup changes"):
            self.assertIn(want, head)

    def test_any_cli_can_read_it_in_a_throwaway_session(self):
        self.assertIn("throwaway", self.flat)
        self.assertIn("any coding cli", self.flat)
        self.assertIn("any agent can read a file", self.flat)
        self.assertIn("sign as orchestrator, but don't act as one", self.flat)

    def test_steps_are_numbered_with_the_survey_first(self):
        self.assertEqual(re.findall(r"(?m)^## (\d+)\.", self.text), [str(i) for i in range(1, 8)])
        self.assertLess(self.text.index("## 1. Survey the machine"), self.text.index("## 2."))

    def test_one_round_of_questions_with_recommendations(self):
        sec = self.text[self.text.index("## 2."):self.text.index("## 3.")]
        flat = " ".join(sec.split()).lower()
        self.assertIn("one round of questions", flat)
        self.assertIn("each question with a recommended answer", flat)
        for want in ("verify command", "notifications", "one session with sub-agents",
                     "separate implementer harness", "same cli as the orchestrator",
                     "orchestrator, implementer and reviewer", "harness, model and effort",
                     "strong model for orchestrator and reviewer", "high effort for the implementer",
                     "`default` is fine", "extras"):
            with self.subTest(want=want):
                self.assertIn(want, flat)

    def test_proof_covers_every_harness_fact(self):
        sec = self.text[self.text.index("## 4."):self.text.index("## 5.")]
        flat = " ".join(sec.split()).lower()
        for want in ("headless launch", "exact argv words that choose a model", "effort",
                     "sub-agents", "agent definition files", "model that ran", "guard",
                     "`gh` and `git` shims", "allowlist", "never blanket auto-approve",
                     "agent_signature", "logs", "`--help`", "docs on disk or online",
                     "real trivial runs", "[verified: <command>]", "[unverified]",
                     "harnesses/<name>.md", "head start, not a requirement",
                     "write a new or updated profile back"):
            with self.subTest(want=want):
                self.assertIn(want, flat)

    def test_install_step_keeps_existing_migration_files(self):
        sec = self.text[self.text.index("## 3."):self.text.index("## 4.")]
        flat = " ".join(sec.split()).lower()
        for want in ("migration files", "don't overwrite them", ".work/migration.md", "cleanup ticket breakdown"):
            with self.subTest(want=want):
                self.assertIn(want, flat)

    def test_record_step_covers_roles_model_args_agent_files_and_proof(self):
        sec = self.text[self.text.index("## 5."):self.text.index("## 6.")]
        flat = " ".join(sec.split()).lower()
        for want in ("project.json` `roles`", "`harness`, `model` and `effort`", "`model_args`",
                     "`agent_file`", "agent definition files", "`bt-work`",
                     "`harness_commands[<harness>]`", "`{prompt}`", "`{model_args}`",
                     "harness locations", "`model proof`", "`notify_command`"):
            with self.subTest(want=want):
                self.assertIn(want, flat)

    def test_smoke_labels_small_fixes_extras_and_commit(self):
        sec = self.text[self.text.index("## 6."):self.text.index("## 7.")]
        flat = " ".join(sec.split()).lower()
        for want in ("setup.py smoke --harness <h> --role <role>", "check --fix", "small fixes",
                     "small_fixes_spec", "extras enable", "project-scope config only",
                     "nothing goes global without the owner's ok", "setup/baton",
                     "first commit on `main`"):
            with self.subTest(want=want):
                self.assertIn(want, flat)

    def test_the_setup_pr_is_opened_from_its_template_in_step_7_and_the_marker_is_pushed_after_it(self):
        step7 = " ".join(self.text[self.text.index("## 7."):].split())
        self.assertIn("setup-pr.md", step7)
        self.assertLess(step7.index("Open the setup PR"), step7.index("set `setup_complete`"))
        self.assertIn("(the PR picks it up)", step7)

    def test_existing_projects_are_asked_about_other_tools(self):
        flat = " ".join(self.text.split())
        self.assertIn("For an existing project (`setup_mode` existing), ask whether agents must run or test with any "
                      "other tool, engine, testing setup or service, so setup adds it to the allowlist and verify "
                      "command; none is a fine answer.", flat)

    def test_report_states_each_role_and_ends_with_the_launch_line(self):
        sec = self.text[self.text.index("## 7."):]
        flat = " ".join(sec.split()).lower()
        for want in ("report.md", "harness, model and effort", "proved or could not prove",
                     "setup/sync-<version>", "spec/*", "batch/*", "don't carry on as orchestrator"):
            with self.subTest(want=want):
                self.assertIn(want, flat)
        self.assertIn("merge the setup pr first, then in the fresh session opened by the line below, type "
                      "`/bt-think <your idea>`; the readme's flow covers the rest.", flat)
        last = [l for l in self.text.splitlines() if l.strip()][-1]
        self.assertEqual(last, "open a fresh interactive session as orchestrator: AGENT_SIGNATURE=orchestrator "
                               "PATH=\"<guard dir>:$PATH\" <interactive launch line>")

    def test_skill_proves_the_interactive_launch_and_new_repo_order(self):
        flat = " ".join(self.text.split()).lower()
        for want in ("interactive launch", "guard first on path", "gh auth status",
                     "an `origin` remote", "stop and tell the owner exactly which is missing",
                     "commit the install and the records from step 5 and step 6's smoke runs on `main` and push it, before running",
                     "setup/small-fixes", "before the report",
                     "no sub-agent definition files", "leave `agent_file` unset"):
            with self.subTest(want=want):
                self.assertIn(want, flat)
        project = (TPL / "docs/agents/project.md").read_text()
        self.assertIn("## Model proof", project)
        self.assertIn("leave `agent_file` unset", project)

    def test_verify_chains_the_projects_tools_and_seeds_standards(self):
        sec = " ".join(self.text[self.text.index("## 2."):self.text.index("## 3.")].split()).lower()
        for want in ("linters, type checker and tests", "config files", "ruff check . && mypy . && pytest",
                     "not tests alone", "seed `coding_standards.md`", "short list", "owner's ok"):
            with self.subTest(want=want):
                self.assertIn(want, sec)

    def test_step_6_offers_ci_and_names_the_write_command(self):
        sec = " ".join(self.text[self.text.index("## 6."):self.text.index("## 7.")].split()).lower()
        for want in ("offer ci to the owner", "recommended", "pull_request", "independent proof",
                     "setup.py ci --write", "--setup-step", "actions/setup-python", "commit the workflow"):
            with self.subTest(want=want):
                self.assertIn(want, sec)

    def test_refusal_rule_is_stated_once_near_the_top(self):
        flat = " ".join(self.text.split())
        rule = "never change its permission rules or settings to get that command through, and never run it another way"
        self.assertEqual(flat.count(rule), 1)
        self.assertLess(flat.index(rule), flat.index("## Baton home"))
        self.assertIn("Give the owner the exact command and why", flat)
        self.assertNotIn("note it for the report and carry on", flat)

    def test_setup_prs_are_signed_orchestrator_and_linted(self):
        for phrase in ("Setup runs as the orchestrator role.",
                       "python3 tools/agents/ticket.py lint pr <file> --head setup/<branch>`, fixing and re-running until it passes",
                       "end it with `— orchestrator` as the last line, after any other footer"):
            self.assertEqual(" ".join(self.text.split()).count(phrase), 1, phrase)

    def test_baton_home_follows_the_skill_it_names(self):
        self.assertIn("if it says this skill differs from baton's, read and follow the skill.md it names instead",
                      self.flat)

    def test_record_step_keeps_the_agent_file_format_and_empty_notify_command(self):
        sec = " ".join(self.text[self.text.index("## 5."):self.text.index("## 6.")].split()).lower()
        for want in ("agent definition files in the harness's own format", "`notify_command` (empty means none)"):
            with self.subTest(want=want):
                self.assertIn(want, sec)

    def test_install_step_says_what_each_record_holds_and_what_is_gitignored(self):
        sec = " ".join(self.text[self.text.index("## 3."):self.text.index("## 4.")].split()).lower()
        for want in ("records the contract version and master commit in `docs/agents/.contract-manifest.json`",
                     "`main_branch` (origin's default branch) and `setup_mode` in `project.json`",
                     "creates and gitignores `.work/`", "creates the worktree folder (not gitignored)"):
            with self.subTest(want=want):
                self.assertIn(want, sec)

    def test_allowlist_includes_the_tools_asked_about_in_step_2(self):
        sec = " ".join(self.text[self.text.index("## 4."):self.text.index("## 5.")].split()).lower()
        self.assertIn("add the project's language tooling and run command, and any tools named in step 2.", sec)

    def test_report_and_skill_end_with_the_same_two_lines(self):
        report = (TPL / "docs/agents/templates/report.md").read_text()
        skill_last = [l for l in self.text.splitlines() if l.strip()][-2:]
        section = report.split("## Setup report", 1)[1].split("## Filled example", 1)[0]
        report_last = [l for l in section.splitlines() if l.strip()][-2:]
        self.assertEqual(report_last[0], "**Next:** " + skill_last[0])
        self.assertEqual(report_last[1], skill_last[1])

    def test_skill_fits_in_one_read(self):
        # Contract 6.3 added the chained verify, standards seed and CI offer (+93 words);
        # 7.1 added the Baton home step and the update path (+122); 7.2 the refusal rule, the OpenCode ask rules and the update-path rule (+155); 7.3 the update survey (+45), its fallback line (+9).
        # 7.10 the reviewer's own harness, the deny-all and the two OpenCode smoke lines (+61).
        # 7.12 who reviews a sync PR (+13).
        self.assertLessEqual(len(self.text.split()), 2720)


if __name__ == "__main__":
    unittest.main()


class OpenCodeShellBypass(unittest.TestCase):
    """Serena's shell runs commands the shell allowlist never sees (6.4 single-session pilot: 64 of them)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root, self.home = self.tmp / "proj", self.tmp / "home"
        self.root.mkdir(), self.home.mkdir()
        self.managed = self.tmp / "managed.json"
        self.managed.write_text(json.dumps({"mcp": {"servers": {"serena": {"type": "local"}}}}))
        p = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        p.start(), self.addCleanup(p.stop)

    def run_check(self, perms, shared=None):
        asks = [{"action": "shell", "resource": r, "effect": "ask"}
                for r in ("python3 tools/agents/setup.py *", "python3 *bt-setup/home.py*")]
        allow = [{"action": "shell", "resource": "python3 tools/agents/setup.py check *", "effect": "allow"}]
        (self.root / "opencode.json").write_text(json.dumps({"permissions": perms + asks + allow if perms else perms}))
        rep = setup.Report()
        setup.check_opencode_shell_bypass(self.root, rep, [self.managed] if shared is None else shared)
        return rep.lines

    DENY = {"action": "shell", "resource": "*", "effect": "deny"}

    def test_allowlist_with_managed_serena_and_no_deny_fails(self):
        lines = self.run_check([self.DENY])
        self.assertEqual(lines[0][0], "FAIL")
        self.assertIn('"serena_*"', lines[0][1])

    def test_serena_deny_passes(self):
        lines = self.run_check([self.DENY, {"action": "serena_*", "resource": "*", "effect": "deny"}])
        self.assertEqual([l[0] for l in lines], ["OK"])

    def test_quiet_without_an_allowlist_or_without_serena(self):
        self.assertEqual(self.run_check([]), [])
        self.assertEqual(self.run_check([self.DENY], shared=[]), [])

    def test_serena_in_the_global_config_counts(self):
        (self.home / ".config/opencode").mkdir(parents=True)
        (self.home / ".config/opencode/opencode.json").write_text(json.dumps({"mcp": {"serena": {"type": "local"}}}))
        self.assertEqual(self.run_check([self.DENY], shared=[])[0][0], "FAIL")


class OpenCodeSetupAsks(unittest.TestCase):
    """Setup is attended: a broad shell deny must leave the owner able to approve setup's commands."""

    DENY = {"action": "shell", "resource": "*", "effect": "deny"}
    SYNC, HOME, _ = setup.SETUP_SAMPLES

    @staticmethod
    def rule(res, effect):
        return {"action": "shell", "resource": res, "effect": effect}

    def run_check(self, perms):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        p = mock.patch.dict(os.environ, {"HOME": str(tmp / "home")})
        p.start(), self.addCleanup(p.stop)
        (tmp / "opencode.json").write_text(json.dumps({"permissions": perms}))
        rep = setup.Report()
        setup.check_opencode_shell_bypass(tmp, rep, [])
        return rep.lines

    CHECK = {"action": "shell", "resource": "python3 tools/agents/setup.py check *", "effect": "allow"}

    def deny_warning(self, perms):
        """Rules plus a last `check` allow, so only the deny warning can fire."""
        lines = self.run_check(perms + [self.CHECK])
        self.assertEqual(lines[0][0], "WARN")
        self.assertIn("deny setup's commands", lines[0][1])

    def test_effects(self):
        eff = setup.opencode_effect
        self.assertEqual(eff([self.DENY], self.SYNC), "deny")
        self.assertEqual(eff([], self.SYNC), "ask")
        self.assertEqual(eff([self.DENY, self.rule("python3 tools/agents/setup.py *", "ask")], self.SYNC), "ask")
        self.assertEqual(eff([self.DENY, self.rule("python3 *bt-setup/home.py*", "ask")], self.HOME), "ask")
        self.assertEqual(eff([self.rule("python3 tools/agents/setup.py *", "allow")], self.SYNC), "allow")
        self.assertEqual(eff([self.rule("git *", "allow")], "git"), "allow")
        self.assertEqual(eff([self.rule("git *", "allow")], "gitx"), "ask")

    def test_order_decides(self):
        ask = self.rule("python3 tools/agents/setup.py *", "ask")
        check = self.rule("python3 tools/agents/setup.py check *", "allow")
        cmd = "python3 tools/agents/setup.py check"
        self.assertEqual(setup.opencode_effect([self.DENY, ask, check], cmd), "allow")
        self.assertEqual(setup.opencode_effect([self.DENY, check, ask], cmd), "ask")
        self.assertEqual(setup.opencode_effect([ask, self.DENY], self.SYNC), "deny")

    def test_deny_warns_and_names_the_rules(self):
        lines = self.run_check([self.DENY, self.rule("python3 tools/agents/setup.py check *", "allow")])
        self.assertEqual(lines[0][0], "WARN")
        self.assertIn("setup.py *", lines[0][1])
        self.assertIn("bt-setup/home.py", lines[0][1])

    def test_doc_example_rules(self):
        doc = (MASTER / "harnesses/opencode.md").read_text()
        sec = doc[doc.index("## Permission allowlist"):]
        block = re.search(r"```jsonc\n(.*?)```", sec, re.S).group(1)
        rules = json.loads("\n".join(l for l in block.splitlines() if not l.lstrip().startswith("//")))["permissions"]
        eff = lambda c: setup.opencode_effect(rules, c)
        self.assertEqual(eff("python3 tools/agents/setup.py check --fix"), "allow")
        self.assertEqual(eff("python3 tools/agents/setup.py"), "ask")
        for c in setup.SETUP_SAMPLES + ["python3 /h/bt-setup/home.py --x"]:
            with self.subTest(c=c):
                self.assertEqual(eff(c), "ask")
        self.assertEqual(eff("touch x"), "deny")

    def test_any_action_deny_counts_as_a_shell_deny(self):
        self.deny_warning([{"action": "*", "resource": "*", "effect": "deny"}])

    def test_quoted_and_trailing_arg_home_forms_match_the_ask(self):
        rules = [self.DENY, self.rule("python3 *bt-setup/home.py*", "ask")]
        for c in ('python3 "/h/bt-setup/home.py"', "python3 /h/bt-setup/home.py --x"):
            self.assertEqual(setup.opencode_effect(rules, c), "ask")

    def test_sync_denied_but_home_asks_warns(self):
        self.deny_warning([self.DENY, self.rule("python3 *bt-setup/home.py*", "ask")])

    def test_only_the_quoted_home_form_denied_warns(self):
        self.deny_warning([self.DENY, self.rule("python3 tools/agents/setup.py *", "ask"),
                           self.rule("python3 /home/u/.agents/skills/bt-setup/home.py", "ask")])

    def test_check_listed_before_the_ask_rule_warns(self):
        lines = self.run_check([self.DENY, self.rule("python3 tools/agents/setup.py check *", "allow"),
                                self.rule("python3 tools/agents/setup.py *", "ask"),
                                self.rule("python3 *bt-setup/home.py*", "ask")])
        self.assertEqual(lines[0][0], "WARN")
        self.assertIn("after the setup.py * ask rule", lines[0][1])

    def test_check_never_allowed_warns(self):
        lines = self.run_check([self.DENY, self.rule("python3 tools/agents/setup.py *", "ask"),
                                self.rule("python3 *bt-setup/home.py*", "ask")])
        self.assertEqual(lines[0][0], "WARN")
        self.assertIn("do not allow `setup.py check`", lines[0][1])

    def test_unrelated_deny_does_not_warn_about_check(self):
        self.assertEqual(self.run_check([{"action": "*", "resource": "*.env", "effect": "deny"}]), [])

    def test_check_quick_is_allowed_by_the_doc_example(self):
        doc = (MASTER / "harnesses/opencode.md").read_text()
        block = re.search(r"```jsonc\n(.*?)```", doc[doc.index("## Permission allowlist"):], re.S).group(1)
        rules = json.loads("\n".join(l for l in block.splitlines() if not l.lstrip().startswith("//")))["permissions"]
        self.assertEqual(setup.opencode_effect(rules, setup.CHECK_SAMPLE), "allow")

    def test_skill_update_path_names_the_two_ask_rules(self):
        text = " ".join(SKILL.read_text().split())
        for want in ("set up before 7.2", "to run themselves", "Ask the owner for the output (any line before the printed path, any MAJOR prompt)", "<the last line it prints>", "carry on once they say it is done",
                     '"resource": "python3 tools/agents/setup.py *", "effect": "ask"',
                     '"resource": "python3 *bt-setup/home.py*", "effect": "ask"'):
            self.assertIn(want, text)

    GH = "gh issue view 1"

    def gh_warnings(self, perms):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "opencode.json").write_text(json.dumps({"permissions": perms}))
        rep = setup.Report()
        setup.check_opencode_gh_reads(tmp, rep)
        return rep.lines

    def test_a_broad_deny_without_a_gh_allow_warns_and_names_the_rule(self):
        for perms in ([self.DENY], [self.DENY, self.rule("gh pr create *", "allow")],
                      [self.DENY, self.rule("gh *", "ask")]):
            with self.subTest(perms):
                got = self.gh_warnings(perms)
                self.assertEqual([l[0] for l in got], ["WARN"])
                self.assertIn('"resource": "gh *", "effect": "allow"', got[0][1])
                self.assertIn("setup PR", got[0][1])

    def test_a_gh_allow_after_the_deny_is_quiet_and_one_before_it_is_not(self):
        self.assertEqual(self.gh_warnings([self.DENY, self.rule("gh *", "allow")]), [])
        self.assertEqual([l[0] for l in self.gh_warnings([self.rule("gh *", "allow"), self.DENY])], ["WARN"],
                         "a deny placed after the allow wins: the last matching rule decides")
        self.assertEqual(self.gh_warnings([]), [], "no shell allowlist, nothing to say")

    def test_opencode_example_allows_gh_whole_after_the_deny(self):
        text = (Path(__file__).resolve().parents[1] / "harnesses/opencode.md").read_text()
        block = text[text.index('"permissions": ['):text.index("```", text.index('"permissions": ['))]
        self.assertEqual(block.count('"resource": "gh *", "effect": "allow"'), 1)
        self.assertLess(block.index('"resource": "*", "effect": "deny"'), block.index('"resource": "gh *"'))
        self.assertNotIn("gh pr create *", block)

    def test_skill_refusal_rule_allows_proposing_rules_in_a_setup_pr(self):
        text = " ".join(SKILL.read_text().split())
        self.assertIn("add them to the file it names in the setup PR", text)

    def test_warning_says_setup_pr(self):
        lines = self.run_check([self.DENY])
        self.assertIn("setup PR", lines[0][1])

    def test_one_command_denied_warns(self):
        self.deny_warning([self.DENY, self.rule("python3 tools/agents/setup.py *", "ask")])

    def test_ask_rules_are_quiet(self):
        perms = [self.DENY, self.rule("python3 tools/agents/setup.py *", "ask"),
                 self.rule("python3 *bt-setup/home.py*", "ask"),
                 self.rule("python3 tools/agents/setup.py check *", "allow")]
        self.assertEqual(self.run_check(perms), [])

    def test_no_shell_rules_is_quiet(self):
        self.assertEqual(self.run_check([]), [])


class VersionedHarnessPaths(unittest.TestCase):
    """A VS Code-bundled CLI lives in a folder named for its version; a pinned path breaks on update."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for v in ("2.1.99", "2.1.330", "2.1.326"):
            b = self.tmp / f"anthropic.claude-code-{v}-x64/bin/claude"
            b.parent.mkdir(parents=True)
            b.write_text("#!/bin/sh\n")
            b.chmod(0o755)
        self.glob = str(self.tmp / "anthropic.claude-code-*-x64/bin/claude")

    def test_a_glob_resolves_to_the_newest_version(self):
        words = setup.command_words([self.glob, "-p", "{prompt}"])
        self.assertIn("2.1.330", words[0])
        self.assertEqual(words[1:], ["-p", "{prompt}"])

    def test_no_glob_or_no_match_is_left_alone(self):
        self.assertEqual(setup.newest_match("claude"), "claude")
        missing = str(self.tmp / "nothing-*/claude")
        self.assertEqual(setup.newest_match(missing), missing)

    def check(self, first):
        root = self.tmp / "proj"
        (root / "docs/agents").mkdir(parents=True, exist_ok=True)
        (root / "docs/agents/project.json").write_text(json.dumps({"harness_commands": {"Claude Code": [first, "-p", "{prompt}"]}}))
        rep = setup.Report()
        setup.check_harness_commands(root, rep)
        return rep.lines

    def test_a_pinned_version_folder_warns_and_a_glob_does_not(self):
        pinned = self.check(str(self.tmp / "anthropic.claude-code-2.1.326-x64/bin/claude"))
        self.assertEqual([l[0] for l in pinned], ["OK", "WARN"])
        self.assertIn("put `*` for the version", pinned[1][1])
        self.assertEqual([l[0] for l in self.check(self.glob)], ["OK"])

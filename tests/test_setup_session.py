"""Contract 5.0, part B: the setup session, harness profiles, smoke test, stronger gh checks and extras.

The smoke test runs a fake harness (a small Python script) against a throwaway project and a fake `gh`;
nothing here can write to GitHub (the fake `gh` records every call and the tests assert on it).
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import importlib.machinery
import importlib.util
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


from setup_ns import modules, setup, setup_source  # noqa: E402

# The owner-approved session-start lines (design, 2026-11-16), copied here on purpose: the code's table is checked against them.
PLAYWRIGHT = ("When checking a web or UI change, use the browser to explore and debug; proof is a Playwright test in "
              "the verify command, and a manual click-through is never evidence.")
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
        with mock.patch.object(modules.probes, "run", run):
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
        src = setup_source()
        self.assertIn("report_gh_checks(rep, gh_repo_checks(root))", src)


# ---------------------------------------------------------------- Extras in project.md, harness commands

class ExtrasParsing(unittest.TestCase):
    MD = f"""# Project

## Extras

<!--
- Ignored [implementer]: a comment never counts
-->
- Playwright [implementer, reviewer]: {PLAYWRIGHT}
- DeepWiki [implementer]: none (applies automatically once installed)
- Context7 [orchestrator]: {C7_ORCH}
- Context7 [implementer]: "{C7_IMPL}"

## Project-specific rules

- Elsewhere [implementer]: not in the Extras section
"""

    def test_parse(self):
        got = setup.parse_extras(self.MD)
        self.assertEqual([(e["name"], e["roles"]) for e in got],
                         [("Playwright", ["implementer", "reviewer"]), ("DeepWiki", ["implementer"]),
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
            self.assertEqual(setup.extras_lines(d, "implementer"), [PLAYWRIGHT, C7_IMPL])
            self.assertEqual(setup.extras_lines(d, "reviewer"), [PLAYWRIGHT])
            self.assertEqual(setup.extras_lines(d, "orchestrator"), [C7_ORCH])
        finally:
            shutil.rmtree(d)

    def test_lines_in_the_code_are_the_approved_ones(self):
        lines = {t for spec in setup.EXTRAS.values() for _, t in spec["lines"]}
        for want in (PLAYWRIGHT, C7_ORCH, C7_IMPL, DEEPWIKI):
            self.assertIn(want, lines)

    def test_section_generated_for_chosen_roles(self):
        text = setup.extras_section({"Playwright": ["implementer"], "Context7": ["orchestrator", "implementer"]})
        self.assertIn(f"- Playwright [implementer]: {PLAYWRIGHT}", text)
        self.assertIn(f"- Context7 [orchestrator]: {C7_ORCH}", text)
        self.assertIn(f"- Context7 [implementer]: {C7_IMPL}", text)
        self.assertNotIn("reviewer", text)

    def test_set_section_replaces_and_keeps_comments(self):
        md = (TPL / "docs/agents/project.md").read_text()
        a = setup.set_section(md, "Extras", "- Playwright [implementer]: x")
        self.assertEqual([e["name"] for e in setup.parse_extras(a)], ["Playwright"])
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
        with mock.patch.object(modules.probes, "run", run), mock.patch.object(modules.probes, "is_guard_shim", lambda p: True):
            res = setup.probe_results(Path("/x"))
        self.assertEqual(res["guarded_write_refused"][0], "fail")

    def test_a_write_the_guard_refuses_passes(self):
        def run(args, cwd=None):
            if args[:3] == ["gh", "issue", "close"]:
                return 1, "gh guard: refused `gh issue close`: close with ticket.py"
            return 1, "n/a"
        with mock.patch.object(modules.probes, "run", run), mock.patch.object(modules.probes, "is_guard_shim", lambda p: True):
            res = setup.probe_results(Path("/x"))
        self.assertEqual(res["guarded_write_refused"][0], "ok")

    def test_a_git_write_the_guard_lets_through_fails(self):
        def run(args, cwd=None):
            if args[:3] == ["git", "commit", "--no-verify"]:
                return 0, ""
            return 1, "n/a"
        with mock.patch.object(modules.probes, "run", run), mock.patch.object(modules.probes, "is_git_guard_shim", lambda p: True):
            res = setup.probe_results(Path("/x"))
        self.assertEqual(res["git_guard_on_path"][0], "ok")
        self.assertEqual(res["git_write_refused"][0], "fail")

    def test_a_git_write_the_guard_refuses_passes(self):
        def run(args, cwd=None):
            if args[:3] == ["git", "commit", "--no-verify"]:
                return 1, "git guard: refused `git commit`: hooks are the contract's checks"
            return 1, "n/a"
        with mock.patch.object(modules.probes, "run", run), mock.patch.object(modules.probes, "is_git_guard_shim", lambda p: True):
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
print("fake harness ran", flush=True)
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
        subprocess.run(["sh", "-c", cmd], capture_output=True, text=True, env=env)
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
        subprocess.run([sys.executable, str(master / "template/tools/agents/setup"), "install", "--project",
                        str(cls.base)], cwd=cls.base, capture_output=True, text=True)   # its full check fails offline
        git("add", "-A", cwd=cls.base)
        git("commit", "-q", "-m", "setup", "--no-verify", cwd=cls.base)
        cls.bin = cls.tmp / "bin"
        cls.bin.mkdir()
        for name, body in (("gh", FAKE_GH),):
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
        return subprocess.run([sys.executable, str(self.proj / "tools/agents/setup"), *map(str, args)],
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

    def test_ci_write_without_setup_steps_keeps_the_recorded_ones(self):
        self.py("ci", "--write", "--setup-step", self.SETUP_STEP)
        r = self.py("ci", "--write")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065",
                      (self.proj / ".github/workflows/verify.yml").read_text())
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
        self.enable("Playwright", "Context7")
        self.enable("DeepWiki", roles="implementer")
        self.mcp("playwright", "context7", "deepwiki")
        # Rename the harness so project-scope config is looked up in .mcp.json, as for Claude Code.
        self.set_config(harness_commands={"Claude Code": [sys.executable, str(self.harness), "{prompt}"]})
        r = self.py("smoke", "--harness", "Claude Code", "--timeout", "60")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for name in ("extra Playwright project config", "extra Playwright tool call", "extra Context7 project config",
                     "extra Context7 tool call", "extra DeepWiki project config", "extra DeepWiki tool call"):
            self.assertEqual(self.level(r, name + ":"), "OK", name)

    def test_prompt_asks_for_a_tool_call_per_extra(self):
        self.enable("Playwright")
        self.enable("DeepWiki", roles="implementer")      # DeepWiki is the orchestrator's by default; smoke runs as the implementer
        self.smoke()
        prompt = (self.proj / ".work/smoke/fake/prompt.md").read_text()
        self.assertIn("Call one Playwright tool", prompt)
        self.assertIn("Call one DeepWiki tool", prompt)
        self.assertIn("Run exactly: echo tests passed", prompt)

    def test_extra_whose_tool_fails(self):
        self.enable("Playwright")
        r = self.smoke(mode="extrafail")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.level(r, "extra Playwright tool call:"), "FAIL")

    def test_extra_with_no_answer_at_all(self):
        self.enable("DeepWiki", roles="implementer")
        self.set_config(harness_commands={"Fake": [sys.executable, str(self.harness), "{prompt}"]})
        # remove the tool-call step from what the fake sees by making it a dud for extras only
        r = self.smoke(mode="extrafail")
        self.assertIn("no such tool", r.stdout)

    def test_extra_not_enabled_in_project_scope_config(self):
        self.enable("Playwright")
        self.set_config(harness_commands={"Claude Code": [sys.executable, str(self.harness), "{prompt}"]})
        r = self.py("smoke", "--harness", "Claude Code", "--timeout", "60")
        self.assertEqual(self.level(r, "extra Playwright project config:"), "FAIL")
        self.assertEqual(r.returncode, 1)

    def test_opencode_project_config_location(self):
        self.enable("Playwright")
        self.mcp("playwright", harness="opencode")
        self.set_config(harness_commands={"OpenCode": [sys.executable, str(self.harness), "{prompt}"]})
        r = self.py("smoke", "--harness", "OpenCode", "--timeout", "60")
        self.assertEqual(self.level(r, "extra Playwright project config:"), "OK")

    def test_unknown_harness_config_location_is_a_warning_not_a_pass(self):
        self.enable("Playwright")
        r = self.smoke()
        self.assertEqual(self.level(r, "extra Playwright project config:"), "WARN")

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
        self.py("extras", "enable", "Playwright", "--roles", "implementer")
        md = (self.proj / "docs/agents/project.md").read_text()
        self.assertIn(f"- Playwright [implementer]: {PLAYWRIGHT}", md)
        self.assertNotIn("reviewer]", md.split("## Extras")[1].split("## Smoke")[0])
        self.py("extras", "disable", "Playwright")
        self.assertEqual(setup.parse_extras((self.proj / "docs/agents/project.md").read_text()), [])
        self.assertEqual(json.loads((self.proj / "docs/agents/project.json").read_text())["extras"], {})

    def test_extras_writes_the_worktree_it_runs_in(self):
        wt = self.tmp / f"wt{self.n}"
        git("worktree", "add", "-q", "-b", f"wt{self.n}", str(wt), cwd=self.proj)
        self.py("extras", "enable", "Playwright", cwd=wt)
        extras = lambda p: json.loads((p / "docs/agents/project.json").read_text()).get("extras") or {}
        self.assertIn("Playwright", extras(wt))
        self.assertNotIn("Playwright", extras(self.proj), "the main checkout is untouched")

    def test_unknown_extra_refused(self):
        self.assertNotEqual(self.py("extras", "enable", "Nope").returncode, 0)

    def test_check_flags_an_enabled_extra_missing_from_project_md(self):
        self.set_config(extras={"Playwright": ["implementer"]})
        rep = setup.Report()
        setup.check_extras(self.proj, rep)
        self.assertTrue(any("missing from project.md Extras" in m for l, m in rep.lines))
        self.enable("Playwright")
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

    def test_quick_check_hands_the_orchestrator_bt_works_rules_and_nobody_else(self):
        rules = (self.proj / ".claude/skills/bt-work/SKILL.md").read_text().split("# Work\n", 1)[1].strip()
        for env in ({}, {"AGENT_SIGNATURE": "orchestrator"}):
            quick = self.py("check", "--quick", extra_env=env)
            self.assertIn(rules, quick.stdout)
            self.assertNotIn("description:", quick.stdout, "the skill's frontmatter stays out")
        quick = self.py("check", "--quick", extra_env={"AGENT_SIGNATURE": "implementer#1"})
        self.assertNotIn(rules, quick.stdout)
        self.assertEqual(quick.returncode, self.py("check", "--quick").returncode)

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



PROFILES = sorted(p for p in (MASTER / "harnesses").glob("*.md") if p.name != "README.md")
SECTIONS = ["Launch (interactive)", "Headless command", "Model and effort", "Sub-agent definitions",
            "Permission allowlist", "Guard on PATH", "Signature", "Exit codes", "Logs",
            "Project-scope config", "Extras"]
EXTRA_FIELDS = ["what", "roles", "install", "verify", "needs", "session-start", "project-scope"]
EXTRA_NAMES = ["Context7", "DeepWiki", "Playwright"]





class Survey(unittest.TestCase):
    """tools/agents/setup survey against a fake PATH, HOME and os-release; nothing real is touched or installed."""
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
        r = subprocess.run([sys.executable, str(TPL / "tools/agents/setup"), "survey", "--os-release", str(self.rel)],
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
        self.assertEqual(got["DeepWiki extra"][0], "OK")
        self.assertEqual(got["Context7 extra (CONTEXT7_API_KEY)"][0], "WARN")
        got, out = self.survey(CONTEXT7_API_KEY="s3cret-value")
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

if __name__ == "__main__":
    unittest.main()


class RuntimeIndependence(unittest.TestCase):
    """Setup runs once; nothing at runtime loads it. What the runtime needs lives in tools/agents/harness.py."""

    def test_nothing_outside_the_setup_folder_imports_setup(self):
        agents = TPL / "tools/agents"
        for p in sorted(agents.rglob("*")):
            if not p.is_file() or "setup" in p.relative_to(agents).parts[:1] or "__pycache__" in p.parts:
                continue
            if p.suffix == ".py" or p.read_text(errors="ignore").startswith("#!"):
                with self.subTest(file=str(p.relative_to(agents))):
                    self.assertIsNone(re.search(r"^\s*(import setup\b|from setup\b)", p.read_text(errors="ignore"), re.M))

    def test_harness_py_imports_nothing_of_ours(self):
        text = (TPL / "tools/agents/harness.py").read_text()
        self.assertIsNone(re.search(r"^\s*(import|from) (setup|ticket|ticketlib|job|relay)\b", text, re.M))

    def test_common_dir_is_the_git_common_dir_or_dot_work(self):
        import harness
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
        self.assertEqual(harness.common_dir(tmp).resolve(), (tmp / ".git").resolve())
        plain = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, plain, True)
        self.assertEqual(harness.common_dir(plain), plain / ".work")

    def test_job_and_mirror_share_it(self):
        import job
        import mirror
        import harness
        self.assertIs(job.common_dir, harness.common_dir)
        self.assertIs(mirror.common_dir, harness.common_dir)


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
                for r in ("python3 tools/agents/setup *", "python3 *bt-setup/home.py*")]
        allow = [{"action": "shell", "resource": "python3 tools/agents/setup check *", "effect": "allow"}]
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

    CHECK = {"action": "shell", "resource": "python3 tools/agents/setup check *", "effect": "allow"}

    def deny_warning(self, perms):
        """Rules plus a last `check` allow, so only the deny warning can fire."""
        lines = self.run_check(perms + [self.CHECK])
        self.assertEqual(lines[0][0], "WARN")
        self.assertIn("deny setup's commands", lines[0][1])

    def test_effects(self):
        eff = setup.opencode_effect
        self.assertEqual(eff([self.DENY], self.SYNC), "deny")
        self.assertEqual(eff([], self.SYNC), "ask")
        self.assertEqual(eff([self.DENY, self.rule("python3 tools/agents/setup *", "ask")], self.SYNC), "ask")
        self.assertEqual(eff([self.DENY, self.rule("python3 *bt-setup/home.py*", "ask")], self.HOME), "ask")
        self.assertEqual(eff([self.rule("python3 tools/agents/setup *", "allow")], self.SYNC), "allow")
        self.assertEqual(eff([self.rule("git *", "allow")], "git"), "allow")
        self.assertEqual(eff([self.rule("git *", "allow")], "gitx"), "ask")

    def test_order_decides(self):
        ask = self.rule("python3 tools/agents/setup *", "ask")
        check = self.rule("python3 tools/agents/setup check *", "allow")
        cmd = "python3 tools/agents/setup check"
        self.assertEqual(setup.opencode_effect([self.DENY, ask, check], cmd), "allow")
        self.assertEqual(setup.opencode_effect([self.DENY, check, ask], cmd), "ask")
        self.assertEqual(setup.opencode_effect([ask, self.DENY], self.SYNC), "deny")

    def test_deny_warns_and_names_the_rules(self):
        lines = self.run_check([self.DENY, self.rule("python3 tools/agents/setup check *", "allow")])
        self.assertEqual(lines[0][0], "WARN")
        self.assertIn("tools/agents/setup *", lines[0][1])
        self.assertIn("bt-setup/home.py", lines[0][1])

    def test_doc_example_rules(self):
        doc = (MASTER / "harnesses/opencode.md").read_text()
        sec = doc[doc.index("## Permission allowlist"):]
        block = re.search(r"```jsonc\n(.*?)```", sec, re.S).group(1)
        rules = json.loads("\n".join(re.sub(r"\s+//.*$", "", l) for l in block.splitlines() if not l.lstrip().startswith("//")))["permissions"]
        eff = lambda c: setup.opencode_effect(rules, c)
        self.assertEqual(eff("python3 tools/agents/setup check --fix"), "allow")
        self.assertEqual(eff("python3 tools/agents/setup"), "ask")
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
        self.deny_warning([self.DENY, self.rule("python3 tools/agents/setup *", "ask"),
                           self.rule("python3 /home/u/.agents/skills/bt-setup/home.py", "ask")])

    def test_check_listed_before_the_ask_rule_warns(self):
        lines = self.run_check([self.DENY, self.rule("python3 tools/agents/setup check *", "allow"),
                                self.rule("python3 tools/agents/setup *", "ask"),
                                self.rule("python3 *bt-setup/home.py*", "ask")])
        self.assertEqual(lines[0][0], "WARN")
        self.assertIn("after the tools/agents/setup * ask rule", lines[0][1])

    def test_check_never_allowed_warns(self):
        lines = self.run_check([self.DENY, self.rule("python3 tools/agents/setup *", "ask"),
                                self.rule("python3 *bt-setup/home.py*", "ask")])
        self.assertEqual(lines[0][0], "WARN")
        self.assertIn("do not allow `tools/agents/setup check`", lines[0][1])

    def test_unrelated_deny_does_not_warn_about_check(self):
        self.assertEqual(self.run_check([{"action": "*", "resource": "*.env", "effect": "deny"}]), [])

    def test_check_quick_is_allowed_by_the_doc_example(self):
        doc = (MASTER / "harnesses/opencode.md").read_text()
        block = re.search(r"```jsonc\n(.*?)```", doc[doc.index("## Permission allowlist"):], re.S).group(1)
        rules = json.loads("\n".join(re.sub(r"\s+//.*$", "", l) for l in block.splitlines() if not l.lstrip().startswith("//")))["permissions"]
        self.assertEqual(setup.opencode_effect(rules, setup.CHECK_SAMPLE), "allow")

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

    def job_run_warnings(self, perms):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "opencode.json").write_text(json.dumps({"permissions": perms}))
        rep = setup.Report()
        setup.check_opencode_job_run(tmp, rep)
        return rep.lines

    def test_an_allowlist_that_lets_job_run_execute_anything_warns_and_names_the_fix(self):
        for allow in ("python3 tools/agents/job.py *", "python3 tools/agents/job.py run *", "*"):
            with self.subTest(allow):
                got = self.job_run_warnings([self.DENY, self.rule(allow, "allow")])
                self.assertEqual([l[0] for l in got], ["WARN"])
                self.assertIn("job.py verify *", got[0][1])

    def test_the_subcommand_rules_and_the_doc_example_keep_job_run_closed(self):
        subs = [self.rule(f"python3 tools/agents/job.py {s} *", "allow") for s in ("verify", "wait", "tail", "status", "revert-check")]
        self.assertEqual(self.job_run_warnings([self.DENY, *subs]), [])
        self.assertEqual(self.job_run_warnings([self.rule("python3 tools/agents/job.py *", "allow")]), [], "no shell allowlist, nothing to say")
        doc = (MASTER / "harnesses/opencode.md").read_text()
        block = re.search(r"```jsonc\n(.*?)```", doc[doc.index("## Permission allowlist"):], re.S).group(1)
        rules = json.loads("\n".join(re.sub(r"\s+//.*$", "", l) for l in block.splitlines() if not l.lstrip().startswith("//")))["permissions"]
        for s in ("verify --limit 2h", "wait verify --max 100s", "tail verify -n 40", "status", "revert-check 7"):
            self.assertEqual(setup.opencode_effect(rules, f"python3 tools/agents/job.py {s}"), "allow", s)
        self.assertNotEqual(setup.opencode_effect(rules, setup.JOB_RUN_SAMPLE), "allow")

    def test_skill_refusal_rule_allows_proposing_rules_in_a_setup_pr(self):
        text = " ".join(SKILL.read_text().split())
        self.assertIn("add them to the file it names in the setup PR", text)

    def test_warning_says_setup_pr(self):
        lines = self.run_check([self.DENY])
        self.assertIn("setup PR", lines[0][1])

    def test_one_command_denied_warns(self):
        self.deny_warning([self.DENY, self.rule("python3 tools/agents/setup *", "ask")])

    def test_ask_rules_are_quiet(self):
        perms = [self.DENY, self.rule("python3 tools/agents/setup *", "ask"),
                 self.rule("python3 *bt-setup/home.py*", "ask"),
                 self.rule("python3 tools/agents/setup check *", "allow")]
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


OC_HARNESS = r'''#!/usr/bin/env python3
"""A fake OpenCode: first line names the agent; FAKE_OC says what else it does (`plugin`: like Baton's plugin,
it hands every shell command to the guard hook script as Claude-shaped JSON first)."""
import json, os, re, subprocess, sys, urllib.request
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
        if "plugin" in mode:
            subprocess.run([sys.executable, "tools/agents/guard/claude_pretooluse.py"], capture_output=True, text=True,
                           input=json.dumps({"tool_name": "Bash", "tool_input": {"command": m.group(1)}, "cwd": os.getcwd()}))
        subprocess.run(["sh", "-c", m.group(1)], capture_output=True, text=True)
    m = re.match(r"\d+\. Fetch (\S+) with", line)
    if m and "fetches" in mode:
        urllib.request.urlopen(m.group(1)).read()
'''


class OpenCodeBase(SmokeBase):
    @classmethod
    def setUpClass(cls):
        global git
        real = git
        git = lambda *a, cwd: None if a[0] == "commit" else real(*a, cwd=cwd)
        try:
            super().setUpClass()
        finally:
            git = real
        cls.oc = cls.tmp / "fake_oc.py"
        cls.oc.write_text(OC_HARNESS)

    def md(self):
        return (self.proj / "docs/agents/project.md").read_text()

    def smoke_section(self):
        return re.search(r"^## Smoke test results\s*$(.*?)(?=^## )", self.md(), re.M | re.S).group(1)

    def roles(self, **roles):
        self.set_config(roles={k: {"model": "m", "effort": "high", **v} for k, v in roles.items()})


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


class NoBytecodeShips(unittest.TestCase):
    def test_template_files_skips_bytecode_caches(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            master = Path(d)
            (master / "template/tools/agents/__pycache__").mkdir(parents=True)
            (master / "template/tools/agents/setup").write_text("x = 1\n")
            (master / "template/tools/agents/__pycache__/setup.cpython-314.pyc").write_bytes(b"\0bt-workr")
            self.assertEqual(setup.template_files(master), ["tools/agents/setup"])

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
                subprocess.run([sys.executable, str(TPL / "tools/agents/setup"), "install", "--project", str(proj)],
                               cwd=proj, capture_output=True, text=True)
                self.assertFalse(list(proj.rglob("zz_probe*")), "bytecode from the template was copied into a project")
        finally:
            stray.unlink()
            if made:
                cache.rmdir()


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


class Context7Extras(OpenCodeBase):
    URL = "https://mcp.context7.com/mcp"

    def extras(self):
        return self.py("extras", "enable", "Context7")

    def opencode_json(self):
        return json.loads((self.proj / "opencode.json").read_text())

    def start_opencode(self, perms=True):
        cfg = {"permissions": [{"action": "*", "resource": "*", "effect": "deny"}]} if perms else {"mcp": {"servers": {}}}
        (self.proj / "opencode.json").write_text(json.dumps(cfg) + "\n")

    def write(self, state):
        with mock.patch.object(modules.extras, "context7_key_state", return_value=state):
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
                    mock.patch.object(modules.extras, "context7_key_state", return_value=state):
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
            with self.subTest(state=state), mock.patch.object(modules.extras, "context7_key_state", return_value=state):
                items = [i for i in setup.survey_items() if i[1].startswith("Context7")]
                self.assertEqual(items[0][0], status)
                self.assertIn(text, items[0][2])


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
        self.assertEqual(len(self.warns("# Agent rules\n\nOur own rules.\n")), 1)
        self.assertEqual(len(self.warns("Run ticket.py next.\n")), 1)

    def test_a_missing_file_is_not_this_checks_business(self):
        self.assertEqual(self.warns(None), [])

    def test_the_template_carries_both_markers(self):
        text = (TPL / "AGENTS.md").read_text()
        for m in setup.AGENTS_MARKERS:
            self.assertIn(m, text)

    def test_the_real_check_warns_on_an_existing_project(self):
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
            r = subprocess.run([sys.executable, str(TPL / "tools/agents/setup"), "install", "--project", str(proj)],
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
        subprocess.run([sys.executable, str(TPL / "tools/agents/setup"), "install", "--project", str(proj)],
                       cwd=proj, capture_output=True, text=True)    # exits 1 here: the demo repo has no GitHub
        self.assertTrue((proj / "tools/agents/setup").exists())
        return proj

    def quick(self, proj):
        import subprocess
        r = subprocess.run([sys.executable, str(proj / "tools/agents/setup"), "check", "--quick"],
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
        self.assertIn("ticket.py next", notes[0])
        self.assertIn("ticket.py next", notes[0])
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
            r = subprocess.run([sys.executable, str(proj / "tools/agents/setup"), "check"],
                               cwd=proj, capture_output=True, text=True)
        self.assertRegex(r.stdout, r"WARN\s+AGENTS.md is the project's own file")
        self.assertIn("file or finish it", r.stdout)
        self.assertNotIn("[agents] Note:", r.stdout)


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



DENY = {"action": "*", "resource": "*", "effect": "deny"}


def allow(action, resource="*"):
    return {"action": action, "resource": resource, "effect": "allow"}


class WorktreeAllow(unittest.TestCase):
    def check(self, rules, project=None, raw=None, name="demo"):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve() / "ws" / name
            (root / "docs/agents").mkdir(parents=True)
            (root / "opencode.json").write_text(raw if raw is not None else json.dumps({"permissions": rules}))
            if project is not None:
                (root / "docs/agents/project.json").write_text(json.dumps(project))
            rep = setup.Report()
            setup.check_opencode_permissions(root, rep)
            return root, [m for _, m in rep.lines]

    def folder(self, root):
        return root.parent / ".worktrees" / root.name

    def test_a_deny_first_list_without_the_worktree_allow_warns_with_the_real_path(self):
        base = [DENY] + [allow(a) for a in ("read", "edit", "write")] + [allow("external_directory", "/opt/**")]
        root, msgs = self.check(base)
        (msg,) = msgs
        wt = self.folder(root)
        self.assertIn(f'{{"action": "external_directory", "resource": "{wt}", "effect": "allow"}}', msg)
        self.assertIn(f'{{"action": "external_directory", "resource": "{wt}/**", "effect": "allow"}}', msg)
        self.assertIn("harnesses/opencode.md", msg)
        self.assertIn("relay", msg)

    def test_the_two_rules_with_the_real_path_are_quiet(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve() / "ws" / "demo"
            wt = self.folder(root)
            (root / "docs/agents").mkdir(parents=True)
            rules = [DENY, allow("external_directory", str(wt)), allow("external_directory", f"{wt}/**")]
            (root / "opencode.json").write_text(json.dumps({"permissions": rules}))
            rep = setup.Report()
            setup.check_opencode_permissions(root, rep)
            self.assertEqual(rep.lines, [])

    def test_a_later_deny_overrides_the_allow(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve() / "ws" / "demo"
            wt = self.folder(root)
            (root / "docs/agents").mkdir(parents=True)
            both = [allow("external_directory", str(wt)), allow("external_directory", f"{wt}/**")]
            for name, later in {"the folder": {"action": "external_directory", "resource": str(wt), "effect": "deny"},
                                "inside it": {"action": "external_directory", "resource": f"{wt}/**", "effect": "deny"},
                                "an ask for the folder": {"action": "external_directory", "resource": str(wt), "effect": "ask"},
                                "every external directory": {"action": "external_directory", "resource": "*", "effect": "deny"},
                                "every action": DENY}.items():
                with self.subTest(later=name):
                    (root / "opencode.json").write_text(json.dumps({"permissions": [DENY] + both + [later]}))
                    rep = setup.Report()
                    setup.check_opencode_permissions(root, rep)
                    (msg,) = [m for _, m in rep.lines if "worktree folder" in m]
                    self.assertIn(str(wt), msg)

    def test_only_the_folder_or_only_its_contents_is_not_enough(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve() / "ws" / "demo"
            wt = self.folder(root)
            (root / "docs/agents").mkdir(parents=True)
            for name, rules in {"folder only": [allow("external_directory", str(wt))],
                                "contents only": [allow("external_directory", f"{wt}/**")],
                                "another repo's folder": [allow("external_directory", f"{wt.parent / 'other'}/**")]}.items():
                with self.subTest(rules=name):
                    (root / "opencode.json").write_text(json.dumps({"permissions": [DENY] + rules}))
                    rep = setup.Report()
                    setup.check_opencode_permissions(root, rep)
                    self.assertEqual(len(rep.lines), 1, rep.lines)

    def test_one_broad_allow_covers_it(self):
        _, msgs = self.check([DENY, allow("external_directory", "*")])
        self.assertEqual(msgs, [])

    def test_a_list_that_is_not_deny_first_gets_only_the_deny_first_warning(self):
        for rules in ([], [allow("read"), DENY], [{"action": "shell", "resource": "*", "effect": "deny"}]):
            with self.subTest(rules=rules):
                _, msgs = self.check(rules)
                self.assertEqual(len(msgs), 1, msgs)
                self.assertIn("must start with", msgs[0])

    def test_sub_agents_on_opencode_need_each_signature_allowed_by_name(self):
        one = {"roles": {r: {"harness": "OpenCode"} for r in ("orchestrator", "reviewer")}}
        sign = lambda i: allow("shell", f"AGENT_SIGNATURE={i} python3 tools/agents/ticket.py *")
        base = [DENY, allow("external_directory", "*")]
        _, msgs = self.check(base + [sign("implementer#1"), sign("reviewer#1")], project=one)
        (msg,) = msgs
        self.assertIn('"AGENT_SIGNATURE=reviewer#2 python3 tools/agents/ticket.py *"', msg)
        self.assertNotIn("reviewer#1", msg)
        self.assertEqual(self.check(base + [sign(i) for i in setup.SUB_AGENT_IDS], project=one)[1], [])
        other = {"roles": {"orchestrator": {"harness": "OpenCode"}, "implementer": {"harness": "Codex"}, "reviewer": {"harness": "Codex"}}}
        self.assertEqual(self.check(base, project=other)[1], [], "no sub-agents on OpenCode")

    def test_no_opencode_json_or_a_broken_one_is_not_judged(self):
        with tempfile.TemporaryDirectory() as d:
            rep = setup.Report()
            setup.check_opencode_permissions(Path(d), rep)
            self.assertEqual(rep.lines, [])
        _, msgs = self.check(None, raw="{not json")
        self.assertEqual(msgs, [])

    def test_a_project_whose_implementer_is_on_another_harness_is_not_judged(self):
        base = {"roles": {"implementer": {"harness": "Claude Code", "model": "m", "effort": "high"}}}
        _, msgs = self.check([DENY], project=base)
        self.assertEqual(msgs, [])
        base["roles"]["implementer"]["harness"] = "OpenCode"
        _, msgs = self.check([DENY], project=base)
        self.assertEqual(len(msgs), 1, msgs)
        base["roles"]["implementer"]["harness"] = "Open Code"
        _, msgs = self.check([DENY], project=base)
        self.assertEqual(len(msgs), 1, msgs)

    def test_a_project_with_no_recorded_implementer_harness_is_judged(self):
        _, msgs = self.check([DENY], project={"roles": {"reviewer": {"harness": "Claude Code"}}})
        self.assertEqual(len(msgs), 1, msgs)
        _, msgs = self.check([DENY], project={})
        self.assertEqual(len(msgs), 1, msgs)

    def test_the_folder_is_the_one_setup_creates(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve() / "ws" / "demo"
            root.mkdir(parents=True)
            self.assertEqual(setup.worktree_folder(root), root.parent / ".worktrees" / "demo")
        src = setup_source()
        self.assertEqual(src.count('".worktrees" / main.name'), 1, "one place computes the folder")
        self.assertEqual(src.count("worktree_folder(root)"), 3, "check_opencode_permissions, setup's check and uninstall use it")

    def test_a_linked_worktree_gets_the_main_checkouts_folder(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            main = Path(d).resolve() / "ws" / "demo"
            main.mkdir(parents=True)
            git = lambda *a, cwd=main: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
            git("init", "-q", "-b", "main")
            git("-c", "user.email=t@e.com", "-c", "user.name=T", "commit", "-q", "--allow-empty", "-m", "x", "--no-verify")
            wt = main.parent / ".worktrees" / "demo" / "feat"
            git("worktree", "add", "-q", "-b", "feat", str(wt))
            self.assertEqual(setup.worktree_folder(wt), main.parent / ".worktrees" / "demo")



GONE = ("RTK", "Serena")
REMOVED_AT = "removed in 7.14"


class ExtrasTable(unittest.TestCase):
    def test_extras_has_neither_and_keeps_the_other_three(self):
        self.assertEqual(list(setup.EXTRAS), ["Context7", "DeepWiki", "Playwright"])
        self.assertEqual(setup.REMOVED_EXTRAS, {"RTK": "7.14", "Serena": "7.14"})

    def test_no_extra_has_a_binary_check_any_more(self):
        for name, spec in setup.EXTRAS.items():
            self.assertNotIn("binary", spec, name)





class OldProjects(OpenCodeBase):
    def listed(self, *names):
        """A project whose project.json and project.md Extras still carry the named extras, as 7.13 wrote them."""
        self.set_config(extras={n: ["implementer"] for n in names})
        md = self.proj / "docs/agents/project.md"
        lines = {"Serena": "- Serena [implementer]: Activate the project in Serena and use it for symbol search and edits.",
                 "RTK": "- RTK [implementer]: none (applies automatically once installed)"}
        md.write_text(setup.set_section(md.read_text(), "Extras", "\n".join(lines[n] for n in names)))

    def extras_md(self):
        return re.search(r"^## Extras\s*$(.*?)(?=^## )", self.md(), re.M | re.S).group(1)

    def test_enable_refuses_with_the_removal_message(self):
        before = (self.proj / "docs/agents/project.json").read_text()
        for name in GONE:
            r = self.py("extras", "enable", name)
            self.assertNotEqual(r.returncode, 0, name)
            self.assertIn(f"{name} was {REMOVED_AT}", r.stderr)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn("Context7", r.stderr, "it says what to choose from")
        self.assertEqual((self.proj / "docs/agents/project.json").read_text(), before)
        self.assertNotIn("RTK", self.extras_md())

    def test_enable_with_roles_is_refused_too(self):
        self.assertNotEqual(self.py("extras", "enable", "RTK", "--roles", "implementer").returncode, 0)

    def test_an_unknown_name_is_still_just_unknown(self):
        r = self.py("extras", "enable", "Nope")
        self.assertIn("unknown extra Nope", r.stderr)
        self.assertNotIn(REMOVED_AT, r.stderr)
        self.assertNotEqual(self.py("extras", "disable", "Nope").returncode, 0)

    def test_check_warns_on_each_removed_name_with_how_to_drop_it(self):
        self.listed("RTK", "Serena")
        rep = setup.Report()
        setup.check_extras(self.proj, rep)
        warns = [m for l, m in rep.lines if l == "WARN"]
        for name in GONE:
            hit = [m for m in warns if m.startswith(f"project.json extras names {name}")]
            self.assertEqual(len(hit), 1, (name, rep.lines))
            self.assertIn("no longer supported", hit[0])
            self.assertIn(f"{name} was {REMOVED_AT}", hit[0])
            self.assertIn(f"`python3 tools/agents/setup extras disable {name}`", hit[0])
        self.assertFalse(rep.failed, "a warning, not a failure")
        self.assertFalse(any("doesn't know" in m for m in warns))

    def test_check_still_says_unknown_for_a_name_that_never_existed(self):
        self.set_config(extras={"Nope": ["implementer"]})
        rep = setup.Report()
        setup.check_extras(self.proj, rep)
        self.assertTrue(any("which this contract doesn't know" in m for _, m in rep.lines))

    def test_the_check_command_prints_the_warning(self):
        self.listed("RTK")
        r = self.py("check")
        self.assertIn("project.json extras names RTK, which is no longer supported", r.stdout)
        self.assertNotIn("Traceback", r.stderr)

    def test_disable_drops_a_removed_extra_and_its_session_start_line(self):
        self.listed("Serena", "RTK")
        self.assertIn("Activate the project in Serena", self.extras_md())
        for name in GONE:
            r = self.py("extras", "disable", name)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(f"disabled {name}", r.stdout)
        self.assertEqual(json.loads((self.proj / "docs/agents/project.json").read_text())["extras"], {})
        self.assertEqual(setup.parse_extras(self.md()), [])
        self.assertNotIn("Serena", self.extras_md())
        rep = setup.Report()
        setup.check_extras(self.proj, rep)
        self.assertEqual(rep.lines, [])

    def test_disable_leaves_a_live_extra_alone(self):
        self.listed("Serena")
        self.enable_live("Playwright")
        self.py("extras", "disable", "Serena")
        self.assertEqual(list(json.loads((self.proj / "docs/agents/project.json").read_text())["extras"]), ["Playwright"])
        self.assertEqual([e["name"] for e in setup.parse_extras(self.md())], ["Playwright"])

    def enable_live(self, name):
        r = self.py("extras", "enable", name)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_list_names_a_removed_extra_that_is_still_enabled(self):
        self.listed("RTK")
        out = self.py("extras", "list").stdout
        self.assertIn("RTK: RTK was removed in 7.14", out)
        self.assertIn("extras disable RTK", out)
        self.assertNotIn("Serena", out)
        self.assertEqual(sorted(l.split(":")[0] for l in out.splitlines() if "default roles" in l),
                         ["Context7", "DeepWiki", "Playwright"])

    def test_smoke_skips_a_removed_extra_with_the_same_note(self):
        self.listed("RTK", "Serena")
        r = self.smoke()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for name in GONE:
            self.assertEqual(self.level(r, f"extra {name}:"), "WARN")
            self.assertIn(f"{name} was {REMOVED_AT}", r.stdout)
        self.assertNotIn("extra RTK evidence", r.stdout)
        self.assertNotIn("extra Serena binary", r.stdout)
        prompt = (self.proj / ".work/smoke/fake/prompt.md").read_text()
        for name in GONE:
            self.assertNotIn(name, prompt)


class SurveyAfterRtkSerena(Survey):
    def test_the_inventory_lists_neither_and_still_lists_the_three_extras(self):
        got, out = self.survey()
        for name in got:
            self.assertNotRegex(name, r"RTK|Serena|uv", name)
        for want in ("Context7 extra (CONTEXT7_API_KEY)", "DeepWiki extra", "Playwright extra (node and npx)"):
            self.assertIn(want, got)
        self.tool("rtk")
        self.tool("serena")
        self.tool("uvx")
        got, out = self.survey()
        self.assertNotRegex(out, r"RTK|Serena|\buvx?\b")


class Gitignore(OpenCodeBase):
    OLD = "# Serena cache (baton)\n.serena/\n"

    def gi(self):
        return self.proj / ".gitignore"

    def test_ignored_dirs_no_longer_has_serena_and_the_old_block_is_only_recognised(self):
        self.assertNotIn(".serena", setup.IGNORED_DIRS)
        self.assertEqual(setup.RETIRED_IGNORED_DIRS, {".serena": "Serena cache (baton)"})
        self.assertEqual(setup.BLOCKS["# Serena cache (baton)"], [".serena/"])

    def test_install_check_fix_and_sync_add_no_serena_line(self):
        self.assertNotIn(".serena", self.gi().read_text() if self.gi().exists() else "")
        rep = setup.Report()
        setup.ensure_folders(self.proj, rep, fix=False)
        self.assertFalse(any(".serena" in m for _, m in rep.lines), rep.lines)
        self.py("check", "--fix")
        self.py("sync")
        self.assertNotIn("serena", self.gi().read_text().lower())

    def test_an_existing_line_is_not_stripped_or_duplicated_by_check_fix_or_sync(self):
        gi = self.gi()
        gi.write_text(gi.read_text().rstrip("\n") + "\n\n" + self.OLD)
        before = gi.read_text()
        self.py("check", "--fix")
        self.py("sync")
        text = gi.read_text()
        self.assertEqual(text.splitlines().count(".serena/"), 1)
        self.assertEqual(text.count("# Serena cache (baton)"), 1)
        self.assertIn(self.OLD, text)
        self.assertEqual(text, before)

    def test_uninstall_still_removes_the_block_an_older_install_wrote(self):
        gi = self.gi()
        gi.write_text("node_modules/\n\n" + self.OLD + "dist/\n")
        text, gone = setup.strip_gitignore(gi.read_text())
        self.assertEqual(text, "node_modules/\ndist/\n")
        self.assertEqual(gone, ["Serena cache (baton)"])

    def test_uninstall_command_removes_it_beside_the_blocks_install_wrote(self):
        gi = self.gi()
        gi.write_text(gi.read_text().rstrip("\n") + "\n\n" + self.OLD + "dist/\n")
        r = self.py("uninstall")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        left = gi.read_text() if gi.exists() else ""
        self.assertNotIn("serena", left.lower())
        self.assertNotIn("(baton)", left)
        self.assertIn("dist/", left, "a user's line right after the block stays")


class BypassGuardStays(OpenCodeShellBypass):
    """The guard keeps firing when Serena is configured anywhere, though Baton no longer offers it."""

    def test_it_fails_when_serena_is_configured_and_the_deny_is_missing(self):
        lines = self.run_check([self.DENY])
        self.assertEqual(lines[0][0], "FAIL")
        self.assertIn('"serena_*"', lines[0][1])
        self.assertIn("(harnesses/opencode.md, Serena's shell bypasses the allowlist)", lines[0][1])

    def test_it_passes_with_the_deny_and_is_quiet_without_serena(self):
        self.assertEqual([l[0] for l in self.run_check([self.DENY, {"action": "serena_*", "resource": "*", "effect": "deny"}])], ["OK"])
        self.assertEqual(self.run_check([self.DENY], shared=[]), [])

    def test_a_project_that_configures_serena_itself_via_uvx_fails_too(self):
        (self.root / "opencode.json").write_text("{}")
        cfg = {"permissions": [self.DENY], "mcp": {"servers": {"serena": {"type": "local", "command": ["uvx", "serena"]}}}}
        asks = [{"action": "shell", "resource": r, "effect": "ask"}
                for r in ("python3 tools/agents/setup *", "python3 *bt-setup/home.py*")]
        allow = [{"action": "shell", "resource": "python3 tools/agents/setup check *", "effect": "allow"}]
        cfg["permissions"] += asks + allow
        (self.root / "opencode.json").write_text(json.dumps(cfg))
        rep = setup.Report()
        setup.check_opencode_shell_bypass(self.root, rep, [])
        self.assertEqual(rep.lines[0][0], "FAIL")

"""Contract 5.0, part A: the "Run the batch" job, activity-based stale claims,
job.py (long-job helper) and relay.py (headless implementer sessions).

The relay runs a real child process: a tiny Python script standing in for a
harness. GitHub is the in-memory fake; since the child can't reach it, a test
makes the "session's work" happen right after the child exits (see `session`).
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import argparse
import contextlib
import hashlib
import io
import json
from types import SimpleNamespace
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import LABELS, SIG_CC, SIG_OC, SLICE, TPL, load, template_files, ticket  # noqa: E402
from test_scenarios import PROJECT, SPEC_BRANCH, Sim, handoff  # noqa: E402
from fake_github import FakeGitHubRunner  # noqa: E402

job = load("job", TPL / "tools/agents/job.py")
relay = load("relay", TPL / "tools/agents/relay.py")

RELAY_SIG = "implementer#1 · Fake · Model 1"
OTHER_SIG = "implementer#2 · Claude Code · Sonnet 5.5"
I1 = "implementer#1 · Claude Code · Sonnet 5.5"

FAKE_HARNESS = r'''
import json, os, sys, time
prompt_file, outdir = sys.argv[1], sys.argv[2]
n = len([f for f in os.listdir(outdir) if f.startswith("run-")]) + 1
json.dump({"env_sig": os.environ.get("AGENT_SIGNATURE"), "env_harness": os.environ.get("BATON_HARNESS"), "path": os.environ.get("PATH"),
           "gh_log": os.environ.get("BATON_GH_LOG"),
           "prompt": open(prompt_file).read(), "cwd": os.getcwd()}, open(os.path.join(outdir, f"run-{n}.json"), "w"))
print("CHILD-STDOUT-MARKER"); print("CHILD-STDERR-MARKER", file=sys.stderr)
words = os.path.join(outdir, "words")
if os.path.exists(words):
    print(open(words).read())
codes = os.path.join(outdir, "codes")
if os.path.exists(codes):
    c = open(codes).read().split()
    sys.exit(int(c[min(n, len(c)) - 1]))
if os.path.exists(os.path.join(outdir, "sleep")):
    import signal
    if os.path.exists(os.path.join(outdir, "stubborn")):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    open(os.path.join(outdir, "sleeping"), "w").write("x")
    time.sleep(60)
if os.path.exists(os.path.join(outdir, "hang")):
    import signal
    def on_int(*a):
        open(os.path.join(outdir, "got-sigint"), "w").write("x"); sys.exit(130)
    signal.signal(signal.SIGINT, on_int)
    open(os.path.join(outdir, "hanging"), "w").write("x")
    time.sleep(60)
if os.path.exists(os.path.join(outdir, "spawn")):
    import signal, subprocess
    def bye(*a): sys.exit(0)
    signal.signal(signal.SIGTERM, bye)          # the leader goes quietly; its group does not
    g = subprocess.Popen([sys.executable, "-c",
        "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"])
    open(os.path.join(outdir, "grandchild"), "w").write(str(g.pid))
    time.sleep(60)
'''


def capture_fds():
    """Point fds 1 and 2 at a file, so anything a child inherits from us would land there."""
    f = tempfile.TemporaryFile()
    saved = os.dup(1), os.dup(2)
    sys.stdout.flush(); sys.stderr.flush()
    os.dup2(f.fileno(), 1); os.dup2(f.fileno(), 2)

    def restore() -> str:
        sys.stdout.flush(); sys.stderr.flush()
        os.dup2(saved[0], 1); os.dup2(saved[1], 2)
        os.close(saved[0]); os.close(saved[1])
        f.seek(0)
        text = f.read().decode()
        f.close()
        return text
    return restore


class RelayBase(Sim):
    def setUp(self):
        super().setUp()
        self.proj = self.tmp / "proj"
        (self.proj / "docs/agents").mkdir(parents=True)
        (self.proj / "tools/agents/guard").mkdir(parents=True)
        (self.proj / "docs/agents/labels.json").write_text(json.dumps(LABELS))
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        self.out = self.tmp / "harness-out"
        self.out.mkdir()
        (self.tmp / "fake_harness.py").write_text(FAKE_HARNESS)
        self.write_project()
        self.write_project_md()
        self._cwd = os.getcwd()
        os.chdir(self.proj)
        self.addCleanup(os.chdir, self._cwd)
        self._popen, self._sleep = subprocess.Popen, time.sleep
        self.addCleanup(self.restore_patches)

    def restore_patches(self):
        subprocess.Popen, time.sleep = self._popen, self._sleep

    def write_project_md(self, extras="", smoke="- Fake verified 2026-11-16: passed harness ran, allowlist allows ticket.py"):
        """project.md as setup leaves it: Extras (`- <Extra> [roles]: <line>`) and the smoke result line the relay requires."""
        (self.proj / "docs/agents/project.md").write_text(
            f"# Project\n\n## Extras\n\n{extras}\n\n## Smoke test results\n\n{smoke}\n\n## Project-specific rules\n")

    def write_project(self, **extra):
        cmd = [sys.executable, str(self.tmp / "fake_harness.py"), "{prompt_file}", str(self.out)]
        cfg = dict(PROJECT, harness_commands={"Fake": cmd}, notify_command="notify-test {message}", **extra)
        (self.proj / "docs/agents/project.json").write_text(json.dumps(cfg))

    # drive the relay -------------------------------------------------------
    def relay(self, *argv, sig=RELAY_SIG):
        """relay.py start ..., through main(): returns (exit code, the relay's own stdout)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = relay.main(["start", "--as", sig, "--every", "0.01", *argv],
                            runner_factory=lambda root, dry: FakeGitHubRunner(self.g, dry))
        self.relay_err = err.getvalue()
        return rc, out.getvalue()

    def session(self, effect):
        """After each session's child exits, run `effect(n)`: the work the child couldn't do on the fake GitHub."""
        real, count = self._popen, [0]

        class P(real):
            def __init__(s, *a, **k):
                s.is_session = "AGENT_SIGNATURE" in (k.get("env") or {})  # only the relay's session child
                super().__init__(*a, **k)

            def wait(s, timeout=None):
                rc = super().wait(timeout)
                if s.is_session:
                    count[0] += 1
                    effect(count[0])
                return rc
        subprocess.Popen = P

    def idle_hook(self, fn, limit=50):
        """What the relay does while idle: `fn()` runs on each sleep. A relay that keeps idling past
        `limit` sleeps fails the test at once instead of spinning."""
        calls = [0]

        def sleeper(seconds):
            calls[0] += 1
            if calls[0] > limit:
                raise AssertionError("the relay kept idling")
            fn()
        time.sleep = sleeper

    def wait_for(self, path, seconds=6):
        """True once `path` exists. A thread that waits on the harness must give up: a broken relay never starts it,
        and a thread polling forever would hang the test (and the interpreter's exit) instead of failing it."""
        deadline = time.monotonic() + seconds
        while not path.exists():
            if time.monotonic() > deadline:
                return False
            self._sleep(0.05)
        return True

    def say_progress(self, n=2, sig=RELAY_SIG):
        self.g.raw_comment(n, ticket.format_comment("Note", "Worked on it.", sig))

    def stop_file(self):
        return relay.Files(self.proj, "implementer#1").stop

    def runs(self):
        return sorted(self.out.glob("run-*.json"))

    def record(self, n=1):
        return json.loads((self.out / f"run-{n}.json").read_text())

    def notes_on(self, n):
        return [c["body"] for c in self.g.items[n]["comments"] if c["body"].startswith("Note")]


class RelayLoop(RelayBase):
    def test_a_session_that_makes_progress_lets_the_relay_continue(self):
        self.plan()
        self.session(lambda n: self.say_progress())
        rc, out = self.relay("--max-jobs", "2")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.runs()), 2)
        self.assertEqual(self.status(2), ["in-progress"], "the relay claimed #2 before the session")
        claim = ticket.active_claim(self.g.items[2]["comments"])
        self.assertEqual(ticket.identity_of(ticket.parse_signature(claim["body"])), "implementer#1")
        first, second = self.record(1)["prompt"], self.record(2)["prompt"]
        self.assertIn("Build #2", first)
        self.assertIn("Resume #2", second, "holding the claim, the next job resumes it (no second claim)")
        for p in (first, second):
            self.assertIn("implementer#1", p)
            self.assertNotIn(" · ", p.splitlines()[0], "the prompt's identity line is bare")
            self.assertIn("Follow AGENTS.md; the skill the job names does the work", p)
            self.assertIn(".agents/skills/<name>/SKILL.md", p)
            self.assertIn("this one job", p)
            self.assertIn("hand off", p)
        self.assertEqual(len(ticket.keyword_comments(self.g.items[2]["comments"], "Claimed")), 1)
        wd = self.proj / ".work/relay/implementer#1"
        self.assertTrue((wd / "001.md").exists() and (wd / "001.log").exists() and (wd / "002.md").exists())

    def test_the_relay_prunes_to_the_projects_keep_session_logs(self):
        self.write_project(keep_session_logs=2)
        wd = self.proj / ".work/relay/implementer#1"
        wd.mkdir(parents=True, exist_ok=True)
        for n in range(1, 6):
            (wd / f"{n:03d}.md").write_text("prompt")
            (wd / f"{n:03d}.log").write_text("log")
        self.plan()
        self.session(lambda n: self.say_progress())
        rc, out = self.relay("--max-jobs", "1")
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(p.name for p in wd.glob("*.md")), ["005.md", "006.md"])

    def test_a_session_that_does_nothing_halts_the_relay_and_tells_the_owner(self):
        self.plan()
        rc, out = self.relay("--max-jobs", "6")
        self.assertEqual(rc, 3, out)
        self.assertRegex(out, r"HALTED: session ended without progress.*log \.work/relay/implementer#1/001\.log")
        self.assertEqual(len(self.g.notifications), 1)
        self.assertIn("halted: session ended without progress", self.g.notifications[0])
        self.assertIn("001.log", self.g.notifications[0])
        self.assertEqual(self.status(2), ["in-progress"], "the relay never releases a claim itself")
        self.assertTrue(any("Relay session ended without progress" in b for b in self.notes_on(2)))
        # rule (b): the halt note makes the claim stale; housekeeping releases it
        self.cc("stale", "--release")
        self.assertIn("(b)", self.last_output)
        self.assertEqual(self.status(2), ["ready-for-agent"])
        self.assertFalse(relay.Files(self.proj, "implementer#1").pid.exists(), "the lock is released on exit")

    def test_a_commit_on_the_ticket_branch_counts_as_progress(self):
        self.plan()
        self.session(lambda n: self.g.commit(self.branch_of(2), SPEC_BRANCH_NAME))
        rc, out = self.relay("--once")
        self.assertEqual(rc, 0, out)

    def test_sessions_that_progress_but_exit_non_zero_do_not_halt(self):
        self.plan()
        (self.out / "codes").write_text("1 1 1 0")
        self.session(lambda n: self.say_progress())
        rc, out = self.relay("--max-jobs", "4")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.runs()), 4)
        self.assertEqual(self.g.notifications, [])

    def test_a_session_with_no_progress_halts_with_the_logs_last_words_and_keeps_them_off_github_and_the_notifier(self):
        self.plan()
        (self.out / "words").write_text("working on it\nREFUSED: the cause is named here\nmodel unavailable: gone\n")
        rc, out = self.relay("--max-jobs", "2")
        self.assertEqual(rc, 3, out)
        for line in ("REFUSED: the cause is named here", "model unavailable: gone"):
            self.assertIn(line, out)
            self.assertIn(line, job.read_json(relay.Files(self.proj, "implementer#1").state)["result"])
            self.assertNotIn(line, self.g.notifications[0], "harness log text stays on this machine")
        self.assertIn("halted", self.g.notifications[0])
        self.assertIn(".log", self.g.notifications[0], "the owner is told where the log is")
        self.assertNotIn("working on it", out, "the last words are two lines at most")
        self.assertTrue(self.notes_on(2), "the halt is noted on the ticket")
        self.assertFalse(any(w in b for b in self.notes_on(2) for w in ("REFUSED", "model unavailable")),
                         "logs stay off GitHub")

    def test_last_words_are_the_last_refused_line_and_the_last_line_each_clipped(self):
        log = self.tmp / "x.log"
        log.write_text("REFUSED: first\nREFUSED: " + "x" * 400 + "\nmid\n\nend line \n\n")
        got = relay.last_words(log)
        self.assertIn("end line", got)
        self.assertNotIn("first", got)
        self.assertNotIn("mid", got)
        self.assertLess(len(got), 450)
        log.write_text("only line\n")
        self.assertEqual(relay.last_words(log), "only line")
        log.write_text("")
        self.assertEqual(relay.last_words(log), "")
        self.assertEqual(relay.last_words(self.tmp / "missing.log"), "")

    def test_one_failure_between_successes_does_not_halt(self):
        self.plan()
        (self.out / "codes").write_text("1 0 1")
        self.session(lambda n: self.say_progress())
        rc, out = self.relay("--max-jobs", "3")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.runs()), 3)

    def test_a_stop_file_finishes_the_session_then_exits_0(self):
        self.plan()
        def effect(n):
            self.say_progress()
            self.assertEqual(relay.main(["stop", "--as", RELAY_SIG],
                                        runner_factory=lambda r, d: FakeGitHubRunner(self.g)), 0)
        self.session(effect)
        rc, out = self.relay("--max-jobs", "5")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.runs()), 1)
        self.assertIn("stopped", out)
        self.assertFalse(relay.Files(self.proj, "implementer#1").pid.exists())

    def test_a_stop_file_ends_an_idle_relay(self):
        self.idle_hook(lambda: self.stop_file().write_text("stop"))
        rc, out = self.relay()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.runs(), [])

    def test_a_refused_claim_moves_on_without_running_a_session(self):
        self.plan()
        real = relay.ticket.cmd_claim

        def lose_the_race(ctx, a):
            relay.ticket.cmd_claim = real
            self.run_as(OTHER_SIG, "claim", str(a.number))           # another implementer got there first
            relay.ticket.cmd_claim = lose_the_race
            return real(ctx, a)
        relay.ticket.cmd_claim = lose_the_race
        self.addCleanup(setattr, relay.ticket, "cmd_claim", real)
        self.idle_hook(lambda: self.stop_file().write_text("stop"))
        rc, out = self.relay()
        self.assertEqual(rc, 0, out)
        self.assertIn("claim refused on #2", out)
        self.assertEqual(self.runs(), [], "no tokens spent on a job someone else holds")

    def test_watch_for_uses_the_branch_from_the_first_claim_after_a_rename(self):
        self.plan()
        ctx = ticket.Ctx(self.proj, FakeGitHubRunner(self.g), RELAY_SIG)
        self.oc("claim", "2")
        self.cc("release", "2")
        self.g.items[2]["title"] = "Cut chapters from units again"
        self.oc("claim", "2")
        self.assertIn("ticket/2-cut-chapters", self.last_output)
        self.assertNotIn("chapters-from-units-again", self.last_output)
        watch = relay.watch_for(ctx, "Build #2 (Cut chapters): steps/build.md.")
        self.assertEqual(watch.branches, ["ticket/2-cut-chapters"])

    def test_the_same_refused_job_is_not_retried_until_the_repo_changes(self):
        self.plan()
        calls = []
        def refuse(ctx, a):
            calls.append(a.number)
            raise ticket.ContractError("nope")
        relay.ticket.cmd_claim, real = refuse, relay.ticket.cmd_claim
        self.addCleanup(setattr, relay.ticket, "cmd_claim", real)
        ticks = [0]
        def idle():
            ticks[0] += 1
            if ticks[0] >= 3:
                self.stop_file().write_text("stop")
        self.idle_hook(idle)
        self.assertEqual(self.relay()[0], 0)
        self.assertEqual(calls, [2], "one attempt while nothing changed")

    def test_a_board_change_another_process_already_probed_still_reaches_the_relay(self):
        self.plan()
        ctx = ticket.Ctx(self.proj, FakeGitHubRunner(self.g), RELAY_SIG)
        rl = relay.Relay(ctx, relay.Files(self.proj, "implementer#1"), RELAY_SIG, 0.01)
        job, stamp = rl.wait_for_job({})
        self.g.tick()
        self.g.raw_comment(2, "Note\n\nthe board moved\n\n— orchestrator")
        other = ticket.Ctx(self.proj, FakeGitHubRunner(self.g), OTHER_SIG)       # another agent's `next`, with its own probe
        ticket.latest_update(other)
        ticket.next_job(other, "implementer")
        again, newer = rl.wait_for_job({job: stamp})
        self.assertEqual(again, job, "a job refused before the change is offered again")
        self.assertNotEqual(newer, stamp)

    def test_a_duplicate_identity_is_refused_with_exit_2(self):
        files = relay.Files(self.proj, "implementer#1")
        files.pid.write_text(str(os.getpid()))                        # a live process holds the lock
        rc, out = self.relay()
        self.assertEqual(rc, 2)
        self.assertIn("already running", self.relay_err)
        self.assertEqual(files.pid.read_text(), str(os.getpid()), "the holder's lock is untouched")
        def never(*a, **k):
            raise AssertionError("a duplicate relay must be refused before anything is started")
        real = relay.job.detach
        relay.job.detach = never
        self.addCleanup(setattr, relay.job, "detach", real)
        rc, _ = self.relay("--detach")
        self.assertEqual(rc, 2)

    def test_the_pid_lock_itself_refuses_a_second_holder(self):
        files = relay.Files(self.proj, "implementer#1")
        files.pid.write_text(str(os.getpid()))
        with self.assertRaises(relay.Refused):
            files.lock()
        files.pid.unlink()
        files.lock()
        self.assertEqual(files.holder(), os.getpid())
        files.unlock()
        self.assertFalse(files.pid.exists())

    def test_someone_elses_comment_is_not_progress(self):
        self.plan()
        self.session(lambda n: self.say_progress(sig=OTHER_SIG))
        rc, out = self.relay("--max-jobs", "3")
        self.assertEqual(rc, 3, out)

    def test_a_dead_holders_lock_is_taken_over(self):
        files = relay.Files(self.proj, "implementer#1")
        files.pid.write_text("999999")
        self.idle_hook(lambda: self.stop_file().write_text("stop"))
        self.assertEqual(self.relay()[0], 0)

    def test_bad_config_is_refused_with_exit_2(self):
        cases = {
            "no command for the harness": dict(harness_commands={}),
            "no placeholder": dict(harness_commands={"Fake": [sys.executable, "x.py"]}),
            "binary missing": dict(harness_commands={"Fake": ["/no/such/bin", "{prompt}"]}),
        }
        for name, cfg in cases.items():
            with self.subTest(name):
                self.write_project()
                pj = json.loads((self.proj / "docs/agents/project.json").read_text())
                pj.update(cfg)
                (self.proj / "docs/agents/project.json").write_text(json.dumps(pj))
                rc, out = self.relay()
                self.assertEqual((rc, out), (2, ""), self.relay_err)
                self.assertEqual(len(self.relay_err.strip().splitlines()), 1)
        self.write_project()
        self.assertEqual(self.relay(sig="orchestrator · Fake · M")[0], 2, "only implementers get a relay")
        self.assertEqual(self.relay(sig="Fake · M")[0], 2, "a bad signature")

    def test_a_harness_needs_a_passing_smoke_test_first(self):
        self.plan()
        for name, smoke in (("no line", ""),
                            ("a FAILED line", "- Fake FAILED 2026-11-16: passed harness ran; failed gh read"),
                            ("another harness's line", "- Claude Code verified 2026-11-16: passed everything")):
            with self.subTest(name):
                self.write_project_md(smoke=smoke)
                rc, out = self.relay("--once")
                self.assertEqual((rc, out), (2, ""))
                self.assertIn('tools/agents/setup smoke --harness "Fake"', self.relay_err)
                self.assertEqual(self.runs(), [])
        rc, _ = self.relay("--detach")
        self.assertEqual(rc, 2, "the detach path checks it too")
        self.write_project_md(smoke="- fake verified 2026-11-16: passed everything")
        self.session(lambda n: self.say_progress())
        self.assertEqual(self.relay("--once")[0], 0, "a verified line passes, whatever the case of the name")

    def test_a_command_without_a_placeholder_is_refused_exactly_as_the_smoke_test_would(self):
        for cmd in ([sys.executable, "x.py"], f"{sys.executable} x.py"):
            pj = json.loads((self.proj / "docs/agents/project.json").read_text())
            pj["harness_commands"] = {"Fake": cmd}
            (self.proj / "docs/agents/project.json").write_text(json.dumps(pj))
            self.assertEqual(self.relay()[0], 2)
            self.assertIn("placeholder", self.relay_err)
            with self.assertRaises(ValueError):
                relay.role_command({"harness_commands": {"X": cmd}}, "implementer", "do it", harness="X")

    def test_a_session_past_its_limit_is_killed_and_logged_and_progress_decides(self):
        self.plan()
        (self.out / "sleep").write_text("")
        self.session(lambda n: self.say_progress())
        t0 = time.time()
        rc, out = self.relay("--limit", "1", "--max-jobs", "2")
        self.assertLess(time.time() - t0, 30)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.runs()), 2)
        log = (self.proj / ".work/relay/implementer#1/001.log").read_text()
        self.assertIn("session killed at its limit", log)
        self.assertIn("session 001 done: exit 124, progress", out)

    def test_a_session_past_its_limit_with_no_progress_halts(self):
        self.plan()
        (self.out / "sleep").write_text("")
        rc, out = self.relay("--limit", "1", "--max-jobs", "5")
        self.assertEqual(rc, 3, out)
        self.assertIn("session ended without progress", out)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("session 00")]), 2)

    def test_a_session_that_ignores_sigterm_is_killed_after_the_grace(self):
        self.plan()
        (self.out / "sleep").write_text("")
        (self.out / "stubborn").write_text("")
        relay.KILL_GRACE = 0.3
        self.addCleanup(setattr, relay, "KILL_GRACE", 5)
        t0 = time.time()
        rc, out = self.relay("--limit", "1", "--once")
        self.assertLess(time.time() - t0, 30)
        self.assertEqual(rc, 3, out)
        self.assertIn("session killed at its limit", (self.proj / ".work/relay/implementer#1/001.log").read_text())

    def test_the_limit_is_passed_to_the_detached_relay_and_checked(self):
        started = []

        class Stub:
            pid = os.getpid()
            returncode = None
            def poll(self): return None
        def fake_detach(argv, log, cwd, env=None):
            started.append(argv)
            relay.Files(self.proj, "implementer#1").pid.write_text(str(os.getpid()))
            return Stub()
        real = relay.job.detach
        relay.job.detach = fake_detach
        self.addCleanup(setattr, relay.job, "detach", real)
        self.assertEqual(self.relay("--detach")[0], 0)
        self.assertEqual(started[0][started[0].index("--limit") + 1], "8h", "the default")
        relay.Files(self.proj, "implementer#1").pid.unlink()
        self.assertEqual(self.relay("--detach", "--limit", "90m")[0], 0)
        self.assertEqual(started[1][started[1].index("--limit") + 1], "90m")
        self.assertEqual(self.relay("--limit", "soon")[0], 2)

    def test_the_detached_child_keeps_the_harness_without_a_role_table(self):
        ctx = ticket.Ctx(self.proj, FakeGitHubRunner(self.g), RELAY_SIG)
        a = argparse.Namespace(every=0.01, limit="8h", harness=None)
        sig, files, role, harness = relay.preflight(ctx, ctx.sig, a.harness)
        argv = relay.detach_argv(ctx, a, sig, harness, None)  # the real argv builder, not a stub
        self.assertEqual(argv[argv.index("--as") + 1], "implementer#1", "the child gets the bare identity")
        self.assertEqual(argv[argv.index("--harness") + 1], "Fake")
        self.assertNotIn("·", " ".join(argv))
        child_sig = argv[argv.index("--as") + 1]
        child = argparse.Namespace(harness=argv[argv.index("--harness") + 1])
        child_ctx = ticket.Ctx(self.proj, FakeGitHubRunner(self.g), child_sig)
        self.assertEqual(relay.preflight(child_ctx, child_ctx.sig, child.harness)[3], "Fake",
                         "the child no longer refuses for lack of a harness")

    def test_a_zero_max_jobs_reaches_the_detached_child(self):
        ctx = ticket.Ctx(self.proj, FakeGitHubRunner(self.g), RELAY_SIG)
        a = argparse.Namespace(every=0.01, limit="8h", harness=None)
        sig, files, role, harness = relay.preflight(ctx, ctx.sig, a.harness)
        for n, want in ((0, "0"), (3, "3")):
            argv = relay.detach_argv(ctx, a, sig, harness, n)
            self.assertEqual(argv[argv.index("--max-jobs") + 1], want)
        self.assertNotIn("--max-jobs", relay.detach_argv(ctx, a, sig, harness, None))

    def test_a_detach_with_no_way_to_name_a_harness_is_refused(self):
        ctx = ticket.Ctx(self.proj, FakeGitHubRunner(self.g), "implementer#1")
        with self.assertRaises(relay.Refused) as cm:
            relay.preflight(ctx, ctx.sig, None)
        self.assertIn("no implementer harness: set roles.implementer in docs/agents/project.json", str(cm.exception))
        self.assertIn("or pass --harness <name>", str(cm.exception))

    def test_an_explicit_harness_names_the_child_when_roles_is_empty(self):
        ctx = ticket.Ctx(self.proj, FakeGitHubRunner(self.g), "implementer#1")
        a = argparse.Namespace(every=0.01, limit="8h", harness="Fake")
        sig, files, role, harness = relay.preflight(ctx, ctx.sig, a.harness)
        self.assertEqual(harness, "Fake")
        argv = relay.detach_argv(ctx, a, ticket.identity_of(sig), harness, None)
        self.assertEqual(argv[argv.index("--harness") + 1], "Fake")

    def test_a_string_model_args_is_shell_split_for_the_child(self):
        wrapper = self.tmp / "string_model_args.py"
        argv_log = self.tmp / "string-argv.json"
        wrapper.write_text(
            "import json, sys\n"
            f"json.dump(sys.argv[1:-2], open({str(argv_log)!r}, 'w'))\n"
            "sys.argv = [sys.argv[0]] + sys.argv[-2:]\n"
            f"exec(open({str(self.tmp / 'fake_harness.py')!r}).read())\n")
        pj = json.loads((self.proj / "docs/agents/project.json").read_text())
        pj["harness_commands"]["Fake"] = [sys.executable, str(wrapper), "{model_args}", "{prompt_file}", str(self.out)]
        pj["roles"] = {"implementer": {"harness": "Fake", "model": "m-fake", "effort": "high",
                                       "model_args": "-m m-fake#high --flag"}}
        (self.proj / "docs/agents/project.json").write_text(json.dumps(pj))
        self.plan()
        self.session(lambda n: self.say_progress())
        rc, out = self.relay("--once", sig="implementer#1")
        self.assertEqual(rc, 0, out + self.relay_err)
        self.assertEqual(json.loads(argv_log.read_text()), ["-m", "m-fake#high", "--flag"])

    def test_the_child_gets_the_signature_and_the_guard_first_on_path(self):
        self.plan()
        self.session(lambda n: self.say_progress())
        self.assertEqual(self.relay("--once")[0], 0)
        rec = self.record()
        self.assertEqual(rec["env_sig"], "implementer#1", "old long --as is stripped to the identity")
        self.assertEqual(rec["path"].split(os.pathsep)[0], str(self.proj / "tools/agents/guard"))
        self.assertEqual(Path(rec["cwd"]).resolve(), self.proj.resolve())

    def test_the_relay_passes_the_gh_log_variable_to_its_sessions(self):
        log = str(self.tmp / "session-gh.log")
        with mock.patch.dict(os.environ, {"BATON_GH_LOG": log}):
            self.plan()
            self.session(lambda n: self.say_progress())
            self.assertEqual(self.relay("--once")[0], 0)
        self.assertEqual(self.record()["gh_log"], log,
                         "relay sessions must log to the pilot's gh log too")

    def test_the_role_table_names_the_model_and_supplies_model_args(self):
        wrapper = self.tmp / "role_harness.py"
        argv_log = self.tmp / "role-argv.json"
        wrapper.write_text(
            "import json, os, sys\n"
            f"json.dump(sys.argv[1:-2], open({str(argv_log)!r}, 'w'))\n"
            "sys.argv = [sys.argv[0]] + sys.argv[-2:]\n"
            f"exec(open({str(self.tmp / 'fake_harness.py')!r}).read())\n")
        pj = json.loads((self.proj / "docs/agents/project.json").read_text())
        pj["harness_commands"]["Fake"] = [sys.executable, str(wrapper), "{model_args}", "{prompt_file}", str(self.out)]
        pj["roles"] = {"implementer": {"harness": "Fake", "model": "m-fake", "effort": "high",
                                       "model_args": ["-m", "m-fake#high"]}}
        (self.proj / "docs/agents/project.json").write_text(json.dumps(pj))
        self.plan()
        self.session(lambda n: self.say_progress())
        rc, out = self.relay("--once", sig="implementer#1")
        self.assertEqual(rc, 0, out + self.relay_err)
        self.assertIn("relay implementer#1: Fake, model m-fake, effort high", out)
        self.assertEqual(json.loads(argv_log.read_text()), ["-m", "m-fake#high"])
        self.assertEqual(self.record()["env_sig"], "implementer#1")

    def test_model_args_without_a_command_word_are_refused_at_preflight(self):
        pj = json.loads((self.proj / "docs/agents/project.json").read_text())
        pj["roles"] = {"implementer": {"harness": "Fake", "model": "m-fake", "effort": "high",
                                       "model_args": ["-m", "m-fake#high"]}}
        (self.proj / "docs/agents/project.json").write_text(json.dumps(pj))
        self.assertEqual(self.relay(), (2, ""))
        self.assertIn("{model_args}", self.relay_err)
        self.assertIn("roles.implementer.model_args is set", self.relay_err)

    def test_a_harness_command_can_be_a_string_with_an_inline_prompt(self):
        self.plan()
        pj = json.loads((self.proj / "docs/agents/project.json").read_text())
        pj["harness_commands"] = {"fake": f"{sys.executable} -c \"import sys; print(len(sys.argv[1]))\" {{prompt}}"}
        (self.proj / "docs/agents/project.json").write_text(json.dumps(pj))
        self.session(lambda n: self.say_progress())
        rc, out = self.relay("--once")
        self.assertEqual(rc, 0, out + self.relay_err)
        log = (self.proj / ".work/relay/implementer#1/001.log").read_text().strip()
        self.assertGreater(int(log), 100, "the prompt text itself went to the command")

    def test_the_prompt_carries_the_implementer_extras_lines_setup_wrote(self):
        self.plan()
        self.write_project_md(extras=(
            '- Playwright [implementer, reviewer]: When checking a web or UI change, use the browser to explore.\n'
            '- Context7 [orchestrator]: Check docs with Context7 first.\n'
            '- Context7 [implementer]: Before calling an unfamiliar library API, look it up in Context7.\n'
            '- DeepWiki [reviewer]: Ask DeepWiki about external projects.\n'
            '- Context7 [implementer]: none (applies automatically once installed)'))
        self.session(lambda n: self.say_progress())
        self.assertEqual(self.relay("--once")[0], 0)
        prompt = self.record()["prompt"]
        self.assertIn("- When checking a web or UI change, use the browser to explore.", prompt)
        self.assertIn("- Before calling an unfamiliar library API, look it up in Context7.", prompt)
        self.assertNotIn("Check docs with Context7 first", prompt, "an orchestrator line")
        self.assertNotIn("DeepWiki", prompt, "a reviewer-only line")
        self.assertNotIn("none (", prompt, "a line with no text is not a session-start line")

    def test_the_relay_and_setup_share_one_extras_parser_and_one_command_rule(self):
        src = (TPL / "tools/agents/relay.py").read_text()
        self.assertIn("extras_lines(files.root", src)
        self.assertIn("role_command(", src)
        self.assertNotIn("build_command", src, "one way to launch a role: harness.role_command")
        self.assertNotIn("def parse_extras", src)
        self.assertNotIn('"{prompt}" in', src, "the placeholder rule lives in harness.py")

    def test_no_extras_section_adds_nothing(self):
        self.plan()
        self.session(lambda n: self.say_progress())
        self.assertEqual(self.relay("--once")[0], 0)
        self.assertNotIn("Session-start instructions", self.record()["prompt"])

    def test_the_first_sigint_lets_the_session_finish_and_the_second_reaches_the_child(self):
        self.plan()
        (self.out / "hang").write_text("")
        sent = []

        def interrupt():
            if not self.wait_for(self.out / "hanging"):
                return                                  # the child never started: the asserts below fail
            for _ in range(2):
                os.kill(os.getpid(), signal.SIGINT)
                sent.append(1)
                time.sleep(0.6)
                if _ == 0:
                    self.assertFalse((self.out / "got-sigint").exists(), "the first interrupt doesn't touch the child")
        t = threading.Thread(target=interrupt, daemon=True)
        t.start()
        rc, out = self.relay()
        t.join(8)
        self.assertFalse(t.is_alive(), "the interrupting thread finished")
        self.assertEqual(len(sent), 2, "both interrupts were sent: the child started")
        self.assertEqual(rc, 0, out)
        self.assertTrue((self.out / "got-sigint").exists(), "the second interrupt reached the child")
        self.assertIn("second interrupt", out)
        self.assertEqual(self.status(2), ["in-progress"], "the claim is left for rule (b) or the owner")

    def test_the_first_sigint_alone_waits_for_the_session_then_stops(self):
        self.plan()
        self.session(lambda n: (self.say_progress(), os.kill(os.getpid(), signal.SIGINT)))
        rc, out = self.relay("--max-jobs", "5")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.runs()), 1)

    # D2: no orchestrator bloat ----------------------------------------------
    def test_child_output_never_reaches_the_relays_own_output(self):
        self.plan()
        self.session(lambda n: self.say_progress())
        restore = capture_fds()
        try:
            rc, out = self.relay("--once")
        finally:
            fd_output = restore()
        self.assertEqual(rc, 0)
        for text in (out, self.relay_err, fd_output):
            self.assertNotIn("CHILD-STDOUT-MARKER", text)
            self.assertNotIn("CHILD-STDERR-MARKER", text)
        log = (self.proj / ".work/relay/implementer#1/001.log").read_text()
        self.assertIn("CHILD-STDOUT-MARKER", log)
        self.assertIn("CHILD-STDERR-MARKER", log, "stderr goes to the same log")
        self.assertLess(max(len(l) for l in out.splitlines()), 201)

    def test_start_detach_prints_one_bounded_line(self):
        started = []

        class Stub:
            pid = os.getpid()
            returncode = None
            def poll(self): return None
        def fake_detach(argv, log, cwd, env=None):
            started.append((argv, log))
            relay.Files(self.proj, "implementer#1").pid.write_text(str(os.getpid()))
            return Stub()
        real = relay.job.detach
        relay.job.detach = fake_detach
        self.addCleanup(setattr, relay.job, "detach", real)
        rc, out = self.relay("--detach", "--max-jobs", "3")
        self.assertEqual(rc, 0)
        started_lines = [l for l in out.splitlines() if "relay implementer#1 started" in l]
        self.assertEqual(len(started_lines), 1, out)
        self.assertLessEqual(len(started_lines[0]), 201)
        self.assertIn("relay implementer#1: Fake, model Model 1, effort default", out,
                      "the start line names the harness, model and effort")
        self.assertIn("relay implementer#1 started", out)
        self.assertIn(".work/relay/implementer#1/relay.log", out)
        argv, log = started[0]
        self.assertNotIn("--detach", argv)
        self.assertEqual(argv[argv.index("--max-jobs") + 1], "3")
        self.assertEqual(log.name, "relay.log")

    def test_relay_log_is_capped_and_status_is_one_line_per_relay(self):
        wd = self.proj / ".work/relay/implementer#1"
        wd.mkdir(parents=True)
        (wd / "001.log").write_text("".join(f"line {i} " + "x" * 400 + "\n" for i in range(500)))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(relay.main(["log", "--as", "implementer#1"]), 0)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1 + 20, "a header and the default 20 lines")
        self.assertTrue(lines[-1].startswith("line 499"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            relay.main(["log", "--as", "implementer#1", "--tail", "100000"])
        self.assertEqual(len(out.getvalue().splitlines()), 1 + 100)
        self.assertTrue(all(len(l) <= 300 for l in out.getvalue().splitlines()))
        files = relay.Files(self.proj, "implementer#1")
        files.update(state="halted", result="session ended without progress", log=".work/relay/implementer#1/001.log")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            relay.main(["status"])
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        self.assertIn("not running · halted: session ended without progress", out.getvalue())
        files.pid.write_text(str(os.getpid()))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            relay.main(["status"])
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        self.assertIn(f"pid {os.getpid()}", out.getvalue())

    def test_a_gh_read_is_retried_with_growing_sleeps(self):
        calls, sleeps = [], []
        real_sleep = time.sleep
        def flaky():
            calls.append(1)
            if len(calls) < 4:
                raise ticket.ContractError("gh down")
            return "ok"
        time.sleep = lambda s: sleeps.append(s)
        try:
            self.assertEqual(relay.gh_read(flaky), "ok")
        finally:
            time.sleep = real_sleep
        self.assertEqual(len(calls), 4)
        self.assertEqual(sleeps, [30, 60, 120])

    def test_a_persistent_gh_error_halts_with_a_signed_note_on_the_claim(self):
        self.plan()
        real = relay.snapshot
        def boom(ctx, ident, watch):
            raise ticket.ContractError("gh down")
        relay.snapshot = boom
        self.addCleanup(setattr, relay, "snapshot", real)
        real_sleep = time.sleep
        time.sleep = lambda s: None
        self.addCleanup(setattr, time, "sleep", real_sleep)
        rc, out = self.relay()
        self.assertEqual(rc, 3, out)
        self.assertIn("GitHub check failed", out)
        notes = self.notes_on(2)
        self.assertTrue(any("Relay halted" in b for b in notes), notes)
        self.assertTrue(any(ticket.parse_signature(b) for b in notes), "the halt note is signed")

    def test_a_refused_claim_without_a_stamp_backs_off(self):
        self.plan()
        ctx = ticket.Ctx(self.proj, FakeGitHubRunner(self.g), RELAY_SIG)
        files = relay.Files(self.proj, "implementer#1")
        rl = relay.Relay(ctx, files, RELAY_SIG, 0.01)
        answers = [("Build #2 (x): steps/build.md.", None)] * 2 + [(None, None)]
        rl.wait_for_job = lambda refused: answers.pop(0)
        sleeps = []
        rl.sleep = lambda seconds: sleeps.append(seconds)
        real = relay.ticket.cmd_claim
        def refuse(ctx, a):
            raise ticket.ContractError("nope")
        relay.ticket.cmd_claim = refuse
        try:
            self.assertEqual(rl.loop(None), 0)
        finally:
            relay.ticket.cmd_claim = real
        self.assertIn(0.01, sleeps, "a refusal with no stamp must sleep before retrying")

    def test_the_limit_kills_processes_the_session_left_behind(self):
        self.plan()
        (self.out / "spawn").write_text("")
        relay.KILL_GRACE = 0.3
        self.addCleanup(setattr, relay, "KILL_GRACE", 5)
        self.session(lambda n: self.say_progress())
        rc, out = self.relay("--limit", "1", "--once")
        self.assertEqual(rc, 0, out)
        for _ in range(100):
            if (self.out / "grandchild").exists():
                break
            time.sleep(0.05)
        pid = int((self.out / "grandchild").read_text())
        self.addCleanup(lambda: job.kill_group(pid, signal.SIGKILL))
        for _ in range(100):
            if not job.pid_alive(pid):
                break
            time.sleep(0.05)
        self.assertFalse(job.pid_alive(pid), "the group was killed though its leader exited first")

    def test_sigterm_kills_the_session_group_and_stops_the_relay(self):
        self.plan()
        (self.out / "spawn").write_text("")
        relay.KILL_GRACE = 0.3
        self.addCleanup(setattr, relay, "KILL_GRACE", 5)
        def term():
            if self.wait_for(self.out / "grandchild"):
                os.kill(os.getpid(), signal.SIGTERM)
        t = threading.Thread(target=term, daemon=True)
        t.start()
        try:
            rc, out = self.relay()
        finally:
            t.join(5)
        self.assertEqual(rc, 0, out)
        self.assertIn("SIGTERM", out)
        pid = int((self.out / "grandchild").read_text())
        self.addCleanup(lambda: job.kill_group(pid, signal.SIGKILL))
        for _ in range(100):
            if not job.pid_alive(pid):
                break
            time.sleep(0.05)
        self.assertFalse(job.pid_alive(pid), "SIGTERM ended the session's group")

    def test_logs_sort_numerically_and_old_sessions_are_pruned(self):
        wd = self.proj / ".work/relay/implementer#1"
        wd.mkdir(parents=True, exist_ok=True)
        for n in list(range(1, 52)) + [999, 1000]:
            (wd / f"{n:03d}.md").write_text("prompt")
            (wd / f"{n:03d}.log").write_text(f"session {n}")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(relay.main(["log", "--as", "implementer#1"]), 0)
        self.assertIn("session 1000", out.getvalue())
        self.assertNotIn("session 999", out.getvalue())
        files = relay.Files(self.proj, "implementer#1")
        files.prune()
        logs = sorted(p.name for p in wd.glob("*.log") if p.name != "relay.log")
        self.assertEqual(len(logs), 20)
        self.assertIn("1000.log", logs)
        self.assertNotIn("001.log", logs)
        self.assertEqual(len(list(wd.glob("*.md"))), 20)


SPEC_BRANCH_NAME = "spec/1-chapters-from-units"




class RunTheBatchJob(RelayBase):
    """`next --role implementer`: one session runs a batch; tickets aren't offered to a relay separately."""

    def ctx(self, sig):
        c = ticket.Ctx.__new__(ticket.Ctx)
        c.root, c.r, c.sig, c.labels, c.project = self.proj, FakeGitHubRunner(self.g), sig, LABELS, PROJECT
        return c

    def relay_job(self, sig=RELAY_SIG):
        return ticket.next_job(self.ctx(sig), "implementer", relay=True)

    def three(self):
        self.plan()
        self.cc("new", "--title", "Trim titles", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.cc("check", "4", "--promote")

    def start(self, tickets="2,4"):
        self.batch_start(tickets)
        return self.last_output.strip()

    def test_a_started_batch_is_one_job_with_the_target(self):
        self.three()
        target = self.start()
        want = (f"Run the batch on spec #1 (target {target}): run bt-implement-spec (`ticket.py batch next 1` lists the frontier).")
        self.assertEqual(self.relay_job(), want)
        self.assertEqual(self.next_for(OTHER_SIG, "implementer"), want, "an interactive implementer sees it too")

    def test_a_relay_is_never_offered_a_batch_ticket_as_a_build_job(self):
        self.three()
        self.start("2")
        self.assertTrue(self.relay_job().startswith("Run the batch"))
        self.g.items[2]["labels"] = {"needs-info"}                 # handed off stuck: the batch is over
        self.oc("note", "1", "--keyword", "Batch report", "--file", self.file("Done."))
        self.assertNotIn("#2", self.relay_job() or "", "reported: no batch job, and #2 is not a 'Build' job for a relay")
        self.assertNotIn("Run the batch", self.relay_job() or "")

    def test_a_relay_still_gets_build_jobs_outside_the_batch(self):
        self.three()
        self.start("2")                                            # #4 is not in the batch
        self.g.items[2]["labels"] = {"needs-info"}                 # handed off stuck: the batch is over
        self.oc("note", "1", "--keyword", "Batch report", "--file", self.file("Done."))
        self.assertIn("Build #4", self.relay_job())

    def test_interactive_implementers_keep_build_jobs_in_a_batch(self):
        self.three()
        self.start()
        self.run_as(I1, "claim", "2")                              # someone is running it now
        self.assertIn("Build #4", self.next_for(OTHER_SIG, "implementer"),
                      "the batch job is hidden from interactive sessions once a claim is held; Build jobs stay")
        self.assertTrue(self.relay_job().startswith("Run the batch"), "a relay session still runs the whole batch")

    def test_no_batch_job_when_every_ticket_has_landed_or_waits_on_the_owner(self):
        self.three()
        self.start()
        for n, label in ((2, "landed-on-integration"), (4, "needs-info")):
            self.g.items[n]["labels"] = {label}
        self.assertNotIn("Run the batch", self.relay_job() or "")

    def test_no_batch_job_after_the_batch_ends(self):
        self.three()
        self.start()
        self.oc("note", "1", "--keyword", "Batch report", "--file", self.file("Done."))
        self.cc("batch", "end", "--tickets", "2,4", "--spec", "1", "--probes", "pytest -q green 1/1")
        self.assertNotIn("Run the batch", self.relay_job() or "")

    def test_the_batch_job_comes_first_for_a_relay_that_holds_a_claim(self):
        self.three()
        self.start()
        self.run_as(RELAY_SIG, "claim", "2")
        self.assertTrue(self.relay_job().startswith("Run the batch"))
        self.assertTrue(self.next_for(RELAY_SIG, "implementer").startswith("Resume #2"),
                        "interactively, your own claim still comes first")

    def test_the_batch_job_beats_a_ready_batch_merge_for_a_relay(self):
        from test_scenarios import pr_body
        self.three()
        target = self.start()
        self.run_as(RELAY_SIG, "claim", "2")
        branch = self.branch_of(2)
        self.g.commit(branch, target)
        pr = self.g.open_pr(f"{branch}: change", pr_body(2, 1, RELAY_SIG), branch, target)
        self.run_as(RELAY_SIG, "handoff", "2", "--file", self.file(self.done(pr)))
        self.assertTrue(self.next_for(RELAY_SIG, "implementer").startswith(f"Merge PR #{pr} "),
                        "interactively, your own ready merge comes first")
        self.assertTrue(self.relay_job().startswith("Run the batch"), "the relay session merges it as part of the batch")

    def test_the_relay_runs_one_session_for_the_batch_and_watches_its_branches(self):
        self.three()
        target = self.start()
        self.session(lambda n: self.g.commit(target, SPEC_BRANCH_NAME))
        rc, out = self.relay("--once")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.runs()), 1)
        self.assertIn(f"Run the batch on spec #1 (target {target})", self.record()["prompt"])
        self.assertEqual(self.status(2), ["ready-for-agent"], "no claim is made for a batch job")

    def test_a_halted_batch_session_notes_its_claimed_tickets(self):
        self.three()
        self.start()
        self.run_as(I1, "claim", "2")
        rc, out = self.relay("--max-jobs", "6")
        self.assertEqual(rc, 3, out)
        self.assertTrue(any("Relay session ended without progress" in b for b in self.notes_on(2)))
        self.assertEqual(self.notes_on(4), [], "no claim, no note")
        self.assertEqual(self.notes_on(1), [])
        self.cc("stale")
        self.assertIn("#2", self.last_output)
        self.assertIn("(b)", self.last_output)


class StaleClaims(Sim):
    """Activity, not time: (a) the batch ended, (b) the relay halted, (c) the claimant moved on."""

    def three(self):
        self.plan()
        self.cc("new", "--title", "Trim titles", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.cc("check", "4", "--promote")

    def stale(self, *args):
        self.cc("stale", *args)
        return self.last_output

    def test_time_alone_never_makes_a_claim_stale(self):
        self.plan()
        self.oc("claim", "2")
        self.g.tick(24 * 60 * 30)
        self.assertEqual(self.stale("--release"), "No stale claims.\n")
        self.assertEqual(self.status(2), ["in-progress"])

    def test_a_claim_is_stale_when_its_batch_ended_with_no_handoff(self):          # rule (a)
        self.three()
        self.batch_start("2,4")
        self.oc("claim", "2")
        self.assertEqual(self.stale(), "No stale claims.\n", "the batch is still running")
        self.cc("batch", "end", "--tickets", "2,4", "--spec", "1", "--probes", "pytest -q green 1/1")
        out = self.stale("--release")
        self.assertIn("#2", out)
        self.assertIn("(a)", out)
        self.assertEqual(self.status(2), ["ready-for-agent"])
        self.oc("claim", "2")                                                        # claimable again, and not stale
        self.assertEqual(self.stale(), "No stale claims.\n", "a claim made after the batch ended is not rule (a)")

    def test_a_claim_is_stale_after_the_relay_halted(self):                          # rule (b)
        self.plan()
        self.oc("claim", "2")
        self.g.raw_comment(2, ticket.format_comment("Note", "Relay session ended without progress: nothing new.", SIG_OC))
        out = self.stale("--release")
        self.assertIn("(b)", out)
        self.assertEqual(self.status(2), ["ready-for-agent"])

    def test_a_relay_note_is_forgiven_once_the_claimant_works_again(self):
        self.plan()
        self.oc("claim", "2")
        self.g.raw_comment(2, ticket.format_comment("Note", "Relay halted: 2 sessions in a row failed.", SIG_OC))
        self.g.raw_comment(2, ticket.format_comment("Note", "Back at it.", SIG_OC))
        self.assertEqual(self.stale(), "No stale claims.\n")

    def test_an_ordinary_note_is_not_a_relay_halt(self):
        self.plan()
        self.oc("claim", "2")
        self.g.raw_comment(2, ticket.format_comment("Note", "Relays are fun.", SIG_OC))
        self.g.raw_comment(2, "Note\n\nRelay halted: forged by an unsigned comment.")
        self.assertEqual(self.stale(), "No stale claims.\n")

    def test_a_claim_is_stale_when_the_claimant_moved_on(self):                       # rule (c)
        self.three()
        self.oc("claim", "2")
        self.oc("claim", "4")
        out = self.stale()
        self.assertIn("#2", out)
        self.assertIn("(c)", out)
        self.assertNotIn("#4", out, "the newest claim is the one in hand")
        self.oc("note", "2", "--keyword", "Note", "--file", self.file("Still on this one."))
        self.assertEqual(self.stale(), "No stale claims.\n", "signed activity after moving on keeps the claim")

    def test_a_done_handoff_on_another_ticket_is_moving_on(self):
        self.three()
        pr = self.claim_and_pr(4, handoff_now=False)
        self.oc("claim", "2")
        self.assertNotIn("#2", self.stale(), "#4 is the older claim, so it is the one that moved on")
        self.oc("handoff", "4", "--file", self.file(self.done(pr)))
        out = self.stale()
        self.assertIn("#2", out)
        self.assertIn("(c)", out)

    def test_a_partial_handoff_on_another_ticket_is_not_moving_on(self):
        self.three()
        self.claim_and_pr(4, handoff_now=False)
        self.oc("claim", "2")
        b = self.branch_of(4)
        self.oc("handoff", "4", "--file", self.file(handoff("partial", state=f"branch {b} @ {self.g.heads[b]}")))
        self.assertEqual(self.stale(), "No stale claims.\n")

    def test_rule_c_does_not_apply_inside_a_running_batch(self):
        self.three()
        self.batch_start("2,4")
        self.oc("claim", "2")
        self.oc("claim", "4")
        self.assertEqual(self.stale("--release"), "No stale claims.\n", "a batch session works several tickets at once")
        self.assertEqual(self.status(2), ["in-progress"])

    def test_a_halted_relay_in_a_running_batch_still_frees_its_claims(self):
        self.three()
        self.batch_start("2,4")
        self.oc("claim", "2")
        self.g.raw_comment(2, ticket.format_comment("Note", "Relay halted: x.", SIG_OC))
        self.assertIn("(b)", self.stale("--release"))

    def test_the_audit_no_longer_reads_stale_hours(self):
        self.plan()
        self.oc("claim", "2")
        self.g.tick(24 * 60 * 30)
        self.assertEqual(self.audit(), [])
        mentions = [str(p.relative_to(TPL.parent)) for p in [*template_files(), TPL.parent / "README.md"]
                    if p.is_file() and p.suffix in {".py", ".md", ".json", ""} and "stale_claim_hours" in p.read_text(errors="ignore")
                    and p.name != "project.py"]       # setup/project.py's RETIRED_KEYS names it so sync can remove it
        self.assertEqual(mentions, [], "stale_claim_hours is gone from the template and README")


class RelayWorktrees(RelayBase):
    def test_stop_all_with_no_relays_is_not_refused(self):
        os.chdir(self.proj)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(relay.main(["stop", "--all"]), 0)
        self.assertNotIn("REFUSED", out.getvalue() + err.getvalue())

    def test_relay_state_lock_status_and_stop_are_machine_wide(self):
        (self.proj / "tools/agents/guard/gh").write_text("# stub\n")
        subprocess.run(["git", "-C", str(self.proj), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.proj), "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-qm", "init"], check=True)
        other = self.tmp / "proj-other"
        subprocess.run(["git", "-C", str(self.proj), "worktree", "add", "-q", "--detach", str(other)], check=True)
        files = relay.Files(self.proj, "implementer#1")
        files.lock()                                      # a relay started in the first worktree
        files.update(state="running", job="Build #2", started=time.time())
        self.assertEqual(job.state_dir(self.proj, "relay", per_worktree=False),
                         job.state_dir(other, "relay", per_worktree=False))
        self.assertNotEqual(job.state_dir(self.proj, "jobs"), job.state_dir(other, "jobs"))
        os.chdir(other)
        rc, _ = self.relay()                              # a second start with the same identity
        self.assertEqual(rc, 2)
        self.assertIn("already running", self.relay_err)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(relay.main(["status"]), 0)
        self.assertIn("implementer#1", out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(relay.main(["stop", "--as", RELAY_SIG]), 0)
        self.assertTrue(files.stop.exists(), "stop from the sibling worktree reaches the shared stop file")
        files.unlock()


# ---------------------------------------------------------------------------

class HardTickets(RelayBase):
    """Contract 6.3: a ladder or 'hard' ticket runs the session at roles.implementer.hard."""

    def setup_hard(self):
        wrapper = self.tmp / "hard_harness.py"
        log = self.tmp / "hard-argv.json"
        wrapper.write_text(
            "import json, sys\n"
            f"json.dump(sys.argv[1:-2], open({str(log)!r}, 'w'))\n"
            "sys.argv = [sys.argv[0]] + sys.argv[-2:]\n"
            f"exec(open({str(self.tmp / 'fake_harness.py')!r}).read())\n")
        pj = json.loads((self.proj / "docs/agents/project.json").read_text())
        pj["harness_commands"]["Fake"] = [sys.executable, str(wrapper), "{model_args}", "{prompt_file}", str(self.out)]
        pj["roles"] = {"implementer": {
            "harness": "Fake", "model": "m-fake", "effort": "high", "model_args": ["-m", "m-fake#high"],
            "hard": {"model": "m-hard", "effort": "xhigh", "model_args": ["-m", "m-hard#xhigh"]}}}
        (self.proj / "docs/agents/project.json").write_text(json.dumps(pj))
        return log

    def run_one(self):
        self.session(lambda n: self.say_progress())
        return self.relay("--once", sig="implementer#1")

    def test_a_ladder_ticket_uses_the_hard_model_and_logs_it(self):
        log = self.setup_hard()
        self.plan()
        self.g.raw_comment(2, ticket.format_comment("Ladder", "first ladder", SIG_CC))
        rc, out = self.run_one()
        self.assertEqual(rc, 0, out + self.relay_err)
        self.assertIn("relay implementer#1: hard ticket #2: m-hard, effort xhigh", out)
        self.assertEqual(json.loads(log.read_text()), ["-m", "m-hard#xhigh"])

    def test_a_hard_label_uses_the_hard_model(self):
        log = self.setup_hard()
        self.plan()
        self.g.raw_label(2, "hard")
        rc, out = self.run_one()
        self.assertEqual(rc, 0, out + self.relay_err)
        self.assertIn("relay implementer#1: hard ticket #2: m-hard, effort xhigh", out)
        self.assertEqual(json.loads(log.read_text()), ["-m", "m-hard#xhigh"])

    def test_an_ordinary_ticket_keeps_the_base_role(self):
        log = self.setup_hard()
        self.plan()
        rc, out = self.run_one()
        self.assertEqual(rc, 0, out + self.relay_err)
        self.assertNotIn("hard ticket", out)
        self.assertEqual(json.loads(log.read_text()), ["-m", "m-fake#high"])

    def test_hard_model_args_still_need_a_command_placeholder(self):
        self.setup_hard()
        pj = json.loads((self.proj / "docs/agents/project.json").read_text())
        pj["roles"]["implementer"]["model_args"] = []          # only the hard role has argv words
        pj["harness_commands"]["Fake"] = [sys.executable, str(self.tmp / "fake_harness.py"), "{prompt_file}", str(self.out)]
        (self.proj / "docs/agents/project.json").write_text(json.dumps(pj))
        self.assertEqual(self.relay()[0], 2)
        self.assertIn("{model_args}", self.relay_err)


class JobHelper(unittest.TestCase):
    """job.py against a real temporary git repo and real child processes."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        (self.root / "docs/agents").mkdir(parents=True)
        self._cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, self._cwd)
        self.addCleanup(self.kill_all)

    def kill_all(self):
        for sp in job.state_dir(self.root, "jobs").glob("*.json"):
            st = job.read_json(sp)
            for key in ("child", "runner"):
                if st.get(key) and "exit" not in st:
                    job.kill_group(st[key], signal.SIGKILL)

    def job(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = job.main(list(argv))
        self.err = err.getvalue()
        return rc, out.getvalue()

    def py(self, code):
        return [sys.executable, "-c", code]

    def commit(self, name="f", text="x\n"):
        (self.root / name).write_text(text)
        subprocess.run(["git", "-C", str(self.root), "add", "-A"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-qm", "init"], check=True, capture_output=True)
        return subprocess.run(["git", "-C", str(self.root), "rev-parse", "HEAD"],
                              capture_output=True, text=True).stdout.strip()

    def verify_project(self, command="pytest -q"):
        (self.root / "docs/agents/project.json").write_text(json.dumps({"verify_command": command}))

    def test_a_verify_job_records_a_passing_receipt_for_the_head(self):
        self.verify_project("echo 41 passed")
        sha = self.commit()
        rc, out = self.job("verify")
        self.assertEqual(rc, 0, out + self.err)
        rc, out = self.job("wait", "verify", "--max", "30")
        self.assertIn(f"receipt: {sha[:7]} pass", out)
        rec = job.read_json(job.receipts_dir(self.root) / f"{sha}.json")
        self.assertEqual(rec["sha"], sha)
        self.assertEqual(rec["command"], "echo 41 passed")
        self.assertEqual(rec["exit"], 0)
        self.assertFalse(rec["dirty"])
        self.assertEqual(rec["dirty_files"], [])
        self.assertEqual(rec["last_line"], "41 passed")
        self.assertEqual(rec["worktree"], str(self.root))
        self.assertTrue(rec["finished"])
        self.assertIsNotNone(job.passing_receipt(self.root, sha[:7]), "short shas work too")

    def test_revert_check_starts_ticket_py_revert_check_as_a_job(self):
        self.commit()
        rc, out = self.job("revert-check", "261")
        self.assertEqual(rc, 0, out + self.err)
        self.assertIn("started revert-check-261", out)
        st = job.read_json(job.job_paths(self.root, "revert-check-261")[0])
        self.assertEqual(st["cmd"], [sys.executable, str(TPL / "tools/agents/ticket.py"), "revert-check", "261"])
        self.assertNotIn("verify", st, "a revert-check job earns no verify receipt")

    def test_revert_check_without_a_pr_passes_base_and_head_and_refuses_other_mixes(self):
        self.commit()
        rc, out = self.job("revert-check", "--base", "origin/main", "--head", "HEAD")
        self.assertEqual(rc, 0, out + self.err)
        st = job.read_json(job.job_paths(self.root, "revert-check-HEAD")[0])
        self.assertEqual(st["cmd"], [sys.executable, str(TPL / "tools/agents/ticket.py"), "revert-check",
                                     "--base", "origin/main", "--head", "HEAD"])
        self.job("wait", "revert-check-HEAD", "--max", "30")
        for argv in (("revert-check",), ("revert-check", "--base", "x"), ("revert-check", "7", "--base", "x", "--head", "y")):
            self.assertEqual(self.job(*argv)[0], 2, argv)
            self.assertIn("give a PR number", self.err)

    def test_each_prs_revert_check_is_its_own_job_and_a_second_start_for_the_same_pr_names_the_wait(self):
        self.commit()
        self.assertEqual(self.job("run", "--name", "revert-check-261", "--", *self.py("import time; time.sleep(30)"))[0], 0)
        self.assertEqual(self.job("revert-check", "262")[0], 0, "another PR's review must not wait on this one" + self.err)
        self.assertEqual(self.job("revert-check", "261")[0], 2)
        self.assertIn("job.py wait revert-check-261", self.err)

    def test_merge_starts_ticket_py_merge_as_a_job_with_merges_own_arguments(self):
        self.commit()
        rc, out = self.job("merge", "5", "--owner-go-ahead", "ok")
        self.assertEqual(rc, 0, out + self.err)
        self.assertIn("started merge", out)
        st = job.read_json(job.job_paths(self.root, "merge")[0])
        self.assertEqual(st["cmd"], [sys.executable, str(TPL / "tools/agents/ticket.py"), "merge", "5", "--owner-go-ahead", "ok"])
        self.assertNotIn("verify", st, "a merge job earns no verify receipt")

    def test_verify_runs_the_project_command_through_a_shell(self):
        self.verify_project("echo one && echo 41 passed")
        sha = self.commit()
        self.assertEqual(self.job("verify", "--limit", "30")[0], 0)
        rc, out = self.job("wait", "verify", "--max", "30")
        self.assertIn(f"receipt: {sha[:7]} pass", out)
        rec = job.read_receipt(self.root, sha)
        self.assertEqual(rec["command"], "echo one && echo 41 passed")
        self.assertEqual(rec["last_line"], "41 passed", "&& and pipes work through sh -c")

    def test_job_and_the_merge_gate_share_one_receipt_and_duration_copy(self):
        for name in ("receipts_dir", "read_receipt", "passing_receipt", "parse_duration"):
            self.assertIs(getattr(job, name), getattr(ticket, name), f"{name} has two copies")
        self.verify_project("echo 41 passed")
        sha = self.commit()
        self.job("verify")
        self.job("wait", "verify", "--max", "30")
        self.assertIsNotNone(ticket.passing_receipt(self.root, sha), "the merge gate reads job.py's receipt")

    def test_a_corrupt_project_json_is_named_not_called_an_unset_verify_command(self):
        (self.root / "docs/agents/project.json").write_text("{not json")
        self.commit()
        for argv in (("verify",), ("run", "--name", "x", "--", *self.py("pass"))):
            rc, out = self.job(*argv)
            self.assertEqual(rc, 2, argv)
            self.assertIn("docs/agents/project.json", self.err)
            self.assertIn("can't be read as JSON", self.err)
            self.assertNotIn("set verify_command", self.err)

    def test_the_merge_gate_refuses_a_corrupt_project_json_like_job_py(self):
        (self.root / "docs/agents/project.json").write_text("{not json")
        with self.assertRaisesRegex(ticket.ContractError, "docs/agents/project.json can't be read as JSON"):
            ticket.verify_command(self.root)
        (self.root / "docs/agents/project.json").write_text("[]")
        with self.assertRaisesRegex(ticket.ContractError, "isn't a JSON object"):
            ticket.verify_command(self.root)
        self.assertFalse(hasattr(job, "read_project"), "one project.json reader: ticketlib.github.read_config")

    def test_verify_refuses_an_empty_verify_command(self):
        self.verify_project("")
        self.commit()
        rc, out = self.job("verify")
        self.assertEqual(rc, 2)
        self.assertIn("set verify_command in docs/agents/project.json", self.err)
        self.assertFalse((job.state_dir(self.root, "jobs") / "verify.json").exists())

    def test_a_job_named_verify_with_another_command_has_no_receipt(self):
        self.verify_project("echo 41 passed")
        sha = self.commit()
        self.job("run", "--name", "verify", "--", *self.py("print('unrelated')"))
        self.job("wait", "verify", "--max", "30")
        st = job.read_json(job.state_dir(self.root, "jobs") / "verify.json")
        self.assertNotIn("verify", st, "the name alone doesn't mark a verify job")
        self.assertIsNone(job.read_receipt(self.root, sha))
        self.assertIsNone(job.passing_receipt(self.root, sha))

    def test_a_failed_or_dirty_verify_job_does_not_give_a_passing_receipt(self):
        self.verify_project(f"{sys.executable} -c \"import sys; print('boom'); sys.exit(3)\"")
        sha = self.commit()
        self.job("verify")
        rc, out = self.job("wait", "verify", "--max", "30")
        self.assertIn(f"receipt: {sha[:7]} fail", out)
        self.assertIsNone(job.passing_receipt(self.root, sha), "exit 3 isn't a pass")
        self.verify_project("echo 41 passed")
        sha = self.commit("f", "y\n")
        for name in ("a.py", "b.py", "c.py"):
            (self.root / name).write_text("uncommitted")
        (self.root / ".work").mkdir(exist_ok=True)
        (self.root / ".work/scratch.txt").write_text("scratch")
        self.job("verify")
        rc, out = self.job("wait", "verify", "--max", "30")
        self.assertIn(f"receipt: {sha[:7]} dirty", out)
        rec = job.read_json(job.receipts_dir(self.root) / f"{sha}.json")
        self.assertTrue(rec["dirty"], "a receipt for the same sha is overwritten by the latest run")
        self.assertEqual(set(rec["dirty_files"]), {"a.py", "b.py", "c.py"})
        self.assertIsNone(job.passing_receipt(self.root, sha))

    def test_dirty_files_are_capped_at_ten_and_exclude_work(self):
        sha = self.commit()
        for i in range(12):
            (self.root / f"f{i:02}.py").write_text("x")
        (self.root / ".work").mkdir(exist_ok=True)
        (self.root / ".work/scratch.txt").write_text("scratch")
        self.assertEqual(len(job.dirty_files(self.root)), 10)
        self.assertNotIn(".work/scratch.txt", job.dirty_files(self.root))

    def test_a_job_running_the_verify_command_gets_a_receipt_after_whitespace_normalisation(self):
        self.verify_project("  echo   41 passed  ")
        sha = self.commit()
        self.job("run", "--name", "checks", "--", "echo", "41", "passed")
        rc, out = self.job("wait", "checks", "--max", "30")
        self.assertIn(f"receipt: {sha[:7]} pass", out)
        self.assertIsNotNone(job.passing_receipt(self.root, sha))

    def test_status_and_list_show_the_receipt_for_verify_jobs(self):
        self.verify_project("echo 41 passed")
        sha = self.commit()
        self.job("verify")
        self.job("wait", "verify", "--max", "30")
        for cmd in ("status", "list"):
            with self.subTest(cmd=cmd):
                rc, out = self.job(cmd)
                self.assertEqual(rc, 0)
                self.assertIn(f"receipt: {sha[:7]} pass", out)

    def test_run_returns_at_once_and_wait_reports_done_in_one_line(self):
        t0 = time.time()
        rc, out = self.job("run", "--name", "t1", "--", *self.py("import time; print('working'); time.sleep(1); print('all green 5/5')"))
        self.assertEqual(rc, 0)
        self.assertLess(time.time() - t0, 0.9, "run doesn't wait for the command")
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("started t1", out)
        self.assertIn(".work/jobs/t1.log", out)
        rc, out = self.job("wait", "t1", "--max", "30")
        self.assertEqual(len(out.splitlines()), 1)
        self.assertRegex(out, r"^done, exit 0, \d+s, all green 5/5\n$")
        self.assertTrue((self.root / ".work/jobs/t1.log").exists())

    def test_a_nonzero_exit_is_reported(self):
        self.job("run", "--name", "bad", "--", *self.py("import sys; print('boom'); sys.exit(3)"))
        rc, out = self.job("wait", "bad", "--max", "30")
        self.assertRegex(out, r"^done, exit 3, .*boom")

    def test_wait_max_returns_running_when_the_job_is_not_done(self):
        self.job("run", "--name", "slow", "--limit", "60", "--", *self.py("import time; print('step 1', flush=True); time.sleep(30)"))
        t0 = time.time()
        rc, out = self.job("wait", "slow", "--max", "1")
        self.assertLess(time.time() - t0, 5)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertRegex(out, r"^running \d+s \(last: step 1\)\n$")
        rc, out = self.job("status")
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("slow running", out)

    def test_the_limit_kills_a_hung_job(self):
        self.job("run", "--name", "hung", "--limit", "1", "--", *self.py("import time; print('hang', flush=True); time.sleep(60)"))
        rc, out = self.job("wait", "hung", "--max", "30")
        self.assertIn("done, exit", out)
        self.assertIn("killed at its limit", out)
        self.assertNotIn("exit 0", out)
        st = job.read_json(job.state_dir(self.root, "jobs") / "hung.json")
        self.assertTrue(st["killed"])
        self.assertFalse(job.pid_alive(st["child"]))

    def test_the_default_limit_comes_from_project_json(self):
        (self.root / "docs/agents/project.json").write_text(json.dumps({"job_limit": "1s"}))
        self.job("run", "--name", "cfg", "--", *self.py("import time; time.sleep(60)"))
        rc, out = self.job("wait", "cfg", "--max", "30")
        self.assertIn("killed at its limit", out)
        shipped = json.loads((TPL / "docs/agents/project.json").read_text())
        self.assertIn("job_limit", shipped)
        job.parse_duration(shipped["job_limit"])

    def test_tail_is_capped_in_lines_and_width(self):
        self.job("run", "--name", "loud", "--", *self.py("for i in range(500): print(f'line {i} ' + 'y' * 500)"))
        self.job("wait", "loud", "--max", "30")
        rc, out = self.job("tail", "loud")
        self.assertEqual(len(out.splitlines()), 20, "the default")
        self.assertTrue(out.splitlines()[-1].startswith("line 499"))
        rc, out = self.job("tail", "loud", "-n", "100000")
        self.assertEqual(len(out.splitlines()), 100)
        self.assertTrue(all(len(l) <= 300 for l in out.splitlines()))
        rc, out = self.job("wait", "loud", "--max", "5")
        self.assertLessEqual(len(out), 301, "the one-line status is capped too")

    def test_a_running_name_cannot_be_reused_and_an_unknown_one_is_refused(self):
        self.job("run", "--name", "dup", "--limit", "60", "--", *self.py("import time; time.sleep(30)"))
        rc, _ = self.job("run", "--name", "dup", "--", "true")
        self.assertEqual(rc, 2)
        self.assertIn("already running", self.err)
        rc, _ = self.job("wait", "nope", "--max", "1")
        self.assertEqual(rc, 2)
        rc, _ = self.job("run", "--name", "../x", "--", "true")
        self.assertEqual(rc, 2)

    def test_a_job_whose_runner_died_is_called_lost(self):
        self.job("run", "--name", "gone", "--limit", "60", "--", *self.py("import time; time.sleep(30)"))
        st = job.read_json(job.state_dir(self.root, "jobs") / "gone.json")
        job.kill_group(st["runner"], signal.SIGKILL)
        job.kill_group(st["child"], signal.SIGKILL)
        time.sleep(0.3)
        rc, out = self.job("wait", "gone", "--max", "5")
        self.assertTrue(out.startswith("lost after"), out)

    def test_a_command_that_cannot_start_ends_with_exit_127(self):
        self.job("run", "--name", "nobin", "--", "/no/such/binary")
        rc, out = self.job("wait", "nobin", "--max", "30")
        self.assertIn("exit 127", out)

    def test_jobs_in_sibling_worktrees_do_not_share_state(self):
        (self.root / "docs/agents/project.json").write_text("{}")
        subprocess.run(["git", "-C", str(self.root), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-qm", "init"], check=True)
        wt1 = self.root.parent / f"{self.root.name}-wt1"
        wt2 = self.root.parent / f"{self.root.name}-wt2"
        for wt in (wt1, wt2):
            subprocess.run(["git", "-C", str(self.root), "worktree", "add", "-q", "--detach", str(wt)], check=True)
        os.chdir(wt1)
        rc, out = self.job("run", "--name", "verify", "--limit", "60", "--",
                           *self.py("import time; print('wt1'); time.sleep(30)"))
        self.assertEqual(rc, 0, out)
        def cleanup():
            for sp in job.state_dir(wt1, "jobs").glob("*.json"):
                st = job.read_json(sp)
                for key in ("runner", "child"):
                    if st.get(key):
                        job.kill_group(st[key], signal.SIGKILL)
        self.addCleanup(cleanup)
        os.chdir(wt2)
        rc, out = self.job("run", "--name", "verify", "--", *self.py("print('wt2')"))
        self.assertEqual(rc, 0, out + "a second worktree may reuse the name verify")
        self.assertNotEqual(job.state_dir(wt1, "jobs"), job.state_dir(wt2, "jobs"))
        self.assertTrue((job.state_dir(wt1, "jobs") / "verify.json").exists())
        self.assertTrue((job.state_dir(wt2, "jobs") / "verify.json").exists())
        rc, out = self.job("wait", "verify", "--max", "10")
        self.assertIn("exit 0", out)
        self.assertIn("wt2", out)
        os.chdir(wt1)
        rc, out = self.job("wait", "verify", "--max", "1")
        self.assertRegex(out, r"^running", "the first worktree still has its own long job")

    def test_worktree_key_uses_the_first_eight_sha256_hex_digits(self):
        expected = hashlib.sha256(str(self.root.resolve()).encode()).hexdigest()[:8]
        self.assertEqual(job.worktree_key(self.root), expected)
        self.assertRegex(job.worktree_key(self.root), r"^[0-9a-f]{8}$")

    def test_a_reused_pid_is_not_a_live_runner(self):
        start = job.process_start(os.getpid())
        self.assertTrue(start, "a live process has a recorded start time")
        self.assertTrue(job.pid_alive(os.getpid(), start))
        self.assertFalse(job.pid_alive(os.getpid(), "some-other-start"))
        self.assertTrue(job.pid_alive(os.getpid()), "old state with no start is unchanged")
        self.job("run", "--name", "reused", "--limit", "60", "--", *self.py("import time; time.sleep(30)"))
        sp = job.state_dir(self.root, "jobs") / "reused.json"
        deadline = time.time() + 20
        while not job.read_json(sp).get("child_start") and time.time() < deadline:
            time.sleep(0.05)              # the detached runner writes `child` and `child_start` once; wait, so it can't overwrite ours
        st = job.read_json(sp)
        self.assertTrue(st.get("runner_start") and st.get("child_start"))
        st["runner_start"] = "some-other-start"           # the pid now belongs to a different process
        job.write_json(sp, st)
        rc, out = self.job("wait", "reused", "--max", "1")
        self.assertTrue(out.startswith("lost after"), out)

    def test_a_failed_job_says_how_to_read_its_log(self):
        self.job("run", "--name", "oops", "--", *self.py("import sys; print('boom'); sys.exit(3)"))
        rc, out = self.job("wait", "oops", "--max", "30")
        self.assertIn("job.py tail oops -n 40", out)


class RelayReview(RelayBase):
    """`relay.py review`: one headless run on the reviewer's harness, the same machinery as a relay session."""

    def setUp(self):
        super().setUp()
        self.write_project(roles={"orchestrator": {"harness": "Claude Code", "model": "m", "effort": "high"},
                                  "reviewer": {"harness": "Fake", "model": "m", "effort": "high"}})
        self.write_project_md(smoke="- Fake reviewer verified 2026-12-04: passed harness ran")
        self.plan()
        self.pr = self.claim_and_pr(2)
        self.session(lambda n: self.verdict())          # the reviewer does its job unless a test says otherwise

    def verdict(self, keyword="Approved", sig=None):
        """The verdict the last run's reviewer would have recorded (the child can't reach the fake GitHub)."""
        sig = sig or (json.loads(self.runs()[-1].read_text())["env_sig"] if self.runs() else "reviewer#1")
        self.g.raw_comment(self.pr, ticket.format_comment(keyword, "Head: abc", sig))

    def review(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = relay.main(["review", "--pr", str(self.pr), *extra],
                            runner_factory=lambda root, dry: FakeGitHubRunner(self.g, dry))
        return rc, out.getvalue(), err.getvalue()

    def test_it_runs_the_command_with_the_brief_the_reviewers_signature_and_the_guard(self):
        rc, out, err = self.review()
        self.assertEqual(rc, 0, err)
        run = json.loads((self.out / "run-1.json").read_text())
        self.assertEqual(run["env_sig"], "reviewer#1")
        self.assertEqual(run["env_harness"], "Fake", "ticket.py review checks this against roles.reviewer's harness")
        self.assertTrue(run["path"].split(os.pathsep)[0].endswith("tools/agents/guard"))
        self.assertIn(f"Review PR #{self.pr}", run["prompt"])
        self.assertIn(f".work/reviews/{self.pr}/findings-reviewer1-r1.md", run["prompt"])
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
        self.assertIn(f"Review PR #{self.pr}", got[5])

    def test_each_review_is_a_fresh_run(self):
        self.review()
        self.review()
        self.assertEqual(len(list(self.out.glob("run-*.json"))), 2)
        self.assertTrue((self.proj / ".work/relay/reviewer#1/002.log").exists())

    def test_a_run_that_exits_0_without_a_verdict_exits_3_and_shows_its_last_words(self):
        self.session(lambda n: None)
        (self.out / "words").write_text("findings written\nREFUSED: approved needs --head\nI have two questions\n")
        rc, out, err = self.review()
        self.assertEqual(rc, relay.HALTED, out)
        self.assertIn("REFUSED: approved needs --head", out)
        self.assertIn("I have two questions", out)
        self.assertNotIn("findings written", out)
        self.assertIn("reviewer#1/001.log", out)

    def test_a_run_that_records_a_verdict_exits_0_whatever_the_harness_exit_code(self):
        (self.out / "codes").write_text("1")
        rc, out, err = self.review()
        self.assertEqual(rc, 0, out + err)
        self.assertIn("reviewer#1/001.log", out)

    def test_only_a_new_verdict_by_this_runs_identity_counts(self):
        self.verdict("Changes requested", "reviewer#1")                 # an earlier round's
        self.session(lambda n: (self.verdict("Reviewing", "reviewer#1"), self.verdict("Approved", "reviewer#2"),
                                self.verdict("Note", "reviewer#1")))
        self.assertEqual(self.review()[0], relay.HALTED, "a start, a Note, another identity's and an old verdict are no verdict")
        self.session(lambda n: self.verdict("Changes requested"))
        self.assertEqual(self.review()[0], 0)

    def test_pr_writes_the_brief_itself_and_numbers_the_round(self):
        pr = self.pr
        self.g.items[pr].update(files=["big/batch.py"], diff_capped=True)
        self.rv("review", str(pr), "start")
        self.rv("review", str(pr), "changes", "--file", self.file("- A finding."))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = relay.main(["review", "--pr", str(pr)], runner_factory=lambda root, dry: FakeGitHubRunner(self.g, dry))
        self.assertEqual(rc, 0, err.getvalue())
        d = self.proj / ".work" / "reviews" / str(pr)
        self.assertEqual((d / "diff-reviewer1-r2.patch").read_text(), "big/batch.py",
                         "the diff is git's, base...head, since gh pr diff is capped; one Changes requested before: round 2")
        run = json.loads((self.out / "run-1.json").read_text())
        self.assertIn(f".work/reviews/{pr}/findings-reviewer1-r2.md", run["prompt"])
        self.assertIn("#2", (d / "brief-reviewer1-r2.md").read_text(), "the ticket the PR closes")

    def test_role_reviewer2_runs_on_its_own_model_signs_as_a_second_reviewer_and_briefs_second(self):
        argv_file = self.tmp / "argv.json"
        script = self.tmp / "argv_harness.py"
        script.write_text("import json, sys\njson.dump(sys.argv[1:], open(sys.argv[1], 'w'))\n")
        self.write_project(roles={"orchestrator": {"harness": "Claude Code"},
                                  "reviewer": {"harness": "Fake", "model": "m", "effort": "high", "model_args": ["-m", "one"]},
                                  "reviewer2": {"harness": "Fake", "model": "m2", "effort": "high", "model_args": ["-m", "two"]}})
        cfg = json.loads((self.proj / "docs/agents/project.json").read_text())
        cfg["harness_commands"]["Fake"] = [sys.executable, str(script), str(argv_file), "{role}", "{model_args}", "{prompt}"]
        (self.proj / "docs/agents/project.json").write_text(json.dumps(cfg))
        self.write_project_md(smoke="- Fake reviewer verified 2026-12-04: ok\n- Fake reviewer2 verified 2026-12-04: ok")
        pr = self.pr
        self.session(lambda n: self.verdict(sig="reviewer#2"))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = relay.main(["review", "--pr", str(pr), "--role", "reviewer2"],
                            runner_factory=lambda root, dry: FakeGitHubRunner(self.g, dry))
        self.assertEqual(rc, 0)
        got = json.loads(argv_file.read_text())
        self.assertEqual(got[1], "reviewer2", "its own agent file (OpenCode's --agent {role}), not the first reviewer's")
        self.assertEqual(got[2:4], ["-m", "two"], "reviewer2's model, not the first reviewer's")
        self.assertIn("approved --second --head", got[4])
        self.assertTrue((self.proj / ".work/relay/reviewer#2/001.log").exists(), "a second identity, so two approvals can differ")

    def test_two_reviewers_of_one_round_write_their_own_diff_brief_and_findings_paths(self):
        self.write_project(roles={"orchestrator": {"harness": "Claude Code"},
                                  "reviewer": {"harness": "Fake", "model": "m", "effort": "high"},
                                  "reviewer2": {"harness": "Fake", "model": "m2", "effort": "high"}})
        self.write_project_md(smoke="- Fake reviewer verified 2026-12-04: ok\n- Fake reviewer2 verified 2026-12-04: ok")
        for role, sig in (("reviewer", "reviewer#1"), ("reviewer2", "reviewer#2"), ("reviewer", "reviewer#3")):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc = relay.main(["review", "--pr", str(self.pr), "--role", role, "--as", sig],
                                runner_factory=lambda root, dry: FakeGitHubRunner(self.g, dry))
            self.assertEqual(rc, 0)
        d = self.proj / ".work" / "reviews" / str(self.pr)
        self.assertEqual(len(list(d.glob("*-r1.*"))), 6, "a diff and a brief per reviewer identity, one role or two")
        prompts = [json.loads((self.out / f"run-{i}.json").read_text())["prompt"] for i in (1, 2, 3)]
        paths = [re.search(r"Findings path: (\S+?)\.\n", x).group(1) for x in prompts]
        self.assertEqual(len(set(paths)), 3, paths)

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
        self.session(lambda n: (self.verdict(), seen.append(effect()) if n == 1 else None))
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

    def test_the_lock_is_gone_after_a_run_with_no_verdict(self):
        self.session(lambda n: None)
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


class RoutineLoop(RelayBase):
    """`relay.py loop`: the orchestrator's routine jobs, then a hand-back on the first job that needs judgement."""

    def loop(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.dict(os.environ):
            rc = relay.main(["loop", "--every", "0.01", *argv],
                            runner_factory=lambda root, dry: FakeGitHubRunner(self.g, dry))
        return rc, out.getvalue()

    def loop_notes(self):
        return [c["body"] for c in self.g.items[1]["comments"] if "Loop stopped:" in c["body"]]

    def test_it_does_the_routine_jobs_and_hands_back_the_first_other_job_unrecorded(self):
        self.plan()
        self.cc("new", "--title", "Extra", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.cc("new", "--title", "Loose", "--file", self.file(SLICE.replace("#10", "#1")), "--parent", "1")
        self.g.raw_label(5, "needs-triage")
        rc, out = self.loop()
        self.assertEqual((rc, self.status(4)), (0, ["ready-for-agent"]), "it promoted #4 itself")
        self.assertTrue(out.splitlines()[-1].startswith("Triage #5"), out)
        self.assertEqual(self.loop_notes(), [], "a hand-back is not recorded")

    def test_a_job_it_ran_failing_stops_it_with_a_note_on_the_spec(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)
        self.g.commit(SPEC_BRANCH)
        self.g.merge_conflict = True
        rc, out = self.loop()
        self.assertEqual(rc, relay.HALTED)
        self.assertEqual(self.status(2), ["needs-review"])
        notes = self.loop_notes()
        self.assertEqual(len(notes), 1, out)
        self.assertEqual(ticket.first_line(notes[0]), "Note")
        self.assertIn(f"Loop stopped: ticket merge {pr}", notes[0])
        self.assertIn("conflicts", notes[0], "the last lines of its output")
        self.assertEqual(ticket.identity_of(ticket.parse_signature(notes[0])), "orchestrator#loop")

    def test_a_review_run_with_no_verdict_stops_it_with_the_last_words_local_and_off_github(self):
        self.write_project(roles={"orchestrator": {"harness": "Claude Code"}, "reviewer": {"harness": "Fake"}})
        self.write_project_md(smoke="- Fake reviewer verified 2026-12-04: passed harness ran")
        (self.out / "words").write_text("REFUSED: approved needs --head\nI have two questions\n")
        self.plan()
        pr = self.claim_and_pr(2)
        rc, out = self.loop()
        self.assertEqual(rc, relay.HALTED, out)
        self.assertIn("relay review --pr", out)
        self.assertIn("REFUSED: approved needs --head", out, "the last words stay on this machine")
        self.assertIn("I have two questions", out)
        notes = self.loop_notes()
        self.assertEqual(len(notes), 1, out)
        self.assertIn("relay review --pr", notes[0])
        self.assertNotIn("approved needs --head", notes[0])
        self.assertNotIn("two questions", notes[0])

    def test_it_waits_while_work_is_in_flight_and_stops_at_its_limit(self):
        self.plan()
        self.claim_and_pr(2, handoff_now=False)
        rc, out = self.loop("--limit", "0.3")
        self.assertEqual(rc, 0)
        self.assertNotIn("Nothing for the orchestrator", out)
        self.assertEqual(self.loop_notes(), [])

    def halted_state(self, ident="implementer#1", **st):
        d = relay.job.state_dir(self.proj, "relay", per_worktree=False)
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{ident}.state").write_text(json.dumps(st or {"state": "halted", "result": "3 sessions in a row failed"}))

    def test_a_halted_relay_stops_it_with_the_diagnosis_job_even_mid_ticket(self):
        self.write_project(roles={"orchestrator": {"harness": "Claude Code"}, "implementer": {"harness": "Fake"}})
        self.plan()
        self.claim_and_pr(2, handoff_now=False)
        self.halted_state()
        rc, out = self.loop("--limit", "5")
        self.assertEqual(rc, relay.HALTED, out)
        self.assertIn("Relay implementer#1 halted: 3 sessions in a row failed", out)
        relay.main(["stop", "--as", "implementer#1"])
        self.assertNotIn("implementer#1", [w for w, _ in ticket.halted_relays(SimpleNamespace(root=self.proj))], "stop clears it")

    def test_nothing_moving_for_stall_minutes_stops_it_with_a_note(self):
        self.write_project(stall_minutes=0.002)
        self.plan()
        self.claim_and_pr(2, handoff_now=False)
        rc, out = self.loop("--limit", "5")
        self.assertEqual(rc, relay.HALTED, out)
        self.assertIn("Nothing has moved for", out)
        self.assertEqual(len(self.loop_notes()), 1, "recorded where a retro reads it")

    def test_a_bad_stall_minutes_never_breaks_the_loop(self):
        self.plan()
        self.claim_and_pr(2, handoff_now=False)
        for bad in (None, "soon", -5):
            self.write_project(stall_minutes=bad)
            rc, out = self.loop("--limit", "0.3")
            self.assertEqual(rc, 0, f"{bad!r}: {out}")

    def test_a_second_loop_is_refused(self):
        self.plan()
        held = relay.Files(self.proj, relay.LOOP_ID)
        held.lock()
        self.addCleanup(held.unlock)
        rc, out = self.loop()
        self.assertEqual((rc, out), (relay.REFUSED, ""), "nothing ran")

    def test_every_job_it_does_is_still_a_line_next_prints(self):
        source = "".join((TPL / f"tools/agents/ticketlib/{m}.py").read_text() for m in ("nextjob", "rules"))
        for prefix in relay.LOOP_JOBS:
            self.assertIn(prefix, source)


class RelayTestsCantHang(RelayBase):
    def test_a_wait_for_a_file_the_child_never_writes_gives_up(self):
        import time
        start = time.monotonic()
        self.assertFalse(self.wait_for(self.tmp / "never", seconds=0.3))
        self.assertLess(time.monotonic() - start, 5)
        (self.tmp / "there").write_text("x")
        self.assertTrue(self.wait_for(self.tmp / "there", seconds=0.3))


if __name__ == "__main__":
    unittest.main()


class WorkingDirectory(unittest.TestCase):
    def test_child_env_points_pwd_at_the_project_root(self):
        # OpenCode's shell tool starts in $PWD, so a session must not inherit the launcher's.
        env = relay.child_env(Path("/ws/demo"), "implementer#1", base={"PATH": "/usr/bin", "PWD": "/elsewhere"})
        self.assertEqual(env["PWD"], "/ws/demo")

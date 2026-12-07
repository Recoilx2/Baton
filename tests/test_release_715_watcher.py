"""7.15 (part): a watcher tells the owner when the orchestrator's session ends with work still going.

`ticket.py inflight` runs against the fake GitHub. The watcher runs as a real detached process in a throwaway
project, with a tiny poll interval and stale threshold (the test-only env hooks in watch.py), a fake
`inflight` check, and a `notify_command` that appends to a file. Nothing reaches GitHub (the stub gh is first
on PATH, see _tmp.py), and every wait is bounded.
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import contextlib
import io
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import MASTER, SIG_CC, SIG_OC, TPL, load, setup, ticket  # noqa: E402
from test_scenarios import Sim  # noqa: E402

WATCH = TPL / "tools/agents/watch.py"
watch = load("watch", WATCH)
reports = sys.modules["ticketlib.reports"]

FLIGHT = '2 tickets in flight (1 in progress, 1 in review): ticket #4 "Add login" (in progress); ticket #7 "Fix typo" (in review).'
NOTIFY_PY = "import os, sys\nopen(sys.argv[1], 'a').write(os.environ['BATON_MESSAGE'] + '\\n')\n"
FAKE_INFLIGHT_PY = r'''
import os, sys
p = sys.argv[1]
text = open(p).read().strip() if os.path.exists(p) else ""
print(text or "Nothing is in flight.")
sys.exit(0 if text else 1)
'''
WAIT = 25.0     # the longest any test waits for a condition


def doc(p) -> str:
    return " ".join(Path(p).read_text().split())


class Inflight(Sim):
    """`ticket.py inflight`: one line, exit 0 something in flight, 1 nothing, 2 error."""

    def test_nothing_in_flight_exits_1(self):
        self.plan()
        self.assertEqual(self.cc("inflight"), 1)
        self.assertEqual(self.last_output.strip(), "Nothing is in flight.")

    def test_a_claimed_ticket_is_in_flight_with_its_number_and_title(self):
        self.plan()
        self.oc("claim", "2")
        self.assertEqual(self.cc("inflight"), 0)
        line = self.last_output.strip()
        self.assertEqual(len(self.last_output.strip().splitlines()), 1)
        self.assertTrue(line.startswith("1 ticket in flight (1 in progress):"), line)
        self.assertIn('ticket #2 "Cut chapters" (in progress)', line)

    def test_a_running_batch_is_in_flight(self):
        self.plan()
        self.cc("batch", "start", "--tickets", "2,3", "--spec", "1")
        self.assertEqual(self.cc("inflight"), 0)
        self.assertIn("in a batch", self.last_output)

    def test_it_writes_nothing_to_github(self):
        self.plan()
        self.oc("claim", "2")
        before = json.dumps(self.g.items, sort_keys=True, default=str)
        self.cc("inflight")
        self.assertEqual(json.dumps(self.g.items, sort_keys=True, default=str), before)

    def test_it_agrees_with_what_next_says_is_in_flight(self):
        self.plan()
        self.oc("claim", "2")
        info = {}
        ticket.next_job(self.ctx_for_next(), "orchestrator", info)
        self.assertEqual(info["flight"], ["#2 in-progress"])

    def ctx_for_next(self):
        ctx = ticket.Ctx.__new__(ticket.Ctx)
        ctx.root, ctx.sig = self.tmp / "workspace" / "demo", SIG_CC
        ctx.r = ticket_runner(self.g)
        ctx.labels, ctx.project = ticket_labels(), self.project
        return ctx

    def test_many_items_are_counted_and_capped(self):
        ctx = mock.Mock(main="main", orch="orchestrator", labels=ticket_labels())
        issues = [{"number": n, "title": f"T{n}", "body": "", "labels": [{"name": "in-progress"}], "comments": []}
                  for n in range(1, 9)]
        with mock.patch.object(sys.modules["ticketlib.nextjob"], "load_issues", return_value=(issues, {})), \
                mock.patch.object(sys.modules["ticketlib.nextjob"], "load_prs", return_value=[]):
            line, anything = ticket.inflight_line(ctx)
        self.assertTrue(anything)
        self.assertTrue(line.startswith("8 tickets in flight (8 in progress):"), line)
        self.assertIn("and 3 more", line)
        self.assertNotIn("#6", line)

    def test_an_error_exits_2(self):
        here = Path(tempfile.mkdtemp())            # no docs/agents/labels.json here or above
        r = subprocess.run([sys.executable, str(TPL / "tools/agents/ticket.py"), "inflight"], cwd=here,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn("REFUSED", r.stderr)


def ticket_runner(g):
    from fake_github import FakeGitHubRunner
    return FakeGitHubRunner(g)


def ticket_labels():
    from test_contract import LABELS
    return LABELS


class Heartbeat(Sim):
    """Every `next` by the orchestrator stamps .work/watch/heartbeat, and so does each slice of `next --wait`."""

    def beat_file(self):
        return self.tmp / "workspace" / "demo" / ".work" / "watch" / "heartbeat"

    def test_next_as_orchestrator_writes_the_heartbeat(self):
        self.plan()
        self.assertFalse(self.beat_file().exists())
        self.cc("next", "--role", "orchestrator")
        self.assertTrue(self.beat_file().exists())
        self.assertLess(abs(time.time() - float(self.beat_file().read_text())), 30)
        self.assertAlmostEqual(reports.read_beat(self.beat_file().parents[2]), float(self.beat_file().read_text()), places=2)

    def test_other_roles_write_none(self):
        self.plan()
        self.oc("next", "--role", "implementer")
        self.assertFalse(self.beat_file().exists())

    def test_every_wait_poll_stamps_it_and_no_sleep_is_longer_than_the_interval(self):
        self.plan()
        self.oc("claim", "2")                       # work in flight, so --wait keeps polling
        sleeps, beats, real = [], [], ticket.time.sleep

        def fake_sleep(seconds):
            sleeps.append(seconds)
            self.g.tick(seconds / 60)

        ticket.time.sleep = fake_sleep
        try:
            with mock.patch.object(reports, "beat", side_effect=lambda root: beats.append(root)), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.cc("next", "--role", "orchestrator", "--wait", "15m", "--every", "400")
        finally:
            ticket.time.sleep = real
        self.assertEqual(sum(sleeps), 1200)
        self.assertLessEqual(max(sleeps), reports.HEARTBEAT_EVERY)
        self.assertGreaterEqual(len(beats), len(sleeps))
        self.assertEqual(sleeps[:2], [300, 100])

    def test_the_default_stale_threshold_is_far_above_the_refresh_interval(self):
        self.assertEqual(reports.HEARTBEAT_EVERY, 300)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("BATON_WATCH_STALE_SECONDS", None)
            self.assertEqual(watch.stale_seconds({}), 30 * 60)
            self.assertEqual(watch.stale_seconds({"watch_stale_minutes": 1}), 10 * 60)    # the floor
            self.assertEqual(watch.stale_seconds({"watch_stale_minutes": 45}), 45 * 60)
            self.assertEqual(watch.stale_seconds({"watch_stale_minutes": "soon"}), 30 * 60)
        self.assertGreaterEqual(watch.MIN_STALE_MINUTES * 60, 2 * reports.HEARTBEAT_EVERY)
        self.assertEqual(json.loads((TPL / "docs/agents/project.json").read_text())["watch_stale_minutes"], 30)


class WatchBase(unittest.TestCase):
    """A throwaway project, a real detached watcher, and bounded waits."""

    cfg: dict = {}

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="watch-")).resolve()
        (self.root / "docs/agents").mkdir(parents=True)
        for name in ("labels.json", "contract.md"):
            shutil.copy(TPL / "docs/agents" / name, self.root / "docs/agents" / name)
        self.sink, self.flight = self.root / "sink.txt", self.root / "flight.txt"
        (self.root / "notify.py").write_text(NOTIFY_PY)
        (self.root / "inflight.py").write_text(FAKE_INFLIGHT_PY)
        self.write_cfg(notify_command=f"{shlex.quote(sys.executable)} {shlex.quote(str(self.root / 'notify.py'))} {shlex.quote(str(self.sink))}")
        self.env = {**os.environ, "AGENT_SIGNATURE": "orchestrator", "BATON_WATCH_POLL": "0.1",
                    "BATON_WATCH_STALE_SECONDS": "1.5",
                    "BATON_WATCH_INFLIGHT_CMD": f"{shlex.quote(sys.executable)} {shlex.quote(str(self.root / 'inflight.py'))} "
                                                f"{shlex.quote(str(self.flight))}"}
        self.addCleanup(self.cleanup)
        self.children = []

    def cleanup(self):
        pid = self.state().get("pid")
        if isinstance(pid, int):
            with contextlib.suppress(OSError):
                os.killpg(pid, signal.SIGKILL)
        for p in self.children:
            with contextlib.suppress(OSError):
                p.kill()
            with contextlib.suppress(Exception):
                p.wait(timeout=5)

    def write_cfg(self, **kw):
        cfg = {**getattr(self, "cfg", {}), **kw}
        (self.root / "docs/agents/project.json").write_text(json.dumps(cfg))

    def run_watch(self, *args, env=None, sig=None):
        e = {**self.env, **(env or {})}
        if sig is not None:
            e["AGENT_SIGNATURE"] = sig
        return subprocess.run([sys.executable, str(WATCH), *args], cwd=self.root, env=e, capture_output=True,
                              text=True, timeout=60)

    def state(self) -> dict:
        try:
            return json.loads((self.root / ".work/watch/watcher.json").read_text())
        except (OSError, ValueError):
            return {}

    def alive(self, pid) -> bool:
        return watch.job.pid_alive(pid, None)

    def wait_for(self, cond, what, timeout=WAIT):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return
            time.sleep(0.05)
        self.fail(f"timed out waiting for {what}; log:\n{self.log()}")

    def log(self) -> str:
        p = self.root / ".work/watch/watch.log"
        return p.read_text() if p.exists() else "(no log)"

    def messages(self) -> list[str]:
        return self.sink.read_text().splitlines() if self.sink.exists() else []

    def start(self, *args, **kw):
        r = self.run_watch("start", *args, **kw)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r

    def sleeper(self) -> subprocess.Popen:
        p = subprocess.Popen(["sleep", "120"])
        self.children.append(p)
        return p

    def exited(self, pid):
        # the watcher is orphaned by `start`, so its pid goes away on exit (no zombie for us to reap)
        return lambda: not self.alive(pid)


class Watcher(WatchBase):
    def test_a_stale_heartbeat_with_work_in_flight_notifies_exactly_once(self):
        self.flight.write_text(FLIGHT)
        self.start()
        pid = self.state()["pid"]
        self.wait_for(lambda: len(self.messages()) >= 1, "the notification")
        self.wait_for(self.exited(pid), "the watcher to exit")
        time.sleep(0.6)
        msgs = self.messages()
        self.assertEqual(len(msgs), 1, msgs)
        self.assertIn(self.root.name, msgs[0])
        self.assertIn("ended while work was still going", msgs[0])
        self.assertIn(FLIGHT, msgs[0])
        self.assertIn("no heartbeat", self.log())
        self.assertEqual(self.state(), {}, "its record is gone")

    def test_start_restamps_an_old_heartbeat(self):
        self.flight.write_text(FLIGHT)
        beat = self.root / ".work/watch/heartbeat"
        beat.parent.mkdir(parents=True)
        beat.write_text(f"{time.time() - 3600:.3f}\n")            # the last session's last stamp, an hour ago
        self.start(env={"BATON_WATCH_STALE_SECONDS": "600"})
        pid = self.state()["pid"]
        time.sleep(1.0)
        self.assertTrue(self.alive(pid))
        self.assertEqual(self.messages(), [])

    def test_a_fresh_heartbeat_keeps_it_quiet(self):
        self.flight.write_text(FLIGHT)
        self.start(env={"BATON_WATCH_STALE_SECONDS": "2"})
        pid = self.state()["pid"]
        end = time.monotonic() + 3.5
        while time.monotonic() < end:
            ticket.beat(self.root)
            time.sleep(0.2)
        self.assertTrue(self.alive(pid))
        self.assertEqual(self.messages(), [])

    def test_nothing_in_flight_is_a_quiet_exit(self):
        self.start()
        pid = self.state()["pid"]
        self.wait_for(self.exited(pid), "the watcher to exit")
        self.assertEqual(self.messages(), [])
        self.assertFalse((self.root / ".work/watch/notice.md").exists())
        self.assertIn("nothing in flight", self.log())

    def test_stop_leaves_it_quiet_even_with_work_in_flight(self):
        self.flight.write_text(FLIGHT)
        self.start()
        pid = self.state()["pid"]
        r = self.run_watch("stop")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("watcher stopped", r.stdout)
        self.wait_for(self.exited(pid), "the watcher to exit")
        time.sleep(2.5)                                   # past the stale threshold
        self.assertEqual(self.messages(), [])
        self.assertEqual(self.state(), {})

    def test_a_second_start_replaces_the_first_with_one_notification(self):
        self.flight.write_text(FLIGHT)
        env = {"BATON_WATCH_STALE_SECONDS": "5"}
        self.start(env=env)
        first = self.state()["pid"]
        r = self.start(env=env)
        second = self.state()["pid"]
        self.assertNotEqual(first, second)
        self.assertIn("replacing the old one", r.stdout)
        self.assertFalse(self.alive(first), "the old watcher is stopped")
        self.assertTrue(self.alive(second))
        self.wait_for(lambda: len(self.messages()) >= 1, "the notification")
        self.wait_for(self.exited(second), "the watcher to exit")
        time.sleep(1.0)
        self.assertEqual(len(self.messages()), 1, self.messages())

    def test_the_ancestor_dying_triggers_it_before_the_heartbeat_does(self):
        self.flight.write_text(FLIGHT)
        anc = self.sleeper()
        self.start("--ancestor-pid", str(anc.pid), env={"BATON_WATCH_STALE_SECONDS": "600"})
        st = self.state()
        self.assertEqual(st["ancestor"]["pid"], anc.pid)
        status = self.run_watch("status").stdout
        self.assertIn(f"pid {anc.pid} (alive)", status)
        time.sleep(0.8)
        self.assertEqual(self.messages(), [], "a live ancestor and a fresh heartbeat: quiet")
        anc.kill()
        anc.wait(timeout=10)
        self.wait_for(lambda: len(self.messages()) >= 1, "the notification")
        self.assertIn("ended", self.log())
        self.assertIn("watched", self.log())
        self.assertNotIn("no heartbeat", self.log())

    def test_the_ancestor_dying_with_nothing_in_flight_is_quiet(self):
        anc = self.sleeper()
        self.start("--ancestor-pid", str(anc.pid), env={"BATON_WATCH_STALE_SECONDS": "600"})
        pid = self.state()["pid"]
        anc.kill()
        anc.wait(timeout=10)
        self.wait_for(self.exited(pid), "the watcher to exit")
        self.assertEqual(self.messages(), [])

    def test_a_failed_check_still_tells_the_owner(self):
        (self.root / "bad.py").write_text("import sys; sys.exit(2)")
        self.start(env={"BATON_WATCH_INFLIGHT_CMD": f"{shlex.quote(sys.executable)} {shlex.quote(str(self.root / 'bad.py'))}"})
        self.wait_for(lambda: len(self.messages()) >= 1, "the notification")
        self.assertIn("I couldn't check what was still in flight.", self.messages()[0])

    def test_status_says_running_with_the_heartbeat_age(self):
        self.flight.write_text(FLIGHT)
        self.assertIn("not running", self.run_watch("status").stdout)
        self.start(env={"BATON_WATCH_STALE_SECONDS": "600"})
        out = self.run_watch("status").stdout
        self.assertIn("running", out)
        self.assertIn("heartbeat", out)
        self.assertIn("watching process: ", out)

    def test_only_the_orchestrator_starts_or_stops_it(self):
        for sig in ("implementer#1", "reviewer#1", ""):
            for cmd in ("start", "stop"):
                with self.subTest(sig=sig, cmd=cmd):
                    r = self.run_watch(cmd, sig=sig)
                    self.assertEqual(r.returncode, 2)
                    self.assertIn("only the orchestrator", r.stderr)
        self.assertEqual(self.state(), {})
        self.assertFalse((self.root / ".work/watch/watch.log").exists())
        r = self.run_watch("--as", "implementer#2", "start", sig="orchestrator")
        self.assertEqual(r.returncode, 2, "--as must agree with AGENT_SIGNATURE")
        self.assertEqual(self.run_watch("status", sig="implementer#1").returncode, 0, "status is read-only")

    def test_log_records_what_it_watches_and_why_it_fired(self):
        self.flight.write_text(FLIGHT)
        self.start()
        self.wait_for(lambda: len(self.messages()) >= 1, "the notification")
        log = self.log()
        self.assertIn("watching: ", log)
        self.assertIn("session gone", log)
        self.assertIn("told the owner", log)


class NoNotifyCommand(WatchBase):
    def setUp(self):
        super().setUp()
        self.write_cfg(notify_command="")

    def notice(self) -> Path:
        return self.root / ".work/watch/notice.md"

    def test_the_text_goes_to_notice_md_and_check_quick_prints_it(self):
        self.flight.write_text(FLIGHT)
        self.start()
        self.wait_for(self.notice().exists, "notice.md")
        self.assertEqual(self.messages(), [])
        text = self.notice().read_text()
        self.assertIn(FLIGHT, text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            setup.print_quick(setup.Report(), mock.Mock(quick=True), self.root)
        shown = [l for l in out.getvalue().splitlines() if l.startswith("[agents] Notice: ")]
        self.assertEqual(len(shown), 1, out.getvalue())
        self.assertIn("ended while work was still going", shown[0])
        self.assertIn(FLIGHT, shown[0])

    def test_check_quick_prints_no_notice_when_there_is_none(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            setup.print_quick(setup.Report(), mock.Mock(quick=True), self.root)
        self.assertNotIn("Notice", out.getvalue())

    def test_the_real_check_command_prints_the_notice(self):
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True, capture_output=True)
        (self.root / ".work/watch").mkdir(parents=True)
        self.notice().write_text("The orchestrator session for demo ended while work was still going: x.\n")
        r = subprocess.run([sys.executable, str(TPL / "tools/agents/setup.py"), "check", "--quick", "--project", str(self.root)],
                           cwd=self.root, env=self.env, capture_output=True, text=True, timeout=120)
        self.assertIn("[agents] Notice: The orchestrator session for demo ended", r.stdout, r.stdout + r.stderr)

    def test_a_new_start_and_a_stop_clear_the_old_notice(self):
        for cmd in ("start", "stop"):
            (self.root / ".work/watch").mkdir(parents=True, exist_ok=True)
            self.notice().write_text("old\n")
            self.assertEqual(self.run_watch(cmd).returncode, 0)
            self.assertFalse(self.notice().exists(), cmd)
            self.run_watch("stop")


class Text(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="demo-")).resolve()

    def test_plain_words_and_no_id_without_one(self):
        text = watch.notice_text(self.root, {}, FLIGHT)
        self.assertTrue(text.startswith(f"The orchestrator session for {self.root.name} ended while work was still going: "), text)
        self.assertIn("To pick up where it stopped, start a new orchestrator session and type /bt-resume", text)
        for m in re.finditer(r"#\d+", text):
            self.assertRegex(text[:m.start()], r"(ticket|PR) $", f"a bare id at {m.start()}: {text}")

    def test_resume_command_is_used_when_set(self):
        text = watch.notice_text(self.root, {"resume_command": '  AGENT_SIGNATURE=orchestrator mytool "/bt-resume" '}, FLIGHT)
        self.assertTrue(text.endswith('To pick up where it stopped, run: AGENT_SIGNATURE=orchestrator mytool "/bt-resume"'), text)
        self.assertNotIn("type /bt-resume", text)

    def test_a_blank_or_odd_resume_command_falls_back(self):
        for bad in ("", "   ", None, 3, ["x"]):
            with self.subTest(bad=bad):
                self.assertIn("start a new orchestrator session and type /bt-resume",
                              watch.notice_text(self.root, {"resume_command": bad}, FLIGHT))

    def test_the_repo_name_is_the_main_checkouts_without_asking_github(self):
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True, capture_output=True)
        self.assertEqual(watch.repo_name(self.root), self.root.name)
        wt = self.root.parent / (self.root.name + "-wt")
        subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=n", "commit", "-q", "--allow-empty", "-m", "x"],
                       cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "worktree", "add", "-q", str(wt), "-b", "other"], cwd=self.root, check=True, capture_output=True)
        self.assertEqual(watch.repo_name(wt), self.root.name)


class Ancestor(unittest.TestCase):
    """The walk up the process tree, over a synthetic parent map."""

    def walk(self, tree: dict, start: int, ages: dict | None = None):
        ages = ages or {}
        with mock.patch.object(watch, "proc_info", side_effect=lambda pid: tree.get(pid)), \
                mock.patch.object(watch.job, "process_start", side_effect=lambda pid: f"s{pid}"), \
                mock.patch.object(watch, "ancestor_age", side_effect=lambda st: ages.get(st, 3600.0)):
            return watch.find_ancestor(start)

    def test_skips_python_shells_and_wrappers_and_picks_the_harness(self):
        tree = {100: (90, "python3"), 90: (85, "bash"), 85: (80, "timeout"), 80: (70, "claude"),
                70: (60, "bash"), 60: (50, "sshd"), 50: (1, "init")}
        self.assertEqual(self.walk(tree, 100), {"pid": 80, "start": "s80", "comm": "claude"})

    def test_python_with_a_version_and_env_are_skipped(self):
        tree = {11: (10, "python3"), 10: (9, "python3.12"), 9: (8, "env"), 8: (7, "-bash"), 7: (6, "harness"), 6: (1, "init")}
        self.assertEqual(self.walk(tree, 11)["comm"], "harness")
        self.assertEqual(self.walk({20: (19, "sh"), 19: (18, "pypy3"), 18: (17, "tool"), 17: (1, "init")}, 20)["comm"], "tool")

    def test_a_young_ancestor_is_a_per_command_wrapper_and_not_watched(self):
        tree = {10: (9, "python3"), 9: (8, "bash"), 8: (7, "wrapper"), 7: (1, "harness")}
        self.assertIsNone(self.walk(tree, 10, {"s8": 0.4}))
        self.assertIsNone(self.walk(tree, 10, {"s8": None}), "an unknown age is not watched either")
        self.assertEqual(self.walk(tree, 10, {"s8": watch.MIN_ANCESTOR_AGE + 1})["comm"], "wrapper")

    def test_sandbox_wrappers_are_skipped(self):
        tree = {10: (9, "bash"), 9: (8, "bwrap"), 8: (7, "harness"), 7: (1, "init")}
        self.assertEqual(self.walk(tree, 10)["comm"], "harness")

    def test_ancestor_age_reads_ticks_and_lstart(self):
        self.assertIsNone(watch.ancestor_age(None))
        self.assertIsNone(watch.ancestor_age("not a time"))
        lstart = time.strftime("%a %b %d %H:%M:%S %Y", time.localtime(time.time() - 120))
        self.assertAlmostEqual(watch.ancestor_age(lstart), 120, delta=5)
        if Path("/proc/self/stat").exists():
            me = watch.job.process_start(os.getpid())
            self.assertGreaterEqual(watch.ancestor_age(me), 0)

    def test_only_shells_up_to_init_records_none(self):
        tree = {10: (9, "python3"), 9: (8, "bash"), 8: (1, "sh")}
        self.assertIsNone(self.walk(tree, 10))

    def test_an_unreadable_process_table_records_none(self):
        self.assertIsNone(self.walk({}, 10))
        self.assertIsNone(self.walk({10: (9, "python3")}, 10))

    def test_a_loop_in_the_table_ends(self):
        tree = {10: (9, "bash"), 9: (10, "sh")}
        self.assertIsNone(self.walk(tree, 10))

    def test_the_ps_fallback_reads_ppid_and_comm(self):
        class R:
            returncode, stdout = 0, "  4242 /usr/bin/claude\n"
        with mock.patch.object(Path, "read_text", side_effect=OSError), mock.patch.object(watch.subprocess, "run", return_value=R()) as run:
            self.assertEqual(watch.proc_info(5), (4242, "claude"))
        self.assertEqual(run.call_args.args[0], ["ps", "-o", "ppid=,comm=", "-p", "5"])

    def test_no_ps_and_no_proc_records_none(self):
        with mock.patch.object(Path, "read_text", side_effect=OSError), mock.patch.object(watch.subprocess, "run", side_effect=FileNotFoundError):
            self.assertIsNone(watch.proc_info(5))
            self.assertIsNone(watch.find_ancestor(5))

    def test_the_real_walk_does_not_fail_here(self):
        found = watch.find_ancestor()
        self.assertTrue(found is None or {"pid", "start", "comm"} <= set(found))


class Wiring(unittest.TestCase):
    def test_orchestrator_starts_it_after_the_check_and_stops_it_at_the_end(self):
        text = doc(TPL / "docs/agents/orchestrator.md")
        every = text[text.index("## Every session"):text.index("## Every review")]
        self.assertIn("Once the check passes, run `python3 tools/agents/watch.py start`", every)
        self.assertLess(every.index("watch.py start"), every.index("2. Read the latest"))
        self.assertIn("never a sub-agent", every)
        loop = every[every.index("4. Loop on"):]
        self.assertIn("then run `python3 tools/agents/watch.py stop` and report those items", loop)
        self.assertLess(loop.index("--wait 4h"), loop.index("watch.py stop"))

    def test_bt_resume_starts_it_too(self):
        text = doc(TPL / "skills/bt-resume/SKILL.md")
        self.assertIn("`python3 tools/agents/watch.py start`", text)
        self.assertIn("(the orchestrator only)", text)
        self.assertLess(text.index("Session start"), text.index("watch.py start"))
        self.assertLess(text.index("watch.py start"), text.index("read the latest `Report`"))

    def test_implementer_and_bt_work_never_start_it(self):
        for p in (TPL / "skills/bt-work/SKILL.md", TPL / "AGENTS.md", *(TPL / "docs/agents/steps").glob("*.md")):
            self.assertNotIn("watch.py", p.read_text(), p)

    def test_the_tool_is_in_the_template_so_install_and_sync_copy_it(self):
        self.assertIn("tools/agents/watch.py", [p for p in setup.template_files(MASTER)])
        self.assertEqual(setup.destinations("tools/agents/watch.py"), ["tools/agents/watch.py"])
        self.assertNotIn("tools/agents/watch.py", setup.PROJECT_OWNED)

    def test_project_md_lists_the_setting_and_the_heartbeat_interval(self):
        text = doc(TPL / "docs/agents/project.md")
        self.assertIn("`watch_stale_minutes` (default 30, never below 10)", text)
        self.assertIn("`next --wait` stamps it at least every 5 minutes", text)

    def test_maintaining_lists_the_tool(self):
        text = (MASTER / "MAINTAINING.md").read_text()
        self.assertRegex(text, r"(?m)^  watch\.py +orchestrator only")

    def test_the_profiles_carry_the_resume_facts_and_the_allowlist_line(self):
        cc, oc = doc(MASTER / "harnesses/claude-code.md"), doc(MASTER / "harnesses/opencode.md")
        for text, flags in ((cc, ("`-c, --continue`", "`-r, --resume [value]`", "--fork-session", "--from-pr")),
                            (oc, ("`--continue, -c`", "`--session, -s string`", "`--prompt, -p string`", "--fork"))):
            self.assertIn("## Resume line", text)
            for f in flags:
                self.assertIn(f, text)
            self.assertIn("/bt-resume", text)
        for text in (cc, oc):
            self.assertIn("is [unverified: an owner hand-run proves it; smoke is headless]", text)
        self.assertIn("[verified: `claude --help`, 2.1.332]", cc)
        self.assertIn("[verified: `opencode --help`, v2.4.5]", oc)
        self.assertIn("Bash(python3 tools/agents/watch.py *)", cc)
        self.assertIn('"resource": "python3 tools/agents/watch.py *", "effect": "allow"', oc)

    def test_the_watcher_never_names_a_harness(self):
        for p in (WATCH, TPL / "docs/agents/orchestrator.md", TPL / "skills/bt-resume/SKILL.md",
                  TPL / "tools/agents/ticketlib/nextjob.py", TPL / "tools/agents/ticketlib/reports.py"):
            self.assertIsNone(re.search(r"(?i)claude|opencode|codex|gemini|aider", p.read_text()), p)

    def test_the_watcher_makes_no_github_call_of_its_own(self):
        src = WATCH.read_text()
        for gh in ('"gh"', "'gh'", "ctx.repo(", "tracker(", "mirror"):
            self.assertNotIn(gh, src, gh)
        self.assertEqual(src.count('"inflight"'), 1)


if __name__ == "__main__":
    unittest.main()

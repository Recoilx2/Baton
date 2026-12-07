#!/usr/bin/env python3
"""watch.py: tells the owner when the orchestrator's session ends with work still going.

The orchestrator is a long-running interactive session. If its harness ends it while
tickets are in flight (context full, a crash, a turn limit, a closed terminal), nothing
else notices. This detached watcher does, and says how to pick up where it stopped.

  watch.py start [--ancestor-pid N]   orchestrator only: replace any watcher for this checkout and start one
  watch.py stop                       orchestrator only: a normal end; the watcher exits quietly
  watch.py status                     one line: running or not, the heartbeat's age, the process it watches

The signal is the heartbeat: every `ticket.py next --role orchestrator` stamps
.work/watch/heartbeat, and so does each slice of `next --wait` (at least every 5 minutes), with
no GitHub call. The session is gone when the heartbeat is older than project.json
`watch_stale_minutes` (default 30; never below 10, twice the longest gap between stamps).
That works with any harness. Where `start` finds a long-lived ancestor of the calling process
(the first one that is not a shell, python or an env-style wrapper, found with
`ps -o ppid=,comm=`; none on Windows or without `ps`), that process dying also counts, and
sooner; one started under MIN_ANCESTOR_AGE seconds before `start` is taken for a per-command
wrapper and not watched. Some harnesses run the agent's shell from a background service, so an ancestor can
outlive the session or be missing: the heartbeat is the authority.

Every minute the watcher checks both. When the session is gone it runs `ticket.py inflight`
once (its only GitHub call). Nothing in flight (a normal end): it exits quietly. Otherwise it
tells the owner once through project.json `notify_command` (as `ticket.py` does: `{message}` or
the last argument, and BATON_MESSAGE), writes the same text to .work/watch/notice.md (which
`setup.py check --quick` prints at the next session start, until `start` or `stop` clears it)
and exits. Its log is .work/watch/watch.log; its pid and start time are in
.work/watch/watcher.json. For tests only: BATON_WATCH_POLL (seconds between checks),
BATON_WATCH_STALE_SECONDS (the stale threshold) and BATON_WATCH_INFLIGHT_CMD (the check's command).

Exit codes: 0 done, 2 refused (not the orchestrator, or no project here).
"""
from __future__ import annotations

import argparse
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import job      # noqa: E402
from ticketlib.github import Ctx, Runner, read_config   # noqa: E402
from ticketlib.model import ContractError, identity_of, role_of   # noqa: E402
from ticketlib.reports import HEARTBEAT_EVERY, beat, read_beat   # noqa: E402

DEFAULT_STALE_MINUTES = 30
MIN_STALE_MINUTES = 10              # at least twice HEARTBEAT_EVERY, so a live session is never "stale"
POLL_SECONDS = 60
CHECK_TIMEOUT = 180                 # the one `ticket.py inflight` run (a tracker sync and a few reads)
STOP_WAIT = 5.0
START_WAIT = 5.0
NOTICE_CAP = 600
# What the walk up the process tree passes over: shells, python and wrappers that only run something else.
SKIP_COMM = {"sh", "bash", "zsh", "dash", "fish", "ksh", "csh", "tcsh", "ash", "env", "timeout", "nohup",
             "setsid", "sudo", "time", "xargs", "stdbuf", "nice", "script",
             "bwrap", "firejail", "sandbox-exec", "unshare", "nsenter", "chroot", "proot"}
MIN_ANCESTOR_AGE = 10               # seconds: a younger "ancestor" is a per-command wrapper that dies with this command
WALK_LIMIT = 25
FALLBACK_RESUME = "start a new orchestrator session and type /bt-resume"

assert MIN_STALE_MINUTES * 60 >= 2 * HEARTBEAT_EVERY


class Refused(Exception):
    pass


def watch_dir(root: Path) -> Path:
    return root / ".work" / "watch"


def log(root: Path, text: str):
    try:
        watch_dir(root).mkdir(parents=True, exist_ok=True)
        with open(watch_dir(root) / "watch.log", "a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{os.getpid()}] {text}\n")
    except OSError:
        pass


def need_orchestrator(a):
    """The role the way ticket.py reads it: --as or AGENT_SIGNATURE. A sub-agent or implementer never starts a watcher."""
    env_sig = os.environ.get("AGENT_SIGNATURE")
    if a.sig and env_sig and identity_of(a.sig) != identity_of(env_sig):
        raise Refused(f"--as says '{a.sig}' but this session is '{env_sig}' (AGENT_SIGNATURE); sign as the role you are")
    role = role_of(a.sig or env_sig)
    if role != "orchestrator":
        raise Refused(f"only the orchestrator runs the watcher (this session is {role or 'unsigned'}); "
                      "sub-agents and implementers never do")


# --------------------------------------------------------------------------
# The process the session runs under
# --------------------------------------------------------------------------

def proc_info(pid: int) -> tuple[int, str] | None:
    """(parent pid, command name) for a pid. /proc where there is one, else `ps -o ppid=,comm= -p`; None when unknown."""
    try:
        head, _, rest = Path(f"/proc/{int(pid)}/stat").read_text().rpartition(")")
        return int(rest.split()[1]), head.partition("(")[2]
    except (OSError, ValueError, IndexError):
        pass
    try:
        r = subprocess.run(["ps", "-o", "ppid=,comm=", "-p", str(int(pid))], text=True, capture_output=True, timeout=10)
        parts = r.stdout.strip().split(None, 1)
        if r.returncode == 0 and len(parts) == 2:
            return int(parts[0]), os.path.basename(parts[1].strip()).lstrip("-")
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def skipped(comm: str) -> bool:
    name = os.path.basename(comm).lstrip("-").lower()          # "-bash" is a login shell
    return name in SKIP_COMM or name.startswith(("python", "pypy"))


def ancestor_age(start: str | None) -> float | None:
    """Seconds a process has run, from job.process_start's value (Linux clock ticks since boot, or ps lstart);
    None when it can't be told."""
    if not start:
        return None
    try:
        if start.isdigit():
            uptime = float(Path("/proc/uptime").read_text().split()[0])
            return uptime - int(start) / os.sysconf("SC_CLK_TCK")
        return time.time() - time.mktime(time.strptime(" ".join(start.split()), "%a %b %d %H:%M:%S %Y"))
    except (OSError, ValueError, IndexError):
        return None


def find_ancestor(pid: int | None = None) -> dict | None:
    """The nearest ancestor of `pid` (default: this process) that is not a shell, python or a wrapper, as
    {pid, start, comm}; None when the walk finds none or the system can't say (Windows, no ps)."""
    cur = pid if pid is not None else os.getpid()
    for _ in range(WALK_LIMIT):
        info = proc_info(cur)
        if not info or info[0] <= 1:
            return None
        cur = info[0]
        up = proc_info(cur)
        if not up:
            return None
        if not skipped(up[1]):
            start = job.process_start(cur)
            age = ancestor_age(start)
            if age is None or age < MIN_ANCESTOR_AGE:   # unknown, or a per-command wrapper: the heartbeat alone
                return None
            return {"pid": cur, "start": start, "comm": up[1]}
    return None


# --------------------------------------------------------------------------
# State
# --------------------------------------------------------------------------

def state_file(root: Path) -> Path:
    return watch_dir(root) / "watcher.json"


def read_state(root: Path) -> dict:
    return job.read_json(state_file(root))


def running(state: dict) -> bool:
    return job.pid_alive(state.get("pid"), state.get("start"))


def stale_seconds(cfg: dict) -> float:
    env = os.environ.get("BATON_WATCH_STALE_SECONDS")
    if env:
        return float(env)
    try:
        minutes = float(cfg.get("watch_stale_minutes", DEFAULT_STALE_MINUTES))
    except (TypeError, ValueError):
        minutes = DEFAULT_STALE_MINUTES
    return max(minutes, MIN_STALE_MINUTES) * 60


def poll_seconds() -> float:
    try:
        return max(0.05, float(os.environ.get("BATON_WATCH_POLL", POLL_SECONDS)))
    except ValueError:
        return POLL_SECONDS


def stop_watcher(root: Path) -> bool:
    """Stop the watcher recorded for this checkout (if it is the process we recorded, not a reused pid). True if one ran."""
    st = read_state(root)
    was = running(st)
    state_file(root).unlink(missing_ok=True)            # first: the watcher leaves when its record is not its own
    if was:
        job.kill_group(st["pid"])
        deadline = time.monotonic() + STOP_WAIT
        while running(st) and time.monotonic() < deadline:
            time.sleep(0.05)
        if running(st):
            job.kill_group(st["pid"], signal.SIGKILL)
    return was


def clear_notice(root: Path):
    (watch_dir(root) / "notice.md").unlink(missing_ok=True)


# --------------------------------------------------------------------------
# The message
# --------------------------------------------------------------------------

def repo_name(root: Path) -> str:
    """The project's folder name (the main checkout's, from the git common dir): no GitHub call."""
    try:
        common = job.common_dir(root)
        if common.name == ".git":
            return common.parent.name
    except (job.JobError, OSError):
        pass
    return root.name


def resume_phrase(cfg: dict) -> str:
    cmd = cfg.get("resume_command")
    if isinstance(cmd, str) and cmd.strip():
        return f"run: {cmd.strip()}"
    return FALLBACK_RESUME


def notice_text(root: Path, cfg: dict, line: str) -> str:
    return (f"The orchestrator session for {repo_name(root)} ended while work was still going: {line} "
            f"To pick up where it stopped, {resume_phrase(cfg)}")


def check_inflight(root: Path) -> tuple[bool, str]:
    """(something may be in flight, the line to say). One `ticket.py inflight` run; an error counts as 'maybe'."""
    env = os.environ.get("BATON_WATCH_INFLIGHT_CMD")
    argv = shlex.split(env) if env else [sys.executable, str(Path(__file__).resolve().parent / "ticket.py"), "inflight"]
    try:
        r = subprocess.run(argv, cwd=root, text=True, capture_output=True, timeout=CHECK_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        log(root, f"inflight check failed: {e}")
        return True, "I couldn't check what was still in flight."
    first = (r.stdout.strip().splitlines() or [""])[0]
    if r.returncode == 1:
        return False, first
    if r.returncode == 0 and first:
        return True, first
    log(root, f"inflight check exit {r.returncode}: {(r.stderr.strip() or r.stdout.strip())[:200]}")
    return True, "I couldn't check what was still in flight."


def tell_owner(root: Path, cfg: dict, text: str):
    """notify_command (through Ctx.notify, so `{message}`, the last argument and BATON_MESSAGE work as everywhere
    else) and the same text in notice.md, which the next session start prints."""
    wd = watch_dir(root)
    wd.mkdir(parents=True, exist_ok=True)
    (wd / "notice.md").write_text(text + "\n")
    if (cfg.get("notify_command") or "").strip():
        try:
            Ctx(root, Runner(root), None).notify(text)
        except (ContractError, OSError) as e:
            log(root, f"notify_command failed: {e}")


# --------------------------------------------------------------------------
# The watcher
# --------------------------------------------------------------------------

def session_gone(root: Path, st: dict, stale: float, started: float) -> str | None:
    """Why the session counts as gone, or None while it looks alive."""
    anc = st.get("ancestor")
    if anc and not job.pid_alive(anc.get("pid"), anc.get("start")):
        return f"the process it watched ({anc.get('comm')}, pid {anc.get('pid')}) ended"
    beat_at = read_beat(root)
    age = time.time() - (beat_at if beat_at is not None else started)
    if age > stale:
        return f"no heartbeat for {age / 60:.1f} minutes"
    return None


def cmd_run(a) -> int:
    root = Path(a.root)
    me, started = os.getpid(), time.time()
    cfg = read_config(root, "project.json")
    stale, poll = stale_seconds(cfg), poll_seconds()
    anc = ({"pid": a.ancestor_pid, "start": a.ancestor_start, "comm": a.ancestor_comm or "?"}
           if a.ancestor_pid else None)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    job.write_json(state_file(root), {"pid": me, "start": job.process_start(me), "started": started,
                                      "ancestor": anc, "stale_seconds": stale, "poll": poll})
    log(root, f"watching: {anc['comm'] + ' pid ' + str(anc['pid']) if anc else 'heartbeat only'}; "
              f"stale after {stale:.0f}s; checks every {poll:g}s")
    while True:
        st = read_state(root)
        if st.get("pid") != me:
            log(root, "stopped or replaced; exiting quietly")
            return 0
        why = session_gone(root, st, stale, started)
        if why:
            break
        time.sleep(poll)
    log(root, f"session gone: {why}; checking what is in flight")
    anything, line = check_inflight(root)
    if read_state(root).get("pid") != me:               # stopped or replaced while we checked
        log(root, "stopped or replaced during the check; exiting quietly")
        return 0
    state_file(root).unlink(missing_ok=True)
    if not anything:
        log(root, "nothing in flight; a normal end, exiting quietly")
        return 0
    text = notice_text(root, cfg, line)
    tell_owner(root, cfg, text)
    log(root, f"told the owner: {text}")
    return 0


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------

def cmd_start(a) -> int:
    need_orchestrator(a)
    root = job.project_root()
    replaced = stop_watcher(root)
    clear_notice(root)                                  # the owner is back: an old notice is stale
    beat(root)                                          # the clock starts now, not at the last session's last stamp
    anc = ({"pid": a.ancestor_pid, "start": job.process_start(a.ancestor_pid), "comm": "given"}
           if a.ancestor_pid else find_ancestor())
    argv = [sys.executable, str(Path(__file__).resolve()), "_run", "--root", str(root)]
    if anc:
        argv += ["--ancestor-pid", str(anc["pid"]), "--ancestor-start", anc["start"] or "", "--ancestor-comm", anc["comm"]]
    watch_dir(root).mkdir(parents=True, exist_ok=True)
    proc = job.detach(argv, watch_dir(root) / "watch.log", root)
    deadline = time.monotonic() + START_WAIT
    while read_state(root).get("pid") != proc.pid and time.monotonic() < deadline and proc.poll() is None:
        time.sleep(0.05)
    if read_state(root).get("pid") != proc.pid:
        raise Refused(f"the watcher did not start; see {os.path.relpath(watch_dir(root) / 'watch.log', root)}")
    what = f"{anc['comm']} (pid {anc['pid']}) and the heartbeat" if anc else "the heartbeat"
    print(f"watcher started (pid {proc.pid}){', replacing the old one' if replaced else ''}: "
          f"watching {what}; it tells the owner if this session ends with work in flight")
    return 0


def cmd_stop(a) -> int:
    need_orchestrator(a)
    root = job.project_root()
    was = stop_watcher(root)
    clear_notice(root)
    print("watcher stopped" if was else "no watcher was running")
    return 0


def cmd_status(a) -> int:
    root = job.project_root()
    st = read_state(root)
    if not running(st):
        print("watcher: not running")
        return 0
    beat_at = read_beat(root)
    age = f"{job.fmt_age(time.time() - beat_at)} old" if beat_at is not None else "missing"
    anc = st.get("ancestor")
    watched = (f"{anc.get('comm')} pid {anc.get('pid')} "
               f"({'alive' if job.pid_alive(anc.get('pid'), anc.get('start')) else 'ended'})") if anc else "none (heartbeat only)"
    print(f"watcher: running (pid {st['pid']}); heartbeat {age}, stale after {st.get('stale_seconds', 0) / 60:g} min; "
          f"watching process: {watched}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="watch.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--as", dest="sig", help='identity "<role>" (or AGENT_SIGNATURE)')
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start", help="start the watcher, replacing any for this checkout (orchestrator only)")
    s.add_argument("--ancestor-pid", type=int, help="watch this pid instead of the one found by walking up")
    s.set_defaults(fn=cmd_start)
    s = sub.add_parser("stop", help="a normal end: the watcher exits quietly (orchestrator only)")
    s.set_defaults(fn=cmd_stop)
    s = sub.add_parser("status", help="running or not, the heartbeat's age, the process watched")
    s.set_defaults(fn=cmd_status)
    s = sub.add_parser("_run", help=argparse.SUPPRESS)
    s.add_argument("--root", required=True)
    s.add_argument("--ancestor-pid", type=int)
    s.add_argument("--ancestor-start")
    s.add_argument("--ancestor-comm")
    s.set_defaults(fn=cmd_run)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    try:
        return a.fn(a)
    except (Refused, job.JobError) as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

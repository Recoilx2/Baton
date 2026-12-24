#!/usr/bin/env python3
"""relay.py: starts headless implementer sessions for the jobs `ticket.py next` names.

Two-harness mode: the owner talks to the orchestrator, and nothing else starts
the implementer's session. This does, as plain stdlib Python. The method is the
loop (bt-implement, bt-implement-spec: success goes to review, failure goes to
bt-diagnosing-bugs, then a stuck handoff); the relay adds no judgement.

  relay.py start --as implementer#1 [--detach] [--once] [--max-jobs N] [--limit 8h]
  relay.py stop [--as <identity> | --all]     the current session finishes, then the relay exits
  relay.py review --pr <n> [--as reviewer#1] [--limit 1h]   one headless reviewer run (below)
  relay.py loop [--limit 4h] [--every 10m]    the orchestrator's routine steps (below)
  relay.py status                             one line per relay
  relay.py log [--as <identity>] --tail N     capped tail (default 20, at most 100) of the newest session log

Per job: claim first for "Build #n" (a refused claim moves on, no tokens spent);
write the prompt to .work/relay/<identity>/<seq>.md; run
project.json `harness_commands[<Harness>]` (a list, or a string; `{prompt}` or
`{prompt_file}` is replaced, and `{model_args}` expands to the implementer
role's argv words) with AGENT_SIGNATURE set and tools/agents/guard
first on PATH. The child's stdout and stderr go ONLY to <seq>.log, never to this
process, so an orchestrator that starts a relay never reads its output. Then check
progress: a new signed comment by this identity, or a new commit on the ticket or
batch branch, since the session started.

`review` is for a reviewer on another harness than the orchestrator's (roles.reviewer): the same
command, guard, environment and log as an implementer session, one fresh run per review, from a brief written
under .work/reviews/<n>/ (the PR's diff, its tickets, the round, the findings path). The run records its own
verdict with `ticket.py review`: exit 0 when a new one signed by its identity is on the PR, else 3 with the log's last words.

`loop` runs in the background as the orchestrator (default identity orchestrator#loop) and does only the routine
jobs `next` names (LOOP_JOBS); one per identity (a pid lock), and `next` hands out nothing while it runs.
Anything else it prints verbatim and exits 0; the orchestrator does that job. `relay.py stop --as <it>` stops it. When a
job it ran fails, it prints what happened, records a `Note` ("Loop stopped: ...") on the housekeeping spec and exits 3.

Exit codes: 0 stopped (stop file, SIGINT, --once or --max-jobs reached); 2 refused
(bad config, or this identity is already running: a pid lock); 3 halted for the
owner (`notify_command`): a session ended with no progress; the state file and the printed line carry the log's last
words, the owner's notifier and the signed Note on the ticket (stale-claim rule b) never do.
The first SIGINT lets the session finish; the second is forwarded to the child.
A SIGTERM ends the session's whole process group (SIGTERM, then SIGKILL) and stops.
The relay never releases claims.
Preflight (exit 2) needs a passing `tools/agents/setup smoke` for the harness (project.md, Smoke
test results). A session that outlasts --limit (default 8h) is killed (SIGTERM, then
SIGKILL) and logged; the usual progress check follows.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re

import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import job      # noqa: E402
from harness import REVIEWER_ROLES, extras_lines, forget_rules, model_args_of, role_command, smoke_verified   # noqa: E402  (one parser for Extras, one rule for command templates)
import ticket   # noqa: E402
from ticketlib.sessions import KEEP_SESSION_LOGS, prune_sessions   # noqa: E402

STOPPED, REFUSED, HALTED = 0, 2, 3
LOG_DEFAULT, LOG_CAP = 20, 100
SESSION_LIMIT = "8h"        # safety timeout for one session; plumbing, not a process rule
KILL_GRACE = 5              # seconds between SIGTERM and SIGKILL at the limit
RETRY_SLEEPS = (30, 60, 120)  # a failing gh read gets three more tries, backing off each time
NO_HARNESS = ("no implementer harness: set roles.implementer in docs/agents/project.json "
              "(the setup session does this), or pass --harness <name>")
SHELL_RULE = ("Your shell allows only listed commands, each part checked on its own: one plain command per call "
              "(no `cd`, pipes, `;`, `&&` or redirection); read files with the read, glob and grep tools.")
INSTRUCTIONS = ("Follow AGENTS.md; the skill the job names does the work (if your tool can't load skills, read "
                ".agents/skills/<name>/SKILL.md). Do this one job only. When it is done, or you are "
                "stuck, hand off (`python3 tools/agents/ticket.py handoff`) and exit. " + SHELL_RULE)


class Refused(Exception):
    pass


def say(text: str, cap: int = 200):
    """The relay's own output: one short line at a time. Child output never comes through here."""
    print(job.clip(text, cap), flush=True)


def last_words(log: Path) -> str:
    """The session's last words, for the orchestrator to judge: the log's last `REFUSED:` line (ticket.py's own
    output) if any, and its last non-empty line, each clipped to 200 characters. The log is shown, never parsed."""
    try:
        lines = [x.strip() for x in log.read_text(errors="replace").splitlines() if x.strip()]
    except OSError:
        return ""
    refused = [x for x in lines if x.startswith("REFUSED:")][-1:]
    return " | ".join(job.clip(x, 200) for x in dict.fromkeys(refused + lines[-1:]))


def gh_read(fn, *args, **kw):
    """A GitHub read gets three more tries, with growing waits, before it
    counts as a failure; one bad response doesn't halt the relay."""
    for attempt, delay in enumerate((0, *RETRY_SLEEPS)):
        if delay:
            time.sleep(delay)
        try:
            return fn(*args, **kw)
        except ticket.ContractError:
            if attempt == len(RETRY_SLEEPS):
                raise


# --------------------------------------------------------------------------
# Files: lock, state, stop file, prompts
# --------------------------------------------------------------------------

class Files:
    def __init__(self, root: Path, ident: str):
        self.root, self.ident = root, ident
        d = job.state_dir(root, "relay", per_worktree=False)
        self.pid, self.stop, self.state = (d / f"{ident}.{x}" for x in ("pid", "stop", "state"))
        self.work = root / ".work" / "relay" / ident

    def rel(self, p: Path) -> str:
        return os.path.relpath(p, self.root)

    def pid_info(self) -> tuple[int | None, str | None]:
        """(pid, start time): old plain-pid lock files have no start time."""
        try:
            text = self.pid.read_text().strip()
        except OSError:
            return None, None
        try:
            data = json.loads(text)
        except ValueError:
            try:
                return int(text), None
            except ValueError:
                return None, None
        if isinstance(data, dict):
            return data.get("pid"), data.get("start")
        return (data, None) if isinstance(data, int) else (None, None)  # a plain pid is old state

    def holder(self) -> int | None:
        pid, start = self.pid_info()
        return pid if job.pid_alive(pid, start) else None

    def lock(self):
        """One relay per identity on this machine: an exclusive pid file."""
        for _ in range(3):
            if self.holder():
                raise Refused(f"{self.ident} is already running (pid {self.holder()}); `relay.py stop --as \"{self.ident}\"` first")
            self.pid.unlink(missing_ok=True)
            try:
                fd = os.open(self.pid, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                continue
            with os.fdopen(fd, "w") as f:
                json.dump({"pid": os.getpid(), "start": job.process_start(os.getpid())}, f)
            self.stop.unlink(missing_ok=True)       # a stop meant for the last run
            self.work.mkdir(parents=True, exist_ok=True)
            return
        raise Refused(f"could not take the lock for {self.ident}")

    def unlock(self):
        if self.holder() == os.getpid():
            self.pid.unlink(missing_ok=True)

    def update(self, **kw):
        st = job.read_json(self.state)
        st.update(kw, pid=os.getpid(), ident=self.ident, updated=time.time())
        job.write_json(self.state, st)

    def next_seq(self) -> str:
        seqs = [int(m.group(1)) for p in self.work.glob("*.md") if (m := re.fullmatch(r"(\d+)\.md", p.name))]
        return f"{max(seqs, default=0) + 1:03d}"

    def prune(self, keep: int = KEEP_SESSION_LOGS):
        """Keep the newest sessions, prompts and logs alike (the same rule `ticket.py tidy` applies)."""
        prune_sessions(self.work, keep)


# --------------------------------------------------------------------------
# Config and the child
# --------------------------------------------------------------------------

def role_config(ctx) -> dict:
    """Harness, model and effort for the implementer: the role table, or the raw --as's old parts.

    ctx.sig, not need_sig()'s identity: an old long signature is the only record
    of its harness and model on projects that have no role table yet."""
    role = (ctx.project.get("roles") or {}).get("implementer") or {}
    if isinstance(role, dict) and role.get("harness"):
        return role
    parts = (ctx.sig or "").split(" · ")
    if len(parts) >= 2:
        return {"harness": parts[1].strip(), "model": " · ".join(parts[2:]).strip(), "effort": "default"}
    return {}


def harness_of(ctx) -> str:
    return role_config(ctx).get("harness", "")


def hard_config(role: dict) -> dict:
    """The optional stronger role for a ticket that has climbed the ladder."""
    hard = (role or {}).get("hard") or {}
    return hard if isinstance(hard, dict) else {}


def hard_ticket(ctx, job_text: str) -> int | None:
    """The ticket number when this job is a ladder or 'hard' ticket, else None."""
    m = re.match(r"(?:Build|Resume) #(\d+)", job_text)
    if not m:
        return None
    n = int(m.group(1))
    try:
        issue = ctx.issue(n)
    except ticket.ContractError:
        return None
    if "hard" in ticket.label_names(issue["labels"]) or \
            ticket.keyword_comments(issue["comments"], ticket.KW_LADDER):
        return n
    return None


def detach_argv(ctx, a, sig: str, harness: str, max_jobs: int | None) -> list[str]:
    """The child's argv: the bare identity, plus --harness when no role table can name it."""
    argv = [sys.executable, str(Path(__file__).resolve()), "start", "--as", sig, "--every", str(a.every),
                "--limit", a.limit]
    argv += ["--max-jobs", str(max_jobs)] if max_jobs is not None else []
    if not (ctx.project.get("roles") or {}).get("implementer"):
        argv += ["--harness", harness]       # the child has only the stripped identity
    return argv


def child_env(root: Path, sig: str, base: dict | None = None, harness: str | None = None) -> dict:
    """AGENT_SIGNATURE, the gh guard first on PATH (the hook-free guard, enforced here), and for a review run
    BATON_HARNESS: how `ticket.py review` knows the verdict came from a relay-launched reviewer.
    BATON_GH_LOG is deliberately kept so a pilot's sessions write to the same gh call log."""
    env = dict(base if base is not None else os.environ)
    guard = str(root / "tools" / "agents" / "guard")
    rest = [d for d in env.get("PATH", "").split(os.pathsep) if d and d != guard]
    env["PATH"] = os.pathsep.join([guard] + rest)
    env["AGENT_SIGNATURE"] = sig
    env.pop("BATON_HARNESS", None)
    if harness:
        env["BATON_HARNESS"] = harness
    env["PWD"] = str(root)          # a harness's shell tool may start in $PWD, not the process's working dir
    env.pop("BATON_SMOKE_MARK", None)                       # only the smoke test sets it
    return env


def launch(ctx, role_name: str, prompt: str = "", prompt_file: str = "", model_args=None, harness: str = "") -> list[str]:
    """harness.role_command, with its complaints as Refused."""
    try:
        return role_command(ctx.project, role_name, prompt, prompt_file, model_args, harness)
    except ValueError as e:
        raise Refused(str(e))


def smoke_line_needed(root: Path, harness: str, role: str = "implementer"):
    if not smoke_verified(root, harness, role):
        raise Refused(f'no passing smoke test for {harness}: run `python3 tools/agents/setup smoke --harness "{harness}" '
                      f'--role {role}` first')


def write_prompt(files: Files, sig: str, job_text: str, seq: str) -> Path:
    lines = [f"You are {sig}. `AGENT_SIGNATURE` is already set to it; sign as it.", "",
             f"Do this one job: {job_text}", "", INSTRUCTIONS]
    extras = extras_lines(files.root, "implementer")
    if extras:
        lines += ["", "Session-start instructions for this project (docs/agents/project.md, Extras):"]
        lines += [f"- {x}" for x in extras]
    path = files.work / f"{seq}.md"
    path.write_text("\n".join(lines) + "\n")
    return path


# --------------------------------------------------------------------------
# Jobs and progress
# --------------------------------------------------------------------------

class Watch:
    """What to look at for progress: issues (signed comments by this identity) and branches (commits)."""
    def __init__(self, issues=(), branches=()):
        self.issues, self.branches = list(dict.fromkeys(issues)), list(dict.fromkeys(branches))


def ticket_branch(n: int, issue: dict) -> str:
    """The branch this ticket's work is on: `claim` reuses the first Claimed note's branch."""
    return ticket.claimed_branch(issue.get("comments") or []) or f"ticket/{n}-{ticket.slug(issue['title'])}"


def watch_for(ctx, job_text: str) -> Watch | None:
    if m := re.match(r"(?:Build|Resume) #(\d+)", job_text):
        n = int(m.group(1))
        return Watch([n], [ticket_branch(n, ctx.issue(n))])
    if m := re.match(r"Merge PR #(\d+) into (\S+?):", job_text):
        pr = ctx.pr(int(m.group(1)))
        return Watch(ticket.closing_refs(pr["body"]), [m.group(2).rstrip(".")])
    if m := re.match(r"Run the batch on spec #(\d+) \(target (\S+?)\)", job_text):
        spec, target = int(m.group(1)), m.group(2)
        issues = ctx.r.json(["gh", "issue", "list", "--state", "open", "--limit", "300", "--json",
                             "number,title,comments"]) or []
        members = [i for i in issues if ticket.active_batch(i["comments"], ctx.orch) == target]
        return Watch([spec] + [i["number"] for i in members],
                     [target] + [ticket_branch(i["number"], i) for i in members])
    return None


def branch_head(ctx, branch: str) -> str:
    try:
        return ctx.r.run(["gh", "api", f"repos/{ctx.repo()}/git/ref/heads/{branch}", "--jq", ".object.sha"]).strip()
    except ticket.ContractError:
        return ""


def snapshot(ctx, ident: str, watch: Watch) -> tuple:
    mine = []
    for n in watch.issues:
        cs = [c for c in ctx.issue(n)["comments"]
              if ticket.parse_signature(c.get("body")) and ticket.identity_of(ticket.parse_signature(c["body"])) == ident]
        mine.append((n, len(cs)))
    return tuple(mine), tuple((b, branch_head(ctx, b)) for b in watch.branches)


def verdicts(ctx, n: int, ident: str) -> int:
    """The verdicts (Approved, Changes requested) PR #n carries from this identity."""
    comments = ctx.pr(n)["comments"]
    return sum(ticket.identity_of(ticket.parse_signature(c["body"])) == ident
               for kw in (ticket.KW_APPROVED, ticket.KW_CHANGES) for c in ticket.keyword_comments(comments, kw))


def post_halt_notes(ctx, watch: Watch | None, text: str):
    """Rule (b) of stale claims reads this: a signed Note on each watched in-progress ticket with a claim."""
    for n in (watch.issues if watch else []):
        issue = ctx.issue(n)
        if ticket.active_claim(issue["comments"]) and "in-progress" in ticket.label_names(issue["labels"]):
            ctx.comment("issue", n, "Note", text)


# --------------------------------------------------------------------------
# The loop
# --------------------------------------------------------------------------

class Relay:
    def __init__(self, ctx, files: Files, sig: str, every: float, limit: float = 8 * 3600, role: dict | None = None):
        self.ctx, self.files, self.sig, self.every, self.limit = ctx, files, sig, every, limit
        self.role = role if role is not None else role_config(ctx)
        self.interrupts, self.child, self.terminated, self.watch = 0, None, False, None
        self.board = None                               # the board stamp as last read (a 304 repeats it)

    # signals ------------------------------------------------------------
    def on_signal(self, signum, frame):
        if signum == signal.SIGTERM:
            self.terminated = True
            if self.child and self.child.poll() is None:
                job.kill_group(self.child.pid, signal.SIGTERM)
                time.sleep(KILL_GRACE)                  # let the group go quietly, then make sure
                job.kill_group(self.child.pid, signal.SIGKILL)
                say("SIGTERM: ending the session's process group")
            return
        self.interrupts += 1
        if self.interrupts >= 2 and self.child and self.child.poll() is None:
            job.kill_group(self.child.pid, signal.SIGINT)
            say("second interrupt: forwarded to the session")
        elif self.interrupts == 1:
            say("interrupt: finishing the current session, then stopping (again to forward it)")

    def should_stop(self) -> bool:
        return self.terminated or self.interrupts > 0 or self.files.stop.exists()

    def sleep(self, seconds: float):
        end = time.time() + seconds
        while not self.should_stop() and time.time() < end:
            time.sleep(min(1.0, max(0.0, end - time.time())))

    # waiting for a job --------------------------------------------------
    def world(self):
        """What "has anything changed?" compares: the board's newest update and every branch head on origin,
        because claimability depends on both (a push can clear a refused claim without touching the board).
        None when either read fails, which means a full check."""
        board = ticket.latest_update(self.ctx)
        if board == ticket.mirror.UNCHANGED:
            board = self.board                  # a 304 means "as at this relay's last read"
        elif board is not None:
            self.board = board
        code, heads, _ = self.ctx.r.run_result(["git", "ls-remote", "--heads", "origin"])
        return None if board is None or code else (board, heads)

    def wait_for_job(self, refused: dict):
        """The cheap idle probe (one call for the newest-updated item, one `git ls-remote`) and a full
        `next` only when something changed. None when asked to stop."""
        seen, checked = None, False
        while not self.should_stop():
            stamp = self.world()
            if not checked or stamp is None or stamp != seen:
                found = gh_read(ticket.next_job, self.ctx, "implementer", relay=True)
                seen, checked = stamp, True
                # Nothing changed since a job was refused: don't retry it just because this wait started a new poll.
                previous = refused.get(found)
                if found and not (previous is not None and stamp == previous):
                    return found, stamp
            self.sleep(self.every)
        return None, None

    # one session --------------------------------------------------------
    def run_child(self, argv: list[str], log: Path, harness: str | None = None) -> int:
        with open(log, "ab") as out:
            self.child = subprocess.Popen(argv, cwd=self.ctx.root, env=child_env(self.ctx.root, self.sig, harness=harness),
                                          stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                          start_new_session=True)
        deadline = time.time() + self.limit
        while True:
            try:
                return self.child.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                if time.time() >= deadline:
                    return self.kill_at_limit(log)

    def kill_at_limit(self, log: Path) -> int:
        """A hung session must not stall the relay: SIGTERM its group, SIGKILL after a grace, log it,
        (the usual progress check still runs)."""
        job.kill_group(self.child.pid, signal.SIGTERM)
        try:
            self.child.wait(timeout=KILL_GRACE)
        except subprocess.TimeoutExpired:
            pass
        job.kill_group(self.child.pid, signal.SIGKILL)   # the group, even if the leader already exited
        self.child.wait()
        with open(log, "a") as f:
            f.write(f"\nrelay: session killed at its limit ({job.fmt_age(self.limit)})\n")
        return 124

    def halt(self, reason: str, watch: Watch | None = None, log: Path | None = None, note: str | None = None, words: str = "") -> int:
        """`words`: the session's last words, harness log text: the state file and the printed line keep them; the notifier doesn't."""
        where = f"; log {self.files.rel(log)}" if log else ""
        w = watch or self.watch                         # a gh error can halt us with no watch to hand in
        if w:
            with contextlib.suppress(ticket.ContractError):
                post_halt_notes(self.ctx, w, note or f"Relay halted: {reason}.")
        shown = f"{reason}; its last words: {words}" if words else reason
        self.files.update(state="halted", result=shown)
        self.ctx.notify(f"relay {self.files.ident} halted: {reason}{where}")
        say(f"HALTED: {shown}{where}", 600)
        return HALTED

    def loop(self, max_jobs: int | None) -> int:
        ctx, files = self.ctx, self.files
        sessions, refused = 0, {}
        files.update(state="idle", job=None, result=None)
        while True:
            if self.should_stop():
                return self.stopped("stopped")
            if max_jobs is not None and sessions >= max_jobs:
                return self.stopped("job limit reached")
            job_text, stamp = self.wait_for_job(refused)
            if job_text is None:
                return self.stopped("stopped")
            if m := re.match(r"Build #(\d+)", job_text):
                try:
                    with contextlib.redirect_stdout(io.StringIO()):
                        ticket.cmd_claim(ctx, argparse.Namespace(number=int(m.group(1))))
                except ticket.ContractError as e:
                    refused[job_text] = stamp
                    if stamp is None:                   # nothing changed to compare: back off before retrying
                        self.sleep(self.every)
                    say(f"claim refused on #{m.group(1)}: {e}; moving on")
                    continue
                self.watch = Watch([int(m.group(1))])   # the claim is held: a halt must note it
            watch = gh_read(watch_for, ctx, job_text)
            self.watch = watch
            if watch is None:
                return self.halt(f"unrecognised job '{job.clip(job_text, 80)}'", None, None)
            before = gh_read(snapshot, ctx, files.ident, watch)
            seq = files.next_seq()
            prompt_file = write_prompt(files, self.sig, job_text, seq)
            log = files.work / f"{seq}.log"
            hard = hard_config(self.role)
            hard_n = hard_ticket(ctx, job_text) if hard else None
            if hard_n:
                model_args = model_args_of(hard)
                say(f"relay {files.ident}: hard ticket #{hard_n}: {hard.get('model', '?')}, "
                    f"effort {hard.get('effort', '?')}")
            else:
                model_args = model_args_of(self.role)
            argv = launch(ctx, "implementer", prompt_file.read_text(), str(prompt_file), model_args, self.role.get("harness", ""))
            files.update(state="running", job=job.clip(job_text, 80), seq=seq, started=time.time(), log=files.rel(log))
            say(f"session {seq}: {job.clip(job_text, 100)}")
            sessions += 1
            rc = self.run_child(argv, log)
            self.child = None
            if self.terminated:
                return self.stopped("terminated by SIGTERM")
            if self.interrupts >= 2:
                return self.stopped("session cut short by the second interrupt")
            progressed = gh_read(snapshot, ctx, files.ident, watch) != before
            result = f"exit {rc}, {'progress' if progressed else 'no progress'}"
            files.update(state="idle", last=f"session {seq}: {result}", result=result)
            files.prune(ctx.project.get("keep_session_logs", KEEP_SESSION_LOGS))
            say(f"session {seq} done: {result}")
            if not progressed:
                return self.halt("session ended without progress", watch, log, words=last_words(log),
                                 note="Relay session ended without progress: no new signed comment or commit on the "
                                      "ticket or batch branch. The relay halted; the owner is told.")
            self.watch = None                           # progress was made: a later halt mustn't note this ticket

    def stopped(self, why: str) -> int:
        self.files.update(state="stopped", result=why)
        say(f"{self.files.ident}: {why}")
        return STOPPED


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------

def preflight(ctx, sig: str | None, harness: str | None = None) -> tuple[str, Files, dict, str]:
    """`harness` is the explicit --harness for a project with no role table.

    ctx.sig still holds the original --as / AGENT_SIGNATURE here, so an old long
    signature can name the harness before need_sig() strips it to an identity.
    """
    try:
        sig = ctx.need_sig()
    except ticket.ContractError as e:
        raise Refused(str(e))
    if ticket.role_of(sig) != "implementer":
        raise Refused("a relay runs implementer sessions; sign as implementer#<n>")
    role = role_config(ctx)
    harness = (harness or "").strip() or harness_of(ctx)
    if not harness:
        raise Refused(NO_HARNESS)
    argv = launch(ctx, "implementer", model_args=model_args_of(role) or model_args_of(hard_config(role)), harness=harness)
    smoke_line_needed(ctx.root, harness)
    path = child_env(ctx.root, sig)["PATH"]
    if not shutil.which(argv[0], path=path):
        raise Refused(f"'{argv[0]}' (the {harness} command) isn't on PATH; fix harness_commands or install it")
    if not (ctx.root / "tools" / "agents" / "guard").is_dir():
        raise Refused("tools/agents/guard is missing; run `python3 tools/agents/setup check --fix`")
    files = Files(ctx.root, ticket.identity_of(sig))
    if files.holder():
        raise Refused(f"{files.ident} is already running (pid {files.holder()})")
    return sig, files, role, harness


def cmd_start(ctx, a) -> int:
    limit = job.parse_duration(a.limit)
    sig, files, role, harness = preflight(ctx, ctx.sig, a.harness)
    role = dict(role)
    role.setdefault("harness", harness)         # the child has no role table to fall back on
    say(f"relay {files.ident}: {role.get('harness', '?')}, model {role.get('model', '?')}, "
        f"effort {role.get('effort', '?')}")
    max_jobs = 1 if a.once else a.max_jobs
    if a.detach:
        files.work.mkdir(parents=True, exist_ok=True)
        log = files.work / "relay.log"
        argv = detach_argv(ctx, a, sig, harness, max_jobs)
        proc = job.detach(argv, log, ctx.root)
        for _ in range(100):                        # the child takes the lock within moments
            if files.holder() == proc.pid or proc.poll() is not None:
                break
            time.sleep(0.05)
        if proc.poll() is not None and files.holder() != proc.pid:
            raise Refused(f"the relay exited at once (code {proc.returncode}); see {files.rel(log)}")
        say(f"relay {files.ident} started (pid {proc.pid}, log {files.rel(log)})")
        return STOPPED
    files.lock()
    rl = Relay(ctx, files, sig, a.every, limit, role)
    old = {s: signal.signal(s, rl.on_signal) for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        say(f"relay {files.ident} running (pid {os.getpid()}); `relay.py stop` ends it after the current session")
        try:
            return rl.loop(max_jobs)
        except ticket.ContractError as e:
            return rl.halt(f"GitHub check failed: {e}", None, None)
    finally:
        for s, h in old.items():
            signal.signal(s, h)
        files.unlock()


def pr_brief(ctx, n: int, sig: str, role: str = "reviewer") -> Path:
    """Write the review brief for PR #n under .work/reviews/<n>/ (the reviewer identity is in each file name: two reviewers of a round don't share files) and return its path: the diff against the PR's
    base saved to a file (`git diff origin/<base>...<head>`: gh's own diff is capped), the tickets it closes, the
    round (earlier "Changes requested" verdicts + 1), the findings path, and the commands that start the review
    and record the verdict (`--second` for roles.reviewer2)."""
    pr = ctx.pr(n)
    rnd = len(ticket.keyword_comments(pr["comments"], ticket.KW_CHANGES)) + 1
    d = ctx.root / ".work" / "reviews" / str(n)
    d.mkdir(parents=True, exist_ok=True)
    diff, findings, brief = (d / f"{name}-{sig.replace('#', '')}-r{rnd}.{ext}" for name, ext in (("diff", "patch"), ("findings", "md"), ("brief", "md")))
    ticket.fetch_pr_refs(ctx, pr)
    rel = lambda p: os.path.relpath(p, ctx.root)
    base, head, sha = pr["baseRefName"], pr["headRefName"], pr["headRefOid"]
    diff.write_text(ctx.r.run(["git", "diff", f"origin/{base}...{sha}"]))
    flag = " --second" if role == "reviewer2" else ""
    review = f"python3 tools/agents/ticket.py review {n}"
    tickets = ", ".join(f"#{t}" for t in ticket.closing_refs(pr["body"])) or "none named; see the PR body"
    brief.write_text(
        f"Review PR #{n} (head `{head}`, base `{base}`, head commit {sha}) with the bt-code-review skill, as {sig}. Round {rnd}.\n\n"
        f"- Diff: {rel(diff)} (the PR's diff against `{base}`).\n"
        f"- Ticket(s) it closes: {tickets} (`gh issue view <n>`); PR body: `gh pr view {n}`.\n"
        f"- Round {rnd}: if earlier rounds requested changes (`gh pr view {n} --comments`), check each was addressed, "
        "then review the whole PR at this head.\n"
        "- Check the four sections (Standards, Spec, Fit, Proof) against CODING_STANDARDS.md, the ADRs and the ticket.\n"
        f"- Findings path: {rel(findings)}.\n"
        f"- Start with `{review} start`, then record your verdict yourself: `{review} approved{flag} --head {sha} --file {rel(findings)}` "
        f"or `{review} changes --file {rel(findings)}`.\n")
    return brief


def cmd_review(ctx, a) -> int:
    """One headless reviewer run on roles.reviewer's harness (--role reviewer2: roles.reviewer2's), from the
    brief the orchestrator wrote: the same command, environment, guard and log as an implementer session. A
    reviewer on the orchestrator's harness is a sub-agent instead, and is refused here."""
    roles = ctx.project.get("roles") or {}
    role = a.role
    rev = roles.get(role) or {}
    harness = (rev.get("harness") or "").strip() if isinstance(rev, dict) else ""
    if not harness:
        raise Refused(f"no reviewer harness: set roles.{role} in docs/agents/project.json (the setup session does this)")
    orch = roles.get("orchestrator")
    if isinstance(orch, dict) and harness.lower() == str(orch.get("harness") or "").lower():
        raise Refused(f"the reviewer's harness ({harness}) is the orchestrator's: launch it as a sub-agent")
    sig = (a.sig or ("reviewer#2" if role == "reviewer2" else "reviewer#1")).strip()   # two approvals need two identities
    if not re.fullmatch(r"reviewer(#[A-Za-z0-9_-]+)?", sig):
        raise Refused("a review run signs as reviewer#<n>")
    argv = launch(ctx, role)
    smoke_line_needed(ctx.root, harness, role)
    if not shutil.which(argv[0], path=child_env(ctx.root, sig)["PATH"]):
        raise Refused(f"'{argv[0]}' (the {harness} command) isn't on PATH; fix harness_commands or install it")
    files = Files(ctx.root, ticket.identity_of(sig))
    if files.holder():
        raise Refused(f"{files.ident} is already running (pid {files.holder()}); wait for it, or review as another identity (reviewer#2)")
    files.lock()                                    # one run per identity: the sequence numbers are its own
    try:
        brief = pr_brief(ctx, a.pr, sig, role)    # under the lock: a refused second run rewrites nothing
        seq = files.next_seq()
        prompt_file, log = files.work / f"{seq}.md", files.work / f"{seq}.log"
        prompt_file.write_text(f"You are {sig}. `AGENT_SIGNATURE` is already set to it. Review with the bt-code-review "
                               "skill. Record your verdict yourself: `ticket.py review <pr> start`, then `approved" + (" --second" if role == "reviewer2" else "") + " --head <sha> --file <findings>` "
                               "or `changes --file <findings>`; change no files except your findings file. " + SHELL_RULE + "\n\n"
                               + brief.read_text())
        argv = launch(ctx, role, prompt_file.read_text(), str(prompt_file))
        before = gh_read(verdicts, ctx, a.pr, files.ident)
        rc = Relay(ctx, files, sig, 0, job.parse_duration(a.limit), rev).run_child(argv, log, harness)
        recorded = gh_read(verdicts, ctx, a.pr, files.ident) > before
    finally:
        files.unlock()
    if recorded:
        say(f"review run {seq} on {harness}: exit {rc}; log {files.rel(log)}")
        return STOPPED
    say(f"review run {seq} on {harness}: no verdict recorded; log {files.rel(log)}; last words: {last_words(log)}", 600)
    return HALTED


def relay_files(root: Path) -> list[Path]:
    return sorted(job.state_dir(root, "relay", per_worktree=False).glob("*.state"))


def ident_arg(a) -> str | None:
    """The identity from --as (a full signature or just 'implementer#1') or AGENT_SIGNATURE."""
    text = (a.sig or os.environ.get("AGENT_SIGNATURE") or "").strip()
    ident = ticket.identity_of(text) or text
    return ident if ticket.IDENTITY.match(ident or "") else None


def cmd_stop(ctx, a) -> int:
    root = ctx.root
    idents = [p.stem for p in relay_files(root)] if a.all else [ident_arg(a)]
    idents = [i for i in idents if i]
    if not idents and a.all:
        say("no relays")
        return STOPPED
    if not idents:
        raise Refused('say which relay: --as "<identity>" or --all')
    for ident in idents:
        f = Files(root, ident)
        if f.holder():
            f.stop.write_text("stop")
            say(f"stop requested for {ident} (pid {f.holder()}); it ends after its current session")
        else:
            if job.read_json(f.state).get("state") in ("halted", "running", "idle"):
                f.update(state="stopped", result="cleared by stop")     # next stops naming it
            say(f"{ident} isn't running")
    return STOPPED


def cmd_status(root: Path) -> int:
    rows = relay_files(root)
    if not rows:
        say("no relays")
    for sp in rows[: job.STATUS_CAP]:
        st, f = job.read_json(sp), Files(root, sp.stem)
        alive = f.holder()
        if alive:
            cur = f"{st.get('state')}" + (f" · {st['job']} (session {st.get('seq')}, {job.fmt_age(time.time() - st.get('started', time.time()))})"
                                          if st.get("state") == "running" else "")
            line = f"{sp.stem} pid {alive} {cur} · last: {st.get('last') or 'none yet'}"
        else:
            line = f"{sp.stem} not running · {st.get('state')}: {st.get('result') or 'no result'}"
            if st.get("log"):
                line += f" · log {st['log']}"
        say(line)
    return STOPPED


def cmd_log(root: Path, a) -> int:
    base = root / ".work" / "relay"
    ident = ident_arg(a)
    dirs = [base / ident] if ident else [d for d in sorted(base.glob("*")) if d.is_dir()]
    if len(dirs) != 1:
        raise Refused(f"say which relay with --as: {', '.join(d.name for d in dirs) or 'none has run here'}")
    def order(p: Path):
        return (0, int(p.stem)) if p.stem.isdigit() else (1, p.stem)  # 1000 is newer than 999
    logs = sorted((p for p in dirs[0].glob("*.log") if p.name != "relay.log"), key=order) \
        or sorted(dirs[0].glob("relay.log"), key=order)
    if not logs:
        raise Refused(f"no logs yet for {dirs[0].name}")
    print(f"# {os.path.relpath(logs[-1], root)} (last {min(max(a.tail, 1), LOG_CAP)} lines)")
    for line in job.tail_lines(logs[-1], a.tail, LOG_CAP):
        print(line)
    return STOPPED


# --------------------------------------------------------------------------
# The routine loop
# --------------------------------------------------------------------------

LOOP_ID = "orchestrator#loop"
LOOP_TAIL = 6               # lines of a failed job's output kept in the note


def job_number(text: str) -> str:
    return re.search(r"#(\d+)", text).group(1)


def loop_end_batch(ctx, text: str) -> list[str] | None:
    """An empty batch only: the job line has no --probes."""
    m = re.search(r"--tickets ([\d,]+) --spec (\d+)", text)
    return ["ticket", "batch", "end", "--tickets", m[1], "--spec", m[2]] if m and "--probes" not in text else None


def loop_review(ctx, text: str) -> list[str] | None:
    """A ticket PR (not a batch, spec or setup one), when the reviewer runs on another harness."""
    roles = ctx.project.get("roles") or {}
    harness = [str(r.get("harness") or "").lower() if isinstance(r, dict) else "" for r in (roles.get("reviewer"), roles.get("orchestrator"))]
    head = ctx.pr(int(job_number(text)))["headRefName"]
    if harness[0] and harness[0] != harness[1] and ticket.pr_kind(head) is ticket.TICKET:
        return ["relay", "review", "--pr", job_number(text)]
    return None


def loop_relay(ctx, text: str) -> list[str] | None:
    m = re.search(r"--as (implementer#[\w-]+)", text)
    return ["relay", "start", "--detach", "--as", m[1]] if m else None


# The jobs the loop does itself, by the start of the line `next` prints; a builder returns the command, or None
# when the orchestrator must do this one. A wording change in nextjob.py fails a test, not the loop.
LOOP_JOBS = {
    "Merge PR #": lambda ctx, t: ["ticket", "merge", job_number(t)],
    "Promote #": lambda ctx, t: ["ticket", "check", job_number(t), "--promote"],
    "Housekeeping due": lambda ctx, t: ["ticket", "housekeep"],
    "End batch on spec #": loop_end_batch,
    "Review PR #": loop_review,
    "Start the implementer relay": loop_relay,
}


def loop_command(ctx, text: str) -> list[str] | None:
    build = next((b for prefix, b in LOOP_JOBS.items() if text.startswith(prefix)), None)
    return build(ctx, text) if build else None


def loop_run(argv: list[str], factory) -> tuple[int, str]:
    """One command in this process (`ticket` or `relay` first): its exit code and everything it printed."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            rc = (ticket.main if argv[0] == "ticket" else main)(argv[1:], runner_factory=factory)
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 2
        except Exception as e:                      # the loop's job is to report, not to crash
            rc = 1
            print(f"{type(e).__name__}: {e}")
    return rc, buf.getvalue()


def relay_activity(root: Path) -> float:
    """When any relay last wrote anything (its state or a session log): a working relay keeps this moving."""
    times = []
    for f in [*job.state_dir(root, "relay", per_worktree=False).glob("*"), *(root / ".work/relay").glob("*/*")]:
        with contextlib.suppress(OSError):              # a log pruned between the listing and the read
            times.append(f.stat().st_mtime)
    return max(times, default=0.0)


def loop_failed(ctx, what: str, out: str, note: str = "") -> int:
    """Stop on something unexpected: say it, and record it where a later retro reads it. `note` replaces the
    output in the recorded Note, for a command whose output carries a harness's log text (that stays local)."""
    body = f"Loop stopped: {what}\n" + "\n".join(job.clip(l, 300) for l in out.strip().splitlines()[-LOOP_TAIL:])
    print(body, flush=True)
    with contextlib.suppress(ticket.ContractError):
        target = ticket.housekeeping_target(ctx, ticket.load_issues(ctx)[0])
        if target:
            ctx.comment("issue", target["number"], "Note", f"Loop stopped: {what}\n{note}" if note else body)
    return HALTED


def cmd_loop(ctx, a, factory) -> int:
    sig = ctx.need_sig()
    if ticket.role_of(sig) != "orchestrator":
        raise Refused("the loop runs as the orchestrator; sign as orchestrator#<tag>")
    os.environ["AGENT_SIGNATURE"] = sig             # the in-process ticket.py commands sign as this identity
    end = time.time() + job.parse_duration(a.limit)
    every = job.parse_duration(a.every)
    files = Files(ctx.root, sig)
    files.lock()                                    # one loop per identity; `next` reads the pid file and waits
    stop = []
    old = {s: signal.signal(s, lambda *_: stop.append(1)) for s in (signal.SIGINT, signal.SIGTERM)}
    last, moved, since = None, None, time.time()
    try:
        stall = 60 * max(0.0, float(ctx.project.get("stall_minutes", 60)))   # 0: never
    except (TypeError, ValueError):
        stall = 3600.0
    try:
        say(f"loop {sig} running (pid {os.getpid()}); it prints the job it stops on")
        while True:
            if stop or files.stop.exists() or time.time() >= end:
                say("loop: time limit reached" if time.time() >= end else "loop: stopped")
                return STOPPED
            ticket.beat(ctx.root)
            forget_rules()                              # a config edited since the last pass counts
            ticket.latest_update(ctx)
            info: dict = {}
            try:
                text = gh_read(ticket.next_job, ctx, "orchestrator", info)
            except ticket.ContractError as e:
                return loop_failed(ctx, "next", f"GitHub check failed: {e}")
            if not text:
                if not info.get("flight"):
                    print(f"Nothing for the orchestrator.{ticket.idle_note(info)}", flush=True)
                    return STOPPED
                now = (tuple(info["flight"]), relay_activity(ctx.root))
                if now != moved:
                    moved, since = now, time.time()
                elif stall and time.time() - since >= stall:
                    return loop_failed(ctx, "nothing has moved", f"Nothing has moved for {round(stall / 60)} minutes with "
                                       f"work in flight: {'; '.join(info['flight'])}. Check `relay.py status`, then dispatch "
                                       "a fresh sub-agent with bt-diagnosing-bugs to find why.")
                until = time.time() + every
                while not stop and time.time() < until:
                    time.sleep(min(1.0, max(0.0, until - time.time())))
                continue
            argv = loop_command(ctx, text)
            if argv is None:
                print(text, flush=True)
                return HALTED if ticket.halted_relays(ctx) else STOPPED
            if text == last:
                return loop_failed(ctx, " ".join(argv), f"the same job came back after it ran: {job.clip(text, 200)}")
            last = text
            rc, out = loop_run(argv, factory)
            if rc or "REFUSED" in out:
                return loop_failed(ctx, " ".join(argv), out or f"exit {rc}",
                                   "The run's log stays local: `relay.py log --as reviewer#1`." if argv[1] == "review" else "")
            say(f"ran: {job.clip(text, 100)}")
    finally:
        files.unlock()
        for s, h in old.items():
            signal.signal(s, h)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="relay.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def ident(s):
        s.add_argument("--as", dest="sig", help='identity "implementer#1" (or AGENT_SIGNATURE)')

    s = sub.add_parser("start", help="run implementer sessions for the jobs `next` names")
    ident(s)
    s.add_argument("--harness", help="launch harness when roles.implementer is unset (else read from --as)")
    s.add_argument("--detach", action="store_true", help="run in the background; prints one line")
    s.add_argument("--once", action="store_true", help="one session, then exit")
    s.add_argument("--max-jobs", type=int, help="exit after this many sessions")
    s.add_argument("--every", type=float, default=60, help="seconds between idle checks (default 60)")
    s.add_argument("--limit", default=SESSION_LIMIT, help="safety timeout for one session (90s, 30m, 8h); default 8h")
    s = sub.add_parser("stop", help="ask a relay to exit after its current session")
    ident(s); s.add_argument("--all", action="store_true")
    s = sub.add_parser("review", help="one headless reviewer run, when roles.reviewer is on another harness than the orchestrator's")
    ident(s)
    s.add_argument("--pr", type=int, required=True, help="write the brief for this PR under .work/reviews/<n>/ and review it")
    s.add_argument("--role", choices=REVIEWER_ROLES, default="reviewer", help="whose harness and model run it (reviewer2 records --second); default reviewer")
    s.add_argument("--limit", default="1h", help="safety timeout for the run (90s, 30m, 8h); default 1h")
    s = sub.add_parser("loop", help="the orchestrator's routine steps, until one needs judgement")
    s.add_argument("--as", dest="sig", help=f"identity (default {LOOP_ID})")
    s.add_argument("--every", default="10m", help="wait between checks while work is in flight (90s, 10m); default 10m")
    s.add_argument("--limit", default="4h", help="stop after this long (30m, 4h); default 4h")
    sub.add_parser("status", help="one line per relay")
    s = sub.add_parser("log", help=f"the last lines of the newest session log (at most {LOG_CAP})")
    ident(s); s.add_argument("--tail", type=int, default=LOG_DEFAULT)
    return p


def main(argv: list[str] | None = None, runner_factory=ticket.Runner) -> int:
    a = build_parser().parse_args(argv)
    try:
        root = ticket.find_root(Path.cwd().resolve())
        if a.cmd == "status":
            return cmd_status(root)
        if a.cmd == "log":
            return cmd_log(root, a)
        ctx = ticket.Ctx(root, runner_factory(root, False), a.sig or (LOOP_ID if a.cmd == "loop" else os.environ.get("AGENT_SIGNATURE")))
        if a.cmd == "loop":
            return cmd_loop(ctx, a, runner_factory)
        if a.cmd == "stop":
            return cmd_stop(ctx, a)
        if a.cmd == "review":
            return cmd_review(ctx, a)
        return cmd_start(ctx, a)
    except (Refused, ticket.ContractError, job.JobError) as e:
        print(f"REFUSED: {job.clip(e, 300)}", file=sys.stderr)
        return REFUSED


if __name__ == "__main__":
    sys.exit(main())

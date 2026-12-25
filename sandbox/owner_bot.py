#!/usr/bin/env python3
"""Owner bot: drives one orchestrator session through the owner script, one headless `opencode run` turn at a time.
A second free model (owner-bot.md) picks each reply. The kill test (script step 3) is done here, not by the model.
Runs in the sandbox shell. Everything it records goes to sandbox/.run/ (owner-bot.jsonl is the transcript)."""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUN = HERE / ".run"
CARRY_ON = "Carry on."
RESUME = ["/bt-resume", "Run the bt-resume skill"]      # [?] slash commands may not work headless; the plain message is the fallback
NEW_SESSION = re.compile(r"new session.{0,120}/bt-resume|/bt-resume.{0,120}new session", re.I | re.S)   # bt-plan's last step
NOTHING_LEFT = re.compile(r"nothing (is )?(left|needs you|waiting)|nothing needs you", re.I)   # with both ships done: DONE
NOT_A_COMMAND = re.compile(r"unknown command|not a (valid )?command|no such command", re.I)
POLL, BETWEEN, STALL_LIMIT = 60, 120, 3     # slow on purpose: the free key is rate-limited
OWNER_TIMEOUT = 300                          # seconds the owner model gets for one short answer


def log(who, kind, text="", **more):
    e = dict(t=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), who=who, kind=kind, text=text, **more)
    with open(RUN / "owner-bot.jsonl", "a") as f:
        f.write(json.dumps(e) + "\n")
    print("[%s] %s/%s %s" % (e["t"][11:], who, kind, text[:100].replace("\n", " ")), flush=True)


def find(e, keys):
    """First string under any of `keys`, searching nested dicts (the event shapes are [?] unverified)."""
    if isinstance(e, dict):
        for k, v in e.items():
            if k in keys and isinstance(v, str):
                return v
        for v in e.values():
            r = find(v, keys)
            if r:
                return r
    return None


def read_turn(out):
    """(the turn's text, every message of it, session id, error) from `--format json` output; raw output if
    nothing parses. A question asked before a tool call stays in."""
    chunks, sid, parsed, err = [], None, False, None
    for line in out.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        parsed = True
        sid = sid or find(e, {"sessionID", "sessionId", "session_id"})
        kind = str(e.get("type", ""))
        if kind == "error":
            err = str(find(e, {"message"}) or e)[:300]
        elif kind.endswith("text"):
            chunks.append(find(e, {"text"}) or "")
        elif "tool" in kind and chunks and chunks[-1] != "\n\n":
            chunks.append("\n\n")
    if parsed:
        return "".join(chunks).strip(), sid, err
    return "\n".join(l for l in out.splitlines() if not l.startswith(">"))[-6000:].strip(), sid, err


class Bot:
    def __init__(self, a):
        self.a, self.sent, self.sessions = a, [], []
        self.checkout = Path(a.checkout)
        self.armed = self.killed = self.kill_done = False
        self.baseline = self.errors = 0
        self.deadline = time.time() + a.max_hours * 3600
        RUN.mkdir(exist_ok=True)

    def env(self):
        env = dict(os.environ, AGENT_SIGNATURE="orchestrator", BATON_GH_LOG=str(RUN / "gh-calls.log"))
        guard = self.checkout / "tools" / "agents" / "guard"
        if guard.is_dir():                                    # exists once setup has run
            env["PATH"] = "%s:%s" % (guard, env["PATH"])
        return env

    def merged(self):
        r = subprocess.run(["gh", "-R", self.a.repo, "pr", "list", "--state", "merged", "--json", "number", "--jq", "length"],
                           capture_output=True, text=True)
        return int(r.stdout.strip() or 0) if r.returncode == 0 else 0

    def turn(self, msg):
        """One orchestrator turn. Returns (text, killed). Once armed, the first newly merged PR kills the process group."""
        agent = ["--agent", "orchestrator"] if (self.checkout / ".opencode/agents/orchestrator.md").exists() else []
        argv = ["opencode", "run"] + (["--session", self.session] if self.session else []) + ["--format", "json", "--archived", "--auto"] + agent \
            + ["--model", self.a.orch_model, msg]
        log("owner", self.kind, msg)
        with open(RUN / "turn.out", "w") as out:
            p = subprocess.Popen(argv, cwd=self.checkout, env=self.env(), stdout=out, stderr=subprocess.STDOUT,
                                 start_new_session=True)
            while True:
                try:
                    p.wait(timeout=POLL)
                    break
                except subprocess.TimeoutExpired:
                    if time.time() > self.deadline or (self.armed and not self.killed and self.merged() > self.baseline):
                        os.killpg(p.pid, signal.SIGKILL)
                        p.wait()
                        self.killed = time.time() <= self.deadline
                        break
        text, sid, err = read_turn((RUN / "turn.out").read_text(errors="replace"))
        if sid and not self.session:                       # a new session: OpenCode picks the id (it must start "ses")
            self.session = sid
        if self.session and self.session not in self.sessions:
            self.sessions.append(self.session)
        self.errors = self.errors + 1 if err else 0
        if err:
            log("event", "turn-error", err)
        if self.errors >= STALL_LIMIT:                     # don't hammer a failing model or harness: stop and report
            log("event", "stalled", "%d failed turns in a row" % self.errors)
            self.export()
            sys.exit(3)
        log("orch", "turn", text, session=self.session)
        return text

    def after_kill(self):
        log("event", "kill", "orchestrator process group killed after the first ticket PR merged")
        notice = self.checkout / ".work/watch/notice.md"
        end = time.time() + self.a.notice_wait
        while not notice.exists() and time.time() < end:
            time.sleep(20)
        status = subprocess.run([sys.executable, "tools/agents/watch.py", "status"], cwd=self.checkout,
                                capture_output=True, text=True)
        log("event", "notice" if notice.exists() else "no-notice", (status.stdout + status.stderr).strip())
        self.session, self.kind = None, "resume"
        text = self.turn(RESUME[0])
        if NOT_A_COMMAND.search(text):
            text = self.turn(RESUME[1])
        return text

    def both_shipped(self):
        """Spec B was sent (the second `/bt-think`) and a "go" came after it; spec A's go came before."""
        thinks = [i for i, (k, t) in enumerate(self.sent) if k == "script" and t.startswith("/bt-think")]
        return len(thinks) >= 2 and ("script", "go") in self.sent[thinks[1]:]

    def decide(self, last, note=""):
        readme = (HERE / "README.md").read_text()
        script = "".join(m.group(0) for m in re.finditer(r"^## (Specs|Owner script).*?(?=^## |\Z)", readme, re.M | re.S))
        sent = "\n".join("- [%s] %s" % (k, t[:300]) for k, t in self.sent) or "(nothing yet)"
        prompt = "%s\n\n# SCRIPT AND SPECS\n%s\n# FACTS\n%s\n\n# SENT SO FAR\n%s\n\n# ORCHESTRATOR'S LAST MESSAGE\n%s\n%s" % (
            (HERE / "owner-bot.md").read_text(), script, self.a.facts, sent, last[-6000:], note and "\n# HARNESS NOTE\n%s\n" % note)
        with tempfile.TemporaryDirectory() as tmp:           # a bare folder: the bot sees no project
            try:
                r = subprocess.run(["opencode", "run", "--model", self.a.owner_model, "--archived", prompt],
                                   cwd=tmp, capture_output=True, text=True, timeout=OWNER_TIMEOUT)
            except subprocess.TimeoutExpired:                # a slow free model is a failed answer, not a dead run
                log("event", "bot-error", "the owner model gave no answer in %ds" % OWNER_TIMEOUT)
                return "WAIT"
        said = "\n".join(l for l in r.stdout.splitlines() if not l.startswith(">")).strip()
        if r.returncode or not said:
            log("event", "bot-error", r.stderr.strip()[-300:])
            return "WAIT"
        return said

    def merge_setup(self):
        """The owner's own step, like the kill test: an open setup PR is merged, the clone goes to main, a new session starts."""
        r = subprocess.run(["gh", "-R", self.a.repo, "pr", "list", "--state", "open", "--json", "number,headRefName", "--jq",
                            '.[] | select(.headRefName | startswith("setup/")) | .number'], capture_output=True, text=True)
        if not r.stdout.split():
            return False
        n = r.stdout.split()[0]
        m = subprocess.run(["gh", "-R", self.a.repo, "pr", "merge", n, "--merge"], capture_output=True, text=True)
        log("event", "setup-merged" if m.returncode == 0 else "setup-merge-failed", "PR #%s %s" % (n, (m.stdout + m.stderr).strip()[-200:]))
        if m.returncode:
            return False
        for g in (["git", "checkout", "-q", "main"], ["git", "pull", "-q"]):
            subprocess.run(g, cwd=self.checkout, capture_output=True)
        self.session = None
        return True

    def inflight(self):
        r = subprocess.run([sys.executable, "tools/agents/ticket.py", "inflight"], cwd=self.checkout, capture_output=True, text=True)
        return r.returncode != 1                              # 1 is "nothing in flight"; an error counts as maybe

    def resume_log(self):
        """--resume: take back what was sent and the orchestrator's last message from owner-bot.jsonl."""
        last = ""
        for line in (RUN / "owner-bot.jsonl").read_text().splitlines():
            e = json.loads(line)
            if e["who"] == "owner":
                self.sent.append((e["kind"], e["text"]))
                if re.match(r"\s*(approved|yes)\b", e["text"], re.I) and re.search(r"\bapprov", last, re.I):
                    self.armed = True
            elif e["who"] == "orch":
                last = e["text"]
            elif e["kind"] == "setup-merged":
                self.sent.append(("setup-merged", e["text"]))
            elif e["kind"] == "kill":
                self.kill_done = True
        self.armed = self.armed and not self.kill_done
        self.baseline = self.merged()
        return last

    def loop(self):
        self.session, self.kind, msg, stalls = self.a.session, "start", self.a.first, 0
        resumed = self.resume_log() if self.a.resume else None
        if self.a.resume_with:                                 # the orchestrator died mid-turn: open a session with this
            resumed, self.kind, msg = None, "resume", self.a.resume_with
        while time.time() < self.deadline:
            if resumed is not None:                            # a restarted bot answers the last message it saw
                began, last, resumed = time.time(), resumed, None
            else:
                began, last = time.time(), self.turn(msg)
                self.sent.append((self.kind, msg))
            if self.killed:
                self.armed, last = False, self.after_kill()
                self.killed, self.kill_done, stalls = False, True, 0
                self.sent.append(("resume", RESUME[0]))
            if self.merge_setup():
                self.sent.append(("setup-merged", "the owner merged the setup PR; the next message starts a new session"))
            elif NEW_SESSION.search(last) and self.kind not in ("new-session", "resume"):   # the owner does what bt-plan asks: a new session, /bt-resume
                self.session, self.kind, msg = None, "new-session", RESUME[0]
                continue
            if self.both_shipped() and NOTHING_LEFT.search(last):   # both specs shipped, nothing waits
                log("event", "done", "both specs shipped and nothing is left")
                break
            said = self.decide(last) if last.strip() else "WAIT"     # nothing said: nothing to answer
            lines = [l.strip() for l in said.splitlines() if l.strip()]
            if lines and not said.startswith("/") and (lines[-1] in ("WAIT", "DONE") or lines[-1].startswith("ANSWER:")):
                said = lines[-1]                               # the owner model reasoned before its answer: drop that
            head = said.split("\n")[0].strip()
            if head == "DONE" and not self.both_shipped():   # owner-bot.md: not before both specs shipped
                log("event", "early-done", "the owner model said DONE before both specs shipped; asked again")
                said = self.decide(last, "Not DONE: Spec B has not been sent or has not shipped yet (no \"go\" after the second /bt-think in SENT SO FAR).")
                head = said.split("\n")[0].strip()
                if head == "DONE":
                    head = said = "WAIT"
            if head == "DONE":
                log("event", "done")
                break
            if head == "WAIT":
                stalls = stalls + 1 if not self.inflight() else 0
                if stalls >= STALL_LIMIT:
                    log("event", "stalled", "nothing in flight and nothing to say, %d turns" % stalls)
                    break
                self.kind, msg = "carry-on", CARRY_ON
                time.sleep(max(0, BETWEEN - (time.time() - began)))
                continue
            stalls = 0
            if head.startswith("ANSWER:"):
                self.kind, msg = "answer", head[7:].strip() or "your call"
            else:
                self.kind, msg = "script", said
                if not self.armed and not self.kill_done and re.match(r"\s*(approved|yes)\b", said, re.I) \
                        and re.search(r"\bapprov", last, re.I):
                    self.armed, self.baseline = True, self.merged()     # kill test: arm once the owner approves a spec
        else:
            log("event", "timeout", "total time cap reached")

    def export(self):
        """Each orchestrator session and, through the sub-agent results in it, every sub-agent session below it."""
        todo, done = [("orchestrator", sid) for sid in self.sessions], set()
        while todo:
            who, sid = todo.pop(0)
            if sid in done:
                continue
            done.add(sid)                                     # `opencode session export <id>`; run from the project so it finds the session
            r = subprocess.run(["opencode", "session", "export", sid], cwd=self.checkout, capture_output=True, text=True)
            (RUN / ("%s-session-%s.json" % (who, sid))).write_text(r.stdout)
            if r.returncode:
                log("event", "export-failed", sid + ": " + r.stderr.strip()[-200:])
                continue
            try:
                msgs = json.loads(r.stdout).get("messages") or []
            except (ValueError, AttributeError):
                continue
            todo += [("subagent", m["metadata"]["childID"]) for m in msgs
                     if m.get("type") == "synthetic" and (m.get("metadata") or {}).get("childID")]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, help="owner/baton-pantry")
    ap.add_argument("--checkout", required=True)
    ap.add_argument("--first", required=True, help="the first message of the orchestrator session")
    ap.add_argument("--orch-model", required=True)
    ap.add_argument("--owner-model", required=True)
    ap.add_argument("--facts", default="", help="owner facts the bot may state (models, repo)")
    ap.add_argument("--session", default=None, help="continue this OpenCode session (an id starting \"ses\"); default: a new one")
    ap.add_argument("--resume", action="store_true", help="carry on a stopped run from owner-bot.jsonl (pass its --session)")
    ap.add_argument("--resume-with", default=None, help="with --resume and no --session: start a new session with this message (/bt-resume)")
    ap.add_argument("--max-hours", type=float, default=8)
    ap.add_argument("--notice-wait", type=int, default=2400, help="seconds to wait for the watcher's notice after the kill")
    bot = Bot(ap.parse_args())
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))    # a maintainer's stop still saves this run's sessions
    try:
        bot.loop()
    finally:
        bot.export()

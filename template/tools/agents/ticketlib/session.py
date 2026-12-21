"""What happens once at the start of a session, and facts about this machine's relays.

`ticket.py next` runs `session_start` on the first call of a session (the session marker is stale or
missing): it runs setup's quick check, starts the orchestrator's watcher, and prints the Roles line, the
latest Report's link, the project's own rules and the role's Extras lines. Nothing here reads a rules file
for the model to obey: what must happen is done, or refused, by code.

The one place to repoint when setup moves is SETUP_QUICK_CHECK (a path under the project root and its
arguments); `setup_quick_check` is the function `session_start` calls."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from .model import ContractError, KW_BATCH_END, KW_SHIPPED, identity_of, keyword_comments, role_of

SETUP_QUICK_CHECK = ["tools/agents/setup", "check", "--quick"]     # the setup package runs as a directory
WATCH_START = ["tools/agents/watch.py", "start"]
DEFAULT_STALE_MINUTES, MIN_STALE_MINUTES = 30, 10                     # the same bounds as watch.py's
TOOL_TIMEOUT = 120
RULES_CAP = 1500
REPORTS_BEFORE_OFFER = 3        # Reports one session posts before `next` offers the owner a fresh session


def run_tool(root: Path, argv: list[str], role: str | None = None) -> tuple[int, str] | None:
    """Run a project script (`argv[0]` relative to the root) as `role`; None when the script isn't there."""
    script = root / argv[0]
    if not script.exists():
        return None
    env = None
    if role:
        env = {**os.environ, "AGENT_SIGNATURE": role}
    try:
        r = subprocess.run([sys.executable, str(script), *argv[1:]], cwd=root, capture_output=True, text=True,
                           timeout=TOOL_TIMEOUT, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, f"couldn't run {argv[0]}: {e}"
    return r.returncode, (r.stdout + r.stderr).strip()


def setup_quick_check(root: Path) -> str | None:
    """Setup's quick check (hooks, guard, contract version, the Roles line); its output, or None without the setup folder."""
    got = run_tool(root, SETUP_QUICK_CHECK)
    if got is None:
        return None
    code, out = got
    return out if code == 0 or out else f"setup check exited {code} with no output"


def stale_seconds(project: dict) -> float:
    try:
        minutes = float(project.get("watch_stale_minutes", DEFAULT_STALE_MINUTES))
    except (TypeError, ValueError):
        minutes = DEFAULT_STALE_MINUTES
    return max(minutes, MIN_STALE_MINUTES) * 60


def marker(root: Path, identity: str) -> Path:
    return Path(root) / ".work" / "session" / identity.replace("#", "-")


def resumed(root: Path) -> Path:
    """When the orchestrator last ran `next --fresh` (bt-resume): the last session, and its sub-agents, are over."""
    return Path(root) / ".work" / "session" / "orchestrator.resumed"


def resumed_at(root: Path) -> str:
    """That time in GitHub's format, or "" if never."""
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(resumed(root).read_text())))
    except (OSError, ValueError):
        return ""


def started_ts(root: Path, identity: str) -> float | None:
    """When this identity's session began (its marker's content), as a timestamp, or None if unknown."""
    try:
        return float(marker(root, identity).read_text())
    except (OSError, ValueError):
        return None


def started_at(root: Path, identity: str) -> str:
    """That time in GitHub's format, or "" if unknown."""
    ts = started_ts(root, identity)
    return "" if ts is None else time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def is_new_session(root: Path, identity: str, project: dict) -> bool:
    """No marker, or one older than watch_stale_minutes: the last session is over."""
    try:
        return time.time() - marker(root, identity).stat().st_mtime > stale_seconds(project)
    except OSError:
        return True


def stamp_session(root: Path, identity: str, fresh: bool = False):
    """Refresh this identity's marker (a local file, never a GitHub call, never a reason for `next` to fail).
    A new session writes its start time into it; later calls only touch it, so the content stays the start."""
    path = marker(root, identity)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if fresh or not path.exists():
            path.write_text(f"{time.time():.3f}\n")
        else:
            os.utime(path)
    except OSError:
        pass


def project_rules(root: Path) -> str:
    """The project's own rules: the `## Project-specific rules` section of project.md, without comments."""
    f = root / "docs/agents/project.md"
    try:
        text = re.sub(r"<!--.*?-->", "", f.read_text(encoding="utf-8"), flags=re.S)
    except OSError:
        return ""
    m = re.search(r"^##\s+Project-specific rules\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    body = m.group(1).strip() if m else ""
    return body if len(body) <= RULES_CAP else body[:RULES_CAP - 1] + "…"


def extras_lines(root: Path, role: str) -> list[str]:
    """The role's session-start lines from project.md's `## Extras` (`- <Extra> [role, role]: <line>`)."""
    f = root / "docs/agents/project.md"
    try:
        text = re.sub(r"<!--.*?-->", "", f.read_text(encoding="utf-8"), flags=re.S)
    except OSError:
        return []
    m = re.search(r"^##\s+Extras\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    out = []
    for line in (m.group(1).splitlines() if m else []):
        e = re.match(r"^\s*[-*]\s+[A-Za-z0-9 ._-]+?\s*\[([^\]]*)\]\s*:\s*(.*?)\s*$", line)
        if e and role in [r.strip() for r in e.group(1).split(",")]:
            text_line = e.group(2).strip().strip('"')
            if text_line and not text_line.lower().startswith("none"):
                out.append(text_line)
    return out


def all_issue_comments(ctx) -> list[dict]:
    return ctx.mirror_or_gh(lambda m: m.issues("all", limit=300),
                            ["gh", "issue", "list", "--state", "all", "--limit", "300", "--json", "number,comments"])


def latest_report(ctx) -> str:
    """The newest orchestrator Report note on any issue, as a link (or its issue number): where the last session left off."""
    rows = all_issue_comments(ctx)
    best = None
    for row in rows:
        for c in keyword_comments(row.get("comments"), "Report", by=ctx.orch):
            if best is None or c["createdAt"] > best[1]["createdAt"]:
                best = (row["number"], c)
    if not best:
        return ""
    n, c = best
    return f"{c.get('url') or '#' + str(n)} (posted {c['createdAt']})"


def fresh_session_offer(ctx) -> str | None:
    """After a batch ended or a spec shipped (no Report since), once this session has posted
    REPORTS_BEFORE_OFFER Reports: the line telling the orchestrator to offer the owner a fresh session."""
    began = started_at(ctx.root, session_identity(ctx, "orchestrator"))
    if not began:
        return None
    try:
        comments = [c for row in all_issue_comments(ctx) for c in row.get("comments") or []]
    except ContractError:                       # an offer must never stop `next`
        return None
    reports = [c["createdAt"] for c in keyword_comments(comments, "Report", by=ctx.orch) if c["createdAt"] > began]
    breaks = [c["createdAt"] for kw in (KW_SHIPPED, KW_BATCH_END) for c in keyword_comments(comments, kw)]
    if len(reports) < REPORTS_BEFORE_OFFER or max(breaks, default="") < max(reports):
        return None
    return ("This session has posted several Reports: in your next Report's Then or Needs-you part, offer the owner a "
            "fresh session (`/bt-resume` starts one from the Report). Work continues meanwhile; nothing stops.")


def session_identity(ctx, role: str) -> str:
    """Who this session is: the signature's identity (implementer#2) when it speaks for `role`, else the role."""
    return (identity_of(ctx.sig) if role_of(ctx.sig) == role else None) or role


def session_start(ctx, role: str, fresh: bool = False) -> list[str]:
    """The briefing for the first `next` of a session (`fresh`: the caller says it is one): [] when this
    session already started."""
    ident = session_identity(ctx, role)
    if fresh and role == "orchestrator":
        try:
            resumed(ctx.root).parent.mkdir(parents=True, exist_ok=True)
            resumed(ctx.root).write_text(f"{time.time():.3f}\n")
        except OSError:
            pass
    fresh = fresh or is_new_session(ctx.root, ident, ctx.project)
    stamp_session(ctx.root, ident, fresh)
    if not fresh:
        return []
    out = ["[session start]"]
    check = setup_quick_check(ctx.root)
    out.append(check if check is not None else "Setup check not run: tools/agents/setup isn't in this project.")
    if role == "orchestrator":
        started = run_tool(ctx.root, WATCH_START, role="orchestrator")
        if started is not None:
            out.append(started[1] or f"watcher start exited {started[0]}")
    if role == "orchestrator":
        try:
            report = latest_report(ctx)
        except Exception as e:                  # a briefing must never stop `next`
            report = f"unreadable ({e})"
        out.append(f"Last report: {report or 'none yet'}")
    rules = project_rules(ctx.root)
    if rules:
        out.append(f"Project rules (docs/agents/project.md):\n{rules}")
    extras = extras_lines(ctx.root, role)
    if extras:
        out.append(f"Extras for the {role}:\n" + "\n".join(f"- {l}" for l in extras))
    out.append("[end session start]")
    return out


# relays ---------------------------------------------------------------------------------------------

def two_harness(ctx) -> bool:
    """The implementer runs on another harness than the orchestrator, so nothing starts it unless a relay does."""
    roles = ctx.project.get("roles") or {}
    imp = roles.get("implementer") if isinstance(roles, dict) else None
    orch = roles.get("orchestrator") if isinstance(roles, dict) else None
    ih = imp.get("harness") if isinstance(imp, dict) else None
    oh = orch.get("harness") if isinstance(orch, dict) else None
    return bool(ih and oh and ih != oh)


def halted_relays(ctx) -> list[tuple[str, str]]:
    """(identity, halt reason) of each relay on this machine that isn't running and whose state file says `halted`,
    or still says it is working (its process died: a crash, a kill, out of memory)."""
    live = set(live_relays(ctx))
    here = str(Path(__file__).resolve().parent.parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import job
        out = []
        for f in sorted(job.state_dir(ctx.root, "relay", per_worktree=False).glob("*.state")):
            st = job.read_json(f)
            if f.stem in live or role_of(f.stem) == "orchestrator":
                continue
            if st.get("state") == "halted":
                out.append((f.stem, str(st.get("result") or "no reason recorded")))
            elif st.get("state") in ("running", "idle"):
                out.append((f.stem, f"its process died ({st.get('last') or 'no session finished'})"))
        return out
    except Exception:                           # an unreadable state dir means "can't tell": no diagnosis job
        return []


def running_loop(ctx) -> str | None:
    """The orchestrator's routine loop (`relay.py loop`) running on this machine, by its identity."""
    return next((i for i in live_relays(ctx) if role_of(i) == "orchestrator"), None)


def loop_does(ctx, job: str) -> bool:
    """Whether `relay.py loop` does this orchestrator job itself."""
    import relay                                # tools/agents is on sys.path: ticket.py puts it there
    return relay.loop_command(ctx, job) is not None


def live_relays(ctx) -> list[str]:
    """Identities with a running relay on this machine (a pid file whose process is alive)."""
    here = str(Path(__file__).resolve().parent.parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import job
        names = []
        for pid_file in sorted(job.state_dir(ctx.root, "relay", per_worktree=False).glob("*.pid")):
            try:
                data = json.loads(pid_file.read_text())
            except (OSError, ValueError):
                continue
            pid, start = (data.get("pid"), data.get("start")) if isinstance(data, dict) else (data, None)
            if job.pid_alive(pid, start):
                names.append(pid_file.stem)
        return names
    except Exception:                           # an unreadable state dir means "can't tell": offer the relay
        return []

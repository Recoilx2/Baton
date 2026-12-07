#!/usr/bin/env python3
"""pilot.py: maintainer tooling for a repeatable Baton pilot run (not installed in projects).

  run --repo <project> --scenario <file> [--timeout 3h]   drive one owner message through the
                                                          orchestrator, then measure the run
  compare <before.json> <after.json>                      print two results side by side

The orchestrator's headless command comes from the repo under test: its roles.orchestrator
picks a harness in harness_commands, and tools/agents/setup's build_command fills {model_args} and
{prompt}. The gh guard goes first on PATH and BATON_GH_LOG points at a fresh log, which
the relay inherits; every gh call, from the agent or from ticket.py, lands in that log.
Nothing here is part of the template; nothing reaches GitHub in the unit tests.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.machinery
import importlib.util
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


# --------------------------------------------------------------------------
# reading a project
# --------------------------------------------------------------------------

def project_config(repo: Path) -> dict:
    """The repo under test owns its roles and harness_commands, not this script."""
    return json.loads((repo / "docs/agents/project.json").read_text())


def load_harness(repo: Path):
    """Import build_command from the repo under test, so the pilot fills a command exactly
    as the smoke test and the relay do (tools/agents/harness.py)."""
    path = repo / "tools/agents/harness.py"
    loader = importlib.machinery.SourceFileLoader("baton_pilot_harness", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def orchestrator_command(repo: Path, prompt: str, prompt_file: str = "") -> list[str]:
    """The orchestrator's headless argv: {model_args} and {prompt} filled by tools/agents/harness.py."""
    cfg = project_config(repo)
    role = (cfg.get("roles") or {}).get("orchestrator") or {}
    harness = role.get("harness")
    template = (cfg.get("harness_commands") or {}).get(harness)
    if not template:
        raise ValueError(f"roles.orchestrator.harness '{harness}' has no harness_commands entry")
    model_args = role.get("model_args") or []
    if isinstance(model_args, str):                    # the old string form is shell words
        model_args = shlex.split(model_args)
    return load_harness(repo).build_command(template, prompt, prompt_file, model_args)


def parse_duration(text) -> float:
    """A timeout like 90s, 30m, 3h or plain seconds."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([smh]?)", str(text).strip())
    if not m:
        raise ValueError(f"a duration looks like 90s, 30m, 3h or plain seconds, got '{text}'")
    return float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[m.group(2)]


def scenario_path(name: str) -> Path:
    """A scenario is a path, or a name under tests/pilot/scenarios/."""
    p = Path(name)
    return p if p.is_file() else HERE / "scenarios" / name


# --------------------------------------------------------------------------
# measurement (pure: no gh)
# --------------------------------------------------------------------------

def read_lines(path: Path) -> list[str]:
    try:
        return Path(path).read_text().splitlines()
    except (OSError, UnicodeError):
        return []


def aggregate_calls(path: Path) -> dict:
    """Counts from the shim's JSON lines: totals, api/caller splits and the 10 busiest cmds."""
    apis, callers, cmds = {"graphql": 0, "rest": 0}, {"agent": 0, "ticket.py": 0}, {}
    total = 0
    for line in read_lines(path):
        try:
            entry = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(entry, dict):
            continue
        total += 1
        for key, table in (("api", apis), ("caller", callers)):
            value = str(entry.get(key, ""))
            table[value] = table.get(value, 0) + 1
        cmd = str(entry.get("cmd", ""))
        cmds[cmd] = cmds.get(cmd, 0) + 1
    return {
        "total": total,
        "by_api": dict(sorted(apis.items())),
        "by_caller": dict(sorted(callers.items())),
        "top_cmds": [[c, n] for c, n in sorted(cmds.items(), key=lambda kv: (-kv[1], kv[0]))[:10]],
    }


def parse_rate_limit(text: str) -> dict:
    """core and graphql remaining/reset from `gh api rate_limit` output."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    resources = data.get("resources", data)
    out = {}
    for kind in ("core", "graphql"):
        item = resources.get(kind) if isinstance(resources, dict) else None
        if isinstance(item, dict):
            out[kind] = {"remaining": int(item.get("remaining", 0)), "reset": int(item.get("reset", 0))}
    return out


def rate_limit_used(before: dict, after: dict) -> dict:
    """Used quota from the two readings; a newer reset (or a risen remaining) means the
    window rolled over, so the difference is not a spend and is reported as such."""
    out = {}
    for kind in ("core", "graphql"):
        b, a = before.get(kind, {}), after.get(kind, {})
        b_rem, a_rem = int(b.get("remaining", 0)), int(a.get("remaining", 0))
        reset = int(a.get("reset", 0)) > int(b.get("reset", 0)) or a_rem > b_rem
        out[kind] = {"used": None if reset else b_rem - a_rem, "reset_in_between": reset}
    return out


def audit_violation_count(text: str) -> int:
    """The count in ticket.py audit's summary line."""
    m = re.search(r"Audit of .*?: (\d+) violation", text)
    return int(m.group(1)) if m else 0


def last_line(text: str) -> str:
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    return lines[-1] if lines else ""


def build_result(calls: dict, rate: dict, wall_time: float, violations: int, verify: dict,
                 new_issues: list, new_prs: list, main_moved: bool, exit_code: int,
                 scenario: str = "") -> dict:
    """One JSON-serialisable record of the run; every field is measured above."""
    return {
        "scenario": scenario,
        "gh_calls": calls,
        "rate_limit_used": rate,
        "wall_time": wall_time,
        "audit_violations": violations,
        "verify": verify,
        "new_issues": new_issues,
        "new_prs": new_prs,
        "main_moved": main_moved,
        "exit_code": exit_code,
    }


def compare(first: str, second: str) -> list[tuple]:
    """Print before and after counts side by side (and return the rows for tests)."""
    a, b = json.loads(Path(first).read_text()), json.loads(Path(second).read_text())
    ca, cb = a["gh_calls"], b["gh_calls"]
    rows = [("gh calls", ca["total"], cb["total"])]
    for api in ("graphql", "rest"):
        rows.append((f"  {api}", ca["by_api"].get(api, 0), cb["by_api"].get(api, 0)))
    for caller in ("agent", "ticket.py"):
        rows.append((f"  {caller}", ca["by_caller"].get(caller, 0), cb["by_caller"].get(caller, 0)))
    for kind in ("graphql", "core"):
        ra = a["rate_limit_used"].get(kind, {})
        rb = b["rate_limit_used"].get(kind, {})
        rows.append((f"{kind} used", ra.get("used"), rb.get("used")))
    rows += [("wall time (s)", round(a["wall_time"], 1), round(b["wall_time"], 1)),
             ("audit violations", a["audit_violations"], b["audit_violations"]),
             ("new issues", len(a["new_issues"]), len(b["new_issues"])),
             ("new PRs", len(a["new_prs"]), len(b["new_prs"]))]
    print(f"{'metric':22} {'before':>10} {'after':>10} {'delta':>10}")
    for name, x, y in rows:
        delta = y - x if isinstance(x, (int, float)) and isinstance(y, (int, float)) else ""
        print(f"{name:22} {str(x):>10} {str(y):>10} {str(delta):>10}")
    return rows


def summary(result: dict) -> list[str]:
    """Ten lines: the whole run at a glance, starting with the numbers that matter."""
    calls, rate, verify = result["gh_calls"], result["rate_limit_used"], result["verify"]
    by_api = calls["by_api"]
    by_caller = calls["by_caller"]
    busiest = ", ".join(f"{c} ({n})" for c, n in calls["top_cmds"][:3]) or "none"
    resets = [k for k, v in rate.items() if v.get("reset_in_between")]
    rate_text = ", ".join(f"{k} used {v['used']}" for k, v in rate.items())
    moved = "yes" if result["main_moved"] else "no"
    return [
        f"Pilot: {result['scenario'] or '(no scenario recorded)'}",
        f"Session exit code: {result['exit_code']}",
        f"Wall time: {result['wall_time']:.1f}s",
        f"gh calls: {calls['total']} total, graphql {by_api.get('graphql', 0)}, rest {by_api.get('rest', 0)}",
        f"by caller: agent {by_caller.get('agent', 0)}, ticket.py {by_caller.get('ticket.py', 0)}",
        f"busiest commands: {busiest}",
        f"rate limit: {rate_text}" + (f" (reset in between: {', '.join(resets)})" if resets else ""),
        f"Audit violations: {result['audit_violations']}",
        f"Verify: exit {verify.get('exit')} — {verify.get('last_line') or 'no output'}",
        f"main moved: {moved}; new issues {len(result['new_issues'])}, new PRs {len(result['new_prs'])}",
    ]


# --------------------------------------------------------------------------
# process helpers
# --------------------------------------------------------------------------

def gh_text(repo: Path, args: list[str]) -> str:
    """One gh call's stdout, or '' if it failed; no gh in any unit test."""
    r = subprocess.run(args, cwd=repo, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def gh_json(repo: Path, args: list[str]) -> list:
    try:
        return json.loads(gh_text(repo, args))
    except ValueError:
        return []


def git_text(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def run_capture(argv: list[str], repo: Path, env: dict | None = None) -> tuple[int, str]:
    r = subprocess.run(argv, cwd=repo, env=env, capture_output=True, text=True)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def kill_group(pid: int, proc=None):
    """End a session's whole process group: SIGTERM, then SIGKILL if it lingers."""
    try:
        os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    if proc is not None:
        try:
            proc.wait(timeout=2)
            return
        except subprocess.TimeoutExpired:
            pass
    else:
        time.sleep(2)
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    if proc is not None:
        proc.wait()                                    # reap the leader we just killed


def run_session(argv: list[str], repo: Path, env: dict, log: Path, timeout: float) -> tuple[int, float]:
    """Run the harness in its own process group; a timeout kills that group and exits 124."""
    started = time.time()
    with open(log, "wb") as out:
        proc = subprocess.Popen(argv, cwd=repo, env=env, stdin=subprocess.DEVNULL,
                                stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        deadline = started + timeout
        while True:
            try:
                rc = proc.wait(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if time.time() >= deadline:
                    kill_group(proc.pid, proc)
                    rc = 124
                    out.write(f"\npilot: session killed at its limit ({timeout:.0f}s)\n".encode())
                    break
    return rc, time.time() - started


def listed_numbers(repo: Path, kind: str, limit: int = 1) -> list[int]:
    """Issue or PR numbers from `gh list`; --limit 1 gives the newest (highest) one."""
    items = gh_json(repo, ["gh", kind, "list", "--state", "all", "--limit", str(limit), "--json", "number"])
    return [i["number"] for i in items if isinstance(i, dict) and isinstance(i.get("number"), int)]


# --------------------------------------------------------------------------
# the run
# --------------------------------------------------------------------------

def run(a) -> int:
    repo, scenario = Path(a.repo).resolve(), scenario_path(a.scenario)
    prompt = scenario.read_text()
    branch = project_config(repo).get("main_branch", "main")
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = repo / ".work" / "pilot" / stamp
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scenario.md").write_text(prompt)
    log = folder / "gh.log"

    before_rate = gh_text(repo, ["gh", "api", "rate_limit"])
    head_before = git_text(repo, "rev-parse", branch)
    high_issue = max(listed_numbers(repo, "issue"), default=0)
    high_pr = max(listed_numbers(repo, "pr"), default=0)

    prompt_file = folder / "prompt.md"
    prompt_file.write_text(prompt + "\n")
    argv = orchestrator_command(repo, prompt, str(prompt_file))
    env = dict(os.environ)
    guard = str(repo / "tools/agents/guard")
    env["PATH"] = os.pathsep.join([guard] + [d for d in env.get("PATH", "").split(os.pathsep) if d])
    env["AGENT_SIGNATURE"] = "orchestrator"
    env["PWD"] = str(repo)          # OpenCode's shell tool starts in $PWD, not the process's working dir
    env["BATON_GH_LOG"] = str(log)
    (folder / "command.txt").write_text(" ".join(shlex.quote(w) for w in argv) + "\n")
    rc, wall = run_session(argv, repo, env, folder / "session.log", parse_duration(a.timeout))

    # An orchestrator may have left an implementer relay running; ask it to stop and check.
    stop_out = run_capture([sys.executable, "tools/agents/relay.py", "stop", "--as", "implementer#1"], repo)[1]
    status_out = run_capture([sys.executable, "tools/agents/relay.py", "status"], repo)[1]
    (folder / "relay-stop.log").write_text(stop_out + status_out)

    after_rate = gh_text(repo, ["gh", "api", "rate_limit"])
    _, audit_out = run_capture([sys.executable, "tools/agents/ticket.py", "audit"], repo)
    (folder / "audit.log").write_text(audit_out)

    # Prove the merged state on main: fetch it, then run the project's own verify command.
    git_text(repo, "checkout", "-q", branch)
    pull_out = run_capture(["git", "pull", "--ff-only"], repo)[1]
    verify = str(project_config(repo).get("verify_command") or "")
    if verify.strip():
        v_rc, v_out = run_capture(["sh", "-c", verify], repo)
    else:
        v_rc, v_out = 2, "no verify_command set in docs/agents/project.json"
    (folder / "verify.log").write_text(f"git pull: {pull_out}\n\nverify (exit {v_rc}):\n{v_out}")

    head_after = git_text(repo, "rev-parse", branch)
    new_issues = [n for n in listed_numbers(repo, "issue", 100) if n > high_issue]
    new_prs = [n for n in listed_numbers(repo, "pr", 100) if n > high_pr]

    result = build_result(aggregate_calls(log), rate_limit_used(parse_rate_limit(before_rate),
                                                                parse_rate_limit(after_rate)),
                          wall, audit_violation_count(audit_out), {"exit": v_rc, "last_line": last_line(v_out)},
                          new_issues, new_prs, bool(head_before) and head_after != head_before, rc,
                          scenario.name)
    (folder / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print("\n".join(summary(result)))
    return rc


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="drive one scenario through the orchestrator and measure it")
    r.add_argument("--repo", required=True, help="path to a Baton test repo")
    r.add_argument("--scenario", required=True, help="scenarios/<name>.md")
    r.add_argument("--timeout", default="3h", help="session timeout (default 3h)")
    c = sub.add_parser("compare", help="print before and after counts side by side")
    c.add_argument("results", nargs=2, metavar=("BEFORE", "AFTER"))
    a = p.parse_args(argv)
    if a.cmd == "compare":
        compare(*a.results)
        return 0
    return run(a)


if __name__ == "__main__":
    sys.exit(main())

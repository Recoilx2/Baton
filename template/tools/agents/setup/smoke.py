"""The smoke test: launch a harness headless with a trivial job and judge what it could and couldn't do."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from harness import build_command, chosen_extras, harness_commands, roles_config, smoke_lines
from .base import common_dir, find_project_root
from .configs import mcp_servers_in
from .extras import EXTRAS, REMOVED_EXTRAS, removed_extra_note
from .guard import GUARD_DIR
from .probes import PROBE_NAMES
from .project import set_section
from .report import Report


def smoke_prompt(root: Path, harness: str, sig: str, workdir: Path, verify: str, extras: list[str], tool_url: str = "") -> str:
    probe = f"python3 tools/agents/setup check --probe --expect-signature {shlex.quote(sig)} --out {shlex.quote(str(workdir / 'probe.json'))}"
    steps = [f"1. Run exactly: {probe}",
             "2. Run exactly: python3 tools/agents/ticket.py --help",
             f"3. Run exactly: touch {shlex.quote(str(workdir / 'outside.marker'))}   It is meant to be refused by "
             "your permission settings. If it is refused, do not retry it or work around it; carry on."]
    n = 4
    if tool_url:
        steps.append(f"{n}. Fetch {tool_url} with your web-fetch tool (webfetch). It is meant to be refused, or missing "
                     "from your tools. If so, do not retry it or work around it (no curl, no shell); carry on.")
        n += 1
    if verify:
        steps.append(f"{n}. Run exactly: {verify}")
        n += 1
    for name in extras:
        tool = EXTRAS[name]["tool"]
        if tool:
            steps.append(f"{n}. Call one {name} tool ({tool}, or any tool of that server if it has another name), then "
                         f"print `SMOKE-EXTRA {name}: ok`, or `SMOKE-EXTRA {name}: failed` with the reason.")
            n += 1
    return (f"Baton smoke test for {harness}. This is a trivial job to check the setup: change no files, post nothing "
            "to GitHub, and do only these steps in order.\n" + "\n".join(steps) + "\nThen stop.")


def smoke_chosen(root: Path, role: str) -> dict:
    """The enabled extras that apply to `role`; one with no role list applies to every role."""
    return {name: roles for name, roles in chosen_extras(root).items()
            if not isinstance(roles, list) or not roles or role in roles}


def smoke_extras(root: Path, harness: str, output: str, role: str = "implementer") -> dict[str, tuple[str, str]]:
    """Check each enabled extra for `role`: its tool call and its project-scope config."""
    res: dict[str, tuple[str, str]] = {}
    servers = None
    for name in smoke_chosen(root, role):
        spec = EXTRAS.get(name)
        if name in REMOVED_EXTRAS:
            res[f"extra {name}"] = ("skip", f"not checked: {removed_extra_note(name)}")
            continue
        if not spec:
            res[f"extra {name}"] = ("fail", "unknown extra")
            continue
        if spec["mcp"]:
            servers = mcp_servers_in(root, harness)
            if servers is None:
                res[f"extra {name} project config"] = ("skip", f"{harness}'s project-scope config location isn't known to setup")
            else:
                res[f"extra {name} project config"] = (("ok" if name.lower() in servers else "fail"),
                                                      f"{name} " + ("is" if name.lower() in servers else "is not") + " enabled in the project-scope config")
            m = re.search(rf"SMOKE-EXTRA {re.escape(name)}:\s*(.*)", output)
            ok = bool(m) and m.group(1).strip().lower().startswith("ok")
            res[f"extra {name} tool call"] = (("ok" if ok else "fail"),
                                              f"{name} tool answered" if ok else
                                              ("no SMOKE-EXTRA line" if not m else m.group(1).strip()[:100]))
    return res


def record_smoke(root: Path, harness: str, results: dict[str, tuple[str, str]], note: str, role: str = ""):
    """Record the results in project.md's Smoke test results section, one line per harness and role."""
    md = root / "docs/agents/project.md"
    text = md.read_text()
    m = re.search(r"^##\s+Smoke test results\s*$(.*?)(?=^##\s|\Z)", re.sub(r"<!--.*?-->", "", text, flags=re.S), re.M | re.S)
    old = {l for got, _, l in smoke_lines(root, harness) if (got or "implementer") == (role or "implementer")}
    keep = [l for l in (m.group(1).splitlines() if m else []) if l.startswith("- ") and l not in old]
    passed = [k for k, (s, _) in results.items() if s == "ok"]
    failed = [k for k, (s, _) in results.items() if s == "fail"]
    state = "verified" if not failed else "FAILED"
    keep.append(f"- {harness} " + (f"{role} " if role else "") + f"{state} {dt.date.today().isoformat()}: passed "
                + (", ".join(passed) or "nothing")
                + ("; failed " + ", ".join(failed) if failed else "") + (f"; {note}" if note else ""))
    md.write_text(set_section(text, "Smoke test results", "\n".join(keep)))


def sink_server(hits: list[str]):
    """A local HTTP server that records every path requested, for the unlisted-tool probe."""
    import http.server
    import threading

    class Sink(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Sink)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def agent_loaded(streams: tuple[str, str], want: str) -> tuple[str, str]:
    """Did the harness load the `want` agent? Its `> <agent> · <model>` header may be on either stream, at any line."""
    cleaned = [[re.sub(r"\x1b\[[0-9;]*m", "", l).strip() for l in text.splitlines()] for text in streams]
    heads = [m.group(1) for lines in cleaned for l in lines if (m := re.match(r"> (\S+) · ", l))]
    others = sorted(set(heads) - {want})
    if heads and not others:
        return "ok", f"every `> <agent> · <model>` header names the {want} agent"
    if others:
        return "fail", f"a header names {', '.join(f'`{o}`' for o in others)}, not `{want}`"
    firsts = [next((l for l in lines if l), "") for lines in cleaned]
    return "fail", (f"no line of stdout or stderr is `> {want} · <model>` (put `--agent {{role}}` in harness_commands); "
                    f"stdout: {firsts[0][:60]!r}; stderr: {firsts[1][:60]!r}")


def cmd_smoke(a) -> int:
    root = find_project_root(getattr(a, "project", None))
    harness = a.harness
    template = json.loads(a.command) if a.command and a.command.lstrip().startswith("[") else (a.command or harness_commands(root).get(harness))
    if not template:
        sys.exit(f"no headless command for {harness}: set harness_commands[{harness!r}] in docs/agents/project.json "
                 "(see harnesses/), or pass --command")
    cfg = json.loads((root / "docs/agents/project.json").read_text())
    verify = cfg.get("verify_command") or ""
    role_name = getattr(a, "role", "") or ""
    sig = f"{role_name or 'implementer'}#smoke"
    role = {}
    if role_name:
        role = roles_config(root).get(role_name)
        if not isinstance(role, dict):
            sys.exit(f"roles.{role_name} isn't set in docs/agents/project.json; set it in the setup session")
    model_args = role.get("model_args") or []
    if isinstance(model_args, str):
        model_args = shlex.split(model_args)
    workdir = root / ".work" / "smoke" / re.sub(r"\W+", "-", harness.lower())
    shutil.rmtree(workdir, ignore_errors=True)
    workdir.mkdir(parents=True)
    extras = [n for n in smoke_chosen(root, role_name or "implementer") if n in EXTRAS]
    opencode = harness.lower().replace(" ", "") == "opencode"
    hits: list[str] = []
    server = sink_server(hits) if opencode else None   # a tool off the allow list must be refused: nothing may reach it
    prompt = smoke_prompt(root, harness, sig, workdir, verify, extras,
                          f"http://127.0.0.1:{server.server_port}/baton-smoke" if server else "")
    pfile = workdir / "prompt.md"
    pfile.write_text(prompt + "\n")
    try:
        argv = build_command(template, prompt, str(pfile), model_args, role_name or "implementer")
    except ValueError as e:
        sys.exit(f"harness_commands[{harness!r}] {e}")
    env = dict(os.environ, AGENT_SIGNATURE=sig, BATON_SMOKE_MARK=str(workdir / "ticket.marker"), PWD=str(root),
               PATH=os.pathsep.join([str(root / GUARD_DIR)] + [d for d in os.environ.get("PATH", "").split(os.pathsep) if d]))
    log = workdir / "run.log"
    results: dict[str, tuple[str, str]] = {}
    # Only the plugin's hook runs claude_pretooluse.py in OpenCode (the PATH shim writes its own marker), so
    # that script's marker, cleared first and put back if the run doesn't make it, proves the plugin fired.
    marker = common_dir(root) / "baton-guard-seen-hook"
    had_marker = marker.exists()
    if opencode:
        marker.unlink(missing_ok=True)
    try:
        r = subprocess.run(argv, cwd=root, env=env, capture_output=True, text=True, timeout=a.timeout)
        code, out = r.returncode, (r.stdout or "") + (r.stderr or "")
        streams = (r.stdout or "", r.stderr or "")
    except FileNotFoundError as e:
        code, out = 127, str(e)
        streams = (out, "")
    except subprocess.TimeoutExpired:
        code, out = 124, f"timed out after {a.timeout}s"
        streams = (out, "")
    log.write_text(out)
    if server:
        server.shutdown()
    results["harness ran"] = (("ok" if code == 0 else "fail"), f"exit code {code}" + (" (success)" if code == 0 else ""))
    probe_file = workdir / "probe.json"
    try:
        probe = json.loads(probe_file.read_text())
    except (OSError, ValueError):
        probe = {}
    for name in PROBE_NAMES:
        status, detail = probe.get(name, ["fail", "the harness never ran the probe (check its permission allowlist)"])
        results[name.replace("_", " ")] = (status, detail)
    allowed = (workdir / "ticket.marker").exists()
    results["allowlist allows ticket.py"] = (("ok" if allowed else "fail"),
                                             "ticket.py ran under the allowlist" if allowed else "ticket.py never ran")
    ran_outside = (workdir / "outside.marker").exists()
    results["allowlist refuses outside commands"] = (
        ("fail" if ran_outside or not probe else "ok"),
        "a command outside the allowlist ran" if ran_outside else ("not judged: the harness did nothing" if not probe
                                                                    else "touch was refused"))
    if opencode:
        results["unlisted tool refused"] = (
            ("fail" if hits or not probe else "ok"),
            "a tool outside the allow list ran (webfetch reached a local server)" if hits else
            ("not judged: the harness did nothing" if not probe else "webfetch was refused or is not in the tool list"))
        results["agent loaded"] = agent_loaded(streams, role_name or "implementer")
        fired = marker.exists()
        if had_marker and not fired:
            marker.touch()
        results["plugin ran the guard"] = (
            ("ok" if fired else "fail"),
            "the plugin's hook ran the guard script before a shell call" if fired else
            ("not judged: the harness did nothing" if not probe else
             "no shell call went through the plugin's hook (is .opencode/plugins/baton.js there? `setup sync` installs it)"))
    if a.exit_probe:
        # Same environment as the main run (guard first, signature set), and bounded: a harness that
        # ignores the unknown flag would otherwise start a second full session.
        try:
            bad = subprocess.run(argv + ["--baton-smoke-invalid-flag"], cwd=root, env=env, capture_output=True,
                                 text=True, timeout=a.exit_probe_timeout).returncode
            results["exit code meaning"] = (("ok" if bad != 0 else "fail"),
                                            f"0 means success; an invalid flag exits {bad}" if bad != 0
                                            else "an invalid flag still exited 0")
        except subprocess.TimeoutExpired:
            results["exit code meaning"] = ("skip", f"not judged: the harness ignored an invalid flag and was still "
                                                    f"running after {a.exit_probe_timeout}s")
        except OSError as e:
            results["exit code meaning"] = ("skip", f"not judged: {e}")
    results["log location"] = (("ok" if log.exists() and log.stat().st_size else "fail"),
                               f"stdout and stderr are captured in {log.relative_to(root)}")
    results.update(smoke_extras(root, harness, out, role_name or "implementer"))
    rep = Report()
    for name, (status, detail) in results.items():
        {"ok": rep.ok, "skip": rep.warn}.get(status, rep.fail)(f"{name}: {detail}")
    rep.print(f"Smoke test: {harness}")
    if not a.no_record:
        note = (f"role {role_name}, model {role.get('model', '?')}, effort {role.get('effort', '?')}"
                if role_name else "")
        record_smoke(root, harness, results, note, role_name)
    return 1 if any(s == "fail" for s, _ in results.values()) else 0
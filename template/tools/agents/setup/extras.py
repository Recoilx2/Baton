"""Optional extras (MCP servers): the table, `extras enable|disable`, and their check."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from harness import chosen_extras, parse_extras
from .base import find_project_root
from .configs import opencode_used
from .project import set_section
from .report import Report

CONTEXT7_ENV = "CONTEXT7_API_KEY"   # the convention; unverified for Claude Code and OpenCode (see harnesses/)


def context7_key_state() -> str:
    """"set" (this session sees the variable), "login" (a login shell sets it but this session doesn't: restart
    the session) or "unset". Only whether it is non-empty is tested; the value is never read or printed."""
    if os.environ.get(CONTEXT7_ENV):
        return "set"
    bash = shutil.which("bash")
    if bash:
        try:
            r = subprocess.run([bash, "-lc", f'test -n "${{{CONTEXT7_ENV}:-}}"'], stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=20)
            if r.returncode == 0:
                return "login"
        except (OSError, subprocess.SubprocessError):
            pass
    return "unset"


# Optional extras. `roles` are the defaults; `lines` pair roles with the owner-approved session-start line
# (each triggered by a situation, never "always"). `tool` is the one tool the smoke test has the harness call.
# The method never depends on an extra, and no skill may require one. Machine-level tools (a token filter, a
# code-navigation server) are not extras: see REMOVED_EXTRAS. The design's table has no line for
# Playwright; its line below is the agreed rule (browser to explore, tests for proof) phrased as a trigger.
EXTRAS = {
    "Context7": {"roles": ["orchestrator", "implementer"], "mcp": True, "tool": "resolve-library-id",
                 "lines": [(["orchestrator"],
                            "When a spec or research note names a library or API, check the current version's docs "
                            "with Context7 before writing it down (bt-to-spec, bt-research)."),
                           (["implementer"],
                            "Before calling a library API not already used the same way in this codebase, or when an "
                            "error suggests the API changed or doesn't exist, look it up in Context7.")]},
    "DeepWiki": {"roles": ["orchestrator"], "mcp": True, "tool": "read_wiki_structure",
                 "lines": [(["orchestrator"],
                            "When researching or comparing an external library or project, ask DeepWiki before "
                            "reading its source.")]},
    "Playwright": {"roles": ["implementer", "reviewer"], "mcp": True, "tool": "browser_navigate",
                   "lines": [(["implementer", "reviewer"],
                              "When checking a web or UI change, use the browser to explore and debug; proof is a "
                              "Playwright test in the verify command, and a manual click-through is never evidence.")]},
}

# Extras Baton no longer offers, with the version that removed them. A project.json that still lists one gets a
# warning from `check` and `smoke`; `extras disable <name>` still drops it, `extras enable <name>` refuses.
REMOVED_EXTRAS = {"RTK": "7.14", "Serena": "7.14"}


def removed_extra_note(name: str) -> str:
    return f"{name} was removed in {REMOVED_EXTRAS[name]} (not Baton's to manage); run `python3 tools/agents/setup extras disable {name}`"


def extras_section(chosen: dict) -> str:
    lines = []
    for name, roles in chosen.items():
        spec = EXTRAS.get(name)
        if not spec:
            continue
        for line_roles, text in spec["lines"]:
            got = [r for r in line_roles if r in roles]
            if got:
                lines.append(f"- {name} [{', '.join(got)}]: " + (text or "none (applies automatically once installed)"))
    return "\n".join(lines)


def write_context7_opencode(root: Path) -> list[str]:
    """Put the Context7 server and its `context7_*` allow rule into the project's opencode.json, each only if
    absent. The key is an env reference, added only once the key exists; its value is never read."""
    f = root / "opencode.json"
    if (root / "opencode.jsonc").exists() and not f.exists():
        return ["opencode.jsonc exists: add the Context7 server and the context7_* allow rule by hand (harnesses/opencode.md)"]
    try:
        cfg = json.loads(f.read_text()) if f.is_file() else {}
    except ValueError:
        return ["opencode.json isn't valid JSON: add the Context7 server and the context7_* allow rule by hand"]
    done, changed = [], False
    mcp = cfg.setdefault("mcp", {})
    servers = mcp.setdefault("servers", {}) if "servers" in mcp or not mcp else mcp
    if not any(str(k).lower() == "context7" for k in servers):
        entry = {"type": "remote", "url": "https://mcp.context7.com/mcp"}
        if context7_key_state() != "unset":
            entry["headers"] = {"Authorization": "Bearer {env:" + CONTEXT7_ENV + "}"}
        servers["context7"] = entry
        done.append("context7 server")
        changed = True
    perms = cfg.get("permissions")
    rule = {"action": "context7_*", "resource": "*", "effect": "allow"}
    if not isinstance(perms, list):
        done.append("no permissions list yet: add the deny-all list first, then the context7_* allow rule "
                    "(harnesses/opencode.md, Permission allowlist)")
    elif rule not in perms:
        perms.append(rule)
        done.append("context7_* allow rule")
        changed = True
    if changed:
        f.write_text(json.dumps(cfg, indent=2) + "\n")
    return done


def cmd_extras(a) -> int:
    root = find_project_root()
    pj = root / "docs/agents/project.json"
    cfg = json.loads(pj.read_text())
    chosen = dict(cfg.get("extras") or {})
    if a.action == "list":
        for name, spec in EXTRAS.items():
            print(f"{name}: default roles {', '.join(spec['roles'])}; "
                  + (f"enabled for {', '.join(chosen[name])}" if name in chosen else "not enabled"))
        for name in REMOVED_EXTRAS:
            if name in chosen:
                print(f"{name}: {removed_extra_note(name)}")
        return 0
    if a.name in REMOVED_EXTRAS and a.action == "enable":
        sys.exit(f"{a.name} was removed in {REMOVED_EXTRAS[a.name]}: it is a machine-level tool, not a Baton extra; "
                 f"choose from {', '.join(EXTRAS)}")
    if a.name not in EXTRAS and a.name not in REMOVED_EXTRAS:
        sys.exit(f"unknown extra {a.name}; choose from {', '.join(EXTRAS)}")
    if a.action == "enable":
        chosen[a.name] = [r.strip() for r in a.roles.split(",")] if a.roles else EXTRAS[a.name]["roles"]
    else:
        chosen.pop(a.name, None)
    cfg["extras"] = chosen
    pj.write_text(json.dumps(cfg, indent=2) + "\n")
    md = root / "docs/agents/project.md"
    md.write_text(set_section(md.read_text(), "Extras", extras_section(chosen)))
    wrote = write_context7_opencode(root) if a.action == "enable" and a.name == "Context7" and opencode_used(root) else []
    print(f"{a.action}d {a.name}" + (f" for {', '.join(chosen[a.name])}" if a.name in chosen else "")
          + (f". opencode.json: {'; '.join(wrote)}" if wrote else "")
          + ". Project-scope config only: " + ("" if wrote else "add the server to the project's .mcp.json (Claude Code) or "
            "opencode.json (OpenCode), as harnesses/<harness>.md says; ") + "never install globally without the owner's OK.")
    return 0


def check_extras(root: Path, rep: Report):
    """Chosen extras are listed in project.md Extras; Context7's key variable is set (never its value)."""
    chosen = chosen_extras(root)
    md = root / "docs/agents/project.md"
    listed = {e["name"] for e in parse_extras(md.read_text() if md.exists() else "")}
    for name in chosen:
        if name in REMOVED_EXTRAS:
            rep.warn(f"project.json extras names {name}, which is no longer supported: {removed_extra_note(name)}")
        elif name not in EXTRAS:
            rep.warn(f"project.json extras names {name}, which this contract doesn't know")
        elif name not in listed:
            rep.warn(f"extra {name} is enabled in project.json but missing from project.md Extras "
                     f"(run `python3 tools/agents/setup extras enable {name}`)")
        else:
            rep.ok(f"extra {name} listed in project.md Extras")
    if "Context7" in chosen:
        key = context7_key_state()
        if key == "set":
            rep.ok(f"Context7 key: {CONTEXT7_ENV} is set (value not read out)")
        elif key == "login":
            rep.warn(f"Context7 key: {CONTEXT7_ENV} is set in a login shell but not in this session (value not read "
                     "out): restart the session so the harness sees it")
        else:
            rep.warn(f"Context7 key: {CONTEXT7_ENV} is not set. The key is optional but recommended; put it in a "
                     "user-level environment outside the repo (the variable name is unverified: see harnesses/)")
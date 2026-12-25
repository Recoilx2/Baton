"""What each harness's permission config lets a headless role run, in one generic shape.

`setup allowlist --harness <name>` prints that harness's rules as JSON, or `null` when it declares none:
an ordered list of {"pattern": <glob>, "effect": "allow"|"deny"|"ask"}, the last match winning, no match
refused. `harness.refused_commands` runs it, so the shared code knows no harness. To teach it one more
harness, register one function with `@adapter("<name, lower-case, no spaces>")`; a project can also declare a
harness's rules itself, as `allowed_commands: {"<name>": [rules]}` in project.json.

An adapter also declares the permission files it reads (`files=`, paths from the project root, globs allowed).
`setup permission-files` prints those of every adapter plus the project's own `permission_files` list in
project.json (for a harness with no adapter), as a JSON list: a ticket that changes one is the orchestrator's.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from harness import ROLE_NAMES, allowed, command_parts, command_template, glob_match, harness_commands, project_section, roles_config
from .base import find_project_root
from .report import Report

ADAPTERS = {}
FILES = {}


def adapter(name: str, files: tuple[str, ...] = ()):
    """Register `fn(root, harness) -> list[rule] | None` as the reader of harness `name`'s permission config,
    which lives in `files`."""
    def register(fn):
        ADAPTERS[name] = fn
        FILES[name] = files
        return fn
    return register


def opencode_effect(rules: list[dict], command: str, default: str = "ask", action: str = "shell") -> str:
    """OpenCode's effect for a command: the last matching rule wins, `*` matches `/` too, no match asks."""
    effect = default
    for p in rules:
        if glob_match(str(p.get("action", "")), action) and glob_match(str(p.get("resource", "")), command):
            effect = str(p.get("effect", "ask"))
    return effect


def opencode_allowlist(root: Path) -> list[dict] | None:
    """The project's OpenCode permission rules when its shell is allowlisted (a broad deny), else None."""
    try:
        perms = json.loads((root / "opencode.json").read_text()).get("permissions", [])
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(perms, list):
        return None
    rules = [p for p in perms if isinstance(p, dict)]
    denied = any(glob_match(str(p.get("action", "")), "shell") and p.get("effect") == "deny" for p in rules)
    return rules if denied else None


@adapter("opencode", files=("opencode.json",))
def opencode_rules(root: Path, harness: str) -> list[dict] | None:
    rules = opencode_allowlist(root)
    return None if rules is None else [{"pattern": str(p.get("resource", "")), "effect": str(p.get("effect", "ask"))}
                                       for p in rules if glob_match(str(p.get("action", "")), "shell")]


def claude_allowlist(root: Path, harness: str) -> list[str] | None:
    """The shell patterns a Claude Code role may run: `Bash(<pattern>)` entries of `--allowedTools` in the
    harness command and of `permissions.allow` in .claude/settings*.json. A bare `Bash` allows every command.
    None when neither lists any tool, so the role isn't allowlisted."""
    try:
        words = command_template({"harness_commands": harness_commands(root)}, harness)
    except ValueError:
        words = []
    entries = [e for i, w in enumerate(words) if w.lower() in ("--allowedtools", "--allowed-tools")
               for v in words[i + 1:i + 2] for e in re.findall(r"[\w*]+(?:\([^)]*\))?", v)]
    for name in ("settings.json", "settings.local.json"):
        try:
            allow = json.loads((root / ".claude" / name).read_text()).get("permissions", {}).get("allow", [])
        except (OSError, ValueError, AttributeError):
            continue
        entries += [e for e in allow if isinstance(e, str)] if isinstance(allow, list) else []
    if not entries:
        return None
    shell = [re.fullmatch(r"Bash(?:\((.*)\))?", e, re.S) for e in entries]
    return [(m.group(1) or "*").replace(":*", " *") for m in shell if m]


@adapter("claudecode", files=(".claude/settings.json", ".claude/settings.local.json"))
def claude_rules(root: Path, harness: str) -> list[dict] | None:
    patterns = claude_allowlist(root, harness)
    return None if patterns is None else [{"pattern": p, "effect": "allow"} for p in patterns]


def rules_for(root: Path, harness: str) -> tuple[list[dict] | None, str]:
    """(rules, why) for a harness: the project's `allowed_commands` entry, else its adapter, else None."""
    key = harness.lower().replace(" ", "")
    declared = {k.lower().replace(" ", ""): v for k, v in project_section(root, "allowed_commands").items()}
    if key in declared:
        return (declared[key] if isinstance(declared[key], list) else None), ""
    if key in ADAPTERS:
        return ADAPTERS[key](root, harness), ""
    return None, (f"no allowlist reader exists for harness '{harness}': nothing is checked against its permissions; "
                  f'declare its rules as allowed_commands["{harness}"] in docs/agents/project.json, '
                  "or add an adapter to tools/agents/setup/allowlist.py")


_WORK = ["python3 tools/agents/job.py verify", "python3 tools/agents/job.py wait x", "git status", "gh pr view 1"]
ROLE_COMMANDS = {   # what Baton's own skills hand each role to run
    "orchestrator": ["python3 tools/agents/ticket.py next --role orchestrator", "python3 tools/agents/relay.py loop",
                     "python3 tools/agents/relay.py status", "python3 tools/agents/watch.py stop", "git status", "gh pr list"],
    "implementer": ["python3 tools/agents/ticket.py next --role implementer", *_WORK],
    "reviewer": ["python3 tools/agents/ticket.py next --role reviewer", *_WORK],
}
ROLE_COMMANDS["reviewer2"] = ROLE_COMMANDS["reviewer"]


def check_role_commands(root: Path, rep: Report):
    """Warn when a harness with rules refuses a command Baton's skills hand one of its roles."""
    roles = roles_config(root)
    for name in ROLE_NAMES:
        role = roles.get(name)
        harness = str(role.get("harness") or "") if isinstance(role, dict) else ""
        rules = rules_for(root, harness)[0] if harness else None
        if rules is None:
            continue
        refused = [c for c in ROLE_COMMANDS[name] if not all(allowed(rules, p) for p in command_parts(c))]
        if refused:
            rep.warn(f"the {name} role's harness {harness} refuses " + ", ".join(f"`{c}`" for c in refused) +
                     ": add a rule for each in a setup PR (an unlisted command is refused in a headless run and "
                     "stops to ask an attended one)")


def cmd_allowlist(a) -> int:
    rules, why = rules_for(Path(a.project).resolve() if a.project else find_project_root(), a.harness)
    if why:
        print(why, file=sys.stderr)
    print(json.dumps(rules))
    return 0


def permission_files(root: Path) -> list[str]:
    """Every adapter's permission files, then the project's own `permission_files`, each once."""
    try:
        own = json.loads((root / "docs/agents/project.json").read_text()).get("permission_files")
    except (OSError, ValueError, AttributeError):
        own = None
    own = [f for f in own if isinstance(f, str)] if isinstance(own, list) else []
    return list(dict.fromkeys([f for files in FILES.values() for f in files] + own))


def cmd_permission_files(a) -> int:
    print(json.dumps(permission_files(Path(a.project).resolve() if a.project else find_project_root())))
    return 0

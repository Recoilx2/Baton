"""What setup reads and writes in OpenCode's and other harnesses' project config."""
from __future__ import annotations

import json
from pathlib import Path

from harness import REVIEWER_ROLES, allowed, glob_match, harness_commands, roles_config
from .allowlist import opencode_generic
from .base import harness_key, worktree_folder
from .report import Report


PLUGIN = ".opencode/plugins/baton.js"


def check_opencode_plugin(root: Path, rep: Report):
    """The OpenCode counterpart of the Claude Code session-start hook line: the plugin that runs the guard and `check --quick`."""
    if not opencode_used(root):
        return
    f = root / PLUGIN
    if f.is_file() and "tools/agents" in f.read_text(errors="replace"):
        rep.ok(f"OpenCode plugin present ({PLUGIN})")
    else:
        rep.warn(f"OpenCode plugin missing ({PLUGIN}): without it OpenCode gets no session-start check and no "
                 "guard hook; run `tools/agents/setup sync`")


PERMS = 'opencode.json "permissions"'
PR_NOTE = "in a setup PR (harnesses/opencode.md, Permission allowlist)"


def opencode_allows(rules: list[dict], text: str, action: str = "shell") -> bool:
    """Does OpenCode's list allow `text` for `action`? The last matching rule wins, no match refuses."""
    return allowed(opencode_generic(rules, action), text)


def opencode_allows_any(rules: list[dict], action: str) -> bool:
    """Does any rule allow `action` for some resource? A later rule matching an allow's own pattern can cancel it."""
    generic = opencode_generic(rules, action)
    return any(allowed(generic, r["pattern"]) for r in generic if r["effect"] == "allow")


def opencode_relay_sessions(root: Path) -> bool:
    """Can `relay.py` start an OpenCode session: the implementer's harness is OpenCode, or unrecorded?"""
    impl = (roles_config(root).get("implementer") or {})
    harness = str(impl.get("harness") or "") if isinstance(impl, dict) else ""
    return not harness or harness_key(harness) == "opencode"


SUB_AGENT_IDS = ("implementer#1", "reviewer#1", "reviewer#2")   # the identities an orchestrator dispatches on its own harness


def opencode_sub_agents(root: Path) -> bool:
    """Do sub-agents run on OpenCode: the orchestrator is on it, and so is the implementer or a reviewer?"""
    norm = lambda r: harness_key(r.get("harness") or "") if isinstance(r, dict) else ""
    roles = roles_config(root)
    return norm(roles.get("orchestrator")) == "opencode" and "opencode" in {norm(roles.get(r)) for r in ("implementer", *REVIEWER_ROLES)}


def check_opencode_permissions(root: Path, rep: Report):
    """OpenCode projects deny by default; `execute` and `automation*` are never allowed; the worktree folder is allowed."""
    f = root / "opencode.json"
    if not f.exists():
        return
    try:
        perms = json.loads(f.read_text()).get("permissions", [])
    except (OSError, ValueError, AttributeError):
        return
    rules = [p for p in perms if isinstance(p, dict)] if isinstance(perms, list) else []
    first = rules[0] if rules else {}
    first_is_deny = (first.get("action"), first.get("resource"), first.get("effect")) == ("*", "*", "deny")
    if not first_is_deny:
        rep.warn(f'{PERMS} must start with {{"action": "*", "resource": "*", "effect": "deny"}}, then '
                 f"allow only what the roles need, {PR_NOTE}")
    for tool in ("execute", "automation"):
        if opencode_allows_any(rules, tool):
            rep.warn(f"{PERMS} allow `{tool}` (Code Mode reaches tools the list never sees): remove that rule {PR_NOTE}")
    for action in dict.fromkeys(str(p.get("action", "")) for p in rules if p.get("effect") == "allow"):
        if "*" in action and action != "context7_*" and not glob_match(action, "execute") and not glob_match(action, "automation") \
                and opencode_allows_any(rules, action):
            rep.warn(f"{PERMS} allow every tool matching `{action}`, and one of them can run code outside the shell "
                     f"allowlist (a browser's code runner, an MCP server's shell): allow the tools you need by name {PR_NOTE}")
    if first_is_deny and opencode_relay_sessions(root):
        wt = worktree_folder(root)
        if not all(opencode_allows(rules, p, "external_directory") for p in (str(wt), f"{wt}/Baton-probe")):
            rep.warn(f"opencode.json \"permissions\" don't allow the worktree folder, so a relay-launched implementer "
                     f"(it starts in the main checkout and makes its worktree after `claim`) can't use its worktree: add "
                     f'{{"action": "external_directory", "resource": "{wt}", "effect": "allow"}} and '
                     f'{{"action": "external_directory", "resource": "{wt}/**", "effect": "allow"}} '
                     "after the deny in a setup PR (harnesses/opencode.md, Worktrees)")
    if first_is_deny and opencode_sub_agents(root):
        sign = lambda i: f"AGENT_SIGNATURE={i} python3 tools/agents/ticket.py"
        missing = [i for i in SUB_AGENT_IDS if not opencode_allows(rules, sign(i) + " status")]
        if missing:
            rep.warn(f"{PERMS} don't let a sub-agent sign its own ticket.py calls (its shell inherits the orchestrator's "
                     "AGENT_SIGNATURE): add " + ", ".join(f'{{"action": "shell", "resource": "{sign(i)} *", "effect": "allow"}}'
                                                         for i in missing) + f", {PR_NOTE}")


def harness_named(root: Path, key: str) -> bool:
    """Does a role or a headless command name this harness (`key` as harness_key spells it)?"""
    named = [str(r.get("harness", "")) for r in roles_config(root).values() if isinstance(r, dict)] + list(harness_commands(root))
    return any(harness_key(n) == key for n in named)


def opencode_used(root: Path) -> bool:
    """Does this project use OpenCode: an opencode.json, or a role or headless command on it?"""
    return (root / "opencode.json").exists() or harness_named(root, "opencode")


def mcp_servers_in(root: Path, harness: str) -> set[str] | None:
    """Lower-cased names of the MCP servers in `harness`'s project-scope config, or None if unknown."""
    h = harness_key(harness)
    if h == "claudecode":
        files, pick = [root / ".mcp.json"], lambda d: d.get("mcpServers", {})
    elif h == "opencode":
        files = [root / "opencode.json", root / "opencode.jsonc", root / ".opencode/opencode.json"]

        def pick(d):
            m = d.get("mcp", {})
            return m.get("servers", m) if isinstance(m, dict) else {}
    else:
        return None
    found: set[str] = set()
    for f in files:
        try:
            servers = pick(json.loads(f.read_text()))
            found |= {str(k).lower() for k in servers} if isinstance(servers, dict) else set()
        except (OSError, ValueError, AttributeError):
            continue
    return found
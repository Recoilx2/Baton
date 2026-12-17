"""What setup reads and writes in OpenCode's and other harnesses' project config."""
from __future__ import annotations

import json
import re
from pathlib import Path

from harness import REVIEWER_ROLES, harness_commands, roles_config
from .base import worktree_folder
from .report import Report


def opencode_recorded(root: Path) -> bool:
    """Has the Harness locations section of project.md got an `OpenCode:` entry (or "OpenCode: not used")?"""
    f = root / "docs/agents/project.md"
    if not f.exists():
        return False
    text = re.sub(r"<!--.*?-->", "", f.read_text(), flags=re.S)
    m = re.search(r"^##\s+Harness locations\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    return bool(m and re.search(r"^\s*(?:[-*]\s*)?OpenCode\s*:\s*\S", m.group(1), re.M | re.I))


PLUGIN = ".opencode/plugins/baton.js"


def opencode_folder_in_use(root: Path) -> bool:
    """Does .opencode/ hold anything but Baton's plugin? Sync puts that file in every project, so it says nothing."""
    folder = root / ".opencode"
    return folder.is_dir() and any(p.is_file() and p.relative_to(root).as_posix() != PLUGIN for p in folder.rglob("*"))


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


def opencode_glob(pattern: str, text: str) -> bool:
    """OpenCode's `*`: any characters, `/` included; a pattern ending in ` *` also matches the bare command."""
    rx = lambda s: "".join(".*" if c == "*" else re.escape(c) for c in s)
    if pattern.endswith(" *"):
        return re.fullmatch(rx(pattern[:-2]) + "(?: .*)?", text, re.S) is not None
    return re.fullmatch(rx(pattern), text, re.S) is not None


def opencode_effect(rules: list[dict], command: str, default: str = "ask", action: str = "shell") -> str:
    """OpenCode's effect for a command: the last matching rule wins, `*` matches `/` too, no match asks."""
    effect = default
    for p in rules:
        if opencode_glob(str(p.get("action", "")), action) and opencode_glob(str(p.get("resource", "")), command):
            effect = str(p.get("effect", "ask"))
    return effect


PERMS = 'opencode.json "permissions"'
PR_NOTE = "in a setup PR (harnesses/opencode.md, Permission allowlist)"
SETUP_SAMPLES = ["python3 tools/agents/setup sync --master /x", "python3 /home/u/.agents/skills/bt-setup/home.py",
                 'python3 "/home/u/.agents/skills/bt-setup/home.py"']

OPENCODE_SHARED = [Path("/etc/opencode/opencode.json"), Path("/etc/opencode/opencode.jsonc")]

CHECK_SAMPLE = "python3 tools/agents/setup check --quick"

GH_SAMPLE = "gh issue view 1"

JOB_RUN_SAMPLE = "python3 tools/agents/job.py run --name x -- sh -c id"


def opencode_allowlist(root: Path) -> list[dict] | None:
    """The project's OpenCode permission rules when its shell is allowlisted (a broad deny), else None."""
    try:
        perms = json.loads((root / "opencode.json").read_text()).get("permissions", [])
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(perms, list):
        return None
    rules = [p for p in perms if isinstance(p, dict)]
    denied = any(opencode_glob(str(p.get("action", "")), "shell") and p.get("effect") == "deny" for p in rules)
    return rules if denied else None


def check_opencode_gh_reads(root: Path, rep: Report):
    """Agents see tickets and PRs through `gh`; the gh guard on PATH refuses the writes the contract doesn't allow."""
    rules = opencode_allowlist(root)
    if rules is not None and opencode_effect(rules, GH_SAMPLE, "") != "allow":
        rep.warn(f'{PERMS} do not allow `gh` reads, so agents can\'t see tickets or PRs: add '
                 f'{{"action": "shell", "resource": "gh *", "effect": "allow"}} after the broad deny, {PR_NOTE} '
                 "(the gh guard on PATH still refuses every gh write the contract doesn't allow)")


def check_opencode_job_run(root: Path, rep: Report):
    """`job.py run` runs any command, so an allowlist that permits it is no boundary."""
    rules = opencode_allowlist(root)
    if rules is not None and opencode_effect(rules, JOB_RUN_SAMPLE, "") == "allow":
        rep.warn(f"{PERMS} allow `job.py run`, which runs any command and so bypasses the allowlist: replace the "
                 "`python3 tools/agents/job.py *` rule with one rule each for `job.py verify *`, `wait *`, `tail *`, "
                 f"`status *`, `revert-check *` and `merge *`, {PR_NOTE}")


def check_opencode_shell_bypass(root: Path, rep: Report, shared: list[Path] | None = None):
    """A guard, not a recommendation: Baton neither offers nor needs Serena."""
    proj = root / "opencode.json"
    rules = opencode_allowlist(root)
    if rules is None:
        return
    if any(opencode_effect(rules, c) == "deny" for c in SETUP_SAMPLES):
        rep.warn(f'{PERMS} deny setup\'s commands, so the owner can\'t approve an update: add '
                 '{"action": "shell", "resource": "python3 tools/agents/setup *", "effect": "ask"} and '
                 '{"action": "shell", "resource": "python3 *bt-setup/home.py*", "effect": "ask"} after the broad deny, '
                 f"before the tools/agents/setup check allow, {PR_NOTE}")
    elif opencode_effect(rules, CHECK_SAMPLE, "") in ("deny", "ask"):
        rep.warn(f'{PERMS} do not allow `tools/agents/setup check` (a headless run rejects an ask): put the '
                 '{"action": "shell", "resource": "python3 tools/agents/setup check *", "effect": "allow"} rule '
                 f"after the tools/agents/setup * ask rule, {PR_NOTE}")
    files = [proj] + (OPENCODE_SHARED if shared is None else shared) + [
        Path.home() / ".config/opencode/opencode.json", Path.home() / ".config/opencode/opencode.jsonc"]
    serena = False
    for f in files:
        try:
            m = json.loads(f.read_text()).get("mcp", {})
            servers = m.get("servers", m) if isinstance(m, dict) else {}
            serena |= isinstance(servers, dict) and any(str(k).lower() == "serena" for k in servers)
        except (OSError, ValueError, AttributeError):
            continue
    if not serena:
        return
    if opencode_effect(rules, "*", action="serena_serena_repl") == "deny":
        rep.ok("OpenCode denies Serena's tools (its shell would bypass the shell allowlist)")
    else:
        rep.fail('Serena is configured for OpenCode and its shell bypasses the shell allowlist: add '
                 '{"action": "serena_*", "resource": "*", "effect": "deny"} to opencode.json "permissions" '
                 "(harnesses/opencode.md, Serena's shell bypasses the allowlist), in a setup PR")


def opencode_allows_any(rules: list[dict], action: str) -> bool:
    """Does any rule allow `action` for some resource? Only a later deny of `*` cancels a narrower allow."""
    allowed = False
    for p in rules:
        if opencode_glob(str(p.get("action", "")), action):
            if str(p.get("resource", "")) == "*":
                allowed = p.get("effect") == "allow"
            elif p.get("effect") == "allow":
                allowed = True
    return allowed


def opencode_relay_sessions(root: Path) -> bool:
    """Can `relay.py` start an OpenCode session: the implementer's harness is OpenCode, or unrecorded?"""
    impl = (roles_config(root).get("implementer") or {})
    harness = str(impl.get("harness") or "") if isinstance(impl, dict) else ""
    return not harness or harness.lower().replace(" ", "") == "opencode"


SUB_AGENT_IDS = ("implementer#1", "reviewer#1", "reviewer#2")   # the identities an orchestrator dispatches on its own harness


def opencode_sub_agents(root: Path) -> bool:
    """Do sub-agents run on OpenCode: the orchestrator is on it, and so is the implementer or a reviewer?"""
    norm = lambda r: str(r.get("harness") or "").lower().replace(" ", "") if isinstance(r, dict) else ""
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
    if first_is_deny and opencode_relay_sessions(root):
        wt = worktree_folder(root)
        if any(opencode_effect(rules, p, "", "external_directory") != "allow" for p in (str(wt), f"{wt}/Baton-probe")):
            rep.warn(f"opencode.json \"permissions\" don't allow the worktree folder, so a relay-launched implementer "
                     f"(it starts in the main checkout and makes its worktree after `claim`) can't use its worktree: add "
                     f'{{"action": "external_directory", "resource": "{wt}", "effect": "allow"}} and '
                     f'{{"action": "external_directory", "resource": "{wt}/**", "effect": "allow"}} '
                     "after the deny in a setup PR (harnesses/opencode.md, Worktrees)")
    if first_is_deny and opencode_sub_agents(root):
        sign = lambda i: f"AGENT_SIGNATURE={i} python3 tools/agents/ticket.py"
        missing = [i for i in SUB_AGENT_IDS if opencode_effect(rules, sign(i) + " status", "") != "allow"]
        if missing:
            rep.warn(f"{PERMS} don't let a sub-agent sign its own ticket.py calls (its shell inherits the orchestrator's "
                     "AGENT_SIGNATURE): add " + ", ".join(f'{{"action": "shell", "resource": "{sign(i)} *", "effect": "allow"}}'
                                                         for i in missing) + f", {PR_NOTE}")


def opencode_used(root: Path) -> bool:
    """Does this project use OpenCode: an opencode.json, or a role or headless command on it?"""
    named = [str(r.get("harness", "")) for r in roles_config(root).values() if isinstance(r, dict)] + list(harness_commands(root))
    return (root / "opencode.json").exists() or any(n.lower().replace(" ", "") == "opencode" for n in named)


def mcp_servers_in(root: Path, harness: str) -> set[str] | None:
    """Lower-cased names of the MCP servers in `harness`'s project-scope config, or None if unknown."""
    h = harness.lower().replace(" ", "")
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
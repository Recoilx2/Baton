"""harness.py: what the relay, job, watch and ticket code read about harnesses at runtime.

Headless command templates (`harness_commands` in docs/agents/project.json), the role table,
the Extras section of project.md, the Smoke test results lines and the git common dir. The
one-time setup program (tools/agents/setup/) imports from here too; nothing here imports it.
Standard library only.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shlex
import subprocess
from pathlib import Path

REVIEWER_ROLES = ("reviewer", "reviewer2")
ROLE_NAMES = ("orchestrator", "implementer", *REVIEWER_ROLES)   # the roles in project.json's role table (reviewer2 optional)
PERMISSION_FILES = ("opencode.json", ".claude/settings.json", ".claude/settings.local.json")   # the allowlists setup writes
OPENCODE_CONFIG, *CLAUDE_SETTINGS = PERMISSION_FILES


def common_dir(root: Path) -> Path:
    """The git common dir, shared by every worktree; <root>/.work when root isn't in a git repo."""
    r = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                       cwd=root, text=True, capture_output=True)
    return Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else root / ".work"


def project_section(root: Path, key: str) -> dict:
    """project.json's `key` when it is an object, else {}: a missing or broken file is no section."""
    try:
        got = json.loads((root / "docs/agents/project.json").read_text()).get(key) or {}
    except (OSError, ValueError, AttributeError):
        return {}
    return got if isinstance(got, dict) else {}


def roles_config(root: Path) -> dict:
    return project_section(root, "roles")


def harness_commands(root: Path) -> dict:
    return project_section(root, "harness_commands")


def chosen_extras(root: Path) -> dict:
    return project_section(root, "extras")


def newest_match(pattern: str) -> str:
    """A binary path with a glob (`~/.vscode-server/extensions/<name>-*/bin/tool`) -> the match with the
    highest version, comparing digit runs as numbers (2.1.330 beats 2.1.99). No glob, or no match: the
    pattern unchanged, so the caller's "not found" names it."""
    if not any(ch in pattern for ch in "*?["):
        return pattern
    key = lambda p: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", p)]
    matches = sorted(glob.glob(os.path.expanduser(pattern)), key=key)
    return matches[-1] if matches else pattern


def command_words(template) -> list[str]:
    """The words of a harness_commands entry: a list, or a string split like a shell line. It must carry a
    `{prompt}` or `{prompt_file}` placeholder (ValueError says why). The first word may be a glob."""
    words = list(template) if isinstance(template, list) else (shlex.split(template) if isinstance(template, str) else [])
    if not words or not all(isinstance(w, str) for w in words):
        raise ValueError("must be a command string, or a non-empty list of strings")
    if not any("{prompt}" in w or "{prompt_file}" in w for w in words):
        raise ValueError("needs a {prompt} or {prompt_file} placeholder")
    return [newest_match(words[0]), *words[1:]]


def build_command(template, prompt: str, prompt_file: str = "", model_args: list[str] | None = None,
                  role: str = "implementer") -> list[str]:
    """argv from a harness_commands entry: `{prompt}`, `{prompt_file}` and `{role}` are replaced inside each
    word, and a whole `{model_args}` word expands to the role's argv words (possibly none)."""
    argv = []
    for w in command_words(template):
        if w == "{model_args}":
            argv.extend(model_args or [])
        else:
            argv.append(w.replace("{prompt_file}", prompt_file).replace("{role}", role).replace("{prompt}", prompt))
    return argv


def model_args_of(role: dict) -> list[str]:
    """A role's model_args as argv words: the old string form is shell-split."""
    raw = (role or {}).get("model_args") or []
    return shlex.split(raw) if isinstance(raw, str) else list(raw)


def command_template(project: dict, harness: str, model_args: list[str] | None = None) -> list[str]:
    """The harness_commands entry for `harness` as words; ValueError says what is wrong with it."""
    cmds = project.get("harness_commands") or {}
    key = harness if harness in cmds else next((k for k in cmds if k.lower() == harness.lower()), None)
    if not key or not cmds[key]:
        raise ValueError(f"project.json harness_commands has no command for '{harness}'")
    try:
        words = command_words(cmds[key])
    except ValueError as e:
        raise ValueError(f"harness_commands['{key}'] {e}")
    if model_args and not any(w == "{model_args}" for w in words):
        raise ValueError(f"harness_commands['{key}'] needs a whole {{model_args}} word: "
                         "roles.implementer.model_args is set")
    return words


def role_command(project: dict, role_name: str, prompt: str, prompt_file: str = "", model_args: list[str] | None = None,
                 harness: str = "", template=None) -> list[str]:
    """The one way a role is launched: its harness's command (or `template`), its model_args (or `model_args`,
    e.g. a hard ticket's) and its name filled in. `harness` stands in when the role table names none."""
    role = (project.get("roles") or {}).get(role_name)
    role = role if isinstance(role, dict) else {}
    if model_args is None:
        model_args = model_args_of(role)
    words = template if template is not None else command_template(project, harness or role.get("harness", ""), model_args)
    return build_command(words, prompt, prompt_file, model_args, role_name)


def section_body(text: str, heading: str) -> str:
    """The body of `## heading` in project.md (comments dropped), or ""."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    m = re.search(rf"^##\s+{re.escape(heading)}\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    return m.group(1) if m else ""


def parse_extras(text: str) -> list[dict]:
    """The Extras section of project.md: `- <Extra> [role, role]: <line>` (a line of "none" or empty means the
    extra has no session-start line)."""
    out = []
    for l in section_body(text, "Extras").splitlines():
        e = re.match(r"^\s*[-*]\s+([A-Za-z0-9 ._-]+?)\s*\[([^\]]*)\]\s*:\s*(.*?)\s*$", l)
        if e:
            line = e.group(3).strip().strip('"')
            out.append({"name": e.group(1), "roles": [r.strip() for r in e.group(2).split(",") if r.strip()],
                        "line": "" if line.lower().startswith("none") else line})
    return out


def extras_lines(root: Path, role: str) -> list[str]:
    """Session-start lines for `role`, from project.md's Extras section."""
    f = root / "docs/agents/project.md"
    return [e["line"] for e in parse_extras(f.read_text() if f.exists() else "")
            if role in e["roles"] and e["line"]]


SMOKE_LINE = r"-\s+{harness}\s+(?:({roles})\s+)?(verified|FAILED)\b"


def smoke_lines(root: Path, harness: str) -> list[tuple[str, str, str]]:
    """(role, state, line) for each of the harness's lines in project.md's Smoke test results. A line is
    `- <Harness> <role> verified|FAILED ...`; an older one, `- <Harness> verified ...`, has no role of its own
    (role ""), and its note may say `role <name>`."""
    try:
        body = section_body((root / "docs/agents/project.md").read_text(), "Smoke test results")
    except OSError:
        return []
    out = []
    for l in body.splitlines():
        hit = re.match(SMOKE_LINE.format(harness=re.escape(harness), roles="|".join(ROLE_NAMES)), l.strip(), re.I)
        if hit:
            noted = re.search(r"\brole (" + "|".join(ROLE_NAMES) + r")\b", l)
            out.append((hit.group(1) or (noted.group(1) if noted else ""), hit.group(2).lower(), l))
    return out


def smoke_verified(root: Path, harness: str, role: str = "") -> bool:
    """Does Smoke test results hold a verified (not FAILED) line for this harness, and for `role` if given?
    An older line, or a run with no --role, is the implementer's."""
    return any(state == "verified" and (not role or (got or "implementer") == role)
               for got, state, _ in smoke_lines(root, harness))


def glob_match(pattern: str, text: str) -> bool:
    """A permission pattern's `*` (OpenCode's and Claude Code's): any characters, `/` included; a pattern
    ending in ` *` also matches the bare command."""
    rx = lambda s: "".join(".*" if c == "*" else re.escape(c) for c in s)
    if pattern.endswith(" *"):
        return re.fullmatch(rx(pattern[:-2]) + "(?: .*)?", text, re.S) is not None
    return re.fullmatch(rx(pattern), text, re.S) is not None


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
        perms = json.loads((root / OPENCODE_CONFIG).read_text()).get("permissions", [])
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(perms, list):
        return None
    rules = [p for p in perms if isinstance(p, dict)]
    denied = any(glob_match(str(p.get("action", "")), "shell") and p.get("effect") == "deny" for p in rules)
    return rules if denied else None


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
    for name in CLAUDE_SETTINGS:
        try:
            allow = json.loads((root / name).read_text()).get("permissions", {}).get("allow", [])
        except (OSError, ValueError, AttributeError):
            continue
        entries += [e for e in allow if isinstance(e, str)] if isinstance(allow, list) else []
    if not entries:
        return None
    shell = [re.fullmatch(r"Bash(?:\((.*)\))?", e, re.S) for e in entries]
    return [(m.group(1) or "*").replace(":*", " *") for m in shell if m]


def command_parts(command: str) -> list[str]:
    """The simple commands of a shell line, split at `&&`, `||`, `;`, `|` and newlines outside quotes: both
    harnesses check each part of a compound command."""
    masked = re.sub(r"\"[^\"]*\"|'[^']*'", lambda m: "_" * len(m.group()), command)
    cuts = [0] + [x for m in re.finditer(r"&&|\|\||[;|\n]", masked) for x in (m.start(), m.end())] + [len(command)]
    return [p for p in (command[a:b].strip() for a, b in zip(cuts[::2], cuts[1::2])) if p]


def refused_commands(root: Path, commands: list[str]) -> list[tuple[str, list[str], str]]:
    """(harness, roles, command) for each command an allowlisted headless role's harness refuses. Roles on one
    harness share its allowlist; a harness with no allowlist refuses nothing."""
    roles = roles_config(root)
    by_harness: dict[str, list[str]] = {}
    for r in ("implementer", *REVIEWER_ROLES):
        h = str((roles.get(r) or {}).get("harness") or "") if isinstance(roles.get(r), dict) else ""
        if h:
            by_harness.setdefault(h, []).append(r)
    out = []
    for h, names in by_harness.items():
        key = h.lower().replace(" ", "")
        rules = opencode_allowlist(root) if key == "opencode" else None
        patterns = claude_allowlist(root, h) if key == "claudecode" else None
        if rules is not None:
            allowed = lambda c: opencode_effect(rules, c, "") == "allow"
        elif patterns is not None:
            allowed = lambda c: any(glob_match(p, c) for p in patterns)
        else:
            continue
        out += [(h, names, c) for c in commands if not all(allowed(p) for p in command_parts(c))]
    return out

"""Git hooks and the gh/git guard shims: detecting them and putting them first on PATH."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from harness import common_dir
from .base import run
from .gitignore import LOCAL_HEADER, LOCAL_SETTINGS, append_gitignore, baton_block
from .report import Report

HOOKS = "tools/agents/hooks"


def ensure_hooks(root: Path, rep: Report, fix: bool):
    """Git hooks (branch rules, Refs #n, key scan) via core.hooksPath, unless another hook manager has the repo."""
    _, path = run(["git", "config", "--get", "core.hooksPath"], cwd=root)
    code, hooks_dir = run(["git", "rev-parse", "--path-format=absolute", "--git-path", "hooks"], cwd=root)
    own = Path(hooks_dir) if code == 0 else None
    existing = [f for f in own.iterdir() if f.is_file() and f.suffix != ".sample"] if own and own.is_dir() else []
    if path == HOOKS:
        rep.ok(f"git hooks enabled (core.hooksPath={HOOKS})")
    elif path or existing:
        rep.warn(f"another hook manager owns git hooks ({path or hooks_dir}); call {HOOKS}/pre-push, "
                 "pre-commit and prepare-commit-msg from it")
    elif fix:
        run(["git", "config", "core.hooksPath", HOOKS], cwd=root)
        rep.fixed(f"git hooks enabled (core.hooksPath={HOOKS})")
    else:
        rep.fail("git hooks not enabled; run `python3 tools/agents/setup check --fix`")


GUARD_DIR = "tools/agents/guard"


def is_shim(path: str | None, tool: str) -> bool:
    """Is this resolved `gh` or `git` Baton's guard shim (tools/agents/guard/<tool> in any checkout)?"""
    return bool(path) and Path(path).resolve().parts[-4:] == (*GUARD_DIR.split("/"), tool)


def is_guard_shim(path: str | None) -> bool:
    return is_shim(path, "gh")


def is_git_guard_shim(path: str | None) -> bool:
    return is_shim(path, "git")


def guard_seen(root: Path, route: str) -> bool:
    """Did the guard run by `route` ("hook" or "path") in this repo? The marker is an empty file in
    the git common dir, written by guard/gh and guard/git (keep the name in sync: a test checks)."""
    return (common_dir(root) / f"baton-guard-seen-{route}").exists()


def local_path_set(root: Path) -> bool:
    """Does .claude/settings.local.json already start env.PATH with the guard folder?"""
    try:
        env = json.loads((root / LOCAL_SETTINGS).read_text()).get("env", {})
        return str(env.get("PATH", "")).split(os.pathsep)[0] == str(root / GUARD_DIR)
    except (OSError, ValueError, AttributeError):
        return False


def ensure_claude_path(root: Path, rep: Report, fix: bool, created: dict | None = None):
    """Put tools/agents/guard first on PATH for Claude Code's Bash tool with no hooks: `env.PATH` in
    .claude/settings.local.json (read by the CLI and the VS Code extension alike, kept out of git).
    The value is literal, so re-run `check --fix` if PATH changes."""
    guard_dir = str(root / GUARD_DIR)
    f = root / LOCAL_SETTINGS
    try:
        cfg = json.loads(f.read_text()) if f.exists() else {}
        env = cfg.setdefault("env", {})
    except (ValueError, AttributeError):
        rep.warn(f"{LOCAL_SETTINGS} isn't a JSON object; add env.PATH starting with {guard_dir} by hand")
        return
    if local_path_set(root):
        rep.ok(f"Claude Code: {LOCAL_SETTINGS} puts the gh/git guard first on PATH")
    elif fix:
        rest = [d for d in os.environ.get("PATH", "").split(os.pathsep)
                if d and not is_guard_shim(str(Path(d) / "gh")) and not is_git_guard_shim(str(Path(d) / "git"))]
        env["PATH"] = os.pathsep.join([guard_dir] + rest)
        f.parent.mkdir(parents=True, exist_ok=True)
        nl = "\r\n" if f.exists() and b"\r\n" in f.read_bytes() else "\n"          # keep the file's own line endings
        f.write_bytes((json.dumps(cfg, indent=2, ensure_ascii=False) + "\n").replace("\n", nl).encode())
        gi = root / ".gitignore"
        if LOCAL_SETTINGS not in (gi.read_text().splitlines() if gi.exists() else []):
            append_gitignore(gi, baton_block(LOCAL_HEADER), created)
        rep.fixed(f"{LOCAL_SETTINGS}: env.PATH starts with the gh/git guard (restart Claude Code to apply)")


def check_guard(root: Path, rep: Report, harness: str | None, fix: bool):
    """The gh and git guards are detected, not assumed: OK if the tool on this PATH is its shim (any harness),
    else OK if Claude Code's PreToolUse hook has left its marker, else a way to put the shim folder first."""
    if fix:
        ensure_claude_path(root, rep, fix=True)
    for tool in ("gh", "git"):
        which = shutil.which(tool)
        folder = (root / GUARD_DIR / tool).resolve().parent
        if is_shim(which, tool):
            rep.ok(f"{tool} guard is first on PATH in this shell ({tool} is {which})")
        elif harness and harness != "Claude Code":
            rep.fail(f"{harness}: {tool} guard not first on PATH ({tool} is {which}); put {folder} first "
                     "and record how in docs/agents/project.md")
        elif guard_seen(root, "hook"):
            rep.ok(f"{tool} guard: the Claude Code PreToolUse hook has run in this repo")
        elif local_path_set(root):
            rep.warn(f"{tool} guard not active in this session yet: {LOCAL_SETTINGS} puts it first on PATH, but "
                     f"{tool} is {which} here. Restart Claude Code from this project (the setting is read at launch)")
        else:
            rep.warn(f"{tool} guard not seen ({tool} is {which}; no PreToolUse hook run recorded), possibly because "
                     f"hooks are blocked by policy. For Claude Code run `python3 tools/agents/setup check --fix` "
                     f"(it sets env.PATH in {LOCAL_SETTINGS}) and restart it, or start it with "
                     f"`PATH=\"{folder}:$PATH\" claude`. For another harness, put {folder} first on its PATH "
                     "and record how in docs/agents/project.md")
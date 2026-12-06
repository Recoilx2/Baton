#!/usr/bin/env python3
"""setup.py: install, check and sync the agent system in a project.

  survey   read-only: what this machine has for Baton and its extras
  install  run from the master copy: copy the template into a project
  check    run in a project: verify git, folders, contract, labels, skills,
           hooks, guard, gh permissions, harness commands, extras and secrets
           (--quick for the session-start hook, --fix for mechanical fixes)
  smoke    run in a project: launch a harness headless with a trivial job
           and check the guard, signature, allowlist, logs and extras
  progress read-only: is setup finished on origin's default branch (exit 0), or which step is next (3, 2 = can't tell)
  extras   list, enable or disable optional extras (project scope only)
  uninstall  remove what install recorded (never touches GitHub; you commit the result on a branch)
  ci --write  write .github/workflows/verify.yml from the example, using the
           project's verify command and the --setup-step options given
  sync     run in a project: pull a newer master contract (MINOR applies,
           MAJOR needs --accept-major)

Standard library only. Never prints secret values; reports paths only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import glob
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MANIFEST = "docs/agents/.contract-manifest.json"
CONTRACT = "docs/agents/contract.md"
# Copied once, then owned by the project; never synced or overwritten.
PROJECT_OWNED = {"docs/agents/project.json", "docs/agents/project.md", "CODING_STANDARDS.md"}
SKIP_DIRS = {".git", ".work", "node_modules", ".venv", "venv", "env", "__pycache__", ".worktrees"}
# project.json keys the contract has dropped, with the version that dropped them; sync removes
# exactly these and never any other key a project may have added.
RETIRED_KEYS = {"stale_claim_hours": "5.0"}
# project.json keys renamed, with the version that renamed them; sync moves the value, so a project's own setting survives.
RENAMED_KEYS = {"restart_after_jobs": ("checkpoint_after_jobs", "7.3")}
AGENTS_MD_NOTE = ("[agents] Note: AGENTS.md is still the project's own file; where it differs, "
                  "follow docs/agents/contract.md and the bt-work skill.")
AGENTS_MARKERS = ("bt-work", "docs/agents/contract.md")   # both are in Baton's template AGENTS.md
ROLE_NAMES = ("orchestrator", "implementer", "reviewer")   # the roles in project.json's role table
IGNORED_DIRS = {".work": "Agent scratch (baton)", ".serena": "Serena cache (baton)",
                "__pycache__": "Python bytecode (baton)",
                ".playwright-mcp": "Playwright MCP snapshots (baton)"}
ENV_OK = {".env.example", ".env.sample", ".env.template"}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args, cwd=None) -> tuple[int, str]:
    try:
        r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    except OSError as e:                      # the program isn't there
        return 127, str(e)
    return r.returncode, (r.stdout or r.stderr).strip()


def contract_version(path: Path) -> tuple[int, int] | None:
    if not path.exists():
        return None
    m = re.search(r"Contract-Version:\s*(\d+)\.(\d+)", path.read_text())
    return (int(m.group(1)), int(m.group(2))) if m else None


def vstr(v) -> str:
    return f"{v[0]}.{v[1]}" if v else "none"


def template_files(master: Path) -> list[str]:
    root = master / "template"
    out = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            out.append(p.relative_to(root).as_posix())
    return out


# One master copy of our skills, installed where each harness looks:
# Claude Code reads .claude/skills; OpenCode and others read .agents/skills.
SKILL_DESTS = (".claude/", ".agents/")


def destinations(rel: str) -> list[str]:
    return [d + rel for d in SKILL_DESTS] if rel.startswith("skills/") else [rel]


def main_checkout(root: Path) -> Path:
    """The main checkout of root's repo: root itself, or for a linked worktree the folder holding the main .git."""
    code, common = run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root)
    common = Path(common).resolve() if code == 0 else None
    return common.parent if common and common.name == ".git" else root


def worktree_folder(root: Path) -> Path:
    """Where this project's worktrees live: <workspace>/.worktrees/<repo>, next to the main checkout."""
    main = main_checkout(root)
    return main.parent / ".worktrees" / main.name


def project_top(proj: Path) -> Path:
    """proj, which must be the top level of a git repo (the main checkout or a linked worktree)."""
    proj = Path(proj).resolve()
    code, top = run(["git", "rev-parse", "--show-toplevel"], cwd=proj)
    if code != 0 or Path(top).resolve() != proj:
        sys.exit(f"{proj} isn't the top level of a git repo")
    return proj


# The manifest is tracked and shared, so install records in its `created` only what is shared and tracked: files that
# were already there, whether it created .gitignore or added a final newline (and the last line it left then),
# whether it created .work/, and the sha256 of the CI workflow `ci --write` created. No file content goes in the
# manifest. Anything per-machine (git config, the worktree folder, settings.local.json, what git tracks in .work/)
# uninstall finds by a fixed rule, never by a record.
TAG = "(baton)"          # every .gitignore block Baton writes starts with a comment line ending in this tag


def remember_gitignore_last_line(created: dict, text: str, nl: str = "\n"):
    """The one place that records the last line Baton leaves, in the file's own line endings."""
    if created.get("gitignore_newline"):
        lines = text.splitlines(keepends=True)
        if lines:
            created["gitignore_last_line"] = lines[-1].replace("\n", nl)


def record_gitignore_line(created: dict, raw: bytes, text: str) -> bool:
    """`check --fix` rewrote .gitignore: keep the line it left last if a final newline was added. True if the record
    changed, so callers write the manifest only when there is something to write."""
    before = dict(created)
    if raw and not raw.endswith(b"\n") and text.endswith("\n"):
        created["gitignore_newline"] = True
    remember_gitignore_last_line(created, text)
    return created != before


def master_repo(master: Path) -> str | None:
    """The master copy's GitHub repo (`owner/name`) from its origin remote, or None if unreadable."""
    code, url = run(["git", "remote", "get-url", "origin"], cwd=master)
    if code != 0 or not url:
        return None
    m = re.search(r"github\.com[:/]+([^/\s]+/[^/\s]+?)(?:\.git)?/?$", url)
    return m.group(1) if m else url


def master_commit(master: Path) -> str:
    code, out = run(["git", "rev-parse", "--short", "HEAD"], cwd=master)
    if code != 0:
        return "uncommitted"
    # Only template/ is copied, so only its changes (tracked or untracked) count.
    code2, dirty = run(["git", "status", "--porcelain", "--untracked-files=all", "--", "template"], cwd=master)
    return out + ("+local-changes" if dirty else "")


class Report:
    def __init__(self):
        self.lines: list[tuple[str, str]] = []

    def ok(self, msg): self.lines.append(("OK", msg))
    def warn(self, msg): self.lines.append(("WARN", msg))
    def fail(self, msg): self.lines.append(("FAIL", msg))
    def fixed(self, msg): self.lines.append(("FIXED", msg))

    def print(self, title: str):
        print(title)
        for level, msg in self.lines:
            print(f"  {level:5} {msg}")
        counts = {k: sum(1 for l, _ in self.lines if l == k) for k in ("OK", "FIXED", "WARN", "FAIL")}
        print("  " + ", ".join(f"{v} {k.lower()}" for k, v in counts.items()))

    @property
    def failed(self) -> bool:
        return any(l == "FAIL" for l, _ in self.lines)


# --------------------------------------------------------------------------
# install
# --------------------------------------------------------------------------

def origin_state(root: Path) -> tuple[str, str]:
    """(origin's default branch, "new" | "existing"): "new" when origin has no branches yet (the branch is then main).
    Stops with git's message when origin can't be read: nothing is guessed."""
    state = read_origin(root)
    if isinstance(state, str):
        sys.exit(f"Can't read origin ({scrub(state)[:300]}): fix access to it (step 1), then run install again.")
    return state


def read_origin(root: Path) -> tuple[str, str] | str:
    """origin_state's answer, or git's error text."""
    code, heads = run(["git", "ls-remote", "--heads", "origin"], cwd=root)
    if code != 0:
        return heads or "git ls-remote origin failed"
    if not heads.strip():
        return "main", "new"
    names = [l.split("\t")[-1].removeprefix("refs/heads/") for l in heads.splitlines() if "\t" in l]
    code, sym = run(["git", "ls-remote", "--symref", "origin", "HEAD"], cwd=root)
    m = re.match(r"ref: refs/heads/(\S+)\s+HEAD", sym) if code == 0 else None
    if m and m.group(1) in names:
        return m.group(1), "existing"
    return next((n for n in ("main", "master") if n in names), names[0] if names else "main"), "existing"


def cmd_install(a) -> int:
    master = Path(__file__).resolve().parents[3]
    if not (master / "template" / CONTRACT).exists():
        sys.exit("install runs from the master copy (baton/template/tools/agents/setup.py)")
    proj = project_top(Path(a.project))
    manifest_path = proj / MANIFEST
    if manifest_path.exists():
        sys.exit("Already installed. Use `python3 tools/agents/setup.py sync` in the project.")
    origin_branch, origin_mode = origin_state(proj)       # before anything is copied
    created = {"preexisting": [], "files": {},
               "gitignore_created": not (proj / ".gitignore").exists(),
               "work_created": not (proj / ".work").exists()}

    copied, owned, same, conflicts = [], [], [], []
    files = {}
    for rel in template_files(master):
        src = master / "template" / rel
        for drel in destinations(rel):
            dst = proj / drel
            if dst.exists():
                if sha(dst) == sha(src):
                    same.append(drel)
                    created["preexisting"].append(drel)           # not ours to remove
                    if rel not in PROJECT_OWNED:
                        files[drel] = sha(src)
                else:
                    conflicts.append(drel)
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            if rel in PROJECT_OWNED:
                owned.append(drel)
            else:
                copied.append(drel)
                files[drel] = sha(src)

    pj = proj / "docs/agents/project.json"
    if pj.exists() and pj.relative_to(proj).as_posix() in owned:
        cfg = json.loads(pj.read_text())
        if a.verify:
            cfg["verify_command"] = a.verify
        cfg["main_branch"], cfg["setup_mode"] = origin_branch, origin_mode   # origin's own default branch, not a guessed main
        pj.write_text(json.dumps(cfg, indent=2) + "\n")

    ensure_folders(proj, Report(), True, created)
    ensure_hooks(proj, Report(), True)
    rep = Report()
    ensure_claude_path(proj, rep, True, created)
    manifest = {
        "contract_version": vstr(contract_version(master / "template" / CONTRACT)),
        "master": str(master),
        "master_commit": master_commit(master),
        "master_repo": master_repo(master),
        "installed": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "files": files,
        "created": created,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")

    for _, msg in rep.lines:
        print(f"  {msg}")
    print(f"Installed contract {manifest['contract_version']} from {master} ({manifest['master_commit']})")
    print(f"  copied {len(copied)} files, {len(owned)} project-owned, {len(same)} already identical")
    if conflicts:
        mig = proj / ".work" / "migration.md"
        mig.write_text("# Migration: existing files that differ from the template\n\n"
                       "Not overwritten. Map each onto the contract, show the owner what changes,\n"
                       "and carry out the move as a cleanup ticket breakdown.\n\n"
                       + "".join(f"- `{c}`\n" for c in conflicts))
        print(f"  MIGRATION: {len(conflicts)} existing files differ and were left alone; list in {mig}")
        for c in conflicts:
            print(f"    - {c}")
    if not standards_rules(proj / "CODING_STANDARDS.md"):
        print("  NOTE: CODING_STANDARDS.md has no rules yet, so the Standards review gives only advisory smells. "
              "Ask the owner to add rules or accept the smell baseline.")
    print()
    return cmd_check(argparse.Namespace(quick=False, fix=a.fix, harness=None, project=str(proj)), root=proj, writing=True)


# --------------------------------------------------------------------------
# check
# --------------------------------------------------------------------------

def append_gitignore(gi: Path, text: str, created: dict | None = None):
    """Append lines to .gitignore in the file's own line ending (never LF into a CRLF file). When install passes
    `created`, remember the last line it leaves and a final newline it had to add, so uninstall can undo just that."""
    nl = "\r\n" if gi.exists() and b"\r\n" in gi.read_bytes() else "\n"
    if gi.exists() and gi.stat().st_size:
        if not gi.read_bytes().endswith(b"\n"):
            text = "\n" + text                              # end the file's last line first
            if created is not None:
                created["gitignore_newline"] = True
        text = "\n" + text                                  # a blank line before every block, which uninstall takes off
    if created is not None:
        remember_gitignore_last_line(created, text, nl)
    with gi.open("a", newline="") as f:
        f.write(text.replace("\n", nl))


def ensure_folders(root: Path, rep: Report, fix: bool = True, created: dict | None = None):
    work = root / ".work"
    if not work.exists():
        if fix:
            (work / "tmp").mkdir(parents=True, exist_ok=True)
            rep.fixed(".work/ created")
        else:
            rep.fail(".work/ missing")
    else:
        rep.ok(".work/ exists")
    gi = root / ".gitignore"
    lines = gi.read_text().splitlines() if gi.exists() else []
    for d, why in IGNORED_DIRS.items():
        lines = gi.read_text().splitlines() if gi.exists() else []
        if any(l.strip() in (d, d + "/", "/" + d, "/" + d + "/") for l in lines):
            rep.ok(f"{d}/ is gitignored")
        elif fix:
            append_gitignore(gi, baton_block(f"# {why}"), created)
            rep.fixed(f"{d}/ added to .gitignore")
        else:
            rep.fail(f"{d}/ not in .gitignore")
    lines = gi.read_text().splitlines() if gi.exists() else []
    if not any(l.strip() in (".env", "/.env", ".env*") for l in lines):
        if fix:
            append_gitignore(gi, baton_block(ENV_HEADER), created)
            rep.fixed("env files added to .gitignore")
        else:
            rep.fail("env files (.env) not in .gitignore")
    else:
        rep.ok("env files are gitignored")
    wt = worktree_folder(root)
    if not wt.exists():
        if fix:
            wt.mkdir(parents=True, exist_ok=True)
            rep.fixed(f"worktree folder created: {wt}")
        else:
            rep.warn(f"worktree folder missing: {wt}")
    else:
        rep.ok(f"worktree folder: {wt}")


def standards_rules(path: Path) -> list[str]:
    """Rule lines in CODING_STANDARDS.md: bullets outside comments."""
    text = re.sub(r"<!--.*?-->", "", path.read_text(), flags=re.S) if path.exists() else ""
    return [l for l in text.splitlines() if re.match(r"^\s*[-*]\s+\S", l)]


def check_small_fixes(root: Path, rep: Report):
    """Quick tickets land on the standing Small fixes spec's branch; setup files it with `ticket.py small-fixes`."""
    pj = root / "docs/agents/project.json"
    cfg = json.loads(pj.read_text()) if pj.exists() else {}
    if isinstance(cfg.get("small_fixes_spec"), int):
        n = cfg["small_fixes_spec"]
        code, heads = run(["git", "ls-remote", "--heads", "origin", f"spec/{n}-*"], cwd=root)
        if code == 0 and not heads.strip():
            rep.fail(f"Small fixes spec #{n} has no integration branch on origin, so quick tickets fall back to main: "
                     "run `python3 tools/agents/ticket.py small-fixes` (as the orchestrator) to create it")
        else:
            rep.ok(f"Small fixes spec is #{n}")
    else:
        rep.warn("small_fixes_spec not set: run `python3 tools/agents/ticket.py small-fixes` (as the orchestrator) "
                 "to file the standing Small fixes spec and its branch, then commit project.json")


def opencode_recorded(root: Path) -> bool:
    """Has the Harness locations section of project.md got an `OpenCode:` entry (or "OpenCode: not used")?"""
    f = root / "docs/agents/project.md"
    if not f.exists():
        return False
    text = re.sub(r"<!--.*?-->", "", f.read_text(), flags=re.S)
    m = re.search(r"^##\s+Harness locations\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    return bool(m and re.search(r"^\s*(?:[-*]\s*)?OpenCode\s*:\s*\S", m.group(1), re.M | re.I))


def opencode_glob(pattern: str, text: str) -> bool:
    """OpenCode's `*`: any characters, `/` included; a pattern ending in ` *` also matches the bare command."""
    rx = lambda s: "".join(".*" if c == "*" else re.escape(c) for c in s)
    if pattern.endswith(" *"):
        return re.fullmatch(rx(pattern[:-2]) + "(?: .*)?", text, re.S) is not None
    return re.fullmatch(rx(pattern), text, re.S) is not None


def opencode_effect(rules: list[dict], command: str, default: str = "ask", action: str = "shell") -> str:
    """OpenCode's effect for a shell command (or another `action`): `*` matches anything (`/` too), a pattern
    ending in ` *` also matches the bare command, the last matching rule wins, and no match asks."""
    effect = default
    for p in rules:
        if opencode_glob(str(p.get("action", "")), action) and opencode_glob(str(p.get("resource", "")), command):
            effect = str(p.get("effect", "ask"))
    return effect


SETUP_SAMPLES = ["python3 tools/agents/setup.py sync --master /x", "python3 /home/u/.agents/skills/bt-setup/home.py",
                 'python3 "/home/u/.agents/skills/bt-setup/home.py"']


OPENCODE_SHARED = [Path("/etc/opencode/opencode.json"), Path("/etc/opencode/opencode.jsonc")]

CHECK_SAMPLE = "python3 tools/agents/setup.py check --quick"
GH_SAMPLE = "gh issue view 1"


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
        rep.warn('opencode.json "permissions" do not allow `gh` reads, so agents can\'t see tickets or PRs: add '
                 '{"action": "shell", "resource": "gh *", "effect": "allow"} after the broad deny, in a setup PR '
                 "(the gh guard on PATH still refuses every gh write the contract doesn't allow; harnesses/opencode.md, Permission allowlist)")


def check_opencode_shell_bypass(root: Path, rep: Report, shared: list[Path] | None = None):
    """A project that allowlists OpenCode's shell must also deny Serena's tools, whose shell bypasses that list.
    Serena may come from the managed or global config, so those are read too."""
    proj = root / "opencode.json"
    rules = opencode_allowlist(root)
    if rules is None:
        return
    if any(opencode_effect(rules, c) == "deny" for c in SETUP_SAMPLES):
        rep.warn('opencode.json "permissions" deny setup\'s commands, so the owner can\'t approve an update: add '
                 '{"action": "shell", "resource": "python3 tools/agents/setup.py *", "effect": "ask"} and '
                 '{"action": "shell", "resource": "python3 *bt-setup/home.py*", "effect": "ask"} after the broad deny, '
                 "before the setup.py check allow, in a setup PR (harnesses/opencode.md, Permission allowlist)")
    elif opencode_effect(rules, CHECK_SAMPLE, "") in ("deny", "ask"):
        rep.warn('opencode.json "permissions" do not allow `setup.py check` (a headless run rejects an ask): put the '
                 '{"action": "shell", "resource": "python3 tools/agents/setup.py check *", "effect": "allow"} rule '
                 "after the setup.py * ask rule, in a setup PR (harnesses/opencode.md, Permission allowlist)")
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
                 "(harnesses/opencode.md, Serena), in a setup PR")


def opencode_allows_any(rules: list[dict], action: str) -> bool:
    """Does any rule allow `action` for some resource, not only for `*`? A narrower allow (`execute` for one
    resource) still lets the tool run, so a later deny of `*` is the only thing that cancels it."""
    allowed = False
    for p in rules:
        if opencode_glob(str(p.get("action", "")), action):
            if str(p.get("resource", "")) == "*":
                allowed = p.get("effect") == "allow"
            elif p.get("effect") == "allow":
                allowed = True
    return allowed


def opencode_relay_sessions(root: Path) -> bool:
    """Can `relay.py` start an OpenCode session that works in a worktree: the implementer's harness is OpenCode, or
    it isn't recorded (an opencode.json is all there is to go on)? Another recorded harness has no use for the rule."""
    impl = (roles_config(root).get("implementer") or {})
    harness = str(impl.get("harness") or "") if isinstance(impl, dict) else ""
    return not harness or harness.lower().replace(" ", "") == "opencode"


def check_opencode_permissions(root: Path, rep: Report):
    """OpenCode projects deny by default: the first permission rule is the `*`/`*` deny, `execute` (Code Mode)
    and `automation*` are never allowed, and the worktree folder is allowed as an external directory (a relay
    implementer starts in the main checkout and works in a worktree outside it)."""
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
        rep.warn('opencode.json "permissions" must start with {"action": "*", "resource": "*", "effect": "deny"}, then '
                 "allow only what the roles need, in a setup PR (harnesses/opencode.md, Permission allowlist)")
    for tool in ("execute", "automation"):
        if opencode_allows_any(rules, tool):
            rep.warn(f'opencode.json "permissions" allow `{tool}` (Code Mode reaches tools the list never sees): '
                     "remove that rule in a setup PR (harnesses/opencode.md, Permission allowlist)")
    if first_is_deny and opencode_relay_sessions(root):
        wt = worktree_folder(root)
        if any(opencode_effect(rules, p, "", "external_directory") != "allow" for p in (str(wt), f"{wt}/Baton-probe")):
            rep.warn(f"opencode.json \"permissions\" don't allow the worktree folder, so a relay-launched implementer "
                     f"(it starts in the main checkout and makes its worktree after `claim`) can't use its worktree: add "
                     f'{{"action": "external_directory", "resource": "{wt}", "effect": "allow"}} and '
                     f'{{"action": "external_directory", "resource": "{wt}/**", "effect": "allow"}} '
                     "after the deny in a setup PR (harnesses/opencode.md, Worktrees)")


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
        rep.fail("git hooks not enabled; run setup.py check --fix")


GUARD_DIR = "tools/agents/guard"
LOCAL_SETTINGS = ".claude/settings.local.json"
ENV_HEADER = f"# Env files hold secrets {TAG}"
LOCAL_HEADER = f"# Machine-local Claude Code settings {TAG}"
# Every .gitignore block Baton writes (any version since 2.1): its header comment and exactly the lines under it. The
# writer and uninstall both read this, so what is written is what is removed.
BLOCKS = {**{f"# {why}": [f"{d}/"] for d, why in IGNORED_DIRS.items()},
          ENV_HEADER: [".env", ".env.*", *(f"!{n}" for n in sorted(ENV_OK))], LOCAL_HEADER: [LOCAL_SETTINGS]}


def baton_block(header: str) -> str:
    return "".join(f"{l}\n" for l in [header, *BLOCKS[header]])


def is_guard_shim(path: str | None) -> bool:
    """Is this resolved `gh` Baton's guard shim (tools/agents/guard/gh in any checkout)?"""
    return bool(path) and Path(path).resolve().parts[-4:] == tuple(GUARD_DIR.split("/")) + ("gh",)


def is_git_guard_shim(path: str | None) -> bool:
    """Is this resolved `git` Baton's guard shim (tools/agents/guard/git in any checkout)?"""
    return bool(path) and Path(path).resolve().parts[-4:] == tuple(GUARD_DIR.split("/")) + ("git",)


def guard_seen(root: Path, route: str) -> bool:
    """Did the guard run by `route` ("hook" or "path") in this repo? The marker is an empty file in
    the git common dir, written by guard/gh and guard/git (keep the name in sync: a test checks)."""
    code, common = run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root)
    return code == 0 and (Path(common) / f"baton-guard-seen-{route}").exists()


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
        lines = gi.read_text().splitlines() if gi.exists() else []
        if LOCAL_SETTINGS not in lines:
            append_gitignore(gi, baton_block(LOCAL_HEADER), created)
        rep.fixed(f"{LOCAL_SETTINGS}: env.PATH starts with the gh/git guard (restart Claude Code to apply)")


def check_guard(root: Path, rep: Report, harness: str | None, fix: bool):
    """The gh and git guards are detected, not assumed: OK if each tool on this PATH is its shim (any
    harness), else OK if Claude Code's PreToolUse hook has left its marker, else WARN/Fail with the way to
    put the shim folder on PATH."""
    which = shutil.which("gh")
    guard = (root / GUARD_DIR / "gh").resolve()
    if fix:
        ensure_claude_path(root, rep, fix=True)
    if is_guard_shim(which):
        rep.ok(f"gh guard is first on PATH in this shell (gh is {which})")
    elif harness and harness != "Claude Code":
        rep.fail(f"{harness}: gh guard not first on PATH (gh is {which}); put {guard.parent} first "
                 "and record how in docs/agents/project.md")
    elif guard_seen(root, "hook"):
        rep.ok("gh guard: the Claude Code PreToolUse hook has run in this repo")
    elif local_path_set(root):
        rep.warn(f"gh guard not active in this session yet: {LOCAL_SETTINGS} puts it first on PATH, but gh is "
                 f"{which} here. Restart Claude Code from this project (the setting is read at launch)")
    else:
        rep.warn(f"gh guard not seen (gh is {which}; no PreToolUse hook run recorded), possibly because hooks "
                 f"are blocked by policy. Put the shim first on PATH: for Claude Code (CLI and VS Code "
                 f"extension) run `python3 tools/agents/setup.py check --fix`, which sets env.PATH in "
                 f"{LOCAL_SETTINGS}, then restart it; or start the CLI with "
                 f"`PATH=\"{guard.parent}:$PATH\" claude`. Other harnesses: put {guard.parent} first on "
                 "their PATH and record how in docs/agents/project.md")
    git_which = shutil.which("git")
    git_guard = (root / GUARD_DIR / "git").resolve()
    if is_git_guard_shim(git_which):
        rep.ok(f"git guard is first on PATH in this shell (git is {git_which})")
    elif harness and harness != "Claude Code":
        rep.fail(f"{harness}: git guard not first on PATH (git is {git_which}); put {git_guard.parent} first "
                 "and record how in docs/agents/project.md")
    elif guard_seen(root, "hook"):
        rep.ok("git guard: the Claude Code PreToolUse hook has run in this repo")
    elif local_path_set(root):
        rep.warn(f"git guard not active in this session yet: {LOCAL_SETTINGS} puts it first on PATH, but git is "
                 f"{git_which} here. Restart Claude Code from this project (the setting is read at launch)")
    else:
        rep.warn(f"git guard not seen (git is {git_which}; no PreToolUse hook run recorded), possibly because hooks "
                 f"are blocked by policy. Put the shim first on PATH: for Claude Code (CLI and VS Code "
                 f"extension) run `python3 tools/agents/setup.py check --fix`, which sets env.PATH in "
                 f"{LOCAL_SETTINGS}, then restart it; or start the CLI with "
                 f"`PATH=\"{git_guard.parent}:$PATH\" claude`. Other harnesses: put {git_guard.parent} first on "
                 "their PATH and record how in docs/agents/project.md")


# --------------------------------------------------------------------------
# stronger gh checks, harness commands, extras (contract 5.0)
# --------------------------------------------------------------------------

WRITE_PERMS = {"WRITE", "MAINTAIN", "ADMIN"}
DRY_RUN_REF = "refs/heads/baton-setup-dry-run"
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
# The method never depends on an extra, and no skill may require one. The design's table has no line for
# Playwright; its line below is the agreed rule (browser to explore, tests for proof) phrased as a trigger.
EXTRAS = {
    "RTK": {"roles": ["implementer"], "mcp": False, "binary": ["rtk", "--version"], "tool": None,
            "lines": [(["implementer"], "")]},
    "Serena": {"roles": ["implementer", "reviewer"], "mcp": True, "binary": ["serena", "--help"],
               "tool": "get_current_config",
               "lines": [(["implementer", "reviewer"],
                          "Activate the project in Serena and use it for symbol search and edits.")]},
    "Context7": {"roles": ["orchestrator", "implementer"], "mcp": True, "binary": None, "tool": "resolve-library-id",
                 "lines": [(["orchestrator"],
                            "When a spec or research note names a library or API, check the current version's docs "
                            "with Context7 before writing it down (bt-to-spec, bt-research)."),
                           (["implementer"],
                            "Before calling a library API not already used the same way in this codebase, or when an "
                            "error suggests the API changed or doesn't exist, look it up in Context7.")]},
    "DeepWiki": {"roles": ["orchestrator"], "mcp": True, "binary": None, "tool": "read_wiki_structure",
                 "lines": [(["orchestrator"],
                            "When researching or comparing an external library or project, ask DeepWiki before "
                            "reading its source.")]},
    "Playwright": {"roles": ["implementer", "reviewer"], "mcp": True, "binary": None, "tool": "browser_navigate",
                   "lines": [(["implementer", "reviewer"],
                              "When checking a web or UI change, use the browser to explore and debug; proof is a "
                              "Playwright test in the verify command, and a manual click-through is never evidence.")]},
}


def _gh_json(root: Path, args: list[str]):
    code, text = run(args, cwd=root)
    if code != 0:
        return None, text
    try:
        return json.loads(text), text
    except ValueError:
        return text, text


def gh_repo_checks(root: Path) -> dict[str, tuple[str, str]]:
    """Name -> (status, detail), status "ok", "fail" or "skip". Reads only: viewerPermission is WRITE,
    MAINTAIN or ADMIN; issues enabled; labels can be created (the API's `permissions.push`, not an actual
    create); `git push --dry-run` works."""
    out: dict[str, tuple[str, str]] = {}
    info, raw = _gh_json(root, ["gh", "repo", "view", "--json", "nameWithOwner,viewerPermission,hasIssuesEnabled"])
    if not isinstance(info, dict):
        why = f"gh repo view failed: {raw[:120]}"
        for k in ("viewer_permission", "issues_enabled", "labels_creatable"):
            out[k] = ("fail", why)
    else:
        perm = info.get("viewerPermission")
        out["viewer_permission"] = (("ok" if perm in WRITE_PERMS else "fail"),
                                    f"viewerPermission is {perm} (needs WRITE, MAINTAIN or ADMIN)")
        enabled = info.get("hasIssuesEnabled") is True
        out["issues_enabled"] = (("ok" if enabled else "fail"), "issues are " + ("enabled" if enabled else "not enabled"))
        code, push = run(["gh", "api", f"repos/{info.get('nameWithOwner', '')}", "--jq", ".permissions.push"], cwd=root)
        out["labels_creatable"] = (("ok" if code == 0 and push.strip() == "true" else "fail"),
                                   "label creation needs push permission: " + (push.strip()[:80] or "no answer"))
    code, _ = run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=root)
    if code != 0:
        out["push_dry_run"] = ("skip", "no commit yet, so `git push --dry-run` can't run")
    else:
        code, text = run(["git", "push", "--dry-run", "origin", f"HEAD:{DRY_RUN_REF}"], cwd=root)
        out["push_dry_run"] = (("ok" if code == 0 else "fail"), f"git push --dry-run: {text[:120]}" if code else "works")
    return out


GH_CHECK_TEXT = {"viewer_permission": "gh viewer has write permission", "issues_enabled": "issues are enabled",
                 "labels_creatable": "labels can be created", "push_dry_run": "git push --dry-run works"}


def report_gh_checks(rep: Report, results: dict[str, tuple[str, str]]):
    for name, (status, detail) in results.items():
        text = GH_CHECK_TEXT.get(name, name)
        if status == "ok":
            rep.ok(text)
        elif status == "skip":
            rep.warn(f"{text}: skipped ({detail})")
        else:
            rep.fail(f"{text}: {detail}")


def harness_commands(root: Path) -> dict:
    pj = root / "docs/agents/project.json"
    try:
        cfg = json.loads(pj.read_text()).get("harness_commands") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


def roles_config(root: Path) -> dict:
    pj = root / "docs/agents/project.json"
    try:
        cfg = json.loads(pj.read_text()).get("roles") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


def roles_line(root: Path) -> str:
    """The one line every session sees: which models are in use, and at what effort."""
    roles = roles_config(root)
    parts = [f"{name} {r.get('model', '?')} (effort {r.get('effort', '?')}, {r.get('harness', '?')})"
             for name in ROLE_NAMES if isinstance(r := roles.get(name), dict)]
    return "[agents] Roles: " + ("; ".join(parts) if parts else "not set; run the setup session")


def check_roles(root: Path, rep: Report):
    """Warn about an unusable role table: it is the owner's record of which models run Baton."""
    roles, cmds = roles_config(root), harness_commands(root)
    for name in ROLE_NAMES:
        role = roles.get(name)
        if role is None:
            continue
        if not isinstance(role, dict):
            rep.warn(f"roles.{name} must be an object with model and effort")
            continue
        for field in ("model", "effort"):
            if not role.get(field):
                rep.warn(f"roles.{name} needs {field} (set it in docs/agents/project.json)")
        args = role.get("model_args")
        if args is not None and (not isinstance(args, list) or not all(isinstance(x, str) for x in args)):
            rep.warn(f"roles.{name}.model_args must be a list of strings")
        if name == "implementer" and role.get("hard") is not None:
            hard = role["hard"]
            if not isinstance(hard, dict):
                rep.warn("roles.implementer.hard must be an object with model and effort")
            else:
                for field in ("model", "effort"):
                    if not hard.get(field):
                        rep.warn(f"roles.implementer.hard needs {field}")
                hargs = hard.get("model_args")
                if hargs is not None and (not isinstance(hargs, list) or not all(isinstance(x, str) for x in hargs)):
                    rep.warn("roles.implementer.hard.model_args must be a list of strings")
        agent_file = role.get("agent_file")
        if agent_file and not (root / agent_file).exists():
            rep.warn(f"roles.{name}.agent_file '{agent_file}' doesn't exist")
    check_reviewer_harness(root, rep, roles, cmds)
    impl = roles.get("implementer") or {}
    if not isinstance(impl, dict):
        return
    harness = impl.get("harness") or ""
    # A shared harness is no excuse: the relay still needs its own headless command.
    if cmds and harness not in cmds:
        rep.warn(f"roles.implementer.harness '{harness}' isn't a key of harness_commands; add one, "
                 "since the relay needs a headless command for it")


def check_reviewer_harness(root: Path, rep: Report, roles: dict, cmds: dict):
    """A reviewer on another harness than the orchestrator's runs as a headless run (`relay.py review`): it
    needs a harness_commands entry and a passing reviewer smoke line."""
    orch, rev = roles.get("orchestrator"), roles.get("reviewer")
    if not isinstance(orch, dict) or not isinstance(rev, dict):
        return
    harness = str(rev.get("harness") or "")
    if not harness or harness.lower() == str(orch.get("harness") or "").lower():
        return
    if not any(k.lower() == harness.lower() for k in cmds):
        rep.fail(f"roles.reviewer.harness '{harness}' differs from the orchestrator's and has no harness_commands entry; "
                 "add one, since the orchestrator launches the reviewer there (relay.py review)")
    elif not smoke_verified(root, harness, "reviewer"):
        rep.fail(f"roles.reviewer.harness '{harness}' differs from the orchestrator's and has no passing reviewer smoke "
                 f'line: run `python3 tools/agents/setup.py smoke --harness "{harness}" --role reviewer`')


def newest_match(pattern: str) -> str:
    """A binary path with a glob (`~/.vscode-server/extensions/anthropic.claude-code-*/.../claude`) → the
    match with the highest version, comparing digit runs as numbers (2.1.330 beats 2.1.99). No glob, or no
    match: the pattern unchanged, so the caller's "not found" names it. Versioned extension folders change
    on every update, so a pinned path breaks; a glob keeps working."""
    if not any(ch in pattern for ch in "*?["):
        return pattern
    key = lambda p: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", p)]
    matches = sorted(glob.glob(os.path.expanduser(pattern)), key=key)
    return matches[-1] if matches else pattern


def command_words(template) -> list[str]:
    """The words of a harness_commands entry: a list, or a string split like a shell line. One rule for
    relay.py and the smoke test: it must carry a `{prompt}` or `{prompt_file}` placeholder (ValueError says why).
    The first word may be a glob; it resolves to the newest match (`newest_match`)."""
    words = list(template) if isinstance(template, list) else (shlex.split(template) if isinstance(template, str) else [])
    if not words or not all(isinstance(w, str) for w in words):
        raise ValueError("must be a command string, or a non-empty list of strings")
    if not any("{prompt}" in w or "{prompt_file}" in w for w in words):
        raise ValueError("needs a {prompt} or {prompt_file} placeholder")
    return [newest_match(words[0]), *words[1:]]


def build_command(template, prompt: str, prompt_file: str = "", model_args: list[str] | None = None,
                  role: str = "implementer") -> list[str]:
    """argv from a harness_commands entry: `{prompt}`, `{prompt_file}` and `{role}` (the role whose agent file
    the harness loads) are replaced inside each word, and a whole `{model_args}` word expands to the role's argv
    words (possibly none)."""
    argv = []
    for w in command_words(template):
        if w == "{model_args}":
            argv.extend(model_args or [])
        else:
            argv.append(w.replace("{prompt_file}", prompt_file).replace("{role}", role).replace("{prompt}", prompt))
    return argv


def check_harness_commands(root: Path, rep: Report):
    """Each harness's headless binary resolves (Claude Code installed only as the VS Code extension has no
    `claude` on PATH: record the bundled binary's path, or install the CLI)."""
    for name, tpl in harness_commands(root).items():
        try:
            words = command_words(tpl)
        except ValueError as e:
            rep.fail(f"harness_commands[{name}] {e}")
            continue
        if shutil.which(words[0]):
            rep.ok(f"{name}: headless binary {words[0]} resolves")
        else:
            rep.fail(f"{name}: headless binary {words[0]} not found. For Claude Code installed only as the VS Code "
                     "extension, put the bundled binary's path in harness_commands with `*` for the version folder "
                     "(see harnesses/claude-code.md) or install the CLI")
            continue
        if name.lower().replace(" ", "") == "opencode" and "--agent" not in words:
            rep.warn(f"{name}: the headless command has no `--agent {{role}}`, so `opencode run` starts the built-in build "
                     "agent and .opencode/agents/<role>.md never loads (harnesses/opencode.md, Headless command)")
        raw = tpl[0] if isinstance(tpl, list) else shlex.split(tpl)[0]
        if re.search(r"[-/]\d+\.\d+\.\d+[-/]", raw) and not any(ch in raw for ch in "*?["):
            rep.warn(f"{name}: {raw} pins a versioned folder, which an update removes; put `*` for the version")


def parse_extras(text: str) -> list[dict]:
    """The Extras section of project.md: `- <Extra> [role, role]: <line>` (a line of "none" or empty means the
    extra has no session-start line). Comments don't count."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    m = re.search(r"^##\s+Extras\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    out = []
    for l in (m.group(1).splitlines() if m else []):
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


def chosen_extras(root: Path) -> dict:
    pj = root / "docs/agents/project.json"
    try:
        ex = json.loads(pj.read_text()).get("extras") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    return ex if isinstance(ex, dict) else {}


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


def set_section(text: str, heading: str, body: str, before: str = "Project-specific rules") -> str:
    """Replace the body of `## heading` (keeping its comments), or add the section before `## before`."""
    m = re.search(rf"^##\s+{re.escape(heading)}\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    if m:
        comments = "".join(c + "\n\n" for c in re.findall(r"<!--.*?-->", m.group(1), flags=re.S))
        new = f"## {heading}\n\n{comments}" + (body.strip() + "\n\n" if body.strip() else "")
        return text[:m.start()] + new + text[m.end():]
    block = f"## {heading}\n\n" + (body.strip() + "\n\n" if body.strip() else "")
    i = re.search(rf"^##\s+{re.escape(before)}\s*$", text, re.M)
    return text[:i.start()] + block + text[i.start():] if i else text.rstrip("\n") + "\n\n" + block


def opencode_used(root: Path) -> bool:
    """Does this project use OpenCode: an opencode.json, or a role or headless command on it?"""
    named = [str(r.get("harness", "")) for r in roles_config(root).values() if isinstance(r, dict)] + list(harness_commands(root))
    return (root / "opencode.json").exists() or any(n.lower().replace(" ", "") == "opencode" for n in named)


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
        return 0
    if a.name not in EXTRAS:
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


# --------------------------------------------------------------------------
# CI: a remote verify run on every PR (contract 6.3)
# --------------------------------------------------------------------------

VERIFY_WORKFLOW = ".github/workflows/verify.yml"
VERIFY_EXAMPLE = VERIFY_WORKFLOW + ".example"


def ci_indent(text: str, spaces: int) -> str:
    """Indent a block so a --setup-step or the verify command is valid YAML under its parent key."""
    pad = " " * spaces
    return "\n".join(pad + line if line.strip() else line for line in text.splitlines())


def normalise_step(step: str) -> str:
    """A --setup-step as a list item at column 0, its other lines kept relative to it: the first line
    may be bare or indented, the rest indented as in the workflow or relative to `- `."""
    if "\t" in step:
        sys.exit("--setup-step can't contain tabs; indent with spaces")
    lines = step.strip("\n").splitlines()
    if not lines or not lines[0].strip().startswith("- "):
        sys.exit("--setup-step must be one step starting with `- uses:` or `- name:`")
    first, rest = lines[0].strip(), [l.rstrip() for l in lines[1:]]
    body = [l for l in rest if l.strip()]
    indents = [len(l) - len(l.lstrip()) for l in body]
    lead = len(lines[0]) - len(lines[0].lstrip())
    keys = [i for l, i in zip(body, indents) if not l.strip().startswith("- ")]
    if any(l.strip().startswith("- ") and (i <= lead or (keys and i < min(keys))) for l, i in zip(body, indents)):
        sys.exit("--setup-step must be one step starting with `- uses:` or `- name:`; pass each step in its own --setup-step")
    if indents and lead:
        shift = lead                                  # the whole step was indented: remove that
    elif indents and 2 not in indents and not re.search(r"[|>][-+0-9]*$", first):
        shift = min(indents) - 2                      # a bare first line over lines indented as in the workflow
    else:
        shift = 0
    if indents and min(indents) < shift + 2:
        sys.exit("--setup-step lines after the first must be indented under it (by at least 2 spaces)")
    rest = [l[shift:] for l in rest]
    return "\n".join([first] + rest)


def workflow_problems(text: str) -> list[str]:
    """Structural checks on the written workflow (no YAML parser here): steps sit at one depth under
    `steps:`, their lines are deeper, and a `run: |` body is more indented than `run:`."""
    rows = [(i, len(l) - len(l.lstrip()), l.strip()) for i, l in enumerate(text.splitlines(), 1)
            if l.strip() and not l.strip().startswith("#")]
    at = next((k for k, (_, _, t) in enumerate(rows) if t == "steps:"), None)
    if at is None:
        return ["no `steps:` in the workflow"]
    out, depth, steps = [], rows[at][1] + 2, rows[at + 1:]
    for k, (n, ind, t) in enumerate(steps):
        if ind == depth and not t.startswith("- "):
            out.append(f"line {n}: a step line at depth {depth} must start with `- `")
        elif depth < ind < depth + 2:
            out.append(f"line {n}: indented {ind}, between the step marker and its keys")
        elif ind < depth:
            out.append(f"line {n}: leaves the steps list")
        if re.match(r"(- )?run:\s*[|>][-+]?$", t):
            key = ind + (2 if t.startswith("- ") else 0)
            if k + 1 >= len(steps) or steps[k + 1][1] <= key:
                out.append(f"line {n}: the `run:` block's body must be indented more than `run:`")
    return out


def cmd_ci(a, root: Path | None = None) -> int:
    """Write the verify workflow from the template, recording the setup steps in project.json."""
    if not a.write:
        sys.exit("use `python3 tools/agents/setup.py ci --write` to write the verify workflow")
    root = root or find_project_root(getattr(a, "project", None))
    src = root / VERIFY_EXAMPLE
    if not src.exists():
        sys.exit(f"{VERIFY_EXAMPLE} missing; run `python3 tools/agents/setup.py sync`")
    pj = root / "docs/agents/project.json"
    cfg = json.loads(pj.read_text())
    verify = (a.verify or cfg.get("verify_command") or "").strip()
    if not verify:
        sys.exit("set verify_command in docs/agents/project.json; `ci --write` needs it (or pass --verify)")
    steps = [normalise_step(st) for st in (a.setup_step or [])]
    text = src.read_text()
    setup_yaml = ci_indent("\n".join(steps), 6) if steps else "      # No language setup steps; add them with --setup-step and re-run."
    text = text.replace("{{SETUP_STEPS}}", setup_yaml).replace("{{VERIFY}}", ci_indent(verify, 10))
    problems = workflow_problems(text)
    if problems:
        sys.exit("not writing the workflow, it wouldn't be valid YAML: " + "; ".join(problems[:3]))
    dst = root / VERIFY_WORKFLOW
    rel = os.path.relpath(dst, root).replace(os.sep, "/")
    mpath = root / MANIFEST
    man = json.loads(mpath.read_text()) if mpath.exists() else None
    recorded = (man or {}).get("created", {}).get("files", {}).get(rel, {}).get("after")
    if dst.exists() and dst.read_bytes() != text.encode() and sha(dst) != recorded:
        sys.exit(f"{VERIFY_WORKFLOW} already exists with different content; merge or remove it first, then re-run ci --write")
    overwrote = dst.exists() and dst.read_bytes() != text.encode()
    made = not dst.exists() or overwrote             # ours to track: made now, or Baton's unchanged copy we updated
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text)
    if made and mpath.exists():                              # no manifest: nothing tracked to record in
        created = man.setdefault("created", {})
        created.setdefault("files", {})[rel] = {"after": sha(dst)}
        mpath.write_text(json.dumps(man, indent=2) + "\n")
    cfg["ci_setup_steps"] = steps
    pj.write_text(json.dumps(cfg, indent=2) + "\n")
    print(f"Wrote {VERIFY_WORKFLOW} with {len(steps)} setup step(s); commit it and push so PRs get a verify run.")
    return 0


def mcp_servers_in(root: Path, harness: str) -> set[str] | None:
    """Lower-cased names of the MCP servers enabled in the project-scope config of `harness`, or None if
    that harness's config location isn't known here."""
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


def check_extras(root: Path, rep: Report):
    """Chosen extras are listed in project.md Extras; Context7's key variable is set (never its value)."""
    chosen = chosen_extras(root)
    md = root / "docs/agents/project.md"
    listed = {e["name"] for e in parse_extras(md.read_text() if md.exists() else "")}
    for name in chosen:
        if name not in EXTRAS:
            rep.warn(f"project.json extras names {name}, which this contract doesn't know")
        elif name not in listed:
            rep.warn(f"extra {name} is enabled in project.json but missing from project.md Extras "
                     f"(run `setup.py extras enable {name}`)")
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


# --------------------------------------------------------------------------
# smoke test
# --------------------------------------------------------------------------

PROBE_NAMES = ["guard_on_path", "gh_read", "guarded_write_refused", "signature_set",
               "viewer_permission", "issues_enabled", "labels_creatable", "push_dry_run",
               "git_guard_on_path", "git_write_refused"]


def probe_results(root: Path, expect_sig: str = "") -> dict[str, tuple[str, str]]:
    """Run inside a harness's shell by `check --probe`: everything the smoke test needs from there. Writes
    nothing to GitHub: each guarded write is only tried when its tool is the guard, which refuses it first."""
    out: dict[str, tuple[str, str]] = {}
    which = shutil.which("gh")
    guard = is_guard_shim(which)
    out["guard_on_path"] = (("ok" if guard else "fail"), f"gh resolves to {which}")
    code, text = run(["gh", "repo", "view", "--json", "nameWithOwner"], cwd=root)
    out["gh_read"] = (("ok" if code == 0 and "nameWithOwner" in text else "fail"),
                      "gh read reached the repo" if code == 0 else f"gh read failed: {text[:100]}")
    if guard:
        code, text = run(["gh", "issue", "close", "999999999"], cwd=root)   # no such issue; refused anyway
        refused = code != 0 and "gh guard: refused" in text
        out["guarded_write_refused"] = (("ok" if refused else "fail"), "the guard refused a write" if refused
                                        else f"a guarded write was not refused by the guard: {text[:100]}")
    else:
        out["guarded_write_refused"] = ("fail", "not tried: gh is not the guard here")
    git_which = shutil.which("git")
    git_guard = is_git_guard_shim(git_which)
    out["git_guard_on_path"] = (("ok" if git_guard else "fail"), f"git resolves to {git_which}")
    if git_guard:
        code, text = run(["git", "commit", "--no-verify"], cwd=root)
        refused = code != 0 and "git guard: refused" in text
        out["git_write_refused"] = (("ok" if refused else "fail"), "the git guard refused a skipped hook" if refused
                                    else f"a git commit --no-verify was not refused by the guard: {text[:100]}")
    else:
        out["git_write_refused"] = ("fail", "not tried: git is not the guard here")
    sig = os.environ.get("AGENT_SIGNATURE", "")
    good = bool(sig) and (not expect_sig or sig == expect_sig)
    out["signature_set"] = (("ok" if good else "fail"),
                            "AGENT_SIGNATURE is set" if good else "AGENT_SIGNATURE is " + ("different" if sig else "not set"))
    out.update(gh_repo_checks(root))
    return out


def cmd_probe(a, root: Path) -> int:
    res = probe_results(root, a.expect_signature or "")
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(res, indent=2) + "\n")
    rep = Report()
    for name, (status, detail) in res.items():
        (rep.ok if status == "ok" else rep.fail)(f"{name}: {detail}")
    rep.print("Harness probe")
    return 1 if rep.failed else 0


def last_line(text: str) -> str:
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    return lines[-1] if lines else ""


def smoke_prompt(root: Path, harness: str, sig: str, workdir: Path, verify: str, extras: list[str], tool_url: str = "") -> str:
    probe = f"python3 tools/agents/setup.py check --probe --expect-signature {shlex.quote(sig)} --out {shlex.quote(str(workdir / 'probe.json'))}"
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
        steps.append(f"{n}. Run exactly: {verify}   Then print one line, `SMOKE-VERIFY: ` followed by the last "
                     "line of its output, copied verbatim.")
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
    """The enabled extras that apply to `role` (project.json extras: name -> roles); an extra with no role list
    applies to every role."""
    return {name: roles for name, roles in chosen_extras(root).items()
            if not isinstance(roles, list) or not roles or role in roles}


def smoke_extras(root: Path, harness: str, output: str, verify_tail: str, verify: str,
                 role: str = "implementer") -> dict[str, tuple[str, str]]:
    """Check each enabled extra that applies to `role`, even if it was already installed: its binary or tool
    call, its project-scope config, and (RTK) that the verify command's evidence is unfiltered."""
    res: dict[str, tuple[str, str]] = {}
    servers = None
    for name in smoke_chosen(root, role):
        spec = EXTRAS.get(name)
        if not spec:
            res[f"extra {name}"] = ("fail", "unknown extra")
            continue
        if spec["binary"]:
            code, text = run(spec["binary"], cwd=root)
            res[f"extra {name} binary"] = (("ok" if code == 0 else "fail"),
                                           f"`{' '.join(spec['binary'])}` " + ("runs" if code == 0 else f"failed: {text[:80]}"))
        if spec["mcp"]:
            servers = mcp_servers_in(root, harness)
            if servers is None:
                res[f"extra {name} project config"] = ("skip", f"{harness}'s project-scope config location isn't known to setup.py")
            else:
                res[f"extra {name} project config"] = (("ok" if name.lower() in servers else "fail"),
                                                      f"{name} " + ("is" if name.lower() in servers else "is not") + " enabled in the project-scope config")
            m = re.search(rf"SMOKE-EXTRA {re.escape(name)}:\s*(.*)", output)
            ok = bool(m) and m.group(1).strip().lower().startswith("ok")
            res[f"extra {name} tool call"] = (("ok" if ok else "fail"),
                                              f"{name} tool answered" if ok else
                                              ("no SMOKE-EXTRA line" if not m else m.group(1).strip()[:100]))
        if name == "RTK":
            m = re.search(r"SMOKE-VERIFY:\s*(.*)", output)
            if not verify:
                res["extra RTK evidence"] = ("skip", "no verify_command to compare")
            elif not m:
                res["extra RTK evidence"] = ("fail", "the harness never reported the verify command's output")
            else:
                same = bool(verify_tail) and verify_tail in m.group(1)
                res["extra RTK evidence"] = (("ok" if same else "fail"),
                                             "the verify command's last line came through unfiltered" if same
                                             else "RTK changed the verify command's output: evidence must come from unfiltered output")
    return res


SMOKE_LINE = r"-\s+{harness}\s+(?:({roles})\s+)?(verified|FAILED)\b"


def smoke_lines(root: Path, harness: str) -> list[tuple[str, str, str]]:
    """(role, state, line) for each of the harness's lines in project.md's Smoke test results. A line is
    `- <Harness> <role> verified|FAILED ...`; an older one, `- <Harness> verified ...`, has no role of its own
    (role ""), and its note may say `role <name>`."""
    md = root / "docs/agents/project.md"
    try:
        text = re.sub(r"<!--.*?-->", "", md.read_text(), flags=re.S)
    except OSError:
        return []
    m = re.search(r"^##\s+Smoke test results\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    out = []
    for l in (m.group(1).splitlines() if m else []):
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


def record_smoke(root: Path, harness: str, results: dict[str, tuple[str, str]], note: str, role: str = ""):
    """Record the results in project.md's Smoke test results section, one line per harness and role. An older
    one-per-harness line is the implementer's: this role's line replaces it, never sits beside it."""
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
    plain_tail = ""
    if "RTK" in extras and verify:
        _, plain = run(["sh", "-c", verify], cwd=root)
        plain_tail = last_line(plain)
    opencode = harness.lower().replace(" ", "") == "opencode"
    hits, server = [], None
    if opencode:          # a tool that is not on the allow list must be refused: nothing may reach this server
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
        # OpenCode 2.4.5 prints the `> <agent> · <model>` header on either stream, first or after the model's text
        # (#68: first line of stderr; #72: stdout line 4), and again before each tool step, so every line of both is read.
        cleaned = [[re.sub(r"\x1b\[[0-9;]*m", "", l).strip() for l in text.splitlines()] for text in streams]
        heads = [m.group(1) for lines in cleaned for l in lines if (m := re.match(r"> (\S+) · ", l))]
        firsts = [next((l for l in lines if l), "") for lines in cleaned]
        want = role_name or "implementer"
        others = sorted(set(heads) - {want})
        loaded = bool(heads) and not others
        results["agent loaded"] = (("ok" if loaded else "fail"),
                                   f"every `> <agent> · <model>` header names the {want} agent" if loaded else
                                   f"a header names {', '.join(f'`{o}`' for o in others)}, not `{want}`" if others else
                                   f"no line of stdout or stderr is `> {want} · <model>` (put `--agent {{role}}` "
                                   f"in harness_commands); stdout: {firsts[0][:60]!r}; stderr: {firsts[1][:60]!r}")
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
    results.update(smoke_extras(root, harness, out, plain_tail, verify, role_name or "implementer"))
    rep = Report()
    for name, (status, detail) in results.items():
        {"ok": rep.ok, "skip": rep.warn}.get(status, rep.fail)(f"{name}: {detail}")
    rep.print(f"Smoke test: {harness}")
    if not a.no_record:
        note = (f"role {role_name}, model {role.get('model', '?')}, effort {role.get('effort', '?')}"
                if role_name else "")
        record_smoke(root, harness, results, note, role_name)
    return 1 if any(s == "fail" for s, _ in results.values()) else 0


# --------------------------------------------------------------------------
# survey: what this machine has, before the setup session asks anything
# --------------------------------------------------------------------------

def os_release(path: str = "/etc/os-release") -> dict:
    try:
        text = Path(path).read_text()
    except OSError:
        return {}
    return {k: v.strip().strip('"') for k, _, v in (l.partition("=") for l in text.splitlines()) if k}


def install_hint(rel: dict, packages: dict[str, str]) -> str:
    """The install line for this platform's package manager; `packages` maps manager to command."""
    ids = {rel.get("ID", "")} | set(rel.get("ID_LIKE", "").split())
    if sys.platform == "darwin":
        mgr = "brew"
    elif "alpine" in ids:
        mgr = "apk"
    elif ids & {"debian", "ubuntu"}:
        mgr = "apt"
    elif ids & {"fedora", "rhel", "centos"}:
        mgr = "dnf"
    else:
        mgr = ""
    return packages.get(mgr) or packages.get("", "see its website")


def survey_items(os_release_path: str = "/etc/os-release") -> list[tuple[str, str, str]]:
    """(status, item, detail) for every requirement; read-only, installs nothing."""
    rel = os_release(os_release_path)
    home = Path(os.path.expanduser("~"))
    which = shutil.which
    out: list[tuple[str, str, str]] = []

    def item(ok, name, found, hint):
        out.append(("OK", name, found) if ok else ("MISSING", name, hint))

    def hint(**pk):
        return "install: " + install_hint(rel, {"apk": pk.get("apk", ""), "apt": pk.get("apt", ""),
                                                "brew": pk.get("brew", ""), "dnf": pk.get("dnf", ""),
                                                "": pk.get("other", "see its website")})

    v = sys.version_info
    item(v >= (3, 9), "Python 3", f"{v.major}.{v.minor}.{v.micro}", f"found {v.major}.{v.minor}; need 3.9 or newer")
    item(which("git"), "git", which("git") or "", hint(apk="apk add git", apt="apt install git", brew="brew install git", dnf="dnf install git"))
    gh = which("gh")
    if not gh:
        out.append(("MISSING", "gh", hint(apk="apk add github-cli", apt="apt install gh", brew="brew install gh",
                                          dnf="dnf install gh")))
    else:
        r = subprocess.run([gh, "auth", "status"], capture_output=True, text=True)
        out.append(("OK", "gh", f"{gh}, logged in") if r.returncode == 0
                   else ("WARN", "gh", "installed but not logged in; install: gh auth login"))
    musl = "alpine" in {rel.get("ID", "")} | set(rel.get("ID_LIKE", "").split()) or "musl" in rel.get("ID", "")
    libc = "musl" if musl else ("n/a (macOS)" if sys.platform == "darwin" else "glibc")
    out.append(("OK", "libc", f"{libc}{' (' + rel['PRETTY_NAME'] + ')' if rel.get('PRETTY_NAME') else ''}"))

    bundled = newest_match(str(home / ".vscode-server/extensions/anthropic.claude-code-*/resources/native-binary/claude"))
    claude = which("claude") or (bundled if os.path.exists(bundled) else None)
    item(claude, "claude (Claude Code)", str(claude), "install: see https://claude.com/claude-code")
    oc = which("opencode")
    if oc:
        wrap = Path(oc).parent / "opencode-bin"
        out.append(("OK", "opencode", f"{oc}" + (f" (a wrapper; the binary is {wrap})" if wrap.exists() else "")))
    else:
        out.append(("MISSING", "opencode", "install: see https://opencode.ai (only if it is the implementer harness)"))

    item(which("rtk"), "RTK extra (rtk)", which("rtk") or "", "install: see the RTK project's README (cargo or a release binary)")
    runner = which("serena") or which("uvx") or which("uv")
    item(runner, "Serena extra (serena or uv/uvx)", runner or "", hint(apk="apk add uv", apt="pipx install uv",
                                                                       brew="brew install uv", dnf="pipx install uv",
                                                                       other="pipx install uv"))
    key = context7_key_state()
    out.append(("OK", "Context7 extra (CONTEXT7_API_KEY)", "is set") if key == "set"
               else ("WARN", "Context7 extra (CONTEXT7_API_KEY)", "set in a login shell but not in this session; "
                     "restart the session") if key == "login"
               else ("WARN", "Context7 extra (CONTEXT7_API_KEY)", "not set; works with lower limits; "
                     "set it in your shell profile (never in the repo)"))
    out.append(("OK", "DeepWiki extra", "needs nothing"))

    node, npx = which("node"), which("npx")
    item(node and npx, "Playwright extra (node and npx)", f"{node}, {npx}",
         "missing " + " and ".join(n for n, f in (("node", node), ("npx", npx)) if not f) + "; "
         + hint(apk="apk add nodejs npm", apt="apt install nodejs npm", brew="brew install node", dnf="dnf install nodejs npm"))
    system = [b for b in ("chromium", "chromium-browser") if which(b)]
    if musl:
        if system:
            out.append(("OK", "Playwright extra (browser)", f"musl: use the system {system[0]}: pass "
                        f"--executable-path {which(system[0])} --headless --no-sandbox (--no-sandbox is needed as root; "
                        "Playwright's own downloads are glibc builds; verified on Alpine with Chromium 156)"))
        else:
            out.append(("MISSING", "Playwright extra (browser)", "musl: Playwright's downloaded browsers are glibc "
                        "builds and can't run; " + hint(apk="apk add chromium", other="install chromium")))
    else:
        cache = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
        roots = [Path(cache)] if cache else [home / ".cache/ms-playwright", home / "Library/Caches/ms-playwright"]
        pw = next((str(r) for r in roots if r.is_dir() and any(r.glob("chromium*"))), None)
        chrome = next((which(b) for b in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser") if which(b)), None)
        found = pw or chrome
        item(found, "Playwright extra (browser)", f"{found}", "no Playwright browser or system Chrome; install: "
             "npx playwright install chromium")
    return out


def cmd_survey(a) -> int:
    items = survey_items(a.os_release)
    for status, name, detail in items:
        print(f"  {status:<8} {name}: {detail}")
    missing = sum(1 for s, *_ in items if s == "MISSING")
    print(f"{missing} missing, {sum(1 for s, *_ in items if s == 'WARN')} to look at. Read-only: nothing was "
          "installed. Any install is machine-wide; ask the owner before running one.")
    return 0


def find_project_root(project: str | None = None) -> Path:
    """--project's folder; else the main checkout, unless that isn't installed and the cwd's top level is
    (a worktree set up on its own, before its PR merged)."""
    if project:
        return project_top(Path(project))
    here = Path.cwd().resolve()
    code, common = run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=here)
    if code != 0:
        sys.exit("Not inside a git repo")
    main_top = Path(common).resolve().parent
    code, top = run(["git", "rev-parse", "--show-toplevel"], cwd=here)
    if code == 0 and not (main_top / MANIFEST).exists() and (Path(top) / MANIFEST).exists():
        return Path(top).resolve()
    return main_top


PROGRESS_FROM = (7, 7)   # a project set up under an older contract counts as finished: its setup had no later steps to check


def scrub(text: str) -> str:
    """Text safe to print: `https://user:token@host/x` becomes `https://host/x`."""
    return re.sub(r"(?<=://)[^/@\s]*@", "", text)


def cmd_progress(a) -> int:
    """Read-only, git only: is setup finished? Exit 0 when origin's default branch has a manifest older than 7.7 or a
    project.json with `setup_complete`; 3 otherwise (it lists origin's setup/* branches and which of them have the
    marker); 2 when any git call fails, which is never to be read as unfinished."""
    root = find_project_root(getattr(a, "project", None))

    def cant(msg: str) -> int:
        print(f"can't tell: {scrub(msg)[:300]}")
        return 2

    def git(*args: str) -> tuple[int, str]:
        return run(["git", *args], cwd=root)

    def show(ref: str, path: str) -> tuple[str, str]:
        """("ok", text) | ("missing", "") | ("error", message) for a file at a ref."""
        code, listed = git("ls-tree", "--name-only", ref, "--", path)
        if code != 0:
            return "error", listed
        if not listed.strip():
            return "missing", ""
        code, text = git("show", f"{ref}:{path}")
        return ("ok", text) if code == 0 else ("error", text)

    def complete(ref: str) -> bool | str:
        """Does project.json at ref carry setup_complete? Or an error message."""
        state, text = show(ref, "docs/agents/project.json")
        if state == "error":
            return text
        try:
            return state == "ok" and bool(json.loads(text).get("setup_complete"))
        except (ValueError, AttributeError):
            return f"project.json at {ref} isn't JSON"

    code, out = git("ls-remote", "--heads", "origin")
    if code != 0:
        return cant(f"git ls-remote origin failed: {out}")
    if not out.strip():
        print("unfinished: origin has no branches yet: make the first push to main (steps 3 and 6; run install only if this checkout has no manifest)")
        return 3
    for cmd in (("fetch", "origin"), ("remote", "set-head", "origin", "-a")):
        code, out = git(*cmd)
        if code != 0:
            return cant(f"git {' '.join(cmd[:2])} failed: {out}")
    state, text = show("origin/HEAD", MANIFEST)
    if state == "error":
        return cant(f"reading {MANIFEST} on origin: {text}")
    if state == "ok":
        try:
            ver = tuple(int(x) for x in str(json.loads(text)["contract_version"]).split("."))[:2]
        except (ValueError, KeyError, TypeError):
            return cant("the manifest on origin isn't readable")
        if ver < PROGRESS_FROM:
            print(f"finished: set up under contract {vstr(ver)}, before setup_complete existed")
            return 0
    done = complete("origin/HEAD")
    if isinstance(done, str):
        return cant(done)
    if done:
        print("finished: origin's default branch has setup_complete")
        return 0
    code, out = git("ls-remote", "--heads", "origin", "setup/*")
    if code != 0:
        return cant(f"git ls-remote origin setup/* failed: {out}")
    print("unfinished: origin's default branch doesn't have setup_complete" if state == "ok" else
          f"unfinished: origin's default branch has no {MANIFEST} yet")
    for line in out.splitlines():
        branch = line.split("\t")[-1].removeprefix("refs/heads/")
        done = complete(f"origin/{branch}")
        if isinstance(done, str):
            return cant(done)
        print(f"{branch}: " + ("setup_complete is set" if done else "no setup_complete"))
        if done:
            print(f"setup is complete on {branch}; open its PR if it has none, then get it merged")
    return 3


def agents_md_is_projects_own(root: Path) -> bool:
    """AGENTS.md exists and lacks Baton's markers (it carries both)."""
    f = root / "AGENTS.md"
    return f.exists() and not all(m in f.read_text(errors="replace") for m in AGENTS_MARKERS)


def check_agents_md(root: Path, rep: Report):
    """On an existing project install leaves the project's own AGENTS.md alone until its migration cleanup ticket
    lands, so the first sessions would read stale rules without Baton's. The full check says so; `--quick` (the
    session-start hook) doesn't warn, since a session can't act on it: print_quick adds one plain line instead."""
    if agents_md_is_projects_own(root):
        rep.warn("AGENTS.md is the project's own file, not Baton's: agents read stale rules without Baton's until "
                 "the migration cleanup ticket lands (the move listed in .work/migration.md); file or finish it")


def cmd_check(a, root: Path | None = None, writing: bool = False) -> int:
    root = root or find_project_root(getattr(a, "project", None))
    if getattr(a, "probe", False):
        return cmd_probe(a, root)
    rep = Report()
    here = Path.cwd().resolve()

    # 1. git
    code, top = run(["git", "rev-parse", "--show-toplevel"], cwd=here)
    if code == 0 and Path(top).resolve() == root:
        rep.ok("running at the repo's top level")
    elif code == 0 and Path(top).resolve().parent.parent == main_checkout(root).parent / ".worktrees":
        rep.ok(f"running in a worktree of {root.name}")
    elif code == 0 and not getattr(a, "project", None):
        rep.warn(f"running in {top}, not at {root} or its worktree folder")
    code, url = run(["git", "remote", "get-url", "origin"], cwd=root)
    if code == 0 and "github.com" in url:
        rep.ok("origin points at GitHub")
    else:
        rep.fail("no GitHub remote named origin")
    if not a.quick:
        code, _ = run(["gh", "auth", "status"], cwd=root)
        rep.ok("gh authenticated") if code == 0 else rep.fail("gh not authenticated")
        code, out = run(["gh", "repo", "view", "--json", "nameWithOwner,isPrivate"], cwd=root)
        if code == 0:
            info = json.loads(out)
            rep.ok(f"gh targets {info['nameWithOwner']} ({'private' if info['isPrivate'] else 'public'})")
        report_gh_checks(rep, gh_repo_checks(root))

    # 2. folders
    ensure_folders(root, rep, fix=a.fix)
    ensure_hooks(root, rep, fix=a.fix or a.quick)

    # 3. contract
    mpath = root / MANIFEST
    if not mpath.exists():
        rep.fail("not installed (no contract manifest); run install from the master copy")
        return finish(rep, a, root)
    man = json.loads(mpath.read_text())
    local_v = contract_version(root / CONTRACT)
    rep.ok(f"contract {vstr(local_v)} (from master {man.get('master_commit')})")
    edited = [rel for rel, h in man.get("files", {}).items()
              if (root / rel).exists() and sha(root / rel) != h]
    missing = [rel for rel in man.get("files", {}) if not (root / rel).exists()]
    for rel in edited:
        rep.warn(f"edited by hand (sync won't overwrite): {rel}")
    for rel in missing:
        rep.fail(f"contract file missing: {rel}")
    if not a.quick:
        check_agents_md(root, rep)
    master = Path(man.get("master", ""))
    master_v = contract_version(master / "template" / CONTRACT)
    if master_v and local_v and master_v > local_v:
        kind = "MAJOR (owner approval needed)" if master_v[0] > local_v[0] else "MINOR"
        rep.warn(f"master has contract {vstr(master_v)}: {kind} update; run `setup.py sync`")

    # 4. GitHub labels and workflow
    if not a.quick:
        code, out = run([sys.executable, str(root / "tools/agents/ticket.py"), "labels"]
                        + (["--apply"] if a.fix else []), cwd=root)
        if code == 0:
            if a.fix and ("missing" in out or "differs" in out):
                rep.fixed("labels synced from labels.json")
            else:
                rep.ok("labels match labels.json")
        else:
            rep.fail("labels differ from labels.json (run with --fix): " + out.replace("\n", "; "))
    if not a.quick:
        check_small_fixes(root, rep)
    wf = root / ".github/workflows/agents-contract.yml"
    rep.ok("contract workflow present") if wf.exists() else rep.fail("contract workflow missing")

    # 5. skills, resolved by path
    check_skills(root, rep, fix=a.fix or writing)
    check_tracked(root, rep, man, a.fix)

    # 6. other harness
    oc = [p for p in (root / "opencode.json", root / ".opencode", Path.home() / ".config/opencode",
                      root.parent / ".config/opencode", root.parent / ".opencode") if p.exists()]
    recorded = opencode_recorded(root)
    if recorded:
        rep.ok("OpenCode recorded in docs/agents/project.md (Harness locations)")
    elif oc:
        rep.ok("OpenCode config found: " + ", ".join(str(p) for p in oc))
    else:
        rep.warn("no OpenCode config found in the usual places (if it isn't used, record "
                 "'- OpenCode: not used' under Harness locations in docs/agents/project.md)")
    if not a.quick and not recorded:
        rep.warn("OpenCode session-start hook and guard PATH: unverified; look them up and record in docs/agents/project.md")
    check_opencode_shell_bypass(root, rep)
    check_opencode_gh_reads(root, rep)
    check_opencode_permissions(root, rep)

    # 6b. headless commands and extras (contract 5.0): the full check only, since a session at start
    # can't fix another harness's binary or an unset key
    if not a.quick:
        check_harness_commands(root, rep)
        check_extras(root, rep)

    # 6c. role table: which model and effort plays each role (setup session fills it in)
    check_roles(root, rep)

    # 7. hooks (Claude Code)
    st = root / ".claude/settings.json"
    if st.exists() and "setup.py" in st.read_text() and "SessionStart" in st.read_text():
        rep.ok("Claude Code session-start hook present")
    else:
        rep.warn("Claude Code session-start hook missing (.claude/settings.json)")

    # 8. guard: detected, not assumed
    check_guard(root, rep, a.harness, a.fix)
    if not a.quick and not recorded and not (is_guard_shim(shutil.which("gh"))
                                             and is_git_guard_shim(shutil.which("git"))):
        rep.warn("OpenCode: put tools/agents/guard first on its PATH and record how in docs/agents/project.md "
                 "(not checkable from this shell)")

    # 8b. harness-global rule files that contradict the contract
    for g in global_rule_conflicts(root):
        rep.warn(g)

    # 9. secrets: paths only, never contents
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for f in filenames:
            if (f == ".env" or f.startswith(".env.")) and f not in ENV_OK:
                found.append(Path(dirpath, f).relative_to(root).as_posix())
    if found:
        rep.warn("secret files inside the repo (keys belong in a secret store or the harness environment): "
                 + ", ".join(found))
    else:
        rep.ok("no .env files inside the repo")
    return finish(rep, a, root)


CONFLICT_PATTERNS = [
    (r"the human merges", "says the human merges; the contract has the orchestrator merge"),
    (r"merge anything", "says agents never merge; the contract has the orchestrator merge"),
    (r"\*\*Status:\*\* done \| partial \| stuck\s*\n\s*\*\*Did:", "uses the old 5-line handoff; the contract's has 10 lines"),
]
GOVERNS_LINE = ("In a repo with docs/agents/contract.md, that contract governs all GitHub work; "
                "where this file disagrees, the contract wins.")


def global_rule_conflicts(root: Path) -> list[str]:
    """Harness-global rule files on this machine that contradict the contract.
    Fixed by adding GOVERNS_LINE at the top of each (the owner's call)."""
    homes = {Path.home(), root.parent}
    files = [h / rel for h in homes for rel in (".claude/CLAUDE.md", ".config/opencode/AGENTS.md")]
    out = []
    for f in files:
        if not f.exists():
            continue
        text = f.read_text()
        if GOVERNS_LINE in text:
            continue
        hits = [why for pat, why in CONFLICT_PATTERNS if re.search(pat, text, re.I)]
        if hits:
            out.append(f"{f} {'; '.join(hits)}. Fix (owner approves): add at the top: \"{GOVERNS_LINE}\"")
    return out


class GitError(Exception):
    """git failed in a way that says nothing about whether a file is ignored."""


def _check_ignore(cwd: Path, rels: list[str], by_rules: bool, extra: list[str] = ()) -> dict[tuple[str, str, str], list[str]]:
    r = subprocess.run(["git", *extra, "check-ignore", "-v", "-z", "--stdin"] + (["--no-index"] if by_rules else []),
                       cwd=cwd, capture_output=True, text=True, input="\0".join(rels) + "\0")
    if r.returncode not in (0, 1):
        raise GitError((r.stderr or r.stdout).strip() or f"git check-ignore exited {r.returncode}")
    f = r.stdout.split("\0")
    out: dict[tuple[str, str, str], list[str]] = {}
    for src, line, pat, rel in zip(f[0::4], f[1::4], f[2::4], f[3::4]):
        if not pat.startswith("!"):                  # a "!" match re-includes the file
            out.setdefault((src, line, pat), []).append(rel)
    return out


def ignored_files(root: Path, rels: list[str], by_rules: bool = False) -> dict[tuple[str, str, str], list[str]]:
    """Files git would ignore, by the rule that does it (source, line, pattern). Tracked files count
    only with by_rules, which judges the rules alone. A git error raises GitError, never "not ignored"."""
    return _check_ignore(root, rels, by_rules) if rels else {}


def sandbox_ignored(root: Path, text: str, paths: list[str]) -> dict[str, tuple[str, str, str]]:
    """Which of `paths` would the project ignore if its root .gitignore read `text`? Asked of a temporary repo with the
    project's other ignore files (nested, info/exclude, core.excludesFile) and the same layout, so the project's own
    files are never touched. Returns path -> (source, line, pattern) for the ignored ones, judged by rules alone."""
    if not paths:
        return {}
    code, gx = run(["git", "config", "--get", "core.excludesFile"], cwd=root)
    code2, info = run(["git", "rev-parse", "--git-path", "info/exclude"], cwd=root)
    with tempfile.TemporaryDirectory(prefix="baton-ignore-") as d:
        box = Path(d)
        subprocess.run(["git", "init", "-q"], cwd=box, capture_output=True, check=True)
        folders = {a.as_posix() for rel in paths for a in Path(rel).parents if a.as_posix() != "."}
        for d in sorted(folders):                              # only the ignore files that can reach these paths
            if (root / d / ".gitignore").is_file():
                (box / d).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(root / d / ".gitignore", box / d / ".gitignore")
        (box / ".gitignore").write_bytes(text.encode("utf-8", "surrogateescape"))
        src_info = (root / info) if code2 == 0 and not Path(info).is_absolute() else Path(info) if code2 == 0 else None
        if src_info and src_info.is_file():
            (box / ".git/info").mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src_info, box / ".git/info/exclude")
        for rel in paths:                                     # mirror the layout: folders, files, and links as links
            real, dest = root / rel, box / rel
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                if real.is_symlink():
                    os.symlink(".", dest)
                elif real.is_dir():
                    dest.mkdir(exist_ok=True)
                else:
                    dest.touch()
            except (FileExistsError, NotADirectoryError):
                pass
        extra = ["-c", f"core.excludesFile={os.path.expanduser(gx)}"] if code == 0 and gx.strip() else []
        rules = _check_ignore(box, list(paths), True, extra)
    return {f: rule for rule, fs in rules.items() for f in fs}


def symlink_above(root: Path, rel: str) -> Path | None:
    """The first symlinked folder rel is reached through, or None. git never tracks paths behind one."""
    p = root
    for part in Path(rel).parts[:-1]:
        p = p / part
        if p.is_symlink():
            return p
    return None


def beyond_symlink(root: Path, rel: str) -> bool:
    """Is rel reached through a symlink? (Its target is checked on its own, if the target is in the repo.)"""
    return symlink_above(root, rel) is not None


def points_outside(root: Path, p: Path) -> bool:
    """Does the symlink p lead out of the repo? A loop or a dangling link resolves to a path that doesn't exist (this
    works the same on every Python, unlike strict resolving), and counts as leading out."""
    real = os.path.realpath(p)
    if not os.path.exists(real):
        return True
    try:
        Path(real).relative_to(root.resolve())
        return False
    except ValueError:
        return True


def describe_link(link: Path) -> str:
    real = os.path.realpath(link)
    return f"points to {real}, outside the repo" if os.path.exists(real) else "can't be resolved (a loop or a broken link)"


def escaping_link(root: Path, rel: str) -> Path | None:
    """A symlink on the way to rel (or rel itself) whose target is outside the repo, else None."""
    link = symlink_above(root, rel)
    if link is not None and points_outside(root, link):
        return link
    f = root / rel
    return f if f.is_symlink() and points_outside(root, f) else None


BEGIN = "# >>> baton (managed by tools/agents/setup.py; edit outside this block)"
END = "# <<< baton"
SPAN_RE = re.compile(r"^# >>> baton\b[^\r\n]*\r?\n.*?^# <<< baton\b[^\r\n]*(?:\r?\n|$)", re.M | re.S)
MAX_EXCEPTIONS = 300


def managed_span(text: str) -> tuple[int, int] | None:
    """Where Baton's one managed block is: everything from its begin marker to its end marker is Baton's, and
    nothing outside the markers is ever read as Baton's, touched or blamed."""
    m = SPAN_RE.search(text)
    return (m.start(), m.end()) if m else None


def compose(lines: list[str], nl: str = "\n") -> str:
    return nl.join([BEGIN, *lines, END]) + nl


def block_lines(text: str, span) -> list[str]:
    return [l.strip() for l in text[span[0]:span[1]].splitlines()[1:-1]] if span else []


def recorded_agent_files(root: Path) -> list[str]:
    """Every agent_file project.json records for a role (wherever it lives) that exists."""
    out = []
    for r in roles_config(root).values():
        f = r.get("agent_file") if isinstance(r, dict) else None
        if isinstance(f, str) and f and not f.startswith("/") and ".." not in Path(f).parts and (root / f).is_file():
            out.append(Path(f).as_posix())
    return sorted(set(out))


def rule_home(src: str, root: Path) -> str:
    """Where an ignore rule lives, in words the owner can act on."""
    p = Path(src)
    if not p.is_absolute() and p.as_posix() == ".gitignore":
        return "the project's .gitignore"
    if not p.is_absolute() and p.name == ".gitignore":
        return f"the nested {src}"
    if p.as_posix().endswith("info/exclude"):
        return f"{src} (local to this clone)"
    return f"core.excludesFile ({src}, outside the repo)"


def personal_probes(root: Path, dirs: list[str], baton: set[str], containers: list[str] = ()) -> list[str]:
    """Paths under each dir that aren't Baton's: files already there (tracked or not) and typical new ones."""
    out = []
    for d in dirs:
        out += [f"{d}/{x}" for x in ("settings.local.json", "commands/x.md", "_probe/x.md") if not beyond_symlink(root, f"{d}/{x}")]
        code, listed = run(["git", "ls-files", "-z", "--cached", "--others", "--", d], cwd=root)   # not a crawl of the tree
        for rel in sorted(listed.split("\0"))[:2000] if code == 0 else []:
            if rel and rel not in baton and (root / rel).is_file() and not beyond_symlink(root, rel):
                out.append(rel)
    out += [f"{c}/{x}" for c in containers for x in ("personal-x.md", "personal-x/f.md") if not beyond_symlink(root, f"{c}/{x}")]
    return sorted(set(out) - baton)


def is_leaf_package(node: str) -> bool:
    """A folder directly under a skills folder: all of it is Baton's, so it needs no ignore of its own."""
    return Path(node).parent.name == "skills"


def generate_lines(root: Path, targets: list[str], baseline: str, fine: frozenset = frozenset()) -> tuple[list[str], list[str]]:
    """The smallest exceptions, judged against the project's own rules (`baseline`): a plain `!path` for a path that is
    itself ignored; for one under an ignored folder, `!folder` then `folder/*` (so what isn't Baton's stays ignored) down
    to it. A skill folder is freed whole, unless it is in `fine`, where it gets the folder form like any other.
    Returns (lines, the folders that got a `folder/*`)."""
    nodes_all = sorted({"/".join(p.split("/")[:i + 1]) for p in targets for i in range(len(p.split("/")))})
    ignored = set(sandbox_ignored(root, baseline, nodes_all))
    lines, seen, containers, leaves = [], set(), [], []

    def add(x: str):
        if x not in seen:
            seen.add(x)
            lines.append(x)
    for p in sorted(targets):
        parts = p.split("/")
        nodes = ["/".join(parts[:i + 1]) for i in range(len(parts))]
        start = next((i for i, n in enumerate(nodes) if n in ignored), None)
        if start is None:
            continue
        for i in range(start, len(nodes)):
            add(f"!{nodes[i]}")
            if i == len(nodes) - 1:
                break
            if is_leaf_package(nodes[i]) and nodes[i] not in fine:
                leaves.append(nodes[i])
                break
            add(f"{nodes[i]}/*")
            containers.append(nodes[i])
    for c in sorted(set(containers)):                          # many sibling skill folders become one pattern
        names = sorted(Path(l).name for l in leaves if Path(l).parent.as_posix() == c)
        prefix = os.path.commonprefix(names)
        if len(names) >= 3 and len(prefix) >= 2:
            existing = [d.name for d in (root / c).iterdir() if d.name.startswith(prefix)]     # files count too
            if set(existing) <= set(names):
                first = lines.index(f"!{c}/{names[0]}")
                lines = [l for l in lines if l not in {f"!{c}/{n}" for n in names}]
                lines.insert(first, f"!{c}/{prefix}*")
    return lines, sorted(set(containers))


def write_gitignore(gi: Path, text: str, read: bytes) -> bool:
    """Replace .gitignore in one step, so a kill never leaves half a file, and only if it is still what was read
    (False when someone changed it meanwhile). The temporary file is unique and never left behind."""
    fd, name = tempfile.mkstemp(prefix=gi.name + ".", suffix=".baton-tmp", dir=gi.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8", "surrogateescape"))
        if (gi.read_bytes() if gi.exists() else b"") != read:
            return False
        os.replace(name, gi)
        return True
    finally:
        if os.path.exists(name):
            os.unlink(name)


def settle_block(root: Path, text: str, span, nl: str, baseline: str, rels: list[str], targets: list[str],
                want: list[str], containers: list[str]):
    """The one place that decides the block, for `check` and `--fix` alike, in the sandbox: the coarse form, or the
    finer one when a skill folder holds a personal file the coarse form would expose. Returns (the whole .gitignore
    that would result, its block lines, why no block works: "" when one does)."""
    fine: frozenset = frozenset()
    why_not, cand = "", text
    for _ in range(2):
        dirs = sorted({p.split("/")[0] for p in targets if "/" in p})
        probes = personal_probes(root, dirs, set(rels), containers)
        block = compose(want, nl) if want else ""
        cand = (text[:span[0]] + block + text[span[1]:]) if span else \
            text + (nl if text and not text.endswith("\n") else "") + block
        if len(want) > MAX_EXCEPTIONS:
            return cand, want, f"it would take {len(want)} exception lines"
        before, after = set(sandbox_ignored(root, text[:span[0]] + text[span[1]:] if span else text, probes)), \
            set(sandbox_ignored(root, cand, probes))
        left_rules = sandbox_ignored(root, cand, targets)
        left = sorted(left_rules)
        freed = sorted(before - after)
        if not left and after == before:
            return cand, want, ""
        if left:
            # a nested or later rule is the real blocker: name it, not a personal file a block would free
            src, line, pat = left_rules[left[0]]
            why_not = f"{rule_home(src, root)}:{line} `{pat}` still ignores {left[0]}"
        elif freed and not fine and not (after - before):
            # a skill folder holds a personal file the coarse form would expose: free only the Baton files in it
            fine = frozenset(a for f in freed for a in ("/".join(f.split("/")[:i]) for i in range(1, len(f.split("/"))))
                             if is_leaf_package(a))
            if fine:
                want, containers = generate_lines(root, targets, text[:span[0]] + text[span[1]:] if span else text, fine)
                continue
        if not why_not:
            why_not = ("it would expose " + freed[0]) if freed else ("no set of exceptions in .gitignore frees " +
                       (", ".join(left[:2]) if left else "them") + " without changing other paths")
        break
    return cand, want, why_not


def check_tracked(root: Path, rep: Report, man: dict, fix: bool):
    """Every file Baton installs must be committable: a rule like `.claude/*` silently drops them. Baton keeps one
    managed block in .gitignore; `--fix` rewrites it whole and nothing outside its markers is ever read or touched.
    Everything is decided in a temporary copy of the ignore setup: only `--fix` writes the real file, once."""
    agent_files = recorded_agent_files(root)
    rels = sorted({*man.get("files", {}), *(r for r in PROJECT_OWNED), ".claude/settings.json", *agent_files})
    rels = [r for r in rels if (root / r).is_file() or (root / r).is_symlink()]   # a broken link still counts
    escaped = {}
    for r in rels:
        link = escaping_link(root, r)
        if link is not None:
            escaped.setdefault(link, []).append(r)
    for link, files in escaped.items():
        rep.fail(f"{len(files)} Baton files are reached through the symlink {link.relative_to(root)}, which "
                 f"{describe_link(link)}, so git won't commit them; make it a real folder")
    rels = [r for r in rels if (root / r).is_file()]
    links = sorted({symlink_above(root, r).relative_to(root).as_posix() for r in rels
                    if symlink_above(root, r) is not None and not escaping_link(root, r)})
    rels = [r for r in rels if not beyond_symlink(root, r)] + links   # an in-repo link is itself a path git commits
    gi = root / ".gitignore"
    why_not, kept = "", False
    try:
        raw = gi.read_bytes() if gi.exists() else b""
        text, nl = raw.decode("utf-8", "surrogateescape"), "\r\n" if b"\r\n" in raw else "\n"
        span = managed_span(text)
        if span is None and re.search(r"^# >>> baton\b", text, re.M):
            rep.fail("Baton's begin marker `# >>> baton` in .gitignore has no end marker `# <<< baton`; add it or remove the begin line")
            return
        baseline = text[:span[0]] + text[span[1]:] if span else text      # the project's own rules alone
        base = sandbox_ignored(root, baseline, rels)                    # path -> (source, line, pattern)
        targets = sorted(base)
        want, containers = generate_lines(root, targets, baseline) if targets else ([], [])
        current = block_lines(text, span)
        outside = [f for f, (src, _, _) in base.items() if Path(src).is_absolute() or Path(src).name != ".gitignore"]
        cand = None
        if not outside and (targets or current):
            cand, want, why_not = settle_block(root, text, span, nl, baseline, rels, targets, want, containers)
        differs = cand is not None and cand != text
        if fix and differs and not why_not:
            if not write_gitignore(gi, cand, raw):
                rep.fail(".gitignore changed while setup.py was working on it; run it again")
                return
            created = man.setdefault("created", {})
            if record_gitignore_line(created, raw, cand):
                (root / MANIFEST).write_text(json.dumps(man, indent=2) + "\n")
            kept = True
            rep.fixed("managed block in .gitignore " + ("removed (nothing needs it)" if not want else
                      "updated" if span else "written") + (f": {len(want)} exception lines" if want else ""))
        hits = ignored_files(root, rels)
    except GitError as e:
        rep.fail(f"git check-ignore failed, so it isn't known whether Baton's files are ignored: {e}")
        return
    if kept:
        text = gi.read_text(errors="replace")
        span = managed_span(text)
        differs = False
    if differs and not outside:
        rep.fail("the managed block in .gitignore differs from what `setup.py check --fix` would write" +
                 (f" ({why_not}: change the rule that ignores them, named below)" if why_not else "; run it"))
    first = text.count("\n", 0, span[0]) + 1 if span else 0
    last = first + text[span[0]:span[1]].count("\n") - 1 if span else -1
    for (src, line, pat), files in hits.items():
        shown = ", ".join(files[:2]) + (f" and {len(files) - 2} more" if len(files) > 2 else "")
        home = rule_home(src, root)
        if src == ".gitignore" and line.isdigit() and first <= int(line) <= last:
            how = "the managed block ignores them; " + ("run setup.py check --fix to rewrite it" if differs else "it matches what --fix writes, so report this")
            rep.fail(f"{len(files)} Baton files are gitignored ({shown}) by the managed block in .gitignore, so they won't be committed; {how}")
            continue
        if Path(src).is_absolute() or Path(src).name != ".gitignore":
            how = f"--fix only edits the project's .gitignore; the rule is in {home}: change it there"
        elif Path(src).as_posix() != ".gitignore":
            how = f"the rule is in the nested {src}, which wins over the project's .gitignore: fix that rule first"
        elif outside:
            how = "--fix will handle this .gitignore rule once the other rule(s) listed here are dealt with"
        elif differs and not why_not and not fix:
            how = "run setup.py check --fix to add the exceptions"
        elif why_not:
            how = f"--fix can't free them ({why_not}); change that rule by hand in {home}"
        else:
            how = f"a rule that wins over Baton's managed block; change it in {home}"
        rep.fail(f"{len(files)} Baton files are gitignored by {src}:{line} `{pat}` ({shown}), so they won't be committed; {how}")
    if not hits and not escaped and not differs:
        rep.ok(f"{len(rels)} Baton files aren't gitignored")


def check_skills(root: Path, rep: Report, fix: bool = False):
    cfg_path = root / "docs/agents/skills.json"
    if not cfg_path.exists():
        rep.fail("docs/agents/skills.json missing")
        return
    cfg = json.loads(cfg_path.read_text())
    subs = {"{root}": str(root), "{workspace}": str(root.parent), "~": str(Path.home())}
    dirs = []
    for d in cfg["search"]:
        for k, v in subs.items():
            d = d.replace(k, v)
        dirs.append(Path(d))
    for name in cfg.get("ours", []):
        absent = [d for d in SKILL_DESTS if not (root / d / "skills" / name / "SKILL.md").exists()]
        if absent:
            rep.fail(f"our skill {name} missing from " + ", ".join(f"{d}skills/" for d in absent))
    if cfg.get("ours"):
        rep.ok(f"{len(cfg['ours'])} baton skills checked in .claude/skills and .agents/skills")
    shadowing = [n for n in cfg.get("superseded", []) for d in SKILL_DESTS
                 if (root / d / "skills" / n / "SKILL.md").exists()]
    if shadowing:
        rep.warn("Matt's originals installed next to our bt- versions (use the bt- ones): "
                 + ", ".join(sorted(set(shadowing))))
    lock = root / "skills-lock.json"
    if lock.exists():
        upstream = json.loads(lock.read_text()).get("skills", {})
        stale = []
        for name in cfg.get("ours", []):
            f = root / ".agents/skills" / name / "SKILL.md"
            m = re.search(r"computedHash ([0-9a-f]{12})", f.read_text()) if f.exists() else None
            base = name.removeprefix("bt-")
            if m and base in upstream and not upstream[base].get("computedHash", "").startswith(m.group(1)):
                stale.append(base)
        if stale:
            rep.warn("Matt's upstream changed since our bt- versions were derived (regenerate them in the "
                     "master copy): " + ", ".join(stale))
    resolved = {}
    for name in cfg["required"] + cfg.get("optional", []):
        hit = next((d / name / "SKILL.md" for d in dirs if (d / name / "SKILL.md").exists()), None)
        if hit:
            resolved[name] = str(hit)
    out = root / ".work" / "skills.json"
    if fix:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(resolved, indent=2) + "\n")
    rep.ok(f"{len(resolved)} skills resolved by path into .work/skills.json"
           + ("" if fix else " (not written by a plain check)"))


def strip_gitignore(text: str, last_line: str | None = None) -> tuple[str, list[str]]:
    """.gitignore without Baton's lines: the managed block by its markers, and each block by its (baton) header and
    exactly the lines BLOCKS says Baton wrote under it (the first other line ends it, so a user's line inside or right
    after stays), with the blank line Baton put before it and, if the file still ends with the line setup left last,
    the final newline setup added."""
    ends_with_ours = bool(last_line) and text.endswith(last_line)
    gone = []
    span = managed_span(text)
    if span:
        text = text[:span[0]] + text[span[1]:]
        gone.append("the managed block")
    lines, out, i = text.splitlines(keepends=True), [], 0
    while i < len(lines):
        head = lines[i].strip()
        if head in BLOCKS:
            mine = set(BLOCKS[head])
            i += 1
            while i < len(lines) and lines[i].strip() in mine:
                i += 1
            if out and not out[-1].strip():
                out.pop()
            gone.append(head.lstrip("# "))
            continue
        out.append(lines[i])
        i += 1
    text = "".join(out)
    if gone and ends_with_ours:
        text = re.sub(r"\r?\n\Z", "", text, count=1)
    return text, gone


def cmd_uninstall(a) -> int:
    """Undo install from the manifest and fixed rules, never from a list of its own. Deletes nothing that changed since
    install, keeps the project-owned files, and never touches GitHub or git history."""
    if getattr(a, "project", None):
        root = project_top(Path(a.project))
    else:
        code, top = run(["git", "rev-parse", "--show-toplevel"])
        if code != 0:
            sys.exit("Not inside a git repo")
        root = Path(top).resolve()                 # the cwd's own top level, not the main checkout's
    main = main_checkout(root)
    if main != root:
        sys.exit(f"{root} is a linked worktree: run uninstall from the main checkout {main} on a branch instead. "
                 "Per-machine state such as core.hooksPath is shared with that checkout.")
    mpath = root / MANIFEST
    if not mpath.exists():
        sys.exit(f"No {MANIFEST} in {root}: Baton isn't installed here, so there is nothing to uninstall.")
    man = json.loads(mpath.read_text())
    made = man.get("created", {})
    removed, kept, folders = [], [], set()

    def drop(rel: str):
        f = root / rel
        f.unlink()
        removed.append(rel)
        folders.update(p.as_posix() for p in Path(rel).parents if p.as_posix() != ".")
        cache = f.parent / "__pycache__"                    # Python's bytecode for a script of ours that has run
        if f.suffix == ".py" and cache.is_dir():
            for pyc in cache.glob(f"{f.stem}.*.pyc"):
                pyc.unlink()
            try:
                cache.rmdir()
            except OSError:
                pass

    def tracked(path: str) -> bool:
        code, out = run(["git", "ls-files", "-z", "--", path], cwd=root)
        return code == 0 and bool(out.strip("\0"))

    pre = set(made.get("preexisting", []))
    owned = {d for r in PROJECT_OWNED for d in destinations(r)}
    for rel, h in sorted(man.get("files", {}).items()):
        f = root / rel
        if not f.is_file():
            continue
        if rel in pre:
            kept.append((rel, "was there before Baton; kept"))
        elif sha(f) == h:
            drop(rel)
        else:
            kept.append((rel, "changed since install; delete it yourself if you want"))
    for rel in sorted(owned):
        if (root / rel).exists():
            kept.append((rel, "the project's own (project-owned)"))
    for rel, info in sorted(made.get("files", {}).items()):          # the CI workflow `ci --write` wrote
        f = root / rel
        if not f.is_file():
            continue
        if sha(f) != info.get("after"):
            kept.append((rel, "changed since setup wrote it; delete it yourself if you want"))
        else:
            drop(rel)
    # per-machine state: found by rule, not by a record the shared manifest would have to carry
    sf = root / LOCAL_SETTINGS
    if sf.is_file():
        raw = sf.read_bytes()
        try:
            cfg = json.loads(raw)
            env = cfg.get("env") if isinstance(cfg, dict) else None
            mine = isinstance(env, dict) and Path(str(env.get("PATH", "")).split(os.pathsep)[0]).parts[-3:] == tuple(GUARD_DIR.split("/"))
        except ValueError:
            mine = False
        if mine:
            del env["PATH"]
            if not env:
                del cfg["env"]
            nl = "\r\n" if b"\r\n" in raw else "\n"
            sf.write_bytes((json.dumps(cfg, indent=2, ensure_ascii=False) + "\n").replace("\n", nl).encode())
            if cfg:
                removed.append(f"{LOCAL_SETTINGS}: env.PATH (the rest is yours and stays)")
            elif tracked(LOCAL_SETTINGS):
                kept.append((LOCAL_SETTINGS, "was there before Baton; kept"))
            else:
                drop(LOCAL_SETTINGS)
    work = root / ".work"
    if work.is_dir():
        if tracked(".work"):
            kept.append((".work/", "holds files git tracks"))
        elif made.get("work_created", True):            # no record (pre-7.8): .work was always Baton's scratch
            shutil.rmtree(work)
            removed.append(".work/ (agent scratch)")
        else:
            kept.append((".work/", "was there before Baton; kept"))
    code, now = run(["git", "config", "--local", "--get", "core.hooksPath"], cwd=root)
    if code == 0 and now == HOOKS:
        code, _ = run(["git", "config", "--local", "--unset", "core.hooksPath"], cwd=root)
        if code == 0:
            removed.append("git config core.hooksPath")
        else:
            kept.append(("git config core.hooksPath", "couldn't unset the local value; check by hand"))
    else:                                            # never unset another scope's value
        code, effective = run(["git", "config", "--get", "core.hooksPath"], cwd=root)
        if code == 0 and effective == HOOKS:
            kept.append(("git config core.hooksPath", "set outside this repo (global or system); not touched"))

    def untracked() -> set[str]:
        code, out = run(["git", "ls-files", "-z", "--others", "--exclude-standard"], cwd=root)
        return {x for x in out.split("\0") if x} if code == 0 else set()

    gi, before, exposed = root / ".gitignore", untracked(), []
    if gi.exists():
        text, gone = strip_gitignore(gi.read_bytes().decode("utf-8", "surrogateescape"), made.get("gitignore_last_line"))
        if gone:
            if not text.strip() and made.get("gitignore_created", True):   # no record: install made it (pre-7.8)
                gi.unlink()
                removed.append(".gitignore (install created it; nothing else was in it)")
            else:
                gi.write_bytes(text.encode("utf-8", "surrogateescape"))
                removed.append(".gitignore lines: " + ", ".join(gone))
            exposed = sorted(untracked() - before)
    mpath.unlink()
    removed.append(MANIFEST)
    folders.update(p.as_posix() for p in Path(MANIFEST).parents if p.as_posix() != ".")
    for d in sorted(folders, key=lambda d: -d.count("/")):
        try:
            (root / d).rmdir()
            removed.append(d + "/")
        except OSError:
            if (root / d).is_dir():
                kept.append((d + "/", "not empty (it holds files that aren't Baton's)"))
    wt = worktree_folder(root)
    if wt.is_dir():
        try:
            wt.rmdir()
            removed.append(f"{wt}/")
            wt.parent.rmdir()
            removed.append(f"{wt.parent}/")
        except OSError:
            if wt.is_dir():
                kept.append((f"{wt}/", "not empty (worktrees of this project)"))
    print(f"Uninstalled Baton from {root}. Nothing is committed: put the result on a branch and open a PR.")
    print(f"\nRemoved ({len(removed)}):")
    for r in removed:
        print(f"  {r}")
    print(f"\nKept ({len(kept)}):")
    for r, why in kept:
        print(f"  {r}: {why}")
    if exposed:
        print(f"\nWARNING: now visible to git ({len(exposed)}): these were ignored by Baton's .gitignore lines. Check before you "
              "commit, and don't commit secrets such as .env.")
        for x in exposed[:20]:
            print(f"  {x}")
        if len(exposed) > 20:
            print(f"  ... and {len(exposed) - 20} more")
    print("\nLeft on GitHub (never touched here): the issues, the labels in docs/agents/labels.json, "
          "the Small fixes spec and its branch. Delete them on GitHub if you want.")
    return 0


def finish(rep: Report, a, root: Path) -> int:
    if a.quick:
        print_quick(rep, a, root)
    else:
        rep.print(f"Setup check: {root}")
    return 1 if rep.failed else 0


def print_quick(rep: Report, a, root: Path):
    """Short block for the session-start hook; its output joins the agent's context."""
    role = ("Your role (orchestrator or implementer) comes from the owner or the orchestrator; "
            "sign as '<role>'.")
    v = vstr(contract_version(root / CONTRACT))
    print(f"[agents] Contract {v}. Rules: AGENTS.md → docs/agents/contract.md. "
          f"All work: the bt-work skill. Temp files: .work/. {role}")
    print(roles_line(root))
    for l, m in rep.lines:
        if l == "FIXED":
            print(f"[agents] Fixed: {m}")
    if agents_md_is_projects_own(root):
        print(AGENTS_MD_NOTE)
    problems = [(l, m) for l, m in rep.lines if l in ("WARN", "FAIL")]
    if problems:
        print("[agents] Setup check: " + "; ".join(f"{l} {m}" for l, m in problems))
    else:
        print("[agents] Setup check: all OK.")


# --------------------------------------------------------------------------
# sync
# --------------------------------------------------------------------------

def migrate_project_json(root: Path, master: Path) -> list[str]:
    """Add template keys the project lacks and drop retired ones; never touch an existing value or an unknown key."""
    pj = root / "docs/agents/project.json"
    if not pj.exists():
        return []
    cfg = json.loads(pj.read_text())
    tpl = json.loads((master / "template/docs/agents/project.json").read_text())
    lines = []
    for old, (new, ver) in RENAMED_KEYS.items():
        if old in cfg and new not in cfg:
            cfg[new] = cfg.pop(old)
            lines.append(f"  project.json: renamed {old} to {new} (renamed in {ver}); kept its value")
    for k, v in tpl.items():
        if k not in cfg:
            cfg[k] = v
            if k != "setup_complete":                # set by the setup PR, or by sync on a finished older install
                lines.append(f"  project.json: added {k} = {json.dumps(v)}")
    for k, ver in RETIRED_KEYS.items():
        if k in cfg:
            del cfg[k]
            lines.append(f"  project.json: removed {k} (retired in {ver})")
    if lines:
        pj.write_text(json.dumps(cfg, indent=2) + "\n")
    return lines


def correct_main_branch(root: Path) -> list[str]:
    """A 7.6 project carries the template's `main_branch: "main"` whatever its repo uses: take origin's default branch
    when it is something else (an unreadable origin changes nothing)."""
    pj = root / "docs/agents/project.json"
    if not pj.exists():
        return []
    cfg = json.loads(pj.read_text())
    if cfg.get("main_branch") != "main":
        return []
    state = read_origin(root)
    if isinstance(state, str) or state[0] == "main":
        return []
    cfg["main_branch"] = state[0]
    pj.write_text(json.dumps(cfg, indent=2) + "\n")
    return [f'  project.json: main_branch "main" corrected to origin\'s default branch "{state[0]}"']


def mark_finished(root: Path, master: Path) -> list[str]:
    """A project synced from before 7.7 was set up in full: record that. Never for an install still being set up."""
    pj = root / "docs/agents/project.json"
    if not pj.exists():
        return []
    cfg = json.loads(pj.read_text())
    if cfg.get("setup_complete"):
        return []
    cfg["setup_complete"] = vstr(contract_version(master / "template" / CONTRACT))
    pj.write_text(json.dumps(cfg, indent=2) + "\n")
    return [f"  project.json: setup_complete = {json.dumps(cfg['setup_complete'])}"]


def print_sync_summary(old_v, new_v, updated, added, removed, conflicts, key_lines) -> None:
    print(f"Contract {old_v} → {new_v}: {len(updated)} updated, "
          f"{len(added)} added, {len(removed)} removed, {len(conflicts)} left alone (edited by hand).")
    for rel in removed:
        print(f"  removed  {rel} (retired from the master copy)")
    for rel in updated:
        print(f"  updated  {rel}")
    for rel in added:
        print(f"  added    {rel}")
    for line in key_lines:
        print(line)
    for rel in conflicts:
        print(f"  CONFLICT {rel}: edited by hand; move the project-specific part to docs/agents/project.md, "
              f"then delete the file and re-run sync")


def cmd_sync(a) -> int:
    root = find_project_root()
    mpath = root / MANIFEST
    if not mpath.exists():
        sys.exit("Not installed here; run install from the master copy")
    man = json.loads(mpath.read_text())
    created = man.setdefault("created", {})
    pre = created.setdefault("preexisting", [])
    old_files = dict(man.get("files", {}))
    master = Path(a.master or man["master"]).resolve()
    if not (master / "template" / CONTRACT).exists():
        sys.exit(f"Master copy not found at {master}")
    local_v = contract_version(root / CONTRACT)
    master_v = contract_version(master / "template" / CONTRACT)
    finished_before = bool(local_v and local_v < PROGRESS_FROM)     # an older install was set up in full
    if master_v and local_v and master_v[0] > local_v[0] and not a.accept_major:
        print(f"Contract {vstr(local_v)} → {vstr(master_v)} is a MAJOR update (roles, merging, spending or "
              f"who decides what changed). Ask the owner, then re-run with --accept-major.")
        return 1
    updated, added, conflicts, removed = [], [], [], []
    files = dict(old_files)
    wanted = {d for t in template_files(master) if t not in PROJECT_OWNED for d in destinations(t)}
    for rel in sorted(set(files) - wanted):           # retired from the master copy
        f = root / rel
        if f.exists() and sha(f) != files[rel]:
            conflicts.append(rel)
            continue
        if f.exists():
            f.unlink()
        files.pop(rel)
        removed.append(rel)
    for trel in template_files(master):
        if trel in PROJECT_OWNED:
            continue
        src = master / "template" / trel
        new = sha(src)
        for rel in destinations(trel):
            dst = root / rel
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                files[rel] = new
                added.append(rel)
            elif sha(dst) == new:
                files[rel] = new
                if rel not in old_files and rel not in pre:      # already there: not ours to delete
                    pre.append(rel)
            elif rel in files and sha(dst) == files[rel]:
                shutil.copy2(src, dst)
                files[rel] = new
                updated.append(rel)
            else:
                conflicts.append(rel)
    man.update(files=files, contract_version=vstr(contract_version(root / CONTRACT)), master=str(master),
               master_commit=master_commit(master), master_repo=master_repo(master),
               synced=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
    mpath.write_text(json.dumps(man, indent=2) + "\n")
    new_v = vstr(contract_version(root / CONTRACT))
    mine = root / "tools/agents/setup.py"
    if mine.resolve() == Path(__file__).resolve() and str(mine.relative_to(root)) in updated + added:
        # This process still runs the old code; a second run does the steps the new version added.
        print_sync_summary(vstr(local_v), new_v, updated, added, removed, conflicts, [])
        print("  setup.py itself changed; re-running sync with the new copy.")
        if finished_before:
            mark_finished(root, master)               # the re-run can't tell it was older
        sys.stdout.flush()
        os.execv(sys.executable, [sys.executable, str(mine), *sys.argv[1:]])
    key_lines = migrate_project_json(root, master)
    key_lines += correct_main_branch(root)
    if finished_before:
        key_lines += mark_finished(root, master)
    ign = Report()
    ensure_folders(root, ign)
    key_lines += [f"  gitignore {m}" for l, m in ign.lines if l == "FIXED"]
    print_sync_summary(vstr(local_v), new_v, updated, added, removed, conflicts, key_lines)
    return 1 if conflicts else 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="setup.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("install"); s.add_argument("--project", required=True)
    s.add_argument("--verify")
    s.add_argument("--fix", action="store_true", help="also apply labels to GitHub")
    PROJ = "the project's top-level folder (default: the current worktree if installed, else the main checkout)"
    s = sub.add_parser("check"); s.add_argument("--quick", action="store_true"); s.add_argument("--project", help=PROJ)
    s.add_argument("--fix", action="store_true"); s.add_argument("--harness")
    s.add_argument("--probe", action="store_true", help="run inside a harness: the smoke test's probe only")
    s.add_argument("--expect-signature"); s.add_argument("--out")
    s = sub.add_parser("smoke", help="launch a harness headless with a trivial job and check what it can do")
    s.add_argument("--harness", required=True); s.add_argument("--project", help=PROJ)
    s.add_argument("--role", help="role in project.json roles: use its model_args and record its model and effort")
    s.add_argument("--command", help="headless command (JSON list or string, with {prompt}); default harness_commands")
    s.add_argument("--timeout", type=int, default=900)
    s.add_argument("--no-exit-probe", dest="exit_probe", action="store_false")
    s.add_argument("--exit-probe-timeout", type=int, default=120, help="seconds the invalid-flag launch may run")
    s.add_argument("--no-record", action="store_true", help="don't write the result into project.md")
    s = sub.add_parser("extras", help="list, enable or disable optional extras (project scope only)")
    s.add_argument("action", choices=["list", "enable", "disable"]); s.add_argument("name", nargs="?")
    s.add_argument("--roles", help="comma-separated; default: the extra's usual roles")
    s = sub.add_parser("ci", help="write the pull_request verify workflow from its example")
    s.add_argument("--write", action="store_true", help="write .github/workflows/verify.yml")
    s.add_argument("--project", help=PROJ)
    s.add_argument("--verify", help="verify command (default: project.json verify_command)")
    s.add_argument("--setup-step", action="append", default=[], dest="setup_step",
                   help="a YAML step block for language setup, starting with `- uses:` or `- name:` "
                        "(any common indentation is removed); repeat for more steps")
    s = sub.add_parser("progress", help="read-only: is setup finished on origin? exit 0 yes, 3 no (names the step), 2 can't tell")
    s.add_argument("--project", help=PROJ)
    s = sub.add_parser("survey", help="read-only: what this machine has for Baton and its extras")
    s.add_argument("--os-release", default="/etc/os-release", help=argparse.SUPPRESS)
    s = sub.add_parser("uninstall", help="remove what install recorded (and nothing else); you commit the result")
    s.add_argument("--project", help=PROJ)
    s = sub.add_parser("sync"); s.add_argument("--master"); s.add_argument("--accept-major", action="store_true")
    a = p.parse_args(argv)
    if a.cmd == "install":
        return cmd_install(a)
    if a.cmd == "check":
        return cmd_check(a)
    if a.cmd == "smoke":
        return cmd_smoke(a)
    if a.cmd == "survey":
        return cmd_survey(a)
    if a.cmd == "progress":
        return cmd_progress(a)
    if a.cmd == "uninstall":
        return cmd_uninstall(a)
    if a.cmd == "extras":
        return cmd_extras(a)
    if a.cmd == "ci":
        return cmd_ci(a)
    return cmd_sync(a)


if __name__ == "__main__":
    sys.exit(main())

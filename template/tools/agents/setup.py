#!/usr/bin/env python3
"""setup.py: install, check and sync the agent system in a project.

  install  run from the master copy: copy the template into a project
  check    run in a project: verify git, folders, contract, labels, skills,
           hooks, guard and secrets (--quick for the session-start hook,
           --fix for mechanical fixes)
  sync     run in a project: pull a newer master contract (MINOR applies,
           MAJOR needs --accept-major)

Standard library only. Never prints secret values; reports paths only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

MANIFEST = "docs/agents/.contract-manifest.json"
CONTRACT = "docs/agents/contract.md"
# Copied once, then owned by the project; never synced or overwritten.
PROJECT_OWNED = {"docs/agents/project.json", "docs/agents/project.md", "CODING_STANDARDS.md"}
SKIP_DIRS = {".git", ".work", "node_modules", ".venv", "venv", "env", "__pycache__", ".worktrees"}
ENV_OK = {".env.example", ".env.sample", ".env.template"}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args, cwd=None) -> tuple[int, str]:
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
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

def cmd_install(a) -> int:
    master = Path(__file__).resolve().parents[3]
    if not (master / "template" / CONTRACT).exists():
        sys.exit("install runs from the master copy (baton/template/tools/agents/setup.py)")
    proj = Path(a.project).resolve()
    code, top = run(["git", "rev-parse", "--show-toplevel"], cwd=proj)
    if code != 0 or Path(top).resolve() != proj:
        sys.exit(f"{proj} isn't the top level of a git repo")
    manifest_path = proj / MANIFEST
    if manifest_path.exists():
        sys.exit("Already installed. Use `python3 tools/agents/setup.py sync` in the project.")

    copied, owned, same, conflicts = [], [], [], []
    files = {}
    for rel in template_files(master):
        src = master / "template" / rel
        for drel in destinations(rel):
            dst = proj / drel
            if dst.exists():
                if sha(dst) == sha(src):
                    same.append(drel)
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
        pj.write_text(json.dumps(cfg, indent=2) + "\n")

    ensure_folders(proj, Report())
    ensure_hooks(proj, Report(), True)
    rep = Report()
    ensure_claude_path(proj, rep, True)
    manifest = {
        "contract_version": vstr(contract_version(master / "template" / CONTRACT)),
        "master": str(master),
        "master_commit": master_commit(master),
        "master_repo": master_repo(master),
        "installed": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "files": files,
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
    return cmd_check(argparse.Namespace(quick=False, fix=a.fix, harness=None), root=proj)


# --------------------------------------------------------------------------
# check
# --------------------------------------------------------------------------

def ensure_folders(root: Path, rep: Report, fix: bool = True):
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
    if not any(l.strip() in (".work", ".work/", "/.work", "/.work/") for l in lines):
        if fix:
            with gi.open("a") as f:
                f.write(("\n" if lines and lines[-1].strip() else "") + "# Agent scratch (baton)\n.work/\n")
            rep.fixed(".work/ added to .gitignore")
        else:
            rep.fail(".work/ not in .gitignore")
    else:
        rep.ok(".work/ is gitignored")
    if not any(l.strip() in (".env", "/.env", ".env*") for l in lines):
        if fix:
            with gi.open("a") as f:
                f.write(("\n" if gi.read_text().strip() else "")
                        + "# Env files hold secrets (baton)\n.env\n.env.*\n"
                        + "".join(f"!{n}\n" for n in sorted(ENV_OK)))
            rep.fixed("env files added to .gitignore")
        else:
            rep.fail("env files (.env) not in .gitignore")
    else:
        rep.ok("env files are gitignored")
    wt = root.parent / ".worktrees" / root.name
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
        rep.ok(f"Small fixes spec is #{cfg['small_fixes_spec']}")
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


def is_guard_shim(path: str | None) -> bool:
    """Is this resolved `gh` Baton's guard shim (tools/agents/guard/gh in any checkout)?"""
    return bool(path) and Path(path).resolve().parts[-4:] == tuple(GUARD_DIR.split("/")) + ("gh",)


def guard_seen(root: Path, route: str) -> bool:
    """Did the guard run by `route` ("hook" or "path") in this repo? The marker is an empty file in
    the git common dir, written by guard/gh (keep the name in sync: a test checks)."""
    code, common = run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root)
    return code == 0 and (Path(common) / f"baton-guard-seen-{route}").exists()


def local_path_set(root: Path) -> bool:
    """Does .claude/settings.local.json already start env.PATH with the guard folder?"""
    try:
        env = json.loads((root / LOCAL_SETTINGS).read_text()).get("env", {})
        return str(env.get("PATH", "")).split(os.pathsep)[0] == str(root / GUARD_DIR)
    except (OSError, ValueError, AttributeError):
        return False


def ensure_claude_path(root: Path, rep: Report, fix: bool):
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
        rep.ok(f"Claude Code: {LOCAL_SETTINGS} puts the gh guard first on PATH")
    elif fix:
        rest = [d for d in os.environ.get("PATH", "").split(os.pathsep)
                if d and not is_guard_shim(str(Path(d) / "gh"))]
        env["PATH"] = os.pathsep.join([guard_dir] + rest)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(cfg, indent=2) + "\n")
        gi = root / ".gitignore"
        lines = gi.read_text().splitlines() if gi.exists() else []
        if LOCAL_SETTINGS not in lines:
            with gi.open("a") as g:
                g.write(("\n" if lines and lines[-1].strip() else "") + f"# Machine-local Claude Code settings (baton)\n{LOCAL_SETTINGS}\n")
        rep.fixed(f"{LOCAL_SETTINGS}: env.PATH starts with the gh guard (restart Claude Code to apply)")


def check_guard(root: Path, rep: Report, harness: str | None, fix: bool):
    """The gh guard is detected, not assumed: OK if `gh` on this PATH is the shim (any harness), else OK if
    Claude Code's PreToolUse hook has left its marker, else WARN with the way to put the shim on PATH."""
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


def find_project_root() -> Path:
    here = Path.cwd().resolve()
    code, common = run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=here)
    if code != 0:
        sys.exit("Not inside a git repo")
    main_top = Path(common).resolve().parent
    return main_top


def cmd_check(a, root: Path | None = None) -> int:
    root = root or find_project_root()
    rep = Report()
    here = Path.cwd().resolve()

    # 1. git
    code, top = run(["git", "rev-parse", "--show-toplevel"], cwd=here)
    if code == 0 and Path(top).resolve() == root:
        rep.ok("running at the repo's top level")
    elif code == 0 and Path(top).resolve().parent.parent == root.parent / ".worktrees":
        rep.ok(f"running in a worktree of {root.name}")
    elif code == 0:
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
    check_skills(root, rep)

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

    # 7. hooks (Claude Code)
    st = root / ".claude/settings.json"
    if st.exists() and "setup.py" in st.read_text() and "SessionStart" in st.read_text():
        rep.ok("Claude Code session-start hook present")
    else:
        rep.warn("Claude Code session-start hook missing (.claude/settings.json)")

    # 8. guard: detected, not assumed
    check_guard(root, rep, a.harness, a.fix)
    if not a.quick and not recorded and not is_guard_shim(shutil.which("gh")):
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


def check_skills(root: Path, rep: Report):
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
    resolved, missing = {}, []
    for name in cfg["required"] + cfg.get("optional", []):
        hit = next((d / name / "SKILL.md" for d in dirs if (d / name / "SKILL.md").exists()), None)
        if hit:
            resolved[name] = str(hit)
        elif name in cfg["required"]:
            missing.append(name)
    out = root / ".work" / "skills.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(resolved, indent=2) + "\n")
    if missing:
        rep.fail("required skills not found on disk: " + ", ".join(missing))
    else:
        rep.ok(f"{len(resolved)} skills resolved by path into .work/skills.json")


def finish(rep: Report, a, root: Path) -> int:
    if a.quick:
        print_quick(rep, a, root)
    else:
        rep.print(f"Setup check: {root}")
    return 1 if rep.failed else 0


def print_quick(rep: Report, a, root: Path):
    """Short block for the session-start hook; its output joins the agent's context."""
    cfg_path = root / "docs/agents/project.json"
    cfg = json.loads(cfg_path.read_text()) if cfg_path.exists() else {}
    role = ("Your role (orchestrator or implementer) comes from the owner or the orchestrator; "
            "sign as '<role> · <harness> · <model>'.")
    v = vstr(contract_version(root / CONTRACT))
    print(f"[agents] Contract {v}. Rules: AGENTS.md → docs/agents/contract.md. "
          f"All work: the bt-work skill. Temp files: .work/. {role}")
    for l, m in rep.lines:
        if l == "FIXED":
            print(f"[agents] Fixed: {m}")
    problems = [(l, m) for l, m in rep.lines if l in ("WARN", "FAIL")]
    if problems:
        print("[agents] Setup check: " + "; ".join(f"{l} {m}" for l, m in problems))
    else:
        print("[agents] Setup check: all OK.")


# --------------------------------------------------------------------------
# sync
# --------------------------------------------------------------------------

def cmd_sync(a) -> int:
    root = find_project_root()
    mpath = root / MANIFEST
    if not mpath.exists():
        sys.exit("Not installed here; run install from the master copy")
    man = json.loads(mpath.read_text())
    master = Path(a.master or man["master"]).resolve()
    if not (master / "template" / CONTRACT).exists():
        sys.exit(f"Master copy not found at {master}")
    local_v = contract_version(root / CONTRACT)
    master_v = contract_version(master / "template" / CONTRACT)
    if master_v and local_v and master_v[0] > local_v[0] and not a.accept_major:
        print(f"Contract {vstr(local_v)} → {vstr(master_v)} is a MAJOR update (roles, merging, spending or "
              f"who decides what changed). Ask the owner, then re-run with --accept-major.")
        return 1
    updated, added, conflicts, removed = [], [], [], []
    files = dict(man.get("files", {}))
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
    print(f"Contract {vstr(local_v)} → {vstr(contract_version(root / CONTRACT))}: {len(updated)} updated, "
          f"{len(added)} added, {len(removed)} removed, {len(conflicts)} left alone (edited by hand).")
    for rel in removed:
        print(f"  removed  {rel} (retired from the master copy)")
    for rel in updated:
        print(f"  updated  {rel}")
    for rel in added:
        print(f"  added    {rel}")
    for rel in conflicts:
        print(f"  CONFLICT {rel}: edited by hand; move the project-specific part to docs/agents/project.md, "
              f"then delete the file and re-run sync")
    return 1 if conflicts else 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="setup.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("install"); s.add_argument("--project", required=True)
    s.add_argument("--verify")
    s.add_argument("--fix", action="store_true", help="also apply labels to GitHub")
    s = sub.add_parser("check"); s.add_argument("--quick", action="store_true")
    s.add_argument("--fix", action="store_true"); s.add_argument("--harness")
    s = sub.add_parser("sync"); s.add_argument("--master"); s.add_argument("--accept-major", action="store_true")
    a = p.parse_args(argv)
    if a.cmd == "install":
        return cmd_install(a)
    if a.cmd == "check":
        return cmd_check(a)
    return cmd_sync(a)


if __name__ == "__main__":
    sys.exit(main())

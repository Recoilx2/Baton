"""Paths, versions and git facts every setup command shares."""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

from harness import common_dir

MANIFEST = "docs/agents/.contract-manifest.json"
CONTRACT = "docs/agents/contract.md"
# Copied once, then owned by the project; never synced or overwritten.
PROJECT_OWNED = {"docs/agents/project.json", "docs/agents/project.md", "CODING_STANDARDS.md"}
SKIP_DIRS = {".git", ".work", "node_modules", ".venv", "venv", "env", "__pycache__", ".worktrees"}
AGENTS_MARKERS = ("# Agent rules", "ticket.py next")   # both are in Baton's template AGENTS.md


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args, cwd=None) -> tuple[int, str]:
    try:
        r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    except OSError as e:                      # the program isn't there
        return 127, str(e)
    return r.returncode, (r.stdout or r.stderr).strip()


def contract_version(path: Path) -> tuple[int, int, int] | None:
    """(major, minor, patch); a version written a.b has patch 0."""
    if not path.exists():
        return None
    m = re.search(r"Contract-Version:\s*(\d+)\.(\d+)(?:\.(\d+))?", path.read_text())
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)) if m else None


def vstr(v) -> str:
    return (f"{v[0]}.{v[1]}" + (f".{v[2]}" if len(v) > 2 and v[2] else "")) if v else "none"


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
    common = common_dir(root).resolve()
    return common.parent if common.name == ".git" else root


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
    dirty = run(["git", "status", "--porcelain", "--untracked-files=all", "--", "template"], cwd=master)[1]
    return out + ("+local-changes" if dirty else "")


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


def find_project_root(project: str | None = None, prefer_here: bool = False) -> Path:
    """--project's folder; else the main checkout, unless only the cwd's worktree is installed (or prefer_here and it is)."""
    if project:
        return project_top(Path(project))
    here = Path.cwd().resolve()
    code, common = run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=here)
    if code != 0:
        sys.exit("Not inside a git repo")
    main_top = Path(common).resolve().parent
    code, top = run(["git", "rev-parse", "--show-toplevel"], cwd=here)
    if code == 0 and (prefer_here or not (main_top / MANIFEST).exists()) and (Path(top) / MANIFEST).exists():
        return Path(top).resolve()
    return main_top


PROGRESS_FROM = (7, 7)   # a project set up under an older contract counts as finished: its setup had no later steps to check


def scrub(text: str) -> str:
    """Text safe to print: `https://user:token@host/x` becomes `https://host/x`."""
    return re.sub(r"(?<=://)[^/@\s]*@", "", text)


def agents_md_is_projects_own(root: Path) -> bool:
    """AGENTS.md exists and lacks Baton's markers (it carries both)."""
    f = root / "AGENTS.md"
    return f.exists() and not all(m in f.read_text(errors="replace") for m in AGENTS_MARKERS)
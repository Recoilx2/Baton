"""`uninstall`: undo install from the manifest and fixed rules, never from a list of its own."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

from .base import MANIFEST, PROJECT_OWNED, destinations, main_checkout, project_top, run, sha, worktree_folder
from .gitignore import LOCAL_SETTINGS, strip_gitignore
from .guard import GUARD_DIR, HOOKS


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
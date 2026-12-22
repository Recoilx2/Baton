"""`install` and `sync`: copy the template into a project, and pull a newer master contract."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import sys
from pathlib import Path

from .base import (
    CONTRACT, MANIFEST, PROGRESS_FROM, PROJECT_OWNED, SKILL_DESTS, contract_version, destinations,
    master_commit, master_repo, project_top, read_origin, run, scrub, sha, template_files, vstr,
)
from .checks import cmd_check
from .gitignore import ensure_folders
from .guard import ensure_claude_path, ensure_hooks
from .project import correct_main_branch, mark_finished, migrate_project_json
from .report import Report


VERIFY_WORKFLOW = ".github/workflows/verify.yml"      # retired in 8.93.2; written by an older `setup ci --write`


def origin_state(root: Path) -> tuple[str, str]:
    """(origin's default branch, "new" | "existing"): "new" when origin has no branches yet (the branch is then main)."""
    state = read_origin(root)
    if isinstance(state, str):
        sys.exit(f"Can't read origin ({scrub(state)[:300]}): fix access to it (step 1), then run install again.")
    return state


def cmd_install(a) -> int:
    master = Path(__file__).resolve().parents[4]   # <master>/template/tools/agents/setup/lifecycle.py
    if not (master / "template" / CONTRACT).exists():
        sys.exit("install runs from the master copy (baton/template/tools/agents/setup)")
    proj = project_top(Path(a.project))
    manifest_path = proj / MANIFEST
    if manifest_path.exists():
        sys.exit("Already installed. Use `python3 tools/agents/setup sync` in the project.")
    origin_branch, origin_mode = origin_state(proj)       # before anything is copied
    created = {"preexisting": [],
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


def standards_rules(path: Path) -> list[str]:
    """Rule lines in CODING_STANDARDS.md: bullets outside comments."""
    text = re.sub(r"<!--.*?-->", "", path.read_text(), flags=re.S) if path.exists() else ""
    return [l for l in text.splitlines() if re.match(r"^\s*[-*]\s+\S", l)]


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


def drop_file(root: Path, f: Path) -> None:
    """Delete a file and the folders it leaves empty, up to the project's top."""
    f.unlink()
    for d in f.parents:
        if d == root or any(d.iterdir()):
            break
        d.rmdir()


def cmd_sync(a) -> int:
    # The checkout it runs in, never another one: a worktree made because the main checkout is busy must not
    # have its sync land on the owner's uncommitted edits there.
    code, top = run(["git", "rev-parse", "--show-toplevel"])
    root = project_top(Path(top if code == 0 else "."))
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
            drop_file(root, f)
        files.pop(rel)
        removed.append(rel)
    notes = []
    wrote = created.get("files", {})              # before 8.93.2, `setup ci --write` recorded the workflow it wrote here
    if (rec := wrote.pop(VERIFY_WORKFLOW, None)) is not None:
        f = root / VERIFY_WORKFLOW
        if f.exists() and sha(f) == rec.get("after"):
            drop_file(root, f)
            removed.append(VERIFY_WORKFLOW)
        elif f.exists():
            notes.append(f"  NOTE {VERIFY_WORKFLOW} was edited by hand, so sync left it; Baton no longer installs "
                         "GitHub Actions workflows, so it is yours now")
    if not wrote:
        created.pop("files", None)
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
    src_dir = master / "skills/bt-setup"             # a checked-in copy of the setup skill is outside the manifest
    for d in SKILL_DESTS:
        local = root / d / "skills/bt-setup"
        for src in sorted(src_dir.rglob("*")) if local.is_dir() and src_dir.is_dir() else []:
            dst = local / src.relative_to(src_dir)
            if src.is_file() and "__pycache__" not in src.parts and (not dst.exists() or sha(dst) != sha(src)):
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                updated.append(str(dst.relative_to(root)))
    man.update(files=files, contract_version=vstr(contract_version(root / CONTRACT)), master=str(master),
               master_commit=master_commit(master), master_repo=master_repo(master),
               synced=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
    mpath.write_text(json.dumps(man, indent=2) + "\n")
    new_v = vstr(contract_version(root / CONTRACT))
    mine = root / "tools/agents/setup"
    if mine.resolve() == Path(__file__).resolve().parent and any(r.startswith("tools/agents/setup/") for r in updated + added):
        # This process still runs the old code; a second run does the steps the new version added.
        print_sync_summary(vstr(local_v), new_v, updated, added, removed, conflicts, notes)
        print("  setup itself changed; re-running sync with the new copy.")
        if finished_before:
            mark_finished(root, master)               # the re-run can't tell it was older
        sys.stdout.flush()
        os.execv(sys.executable, [sys.executable, str(mine), *sys.argv[1:]])
    key_lines = notes + migrate_project_json(root, master)
    key_lines += correct_main_branch(root)
    if finished_before:
        key_lines += mark_finished(root, master)
    ign = Report()
    ensure_folders(root, ign)
    key_lines += [f"  gitignore {m}" for l, m in ign.lines if l == "FIXED"]
    print_sync_summary(vstr(local_v), new_v, updated, added, removed, conflicts, key_lines)
    return 1 if conflicts else 0
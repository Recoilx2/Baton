"""`progress`: is setup finished on origin? Reads git only."""
from __future__ import annotations

import json

from .base import MANIFEST, PROGRESS_FROM, find_project_root, run, scrub, vstr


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
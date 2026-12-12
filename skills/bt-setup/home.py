#!/usr/bin/env python3
"""Find or refresh the Baton checkout and print its absolute path on the last line.

Route B: the checkout this script sits in (two folders up has template/ and
skills/bt-setup/); it is never pulled, only checked against its upstream.
Otherwise $BATON_HOME or ~/.cache/baton, cloned from ${BATON_REPO:-Recoilx2/Baton}
(BATON_CLONE_CMD replaces "gh repo clone") and fast-forwarded when clean on its default branch.
"""
import os
import shlex
import subprocess
import sys
from pathlib import Path


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True)


def checkout_here():
    root = Path(__file__).resolve().parents[2]      # resolve: an installed copy is a link into ~/.agents
    ok = (root / "template").is_dir() and (root / "skills" / "bt-setup").is_dir()
    return root if ok else None


def differs_from(home):
    """True when this folder's SKILL.md or home.py is not the same as <home>/skills/bt-setup/'s."""
    mine, theirs = Path(__file__).resolve().parent, home / "skills" / "bt-setup"
    def read(p):
        return p.read_bytes() if p.is_file() else None
    return any(read(mine / n) != read(theirs / n) for n in ("SKILL.md", "home.py"))


def default_branch(path):
    r = git(path, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if r.returncode == 0 and r.stdout.strip():
        return r.stdout.strip().split("/", 1)[-1]
    for name in ("main", "master"):
        if git(path, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{name}").returncode == 0:
            return name
    return None


def refresh(path):
    """Return a refusal reason, or None after a fast-forward."""
    if git(path, "status", "--porcelain").stdout.strip():
        return f"{path} has local changes; commit or clear them, or set BATON_HOME elsewhere"
    want, have = default_branch(path), git(path, "branch", "--show-current").stdout.strip()
    if want is None:
        return f"{path}: could not determine the default branch (no origin/HEAD, no main or master); run git -C {path} remote set-head origin --auto, or set BATON_HOME elsewhere"
    if have != want:
        return f"{path} is on {have or 'a detached HEAD'}, not the default branch {want}; switch it or set BATON_HOME elsewhere"
    r = git(path, "pull", "--ff-only")
    if r.returncode == 0:
        return None
    # Upstream history was rewritten: this clean copy is never worked in, so move it to upstream and keep the
    # old tip on a branch. A fetch that fails (the network) still refuses.
    old = git(path, "rev-parse", "--short", "HEAD").stdout.strip()
    if (git(path, "fetch", "--quiet", "origin", want).returncode == 0
            and git(path, "branch", "-f", f"before-rewrite-{old}").returncode == 0
            and git(path, "reset", "--hard", "--quiet", f"origin/{want}").returncode == 0):
        print(f"note: {path} couldn't fast-forward (upstream history was rewritten); moved it to origin/{want}, "
              f"the old tip is on before-rewrite-{old}", file=sys.stderr)
        return None
    return f"git pull --ff-only failed in {path}: {(r.stderr.strip().splitlines() or ['no detail'])[-1]}"


def note_if_behind(path):
    if git(path, "fetch", "--quiet").returncode != 0:
        return
    r = git(path, "rev-list", "--count", "HEAD..@{upstream}")
    if r.returncode == 0 and r.stdout.strip() not in ("", "0"):
        print(f"note: {path} is {r.stdout.strip()} commit(s) behind its upstream; run git pull there", file=sys.stderr)


def main():
    here = checkout_here()
    if here:
        note_if_behind(here)
        print(here)
        return 0
    repo = os.environ.get("BATON_REPO") or "Recoilx2/Baton"
    home = Path(os.environ.get("BATON_HOME") or Path.home() / ".cache" / "baton").expanduser().resolve()
    if home.exists():
        why = refresh(home)
        if why:
            print(why, file=sys.stderr)
            return 1
    else:
        cmd = shlex.split(os.environ.get("BATON_CLONE_CMD") or "gh repo clone")
        home.parent.mkdir(parents=True, exist_ok=True)
        if subprocess.run([*cmd, repo, str(home)], stdout=sys.stderr).returncode != 0:
            print(f"could not clone {repo} to {home}", file=sys.stderr)
            return 1
    home = home.resolve()
    if differs_from(home):
        print(f"This installed bt-setup differs from Baton's: follow {home}/skills/bt-setup/SKILL.md for this run, "
              f"and update the install with: npx skills add {repo} --skill bt-setup -g")
    print(home)
    return 0


if __name__ == "__main__":
    sys.exit(main())

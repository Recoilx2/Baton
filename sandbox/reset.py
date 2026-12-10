#!/usr/bin/env python3
"""Save the current run's evidence, then (once the old repo is deleted by hand) recreate <owner>/pantry from seed/.

Never deletes anything. Run it in your normal terminal (your own gh login), not the sandbox shell.
"""
import argparse
import datetime
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DESCRIPTION = "A small command-line pantry tracker"
LISTS = {
    "issues": ["issue", "list", "--state", "all", "--limit", "1000", "--json",
               "number,title,state,labels,body,comments,createdAt,closedAt"],
    "prs": ["pr", "list", "--state", "all", "--limit", "1000", "--json",
            "number,title,state,body,comments,reviews,headRefName,baseRefName,createdAt,mergedAt"],
    "runs": ["run", "list", "--limit", "500", "--json",
             "databaseId,name,status,conclusion,event,headBranch,createdAt,updatedAt"],
}


def run(argv, cwd=None, dry=False, check=True):
    if dry:
        print("would run:", " ".join(argv))
        return ""
    done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
    if check and done.returncode:
        sys.exit("%s failed: %s" % (" ".join(argv[:3]), done.stderr.strip()))
    return done.stdout + (done.stderr if not check else "")


def exists(repo):
    done = subprocess.run(["gh", "repo", "view", repo, "--json", "name"], capture_output=True, text=True)
    if done.returncode == 0:
        return True
    if "Could not resolve to a Repository" in done.stderr:
        return False
    sys.exit("could not check %s: %s" % (repo, done.stderr.strip()))


def save_evidence(repo, checkout, dry):
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = HERE / "runs" / stamp
    print("saving evidence to", out)
    if not dry:
        out.mkdir(parents=True)
    for name, argv in LISTS.items():
        text = run(["gh", "-R", repo] + argv, dry=dry)
        if not dry:
            (out / (name + ".json")).write_text(json.dumps(json.loads(text), indent=2))
    ticket = checkout / "tools" / "agents" / "ticket.py"
    audit = run([sys.executable, str(ticket), "audit"], cwd=checkout, dry=dry, check=False) if (dry or ticket.exists()) \
        else "no checkout at %s: audit not run\n" % checkout
    pointers = (
        "relay logs:       %s/.work/relay/<identity>/<seq>.log\n"
        "orchestrator:     in the sandbox shell, `opencode session export <sessionID>` > %s/orchestrator-session.json\n"
        "                  (`opencode session list` shows the ID)\n"
        "project record:   %s/docs/agents/project.md, docs/agents/.contract-manifest.json\n" % (checkout, out, checkout))
    if not dry:
        (out / "audit.txt").write_text(audit)
        (out / "pointers.txt").write_text(pointers)
    return stamp


def main():
    who = subprocess.run(["gh", "api", "user", "--jq", ".login"], capture_output=True, text=True).stdout.strip()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--owner", default=who, help="GitHub account (default: the gh user)")
    ap.add_argument("--checkout", default="/workspace/pantry", help="local clone of the repo, for ticket.py audit")
    ap.add_argument("--dry-run", action="store_true", help="print what would happen; write and create nothing")
    a = ap.parse_args()
    if not a.owner:
        sys.exit("no --owner and no gh login")
    repo = "%s/pantry" % a.owner
    if exists(repo):
        stamp = save_evidence(repo, Path(a.checkout), a.dry_run)
        print("pantry still exists. Delete it at https://github.com/%s/settings (Danger Zone → Delete), "
              "then run the reset again. This run's evidence is saved in sandbox/runs/%s/." % (repo, stamp))
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        if a.dry_run:
            print("would create public repo %s (%s) and push sandbox/seed/ as the initial commit on main" % (repo, DESCRIPTION))
        else:
            shutil.copytree(HERE / "seed", tmp, dirs_exist_ok=True)
            run(["git", "init", "-q", "-b", "main"], cwd=tmp)
            run(["git", "add", "-A"], cwd=tmp)
            run(["git", "commit", "-q", "-m", "Initial commit"], cwd=tmp)
            run(["gh", "repo", "create", repo, "--public", "--description", DESCRIPTION, "--source", tmp, "--push"])
    print("Next: git clone https://github.com/%s %s, then follow sandbox/README.md step 2." % (repo, a.checkout))
    return 0


if __name__ == "__main__":
    sys.exit(main())

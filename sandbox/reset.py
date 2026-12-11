#!/usr/bin/env python3
"""Save the current run's evidence, then (once the old repo is deleted by hand) recreate <owner>/baton-pantry from seed/.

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
REPO_NAME = "baton-pantry"      # test repos are named for the project they test; the program inside stays `pantry`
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
        "relay logs:       relay/<identity>/<seq>.log (copied from %s/.work/relay)\n"
        "orchestrator:     orchestrator-session-<id>.json and subagent-session-<id>.json (owner_bot.py's `opencode session export`),\n"
        "                  owner-bot.jsonl (transcript), work/ (the clone's whole .work: review files, receipts, smoke),\n"
        "                  gh-calls.log (the guard's call log), meta.json (branch, commit, models); all from sandbox/.run/\n"
        "                  if a run was driven by hand, add the export by hand: `opencode session export <sessionID>`\n"
        "project record:   %s/docs/agents/project.md, docs/agents/.contract-manifest.json\n" % (checkout, checkout))
    if not dry:
        (out / "audit.txt").write_text(audit)
        (out / "pointers.txt").write_text(pointers)
        work = checkout / ".work"
        for src, dst in [(work / "relay", out / "relay"), (work / "watch", out / "watch"), (work, out / "work"), (HERE / ".run", out)]:
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=True)
        for log in work.glob("*.log"):              # a guard call log written into .work, if any
            shutil.copy(log, out / log.name)
    return stamp


def main():
    who = subprocess.run(["gh", "api", "user", "--jq", ".login"], capture_output=True, text=True).stdout.strip()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--owner", default=who, help="GitHub account (default: the gh user)")
    ap.add_argument("--checkout", default="/workspace/baton-pantry", help="local clone of the repo, for ticket.py audit")
    ap.add_argument("--evidence-only", action="store_true", help="save evidence and exit 0; create nothing (run.sh's step 5)")
    ap.add_argument("--no-evidence", action="store_true", help="if the repo exists, just stop with the delete message (run.sh's step 1)")
    ap.add_argument("--dry-run", action="store_true", help="print what would happen; write and create nothing")
    a = ap.parse_args()
    if not a.owner:
        sys.exit("no --owner and no gh login")
    repo = "%s/%s" % (a.owner, REPO_NAME)
    if a.evidence_only:
        save_evidence(repo, Path(a.checkout), a.dry_run)
        return 0
    if exists(repo):
        stamp = "" if a.no_evidence else save_evidence(repo, Path(a.checkout), a.dry_run)
        print("%s still exists. Delete it at https://github.com/%s/settings (Danger Zone → Delete), then run again.%s"
              % (REPO_NAME, repo, " This run's evidence is saved in sandbox/runs/%s/." % stamp if stamp else ""))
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
    print("Created %s. Next: clone it to %s (run.sh does this), then the branch checkout." % (repo, a.checkout))
    return 0


if __name__ == "__main__":
    sys.exit(main())

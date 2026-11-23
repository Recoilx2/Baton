#!/usr/bin/env python3
"""Record the SHAPES of what real `gh` returns, for tests/test_fake_drift.py.

Run by hand, with network access and `gh` logged in, from a checkout of the
sandbox repo:

    python3 tests/record_gh_shapes.py [--sandbox /workspace/baton-sandbox] [--probe-comment]

It runs each read-command shape that ticket.py, mirror.py and relay.py issue
against Recoilx2/baton-sandbox, reduces every JSON result to keys and JSON
types (a list becomes the merged shape of its elements), and writes
tests/fixtures/gh_shapes.json. Values are never written: no bodies, logins,
URLs or titles. The script checks its own output for that before saving.

--probe-comment posts ONE signed comment on sandbox issue 96, records the regex its
stdout matches (not the URL), then deletes the comment; a failed delete is an error.
Without the flag the stored pattern is kept.

Shape grammar: "string"|"number"|"boolean"|"null" (joined with "|" when a field
varies), {"object": {key: shape}}, {"list": shape-or-null} (null = empty list).
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = "Recoilx2/baton-sandbox"
ISSUE, PR = 96, 98
OUT = Path(__file__).parent / "fixtures" / "gh_shapes.json"
COMMENT_BODY = "shape probe\n\n— orchestrator"      # signed on its own last line, so `next` never reads it as an owner reply
COMMENT_PATTERN = r"^https://github\.com/[^/\s]+/[^/\s]+/issues/\d+#issuecomment-\d+$"
SCALARS = {"string", "number", "boolean", "null"}

ISSUE_FIELDS = ["number,title,body,labels,comments,state,stateReason,createdAt,updatedAt"]
PR_FIELDS = "number,title,body,comments,files,headRefName,headRefOid,baseRefName,state,mergeCommit,mergedAt"

# name -> argv; {ISSUE}, {PR}, {REPO} are filled in here and by the drift test.
COMMANDS = {
    "issue_view": ["gh", "issue", "view", "{ISSUE}", "--json", ISSUE_FIELDS[0]],
    "issue_view_comments": ["gh", "issue", "view", "{ISSUE}", "--json", "comments"],
    "pr_view": ["gh", "pr", "view", "{PR}", "--json", PR_FIELDS],
    "pr_view_comments": ["gh", "pr", "view", "{PR}", "--json", "comments"],
    "issue_list": ["gh", "issue", "list", "--state", "all", "--limit", "50", "--json", ISSUE_FIELDS[0]],
    "pr_list": ["gh", "pr", "list", "--state", "all", "--limit", "50", "--json", PR_FIELDS],
    "pr_list_heads": ["gh", "pr", "list", "--state", "all", "--limit", "50", "--json", "headRefName"],
    "pr_checks": ["gh", "pr", "checks", "{PR}", "--json", "name,bucket"],
    "label_list": ["gh", "label", "list", "--limit", "200", "--json", "name,color,description"],
    "repo_view": ["gh", "repo", "view", "--json", "nameWithOwner"],
    "api_issues": ["gh", "api", "repos/{REPO}/issues?state=all&sort=updated&direction=asc&page=1&per_page=5"],
    "api_comments": ["gh", "api", "repos/{REPO}/issues/comments?sort=updated&direction=asc&page=1&per_page=5"],
    "api_pulls": ["gh", "api", "repos/{REPO}/pulls?state=all&sort=updated&direction=desc&page=1&per_page=5"],
    "api_timeline": ["gh", "api", "repos/{REPO}/issues/{ISSUE}/timeline", "--paginate"],
    "api_blocked_by": ["gh", "api", "repos/{REPO}/issues/{ISSUE}/dependencies/blocked_by"],
    "api_blocking": ["gh", "api", "repos/{REPO}/issues/{ISSUE}/dependencies/blocking"],
    "api_probe": ["gh", "api", "-i", "-H", "If-None-Match: \"none\"",
                  "repos/{REPO}/issues?state=all&sort=updated&direction=desc&per_page=1"],
}


def jtype(v) -> str:
    return ("null" if v is None else "boolean" if isinstance(v, bool)
            else "number" if isinstance(v, (int, float)) else "string")


def merge(a, b):
    """Merge two shapes (None = nothing seen yet)."""
    if a is None:
        return b
    if b is None:
        return a
    if isinstance(a, str) and isinstance(b, str):
        return "|".join(sorted(set(a.split("|")) | set(b.split("|"))))
    if isinstance(a, dict) and isinstance(b, dict):
        if "object" in a and "object" in b:
            keys = {}
            for k in sorted(set(a["object"]) | set(b["object"])):
                keys[k] = merge(a["object"].get(k), b["object"].get(k))
            return {"object": keys}
        if "list" in a and "list" in b:
            return {"list": merge(a["list"], b["list"])}
    # mixed kinds (e.g. null and an object): keep the structured one, note null-ability
    s, o = (a, b) if isinstance(a, str) else (b, a)
    if isinstance(s, str) and isinstance(o, dict):
        return {**o, "nullable": "null" in s.split("|")}
    return a


def shape(v):
    if isinstance(v, dict):
        return {"object": {k: shape(x) for k, x in sorted(v.items())}}
    if isinstance(v, list):
        acc = None
        for x in v:
            acc = merge(acc, shape(x))
        return {"list": acc}
    return jtype(v)


def audit(s, path="$"):
    """A shape holds only type names and key names; anything else is a leak."""
    if isinstance(s, str):
        assert set(s.split("|")) <= SCALARS, f"value-like string at {path}: {s!r}"
    elif isinstance(s, dict):
        for k, x in s.items():
            if k == "nullable":
                assert isinstance(x, bool), path
            elif k == "object":
                for kk, xx in x.items():
                    audit(xx, f"{path}.{kk}")
            elif k == "list":
                if x is not None:
                    audit(x, path + "[]")
            else:
                raise AssertionError(f"unknown shape key {k!r} at {path}")
    elif s is not None:
        raise AssertionError(f"bad shape at {path}")


def comment_id(url):
    m = re.search(r"#issuecomment-(\d+)$", url)
    if not m:
        raise ValueError("not a comment URL")
    return m.group(1)


def delete_comment(url, sandbox):
    code, _, err = run(["gh", "api", "-X", "DELETE", f"repos/{REPO}/issues/comments/{comment_id(url)}"], sandbox)
    if code != 0:
        sys.exit(f"could not delete the probe comment {url}; delete it by hand: {err.strip()[:200]}")


def fill(argv):
    return [a.replace("{ISSUE}", str(ISSUE)).replace("{PR}", str(PR)).replace("{REPO}", REPO) for a in argv]


def run(argv, cwd, input=None):
    r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, input=input)
    return r.returncode, r.stdout, r.stderr


def parse_stream(text):
    """gh api --paginate prints one JSON document per page, back to back."""
    dec, i, out = json.JSONDecoder(), 0, []
    while i < len(text):
        while i < len(text) and text[i].isspace():
            i += 1
        if i >= len(text):
            break
        v, i = dec.raw_decode(text, i)
        out.extend(v if isinstance(v, list) else [v])
    return out


def record(name, argv, cwd):
    code, out, err = run(fill(argv), cwd)
    if name == "pr_checks" and code in (1, 8):
        pass                                       # failing or pending checks still print JSON
    elif code != 0:
        sys.exit(f"{name}: exit {code}: {err.strip()[:200]}")
    if name == "api_probe":
        head, _, body = out.replace("\r\n", "\n").partition("\n\n")
        lines = head.splitlines()
        return {"status": re.match(r"HTTP/\S+ (\d{3})", lines[0]).group(1),
                "headers": sorted({l.split(":", 1)[0].strip().lower() for l in lines[1:] if ":" in l}),
                "body": shape(parse_stream(body))}
    if name.startswith("api_") and "--paginate" in argv:
        return shape(parse_stream(out))
    return shape(json.loads(out)) if out.strip() else shape(None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sandbox", default="/workspace/baton-sandbox")
    ap.add_argument("--probe-comment", action="store_true",
                    help=f"post one comment on sandbox issue {ISSUE} to record gh's stdout pattern")
    a = ap.parse_args()
    data = json.loads(OUT.read_text()) if OUT.exists() else {}
    if a.probe_comment:
        code, out, err = run(["gh", "issue", "comment", str(ISSUE), "--body-file", "-"], a.sandbox, COMMENT_BODY)
        if code != 0:
            sys.exit(f"comment failed: {err.strip()[:200]}")
        last = out.strip().splitlines()[-1]
        if not re.match(COMMENT_PATTERN, last):
            sys.exit("gh issue comment printed something that is not a comment URL")
        data["comment_stdout_pattern"] = COMMENT_PATTERN     # the regex, never the URL
    try:
        data["commands"] = {n: {"argv": argv, "shape": record(n, argv, a.sandbox)} for n, argv in COMMANDS.items()}
    finally:
        if a.probe_comment:
            delete_comment(last, a.sandbox)          # after the comment shapes are recorded, even if recording failed
    for n, c in data["commands"].items():
        audit(c["shape"]["body"] if n == "api_probe" else c["shape"], n)
    OUT.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    print(f"wrote {OUT} ({len(data['commands'])} commands)")


if __name__ == "__main__":
    main()

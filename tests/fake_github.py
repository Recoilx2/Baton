"""An in-memory GitHub and git for scenario tests.

FakeGitHubRunner answers the exact `gh` and `git` commands ticket.py runs,
keeping state: issues, PRs, labels, comments, blocking edges, a label
timeline, branches as sets of commits, and a clock that moves forward on
every write. Unknown commands raise, so a new command in ticket.py can't
silently pass.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path

import ticket


class FakeGitHub:
    def __init__(self):
        self.now = dt.datetime(2026, 11, 13, 9, 0, tzinfo=dt.timezone.utc)
        self.items: dict[int, dict] = {}   # issues and PRs share one number space
        self.labels: dict[str, dict] = {}
        self.branches: dict[str, set[str]] = {"main": {"c0"}}
        self.heads: dict[str, str] = {"main": "c0"}
        self.commit_time: dict[str, str] = {"c0": self.iso()}
        self.next = 1
        self.local_branches: set[str] = set()
        self.worktrees: list[tuple[str, str]] = []
        self.checks: dict[int, list[dict]] = {}   # PR number → gh pr checks rows
        self.ancestors: dict[str, set[str]] = {"c0": {"c0"}}  # commit → all its ancestors, itself included
        self.commit_files: dict[str, list[str]] = {}         # commit → paths it adds or changes
        self.branch_files: dict[str, list[str]] = {}         # branch → paths it adds or changes against main
        self.main_files: set[str] = set()                    # paths origin/main has
        self.notifications: list[str] = []
        self.notify_env: list[str] = []             # BATON_MESSAGE passed to notify_command
        self.deleted_remote: list[str] = []       # remote branches deleted through the API
        self.delete_fails = False                 # make deleting a remote branch fail
        self.dependencies_fail = False            # make reading an issue's native blocked-by edges fail
        self.merge_conflict = False               # merging the base into a PR branch conflicts
        self.merge_alters_patch = False           # ... or changes the PR's own diff
        self.verify_fails = False                 # the verify command fails on the merged result
        self.verify_output = ""                   # what a passing verify prints (its last line is recorded)
        self.scratch: dict[str, dict] = {}        # scratch worktrees made by `merge`
        self.probes = 0                           # conditional probe calls answered
        self.list_calls = 0                       # GraphQL gh issue/pr list calls (the budget the copy saves)
        self.dirty = ""                           # what `git -C <worktree> status --porcelain` prints
        self.auto_close = True                    # GitHub closes 'Closes #n' on a main merge
        self.checks_code = 0                      # gh pr checks exit code (1 failed or no checks, 8 pending)
        self.checks_err = ""                      # stderr from a failed gh pr checks
        self.contract_versions: dict[str, str] = {}   # branch → Contract-Version, for `git show`
        self.last_env: dict[str, str] = {}        # the env the last non-dry command would run with
        self.fetch_fails = False                  # make `git fetch origin <base> <head>` fail
        self.runs: dict[str, list[dict]] = {}     # commit → its Actions runs (id, name, status, conclusion)
        self.reruns: list[str] = []               # run ids `gh run rerun <id> --failed` was called for

    # clock -----------------------------------------------------------------
    def iso(self) -> str:
        return self.now.isoformat().replace("+00:00", "Z")

    def tick(self, minutes: float = 1):
        self.now += dt.timedelta(minutes=minutes)

    # helpers used by scenarios -------------------------------------------
    def commit(self, branch: str, base: str | None = None, files: list[str] | None = None) -> str:
        self.tick()
        if branch not in self.branches:
            self.branches[branch] = set(self.branches[base or "main"])
        sha = hashlib.sha1(f"{branch}{self.now}".encode()).hexdigest()[:12]
        self.ancestors[sha] = set(self.branches[branch]) | {sha}
        if files:
            self.commit_files[sha] = list(files)
        self.branches[branch].add(sha)
        self.heads[branch] = sha
        self.commit_time[sha] = self.iso()
        return sha

    def merge_in(self, branch: str, other: str):
        """`git merge origin/<other>` into branch: a merge commit, no rewrite."""
        self.branches[branch] |= self.branches[other]
        self.commit(branch)

    def open_pr(self, title: str, body: str, head: str, base: str) -> int:
        self.tick()
        n = self.next; self.next += 1
        self.items[n] = {"kind": "pr", "number": n, "title": title, "body": body, "state": "OPEN",
                         "headRefName": head, "baseRefName": base, "comments": [],
                         "mergeCommit": None, "mergedAt": None, "createdAt": self.iso()}
        return n

    def raw_label(self, n: int, name: str):
        """A label change made outside ticket.py (what the guard exists to stop)."""
        self.tick()
        self.items[n]["labels"].add(name)
        self.items[n]["events"].append({"event": "labeled", "label": {"name": name}, "created_at": self.iso()})

    def new_comment(self, n: int, body: str) -> dict:
        """A comment as gh shows it, with the `url` GitHub gives each one."""
        self.comment_seq = getattr(self, "comment_seq", 0) + 1
        kind = "pull" if self.items.get(n, {}).get("kind") == "pr" else "issues"
        return {"body": body, "createdAt": self.iso(),
                "url": f"https://github.com/o/demo/{kind}/{n}#issuecomment-{self.comment_seq}"}

    def raw_comment(self, n: int, body: str):
        self.tick()
        self.items[n]["comments"].append(self.new_comment(n, body))

    # views ---------------------------------------------------------------
    def issue_view(self, n: int) -> dict:
        i = self.items[n]
        return {"number": n, "title": i["title"], "body": i["body"], "state": i["state"],
                "createdAt": i["createdAt"],
                "stateReason": i.get("stateReason"), "labels": [{"name": l} for l in sorted(i["labels"])],
                "comments": list(i["comments"]), "updatedAt": i["comments"][-1]["createdAt"] if i["comments"] else self.iso()}

    def pr_view(self, n: int) -> dict:
        p = self.items[n]
        return {"number": n, "title": p["title"], "body": p["body"], "state": p["state"],
                "headRefName": p["headRefName"], "headRefOid": p.get("mergedHead") or self.heads.get(p["headRefName"]),
                "baseRefName": p["baseRefName"], "comments": list(p["comments"]),
                "files": [{"path": f, "additions": 0, "deletions": 0, "changeType": "MODIFIED"}
                          for f in p.get("files") or []],
                "mergeCommit": p["mergeCommit"], "mergedAt": p["mergedAt"], "createdAt": p.get("createdAt"),
                "mergeable": p.get("mergeable", "MERGEABLE")}       # a test sets item["mergeable"] = "CONFLICTING"

    def updated_at(self, item: dict) -> str:
        """What GitHub's `updated_at` would say: the latest thing that happened to the item."""
        times = [item.get("createdAt", ""), item.get("touched", ""), item.get("mergedAt") or ""]
        times += [c["createdAt"] for c in item["comments"]] + [e["created_at"] for e in item.get("events", [])]
        return max(times)

    def etag(self) -> str:
        """The probe's tag: every write ticks the clock and touches the item, so
        the most recently updated issue (or PR) changes on any real change."""
        newest = sorted(self.items.values(),
                        key=lambda i: (self.updated_at(i), i["number"]), reverse=True)[:1]
        seed = ",".join(f"{i['number']}:{self.updated_at(i)}" for i in newest)
        return '"' + hashlib.sha1(seed.encode()).hexdigest()[:16] + '"'

    # REST shapes (what gh api returns, before ticket.py's mirror reshapes them)
    def rest_comment(self, n: int, c: dict) -> dict:
        return {"id": int(hashlib.sha1(f"{n}:{c['createdAt']}:{c['body']}".encode()).hexdigest()[:12], 16),
                "issue_url": f"https://api.github.com/repos/o/demo/issues/{n}",
                "body": c["body"], "created_at": c["createdAt"], "updated_at": c["createdAt"],
                "html_url": c.get("url", ""), "user": {"login": "o"}}

    def rest_issue(self, i: dict) -> dict:
        row = {"number": i["number"], "title": i.get("title") or "", "body": i.get("body") or "",
               "state": i["state"].lower(),
               "state_reason": (i.get("stateReason") or "").lower() or None,
               "labels": [{"name": l} for l in sorted(i.get("labels") or [])],
               "created_at": i["createdAt"], "updated_at": self.updated_at(i),
               "user": {"login": "o"}}
        if i["kind"] == "pr":
            row["pull_request"] = {"url": f"https://api.github.com/repos/o/demo/pulls/{i['number']}"}
        return row

    def rest_pull(self, p: dict) -> dict:
        return {"number": p["number"], "title": p["title"], "body": p["body"],
                "state": p["state"].lower(),
                "head": {"ref": p["headRefName"], "sha": self.heads.get(p["headRefName"])},
                "base": {"ref": p["baseRefName"]},
                "merged_at": p.get("mergedAt"),
                "merge_commit_sha": (p.get("mergeCommit") or {}).get("oid"),
                "created_at": p["createdAt"], "updated_at": self.updated_at(p),
                "draft": False}


def _opt(args: list[str], name: str, default=None):
    return args[args.index(name) + 1] if name in args else default


def _fields(view: dict, asked: str | None) -> dict:
    """Only the fields `--json` names, as gh gives them: a call that doesn't fetch a field its code reads fails here."""
    return view if asked is None else {k: view[k] for k in asked.split(",")}


class FakeGitHubRunner(ticket.Runner):
    def __init__(self, gh: FakeGitHub, dry_run: bool = False):
        super().__init__(Path("/nonexistent/demo"), dry_run)
        self.gh = gh

    def run_result(self, args, input=None, env_extra=None):
        """The runner's code/stdout/stderr view, used by failing_checks and the
        guarded fetch in merge. The fake's run() answers, or raises, as gh/git do."""
        g = self.gh
        if args[:3] == ["gh", "pr", "checks"]:
            return g.checks_code, "" if g.checks_code else self.run(args), g.checks_err
        try:
            out = self.run(args, input=input, env_extra=env_extra)
        except ticket.ContractError as e:
            return 1, "", str(e)
        if re.match(r"^HTTP/\S+ 304\b", out):   # gh api -i exits non-zero on a conditional miss
            return 1, out, ""
        return 0, out, ""

    def ok(self, args: list[str]) -> bool:
        if args[:2] == ["git", "rev-parse"]:
            ref = args[-1]
            if ref.startswith("refs/remotes/origin/"):
                return ref.removeprefix("refs/remotes/origin/") in self.gh.branches
            return ref.removeprefix("refs/heads/") in self.gh.local_branches
        if args[:2] == ["git", "-C"] and args[3:5] == ["merge", "--no-edit"]:
            g, w = self.gh, self.gh.scratch[args[2]]
            if g.merge_conflict:
                return False
            base = args[5].removeprefix("origin/")
            w["set"] = w["set"] | g.branches[base]
            w["new"] = w["head"] = hashlib.sha1(f"merge{w['branch']}{g.now}".encode()).hexdigest()[:12]
            return True
        if args[:3] == ["git", "cat-file", "-e"] and ":" in args[3]:
            return args[3].split(":", 1)[1] in self.gh.main_files
        if args[:3] == ["git", "merge-base", "--is-ancestor"]:
            a, b = args[3], args[4]
            g = self.gh
            def commits(ref):
                ref = ref.removeprefix("origin/")
                return g.ancestors.get(ref) or g.branches.get(ref, {ref})
            return commits(a) <= commits(b)
        raise AssertionError(f"unexpected ok() call: {args}")

    def run(self, args, write=False, check=True, input=None, env_extra=None) -> str:
        g = self.gh
        if write and self.dry_run:
            print("DRY-RUN:", " ".join(args))
            return ""
        # what the child process would see: the real Runner.run_result's merge, env_extra overriding
        g.last_env = {**os.environ, "TICKET_CONTRACT_CALL": "1", **(env_extra or {})}
        if args[0] == "notify-test":                  # a project's notify_command, in tests
            g.notifications.append(" ".join(args[1:]))
            if env_extra and "BATON_MESSAGE" in env_extra:
                g.notify_env.append(env_extra["BATON_MESSAGE"])
            return ""
        if args[0] == "paid-job":                     # a product's paid command, in tests
            g.paid_runs = getattr(g, "paid_runs", []) + [(list(args[1:]), dict(env_extra or {}))]
            return "enriched 4 lines\n"
        if args[0] == "sh":                           # the verify command in a scratch worktree
            if g.verify_fails:
                raise ticket.ContractError("`sh -c …` failed: 1 test failed")
            return g.verify_output
        if args[0] == "git":
            if args[1] == "show" and args[2].endswith(":docs/agents/contract.md"):
                ref = args[2].split(":")[0].removeprefix("origin/")
                if ref not in g.contract_versions:
                    raise ticket.ContractError(f"fatal: path 'docs/agents/contract.md' does not exist in '{ref}'")
                return f"# Contract\n\nContract-Version: {g.contract_versions[ref]}\n"
            if args[1:4] == ["remote", "get-url", "origin"]:
                return "git@github.com:o/demo.git\n"
            if args[1] == "fetch":
                if g.fetch_fails:
                    raise ticket.ContractError("fatal: unable to access origin: authentication failed")
                return ""
            if args[1] == "-C" and args[3:] == ["status", "--porcelain"]:
                return self.gh.dirty
            if args[1:] == ["status", "--porcelain"]:
                return self.gh.dirty
            if args[1] == "worktree" and (args[2] == "remove" or "--detach" in args):
                if args[2] == "remove":
                    g.scratch.pop(args[-1], None)
                else:
                    b = args[-1].removeprefix("origin/")
                    # `verify_at_head` checks out a raw sha; base merges check out a branch.
                    head = g.heads.get(b, b)
                    g.scratch[args[-2]] = {"branch": b, "head": head, "set": set(g.branches.get(b, {b})), "new": None}
                return ""
            if args[1] == "-C" and args[3:5] == ["merge", "--abort"]:
                return ""
            if args[1] == "-C" and args[3:5] == ["merge", "--no-edit"]:     # main into a branch, no PR: same as ok()
                if not self.ok(args):
                    raise ticket.ContractError("CONFLICT (content): Automatic merge failed")
                return ""
            if args[1] == "-C" and args[3] == "merge-base":
                return "mergebase0"
            if args[1] == "-C" and args[3:] == ["rev-parse", "HEAD"]:
                return g.scratch[args[2]]["head"] + "\n"
            if args[1] == "-C" and args[3] == "diff":
                w = g.scratch[args[2]]
                return "altered" if g.merge_alters_patch and args[4].endswith(w["new"] or "-") else "the diff"
            if args[1] == "diff" and len(args) == 3 and "..." in args[2]:      # a PR's diff, three dots, as `gh pr diff` gave it
                base, oid = args[2].removeprefix("origin/").split("...")
                return "\n".join("\n".join(p.get("files") or []) for p in g.items.values()
                                 if p["kind"] == "pr" and p["baseRefName"] == base and g.heads.get(p["headRefName"]) == oid)
            if args[1] == "diff" and args[3].startswith("--diff-filter"):     # files a branch adds, against main
                files = g.branch_files.get(args[4].split("...origin/")[1], [])
                return "".join(f"{f}\n" for f in files if f.startswith(args[-1]))
            if args[1] == "diff" and args[2] == "--name-only":
                return "\n".join(g.commit_files.get(args[4], []))
            if args[1] == "patch-id":
                return f"{hashlib.sha1(input.encode()).hexdigest()[:12]} 0\n" if input else ""
            if args[1] == "-C" and args[3] == "push":
                w = g.scratch[args[2]]
                g.branches[w["branch"]] = w["set"]
                g.heads[w["branch"]] = w["new"]
                g.commit_time[w["new"]] = g.iso()
                g.tick()
                return ""
            if args[1] == "worktree":
                g.worktrees.append((args[-2] if "-b" not in args else args[args.index("-b") + 1], " ".join(args)))
                return ""
            if args[1] == "ls-remote":
                return "".join(f"{sha}\trefs/heads/{b}\n" for b, s in g.branches.items() for sha in list(s)[:1])
            if args[1] == "log":
                return ""
            if args[1:] == ["rev-parse", "HEAD"]:
                return "maincommit\n"
            if args[1] == "rev-parse" and args[2].startswith("origin/") and args[2][7:] in g.heads:
                return g.heads[args[2][7:]] + "\n"      # a branch's tip on origin
            if args[1:] == ["rev-parse", "--show-toplevel"]:
                return "/nonexistent/demo\n"             # `tidy` asks which checkout it runs in
            if args[1:3] == ["rev-parse", "--verify"]:
                raise ticket.ContractError("fatal: Needed a single revision")   # no such commit: `tidy` drops its receipt
            if args[1] == "rev-list" and args[2] == "--count":
                base, head = (x.removeprefix("origin/") for x in args[3].split(".."))
                ahead = g.branches.get(head, set()) - g.branches.get(base, set())
                return f"{len(ahead)}\n"
            raise AssertionError(f"unexpected git call: {args}")
        assert args[0] == "gh", args
        group, verb, rest = args[1], args[2] if len(args) > 2 else "", args[3:]
        if group == "repo" and verb == "view":
            return json.dumps({"nameWithOwner": "o/demo"})
        if group == "issue":
            return self._issue(verb, rest, input)
        if group == "pr":
            return self._pr(verb, rest, input)
        if group == "label":
            if verb == "list":
                return json.dumps(list(g.labels.values()))
            if verb == "create":
                g.labels[rest[0]] = {"name": rest[0], "color": _opt(rest, "--color"),
                                     "description": _opt(rest, "--description")}
                return ""
        if group == "run" and verb == "rerun":
            assert rest[1:] == ["--failed"], args       # only the failed jobs are ever run again
            g.reruns.append(rest[0])
            return ""
        if group == "api":
            return self._api(args[2:])
        raise AssertionError(f"unexpected gh call: {args}")

    # -- gh issue ---------------------------------------------------------
    def _issue(self, verb, rest, input):
        g = self.gh
        if verb == "view":
            n = int(rest[0])
            if n not in g.items:                        # as gh says it
                raise ticket.ContractError(f"GraphQL: Could not resolve to an issue or pull request with the number of {n}.")
            view = g.issue_view(n)
            if _opt(rest, "--json") == "comments":
                return json.dumps({"comments": view["comments"]})
            return json.dumps(view)
        if verb == "create":
            g.tick()
            n = g.next; g.next += 1
            labels = {rest[i + 1] for i, a in enumerate(rest) if a == "--label"}
            blocked = {int(x) for x in (_opt(rest, "--blocked-by") or "").split(",") if x}
            g.items[n] = {"kind": "issue", "number": n, "title": _opt(rest, "--title"), "body": input,
                          "state": "OPEN", "stateReason": None, "labels": labels, "comments": [],
                          "createdAt": g.iso(),
                          "blocked_by": blocked, "parent": _opt(rest, "--parent"), "events": []}
            for l in labels:
                g.items[n]["events"].append({"event": "labeled", "label": {"name": l}, "created_at": g.iso()})
            return f"https://github.com/o/demo/issues/{n}\n"
        if verb == "edit":
            n = int(rest[0]); g.tick()
            item = g.items[n]
            for i, a in enumerate(rest):
                if a == "--add-label":
                    item["labels"].add(rest[i + 1])
                    item["events"].append({"event": "labeled", "label": {"name": rest[i + 1]}, "created_at": g.iso()})
                if a == "--remove-label":
                    item["labels"].discard(rest[i + 1])
                    item["events"].append({"event": "unlabeled", "label": {"name": rest[i + 1]}, "created_at": g.iso()})
                if a == "--add-blocked-by":
                    if g.items[int(rest[i + 1])]["kind"] == "pr":    # GitHub's dependencies take issues only
                        raise ticket.ContractError("gh issue edit failed: failed to update 1 issue")
                    if int(rest[i + 1]) in item["blocked_by"]:      # GitHub refuses a link it already has
                        raise ticket.ContractError("gh issue edit failed: failed to update 1 issue")
                    item["blocked_by"].add(int(rest[i + 1]))
                if a == "--remove-blocked-by":
                    if int(rest[i + 1]) not in item["blocked_by"]:     # GitHub refuses a link it doesn't have
                        raise ticket.ContractError("gh issue edit failed: failed to update 1 issue")
                    item["blocked_by"].discard(int(rest[i + 1]))
                if a == "--body-file":
                    item["body"] = input
            item["touched"] = g.iso()
            return ""
        if verb == "comment":
            n = int(rest[0]); g.tick()
            g.items[n]["comments"].append(g.new_comment(n, input))
            return g.items[n]["comments"][-1]["url"] + "\n"     # gh prints the new comment's URL
        if verb == "close":
            n = int(rest[0]); g.tick(); g.items[n]["touched"] = g.iso()
            g.items[n]["state"] = "CLOSED"
            g.items[n]["stateReason"] = "COMPLETED" if _opt(rest, "--reason") == "completed" else "NOT_PLANNED"
            return ""
        if verb == "reopen":
            g.tick(); g.items[int(rest[0])]["touched"] = g.iso()
            g.items[int(rest[0])]["state"] = "OPEN"
            return ""
        if verb == "list":
            g.list_calls += 1
            state, label = _opt(rest, "--state", "open").upper(), _opt(rest, "--label")
            out = []
            for i in g.items.values():
                if i["kind"] != "issue":
                    continue
                if state != "ALL" and i["state"] != state:
                    continue
                if label and label not in i["labels"]:
                    continue
                out.append(g.issue_view(i["number"]))
            limit = int(_opt(rest, "--limit", 30))
            if "sort:updated-desc" in (_opt(rest, "--search") or ""):
                out.sort(key=lambda i: (i["updatedAt"], i["number"]), reverse=True)
                return json.dumps(out[:limit])
            return json.dumps(out[::-1][:limit])   # gh lists 30, newest first, unless told
        raise AssertionError(f"unexpected gh issue {verb}")

    # -- gh pr ------------------------------------------------------------
    def _pr(self, verb, rest, input):
        g = self.gh
        if verb == "view":
            n = int(rest[0])
            if g.items.get(n, {}).get("kind") != "pr":
                raise ticket.ContractError(f"gh pr view {n}: no pull requests found")
            return json.dumps(_fields(g.pr_view(n), _opt(rest, "--json")))
        if verb == "comment":
            g.tick(); g.items[int(rest[0])]["comments"].append(g.new_comment(int(rest[0]), input))
            return g.items[int(rest[0])]["comments"][-1]["url"] + "\n"
        if verb == "create":
            head, base = _opt(rest, "--head"), _opt(rest, "--base")
            if g.branches.get(head, set()) <= g.branches.get(base, set()):
                raise ticket.ContractError(f"gh pr create: no commits between {base} and {head}")
            g.tick()
            n = g.next; g.next += 1
            g.items[n] = {"kind": "pr", "number": n, "title": _opt(rest, "--title"), "body": input,
                          "state": "OPEN", "headRefName": head, "baseRefName": base,
                          "comments": [], "mergeCommit": None, "mergedAt": None, "createdAt": g.iso()}
            return f"https://github.com/o/demo/pull/{n}\n"
        if verb == "edit":
            g.tick(); g.items[int(rest[0])]["body"] = input
            return ""
        if verb == "close":
            g.tick(); g.items[int(rest[0])]["state"] = "CLOSED"
            return ""
        if verb == "checks":
            return json.dumps(g.checks.get(int(rest[0]), []))
        if verb == "diff":
            if g.items[int(rest[0])].get("diff_capped"):
                raise ticket.ContractError("HTTP 406: the diff exceeded the maximum number of lines (20000)")
            return "\n".join(g.items[int(rest[0])].get("files") or [])
        if verb == "merge":
            n = int(rest[0]); p = g.items[n]; g.tick()
            if p["state"] != "OPEN":
                raise AssertionError(f"gh pr merge on a {p['state']} PR")
            if "--delete-branch" in rest:               # gh would delete the local branch too, which a worktree can block
                raise AssertionError("gh pr merge --delete-branch: local branches are left to ticket.py tidy")
            match = _opt(rest, "--match-head-commit")
            if match is not None and match != g.heads.get(p["headRefName"]):
                raise ticket.ContractError("gh pr merge: head branch was modified")
            sha = hashlib.sha1(f"merge{n}{g.now}".encode()).hexdigest()[:12]
            g.ancestors[sha] = set(g.branches[p["baseRefName"]]) | set(g.branches[p["headRefName"]]) | {sha}
            g.branches[p["baseRefName"]] |= g.branches[p["headRefName"]] | {sha}
            g.heads[p["baseRefName"]] = sha
            g.commit_time[sha] = g.iso()
            p.update(state="MERGED", mergeCommit={"oid": sha}, mergedAt=g.iso(), mergedHead=g.heads[p["headRefName"]])   # GitHub freezes a merged PR's head
            # GitHub closes "Closes #n" issues only on merges into the default branch.
            if p["baseRefName"] == "main" and g.auto_close:
                for r in ticket.closing_refs(p["body"]):
                    g.items[r]["state"], g.items[r]["stateReason"] = "CLOSED", "COMPLETED"
            return ""
        if verb == "list":
            g.list_calls += 1
            state = _opt(rest, "--state", "open").upper()
            rows = [_fields(g.pr_view(i["number"]), _opt(rest, "--json")) for i in g.items.values() if i["kind"] == "pr"
                    and (state == "ALL" or i["state"] == state)]
            return json.dumps(rows[::-1][:int(_opt(rest, "--limit", 30))])   # gh lists 30, newest first, unless told
        raise AssertionError(f"unexpected gh pr {verb}")

    # -- gh api -----------------------------------------------------------
    def _page(self, rows, url):
        """Serve one page of a REST list, as the mirror's per_page=100 asks for."""
        q = url.split("?", 1)[1] if "?" in url else ""
        p = dict(x.split("=", 1) for x in q.split("&") if "=" in x)
        per, page = int(p.get("per_page", 30)), int(p.get("page", 1))
        return rows[(page - 1) * per: page * per]

    def _api(self, rest):
        g = self.gh
        include = "-i" in rest
        headers = {}
        skip = False
        for k, a in enumerate(rest):
            if skip:
                skip = False
                continue
            if a in ("-H", "--header") and k + 1 < len(rest):
                name, _, value = rest[k + 1].partition(":")
                headers[name.strip().lower()] = value.strip()
                skip = True
        url = next((a for a in rest if a.startswith("repos/")), "")
        params = dict(x.split("=", 1) for x in url.split("?", 1)[1].split("&") if "=" in x) if "?" in url else {}
        since = params.get("since", "")
        files = re.search(r"/pulls/(\d+)/files$", url)
        if files:                                      # the paged changed-files list, never capped like the diff
            return "\n".join(g.items[int(files.group(1))].get("files") or [])
        if "/issues?" in url and "sort=updated" in url and params.get("per_page") == "1":
            g.probes += 1                              # the conditional idle check `next --wait` makes
            newest = sorted(g.items.values(), key=lambda i: (g.updated_at(i), i["number"]), reverse=True)[:1]
            body = json.dumps([{"number": i["number"], "updated_at": g.updated_at(i)} for i in newest])
            if include:
                if headers.get("if-none-match") == g.etag():
                    return f"HTTP/2.0 304 Not Modified\nEtag: {g.etag()}\n\n"
                return f"HTTP/2.0 200 OK\nEtag: {g.etag()}\nContent-Type: application/json\n\n{body}"
            return body
        if "/actions/runs?" in url:
            return json.dumps({"workflow_runs": g.runs.get(params["head_sha"], [])})
        if "/issues/comments?" in url:
            rows = [g.rest_comment(n, c) for n, i in g.items.items() for c in i["comments"]]
            rows = [r for r in rows if not since or r["updated_at"] >= since]
            rows.sort(key=lambda r: (r["updated_at"], r["id"]))
            return json.dumps(self._page(rows, url))
        if "/pulls?" in url:
            rows = sorted((g.rest_pull(i) for i in g.items.values() if i["kind"] == "pr"),
                          key=lambda r: (r["updated_at"], r["number"]), reverse=True)
            return json.dumps(self._page(rows, url))
        if "/issues?" in url:
            rows = [g.rest_issue(i) for i in g.items.values()]
            rows = [r for r in rows if not since or r["updated_at"] >= since]
            rows.sort(key=lambda r: (r["updated_at"], r["number"]))
            return json.dumps(self._page(rows, url))
        if rest[0] == "--method" and rest[1] == "POST" and rest[2].endswith("/git/refs"):
            ref = _opt(rest, "-f", "").removeprefix("ref=refs/heads/")
            sha = [x for x in rest if x.startswith("sha=")][0].removeprefix("sha=")
            base = next(b for b, h in g.heads.items() if h == sha)
            g.branches[ref] = set(g.branches[base]); g.heads[ref] = sha
            return ""
        if "/git/ref/heads/" in rest[0]:
            branch = rest[0].split("/git/ref/heads/", 1)[1]
            if branch not in g.heads:
                raise ticket.ContractError(f"gh api: {branch}: Not Found (HTTP 404)")
            return g.heads[branch] + "\n"
        if rest[0] == "--method" and rest[1] == "DELETE" and "/git/refs/heads/" in rest[2]:
            if g.delete_fails:
                raise ticket.ContractError("gh api: HTTP 422 Reference does not exist")
            branch = rest[2].split("/git/refs/heads/", 1)[1]
            g.deleted_remote.append(branch)
            return ""
        if "/commits/" in rest[0] and ".commit.committer.date" in _opt(rest, "--jq", ""):
            sha = rest[0].split("/commits/", 1)[1]
            return g.commit_time.get(sha, g.iso())
        path = rest[0].split("/")
        n = int(path[4])
        if path[5:] == ["timeline"]:
            return json.dumps(g.items[n].get("events", []))
        if path[5:] == ["dependencies", "blocked_by"]:
            if g.dependencies_fail:
                raise ticket.ContractError("gh api: HTTP 500")
            return json.dumps([{"number": b} for b in sorted(g.items[n]["blocked_by"])])
        if path[5:] == ["dependencies", "blocking"]:
            return json.dumps([{"number": i["number"]} for i in g.items.values()
                               if i["kind"] == "issue" and n in i["blocked_by"]])
        jq = _opt(rest, "--jq", "")
        if jq == ".pull_request != null":
            return "true" if g.items[n]["kind"] == "pr" else "false"
        raise AssertionError(f"unexpected gh api {rest}")

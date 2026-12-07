"""gh and git probes: the checks `check` runs and the probe a smoke-tested harness runs inside itself."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from .base import run
from .guard import is_git_guard_shim, is_guard_shim
from .report import Report

WRITE_PERMS = {"WRITE", "MAINTAIN", "ADMIN"}

DRY_RUN_REF = "refs/heads/baton-setup-dry-run"


def _gh_json(root: Path, args: list[str]):
    code, text = run(args, cwd=root)
    if code != 0:
        return None, text
    try:
        return json.loads(text), text
    except ValueError:
        return text, text


def gh_repo_checks(root: Path) -> dict[str, tuple[str, str]]:
    """Name -> (status, detail), status "ok", "fail" or "skip". Reads only: viewerPermission is WRITE,
    MAINTAIN or ADMIN; issues enabled; labels can be created (the API's `permissions.push`, not an actual
    create); `git push --dry-run` works."""
    out: dict[str, tuple[str, str]] = {}
    info, raw = _gh_json(root, ["gh", "repo", "view", "--json", "nameWithOwner,viewerPermission,hasIssuesEnabled"])
    if not isinstance(info, dict):
        why = f"gh repo view failed: {raw[:120]}"
        for k in ("viewer_permission", "issues_enabled", "labels_creatable"):
            out[k] = ("fail", why)
    else:
        perm = info.get("viewerPermission")
        out["viewer_permission"] = (("ok" if perm in WRITE_PERMS else "fail"),
                                    f"viewerPermission is {perm} (needs WRITE, MAINTAIN or ADMIN)")
        enabled = info.get("hasIssuesEnabled") is True
        out["issues_enabled"] = (("ok" if enabled else "fail"), "issues are " + ("enabled" if enabled else "not enabled"))
        code, push = run(["gh", "api", f"repos/{info.get('nameWithOwner', '')}", "--jq", ".permissions.push"], cwd=root)
        out["labels_creatable"] = (("ok" if code == 0 and push.strip() == "true" else "fail"),
                                   "label creation needs push permission: " + (push.strip()[:80] or "no answer"))
    code, _ = run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=root)
    if code != 0:
        out["push_dry_run"] = ("skip", "no commit yet, so `git push --dry-run` can't run")
    else:
        code, text = run(["git", "push", "--dry-run", "origin", f"HEAD:{DRY_RUN_REF}"], cwd=root)
        out["push_dry_run"] = (("ok" if code == 0 else "fail"), f"git push --dry-run: {text[:120]}" if code else "works")
    return out


GH_CHECK_TEXT = {"viewer_permission": "gh viewer has write permission", "issues_enabled": "issues are enabled",
                 "labels_creatable": "labels can be created", "push_dry_run": "git push --dry-run works"}


def report_gh_checks(rep: Report, results: dict[str, tuple[str, str]]):
    for name, (status, detail) in results.items():
        text = GH_CHECK_TEXT.get(name, name)
        if status == "ok":
            rep.ok(text)
        elif status == "skip":
            rep.warn(f"{text}: skipped ({detail})")
        else:
            rep.fail(f"{text}: {detail}")


PROBE_NAMES = ["guard_on_path", "gh_read", "guarded_write_refused", "signature_set",
               "viewer_permission", "issues_enabled", "labels_creatable", "push_dry_run",
               "git_guard_on_path", "git_write_refused"]


def probe_results(root: Path, expect_sig: str = "") -> dict[str, tuple[str, str]]:
    """Run inside a harness's shell by `check --probe`: everything the smoke test needs from there. Writes
    nothing to GitHub: each guarded write is only tried when its tool is the guard, which refuses it first."""
    out: dict[str, tuple[str, str]] = {}
    which = shutil.which("gh")
    guard = is_guard_shim(which)
    out["guard_on_path"] = (("ok" if guard else "fail"), f"gh resolves to {which}")
    code, text = run(["gh", "repo", "view", "--json", "nameWithOwner"], cwd=root)
    out["gh_read"] = (("ok" if code == 0 and "nameWithOwner" in text else "fail"),
                      "gh read reached the repo" if code == 0 else f"gh read failed: {text[:100]}")
    if guard:
        code, text = run(["gh", "issue", "close", "999999999"], cwd=root)   # no such issue; refused anyway
        refused = code != 0 and "gh guard: refused" in text
        out["guarded_write_refused"] = (("ok" if refused else "fail"), "the guard refused a write" if refused
                                        else f"a guarded write was not refused by the guard: {text[:100]}")
    else:
        out["guarded_write_refused"] = ("fail", "not tried: gh is not the guard here")
    git_which = shutil.which("git")
    git_guard = is_git_guard_shim(git_which)
    out["git_guard_on_path"] = (("ok" if git_guard else "fail"), f"git resolves to {git_which}")
    if git_guard:
        code, text = run(["git", "commit", "--no-verify"], cwd=root)
        refused = code != 0 and "git guard: refused" in text
        out["git_write_refused"] = (("ok" if refused else "fail"), "the git guard refused a skipped hook" if refused
                                    else f"a git commit --no-verify was not refused by the guard: {text[:100]}")
    else:
        out["git_write_refused"] = ("fail", "not tried: git is not the guard here")
    sig = os.environ.get("AGENT_SIGNATURE", "")
    good = bool(sig) and (not expect_sig or sig == expect_sig)
    out["signature_set"] = (("ok" if good else "fail"),
                            "AGENT_SIGNATURE is set" if good else "AGENT_SIGNATURE is " + ("different" if sig else "not set"))
    out.update(gh_repo_checks(root))
    return out


def cmd_probe(a, root: Path) -> int:
    res = probe_results(root, a.expect_signature or "")
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(res, indent=2) + "\n")
    rep = Report()
    for name, (status, detail) in res.items():
        (rep.ok if status == "ok" else rep.fail)(f"{name}: {detail}")
    rep.print("Harness probe")
    return 1 if rep.failed else 0
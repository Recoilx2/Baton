from __future__ import annotations

from pathlib import Path

from .model import ContractError, path_matches
from .verify import run_verify_in, scratch_worktree

DEFAULT_TEST_PATHS = ("tests/**", "test/**", "spec/**", "__tests__/**", "**/test_*.*", "**/*_test.*",
                      "**/*.test.*", "**/*.spec.*")


def globs_for_tests(project: dict) -> list[str]:
    """`test_paths` from project.json when it lists any globs, else the defaults."""
    own = [p for p in (project.get("test_paths") or []) if isinstance(p, str)]
    return own or list(DEFAULT_TEST_PATHS)


def is_test_file(path: str, globs: list[str]) -> bool:
    """Does the path match a test glob? A leading `**/` also matches the repo root, as in most glob dialects."""
    return any(path_matches(path, g) or (g.startswith("**/") and path_matches(path, g[3:])) for g in globs)


def restore_base_files(r, wt: Path, base: str, changes: list[tuple[str, str]]):
    """Put each changed source file back as it is on `base`: added files are removed, the rest checked out."""
    for status, path in changes:
        if status == "A":
            (wt / path).unlink(missing_ok=True)
        else:
            r.run(["git", "-C", str(wt), "checkout", base, "--", path])


def revert_check(ctx, pr: dict) -> tuple[int, str]:
    """(exit code, the `Revert check:` line): does the project's verify fail on the PR's head with every
    changed non-test file put back as it is where the PR branched from its base?"""
    verify = (ctx.project.get("verify_command") or "").strip()
    if not verify:
        raise ContractError("set verify_command in docs/agents/project.json; revert-check runs it")
    r, base, head, oid = ctx.r, pr["baseRefName"], pr["headRefName"], pr["headRefOid"]
    code, _, err = r.run_result(["git", "fetch", "--quiet", "origin", base, head])
    if code:
        raise ContractError(f"fetching '{base}' and '{head}' from origin failed: {err.strip() or f'git exited {code}'}")
    fork = r.run(["git", "merge-base", f"origin/{base}", oid]).strip()
    raw = r.run(["git", "diff", "--name-status", "--no-renames", "-z", fork, oid]).split("\0")
    changed = [(raw[i][:1], raw[i + 1]) for i in range(0, len(raw) - 1, 2)]
    globs = globs_for_tests(ctx.project)
    source = [(s, p) for s, p in changed if not is_test_file(p, globs)]
    if len(source) == len(changed):
        return 0, "Revert check: n/a (no test files changed)"
    if not source:
        return 0, "Revert check: n/a (no non-test files changed)"
    with scratch_worktree(ctx, f"revert-check-pr{pr['number']}", oid) as wt:
        restore_base_files(r, wt, fork, source)
        code, _ = run_verify_in(r, wt, verify)
    if code == 0:
        return 1, "Revert check: FAILED: verify passes with the change reverted"
    return 0, f"Revert check: verify fails with the change reverted (exit {code})"


def cmd_revert_check(ctx, a):
    code, line = revert_check(ctx, ctx.pr(a.number))
    print(line)
    return code

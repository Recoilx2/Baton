from __future__ import annotations

from pathlib import Path

from .model import ContractError, is_test_path, path_matches
from .verify import run_verify_in, scratch_worktree

CANT_RUN = (126, 127)       # the shell couldn't run the command: no evidence either way
TAIL_LINES = 5


def is_test_file(path: str, project: dict) -> bool:
    """`test_paths` globs from project.json when it lists any (a leading `**/` also matches the repo root),
    else the contract's own test-path rule, which knows nested test folders."""
    own = [p for p in (project.get("test_paths") or []) if isinstance(p, str)]
    if not own:
        return is_test_path(path)
    return any(path_matches(path, g) or (g.startswith("**/") and path_matches(path, g[3:])) for g in own)


def restore_base_files(r, wt: Path, base: str, changes: list[tuple[str, str]]):
    """Put each changed source file back as it is on `base`: added files are removed, the rest checked out."""
    for status, path in changes:
        if status == "A":
            (wt / path).unlink(missing_ok=True)
        else:
            r.run(["git", "-C", str(wt), "checkout", base, "--", f":(literal){path}"])


def revert_check(ctx, pr: dict) -> tuple[int, str, list[str]]:
    """A PR's revert check: fetch its base and head from origin, then `revert_check_refs`."""
    if not (ctx.project.get("verify_command") or "").strip():
        raise ContractError("set verify_command in docs/agents/project.json; revert-check runs it")
    r, base, head = ctx.r, pr["baseRefName"], pr["headRefName"]
    code, _, err = r.run_result(["git", "fetch", "--quiet", "origin", base, head])
    if code:
        raise ContractError(f"fetching '{base}' and '{head}' from origin failed: {err.strip() or f'git exited {code}'}")
    return revert_check_refs(ctx, f"origin/{base}", pr["headRefOid"], f"pr{pr['number']}")


def revert_check_refs(ctx, base_ref: str, head_ref: str, name: str) -> tuple[int, str, list[str]]:
    """(exit code, the `Revert check:` line, the last lines of verify's output after the revert): does the
    project's verify fail on `head_ref` with every changed non-test file put back as it is where it branched
    from `base_ref`? Git and verify only; no GitHub. Verify must pass on the head first, and a command that
    can't run proves nothing. An aggregate branch (its first-parent chain from the fork is merge commits only,
    one per ticket PR) is checked on its tip, once per merged ticket: that ticket's own non-test changes are
    reversed there, every test stays as at the tip, and verify must fail. Any other branch is judged on its
    whole diff."""
    if not (ctx.project.get("verify_command") or "").strip():
        raise ContractError("set verify_command in docs/agents/project.json; revert-check runs it")
    r = ctx.r
    oid = r.run(["git", "rev-parse", "--verify", f"{head_ref}^{{commit}}"]).strip()
    merges = aggregate_merges(r, base_ref, oid)
    if not merges:
        return revert_check_unit(ctx, base_ref, oid, name)
    return revert_check_tickets(ctx, base_ref, oid, expand_merges(r, merges), name)


def expand_merges(r, merges: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """A merge whose second parent is itself an aggregate relative to its first parent (a batch merged into a
    spec in one merge) stands for its own ticket merges, recursively."""
    out = []
    for m, first, second in merges:
        inner = aggregate_merges(r, first, second)
        out.extend(expand_merges(r, inner) if inner else [(m, first, second)])
    return out


def ticket_patch(ctx, base_ref: str, m: str, first: str, second: str) -> tuple[bool, str]:
    """(has test files, reverse-ready patch of the ticket's non-test changes): only paths its own non-merge
    commits changed that `base_ref` doesn't have, so a base merged into the ticket isn't counted as its source;
    the patch is what the merge brought in (first parent to the merge), limited to those paths."""
    r = ctx.r
    out = r.run(["git", "log", "--no-merges", "--format=", "--name-only", "-z", f"{first}..{second}", "--not", base_ref])
    paths = sorted({p for p in out.split("\0") if p.strip("\n")})
    paths = [p.strip("\n") for p in paths]
    source = [p for p in paths if not is_test_file(p, ctx.project)]
    patch = r.run(["git", "diff", "--binary", "--no-renames", first, m, "--", *[f":(literal){p}" for p in source]]) if source else ""
    return len(source) < len(paths), patch


def revert_check_tickets(ctx, base_ref: str, tip: str, merges: list[tuple[str, str, str]], name: str):
    verify = (ctx.project.get("verify_command") or "").strip()
    r = ctx.r
    units = []
    for m, first, second in merges:
        tests, patch = ticket_patch(ctx, base_ref, m, first, second)
        units.append((m, r.run(["git", "log", "-1", "--format=%s", m]).strip(), tests, patch))
    mixed = [u for u in units if u[2] and u[3].strip()]
    if not mixed:
        return 0, "Revert check: n/a (every merged ticket: no test files or no non-test files changed)", []
    proved_tails = []
    with scratch_worktree(ctx, f"revert-check-{name}", tip) as wt:
        on_tip, _ = run_verify_in(r, wt, verify)
        if on_tip:
            return 1, f"Revert check: n/a (verify fails on the head: exit {on_tip})", []
        for m, subject, _, patch in mixed:
            where = f" (merge {m[:7]}: {subject})"
            r.run(["git", "-C", str(wt), "reset", "--hard", "-q", tip])
            r.run(["git", "-C", str(wt), "clean", "-fdq"])
            code, _, _ = r.run_result(["git", "-C", str(wt), "apply", "-R", "--binary", "--whitespace=nowarn", "-"], input=patch)
            if code:
                return 1, ("Revert check: n/a (verify can't run with the change reverted: the ticket's changes "
                           f"don't reverse cleanly at the tip){where}"), []
            code, out = run_verify_in(r, wt, verify)
            tail = [l.rstrip() for l in out.splitlines() if l.strip()][-TAIL_LINES:]
            if code in CANT_RUN:
                return 1, f"Revert check: n/a (verify can't run with the change reverted: exit {code}){where}", tail
            if code == 0:
                return 1, f"Revert check: FAILED: verify passes with the change reverted{where}", []
            proved_tails.append(tail)
    return (0, f"Revert check: verify fails with the change reverted (per merged ticket: {len(proved_tails)} proved, "
               f"{len(units) - len(proved_tails)} n/a)", proved_tails[-1])


def aggregate_merges(r, base_ref: str, oid: str) -> list[tuple[str, str, str]]:
    """(merge, first parent, second parent) for each ticket merge on the first-parent chain from the fork to
    `oid`, oldest first; empty when that chain holds any commit that isn't a two-parent merge, or when every
    merge only brings the base in (its second parent is already in `base_ref`)."""
    since = r.run(["git", "merge-base", base_ref, oid]).strip()
    rows = [l.split() for l in r.run(["git", "rev-list", "--first-parent", "--parents", f"{since}..{oid}"]).splitlines()]
    if not rows or any(len(row) != 3 for row in rows):
        return []
    merges = []
    for m, first, second in reversed(rows):
        if r.run_result(["git", "merge-base", "--is-ancestor", second, base_ref])[0] == 0:
            continue
        merges.append((m, first, second))
    return merges


def revert_check_unit(ctx, base_ref: str, oid: str, name: str) -> tuple[int, str, list[str]]:
    """One unit's revert check: `oid` against where it branched from `base_ref`."""
    verify = (ctx.project.get("verify_command") or "").strip()
    r = ctx.r
    fork = r.run(["git", "merge-base", base_ref, oid]).strip()
    raw = r.run(["git", "diff", "--name-status", "--no-renames", "-z", fork, oid]).split("\0")
    changed = [(raw[i][:1], raw[i + 1]) for i in range(0, len(raw) - 1, 2)]
    source = [(s, p) for s, p in changed if not is_test_file(p, ctx.project)]
    if len(source) == len(changed):
        return 0, "Revert check: n/a (no test files changed)", []
    if not source:
        return 0, "Revert check: n/a (no non-test files changed)", []
    with scratch_worktree(ctx, f"revert-check-{name}", oid) as wt:
        on_head, _ = run_verify_in(r, wt, verify)
        if on_head:
            return 1, f"Revert check: n/a (verify fails on the head: exit {on_head})", []
        restore_base_files(r, wt, fork, source)
        code, out = run_verify_in(r, wt, verify)
    tail = [l.rstrip() for l in out.splitlines() if l.strip()][-TAIL_LINES:]
    if code in CANT_RUN:
        return 1, f"Revert check: n/a (verify can't run with the change reverted: exit {code})", tail
    if code == 0:
        return 1, "Revert check: FAILED: verify passes with the change reverted", []
    return 0, f"Revert check: verify fails with the change reverted (exit {code})", tail


def cmd_revert_check(ctx, a):
    if a.number is not None:
        code, line, tail = revert_check(ctx, ctx.pr(a.number))
    elif a.base and a.head:
        code, line, tail = revert_check_refs(ctx, a.base, a.head, "local")
    else:
        raise ContractError("give a PR number, or --base <ref> and --head <ref> to use git alone")
    print(line)
    if tail:
        print("Last lines of verify's output (an assertion failure shows the tests check the change; a crash doesn't):")
        for l in tail:
            print(f"  {l}")
    return code

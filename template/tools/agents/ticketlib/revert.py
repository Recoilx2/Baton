from __future__ import annotations

import re
from pathlib import Path

from .model import ContractError, is_test_file
from .verify import install_in, run_verify_in, scratch_worktree

CANT_RUN = (126, 127)       # the shell couldn't run the command: no evidence either way
TAIL_LINES = 5
# A reverted run that fails only because the new tests no longer build (they use code the revert removed)
# proves nothing about their assertions. BUILD_ERROR names such failures (TypeScript, Python, Node, Java, Rust,
# C and Go linkers); ASSERTED names a real assertion failure (pytest/unittest, Jest, Chai, JUnit, Go), and one of
# those anywhere in the output keeps the run a proof. Script and parse errors (GDScript, shell, a traceback) are crashes: not built. A bare "Expected" isn't one: TypeScript says "Expected 2 arguments".
BUILD_ERROR = re.compile(r"error TS\d+|SyntaxError|ImportError|ModuleNotFoundError|Cannot find module|cannot find symbol"
                         r"|unresolved import|undefined reference|error\[E\d+\]"
                         r"|SCRIPT ERROR|Pars(?:e|er) Error|[Ss]yntax error|Traceback \(most recent call last\)")
ASSERTED = re.compile(r"AssertionError|\bassert|\bExpected:|\bexpected\b.*\bto\b|\bFAIL:|\bFAIL \S+ ::")


def revert_result(line: str) -> str | None:
    """What a `Revert check:` line says, the one meaning the writers below and the approval gate share: None (not
    a revert-check line), "failed" (starts FAILED, says verify fails on the head or passes with the change
    reverted, or its text after the last arrow starts "still green" or "pass"), "n/a", "inconclusive" (the
    reviewer judges the PR's `Red run:`), "proved" (only what revert-check prints for a proof), else "unrecognized".
    Judged after markdown markers are stripped, either apostrophe accepted, and without the `(merge <sha>: <PR title>)` the batch check ends a line with."""
    text = re.sub(r"[*`_]", "", re.sub(r"^\s*(?:[-*+>]|\d+[.)])\s+", "", line)).replace("’", "'").strip().lower()
    if not (m := re.match(r"\W*revert check:\s*(\S.*)", text)):
        return None
    result = re.sub(r"\(merge [0-9a-f]{7}:.*", "", m[1])      # the batch check ends its lines with the merge's PR title: never judged
    if (result.startswith("failed") or "verify fails on the head" in result or "passes with the change reverted" in result
            or (re.search("→|->", result) and re.match(r"(still green|pass)", re.split("→|->", result)[-1].strip()))):
        return "failed"
    return next((w for w in ("n/a", "inconclusive") if result.startswith(w)),
                "proved" if result.startswith("verify fails with the change reverted") else "unrecognized")


def didnt_build(out: str) -> str:
    """The first line showing the reverted tree failed to build (see BUILD_ERROR), or "" when the output has
    none or also shows an assertion failing."""
    if ASSERTED.search(out):
        return ""
    return next((l.strip() for l in out.splitlines() if BUILD_ERROR.search(l)), "")


def restore_base_files(r, wt: Path, base: str, changes: list[tuple[str, str]]):
    """Put each changed source file back as it is on `base`: added files are removed, the rest checked out."""
    for status, path in changes:
        if status == "A":
            (wt / path).unlink(missing_ok=True)
        else:
            r.run(["git", "-C", str(wt), "checkout", base, "--", f":(literal){path}"])


def revert_check(ctx, pr: dict) -> tuple[int, str, list[str]]:
    """A PR's revert check: fetch its base and head from origin, then `revert_check_refs`."""
    fetch_pr_refs(ctx, pr)
    return revert_check_refs(ctx, f"origin/{pr['baseRefName']}", pr["headRefOid"], f"pr{pr['number']}")


def fetch_pr_refs(ctx, pr: dict):
    """Fetch the PR's base and head branches from origin, so `origin/<base>` and its head commit resolve locally."""
    base, head = pr["baseRefName"], pr["headRefName"]
    code, _, err = ctx.r.run_result(["git", "fetch", "--quiet", "origin", base, head])
    if code:
        raise ContractError(f"fetching '{base}' and '{head}' from origin failed: {err.strip() or f'git exited {code}'}")


def revert_check_refs(ctx, base_ref: str, head_ref: str, name: str) -> tuple[int, str, list[str]]:
    """(exit code, the `Revert check:` line, the last lines of verify's output after the revert): does the
    project's verify fail on `head_ref` with every changed non-test file put back as it is where it branched
    from `base_ref`? Git and verify only; no GitHub. Verify must pass on the head first, and a command that
    can't run proves nothing. An aggregate branch (its first-parent chain from the fork is merge commits only,
    one per ticket PR) is checked on its tip, once per merged ticket: that ticket's own non-test changes are
    reversed there, every test stays as at the tip, and verify must fail. A ticket whose changes a later one
    edited is checked the same way at its own merge; one that won't reverse there either is n/a. Any other branch
    is judged on its whole diff."""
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


PATHSPEC_CHUNK = 200        # paths per git command, so a huge commit can't overflow the argument list


def split_paths(ctx, paths: list[str]) -> tuple[list[str], list[str]]:
    """(test paths, source paths) of `paths`, the one split both revert paths use. A path .gitattributes marks
    `linguist-generated` (engine metadata, lockfiles) is neither, so tests plus generated files are test-only."""
    code, out, _ = ctx.r.run_result(["git", "check-attr", "-z", "--stdin", "linguist-generated"],
                                    input="".join(f"{p}\0" for p in paths))
    f = out.split("\0") if not code else []
    made = {f[j] for j in range(0, len(f) - 2, 3) if f[j + 2] in ("set", "true")}
    tests = [p for p in paths if is_test_file(p, ctx.project)]
    return tests, [p for p in paths if p not in tests and p not in made]


def ticket_patch(ctx, base_ref: str, first: str, second: str) -> tuple[bool, list[bytes]]:
    """(has test files, reverse-ready patches of the ticket's non-test changes, newest commit first): built from
    the ticket's own non-merge commits that `base_ref` doesn't have, one `git show` each, so what a base merged
    into the ticket changed is never counted as the ticket's. Renames are shown as a delete and an add."""
    r = ctx.r
    commits = r.run(["git", "log", "--no-merges", "--format=%H", f"{first}..{second}", "--not", base_ref]).split()
    tests, patches = False, []
    for c in commits:
        out = r.run(["git", "diff-tree", "--root", "--no-commit-id", "--no-renames", "-r", "--name-only", "-z", c])
        paths = [p for p in out.split("\0") if p]
        tested, source = split_paths(ctx, paths)
        tests = tests or bool(tested)
        patch = b""
        for i in range(0, len(source), PATHSPEC_CHUNK):
            code, out_b, err = r.run_bytes(["git", "show", "--no-renames", "--binary", "--format=", c, "--",
                                            *[f":(literal){p}" for p in source[i:i + PATHSPEC_CHUNK]]])
            if code:
                raise ContractError(f"`git show {c[:7]}` failed: {err.decode(errors='replace').strip()}")
            patch += out_b
        if patch.strip():
            patches.append(patch)
    return tests, patches


def revert_check_tickets(ctx, base_ref: str, tip: str, merges: list[tuple[str, str, str]], name: str):
    verify = (ctx.project.get("verify_command") or "").strip()
    r = ctx.r
    units = []
    for m, first, second in merges:
        tests, patches = ticket_patch(ctx, base_ref, first, second)
        units.append((m, r.run(["git", "log", "-1", "--format=%s", m]).strip(), tests, patches))
    mixed = [u for u in units if u[2] and u[3]]
    if not mixed:
        return 0, "Revert check: n/a (every merged ticket: no test files or no non-test files changed)", []
    proved, shown, unbuilt, unreversed, passed_there, cant_run = 0, [], [], [], [], []
    with scratch_worktree(ctx, f"revert-check-{name}", tip) as wt:
        more = install_in(ctx, wt)
        on_tip, _ = run_verify_in(r, wt, verify)
        if on_tip:
            return 1, f"Revert check: FAILED: verify fails on the head (exit {on_tip}){more}", []
        for m, subject, _, patches in mixed:
            where = f" (merge {m[:7]}: {subject})"
            fallback = not reversed_at(r, wt, tip, patches)
            if fallback:
                # a later ticket changed the same lines: check this one where it merged, with its own tests
                reversed_at(r, wt, m, [])
                if run_verify_in(r, wt, verify)[0] or not reversed_at(r, wt, m, patches):
                    unreversed.append(where)     # a conflict-resolving merge: n/a here; its ticket PR carried a Red run
                    continue
            code, out = run_verify_in(r, wt, verify)
            tail = [l.rstrip() for l in out.splitlines() if l.strip()][-TAIL_LINES:]
            if code in CANT_RUN:
                cant_run.append(f"exit {code}){where}")
                continue
            if code == 0 and fallback:                   # nothing at the tip can change that old tree: n/a
                passed_there.append(where)
                continue
            if code == 0:
                return 1, f"Revert check: FAILED: verify passes with the change reverted{where}", []
            if bad := didnt_build(out):
                unbuilt.append(f"{bad}{where}")
                continue
            proved += 1
            shown += [f"merge {m[:7]}: {subject}:", *tail]
    if cant_run and not proved:
        return 0, f"Revert check: inconclusive (verify can't run with the change reverted: {cant_run[0]}", shown
    if unbuilt and not proved:
        return 0, f"Revert check: inconclusive (the reverted code didn't build: {unbuilt[0]})", shown
    if (unreversed or passed_there) and not proved:
        why = (f"it won't reverse at the tip, and where it merged verify still passed without it{passed_there[0]}"
               if passed_there else f"no ticket's changes reverse cleanly at the tip or where it merged{unreversed[0]}")
        return 0, f"Revert check: inconclusive ({why})", shown
    return (0, f"Revert check: verify fails with the change reverted (per merged ticket: {proved} proved, "
               f"{len(units) - proved} n/a)", shown)


def reversed_at(r, wt: Path, at: str, patches: list[bytes]) -> bool:
    """Reset the worktree to `at` and reverse the patches there; False when one doesn't apply."""
    r.run(["git", "-C", str(wt), "reset", "--hard", "-q", at])
    r.run(["git", "-C", str(wt), "clean", "-fdq"])
    return all(r.run_bytes(["git", "-C", str(wt), "apply", "-R", "--binary", "--whitespace=nowarn", "-"], input=p)[0] == 0
               for p in patches)


def aggregate_merges(r, base_ref: str, oid: str) -> list[tuple[str, str, str]]:
    """(merge, first parent, second parent) for each ticket merge on the first-parent chain from the fork to
    `oid`, oldest first; empty when that chain holds any commit that isn't a two-parent merge, or when every
    merge only brings the base in (its second parent is already in `base_ref`)."""
    since = r.run(["git", "merge-base", base_ref, oid]).strip()
    rows = [l.split() for l in r.run(["git", "rev-list", "--first-parent", "--parents", f"{since}..{oid}"]).splitlines()]
    if any(len(row) != 3 for row in rows):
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
    tested, kept = split_paths(ctx, [p for _, p in changed])
    source = [(s, p) for s, p in changed if p in kept]
    if not tested:
        return 0, "Revert check: n/a (no test files changed)", []
    if not source:
        return 0, "Revert check: n/a (no non-test files changed)", []
    with scratch_worktree(ctx, f"revert-check-{name}", oid) as wt:
        more = install_in(ctx, wt)
        on_head, _ = run_verify_in(r, wt, verify)
        if on_head:
            return 1, f"Revert check: FAILED: verify fails on the head (exit {on_head}){more}", []
        restore_base_files(r, wt, fork, source)
        code, out = run_verify_in(r, wt, verify)
    tail = [l.rstrip() for l in out.splitlines() if l.strip()][-TAIL_LINES:]
    if code in CANT_RUN:
        return 0, f"Revert check: inconclusive (verify can't run with the change reverted: exit {code})", tail
    if code == 0:
        return 1, "Revert check: FAILED: verify passes with the change reverted", []
    if bad := didnt_build(out):
        return 0, f"Revert check: inconclusive (the reverted code didn't build: {bad})", tail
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

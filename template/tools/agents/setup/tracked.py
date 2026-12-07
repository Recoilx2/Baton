"""The managed block in .gitignore: every file Baton installs must stay committable."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from harness import roles_config
from .base import MANIFEST, PROJECT_OWNED, run
from .gitignore import block_lines, compose, managed_span, record_gitignore_line
from .report import Report


class GitError(Exception):
    """git failed in a way that says nothing about whether a file is ignored."""


def _check_ignore(cwd: Path, rels: list[str], by_rules: bool, extra: list[str] = ()) -> dict[tuple[str, str, str], list[str]]:
    r = subprocess.run(["git", *extra, "check-ignore", "-v", "-z", "--stdin"] + (["--no-index"] if by_rules else []),
                       cwd=cwd, capture_output=True, text=True, input="\0".join(rels) + "\0")
    if r.returncode not in (0, 1):
        raise GitError((r.stderr or r.stdout).strip() or f"git check-ignore exited {r.returncode}")
    f = r.stdout.split("\0")
    out: dict[tuple[str, str, str], list[str]] = {}
    for src, line, pat, rel in zip(f[0::4], f[1::4], f[2::4], f[3::4]):
        if not pat.startswith("!"):                  # a "!" match re-includes the file
            out.setdefault((src, line, pat), []).append(rel)
    return out


def ignored_files(root: Path, rels: list[str], by_rules: bool = False) -> dict[tuple[str, str, str], list[str]]:
    """Files git would ignore, by the rule that does it (source, line, pattern). Tracked files count
    only with by_rules, which judges the rules alone. A git error raises GitError, never "not ignored"."""
    return _check_ignore(root, rels, by_rules) if rels else {}


def sandbox_ignored(root: Path, text: str, paths: list[str]) -> dict[str, tuple[str, str, str]]:
    """Which of `paths` would the project ignore if its root .gitignore read `text`? Asked of a temporary repo with the
    project's other ignore files (nested, info/exclude, core.excludesFile) and the same layout, so the project's own
    files are never touched. Returns path -> (source, line, pattern) for the ignored ones, judged by rules alone."""
    if not paths:
        return {}
    code, gx = run(["git", "config", "--get", "core.excludesFile"], cwd=root)
    code2, info = run(["git", "rev-parse", "--git-path", "info/exclude"], cwd=root)
    with tempfile.TemporaryDirectory(prefix="baton-ignore-") as d:
        box = Path(d)
        subprocess.run(["git", "init", "-q"], cwd=box, capture_output=True, check=True)
        folders = {a.as_posix() for rel in paths for a in Path(rel).parents if a.as_posix() != "."}
        for d in sorted(folders):                              # only the ignore files that can reach these paths
            if (root / d / ".gitignore").is_file():
                (box / d).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(root / d / ".gitignore", box / d / ".gitignore")
        (box / ".gitignore").write_bytes(text.encode("utf-8", "surrogateescape"))
        src_info = (root / info) if code2 == 0 and not Path(info).is_absolute() else Path(info) if code2 == 0 else None
        if src_info and src_info.is_file():
            (box / ".git/info").mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src_info, box / ".git/info/exclude")
        for rel in paths:                                     # mirror the layout: folders, files, and links as links
            real, dest = root / rel, box / rel
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                if real.is_symlink():
                    os.symlink(".", dest)
                elif real.is_dir():
                    dest.mkdir(exist_ok=True)
                else:
                    dest.touch()
            except (FileExistsError, NotADirectoryError):
                pass
        extra = ["-c", f"core.excludesFile={os.path.expanduser(gx)}"] if code == 0 and gx.strip() else []
        rules = _check_ignore(box, list(paths), True, extra)
    return {f: rule for rule, fs in rules.items() for f in fs}


def symlink_above(root: Path, rel: str) -> Path | None:
    """The first symlinked folder rel is reached through, or None. git never tracks paths behind one."""
    p = root
    for part in Path(rel).parts[:-1]:
        p = p / part
        if p.is_symlink():
            return p
    return None


def beyond_symlink(root: Path, rel: str) -> bool:
    """Is rel reached through a symlink? (Its target is checked on its own, if the target is in the repo.)"""
    return symlink_above(root, rel) is not None


def points_outside(root: Path, p: Path) -> bool:
    """Does the symlink p lead out of the repo? A loop or a dangling link resolves to a path that doesn't exist (this
    works the same on every Python, unlike strict resolving), and counts as leading out."""
    real = os.path.realpath(p)
    if not os.path.exists(real):
        return True
    try:
        Path(real).relative_to(root.resolve())
        return False
    except ValueError:
        return True


def describe_link(link: Path) -> str:
    real = os.path.realpath(link)
    return f"points to {real}, outside the repo" if os.path.exists(real) else "can't be resolved (a loop or a broken link)"


def escaping_link(root: Path, rel: str) -> Path | None:
    """A symlink on the way to rel (or rel itself) whose target is outside the repo, else None."""
    link = symlink_above(root, rel)
    if link is not None and points_outside(root, link):
        return link
    f = root / rel
    return f if f.is_symlink() and points_outside(root, f) else None


MAX_EXCEPTIONS = 300


def recorded_agent_files(root: Path) -> list[str]:
    """Every agent_file project.json records for a role (wherever it lives) that exists."""
    out = []
    for r in roles_config(root).values():
        f = r.get("agent_file") if isinstance(r, dict) else None
        if isinstance(f, str) and f and not f.startswith("/") and ".." not in Path(f).parts and (root / f).is_file():
            out.append(Path(f).as_posix())
    return sorted(set(out))


def rule_home(src: str, root: Path) -> str:
    """Where an ignore rule lives, in words the owner can act on."""
    p = Path(src)
    if not p.is_absolute() and p.as_posix() == ".gitignore":
        return "the project's .gitignore"
    if not p.is_absolute() and p.name == ".gitignore":
        return f"the nested {src}"
    if p.as_posix().endswith("info/exclude"):
        return f"{src} (local to this clone)"
    return f"core.excludesFile ({src}, outside the repo)"


def personal_probes(root: Path, dirs: list[str], baton: set[str], containers: list[str] = ()) -> list[str]:
    """Paths under each dir that aren't Baton's: files already there (tracked or not) and typical new ones."""
    out = []
    for d in dirs:
        out += [f"{d}/{x}" for x in ("settings.local.json", "commands/x.md", "_probe/x.md") if not beyond_symlink(root, f"{d}/{x}")]
        code, listed = run(["git", "ls-files", "-z", "--cached", "--others", "--", d], cwd=root)   # not a crawl of the tree
        for rel in sorted(listed.split("\0"))[:2000] if code == 0 else []:
            if rel and rel not in baton and (root / rel).is_file() and not beyond_symlink(root, rel):
                out.append(rel)
    out += [f"{c}/{x}" for c in containers for x in ("personal-x.md", "personal-x/f.md") if not beyond_symlink(root, f"{c}/{x}")]
    return sorted(set(out) - baton)


def is_leaf_package(node: str) -> bool:
    """A folder directly under a skills folder: all of it is Baton's, so it needs no ignore of its own."""
    return Path(node).parent.name == "skills"


def generate_lines(root: Path, targets: list[str], baseline: str, fine: frozenset = frozenset()) -> tuple[list[str], list[str]]:
    """The smallest exceptions, judged against the project's own rules (`baseline`): a plain `!path` for a path that is
    itself ignored; for one under an ignored folder, `!folder` then `folder/*` (so what isn't Baton's stays ignored) down
    to it. A skill folder is freed whole, unless it is in `fine`, where it gets the folder form like any other.
    Returns (lines, the folders that got a `folder/*`)."""
    nodes_all = sorted({"/".join(p.split("/")[:i + 1]) for p in targets for i in range(len(p.split("/")))})
    ignored = set(sandbox_ignored(root, baseline, nodes_all))
    lines, seen, containers, leaves = [], set(), [], []

    def add(x: str):
        if x not in seen:
            seen.add(x)
            lines.append(x)
    for p in sorted(targets):
        parts = p.split("/")
        nodes = ["/".join(parts[:i + 1]) for i in range(len(parts))]
        start = next((i for i, n in enumerate(nodes) if n in ignored), None)
        if start is None:
            continue
        for i in range(start, len(nodes)):
            add(f"!{nodes[i]}")
            if i == len(nodes) - 1:
                break
            if is_leaf_package(nodes[i]) and nodes[i] not in fine:
                leaves.append(nodes[i])
                break
            add(f"{nodes[i]}/*")
            containers.append(nodes[i])
    for c in sorted(set(containers)):                          # many sibling skill folders become one pattern
        names = sorted(Path(l).name for l in leaves if Path(l).parent.as_posix() == c)
        prefix = os.path.commonprefix(names)
        if len(names) >= 3 and len(prefix) >= 2:
            existing = [d.name for d in (root / c).iterdir() if d.name.startswith(prefix)]     # files count too
            if set(existing) <= set(names):
                first = lines.index(f"!{c}/{names[0]}")
                lines = [l for l in lines if l not in {f"!{c}/{n}" for n in names}]
                lines.insert(first, f"!{c}/{prefix}*")
    return lines, sorted(set(containers))


def write_gitignore(gi: Path, text: str, read: bytes) -> bool:
    """Replace .gitignore in one step, so a kill never leaves half a file, and only if it is still what was read
    (False when someone changed it meanwhile). The temporary file is unique and never left behind."""
    fd, name = tempfile.mkstemp(prefix=gi.name + ".", suffix=".baton-tmp", dir=gi.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8", "surrogateescape"))
        if (gi.read_bytes() if gi.exists() else b"") != read:
            return False
        os.replace(name, gi)
        return True
    finally:
        if os.path.exists(name):
            os.unlink(name)


def settle_block(root: Path, text: str, span, nl: str, baseline: str, rels: list[str], targets: list[str],
                want: list[str], containers: list[str]):
    """The one place that decides the block, for `check` and `--fix` alike, in the sandbox: the coarse form, or the
    finer one when a skill folder holds a personal file the coarse form would expose. Returns (the whole .gitignore
    that would result, its block lines, why no block works: "" when one does)."""
    fine: frozenset = frozenset()
    why_not, cand = "", text
    for _ in range(2):
        dirs = sorted({p.split("/")[0] for p in targets if "/" in p})
        probes = personal_probes(root, dirs, set(rels), containers)
        block = compose(want, nl) if want else ""
        cand = (text[:span[0]] + block + text[span[1]:]) if span else \
            text + (nl if text and not text.endswith("\n") else "") + block
        if len(want) > MAX_EXCEPTIONS:
            return cand, want, f"it would take {len(want)} exception lines"
        before, after = set(sandbox_ignored(root, text[:span[0]] + text[span[1]:] if span else text, probes)), \
            set(sandbox_ignored(root, cand, probes))
        left_rules = sandbox_ignored(root, cand, targets)
        left = sorted(left_rules)
        freed = sorted(before - after)
        if not left and after == before:
            return cand, want, ""
        if left:
            # a nested or later rule is the real blocker: name it, not a personal file a block would free
            src, line, pat = left_rules[left[0]]
            why_not = f"{rule_home(src, root)}:{line} `{pat}` still ignores {left[0]}"
        elif freed and not fine and not (after - before):
            # a skill folder holds a personal file the coarse form would expose: free only the Baton files in it
            fine = frozenset(a for f in freed for a in ("/".join(f.split("/")[:i]) for i in range(1, len(f.split("/"))))
                             if is_leaf_package(a))
            if fine:
                want, containers = generate_lines(root, targets, text[:span[0]] + text[span[1]:] if span else text, fine)
                continue
        if not why_not:
            why_not = ("it would expose " + freed[0]) if freed else ("no set of exceptions in .gitignore frees " +
                       (", ".join(left[:2]) if left else "them") + " without changing other paths")
        break
    return cand, want, why_not


def check_tracked(root: Path, rep: Report, man: dict, fix: bool):
    """Every file Baton installs must be committable: a rule like `.claude/*` silently drops them. Baton keeps one
    managed block in .gitignore; `--fix` rewrites it whole and nothing outside its markers is ever read or touched.
    Everything is decided in a temporary copy of the ignore setup: only `--fix` writes the real file, once."""
    agent_files = recorded_agent_files(root)
    rels = sorted({*man.get("files", {}), *(r for r in PROJECT_OWNED), ".claude/settings.json", *agent_files})
    rels = [r for r in rels if (root / r).is_file() or (root / r).is_symlink()]   # a broken link still counts
    escaped = {}
    for r in rels:
        link = escaping_link(root, r)
        if link is not None:
            escaped.setdefault(link, []).append(r)
    for link, files in escaped.items():
        rep.fail(f"{len(files)} Baton files are reached through the symlink {link.relative_to(root)}, which "
                 f"{describe_link(link)}, so git won't commit them; make it a real folder")
    rels = [r for r in rels if (root / r).is_file()]
    links = sorted({symlink_above(root, r).relative_to(root).as_posix() for r in rels
                    if symlink_above(root, r) is not None and not escaping_link(root, r)})
    rels = [r for r in rels if not beyond_symlink(root, r)] + links   # an in-repo link is itself a path git commits
    gi = root / ".gitignore"
    why_not, kept = "", False
    try:
        raw = gi.read_bytes() if gi.exists() else b""
        text, nl = raw.decode("utf-8", "surrogateescape"), "\r\n" if b"\r\n" in raw else "\n"
        span = managed_span(text)
        if span is None and re.search(r"^# >>> baton\b", text, re.M):
            rep.fail("Baton's begin marker `# >>> baton` in .gitignore has no end marker `# <<< baton`; add it or remove the begin line")
            return
        baseline = text[:span[0]] + text[span[1]:] if span else text      # the project's own rules alone
        base = sandbox_ignored(root, baseline, rels)                    # path -> (source, line, pattern)
        targets = sorted(base)
        want, containers = generate_lines(root, targets, baseline) if targets else ([], [])
        current = block_lines(text, span)
        outside = [f for f, (src, _, _) in base.items() if Path(src).is_absolute() or Path(src).name != ".gitignore"]
        cand = None
        if not outside and (targets or current):
            cand, want, why_not = settle_block(root, text, span, nl, baseline, rels, targets, want, containers)
        differs = cand is not None and cand != text
        if fix and differs and not why_not:
            if not write_gitignore(gi, cand, raw):
                rep.fail(".gitignore changed while setup was working on it; run it again")
                return
            created = man.setdefault("created", {})
            if record_gitignore_line(created, raw, cand):
                (root / MANIFEST).write_text(json.dumps(man, indent=2) + "\n")
            kept = True
            rep.fixed("managed block in .gitignore " + ("removed (nothing needs it)" if not want else
                      "updated" if span else "written") + (f": {len(want)} exception lines" if want else ""))
        hits = ignored_files(root, rels)
    except GitError as e:
        rep.fail(f"git check-ignore failed, so it isn't known whether Baton's files are ignored: {e}")
        return
    if kept:
        text = gi.read_text(errors="replace")
        span = managed_span(text)
        differs = False
    if differs and not outside:
        rep.fail("the managed block in .gitignore differs from what `tools/agents/setup check --fix` would write" +
                 (f" ({why_not}: change the rule that ignores them, named below)" if why_not else "; run it"))
    first = text.count("\n", 0, span[0]) + 1 if span else 0
    last = first + text[span[0]:span[1]].count("\n") - 1 if span else -1
    for (src, line, pat), files in hits.items():
        shown = ", ".join(files[:2]) + (f" and {len(files) - 2} more" if len(files) > 2 else "")
        home = rule_home(src, root)
        if src == ".gitignore" and line.isdigit() and first <= int(line) <= last:
            how = "the managed block ignores them; " + ("run tools/agents/setup check --fix to rewrite it" if differs else "it matches what --fix writes, so report this")
            rep.fail(f"{len(files)} Baton files are gitignored ({shown}) by the managed block in .gitignore, so they won't be committed; {how}")
            continue
        if Path(src).is_absolute() or Path(src).name != ".gitignore":
            how = f"--fix only edits the project's .gitignore; the rule is in {home}: change it there"
        elif Path(src).as_posix() != ".gitignore":
            how = f"the rule is in the nested {src}, which wins over the project's .gitignore: fix that rule first"
        elif outside:
            how = "--fix will handle this .gitignore rule once the other rule(s) listed here are dealt with"
        elif differs and not why_not and not fix:
            how = "run tools/agents/setup check --fix to add the exceptions"
        elif why_not:
            how = f"--fix can't free them ({why_not}); change that rule by hand in {home}"
        else:
            how = f"a rule that wins over Baton's managed block; change it in {home}"
        rep.fail(f"{len(files)} Baton files are gitignored by {src}:{line} `{pat}` ({shown}), so they won't be committed; {how}")
    if not hits and not escaped and not differs:
        rep.ok(f"{len(rels)} Baton files aren't gitignored")
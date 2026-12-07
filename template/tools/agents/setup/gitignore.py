"""Baton's simple .gitignore blocks and folders: what install and check write, and what uninstall takes off."""
from __future__ import annotations

import re
from pathlib import Path

from .base import worktree_folder
from .report import Report

IGNORED_DIRS = {".work": "Agent scratch (baton)",
                "__pycache__": "Python bytecode (baton)",
                ".playwright-mcp": "Playwright MCP snapshots (baton)"}

ENV_OK = {".env.example", ".env.sample", ".env.template"}

# The manifest is tracked and shared, so install records in its `created` only what is shared and tracked: files that
# were already there, whether it created .gitignore or added a final newline (and the last line it left then),
# whether it created .work/, and the sha256 of the CI workflow `ci --write` created. No file content goes in the
# manifest. Anything per-machine (git config, the worktree folder, settings.local.json, what git tracks in .work/)
# uninstall finds by a fixed rule, never by a record.
TAG = "(baton)"          # every .gitignore block Baton writes starts with a comment line ending in this tag


def remember_gitignore_last_line(created: dict, text: str, nl: str = "\n"):
    """The one place that records the last line Baton leaves, in the file's own line endings."""
    if created.get("gitignore_newline"):
        lines = text.splitlines(keepends=True)
        if lines:
            created["gitignore_last_line"] = lines[-1].replace("\n", nl)


def record_gitignore_line(created: dict, raw: bytes, text: str) -> bool:
    """`check --fix` rewrote .gitignore: keep the line it left last if a final newline was added. True if the record
    changed, so callers write the manifest only when there is something to write."""
    before = dict(created)
    if raw and not raw.endswith(b"\n") and text.endswith("\n"):
        created["gitignore_newline"] = True
    remember_gitignore_last_line(created, text)
    return created != before


def append_gitignore(gi: Path, text: str, created: dict | None = None):
    """Append lines to .gitignore in the file's own line ending (never LF into a CRLF file). When install passes
    `created`, remember the last line it leaves and a final newline it had to add, so uninstall can undo just that."""
    nl = "\r\n" if gi.exists() and b"\r\n" in gi.read_bytes() else "\n"
    if gi.exists() and gi.stat().st_size:
        if not gi.read_bytes().endswith(b"\n"):
            text = "\n" + text                              # end the file's last line first
            if created is not None:
                created["gitignore_newline"] = True
        text = "\n" + text                                  # a blank line before every block, which uninstall takes off
    if created is not None:
        remember_gitignore_last_line(created, text, nl)
    with gi.open("a", newline="") as f:
        f.write(text.replace("\n", nl))


def ensure_folders(root: Path, rep: Report, fix: bool = True, created: dict | None = None):
    work = root / ".work"
    if not work.exists():
        if fix:
            (work / "tmp").mkdir(parents=True, exist_ok=True)
            rep.fixed(".work/ created")
        else:
            rep.fail(".work/ missing")
    else:
        rep.ok(".work/ exists")
    gi = root / ".gitignore"
    lines = gi.read_text().splitlines() if gi.exists() else []
    for d, why in IGNORED_DIRS.items():
        lines = gi.read_text().splitlines() if gi.exists() else []
        if any(l.strip() in (d, d + "/", "/" + d, "/" + d + "/") for l in lines):
            rep.ok(f"{d}/ is gitignored")
        elif fix:
            append_gitignore(gi, baton_block(f"# {why}"), created)
            rep.fixed(f"{d}/ added to .gitignore")
        else:
            rep.fail(f"{d}/ not in .gitignore")
    lines = gi.read_text().splitlines() if gi.exists() else []
    if not any(l.strip() in (".env", "/.env", ".env*") for l in lines):
        if fix:
            append_gitignore(gi, baton_block(ENV_HEADER), created)
            rep.fixed("env files added to .gitignore")
        else:
            rep.fail("env files (.env) not in .gitignore")
    else:
        rep.ok("env files are gitignored")
    wt = worktree_folder(root)
    if not wt.exists():
        if fix:
            wt.mkdir(parents=True, exist_ok=True)
            rep.fixed(f"worktree folder created: {wt}")
        else:
            rep.warn(f"worktree folder missing: {wt}")
    else:
        rep.ok(f"worktree folder: {wt}")


LOCAL_SETTINGS = ".claude/settings.local.json"

ENV_HEADER = f"# Env files hold secrets {TAG}"

LOCAL_HEADER = f"# Machine-local Claude Code settings {TAG}"

# Every .gitignore block Baton writes (any version since 2.1): its header comment and exactly the lines under it. The
# writer and uninstall both read this, so what is written is what is removed.
# Folders an older install gitignored and 7.14 no longer does: never added, only recognised, so uninstall still
# removes the block a project's manifest-era install wrote (and sync leaves an existing line alone).
RETIRED_IGNORED_DIRS = {".serena": "Serena cache (baton)"}

BLOCKS = {**{f"# {why}": [f"{d}/"] for d, why in {**IGNORED_DIRS, **RETIRED_IGNORED_DIRS}.items()},
          ENV_HEADER: [".env", ".env.*", *(f"!{n}" for n in sorted(ENV_OK))], LOCAL_HEADER: [LOCAL_SETTINGS]}


def baton_block(header: str) -> str:
    return "".join(f"{l}\n" for l in [header, *BLOCKS[header]])


def strip_gitignore(text: str, last_line: str | None = None) -> tuple[str, list[str]]:
    """.gitignore without Baton's lines: the managed block by its markers, and each block by its (baton) header and
    exactly the lines BLOCKS says Baton wrote under it (the first other line ends it, so a user's line inside or right
    after stays), with the blank line Baton put before it and, if the file still ends with the line setup left last,
    the final newline setup added."""
    ends_with_ours = bool(last_line) and text.endswith(last_line)
    gone = []
    span = managed_span(text)
    if span:
        text = text[:span[0]] + text[span[1]:]
        gone.append("the managed block")
    lines, out, i = text.splitlines(keepends=True), [], 0
    while i < len(lines):
        head = lines[i].strip()
        if head in BLOCKS:
            mine = set(BLOCKS[head])
            i += 1
            while i < len(lines) and lines[i].strip() in mine:
                i += 1
            if out and not out[-1].strip():
                out.pop()
            gone.append(head.lstrip("# "))
            continue
        out.append(lines[i])
        i += 1
    text = "".join(out)
    if gone and ends_with_ours:
        text = re.sub(r"\r?\n\Z", "", text, count=1)
    return text, gone


# Baton's one managed block in .gitignore. BEGIN is a stable marker: every project already carries this exact line.
BEGIN = "# >>> baton (managed by tools/agents/setup.py; edit outside this block)"

END = "# <<< baton"

SPAN_RE = re.compile(r"^# >>> baton\b[^\r\n]*\r?\n.*?^# <<< baton\b[^\r\n]*(?:\r?\n|$)", re.M | re.S)


def managed_span(text: str) -> tuple[int, int] | None:
    """Where Baton's one managed block is: everything from its begin marker to its end marker is Baton's, and
    nothing outside the markers is ever read as Baton's, touched or blamed."""
    m = SPAN_RE.search(text)
    return (m.start(), m.end()) if m else None


def compose(lines: list[str], nl: str = "\n") -> str:
    return nl.join([BEGIN, *lines, END]) + nl


def block_lines(text: str, span) -> list[str]:
    return [l.strip() for l in text[span[0]:span[1]].splitlines()[1:-1]] if span else []
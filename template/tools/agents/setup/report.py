"""The check report: Report, the session-start block and the notices it carries."""
from __future__ import annotations

from pathlib import Path

from harness import ROLE_NAMES, roles_config
from .base import CONTRACT, agents_md_is_projects_own, contract_version, vstr

AGENTS_MD_NOTE = ("[agents] Note: AGENTS.md is still the project's own file; where it differs, "
                  "run `python3 tools/agents/ticket.py next` and follow it.")
WATCH_NOTICE = ".work/watch/notice.md"       # written by watch.py when it couldn't use notify_command


class Report:
    def __init__(self):
        self.lines: list[tuple[str, str]] = []

    def ok(self, msg): self.lines.append(("OK", msg))
    def warn(self, msg): self.lines.append(("WARN", msg))
    def fail(self, msg): self.lines.append(("FAIL", msg))
    def fixed(self, msg): self.lines.append(("FIXED", msg))

    def print(self, title: str):
        print(title)
        for level, msg in self.lines:
            print(f"  {level:5} {msg}")
        counts = {k: sum(1 for l, _ in self.lines if l == k) for k in ("OK", "FIXED", "WARN", "FAIL")}
        print("  " + ", ".join(f"{v} {k.lower()}" for k, v in counts.items()))

    @property
    def failed(self) -> bool:
        return any(l == "FAIL" for l, _ in self.lines)


def roles_line(root: Path) -> str:
    """The one line every session sees: which models are in use, and at what effort."""
    roles = roles_config(root)
    parts = [f"{name} {r.get('model', '?')} (effort {r.get('effort', '?')}, {r.get('harness', '?')})"
             for name in ROLE_NAMES if isinstance(r := roles.get(name), dict)]
    return "[agents] Roles: " + ("; ".join(parts) if parts else "not set; run the setup session")


def finish(rep: Report, a, root: Path) -> int:
    if a.quick:
        print_quick(rep, a, root)
    else:
        rep.print(f"Setup check: {root}")
    return 1 if rep.failed else 0


def watch_notice(root: Path) -> str:
    """The watcher's unread notice (the orchestrator's last session ended with work in flight), as one line;
    `watch.py start` or `stop` clears it."""
    try:
        text = " ".join((root / WATCH_NOTICE).read_text().split())
    except OSError:
        return ""
    return text if len(text) <= 600 else text[:599] + "…"


def print_quick(rep: Report, a, root: Path):
    """Short block for the session-start hook; its output joins the agent's context."""
    print(f"[agents] Contract {vstr(contract_version(root / CONTRACT))}. Start: run "
          "`python3 tools/agents/ticket.py next --role <orchestrator|implementer>` (AGENTS.md). Temp files: .work/.")
    print(roles_line(root))
    for l, m in rep.lines:
        if l == "FIXED":
            print(f"[agents] Fixed: {m}")
    if agents_md_is_projects_own(root):
        print(AGENTS_MD_NOTE)
    notice = watch_notice(root)
    if notice:
        print(f"[agents] Notice: {notice}")
    problems = [(l, m) for l, m in rep.lines if l in ("WARN", "FAIL")]
    if problems:
        print("[agents] Setup check: " + "; ".join(f"{l} {m}" for l, m in problems))
    else:
        print("[agents] Setup check: all OK.")
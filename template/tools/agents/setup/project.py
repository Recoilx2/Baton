"""Edits to docs/agents/project.json and project.md: sync's migrations and the sections setup fills in."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .base import CONTRACT, contract_version, read_origin, vstr

# project.json keys the contract has dropped, with the version that dropped them; sync removes
# exactly these and never any other key a project may have added.
RETIRED_KEYS = {"stale_claim_hours": "5.0", "ci_setup_steps": "8.93.2", "evidence_dir": "8.96", "job_limit": "8.96",
                "keep_session_logs": "8.96", "mirror": "8.96"}
# project.json keys renamed, with the version that renamed them; sync moves the value, so a project's own setting survives.
RENAMED_KEYS = {"restart_after_jobs": ("checkpoint_after_jobs", "7.3")}


def set_section(text: str, heading: str, body: str, before: str = "Project-specific rules") -> str:
    """Replace the body of `## heading` (keeping its comments), or add the section before `## before`."""
    m = re.search(rf"^##\s+{re.escape(heading)}\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    if m:
        comments = "".join(c + "\n\n" for c in re.findall(r"<!--.*?-->", m.group(1), flags=re.S))
        new = f"## {heading}\n\n{comments}" + (body.strip() + "\n\n" if body.strip() else "")
        return text[:m.start()] + new + text[m.end():]
    block = f"## {heading}\n\n" + (body.strip() + "\n\n" if body.strip() else "")
    i = re.search(rf"^##\s+{re.escape(before)}\s*$", text, re.M)
    return text[:i.start()] + block + text[i.start():] if i else text.rstrip("\n") + "\n\n" + block


def migrate_project_json(root: Path, master: Path) -> list[str]:
    """Add template keys the project lacks and drop retired ones; never touch an existing value or an unknown key."""
    pj = root / "docs/agents/project.json"
    if not pj.exists():
        return []
    cfg = json.loads(pj.read_text())
    tpl = json.loads((master / "template/docs/agents/project.json").read_text())
    lines = []
    for old, (new, ver) in RENAMED_KEYS.items():
        if old in cfg and new not in cfg:
            cfg[new] = cfg.pop(old)
            lines.append(f"  project.json: renamed {old} to {new} (renamed in {ver}); kept its value")
    for k, v in tpl.items():
        if k not in cfg:
            cfg[k] = v
            if k != "setup_complete":                # set by the setup PR, or by sync on a finished older install
                lines.append(f"  project.json: added {k} = {json.dumps(v)}")
    for k, ver in RETIRED_KEYS.items():
        if k in cfg:
            del cfg[k]
            lines.append(f"  project.json: removed {k} (retired in {ver})")
    if lines:
        pj.write_text(json.dumps(cfg, indent=2) + "\n")
    return lines


def correct_main_branch(root: Path) -> list[str]:
    """An old project carries the template's main_branch "main" whatever its repo uses: take origin's default."""
    pj = root / "docs/agents/project.json"
    if not pj.exists():
        return []
    cfg = json.loads(pj.read_text())
    if cfg.get("main_branch") != "main":
        return []
    state = read_origin(root)
    if isinstance(state, str) or state[0] == "main":
        return []
    cfg["main_branch"] = state[0]
    pj.write_text(json.dumps(cfg, indent=2) + "\n")
    return [f'  project.json: main_branch "main" corrected to origin\'s default branch "{state[0]}"']


def mark_finished(root: Path, master: Path) -> list[str]:
    """A project synced from before 7.7 was set up in full: record that. Never for an install still being set up."""
    pj = root / "docs/agents/project.json"
    if not pj.exists():
        return []
    cfg = json.loads(pj.read_text())
    if cfg.get("setup_complete"):
        return []
    cfg["setup_complete"] = vstr(contract_version(master / "template" / CONTRACT))
    pj.write_text(json.dumps(cfg, indent=2) + "\n")
    return [f"  project.json: setup_complete = {json.dumps(cfg['setup_complete'])}"]
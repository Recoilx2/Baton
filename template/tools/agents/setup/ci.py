"""`ci --write`: the pull_request verify workflow, written from its example."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from .base import MANIFEST, find_project_root, sha

VERIFY_WORKFLOW = ".github/workflows/verify.yml"

VERIFY_EXAMPLE = VERIFY_WORKFLOW + ".example"


def ci_indent(text: str, spaces: int) -> str:
    """Indent a block so a --setup-step or the verify command is valid YAML under its parent key."""
    pad = " " * spaces
    return "\n".join(pad + line if line.strip() else line for line in text.splitlines())


def normalise_step(step: str) -> str:
    """A --setup-step as a list item at column 0, its other lines kept relative to it: the first line
    may be bare or indented, the rest indented as in the workflow or relative to `- `."""
    if "\t" in step:
        sys.exit("--setup-step can't contain tabs; indent with spaces")
    lines = step.strip("\n").splitlines()
    if not lines or not lines[0].strip().startswith("- "):
        sys.exit("--setup-step must be one step starting with `- uses:` or `- name:`")
    first, rest = lines[0].strip(), [l.rstrip() for l in lines[1:]]
    body = [l for l in rest if l.strip()]
    indents = [len(l) - len(l.lstrip()) for l in body]
    lead = len(lines[0]) - len(lines[0].lstrip())
    keys = [i for l, i in zip(body, indents) if not l.strip().startswith("- ")]
    if any(l.strip().startswith("- ") and (i <= lead or (keys and i < min(keys))) for l, i in zip(body, indents)):
        sys.exit("--setup-step must be one step starting with `- uses:` or `- name:`; pass each step in its own --setup-step")
    if indents and lead:
        shift = lead                                  # the whole step was indented: remove that
    elif indents and 2 not in indents and not re.search(r"[|>][-+0-9]*$", first):
        shift = min(indents) - 2                      # a bare first line over lines indented as in the workflow
    else:
        shift = 0
    if indents and min(indents) < shift + 2:
        sys.exit("--setup-step lines after the first must be indented under it (by at least 2 spaces)")
    rest = [l[shift:] for l in rest]
    return "\n".join([first] + rest)


def workflow_problems(text: str) -> list[str]:
    """Structural checks on the written workflow (no YAML parser here): steps sit at one depth under
    `steps:`, their lines are deeper, and a `run: |` body is more indented than `run:`."""
    rows = [(i, len(l) - len(l.lstrip()), l.strip()) for i, l in enumerate(text.splitlines(), 1)
            if l.strip() and not l.strip().startswith("#")]
    at = next((k for k, (_, _, t) in enumerate(rows) if t == "steps:"), None)
    if at is None:
        return ["no `steps:` in the workflow"]
    out, depth, steps = [], rows[at][1] + 2, rows[at + 1:]
    for k, (n, ind, t) in enumerate(steps):
        if ind == depth and not t.startswith("- "):
            out.append(f"line {n}: a step line at depth {depth} must start with `- `")
        elif depth < ind < depth + 2:
            out.append(f"line {n}: indented {ind}, between the step marker and its keys")
        elif ind < depth:
            out.append(f"line {n}: leaves the steps list")
        if re.match(r"(- )?run:\s*[|>][-+]?$", t):
            key = ind + (2 if t.startswith("- ") else 0)
            if k + 1 >= len(steps) or steps[k + 1][1] <= key:
                out.append(f"line {n}: the `run:` block's body must be indented more than `run:`")
    return out


def cmd_ci(a, root: Path | None = None) -> int:
    """Write the verify workflow from the template, recording the setup steps in project.json."""
    if not a.write:
        sys.exit("use `python3 tools/agents/setup ci --write` to write the verify workflow")
    root = root or find_project_root(getattr(a, "project", None))
    src = root / VERIFY_EXAMPLE
    if not src.exists():
        sys.exit(f"{VERIFY_EXAMPLE} missing; run `python3 tools/agents/setup sync`")
    pj = root / "docs/agents/project.json"
    cfg = json.loads(pj.read_text())
    verify = (a.verify or cfg.get("verify_command") or "").strip()
    if not verify:
        sys.exit("set verify_command in docs/agents/project.json; `ci --write` needs it (or pass --verify)")
    steps = [normalise_step(st) for st in (a.setup_step or [])]
    text = src.read_text()
    setup_yaml = ci_indent("\n".join(steps), 6) if steps else "      # No language setup steps; add them with --setup-step and re-run."
    text = text.replace("{{SETUP_STEPS}}", setup_yaml).replace("{{VERIFY}}", ci_indent(verify, 10))
    problems = workflow_problems(text)
    if problems:
        sys.exit("not writing the workflow, it wouldn't be valid YAML: " + "; ".join(problems[:3]))
    dst = root / VERIFY_WORKFLOW
    rel = os.path.relpath(dst, root).replace(os.sep, "/")
    mpath = root / MANIFEST
    man = json.loads(mpath.read_text()) if mpath.exists() else None
    recorded = (man or {}).get("created", {}).get("files", {}).get(rel, {}).get("after")
    if dst.exists() and dst.read_bytes() != text.encode() and sha(dst) != recorded:
        sys.exit(f"{VERIFY_WORKFLOW} already exists with different content; merge or remove it first, then re-run ci --write")
    overwrote = dst.exists() and dst.read_bytes() != text.encode()
    made = not dst.exists() or overwrote             # ours to track: made now, or Baton's unchanged copy we updated
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text)
    if made and mpath.exists():                              # no manifest: nothing tracked to record in
        created = man.setdefault("created", {})
        created.setdefault("files", {})[rel] = {"after": sha(dst)}
        mpath.write_text(json.dumps(man, indent=2) + "\n")
    cfg["ci_setup_steps"] = steps
    pj.write_text(json.dumps(cfg, indent=2) + "\n")
    print(f"Wrote {VERIFY_WORKFLOW} with {len(steps)} setup step(s); commit it and push so PRs get a verify run.")
    return 0
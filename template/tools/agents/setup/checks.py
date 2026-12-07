"""The `check` command: git, folders, contract, labels, skills, harness, guard, roles and secrets, one verdict each."""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path

from harness import ROLE_NAMES, command_words, harness_commands, roles_config, smoke_verified
from .base import (
    CONTRACT, MANIFEST, SKILL_DESTS, SKIP_DIRS, agents_md_is_projects_own, contract_version,
    find_project_root, main_checkout, run, sha, vstr,
)
from .configs import (
    check_opencode_gh_reads, check_opencode_permissions, check_opencode_shell_bypass, opencode_recorded,
)
from .extras import check_extras
from .gitignore import ENV_OK, ensure_folders
from .guard import check_guard, ensure_hooks, is_git_guard_shim, is_guard_shim
from .probes import cmd_probe, gh_repo_checks, report_gh_checks
from .report import Report, finish
from .tracked import check_tracked


def check_small_fixes(root: Path, rep: Report):
    """Quick tickets land on the standing Small fixes spec's branch; setup files it with `ticket.py small-fixes`."""
    pj = root / "docs/agents/project.json"
    cfg = json.loads(pj.read_text()) if pj.exists() else {}
    if isinstance(cfg.get("small_fixes_spec"), int):
        n = cfg["small_fixes_spec"]
        code, heads = run(["git", "ls-remote", "--heads", "origin", f"spec/{n}-*"], cwd=root)
        if code == 0 and not heads.strip():
            rep.fail(f"Small fixes spec #{n} has no integration branch on origin, so quick tickets fall back to main: "
                     "run `python3 tools/agents/ticket.py small-fixes` (as the orchestrator) to create it")
        else:
            rep.ok(f"Small fixes spec is #{n}")
    else:
        rep.warn("small_fixes_spec not set: run `python3 tools/agents/ticket.py small-fixes` (as the orchestrator) "
                 "to file the standing Small fixes spec and its branch, then commit project.json")


def check_roles(root: Path, rep: Report):
    """Warn about an unusable role table: it is the owner's record of which models run Baton."""
    roles, cmds = roles_config(root), harness_commands(root)
    for name in ROLE_NAMES:
        role = roles.get(name)
        if role is None:
            continue
        if not isinstance(role, dict):
            rep.warn(f"roles.{name} must be an object with model and effort")
            continue
        for field in ("model", "effort"):
            if not role.get(field):
                rep.warn(f"roles.{name} needs {field} (set it in docs/agents/project.json)")
        args = role.get("model_args")
        if args is not None and (not isinstance(args, list) or not all(isinstance(x, str) for x in args)):
            rep.warn(f"roles.{name}.model_args must be a list of strings")
        if name == "implementer" and role.get("hard") is not None:
            hard = role["hard"]
            if not isinstance(hard, dict):
                rep.warn("roles.implementer.hard must be an object with model and effort")
            else:
                for field in ("model", "effort"):
                    if not hard.get(field):
                        rep.warn(f"roles.implementer.hard needs {field}")
                hargs = hard.get("model_args")
                if hargs is not None and (not isinstance(hargs, list) or not all(isinstance(x, str) for x in hargs)):
                    rep.warn("roles.implementer.hard.model_args must be a list of strings")
        agent_file = role.get("agent_file")
        if agent_file and not (root / agent_file).exists():
            rep.warn(f"roles.{name}.agent_file '{agent_file}' doesn't exist")
    check_reviewer_harness(root, rep, roles, cmds)
    impl = roles.get("implementer") or {}
    if not isinstance(impl, dict):
        return
    harness = impl.get("harness") or ""
    # A shared harness is no excuse: the relay still needs its own headless command.
    if cmds and harness not in cmds:
        rep.warn(f"roles.implementer.harness '{harness}' isn't a key of harness_commands; add one, "
                 "since the relay needs a headless command for it")


def check_reviewer_harness(root: Path, rep: Report, roles: dict, cmds: dict):
    """A reviewer on another harness than the orchestrator's runs as a headless run (`relay.py review`): it
    needs a harness_commands entry and a passing reviewer smoke line."""
    orch, rev = roles.get("orchestrator"), roles.get("reviewer")
    if not isinstance(orch, dict) or not isinstance(rev, dict):
        return
    harness = str(rev.get("harness") or "")
    if not harness or harness.lower() == str(orch.get("harness") or "").lower():
        return
    if not any(k.lower() == harness.lower() for k in cmds):
        rep.fail(f"roles.reviewer.harness '{harness}' differs from the orchestrator's and has no harness_commands entry; "
                 "add one, since the orchestrator launches the reviewer there (relay.py review)")
    elif not smoke_verified(root, harness, "reviewer"):
        rep.fail(f"roles.reviewer.harness '{harness}' differs from the orchestrator's and has no passing reviewer smoke "
                 f'line: run `python3 tools/agents/setup smoke --harness "{harness}" --role reviewer`')


def check_harness_commands(root: Path, rep: Report):
    """Each harness's headless binary resolves (Claude Code installed only as the VS Code extension has no
    `claude` on PATH: record the bundled binary's path, or install the CLI)."""
    for name, tpl in harness_commands(root).items():
        try:
            words = command_words(tpl)
        except ValueError as e:
            rep.fail(f"harness_commands[{name}] {e}")
            continue
        if shutil.which(words[0]):
            rep.ok(f"{name}: headless binary {words[0]} resolves")
        else:
            rep.fail(f"{name}: headless binary {words[0]} not found. For Claude Code installed only as the VS Code "
                     "extension, put the bundled binary's path in harness_commands with `*` for the version folder "
                     "(see harnesses/claude-code.md) or install the CLI")
            continue
        if name.lower().replace(" ", "") == "opencode" and "--agent" not in words:
            rep.warn(f"{name}: the headless command has no `--agent {{role}}`, so `opencode run` starts the built-in build "
                     "agent and .opencode/agents/<role>.md never loads (harnesses/opencode.md, Headless command)")
        raw = tpl[0] if isinstance(tpl, list) else shlex.split(tpl)[0]
        if re.search(r"[-/]\d+\.\d+\.\d+[-/]", raw) and not any(ch in raw for ch in "*?["):
            rep.warn(f"{name}: {raw} pins a versioned folder, which an update removes; put `*` for the version")


def check_agents_md(root: Path, rep: Report):
    """On an existing project install leaves the project's own AGENTS.md alone until its migration cleanup ticket
    lands, so the first sessions would read stale rules without Baton's. The full check says so; `--quick` (the
    session-start hook) doesn't warn, since a session can't act on it: print_quick adds one plain line instead."""
    if agents_md_is_projects_own(root):
        rep.warn("AGENTS.md is the project's own file, not Baton's: agents read stale rules without Baton's until "
                 "the migration cleanup ticket lands (the move listed in .work/migration.md); file or finish it")


def cmd_check(a, root: Path | None = None, writing: bool = False) -> int:
    root = root or find_project_root(getattr(a, "project", None))
    if getattr(a, "probe", False):
        return cmd_probe(a, root)
    rep = Report()
    here = Path.cwd().resolve()

    # 1. git
    code, top = run(["git", "rev-parse", "--show-toplevel"], cwd=here)
    if code == 0 and Path(top).resolve() == root:
        rep.ok("running at the repo's top level")
    elif code == 0 and Path(top).resolve().parent.parent == main_checkout(root).parent / ".worktrees":
        rep.ok(f"running in a worktree of {root.name}")
    elif code == 0 and not getattr(a, "project", None):
        rep.warn(f"running in {top}, not at {root} or its worktree folder")
    code, url = run(["git", "remote", "get-url", "origin"], cwd=root)
    if code == 0 and "github.com" in url:
        rep.ok("origin points at GitHub")
    else:
        rep.fail("no GitHub remote named origin")
    if not a.quick:
        code, _ = run(["gh", "auth", "status"], cwd=root)
        rep.ok("gh authenticated") if code == 0 else rep.fail("gh not authenticated")
        code, out = run(["gh", "repo", "view", "--json", "nameWithOwner,isPrivate"], cwd=root)
        if code == 0:
            info = json.loads(out)
            rep.ok(f"gh targets {info['nameWithOwner']} ({'private' if info['isPrivate'] else 'public'})")
        report_gh_checks(rep, gh_repo_checks(root))

    # 2. folders
    ensure_folders(root, rep, fix=a.fix)
    ensure_hooks(root, rep, fix=a.fix or a.quick)

    # 3. contract
    mpath = root / MANIFEST
    if not mpath.exists():
        rep.fail("not installed (no contract manifest); run install from the master copy")
        return finish(rep, a, root)
    man = json.loads(mpath.read_text())
    local_v = contract_version(root / CONTRACT)
    rep.ok(f"contract {vstr(local_v)} (from master {man.get('master_commit')})")
    edited = [rel for rel, h in man.get("files", {}).items()
              if (root / rel).exists() and sha(root / rel) != h]
    missing = [rel for rel in man.get("files", {}) if not (root / rel).exists()]
    for rel in edited:
        rep.warn(f"edited by hand (sync won't overwrite): {rel}")
    for rel in missing:
        rep.fail(f"contract file missing: {rel}")
    if not a.quick:
        check_agents_md(root, rep)
    master = Path(man.get("master", ""))
    master_v = contract_version(master / "template" / CONTRACT)
    if master_v and local_v and master_v > local_v:
        kind = "MAJOR (owner approval needed)" if master_v[0] > local_v[0] else "MINOR"
        rep.warn(f"master has contract {vstr(master_v)}: {kind} update; run `python3 tools/agents/setup sync`")

    # 4. GitHub labels and workflow
    if not a.quick:
        code, out = run([sys.executable, str(root / "tools/agents/ticket.py"), "labels"]
                        + (["--apply"] if a.fix else []), cwd=root)
        if code == 0:
            if a.fix and ("missing" in out or "differs" in out):
                rep.fixed("labels synced from labels.json")
            else:
                rep.ok("labels match labels.json")
        else:
            rep.fail("labels differ from labels.json (run with --fix): " + out.replace("\n", "; "))
    if not a.quick:
        check_small_fixes(root, rep)
    wf = root / ".github/workflows/agents-contract.yml"
    rep.ok("contract workflow present") if wf.exists() else rep.fail("contract workflow missing")

    # 5. skills, resolved by path
    check_skills(root, rep, fix=a.fix or writing)
    check_tracked(root, rep, man, a.fix)

    # 6. other harness
    oc = [p for p in (root / "opencode.json", root / ".opencode", Path.home() / ".config/opencode",
                      root.parent / ".config/opencode", root.parent / ".opencode") if p.exists()]
    recorded = opencode_recorded(root)
    if recorded:
        rep.ok("OpenCode recorded in docs/agents/project.md (Harness locations)")
    elif oc:
        rep.ok("OpenCode config found: " + ", ".join(str(p) for p in oc))
    else:
        rep.warn("no OpenCode config found in the usual places (if it isn't used, record "
                 "'- OpenCode: not used' under Harness locations in docs/agents/project.md)")
    if not a.quick and not recorded:
        rep.warn("OpenCode session-start hook and guard PATH: unverified; look them up and record in docs/agents/project.md")
    check_opencode_shell_bypass(root, rep)
    check_opencode_gh_reads(root, rep)
    check_opencode_permissions(root, rep)

    # 6b. headless commands and extras (contract 5.0): the full check only, since a session at start
    # can't fix another harness's binary or an unset key
    if not a.quick:
        check_harness_commands(root, rep)
        check_extras(root, rep)

    # 6c. role table: which model and effort plays each role (setup session fills it in)
    check_roles(root, rep)

    # 7. hooks (Claude Code)
    st = root / ".claude/settings.json"
    if st.exists() and "tools/agents/setup" in st.read_text() and "SessionStart" in st.read_text():
        rep.ok("Claude Code session-start hook present")
    else:
        rep.warn("Claude Code session-start hook missing (.claude/settings.json)")

    # 8. guard: detected, not assumed
    check_guard(root, rep, a.harness, a.fix)
    if not a.quick and not recorded and not (is_guard_shim(shutil.which("gh"))
                                             and is_git_guard_shim(shutil.which("git"))):
        rep.warn("OpenCode: put tools/agents/guard first on its PATH and record how in docs/agents/project.md "
                 "(not checkable from this shell)")

    # 8b. harness-global rule files that contradict the contract
    for g in global_rule_conflicts(root):
        rep.warn(g)

    # 9. secrets: paths only, never contents
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for f in filenames:
            if (f == ".env" or f.startswith(".env.")) and f not in ENV_OK:
                found.append(Path(dirpath, f).relative_to(root).as_posix())
    if found:
        rep.warn("secret files inside the repo (keys belong in a secret store or the harness environment): "
                 + ", ".join(found))
    else:
        rep.ok("no .env files inside the repo")
    return finish(rep, a, root)


CONFLICT_PATTERNS = [
    (r"the human merges", "says the human merges; the contract has the orchestrator merge"),
    (r"merge anything", "says agents never merge; the contract has the orchestrator merge"),
    (r"\*\*Status:\*\* done \| partial \| stuck\s*\n\s*\*\*Did:", "uses the old 5-line handoff; the contract's has 10 lines"),
]

GOVERNS_LINE = ("In a repo with docs/agents/contract.md, that contract governs all GitHub work; "
                "where this file disagrees, the contract wins.")


def global_rule_conflicts(root: Path) -> list[str]:
    """Harness-global rule files on this machine that contradict the contract.
    Fixed by adding GOVERNS_LINE at the top of each (the owner's call)."""
    homes = {Path.home(), root.parent}
    files = [h / rel for h in homes for rel in (".claude/CLAUDE.md", ".config/opencode/AGENTS.md")]
    out = []
    for f in files:
        if not f.exists():
            continue
        text = f.read_text()
        if GOVERNS_LINE in text:
            continue
        hits = [why for pat, why in CONFLICT_PATTERNS if re.search(pat, text, re.I)]
        if hits:
            out.append(f"{f} {'; '.join(hits)}. Fix (owner approves): add at the top: \"{GOVERNS_LINE}\"")
    return out


def check_skills(root: Path, rep: Report, fix: bool = False):
    cfg_path = root / "docs/agents/skills.json"
    if not cfg_path.exists():
        rep.fail("docs/agents/skills.json missing")
        return
    cfg = json.loads(cfg_path.read_text())
    subs = {"{root}": str(root), "{workspace}": str(root.parent), "~": str(Path.home())}
    dirs = []
    for d in cfg["search"]:
        for k, v in subs.items():
            d = d.replace(k, v)
        dirs.append(Path(d))
    for name in cfg.get("ours", []):
        absent = [d for d in SKILL_DESTS if not (root / d / "skills" / name / "SKILL.md").exists()]
        if absent:
            rep.fail(f"our skill {name} missing from " + ", ".join(f"{d}skills/" for d in absent))
    if cfg.get("ours"):
        rep.ok(f"{len(cfg['ours'])} baton skills checked in .claude/skills and .agents/skills")
    shadowing = [n for n in cfg.get("superseded", []) for d in SKILL_DESTS
                 if (root / d / "skills" / n / "SKILL.md").exists()]
    if shadowing:
        rep.warn("Matt's originals installed next to our bt- versions (use the bt- ones): "
                 + ", ".join(sorted(set(shadowing))))
    lock = root / "skills-lock.json"
    if lock.exists():
        upstream = json.loads(lock.read_text()).get("skills", {})
        stale = []
        for name in cfg.get("ours", []):
            f = root / ".agents/skills" / name / "SKILL.md"
            m = re.search(r"computedHash ([0-9a-f]{12})", f.read_text()) if f.exists() else None
            base = name.removeprefix("bt-")
            if m and base in upstream and not upstream[base].get("computedHash", "").startswith(m.group(1)):
                stale.append(base)
        if stale:
            rep.warn("Matt's upstream changed since our bt- versions were derived (regenerate them in the "
                     "master copy): " + ", ".join(stale))
    resolved = {}
    for name in cfg["required"] + cfg.get("optional", []):
        hit = next((d / name / "SKILL.md" for d in dirs if (d / name / "SKILL.md").exists()), None)
        if hit:
            resolved[name] = str(hit)
    out = root / ".work" / "skills.json"
    if fix:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(resolved, indent=2) + "\n")
    rep.ok(f"{len(resolved)} skills resolved by path into .work/skills.json"
           + ("" if fix else " (not written by a plain check)"))
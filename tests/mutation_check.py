"""Mutation check: do the tests catch broken rules?

Copies the master folder to a temp directory, makes one deliberate break at a
time in the copy, runs the full suite there, and reports every break the
suite failed to catch. Run: python3 tests/mutation_check.py [-j N] (exit 1 if any survive;
mutants run N at a time, default CPU count minus one).
Nothing in the real master copy is changed.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MASTER = Path(__file__).resolve().parents[1]
T = "template/tools/agents/ticket.py"
G = "template/tools/agents/guard/gh"
S = "template/tools/agents/setup.py"
P = "template/docs/agents/project.json"
H = "template/tools/agents/hooks/"
HK = "template/tools/agents/guard/claude_pretooluse.py"
TIMEOUT = 300   # seconds per mutant; the suite takes about 20

MUTATIONS = [
    ("lint-event always passes", T, "    return 1 if problems else 0\n\n\n# ----", "    return 0\n\n\n# ----"),
    ("state machine unchecked", T, "if src != dst and not allowed(src, dst, self.labels):", "if False:"),
    ("batch merge ignores Probes", T, "        if not done and not probes_green(pr[\"body\"]):", "        if False:"),
    ("stale ignores batch exemption", T, "        if active_batch(i[\"comments\"], ctx.orch):\n            continue\n        if not active_claim",
     "        if not active_claim"),
    ("closed tickets claimable", T, "    if issue[\"state\"] != \"OPEN\":\n        raise ContractError(f\"#{a.number} is closed\")", "    pass"),
    ("handoff not linted", T, "    problems = lint_handoff(text)", "    problems = []"),
    ("set without a reason", T, "    if not a.note:\n        raise ContractError(\"--note is required", "    if False:\n        raise ContractError(\"--note is required"),
    ("approval not tied to head", T, "    if pr.get(\"headRefOid\") not in approved_heads(last, pr.get(\"comments\")):", "    if False:"),
    ("approval ignores later changes", T, "    if changes and changes[-1][\"createdAt\"] > last[\"createdAt\"]:\n        return None", "    pass"),
    ("merge skips needs-review check", T, "        if ctx.status(issue) != \"needs-review\":", "        if False:"),
    ("merge into main without go-ahead", T, "        if not a.owner_go_ahead:", "        if False:"),
    ("anyone hands off", T, "    if identity_of(parse_signature(claim[\"body\"])) != ctx.identity():", "    if False:"),
    ("leave needs-info without owner", T, "    if src in (\"needs-info\", \"ready-for-human\") and not a.owner:", "    if False:"),
    ("reserved note keywords allowed", T, "    if a.keyword in RESERVED:", "    if False:"),
    ("no ladder ceiling", T, "        if used >= limit:", "        if False:"),
    ("audit misses raw label changes", T, "            if not any(0 <= (t - when).total_seconds()", "            if False and not any(0 <= (t - when).total_seconds()"),
    ("audit misses unapproved merges", T, "        if not good and not batch:", "        if False:"),
    ("decisions claimable", T, "UNCLAIMABLE = {\"spec\", \"decision\"}", "UNCLAIMABLE = {\"spec\"}"),
    ("blocked tickets claimable", T, "    if blockers:\n        raise", "    if False:\n        raise"),
    ("implementer may set anything", T, "    role = ctx.role()\n    if role == \"implementer\":", "    role = ctx.role()\n    if False:"),
    ("PR may close a spec", T, "        if \"spec\" in label_names(issue[\"labels\"]):\n            raise ContractError(f\"PR #",
     "        if False:\n            raise ContractError(f\"PR #"),
    ("handoff may leave needs-info", T, "    if current == \"needs-info\" and status != \"stuck\":", "    if False:"),
    ("decisions promoted to ready-for-agent", T, "    if ticket_type(issue[\"body\"]) == \"decision\":\n        # Agents never",
     "    if False:\n        # Agents never"),
    ("claim ignores the batch branch", T, "        if batch:\n            return batch", "        if False:\n            return batch"),
    ("guard reads header values as the path", G, "            elif a in API_VALUE_FLAGS:\n                skip = True",
     "            elif False:\n                skip = True"),
    ("guard allows GraphQL writes", G, "        if path == \"graphql\" and any(", "        if False and any("),
    ("done handoff without a PR", T, "        if not pr or pr[\"state\"] != \"OPEN\" or a.number not in closing_refs", "        if False and not pr"),
    ("merge ignores the PR's base", T, "        if not is_aggregate(head) and base != expected:", "        if False:"),
    ("merge ignores CI", T, "        if failing:\n            raise ContractError(f\"PR #{a.number} has checks", "        if False:\n            raise ContractError(f\"PR #{a.number} has checks"),
    ("merge without --match-head-commit", T, ", \"--match-head-commit\", pr[\"headRefOid\"]]", "]"),
    ("owner never notified", T, "        if src != dst and dst in OWNER_STATES:", "        if False:"),
    ("any --as accepted", T, "        if a.sig and env_sig and a.sig.strip() != env_sig.strip():", "        if False:"),
    ("batch start ignores shared Touches", T, "        if clashes:\n            a1, b1, shared", "        if False:\n            a1, b1, shared"),
    ("touch clash ignores blocking edges", T, "if touches[a] & touches[b] and not gated(a, b) and not gated(b, a)]", "if touches[a] & touches[b]]"),
    ("touch clash ignores indirect edges", T, "                if x not in seen:\n                    seen.add(x)\n                    todo.append(x)\n", "                pass\n"),
    ("next offers claimed tickets", T, "            if st(i) != \"ready-for-agent\" or is_wayfinder(i[\"labels\"])", "            if st(i) not in (\"ready-for-agent\", \"in-progress\") or is_wayfinder(i[\"labels\"])"),
    ("next offers blocked tickets", T, "            if not ctx.open_blockers(i):", "            if True:"),
    ("next misses the owner's reply", T, "        if st(i) in OWNER_STATES and owner_answered(i[\"comments\"]):", "        if False:"),
    ("integration PR merges without a Cleanup note", T, "        if not done and head.startswith(\"spec/\") and spec and not keyword_comments(",
     "        if False and head.startswith(\"spec/\") and spec and not keyword_comments("),
    ("anyone posts a Cleanup note", T, "KW_CLEANUP: \"orchestrator\", KW_SURVEY", "KW_CLEANUP: \"any\", KW_SURVEY"),
    ("guard allows keyword comments", G, "        if first in KEYWORDS:", "        if False:"),
    ("pre-push allows force-push", H + "pre-push", "        if git(\"merge-base\", \"--is-ancestor\", remote, local).returncode != 0:",
     "        if False:"),
    ("pre-push allows pushes to main", H + "pre-push", "    if remote_ref == f\"refs/heads/{main}\":", "    if False:"),
    ("guard allows --no-verify", G, "    if \"--no-verify\" in args or", "    if False or"),
    ("pre-commit scan disabled", H + "pre-commit", "                if re.search(pat, line):", "                if False:"),
    ("handoff commit not required on origin", T, "    if not ctx.on_branch(commit, branch):", "    if False:"),
    ("guard lets merges through", G, "    if group == \"pr\" and verb == \"merge\":", "    if False:"),
    ("guard ignores -R", G, "        if a in GLOBAL_WITH_VALUE:\n            skip = True\n            continue\n", ""),
    ("quick never promotes", T, "    ctx.transition(issue, \"ready-for-agent\", \"Ready\", \"Quick fix;", "    ctx.comment(\"issue\", num, \"Ready\", \"Quick fix;"),
    ("quick ignores small_fixes_spec", T, "if a.parent is not None else ctx.project.get(\"small_fixes_spec\")", "if a.parent is not None else None"),
    ("next --wait never waits", T, "        if deadline is None:\n", "        if True:\n"),
    ("handoff checks role, not instance", T, "    if identity_of(parse_signature(claim[\"body\"])) != ctx.identity():",
     "    if role_of(parse_signature(claim[\"body\"])) != ctx.role():"),
    ("needs-info checks role, not instance", T, "and identity_of(parse_signature(claim[\"body\"])) == ctx.identity()):",
     "and role_of(parse_signature(claim[\"body\"])) == ctx.role()):"),
    ("next resumes any implementer's claim", T, "if c and identity_of(parse_signature(c[\"body\"])) == me:",
     "if c and role_of(parse_signature(c[\"body\"])) == role_of(me):"),
    ("next ignores the instance tag", T, "        me = ctx.identity() if role_of(ctx.sig) == \"implementer\" and IDENTITY.match(identity_of(ctx.sig)) else \"implementer\"\n",
     "        me = \"implementer\"\n"),
    ("a tag makes a different role", T, "    return ident.split(\"#\", 1)[0] if ident else None", "    return ident"),
    ("handoff template drops Concerns", T, "HANDOFF_FIELDS = [\"Status\", \"Effect\", \"Did\", \"State\", \"Proof\", \"Decisions\",\n                  \"Left\", \"Next\", \"Questions\"]",
     "HANDOFF_FIELDS = [\"Status\", \"Effect\", \"Did\", \"State\", \"Proof\", \"Decisions\",\n                  \"Left\", \"Next\", \"Questions\", \"Concerns\"]"),
    ("survey ignores the last Survey note", T, "p.get(\"mergedAt\", \"\") > last and", "True and"),
    ("survey due without reaching the count", T, "    if len(merged) >= every:", "    if len(merged) >= 0:"),
    ("survey zero doesn't turn it off", T, "    if every < 1:\n        return None\n", "    if False:\n        return None\n"),
    ("any role signs a survey", T, "KW_SURVEY: \"orchestrator\"}", "KW_SURVEY: \"any\"}"),
    ("any text accepted as a tag", T, "(#[A-Za-z0-9_-]+)?$", "(#.*)?$"),
    ("merge deletes local branches too", T, '"--body", probes, "--match-head-commit", pr["headRefOid"]], write=True)',
     '"--body", probes, "--delete-branch", "--match-head-commit", pr["headRefOid"]], write=True)'),
    ("remote head delete failure raises", T, "    except (ContractError, OSError) as e:\n        print(f\"note: couldn't delete", "    except OSError as e:\n        print(f\"note: couldn't delete"),
    ("merged PR can't finish its bookkeeping", T, '    done = pr["state"] == "MERGED"', "    done = False"),
    ("bookkeeping re-run not refused", T, "        if not issues and base != ctx.main:", "        if False:"),
    ("merge accepts a PR closed without merging", T, '    if pr["state"] not in ("OPEN", "MERGED"):', "    if False:"),
    ("bookkeeping recovery skips the role check", T, '        ctx.need_role("orchestrator", "merge outside a batch run")',
     '        if not done:\n            ctx.need_role("orchestrator", "merge outside a batch run")'),
    ("bookkeeping ignores the real merge commit", T, "    else:\n        merged = pr\n", "    else:\n        merged = {}\n"),
    ("head-modified refusal not explained", T, 'if "head branch was modified" in str(e).lower():', "if False:"),
    ("claim race not detected", T, "    if lost:\n        mine, first = lost", "    if False:\n        mine, first = lost"),
    ("claim race loser is whoever came second", T, "    for c in window[:window.index(mine[-1])]:", "    for c in window:"),
    ("retracted claims still count", T, '            if (identity_of(parse_signature(c["body"])), c["createdAt"]) not in gone]', "            if True]"),
    ("block leaves the body's Blocked by line", T, "    if new != body:\n", "    if False and new != body:\n"),
    ("block drops existing blockers", T, 'f"{m.group(2)}, #{by}"', 'f"#{by}"'),
    ("check ignores an edge the body lacks", T, "    if edges - body:", "    if False:"),
    ("check ignores a body blocker with no edge", T, "    if stale:\n", "    if False:\n"),
    ("check flags landed blockers", T, '        if other["state"] == "OPEN" and "landed-on-integration" not in label_names(other["labels"]):', '        if other["state"] == "OPEN":'),
    ("next offers another implementer's batch merge", T, "ready_for_review(p) and mine(p) \\\n", "ready_for_review(p) and True \\\n"),
    ("audit flags the setup PR", T, '    if (head or "").startswith(SETUP_PREFIX):       # the owner merges', "    if False:       # the owner merges"),
    ("status hides what blocks a ticket", T, "            if waiting:\n", "            if False:\n"),
    ("status counts landed blockers", T, 'holding = {i["number"] for i in issues if "landed-on-integration" not in label_names(i["labels"])}', 'holding = {i["number"] for i in issues}'),
    ("new doesn't say how to make a ticket ready", T, 'if url and not a.label and ticket_type(body) != "spec":', "if False:"),
    ("new tells wayfinder maps to promote", T, "if url and not a.label and ticket_type", "if url and ticket_type"),
    ("new tells specs to promote", T, 'ticket_type(body) != "spec":\n        print(f"Next:', 'True:\n        print(f"Next:'),
    ("quick drops --acceptance", T, 'criteria = "".join(f"- [ ] {x.strip()}\\n" for x in a.acceptance or [])', 'criteria = ""'),
    ("quick drops --out-of-scope", T, 'scope = "".join(f"- {x.strip()}\\n" for x in a.out_of_scope or []) or \\', 'scope = "" or \\'),
    ("quick drops --touches", T, 'if a.touches else ""', 'if False else ""'),
    ("set is silent", T, '    print(f"#{a.number} → {dst}")\n', "    pass\n"),
    ("note is silent", T, '    print(f"Posted {a.keyword} note on #{a.number}")\n', "    pass\n"),
    ("review start is silent", T, '        print(f"Started review of PR #{a.number}', '        pass  # f"Started review of PR #{a.number}'),
    ("review approved is silent", T, '        print(f"Approved PR #{a.number} at', '        pass  # f"Approved PR #{a.number} at'),
    ("review changes is silent", T, '    print(f"Requested changes on PR #{a.number}', '    pass  # f"Requested changes on PR #{a.number}'),
    ("merge note drops the Probes label", T, 'probes_note = re.sub(r"^Probes:", "Probes (from PR body):", probes, flags=re.I)', "probes_note = probes"),
    ("lint pr checks setup PRs", T, 'if (head or "").startswith(SETUP_PREFIX):       # setup and sync PRs carry no ticket', "if False:"),
    ("OpenCode warnings never clear", S, "    recorded = opencode_recorded(root)", "    recorded = False"),
    ("OpenCode entry counts anywhere in project.md", S, 'm = re.search(r"^##\\s+Harness locations\\s*$(.*?)(?=^##\\s|\\Z)", text, re.M | re.S)', 'm = re.search(r"(?s)(.*)", text)'),
    ("master repo not recorded", S, '        "master_repo": master_repo(master),\n        "installed"', '        "installed"'),
    ("sync drops the master repo", S, "master_commit=master_commit(master), master_repo=master_repo(master),", "master_commit=master_commit(master),"),
    ("master_commit ignores the template path", S, '"--untracked-files=all", "--", "template"]', '"--untracked-files=all"]'),
    ("master_commit ignores untracked template files", S, '"--untracked-files=all", "--", "template"]', '"--untracked-files=no", "--", "template"]'),
    ("install skips the standards prompt", S, 'if not standards_rules(proj / "CODING_STANDARDS.md"):', "if False:"),
    ("approval ignores Base merged notes", T, 'if pr.get("headRefOid") not in approved_heads(last, pr.get("comments")):', 'if field(last["body"], "Head") != pr.get("headRefOid"):'),
    ("Base merged chain ignores its From", T, 'and field(c["body"], "From") in heads:', "and True:"),
    ("merge skips the base merge when behind", T, '            if ctx.r.dry_run:\n                print(f"DRY-RUN: would merge', '            if True:\n                print(f"DRY-RUN: would merge'),
    ("base merge ignores conflicts", T, 'if not r.ok(["git", "-C", str(wt), "merge", "--no-edit", f"origin/{base}"]):', "if False:"),
    ("base merge ignores a changed diff", T, '        before, after = own_change_ids(r, wt, old, new, f"origin/{base}")\n        if before != after:',
     '        before, after = own_change_ids(r, wt, old, new, f"origin/{base}")\n        if False:'),
    ("audit ignores unsigned Base merged notes", T, 'if not parse_signature(body):\n            bad("is not signed")', 'if False:\n            bad("is not signed")'),
    ("audit ignores a missing From, Head or Base", T, "        if not (frm and head and base):", "        if False:"),
    ("audit ignores Head not merging From", T, "            if len(parents) != 2 or parents[0] != frm:", "            if False:"),
    ("audit ignores a changed own diff", T, '        if before != after:\n            bad(f"changes', '        if False:\n            bad(f"changes'),
    ("audit ignores a wrong recorded patch-id", T, "        elif recorded != after:", "        elif False:"),
    ("audit crashes on unfetchable commits", T, "        except (ContractError, OSError) as e:\n            bad(str(e)[:200], unverifiable=True)", "        except OSError as e:\n            bad(str(e)[:200], unverifiable=True)"),
    ("audit never fetches the commits", T, '                    r.ok(["git", "fetch", "--quiet", "origin", sha])\n', "                    pass\n"),
    ("audit skips Base merged notes", T, "    return out + audit_base_merged(pr, runner)", "    return out"),
    ("audit command gives no git runner", T, "found += audit_pr(p, by_number, ctx.main, ctx.orch, ctx.r)", "found += audit_pr(p, by_number, ctx.main, ctx.orch)"),
    ("audit merge-base differs from the merge's", T, "    return patch_id(r, wt, old_base, old), patch_id(r, wt, base_tip, new)", "    return patch_id(r, wt, old_base, old), patch_id(r, wt, old_base, new)"),
    ("base merge skips verify", T, 'r.run(["sh", "-c", f"cd {shlex.quote(str(wt))} && {verify}"])', "pass"),
    ("base merge pushes nothing", T, 'r.run(["git", "-C", str(wt), "push", "origin", f"HEAD:refs/heads/{head}"], write=True)', "pass"),
    ("base merge needs no verify command", T, "    if not verify:\n        raise ContractError(f\"PR #{n} is behind", "    if False:\n        raise ContractError(f\"PR #{n} is behind"),
    ("merge note omits the base merge", T, "{probes_note}{base_merged}", "{probes_note}"),
    ("base merge isn't recorded for the approval", T, 'ctx.comment("pr", a.number, KW_BASE_MERGED,', 'ctx.comment("pr", a.number, "Note",'),
    ("guard allows Base merged comments", G, '"Integration", "Base merged", "Completed"', '"Integration", "Completed"'),
    ("small-fixes open to anyone", T, 'ctx.need_role("orchestrator", "set up the Small fixes spec")', "pass"),
    ("small-fixes records nothing", T, 'cfg["small_fixes_spec"] = n', 'cfg["small_fixes_spec"] = None'),
    ("small-fixes makes no branch", T, "    cmd_integration(ctx, argparse.Namespace(spec=n))\n    pj =", "    pj ="),
    ("ship deletes the standing branch", T, "        if head != standing_branch(ctx):", "        if True:"),
    ("setup doesn't ask for the Small fixes spec", S, 'rep.warn("small_fixes_spec not set', 'rep.ok("small_fixes_spec not set'),
    ("evidence committed by default", P, '"evidence_dir": null', '"evidence_dir": "evidence"'),
    ("small fixes spec preset", P, '"small_fixes_spec": null', '"small_fixes_spec": 1'),
    ("shim never records the PATH route", G, '    record_seen("path")\n', ""),
    ("hook never records the hook route", HK, '    guard.record_seen("hook", call.get("cwd") or None)', "    pass"),
    ("hook records the wrong route", HK, 'guard.record_seen("hook", call.get("cwd") or None)', 'guard.record_seen("path", call.get("cwd") or None)'),
    ("a failed marker write breaks the command", G, "    except Exception:\n        pass\n\n\ndef real_gh", "    except ZeroDivisionError:\n        pass\n\n\ndef real_gh"),
    ("marker lands in the worktree's own git dir", G, "return (own / cd.read_text().strip()).resolve() if cd.is_file() else own.resolve()", "return own.resolve()"),
    ("check misses the shim on PATH", S, '    if is_guard_shim(which):\n        rep.ok(f"gh guard is first', '    if False:\n        rep.ok(f"gh guard is first'),
    ("any gh counts as the shim", S, 'return bool(path) and Path(path).resolve().parts[-4:] == tuple(GUARD_DIR.split("/")) + ("gh",)', "return bool(path)"),
    ("check ignores the hook marker", S, '    elif guard_seen(root, "hook"):', "    elif False:"),
    ("check takes the PATH marker for the hook", S, '    elif guard_seen(root, "hook"):', '    elif guard_seen(root, "path"):'),
    ("unseen guard is only OK", S, '        rep.warn(f"gh guard not seen', '        rep.ok(f"gh guard not seen'),
    ("other harnesses accept the hook marker", S, '    elif harness and harness != "Claude Code":', "    elif False:"),
    ("warning omits the check --fix route", S, "extension) run `python3 tools/agents/setup.py check --fix`", "extension) run `python3 tools/agents/setup.py check`"),
    ("written-but-unloaded PATH setting not noticed", S, "    elif local_path_set(root):\n        rep.warn(f\"gh guard not active", "    elif False:\n        rep.warn(f\"gh guard not active"),
    ("fix puts the guard last on PATH", S, 'env["PATH"] = os.pathsep.join([guard_dir] + rest)', 'env["PATH"] = os.pathsep.join(rest + [guard_dir])'),
    ("fix discards the other local settings", S, "cfg = json.loads(f.read_text()) if f.exists() else {}", "cfg = {}"),
    ("fix doesn't gitignore the local settings", S, "        if LOCAL_SETTINGS not in lines:", "        if False:"),
    ("install doesn't set the Claude PATH", S, "    ensure_claude_path(proj, rep, True)\n", "    pass\n"),
    ("check writes settings without --fix", S, "    if fix:\n        ensure_claude_path(root, rep, fix=True)", "    if True:\n        ensure_claude_path(root, rep, fix=True)"),
    ("AGENTS.md drops the session-start check", "template/AGENTS.md", "- **All work** starts with `python3 tools/agents/setup.py check --quick`\n  (hooks may not run it), then the `bt-work`", "- **All work** starts with the `bt-work`"),
    ("bt-work drops the session-start row", "template/skills/bt-work/SKILL.md", "| Run `python3 tools/agents/setup.py check --quick` and act on every", "| Run `python3 tools/agents/ticket.py status` and act on every"),
    ("orchestrator relies on the hook alone", "template/docs/agents/orchestrator.md", "1. Run `python3 tools/agents/setup.py check --quick` (a Claude Code hook may", "1. Run `setup.py check` (a Claude Code hook may"),
    ("README claims the hook alone guards Claude Code", "README.md", "- **The guard works through PATH, in any harness, with no hooks.**", "- **The guard is active in Claude Code** through a PreToolUse hook."),
    ("project.md omits the Claude PATH route", "template/docs/agents/project.md", "in `.claude/settings.local.json` (machine-local", "in `.claude/settings.json` (machine-local"),
    ("next never prompts batch end", T, "    if job:                                             # ends the batch", "    if False:                                           # ends the batch"),
    ("batch end prompted by an older report", T, 'if spec is None or not any(c["createdAt"] > started for c in reports):', "if spec is None or not reports:"),
    ("batch end prompted without a Batch report", T, 'if spec is None or not any(c["createdAt"] > started for c in reports):', "if spec is None:"),
    ("batch end ignores the start note's ticket list", T, 'if m else ",".join(str(i["number"]) for i in members)', 'if False else ",".join(str(i["number"]) for i in members)'),
    ("batch end offered to implementers", T, "                return f\"Build #{i['number']} ({i['title']}): `ticket.py claim {i['number']}`, then steps/build.md.\"\n        return None\n", "                return f\"Build #{i['number']} ({i['title']}): `ticket.py claim {i['number']}`, then steps/build.md.\"\n        return batch_end_job(ctx, issues, by_n)\n"),
    ("pr list without --limit", T, '"gh", "pr", "list", "--state", "open", "--limit", "300", "--json",', '"gh", "pr", "list", "--state", "open", "--json",'),
    ("idle checks always run the full check", T, '        if not checked or stamp is None or stamp != seen:', "        if True:"),
    ("idle checks never re-check after a change", T, '        if not checked or stamp is None or stamp != seen:', "        if not checked or stamp is None:"),
    ("idle checks skip the full check when the probe fails", T, '        if not checked or stamp is None or stamp != seen:', "        if not checked or stamp != seen:"),
    ("orchestrator ends its turn with work in flight", T, '    if info["flight"]:\n        return (f" Work is still', '    if False:\n        return (f" Work is still'),
    ("orchestrator wait outlasts the work in flight", T, '        if a.role == "orchestrator" and not info["flight"]:', "        if False:"),
    ("PRs into main count as in flight", T, "    owner += [f\"PR #{p['number']} (into {ctx.main})\" for p in prs if p[\"baseRefName\"] == ctx.main]\n", "    pass\n"),
    ("in-flight ignores needs-review", T, 'elif s in ("in-progress", "needs-review") or active_batch', 'elif s in ("in-progress",) or active_batch'),
]


def run_mutant(mutation) -> tuple[str, bool]:
    """Apply one break in its own temp copy and run the suite there; returns (line to print, caught).
    Every mutant has its own copy and the tests use their own temp dirs, so these can run concurrently."""
    name, rel, old, new = mutation
    work = Path(tempfile.mkdtemp())
    try:
        copy = work / "baton"
        shutil.copytree(MASTER, copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        f = copy / rel
        text = f.read_text()
        if text.count(old) != 1:
            return f"SETUP  {name}: target text found {text.count(old)} times; fix the mutation", False
        f.write_text(text.replace(old, new))
        try:
            r = subprocess.run([sys.executable, "-I", "-B", "-m", "unittest", "discover", "-s", "tests"],
                               cwd=copy, capture_output=True, text=True, timeout=TIMEOUT)
            caught, how = r.returncode != 0, ""
        except subprocess.TimeoutExpired:           # a mutant that makes the suite spin is caught too
            caught, how = True, " (timeout)"
        return f"{'caught' + how if caught else 'MISSED'} {name}", caught
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-j", "--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1),
                    help="mutants to run at once (default: CPU count minus one)")
    jobs = max(1, ap.parse_args(argv).jobs)
    survivors = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        # map yields in MUTATIONS order, so output and the summary are deterministic whatever finishes first
        for (line, caught), m in zip(pool.map(run_mutant, MUTATIONS), MUTATIONS):
            print(line, flush=True)
            if not caught:
                survivors.append(m[0])
    print(f"\n{len(MUTATIONS) - len(survivors)} of {len(MUTATIONS)} breaks caught")
    for name in survivors:
        print(f"MISSED: {name}")
    return 1 if survivors else 0


if __name__ == "__main__":
    sys.exit(main())

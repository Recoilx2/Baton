"""Mutation check: do the tests catch broken rules?

Copies the master folder to a temp directory, makes one deliberate break at a
time in the copy, runs the full suite there, and reports every break the
suite failed to catch. Run: python3 tests/mutation_check.py [-j N] [--only TEXT] (exit 1 if any survive;
mutants run N at a time, default CPU count minus one).
Nothing in the real master copy is changed.
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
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
TL = "template/tools/agents/ticketlib/"   # the code lives here; ticket.py is a thin entry
G = "template/tools/agents/guard/gh"
S = "template/tools/agents/setup.py"
P = "template/docs/agents/project.json"
H = "template/tools/agents/hooks/"
HK = "template/tools/agents/guard/claude_pretooluse.py"
R = "template/tools/agents/relay.py"
J = "template/tools/agents/job.py"
L = "loops.json"
FK = "tests/fake_github.py"
TIMEOUT = 300   # seconds per mutant; the suite takes about 20

MUTATIONS = [
    ("lint-event always passes", TL + "tickets.py", "input=text)\n    return 1 if problems else 0\n", "input=text)\n    return 0\n"),
    ("state machine unchecked", TL + "github.py", "if src != dst and not allowed(src, dst, self.labels):", "if False:"),
    ("merge skips the receipt gate", TL + "merge.py",
     "        last_line = verify_for_merge(ctx, pr[\"headRefOid\"])",
     "        last_line = \"\""),
    ("done handoff skips the receipt gate", TL + "claims.py",
     "        if not passing_receipt(ctx.root, pr[\"headRefOid\"]):", "        if False:"),
    ("tried counts every attempt, not since the claim or last ladder", TL + "claims.py",
     "if c[\"createdAt\"] > since and identity_of(parse_signature(c[\"body\"])) == me]",
     "if True]"),
    ("claim ignores the parallel cap", TL + "claims.py", "        if active >= cap:", "        if False:"),
    ("stale ignores batch exemption", TL + "reports.py", "    if batch_active:\n        return None\n    moved = []", "    moved = []"),
    ("closed tickets claimable", TL + "claims.py", "    if issue[\"state\"] != \"OPEN\":\n        raise ContractError(f\"#{a.number} is closed\")", "    pass"),
    ("handoff not linted", TL + "claims.py",
     "def cmd_handoff(ctx, a):\n    text = read_file(a.file)\n    problems = lint_handoff(text)",
     "def cmd_handoff(ctx, a):\n    text = read_file(a.file)\n    problems = []"),
    ("set without a reason", TL + "decisions.py", "    if not a.note:\n        raise ContractError(\"--note is required", "    if False:\n        raise ContractError(\"--note is required"),
    ("approval not tied to head", TL + "approval.py", "    if pr.get(\"headRefOid\") not in approved_heads(last, pr.get(\"comments\")):", "    if False:"),
    ("approval ignores later changes", TL + "approval.py", "    if changes and changes[-1][\"createdAt\"] > last[\"createdAt\"]:\n        return None", "    pass"),
    ("merge skips needs-review check", TL + "merge.py", "        if ctx.status(issue) != \"needs-review\":", "        if False:"),
    ("merge into main without go-ahead", TL + "merge.py", "        if not a.owner_go_ahead and not sync:", "        if False:"),
    ("anyone hands off", TL + "claims.py",
     "    if identity_of(parse_signature(claim[\"body\"])) != ctx.identity():\n"
     "        raise ContractError(f\"#{a.number} is claimed by {parse_signature(claim['body'])}; only the claimant hands off\")",
     "    if False:\n"
     "        raise ContractError(f\"#{a.number} is claimed by {parse_signature(claim['body'])}; only the claimant hands off\")"),
    ("leave needs-info without owner", TL + "decisions.py", "    if src in (\"needs-info\", \"ready-for-human\") and not a.owner:", "    if False:"),
    ("reserved note keywords allowed", TL + "tickets.py", "    if a.keyword in RESERVED:", "    if False:"),
    ("no ladder ceiling", TL + "tickets.py", "        if used >= limit:", "        if False:"),
    ("audit misses raw label changes", TL + "audit.py", "            if not any(0 <= (t - when).total_seconds()", "            if False and not any(0 <= (t - when).total_seconds()"),
    ("audit misses unapproved merges", TL + "audit.py", "        if not good and not batch:", "        if False:"),
    ("decisions claimable", TL + "model.py", "UNCLAIMABLE = {\"spec\", \"decision\"}", "UNCLAIMABLE = {\"spec\"}"),
    ("blocked tickets claimable", TL + "claims.py", "    if blockers:\n        raise", "    if False:\n        raise"),
    ("implementer may set anything", TL + "decisions.py", "    role = ctx.role()\n    if role == \"implementer\":", "    role = ctx.role()\n    if False:"),
    ("PR may close a spec", TL + "merge.py", "        if \"spec\" in label_names(issue[\"labels\"]):\n            raise ContractError(f\"PR #",
     "        if False:\n            raise ContractError(f\"PR #"),
    ("handoff may leave needs-info", TL + "claims.py", "    if current == \"needs-info\" and status != \"stuck\":", "    if False:"),
    ("decisions promoted to ready-for-agent", TL + "tickets.py", "    if ticket_type(issue[\"body\"]) == \"decision\":\n        # Agents never",
     "    if False:\n        # Agents never"),
    ("claim ignores the batch branch", TL + "github.py", "        if batch:\n            return batch", "        if False:\n            return batch"),
    ("done handoff without a PR", TL + "claims.py", "        if not pr or pr[\"state\"] != \"OPEN\" or a.number not in closing_refs", "        if False and not pr"),
    ("merge ignores the PR's base", TL + "merge.py", "        if not is_aggregate(head) and base != expected:", "        if False:"),
    ("merge ignores CI", TL + "merge.py", "        if failing:\n            raise ContractError(f\"PR #{a.number} has checks", "        if False:\n            raise ContractError(f\"PR #{a.number} has checks"),
    ("merge without --match-head-commit", TL + "merge.py", ", \"--match-head-commit\", pr[\"headRefOid\"]]", "]"),
    ("owner never notified", TL + "github.py", "        if src != dst and dst in OWNER_STATES:", "        if False:"),
    ("any --as accepted", TL + "cli.py", "        if a.sig and env_sig and identity_of(a.sig) != identity_of(env_sig):", "        if False:"),
    ("batch start ignores shared Touches", TL + "batch.py", "        if clashes:\n            a1, b1, shared", "        if False:\n            a1, b1, shared"),
    ("touch clash ignores blocking edges", TL + "model.py", "if touches[a] & touches[b] and not gated(a, b) and not gated(b, a)]", "if touches[a] & touches[b]]"),
    ("touch clash ignores indirect edges", TL + "model.py", "                if x not in seen:\n                    seen.add(x)\n                    todo.append(x)\n", "                pass\n"),
    ("next offers claimed tickets", TL + "nextjob.py", "            if st(i) != \"ready-for-agent\" or is_wayfinder(i[\"labels\"])", "            if st(i) not in (\"ready-for-agent\", \"in-progress\") or is_wayfinder(i[\"labels\"])"),
    ("next offers blocked tickets", TL + "nextjob.py", "            if not ctx.open_blockers(i):", "            if True:"),
    ("next misses the owner's reply", TL + "nextjob.py", "        if st(i) in OWNER_STATES and owner_answered(i[\"comments\"]):", "        if False:"),
    ("integration PR merges without a Cleanup note", TL + "merge.py", "        if head.startswith(\"spec/\") and spec and not keyword_comments(",
     "        if False and head.startswith(\"spec/\") and spec and not keyword_comments("),
    ("anyone posts a Cleanup note", TL + "model.py", "KW_CLEANUP: \"orchestrator\", KW_SURVEY", "KW_CLEANUP: \"any\", KW_SURVEY"),
    ("pre-push allows force-push", H + "pre-push", "        if git(\"merge-base\", \"--is-ancestor\", remote, local).returncode != 0:",
     "        if False:"),
    ("pre-push allows pushes to main", H + "pre-push", "    if remote_ref == f\"refs/heads/{main}\":", "    if False:"),
    ("guard allows --no-verify", G, "    if _no_verify_long(args) or", "    if False or"),
    ("pre-commit scan disabled", H + "pre-commit", "                if re.search(pat, line):", "                if False:"),
    ("handoff commit not required on origin", TL + "claims.py", "    if not ctx.on_branch(commit, branch):", "    if False:"),
    ("quick never promotes", TL + "tickets.py", "    ctx.transition(issue, \"ready-for-agent\", \"Ready\", \"Quick fix;", "    ctx.comment(\"issue\", num, \"Ready\", \"Quick fix;"),
    ("quick ignores small_fixes_spec", TL + "tickets.py", "if a.parent is not None else ctx.project.get(\"small_fixes_spec\")", "if a.parent is not None else None"),
    ("next --wait never waits", TL + "reports.py", "        if deadline is None:\n", "        if True:\n"),
    ("handoff checks role, not instance", TL + "claims.py",
     "    if identity_of(parse_signature(claim[\"body\"])) != ctx.identity():\n"
     "        raise ContractError(f\"#{a.number} is claimed by {parse_signature(claim['body'])}; only the claimant hands off\")",
     "    if role_of(parse_signature(claim[\"body\"])) != ctx.role():\n"
     "        raise ContractError(f\"#{a.number} is claimed by {parse_signature(claim['body'])}; only the claimant hands off\")"),
    ("needs-info checks role, not instance", TL + "decisions.py", "and identity_of(parse_signature(claim[\"body\"])) == ctx.identity()):",
     "and role_of(parse_signature(claim[\"body\"])) == ctx.role()):"),
    ("next resumes any implementer's claim", TL + "nextjob.py", "if c and identity_of(parse_signature(c[\"body\"])) == me:",
     "if c and role_of(parse_signature(c[\"body\"])) == role_of(me):"),
    ("next ignores the instance tag", TL + "nextjob.py", "        me = ctx.identity() if role_of(ctx.sig) == \"implementer\" and IDENTITY.match(identity_of(ctx.sig)) else \"implementer\"\n",
     "        me = \"implementer\"\n"),
    ("a tag makes a different role", TL + "model.py", "    return ident.split(\"#\", 1)[0] if ident else None", "    return ident"),
    ("handoff template drops Concerns", TL + "model.py", "HANDOFF_FIELDS = [\"Status\", \"Effect\", \"Did\", \"State\", \"Proof\", \"Decisions\",\n                  \"Left\", \"Next\", \"Questions\"]",
     "HANDOFF_FIELDS = [\"Status\", \"Effect\", \"Did\", \"State\", \"Proof\", \"Decisions\",\n                  \"Left\", \"Next\", \"Questions\", \"Concerns\"]"),
    ("survey ignores the last Survey note", TL + "nextjob.py", "p.get(\"mergedAt\", \"\") > last and", "True and"),
    ("survey due without reaching the count", TL + "nextjob.py", "    if len(merged) >= every:", "    if len(merged) >= 0:"),
    ("survey zero doesn't turn it off", TL + "nextjob.py",
     '    every = int(ctx.project.get("survey_every_merged_tickets", 10))\n    if every < 1:\n        return None\n',
     '    every = int(ctx.project.get("survey_every_merged_tickets", 10))\n    if False:\n        return None\n'),
    ("any role signs a survey", TL + "model.py", "KW_SURVEY: \"orchestrator\"}", "KW_SURVEY: \"any\"}"),
    ("any text accepted as a tag", TL + "model.py", "(#[A-Za-z0-9_-]+)?$", "(#.*)?$"),
    ("merge deletes local branches too", TL + "merge.py", '"--body", probes, "--match-head-commit", pr["headRefOid"]], write=True)',
     '"--body", probes, "--delete-branch", "--match-head-commit", pr["headRefOid"]], write=True)'),
    ("remote head delete failure raises", TL + "merge.py", "    except (ContractError, OSError) as e:\n        print(f\"note: couldn't delete", "    except OSError as e:\n        print(f\"note: couldn't delete"),
    ("merged PR can't finish its bookkeeping", TL + "merge.py", '    done = pr["state"] == "MERGED"', "    done = False"),
    ("bookkeeping re-run not refused", TL + "merge.py", "        if not issues and base != ctx.main:", "        if False:"),
    ("merge accepts a PR closed without merging", TL + "merge.py", '    if pr["state"] not in ("OPEN", "MERGED"):', "    if False:"),
    ("bookkeeping recovery skips the role check", TL + "merge.py", '        ctx.need_role("orchestrator", "merge outside a batch run")',
     '        if not done:\n            ctx.need_role("orchestrator", "merge outside a batch run")'),
    ("bookkeeping ignores the real merge commit", TL + "merge.py", "    else:\n        merged = pr\n", "    else:\n        merged = {}\n"),
    ("head-modified refusal not explained", TL + "merge.py", 'if "head branch was modified" in str(e).lower():', "if False:"),
    ("claim race not detected", TL + "claims.py", "    if lost:\n        mine, first = lost", "    if False:\n        mine, first = lost"),
    ("claim race loser is whoever came second", TL + "model.py", "    for c in window[:window.index(mine[-1])]:", "    for c in window:"),
    ("retracted claims still count", TL + "model.py", '            if (identity_of(parse_signature(c["body"])), c["createdAt"]) not in gone]', "            if True]"),
    ("block leaves the body's Blocked by line", TL + "tickets.py", "    if new != body:\n", "    if False and new != body:\n"),
    ("block drops existing blockers", TL + "model.py", 'f"{m.group(2)}, #{by}"', 'f"#{by}"'),
    ("check ignores an edge the body lacks", TL + "tickets.py", "    if edges - body:", "    if False:"),
    ("check ignores a body blocker with no edge", TL + "tickets.py", "    if stale:\n", "    if False:\n"),
    ("check flags landed blockers", TL + "tickets.py", '        if other["state"] == "OPEN" and "landed-on-integration" not in label_names(other["labels"]):', '        if other["state"] == "OPEN":'),
    ("next offers another implementer's batch merge", TL + "nextjob.py", "ready_for_review(p) and mine(p) \\\n", "ready_for_review(p) and True \\\n"),
    ("audit flags the setup PR", TL + "audit.py", '    if (head or "").startswith(SETUP_PREFIX):       # no ticket; merge gates', "    if False:       # no ticket; merge gates"),
    ("status hides what blocks a ticket", TL + "reports.py", "            if waiting:\n", "            if False:\n"),
    ("status counts landed blockers", TL + "reports.py", 'holding = {i["number"] for i in issues if "landed-on-integration" not in label_names(i["labels"])}', 'holding = {i["number"] for i in issues}'),
    ("new doesn't say how to make a ticket ready", TL + "tickets.py", 'if url and not a.label and ticket_type(body) != "spec":', "if False:"),
    ("new tells wayfinder maps to promote", TL + "tickets.py", "if url and not a.label and ticket_type", "if url and ticket_type"),
    ("new tells specs to promote", TL + "tickets.py", 'ticket_type(body) != "spec":\n        print(f"Next:', 'True:\n        print(f"Next:'),
    ("quick drops --acceptance", TL + "tickets.py", 'criteria = "".join(f"- [ ] {x.strip()}\\n" for x in a.acceptance or [])', 'criteria = ""'),
    ("quick drops --out-of-scope", TL + "tickets.py", 'scope = "".join(f"- {x.strip()}\\n" for x in a.out_of_scope or []) or \\', 'scope = "" or \\'),
    ("quick drops --touches", TL + "tickets.py", 'if a.touches else ""', 'if False else ""'),
    ("set is silent", TL + "decisions.py", '    print(f"#{a.number} → {dst}")\n', "    pass\n"),
    ("note is silent", TL + "tickets.py", '    print(f"Posted {a.keyword} note on #{a.number}" + (f": {url}" if url else ""))\n', "    pass\n"),
    ("review start is silent", TL + "review.py", '        print(f"Started review of PR #{a.number}', '        pass  # f"Started review of PR #{a.number}'),
    ("review approved is silent", TL + "review.py", '        print(f"Approved PR #{a.number} at', '        pass  # f"Approved PR #{a.number} at'),
    ("review changes is silent", TL + "review.py", '    print(f"Requested changes on PR #{a.number}', '    pass  # f"Requested changes on PR #{a.number}'),
    ("merge note drops the Probes label", TL + "merge.py", 'probes_note = re.sub(r"^Probes:", "Probes (from PR body):", probes, flags=re.I)', "probes_note = probes"),
    ("lint pr checks setup PRs", TL + "model.py", 'if (head or "").startswith(SETUP_PREFIX):       # setup and sync PRs carry no ticket', "if False:"),
    ("OpenCode warnings never clear", S, "    recorded = opencode_recorded(root)", "    recorded = False"),
    ("OpenCode entry counts anywhere in project.md", S, 'm = re.search(r"^##\\s+Harness locations\\s*$(.*?)(?=^##\\s|\\Z)", text, re.M | re.S)', 'm = re.search(r"(?s)(.*)", text)'),
    ("master repo not recorded", S, '        "master_repo": master_repo(master),\n        "installed"', '        "installed"'),
    ("sync drops the master repo", S, "master_commit=master_commit(master), master_repo=master_repo(master),", "master_commit=master_commit(master),"),
    ("master_commit ignores the template path", S, '"--untracked-files=all", "--", "template"]', '"--untracked-files=all"]'),
    ("master_commit ignores untracked template files", S, '"--untracked-files=all", "--", "template"]', '"--untracked-files=no", "--", "template"]'),
    ("install skips the standards prompt", S, 'if not standards_rules(proj / "CODING_STANDARDS.md"):', "if False:"),
    ("approval ignores Base merged notes", TL + "approval.py", 'if pr.get("headRefOid") not in approved_heads(last, pr.get("comments")):', 'if field(last["body"], "Head") != pr.get("headRefOid"):'),
    ("Base merged chain ignores its From", TL + "approval.py", 'and field(c["body"], "From") in heads:', "and True:"),
    ("merge skips the base merge when behind", TL + "merge.py", '            if ctx.r.dry_run:\n                print(f"DRY-RUN: would merge', '            if True:\n                print(f"DRY-RUN: would merge'),
    ("base merge ignores conflicts", TL + "merge.py", 'if not r.ok(["git", "-C", str(wt), "merge", "--no-edit", f"origin/{base}"]):', "if False:"),
    ("base merge ignores a changed diff", TL + "merge.py", '        before, after = own_change_ids(r, wt, old, new, f"origin/{base}")\n        if before != after:',
     '        before, after = own_change_ids(r, wt, old, new, f"origin/{base}")\n        if False:'),
    ("audit ignores unsigned Base merged notes", TL + "audit.py", 'if not parse_signature(body):\n            bad("is not signed")', 'if False:\n            bad("is not signed")'),
    ("audit ignores a missing From, Head or Base", TL + "audit.py", "        if not (frm and head and base):", "        if False:"),
    ("audit ignores Head not merging From", TL + "audit.py", "            if len(parents) != 2 or parents[0] != frm:", "            if False:"),
    ("audit ignores a changed own diff", TL + "audit.py", '        if before != after:\n            bad(f"changes', '        if False:\n            bad(f"changes'),
    ("audit ignores a wrong recorded patch-id", TL + "audit.py", "        elif recorded != after:", "        elif False:"),
    ("audit crashes on unfetchable commits", TL + "audit.py", "        except (ContractError, OSError) as e:\n            bad(str(e)[:200], unverifiable=True)", "        except OSError as e:\n            bad(str(e)[:200], unverifiable=True)"),
    ("audit never fetches the commits", TL + "audit.py", '                    r.ok(["git", "fetch", "--quiet", "origin", sha])\n', "                    pass\n"),
    ("audit skips Base merged notes", TL + "audit.py", "    return out + audit_base_merged(pr, runner)", "    return out"),
    ("audit command gives no git runner", TL + "audit.py", "found += audit_pr(p, by_number, ctx.main, ctx.orch, ctx.r)", "found += audit_pr(p, by_number, ctx.main, ctx.orch)"),
    ("audit merge-base differs from the merge's", TL + "merge.py", "    return patch_id(r, wt, old_base, old), patch_id(r, wt, base_tip, new)", "    return patch_id(r, wt, old_base, old), patch_id(r, wt, old_base, new)"),
    ("base merge skips verify", TL + "merge.py",
     '            r.run(["sh", "-c", f"cd {shlex.quote(str(wt))} && {verify}"])', "            pass"),
    ("base merge pushes nothing", TL + "merge.py", 'r.run(["git", "-C", str(wt), "push", "origin", f"HEAD:refs/heads/{head}"], write=True)', "pass"),
    ("merge needs no verify command", TL + "merge.py",
     '    if not (ctx.project.get("verify_command") or "").strip():\n'
     '        raise ContractError("set verify_command in docs/agents/project.json; merge needs it to prove the head")',
     '    if False:\n'
     '        raise ContractError("set verify_command in docs/agents/project.json; merge needs it to prove the head")'),
    ("merge note omits the base merge", TL + "merge.py", "{probes_note}{verify_note}{base_merged}", "{probes_note}{verify_note}"),
    ("base merge isn't recorded for the approval", TL + "merge.py", 'ctx.comment("pr", a.number, KW_BASE_MERGED,', 'ctx.comment("pr", a.number, "Note",'),
    ("small-fixes open to anyone", TL + "batch.py", 'ctx.need_role("orchestrator", "set up the Small fixes spec")', "pass"),
    ("small-fixes records nothing", TL + "batch.py", 'cfg["small_fixes_spec"] = n', 'cfg["small_fixes_spec"] = None'),
    ("small-fixes makes no branch", TL + "batch.py", "    cmd_integration(ctx, argparse.Namespace(spec=n))\n    pj =", "    pj ="),
    ("ship deletes the standing branch", TL + "merge.py", "        if head == standing_branch(ctx) or keep:", "        if keep:"),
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
    ("check ignores the hook marker", S,
     '    elif guard_seen(root, "hook"):\n        rep.ok("gh guard: the Claude Code PreToolUse hook has run in this repo")',
     '    elif False:\n        rep.ok("gh guard: the Claude Code PreToolUse hook has run in this repo")'),
    ("check takes the PATH marker for the hook", S,
     '    elif guard_seen(root, "hook"):\n        rep.ok("gh guard: the Claude Code PreToolUse hook has run in this repo")',
     '    elif guard_seen(root, "path"):\n        rep.ok("gh guard: the Claude Code PreToolUse hook has run in this repo")'),
    ("unseen guard is only OK", S, '        rep.warn(f"gh guard not seen', '        rep.ok(f"gh guard not seen'),
    ("other harnesses accept the hook marker", S,
     '    elif harness and harness != "Claude Code":\n        rep.fail(f"{harness}: gh guard not first',
     '    elif False:\n        rep.fail(f"{harness}: gh guard not first'),
    ("warning omits the check --fix route", S,
     'extension) run `python3 tools/agents/setup.py check --fix`, which sets env.PATH in "\n'
     '                 f"{LOCAL_SETTINGS}, then restart it; or start the CLI with "\n'
     '                 f"`PATH=\\"{guard.parent}:$PATH\\" claude`',
     'extension) run `python3 tools/agents/setup.py check`, which sets env.PATH in "\n'
     '                 f"{LOCAL_SETTINGS}, then restart it; or start the CLI with "\n'
     '                 f"`PATH=\\"{guard.parent}:$PATH\\" claude`'),
    ("written-but-unloaded PATH setting not noticed", S, "    elif local_path_set(root):\n        rep.warn(f\"gh guard not active", "    elif False:\n        rep.warn(f\"gh guard not active"),
    ("fix puts the guard last on PATH", S, 'env["PATH"] = os.pathsep.join([guard_dir] + rest)', 'env["PATH"] = os.pathsep.join(rest + [guard_dir])'),
    ("fix discards the other local settings", S, "cfg = json.loads(f.read_text()) if f.exists() else {}", "cfg = {}"),
    ("fix doesn't gitignore the local settings", S, "        if LOCAL_SETTINGS not in lines:", "        if False:"),
    ("install doesn't set the Claude PATH", S, "    ensure_claude_path(proj, rep, True)\n", "    pass\n"),
    ("check writes settings without --fix", S, "    if fix:\n        ensure_claude_path(root, rep, fix=True)", "    if True:\n        ensure_claude_path(root, rep, fix=True)"),
    ("bt-work drops the session-start check", "template/skills/bt-work/SKILL.md", "**Both roles:** run `python3 tools/agents/setup.py check --quick`", "**Both roles:** run `python3 tools/agents/ticket.py status`"),
    ("README claims the hook alone guards Claude Code", "README.md", "through PATH, with no hooks.", "through a PreToolUse hook. The guard is active in Claude Code."),
    ("project.md omits the Claude PATH route", "template/docs/agents/project.md", "in `.claude/settings.local.json` (machine-local", "in `.claude/settings.json` (machine-local"),
    ("next never prompts batch end", TL + "nextjob.py", "    if job:                                             # ends the batch", "    if False:                                           # ends the batch"),
    ("batch end prompted by an older report", TL + "nextjob.py", 'reported = any(c["createdAt"] > started for c in reports)', "reported = bool(reports)"),
    ("batch end prompted without a Batch report", TL + "nextjob.py", 'reported = any(c["createdAt"] > started for c in reports)', "reported = True"),
    ("batch end ignores the start note's ticket list", TL + "nextjob.py", 'if m else ",".join(str(i["number"]) for i in members)', 'if False else ",".join(str(i["number"]) for i in members)'),
    ("batch end offered to implementers", TL + "nextjob.py", "                return f\"Build #{i['number']} ({i['title']}): `ticket.py claim {i['number']}`, then steps/build.md.\"\n        return None\n", "                return f\"Build #{i['number']} ({i['title']}): `ticket.py claim {i['number']}`, then steps/build.md.\"\n        return batch_end_job(ctx, issues, by_n)\n"),
    ("pr list without --limit", TL + "nextjob.py",
     '                                  ["gh", "pr", "list", "--state", "open", "--limit", "300", "--json",\n'
     '                                   "number,title,body,comments,headRefName,headRefOid,baseRefName,state"]),',
     '                                  ["gh", "pr", "list", "--state", "open", "--json",\n'
     '                                   "number,title,body,comments,headRefName,headRefOid,baseRefName,state"]),'),
    ("idle checks always run the full check", TL + "reports.py", '        if not checked or stamp is None or (stamp != mirror.UNCHANGED and stamp != seen):', "        if True:"),
    ("idle checks never re-check after a change", TL + "reports.py", '        if not checked or stamp is None or (stamp != mirror.UNCHANGED and stamp != seen):', "        if not checked or stamp is None:"),
    ("idle checks skip the full check when the probe fails", TL + "reports.py", '        if not checked or stamp is None or (stamp != mirror.UNCHANGED and stamp != seen):', "        if not checked or (stamp != mirror.UNCHANGED and stamp != seen):"),
    ("orchestrator ends its turn with work in flight", TL + "nextjob.py", '    if info["flight"]:\n        return (f" Work is still', '    if False:\n        return (f" Work is still'),
    ("orchestrator wait outlasts the work in flight", TL + "reports.py", '        if a.role == "orchestrator" and not info["flight"]:', "        if False:"),
    ("PRs into main count as in flight", TL + "nextjob.py", "    owner += [f\"PR #{p['number']} (into {ctx.main})\" for p in prs if p[\"baseRefName\"] == ctx.main]\n", "    pass\n"),
    ("in-flight ignores needs-review", TL + "nextjob.py", 'elif s in ("in-progress", "needs-review") or active_batch', 'elif s in ("in-progress",) or active_batch'),
    # contract 5.0, part A: Run the batch, activity-based stale claims, job.py, relay.py
    ("stale rule a ignored", TL + "reports.py", "    if not batch_active and any(e[", "    if False and any(e["),
    ("stale rule b ignored", TL + "reports.py", "    if halts:\n        halted =", "    if False:\n        halted ="),
    ("stale rule b never forgives", TL + "reports.py", "        if not any(to_time(t) > halted for t in mine) and not (last_commit and last_commit > halted):", "        if True:"),
    ("stale rule c ignored", TL + "reports.py", "    if moved:\n        since = min(moved)", "    if False:\n        since = min(moved)"),
    ("stale rule c never forgives", TL + "reports.py", "        if not any(to_time(t) > since for t in mine) and not (last_commit and last_commit > since):", "        if True:"),
    ("stale rule c counts partial handoffs", TL + "reports.py", 'not in ("done", "stuck"):\n                continue', 'in ("zzz",):\n                continue'),
    ("relay notes need no signature", TL + "reports.py", '    if first_line(c.get("body", "")) != "Note" or not parse_signature(c.get("body")):', '    if first_line(c.get("body", "")) != "Note":'),
    ("any note is a relay halt", TL + "reports.py", "    return len(lines) > 1 and lines[1].startswith(RELAY_NOTES)", "    return len(lines) > 1"),
    ("relay is offered batch tickets as Build jobs", TL + "nextjob.py", '        in_batch = {i["number"] for r in runs for i in r["members"]} if relay else set()', "        in_batch = set()"),
    ("next never offers the batch job", TL + "nextjob.py", '            if r["open"] and (relay or not held):', "            if False:"),
    ("interactive batch job ignores a held claim", TL + "nextjob.py", '            if r["open"] and (relay or not held):', '            if r["open"]:'),
    ("relay's batch job isn't first", TL + "nextjob.py", "        if batch_job and relay:", "        if False:"),
    ("interactive sessions never see the batch job", TL + "nextjob.py", "        if batch_job:                                   # interactive:", "        if False:                                       # interactive:"),
    ("batch job offered after the report", TL + "nextjob.py", '"open": spec is not None and not reported and bool(todo)}', '"open": spec is not None and bool(todo)}'),
    ("batch job offered with nothing left", TL + "nextjob.py", '"open": spec is not None and not reported and bool(todo)}', '"open": spec is not None and not reported}'),
    ("owner-waiting tickets keep the batch job open", TL + "nextjob.py", 'not in ({"landed-on-integration"} | OWNER_STATES)]', 'not in ({"landed-on-integration"})]'),
    ("relay never claims a Build job", R, '            if m := re.match(r"Build #(\\d+)", job_text):\n                try:', '            if False:\n                try:'),
    ("refused claim runs the session anyway", R, '; moving on")\n                    continue', '; moving on")'),
    ("refused job retried at once", R,
     "                if found and not (previous is not None and\n"
     "                                  (stamp == previous or stamp == ticket.mirror.UNCHANGED)):",
     "                if found:"),
    ("no progress doesn't halt", R, "            if not progressed:\n                return self.halt(", "            if False:\n                return self.halt("),
    ("failures never halt", R, "            if failures >= FAILURES_TO_HALT:", "            if False:"),
    ("one failure halts", R, "FAILURES_TO_HALT = 2", "FAILURES_TO_HALT = 1"),
    ("failure count never resets", R, "failures = failures + 1 if rc != 0 else 0", "failures = failures + 1 if rc != 0 else failures"),
    ("halt exits with the wrong code", R, "STOPPED, REFUSED, HALTED = 0, 2, 3", "STOPPED, REFUSED, HALTED = 0, 2, 1"),
    ("halt doesn't notify the owner", R, '        self.ctx.notify(f"relay {self.files.ident} halted: {reason}{where}")', "        pass"),
    ("halt leaves no note for rule b", R, "            post_halt_notes(self.ctx, w, note or", "            pass  # post_halt_notes(self.ctx, w, note or"),
    ("halt note on every ticket, claimed or not", R, '        if ticket.active_claim(issue["comments"]) and "in-progress" in ticket.label_names(issue["labels"]):\n            ctx.comment', "        if True:\n            ctx.comment"),
    ("child PATH puts the guard last", R, '    env["PATH"] = os.pathsep.join([guard] + rest)', '    env["PATH"] = os.pathsep.join(rest + [guard])'),
    ("child has no signature", R, '    env["AGENT_SIGNATURE"] = sig\n', "    pass\n"),
    ("child stdout goes to the relay", R, "stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,", "stdin=subprocess.DEVNULL, stdout=None, stderr=subprocess.STDOUT,"),
    ("child stderr goes to the relay", R, "stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,", "stdin=subprocess.DEVNULL, stdout=out, stderr=None,"),
    ("second interrupt never reaches the child", R, "        if self.interrupts >= 2 and self.child and self.child.poll() is None:", "        if False:"),
    ("stop file ignored", R, "        return self.terminated or self.interrupts > 0 or self.files.stop.exists()", "        return self.terminated or self.interrupts > 0"),
    ("pid lock allows a second holder", R, '            if self.holder():\n                raise Refused(f"{self.ident} is already running (pid {self.holder()}); `relay.py', '            if False:\n                raise Refused(f"{self.ident} is already running (pid {self.holder()}); `relay.py'),
    ("detach skips the duplicate check", R, '    if files.holder():\n        raise Refused(f"{files.ident} is already running (pid {files.holder()})")', "    pass"),
    ("harness command without a placeholder accepted", S, '    if not any("{prompt}" in w or "{prompt_file}" in w for w in words):', "    if False:"),
    ("missing binary accepted", R, "    if not shutil.which(argv[0], path=path):", "    if False:"),
    ("progress ignores commits", R, "    return tuple(mine), tuple((b, branch_head(ctx, b)) for b in watch.branches)", "    return tuple(mine), ()"),
    ("progress ignores signed comments", R, "    return tuple(mine), tuple((b, branch_head(ctx, b)) for b in watch.branches)", "    return (), tuple((b, branch_head(ctx, b)) for b in watch.branches)"),
    ("progress counts anyone's comments", R, 'and ticket.identity_of(ticket.parse_signature(c["body"])) == ident]', "]"),
    ("relay passes another role's extras", R, 'project_setup.extras_lines(files.root, "implementer")', 'project_setup.extras_lines(files.root, "orchestrator")'),
    ("prompt omits the signature", R, 'f"You are {sig}. `AGENT_SIGNATURE` is already set to it; sign as it."', '"You are an implementer."'),
    ("prompt omits the job", R, 'f"Do this one job: {job_text}"', '"Do this one job."'),
    ("relay log uncapped", R, "LOG_DEFAULT, LOG_CAP = 20, 100", "LOG_DEFAULT, LOG_CAP = 20, 10**6"),
    ("job tail uncapped", J, "TAIL_CAP = 100 ", "TAIL_CAP = 10**6 "),
    ("job lines uncapped", J, "LINE_CAP = 300 ", "LINE_CAP = 10**6 "),
    ("job limit never kills", J, "            if time.time() >= deadline:\n                killed = True", "            if False:\n                killed = True"),
    ("job wait ignores --max", J, '        if view(state)["phase"] != "running" or time.time() >= deadline:', '        if view(state)["phase"] != "running":'),
    ("job default limit ignores project.json", J, 'return str(cfg.get("job_limit") or DEFAULT_LIMIT)', "return DEFAULT_LIMIT"),
    ("job done line omits the exit code", J, 'f"done, exit {s[\'exit\']}{why}, {age}, {last}"', 'f"done{why}, {age}, {last}"'),
    ("lost jobs look like running ones", J, '        s["phase"] = "lost"', '        s["phase"] = "running"'),
    ("a running job name can be reused", J, '    if old and old["phase"] == "running":', "    if False:"),
    ("build.md drops job.py", "template/docs/agents/steps/build.md", "`python3 tools/agents/job.py verify`", "`python3 tools/agents/run.py verify`"),
    ("orchestrator may read relay logs", "template/docs/agents/orchestrator.md", "Never read relay logs in normal", "Read relay logs in normal"),
    ("batch step doesn't start the relay", "template/docs/agents/steps/batch.md", "relay.py start\n--detach --as", "relay.py status\n--detach --as"),
    ("contract version not bumped", "template/docs/agents/contract.md", "Contract-Version: 6.16", "Contract-Version: 6.15"),
    ("stale hours come back", P, '"job_limit": "2h",', '"job_limit": "2h",\n  "stale_claim_hours": 24,'),
    # contract 5.1: sync migrates project.json, deterministic ticket.py smoke check, .serena/ ignored
    ("sync adds no missing keys", S, "        if k not in cfg:\n            cfg[k] = v", "        if False:\n            cfg[k] = v"),
    ("sync overwrites existing values", S, "        if k not in cfg:\n            cfg[k] = v", "        if True:\n            cfg[k] = v"),
    ("sync keeps retired keys", S, "        if k in cfg:\n            del cfg[k]", "        if False:\n            del cfg[k]"),
    ("sync drops unknown keys", S, "    for k, ver in RETIRED_KEYS.items():", "    for k in [k for k in cfg if k not in tpl]:\n        del cfg[k]\n    for k, ver in RETIRED_KEYS.items():"),
    ("sync prints no added-key line", S, 'lines.append(f"  project.json: added', 'lines.append(f"  project.json: ADDED'),
    ("sync prints no removed-key line", S, 'lines.append(f"  project.json: removed', 'lines.append(f"  project.json: REMOVED'),
    ("sync rewrites project.json every time", S, "    if lines:\n        pj.write_text", "    if True:\n        pj.write_text"),
    ("sync skips the project.json migration", S, "    key_lines = migrate_project_json(root, master)", "    key_lines = []"),
    ("sync skips the gitignore check", S, "    ensure_folders(root, ign)\n", ""),
    # contract 5.2: sync re-execs a changed setup.py
    ("sync never re-execs a changed setup.py", S, "    if mine.resolve() == Path(__file__).resolve() and", "    if False and"),
    ("sync re-execs even when setup.py is unchanged", S, "and str(mine.relative_to(root)) in updated + added:", "and True:"),
    ("sync re-exec skips the per-file summary", S, "        print_sync_summary(vstr(local_v), new_v, updated, added, removed, conflicts, [])\n", ""),
    ("sync re-exec drops the arguments", S, "str(mine), *sys.argv[1:]])", "str(mine)])"),
    ("serena cache not ignored", S, '".serena": "Serena cache (baton)",', ""),
    ("smoke child lacks the marker variable", S, 'BATON_SMOKE_MARK=str(workdir / "ticket.marker"),', ""),
    ("ticket allowlist judged without the marker", S, 'allowed = (workdir / "ticket.marker").exists()', "allowed = True"),
    ("ticket allowlist never passes", S, 'allowed = (workdir / "ticket.marker").exists()', "allowed = False"),
    ("ticket.py ignores the marker variable", TL + "cli.py", 'if os.environ.get("BATON_SMOKE_MARK"):', "if False:"),
    ("ticket.py always writes a marker", TL + "cli.py", 'if os.environ.get("BATON_SMOKE_MARK"):', "if True:"),
    ("relay sessions keep the marker variable", R, '    env.pop("BATON_SMOKE_MARK", None)', "    pass"),
    # contract 5.1: survey
    ("playwright snapshots not ignored", S, ',\n                ".playwright-mcp": "Playwright MCP snapshots (baton)"}', '}'),
    ("survey drops --no-sandbox", S, "--headless --no-sandbox (--no-sandbox", "--headless (--no-sandbox"),
    ("survey treats a gh without login as fine", S, 'else ("WARN", "gh", "installed but not logged in', 'else ("OK", "gh", "installed but not logged in'),
    ("survey never sees musl", S, 'musl = "alpine" in {rel.get("ID", "")}', 'musl = False and "alpine" in {rel.get("ID", "")}'),
    ("survey hints ignore the platform", S, '    elif ids & {"debian", "ubuntu"}:\n        mgr = "apt"', '    elif ids & {"debian", "ubuntu"}:\n        mgr = "apk"'),
    ("survey omits the executable path", S, 'f"--executable-path {which(system[0])} --headless', 'f"--executable-path --headless'),
    ("survey ignores the system chromium on musl", S, '    if musl:\n        if system:', '    if musl:\n        if False:'),
    ("survey prints the Context7 key", S, '"Context7 extra (CONTEXT7_API_KEY)", "is set")', '"Context7 extra (CONTEXT7_API_KEY)", "is set: " + os.environ["CONTEXT7_API_KEY"])'),
    ("survey ignores the VS Code claude", S, '".vscode-server/extensions/anthropic.claude-code-*/resources/native-binary/claude"', '".vscode-server/nothing"'),
    ("survey hides the opencode wrapper", S, "(a wrapper; the binary is", "(the binary is"),
    ("survey ignores the Playwright cache", S, 'any(r.glob("chromium*"))', "False"),
    ("survey wants no node", S, 'item(node and npx, "Playwright extra (node and npx)"', 'item(True, "Playwright extra (node and npx)"'),
    ("survey accepts uv alone for Serena", S, 'runner = which("serena") or which("uvx") or which("uv")', 'runner = which("serena")'),
    ("survey command unreachable", S, '    if a.cmd == "survey":\n        return cmd_survey(a)', '    if a.cmd == "survey":\n        return 1'),
    ("setup skill skips the survey", "setup/SKILL.md", "`python3 <path-to-baton>/template/tools/agents/setup.py survey`", "`python3 <path-to-baton>/template/tools/agents/setup.py check`"),
    ("setup report drops the Machine line", "template/docs/agents/templates/report.md", "**Machine:**", "**Hardware:**"),
    ("relay loop unreachable", L, '"approved-batch-two-harness": "relay"', '"approved-batch-two-harness": "batch"'),
    # review fixes: shared parser and command rule, smoke requirement, session limit
    ("relay skips the smoke requirement", R, "    smoke_line_needed(ctx.root, harness)\n", ""),
    ("a FAILED smoke line counts as verified", S, 'rf"-\\s+{re.escape(harness)}\\s+verified\\b"', 'rf"-\\s+{re.escape(harness)}\\s+(verified|FAILED)\\b"'),
    ("smoke line read for any harness", S, 'rf"-\\s+{re.escape(harness)}\\s+verified\\b"', 'rf"-\\s+\\S+\\s+verified\\b"'),
    ("session limit never kills", R, "                if time.time() >= deadline:\n                    return self.kill_at_limit(log)", "                if False:\n                    return self.kill_at_limit(log)"),
    ("session kill never escalates to SIGKILL", R, "        job.kill_group(self.child.pid, signal.SIGKILL)   # the group, even if the leader already exited\n        self.child.wait()", "        job.kill_group(self.child.pid, signal.SIGTERM)   # the group, even if the leader already exited\n        self.child.wait()"),
    ("session kill isn't logged", R, "session killed at its limit", "session ended"),
    ("session killed at its limit counts as success", R, "        return 124\n", "        return 0\n"),
    ("limit not passed to the detached relay", R, '"--every", str(a.every),\n                "--limit", a.limit]', '"--every", str(a.every)]'),
    ("session limit default changed", R, 'SESSION_LIMIT = "8h"', 'SESSION_LIMIT = "2h"'),
    ("owner review gate ignores approval", TL + "approval.py", "    return matched, manifests, bool(owner_approval(pr))", "    return matched, manifests, True"),
    ("decision door not required", TL + "model.py", "        door = door_field(text)\n", "        door = door_field(text) or \"two-way\"\n"),
    ("two-way door with one-way ticks allowed", TL + "model.py", "        if ticks and door == \"two-way\":", "        if False:"),
    ("bug handoff skips red proof", TL + "claims.py", "        if ticket_type(issue[\"body\"]) == \"bug\" and not no_red:", "        if False:"),
    ("mirror delta ignores since", "template/tools/agents/mirror.py", "    since_q = f\"&since={since}\" if since else \"\"", "    since_q = \"\""),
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


# Contract 5.0 part B: setup session, harness profiles, smoke test, gh checks and extras.
BW = "template/skills/bt-work/SKILL.md"
RP = "template/docs/agents/templates/report.md"
HC = "harnesses/claude-code.md"
HO = "harnesses/opencode.md"
PM = "template/docs/agents/project.md"
MUTATIONS += [
    ("gh check accepts READ permission", S, 'WRITE_PERMS = {"WRITE", "MAINTAIN", "ADMIN"}', 'WRITE_PERMS = {"WRITE", "MAINTAIN", "ADMIN", "READ"}'),
    ("gh check ignores disabled issues", S, 'enabled = info.get("hasIssuesEnabled") is True', "enabled = True"),
    ("label check ignores push permission", S, 'code == 0 and push.strip() == "true"', "True"),
    ("push dry run never run", S, 'code, text = run(["git", "push", "--dry-run", "origin", f"HEAD:{DRY_RUN_REF}"], cwd=root)', 'code, text = 0, ""'),
    ("push dry run failure ignored", S, 'out["push_dry_run"] = (("ok" if code == 0 else "fail"),', 'out["push_dry_run"] = (("ok"),'),
    ("no commit yet fails instead of skipping", S, 'out["push_dry_run"] = ("skip",', 'out["push_dry_run"] = ("fail",'),
    ("full check skips the gh checks", S, "        report_gh_checks(rep, gh_repo_checks(root))\n", "        pass\n"),
    ("check skips the harness commands", S, "        check_harness_commands(root, rep)\n        check_extras(root, rep)", "        check_extras(root, rep)"),
    ("quick check runs the harness and extras checks", S, "    if not a.quick:\n        check_harness_commands(root, rep)", "    if True:\n        check_harness_commands(root, rep)"),
    ("exit-code probe lacks the run's environment", S, 'cwd=root, env=env, capture_output=True,\n                                 text=True, timeout=a.exit_probe_timeout)', 'cwd=root, capture_output=True,\n                                 text=True, timeout=a.exit_probe_timeout)'),
    ("exit-code probe is unbounded", S, "text=True, timeout=a.exit_probe_timeout).returncode", "text=True).returncode"),
    ("exit-code probe timeout fails the smoke test", S, 'results["exit code meaning"] = ("skip", f"not judged: the harness ignored', 'results["exit code meaning"] = ("fail", f"not judged: the harness ignored'),
    ("headless binary never resolved", S, "        if shutil.which(words[0]):\n            rep.ok(", "        if True:\n            rep.ok("),
    ("a missing program crashes run()", S, "    except OSError as e:                      # the program isn't there", "    except ZeroDivisionError as e:            # the program isn't there"),
    ("smoke child lacks the guard on PATH", S, '[str(root / GUARD_DIR)] + [d for d in os.environ.get("PATH", "")', '[d for d in os.environ.get("PATH", "")'),
    ("smoke child lacks the signature", S, "env = dict(os.environ, AGENT_SIGNATURE=sig,", "env = dict(os.environ,"),
    ("guarded write tried without the guard", S, '    if guard:\n        code, text = run(["gh", "issue", "close"', '    if True:\n        code, text = run(["gh", "issue", "close"'),
    ("guarded write refusal not required", S, 'refused = code != 0 and "gh guard: refused" in text', "refused = True"),
    ("probe accepts any signature", S, "good = bool(sig) and (not expect_sig or sig == expect_sig)", "good = True"),
    ("probe never runs in check", S, '    if getattr(a, "probe", False):\n        return cmd_probe(a, root)\n', ""),
    ("probe writes no result file", S, "    if a.out:\n        Path(a.out).parent", "    if False:\n        Path(a.out).parent"),
    ("outside command never fails the allowlist", S, '("fail" if ran_outside or not probe else "ok"),', '("ok"),'),
    ("allowlist judged when nothing ran", S, '("fail" if ran_outside or not probe else "ok"),', '("fail" if ran_outside else "ok"),'),
    ("exit code meaning unchecked", S, '(("ok" if bad != 0 else "fail"),', '(("ok"),'),
    ("harness exit code ignored", S, 'results["harness ran"] = (("ok" if code == 0 else "fail"),', 'results["harness ran"] = (("ok"),'),
    ("smoke records nothing", S, "    if not a.no_record:\n", "    if False:\n"),
    ("failed smoke recorded as verified", S, 'state = "verified" if not failed else "FAILED"', 'state = "verified"'),
    ("smoke record piles up lines", S, 'if l.startswith("- ") and not l.startswith(f"- {harness} ")]', 'if l.startswith("- ")]'),
    ("extra tool call never required", S, 'ok = bool(m) and m.group(1).strip().lower().startswith("ok")', "ok = True"),
    ("extra project config unchecked", S, 'res[f"extra {name} project config"] = (("ok" if name.lower() in servers else "fail"),', 'res[f"extra {name} project config"] = (("ok"),'),
    ("RTK evidence not compared", S, "same = bool(verify_tail) and verify_tail in m.group(1)", "same = True"),
    ("smoke prompt omits the extras", S, '    for name in extras:\n        tool = EXTRAS[name]["tool"]', '    for name in []:\n        tool = EXTRAS[name]["tool"]'),
    ("extras section ignores the chosen roles", S, "            got = [r for r in line_roles if r in roles]", "            got = list(line_roles)"),
    ("Serena session-start line changed", S, '"Activate the project in Serena and use it for symbol search and edits.")]},', '"Activate Serena.")]},'),
    ("Context7 key value printed", S, 'rep.ok(f"Context7 key: {CONTEXT7_ENV} is set (value not read out)")', 'rep.ok(f"Context7 key: {os.environ.get(CONTEXT7_ENV)} is set")'),
    ("unset Context7 key not flagged", S, '            rep.warn(f"Context7 key: {CONTEXT7_ENV} is not set.', '            rep.ok(f"Context7 key: {CONTEXT7_ENV} is not set.'),
    ("enabled extra not checked against project.md", S, "        elif name not in listed:", "        elif False:"),
    ("Extras parsing reads comments", S, 'text = re.sub(r"<!--.*?-->", "", text, flags=re.S)\n    m = re.search(r"^##\\s+Extras', 'm = re.search(r"^##\\s+Extras'),
    ("Extras parsing reads any section", S, 'm = re.search(r"^##\\s+Extras\\s*$(.*?)(?=^##\\s|\\Z)", text, re.M | re.S)', 'm = re.search(r"(?s)(.*)", text)'),
    ("a none line counts as a session-start line", S, '"line": "" if line.lower().startswith("none") else line}', '"line": line}'),
    ("extras enable records nothing in project.json", S, '    cfg["extras"] = chosen\n    pj.write_text(', "    pj.write_text("),
    ("harness command words not checked", S, "    if not words or not all(isinstance(w, str) for w in words):", "    if not words:"),
    ("prompt_file placeholder ignored", S, 'w.replace("{prompt_file}", prompt_file).replace("{prompt}", prompt)', 'w.replace("{prompt}", prompt)'),
    ("bt-work drops the Extras lines", BW, "Then follow the lines for your role under Extras in `docs/agents/project.md` (none listed means none apply).", "Follow the router table for your role."),
    ("setup report drops the fresh-session line", RP,
     '**Next:** open a fresh interactive session as orchestrator: `AGENT_SIGNATURE=orchestrator PATH="<guard dir>:$PATH" <interactive launch line>`',
     '**Next:** carry on in this session: `AGENT_SIGNATURE=orchestrator PATH="<guard dir>:$PATH" <interactive launch line>`'),
    ("README setup is not a throwaway session", "README.md", "That session is the **setup session**, a throwaway:", "That session is the **setup session**:"),
    ("project.json has no harness_commands", P, '  "harness_commands": {},\n', ""),
    ("project.md loses the Smoke test results section", PM, "## Smoke test results\n", "## Smoke results\n"),
    ("Claude profile calls RTK available", HC, "- needs: a hook. Unavailable where hooks are managed-only (project hooks never run).", "- needs: a hook."),
    ("OpenCode profile drops Serena's session-start line", HO, '- session-start: "Activate the project in Serena and use it for symbol search and edits." OpenCode will not use it unless told.', "- session-start: none"),
    ("OpenCode profile drops an extra's verify field", HO, "- verify: the smoke test has the harness call `resolve-library-id` [verified: smoke test 2026-11-16]: answered with no key set.\n", ""),
    ("Serena deny never required", S, '    if not serena:\n        return\n', '    if True:\n        return\n'),
    ("any deny counts as the Serena deny", S, 'str(p.get("action", "")).startswith("serena") and p.get("effect") == "deny"', 'p.get("effect") == "deny"'),
    ("AGENTS.md drops the refusal rule", "template/AGENTS.md", "- **Refused?** Follow the message; never run that command another way.\n", ""),
    ("guard skips only its own folder", "template/tools/agents/guard/gh", "os.access(cand, os.X_OK) and not is_guard(cand)", "os.access(cand, os.X_OK) and cand.resolve().parent != Path(__file__).resolve().parent"),
    ("setup PRs still need Closes", TL + "merge.py", "if not is_aggregate(head) and not head.startswith(SETUP_PREFIX) and not refs:", "if not is_aggregate(head) and not refs:"),
    ("a MAJOR sync skips the go-ahead", TL + "merge.py", "if hM == bM and hm > bm else", "if hm != bm or hM != bM else"),
    ("any setup PR counts as a sync", TL + "merge.py", 'if not head.startswith(SETUP_PREFIX + "sync-"):\n        return ""', 'if not head.startswith(SETUP_PREFIX):\n        return ""'),
    ("an answer from another ticket counts", TL + "decisions.py", "            if not answer_on_ticket(a.answer, issue[\"comments\"]):", "            if False:"),
    ("a paid run needs no approval", TL + "decisions.py", "    if not approval:", "    if False:"),
    ("a paid-run approval is reusable", TL + "decisions.py", "    if keyword_comments(issue[\"comments\"], KW_PAID_RUN):", "    if False:"),
    ("a paid run in a dirty worktree", TL + "decisions.py", "    if dirty:\n        raise ContractError(\"the worktree has changes", "    if False:\n        raise ContractError(\"the worktree has changes"),
    ("the paid run bypasses the guard", TL + "decisions.py", '"TICKET_CONTRACT_CALL": "0"', '"TICKET_CONTRACT_CALL": "1"'),
    ("the real runner's env can't be overridden", TL + "github.py", '{**os.environ, "TICKET_CONTRACT_CALL": "1", **(env_extra or {})}', '{**os.environ, **(env_extra or {}), "TICKET_CONTRACT_CALL": "1"}'),
    ("a mocked cause counts as a loop", "template/skills/bt-diagnosing-bugs/SKILL.md", " Mock what surrounds the bug, never the fault itself.", ""),
    ("unreproducible reports become bug tickets", "template/skills/bt-triage/EDGE-CASES.md", "don't file a bug ticket: move the issue to `needs-info`", "file it as a bug ticket and move on, or move the issue to `needs-info`"),
    ("a globbed harness binary isn't resolved", "template/tools/agents/setup.py", "    return [newest_match(words[0]), *words[1:]]", "    return words"),
    ("the oldest version wins", "template/tools/agents/setup.py", "    return matches[-1] if matches else pattern", "    return matches[0] if matches else pattern"),
    ("an approval needs no revert check", TL + "review.py", '        if not re.search(r"^\\W*Revert check:\\s*\\S", body, re.M | re.I):', "        if False:"),
    ("Proof stops running the revert", "template/skills/bt-code-review/SECTIONS.md", "Run the new or changed tests: they must fail.", "Read the new or changed tests."),
    ("the fake's comments lose their url", FK, '"createdAt": self.iso(),\n                "url": f"https://github.com/o/demo/{kind}/{n}#issuecomment-{self.comment_seq}"}', '"createdAt": self.iso()}'),
    ("the fake's run_result drops env_extra", FK, "out = self.run(args, input=input, env_extra=env_extra)", "out = self.run(args, input=input)"),
    ("the fake merges env_extra before the contract flag", FK, '{**os.environ, "TICKET_CONTRACT_CALL": "1", **(env_extra or {})}', '{**os.environ, **(env_extra or {}), "TICKET_CONTRACT_CALL": "1"}'),
    ("the fake's pr view files are bare paths", FK, '"files": [{"path": f, "additions": 0, "deletions": 0, "changeType": "MODIFIED"}\n                          for f in p.get("files") or []],', '"files": p.get("files"),'),
]


# Contract 6.16: paid-run approval, the resume path's gates, server-timed owner approval, guard holes.
MUTATIONS += [
    ("a paid run on a closed decision", TL + "decisions.py",
     "    if issue[\"state\"] != \"OPEN\":\n        raise ContractError(f\"#{a.number} isn't open: a decision",
     "    if False:\n        raise ContractError(f\"#{a.number} isn't open: a decision"),
    ("any Decided note is the owner's approval", TL + "decisions.py",
     "        if owner_answer_ok(c.get(\"url\") or \"\", comments, words.group(1) if words else None):",
     "        if True:"),
    ("the resume path skips the approval", TL + "merge.py",
     "        if not valid_approval(pr, author_may_approve=author_may):",
     "        if not done and not valid_approval(pr, author_may_approve=author_may):"),
    ("the resume path skips the owner gate", TL + "merge.py",
     "    matched, manifests, approved = owner_gate(ctx, pr)\n    if not approved:",
     "    matched, manifests, approved = owner_gate(ctx, pr)\n    if not approved and not done:"),
    ("the resume path skips the receipt", TL + "merge.py",
     "        if not passing_receipt(ctx.root, pr[\"headRefOid\"]):\n            raise ContractError(f\"PR #{a.number} was merged",
     "        if False:\n            raise ContractError(f\"PR #{a.number} was merged"),
    ("an owner comment needn't follow the note that names the head", TL + "approval.py",
     "c[\"createdAt\"] <= anchor", "False"),
    ("an owner comment counts with no note naming the head", TL + "approval.py", "if not anchor or c[", "if c["),
    ("the owner anchor is the latest note, not the earliest", TL + "approval.py",
     "    return min(times) if times else None", "    return max(times) if times else None"),
    ("the owner anchor ignores the batch handoff", TL + "approval.py",
     "    for c in keyword_comments(handoffs, KW_HANDOFF):", "    for c in []:"),
    ("a handoff for another commit anchors the owner comment", TL + "approval.py",
     "if m and any(h.startswith(m.group(1)) for h in heads):", "if m:"),
    ("the owner gate never reads the closing tickets", TL + "approval.py",
     "    for n in closing_refs(pr.get(\"body\") or \"\"):", "    for n in []:"),
    ("a missing --file crashes", TL + "github.py",
     "    except FileNotFoundError:\n        raise ContractError(f\"--file '{path}' doesn't exist\")",
     "    except FileNotFoundError:\n        raise"),
    ("a malformed project.json crashes Ctx", TL + "github.py",
     "    except (OSError, ValueError) as e:                  # UnicodeDecodeError is a ValueError",
     "    except OSError as e:"),
    ("verify_command calls a corrupt project.json unset", TL + "verify.py",
     "    return str(read_config(root, \"project.json\").get(\"verify_command\") or \"\")",
     "    try:\n        return str(read_config(root, \"project.json\").get(\"verify_command\") or \"\")\n    except ContractError:\n        return \"\""),
    ("paid run accepts any Owner-prefixed line", TL + "decisions.py", "OWNER_LINE = re.compile(r'^Owner: \"(.*\\S.*)\"[ \\t]*$', re.M)", "OWNER_LINE = re.compile(r'^Owner\\b[^:\\n]*:[ \\t]*(\\S.*)$', re.M)"),
    ("paid run accepts any unsigned comment", TL + "decisions.py", "APPROVED_COMMENT.match(c.get(\"body\") or \"\")", "True"),
    ("resume refuses a ticket whose label already moved", TL + "merge.py",
     "                            else ctx.status(issue) == \"landed-on-integration\")", "                            else False)"),
    ("resume into main refuses a closed ticket", TL + "merge.py",
     "(issue[\"state\"] == \"CLOSED\" if base == ctx.main", "(False if base == ctx.main"),
    ("resume accepts any status", TL + "merge.py",
     "        if ctx.status(issue) != \"needs-review\" and not already:", "        if False:"),
    ("a detached relay drops --max-jobs 0", R, "if max_jobs is not None else []", "if max_jobs else []"),
]

# Contract 6.16 round 3: the gh guard is an allowlist; approval anchors and wording.
MUTATIONS += [
    ("guard allows unknown subcommands (aliases)", G, "    return HINTS.get((group, verb), GENERIC)", "    return None"),
    ("guard allows every verb of a read group", G, "    if group in READS and (READS[group] is None or verb in READS[group]):", "    if group in READS:"),
    ("guard allows GraphQL mutations", G, "        return GRAPHQL_MSG if _graphql_has_write(fields, inputs) else None", "        return None"),
    ("guard misses slashed and full-URL graphql endpoints", G, 'if any(_endpoint(w).lower() == "graphql" for w in words):', 'if any(w == "graphql" for w in words):'),
    ("guard graphql endpoint is case-sensitive", G, 'if any(_endpoint(w).lower() == "graphql" for w in words):', 'if any(_endpoint(w) == "graphql" for w in words):'),
    ("guard ignores --input query files", G, "    for name in inputs:", "    for name in []:"),
    ("guard misses JSON-escaped mutations", G, "            texts += _json_strings(json.loads(raw))", "            pass"),
    ("guard lets an unreadable query field through", G,
     "                body = Path(body[1:]).read_text()\n            except (OSError, UnicodeError):\n                return True",
     "                body = Path(body[1:]).read_text()\n            except (OSError, UnicodeError):\n                return False"),
    ("guard lets an unreadable --input through", G,
     "            raw = Path(name or \"\").read_text()\n        except (OSError, UnicodeError):\n            return True",
     "            raw = Path(name or \"\").read_text()\n        except (OSError, UnicodeError):\n            return False"),
    ("guard allows api fields without a method", G, "    if method is None and not fields and not inputs:", "    if method is None:"),
    ("guard allows non-GET api methods", G, '    if method == "GET" and not inputs:', "    if method is not None and not inputs:"),
    ("guard allows --input on a GET", G, '    if method == "GET" and not inputs:', '    if method == "GET":'),
    ("guard reads -X's value as the endpoint", G, '"-t", "--template", "-X", "--method", "-f"', '"-t", "--template", "-f"'),
    ("guard allows any pulls path as PR creation", G, "any(PR_CREATE_PATH.fullmatch(p) for p in paths)", "any(PR_CREATE_PATH.match(p) for p in paths)"),
    ("guard refuses the REST PR-creation fallback", G, '    if (method is None or method == "POST") and any(', "    if False and any("),
    ("guard allows a PUT to the pulls path", G, '(method is None or method == "POST") and any(', "True and any("),
    ("guard hides REST comments from the note hint", G, "    if COMMENT_PATH.search(path):\n        return NOTE_ONLY", "    if False:\n        return NOTE_ONLY"),
    ("guard ignores clustered short flags", G, "            while j < len(a):\n                flag", "            while j < 2:\n                flag"),
    ("guard allows any flag on issue and PR edit", G, "        if names <= allowed and", "        if True and"),
    ("guard allows any label on issue edit", G, '_labels(flags, EDIT_LABEL_FLAGS) <= {"needs-triage"}:', "True:"),
    ("guard allows label edits on a PR", G, 'allowed = BODY_FLAGS | (EDIT_LABEL_FLAGS if group == "issue" else set())', "allowed = BODY_FLAGS | EDIT_LABEL_FLAGS"),
    ("guard allows issue create without -R", G, "        if not _repo_ok(pre + flags):", "        if False:"),
    ("guard allows status labels on pr create", G, "        if _labels(flags, {\"-l\", \"--label\"}) & STATUS:\n            return \"status labels go", "        if False:\n            return \"status labels go"),
    ("guard allows status labels on issue create", G, "        if _labels(flags, {\"-l\", \"--label\"}) & STATUS:\n            return \"file tickets", "        if False:\n            return \"file tickets"),
    ("guard status labels are case-sensitive", G, "{label.strip().lower() for f, v in flags", "{label.strip() for f, v in flags"),
    ("guard drops the merge hint", G, '("pr", "merge"): "merge with', '("pr", "mergeX"): "merge with'),
    ("guard drops the approve hint", G, '    if {f for f, _ in flags} & {"-a", "--approve"}:', "    if False:"),
    ("guard ignores -R", G, "        if a in GLOBAL_WITH_VALUE:\n            skip = True\n            continue\n", ""),
    ("guard passes any command that ends in --help", G, "not any(a.startswith(\"-\") for a in args[:-1])", "True"),
    ("guard contract bypass is off", G, '    if os.environ.get("TICKET_CONTRACT_CALL") != "1":', '    if os.environ.get("TICKET_CONTRACT_CALL") != "2":'),
    ("guard reads a flag-looking value as a value", G, '        if value.startswith("-") and value != "-":\n            raise Refuse(FLAG_VALUE_MSG)', "        pass"),
    ("guard treats any endpoint ending in graphql as GraphQL", G, 'if any(_endpoint(w).lower() == "graphql" for w in words):', 'if any(_endpoint(w).lower().endswith("graphql") for w in words):'),
    ("guard accepts any -R on issue create", G, "    return not master or all(r.lower() == master.lower() for r in repos)", "    return True"),
    ("guard compares the master repo case-sensitively", G, "all(r.lower() == master.lower() for r in repos)", "all(r == master for r in repos)"),
    ("guard checks only the first -R against the master", G, "all(r.lower() == master.lower() for r in repos)", "repos[0].lower() == master.lower()"),
    ("guard refuses the ls and co aliases", G, "        verb = canon\n", "        pass\n"),
    ("a stuck handoff anchors the owner approval", TL + "approval.py", '        if fields.get("Status", "").lower() != "done":', "        if False:"),
    ("a question approves a paid run", TL + "decisions.py", 'r"\\s*approved\\b(?!\\s*\\?)"', 'r"\\s*approved\\b"'),
    # ticket.py tidy: its safety rules
    ("tidy removes worktrees with --force", TL + "tidy.py", 'code, out = _git(ctx, "worktree", "remove", row["path"])     # no --force', 'code, out = _git(ctx, "worktree", "remove", "--force", row["path"])'),
    ("tidy removes a dirty worktree", TL + "tidy.py", '            if code or out.strip():\n                skip(row, f"uncommitted', '            if False:\n                skip(row, f"uncommitted'),
    ("tidy removes the current worktree", TL + "tidy.py", '        if Path(row["path"]).resolve() == here:', '        if False:'),
    ("tidy removes the ticket dir of an open ticket", TL + "tidy.py", '        if state != "CLOSED":', '        if False:'),
    ("tidy treats a branch never committed to as merged", TL + "tidy.py", '    return code == 0 and len(out.split()) > 1', '    return True'),
    ("tidy removes a worktree whose branch has commits after its merged PR", TL + "tidy.py", '    if tip in pr_heads.get(branch, ()):', '    if branch in pr_heads:'),
    ("tidy dry run removes anyway", TL + "tidy.py", '            elif dry:\n                removed.append', '            elif False:\n                removed.append'),
    ("tidy deletes paid-run logs", TL + "tidy.py", '    n_paid = len(list(paid.glob("*.log"))) if paid.is_dir() else 0', '    n_paid = len([p.unlink() for p in paid.glob("*.log")]) if paid.is_dir() else 0'),
]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-j", "--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1),
                    help="mutants to run at once (default: CPU count minus one)")
    ap.add_argument("--only", help="run only the breaks whose name contains this text")
    args = ap.parse_args(argv)
    jobs = max(1, args.jobs)
    todo = [m for m in MUTATIONS if not args.only or args.only.lower() in m[0].lower()]
    survivors = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        # map yields in MUTATIONS order, so output and the summary are deterministic whatever finishes first
        for (line, caught), m in zip(pool.map(run_mutant, todo), todo):
            print(line, flush=True)
            if not caught:
                survivors.append(m[0])
    print(f"\n{len(todo) - len(survivors)} of {len(todo)} breaks caught")
    for name in survivors:
        print(f"MISSED: {name}")
    return 1 if survivors else 0


if __name__ == "__main__":
    sys.exit(main())

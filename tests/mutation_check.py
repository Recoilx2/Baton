"""Mutation check: do the tests catch broken gates?

Checks the unmodified suite is green first, then makes one deliberate break at a
time in a temp copy and runs the test modules most likely to catch it, stopping
at the first failure. Results: caught (a test failed), invalid (the break doesn't
compile), timeout, or MISSED. Only "caught" counts.
Run: python3 tests/mutation_check.py [-j N] [--only TEXT] [--skip-baseline]
(exit 1 if any break is missed, invalid or times out). The master copy is never changed.
Targets are gating code only (claims, approval, merge preconditions, verify and revert check, the guard and the hooks,
the spec-approval, breakdown and batch-start gates, the relay's smoke and limit gates, setup's allowlist and safety checks).
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import argparse
import re
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MASTER = Path(__file__).resolve().parents[1]
TL = "template/tools/agents/ticketlib/"   # the code lives here; ticket.py is a thin entry
G = "template/tools/agents/guard/gh"
SETUP = "template/tools/agents/setup/"
HR = "template/tools/agents/harness.py"
S_CHECKS = SETUP + "checks.py"
S_CONFIGS = SETUP + "configs.py"
S_GITIGNORE = SETUP + "gitignore.py"
S_GUARD = SETUP + "guard.py"
S_LIFECYCLE = SETUP + "lifecycle.py"
S_PROBES = SETUP + "probes.py"
S_SMOKE = SETUP + "smoke.py"
S_TRACKED = SETUP + "tracked.py"
S_UNINSTALL = SETUP + "uninstall.py"
H = "template/tools/agents/hooks/"
RVP = TL + "revert.py"
R = "template/tools/agents/relay.py"
J = "template/tools/agents/job.py"
TIMEOUT = 600   # seconds per test module run inside one mutant

MUTATIONS = [
    # Claims, approval, review and the verify command
    ("done handoff skips the receipt gate", TL + "claims.py",
     "        if not passing_receipt(ctx.root, pr[\"headRefOid\"]):", "        if False:"),
    ("tried counts every attempt, not since the claim or last ladder", TL + "claims.py",
     "if c[\"createdAt\"] > since and identity_of(parse_signature(c[\"body\"])) == me]",
     "if True]"),
    ("claim ignores the parallel cap", TL + "claims.py", "        if active < cap:", "        if True:"),
    ("closed tickets claimable", TL + "claims.py", "    if issue[\"state\"] != \"OPEN\":\n        found = Blocker(\"never\", f\"#{n} is closed\")", "    if False:\n        found = Blocker(\"never\", f\"#{n} is closed\")"),
    ("handoff not linted", TL + "claims.py",
     "def cmd_handoff(ctx, a):\n    text = read_file(a.file)\n    problems = lint_handoff(text)",
     "def cmd_handoff(ctx, a):\n    text = read_file(a.file)\n    problems = []"),
    ("approval not tied to head", TL + "approval.py", "    if pr.get(\"headRefOid\") not in approved_heads(last, pr.get(\"comments\")):", "    if False:"),
    ("approval ignores later changes", TL + "approval.py", "    if changes and changes[-1][\"createdAt\"] > last[\"createdAt\"]:\n        return None", "    pass"),
    ("anyone hands off", TL + "claims.py",
     "    if identity_of(parse_signature(claim[\"body\"])) != ctx.identity():\n"
     "        raise ContractError(f\"#{a.number} is claimed by {parse_signature(claim['body'])}; only the claimant hands off\")",
     "    if False:\n"
     "        raise ContractError(f\"#{a.number} is claimed by {parse_signature(claim['body'])}; only the claimant hands off\")"),
    ("blocked tickets claimable", TL + "claims.py", "    elif blocked := ctx.open_blockers(issue):", "    elif False:"),
    ("handoff may leave needs-info", TL + "claims.py", "    if current == \"needs-info\" and status != \"stuck\":", "    if False:"),
    ("done handoff without a PR", TL + "claims.py", "        if not pr or pr[\"state\"] != \"OPEN\" or a.number not in closing_refs", "        if False and not pr"),
    ("handoff commit not required on origin", TL + "claims.py", "    if not ctx.on_branch(commit, branch):", "    if False:"),
    ("handoff checks role, not instance", TL + "claims.py",
     "    if identity_of(parse_signature(claim[\"body\"])) != ctx.identity():\n"
     "        raise ContractError(f\"#{a.number} is claimed by {parse_signature(claim['body'])}; only the claimant hands off\")",
     "    if role_of(parse_signature(claim[\"body\"])) != ctx.role():\n"
     "        raise ContractError(f\"#{a.number} is claimed by {parse_signature(claim['body'])}; only the claimant hands off\")"),
    ("claim race not detected", TL + "claims.py", "    if lost:\n        _, first = lost", "    if False:\n        _, first = lost"),
    ("approval ignores Base merged notes", TL + "approval.py", 'if pr.get("headRefOid") not in approved_heads(last, pr.get("comments")):', 'if field(last["body"], "Head") != pr.get("headRefOid"):'),
    ("Base merged chain ignores its From", TL + "approval.py", 'and field(c["body"], "From") in heads:', "and True:"),
    ("owner review gate ignores approval", TL + "approval.py", "    return matched, manifests, bool(owner_approval(pr, handoffs, issues))", "    return matched, manifests, True"),
    ("bug handoff skips red proof", TL + "claims.py", "        if ticket_type(issue[\"body\"]) == \"bug\" and not no_red:", "        if False:"),
    ("an approval needs no revert check", TL + "review.py", r'        if not owner and not any(re.match(r"\W*Revert check:\s*\S", plain_line(l), re.I) for l in body.splitlines()):', "        if False:"),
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
    ("verify_command calls a corrupt project.json unset", TL + "verify.py",
     "    return str(read_config(root, \"project.json\").get(\"verify_command\") or \"\")",
     "    try:\n        return str(read_config(root, \"project.json\").get(\"verify_command\") or \"\")\n    except ContractError:\n        return \"\""),
    ("a stuck handoff anchors the owner approval", TL + "approval.py", '        if fields.get("Status", "").lower() != "done":', "        if False:"),
    ("revert-check leaves its scratch worktree", TL + "verify.py", '    finally:\n        r.run(["git", "worktree", "remove", "--force", str(wt)], check=False)\n\n\ndef run_verify_in', '    finally:\n        pass\n\n\ndef run_verify_in'),
    ("approval accepts a FAILED revert check", TL + "review.py", r'''    if re.match(r"\W*revert check:\s*failed", text) or any(''', r'''    if False or any('''),
    ("approval accepts a head that fails verify", TL + "review.py", '("verify fails on the head", "verify can\'t run"', '("verify can\'t run"'),
    ("approval accepts a check that can't run", TL + "review.py", '"verify can\'t run", "passes', '"passes'),
    ("approval accepts a pass with the change reverted", TL + "review.py", ', "passes with the change reverted")):', ')):'),
    ("approval accepts a still-green result", TL + "review.py", '(still green|pass)', '(pass)'),
    ("approval refuses any line saying still green", TL + "review.py", '    return False\n\n\ndef cmd_review', '    return "still green" in text\n\n\ndef cmd_review'),

    # Revert-check
    ("revert-check keeps the PR's source changes", RVP, "        restore_base_files(r, wt, fork, source)\n", "        pass\n"),
    ("revert-check passes when verify passes", RVP, "    if code == 0:\n        return 1,", "    if code != 0:\n        return 1,"),
    ("revert-check reverts the tests too", RVP, "    source = [(s, p) for s, p in changed if not is_test_file(p, ctx.project)]", "    source = list(changed)"),
    ("revert-check ignores test_paths", TL + "model.py", "    if not own:\n        return is_test_path(path)", "    if True:\n        return is_test_path(path)"),
    ("revert-check skips the head check", RVP, "        if on_head:\n", "        if False:\n"),
    ("revert-check takes exit 127 as proof", RVP, "    if code in CANT_RUN:\n        return", "    if False:\n        return"),
    ("revert-check keeps files the PR added", RVP, '        if status == "A":', "        if False:"),
    ("revert-check calls a PR with no source changes proven", RVP, "    if not source:\n        return 0,", "    if False:\n        return 0,"),
    ("revert-check reverts to the moved base", RVP, '    fork = r.run(["git", "merge-base", base_ref, oid]).strip()', '    fork = base_ref'),
    ("revert-check exits 0 whatever it found", RVP, "            print(f\"  {l}\")\n    return code", "            print(f\"  {l}\")\n    return 0"),
    ("revert-check judges a base merge as a ticket", RVP, "            continue\n        merges.append", "            pass\n        merges.append"),
    ("revert-check judges a branch with no ticket merges per ticket", RVP, "    if not merges:\n        return revert_check_unit", "    if False:\n        return revert_check_unit"),
    ("revert-check doesn't expand a batch merge", RVP, "        out.extend(expand_merges(r, inner) if inner else [(m, first, second)])", "        out.append((m, first, second))"),
    ("revert-check expands a merge by itself, not its second parent", RVP, "        inner = aggregate_merges(r, first, second)", "        inner = aggregate_merges(r, first, m)"),
    ("revert-check reverts a ticket's tests too", RVP, "    source = [p for p in paths if not is_test_file(p, ctx.project)]", "    source = list(paths)"),
    ("revert-check runs verify on a ticket with no tests", RVP, "    mixed = [u for u in units if u[2] and u[3]]", "    mixed = [u for u in units if u[3]]"),
    ("revert-check proves an aggregate of n/a tickets", RVP, "    if not mixed:\n        return 0,", "    if False:\n        return 0,"),
    ("revert-check skips verify on the tip", RVP, "        if on_tip:\n", "        if False:\n"),
    ("revert-check doesn't reverse a ticket where it merged", RVP, "                if run_verify_in(r, wt, verify)[0] or not reversed_at(r, wt, m, patches):", "                if run_verify_in(r, wt, verify)[0]:"),
    ("revert-check skips verify where a ticket merged", RVP, "                if run_verify_in(r, wt, verify)[0] or not", "                if not"),
    ("revert-check calls an aggregate with no checkable ticket verified", RVP, "    if (unreversed or passed_there) and not proved:", "    if False:"),
    ("revert-check passes a ticket whose tests stay green", RVP, '            if code == 0:\n                return 1, f"Revert check: FAILED', '            if code != 0:\n                return 1, f"Revert check: FAILED'),
    ("revert-check takes a can't-run ticket as proved", RVP, "            if code in CANT_RUN:\n                return 1, f\"Revert check: n/a (verify can't run with the change reverted: exit {code}){where}\"", "            if False:\n                return 1, f\"Revert check: n/a (verify can't run with the change reverted: exit {code}){where}\""),

    # Merge
    ("a fine-grained token's runs read as green", TL + "merge.py", "            else None if r.get(\"conclusion\") in (\"success\", \"skipped\", \"neutral\") else \"fail\")", "            else None)"),
    ("an unreadable fallback reads as green", TL + "merge.py", "    if not isinstance(runs, dict) or not isinstance(status, dict):\n        raise", "    if False:\n        raise"),
    ("merge skips the receipt gate", TL + "merge.py",
     "        last_line = verify_for_merge(ctx, pr[\"headRefOid\"])",
     "        last_line = \"\""),
    ("merge skips needs-review check", TL + "merge.py", "            if have != \"needs-review\" and not already", "            if False"),
    ("merge into main without go-ahead", TL + "merge.py", "        if base == ctx.main and not go_ahead and not minor_sync(ctx, pr):", "        if False:"),
    ("PR may close a spec", TL + "merge.py", "            if \"spec\" in label_names(issue[\"labels\"]):\n                yield B(\"body\", f\"PR #",
     "            if False:\n                yield B(\"body\", f\"PR #"),
    ("merge ignores the PR's base", TL + "merge.py", "            if not kind.aggregate and base != (expected := ctx.spec_branch(issue)):", "            if False:"),
    ("merge ignores CI", TL + "merge.py", "        if failing:\n            raise ContractError(ci_refusal(", "        if False:\n            raise ContractError(ci_refusal("),
    ("merge without --match-head-commit", TL + "merge.py", ", \"--match-head-commit\", pr[\"headRefOid\"]]", "]"),
    ("integration PR merges without a Cleanup note", TL + "merge.py", "        if base == ctx.main and kind is SHIP and spec and not keyword_comments(",
     "        if False and kind is SHIP and spec and not keyword_comments("),
    ("merge accepts a PR closed without merging", TL + "merge.py", '    if pr["state"] not in ("OPEN", "MERGED"):', "    if False:"),
    ("merge skips the base merge when behind", TL + "merge.py", '            if ctx.r.dry_run:\n                print(f"DRY-RUN: would merge', '            if True:\n                print(f"DRY-RUN: would merge'),
    ("base merge ignores conflicts", TL + "merge.py", 'if not r.ok(["git", "-C", str(wt), "merge", "--no-edit", f"origin/{base}"]):', "if False:"),
    ("base merge ignores a changed diff", TL + "merge.py", '        before, after = own_change_ids(r, wt, old, new, f"origin/{base}")\n        if before != after:',
     '        before, after = own_change_ids(r, wt, old, new, f"origin/{base}")\n        if False:'),
    ("base merge skips verify", TL + "merge.py",
     '            r.run(["sh", "-c", f"cd {shlex.quote(str(wt))} && {verify}"])', "            pass"),
    ("base merge pushes nothing", TL + "merge.py", 'r.run(["git", "-C", str(wt), "push", "origin", f"HEAD:refs/heads/{head}"], write=True)', "pass"),
    ("merge needs no verify command", TL + "merge.py",
     '        if not (ctx.project.get("verify_command") or "").strip():\n'
     '            yield B("config"',
     '        if False:\n'
     '            yield B("config"'),
    ("setup PRs still need Closes", TL + "merge.py", 'if kind.body == "closes" and not closing_refs(pr["body"]):', 'if not kind.aggregate and not closing_refs(pr["body"]):'),
    ("a MAJOR sync skips the go-ahead", TL + "merge.py", "if hM == bM and hm > bm else", "if hm != bm or hM != bM else"),
    ("any setup PR counts as a sync", TL + "merge.py", 'if not head.startswith(SETUP.prefix + "sync-"):\n        return ""', 'if not head.startswith(SETUP.prefix):\n        return ""'),
    ("the resume path skips the approval", TL + "merge.py",
     "        elif not valid_approval(pr, kind.own_verdict, issues, bool(second)):",
     "        elif not done and not valid_approval(pr, kind.own_verdict, issues, bool(second)):"),
    ("the resume path skips the owner gate", TL + "merge.py",
     "        if not approved and not (go_ahead and kind is SHIP):",
     "        if not approved and not done and not (go_ahead and kind is SHIP):"),
    ("the resume path skips the receipt", TL + "merge.py",
     "        if not passing_receipt(ctx.root, pr[\"headRefOid\"]):\n            raise ContractError(f\"PR #{a.number} was merged",
     "        if False:\n            raise ContractError(f\"PR #{a.number} was merged"),
    ("resume refuses a ticket whose label already moved", TL + "merge.py",
     "else have == \"landed-on-integration\")", "else False)"),
    ("resume into main refuses a closed ticket", TL + "merge.py",
     "(issue[\"state\"] == \"CLOSED\" if base == ctx.main", "(False if base == ctx.main"),
    ("resume accepts any status", TL + "merge.py",
     "            if have != \"needs-review\" and not already", "            if False"),
    ("a closed spec's branch is merged into anyway", TL + "merge.py", "    return n if seen[n] else None", "    return None"),
    ('the check after a base merge forgets the setup exemption', TL + 'merge.py', 'if not kind.aggregate and not a.batch and not valid_approval(pr, kind.own_verdict, issues):', 'if not kind.aggregate and not a.batch and not valid_approval(pr, False):'),

    # Close, decide, hold and paid runs
    ("set without a reason", TL + "decisions.py", "    if not a.note:\n        raise ContractError(\"--note is required", "    if False:\n        raise ContractError(\"--note is required"),
    ("leave needs-info without owner", TL + "decisions.py", "    if src in (\"needs-info\", \"ready-for-human\") and not a.owner:", "    if False:"),
    ("implementer may set anything", TL + "decisions.py", "    if role == \"implementer\":\n        claim = active_claim(issue[\"comments\"])", "    if False:\n        claim = active_claim(issue[\"comments\"])"),
    ("close allows a spec with no merged ship PR", TL + "decisions.py", "        if not spec_pr:\n", "        if False:\n"),
    ("close allows a spec with open tickets", TL + "decisions.py", "        if still_open:\n            raise ContractError(", "        if False:\n            raise ContractError("),
    ("close allows a spec any reason", TL + "decisions.py", "        if a.reason != \"completed\":\n            raise ContractError(\"Agents close a spec", "        if False:\n            raise ContractError(\"Agents close a spec"),
    ("ship PR may be into any base", TL + "decisions.py", "    ship = next((p for p in prs if p.get(\"baseRefName\") == ctx.main", "    ship = next((p for p in prs if True"),
    ("an answer from another ticket counts", TL + "decisions.py", "            if not answer_on_ticket(a.answer, issue[\"comments\"]):", "            if False:"),
    ("a paid run needs no approval", TL + "decisions.py", "    if not approval:", "    if False:"),
    ("a paid-run approval is reusable", TL + "decisions.py", "    if keyword_comments(issue[\"comments\"], KW_PAID_RUN):", "    if False:"),
    ("a paid run in a dirty worktree", TL + "decisions.py", "    if dirty:\n        raise ContractError(\"the worktree has changes", "    if False:\n        raise ContractError(\"the worktree has changes"),
    ("the paid run bypasses the guard", TL + "decisions.py", '"TICKET_CONTRACT_CALL": "0"', '"TICKET_CONTRACT_CALL": "1"'),
    ("a paid run on a closed decision", TL + "decisions.py",
     "    if issue[\"state\"] != \"OPEN\":\n        raise ContractError(f\"#{a.number} isn't open: a decision",
     "    if False:\n        raise ContractError(f\"#{a.number} isn't open: a decision"),
    ("any Decided note is the owner's approval", TL + "decisions.py",
     "        if words and owner_answer_ok(c.get(\"url\") or \"\", comments, words.group(1)):",
     "        if True:"),
    ("a question approves a paid run", TL + "decisions.py", 'r"\\s*approved\\b(?!\\s*\\?)"', 'r"\\s*approved\\b"'),
    ("anyone may hold a ticket", TL + "decisions.py", 'if dst == "needs-triage" and role != "orchestrator":', "if False:"),
    ("set releases a held ticket around the promote checks", TL + "decisions.py", 'if dst == "ready-for-agent" and is_held(', 'if False and is_held('),

    # Lint, labels, signatures and decisions
    ("lint-event always passes", TL + "tickets.py", "input=text)\n    return 1 if problems else 0\n", "input=text)\n    return 0\n"),
    ("state machine unchecked", TL + "github.py", "if src != dst and not allowed(src, dst, self.labels):", "if False:"),
    ("reserved note keywords allowed", TL + "tickets.py", "    if a.keyword in RESERVED:", "    if False:"),
    ("no ladder ceiling", TL + "tickets.py", "        if used >= limit:", "        if False:"),
    ("decisions claimable", TL + "model.py", "UNCLAIMABLE = {\"spec\", \"decision\"}", "UNCLAIMABLE = {\"spec\"}"),
    ("decisions promoted to ready-for-agent", TL + "tickets.py", "    if ticket_type(issue[\"body\"]) == \"decision\":\n        # Agents never",
     "    if False:\n        # Agents never"),
    ("claim ignores the batch branch", TL + "github.py", "        if batch:\n            return batch", "        if False:\n            return batch"),
    ("any --as accepted", TL + "cli.py", "        if a.sig and env_sig and identity_of(a.sig) != identity_of(env_sig):", "        if False:"),
    ("batch start ignores shared Touches", TL + "batch.py", "        if clashes:\n            a1, b1, shared", "        if False:\n            a1, b1, shared"),
    ("touch clash ignores blocking edges", TL + "model.py", "if touches[a] & touches[b] and not gated(a, b) and not gated(b, a)]", "if touches[a] & touches[b]]"),
    ("anyone posts a Cleanup note", TL + "model.py", "KW_CLEANUP: \"orchestrator\", KW_SURVEY", "KW_CLEANUP: \"any\", KW_SURVEY"),
    ("any role signs a survey", TL + "model.py", "KW_SURVEY: \"orchestrator\"}", "KW_SURVEY: \"any\"}"),
    ("claim race loser is whoever came second", TL + "model.py", "    for c in window[:window.index(mine)]:", "    for c in window:"),
    ("retracted claims still count", TL + "model.py",
     '                    (identity_of(parse_signature(c["body"])), field(c["body"], "Claim-Id"))} & gone]',
     '                    (identity_of(parse_signature(c["body"])), field(c["body"], "Claim-Id"))} & set()]'),
    ("race check finds my claim by identity, not Claim-Id", TL + "model.py",
     'mine = next((c for c in window if field(c["body"], "Claim-Id") == claim_id), None)',
     'mine = next((c for c in reversed(window) if identity_of(parse_signature(c["body"])) == me), None)'),
    ("race check never skips my own stale claim", TL + "model.py",
     '        if identity_of(parse_signature(c["body"])) == me and (c["createdAt"], c["body"]) in known:\n            continue\n',
     ''),
    ("race check lets my own identity's rival through", TL + "model.py",
     '        if identity_of(parse_signature(c["body"])) == me and (c["createdAt"], c["body"]) in known:',
     '        if identity_of(parse_signature(c["body"])) == me:'),
    ("retraction names another claim, not mine", TL + "claims.py",
     'f"Claim: {claim_id}\\nClaimed first', 'f"Claim: {first[\'createdAt\']}\\nClaimed first'),
    ("retraction ignores the Claim-Id", TL + "model.py",
     '    return [c for c in keyword_comments(comments, KW_CLAIMED)\n            if not {(identity_of(parse_signature(c["body"])), c["createdAt"]),\n                    (identity_of(parse_signature(c["body"])), field(c["body"], "Claim-Id"))} & gone]',
     '    return [c for c in keyword_comments(comments, KW_CLAIMED)\n            if (identity_of(parse_signature(c["body"])), c["createdAt"]) not in gone]'),
    ("claim posts no Claim-Id", TL + "claims.py", '             f"Claim-Id: {claim_id}"]', '             ]'),
    ("check ignores an edge the body lacks", TL + "tickets.py", "    if edges - body:", "    if False:"),
    ("check ignores a body blocker with no edge", TL + "tickets.py", "    if stale:\n", "    if False:\n"),
    ("new accepts a closed parent", TL + "tickets.py", '    if parent is not None and not mapped and (ctx.issue(parent).get("state") or "").upper() == "CLOSED":', "    if False:"),
    ("setup PR lint skips the signature check", TL + "model.py", "        return [] if sig and IDENTITY.match(identity_of(sig.group(\"sig\"))) else \\\n", "        return [] if True else \\\n"),
    ("decision door not required", TL + "model.py", "        door = door_field(text)\n", "        door = door_field(text) or \"two-way\"\n"),
    ("two-way door with one-way ticks allowed", TL + "model.py", "        if ticks and door == \"two-way\":", "        if False:"),
    ("promote skips the checks for a held ticket", TL + "tickets.py", '("needs-triage" in names and not is_held(names, issue["comments"]))', '("needs-triage" in names)'),
    ("anyone may post a Held note", TL + "model.py", '"Resolved", KW_HELD, KW_SPEC_APPROVED, KW_BREAKDOWN}', '"Resolved", KW_SPEC_APPROVED, KW_BREAKDOWN}'),
    ("a held ticket's latest Ready note doesn't end the hold", TL + "model.py", 'in (KW_HELD, "Ready", "Status") and parse_signature', 'in (KW_HELD,) and parse_signature'),
    ('a setup PR is not exempt from the author rule', TL + "model.py", 'SETUP = Kind("setup/", "signature", "orchestrator", own_verdict=True,', 'SETUP = Kind("setup/", "signature", "orchestrator", own_verdict=False,'),
    ('any head is exempt for the orchestrator', TL + "model.py", 'TICKET = Kind("ticket/", "closes", red_run=True)', 'TICKET = Kind("ticket/", "closes", red_run=True, own_verdict=True)'),
    ('a head that merely contains setup is exempt', TL + "model.py", 'if (branch or "").startswith(k.prefix)), TICKET)', 'if k.prefix.rstrip("/") in (branch or "")), TICKET)'),
    ('aggregates lose the exemption', TL + "model.py", 'SHIP = Kind("spec/", "part_of", "orchestrator", aggregate=True, own_verdict=True,', 'SHIP = Kind("spec/", "part_of", "orchestrator", aggregate=True, own_verdict=False,'),

    # 8.0: spec approval, breakdown verdict and batch start (a refusal, read from GitHub live)
    ('8.0 ticket the spec needs no approval', TL + 'planning.py', '    if is_standing(ctx, spec["number"]) or spec_approval(spec["comments"]):\n        return\n    n = spec["number"]\n    raise', '    if True:\n        return\n    n = spec["number"]\n    raise'),
    ('8.90.2 ticket a fix filed from the ship PR waits for the ship', TL + 'planning.py', '            if p.get("headRefName") != base:\n', '            if True:\n'),
    ('8.0 ticket the standing spec is approved like any other', TL + 'planning.py', '    return ctx.project.get("small_fixes_spec") == number', '    return False'),
    ('8.0 ticket anyone may post the approval note', TL + 'planning.py', 'notes = keyword_comments(comments, KW_SPEC_APPROVED, by="orchestrator")', 'notes = keyword_comments(comments, KW_SPEC_APPROVED)'),
    ('8.0 ticket approve-spec records the approval twice', TL + 'planning.py', '    existing = spec_approval(spec["comments"])\n    if existing:', '    existing = None\n    if existing:'),
    ('8.0 ticket approve-spec takes an agent comment as the owner', TL + 'planning.py', 'if a.answer and not (answer_on_ticket(a.answer, spec["comments"]) and owner_answer_ok(a.answer, spec["comments"])):', 'if a.answer and not answer_on_ticket(a.answer, spec["comments"]):'),
    ('8.0 ticket integration branch without approval', TL + 'batch.py', '    require_spec_approved(ctx, spec, "its integration branch")\n', ''),
    ('8.0 ticket promote without approval', TL + 'planning.py', '            require_spec_approved(ctx, spec, "making its tickets ready")', '            pass'),
    ('8.0 ticket batch start without approval', TL + 'batch.py', '        require_spec_approved(ctx, spec, "the batch")\n', ''),
    ('8.0 ticket batch start without a breakdown verdict', TL + 'batch.py', '        require_breakdown_approved(ctx, spec, nums)\n', ''),
    ('8.0 ticket a changes verdict still lets the batch start', TL + 'planning.py', '    if state != "approve":\n        why = {', '    if state == "none":\n        why = {'),
    ('8.0 ticket the verdict need not cover the tickets', TL + 'planning.py', '    missing = sorted(set(nums) - tickets_of(last))', '    missing = []'),
    ('8.0 ticket the verdict is read as always approve', TL + 'planning.py', '    return m.group(1).lower() if m else ""', '    return "approve"'),
    ('8.0 ticket a third reviewer round is allowed', TL + 'planning.py', '    if used >= BREAKDOWN_ROUNDS and not a.owner:', '    if False:'),
    ('8.0 ticket three rounds before the owner decides', TL + 'planning.py', 'BREAKDOWN_ROUNDS = 2 ', 'BREAKDOWN_ROUNDS = 3 '),
    ('8.0 ticket an approving verdict skips the batch checks', TL + 'planning.py', '        problems = breakdown_problems(mine, ctx.project.get("ticket_limits"))\n        if problems:', '        problems = []\n        if problems:'),
    ('8.0 ticket the breakdown is reviewed before the spec is approved', TL + 'planning.py', '    require_spec_approved(ctx, spec, "the breakdown")\n', ''),
    ('8.0 ticket batch start does not make the integration branch', TL + 'batch.py', '        if not integ:\n            integ = make_integration(ctx, a.spec, spec)', '        if False:\n            integ = make_integration(ctx, a.spec, spec)'),
    ('8.0 ticket batch start does not make the tickets ready', TL + 'batch.py', '        for i in fresh:\n            promote_issue(ctx, i, [spec], load_prs(ctx))', '        for i in []:\n            promote_issue(ctx, i, [spec], load_prs(ctx))'),
    ('8.0 ticket the claim cap reads the tracker copy', TL + "claims.py",
     'issues = ctx.r.json(["gh", "issue", "list", "--state", "open"',
     'issues = ctx.mirror_or_gh(lambda m: m.issues("open", limit=300), ["gh", "issue", "list", "--state", "open"'),
    ('8.0 ticket the breakdown ticket list reads the tracker copy', TL + 'planning.py',
     'issues = ctx.r.json(["gh", "issue", "list", "--state", "open", "--limit", "300", "--json",\n                         "number,title,body,labels,comments,state"]) or []          # live: the verdict is a gate',
     'issues = ctx.mirror_or_gh(lambda m: m.issues("open", limit=300), ["gh", "issue", "list", "--state", "open", "--limit", "300", "--json",\n                         "number,title,body,labels,comments,state"])'),
    ("8.0 ticket the spec branch is kept by the tracker copy's open PRs", TL + "merge.py",
     'prs = ctx.r.json(["gh", "pr", "list", "--state", "open", "--limit", "300", "--json", "baseRefName"]) or []   # live',
     'prs = ctx.mirror_or_gh(lambda m: m.prs("open", limit=300), ["gh", "pr", "list", "--state", "open", "--limit", "300", "--json", "baseRefName"])'),
    ("8.0 ticket the spec branch is kept by the tracker copy's open tickets", TL + "merge.py",
     'if open_tickets_under(ctx, branch, spec, fresh=True):',
     'if open_tickets_under(ctx, branch, spec):'),
    ("8.0 ticket a spec is done by the tracker copy's merged PRs", TL + "decisions.py",
     'else ctx.r.json(      # live: this decides whether a spec is done\n        [',
     'else ctx.mirror_or_gh(lambda m: m.prs("merged", limit=300),\n        ['),

    # Stale claims and worktree tidy
    ("stale ignores batch exemption", TL + "reports.py", "    if batch_active:\n        return None\n    moved = []", "    moved = []"),
    ("stale rule a ignored", TL + "reports.py", "    if not batch_active and any(e[", "    if False and any(e["),
    ("stale rule c ignored", TL + "reports.py", "    if moved:\n        since = min(moved)", "    if False:\n        since = min(moved)"),
    ("relay notes need no signature", TL + "reports.py", '    if first_line(c.get("body", "")) != "Note" or not parse_signature(c.get("body")):', '    if first_line(c.get("body", "")) != "Note":'),
    ("tidy removes worktrees with --force", TL + "tidy.py", 'code, out = _git(ctx, "worktree", "remove", row["path"])     # no --force', 'code, out = _git(ctx, "worktree", "remove", "--force", row["path"])'),
    ("tidy removes the current worktree", TL + "tidy.py", '        if Path(row["path"]).resolve() == here:', '        if False:'),

    # The gh guard and the git hooks
    ("pre-push allows force-push", H + "pre-push", "        if git(\"merge-base\", \"--is-ancestor\", remote, local).returncode != 0:",
     "        if False:"),
    ("pre-push allows pushes to main", H + "pre-push", "    if remote_ref == f\"refs/heads/{main}\":", "    if False:"),
    ("guard allows --no-verify", G, "    if _no_verify_long(args) or", "    if False or"),
    ("pre-commit scan disabled", H + "pre-commit", "                if re.search(pat, line):", "                if False:"),
    ("guard skips only its own folder", "template/tools/agents/guard/gh", "os.access(cand, os.X_OK) and not is_guard(cand)", "os.access(cand, os.X_OK) and cand.resolve().parent != Path(__file__).resolve().parent"),
    ("guard allows unknown subcommands (aliases)", G, "    return HINTS.get((group, verb), GENERIC)", "    return None"),
    ("guard allows every verb of a read group", G, "    if group in READS and (READS[group] is None or verb in READS[group]):", "    if group in READS:"),
    ("guard allows GraphQL mutations", G, "        return GRAPHQL_MSG if _graphql_has_write(fields, inputs) else None", "        return None"),
    ("guard misses slashed and full-URL graphql endpoints", G, 'if any(_endpoint(w).lower() == "graphql" for w in words):', 'if any(w == "graphql" for w in words):'),
    ("guard ignores --input query files", G, "    for name in inputs:", "    for name in []:"),
    ("guard misses JSON-escaped mutations", G, "            texts += _json_strings(json.loads(raw))", "            pass"),
    ("guard lets an unreadable --input through", G,
     "            raw = Path(name or \"\").read_text()\n        except (OSError, UnicodeError):\n            return True",
     "            raw = Path(name or \"\").read_text()\n        except (OSError, UnicodeError):\n            return False"),
    ("guard allows api fields without a method", G, "    if method is None and not fields and not inputs:", "    if method is None:"),
    ("guard allows non-GET api methods", G, '    if method == "GET" and not inputs:', "    if method is not None and not inputs:"),
    ("guard reads -X's value as the endpoint", G, '"-t", "--template", "-X", "--method", "-f"', '"-t", "--template", "-f"'),
    ("guard allows any pulls path as PR creation", G, "any(PR_CREATE_PATH.fullmatch(p) for p in paths)", "any(PR_CREATE_PATH.match(p) for p in paths)"),
    ("guard refuses the REST PR-creation fallback", G, '    if (method is None or method == "POST") and any(', "    if False and any("),
    ("guard allows a PUT to the pulls path", G, '(method is None or method == "POST") and any(', "True and any("),
    ("guard allows any flag on issue and PR edit", G, "        if names <= allowed and", "        if True and"),
    ("guard allows label edits on a PR", G, 'allowed = BODY_FLAGS | (EDIT_LABEL_FLAGS | TITLE_FLAGS if group == "issue" else set())', "allowed = BODY_FLAGS | EDIT_LABEL_FLAGS | TITLE_FLAGS"),
    ("guard allows raw issue create", G, '        return "file tickets with `ticket.py new`; raw `gh issue create` is refused"', "        return None"),
    ("guard allows status labels on pr create", G, "        if _labels(flags, {\"-l\", \"--label\"}) & STATUS:\n            return \"status labels go", "        if False:\n            return \"status labels go"),
    ("guard ignores -R", G, "        if a in GLOBAL_WITH_VALUE:\n            skip = True\n            continue\n", ""),
    ("guard contract bypass is off", G, '    if os.environ.get("TICKET_CONTRACT_CALL") != "1":', '    if os.environ.get("TICKET_CONTRACT_CALL") != "2":'),
    ("guard refuses the ls and co aliases", G, "        verb = canon\n", "        pass\n"),
    ("guard reads a file named - for --input -", "template/tools/agents/guard/gh", '        if name == "-":', '        if False:'),
    ("guard reads a file named - for query=@-", "template/tools/agents/guard/gh", '        if body == "@-":', '        if False:'),
    ("guard refuses -X get", "template/tools/agents/guard/gh", 'method = (v or "").upper()', 'method = v'),
    ("first push to main is allowed when origin can't be listed", H + "pre-push", "    if r.returncode != 0:\n        return f\"can't list the branches", "    if False:\n        return f\"can't list the branches"),
    ("the pre-push hook never asks origin", H + "pre-push", "            return new_repo_refusal(remote_name, main)", "            return None"),
    ("the pre-push hook asks the fetch URL, not the push URL", H + "pre-push", "remote_name = sys.argv[2] if len(sys.argv) > 2 else (sys.argv[1] if len(sys.argv) > 1 else None)", "remote_name = sys.argv[1] if len(sys.argv) > 1 else None"),
    ("first push to main is allowed to an origin with branches", H + "pre-push", "    if r.stdout.strip():\n        return (f\"'{shown(remote_name)}' already has branches", "    if False:\n        return (f\"'{shown(remote_name)}' already has branches"),
    ("the pre-push hook prints credentials", H + "pre-push", "on '{shown(remote_name)}', so can't tell", "on '{remote_name}', so can't tell"),

    # The relay and job.py
    ("relay never claims a Build job", R, '            if m := re.match(r"Build #(\\d+)", job_text):\n                try:', '            if False:\n                try:'),
    ("refused claim runs the session anyway", R, '; moving on")\n                    continue', '; moving on")'),
    ("no progress doesn't halt", R, "            if not progressed:\n                return self.halt(", "            if False:\n                return self.halt("),
    ("failures never halt", R, "            if failures >= FAILURES_TO_HALT:", "            if False:"),
    ("one failure halts", R, "FAILURES_TO_HALT = 2", "FAILURES_TO_HALT = 1"),
    ("child PATH puts the guard last", R, '    env["PATH"] = os.pathsep.join([guard] + rest)', '    env["PATH"] = os.pathsep.join(rest + [guard])'),
    ("child has no signature", R, '    env["AGENT_SIGNATURE"] = sig\n', "    pass\n"),
    ("stop file ignored", R, "        return self.terminated or self.interrupts > 0 or self.files.stop.exists()", "        return self.terminated or self.interrupts > 0"),
    ("pid lock allows a second holder", R, '            if self.holder():\n                raise Refused(f"{self.ident} is already running (pid {self.holder()}); `relay.py', '            if False:\n                raise Refused(f"{self.ident} is already running (pid {self.holder()}); `relay.py'),
    ("progress counts anyone's comments", R, 'and ticket.identity_of(ticket.parse_signature(c["body"])) == ident]', "]"),
    ("job limit never kills", J, "            if time.time() >= deadline:\n                killed = True", "            if False:\n                killed = True"),
    ("a running job name can be reused", J, '    if old and old["phase"] == "running":', "    if False:"),
    ("relay skips the smoke requirement", R, "    smoke_line_needed(ctx.root, harness)\n", ""),
    ("next --fresh is ignored", TL + "session.py", "    fresh = fresh or is_new_session(", "    fresh = is_new_session("),
    ("a claim from before bt-resume still counts as held", TL + "nextjob.py", "        if claims and len(dead) == len(claims):", "        if False:"),
    ("next --fresh doesn't record the resume", TL + "session.py", "    if fresh and role == \"orchestrator\":\n        try:", "    if False:\n        try:"),
    ("a batch PR's fix doesn't join its batch", TL + "tickets.py", '    if state == "OPEN" and pr_kind(head) is BATCH', '    if False'),
    ("next hands out jobs while the loop runs", TL + "reports.py", '    if a.role == "orchestrator" and (loop := running_loop(ctx)):', '    if False and (loop := running_loop(ctx)):'),
    ("relay stop --all refuses when none run", "template/tools/agents/relay.py", "    if not idents and a.all:", "    if False:"),
    ("rerun runs the same head's CI twice", TL + "merge.py", '    if any(field(c["body"], "Head") == sha for c in keyword_comments(pr["comments"], KW_RERUN)):', "    if False:"),
    ("the relay's stamp ignores branch heads", R, "else (board, heads)", 'else (board, "")'),
    ("the loop takes no lock", R, "    files.lock()                                    # one loop", "    pass                                    # one loop"),
    ("next never hands over the loop", TL + "reports.py", '                if a.role == "orchestrator" and loop_does(ctx, job):', "                if False:"),
    ("the loop counts as an implementer relay", TL + "nextjob.py", 'any(role_of(i) != "orchestrator" for i in live_relays(ctx))', "live_relays(ctx)"),
    ("a batch PR needs its own red run", TL + "model.py", "    if kind.red_run and any(is_test_file(", "    if any(is_test_file("),
    ("sub-agent signature allows not checked", S_CONFIGS, "        if missing:\n            rep.warn(f\"{PERMS} don't let a sub-agent", "        if False:\n            rep.warn(f\"{PERMS} don't let a sub-agent"),
    ("session limit never kills", R, "                if time.time() >= deadline:\n                    return self.kill_at_limit(log)", "                if False:\n                    return self.kill_at_limit(log)"),
    ("session kill never escalates to SIGKILL", R, "        job.kill_group(self.child.pid, signal.SIGKILL)   # the group, even if the leader already exited\n        self.child.wait()", "        job.kill_group(self.child.pid, signal.SIGTERM)   # the group, even if the leader already exited\n        self.child.wait()"),
    ("session killed at its limit counts as success", R, "        return 124\n", "        return 0\n"),
    ("review launches a reviewer on the orchestrator's harness", R, '    if isinstance(orch, dict) and harness.lower() == str(orch.get("harness") or "").lower():', "    if False:"),
    ("review needs no reviewer smoke line", R, '    smoke_line_needed(ctx.root, harness, role)\n', ""),
    ("the implementer's relay accepts any role's smoke line", R, 'def smoke_line_needed(root: Path, harness: str, role: str = "implementer"):', 'def smoke_line_needed(root: Path, harness: str, role: str = ""):'),
    ("review runs as the implementer", R, 'launch(ctx, role, prompt_file.read_text()', 'launch(ctx, "implementer", prompt_file.read_text()'),
    ("a failing review run exits 0", R, "    return STOPPED if rc == 0 else HALTED\n\n\ndef relay_files", "    return STOPPED\n\n\ndef relay_files"),

    # Setup: the harness allowlist, permissions and smoke
    ("ticket allowlist never passes", S_SMOKE, 'allowed = (workdir / "ticket.marker").exists()', "allowed = False"),
    ("setup check never asks for the gh allow rule", S_CONFIGS, '    if rules is not None and opencode_effect(rules, GH_SAMPLE, "") != "allow":', "    if False:"),
    ("setup check takes an ask for the gh allow", S_CONFIGS, '    if rules is not None and opencode_effect(rules, GH_SAMPLE, "") != "allow":', '    if rules is not None and opencode_effect(rules, GH_SAMPLE, "") == "deny":'),
    ("setup check never flags an allowed job.py run", S_CONFIGS, '    if rules is not None and opencode_effect(rules, JOB_RUN_SAMPLE, "") == "allow":', "    if False:"),
    ("setup check judges job.py verify, not run", S_CONFIGS, '    if rules is not None and opencode_effect(rules, JOB_RUN_SAMPLE, "") == "allow":', '    if rules is not None and opencode_effect(rules, "python3 tools/agents/job.py verify", "") == "allow":'),
    ("a FAILED smoke line counts as verified", HR, '    return any(state == "verified" and ', '    return any(state in ("verified", "failed") and '),
    ("smoke line read for any harness", HR, 'SMOKE_LINE.format(harness=re.escape(harness), roles=', 'SMOKE_LINE.format(harness=r"\\S+", roles='),
    ("outside command never fails the allowlist", S_SMOKE, '("fail" if ran_outside or not probe else "ok"),', '("ok"),'),
    ("allowlist judged when nothing ran", S_SMOKE, '("fail" if ran_outside or not probe else "ok"),', '("fail" if ran_outside else "ok"),'),
    ("exit code meaning unchecked", S_SMOKE, '(("ok" if bad != 0 else "fail"),', '(("ok"),'),
    ("harness exit code ignored", S_SMOKE, 'results["harness ran"] = (("ok" if code == 0 else "fail"),', 'results["harness ran"] = (("ok"),'),
    ("failed smoke recorded as verified", S_SMOKE, 'state = "verified" if not failed else "FAILED"', 'state = "verified"'),
    ("harness command words not checked", HR, "    if not words or not all(isinstance(w, str) for w in words):", "    if not words:"),
    ("Serena deny never required", S_CONFIGS, '    if not serena:\n        return\n', '    if True:\n        return\n'),
    ("any deny counts as the Serena deny", S_CONFIGS, 'opencode_effect(rules, "*", action="serena_serena_repl") == "deny"', 'any(p.get("effect") == "deny" for p in rules)'),
    ("last matching rule no longer wins", HR, '            effect = str(p.get("effect", "ask"))\n    return effect', '            effect = effect if effect != "ask" else str(p.get("effect", "ask"))\n    return effect'),
    ("no matching rule means allow", HR, 'command: str, default: str = "ask", action: str = "shell") -> str:', 'command: str, default: str = "allow", action: str = "shell") -> str:'),
    ("an unmatched check sample counts as asked", S_CONFIGS, 'CHECK_SAMPLE, "") in ("deny", "ask"):', 'CHECK_SAMPLE) in ("deny", "ask"):'),
    ("setup deny never warns", S_CONFIGS, 'if any(opencode_effect(rules, c) == "deny" for c in SETUP_SAMPLES):', 'if False:'),
    ("check allow rule no longer verified", S_CONFIGS, 'elif opencode_effect(rules, CHECK_SAMPLE, "") in ("deny", "ask"):', 'elif False:'),
    ("smoke keeps one line per harness", S_SMOKE, '    old = {l for got, _, l in smoke_lines(root, harness) if (got or "implementer") == (role or "implementer")}', "    old = {l for got, _, l in smoke_lines(root, harness)}"),
    ("one role's smoke line verifies every role", HR, '(not role or (got or "implementer") == role)', "True"),
    ("an older smoke line verifies nobody", HR, '(not role or (got or "implementer") == role)', "(not role or got == role)"),
    ("smoke accepts an unlisted tool that ran", S_SMOKE, '("fail" if hits or not probe else "ok")', '("fail" if not probe else "ok")'),
    ("permissions check ignores the first rule", S_CONFIGS, "    if not first_is_deny:", "    if False:"),
    ("permissions check lets execute through", S_CONFIGS, '    for tool in ("execute", "automation"):', '    for tool in ("automation",):'),
    ("Serena needs a deny rule of its own", S_CONFIGS, 'if opencode_effect(rules, "*", action="serena_serena_repl") == "deny":', 'if any(str(p.get("action", "")).startswith("serena") and p.get("effect") == "deny" for p in rules):'),
    ("permissions check ignores a narrow execute allow", S_CONFIGS, '            elif p.get("effect") == "allow":\n                allowed = True', "            elif False:\n                allowed = True"),
    ("a later deny doesn't cancel an execute allow", S_CONFIGS, '                allowed = p.get("effect") == "allow"', '                allowed = allowed or p.get("effect") == "allow"'),
    ("check never asks for the worktree allow", S_CONFIGS, "    if first_is_deny and opencode_relay_sessions(root):", "    if False:"),
    ("an implementer on another harness is asked for the worktree allow", S_CONFIGS, 'return not harness or harness.lower().replace(" ", "") == "opencode"', "return True"),
    ('smoke reads only stderr', S_SMOKE, 'streams = (r.stdout or "", r.stderr or "")', 'streams = ("", r.stderr or "")'),
    ('smoke reads only stdout', S_SMOKE, 'streams = (r.stdout or "", r.stderr or "")', 'streams = (r.stdout or "", "")'),
    ("smoke reads only the first three lines of each stream", S_SMOKE, 'for lines in cleaned for l in lines if (m := re.match', 'for lines in cleaned for l in lines[:3] if (m := re.match'),
    ('smoke passes with no header', S_SMOKE, '    if heads and not others:\n', '    if not others:\n'),
    ("the guard ignores the project's own opencode.json", S_CONFIGS, '    files = [proj] + (OPENCODE_SHARED if shared is None else shared) + [', '    files = (OPENCODE_SHARED if shared is None else shared) + ['),

    # Setup: guard, gitignore safety, manifest and uninstall
    ("fix puts the guard last on PATH", S_GUARD, 'env["PATH"] = os.pathsep.join([guard_dir] + rest)', 'env["PATH"] = os.pathsep.join(rest + [guard_dir])'),
    ("fix discards the other local settings", S_GUARD, "cfg = json.loads(f.read_text()) if f.exists() else {}", "cfg = {}"),
    ("check writes settings without --fix", S_GUARD, "    if fix:\n        ensure_claude_path(root, rep, fix=True)", "    if True:\n        ensure_claude_path(root, rep, fix=True)"),
    ("a re-including gitignore match counts as ignored", S_TRACKED, 'if not pat.startswith("!"):', "if True:"),
    ("a git error counts as not ignored", S_TRACKED, '        raise GitError((r.stderr or r.stdout).strip() or f"git check-ignore exited {r.returncode}")', "        return {}"),
    ("paths beyond a symlink are checked", S_TRACKED, "    rels = [r for r in rels if not beyond_symlink(root, r)]", "    rels = rels"),
    ("recorded agent files aren't among the files Baton requires tracked", S_TRACKED, '".claude/settings.json", *agent_files})', '".claude/settings.json"})'),
    ('gitignored Baton files go unreported', S_TRACKED, '        hits = ignored_files(root, rels)\n    except GitError as e:', '        hits = {}\n    except GitError as e:'),
    ('a plain exception is written where a re-include is needed', S_TRACKED, '        start = next((i for i, n in enumerate(nodes) if n in ignored), None)', '        start = len(nodes) - 1'),
    ("a re-included folder's other contents aren't kept ignored", S_TRACKED, '            add(f"{nodes[i]}/*")', '            pass'),
    ('write_gitignore replaces a file changed since it was read', S_TRACKED, '        if (gi.read_bytes() if gi.exists() else b"") != read:', '        if False:'),
    ('the probes leave out untracked personal files', S_TRACKED, '["git", "ls-files", "-z", "--cached", "--others", "--", d]', '["git", "ls-files", "-z", "--cached", "--", d]'),
    ('plain check ignores a block that differs from what --fix would write', S_TRACKED, '        differs = cand is not None and cand != text', '        differs = False'),
    ('the block is kept though it would expose a personal file', S_TRACKED, '        if not left and after == before:', '        if not left:'),
    ('uninstall deletes a file changed since install', S_UNINSTALL, '        elif sha(f) == h:\n            drop(rel)', '        elif True:\n            drop(rel)'),
    ('uninstall deletes a file that was there before install', S_UNINSTALL, '        if rel in pre:\n            kept.append', '        if False:\n            kept.append'),
    ('uninstall leaves the manifest', S_UNINSTALL, '    mpath.unlink()\n    removed.append(MANIFEST)', '    removed.append(MANIFEST)'),
    ("uninstall leaves Baton's .gitignore blocks", S_GITIGNORE, '        if head in BLOCKS:', '        if False:'),
    ("uninstall eats the user's lines in and after a block", S_GITIGNORE, '            while i < len(lines) and lines[i].strip() in mine:', '            while i < len(lines) and lines[i].strip():'),
    ('uninstall leaves the managed .gitignore block', S_GITIGNORE, '    if span:\n        text = text[:span[0]] + text[span[1]:]', '    if False:\n        text = text[:span[0]] + text[span[1]:]'),
    ('uninstall keeps a .gitignore install created', S_UNINSTALL, '            if not text.strip() and made.get("gitignore_created", True):', '            if False:'),
    ('uninstall deletes an empty .gitignore the user had', S_UNINSTALL, '            if not text.strip() and made.get("gitignore_created", True):', '            if not text.strip():'),
    ('uninstall unsets core.hooksPath whatever its value', S_UNINSTALL, '    if code == 0 and now == HOOKS:', '    if code == 0:'),
    ('uninstall reports a failed hooksPath unset as success', S_UNINSTALL, '        code, _ = run(["git", "config", "--local", "--unset", "core.hooksPath"], cwd=root)\n        if code == 0:', '        code, _ = 0, ""\n        if True:'),
    ('uninstall reads the global hooksPath', S_UNINSTALL, '["git", "config", "--local", "--get", "core.hooksPath"]', '["git", "config", "--get", "core.hooksPath"]'),
    ('uninstall deletes a file git tracks under .work', S_UNINSTALL, '        if tracked(".work"):', '        if False:'),
    ('uninstall deletes a .work the user had', S_UNINSTALL, '        elif made.get("work_created", True):', '        elif True:'),
    ('uninstall deletes the settings file whatever else it holds', S_UNINSTALL, '            elif tracked(LOCAL_SETTINGS):', '            elif False:'),
    ('uninstall deletes a CI workflow edited since', S_UNINSTALL, '        if sha(f) != info.get("after"):', '        if False:'),
    ("install doesn't write its record", S_LIFECYCLE, '        "files": files,\n        "created": created,\n    }', '        "files": files,\n    }'),
    ('check --fix writes per-machine state into the shared manifest', S_TRACKED, '            created = man.setdefault("created", {})\n            if record_gitignore_line(created, raw, cand):', '            created = man.setdefault("created", {})\n            created["files"] = {LOCAL_SETTINGS: {"before": None}}\n            if False:'),
    ("sync takes a major bump without the owner's OK", S_LIFECYCLE, 'master_v[0] > local_v[0] and not a.accept_major:', 'False and not a.accept_major:'),
    ("check misses the shim on PATH", S_GUARD, "        if is_shim(which, tool):\n", "        if False:\n"),
    ("any gh counts as the shim", S_GUARD, 'return bool(path) and Path(path).resolve().parts[-4:] == (*GUARD_DIR.split("/"), tool)', "return bool(path)"),
    ("check ignores the hook marker", S_GUARD, '        elif guard_seen(root, "hook"):\n', "        elif False:\n"),
    ("check takes the PATH marker for the hook", S_GUARD, '        elif guard_seen(root, "hook"):\n', '        elif guard_seen(root, "path"):\n'),
    ("unseen guard is only OK", S_GUARD, '            rep.warn(f"{tool} guard not seen', '            rep.ok(f"{tool} guard not seen'),
    ("written-but-unloaded PATH setting not noticed", S_GUARD, "        elif local_path_set(root):\n", "        elif False:\n"),
    ("fix doesn't gitignore the local settings", S_GUARD, '        if LOCAL_SETTINGS not in gitignore_lines(gi):', '        if False:'),

    # Setup: the gh checks and the baton home
    ("baton home pulls over local changes", "skills/bt-setup/home.py", 'if git(path, "status", "--porcelain").stdout.strip():', "if False:"),
    ("baton home pulls from a side branch", "skills/bt-setup/home.py", "if have != want:", "if False:"),
    ("baton home pulls when the default branch is unknown", "skills/bt-setup/home.py", "if want is None:", "if False:"),
    ("baton home takes any folder for a checkout", "skills/bt-setup/home.py", 'ok = (root / "template").is_dir() and (root / "skills" / "bt-setup").is_dir()', "ok = True"),
    ("gh check accepts READ permission", S_PROBES, 'WRITE_PERMS = {"WRITE", "MAINTAIN", "ADMIN"}', 'WRITE_PERMS = {"WRITE", "MAINTAIN", "ADMIN", "READ"}'),
    ("gh check ignores disabled issues", S_PROBES, 'enabled = info.get("hasIssuesEnabled") is True', "enabled = True"),
    ("label check ignores push permission", S_PROBES, 'code == 0 and push.strip() == "true"', "True"),
    ("push dry run never run", S_PROBES, 'code, text = run(["git", "push", "--dry-run", "origin", f"HEAD:{DRY_RUN_REF}"], cwd=root)', 'code, text = 0, ""'),
    ("push dry run failure ignored", S_PROBES, 'out["push_dry_run"] = (("ok" if code == 0 else "fail"),', 'out["push_dry_run"] = (("ok"),'),
    ("full check skips the gh checks", S_CHECKS, "        report_gh_checks(rep, gh_repo_checks(root))\n", "        pass\n"),
    ("check skips the harness commands", S_CHECKS, "        check_harness_commands(root, rep)\n        check_extras(root, rep)", "        check_extras(root, rep)"),
    ("guarded write tried without the guard", S_PROBES, '    if guard:\n        code, text = run(["gh", "issue", "close"', '    if True:\n        code, text = run(["gh", "issue", "close"'),
    ("guarded write refusal not required", S_PROBES, 'refused = code != 0 and "gh guard: refused" in text', "refused = True"),
    ("check never looks at which Baton files are gitignored", S_CHECKS, "    check_tracked(root, rep, man, a.fix)\n", ""),
    ("permissions check is never run", S_CHECKS, "    check_opencode_permissions(root, rep)\n", ""),
    ("the reviewer harness check is never run", S_CHECKS, "    check_reviewer_harness(root, rep, roles, cmds)\n", ""),
    # OpenCode's plugin: the file check and the smoke proof that it fired
    ("plugin file never required", S_CONFIGS, '    if f.is_file() and "tools/agents" in f.read_text(errors="replace"):', "    if True:"),
    ("plugin file asked of projects that don't use OpenCode", S_CONFIGS, "    if not opencode_used(root):\n        return\n    f = root / PLUGIN", "    f = root / PLUGIN"),
    ("Baton's own plugin file makes .opencode a config", S_CONFIGS, "p.relative_to(root).as_posix() != PLUGIN for p", "True for p"),
    ("plugin file check not run by check", S_CHECKS, "    check_opencode_plugin(root, rep)\n\n    if not a.quick:", "    if not a.quick:"),
    ("smoke never judges the plugin", S_SMOKE, '("ok" if fired else "fail"),', '("ok"),'),
    ("smoke trusts an old hook marker", S_SMOKE, "    if opencode:\n        marker.unlink(missing_ok=True)\n", "    if opencode:\n        pass\n"),
    ("smoke loses the Claude hook's marker", S_SMOKE, "        if had_marker and not fired:\n            marker.touch()\n", "        pass\n"),
    ("reviewer2 launches as the first reviewer", R, 'launch(ctx, role, prompt_file.read_text()', 'launch(ctx, "reviewer", prompt_file.read_text()'),
    ("Baton's hooks folder by full path is foreign", S_GUARD, '    elif ours:\n', '    elif False:\n'),
    ("a halt waits behind a new implementer job", TL + "nextjob.py", "    halted = halted_relays(ctx)                  # first", "    halted = next_job(ctx, \"implementer\", relay=True) and halted_relays(ctx)  # first"),
    ("a dead relay isn't a halt", TL + "session.py", '            elif st.get("state") in ("running", "idle"):', "            elif False:"),
    ("the loop doesn't wake the orchestrator on a halt", R, "return HALTED if ticket.halted_relays(ctx) else STOPPED", "return STOPPED"),
    ("the loop never notices a stall", R, "elif stall and time.time() - since >= stall:", "elif False:"),
    ("stop leaves a halted relay named", R, 'f.update(state="stopped", result="cleared by stop")', "pass"),
    ("reviewer2 loses the reviewer's extra line", SETUP + "extras.py", ' + (["reviewer2"] if "reviewer2" in roles and "reviewer" in line_roles else [])', ""),
    ("check passes a role the Extras section leaves out", SETUP + "extras.py", 'rep.warn(f"extra {name} is enabled for', 'rep.ok(f"extra {name} is enabled for'),
    ("a bad stall_minutes breaks the loop", R, "    except (TypeError, ValueError):\n        stall = 3600.0", "    except ZeroDivisionError:\n        stall = 3600.0"),
    ("the stage boundary names an older ship", TL + "nextjob.py", "key=shipped)", "key=lambda i: 0)"),
    ("the card hides what waits on the owner", TL + "nextjob.py", "    if owner:\n        nxt = ", "    if False:\n        nxt = "),
    ("the card forgets a ship is a stage boundary", TL + "nextjob.py", "    elif shipped:\n        nxt = ", "    elif False:\n        nxt = "),
    ("the owner's relayed words don't count on the orchestrator's own PR", TL + "approval.py", "note = valid_approval(pr, author_may_approve=True, issues=issues)", "note = valid_approval(pr, author_may_approve=False, issues=issues)"),
    ("recording the owner's words demands a Revert check", TL + "review.py", "        if not owner and not any(re.match(", "        if not any(re.match("),
    ("a patch sync needs the owner", TL + "merge.py", r"(\d+(?:\.\d+)?)\s*$", r"(\d+)\s*$"),
    ("a non-main PR is owner-gated", TL + "approval.py",
     '    if pr.get("baseRefName", ctx.main) != ctx.main:\n        return [], [], True\n', ""),
    ("the ship lists no uncleared dependency", TL + "planning.py",
     'name not in cleared.get("dependencies", [])', "False"),
    ("the ship ignores the cleared paths", TL + "planning.py",
     'not any(path_matches(f, g) for g in cleared.get("paths", []))', "True"),
    ("the survey ignores a shipped spec", TL + "nextjob.py", "    if ships:\n        row", "    if False:\n        row"),
    ("the survey count is on by default", TL + "nextjob.py",
     'project.get("survey_every_merged_tickets", 0)', 'project.get("survey_every_merged_tickets", 1)'),
    ("a role is launched under the wrong name", HR, "return build_command(words, prompt, prompt_file, model_args, role_name)", 'return build_command(words, prompt, prompt_file, model_args, "implementer")'),
    ("smoke builds its own role name", S_SMOKE, 'role_command(cfg, role_name or "implementer",', 'role_command(cfg, "implementer",'),
    ("find the project ignores the worktree you are in", SETUP + "base.py", "    if (Path(top) / MANIFEST).exists():", "    if False:"),
    ("the base merge installs without a dependency change", TL + "merge.py", "            if install and deps:", "            if install:"),
    ("a smoke with no role borrows the implementer's model args", S_SMOKE, "model_args_of(role), harness, template)", "None, harness, template)"),
    # Verify commands against the headless roles' allowlists (issue #35)
    ("check ignores the Verify commands a role's harness refuses", TL + "tickets.py", "    for harness, roles, cmd in refused_commands(", "    for harness, roles, cmd in [] and refused_commands("),
    ("the verify command itself is judged too", TL + "tickets.py", 'if " ".join(c.split()) != verify]', "]"),
    ("new files a ticket whose Verify a role can't run", TL + "tickets.py", "    problems = [] if mapped else ticket_problems(ctx, body)", "    problems = [] if mapped else lint_ticket(body, ctx.project.get(\"ticket_limits\"))"),
    ("a compound Verify line is judged as one command", HR, "for p in command_parts(c)", "for p in [c]"),
    ("a Verify command is judged by its first part only", HR, "if not all(allowed(p) for p in command_parts(c))", "if not allowed(command_parts(c)[0])"),
    ("an OpenCode ask counts as allowed for a headless role", HR, 'allowed = lambda c: opencode_effect(rules, c, "") == "allow"', 'allowed = lambda c: opencode_effect(rules, c, "") != "deny"'),
    ("the reviewers' harness is not checked", HR, 'for r in ("implementer", *REVIEWER_ROLES):', 'for r in ("implementer",):'),
    ("a Claude Code role is never checked", HR, 'patterns = claude_allowlist(root, h) if key == "claudecode" else None', "patterns = None"),
    ("Claude Code's --allowedTools list is not read", HR, 'if w.lower() in ("--allowedtools", "--allowed-tools")', "if False"),
    ("Claude Code's settings allow list is not read", HR, 'for name in ("settings.json", "settings.local.json"):', "for name in ():"),
    ("a bare Verify command-less span counts as a command", TL + "model.py", "if len(c.split()) > 1 and not c.startswith", "if c and not c.startswith"),
    ("fenced Verify blocks are not read", TL + "model.py", "fenced = [l for block", "fenced = [] and [l for block"),
    ("a skill's job.py command the sample allowlist refuses goes unnoticed", "harnesses/opencode.md", '{ "action": "shell", "resource": "python3 tools/agents/job.py wait *", "effect": "allow" },', ""),
    ("the base merge never installs", TL + "merge.py", "            if install and deps:", "            if False:"),
    # 8.91: dead ends the no-dead-ends walker found
    ("housekeep can't find the spec next named after the last ship", TL + "housekeep.py",
     "housekeeping_target(ctx, with_shipped(ctx, issues))", "housekeeping_target(ctx, issues)"),
    ("a batch PR lists none of its tickets' dependencies", TL + "batch.py",
     "+ dependencies_section(deps) + f", '+ "" + f'),
    ("a PR's signature line counts as a dependency", TL + "model.py",
     "    return [l.strip() for l in deps.splitlines() if l.strip() and not SIG_LINE.match(l)]",
     "    return [l.strip() for l in deps.splitlines() if l.strip()]"),
    # 8.92.1: a late fix's dependency reaches the batch PR it joined
    ("8.92.1 a rerun of batch end leaves the batch PR's Dependencies as first written", TL + "batch.py",
     "        refresh_batch_dependencies(ctx, target)\n", "        pass\n"),
    # 8.92: `next` asks the gate `merge` asks (merge_blockers), and PR kinds are named in one table
    ("8.92 next offers a merge over red CI", TL + "merge.py",
     'red = [] if done else [c for c in failing_checks(ctx, n) if not c.endswith("(pending)")]', "red = []"),
    ("8.92 next counts a pending check as red", TL + "merge.py",
     'if not c.endswith("(pending)")]', "]"),
    ("8.92 next offers a merge that waits on the owner", TL + "nextjob.py",
     'if not blockers and pr_kind(p["baseRefName"]) is not BATCH:',
     'if not any(FIXES[b.code].role != "owner" for b in blockers) and pr_kind(p["baseRefName"]) is not BATCH:'),
    ("8.92 next never reviews a setup PR into main", TL + "nextjob.py",
     'if pr_kind(p["headRefName"]) is SHIP and p["baseRefName"] == ctx.main:', 'if p["baseRefName"] == ctx.main:'),
    ("8.92 a minor sync needs the go-ahead", TL + "merge.py",
     'and not minor_sync(ctx, pr):', ':'),
    ("8.92 only a PR into main needs the go-ahead", TL + "merge.py",
     '        if base == ctx.main and not go_ahead and', '        if not go_ahead and'),
    ("8.92 the verdict gate forgets the second reviewer", TL + "merge.py",
     "        elif not valid_approval(pr, kind.own_verdict, issues, bool(second)):", "        elif not valid_approval(pr, kind.own_verdict, issues):"),
    ("8.92 the ship stage ignores red CI", TL + "planning.py", '    if b.code == "ci":', "    if False:"),
    ("8.92 the ship stage ignores a missing verdict", TL + "planning.py",
     'b = to_fix(merge_blockers(ctx, ship, []))', 'b = to_fix([x for x in merge_blockers(ctx, ship, []) if x.code != "ship-verdict"])'),
    ("8.92 a red ship PR is left out of the red line", TL + "nextjob.py", '        if s.get("red") and info is not None:', "        if False:"),
    ("8.92 a minor sync is held for the owner", TL + "nextjob.py",
     'if p["baseRefName"] == ctx.main and owner_only(merge_blockers(ctx, p, [by_n[r] for r in refs if r in by_n])):', 'if p["baseRefName"] == ctx.main:'),
    ("8.92 an unknown head is read as a setup PR's", TL + "model.py", "if (branch or \"\").startswith(k.prefix)), TICKET)", "if (branch or \"\").startswith(k.prefix)), SETUP)"),
    ("8.92 a red ship PR waits on the owner", TL + "nextjob.py",
     'owner_only(merge_blockers(ctx, p, [by_n[r] for r in refs if r in by_n]))', 'any(FIXES[b.code].role == "owner" for b in merge_blockers(ctx, p, [by_n[r] for r in refs if r in by_n]))'),
    ("8.92 red CI ends the orchestrator's turn", TL + "nextjob.py",
     '    if info.get("red"):                             # the orchestrator\'s to act on, never a reason to stop', "    if False:"),
    # 8.92.2: a landed blocker holds nothing back under its own spec; a report ends a batch only when nothing is claimable
    ("8.92.2 a landed blocker still holds back a ticket of its own spec", TL + "model.py",
     '    return ("landed-on-integration" in label_names(blocker["labels"])\n            and parent_of(blocker["body"]) == parent_of(dependant["body"]))',
     '    return False'),
    ("8.92.2 a landed blocker frees a ticket of another spec", TL + "model.py",
     '            and parent_of(blocker["body"]) == parent_of(dependant["body"]))', '            and True)'),
    ("8.92.2 a closed blocker still holds its dependant back", TL + "model.py",
     '    if blocker["state"] != "OPEN":\n        return True', '    if False:\n        return True'),
    ("8.92.2 claim ignores a native blocked-by edge", TL + "github.py",
     "        return sum(1 for b in nums if not blocker_done(issue, self.issue(b)))", "        return 0"),
    ("8.92.2 claim reads only the body's Blocked by line", TL + "github.py",
     "            nums = [int(e[\"number\"]) for e in edges if str(e.get(\"state\", \"\")).lower() != \"closed\"]",
     "            nums = blocked_by_line(issue[\"body\"])"),
    ("8.92.2 a mid-batch report ends the batch", TL + "nextjob.py",
     "reported = any(c[\"createdAt\"] > started for c in reports) and not claimable",
     "reported = any(c[\"createdAt\"] > started for c in reports)"),
    ("8.92.2 a ticket that passes verify where it merged fails the revert check", RVP,
     "            if code == 0 and fallback:", "            if False:"),
    ("8.92.2 a ticket reversible at the tip may pass verify reverted", RVP,
     "            if code == 0 and fallback:", "            if code == 0:\n                continue\n            if False:"),
]


TESTS = sorted(p.stem for p in (MASTER / "tests").glob("test_*.py"))


DURATION: dict[str, float] = {}   # seconds per test module, measured by the baseline


def test_order(rel: str) -> list[str]:
    """Modules that name the broken file first, quickest first; then the rest, quickest first."""
    stem = Path(rel).stem
    pat = re.compile(rf"\b{re.escape(stem)}\b")
    named = {m: bool(pat.search((MASTER / "tests" / f"{m}.py").read_text())) for m in TESTS}
    return sorted(TESTS, key=lambda m: (not named[m], DURATION.get(m, 60.0)))


def baseline(jobs: int) -> list[str]:
    """Run every test module unchanged, timing each; returns the modules that failed."""
    def one(m):
        t = time.time()
        try:
            ok = run_tests(MASTER, m).returncode == 0
        except subprocess.TimeoutExpired:
            ok = False
        DURATION[m] = time.time() - t
        return m, ok
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return [m for m, ok in pool.map(one, TESTS) if not ok]


def run_tests(cwd: Path, module: str | None) -> subprocess.CompletedProcess:
    pattern = ["-p", f"{module}.py"] if module else []
    return subprocess.run([sys.executable, "-I", "-B", "-m", "unittest", "discover", "-f", "-s", "tests", *pattern],
                          cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT,
                          env={**os.environ, "BATON_MUTANT": "1"})   # MutationTargets would fail on every changed target


def compiles(path: Path, text: str) -> bool:
    if path.suffix != ".py" and not text.startswith("#!/usr/bin/env python"):
        return True
    try:
        compile(text, str(path), "exec")
        return True
    except SyntaxError:
        return False


def run_mutant(mutation) -> tuple[str, str]:
    """Apply one break in its own temp copy; returns (line to print, result)."""
    name, rel, old, new = mutation
    work = Path(tempfile.mkdtemp())
    try:
        copy = work / "baton"
        shutil.copytree(MASTER, copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        f = copy / rel
        text = f.read_text()
        if text.count(old) != 1:
            return f"SETUP  {name}: target text found {text.count(old)} times; fix the mutation", "invalid"
        mutated = text.replace(old, new)
        if not compiles(f, mutated):
            return f"INVALID {name}: the break doesn't compile", "invalid"
        f.write_text(mutated)
        for module in test_order(rel):
            try:
                r = run_tests(copy, module)
            except subprocess.TimeoutExpired:
                return f"TIMEOUT {name} (in {module})", "timeout"
            if r.returncode != 0:
                return f"caught {name} (by {module})", "caught"
        return f"MISSED {name}", "missed"
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-j", "--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1),
                    help="mutants to run at once (default: CPU count minus one)")
    ap.add_argument("--only", help="run only the breaks whose name contains this text")
    ap.add_argument("--skip-baseline", action="store_true", help="don't check the unmodified suite first")
    args = ap.parse_args(argv)
    if not args.skip_baseline:
        red = baseline(max(1, args.jobs))
        if red:
            print("The unmodified suite is not green; fix it first (every break would look caught): " + ", ".join(red))
            return 2
    todo = [m for m in MUTATIONS if not args.only or args.only.lower() in m[0].lower()]
    bad = []
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        # map yields in MUTATIONS order, so output and the summary are deterministic whatever finishes first
        for (line, result), m in zip(pool.map(run_mutant, todo), todo):
            print(line, flush=True)
            if result != "caught":
                bad.append((result, m[0]))
    print(f"\n{len(todo) - len(bad)} of {len(todo)} breaks caught")
    for result, name in bad:
        print(f"{result.upper()}: {name}")
    return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main())

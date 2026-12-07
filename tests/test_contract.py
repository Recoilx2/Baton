"""Tests for ticket.py, the gh guard and tools/agents/setup. Run: python3 -m unittest -v

ticket.py commands run against a fake gh (FakeRunner), so nothing reaches
GitHub. tools/agents/setup runs against throwaway git repos in a temp directory.
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import re
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

MASTER = Path(__file__).resolve().parents[1]
TPL = MASTER / "template"


def template_files(root: Path = TPL):
    """Every file the template ships: the walk the scanning tests share. Python's bytecode caches (`__pycache__`,
    `.pyc`) are written by running the tests and are never part of the template, so they are skipped."""
    return [p for p in sorted(root.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".pyc", ".pyo")]


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_file_location(name, path, loader=loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ticket = load("ticket", TPL / "tools/agents/ticket.py")
mirror = sys.modules.get("mirror") or load("mirror", TPL / "tools/agents/mirror.py")
guard = load("gh_guard", TPL / "tools/agents/guard/gh")
sys.path.insert(0, str(Path(__file__).parent))
from fake_github import FakeGitHub, FakeGitHubRunner  # noqa: E402
from setup_ns import modules, setup  # noqa: E402,F401  (the setup package as one namespace)
LABELS = json.loads((TPL / "docs/agents/labels.json").read_text())
SIG_CC = "orchestrator · Claude Code · Opus 5.5"
SIG_OC = "implementer · OpenCode · Muse Contributor 1.3"

SLICE = """Type: slice
Part of: #10
Blocked by: none

## What to build
Chapters are cut from story units, one per unit.

## Behaviour
A plan with 55 units yields 55 chapters.

## Approach constraints
ADR 0009: Python derives the value.

## Verify
`python3 -m pytest tests/test_chapters.py`

## Acceptance criteria
- [ ] `pytest tests/test_chapters.py` passes
- [ ] gate run shows no chapter-count failures (probe)

## Out of scope
Stage 4 prose.
"""

PR = """Closes #12
Part of #10
Probes: pytest tests/ green 41/41

## Summary
Cut chapters from units.

## Evidence
Before: 7 chapters. After: 55, from `pytest -k chapters`.

## Merge Danger
Two-way door; touches the planner only.

— implementer
"""

HANDOFF = """**Status:** done
**Effect:** Plans now produce one chapter per story unit.
**Did:** Cut chapters from units; PR #12
**State:** branch ticket/12-cut @ abc1234; worktree none; .work/tickets/12/ cleaned; written outside the project: none
**Proof:** pytest tests/ → 41 passed
**Decisions:** Kept the old field name for now.
**Left:** none
**Next:** Review PR #12.
**Questions:** none
**Suggested skills:** code-review
"""


def comment(body, sig, at):
    return {"body": f"{body}\n\n— {sig}", "createdAt": at}


class Lint(unittest.TestCase):
    def test_unfilled_templates_fail(self):
        for t in ticket.TYPES:
            body = (TPL / f"docs/agents/templates/{t}.md").read_text()
            self.assertTrue(ticket.lint_ticket(body), f"blank {t} template should fail")
        self.assertTrue(ticket.lint_pr((TPL / "docs/agents/templates/pr.md").read_text()))
        self.assertTrue(ticket.lint_handoff((TPL / "docs/agents/templates/handoff.md").read_text()))

    def test_filled_examples_pass(self):
        self.assertEqual(ticket.lint_ticket(SLICE), [])
        self.assertEqual(ticket.lint_pr(PR), [])
        self.assertEqual(ticket.lint_handoff(HANDOFF), [])

    def test_handoff_concerns_is_optional(self):
        self.assertNotIn("Concerns", ticket.HANDOFF_FIELDS)
        self.assertEqual(ticket.lint_handoff(HANDOFF.replace("**Questions:**", "**Concerns:** Retry path untested.\n**Questions:**")), [])
        self.assertIn("**Concerns:**", (TPL / "docs/agents/templates/handoff.md").read_text())

    def test_ticket_problems(self):
        self.assertIn("Type line", ticket.lint_ticket("no header")[0])
        p = ticket.lint_ticket(SLICE.replace("Stage 4 prose.", "TBD"))
        self.assertTrue(any("placeholder" in x for x in p))
        p = ticket.lint_ticket(SLICE.replace("- [ ] `pytest tests/test_chapters.py` passes", "- [ ] works correctly"))
        self.assertTrue(any("names no proof" in x for x in p))
        p = ticket.lint_ticket(SLICE.replace("## Verify", "## Verification"))
        self.assertTrue(any("missing: ## Verify" in x for x in p))

    def test_allowed_pending_phrases(self):
        bug = (TPL / "docs/agents/templates/bug.md").read_text()
        filled = bug.replace("Part of: #<parent> or none", "Part of: none") \
                    .replace("Blocked by: none or #<n>, #<n>", "Blocked by: none")
        for name in ["Effect", "Reproduce", "Expected vs actual", "Evidence", "Where found"]:
            filled = filled.replace(f"## {name}\n", f"## {name}\nSomething concrete.\n")
        filled = filled.replace("## Root cause\n", "## Root cause\nPending diagnosis.\n")
        filled = filled.replace("- [ ]\n", "- [ ] regression test passes\n")
        filled = filled.replace("## Out of scope\n", "## Out of scope\nOther stages.\n")
        self.assertEqual(ticket.lint_ticket(filled), [])

    def test_pr_and_handoff_problems(self):
        self.assertTrue(any("Probes" in x for x in ticket.lint_pr(PR.replace("green 41/41", "<green|red>"))))
        self.assertTrue(any("signature" in x for x in ticket.lint_pr(PR.replace("— implementer", ""))))
        self.assertTrue(any("Status must be" in x for x in ticket.lint_handoff(HANDOFF.replace("done", "finished", 1))))

    def test_decision_door(self):
        body = """Type: decision
Part of: #10
Blocked by: none
Door: two-way

## The decision
Drop the weight field.

## Options
Keep it; drop it.

## Recommendation
Drop it.

## Door check
- [ ] deletes or migrates data
- [ ] changes a public API, CLI behaviour or file format others rely on
- [ ] adds an external dependency or service
- [ ] spends money
- [ ] changes security, permissions or secrets
- [ ] the spec marks this area owner-only

## What it blocks
#3.

## Acceptance criteria
- [ ] Owner's answer posted as a comment

## Out of scope
Other fields.
"""
        self.assertEqual(ticket.lint_ticket(body), [])
        self.assertTrue(any("Door" in x for x in ticket.lint_ticket(body.replace("Door: two-way\n", ""))))
        self.assertTrue(any("Door must be" in x for x in ticket.lint_ticket(body.replace("two-way", "sideways", 1))))
        ticked = body.replace("- [ ] deletes or migrates data", "- [x] deletes or migrates data")
        self.assertTrue(any("two-way" in x for x in ticket.lint_ticket(ticked)))
        self.assertEqual(ticket.lint_ticket(ticked.replace("Door: two-way", "Door: one-way")), [])
        self.assertEqual(ticket.door_field(body), "two-way")
        self.assertEqual(ticket.one_way_ticks(ticked), ["- [x] deletes or migrates data"])

    def test_decision_note_parts(self):
        self.assertEqual(ticket.decision_note_problems(
            "Choice: drop it\nEvidence: probe is green\nUndo: restore the field\n"), [])
        self.assertEqual(len(ticket.decision_note_problems("Choice: drop it\n")), 2)

    def test_pr_dependencies(self):
        deps = "\n## Dependencies\n- widget — https://registry.npmjs.org/widget\n"
        self.assertEqual(ticket.lint_pr(PR, files=["src/app.py"]), [])
        self.assertTrue(any("Dependencies" in x for x in ticket.lint_pr(PR, files=["package.json"])))
        self.assertEqual(ticket.lint_pr(PR + deps, files=["frontend/package.json"]), [])
        self.assertTrue(any("registry URL" in x for x in ticket.lint_pr(
            PR + "\n## Dependencies\n- widget (no link)\n", files=["poetry.lock"])))
        self.assertEqual(ticket.lint_pr(PR, head="setup/1-install"), [])

    def test_ship_files_cleanup_tickets_under_the_small_fixes_spec(self):
        flat = " ".join((TPL / "docs/agents/steps/ship.md").read_text().split())
        self.assertEqual(flat.count("`Part of` the Small fixes spec (`small_fixes_spec` in project.json)"), 1)
        self.assertIn("with none, this spec stays their parent", flat)

    def test_review_has_the_orchestrator_remove_the_scratch_worktree_unforced(self):
        flat = " ".join((TPL / "docs/agents/steps/review.md").read_text().split())
        self.assertEqual(flat.count("remove the review's scratch worktree: `git worktree remove <path>`, never `--force`"), 1)

    def test_the_setup_pr_template_signs_as_the_orchestrator(self):
        t = (TPL / "docs/agents/templates/setup-pr.md").read_text()
        self.assertEqual(t.count("\n— orchestrator\n"), 2)
        self.assertNotIn("— <role>", t)

    def test_a_setup_pr_still_needs_a_role_signature_last(self):
        body = "## Summary\n\nInstalls the contract.\n"
        head = "setup/baton"
        self.assertEqual(ticket.lint_pr(body + "\n— orchestrator\n", head), [])
        self.assertEqual(ticket.lint_pr(body + "\n— implementer#2\n", head), [])
        self.assertEqual(ticket.lint_pr(body + "\n— orchestrator\n\n\n", head), [], "trailing blank lines are fine")
        for bad in (body + "\n— setup\n", body, "", body + "\n— orchestrator\n\nTrailing footer\n",
                    body + "\n— orchestrator\n\n— setup\n", body + "\n— <role>\n"):
            with self.subTest(bad=bad):
                self.assertTrue(ticket.lint_pr(bad, head), "must name the signature")
        self.assertEqual(ticket.lint_pr(body + "\n— orchestrator\n", "setup/sync-7.4"), [])
        self.assertTrue(any("Closes" in x for x in ticket.lint_pr(body + "\n— orchestrator\n", "ticket/1-x")),
                        "only setup heads skip the ticket rules")

    def test_owner_review_file_groups(self):
        ctx = argparse.Namespace(project={"owner_review_paths": ["src/**", "docs/agents/*.md"]})
        matched, manifests = ticket.review_file_groups(ctx, ["src/app.py", "pyproject.toml", "tests/x.py"])
        self.assertEqual(matched, ["src/app.py"])
        self.assertEqual(manifests, ["pyproject.toml"])
        matched, manifests = ticket.review_file_groups(
            argparse.Namespace(project={}), ["web/package.json", "Pipfile.lock", "Gemfile", "build.gradle"])
        self.assertEqual(matched, [])
        self.assertEqual(manifests, ["Gemfile", "Pipfile.lock", "build.gradle", "web/package.json"])

    def test_owner_answer_url(self):
        url = "https://github.com/o/demo/issues/4#issuecomment-99"
        signed = [comment("Decided", SIG_CC, "2026-11-13T10:00:00Z")]
        self.assertTrue(ticket.owner_answer_ok(url, signed + [{"body": "Owner: drop it", "createdAt": "2026-11-13T11:00:00Z"}]))
        self.assertFalse(ticket.owner_answer_ok(url, signed))
        self.assertTrue(ticket.owner_answer_ok(url, signed, "drop it"))
        self.assertFalse(ticket.owner_answer_ok("https://github.com/o/demo/issues/4", signed, "drop it"))


class Labels(unittest.TestCase):
    def test_status_count(self):
        self.assertEqual(ticket.label_problems(["ready-for-agent"], LABELS), [])
        self.assertTrue(ticket.label_problems(["ready-for-agent", "in-progress"], LABELS))
        self.assertTrue(ticket.label_problems(["spec", "ready-for-agent"], LABELS))
        self.assertEqual(ticket.label_problems(["spec"], LABELS), [])
        self.assertEqual(ticket.label_problems(["needs-triage"], LABELS), [])
        self.assertEqual(ticket.label_problems(["wayfinder:task"], LABELS), [])
        self.assertTrue(ticket.label_problems([], LABELS))
        self.assertEqual(ticket.label_problems([], LABELS, require_status=False), [])

    def test_transitions(self):
        self.assertTrue(ticket.allowed("ready-for-agent", "in-progress", LABELS))
        self.assertTrue(ticket.allowed("", "ready-for-agent", LABELS))
        self.assertFalse(ticket.allowed("ready-for-agent", "needs-review", LABELS))
        self.assertFalse(ticket.allowed("landed-on-integration", "ready-for-agent", LABELS))

    def test_colours_distinct(self):
        colours = [l["color"].lower() for l in LABELS["status"]]
        self.assertEqual(len(colours), len(set(colours)))

    def test_hard_is_a_non_status_label(self):
        self.assertIn("hard", [l["name"] for l in LABELS["other"]])
        self.assertNotIn("hard", [l["name"] for l in LABELS["status"]])
        self.assertEqual(ticket.label_problems(["hard", "ready-for-agent"], LABELS), [])


class Comments(unittest.TestCase):
    def test_claims(self):
        cs = [comment("Claimed", SIG_OC, "2026-11-13T10:00:00Z")]
        self.assertIsNotNone(ticket.active_claim(cs))
        cs.append(comment("Claim released\n\nstale", SIG_CC, "2026-11-14T11:00:00Z"))
        self.assertIsNone(ticket.active_claim(cs))
        unsigned = [{"body": "Claimed", "createdAt": "2026-11-13T10:00:00Z"}]
        self.assertIsNone(ticket.active_claim(unsigned))

    def test_the_earlier_claim_holds_without_a_retraction(self):
        first = "implementer#1 · OpenCode · Muse Contributor 1.3"
        second = "implementer#2 · OpenCode · Muse Contributor 1.3"
        cs = [comment("Claimed\n\nBranch: ticket/2-first", first, "2026-11-13T10:00:00Z"),
              comment("Claimed\n\nBranch: ticket/2-second", second, "2026-11-13T10:01:00Z")]
        holder = ticket.active_claim(cs)
        self.assertEqual(ticket.identity_of(ticket.parse_signature(holder["body"])), "implementer#1")
        self.assertEqual(ticket.claim_window(cs), cs)
        self.assertEqual(ticket.claim_race_loser(cs, "implementer#2")[1], cs[0])
        self.assertIsNone(ticket.claim_race_loser(cs, "implementer#1"),
                          "the first claimant won; a later claim never makes it the loser")
        self.assertEqual(ticket.claimed_branch(cs), "ticket/2-first")
        cs.append(comment("Claim released", first, "2026-11-13T11:00:00Z"))
        self.assertIsNone(ticket.active_claim(cs), "a release ends the window")
        self.assertEqual(ticket.claimed_branch(cs), "ticket/2-first")

    def test_a_retracted_claim_no_longer_blocks_another_implementer(self):
        sig = "implementer#1 · OpenCode · Muse Contributor 1.3"
        at = "2026-11-13T10:00:00Z"
        claimed = comment("Claimed\n\nBranch: ticket/2-x", sig, at)
        retracted = comment(f"Claim retracted\n\nClaim: {at}\nClaimed first by another implementer",
                            sig, "2026-11-13T10:02:00Z")
        self.assertEqual(ticket.live_claims([claimed]), [claimed])
        self.assertEqual(ticket.live_claims([claimed, retracted]), [])
        self.assertIsNone(ticket.active_claim([claimed, retracted]),
                          "a retracted claim must leave the ticket claimable")

    def test_a_later_status_comment_ends_the_claim_window(self):
        sig = "orchestrator · Claude Code · Opus 5.5"
        cs = [comment("Claimed", SIG_OC, "2026-11-13T10:00:00Z"),
              comment("Status\n\nBack to ready.", sig, "2026-11-13T10:05:00Z")]
        self.assertIsNone(ticket.active_claim(cs))
        self.assertIsNone(ticket.claim_race_loser(cs, "implementer"))

    def test_a_claimants_own_needs_info_status_keeps_its_claim(self):
        cs = [comment("Claimed", SIG_OC, "2026-11-13T10:00:00Z"),
              comment("Status\n\n→ needs-info: a question", SIG_OC, "2026-11-13T10:05:00Z")]
        self.assertIsNotNone(ticket.active_claim(cs), "a 'stuck' handoff must still be possible")
        cs.append(comment("Status\n\n→ ready-for-agent: answered", SIG_CC, "2026-11-13T10:10:00Z"))
        self.assertIsNone(ticket.active_claim(cs))

    def test_batch(self):
        cs = [comment("Batch\n\nTarget: ticket/40-batch", SIG_CC, "2026-11-13T10:00:00Z")]
        self.assertEqual(ticket.active_batch(cs), "ticket/40-batch")
        cs.append(comment("Batch ended", SIG_CC, "2026-11-13T12:00:00Z"))
        self.assertIsNone(ticket.active_batch(cs))

    def test_signature_and_format(self):
        text = ticket.format_comment("Approved", "Ran it on my own inputs.", "implementer#2")
        self.assertEqual(ticket.first_line(text), "Approved")
        self.assertEqual(ticket.parse_signature(text), "implementer#2")
        self.assertEqual(ticket.role_of(SIG_OC), "implementer")
        self.assertEqual(ticket.identity_of(SIG_OC), "implementer")

    def test_an_old_long_form_comment_still_parses(self):
        body = "Claimed\n\nBranch: ticket/2-first\n\n— implementer#1 · OpenCode · Muse Contributor 1.3"
        sig = ticket.parse_signature(body)
        self.assertEqual(sig, "implementer#1 · OpenCode · Muse Contributor 1.3")
        self.assertEqual(ticket.identity_of(sig), "implementer#1")
        self.assertEqual(ticket.role_of(sig), "implementer")

    def test_only_a_role_starts_a_signature(self):
        # An em-dash line in prose is not a signature; the last real one is.
        self.assertEqual(ticket.parse_signature("Report\n\n— implementer#2\n— note: done"), "implementer#2")
        self.assertIsNone(ticket.parse_signature("— reviewer"))
        self.assertIsNone(ticket.parse_signature("— orchestrator is great"))

    def test_worktree_path(self):
        p = ticket.worktree_path(Path("/ws/demo"), "ticket/191-stays-at")
        self.assertEqual(p, Path("/ws/.worktrees/demo/ticket-191-stays-at"))


class Signatures(unittest.TestCase):
    """What ticket.py writes: the identity only, whether it was given a bare or an old long form."""

    def ctx(self, sig):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / "docs/agents").mkdir(parents=True)
        (root / "docs/agents/labels.json").write_text(json.dumps(LABELS))
        (root / "docs/agents/project.json").write_text("{}")
        return ticket.Ctx(root, ticket.Runner(root), sig)

    def test_writing_strips_an_old_long_form_to_the_identity(self):
        for given, want in ((SIG_OC, "implementer"),
                            ("implementer#2 · Claude Code · Sonnet 5.5", "implementer#2"),
                            ("orchestrator", "orchestrator"),
                            ("implementer#1", "implementer#1")):
            with self.subTest(given=given):
                ctx = self.ctx(given)
                self.assertEqual(ctx.need_sig(), want)
                self.assertEqual(ctx.identity(), want)
                self.assertEqual(ctx.role(), want.split("#", 1)[0])
                self.assertTrue(ticket.format_comment("Claimed", "", ctx.need_sig()).endswith(f"— {want}"))

    def test_a_signature_without_a_role_shows_the_new_form(self):
        for given in ("OpenCode · Muse", "Fake · M", "implementer#", "implementer#1#2", ""):
            with self.subTest(given=given), self.assertRaisesRegex(ticket.ContractError, "— implementer#2"):
                self.ctx(given).need_sig()


class ChecksAndOutput(unittest.TestCase):
    """CI checks fail closed, and subprocess output is decoded without crashing."""

    class StubRunner:
        def __init__(self, code, out, err=""):
            self.code, self.out, self.err = code, out, err

        def run_result(self, args, input=None):
            return self.code, self.out, self.err

    def checks(self, code, out, err=""):
        ctx = argparse.Namespace(r=self.StubRunner(code, out, err))
        return ticket.failing_checks(ctx, 7)

    def test_no_checks_reported_is_green(self):
        self.assertEqual(self.checks(1, "", "no checks reported on the 'ticket/7-x' branch"), [])
        self.assertEqual(self.checks(0, "[]"), [])
        self.assertEqual(self.checks(0, '[{"name": "tests", "bucket": "pass"}]'), [])

    def test_a_failed_checks_call_is_refused(self):
        for code, out, err in ((1, "", "gh: authentication required"), (1, "", ""), (0, "", ""),
                               (0, "<html>not json</html>", ""), (0, '"a string"', "")):
            with self.subTest(code=code, out=out, err=err):
                with self.assertRaisesRegex(ticket.ContractError,
                                            r"couldn't read CI checks for PR #7: .+\. Fix gh auth or the network, then rerun\."):
                    self.checks(code, out, err)

    def test_pending_and_failed_exits_still_read_the_json(self):
        # gh exits 8 while checks are pending and 1 when one failed, printing the JSON both times.
        self.assertEqual(self.checks(8, '[{"name": "tests", "bucket": "pending"}]'), ["tests (pending)"])
        self.assertEqual(self.checks(1, '[{"name": "tests", "bucket": "fail"}]'), ["tests (fail)"])
        with self.assertRaises(ticket.ContractError):
            self.checks(8, "")

    def test_failing_checks_are_reported(self):
        self.assertEqual(self.checks(0, '[{"name": "tests", "bucket": "fail"}]'), ["tests (fail)"])

    def test_runner_replaces_non_utf8_bytes(self):
        r = ticket.Runner(Path("."))
        out = r.run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'caf\\xe9\\n')"])
        self.assertEqual(out, "caf\ufffd\n")


class NotifyAndSurvey(unittest.TestCase):
    def test_notify_passes_the_message_in_an_environment_variable(self):
        calls = []

        class Runner:
            def run(self, args, **kwargs):
                calls.append((args, kwargs))

        ctx = ticket.Ctx.__new__(ticket.Ctx)
        ctx.project = {"notify_command": "sh -c 'say \"$BATON_MESSAGE\"'"}
        ctx.r = Runner()
        title = "Fix $(touch /tmp/should-not-run)"
        ctx.notify(title)
        self.assertEqual(calls[0][0][:2], ["sh", "-c"])
        self.assertEqual(calls[0][0][2], 'say "$BATON_MESSAGE"')
        self.assertNotIn(title, calls[0][0][2], "a title must not become shell code")
        self.assertEqual(calls[0][0][-1], title)                  # the old trailing-argument form still works
        self.assertEqual(calls[0][1]["env_extra"], {"BATON_MESSAGE": title})

    def test_survey_reads_the_spec_comments_from_the_list(self):
        tc = self

        class Runner:
            def json(self, args):
                if args[:3] == ["gh", "pr", "list"]:
                    return [{"number": 9, "body": "Closes #2\n\nPart of #1", "headRefName": "ticket/2-x",
                             "mergedAt": "2026-11-13T10:00:00Z"}]
                if args[:3] == ["gh", "issue", "list"]:
                    tc.assertEqual((args[args.index("--label") + 1], args[args.index("--state") + 1]),
                                   ("spec", "all"))
                    # every comment is in the copy now: no truncation re-read
                    return [{"number": 1, "comments": [comment("Survey", SIG_CC, "2026-11-13T11:00:00Z")]}]
                raise AssertionError(f"survey made an unexpected call: {args}")

        ctx = ticket.Ctx.__new__(ticket.Ctx)
        ctx.r, ctx.project = Runner(), {"survey_every_merged_tickets": 1, "mirror": False}
        self.assertIsNone(ticket.survey_due(ctx))


class Guard(unittest.TestCase):
    def test_refusals(self):
        self.assertTrue(guard.refusal(["pr", "merge", "12"]))
        self.assertTrue(guard.refusal(["pr", "review", "12", "--approve"]))
        self.assertTrue(guard.refusal(["issue", "close", "12"]))
        self.assertTrue(guard.refusal(["issue", "edit", "12", "--add-label", "in-progress"]))
        self.assertTrue(guard.refusal(["issue", "edit", "12", "--remove-label=needs-review"]))
        self.assertTrue(guard.refusal(["label", "create", "x"]))

    def test_passes(self):
        self.assertIsNone(guard.refusal(["issue", "view", "12"]))
        self.assertIsNone(guard.refusal(["pr", "create", "--title", "x"]))
        self.assertIsNone(guard.refusal(["issue", "edit", "12", "--add-label", "needs-triage"]))
        self.assertTrue(guard.refusal(["issue", "edit", "12", "--add-label", "bug"]), "only needs-triage is allowed")


class Fixes(unittest.TestCase):
    """Unit checks for minor audit findings."""

    def sized_slice(self, criteria=1, touches=0) -> str:
        """A valid slice with a given number of criteria and Touches entries."""
        head = SLICE.split("## Acceptance criteria")[0]
        entries = "".join(f"- src/mod{k}.py\n" for k in range(touches))
        extra = f"## Touches\n{entries}\n" if touches else ""
        items = "".join(f"- [ ] `pytest -q` case {k}\n" for k in range(criteria))
        return head + extra + "## Acceptance criteria\n" + items + "\n## Out of scope\nStage 4 prose.\n"

    def test_spec_children_list_each_filed_ticket_once(self):
        spec = ("Type: spec\nPart of: none\nBlocked by: none\n\n"
                "## Children\nPending to-tickets.\n\n"
                "## Acceptance criteria\n- [ ] gate (probe)\n")
        once = ticket.add_child_line(spec, 2, "Cut chapters")
        self.assertIn("- #2 Cut chapters", once)
        self.assertNotIn("Pending to-tickets.", once)
        self.assertIn("## Acceptance criteria", once, "only the Children section changes")
        twice = ticket.add_child_line(once, 3, "Delete phase-size rules")
        self.assertIn("- #2 Cut chapters\n- #3 Delete phase-size rules", twice)
        self.assertEqual(ticket.add_child_line(twice, 2, "Cut chapters"), twice,
                         "a retry adds no duplicate")
        self.assertEqual(ticket.add_child_line("## Notes\nhello\n", 2, "x"), "## Notes\nhello\n")

    def test_children_of_takes_only_the_leading_number(self):
        spec = {"body": "Type: spec\nPart of: none\nBlocked by: none\n\n## Children\n"
                        "- #12 Fix crash seen in #9\n\n## Acceptance criteria\n- [ ] gate (probe)\n"}
        self.assertEqual(ticket.children_of(spec), {12})
        spec["body"] = spec["body"].replace("- #12 Fix crash seen in #9", "- [ ] #13 Title mentions #9")
        self.assertEqual(ticket.children_of(spec), {13})

    def test_lint_ticket_size_limits(self):
        self.assertEqual(ticket.lint_ticket(self.sized_slice(criteria=8, touches=10)), [])
        big = ticket.lint_ticket(self.sized_slice(criteria=9))
        self.assertTrue(any("acceptance criteria" in p and "thinner slices" in p for p in big), big)
        wide = ticket.lint_ticket(self.sized_slice(touches=11))
        self.assertTrue(any("Touches entries" in p and "thinner slices" in p for p in wide), wide)
        custom = {"acceptance_criteria": 1, "touches": 1}
        self.assertTrue(ticket.lint_ticket(self.sized_slice(criteria=2), custom))
        self.assertTrue(ticket.lint_ticket(self.sized_slice(touches=2), custom))
        bug = self.sized_slice(criteria=9).replace("Type: slice", "Type: bug")
        bug = bug.replace("## What to build\nChapters are cut from story units, one per unit.\n", "## Effect\nBroken chapters.\n") \
                 .replace("## Behaviour\nA plan with 55 units yields 55 chapters.\n", "## Reproduce\nRun the gate.\n") \
                 .replace("## Approach constraints\nADR 0009: Python derives the value.\n", "## Expected vs actual\n55, not 42.\n") \
                 .replace("## Verify\n`python3 -m pytest tests/test_chapters.py`\n\n", "## Evidence\n`pytest -q` fails.\n\n## Where found\nGate.\n\n## Root cause\nOff by one.\n\n")
        self.assertEqual(ticket.ticket_type(bug), "bug")
        self.assertTrue(any("thinner slices" in p for p in ticket.lint_ticket(bug)), "bug tickets have the section too")

    def test_new_note_keywords_are_orchestrator_only(self):
        for kw in ("Housekeeping", "Retro", "Shipped"):
            with self.subTest(keyword=kw):
                self.assertEqual(ticket.NOTE_KEYWORDS[kw], "orchestrator")
                self.assertIn(kw, ticket.RESERVED | set(ticket.NOTE_KEYWORDS))

    def test_lint_todo_and_proof_words(self):
        cleanup = SLICE.replace("Type: slice", "Type: cleanup")
        cleanup = cleanup.replace("## What to build", "## What and why").replace("## Behaviour", "## Exact targets") \
                         .replace("## Approach constraints", "## Safety").replace("## Verify\n`python3 -m pytest tests/test_chapters.py`\n\n", "")
        cleanup = cleanup.replace("Chapters are cut from story units, one per unit.", "Remove stale TODO comments in planner.py.")
        self.assertEqual(ticket.lint_ticket(cleanup), [], "a ticket about TODO comments isn't a placeholder")
        vague = SLICE.replace("- [ ] `pytest tests/test_chapters.py` passes", "- [ ] It works and the owner is happy to run with it")
        self.assertTrue(any("names no proof" in p for p in ticket.lint_ticket(vague)))

    def test_pr_needs_closes_unless_aggregate(self):
        part_only = PR.replace("Closes #12\n", "")
        self.assertTrue(ticket.lint_pr(part_only, "ticket/12-x"))
        self.assertEqual(ticket.lint_pr(part_only, "spec/1-x"), [])

    def test_worktree_path_from_inside_a_worktree(self):
        p = ticket.worktree_path(Path("/ws/.worktrees/demo/ticket-2-x"), "ticket/3-y")
        self.assertEqual(p, Path("/ws/.worktrees/demo/ticket-3-y"))

    def test_mixed_timestamp_formats(self):
        a, b = ticket.to_time("2026-11-13T15:00:00Z"), ticket.to_time("2026-11-13T11:30:00-04:00")
        self.assertGreater(b, a, "11:30 Toronto (15:30 UTC) is later than 15:00 UTC")

    def test_audit_flags_a_merge_whose_final_head_was_never_approved(self):
        head = "a" * 40
        pr = {"number": 9, "state": "MERGED", "mergedAt": "2026-01-02T00:00:00Z", "headRefOid": "b" * 40,
              "baseRefName": "main", "headRefName": "ticket/2-x", "body": "", "comments": [
                  {"body": f"Approved\n\nHead: {head}\n\n— {SIG_CC}", "createdAt": "2026-01-01T00:00:00Z"}]}
        found = {c for c, _ in ticket.audit_pr(pr, {}, "main", "orchestrator")}
        self.assertIn("approval-stale", found)
        pr["headRefOid"] = head
        self.assertNotIn("approval-stale", {c for c, _ in ticket.audit_pr(pr, {}, "main", "orchestrator")})

    def test_guard_bypasses_closed(self):
        for argv in (["-R", "o/r", "pr", "merge", "5"], ["--repo=o/r", "issue", "close", "5"],
                     ["issue", "create", "-l", "in-progress", "-t", "x"], ["issue", "create", "--label=needs-review"],
                     ["api", "-X", "PUT", "repos/o/r/pulls/5/merge"], ["api", "repos/o/r/issues/5", "-f", "state=closed"],
                     ["api", "--method", "POST", "repos/o/r/git/refs", "-f", "ref=refs/heads/x"]):
            with self.subTest(argv=argv):
                self.assertTrue(guard.refusal(argv))
        self.assertIsNone(guard.refusal(["api", "repos/o/r/issues/5"]))
        self.assertIsNone(guard.refusal(["issue", "create", "-R", "o/master", "-l", "bug", "-t", "x"]))

    def test_guard_sees_past_flag_values_and_graphql(self):
        for argv in (["api", "-H", "Accept: application/vnd.github+json", "-X", "PATCH", "repos/o/r/issues/5",
                      "-f", "state=closed"],
                     ["api", "--jq", ".a/.b", "-X", "PUT", "repos/o/r/pulls/5/merge"],
                     ["api", "graphql", "-f", "query=mutation{mergePullRequest(input:{pullRequestId:\"x\"}){clientMutationId}}"],
                     ["pr", "edit", "5", "--add-label", "needs-review"]):
            with self.subTest(argv=argv):
                self.assertTrue(guard.refusal(argv))
        self.assertIsNone(guard.refusal(["api", "graphql", "-f", "query={viewer{login}}"]))
        self.assertIsNone(guard.refusal(["api", "-H", "Accept: application/vnd.github+json", "repos/o/r/issues/5"]))


    def test_git_guard_refuses_skipping_hooks(self):
        for argv in (["commit", "--no-verify", "-m", "x"], ["commit", "-n", "-m", "x"], ["commit", "-an"],
                     ["push", "--no-verify", "origin", "x"], ["-C", "d", "commit", "-nm", "x"]):
            with self.subTest(argv=argv):
                self.assertTrue(guard.git_refusal(argv))
        for argv in (["commit", "-m", "x"], ["commit", "-am", "x"], ["push", "-n", "origin", "x"],
                     ["push", "origin", "ticket/2-x"], ["status"], ["log", "-n", "3"]):
            with self.subTest(argv=argv):
                self.assertIsNone(guard.git_refusal(argv))

    def test_git_guard_parses_short_flag_clusters(self):
        for argv in (["commit", "-n", "-m", "x"], ["commit", "-an"], ["commit", "-nm", "x"],
                     ["commit", "-m", "x", "-n"], ["-C", "d", "commit", "-an"]):
            with self.subTest(argv=argv):
                self.assertTrue(guard.git_refusal(argv))
        for argv in (["commit", "-uno", "-m", "x"], ["commit", "-u", "no", "-m", "x"],
                     ["commit", "-m", "-nothing"], ["commit", "-Fmsg"], ["commit", "-am", "x"],
                     ["commit", "-m", "x", "--", "-n"], ["push", "-n", "origin", "x"],
                     ["push", "-an", "origin", "x"]):
            with self.subTest(argv=argv):
                self.assertIsNone(guard.git_refusal(argv))

    def test_git_shim_refuses_and_passes_through(self):
        guard_dir = TPL / "tools/agents/guard"
        self.assertTrue(os.access(guard_dir / "git", os.X_OK), "guard/git must be executable")
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        repo = tmp / "repo"
        repo.mkdir()
        git("init", "-q", cwd=repo)
        real = tmp / "bin"
        real.mkdir()
        (real / "git").write_text("#!/bin/sh\necho real-git \"$@\"\n")
        (real / "git").chmod(0o755)
        env = dict(os.environ, PATH=f"{guard_dir}{os.pathsep}{real}{os.pathsep}{os.environ['PATH']}")
        env.pop("TICKET_CONTRACT_CALL", None)

        def run(*argv):
            return subprocess.run([sys.executable, str(guard_dir / "git"), *argv], cwd=repo, env=env,
                                  capture_output=True, text=True)

        r = run("commit", "--no-verify", "-m", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("git guard: refused", r.stderr)
        self.assertIn("hooks are the contract's checks", r.stderr)
        r = run("status", "--short")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "real-git status --short"))
        self.assertTrue((repo / ".git/baton-guard-seen-path").exists())

    def test_two_guard_folders_on_path_reach_the_real_binary(self):
        # A checkout's guard and a worktree's (or another repo's) both first on PATH used to exec each other
        # forever under one pid: each skipped only its own folder.
        guard_dir = TPL / "tools/agents/guard"
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        other = tmp / "other-guard"
        shutil.copytree(guard_dir, other)
        real = tmp / "bin"
        real.mkdir()
        for name in ("gh", "git"):
            (real / name).write_text(f"#!/bin/sh\necho real-{name} \"$@\"\n")
            (real / name).chmod(0o755)
        env = dict(os.environ, PATH=os.pathsep.join([str(other), str(guard_dir), str(real), os.environ["PATH"]]))
        env.pop("TICKET_CONTRACT_CALL", None)
        for first in (other, guard_dir):
            for name, argv in (("gh", ["pr", "view", "20"]), ("git", ["status"])):
                r = subprocess.run([sys.executable, str(first / name), *argv], cwd=tmp, env=env,
                                   capture_output=True, text=True, timeout=20)
                self.assertEqual((r.returncode, r.stdout.split()[0]), (0, f"real-{name}"), r.stderr)

    def test_guard_api_joined_method(self):
        for argv in (["api", "-XPUT", "repos/o/r/pulls/5/merge"],
                     ["api", "--method=PUT", "repos/o/r/pulls/5/merge"],
                     ["api", "-XPATCH", "repos/o/r/issues/5/labels"]):
            with self.subTest(argv=argv):
                self.assertTrue(guard.refusal(argv))
        self.assertIsNone(guard.refusal(["api", "-XGET", "repos/o/r/issues/5"]))

    def test_guard_api_field_forms_mean_post(self):
        for argv in (["api", "repos/o/r/issues/5/labels", "--field=labels[]=in-progress"],
                     ["api", "repos/o/r/issues/5/labels", "--raw-field=labels[]=x"],
                     ["api", "repos/o/r/issues/5/labels", "-f", "labels[]=x"],
                     ["api", "repos/o/r/issues/5/labels", "-F", "labels[]=x"]):
            with self.subTest(argv=argv):
                self.assertTrue(guard.refusal(argv))

    def test_guard_api_path_query_string(self):
        self.assertTrue(guard.refusal(["api", "repos/o/r/issues/5?x=1", "-X", "PATCH"]))
        self.assertTrue(guard.refusal(["api", "repos/o/r/pulls/5/merge?x=1", "-XPUT"]))
        self.assertIsNone(guard.refusal(["api", "repos/o/r/issues/5?x=1"]))

    def test_guard_pr_close(self):
        # Not on the contract's raw-write list, so refused like every other write.
        for argv in (["pr", "close", "5"], ["pr", "close", "5", "--reason", "x"]):
            with self.subTest(argv=argv):
                self.assertTrue(guard.refusal(argv))
        self.assertTrue(guard.refusal(["issue", "close", "5"]))

    def test_guard_git_refuses_no_verify_prefixes_and_hooks_path(self):
        hook_paths = [
            ["-c", "core.hooksPath=/dev/null", "commit", "-m", "x"],
            ["-c", "core.hookspath=.husky", "push", "origin", "x"],
            ["-ccore.hooksPath=/dev/null", "commit", "-m", "x"],
            ["--config-env", "core.hooksPath=HOOKS", "commit", "-m", "x"],
            ["--config-env=core.hooksPath=HOOKS", "push", "origin", "x"],
        ]
        prefixes = [["commit", "--no-v", "-m", "x"], ["commit", "--no-ve", "-m", "x"],
                    ["commit", "--no-verif", "-m", "x"], ["push", "--no-v", "origin", "x"],
                    ["push", "--no-verif", "origin", "x"]]
        globals_then_write = [
            ["--git-dir", "d", "commit", "--no-verify", "-m", "x"],
            ["--work-tree=d", "push", "--no-v", "origin", "x"],
            ["--namespace", "ns", "-c", "user.name=x", "commit", "--no-verify", "-m", "x"],
            ["-C", "d", "push", "--no-verify", "origin", "x"],
        ]
        for argv in hook_paths + prefixes + globals_then_write:
            with self.subTest(argv=argv):
                self.assertTrue(guard.git_refusal(argv))
        for argv in (["-c", "user.name=x", "commit", "-m", "x"], ["-C", "d", "commit", "-m", "x"],
                     ["--git-dir", "d", "status"], ["--work-tree=d", "push", "origin", "x"],
                     ["--namespace", "ns", "commit", "-m", "x"], ["commit", "--no-", "-m", "x"]):
            with self.subTest(argv=argv):
                self.assertIsNone(guard.git_refusal(argv))


    def test_guard_graphql_input_file_and_joined_fields(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        mutation = tmp / "query.graphql"
        mutation.write_text("mutation { mergePullRequest(input: {x: 1}) { clientMutationId } }")
        read_only = tmp / "viewer.graphql"
        read_only.write_text("{ viewer { login } }")
        for argv in (["api", "graphql", "--input", str(mutation)],
                     ["api", "graphql", "--input=" + str(tmp / "missing")],
                     ["api", "graphql", "-fquery=@" + str(mutation)]):
            with self.subTest(argv=argv):
                self.assertTrue(guard.refusal(argv))
        self.assertIsNone(guard.refusal(["api", "graphql", "--input", str(read_only)]))

    def test_guard_pr_review_approve_value(self):
        for argv in (["pr", "review", "5", "--approve=true"], ["pr", "review", "5", "--approve=false"],
                     ["pr", "review", "5", "--approve"]):
            with self.subTest(argv=argv):
                self.assertTrue(guard.refusal(argv))

    def test_guard_label_whitespace(self):
        for argv in (["issue", "edit", "5", "--add-label", "needs-review ,bug"],
                     ["issue", "create", "--label= in-progress , bug"],
                     ["pr", "create", "--label", "bug , needs-review"]):
            with self.subTest(argv=argv):
                self.assertTrue(guard.refusal(argv))
        self.assertIsNone(guard.refusal(["issue", "edit", "5", "--add-label", " Needs-Triage "]))

    def test_guard_stdin_is_uninspectable_even_with_a_file_named_dash(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        (tmp / "-").write_text("{ viewer { login } }")
        cwd = os.getcwd()
        try:
            os.chdir(tmp)
            for argv in (["api", "graphql", "-F", "query=@-"], ["api", "graphql", "--input", "-"],
                         ["api", "graphql", "--input=-"]):
                with self.subTest(argv=argv):
                    self.assertTrue(guard.refusal(argv))
        finally:
            os.chdir(cwd)

    def test_guard_accepts_any_case_of_get(self):
        for m in ("get", "Get", "GET"):
            self.assertIsNone(guard.refusal(["api", "-X", m, "repos/o/r/issues/5"]))
            self.assertIsNone(guard.refusal(["api", "--method=" + m, "search/issues", "-f", "q=x"]))

    def test_guard_graphql_query_file(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        mutation = tmp / "query.graphql"
        mutation.write_text("mutation { mergePullRequest(input: {x: 1}) { clientMutationId } }")
        read_only = tmp / "viewer.graphql"
        read_only.write_text("{ viewer { login } }")
        self.assertTrue(guard.refusal(["api", "graphql", "-F", "query=@" + str(mutation)]))
        self.assertTrue(guard.refusal(["api", "graphql", "--field=query=@" + str(mutation)]))
        self.assertTrue(guard.refusal(["api", "graphql", "-F", "query=@" + str(tmp / "missing")]))
        self.assertIsNone(guard.refusal(["api", "graphql", "-F", "query=@" + str(read_only)]))
        cwd = os.getcwd()
        try:
            os.chdir(tmp)
            self.assertTrue(guard.refusal(["api", "graphql", "-F", "query=@query.graphql"]))
        finally:
            os.chdir(cwd)


    def test_guard_pr_create_status_label(self):
        for argv in (["pr", "create", "--label", "in-progress"], ["pr", "create", "--label=needs-review"]):
            with self.subTest(argv=argv):
                self.assertTrue(guard.refusal(argv))
        self.assertIsNone(guard.refusal(["pr", "create", "--label", "bug"]))

    def test_claude_hook_unwraps_wrappers_and_checks_unbalanced_quotes(self):
        hook = TPL / "tools/agents/guard/claude_pretooluse.py"

        def run(cmd):
            payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
            return subprocess.run([sys.executable, str(hook)], input=payload, text=True,
                                  capture_output=True).returncode

        for cmd in ("sudo gh pr merge 5", "timeout 60 gh pr merge 5", "env -u X gh pr merge 5",
                    "env A=b gh pr merge 5", "bash -c 'gh pr merge 5'", "sh -c 'gh pr merge 5'",
                    "xargs gh pr merge 5", "gh pr merge 5 'unbalanced"):
            with self.subTest(cmd=cmd):
                self.assertEqual(run(cmd), 2)
        for cmd in ("sudo git commit --no-verify -m x", "bash -c 'git commit -n -m x'",
                    "env A=b git push --no-verify origin x", "git commit --no-verify 'unbalanced"):
            with self.subTest(cmd=cmd):
                self.assertEqual(run(cmd), 2)
        for cmd in ("sudo gh issue view 5", "env A=b git push origin ticket/2-x"):
            with self.subTest(cmd=cmd):
                self.assertEqual(run(cmd), 0)

    def test_claude_hook_skips_timeout_and_xargs_options(self):
        hook = TPL / "tools/agents/guard/claude_pretooluse.py"

        def run(cmd):
            payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
            return subprocess.run([sys.executable, str(hook)], input=payload, text=True,
                                  capture_output=True).returncode

        for cmd in ("timeout -s KILL 60 gh pr merge 5", "timeout --signal=KILL 60 gh pr merge 5",
                    "timeout --kill-after=5 60 gh pr merge 5", "timeout --foreground 60 gh pr merge 5",
                    "timeout -v 60 gh pr merge 5", "xargs -I {} gh pr merge 5", "xargs -n 1 gh pr merge 5",
                    "xargs -0 -r -t gh pr merge 5"):
            with self.subTest(cmd=cmd):
                self.assertEqual(run(cmd), 2)
        for cmd in ("timeout -s KILL 60 gh issue view 5", "xargs -n 1 gh issue view 5"):
            with self.subTest(cmd=cmd):
                self.assertEqual(run(cmd), 0)

    def test_claude_hook_blocks_raw_merges(self):
        hook = TPL / "tools/agents/guard/claude_pretooluse.py"
        def run(cmd):
            payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
            return subprocess.run([sys.executable, str(hook)], input=payload, text=True, capture_output=True).returncode
        self.assertEqual(run("cd x && FOO=1 gh -R o/r pr merge 5"), 2)
        self.assertEqual(run("gh api graphql -f query='mutation{closeIssue(input:{issueId:\"x\"}){clientMutationId}}'"), 2)
        self.assertEqual(run("gh issue view 5 | head"), 0)
        self.assertEqual(run("python3 tools/agents/ticket.py merge 5"), 0)
        self.assertEqual(run("git add -A && git commit --no-verify -m x"), 2)
        self.assertEqual(run("git push origin ticket/2-x"), 0)
        payload = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": "x"}})
        self.assertEqual(subprocess.run([sys.executable, str(hook)], input=payload, text=True).returncode, 0)

    def make_repo(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        repo = tmp / "repo"
        repo.mkdir()
        git("init", "-q", cwd=repo)
        return tmp, repo

    def run_shim(self, repo, *argv, extra_env=None):
        """Run the real shim with a stand-in `gh` after it on PATH; returns the process."""
        real = repo.parent / "bin"
        real.mkdir(exist_ok=True)
        (real / "gh").write_text("#!/bin/sh\necho real-gh \"$@\"\n")
        (real / "gh").chmod(0o755)
        env = dict(os.environ, PATH=f"{TPL / 'tools/agents/guard'}{os.pathsep}{real}{os.pathsep}{os.environ['PATH']}")
        env.pop("TICKET_CONTRACT_CALL", None)
        env.pop("BATON_GH_LOG", None)
        env.update(extra_env or {})
        return subprocess.run([sys.executable, str(TPL / "tools/agents/guard/gh"), *argv], cwd=repo, env=env,
                              capture_output=True, text=True)

    def test_shim_records_the_path_route_for_every_worktree(self):
        tmp, repo = self.make_repo()
        git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x", cwd=repo)
        git("worktree", "add", "-q", str(tmp / "wt"), cwd=repo)
        marker = repo / ".git/baton-guard-seen-path"
        self.assertFalse(marker.exists())
        r = self.run_shim(tmp / "wt", "issue", "view", "5")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "real-gh issue view 5"))
        self.assertTrue(marker.exists(), "marker lands in the shared git common dir, not the worktree's")
        self.assertFalse((repo / ".git/baton-guard-seen-hook").exists())

    def test_shim_records_even_when_it_refuses(self):
        _, repo = self.make_repo()
        r = self.run_shim(repo, "pr", "merge", "5")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("gh guard: refused", r.stderr)
        self.assertTrue((repo / ".git/baton-guard-seen-path").exists())

    def test_shim_logs_one_line_with_the_right_fields(self):
        _, repo = self.make_repo()
        log = repo / "gh.log"
        env = {"BATON_GH_LOG": str(log), "TICKET_CONTRACT_CALL": "1"}
        r = self.run_shim(repo, "issue", "view", "5", "--json", "number", extra_env=env)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "real-gh issue view 5 --json number"))
        lines = log.read_text().splitlines()
        self.assertEqual(len(lines), 1)
        entry = json.loads(lines[0])
        self.assertIsInstance(entry["t"], float)
        self.assertGreater(entry["t"], 1_000_000_000)
        self.assertEqual(entry["api"], "graphql")
        self.assertEqual(entry["cmd"], "issue view 5")
        self.assertIsInstance(entry["pid"], int)
        self.assertGreater(entry["pid"], 0)
        self.assertEqual(entry["caller"], "ticket.py")

    def test_shim_logs_the_agent_caller_and_rest_api(self):
        _, repo = self.make_repo()
        log = repo / "gh.log"
        r = self.run_shim(repo, "api", "repos/o/r/issues", extra_env={"BATON_GH_LOG": str(log)})
        self.assertEqual(r.returncode, 0)
        entry = json.loads(log.read_text().splitlines()[0])
        self.assertEqual(entry["api"], "rest")
        self.assertEqual(entry["caller"], "agent")
        self.assertEqual(entry["cmd"], "api repos/o/r/issues")

    def test_shim_writes_nothing_when_the_log_variable_is_unset(self):
        _, repo = self.make_repo()
        self.assertEqual(self.run_shim(repo, "issue", "view", "5").returncode, 0)
        self.assertFalse((repo / "gh.log").exists())

    def test_gh_log_api_classification(self):
        cases = [
            (["api", "repos/o/r/issues"], "rest"),
            (["api", "-H", "Accept: application/vnd.github+json", "repos/o/r/issues/5"], "rest"),
            (["-R", "o/r", "api", "repos/o/r/issues"], "rest"),
            (["api", "graphql", "-f", "query={viewer{login}}"], "graphql"),
            (["api", "-H", "Accept: x", "graphql", "-f", "query={viewer{login}}"], "graphql"),
            (["issue", "view", "5"], "graphql"),
            (["pr", "list", "--state", "all"], "graphql"),
            (["repo", "view"], "graphql"),
            (["label", "list"], "graphql"),
        ]
        for argv, want in cases:
            with self.subTest(argv=argv):
                self.assertEqual(guard.gh_api_kind(argv), want)

    def test_a_failed_log_write_never_fails_the_command(self):
        _, repo = self.make_repo()
        directory = repo / "nowhere"
        directory.mkdir()
        r = self.run_shim(repo, "issue", "view", "5", extra_env={"BATON_GH_LOG": str(directory)})
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "real-gh issue view 5"))

    def test_hook_records_the_hook_route_from_the_payload_cwd(self):
        _, repo = self.make_repo()
        hook = TPL / "tools/agents/guard/claude_pretooluse.py"
        for payload in (json.dumps({"tool_name": "Edit", "cwd": str(repo), "tool_input": {}}), "not json"):
            (repo / ".git/baton-guard-seen-hook").unlink(missing_ok=True)
            r = subprocess.run([sys.executable, str(hook)], input=payload, cwd=repo, text=True, capture_output=True)
            self.assertEqual(r.returncode, 0)
            self.assertTrue((repo / ".git/baton-guard-seen-hook").exists(), payload)
        self.assertFalse((repo / ".git/baton-guard-seen-path").exists())

    def test_marker_failures_never_fail_a_command(self):
        tmp, repo = self.make_repo()
        with mock.patch.object(Path, "touch", side_effect=PermissionError("read-only")):
            guard.record_seen("path", str(repo))                    # swallowed
        (tmp / "odd").mkdir()
        (tmp / "odd/.git").write_text("garbage, not a gitdir pointer\n")
        guard.record_seen("path", str(tmp / "odd"))                 # unreadable .git file: swallowed
        r = self.run_shim(tmp / "odd", "issue", "view", "5")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "real-gh issue view 5"))
        hook = TPL / "tools/agents/guard/claude_pretooluse.py"
        for cmd, rc in (("gh issue view 5", 0), ("gh pr merge 5", 2)):
            payload = json.dumps({"tool_name": "Bash", "cwd": str(tmp / "odd"), "tool_input": {"command": cmd}})
            self.assertEqual(subprocess.run([sys.executable, str(hook)], input=payload, text=True,
                                            capture_output=True).returncode, rc, cmd)

    def test_global_rule_conflicts_detected(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "ws/.claude").mkdir(parents=True)
        (tmp / "ws/.claude/CLAUDE.md").write_text("Approve → comment; the human merges.\n")
        repo = tmp / "ws/demo"; repo.mkdir()
        found = setup.global_rule_conflicts(repo)
        self.assertTrue(any("the human merges" in f for f in found))
        (tmp / "ws/.claude/CLAUDE.md").write_text(setup.GOVERNS_LINE + "\nApprove → comment; the human merges.\n")
        self.assertFalse([f for f in setup.global_rule_conflicts(repo) if str(tmp) in f])
        shutil.rmtree(tmp)


class SessionStart(unittest.TestCase):
    """Hooks may be blocked by policy, so the check is an explicit first step in harness-agnostic files."""
    CMD = "python3 tools/agents/setup check --quick"

    def test_every_session_starts_with_the_quick_check_without_hooks(self):
        for p in (TPL / "AGENTS.md", TPL / "docs/agents/orchestrator.md"):
            with self.subTest(file=p.name):   # the command lives in bt-work only; these point to it
                self.assertIn("bt-work", p.read_text())
        router = (TPL / "skills/bt-work/SKILL.md").read_text()
        block = router.split("## Session start", 1)[1].split("| Situation", 1)[0]
        self.assertIn(self.CMD, block)

    def test_router_has_one_numbered_session_start_for_both_roles(self):
        router = (TPL / "skills/bt-work/SKILL.md").read_text()
        block = " ".join(router.split("## Session start", 1)[1].split("| Situation", 1)[0].split())
        for phrase in ("1. **Both roles:** run", "2. **Orchestrator:**", "3. **Implementer:**",
                       "Roles:", "orchestrator.md", "ticket.py next --role implementer", "ticket.py claim <n>"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, block)
        table = router.split("| Situation", 1)[1]
        self.assertNotIn("Starting any session", table)
        self.assertEqual(table.lower().count("small change"), 1)
        situations = [l.split("|")[1].strip() for l in table.splitlines() if l.startswith("|")][2:]
        self.assertEqual(len(situations), len(set(situations)), "a situation appears twice in the router")

    def test_agents_points_to_the_block_and_stays_short(self):
        text = (TPL / "AGENTS.md").read_text()
        self.assertNotIn("Don't add rules here", text)
        self.assertIn("**Session start** block", text)
        self.assertIn("Hand reading, searching, building and reviewing to fresh", text)
        self.assertIn("200 words or fewer", text)
        self.assertIn("Post a Report when `next` says Checkpoint due", " ".join(text.split()))
        self.assertIn("state your role, model and effort", " ".join(text.split()).lower())
        self.assertIn("`Roles:`", text)
        self.assertLess(len(text.split()), 380)

    def test_docs_do_not_claim_the_hook_alone_protects_claude_code(self):
        readme = (MASTER / "README.md").read_text()
        self.assertNotIn("The guard is active in Claude Code", readme)
        self.assertIn("settings.local.json", readme)
        project_md = (TPL / "docs/agents/project.md").read_text()
        self.assertIn("settings.local.json", project_md)
        self.assertIn("PATH", project_md)


class LlmCentricDocs(unittest.TestCase):
    """What is always enforced lives in code; judgement goes to a fresh, short-briefed context."""

    def doc(self, rel):
        return " ".join((TPL / rel).read_text().split())

    def test_orchestrator_reviews_in_a_fresh_context_in_both_modes(self):
        text = self.doc("docs/agents/orchestrator.md")
        for phrase in ("Every PR that needs an `Approved` is reviewed by a fresh reviewer",
                       "the batch PR is the one reviewed",
                       "in single-session mode and in two-harness mode alike",
                       "Never review in your own context",
                       "use the role's `agent_file` from `project.json` when set"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        self.assertLess(text.index("Housekeeping before the loop"),
                        text.index("Loop on `ticket.py next --role orchestrator`"))

    def test_build_leads_with_the_receipt_and_self_checks_before_verify(self):
        text = (TPL / "docs/agents/steps/build.md").read_text()
        first = next(l for l in text.splitlines()[1:] if l.strip())
        self.assertEqual(first, "Done means a passing verify receipt on the pushed head; "
                                "`handoff done` refuses without one.")
        self.assertLess(text.index("**self-check**"), text.index("**Verify**"))
        self.assertIn("After any fix", text)
        self.assertIn("Paste the real command output", text)

    def test_review_uses_a_fresh_reviewer_and_approves_a_head(self):
        text = self.doc("docs/agents/steps/review.md")
        for phrase in ("Use a fresh reviewer every time",
                       "in single-session mode and in two-harness mode",
                       "reads the diff and runs the product code on its own inputs",
                       "returns 200 words or fewer, with verify and the",
                       "approved --head <sha> --file <evidence>"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_sub_agent_briefs_carry_the_ticket_body(self):
        line = ("Paste the ticket's or spec's body into the brief; "
                "a sub-agent may not be able to read GitHub.")
        for rel in ("docs/agents/orchestrator.md",):
            with self.subTest(doc=rel):
                self.assertIn(line, self.doc(rel))

    def test_failure_ladder_switches_to_the_hard_role(self):
        text = self.doc("docs/agents/steps/failure-ladder.md")
        for phrase in ("From the first ladder on, the ticket runs at the hard role",
                       "`roles.implementer.hard`", "single-session mode", "hard role's model and effort",
                       "not in `AGENTS.md`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        self.assertNotIn("hard", self.doc("AGENTS.md").lower())

    def test_diagnosis_only_diagnoses_and_tried_counts_attempts(self):
        ladder = self.doc("docs/agents/steps/failure-ladder.md")
        bugs = self.doc("docs/agents/steps/bugs.md")
        for phrase in ("It only diagnoses", "returns 200 words or fewer",
                       "the command that reproduces the bug", "root fix",
                       "No sub-agents in this harness", "`ticket.py tried <n> --file <f>`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, ladder)
        self.assertIn("`ticket.py tried <n> --file <f>`", bugs)
        self.assertIn("`steps/failure-ladder.md` step 1", bugs)
        self.assertIn("as its step 2 says", bugs)
        for phrase in ("Start when", "counts attempts from the claim",
                       "the claimant makes the fix", "records every attempt"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, ladder)
        self.assertIn("the claimant writes the failing test", bugs)

    def test_batch_uses_the_frontier_and_its_own_merge(self):
        text = self.doc("docs/agents/steps/batch.md")
        for phrase in ("`merge --batch` runs verify itself", "ticket.py batch next <spec>",
                       "your own ticket's PR", "No sub-agents in this harness",
                       "one at a time", "fresh session for each `Build #n` job"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_no_merger_subagent_wording_anywhere(self):
        for p in TPL.rglob("*.md"):
            with self.subTest(file=str(p.relative_to(TPL))):
                text = re.sub(r"<!--.*?-->", "", p.read_text(), flags=re.S)   # provenance notes may say what was dropped
                self.assertNotIn("merger subagent", text.lower())

    def test_templates_show_a_filled_example_that_lint_still_ignores(self):
        handoff = (TPL / "docs/agents/templates/handoff.md").read_text()
        pr = (TPL / "docs/agents/templates/pr.md").read_text()
        report = (TPL / "docs/agents/templates/report.md").read_text()
        for name, text in (("handoff", handoff), ("pr", pr), ("report", report)):
            with self.subTest(name=name):
                self.assertIn("## Filled example", text)
                self.assertIn("```", text)
        self.assertIn("**Next:** Review PR #42", handoff)
        self.assertIn("FAILED (failures=1)", pr)
        self.assertIn("Ran 41 tests in 0.31s", pr)
        self.assertTrue(ticket.lint_pr(pr), "the blank PR template must still fail lint")
        self.assertTrue(ticket.lint_handoff(handoff), "the blank handoff must still fail lint")

    def test_reporting_hands_off_to_a_fresh_context(self):
        self.assertIn("A Report is the handoff to a fresh context",
                      self.doc("docs/agents/reporting.md"))

    def test_audit_doc_rules_agree_with_the_code(self):
        """The audit's wrong rules and cross-references, each fixed in one place."""
        cases = {
            "docs/agents/steps/failure-ladder.md": [
                "the count restarts after each `Ladder` note",
                "ticket.py note <n> --keyword Ladder --file <f>",
            ],
            "docs/agents/steps/after.md": [
                'When `next` says "Retro due"', "run `bt-retro` in a fresh sub-agent",
                'When `next` says "Checkpoint due"', "post your Report", "and keep working",
            ],
            "docs/agents/steps/batch.md": [
                "`orchestrator.md` step 4", "failure-ladder step 2",
                "hands the batch to one implementer", "signed `implementer#1`",
                "A sub-agent never starts sub-agents",
            ],
            "docs/agents/contract.md": [
                "| Tried (claimant only) | `ticket.py tried <n> --file <f>`",
                "| Batch frontier | `ticket.py batch next <spec>`",
                "| Verify receipt | `job.py verify`",
                "| Wait for verify | `job.py wait verify --max 9m`",
                "the head has a passing verify receipt, or `merge` runs verify itself",
                "no `Approved` needed in a batch",
                "a fresh reviewer's findings",
                "(in a batch, the implementer merges its own PR)",
            ],
            "docs/agents/steps/review.md": [
                "the orchestrator posts the verdict from a fresh reviewer's findings",
            ],
            "docs/agents/steps/ship.md": [
                "run `bt-code-review` in a fresh reviewer sub-agent",
            ],
            "docs/agents/steps/planning.md": [
                "More than one spec's worth of decisions",
                "the lint limits apply to slice and bug tickets",
                "For a new project (`setup_mode` new in `docs/agents/project.json`), once the stack is chosen, have "
                "the owner name any tools, engines, testing setups or services agents will need, and record them in "
                "the verify command (`verify_command` in `docs/agents/project.json`); the allowlist change goes "
                "through setup (`python3 tools/agents/setup` in a setup PR), since only setup edits "
                "permission files.",
            ],
            "docs/agents/steps/housekeeping.md": [
                'at session start, and again whenever `next` says "Housekeeping due"',
            ],
            "docs/agents/orchestrator.md": [
                "Merge: `ticket.py merge` (in a batch, the implementer merges its own PR)",
            ],
            "docs/agents/issue-tracker.md": ["Read by the bt- skills"],
            "docs/agents/templates/handoff.md": [".work/tickets/42/findings.md"],
            "docs/agents/steps/build.md": [
                "in a fresh sub-agent when the harness has sub-agents, inline otherwise",
            ],
            "skills/bt-pr/SKILL.md": ["build.md step 8"],
            "skills/bt-wayfinder/SKILL.md": [
                "more than one spec's worth of decisions",
            ],
            "docs/agents/templates/report.md": [
                "open a fresh interactive session as orchestrator",
                'PATH="<guard dir>:$PATH" <interactive launch line>',
            ],
        }
        for rel, phrases in cases.items():
            text = self.doc(rel)
            for phrase in phrases:
                with self.subTest(file=rel, phrase=phrase):
                    self.assertIn(" ".join(phrase.split()), " ".join(text.split()))


class NoGuessFixes(unittest.TestCase):
    """The 6.10 stuck pilot: a bug that couldn't be reproduced here was 'reproduced' with a mock of the suspected
    cause, guess-fixed, and the guess added a new bug."""

    def test_a_faked_cause_is_not_a_loop(self):
        text = (TPL / "skills/bt-diagnosing-bugs/SKILL.md").read_text()
        self.assertIn("Mock what surrounds the bug, never the fault itself.", text)
        self.assertIn("you cannot build a loop: stuck.", text)

    def test_an_unreachable_reporter_and_missing_environment_go_to_the_owner(self):
        text = (TPL / "skills/bt-triage/EDGE-CASES.md").read_text()
        self.assertIn("don't file a bug ticket: move the issue to `needs-info`", text)


class DocsNameRealScripts(unittest.TestCase):
    """A doc that names a missing script sends every agent to a command that fails (mutation run, 6.11)."""

    def test_every_tools_agents_script_named_in_the_docs_exists(self):
        files = [*TPL.rglob("*.md"), *(MASTER / "skills").rglob("*.md"), MASTER / "README.md"]
        named = {(f, m) for f in files for m in re.findall(r"tools/agents/([\w/.-]+?\.py)\b", f.read_text())}
        self.assertTrue(named, "the docs name the scripts")
        missing = sorted(f"{f.relative_to(MASTER)}: {m}" for f, m in named
                         if not (TPL / "tools/agents" / m).is_file())
        self.assertEqual(missing, [])


class LocalMirror(unittest.TestCase):
    """The disposable copy: REST deltas from the fake, gh-shaped reads for ticket.py."""

    def setUp(self):
        self.g = FakeGitHub()
        self.root = Path(tempfile.mkdtemp()) / "workspace" / "demo"
        (self.root / "docs/agents").mkdir(parents=True)
        self.runner = FakeGitHubRunner(self.g)

    def ctx(self, project=None):
        c = ticket.Ctx.__new__(ticket.Ctx)
        c.root, c.r, c.sig = self.root, self.runner, "orchestrator"
        c.labels, c.project = LABELS, {"main_branch": "main"} if project is None else project
        return c

    def file_issue(self, title="A ticket", body=None):
        self.runner.run(["gh", "issue", "create", "--title", title, "--body-file", "-"],
                        input=body or SLICE)
        return self.g.next - 1

    def test_full_sync_then_delta_picks_up_a_comment_a_label_and_an_issue(self):
        n = self.file_issue()
        m = mirror.sync(self.runner, "o/demo", root=self.root)
        self.assertEqual([i["number"] for i in m.issues("all")], [n])
        self.assertEqual(m.issue(n)["comments"], [])
        self.g.raw_comment(n, "A note")
        self.g.raw_label(n, "in-progress")
        m = mirror.sync(self.runner, "o/demo", root=self.root)
        issue = m.issue(n)
        self.assertEqual([c["body"] for c in issue["comments"]], ["A note"])
        self.assertIn("in-progress", [l["name"] for l in issue["labels"]])
        n2 = self.file_issue("Another ticket")
        m = mirror.sync(self.runner, "o/demo", root=self.root)
        self.assertEqual(sorted(i["number"] for i in m.issues("all")), [n, n2])

    def test_a_delta_sync_asks_github_only_for_changes(self):
        # A delta sync must send `since=`, or it re-downloads the whole tracker each time.
        n = self.file_issue()
        mirror.sync(self.runner, "o/demo", root=self.root)
        self.g.raw_comment(n, "A note")
        real, calls = self.runner.run_result, []

        def spy(args, input=None, env_extra=None):
            calls.append(" ".join(args))
            return real(args, input, env_extra)
        self.runner.run_result = spy
        mirror.sync(self.runner, "o/demo", root=self.root)
        lists = [c for c in calls if "/issues?" in c and "per_page=1" not in c or "/issues/comments?" in c]
        self.assertTrue(lists, calls)
        self.assertTrue(all("since=" in c for c in lists), lists)

    def test_304_means_no_delta_fetch(self):
        self.file_issue()
        mirror.sync(self.runner, "o/demo", root=self.root)
        real = self.runner.run_result
        calls = []

        def counted(args, input=None, env_extra=None):
            calls.append(args)
            return real(args, input, env_extra)

        self.runner.run_result = counted
        mirror.sync(self.runner, "o/demo", root=self.root)
        self.assertEqual(len([c for c in calls if "gh" == c[0] and "api" in c]), 1)
        self.assertTrue(calls[0][1:3] == ["api", "-i"])         # only the conditional probe
        self.assertEqual(self.g.probes, 2)

    def test_readers_return_gh_shaped_fields(self):
        n = self.file_issue("Fix it")
        self.g.raw_label(n, "in-progress")
        self.g.raw_comment(n, "Claimed\n\n— implementer")
        head = self.g.commit("ticket/1-fix")
        pr = self.g.open_pr("Fix", "Closes #1\n\nPart of #1", "ticket/1-fix", "main")
        self.g.heads["ticket/1-fix"] = head
        m = mirror.sync(self.runner, "o/demo", root=self.root)
        issue = m.issue(n)
        self.assertEqual(issue["state"], "OPEN")
        self.assertEqual(issue["createdAt"], self.g.items[n]["createdAt"])
        self.assertEqual(issue["comments"][0]["createdAt"], self.g.items[n]["comments"][0]["createdAt"])
        self.assertEqual(issue["labels"][0]["name"], "in-progress")
        row = next(p for p in m.prs("all") if p["number"] == pr)
        self.assertEqual((row["headRefName"], row["headRefOid"], row["baseRefName"]),
                         ("ticket/1-fix", head, "main"))
        self.assertIsNone(row["mergedAt"])
        self.assertEqual(row["state"], "OPEN")

    def test_two_syncs_at_once_do_not_corrupt_the_copy(self):
        self.file_issue()
        self.g.raw_comment(1, "A note")

        def run():
            return mirror.sync(FakeGitHubRunner(self.g), "o/demo", root=self.root)

        with mock.patch.object(mirror, "mirror_path", return_value=mirror.mirror_path(self.root)):
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: run(), range(2)))
        self.assertEqual(results[0].stats()["comments"], 1)
        self.assertEqual(results[1].issues("all")[0]["comments"][0]["body"], "A note")

    def test_rebuild_refetches_and_drops_deletions(self):
        n = self.file_issue()
        mirror.sync(self.runner, "o/demo", root=self.root)
        del self.g.items[n]                         # `since` cannot see a deletion
        self.g.tick()
        self.assertEqual(len(mirror.sync(self.runner, "o/demo", root=self.root).issues("all")), 1)
        self.assertEqual(mirror.rebuild(self.runner, "o/demo", root=self.root).issues("all"), [])

    def test_fallback_when_sync_raises(self):
        ctx = self.ctx()

        class Gh:
            def json(self, args):
                if args[:3] == ["gh", "repo", "view"]:
                    return {"nameWithOwner": "o/demo"}
                return [{"number": 7}]

            def run(self, args, check=True, **kw):
                return "https://github.com/o/demo.git\n"   # git remote get-url origin

            def run_result(self, args, **kw):
                raise AssertionError("no gh api calls expected on fallback")

        ctx.r = Gh()
        err = io.StringIO()
        with mock.patch.object(mirror, "sync", side_effect=mirror.MirrorError("offline")), \
                contextlib.redirect_stderr(err):
            rows = ctx.mirror_or_gh(lambda m: m.issues("open"), ["gh", "issue", "list", "--state", "open"])
        self.assertEqual(rows, [{"number": 7}])
        self.assertIn("tracker copy unavailable", err.getvalue())
        self.assertIn("offline", err.getvalue())

    def test_baton_mirror_zero_and_project_switch_turn_the_copy_off(self):
        ctx = self.ctx()
        with mock.patch.dict(os.environ, {"BATON_MIRROR": "0"}), \
                mock.patch.object(mirror, "sync", side_effect=AssertionError("must not sync")):
            self.assertFalse(ctx.mirror_enabled())
            self.assertIsNone(ctx.tracker())
        self.assertFalse(self.ctx({"mirror": False}).mirror_enabled())

    def test_sync_status_and_rebuild_command(self):
        self.file_issue()
        ctx = self.ctx()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ticket.cmd_sync(ctx, argparse.Namespace(rebuild=True, status=False))
        self.assertEqual(rc, 0)
        self.assertIn("1 issues", out.getvalue())
        with contextlib.redirect_stdout(out):
            ticket.cmd_sync(ctx, argparse.Namespace(rebuild=False, status=True))
        self.assertIn("last sync", out.getvalue())

    def test_a_corrupt_copy_falls_back_to_gh_lists(self):
        self.file_issue()
        p = mirror.mirror_path(self.root)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("not a sqlite database")
        ctx = self.ctx()
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertIsNone(ctx.tracker())
            rows = ctx.mirror_or_gh(lambda m: m.issues("open"),
                                    ["gh", "issue", "list", "--state", "open"])
        self.assertEqual(len(rows), 1)
        self.assertIn("tracker copy unavailable", err.getvalue())

    def test_a_reader_failure_falls_back_to_gh_lists(self):
        self.file_issue()
        ctx = self.ctx()
        m = mock.Mock()
        m.issues.side_effect = sqlite3.OperationalError("database is locked")
        with mock.patch.object(ctx, "tracker", return_value=m), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            rows = ctx.mirror_or_gh(lambda x: x.issues("open"),
                                    ["gh", "issue", "list", "--state", "open"])
        self.assertEqual(len(rows), 1)
        self.assertIn("tracker copy unreadable", err.getvalue())

    def test_a_probe_403_with_304_in_its_headers_is_not_unchanged(self):
        with mock.patch.object(self.runner, "run_result",
                               side_effect=lambda args, **kw: (1, "HTTP/2.0 403 Forbidden\nX-Cache: 304\n\n", "denied")):
            with self.assertRaisesRegex(mirror.MirrorError, "tracker probe failed"):
                mirror.probe(self.runner, "o/demo", root=self.root)
        with mock.patch.object(self.runner, "run_result",
                               side_effect=lambda args, **kw: (1, "HTTP/2.0 304 Not Modified\n\n", "")):
            self.assertIs(mirror.probe(self.runner, "o/demo", root=self.root).stamp, mirror.UNCHANGED)

    def test_an_empty_repo_syncs_once_then_stops_fetching(self):
        mirror.sync(self.runner, "o/demo", root=self.root)
        calls = []
        real = self.runner.run_result

        def spy(args, input=None, env_extra=None):
            calls.append(" ".join(args))
            return real(args, input, env_extra)

        self.runner.run_result = spy
        m = mirror.sync(self.runner, "o/demo", root=self.root)
        self.assertEqual(m.issues("all"), [])
        fetches = [c for c in calls if "/issues?" in c and "per_page=1" not in c]
        self.assertEqual(fetches, [], "a synced empty repo must not re-fetch on every call")

    def test_a_failed_probe_forgets_the_old_snapshot(self):
        ctx = self.ctx()
        ctx._tracker = object()
        with mock.patch.object(mirror, "probe", side_effect=mirror.MirrorError("offline")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(ticket.latest_update(ctx))
        self.assertIsNone(ctx._tracker, "the next full check must re-sync, not read a stale copy")

    def test_network_reads_happen_outside_the_write_transaction(self):
        self.file_issue()
        real_connect, real_run = mirror._connect, self.runner.run_result
        state = {"in_tx": False}

        class Conn:
            def __init__(self, inner):
                self.inner = inner

            def execute(self, sql, *a):
                if "BEGIN" in sql:
                    state["in_tx"] = True
                return self.inner.execute(sql, *a)

            def commit(self):
                state["in_tx"] = False
                return self.inner.commit()

            def __getattr__(self, name):
                return getattr(self.inner, name)

        def run(args, **kw):
            self.assertFalse(state["in_tx"], f"gh called while the write lock is held: {args}")
            return real_run(args, **kw)

        with mock.patch.object(mirror, "_connect", lambda path: Conn(real_connect(path))), \
                mock.patch.object(self.runner, "run_result", run):
            mirror.sync(self.runner, "o/demo", root=self.root)


class MaintainingNumbers(unittest.TestCase):
    def test_always_loaded_layer_stays_capped(self):
        w = lambda p: len(Path(p).read_text().split())
        # 680 is bt-work's count at 6.3 (660) plus the allowed 20-word headroom.
        # 7.15 added the Owner bullet (+43 words), so 340 became 380.
        self.assertLessEqual(w(TPL / "AGENTS.md") + w(TPL / "CLAUDE.md"), 380)
        self.assertLessEqual(w(TPL / "skills/bt-work/SKILL.md"), 680)

    def test_word_counts_are_current(self):
        w = lambda p: len(Path(p).read_text().split())
        table = (MASTER / "MAINTAINING.md").read_text()
        steps = [w(p) for p in (TPL / "docs/agents/steps").glob("*.md")]
        skills = sorted((w(p / "SKILL.md"), p.name) for p in (TPL / "skills").iterdir()
                        if p.is_dir() and p.name != "bt-work")
        expected = [
            f"| Always | {w(TPL / 'AGENTS.md') + w(TPL / 'CLAUDE.md'):,} |",
            f"| Starting any work | {w(TPL / 'skills/bt-work/SKILL.md'):,} |",
            f"| {min(steps):,}–{max(steps):,} each ({len(steps)} files) |",
            f"{skills[0][0]:,} ({skills[0][1]}) to {skills[-1][0]:,} ({skills[-1][1]})",
            f"| Orchestrator only | {w(TPL / 'docs/agents/orchestrator.md'):,} |",
            f"| Looking up a GitHub rule | {w(TPL / 'docs/agents/contract.md'):,} |",
            f"| Never | {w(MASTER / 'DESIGN.md'):,} |",
        ]
        for e in expected:
            with self.subTest(expected=e):
                self.assertIn(e, table, "MAINTAINING.md word counts are stale; recompute them")


class MutationTargets(unittest.TestCase):
    @unittest.skipIf(os.environ.get("BATON_MUTANT"), "inside a mutant its own target is changed")
    def test_every_break_finds_its_target_text_once(self):
        import mutation_check
        for name, rel, old, _new in mutation_check.MUTATIONS:
            with self.subTest(name=name):
                self.assertEqual((MASTER / rel).read_text().count(old), 1, "fix the mutation's target text")


class TestHygiene(unittest.TestCase):
    """Tests leave nothing in the system temp dir, even when a run is killed."""

    def test_every_test_module_imports_the_temp_root_first(self):
        for p in sorted((MASTER / "tests").glob("test_*.py")) + [MASTER / "tests/mutation_check.py"]:
            with self.subTest(module=p.name):
                import ast
                first = next(n for n in ast.parse(p.read_text()).body if isinstance(n, (ast.Import, ast.ImportFrom)))
                self.assertEqual([a.name for a in first.names], ["_tmp"], f"{p.name} must import _tmp before anything else")

    def test_temp_root_is_per_process_and_sweeps_dead_ones(self):
        import _tmp
        self.assertEqual(tempfile.gettempdir(), _tmp.ROOT)
        self.assertEqual(os.environ["TMPDIR"], _tmp.ROOT)
        base = Path(tempfile.mkdtemp())
        dead = base / "baton-tests-999999999-x"; live = base / f"baton-tests-{os.getpid()}-x"; other = base / "keep"
        for d in (dead, live, other):
            (d / "sub").mkdir(parents=True)
        (dead / _tmp.LOCK_NAME).write_text("")           # a finished run's root: lock file, nobody holding it
        _tmp.sweep_stale(str(base))
        self.assertFalse(dead.exists())
        self.assertTrue(live.exists() and other.exists())

    @unittest.skipUnless(sys.platform != "win32", "flock")
    def test_temp_sweep_respects_a_held_lock_whatever_the_pid_says(self):
        import fcntl
        import _tmp
        base = Path(tempfile.mkdtemp())
        held, free = base / "baton-tests-999999998-a", base / "baton-tests-999999999-b"
        for d in (held, free):
            d.mkdir()
            (d / _tmp.LOCK_NAME).write_text("")
        with open(held / _tmp.LOCK_NAME) as f:
            fcntl.flock(f, fcntl.LOCK_EX)           # a live run in another pid namespace
            _tmp.sweep_stale(str(base))
        self.assertTrue(held.exists(), "a locked root is a live run")
        self.assertFalse(free.exists())

    @unittest.skipUnless(sys.platform != "win32", "flock")
    def test_temp_sweep_never_removes_a_root_without_a_lock_file_or_one_still_being_made(self):
        import _tmp
        base = Path(tempfile.mkdtemp())
        unlocked, starting = base / "baton-tests-999999998-a", base / "baton-tests-init-999999999-b"
        for d in (unlocked, starting):
            d.mkdir()
        _tmp.sweep_stale(str(base))
        self.assertTrue(unlocked.exists(), "no lock file yet: its owner may be mid-creation")
        self.assertTrue(starting.exists())


class Receipts(unittest.TestCase):
    """ticket.py reads the same receipts job.py writes; only a clean pass counts."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        (self.root / "docs/agents").mkdir(parents=True)
        (self.root / "docs/agents/project.json").write_text(json.dumps({"verify_command": "pytest -q"}))
        self.sha = "a" * 40

    def put(self, **overrides):
        rec = {"sha": self.sha, "command": "pytest -q", "exit": 0, "dirty": False,
               "finished": "2026-11-21T00:00:00+00:00", "last_line": "41 passed", "worktree": str(self.root)}
        rec.update(overrides)
        ticket.write_receipt(self.root, rec)
        return rec

    def test_only_a_clean_zero_exit_passes(self):
        self.assertIsNone(ticket.passing_receipt(self.root, self.sha))
        self.put()
        self.assertEqual(ticket.passing_receipt(self.root, self.sha[:7])["last_line"], "41 passed")
        self.put(exit=3)
        self.assertIsNone(ticket.passing_receipt(self.root, self.sha))
        self.put(exit=0, dirty=True)
        self.assertIsNone(ticket.passing_receipt(self.root, self.sha))
        self.put(exit=0, dirty=False)
        self.assertIsNotNone(ticket.passing_receipt(self.root, self.sha))

    def test_a_missing_or_unreadable_receipt_is_none(self):
        self.assertIsNone(ticket.passing_receipt(self.root, None))
        self.assertIsNone(ticket.passing_receipt(self.root, "b" * 40))
        (ticket.receipts_dir(self.root) / "c.json").write_text("not json")
        self.assertIsNone(ticket.read_receipt(self.root, "c"))

    def test_a_receipt_for_another_command_does_not_pass(self):
        self.put(command="echo unrelated")
        self.assertIsNone(ticket.passing_receipt(self.root, self.sha),
                          "a passing receipt only proves the command it ran")
        self.put(command="  pytest   -q  ")
        self.assertIsNotNone(ticket.passing_receipt(self.root, self.sha), "whitespace is normalised")

    def test_no_verify_command_means_no_receipt_can_pass(self):
        self.put()
        (self.root / "docs/agents/project.json").write_text(json.dumps({"verify_command": ""}))
        self.assertIsNone(ticket.passing_receipt(self.root, self.sha))


# ---------------------------------------------------------------- skills


SKILLS = TPL / "skills"
SKILLS_CFG = json.loads((TPL / "docs/agents/skills.json").read_text())
OWNER_COMMANDS = ["bt-think", "bt-plan", "bt-build", "bt-fix", "bt-review", "bt-ship", "bt-status",
                  "bt-resume", "bt-architecture"]
COMMANDS = set(ticket.build_parser()._subparsers._group_actions[0].choices)


def frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    return dict(re.findall(r"^(\w[\w-]*):\s*(.*)$", m.group(1), re.M)) if m else {}


class Skills(unittest.TestCase):
    def test_ours_listed_match_folders(self):
        dirs = {p.name for p in SKILLS.iterdir() if p.is_dir()}
        self.assertEqual(dirs, set(SKILLS_CFG["ours"]))

    def test_each_skill_is_callable_and_traceable(self):
        for name in SKILLS_CFG["ours"]:
            text = (SKILLS / name / "SKILL.md").read_text()
            fm = frontmatter(text)
            with self.subTest(skill=name):
                self.assertEqual(fm.get("name"), name)
                self.assertTrue(fm.get("description"))
                if name == "bt-wait-what" or name in OWNER_COMMANDS:
                    self.assertEqual(fm.get("disable-model-invocation"), "true")
                else:
                    self.assertNotIn("disable-model-invocation", text)
                if name != "bt-work" and name not in OWNER_COMMANDS:
                    self.assertRegex(text, r"Derived from mattpocock/skills .* \(computedHash [0-9a-f]{12}\)")

    def test_no_references_to_superseded_or_excluded_skills(self):
        names = SKILLS_CFG["superseded"] + SKILLS_CFG["excluded"]
        alt = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
        # A skill reference: the Skill tool, "the X skill", "skill X", or a /slash command.
        bare = re.compile(r"(?:Skill tool (?:with|for) [\"`]|skills? [\"`])(" + alt + r")[\"`]"
                          r"|[\"`](" + alt + r")[\"`] skill\b"
                          r"|(?<![\w./-])/(" + alt + r")\b(?![./-])")
        docs = list(SKILLS.rglob("*.md")) + list((TPL / "docs/agents").rglob("*.md")) + [TPL / "AGENTS.md"]
        # Example ticket text and the attribution note name things on purpose.
        exempt = {"skills/bt-triage/AGENT-BRIEF.md", "skills/bt-pr/CREDITS.md"}
        for p in docs:
            if str(p.relative_to(TPL)) in exempt:
                continue
            hits = [h for t in bare.findall(p.read_text()) for h in t if h]
            with self.subTest(file=str(p.relative_to(TPL))):
                self.assertEqual(hits, [], f"bare references to Matt's originals: {hits}")

    def test_no_tmp_in_skills(self):
        for p in SKILLS.rglob("SKILL.md"):
            with self.subTest(file=str(p.relative_to(TPL))):
                text = re.sub(r"never `/tmp`|not `/tmp`|never /tmp", "", p.read_text())
                self.assertNotRegex(text, r"(?<![\w.])/tmp\b|\$TMPDIR")

    def test_paths_and_commands_exist(self):
        docs = list(SKILLS.rglob("*.md")) + list((TPL / "docs/agents").rglob("*.md")) + [TPL / "AGENTS.md"]
        for p in docs:
            text = p.read_text()
            for ref in re.findall(r"`((?:docs/agents/|steps/|templates/)[\w./-]+\.(?:md|json))`", text):
                path = TPL / ref if ref.startswith("docs/") else TPL / "docs/agents" / ref
                if not path.exists() and ref.startswith(("steps/", "templates/")):
                    path = TPL / "docs/agents" / ref
                with self.subTest(file=str(p.relative_to(TPL)), ref=ref):
                    self.assertTrue(path.exists(), f"{ref} doesn't exist")
            for cmd in re.findall(r"ticket\.py\s+([a-z][a-z-]+)", text):
                with self.subTest(file=str(p.relative_to(TPL)), cmd=cmd):
                    self.assertIn(cmd, COMMANDS | {"py"})

    def test_no_skill_tool_wording_in_template(self):
        """Other CLIs load skills differently, so references give a path instead."""
        for p in template_files():
            with self.subTest(file=str(p.relative_to(TPL))):
                self.assertNotIn("Skill tool", p.read_bytes().decode("utf-8", "ignore"))

    def test_named_bt_skills_all_have_folders(self):
        """A bt- skill named in the template is one the template ships."""
        names = {p.name for p in SKILLS.iterdir() if p.is_dir()}
        names.add("bt-setup")  # setup is installed from the master (skills/bt-setup), not shipped in the template
        for p in template_files():
            for name in re.findall(r"bt-[a-z][a-z0-9]*(?:-[a-z0-9]+)*",
                                    p.read_bytes().decode("utf-8", "ignore")):
                with self.subTest(file=str(p.relative_to(TPL)), skill=name):
                    self.assertIn(name, names)


class OwnerCommands(unittest.TestCase):
    """Owner commands are thin pointers: the owner types them, the model never sees them."""

    WORD_CAP = 80

    def test_each_command_is_a_thin_pointer_to_a_real_step(self):
        steps = {p.name for p in (TPL / "docs/agents/steps").glob("*.md")}
        for name in OWNER_COMMANDS:
            text = (SKILLS / name / "SKILL.md").read_text()
            with self.subTest(skill=name):
                self.assertIn(name, SKILLS_CFG["ours"])
                self.assertEqual(frontmatter(text).get("disable-model-invocation"), "true")
                self.assertLessEqual(len(text.split()), self.WORD_CAP)
                named = set(re.findall(r"`(?:docs/agents/(?:steps/|templates/)?)?([\w-]+\.md)`", text))
                self.assertTrue(named, "names no step file")
                self.assertTrue(all((TPL / "docs/agents/steps" / n).exists()
                                    or (TPL / "docs/agents/templates" / n).exists()
                                    or (TPL / "docs/agents" / n).exists() for n in named), named)
                self.assertTrue(named & steps or "templates/report.md" in text or "orchestrator.md" in named)

    def test_readme_table_names_each_command(self):
        readme = (MASTER / "README.md").read_text()
        for name in OWNER_COMMANDS:
            with self.subTest(skill=name):
                self.assertIn(f"`/{name}", readme)

    def test_router_names_each_command(self):
        text = (SKILLS / "bt-work/SKILL.md").read_text()
        for name in OWNER_COMMANDS:
            with self.subTest(skill=name):
                self.assertIn(f"`{name}`", text)


class SkillTightening(unittest.TestCase):
    """Contract 6.0: short, load-bearing skills with reference material split out."""

    def text(self, rel):
        return (SKILLS / rel).read_text()

    def test_code_review_briefs_live_in_one_file(self):
        briefs = self.text("bt-code-review/SECTIONS.md")
        skill = self.text("bt-code-review/SKILL.md")
        for name, cap in (("Standards", 400), ("Spec", 400), ("Fit", 300), ("Proof", 300)):
            section = briefs.split(f"## {name}\n", 1)[1].split("\n## ", 1)[0]
            self.assertIn(f"**Word cap:** {cap}", section, name)
            self.assertIn("**Output format:**", section, name)
            self.assertIn("**Example finding:**", section, name)
            self.assertRegex(section, r"\*\*Job:\*\*.+\n", name)
        self.assertIn("Declined to judge", briefs)
        proof = briefs.split("## Proof\n", 1)[1]
        for check in ("**Revert check.**", "they must fail", "proves the hypothesis, not the bug", "**Boundaries.**"):
            self.assertIn(check, proof, "Proof runs the checks; it doesn't infer them")
        self.assertNotIn("Mysterious Name", skill, "the smell baseline belongs to SECTIONS.md")
        self.assertLess(len(skill.split()), 900, "SKILL.md is a coordinator, not the briefs")
        self.assertLess(skill.index("## Severity"), skill.index("## Process"))
        self.assertLess(skill.index("## Modes"), skill.index("## Process"))
        self.assertEqual(briefs.count("**Speculative Generality**:"), 1)

    def test_diagnosing_bugs_is_bounded_and_diagnose_only(self):
        text = self.text("bt-diagnosing-bugs/SKILL.md")
        self.assertIn("diagnose through Phase 4 and **return**", text)
        self.assertIn("Fix nothing and write nothing to GitHub", text)
        self.assertNotIn("Refuse to give up", text)
        self.assertIn("each applicable loop type", text)

    def test_tdd_allows_throwaway_tests_but_keeps_committed_seams(self):
        text = self.text("bt-tdd/SKILL.md")
        self.assertNotIn("No test is written at any other seam", text)
        self.assertNotIn("Never guess a seam", text)
        self.assertIn("Throwaway tests", text)
        self.assertIn("deleted before commit", text)
        self.assertIn("any seam that reaches the bug", text)
        self.assertIn("A new committed seam is an owner question", text)

    def test_pr_evidence_pastes_real_output(self):
        text = self.text("bt-pr/SKILL.md")
        self.assertNotIn("using pseudocode", text)
        self.assertIn("paste the command", text)
        self.assertIn("trimmed real output", text)
        self.assertIn("red then green", text)

    def test_to_spec_stories_and_children(self):
        text = self.text("bt-to-spec/SKILL.md")
        self.assertNotIn("extremely extensive", text)
        self.assertNotIn("A LONG", text)
        self.assertIn("one user story per distinct behaviour", text)
        self.assertIn("Pending to-tickets", (TPL / "docs/agents/templates/spec.md").read_text())

    def test_to_tickets_updates_children_and_sizes_by_limits(self):
        text = self.text("bt-to-tickets/SKILL.md")
        self.assertNotIn("Do NOT close or modify any parent issue.", text)
        self.assertNotIn("gh issue edit <spec> --body-file", text)
        self.assertIn("`ticket.py` fills in the spec's Children section as it files each ticket", text)
        self.assertIn("not by what fits a context window", text)
        self.assertIn("one seam and one verify command", text)

    def test_implement_order_is_self_check_verify_handoff(self):
        text = self.text("bt-implement/SKILL.md")
        self.assertLess(text.index("`bt-code-review`"), text.index("then verify"))
        self.assertIn("passing verify receipt", text)

    def test_implement_spec_uses_batch_next_and_no_merger(self):
        text = self.text("bt-implement-spec/SKILL.md")
        self.assertNotIn("merger sub-agent", text)
        self.assertIn("docs/agents/steps/batch.md", text)
        self.assertIn("No sub-agents available", text)
        batch = (TPL / "docs/agents/steps/batch.md").read_text()
        self.assertIn("ticket.py batch next <spec>", batch)
        self.assertIn("ticket.py merge <pr> --batch", batch)

    def test_triage_skill_is_a_procedure_with_named_references(self):
        skill = self.text("bt-triage/SKILL.md")
        self.assertLessEqual(len(skill.split()), 900, "the triage procedure must fit in one context")
        for ref in ("ROLES.md", "EDGE-CASES.md"):
            self.assertIn(ref, skill)
            self.assertTrue((SKILLS / "bt-triage" / ref).exists(), f"{ref} missing")
        roles = self.text("bt-triage/ROLES.md")
        self.assertIn("needs-triage", roles)
        self.assertIn("triage-labels.md", roles)
        self.assertIn("| Role in the skills | Label here", (TPL / "docs/agents/triage-labels.md").read_text())
        self.assertIn("wontfix", roles)
        edge = self.text("bt-triage/EDGE-CASES.md")
        self.assertIn("Quick state override", edge)
        self.assertIn("Resuming a previous session", edge)
        self.assertIn("This was generated by AI during triage.", skill)


class EverySkillIsUsed(unittest.TestCase):
    """No dead skills: each one is reached from what agents load at the start."""

    def test_reachable_from_router(self):
        cfg = SKILLS_CFG
        names = cfg["ours"] + cfg["required"] + cfg.get("optional", [])
        steps = {p.name for p in (TPL / "docs/agents/steps").glob("*.md")}

        def text(n):
            p = SKILLS / n / "SKILL.md" if n in cfg["ours"] else TPL / n
            return p.read_text() if p.exists() else ""

        def refs(t):
            out = {n for n in names if re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", t)}
            out |= {"docs/agents/" + m for m in re.findall(r"((?:steps|templates)/[\w.-]+\.md)", t)}
            out |= {"docs/agents/steps/" + m for m in re.findall(r"`([\w-]+\.md)`", t) if m in steps}
            return out

        seen, stack = set(), ["AGENTS.md", "docs/agents/orchestrator.md", "bt-work"]
        while stack:
            n = stack.pop()
            if n not in seen:
                seen.add(n)
                stack += refs(text(n)) - seen
        self.assertEqual([n for n in names if n not in seen], [], "skills nothing leads to")
        self.assertEqual(sorted(s for s in steps if "docs/agents/steps/" + s not in seen), [],
                         "step files the router never reaches")


# ---------------------------------------------------------------- setup

def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


# ---------------------------------------------------------------- hooks

HOOKS = TPL / "tools/agents/hooks"
ZERO = "0" * 40


class Hooks(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        git("init", "-q", "-b", "main", cwd=self.repo)

    def tearDown(self):
        shutil.rmtree(self.repo)

    def commit(self, name="f", text="x\n") -> str:
        (self.repo / name).write_text(text)
        git("add", name, cwd=self.repo)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", name, cwd=self.repo)
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True, text=True).stdout.strip()

    def hook(self, name, *args, stdin=""):
        return subprocess.run([sys.executable, str(HOOKS / name), *args], cwd=self.repo, input=stdin,
                              capture_output=True, text=True)

    def push(self, local, ref, remote):
        return self.hook("pre-push", stdin=f"refs/heads/x {local} {ref} {remote}\n")

    def test_hooks_are_executable(self):
        for f in HOOKS.iterdir():
            self.assertTrue(os.access(f, os.X_OK), f"{f.name} must be executable")

    def test_pre_push_rules(self):
        a = self.commit()
        b = self.commit("g")
        git("checkout", "-q", "-b", "other", a, cwd=self.repo)
        c = self.commit("h")
        r = self.push(b, "refs/heads/main", a)
        self.assertEqual(r.returncode, 1)
        self.assertIn("never push to 'main'", r.stderr)
        r = self.push(b, "refs/heads/ticket/2-x", c)
        self.assertEqual(r.returncode, 1)
        self.assertIn("force-push", r.stderr)
        r = self.push(b, "refs/heads/ticket/2-x", "f" * 40)
        self.assertEqual(r.returncode, 1)
        self.assertIn("fetch first", r.stderr)
        for local, ref in ((ZERO, "refs/heads/spec/1-x"), (ZERO, "refs/heads/batch/1-x"), (ZERO, "refs/heads/main")):
            with self.subTest(delete=ref):
                self.assertEqual(self.push(local, ref, a).returncode, 1)
        self.assertEqual(self.push(b, "refs/heads/ticket/2-x", a).returncode, 0, "fast-forward")
        self.assertEqual(self.push(b, "refs/heads/main", ZERO).returncode, 0, "creating main in a new repo")
        self.assertEqual(self.push(ZERO, "refs/heads/main", ZERO).returncode, 1, "nothing to create")
        self.assertEqual(self.push(b, "refs/heads/ticket/2-x", ZERO).returncode, 0, "new branch")
        self.assertEqual(self.push(b, "refs/tags/v1", ZERO).returncode, 0, "tags pass")
        self.assertEqual(self.push(ZERO, "refs/heads/ticket/2-x", a).returncode, 0, "other deletes pass")
        (self.repo / "docs/agents").mkdir(parents=True)
        (self.repo / "docs/agents/project.json").write_text('{"main_branch": "trunk"}')
        self.assertEqual(self.push(b, "refs/heads/main", a).returncode, 0)
        self.assertEqual(self.push(b, "refs/heads/trunk", a).returncode, 1)

    def msg(self, branch, text, source=None):
        git("checkout", "-q", "-B", branch, cwd=self.repo)
        f = self.repo / "MSG"
        f.write_text(text)
        self.hook("prepare-commit-msg", str(f), *([source] if source else []))
        return f.read_text()

    def test_prepare_commit_msg(self):
        self.commit()
        self.assertEqual(self.msg("ticket/12-x", "Add thing\n"), "Add thing\n\nRefs #12\n")
        self.assertEqual(self.msg("ticket/12-x", "Add thing\n\n# Please enter\n# more\n"),
                         "Add thing\n\nRefs #12\n\n# Please enter\n# more\n")
        self.assertEqual(self.msg("ticket/12-x", "Add thing (#12)\n"), "Add thing (#12)\n", "already mentioned")
        self.assertEqual(self.msg("ticket/12-x", "Merge x\n", "merge"), "Merge x\n")
        self.assertEqual(self.msg("ticket/12-x", "\n# only comments\n"), "\n# only comments\n")
        self.assertEqual(self.msg("feature/x", "Add thing\n"), "Add thing\n")
        self.assertNotIn("Closes", self.msg("ticket/7-y", "Fix it\n"))
        scissors = "# ------------------------ >8 ------------------------\ndiff --git a/x b/x\n+x\n"
        self.assertEqual(self.msg("ticket/12-x", "Add thing\n" + scissors),
                         "Add thing\n\nRefs #12\n" + scissors, "git commit -v: above the scissors")

    def stage(self, line):
        (self.repo / "k.txt").write_text(line + "\n")
        git("add", "k.txt", cwd=self.repo)
        return self.hook("pre-commit")

    def test_pre_commit_refuses_keys_without_printing_them(self):
        self.commit()
        kinds = {"GitHub token": "ghp_" + "a" * 36, "AWS access key": "AKIA" + "B" * 16,
                 "Anthropic key": "sk-ant-" + "c" * 30, "private key": "-----BEGIN RSA PRIVATE " + "KEY-----"}
        for kind, secret in kinds.items():
            with self.subTest(kind=kind):
                r = self.stage(f"token = {secret}")
                self.assertEqual(r.returncode, 1)
                self.assertIn(kind, r.stderr)
                self.assertIn("k.txt", r.stderr)
                self.assertNotIn(secret, r.stderr + r.stdout)
        self.assertEqual(self.stage("token = " + "ghp_" + "a" * 36 + "  # not-a-secret").returncode, 0)
        self.assertEqual(self.stage("ghp_ is a prefix").returncode, 0)

    def test_pre_commit_refuses_other_github_token_prefixes(self):
        self.commit()
        for secret in ("gho_" + "o" * 36, "ghs_" + "s" * 36, "ghu_" + "u" * 36, "ghr_" + "r" * 36):
            with self.subTest(prefix=secret[:4]):
                r = self.stage("token = " + secret)
                self.assertEqual(r.returncode, 1)
                self.assertIn("GitHub token", r.stderr)
                self.assertNotIn(secret, r.stderr + r.stdout)


class Defaults(unittest.TestCase):
    def test_evidence_stays_in_the_pr_unless_a_folder_is_set(self):
        cfg = json.loads((TPL / "docs/agents/project.json").read_text())
        self.assertIsNone(cfg["evidence_dir"])
        self.assertIsNone(cfg["small_fixes_spec"], "setup files the spec and records its number")
        self.assertEqual(cfg["ticket_limits"], {"acceptance_criteria": 8, "touches": 10})
        self.assertEqual(cfg["checkpoint_after_jobs"], 8)
        for rel in ("docs/agents/steps/build.md", "docs/agents/steps/failure-ladder.md",
                    "docs/agents/contract.md"):
            with self.subTest(rel=rel):
                self.assertIn("evidence_dir", (TPL / rel).read_text())


class BaseMergeWithRealGit(unittest.TestCase):
    """merge_base_in against real git: a bare origin, a clone, a ticket branch behind its base."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        origin, self.clone = self.tmp / "origin.git", self.tmp / "clone"
        git("init", "-q", "--bare", "-b", "main", str(origin), cwd=self.tmp)
        git("clone", "-q", str(origin), str(self.clone), cwd=self.tmp)
        for k, v in (("user.name", "t"), ("user.email", "t@t")):
            git("config", k, v, cwd=self.clone)
        (self.clone / "a.txt").write_text("".join(f"line {i}\n" for i in range(1, 11)))
        (self.clone / "b.txt").write_text("b\n")
        self.commit("main", "init")
        git("push", "-q", "origin", "main", cwd=self.clone)
        git("checkout", "-q", "-b", "ticket/2-x", cwd=self.clone)
        (self.clone / "a.txt").write_text((self.clone / "a.txt").read_text().replace("line 5\n", "line five\n"))
        self.commit("ticket", "change")
        git("push", "-q", "origin", "ticket/2-x", cwd=self.clone)
        git("checkout", "-q", "main", cwd=self.clone)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def commit(self, name, msg):
        git("add", "-A", cwd=self.clone)
        git("commit", "-q", "-m", msg, cwd=self.clone)

    def base_moves(self, filename, old, new):
        f = self.clone / filename
        f.write_text(f.read_text().replace(old, new))
        self.commit("main", "base moves")
        git("push", "-q", "origin", "main", cwd=self.clone)

    def merge(self, verify="true"):
        git("fetch", "-q", "origin", cwd=self.clone)
        head = subprocess.run(["git", "rev-parse", "origin/ticket/2-x"], cwd=self.clone, capture_output=True,
                              text=True).stdout.strip()
        ctx = ticket.Ctx.__new__(ticket.Ctx)
        ctx.root, ctx.r, ctx.sig = self.clone, ticket.Runner(self.clone), SIG_CC
        ctx.project = {"verify_command": verify}
        pr = {"number": 7, "baseRefName": "main", "headRefName": "ticket/2-x", "headRefOid": head}
        return ticket.merge_base_in(ctx, pr), head

    def remote_head(self):
        git("fetch", "-q", "origin", cwd=self.clone)
        return subprocess.run(["git", "rev-parse", "origin/ticket/2-x"], cwd=self.clone, capture_output=True,
                              text=True).stdout.strip()

    def test_clean_merge_with_the_same_patch_is_pushed(self):
        self.base_moves("b.txt", "b\n", "bb\n")
        (new, pid), old = self.merge()
        self.assertNotEqual(new, old)
        self.assertEqual(self.remote_head(), new)
        self.assertTrue(pid)
        self.assertFalse((self.clone / ".work/tmp/merge-pr7").exists(), "scratch worktree removed")

    def test_conflict_is_refused_and_nothing_pushed(self):
        self.base_moves("a.txt", "line 5\n", "line FIVE\n")
        head = self.remote_head()
        with self.assertRaisesRegex(ticket.ContractError, "conflicts"):
            self.merge()
        self.assertEqual(self.remote_head(), head)

    def test_a_changed_diff_is_refused_and_nothing_pushed(self):
        self.base_moves("a.txt", "line 2\n", "line two\n")      # clean merge, but the hunk's context moves
        head = self.remote_head()
        with self.assertRaisesRegex(ticket.ContractError, "no longer the approved diff"):
            self.merge()
        self.assertEqual(self.remote_head(), head)

    def test_failing_verify_is_refused_and_nothing_pushed(self):
        self.base_moves("b.txt", "b\n", "bb\n")
        head = self.remote_head()
        with self.assertRaisesRegex(ticket.ContractError, "Verify fails"):
            self.merge(verify="false")
        self.assertEqual(self.remote_head(), head)

    def test_a_non_utf8_diff_still_compares_patch_ids(self):
        git("checkout", "-q", "ticket/2-x", cwd=self.clone)
        (self.clone / "latin.txt").write_bytes(b"caf\xe9\n")
        self.commit("ticket", "latin-1 file")
        git("push", "-q", "origin", "ticket/2-x", cwd=self.clone)
        git("checkout", "-q", "main", cwd=self.clone)
        self.base_moves("b.txt", "b\n", "bb\n")
        (new, pid), old = self.merge()
        self.assertTrue(pid, "the replacement-character diff still has a stable patch-id")
        self.assertNotEqual(new, old)

    # -- the audit's base-merged-unverified check ---------------------------
    def rev(self, ref):
        return subprocess.run(["git", "rev-parse", ref], cwd=self.clone, capture_output=True, text=True).stdout.strip()

    def genuine(self):
        """A real base merge by merge_base_in, and the note ticket.py would write for it."""
        self.base_moves("b.txt", "b\n", "bb\n")
        (new, pid), old = self.merge()
        return old, new, pid

    def audit_notes(self, *notes):
        comments = [{"body": n, "createdAt": f"2026-01-01T00:00:0{i}Z"} for i, n in enumerate(notes)]
        pr = {"number": 7, "state": "OPEN", "headRefName": "ticket/2-x", "baseRefName": "main", "comments": comments}
        return ticket.audit_base_merged(pr, ticket.Runner(self.clone))

    @staticmethod
    def note(frm, head, pid, signed=True):
        return (f"Base merged\n\nFrom: {frm}\nHead: {head}\nBase: main\nPatch-id: {pid}\nVerify: green"
                + ("\n\n— orchestrator · Claude Code · Opus 5.5" if signed else ""))

    def test_audit_passes_a_genuine_base_merged_note(self):
        old, new, pid = self.genuine()
        self.assertEqual(self.audit_notes(self.note(old, new, pid)), [])

    def test_audit_flags_an_unsigned_note_without_running_git(self):
        old, new, pid = self.genuine()
        found = self.audit_notes(self.note(old, new, pid, signed=False))
        self.assertEqual([c for c, _ in found], ["base-merged-unverified"])
        self.assertIn("PR #7", found[0][1])
        self.assertIn("not signed", found[0][1])
        found = self.audit_notes("Base merged\n\nFrom: x\n\n— orchestrator · Claude Code · Opus 5.5")
        self.assertIn("lacks From, Head or Base", found[0][1])

    def test_audit_flags_a_head_that_is_not_a_merge_of_from(self):
        old, new, pid = self.genuine()
        for frm, head in ((old, old), (self.rev("origin/main"), new)):     # not a merge; wrong first parent
            with self.subTest(frm=frm[:7], head=head[:7]):
                found = self.audit_notes(self.note(frm, head, pid))
                self.assertEqual([c for c, _ in found], ["base-merged-unverified"])
                self.assertIn("isn't a merge commit whose first parent is From", found[0][1])

    def test_audit_flags_an_extra_commit_slipped_into_the_merge(self):
        old, new, pid = self.genuine()
        git("checkout", "-q", "-b", "evil", old, cwd=self.clone)
        git("merge", "-q", "--no-commit", "--no-ff", "origin/main", cwd=self.clone)
        f = self.clone / "a.txt"
        f.write_text(f.read_text().replace("line 8\n", "line EIGHT\n"))           # unreviewed change rides along
        self.commit("evil", "merge main")
        found = self.audit_notes(self.note(old, self.rev("HEAD"), pid))
        self.assertEqual([c for c, _ in found], ["base-merged-unverified"])
        self.assertIn("changes the PR's own diff", found[0][1])

    def test_audit_flags_a_wrong_recorded_patch_id(self):
        old, new, pid = self.genuine()
        found = self.audit_notes(self.note(old, new, "0" * 40))
        self.assertIn("records patch-id", found[0][1])

    def test_audit_reports_unfetchable_commits_as_unverifiable(self):
        old, new, pid = self.genuine()
        found = self.audit_notes(self.note(old, "ab" * 20, pid))
        self.assertEqual([c for c, _ in found], ["base-merged-unverified"])
        self.assertIn("unverifiable", found[0][1])
        self.assertIn("can't be fetched", found[0][1])

    def test_the_audit_command_runs_the_check_with_git(self):
        old, new, pid = self.genuine()
        prs = [{"number": 7, "body": "", "state": "OPEN", "baseRefName": "main", "headRefName": "ticket/2-x",
                "mergedAt": None, "comments": [{"body": self.note(old, new, "0" * 40), "createdAt": "2026-01-01T00:00:00Z"}]}]

        class Gh(ticket.Runner):
            def json(self, args):
                return prs if args[:3] == ["gh", "pr", "list"] else []
        ctx = ticket.Ctx.__new__(ticket.Ctx)
        ctx.root, ctx.r, ctx.sig, ctx.project, ctx.labels = self.clone, Gh(self.clone), SIG_CC, {"mirror": False}, LABELS
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ticket.cmd_audit(ctx, argparse.Namespace(limit=50, timeline=False))
        self.assertEqual(rc, 1)
        self.assertIn("[base-merged-unverified]", out.getvalue())

    def test_audit_fetches_commits_it_doesnt_have(self):
        old, new, pid = self.genuine()
        git("config", "uploadpack.allowAnySHA1InWant", "true", cwd=self.tmp / "origin.git")   # as GitHub serves PR commits
        fresh = self.tmp / "fresh"
        fresh.mkdir()
        git("init", "-q", cwd=fresh)
        git("remote", "add", "origin", str(self.tmp / "origin.git"), cwd=fresh)
        pr = {"number": 7, "comments": [{"body": self.note(old, new, pid), "createdAt": "2026-01-01T00:00:00Z"}]}
        self.assertEqual(ticket.audit_base_merged(pr, ticket.Runner(fresh)), [])

    def test_audit_runs_no_git_for_a_pr_without_the_note(self):
        pr = {"number": 7, "state": "OPEN", "headRefName": "ticket/2-x", "comments": [{"body": "Note\n\nhi"}]}
        self.assertEqual(ticket.audit_base_merged(pr, None), [])


class Setup(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.ws = self.tmp / "workspace"
        self.proj = self.ws / "demo"
        self.proj.mkdir(parents=True)
        git("init", "-q", cwd=self.proj)
        git("remote", "add", "origin", "https://github.com/o/demo.git", cwd=self.proj)
        self.master = self.tmp / "baton"
        shutil.copytree(MASTER / "template", self.master / "template")
        self.setup_py = self.master / "template/tools/agents/setup"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_py(self, *args, cwd):
        return subprocess.run([sys.executable, *map(str, args)], cwd=cwd, capture_output=True, text=True)

    def test_install_check_sync(self):
        v = re.search(r"Contract-Version: (\d+)\.(\d+)", (TPL / "docs/agents/contract.md").read_text())
        major, minor = int(v.group(1)), int(v.group(2))
        cur, nxt, big = f"{major}.{minor}", f"{major}.{minor + 1}", f"{major + 1}.0"
        (self.proj / "AGENTS.md").write_text("# Old rules\n")
        r = self.run_py(self.setup_py, "install", "--project", self.proj, "--verify", "pytest -q", cwd=self.proj)
        self.assertIn("MIGRATION: 1 existing files differ", r.stdout)
        self.assertEqual((self.proj / "AGENTS.md").read_text(), "# Old rules\n", "existing file untouched")
        self.assertTrue((self.proj / ".work").is_dir())
        self.assertTrue((self.ws / ".worktrees/demo").is_dir())
        self.assertIn(".work/", (self.proj / ".gitignore").read_text())
        cfg = json.loads((self.proj / "docs/agents/project.json").read_text())
        self.assertEqual(cfg["verify_command"], "pytest -q")
        for d in (".claude", ".agents"):
            self.assertTrue((self.proj / d / "skills/bt-work/SKILL.md").exists(), f"bt-work missing in {d}")
        man = json.loads((self.proj / "docs/agents/.contract-manifest.json").read_text())
        self.assertEqual(man["contract_version"], cur)

        q = self.run_py(self.proj / "tools/agents/setup", "check", "--quick", "--harness", "Claude Code", cwd=self.proj)
        self.assertIn("ticket.py next", q.stdout)
        self.assertIn(f"[agents] Contract {cur}", q.stdout)

        # A secret file inside the repo is reported by path, never by contents.
        (self.proj / ".env").write_text("KEY=super-secret-value\n")
        q = self.run_py(self.proj / "tools/agents/setup", "check", "--quick", cwd=self.proj)
        self.assertIn("secret files inside the repo", q.stdout)
        self.assertNotIn("super-secret-value", q.stdout)

        # MINOR master update applies; a hand-edited file is left alone.
        contract = self.master / "template/docs/agents/contract.md"
        contract.write_text(contract.read_text().replace(f"Contract-Version: {cur}", f"Contract-Version: {nxt}"))
        (self.master / "template/docs/agents/steps/after.md").write_text("# After (v1.1)\n")
        (self.proj / "docs/agents/steps/review.md").write_text("hand edit\n")
        (self.master / "template/docs/agents/steps/review.md").write_text("# Review (v1.1)\n")
        mp = self.proj / "docs/agents/.contract-manifest.json"
        mp.write_text(json.dumps(dict(json.loads(mp.read_text()), master_repo="stale/repo")))
        s = self.run_py(self.proj / "tools/agents/setup", "sync", cwd=self.proj)
        self.assertIn(f"Contract {cur} → {nxt}", s.stdout)
        self.assertEqual((self.proj / "docs/agents/steps/after.md").read_text(), "# After (v1.1)\n")
        self.assertEqual((self.proj / "docs/agents/steps/review.md").read_text(), "hand edit\n")
        self.assertIn("CONFLICT docs/agents/steps/review.md", s.stdout)
        self.assertIsNone(json.loads(mp.read_text())["master_repo"], "sync refreshes the master repo")

        # A file retired from the master copy is removed from the project.
        (self.master / "template/docs/agents/steps/paid-run.md").unlink()
        s = self.run_py(self.proj / "tools/agents/setup", "sync", cwd=self.proj)
        self.assertFalse((self.proj / "docs/agents/steps/paid-run.md").exists())
        self.assertIn("removed  docs/agents/steps/paid-run.md", s.stdout)

        # MAJOR needs the owner's approval.
        contract.write_text(contract.read_text().replace(f"Contract-Version: {nxt}", f"Contract-Version: {big}"))
        s = self.run_py(self.proj / "tools/agents/setup", "sync", cwd=self.proj)
        self.assertIn("MAJOR update", s.stdout)
        self.assertEqual(s.returncode, 1)

    def project_json(self):
        return self.proj / "docs/agents/project.json"

    def installed(self):
        self.run_py(self.setup_py, "install", "--project", self.proj, cwd=self.proj)
        return self.run_py(self.proj / "tools/agents/setup", "sync", cwd=self.proj)

    def test_sync_re_execs_when_setup_changed_and_not_otherwise(self):
        self.installed()
        mine = self.proj / "tools/agents/setup"
        changed = self.master / "template/tools/agents/setup/base.py"
        argv = ["tools/agents/setup", "sync", "--accept-major"]
        lifecycle = modules.lifecycle
        with mock.patch.object(lifecycle, "__file__", str(mine / "lifecycle.py")), mock.patch.object(sys, "argv", argv), \
                mock.patch.object(lifecycle.os, "execv") as execv, \
                mock.patch.object(lifecycle, "find_project_root", return_value=self.proj):
            with contextlib.redirect_stdout(io.StringIO()):
                setup.cmd_sync(argparse.Namespace(master=str(self.master), accept_major=True))
            execv.assert_not_called()           # nothing differs
            changed.write_text(changed.read_text() + "\n# newer\n")
            out = io.StringIO()
            execv.side_effect = SystemExit          # a real exec never returns
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
                setup.cmd_sync(argparse.Namespace(master=str(self.master), accept_major=True))
            execv.side_effect = None
            execv.assert_called_once_with(sys.executable, [sys.executable, str(mine), "sync", "--accept-major"])
            self.assertIn("1 updated", out.getvalue())
            self.assertIn("  updated  tools/agents/setup/base.py", out.getvalue(), "file lines printed before the exec")
            self.assertIn("re-running sync with the new copy", out.getvalue())
            self.assertEqual((mine / "base.py").read_text(), changed.read_text())
            man = json.loads((self.proj / "docs/agents/.contract-manifest.json").read_text())
            self.assertEqual(man["files"]["tools/agents/setup/base.py"], setup.sha(mine / "base.py"), "manifest written before re-exec")
            execv.reset_mock()
            changed.write_text(changed.read_text() + "\n# newer again\n")
            with mock.patch.object(lifecycle, "__file__", str(self.tmp / "elsewhere/lifecycle.py")), \
                    contextlib.redirect_stdout(io.StringIO()):
                setup.cmd_sync(argparse.Namespace(master=str(self.master), accept_major=True))
            execv.assert_not_called()           # not the running copy

    def test_sync_removes_the_old_single_file_setup(self):
        """A project installed before 9.0 has tools/agents/setup.py: its manifest lists it, the master no longer ships
        it, so sync removes it (when unedited) and adds the package, and keeps an edited copy as a conflict."""
        self.installed()
        old = self.proj / "tools/agents/setup.py"
        old.write_text("print('old setup')\n")
        mpath = self.proj / "docs/agents/.contract-manifest.json"
        man = json.loads(mpath.read_text())
        man["files"]["tools/agents/setup.py"] = setup.sha(old)
        mpath.write_text(json.dumps(man))
        shutil.rmtree(self.proj / "tools/agents/setup")
        s = self.run_py(self.setup_py, "sync", "--master", self.master, cwd=self.proj)
        self.assertFalse(old.exists())
        self.assertIn("removed  tools/agents/setup.py", s.stdout)
        self.assertTrue((self.proj / "tools/agents/setup/__main__.py").exists())
        self.assertNotIn("tools/agents/setup.py", json.loads(mpath.read_text())["files"])

    def test_sync_adds_missing_template_keys_and_prints_each(self):
        self.installed()
        cfg = json.loads(self.project_json().read_text())
        tpl = json.loads((self.master / "template/docs/agents/project.json").read_text())
        for k in ("job_limit", "harness_commands", "roles", "extras", "mirror"):
            del cfg[k]
        self.project_json().write_text(json.dumps(cfg))
        s = self.run_py(self.proj / "tools/agents/setup", "sync", cwd=self.proj)
        after = json.loads(self.project_json().read_text())
        for k in ("job_limit", "harness_commands", "roles", "extras", "mirror"):
            self.assertEqual(after[k], tpl[k])
            self.assertIn(f"project.json: added {k} = ", s.stdout)

    def test_sync_removes_a_retired_key_and_keeps_a_custom_one(self):
        self.installed()
        cfg = json.loads(self.project_json().read_text())
        cfg.update(stale_claim_hours=24, my_own_setting={"a": 1})
        self.project_json().write_text(json.dumps(cfg))
        s = self.run_py(self.proj / "tools/agents/setup", "sync", cwd=self.proj)
        after = json.loads(self.project_json().read_text())
        self.assertNotIn("stale_claim_hours", after)
        self.assertEqual(after["my_own_setting"], {"a": 1})
        self.assertIn("project.json: removed stale_claim_hours (retired in 5.0)", s.stdout)
        self.assertNotIn("my_own_setting", s.stdout)

    def test_sync_never_changes_an_existing_value(self):
        self.installed()
        cfg = json.loads(self.project_json().read_text())
        cfg.update(job_limit="9h", review_rounds=7, extras={"Playwright": ["implementer"]}, main_branch="trunk")
        del cfg["notify_command"]
        self.project_json().write_text(json.dumps(cfg))
        self.run_py(self.proj / "tools/agents/setup", "sync", cwd=self.proj)
        after = json.loads(self.project_json().read_text())
        self.assertEqual((after["job_limit"], after["review_rounds"], after["extras"], after["main_branch"]),
                         ("9h", 7, {"Playwright": ["implementer"]}, "trunk"))
        self.assertIn("notify_command", after)

    def test_sync_twice_changes_nothing(self):
        self.installed()
        cfg = json.loads(self.project_json().read_text())
        cfg["stale_claim_hours"] = 24
        del cfg["extras"]
        self.project_json().write_text(json.dumps(cfg))
        self.run_py(self.proj / "tools/agents/setup", "sync", cwd=self.proj)
        once = self.project_json().read_text()
        ig = (self.proj / ".gitignore").read_text()
        s = self.run_py(self.proj / "tools/agents/setup", "sync", cwd=self.proj)
        self.assertEqual(self.project_json().read_text(), once)
        self.assertEqual((self.proj / ".gitignore").read_text(), ig)
        self.assertNotIn("project.json:", s.stdout)

    def test_sync_leaves_a_complete_project_json_byte_for_byte(self):
        self.installed()
        cfg = json.loads(self.project_json().read_text())
        cfg["setup_complete"] = "7.7"            # the marker a finished setup carries; sync marks a project that lacks it
        compact = json.dumps(cfg, separators=(",", ":"))
        self.project_json().write_text(compact)
        self.run_py(self.proj / "tools/agents/setup", "sync", cwd=self.proj)
        self.assertEqual(self.project_json().read_text(), compact)

    def test_tool_cache_folders_are_gitignored_by_install_check_fix_and_sync(self):
        self.run_py(self.setup_py, "install", "--project", self.proj, cwd=self.proj)
        gi = self.proj / ".gitignore"
        for d in ("__pycache__/", ".playwright-mcp/"):
            self.assertIn(d, gi.read_text().splitlines())
            gi.write_text(gi.read_text().replace(d + "\n", ""))
            rep = setup.Report()
            setup.ensure_folders(self.proj, rep, fix=False)
            self.assertIn(("FAIL", f"{d} not in .gitignore"), rep.lines)
            self.run_py(self.proj / "tools/agents/setup", "check", "--fix", cwd=self.proj)
            self.assertEqual(gi.read_text().splitlines().count(d), 1)
            gi.write_text(gi.read_text().replace(d + "\n", ""))
            s = self.run_py(self.proj / "tools/agents/setup", "sync", cwd=self.proj)
            self.assertEqual(gi.read_text().splitlines().count(d), 1)
            self.assertIn(f"{d} added to .gitignore", s.stdout)
            self.run_py(self.proj / "tools/agents/setup", "sync", cwd=self.proj)
            self.assertEqual(gi.read_text().splitlines().count(d), 1)

    def config(self, key):
        return subprocess.run(["git", "config", "--get", key], cwd=self.proj, capture_output=True, text=True).stdout.strip()

    def test_ensure_hooks(self):
        rep = setup.Report()
        setup.ensure_hooks(self.proj, rep, fix=False)
        self.assertTrue(rep.failed)
        self.assertEqual(self.config("core.hooksPath"), "")
        rep = setup.Report()
        setup.ensure_hooks(self.proj, rep, fix=True)
        self.assertEqual(self.config("core.hooksPath"), "tools/agents/hooks")
        self.assertEqual([l for l, _ in rep.lines], ["FIXED"])

    def test_ensure_hooks_leaves_another_manager_alone(self):
        git("config", "core.hooksPath", ".husky", cwd=self.proj)
        rep = setup.Report()
        setup.ensure_hooks(self.proj, rep, fix=True)
        self.assertEqual(self.config("core.hooksPath"), ".husky")
        self.assertEqual([l for l, _ in rep.lines], ["WARN"])
        git("config", "--unset", "core.hooksPath", cwd=self.proj)
        (self.proj / ".git/hooks/pre-commit").write_text("#!/bin/sh\n")
        rep = setup.Report()
        setup.ensure_hooks(self.proj, rep, fix=True)
        self.assertEqual(self.config("core.hooksPath"), "")
        self.assertEqual([l for l, _ in rep.lines], ["WARN"])

    def test_install_enables_hooks_and_ignores_env_files(self):
        self.run_py(self.setup_py, "install", "--project", self.proj, cwd=self.proj)
        self.assertEqual(self.config("core.hooksPath"), "tools/agents/hooks")
        ignored = (self.proj / ".gitignore").read_text().splitlines()
        for line in (".env", ".env.*", "!.env.example", "!.env.sample", "!.env.template"):
            self.assertIn(line, ignored)

    def test_quick_check_enables_hooks_on_a_fresh_clone(self):
        self.run_py(self.setup_py, "install", "--project", self.proj, cwd=self.proj)
        git("config", "--unset", "core.hooksPath", cwd=self.proj)
        q = self.run_py(self.proj / "tools/agents/setup", "check", "--quick", cwd=self.proj)
        self.assertIn("[agents] Fixed: git hooks enabled", q.stdout)
        self.assertEqual(self.config("core.hooksPath"), "tools/agents/hooks")

    def quick_check(self):
        env = dict(os.environ, HOME=str(self.tmp / "home"))
        r = subprocess.run([sys.executable, str(self.proj / "tools/agents/setup"), "check", "--quick"],
                           cwd=self.proj, capture_output=True, text=True, env=env)
        return r.stdout

    def test_opencode_warnings_clear_when_recorded(self):
        self.run_py(self.setup_py, "install", "--project", self.proj, cwd=self.proj)
        self.assertIn("no OpenCode config found", self.quick_check())
        md = self.proj / "docs/agents/project.md"
        text = md.read_text()
        self.assertFalse(setup.opencode_recorded(self.proj), "the template's comment doesn't count")
        for entry in ("- OpenCode: rules in ~/.config/opencode; guard first on PATH via its shell profile",
                      "OpenCode: not used"):
            md.write_text(text.replace("## Harness locations\n", f"## Harness locations\n\n{entry}\n"))
            self.assertTrue(setup.opencode_recorded(self.proj), entry)
            self.assertNotIn("no OpenCode config found", self.quick_check())
        md.write_text(text + "\n- OpenCode: elsewhere in the file\n")
        self.assertFalse(setup.opencode_recorded(self.proj), "only the Harness locations section counts")

    def test_manifest_records_the_master_repo_and_install_prompts_for_standards(self):
        git("init", "-q", cwd=self.master)
        git("remote", "add", "origin", "git@github.com:owner/baton.git", cwd=self.master)
        r = self.run_py(self.setup_py, "install", "--project", self.proj, cwd=self.proj)
        man = json.loads((self.proj / "docs/agents/.contract-manifest.json").read_text())
        self.assertEqual(man["master_repo"], "owner/baton")
        self.assertIn("CODING_STANDARDS.md has no rules yet", r.stdout)
        self.assertIn("accept the smell baseline", r.stdout)
        shutil.rmtree(self.master / ".git")
        self.assertIsNone(setup.master_repo(self.master))

    def master_commit_in_fresh_repo(self):
        git("init", "-q", cwd=self.master)
        git("add", "-A", cwd=self.master)
        git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "x", cwd=self.master)
        return setup.master_commit(self.master)

    def test_master_commit_ignores_changes_outside_template(self):
        self.master_commit_in_fresh_repo()
        (self.master / ".scratch").mkdir()
        (self.master / ".scratch/cache").write_text("x")
        (self.master / "README.md").write_text("changed")
        self.assertNotIn("+local-changes", setup.master_commit(self.master))

    def test_master_commit_flags_a_modified_template_file(self):
        self.master_commit_in_fresh_repo()
        with (self.master / "template/AGENTS.md").open("a") as f:
            f.write("\nedit\n")
        self.assertTrue(setup.master_commit(self.master).endswith("+local-changes"))

    def test_master_commit_flags_an_untracked_template_file(self):
        self.master_commit_in_fresh_repo()
        (self.master / "template/docs/agents/newdir").mkdir()
        (self.master / "template/docs/agents/newdir/new.md").write_text("x")
        self.assertTrue(setup.master_commit(self.master).endswith("+local-changes"))

    def test_install_without_a_readable_master_remote_records_null(self):
        self.run_py(self.setup_py, "install", "--project", self.proj, cwd=self.proj)
        man = json.loads((self.proj / "docs/agents/.contract-manifest.json").read_text())
        self.assertIn("master_repo", man)
        self.assertIsNone(man["master_repo"])

    def test_check_asks_for_the_small_fixes_spec_until_it_is_set(self):
        self.run_py(self.setup_py, "install", "--project", self.proj, cwd=self.proj)
        rep = setup.Report()
        setup.check_small_fixes(self.proj, rep)
        self.assertEqual([l for l, _ in rep.lines], ["WARN"])
        self.assertIn("ticket.py small-fixes", rep.lines[0][1])

    def test_check_fails_when_the_recorded_small_fixes_spec_has_no_branch_on_origin(self):
        origin = self.tmp / "sf-origin.git"
        subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
        subprocess.run(["git", "remote", "set-url", "origin", str(origin)], cwd=self.proj, check=True)
        self.run_py(self.setup_py, "install", "--project", self.proj, cwd=self.proj)
        pj = self.proj / "docs/agents/project.json"
        pj.write_text(json.dumps(dict(json.loads(pj.read_text()), small_fixes_spec=4)))
        rep = setup.Report()
        setup.check_small_fixes(self.proj, rep)
        self.assertEqual([l for l, _ in rep.lines], ["FAIL"])
        self.assertIn("ticket.py small-fixes", rep.lines[0][1])
        self.assertIn("no integration branch on origin", rep.lines[0][1])
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null", "commit", "-q",
                        "--allow-empty", "-m", "x"], cwd=self.proj, check=True)
        subprocess.run(["git", "push", "-q", "origin", "HEAD:refs/heads/spec/4-small-fixes"], cwd=self.proj, check=True)
        rep = setup.Report()
        setup.check_small_fixes(self.proj, rep)
        self.assertEqual([l for l, _ in rep.lines], ["OK"])

    def guard_report(self, path_dirs=(), harness=None, fix=False):
        """Run check_guard with PATH reset to the system's plus `path_dirs` in front; returns the report lines."""
        base = [d for d in os.environ["PATH"].split(os.pathsep) if "tools/agents/guard" not in d]
        rep = setup.Report()
        with mock.patch.dict(os.environ, PATH=os.pathsep.join([*map(str, path_dirs), *base])):
            setup.check_guard(self.proj, rep, harness, fix)
        return rep.lines

    def installed(self):
        self.run_py(self.setup_py, "install", "--project", self.proj, cwd=self.proj)
        return self.proj / ".claude/settings.local.json"

    def test_check_guard_ok_when_the_shim_is_first_on_path(self):
        self.installed()
        bindir = self.tmp / "bin"
        bindir.mkdir()
        shutil.copy2(self.proj / "tools/agents/guard/gh", bindir / "gh")
        guard_dir = self.proj / "tools/agents/guard"
        lines = self.guard_report([guard_dir, bindir])
        self.assertEqual([l for l, _ in lines], ["OK", "OK"])
        self.assertIn("gh guard is first on PATH", lines[0][1])
        self.assertIn("git guard is first on PATH", lines[1][1])
        self.assertTrue(setup.is_guard_shim(str(guard_dir / "gh")))
        self.assertTrue(setup.is_git_guard_shim(str(guard_dir / "git")))
        self.assertFalse(setup.is_guard_shim(str(bindir / "gh")), "a copy outside tools/agents/guard isn't the shim")
        self.assertFalse(setup.is_git_guard_shim(str(bindir / "git")))
        self.assertFalse(setup.is_guard_shim(None))
        self.assertFalse(setup.is_git_guard_shim(None))
        self.assertEqual([l for l, _ in self.guard_report([guard_dir], harness="OpenCode")], ["OK", "OK"])

    def test_check_guard_ok_when_the_hook_has_run(self):
        self.installed().unlink()                                   # as if the PATH setting weren't there
        self.assertEqual([l for l, _ in self.guard_report()], ["WARN", "WARN"])
        (self.proj / ".git/baton-guard-seen-hook").touch()
        lines = self.guard_report()
        self.assertEqual([l for l, _ in lines], ["OK", "OK"])
        self.assertIn("PreToolUse hook has run", lines[0][1])
        self.assertIn("PreToolUse hook has run", lines[1][1])
        self.assertEqual([l for l, _ in self.guard_report(harness="OpenCode")], ["FAIL", "FAIL"],
                         "the hook is Claude's only")
        (self.proj / ".git/baton-guard-seen-hook").unlink()
        (self.proj / ".git/baton-guard-seen-path").touch()
        self.assertEqual([l for l, _ in self.guard_report()], ["WARN", "WARN"],
                         "the PATH marker doesn't prove the hook ran")

    def test_check_guard_warns_with_the_exact_fix_when_neither_route_is_seen(self):
        self.installed().unlink()
        lines = self.guard_report(harness="Claude Code")
        self.assertEqual([level for level, _ in lines], ["WARN", "WARN"])
        self.assertIn("gh guard not seen", lines[0][1])
        self.assertIn("git guard not seen", lines[1][1])
        for _, msg in lines:
            self.assertIn("blocked by policy", msg)
            self.assertIn("tools/agents/setup check --fix", msg)
            self.assertIn(f'PATH="{(self.proj / "tools/agents/guard").resolve()}:$PATH" claude', msg)

    def test_check_guard_says_restart_when_the_setting_is_written_but_not_loaded(self):
        self.installed()
        lines = self.guard_report()
        self.assertEqual([level for level, _ in lines], ["WARN", "WARN"])
        self.assertIn("not active in this session yet", lines[0][1])
        self.assertIn("not active in this session yet", lines[1][1])

    def test_install_and_fix_write_the_claude_path_setting_and_it_is_not_committed(self):
        f = self.installed()
        guard_dir = str(self.proj / "tools/agents/guard")
        self.assertEqual(json.loads(f.read_text())["env"]["PATH"].split(os.pathsep)[0], guard_dir, "install writes it")
        self.assertTrue(os.access(self.proj / "tools/agents/guard/git", os.X_OK), "the installed git shim is executable")
        self.assertIn(".claude/settings.local.json", (self.proj / ".gitignore").read_text().splitlines())
        f.write_text(json.dumps({"env": {"FOO": "1"}, "permissions": {"allow": ["Bash(ls)"]}}))
        self.guard_report([guard_dir], fix=True)
        cfg = json.loads(f.read_text())
        self.assertEqual((cfg["env"]["FOO"], cfg["permissions"]["allow"]), ("1", ["Bash(ls)"]), "other keys kept")
        path = cfg["env"]["PATH"].split(os.pathsep)
        self.assertEqual((path[0], path.count(guard_dir)), (guard_dir, 1), "no duplicate guard entries")
        f.write_text("not json")
        rep = setup.Report()
        setup.ensure_claude_path(self.proj, rep, True)
        self.assertEqual(f.read_text(), "not json", "a file we can't parse is left alone")
        self.assertEqual([l for l, _ in rep.lines], ["WARN"])

    def test_check_without_fix_never_writes_the_setting(self):
        self.installed().unlink()
        self.guard_report()
        self.assertFalse((self.proj / ".claude/settings.local.json").exists())

    def test_marker_names_match_between_the_shim_and_setup(self):
        for route in ("hook", "path"):
            self.assertFalse(setup.guard_seen(self.proj, route))
            guard.record_seen(route, str(self.proj))
            self.assertTrue(setup.guard_seen(self.proj, route), route)

    def test_skills_resolved_by_path(self):
        cfg = json.loads((TPL / "docs/agents/skills.json").read_text())
        self.assertEqual(cfg["required"], [], "no Matt skill is required")
        self.run_py(self.setup_py, "install", "--project", self.proj, cwd=self.proj)
        resolved = json.loads((self.proj / ".work/skills.json").read_text())
        self.assertEqual(resolved, {}, "no outside skill is resolved")
        for name in ("bt-codebase-design", "bt-wait-what", "bt-writing-for-agents"):
            for d in (".claude", ".agents"):
                with self.subTest(skill=name, dest=d):
                    self.assertTrue((self.proj / d / "skills" / name / "SKILL.md").exists())

        # Path resolution still works for an optional skill, without requiring it.
        skills = self.ws / ".agents/skills"
        (skills / "helper").mkdir(parents=True)
        (skills / "helper" / "SKILL.md").write_text("# helper\n")
        cfg_path = self.proj / "docs/agents/skills.json"
        local = json.loads(cfg_path.read_text())
        local["optional"] = ["helper"]
        cfg_path.write_text(json.dumps(local))
        self.run_py(self.proj / "tools/agents/setup", "check", "--quick", "--fix", cwd=self.proj)
        resolved = json.loads((self.proj / ".work/skills.json").read_text())
        self.assertTrue(resolved["helper"].startswith(str(skills)))

    def test_check_skills_never_requires_an_outside_skill(self):
        self.run_py(self.setup_py, "install", "--project", self.proj, cwd=self.proj)
        cfg_path = self.proj / "docs/agents/skills.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["required"] = ["matt-skill-not-installed"]
        cfg_path.write_text(json.dumps(cfg))
        rep = setup.Report()
        setup.check_skills(self.proj, rep, fix=True)
        self.assertFalse(rep.failed, [m for level, m in rep.lines if level == "FAIL"])
        self.assertNotIn("matt-skill-not-installed", (self.proj / ".work/skills.json").read_text())


class WorkflowTest(unittest.TestCase):
    """The Action must stay green for read-only events and avoid racing comments."""

    @classmethod
    def setUpClass(cls):
        cls.text = (TPL / ".github/workflows/agents-contract.yml").read_text()

    def test_fork_and_dependabot_events_lint_without_act(self):
        # A hard-coded `--act` makes gh 403 on fork/Dependabot PRs and reddens the run.
        self.assertNotIn("lint-event --act", self.text)
        self.assertNotIn("head.repo.fork", self.text)
        self.assertIn("github.event.pull_request.head.repo.full_name != github.repository", self.text)
        self.assertIn("dependabot[bot]", self.text)
        self.assertIn("lint-event $CONTRACT_ACT", self.text)
        # In a GitHub expression `cond && '' || x` always yields x ('' is falsy),
        # so the empty value must be the || branch, never the && branch.
        self.assertNotIn("&& ''", self.text)
        self.assertIn("&& '--act' || ''", self.text)

    def test_no_concurrency_group_drops_event_checks(self):
        self.assertNotIn("concurrency:", self.text)
        self.assertNotIn("cancel-in-progress", self.text)

    def test_checkout_is_pinned_to_a_full_commit_sha(self):
        self.assertRegex(self.text, r"uses: actions/checkout@[0-9a-f]{40} # v4\.\d+\.\d+")


class ReviewFindings(unittest.TestCase):
    """6.3 review findings: approvals, fail-closed reads, test paths and full file lists."""


    def test_owner_approval_needs_an_exact_unsigned_line(self):
        head = "a" * 40
        pr = {"headRefOid": head, "body": "Closes #1\n\n— implementer", "comments": []}
        at = lambda body, when="2026-11-20T00:00:00Z": {"body": body, "createdAt": when}
        reviewed = at(f"Approved\n\nHead: {head}\n\n— orchestrator", "2026-11-19T00:00:00Z")
        self.assertIsNone(ticket.owner_approval(pr))
        for body in ("Approved: I checked it", "approvals are fine", "Approved\n\n— implementer"):
            pr["comments"] = [reviewed, at(body)]
            self.assertIsNone(ticket.owner_approval(pr), body)
        for body in ("Approved", "APPROVED.", "approved\n\nI checked it."):
            pr["comments"] = [reviewed, at(body)]
            self.assertIsNotNone(ticket.owner_approval(pr), body)
        pr["comments"] = [reviewed, at("Approved", "2026-11-18T00:00:00Z")]
        self.assertIsNone(ticket.owner_approval(pr), "before the reviewer's note for this head")
        pr["comments"] = [at("Approved")]
        self.assertIsNone(ticket.owner_approval(pr), "no reviewer note for this head to follow")
        pr["comments"] = [reviewed, at("Approved"), at("Changes requested\n\n— orchestrator", "2026-11-21T00:00:00Z")]
        self.assertIsNone(ticket.owner_approval(pr))
        pr["comments"] = [reviewed, at("Approved")]
        pr["headRefOid"] = "b" * 40                       # pushed since the review
        self.assertIsNone(ticket.owner_approval(pr))

    def test_owner_note_must_be_signed_by_the_orchestrator(self):
        head = "a" * 40
        note = lambda sig: {"body": f"Approved\n\nHead: {head}\n\nOwner: \"ship it\"\n\n— {sig}",
                            "createdAt": "2026-11-20T00:00:00Z"}
        by_author = {"headRefOid": head, "body": "Closes #1\n\n— orchestrator",
                     "comments": [note("implementer")]}
        self.assertIsNone(ticket.owner_approval(by_author), "another role is not the owner's proxy")
        by_other = {"headRefOid": head, "body": "Closes #1\n\n— implementer",
                    "comments": [note("orchestrator")]}
        self.assertIsNotNone(ticket.owner_approval(by_other))

    def test_test_paths_are_segments_and_filename_patterns(self):
        for p in ("tests/test_x.py", "test/x.py", "spec/a.py", "__tests__/a.py",
                  "a/b/tests/c.py", "test_x.py", "x_test.py", "x.test.js", "x.spec.ts"):
            with self.subTest(path=p):
                self.assertTrue(ticket.is_test_path(p))
        for p in ("latest.md", "attestation.py", "src/contest.py", "src/testing.py"):
            with self.subTest(path=p):
                self.assertFalse(ticket.is_test_path(p))

    def test_a_stuck_handoff_never_anchors_the_owner_approval(self):
        # A stuck handoff may name a commit that was never pushed; a later push of that head must not
        # let an older owner comment count.
        old, head = "a" * 40, "b" * 40
        sig = "\n\n— implementer#1"
        handoff = lambda status, commit, when: {
            "createdAt": when, "body": f"Handoff\n**Status:** {status}\n**State:** branch t/5 @ {commit[:7]}{sig}"}
        owner = {"createdAt": "2026-11-03T00:00:00Z", "body": "Approved"}
        pr = {"headRefOid": head, "comments": [owner], "body": "Closes #5"}
        stuck = handoff("stuck", head, "2026-11-01T00:00:00Z")
        done_old = handoff("done", old, "2026-11-02T00:00:00Z")
        self.assertIsNone(ticket.head_anchor(pr, [stuck, done_old]))
        self.assertIsNone(ticket.owner_approval(pr, [stuck, done_old]), "approved before this head had any anchor")
        done = handoff("done", head, "2026-11-02T12:00:00Z")
        self.assertEqual(ticket.head_anchor(pr, [stuck, done]), "2026-11-02T12:00:00Z")
        self.assertIsNotNone(ticket.owner_approval(pr, [stuck, done_old, done]), "a done handoff on origin anchors it")
        self.assertEqual(ticket.head_anchor(pr, [handoff("DONE", head, "2026-11-02T12:00:00Z")]), "2026-11-02T12:00:00Z")

    def test_pr_files_uses_the_full_diff_not_the_view_files(self):
        class R:
            def run(self, args):
                self.args = args
                return "\n".join(f"src/f{i}.py" for i in range(120))
        r = R()
        files = ticket.pr_files(mock.Mock(r=r), {"number": 5, "files": [{"path": "one.py"}]})
        self.assertEqual(len(files), 120)
        self.assertEqual(r.args, ["gh", "pr", "diff", "5", "--name-only"])

    def test_truncated_comments_are_re_read_only_when_listed(self):
        row = {"number": 1, "comments": [{"body": "x"}] * 100,
               "labels": [{"name": "needs-review"}], "body": "", "title": "t"}
        self.assertTrue(ticket.comments_truncated(row))
        ctx = mock.Mock(labels=LABELS)
        full = {**row, "comments": [{"body": "Claimed\n\n— implementer"}] * 101}
        ctx.issue.return_value = full
        out = ticket.full_comment_issues(ctx, [row], {})
        self.assertEqual(out[0], full)
        ctx.issue.assert_called_once_with(1)

    def test_report_last_re_reads_truncated_lists_only_on_fallback(self):
        rows = [{"number": 1, "comments": [{"body": "filler"}] * 100}]
        ctx = mock.Mock(orch="orchestrator")
        ctx.using_copy.return_value = False
        ctx.mirror_or_gh.return_value = rows
        ctx.issue.return_value = {"number": 1, "comments": [
            {"body": "Report\n\n— orchestrator", "createdAt": "2026-01-02T00:00:00Z"}]}
        self.assertEqual(ticket.report_last(ctx, None), "2026-01-02T00:00:00Z")
        ctx.issue.assert_called_once_with(1)
        ctx.reset_mock()
        ctx.using_copy.return_value = True
        ctx.mirror_or_gh.return_value = rows
        self.assertEqual(ticket.report_last(ctx, None), "")
        ctx.issue.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class RepoName(unittest.TestCase):
    def test_repo_comes_from_the_origin_url_without_an_api_call(self):
        for url, want in (("git@github.com:o/demo.git", "o/demo"), ("https://github.com/o/demo", "o/demo"),
                          ("https://github.com/o/demo.git/", "o/demo")):
            calls = []

            class R:
                def run(self, args, check=True, **k):
                    calls.append(args)
                    return url + "\n"

                def json(self, args):
                    raise AssertionError("no gh call expected")
            ctx = ticket.Ctx.__new__(ticket.Ctx)
            ctx.r = R()
            self.assertEqual(ctx.repo(), want)
            self.assertEqual(calls, [["git", "remote", "get-url", "origin"]])

    def test_rebuild_clears_in_place_so_open_connections_survive(self):
        g, root = FakeGitHub(), Path(tempfile.mkdtemp()) / "demo"
        (root / "docs/agents").mkdir(parents=True)
        runner = FakeGitHubRunner(g)
        runner.run(["gh", "issue", "create", "--title", "A", "--body-file", "-"], input=SLICE)
        m = mirror.sync(runner, "o/demo", root=root)
        held = sqlite3.connect(str(m.path))              # another agent's open connection
        inode = m.path.stat().st_ino
        mirror.rebuild(runner, "o/demo", root=root)
        self.assertEqual(m.path.stat().st_ino, inode)     # same file, cleared and refilled
        self.assertEqual(held.execute("SELECT count(*) FROM issues").fetchone()[0], 1)
        held.close()


class Guard616(unittest.TestCase):
    """6.16: more ways to write the repo or post a reserved comment, all refused."""

    def refused(self, *argvs):
        for argv in argvs:
            with self.subTest(argv=argv):
                self.assertTrue(guard.refusal(list(argv)))

    def test_raw_api_writes_that_skip_ticket_py(self):
        self.refused(
            ["api", "-X", "POST", "repos/o/r/merges", "-f", "base=main", "-f", "head=x"],
            ["api", "-XPUT", "repos/o/r/contents/README.md", "-f", "message=m", "-f", "content=eA=="],
            ["api", "--method", "DELETE", "repos/o/r/contents/README.md"],
            ["api", "-X", "POST", "repos/o/r/git/refs", "-f", "ref=refs/heads/x", "-f", "sha=1"],
            ["api", "--method", "PATCH", "repos/o/r/git/refs/heads/main", "-f", "sha=1"],
            ["api", "graphql", "-f", "query=mutation{mergeBranch(input:{}){mergeCommit{oid}}}"],
            ["api", "graphql", "-f", "query=mutation{createCommitOnBranch(input:{}){commit{oid}}}"],
            ["api", "graphql", "-f", "query=mutation{updateRef(input:{}){ref{id}}}"])
        self.assertIsNone(guard.refusal(["api", "repos/o/r/contents/README.md"]))
        self.assertIsNone(guard.refusal(["api", "repos/o/r/git/refs/heads/main"]))




    def test_status_labels_are_matched_without_regard_to_case(self):
        self.refused(["issue", "edit", "5", "--add-label", "Needs-Review"],
                     ["pr", "edit", "5", "--remove-label=IN-PROGRESS"],
                     ["issue", "create", "--label", "Ready-For-Agent"],
                     ["pr", "create", "--label=Needs-Review"])


class ReadFailures616(unittest.TestCase):
    """6.16: unreadable inputs end as one REFUSED line naming the file, never a traceback."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_read_file_names_the_file_and_the_problem(self):
        binary = self.tmp / "bin.md"
        binary.write_bytes(b"\xff\xfe\x00bad")
        for path, why in ((self.tmp / "missing.md", "doesn't exist"), (self.tmp, "is a directory"),
                          (binary, "isn't UTF-8 text")):
            with self.subTest(path=path), self.assertRaises(ticket.ContractError) as cm:
                ticket.read_file(str(path))
            self.assertIn(str(path), str(cm.exception))
            self.assertIn(why, str(cm.exception))

    def run_main(self, root, *argv):
        err, cwd = io.StringIO(), os.getcwd()
        os.chdir(root)
        try:
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                rc = ticket.main(list(argv))
        finally:
            os.chdir(cwd)
        return rc, err.getvalue()

    def test_a_missing_file_flag_is_a_refusal(self):
        rc, err = self.run_main(self.tmp, "lint", "ticket", str(self.tmp / "missing.md"))
        self.assertEqual(rc, 2)
        self.assertIn("REFUSED", err)
        self.assertIn("missing.md", err)

    def test_malformed_config_files_are_refusals_naming_the_file(self):
        agents = self.tmp / "docs/agents"
        agents.mkdir(parents=True)
        (agents / "labels.json").write_text(json.dumps(LABELS))
        (agents / "project.json").write_text("{not json")
        rc, err = self.run_main(self.tmp, "--as", "orchestrator", "status")
        self.assertEqual((rc, "REFUSED" in err, "docs/agents/project.json" in err), (2, True, True), err)
        self.assertNotIn("Traceback", err)
        (agents / "project.json").write_text("{}")
        (agents / "labels.json").write_text("[1, 2")
        rc, err = self.run_main(self.tmp, "--as", "orchestrator", "status")
        self.assertEqual((rc, "REFUSED" in err, "docs/agents/labels.json" in err), (2, True, True), err)


class Cleanups616(unittest.TestCase):
    def test_dead_and_duplicate_helpers_are_gone(self):
        self.assertFalse(hasattr(ticket, "probes_green"))
        self.assertFalse(hasattr(ticket.Ctx, "harness"))

    def test_the_session_mismatch_message_speaks_of_roles(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"AGENT_SIGNATURE": "orchestrator"}), \
                contextlib.redirect_stderr(err):
            rc = ticket.main(["--as", "implementer", "status"])
        self.assertEqual(rc, 2)
        self.assertIn("sign as the role you are", err.getvalue())
        self.assertNotIn("harness", err.getvalue())

    def test_only_the_entry_point_carries_the_docstring_once(self):
        from ticketlib import cli
        self.assertNotIn("__main__", Path(cli.__file__).read_text())



class RawCommentsRefused(unittest.TestCase):
    """Agents write comments only through `ticket.py note`: the guard refuses every raw comment write."""

    def test_every_raw_comment_write_is_refused_with_a_pointer_to_note(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        bad = tmp / "bad.txt"
        bad.write_bytes(b"\xff\xfeApproved")
        cases = [
            ["issue", "comment", "5", "--body", "Pushing back: fine"],
            ["pr", "comment", "5", "-b", "ok"],
            ["issue", "comment", "5", "-b", "ok", "-b", "Approved"],
            ["issue", "comment", "5", "--body-file", str(bad)],
            ["pr", "comment", "5", "--body-file", "-"],
            ["pr", "review", "5", "--comment", "-b", "x"],
            ["pr", "review", "5", "-c", "-b", "x"],
            ["api", "repos/o/r/issues/5/comments", "-f", "body=hello"],
            ["api", "-X", "POST", "repos/o/r/pulls/5/comments", "-F", "body=@-"],
            ["api", "repos/o/r/issues/5/comments", "--input", "-"],
            ["api", "repos/o/r/commits/abc123/comments", "-f", "body=x"],
            ["api", "-X", "PATCH", "repos/o/r/issues/comments/123", "-f", "body=x"],
            ["api", "-X", "PATCH", "repos/o/r/pulls/comments/123", "-f", "body=x"],
            ["api", "repos/o/r/pulls/5/comments/9/replies", "-f", "body=x"],
            ["api", "graphql", "-f", 'query=mutation{addComment(input:{subjectId:"X",body:"hello"}){clientMutationId}}'],
            ["api", "graphql", "-f", 'query=mutation{updateIssueComment(input:{id:"X",body:"x"}){clientMutationId}}'],
            ["api", "graphql", "-f", 'query=mutation{addPullRequestReviewComment(input:{body:"x"}){clientMutationId}}'],
            ["api", "graphql", "-f", 'query=mutation{addPullRequestReviewThreadReply(input:{body:"x"}){clientMutationId}}'],
            ["api", "graphql", "-f", 'query=mutation{addPullRequestReview(input:{body:"x"}){clientMutationId}}'],
        ]
        query = tmp / "q.graphql"
        query.write_text('mutation{addComment(input:{subjectId:"X",body:"hello"}){clientMutationId}}')
        cases.append(["api", "graphql", "-F", "query=@" + str(query)])
        for argv in cases:
            with self.subTest(argv=argv):
                why = guard.refusal(argv)
                self.assertTrue(why)
                self.assertIn("ticket.py note", why)
                self.assertNotIn("\n", why)

    def test_reads_and_unrelated_writes_still_pass(self):
        for argv in (["issue", "view", "5", "--comments"], ["api", "repos/o/r/issues/5/comments"],
                     ["api", "repos/o/r/issues/comments/9"],
                     ["api", "graphql", "-f", "query={viewer{login}}"],
                     ["issue", "create", "-R", "o/master", "--title", "x"]):
            with self.subTest(argv=argv):
                self.assertIsNone(guard.refusal(argv))


class GuardAllowlist(unittest.TestCase):
    """The gh guard allows reads and the contract's raw writes and refuses every other gh write."""

    GENERIC = "raw gh writes outside the contract's list are refused"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, self.cwd)

    def gql(self, mutation: str) -> list[str]:
        return ["api", "graphql", "-f", "query=mutation{" + mutation + "{clientMutationId}}"]

    def test_reads_and_the_contract_writes_pass(self):
        (self.tmp / "viewer.json").write_text(json.dumps({"query": "{viewer{login}}"}))
        for argv in (["issue", "view", "5", "--json", "comments"], ["issue", "list", "--state", "open"],
                     ["issue", "status"], ["pr", "view", "5"], ["pr", "list"], ["pr", "status"], ["pr", "diff", "5"],
                     ["pr", "checks", "5"], ["search", "issues", "x"], ["browse", "--no-browser"], ["auth", "status"],
                     ["repo", "view", "--json", "nameWithOwner"], ["run", "view", "9"], ["run", "list"],
                     ["run", "watch", "9"], ["label", "list"], ["status"], ["--version"], ["pr", "merge", "--help"],
                     ["pr", "ls"], ["pr", "co", "5"], ["issue", "ls"], ["repo", "list"], ["repo", "ls"], ["run", "ls"],
                     ["workflow", "ls"], ["release", "ls"], ["label", "ls"], ["pr", "list", "-R", "o/r", "--search", "x"],
                     ["api", "repos/o/r/contents/schema.graphql"], ["api", "-X", "GET", "repos/o/r/labels/graphql"],
                     ["pr", "checkout", "5"], ["repo", "clone", "o/r"], ["run", "download", "9"],
                     ["workflow", "list"], ["workflow", "view", "ci.yml"], ["release", "list"], ["release", "view"],
                     ["-R", "o/r", "pr", "view", "5"],
                     ["api", "repos/o/r/issues/5"], ["api", "rate_limit", "--jq", ".resources"],
                     ["api", "repos/{owner}/{repo}/issues/5", "--jq", ".issue_dependencies_summary.blocked_by"],
                     ["api", "-X", "GET", "search/issues", "-f", "q=is:open"],
                     ["api", "graphql", "-f", "query={viewer{login}}"], ["api", "/graphql", "-f", "query={viewer{login}}"],
                     ["api", "graphql", "--input", "viewer.json"],
                     ["pr", "create", "--title", "x", "--body-file", "b.md", "--label", "bug"],
                     ["pr", "edit", "5", "--body-file", "b.md"], ["pr", "edit", "5", "-F", "b.md"],
                     ["issue", "edit", "5", "--body-file", "b.md"], ["issue", "edit", "5", "--add-label", "needs-triage"],
                     ["issue", "create", "-R", "o/master", "--title", "x"],
                     ["issue", "create", "--repo=o/master", "--title", "x"],
                     ["api", "repos/o/r/pulls", "--method", "POST", "-f", "title=t", "-f", "head=h", "-f", "base=b",
                      "-F", "body=@b.md"],
                     ["api", "repos/o/r/pulls", "-f", "title=t"], ["api", "-X", "POST", "repos/o/r/pulls/", "-f", "title=t"]):
            with self.subTest(argv=argv):
                self.assertIsNone(guard.refusal(argv))

    def test_the_reviewers_probe_cases_are_refused(self):
        (self.tmp / "q.json").write_text(r'{"query":"mutation{\u0061ddComment(input:{}){clientMutationId}}"}')
        (self.tmp / "esc.json").write_text(r'{"query":"\u006dutation{addComment(input:{}){subject{id}}}"}')
        (self.tmp / "lab.json").write_text(r'{"query":"mutation{updateIssue(input:{id:\"I\",labelIds:[\"L\"]}){clientMutationId}}"}')
        cases = [
            ["api", "/graphql", "-f", 'query=mutation{addComment(input:{subjectId:"X",body:"Approved"}){clientMutationId}}'],
            ["api", "https://api.github.com/graphql", "-f", "query=mutation{mergePullRequest(input:{}){clientMutationId}}"],
            ["api", "HTTPS://API.GITHUB.COM/GraphQL/", "-f", "query=mutation{x{y}}"],
            ["api", "graphql?x=1", "-f", "query=mutation{x{y}}"],
            ["api", "graphql", "--input", "q.json"], ["api", "graphql", "--input", "esc.json"],
            ["api", "graphql", "--input", "lab.json"], ["api", "graphql", "--input", "missing.json"],
            ["api", "graphql", "--input", "-"],
            ["api", "graphql", "-F", "query=@missing.graphql"],
            ["api", "repos/o/r/issues/5/comments", "--method=post", "--input", "q.json"],
            ["pr", "review", "5", "-cbApproved"], ["pr", "review", "5", "-rb", "x"], ["pr", "review", "5", "-ab", "x"],
            ["pr", "review", "5"], ["pr", "review", "5", "--approve"],
            self.gql("deleteIssueComment(input:{id:\"X\"})"), self.gql("minimizeComment(input:{subjectId:\"X\"})"),
            self.gql("addPullRequestReviewThread(input:{body:\"y\"})"),
            self.gql("updateIssue(input:{id:\"I\",labelIds:[\"L\"]})"),
            self.gql("updateIssue(input:{id:\"I\",state:CLOSED})"),
            self.gql("updatePullRequest(input:{pullRequestId:\"P\",labelIds:[\"L\"]})"),
            self.gql("createIssue(input:{repositoryId:\"R\",title:\"t\",labelIds:[\"L\"]})"),
            ["api", "-X", "PATCH", "repos/o/r/issues/5", "-f", "labels[]=landed-on-integration"],
            ["api", "-X", "DELETE", "repos/o/r/issues/comments/9"], ["api", "--method", "get", "repos/o/r/issues/5", "--input", "q.json"],
            ["api", "repos/o/r/issues/5/labels", "-f", "labels[]=x"],
            ["api", "repos/o/r/pulls/5", "-X", "PATCH", "-f", "state=closed"],
            ["api", "repos/o/r/pulls/5/merge", "-X", "PUT"],
            ["api", "repos/o/r/pulls", "-X", "PUT", "-f", "title=t"],
            ["api", "repos/o/r/pulls/5/merge", "-f", "merge_method=merge"],
            ["api", "repos/o/r/pulls/5/requested_reviewers", "-f", "reviewers[]=x"],
            ["api", "-X", "GET", "repos/o/r/issues/5", "--input", "q.json"],
            ["pr", "merge", "5", "--body", "--help"],
            ["issue", "edit", "5", "--add-label", "Landed-On-Integration"],
            ["issue", "edit", "5", "--title", "x"], ["issue", "edit", "5", "--add-assignee", "me"],
            ["issue", "edit", "5", "--body", "x", "--add-label", "bug"], ["pr", "edit", "5", "--add-label", "needs-triage"],
            ["pr", "edit", "5", "--title", "x"], ["pr", "edit", "5", "--base", "main"],
            ["pr", "create", "-dlin-progress"], ["pr", "create", "-l", "In-Progress,bug"],
            ["issue", "create", "--title", "x"], ["issue", "create", "-R", "o/m", "-lspec"],
            ["alias", "set", "m", "pr merge"], ["alias", "list"], ["m", "5"], ["extension", "install", "o/gh-x"],
            ["pr", "close", "5"], ["pr", "ready", "5"], ["pr", "reopen", "5"], ["issue", "reopen", "5"],
            ["issue", "delete", "5"], ["issue", "transfer", "5", "o/x"], ["release", "create", "v1"],
            ["secret", "set", "X"], ["variable", "set", "X"], ["workflow", "run", "x"], ["run", "rerun", "9"],
            ["auth", "token"], ["auth", "login"], ["repo", "delete", "o/r"], ["repo", "edit"], ["--unknown"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                why = guard.refusal(argv)
                self.assertTrue(why)
                self.assertNotIn("\n", why)

    def test_a_flag_whose_value_looks_like_a_flag_is_refused(self):
        want = "a flag's value looks like a flag; pass values plainly"
        cases = [
            ["api", "-p", "-R", "-X", "PUT", "repos/o/r/pulls/1/merge"],
            ["api", "-q", "-R", "-X", "PUT", "repos/o/r/pulls/1/merge"],
            ["api", "-q", "--hostname", "-X", "PUT", "repos/o/r/pulls/1/merge"],
            ["api", "-q", "--repo", "-X", "PUT", "repos/o/r/pulls/1/merge"],
            ["api", "-H", "-R", "-X", "PUT", "repos/o/r/pulls/1/merge"],
            ["issue", "edit", "1", "-R", "o/r", "--body", "-R", "--add-label", "in-progress"],
            ["issue", "edit", "1", "--body", "-R", "--add-label", "in-progress"],
            ["issue", "create", "-t", "-R", "--label", "in-progress", "-b", "x"],
            ["issue", "create", "-t", "-R", "-b", "y"],
            ["issue", "create", "-R", "-t", "x"],
            ["pr", "create", "-t", "-R", "-l", "in-progress"],
            ["pr", "create", "-l", "-R", "-l", "in-progress"],
            ["pr", "create", "-cb", "-R"],
            ["-R", "-X", "pr", "view", "5"], ["pr", "view", "5", "--repo", "--json"],
            ["pr", "-R", "-X", "view", "5"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                self.assertEqual(guard.refusal(argv), want)

    def test_attached_values_and_bare_stdin_dash_are_not_flags(self):
        for argv in (["issue", "edit", "5", "--body=-x"], ["issue", "edit", "5", "-b-x"],
                     ["pr", "create", "--title=-x"], ["api", "repos/o/r/issues/5", "-q=-x"]):
            with self.subTest(argv=argv):
                self.assertIsNone(guard.refusal(argv))
        self.assertTrue(guard.refusal(["api", "graphql", "--input", "-"]))

    def test_only_the_exact_graphql_endpoint_is_graphql(self):
        cases = [
            ["api", "-X", "PUT", "repos/o/r/contents/schema.graphql", "-f", "message=x", "-f", "content=eA==", "-f", "branch=main"],
            ["api", "-X", "DELETE", "repos/o/r/git/refs/heads/graphql"],
            ["api", "-X", "DELETE", "repos/o/r/labels/graphql"],
            ["api", "-X", "PATCH", "repos/o/r/issues/graphql", "-f", "state=closed"],
            ["api", "repos/o/r/labels/graphql", "-f", "name=x"],
            ["api", "https://api.github.com/repos/o/r/graphql", "-X", "DELETE"],
            ["api", "-X", "DELETE", "repos/o/r/git/refs/heads/GraphQL"],
            ["api", "graphql", "repos/o/r/pulls/5/merge", "-X", "PUT"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                self.assertTrue(guard.refusal(argv))
        for argv in (["api", "graphql", "-f", "query={viewer{login}}"], ["api", "/graphql/", "-f", "query={viewer{login}}"],
                     ["api", "https://api.github.com/graphql?a=1", "-f", "query={viewer{login}}"],
                     ["api", "GraphQL", "-f", "query={viewer{login}}"]):
            with self.subTest(argv=argv):
                self.assertIsNone(guard.refusal(argv))

    def test_issue_create_needs_the_masters_repo_when_the_manifest_names_one(self):
        root = self.tmp / "proj"
        (root / "docs/agents").mkdir(parents=True)
        old = guard.ROOT
        guard.ROOT = root
        self.addCleanup(setattr, guard, "ROOT", old)
        manifest = root / "docs/agents/.contract-manifest.json"
        create = lambda *r: guard.refusal(["issue", "create", *r, "--title", "x"])
        manifest.write_text(json.dumps({"master_repo": "Owner/Baton"}))
        self.assertIsNone(create("-R", "owner/baton"))
        self.assertIsNone(create("--repo=OWNER/BATON"))
        self.assertIsNone(create("-ROwner/Baton"))
        for r in (("-R", "o/other"), ("-R", "owner/baton", "-R", "o/other"), ("-R", ""), ("-R", "x/Owner/Baton"), ()):
            with self.subTest(repo=r):
                self.assertTrue(create(*r))
        for value in (None, ""):
            manifest.write_text(json.dumps({"master_repo": value}))
            self.assertIsNone(create("-R", "o/any"))
            self.assertTrue(create())
        manifest.write_text("not json")
        self.assertIsNone(create("-R", "o/any"))
        manifest.unlink()
        self.assertIsNone(create("-R", "o/any"))

    def test_refusals_name_ticket_py_or_the_contract_list(self):
        for argv, want in ((["alias", "set", "m", "x"], self.GENERIC), (["extension", "install", "x"], self.GENERIC),
                           (["api", "-X", "PATCH", "repos/o/r/collaborators/x"], self.GENERIC),
                           (["pr", "merge", "5"], "ticket.py merge"), (["issue", "close", "5"], "ticket.py close"),
                           (["pr", "review", "5", "-c"], "ticket.py note"),
                           (["pr", "review", "5", "--approve"], "ticket.py review"),
                           (["issue", "edit", "5", "--add-label", "in-progress"], "ticket.py claim"),
                           (["label", "create", "x"], "ticket.py labels"),
                           (["api", "repos/o/r/issues/5/comments", "-f", "body=x"], "ticket.py note"),
                           (["api", "-X", "PUT", "repos/o/r/pulls/5/merge"], "ticket.py"),
                           (["api", "graphql", "-f", "query=mutation{x{y}}"], "ticket.py")):
            with self.subTest(argv=argv):
                self.assertIn(want, guard.refusal(argv))

    def test_the_shim_refuses_with_one_line_and_the_contract_bypass_stays(self):
        gh = TPL / "tools/agents/guard/gh"
        env = {**os.environ, "PATH": f"{self.tmp}:{os.environ['PATH']}"}
        (self.tmp / "gh").write_text("#!/bin/sh\necho real-gh \"$@\"\n")
        (self.tmp / "gh").chmod(0o755)
        r = subprocess.run([sys.executable, str(gh), "alias", "set", "m", "pr merge"], capture_output=True, text=True, env=env, cwd=self.tmp)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("gh guard: refused", r.stderr)
        r = subprocess.run([sys.executable, str(gh), "alias", "set", "m", "x"], capture_output=True, text=True,
                           env={**env, "TICKET_CONTRACT_CALL": "1"}, cwd=self.tmp)
        self.assertEqual((r.returncode, r.stdout.split()[0]), (0, "real-gh"), r.stderr)


class PaidRunApprovalWording(unittest.TestCase):
    def approved(self, text):
        return ticket.paid_run_approval([{"body": text, "createdAt": "2026-11-01T00:00:00Z"}])

    def test_a_question_is_not_an_approval(self):
        for text in ("Approved? Not yet", "approved ?", "Approved?"):
            with self.subTest(text=text):
                self.assertIsNone(self.approved(text))

    def test_an_approved_comment_starts_with_approved(self):
        for text in ("Approved.", "Approved: one paid run, then stop", "approved, one run", "  APPROVED\nGo."):
            with self.subTest(text=text):
                self.assertTrue(self.approved(text))
        for text in ("Not approved", "Approvedly yes", "No, I have not approved it"):
            with self.subTest(text=text):
                self.assertIsNone(self.approved(text))


class LintPrHead76(unittest.TestCase):
    """7.6: `lint pr` without --head judges the PR by the current branch."""
    AGG = PR.replace("Closes #12\n", "")

    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo)
        git("init", "-q", "-b", "main", cwd=self.repo)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x", cwd=self.repo)
        self.files = {}
        for name, text in (("agg", self.AGG), ("ticket", PR)):
            (self.repo / f"{name}.md").write_text(text)

    def lint(self, name, *extra):
        err, cwd = io.StringIO(), os.getcwd()
        os.chdir(self.repo)
        try:
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                rc = ticket.main(["lint", "pr", str(self.repo / f"{name}.md"), *extra])
        finally:
            os.chdir(cwd)
        return rc

    def test_a_spec_branch_accepts_part_of_only(self):
        git("checkout", "-q", "-b", "spec/69-x", cwd=self.repo)
        self.assertEqual(self.lint("agg"), 0)

    def test_a_ticket_branch_still_needs_closes(self):
        git("checkout", "-q", "-b", "ticket/12-x", cwd=self.repo)
        self.assertEqual(self.lint("agg"), 1)
        self.assertEqual(self.lint("ticket"), 0)

    def test_an_explicit_head_overrides_the_branch(self):
        git("checkout", "-q", "-b", "spec/69-x", cwd=self.repo)
        self.assertEqual(self.lint("agg", "--head", "ticket/12-x"), 1)
        git("checkout", "-q", "-b", "ticket/12-x", cwd=self.repo)
        self.assertEqual(self.lint("agg", "--head", "spec/69-x"), 0)

    def test_a_detached_head_falls_back_to_a_ticket_pr(self):
        git("checkout", "-q", "--detach", cwd=self.repo)
        self.assertEqual(self.lint("agg"), 1)
        self.assertEqual(self.lint("ticket"), 0)

    def test_an_aggregate_body_with_a_closing_line_fails(self):
        for head in ("spec/69-x", "batch/3-x"):
            for kw in ("Closes", "fixes", "Resolves"):
                with self.subTest(head=head, kw=kw):
                    body = self.AGG.replace("Part of #10", f"Part of #10\n{kw} #12")
                    self.assertTrue(any("only" in x for x in ticket.lint_pr(body, head)))
        self.assertEqual(ticket.lint_pr(self.AGG, "spec/69-x"), [])
        self.assertEqual(ticket.lint_pr(PR, "ticket/12-x"), [])

    def test_a_spec_head_into_an_integration_branch_may_close_tickets(self):
        self.assertEqual(ticket.lint_pr(PR, "spec/69-x", base="batch/3-x"), [])

    def test_the_main_branch_may_have_another_name(self):
        body = self.AGG.replace("Part of #10", "Part of #10\nCloses #12")
        self.assertTrue(ticket.lint_pr(body, "spec/69-x", base="trunk", main="trunk"))
        self.assertEqual(ticket.lint_pr(body, "spec/69-x", base="main", main="trunk"), [])

    def test_the_cli_takes_a_base(self):
        git("checkout", "-q", "-b", "spec/69-x", cwd=self.repo)
        (self.repo / "closing.md").write_text(self.AGG.replace("Part of #10", "Part of #10\nCloses #12"))
        self.assertEqual(self.lint("closing"), 1)
        self.assertEqual(self.lint("closing", "--base", "batch/3-x"), 0)

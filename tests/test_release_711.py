"""7.11: OpenCode's check wants the worktree allow, and smoke checks only the extras of the role being smoked.

The smoke tests run a fake harness against a throwaway project, like test_release_710 (whose Base they reuse).
"""
import _tmp  # (first: temp files go under one root removed at exit)
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_setup_session import MASTER, TPL, setup  # noqa: E402
from test_release_710 import Base  # noqa: E402

DENY = {"action": "*", "resource": "*", "effect": "deny"}


def allow(action, resource="*"):
    return {"action": action, "resource": resource, "effect": "allow"}


# ------------------------------------------------------------------ fix 1: the worktree allow

class WorktreeAllow(unittest.TestCase):
    def check(self, rules, project=None, raw=None, name="demo"):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve() / "ws" / name
            (root / "docs/agents").mkdir(parents=True)
            (root / "opencode.json").write_text(raw if raw is not None else json.dumps({"permissions": rules}))
            if project is not None:
                (root / "docs/agents/project.json").write_text(json.dumps(project))
            rep = setup.Report()
            setup.check_opencode_permissions(root, rep)
            return root, [m for _, m in rep.lines]

    def folder(self, root):
        return root.parent / ".worktrees" / root.name

    def test_a_deny_first_list_without_the_worktree_allow_warns_with_the_real_path(self):
        base = [DENY] + [allow(a) for a in ("read", "edit", "write")] + [allow("external_directory", "/opt/**")]
        root, msgs = self.check(base)
        (msg,) = msgs
        wt = self.folder(root)
        self.assertIn(f'{{"action": "external_directory", "resource": "{wt}", "effect": "allow"}}', msg)
        self.assertIn(f'{{"action": "external_directory", "resource": "{wt}/**", "effect": "allow"}}', msg)
        self.assertIn("harnesses/opencode.md", msg)
        self.assertIn("relay", msg)

    def test_the_two_rules_with_the_real_path_are_quiet(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve() / "ws" / "demo"
            wt = self.folder(root)
            (root / "docs/agents").mkdir(parents=True)
            rules = [DENY, allow("external_directory", str(wt)), allow("external_directory", f"{wt}/**")]
            (root / "opencode.json").write_text(json.dumps({"permissions": rules}))
            rep = setup.Report()
            setup.check_opencode_permissions(root, rep)
            self.assertEqual(rep.lines, [])

    def test_a_later_deny_overrides_the_allow(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve() / "ws" / "demo"
            wt = self.folder(root)
            (root / "docs/agents").mkdir(parents=True)
            both = [allow("external_directory", str(wt)), allow("external_directory", f"{wt}/**")]
            for name, later in {"the folder": {"action": "external_directory", "resource": str(wt), "effect": "deny"},
                                "inside it": {"action": "external_directory", "resource": f"{wt}/**", "effect": "deny"},
                                "an ask for the folder": {"action": "external_directory", "resource": str(wt), "effect": "ask"},
                                "every external directory": {"action": "external_directory", "resource": "*", "effect": "deny"},
                                "every action": DENY}.items():
                with self.subTest(later=name):
                    (root / "opencode.json").write_text(json.dumps({"permissions": [DENY] + both + [later]}))
                    rep = setup.Report()
                    setup.check_opencode_permissions(root, rep)
                    (msg,) = [m for _, m in rep.lines if "worktree folder" in m]
                    self.assertIn(str(wt), msg)

    def test_only_the_folder_or_only_its_contents_is_not_enough(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve() / "ws" / "demo"
            wt = self.folder(root)
            (root / "docs/agents").mkdir(parents=True)
            for name, rules in {"folder only": [allow("external_directory", str(wt))],
                                "contents only": [allow("external_directory", f"{wt}/**")],
                                "another repo's folder": [allow("external_directory", f"{wt.parent / 'other'}/**")]}.items():
                with self.subTest(rules=name):
                    (root / "opencode.json").write_text(json.dumps({"permissions": [DENY] + rules}))
                    rep = setup.Report()
                    setup.check_opencode_permissions(root, rep)
                    self.assertEqual(len(rep.lines), 1, rep.lines)

    def test_one_broad_allow_covers_it(self):
        _, msgs = self.check([DENY, allow("external_directory", "*")])
        self.assertEqual(msgs, [])

    def test_a_list_that_is_not_deny_first_gets_only_the_deny_first_warning(self):
        for rules in ([], [allow("read"), DENY], [{"action": "shell", "resource": "*", "effect": "deny"}]):
            with self.subTest(rules=rules):
                _, msgs = self.check(rules)
                self.assertEqual(len(msgs), 1, msgs)
                self.assertIn("must start with", msgs[0])

    def test_no_opencode_json_or_a_broken_one_is_not_judged(self):
        with tempfile.TemporaryDirectory() as d:
            rep = setup.Report()
            setup.check_opencode_permissions(Path(d), rep)
            self.assertEqual(rep.lines, [])
        _, msgs = self.check(None, raw="{not json")
        self.assertEqual(msgs, [])

    def test_a_project_whose_implementer_is_on_another_harness_is_not_judged(self):
        base = {"roles": {"implementer": {"harness": "Claude Code", "model": "m", "effort": "high"}}}
        _, msgs = self.check([DENY], project=base)
        self.assertEqual(msgs, [])
        base["roles"]["implementer"]["harness"] = "OpenCode"
        _, msgs = self.check([DENY], project=base)
        self.assertEqual(len(msgs), 1, msgs)
        base["roles"]["implementer"]["harness"] = "Open Code"
        _, msgs = self.check([DENY], project=base)
        self.assertEqual(len(msgs), 1, msgs)

    def test_a_project_with_no_recorded_implementer_harness_is_judged(self):
        _, msgs = self.check([DENY], project={"roles": {"reviewer": {"harness": "Claude Code"}}})
        self.assertEqual(len(msgs), 1, msgs)
        _, msgs = self.check([DENY], project={})
        self.assertEqual(len(msgs), 1, msgs)

    def test_the_folder_is_the_one_setup_creates(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve() / "ws" / "demo"
            root.mkdir(parents=True)
            self.assertEqual(setup.worktree_folder(root), root.parent / ".worktrees" / "demo")
        src = (TPL / "tools/agents/setup.py").read_text()
        self.assertEqual(src.count('".worktrees" / main.name'), 1, "one place computes the folder")
        self.assertEqual(src.count("worktree_folder(root)"), 3, "check_opencode_permissions, setup's check and uninstall use it")

    def test_a_linked_worktree_gets_the_main_checkouts_folder(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            main = Path(d).resolve() / "ws" / "demo"
            main.mkdir(parents=True)
            git = lambda *a, cwd=main: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
            git("init", "-q", "-b", "main")
            git("-c", "user.email=t@e.com", "-c", "user.name=T", "commit", "-q", "--allow-empty", "-m", "x", "--no-verify")
            wt = main.parent / ".worktrees" / "demo" / "feat"
            git("worktree", "add", "-q", "-b", "feat", str(wt))
            self.assertEqual(setup.worktree_folder(wt), main.parent / ".worktrees" / "demo")

    def test_the_profile_and_the_setup_skill_say_what_check_warns_on(self):
        text = " ".join((MASTER / "harnesses/opencode.md").read_text().split())
        self.assertIn("or when the list doesn't allow the worktree folder and `<worktree folder>/**` as external directories", text)
        skill = " ".join((MASTER / "skills/bt-setup/SKILL.md").read_text().split())
        self.assertIn("the worktree folder", skill)
        self.assertIn("external_directory", skill)


# ------------------------------------------------------------------ fix 2: smoke checks the role's extras

class SmokeRoleExtras(Base):
    def smoke_role(self, role=None, mode=""):
        args = ["smoke", "--harness", "Fake", "--timeout", "60"] + (["--role", role] if role else [])
        return self.py(*args, mode=mode)

    def with_extras(self, **extras):
        self.set_config(extras=extras)
        self.roles(implementer={"harness": "Fake"}, reviewer={"harness": "Fake"})

    def test_an_implementer_only_extra_is_skipped_in_a_reviewer_smoke(self):
        self.with_extras(Context7=["implementer"], DeepWiki=["implementer"])
        r = self.smoke_role("reviewer")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("extra Context7", r.stdout)
        self.assertNotIn("extra DeepWiki", r.stdout)
        prompt = (self.proj / ".work/smoke/fake/prompt.md").read_text()
        self.assertNotIn("Context7", prompt)
        line = [l for l in self.smoke_section().splitlines() if "Fake reviewer" in l][0]
        self.assertIn("verified", line)
        self.assertNotIn("extra", line)
        self.assertTrue(setup.smoke_verified(self.proj, "Fake", "reviewer"))

    def test_the_same_extra_is_checked_in_an_implementer_smoke(self):
        self.with_extras(Context7=["implementer"])
        r = self.smoke_role("implementer")
        for check in ("extra Context7 project config", "extra Context7 tool call"):
            self.assertIn(check, r.stdout)
        self.assertIn("Call one Context7 tool", (self.proj / ".work/smoke/fake/prompt.md").read_text())
        line = [l for l in self.smoke_section().splitlines() if "Fake implementer" in l][0]
        self.assertIn("extra Context7 tool call", line)

    def test_an_implementer_extra_that_fails_does_not_fail_the_reviewer_smoke(self):
        self.with_extras(Context7=["implementer"])
        self.assertEqual(self.smoke_role("implementer", mode="extrafail").returncode, 1)
        r = self.smoke_role("reviewer", mode="extrafail")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(setup.smoke_verified(self.proj, "Fake", "reviewer"))

    def test_an_extra_with_no_roles_is_checked_for_both(self):
        self.with_extras(Context7=[])
        for role in ("implementer", "reviewer", None):
            r = self.smoke_role(role)
            self.assertIn("extra Context7 tool call", r.stdout, (role, r.stdout))

    def test_a_reviewer_extra_is_checked_in_a_reviewer_smoke_and_not_an_implementer_one(self):
        self.with_extras(Playwright=["reviewer"])
        self.assertIn("extra Playwright", self.smoke_role("reviewer").stdout)
        self.assertNotIn("extra Playwright", self.smoke_role("implementer").stdout)

    def test_no_role_behaves_as_the_implementer(self):
        self.with_extras(Context7=["implementer"], DeepWiki=["orchestrator"], Playwright=["reviewer"])
        r = self.smoke_role(None)
        self.assertIn("extra Context7", r.stdout)
        self.assertNotIn("extra DeepWiki", r.stdout)
        self.assertNotIn("extra Playwright", r.stdout)

    def test_an_orchestrator_smoke_checks_the_orchestrators_extras(self):
        self.set_config(extras={"DeepWiki": ["orchestrator"], "Context7": ["implementer"]})
        self.roles(orchestrator={"harness": "Fake"})
        r = self.smoke_role("orchestrator")
        self.assertIn("extra DeepWiki", r.stdout)
        self.assertNotIn("extra Context7", r.stdout)

    def test_an_unknown_extra_still_fails_for_the_roles_it_names(self):
        self.with_extras(Nonesuch=["reviewer"])
        self.assertEqual(self.smoke_role("reviewer").returncode, 1)
        self.assertEqual(self.smoke_role("implementer").returncode, 0)

    def test_smoke_chosen_picks_by_role(self):
        self.set_config(extras={"A": ["implementer"], "B": ["implementer", "reviewer"], "C": [], "D": "reviewer"})   # D: not a list, so no role list
        self.assertEqual(list(setup.smoke_chosen(self.proj, "implementer")), ["A", "B", "C", "D"])
        self.assertEqual(list(setup.smoke_chosen(self.proj, "reviewer")), ["B", "C", "D"])
        self.assertEqual(list(setup.smoke_chosen(self.proj, "orchestrator")), ["C", "D"])

    def test_the_profiles_no_longer_call_it_a_limitation(self):
        oc = " ".join((MASTER / "harnesses/opencode.md").read_text().split())
        cc = " ".join((MASTER / "harnesses/claude-code.md").read_text().split())
        self.assertNotIn("Known limitation, still true after 7.10", oc)
        self.assertNotIn("per-role extras limitation", cc)
        self.assertIn("7.11", oc)   # 7.14 removed the per-role extras notes with Serena's profile sections


class ContractVersion(unittest.TestCase):
    def test_the_contract_is_7_11_or_later(self):
        m = re.search(r"Contract-Version: (\d+)\.(\d+)", (TPL / "docs/agents/contract.md").read_text())
        self.assertTrue(m and (int(m.group(1)), int(m.group(2))) >= (7, 11))

    def test_design_records_the_release(self):
        text = (MASTER / "DESIGN.md").read_text()
        self.assertIn("(2026-12-05, contract 7.11).** MINOR.", text)


if __name__ == "__main__":
    unittest.main()

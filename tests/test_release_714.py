"""7.14: RTK and Serena are no longer extras; evidence stays unfiltered.

Smoke, extras and uninstall run against a throwaway project, like test_release_710 (whose Base they reuse).
"""
import _tmp  # (first: temp files go under one root removed at exit)
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import test_setup_session as tss  # noqa: E402
from test_setup_session import MASTER, TPL, setup  # noqa: E402
from test_release_710 import Base  # noqa: E402

GONE = ("RTK", "Serena")
REMOVED_AT = "removed in 7.14"


def doc(p) -> str:
    return " ".join(Path(p).read_text().split())


class ExtrasTable(unittest.TestCase):
    def test_extras_has_neither_and_keeps_the_other_three(self):
        self.assertEqual(list(setup.EXTRAS), ["Context7", "DeepWiki", "Playwright"])
        self.assertEqual(setup.REMOVED_EXTRAS, {"RTK": "7.14", "Serena": "7.14"})

    def test_no_extra_has_a_binary_check_any_more(self):
        for name, spec in setup.EXTRAS.items():
            self.assertNotIn("binary", spec, name)

    def test_the_code_has_no_rtk_evidence_plumbing(self):
        src = (TPL / "tools/agents/setup.py").read_text()
        for gone in ("extra RTK evidence", "plain_tail", "SMOKE-VERIFY", "verify_tail", 'which("rtk")', '"uvx"', "serena --help"):
            self.assertNotIn(gone, src, gone)

    def test_the_only_mentions_in_the_template_are_the_removal_and_the_bypass_guard(self):
        for p in (TPL.rglob("*")):
            if p.is_file() and p.suffix in (".py", ".md", ".json"):
                text = p.read_text()
                self.assertNotIn("RTK", text.replace('REMOVED_EXTRAS = {"RTK": "7.14", "Serena": "7.14"}', ""), p)
                if p.name != "setup.py":
                    self.assertNotIn("Serena", text, p)

    def test_the_project_md_extras_comment_no_longer_names_rtk(self):
        text = (TPL / "docs/agents/project.md").read_text()
        self.assertNotIn("RTK", text)
        self.assertIn("Playwright is for exploring, tests are the proof", text)


class OldProjects(Base):
    def listed(self, *names):
        """A project whose project.json and project.md Extras still carry the named extras, as 7.13 wrote them."""
        self.set_config(extras={n: ["implementer"] for n in names})
        md = self.proj / "docs/agents/project.md"
        lines = {"Serena": "- Serena [implementer]: Activate the project in Serena and use it for symbol search and edits.",
                 "RTK": "- RTK [implementer]: none (applies automatically once installed)"}
        md.write_text(setup.set_section(md.read_text(), "Extras", "\n".join(lines[n] for n in names)))

    def extras_md(self):
        return re.search(r"^## Extras\s*$(.*?)(?=^## )", self.md(), re.M | re.S).group(1)

    def test_enable_refuses_with_the_removal_message(self):
        before = (self.proj / "docs/agents/project.json").read_text()
        for name in GONE:
            r = self.py("extras", "enable", name)
            self.assertNotEqual(r.returncode, 0, name)
            self.assertIn(f"{name} was {REMOVED_AT}", r.stderr)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn("Context7", r.stderr, "it says what to choose from")
        self.assertEqual((self.proj / "docs/agents/project.json").read_text(), before)
        self.assertNotIn("RTK", self.extras_md())

    def test_enable_with_roles_is_refused_too(self):
        self.assertNotEqual(self.py("extras", "enable", "RTK", "--roles", "implementer").returncode, 0)

    def test_an_unknown_name_is_still_just_unknown(self):
        r = self.py("extras", "enable", "Nope")
        self.assertIn("unknown extra Nope", r.stderr)
        self.assertNotIn(REMOVED_AT, r.stderr)
        self.assertNotEqual(self.py("extras", "disable", "Nope").returncode, 0)

    def test_check_warns_on_each_removed_name_with_how_to_drop_it(self):
        self.listed("RTK", "Serena")
        rep = setup.Report()
        setup.check_extras(self.proj, rep)
        warns = [m for l, m in rep.lines if l == "WARN"]
        for name in GONE:
            hit = [m for m in warns if m.startswith(f"project.json extras names {name}")]
            self.assertEqual(len(hit), 1, (name, rep.lines))
            self.assertIn("no longer supported", hit[0])
            self.assertIn(f"{name} was {REMOVED_AT}", hit[0])
            self.assertIn(f"`setup.py extras disable {name}`", hit[0])
        self.assertFalse(rep.failed, "a warning, not a failure")
        self.assertFalse(any("doesn't know" in m for m in warns))

    def test_check_still_says_unknown_for_a_name_that_never_existed(self):
        self.set_config(extras={"Nope": ["implementer"]})
        rep = setup.Report()
        setup.check_extras(self.proj, rep)
        self.assertTrue(any("which this contract doesn't know" in m for _, m in rep.lines))

    def test_the_check_command_prints_the_warning(self):
        self.listed("RTK")
        r = self.py("check")
        self.assertIn("project.json extras names RTK, which is no longer supported", r.stdout)
        self.assertNotIn("Traceback", r.stderr)

    def test_disable_drops_a_removed_extra_and_its_session_start_line(self):
        self.listed("Serena", "RTK")
        self.assertIn("Activate the project in Serena", self.extras_md())
        for name in GONE:
            r = self.py("extras", "disable", name)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(f"disabled {name}", r.stdout)
        self.assertEqual(json.loads((self.proj / "docs/agents/project.json").read_text())["extras"], {})
        self.assertEqual(setup.parse_extras(self.md()), [])
        self.assertNotIn("Serena", self.extras_md())
        rep = setup.Report()
        setup.check_extras(self.proj, rep)
        self.assertEqual(rep.lines, [])

    def test_disable_leaves_a_live_extra_alone(self):
        self.listed("Serena")
        self.enable_live("Playwright")
        self.py("extras", "disable", "Serena")
        self.assertEqual(list(json.loads((self.proj / "docs/agents/project.json").read_text())["extras"]), ["Playwright"])
        self.assertEqual([e["name"] for e in setup.parse_extras(self.md())], ["Playwright"])

    def enable_live(self, name):
        r = self.py("extras", "enable", name)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_list_names_a_removed_extra_that_is_still_enabled(self):
        self.listed("RTK")
        out = self.py("extras", "list").stdout
        self.assertIn("RTK: RTK was removed in 7.14", out)
        self.assertIn("extras disable RTK", out)
        self.assertNotIn("Serena", out)
        self.assertEqual(sorted(l.split(":")[0] for l in out.splitlines() if "default roles" in l),
                         ["Context7", "DeepWiki", "Playwright"])

    def test_smoke_skips_a_removed_extra_with_the_same_note(self):
        self.listed("RTK", "Serena")
        r = self.smoke()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for name in GONE:
            self.assertEqual(self.level(r, f"extra {name}:"), "WARN")
            self.assertIn(f"{name} was {REMOVED_AT}", r.stdout)
        self.assertNotIn("extra RTK evidence", r.stdout)
        self.assertNotIn("extra Serena binary", r.stdout)
        prompt = (self.proj / ".work/smoke/fake/prompt.md").read_text()
        for name in GONE:
            self.assertNotIn(name, prompt)


class SmokeHasNoRtkEvidence(Base):
    def test_a_plain_smoke_has_no_evidence_line_and_the_prompt_prints_nothing_for_it(self):
        self.enable = lambda n: self.assertEqual(self.py("extras", "enable", n).returncode, 0)
        self.enable("Context7")
        r = self.smoke()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("evidence", r.stdout)
        self.assertNotIn("RTK", r.stdout)
        prompt = (self.proj / ".work/smoke/fake/prompt.md").read_text()
        self.assertNotIn("SMOKE-VERIFY", prompt)
        self.assertIn("Run exactly: echo tests passed", prompt, "the harness still runs the verify command")
        self.assertIn("Call one Context7 tool", prompt)

    def test_a_verify_command_that_prints_nothing_no_longer_fails_smoke(self):
        self.set_config(verify_command="true")
        r = self.smoke()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Survey714(tss.Survey):
    def test_the_inventory_lists_neither_and_still_lists_the_three_extras(self):
        got, out = self.survey()
        for name in got:
            self.assertNotRegex(name, r"RTK|Serena|uv", name)
        for want in ("Context7 extra (CONTEXT7_API_KEY)", "DeepWiki extra", "Playwright extra (node and npx)"):
            self.assertIn(want, got)
        self.tool("rtk")
        self.tool("serena")
        self.tool("uvx")
        got, out = self.survey()
        self.assertNotRegex(out, r"RTK|Serena|\buvx?\b")


class Gitignore(Base):
    OLD = "# Serena cache (baton)\n.serena/\n"

    def gi(self):
        return self.proj / ".gitignore"

    def test_ignored_dirs_no_longer_has_serena_and_the_old_block_is_only_recognised(self):
        self.assertNotIn(".serena", setup.IGNORED_DIRS)
        self.assertEqual(setup.RETIRED_IGNORED_DIRS, {".serena": "Serena cache (baton)"})
        self.assertEqual(setup.BLOCKS["# Serena cache (baton)"], [".serena/"])

    def test_install_check_fix_and_sync_add_no_serena_line(self):
        self.assertNotIn(".serena", self.gi().read_text() if self.gi().exists() else "")
        rep = setup.Report()
        setup.ensure_folders(self.proj, rep, fix=False)
        self.assertFalse(any(".serena" in m for _, m in rep.lines), rep.lines)
        self.py("check", "--fix")
        self.py("sync")
        self.assertNotIn("serena", self.gi().read_text().lower())

    def test_an_existing_line_is_not_stripped_or_duplicated_by_check_fix_or_sync(self):
        gi = self.gi()
        gi.write_text(gi.read_text().rstrip("\n") + "\n\n" + self.OLD)
        before = gi.read_text()
        self.py("check", "--fix")
        self.py("sync")
        text = gi.read_text()
        self.assertEqual(text.splitlines().count(".serena/"), 1)
        self.assertEqual(text.count("# Serena cache (baton)"), 1)
        self.assertIn(self.OLD, text)
        self.assertEqual(text, before)

    def test_uninstall_still_removes_the_block_an_older_install_wrote(self):
        gi = self.gi()
        gi.write_text("node_modules/\n\n" + self.OLD + "dist/\n")
        text, gone = setup.strip_gitignore(gi.read_text())
        self.assertEqual(text, "node_modules/\ndist/\n")
        self.assertEqual(gone, ["Serena cache (baton)"])

    def test_uninstall_command_removes_it_beside_the_blocks_install_wrote(self):
        gi = self.gi()
        gi.write_text(gi.read_text().rstrip("\n") + "\n\n" + self.OLD + "dist/\n")
        r = self.py("uninstall")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        left = gi.read_text() if gi.exists() else ""
        self.assertNotIn("serena", left.lower())
        self.assertNotIn("(baton)", left)
        self.assertIn("dist/", left, "a user's line right after the block stays")


class WordingAndDocs(unittest.TestCase):
    def test_build_says_evidence_is_the_commands_own_unfiltered_output(self):
        text = doc(TPL / "docs/agents/steps/build.md")
        self.assertIn("It is the verify command's own unfiltered output, never one shortened or rewritten by a shell "
                      "hook or output filter.", text)
        self.assertEqual(text.count("unfiltered"), 1)

    def test_the_sentence_names_no_tool(self):
        text = doc(TPL / "docs/agents/steps/build.md")
        i = text.index("unfiltered")
        self.assertNotRegex(text[i - 200:i + 200], r"RTK|rtk")

    def test_the_profiles_and_the_readme_no_longer_offer_either(self):
        for p in (MASTER / "harnesses/claude-code.md", MASTER / "harnesses/opencode.md", MASTER / "harnesses/README.md"):
            text = p.read_text()
            self.assertNotRegex(text, r"(?m)^### RTK", p)
            self.assertNotRegex(text, r"(?m)^### Serena\s*$", p)
            self.assertNotIn("RTK", text, p)
            self.assertNotIn("rtk", text, p)
        for p in (MASTER / "harnesses/claude-code.md", MASTER / "harnesses/README.md"):
            self.assertNotIn("Serena", p.read_text(), p)

    def test_the_extras_intro_names_only_the_three(self):
        self.assertIn("(Context7, DeepWiki, Playwright) records", doc(MASTER / "harnesses/README.md"))

    def test_bt_setup_offers_only_the_three(self):
        text = doc(MASTER / "skills/bt-setup/SKILL.md")
        self.assertIn("Context7, DeepWiki or Playwright, for which roles", text)
        self.assertNotRegex(text, r"RTK|Serena")

    def test_the_smoke_history_in_the_profiles_names_no_tool(self):
        text = doc(MASTER / "harnesses/opencode.md")
        self.assertIn("(23 of 23 checks, with extras enabled)", text)
        self.assertIn("it passed 20 of 20 with extras enabled", text)
        self.assertIn("passed 17 of 17 (with an extra enabled)", doc(MASTER / "harnesses/claude-code.md"))

    def test_the_opencode_profile_keeps_the_bypass_fact_and_the_deny_rule_in_one_section(self):
        text = (MASTER / "harnesses/opencode.md").read_text()
        m = re.search(r"(?m)^### Serena's shell bypasses the allowlist\s*$(.*?)(?=^##)", text, re.S)
        self.assertTrue(m)
        sec = " ".join(m.group(1).split())
        self.assertIn("Baton doesn't offer Serena", sec)
        self.assertIn('{"action": "serena_*", "resource": "*", "effect": "deny"}', sec)
        self.assertIn("Serena's shell tool runs commands that the project's `shell` permissions never see", sec)
        for gone in ("- install:", "- verify:", "- session-start:", "- project-scope:", "extra Serena binary"):
            self.assertNotIn(gone, sec)

    def test_the_guards_message_points_at_that_section(self):
        src = (TPL / "tools/agents/setup.py").read_text()
        self.assertIn("(harnesses/opencode.md, Serena's shell bypasses the allowlist)", src)
        self.assertIn("### Serena's shell bypasses the allowlist", (MASTER / "harnesses/opencode.md").read_text())

    def test_the_guards_docstring_says_it_is_a_guard_not_a_recommendation(self):
        self.assertIn("A guard, not a recommendation", setup.check_opencode_shell_bypass.__doc__)

    def test_the_repo_gitignore_drops_the_serena_line(self):
        self.assertNotIn(".serena", (MASTER / ".gitignore").read_text())

    def test_design_records_the_release(self):
        text = doc(MASTER / "DESIGN.md")
        self.assertIn("RTK and Serena are no longer extras; evidence stays unfiltered (2026-12-06, contract 7.14).** MINOR.", text)
        self.assertIn("are machine-level tool choices, so they are out of scope", text)
        self.assertIn("`RETIRED_IGNORED_DIRS` keeps that block recognised and is never written", text)
        self.assertIn("*Kept: unfiltered evidence.*", text)
        self.assertIn("*Kept: the shell-bypass guard.*", text)

    def test_the_contract_is_7_14_or_later(self):
        m = re.search(r"Contract-Version: (\d+)\.(\d+)", (TPL / "docs/agents/contract.md").read_text())
        self.assertTrue(m and (int(m.group(1)), int(m.group(2))) >= (7, 14))


class BypassGuardStays(tss.OpenCodeShellBypass):
    """The guard keeps firing when Serena is configured anywhere, though Baton no longer offers it."""

    def test_it_fails_when_serena_is_configured_and_the_deny_is_missing(self):
        lines = self.run_check([self.DENY])
        self.assertEqual(lines[0][0], "FAIL")
        self.assertIn('"serena_*"', lines[0][1])
        self.assertIn("(harnesses/opencode.md, Serena's shell bypasses the allowlist)", lines[0][1])

    def test_it_passes_with_the_deny_and_is_quiet_without_serena(self):
        self.assertEqual([l[0] for l in self.run_check([self.DENY, {"action": "serena_*", "resource": "*", "effect": "deny"}])], ["OK"])
        self.assertEqual(self.run_check([self.DENY], shared=[]), [])

    def test_a_project_that_configures_serena_itself_via_uvx_fails_too(self):
        (self.root / "opencode.json").write_text("{}")
        cfg = {"permissions": [self.DENY], "mcp": {"servers": {"serena": {"type": "local", "command": ["uvx", "serena"]}}}}
        asks = [{"action": "shell", "resource": r, "effect": "ask"}
                for r in ("python3 tools/agents/setup.py *", "python3 *bt-setup/home.py*")]
        allow = [{"action": "shell", "resource": "python3 tools/agents/setup.py check *", "effect": "allow"}]
        cfg["permissions"] += asks + allow
        (self.root / "opencode.json").write_text(json.dumps(cfg))
        rep = setup.Report()
        setup.check_opencode_shell_bypass(self.root, rep, [])
        self.assertEqual(rep.lines[0][0], "FAIL")


if __name__ == "__main__":
    unittest.main()

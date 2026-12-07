"""7.15 (messaging): the owner sits above the architect; setup proposes, then reports what it can and can't do.

Doc tests: the owner model in AGENTS.md and reporting.md, the needs-you format, the reworded step and template
text, the setup skill's opening, proposal, single stop, close and resume line, and the setup PR carrying the detail
the setup report used to. No generic file names a specific harness.
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import ticket  # noqa: E402

MASTER = Path(__file__).resolve().parents[1]
TPL = MASTER / "template"
SKILL = MASTER / "skills/bt-setup/SKILL.md"
AGENTS = TPL / "docs/agents"


def flat(p) -> str:
    return " ".join(Path(p).read_text().split())


def section(text: str, start: str, end: str | None = None) -> str:
    a = text.index(start)
    return text[a:text.index(end, a + len(start))] if end else text[a:]


class OwnerBullet(unittest.TestCase):
    def test_agents_has_the_owner_bullet_and_no_longer_calls_the_owner_the_architect(self):
        text = flat(TPL / "AGENTS.md")
        self.assertNotIn("The owner is the architect", text)
        bullet = section(text, "- **Owner.**", "- **GitHub**")
        for want in ("They set what gets built and why", "the orchestrator, the head programmer, runs the rest",
                     "They don't read GitHub or these rules",
                     "explain anything from inside (tickets, PRs, Baton's terms, findings) in the same sentence, never drop it",
                     "Fix what the team can; tell them after"):
            with self.subTest(want=want):
                self.assertIn(want, bullet)

    def test_agents_keeps_the_writing_to_the_owner_pointer(self):
        self.assertIn("- **Writing to the owner:** `docs/agents/reporting.md`.", flat(TPL / "AGENTS.md"))


class Reporting(unittest.TestCase):
    def setUp(self):
        self.text = flat(AGENTS / "reporting.md")

    def test_the_reader_is_the_person_the_head_programmer_reports_to(self):
        self.assertNotIn("systems engineer", self.text)
        self.assertNotIn("an architect", self.text)
        self.assertIn("Write as the head programmer to the person you report to: a capable engineer who has never seen "
                      "inside the project's tickets, PRs or Baton.", self.text)

    def test_the_first_day_test_stays_and_covers_every_message_chat_included(self):
        self.assertIn("would a senior engineer from another team understand it on their first day, without opening the "
                      "code or the tickets?", self.text)
        self.assertIn("**The test applies to every message to the owner**, chat included, not only Reports.", self.text)
        self.assertIn("nothing is hidden or watered down", self.text)

    def test_inside_the_box_words_are_listed(self):
        box = section(self.text, "Inside-the-box words:", "**Fix it if the team can")
        for want in ("ticket or PR numbers and branch names", "Baton terms: claim, spec, batch, handoff, ladder, verdict, "
                     "refused, guard, label, checkpoint", "reviewer findings"):
            with self.subTest(want=want):
                self.assertIn(want, box)
        self.assertIn("anything from inside the box comes with what it is and what it means, in the same sentence",
                      self.text)

    def test_the_team_fixes_what_it_can_and_reports_after(self):
        self.assertIn("**Fix it if the team can; report after.**", self.text)
        self.assertIn('fix it, and mention it afterwards ("hit X, fixed by Y")', self.text)

    def test_the_needs_you_message_has_five_parts_in_order(self):
        sec = section(self.text, "**A message that needs the owner** says, in this order:", "A Report is the handoff")
        parts = ("1. What I was doing.", "2. What happened, in plain terms.", "3. What it means for the product or the work.",
                 "4. What I need from you, if anything; for a decision, the options and a recommendation (\"yes\" accepts it).",
                 "5. What happens either way.")
        at = [sec.index(p) for p in parts]
        self.assertEqual(at, sorted(at))

    def test_the_existing_rules_still_fit(self):
        for want in ("1. **Effect first:**", "3. **IDs last**, as references with what they are, never the subject of a sentence.",
                     "5. **Numbers:** computed by code", "6. **Dated history:**", "7. **One screen.**",
                     "8. **The owner understands the code.**"):
            with self.subTest(want=want):
                self.assertIn(want, self.text)

    def test_every_message_rules_from_the_blind_test(self):
        """The first blind test's two losses: an agent claimed an implementer's find and called an unreproduced bug
        small; a progress note let "done" read as shipped and gave no next step; another sent the owner to GitHub."""
        for want in ("**In every message:** say who found or did it (you, an implementer, the reviewer) "
                     "and what is checked versus only seen;",
                     "say where finished work is (a working branch, or main, which ships);",
                     "never send the owner to GitHub to read something (a note, a thread): say what it says;",
                     "end with what happens next."):
            with self.subTest(want=want):
                self.assertIn(want, self.text)
        self.assertNotIn("I found a separate problem", self.text)
        self.assertNotIn("it's small", self.text)

    def test_two_before_and_after_pairs(self):
        self.assertEqual(self.text.count("> **Before:**"), 2)
        self.assertIn("> **Before:** #191 blocks #156", self.text)
        pair = section(self.text, "> **Before:** GitHub refused a bug filing").replace("> ", "")
        self.assertIn("so I'll write the report now and give it to you to sign off on.", pair)
        for want in ("the implementer found a separate problem", "so users would see doubled entries (seen once, not yet reproduced)",
                     "Baton, the rules these agents work under, doesn't let an agent add work you didn't ask for",
                     "Want me to look into it? I recommend yes.", "The export button carries on either way."):
            with self.subTest(want=want):
                self.assertIn(want, pair)


class OrchestratorAndFormats(unittest.TestCase):
    def test_the_interruption_list_and_table_keep_their_items(self):
        text = flat(AGENTS / "orchestrator.md")
        sec = section(text, "## When the owner is interrupted", "## Working with the owner")
        self.assertNotIn("approving a ticket breakdown or batch proposal", sec)      # 8.0: the owner is told, not asked
        for item in ("owner decisions (below);", "merges into `main`;",
                     "paid runs;", "stuck tickets.", "Everything else appears in reports afterwards."):
            with self.subTest(item=item):
                self.assertIn(item, sec)
        self.assertIn("Each reaches them as a needs-you message (`docs/agents/reporting.md`)", sec)
        for row in ("| Merges into integration branches (after your review) | Merges into `main`; anything that costs money |",
                    "| Checks, template fixes, wording (MINOR) | Roles, merging, spending, who decides what (MAJOR) |"):
            self.assertIn(row, sec)

    def test_working_with_the_owner_runs_the_box_and_the_decisions_queue_is_a_needs_you_message(self):
        sec = section(flat(AGENTS / "orchestrator.md"), "## Working with the owner", "## Your duties")
        self.assertIn("**You run the box.** Fix what the team can fix, and tell the owner afterwards.", sec)
        self.assertIn("Batch decisions to the owner in the grilling format: numbered, each with a recommended answer that "
                      "\"yes\" accepts. Each item is a needs-you message in brief: the question and what it means for the "
                      "product in plain terms, then the recommendation and what happens either way.", sec)
        self.assertIn("Write each for a reader who has never seen the board.", sec)

    def test_stuck_tickets_reach_the_owner_as_a_stuck_report(self):
        self.assertIn("Relay the implementer's stuck tickets to the owner as a stuck report (`templates/report.md`): the "
                      "effect first", flat(AGENTS / "orchestrator.md"))

    def test_report_formats_lead_with_the_effect_and_name_what_ids_are(self):
        text = (AGENTS / "templates/report.md").read_text()
        head = " ".join(text.split("## Report (end of a request)")[0].split())
        self.assertIn("The reader is the owner: a capable engineer who has never seen inside. Lead with the effect in plain "
                      "terms; give ticket and PR numbers, branch names, Baton terms and findings only as references, with "
                      "what each is.", head)
        stuck = flat_part(text, "## Stuck report", "## Status")
        for want in ("**Stopped:** <what can't proceed, and what that means for the product>", "**Broke:** <the failure: effect, then mechanism>",
                     "**Tried:** <each retry step, said as what was done, and what it showed>",
                     "**Decision needed:** <what I need from you: options and trade-offs, a recommendation (\"yes\" accepts it), "
                     "and what happens either way>"):
            with self.subTest(want=want):
                self.assertIn(want, stuck)
        status = flat_part(text, "## Status", "## Decision request")
        self.assertIn("**Blocked:** <what is blocked by what, in words and what that costs; IDs at the end, each with what it is>", status)
        self.assertIn("**Waiting on you:** <each decision as a question with what it means for the product", status)
        decision = flat_part(text, "## Decision request", "## Paid-run request")
        self.assertIn("**Decision:** <one sentence, in product terms: what is being decided and why it matters>", decision)
        self.assertIn("what happens either way", decision)

    def test_the_steps_point_owner_messages_at_the_rules(self):
        for name, want in (("batch.md", "Report to the owner (`reporting.md`): batch landed, or what's stuck, as effects in "
                                        "product terms."),
                           ("batch.md", "List every handoff's **Decisions** entry, each with what it is and what it costs if wrong"),
                           ("batch.md", "tell the owner what stopped and what it means (a stuck report, `templates/report.md`)"),
                           ("planning.md", "tell the owner (`reporting.md`, Told, not asked), walkthrough or not."),
                           ("bugs.md", "Tell the owner, in plain words (`reporting.md`)"),
                           ("after.md", "tell the owner what the candidate is")):
            with self.subTest(step=name, want=want):
                self.assertIn(want, flat(AGENTS / "steps" / name))
        tickets = flat(TPL / "skills/bt-to-tickets/SKILL.md")
        self.assertIn("as a numbered list, for a reader who has never seen the board", tickets)
        self.assertIn("**Blocked by**: which other tickets (if any), by title, must complete first", tickets)


def flat_part(text: str, start: str, end: str | None = None) -> str:
    return " ".join(section(text, start, end).split())


class SetupSkill715(unittest.TestCase):
    def setUp(self):
        self.text = SKILL.read_text()
        self.flat = " ".join(self.text.split())

    def test_talking_to_the_owner_comes_before_baton_home(self):
        self.assertLess(self.flat.index("## Talking to the owner"), self.flat.index("## Baton home"))
        sec = flat_part(self.text, "## Talking to the owner", "## Baton home")
        self.assertIn("they're a capable engineer who doesn't read GitHub or Baton's rules", sec)
        self.assertIn("Lead with the effect, explain anything from inside in the same sentence, hide nothing", sec)
        self.assertIn("never narrate mechanics (manifest, `setup_mode`, labels, `check --fix`, smoke lines): those go in the setup PR", sec)

    def test_the_opening_is_two_or_three_lines_on_what_baton_is_adds_and_leaves_alone(self):
        sec = flat_part(self.text, "## Talking to the owner", "## Baton home")
        for want in ("**The opening**, first on a first setup:",
                     "Baton is a way for coding agents to plan, build, review and ship through GitHub, with the owner deciding what gets built",
                     "setup adds its rules, scripts and a setup PR to review", "it won't touch the product code"):
            with self.subTest(want=want):
                self.assertIn(want, sec)

    def test_at_most_one_stop_in_the_middle_with_the_blockers_batched(self):
        sec = flat_part(self.text, "## Talking to the owner", "## Baton home")
        self.assertIn("**At most one stop in the middle:** batch the owner-only blockers (a missing GitHub permission, the "
                      "`workflow` scope, a refused command, a missing install needing their OK) into one ask, only when "
                      "setup can't continue. What doesn't block goes in the close.", sec)
        rule = "never change its permission rules or settings to get that command through, and never run it another way"
        self.assertEqual(self.flat.count(rule), 1, "the refused-command rule stays, stated once")
        self.assertIn("Give the owner the exact command and why. Stop if the step can't finish without it; otherwise put it "
                      "in the close and carry on.", self.flat)

    def test_step_2_is_one_proposal_built_from_the_survey(self):
        self.assertNotIn("Ask the owner one round of questions", self.flat)
        sec = flat_part(self.text, "## 2. Send one proposal", "## 3. Install")
        self.assertIn("After the survey, send **one proposal**: a line per item with its reason, inferred from the survey. "
                      "The owner confirms or changes it in one reply; say what setup then does. Only what the survey can't know is "
                      "asked, in the same message.", sec)
        for want in ("**Verify command:** chain the linters, type checker and tests in the config files",
                     "seed `CODING_STANDARDS.md` from those tools' configured rules as a short list",
                     "**Sessions:** one session with sub-agents, or a separate implementer harness",
                     "**Roles:** orchestrator, implementer and reviewer, each with harness, model and effort, from the harnesses installed",
                     "Put the reviewer on a different model from the implementer, a different family where available",
                     "One reviewer, `roles.reviewer`", "**CI:** recommend it if there is none",
                     "**Notifications:** recommend a command, so the owner hears when the orchestrator's "
                     "session ends with work still going.",
                     "**Extras:** Context7, DeepWiki or Playwright, for which roles? Recommend none.",
                     "**Other tools:** for an existing project (`setup_mode` existing), ask whether agents must run or test"):
            with self.subTest(want=want):
                self.assertIn(want, sec)

    def test_the_resume_line_is_fact_11_and_is_recorded_as_resume_command(self):
        step4 = flat_part(self.text, "## 4.", "## 5.")
        self.assertLess(step4.index("10. **Interactive launch:**"), step4.index("11. **Resume line:**"))
        fact = section(step4, "11. **Resume line:**", "For each headless role")
        for want in ("the exact command that starts a fresh interactive orchestrator session resumed with `/bt-resume`",
                     "fact 10's launch line plus `/bt-resume` as its first prompt if the harness accepts one",
                     "else its own continue or resume option, if proved", "Prove it from `--help` or the docs."):
            with self.subTest(want=want):
                self.assertIn(want, fact)
        self.assertIn("[verified: <command>]", step4)
        record = flat_part(self.text, "## 5.", "## 6.")
        self.assertIn("Add the verify command, `notify_command` (empty means none) and fact 11 as `resume_command` to `project.json`.", record)

    def test_the_close_names_the_format_and_ends_with_the_same_two_lines(self):
        step7 = flat_part(self.text, "## 7.")
        self.assertIn("Write the close in the `docs/agents/templates/report.md` Setup report format.", step7)
        self.assertIn("Under **What I need from you**, with no headless role to smoke-test, ask the owner to confirm that the "
                      "first orchestrator session's `check --quick` shows the guard OK.", step7)
        self.assertIn("End the close with these two lines", step7)
        last = [l for l in self.text.splitlines() if l.strip()][-2:]
        self.assertEqual(last[0], "Merge the setup PR first, then in the fresh session opened by the line below, type "
                                  "`/bt-think <your idea>`; the README's flow covers the rest.")
        self.assertTrue(last[1].startswith("open a fresh interactive session as orchestrator: "))

    def test_the_skill_is_no_longer_than_it_was_and_the_cap_is_unchanged(self):
        self.assertLessEqual(len(self.text.split()), 2720)
        tests = (MASTER / "tests/test_setup_session.py").read_text()
        self.assertIn("self.assertLessEqual(len(self.text.split()), 2720)", tests)


class SetupReportAndPr(unittest.TestCase):
    def test_the_setup_report_has_the_four_parts_in_order(self):
        sec = section((AGENTS / "templates/report.md").read_text(), "## Setup report", "## Filled example")
        parts = ("**What you have now:**", "**What I couldn't do, and why:**", "**What I need from you:**", "**Next:**")
        at = [sec.index(p) for p in parts]
        self.assertEqual(at, sorted(at))
        for gone in ("**Machine:**", "**Installed:**", "**Checked:**", "**Verify command:**", "**Notifications:**",
                     "**Harnesses:**", "**Extras:**", "**Needs you:**"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, sec)
        flat_sec = " ".join(sec.split())
        self.assertIn("**What I need from you:** <merge the setup PR (say what's in it), then each owner-only item, each with "
                      "exactly how: the command or the click", flat_sec)
        self.assertIn("**What I couldn't do, and why:** <each item with what it means for the work", flat_sec)

    def test_the_setup_pr_carries_what_the_report_used_to(self):
        install = section((AGENTS / "templates/setup-pr.md").read_text(), "Install:", "Sync:")
        flat_install = " ".join(install.split())
        for want in ("**Contract version:**", "**Verify command:**", "**Machine:**", "**Checked:**", "**Notifications:**",
                     "**Resume command:**", "**Harnesses:**", "**Extras:**", "**Setup record:**", "**Open for the owner:**",
                     "**After it lands:**", "`spec/*` and `batch/*`", "**Merge:**"):
            with self.subTest(want=want):
                self.assertIn(want, flat_install)
        self.assertIn("each extra enabled, for which roles, and its smoke-test result", flat_install)
        self.assertIn("a newer contract arrives as a `setup/sync-<version>` PR", flat_install)
        self.assertIn("`[verified: <command>]` or `[unverified]`", flat_install)

    def test_a_filled_setup_pr_body_still_lints_for_a_setup_head(self):
        install = section((AGENTS / "templates/setup-pr.md").read_text(), "```markdown\n", "```\n\nSync:")
        body = install.removeprefix("```markdown\n")
        self.assertEqual(ticket.lint_pr(body, "setup/baton"), [])
        self.assertTrue(ticket.lint_pr(body.rsplit("— orchestrator", 1)[0], "setup/baton"), "the signature is still required")


class NoHarnessNamesInGenericText(unittest.TestCase):
    NAMES = ("Claude Code", "OpenCode")
    # The setup skill's existing harness facts (each line predates 7.15 and must stay): the skill-dir variable, OpenCode's
    # ask rules and deny-all allowlist, its extra smoke lines and its `--agent {role}` word.
    SKILL_ALLOWED = ("(Claude Code fills that", "in an OpenCode project set up before 7.2", "OpenCode's ask rule covers",
                     "For OpenCode follow", "OpenCode also `unlisted tool refused`", "OpenCode's `--agent {role}`")

    def test_generic_files_name_no_harness(self):
        files = [TPL / "AGENTS.md", AGENTS / "reporting.md", *sorted((AGENTS / "steps").glob("*.md")),
                 *sorted((AGENTS / "templates").glob("*.md"))]
        for p in files:
            text = p.read_text()
            for name in self.NAMES:
                with self.subTest(file=p.name, name=name):
                    self.assertNotIn(name, text)

    def test_the_setup_skill_names_one_only_in_its_existing_harness_facts(self):
        text = " ".join(SKILL.read_text().split())
        for m in re.finditer("|".join(self.NAMES), text):
            around = text[max(0, m.start() - 60):m.end() + 60]
            with self.subTest(around=around):
                self.assertTrue(any(a in text[max(0, m.start() - 40):m.end() + 80] for a in self.SKILL_ALLOWED), around)


if __name__ == "__main__":
    unittest.main()

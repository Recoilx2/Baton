"""8.0 (MAJOR): the orchestrator owns the ticket breakdown and the batch; a fresh reviewer checks it; the owner is told, not asked."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_release_77 import InstalledProject  # noqa: E402
from test_setup_session import MASTER, TPL  # noqa: E402

AGENTS = TPL / "docs/agents"


def flat(p) -> str:
    return " ".join(Path(p).read_text().split())


def part(text: str, start: str, end: str | None = None) -> str:
    a = text.index(start)
    return text[a:text.index(end, a + len(start))] if end else text[a:]


PLANNING = flat(AGENTS / "steps/planning.md")
REVIEW = flat(AGENTS / "steps/review.md")
REVIEWER = part(REVIEW, "## Breakdown review")
ORCH = flat(AGENTS / "orchestrator.md")
REPORTING = flat(AGENTS / "reporting.md")
BATCH = flat(AGENTS / "steps/batch.md")
TO_TICKETS = flat(TPL / "skills/bt-to-tickets/SKILL.md")
DESIGN = flat(MASTER / "DESIGN.md")
ENTRY = part(DESIGN, "- **The orchestrator owns the ticket breakdown and the batch;", "- **The owner sits above the architect")


class Release(unittest.TestCase):
    def test_the_contract_is_8_0(self):
        self.assertIn("Contract-Version: 8.0\n", (AGENTS / "contract.md").read_text())

    def test_design_records_the_major_release(self):
        self.assertIn("(2026-12-06, contract 8.0).** MAJOR: who decides what changes. The owner's decision.", ENTRY)
        for sub in ("*Why.*", "*What moved.*", "*What stays with the owner.*", "*The breakdown review.*", "*Interpretations.*"):
            with self.subTest(sub=sub):
                self.assertIn(sub, ENTRY)
        self.assertIn("Nothing in the code enforced the breakdown approval, so this is a rule change only.", ENTRY)

    def test_design_is_the_newest_entry_and_its_roles_no_longer_have_the_owner_approving_breakdowns(self):
        self.assertLess(DESIGN.index("contract 8.0)"), DESIGN.index("contract 7.15)"))
        self.assertNotIn("The breakdown, for approval", DESIGN)
        self.assertNotIn("owner approves the breakdown", DESIGN)
        self.assertNotIn("a check before the orchestrator asks for approval", DESIGN)
        self.assertNotIn("The breakdown ends with a batch proposal", DESIGN)
        self.assertNotIn("approving a ticket breakdown or batch proposal;", DESIGN.replace(ENTRY, ""))
        self.assertIn("Approves the spec, spending and merges to `main`.", DESIGN)

    def test_maintaining_has_an_8_0_mutation_sentence(self):
        m = flat(MASTER / "MAINTAINING.md")
        self.assertIn("8.0 added ", m)
        self.assertIn("the orchestrator starts it once a fresh reviewer approves the breakdown", m)
        self.assertIn("your approval of the spec is the go-ahead for the spend", m)


class SyncNeedsTheOwnersOk(InstalledProject):
    def sync(self, *extra):
        return self.py(self.proj / "tools/agents/setup.py", "sync", "--master", self.master, *extra, cwd=self.proj)

    def test_a_7_15_project_refuses_8_0_without_accept_major_and_takes_it_with(self):
        contract = self.master / "template/docs/agents/contract.md"
        contract.write_text(contract.read_text().replace("Contract-Version: 8.0", "Contract-Version: 7.15"))
        r = self.install()       # its closing check can fail here (guards not on PATH); the install itself is what matters
        self.assertTrue((self.proj / "docs/agents/.contract-manifest.json").exists(), r.stdout + r.stderr)
        contract.write_text(contract.read_text().replace("Contract-Version: 7.15", "Contract-Version: 8.0"))
        r = self.sync()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Contract 7.15 → 8.0 is a MAJOR update", r.stdout)
        self.assertIn("Contract-Version: 7.15", (self.proj / "docs/agents/contract.md").read_text())
        r = self.sync("--accept-major")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Contract-Version: 8.0", (self.proj / "docs/agents/contract.md").read_text())


class OwnerIsToldNotAsked(unittest.TestCase):
    def test_the_interruption_list_has_no_breakdown_item_and_the_table_moves_it_to_the_agents(self):
        sec = part(ORCH, "## When the owner is interrupted", "## Working with the owner")
        self.assertNotIn("breakdown or batch proposal;", sec.split("| Agents decide")[0].split("Everything else")[0])
        for item in ("owner decisions (below);", "merges into `main`;", "paid runs;", "stuck tickets."):
            self.assertIn(item, sec)
        self.assertIn("The breakdown and the batch aren't on the list: the owner is told, not asked (`steps/planning.md`).", sec)
        self.assertIn("| The ticket breakdown and the batch (after a fresh reviewer approves) | Whether a spec or rule that looks wrong is wrong |", sec)
        self.assertNotIn("After the owner approves a batch", ORCH)
        self.assertIn("Once the breakdown review has approved (`steps/planning.md`), start one relay for the batch", ORCH)

    def test_the_inventory_has_no_breakdown_interruption(self):
        inv = json.loads((MASTER / "loops.json").read_text())
        self.assertNotIn("breakdown", inv["interruptions"])
        self.assertEqual(inv["loops"]["planning"]["exits"]["breakdown-not-approved"], "owner:stuck")

    def test_planning_steps_3_to_5(self):
        self.assertIn("The owner approves the spec (what gets built and why); that approval is the go-ahead for the breakdown and the batch, always.", PLANNING)
        self.assertIn("Never ask the owner to approve it or the batch", PLANNING)
        self.assertIn("A one-way decision that surfaces now is an owner decision (`steps/decisions.md`) that parks only the tickets it affects", PLANNING)
        self.assertIn("Either way **a fresh reviewer checks the breakdown** before you publish or start the batch (`steps/review.md`, Breakdown review).", PLANNING)
        self.assertIn("re-check, at most 2 rounds.", PLANNING)
        self.assertIn("Not approved after 2 rounds: publish nothing; stuck work for the owner (`reporting.md`, a needs-you message).", PLANNING)
        self.assertIn("5. **Approved:** tell the owner (`reporting.md`, Told, not asked), walkthrough or not.", PLANNING)
        for gone in ("only when the plan has a one-way decision or an owner-review path", "show the owner the breakdown",
                     "After approval:", "In that case"):
            self.assertNotIn(gone, PLANNING)

    def test_batch_no_longer_starts_on_an_owner_approval(self):
        self.assertIn("The owner's spec approval is the go-ahead and a fresh reviewer approved the breakdown", BATCH)
        self.assertNotIn("The owner approved a batch proposal", BATCH)
        self.assertNotIn("approval of the batch is the go-ahead", BATCH)
        self.assertIn("The owner hears from a batch three times: the start message (told, not asked), a stuck ticket", BATCH)
        self.assertNotIn("the proposal, a stuck ticket", BATCH)

    def test_the_owner_message_is_told_not_asked_and_shipping_stays_a_question(self):
        self.assertIn("**Told, not asked.** The spec's approval is the go-ahead for the breakdown and the batch.", REPORTING)
        self.assertIn("\"I've split this into 7 pieces: <each by what it delivers>. Starting now; nothing needs you until it's ready to ship.\"", REPORTING)
        self.assertIn("They can still say stop.", REPORTING)
        self.assertIn("\"X is ready. Here's what it does and how it was proved. Ship it?\"", REPORTING)

    def test_the_skills_and_readme_say_the_same(self):
        self.assertNotIn("Quiz the owner", TO_TICKETS)
        self.assertNotIn("Iterate until the owner approves the breakdown", TO_TICKETS)
        self.assertNotIn("after the owner approves the breakdown", TO_TICKETS)
        self.assertIn("publish them on GitHub after a fresh reviewer approves the breakdown", TO_TICKETS)
        self.assertIn("### 4. Offer the walkthrough (optional), then the fresh review", TO_TICKETS)
        self.assertIn("Either way, a fresh reviewer, not you, then checks the list", TO_TICKETS)
        self.assertIn("Publish the reviewer-approved tickets", TO_TICKETS)
        self.assertIn("2026-12-06 (8.0): the owner quiz became an optional walkthrough, then the fresh breakdown review; the owner is told, not asked.", TO_TICKETS)
        plan = flat(TPL / "skills/bt-plan/SKILL.md")
        self.assertIn("the spec, which the owner approves; then the tickets, a fresh reviewer's check and the batch, which the owner is told about, not asked", plan)
        self.assertNotIn("batch proposal", plan)
        readme = flat(MASTER / "README.md")
        self.assertIn("A fresh reviewer checks the breakdown, and you are told, not asked, how it was split.", readme)
        self.assertIn("- Approving a spec. The breakdown and the batch are the agents' call.", readme)
        self.assertNotIn("Approving a spec or plan.", readme)
        self.assertNotIn("they also propose a batch run", readme)

    def test_no_pilot_scenario_has_the_owner_approving_the_breakdown(self):
        for p in sorted((MASTER / "tests/pilot/scenarios").glob("*.md")):
            with self.subTest(p=p.name):
                self.assertNotIn("I approve the breakdown", p.read_text())
        for name in ("single-session", "lanes-a", "lanes-b"):
            self.assertIn("I approve the spec you write. The breakdown and the batch are yours",
                          (MASTER / "tests/pilot/scenarios" / f"{name}.md").read_text())

    def test_the_old_wording_is_gone_everywhere_in_the_template(self):
        for p in sorted(TPL.rglob("*.md")) + [MASTER / "loops.json", MASTER / "README.md"] + sorted((MASTER / "skills").rglob("*.md")):
            text = flat(p)
            for gone in ("approving a ticket breakdown or batch proposal", "owner approves the breakdown", "owner approves a batch",
                         "approves a batch", "approved a batch proposal", "approve a breakdown", "show the owner the breakdown"):
                with self.subTest(file=p.name, gone=gone):
                    self.assertNotIn(gone, text)


class BreakdownReview(unittest.TestCase):
    def test_it_is_a_fresh_reviewer_and_not_a_pr_review(self):
        self.assertIn("Every breakdown goes to a fresh reviewer (launched as in step 2) before you publish it or start the batch; a new one each round.", REVIEWER)
        self.assertIn("It is not a PR review: no `ticket.py review`.", REVIEWER)
        self.assertIn("The same reviewer checks every ticket breakdown before you publish it.", ORCH)
        self.assertNotIn("fresh reviewer sub-agent", ORCH)

    def test_the_checklist(self):
        for want in ("every ticket is in the spec's scope, and the spec is covered;",
                     "blocking order is right: each edge genuinely gates, including between tickets touching the same files "
                     "(exports, schemas, migrations, the ADR folder);",
                     "every ticket runs unattended: a verify command, no human, no paid calls;",
                     "no ticket holds an open owner question;",
                     "each slice is within the lint limits;"):
            with self.subTest(want=want):
                self.assertIn(want, REVIEWER)

    def test_granularity_prefers_smaller_tickets(self):
        for want in ("For LLM implementers more, smaller tickets are better, so too coarse is the main failure: when in doubt, split,",
                     "along the feature (more behaviour per step), never across layers.",
                     "Flag a thin ticket only when it can't be verified alone, never for being small.",
                     "Tickets touching the same files block one another, so splitting buys parallelism only across different files;"):
            with self.subTest(want=want):
                self.assertIn(want, REVIEWER)
        for want in ("Prefer the smaller split while each slice stays complete and verifiable",
                     "Split along the feature, never across layers.",
                     "Tickets touching the same files serialize, so splitting buys parallelism only across different files",
                     "too coarse is the main failure; when in doubt, split"):
            with self.subTest(want=want):
                self.assertIn(want, TO_TICKETS)

    def test_return_format_and_the_note_that_records_it(self):
        self.assertIn("It returns 200 words or fewer: `approve` or `changes`, a finding per line naming the ticket, then the interpretations; it posts nothing.", REVIEWER)
        self.assertIn("`ticket.py note <spec> --keyword Note --file <f>`, first line `Breakdown review round <n>: approve` (or `changes`).", REVIEWER)
        self.assertIn("At most 2 rounds; without `approve` after two, publish nothing and report stuck work to the owner.", REVIEWER)

    def test_the_recording_note_kind_exists_and_anyone_may_post_it(self):
        sys.path.insert(0, str(TPL / "tools/agents"))
        from ticketlib.model import NOTE_KEYWORDS
        self.assertEqual(NOTE_KEYWORDS["Note"], "any")

    def test_interpretations_go_through_the_door_rule_without_a_pause(self):
        self.assertIn("every place the breakdown interprets the spec (something it leaves open that a ticket settled) is listed, one line each.", REVIEWER)
        self.assertIn("File each interpretation it lists as a decision ticket and apply the door rule (`steps/decisions.md`): "
                      "two-way, `ticket.py decide` it and carry on, never pausing for the owner; one-way, park only the tickets it affects.", PLANNING)
        self.assertIn("Add each two-way choice you made, a line each (\"say if any of these is wrong\").", REPORTING)
        self.assertIn("each interpretation of the spec it lists goes through the door rule (`docs/agents/steps/planning.md` step 4)", TO_TICKETS)
        for want in ("A two-way interpretation is filed as a decision ticket and the orchestrator decides it itself (`ticket.py decide`: Choice, Evidence, Undo) and carries on; nothing waits on the owner and there is no pause for it.",
                     "A one-way one", "is an owner decision that parks only the affected tickets, and the rest of the batch runs.",
                     "they appear in the end Report's \"Decided without you\"",
                     "granularity (more, smaller tickets suit LLM implementers, so too coarse is the main failure"):
            with self.subTest(want=want):
                self.assertIn(want, ENTRY)

    def test_no_new_generic_text_names_a_harness(self):
        for name, text in (("review", REVIEWER), ("planning", PLANNING), ("reporting", REPORTING)):
            for harness in ("Claude Code", "OpenCode"):
                with self.subTest(file=name, harness=harness):
                    self.assertNotIn(harness, text)


class Walkthrough(unittest.TestCase):
    OFFER = "\"Want to go through how I'm splitting this, or should I break it down and start?\""

    def test_the_offer_is_made_once_in_the_conversation(self):
        self.assertIn("While the owner is still in the conversation, ask once: " + self.OFFER, PLANNING)
        self.assertIn("While the owner is still in the conversation, ask once: " + self.OFFER, TO_TICKETS)

    def test_it_is_optional_and_never_a_gate(self):
        self.assertIn("If they say go, don't answer, or the plan didn't come from a live conversation, skip it; "
                      "never wait for the owner afterwards, it is never a gate.", PLANNING)
        self.assertIn("If they say go, don't answer, or the plan came from outside a live conversation, skip it: "
                      "never wait for the owner afterwards, the walkthrough is never a gate.", TO_TICKETS)
        self.assertIn("the walkthrough is never a gate. The told-not-asked message goes out either way.", ENTRY)

    def test_the_three_questions_serve_the_owner_and_the_reviewer(self):
        for q in ("Does the granularity feel right? (too coarse / too fine)",
                  "Are the blocking edges correct: does each ticket only depend on tickets that genuinely gate it?",
                  "Should any tickets be merged or split further?"):
            with self.subTest(q=q):
                self.assertIn(q, TO_TICKETS)
        self.assertIn("against the same three questions (too coarse is the main failure; when in doubt, split)", TO_TICKETS)
        self.assertIn("present the breakdown and take their questions (granularity, blocking edges, merge or split); iterate there.", PLANNING)

    def test_the_fresh_review_still_runs_after_a_walkthrough(self):
        self.assertIn("Either way **a fresh reviewer checks the breakdown**", PLANNING)
        self.assertIn("Either way, a fresh reviewer, not you, then checks the list", TO_TICKETS)
        self.assertIn("the fresh review still runs afterwards", ENTRY)
        self.assertIn("walkthrough or not.", PLANNING)


class OwnerKeepsWhatItKept(unittest.TestCase):
    def test_the_owner_still_decides_these(self):
        for want in ("The spec; shipping to `main`, asked plainly", "reverts; money and paid runs; stuck work; MAJOR rule changes; and owner decisions.",
                     "Owner-review paths keep their PR-level gate (`owner_gate` in `ticketlib/approval.py`, unchanged)."):
            with self.subTest(want=want):
                self.assertIn(want, ENTRY)
        review = flat(AGENTS / "steps/review.md")
        self.assertIn("`ticket.py merge` refuses a PR that changes one of these files unless an owner approval follows", review)
        self.assertIn("| Merges into integration branches (after your review) | Merges into `main`; anything that costs money |", ORCH)
        self.assertIn("| Checks, template fixes, wording (MINOR) | Roles, merging, spending, who decides what (MAJOR) |", ORCH)
        self.assertIn("a needs-you message", PLANNING)


if __name__ == "__main__":
    unittest.main()

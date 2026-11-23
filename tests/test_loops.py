"""Layer 1: the loop inventory (loops.json) against the template.

Checks that every loop's doc exists and names the skills and commands the
inventory says it uses; every exit leads somewhere; every loop is reachable
from a start; every owner interruption is on the agreed list; and every cycle
that doesn't go through the owner has a limit.
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import re
import sys
import unittest
from pathlib import Path

MASTER = Path(__file__).resolve().parents[1]
TPL = MASTER / "template"
INV = json.loads((MASTER / "loops.json").read_text())
LOOPS = INV["loops"]
sys.path.insert(0, str(Path(__file__).parent))
from test_contract import COMMANDS, SKILLS_CFG  # noqa: E402


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).lower()


def edges(name: str) -> set[str]:
    out = set()
    for target in LOOPS[name]["exits"].values():
        out.add("decisions" if target.startswith("owner:") else target)
    return out - {"end"}


class Inventory(unittest.TestCase):
    def test_docs_exist_and_name_their_parts(self):
        for name, loop in LOOPS.items():
            doc = TPL / loop["doc"]
            with self.subTest(loop=name):
                self.assertTrue(doc.exists(), f"{loop['doc']} missing")
                text = doc.read_text()
                for skill in loop.get("skills", []):
                    self.assertRegex(text, r"(?<![\w-])" + re.escape(skill) + r"(?![\w-])",
                                     f"{loop['doc']} doesn't name {skill}")
                for cmd in loop.get("commands", []):
                    self.assertIn(cmd, COMMANDS, f"ticket.py has no '{cmd}'")
                    self.assertRegex(text, r"ticket\.py\s+(\S+\s+)?" + re.escape(cmd) + r"\b",
                                     f"{loop['doc']} doesn't use ticket.py {cmd}")

    def test_tools_exist_and_are_named_by_their_doc(self):
        for name, loop in LOOPS.items():
            for tool in loop.get("tools", []):
                with self.subTest(loop=name, tool=tool):
                    self.assertTrue((TPL / "tools/agents" / tool).exists(), f"{tool} missing")
                    self.assertIn(tool, (TPL / loop["doc"]).read_text(), f"{loop['doc']} doesn't name {tool}")

    def test_exits_lead_somewhere(self):
        for name, loop in LOOPS.items():
            for label, target in loop["exits"].items():
                with self.subTest(loop=name, exit=label):
                    if target.startswith("owner:"):
                        self.assertIn(target.split(":", 1)[1], INV["interruptions"])
                    else:
                        self.assertTrue(target == "end" or target in LOOPS, f"unknown target {target}")

    def test_every_loop_reachable_from_a_start(self):
        seen, stack = set(), list(INV["starts"])
        while stack:
            n = stack.pop()
            if n not in seen:
                seen.add(n)
                stack += edges(n) - seen
        self.assertEqual(sorted(set(LOOPS) - seen), [])

    def test_implementer_start_lives_in_the_router(self):
        """Both roles' numbered session start is in one place, so the inventory points there."""
        self.assertEqual(LOOPS["implementer-start"]["doc"], "skills/bt-work/SKILL.md")
        self.assertIn("## Session start", (TPL / LOOPS["implementer-start"]["doc"]).read_text())

    def test_session_start_names_the_next_duties(self):
        """`next` names housekeeping, retro and checkpoint; the inventory must route them."""
        exits = LOOPS["session-start"]["exits"]
        self.assertEqual(exits["housekeeping"], "housekeeping")
        self.assertEqual(exits["retro"], "after")
        self.assertEqual(exits["checkpoint"], "after")
        text = norm((TPL / "docs/agents/orchestrator.md").read_text())
        for duty in ("housekeeping", "retro", "checkpoint"):
            with self.subTest(duty=duty):
                self.assertIn(duty, text)

    def test_router_offers_every_loop(self):
        router = norm((TPL / LOOPS["router"]["doc"]).read_text())
        for name, loop in LOOPS.items():
            if loop["doc"].startswith("docs/agents/steps/"):
                with self.subTest(loop=name):
                    self.assertIn(Path(loop["doc"]).name, router)

    def test_interruptions_match_orchestrator(self):
        orch = norm((TPL / "docs/agents/orchestrator.md").read_text())
        for key, phrase in INV["interruptions"].items():
            with self.subTest(interruption=key):
                self.assertIn(norm(phrase), orch)
        used = {t.split(":", 1)[1] for l in LOOPS.values() for t in l["exits"].values() if t.startswith("owner:")}
        self.assertEqual(used, set(INV["interruptions"]), "an interruption is listed but never used, or vice versa")

    def test_cycles_without_owner_have_a_limit(self):
        # Search cycles in the graph without owner edges; each must contain a limited loop.
        graph = {n: {t for t in l["exits"].values() if t in LOOPS} for n, l in LOOPS.items()}
        bad = []

        def walk(path):
            for nxt in graph[path[-1]]:
                if nxt == path[0]:
                    cycle = path + [nxt]
                    if not any("limit" in LOOPS[c] for c in cycle):
                        bad.append(" → ".join(cycle))
                elif nxt not in path and nxt > path[0]:
                    walk(path + [nxt])
        for start in graph:
            walk([start])
        self.assertEqual(bad, [], "unbounded cycles")

    def test_every_skill_belongs_to_a_loop(self):
        used = {s for l in LOOPS.values() for s in l.get("skills", [])}
        # bt-grilling and bt-domain-modeling are parts of bt-grill-with-docs;
        # bt-codebase-design is read by bt-tdd and bt-improve-codebase-architecture.
        parts = {"bt-grilling", "bt-domain-modeling", "bt-codebase-design", "bt-work"}
        missing = set(SKILLS_CFG["ours"] + SKILLS_CFG["required"]) - used - parts
        self.assertEqual(sorted(missing), [])


if __name__ == "__main__":
    unittest.main()

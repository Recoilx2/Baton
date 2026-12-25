"""The guard hook refuses a command that gives AGENT_SIGNATURE an identity other than the session's own, and
judges any tool call that carries a shell command, whatever the tool is called or where the call keeps it."""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import TPL  # noqa: E402

HOOK = TPL / "tools/agents/guard/tool_call_hook.py"
TICKET = "python3 tools/agents/ticket.py merge 5"


def judge(call, session=None):
    """The hook's exit code for a tool call, in a session launched as `session` (None: unlabelled)."""
    env = {k: v for k, v in os.environ.items() if k != "AGENT_SIGNATURE"}
    if session is not None:
        env["AGENT_SIGNATURE"] = session
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(call), text=True, capture_output=True,
                          env=env).returncode


class OldHookName(unittest.TestCase):
    """Sessions opened before 8.96 call the hook by its old name, and a session cannot reload its hook settings: the old
    name must keep answering as the hook does, or every tool call there is blocked."""

    def test_the_old_name_answers_as_the_hook_does(self):
        old = TPL / "tools/agents/guard/claude_pretooluse.py"
        env = {k: v for k, v in os.environ.items() if k != "AGENT_SIGNATURE"} | {"AGENT_SIGNATURE": "implementer#1"}
        for cmd, code in (("AGENT_SIGNATURE=orchestrator " + TICKET, 2), ("git status", 0)):
            with self.subTest(cmd=cmd):
                call = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
                ran = [subprocess.run([sys.executable, str(p)], input=call, text=True, capture_output=True, env=env)
                       for p in (old, HOOK)]
                self.assertEqual([r.returncode for r in ran], [code, code])
                self.assertEqual(ran[0].stderr, ran[1].stderr)


def shell(cmd, session=None):
    return judge({"tool_name": "anything", "tool_input": {"command": cmd}}, session)


class IdentityLabels(unittest.TestCase):
    FORGED = ("AGENT_SIGNATURE=orchestrator " + TICKET, "env AGENT_SIGNATURE=orchestrator " + TICKET,
              "export AGENT_SIGNATURE=orchestrator; " + TICKET, "cd x && export AGENT_SIGNATURE=orchestrator && " + TICKET,
              "sh -c 'AGENT_SIGNATURE=orchestrator " + TICKET + "'", "bash -lc \"export AGENT_SIGNATURE=orchestrator; " + TICKET + '"',
              "AGENT_SIGNATURE=orchestrator; " + TICKET, "sudo env AGENT_SIGNATURE=orchestrator " + TICKET,
              "echo 5 | xargs env AGENT_SIGNATURE=orchestrator " + TICKET, "declare -x AGENT_SIGNATURE=orchestrator; " + TICKET,
              "AGENT_SIGNATURE=reviewer#1 " + TICKET,                     # another role
              "AGENT_SIGNATURE=implementer#2 " + TICKET,                  # same role, another instance
              "AGENT_SIGNATURE=$(echo implementer#1) " + TICKET,          # can't be read, so can't be the session's own
              "env -u AGENT_SIGNATURE " + TICKET + " --as orchestrator", "unset AGENT_SIGNATURE; " + TICKET)

    def test_a_forged_identity_is_refused(self):
        for cmd in self.FORGED:
            with self.subTest(cmd=cmd):
                self.assertEqual(shell(cmd, "implementer#1"), 2)

    def test_a_reviewer_cannot_take_another_reviewers_identity(self):
        self.assertEqual(shell("AGENT_SIGNATURE=reviewer#2 " + TICKET, "reviewer#1"), 2)

    def test_the_sessions_own_identity_passes(self):
        for cmd in ("AGENT_SIGNATURE=implementer#1 " + TICKET, "env AGENT_SIGNATURE=implementer#1 " + TICKET,
                    "export AGENT_SIGNATURE=implementer#1; " + TICKET, "sh -c 'AGENT_SIGNATURE=implementer#1 " + TICKET + "'",
                    "AGENT_SIGNATURE='implementer#1' " + TICKET, "AGENT_SIGNATURE=\"implementer#1 · Model · M\" " + TICKET):
            with self.subTest(cmd=cmd):
                self.assertEqual(shell(cmd, "implementer#1"), 0)

    def test_commands_that_do_not_set_an_identity_pass(self):
        for cmd in (TICKET, "python3 tools/agents/ticket.py next", "echo $AGENT_SIGNATURE", "grep AGENT_SIGNATURE x.md",
                    "FOO=1 " + TICKET, "export PATH=$PWD/tools/agents/guard:$PATH; " + TICKET, "env -u OTHER " + TICKET):
            with self.subTest(cmd=cmd):
                self.assertEqual(shell(cmd, "implementer#1"), 0)

    def test_an_unlabelled_session_judges_nothing_new(self):
        for cmd in self.FORGED:
            with self.subTest(cmd=cmd):
                self.assertEqual(shell(cmd, None), 0)
        self.assertEqual(shell("AGENT_SIGNATURE=orchestrator " + TICKET, ""), 0)

    def test_an_orchestrator_session_may_label_the_sub_agents_it_dispatches(self):
        for cmd in ("AGENT_SIGNATURE=reviewer#1 " + TICKET, "AGENT_SIGNATURE=implementer#1 " + TICKET,
                    "AGENT_SIGNATURE=orchestrator " + TICKET):
            with self.subTest(cmd=cmd):
                self.assertEqual(shell(cmd, "orchestrator"), 0)

    def test_a_hash_inside_a_word_hides_nothing_after_it(self):
        self.assertEqual(shell("echo implementer#1 && gh pr merge 5"), 2)
        self.assertEqual(shell("echo a#b; AGENT_SIGNATURE=orchestrator " + TICKET, "implementer#1"), 2)

    def test_the_other_guard_rules_still_apply_under_the_sessions_identity(self):
        self.assertEqual(shell("AGENT_SIGNATURE=implementer#1 gh pr merge 5", "implementer#1"), 2)
        self.assertEqual(shell("AGENT_SIGNATURE=implementer#1 git commit --no-verify -m x", "implementer#1"), 2)


class ToolCallShapes(unittest.TestCase):
    def test_a_command_is_judged_wherever_the_harness_puts_it(self):
        bad = "gh pr merge 5"
        for call in ({"tool_name": "Bash", "tool_input": {"command": bad}}, {"tool": "shell", "input": {"command": bad}},
                     {"name": "run", "args": {"command": bad}}, {"name": "run", "arguments": {"command": bad}},
                     {"name": "run", "parameters": {"command": bad}}, {"command": bad}):
            with self.subTest(call=call):
                self.assertEqual(judge(call), 2)

    def test_the_tool_name_does_not_matter(self):
        self.assertEqual(judge({"tool_name": "zzz", "tool_input": {"command": "gh pr merge 5"}}), 2)
        self.assertEqual(judge({"tool_name": "Bash", "tool_input": {"command": "gh issue view 5"}}), 0)

    def test_a_forged_label_is_caught_under_every_shape(self):
        cmd = "AGENT_SIGNATURE=orchestrator " + TICKET
        for call in ({"tool_input": {"command": cmd}}, {"input": {"command": cmd}}, {"args": {"command": cmd}},
                     {"arguments": {"command": cmd}}, {"parameters": {"command": cmd}}, {"command": cmd}):
            with self.subTest(call=call):
                self.assertEqual(judge(call, "reviewer#1"), 2)

    def test_a_call_with_no_command_passes(self):
        for call in ({"tool_name": "Edit", "tool_input": {"file_path": "x"}}, {"tool_name": "Bash"}, {},
                     {"tool_input": {"command": ["gh", "pr", "merge"]}}, {"tool_input": "gh pr merge 5"},
                     {"arguments": "not json"}, {"input": None}):
            with self.subTest(call=call):
                self.assertEqual(judge(call, "implementer#1"), 0)

    def test_input_that_is_not_a_call_passes(self):
        for raw in ("not json", "[]", "5"):
            with self.subTest(raw=raw):
                env = {k: v for k, v in os.environ.items() if k != "AGENT_SIGNATURE"}
                self.assertEqual(subprocess.run([sys.executable, str(HOOK)], input=raw, text=True, env=env).returncode, 0)


if __name__ == "__main__":
    unittest.main()

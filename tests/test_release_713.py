"""7.13: smoke finds the OpenCode agent header on any line of either stream (#72).

The smoke tests run a fake OpenCode against a throwaway project, like test_release_712 (whose harness patch they replace).
"""
import _tmp  # (first: temp files go under one root removed at exit)
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_setup_session import MASTER, TPL  # noqa: E402
from test_release_710 import Base, OC_HARNESS  # noqa: E402
from test_release_712 import HEADER  # noqa: E402

STREAMS = '''    hdr = f"> {agent.group(1) if agent else 'build'} · fake-model"
    if "late" in mode:          # #72: the model's text first, the header on stdout line 4 and again later, stderr empty
        print("Smoke test running your 5 ordered checks.", flush=True)
        print("SMOKE-VERIFY: verify: syntax ok", flush=True)
        print("\\x1b[0m", flush=True)
        print(hdr, flush=True)
        print("\\x1b[0m$ \\x1b[0mpython3 tools/agents/setup.py check", flush=True)
        print(hdr, flush=True)
    elif "stderr" in mode:      # #68: the header is the first line of stderr
        print("I'll start with the bt-work skill", flush=True)
        print(hdr, file=sys.stderr, flush=True)
    elif "twoother" in mode:
        print("> build · fake-model", flush=True)
        print("> general · fake-model", file=sys.stderr, flush=True)
    elif "other" in mode:
        print("I'll start with the bt-work skill", flush=True)
        print("> build · fake-model", file=sys.stderr, flush=True)
    elif "mixed" in mode:       # the right header, then the run changes agent
        print(hdr, flush=True)
        print("tool step", flush=True)
        print("> build · fake-model", flush=True)
    elif "prose" in mode:       # mentions the role without the leading `> `, or without ` · `
        print("the reviewer · checks the diff", flush=True)
        print("  reviewer · fake-model", file=sys.stderr, flush=True)
        print("> reviewer says hello", flush=True)
        print("see > reviewer · fake-model above", flush=True)
    elif "ansi" in mode:        # colour codes around and inside the line, whitespace around it
        print("model text", flush=True)
        print("\\x1b[0m\\x1b[1m  " + hdr + "  \\x1b[0m", flush=True)
        print("\\x1b[2m\\t" + hdr + "\\x1b[0m", file=sys.stderr, flush=True)
    elif "long" in mode:
        print("x" * 300, flush=True)
        print("y" * 300, file=sys.stderr, flush=True)
    else:
        print("model text", flush=True)
        print("more model text", file=sys.stderr, flush=True)'''
assert HEADER in OC_HARNESS


class SmokeHeader(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.oc.write_text(OC_HARNESS.replace(HEADER, STREAMS))

    def smoke_oc(self, mode, role="reviewer"):
        self.set_config(harness_commands={"OpenCode": [sys.executable, str(self.oc), "--agent", "{role}", "{prompt}"]})
        self.roles(**{role: {"harness": "OpenCode"}})
        return self.py("smoke", "--harness", "OpenCode", "--role", role, "--timeout", "60", extra_env={"FAKE_OC": mode})

    def loaded(self, mode, role="reviewer"):
        r = self.smoke_oc(mode, role)
        line = next(l for l in r.stdout.splitlines() if "agent loaded:" in l)
        return self.level(r, "agent loaded:"), line

    def test_a_header_on_stdout_after_the_models_text_is_ok(self):
        level, line = self.loaded("late")
        self.assertEqual(level, "OK", line)
        self.assertIn("every `> <agent> · <model>` header names the reviewer agent", line)

    def test_the_header_as_the_first_line_of_stderr_is_ok(self):
        level, line = self.loaded("stderr")
        self.assertEqual(level, "OK", line)

    def test_the_implementer_is_the_default_role(self):
        r = self.smoke_oc("late", role="implementer")
        self.assertEqual(self.level(r, "agent loaded:"), "OK", r.stdout)
        self.assertIn("names the implementer agent", r.stdout)

    def test_no_header_fails_with_the_agent_advice_and_both_first_lines(self):
        level, line = self.loaded("")
        self.assertEqual(level, "FAIL", line)
        self.assertIn("--agent {role}", line)
        self.assertIn("stdout: 'model text'", line)
        self.assertIn("stderr: 'more model text'", line)

    def test_the_first_lines_are_cut_to_60_characters(self):
        level, line = self.loaded("long")
        self.assertEqual(level, "FAIL", line)
        for ch in "xy":
            self.assertIn(ch * 60, line)
            self.assertNotIn(ch * 61, line)

    def test_a_header_naming_another_agent_only_fails_and_names_it(self):
        level, line = self.loaded("other")
        self.assertEqual(level, "FAIL", line)
        self.assertIn("a header names `build`, not `reviewer`", line)
        self.assertNotIn("--agent", line)

    def test_every_other_agent_is_named(self):
        level, line = self.loaded("twoother")
        self.assertEqual(level, "FAIL", line)
        self.assertIn("`build`", line)
        self.assertIn("`general`", line)
        self.assertNotIn("--agent", line)

    def test_the_right_header_and_a_later_wrong_one_fails(self):
        level, line = self.loaded("mixed")
        self.assertEqual(level, "FAIL", line)
        self.assertIn("a header names `build`, not `reviewer`", line)

    def test_prose_that_only_mentions_the_role_is_not_a_header(self):
        level, line = self.loaded("prose")
        self.assertEqual(level, "FAIL", line)
        self.assertIn("--agent {role}", line)

    def test_ansi_wrapped_header_lines_count(self):
        level, line = self.loaded("ansi")
        self.assertEqual(level, "OK", line)

    def test_the_run_log_still_holds_both_streams(self):
        self.smoke_oc("stderr")
        log = (self.proj / ".work/smoke/opencode/run.log").read_text()
        self.assertIn("I'll start with the bt-work skill", log)
        self.assertIn("> reviewer · fake-model", log)


# ------------------------------------------------------------------ the docs say it



if __name__ == "__main__":
    unittest.main()

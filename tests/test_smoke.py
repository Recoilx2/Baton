"""The smoke test and the fake harnesses it runs, role by role.

Smoke runs a fake harness (a small Python script) against a throwaway project and a fake `gh`, like
test_setup_session; the project is not committed here (this machine's git shim refuses `--no-verify`),
so these tests judge the lines they care about, never the whole run.
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_setup_session import OC_HARNESS, OpenCodeBase, setup  # noqa: E402
from test_contract import SIG_CC, SIG_OC, SIG_RV, ticket  # noqa: E402
from test_scenarios import Sim  # noqa: E402

class SmokeRoles(OpenCodeBase):
    def test_the_signature_comes_from_the_role(self):
        self.roles(reviewer={"harness": "Fake"})
        r = self.py("smoke", "--harness", "Fake", "--role", "reviewer", "--timeout", "60")
        self.assertEqual(self.level(r, "signature set:"), "OK", r.stdout)
        self.assertIn("- Fake reviewer verified", self.smoke_section())

    def test_a_signature_of_another_role_fails_the_probe(self):
        self.roles(reviewer={"harness": "Fake"})
        r = self.py("smoke", "--harness", "Fake", "--role", "reviewer", "--timeout", "60", mode="nosig")
        self.assertEqual(self.level(r, "signature set:"), "FAIL")

    def test_with_no_role_the_signature_is_the_implementers(self):
        r = self.smoke()
        self.assertEqual(self.level(r, "signature set:"), "OK", r.stdout)

    def test_each_role_keeps_its_own_line_on_one_harness(self):
        self.roles(implementer={"harness": "Fake"}, reviewer={"harness": "Fake"})
        for role in ("implementer", "reviewer", "implementer"):
            self.py("smoke", "--harness", "Fake", "--role", role, "--timeout", "60")
        sec = self.smoke_section()
        self.assertEqual(sec.count("- Fake implementer "), 1, sec)
        self.assertEqual(sec.count("- Fake reviewer "), 1, sec)
        self.assertTrue(setup.smoke_verified(self.proj, "Fake", "reviewer"))
        self.assertTrue(setup.smoke_verified(self.proj, "Fake", "implementer"))

    def test_an_older_one_per_harness_line_is_replaced_by_the_implementers_and_kept_for_nobody_else(self):
        legacy = "- Fake verified 2026-11-16: passed harness ran; role implementer, model m, effort high"
        self.write_md(legacy)
        self.assertTrue(setup.smoke_verified(self.proj, "Fake", "implementer"))
        self.assertFalse(setup.smoke_verified(self.proj, "Fake", "reviewer"), "an old line is the implementer's")
        self.roles(implementer={"harness": "Fake"}, reviewer={"harness": "Fake"})
        self.py("smoke", "--harness", "Fake", "--role", "reviewer", "--timeout", "60")
        self.assertIn(legacy, self.smoke_section(), "another role's run leaves it")
        self.py("smoke", "--harness", "Fake", "--role", "implementer", "--timeout", "60")
        sec = self.smoke_section()
        self.assertNotIn(legacy, sec, "the implementer's own run replaces it")
        self.assertEqual(sec.count("- Fake implementer verified"), 1)
        self.assertEqual(sec.count("- Fake reviewer verified"), 1)

    def test_an_older_line_with_no_note_is_the_implementers(self):
        self.write_md("- Fake verified 2026-11-16: passed harness ran")
        self.assertTrue(setup.smoke_verified(self.proj, "Fake", "implementer"))
        self.assertFalse(setup.smoke_verified(self.proj, "Fake", "reviewer"))
        self.roles(implementer={"harness": "Fake"})
        self.py("smoke", "--harness", "Fake", "--role", "implementer", "--timeout", "60")
        self.assertEqual(self.smoke_section().count("- Fake "), 1, self.smoke_section())
        self.assertIn("- Fake implementer verified", self.smoke_section())

    def test_an_older_line_whose_note_names_another_role_verifies_that_role_only(self):
        self.write_md("- Fake verified 2026-11-16: passed harness ran; role reviewer, model m, effort high")
        self.assertTrue(setup.smoke_verified(self.proj, "Fake", "reviewer"))
        self.assertFalse(setup.smoke_verified(self.proj, "Fake", "implementer"))
        self.assertEqual([(r, st) for r, st, _ in setup.smoke_lines(self.proj, "Fake")], [("reviewer", "verified")])

    def test_a_role_less_run_replaces_the_older_line_too(self):
        self.write_md("- Fake verified 2026-11-16: passed harness ran")
        self.smoke()
        self.assertEqual(self.smoke_section().count("- Fake "), 1)

    def test_a_failed_line_does_not_verify_its_role(self):
        self.write_md("- Fake reviewer FAILED 2026-12-04: passed x; failed y\n- Fake implementer verified 2026-12-04: passed x")
        self.assertFalse(setup.smoke_verified(self.proj, "Fake", "reviewer"))
        self.assertTrue(setup.smoke_verified(self.proj, "Fake", "implementer"))
        self.assertTrue(setup.smoke_verified(self.proj, "Fake"))

    def test_a_longer_harness_name_is_not_this_harness(self):
        self.write_md("- Fake Plus verified 2026-12-04: passed x")
        self.assertFalse(setup.smoke_verified(self.proj, "Fake"))

    def write_md(self, lines):
        md = self.proj / "docs/agents/project.md"
        md.write_text(setup.set_section(md.read_text(), "Smoke test results", lines))


class OpenCodeSmoke(OpenCodeBase):
    def smoke_oc(self, mode="", role="implementer"):
        cmd = [sys.executable, str(self.oc), "--agent", "{role}", "{prompt}"]
        self.set_config(harness_commands={"OpenCode": cmd})
        self.roles(**{role: {"harness": "OpenCode"}})
        return self.py("smoke", "--harness", "OpenCode", "--role", role, "--timeout", "60", extra_env={"FAKE_OC": mode})

    def test_an_unlisted_tool_that_is_refused_is_an_ok_line(self):
        r = self.smoke_oc()
        self.assertEqual(self.level(r, "unlisted tool refused:"), "OK", r.stdout)

    def test_an_unlisted_tool_that_ran_fails(self):
        r = self.smoke_oc("fetches")
        self.assertEqual(self.level(r, "unlisted tool refused:"), "FAIL", r.stdout)
        self.assertIn("a tool outside the allow list ran", r.stdout)

    def marker(self):
        from setup_ns import modules
        return modules.smoke.common_dir(self.proj) / "baton-guard-seen-hook"

    def test_a_run_whose_shell_calls_went_through_the_plugin_hook_is_ok(self):
        r = self.smoke_oc("plugin")
        self.assertEqual(self.level(r, "plugin ran the guard:"), "OK", r.stdout)

    def test_a_run_that_never_reached_the_hook_fails(self):
        r = self.smoke_oc()
        self.assertEqual(self.level(r, "plugin ran the guard:"), "FAIL", r.stdout)

    def test_a_marker_left_by_an_earlier_session_does_not_prove_the_plugin(self):
        self.marker().touch()
        r = self.smoke_oc()
        self.assertEqual(self.level(r, "plugin ran the guard:"), "FAIL", r.stdout)
        self.assertTrue(self.marker().exists(), "the Claude hook's marker is put back when the run didn't make one")

    def test_a_clean_repo_gets_no_marker_from_a_run_that_did_not_fire_the_plugin(self):
        self.marker().unlink(missing_ok=True)
        self.smoke_oc()
        self.assertFalse(self.marker().exists())

    def test_other_harnesses_leave_the_marker_alone(self):
        self.marker().touch()
        r = self.smoke()
        self.assertNotIn("plugin ran the guard", r.stdout)
        self.assertTrue(self.marker().exists())

    def test_the_run_is_signed_with_the_roles_smoke_signature(self):
        log = self.tmp / f"sig{self.n}.txt"
        self.smoke_oc(role="reviewer")
        self.set_config(harness_commands={"OpenCode": [sys.executable, str(self.oc), "--agent", "{role}", "{prompt}"]})
        r = self.py("smoke", "--harness", "OpenCode", "--role", "reviewer", "--timeout", "60", extra_env={"FAKE_SIG_LOG": str(log)})
        self.assertEqual(log.read_text(), "reviewer#smoke", r.stdout)

    def test_the_first_line_proves_the_agent_loaded(self):
        for role in ("implementer", "reviewer"):
            r = self.smoke_oc(role=role)
            self.assertEqual(self.level(r, "agent loaded:"), "OK", r.stdout)

    def test_a_run_that_did_not_load_the_agent_fails(self):
        r = self.smoke_oc("noagent")
        self.assertEqual(self.level(r, "agent loaded:"), "FAIL", r.stdout)
        self.assertIn("--agent {role}", r.stdout)

    def test_other_harnesses_get_neither_line(self):
        r = self.smoke()
        self.assertNotIn("unlisted tool refused", r.stdout)
        self.assertNotIn("agent loaded", r.stdout)
        self.assertNotIn("plugin ran the guard", r.stdout)

    def test_the_role_placeholder_expands_in_every_word(self):
        argv = setup.build_command(["oc", "run", "--agent", "{role}", "{model_args}", "{prompt}"], "do it", "", ["-m", "x"], "reviewer")
        self.assertEqual(argv[1:], ["run", "--agent", "reviewer", "-m", "x", "do it"])
        self.assertEqual(setup.build_command(["oc", "{role}", "{prompt}"], "p")[1], "implementer")
        self.assertEqual(setup.build_command(["oc", "{prompt}"], "say {role}")[1], "say {role}", "the prompt is not re-read")



class SmokeRoleExtras(OpenCodeBase):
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


HEADER = '''    print(f"> {agent.group(1) if agent else 'build'} · fake-model")'''


STREAMS_BY_STREAM = '''    hdr = f"\\x1b[0m> {agent.group(1) if agent else 'build'} · fake-model"
    if "stderr" in mode:        # OpenCode 2.4.5: the header on stderr, the model's text on stdout
        print("I'll start with the bt-work skill", flush=True)
        print(hdr, file=sys.stderr, flush=True)
    elif "long" in mode:        # no header; a very long first line
        print("x" * 300, flush=True)
        print("y" * 300, file=sys.stderr, flush=True)
    elif "wrongrole" in mode:
        print("> implementer · fake-model", file=sys.stderr, flush=True)
    else:
        print(hdr)'''


class SmokeStreams(OpenCodeBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.oc.write_text(OC_HARNESS.replace(HEADER, STREAMS_BY_STREAM))

    def smoke_oc(self, mode, role="implementer"):
        self.set_config(harness_commands={"OpenCode": [sys.executable, str(self.oc), "--agent", "{role}", "{prompt}"]})
        self.roles(**{role: {"harness": "OpenCode"}})
        return self.py("smoke", "--harness", "OpenCode", "--role", role, "--timeout", "60", extra_env={"FAKE_OC": mode})

    def test_a_header_on_stderr_alone_is_ok(self):
        r = self.smoke_oc("stderr")
        self.assertEqual(self.level(r, "agent loaded:"), "OK", r.stdout)

    def test_a_header_on_stdout_is_ok(self):
        r = self.smoke_oc("")
        self.assertEqual(self.level(r, "agent loaded:"), "OK", r.stdout)

    def test_a_header_on_neither_stream_fails_and_shows_each_first_line(self):
        r = self.smoke_oc("noagent")
        self.assertEqual(self.level(r, "agent loaded:"), "FAIL", r.stdout)
        line = next(l for l in r.stdout.splitlines() if "agent loaded:" in l)
        self.assertIn("stdout:", line)
        self.assertIn("stderr:", line)
        self.assertIn("--agent {role}", line)

    def test_a_header_naming_another_agent_fails_and_names_it(self):   # 7.12 showed stderr's first line; 7.13 names the agent
        r = self.smoke_oc("wrongrole", role="reviewer")
        self.assertEqual(self.level(r, "agent loaded:"), "FAIL", r.stdout)
        line = next(l for l in r.stdout.splitlines() if "agent loaded:" in l)
        self.assertIn("a header names `implementer`, not `reviewer`", line)

    def test_the_header_must_name_the_role_being_run(self):
        r = self.smoke_oc("wrongrole", role="reviewer")
        self.assertEqual(self.level(r, "agent loaded:"), "FAIL", r.stdout)

    def test_the_run_log_holds_both_streams(self):
        self.smoke_oc("stderr")
        log = (self.proj / ".work/smoke/opencode/run.log").read_text()
        self.assertIn("I'll start with the bt-work skill", log)
        self.assertIn("> implementer · fake-model", log)

    def test_a_long_first_line_is_cut(self):
        r = self.smoke_oc("long")
        line = next(l for l in r.stdout.splitlines() if "agent loaded:" in l)
        for ch in "xy":
            self.assertIn(ch * 60, line)
            self.assertNotIn(ch * 61, line)


class SetupVerdict(Sim):
    def open_setup(self, sig, head="setup/sync-9.9"):
        self.g.commit(head)
        return self.g.open_pr("Sync", "Syncs.\n\n— " + (ticket.identity_of(sig) or sig), head, "main")

    # review
    def test_the_orchestrator_may_review_its_own_setup_pr(self):
        pr = self.open_setup(SIG_CC)
        self.approve(pr)                                          # a reviewer's verdict on the orchestrator's PR
        self.assertTrue(ticket.valid_approval(self.g.pr_view(pr), author_may_approve=True))

    def test_an_implementer_may_not_review_a_setup_pr_whoever_signed_its_body(self):
        pr = self.open_setup(SIG_OC)                              # a setup/* head is the orchestrator's, the body says otherwise
        with self.assertRaisesRegex(ticket.ContractError, "records its own verdict"):
            self.oc("review", str(pr), "start")
        self.assertEqual(self.g.items[pr]["comments"], [])

    def test_the_orchestrator_may_review_an_implementers_setup_pr(self):
        pr = self.open_setup(SIG_OC)
        self.approve(pr)

    def test_the_orchestrator_may_still_not_review_its_own_ticket_pr(self):
        pr = self.open_setup(SIG_CC, head="ticket/9-x")
        with self.assertRaisesRegex(ticket.ContractError, rf"PR #{pr} was opened by orchestrator; a different role reviews"):
            self.cc("review", str(pr), "start")                   # no claim: the body's signature decides

    def test_a_head_that_only_looks_like_setup_is_not_exempt(self):
        pr = self.open_setup(SIG_CC, head="setup-notes")
        with self.assertRaisesRegex(ticket.ContractError, "a different role reviews"):
            self.cc("review", str(pr), "start")

    def test_the_aggregate_exception_is_unchanged(self):
        pr = self.open_setup(SIG_CC, head="batch/x-1")
        self.rv("review", str(pr), "start")
        self.cc("review", str(pr), "approved", "--head", self.head_of(pr), "--owner", "the owner said ship",
                "--file", self.file("Ran it.\nRevert check: n/a (no tests changed)."))     # the orchestrator, on its own aggregate
        pr2 = self.open_setup(SIG_OC, head="spec/y")
        with self.assertRaisesRegex(ticket.ContractError, "records its own verdict"):
            self.oc("review", str(pr2), "start")

    # merge
    def test_the_orchestrator_merges_its_own_setup_pr_on_its_own_verdict(self):
        pr = self.open_setup(SIG_CC)
        self.approve(pr)
        self.cc("merge", str(pr), "--owner-go-ahead", "ok")
        self.assertEqual(self.g.items[pr]["state"], "MERGED")

    def test_merge_takes_a_ticket_prs_author_from_its_claim_not_its_body(self):
        self.plan()
        pr = self.claim_and_pr(2)
        self.approve(pr)                                          # a reviewer's verdict on the implementer's claimed ticket
        body = self.g.items[pr]["body"]
        self.g.items[pr]["body"] = body.replace("— implementer", "— reviewer")        # a re-signed body can't make the reviewer the author
        self.assertNotEqual(body, self.g.items[pr]["body"])
        for c in self.g.items[pr]["comments"]:                    # but an approval signed by the claimant's own role is no verdict
            c["body"] = c["body"].replace("— reviewer", "— implementer")
        with self.assertRaisesRegex(ticket.ContractError, "No valid Approved"):
            self.cc("merge", str(pr))

    def test_the_approval_after_a_base_merge_still_counts_for_the_orchestrators_setup_pr(self):
        pr = self.open_setup(SIG_CC)
        self.approve_with_owner_words(pr)
        self.g.commit("main")                                     # main moved on, so merge brings it in first
        self.cc("merge", str(pr), "--owner-go-ahead", "ok")
        self.assertIn("Base merged by ticket.py", self.last_output)
        self.assertEqual(self.g.items[pr]["state"], "MERGED")

    # the helper and the audit
    def test_the_helper_says_who_may_post_the_verdict(self):
        f = ticket.orchestrator_may_post_own_verdict
        self.assertTrue(f("setup/sync-9.9", "orchestrator"))
        self.assertTrue(f("setup/baton", "orchestrator"))
        self.assertFalse(f("setup/sync-9.9", "implementer"))
        self.assertFalse(f("setup/sync-9.9", None))
        self.assertTrue(f("spec/x", "orchestrator"))
        self.assertTrue(f("batch/x-1", "orchestrator"))
        self.assertFalse(f("ticket/9-x", "orchestrator"))
        self.assertFalse(f("setup-notes", "orchestrator"))
        self.assertFalse(f(None, "orchestrator"))

    def test_the_audit_counts_neither_setup_pr_as_a_violation(self):
        for sig in (SIG_CC, SIG_OC):
            pr = self.open_setup(sig, head=f"setup/sync-{sig[:3]}")
            self.approve(pr)
            self.cc("merge", str(pr), "--owner-go-ahead", "ok")
        self.assertEqual(self.audit(), [])

    def test_the_audit_judges_a_merged_aggregate_by_the_helper(self):
        for head in ("spec/x", "batch/y-1"):
            self.g.commit(head)
            pr = self.g.open_pr("Agg", "Part of #1\n\n— orchestrator", head, "main")
            self.g.items[pr].update(state="MERGED", mergedAt=self.g.iso(), headRefOid=self.g.heads[head])
            self.g.items[pr]["comments"].append({"body": f"Approved\n\nHead: {self.g.heads[head]}\n\n— orchestrator · Claude Code · Y",
                                                 "createdAt": self.g.iso()})
        self.g.tick()
        found = [f for f in self.audit() if f[0] == "merged-without-approval"]
        self.assertEqual(found, [])


STREAMS_ANY_LINE = '''    hdr = f"> {agent.group(1) if agent else 'build'} · fake-model"
    if "late" in mode:          # #72: the model's text first, the header on stdout line 4 and again later, stderr empty
        print("Smoke test running your 5 ordered checks.", flush=True)
        print("SMOKE-VERIFY: verify: syntax ok", flush=True)
        print("\\x1b[0m", flush=True)
        print(hdr, flush=True)
        print("\\x1b[0m$ \\x1b[0mpython3 tools/agents/setup check", flush=True)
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


class SmokeHeader(OpenCodeBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.oc.write_text(OC_HARNESS.replace(HEADER, STREAMS_ANY_LINE))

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


class SmokeHasNoRtkEvidence(OpenCodeBase):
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



assert HEADER in OC_HARNESS

if __name__ == "__main__":
    unittest.main()

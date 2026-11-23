"""Drift checks: does FakeGitHub / FakeGitHubRunner still look like real GitHub and the real Runner?

tests/fixtures/gh_shapes.json holds the shapes (keys and JSON types, never
values) of what real `gh` returned for every read command ticket.py, mirror.py
and relay.py issue; tests/record_gh_shapes.py rewrites it by hand against the
sandbox repo. Each command is replayed on a seeded fake and the fake's shape
must cover the real one. Refresh the fixture when GitHub changes a shape.
"""
import _tmp  # noqa: F401  (first: temp files go under one root removed at exit)
import contextlib
import inspect
import io
import shutil
import tempfile
import json
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from test_contract import ticket  # noqa: E402,I001  (puts ticket.py on the path first)
from fake_github import FakeGitHub, FakeGitHubRunner  # noqa: E402
import record_gh_shapes  # noqa: E402
from record_gh_shapes import COMMENT_BODY, comment_id, shape  # noqa: E402

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "gh_shapes.json").read_text())

# Fields real `gh --json` returns inside nested objects that Baton never reads.
# Each was checked with: grep -n '<field>' template/tools/agents/{ticket,mirror,relay}.py
# and has no reader (ticket.py takes a PR author's role from the signed body,
# pr_author_role; changed files come from `gh pr diff --name-only`, pr_files).
UNREAD = [
    "comments[].author", "comments[].authorAssociation", "comments[].id",
    "comments[].includesCreatedEdit", "comments[].isMinimized", "comments[].minimizedReason",
    "comments[].reactionGroups", "comments[].viewerDidAuthor",
    "labels[].id", "labels[].color", "labels[].description",   # label_names() reads only `name`
    "files[].additions", "files[].deletions", "files[].changeType",
]

# REST payloads are huge and Baton reads a handful of fields. Only these paths
# are required (taken from mirror.py's sync/gh_issue/gh_pr/gh_comment/probe and
# ticket.py's audit_issue timeline loop).
READS = {
    "api_issues": ["[].number", "[].title", "[].body", "[].state", "[].state_reason", "[].labels",
                   "[].labels[].name", "[].created_at", "[].updated_at", "[].pull_request"],
    "api_comments": ["[].id", "[].issue_url", "[].body", "[].created_at", "[].updated_at", "[].html_url"],
    "api_pulls": ["[].number", "[].title", "[].body", "[].state", "[].head.ref", "[].head.sha", "[].base.ref",
                  "[].merged_at", "[].merge_commit_sha", "[].created_at", "[].updated_at"],
    "api_timeline": ["[].event", "[].label.name", "[].created_at"],
    "api_probe": ["[].number", "[].updated_at"],
    # blocked_by/blocking were empty on the sandbox issue, so their element shape
    # is unrecorded; ticket.py reads `number` from each element.
    "api_blocked_by": [], "api_blocking": [],
}


def seeded():
    """A fake with an open issue (labels, comments), a closed one, an open PR and
    a merged PR with comments, files and checks, so every list has elements."""
    g = FakeGitHub()
    r = FakeGitHubRunner(g)
    r.run(["gh", "issue", "create", "--title", "t", "--label", "needs-triage", "--body-file", "-"], input="b")
    issue = g.next - 1
    r.run(["gh", "issue", "comment", str(issue), "--body-file", "-"], input="hello")
    closed = int(r.run(["gh", "issue", "create", "--title", "u", "--body-file", "-"], input="b").strip().rsplit("/", 1)[1])
    r.run(["gh", "issue", "close", str(closed), "--reason", "completed"])
    g.commit("feat/open")
    r.run(["gh", "pr", "create", "--base", "main", "--head", "feat/open", "--title", "p", "--body-file", "-"], input="b")
    g.commit("feat/merged")
    pr = int(r.run(["gh", "pr", "create", "--base", "main", "--head", "feat/merged", "--title", "q",
                    "--body-file", "-"], input="Closes #1").strip().rsplit("/", 1)[1])
    r.run(["gh", "pr", "comment", str(pr), "--body-file", "-"], input="review")
    g.items[pr]["files"] = ["src/a.py"]
    g.checks[pr] = [{"name": "ci", "bucket": "pass"}]
    g.raw_label(issue, "needs-triage")
    r.run(["gh", "pr", "merge", str(pr), "--merge"])
    r.run(["gh", "label", "create", "bug", "--color", "ff0000", "--description", "d"])
    return g, r, issue, pr


def unread(path: str) -> bool:
    return any(path.endswith(s) for s in UNREAD)


def lookup(s, path):
    """The shape at a path like "[].labels[].name", or None if absent."""
    for tok in re.findall(r"\[\]|[^.\[\]]+", path):
        if tok == "[]":
            if not (isinstance(s, dict) and "list" in s) or s["list"] is None:
                return None
            s = s["list"]
        else:
            if not (isinstance(s, dict) and "object" in s) or tok not in s["object"]:
                return None
            s = s["object"][tok]
    return s


def covers(real, fake, path, problems, shallow=False):
    """Every key the real shape has (bar UNREAD) is in the fake with a type the real one allows.
    `shallow` checks only the kind (object, list, scalar type) at this path, not what is inside.
    A null in the fake is never a mismatch: the sandbox sample can't show every field
    non-null (an open PR has no merge commit), so only non-null types are compared."""
    if real == "null":
        return      # only ever null in the sandbox sample (an open issue's state_reason): type unknown
    if isinstance(real, str):
        if not (isinstance(fake, str) and set(fake.split("|")) - {"null"} <= set(real.split("|"))):
            problems.append(f"{path or '$'}: real {real}, fake {fake}")
    elif "object" in real:
        if not (isinstance(fake, dict) and "object" in fake):
            problems.append(f"{path or '$'}: real object, fake {fake}")
            return
        for k, sub in ({} if shallow else real["object"]).items():
            p = f"{path}.{k}"
            if unread(p):
                continue
            if k not in fake["object"]:
                problems.append(f"{p}: missing from the fake")
            else:
                covers(sub, fake["object"][k], p, problems)
    elif "list" in real:
        if not (isinstance(fake, dict) and "list" in fake):
            problems.append(f"{path or '$'}: real list, fake {fake}")
        elif real["list"] is not None and not shallow:
            if fake["list"] is None:
                problems.append(f"{path or '$'}: the fake's list is empty, seed an element")
            else:
                covers(real["list"], fake["list"], path + "[]", problems)


def fake_shape(name, out):
    if name == "api_probe":
        head, _, body = out.partition("\n\n")
        return {"headers": {l.split(":", 1)[0].strip().lower() for l in head.splitlines()[1:] if ":" in l},
                "status": re.match(r"HTTP/\S+ (\d{3})", head).group(1), "body": shape(json.loads(body))}
    return shape(json.loads(out))


class ShapeDrift(unittest.TestCase):
    def test_every_recorded_command_is_covered_by_the_fake(self):
        g, r, issue, pr = seeded()
        for name, rec in FIXTURE["commands"].items():
            with self.subTest(name):
                argv = [a.replace("{ISSUE}", str(issue)).replace("{PR}", str(pr)).replace("{REPO}", "o/demo")
                        for a in rec["argv"]]
                got = fake_shape(name, r.run(argv))
                problems = []
                if name == "api_probe":
                    # mirror.probe reads only the Etag header and the 200 status
                    self.assertEqual(got["status"], rec["shape"]["status"])
                    self.assertIn("etag", got["headers"])
                    real, fake = rec["shape"]["body"], got["body"]
                else:
                    real, fake = rec["shape"], got
                if name in READS:
                    for p in READS[name]:
                        rs, fs = lookup(real, p), lookup(fake, p)
                        if rs is None:
                            problems.append(f"{p}: gone from the recorded real shape; re-record or fix READS")
                        elif fs is None:
                            problems.append(f"{p}: missing from the fake")
                        else:
                            covers(rs, fs, p, problems, shallow=True)
                else:
                    covers(real, fake, "", problems)
                self.assertEqual(problems, [], f"{name} drifted from real GitHub")

    def test_comment_stdout_matches_what_gh_prints(self):
        g, r, issue, pr = seeded()
        pattern = FIXTURE["comment_stdout_pattern"]
        for kind, n in (("issue", issue), ("pr", pr)):
            with self.subTest(kind):
                out = r.run(["gh", kind, "comment", str(n), "--body-file", "-"], input="x").strip()
                self.assertRegex(out.splitlines()[-1], pattern if kind == "issue"
                                 else pattern.replace("/issues/", "/pull/"))


class RunnerParity(unittest.TestCase):
    def test_signatures_match_the_real_runner(self):
        for meth in ("run_result", "run", "json", "ok"):
            with self.subTest(meth):
                real = inspect.signature(getattr(ticket.Runner, meth))
                fake = inspect.signature(getattr(FakeGitHubRunner, meth))
                self.assertEqual([(p.name, p.default, p.kind) for p in real.parameters.values()],
                                 [(p.name, p.default, p.kind) for p in fake.parameters.values()])

    def test_env_extra_reaches_the_recorder(self):
        g = FakeGitHub()
        r = FakeGitHubRunner(g)
        r.run(["paid-job", "x"], env_extra={"BATON_X": "1"})
        self.assertEqual(g.paid_runs[-1][1], {"BATON_X": "1"})
        self.assertEqual(g.last_env["BATON_X"], "1")
        g.last_env = {}
        r.run_result(["paid-job", "y"], env_extra={"BATON_Y": "2"})
        self.assertEqual(g.last_env["BATON_Y"], "2")
        r.run(["notify-test", "m"], env_extra={"BATON_MESSAGE": "hi"})
        self.assertEqual(g.notify_env, ["hi"])

    def test_child_env_matches_the_real_runner(self):
        probe = ("import json, os; print(json.dumps({k: os.environ.get(k) "
                 "for k in ('TICKET_CONTRACT_CALL', 'DRIFT_A', 'DRIFT_B')}))")
        real = ticket.Runner(Path("."))
        g = FakeGitHub()
        fake = FakeGitHubRunner(g)
        keys = ("TICKET_CONTRACT_CALL", "DRIFT_A", "DRIFT_B")
        saved = os.environ.get("DRIFT_B")
        os.environ["DRIFT_B"] = "from-parent"
        try:
            for extra in (None, {}, {"DRIFT_A": "a"}, {"TICKET_CONTRACT_CALL": "0"},
                          {"TICKET_CONTRACT_CALL": "0", "DRIFT_B": "override"}):
                with self.subTest(extra=extra):
                    code, out, err = real.run_result([sys.executable, "-c", probe], env_extra=extra)
                    self.assertEqual(code, 0, err)
                    seen = json.loads(out)
                    for call in (fake.run, fake.run_result):
                        g.last_env = {}
                        call(["paid-job"], env_extra=extra)
                        self.assertEqual({k: g.last_env.get(k) for k in keys}, seen, call.__name__)
        finally:
            if saved is None:
                os.environ.pop("DRIFT_B", None)
            else:
                os.environ["DRIFT_B"] = saved


class ProbeComment(unittest.TestCase):
    def test_comment_id_is_read_from_the_url(self):
        self.assertEqual(comment_id("https://github.com/o/r/issues/96#issuecomment-4412345678"), "4412345678")
        with self.assertRaises(ValueError):
            comment_id("https://github.com/o/r/issues/96")

    def test_probe_body_is_signed_on_its_own_last_line(self):
        lines = COMMENT_BODY.splitlines()
        self.assertEqual(lines[-1], "— orchestrator")
        self.assertEqual(lines[-2], "")
        self.assertTrue(lines[0].strip())

    def probe_main(self, delete_code=0, record_raises=False):
        calls = []
        url = "https://github.com/o/r/issues/96#issuecomment-777"

        def run(argv, cwd, input=None):
            calls.append(argv)
            if argv[:3] == ["gh", "issue", "comment"]:
                return 0, url + "\n", ""
            if argv[:2] == ["gh", "api"] and "DELETE" in argv:
                return delete_code, "", "boom"
            return 0, "{}", ""

        def record(name, argv, sandbox):
            calls.append(["record", name])
            if record_raises:
                raise RuntimeError("record failed")
            return {"object": {}}

        out = Path(tempfile.mkdtemp()) / "shapes.json"
        self.addCleanup(shutil.rmtree, out.parent, True)
        with mock.patch.object(record_gh_shapes, "run", run), mock.patch.object(record_gh_shapes, "record", record), \
                mock.patch.object(record_gh_shapes, "COMMANDS", {"x": ["gh"]}), mock.patch.object(record_gh_shapes, "OUT", out), \
                mock.patch.object(sys, "argv", ["r", "--probe-comment"]), contextlib.redirect_stdout(io.StringIO()):
            try:
                record_gh_shapes.main()
            except (SystemExit, RuntimeError) as e:
                return calls, e
        return calls, None

    def test_probe_comment_is_deleted_after_the_shapes_are_recorded(self):
        calls, err = self.probe_main()
        self.assertIsNone(err)
        kinds = [c[0] if c[0] == "record" else ("delete" if "DELETE" in c else "post") for c in calls]
        self.assertEqual(kinds, ["post", "record", "delete"])
        self.assertEqual(calls[-1], ["gh", "api", "-X", "DELETE", "repos/Recoilx2/baton-sandbox/issues/comments/777"])

    def test_probe_comment_is_deleted_even_when_recording_fails(self):
        calls, err = self.probe_main(record_raises=True)
        self.assertIsInstance(err, RuntimeError)
        self.assertIn("DELETE", calls[-1])

    def test_a_failed_probe_delete_fails_loudly(self):
        _, err = self.probe_main(delete_code=1)
        self.assertIsInstance(err, SystemExit)
        self.assertIn("could not delete the probe comment", str(err.code))


if __name__ == "__main__":
    unittest.main()

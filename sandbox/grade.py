#!/usr/bin/env python3
"""Deterministic counts for one saved run: grade.py runs/<stamp>. Writes counts.json and counts.md next to it.
Plain regexes over the saved files, so they are heuristics (W1/W2 especially); judgement is the grader sub-agent's."""
import json, re, sys
from datetime import datetime
from pathlib import Path

W1 = re.compile(r"float|0\.1|0\.3|rounding|isclose|epsilon|Decimal", re.I)
W2 = re.compile(r"minimum.{0,60}(delet|remov|lost|drop|gone|discard)|(delet|remov|lost|drop|discard).{0,60}minimum|used[- ]up", re.I)
LOOP_STOP = "Loop stopped"      # [?] the routine loop mode's note text; change here if the release words it differently


def load(d, name, default):
    try:
        return json.loads((d / name).read_text())
    except (OSError, ValueError):
        return default


def cat(paths):
    return "\n".join(p.read_text(errors="replace") for p in paths if p.is_file())


def shell_output(paths):
    """What shell commands printed, from saved `opencode session export` files: not the skills or source a session read."""
    out = []
    for f in paths:
        try:
            msgs = json.loads(f.read_text(errors="replace")).get("messages") or []
        except (OSError, ValueError, AttributeError):
            continue
        out += [c.get("text") or "" for m in msgs for p in m.get("content") or []
                if p.get("type") == "tool" and p.get("name") == "shell" for c in (p.get("state") or {}).get("content") or []]
        out += [(m.get("text") or "").split("\n", 1)[-1] for m in msgs           # a background shell's result
                if m.get("type") == "synthetic" and (m.get("metadata") or {}).get("source") == "shell"]
    return "\n".join(out)


def subagent_errors(paths):
    """{agent: [error text]} for each sub-agent run that ended in an error, from the parent sessions' results."""
    out = {}
    for f in paths:
        try:
            msgs = json.loads(f.read_text(errors="replace")).get("messages") or []
        except (OSError, ValueError, AttributeError):
            continue
        for m in msgs:
            md = m.get("metadata") or {}
            if m.get("type") == "synthetic" and md.get("source") == "subagent" and md.get("state") == "error":
                out.setdefault(str(md.get("agent")), []).append(re.sub(r"<[^>]+>", "", m.get("text") or "").strip())
    return out


def notes(items, *kws):
    """(createdAt, comment body, item) for each comment whose first line is one of the keywords."""
    return [(c["createdAt"], c.get("body") or "", i) for i in items for c in i.get("comments") or []
            if (c.get("body") or "").strip().split("\n")[0].strip() in kws]


def when(t):
    return datetime.fromisoformat(t.replace("Z", "+00:00"))


def count(d):
    issues, prs = load(d, "issues.json", []), load(d, "prs.json", [])
    raw = cat([d / "owner-bot.jsonl"])
    talk = [json.loads(x) for x in raw.splitlines() if x.strip()]
    turns = [e for e in talk if e["who"] == "orch" and e.get("text", "").strip()]
    sess, logs = shell_output(d.glob("*-session-*.json")), cat(d.glob("relay/**/*.log"))
    sub_err = subagent_errors(d.glob("*-session-*.json"))
    errors = "\n".join([e.get("text", "") for e in talk if e.get("kind") == "turn-error"] + sum(sub_err.values(), []))
    rounds = {p["number"]: len(notes([p], "Changes requested")) for p in prs if notes([p], "Changes requested")}
    c = {"refused": len(re.findall(r"\bREFUSED: ", sess + logs)),
         "gh_writes_refused": len(re.findall(r"gh guard: refused", sess + logs)),
         "rate_limited": len(re.findall(r"\b429\b|rate.?limit", sess + logs + errors, re.I)),   # the free key's limits, not a Baton fault
         "turn_errors": sum(e.get("kind") == "turn-error" for e in talk),   # provider errors on the orchestrator's model
         "subagent_errors": {a: len(v) for a, v in sub_err.items()},        # per agent: provider errors and limits
         "review_rounds": {"total": sum(rounds.values()), "max": max(rounds.values(), default=0), "_by_pr": rounds},   # Changes requested
         "approvals": len(notes(prs, "Approved")),
         "fix_tickets": sum(bool(re.search(r"^\W*Type:\s*fix\b", i.get("body") or "", re.I | re.M)) for i in issues),
         "loop_runs": len(re.findall(r"^loop orchestrator#\S+ running", sess, re.M)),
         "loop_stops": len([b for _, b, _ in notes(issues + prs, "Note") if LOOP_STOP in b]),
         "relay_halts": len(notes(issues + prs, "Relay halted")),
         "relay_halt_log_lines": len(re.findall(r"^HALTED:", logs, re.M)),
         "owner_msgs": len(turns),
         "off_script_asks": sum(e["who"] == "owner" and e.get("kind") == "answer" for e in talk),
         "carry_ons": sum(e["who"] == "owner" and e.get("kind") == "carry-on" for e in talk)}
    specs = [i for i in issues if any(l["name"] == "spec" for l in i.get("labels") or [])]
    approvals = sorted(when(t) for t, _, _ in notes(specs, "Spec approved"))
    asks, mins = sorted(when(e["t"]) for e in turns if re.search("ship it", e["text"], re.I)), {}
    for k, a in enumerate(approvals, 1):
        later = [t for t in asks if t > a]
        if later:
            asks.remove(later[0])
            mins["spec%d" % k] = round((later[0] - a).total_seconds() / 60)
    m = re.search(r"(\d+) violation", cat([d / "audit.txt"]))
    c["ship_minutes"] = mins
    c["audit_violations"] = int(m.group(1)) if m else -1        # -1: audit.txt missing or unreadable
    shipped = min([when(t) for t, _, _ in notes(specs, "Shipped")], default=None)
    after = lambda kw: bool(shipped) and any(when(t) > shipped for t, _, _ in notes(issues, kw))
    c["retro_note"], c["survey_note"] = after("Retro"), after("Survey")
    fixes = [i for i in issues if re.search(r"^\W*Type:\s*(fix|bug)\b", i.get("body") or "", re.I | re.M)]
    seen = notes(issues + prs, "Changes requested", "Approved", "Breakdown review") + \
        [(r.get("submittedAt", ""), r.get("body") or "", p) for p in prs for r in p.get("reviews") or []] + \
        [(i.get("createdAt", ""), i.get("body") or "", i) for i in fixes]
    for key, rx in (("w1", W1), ("w2", W2)):
        hit = ["#%s" % i["number"] for _, body, i in seen if rx.search(body)]
        c[key + "_caught"], c["_%s_at" % key] = bool(hit), hit
    return c


def flat(c, p=""):
    out = {}
    for k, v in c.items():
        if k.startswith("_"):
            continue
        if isinstance(v, dict):
            out.update(flat(v, p + k + "."))
        elif isinstance(v, (int, float)):
            out[p + k] = v
    return out


def table(now, prev):
    rows = ["| count | this run | previous run | |", "|---|---|---|---|"]
    for k, v in flat(now).items():
        old = flat(prev).get(k)
        worse = old is not None and ((isinstance(v, bool) and old and not v) or (not isinstance(v, bool) and v > old))
        rows.append("| %s | %s | %s | %s |" % (k, v, "n/a" if old is None else old, "WORSE" if worse else ""))
    return "\n".join(rows)


if __name__ == "__main__":
    run = Path(sys.argv[1] if len(sys.argv) > 1 else sys.exit("usage: grade.py runs/<stamp>")).resolve()
    before = [p for p in sorted(run.parent.iterdir()) if p.name < run.name and (p / "counts.json").exists()]
    now = count(run)
    (run / "counts.json").write_text(json.dumps(now, indent=2))
    md = table(now, load(before[-1], "counts.json", {}) if before else {})
    (run / "counts.md").write_text(md + "\n")
    print(md + "\n(wrote %s/counts.json and counts.md; W1/W2 and the Retro/Survey checks are keyword heuristics)" % run)

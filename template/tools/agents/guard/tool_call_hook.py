#!/usr/bin/env python3
"""A harness's pre-tool-call hook: applies the gh guard's refusals to shell commands.

The harness (or a plugin standing in for it) passes the tool call as JSON on stdin. Exit code 2
blocks the call and shows stderr to the agent. ticket.py's own gh calls run in its own
process, not through the shell tool, so they are never blocked here. Where policy blocks project
hooks this never runs; the PATH shim (guard/gh) is the route that works in every harness.

It judges any tool call that carries a shell command string, wherever it sits and whatever the tool is
called, and refuses a command that gives AGENT_SIGNATURE (label, `export`, `env`, `sh -c`, unset) an
identity other than the session's own, read from this process's environment: some harnesses match their
allowlist without a leading label. An orchestrator session (its sub-agents share its environment and label
their own commands) and an unlabelled one are not judged. The PATH shims see only their own argv, where a
forged label looks real, so they can't judge identity. This catches accidents, not a deliberate bypass.
"""
import importlib.machinery
import importlib.util
import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))
from ticketlib.model import identity_of, role_of  # noqa: E402

loader = importlib.machinery.SourceFileLoader("gh_guard", str(Path(__file__).with_name("gh")))
spec = importlib.util.spec_from_loader("gh_guard", loader)
guard = importlib.util.module_from_spec(spec)
loader.exec_module(guard)

SEPARATORS = {"&&", "||", ";", "|", "&", "(", ")", "\n"}
WRAPPERS = {"env", "command", "exec", "sudo", "nohup", "nice", "time", "export", "declare", "typeset", "readonly"}
IDENTITY_VAR = "AGENT_SIGNATURE"
CALL_BOXES = ("tool_input", "input", "args", "arguments", "parameters")
SHELLS = {"bash", "sh", "dash", "zsh"}
WRAPPER_VALUE_FLAGS = {"-u", "--user", "-n", "-X", "-t", "--max-args", "--max-procs"}
TIMEOUT_VALUE_FLAGS = {"-s", "-k", "--signal", "--kill-after"}
XARGS_VALUE_FLAGS = {"-I", "-n", "-P", "-d", "-L"}


def _tokens(command: str) -> list[str]:
    """Shell tokens of a command line. An unbalanced quote falls back to a plain split:
    a parse error must never let the whole command through unchecked."""
    text = command.replace("\n", " ; ")
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()")
        lexer.whitespace_split = True
        lexer.commenters = ""            # shlex would drop everything after a mid-word `#` (implementer#1); a shell doesn't
        return list(lexer)
    except ValueError:
        return text.split()


def _skip_options(words: list[str], value_flags: set[str]) -> list[str]:
    """Consume a wrapper's own flags and their values, leaving the tool's argv.
    A flag taking its value after `=` has no separate word to skip."""
    while words and words[0].startswith("-"):
        option = words.pop(0)
        flag, sep, _ = option.partition("=")
        if not sep and flag in value_flags and words and not words[0].startswith("-"):
            words.pop(0)
    return words


def _unwrap(words: list[str], tool: str, labels: list[str] | None = None) -> list[list[str]]:
    """The tool's argv from one segment after peeling wrappers like sudo, timeout, env and xargs.
    Each value given to AGENT_SIGNATURE on the way ('' for unsetting it) is appended to `labels`."""
    words = list(words)
    labels = [] if labels is None else labels
    while words:
        raw, name = words[0], Path(words[0].strip("'\"")).name
        if name in SHELLS and len(words) > 1 and words[1].strip("'\"") in ("-c", "-lc", "-xc"):
            return gh_calls(words[2], tool, labels) if len(words) > 2 else []
        if raw.startswith(IDENTITY_VAR + "="):
            labels.append(raw.partition("=")[2])
        if name == "unset" and IDENTITY_VAR in words:
            labels.append("")
        if "=" in raw and not raw.startswith("-"):
            words = words[1:]
            continue
        if name == "timeout":
            words = _skip_options(words[1:], TIMEOUT_VALUE_FLAGS)
            if words and re.fullmatch(r"[\d.]+[smhd]?", words[0]):
                words = words[1:]
            continue
        if name == "xargs":
            words = _skip_options(words[1:], XARGS_VALUE_FLAGS)
            continue
        if name in WRAPPERS:
            words = words[1:]
            while words and words[0].startswith("-"):
                flag = words[0]
                words = words[1:]
                if flag == "-u" and words[:1] == [IDENTITY_VAR]:
                    labels.append("")
                if flag in WRAPPER_VALUE_FLAGS and words and not words[0].startswith("-"):
                    words = words[1:]
            continue
        if name == tool:
            return [words[1:]]
        return []
    return []


def gh_calls(command: str, tool: str = "gh", labels: list[str] | None = None) -> list[list[str]]:
    """Each `gh ...` (or `git ...`) invocation in a shell command line, as argv after it.
    `labels` collects every value the line gives AGENT_SIGNATURE."""
    tokens, calls, seg = _tokens(command), [], []
    for t in tokens + [";"]:
        if t in SEPARATORS or set(t) <= set(";&|()"):
            calls.extend(_unwrap(seg, tool, labels))
            seg = []
        else:
            seg.append(t)
    return calls


def command_of(call: dict) -> str:
    """The shell command a tool call carries, wherever the harness puts it; '' when it carries none."""
    for box in [call.get(k) for k in CALL_BOXES] + [call]:
        if isinstance(box, dict) and isinstance(box.get("command"), str):
            return box["command"]
    return ""


def main() -> int:
    try:
        call = json.load(sys.stdin)
    except json.JSONDecodeError:
        guard.record_seen("hook")
        return 0
    if not isinstance(call, dict):
        guard.record_seen("hook")
        return 0
    guard.record_seen("hook", call.get("cwd") or None)       # tools/agents/setup check reads this marker
    command, labels = command_of(call), []
    calls, git_calls = gh_calls(command, "gh", labels), gh_calls(command, "git")
    own = os.environ.get(IDENTITY_VAR, "").strip()
    bad = [v for v in labels if own and role_of(own) != "orchestrator" and identity_of(v) != identity_of(own)]
    if bad:
        print(f"identity guard: refused: this session is {own!r}, and the command sets {IDENTITY_VAR} to {bad[0]!r}",
              file=sys.stderr)
        return 2
    for argv in calls:
        why = guard.refusal(argv)
        if why:
            print(f"gh guard: refused `gh {' '.join(argv[:2])}`: {why}", file=sys.stderr)
            return 2
    for argv in git_calls:
        why = guard.git_refusal(argv)
        if why:
            print(f"git guard: refused `git {' '.join(argv[:3])}`: {why}", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

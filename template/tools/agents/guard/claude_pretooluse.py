#!/usr/bin/env python3
"""Claude Code PreToolUse hook: applies the gh guard's refusals to Bash commands.

Claude Code passes the tool call as JSON on stdin. Exit code 2 blocks the call
and shows stderr to the agent. ticket.py's own gh calls run in its own
process, not through the Bash tool, so they are never blocked here. Where policy blocks project hooks this never runs; the
PATH shim (guard/gh) is the route that works in every harness.
"""
import importlib.machinery
import importlib.util
import json
import shlex
import sys
from pathlib import Path

loader = importlib.machinery.SourceFileLoader("gh_guard", str(Path(__file__).with_name("gh")))
spec = importlib.util.spec_from_loader("gh_guard", loader)
guard = importlib.util.module_from_spec(spec)
loader.exec_module(guard)

SEPARATORS = {"&&", "||", ";", "|", "&", "(", ")", "\n"}


def gh_calls(command: str, tool: str = "gh") -> list[list[str]]:
    """Each `gh ...` (or `git ...`) invocation in a shell command line, as argv after it."""
    lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split = True
    tokens, calls, seg = list(lexer), [], []
    for t in tokens + [";"]:
        if t in SEPARATORS or set(t) <= set(";&|()"):
            words = list(seg)
            # skip leading VAR=value assignments and wrappers like `env` or `command`
            while words and (("=" in words[0] and not words[0].startswith("-")) or words[0] in ("env", "command", "exec")):
                words = words[1:]
            if words and Path(words[0]).name == tool:
                calls.append(words[1:])
            seg = []
        else:
            seg.append(t)
    return calls


def main() -> int:
    try:
        call = json.load(sys.stdin)
    except json.JSONDecodeError:
        guard.record_seen("hook")
        return 0
    if not isinstance(call, dict):
        guard.record_seen("hook")
        return 0
    guard.record_seen("hook", call.get("cwd") or None)       # setup.py check reads this marker
    if call.get("tool_name") != "Bash":
        return 0
    command = (call.get("tool_input") or {}).get("command", "")
    try:
        calls, git_calls = gh_calls(command), gh_calls(command, "git")
    except ValueError:
        return 0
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

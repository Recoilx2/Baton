"""setup: install, check and sync the agent system in a project (see README.md in this folder).

  survey     read-only: what this machine has for Baton and its extras
  install    run from the master copy: copy the template into a project
  check      run in a project: verify it (--quick for the session-start hook, --fix for mechanical fixes)
  smoke      launch a harness headless with a trivial job and check what it can do
  progress   read-only: is setup finished on origin (exit 0), or which step is next (3; 2 = can't tell)
  extras     list, enable or disable optional extras (project scope only)
  ci --write write .github/workflows/verify.yml from the example
  sync       pull a newer master contract (MINOR applies, MAJOR needs --accept-major)
  uninstall  remove what install recorded (never touches GitHub; you commit the result on a branch)

Standard library only. Never prints secret values; reports paths only.
"""
import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True   # a one-time program: leave no __pycache__ in the project

# `python3 tools/agents/setup` puts this folder first on sys.path; the package and harness.py live one up.
_agents = str(Path(__file__).resolve().parent.parent)
sys.path[:] = [_agents] + [p for p in sys.path if p and Path(p).resolve() != Path(__file__).resolve().parent]

from setup.checks import cmd_check    # noqa: E402
from setup.ci import cmd_ci           # noqa: E402
from setup.extras import cmd_extras   # noqa: E402
from setup.lifecycle import cmd_install, cmd_sync   # noqa: E402
from setup.progress import cmd_progress   # noqa: E402
from setup.smoke import cmd_smoke     # noqa: E402
from setup.survey import cmd_survey   # noqa: E402
from setup.uninstall import cmd_uninstall   # noqa: E402

COMMANDS = {"install": cmd_install, "check": cmd_check, "smoke": cmd_smoke, "survey": cmd_survey,
            "progress": cmd_progress, "uninstall": cmd_uninstall, "extras": cmd_extras, "ci": cmd_ci, "sync": cmd_sync}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="setup", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    proj = "the project's top-level folder (default: the current worktree if installed, else the main checkout)"
    s = sub.add_parser("install")
    s.add_argument("--project", required=True)
    s.add_argument("--verify")
    s.add_argument("--fix", action="store_true", help="also apply labels to GitHub")
    s = sub.add_parser("check")
    s.add_argument("--quick", action="store_true")
    s.add_argument("--project", help=proj)
    s.add_argument("--fix", action="store_true")
    s.add_argument("--harness")
    s.add_argument("--probe", action="store_true", help="run inside a harness: the smoke test's probe only")
    s.add_argument("--expect-signature")
    s.add_argument("--out")
    s = sub.add_parser("smoke", help="launch a harness headless with a trivial job and check what it can do")
    s.add_argument("--harness", required=True)
    s.add_argument("--project", help=proj)
    s.add_argument("--role", help="role in project.json roles: use its model_args and record its model and effort")
    s.add_argument("--command", help="headless command (JSON list or string, with {prompt}); default harness_commands")
    s.add_argument("--timeout", type=int, default=900)
    s.add_argument("--no-exit-probe", dest="exit_probe", action="store_false")
    s.add_argument("--exit-probe-timeout", type=int, default=120, help="seconds the invalid-flag launch may run")
    s.add_argument("--no-record", action="store_true", help="don't write the result into project.md")
    s = sub.add_parser("extras", help="list, enable or disable optional extras (project scope only)")
    s.add_argument("action", choices=["list", "enable", "disable"])
    s.add_argument("name", nargs="?")
    s.add_argument("--roles", help="comma-separated; default: the extra's usual roles")
    s = sub.add_parser("ci", help="write the pull_request verify workflow from its example")
    s.add_argument("--write", action="store_true", help="write .github/workflows/verify.yml")
    s.add_argument("--project", help=proj)
    s.add_argument("--verify", help="verify command (default: project.json verify_command)")
    s.add_argument("--setup-step", action="append", default=[], dest="setup_step",
                   help="a YAML step block for language setup, starting with `- uses:` or `- name:` "
                        "(any common indentation is removed); repeat for more steps")
    s = sub.add_parser("progress", help="read-only: is setup finished on origin? exit 0 yes, 3 no, 2 can't tell")
    s.add_argument("--project", help=proj)
    s = sub.add_parser("survey", help="read-only: what this machine has for Baton and its extras")
    s.add_argument("--os-release", default="/etc/os-release", help=argparse.SUPPRESS)
    s = sub.add_parser("uninstall", help="remove what install recorded (and nothing else); you commit the result")
    s.add_argument("--project", help=proj)
    s = sub.add_parser("sync")
    s.add_argument("--master")
    s.add_argument("--accept-major", action="store_true")
    a = p.parse_args(argv)
    return COMMANDS[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())

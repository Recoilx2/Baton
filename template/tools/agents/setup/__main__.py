"""setup: install, check and sync Baton in a project. `python3 tools/agents/setup -h` lists the commands; README.md says more."""
import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True   # a one-time program: leave no __pycache__ in the project

# Run as a folder, this one is first on sys.path; the package and harness.py live one up.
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


PROJ = dict(help="the project's top-level folder (default: the current worktree if installed, else the main checkout)")
FLAG = dict(action="store_true")
PARSERS = {   # command: (help, [(option, argparse keywords)])
    "install": ("copy the template into a project", [("--project", dict(required=True)), ("--verify", {}),
                                                     ("--fix", dict(FLAG, help="also apply labels to GitHub"))]),
    "check": ("verify a project (--quick: session start; --fix: mechanical fixes)",
              [("--quick", FLAG), ("--project", PROJ), ("--fix", FLAG), ("--harness", {}),
               ("--probe", dict(FLAG, help="run inside a harness: the smoke test's probe only")),
               ("--expect-signature", {}), ("--out", {})]),
    "smoke": ("run a harness headless on a trivial job and check what it can do",
              [("--harness", dict(required=True)), ("--project", PROJ),
               ("--role", dict(help="a role in project.json: use its model_args, record its model and effort")),
               ("--command", dict(help="headless command (JSON list or string, with {prompt}); default harness_commands")),
               ("--timeout", dict(type=int, default=900)), ("--no-exit-probe", dict(dest="exit_probe", action="store_false")),
               ("--exit-probe-timeout", dict(type=int, default=120)),
               ("--no-record", dict(FLAG, help="don't write the result into project.md"))]),
    "extras": ("list, enable or disable optional extras (project scope only)",
               [("action", dict(choices=["list", "enable", "disable"])), ("name", dict(nargs="?")),
                ("--roles", dict(help="comma-separated; default: the extra's usual roles"))]),
    "ci": ("write the pull_request verify workflow from its example",
           [("--write", dict(FLAG, help="write .github/workflows/verify.yml")), ("--project", PROJ),
            ("--verify", dict(help="verify command (default: project.json verify_command)")),
            ("--setup-step", dict(action="append", default=[], dest="setup_step",
                                  help="a YAML step block starting with `- uses:` or `- name:`; repeat for more"))]),
    "progress": ("is setup finished on origin? exit 0 yes, 3 no, 2 can't tell", [("--project", PROJ)]),
    "survey": ("what this machine has for Baton (read-only)", [("--os-release", dict(default="/etc/os-release", help=argparse.SUPPRESS))]),
    "uninstall": ("remove what install recorded; you commit the result", [("--project", PROJ)]),
    "sync": ("pull a newer master contract", [("--master", {}), ("--accept-major", FLAG)]),
}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="setup", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, (help_, options) in PARSERS.items():
        s = sub.add_parser(name, help=help_)
        for opt, kw in options:
            s.add_argument(opt, **kw)
    a = p.parse_args(argv)
    return COMMANDS[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())

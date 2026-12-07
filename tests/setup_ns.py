"""`setup` for the tests: the modules of template/tools/agents/setup/ read as one namespace.

Attribute reads find a name in whichever module defines it. To patch a name, patch the module
that uses it (`setup_ns.modules.guard`), because each module binds the names it imports.
"""
import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

AGENTS = Path(__file__).resolve().parent.parent / "template/tools/agents"
if str(AGENTS) not in sys.path:
    sys.path.insert(0, str(AGENTS))

NAMES = ("base", "project", "report", "gitignore", "tracked", "guard", "configs", "extras", "probes", "smoke",
         "checks", "ci", "survey", "progress", "lifecycle", "uninstall")
import harness  # noqa: E402

modules = SimpleNamespace(**{n: importlib.import_module(f"setup.{n}") for n in NAMES})


class _Setup:
    def __getattr__(self, name):
        for n in NAMES:
            mod = getattr(modules, n)
            if name in vars(mod):
                return vars(mod)[name]
        if hasattr(harness, name):
            return getattr(harness, name)
        raise AttributeError(name)


setup = _Setup()


def setup_source() -> str:
    """The text of every module of the package, for tests that read the code itself."""
    return "\n".join(p.read_text() for p in sorted((AGENTS / "setup").glob("*.py")))

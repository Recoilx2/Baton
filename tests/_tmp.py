"""Import first in every test module: all temp files of this process go under one root that is removed at exit.

The root is `baton-tests-<pid>-*` in the system temp dir. tempfile.tempdir and TMPDIR point at it, so child
processes (git, python, the tools under test) write there too. Each live run holds an exclusive flock on
`.lock` inside its root; a killed run leaves its root behind, and the next import removes any such root it can
lock (a pid says nothing across containers sharing /tmp). Where fcntl is missing the pid decides; a root
without a lock file is never swept (it is under construction, or not ours).
"""
import atexit
import os
import re
import shutil
import tempfile

try:
    import fcntl
except ImportError:             # not POSIX
    fcntl = None

LOCK_NAME = ".lock"
_SYSTEM = tempfile.gettempdir()
_ROOT_RE = re.compile(r"^baton-tests-(\d+)-")


def _running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _stale(path: str, pid: int) -> bool:
    lock = os.path.join(path, LOCK_NAME)
    if fcntl is None:
        return not _running(pid)
    if not os.path.exists(lock):
        return False                                            # no lock file: its owner may be mid-creation
    try:
        with open(lock) as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)       # released when `f` closes
            return True
    except OSError:
        return False


def sweep_stale(base: str = _SYSTEM) -> None:
    try:
        entries = list(os.scandir(base))
    except OSError:
        return
    for e in entries:
        m = _ROOT_RE.match(e.name)
        if m and e.is_dir(follow_symlinks=False) and _stale(e.path, int(m.group(1))):
            shutil.rmtree(e.path, ignore_errors=True)


sweep_stale()
_init = tempfile.mkdtemp(prefix="baton-tests-init-")          # a name the sweep never matches
_lock = open(os.path.join(_init, LOCK_NAME), "w")            # held for the process lifetime
if fcntl:
    fcntl.flock(_lock, fcntl.LOCK_EX)
ROOT = os.path.join(_SYSTEM, os.path.basename(_init).replace("init-", f"{os.getpid()}-", 1))
os.rename(_init, ROOT)                                       # locked before it takes the name the sweep looks for
tempfile.tempdir = ROOT
os.environ["TMPDIR"] = ROOT
def _cleanup():
    _lock.close()                                            # releases the flock; no ResourceWarning
    shutil.rmtree(ROOT, ignore_errors=True)


atexit.register(_cleanup)


# The tests' stand-in GitHub remote answers `git ls-remote` as an empty repo (install reads origin and stops when it can't).
_EMPTY = os.path.join(ROOT, "github.com", "o", "demo.git")       # its path still says github.com, as the check wants
import subprocess
os.makedirs(os.path.dirname(_EMPTY))
subprocess.run(["git", "init", "-q", "--bare", _EMPTY], check=True, capture_output=True)
os.environ["GIT_CONFIG_COUNT"] = "1"
os.environ["GIT_CONFIG_KEY_0"] = f"url.{_EMPTY}.insteadOf"
os.environ["GIT_CONFIG_VALUE_0"] = "https://github.com/o/demo.git"


# No test, and no process a test starts, may reach the real GitHub: `gh auth status` checks its token against
# api.github.com and spends the account's API quota. A stub `gh` goes first on PATH for the whole process (children
# inherit it). It answers `auth status` as "not logged in" and refuses anything else; a test that wants a working
# `gh` puts its own fake in front of this one.
STUB_GH_DIR = os.path.join(ROOT, "stub-gh-bin")
STUB_GH = os.path.join(STUB_GH_DIR, "gh")
os.makedirs(STUB_GH_DIR)
with open(STUB_GH, "w") as _f:
    _f.write('#!/bin/sh\n'
             'if [ "$1" = "auth" ] && [ "$2" = "status" ]; then\n'
             '  echo "You are not logged into any GitHub hosts. To log in, run: gh auth login" >&2\n'
             '  exit 1\n'
             'fi\n'
             'echo "baton tests: the real gh is not available here (stub gh got: $*); put a fake gh first on PATH" >&2\n'
             'exit 1\n')
os.chmod(STUB_GH, 0o755)
os.environ["PATH"] = STUB_GH_DIR + os.pathsep + os.environ.get("PATH", "")

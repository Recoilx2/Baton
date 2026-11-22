"""Import first in every test module: all temp files of this process go under one root that is removed at exit.

The root is `baton-tests-<pid>-*` in the system temp dir. tempfile.tempdir and TMPDIR point at it, so child
processes (git, python, the tools under test) write there too. A killed run leaves its root behind; the next
import removes any such root whose pid is no longer running.
"""
import atexit
import os
import re
import shutil
import tempfile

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


def sweep_stale(base: str = _SYSTEM) -> None:
    try:
        entries = list(os.scandir(base))
    except OSError:
        return
    for e in entries:
        m = _ROOT_RE.match(e.name)
        if m and e.is_dir(follow_symlinks=False) and not _running(int(m.group(1))):
            shutil.rmtree(e.path, ignore_errors=True)


sweep_stale()
ROOT = tempfile.mkdtemp(prefix=f"baton-tests-{os.getpid()}-")
tempfile.tempdir = ROOT
os.environ["TMPDIR"] = ROOT
atexit.register(shutil.rmtree, ROOT, ignore_errors=True)

"""`survey`: what this machine has for Baton and its extras. Read-only; installs nothing."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from harness import newest_match
from . import extras


def os_release(path: str = "/etc/os-release") -> dict:
    try:
        text = Path(path).read_text()
    except OSError:
        return {}
    return {k: v.strip().strip('"') for k, _, v in (l.partition("=") for l in text.splitlines()) if k}


def install_hint(rel: dict, packages: dict[str, str]) -> str:
    """The install line for this platform's package manager; `packages` maps manager to command."""
    ids = {rel.get("ID", "")} | set(rel.get("ID_LIKE", "").split())
    if sys.platform == "darwin":
        mgr = "brew"
    elif "alpine" in ids:
        mgr = "apk"
    elif ids & {"debian", "ubuntu"}:
        mgr = "apt"
    elif ids & {"fedora", "rhel", "centos"}:
        mgr = "dnf"
    else:
        mgr = ""
    return packages.get(mgr) or packages.get("", "see its website")


def survey_items(os_release_path: str = "/etc/os-release") -> list[tuple[str, str, str]]:
    """(status, item, detail) for every requirement; read-only, installs nothing."""
    rel = os_release(os_release_path)
    home = Path(os.path.expanduser("~"))
    which = shutil.which
    out: list[tuple[str, str, str]] = []

    def item(ok, name, found, hint):
        out.append(("OK", name, found) if ok else ("MISSING", name, hint))

    def hint(**pk):
        return "install: " + install_hint(rel, {"apk": pk.get("apk", ""), "apt": pk.get("apt", ""),
                                                "brew": pk.get("brew", ""), "dnf": pk.get("dnf", ""),
                                                "": pk.get("other", "see its website")})

    v = sys.version_info
    item(v >= (3, 9), "Python 3", f"{v.major}.{v.minor}.{v.micro}", f"found {v.major}.{v.minor}; need 3.9 or newer")
    item(which("git"), "git", which("git") or "", hint(apk="apk add git", apt="apt install git", brew="brew install git", dnf="dnf install git"))
    gh = which("gh")
    if not gh:
        out.append(("MISSING", "gh", hint(apk="apk add github-cli", apt="apt install gh", brew="brew install gh",
                                          dnf="dnf install gh")))
    else:
        r = subprocess.run([gh, "auth", "status"], capture_output=True, text=True)
        out.append(("OK", "gh", f"{gh}, logged in") if r.returncode == 0
                   else ("WARN", "gh", "installed but not logged in; install: gh auth login"))
    musl = "alpine" in {rel.get("ID", "")} | set(rel.get("ID_LIKE", "").split()) or "musl" in rel.get("ID", "")
    libc = "musl" if musl else ("n/a (macOS)" if sys.platform == "darwin" else "glibc")
    out.append(("OK", "libc", f"{libc}{' (' + rel['PRETTY_NAME'] + ')' if rel.get('PRETTY_NAME') else ''}"))

    bundled = newest_match(str(home / ".vscode-server/extensions/anthropic.claude-code-*/resources/native-binary/claude"))
    claude = which("claude") or (bundled if os.path.exists(bundled) else None)
    item(claude, "claude (Claude Code)", str(claude), "install: see https://claude.com/claude-code")
    oc = which("opencode")
    if oc:
        wrap = Path(oc).parent / "opencode-bin"
        out.append(("OK", "opencode", f"{oc}" + (f" (a wrapper; the binary is {wrap})" if wrap.exists() else "")))
    else:
        out.append(("MISSING", "opencode", "install: see https://opencode.ai (only if it is the implementer harness)"))

    key = extras.context7_key_state()
    out.append(("OK", "Context7 extra (CONTEXT7_API_KEY)", "is set") if key == "set"
               else ("WARN", "Context7 extra (CONTEXT7_API_KEY)", "set in a login shell but not in this session; "
                     "restart the session") if key == "login"
               else ("WARN", "Context7 extra (CONTEXT7_API_KEY)", "not set; works with lower limits; "
                     "set it in your shell profile (never in the repo)"))
    out.append(("OK", "DeepWiki extra", "needs nothing"))

    node, npx = which("node"), which("npx")
    item(node and npx, "Playwright extra (node and npx)", f"{node}, {npx}",
         "missing " + " and ".join(n for n, f in (("node", node), ("npx", npx)) if not f) + "; "
         + hint(apk="apk add nodejs npm", apt="apt install nodejs npm", brew="brew install node", dnf="dnf install nodejs npm"))
    system = [b for b in ("chromium", "chromium-browser") if which(b)]
    if musl:
        if system:
            out.append(("OK", "Playwright extra (browser)", f"musl: use the system {system[0]}: pass "
                        f"--executable-path {which(system[0])} --headless --no-sandbox (--no-sandbox is needed as root; "
                        "Playwright's own downloads are glibc builds; verified on Alpine with Chromium 156)"))
        else:
            out.append(("MISSING", "Playwright extra (browser)", "musl: Playwright's downloaded browsers are glibc "
                        "builds and can't run; " + hint(apk="apk add chromium", other="install chromium")))
    else:
        cache = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
        roots = [Path(cache)] if cache else [home / ".cache/ms-playwright", home / "Library/Caches/ms-playwright"]
        pw = next((str(r) for r in roots if r.is_dir() and any(r.glob("chromium*"))), None)
        chrome = next((which(b) for b in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser") if which(b)), None)
        found = pw or chrome
        item(found, "Playwright extra (browser)", f"{found}", "no Playwright browser or system Chrome; install: "
             "npx playwright install chromium")
    return out


def cmd_survey(a) -> int:
    items = survey_items(a.os_release)
    for status, name, detail in items:
        print(f"  {status:<8} {name}: {detail}")
    missing = sum(1 for s, *_ in items if s == "MISSING")
    print(f"{missing} missing, {sum(1 for s, *_ in items if s == 'WARN')} to look at. Read-only: nothing was "
          "installed. Any install is machine-wide; ask the owner before running one.")
    return 0
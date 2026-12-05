"""The architecture ratchet's tools in a dw checkout (ensure_arch_tools), shared by the code
pass (harness/passes/code.py, when it runs alone) and the loop driver, which runs it once before
each code item under its git lock (R17 1b): a pip install into the shared venv must never run
twice at once, and the ratchet's `ready` check fetches origin/develop into the checkout."""

import os
import subprocess
from pathlib import Path

from . import REPO

ARCH_RATCHET = REPO / "lib" / "arch_ratchet.py"


def _git_out(*args):
    p = subprocess.run(["git", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return p.stdout.strip() if p.returncode == 0 else ""


def _ratchet(cmd, co):
    p = subprocess.run(["python3", str(ARCH_RATCHET), cmd, co], capture_output=True, stdin=subprocess.DEVNULL)
    return p.returncode == 0


def _logged(argv, cwd, log):
    """<argv> in <cwd>, its output appended to the loop log; True on exit 0."""
    try:
        with open(log.path, "a", encoding="utf-8") as out:
            return subprocess.run(argv, cwd=cwd, stdout=out, stderr=out, stdin=subprocess.DEVNULL).returncode == 0
    except OSError:
        return False


def _stamp(path):
    try:
        return Path(path).read_text().rstrip("\n")
    except OSError:
        return ""


def ensure_arch_tools(co, log):
    """ensure_arch_tools: the architecture ratchet's tools in <co>'s venv
    (dw's dev extras, again whenever origin/develop's pyproject.toml moves)
    and the UI ratchet's (ui/node_modules). Warns, never blocks."""
    gitdir = _git_out("-C", co, "rev-parse", "--absolute-git-dir")

    def deps_current():  # ratchet_deps_current, read after `ready` has fetched
        return bool(gitdir) and _stamp(os.path.join(gitdir, "harnest-arch-deps")) == _git_out(
            "-C", co, "rev-parse", "-q", "--verify", "origin/develop:pyproject.toml"
        )

    if not (_ratchet("ready", co) and deps_current()) and _ratchet("active", co):
        py = os.path.join(co, "venv", "bin", "python")
        py = py if os.access(py, os.X_OK) else "python3"
        log.say(f"[loop] installing dw's dev extras for the architecture ratchet ({co})")
        if not _logged([py, "-m", "pip", "install", "-q", "-e", ".[dev]"], co, log):
            log.say(
                f"[loop] WARNING: pip install -e '.[dev]' failed in {co}; the ratchet will refuse hand-offs until it works"
            )
        want = _git_out("-C", co, "rev-parse", "-q", "--verify", "origin/develop:pyproject.toml")
        have = _git_out("-C", co, "hash-object", os.path.join(co, "pyproject.toml"))
        if want and want == have and _ratchet("ready", co):
            Path(gitdir, "harnest-arch-deps").write_text(want + "\n")
        else:
            log.say(
                f"[loop] WARNING: the architecture ratchet's tools are still not ready in {co} "
                "(checkout behind origin/develop, or install failed)"
            )
    if not _ratchet("active-ui", co):
        return
    want = _git_out("-C", co, "rev-parse", "-q", "--verify", "origin/develop:ui/package-lock.json")
    if not gitdir:
        return
    if (
        os.path.isfile(os.path.join(co, "ui", "node_modules", "eslint", "package.json"))
        and _stamp(os.path.join(gitdir, "harnest-ui-deps")) == want
    ):
        return
    log.say(f"[loop] installing the UI's tools for the UI architecture ratchet ({co})")
    if _logged(["npm", "ci", "--prefix", "ui"], co, log):
        Path(gitdir, "harnest-ui-deps").write_text(want + "\n")
    else:
        log.say(
            f"[loop] WARNING: npm ci --prefix ui failed in {co}; the UI ratchet will refuse hand-offs until it works"
        )

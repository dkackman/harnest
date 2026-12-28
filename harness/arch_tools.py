"""The architecture ratchet's tools in a dw checkout (ensure_arch_tools), shared by the code
pass (harness/passes/code.py, when it runs alone) and the loop driver, which runs it once before
each code item under its git lock (R17 1b), on its main thread: so every step is bounded (the
ratchet's `ready`/`active`, which fetch origin/develop, and the pip and npm installs) and, in the
driver, a child it tracks, which a signal or kill_children stops like any other."""

import contextlib
import os
import signal
import subprocess
from pathlib import Path

from . import REPO
from .gitops import SSH_COMMAND

ARCH_RATCHET = REPO / "lib" / "arch_ratchet.py"
# One `arch_ratchet.py ready|active|active-ui` call (each may fetch origin/develop)
RATCHET_TIMEOUT = 120
# One `pip install -e .[dev]` or `npm ci --prefix ui`
INSTALL_TIMEOUT = 300


def _git_out(*args):
    p = subprocess.run(["git", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return p.stdout.strip() if p.returncode == 0 else ""


def run_bounded(argv, cwd=None, timeout=None, out=None, track=None):
    """<argv> in its own process group, ssh told never to prompt (a fetch inside fails rather
    than waits), its group killed past <timeout>: its exit code, 124 when it timed out, 127 when
    it could not start. <out> takes stdout and stderr (else discarded). <track>, the driver,
    starts it under its children lock (`track.start_child(start)`, None when it is stopping:
    143) and forgets it after (`track.child_done(p)`), so a signal or kill_children reaches it."""
    env = os.environ.copy()
    env.setdefault("GIT_SSH_COMMAND", SSH_COMMAND)
    env["GIT_TERMINAL_PROMPT"] = "0"
    sink = out if out is not None else subprocess.DEVNULL

    def start():
        return subprocess.Popen(
            argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=sink, stderr=sink, start_new_session=True
        )

    try:
        p = track.start_child(start) if track is not None else start()
    except OSError:
        return 127
    if p is None:
        return 143
    try:
        return p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        return 124
    finally:
        if track is not None:
            track.child_done(p)


def _ratchet(cmd, co, track=None, timeout=RATCHET_TIMEOUT):
    return run_bounded(["python3", str(ARCH_RATCHET), cmd, co], timeout=timeout, track=track) == 0


def _logged(argv, cwd, log, track=None, timeout=INSTALL_TIMEOUT):
    """<argv> in <cwd>, its output appended to the loop log; True on exit 0. A timeout is logged."""
    try:
        with open(log.path, "a", encoding="utf-8") as out:
            rc = run_bounded(argv, cwd=cwd, timeout=timeout, out=out, track=track)
    except OSError:
        return False
    if rc == 124:
        what = " ".join(argv[2:] if argv[1:2] == ["-m"] else argv)
        log.say(f"[loop] WARNING: {what} timed out after {timeout}s in {cwd}; killed")
    return rc == 0


def _stamp(path):
    try:
        return Path(path).read_text().rstrip("\n")
    except OSError:
        return ""


def ensure_arch_tools(
    co, log, track=None, ratchet_timeout=RATCHET_TIMEOUT, install_timeout=INSTALL_TIMEOUT, run=None, ui=False
):
    """ensure_arch_tools: the architecture ratchet's tools in <co>'s venv
    (dw's dev extras, again whenever origin/develop's pyproject.toml moves)
    and the UI ratchet's (ui/node_modules). Warns, never blocks: a failed or
    timed-out install leaves the ratchet to refuse hand-offs (it fails closed
    on a missing tool). <track> and the timeouts: run_bounded. <ui>: the UI's tools whether or
    not the UI ratchet is on (it is only during a stabilization freeze): the UI review runs them.

    <run> (agent_clone.run at AGENT_USERS=all, R18 stage 2) runs every command in <co>
    instead, the ratchet's probes and the stamp writes too, each by path, never by cwd;
    only the stamp reads stay this process's own. Its children are not <track>ed."""

    def ratchet(cmd):
        if run is not None:
            return run(["python3", str(ARCH_RATCHET), cmd, co], timeout=ratchet_timeout).returncode == 0
        return _ratchet(cmd, co, track, ratchet_timeout)

    def logged(argv, by_path):
        if run is None:
            return _logged(argv, co, log, track, install_timeout)
        cp = run(by_path, timeout=install_timeout)
        try:
            with open(log.path, "a", encoding="utf-8") as out:
                out.write((cp.stdout or "") + (cp.stderr or ""))
        except OSError:
            pass
        if cp.returncode == 124:
            what = " ".join(by_path[2:] if by_path[1:2] == ["-m"] else by_path)
            log.say(f"[loop] WARNING: {what} timed out after {install_timeout}s in {co}; killed")
        return cp.returncode == 0

    def git_out(*args):
        if run is None:
            return _git_out(*args)
        p = run(["git", *args], timeout=ratchet_timeout)
        return p.stdout.strip() if p.returncode == 0 else ""

    def stamp(path, value):
        if run is None:
            Path(path).write_text(value + "\n")
        else:
            run(["sh", "-c", r'printf %s\\n "$1" > "$2"', "sh", value, path], timeout=ratchet_timeout)

    gitdir = git_out("-C", co, "rev-parse", "--absolute-git-dir")

    def deps_current():  # ratchet_deps_current, read after `ready` has fetched
        return bool(gitdir) and _stamp(os.path.join(gitdir, "harnest-arch-deps")) == git_out(
            "-C", co, "rev-parse", "-q", "--verify", "origin/develop:pyproject.toml"
        )

    if not (ratchet("ready") and deps_current()) and ratchet("active"):
        py = os.path.join(co, "venv", "bin", "python")
        py = py if os.access(py, os.X_OK) else "python3"
        log.say(f"[loop] installing dw's dev extras for the architecture ratchet ({co})")
        pip = [py, "-m", "pip", "install", "-q", "-e"]
        if not logged([*pip, ".[dev]"], [*pip, f"{co}[dev]"]):
            log.say(
                f"[loop] WARNING: pip install -e '.[dev]' failed in {co}; the ratchet will refuse hand-offs until it works"
            )
        want = git_out("-C", co, "rev-parse", "-q", "--verify", "origin/develop:pyproject.toml")
        have = git_out("-C", co, "hash-object", os.path.join(co, "pyproject.toml"))
        if want and want == have and ratchet("ready"):
            stamp(os.path.join(gitdir, "harnest-arch-deps"), want)
        else:
            log.say(
                f"[loop] WARNING: the architecture ratchet's tools are still not ready in {co} "
                "(checkout behind origin/develop, or install failed)"
            )
    if not ui and not ratchet("active-ui"):
        return
    want = git_out("-C", co, "rev-parse", "-q", "--verify", "origin/develop:ui/package-lock.json")
    if not gitdir:
        return
    if (
        os.path.isfile(os.path.join(co, "ui", "node_modules", "eslint", "package.json"))
        and _stamp(os.path.join(gitdir, "harnest-ui-deps")) == want
    ):
        return
    log.say(f"[loop] installing the UI's tools ({co})")
    if logged(["npm", "ci", "--prefix", "ui"], ["npm", "ci", "--prefix", os.path.join(co, "ui")]):
        # what was installed is the checkout's own lockfile's, which is behind develop's when the checkout is
        have = git_out("-C", co, "hash-object", os.path.join(co, "ui", "package-lock.json"))
        if want and want == have:
            stamp(os.path.join(gitdir, "harnest-ui-deps"), want)
        else:
            log.say(f"[loop] WARNING: the UI's tools in {co} are not origin/develop's: the checkout is behind it")
    else:
        log.say(
            f"[loop] WARNING: npm ci --prefix ui failed in {co}; the UI ratchet and the UI review can't run until it works"
        )

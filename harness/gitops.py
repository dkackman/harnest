"""git, as a subprocess (the test seam is a real git on throwaway repos)."""

import contextlib
import os
import signal
import subprocess
import threading

# A fetch over ssh must fail, not wait for a password or a dead host.
SSH_COMMAND = "ssh -o ConnectTimeout=10 -o BatchMode=yes"

# What stops a driver from outside.
STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
_HELD = 0  # how many uninterrupted() blocks are open


@contextlib.contextmanager
def uninterrupted():
    """A stop signal that comes while this is open is acted on when it closes. For a step that must
    finish once begun: a handler that raises would leave a landing half done, and SIGKILL the git it
    was waiting for (subprocess.run does that on any exception). git runs in a group of its own
    meanwhile, so a Ctrl-C at the terminal does not reach it either. Off the main thread, where no
    handler runs, it does nothing."""
    global _HELD
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    got, old = [], {}
    for s in STOP_SIGNALS:
        handler = signal.getsignal(s)
        if handler not in (signal.SIG_IGN, None):
            old[s] = handler
            signal.signal(s, lambda signum, _frame: got.append(signum))
    _HELD += 1
    try:
        yield
    finally:
        _HELD -= 1
        for s, handler in old.items():
            signal.signal(s, handler)
        if got:
            signal.raise_signal(got[0])


# R18: trees an agent user can write, each with the git environment Don's git must use there
# (pinned()). realpath(tree) -> env.
_PINNED = {}
_PIN_MX = threading.Lock()
# What a pinned call adds before the subcommand: nothing in the tree's reach runs as Don. git
# hands -c settings on to the git it runs in a nested repo; ignoreSubmodules=dirty keeps status
# and diff from running git in one at all (its config can name a filter), while a gitlink's
# own commit change still shows.
PIN_CONFIG = (
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "diff.ignoreSubmodules=dirty",
    "-c",
    "submodule.recurse=false",
)


@contextlib.contextmanager
def pinned(tree, gitdir, common):
    """While open, every git() run in <tree> or below it (by -C or cwd) uses <gitdir> and
    <common> for its repository, never the tree's own `.git`, which the tree's user could
    point at a repo whose config runs code (core.fsmonitor). Pass a gitdir found from Don's
    own metadata, never read from the tree."""
    tree = os.path.realpath(str(tree))
    env = {"GIT_DIR": str(gitdir), "GIT_COMMON_DIR": str(common), "GIT_WORK_TREE": tree}
    with _PIN_MX:
        _PINNED[tree] = env
    try:
        yield
    finally:
        with _PIN_MX:
            _PINNED.pop(tree, None)


# Pinned commands that look into a nested repo's working tree. The flag outranks a
# `submodule.<name>.ignore` in the tree's own .gitmodules, which outranks the config.
_LOOKS_IN = frozenset(("status", "diff", "diff-files", "diff-index"))


def _pinned_args(args):
    """<args> with --ignore-submodules=dirty after a _LOOKS_IN subcommand that names none."""
    i = 0
    while i < len(args) - 1 and args[i] in ("-C", "-c"):
        i += 2
    if i < len(args) and args[i] in _LOOKS_IN and not any(str(a).startswith("--ignore-submodules") for a in args):
        return (*args[: i + 1], "--ignore-submodules=dirty", *args[i + 1 :])
    return args


def _pin_for(where):
    if where is None or not _PINNED:
        return None
    w = os.path.realpath(str(where))
    with _PIN_MX:
        for tree, env in _PINNED.items():
            if w == tree or w.startswith(tree + os.sep):
                return env
    return None


def run_bounded(argv, cwd, timeout, env, on_timeout=None, label=None, check=False):
    """argv as a subprocess: text, captured, stdin closed, <env> (a dict, or None for os.environ).
    With a timeout it runs in its own process group (with ssh told to give up and never to
    prompt), and past the timeout <on_timeout>(pgid) kills the group (default: SIGKILL it) and
    the result is exit 124, stderr saying so (<label> names the command, default argv's first
    three words). Interrupted, it kills the group the same way and raises."""
    if timeout is None:
        return subprocess.run(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=check,
            start_new_session=bool(_HELD),
        )
    env = (env or os.environ).copy()
    env.setdefault("GIT_SSH_COMMAND", SSH_COMMAND)
    env["GIT_TERMINAL_PROMPT"] = "0"
    p = subprocess.Popen(
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        start_new_session=True,
    )

    def kill():
        if on_timeout:
            on_timeout(p.pid)
        else:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(p.pid, signal.SIGKILL)

    try:
        out, errs = p.communicate(timeout=timeout)
        rc = p.returncode
    except subprocess.TimeoutExpired:
        kill()
        try:
            out, errs = p.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            out, errs = "", ""
        rc = 124
        errs = (errs or "") + f"{label or ' '.join(argv[:3])}: timed out after {timeout}s\n"
    except BaseException:  # a stop: in its own group, it would outlive this process
        kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.wait(timeout=5)  # collect it, or a dead process still looks alive
        raise
    cp = subprocess.CompletedProcess(argv, rc, out or "", errs or "")
    if check:
        cp.check_returncode()
    return cp


def git(*args, cwd=None, check=False, timeout=None, env=None):
    """git <args>, with <env> (a dict) over os.environ. With a timeout it runs in its own process
    group (with ssh told to give up and never to prompt), and past the timeout the group is
    killed and the result is exit 124, stderr saying so. In a pinned() tree it runs with that
    tree's repository and with PIN_CONFIG."""
    pin = _pin_for(args[1] if args[:1] == ("-C",) and len(args) > 1 else cwd)
    argv = ["git", *PIN_CONFIG, *_pinned_args(args)] if pin else ["git", *args]
    env = {**os.environ, **(env or {}), **(pin or {})} if (env or pin) else None
    return run_bounded(argv, cwd, timeout, env, label=f"git {' '.join(args[:3])}", check=check)


def refresh_plugin_tree(src, tree, branch="develop", timeout=None, run_git=None, run=None):
    """A detached worktree of <src> at origin/<branch>, reset hard: the
    plugin the consumer roles load is the commit the server deploys, never
    whatever branch <src> has checked out. Returns its short commit, or
    None (leaving any existing tree alone) when the fetch fails. timeout
    bounds each git call. run_git (default git) runs them and run the mkdir:
    the injected runners of R18 stage 2."""
    src, tree = str(src), str(tree)
    g = run_git or git
    if g("-C", src, "fetch", "-q", "origin", branch, timeout=timeout).returncode != 0:
        return None
    if not os.path.exists(os.path.join(tree, ".git")):
        # A tree deleted by hand stays registered, and `worktree add` then
        # refuses the path for good; prune forgets it.
        g("-C", src, "worktree", "prune", timeout=timeout)
        if run is None:
            os.makedirs(os.path.dirname(tree) or ".", exist_ok=True)
        else:
            run(["mkdir", "-p", os.path.dirname(tree) or "."])
        if g("-C", src, "worktree", "add", "-q", "--detach", tree, f"origin/{branch}", timeout=timeout).returncode != 0:
            return None
    if g("-C", tree, "checkout", "-q", "--detach", "--force", f"origin/{branch}", timeout=timeout).returncode != 0:
        return None
    return g("-C", tree, "rev-parse", "--short", "HEAD", timeout=timeout).stdout.strip()

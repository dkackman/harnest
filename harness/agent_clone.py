"""Run a command in the agent clone (R18 stage 2).

At AGENT_USERS=all the code roles run as harnest-agent, and Don's own processes must never
run git, pip or npm in a tree that user can write. This is the one place that runs a command
there: as the agent (agent_user.wrap, an empty kept env so agent-exec's own env file supplies
the tokens), and directly as Don below `all`, where the clone is Don's. `git` is a drop-in for
gitops.git. Spec: docs/superpowers/specs/2026-12-17-r18-split-clones-design.md.
"""

import signal
import subprocess
import sys

from . import agent_user, gitops

ROLE = "implementer"


def user(environ=None):
    """The user the clone's commands run as: harnest-agent at `all`, else None (Don)."""
    return agent_user.user_for(ROLE, environ)


def run(argv, cwd=None, timeout=None, environ=None, check=False):
    """argv in the agent clone, text and captured. With a timeout it runs in its own process
    group; past it the group is killed (through sudo for the agent) and the result is exit
    124, stderr saying so."""
    u = user(environ)
    return gitops.run_bounded(
        agent_user.wrap(argv, ROLE, {}, environ=environ),
        # never the driver's own cwd: from a checkout the agent cannot read, sudo fails in getcwd
        cwd or "/",
        timeout,
        None,
        on_timeout=(lambda pgid: agent_user.kill_group(pgid, signal.SIGKILL, u)) if u else None,
        label=" ".join(map(str, argv[:3])),
        check=check,
    )


def run_bytes(argv, cwd):
    """argv in the agent clone, its output as bytes: a diff or a test's output need not be UTF-8."""
    return subprocess.run(agent_user.wrap(argv, ROLE, {}), cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True)


def git(*args, cwd=None, check=False, timeout=None, environ=None):
    """gitops.git's signature and result, run by run()."""
    return run(["git", *args], cwd=cwd, timeout=timeout, environ=environ, check=check)


def main(argv=None):
    """`run <cwd> [--] <argv...>`: the command's exit code and streams, for bash. The `--` is
    optional: consolidation.py --wrap takes the prefix as a REMAINDER, which cannot end in one."""
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) >= 3 and a[2] == "--":
        del a[2]
    if len(a) < 3 or a[0] != "run":
        print("usage: python3 -m harness.agent_clone run <cwd> [--] <argv...>", file=sys.stderr)
        return 2
    cp = run_bytes(a[2:], cwd=a[1])
    sys.stdout.buffer.write(cp.stdout)
    sys.stderr.buffer.write(cp.stderr)
    return cp.returncode if cp.returncode >= 0 else 128 - cp.returncode


if __name__ == "__main__":
    raise SystemExit(main())

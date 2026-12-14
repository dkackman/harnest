"""R18: run a session as an agent user, not as don.

`wrap` turns a session argv into `sudo -n -u <user> -H --preserve-env=<kept>
<AGENT_ROOT>/bin/agent-exec <argv>` when `AGENT_USERS` says the role's class
runs as its own user; `kill_group` stops such a session through the same
sudo, since don cannot signal another user's processes. Off (`AGENT_USERS`
unset, empty or 0), both are exactly what the drivers did before.

Code roles run as harnest-agent, consumer roles (who never read dw source)
as harnest-tester. A role outside CLASSES refuses to start once the knob is
on, so a new role is mapped on purpose, never by default. Spec:
docs/superpowers/specs/2026-12-14-r18-agent-users.md.
"""

import grp
import os
import pwd
import re
import shutil
import subprocess
from pathlib import Path

CODE, CONSUMER = "code", "consumer"
CLASSES = {
    **dict.fromkeys(("implementer", "lead", "curator", "reviewer", "delegate", "release", "retro"), CODE),
    **dict.fromkeys(("tester", "regression", "digest", "bench-tester", "judge"), CONSUMER),
}
MODES = ("0", CONSUMER, "all")
DEFAULT_ROOT = "/Users/Shared/harnest"

KEEP_PREFIXES = ("HARNEST_", "DW_", "CLAUDE_CODE_", "MCP_", "ANTHROPIC_", "GW_", "OLLAMA_")
KEEP_NAMES = frozenset(
    "SUITE_EDITS TICKET_REPO HARNESS_REPO SOURCE_DIR PLUGIN_TREE DEPLOYED_HEAD LOGS DAY_BUDGET_USD TERM LANG".split()
)
# Don's credentials and identity: never handed to an agent, even when named
# as a secret. The agent's own CLAUDE_CODE_OAUTH_TOKEN and GH_TOKEN come from
# its env file (agent-exec), never from Don's environment.
NEVER = frozenset("GH_TOKEN GITHUB_TOKEN CLAUDE_CODE_OAUTH_TOKEN SSH_AUTH_SOCK HOME USER LOGNAME PATH".split())
# A name that looks like a credential is dropped even under a kept prefix
# (ANTHROPIC_API_KEY, GW_TOKEN), unless the caller names it in `secrets`: a
# gateway session's ANTHROPIC_AUTH_TOKEN is the model env's, set on purpose.
SECRET = re.compile(r"TOKEN(?!S)|KEY|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH", re.I)
# The dw server's MCP token: the session's own access to its server, which
# its --mcp-config already carries (contract/run.py reads it from here).
SERVER_TOKEN = re.compile(r"DW_TOKEN(_[A-Z0-9_]+)?")


class UnmappedRole(Exception):
    pass


def _env(environ):
    return os.environ if environ is None else environ


def mode(environ=None):
    m = _env(environ).get("AGENT_USERS") or "0"
    if m not in MODES:
        raise ValueError(f"AGENT_USERS={m!r}: expected one of {', '.join(MODES)}")
    return m


def user_for(role, environ=None):
    """The user <role> runs as, or None for don. The role's class is its
    prefix before `:` or `#` (`tester:verify`, `lead#1573`)."""
    e = _env(environ)
    m = mode(e)
    if m == "0":
        return None
    prefix = re.split(r"[:#]", role, maxsplit=1)[0]
    cls = CLASSES.get(prefix)
    if cls is None:
        raise UnmappedRole(f"role {role!r} has no agent user (harness/agent_user.py CLASSES)")
    if cls == CODE and m != "all":
        return None
    if cls == CODE:
        return e.get("AGENT_USER_CODE") or "harnest-agent"
    return e.get("AGENT_USER_CONSUMER") or "harnest-tester"


def kept(env, secrets=()):
    """The names of <env> an agent session keeps, sorted: harness names by
    prefix or name, minus anything credential-shaped the caller did not name
    in <secrets>, minus NEVER whatever the caller says."""
    named = set(secrets)

    def keep(k):
        if k in NEVER:
            return False
        if not (k in KEEP_NAMES or k.startswith(KEEP_PREFIXES)):
            return False
        return k in named or SERVER_TOKEN.fullmatch(k) is not None or not SECRET.search(k)

    return sorted(k for k in env if keep(k))


def root(environ=None):
    return _env(environ).get("AGENT_ROOT") or DEFAULT_ROOT


def handoff_dir(user, environ=None):
    """Where the driver puts a session's prompt and --mcp-config files for
    <user> to read: the user's own directory, closed to the other agent."""
    return Path(root(environ)) / "handoff" / user


def _group_of(user):
    return grp.getgrgid(pwd.getpwnam(user).pw_gid).gr_name


def _chgrp(path, group):
    shutil.chown(path, group=group)


def hand_over(path, user, environ=None, chgrp=_chgrp, group_of=_group_of):
    """Move the driver-written file <path> where <user> can read it: into
    handoff_dir(user) (mode 0750, the user's primary group), as mode 0640 with
    that group. Don is in both agent groups, so he can chgrp to either; the
    other agent is in neither user's primary group. Returns the new path;
    for don (user None) the file stays where it is."""
    path = Path(path)
    if user is None:
        return path
    group = group_of(user)
    d = handoff_dir(user, environ)
    d.mkdir(parents=True, exist_ok=True)
    chgrp(d, group)
    d.chmod(0o750)
    dest = d / path.name
    shutil.move(str(path), str(dest))
    chgrp(dest, group)
    dest.chmod(0o640)
    return dest


def wrap(argv, role, env, environ=None, secrets=()):
    """<argv> as <role>'s user runs it; <argv> itself when that is don.
    <secrets>: credential names in <env> the session needs (see kept)."""
    user = user_for(role, environ)
    if user is None:
        return list(argv)
    return [
        "sudo",
        "-n",
        "-u",
        user,
        "-H",
        "--preserve-env=" + ",".join(kept(env, secrets)),
        f"{root(environ)}/bin/agent-exec",
        *argv,
    ]


def kill_group(pgid, sig, user, run=subprocess.run):
    """Signal process group <pgid>: directly for don's own sessions, through
    `sudo -u <user> kill` for an agent's (os.killpg would reach only sudo, and
    a KILL to sudo leaves the agent running). A group already gone is fine."""
    if user is None:
        try:
            os.killpg(pgid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        return
    try:
        run(
            ["sudo", "-n", "-u", user, "/bin/kill", f"-{int(sig)}", "--", f"-{pgid}"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass

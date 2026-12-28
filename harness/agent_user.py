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

import contextlib
import grp
import json
import os
import pwd
import re
import stat
import subprocess
import tempfile
import uuid
from pathlib import Path

CODE, CONSUMER = "code", "consumer"
CLASSES = {
    **dict.fromkeys(("implementer", "lead", "curator", "reviewer", "delegate", "release", "retro"), CODE),
    **dict.fromkeys(("tester", "regression", "digest", "bench-tester", "judge"), CONSUMER),
}
MODES = ("0", CONSUMER, "all")
DEFAULT_ROOT = "/Users/Shared/harnest"
# Where a tester drafts a script case (agents/tester/cases.md, guard.py's CONTRACT_DRAFTS).
CONTRACT_DRAFTS = "/tmp/dw-contract"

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


def recorded_mode(checkout, environ=None):
    """The AGENT_USERS a driver started without one takes, or "" to leave it unset (0). In
    AGENT_ROOT's checkout, the live loop's, that is what the loop driver last ran at
    (agent_users in logs/loop/state.json), else what scripts/loop.zsh remembered for the next
    start (logs/loop.settings, which its `forget` removes under a running loop), else loop.zsh's
    own default there, consumer. A launchd or dashboard start has no AGENT_USERS of its own, and
    must not run as don what the loop runs as an agent. A set value wins, and any other checkout
    is left alone. ValueError on a recorded value that is not a mode: never don by accident."""
    e = _env(environ)
    if e.get("AGENT_USERS"):
        return mode(e)
    checkout = os.path.realpath(checkout)
    if checkout != os.path.realpath(os.path.join(root(e), "harnest")):
        return ""
    logs = os.path.join(checkout, "logs")
    v = ""
    with contextlib.suppress(OSError, ValueError, AttributeError):
        with open(os.path.join(logs, "loop", "state.json"), encoding="utf-8") as f:
            v = str(json.load(f).get("agent_users") or "")
    if not v:
        with contextlib.suppress(FileNotFoundError), open(os.path.join(logs, "loop.settings"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("AGENT_USERS="):
                    v = line.rstrip("\n").partition("=")[2]
    v = v or CONSUMER
    if v not in MODES:
        raise ValueError(f"the loop's logs record AGENT_USERS={v!r}: expected one of {', '.join(MODES)}")
    return v


def adopt_recorded(checkout, say):
    """recorded_mode for a Python driver: puts it in this process's environment, saying so (the
    twin of providers.sh recorded_agent_users). ValueError as recorded_mode."""
    v = recorded_mode(checkout)
    if v and not os.environ.get("AGENT_USERS"):
        say(f"AGENT_USERS={v}, as the loop runs")
        os.environ["AGENT_USERS"] = v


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


def plugin_tree(server, environ=None):
    """The consumer sessions' plugin tree for <server> when agent users are on:
    AGENT_ROOT/plugins/<server>, an export (harness/plugin_export.py), never
    the dw clone. None when off: the sessions read the worktree as before."""
    if mode(environ) == "0":
        return None
    return os.path.join(root(environ), "plugins", server)


def handoff_dir(user, environ=None):
    """Where the driver puts a session's prompt and --mcp-config files for
    <user> to read: the user's own directory, closed to the other agent."""
    return Path(root(environ)) / "handoff" / user


# The group each default agent user's hand-overs are opened to. A user named
# by AGENT_USER_* that is not here only has to pass the membership check.
EXPECTED_GROUPS = {"harnest-agent": "harnest-code", "harnest-tester": "harnest-consumer"}


class HandOverError(Exception):
    pass


def checked_gid(user, me=None, pw=pwd, gr=grp):
    """<user>'s primary gid, if a file opened to that group reaches only
    <user> and <me> (don): never staff, the expected group for a default
    user, no other member, and no other account whose primary group it is.
    Anything else refuses (HandOverError): a misconfigured account must not
    open a prompt or an MCP token to someone else."""
    me = me or pwd.getpwuid(os.getuid()).pw_name
    try:
        gid = pw.getpwnam(user).pw_gid
        g = gr.getgrgid(gid)
    except KeyError as e:
        raise HandOverError(f"no account or group for {user!r}") from e
    if gid == 20 or g.gr_name == "staff":
        raise HandOverError(f"{user}'s primary group is staff: hand-overs would reach every local user")
    want = EXPECTED_GROUPS.get(user)
    if want and g.gr_name != want:
        raise HandOverError(f"{user}'s primary group is {g.gr_name}, not {want}")
    others = (set(g.gr_mem) | {p.pw_name for p in pw.getpwall() if p.pw_gid == gid}) - {user, me}
    if others:
        raise HandOverError(f"{g.gr_name} also reaches {', '.join(sorted(others))}")
    return gid


def _owned_dir(d, mode, owners, gid=None):
    """<d> as a real directory (never a symlink), owned by one of <owners>,
    created with <mode> if missing; refuses one that is not, or that others
    could write into when it should be closed."""
    created = True
    try:
        os.mkdir(d, mode)
    except FileExistsError:
        created = False
    st = os.lstat(d)
    if not stat.S_ISDIR(st.st_mode):
        raise HandOverError(f"{d} is not a directory (a symlink?)")
    if st.st_uid not in owners:
        raise HandOverError(f"{d} is owned by uid {st.st_uid}")
    if gid is not None:  # the user's own directory: set, never trusted as found
        os.chown(d, -1, gid, follow_symlinks=False)
        os.chmod(d, mode, follow_symlinks=False)
        st = os.lstat(d)
    elif created:
        os.chmod(d, mode)  # mkdir's mode went through the umask
        st = os.lstat(d)
    if stat.S_IMODE(st.st_mode) & 0o022:
        raise HandOverError(f"{d} can be written by its group or others")


def share_tree(path, user, gid_of=None):
    """Let <user> edit the working files of a tree the driver made for its
    session (a suite tree): <user>'s checked group, group write, setgid
    directories. Never the tree's git metadata: a `.git` entry is skipped,
    and the gitdir it names stays the driver's, mode 0755. An agent that can
    write a worktree's gitdir can point its `commondir` at a repository of
    its own, whose config (core.fsmonitor, ...) the driver's next git
    command there runs as don (checked 2026-12-14). The directories are not
    sticky: Claude Code saves by renaming a temp file over the target, which a
    sticky directory refuses for a don-owned file (harnest#445). So the agent
    can unlink the `.git` pointer and put a directory of its own there; the
    driver's git in the tree never reads it, since every call is pinned to the
    gitdir harnest's metadata names (gitops.pinned, suite_tree). A plain git
    run by hand in a kept tree does read it: inspect one with --git-dir.
    Symlinks are left alone."""
    gid = (gid_of or checked_gid)(user)
    for dirpath, dirs, files in os.walk(path):
        for d in list(dirs):
            if d == ".git" or os.path.islink(os.path.join(dirpath, d)):
                dirs.remove(d)
        os.chown(dirpath, -1, gid, follow_symlinks=False)
        os.chmod(dirpath, stat.S_IMODE(os.lstat(dirpath).st_mode) | 0o2070)
        for f in files:
            fp = os.path.join(dirpath, f)
            if f == ".git" or os.path.islink(fp):
                continue
            os.chown(fp, -1, gid, follow_symlinks=False)
            os.chmod(fp, stat.S_IMODE(os.lstat(fp).st_mode) | 0o060)


def hand_over(path, user, environ=None, gid_of=None):
    """A copy of the driver-written file <path> that <user> can read, in
    handoff_dir(user): a new file each call (O_EXCL|O_NOFOLLOW, never through
    a name planted there), mode 0640, the user's checked group, its group
    and mode set on the open file. The directories above it must be real,
    owned by don (or root), and closed to writes by others. The original
    stays: one MCP config serves sessions running at once; the caller
    removes the copy when its session ends. For don (user None) <path>
    itself."""
    path = Path(path)
    if user is None:
        return path
    gid = (gid_of or checked_gid)(user)
    me = os.getuid()
    base = Path(root(environ))
    os.makedirs(base.parent, exist_ok=True)
    _owned_dir(base, 0o755, (me, 0))
    _owned_dir(base / "handoff", 0o755, (me, 0))
    d = handoff_dir(user, environ)
    _owned_dir(d, 0o750, (me,), gid)
    dest = d / f"{uuid.uuid4().hex[:12]}.{path.name}"
    data = path.read_bytes()
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, data)
        os.fchown(fd, -1, gid)
        os.fchmod(fd, 0o640)
    finally:
        os.close(fd)
    return dest


@contextlib.contextmanager
def reading_room(name, user, environ=None, gid_of=None):
    """A temporary directory for what Don lays out for <user> to read and never write (a checkout
    of a past commit): under AGENT_ROOT, <user>'s checked group, 0750, removed afterwards. For
    don (user None) an ordinary temporary directory. Yields its real path."""
    if user is None:
        with tempfile.TemporaryDirectory(prefix=name + ".") as d:
            yield Path(os.path.realpath(d))
        return
    gid = (gid_of or checked_gid)(user)
    with tempfile.TemporaryDirectory(prefix=f".{name}.", dir=root(environ)) as d:
        os.chown(d, -1, gid, follow_symlinks=False)
        os.chmod(d, 0o2750)  # setgid: what is laid out in it is that group's too
        yield Path(os.path.realpath(d))


def open_drafts(path=CONTRACT_DRAFTS):
    """Make the script-case drafts folder one every session user can write, as
    /tmp is (1777: nobody replaces another's draft). It is shared by don's runs
    and harnest-tester's, and whoever came first made it 0755, so the other's
    drafts failed with EACCES (harnest#453). Returns why not, or ""."""
    try:
        with contextlib.suppress(FileExistsError):
            os.mkdir(path)
        st = os.lstat(path)
        if not stat.S_ISDIR(st.st_mode):
            return f"{path} is not a real directory"
        if st.st_uid not in (0, os.getuid()):  # its owner could replace any draft, sticky or not
            return f"{path} is owned by uid {st.st_uid}; remove it and restart the loop"
        if stat.S_IMODE(st.st_mode) != 0o1777:
            os.chmod(path, 0o1777, follow_symlinks=False)
    except OSError as e:
        return f"{path}: {e}"
    return ""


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
            env={"PATH": os.environ.get("PATH") or os.defpath},  # nothing of don's but where sudo is
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def _under_home(path):
    home = os.path.realpath(os.path.expanduser("~"))
    p = os.path.realpath(path)
    return p == home or p.startswith(home + os.sep)


def prepare(role, cwd, files, env, secrets=()):
    """For providers.sh's agent_prepare: (cwd, handed files, prefix words).
    Off, or a role that runs as don: (cwd, files, []). Else the cwd moved
    out of don's home, each file handed over, and the words to put before
    `claude`: `env -u <name>` for every name the session must not keep
    (names only, never a value in argv where ps shows it), then wrap's sudo
    prefix. Raises UnmappedRole, ValueError or HandOverError."""
    user = user_for(role, env)
    if user is None:
        return cwd, list(files), []
    handed = []
    try:
        for f in files:
            handed.append(str(hand_over(f, user, environ=env)))
    except BaseException:
        for h in handed:
            try:
                os.unlink(h)
            except OSError:
                pass
        raise
    keep = set(kept(env, secrets)) | {"PATH"}
    unset = [w for k in sorted(env) if k not in keep for w in ("-u", k)]
    prefix = (["env", *unset] if unset else []) + wrap([], role, env, environ=env, secrets=secrets)
    return (root(env) if _under_home(cwd) else cwd), handed, prefix


def main(argv=None):
    """`prepare [--secrets A,B] <role> <cwd> [file...]`: prints the cwd, one
    handed path per file, `--`, then one prefix word per line; exit 3 when
    the session must not start. `kill <pgid> <sig> <user>`: kill_group (an
    empty user is don). `recorded <checkout>`: recorded_mode. `read <dir> <file>`: the text of a
    file an agent user wrote in <dir>, or exit 1 (suite_tree.read_in). Used by the bash drivers."""
    import sys

    a = list(sys.argv[1:] if argv is None else argv)
    if a[:1] == ["kill"] and len(a) == 4:
        kill_group(int(a[1]), int(a[2]), a[3] or None)
        return 0
    if a[:1] == ["read"] and len(a) == 3:
        from .suite_tree import read_in

        try:
            sys.stdout.write(read_in(a[1], a[2]))
        except (OSError, UnicodeDecodeError) as e:
            print(f"agent_user: {a[2]}: {e}", file=sys.stderr)
            return 1
        return 0
    if a[:1] == ["recorded"] and len(a) == 2:
        try:
            print(recorded_mode(a[1]))
        except (ValueError, OSError) as e:
            print(f"agent_user: {e}", file=sys.stderr)
            return 3
        return 0
    if a[:1] == ["prepare"]:
        a = a[1:]
        secrets = []
        if a[:1] == ["--secrets"]:
            secrets = [s for s in a[1].split(",") if s]
            a = a[2:]
        if len(a) < 2:
            print("usage: prepare [--secrets A,B] <role> <cwd> [file...]", file=sys.stderr)
            return 2
        try:
            cwd, handed, prefix = prepare(a[0], a[1], a[2:], dict(os.environ), secrets)
        except (UnmappedRole, ValueError, HandOverError) as e:
            print(f"agent_user: {e}", file=sys.stderr)
            return 3
        print("\n".join([cwd, *handed, "--", *prefix]))
        return 0
    print("usage: python3 -m harness.agent_user prepare|kill|recorded|read ...", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

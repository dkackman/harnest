"""One claude session, the way every driver runs one: a port of
providers.sh's run_claude_session, plus the per-role flag tables it is
handed (CONSUMER_PERMISSION_FLAGS and friends).

The argv is the bash drivers' argv, word for word (`claude -p <prompt>
--append-system-prompt-file <file> --output-format stream-json --verbose
<session flags> <role flags>`), so the offline stub and every flag
assertion keep working; tests/py/test_session.py checks it against the
bash it replaces. The Agent SDK would be a second implementation of
run() behind this module (R8 phase 7), not a change to its callers.

Unlike the bash, the session runs in its own process group, and a driver
that is stopped takes the whole group down with it: a SIGTERM to a bash
driver waits on its foreground pipeline, and a `claude -p` it started could
outlive it, reparented.
"""

import atexit
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time

from . import REPO, agent_user, gitops, outcome, spend
from .log import ts
from .stream import Renderer

HOOKS = REPO / "agent-settings" / "hooks"
STREAM_FLAGS = ["--output-format", "stream-json", "--verbose"]
ISOLATION_FLAGS = ["--setting-sources", "project,local"]
CONSUMER_TOOLS = "Bash,Read,Edit,Write,Glob,Grep,ToolSearch,Skill,TodoWrite"


def base_env(environ=None):
    """What sourcing providers.sh exports to every driver's children."""
    e = dict(os.environ if environ is None else environ)
    e["HARNEST_HOOKS"] = str(HOOKS)
    e["HARNEST_ROOT"] = str(REPO)
    e["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    # ${X:-default}: an empty value takes the default too.
    for k, default in (
        ("MCP_TOOL_TIMEOUT", "1900000"),
        ("CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT", "1900000"),
        ("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS", "1800000"),
    ):
        e[k] = e.get(k) or default
    # The caller sets these for the sessions that may edit a suite file (session_env): a tree the
    # driver made for one of them is no other session's to be told of.
    e["SUITE_EDITS"] = "0"
    e.pop("HARNEST_SESSION_TREE", None)
    e.pop("HARNEST_SESSION_BASE", None)
    return e


def guard_settings(role):
    """The --settings JSON installing guard.py for <role>, as jq -nc prints
    it. `$HARNEST_HOOKS` stays literal: the hook's shell expands it."""
    # A consumer's run_workflow, rerun_job and save_workflow go through the guard too: a tester
    # bench replay (HARNEST_BENCH_DENY) cannot start what its server cannot hold.
    matcher = {
        "consumer": "Bash|Edit|Write|mcp__.*__(run_workflow|rerun_job|save_workflow)",
        "lead": "Bash|Edit|Write",
    }.get(role, "Bash")
    hooks = {
        "PreToolUse": [
            {
                "matcher": matcher,
                "hooks": [{"type": "command", "command": f'python3 "$HARNEST_HOOKS/guard.py" {role}', "timeout": 30}],
            }
        ]
    }
    if role == "consumer":
        # the size of every MCP reply as delivered (harnest#422; providers.sh)
        hooks["PostToolUse"] = [
            {
                "matcher": "mcp__.*",
                "hooks": [{"type": "command", "command": 'python3 "$HARNEST_HOOKS/reply_size.py"', "timeout": 10}],
            }
        ]
    return json.dumps({"hooks": hooks}, separators=(",", ":"))


# Where the consumer's Write and Edit are allowed; dontAsk denies the rest
# (providers.sh says why each is spelled as it is).
CONSUMER_WRITABLE = (
    "regression-suite-*.md",
    "contract/cases/*.json",
    "regression-perf/**",
    "qa-bible.md",
    # git-ignored, so only in the harness checkout: a tester in a suite tree
    # writes it by its absolute path (`//` + the path)
    f"/{REPO}/qa-bible.md",
    "/tmp/**",
    "//tmp/**",
    "/private/tmp/**",
    "//private/tmp/**",
)


# No agent reads or replaces the release marker key (lib/release_mac.py, harnest#140).
RELEASE_KEY_RULES = tuple(f"{tool}(~/.config/harnest/**)" for tool in ("Read", "Write", "Edit"))
# Don's installed plugin copies: never the plugin under test (providers.sh, harnest#416).
CONSUMER_PLUGIN_CACHE_RULES = ("Read(~/.claude/plugins/**)",)


def consumer_permission_flags(mcp_name="dw", deny=("delete_model", "update_diffusers")):
    """CONSUMER_PERMISSION_FLAGS: the tester's and the regression agent's
    fence (providers.sh says why each entry is there)."""
    return [
        "--settings",
        guard_settings("consumer"),
        "--permission-mode",
        "dontAsk",
        "--allowedTools",
        f"mcp__{mcp_name}__*",
        "ToolSearch",
        "Skill",
        "TodoWrite",
        "Read",
        "Glob",
        "Grep",
        *[f"{tool}({path})" for path in CONSUMER_WRITABLE for tool in ("Write", "Edit")],
        "Write(//tmp/dw-ui-*.json)",
        "Bash(gh issue *)",
        "Bash(date *)",
        "Bash(file *)",
        "Bash(wc *)",
        "Bash(git log *)",
        "Bash(git status*)",
        "Bash(git diff *)",
        "Bash(git show *)",
        # by full path: a session cwd may be a worktree whose copy it can write (guard.py refuses ./scripts/)
        f"Bash({REPO}/scripts/file-advisory.sh *)",
        f"Bash({REPO}/scripts/perf-check.sh *)",
        f"Bash(node {REPO}/tools/ui-check/ui-check.mjs /tmp/dw-ui-*.json)",
        f"Bash(python3 {REPO}/contract/run.py --cases-dir /tmp/dw-contract *)",
        f"Bash(python3 {REPO}/tools/dw-setup/dw-setup.py /tmp/dw-setup-*.json)",  # harnest#458
        "--disallowedTools",
        *[f"mcp__{mcp_name}__{t}" for t in deny],
        *RELEASE_KEY_RULES,
        *CONSUMER_PLUGIN_CACHE_RULES,
    ]


def mcp_config(name, url, token):
    """--mcp-config for one HTTP MCP server with a Bearer token: the path of a
    0600 file, logs/.mcp.<pid>.<random>.json (one per call: a fleet builds one
    per server in a single process). The token is in the file, never in argv,
    where ps shows it; mkstemp creates it O_EXCL, and it is removed at exit."""
    logs = REPO / "logs"
    logs.mkdir(exist_ok=True)
    fd, path = tempfile.mkstemp(dir=logs, prefix=".mcp.%d." % os.getpid(), suffix=".json")
    doc = {"mcpServers": {name: {"type": "http", "url": url, "headers": {"Authorization": "Bearer " + token}}}}
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(doc, separators=(",", ":")) + "\n")
    atexit.register(_rm_quiet, path)
    return path


def _rm_quiet(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def _kill_group(proc):
    """TERM the session's process group, KILL it 10 s later. A session started
    as an agent user (proc.agent_user, R18) is signalled through `sudo -u
    <user> kill`: don cannot signal its processes, and a KILL to the sudo in
    front of it would leave the session running."""
    user = getattr(proc, "agent_user", None)
    if user is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            return
    else:
        agent_user.kill_group(proc.pid, signal.SIGTERM, user)
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        agent_user.kill_group(proc.pid, signal.SIGKILL, user)
        proc.wait()


# The argv flags whose value is a driver-written file the session reads: handed
# over to an agent user's own directory before the session starts (R18).
HANDED_FLAGS = ("--append-system-prompt-file", "--mcp-config")


def _inline_json(flag, value):
    """--mcp-config also takes the JSON itself, not a file: nothing to hand over."""
    return flag == "--mcp-config" and value.lstrip().startswith("{")


def as_agent(argv, env, cwd, role, secrets=()):
    """(argv, env, cwd, user, handed) for one session of <role> (R18). Off,
    or for a role that runs as don: everything as given, user None. Else:
    argv wrapped in `sudo -n -u <user>`; each HANDED_FLAGS file copied where
    the user can read it (the caller removes <handed> afterwards), and an
    HARNEST_MCP_CONFIG that names one pointed at its copy; env cut to
    what agent_user.kept allows, plus PATH to find sudo, since macOS's stock
    sudoers passes SSH_AUTH_SOCK through whatever --preserve-env says; and a
    cwd inside don's home, which the agent cannot enter, moved to AGENT_ROOT.
    Raises agent_user.UnmappedRole, ValueError (a bad AGENT_USERS) or
    agent_user.HandOverError: the caller does not start the session."""
    user = agent_user.user_for(role)
    if user is None:
        return list(argv), env, cwd, None, []
    out, handed, copies = list(argv), [], {}
    try:
        for i in range(len(out) - 1):
            if out[i] in HANDED_FLAGS and not _inline_json(out[i], out[i + 1]):
                h = agent_user.hand_over(out[i + 1], user)
                handed.append(h)
                copies[out[i + 1]] = str(h)
                out[i + 1] = str(h)
    except BaseException:
        _remove(handed)
        raise
    keep = {k: env[k] for k in agent_user.kept(env, secrets)}
    if keep.get("HARNEST_MCP_CONFIG") in copies:  # ui-check reads the token there; the original is don's, 0600
        keep["HARNEST_MCP_CONFIG"] = copies[keep["HARNEST_MCP_CONFIG"]]
    keep["PATH"] = env.get("PATH") or os.defpath
    if agent_user._under_home(cwd):
        cwd = agent_user.root()
    return agent_user.wrap(out, role, env, secrets=secrets), keep, cwd, user, handed


def _remove(paths):
    for p in paths:
        _rm_quiet(p)


# Every claude process a session in this driver has running. Threads run
# sessions in parallel (the fleet's lanes), and only the main thread gets
# SIGTERM: kill_all() at exit takes every one of them down, not just the
# main thread's.
_LIVE = set()
_LIVE_LOCK = threading.Lock()


_STOPPING = threading.Event()  # set by shutdown(): no session starts again in this process


def kill_all():
    with _LIVE_LOCK:
        procs = list(_LIVE)
    for p in procs:
        if p.poll() is None:
            _kill_group(p)


def shutdown():
    """kill_all, and no session starts after it: a killed one is otherwise tried again by its own
    thread (_run_attempts) half a minute later, in a tree the driver is landing by then. An agent
    session's whole group is gone when this returns, background processes too."""
    _STOPPING.set()
    with _LIVE_LOCK:
        procs = list(_LIVE)
    kill_all()
    for p in procs:
        if getattr(p, "agent_user", None):
            agent_user.kill_group(p.pid, signal.SIGKILL, p.agent_user)


atexit.register(kill_all)


class Watchdog:
    """Kills a session that has gone quiet, so the driver's own recovery
    (sleep through a rejected rate limit, retry a died session) runs. A
    session can stall without exiting: on 2026-10-18 a fleet lane's session
    got a rejected five-hour limit mid-run (overage=true) and sat silent,
    holding the run, until it was killed by hand. How long is too quiet
    depends on what the session is doing:
    - after a rejected rate limit: SESSION_REJECTED_STALL_SECS (120);
    - with a tool call in flight: SESSION_TOOL_STALL_SECS (2400), since
      dw's wait_for_job blocks up to 1800 s with nothing to say;
    - otherwise (the model's own turn): SESSION_STALL_SECS (900).
    0 turns a limit off."""

    def __init__(self, proc, say, clock=time.monotonic, limits=None, kill=None, watch=True):
        self.proc, self.say, self.clock = proc, say, clock
        self.kill = kill or _kill_group
        self.last = clock()
        self.open_tools = 0
        self.rejected = False
        self.killed = None
        self.limits = limits or {
            k: int(os.environ.get(k) or d)
            for k, d in (
                ("SESSION_STALL_SECS", 900),
                ("SESSION_TOOL_STALL_SECS", 2400),
                ("SESSION_REJECTED_STALL_SECS", 120),
            )
        }
        self.stop = threading.Event()
        if watch:
            threading.Thread(target=self._watch, daemon=True).start()

    def saw(self, line):
        self.last = self.clock()
        if line.startswith("> "):
            self.open_tools += 1
        elif line.startswith("< ") and self.open_tools:
            self.open_tools -= 1
        elif line.startswith("rate-limit: status=rejected"):
            self.rejected = True
        elif line.startswith("· ctx="):
            self.rejected = False  # the model answered after all

    def limit(self):
        if self.rejected:
            return "SESSION_REJECTED_STALL_SECS", "after a rejected rate limit"
        if self.open_tools:
            return "SESSION_TOOL_STALL_SECS", "with a tool call in flight"
        return "SESSION_STALL_SECS", "on the model's turn"

    def check(self):
        """Kills the session when it has been quiet too long; True if it did."""
        knob, what = self.limit()
        secs = self.limits[knob]
        quiet = self.clock() - self.last
        if not secs or quiet < secs or self.proc.poll() is not None:
            return False
        self.killed = f"no output for {int(quiet)}s {what} ({knob}={secs}); stopping it"
        self.say(self.killed)
        self.kill(self.proc)
        return True

    def _watch(self):
        while not self.stop.wait(5):
            if self.check():
                return


def mcp_status(flags, *, env, cwd, timeout=60, name="dw", exe="claude", role=None):
    """<name>'s status ("connected", "failed", ...) in the init event of a
    `claude -p` started with these flags, or None when no init names it in
    <timeout> seconds. The session is stopped at its init, before it does any
    work: the fleet's preflight that a session, not just this process, can
    reach the server (harnest#419)."""
    import selectors

    argv = [exe, "-p", "HARNEST-PREFLIGHT: reply ok", *STREAM_FLAGS, *flags]
    user, handed = None, []
    if role is not None:
        try:
            argv, env, cwd, user, handed = as_agent(argv, env, cwd, role)
        except (agent_user.UnmappedRole, agent_user.HandOverError, ValueError):
            return None
    try:
        p = subprocess.Popen(
            argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, start_new_session=True,
        )  # fmt: skip
    except OSError:
        _remove(handed)
        return None
    sel = selectors.DefaultSelector()
    sel.register(p.stdout, selectors.EVENT_READ)
    deadline, buf, found = time.time() + timeout, b"", None
    try:
        while found is None and time.time() < deadline:
            if not sel.select(max(0.0, deadline - time.time())):
                break
            chunk = os.read(p.stdout.fileno(), 65536)
            if not chunk:
                break
            buf += chunk
            *lines, buf = buf.split(b"\n")
            for line in lines:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("type") == "system" and e.get("subtype") == "init":
                    found = next((s.get("status") for s in e.get("mcp_servers") or [] if s.get("name") == name), "")
                    break
    finally:
        sel.close()
        agent_user.kill_group(p.pid, signal.SIGKILL, user)
        p.wait()
        p.stdout.close()
        _remove(handed)
    return found or None


def _attempt(argv, cwd, env, label, jsonl, logfile, last, log, on_line=None, user=None):
    """One claude process: raw events to <jsonl>, the rendering to
    <logfile> and <last>, and prefixed [label] to the loop log and stdout.
    <on_line>, if given, sees each rendered line as it arrives (the fleet's
    live progress). Returns claude's exit status."""
    r = Renderer()
    prefix = f"[{label}] "
    # started and listed in one step, so shutdown() misses none
    with gitops.uninterrupted(), _LIVE_LOCK:
        if _STOPPING.is_set():
            raise OSError("not started: the driver is stopping")
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        proc.agent_user = user  # _kill_group signals an agent's session through sudo
        _LIVE.add(proc)
    dog = Watchdog(proc, lambda m: log.say(f"[{label}] {m}"))
    try:
        with (
            open(jsonl, "ab") as jf,
            open(logfile, "a", encoding="utf-8") as lf,
            open(last, "a", encoding="utf-8") as sf,
        ):
            for raw in proc.stdout:
                jf.write(raw)
                jf.flush()
                line = raw.decode("utf-8", errors="replace")
                if line.endswith("\n"):
                    line = line[:-1]
                for out in r.feed(line):
                    dog.saw(out)
                    lf.write(out + "\n")
                    sf.write(out + "\n")
                    lf.flush()
                    sf.flush()
                    tagged = "".join(prefix + part + "\n" for part in out.split("\n"))
                    log.append(tagged)
                    sys.stdout.write(tagged)
                    sys.stdout.flush()
                    if on_line:
                        on_line(out)
        return proc.wait()
    finally:
        dog.stop.set()
        if proc.poll() is None:
            _kill_group(proc)
        if getattr(proc, "agent_user", None):
            # R18: what an agent session left running in its group (a background shell) is
            # gone before the driver lands the session's tree
            agent_user.kill_group(proc.pid, signal.SIGKILL, proc.agent_user)
        with _LIVE_LOCK:
            _LIVE.discard(proc)


def stop_on_sigterm():
    """SIGTERM becomes a normal exit (status 143), so the finally that
    takes a running session's process group down with the driver runs.
    Python's default SIGTERM ends the process without it, and the session,
    in its own group, would outlive the driver: a stopped requirements run
    left one going on 2026-10-18. Called by run(); a handler a driver set
    itself is left alone."""
    try:
        if signal.getsignal(signal.SIGTERM) is signal.SIG_DFL:
            signal.signal(signal.SIGTERM, _sigterm)
    except ValueError:  # not the main thread: the caller owns signals
        pass


def _sigterm(*_):
    sys.exit(143)


def stop_once():
    """For a driver with work to land when it is stopped (R18's suite trees): the first SIGTERM,
    SIGHUP or SIGINT becomes an exit (128 + the signal), and later ones are ignored, so none cuts
    short the stopping of its sessions or the landing after it. One ignored already (nohup) stays so."""

    def stop(signum, _frame):
        for s in gitops.STOP_SIGNALS:
            signal.signal(s, signal.SIG_IGN)
        sys.exit(128 + signum)

    for s in gitops.STOP_SIGNALS:
        if signal.getsignal(s) is not signal.SIG_IGN:
            signal.signal(s, stop)


def run(
    label,
    logname,
    cwd,
    prompt_file,
    prompt,
    flags,
    *,
    model_env,
    session_env,
    logs,
    last,
    log,
    header=None,
    retry_pause=None,
    sleep=time.sleep,
    on_line=None,
    clock=time.time,
    role=None,
):
    """run_claude_session: one fresh `claude -p` session, retried once if it
    died before its result, asleep through a rejected rate limit. Never
    raises on the session's own failure; the outcome is read from <last>
    (outcome.ok / ran / died), as the bash callers do. Returns each
    attempt's (start, end) by <clock>: the retry pause and a rate-limit
    sleep fall between them, in neither. <role> picks the agent user it runs
    as under AGENT_USERS (R18); by default the label's prefix."""
    stop_on_sigterm()
    if retry_pause is None:
        retry_pause = int(os.environ.get("SESSION_RETRY_PAUSE_SECS") or 30)
    argv = ["claude", "-p", prompt, "--append-system-prompt-file", str(prompt_file), *STREAM_FLAGS, *flags]
    env = model_env.apply(base_env())
    env.update(session_env)
    try:
        # the model env's own credentials (a gateway's token) are the session's
        argv, env, cwd, user, handed = as_agent(
            argv, env, cwd, role or label, secrets=list(getattr(model_env, "set", None) or {})
        )
    except (agent_user.UnmappedRole, agent_user.HandOverError, ValueError) as e:
        open(last, "w").close()
        log.say(f"[{label}] not started: {e}")
        now = clock()
        return [(now, now)]
    try:
        return _run_attempts(
            argv, cwd, env, label, logname, logs, last, log, header, model_env, retry_pause, sleep, on_line, clock, user
        )
    finally:
        _remove(handed)


def _run_attempts(
    argv, cwd, env, label, logname, logs, last, log, header, model_env, retry_pause, sleep, on_line, clock, user
):
    attempts = []
    for attempt in (1, 2):
        open(last, "w").close()
        log.say(f"=== {ts()} {header or label} ({model_env.label}){' retry' if attempt > 1 else ''} ===")
        start = clock()
        try:
            rc = _attempt(
                argv,
                cwd,
                env,
                label,
                os.path.join(logs, f"{logname}.jsonl"),
                os.path.join(logs, f"{logname}.log"),
                last,
                log,
                on_line,
                user,
            )
        except OSError as e:
            log.say(f"[{label}] {e}")
            rc = 1
        attempts.append((start, clock()))
        spend.record(logs, label, last)
        if rc != 0:
            log.say(f"[{label}] session failed, continuing")
        if outcome.sleep_if_rate_limited(last, log.say):
            if attempt == 2:
                break
            log.say(f"[{label}] the rate limit turned the session away; running it again")
            continue
        if not outcome.died(last) or attempt == 2:
            break
        log.say(f"[{label}] session ended without a result; retrying once in {retry_pause}s")
        sleep(retry_pause)
    return attempts

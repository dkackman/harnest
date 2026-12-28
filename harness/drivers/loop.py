"""The R17 loop driver: one process drives every loop server (lem, mini-ai).

    python3 -m harness.drivers.loop [--servers lem,mini-ai] [--only QUEUE[,QUEUE]] [--once]

It replaces run-loop.sh's serial cycle with an event loop
(docs/superpowers/specs/2026-11-18-loop-scheduler-design.md). Each wake it
reads every server's board (lib/board.sh, lib/classify.jq), turns the ready
rows into work items (harness/board.py) and starts what harness/scheduler.py
says may run now: GPU sessions (verify, answer, closures, the standing task)
on the server's gpu slot, code and review sessions on minid's `free` slots,
side by side. Each item is one pass of run-loop.sh for one issue
(lib/run-item.sh, phase 1a), started by Runner, the seam phase 1b replaces
pass by pass. The driver:

- holds each server's .driver.lock<sfx> (owner "run-loop", which the bash
  passes and the other drivers read) and releases it when that server stops;
- owns every deploy: when a verify waits on a fix the server doesn't run
  (harness/deploy_policy.py), it stops handing out that server's gpu slot,
  waits for the running gpu sessions, deploys, preflights, and goes on;
- runs the nightly regression the same way, holding every gpu slot;
- gives each suite writer (tester, curator) its own harnest tree
  (harness/suite_tree.py) and lands it after the session;
- pauses every dispatch on a rejected rate limit, since every session shares
  the account;
- writes logs/loop/state.json (harness/loop_state.py) on every event, and from
  a heartbeat thread every LOOP_POLL_SECS.

Wakes: a child's exit, a deploy's end, a rate-limit line, a signal, or every
LOOP_POLL_SECS. Stops: SIGTERM/INT/HUP (sessions killed), logs/stop-after-
cycle<sfx> (that server, once its sessions end), DRAIN=1 (when drain_left
says done), MAX_SESSIONS (after that many, then drain), --once (each item at
most once, then exit when nothing more can start).
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .. import (
    REPO,
    agent_clone,
    agent_user,
    arch_tools,
    attention,
    board,
    code_tree,
    deploy,
    landing,
    live_cost,
    lock,
    loop_state,
    outcome,
    plugin_export,
    session,
    spend,
    suite_tree,
    sync,
    task_dry,
    tickets,
)
from ..arch_tools import ensure_arch_tools
from ..deploy_policy import DeployGate, head_sha, runnable_now, server_paths_changed
from ..gitops import git, refresh_plugin_tree
from ..log import Log, err, ts
from ..profile import ProfileError, clone_dir, load, mirror_dir, resolve_token, resolve_url
from ..scheduler import CODE_QUEUES, LEAD_QUEUES, PRIORITY, Item, Pool, Scheduler

RUN_ITEM = REPO / "lib" / "run-item.sh"
LOCK_NAME = "run-loop"  # shared_passes_here (lem_loop_running) and HARNEST_HELD_LOCK read it

# queue -> lib/run-item.sh pass (every queue's, for --only and the tree
# families; a queue in PY_PASS runs that Python module instead)
PASS = {
    "implementer:fix": "implementer",
    "lead:build": "lead",
    "lead:closeout": "lead",
    "lead:design": "features",
    "lead:decompose": "features",
    "tester:verify": "tester",
    "tester:answer": "tester",
    "tester:spec": "tester",
    "tester:handoff": "tester",
    "reviewer:arch": "reviewer-arch",
    "reviewer:ui": "reviewer-ui",  # no bash pass: PY_PASS runs it
    "reviewer:docs": "reviewer-docs",
    "delegate:rule": "delegate",
    "delegate:suite": "delegate-suite",
    "curator": "curator",
    "tester:closures": "tester-closures",
    "tester:task": "tester-task",
}
# R17 1b: the passes ported to Python, queue -> module, run as
# `python3 -m <module> <queue> <issue>` (run-loop.sh stays as the rollback).
PY_PASS = {
    "implementer:fix": "harness.passes.code",
    "lead:build": "harness.passes.code",
    "lead:closeout": "harness.passes.code",
    "reviewer:arch": "harness.passes.reviewer",
    "reviewer:ui": "harness.passes.reviewer",
    "reviewer:docs": "harness.passes.reviewer",
    "delegate:rule": "harness.passes.delegate",
    "delegate:suite": "harness.passes.delegate",
    "tester:spec": "harness.passes.tester",
    "tester:verify": "harness.passes.tester",
    "tester:handoff": "harness.passes.tester",
    "tester:answer": "harness.passes.tester",
    "tester:task": "harness.passes.tester",
    "tester:closures": "harness.passes.tester",
    "lead:design": "harness.passes.lead",
    "lead:decompose": "harness.passes.lead",
    "curator": "harness.passes.curator",
}
# The sessions that may edit a suite file run in a tree of their own.
SUITE_WRITERS = frozenset(q for q in PASS if q.startswith("tester:") or q == "curator")
# R19's escalation delegate: server-free and loop-independent, so its sessions
# write logs/delegate.log (HARNEST_LOOP_LOG), not the server's loop log, and
# the dashboard shows them as a stream of their own.
DELEGATE_KINDS = frozenset({"delegate:rule", "delegate:suite"})
# How long the driver waits at exit for the heartbeat thread's last tick: a
# tick health-checks each server (curl -m 5, at most 30 s each), two servers.
HB_JOIN_SECS = 70
# run() waits this long for a Needs-you fetch in flight: once the loop is stopping
# the fetch starts no further gh call, so at most one is left (harness/attention.py)
ATTN_JOIN_SECS = attention.GH_TIMEOUT + 5
# The queues a run may dispatch with no server lock (--only, run-features.sh).
LOCKLESS_KINDS = frozenset({"lead:design", "lead:decompose"})
# The sessions that hold gpu:S.
GPU_KINDS = frozenset({"tester:verify", "tester:answer", "tester:task", "tester:closures"})
# What waits for (and so triggers) a deploy: the spec's "verify (or answer)".
DEPLOY_KINDS = ("tester:verify", "tester:answer")
# Server-free queues (harness/board.py SERVER_FREE) whose session claims its
# issue or reaches a server (a fix's repro): they run with their verify
# server's DW_TARGET and DW_URL, whichever slot they run in (Loop.verify_env).
VERIFY_ENV = frozenset({"implementer:fix", "lead:build", "lead:closeout", "tester:spec"})
# The rest of the server-free queues read no server and claim nothing, but the bash
# passes that run them (reviewer_pass, features_pass, features-pass.sh shared_here)
# skip an unclaimed issue off lem while lem's loop holds its lock (shared_passes_here):
# the driver placed it, so it runs them with SHARED_PASSES=1 in any slot.
SHARED_ENV = frozenset({"lead:design", "lead:decompose", "reviewer:arch", "reviewer:ui", "reviewer:docs"})
# The tester loads the plugin tree (--plugin-dir); a reviewer reads a merged
# tree as its cwd. Each family has its own tree per server (<PLUGIN_TREE> plus
# the suffix). A GPU tester's tree is refreshed to origin/develop before every
# item (phase 1 has one gpu slot, so nothing else reads it then), and the item
# waits for the next wake when that fails. The free-slot testers' and the
# reviewers' trees are refreshed only while no other item of the family on
# the server runs (a refresh under a running session would change what it reads).
TREE_SUFFIX = {"tester-gpu": "", "tester-free": "-free", "reviewer": "-review"}
# A reviewer item gets a tree of its own instead (<PLUGIN_TREE>-review-<slot>,
# beside the plugin tree), made at origin/develop before it starts and removed
# when it ends: reviews overlap, and each must read the head it was started on.
OWN_TREE = frozenset({"reviewer"})


def tree_family(q):
    if q in GPU_KINDS:
        return "tester-gpu"
    if q.startswith("tester:"):
        return "tester-free"
    if q.startswith("reviewer:") or q == "delegate:rule":
        return "reviewer"  # a delegate reads a merged tree too, of its own
    return None


TREE_FAMILY = {q: tree_family(q) for q in PASS if tree_family(q)}
# Every git call the driver makes itself (fetch, the plugin trees) is bounded.
GIT_TIMEOUT = 120
# A main loop that hasn't woken for this many intervals is stalled: the
# heartbeat stops touching state.json, so the dashboard shows it stalled.
STALL_INTERVALS = 3
# How long a deploy in flight at SIGTERM is waited for: run_deploy's own
# timeout (1800 s) plus its head read and the preflight.
DEPLOY_WAIT_SECS = 1800 + 120
# After deploy.sh reports a failure, how often the server's health and head
# are read again (for up to DEPLOY_VERIFY_SECS): deploy.sh's own health loop
# can race a systemd restart and fail a deploy that came up fine.
DEPLOY_VERIFY_POLL_SECS = 5
# How often a busy server is asked whether its job has ended, before deploy.sh runs.
DEPLOY_BUSY_POLL_SECS = 5
# What deploy.sh prints when it pulled but left the old process running (a job was on it).
NOT_RESTARTED = re.compile(r"not restarting")
# What it prints once it restarts the server (systemd or launchd; its own screen window), and
# when the old process would not stop. Without the first, or with the second, a deploy that
# failed left the old process running over whatever it had pulled (harnest#502).
RESTARTED = re.compile(r"restarting via|started; log:")
NOT_STOPPED = re.compile(r"did not exit within")
# One closures-seen ledger per server: never both at once (task-5 report).
CLOSURE_KINDS = frozenset({"tester:closures", "tester:task"})
# A per-issue item that ended waits this long before it may run again (its
# session may have left it where it was: the no-progress ledger parks it);
# an issue-less one (closures, task) waits longer, since nothing parks it.
ISSUELESS_COOLDOWN = 900
# An item that ran no session (its pass found nothing ready: an empty
# last-session file) waits this long before it is offered again, doubling
# each time in a row up to the cap, instead of respawning every poll.
EMPTY_BACKOFF = 300
EMPTY_BACKOFF_MAX = 1800
# totals.closed counts issues closed as completed: a left issue's stateReason
# is read once (gh issue view), at most this many a poll.
CLOSE_READS_MAX = 20
# What a land of a session with no land note (its item failed) is committed as.
NO_NOTE = ("unknown (a loop item that left no land note)", "noreply@localhost")


def agent_trees():
    """R18 stage 2: at AGENT_USERS=all the dw clones, and every tree the driver makes from
    them, are harnest-agent's. Don's process then runs no command in them (agent_clone does)
    and decides nothing from them (it reads its own bare mirror, Srv.mirror_dir). Below
    `all` every call is what it was."""
    return agent_user.mode() == "all"


def tree_git():
    """The git for a dw clone or a tree made from it: the agent's at `all`, else gitops.git."""
    return agent_clone.git if agent_trees() else git


def tree_runners():
    """The runner keywords for code_tree.make/remove and refresh_plugin_tree: the agent's at
    `all`; none below it, so those calls are exactly what they were."""
    return {"run_git": agent_clone.git, "run": agent_clone.run} if agent_trees() else {}


def decision_dir(srv):
    """Where the driver reads a server's develop, deploy policy and the testers' export
    from: Don's mirror at `all`, the server's clone below it."""
    return srv.mirror_dir if agent_trees() else srv.source_dir


def knob(name, default):
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    try:
        n = int(v)
    except ValueError:
        raise ProfileError(f"{name} must be a whole number, got '{v}'") from None
    if n < 0:
        raise ProfileError(f"{name} must be a whole number, got '{v}'")
    return n


def role_model(role):
    tester = os.environ.get("TESTER_MODEL") or "claude-opus-5-6"
    return {
        "implementer": os.environ.get("IMPLEMENTER_MODEL") or "claude-sonnet-5-6",
        "tester": tester,
        "lead": os.environ.get("LEAD_MODEL") or tester,
        "reviewer": os.environ.get("REVIEWER_MODEL") or tester,
        "curator": os.environ.get("CURATOR_MODEL") or tester,
        "delegate": os.environ.get("DELEGATE_MODEL") or "claude-opus-5-6",
        "regression": os.environ.get("REGRESSION_MODEL") or "claude-sonnet-5-6",
    }.get(role, "")


def label_of(item):
    role = item.queue.split(":", 1)[0]
    if item.queue == "curator":
        return f"curator:harnest#{item.issue}"
    if item.queue == "delegate:suite":
        return f"delegate:harnest#{item.issue}"
    if item.issue is None:
        return f"{role}:{item.queue.split(':', 1)[-1]}"
    return f"{role}:#{item.issue}"


def stream_tag(last):
    """An item's slot tag (`.item.s1`) from its last-session file: the tag
    run-loop.sh (PROMPT_TAG) puts on the item's session logs."""
    name = Path(last).name
    return "." + name[len(".last-session.") :] if name.startswith(".last-session.") else ""


def cost_of(path):
    """The session's cost from its usage: line, or None."""
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return None
    cost = None
    for line in text.splitlines():
        i = line.find("usage: ")
        if i < 0:
            continue
        for tok in line[i:].split():
            if tok.startswith("cost=$"):
                try:
                    cost = (cost or 0) + float(tok[6:])
                except ValueError:
                    pass
    return cost


@dataclass
class Srv:
    """One loop server as the driver keeps it."""

    server: object
    log: Log
    lock: str
    source_dir: str
    plugin_tree: str
    url: str
    token: str
    gate: DeployGate
    deployed: str = "unknown"
    develop: str = ""
    frozen: str | None = None  # "0"/"1" once read
    freeze: str | None = None  # release_freeze's output once read
    closures: list = field(default_factory=list)
    holds: set = field(default_factory=set)
    active: bool = True
    stopping: bool = False
    deploying: bool = False
    waiting: list = field(default_factory=list)
    # R18: the testers' plugin tree when agent users are on, an export under
    # AGENT_ROOT/plugins (harness/plugin_export.py); None reads plugin_tree
    export: str | None = None
    last_deploy: dict | None = None
    parked_develop: str = ""
    nightly_due: bool = False
    nightly_day: str = ""  # the day the nightly that is due belongs to
    nightly_said: bool = False  # "held by a release freeze" said once
    pf_said: str = ""  # the last preflight failure said for a parked deploy
    deploy_thread: object = None
    # harnest#501: how the last deploy ended without a restart: "" (it did not), "refused" (a
    # job came on after the wait), "capped" (a job outlasted DEPLOY_BUSY_SECS) or "stopped"
    busy_end: str = ""
    busy_job: str = ""  # the job last seen in the way
    busy_since: float | None = None  # when this deploy first met a job (monotonic)
    regression: object = None
    deploy_gen: int = 0  # bumped at each deploy's start and end: an older head read is stale
    # R18 stage 2: Don's bare mirror of the clone's origin (profile.mirror_dir); None is the clone
    mirror: str | None = None

    @property
    def name(self):
        return self.server.name

    @property
    def mirror_dir(self):
        """What the driver decides from at AGENT_USERS=all; below it, the clone itself."""
        return self.mirror or self.source_dir

    @property
    def sfx(self):
        return self.server.suffix


@dataclass
class Running:
    item: Item
    server: str
    slot: str
    proc: subprocess.Popen
    started: float
    last: Path
    out: Path
    tree: object = None
    label: str = ""
    paused: bool = False  # its rejection already paused the loop
    done: bool = False  # ended() ran: the reader may finish its output file
    reader: object = None
    own_tree: object = None  # an item's own plugin tree (a reviewer's), removed when it ends
    batch: list = field(default_factory=list)  # a fix's `triage: batch with` members, read at its start
    code_tree: object = None  # a code item's own worktree of SOURCE_DIR (a CodeTree), removed when it ends
    lead_tree: str | None = None  # a design or decompose item's lead slot tree (<LEAD_TREE>-s<N>); it outlives the item
    cost_from: dict = None  # its raw streams' sizes at its start (live_cost.offsets)
    sfx: str | None = None  # its DW_TARGET's suffix, which its streams carry (Loop.verify_env), when not its server's


class Runner:
    """Starts one work item as `lib/run-item.sh <pass> <queue> <issue>` (an
    issue-less one as `<pass>`), or a ported pass as `python3 -m <module>
    <queue> <issue>` (PY_PASS), in its own process group, stdout and stderr
    on a pipe. The queue is part of the item: the pass runs that queue's
    branch alone, for exactly that issue. The seam phase 1b replaces pass by
    pass with Python sessions."""

    def argv(self, item):
        if item.queue in PY_PASS:
            issue = [] if item.issue is None else [str(item.issue)]
            return ["python3", "-m", PY_PASS[item.queue], item.queue, *issue]
        args = ["bash", str(RUN_ITEM), PASS[item.queue]]
        if item.issue is not None:
            args += [item.queue, str(item.issue)]
        return args

    def start(self, item, server, slot, env):
        return subprocess.Popen(
            self.argv(item),
            cwd=str(REPO),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )


def _descendants(pid):
    """Every live descendant of <pid> (ps), deepest last."""
    try:
        out = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    kids = {}
    for line in out.splitlines():
        f = line.split()
        if len(f) == 2 and f[0].isdigit() and f[1].isdigit():
            kids.setdefault(int(f[1]), []).append(int(f[0]))
    found, todo = [], [pid]
    while todo:
        for c in kids.get(todo.pop(), ()):
            found.append(c)
            todo.append(c)
    return found


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _kill_hard(pid):
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.kill(pid, signal.SIGKILL)


class Loop:
    def __init__(self, argv):
        ap = argparse.ArgumentParser(prog="python3 -m harness.drivers.loop")
        ap.add_argument("--servers", default="", help="comma-separated loop servers (default: every loop server)")
        ap.add_argument("--only", default="", help="comma-separated queues to dispatch (default: all)")
        ap.add_argument("--once", action="store_true", help="run each ready item at most once, then exit")
        a = ap.parse_args(argv)
        self.once = a.once
        self.only = frozenset(q for q in a.only.split(",") if q)
        bad = self.only - set(PASS)
        if bad:
            raise ProfileError(f"--only: unknown queue(s) {' '.join(sorted(bad))}; one of: {' '.join(PRIORITY)}")
        # Lockless (run-features.sh, R17 1b): only the lead's read-only design
        # queues, so no server lock. It runs beside a live loop, which keeps
        # the deploys, housekeeping, stop flags and state.json; this run designs
        # in lead trees of its own (LEAD_TREE plus -hand, then -s<N>).
        self.lockless = bool(self.only) and self.only <= LOCKLESS_KINDS
        self.profile = load()
        # the guard's push gate reads develop's tip from this URL: Don's HARNEST_DEVELOP_REMOTE, else
        # the ticket repo on GitHub (public: ls-remote needs no credentials). Never a checkout's
        # remote.origin.url, which a session can rewrite (its worktree shares SOURCE_DIR's config).
        # (TICKET_REPO overrides the profile's, as elsewhere); no ticket repo, no URL: the guard
        # then falls back to HARNEST_BASE_COMMIT and says so
        repo = os.environ.get("TICKET_REPO") or self.profile.get("ticket_repo")
        self.develop_remote = os.environ.get("HARNEST_DEVELOP_REMOTE") or (
            "https://github.com/%s.git" % repo if repo else ""
        )
        loop_servers = [s for s in self.profile.servers if s.loop]
        if a.servers:
            names = [n for n in a.servers.split(",") if n]
            known = {s.name: s for s in loop_servers}
            for n in names:
                if n not in known:
                    raise ProfileError(f"--servers: '{n}' is not a loop server (one of: {' '.join(known)})")
            loop_servers = [known[n] for n in names]
        if not loop_servers:
            raise ProfileError("no loop server to drive")
        self.servers_cfg = loop_servers
        # Code sessions at once on this Mac: one pool for every server (R17 1b),
        # by default one per driven server, as each had its own before.
        self.code_slots = max(1, knob("LOOP_CODE_SLOTS", len(loop_servers)))
        # Design and decompose sessions at once: one lead pool for every server,
        # a lead tree per unit (lead_slot_tree).
        self.lead_slots = max(1, knob("LOOP_LEAD_SLOTS", 2))
        # Two server-free sessions per driven server (a flat 3 left the second
        # server idle); with more than one code slot, room for every code
        # session plus two beside them.
        # Room for both Mac pools full at once plus two beside them, so a busy code pool never
        # holds the lead pool to one (a lead needs two idle free units: the reserve).
        self.free_slots = knob(
            "LOOP_FREE_SLOTS",
            self.code_slots + self.lead_slots + 2 if self.code_slots > 1 else 2 * len(loop_servers),
        )
        # R19: the delegate's own sessions, beside the free slots, never in them
        self.delegate_slots = knob("DELEGATE_SLOTS", 3)
        self.poll = max(1, knob("LOOP_POLL_SECS", 60))
        self.health_secs = max(1, knob("LOOP_HEALTH_SECS", 30))
        self.retry_secs = knob("DEPLOY_RETRY_SECS", 300)
        self.verify_secs = knob("DEPLOY_VERIFY_SECS", 90)
        self.busy_secs = knob("DEPLOY_BUSY_SECS", 7200)
        self.deploy_stop = threading.Event()  # set at exit: a deploy waiting for a job gives up
        # R18: push this checkout's main to GitHub once a poll (scripts/loop.zsh turns it on)
        self.push_main = knob("LOOP_PUSH_MAIN", 0) == 1
        self.sync_say = None
        self.task_gap = knob("TESTER_TASK_GAP_SECS", 5400)
        self.task_dry_rounds = knob("TESTER_TASK_DRY_ROUNDS", 2)
        self.task_dry_max = max(1, knob("TESTER_TASK_DRY_MAX", 4))
        self.max_sessions = knob("MAX_SESSIONS", 0)
        try:
            self.day_budget = spend.budget()
        except ValueError as e:
            raise ProfileError(f"DAY_BUDGET_USD must be a number of dollars (0 = uncapped), got '{e}'") from None
        self.budget_said = ""  # the day the budget's hold was last logged
        self.sleep_max = knob("SLEEP_MAX_SECS", 1800)
        self.session_kill = knob("SESSION_KILL_SECS", 10)
        self.child_kill = knob("CHILD_DRIVER_KILL_SECS", 30)
        self.rl_fallback = knob("RATE_LIMIT_FALLBACK_SECS", 300)
        self.drain = os.environ.get("DRAIN") or "0"
        if self.drain not in ("0", "1"):
            raise ProfileError(f"DRAIN must be 0 or 1, got '{self.drain}'")
        self.nightly_at = os.environ.get("REGRESSION_NIGHTLY_AT") or ""
        if self.nightly_at and not self.nightly_at.isdigit():
            raise ProfileError(f"REGRESSION_NIGHTLY_AT must be an hour 0-23, got '{self.nightly_at}'")
        self.nightly_level = (os.environ.get("REGRESSION_NIGHTLY_LEVEL") or "all").split()
        self.only_issues = {x for x in (os.environ.get("ONLY_ISSUES") or "").replace(",", " ").split() if x}
        self.logs = REPO / "logs"
        self._delegate_log = None
        self.q = queue.Queue()
        self.running: dict[str, Running] = {}  # slot -> item
        self.srv: dict[str, Srv] = {}
        self.sessions = 0
        self.stop_signal = None
        self.last_finish = {}  # key -> time it ended
        self.backoff = {}  # key -> (time it ended, secs): it ran no session
        # issue -> (server, develop sha or ""): its session stopped after 3 refused pushes; "" until
        # housekeeping has read develop, and that first read is the base. held_mx guards it.
        self.held = {}
        self.held_mx = threading.Lock()
        self.close_reasons = {}  # issue that left the open board -> its stateReason
        self.lead_design = (os.environ.get("LEAD_DESIGN_IN_LOOP") or "1") == "1"
        self.done_keys = set()  # --once: keys that ran
        self.task_last = task_dry.last_run(self.logs, default=time.time())
        self.paused_until = 0.0
        self.hk_busy = False
        self.hk_last = 0.0
        self.snap_last = 0.0
        self.need_snapshot = True
        self.rows = {}
        self.items = []
        self.readable = True
        self.board_rows = None
        self.seen = set()
        # One GitHub read for the dashboard's Board and "Needs you" (logs/loop/github.json): the
        # lead's snapshot writes HARNEST_GITHUB_DW, and the rest (harnest, advisories) is fetched
        # in a thread. start() turns it on for a locked run; unit tests and a lockless run never.
        self.github_on = False
        self.github_issues = None  # the lead's last read's open issues
        self.github_fetched = None  # and its epoch (state.json's board.fetched)
        self.attn_stopping = threading.Event()  # set at exit: the fetch asks gh nothing more
        self.attn = attention.Fetcher(
            lambda: attention.fetch_other(
                self._attn_gh,
                os.environ.get("TICKET_REPO") or "dkackman/diffusers-workflow",
                os.environ.get("HARNESS_REPO") or "dkackman/harnest",
            )
        )
        self.refresh_flag_said = False
        self.board_file_said = None  # why the last good read left no board file, once said
        self.attn_busy = False
        self.attn_last = 0.0
        self.attn_asked = False  # the dashboard's refresh link: the other fetch is due now
        self.attn_thread = None
        self.idle_secs = self.poll
        self.prev_rows = None
        self.curator = []
        self.delegate_suite = []
        self.hk_ready = False
        self.gpu_busy = {}
        self.suite_problems = []
        self.runner = Runner()
        self._children = set()  # housekeeping and board processes running now
        self._children_mx = threading.Lock()
        self._closing = False  # kill_children has begun: sync starts nothing
        # Held by every git fetch the driver makes into a source checkout (its refs/remotes are
        # shared by the code trees and plugin trees made from it) and across a code tree's
        # make + ensure_arch_tools (a pip install into the shared venv). Today all of those run
        # on the main thread, so it serializes nothing yet; it is there for the day a make (or
        # a fetch) moves off the main thread
        self.git_mx = threading.Lock()
        self.src_dirty = False  # follow_develop warned of SOURCE_DIR's local changes; again only after it is clean
        self.git_timeout = GIT_TIMEOUT
        self.ratchet_timeout = arch_tools.RATCHET_TIMEOUT
        self.install_timeout = arch_tools.INSTALL_TIMEOUT
        self.localtime = time.localtime
        self.last_wake = time.monotonic()
        self.wake_interval = self.poll
        self.hb_last_write = 0.0
        self.hb_last_sample = 0.0
        self.stall_said = False
        self.out_seq = 0

    # -- output ---------------------------------------------------------------
    def say(self, line, srv=None):
        (srv or self.primary_srv()).log.say(line)

    def primary_srv(self):
        for s in self.srv.values():
            if s.active:
                return s
        return next(iter(self.srv.values()))

    def active(self):
        return [s for s in self.srv.values() if s.active]

    # -- subprocesses ------------------------------------------------------------
    def log_for(self, item, srv):
        """Where an item's driver lines go: the delegate's own log for its
        items, else the server's loop log."""
        if item.queue in DELEGATE_KINDS:
            if self._delegate_log is None:
                self._delegate_log = Log(str(self.logs / "delegate.log"))
            return self._delegate_log
        return srv.log

    def env_for(self, srv, last=None):
        e = os.environ.copy()
        e.update(
            DW_TARGET=srv.name,
            DW_URL=srv.url,
            SOURCE_DIR=srv.source_dir,
            PLUGIN_TREE=srv.plugin_tree,
            DEPLOYED_HEAD=srv.deployed,
            # R18 stage 2: where a freeze or develop read is made (dw_frozen, the code pass)
            HARNEST_DW_MIRROR=decision_dir(srv),
        )
        if srv.frozen in ("0", "1"):
            e["HARNEST_DW_FROZEN"] = srv.frozen
        else:
            e.pop("HARNEST_DW_FROZEN", None)
        # the servers this loop drives, for classify.jq's moved claims (a GPU session whose
        # holder isn't driven moves to one that is); a session's own board reads agree
        e["HARNEST_DRIVEN"] = " ".join(s.name for s in self.active())
        if last:
            e["HARNEST_LAST_SESSION"] = last
        # the guard's push gate reads develop's tip from this URL, never from the session's own
        # checkout, whose origin/develop ref and config the session can change
        if self.develop_remote:
            e["HARNEST_DEVELOP_REMOTE"] = self.develop_remote
        else:
            e.pop("HARNEST_DEVELOP_REMOTE", None)
        # HARNEST_BASE_COMMIT and HARNEST_CODE_TREE are the code passes' knobs: a stale
        # inherited one would skip the fetch or aim every session at one tree
        for k in (
            "HARNEST_SESSION_TREE",
            "HARNEST_SESSION_BASE",
            "HARNEST_HELD_LOCK",
            "HARNEST_ITEM",
            "HARNEST_BASE_COMMIT",
            "HARNEST_CODE_TREE",
            "HARNEST_LEAD_TREE",
            # the lead's board read's alone (snapshot), never a session's or another read's
            "HARNEST_GITHUB_DW",
            # run-loop.sh's own (it exports 0 for the old classify rows); the driver's
            # items are routed server-free, so its children classify the same way
            "HARNEST_SERVER_FREE",
        ):
            e.pop(k, None)
        return e

    def verify_env(self, env, item, server):
        """A server-free item placed on another server's slot (spec section 0): its
        DW_TARGET, DW_URL, deployed head and freeze are its verify server's (item.server),
        so a fix's repro reaches the server its claim or backend names and its claim
        (claim_issue takes DW_TARGET) gives the verify a home. Only for the queues that
        claim or repro (VERIFY_ENV); design, decompose and the reviews read no server.
        Returns the suffix of the server env names: the session's streams carry it."""
        home = item.server
        if item.queue not in VERIFY_ENV or not item.candidates or not home or home == server:
            return self.srv[server].sfx
        hs = self.srv.get(home)
        if hs is not None:
            url, deployed, frozen, sfx = hs.url, hs.deployed, hs.frozen, hs.sfx
        else:  # not driven by this loop: the session works from the code, logs and tests
            prof = self.profile.server(home)
            url, deployed, frozen, sfx = resolve_url(prof, ""), "unknown", None, prof.suffix
        env.update(DW_TARGET=home, DW_URL=url, DEPLOYED_HEAD=deployed)
        if frozen in ("0", "1"):
            env["HARNEST_DW_FROZEN"] = frozen
        else:
            env.pop("HARNEST_DW_FROZEN", None)
        return sfx

    def sync(self, argv, env, timeout=600):
        """A short child (a housekeeping pass, a park): run to its end, in its
        own group, killed with the driver. Started and registered under the
        children lock, and never once kill_children has begun (the housekeeping
        thread runs on while the driver stops): a child it missed was orphaned."""
        with self._children_mx:
            if self._closing:
                return 143, "the driver is stopping"
            try:
                p = subprocess.Popen(
                    argv,
                    cwd=str(REPO),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    text=True,
                    errors="replace",
                )
            except OSError as e:
                return 127, str(e)
            self._children.add(p)
        try:
            out, _ = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(p.pid, signal.SIGKILL)
            out, _ = p.communicate()
            return 124, out
        finally:
            with self._children_mx:
                self._children.discard(p)
        return p.returncode, out

    def start_child(self, start):
        """start() (a Popen in its own group) registered as a child under the children lock,
        so a signal or kill_children stops it; None, not started, once the driver is stopping."""
        with self._children_mx:
            if self._closing or self.stop_signal:
                return None
            p = start()
            self._children.add(p)
            return p

    def child_done(self, p):
        with self._children_mx:
            self._children.discard(p)

    def item_pass(self, srv, *args, slot="hk", timeout=600):
        """A pass that runs no session (harness.passes.housekeeping: run, park,
        labels), to its end: (rc, output)."""
        last = f"logs/.last-session.item.{slot}{srv.sfx}"
        return self.sync(
            ["python3", "-m", "harness.passes.housekeeping", *args], self.env_for(srv, last), timeout=timeout
        )

    def board_env(self, srv):
        return self.env_for(srv)

    # -- startup ---------------------------------------------------------------
    def start(self):
        for tool in ("claude", "gh", "jq"):
            if not shutil.which(tool):
                err(f"{tool} CLI not on PATH")
                return 1
        if subprocess.run(["gh", "auth", "status"], capture_output=True).returncode != 0:
            err("gh CLI not authenticated")
            return 1
        self.logs.mkdir(exist_ok=True)
        (self.logs / "loop").mkdir(exist_ok=True)
        dw_url = os.environ.get("DW_URL") or ""
        # one source checkout for every code session (R17 1b): the primary's clone, whichever
        # servers are driven. A code item's worktree, SOURCE_DIR and landing reads are all here;
        # a server's own clone stays for its plugin tree, deploy heads and develop reads.
        self.code_src = self._tree("SOURCE_DIR", self.profile.get("clones.source"), self.profile.servers[0])
        if not self.lockless and not os.path.isdir(self.code_src):
            err(f"SOURCE_DIR not found: {self.code_src}")
            return 1
        if agent_trees() and os.environ.get("SOURCE_DIR"):
            # _tree honors the knob for the clone but the mirror's path never follows it: the two
            # would silently diverge
            err(
                "SOURCE_DIR is set, which AGENT_USERS=all does not support (the mirror's path comes from [clones]); unset it"
            )
            return 1
        # R18 stage 2: what code items are decided from (their base, what they landed)
        self.code_mirror = self._mirror("SOURCE_DIR", self.profile.get("clones.source"), self.profile.servers[0])
        if agent_trees() and not os.path.isdir(self.code_mirror):
            err(f"the mirror of {self.code_src} not found: {self.code_mirror} (scripts/agent-root-setup.sh makes it)")
            return 1
        # one lead pool too: <LEAD_TREE>-s<N>, detached worktrees of that checkout (lead_slot_tree);
        # a hand run (lockless) has its own, <LEAD_TREE>-hand-s<N>, beside a live loop's
        self.lead_tree = self._tree("LEAD_TREE", "~/src/dkackman/dw-agent-lead", self.profile.servers[0])
        if self.lockless:
            self.lead_tree += "-hand"
        for s in self.servers_cfg:
            src = self._tree("SOURCE_DIR", self.profile.get("clones.source"), s)
            plug = self._tree("PLUGIN_TREE", self.profile.get("clones.plugin"), s)
            mirror = self._mirror("SOURCE_DIR", self.profile.get("clones.source"), s)
            if not os.path.isdir(src):
                err(f"SOURCE_DIR not found for {s.name}: {src}")
                return 1
            if agent_trees() and not os.path.isdir(mirror):
                err(f"the mirror of {src} not found for {s.name}: {mirror} (scripts/agent-root-setup.sh makes it)")
                return 1
            try:
                url = resolve_url(s, dw_url if len(self.servers_cfg) == 1 else "")
                token = resolve_token(s)
            except ProfileError as e:
                err(str(e))
                return 1
            self.srv[s.name] = Srv(
                server=s,
                log=Log(str(self.logs / f"loop{s.suffix}.log")),
                lock=str(self.logs / f".driver.lock{s.suffix}"),
                source_dir=src,
                plugin_tree=plug,
                mirror=mirror,
                url=url,
                token=token,
                gate=DeployGate(self.retry_secs),
                export=agent_user.plugin_tree(s.name),
            )
            self.gpu_busy[s.name] = False
        for srv in self.srv.values():
            if self.lockless:
                # the item pass needs the plugin tree to exist; a live loop's
                # is never refreshed from here (its sessions read it)
                if not os.path.isdir(os.path.join(srv.plugin_tree, ".git")):
                    refresh_plugin_tree(
                        srv.source_dir, srv.plugin_tree, self.branch(), timeout=self.git_timeout, **tree_runners()
                    )
                if srv.export and not plugin_export.ready(srv.export):
                    self.refresh_tree(srv, srv.export, "tester-gpu")
                srv.deployed = self.running_head(srv)
                self.preflight(srv)  # a warning at most: a lockless run never deploys
                continue
            lock.acquire(srv.lock, LOCK_NAME, srv.log.say, held="")
        if not self.lockless:
            self.sweep_code_trees(self.primary_srv())
            if shut := agent_user.open_drafts():
                self.say(f"[loop] WARNING: a tester may not be able to draft script cases: {shut}")
        for srv in self.srv.values():
            if self.lockless:
                break
            at = refresh_plugin_tree(
                srv.source_dir, srv.plugin_tree, self.branch(), timeout=self.git_timeout, **tree_runners()
            )
            if at is None and not os.path.isdir(os.path.join(srv.plugin_tree, ".git")):
                err(f"could not create/refresh the plugin worktree {srv.plugin_tree} from {srv.source_dir}")
                return 1
            if (
                srv.export
                and not self.refresh_tree(srv, srv.export, "tester-gpu")
                and not plugin_export.ready(srv.export)
            ):
                err(f"could not export the testers' plugin tree {srv.export} from {decision_dir(srv)}")
                return 1
            # the claim and backend labels, once (items no longer make them)
            rc, out = self.item_pass(srv, "labels")
            if rc != 0:
                srv.log.say(
                    f"[loop] WARNING: making the labels exited {rc}: {' | '.join(out.strip().splitlines()[-3:])}"
                )
            srv.deployed = self.running_head(srv)
            if not self.preflight(srv, startup=True):
                self.release(srv, "its preflight failed")
        if not self.active():
            err("no loop server passed its preflight")
            return 1
        self.state = loop_state.LoopState(
            str(self.logs / "loop" / ("state.features.json" if self.lockless else "state.json")),
            [s.name for s in self.active()],
            poll_secs=self.poll,
            code_cap=self.code_slots,
            lead_cap=self.lead_slots,
            delegate_cap=self.delegate_slots,
        )
        self.github_on = not self.lockless
        names = " ".join(s.name for s in self.active())
        self.say(
            f"[loop] {ts()} the R17 loop driver (pid {os.getpid()}) drives: {names}; "
            f"code slots {self.code_slots}, lead slots {self.lead_slots}, free slots {self.free_slots}, delegate slots {self.delegate_slots}, poll {self.poll}s{' --once' if self.once else ''}"
            + (f", only {','.join(sorted(self.only))}" if self.only else "")
        )
        self.sched = Scheduler(
            Pool(
                {s.name: s.server.loop_gpu_slots for s in self.active()},
                self.free_slots,
                self.delegate_slots,
                self.code_slots,
                self.lead_slots,
            ),
            clock=time.monotonic,
        )
        return 0

    def branch(self):
        return self.profile.get("integration_branch", "develop")

    def code_decisions(self):
        """decision_dir for the code checkout: its mirror at `all`, else the checkout."""
        return self.code_mirror if agent_trees() else self.code_src

    def ensure_tools(self, srv, **ui):
        """The ratchets' tools in the code checkout, by whoever owns it. Under git_mx."""
        ensure_arch_tools(
            self.code_src,
            srv.log,
            track=self,
            ratchet_timeout=self.ratchet_timeout,
            install_timeout=self.install_timeout,
            **({"run": agent_clone.run} if agent_trees() else {}),
            **ui,
        )

    def refresh_tree(self, srv, tree, fam):
        """Refresh a family's plugin tree to origin/<branch>: a tester's is an
        export when agent users are on (R18), from Don's mirror at `all`; every
        other one a worktree, the agent's at `all` (R18 stage 2)."""
        if srv.export and fam.startswith("tester"):
            sub = self.profile.get("clones.plugin_subdir", "plugins/dw")
            return plugin_export.refresh(decision_dir(srv), sub, tree, self.branch(), timeout=self.git_timeout)
        return refresh_plugin_tree(srv.source_dir, tree, self.branch(), timeout=self.git_timeout, **tree_runners())

    def _tree(self, knob_name, default, s):
        """A clone's path: the knob names lem's (the primary's), and another
        server's takes its clone suffix (-mini-ai), as run-loop.sh's tsfx."""
        v = os.environ.get(knob_name)
        if v:
            return os.path.expanduser(v + ("" if s.primary else s.clone_suffix))
        return clone_dir(default + s.clone_suffix)

    def _mirror(self, knob_name, default, s):
        """A clone's bare mirror (R18 stage 2): at AGENT_USERS=all profile.mirror_dir of the
        [clones] path, whatever the knob names; below it the clone itself (_tree)."""
        if not agent_trees():
            return self._tree(knob_name, default, s)
        return mirror_dir(default + s.clone_suffix)

    def preflight(self, srv, startup=False):
        """harness.deploy.preflight for the server. At startup a secondary that
        doesn't answer gets develop deployed once first (a test bed left
        stopped), as run-loop.sh did; a primary that fails only warns there."""
        why = self._preflight(srv)
        if why and startup and not srv.server.primary and deploy.health(srv.url, srv.token) is None:
            srv.log.say(f"[loop] no server answering at {srv.url}; deploying develop to {srv.server.host}")
            deploy.run_deploy(srv.server, srv.log.say, self.branch(), str(self.logs))
            self.unrestarted(srv).unlink(missing_ok=True)  # it was down: what starts is the checkout
            srv.deployed = self.running_head(srv)
            why = self._preflight(srv)
        if not why:
            return True
        srv.log.say(f"[loop] WARNING: {srv.name} preflight: {why}")
        return startup and srv.server.primary

    def _preflight(self, srv):
        try:
            srv.log.say(f"[loop] {srv.name} preflight: {deploy.preflight(srv.server, srv.url, srv.token)}")
            return ""
        except deploy.PreflightError as e:
            return str(e)

    def release(self, srv, why):
        srv.active = False
        lock.release(srv.lock)
        st = getattr(self, "state", None)
        if st is not None:
            st.released(srv.name)
        srv.log.say(f"[loop] {srv.name}: no longer driven ({why}); its lock is released")

    # -- the board ---------------------------------------------------------------
    def github_active(self):
        return self.github_on and not self.lockless

    def github_path(self, name):
        """logs/loop/<name>: github-dw.json (the lead's read), github.json (the
        dashboard's Needs you) and refresh-github (the dashboard's refresh link)."""
        return self.logs / "loop" / name

    def snapshot(self):
        rows = {}
        lead = None
        start = time.time()
        for srv in self.active():
            if srv.stopping:
                continue
            env = self.board_env(srv)
            if lead is None:
                lead = srv
                if self.github_active():
                    with contextlib.suppress(OSError):
                        self.github_path("github-dw.json").parent.mkdir(parents=True, exist_ok=True)
                    env["HARNEST_GITHUB_DW"] = str(self.github_path("github-dw.json"))
            rows[srv.name] = board.snapshot(srv.name, env)
        self.rows = rows
        if lead is not None:
            self.apply_github_dw(rows.get(lead.name), start)
        was = self.readable
        # no server left to read for (a drain with every one stopping) is no failed read
        self.readable = all(r is not None for r in rows.values()) if rows else was
        if not self.readable and was:
            bad = " ".join(n for n, r in rows.items() if r is None)
            self.say(f"[loop] could not read the issue board ({bad}); nothing new starts until it reads")
        elif self.readable and not was:
            self.say("[loop] the issue board reads again")
        items = board.items(rows, [s.name for s in self.profile.servers])
        if self.only_issues:
            parents = {r.number: r.parent for rs in rows.values() for r in rs or ()}
            items = [
                i for i in items if str(i.issue) in self.only_issues or str(parents.get(i.issue)) in self.only_issues
            ]
        self.items = items
        self.snap_last = time.monotonic()
        self.need_snapshot = False
        if self.prev_rows is not None and rows != self.prev_rows:
            self.idle_secs = self.poll
        self.prev_rows = rows

    # -- housekeeping (a thread: gh calls and bash, never on the dispatch path) --
    def housekeeping(self):
        """Once a poll, in a thread: harness.passes.housekeeping (external
        filings, the freeze's parks, the consolidation report) on the first server (they are shared); per server
        dw_frozen, release_freeze, pending_closures and the deployed head; on
        the first, curator_requests and the close reasons of the issues that left
        the board (the board itself is the snapshot's, apply_github_dw); then,
        with LOOP_PUSH_MAIN=1, this checkout's main to GitHub (harness/sync.py)."""
        srvs = [s for s in self.active() if not s.stopping]
        if not srvs:
            return {"servers": {}, "curator": None}
        lead = srvs[0]
        rc, out = self.item_pass(lead, "run")
        if rc != 0:
            lead.log.say(f"[loop] WARNING: housekeeping exited {rc}: {' | '.join(out.strip().splitlines()[-3:])}")
        res = {"servers": {}, "curator": None}
        held_on = self.held_servers()
        for srv in srvs:
            gen = srv.deploy_gen
            r = {"frozen": None, "freeze": None, "closures": None, "gen": gen}
            text = board.query("hk", srv.name, self.board_env(srv), *(["lead"] if srv is lead else []))
            if text is not None:
                for line in text.splitlines():
                    k, _, v = line.partition("\t")
                    if k in ("frozen", "freeze", "closures") or (k in ("curator", "delegate-suite") and srv is lead):
                        r[k] = v.strip()
                if srv is lead:
                    res["curator"] = r.pop("curator", None)
                    res["delegate_suite"] = r.pop("delegate-suite", None)
            if srv is lead:
                # the issues seen open that left the latest snapshot's board (apply_github_dw)
                rows_now = self.board_rows
                if rows_now is not None:
                    open_now = {row[0] for row in rows_now}
                    res["closed_reasons"] = self.read_close_reasons(set(self.seen), open_now, self.board_env(srv))
            r["deployed"] = None if srv.deploying else self.running_head(srv)
            if srv.name in held_on:
                r["develop"] = self.read_develop(srv)
            if srv.gate.parked and not srv.deploying:
                # a deploy failed twice: gpu:S stays held until S passes a preflight
                try:
                    deploy.preflight(srv.server, srv.url, srv.token)
                    r["preflight"] = ""
                except deploy.PreflightError as e:
                    r["preflight"] = str(e) or "failed"
            res["servers"][srv.name] = r
        if self.push_main:
            # what landed here (suite landings, curator, the nightly regression) goes to GitHub;
            # a failure is said once (not once a poll) and never costs this poll's board read
            if self.sync_say is None:
                self.sync_say = sync.SayOnChange(lead.log.say)
            try:
                sync.push_main(REPO, self.sync_say, timeout=self.git_timeout)
            except Exception as e:  # noqa: BLE001 - the loop runs unattended
                self.sync_say(f"[audit] WARNING: sync raised {e!r}; main not pushed this poll")
        return res

    def close_reason_of(self, n, env):
        """#n's stateReason (COMPLETED, NOT_PLANNED, DUPLICATE...) when it is
        closed; None when it is open or gh fails (asked again next poll)."""
        repo = os.environ.get("TICKET_REPO") or "dkackman/diffusers-workflow"
        try:
            p = subprocess.run(
                ["gh", "issue", "view", str(n), "--repo", repo, "--json", "state,stateReason"],
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=30,
            )
            v = json.loads(p.stdout) if p.returncode == 0 else {}
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return None
        if not isinstance(v, dict) or v.get("state") != "CLOSED":
            return None
        return v.get("stateReason") or "UNKNOWN"

    def read_close_reasons(self, seen, open_now, env=None):
        """The stateReason of each issue seen open that has left the board
        and is not read yet (at most CLOSE_READS_MAX)."""
        out = {}
        for n in sorted(seen - open_now - set(self.close_reasons))[:CLOSE_READS_MAX]:
            why = self.close_reason_of(n, env)
            if why is not None:
                out[n] = why
        return out

    def start_hk(self):
        self.hk_busy = True
        self.hk_last = time.monotonic()
        self.hk_thread = threading.Thread(target=self._hk_thread, daemon=True)
        self.hk_thread.start()

    def _hk_thread(self):
        try:
            self.q.put(("hk", self.housekeeping()))
        except Exception as e:  # noqa: BLE001 - the loop runs unattended
            self.q.put(("hk-error", repr(e)))

    def apply_hk(self, res):
        self.hk_busy = False
        self.hk_ready = True
        self.apply_develop(res)
        for name, r in res["servers"].items():
            srv = self.srv.get(name)
            if srv is None or not srv.active:
                continue
            if r["frozen"] in ("0", "1"):
                if srv.frozen != r["frozen"] and r["frozen"] == "1":
                    srv.log.say("[loop] dw stabilization freeze: docs/stabilization/FREEZE is on develop")
                srv.frozen = r["frozen"]
            if r["freeze"] is not None:
                fz = r["freeze"].strip()
                if fz != (srv.freeze or "") and fz:
                    srv.log.say(
                        "[loop] board unreadable: a release freeze is possible"
                        if fz == "UNKNOWN"
                        else f"[loop] release freeze {fz}: only release-blocker issues move"
                    )
                srv.freeze = fz
            if r["closures"] is not None:
                srv.closures = board.numbers(r["closures"])
            fresh = not srv.deploying and r["gen"] == srv.deploy_gen
            # after a failed deploy the head is "unknown" until a preflight passes
            if r["deployed"] and fresh and srv.gate.state != "failed" and head_sha(r["deployed"]):
                srv.deployed = r["deployed"]
            pf = r.get("preflight")
            if pf is not None and fresh and srv.gate.parked and "deploy" in srv.holds:
                if pf == "":
                    srv.deployed = r["deployed"] if head_sha(r["deployed"] or "") else "unknown"
                    srv.gate.reset()
                    srv.pf_said = ""
                    self.unhold(srv, "deploy")
                    srv.log.say(
                        f"[loop:deploy] {srv.name} passes its preflight again (it runs {srv.deployed}): "
                        f"gpu:{srv.name} is free"
                        + (
                            f"; develop {srv.parked_develop} is not deployed again until it moves"
                            if srv.parked_develop
                            else ""
                        )
                    )
                    self.need_snapshot = True
                    self._gpu_flags()
                elif pf != srv.pf_said:
                    srv.pf_said = pf
                    srv.log.say(f"[loop:deploy] {srv.name} still fails its preflight ({pf}); gpu:{srv.name} stays held")
        if res["curator"] is not None:
            self.curator = board.numbers(res["curator"])
        if res.get("delegate_suite") is not None:
            self.delegate_suite = board.numbers(res["delegate_suite"])
        if res.get("closed_reasons"):
            self.close_reasons.update(res["closed_reasons"])
            self.count_closed()

    # -- the board as the dashboard shows it (one read with "Needs you") ----------
    def apply_github_dw(self, lead_rows, start):
        """After the lead's snapshot: its HARNEST_GITHUB_DW file, when this read wrote
        it, is the Board (state.json) and the dw half of github.json. A failed read
        makes the board unreadable; a missing or older file keeps the last board."""
        if lead_rows is None:
            self.state.board(self.board_rows or [], False)
            return
        if not self.github_active():
            return
        try:
            d = json.loads(self.github_path("github-dw.json").read_text())
            at = int(d["at"])
            status, issues = list(d["status"]), list(d["issues"])
        except (OSError, ValueError, KeyError, TypeError) as e:
            self.board_file_missing(f"logs/loop/github-dw.json is unreadable ({type(e).__name__})")
            return
        if at < int(start):
            self.board_file_missing("this read wrote no logs/loop/github-dw.json")
            return
        if self.board_file_said:
            self.board_file_said = None
            self.say("[loop] the board read writes logs/loop/github-dw.json again; the Board is current")
        self.apply_board(board.status_rows("\n".join(status)), at)
        self.github_issues, self.github_fetched = issues, at
        self.write_github()

    def board_file_missing(self, why):
        """The read succeeded but left no board file: the Board keeps its last rows
        (no longer marked unreadable) and the log says so once, not once a poll."""
        if self.board_rows is not None:
            self.state.board(self.board_rows, True)
        if why != self.board_file_said:
            self.board_file_said = why
            self.say(f"[loop] {why}: the Board keeps its last rows")

    def apply_board(self, rows, fetched):
        """The board's rows ([number, status, owner, title]), read at <fetched>."""
        if rows != self.board_rows:
            self.print_board(rows)
        self.board_rows = rows
        self.seen.update(r[0] for r in rows)
        self.state.board(rows, True, fetched)
        self.count_closed()

    def count_closed(self):
        if self.board_rows is None:
            return
        left = self.seen - {r[0] for r in self.board_rows}
        self.state.closed(sum(1 for n in left if self.close_reasons.get(n) == "COMPLETED"))

    def attn_due(self, now):
        """The other fetch (harnest, advisories): at most once a poll, one at a time;
        now when the dashboard's refresh link asked."""
        if not self.github_active() or self.attn_busy:
            return False
        return self.attn_asked or now - self.attn_last >= self.poll

    def start_attn(self):
        self.attn_busy = True
        self.attn_asked = False
        self.attn_last = time.monotonic()
        self.attn_thread = threading.Thread(target=self._attn_thread, daemon=True)
        self.attn_thread.start()

    def _attn_gh(self, args, env=None):
        if self.attn_stopping.is_set():
            raise RuntimeError("the loop is stopping")
        return attention.gh_json(args, env)

    def _attn_thread(self):
        try:
            self.attn.run()
            self.q.put(("attn",))
        except Exception as e:  # noqa: BLE001 - the loop runs unattended
            self.q.put(("attn-error", repr(e)))

    def write_github(self):
        """logs/loop/github.json: the dashboard's "Needs you", from the lead's last read
        (dw owner:don) and the other fetch. Never raises."""
        if not self.github_active() or self.github_fetched is None:
            return
        try:
            o = self.attn.snapshot()
            attention.write_json(
                self.github_path("github.json"),
                {
                    "fetched": self.github_fetched,
                    "other_fetched": o["fetched"],
                    "items": attention.dw_items(self.github_issues) + o["items"],
                    "errors": o["errors"],
                },
            )
        except Exception as e:  # noqa: BLE001
            with contextlib.suppress(Exception):
                self.say(f"[loop] could not write github.json: {e!r}")

    def refresh_flag(self):
        """The dashboard's refresh link (logs/loop/refresh-github): a board read and
        the other fetch, now."""
        if not self.github_active():
            return
        f = self.github_path("refresh-github")
        if not f.exists():
            return
        try:
            f.unlink()
        except OSError as e:
            # not honoured: a flag that stays would force a read on every wake
            if not self.refresh_flag_said:
                self.refresh_flag_said = True
                self.say(f"[loop] cannot remove logs/loop/refresh-github ({e.strerror}): the refresh link is ignored")
            return
        self.refresh_flag_said = False
        self.need_snapshot = True
        self.attn_asked = True

    def print_board(self, rows):
        srv = self.primary_srv()
        lines = [f"--- {ts()} tickets, {' '.join(s.name for s in self.active())} ---"]
        lines += [f"  #{n:<4} {st:<24} {ow:<18} {t}" for n, st, ow, t in rows]
        for rs in list(self.rows.values())[:1]:
            for r in rs or ():
                if r.queue == "stranded":
                    lines.append(f"  STRANDED #{r.number}: {r.reason}")
        for p in self.suite_problems[-5:]:
            lines.append(f"  SUITE {p['result'].upper()} {p['label']}: kept on {p.get('branch') or 'a branch'} for Don")
        for line in lines:
            srv.log.say(line)

    # -- what to offer -----------------------------------------------------------
    def cooling(self, key):
        t = self.last_finish.get(key)
        if t is None:
            return False
        wait = ISSUELESS_COOLDOWN if key[1] is None else self.poll
        b = self.backoff.get(key)
        if b is not None:
            wait = max(wait, b[1])
        return time.monotonic() - t < wait

    def offer(self):
        """The items the scheduler may start now, in board order."""
        if not self.readable:
            return []
        out = []
        verify_wait = set()
        for srv in self.active():
            verify_wait.update((srv.name, n) for n in srv.waiting)
        running_kinds = {(r.server, r.item.queue) for r in self.running.values()}
        stopping = {s.name for s in self.srv.values() if s.stopping or not s.active}
        lem_queued = False
        for it in self.items:
            if it.queue in DEPLOY_KINDS and (it.server, it.issue) in verify_wait:
                continue  # waits for a deploy
            if it.queue in ("lead:design", "lead:decompose"):
                if not self.lead_design and not self.lockless:
                    continue  # LEAD_DESIGN_IN_LOOP=0: left to a hand run of run-features.sh
                srv = self.srv.get(it.server) if it.server and not it.candidates else None
                if srv is not None and srv.frozen == "1":
                    continue  # features_pass holds them in a stabilization freeze
                if it.candidates:
                    cands = tuple(c for c in it.candidates if not (c in self.srv and self.srv[c].frozen == "1"))
                    if not cands:
                        continue
                    it = dataclasses.replace(it, candidates=cands)
            # a server-free item (it has candidates) runs on any of them, whether or not
            # its verify server (it.server) is driven now: its verify waits for that one
            if it.server in stopping and not it.candidates:
                continue
            if it.candidates:
                cands = tuple(c for c in it.candidates if c not in stopping)
                if not cands:
                    continue
                it = dataclasses.replace(it, candidates=cands)
            out.append(it)
        primary = self.profile.servers[0].name
        for it in self.items:  # waiting for a deploy counts: it is queued
            # a server-free item counts for the server it will be verified on, not every slot
            if it.server == primary or (it.server is None and primary in it.candidates):
                lem_queued = True
        for srv in self.active():
            if srv.stopping or not self.hk_ready:
                continue
            if srv.closures and (srv.name, "tester:task") not in running_kinds:
                if not self.only_issues or any(str(n) in self.only_issues for n in srv.closures):
                    it = Item("tester:closures", None, srv.name)
                    # one cooling down (or excluded) does not keep the standing task out
                    if self.offerable(it):
                        out.append(it)
        lead = self.primary_srv()
        if self.hk_ready and self.curator and not lead.stopping and not (lead.freeze or ""):
            for n in self.curator:
                if not self.only_issues or str(n) in self.only_issues:
                    out.append(Item("curator", n, lead.name))
            for n in self.delegate_suite:
                if not self.only_issues or str(n) in self.only_issues:
                    out.append(Item("delegate:suite", n, lead.name))
        lemsrv = self.srv.get(primary)
        if (
            lemsrv is not None
            and lemsrv.active
            and not lemsrv.stopping
            and self.hk_ready
            and not (lemsrv.freeze or "")
            and not lem_queued
            and not lemsrv.holds
            and self.sched.gpu_idle(primary)
            and (primary, "tester:closures") not in running_kinds
            and not any(i.queue == "tester:closures" and i.server == primary for i in out)
            and time.time() - self.task_last >= self.task_gap * self.task_dry_factor()
        ):
            out.append(Item("tester:task", None, primary))
        busy = self.busy_set()
        return [i for i in out if self.offerable(i) and not busy(i)]

    def busy_set(self):
        """A test for "may <item> not start now?" from busy_issues(), as the
        running sessions stand at this call."""
        busy, build_busy = self.busy_issues(), self.busy_issues(build=True)

        def test(i):
            if i.queue == "curator" or i.issue is None:
                return False
            return i.issue in (build_busy if i.queue == "lead:build" else busy)

        return test

    def busy_issues(self, build=False):
        """Issues no new session may start on. One session per issue: a
        hand-off flips the labels before the item that made it has ended (its
        audit, ledger and arch-review step still run), and the next queue's
        key differs, so the scheduler would start it beside that one. Widened
        for parallel code (R17 1b): a running fix's batch members (its triage
        comment's `batch with`), and every stage of a feature with a running
        `lead:build`, so a feature's stages build in order. With build=True,
        the set a new `lead:build` is checked against: every stage of a
        feature with any running code item (fix, build, close-out), so a
        build never starts beside a fix on a sibling stage. Curator issues are
        the harness repo's numbers."""
        busy, features = set(), set()
        for r in self.running.values():
            if r.item.issue is None or r.item.queue == "curator":
                continue
            busy.add(r.item.issue)
            busy.update(r.batch)
            if r.item.parent is not None and (r.item.queue == "lead:build" or (build and r.item.queue in CODE_QUEUES)):
                features.add(r.item.parent)
        if features:
            busy.update(i.issue for i in self.items if i.parent in features and i.issue is not None)
            for rows in self.rows.values():
                busy.update(row.number for row in rows or () if row.parent in features)
        return busy

    def batch_of(self, item):
        """The issues an `implementer:fix` item also works: those its latest
        `triage: batch with #a, #b` comment names (one gh call), else []."""
        if item.queue != "implementer:fix" or item.issue is None:
            return []
        repo = os.environ.get("TICKET_REPO") or "dkackman/diffusers-workflow"
        owner = os.environ.get("TICKET_OWNER") or "dkackman"
        return tickets.batch_members(repo, item.issue, owner)

    def task_dry_factor(self):
        """The dry-round rule: how many times TESTER_TASK_GAP_SECS the
        standing task waits now (harness/task_dry.py)."""
        return task_dry.factor(self.logs, self.task_dry_rounds, self.task_dry_max)

    def over_budget(self):
        """DAY_BUDGET_USD is spent for today (logs/spend.tsv): nothing new
        starts. Said once a day; the day turning lifts it."""
        day = time.strftime("%Y-%m-%d", self.localtime())
        if not spend.reached(self.logs, self.day_budget, day):
            if self.budget_said:
                self.budget_said = ""
                self.say("[loop] day budget: a new day, starting again")
            return False
        if self.budget_said != day:
            self.budget_said = day
            self.say(
                f"[loop] day budget reached (${spend.today(self.logs, day):.2f}"
                f" of DAY_BUDGET_USD=${self.day_budget:g} today): no session starts before midnight"
            )
        return True

    def offerable(self, it):
        return (
            (not self.only or it.queue in self.only)
            and not self.cooling(it.key)
            and it.key not in self.done_keys
            and not self.is_held(it)
        )

    def held_servers(self):
        with self.held_mx:
            return {server for server, _ in self.held.values()}

    def read_develop(self, srv):
        """origin/<branch> in the server's source checkout, fetched under the git lock, every step
        bounded; "" when it cannot be read. Housekeeping's thread only, never the dispatch path."""
        t, d = self.git_timeout, decision_dir(srv)
        with self.git_mx:
            git("-C", d, "fetch", "-q", "origin", self.branch(), timeout=t)
            r = git("-C", d, "rev-parse", "--short", f"refs/remotes/origin/{self.branch()}", timeout=t)
        return r.stdout.strip() if r.returncode == 0 else ""

    def apply_develop(self, res):
        """Housekeeping's develop reads, on the main thread: the first sha read for a hold is its
        base; a later, different one releases it. An unreadable sha ("") changes nothing."""
        for name, r in res["servers"].items():
            sha = r.get("develop")
            if not sha:
                continue
            with self.held_mx:
                for issue, (server, base) in list(self.held.items()):
                    if server != name:
                        continue
                    if not base:
                        self.held[issue] = (server, sha)
                    elif sha != base:
                        del self.held[issue]
                        self.srv[name].log.say(f"[loop] develop moved to {sha}: #{issue} is offered again")
                held = {n: v[1] for n, v in self.held.items()}
            self.state.held(held)

    def is_held(self, it):
        """An issue whose session stopped after three refused pushes waits until origin/develop
        has moved from where it was then: another session's landing is what it merges with.
        Reads only; housekeeping refreshes develop, so this never touches git."""
        with self.held_mx:
            return it.issue is not None and it.issue in self.held

    def record_landing(self, rec, srv):
        """A code session ended: count its refused pushes from its raw streams (from where its
        item started), read what it landed on origin/develop since its tree's base, write both to
        state.json when there is either, and hold its issue when it stopped after three refusals
        with nothing landed."""
        issue = rec.item.issue
        refused, commits = 0, []
        if rec.cost_from is not None:
            tag = stream_tag(rec.last)
            sfx = rec.sfx if rec.sfx is not None else srv.sfx
            paths = {p: rec.cost_from.get(p, 0) for p in live_cost.streams(self.logs, tag, sfx)}
            refused = landing.refused_pushes(paths)
        if issue is not None and agent_trees():
            # the session pushed from the agent's clone: Don's mirror learns it by a fetch, under
            # the git lock like every fetch the driver makes there
            with self.git_mx:
                commits = landing.landed(
                    self.code_mirror,
                    rec.code_tree.base,
                    f"#{issue}",
                    self.branch(),
                    fetch=True,
                    timeout=self.git_timeout,
                )
        elif issue is not None:  # reads refs only: no git_mx, so this never waits on housekeeping's fetch
            commits = landing.landed(self.code_src, rec.code_tree.base, f"#{issue}", self.branch())
        if commits or refused:  # a triage, skip, park or "held by another loop" pushed nothing: no landing
            self.state.landing(rec.server, issue, rec.label, refused, commits, time.time())
        if issue is None:
            return
        if refused >= landing.STOP_AFTER and not commits:
            with self.held_mx:
                self.held[issue] = (rec.server, "")
            srv.log.say(f"[loop] {rec.label} stopped after {refused} refused pushes: held until develop moves")
        else:
            with self.held_mx:
                self.held.pop(issue, None)
        with self.held_mx:
            held = {n: v[1] for n, v in self.held.items()}
        self.state.held(held)

    # -- dispatch ----------------------------------------------------------------
    def lead_slot_tree(self):
        """The first lead slot tree no running item holds, <LEAD_TREE>-s<N> for N up to
        LOOP_LEAD_SLOTS; None when every one is held (the scheduler's leadtree cap keeps that
        from happening)."""
        held = {r.lead_tree for r in self.running.values()}
        for n in range(1, self.lead_slots + 1):
            path = f"{self.lead_tree}-s{n}"
            if path not in held:
                return path
        return None

    def free_slot(self):
        n = 1
        while f"s{n}" in self.running:
            n += 1
        return f"s{n}"

    def dispatch(self):
        if self.max_sessions and self.sessions >= self.max_sessions:
            return 0
        if self.stop_signal:
            return 0
        if self.over_budget():
            return 0
        offered = self.offer()
        self.state.offered(offered)
        self.sched.offer(offered)
        started = 0
        busy = None
        for item, server in self.sched.next_dispatches():
            if self.max_sessions and self.sessions >= self.max_sessions:
                self.sched.finished(item, server, False)
                continue
            if busy is not None and busy(item):
                # an item started this round made it busy (a batch member, a
                # sibling stage): back to the scheduler, offered next wake
                self.sched.put_back(item, server)
                continue
            if self.launch(item, server):
                started += 1
                busy = self.busy_set()
        return started

    def move_claim(self, item, server, lg):
        """A GPU item whose claim holder isn't driven (harness/board.py moved_from): move
        the issue's own claim to <server> before its session starts, so the session's
        guard and the next board read see it there. False when the relabel failed: the
        item waits for the next wake."""
        row = next((r for r in (self.rows.get(server) or ()) if r.number == item.issue), None)
        old = board.moved_from(item, row)
        if old is None:
            return True
        repo = os.environ.get("TICKET_REPO") or "dkackman/diffusers-workflow"
        warn = tickets.move_claim(repo, item.issue, old, server, row.backend)
        if warn is None:
            lg.say(f"[loop] WARNING: could not move #{item.issue}'s claim from {old} to {server}; it waits")
            return False
        self.need_snapshot = True
        lg.say(
            f"[loop] {ts()} #{item.issue} ({item.queue}): claim moved target:{old} -> target:{server} "
            f"({old} is not driven by this loop)" + (f"; WARNING: {warn}" if warn else "")
        )
        return True

    def launch(self, item, server):
        srv = self.srv[server]
        slot = self.free_slot()
        last = f"logs/.last-session.item.{slot}"
        env = self.env_for(srv, last)
        try:
            tsfx = self.verify_env(env, item, server)
        except ProfileError as e:
            srv.log.say(f"[loop] WARNING: no verify server for {label_of(item)} ({e}); not started")
            self.sched.finished(item, server, False)
            self.last_finish[item.key] = time.monotonic()
            return False
        if item.queue in SHARED_ENV:
            env["SHARED_PASSES"] = "1"
        lg = self.log_for(item, srv)
        if not self.move_claim(item, server, lg):
            self.sched.finished(item, server, False)
            self.last_finish[item.key] = time.monotonic()
            return False
        if item.queue in DELEGATE_KINDS:
            env["HARNEST_LOOP_LOG"] = lg.path
        fam = TREE_FAMILY.get(item.queue)
        own_tree = None
        if fam:
            tree_dir = (srv.export if srv.export and fam.startswith("tester") else srv.plugin_tree) + TREE_SUFFIX[fam]
            if fam in OWN_TREE:
                # its own tree, made for it and removed after it: two reviews
                # that overlap never share one (nor see it reset mid-session)
                tree_dir = own_tree = f"{tree_dir}-{slot}"
            env["PLUGIN_TREE"] = tree_dir
            others = [r for r in self.running.values() if r.server == server and TREE_FAMILY.get(r.item.queue) == fam]
            must = fam == "tester-gpu" or own_tree is not None
            if must or not others:
                with self.git_mx:
                    at = self.refresh_tree(srv, tree_dir, fam)
                if at:
                    srv.log.say(
                        f"[loop] {fam} tree: origin/{self.branch()} @ {at}" + (f" ({tree_dir})" if own_tree else "")
                    )
                elif must or not plugin_export.ready(tree_dir):
                    # a gpu tester verifies against develop's plugin: never a stale one
                    srv.log.say(
                        f"[loop] WARNING: could not refresh the {fam} tree {tree_dir}; "
                        f"{label_of(item)} waits for the next wake"
                    )
                    self.sched.finished(item, server, False)
                    if own_tree:
                        self.drop_own_tree(srv, own_tree)
                    return False
                else:
                    srv.log.say(
                        f"[loop] WARNING: could not refresh the {fam} tree {tree_dir}; the session reads the previous one"
                    )
        if item.queue == "reviewer:ui":
            # its check runs with the UI tools (ui/node_modules) of the code checkout, brought up
            # to develop's lockfile here as for a code item
            env["SOURCE_DIR"] = self.code_src
            try:
                with self.git_mx:
                    self.follow_develop(srv, at)
                    self.ensure_tools(srv, ui=True)
            except Exception as e:  # noqa: BLE001 - the pass says what is missing
                srv.log.say(f"[loop] WARNING: could not ready the UI tools for {label_of(item)} ({e})")
            if self.stop_signal:
                self.sched.finished(item, server, False)
                if own_tree:
                    self.drop_own_tree(srv, own_tree)
                return False
        ltree = None
        if item.queue in LEAD_QUEUES:
            # its lead slot's own detached tree of the code checkout, at origin/develop: reset
            # here, before the session starts, never while one reads it (lib/features-pass.sh
            # reads HARNEST_LEAD_TREE and skips its own refresh)
            ltree = self.lead_slot_tree()
            at = None
            if ltree is not None:
                with self.git_mx:
                    at = refresh_plugin_tree(
                        self.code_src, ltree, self.branch(), timeout=self.git_timeout, **tree_runners()
                    )
            if not at:
                srv.log.say(
                    f"[loop] WARNING: could not refresh a lead tree ({ltree or 'every slot held'}) "
                    f"from {self.code_src}; {label_of(item)} waits for the next wake"
                )
                self.sched.finished(item, server, False)
                return False
            srv.log.say(f"[loop] lead tree: origin/{self.branch()} @ {at} ({ltree})")
            env["SOURCE_DIR"] = self.code_src
            env["HARNEST_DW_MIRROR"] = self.code_decisions()
            env["HARNEST_LEAD_TREE"] = ltree
        ctree = None
        started = False
        try:
            if item.queue in CODE_QUEUES:
                # its own worktree of SOURCE_DIR at origin/develop (R17 1b): code items run side by
                # side, and none works in SOURCE_DIR itself. The fetch, SOURCE_DIR following develop
                # and the ratchet's tools happen here, under the git lock, each bounded; the pass,
                # handed HARNEST_BASE_COMMIT, does none of them
                try:
                    with self.git_mx:
                        # at `all` (R18 stage 2) the base is Don's mirror's develop, and every
                        # command in the clone and the tree runs as the agent
                        at_all = {"mirror": self.code_mirror, **tree_runners()} if agent_trees() else {}
                        ctree = code_tree.make(
                            self.code_src, slot, self.branch(), timeout=self.git_timeout, say=srv.log.say, **at_all
                        )
                        self.follow_develop(srv, ctree.base)
                        self.ensure_tools(srv)
                except Exception as e:  # noqa: BLE001 - a git failure must not take the loop down
                    srv.log.say(f"[loop] WARNING: no code tree for {label_of(item)} ({e}); not started")
                    self.sched.finished(item, server, False)
                    self.last_finish[item.key] = time.monotonic()
                    return False
                if self.stop_signal:  # a signal came during the install: the driver is stopping
                    self.sched.finished(item, server, False)
                    return False
                env["SOURCE_DIR"] = self.code_src  # not the verify server's own clone
                env["HARNEST_DW_MIRROR"] = self.code_decisions()
                env["HARNEST_CODE_TREE"] = ctree.path
                env["HARNEST_BASE_COMMIT"] = ctree.base
                # dw's pytest.ini runs -n auto, one xdist worker per core for each code slot's
                # pytest; a share of the cores each keeps the Mac from oversubscribing (load 80
                # on 12 cores at 4 slots). One set in the driver's environment wins.
                if not os.environ.get("PYTEST_XDIST_AUTO_NUM_WORKERS"):
                    env["PYTEST_XDIST_AUTO_NUM_WORKERS"] = str(max(1, (os.cpu_count() or 1) // self.code_slots))
            tree = None
            if item.queue in SUITE_WRITERS:
                try:
                    tree = suite_tree.make(REPO, f"item-{slot}", say=srv.log.say)
                    # R18: an agent user edits its working files, never its git metadata
                    user = agent_user.user_for(item.queue)
                    if user:
                        agent_user.share_tree(tree.path, user)
                except Exception as e:  # noqa: BLE001 - a git failure must not take the loop down
                    srv.log.say(f"[loop] WARNING: no suite tree for {label_of(item)} ({e}); not started")
                    self.sched.finished(item, server, False)
                    self.last_finish[item.key] = time.monotonic()
                    return False
                env["HARNEST_SESSION_TREE"] = tree.path
                env["HARNEST_SESSION_BASE"] = tree.base
            # Its own file per run: a straggler of the slot's previous item may
            # still write to that one's (ended() renames it to .item.<slot>.out).
            self.out_seq += 1
            out = self.logs / f".item.{slot}.{os.getpid()}-{self.out_seq}.out"
            cost_from = live_cost.offsets(self.logs, stream_tag(last), tsfx)
            # read before the child starts: a slow gh never leaves a started
            # child with no pipe reader and no Running record
            batch = self.batch_of(item)
            try:
                proc = self.runner.start(item, server, slot, env)
            except OSError as e:
                srv.log.say(f"[loop] WARNING: could not start {label_of(item)}: {e}")
                if tree is not None:
                    suite_tree.remove(REPO, tree.path)
                if own_tree:
                    self.drop_own_tree(srv, own_tree)
                self.sched.finished(item, server, False)
                self.last_finish[item.key] = time.monotonic()
                return False
            started = True
        finally:
            if ctree is not None and not started:
                # whatever stopped it between the make and the start (a non-OSError too)
                code_tree.remove(self.code_src, ctree, **tree_runners())
        rec = Running(item, server, slot, proc, time.time(), REPO / last, out, tree, label_of(item))
        rec.own_tree = own_tree
        rec.cost_from = cost_from
        rec.sfx = tsfx
        rec.batch = batch
        rec.code_tree = ctree
        rec.lead_tree = ltree
        self.running[slot] = rec
        self.sessions += 1
        if self.once:
            self.done_keys.add(item.key)
        if item.queue == "tester:task":
            self.task_last = time.time()
            with contextlib.suppress(OSError):
                task_dry.mark_run(self.logs, self.task_last)
        lg.say(f"[loop] {ts()} start {rec.label} ({item.queue}) on {server}, slot {slot}")
        self.state.session_started(
            item,
            server,
            rec.label,
            role_model(item.queue.split(":")[0]),
            Path(lg.path).name,
            branch=ctree.branch if ctree is not None else None,
        )
        threading.Thread(target=self._wait, args=(rec,), daemon=True).start()
        self._gpu_flags()
        return True

    def _read(self, rec):
        rejected = False
        try:
            with open(rec.out, "wb") as f:
                for line in rec.proc.stdout:
                    f.write(line)
                    f.flush()
                    if not rejected and b"rate-limit: status=rejected" in line:
                        rejected = True
                        self.q.put(("ratelimit", rec, line.decode("utf-8", "replace")))
        except (OSError, ValueError):
            pass
        if rec.done:  # ended() came first: it left the file to us
            self._keep_out(rec)

    def _keep_out(self, rec):
        """The slot's last output stays as logs/.item.<slot>.out."""
        with contextlib.suppress(OSError):
            os.replace(rec.out, self.logs / f".item.{rec.slot}.out")

    def _wait(self, rec):
        # The item's end is its exit, not its pipe's: a straggler that keeps
        # the pipe open must not hold the slot.
        reader = threading.Thread(target=self._read, args=(rec,), daemon=True)
        rec.reader = reader
        reader.start()
        rec.proc.wait()
        reader.join(timeout=10)
        self.q.put(("exit", rec))

    def ended(self, rec):
        srv = self.srv[rec.server]
        rc = rec.proc.returncode
        lg = self.log_for(rec.item, srv)
        self.running.pop(rec.slot, None)
        cost = cost_of(rec.last)
        self.state.session_ended(rec.item, rec.server, cost)
        if rc != 0:
            tail = ""
            with contextlib.suppress(OSError):
                tail = " | ".join(Path(rec.out).read_text(errors="replace").strip().splitlines()[-3:])
            lg.say(f"[loop] WARNING: {rec.label} item exited {rc}: {tail}")
        if not rec.paused and (outcome.rejected(rec.last) or outcome.rejected(rec.out)):
            self.rate_limited(outcome.rejected_until(rec.out) or outcome.rejected_until(rec.last))
        if rec.tree is not None:
            self.land(rec, srv)
        if rec.own_tree:
            self.drop_own_tree(srv, rec.own_tree)
        if rec.code_tree is not None:
            try:
                self.record_landing(rec, srv)
            except Exception as e:  # noqa: BLE001 - bookkeeping must not keep the slot from ending
                lg.say(f"[loop] WARNING: could not record {rec.label}'s landing: {e}")
            # its work is on develop or on its pushed branch by now; what it left uncommitted goes
            code_tree.remove(self.code_src, rec.code_tree, **tree_runners())
        self.sched.finished(rec.item, rec.server, rc == 0)
        self.last_finish[rec.item.key] = time.monotonic()
        try:
            ran = os.path.getsize(rec.last) > 0
        except OSError:
            ran = False
        if ran:
            self.backoff.pop(rec.item.key, None)
        else:
            prev = self.backoff.get(rec.item.key)
            secs = EMPTY_BACKOFF if prev is None else min(prev[1] * 2, EMPTY_BACKOFF_MAX)
            self.backoff[rec.item.key] = (self.last_finish[rec.item.key], secs)
            lg.say(f"[loop] {rec.label} ran no session; not offered again for {secs}s")
        if rec.item.queue in CLOSURE_KINDS:
            srv.closures = []  # read again at the next housekeeping
        lg.say(
            f"[loop] {ts()} end {rec.label} on {rec.server} (exit {rc}"
            + (f", ${cost:.2f}" if cost is not None else "")
            + f", {int(time.time() - rec.started)}s)"
        )
        self.need_snapshot = True
        self._gpu_flags()
        rec.done = True
        if rec.reader is None or not rec.reader.is_alive():
            self._keep_out(rec)

    def drop_own_tree(self, srv, tree):
        """Removes an item's own plugin tree (a worktree of the server's
        source checkout). A failure is logged and harmless: the next item on
        that slot resets the same path to origin/<branch> before it starts."""
        p = tree_git()("-C", srv.source_dir, "worktree", "remove", "--force", tree, timeout=self.git_timeout)
        if p.returncode != 0 and os.path.exists(tree):
            srv.log.say(f"[loop] WARNING: could not remove the item tree {tree}: {p.stderr.strip()[:200]}")

    def follow_develop(self, srv, base):
        """SOURCE_DIR to <base> (origin/develop, just fetched), detached: no session works in
        it now (R17 1b), and ensure_arch_tools installs from its pyproject.toml. Its code and
        plugin trees are detached too, so nothing needs it on a branch. Local changes there
        are Don's: left alone, with a warning (once, until it is clean again)."""
        d, t, run_git = self.code_src, self.git_timeout, tree_git()
        st = run_git("-C", d, "status", "--porcelain", "--untracked-files=no", timeout=t)
        if st.returncode != 0 or st.stdout.strip():
            if not self.src_dirty:
                srv.log.say(
                    f"[loop] WARNING: SOURCE_DIR {d} has local changes (or git status failed); not moved to "
                    f"origin/{self.branch()} {base[:9]}, so the ratchet's tools install from its own pyproject.toml"
                    " (said once, until it is clean)"
                )
            self.src_dirty = True
            return
        self.src_dirty = False
        co = run_git("-C", d, "checkout", "-q", "--detach", base, timeout=t)
        if co.returncode != 0:
            srv.log.say(f"[loop] WARNING: could not move SOURCE_DIR {d} to {base[:9]}: {co.stderr.strip()[:200]}")

    def sweep_code_trees(self, srv):
        """At startup, with nothing running: a code tree left by a stopped item, or on a slot
        LOOP_CODE_SLOTS no longer has, is removed (registered or not). Only <SOURCE_DIR>-code-s<N>:
        a directory of Don's that merely starts the same is never touched."""
        src = self.code_src
        prefix = code_tree.tree_path(src, "")
        listed = tree_git()("-C", src, "worktree", "list", "--porcelain", timeout=self.git_timeout).stdout
        paths = {ln[len("worktree ") :] for ln in listed.splitlines() if ln.startswith("worktree ")}
        parent = os.path.dirname(prefix) or "."
        with contextlib.suppress(OSError):
            paths |= {os.path.join(parent, n) for n in os.listdir(parent)}
        for p in sorted(x for x in paths if code_tree.is_slot_tree(src, x)):
            code_tree.remove(src, p, **tree_runners())
            srv.log.say(f"[loop] removed the leftover code tree {p}")

    def suite_paths(self, srv):
        if srv.server.primary:
            return list(suite_tree.DEFAULT_PATHS)
        perf = self.profile.get("suite.perf_dir", "regression-perf")
        res = self.profile.get("suite.results_dir", "regression-results")
        return ["regression-suite-*.md", "contract/cases", f"{perf}/{srv.name}", f"{res}/{srv.name}"]

    def land(self, rec, srv):
        note = {}
        try:
            note = json.loads(Path(str(rec.last) + ".land").read_text())
        except (OSError, ValueError):
            note = {}
        msg = note.get("msg") or f"suite: {rec.label} left suite edits and no land note"
        name = note.get("name") or NO_NOTE[0]
        email = note.get("email") or NO_NOTE[1]
        branch = []

        def say(line):
            srv.log.say(line)
            if "kept on branch " in line:
                branch.append(line.split("kept on branch ", 1)[1].split()[0])

        renamed = {}
        try:
            result = suite_tree.land(
                REPO,
                rec.tree,
                msg,
                name,
                email,
                say,
                suite_tree.SuiteLock(str(self.logs)),
                paths=self.suite_paths(srv),
                logs=str(self.logs / ".land"),
                kind=note.get("kind", ""),
                renamed=renamed,
            )
        except Exception as e:  # noqa: BLE001 - nothing is dropped: the tree stays for make() to strand
            srv.log.say(
                f"[audit] WARNING: could not land {rec.label}'s suite tree {rec.tree.path}: {e!r}; it is left in place ({suite_tree.KEPT})"
            )
            result = "error"
        if result in ("conflict", "stranded", "error"):
            srv.log.say(
                f"[audit] WARNING: {rec.label}'s suite edits did not land cleanly ({result})"
                + (f"; kept on branch {branch[-1]}" if branch else "")
            )
            p = {"at": time.time(), "label": rec.label, "issue": rec.item.issue, "server": rec.server, "result": result}
            if branch:
                p["branch"] = branch[-1]
            self.suite_problems.append(p)
            self.state.suite_problem(p)
        if renamed and result in ("landed", "stranded") and rec.item.issue is not None:
            # its issue's comments name the ids the session chose; say where they landed
            repo = (
                (os.environ.get("HARNESS_REPO") or "dkackman/harnest")
                if rec.item.queue.startswith("curator")
                else (os.environ.get("TICKET_REPO") or "dkackman/diffusers-workflow")
            )
            if not tickets.note_renumbered(repo, rec.item.issue, renamed):
                srv.log.say(f"[audit] WARNING: could not tell {repo}#{rec.item.issue} its suite cases were renumbered")
        if result != "error":
            suite_tree.remove(REPO, rec.tree.path)
        with contextlib.suppress(OSError):
            os.unlink(str(rec.last) + ".land")

    def rate_limited(self, epoch):
        now = time.time()
        if not epoch and self.paused_until > now:
            return  # already paused; a second unnamed reset must not push it out
        until = epoch + 60 if epoch else now + self.rl_fallback
        if until <= now or until <= self.paused_until:
            return
        self.paused_until = until
        self.sched.pause_until(time.monotonic() + (until - now))
        self.state.status("paused-rate-limit")
        self.say(
            f"[loop] rate limit rejected: no session starts until {time.strftime('%H:%M:%S', time.localtime(until))}"
        )

    def _gpu_flags(self):
        for name in self.srv:
            try:
                self.gpu_busy[name] = not self.sched.gpu_idle(name)
            except Exception:  # noqa: BLE001
                pass

    # -- holds -------------------------------------------------------------------
    def hold(self, srv, reason):
        srv.holds.add(reason)
        self.sched.hold(srv.name, ",".join(sorted(srv.holds)))

    def unhold(self, srv, reason):
        srv.holds.discard(reason)
        if srv.holds:
            self.sched.hold(srv.name, ",".join(sorted(srv.holds)))
        else:
            self.sched.unhold(srv.name)

    def gpu_running(self, srv):
        return (
            any(r.server == srv.name and r.item.queue in GPU_KINDS for r in self.running.values())
            or srv.regression is not None
        )

    # -- deploys -----------------------------------------------------------------
    def deploy_check(self):
        if self.lockless:
            return
        """The deploy rule, each wake. A failed deploy keeps gpu:S held (its
        head is "unknown": what S runs can't be told) through the retry
        window and the retry; after the second failure (the park) until S
        passes a preflight again (housekeeping checks it each poll)."""
        for srv in self.active():
            if srv.stopping:
                continue
            # what waits on S's head: ready verifies and answers (a running one waits for nothing)
            running = {r.item.key for r in self.running.values()}
            ready = [
                i.issue
                for i in self.items
                if i.queue in DEPLOY_KINDS
                and i.server == srv.name
                and i.key not in running
                and (not self.only or i.queue in self.only)
            ]
            runnable = {}
            changed = False
            if ready or srv.gate.state in ("draining", "deploying") or srv.gate.parked:
                t, d = self.git_timeout, decision_dir(srv)
                with self.git_mx:
                    fetch = git("-C", d, "fetch", "-q", "origin", self.branch(), timeout=t)
                if fetch.returncode == 124:
                    srv.log.say(f"[loop:deploy] WARNING: {fetch.stderr.strip().splitlines()[-1]}")
                dev = git("-C", d, "rev-parse", "--short", f"origin/{self.branch()}", timeout=t)
                dev = dev.stdout.strip() if dev.returncode == 0 else ""
                if dev and dev != srv.develop:
                    if srv.parked_develop and dev != srv.parked_develop:
                        if srv.gate.parked and "deploy" in srv.holds:
                            srv.log.say(
                                f"[loop:deploy] develop moved to {dev}: deploying it to {srv.name} "
                                f"(gpu:{srv.name} is still held)"
                            )
                            srv.gate.reset()
                            srv.gate.set_state("draining")
                        else:
                            srv.log.say(f"[loop:deploy] develop moved to {dev}: deploys to {srv.name} are tried again")
                            srv.gate.reset()
                        srv.parked_develop = ""
                    srv.develop = dev
                changed = server_paths_changed(d, srv.deployed, f"origin/{self.branch()}", timeout=t)
                for n in ready:
                    runnable[n] = (not changed) or runnable_now(d, n, srv.deployed, timeout=t)
            srv.waiting = [n for n in ready if not runnable.get(n)]
            st = srv.gate.state
            if (
                st == "failed"
                and not srv.gate.parked
                and srv.gate.retry_at is not None
                and time.monotonic() >= srv.gate.retry_at
            ):
                # the retry: gpu:S has stayed held since the failure
                self.hold(srv, "deploy")
                srv.gate.set_state("draining")
                srv.log.say(f"[loop:deploy] trying the deploy to {srv.name} again")
            elif (
                st == "idle"
                and srv.regression is None
                and not srv.nightly_due
                and not (srv.parked_develop and srv.parked_develop == srv.develop)
            ):
                if srv.gate.wanted(ready, runnable, changed):
                    self.hold(srv, "deploy")
                    srv.gate.set_state("draining")
                    srv.log.say(
                        f"[loop:deploy] {srv.name} runs {srv.deployed}, develop is {srv.develop}: "
                        f"{' '.join('#%d' % n for n in srv.waiting)} wait for it; draining gpu:{srv.name}"
                    )
            if srv.gate.state == "draining" and not self.gpu_running(srv) and self.sched.gpu_idle(srv.name):
                srv.gate.set_state("deploying")
                srv.deploying = True
                srv.deploy_gen += 1
                code = [r.label for r in self.running.values() if r.server == srv.name]
                srv.log.say(
                    f"[loop:deploy] {ts()} deploying {self.branch()} to {srv.name}"
                    + (f" (code sessions running through it: {' '.join(code)})" if code else "")
                )
                srv.deploy_thread = threading.Thread(target=self._deploy, args=(srv,), daemon=True)
                srv.deploy_thread.start()
            self.state.deploy(srv.name, srv.gate.state, srv.waiting, srv.last_deploy)
            self.state.heads(srv.name, head_sha(srv.deployed) or srv.deployed, srv.develop or None)

    def _deploy(self, srv):
        t0 = time.time()
        target = srv.develop  # the develop sha this deploy is for
        srv.busy_end = ""
        try:
            srv.busy_end = self._wait_idle(srv)
            if srv.busy_end:
                self.q.put(("deploy", srv, False, srv.deployed, time.time() - t0))
                return
            ok, head = deploy.run_deploy(srv.server, srv.log.say, self.branch(), str(self.logs))
            if not ok and self._not_restarted(srv):
                # harnest#444: deploy.sh pulled, then left the old process running (a job was
                # on it): healthy, at develop on disk, and still the old code
                srv.busy_end = "refused"
                self._keep_old_head(srv)
                srv.log.say(
                    f"[loop:deploy] {srv.name} was busy again and deploy.sh did not restart it: it still runs "
                    f"{self.running_head(srv)}; waiting for the job"
                )
            elif not ok and not self._restarted(srv):
                if deploy.health(srv.url, srv.token) is None:
                    self.unrestarted(srv).unlink(missing_ok=True)  # it is down: what starts next is the checkout
                else:
                    self._keep_old_head(srv)
                srv.log.say(f"[loop:deploy] deploy.sh failed before it restarted {srv.name}: not deployed")
            elif not ok:
                self.unrestarted(srv).unlink(missing_ok=True)  # the old process is gone
                ok, head = self._healthy_anyway(srv, target, head)
            if ok and not head_sha(head):
                # what it runs can't be told: not a success (and adopting
                # "unknown" would only ask for the same deploy again)
                srv.log.say(f"[loop:deploy] the deploy ran, but {srv.name}'s head can't be read ({head!r})")
                ok = False
            if ok:
                try:
                    deploy.preflight(srv.server, srv.url, srv.token)
                except deploy.PreflightError as e:
                    srv.log.say(f"[loop:deploy] preflight after the deploy failed: {e}")
                    ok = False
        except Exception as e:  # noqa: BLE001
            srv.log.say(f"[loop:deploy] deploy raised {e!r}")
            ok, head = False, "unknown"
        self.q.put(("deploy", srv, ok, head, time.time() - t0))

    def _wait_idle(self, srv):
        """Waits until no job runs on S, before deploy.sh pulls anything
        (harnest#501). "" once it is idle or doesn't answer; "capped" when jobs
        kept it busy for DEPLOY_BUSY_SECS, counted from the first one this
        deploy met; "stopped" when the loop is stopping."""
        said = ""
        while True:
            job = deploy.running_job(srv.url, srv.token)
            if not job:
                return ""
            srv.busy_job = job
            if srv.stopping or self.deploy_stop.is_set():
                return "stopped"
            if srv.busy_since is None:
                srv.busy_since = time.monotonic()
            if time.monotonic() - srv.busy_since >= self.busy_secs:
                return "capped"
            if job != said:
                said = job
                srv.log.say(f"[loop:deploy] {srv.name} is running job {job}: the deploy waits for it")
            self.deploy_stop.wait(DEPLOY_BUSY_POLL_SECS)

    def unrestarted(self, srv):
        """The file that holds what S runs while its checkout is ahead of it: deploy.sh
        pulled and then did not restart (a job, or a step that failed). On disk, so a loop
        restart still knows."""
        return self.logs / f".deploy-unrestarted{srv.sfx}"

    def running_head(self, srv):
        """What S runs: its checkout's head, unless the last deploy left the old process up."""
        try:
            return self.unrestarted(srv).read_text().strip() or "unknown"
        except OSError:
            return deploy.deployed_head(srv.server)

    def _keep_old_head(self, srv):
        """Notes that S still runs srv.deployed. An earlier note stands: S has not restarted
        since. An unknown head is no note."""
        mark = self.unrestarted(srv)
        if not mark.exists() and head_sha(srv.deployed):
            mark.write_text(srv.deployed + "\n")

    def _deploy_out(self, srv):
        """The last deploy's own output (logs/.deploy<sfx>.out, run_deploy)."""
        try:
            return (self.logs / f".deploy{srv.server.suffix}.out").read_text(errors="replace")
        except OSError:
            return ""

    def _not_restarted(self, srv):
        """Whether deploy.sh says it left the server running without a restart, for a job."""
        return NOT_RESTARTED.search(self._deploy_out(srv)) is not None

    def _restarted(self, srv):
        """Whether deploy.sh got as far as restarting the server."""
        out = self._deploy_out(srv)
        return RESTARTED.search(out) is not None and NOT_STOPPED.search(out) is None

    def _healthy_anyway(self, srv, target, head):
        """deploy.sh failed after it restarted S: for up to DEPLOY_VERIFY_SECS, every
        DEPLOY_VERIFY_POLL_SECS, see whether the server passes its preflight
        at the develop sha the deploy was for (deploy.sh's health loop can
        race the restart). (True, head) if so, else (False, head) as it was."""
        if not self.verify_secs or not target:
            return False, head
        deadline = time.monotonic() + self.verify_secs
        while True:
            try:
                deploy.preflight(srv.server, srv.url, srv.token)
                up = True
            except deploy.PreflightError:
                up = False
            if up:
                now = deploy.deployed_head(srv.server)
                sha = head_sha(now)
                if sha and (sha.startswith(target) or target.startswith(sha)):
                    srv.log.say(
                        f"[loop:deploy] deploy.sh reported failure but {srv.name} is healthy at {sha}: "
                        "counting it deployed"
                    )
                    return True, now
            left = deadline - time.monotonic()
            if left <= 0:
                return False, head
            time.sleep(min(DEPLOY_VERIFY_POLL_SECS, left))

    def deployed(self, srv, ok, head, secs):
        srv.deploying = False
        srv.deploy_gen += 1
        if srv.busy_end:
            self._deploy_was_busy(srv)
            return
        srv.busy_since = None
        ok = bool(ok and head_sha(head))
        srv.last_deploy = {"at": time.time(), "head": head_sha(head) or head, "ok": ok, "secs": int(secs)}
        if ok:
            srv.deployed = head
            self.unrestarted(srv).unlink(missing_ok=True)
            srv.parked_develop = ""
            srv.pf_said = ""
            self.unhold(srv, "deploy")
            srv.gate.succeeded()
            srv.log.say(f"[loop:deploy] {srv.name} is running: {srv.deployed} (after driver deploy, {int(secs)}s)")
        else:
            # A failed deploy may have moved the checkout: what S runs is
            # unknown, so nothing on gpu:S runs (the hold stays).
            srv.deployed = "unknown"
            what = srv.gate.failed()
            if what == "retry":
                srv.log.say(
                    f"[loop:deploy] deploy to {srv.name} failed; trying again in {self.retry_secs}s "
                    f"(gpu:{srv.name} stays held)"
                )
            else:
                srv.parked_develop = srv.develop
                srv.log.say(
                    f"[loop:deploy] deploy to {srv.name} failed twice; parking the items that wait for it; "
                    f"gpu:{srv.name} stays held until {srv.name} passes a preflight"
                )
                self._park_waiting(srv, f"environment: the driver's deploy of develop to {srv.name} failed twice")
        self._deploy_state(srv)

    def _deploy_was_busy(self, srv):
        """The deploy ended with the old process still up: no failure, and S
        runs what it ran (harnest#501). Refused: the hold stays and the next
        wake waits again. Capped: what waits goes to Don, naming the job, and
        the gpu is freed; handed back, it asks for the deploy afresh."""
        if srv.busy_end == "refused":
            srv.gate.set_state("draining")
        else:
            srv.gate.reset()
            self.unhold(srv, "deploy")
            srv.busy_since = None
        if srv.busy_end == "capped":
            mins = self.busy_secs // 60
            srv.log.say(
                f"[loop:deploy] {srv.name} was busy for {mins} min (now job {srv.busy_job}): no deploy; "
                "parking the items that wait for it"
            )
            self._park_waiting(
                srv,
                f"environment: jobs kept {srv.name} busy for {mins} min, so develop could not be deployed; "
                f"job {srv.busy_job} is running now",
            )
        self._deploy_state(srv)

    def _park_waiting(self, srv, reason):
        for n in srv.waiting:
            # on the main loop: well inside the stall bound
            rc, out = self.item_pass(srv, "park", str(n), reason, timeout=120)
            if rc != 0:
                srv.log.say(f"[loop:deploy] could not park #{n}: {out.strip()[-200:]}")
        srv.waiting = []

    def _deploy_state(self, srv):
        self.state.deploy(srv.name, srv.gate.state, srv.waiting, srv.last_deploy)
        self.state.heads(srv.name, head_sha(srv.deployed) or srv.deployed, srv.develop or None)
        self.need_snapshot = True
        self._gpu_flags()

    # -- nightly regression ------------------------------------------------------
    def nightly_check(self):
        """The hour, the day's stamp and a release freeze are checked only
        before the nightly comes due. Once due (and gpu:S held for it) it
        runs as soon as gpu:S is idle, whatever the hour; a release freeze
        that starts meanwhile lets it go (and unholds)."""
        if not self.nightly_at or self.only:
            return
        for srv in self.active():
            if srv.stopping or srv.regression is not None:
                continue
            if srv.nightly_due and srv.freeze:
                srv.nightly_due = False
                self.unhold(srv, "regression")
                srv.log.say(
                    f"[nightly] {srv.name}: a release freeze ({srv.freeze}) began; the nightly waits for its end"
                )
                srv.nightly_said = True
                continue
            if not srv.nightly_due:
                now = self.localtime()
                today = time.strftime("%Y-%m-%d", now)
                if now.tm_hour < int(self.nightly_at):
                    continue
                try:
                    if (self.logs / f".nightly-regression{srv.sfx}").read_text().strip() == today:
                        continue
                except OSError:
                    pass
                if not self.hk_ready:
                    continue
                if spend.reached(self.logs, self.day_budget, today):
                    continue  # not stamped: it comes due once the budget allows
                if srv.freeze:
                    if not srv.nightly_said:
                        srv.nightly_said = True
                        srv.log.say(
                            "[nightly] board unreadable; holding under a possible release freeze"
                            if srv.freeze == "UNKNOWN"
                            else f"[nightly] held: release freeze {srv.freeze}"
                        )
                    continue
                srv.nightly_said = False
                srv.nightly_due = True
                srv.nightly_day = today
                self.hold(srv, "regression")
                srv.log.say(f"[nightly] {srv.name}: due; draining gpu:{srv.name} for it")
            if (
                srv.gate.state in ("draining", "deploying")
                or "deploy" in srv.holds  # a failed deploy: S's state is unknown
                or self.gpu_running(srv)
                or not self.sched.gpu_idle(srv.name)
            ):
                continue
            if spend.reached(self.logs, self.day_budget, time.strftime("%Y-%m-%d", self.localtime())):
                # the sessions it waited out spent the day's budget: give the gpu back, come due again later
                srv.nightly_due = False
                self.unhold(srv, "regression")
                srv.log.say(f"[nightly] {srv.name}: day budget reached while it waited; not started")
                continue
            (self.logs / f".nightly-regression{srv.sfx}").write_text(srv.nightly_day + "\n")
            self.start_regression(srv)

    def start_regression(self, srv):
        item = Item("regression", None, srv.name)
        env = self.env_for(srv)
        env["HARNEST_HELD_LOCK"] = f"{os.getpid()} {LOCK_NAME}"
        name, argv = "run-regression.sh", ["bash", str(REPO / "run-regression.sh")]
        if agent_user.user_for("regression"):
            # R18: as harnest-tester its sessions edit suite trees, which only the Python driver
            # makes; it finds the plugin's source itself (Don's mirror at `all`)
            name, argv = "harness.drivers.regression", [sys.executable, "-m", "harness.drivers.regression"]
            env.pop("PLUGIN_TREE", None)  # theirs is an export under AGENT_ROOT
            if agent_trees():
                env.pop("SOURCE_DIR", None)  # the agent's clone, which the driver refuses
        log = self.logs / f"nightly-regression{srv.sfx}.log"
        srv.log.say(f"[nightly] {name} {' '.join(self.nightly_level)} (log logs/{log.name})")
        try:
            with open(log, "ab") as f:
                proc = subprocess.Popen(
                    [*argv, *self.nightly_level],
                    cwd=str(REPO),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=f,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
        except OSError as e:
            srv.log.say(f"[nightly] could not start: {e}")
            srv.nightly_due = False
            self.unhold(srv, "regression")
            return
        self.sched.pool.take(item, srv.name)
        rec = Running(item, srv.name, "regression", proc, time.time(), Path(os.devnull), Path(os.devnull))
        srv.regression = rec
        self.state.session_started(
            item, srv.name, f"regression:{' '.join(self.nightly_level)}", role_model("regression"), log.name
        )
        threading.Thread(target=lambda: (proc.wait(), self.q.put(("regression", srv))), daemon=True).start()
        self._gpu_flags()

    def regression_ended(self, srv):
        rec = srv.regression
        srv.regression = None
        srv.nightly_due = False
        self.sched.pool.release(rec.item, srv.name)
        self.state.session_ended(rec.item, srv.name, None)
        self.unhold(srv, "regression")
        srv.log.say(f"[nightly] done (exit {rec.proc.returncode}); what it filed is on the board")
        self.need_snapshot = True
        self._gpu_flags()

    # -- stopping ----------------------------------------------------------------
    def stop_flags(self):
        if self.lockless:
            return  # the live loop's flags, not this run's
        for srv in self.active():
            flag = self.logs / f"stop-after-cycle{srv.sfx}"
            if not srv.stopping and flag.exists():
                srv.stopping = True
                self.hold(srv, "stop")
                srv.log.say(f"[loop] stop-after-cycle{srv.sfx} found: {srv.name} takes no new work, then stops")
            if srv.stopping and not self.busy_on(srv):
                with contextlib.suppress(OSError):
                    flag.unlink()
                self.release(srv, "stop-after-cycle")
                self.need_snapshot = True

    def busy_on(self, srv):
        return srv.deploying or srv.regression is not None or any(r.server == srv.name for r in self.running.values())

    def kill_children(self):
        """TERM every item and child driver's group, wait for them (the items
        stop their own sessions, within SESSION_KILL_SECS), KILL what is left
        past CHILD_DRIVER_KILL_SECS, and any descendant that outlived its item."""
        procs = [r.proc for r in self.running.values()]
        procs += [s.regression.proc for s in self.srv.values() if s.regression is not None]
        with self._children_mx:
            self._closing = True  # sync starts nothing from here on
            procs += list(self._children)
        tree = {p.pid: _descendants(p.pid) for p in procs}
        for p in procs:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(p.pid, signal.SIGTERM)
        deadline = time.monotonic() + max(self.child_kill, self.session_kill)
        while time.monotonic() < deadline and any(p.poll() is None for p in procs):
            time.sleep(0.1)
        for p in procs:
            if p.poll() is None:
                self.say(f"[driver] child {p.pid} ignored TERM for {self.child_kill}s; killing it")
                _kill_hard(p.pid)
        time.sleep(0.2)
        for pid in (d for ds in tree.values() for d in ds):
            if _alive(pid):
                _kill_hard(pid)
        session.kill_all()

    # -- the heartbeat -------------------------------------------------------------
    def heartbeat(self, stop):
        while not stop.wait(1):
            self.heartbeat_tick()

    def stalled(self):
        """The main loop hasn't woken for STALL_INTERVALS of its own interval."""
        limit = STALL_INTERVALS * max(self.poll, self.wake_interval)
        return time.monotonic() - self.last_wake > limit

    def heartbeat_tick(self):
        now = time.monotonic()
        try:
            if now - self.hb_last_sample >= self.health_secs:
                self.hb_last_sample = now
                for srv in self.active():
                    h = deploy.health_json(srv.url, srv.token)
                    workers = []
                    if isinstance(h, dict) and isinstance(h.get("workers"), list):
                        for w in h["workers"]:
                            if isinstance(w, dict):
                                workers.append(
                                    {
                                        "device": w.get("device"),
                                        "busy": bool(w.get("current_job")),
                                        "job": w.get("current_job"),
                                    }
                                )
                    self.state.workers(srv.name, workers)
                    self.state.gpu_sample(srv.name, self.gpu_busy.get(srv.name, False), loop_state.workers_busy(h))
                with contextlib.suppress(RuntimeError):  # the pool changed under this thread: next sample
                    busy = self.sched.pool.busy()
                    self.state.sample_pools(len(busy.get("code", ())), len(busy.get("free", ())))
            if now - self.hb_last_write >= self.poll:
                if self.stalled():
                    # state.json goes stale, so the dashboard says stalled, not running
                    if not self.stall_said:
                        self.stall_said = True
                        self.say(
                            f"[loop] WARNING: the main loop has not woken for {int(now - self.last_wake)}s: "
                            "stalled; the heartbeat stops touching state.json"
                        )
                    return
                if self.stall_said:
                    self.stall_said = False
                    self.say("[loop] the main loop woke again")
                self.hb_last_write = now
                self.state.write()
        except Exception as e:  # noqa: BLE001 - a heartbeat never takes the driver down
            with contextlib.suppress(Exception):
                self.say(f"[loop] heartbeat: {e!r}")

    def live_costs(self):
        """Each running item's cost so far, from its raw streams."""
        for rec in list(self.running.values()):
            if rec.cost_from is None:
                continue
            srv = self.srv.get(rec.server)
            sfx = rec.sfx if rec.sfx is not None else (srv.sfx if srv is not None else "")
            cost = live_cost.cost_so_far(self.logs, stream_tag(rec.last), sfx, rec.cost_from)
            self.state.session_cost(rec.item, rec.server, cost)

    def queued_on(self, item):
        """The one server whose queue lists <item>: a server-free item (it has candidates) is shared
        work, shown once under its verify server (its waiting for a code slot is state.json's
        code.waiting), or under its first driven candidate when that server is not driven."""
        if not item.candidates:
            return item.server
        active = {s.name for s in self.active()}
        if item.server in active:
            return item.server
        return next((c for c in item.candidates if c in active), item.server)

    def write_state(self):
        try:
            self.live_costs()
            for srv in self.active():
                qs = {}
                for i in self.items:
                    if self.queued_on(i) == srv.name:
                        qs.setdefault(i.queue, []).append(i.issue)
                self.state.queues(srv.name, qs)
            if not self.readable:
                self.state.board([], False)
            self.state.write()
        except Exception as e:  # noqa: BLE001
            with contextlib.suppress(Exception):
                self.say(f"[loop] could not write state.json: {e!r}")

    # -- the loop ------------------------------------------------------------------
    def on_signal(self, signum, _frame):
        # Nothing that takes a lock here (the main thread may hold it): a
        # thread wakes the loop and stops the short children it waits on.
        self.stop_signal = signum
        threading.Thread(target=self._signalled, args=(signum,), daemon=True).start()

    def _signalled(self, signum):
        self.q.put(("signal", signum))
        with self._children_mx:
            kids = list(self._children)
        for p in kids:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(p.pid, signal.SIGTERM)

    def interval(self):
        """The housekeeping interval: LOOP_POLL_SECS, backed off (to
        SLEEP_MAX_SECS) while nothing runs and only Don's decisions are left."""
        return self.poll if self.running else self.idle_secs

    def snapshot_due(self, now):
        """The board is read every LOOP_POLL_SECS, backed off or not: a hand-back
        while only Don's decisions were left changes the rows, which resets the
        backoff (snapshot), so it starts within a poll, not SLEEP_MAX_SECS."""
        return self.need_snapshot or now - self.snap_last >= self.poll

    def hk_due(self, now):
        return now - self.hk_last >= self.interval() and not self.hk_busy

    def quiet(self):
        """Nothing running, and nothing waiting that will start by itself."""
        if self.running or not self.hk_ready:
            return False  # the first housekeeping may offer closures, the curator, the task
        for srv in self.active():
            if srv.deploying or srv.regression is not None or srv.gate.state == "draining" or srv.nightly_due:
                return False
            if srv.gate.state == "failed" and not srv.gate.parked:
                return False  # a retry is due
        if time.time() < self.paused_until:
            return False
        return True

    def run(self):
        hb_stop = threading.Event()
        hb = threading.Thread(target=self.heartbeat, args=(hb_stop,), daemon=True)
        hb.start()
        # the first housekeeping runs beside the first dispatch; what needs it
        # (closures, the standing task, the curator, the nightly) waits for it.
        # A lockless run leaves housekeeping (board edits) to the live loop.
        if self.lockless:
            self.hk_ready = True
        else:
            self.start_hk()
        rc = 0
        crashed = False
        try:
            rc = self.loop()
        except BaseException as e:
            crashed = not isinstance(e, SystemExit)
            if crashed:
                import traceback

                self.say(f"[loop] FATAL: {e!r}\n{traceback.format_exc()}")
            rc = 1 if crashed else (e.code if isinstance(e.code, int) else 1)
        finally:
            hb_stop.set()
            if crashed and not self.stop_signal:
                self.stop_signal = "crash"
            if self.stop_signal:
                self.state.status("stopping")
                self.write_state()
                self.say(f"[loop] {ts()} signal {self.stop_signal}: stopping every session")
                for srv in self.active():
                    self.hold(srv, "signal")
                self.kill_children()
                self.wait_deploys()
                for rec in list(self.running.values()):
                    if rec.tree is not None:
                        self.say(
                            f"[loop] {rec.label} was stopped: its suite tree {rec.tree.path} is kept (the next make() strands it; {suite_tree.KEPT})"
                        )
                    if rec.code_tree is not None:
                        self.say(
                            f"[loop] {rec.label} was stopped: its code tree {rec.code_tree.path} is kept "
                            "(the next code item on its slot replaces it)"
                        )
                rc = 1 if crashed else 143
            else:
                # a housekeeping pass may be mid-edit on the board: let it end
                t = getattr(self, "hk_thread", None)
                if t is not None:
                    t.join(timeout=60)
            if not crashed:  # a crash leaves "stopping": the dashboard shows it stalled, not stopped
                self.state.status("stopped")
            for rec in list(self.running.values()):
                self.state.session_ended(rec.item, rec.server, None)
            self.write_state()
            for srv in self.srv.values():
                if srv.active:
                    lock.release(srv.lock)
            self.say(f"[loop] {ts()} the loop driver exits ({rc})")
            # The heartbeat must be gone before the interpreter finalizes: a
            # daemon thread waking from its wait then crashes Python 3.13
            # (SIGSEGV in _PyThreadState_Attach, test-loop-py.sh's exit 139).
            # Bounded by the slowest tick (a health check's timeout).
            hb.join(timeout=HB_JOIN_SECS)
            # the Needs-you fetch's thread too, for the same reason (a gh call in flight)
            self.attn_stopping.set()
            if self.attn_thread is not None:
                self.attn_thread.join(timeout=ATTN_JOIN_SECS)
        return rc

    def wait_deploys(self):
        """A deploy in flight is never cut: the server lock stays held until
        it ends (bounded by run_deploy's own timeout). One still waiting for
        a job has touched nothing, and gives up."""
        self.deploy_stop.set()
        for srv in self.srv.values():
            t = srv.deploy_thread
            if srv.deploying and t is not None and t.is_alive():
                srv.log.say(
                    f"[loop] {ts()} waiting for the deploy to {srv.name} to finish before exiting "
                    f"(at most {DEPLOY_WAIT_SECS + self.verify_secs}s); its lock stays held"
                )
                t.join(timeout=DEPLOY_WAIT_SECS + self.verify_secs)
                srv.log.say(
                    f"[loop] {ts()} the deploy to {srv.name} "
                    + ("is still running; exiting anyway" if t.is_alive() else "finished")
                )

    def on_event(self, ev):
        kind = ev[0]
        if kind == "exit":
            self.ended(ev[1])
        elif kind == "deploy":
            self.deployed(*ev[1:])
        elif kind == "regression":
            self.regression_ended(ev[1])
        elif kind == "ratelimit":
            ev[1].paused = True
            self.rate_limited(outcome.rejected_until_line(ev[2]))
        elif kind == "hk":
            self.apply_hk(ev[1])
        elif kind == "hk-error":
            self.hk_busy = False
            self.hk_ready = True
            self.say(f"[loop] WARNING: housekeeping failed: {ev[1]}")
        elif kind == "attn":
            self.attn_busy = False
            self.write_github()
        elif kind == "attn-error":
            self.attn_busy = False
            self.say(f"[loop] WARNING: the Needs-you fetch failed: {ev[1]}")

    def loop(self):
        while True:
            self.wake_interval = self.poll
            timeout = max(0.05, self.poll - (time.monotonic() - self.snap_last))
            if self.paused_until:
                timeout = min(timeout, max(0.05, self.paused_until - time.time()))
            for srv in self.active():
                left = (srv.gate.retry_at or 0) - time.monotonic()
                if srv.gate.state == "failed" and left > 0:
                    timeout = min(timeout, max(0.05, left))  # wake for the retry
            events = []
            try:
                events.append(self.q.get(timeout=timeout))
                while True:
                    events.append(self.q.get_nowait())
            except queue.Empty:
                pass
            self.last_wake = time.monotonic()
            for ev in events:
                self.on_event(ev)
            self.refresh_flag()
            if self.stop_signal:
                return 143
            if self.paused_until and time.time() >= self.paused_until:
                self.paused_until = 0.0
                self.say("[loop] rate limit pause over")
            self.stop_flags()
            if not self.active():
                self.say("[loop] no server left to drive")
                return 0
            polled = hk = False
            if self.snapshot_due(time.monotonic()):
                self.snapshot()
                polled = True
            if not self.lockless and self.hk_due(time.monotonic()):
                self.start_hk()
                hk = True
            if self.attn_due(time.monotonic()):
                self.start_attn()
            self.deploy_check()
            self.nightly_check()
            dispatched = self.dispatch()
            status = "running"
            if self.paused_until:
                status = "paused-rate-limit"
            elif self.budget_said:
                status = "paused-day-budget"
            elif (self.max_sessions and self.sessions >= self.max_sessions) or any(s.stopping for s in self.active()):
                status = "draining"
            self.state.status(status)
            self.write_state()
            if dispatched or self.running:
                continue
            if self.max_sessions and self.sessions >= self.max_sessions and self.quiet():
                self.say(f"[loop] reached MAX_SESSIONS={self.max_sessions}, exiting")
                return 0
            if self.once and self.quiet():
                self.say("[loop] --once: nothing more to start, exiting")
                return 0
            if self.budget_said and self.drain == "1" and self.quiet():
                self.say("[loop] day budget reached; drain: exiting")
                return 0
            if polled and self.quiet() and self.readable:
                left = [(board.query("drain", s.name, self.board_env(s)) or "unknown").strip() for s in self.active()]
                if self.drain == "1" and left and all(x == "done" for x in left):
                    self.say("[loop] drain: nothing left but deferred issues, exiting")
                    return 0
                if left and all(x in ("don", "away", "done") for x in left) and any(x != "done" for x in left):
                    if hk:  # one doubling per housekeeping pass, not per board read
                        self.idle_secs = min(max(self.poll, self.idle_secs * 2), max(self.poll, self.sleep_max))
                else:
                    self.idle_secs = self.poll


def main(argv=None):
    try:
        lp = Loop(sys.argv[1:] if argv is None else argv)
    except ProfileError as e:
        err(str(e))
        return 1
    # Until the loop runs, a signal just exits (the lock's atexit releases it).
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, lambda *_: sys.exit(143))
    try:
        rc = lp.start()
    except ProfileError as e:
        err(str(e))
        return 1
    if rc:
        return rc
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, lp.on_signal)
    return lp.run()


if __name__ == "__main__":
    sys.exit(main())

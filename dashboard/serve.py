#!/usr/bin/env python3
"""A local dashboard of what the harness drivers are doing.

    python3 dashboard/serve.py [--port 8780]     # then open http://127.0.0.1:8780
    python3 dashboard/serve.py --host 0.0.0.0    # also from the LAN, never beyond it

Standard library only. It reads what the drivers already write - the
processes, the driver locks, the `=== ... ===` session headers and `[tag]`
lines in logs/loop.log, logs/loop.mini-ai.log and logs/loop.minid.log, the
`usage:` line that closes each session, a release's gates.out, and the
regression fleet's logs/fleet/state.json (the /regression page) - and never calls
ssh or touches a lock. Its controls (start and stop the loop and a regression
fleet run) are dashboard/control.py's, offered only to a viewer on this
machine whose browser opened the unlock link; everything else only reads.

"Needs you" (what waits on Don) is the loop driver's: while the loop is live
it reads it with its own per-poll board read, the one the Board card shows,
and writes logs/loop/github.json, which this server serves as it is. Its one
outside call is the fallback when that file is missing or older than
ATTN_MAX_SECS, or the loop is not live: read-only `gh` for the same items
(harness/attention.py), made once the loops settle after a session starts or
ends, no more than once a minute, and at least every ATTN_MAX_SECS. The
refresh link asks a live loop for a read (logs/loop/refresh-github) instead.
The page polls /api/state and /api/log.
"""

import argparse
import contextlib
import ipaddress
import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # run as a script, from anywhere
    sys.path.insert(0, str(ROOT))
from dashboard import control  # noqa: E402 - the one part that acts
from harness import attention  # noqa: E402 - the one copy of the Needs-you items
from harness.outcome import RESULT_RE, SKIP_RE  # noqa: E402 - the one copy of the agent's lines
from harness.scheduler import GPU_QUEUES  # noqa: E402 - the queues that hold a server's GPU

LOGS = ROOT / "logs"
PAGE = Path(__file__).resolve().parent / "index.html"
REGRESSION_PAGE = Path(__file__).resolve().parent / "regression.html"
# the pages' shared files: served by name from this list only
STATIC = {
    "/control.js": ("control.js", "text/javascript; charset=utf-8"),
    "/ui.js": ("ui.js", "text/javascript; charset=utf-8"),
    "/ui.css": ("ui.css", "text/css; charset=utf-8"),
}
FLEET = LOGS / "fleet"
# A control POST body over control.MAX_BODY up to this many bytes is read and dropped before
# the 413, so the client sees the answer, not a reset; a longer one is never read.
DRAIN_MAX = 64 * 1024

# The script must be what runs (`bash ./run-regression.sh …` or `./run-regression.sh …`),
# not an argument: test-lint's shellcheck names every driver on one line
DRIVER_RE = re.compile(
    r"^(?:(?:\S*/)?(?:ba|z)?sh\s+)?"
    r"(\S*run-(loop|regression|features|release|curate|retro|digest|bench)\.sh)(\s.*)?$"
)
# The Python drivers (R8): `python3 -m harness.drivers.<name> ...`, run from this checkout
PY_DRIVER_RE = re.compile(r"(?:^|/)python3?(?:\.\d+)?\s+(?:-\S+\s+)*-m\s+harness\.drivers\.(\w+)(\s.*)?$", re.I)
HEADER_RE = re.compile(r"^=== (\d\d:\d\d:\d\d) (.*?) ===$")
# the item a cycle banner names: "cycle item: lead:#1875 (anthropic/...)"
ITEM_RE = re.compile(r"\bitem: (\S+)")
CHUNK_RE = re.compile(r"^--- (\d\d:\d\d:\d\d) (\S+) session (\d+)(?: of (\d+))?: (.*) ---$")
RUN_FIELDS_RE = re.compile(r"level=([^,]+),.*?target=([^,]+), head=([^,)]+)(?:, (\d+) cases in sessions of (\d+))?")
REQ_RUN_RE = re.compile(r"requirements run \(([^,]+), ([^,]+), (\d+) cases in (\d+) sessions")
RECORDED_RE = re.compile(r"^(\d+) of (\d+) case\(s\) recorded")
TAG_RE = re.compile(r"^\[([^\]]+)\] (.*)$")
# the R17 driver's start line: what queue a session's label runs from, so it is
# filed as the server's GPU work or this Mac's
START_RE = re.compile(r"^\[loop\] \d\d:\d\d:\d\d start (\S+) \(([\w:-]+)\) on ")
# roles whose sessions always run on this Mac (a tester's run on the GPU unless its start says otherwise)
MAC_ROLES = {"implementer", "lead", "reviewer", "curator", "delegate"}
USAGE_RE = re.compile(r"turns=(\d+) duration=(\d+)s cost=\$([\d.]+) ctx_peak=([\d.]+k?)")
CTX_RE = re.compile(r"· ctx=([\d.]+k?)")
# The board the bash loop printed after each cycle (gone in R17 plan 2; old logs hold it): the loop's progress
CYCLE_HDR_RE = re.compile(r"^cycle (\d+): ")
# ", <target>" names the loop that wrote it; its rows then carry claim marks
BOARD_HDR_RE = re.compile(r"^--- (\d\d:\d\d:\d\d) cycle (\d+) tickets(?:, (\S+))? ---$")
BOARD_ROW_RE = re.compile(r"^  #(\d+)\s+(\S+)\s+(\S+)\s+(?:\[([\w.-]+)\] )?(.*)$")
PARKED = "(parked) "  # status_board's mark on a parked issue's title
AGENT_OWNERS = {"owner:implementer", "owner:tester", "owner:reviewer", "owner:lead"}

# The two combined streams, one per server target
# delegate: R19's escalation delegate, run by the loop driver but beside both servers
STREAMS = {
    "lem": "loop.log",
    "mac": "loop.mini-ai.log",
    "minid": "loop.minid.log",
    "delegate": "delegate.log",
}  # mac: the mini-ai test bed
LOOP_STATE = LOGS / "loop" / "state.json"  # harness.drivers.loop's view of itself (R17)
# the delegate's stream lives while the loop driver does: it holds lem's lock
LOCKS = {
    "lem": ".driver.lock",
    "mac": ".driver.lock.mini-ai",
    "minid": ".driver.lock.minid",
    "delegate": ".driver.lock",
}
# a driver run against any target but lem ("local" is the field the page reads)
OTHER_TARGET = re.compile(r"DW_TARGET=(?!lem\b)\S")
LOG_TAIL_BYTES = 64 * 1024

TICKET_REPO = os.environ.get("TICKET_REPO", "dkackman/diffusers-workflow")
HARNESS_REPO = os.environ.get("HARNESS_REPO", "dkackman/harnest")
# Each fetch is four gh calls (GraphQL and REST). The loops share the
# account's rate limit, so this stays well under 5% of it.
ATTN_SETTLE_SECS = 20  # debounce: the loops must be quiet this long after a transition
ATTN_MIN_SECS = 60  # never re-ask GitHub sooner than this
ATTN_FORCE_MIN_SECS = 15  # the refresh link's floor
ATTN_MAX_SECS = 300  # and never go longer, loops or not
ATTN_LIMITED_SECS = attention.ATTN_LIMITED_SECS  # after a rate-limit answer, leave GitHub alone this long


def where(tag, queue=None):
    """ "gpu" for a session that holds a server's GPU, "mac" for one that runs on
    this Mac from a shared pool (code, lead, review, delegate, curator): by its
    queue when the driver's start line named it, else by its role."""
    if queue:
        return "gpu" if queue in GPU_QUEUES else "mac"
    return "mac" if tag.split(":")[0] in MAC_ROLES else "gpu"


class StreamIndex:
    """What a combined log says, read incrementally: only the bytes added
    since the last poll are parsed, so a 13 MB loop.log costs one full read
    at startup and a few KB after that."""

    def __init__(self, path):
        self.lock = threading.Lock()  # refresh and every reader; the handler threads share one index
        self._reset(path)

    def _reset(self, path):
        self.path = path
        self.offset = 0
        self.inode = None
        self.partial = b""
        self.sessions = []  # dicts, oldest first; the last is the latest
        self.by_tag = {}  # tag -> its latest session dict
        self.queue_of = {}  # label -> the queue its latest start line named
        self.run_header = None
        self.regression_runs = []  # one-server regression runs, oldest first (the fleet has its own state)
        self.requirements_runs = []
        self._chunk = None
        self.loop_run = None  # the latest bash-loop run in the log: its board after each cycle
        self._board = None  # a board being read, until its first non-row line

    def _session(self, when, label, tag):
        s = {
            "time": when,
            "label": label,
            "tag": tag,
            "turns": 0,
            "ctx": None,
            "last_tool": None,
            "last_line": None,
            "model": None,
            "usage": None,
            "where": where(tag, self.queue_of.get(tag)),
        }
        self.sessions.append(s)
        del self.sessions[:-300]
        self.by_tag[tag] = s
        return s

    def _regression_line(self, line):
        """Progress of a one-server regression run (run-regression.sh or
        harness.drivers.regression) and of a requirements run, from the lines
        they already write."""
        m = HEADER_RE.match(line)
        if m and " regression run (" in " " + m.group(2) and "fleet run" not in m.group(2):
            for old in self.regression_runs:
                if old["status"] == "running":  # a newer run on this stream: that one ended without its end
                    old["status"], old["current"] = "interrupted", None
            f = RUN_FIELDS_RE.search(m.group(2))
            total, per = (int(f.group(4)), int(f.group(5))) if f and f.group(4) else (None, None)
            self.regression_runs.append(
                {
                    "time": m.group(1),
                    "label": m.group(2),
                    "level": f.group(1) if f else "?",
                    "target": f.group(2) if f else "?",
                    "head": f.group(3) if f else "?",
                    "total": total,
                    "per": per,
                    "sessions_total": -(-total // per) + 1 if total is not None and per else None,
                    "sessions_done": 0,
                    "cases_done": 0,
                    "cost": 0.0,
                    "results": {},
                    "skips": 0,
                    "current": None,
                    "status": "running",
                }
            )
            del self.regression_runs[:-20]
            self._chunk = None
            return
        if m and " requirements run (" in " " + m.group(2):
            for old in self.requirements_runs:
                if old["status"] == "running":
                    old["status"] = "interrupted"
            f = REQ_RUN_RE.search(m.group(2))
            self.requirements_runs.append(
                {
                    "time": m.group(1),
                    "label": m.group(2),
                    "level": f.group(2) if f else "?",
                    "total": int(f.group(3)) if f else None,
                    "sessions_total": int(f.group(4)) if f else None,
                    "sessions_done": 0,
                    "recorded": 0,
                    "asked": 0,
                    "cost": 0.0,
                    "status": "running",
                }
            )
            del self.requirements_runs[:-20]
            return
        run = self.regression_runs[-1] if self.regression_runs else None
        c = CHUNK_RE.match(line)
        if c and run and run["status"] == "running":
            ids = [] if c.group(5) == "final sweep" else c.group(5).split()
            self._chunk = ids
            run["current"] = {
                "session": int(c.group(3)),
                "of": int(c.group(4)) if c.group(4) else None,
                "cases": ids,
                "since": c.group(1),
            }
            return
        t = TAG_RE.match(line)
        if not t:
            return
        tag, rest = t.groups()
        if tag.startswith("requirements:") and self.requirements_runs:
            r = self.requirements_runs[-1]
            if rest.startswith("usage: "):
                u = USAGE_RE.search(rest)
                r["sessions_done"] += 1
                r["cost"] += float(u.group(3)) if u else 0
            rc = RECORDED_RE.match(rest)
            if rc:
                r["recorded"] += int(rc.group(1))
                r["asked"] += int(rc.group(2))
            return
        if tag == "requirements" and self.requirements_runs and "written" in rest:
            self.requirements_runs[-1]["status"] = "done"
            return
        if not run or not tag.startswith("regression") or run["status"] != "running":
            return
        # a fleet lane's tag (regression:smoke.lem-1.3) is the fleet's, not this run's
        if re.search(r"\.[a-z][a-z0-9-]*-\d+\.(\d+|sweep)$", tag):
            return
        if rest.startswith("usage: "):
            u = USAGE_RE.search(rest)
            run["cost"] += float(u.group(3)) if u else 0
            run["sessions_done"] += 1
            if self._chunk:
                run["cases_done"] += len(self._chunk)
            elif tag.endswith(".sweep") or self._chunk is not None or run["per"] is None:
                run["status"] = "done"
                run["current"] = None
            self._chunk = None
            return
        r = RESULT_RE.search(rest)
        if r:
            run["results"][r.group(1)] = r.group(2)
        elif SKIP_RE.search(rest):
            run["skips"] += 1
        elif "aborted (MCP unreachable)" in rest or "stopping: MCP unreachable" in rest:
            run["status"] = "aborted"
            run["current"] = None

    def _loop_cycle(self, when, n):
        """A cycle number lower than the last one is a new run."""
        run = self.loop_run
        if run is None or n < run["cycle"]:
            self.loop_run = run = {
                "start": when,
                "cycle": n,
                "cost": 0.0,
                "sessions": 0,
                "points": [],  # one per distinct board, oldest first
                "baseline": None,  # the run's first board
                "seen": {},  # number -> title, every ticket any board this run showed
                "board": {},  # number -> (status, owner, title), the latest board
            }
        run["cycle"] = n

    def _board_line(self, line):
        """Reads a cycle's board; True while the line belonged to it. A
        concurrent driver's [tag] or === line may land inside one."""
        b = self._board
        r = BOARD_ROW_RE.match(line)
        if r:
            b["read"] = True
            # a board that names its loop counts only that loop's claims
            if b["target"] and r.group(4) != b["target"]:
                return True
            title = r.group(5)
            # a parked issue counts as parked, whoever owns it
            owner = "parked" if title.startswith(PARKED) else r.group(3)
            b["rows"][int(r.group(1))] = (r.group(2), owner, title.removeprefix(PARKED))
            return True
        if line.startswith("[") or line.startswith("=== "):
            return False
        self._board = None
        run, rows = self.loop_run, b["rows"]
        if not run or not b["read"]:  # gh failed: an empty board is not everything closed
            return False
        if run["baseline"] is None:
            run["baseline"] = set(rows)
        for n, (_, _, title) in rows.items():
            run["seen"][n] = title
        if rows == run["board"]:  # an idle cycle: nothing moved
            return False
        run["board"] = rows
        owners = [o for _, o, _ in rows.values()]
        run["points"].append(
            {
                "time": b["time"],
                "cycle": b["cycle"],
                "closed": len(run["seen"]) - len(rows),
                "agents": sum(o in AGENT_OWNERS for o in owners),
                "don": sum(o == "owner:don" for o in owners),
                "parked": owners.count("parked"),
                "other": sum(o not in AGENT_OWNERS and o not in ("owner:don", "parked") for o in owners),
                "arrived": len(run["seen"].keys() - run["baseline"]),
            }
        )
        del run["points"][:-400]
        return False

    def _line(self, line):
        if self._board and self._board_line(line):
            return
        bh = BOARD_HDR_RE.match(line)
        if bh:
            self._loop_cycle(bh.group(1), int(bh.group(2)))
            self._board = {
                "time": bh.group(1),
                "cycle": int(bh.group(2)),
                "target": bh.group(3),
                "rows": {},
                "read": False,
            }
            return
        self._regression_line(line)
        m = HEADER_RE.match(line)
        if m:
            when, label = m.groups()
            c = CYCLE_HDR_RE.match(label)
            if c:
                self._loop_cycle(when, int(c.group(1)))
            if label.startswith("cycle ") or " run (" in label:
                # A cycle or run banner: context for the sessions under it,
                # whose tags ([implementer], [tester:#N]) start afresh. A session
                # still open (no usage line yet) keeps its tag: with parallel slots
                # another item's banner lands mid-session, and dropping it would
                # open a phantom row for its next line. The item a banner names
                # starts afresh all the same.
                self.run_header = {"time": when, "label": label}
                named = ITEM_RE.search(label)
                self.by_tag = {
                    t: s for t, s in self.by_tag.items() if s["usage"] is None and not (named and t == named.group(1))
                }
            else:
                self._session(when, label, label.split(" (")[0])
            return
        m = TAG_RE.match(line)
        if not m:
            return
        tag, rest = m.groups()
        st = START_RE.match(line)
        if st:
            self.queue_of[st.group(1)] = st.group(2)
            return
        s = self.by_tag.get(tag)
        if s is None:
            # a session with no header of its own (implementer:#N in a cycle)
            when = self.run_header["time"] if self.run_header else "--:--:--"
            s = self._session(when, tag, tag)
        if rest.startswith("usage: "):
            u = USAGE_RE.search(rest)
            if u:
                s["usage"] = {
                    "turns": int(u.group(1)),
                    "duration": int(u.group(2)),
                    "cost": float(u.group(3)),
                    "ctx_peak": u.group(4),
                }
                if self.loop_run:  # every session in this log since the run began
                    self.loop_run["cost"] += s["usage"]["cost"]
                    self.loop_run["sessions"] += 1
            return
        if rest.startswith("model: "):
            s["model"] = rest[7:].strip()
            return
        c = CTX_RE.match(rest)
        if c:
            s["turns"] += 1
            s["ctx"] = c.group(1)
            return
        if rest.startswith("> "):
            s["last_tool"] = rest[2:200]
        elif not rest.startswith("< "):
            s["last_line"] = rest[:300]

    def refresh(self):
        with self.lock:
            self._refresh()

    def _refresh(self):
        try:
            st = self.path.stat()
        except FileNotFoundError:
            return
        if st.st_ino != self.inode or st.st_size < self.offset:
            self._reset(self.path)
            self.inode = st.st_ino
        if st.st_size == self.offset:
            return
        with open(self.path, "rb") as f:
            f.seek(self.offset)
            data = self.partial + f.read()
            self.offset = f.tell()
        lines = data.split(b"\n")
        self.partial = lines.pop()
        for raw in lines:
            self._line(raw.decode("utf-8", "replace"))


INDEXES = {name: StreamIndex(LOGS / f) for name, f in STREAMS.items()}


def _gh(args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
    if r.returncode:
        said = (r.stderr or r.stdout).strip().splitlines()
        raise RuntimeError(said[-1] if said else f"gh exit {r.returncode}")
    return json.loads(r.stdout or "[]")


class Attention:
    """What waits on Don, from GitHub: owner:don on both repos, harness
    proposals awaiting approval, and draft security advisories. Fetched in a
    background thread when the loops move (a session starts or ends), so a
    poll of /api/state never waits on gh."""

    def __init__(self):
        self.mu = threading.Lock()
        self.items, self.errors = [], []
        self.fetched = 0.0
        self.key = None  # the loop state the last fetch saw
        self.seen, self.changed = None, 0.0  # the latest loop state, and when it last moved
        self.hold_until = 0.0
        self.busy = False
        self.fetcher = attention.Fetcher(None)  # the rate-limit rule and the last good list

    def poke(self, key, force=False):
        """Called on every /api/state poll; fetches only when a rule says so.
        A burst of transitions (a session ending, the next starting) is one
        fetch, ATTN_SETTLE_SECS after the last of them."""
        with self.mu:
            now = time.time()
            if key != self.seen:
                self.seen, self.changed = key, now
            if self.busy or now < self.hold_until:
                return
            since = now - self.fetched
            settled = key != self.key and now - self.changed >= ATTN_SETTLE_SECS
            if not (
                since >= ATTN_MAX_SECS
                or (settled and since >= ATTN_MIN_SECS)
                or (force and since >= ATTN_FORCE_MIN_SECS)
            ):
                return
            self.busy, self.key = True, key
        threading.Thread(target=self._fetch, daemon=True).start()

    def _fetch(self):
        def gh(args):
            return _gh(args)  # late: a test swaps serve._gh

        def fetch():
            items, errors = attention.fetch_dw(gh, TICKET_REPO)
            more, more_errors = attention.fetch_other(gh, TICKET_REPO, HARNESS_REPO)
            return items + more, errors + more_errors

        f = self.fetcher
        f.fetch = fetch
        f.run()
        got = f.snapshot()
        with self.mu:
            self.items, self.errors = got["items"], got["errors"]
            self.hold_until = f.hold_until
            self.fetched, self.busy = got["fetched"] or time.time(), False

    def snapshot(self):
        with self.mu:
            return {
                "items": self.items,
                "errors": self.errors,
                "fetched": self.fetched or None,
                "busy": self.busy,
                "held_until": self.hold_until if self.hold_until > time.time() else None,
                "source": "dashboard",
            }


ATTENTION = Attention()


def loop_github(loop, now=None):
    """The live loop's "Needs you" (logs/loop/github.json, beside state.json), or None:
    the loop is not live, or the file is missing, unreadable or older than ATTN_MAX_SECS
    (a stalled driver's must not hide what waits on Don)."""
    if not isinstance(loop, dict) or loop.get("health") != "live":
        return None
    d = _read_json(Path(LOOP_STATE).parent / "github.json")
    now = time.time() if now is None else now
    try:
        fetched = float(d["fetched"])
        items, errors = list(d["items"]), list(d.get("errors") or [])
    except (TypeError, KeyError, ValueError):
        return None
    if now - fetched > ATTN_MAX_SECS:
        return None
    return {
        "items": items,
        "errors": errors,
        "fetched": d["fetched"],
        "other_fetched": d.get("other_fetched"),
        "busy": False,
        "held_until": None,
        "source": "loop",
    }


def attention_state(loop, force=False):
    """ "Needs you": the live loop's read, else this server's own fetch."""
    got = loop_github(loop)
    if got is not None:
        return got
    ATTENTION.poke(_loop_key(), force=force)
    return ATTENTION.snapshot()


def api_attention():
    """The refresh link. A live loop is asked for a read (logs/loop/refresh-github,
    which it takes on its next wake), unless its last is under ATTN_FORCE_MIN_SECS
    old; with the loop down, this server fetches now (within its floor)."""
    loop = loop_state()
    got = loop_github(loop)
    if got is None:
        return attention_state(loop, force=True)
    asked = time.time() - float(got["fetched"]) >= ATTN_FORCE_MIN_SECS
    if asked:
        with contextlib.suppress(OSError):
            (Path(LOOP_STATE).parent / "refresh-github").touch()
    return dict(got, refresh_asked=asked)


REG_ISSUE_SECS = 120  # how often the failures panel re-asks GitHub
REG_ISSUE_LOOKUPS = 25  # issues a failure names that aren't open regression issues, per fetch
CASE_ID_RE = re.compile(r"\b[A-Z]{1,2}-[A-Z]\d+\b")


class RegressionIssues:
    """The GitHub side of the failures panel: open `regression` issues on
    the ticket repo, by number and by the case IDs their titles name, plus
    any other issue a failure recorded (closed, or filed without the label),
    and the open `suite` issues on this repo (proposed case changes) by the
    case IDs their titles name. Fetched in a background thread, like Attention, so a poll never waits."""

    def __init__(self):
        self.mu = threading.Lock()
        self.by_number, self.by_case, self.suite, self.errors = {}, {}, {}, []
        self.fetched, self.hold_until, self.busy = 0.0, 0.0, False
        self.wanted = set()

    def poke(self, numbers):
        with self.mu:
            now = time.time()
            new = set(numbers) - set(self.by_number)
            self.wanted |= set(numbers)
            if self.busy or now < self.hold_until or (now - self.fetched < REG_ISSUE_SECS and not new):
                return
            self.busy = True
        threading.Thread(target=self._fetch, daemon=True).start()

    def _fetch(self):
        by_number, suite, errors = {}, {}, []
        try:
            fields = "number,title,url,state,labels,updatedAt"
            args = ["issue", "list", "--repo", TICKET_REPO, "--state", "open", "--label", "regression"]
            for i in _gh([*args, "--limit", "300", "--json", fields]):
                by_number[i["number"]] = i
            with self.mu:
                missing = sorted(n for n in self.wanted if n not in by_number)[:REG_ISSUE_LOOKUPS]
            for n in missing:
                by_number[n] = _gh(["issue", "view", str(n), "--repo", TICKET_REPO, "--json", fields])
        except Exception as e:  # noqa: BLE001 - shown on the panel
            errors.append(str(e))
        try:
            args = ["issue", "list", "--repo", HARNESS_REPO, "--state", "open", "--label", "suite"]
            for i in _gh([*args, "--limit", "200", "--json", fields]):
                for c in set(CASE_ID_RE.findall(i.get("title", ""))):
                    suite.setdefault(c, []).append(self._row(i, "harnest"))
        except Exception as e:  # noqa: BLE001 - shown on the panel
            errors.append(f"harnest: {e}")
        by_case = {}
        for i in by_number.values():
            if i.get("state") == "OPEN":
                for c in set(CASE_ID_RE.findall(i.get("title", ""))):
                    by_case.setdefault(c, []).append(i["number"])
        with self.mu:
            now = time.time()
            if errors and any("rate limit" in e.lower() for e in errors):
                self.hold_until = now + ATTN_LIMITED_SECS
            if by_number or not errors:
                self.by_number, self.by_case = {**self.by_number, **by_number}, by_case
            if suite or not any(e.startswith("harnest:") for e in errors):
                self.suite = suite
            self.errors, self.fetched, self.busy = errors, now, False

    @staticmethod
    def _row(i, repo):
        return {
            "repo": repo,
            "number": i["number"],
            "url": i["url"],
            "title": i["title"],
            "state": i["state"].lower(),
            "labels": [lb["name"] for lb in i.get("labels", []) if not lb["name"].startswith("owner:")],
        }

    def issue(self, n):
        i = self.by_number.get(n)
        if not i:
            return {"repo": "dw", "number": n, "url": f"https://github.com/{TICKET_REPO}/issues/{n}"}
        return self._row(i, "dw")

    def failures(self, cases):
        """[{case, level, lane, server, load, outcome, note, issues: [...]}]
        for every failed case: the issue it recorded first, then any other
        open regression issue whose title names it, then open suite-change
        proposals on this repo that name it."""
        rows, wanted = [], set()
        for cid, c in cases.items():
            if c.get("outcome") != "fail":
                continue
            recorded = [int(x) for x in re.findall(r"\d+", str(c.get("issue") or ""))]
            wanted |= set(recorded)
            rows.append((cid, c, recorded))
        self.poke(wanted)
        with self.mu:
            out = []
            for cid, c, recorded in sorted(rows):
                nums = recorded + [n for n in self.by_case.get(cid, []) if n not in recorded]
                out.append(
                    {
                        "case": cid,
                        **{k: c.get(k) for k in ("level", "lane", "server", "load", "note")},
                        "issues": [self.issue(n) for n in nums] + self.suite.get(cid, []),
                    }
                )
            return {"rows": out, "errors": list(self.errors), "fetched": self.fetched or None}


REG_ISSUES = RegressionIssues()


def _loop_key():
    """Changes when a session starts or ends, or a cycle begins, in either loop."""
    key = []
    for idx in INDEXES.values():
        with idx.lock:
            last = idx.sessions[-1] if idx.sessions else None
            key.append(
                (
                    idx.run_header and idx.run_header["time"],
                    last and (last["time"], last["label"], last["usage"] is not None),
                )
            )
    return tuple(key)


def processes():
    """Running drivers, one row per driver. A driver's own subshells share
    its command line and are left out; a driver another started (release
    gates running run-regression.sh) is listed with its parent's pid."""
    try:
        out = subprocess.run(
            ["ps", "-axo", "pid=,ppid=,etime=,command="],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
    except Exception:
        return [], 0
    rows, claude = {}, 0
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4:
            continue
        pid, ppid, etime, cmd = parts
        if re.search(r"(^|/)claude\s.*(-p|--print)\b", cmd):
            claude += 1
        m = DRIVER_RE.search(cmd)
        if m and _is_ours(pid, m.group(1)):
            rows[pid] = {
                "pid": int(pid),
                "ppid": ppid,
                "elapsed": etime.strip(),
                "driver": m.group(2),
                "name": f"run-{m.group(2)}.sh",
                "args": (m.group(3) or "").strip(),
                "local": bool(OTHER_TARGET.search(cmd)),
                "cmd": cmd,
            }
            continue
        m = PY_DRIVER_RE.search(cmd)
        # One lsof: a second can come back empty (slow, or the process gone) (harnest#439).
        cwd = _cwd(pid) if m else None
        if m and cwd and Path(cwd).resolve() == ROOT:
            rows[pid] = {
                "pid": int(pid),
                "ppid": ppid,
                "elapsed": etime.strip(),
                "driver": m.group(1),
                "name": f"harness.drivers.{m.group(1)}",
                "args": (m.group(2) or "").strip(),
                "local": bool(OTHER_TARGET.search(cmd)),
                "cmd": cmd,
            }

    def outer(r):
        # climb past subshells of the same command
        while r["ppid"] in rows and rows[r["ppid"]]["cmd"] == r["cmd"]:
            r = rows[r["ppid"]]
        return r

    top = [r for r in rows.values() if outer(r) is r]
    for r in top:
        p = rows.get(r["ppid"])
        r["parent"] = outer(p)["pid"] if p else None
    # a driver started from a shell's subshell: find its driver ancestor
    for r in top:
        if r["parent"] is None:
            r["parent"] = _driver_ancestor(r["ppid"], {x["pid"] for x in top})
    for r in top:
        del r["cmd"]
    for r in top:
        r["local"] = r["local"] or _env_says_local(r["pid"])
    return sorted(top, key=lambda r: r["pid"]), claude


_OURS = {}


def _is_ours(pid, script):
    """True when the script is this checkout's: tests/test-drivers.sh runs
    the real drivers from a copy of the harness in a temp dir."""
    key = (pid, script)
    if key not in _OURS:
        path = Path(script)
        if not path.is_absolute():
            cwd = _cwd(pid)
            path = Path(cwd) / path if cwd else None
        try:
            _OURS[key] = bool(path) and path.resolve().parent == ROOT
        except OSError:
            _OURS[key] = False
        if len(_OURS) > 2000:
            _OURS.clear()
    return _OURS[key]


def _cwd(pid):
    try:
        out = subprocess.run(
            ["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"], capture_output=True, text=True, timeout=3
        ).stdout
    except Exception:
        return None
    return next((l[1:] for l in out.splitlines() if l.startswith("n")), None)


def _driver_ancestor(ppid, drivers):
    """The nearest driver above a process, through at most six parents."""
    for _ in range(6):
        if not ppid or ppid in ("0", "1"):
            return None
        if int(ppid) in drivers:
            return int(ppid)
        try:
            ppid = subprocess.run(
                ["ps", "-o", "ppid=", "-p", str(ppid)], capture_output=True, text=True, timeout=3
            ).stdout.strip()
        except Exception:
            return None
    return None


def _env_says_local(pid):
    try:
        out = subprocess.run(
            ["ps", "eww", "-o", "command=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=3,
        ).stdout
        return bool(OTHER_TARGET.search(out))
    except Exception:
        return False


def lock(name):
    owner = LOGS / name / "owner"
    try:
        text = owner.read_text().strip()
        since = owner.stat().st_mtime  # written once, when the driver took the lock
    except (FileNotFoundError, NotADirectoryError):
        return None
    pid = text.split()[0] if text else ""
    alive = False
    if pid.isdigit():
        try:
            os.kill(int(pid), 0)
            alive = True
        except OSError:
            pass
    return {"owner": text, "alive": alive, "since": since}


HMS_RE = re.compile(r"^\d\d:\d\d:\d\d$")


def _clock_epoch(hms, now):
    """The most recent past instant a log's HH:MM:SS names (it carries no date)."""
    h, m, sec = map(int, hms.split(":"))
    t = time.mktime(time.localtime(now)[:3] + (h, m, sec, 0, 0, -1))
    return t - 86400 if t > now + 60 else t


def release():
    """The newest release's gate log, if one ran in the last day."""
    dirs = sorted(LOGS.glob("release-*/gates.out"), key=lambda p: p.stat().st_mtime)
    if not dirs:
        return None
    p = dirs[-1]
    if time.time() - p.stat().st_mtime > 86400:
        return None
    lines = [l for l in p.read_text(errors="replace").splitlines() if l.startswith("[release ")]
    return {"file": str(p.relative_to(LOGS)), "lines": lines[-12:], "mtime": p.stat().st_mtime}


def _loop_run(run):
    """The page's view of a loop run: its board history, and the tickets
    that left the board (closed) or joined it (arrived) since it began."""
    board, base = run["board"], run["baseline"] or set()
    gone = sorted(run["seen"].keys() - board.keys(), reverse=True)
    new = sorted(run["seen"].keys() - base, reverse=True)
    return {
        "start": run["start"],
        "cycle": run["cycle"],
        "cost": round(run["cost"], 2),
        "sessions": run["sessions"],
        "points": list(run["points"]),
        "repo": TICKET_REPO,
        "closed": [{"number": n, "title": run["seen"][n]} for n in gone],
        "arrived": [{"number": n, "title": run["seen"][n], "open": n in board} for n in new],
    }


def _pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # alive, another user's
    except OSError:
        return False
    return True


def loop_state(path=None, now=None):
    """logs/loop/state.json plus what the file cannot say about itself:

    - live: the pid is alive and the heartbeat is no older than 2 x poll_secs
    - stalled: the pid is alive with an old heartbeat (and the status is not
      "stopping"), or the pid is gone without a clean "stopped"
    - health: live | stopping | stalled | gone | stopped, the one word the page shows

    "stopping" (SIGTERM, waiting out deploys) stops the heartbeat on purpose, so
    an alive driver in it is stopping, not stalled. None when there is no file or
    it is unreadable: the page then falls back to the old per-stream views."""
    d = _read_json(Path(path or LOOP_STATE))
    if not isinstance(d, dict):
        return None
    now = time.time() if now is None else now
    alive = _pid_alive(d.get("pid"))
    try:
        poll = float(d.get("poll_secs") or 60)
        age = now - float(d.get("heartbeat") or 0)
    except (TypeError, ValueError):
        poll, age = 60.0, float("inf")
    fresh = age <= 2 * poll
    status = d.get("status")
    if status == "stopped":
        health = "stopped"
    elif not alive:
        health = "gone"
    elif status == "stopping":  # before fresh: a stopping loop is never "live", whatever its heartbeat
        health = "stopping"
    elif fresh:
        health = "live"
    else:
        health = "stalled"
    d["live"] = health == "live"
    d["stalled"] = health in ("stalled", "gone")
    d["health"] = health
    d["age"] = round(age, 1) if age != float("inf") else None
    d["repo"] = TICKET_REPO
    d["measures"] = code_pool_measures(Path(path or LOOP_STATE).parent / "code-pool.jsonl", now)
    return d


def code_pool_measures(record, now):
    """R17 1b's measures over 24 h and 7 days, from the loop's code-pool.jsonl (harness/loop_state.py
    RECORD), which outlives driver restarts: landings (sessions that landed a commit), the pushes git
    refused (a session that gave up after refusals counts its refusals, not a landing), refused per
    landing (None with no landing), and the median wait for a code slot."""
    recs = []
    try:
        with open(record) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and isinstance(r.get("at"), (int, float)):
                    recs.append(r)
    except OSError:
        pass
    out = {}
    for name, span in (("24h", 86400), ("7d", 7 * 86400)):
        rs = [r for r in recs if now - span <= r["at"] <= now]
        lands = [r for r in rs if r.get("t") == "land"]
        landed = sum(1 for r in lands if (r.get("landed") or 0) > 0)
        refused = sum(int(r.get("refused") or 0) for r in lands)
        waits = sorted(float(r.get("secs") or 0) for r in rs if r.get("t") == "wait")
        med = None
        if waits:
            k = len(waits) // 2
            med = waits[k] if len(waits) % 2 else (waits[k - 1] + waits[k]) / 2
        out[name] = {
            "landings": landed,
            "refused": refused,
            "per_landing": round(refused / landed, 2) if landed else None,
            "wait_median_secs": None if med is None else round(med),
        }
    return out


def _r17_holder(held, loop):
    """The lock is held by the R17 loop driver (logs/loop/state.json's pid). Its
    per-server log is written only while that server runs a session, carries no
    numbered cycles and no board (the loop card above shows the board), so the
    stream's run summary and its log age say nothing about the loop's health."""
    if not held or not held.get("alive") or not isinstance(loop, dict):
        return False
    return (held["owner"].split() or [""])[0] == str(loop.get("pid"))


def state():
    procs, claude = processes()
    loop = loop_state()
    streams = {}
    for name, idx in INDEXES.items():
        idx.refresh()
        try:
            mtime = idx.path.stat().st_mtime
        except FileNotFoundError:
            mtime = None
        with idx.lock:
            recent = [dict(s) for s in idx.sessions[-40:]]
            run_header = idx.run_header and dict(idx.run_header)
            loop_run = idx.loop_run and _loop_run(idx.loop_run)
        held = lock(LOCKS[name])
        looping = bool(held and held["alive"] and held["owner"].split()[1:2] == ["run-loop"])
        # A run is the live loop's only if it began after that loop took the lock:
        # a restarted loop's first cycle hasn't logged yet, and the log has no dates
        if not looping or (loop_run and _clock_epoch(loop_run["start"], time.time()) < held["since"] - 5):
            loop_run = None
        r17 = _r17_holder(held, loop)
        if r17:
            loop_run = None
        streams[name] = {
            "file": STREAMS[name],
            "mtime": mtime,
            "lock": held,
            "run": run_header,
            "sessions": recent,
            "loop_run": loop_run,
            "looping": looping and not r17,
            "r17": r17,
        }
    # A state file left by an earlier R17 run says nothing while something else holds
    # the locks: its totals and its "gone" would take over the header and the cost.
    if loop and loop.get("health") in ("gone", "stopped") and any(v["looping"] for v in streams.values()):
        loop = None
    flags = sorted(p.name for p in LOGS.glob("stop-after-cycle*"))
    attn = attention_state(loop)
    # this Mac's sessions, from every server's log (a code session writes to the log of
    # the server it was started for); the delegate keeps its own card
    now = time.time()
    mac = [
        dict(x, file=v["file"], at=_clock_epoch(x["time"], now))
        for n, v in streams.items()
        if n != "delegate"
        for x in v["sessions"]
        if x.get("where") == "mac" and (x["turns"] or x["usage"] or x["model"]) and HMS_RE.match(str(x["time"]))
    ]
    mac.sort(key=lambda x: x["at"], reverse=True)
    return {
        "now": time.time(),
        "drivers": procs,
        "claude_sessions": claude,
        "streams": streams,
        "loop": loop,
        "stop_flags": flags,
        "mac_sessions": mac[:25],
        "release": release(),
        "attention": attn,
    }


def _read_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


_COVERAGE = {"key": None, "value": None}


def coverage():
    """Per level: cases, and how many have a current requirements entry
    (the rest run on the primary only). Recomputed when a suite or the
    requirements file changes."""
    files = sorted(ROOT.glob("regression-suite-*.md")) + [ROOT / "regression-requirements.json"]
    key = tuple((f.name, f.stat().st_mtime) for f in files if f.exists())
    if key == _COVERAGE["key"]:
        return _COVERAGE["value"]
    out = []
    try:
        from harness import requirements as req
        from harness.profile import load

        side = req.load_sidecar(ROOT / "regression-requirements.json")
        for lv in load().levels:
            blocks = req.case_blocks(ROOT / lv.file)
            context = req.contexts(ROOT / lv.file)
            needs = [req.need_for(c, b, side, context) for c, b in blocks.items()]
            loads = {}
            for n in needs:
                k = n.load if n.known else "unknown"
                loads[k] = loads.get(k, 0) + 1
            out.append({"level": lv.name, "cases": len(blocks), "current": sum(n.known for n in needs), "loads": loads})
    except Exception as e:  # noqa: BLE001 - shown on the page
        out = [{"error": f"{type(e).__name__}: {e}"}]
    _COVERAGE.update(key=key, value=out)
    return out


def regression_state():
    """What the /regression page shows: the fleet's live state file, its
    recent runs, one-server regression runs from each stream, requirements
    runs, and requirements coverage."""
    for idx in INDEXES.values():
        idx.refresh()
    procs = processes()[0]
    fleet_runs = []
    for f in sorted(FLEET.glob("runs/*.json"), reverse=True)[:12]:
        d = _read_json(f)
        if d:
            outcomes = {}
            for c in d.get("cases", {}).values():
                outcomes[c.get("outcome")] = outcomes.get(c.get("outcome"), 0) + 1
            fleet_runs.append(
                {
                    "id": d.get("id"),
                    "status": d.get("status"),
                    "levels": d.get("levels"),
                    "started": d.get("started"),
                    "finished": d.get("finished"),
                    "model": d.get("model"),
                    "outcomes": outcomes,
                    "cost": round(sum(l.get("cost", 0) for l in d.get("lanes", [])), 2),
                }
            )
    fleet = _read_json(FLEET / "state.json")
    start = control.failed_start(fleet)
    if fleet:
        fleet["locks"] = {n: lock(LOCKS[n]) for n in LOCKS if n != "delegate"}  # servers only
        live = fleet["status"] in ("starting", "running", "sweeping")
        if live and not any(d["driver"] == "fleet" for d in procs):
            fleet["status"] = "interrupted"  # its driver is gone without writing its end
    failures = REG_ISSUES.failures(fleet.get("cases", {}) if fleet else {})
    single = {}
    for name, idx in INDEXES.items():
        with idx.lock:
            runs = [dict(r) for r in idx.regression_runs[-6:]]
        held = (lock(LOCKS[name]) or {}).get("alive")
        if runs and runs[-1]["status"] == "running" and not held:
            runs[-1]["status"], runs[-1]["current"] = "interrupted", None
        single[name] = runs
    req_driver = any(d["driver"] == "requirements" for d in procs)
    reqs = {}
    for name, idx in INDEXES.items():
        with idx.lock:
            rs = [dict(r) for r in idx.requirements_runs[-3:]]
        if rs and rs[-1]["status"] == "running" and not req_driver:
            rs[-1]["status"] = "interrupted"
        reqs[name] = rs
    return {
        "now": time.time(),
        "fleet": fleet,
        "start": start,  # a run started here that has no state yet, or never got one
        "fleet_runs": fleet_runs,
        "failures": failures,
        "single": single,
        "requirements": reqs,
        "coverage": coverage(),
        "drivers": procs,
    }


def log_files():
    files = []
    for p in (
        list(LOGS.glob("*.log"))
        + list(LOGS.glob("*.out"))
        + list(LOGS.glob("fleet/*.json"))
        + list(LOGS.glob("release-*/*.out"))
        + list(LOGS.glob("release-*/*.log"))
    ):
        st = p.stat()
        files.append({"name": str(p.relative_to(LOGS)), "size": st.st_size, "mtime": st.st_mtime})
    return sorted(files, key=lambda f: -f["mtime"])


def read_log(name, offset):
    """Bytes of logs/<name> from <offset>, or its last 64 KB when offset is
    -1. Only files log_files() lists are served."""
    allowed = {f["name"] for f in log_files()}
    if name not in allowed:
        return None
    p = LOGS / name
    size = p.stat().st_size
    tail = not 0 <= offset <= size
    start = max(0, size - LOG_TAIL_BYTES) if tail else offset
    with open(p, "rb") as f:
        f.seek(start)
        data = f.read(min(size - start, 2 * 1024 * 1024))
    if tail and start > 0:
        # started mid-line: drop the fragment
        nl = data.find(b"\n") + 1
        data, start = data[nl:], start + nl
    # whole lines only; a partial last line arrives with the next poll
    cut = data.rfind(b"\n") + 1
    return {"offset": start + cut, "text": data[:cut].decode("utf-8", "replace"), "size": size}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype, extra=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        for k, v in extra:
            self.send_header(k, v)
        self.send_header("Cache-Control", "no-store")
        # never framed (a page can't overlay the controls to steer a click),
        # never sniffed as another type
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _local_only(self):
        """Refuse anyone off the local network, whatever --host binds to:
        a router port-forward must not make this page public. The Host
        check stops DNS rebinding (a web page's own domain pointed here),
        so only an IP, localhost or a .local name reaches the page."""
        try:
            peer = ipaddress.ip_address(self.client_address[0])
        except ValueError:
            peer = None
        if peer and getattr(peer, "ipv4_mapped", None):
            peer = peer.ipv4_mapped
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        try:
            ipaddress.ip_address(host)
            host_ok = True
        except ValueError:
            host_ok = host == "localhost" or host.endswith(".local")
        if peer and (peer.is_loopback or peer.is_private or peer.is_link_local) and host_ok:
            return True
        self._send(403, b"local network only", "text/plain")
        return False

    def do_GET(self):
        if not self._local_only():
            return
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path == "/":
                self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif u.path == "/api/state":
                self._json(state())
            elif u.path == "/regression":
                self._send(200, REGRESSION_PAGE.read_bytes(), "text/html; charset=utf-8")
            elif u.path == "/api/regression":
                self._json(regression_state())
            elif u.path == "/api/attention":
                self._json(api_attention())
            elif u.path in STATIC:
                name, ctype = STATIC[u.path]
                self._send(200, (PAGE.parent / name).read_bytes(), ctype)
            elif u.path == "/api/control":
                self._control_get()
            elif u.path == "/unlock":
                self._unlock(q.get("key", [""])[0])
            elif u.path == "/api/logs":
                self._json(log_files())
            elif u.path == "/api/log":
                res = read_log(q.get("file", [""])[0], int(q.get("offset", ["-1"])[0]))
                self._json(res) if res else self._json({"error": "no such log"}, 404)
            else:
                self._send(404, b"not found", "text/plain")
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _peer(self):
        return self.client_address[0]

    def _control_get(self):
        """The controls' choices and token, to a viewer on this machine; to
        anyone else only that there are none. Another origin can't read this
        response (no CORS headers), so it can't learn the token."""
        if not control.local_viewer(self._peer(), self.headers):
            return self._json({"enabled": False, "why": "controls answer only on this machine (http://127.0.0.1)"})
        if not control.unlocked(self.headers):
            # on this machine but without the cookie: say how to unlock, nothing more
            return self._json(
                {"enabled": False, "locked": True, "why": "open the link `scripts/loop.zsh status` prints"}
            )
        try:
            control.check(self._peer(), self.headers, method="GET")
        except control.Refused as e:
            return self._json({"enabled": False, "why": e.msg}, e.code)
        self._json({"enabled": True, "token": control.TOKEN, **control.options(processes()[0])})

    def _unlock(self, given):
        """The unlock link: on this machine, with the right key, set the
        controls cookie and go to the page (the key leaves the address bar)."""
        if not control.local_viewer(self._peer(), self.headers):
            return self._send(403, b"the unlock link works only at http://127.0.0.1:<port>", "text/plain")
        if not control.key_ok(given):
            control.audit(self._peer(), {}, "refused 403: bad unlock key")
            return self._send(403, b"wrong key: use the link `scripts/loop.zsh status` prints", "text/plain")
        control.audit(self._peer(), {}, "unlocked")
        self._send(303, b"", "text/plain", (("Set-Cookie", control.set_cookie()), ("Location", "/")))

    def do_POST(self):
        # Read a bounded body first, so a refusal is an answer rather than a
        # reset. One over MAX_BODY but under DRAIN_MAX is read and dropped (unread
        # bytes make the close a reset the client sees instead of the 413); a
        # longer one is never read. Either way the connection closes.
        try:
            n = int(self.headers.get("Content-Length") or "-1")
        except ValueError:
            n = -1
        raw = self.rfile.read(n) if 0 < n <= control.MAX_BODY else None
        if raw is None:
            if control.MAX_BODY < n <= DRAIN_MAX:
                self.rfile.read(n)
            self.close_connection = True
        if not self._local_only():
            return
        try:
            if urlparse(self.path).path != "/api/control":
                return self._send(404, b"not found", "text/plain")
            body = None
            try:
                control.check(self._peer(), self.headers)
                if raw is None:
                    raise control.Refused(413, f"body: 1 to {control.MAX_BODY} bytes")
                try:
                    body = json.loads(raw)
                except ValueError:
                    raise control.Refused(400, "body: not JSON") from None
                self._json(control.act(self._peer(), body, processes()[0], verify_pid=_still_regression))
            except control.Refused as e:
                if body is None:
                    control.audit(self._peer(), {}, f"refused {e.code}: {e.msg}")
                self._json({"ok": False, "message": e.msg}, e.code)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *args):
        pass


def _still_regression(pid):
    """Re-checked just before a TERM: the pid is still a regression driver of this checkout."""
    return any(p["pid"] == pid and p["driver"] in ("fleet", "regression") for p in processes()[0])


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=int(os.environ.get("DASHBOARD_PORT", "8780")))
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    control.key()  # first, so `scripts/loop.zsh dashboard` finds it to print the link
    for idx in INDEXES.values():
        idx.refresh()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"harnest dashboard on http://{args.host}:{args.port}  (logs: {LOGS})", flush=True)
    # never the key itself: this output lands in logs/dashboard.stdout
    print(f"controls: `scripts/loop.zsh status` prints the unlock link (key in {control.KEY_FILE})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

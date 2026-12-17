"""R17 loop state file: logs/loop/state.json, the dashboard's view of the loop.

The driver feeds it through the methods below on every event; write() renders
the whole file to a temp name and renames it, so a reader never sees a partial
file. A heartbeat calls write() every LOOP_POLL_SECS so "fresh" means "alive".
Pure stdlib; the lock lets the heartbeat thread write while the driver mutates.
"""

from __future__ import annotations

import copy
import json
import os
import re
import threading
import time

from harness.scheduler import CODE_QUEUES, DELEGATE_QUEUES, FREE_QUEUES, GPU_QUEUES, LEAD_QUEUES, needs

# Resources of this Mac, not of one server: state.json lists their sessions
# under "shared". The code and lead pools are one for every server (R17 1b).
SHARED = ("code", "leadtree", "free", "delegate")
# Rendered under "code", "lead" and "delegate", not "shared" (the dashboard's cards read them there)
POOLS = {"code": "code", "leadtree": "lead", "delegate": "delegate"}
DAY = 24 * 3600

SERIES_MAX = 720  # 6 h of samples at 30 s
BUCKET = 300  # the coarse series: five-minute buckets...
BUCKETS_MAX = DAY // BUCKET  # ...for a day (288, plus the one filling)
SUITE_MAX = 50  # suite landings kept for Don
LANDINGS_MAX = 20  # code sessions' landings kept
# Beside state.json, appended for good: each code item's wait for a slot and each code session's
# landing. state.json starts empty at every restart; the spec's measures (refused pushes per
# landing, median code-slot wait) are over a week, so the dashboard reads them from here.
RECORD = "code-pool.jsonl"
# status_board's mark on a parked issue's title, after the "[<loop>] " claim mark when it has one
PARKED = re.compile(r"(\[[\w.-]+\] )?\(parked\) ")
AGENT_OWNERS = frozenset({"owner:implementer", "owner:tester", "owner:reviewer", "owner:lead"})
# "stopped" is the last word of a driver that exited cleanly; the dashboard
# tells it from a dead one (a stale heartbeat with another status).
STATUSES = ("running", "draining", "stopping", "paused-rate-limit", "paused-day-budget", "stopped")


class Coarse:
    """A day of samples in five-minute buckets: [bucket start, mean of channel 1, ...], a channel's mean
    None when it had no value. Memory is bounded by the day, whatever the sample cadence."""

    def __init__(self, channels):
        self.n = channels
        self._b = []  # [start, [sum, count] per channel], oldest first

    def add(self, now, *values):
        start = int(now // BUCKET * BUCKET)
        if not self._b or self._b[-1][0] < start:
            self._b.append([start, [[0, 0] for _ in range(self.n)]])
        cur = self._b[-1][1]
        for acc, v in zip(cur, values, strict=True):
            if v is not None:
                acc[0] += v
                acc[1] += 1
        while self._b and self._b[0][0] <= now - DAY:
            self._b.pop(0)

    def points(self):
        return [[start] + [a / c if c else None for a, c in accs] for start, accs in self._b]


def workers_busy(health):
    """True when any worker in /api/health's `workers` runs a job (its
    `current_job` is set), False when none does, None when the shape is unknown
    (no list, no entries, or an entry without the `current_job` key)."""
    if not isinstance(health, dict):
        return None
    workers = health.get("workers")
    if not isinstance(workers, list) or not workers:
        return None
    busy = False
    for w in workers:
        if not isinstance(w, dict) or "current_job" not in w:
            return None
        if w["current_job"]:
            busy = True
    return busy


def _median(xs):
    """The median of a sorted list; None for none. Whole seconds."""
    if not xs:
        return None
    n = len(xs)
    return round(xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2)


class LoopState:
    def __init__(
        self,
        path: str,
        servers: list[str],
        clock=time.time,
        poll_secs: int = 60,
        code_cap=None,
        lead_cap=None,
        delegate_cap=None,
    ):
        self.path = path
        self.code_cap = code_cap  # the code pool's size, so the dashboard can draw its idle units
        self.lead_cap = lead_cap  # the lead pool's (design and decompose)
        self.delegate_cap = delegate_cap  # R19's escalation delegate's
        self.clock = clock
        self.poll_secs = poll_secs
        self._lock = threading.RLock()
        now = clock()
        self._started = now
        self._status = "running"
        self._servers = {
            s: {
                "deployed": None,
                "develop": None,
                "deploy": {"state": "idle", "waiting": [], "last": None},
                "workers": [],
                "queues": {},
            }
            for s in servers
        }
        self._sessions = []  # (item, server, session dict)
        self._rows = []
        self._fetched = None  # the board read's epoch
        self._readable = True
        self._history = []
        self._baseline = None
        self._seen = {}
        self._totals = {"sessions": 0, "cost": 0, "closed": 0}
        self._gpu = {}
        self._gpu_last = {}  # server -> (t, slot_busy, worker_busy)
        self._suite = []  # landings that left work on a branch for Don
        self._landings = []  # code sessions ended: what reached develop
        self._held = {}  # issue -> the develop sha it is held at
        self._pools = {"code": [], "free": []}  # [t, units in use], capped like the gpu series
        self._pools_24h = {"code": Coarse(1), "free": Coarse(1)}
        self._gpu_24h = {}  # server -> Coarse(slot, worker)
        self._first_offer = {}  # item key -> (item, t first offered and not yet started)
        self._verify_waits = {}  # server -> [(started at, secs a ready verify waited)]
        self._code_waits = []  # [(started at, secs a code item waited from first offer)]
        self._deploys = {}  # server -> [(at, secs)], one per deploy

    # -- sessions ---------------------------------------------------------
    def session_started(self, item, server, label, model, log, branch=None):
        """branch: the code tree's branch, for a code session. The session's verify_server is the
        item's own (a code item's slot server may differ from where it is verified)."""
        session = {
            "label": label,
            "kind": item.queue,
            "issue": item.issue,
            "model": model,
            "started": self.clock(),
            "log": log,
            "cost_so_far": None,
            "branch": branch,
            "verify_server": item.server,
        }
        with self._lock:
            now = session["started"]
            first = self._first_offer.pop(item.key, None)
            if first is not None and item.queue == "tester:verify" and item.server is not None:
                waits = self._verify_waits.setdefault(item.server, [])
                waits.append((now, max(0, now - first[1])))
                del waits[:-SERIES_MAX]
            elif first is not None and item.queue in CODE_QUEUES:
                wait = max(0, now - first[1])
                self._code_waits.append((now, wait))
                del self._code_waits[:-SERIES_MAX]
                self._record({"t": "wait", "at": now, "secs": wait, "queue": item.queue, "issue": item.issue})
            self._sessions.append((item, server, session))

    def offered(self, items):
        """The items the driver offered the scheduler this round: one first offered stays "waiting
        since" that time until it starts (session_started) or is no longer offered."""
        with self._lock:
            now = self.clock()
            keys = {i.key for i in items}
            for i in items:
                if i.key not in self._first_offer:
                    self._first_offer[i.key] = (i, now)
            for k in [k for k in self._first_offer if k not in keys]:
                del self._first_offer[k]

    def session_cost(self, item, server, cost):
        """A running session's estimated cost so far (harness/live_cost.py);
        its ended cost, not this, goes into the totals."""
        with self._lock:
            for it, sv, session in self._sessions:
                if it == item and sv == server:
                    session["cost_so_far"] = cost
                    break

    def session_ended(self, item, server, cost):
        with self._lock:
            for i, (it, sv, _) in enumerate(self._sessions):
                if it == item and sv == server:
                    del self._sessions[i]
                    break
            self._totals["sessions"] += 1
            if cost is not None:
                self._totals["cost"] = round(self._totals["cost"] + cost, 6)

    # -- per-server facts -------------------------------------------------
    def deploy(self, server, state, waiting, last=None):
        with self._lock:
            d = self._servers[server]["deploy"]
            d["state"] = state
            d["waiting"] = list(waiting)
            if last is not None:
                d["last"] = dict(last)
                log = self._deploys.setdefault(server, [])
                if last.get("at") is not None and (not log or log[-1][0] != last["at"]):
                    log.append((last["at"], last.get("secs") or 0))
                    del log[:-SERIES_MAX]

    def heads(self, server, deployed, develop):
        with self._lock:
            self._servers[server]["deployed"] = deployed
            self._servers[server]["develop"] = develop

    def released(self, server):
        """The driver no longer drives <server> (stop-after-cycle, a failed
        preflight): it shows as released, with nothing queued or held."""
        with self._lock:
            if server in self._servers:
                self._servers[server]["released"] = True
                self._servers[server]["queues"] = {}

    def queues(self, server, queues):
        """What waits for <server>'s GPU. Only GPU queues are kept: a code, lead,
        review or delegate item targeted at the server runs on this Mac from a
        shared pool and never holds the GPU, so it is listed under its pool."""
        with self._lock:
            self._servers[server]["queues"] = {k: list(v) for k, v in queues.items() if k in GPU_QUEUES}

    def workers(self, server, workers):
        """The server's per-card list: [{"device", "busy", "job"}]."""
        with self._lock:
            self._servers[server]["workers"] = list(workers)

    def status(self, s):
        if s not in STATUSES:
            raise ValueError(f"loop status {s!r} not in {STATUSES}")
        with self._lock:
            self._status = s

    def suite_problem(self, p):
        """A suite landing that did not land cleanly (suite_tree.land's
        "conflict" or "stranded"): {at, label, issue, server, result, branch}."""
        with self._lock:
            self._suite.append(dict(p))
            del self._suite[:-SUITE_MAX]

    def landing(self, server, issue, label, refused, commits, at):
        """A code session ended: how many pushes to develop git refused and the commits it landed."""
        with self._lock:
            self._landings.append(
                {
                    "issue": issue,
                    "label": label,
                    "server": server,
                    "refused": refused,
                    "commits": list(commits),
                    "at": at,
                }
            )
            del self._landings[:-LANDINGS_MAX]
        self._record(
            {
                "t": "land",
                "at": at,
                "issue": issue,
                "label": label,
                "server": server,
                "refused": refused,
                "landed": len(commits),
            }
        )

    def _record(self, rec):
        """One line on RECORD beside state.json; a failed write is dropped, never the loop's problem."""
        try:
            with open(os.path.join(os.path.dirname(self.path), RECORD), "a") as f:
                f.write(json.dumps(rec) + "\n")
        except OSError:
            pass

    def held(self, held):
        """{issue: sha}: issues kept from a new session until origin/develop moves from <sha>."""
        with self._lock:
            self._held = dict(held)

    def closed(self, n):
        with self._lock:
            self._totals["closed"] = n

    # -- board ------------------------------------------------------------
    def board(self, rows, readable, fetched=None):
        """rows: [number, status, owner, title], read from GitHub at epoch
        <fetched> (board.fetched). An unreadable board keeps the last rows and
        adds no history (an empty read is not "all closed")."""
        with self._lock:
            self._readable = bool(readable)
            if not readable:
                return
            if fetched is not None:
                self._fetched = fetched
            rows = [list(r) for r in rows]
            if self._baseline is None:
                self._baseline = {r[0] for r in rows}
            for r in rows:
                self._seen[r[0]] = r[3]
            if rows == self._rows and self._history:
                return
            self._rows = rows
            owners = ["parked" if PARKED.match(str(r[3])) else r[2] for r in rows]
            self._history.append(
                {
                    "time": self.clock(),
                    "closed": len(self._seen) - len(rows),
                    "agents": sum(o in AGENT_OWNERS for o in owners),
                    "don": owners.count("owner:don"),
                    "parked": owners.count("parked"),
                    "arrived": len(self._seen.keys() - self._baseline),
                }
            )
            del self._history[:-400]

    # -- gpu --------------------------------------------------------------
    def gpu_sample(self, server, slot_busy, worker_busy):
        """Integrates the previous sample's state over the time since it."""
        with self._lock:
            now = self.clock()
            g = self._gpu.setdefault(server, {"wall": 0, "slot_busy": 0, "worker_busy": 0, "series": []})
            last = self._gpu_last.get(server)
            if last is not None:
                dt = max(0, now - last[0])
                g["wall"] += dt
                if last[1]:
                    g["slot_busy"] += dt
                if last[2]:
                    g["worker_busy"] += dt
            self._gpu_last[server] = (now, bool(slot_busy), worker_busy)
            g["series"].append(
                {
                    "t": now,
                    "slot": int(bool(slot_busy)),
                    "worker": None if worker_busy is None else int(bool(worker_busy)),
                }
            )
            del g["series"][:-SERIES_MAX]
            self._gpu_24h.setdefault(server, Coarse(2)).add(
                now, int(bool(slot_busy)), None if worker_busy is None else int(bool(worker_busy))
            )

    def sample_pools(self, code_in_use, free_in_use):
        """Units of the shared code and free pools in use, on the gpu series' cadence."""
        with self._lock:
            now = self.clock()
            for name, n in (("code", code_in_use), ("free", free_in_use)):
                self._pools[name].append([now, n])
                del self._pools[name][:-SERIES_MAX]
                self._pools_24h[name].add(now, n)

    # -- output -----------------------------------------------------------
    def _slots(self, server):
        held = {}
        for item, sv, session in self._sessions:
            try:
                resources = sorted(needs(item, sv))
            except ValueError:
                resources = []
            for res in resources:
                if res not in SHARED and sv == server:
                    held.setdefault(res, []).append({"resource": res, "session": dict(session)})
        res = "gpu:" + server
        slots = held.pop(res, None) or [{"resource": res, "session": None}]
        for res in sorted(held):
            slots.extend(held[res])
        return slots

    def snapshot(self):
        with self._lock:
            servers = {}
            for name, s in self._servers.items():
                v = copy.deepcopy(s)
                v["slots"] = [] if s.get("released") else self._slots(name)
                servers[name] = v
            shared, pools = [], {"code": [], "lead": [], "delegate": []}
            for item, sv, session in self._sessions:
                try:
                    need = needs(item, sv)
                except ValueError:
                    continue
                # a code (or lead) session holds a code (leadtree) unit and a free one: an entry each
                for res in SHARED:
                    if res in need:
                        pools.get(POOLS.get(res), shared).append({"resource": res, "session": dict(session)})
            now = self.clock()
            gpu = copy.deepcopy(self._gpu)
            for name in self._servers:
                g = gpu.setdefault(name, {"wall": 0, "slot_busy": 0, "worker_busy": 0, "series": []})
                waits = sorted(w for t, w in self._verify_waits.get(name, ()) if now - t <= DAY)
                g["series_24h"] = self._gpu_24h[name].points() if name in self._gpu_24h else []
                g["verify_wait_median_secs"] = _median(waits)
                g["deploy_secs_24h"] = sum(secs for at, secs in self._deploys.get(name, ()) if now - at <= DAY)

            def waiting(queues):
                return [
                    {"queue": i.queue, "issue": i.issue, "since": t}
                    for i, t in self._first_offer.values()
                    if i.queue in queues
                ]

            return {
                "pid": os.getpid(),
                # R18: who this driver's sessions run as; scripts/loop.zsh status and the page show it (harnest#460)
                "agent_users": os.environ.get("AGENT_USERS") or "0",
                "started": self._started,
                "heartbeat": self.clock(),
                "poll_secs": self.poll_secs,
                "status": self._status,
                "board_readable": self._readable,
                "servers": servers,
                "code": {
                    "cap": self.code_cap,
                    "slots": pools["code"],
                    "series": [list(p) for p in self._pools["code"]],
                    "series_24h": self._pools_24h["code"].points(),
                    "waiting": waiting(CODE_QUEUES),
                    # the spec's "median wait for a code slot": first offer to start, over 24 h
                    "wait_median_secs": _median(sorted(w for t, w in self._code_waits if now - t <= DAY)),
                },
                # design and decompose: a lead tree per unit, read-only, so no landings
                "lead": {"cap": self.lead_cap, "slots": pools["lead"], "waiting": waiting(LEAD_QUEUES)},
                # R19's delegate: its own pool, read-only on GitHub and a merged tree
                "delegate": {"cap": self.delegate_cap, "slots": pools["delegate"], "waiting": waiting(DELEGATE_QUEUES)},
                "shared": {
                    "slots": shared,
                    # reviews, spec and handoff checks, the curator: the free pool's own queues
                    "waiting": waiting(FREE_QUEUES),
                    "series": [list(p) for p in self._pools["free"]],
                    "series_24h": self._pools_24h["free"].points(),
                },
                "board": {
                    "rows": copy.deepcopy(self._rows),
                    "history": copy.deepcopy(self._history),
                    "fetched": self._fetched,
                },
                "totals": dict(self._totals),
                "gpu": gpu,
                "suite": {"problems": copy.deepcopy(self._suite)},
                "landings": copy.deepcopy(self._landings),
                "held": [{"issue": n, "until_develop_moves_from": sha} for n, sha in sorted(self._held.items())],
            }

    def write(self):
        # One writer at a time (the tmp name is shared), and the snapshot is
        # taken under the same lock, so a heartbeat's older snapshot can never
        # land after the driver's newer one.
        with self._lock:
            data = json.dumps(self.snapshot())
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                f.write(data)
            os.replace(tmp, self.path)

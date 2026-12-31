"""The dashboard's regression progress, read from a loop log the way
run-regression.sh and harness.drivers.regression write it."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("dash_serve", HERE / "dashboard" / "serve.py")
serve = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serve)
# state() starts a background GitHub read when no live loop has one: never from here. It would be a
# real one, and its thread can outlive its test and call the `_gh` a later one put in its place.
serve.ATTENTION.poke = lambda key, force=False: None

LOG = """\
=== 09:00:00 regression run (anthropic/claude-sonnet-5-5, level=smoke, suite=/h/s.md, workspace=regression-smoke, target=lem, head=develop @ abc1234, 3 cases in sessions of 2) ===
--- 09:00:01 smoke session 1 of 2: S-F001 S-F002 ---
=== 09:00:01 regression:smoke.1 of 2 (anthropic/claude-sonnet-5-5) ===
[regression:smoke.1 of 2] model: claude-sonnet-5-5
[regression:smoke.1 of 2] REGRESSION-RESULT: S-F001 pass
[regression:smoke.1 of 2] REGRESSION-RESULT: S-F002 fail #12
[regression:smoke.1 of 2] usage: turns=9 duration=60s cost=$1.25 ctx_peak=40k in=1 cache_read=1 cache_write=1 out=1
--- 09:01:01 smoke session 2 of 2: S-F003 ---
[regression:smoke.2 of 2] REGRESSION-SKIP: S-F003 fixture x
[regression:smoke.2 of 2] usage: turns=3 duration=20s cost=$0.50 ctx_peak=20k in=1 cache_read=1 cache_write=1 out=1
--- 09:01:30 smoke session 3: final sweep ---
[regression:smoke.lem-1.4] usage: turns=1 duration=1s cost=$9.00 ctx_peak=1k in=1 cache_read=1 cache_write=1 out=1
[regression:smoke.sweep] usage: turns=2 duration=10s cost=$0.25 ctx_peak=10k in=1 cache_read=1 cache_write=1 out=1
=== 10:00:00 regression run (anthropic/claude-sonnet-5-5, level=complete, suite=/h/c.md, workspace=regression-complete, target=lem, head=develop @ def5678, 20 cases in sessions of 8) ===
--- 10:00:01 complete session 1 of 3: C-F001 C-F002 ---
[regression:complete.1 of 3] usage: turns=3 duration=20s cost=$0.50 ctx_peak=20k in=1 cache_read=1 cache_write=1 out=1
[regression:complete] session 1 aborted (MCP unreachable); skipping the rest of this level and the sweep
=== 11:00:00 regression run (anthropic/claude-sonnet-5-5, level=security.mini-ai, suite=/h/x.md, workspace=regression-security, target=mini-ai, head=develop @ 1) ===
=== 11:00:01 regression-mini-ai:security (anthropic/claude-sonnet-5-5) ===
[regression-mini-ai:security] usage: turns=30 duration=600s cost=$4.00 ctx_peak=90k in=1 cache_read=1 cache_write=1 out=1
"""


LOOP_LOG = """\
[loop] 08:09:40 start tester:#1853 (tester:verify) on lem, slot s1
=== 08:09:54 cycle item: tester:#1853 (anthropic/claude-opus-5-5) ===
[tester:#1853] · ctx=40k out=8
[tester:#1853] usage: turns=10 duration=33s cost=$0.4 ctx_peak=42.9k in=1 cache_read=1 cache_write=1 out=1
=== 08:11:04 cycle item: implementer:#1846 (anthropic/claude-sonnet-5-5) ===
[implementer:#1846] · ctx=35k out=8
[loop] 08:17:53 start reviewer:#1846 (reviewer:arch) on lem, slot s1
[reviewer:#1846] · ctx=49k out=8
[loop] 08:18:00 start tester:#1847 (tester:handoff) on lem, slot s2
[tester:#1847] · ctx=20k out=8
[lead:#1853] · ctx=80k out=8
"""


class MacOrGpu(unittest.TestCase):
    """A session is lem's GPU work or this Mac's: code, lead and review sessions write to a
    server's log too, and the dashboard files them under the Mac (Don, 2026-12-05)."""

    def index(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = Path(d.name, "loop.log")
        p.write_text(LOOP_LOG)
        idx = serve.StreamIndex(p)
        idx.refresh()
        return {x["tag"]: x["where"] for x in idx.sessions if x["turns"] or x["usage"]}

    def test_by_queue_when_the_start_line_names_it_else_by_role(self):
        self.assertEqual(
            {
                "tester:#1853": "gpu",  # tester:verify
                "implementer:#1846": "mac",  # no start line in this log: its role
                "reviewer:#1846": "mac",
                "tester:#1847": "mac",  # tester:handoff runs from the free pool
                "lead:#1853": "mac",
            },
            self.index(),
        )

    def test_regression_sessions_are_gpu_work(self):
        self.assertEqual("gpu", serve.where("regression:smoke.1 of 2"))
        self.assertEqual("gpu", serve.where("regression-mini-ai:security"))

    def test_the_page_files_mac_sessions_on_their_own_card(self):
        page = (HERE / "dashboard" / "index.html").read_text()
        self.assertIn('x.where !== "mac"', page)
        self.assertIn("st.mac_sessions", page)


class SharedChrome(unittest.TestCase):
    """Both pages wear the same chrome (dashboard/ui.css, ui.js) and put the controls in
    the same place: the header's Controls button and its panel."""

    def test_both_pages_share_the_header_and_controls(self):
        for name, here in (
            ("index.html", 'href="/" aria-current="page"'),
            ("regression.html", 'href="/regression" aria-current="page"'),
        ):
            page = (HERE / "dashboard" / name).read_text()
            for needle in (
                '<link rel="stylesheet" href="/ui.css">',
                '<script src="/ui.js"></script>',
                '<script src="/control.js" defer></script>',
                '<nav class="pages"',
                here,
                'id="drivers"',
                'id="control-toggle"',
                '<section class="card" id="control" hidden',
            ):
                self.assertIn(needle, page, f"{name}: {needle}")
            # ui.js loads before the page's own script, which uses its names
            self.assertLess(page.index('src="/ui.js"'), page.index("<script>\n"), name)
            # the shared helpers are defined once, in ui.js
            for dup in ("const esc =", "function ago(", "const LS ="):
                self.assertNotIn(dup, page, f"{name}: {dup}")


class Controls(unittest.TestCase):
    def test_every_clickable_word_is_a_real_control(self):
        # a span or an href-less <a> can't be reached from the keyboard
        for name in ("index.html", "regression.html"):
            page = (HERE / "dashboard" / name).read_text()
            self.assertNotRegex(page, r'<span class="link"', name)
            self.assertNotRegex(page, r"<a data-", name)

    def test_a_legends_words_share_a_baseline(self):
        css = (HERE / "dashboard" / "ui.css").read_text()
        self.assertRegex(css, r"\.legend \{[^}]*align-items: baseline")


class Progress(unittest.TestCase):
    def test_runs_read_from_the_log(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "loop.log")
            p.write_text(LOG)
            idx = serve.StreamIndex(p)
            idx.refresh()
        smoke, complete, whole = idx.regression_runs
        self.assertEqual(("smoke", "lem", "develop @ abc1234"), (smoke["level"], smoke["target"], smoke["head"]))
        self.assertEqual(
            (3, 3, 3, "done"), (smoke["total"], smoke["cases_done"], smoke["sessions_done"], smoke["status"])
        )
        self.assertEqual({"S-F001": "pass", "S-F002": "fail"}, smoke["results"])
        self.assertEqual(1, smoke["skips"])
        self.assertEqual(2.0, smoke["cost"], "a fleet lane's session is not this run's")
        self.assertEqual((2, "aborted"), (complete["cases_done"], complete["status"]))
        self.assertEqual(
            ("security.mini-ai", None, "done", 4.0), (whole["level"], whole["total"], whole["status"], whole["cost"])
        )

    def test_a_newer_run_ends_an_unfinished_one(self):
        log = (
            LOG.split("[regression:smoke.1 of 2] model")[0]
            + LOG.split("--- 09:01:30 smoke session 3: final sweep ---\n")[1]
        )
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "loop.log")
            p.write_text(log)
            idx = serve.StreamIndex(p)
            idx.refresh()
        self.assertEqual("interrupted", idx.regression_runs[0]["status"])

    def test_python_drivers_are_drivers(self):
        m = serve.PY_DRIVER_RE.search(
            "/Library/Frameworks/Python.framework/Versions/3.13/Resources/Python.app/"
            "Contents/MacOS/Python -m harness.drivers.fleet all"
        )
        self.assertEqual(("fleet", " all"), m.groups())
        self.assertIsNone(serve.PY_DRIVER_RE.search("python3 -m unittest discover"))


class Failures(unittest.TestCase):
    def test_failures_link_recorded_and_open_issues(self):
        calls = []

        def gh(args):
            calls.append(args)
            if args[:2] == ["issue", "list"] and "dkackman/harnest" in args:
                return [{"number": 130, "title": "suite: C-F091 - stale", "url": "h130", "state": "OPEN", "labels": []}]
            if args[:2] == ["issue", "list"]:
                return [
                    {
                        "number": 935,
                        "title": "C-F408 [minid]: catalog empty",
                        "url": "u935",
                        "state": "OPEN",
                        "labels": [],
                    },
                    {
                        "number": 940,
                        "title": "C-F408 and C-F091: same root",
                        "url": "u940",
                        "state": "OPEN",
                        "labels": [],
                    },
                ]
            return {
                "number": 12,
                "title": "C-F001 old",
                "url": "u12",
                "state": "CLOSED",
                "labels": [{"name": "owner:x"}],
            }

        cases = {
            "C-F408": {"level": "complete", "lane": "minid-1", "outcome": "fail", "issue": "#935"},
            "C-F091": {"level": "complete", "lane": "lem-1", "outcome": "fail"},
            "C-F001": {"level": "complete", "lane": "lem-2", "outcome": "fail", "issue": "#12"},
            "C-F002": {"level": "complete", "lane": "lem-2", "outcome": "pass", "issue": "#99"},
        }
        old, serve._gh = serve._gh, gh
        try:
            ri = serve.RegressionIssues()
            ri.failures(cases)  # starts the fetch
            for _ in range(100):
                if ri.fetched:
                    break
                serve.time.sleep(0.02)
            got = {r["case"]: [(i["number"], i.get("state")) for i in r["issues"]] for r in ri.failures(cases)["rows"]}
        finally:
            serve._gh = old
        self.assertEqual(
            {
                "C-F001": [(12, "closed")],
                "C-F091": [(940, "open"), (130, "open")],
                "C-F408": [(935, "open"), (940, "open")],
            },
            got,
        )
        self.assertEqual([["issue", "view", "12"]], [c[:3] for c in calls if c[0] == "issue" and c[1] == "view"])


class StreamIndexLock(unittest.TestCase):
    def test_concurrent_refreshes_count_each_session_once(self):
        import threading

        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "loop.log"
            log.write_text("".join(f"=== 09:00:{i % 60:02d} session {i} ===\n" for i in range(150)))
            idx = serve.StreamIndex(log)
            line = idx._line
            idx._line = lambda raw: (serve.time.sleep(0.001), line(raw))[1]  # a slow parse
            # a refresh that finds the lock held waits for it, then sees the other's work done
            idx.lock.acquire()
            ts = [threading.Thread(target=idx.refresh) for _ in range(2)]
            for t in ts:
                t.start()
            serve.time.sleep(0.1)
            self.assertEqual(0, len(idx.sessions), "a refresh ran without the lock")
            idx.lock.release()
            for t in ts:
                t.join()
            self.assertEqual(150, len(idx.sessions))
            self.assertEqual(log.stat().st_size, idx.offset)


class StreamIndexParallel(unittest.TestCase):
    """Parallel slots write one loop.log: another item's banner lands while sessions run."""

    def sessions(self, text):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "loop.log"
            log.write_text(text)
            idx = serve.StreamIndex(log)
            idx.refresh()
            return [(s["label"].split(" (")[0], s["usage"] is not None) for s in idx.sessions]

    def test_a_banner_does_not_duplicate_a_running_session(self):
        got = self.sessions(
            "=== 09:00:00 lead:#1875 (anthropic/claude-opus-5-5) ===\n"
            "[lead:#1875] rendering\n"
            "=== 09:01:00 cycle item: tester:#1911 (anthropic/claude-opus-5-5) ===\n"
            "[lead:#1875] still rendering\n"
            "=== 09:02:00 feature run (anthropic/claude-opus-5-5): design 1914 ===\n"
            "[lead:#1875] usage: turns=3 duration=60s cost=$0.10 ctx_peak=10k\n"
        )
        self.assertEqual([("lead:#1875", True)], got)

    def test_a_banner_still_starts_a_finished_tag_afresh(self):
        # the serial loop: a headless [implementer] in each cycle is a new session
        got = self.sessions(
            "=== 09:00:00 cycle 1 ===\n"
            "[implementer] work\n"
            "[implementer] usage: turns=1 duration=5s cost=$0.01 ctx_peak=1k\n"
            "=== 09:05:00 cycle 2 ===\n"
            "[implementer] more work\n"
        )
        self.assertEqual([("implementer", True), ("implementer", False)], got)


FIXTURES = HERE / "tests" / "fixtures" / "loop-state"
PAGE = (HERE / "dashboard" / "index.html").read_text()
DEAD_PID = 2**22 + 12345  # above the default pid_max on macOS and Linux


class LoopCard(unittest.TestCase):
    """The loop card's server half: state.json (written by harness.loop_state,
    see tests/fixtures/loop-state/generate.py) plus liveness."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name, "state.json")

    def put(self, name, pid=None, heartbeat_age=None, now=None):
        """Copy a fixture with a pid and a heartbeat `heartbeat_age` s before `now`."""
        d = json.loads((FIXTURES / f"{name}.json").read_text())
        now = now or 2_000_000_000.0
        d["pid"] = pid if pid is not None else os.getpid()
        if heartbeat_age is not None:
            d["heartbeat"] = now - heartbeat_age
        self.path.write_text(json.dumps(d))
        return now

    def loop(self, now):
        return serve.loop_state(self.path, now)

    def test_the_code_pool_measures_come_from_the_record(self):
        # refused pushes per landing and the median code-slot wait, over 24 h and 7 days,
        # read from code-pool.jsonl so a driver restart does not reset them
        now = 1_000_000.0
        recs = [
            {"t": "land", "at": now - 3600, "refused": 1, "landed": 2},
            {"t": "land", "at": now - 7200, "refused": 0, "landed": 1},
            {"t": "land", "at": now - 7300, "refused": 3, "landed": 0},  # gave up: refusals, no landing
            {"t": "land", "at": now - 3 * 86400, "refused": 4, "landed": 1},  # in the week, not the day
            {"t": "land", "at": now - 9 * 86400, "refused": 9, "landed": 1},  # older than a week
            {"t": "wait", "at": now - 60, "secs": 30},
            {"t": "wait", "at": now - 120, "secs": 600},
            {"t": "wait", "at": now - 180, "secs": 90},
            {"t": "wait", "at": now - 2 * 86400, "secs": 5000},
        ]
        Path(self.path).parent.joinpath("code-pool.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in recs) + "not json\n"
        )
        self.put("running", pid=os.getpid(), heartbeat_age=5, now=now)
        m = self.loop(now)["measures"]
        self.assertEqual(m["24h"], {"landings": 2, "refused": 4, "per_landing": 2.0, "wait_median_secs": 90})
        self.assertEqual(m["7d"], {"landings": 3, "refused": 8, "per_landing": 2.67, "wait_median_secs": 345})

    def test_no_record_no_measures(self):
        now = 1_000_000.0
        self.put("running", pid=os.getpid(), heartbeat_age=5, now=now)
        m = self.loop(now)["measures"]
        self.assertEqual(m["24h"], {"landings": 0, "refused": 0, "per_landing": None, "wait_median_secs": None})

    def test_loop_live(self):
        now = self.put("running", heartbeat_age=10)
        lp = self.loop(now)
        self.assertEqual((True, False, "live"), (lp["live"], lp["stalled"], lp["health"]))
        self.assertEqual(("running", os.getpid()), (lp["status"], lp["pid"]))

    def test_loop_live_edge_is_twice_poll_secs(self):
        self.assertTrue(self.loop(self.put("running", heartbeat_age=120))["live"])  # poll_secs 60
        self.assertFalse(self.loop(self.put("running", heartbeat_age=121))["live"])

    def test_loop_stalled_old_heartbeat(self):
        now = self.put("stalled", heartbeat_age=600)
        lp = self.loop(now)
        self.assertEqual((False, True, "stalled"), (lp["live"], lp["stalled"], lp["health"]))
        self.assertEqual(now - 600, lp["heartbeat"], "the page says stalled since this time")

    def test_loop_stalled_dead_pid(self):
        now = self.put("running", pid=DEAD_PID, heartbeat_age=5)  # fresh heartbeat, nobody home
        lp = self.loop(now)
        self.assertEqual((False, True, "gone"), (lp["live"], lp["stalled"], lp["health"]))

    def test_stopped_is_neither_live_nor_stalled(self):
        for pid in (os.getpid(), DEAD_PID):
            lp = self.loop(self.put("stopped", pid=pid, heartbeat_age=86400))
            self.assertEqual((False, False, "stopped"), (lp["live"], lp["stalled"], lp["health"]), pid)

    def test_stopping_with_old_heartbeat_is_stopping_not_stalled(self):
        # SIGTERM wait_deploys: the heartbeat stops while the driver drains
        lp = self.loop(self.put("stopping", heartbeat_age=900))
        self.assertEqual(("stopping", False, False), (lp["health"], lp["stalled"], lp["live"]))
        # a dead pid mid-stop is a dead driver
        lp = self.loop(self.put("stopping", pid=DEAD_PID, heartbeat_age=900))
        self.assertEqual(("gone", True), (lp["health"], lp["stalled"]))

    def test_stopping_with_fresh_heartbeat_is_stopping(self):
        # the last heartbeat before SIGTERM is still fresh: stopping, never green live
        lp = self.loop(self.put("stopping", heartbeat_age=5))
        self.assertEqual(("stopping", False, False), (lp["health"], lp["stalled"], lp["live"]))

    def test_rate_limited_is_live(self):
        lp = self.loop(self.put("rate-limited", heartbeat_age=3))
        self.assertEqual(("live", "paused-rate-limit"), (lp["health"], lp["status"]))

    def test_loop_failed_deploy_passthrough(self):
        lp = self.loop(self.put("failed", heartbeat_age=3))
        self.assertEqual("failed", lp["servers"]["lem"]["deploy"]["state"])
        self.assertEqual([1452], lp["servers"]["lem"]["deploy"]["waiting"])
        self.assertEqual("stranded", lp["suite"]["problems"][0]["result"])

    def test_released_server_passthrough(self):
        lp = self.loop(self.put("deploying", heartbeat_age=3))
        self.assertTrue(lp["servers"]["mini-ai"]["released"])
        self.assertEqual("draining", lp["servers"]["lem"]["deploy"]["state"])

    def test_no_state_file(self):
        self.assertIsNone(serve.loop_state(self.path, 1.0))

    def test_unreadable_state_file_is_none(self):
        for junk in ("{not json", "[]", ""):
            self.path.write_text(junk)
            self.assertIsNone(serve.loop_state(self.path, 1.0), junk)

    def test_state_carries_loop_and_keeps_old_streams(self):
        old, old_procs = serve.LOOP_STATE, serve.processes
        serve.LOOP_STATE = self.path
        serve.processes = lambda: ([], 0)  # not this machine's live drivers (harnest#439)
        try:
            self.assertIsNone(serve.state()["loop"])
            self.put("running", heartbeat_age=0, now=serve.time.time())
            st = serve.state()
        finally:
            serve.LOOP_STATE, serve.processes = old, old_procs
        self.assertTrue(st["loop"]["live"])
        for k in ("drivers", "streams", "attention", "release"):
            self.assertIn(k, st)
        self.assertIn("loop_run", st["streams"]["lem"])
        self.assertIn("looping", st["streams"]["lem"])
        self.assertIn("r17", st["streams"]["lem"])

    def test_a_stopped_runs_state_is_dropped_while_a_bash_loop_holds_a_lock(self):
        """An earlier R17 run's file must not speak for the header or the cost
        while a loop without a state file holds the lock."""
        old, old_lock = serve.LOOP_STATE, serve.lock
        serve.LOOP_STATE = self.path
        try:
            self.put("stopped", heartbeat_age=9000, now=serve.time.time())
            serve.lock = lambda _p: None
            self.assertEqual("stopped", serve.state()["loop"]["health"])  # no loop running: it is shown
            serve.lock = lambda _p: {"owner": "999999 run-loop", "alive": True, "since": serve.time.time()}
            st = serve.state()
        finally:
            serve.LOOP_STATE, serve.lock = old, old_lock
        self.assertIsNone(st["loop"])
        self.assertTrue(st["streams"]["lem"]["looping"])

    def test_r17_holder_is_the_loop_pid(self):
        """A stream whose lock the R17 loop holds drops its bash-era run: its log
        has no numbered cycles, and the loop card carries the board."""
        held = {"owner": "4242 run-loop", "alive": True, "since": 0}
        self.assertTrue(serve._r17_holder(held, {"pid": 4242}))
        self.assertFalse(serve._r17_holder(held, {"pid": 4243}))
        self.assertFalse(serve._r17_holder(held, None))
        self.assertFalse(serve._r17_holder(dict(held, alive=False), {"pid": 4242}))
        self.assertFalse(serve._r17_holder(None, {"pid": 4242}))

    def test_fixtures_have_the_producers_shape(self):
        """A snapshot from LoopState today has the keys the committed files have."""
        spec = importlib.util.spec_from_file_location("gen", FIXTURES / "generate.py")
        gen = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(HERE))
        try:
            spec.loader.exec_module(gen)
        finally:
            sys.path.remove(str(HERE))
        st, clock = gen.build("shape")
        gen.running(st, clock)
        fresh = st.snapshot()
        files = sorted(FIXTURES.glob("*.json"))
        self.assertGreaterEqual(len(files), 6)
        for f in files:
            d = json.loads(f.read_text())
            self.assertEqual(sorted(fresh), sorted(d), f.name)
            for name, srv in d["servers"].items():
                want = set(fresh["servers"][name]) | ({"released"} if srv.get("released") else set())
                self.assertEqual(want, set(srv), f"{f.name} {name}")


class LoopGithub(unittest.TestCase):
    """ "Needs you" from the loop's own GitHub read (logs/loop/github.json, the read its
    Board shows) while the loop is live and the file fresh; the dashboard's own fetch
    otherwise."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.path = self.dir / "state.json"
        self.gh_calls, self.pokes = [], []
        saved = (serve.LOOP_STATE, serve.processes, serve._gh, serve.ATTENTION.poke)
        serve.LOOP_STATE = self.path
        serve.processes = lambda: ([], 0)
        serve._gh = lambda args: self.gh_calls.append(args) or []
        serve.ATTENTION.poke = lambda key, force=False: self.pokes.append(force)

        def restore():
            serve.LOOP_STATE, serve.processes, serve._gh, serve.ATTENTION.poke = saved

        self.addCleanup(restore)

    def live(self, status="running", heartbeat_age=0):
        d = json.loads((FIXTURES / "running.json").read_text())
        d["pid"], d["status"], d["heartbeat"] = os.getpid(), status, serve.time.time() - heartbeat_age
        self.path.write_text(json.dumps(d))

    def github(self, age):
        at = int(serve.time.time() - age)
        item = {"repo": "dw", "number": 5, "title": "t", "url": "u", "updated": "", "tags": [], "waiting": []}
        (self.dir / "github.json").write_text(
            json.dumps({"fetched": at, "other_fetched": at, "items": [item], "errors": []})
        )
        return at

    def test_a_live_loop_with_a_fresh_file_is_the_source(self):
        self.live()
        at = self.github(30)
        a = serve.state()["attention"]
        self.assertEqual(a["source"], "loop")
        self.assertEqual(a["fetched"], at)
        self.assertEqual([i["number"] for i in a["items"]], [5])
        self.assertFalse(a["busy"])
        self.assertIsNone(a["held_until"])
        self.assertEqual((self.gh_calls, self.pokes), ([], []))

    def test_a_stale_file_falls_back(self):
        self.live()
        self.github(serve.ATTN_MAX_SECS + 5)
        a = serve.state()["attention"]
        self.assertEqual(a["source"], "dashboard")
        self.assertEqual(self.pokes, [False])

    def test_no_file_falls_back(self):
        self.live()
        self.assertEqual(serve.state()["attention"]["source"], "dashboard")

    def test_a_loop_that_isnt_live_falls_back(self):
        for status, age in (("running", 9000), ("stopped", 0)):
            self.pokes.clear()
            self.live(status, age)
            self.github(5)
            a = serve.state()["attention"]
            self.assertEqual(a["source"], "dashboard", status)
            self.assertEqual(self.pokes, [False])

    def test_refresh_asks_the_live_loop(self):
        self.live()
        self.github(60)
        a = serve.api_attention()
        self.assertTrue((self.dir / "refresh-github").exists())
        self.assertTrue(a["refresh_asked"])
        self.assertEqual(a["source"], "loop")
        self.assertEqual(self.pokes, [])

    def test_refresh_right_after_a_read_asks_nothing(self):
        self.live()
        self.github(2)
        a = serve.api_attention()
        self.assertFalse((self.dir / "refresh-github").exists())
        self.assertFalse(a["refresh_asked"])

    def test_refresh_with_the_loop_down_is_a_forced_own_fetch(self):
        self.live("stopped")
        a = serve.api_attention()
        self.assertFalse((self.dir / "refresh-github").exists())
        self.assertEqual(self.pokes, [True])
        self.assertEqual(a["source"], "dashboard")

    def test_the_fallback_fetch_uses_the_shared_item_code(self):
        def gh(args):
            self.gh_calls.append(args)
            if args[0] == "api":
                return []
            return [
                {
                    "number": 3,
                    "title": "x",
                    "labels": [{"name": "owner:don"}, {"name": "parked"}],
                    "url": "u",
                    "updatedAt": "",
                    "blockedBy": {"nodes": []},
                }
            ]

        serve._gh = gh
        att = serve.Attention()
        att._fetch()
        snap = att.snapshot()
        self.assertEqual(
            [(i["repo"], i["number"], i["tags"]) for i in snap["items"]],
            [("dw", 3, ["parked"]), ("harnest", 3, ["parked"])],
        )
        self.assertEqual(snap["source"], "dashboard")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class LoopCardRender(unittest.TestCase):
    """The loop card as the page draws it: tests/fixtures/render-loop.js runs the page's own
    script over a fixture (tests/fixtures/loop-state, written by LoopState itself)."""

    def render(self, name, mutate=None):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, "state.json")
            d = json.loads((FIXTURES / f"{name}.json").read_text())
            d["pid"] = os.getpid()
            if mutate:
                mutate(d)
            src.write_text(json.dumps(d))
            lp = serve.loop_state(src, d["heartbeat"] + 5)
            out = Path(tmp, "loop.json")
            out.write_text(json.dumps(lp))
            r = subprocess.run(
                [
                    "node",
                    str(HERE / "tests" / "fixtures" / "render-loop.js"),
                    str(HERE / "dashboard" / "index.html"),
                    str(out),
                ],
                capture_output=True,
                text=True,
            )
        self.assertEqual(0, r.returncode, r.stderr)
        return r.stdout

    @staticmethod
    def text(html):
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()

    def test_the_code_pool_has_a_row_per_unit(self):
        html = self.render("code-pool")
        shared = html[html.index('lshared"') :]
        rows = re.findall(r'<div class="lslot">.*?</div>', shared, re.S)
        code = [self.text(r) for r in rows if re.search(r"\bcode \d\b", r)]
        self.assertEqual(4, len(code), code)
        for n, r in enumerate(code, 1):
            self.assertTrue(r.startswith(f"code {n} "), r)
        self.assertIn("fix/1470-x", code[0])
        self.assertIn("→ lem", code[0])
        self.assertIn("fix/1471-x", code[1])
        self.assertIn("→ mini-ai", code[1])
        self.assertIn("→ lem", code[2])
        self.assertIn("idle", code[3])
        self.assertNotIn("fix/", code[3])

    def test_the_wait_for_a_code_slot(self):
        t = self.text(self.render("code-pool"))
        self.assertIn("waiting for a code slot: 2 (oldest 14 min)", t)
        self.assertIn("code-slot wait median (24h) 6 min", t)

    def test_the_waiting_figure_says_what_it_counts(self):
        html = self.render("code-pool")
        self.assertRegex(html, r'title="[^"]*from first offer[^"]*build cap[^"]*"')

    def test_landings_and_held(self):
        t = self.text(self.render("code-pool"))
        self.assertIn("#1466 landed after 2 refused pushes", t)
        self.assertRegex(t, r"#1465 landed(?! after)")
        self.assertIn("#1467", t[t.index("held") :])
        self.assertIn("#1467 ended, nothing landed after 3 refused pushes", t)
        self.assertNotIn("not landed", t)

    def test_a_landing_shows_its_newest_commit_subject(self):
        """landing.landed() records subjects, newest first; an older state file held SHAs."""

        def subjects(d):
            d["landings"][0]["commits"] = ["fix(x): #1466 - the newest", "fix(x): #1466 - the first"]

        html = self.render("code-pool", subjects)
        t = self.text(html)
        self.assertIn("fix(x): #1466 - the newest (+1 more)", t)
        self.assertNotIn("the first", t)  # in the row's tooltip only
        self.assertIn("the first", html)
        self.assertIn("c3d4e5f", t)  # a SHA still reads as one

    def test_the_board_tells_completed_from_left_the_board(self):
        t = self.text(self.render("code-pool"))
        self.assertRegex(t, r"\d+ completed \$")
        self.assertRegex(t, r"closed \d+ .*\d+ arrived")

    def test_gpu_line_per_server_names_the_span_it_covers(self):
        t = self.text(self.render("code-pool"))
        # the fixture's coarse series covers 6 h 5 m: the label says so, not "24h"
        self.assertRegex(
            t, r"GPU 6h 5m: slot \d+%.*?, card \d+%, verify wait median \(24h\) 4 min, deploys 95 s of GPU"
        )  # lem
        self.assertRegex(
            t, r"GPU 6h 5m: slot \d+%.*?, verify wait median \(24h\) –, deploys 140 s of GPU"
        )  # mini-ai: no card
        self.assertRegex(t, r"pools 6h 5m")
        self.assertNotIn("GPU 24h", t)

    def test_a_full_day_is_labelled_24h_and_the_figures_come_from_the_coarse_series(self):
        def day(d):
            for g in d["gpu"].values():
                g["series"] = [
                    {"t": d["heartbeat"] - 30 * i, "slot": 0, "worker": 0} for i in range(20)
                ]  # the fine one says 0
                g["series_24h"] = [[d["heartbeat"] - 300 * (287 - i), 0.5, 0.25] for i in range(288)]
            d["code"]["series_24h"] = [[d["heartbeat"] - 300 * (287 - i), 2.0] for i in range(288)]
            d["shared"]["series_24h"] = [[d["heartbeat"] - 300 * (287 - i), 1.0] for i in range(288)]

        t = self.text(self.render("code-pool", day))
        self.assertIn("GPU 24h: slot 50%", t)
        self.assertIn("card 25%", t)
        self.assertIn("pools 24h", t)
        self.assertIn("code in use 2.0 of 4", t)
        self.assertIn("free in use 1.0", t)

    def test_the_baseline_sits_beside_the_live_slot_figure(self):
        t = self.text(self.render("code-pool"))
        self.assertRegex(t, r"GPU 6h 5m: slot \d+% \(baseline 16\.6%\)")  # lem
        self.assertRegex(t, r"GPU 6h 5m: slot \d+% \(baseline 8\.4%\)")  # mini-ai

    def test_a_server_with_no_baseline_shows_none(self):
        def rename(d):
            d["servers"]["other"] = d["servers"].pop("mini-ai")
            d["gpu"]["other"] = d["gpu"].pop("mini-ai")

        t = self.text(self.render("code-pool", rename))
        self.assertEqual(1, t.count("baseline"), t)

    def test_the_deploys_figure_does_not_wrap_mid_figure(self):
        html = self.render("code-pool")
        self.assertRegex(html, r'class="nw">deploys 95 s of GPU<')

    def test_pool_use_averages_from_the_series(self):
        t = self.text(self.render("code-pool"))
        self.assertRegex(t, r"code in use \d+\.\d of 4")
        self.assertRegex(t, r"free in use \d+\.\d")

    def test_an_older_state_still_renders(self):
        def old(d):
            for k in ("code", "lead", "landings", "held"):
                d.pop(k)
            d["shared"] = {"slots": d["shared"]["slots"]}
            for g in d["gpu"].values():
                g.pop("verify_wait_median_secs", None)
                g.pop("deploy_secs_24h", None)

        html = self.render("running", old)
        self.assertIn("lshared", html)
        self.assertNotIn("code 1", html)
        self.assertNotIn("undefined", html)
        self.assertNotIn("NaN", html)

    def test_the_lead_pool_has_a_row_per_unit_and_its_waiting(self):
        html = self.render("running")
        shared = html[html.index('lshared"') :]
        rows = [self.text(r) for r in re.findall(r'<div class="lslot">.*?</div>', shared, re.S)]
        lead = [r for r in rows if re.match(r"lead \d ", r)]
        self.assertEqual(2, len(lead), rows)
        self.assertIn("lead:#1448 decompose", lead[0])
        self.assertIn("lead:#1446", lead[1])
        t = self.text(shared)
        self.assertIn("waiting for a lead slot: 1", t)
        # each lead session once, in the lead pool, not again under free
        self.assertEqual(1, t.count("lead:#1446"))

    def test_a_server_card_lists_only_what_waits_for_its_gpu(self):
        """Code, lead and review work targeted at lem runs on this Mac (Don, 2026-12-05)."""

        def older(d):  # a state file from before the driver filtered them
            d["servers"]["lem"]["queues"] = {"tester:verify": [1450], "implementer:fix": [1449], "lead:design": [1452]}

        for mutate in (None, older):
            html = self.render("running", mutate)
            lem = html[html.index("lsrv") : html.index('lshared"')]
            t = self.text(lem)
            self.assertIn("lem GPU", t)
            self.assertIn("verify 1", t)
            self.assertNotIn("fix", t)
            self.assertNotIn("design", t)
            self.assertNotIn("decompose", t)
        self.assertIn("nothing waiting for this GPU", self.text(html[html.index("mini-ai") :]))

    def test_the_mac_card_says_its_lanes_run_in_parallel(self):
        t = self.text(self.render("running"))
        self.assertIn("this Mac · lanes run in parallel; none waits on a GPU", t)

    def test_the_delegate_and_review_lanes(self):
        html = self.render("running")
        shared = html[html.index('lshared"') :]
        rows = [self.text(r) for r in re.findall(r'<div class="lslot">.*?</div>', shared, re.S)]
        dl = [r for r in rows if re.match(r"delegate \d ", r)]
        self.assertEqual(3, len(dl), rows)
        self.assertIn("delegate:#1453", dl[0])
        self.assertIn("→ lem", dl[0])
        self.assertIn("idle", dl[2])
        t = self.text(shared)
        self.assertIn("nothing waiting for a delegate slot", t)
        self.assertIn("waiting for a review slot: 1", t)
        self.assertEqual(1, t.count("delegate:#1453"))  # once, in its own lane, not again under review

    def test_a_lead_row_names_the_server_it_feeds(self):
        html = self.render("running")
        shared = html[html.index('lshared"') :]
        rows = [self.text(r) for r in re.findall(r'<div class="lslot">.*?</div>', shared, re.S)]
        self.assertTrue(any(r.startswith("lead ") and "#1448" in r for r in rows), rows)

    def test_a_pool_with_no_cap_lists_its_running_units(self):
        def nocap(d):
            d["code"]["cap"] = None

        html = self.render("code-pool", nocap)
        self.assertIn("code 3", html)
        self.assertNotIn("code 4", html)


class LoopPage(unittest.TestCase):
    """What can be checked without a browser: the page reads the new fields."""

    def test_page_reads_the_loop_fields(self):
        for needle in (
            "st.loop",
            "stalled since",
            "cost_so_far",
            "slot_busy",
            "worker_busy",
            "series",
            "waiting",
            "deploy",
            "queues",
            "problems",
            "released",
            "history",
            "totals",
            "heartbeat",
            "per close",
            "paused-rate-limit",
        ):
            self.assertIn(needle, PAGE, needle)

    def test_errors_are_honest(self):
        # a fetch failure and a render error are told apart; the card goes not-current
        for needle in (
            '"dashboard server unreachable"',
            "dashboard render error: ",
            "state unknown",
            'lp.status === "stopping" && lp.health === "live"',
            '!t ? "never"',
        ):
            self.assertIn(needle, PAGE, needle)

    def test_recovery_clears_the_unknown_mark(self):
        # a good render takes the "unknown" class and its banner off the card, also when the loop is gone
        body = PAGE[PAGE.index("function renderLoop") :]
        body = body[: body.index("\n}\n")]
        self.assertIn('el.classList.remove("unknown")', body)
        self.assertLess(body.index('classList.remove("unknown")'), body.index("if (!lp) {"))
        self.assertIn('el.innerHTML = ""', body)

    def test_old_stream_views_stay(self):
        for needle in ("progress(name, s.loop_run, s.looping)", "drawBurn", "pollLog"):
            self.assertIn(needle, PAGE)


if __name__ == "__main__":
    unittest.main()


class ProcessesCwdRace(unittest.TestCase):
    """harnest#439: a Python driver's cwd is read once; a second lsof that comes back
    empty (slow under load, or the process just exited) must not crash the scan."""

    def test_cwd_gone_on_a_second_look_does_not_raise(self):
        ps = "  4242     1   01:00 /usr/bin/python3 -m harness.drivers.loop --servers lem\n"
        answers = iter([str(serve.ROOT), None])
        run, cwd = serve.subprocess.run, serve._cwd
        serve.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=ps, stderr="")
        serve._cwd = lambda pid: next(answers, None)
        try:
            rows, _ = serve.processes()
        finally:
            serve.subprocess.run, serve._cwd = run, cwd
        self.assertEqual(["harness.drivers.loop"], [r["name"] for r in rows])

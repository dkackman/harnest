"""harness/loop_state.py: the loop's state.json writer (R17)."""

import json
import os
import tempfile
import threading
import unittest
from unittest import mock

from harness import loop_state as ls
from harness.scheduler import Item


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def row(n, owner="owner:tester", title="t", status="status:fixed-pending-verify"):
    return [n, status, owner, title]


class LoopStateTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "state.json")
        self.clock = Clock()
        self.st = ls.LoopState(self.path, ["lem", "mini"], clock=self.clock)

    def read(self):
        self.st.write()
        with open(self.path) as f:
            return json.load(f)

    def test_the_code_pool_says_its_size(self):
        self.assertIsNone(self.read()["code"]["cap"])
        st = ls.LoopState(self.path, ["lem"], clock=self.clock, code_cap=3)
        st.write()
        with open(self.path) as f:
            self.assertEqual(3, json.load(f)["code"]["cap"])

    def test_write_is_atomic(self):
        self.st.board([row(i) for i in range(300)], True)
        self.st.write()
        stop = threading.Event()
        errors = []

        def reader():
            while not stop.is_set():
                try:
                    with open(self.path) as f:
                        json.load(f)
                except json.JSONDecodeError as e:
                    errors.append(e)
                except FileNotFoundError as e:
                    errors.append(e)

        t = threading.Thread(target=reader)
        t.start()
        for i in range(300):
            self.st.closed(i)
            self.st.write()
        stop.set()
        t.join()
        self.assertEqual(errors, [])
        self.assertEqual([f for f in os.listdir(self.dir.name)], ["state.json"])

    def test_board_history_only_on_change(self):
        self.st.board([row(1), row(2)], True)
        self.st.board([row(1), row(2)], True)
        self.assertEqual(len(self.read()["board"]["history"]), 1)
        self.clock.t += 5
        self.st.board([row(1), row(3, "owner:don")], True)
        h = self.read()["board"]["history"]
        self.assertEqual(len(h), 2)
        self.assertEqual(h[1]["closed"], 1)
        self.assertEqual(h[1]["agents"], 1)
        self.assertEqual(h[1]["don"], 1)
        self.assertEqual(h[1]["arrived"], 1)
        self.assertEqual(h[1]["time"], 1005.0)

    def test_parked_counts_as_parked(self):
        self.st.board([row(1, title="(parked) later"), row(2)], True)
        p = self.read()["board"]["history"][0]
        self.assertEqual((p["parked"], p["agents"]), (1, 1))

    def test_parked_behind_a_claim_mark_counts_as_parked(self):
        # status_board writes "[<loop>] (parked) <title>" on a claimed, parked issue
        rows = [row(1, "owner:don", title="[lem] (parked) idea"), row(2, "owner:don", title="[mini-ai] (parked) idea")]
        self.st.board(rows + [row(3, "owner:don", title="[lem] [docs] (parked) is in the title")], True)
        p = self.read()["board"]["history"][0]
        self.assertEqual((p["parked"], p["don"]), (2, 1))

    def test_unreadable_board_keeps_rows(self):
        self.st.board([row(1)], True)
        self.st.board([], False)
        b = self.read()
        self.assertFalse(b["board_readable"])
        self.assertEqual(len(b["board"]["rows"]), 1)
        self.assertEqual(len(b["board"]["history"]), 1)
        self.st.board([row(1)], True)
        self.assertTrue(self.read()["board_readable"])

    def test_gpu_integration(self):
        self.st.gpu_sample("lem", True, True)
        self.clock.t += 30
        self.st.gpu_sample("lem", True, False)
        self.clock.t += 30
        self.st.gpu_sample("lem", False, False)
        g = self.read()["gpu"]["lem"]
        self.assertEqual((g["slot_busy"], g["wall"], g["worker_busy"]), (60, 60, 30))
        self.assertEqual(g["series"][-1], {"t": 1060.0, "slot": 0, "worker": 0})

    def test_gpu_unknown_worker(self):
        self.st.gpu_sample("lem", True, None)
        self.clock.t += 30
        self.st.gpu_sample("lem", True, None)
        g = self.read()["gpu"]["lem"]
        self.assertEqual((g["slot_busy"], g["worker_busy"]), (30, 0))
        self.assertIsNone(g["series"][-1]["worker"])

    def test_the_24h_series_is_five_minute_buckets_of_means(self):
        self.clock.t = 3000.0  # a bucket start: 3000 = 10 * 300
        self.st.gpu_sample("lem", True, True)
        self.clock.t = 3030.0
        self.st.gpu_sample("lem", False, True)
        self.clock.t = 3060.0
        self.st.gpu_sample("lem", False, None)
        self.clock.t = 3300.0
        self.st.gpu_sample("lem", True, None)
        g = self.read()["gpu"]["lem"]["series_24h"]
        self.assertEqual(g[0], [3000, 1 / 3, 1.0])  # worker: mean of the known samples only
        self.assertEqual(g[1], [3300, 1.0, None])
        self.assertEqual(len(g), 2)

    def test_the_pool_24h_series_means_per_bucket(self):
        for t, c, f in ((3000.0, 1, 4), (3100.0, 3, 2), (3400.0, 0, 0)):
            self.clock.t = t
            self.st.sample_pools(c, f)
        d = self.read()
        self.assertEqual(d["code"]["series_24h"], [[3000, 2.0], [3300, 0.0]])
        self.assertEqual(d["shared"]["series_24h"], [[3000, 3.0], [3300, 0.0]])

    def test_the_24h_series_drops_buckets_older_than_a_day_and_stays_bounded(self):
        for i in range(0, 2 * 24 * 3600, 30):  # two days at the health cadence
            self.clock.t = 1000.0 + i
            self.st.gpu_sample("lem", i % 60 == 0, True)
            self.st.sample_pools(1, 1)
        d = self.read()
        for s in (d["gpu"]["lem"]["series_24h"], d["code"]["series_24h"], d["shared"]["series_24h"]):
            self.assertLessEqual(len(s), 289)
            self.assertGreater(len(s), 280)
            self.assertGreater(s[0][0], self.clock.t - ls.DAY - 300)
            self.assertEqual(s[-1][0], self.clock.t // 300 * 300)
        self.assertEqual(len(d["gpu"]["lem"]["series"]), ls.SERIES_MAX)  # the fine series is as before

    def test_a_restart_shows_a_short_24h_series(self):
        self.clock.t = 6000.0
        self.st.gpu_sample("lem", True, True)
        self.clock.t = 6000.0 + 2 * 3600
        self.st.gpu_sample("lem", True, True)
        s = self.read()["gpu"]["lem"]["series_24h"]
        self.assertEqual((s[0][0], s[-1][0]), (6000, 6000 + 7200))

    def test_gpu_series_capped(self):
        for _ in range(800):
            self.st.gpu_sample("lem", True, True)
            self.clock.t += 30
        self.assertEqual(len(self.read()["gpu"]["lem"]["series"]), 720)

    def test_cost_per_close(self):
        a, b = Item("tester:verify", 1, "lem"), Item("tester:verify", 2, "lem")
        for it in (a, b):
            self.st.session_started(it, "lem", "tester:#%d" % it.issue, "m", "loop.log")
            self.st.session_ended(it, "lem", 3.0)
        self.st.closed(2)
        t = self.read()["totals"]
        self.assertEqual((t["sessions"], t["cost"], t["closed"]), (2, 6.0, 2))

    def test_unknown_cost_not_added(self):
        a = Item("tester:verify", 1, "lem")
        self.st.session_started(a, "lem", "tester:#1", "m", "l")
        self.st.session_ended(a, "lem", None)
        t = self.read()["totals"]
        self.assertEqual((t["sessions"], t["cost"]), (1, 0))

    def test_cost_so_far_shows_on_the_running_session(self):
        a = Item("implementer:fix", 7, "lem")
        self.st.session_started(a, "lem", "implementer:#7", "claude-x", "loop.log")
        self.st.session_cost(a, "lem", 1.25)
        slots = {s["resource"]: s["session"] for s in self.read()["code"]["slots"]}
        self.assertEqual(slots["code"]["cost_so_far"], 1.25)
        self.st.session_cost(Item("implementer:fix", 8, "lem"), "lem", 9.0)  # not running: ignored
        self.st.session_ended(a, "lem", 1.5)
        self.assertEqual(self.read()["totals"]["cost"], 1.5)  # the ended cost counts, not the estimate

    def test_slots(self):
        a = Item("implementer:fix", 7, "lem")
        c = Item("curator", None, None)
        self.st.session_started(a, "lem", "implementer:#7", "claude-x", "loop.log")
        self.st.session_started(c, None, "curator", "claude-y", "c.log")
        d = self.read()
        self.assertEqual(d["servers"]["lem"]["slots"], [{"resource": "gpu:lem", "session": None}])
        code = [s["session"] for s in d["code"]["slots"]]
        self.assertEqual(
            code,
            [
                {
                    "label": "implementer:#7",
                    "kind": "implementer:fix",
                    "issue": 7,
                    "model": "claude-x",
                    "started": 1000.0,
                    "log": "loop.log",
                    "cost_so_far": None,
                    "branch": None,
                    "verify_server": "lem",
                }
            ],
        )
        shared = d["shared"]["slots"]
        self.assertEqual(
            sorted(s["resource"] for s in shared), ["free", "free"]
        )  # implementer and curator: a free each
        self.st.session_ended(a, "lem", 1.0)
        d = self.read()
        self.assertEqual(len(d["shared"]["slots"]), 1)
        self.assertTrue(all(s["session"] is None for s in d["servers"]["lem"]["slots"]))

    def test_the_lead_pool_is_shared_rows_with_its_cap_and_waiting(self):
        st = ls.LoopState(self.path, ["lem", "mini"], clock=self.clock, lead_cap=2)
        d1 = Item("lead:design", 7, None, candidates=("lem", "mini"))
        d2 = Item("lead:decompose", 8, None, candidates=("lem", "mini"))
        st.session_started(d1, "lem", "lead:#7", "m", "l")
        st.session_started(d2, "mini", "lead:#8 decompose", "m", "l")
        st.offered([Item("lead:design", 9, None, candidates=("lem",)), Item("implementer:fix", 10, "lem")])
        st.write()
        with open(self.path) as f:
            d = json.load(f)
        lead = d["lead"]
        self.assertEqual(lead["cap"], 2)
        self.assertEqual([s["resource"] for s in lead["slots"]], ["leadtree", "leadtree"])
        self.assertEqual([s["session"]["label"] for s in lead["slots"]], ["lead:#7", "lead:#8 decompose"])
        self.assertEqual([(w["queue"], w["issue"]) for w in lead["waiting"]], [("lead:design", 9)])
        self.assertEqual([(w["queue"], w["issue"]) for w in d["code"]["waiting"]], [("implementer:fix", 10)])
        self.assertEqual([x["resource"] for x in d["shared"]["slots"]], ["free", "free"])
        for srv in d["servers"].values():  # no per-server lead tree any more
            self.assertEqual([x["resource"] for x in srv["slots"]], [srv["slots"][0]["resource"]])

    def test_code_slots_are_shared_rows(self):
        a = Item("implementer:fix", 7, "mini", candidates=("lem", "mini"))
        self.st.session_started(a, "lem", "implementer:#7", "m", "l", branch="develop")
        d = self.read()
        self.assertEqual([s["resource"] for s in d["code"]["slots"]], ["code"])
        s = d["code"]["slots"][0]["session"]
        # the slot server (lem) may differ from where it is verified (mini)
        self.assertEqual((s["branch"], s["verify_server"]), ("develop", "mini"))
        self.assertEqual([x["resource"] for x in d["shared"]["slots"]], ["free"])
        for srv in d["servers"].values():
            self.assertTrue(all(x["session"] is None for x in srv["slots"]))
        self.st.session_ended(a, "lem", 1.0)
        self.assertEqual(self.read()["code"]["slots"], [])

    def test_waiting_records_since_first_offer(self):
        a = Item("implementer:fix", 7, "lem")
        b = Item("lead:build", 8, "mini", candidates=("lem", "mini"))
        self.st.offered([a, b])
        self.clock.t += 300
        self.st.offered([a, b])
        w = self.read()["code"]["waiting"]
        self.assertEqual(
            w,
            [
                {"queue": "implementer:fix", "issue": 7, "since": 1000.0},
                {"queue": "lead:build", "issue": 8, "since": 1000.0},
            ],
        )
        self.st.session_started(a, "lem", "implementer:#7", "m", "l")  # started: no longer waiting
        self.clock.t += 10
        self.st.offered([b])
        w = self.read()["code"]["waiting"]
        self.assertEqual([x["issue"] for x in w], [8])
        self.st.offered([])  # left the board
        self.assertEqual(self.read()["code"]["waiting"], [])
        self.st.offered([b])  # back: a new wait
        self.assertEqual(self.read()["code"]["waiting"][0]["since"], 1310.0)

    def test_verify_wait_median(self):
        for n, (wait, srv) in enumerate([(10, "lem"), (40, "lem"), (20, "lem"), (99, "mini")]):
            v = Item("tester:verify", n, srv)
            self.st.offered([v])
            self.clock.t += wait
            self.st.session_started(v, srv, f"tester:#{n}", "m", "l")
        g = self.read()["gpu"]
        self.assertEqual(g["lem"]["verify_wait_median_secs"], 20)
        self.assertEqual(g["mini"]["verify_wait_median_secs"], 99)
        self.clock.t += 25 * 3600  # older than 24 h: out
        g = self.read()["gpu"]
        self.assertIsNone(g["lem"]["verify_wait_median_secs"])

    def test_code_wait_median(self):
        """The wait for a code slot, from first offer to start, of the code queues only; a day's worth."""
        for n, (q, wait) in enumerate([("implementer:fix", 60), ("lead:build", 600), ("lead:closeout", 120)]):
            c = Item(q, n, "lem", candidates=("lem", "mini"))
            self.st.offered([c])
            self.clock.t += wait
            self.st.session_started(c, "lem", f"{q}:#{n}", "m", "l")
        v = Item("tester:verify", 9, "lem")  # not a code queue
        self.st.offered([v])
        self.clock.t += 5000
        self.st.session_started(v, "lem", "tester:#9", "m", "l")
        self.assertEqual(self.read()["code"]["wait_median_secs"], 120)
        self.clock.t += 25 * 3600  # older than 24 h: out
        self.assertIsNone(self.read()["code"]["wait_median_secs"])

    def test_deploy_secs_24h(self):
        self.st.deploy("lem", "idle", [], {"at": 1000.0, "head": "a", "ok": True, "secs": 30})
        self.st.deploy("lem", "idle", [], {"at": 1000.0, "head": "a", "ok": True, "secs": 30})  # same deploy
        self.clock.t += 600
        self.st.deploy("lem", "idle", [], {"at": 1600.0, "head": "b", "ok": False, "secs": 12})
        g = self.read()["gpu"]
        self.assertEqual(g["lem"]["deploy_secs_24h"], 42)
        self.assertEqual(g["mini"]["deploy_secs_24h"], 0)
        self.clock.t += 24 * 3600
        self.assertEqual(self.read()["gpu"]["lem"]["deploy_secs_24h"], 12)

    def test_sample_pools_series_is_capped(self):
        for i in range(ls.SERIES_MAX + 5):
            self.clock.t = 1000.0 + i
            self.st.sample_pools(i % 3, 1)
        d = self.read()
        self.assertEqual(len(d["code"]["series"]), ls.SERIES_MAX)
        self.assertEqual(d["code"]["series"][-1], [1000.0 + ls.SERIES_MAX + 4, (ls.SERIES_MAX + 4) % 3])
        self.assertEqual(len(d["shared"]["series"]), ls.SERIES_MAX)
        self.assertEqual(d["shared"]["series"][0][1], 1)

    def test_a_delegate_session_is_in_its_own_pool_not_the_servers(self):
        d_item = Item("delegate:rule", 1617, "lem")
        self.st.session_started(d_item, "lem", "delegate:#1617", "claude-opus-5-5", "delegate.log")
        d = self.read()
        self.assertTrue(all(s["resource"] != "delegate" for s in d["servers"]["lem"]["slots"]))
        self.assertTrue(all(s["session"] is None for s in d["servers"]["lem"]["slots"]))
        self.assertEqual(d["shared"]["slots"], [])
        self.assertEqual(
            [(s["resource"], s["session"]["label"], s["session"]["log"]) for s in d["delegate"]["slots"]],
            [("delegate", "delegate:#1617", "delegate.log")],
        )

    def test_a_servers_queues_are_its_gpu_queues_only(self):
        """A code, lead, review or delegate item targeted at a server runs on this Mac: the
        server's card lists only what waits for its GPU (Don, 2026-12-05)."""
        self.st.queues(
            "lem",
            {
                "tester:verify": [1],
                "tester:answer": [2],
                "regression": [None],
                "implementer:fix": [3],
                "lead:decompose": [4],
                "reviewer:arch": [5],
                "delegate:rule": [6],
            },
        )
        self.assertEqual(
            self.read()["servers"]["lem"]["queues"],
            {"tester:verify": [1], "tester:answer": [2], "regression": [None]},
        )

    def test_the_free_and_delegate_pools_list_what_waits_for_them(self):
        self.st.offered(
            [Item("reviewer:arch", 5, None, ("lem",)), Item("delegate:rule", 6, "lem"), Item("tester:verify", 7, "lem")]
        )
        d = self.read()
        self.assertEqual([(w["queue"], w["issue"]) for w in d["shared"]["waiting"]], [("reviewer:arch", 5)])
        self.assertEqual([(w["queue"], w["issue"]) for w in d["delegate"]["waiting"]], [("delegate:rule", 6)])

    def test_deploy_heads_queues_status(self):
        self.st.deploy("lem", "waiting", [3, 4], {"at": 1, "head": "abc", "ok": True, "secs": 9})
        self.st.heads("lem", "a1", "b2")
        self.st.queues("lem", {"tester:verify": [3]})
        self.st.status("draining")
        d = self.read()
        s = d["servers"]["lem"]
        self.assertEqual(s["deploy"]["state"], "waiting")
        self.assertEqual(s["deploy"]["waiting"], [3, 4])
        self.assertTrue(s["deploy"]["last"]["ok"])
        self.assertEqual((s["deployed"], s["develop"]), ("a1", "b2"))
        self.assertEqual(s["queues"], {"tester:verify": [3]})
        self.assertEqual(d["status"], "draining")
        self.assertEqual(d["poll_secs"], 60)
        self.assertEqual(d["pid"], os.getpid())
        self.assertEqual(d["heartbeat"], 1000.0)
        self.assertEqual(d["started"], 1000.0)

    def test_agent_users_is_recorded(self):
        """harnest#460: scripts/loop.zsh status and the page say who the sessions run as."""
        with mock.patch.dict(os.environ, {"AGENT_USERS": "consumer"}):
            self.st.status("running")
            self.assertEqual(self.read()["agent_users"], "consumer")
        with mock.patch.dict(os.environ):
            os.environ.pop("AGENT_USERS", None)
            self.st.status("running")
            self.assertEqual(self.read()["agent_users"], "0")

    def test_code_waits_and_landings_outlive_the_driver(self):
        """logs/loop/code-pool.jsonl beside state.json: the spec's week-long measures (refused
        pushes per landing, code-slot wait) survive a restart, which state.json does not."""
        c = Item("implementer:fix", 5, "lem", candidates=("lem",))
        self.st.offered([c])
        self.clock.t += 90
        self.st.session_started(c, "lem", "implementer:#5", "m", "l")
        self.st.landing("lem", 5, "implementer:#5", 2, ["fix #5", "test #5"], 1234.5)
        self.st.landing("lem", 6, "implementer:#6", 3, [], 1240.0)  # refused, nothing landed
        with open(os.path.join(self.dir.name, ls.RECORD)) as f:
            got = [json.loads(x) for x in f]
        self.assertEqual(
            got,
            [
                {"t": "wait", "at": self.clock.t, "secs": 90, "queue": "implementer:fix", "issue": 5},
                {
                    "t": "land",
                    "at": 1234.5,
                    "issue": 5,
                    "label": "implementer:#5",
                    "server": "lem",
                    "refused": 2,
                    "landed": 2,
                },
                {
                    "t": "land",
                    "at": 1240.0,
                    "issue": 6,
                    "label": "implementer:#6",
                    "server": "lem",
                    "refused": 3,
                    "landed": 0,
                },
            ],
        )

    def test_an_unwritable_record_never_stops_the_loop(self):
        st = ls.LoopState(os.path.join(self.dir.name, "missing", "state.json"), ["lem"], clock=self.clock)
        st.landing("lem", 5, "implementer:#5", 0, ["fix"], 1.0)  # no error

    def test_landings_and_held_reach_state_json(self):
        self.assertEqual(self.read()["landings"], [])
        self.assertEqual(self.read()["held"], [])
        for i in range(ls.LANDINGS_MAX + 2):
            self.st.landing("lem", i, f"implementer:#{i}", 0, [f"fix #{i}"], 1.5)
        self.st.held({7: "abc1234"})
        d = self.read()
        self.assertEqual(len(d["landings"]), ls.LANDINGS_MAX)
        self.assertEqual(
            d["landings"][-1],
            {
                "issue": ls.LANDINGS_MAX + 1,
                "label": f"implementer:#{ls.LANDINGS_MAX + 1}",
                "server": "lem",
                "refused": 0,
                "commits": [f"fix #{ls.LANDINGS_MAX + 1}"],
                "at": 1.5,
            },
        )
        self.assertEqual(d["held"], [{"issue": 7, "until_develop_moves_from": "abc1234"}])

    def test_suite_problems(self):
        self.assertEqual(self.read()["suite"], {"problems": []})
        self.st.suite_problem({"label": "tester:#4", "result": "conflict", "branch": "suite-conflict/item-s1"})
        self.assertEqual(self.read()["suite"]["problems"][0]["branch"], "suite-conflict/item-s1")
        for i in range(60):
            self.st.suite_problem({"label": str(i), "result": "stranded"})
        self.assertEqual(len(self.read()["suite"]["problems"]), ls.SUITE_MAX)

    def test_stopped_status(self):
        self.st.status("stopped")
        self.assertEqual(self.read()["status"], "stopped")

    def test_unknown_status_refused(self):
        with self.assertRaises(ValueError):
            self.st.status("sleeping")

    def test_snapshot_taken_under_the_write_lock(self):
        held = []
        st = self.st
        real = st.snapshot

        def probe():
            # another thread can't take the lock while write() snapshots
            t = threading.Thread(target=lambda: held.append(not st._lock.acquire(blocking=False) or st._lock.release()))
            t.start()
            t.join()
            return real()

        st.snapshot = probe
        st.write()
        self.assertEqual(held, [True])

    def test_deploy_keeps_last_when_omitted(self):
        self.st.deploy("lem", "idle", [], {"at": 1, "head": "x", "ok": False, "secs": 1})
        self.st.deploy("lem", "deploying", [])
        self.assertFalse(self.read()["servers"]["lem"]["deploy"]["last"]["ok"])

    def test_poll_secs_kwarg(self):
        s = ls.LoopState(self.path, ["lem"], clock=self.clock, poll_secs=15)
        s.write()
        with open(self.path) as f:
            self.assertEqual(json.load(f)["poll_secs"], 15)


class WorkersBusy(unittest.TestCase):
    # shaped like dw's /api/health (dw/server/api_models.py WorkerInfo)
    def w(self, job, device="cuda:0"):
        return {"device": device, "name": "RTX 4090", "vram_gb": 24.0, "current_job": job, "alive": True}

    def test_busy(self):
        self.assertIs(ls.workers_busy({"status": "ok", "workers": [self.w(None), self.w("j1", "cuda:1")]}), True)

    def test_idle(self):
        self.assertIs(ls.workers_busy({"status": "ok", "workers": [self.w(None)]}), False)

    def test_unknown_shape(self):
        for bad in (None, [], {}, {"workers": None}, {"workers": [{"device": "cuda:0"}]}, {"workers": ["x"]}):
            self.assertIsNone(ls.workers_busy(bad), bad)

    def test_empty_workers_unknown(self):
        self.assertIsNone(ls.workers_busy({"workers": []}))


if __name__ == "__main__":
    unittest.main()

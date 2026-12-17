"""Writes the loop-state fixtures by driving harness.loop_state.LoopState itself,
so they carry the producer's real shape. Run from the repo root:

    python3 tests/fixtures/loop-state/generate.py

Times are absolute (T0 = the clock at the last write); the dashboard tests and
the page check shift them to "now" instead of editing the files by hand.
"""

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from harness import loop_state as ls  # noqa: E402
from harness.scheduler import Item  # noqa: E402

T0 = 1763520000 + 6 * 3600


class Clock:
    t = 1763520000.0

    def __call__(self):
        return self.t


def build(name, servers=("lem", "mini-ai"), code_cap=None, lead_cap=None, delegate_cap=3):
    clock = Clock()
    st = ls.LoopState(
        str(HERE / (name + ".json")),
        list(servers),
        clock=clock,
        poll_secs=60,
        code_cap=code_cap,
        lead_cap=lead_cap,
        delegate_cap=delegate_cap,
    )
    for s in servers:
        st.heads(s, "a1b2c3d", "a1b2c3d")
    # 6 h of samples every 30 s, busier in the middle
    for i in range(0, 721):
        clock.t = 1763520000.0 + i * 30
        for s in servers:
            slot = (i // 9) % 4 != 3
            worker = None if s == "mini-ai" else (slot and (i % 5) != 0)
            st.gpu_sample(s, slot, worker)
    clock.t = float(T0)
    st.board(
        [
            [1450, "status:fixed-pending-verify", "owner:tester", "t1"],
            [1449, "status:in-progress", "owner:implementer", "t2"],
        ],
        True,
    )
    clock.t = T0 + 1
    st.board([[1449, "status:in-progress", "owner:implementer", "t2"]], True, T0 - 30)  # the read 30 s earlier
    st.closed(3)
    st.status("running")
    return st, clock


def running(st, clock, live=True):
    clock.t = T0 - 12 * 60
    t1 = Item("tester:verify", 1450, "lem")
    st.session_started(t1, "lem", "tester:#1450", "claude-opus-5-5", "loop.log")
    clock.t = T0 - 6 * 60
    i1 = Item("implementer:fix", 1449, "lem")
    st.session_started(i1, "lem", "implementer:#1449", "claude-sonnet-5-5", "loop.log")
    clock.t = T0 - 4 * 60
    ld = Item("lead:decompose", 1448, None, ("lem", "mini-ai"))
    st.session_started(ld, "lem", "lead:#1448 decompose", "claude-opus-5-5", "loop.log")
    rv = Item("reviewer:arch", 1447, None, ("lem",))
    st.session_started(rv, "lem", "reviewer:#1447 arch", "claude-opus-5-5", "loop.log")
    # a second lead session beside the first (one lead pool for both servers), and a third waiting
    clock.t = T0 - 3 * 60
    dg = Item("lead:design", 1446, None, ("lem", "mini-ai"))
    st.session_started(dg, "mini-ai", "lead:#1446", "claude-opus-5-5", "loop-mini-ai.log")
    dl = Item("delegate:rule", 1453, "lem")
    st.session_started(dl, "lem", "delegate:#1453", "claude-opus-5-5", "delegate.log")
    st.offered([Item("lead:design", 1452, None, ("lem", "mini-ai")), Item("reviewer:docs", 1454, None, ("lem",))])
    for n in range(31):
        st.session_ended(Item("tester:verify", 1000 + n, "lem"), "lem", 58.4 / 31)  # no match: only totals move
    if not live:
        st._sessions.clear()  # a clean exit: its sessions ended
    st.queues(
        "lem", {"tester:verify": [1450], "implementer:fix": [1449, 1451], "lead:build": [], "lead:design": [1452]}
    )
    st.queues("mini-ai", {"tester:verify": [], "implementer:fix": [1460]})
    st.workers("lem", [{"device": "cuda:0", "busy": True, "job": "j1"}])
    clock.t = T0
    st.closed(6)


def code_pool(st, clock):
    """Four code units: three busy (one verified on mini-ai), one idle; two items waiting for one
    (the oldest 840 s), three landings (one after 2 refused pushes, one that landed nothing after 3), a held issue and a day of series."""
    for i in range(0, 721):  # the pools' own cadence: 30 s
        clock.t = 1763520000.0 + i * 30
        st.sample_pools((i // 7) % 4 + 1 if i % 11 else 0, (i // 5) % 5 + 1)
    for i in range(3):  # tester verifies that waited 2, 4 and 9 minutes
        clock.t = T0 - 3000 - i * 100
        it = Item("tester:verify", 1500 + i, "lem")
        st.offered([it])
        clock.t += (2, 4, 9)[i] * 60
        st.session_started(it, "lem", f"tester:#{1500 + i}", "claude-opus-5-5", "loop.log")
        st.session_ended(it, "lem", 0.5)
    for n, (q, srv, born, waited) in enumerate(
        [("implementer:fix", "lem", 20, 2), ("lead:build", "mini-ai", 11, 6), ("implementer:fix", "lem", 5, 10)]
    ):  # code items that waited 2, 6 and 10 minutes for a unit
        item = Item(q, 1470 + n, srv)
        clock.t = T0 - (born + waited) * 60
        st.offered([item])
        clock.t = T0 - born * 60
        st.session_started(
            item, "lem", f"{q.split(':')[0]}:#{1470 + n}", "claude-sonnet-5-5", "loop.log", branch=f"fix/{1470 + n}-x"
        )
        st.session_cost(item, "lem", 0.4 + n)
    clock.t = T0 - 840
    st.offered([Item("implementer:fix", 1480, "lem")])
    clock.t = T0 - 300
    st.offered([Item("implementer:fix", 1480, "lem"), Item("lead:build", 1481, "mini-ai")])
    clock.t = T0
    st.landing("lem", 1466, "implementer:#1466", 2, ["a1b2c3d", "b2c3d4e"], T0 - 1500)
    st.landing("mini-ai", 1465, "lead:#1465 build", 0, ["c3d4e5f"], T0 - 900)
    st.landing("lem", 1467, "implementer:#1467", 3, [], T0 - 600)  # stopped after three refusals: held
    st.held({1467: "a1b2c3d4e5f6"})
    st.deploy("lem", "idle", [], {"at": T0 - 3600, "head": "a1b2c3d", "ok": True, "secs": 95})
    st.deploy("mini-ai", "idle", [], {"at": T0 - 7200, "head": "a1b2c3d", "ok": True, "secs": 140})
    st.closed(6)


def finish(st, clock, name):
    clock.t = T0
    st.path = str(HERE / (name + ".json"))
    st.write()


def main():
    # the state file records the writer's pid; the tests substitute their own
    os.environ.setdefault("TZ", "UTC")
    # the live setting (harnest#460 records it), pinned so the shell running this cannot churn the files
    os.environ["AGENT_USERS"] = "consumer"
    for name in (
        "idle",
        "running",
        "deploying",
        "failed",
        "stalled",
        "rate-limited",
        "stopping",
        "stopped",
        "code-pool",
    ):
        st, clock = build(name, code_cap=4 if name == "code-pool" else 2, lead_cap=2)
        if name == "code-pool":
            code_pool(st, clock)
        elif name != "idle":
            running(st, clock, live=name != "stopped")
        if name == "deploying":
            st.heads("lem", "a1b2c3d", "e4f5a6b7c8d9")
            st.deploy("lem", "draining", [1450, 1452])
            st.released("mini-ai")
        if name == "failed":
            st.heads("lem", "a1b2c3d", "e4f5a6b7c8d9")
            st.deploy("lem", "failed", [1452], {"at": T0 - 300, "head": "e4f5a6b", "ok": False, "secs": 212})
            st.suite_problem(
                {
                    "at": T0 - 600,
                    "label": "tester:#1450",
                    "issue": 1450,
                    "server": "lem",
                    "result": "stranded",
                    "branch": "suite/1450",
                }
            )
            st.suite_problem(
                {
                    "at": T0 - 500,
                    "label": "tester:#1444",
                    "issue": 1444,
                    "server": "mini-ai",
                    "result": "conflict",
                    "branch": "suite/1444",
                }
            )
        if name in ("running", "stalled"):
            st.deploy("lem", "idle", [], {"at": T0 - 3600, "head": "a1b2c3d", "ok": True, "secs": 95})
        if name == "rate-limited":
            st.status("paused-rate-limit")
        if name == "stopping":
            st.status("stopping")
        if name == "stopped":
            st.status("stopped")
        finish(st, clock, name)
    print("wrote", len(list(HERE.glob("*.json"))), "fixtures")


if __name__ == "__main__":
    main()

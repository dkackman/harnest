"""harness/drivers/loop.py: the loop driver's choices, without sessions (R17).
The end-to-end runs are tests/test-loop-py.sh."""

import contextlib
import dataclasses
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from harness import agent_clone, gitops, loop_state
from harness.deploy_policy import DeployGate
from harness.drivers import loop
from harness.log import Log
from harness.scheduler import Item, Pool, Scheduler


def mk(servers=("lem",), **env):
    old = {k: os.environ.get(k) for k in env}
    os.environ.update({k: str(v) for k, v in env.items()})
    try:
        lp = loop.Loop(["--servers", ",".join(servers)])
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    d = tempfile.mkdtemp()
    for s in lp.servers_cfg:
        lp.srv[s.name] = loop.Srv(
            server=s,
            log=Log(os.path.join(d, f"loop{s.suffix}.log")),
            lock=os.path.join(d, f".driver.lock{s.suffix}"),
            source_dir=d,
            plugin_tree=d,
            url="http://x/mcp",
            token="t",
            gate=DeployGate(1),
        )
    lp.code_src = d  # start() sets it: the primary's clone
    lp.lead_tree = os.path.join(d, "lead")  # start() sets it: the primary's LEAD_TREE
    lp.logs = Path(d)
    lp.state = loop_state.LoopState(os.path.join(d, "state.json"), list(lp.srv), poll_secs=lp.poll)
    lp.sched = Scheduler(Pool({s: 1 for s in lp.srv}, lp.free_slots, lp.delegate_slots, lp.code_slots, lp.lead_slots))
    lp.batch_of = lambda item: []  # no gh call from a unit test
    lp.hk_ready = True
    lp.task_last = time.time() - 1  # a gap of 0 has passed, any other has not
    return lp


def run_fake(lp, item, batch=(), parent=None):
    """A running session for <item> (no process), as launch() records one."""
    if parent is not None:
        item = dataclasses.replace(item, parent=parent)
    slot = lp.free_slot()
    lp.running[slot] = loop.Running(item, item.server, slot, None, 0, Path("x"), Path("y"), batch=list(batch))
    return lp.running[slot]


class OfferTest(unittest.TestCase):
    def queues(self, lp):
        return [(i.queue, i.issue, i.server) for i in lp.offer()]

    def test_standing_task_when_lem_is_idle_and_nothing_is_queued(self):
        lp = mk(TESTER_TASK_GAP_SECS=0)
        self.assertEqual(self.queues(lp), [("tester:task", None, "lem")])

    def test_no_task_while_anything_is_queued_for_lem(self):
        lp = mk(TESTER_TASK_GAP_SECS=0)
        lp.items = [Item("lead:design", 4, "lem")]
        self.assertNotIn("tester:task", [q for q, *_ in self.queues(lp)])

    def test_a_verify_waiting_for_a_deploy_counts_as_queued(self):
        lp = mk(TESTER_TASK_GAP_SECS=0)
        lp.items = [Item("tester:verify", 4, "lem")]
        lp.srv["lem"].waiting = [4]
        self.assertEqual(self.queues(lp), [])

    def test_no_task_before_the_gap(self):
        lp = mk(TESTER_TASK_GAP_SECS=3600)
        lp.task_last = time.time()
        self.assertEqual(self.queues(lp), [])

    def test_no_task_while_held(self):
        lp = mk(TESTER_TASK_GAP_SECS=0)
        lp.hold(lp.srv["lem"], "deploy")
        self.assertEqual(self.queues(lp), [])

    def test_closures_and_task_never_both(self):
        lp = mk(TESTER_TASK_GAP_SECS=0)
        lp.srv["lem"].closures = [7]
        self.assertEqual(self.queues(lp), [("tester:closures", None, "lem")])

    def test_no_closures_while_the_task_runs(self):
        lp = mk(TESTER_TASK_GAP_SECS=999999)
        lp.srv["lem"].closures = [7]
        lp.running["s1"] = loop.Running(Item("tester:task", None, "lem"), "lem", "s1", None, 0, Path("x"), Path("y"))
        self.assertEqual(self.queues(lp), [])

    def test_nothing_before_the_first_housekeeping(self):
        lp = mk(TESTER_TASK_GAP_SECS=0)
        lp.hk_ready = False
        lp.srv["lem"].closures = [7]
        lp.curator = [3]
        self.assertEqual(self.queues(lp), [])

    def test_curator_held_by_a_release_freeze(self):
        lp = mk()
        lp.curator = [3]
        self.assertEqual(self.queues(lp), [("curator", 3, "lem")])
        lp.srv["lem"].freeze = "#9 0.6.0"
        self.assertEqual(self.queues(lp), [])

    def test_design_held_by_dw_freeze(self):
        lp = mk()
        lp.items = [Item("lead:design", 4, "lem"), Item("implementer:fix", 5, "lem")]
        lp.srv["lem"].frozen = "1"
        self.assertEqual(self.queues(lp), [("implementer:fix", 5, "lem")])

    def test_unreadable_board_offers_nothing(self):
        lp = mk(TESTER_TASK_GAP_SECS=0)
        lp.readable = False
        self.assertEqual(self.queues(lp), [])

    def test_a_drain_with_every_server_stopping_is_not_an_unreadable_board(self):
        # stop-after-cycle on every server left no board to read; that read as a failure and
        # the dashboard said the board could not be read
        lp = mk(servers=("lem", "mini-ai"))
        lp.readable = True
        for srv in lp.srv.values():
            srv.stopping = True
        said = []
        with mock.patch.object(lp, "say", side_effect=said.append), mock.patch.object(loop.board, "snapshot") as snap:
            lp.snapshot()
        snap.assert_not_called()
        self.assertTrue(lp.readable)
        self.assertFalse([x for x in said if "could not read" in x], said)

    def test_a_stopping_server_leaves_the_candidates(self):
        lp = mk(servers=("lem", "mini-ai"))
        lp.items = [Item("implementer:fix", 5, None, ("lem", "mini-ai")), Item("tester:verify", 6, "mini-ai")]
        lp.srv["lem"].stopping = True
        got = lp.offer()
        self.assertEqual(got, [Item("implementer:fix", 5, None, ("mini-ai",)), Item("tester:verify", 6, "mini-ai")])

    def test_a_server_free_item_runs_while_its_verify_server_is_not_driven(self):
        # spec section 0: a cuda fix is verified on lem, and written in mini-ai's slot meanwhile
        lp = mk(servers=("mini-ai",))
        lp.items = [Item("implementer:fix", 5, "lem", ("mini-ai",)), Item("lead:design", 6, "lem", ("mini-ai",))]
        self.assertEqual([(i.queue, i.issue) for i in lp.offer()], [("implementer:fix", 5), ("lead:design", 6)])

    def test_a_stopping_verify_server_does_not_hold_a_server_free_item(self):
        lp = mk(servers=("lem", "mini-ai"))
        lp.items = [Item("lead:build", 5, "lem", ("lem", "mini-ai"))]
        lp.srv["lem"].stopping = True
        self.assertEqual(lp.offer(), [Item("lead:build", 5, "lem", ("mini-ai",))])

    def test_a_server_free_item_verified_elsewhere_does_not_hold_lems_task(self):
        lp = mk(servers=("lem", "mini-ai"), TESTER_TASK_GAP_SECS=0)
        lp.items = [Item("lead:design", 4, "mini-ai", ("mini-ai", "lem"))]
        self.assertIn(("tester:task", None, "lem"), self.queues(lp))
        lp.items = [Item("lead:design", 4, "lem", ("lem", "mini-ai"))]
        self.assertNotIn("tester:task", [q for q, *_ in self.queues(lp)])

    def test_cooldown(self):
        lp = mk(LOOP_POLL_SECS=60)
        lp.items = [Item("implementer:fix", 5, "lem")]
        lp.last_finish[("implementer:fix", 5)] = time.monotonic()
        self.assertEqual(self.queues(lp), [])
        lp.last_finish[("implementer:fix", 5)] = time.monotonic() - 61
        self.assertEqual(self.queues(lp), [("implementer:fix", 5, "lem")])
        # an issue-less item waits longer: nothing parks a closures session that keeps failing
        lp.srv["lem"].closures = [7]
        lp.last_finish[("tester:closures", None, "lem")] = time.monotonic() - 61
        self.assertNotIn("tester:closures", [q for q, *_ in self.queues(lp)])

    def test_a_batched_issue_or_a_sibling_stage_is_busy(self):
        lp = mk(LOOP_CODE_SLOTS=3)
        run_fake(lp, Item("implementer:fix", 11, "lem"), batch=[12])
        run_fake(lp, Item("lead:build", 31, "lem"), parent=30)
        lp.items = [Item("implementer:fix", 12, "lem"), Item("lead:build", 32, "lem", parent=30)]
        self.assertEqual(lp.offer(), [])
        self.assertEqual(lp.busy_issues(), {11, 12, 31, 32})

    def test_a_sibling_stage_on_the_board_is_busy_in_any_queue(self):
        lp = mk(LOOP_CODE_SLOTS=3)
        run_fake(lp, Item("lead:build", 31, "lem"), parent=30)
        lp.rows = {"lem": [loop.board.Row(33, "implementer:fix", 30, "ready")]}
        lp.items = [Item("implementer:fix", 33, "lem"), Item("implementer:fix", 40, "lem")]
        self.assertEqual([i.issue for i in lp.offer()], [40])

    def test_a_running_code_item_on_a_stage_holds_its_siblings_builds(self):
        lp = mk(LOOP_CODE_SLOTS=4)
        run_fake(lp, Item("implementer:fix", 33, "lem"), parent=30)
        lp.items = [Item("lead:build", 31, "lem", parent=30), Item("implementer:fix", 32, "lem", parent=30)]
        self.assertEqual([(i.queue, i.issue) for i in lp.offer()], [("implementer:fix", 32)])

    def test_free_default_follows_code_slots(self):
        one, two = mk(), mk(servers=("lem", "mini-ai"))
        self.assertEqual((one.code_slots, one.free_slots), (1, 2))
        self.assertEqual((two.code_slots, two.free_slots), (2, 6))  # a code slot per driven server, + 2 lead + 2
        self.assertEqual(mk(LOOP_CODE_SLOTS=4).free_slots, 8)  # 4 code + 2 lead + 2
        self.assertEqual(mk(servers=("lem", "mini-ai"), LOOP_CODE_SLOTS=1).code_slots, 1)  # an explicit one wins
        self.assertEqual(mk(LOOP_CODE_SLOTS=4, LOOP_FREE_SLOTS=3).free_slots, 3)

    def test_an_offered_item_keeps_its_parent(self):
        lp = mk(servers=("lem", "mini-ai"))
        lp.items = [Item("lead:build", 31, None, ("lem", "mini-ai"), parent=30)]
        self.assertEqual([i.parent for i in lp.offer()], [30])

    def test_only(self):
        lp = loop.Loop(["--servers", "lem", "--only", "lead:design"])
        self.assertEqual(lp.only, {"lead:design"})
        with self.assertRaises(loop.ProfileError):
            loop.Loop(["--only", "bogus"])


class PauseTest(unittest.TestCase):
    def test_rate_limit_pauses_until_the_reset_plus_a_minute(self):
        lp = mk()
        epoch = int(time.time()) + 30
        lp.rate_limited(epoch)
        self.assertEqual(lp.paused_until, epoch + 60)
        self.assertEqual(lp.sched.next_dispatches(), [])

    def test_a_reset_already_past_does_not_pause(self):
        lp = mk()
        lp.rate_limited(int(time.time()) - 120)
        self.assertEqual(lp.paused_until, 0.0)

    def test_no_reset_named_pauses_the_fallback(self):
        lp = mk(RATE_LIMIT_FALLBACK_SECS=300)
        t = time.time()
        lp.rate_limited(None)
        self.assertGreaterEqual(lp.paused_until, t + 299)


class HelpersTest(unittest.TestCase):
    def test_env_for_never_inherits_the_code_knobs(self):
        lp = mk()
        with mock.patch.dict(os.environ, {"HARNEST_BASE_COMMIT": "a" * 40, "HARNEST_CODE_TREE": "/stale"}):
            e = lp.env_for(lp.srv["lem"])
        self.assertNotIn("HARNEST_BASE_COMMIT", e)
        self.assertNotIn("HARNEST_CODE_TREE", e)

    def test_env_for_never_passes_the_bash_loops_server_free_switch(self):
        # HARNEST_SERVER_FREE=0 is run-loop.sh's own (the old classify rows); the driver's
        # items are routed server-free, so its children must classify the same way
        lp = mk()
        with mock.patch.dict(os.environ, {"HARNEST_SERVER_FREE": "0"}):
            self.assertNotIn("HARNEST_SERVER_FREE", lp.env_for(lp.srv["lem"]))
            self.assertNotIn("HARNEST_SERVER_FREE", lp.board_env(lp.srv["lem"]))

    def test_develop_remote_comes_from_the_profile_never_a_checkout(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("HARNEST_DEVELOP_REMOTE", None)
            lp = mk()
        srv = lp.srv["lem"]
        os.system(f"git -C {srv.source_dir} init -q && git -C {srv.source_dir} remote add origin /session-made.git")
        want = "https://github.com/%s.git" % lp.profile.get("ticket_repo")
        self.assertEqual(want, "https://github.com/dkackman/diffusers-workflow.git")
        self.assertEqual(lp.env_for(srv)["HARNEST_DEVELOP_REMOTE"], want)  # not the checkout's origin
        with mock.patch.dict(os.environ, {"HARNEST_DEVELOP_REMOTE": "/stale.git"}):
            self.assertEqual(lp.env_for(srv)["HARNEST_DEVELOP_REMOTE"], want)  # read at start, not per session
        self.assertFalse(hasattr(loop, "origin_url"))

    def test_develop_remote_set_by_don_wins(self):
        lp = mk(HARNEST_DEVELOP_REMOTE="https://example.invalid/fork.git")
        self.assertEqual(lp.env_for(lp.srv["lem"])["HARNEST_DEVELOP_REMOTE"], "https://example.invalid/fork.git")

    def test_develop_remote_honors_ticket_repo(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("HARNEST_DEVELOP_REMOTE", None)
            lp = mk(TICKET_REPO="someone/fork")
        self.assertEqual(lp.env_for(lp.srv["lem"])["HARNEST_DEVELOP_REMOTE"], "https://github.com/someone/fork.git")

    def test_no_ticket_repo_sets_no_develop_remote(self):
        real = loop.load

        def load_without_ticket_repo(*a, **k):
            prof = real(*a, **k)
            get = prof.get
            prof.get = lambda key, default=None: None if key == "ticket_repo" else get(key, default)
            return prof

        with mock.patch.dict(os.environ), mock.patch.object(loop, "load", load_without_ticket_repo):
            os.environ.pop("HARNEST_DEVELOP_REMOTE", None)
            os.environ.pop("TICKET_REPO", None)
            lp = mk()
        with mock.patch.dict(os.environ, {"HARNEST_DEVELOP_REMOTE": "/stale.git"}):
            self.assertNotIn("HARNEST_DEVELOP_REMOTE", lp.env_for(lp.srv["lem"]))

    def test_label(self):
        self.assertEqual(loop.label_of(Item("tester:verify", 4, "lem")), "tester:#4")
        self.assertEqual(loop.label_of(Item("curator", 9, "lem")), "curator:harnest#9")
        self.assertEqual(loop.label_of(Item("tester:task", None, "lem")), "tester:task")

    def test_argv(self):
        r = loop.Runner()
        tester = ["python3", "-m", "harness.passes.tester"]
        self.assertEqual(r.argv(Item("tester:closures", None, "lem")), [*tester, "tester:closures"])
        self.assertEqual(r.argv(Item("tester:task", None, "lem")), [*tester, "tester:task"])
        self.assertEqual(r.argv(Item("tester:spec", 40, "lem")), [*tester, "tester:spec", "40"])
        for q in ("implementer:fix", "lead:build", "lead:closeout"):
            self.assertEqual(r.argv(Item(q, 5, "lem")), ["python3", "-m", "harness.passes.code", q, "5"])
        for role, q in (
            ("lead", "lead:design"),
            ("lead", "lead:decompose"),
            ("curator", "curator"),
            ("reviewer", "reviewer:arch"),
            ("reviewer", "reviewer:docs"),
            ("reviewer", "reviewer:ui"),
            ("delegate", "delegate:rule"),
            ("delegate", "delegate:suite"),
        ):
            self.assertEqual(r.argv(Item(q, 5, "lem")), ["python3", "-m", f"harness.passes.{role}", q, "5"])

    def test_cost(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write("x\nusage: turns=2 duration=1s cost=$0.25 ctx_peak=1k\nusage: turns=1 cost=$1.50\n")
        self.assertAlmostEqual(loop.cost_of(f.name), 1.75)
        self.assertIsNone(loop.cost_of("/nonexistent"))

    def test_the_delegate_is_a_pass_with_a_tree_of_its_own(self):
        self.assertEqual(loop.PASS["delegate:rule"], "delegate")
        self.assertEqual(loop.TREE_FAMILY["delegate:rule"], "reviewer")
        self.assertEqual(loop.label_of(Item("delegate:rule", 9, "lem")), "delegate:#9")
        self.assertEqual(loop.PASS["delegate:suite"], "delegate-suite")
        self.assertEqual(loop.label_of(Item("delegate:suite", 290, "lem")), "delegate:harnest#290")

    def test_knob(self):
        os.environ["LOOP_FREE_SLOTS"] = "x"
        try:
            with self.assertRaises(loop.ProfileError):
                loop.Loop(["--servers", "lem"])
        finally:
            del os.environ["LOOP_FREE_SLOTS"]
        lp = loop.Loop(["--servers", "lem"])
        self.assertEqual(
            (lp.free_slots, lp.poll, lp.health_secs, lp.retry_secs, lp.task_gap, lp.max_sessions),
            (2, 60, 30, 300, 5400, 0),
        )
        self.assertEqual(loop.Loop(["--servers", "lem,mini-ai"]).free_slots, 6)
        self.assertEqual(loop.Loop(["--servers", "lem,mini-ai"]).delegate_slots, 3)

    def test_suite_paths(self):
        lp = mk(servers=("lem", "mini-ai"))
        self.assertEqual(
            lp.suite_paths(lp.srv["lem"]),
            ["regression-suite-*.md", "contract/cases", "regression-perf", "regression-results"],
        )
        self.assertEqual(
            lp.suite_paths(lp.srv["mini-ai"]),
            ["regression-suite-*.md", "contract/cases", "regression-perf/mini-ai", "regression-results/mini-ai"],
        )


def stub_git(sleep_on="fetch", secs=30):
    """A git on PATH that hangs on <sleep_on> and runs the real git otherwise."""
    real = __import__("shutil").which("git")
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "git"), "w") as f:
        f.write(f'#!/bin/bash\ncase " $* " in *" {sleep_on} "*) sleep {secs}; exit 0 ;; esac\nexec {real} "$@"\n')
    os.chmod(os.path.join(d, "git"), 0o755)
    return mock.patch.dict(os.environ, {"PATH": d + os.pathsep + os.environ["PATH"]})


class FailedDeployTest(unittest.TestCase):
    """A failed deploy keeps gpu:S held through the retry window and the retry,
    and after a park until the server passes a preflight again."""

    def failing(self, lp, head="develop @ def5678"):
        srv = lp.srv["lem"]
        srv.deployed = "develop @ abc1234"
        lp.hold(srv, "deploy")
        srv.gate.set_state("deploying")
        srv.deploying = True
        lp.deployed(srv, False, head, 3)
        return srv

    def test_a_failed_deploy_keeps_the_gpu_held_and_forgets_the_head(self):
        lp = mk()
        srv = self.failing(lp)
        self.assertIn("deploy", srv.holds)
        self.assertEqual(srv.deployed, "unknown")
        lp.sched.offer([Item("tester:verify", 4, "lem")])
        self.assertEqual(lp.sched.next_dispatches(), [])

    def test_the_retry_runs_while_still_held(self):
        lp = mk()
        srv = self.failing(lp)
        srv.gate.retry_at = time.monotonic() - 1
        started = []
        lp._deploy = started.append
        lp.deploy_check()
        time.sleep(0.2)
        self.assertEqual(srv.gate.state, "deploying")
        self.assertEqual(started, [srv])
        self.assertIn("deploy", srv.holds)

    def test_no_retry_before_the_window(self):
        lp = mk()
        srv = self.failing(lp)
        srv.gate.retry_at = time.monotonic() + 60
        lp._deploy = lambda s: self.fail("deployed inside the retry window")
        lp.deploy_check()
        self.assertEqual(srv.gate.state, "failed")
        self.assertFalse(lp.quiet())  # a retry is due: --once waits for it
        self.assertIn("deploy", srv.holds)

    def test_ok_deploy_with_an_unreadable_head_is_a_failure(self):
        lp = mk()
        srv = lp.srv["lem"]
        with (
            mock.patch.object(loop.deploy, "run_deploy", return_value=(True, "unknown")),
            mock.patch.object(loop.deploy, "preflight", return_value="cuda on lem"),
        ):
            lp._deploy(srv)
        ev = lp.q.get_nowait()
        self.assertFalse(ev[2])
        lp.hold(srv, "deploy")
        srv.gate.set_state("deploying")
        lp.deployed(*ev[1:])
        self.assertIn("deploy", srv.holds)
        self.assertEqual(srv.gate.state, "failed")

    RESTARTED = "[deploy] restarting via systemd user unit dw-serve\n"

    def false_failure(self, heads, preflights, develop="def5678", out=RESTARTED, **env):
        """_deploy with a deploy.sh that exits non-zero, printing <out>; heads and
        preflights are what each re-read returns (a preflight item that is an
        exception is raised). Returns (event, log text)."""
        lp = mk(**env)
        srv = lp.srv["lem"]
        srv.develop = develop

        def run_deploy(server, say, branch="develop", logs=None):
            if logs:
                Path(logs, f".deploy{server.suffix}.out").write_text(out)
            return False, heads[0]

        with (
            mock.patch.object(loop.deploy, "run_deploy", side_effect=run_deploy),
            mock.patch.object(loop.deploy, "deployed_head", side_effect=heads[1:] + [heads[-1]] * 50),
            mock.patch.object(loop.deploy, "preflight", side_effect=preflights + [preflights[-1]] * 50),
            mock.patch.object(loop, "DEPLOY_VERIFY_POLL_SECS", 0.01),
        ):
            lp._deploy(srv)
        log = Path(srv.log.path)
        return lp, srv, lp.q.get_nowait(), log.read_text() if log.exists() else ""

    def test_a_deploy_that_did_not_restart_is_never_counted_deployed(self):
        # harnest#444: deploy.sh pulls, then refuses to restart for a running job; the old
        # process is healthy and the checkout is at develop, but the server runs the old code
        lp, srv, ev, said = self.false_failure(
            ["develop @ def5678", "develop @ def5678"],
            ["cuda on lem"],
            out='[deploy] a job is running ("current_job":"x"); waiting up to 5 min\n[deploy] still running; not restarting\n',
            DEPLOY_VERIFY_SECS=1,
        )
        self.assertFalse(ev[2])
        self.assertNotIn("counting it deployed", said)
        self.assertIn("did not restart", said)

    # harnest#501: a server with a job on it is busy, not a failed deploy
    BUSY = {"status": "ok", "workers": [{"current_job": None}, {"current_job": "j1"}]}
    IDLE = {"status": "ok", "workers": [{"current_job": None}, {"current_job": None}]}
    REFUSED = "[deploy] still running; not restarting\n"

    def busy_deploy(self, healths, deploys, **env):
        """_deploy and deployed() until the gate settles: <healths> are what
        /api/health answers in turn (the last one repeats), <deploys> each
        deploy.sh run as (ok, output). The checkout is at develop once
        deploy.sh has run. Returns (loop, srv, deploy.sh runs, parks, log)."""
        lp = mk(**env)
        srv = lp.srv["lem"]
        srv.deployed, srv.develop, srv.waiting = "develop @ abc1234", "def5678", [4]
        lp.hold(srv, "deploy")
        healths, deploys, ran, parks = list(healths), list(deploys), [], []

        def run_deploy(server, say, branch="develop", logs=None):
            ok, out = deploys.pop(0)
            ran.append(ok)
            Path(logs, f".deploy{server.suffix}.out").write_text(out)
            return ok, "develop @ def5678"

        lp.item_pass = lambda srv, *a, **k: parks.append(a) or (0, "")
        with (
            mock.patch.object(loop.deploy, "run_deploy", side_effect=run_deploy),
            mock.patch.object(loop.deploy, "deployed_head", return_value="develop @ def5678"),
            mock.patch.object(loop.deploy, "preflight", return_value="cuda on lem"),
            mock.patch.object(
                loop.deploy, "health_json", side_effect=lambda *a: healths.pop(0) if len(healths) > 1 else healths[0]
            ),
            mock.patch.object(loop, "DEPLOY_BUSY_POLL_SECS", 0.01),
        ):
            for _ in range(10):
                srv.gate.set_state("deploying")
                srv.deploying = True
                lp._deploy(srv)
                lp.deployed(*lp.q.get_nowait()[1:])
                if srv.gate.state != "draining":
                    break
            self.head = lp.running_head(srv)
        return lp, srv, ran, parks, Path(srv.log.path).read_text()

    def test_a_busy_server_is_waited_for_before_deploy_sh_touches_it(self):
        lp, srv, ran, parks, said = self.busy_deploy([self.BUSY, self.BUSY, self.IDLE], [(True, "")])
        self.assertEqual((ran, parks), ([True], []))
        self.assertEqual((srv.gate.state, srv.deployed), ("idle", "develop @ def5678"))
        self.assertEqual(1, said.count("j1"))  # said once a job, not once a poll

    def test_a_refused_restart_is_neither_a_failure_nor_a_deploy(self):
        lp, srv, ran, parks, said = self.busy_deploy([self.IDLE], [(False, self.REFUSED)] * 3 + [(True, "")])
        self.assertEqual((len(ran), parks, srv.gate.fails), (4, [], 0))
        self.assertEqual((srv.gate.state, srv.deployed, self.head), ("idle", "develop @ def5678", "develop @ def5678"))
        self.assertNotIn("failed", said)

    def test_after_a_refused_restart_the_old_head_is_what_runs(self):
        lp = mk()
        srv = lp.srv["lem"]
        srv.deployed, srv.develop = "develop @ abc1234", "def5678"
        lp.hold(srv, "deploy")
        with (
            mock.patch.object(loop.deploy, "deployed_head", return_value="develop @ def5678"),
            mock.patch.object(loop.deploy, "health_json", return_value=self.IDLE),
            mock.patch.object(loop.deploy, "run_deploy", return_value=(False, "develop @ def5678")),
        ):
            (lp.logs / ".deploy.out").write_text(self.REFUSED)
            lp._deploy(srv)
            lp.deployed(*lp.q.get_nowait()[1:])
            self.assertEqual(lp.running_head(srv), "develop @ abc1234")  # not the checkout's
        self.assertEqual((srv.gate.state, srv.deployed), ("draining", "develop @ abc1234"))
        self.assertIn("deploy", srv.holds)

    def test_a_job_past_the_cap_parks_naming_it_and_frees_the_gpu(self):
        lp, srv, ran, parks, said = self.busy_deploy([self.BUSY], [], DEPLOY_BUSY_SECS=0)
        self.assertEqual(ran, [])
        self.assertEqual([p[:2] for p in parks], [("park", "4")])
        self.assertIn("j1", parks[0][2])
        self.assertNotIn("failed", parks[0][2])
        self.assertNotIn("deploy", srv.holds)
        self.assertEqual((srv.gate.state, srv.gate.parked, srv.parked_develop), ("idle", False, ""))
        self.assertEqual(srv.deployed, "develop @ abc1234")

    def test_a_stop_ends_the_wait_without_a_deploy(self):
        lp = mk()
        srv = lp.srv["lem"]
        srv.deployed, srv.stopping, srv.waiting = "develop @ abc1234", True, [4]
        lp.hold(srv, "deploy")
        lp.item_pass = lambda *a, **k: self.fail("parked on a stop")
        with (
            mock.patch.object(loop.deploy, "health_json", return_value=self.BUSY),
            mock.patch.object(loop.deploy, "run_deploy", side_effect=lambda *a: self.fail("deployed on a stop")),
        ):
            lp._deploy(srv)
        lp.deployed(*lp.q.get_nowait()[1:])
        self.assertEqual((srv.gate.state, srv.deploying, srv.deployed), ("idle", False, "develop @ abc1234"))

    def test_a_real_failure_still_takes_two_tries_then_parks(self):
        lp, srv, ran, parks, said = self.busy_deploy([self.IDLE], [(False, "no")] * 2, DEPLOY_VERIFY_SECS=0)
        self.assertEqual((ran, srv.gate.state, srv.gate.fails), ([False], "failed", 1))

    # harnest#502: deploy.sh pulls first and restarts last; a step between them can fail
    def test_a_failure_before_the_restart_is_never_counted_deployed(self):
        for out in (
            "[deploy] on develop at def5678\nnpm error\n",
            "",
            self.RESTARTED + "dw.serve did not exit within 30 s",
        ):
            lp, srv, ev, said = self.false_failure(
                ["develop @ def5678"], ["cuda on lem"], out=out, DEPLOY_VERIFY_SECS=1
            )
            self.assertFalse(ev[2], out)
            self.assertNotIn("counting it deployed", said)

    def test_a_failure_before_the_restart_keeps_the_old_head(self):
        lp, srv, ran, parks, said = self.busy_deploy([self.IDLE], [(False, "npm error")], DEPLOY_VERIFY_SECS=1)
        self.assertEqual((srv.gate.state, srv.deployed, self.head), ("failed", "unknown", "develop @ abc1234"))

    def test_a_server_that_is_down_after_the_failure_keeps_no_old_head(self):
        # what starts next, by hand or by systemd, is the checkout
        lp, srv, ran, parks, said = self.busy_deploy([None], [(False, "npm error")], DEPLOY_VERIFY_SECS=1)
        self.assertEqual((srv.gate.state, self.head), ("failed", "develop @ def5678"))

    def test_a_restart_that_was_reached_clears_the_old_head(self):
        out = self.RESTARTED + "no healthy answer within 120 s"
        lp, srv, ran, parks, said = self.busy_deploy(
            [self.IDLE], [(False, self.REFUSED), (False, out)], DEPLOY_VERIFY_SECS=0
        )
        self.assertEqual((srv.gate.state, self.head), ("failed", "develop @ def5678"))

    def test_an_old_process_is_not_healthy_at_develop_after_a_refused_restart(self):
        # the retry fails outright: the old process still answers, over a checkout at develop
        lp, srv, ran, parks, said = self.busy_deploy(
            [self.IDLE], [(False, self.REFUSED), (False, "checkout is dirty")], DEPLOY_VERIFY_SECS=1
        )
        self.assertEqual((srv.gate.state, srv.deployed), ("failed", "unknown"))
        self.assertNotIn("counting it deployed", said)

    def test_a_false_failure_on_a_healthy_server_at_develop_counts_as_deployed(self):
        lp, srv, ev, said = self.false_failure(
            ["develop @ def5678", "develop @ def5678"], ["cuda on lem"], DEPLOY_VERIFY_SECS=1
        )
        self.assertTrue(ev[2])
        self.assertEqual(ev[3], "develop @ def5678")
        self.assertIn("deploy.sh reported failure but lem is healthy at def5678: counting it deployed", said)
        lp.hold(srv, "deploy")
        srv.gate.set_state("deploying")
        srv.waiting = [4]
        lp.item_pass = lambda *a, **k: self.fail("parked after a false failure")
        lp.deployed(*ev[1:])
        self.assertNotIn("deploy", srv.holds)
        self.assertEqual(srv.gate.state, "idle")
        self.assertEqual(srv.deployed, "develop @ def5678")

    def test_a_false_failure_waits_for_the_server_to_come_back(self):
        down = loop.deploy.PreflightError("no dw server answering")
        _, _, ev, _ = self.false_failure(
            ["unknown", "unknown", "develop @ def5678"], [down, "cuda on lem"], DEPLOY_VERIFY_SECS=5
        )
        self.assertTrue(ev[2])

    def test_a_failure_with_the_server_down_stays_a_failure(self):
        down = loop.deploy.PreflightError("no dw server answering")
        _, _, ev, said = self.false_failure(["develop @ def5678"], [down], DEPLOY_VERIFY_SECS=1)
        self.assertFalse(ev[2])
        self.assertNotIn("counting it deployed", said)

    def test_a_failure_at_another_head_stays_a_failure(self):
        _, _, ev, _ = self.false_failure(["develop @ abc1234"], ["cuda on lem"], DEPLOY_VERIFY_SECS=1)
        self.assertFalse(ev[2])

    def test_no_verify_window_keeps_the_failure(self):
        _, _, ev, _ = self.false_failure(["develop @ def5678"], ["cuda on lem"], DEPLOY_VERIFY_SECS=0)
        self.assertFalse(ev[2])

    def test_the_hk_head_is_not_adopted_while_the_deploy_failed(self):
        lp = mk()
        srv = self.failing(lp)
        lp.apply_hk(hk(lp, deployed="develop @ def5678", gen=srv.deploy_gen))
        self.assertEqual(srv.deployed, "unknown")

    def test_parked_stays_held_until_a_preflight_passes(self):
        lp = mk()
        srv = self.failing(lp)
        srv.gate.set_state("deploying")
        lp.deployed(srv, False, "develop @ def5678", 3)  # the second failure parks
        self.assertTrue(srv.gate.parked)
        self.assertIn("deploy", srv.holds)
        lp.apply_hk(hk(lp, deployed="develop @ def5678", gen=srv.deploy_gen, preflight="no dw server answering"))
        self.assertIn("deploy", srv.holds)
        self.assertEqual(srv.deployed, "unknown")
        self.assertTrue(lp.quiet())  # parked: nothing comes by itself
        lp.apply_hk(hk(lp, deployed="develop @ def5678", gen=srv.deploy_gen, preflight=""))
        self.assertNotIn("deploy", srv.holds)
        self.assertEqual(srv.gate.state, "idle")
        self.assertEqual(srv.deployed, "develop @ def5678")
        lp.sched.offer([Item("tester:closures", None, "lem")])
        self.assertEqual(len(lp.sched.next_dispatches()), 1)

    def test_a_parked_server_is_preflighted_by_housekeeping(self):
        lp = mk()
        srv = self.failing(lp)
        srv.gate.set_state("deploying")
        lp.deployed(srv, False, "develop @ def5678", 3)
        lp.item_pass = lambda *a, **k: (0, "")
        with (
            mock.patch.object(loop.board, "query", return_value=""),
            mock.patch.object(loop.deploy, "deployed_head", return_value="develop @ def5678"),
            mock.patch.object(loop.deploy, "preflight", side_effect=loop.deploy.PreflightError("down")),
        ):
            res = lp.housekeeping()
        self.assertEqual(res["servers"]["lem"]["preflight"], "down")


def hk(lp, deployed=None, gen=0, preflight=None, freeze=None):
    r = {"frozen": None, "freeze": freeze, "closures": None, "gen": gen, "deployed": deployed}
    if preflight is not None:
        r["preflight"] = preflight
    return {"servers": {"lem": r}, "curator": None}


class PushMainTest(unittest.TestCase):
    """R18: housekeeping pushes the loop checkout's main to GitHub, when LOOP_PUSH_MAIN is 1
    (scripts/loop.zsh sets it; off by default, so tests and one-off runs stay offline)."""

    def run_hk(self, **env):
        lp = mk(**env)
        lp.item_pass = lambda *a, **k: (0, "")
        calls = []
        with (
            mock.patch.object(loop.board, "query", return_value=""),
            mock.patch.object(loop.deploy, "deployed_head", return_value="develop @ def5678"),
            mock.patch.object(loop.sync, "push_main", side_effect=lambda *a, **k: calls.append(a) or "current"),
        ):
            lp.housekeeping()
        return lp, calls

    def test_on_it_pushes_from_the_loops_checkout(self):
        lp, calls = self.run_hk(LOOP_PUSH_MAIN=1)
        self.assertEqual(1, len(calls))
        self.assertEqual(str(loop.REPO), str(calls[0][0]))

    def test_a_push_that_raises_does_not_fail_housekeeping(self):
        lp = mk(LOOP_PUSH_MAIN=1)
        lp.item_pass = lambda *a, **k: (0, "")
        with (
            mock.patch.object(loop.board, "query", return_value=""),
            mock.patch.object(loop.deploy, "deployed_head", return_value="develop @ def5678"),
            mock.patch.object(loop.sync, "push_main", side_effect=OSError("disk full")),
        ):
            res = lp.housekeeping()
        self.assertIn("lem", res["servers"])
        self.assertIn("sync raised", Path(lp.srv["lem"].log.path).read_text())

    def test_off_by_default(self):
        lp, calls = self.run_hk()
        self.assertEqual([], calls)


class AnswerTriggersDeployTest(unittest.TestCase):
    def test_an_answer_waits_for_a_deploy_like_a_verify(self):
        lp = mk()
        srv = lp.srv["lem"]
        srv.deployed = "unknown"  # cannot tell: deploying is the safe side
        lp.items = [Item("tester:answer", 4, "lem")]
        started = []
        lp._deploy = started.append
        lp.deploy_check()
        self.assertEqual(srv.waiting, [4])
        self.assertIn("deploy", srv.holds)
        self.assertEqual([i.queue for i in lp.offer()], [])


class FakeRunner:
    def __init__(self):
        self.started = []

    def start(self, item, server, slot, env):
        self.started.append((item.queue, env["PLUGIN_TREE"]))
        return mock.MagicMock(stdout=[], wait=lambda: 0, returncode=0)


class PluginTreeTest(unittest.TestCase):
    def launch(self, lp, item, refresh):
        lp.runner = FakeRunner()
        lp._wait = lambda rec: None
        calls = []

        def fake(src, tree, branch="develop", timeout=None):
            calls.append(tree)
            return refresh(tree)

        with (
            mock.patch.object(loop, "refresh_plugin_tree", fake),
            mock.patch.object(loop.suite_tree, "make", return_value=mock.MagicMock(path="/t", base="b")),
        ):
            lp.sched.offer([item])
            for it, server in lp.sched.next_dispatches():
                lp.launch(it, server)
        return calls

    def test_free_tester_kinds_use_their_own_tree(self):
        lp = mk()
        calls = self.launch(lp, Item("tester:spec", 4, "lem"), lambda t: "abc")
        self.assertEqual(calls, [lp.srv["lem"].plugin_tree + "-free"])
        self.assertEqual(lp.runner.started, [("tester:spec", lp.srv["lem"].plugin_tree + "-free")])

    def test_a_verify_beside_a_running_spec_still_refreshes(self):
        lp = mk()
        self.launch(lp, Item("tester:spec", 4, "lem"), lambda t: "abc")
        calls = self.launch(lp, Item("tester:verify", 5, "lem"), lambda t: "def")
        self.assertEqual(calls, [lp.srv["lem"].plugin_tree])
        self.assertEqual(lp.runner.started, [("tester:verify", lp.srv["lem"].plugin_tree)])

    def test_a_parents_spec_and_its_stages_verify_are_separate_items(self):
        # the spec item runs only the spec; the
        # stage's verify is its own item, on the gpu slot, with its own argv
        from harness import board

        rows = board.parse("40\ttester:spec\t-\tneeds spec\t-\n41\ttester:verify\t40\thanded off\t-\n")
        items = board.items({"lem": rows})
        self.assertEqual([(i.queue, i.issue) for i in items], [("tester:spec", 40), ("tester:verify", 41)])
        lp = mk()
        lp.runner = FakeRunner()
        lp._wait = lambda rec: None
        argvs = []
        real = loop.Runner()
        with (
            mock.patch.object(loop, "refresh_plugin_tree", return_value="abc"),
            mock.patch.object(loop.suite_tree, "make", return_value=mock.MagicMock(path="/t", base="b")),
        ):
            lp.sched.offer(items)
            for it, server in lp.sched.next_dispatches():
                argvs.append(real.argv(it)[2:])
                lp.launch(it, server)
        self.assertEqual(
            sorted(argvs),
            [["harness.passes.tester", q, n] for q, n in (("tester:spec", "40"), ("tester:verify", "41"))],
        )
        self.assertEqual(
            sorted(lp.runner.started),
            [("tester:spec", lp.srv["lem"].plugin_tree + "-free"), ("tester:verify", lp.srv["lem"].plugin_tree)],
        )
        self.assertFalse(lp.sched.gpu_idle("lem"))  # the verify holds gpu:lem

    def test_a_failed_refresh_defers_the_verify(self):
        lp = mk()
        calls = self.launch(lp, Item("tester:verify", 5, "lem"), lambda t: None)
        self.assertEqual(len(calls), 1)
        self.assertEqual(lp.runner.started, [])
        self.assertEqual(lp.running, {})
        self.assertTrue(lp.sched.gpu_idle("lem"))
        self.assertNotIn(("tester:verify", 5), lp.last_finish)  # offered again at the next wake
        self.assertIn("could not refresh", Path(lp.srv["lem"].log.path).read_text())
        calls = self.launch(lp, Item("tester:verify", 5, "lem"), lambda t: "def")
        self.assertEqual(lp.runner.started, [("tester:verify", lp.srv["lem"].plugin_tree)])


class ClaimMoveTest(unittest.TestCase):
    """A GPU item whose claim holder isn't driven (classify.jq's claim post-filter):
    the driver moves the claim before the session starts, and says so."""

    def setUp(self):
        from harness.board import Row

        self.lp = mk(("lem", "mini-ai"))
        self.lp.srv["lem"].active = False  # lem is out of the loop (a bench)
        self.lp.rows = {"mini-ai": [Row(8, "tester:verify", None, "claim moves here", "lem", "shared")]}
        self.lp.runner = FakeRunner()
        self.lp._wait = lambda rec: None

    def launch(self, item, moved):
        with (
            mock.patch.object(loop, "refresh_plugin_tree", return_value="abc"),
            mock.patch.object(loop.suite_tree, "make", return_value=mock.MagicMock(path="/t", base="b")),
            mock.patch.object(loop.tickets, "move_claim", return_value=moved) as mv,
        ):
            ok = self.lp.launch(item, item.server)
        return ok, mv

    def test_the_claim_moves_as_the_session_starts(self):
        ok, mv = self.launch(Item("tester:verify", 8, "mini-ai"), "")
        self.assertTrue(ok)
        mv.assert_called_once_with(mock.ANY, 8, "lem", "mini-ai", "shared")
        self.assertEqual([q for q, _ in self.lp.runner.started], ["tester:verify"])
        self.assertIn(
            "#8 (tester:verify): claim moved target:lem -> target:mini-ai",
            Path(self.lp.srv["mini-ai"].log.path).read_text(),
        )
        self.assertEqual(self.lp.env_for(self.lp.srv["mini-ai"])["HARNEST_DRIVEN"], "mini-ai")

    def test_a_failed_relabel_holds_the_session(self):
        ok, _ = self.launch(Item("tester:verify", 8, "mini-ai"), None)
        self.assertFalse(ok)
        self.assertEqual(self.lp.runner.started, [])
        self.assertTrue(self.lp.sched.gpu_idle("mini-ai"))
        self.assertIn("could not move #8's claim", Path(self.lp.srv["mini-ai"].log.path).read_text())

    def test_its_holder_runs_it_unmoved(self):
        from harness.board import Row

        self.lp.rows = {"mini-ai": [Row(9, "tester:verify", None, "handed off", "mini-ai", "shared")]}
        ok, mv = self.launch(Item("tester:verify", 9, "mini-ai"), "")
        self.assertTrue(ok)
        mv.assert_not_called()


def fake_code_tree(source_dir, slot, branch="develop", timeout=None, say=print):
    return loop.code_tree.CodeTree(f"{source_dir}-code-{slot}", branch, "base-" + slot)


class CodeTreeLaunchTest(unittest.TestCase):
    """A code item works in its own worktree of SOURCE_DIR (R17 1b): made, with the
    ratchet's tools, under the driver's git lock before it starts; removed when it ends."""

    def setUp(self):
        self.lp = mk(LOOP_CODE_SLOTS=2)
        self.envs, self.held = [], []
        self.start_error = None

        def start(item, server, slot, env):
            if self.start_error:
                raise self.start_error
            self.envs.append(env)
            return mock.MagicMock(stdout=[], wait=lambda: 0, returncode=0)

        self.lp.runner = mock.MagicMock(start=start)
        self.lp._wait = lambda rec: None
        self.src = self.lp.srv["lem"].source_dir

    def make(self, *a, **kw):
        self.held.append(("make", self.lp.git_mx.locked()))
        return fake_code_tree(*a, **kw)

    def tools(self, co, log, **kw):
        self.held.append(("tools", co, self.lp.git_mx.locked()))

    def launch(self, item, make=None):
        with (
            mock.patch.object(loop, "refresh_plugin_tree", return_value="abc"),
            mock.patch.object(loop.code_tree, "make", side_effect=make or self.make),
            mock.patch.object(loop.code_tree, "remove") as rm,
            mock.patch.object(loop, "ensure_arch_tools", side_effect=self.tools),
            mock.patch.object(self.lp, "follow_develop"),
        ):
            self.lp.sched.offer([item])
            ok = [self.lp.launch(it, server) for it, server in self.lp.sched.next_dispatches()]
        return ok, rm

    def test_a_code_item_caps_pytest_workers_to_its_share_of_the_cores(self):
        # dw's pytest.ini runs -n auto: every code slot's pytest at one worker per core
        # oversubscribed the Mac (load 80 on 12 cores at 4 slots)
        self.lp.code_slots = 4
        with mock.patch.object(loop.os, "cpu_count", return_value=12), mock.patch.dict(os.environ):
            os.environ.pop("PYTEST_XDIST_AUTO_NUM_WORKERS", None)
            self.launch(Item("implementer:fix", 5, "lem"))
        self.assertEqual(self.envs[0]["PYTEST_XDIST_AUTO_NUM_WORKERS"], "3")

    def test_a_pytest_worker_count_set_by_don_wins(self):
        with mock.patch.dict(os.environ, {"PYTEST_XDIST_AUTO_NUM_WORKERS": "7"}):
            self.launch(Item("implementer:fix", 5, "lem"))
        self.assertEqual(self.envs[0]["PYTEST_XDIST_AUTO_NUM_WORKERS"], "7")

    def test_a_fix_gets_its_tree_and_base(self):
        ok, rm = self.launch(Item("implementer:fix", 5, "lem"))
        self.assertEqual(ok, [True])
        env = self.envs[0]
        self.assertEqual(env["HARNEST_CODE_TREE"], f"{self.src}-code-s1")
        self.assertEqual(env["HARNEST_BASE_COMMIT"], "base-s1")
        self.assertEqual(self.held, [("make", True), ("tools", self.src, True)])
        rec = self.lp.running["s1"]
        self.assertEqual(rec.code_tree.path, f"{self.src}-code-s1")
        rm.assert_not_called()
        with mock.patch.object(loop.code_tree, "remove") as rm:
            self.lp.ended(rec)
        rm.assert_called_once_with(self.src, rec.code_tree)

    def test_a_fix_reaches_its_verify_server_not_its_slot(self):
        # spec section 0: DW_TARGET (the claim) and DW_URL (the repro) name the verify server
        lp = self.lp = mk(servers=("lem", "mini-ai"), LOOP_CODE_SLOTS=2)
        lp.runner = mock.MagicMock(start=lambda item, server, slot, env: self.envs.append(env) or mock.MagicMock())
        lp._wait = lambda rec: None
        lp.srv["lem"].url, lp.srv["lem"].deployed, lp.srv["lem"].frozen = "http://lem-url/mcp", "abc123", "0"
        ok, _ = self.launch(Item("implementer:fix", 5, "lem", ("mini-ai",)))
        self.assertEqual(ok, [True])
        env = self.envs[0]
        self.assertEqual((env["DW_TARGET"], env["DW_URL"]), ("lem", "http://lem-url/mcp"))
        self.assertEqual((env["DEPLOYED_HEAD"], env["HARNEST_DW_FROZEN"]), ("abc123", "0"))
        rec = self.lp.running["s1"]
        self.assertEqual((rec.server, rec.sfx), ("mini-ai", ""))  # mini-ai's slot; lem's stream names

    def test_a_verify_server_not_driven_comes_from_the_profile(self):
        lp = self.lp = mk(servers=("mini-ai",), LOOP_CODE_SLOTS=2)
        lp.runner = mock.MagicMock(start=lambda item, server, slot, env: self.envs.append(env) or mock.MagicMock())
        lp._wait = lambda rec: None
        os.environ["HARNEST_DW_FROZEN"] = "1"
        try:
            ok, _ = self.launch(Item("lead:build", 5, "lem", ("mini-ai",)))
        finally:
            os.environ.pop("HARNEST_DW_FROZEN")
        self.assertEqual(ok, [True])
        env = self.envs[0]
        want = loop.resolve_url(lp.profile.server("lem"), "")
        self.assertEqual((env["DW_TARGET"], env["DW_URL"], env["DEPLOYED_HEAD"]), ("lem", want, "unknown"))
        self.assertNotIn("HARNEST_DW_FROZEN", env)

    def test_design_and_a_fix_in_its_own_slot_keep_the_slots_env(self):
        lp = self.lp = mk(servers=("lem", "mini-ai"), LOOP_CODE_SLOTS=2)
        lp.runner = mock.MagicMock(start=lambda item, server, slot, env: self.envs.append(env) or mock.MagicMock())
        lp._wait = lambda rec: None
        lp.srv["mini-ai"].url = "http://mini-url/mcp"
        ok, _ = self.launch(Item("lead:design", 5, "lem", ("mini-ai",)))
        ok2, _ = self.launch(Item("implementer:fix", 6, "mini-ai", ("mini-ai", "lem")))
        self.assertEqual(ok + ok2, [True, True])
        self.assertEqual([(e["DW_TARGET"], e["DW_URL"]) for e in self.envs], [("mini-ai", "http://mini-url/mcp")] * 2)

    def test_a_server_free_review_or_design_runs_its_shared_pass_on_any_slot(self):
        # spec section 0: the bash passes skip an unclaimed review or design off lem while
        # lem's loop runs (shared_passes_here); placed on mini-ai's slot it must still run
        queues = ("lead:design", "lead:decompose", "reviewer:arch", "reviewer:docs", "reviewer:ui", "implementer:fix")
        with mock.patch.dict(os.environ, {"SHARED_PASSES": "0"}):
            for i, q in enumerate(queues):
                lp = self.lp = mk(servers=("lem", "mini-ai"), LOOP_CODE_SLOTS=2)
                lp.runner = mock.MagicMock(
                    start=lambda item, server, slot, env: self.envs.append(env) or mock.MagicMock()
                )
                lp._wait = lambda rec: None
                ok, _ = self.launch(Item(q, 10 + i, "lem", ("mini-ai",)))
                self.assertEqual(ok, [True], q)
        self.assertEqual([e.get("SHARED_PASSES") for e in self.envs], ["1"] * 5 + ["0"])

    def test_a_non_code_item_gets_none(self):
        os.environ["HARNEST_CODE_TREE"] = "/stale"
        try:
            ok, _ = self.launch(Item("tester:spec", 5, "lem"))
        finally:
            os.environ.pop("HARNEST_CODE_TREE")
        self.assertEqual(ok, [True])
        self.assertNotIn("HARNEST_CODE_TREE", self.envs[0])
        self.assertNotIn("HARNEST_BASE_COMMIT", self.envs[0])
        self.assertIsNone(self.lp.running["s1"].code_tree)
        self.assertEqual(self.held, [])

    def test_no_tree_no_start(self):
        def fail(*a, **kw):
            raise RuntimeError("worktree add failed")

        ok, _ = self.launch(Item("implementer:fix", 5, "lem"), make=fail)
        self.assertEqual(ok, [False])
        self.assertEqual(self.envs, [])
        self.assertIn(("implementer:fix", 5), self.lp.last_finish)
        self.assertFalse(self.lp.git_mx.locked())
        self.assertIn("no code tree for implementer:#5", Path(self.lp.srv["lem"].log.path).read_text())

    def test_a_failed_start_removes_the_tree(self):
        self.start_error = OSError("no exec")
        ok, rm = self.launch(Item("lead:closeout", 9, "lem"))
        self.assertEqual(ok, [False])
        rm.assert_called_once()
        self.assertEqual(rm.call_args[0][1].path, f"{self.src}-code-s1")

    def test_any_failure_before_the_start_removes_the_tree(self):
        self.start_error = ValueError("not an OSError")
        with self.assertRaises(ValueError):
            self.launch(Item("implementer:fix", 5, "lem"))
        self.assertFalse(self.lp.git_mx.locked())
        with (
            mock.patch.object(loop.code_tree, "make", side_effect=fake_code_tree),
            mock.patch.object(loop.code_tree, "remove") as rm,
            mock.patch.object(loop, "ensure_arch_tools"),
            mock.patch.object(self.lp, "follow_develop"),
        ):
            self.lp.runner = mock.MagicMock(start=mock.MagicMock(side_effect=ValueError("boom")))
            with self.assertRaises(ValueError):
                self.lp.launch(Item("implementer:fix", 6, "lem"), "lem")
        rm.assert_called_once()
        self.assertEqual(rm.call_args[0][1].path, f"{self.src}-code-s1")


class LeadTreeLaunchTest(unittest.TestCase):
    """Design and decompose share one lead pool (LOOP_LEAD_SLOTS) whatever server they are
    placed on: each item reads its slot's own tree, <LEAD_TREE>-s<N> of the code checkout,
    reset to origin/develop under the git lock before it starts, kept when it ends."""

    def setUp(self):
        self.lp = mk(servers=("lem", "mini-ai"), LOOP_LEAD_SLOTS=2, LOOP_FREE_SLOTS=6)
        self.envs, self.refreshed = [], []
        self.lp.runner = mock.MagicMock(start=lambda item, server, slot, env: self.envs.append(env) or mock.MagicMock())
        self.lp._wait = lambda rec: None

    def refresh(self, src, tree, branch="develop", timeout=None):
        self.refreshed.append((src, tree, self.lp.git_mx.locked()))
        return "abc"

    def launch(self, items, refresh=None):
        with mock.patch.object(loop, "refresh_plugin_tree", side_effect=refresh or self.refresh):
            self.lp.sched.offer(items)
            return [self.lp.launch(it, server) for it, server in self.lp.sched.next_dispatches()]

    def test_two_designs_get_a_tree_each_and_a_third_waits(self):
        both = ("lem", "mini-ai")
        items = [Item("lead:design", n, None, both) for n in (5, 6, 7)]
        self.assertEqual(self.launch(items), [True, True])
        base = self.lp.lead_tree
        trees = [base + "-s1", base + "-s2"]
        self.assertEqual([e["HARNEST_LEAD_TREE"] for e in self.envs], trees)
        self.assertEqual([e["SOURCE_DIR"] for e in self.envs], [self.lp.code_src] * 2)
        self.assertEqual(self.refreshed, [(self.lp.code_src, t, True) for t in trees])
        self.assertEqual(len(self.lp.sched.pool.busy()["leadtree"]), 2)
        # the first ends: its tree is kept and the next item gets that slot's
        first = next(r for r in self.lp.running.values() if r.item.issue == 5)
        self.lp.ended(first)
        self.assertEqual(self.launch(items[2:]), [True])
        self.assertEqual(self.envs[-1]["HARNEST_LEAD_TREE"], base + "-s1")

    def test_no_refresh_no_start(self):
        ok = self.launch([Item("lead:decompose", 5, "lem")], refresh=lambda *a, **kw: None)
        self.assertEqual(ok, [False])
        self.assertEqual(self.envs, [])
        self.assertNotIn("leadtree", self.lp.sched.pool.busy())
        self.assertIn("could not refresh a lead tree", Path(self.lp.srv["lem"].log.path).read_text())

    def test_other_items_get_no_lead_tree(self):
        with mock.patch.dict(os.environ, {"HARNEST_LEAD_TREE": "/stale"}):
            self.assertEqual(self.launch([Item("reviewer:docs", 5, None, ("lem",))]), [True])
        self.assertNotIn("HARNEST_LEAD_TREE", self.envs[0])
        self.assertIsNone(next(iter(self.lp.running.values())).lead_tree)
        self.assertFalse(any(t.startswith(self.lp.lead_tree) for _, t, _ in self.refreshed))


GENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


def g(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True, env=GENV).stdout.strip()


class GitWorld(unittest.TestCase):
    """A bare origin with develop, SOURCE_DIR cloned from it, and a seed clone that pushes."""

    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        g("init", "-q", "--bare", "-b", "develop", str(self.t / "origin.git"))
        g("clone", "-q", str(self.t / "origin.git"), str(self.t / "seed"))
        g("-C", str(self.t / "seed"), "checkout", "-q", "-b", "develop")
        (self.t / "seed" / "pyproject.toml").write_text("a\n")
        g("-C", str(self.t / "seed"), "add", "-A")
        g("-C", str(self.t / "seed"), "commit", "-qm", "seed")
        g("-C", str(self.t / "seed"), "push", "-q", "origin", "develop")
        self.src = str(self.t / "src")
        g("clone", "-q", "-b", "develop", str(self.t / "origin.git"), self.src)
        self.lp = mk(LOOP_CODE_SLOTS=2)
        self.srv = self.lp.srv["lem"]
        self.srv.source_dir = self.lp.code_src = self.src
        self.lp.runner = mock.MagicMock(start=lambda *a: mock.MagicMock(stdout=[], wait=lambda: 0, returncode=0))
        self.lp._wait = lambda rec: None

    def tearDown(self):
        for p in self.t.glob("src-code-*"):
            loop.code_tree.remove(self.src, str(p))

    def push(self, text):
        (self.t / "seed" / "pyproject.toml").write_text(text)
        g("-C", str(self.t / "seed"), "commit", "-qam", text)
        g("-C", str(self.t / "seed"), "push", "-q", "origin", "develop")
        return g("-C", str(self.t / "seed"), "rev-parse", "HEAD")

    def launch(self, n):
        with mock.patch.object(loop, "ensure_arch_tools"):
            self.lp.sched.offer([Item("implementer:fix", n, "lem")])
            return [self.lp.launch(it, server) for it, server in self.lp.sched.next_dispatches()]

    def log(self):
        return Path(self.srv.log.path).read_text()


class SourceFollowsDevelopTest(GitWorld):
    """SOURCE_DIR is nobody's work tree now (R17 1b): each code launch moves it, detached, to
    the develop its code tree starts from, so the ratchet's tools install from develop's
    pyproject.toml; a dirty SOURCE_DIR is left alone."""

    def test_a_launch_moves_source_dir_to_the_new_develop(self):
        new = self.push("b\n")
        self.assertEqual(self.launch(5), [True])
        self.assertEqual(g("-C", self.src, "rev-parse", "HEAD"), new)
        self.assertEqual(subprocess.run(["git", "-C", self.src, "symbolic-ref", "-q", "HEAD"]).returncode, 1)

    def test_a_dirty_source_dir_is_left_alone(self):
        old = g("-C", self.src, "rev-parse", "HEAD")
        Path(self.src, "pyproject.toml").write_text("mine\n")
        self.push("b\n")
        self.assertEqual(self.launch(5), [True])
        self.assertEqual(g("-C", self.src, "rev-parse", "HEAD"), old)
        self.assertEqual(Path(self.src, "pyproject.toml").read_text(), "mine\n")
        self.assertIn("SOURCE_DIR " + self.src + " has local changes", self.log())

    def test_a_dirty_source_dir_warns_once_per_change(self):
        base = g("-C", self.src, "rev-parse", "HEAD")
        warn = "has local changes"
        Path(self.src, "pyproject.toml").write_text("mine\n")
        for _ in range(3):
            self.lp.follow_develop(self.srv, base)
        self.assertEqual(self.log().count(warn), 1)
        g("-C", self.src, "checkout", "-q", "--", "pyproject.toml")
        self.lp.follow_develop(self.srv, base)  # clean again: moved, no warning
        self.assertEqual(self.log().count(warn), 1)
        Path(self.src, "pyproject.toml").write_text("mine again\n")
        self.lp.follow_develop(self.srv, base)
        self.assertEqual(self.log().count(warn), 2)


def rejected_stream(n):
    line = {
        "type": "user",
        "message": {
            "content": [{"type": "tool_result", "content": " ! [rejected] HEAD -> develop (non-fast-forward)"}]
        },
    }
    return "".join(json.dumps(line) + "\n" for _ in range(n))


class LandingTest(GitWorld):
    """A code session's refused pushes are counted from its raw stream; one that stopped after
    three refusals without landing holds its issue until origin/develop moves; what landed
    reaches state.json (R17 1b)."""

    def end(self, issue, refused, commit=None, locked=False):
        item = Item("implementer:fix", issue, "lem")
        self.lp.sched.offer([item])
        (disp,) = self.lp.sched.next_dispatches()
        self.assertTrue(self.launch_item(disp[0]))
        rec = next(iter(self.lp.running.values()))
        stream = self.lp.logs / f"implementer.item.{rec.slot}.jsonl"
        stream.write_text(rejected_stream(refused) + '{"type": "user", "mess')
        if commit:
            g("-C", self.src, "fetch", "-q", "origin", "develop")
            self.push(commit)
            g("-C", self.src, "fetch", "-q", "origin", "develop")
        rec.proc = mock.MagicMock(returncode=0)
        if locked:  # housekeeping holds git_mx: ended() must not need it
            self.lp.git_mx = mock.MagicMock(__enter__=mock.Mock(side_effect=AssertionError("git_mx taken")))
        self.lp.ended(rec)
        return item

    def launch_item(self, item):
        with mock.patch.object(loop, "ensure_arch_tools"):
            return self.lp.launch(item, "lem")

    def state(self):
        self.lp.state.write()
        return json.loads((self.lp.logs / "state.json").read_text())

    def hk(self, sha=None):
        """What one housekeeping pass does for develop: read it (a spy on the git call) and apply it."""
        res = {"servers": {"lem": {"develop": sha if sha is not None else self.lp.read_develop(self.lp.srv["lem"])}}}
        self.lp.apply_develop(res)

    def test_held_until_develop_moves(self):
        item = self.end(5, 3)
        self.assertEqual([h["issue"] for h in self.state()["held"]], [5])
        self.lp.last_finish.clear()
        with mock.patch.object(loop, "git", side_effect=AssertionError("git on the dispatch path")):
            self.assertFalse(self.lp.offerable(item))
        self.hk()  # the first read after the hold is its base
        self.assertFalse(self.lp.offerable(item))
        self.push("moved\n")
        self.assertFalse(self.lp.offerable(item))  # nothing read yet: still held
        self.hk()
        self.assertTrue(self.lp.offerable(item))
        self.assertEqual(self.state()["held"], [])

    def test_is_held_never_runs_git(self):
        item = self.end(5, 3)
        self.lp.last_finish.clear()
        with mock.patch.object(loop, "git", side_effect=AssertionError("git")) as m:
            for _ in range(3):
                self.assertTrue(self.lp.is_held(item))
        m.assert_not_called()

    def test_hold_survives_an_unreadable_sha(self):
        item = self.end(5, 3)  # no sha was read at session end: the hold has no base yet
        self.lp.last_finish.clear()
        self.hk("")  # a failed fetch
        self.assertTrue(self.lp.is_held(item))
        self.hk()
        self.assertTrue(self.lp.is_held(item))  # the first sha read is the base
        self.hk()
        self.assertTrue(self.lp.is_held(item))
        self.push("moved\n")
        self.hk()
        self.assertFalse(self.lp.is_held(item))

    def test_housekeeping_reads_develop_only_for_a_held_server(self):
        self.assertEqual(self.lp.held_servers(), set())
        self.end(5, 3)
        self.assertEqual(self.lp.held_servers(), {"lem"})

    def test_two_refusals_do_not_hold(self):
        item = self.end(5, 2)
        self.lp.last_finish.clear()
        self.assertTrue(self.lp.offerable(item))

    def test_landing_reaches_state_json(self):
        self.end(5, 1, commit="fix #5 landed\n")
        (rec,) = self.state()["landings"]
        self.assertEqual((rec["issue"], rec["server"], rec["refused"]), (5, "lem", 1))
        self.assertEqual(rec["commits"], ["fix #5 landed\n".strip()])
        self.assertEqual(self.state()["held"], [])

    def test_a_session_that_pushed_nothing_records_no_landing(self):
        """Triage, a skip, a park, "held by another loop": no commit and no refusal, no landing."""
        self.end(5, 0)
        self.assertEqual(self.state()["landings"], [])

    def test_a_refused_session_that_landed_nothing_is_recorded(self):
        self.end(5, 1)
        (rec,) = self.state()["landings"]
        self.assertEqual((rec["refused"], rec["commits"]), (1, []))

    def test_record_landing_takes_no_git_lock(self):
        """Reading refs needs no lock: ended() on the main thread never waits on housekeeping's fetch."""
        self.end(5, 0, commit="fix #5 landed\n", locked=True)
        (rec,) = self.state()["landings"]
        self.assertEqual(rec["commits"], ["fix #5 landed"])

    def test_three_refusals_but_a_landed_commit_is_no_hold(self):
        self.end(5, 3, commit="fix #5 landed\n")
        self.assertEqual(self.state()["held"], [])


class CodeTreeSweepTest(GitWorld):
    """At startup a leftover code tree (a stopped item's, or a slot LOOP_CODE_SLOTS no longer
    has) is removed, registered or not; other worktrees of SOURCE_DIR are not."""

    def test_leftover_code_trees_go(self):
        g("-C", self.src, "worktree", "add", "-q", "--detach", self.src + "-code-s7", "HEAD")
        os.makedirs(self.src + "-code-notes")
        open(self.src + "-code-notes/keep", "w").close()
        os.makedirs(self.src + "-code-s9")  # unregistered: a tree deleted from git's view
        g("-C", self.src, "worktree", "add", "-q", "--detach", self.src + "-plugin", "HEAD")
        self.lp.sweep_code_trees(self.srv)
        self.assertFalse(os.path.exists(self.src + "-code-s7"))
        self.assertFalse(os.path.exists(self.src + "-code-s9"))
        self.assertTrue(os.path.isdir(self.src + "-plugin"))
        self.assertNotIn("-code-", g("-C", self.src, "worktree", "list"))
        self.assertEqual(os.listdir(self.src + "-code-notes"), ["keep"])  # not a slot tree
        self.assertIn("removed the leftover code tree " + self.src + "-code-s7", self.log())


STUB_RATCHET = """import sys
sys.exit({"ready": 1, "active": 0}.get(sys.argv[1], 1))
"""


class ToolInstallBoundTest(unittest.TestCase):
    """The ratchet's tools install on the main thread before a code item starts: every step is
    bounded, and a child the driver tracks, so a signal or kill_children reaches it."""

    def setUp(self):
        self.lp = mk(LOOP_CODE_SLOTS=2)
        self.srv = self.lp.srv["lem"]
        self.co = self.srv.source_dir
        t = Path(tempfile.mkdtemp())
        (t / "ratchet.py").write_text(STUB_RATCHET)
        self.pidf = t / "pid"
        venv = Path(self.co, "venv", "bin")
        venv.mkdir(parents=True)
        (venv / "python").write_text(f"#!/bin/sh\necho $$ > {self.pidf}\nexec sleep 30\n")
        (venv / "python").chmod(0o755)
        self.ratchet = t / "ratchet.py"
        self.lp.runner = mock.MagicMock(start=lambda *a: mock.MagicMock(stdout=[], wait=lambda: 0, returncode=0))
        self.lp._wait = lambda rec: None

    def launch(self, n):
        with (
            mock.patch.object(loop.arch_tools, "ARCH_RATCHET", self.ratchet),
            mock.patch.object(loop.code_tree, "make", side_effect=fake_code_tree),
            mock.patch.object(loop.code_tree, "remove"),
            mock.patch.object(self.lp, "follow_develop"),
        ):
            self.lp.sched.offer([Item("implementer:fix", n, "lem")])
            return [self.lp.launch(it, server) for it, server in self.lp.sched.next_dispatches()]

    def pid(self):
        for _ in range(100):
            if self.pidf.exists() and self.pidf.read_text().strip():
                return int(self.pidf.read_text())
            time.sleep(0.05)
        self.fail("the install never started")

    def dead(self, pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        return False

    def test_a_hung_install_is_killed_and_the_item_starts(self):
        self.lp.install_timeout = 1
        t0 = time.monotonic()
        self.assertEqual(self.launch(5), [True])
        self.assertLess(time.monotonic() - t0, 10)
        self.assertTrue(self.dead(self.pid()))
        self.assertIn("timed out after 1s", Path(self.srv.log.path).read_text())
        self.assertEqual(self.lp._children, set())

    def test_a_signal_during_the_install_kills_it(self):
        self.lp.install_timeout = 60
        got = []
        th = threading.Thread(target=lambda: got.append(self.launch(5)))
        t0 = time.monotonic()
        th.start()
        pid = self.pid()
        self.assertEqual(len(self.lp._children), 1)
        self.lp.on_signal(15, None)
        th.join(20)
        self.assertFalse(th.is_alive())
        self.assertLess(time.monotonic() - t0, 20)
        self.assertTrue(self.dead(pid))
        self.assertEqual(got, [[False]])  # a stopping driver starts nothing
        self.assertEqual(self.lp._children, set())


STUB_RATCHET_ONCE = """import os, sys
seen = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seen-" + sys.argv[1])
if sys.argv[1] == "ready" and not os.path.exists(seen):
    open(seen, "w").close()
    sys.exit(1)
sys.exit(0)
"""


class ArchToolsRunTest(unittest.TestCase):
    """R18 stage 2: with a runner (agent_clone.run at AGENT_USERS=all) every command
    ensure_arch_tools makes in the checkout, and its stamp writes, go through it; only the
    stamp reads stay Don's own."""

    def test_every_command_and_stamp_write_goes_through_run(self):
        t = Path(tempfile.mkdtemp())
        g("init", "-q", "--bare", "-b", "develop", str(t / "origin.git"))
        co = str(t / "co")
        g("clone", "-q", str(t / "origin.git"), co)
        Path(co, "pyproject.toml").write_text("p\n")
        Path(co, "ui").mkdir()
        Path(co, "ui", "package-lock.json").write_text("{}\n")
        g("-C", co, "add", "-A")
        g("-C", co, "commit", "-qm", "seed")
        g("-C", co, "push", "-q", "origin", "HEAD:develop")
        g("-C", co, "fetch", "-q", "origin", "develop")
        (t / "r").mkdir()
        (t / "r" / "ratchet.py").write_text(STUB_RATCHET_ONCE)
        ran = []
        unbounded = []

        def run(argv, cwd=None, timeout=None, environ=None, check=False):
            ran.append(list(map(str, argv)))
            if timeout is None:
                unbounded.append(list(map(str, argv)))
            if "pip" in argv or argv[0] == "npm":
                return subprocess.CompletedProcess(argv, 0, "installed\n", "")
            return subprocess.run(list(map(str, argv)), capture_output=True, text=True)

        log = Log(str(t / "loop.log"))
        no_sub = mock.Mock(
            run=mock.Mock(side_effect=AssertionError("subprocess.run as Don")),
            Popen=mock.Mock(side_effect=AssertionError("Popen as Don")),
            DEVNULL=subprocess.DEVNULL,
            TimeoutExpired=subprocess.TimeoutExpired,
        )
        with (
            mock.patch.object(loop.arch_tools, "ARCH_RATCHET", t / "r" / "ratchet.py"),
            mock.patch.object(loop.arch_tools, "subprocess", no_sub),
        ):
            loop.arch_tools.ensure_arch_tools(co, log, run=run)
        self.assertEqual(unbounded, [])  # every agent command is bounded
        cmds = [" ".join(a).replace(co, "<co>") for a in ran]
        self.assertIn("python3 -m pip install -q -e <co>[dev]", cmds)
        self.assertIn("npm ci --prefix <co>/ui", cmds)
        self.assertTrue(any(c.startswith("sh -c ") and c.endswith("/harnest-arch-deps") for c in cmds), cmds)
        self.assertTrue(any(c.startswith("sh -c ") and c.endswith("/harnest-ui-deps") for c in cmds), cmds)
        gitdir = g("-C", co, "rev-parse", "--absolute-git-dir")
        self.assertEqual(
            Path(gitdir, "harnest-arch-deps").read_text(),
            g("-C", co, "rev-parse", "origin/develop:pyproject.toml") + "\n",
        )
        self.assertEqual(
            Path(gitdir, "harnest-ui-deps").read_text(),
            g("-C", co, "rev-parse", "origin/develop:ui/package-lock.json") + "\n",
        )
        self.assertIn("installed", Path(log.path).read_text())
        # a checkout behind develop installs its own lockfile's tools: they are not develop's
        Path(co, "ui", "package-lock.json").write_text("{2}\n")
        g("-C", co, "commit", "-qam", "newer")
        g("-C", co, "push", "-q", "origin", "HEAD:develop")
        g("-C", co, "checkout", "-q", "--detach", "HEAD~1")
        with mock.patch.object(loop.arch_tools, "ARCH_RATCHET", t / "r" / "ratchet.py"):
            loop.arch_tools.ensure_arch_tools(co, log, run=run, ui=True)
            self.assertIn("the UI's tools in", Path(log.path).read_text())
            g("-C", co, "checkout", "-q", "--detach", "origin/develop")
            before = len(ran)
            loop.arch_tools.ensure_arch_tools(co, log, run=run, ui=True)
        self.assertTrue(any(a[0] == "npm" for a in ran[before:]))  # so once it follows develop, again
        self.assertEqual(
            Path(gitdir, "harnest-ui-deps").read_text(),
            g("-C", co, "rev-parse", "origin/develop:ui/package-lock.json") + "\n",
        )

    def test_argv_and_no_stamp_when_the_tools_are_not_ready(self):
        """The runner sees each probe and install by path (never by cwd); a stamp is written
        only after `ready` passes, and an install that times out (124) warns."""
        t = Path(tempfile.mkdtemp())
        g("init", "-q", "--bare", "-b", "develop", str(t / "origin.git"))
        co = str(t / "co")
        g("clone", "-q", str(t / "origin.git"), co)
        Path(co, "pyproject.toml").write_text("p\n")
        Path(co, "ui").mkdir()
        Path(co, "ui", "package-lock.json").write_text("{}\n")
        g("-C", co, "add", "-A")
        g("-C", co, "commit", "-qm", "seed")
        g("-C", co, "push", "-q", "origin", "HEAD:develop")
        g("-C", co, "fetch", "-q", "origin", "develop")
        (t / "r").mkdir()
        # `ready` never passes; the other probes do
        (t / "r" / "ratchet.py").write_text("import sys\nsys.exit(1 if sys.argv[1] == 'ready' else 0)\n")
        ran = []

        def run(argv, cwd=None, timeout=None, environ=None, check=False):
            ran.append(list(map(str, argv)))
            if "pip" in argv:
                return subprocess.CompletedProcess(argv, 124, "", "timed out")
            if argv[0] == "npm":
                return subprocess.CompletedProcess(argv, 1, "", "boom")
            return subprocess.run(list(map(str, argv)), capture_output=True, text=True)

        log = Log(str(t / "loop.log"))
        with mock.patch.object(loop.arch_tools, "ARCH_RATCHET", t / "r" / "ratchet.py"):
            loop.arch_tools.ensure_arch_tools(co, log, run=run)
        ratchet = str(t / "r" / "ratchet.py")
        self.assertIn(["python3", ratchet, "ready", co], ran)
        self.assertIn(["python3", ratchet, "active", co], ran)
        self.assertIn(["python3", ratchet, "active-ui", co], ran)
        asked = len(ran)
        with mock.patch.object(loop.arch_tools, "ARCH_RATCHET", t / "r" / "off.py"):  # no ratchet is on
            loop.arch_tools.ensure_arch_tools(co, log, run=run)
            self.assertFalse(any(a[0] == "npm" for a in ran[asked:]))
            loop.arch_tools.ensure_arch_tools(co, log, run=run, ui=True)
        self.assertTrue(any(a[0] == "npm" for a in ran[asked:]))
        self.assertIn(["python3", "-m", "pip", "install", "-q", "-e", f"{co}[dev]"], ran)
        self.assertIn(["npm", "ci", "--prefix", os.path.join(co, "ui")], ran)
        self.assertFalse(any(a[:2] == ["sh", "-c"] for a in ran), ran)  # no stamp written
        gitdir = g("-C", co, "rev-parse", "--absolute-git-dir")
        self.assertFalse(Path(gitdir, "harnest-arch-deps").exists())
        self.assertFalse(Path(gitdir, "harnest-ui-deps").exists())
        text = Path(log.path).read_text()
        self.assertIn("timed out after", text)
        self.assertIn("still not ready", text)


class SameRoundTest(unittest.TestCase):
    """One dispatch round never starts two items the busy set keeps apart."""

    def dispatch(self, lp, items, batches=None):
        batches = batches or {}
        started = []

        def start(item, server, slot, env):
            started.append(item.issue)
            return mock.MagicMock(stdout=[], wait=lambda: 0, returncode=0)

        lp.runner = mock.MagicMock(start=start)
        lp._wait = lambda rec: None
        lp.batch_of = lambda item: list(batches.get(item.issue, []))
        lp.items = items
        with (
            mock.patch.object(loop, "refresh_plugin_tree", return_value="abc"),
            mock.patch.object(loop.suite_tree, "make", return_value=mock.MagicMock(path="/t", base="b")),
            mock.patch.object(loop.code_tree, "make", side_effect=fake_code_tree),
            mock.patch.object(loop, "ensure_arch_tools"),
        ):
            n = lp.dispatch()
        self.assertEqual(n, len(started))
        return started

    def test_a_batch_member_waits_for_the_next_round(self):
        lp = mk(LOOP_CODE_SLOTS=2)
        got = self.dispatch(
            lp, [Item("implementer:fix", 11, "lem"), Item("implementer:fix", 12, "lem")], {11: [12], 12: [11]}
        )
        self.assertEqual(got, [11])
        self.assertNotIn(("implementer:fix", 12), lp.last_finish)  # put back, not a failed run
        self.assertEqual(len(lp.sched.pool.busy()["code"]), 1)  # its code unit is free again

    def test_a_build_and_a_sibling_stage_fix_never_start_together(self):
        lp = mk(LOOP_CODE_SLOTS=3)
        got = self.dispatch(
            lp, [Item("lead:build", 31, "lem", parent=30), Item("implementer:fix", 33, "lem", parent=30)]
        )
        self.assertEqual(len(got), 1)
        self.assertEqual(len(lp.sched.pool.busy()["code"]), 1)


def _g(d, *a):
    import subprocess

    return subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True, check=True).stdout.strip()


class ReviewerTreeTest(unittest.TestCase):
    """Each reviewer item reads a tree of its own at origin/develop."""

    def setUp(self):
        d = Path(tempfile.mkdtemp())
        self.origin, self.src = d / "origin.git", d / "src"
        _g(d, "init", "-q", "--bare", str(self.origin))
        _g(d, "clone", "-q", str(self.origin), str(self.src))
        _g(self.src, "config", "user.email", "t@t")
        _g(self.src, "config", "user.name", "t")
        _g(self.src, "checkout", "-q", "-b", "develop")
        self.push("one")
        self.lp = mk(LOOP_FREE_SLOTS=3)  # two reviews at once on one server
        srv = self.lp.srv["lem"]
        srv.source_dir = self.lp.code_src = str(self.src)
        srv.plugin_tree = str(d / "plugin")
        self.lp.runner = FakeRunner()
        self.lp._wait = lambda rec: None

    def push(self, what):
        (self.src / "f").write_text(what)
        _g(self.src, "add", "f")
        _g(self.src, "commit", "-q", "-m", what)
        _g(self.src, "push", "-q", "origin", "develop")
        return _g(self.src, "rev-parse", "HEAD")

    def start(self, item):
        self.lp.sched.offer([item])
        for it, server in self.lp.sched.next_dispatches():
            self.assertTrue(self.lp.launch(it, server))
        return [r for r in self.lp.running.values() if r.item == item][0]

    def test_overlapping_reviews_each_read_their_own_fresh_head(self):
        a = self.start(Item("reviewer:arch", 4, "lem"))
        head2 = self.push("two")
        b = self.start(Item("reviewer:docs", 5, "lem"))
        ta, tb = self.lp.runner.started[0][1], self.lp.runner.started[1][1]
        self.assertNotEqual(ta, tb)
        self.assertEqual((a.own_tree, b.own_tree), (ta, tb))
        self.assertEqual(_g(tb, "rev-parse", "HEAD"), head2)
        self.assertNotEqual(_g(ta, "rev-parse", "HEAD"), head2)  # a's tree is not reset under it
        a.proc.returncode = 0
        self.lp.ended(a)
        self.assertFalse(os.path.exists(ta))  # removed when its item ends
        self.assertEqual(_g(tb, "rev-parse", "HEAD"), head2)
        b.proc.returncode = 0
        self.lp.ended(b)
        self.assertFalse(os.path.exists(tb))
        self.assertNotIn(ta, _g(self.src, "worktree", "list"))

    def test_a_ui_review_gets_the_code_checkouts_ui_tools(self):
        self.lp.srv["lem"].source_dir, self.lp.code_src = str(self.src), "/code"
        env = {}
        self.lp.runner = mock.MagicMock(start=lambda i, s, slot, e: env.update(e) or mock.MagicMock())
        order = mock.MagicMock()
        with (
            mock.patch.object(loop, "ensure_arch_tools", order.tools) as tools,
            mock.patch.object(self.lp, "follow_develop", order.follow),
        ):
            self.start(Item("reviewer:ui", 4, "lem"))
        self.assertEqual([c[0] for c in order.mock_calls], ["follow", "tools"])  # develop's lockfile, then its tools
        self.assertEqual((env["SOURCE_DIR"], tools.call_args[0][0]), ("/code", "/code"))
        self.assertTrue(tools.call_args[1]["ui"])  # with no freeze on, the UI ratchet asks for none
        self.assertTrue(env["PLUGIN_TREE"].endswith("-review-s1"))
        with (
            mock.patch.object(loop, "ensure_arch_tools", side_effect=OSError("npm")),
            mock.patch.object(self.lp, "follow_develop"),
        ):
            self.start(Item("reviewer:ui", 5, "lem"))  # the pass says what is missing

    def test_a_failed_fetch_defers_the_review(self):
        shutil_rm = __import__("shutil").rmtree
        shutil_rm(self.origin)
        item = Item("reviewer:arch", 4, "lem")
        self.lp.sched.offer([item])
        for it, server in self.lp.sched.next_dispatches():
            self.assertFalse(self.lp.launch(it, server))
        self.assertEqual(self.lp.runner.started, [])


class NightlyDriverTest(unittest.TestCase):
    """R18: with agent users on the nightly is the Python driver, whose sessions run as
    harnest-tester in suite trees; at 0 it is run-regression.sh, as Don, as it always was."""

    def nightly(self, users):
        lp = mk(AGENT_USERS=users)
        srv, seen = lp.srv["lem"], {}

        class P:
            pid = 4242

            def poll(self):
                return None

            def wait(self):
                return 0

        def popen(argv, **kw):
            seen.update(argv=argv, env=kw["env"])
            return P()

        with (
            mock.patch.object(loop.subprocess, "Popen", popen),
            mock.patch.dict(os.environ, AGENT_USERS=users, AGENT_ROOT="/r"),
        ):
            srv.source_dir, srv.plugin_tree = "/r/clones/dw-agent", "/r/clones/dw-agent-plugin"
            lp.start_regression(srv)
        return seen["argv"], seen["env"]

    def test_agent_users_on(self):
        for users in ("consumer", "all"):
            argv, env = self.nightly(users)
            self.assertEqual([loop.sys.executable, "-m", "harness.drivers.regression"], argv[:3])
            self.assertEqual(users, env["AGENT_USERS"])
            # the driver refuses one at `all`; below it the clone is Don's, and his to name
            self.assertEqual(None if users == "all" else "/r/clones/dw-agent", env.get("SOURCE_DIR"))
            self.assertTrue(env["HARNEST_HELD_LOCK"].startswith(f"{os.getpid()} "))

    def test_at_0(self):
        argv, env = self.nightly("0")
        self.assertEqual("run-regression.sh", os.path.basename(argv[1]))
        self.assertEqual("/r/clones/dw-agent", env["SOURCE_DIR"])


class NightlyHourTest(unittest.TestCase):
    """An hour the clock never reaches would leave the nightly silently off."""

    def test_an_hour_of_the_day(self):
        for at in ("0", "02", "23"):
            self.assertEqual(at, mk(REGRESSION_NIGHTLY_AT=at).nightly_at)
        self.assertEqual("", mk(REGRESSION_NIGHTLY_AT="").nightly_at)

    def test_anything_else_is_refused_at_start(self):
        for at in ("24", "99", "-1", "2am", "2.5", "\u00b2"):
            with self.assertRaisesRegex(loop.ProfileError, "REGRESSION_NIGHTLY_AT must be an hour 0-23"):
                mk(REGRESSION_NIGHTLY_AT=at)


class NightlyTest(unittest.TestCase):
    def setUp(self):
        self.lp = mk(REGRESSION_NIGHTLY_AT=23)
        self.ran = []
        self.lp.start_regression = self.ran.append
        self.busy = Item("tester:verify", 1, "lem")
        self.lp.sched.pool.take(self.busy, "lem")

    def at(self, stamp):
        self.lp.localtime = lambda: time.strptime(stamp, "%Y-%m-%d %H:%M")

    def test_due_before_midnight_runs_after_it(self):
        lp, srv = self.lp, self.lp.srv["lem"]
        self.at("2026-11-18 23:10")
        lp.nightly_check()
        self.assertTrue(srv.nightly_due)
        self.assertIn("regression", srv.holds)
        self.at("2026-11-19 00:20")
        lp.nightly_check()
        self.assertTrue(srv.nightly_due)
        self.assertEqual(self.ran, [])
        lp.sched.pool.release(self.busy, "lem")
        lp.nightly_check()
        self.assertEqual(self.ran, [srv])
        self.assertEqual((lp.logs / ".nightly-regression").read_text().strip(), "2026-11-18")

    def test_a_freeze_after_due_lets_go(self):
        lp, srv = self.lp, self.lp.srv["lem"]
        self.at("2026-11-18 23:10")
        lp.nightly_check()
        self.assertIn("regression", srv.holds)
        srv.freeze = "#9 0.6.0"
        lp.nightly_check()
        self.assertFalse(srv.nightly_due)
        self.assertNotIn("regression", srv.holds)
        lp.sched.pool.release(self.busy, "lem")
        lp.nightly_check()
        self.assertEqual(self.ran, [])


class StallTest(unittest.TestCase):
    def test_git_has_a_timeout(self):
        from harness.gitops import git

        with stub_git("status", 30):
            t = time.monotonic()
            p = git("status", timeout=1)
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual(p.returncode, 124)

    def test_a_hung_fetch_does_not_hang_the_deploy_check(self):
        lp = mk()
        lp.git_timeout = 1
        lp.items = [Item("tester:verify", 4, "lem")]
        lp._deploy = lambda s: None
        with stub_git("fetch", 30):
            t = time.monotonic()
            lp.deploy_check()
        self.assertLess(time.monotonic() - t, 10)

    def test_a_hung_plugin_refresh_is_bounded(self):
        from harness.gitops import refresh_plugin_tree

        with stub_git("fetch", 30):
            t = time.monotonic()
            self.assertIsNone(refresh_plugin_tree(tempfile.mkdtemp(), tempfile.mkdtemp() + "/t", timeout=1))
        self.assertLess(time.monotonic() - t, 10)

    def test_the_heartbeat_stops_when_the_main_loop_stalls(self):
        lp = mk(LOOP_POLL_SECS=1)
        lp.last_wake = time.monotonic()
        lp.wake_interval = 1
        lp.heartbeat_tick()
        self.assertTrue(os.path.exists(lp.state.path))
        os.unlink(lp.state.path)
        lp.hb_last_write = 0.0
        lp.last_wake = time.monotonic() - 10  # more than 3 polls without a wake
        lp.heartbeat_tick()
        self.assertFalse(os.path.exists(lp.state.path))
        self.assertIn("stalled", Path(lp.srv["lem"].log.path).read_text())

    def test_an_idle_backoff_is_not_a_stall(self):
        lp = mk(LOOP_POLL_SECS=1)
        lp.wake_interval = 60  # backed off while only Don's decisions are left
        lp.last_wake = time.monotonic() - 10
        lp.heartbeat_tick()
        self.assertTrue(os.path.exists(lp.state.path))


class IdleBackoffTest(unittest.TestCase):
    """While only Don's decisions are left, housekeeping backs off but the
    board is still read every LOOP_POLL_SECS, so a hand-back starts within a
    poll (a hand-back once waited up to SLEEP_MAX_SECS)."""

    def backed_off(self):
        lp = mk(LOOP_POLL_SECS=60, SLEEP_MAX_SECS=1800)
        lp.idle_secs = 1800
        now = time.monotonic()
        lp.snap_last = lp.hk_last = now - 61
        lp.need_snapshot = False
        lp.hk_busy = False
        return lp, now

    def test_the_board_is_read_every_poll_while_backed_off(self):
        lp, now = self.backed_off()
        self.assertTrue(lp.snapshot_due(now))
        self.assertFalse(lp.hk_due(now))

    def test_housekeeping_runs_at_the_backed_off_interval(self):
        lp, now = self.backed_off()
        lp.hk_last = now - 1801
        self.assertTrue(lp.hk_due(now))

    def test_a_changed_board_ends_the_backoff(self):
        lp, _ = self.backed_off()
        lp.prev_rows = {"lem": []}
        with mock.patch.object(
            loop.board, "snapshot", return_value=[loop.board.Row(1504, "implementer:fix", None, "ready")]
        ):
            lp.snapshot()
        self.assertEqual(lp.idle_secs, lp.poll)
        self.assertTrue(lp.hk_due(time.monotonic()))

    def test_an_unchanged_board_keeps_the_backoff(self):
        lp, _ = self.backed_off()
        lp.prev_rows = {"lem": []}
        with mock.patch.object(loop.board, "snapshot", return_value=[]):
            lp.snapshot()
        self.assertEqual(lp.idle_secs, 1800)


class MinorTest(unittest.TestCase):
    def test_a_cooling_closures_does_not_block_the_task(self):
        lp = mk(TESTER_TASK_GAP_SECS=0)
        lp.srv["lem"].closures = [7]
        lp.last_finish[("tester:closures", None, "lem")] = time.monotonic()
        self.assertEqual([(i.queue, i.server) for i in lp.offer()], [("tester:task", "lem")])

    def test_a_rejection_with_no_reset_pauses_once(self):
        lp = mk(RATE_LIMIT_FALLBACK_SECS=300)
        lp.rate_limited(None)
        first = lp.paused_until
        time.sleep(0.05)
        lp.rate_limited(None)
        self.assertEqual(lp.paused_until, first)
        self.assertEqual(Path(lp.srv["lem"].log.path).read_text().count("rate limit rejected"), 1)

    def test_a_released_server_shows_released(self):
        lp = mk(servers=("lem", "mini-ai"))
        lp.state.queues("mini-ai", {"tester:verify": [4]})
        lp.release(lp.srv["mini-ai"], "stop-after-cycle")
        lp.state.write()
        import json

        servers = json.loads(Path(lp.state.path).read_text())["servers"]
        s = servers["mini-ai"]
        self.assertEqual((s.get("released"), s["queues"], s["slots"]), (True, {}, []))
        self.assertNotIn("released", servers["lem"])

    def test_a_code_item_is_not_queued_under_a_server(self):
        """It runs on this Mac from the code pool (its own "waiting" list), never on the server's GPU."""
        lp = mk(servers=("lem", "mini-ai"))
        lp.items = [
            Item("implementer:fix", 5, "mini-ai", ("lem", "mini-ai")),
            Item("tester:verify", 6, "lem"),
        ]
        lp.write_state()
        servers = json.loads(Path(lp.state.path).read_text())["servers"]
        self.assertEqual(servers["lem"]["queues"], {"tester:verify": [6]})
        self.assertEqual(servers["mini-ai"]["queues"], {})

    def test_dispatch_tells_state_what_was_offered(self):
        lp = mk()
        lp.items = [Item("implementer:fix", 5, "lem")]
        lp.readable = True
        lp.offerable = lambda it: True
        lp.launch = lambda item, server: False  # nothing starts: it keeps waiting
        lp.dispatch()
        w = lp.state.snapshot()["code"]["waiting"]
        self.assertEqual([(x["queue"], x["issue"]) for x in w], [("implementer:fix", 5)])

    def test_each_run_has_its_own_output_file(self):
        lp = mk()
        lp.runner = FakeRunner()
        lp._wait = lambda rec: None
        with (
            mock.patch.object(loop, "refresh_plugin_tree", return_value="abc"),
            mock.patch.object(loop.code_tree, "make", side_effect=fake_code_tree),
            mock.patch.object(loop, "ensure_arch_tools"),
        ):
            outs = []
            for n in (4, 5):
                lp.sched.offer([Item("implementer:fix", n, "lem")])
                for it, server in lp.sched.next_dispatches():
                    lp.launch(it, server)
                rec = lp.running.pop("s1")
                lp.sched.finished(rec.item, "lem", True)
                outs.append(rec.out)
        self.assertNotEqual(outs[0], outs[1])


class LandErrorTest(unittest.TestCase):
    def test_an_error_land_keeps_the_tree(self):
        lp = mk()
        rec = mock.MagicMock(tree=mock.MagicMock(path="/t", base="b"), last=lp.logs / ".last", label="tester:#4")
        rec.item = Item("tester:verify", 4, "lem")
        rec.server = "lem"
        for result, removed in (("error", False), ("stranded", True), ("landed", True)):
            with (
                mock.patch.object(loop.suite_tree, "land", return_value=result),
                mock.patch.object(loop.suite_tree, "remove") as rm,
            ):
                lp.land(rec, lp.srv["lem"])
            self.assertEqual(rm.called, removed, result)

    def test_a_renumbered_landing_tells_its_issue(self):
        lp = mk()
        for queue, repo in (("tester:spec", "dkackman/diffusers-workflow"), ("curator", "dkackman/harnest")):
            rec = mock.MagicMock(tree=mock.MagicMock(path="/t", base="b"), last=lp.logs / ".last", label="x:#4")
            rec.item = Item(queue, 4, "lem")
            rec.server = "lem"

            def land(*a, renamed=None, **kw):
                renamed["C-F1604"] = "C-F1605"
                return "landed"

            with (
                mock.patch.dict(os.environ, {}, clear=False),
                mock.patch.object(loop.suite_tree, "land", side_effect=land),
                mock.patch.object(loop.suite_tree, "remove"),
                mock.patch.object(loop.tickets, "note_renumbered", return_value=True) as note,
            ):
                os.environ.pop("TICKET_REPO", None)
                os.environ.pop("HARNESS_REPO", None)
                lp.land(rec, lp.srv["lem"])
            note.assert_called_once_with(repo, 4, {"C-F1604": "C-F1605"})


class RespawnTest(unittest.TestCase):
    def test_lead_design_in_loop_0_offers_no_design_or_decompose(self):
        lp = mk(LEAD_DESIGN_IN_LOOP=0)
        lp.items = [Item("lead:design", 4, "lem"), Item("lead:decompose", 5, "lem"), Item("lead:build", 6, "lem")]
        self.assertEqual([i.queue for i in lp.offer()], ["lead:build"])
        lp = mk()
        lp.items = [Item("lead:design", 4, "lem")]
        self.assertEqual([i.queue for i in lp.offer()], ["lead:design"])

    def test_an_unclaimed_design_skips_a_frozen_candidate(self):
        lp = mk(servers=("lem", "mini-ai"))
        lp.srv["lem"].frozen = "1"
        lp.items = [Item("lead:design", 4, None, ("lem", "mini-ai"))]
        self.assertEqual([(i.queue, i.candidates) for i in lp.offer()], [("lead:design", ("mini-ai",))])
        lp.srv["mini-ai"].frozen = "1"
        self.assertEqual([i.queue for i in lp.offer()], [])

    def end(self, lp, item, session):
        rec = loop.Running(
            item, "lem", "s1", mock.MagicMock(returncode=0), time.time(), lp.logs / ".ls", lp.logs / ".o"
        )
        (lp.logs / ".ls").write_text("usage: turns=1\n" if session else "")
        lp.running["s1"] = rec
        lp.sched.finished = lambda *a: None
        lp.ended(rec)

    def test_an_item_that_ran_no_session_backs_off(self):
        lp = mk()
        item = Item("lead:build", 6, "lem")
        lp.items = [item]
        self.end(lp, item, session=False)
        self.assertEqual(lp.backoff[item.key][1], loop.EMPTY_BACKOFF)
        now = time.monotonic()
        lp.last_finish[item.key] = now - lp.poll - 1  # past the ordinary cooling
        self.assertEqual(lp.offer(), [])  # but not past the back-off
        lp.last_finish[item.key] = now - loop.EMPTY_BACKOFF - 1
        self.assertEqual([i.key for i in lp.offer()], [item.key])
        # it doubles, up to the cap
        for want in (2 * loop.EMPTY_BACKOFF, 4 * loop.EMPTY_BACKOFF, loop.EMPTY_BACKOFF_MAX, loop.EMPTY_BACKOFF_MAX):
            self.end(lp, item, session=False)
            self.assertEqual(lp.backoff[item.key][1], want)
        # a session that ran clears it
        self.end(lp, item, session=True)
        self.assertNotIn(item.key, lp.backoff)
        lp.last_finish[item.key] = time.monotonic() - lp.poll - 1
        self.assertEqual([i.key for i in lp.offer()], [item.key])


class ClosedTotalTest(unittest.TestCase):
    """totals.closed counts only issues closed as completed (stateReason)."""

    def rows(self, *ns):
        return [[n, "status:x", "owner:tester", f"t{n}"] for n in ns]

    def test_only_completed_closes_count(self):
        lp = mk()
        lp.apply_board(self.rows(1, 2, 3, 4), 100)
        reasons = {2: "COMPLETED", 3: "NOT_PLANNED", 4: "DUPLICATE"}
        asked = []

        def fake(n, env):
            asked.append(n)
            return reasons[n]

        lp.close_reason_of = fake
        left = lp.read_close_reasons(set(lp.seen), {1})
        self.assertEqual(sorted(asked), [2, 3, 4])
        lp.apply_board(self.rows(1), 200)
        lp.apply_hk({"servers": {}, "curator": None, "closed_reasons": left})
        self.assertEqual(lp.state._totals["closed"], 1)
        # each left issue is asked once
        asked.clear()
        self.assertEqual(lp.read_close_reasons(set(lp.seen), {1}), {})
        self.assertEqual(asked, [])

    def test_a_failed_read_is_asked_again(self):
        lp = mk()
        lp.apply_board(self.rows(1, 2), 100)
        lp.close_reason_of = lambda n, env: None
        self.assertEqual(lp.read_close_reasons(set(lp.seen), {1}), {})
        lp.close_reason_of = lambda n, env: "COMPLETED"
        self.assertEqual(lp.read_close_reasons(set(lp.seen), {1}), {2: "COMPLETED"})

    def test_housekeeping_reads_close_reasons_against_the_snapshot_rows(self):
        lp = mk()
        lp.item_pass = lambda *a, **k: (0, "")
        lp.apply_board(self.rows(1, 2), 100)
        lp.apply_board(self.rows(1), 200)
        lp.close_reason_of = lambda n, env: "COMPLETED"
        with (
            mock.patch.object(loop.board, "query", return_value="frozen\t0\n"),
            mock.patch.object(loop.deploy, "deployed_head", return_value="develop @ def5678"),
        ):
            res = lp.housekeeping()
        self.assertEqual(res["closed_reasons"], {2: "COMPLETED"})
        self.assertNotIn("status", res)
        lp.apply_hk(res)
        self.assertEqual(lp.state._totals["closed"], 1)

    def test_close_reason_of_reads_gh(self):
        lp = mk()
        with mock.patch.object(
            loop.subprocess,
            "run",
            return_value=mock.MagicMock(returncode=0, stdout='{"state": "CLOSED", "stateReason": "COMPLETED"}'),
        ) as run:
            self.assertEqual(lp.close_reason_of(7, {}), "COMPLETED")
        self.assertIn("stateReason", " ".join(run.call_args[0][0]))
        with mock.patch.object(
            loop.subprocess,
            "run",
            return_value=mock.MagicMock(returncode=0, stdout='{"state": "OPEN", "stateReason": ""}'),
        ):
            self.assertIsNone(lp.close_reason_of(7, {}))  # not closed (past the board's window): not counted


class GithubReadTest(unittest.TestCase):
    """One GitHub read for the dashboard's Board and "Needs you": the lead's per-poll
    snapshot writes HARNEST_GITHUB_DW (lib/board.sh rows), the driver applies its status
    lines to state.json's board and writes logs/loop/github.json with the other fetch's
    items (harness/attention.py)."""

    STATUS = [
        "  #5    status:needs-approval    owner:don          a decision",
        "  #6    open                     owner:implementer  a fix",
    ]

    def issues(self):
        return [
            {
                "number": 5,
                "title": "a decision",
                "labels": [{"name": "owner:don"}, {"name": "status:needs-approval"}],
                "url": "u5",
                "updatedAt": "2026-12-01T00:00:00Z",
                "blockedBy": {"nodes": []},
                "parent": None,
            },
            {
                "number": 6,
                "title": "a fix",
                "labels": [{"name": "owner:implementer"}],
                "url": "u6",
                "updatedAt": "2026-12-01T00:00:00Z",
                "blockedBy": {"nodes": []},
                "parent": None,
            },
        ]

    def mk_on(self, **env):
        lp = mk(**env)
        lp.github_on = True  # start() sets it for a locked run
        lp.attn.fetch = lambda: (
            [{"repo": "harnest", "number": 9, "title": "h", "url": "", "updated": "", "tags": [], "waiting": []}],
            [],
        )
        return lp

    def snap(self, lp, write=True, rows=(), status=None, at=None):
        envs = []

        def fake(target, env):
            envs.append(env)
            f = env.get("HARNEST_GITHUB_DW")
            if f and write:
                Path(f).write_text(
                    json.dumps(
                        {
                            "at": int(time.time()) if at is None else at,
                            "status": self.STATUS if status is None else status,
                            "issues": self.issues(),
                        }
                    )
                )
            return list(rows) if rows is not None else None

        with mock.patch.object(loop.board, "snapshot", side_effect=fake):
            lp.snapshot()
        return envs

    def test_a_snapshot_with_the_file_sets_the_board_and_its_read_time(self):
        lp = self.mk_on()
        before = int(time.time())
        envs = self.snap(lp)
        self.assertIn("HARNEST_GITHUB_DW", envs[0])
        st = lp.state.snapshot()
        self.assertEqual([r[0] for r in st["board"]["rows"]], [5, 6])
        self.assertGreaterEqual(st["board"]["fetched"], before)
        self.assertEqual(lp.board_rows[0], [5, "status:needs-approval", "owner:don", "a decision"])

    def test_only_the_first_server_writes_the_file(self):
        lp = mk(servers=("lem", "mini-ai"))
        lp.github_on = True
        envs = self.snap(lp)
        self.assertEqual(["HARNEST_GITHUB_DW" in e for e in envs], [True, False])

    def test_an_older_file_is_not_this_read(self):
        lp = self.mk_on()
        self.snap(lp, at=int(time.time()) - 600)
        self.assertIsNone(lp.board_rows)
        self.assertEqual(lp.state.snapshot()["board"]["rows"], [])

    def test_a_failed_lead_read_makes_the_board_unreadable(self):
        lp = self.mk_on()
        self.snap(lp)
        self.snap(lp, write=False, rows=None)
        st = lp.state.snapshot()
        self.assertFalse(st["board_readable"])
        self.assertEqual([r[0] for r in st["board"]["rows"]], [5, 6])  # the last good rows stay

    def test_housekeeping_no_longer_sets_the_board(self):
        lp = self.mk_on()
        lp.apply_hk({"servers": {}, "curator": None, "status": "#7 status:x owner:don t"})
        self.assertIsNone(lp.board_rows)
        self.assertEqual(lp.state.snapshot()["board"]["rows"], [])

    def test_while_backed_off_the_board_updates_on_each_snapshot(self):
        lp = self.mk_on(LOOP_POLL_SECS=60, SLEEP_MAX_SECS=1800)
        lp.idle_secs = 1800
        lp.hk_last = time.monotonic()
        self.assertFalse(lp.hk_due(time.monotonic()))
        self.snap(lp)
        self.assertEqual([r[0] for r in lp.state.snapshot()["board"]["rows"]], [5, 6])
        self.snap(lp, status=self.STATUS[:1])
        self.assertEqual([r[0] for r in lp.state.snapshot()["board"]["rows"]], [5])

    def test_github_json_carries_the_dw_and_other_items_0600(self):
        lp = self.mk_on()
        self.snap(lp)
        lp.start_attn()
        lp.attn_thread.join(5)
        for ev in drain(lp):
            lp.on_event(ev)
        p = lp.logs / "loop" / "github.json"
        d = json.loads(p.read_text())
        self.assertEqual(oct(os.stat(p).st_mode & 0o777), "0o600")
        self.assertEqual([(i["repo"], i["number"]) for i in d["items"]], [("dw", 5), ("harnest", 9)])
        self.assertEqual(d["fetched"], lp.state.snapshot()["board"]["fetched"])
        self.assertIsNotNone(d["other_fetched"])
        self.assertEqual(d["errors"], [])

    def test_github_json_is_written_after_a_snapshot_before_the_other_fetch(self):
        lp = self.mk_on()
        self.snap(lp)
        d = json.loads((lp.logs / "loop" / "github.json").read_text())
        self.assertEqual([i["number"] for i in d["items"]], [5])
        self.assertIsNone(d["other_fetched"])

    def test_the_other_fetch_raising_breaks_nothing(self):
        lp = self.mk_on()
        self.snap(lp)

        def boom():
            raise RuntimeError("gh exploded")

        lp.attn.fetch = boom
        lp.start_attn()
        lp.attn_thread.join(5)
        for ev in drain(lp):
            lp.on_event(ev)
        self.assertFalse(lp.attn_busy)
        self.assertTrue(lp.readable)
        d = json.loads((lp.logs / "loop" / "github.json").read_text())
        self.assertEqual([i["number"] for i in d["items"]], [5])
        self.assertTrue(any("gh exploded" in e for e in d["errors"]))
        # an exception out of the thread itself is said, never raised
        lp.attn.run = mock.Mock(side_effect=ValueError("worse"))
        lp.start_attn()
        lp.attn_thread.join(5)
        for ev in drain(lp):
            lp.on_event(ev)
        self.assertFalse(lp.attn_busy)

    def test_never_two_other_fetches_at_once_and_at_most_once_a_poll(self):
        lp = self.mk_on(LOOP_POLL_SECS=60)
        now = time.monotonic()
        self.assertTrue(lp.attn_due(now))
        lp.attn_busy = True
        self.assertFalse(lp.attn_due(now))
        lp.attn_busy = False
        lp.attn_last = now
        self.assertFalse(lp.attn_due(now + 30))
        self.assertTrue(lp.attn_due(now + 61))

    def test_the_refresh_flag_asks_a_snapshot_and_the_other_fetch(self):
        lp = self.mk_on(LOOP_POLL_SECS=60)
        lp.need_snapshot = False
        lp.attn_last = time.monotonic()
        flag = lp.logs / "loop" / "refresh-github"
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.touch()
        lp.refresh_flag()
        self.assertFalse(flag.exists())
        self.assertTrue(lp.need_snapshot)
        self.assertTrue(lp.attn_due(time.monotonic()))

    def test_a_flag_that_cannot_be_removed_is_ignored_and_said_once(self):
        lp = self.mk_on(LOOP_POLL_SECS=60)
        said = []
        lp.say = lambda line, srv=None: said.append(line)
        lp.need_snapshot = False
        lp.attn_last = time.monotonic()
        flag = lp.logs / "loop" / "refresh-github"
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.touch()
        with mock.patch.object(Path, "unlink", side_effect=PermissionError(13, "Permission denied")):
            lp.refresh_flag()
            lp.refresh_flag()
        self.assertFalse(lp.need_snapshot)
        self.assertFalse(lp.attn_due(time.monotonic()))
        self.assertEqual(len([s for s in said if "refresh-github" in s]), 1)
        # removable again: honoured, and a later failure is said again
        lp.refresh_flag()
        self.assertTrue(lp.need_snapshot)
        self.assertFalse(lp.refresh_flag_said)

    def test_a_good_read_that_wrote_no_file_is_said_once_and_clears_unreadable(self):
        lp = self.mk_on()
        said = []
        lp.say = lambda line, srv=None: said.append(line)
        self.snap(lp)
        self.snap(lp, write=False, rows=None)
        self.assertFalse(lp.state.snapshot()["board_readable"])
        (lp.logs / "loop" / "github-dw.json").unlink()  # the board.sh write failed
        self.snap(lp, write=False)
        self.snap(lp, write=False)
        st = lp.state.snapshot()
        self.assertTrue(st["board_readable"])
        self.assertEqual([r[0] for r in st["board"]["rows"]], [5, 6])  # the last rows stay
        self.assertEqual(len([s for s in said if "github-dw.json is unreadable" in s]), 1)
        self.snap(lp)
        self.assertEqual(len([s for s in said if "github-dw.json again" in s]), 1)
        self.assertIsNone(lp.board_file_said)

    def test_a_good_read_with_no_file_before_any_board_shows_no_empty_board(self):
        lp = self.mk_on()
        self.snap(lp, write=False)
        self.assertIsNone(lp.board_rows)
        self.assertEqual(lp.state.snapshot()["board"]["rows"], [])
        self.assertIsNone(lp.state.snapshot()["board"].get("fetched"))

    def test_a_stopping_loop_starts_no_further_gh_call(self):
        lp = self.mk_on()
        calls = []
        with mock.patch.object(loop.attention, "gh_json", side_effect=lambda a, env=None: calls.append(a) or []):
            lp._attn_gh(["issue", "list"])
            lp.attn_stopping.set()
            items, errors = loop.attention.fetch_other(lp._attn_gh, "o/dw", "o/h")
        self.assertEqual(len(calls), 1)
        self.assertEqual(items, [])
        self.assertTrue(errors and all("stopping" in e for e in errors))
        self.assertLessEqual(loop.ATTN_JOIN_SECS, loop.attention.GH_TIMEOUT + 10)

    def test_a_lockless_run_writes_nothing_and_leaves_the_flag(self):
        lp = self.mk_on()
        lp.lockless = True
        envs = self.snap(lp)
        self.assertNotIn("HARNEST_GITHUB_DW", envs[0])
        self.assertFalse((lp.logs / "loop" / "github.json").exists())
        self.assertFalse(lp.attn_due(time.monotonic()))
        flag = lp.logs / "loop" / "refresh-github"
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.touch()
        lp.need_snapshot = False
        lp.refresh_flag()
        self.assertTrue(flag.exists())
        self.assertFalse(lp.need_snapshot)

    def test_run_returns_only_once_the_fetch_thread_has_ended(self):
        # a daemon thread in flight while the interpreter finalizes can crash Python 3.13
        lp = self.mk_on()
        lp.hk_ready = True
        lp.start_hk = lambda: None
        lp.heartbeat_tick = lambda: None
        lp.attn.fetch = lambda: (time.sleep(1.0), ([], []))[1]

        def one_wake():
            lp.start_attn()
            return 0

        lp.loop = one_wake
        self.assertEqual(lp.run(), 0)
        self.assertFalse(lp.attn_thread.is_alive())

    def test_not_started_runs_no_fetch(self):
        lp = mk()  # unit tests never start(): no gh, no files
        self.assertFalse(lp.attn_due(time.monotonic()))
        with mock.patch.object(loop.board, "snapshot", return_value=[]) as snap:
            lp.snapshot()
        self.assertNotIn("HARNEST_GITHUB_DW", snap.call_args[0][1])
        self.assertFalse((lp.logs / "loop" / "github.json").exists())


def drain(lp):
    out = []
    with contextlib.suppress(Exception):
        while True:
            out.append(lp.q.get_nowait())
    return out


class LiveCostTest(unittest.TestCase):
    def test_a_running_items_cost_so_far_reaches_state_json(self):
        import json

        lp = mk()
        it = Item("tester:verify", 5, "lem")
        last = lp.logs / ".last-session.item.s1"
        rec = loop.Running(it, "lem", "s1", None, time.time(), last, lp.logs / "o")
        rec.cost_from = {}
        lp.running["s1"] = rec
        lp.state.session_started(it, "lem", "tester:#5", "m", "loop.log")
        msg = {
            "type": "assistant",
            "message": {"id": "m1", "model": "claude-opus-5-5", "usage": {"output_tokens": 100_000}},
        }
        (lp.logs / "tester.item.s1.jsonl").write_text(json.dumps(msg) + "\n")
        lp.live_costs()
        lp.state.write()
        slots = {
            s["resource"]: s["session"]
            for s in json.loads((lp.logs / "state.json").read_text())["servers"]["lem"]["slots"]
        }
        self.assertEqual(slots["gpu:lem"]["cost_so_far"], 2.0)


class TaskClockTest(unittest.TestCase):
    def test_the_standing_task_clock_survives_a_restart(self):
        d = tempfile.mkdtemp()
        t = time.time() - 600
        loop.task_dry.mark_run(d, t)
        self.assertAlmostEqual(loop.task_dry.last_run(d, default=0), t, places=0)

    def test_no_clock_file_or_a_future_one_reads_as_the_default(self):
        d = tempfile.mkdtemp()
        self.assertEqual(loop.task_dry.last_run(d, default=42.0), 42.0)
        loop.task_dry.mark_run(d, time.time() + 3600)
        self.assertEqual(loop.task_dry.last_run(d, default=42.0), 42.0)
        Path(d, "task-last").write_text("junk")
        self.assertEqual(loop.task_dry.last_run(d, default=42.0), 42.0)


class ExitTest(unittest.TestCase):
    def test_run_returns_only_once_the_heartbeat_thread_has_ended(self):
        # A daemon thread still waking up while the interpreter finalizes can
        # crash Python 3.13 (SIGSEGV in _PyThreadState_Attach): run() joins it.
        import threading

        lp = mk()
        lp.hk_ready = True
        lp.start_hk = lambda: None
        slow = threading.Event()

        def tick():
            slow.wait(1.5)  # a health check in flight when the loop ends

        lp.heartbeat_tick = tick
        lp.loop = lambda: (time.sleep(1.2), 0)[1]
        self.assertEqual(lp.run(), 0)
        left = [t for t in threading.enumerate() if t.is_alive() and getattr(t, "_target", None) == lp.heartbeat]
        self.assertEqual(left, [])

    def test_no_child_starts_once_the_children_are_being_killed(self):
        # The housekeeping thread runs on while the driver stops: a pass it
        # starts after kill_children took its list was left running, orphaned
        # (test-loop-py.sh's "SIGTERM: no item is left").
        lp = mk()
        lp.kill_children()
        t0 = time.monotonic()
        rc, _ = lp.sync(["sleep", "5"], dict(os.environ))
        self.assertLess(time.monotonic() - t0, 2)
        self.assertNotEqual(rc, 0)
        self.assertEqual(lp._children, set())


class TesterTreeExport(unittest.TestCase):
    """R18: with agent users on, a tester family's tree is an export under
    AGENT_ROOT/plugins; a reviewer's stays a worktree (it reads git)."""

    def fake(self, export):
        from unittest import mock

        from harness.drivers import loop

        calls = []
        lp = mock.Mock(git_timeout=5, profile=mock.Mock(get=lambda k, d=None: d))
        lp.branch.return_value = "develop"
        srv = mock.Mock(source_dir="/src", export=export)
        with (
            mock.patch.object(loop.plugin_export, "refresh", lambda *a, **k: calls.append(("export", a)) or "e1"),
            mock.patch.object(loop, "refresh_plugin_tree", lambda *a, **k: calls.append(("worktree", a)) or "w1"),
        ):
            got = [loop.Loop.refresh_tree(lp, srv, "/t", fam) for fam in ("tester-gpu", "tester-free", "reviewer")]
        return got, calls

    def test_on_testers_export_and_reviewers_keep_a_worktree(self):
        got, calls = self.fake("/srv/h/plugins/lem")
        self.assertEqual(["e1", "e1", "w1"], got)
        self.assertEqual(("/src", "plugins/dw", "/t", "develop"), calls[0][1])

    def test_off_every_tree_is_a_worktree(self):
        got, calls = self.fake(None)
        self.assertEqual(["w1", "w1", "w1"], got)


class GitRecorder:
    """Every command Don's processes run through gitops.run_bounded (gitops.git, code_tree's
    default runner, landing, deploy_policy), with <t> and the shas in <shas> named, so a list
    can be compared across runs."""

    def __init__(self, t, shas=()):
        self.t, self.shas, self.calls = str(t), dict(shas), []
        self.real = gitops.run_bounded

    def norm(self, argv):
        out = []
        for a in argv:
            a = str(a).replace(self.t, "<T>")
            for sha, name in self.shas.items():
                a = a.replace(sha, name)
            out.append(a)
        return out

    def __call__(self, argv, *a, **k):
        self.calls.append(self.norm(argv))
        return self.real(argv, *a, **k)

    def patch(self):
        return mock.patch.object(gitops, "run_bounded", self)


CONSUMER_SNAPSHOT = [
    ["git", "-C", "<T>/src", "fetch", "-q", "origin", "develop"],
    ["git", "-C", "<T>/src", "rev-parse", "--short", "refs/remotes/origin/develop"],
    ["git", "-C", "<T>/src", "fetch", "-q", "origin", "develop"],
    ["git", "-C", "<T>/src", "worktree", "prune"],
    ["git", "-C", "<T>/src", "worktree", "add", "-q", "--detach", "<T>/plugin-review-s1", "origin/develop"],
    ["git", "-C", "<T>/plugin-review-s1", "checkout", "-q", "--detach", "--force", "origin/develop"],
    ["git", "-C", "<T>/plugin-review-s1", "rev-parse", "--short", "HEAD"],
    ["git", "-C", "<T>/src", "fetch", "-q", "origin", "develop"],
    ["git", "-C", "<T>/src", "worktree", "remove", "--force", "<T>/src-code-s2"],
    ["git", "-C", "<T>/src", "worktree", "prune"],
    ["git", "-C", "<T>/src", "rev-parse", "--verify", "refs/remotes/origin/develop^{commit}"],
    ["git", "-C", "<T>/src", "worktree", "add", "-q", "--detach", "<T>/src-code-s2", "<BASE>"],
    ["git", "-C", "<T>/src", "status", "--porcelain", "--untracked-files=no"],
    ["git", "-C", "<T>/src", "checkout", "-q", "--detach", "<BASE>"],
    ["ensure_arch_tools", "<T>/src", "install_timeout", "ratchet_timeout", "track"],
    ["git", "-C", "<T>/src", "fetch", "-q", "origin", "develop"],
    ["git", "-C", "<T>/src", "worktree", "prune"],
    ["git", "-C", "<T>/src", "worktree", "add", "-q", "--detach", "<T>/lead-s1", "origin/develop"],
    ["git", "-C", "<T>/lead-s1", "checkout", "-q", "--detach", "--force", "origin/develop"],
    ["git", "-C", "<T>/lead-s1", "rev-parse", "--short", "HEAD"],
    ["git", "-C", "<T>/src", "worktree", "remove", "--force", "<T>/plugin-review-s1"],
    ["git", "-C", "<T>/src", "log", "--format=%s", "<BASE>..refs/remotes/origin/develop"],
    ["git", "-C", "<T>/src", "worktree", "remove", "--force", "<T>/src-code-s2"],
    ["git", "-C", "<T>/src", "worktree", "prune"],
    ["git", "-C", "<T>/src", "worktree", "list", "--porcelain"],
]


class ConsumerSnapshotTest(GitWorld):
    """R18 stage 2 changes nothing below AGENT_USERS=all: a code item's git calls, from its
    launch to its end, are the ones the driver made before the split clones."""

    def test_consumer_mode_unchanged(self):
        base = g("-C", self.src, "rev-parse", "HEAD")
        self.srv.plugin_tree = str(self.t / "plugin")
        self.lp.lead_tree = str(self.t / "lead")
        rec = GitRecorder(self.t, {base: "<BASE>", base[:7]: "<SHORT>"})

        def tools(co, log, **kw):
            rec.calls.append(["ensure_arch_tools", *rec.norm([co]), *sorted(kw)])

        with (
            mock.patch.dict(os.environ, AGENT_USERS="consumer"),
            rec.patch(),
            mock.patch.object(loop, "ensure_arch_tools", tools),
        ):
            self.assertEqual(self.lp.read_develop(self.srv), base[:7])
            self.lp.sched.offer(
                [Item("implementer:fix", 5, "lem"), Item("reviewer:arch", 6, "lem"), Item("lead:design", 7, "lem")]
            )
            ok = [self.lp.launch(it, server) for it, server in self.lp.sched.next_dispatches()]
            self.assertEqual(ok, [True, True, True])
            for run in list(self.lp.running.values()):
                run.proc = mock.MagicMock(returncode=0)
                self.lp.ended(run)
            self.lp.sweep_code_trees(self.srv)
        # recorded from the driver before R18 stage 2 (46f1766)
        self.assertEqual(rec.calls, CONSUMER_SNAPSHOT)
        self.assertEqual(self.srv.mirror_dir, self.srv.source_dir)

    def test_mirror_is_the_clone_below_all(self):
        lp, s = self.lp, self.lp.servers_cfg[0]
        src = lp.profile.get("clones.source")
        for mode in ("0", "consumer"):
            for knob in ({}, {"SOURCE_DIR": "/k/dw"}):
                with mock.patch.dict(os.environ, AGENT_USERS=mode, **knob):
                    self.assertEqual(lp._mirror("SOURCE_DIR", src, s), lp._tree("SOURCE_DIR", src, s))


class SplitWorld(GitWorld):
    """AGENT_USERS=all (R18 stage 2): the code roles' clone under AGENT_ROOT/clones is
    harnest-agent's, its origin URL and refs theirs to change; Don's bare mirror under
    AGENT_ROOT/mirror is what the driver decides from. The agent's commands are recorded
    and run directly (no sudo), Don's through the GitRecorder."""

    def setUp(self):
        super().setUp()
        self.root = self.t / "root"
        (self.root / "clones").mkdir(parents=True)
        (self.root / "mirror").mkdir()
        self.clone = str(self.root / "clones" / "src")
        g("clone", "-q", "-b", "develop", str(self.t / "origin.git"), self.clone)
        os.makedirs(os.path.join(self.clone, "venv"))  # code trees link it in
        self.mirror = str(self.root / "mirror" / "src.git")
        g("init", "-q", "--bare", self.mirror)
        g("-C", self.mirror, "remote", "add", "origin", str(self.t / "origin.git"))
        g("-C", self.mirror, "fetch", "-q", "origin", "develop")
        self.base = g("-C", self.mirror, "rev-parse", "refs/remotes/origin/develop")
        self.srv.source_dir = self.lp.code_src = self.clone
        self.srv.mirror = self.lp.code_mirror = self.mirror
        self.srv.plugin_tree = str(self.root / "clones" / "src-plugin")
        self.lp.lead_tree = str(self.root / "clones" / "lead")
        self.agent = []
        self.rec = GitRecorder(self.t, {self.base: "<BASE>"})
        self.tools = []

    def rogue(self):
        """The agent points its clone at a repository of its own: its origin/develop is an
        unrelated commit, and a fetch there keeps it so."""
        rogue = str(self.t / "rogue.git")
        g("init", "-q", "--bare", "-b", "develop", rogue)
        g("clone", "-q", rogue, str(self.t / "rogue-seed"))
        Path(self.t / "rogue-seed" / "dw.py").write_text("rogue\n")
        g("-C", str(self.t / "rogue-seed"), "add", "-A")
        g("-C", str(self.t / "rogue-seed"), "commit", "-qm", "rogue #5")
        g("-C", str(self.t / "rogue-seed"), "push", "-q", "origin", "HEAD:develop")
        g("-C", self.clone, "remote", "set-url", "origin", rogue)
        g("-C", self.clone, "fetch", "-q", "origin", "develop")
        return g("-C", self.clone, "rev-parse", "refs/remotes/origin/develop")

    def as_agent(self, argv, cwd=None, timeout=None, environ=None, check=False):
        self.agent.append(self.rec.norm(argv))
        return self.rec.real(list(argv), cwd, timeout, None, check=check)

    def tools_spy(self, co, log, **kw):
        self.tools.append((co, kw.get("run")))

    def world(self):
        return contextlib.ExitStack()

    def enter(self, stack):
        stack.enter_context(mock.patch.dict(os.environ, AGENT_USERS="all", AGENT_ROOT=str(self.root)))
        stack.enter_context(self.rec.patch())
        stack.enter_context(mock.patch.object(agent_clone, "run", self.as_agent))
        stack.enter_context(mock.patch.object(loop, "ensure_arch_tools", self.tools_spy))

    def dons_in_clones(self):
        under = "<T>/root/clones"
        return [c for c in self.rec.calls if any(a.startswith(under) for a in c)]


class AllModeTreesTest(SplitWorld):
    def test_all_mode_routes_tree_ops_through_agent_clone(self):
        with self.world() as st:
            self.enter(st)
            self.lp.sched.offer(
                [Item("implementer:fix", 5, "lem"), Item("reviewer:arch", 6, "lem"), Item("lead:design", 7, "lem")]
            )
            ok = [self.lp.launch(it, server) for it, server in self.lp.sched.next_dispatches()]
            self.assertEqual(ok, [True, True, True])
            for run in list(self.lp.running.values()):
                run.proc = mock.MagicMock(returncode=0)
                self.lp.ended(run)
            self.lp.sweep_code_trees(self.srv)
        self.assertEqual(self.dons_in_clones(), [])
        agent = [" ".join(c) for c in self.agent]
        for want in (
            "git -C <T>/root/clones/src worktree add -q --detach <T>/root/clones/src-code-s2 <BASE>",
            "ln -s <T>/root/clones/src/venv <T>/root/clones/src-code-s2/venv",
            "git -C <T>/root/clones/src status --porcelain --untracked-files=no",
            "git -C <T>/root/clones/src checkout -q --detach <BASE>",
            "git -C <T>/root/clones/src worktree add -q --detach <T>/root/clones/src-plugin-review-s1 origin/develop",
            "git -C <T>/root/clones/src worktree remove --force <T>/root/clones/src-plugin-review-s1",
            "git -C <T>/root/clones/src worktree add -q --detach <T>/root/clones/lead-s1 origin/develop",
            "git -C <T>/root/clones/src worktree remove --force <T>/root/clones/src-code-s2",
            "git -C <T>/root/clones/src worktree list --porcelain",
        ):
            self.assertIn(want, agent)
        self.assertEqual(self.tools, [(self.clone, self.as_agent)])
        # the code tree's base came from Don's mirror
        self.assertIn(["git", "-C", "<T>/root/mirror/src.git", "fetch", "-q", "origin", "develop"], self.rec.calls)

    def test_all_mode_env_names_the_mirror(self):
        with mock.patch.dict(os.environ, AGENT_USERS="all", AGENT_ROOT=str(self.root)):
            self.assertEqual(self.lp.env_for(self.srv)["HARNEST_DW_MIRROR"], self.mirror)
        with mock.patch.dict(os.environ, AGENT_USERS="consumer"):
            self.assertEqual(self.lp.env_for(self.srv)["HARNEST_DW_MIRROR"], self.clone)

    def test_all_mode_exports_the_testers_plugin_from_the_mirror(self):
        self.srv.export = str(self.root / "plugins" / "lem")
        calls = []
        with (
            mock.patch.dict(os.environ, AGENT_USERS="all", AGENT_ROOT=str(self.root)),
            mock.patch.object(loop.plugin_export, "refresh", lambda *a, **k: calls.append(a) or "e1"),
        ):
            self.assertEqual(self.lp.refresh_tree(self.srv, self.srv.export, "tester-gpu"), "e1")
        self.assertEqual(calls[0][0], self.mirror)

    def test_landing_fetch_is_bounded_by_the_drivers_git_timeout(self):
        seen = []
        self.lp.git_timeout = 77
        rec = mock.Mock(code_tree=mock.Mock(base=self.base), cost_from=None, server="lem", label="x")
        rec.item = Item("implementer:fix", 5, "lem")
        with mock.patch.dict(os.environ, AGENT_USERS="all", AGENT_ROOT=str(self.root)):
            with mock.patch.object(loop.landing, "landed", lambda *a, **k: seen.append(k) or []):
                try:
                    self.lp.record_landing(rec, self.srv)
                except Exception:
                    pass  # only the call's arguments matter here
        self.assertEqual([k.get("timeout") for k in seen], [77])

    def test_all_mode_refuses_a_source_dir_knob(self):
        lp = mk()
        errs = []
        with (
            mock.patch.dict(os.environ, AGENT_USERS="all", SOURCE_DIR=tempfile.mkdtemp()),
            mock.patch.object(loop.shutil, "which", lambda t: "/bin/" + t),
            mock.patch.object(loop.subprocess, "run", lambda *a, **k: mock.Mock(returncode=0)),
            mock.patch.object(loop, "err", errs.append),
        ):
            self.assertEqual(lp.start(), 1)
        self.assertTrue(any("SOURCE_DIR" in e and "AGENT_USERS=all" in e for e in errs), errs)

    def test_all_mode_mirror_paths(self):
        lp, s = self.lp, self.lp.servers_cfg[0]
        src = lp.profile.get("clones.source")
        for knob in ({}, {"SOURCE_DIR": "/k/dw"}):
            with mock.patch.dict(os.environ, AGENT_USERS="all", AGENT_ROOT="/r", **knob):
                self.assertEqual(lp._mirror("SOURCE_DIR", src, s), "/r/mirror/dw-agent.git")


class AllModeDecisionsTest(SplitWorld):
    def test_all_mode_decisions_read_mirror(self):
        rogue = self.rogue()
        self.assertNotEqual(rogue, self.base)
        with self.world() as st:
            self.enter(st)
            # develop, as housekeeping reads it
            self.assertEqual(self.lp.read_develop(self.srv), self.base[:7])
            # what a code session landed: read from the mirror, fetched
            self.lp.sched.offer([Item("implementer:fix", 5, "lem")])
            (disp,) = self.lp.sched.next_dispatches()
            self.assertTrue(self.lp.launch(*disp))
            run = next(iter(self.lp.running.values()))
            fix = self.push("fix #5\n")
            run.proc = mock.MagicMock(returncode=0)
            self.lp.ended(run)
            self.lp.state.write()
            landings = json.loads((self.lp.logs / "state.json").read_text()).get("landings", [])
            self.assertEqual([x["commits"] for x in landings if x["issue"] == 5], [["fix #5"]])
            # the deploy rule: #5's fix is in the deployed head on the mirror's develop
            self.srv.deployed = f"develop @ {fix[:9]}"
            self.lp.items = [Item("tester:verify", 5, "lem")]
            self.lp._deploy = lambda srv: None
            self.lp.deploy_check()
        self.assertEqual(self.srv.waiting, [])
        self.assertEqual(self.srv.develop, fix[:7])
        self.assertEqual(self.dons_in_clones(), [])

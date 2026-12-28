"""The regression fleet's dispatch, offline: dependency groups, requirements
entries, eligibility against a server's facts and policy, and the plan.
Facts are made up here; facts.gather and validate_workflows are what read
them from a live server."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from harness import durations, facts, outcome
from harness import requirements as r
from harness.drivers import fleet
from harness.profile import Server, load

SUITE = """# suite
## Fixtures
none
### S-F001 — validate only
steps
cleanup: none (read-only).

### S-F002 — makes an image
steps
cleanup: S-F003 inspects this output first; delete it after.

### S-F003 — reads S-F002's image
Same probe as S-F001, on the image.
cleanup: delete both.

### S-F004 — H3 shot
steps

### S-F005 — LTX shot
steps
"""


def srv(name, primary=False, **kw):
    return Server(name=name, host=name, dir="~/dw", backend="mps", port=8765, primary=primary, **kw)


def fx(name, models=(), workflows=None, assets=(), workers=1):
    return facts.ServerFacts(
        server=name,
        hostname=f"{name}.lan",
        device="mps",
        workers=[{"device": "mps", "vram_gb": 18}] * workers,
        models={m: gb for m, gb in models},
        assets=set(assets),
        workflows=workflows or {},
    )


def _bare_fleet(outcomes, per=8):
    """A Fleet with one lem lane, its queue holding <outcomes>' cases (one
    single-case group each), and a real state file in a temporary directory:
    enough to take, settle, guard and finish without a server."""
    import threading

    d = tempfile.mkdtemp()
    f = fleet.Fleet.__new__(fleet.Fleet)
    f.mu, f.trees = threading.RLock(), {}
    f.cv, f.busy, f.idle, f.per, f.min_batch, f.started_gids = threading.Condition(f.mu), 0, 0, per, 1, set()
    lane = fleet.Lane(server=srv("lem", primary=True), slot=1, facts=fx("lem"))
    f.lanes, f.est, f.ref, f.stamp = [lane], durations.Estimates(), {}, "test"
    said = []
    f.said = said
    f.servers = {
        "lem": type(
            "S", (), {"down": False, "head": "develop @ t", "log": type("L", (), {"say": staticmethod(said.append)})()}
        )()
    }
    f.results_root, f.logs, f.model = Path(d, "regression-results"), Path(d), "claude-sonnet-5-5"
    f.queues, f.case_need, f.group_need = {lane.name: []}, {}, {}
    cases = {}
    for c, o in outcomes.items():
        gid = f"smoke:{c}"
        f.case_need[c] = r.Need(load="none", known=True)
        f.group_need[gid] = ("smoke", r.Group(cases=[c], need=f.case_need[c]))
        if o == "queued":
            f.queues[lane.name].append(fleet.Item(level="smoke", case=c, gid=gid, exclusive=False))
        cases[c] = {"level": "smoke", "lane": lane.name, "server": "lem", "load": "none", "outcome": o}
    data = {"status": "running", "finished": None, "lanes": [{"name": lane.name, "cost": 0.0, "sessions": 0}]}
    f.state = fleet.State(Path(d, "state.json"), {**data, "cases": cases, "events": []})
    return f


def fleet_with_cases(outcomes):
    return _bare_fleet(outcomes)


def fleet_with_lane_that_raises(exc):
    """Three queued cases, two per session: the lane takes a batch of two
    and its session crashes, leaving one case still in its queue."""
    f = _bare_fleet({c: "queued" for c in ("S-F001", "S-F002", "S-F003")}, per=2)

    def run_batch(lane, batch, n):
        raise exc

    f.run_batch = run_batch
    return f


class Groups(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.suite = Path(self.d.name, "regression-suite-x.md")
        self.suite.write_text(SUITE)

    def tearDown(self):
        self.d.cleanup()

    def test_a_case_line_starting_with_hash_is_not_a_heading(self):
        Path(self.d.name, "s.md").write_text(
            "### S-F001 — one\n#338: an issue reference opens the text\n```json\n# a comment in an example\n```\n"
            "cleanup: S-F002 reads it.\n#### a sub-heading ends it\n### S-F002 — two\nsteps\n"
        )
        b = r.case_blocks(Path(self.d.name, "s.md"))
        self.assertEqual(["S-F001", "S-F002"], list(b))
        self.assertIn("#338: an issue reference", b["S-F001"])
        self.assertIn("cleanup: S-F002 reads it.", b["S-F001"])
        self.assertNotIn("sub-heading", b["S-F001"])
        self.assertEqual([["S-F001", "S-F002"]], [g.cases for g in r.groups(Path(self.d.name, "s.md"), {})])

    def test_every_real_case_has_a_body(self):
        for f in sorted(Path(__file__).resolve().parents[2].glob("regression-suite-*.md")):
            for c, text in r.case_blocks(f).items():
                self.assertGreater(len(text.splitlines()), 2, f"{f.name} {c}")

    def test_linked_by_cleanup_and_setup_only(self):
        g = r.groups(self.suite, {})
        self.assertEqual([["S-F001"], ["S-F002", "S-F003"], ["S-F004"], ["S-F005"]], [x.cases for x in g])

    def test_a_capitalized_setup_links_too(self):
        Path(self.d.name, "s.md").write_text(
            "### S-F001 — makes it\nsteps\n\n### S-F002 — reuses it\nSetup: S-F001's image, kept.\nsteps\n"
        )
        self.assertEqual([["S-F001", "S-F002"]], [g.cases for g in r.groups(Path(self.d.name, "s.md"), {})])

    def test_selecting_a_case_brings_its_group_in_file_order(self):
        self.assertEqual(["S-F002", "S-F003"], r.select(self.suite, ["S-F003"]))
        self.assertEqual(["S-F001", "S-F004"], r.select(self.suite, ["S-F004", "S-F001"]))
        self.assertEqual([], r.select(self.suite, ["S-F404"]))

    def test_skipped_cases_drop_out_with_their_links(self):
        g = r.groups(self.suite, {}, skip=("S-F003",))
        self.assertEqual([["S-F001"], ["S-F002"], ["S-F004"], ["S-F005"]], [x.cases for x in g])

    def test_entries_and_staleness(self):
        b = r.case_blocks(self.suite)
        side = {
            "S-F001": {"load": "none", "hash": r.block_hash(b["S-F001"])},
            "S-F002": {"load": "light", "models": ["sd15"], "hash": "stale"},
            "S-F004": {"load": "huge", "hash": r.block_hash(b["S-F004"])},
        }
        self.assertTrue(r.need_for("S-F001", b["S-F001"], side).known)
        self.assertEqual("the case changed since its entry", r.need_for("S-F002", b["S-F002"], side).why_unknown)
        self.assertEqual("no requirements entry", r.need_for("S-F003", b["S-F003"], side).why_unknown)
        self.assertEqual("unknown load 'huge'", r.need_for("S-F004", b["S-F004"], side).why_unknown)
        # reflowing a case's text keeps its entry current
        self.assertEqual(r.block_hash("a  b\nc"), r.block_hash("a b c"))

    def test_a_group_needs_what_all_its_cases_need(self):
        b = r.case_blocks(self.suite)
        side = {
            c: {"load": l, "models": m, "hash": r.block_hash(b[c])}
            for c, l, m in [("S-F002", "light", ["sd15"]), ("S-F003", "heavy", ["ltx"])]
        }
        g = [x for x in r.groups(self.suite, side) if "S-F002" in x.cases][0]
        self.assertEqual((("ltx", "sd15"), "heavy", True), (g.need.models, g.need.load, g.need.known))


class Eligible(unittest.TestCase):
    REF = {"sd15": 5, "ltx": 160, "h3": 196}

    def test_unknown_needs_go_to_the_primary_only(self):
        n = r.Need(why_unknown="no requirements entry")
        self.assertEqual((True, ""), r.eligible(n, srv("lem", primary=True), fx("lem"), self.REF))
        self.assertEqual((False, "primary only: no requirements entry"), r.eligible(n, srv("mac"), fx("mac"), self.REF))

    def test_policy_and_facts(self):
        minid = srv("minid", heavy=False, max_model_gb=8)
        mini = srv("mini-ai", deny_models=("h3*",))
        lem = srv("lem", primary=True, downloads=True)
        cases = [
            (r.Need(load="none", known=True), minid, fx("minid"), True, ""),
            (r.Need(models=("sd15",), known=True), minid, fx("minid", [("sd15", 5)]), True, ""),
            (r.Need(models=("sd15",), known=True), minid, fx("minid"), False, "sd15 is not cached"),
            (
                r.Need(models=("ltx",), load="heavy", known=True),
                minid,
                fx("minid", [("ltx", 160)]),
                False,
                "heavy load",
            ),
            (r.Need(models=("ltx",), known=True), minid, fx("minid", [("ltx", 160)]), False, "ltx is 160 GB, over 8"),
            # a partial cache looks present: the deny list is what keeps H3 off
            (
                r.Need(models=("h3",), load="heavy", known=True),
                mini,
                fx("mini-ai", [("h3", 50)]),
                False,
                "h3 is denied here",
            ),
            (r.Need(models=("h3",), load="heavy", known=True), lem, fx("lem"), True, ""),
            (
                r.Need(assets=("qa-cast/a.wav",), known=True),
                minid,
                fx("minid"),
                False,
                "asset qa-cast/a.wav is not here",
            ),
        ]
        for need, s, f, ok, why in cases:
            self.assertEqual((ok, why), r.eligible(need, s, f, self.REF), (need, s.name))

    def test_the_server_says_what_a_workflow_lacks(self):
        need = r.Need(workflows=("templates/ltx2/two-stage",), known=True)
        missing = {
            "templates/ltx2/two-stage": {"missing": [{"repo": "ltx", "gb": 162.5, "blocked": False}], "error": ""}
        }
        blocked = {
            "templates/ltx2/two-stage": {"missing": [{"repo": "ltx", "gb": 162.5, "blocked": True}], "error": ""}
        }
        broken = {"templates/ltx2/two-stage": {"missing": [], "error": "workflow_path must name a workflow"}}
        ok = {"templates/ltx2/two-stage": {"missing": [], "error": ""}}
        self.assertEqual(
            (False, "ltx is not cached (162 GB to download)"),
            r.eligible(need, srv("mac"), fx("mac", workflows=missing), {}),
        )
        self.assertEqual(
            (True, ""), r.eligible(need, srv("lem", primary=True, downloads=True), fx("lem", workflows=missing), {})
        )
        self.assertIn(
            "licence-gated",
            r.eligible(need, srv("lem", primary=True, downloads=True), fx("lem", workflows=blocked), {})[1],
        )
        # one that can't be validated bare says nothing; the listed models decide
        self.assertEqual((True, ""), r.eligible(need, srv("mac"), fx("mac", workflows=broken), {}))
        with_model = r.Need(workflows=need.workflows, models=("ltx",), known=True)
        self.assertEqual(
            (False, "ltx is not cached"), r.eligible(with_model, srv("mac"), fx("mac", workflows=broken), {})
        )
        self.assertEqual((True, ""), r.eligible(need, srv("mac"), fx("mac", workflows=ok), {}))
        # validate's full size wins over a partial cache's
        self.assertEqual(162.5, r.reference_sizes([fx("a", [("ltx", 50)], workflows=missing)])["ltx"])


class Policy(unittest.TestCase):
    def test_facts_must_meet_policy(self):
        self.assertEqual([], facts.check(srv("lem", lanes=2), fx("lem", workers=2)))
        self.assertIn("2 lanes but 1 worker(s)", facts.check(srv("mac", lanes=2), fx("mac"))[0])
        bad = facts.check(Server(name="lem", host="lem", dir="~", backend="cuda", port=1, primary=True), fx("lem"))
        self.assertIn("the profile says cuda, the server says mps", bad[0])

    def test_gather_refuses_another_host(self):
        s = srv("minid")
        with self.assertRaises(facts.FactsError):
            facts.gather(
                s, "u", "t", health=lambda *_: {"status": "ok", "hostname": "lem"}, inventory=lambda *_: ({}, set())
            )
        with self.assertRaises(facts.FactsError):
            facts.gather(s, "u", "t", health=lambda *_: None)
        f = facts.gather(
            s,
            "u",
            "t",
            health=lambda *_: {"status": "ok", "hostname": "minid.lan", "device": "mps", "workers": [{"name": "M4"}]},
            inventory=lambda *_: ({"sd15": 5.1}, {"qa-cast/a.wav"}),
        )
        self.assertEqual((1, {"sd15": 5.1}), (len(f.workers), f.models))

    def test_the_profile_servers(self):
        p = load()
        lem, mini, minid = (p.server(n) for n in ("lem", "mini-ai", "minid"))
        self.assertEqual((2, True), (lem.lanes, lem.downloads))
        self.assertIn("MiniMaxAI/MiniMax-H3*", mini.deny_models)
        self.assertEqual((False, 8.0, False, True), (minid.heavy, minid.max_model_gb, minid.loop, minid.local))
        # R17: one gpu slot per loop server in phase 1; a server that names none gets 1
        self.assertEqual((1, 1, 1), (lem.loop_gpu_slots, mini.loop_gpu_slots, minid.loop_gpu_slots))


class Plan(unittest.TestCase):
    def test_assignment(self):
        with tempfile.TemporaryDirectory() as d:
            suite_file = Path(d, "regression-suite-x.md")
            suite_file.write_text(SUITE)
            b = r.case_blocks(suite_file)
            entry = lambda c, **kw: {**kw, "hash": r.block_hash(b[c])}
            side = {
                "S-F001": entry("S-F001", load="none"),
                "S-F002": entry("S-F002", load="light", models=["sd15"]),
                "S-F003": entry("S-F003", load="light", models=["sd15"]),
                "S-F004": entry("S-F004", load="heavy", models=["h3"]),
            }
            profile = load()
            profile.levels = [type(profile.levels[0])(name="x", file=str(suite_file))]
            sf = {
                "lem": fx("lem", [("sd15", 5), ("h3", 196)], workers=2),
                "mini-ai": fx("mini-ai", [("sd15", 5), ("h3", 50)]),
                "minid": fx("minid", [("sd15", 5)]),
            }
            p = fleet.plan_level(profile, "x", sf, side)
            where = {c: l.name for l in p.lanes for _, g in l.groups for c in g.cases}
            self.assertEqual(["lem-1", "lem-2", "mini-ai-1", "minid-1"], [l.name for l in p.lanes])
            self.assertTrue(where["S-F004"].startswith("lem-"), "H3 stays on lem")
            self.assertTrue(where["S-F005"].startswith("lem-"), "no entry: primary only")
            self.assertEqual(where["S-F002"], where["S-F003"], "a group shares a lane")
            self.assertEqual(5, len(where))
            # a server's first lane works in the level's own workspace; a second gets its own
            self.assertEqual("regression-x", p.lanes[3].workspace("regression-x"))
            self.assertEqual("regression-x-lem-2", p.lanes[1].workspace("regression-x"))

    def test_a_case_held_back_on_purpose_is_told_from_one_nothing_can_run(self):
        with tempfile.TemporaryDirectory() as d:
            profile = self.two_levels(d)
            b = r.case_blocks(profile.levels[0].file)
            side = {"S-F001": {"load": "light", "models": ["gone"], "hash": r.block_hash(b["S-F001"])}}
            lem, mini = profile.server("lem"), profile.server("mini-ai")
            # S-F002 and S-F003 are one group, of which only S-F002 is listed
            for s, skips in ((lem, ("S-F002", "S-F005")), (mini, ("S-F001",))):
                object.__setattr__(s, "regression_skip_cases", skips)
            object.__setattr__(lem, "downloads", False)
            p = fleet.plan_level(profile, "x", {"lem": fx("lem"), "mini-ai": fx("mini-ai")}, side)
            self.assertEqual(
                {"S-F001": False, "S-F002": False, "S-F005": True}, {g.cases[0]: held for g, _, held in p.unplaced}
            )
            text = fleet.render(p, "regression-x")
            self.assertIn("   held back S-F005: ", text)
            self.assertIn("   unplaced S-F002 S-F003: ", text)

    def two_levels(self, d):
        """A profile whose levels are x (SUITE) and y (one case, C-F001)."""
        suite_file, other = Path(d, "regression-suite-x.md"), Path(d, "regression-suite-y.md")
        suite_file.write_text(SUITE)
        other.write_text("# suite\n### C-F001 — elsewhere\nsteps\n")
        profile = load()
        level = type(profile.levels[0])
        profile.levels = [level(name="x", file=str(suite_file)), level(name="y", file=str(other))]
        return profile

    def test_regression_cases_narrow_the_plan_to_their_groups(self):
        with tempfile.TemporaryDirectory() as d:
            profile = self.two_levels(d)
            sf = {"lem": fx("lem", workers=2), "mini-ai": fx("mini-ai")}
            # S-F003 brings S-F002, whose output it reads; S-F005 has no group
            p = fleet.plan_level(profile, "x", sf, {}, cases=["S-F003", "S-F005", "C-F001"])
            where = {c: l.name for l in p.lanes for _, g in l.groups for c in g.cases}
            self.assertEqual(["S-F002", "S-F003", "S-F005"], sorted(where))
            self.assertEqual(where["S-F002"], where["S-F003"], "a group shares a lane")
            self.assertEqual(sorted(where), sorted(p.missing), "only the chosen cases are named as missing")
            self.assertFalse(p.skipped)
            self.assertIn(
                "== x: 3 cases on 3 lane(s) (REGRESSION_CASES: of the level's 5)", fleet.render(p, "regression-x")
            )
            # a level holding none of them places nothing and says so
            lanes = fleet.make_lanes(profile, sf)
            p = fleet.plan_level(profile, "x", sf, {}, lanes=lanes, cases=["C-F001"])
            self.assertTrue(p.skipped)
            self.assertEqual([], [g for l in lanes for g in l.groups])
            self.assertEqual(
                "== x: none of REGRESSION_CASES in regression-suite-x.md, skipping", fleet.render(p, "regression-x")
            )
            # without the knob, every case, and no note
            p = fleet.plan_level(profile, "x", sf, {})
            self.assertEqual(5, sum(len(g.cases) for l in p.lanes for _, g in l.groups))
            self.assertNotIn("REGRESSION_CASES", fleet.render(p, "regression-x"))

    def test_a_regression_case_in_none_of_the_runs_files_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            profile = self.two_levels(d)
            fleet.check_cases(profile, ["x", "y"], ["S-F003", "C-F001"])
            fleet.check_cases(profile, ["x"], [])
            with self.assertRaises(fleet.ProfileError) as e:  # C-F001 is in y's file, which a run of x leaves out
                fleet.check_cases(profile, ["x"], ["S-F003", "C-F001"])
            self.assertEqual("REGRESSION_CASES: C-F001 is in none of this run's suite files", str(e.exception))

    def test_a_fleet_drops_a_level_holding_none_of_the_cases(self):
        with tempfile.TemporaryDirectory() as d:
            f = _bare_fleet({})
            f.profile, f.sidecar, f.server_facts = self.two_levels(d), {}, {"lem": f.lanes[0].facts}
            f.levels, f.cases = ["x", "y"], ["S-F003"]
            f.suite_files, f.script, f.unplaced = {}, {}, []
            f.lanes[0].server = srv("lem", primary=True, regression_all=("x", "y"))
            f.profile.server = lambda name: f.lanes[0].server  # with `all`, a server runs its regression_all levels
            f.plan()
            self.assertEqual(["x"], f.levels)
            self.assertEqual(["S-F002", "S-F003"], [it.case for it in f.queues["lem-1"]])
            self.assertEqual(["x"], list(f.suite_files))
            self.assertTrue(any("y: none of REGRESSION_CASES in regression-suite-y.md, skipping" in s for s in f.said))

    def test_gather_all_reports_every_server_that_cant_join(self):
        profile = load()

        def gather(s, url, token):
            if s.name == "mini-ai":
                raise facts.FactsError("no dw server answering")
            return fx(s.name, workers=1)

        with self.assertRaises(Exception) as e:
            fleet.gather_all(
                profile, ["lem", "mini-ai", "minid"], environ={"DW_TOKEN": "t"}, gather=gather, validate=lambda *a: {}
            )
        msg = str(e.exception)
        self.assertIn("mini-ai: no dw server answering", msg)
        self.assertIn("lem: 2 lanes but 1 worker(s)", msg)
        self.assertNotIn("minid", msg)


class Durations(unittest.TestCase):
    def runs(self, *runs):
        import json

        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for i, cases in enumerate(runs):
            Path(d.name, f"2026101{i}-000000.json").write_text(json.dumps({"cases": cases}))
        return d.name

    def test_readings_are_primary_lane_seconds_from_cases_that_ran(self):
        runs = self.runs(
            {
                "A": {"server": "lem", "outcome": "pass", "secs": 60},
                "B": {"server": "mac", "outcome": "fail", "secs": 400},  # a 0.25 server: 100 on lem
                "C": {"server": "lem", "outcome": "skip", "secs": 5},  # took no case time
                "D": {"server": "gone", "outcome": "pass", "secs": 9},  # can't be normalised
                "E": {"server": "lem", "outcome": "pass"},  # an older run: no time kept
            },
            {"A": {"server": "lem", "outcome": "pass", "secs": 90}},
        )
        got = durations.readings(runs, {"lem": 1.0, "mac": 0.25})
        self.assertEqual({"A": [60, 90], "B": [100.0]}, got)

    def test_an_estimate_is_the_median_of_recent_readings(self):
        e = durations.Estimates({"A": [1000, 10, 20, 30, 40, 50], "B": [100]})
        self.assertEqual((30, 100), (e("A"), e("B")), "the oldest of six readings drops out")
        self.assertEqual(65, e("unmeasured"), "a case never measured: the median of those that were")
        self.assertEqual(1.0, durations.Estimates()("A"), "no history: every case the same")


class Weights(unittest.TestCase):
    def lanes2(self):
        lem = srv("lem", primary=True, lanes=2)
        return [fleet.Lane(server=lem, slot=i, facts=fx("lem")) for i in (1, 2)]

    def test_groups_are_weighed_by_time(self):
        """One long render and five quick probes: by count the render's lane
        also gets two probes; by time it gets none."""
        with tempfile.TemporaryDirectory() as d:
            suite_file = Path(d, "regression-suite-x.md")
            suite_file.write_text("# suite\n" + "".join(f"### S-F00{n} — case\nsteps\n\n" for n in range(1, 7)))
            b = r.case_blocks(suite_file)
            side = {c: {"load": "none", "hash": r.block_hash(b[c])} for c in b}
            profile = load()
            profile.levels = [type(profile.levels[0])(name="x", file=str(suite_file))]
            sf = {"lem": fx("lem", workers=2)}
            est = durations.Estimates({"S-F001": [600], **{f"S-F00{n}": [30] for n in range(2, 7)}})
            p = fleet.plan_level(profile, "x", sf, side, ["lem"], self.lanes2(), est)
            by_lane = [[c for _, g in l.groups for c in g.cases] for l in p.lanes]
            self.assertIn(["S-F001"], by_lane, "the render has a lane to itself")
            self.assertEqual((600, 150), tuple(sorted((l.load for l in p.lanes), reverse=True)))


class Running(unittest.TestCase):
    def test_the_gate_runs_an_exclusive_session_alone(self):
        import threading
        import time as t

        g, log = fleet.Gate(), []

        def ordinary(name):
            g.enter(False)
            log.append(f"{name}+")
            t.sleep(0.05)
            log.append(f"{name}-")
            g.leave(False)

        def exclusive():
            g.enter(True)
            log.append("X+")
            t.sleep(0.05)
            log.append("X-")
            g.leave(True)

        a = threading.Thread(target=ordinary, args=("a",))
        a.start()
        t.sleep(0.01)
        x = threading.Thread(target=exclusive)
        x.start()
        t.sleep(0.01)
        b = threading.Thread(target=ordinary, args=("b",))  # arrives while X waits: X goes first
        b.start()
        for th in (a, x, b):
            th.join()
        self.assertEqual(["a+", "a-", "X+", "X-", "b+", "b-"], log)

    def test_batches_split_at_exclusive_cases_and_levels(self):
        f = fleet.Fleet.__new__(fleet.Fleet)
        import threading

        f.mu, f.per, f.started_gids = threading.RLock(), 3, set()
        f.est = durations.Estimates()
        f.cv, f.busy, f.idle, f.min_batch = threading.Condition(f.mu), 0, 0, 1
        lane = fleet.Lane(server=srv("lem", primary=True), slot=1, facts=fx("lem"))
        f.lanes = [lane]
        f.servers = {"lem": type("S", (), {"down": False})()}
        it = lambda lv, c, x=False: fleet.Item(level=lv, case=c, gid=f"{lv}:{c}", exclusive=x)
        f.queues = {
            lane.name: [
                it("s", "A"),
                it("s", "B"),
                it("s", "P", True),
                it("s", "Q", True),  # exclusive cases share one exclusive session
                it("s", "C"),
                it("s", "D"),
                it("s", "E"),
                it("s", "F"),
                it("c", "G"),
            ]
        }
        batches = []
        while (b := f.take(lane)) is not None:
            batches.append([i.case for i in b])
            f.done()  # as a lane does after each batch
        self.assertEqual([["A", "B"], ["P", "Q"], ["C", "D", "E"], ["F"], ["G"]], batches)

    def fleet3(self, min_batch=3, queues=None, speeds=(1.0, 1.0, 0.25)):
        """lem-1, lem-2 and a slow mac lane, with single-case groups queued as given."""
        import threading

        f = fleet.Fleet.__new__(fleet.Fleet)
        f.mu = threading.RLock()
        f.cv, f.busy, f.idle, f.per, f.min_batch, f.started_gids = threading.Condition(f.mu), 0, 0, 8, min_batch, set()
        lem1 = fleet.Lane(server=srv("lem", primary=True, speed=speeds[0]), slot=1, facts=fx("lem"))
        lem2 = fleet.Lane(server=srv("lem", primary=True, speed=speeds[1]), slot=2, facts=fx("lem"))
        mac = fleet.Lane(server=srv("mac", speed=speeds[2]), slot=1, facts=fx("mac"))
        f.lanes = [lem1, lem2, mac]
        f.servers = {n: type("S", (), {"down": False})() for n in ("lem", "mac")}
        f.queues = {l.name: [] for l in f.lanes}
        f.case_need, f.group_need, f.ref = {}, {}, {}
        f.est = durations.Estimates()  # no history: every case the same
        f.case_state = f.event = lambda *a, **k: None
        for name, cases in (queues or {}).items():
            for c in cases:
                gid = f"smoke:{c}"
                f.case_need[c] = r.Need(load="none", known=True)
                f.group_need[gid] = ("smoke", r.Group(cases=[c], need=f.case_need[c]))
                f.queues[name].append(fleet.Item(level="smoke", case=c, gid=gid, exclusive=False))
        return f, lem1, lem2, mac

    def test_a_requeued_case_can_be_stolen(self):
        """On the first live fleet run a re-queued case's new group id was
        never registered, and every idle lane that looked for work to steal
        died on a KeyError."""
        f, lem1, lem2, mac = self.fleet3(min_batch=1)
        for c in ("S-F027", "S-F124"):
            f.case_need[c] = r.Need(load="none", known=True)
            self.assertTrue(f.requeue(fleet.Item(level="smoke", case=c, gid=f"smoke:{c}", exclusive=False), mac))
        owner = lem1 if f.queues[lem1.name] else lem2
        thief = lem2 if owner is lem1 else lem1
        self.assertEqual(1, len(f._take(thief) or []), "the other lem lane steals one")

    def test_requeue_goes_to_the_lane_with_the_least_time_left(self):
        f, lem1, lem2, mac = self.fleet3(min_batch=1, queues={"lem-1": ["S-F001"], "lem-2": ["S-F002", "S-F003"]})
        f.est = durations.Estimates({"S-F001": [900], "S-F002": [10], "S-F003": [10]})
        f.case_need["S-F009"] = r.Need(load="none", known=True)
        self.assertTrue(f.requeue(fleet.Item(level="smoke", case="S-F009", gid="smoke:S-F009", exclusive=False), mac))
        self.assertEqual("S-F009", f.queues["lem-2"][-1].case, "two short cases weigh less than one long one")

    def test_steals_are_worth_a_session(self):
        ids = [f"S-F{n:03d}" for n in range(1, 8)]
        # an equally fast victim keeps a full batch: 5 unstarted is under two batches of 3
        f, lem1, lem2, mac = self.fleet3(queues={"lem-1": ids[:5]})
        self.assertIsNone(f._take(lem2))
        # with 6 it gives up a full batch, from the end of its queue
        f, lem1, lem2, mac = self.fleet3(queues={"lem-1": ids[:6]})
        self.assertEqual(["S-F004", "S-F005", "S-F006"], [i.case for i in f._take(lem2)])
        self.assertEqual(ids[:3], [i.case for i in f.queues["lem-1"]])
        # a slower victim gives up one batch's worth
        f, lem1, lem2, mac = self.fleet3(queues={"mac-1": ids[:3]})
        self.assertEqual(3, len(f._take(lem1)))
        f, lem1, lem2, mac = self.fleet3(queues={"mac-1": ids[:2]})
        self.assertIsNone(f._take(lem1), "two cases aren't worth a session's setup")
        # started groups stay put
        f, lem1, lem2, mac = self.fleet3(queues={"lem-1": ids[:7]})
        f.started_gids = {f"smoke:{c}" for c in ids}
        self.assertIsNone(f._take(lem2))

    def test_batch_size_follows_speed_and_shrinks_while_lanes_idle(self):
        f = fleet.Fleet.__new__(fleet.Fleet)
        f.per, f.idle, f.min_batch = 8, 0, 3
        fast = fleet.Lane(server=srv("lem", primary=True), slot=1, facts=fx("lem"))
        slow = fleet.Lane(server=srv("minid", speed=0.25), slot=1, facts=fx("minid"))
        self.assertEqual((8, 3), (f.batch_cap(fast, 20), f.batch_cap(slow, 20)), "a slow lane: never under 3")
        f.idle = 3  # three lanes waiting: a lane takes its share of what's left, not under 3
        self.assertEqual((4, 3, 3), (f.batch_cap(fast, 16), f.batch_cap(fast, 7), f.batch_cap(fast, 1)))

    def test_results_and_skips_are_read_from_the_session(self):
        text = (
            "REGRESSION-RESULT: S-F001 pass\n- REGRESSION-RESULT: S-F002 fail #812\n"
            "REGRESSION-SKIP: S-F003 fixture qa-cast/x.wav\nREGRESSION-RESULT: S-F003 skip\n"
        )
        self.assertEqual(
            [("S-F001", "pass", ""), ("S-F002", "fail", "#812"), ("S-F003", "skip", "")],
            outcome.RESULT_RE.findall(text),
        )
        self.assertEqual(["S-F003"], outcome.SKIP_RE.findall(text))
        self.assertEqual("S-F004", fleet.CASE_RE.match("REGRESSION-CASE: S-F004").group(1))


class Outcomes(unittest.TestCase):
    def test_finish_downgrades_done_when_cases_are_unresolved(self):
        f = fleet_with_cases({"S-F001": "pass", "S-F002": "unreported"})
        self.assertEqual(f.finish("done"), "failed")
        self.assertEqual("failed", f.state.data["status"])
        self.assertEqual("failed", f.finish("done"), "a second finish reports what the first recorded")

    def test_finish_keeps_done_when_every_case_has_an_answer(self):
        f = fleet_with_cases({"S-F001": "pass", "S-F002": "fail", "S-F003": "skip", "S-F004": "unplaced"})
        self.assertEqual(f.finish("done"), "done")

    def test_guard_marks_the_batch_not_run_on_a_lane_crash(self):
        # lane_main raises RuntimeError: every case in its batch and queue ends "not run"
        f = fleet_with_lane_that_raises(RuntimeError("boom"))
        f._guard(f.lane_main, f.lanes[0])
        self.assertEqual({c["outcome"] for c in f.state.data["cases"].values()}, {"not run"})
        self.assertEqual([], f.queues[f.lanes[0].name])
        self.assertEqual("failed", f.finish("done"))

    def _settle(self, f, batch, text, log):
        last = Path(f.state.path.parent, "last")
        last.write_text(text + log)  # what a session leaves: its answers, then how it ended
        f.settle(f.lanes[0], batch, text + log, 0.25, last, label="regression:smoke.lem-1.1", model="m")

    def test_settle_requeues_an_unanswered_case_once(self):
        f = fleet_with_cases({"S-F001": "running", "S-F002": "next"})
        batch = [fleet.Item(level="smoke", case=c, gid=f"smoke:{c}", exclusive=False) for c in ("S-F001", "S-F002")]
        usage = "usage: turns=40 cost=$6.00\n"  # a budget cut-off still ends with its result
        self._settle(f, batch, "REGRESSION-RESULT: S-F001 pass\n", usage)
        cases = f.state.data["cases"]
        self.assertEqual(("pass", "queued"), (cases["S-F001"]["outcome"], cases["S-F002"]["outcome"]))
        self.assertEqual(["S-F002"], [i.case for i in f.queues["lem-1"]], "back on its own server")
        self.assertIn(
            "S-F002 had no answer (budget or turns ran out) on lem; queued on lem-1",
            [e["text"] for e in f.state.data["events"]],
        )
        again = f.queues["lem-1"].pop()
        self._settle(f, [again], "", usage)
        self.assertEqual("unreported", cases["S-F002"]["outcome"], "only once")
        self.assertEqual([], f.queues["lem-1"])
        ledger = {p.stem: p.read_text().splitlines() for p in f.results_root.glob("*.jsonl")}
        self.assertEqual({"S-F001": 1, "S-F002": 2}, {c: len(v) for c, v in ledger.items()}, "a line per session")
        self.assertEqual(
            ["unreported", "unreported"], [json.loads(l)["outcome"] for l in ledger["S-F002"]], "each session's own"
        )
        self.assertEqual("develop @ t", json.loads(ledger["S-F001"][0])["head"])

    def test_settle_survives_a_results_ledger_it_cannot_write(self):
        f = fleet_with_cases({"S-F001": "running"})
        f.results_root.write_text("a file, not a directory")
        batch = [fleet.Item(level="smoke", case="S-F001", gid="smoke:S-F001", exclusive=False)]
        self._settle(f, batch, "REGRESSION-RESULT: S-F001 pass\n", "usage: turns=3\n")
        self.assertEqual("pass", f.state.data["cases"]["S-F001"]["outcome"])
        self.assertTrue(any("could not record its results" in l for l in f.said), f.said)

    def test_an_aborted_session_hands_its_unanswered_cases_to_another_server(self):
        f = fleet_with_cases({"S-F001": "running", "S-F002": "next"})
        mac = fleet.Lane(server=srv("mac"), slot=1, facts=fx("mac"))
        f.lanes.append(mac)
        f.queues[mac.name] = []
        f.servers["mac"] = type("S", (), {"down": False})()
        batch = [fleet.Item(level="smoke", case=c, gid=f"smoke:{c}", exclusive=False) for c in ("S-F001", "S-F002")]
        self._settle(f, batch, "REGRESSION-RESULT: S-F001 pass\n", "REGRESSION-ABORT: no server\nusage: turns=3\n")
        self.assertEqual(["S-F002"], [i.case for i in f.queues["mac-1"]])
        self.assertEqual([], f.queues["lem-1"], "not back on the server that went away")
        self.assertEqual("mac", f.state.data["cases"]["S-F002"]["server"])

    def test_an_account_refusal_marks_the_batch_not_run_without_a_retry(self):
        f = fleet_with_cases({"S-F001": "running", "S-F002": "next"})
        batch = [fleet.Item(level="smoke", case=c, gid=f"smoke:{c}", exclusive=False) for c in ("S-F001", "S-F002")]
        refused = "usage: turns=1 duration=0s cost=$0\nresult: api_error Failed to authenticate: login expired\n"
        self._settle(f, batch, "", refused)
        cases = f.state.data["cases"]
        self.assertEqual(("not run", "not run"), (cases["S-F001"]["outcome"], cases["S-F002"]["outcome"]))
        self.assertEqual([], f.queues["lem-1"], "no retry: the next session would be turned away too")
        ledger = {p.stem: json.loads(p.read_text().splitlines()[-1])["outcome"] for p in f.results_root.glob("*.jsonl")}
        self.assertEqual({"S-F001": "not run", "S-F002": "not run"}, ledger)

    def test_halt_stops_every_lane_and_strands_the_queue_as_not_run(self):
        f = fleet_with_cases({c: "queued" for c in ("S-F001", "S-F002", "S-F003")})
        f.queues["lem-1"] = [
            fleet.Item(level="smoke", case=c, gid=f"smoke:{c}", exclusive=False) for c in ("S-F002", "S-F003")
        ]
        f.halt("[regression:smoke.lem-1.1] the account turned the session away: Failed to authenticate")
        self.assertEqual([], f.queues["lem-1"])
        self.assertEqual("not run", f.state.data["cases"]["S-F003"]["outcome"])
        self.assertIsNone(f.take(f.lanes[0]), "no lane takes another batch")
        self.assertTrue(any("stopping:" in l for l in f.said), f.said)
        f.halt("a second reason")
        self.assertIn("Failed to authenticate", f.halted, "the first reason stands")
        self.assertEqual("failed", f.finish("done"))

    def test_a_stealing_lane_seeds_the_level_it_steals(self):
        """A lane planned no case of a level gets one by stealing: it seeds
        that level's workspace before its first session there, once."""
        from unittest import mock

        f = fleet_with_cases({c: "queued" for c in ("S-F001", "S-F002", "S-F003")})
        lem2 = fleet.Lane(server=f.lanes[0].server, slot=2, facts=fx("lem"))
        f.lanes.append(lem2)
        f.queues[lem2.name] = []
        s = f.servers["lem"]
        s.url, s.token, s.rpfx, s.gate = "u", "t", "regression", fleet.Gate()
        f.suite_files = {"smoke": Path("regression-suite-smoke.md")}
        last = Path(f.state.path.parent, "last")
        last.write_text("usage: turns=2\n")
        sessions = []

        def run_session(lane, kind, level, instructions, label, on_line=None):
            sessions.append((lane.name, len(seeded)))
            return (
                "".join(f"REGRESSION-RESULT: {c} pass\n" for c in ("S-F001", "S-F002", "S-F003")),
                0.0,
                last,
                [(0, 1)],
            )

        f.run_session = run_session
        seeded = []
        with mock.patch.object(fleet.facts, "seed_workspace", lambda *a: seeded.append(a[2:]) or "ready"):
            stolen = f.take(lem2)
            f.done()
            self.assertTrue(stolen, "lem-2 steals from lem-1")
            f.run_batch(lem2, stolen, 1)
            self.assertEqual([("regression-smoke", "regression-smoke-lem-2")], seeded)
            self.assertEqual([("lem-2", 1)], sessions, "seeded before its session")
            f.run_batch(lem2, [fleet.Item(level="smoke", case="S-F001", gid="g", exclusive=False)], 2)
            f.run_batch(f.lanes[0], [fleet.Item(level="smoke", case="S-F002", gid="h", exclusive=False)], 1)
        self.assertEqual(1, len(seeded), "once per lane and level; a first lane works in the level's own")

    def test_case_seconds_exclude_retry_pause_and_rate_limit_sleep(self):
        """A case's time is its session's: it stops at the attempt's end, not
        when session.run returns. A retried batch (a rate limit slept through,
        a died or stopped session run again after its pause) keeps the times
        of the attempt that answered, when it alone reported the cases; one
        whose CASE lines span two attempts, or whose session died, keeps none,
        since those times would weigh the next plan wrong."""
        now = [1000.0]
        f = fleet_with_cases({"S-F001": "running", "S-F002": "next"})
        f.clock = lambda: now[0]
        s = f.servers["lem"]
        s.url, s.token, s.rpfx, s.gate = "u", "t", "regression", fleet.Gate()
        f.suite_files = {"smoke": Path("regression-suite-smoke.md")}
        last = Path(f.state.path.parent, "last")
        answers = "REGRESSION-RESULT: S-F001 pass\nREGRESSION-RESULT: S-F002 pass\n"

        def session(*attempts, log="usage: turns=2\n"):
            """run_session doing <attempts>, each [(seconds later, rendered line)];
            the clock then moves on 600s, as a rate-limit sleep or retry pause would."""

            def run_session(lane, kind, level, instructions, label, on_line=None):
                spans = []
                for steps in attempts:
                    start = now[0]
                    for dt, line in steps:
                        now[0] += dt
                        on_line(line)
                    spans.append((start, now[0]))
                    now[0] += 600
                last.write_text(log)
                return answers, 0.0, last, spans

            return run_session

        batch = lambda: [
            fleet.Item(level="smoke", case=c, gid=f"smoke:{c}", exclusive=False) for c in ("S-F001", "S-F002")
        ]
        one = [(1, "REGRESSION-CASE: S-F001"), (10, "REGRESSION-CASE: S-F002"), (25, "usage: turns=2")]
        f.run_session = session(one)
        f.run_batch(f.lanes[0], batch(), 1)
        cases = f.state.data["cases"]
        self.assertEqual((10.0, 25.0), (cases["S-F001"]["secs"], cases["S-F002"]["secs"]))
        timed = lambda: {c: d.pop("secs") for c, d in cases.items() if "secs" in d}
        timed()
        # a $0 rate-limit turn-away, then the attempt that ran the cases: its times stand
        f.run_session = session([(1, "rate-limit: status=rejected"), (2, "usage: turns=1")], one)
        f.run_batch(f.lanes[0], batch(), 2)
        self.assertEqual({"S-F001": 10.0, "S-F002": 25.0}, timed(), "the answering attempt's times are kept")
        # a watchdog-stopped first attempt that never reached a case: the same
        f.run_session = session([(5, "> mcp__dw__get_health {}")], one)
        f.run_batch(f.lanes[0], batch(), 3)
        self.assertEqual({"S-F001": 10.0, "S-F002": 25.0}, timed())
        # CASE lines in both attempts: no times
        f.run_session = session([(1, "REGRESSION-CASE: S-F001"), (5, "rate-limit: status=rejected")], one)
        f.run_batch(f.lanes[0], batch(), 4)
        self.assertEqual({}, timed(), "cases reported across two attempts keep no times")
        # a session that died (no result line): no times
        f.run_session = session(one, log="")
        f.run_batch(f.lanes[0], batch(), 5)
        self.assertEqual({}, timed(), "a died session keeps no times")

    def test_main_exits_1_on_a_failed_run_or_a_failing_case(self):
        from unittest import mock

        for status, outcomes, args, rc in (
            ("done", {"S-F001": "pass"}, [], 0),
            ("done", {"S-F001": "fail"}, [], 1),
            ("done", {"S-F001": "fail"}, ["--allow-failures"], 0),
            ("failed", {"S-F001": "pass"}, ["--allow-failures"], 1),
        ):
            f = fleet_with_cases(outcomes)
            f.plan = f.setup = lambda: None
            f.run = lambda f=f, status=status: f.finish(status)
            with (
                mock.patch.object(fleet, "Fleet", lambda *a, f=f, **k: f),
                mock.patch.object(fleet, "gather_all", lambda *a, **k: {}),
                mock.patch.object(fleet.requirements, "load_sidecar", lambda: {}),
                mock.patch.object(fleet.session, "stop_on_sigterm", lambda: None),
            ):
                self.assertEqual(rc, fleet.main([*args, "smoke"]), (status, outcomes, args))


class SessionRun(unittest.TestCase):
    def test_run_returns_each_attempt_span(self):
        """A died session is retried after its pause; run reports both
        attempts' spans, the pause between them in neither."""
        from unittest import mock

        from harness import session

        now, said = [0.0], []
        log = type("L", (), {"say": staticmethod(said.append), "append": staticmethod(lambda t: None)})()

        def attempt(*a, **k):
            now[0] += 7
            return 1  # no result: died

        def sleep(secs):
            now[0] += secs

        env = type("E", (), {"label": "m", "apply": staticmethod(lambda e: e)})()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(session, "_attempt", attempt):
            got = session.run(
                "l",
                "n",
                d,
                Path(d, "p"),
                "x",
                [],
                model_env=env,
                session_env={},
                logs=d,
                last=str(Path(d, "last")),
                log=log,
                retry_pause=30,
                sleep=sleep,
                clock=lambda: now[0],
            )
        self.assertEqual([(0.0, 7.0), (37.0, 44.0)], got)


class Watchdog(unittest.TestCase):
    LIMITS = {"SESSION_STALL_SECS": 900, "SESSION_TOOL_STALL_SECS": 2400, "SESSION_REJECTED_STALL_SECS": 120}

    def dog(self, **limits):
        from harness import session

        class Proc:
            killed = False

            def poll(self):
                return 0 if self.killed else None

        now = [0.0]
        d = session.Watchdog(
            Proc(),
            lambda m: None,
            clock=lambda: now[0],
            limits={**self.LIMITS, **limits},
            kill=lambda p: setattr(p, "killed", True),
            watch=False,
        )
        return d, now

    def test_quiet_limits_depend_on_what_the_session_is_doing(self):
        d, now = self.dog()
        d.saw("> mcp__dw__wait_for_job {}")
        now[0] = 1900
        self.assertFalse(d.check(), "a tool call may block for 30 minutes")
        d.saw("< 120 chars")
        now[0] = 1900 + 800
        self.assertFalse(d.check())
        now[0] = 1900 + 901
        self.assertTrue(d.check(), "the model's turn, quiet for 15 minutes: stalled")
        self.assertIn("on the model's turn", d.killed)
        self.assertTrue(d.proc.killed)

    def test_a_rejected_limit_then_silence_is_stopped_soon(self):
        d, now = self.dog()
        d.saw("rate-limit: status=rejected type=five_hour overage=true resets=x resets_epoch=1")
        now[0] = 119
        self.assertFalse(d.check())
        now[0] = 121
        self.assertTrue(d.check(), "stopped, so the driver sleeps until the reset and retries")
        d, now = self.dog()
        d.saw("rate-limit: status=rejected type=five_hour overage=true resets=x resets_epoch=1")
        d.saw("· ctx=1k out=1")  # the model answered after all
        now[0] = 500
        self.assertFalse(d.check())

    def test_zero_turns_a_limit_off(self):
        d, now = self.dog(SESSION_STALL_SECS=0)
        now[0] = 10**6
        self.assertFalse(d.check())


if __name__ == "__main__":
    unittest.main()


class ServerRunEnv(unittest.TestCase):
    """A fleet session gets what the web UI runner reads, as a regression
    session does: without DW_URL and the MCP config path, tools/ui-check fails
    closed and every UI case is skipped (found at 0.21.0 release prep)."""

    def test_the_session_env_names_the_server_and_its_mcp_config(self):
        from unittest import mock

        profile = {"mcp.name": "dw", "clones.plugin": "/tmp/plugin", "mcp.deny_tools": ()}
        with tempfile.TemporaryDirectory() as d:
            owner = type(
                "F",
                (),
                {
                    "logs": Path(d),
                    "ticket_repo": "o/r",
                    "profile": type("P", (), {"get": staticmethod(lambda k, default=None: profile.get(k, default))})(),
                },
            )()
            facts_ = type("X", (), {"device": "cuda", "hostname": "lem"})()
            with (
                mock.patch.object(fleet, "resolve_url", lambda s: "http://lem:8765"),
                mock.patch.object(fleet, "resolve_token", lambda s: "t"),
                mock.patch.object(fleet.session, "mcp_config", lambda name, url, token: "/x/mcp.json"),
            ):
                run = fleet.ServerRun(owner, srv("lem", primary=True), facts_)
        self.assertEqual("http://lem:8765", run.session_env["DW_URL"])
        self.assertEqual("/x/mcp.json", run.session_env["HARNEST_MCP_CONFIG"])
        self.assertEqual("/x/mcp.json", run.flags[run.flags.index("--mcp-config") + 1])

    def run_at(self, environ):
        from unittest import mock

        profile = {"mcp.name": "dw", "clones.plugin": "/tmp/plugin", "mcp.deny_tools": ()}
        with tempfile.TemporaryDirectory() as d:
            owner = type(
                "F",
                (),
                {
                    "logs": Path(d),
                    "ticket_repo": "o/r",
                    "profile": type("P", (), {"get": staticmethod(lambda k, default=None: profile.get(k, default))})(),
                },
            )()
            facts_ = type("X", (), {"device": "cuda", "hostname": "lem"})()
            with (
                mock.patch.dict(os.environ, environ),
                mock.patch.object(fleet, "resolve_url", lambda s: "http://lem:8765"),
                mock.patch.object(fleet, "resolve_token", lambda s: "t"),
                mock.patch.object(fleet.session, "mcp_config", lambda name, url, token: "/x/mcp.json"),
            ):
                return fleet.ServerRun(owner, srv("lem", primary=True), facts_)

    def test_consumer_plugin_tree_under_agent_root(self):
        run = self.run_at({"AGENT_USERS": "consumer", "AGENT_ROOT": "/srv/h"})
        self.assertEqual(Path("/srv/h/plugins/lem"), run.plugin_tree)
        self.assertEqual("/srv/h/plugins/lem/plugins/dw", run.flags[run.flags.index("--plugin-dir") + 1])
        self.assertTrue(run.exported)

    def test_off_the_plugin_tree_is_the_worktree(self):
        run = self.run_at({"AGENT_USERS": "0"})
        self.assertEqual(Path("/tmp/plugin"), run.plugin_tree)
        self.assertFalse(run.exported)

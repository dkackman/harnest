"""harness/rotation.py: fleet --rotate's slice of an over-budget level (harnest#408)."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness import durations, rotation
from harness.drivers import fleet

SUITE = """# x
## Fixtures
none
### C-F001 — one
steps
### C-F002 — two
steps
### C-F003 — three, script-run
runner: script
### C-F004 — four
steps
### C-F005 — five
steps
"""


def row(case, ts, outcome="pass"):
    return json.dumps({"ts": ts, "case": case, "outcome": outcome}) + "\n"


class Rotation(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.root = Path(self.d.name)
        self.suite = self.root / "regression-suite-complete.md"
        self.suite.write_text(SUITE)
        self.results = self.root / "results"
        (self.results / "mini-ai").mkdir(parents=True)
        self.cases = self.root / "cases"
        self.cases.mkdir()
        (self.cases / "C-F003.json").write_text("{}")

    def tearDown(self):
        self.d.cleanup()

    def test_budget_minutes_from_the_knob_else_run_curate_defaults(self):
        self.assertEqual(60.0, rotation.budget_minutes("complete", {}))
        self.assertEqual(15.0, rotation.budget_minutes("security", {}))
        self.assertEqual(30.0, rotation.budget_minutes("model-specific", {"CURATE_BUDGET_MODEL_SPECIFIC": "30 9"}))
        self.assertIsNone(rotation.budget_minutes("nightly-x", {}))
        self.assertIsNone(rotation.budget_minutes("complete", {"CURATE_BUDGET_COMPLETE": "lots"}))

    def test_defaults_match_run_curate(self):
        text = (Path(__file__).resolve().parents[2] / "run-curate.sh").read_text()
        for level, value in rotation.BUDGET_DEFAULTS.items():
            knob = "CURATE_BUDGET_" + level.upper().replace("-", "_")
            self.assertIn(f'"${{{knob}:-{value}}}"', text, level)

    def test_last_runs_takes_the_latest_answer_on_any_server(self):
        (self.results / "C-F001.jsonl").write_text(row("C-F001", "2026-11-01") + row("C-F001", "2026-12-01", "not run"))
        (self.results / "mini-ai" / "C-F001.jsonl").write_text(row("C-F001", "2026-11-05", "skip"))
        (self.results / "C-F002.jsonl").write_text(row("C-F002", "2026-11-03", "unreported") + "not json\n")
        last = rotation.last_runs(self.results)
        self.assertEqual({"C-F001": "2026-11-05"}, last, "not run and unreported are not runs")

    def test_pick_takes_never_run_then_oldest_until_the_budget(self):
        ids = ["A", "B", "C", "D", "E"]
        last = {"A": "2026-11-09", "B": "2026-11-01", "D": "2026-11-05"}  # C and E never ran
        est = durations.Estimates({"A": [10], "B": [10], "C": [10], "D": [10], "E": [10]})
        chosen, used = rotation.pick(ids, last, est, 30)
        self.assertEqual(["B", "C", "E"], chosen, "never run (suite order), then the oldest; listed in suite order")
        self.assertEqual(30, used)

    def test_pick_skips_a_case_too_big_for_what_is_left_and_always_takes_one(self):
        est = durations.Estimates({"A": [50], "B": [5], "C": [5]})
        chosen, _ = rotation.pick(["A", "B", "C"], {"A": "1", "B": "2", "C": "3"}, est, 12)
        self.assertEqual(["A"], chosen, "the first is taken even past the budget")
        chosen, _ = rotation.pick(["A", "B", "C"], {"A": "3", "B": "1", "C": "2"}, est, 12)
        self.assertEqual(["B", "C"], chosen, "A no longer fits after B and C")

    def test_plan_keeps_script_cases_and_runs_a_level_that_fits_whole(self):
        est = durations.Estimates({c: [600] for c in ("C-F001", "C-F002", "C-F004", "C-F005")})
        (self.results / "C-F001.jsonl").write_text(row("C-F001", "2026-11-01"))
        (self.results / "C-F002.jsonl").write_text(row("C-F002", "2026-11-02"))
        (self.results / "C-F004.jsonl").write_text(row("C-F004", "2026-11-04"))
        env = {"CURATE_BUDGET_COMPLETE": "20 5"}  # 1200 s: two of the four agent cases
        [s] = rotation.plan(["complete"], {"complete": self.suite}, est, self.results, self.cases, env)
        self.assertTrue(s.rotated)
        self.assertEqual(["C-F001", "C-F003", "C-F005"], s.chosen, "never-run C-F005, oldest C-F001, the script case")
        self.assertIn("rotate complete: 3 of 5 cases", s.line())
        self.assertIn("every case once in about 2 runs", s.line())
        self.assertIn("1 never run; the oldest last ran 2026-11-01", s.line())
        [s] = rotation.plan(["complete"], {"complete": self.suite}, est, self.results, self.cases, {})
        self.assertFalse(s.rotated, "40 min fits complete's default 60")
        self.assertEqual(5, len(s.chosen))
        self.assertIn("rotate complete: every case (5", s.line())


class Main(unittest.TestCase):
    def test_rotate_refuses_named_cases(self):
        with mock.patch.dict(os.environ, {"REGRESSION_CASES": "S-F001"}), mock.patch.object(fleet, "err") as e:
            self.assertEqual(1, fleet.main(["--rotate", "smoke"]))
        self.assertIn("unset REGRESSION_CASES", e.call_args[0][0])


if __name__ == "__main__":
    unittest.main()

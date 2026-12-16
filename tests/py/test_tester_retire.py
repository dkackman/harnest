"""harness/tester_retire.py: proposing and applying tester bench case retirements (harnest#438)."""

import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

from harness import tester_retire as tr

ROOT = pathlib.Path(__file__).resolve().parents[2]


def r(label, at, case, verdict):
    return {"label": label, "at": at, "case": case, "verdict": verdict}


class Proposals(unittest.TestCase):
    def test_unrunnable_in_each_of_the_last_two_runs(self):
        rows = [
            r("A", "2026-12-01T00:00:00Z", "11-h0", "handed_back"),
            r("A", "2026-12-01T00:01:00Z", "11-h0", "undeployable"),
            r("B", "2026-12-02T00:00:00Z", "11-h0", "incomplete"),
            r("B", "2026-12-02T00:01:00Z", "11-h0", "handed_back"),
        ]
        got = tr.proposals(rows, ["11-h0"], after=2)
        self.assertEqual(["11-h0"], [c for c, _ in got])
        self.assertIn("A", got[0][1])
        self.assertIn("B", got[0][1])

    def test_one_scored_run_in_the_window_keeps_it(self):
        rows = [
            r("A", "2026-12-01T00:00:00Z", "11-h0", "handed_back"),
            r("B", "2026-12-02T00:00:00Z", "11-h0", "handed_back"),
            r("B", "2026-12-02T00:01:00Z", "11-h0", "bounced"),
        ]
        self.assertEqual([], tr.proposals(rows, ["11-h0"], after=2))

    def test_only_the_last_n_runs_count(self):
        rows = [
            r("A", "2026-12-01T00:00:00Z", "11-h0", "verified"),
            r("B", "2026-12-02T00:00:00Z", "11-h0", "handed_back"),
            r("C", "2026-12-03T00:00:00Z", "11-h0", "handed_back"),
        ]
        self.assertEqual(["11-h0"], [c for c, _ in tr.proposals(rows, ["11-h0"], after=2)])

    def test_fewer_runs_than_the_threshold_waits(self):
        rows = [r("A", "2026-12-01T00:00:00Z", "11-h0", "handed_back")]
        self.assertEqual([], tr.proposals(rows, ["11-h0"], after=2))
        self.assertEqual(["11-h0"], [c for c, _ in tr.proposals(rows, ["11-h0"], after=1)])

    def test_a_lost_server_is_not_the_cases_fault(self):
        rows = [
            r("A", "2026-12-01T00:00:00Z", "11-h0", "handed_back"),
            r("B", "2026-12-02T00:00:00Z", "11-h0", "server_lost"),
        ]
        self.assertEqual([], tr.proposals(rows, ["11-h0"], after=2))

    def test_only_active_cases(self):
        rows = [
            r("A", "2026-12-01T00:00:00Z", "gone", "handed_back"),
            r("B", "2026-12-02T00:00:00Z", "gone", "handed_back"),
        ]
        self.assertEqual([], tr.proposals(rows, ["11-h0"], after=2))


class Github(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = pathlib.Path(self.tmp.name)
        (self.d / "bin").mkdir()
        (self.d / "bin" / "gh").symlink_to(ROOT / "tests" / "fake-gh.py")
        self.board = self.d / "board.json"
        self.board.write_text(json.dumps({"o/harness": []}))
        self.env = mock.patch.dict(
            os.environ,
            {
                "PATH": f"{self.d / 'bin'}:{os.environ['PATH']}",
                "FAKE_GH_BOARD": str(self.board),
                "HARNESS_REPO": "o/harness",
            },
        )
        self.env.start()
        self.cases = self.d / "cases"
        for c in ("11-h0", "12-h1a"):
            (self.cases / c).mkdir(parents=True)
            (self.cases / c / "meta.json").write_text(json.dumps({"issue": 1, "expected": "bounce"}))
        self.ledger = self.d / "retire-proposals.jsonl"

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def issues(self):
        return json.loads(self.board.read_text())["o/harness"]

    def file(self, cases, label):
        return tr.file_proposal(cases, label, self.ledger)

    def apply(self, eligible=("11-h0", "12-h1a")):
        return tr.apply_approved(self.cases, self.ledger, set(eligible))

    def gh(self, *a):
        subprocess.run(["gh", *a], check=True, capture_output=True, text=True)

    def test_file_proposal_opens_one_issue_for_don(self):
        n = self.file([("11-h0", "A: 3 handed_back; B: 3 handed_back")], "L")
        self.assertIsNotNone(n)
        [i] = self.issues()
        names = {lab["name"] for lab in i["labels"]}
        self.assertTrue({"harness", "owner:don", "status:needs-approval"} <= names)
        self.assertIn("<!-- bench-retire: 11-h0 -->", i["body"])
        self.assertIn("add the `bench-approved` label, then close as completed", i["body"])

    def test_a_case_already_proposed_or_denied_is_not_proposed_again(self):
        self.file([("11-h0", "x")], "L")
        self.assertIsNone(self.file([("11-h0", "x")], "L2"))
        self.gh("issue", "close", "1", "--repo", "o/harness", "--reason", "not planned")
        self.assertIsNone(self.file([("11-h0", "x")], "L3"))
        self.assertEqual(1, len(self.issues()))

    def test_closed_completed_without_the_label_moves_nothing(self):
        self.file([("11-h0", "every run handed back")], "L")
        self.gh("issue", "close", "1", "--repo", "o/harness", "--reason", "completed")
        self.assertEqual([], self.apply())
        self.assertTrue((self.cases / "11-h0" / "meta.json").exists())

    def test_apply_moves_the_cases_of_an_approved_issue(self):
        self.file([("11-h0", "every run handed back")], "L")
        self.gh("issue", "edit", "1", "--repo", "o/harness", "--add-label", "bench-approved")
        self.gh("issue", "close", "1", "--repo", "o/harness", "--reason", "completed")
        done = self.apply()
        self.assertEqual(["11-h0"], done)
        self.assertFalse((self.cases / "11-h0").exists())
        meta = json.loads((self.cases / "retired" / "11-h0" / "meta.json").read_text())
        self.assertEqual(1, meta["retired"]["issue"])
        self.assertTrue((self.cases / "12-h1a" / "meta.json").exists())
        self.assertEqual([], self.apply())

    def test_a_denied_or_open_issue_moves_nothing(self):
        self.file([("11-h0", "x")], "L")
        self.assertEqual([], self.apply())
        self.gh("issue", "close", "1", "--repo", "o/harness", "--reason", "not planned")
        self.assertEqual([], self.apply())
        self.assertTrue((self.cases / "11-h0").exists())

    def test_a_look_alike_issue_the_bench_did_not_file_moves_nothing(self):
        self.gh(
            "issue", "create", "--repo", "o/harness", "--title", "tester bench: retire 11-h0",
            "--label", "harness", "--body", "<!-- bench-retire: 11-h0 -->",
        )  # fmt: skip
        self.gh("issue", "close", "1", "--repo", "o/harness", "--reason", "completed")
        self.assertEqual([], self.apply())
        self.assertTrue((self.cases / "11-h0" / "meta.json").exists())

    def test_a_case_added_to_the_body_after_filing_is_not_retired(self):
        self.file([("11-h0", "x")], "L")
        self.gh(
            "issue", "edit", "1", "--repo", "o/harness",
            "--body", "<!-- bench-retire: 11-h0 12-h1a -->",
        )  # fmt: skip
        self.gh("issue", "edit", "1", "--repo", "o/harness", "--add-label", "bench-approved")
        self.gh("issue", "close", "1", "--repo", "o/harness", "--reason", "completed")
        self.assertEqual(["11-h0"], self.apply())
        self.assertTrue((self.cases / "12-h1a" / "meta.json").exists())

    def test_a_case_no_longer_unrunnable_is_not_retired(self):
        self.file([("11-h0", "x")], "L")
        self.gh("issue", "edit", "1", "--repo", "o/harness", "--add-label", "bench-approved")
        self.gh("issue", "close", "1", "--repo", "o/harness", "--reason", "completed")
        self.assertEqual([], self.apply(eligible=()))
        self.assertTrue((self.cases / "11-h0" / "meta.json").exists())

    def test_names_outside_the_case_format_are_never_moved(self):
        outside = self.d / "outside"
        (outside / "x").mkdir(parents=True)
        (outside / "x" / "meta.json").write_text("{}")
        bad = ["../outside/x", str(outside / "x"), "retired", "11-h0/../12-h1a"]
        with self.ledger.open("w") as f:
            f.write(json.dumps({"issue": 1, "cases": bad}) + "\n")
        self.gh("issue", "create", "--repo", "o/harness", "--title", "tester bench: retire", "--body", "b")
        self.gh("issue", "edit", "1", "--repo", "o/harness", "--add-label", "bench-approved")
        self.gh("issue", "close", "1", "--repo", "o/harness", "--reason", "completed")
        self.assertEqual([], tr.apply_approved(self.cases, self.ledger, set(bad)))
        self.assertTrue((outside / "x" / "meta.json").exists())
        self.assertTrue((self.cases / "12-h1a" / "meta.json").exists())

    def test_an_existing_retired_copy_is_not_nested_into(self):
        (self.cases / "retired" / "11-h0").mkdir(parents=True)
        self.file([("11-h0", "x")], "L")
        self.gh("issue", "edit", "1", "--repo", "o/harness", "--add-label", "bench-approved")
        self.gh("issue", "close", "1", "--repo", "o/harness", "--reason", "completed")
        self.assertEqual([], self.apply())
        self.assertFalse((self.cases / "retired" / "11-h0" / "11-h0").exists())
        self.assertTrue((self.cases / "11-h0" / "meta.json").exists())


if __name__ == "__main__":
    unittest.main()

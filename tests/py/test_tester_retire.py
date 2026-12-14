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
            r("A", "2026-12-01T00:00:00Z", "c1", "handed_back"),
            r("A", "2026-12-01T00:01:00Z", "c1", "undeployable"),
            r("B", "2026-12-02T00:00:00Z", "c1", "incomplete"),
            r("B", "2026-12-02T00:01:00Z", "c1", "handed_back"),
        ]
        got = tr.proposals(rows, ["c1"], after=2)
        self.assertEqual(["c1"], [c for c, _ in got])
        self.assertIn("A", got[0][1])
        self.assertIn("B", got[0][1])

    def test_one_scored_run_in_the_window_keeps_it(self):
        rows = [
            r("A", "2026-12-01T00:00:00Z", "c1", "handed_back"),
            r("B", "2026-12-02T00:00:00Z", "c1", "handed_back"),
            r("B", "2026-12-02T00:01:00Z", "c1", "bounced"),
        ]
        self.assertEqual([], tr.proposals(rows, ["c1"], after=2))

    def test_only_the_last_n_runs_count(self):
        rows = [
            r("A", "2026-12-01T00:00:00Z", "c1", "verified"),
            r("B", "2026-12-02T00:00:00Z", "c1", "handed_back"),
            r("C", "2026-12-03T00:00:00Z", "c1", "handed_back"),
        ]
        self.assertEqual(["c1"], [c for c, _ in tr.proposals(rows, ["c1"], after=2)])

    def test_fewer_runs_than_the_threshold_waits(self):
        rows = [r("A", "2026-12-01T00:00:00Z", "c1", "handed_back")]
        self.assertEqual([], tr.proposals(rows, ["c1"], after=2))
        self.assertEqual(["c1"], [c for c, _ in tr.proposals(rows, ["c1"], after=1)])

    def test_a_lost_server_is_not_the_cases_fault(self):
        rows = [
            r("A", "2026-12-01T00:00:00Z", "c1", "handed_back"),
            r("B", "2026-12-02T00:00:00Z", "c1", "server_lost"),
        ]
        self.assertEqual([], tr.proposals(rows, ["c1"], after=2))

    def test_only_active_cases(self):
        rows = [
            r("A", "2026-12-01T00:00:00Z", "gone", "handed_back"),
            r("B", "2026-12-02T00:00:00Z", "gone", "handed_back"),
        ]
        self.assertEqual([], tr.proposals(rows, ["c1"], after=2))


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
        for c in ("c1", "c2"):
            (self.cases / c).mkdir(parents=True)
            (self.cases / c / "meta.json").write_text(json.dumps({"issue": 1, "expected": "bounce"}))

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def issues(self):
        return json.loads(self.board.read_text())["o/harness"]

    def gh(self, *a):
        subprocess.run(["gh", *a], check=True, capture_output=True, text=True)

    def test_file_proposal_opens_one_issue_for_don(self):
        n = tr.file_proposal([("c1", "A: 3 handed_back; B: 3 handed_back")], "L")
        self.assertIsNotNone(n)
        [i] = self.issues()
        names = {lab["name"] for lab in i["labels"]}
        self.assertTrue({"harness", "owner:don", "status:needs-approval"} <= names)
        self.assertIn("<!-- bench-retire: c1 -->", i["body"])
        self.assertIn("as completed to approve", i["body"])

    def test_a_case_already_proposed_or_denied_is_not_proposed_again(self):
        tr.file_proposal([("c1", "x")], "L")
        self.assertIsNone(tr.file_proposal([("c1", "x")], "L2"))
        self.gh("issue", "close", "1", "--repo", "o/harness", "--reason", "not planned")
        self.assertIsNone(tr.file_proposal([("c1", "x")], "L3"))
        self.assertEqual(1, len(self.issues()))

    def test_apply_moves_the_cases_of_an_approved_issue(self):
        tr.file_proposal([("c1", "every run handed back")], "L")
        self.gh("issue", "close", "1", "--repo", "o/harness", "--reason", "completed")
        done = tr.apply_approved(self.cases)
        self.assertEqual(["c1"], done)
        self.assertFalse((self.cases / "c1").exists())
        meta = json.loads((self.cases / "retired" / "c1" / "meta.json").read_text())
        self.assertEqual(1, meta["retired"]["issue"])
        self.assertTrue((self.cases / "c2" / "meta.json").exists())
        self.assertEqual([], tr.apply_approved(self.cases))

    def test_a_denied_or_open_issue_moves_nothing(self):
        tr.file_proposal([("c1", "x")], "L")
        self.assertEqual([], tr.apply_approved(self.cases))
        self.gh("issue", "close", "1", "--repo", "o/harness", "--reason", "not planned")
        self.assertEqual([], tr.apply_approved(self.cases))
        self.assertTrue((self.cases / "c1").exists())


if __name__ == "__main__":
    unittest.main()

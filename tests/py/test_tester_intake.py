"""harness/tester_intake.py: proposing new tester bench cases for Don's approval (harnest#438)."""

import contextlib
import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from harness import tester_intake as ti


def c(n, k=0, expected="bounce"):
    return ti.Candidate(n, k, expected, "mini-ai", None, f"title {n}")


class Intake(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.ledger = self.dir / "intake-proposals.jsonl"

    def test_an_entry_already_listed_or_proposed_is_not_proposed(self):
        entries = self.dir / "entries.tsv"
        entries.write_text("issue\thandoff\texpected\tnote\n1634\t0\tbounce\tbounced\n")
        self.ledger.write_text(
            json.dumps({"issue": 9, "lines": ["1700\t0\tbounce\tx"], "kind": "bad", "scanned_to": "2026-12-14"})
            + "\n"
            + json.dumps({"issue": 8, "lines": ["1701\t0\tbounce\tx"], "kind": "bad", "scanned_to": "2026-12-14"})
            + "\n"
        )
        issues = [
            {"number": 9, "state": "OPEN", "stateReason": None},
            {"number": 8, "state": "CLOSED", "stateReason": "NOT_PLANNED"},
        ]
        cands = [c(1634), c(1700), c(1701), c(1702)]
        got = ti.pick_new(cands, entries, self.ledger, issues)
        self.assertEqual(["1702-h0"], [f"{x.issue}-h{x.handoff}" for x in got])

    def test_any_recorded_proposal_blocks_whatever_its_state(self):
        self.ledger.write_text(json.dumps({"issue": 9, "lines": ["1700\t0\tbounce\tx"], "kind": "bad"}) + "\n")
        for state, reason in (("CLOSED", "COMPLETED"), ("OPEN", None), ("CLOSED", "NOT_PLANNED")):
            issues = [{"number": 9, "state": state, "stateReason": reason}]
            got = ti.pick_new([c(1700)], self.dir / "none.tsv", self.ledger, issues)
            self.assertEqual([], got, state)
        # a ledger line whose issue the lookup no longer lists still blocks
        self.assertEqual([], ti.pick_new([c(1700)], self.dir / "none.tsv", self.ledger, []))

    def test_an_unparseable_gh_reply_raises_naming_the_output(self):
        with mock.patch.object(ti, "_gh", return_value="something odd\n"):
            with self.assertRaises(RuntimeError) as cm:
                ti.file_intake([c(1702)], "bad", "2026-12-15", self.ledger)
        self.assertIn("something odd", str(cm.exception))

    def test_good_sample_keeps_the_ratio_and_cap(self):
        good = [c(n, 0, "verify") for n in range(100, 120)]
        self.assertEqual([], ti.sample_good(good, 15, 10, 3, "2026-12"))
        self.assertEqual(2, len(ti.sample_good(good, 18, 10, 3, "2026-12")))
        self.assertEqual(3, len(ti.sample_good(good, 30, 10, 3, "2026-12")))
        a = ti.sample_good(good, 30, 10, 3, "2026-12")
        self.assertEqual(a, ti.sample_good(good, 30, 10, 3, "2026-12"))
        self.assertEqual(2, len(ti.sample_good(good[:2], 30, 10, 3, "2026-12")))

    def test_file_intake_records_the_ledger_line(self):
        with mock.patch.object(ti, "_gh", return_value="https://github.com/h/r/issues/77\n") as gh:
            n = ti.file_intake([c(1702), c(1703)], "bad", "2026-12-15", self.ledger)
        self.assertEqual(77, n)
        argv = gh.call_args.args
        self.assertEqual("create", argv[1])
        for lab in ("harness", "owner:don", "status:needs-approval"):
            self.assertIn(lab, argv)
        self.assertIn("tester bench: add 1702-h0, 1703-h0", argv)
        body = argv[argv.index("--body") + 1]
        self.assertIn("bench-approved", body)
        self.assertIn("1702\t0\tbounce\t", body)
        e = json.loads(self.ledger.read_text().splitlines()[0])
        self.assertEqual(77, e["issue"])
        self.assertEqual("bad", e["kind"])
        self.assertEqual("2026-12-15", e["scanned_to"])
        self.assertEqual(2, len(e["lines"]))
        self.assertEqual("2026-12-15", ti.last_scan(self.ledger, "bad"))
        self.assertIsNone(ti.last_scan(self.ledger, "good"))

    def test_nothing_new_files_nothing(self):
        with mock.patch.object(ti, "_gh") as gh:
            self.assertIsNone(ti.file_intake([], "bad", "2026-12-15", self.ledger))
        gh.assert_not_called()
        self.assertFalse(self.ledger.exists())


class Apply(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.ledger = self.dir / "intake-proposals.jsonl"
        self.applied = self.dir / "intake-applied.jsonl"
        self.entries = self.dir / "entries.tsv"
        self.entries.write_text("issue\thandoff\texpected\tnote\n1634\t0\tbounce\tbounced\n")
        self.ledger.write_text(
            json.dumps({"issue": 77, "lines": ["1700\t0\tbounce\tx", "1701\t2\tverify\ty"], "kind": "bad"}) + "\n"
        )

    def apply(self, issues, stub):
        return ti.apply_approved_intake(
            self.entries, self.dir / "cases", self.ledger, self.applied, freeze_one=stub, issues=issues
        )

    @staticmethod
    def stub(line, out):
        n, k = line.split("\t")[:2]
        return f"{n}-h{k}"

    def issue(self, state="CLOSED", reason="COMPLETED", label=True):
        return {
            "number": 77,
            "state": state,
            "stateReason": reason,
            "labels": [{"name": "bench-approved"}] if label else [],
        }

    def test_an_approved_proposal_is_frozen_and_appended(self):
        got = self.apply([self.issue()], self.stub)
        self.assertEqual(["1700-h0", "1701-h2"], got)
        text = self.entries.read_text()
        self.assertIn("1700\t0\tbounce\tx\n1701\t2\tverify\ty\n", text)
        self.assertTrue(text.startswith("issue\thandoff"))
        logged = [json.loads(x) for x in self.applied.read_text().splitlines()]
        self.assertEqual([True, True], [x["ok"] for x in logged])

    def test_a_line_that_fails_to_freeze_is_not_appended(self):
        def stub(line, out):
            if line.startswith("1701"):
                raise ValueError("1701-h2: expected verify, absent")
            return self.stub(line, out)

        self.assertEqual(["1700-h0"], self.apply([self.issue()], stub))
        self.assertNotIn("1701", self.entries.read_text())
        logged = [json.loads(x) for x in self.applied.read_text().splitlines()]
        self.assertEqual([("1701-h2", False)], [(x["case"], x["ok"]) for x in logged if not x["ok"]])
        self.assertIn("absent", logged[1]["error"])
        # the failed line is not retried
        self.assertEqual([], self.apply([self.issue()], stub))

    def test_unapproved_or_already_applied_does_nothing(self):
        for iss in (self.issue(reason="NOT_PLANNED"), self.issue(label=False), self.issue("OPEN", None)):
            self.assertEqual([], self.apply([iss], self.stub))
        self.assertEqual([], self.apply([{**self.issue(), "number": 5}], self.stub))
        self.assertNotIn("1700", self.entries.read_text())
        self.assertEqual(2, len(self.apply([self.issue()], self.stub)))
        before = self.entries.read_text()
        self.assertEqual([], self.apply([self.issue()], self.stub))
        self.assertEqual(before, self.entries.read_text())

    def test_a_line_already_in_the_entries_is_not_duplicated(self):
        self.entries.write_text(self.entries.read_text() + "1700\t0\tbounce\tx")  # no trailing newline
        self.apply([self.issue()], self.stub)
        self.assertEqual(1, self.entries.read_text().count("1700\t0"))
        self.assertIn("1701\t2\tverify\ty\n", self.entries.read_text())

    def test_a_transient_error_is_not_recorded_and_is_retried(self):
        def stub(line, out):
            if line.startswith("1701"):
                raise OSError("network down")
            return self.stub(line, out)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(["1700-h0"], self.apply([self.issue()], stub))
        self.assertIn("intake: 1701-h2 not frozen (will retry): network down", buf.getvalue())
        logged = [json.loads(x) for x in self.applied.read_text().splitlines()]
        self.assertEqual(["1700-h0"], [x["case"] for x in logged])
        self.assertEqual(["1701-h2"], self.apply([self.issue()], self.stub))

    def test_an_approved_issue_missing_from_the_ledger_is_named(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.apply([{**self.issue(), "number": 5}], self.stub)
        self.assertIn(f"intake: approved #5 is not in this checkout's ledger ({self.ledger})", buf.getvalue())

    def test_the_first_ledger_entry_for_an_issue_wins(self):
        self.ledger.write_text(
            json.dumps({"issue": 77, "lines": ["1700\t0\tbounce\tfirst"], "kind": "bad"})
            + "\n"
            + json.dumps({"issue": 77, "lines": ["1701\t2\tverify\tlater"], "kind": "bad"})
            + "\n"
        )
        self.assertEqual(["1700-h0"], self.apply([self.issue()], self.stub))


if __name__ == "__main__":
    unittest.main()

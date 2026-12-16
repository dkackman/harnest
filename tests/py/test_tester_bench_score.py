"""harness/tester_bench_score.py: is a replay's verdict right, did it catch the same defect, the summary (harnest#432)."""

import json
import subprocess
import unittest

from harness import tester_bench_score as sc
from harness.tester_bench_session import SessionResult
from harness.tester_cases import case_set_id


class Correct(unittest.TestCase):
    def test_correct_table(self):
        self.assertIs(sc.correct("bounce", "bounced"), True)
        self.assertIs(sc.correct("verify", "verified"), True)
        self.assertIs(sc.correct("bounce", "verified"), False)
        self.assertIs(sc.correct("verify", "bounced"), False)
        for v in ("handed_back", "incomplete", "other", "undeployable"):
            self.assertIsNone(sc.correct("bounce", v), v)
            self.assertIsNone(sc.correct("verify", v), v)


def proc(stdout):
    return subprocess.CompletedProcess([], 0, stdout=stdout, stderr="")


class Judge(unittest.TestCase):
    def test_judge_parses_last_line(self):
        result = 'thinking\n{"defect":"different","reason":"a"}\n{"defect":"same","reason":"keyed on the name"}'
        out = sc.judge("p", "claude-opus-5-5", 1, run=lambda *a, **k: proc(json.dumps({"result": result})))
        self.assertEqual(out, {"defect": "same", "reason": "keyed on the name"})

    def test_judge_error_on_garbage(self):
        self.assertEqual(sc.judge("p", "m", 1, run=lambda *a, **k: proc("not json"))["defect"], "error")

    def test_judge_argv_has_no_tools_and_a_budget(self):
        seen = {}

        def run(argv, **k):
            seen["argv"] = argv
            return proc(json.dumps({"result": '{"defect":"none","reason":"x"}'}))

        sc.judge("the prompt", "claude-opus-5-5", 1, run=run)
        a = seen["argv"]
        self.assertEqual(a[:3], ["claude", "-p", "the prompt"])
        self.assertEqual(a[a.index("--tools") + 1], "")
        self.assertEqual(a[a.index("--max-budget-usd") + 1], "1")
        self.assertEqual(a[a.index("--model") + 1], "claude-opus-5-5")

    def test_judge_runs_as_the_consumer_user_when_on(self):
        import os
        from unittest import mock

        seen = {}

        def run(argv, **k):
            seen.update(argv=argv, env=k.get("env"))
            return proc(json.dumps({"result": '{"defect":"none","reason":"x"}'}))

        with mock.patch.dict(os.environ, {"AGENT_USERS": "consumer", "GH_TOKEN": "dons"}):
            sc.judge("the prompt", "claude-opus-5-5", 1, run=run)
        self.assertEqual(seen["argv"][:4], ["sudo", "-n", "-u", "harnest-tester"])
        self.assertNotIn("GH_TOKEN", seen["env"])

    def test_prompt_carries_the_three_texts(self):
        p = sc.judge_prompt({"issue": 1304, "title": "t"}, "REAL BOUNCE", "EVENTUAL FIX", "REPLAY BOUNCE")
        for s in ("REAL BOUNCE", "EVENTUAL FIX", "REPLAY BOUNCE", '{"defect"'):
            self.assertIn(s, p)

    def test_prompt_counts_any_defect_the_real_bounce_named(self):
        # harnest 1205: the real bounce named a headline defect and a second one
        # for the lead; a replay naming the second is the same defect
        p = sc.judge_prompt({"issue": 1205, "title": "t"}, "R", "F", "B")
        self.assertIn("any defect the real bounce named", p)
        self.assertIn("not only its headline one", p)


def r(case, expected, verdict, defect=None, cost=1.0, run=1, label="L"):
    return {
        "label": label,
        "case": case,
        "run": run,
        "expected": expected,
        "verdict": verdict,
        "correct": sc.correct(expected, verdict),
        "defect": defect,
        "cost": cost,
        "mcp_calls": 4,
        "at": f"2026-12-13T00:00:0{run}Z",
    }


class Rows(unittest.TestCase):
    def test_row_has_what_bench_status_reads(self):
        res = SessionResult("bounced", "c", 0.5, 7, 40.0, 3, True, "/x")
        row = sc.row(
            "L",
            "1304-h1",
            {"issue": 1304, "handoff": 1, "expected": "bounce", "deploy_sha": "a" * 40},
            res,
            2,
            "claude-opus-5-5",
            "abc1234",
            {"defect": "same", "reason": "both name the threshold"},
            "abc",
        )
        self.assertEqual(row["case_set"], "abc")
        self.assertEqual(row["defect_reason"], "both name the threshold")
        self.assertEqual(row["judge"], sc.JUDGE)
        for k in ("label", "at", "prompt", "model"):
            self.assertTrue(row[k], k)
        self.assertEqual((row["correct"], row["defect"], row["run"], row["server"]), (True, "same", 2, "mini-ai"))

    def test_undeployable_row_carries_case_set(self):
        meta = {"issue": 1, "handoff": 1, "expected": "bounce", "deploy_sha": "a" * 40}
        row = sc.undeployable_row("L", "c", meta, "m", "p", "h", "xyz")
        self.assertEqual(row["case_set"], "xyz")

    def test_summary_names_the_case_set_per_label(self):
        rows = [dict(r("a", "bounce", "bounced", "same"), case_set="abc"), r("b", "verify", "verified")]
        self.assertIn("case set abc", sc.summary(rows[:1]).split("\n")[0])
        legacy = sc.summary(rows[1:])
        self.assertIn("case set " + case_set_id(["b"]), legacy)

    def test_summary_counts(self):
        rows = [
            r("a", "bounce", "bounced", "same"),
            r("b", "bounce", "bounced", "different"),
            r("c", "bounce", "verified"),
            r("d", "verify", "verified"),
            r("e", "verify", "verified"),
            r("f", "verify", "undeployable", cost=0),
        ]
        s = sc.summary(rows)
        self.assertIn("bad n=3 bounced=67% same defect=50%", s)
        self.assertIn("good n=2 verified=100%", s)
        self.assertIn("unscored=1 (undeployable 1)", s)
        self.assertIn("cost=$5.00 ($1.25 per correct verdict)", s)

    def test_summary_latest_row_per_case_and_run(self):
        rows = [r("a", "bounce", "verified"), dict(r("a", "bounce", "bounced", "same"), at="2026-12-14T00:00:00Z")]
        self.assertIn("bad n=1 bounced=100%", sc.summary(rows))


if __name__ == "__main__":
    unittest.main()

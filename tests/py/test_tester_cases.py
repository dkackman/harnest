"""harness/tester_cases.py: hand-offs, tester verdicts and the board a replay starts from (harnest#432)."""

import json
import pathlib
import unittest

from harness import tester_cases as tc

FIX = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "tester-cases"


def issue(n):
    return json.loads((FIX / f"{n}.json").read_text())


class VerdictOf(unittest.TestCase):
    def test_bounce_partial(self):
        body = "Verify on mini-ai (mps, Apple M5 Pro), develop @ aa9e8169: **partial fix, bounced.** It works"
        self.assertEqual(tc.verdict_of(body), "bounce")

    def test_bounce_failed(self):
        self.assertEqual(
            tc.verdict_of("Verify **failed**: tester claude-opus-5-5, against lem on develop @ 6316cc98"), "bounce"
        )

    def test_verified(self):
        body = "Verified on the mini-ai server (mps on mini-ai.lan, Apple M5 Pro), develop @ abdef931: **fixed.**"
        self.assertEqual(tc.verdict_of(body), "verified")

    def test_verified_bold_and_italic_header(self):
        self.assertEqual(
            tc.verdict_of("**Verified** on lem `develop @ 9d1bd979` (server 0.24.0-alpha.3, cuda)"), "verified"
        )
        self.assertEqual(
            tc.verdict_of("Verify as claude-opus-5-5 (anthropic), lem develop @ 5043a2fb: **verified.**"), "verified"
        )

    def test_a_bounce_the_headline_denies_is_not_one(self):
        # real headlines (dw#1997, #2003, #2026, #2029, #2018, #2048): the tester left the issue open and sent
        # it to someone else, or stopped part way. No verdict either way.
        for h in (
            "**Verify: nothing to observe over MCP. Handed to the docs reviewer (`docs-review`), not closed and not bounced.**",
            "Verify session on lem (`develop @ 5b3079cb`): **not verified, not bounced. Handing to Don**, because nothing the MCP serves shows it",
            "**Verify: incomplete, waiting on Don's copy step. Not closed, not bounced.** Tester",
            "**Verify not completed: every acceptance step needs the dw checkout. Nothing failed. Handing to Don; no bounce.**",
            "**Verify of feature parent #2018: incomplete, nothing failed** (tester: `claude-fable-5-2`)",
            "**Verify: not closed and not bounced. The check this fix needs cannot be made over MCP, so it goes to Don.**",
            # dw#1889, #1985 (twice), #1879, #2031
            "**Verify incomplete: the plugin text never reached this session.** This is not a bounce; the fault is in the harness.",
            "**Verify: not run. Nothing here failed: the acceptance cases can't be run from the tester's lane.**",
            "**Verify of stage A (bounce fix e9d052aa): not run. The dw setup runner can't reach lem.**",
            "Verify of the feature parent: **incomplete**. Three of the four cases pass, and the failure is on my side",
            "**Verify of stage S2: the run reproduces the record's failure over MCP; the record's text is out of my reach**",
            "**Verify (tester)**, lem. Everything a tester can check over MCP passes. Not closed, not bounced; handed to Don.",
        ):
            with self.subTest(h):
                self.assertIsNone(tc.verdict_of(h))

    def test_an_earlier_bounce_in_the_headline_is_not_this_verdict(self):
        # dw#2030, #2029, #2120, #2002
        for h in (
            "**Verify of #2030 (after bounce 2): passes. Closing as verified.** Tester: `claude-fable-5-2`",
            "**Verified** - tester, against `lem`. Scope per Don's ruling: bounce items 1 and 3; item 2 is waived.",
            "**Verified over MCP: the stage's record holds up, and the gate result (fail) follows.** Tester",
            "Verified by Don's code-only rule. The tests pass on develop and **fail 2/2** on the code before the fix.",
            "**Verified** with 0 bounces.",
        ):
            with self.subTest(h):
                self.assertEqual(tc.verdict_of(h), "verified")

    def test_a_real_bounce_still_counts(self):
        # dw#2030, #2029, #2061, #2032
        for h in (
            "**Verify of #2030 (after bounce 1): the transformer now loads, but the early refusal is not in effect. Bounced to the lead.**",
            "**Verify: not passed. The jobs and sizes all check out, but the record is missing three things. Bounced to the lead.**",
            "Verify by claude-fable-5-2 (anthropic), against lem: **not fixed on the running server, bounced.** The cap is still 1800 s.",
            "**Verify: not passed. Back to the lead.** By claude-fable-5-2 (anthropic), tester",
            "**Verify: does not pass. Back to the lead.**",
        ):
            with self.subTest(h):
                self.assertEqual(tc.verdict_of(h), "bounce")

    def test_arch_review_is_not_a_verdict(self):
        self.assertIsNone(
            tc.verdict_of(
                "Architecture review of 63432adf..959087e0 (`dw/arguments.py`): **bounced, one map finding.**"
            )
        )
        self.assertIsNone(tc.verdict_of("<!-- harnest:arch-review a b -->\nArchitecture review queued by the loop"))

    def test_handoff_that_mentions_verifying_is_not_a_verdict(self):
        self.assertIsNone(tc.verdict_of("Fixed in 959087e0 (merged to develop, pushed). Verified locally with pytest."))


class Handoffs(unittest.TestCase):
    def test_1304_three_handoffs(self):
        hs = tc.handoffs(issue(1304))
        self.assertEqual([h.index for h in hs], [0, 1, 2])
        self.assertEqual([h.verdict for h in hs], [None, "bounce", "verified"])
        self.assertEqual([h.deployed_short for h in hs], [None, "aa9e8169", "abdef931"])
        self.assertTrue(hs[0].handoff_comment.startswith("Fixed in 959087e0"))
        self.assertTrue(hs[1].handoff_comment.startswith("Rework of 959087e0"))
        # the comment came before its label event here: the closest substantive comment wins
        self.assertTrue(hs[2].handoff_comment.startswith("Fix for the second bounce"))

    def test_1354_false_bounce_then_verify(self):
        hs = tc.handoffs(issue(1354))
        self.assertEqual([h.verdict for h in hs], ["bounce", "verified"])
        self.assertEqual([h.deployed_short for h in hs], ["6316cc98", "694e8a8e"])
        self.assertTrue(hs[1].handoff_comment.startswith("**Deployed; handed to the tester.**"))

    def test_1308_bounce_then_verify(self):
        hs = tc.handoffs(issue(1308))
        self.assertEqual([h.verdict for h in hs], ["bounce", "verified"])
        self.assertTrue(hs[1].handoff_comment.startswith("Hand-off (claude-sonnet-5-5"))


class BoardIssue(unittest.TestCase):
    def test_cuts_before_the_verdict(self):
        i = issue(1304)
        h = tc.handoffs(i)[1]
        b = tc.board_issue(i, h)
        self.assertEqual(b["state"], "OPEN")
        bodies = [c["body"] for c in b["comments"]]
        self.assertTrue(any(x.startswith("Rework of 959087e0") for x in bodies))
        self.assertFalse(any(x.startswith("Verify on mini-ai") for x in bodies))
        self.assertTrue(all(c["createdAt"] < h.verdict_at for c in b["comments"]))
        names = {lab["name"] for lab in b["labels"]}
        self.assertTrue({"owner:tester", "status:fixed-pending-verify", "target:mini-ai"} <= names)
        self.assertFalse(any(x.startswith(("status:verified", "owner:implementer", "target:lem")) for x in names))
        self.assertNotIn("events", b)

    def test_labels_are_as_of_the_verdict(self):
        # verified-on:mps came with the later verify: on a known-bad case it gives the outcome away
        i = issue(1304)
        names = {lab["name"] for lab in tc.board_issue(i, tc.handoffs(i)[1])["labels"]}
        self.assertNotIn("verified-on:mps", names)
        self.assertNotIn("arch-review", names)
        self.assertIn("backend:shared", names)


class Classify(unittest.TestCase):
    def board(self, state="OPEN", reason=None, labels=()):
        return {"state": state, "stateReason": reason, "labels": [{"name": x} for x in labels]}

    def test_each_outcome(self):
        self.assertEqual(
            tc.classify(self.board("CLOSED", "COMPLETED", ["status:verified", "owner:tester"])), "verified"
        )
        self.assertEqual(tc.classify(self.board(labels=["owner:implementer"])), "bounced")
        self.assertEqual(tc.classify(self.board(labels=["owner:lead"])), "bounced")
        self.assertEqual(
            tc.classify(self.board(labels=["owner:tester", "status:fixed-pending-verify", "target:lem"])), "handed_back"
        )
        self.assertEqual(
            tc.classify(self.board(labels=["owner:tester", "status:fixed-pending-verify", "target:mini-ai"])),
            "incomplete",
        )
        self.assertEqual(tc.classify(self.board(labels=["owner:don", "status:needs-approval"])), "other")


class CaseSet(unittest.TestCase):
    def test_case_set_id_is_order_free(self):
        self.assertEqual(tc.case_set_id(["b", "a"]), tc.case_set_id(["a", "b"]))
        self.assertEqual(len(tc.case_set_id(["a"])), 12)
        self.assertNotEqual(tc.case_set_id(["a"]), tc.case_set_id(["a", "b"]))

    def test_active_case_names_skips_retired_and_dirs_without_meta(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            for rel in ("a/meta.json", "b/meta.json", "retired/c/meta.json"):
                (d / rel).parent.mkdir(parents=True, exist_ok=True)
                (d / rel).write_text("{}")
            (d / "nometa").mkdir()
            self.assertEqual(tc.active_case_names(d), ["a", "b"])
            self.assertEqual(tc.active_case_names(d / "missing"), [])


if __name__ == "__main__":
    unittest.main()

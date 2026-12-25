"""harness/requirements.py: which other cases a case's text leans on."""

import tempfile
import unittest
from pathlib import Path

from harness import requirements as req
from harness.drivers.requirements import prompt_for, todo

BLOCKS = {
    "C-F1": "### C-F1 — a\nsource: tester, moved from C-F9\nUses C-F2's setup.\namended: 2026-01-01: see C-F9\n",
    "C-F2": "### C-F2 — b\nSetup as in C-F3. Compare C-F1.\n",
    "C-F3": "### C-F3 — c\nBuild as C-F4 does.\n",
    "C-F4": "### C-F4 — d\nsteps\n\n**Pool: shared setup for C-F5–C-F6.** **W** is the cheapest template.\n",
    "C-F5": "### C-F5 — e\nRun W.\n",
    "C-F6": "### C-F6 — f\nRun W. Not C-F777, which is gone.\n",
    "C-F7": "### C-F7 — g\nRe-run C-F1–C-F3.\n",
    "C-F9": "### C-F9 — i\nsteps\n",
}


class ContextCases(unittest.TestCase):
    def ctx(self, *ids):
        return req.context_cases(ids, BLOCKS)

    def test_a_named_case_and_the_one_it_names(self):
        # C-F4 is a third step away; C-F9 is only in the source and amended lines
        self.assertEqual(self.ctx("C-F1"), ["C-F2", "C-F3"])

    def test_a_range_stands_for_every_case_in_it(self):
        self.assertEqual(self.ctx("C-F7"), ["C-F1", "C-F2", "C-F3", "C-F4"])  # C-F4 by way of C-F3

    def test_a_shared_setup_note_reaches_the_cases_it_is_for(self):
        self.assertEqual(self.ctx("C-F5"), ["C-F4"])

    def test_a_note_behind_a_note_is_not_a_step_further(self):
        blocks = {
            **BLOCKS,
            "C-F10": "### C-F10 — j\n\n**Pin: shared setup for C-F11–C-F12.**\nW is the pool note's (above C-F5).\n",
            "C-F11": "### C-F11 — k\nRun W.\n",
        }
        self.assertEqual(req.context_cases(["C-F11"], blocks), ["C-F4", "C-F5", "C-F10"])

    def test_an_asked_case_is_not_repeated_and_a_gone_case_is_ignored(self):
        self.assertEqual(self.ctx("C-F1", "C-F2", "C-F3"), ["C-F4"])
        self.assertEqual(self.ctx("C-F6"), ["C-F4"])

    def test_the_prompt_marks_context_apart_from_the_cases_asked_about(self):
        p = prompt_for("complete", [("C-F5", BLOCKS["C-F5"])], "lem", [("C-F4", BLOCKS["C-F4"])])
        self.assertIn('<context id="C-F4">', p)
        self.assertNotIn('<case id="C-F4">', p)
        self.assertIn("exactly 1 REQUIREMENT lines, one per case, in this order: C-F5.", p)
        self.assertNotIn("<context", prompt_for("complete", [("C-F9", BLOCKS["C-F9"])], "lem"))


class ReusedSetupChanges(unittest.TestCase):
    """An entry is current only while the cases its case names directly are
    as they were when it was written."""

    A = "### C-F1 — uses a setup\nSetup as in C-F2.\n\n"
    B = "### C-F2 — the setup\nCopy asset:a.png, as C-F3 does.\n\n"
    C = "### C-F3 — further away\nsteps\n\n"
    S = "### S-F1 — in another suite\nC-F2's setup.\n\n"

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.write(self.A + self.B + self.C)
        (self.dir / "regression-suite-smoke.md").write_text(self.S)
        ctx = req.contexts(self.suite)
        self.side = {
            c: {"load": "none", "hash": req.block_hash(b), "context": ctx[c]}
            for f in self.dir.glob("*.md")
            for c, b in req.case_blocks(f).items()
        }

    def write(self, text):
        self.suite = self.dir / "regression-suite-complete.md"
        self.suite.write_text(text)

    def stale(self):
        ctx = req.contexts(self.suite)
        return {
            c: n.why_unknown
            for f in sorted(self.dir.glob("*.md"))
            for c, b in req.case_blocks(f).items()
            if not (n := req.need_for(c, b, self.side, ctx)).known
        }

    def test_nothing_changed(self):
        self.assertEqual({}, self.stale())

    def test_a_changed_setup_stales_the_cases_that_name_it_in_any_suite(self):
        self.write(self.A + self.B.replace("a.png", "b.png") + self.C)
        why = "a case it refers to changed since its entry"
        self.assertEqual({"C-F1": why, "C-F2": "the case changed since its entry", "S-F1": why}, self.stale())

    def test_a_case_two_steps_away_does_not(self):
        self.write(self.A + self.B + self.C.replace("steps", "other steps"))
        self.assertNotIn("C-F1", self.stale())

    def test_reflowing_the_setup_does_not(self):
        self.write(self.A + self.B.replace(", as", ",\nas") + self.C)
        self.assertEqual({}, self.stale())

    def test_a_removed_setup_does(self):
        self.write(self.A + self.C)
        self.assertIn("C-F1", self.stale())

    def test_a_changed_shared_setup_note_does(self):
        note = "**Pool: shared setup for C-F1–C-F2.** W is x.\n\n"
        self.write(self.C + note + self.A + self.B)
        self.assertIn("C-F1", self.stale())

    def test_an_entry_from_before_contexts_were_recorded_stays_current(self):
        del self.side["C-F1"]["context"]
        self.write(self.A + self.B.replace("a.png", "b.png") + self.C)
        self.assertNotIn("C-F1", self.stale())

    def test_the_fleet_groups_and_the_generator_both_see_it(self):
        self.write(self.A + self.B.replace("a.png", "b.png") + self.C)
        needs = {g.cases[0]: g.need.known for g in req.groups(self.suite, self.side)}
        self.assertFalse(needs["C-F1"])
        self.assertTrue(needs["C-F3"])
        asked = [c for _, cases in todo([("complete", self.suite)], self.side) for c, _ in cases]
        self.assertEqual(["C-F1", "C-F2"], asked)


if __name__ == "__main__":
    unittest.main()

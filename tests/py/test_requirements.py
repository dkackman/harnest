"""harness/requirements.py: which other cases a case's text leans on."""

import unittest

from harness import requirements as req
from harness.drivers.requirements import prompt_for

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


if __name__ == "__main__":
    unittest.main()

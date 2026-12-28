"""harness/passes/housekeeping.py against the bash passes (R17 plan 2).

python3 -m unittest tests.py.test_passes_housekeeping -v
"""

import re
import unittest

from tests.py.passes_parity import ALL, Parity, needs_agents
from tests.py.test_passes_code import OWNER, c, issue

FROZE = "2026-09-29T10:00:00Z"


def parked(n, owner="implementer", *labels, said=(), events=None):
    """#n as the freeze parked it, with its label history."""
    history = [
        {"event": "labeled", "label": {"name": "owner:lead"}, "created_at": "2026-09-01T10:00:00Z"},
        {"event": "unlabeled", "label": {"name": "owner:lead"}, "created_at": "2026-09-02T10:00:00Z"},
        {"event": "unlabeled", "label": {"name": f"owner:{owner}"}, "created_at": FROZE},
        {"event": "labeled", "label": {"name": "owner:don"}, "created_at": FROZE},
        {"event": "labeled", "label": {"name": "stabilization"}, "created_at": FROZE},
        {"event": "unlabeled", "label": {"name": "owner:tester"}, "created_at": "2026-09-30T10:00:00Z"},
    ]
    notes = [c(OWNER, "ratchet: 3 -> 4, long before", "2026-09-10T10:00:00Z")]
    notes += [c(OWNER, body, "2026-09-29T10:01:00Z") for body in said]
    return issue(n, ["owner:don", "stabilization", *labels], notes, history if events is None else events)


class Housekeeping(Parity):
    """run-item.sh's names for them and this module's, over the same board."""

    def both(self, bash, py, board, files=None, code=0, **extra):
        def one(argv):
            got = self.one(argv, board, files or {}, extra)
            self.assertEqual((got["exit"], got["sessions"]), (code, []), self.out)
            got["left"].pop(".unparked-stabilization", None)  # a date
            got["stamped"] = (self.h / "logs" / ".unparked-stabilization").exists()
            for f, text in got["left"].items():  # the second each side ran in
                got["left"][f] = re.sub(r'(_at": )\d+', r"\1N", text) if f == "consolidation.json" else text
            return got

        want = self.recorded(lambda: one(["bash", "lib/run-item.sh", *bash]))
        got = one(["python3", "-m", "harness.passes.housekeeping", *py])
        same = self.steady(got)
        for k in want:
            self.assertEqual(same[k], want[k], k)
        return got

    def keep(self, board, **kw):
        return self.both(["housekeeping"], ["run"], board, **kw)

    def stranger(self, n, *labels, comments=()):
        return issue(n, labels, comments, author={"login": "stranger"})

    def test_outside_filings_go_to_don_once(self):
        done = c(OWNER, "Parked for human review: filed by @stranger, not by @x")
        got = self.keep(
            [
                self.stranger(1),
                self.stranger(2, "bug", "owner:tester", "status:blocked"),
                self.stranger(3, "owner:implementer", comments=[done]),  # handed back
                self.stranger(4, "status:needs-approval"),
                self.stranger(5, "owner:don"),
                issue(6, ["owner:implementer"]),
            ]
        )
        self.assertEqual(sum("parked #" in ln for ln in got["log"]), 3)

    def test_a_comment_by_a_deleted_account(self):
        gone = {"author": None, "body": "hi", "createdAt": "2026-09-01T10:00:00Z"}
        got = self.keep([self.stranger(1, comments=[gone]), self.stranger(2)])
        self.assertEqual(sum("parked #" in ln for ln in got["log"]), 2)

    def test_a_lifted_freeze_hands_back_what_it_parked(self):
        got = self.keep(
            [
                parked(10, "lead"),
                parked(11, "implementer", "status:needs-approval"),
                parked(12, said=["Parked: rule hot-zone on dw/realize.py"]),
                parked(13, said=["Parked: arch: 3 -> 4"]),
                parked(14, events=[]),
                parked(15, said=["a plain park"]),
                parked(16, "lead", "hot-zone"),
            ]
        )
        line = next(ln for ln in got["log"] if "[lead:unpark]" in ln)
        for part in (
            "#10->owner:lead",
            "#15->owner:implementer",
            "#12:left(",
            "#13:left(",
            "#14:left(",
            "#11:left(",
            "#16:left(",
        ):
            self.assertIn(part, line)
        self.assertTrue(got["stamped"])

    def test_once_a_lift_and_never_while_frozen(self):
        stamp = {".unparked-stabilization": "then\n", ".unparked-stabilization.told": "12\n"}
        self.assertTrue(self.keep([parked(10)], files=stamp)["stamped"])
        got = self.keep([parked(10)], files=stamp, HARNEST_DW_FROZEN="1")
        self.assertFalse(got["stamped"])
        self.assertNotIn(".unparked-stabilization.told", got["left"])

    def test_a_failed_edit_leaves_the_lift_for_the_next_poll(self):
        board = [parked(10), parked(12, said=["hot zone"])]
        got = self.keep(board, FAKE_GH_FAIL_MATCH="^issue edit 10 ")
        self.assertFalse(got["stamped"])
        self.assertEqual(got["left"][".unparked-stabilization.told"], "12\n")
        self.assertIn("#10:gh-failed", " ".join(got["log"]))
        got = self.keep(board, files={".unparked-stabilization.told": "12\n"})
        self.assertIn("#12:left(already said)", " ".join(got["log"]))
        self.keep(board, FAKE_GH_FAIL_MATCH="^issue list ")

    def test_an_issue_it_cannot_read_is_not_handed_back(self):
        # bash took an unreadable issue for one with no park on it, and unparked it
        extra = {"FAKE_GH_FAIL_MATCH": "^issue view 11 "}
        got = self.one(
            ["python3", "-m", "harness.passes.housekeeping", "run"],
            [parked(11, "lead", "status:needs-approval")], {}, extra,
        )  # fmt: skip
        self.assertIn("#11:gh-failed", " ".join(got["log"]))
        self.assertIn('"owner:don"', got["board"])

    def report(self):
        """An arch_report.py on the plugin tree, and last week's state."""
        s = self.t / "plugin" / "scripts"
        s.mkdir()
        (s / "arch_report.py").write_text("import sys\nsys.exit('no report today')\n")

    def test_the_consolidation_report(self):
        self.report()
        got = self.keep([])
        self.assertTrue(any("[curator:consolidation]" in ln for ln in got["log"]), got["log"])

    @needs_agents
    def test_the_consolidation_report_runs_as_the_agent_at_all(self):
        self.report()
        self.assertEqual(self.keep([], **ALL)["users"], ["harnest-agent"])

    def test_park(self):
        for labels in (["bug", "owner:tester", "status:x"], ["owner:don"], []):
            got = self.both(["park", "2", "environment: x"], ["park", "2", "environment: x"], [issue(2, labels)])
            self.assertIn("status:needs-approval", got["board"])
        got = self.both(
            ["park", "2", "x"], ["park", "2", "x"], [issue(2, ["owner:tester"])], code=1,
            FAKE_GH_FAIL_MATCH="^issue comment 2 ",
        )  # fmt: skip
        self.assertIn("could not park (gh failed)", " ".join(got["log"]))

    def test_labels(self):
        def made(*argv):
            log = self.t / "gh.log"
            log.write_text("")
            self.assertEqual(self.one([*argv, "labels"], [], {}, {"FAKE_GH_LOG": str(log)})["exit"], 0, self.out)
            return [ln for ln in log.read_text().splitlines() if "label create" in ln]

        got = made("python3", "-m", "harness.passes.housekeeping")
        self.assertEqual(self.steady(got), self.recorded(lambda: made("bash", "lib/run-item.sh")))
        self.assertEqual(len(got), 11)

    def test_a_bad_call(self):
        for args in ([], ["park", "2"], ["park", "x", "why"], ["run", "2"], ["unpark"]):
            got = self.one(["python3", "-m", "harness.passes.housekeeping", *args], [], {}, {})
            self.assertEqual(got["exit"], 1, args)
            self.assertIn("usage:", self.out)


if __name__ == "__main__":
    unittest.main()

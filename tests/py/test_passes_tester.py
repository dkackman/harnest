"""harness/passes/tester.py against the bash passes (R17 plan 2).

python3 -m unittest tests.py.test_passes_tester -v
"""

import json
import os
import unittest
from datetime import date

from tests.py.passes_parity import ALL, Parity, needs_agents
from tests.py.test_passes_code import OWNER, c, issue

BASE = "ab" * 20
HANDED = ["owner:tester", "status:fixed-pending-verify"]
PLAN = "<!-- harnest:plan v2 -->\n# The plan\n\nstage 1: `x`"


class Tester(Parity):
    def setUp(self):
        super().setUp()
        self.tree = self.t / "tree"
        self.tree.mkdir()
        (self.tree / "regression-suite-smoke.md").write_text("S-F001\n")
        self.env.update(HARNEST_SESSION_TREE=str(self.tree), HARNEST_SESSION_BASE=BASE, SHARED_PASSES=None)

    def do(self, sh):
        (self.t / "do").write_text(sh + "\n")

    def per_issue(self, queue, n, board, **kw):
        return self.same("tester", "tester", queue, n, board, **kw)

    def whole(self, kind, board, **kw):
        return self.same("tester", f"tester-{kind}", f"tester:{kind}", None, board, **kw)

    def closed(self, n, *labels):
        return dict(issue(n, ["owner:tester", *labels]), state="CLOSED")


class PerIssue(Tester):
    def test_verify(self):
        got = self.per_issue("tester:verify", 5, [issue(5, HANDED, [c(OWNER, "handed off")])])
        s = got["sessions"][0]
        self.assertEqual(s["cwd"].strip(), str(self.tree))
        self.assertIn("a VERIFY session for issue #5 only", s["argv"][1])
        self.assertIn("lem is running: develop @ abc1234", s["argv"][1])
        self.assertIn("version 9.9 at commit ", s["argv"][1])
        self.assertIn(f"HARNEST_SESSION_BASE={BASE}", s["env"])
        self.assertIn(".land", " ".join(got["left"]))

    @needs_agents
    def test_verify_at_all_runs_as_the_consumer(self):
        # its plugin is an export: the commit is stamped, there is no git to ask
        (self.t / "plugin" / ".export-commit").write_text("feedbee\n")
        got = self.per_issue("tester:verify", 5, [issue(5, HANDED)], **ALL)
        self.assertEqual(got["users"], ["harnest-tester"])
        self.assertIn("at commit feedbee", got["sessions"][0]["argv"][1])

    def test_another_server(self):
        board = [issue(5, [*HANDED, "target:mini-ai"])]
        got = self.per_issue("tester:verify", 5, board, DW_TARGET="mini-ai")
        argv = got["sessions"][0]["argv"]
        self.assertIn("the mini-ai server (mps on mini-ai) is running", argv[1])
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "8")
        self.assertTrue(got["sessions"][0]["prompt file"])

    def test_handoff_and_answer(self):
        self.per_issue("tester:handoff", 6, [issue(6, ["owner:tester"])])
        got = self.per_issue("tester:answer", 7, [issue(7, ["owner:tester", "status:needs-info"])])
        self.assertIn("qa-bible.md`", got["sessions"][0]["argv"][1])

    def feature(self, *labels):
        parent = issue(
            40, ["feature", "owner:tester", "status:needs-spec", *labels], [c(OWNER, PLAN), c("stranger", PLAN + "!")]
        )
        parent["subIssues"] = {"nodes": [{"number": 41, "title": "stage one"}, {"number": 42, "title": "stage two"}]}
        return [parent]

    def test_spec_claims_the_feature(self):
        got = self.per_issue("tester:spec", 40, self.feature())
        argv = got["sessions"][0]["argv"]
        self.assertIn("## The approved plan, in full\n\n" + PLAN, argv[1])
        self.assertIn("target:lem", got["board"])
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "8")

    def test_a_spec_another_loop_holds(self):
        self.per_issue("tester:spec", 40, self.feature("target:mini-ai"), sessions=0)

    def test_nothing_ready(self):
        got = self.per_issue("tester:verify", 5, [issue(5, ["owner:implementer"])], sessions=0)
        self.assertIn("(#5)", " ".join(got["left"].values()))  # the note is left either way

    def test_the_day_budget_is_spent(self):
        spent = {"spend.tsv": f"{date.today()}\tx\t5.01\n"}
        got = self.per_issue("tester:verify", 5, [issue(5, HANDED)], files=spent, sessions=0, DAY_BUDGET_USD="5")
        self.assertIn("day budget reached", " ".join(got["log"]))

    def test_a_tree_the_guard_could_not_hold_is_refused(self):
        for extra in (
            {"HARNEST_SESSION_BASE": "abc"},
            {"HARNEST_SESSION_TREE": "tree"},
            {"HARNEST_SESSION_TREE": "/no/such/tree"},
            {"TESTER_TASK_DRY_MAX": "0"},
            {"TESTER_TASK_DRY_ROUNDS": "x"},
        ):
            argv = ["python3", "-m", "harness.passes.tester", "tester:verify", "5"]
            got = self.one(argv, [issue(5, HANDED)], {}, extra)
            self.assertEqual((got["exit"], got["sessions"]), (1, []), (extra, self.out))


class Whole(Tester):
    def closures(self):
        return [
            self.closed(3, "wontfix"),
            self.closed(4, "duplicate"),
            self.closed(5, "wontfix", "target:mini-ai"),
            self.closed(6, "wontfix"),
            self.closed(7, "status:verified"),
            issue(8, ["owner:tester", "wontfix"]),
        ]

    def test_closures_are_answered_once(self):
        got = self.whole("closures", self.closures(), files={"closures-seen": "6\n"})
        self.assertIn("a CLOSURES session for #3 #4 only", got["sessions"][0]["argv"][1])
        self.assertEqual(got["left"]["closures-seen"], "6\n3\n4\n")
        self.whole("closures", self.closures(), files={"closures-seen": "3\n4\n6\n"}, sessions=0)

    def test_another_servers_closures_are_its_claimed_ones(self):
        got = self.whole("closures", self.closures(), DW_TARGET="mini-ai")
        self.assertEqual(got["left"]["closures-seen.mini-ai"], "5\n")

    def test_only_issues(self):
        got = self.whole("closures", self.closures(), ONLY_ISSUES="4, 6")
        self.assertEqual(got["left"]["closures-seen"], "4\n6\n")

    def test_a_cut_off_session_leaves_the_closures_pending(self):
        self.do("""echo '{"type":"result","subtype":"error_max_budget_usd","num_turns":1}'; exit 1""")
        got = self.whole("closures", self.closures())
        self.assertNotIn("closures-seen", got["left"])

    def test_a_dry_task_round(self):
        for before, after in (("0", "1\n"), ("1", "2\n"), ("3", "4\n")):
            got = self.whole("task", self.closures(), files={"task-dry": before})
            self.assertEqual(got["left"]["task-dry"], after)
        self.assertIn("(#3 #4 #6 )", got["sessions"][0]["argv"][1])

    def test_a_task_that_finds_something(self):
        self.do(f"echo S-F$RANDOM >> {self.tree}/regression-suite-smoke.md")
        got = self.whole("task", [], files={"task-dry": "3"})
        self.assertEqual(got["left"]["task-dry"], "0\n")
        self.assertIn("(none pending)", got["sessions"][0]["argv"][1])
        call = {"type": "tool_use", "name": "Bash", "input": {"command": "gh issue create --title x"}}
        self.do("echo '" + json.dumps({"type": "assistant", "message": {"content": [call]}}) + "'")
        got = self.whole("task", [], files={"task-dry": "1"})
        self.assertEqual(got["left"]["task-dry"], "0\n")

    def test_a_suite_file_it_cannot_read(self):
        self.do(f"ln -sf /nope {self.tree}/regression-suite-x.md")
        # alone first: beside the bash pass, which runs before it, it never meets the link new
        self.one(["python3", "-m", "harness.passes.tester", "tester:task"], [], {}, {})
        self.assertEqual((self.h / "logs" / "task-dry").read_text(), "1\n", self.out)
        os.unlink(f"{self.tree}/regression-suite-x.md")
        for _ in range(2):  # left by the session, then there before it
            self.assertIn("task-dry", self.whole("task", [])["left"])

    def test_the_dry_rule_off(self):
        got = self.whole("task", [], TESTER_TASK_DRY_ROUNDS="0")
        self.assertNotIn("task-dry", got["left"])

    def test_the_task_is_lems_and_waits_out_a_freeze(self):
        self.whole("task", self.closures(), sessions=0, DW_TARGET="mini-ai")
        freeze = issue(50, ["release", "owner:don"], title="Release 0.9.0")
        self.whole("task", [*self.closures(), freeze], sessions=0)
        self.whole("closures", [*self.closures(), freeze])

    def test_the_task_holds_when_the_board_cannot_be_read(self):
        got = self.whole("task", [], sessions=0, FAKE_GH_FAIL_MATCH="^issue list")
        self.assertTrue(any("holding under a possible release freeze" in ln for ln in got["log"]), got["log"])

    def test_a_bible_over_its_cap_is_said(self):
        bible = self.h / "qa-bible.md"
        for size, said in ((12289, True), (12288, False)):
            bible.write_text("x" * size)
            got = self.whole("task", [])
            self.assertEqual(any(f"qa-bible.md is {size} bytes, over" in ln for ln in got["log"]), said, got["log"])

    @needs_agents
    def test_the_task_at_all(self):
        (self.t / "plugin" / ".export-commit").write_text("feedbee\n")
        got = self.whole("task", self.closures(), **ALL)
        self.assertEqual(got["users"], ["harnest-tester"])


if __name__ == "__main__":
    unittest.main()

"""harness/passes/reviewer.py and delegate.py against the bash passes (R17 plan 2).

python3 -m unittest tests.py.test_passes_readers -v
"""

import json
import unittest

from tests.py.passes_parity import ALL, Parity, needs_agents
from tests.py.test_passes_code import OWNER, R, c, issue

HANDED = ["owner:tester", "status:fixed-pending-verify"]


class Reviewer(Parity):
    def arch(self, n=7, comments=()):
        return [issue(n, [*HANDED, "arch-review"], [c(OWNER, "handed off"), *comments])]

    def marker(self):
        """A driver's arch-review marker over a commit that touched dw/."""
        plugin = str(self.t / "plugin")
        base = self.genv_run("git", "-C", plugin, "rev-parse", "HEAD").strip()
        (self.t / "seed" / "dw" / "core.py").write_text("y\n")
        self.genv_run("git", "-C", str(self.t / "seed"), "commit", "-qam", "fix: the core (#7)")
        self.genv_run("git", "-C", str(self.t / "seed"), "push", "-q", "origin", "HEAD:develop")
        self.genv_run("git", "-C", plugin, "pull", "-q")
        head = self.genv_run("git", "-C", plugin, "rev-parse", "HEAD").strip()
        return c(OWNER, f"<!-- harnest:arch-review {base} {head} -->\nqueued")

    def test_docs(self):
        got = self.same("reviewer", "reviewer-docs", "reviewer:docs", 7, [issue(7, [*HANDED, "docs-review"])])
        s = got["sessions"][0]
        self.assertIn("a DOCS REVIEW session", s["argv"][1])
        self.assertIn("local", s["argv"][s["argv"].index("--setting-sources") + 1])
        self.assertTrue(s["cwd"].strip().endswith("/plugin"))

    def test_arch_with_the_drivers_marker(self):
        # a stranger's marker is not the driver's
        board = self.arch(comments=[self.marker(), c("stranger", "<!-- harnest:arch-review 1234567 7654321 -->")])
        got = self.same("reviewer", "reviewer-arch", "reviewer:arch", 7, board)
        self.assertIn("fix: the core (#7)", got["sessions"][0]["argv"][1])
        self.assertNotIn("7654321", got["sessions"][0]["argv"][1].split("The issue as of")[0])

    def test_arch_with_a_label_added_by_hand(self):
        got = self.same("reviewer", "reviewer-arch", "reviewer:arch", 7, self.arch())
        self.assertIn("There is no arch-review marker", got["sessions"][0]["argv"][1])

    @needs_agents
    def test_arch_at_all_runs_as_the_code_agent(self):
        board = self.arch(comments=[self.marker()])
        got = self.same("reviewer", "reviewer-arch", "reviewer:arch", 7, board, **ALL)
        self.assertEqual(got["users"], ["harnest-agent"])

    def test_nothing_ready_and_another_loops(self):
        self.same("reviewer", "reviewer-docs", "reviewer:docs", 7, [issue(7, HANDED)], sessions=0)
        board = [issue(7, [*HANDED, "docs-review"])]
        extra = dict(DW_TARGET="mini-ai", SHARED_PASSES="0")
        got = self.same("reviewer", "reviewer-docs", "reviewer:docs", 7, board, sessions=0, **extra)
        self.assertTrue(any("unclaimed, lem's loop runs it" in ln for ln in got["log"]))

    def test_a_session_that_changes_nothing_counts_toward_the_park(self):
        got = self.same("reviewer", "reviewer-docs", "reviewer:docs", 7, [issue(7, [*HANDED, "docs-review"])])
        self.assertIn("reviewer:docs", got["left"]["progress.tsv"])


RULING = "**Ruling (delegate for Don, 2026-12-01): approved.**\nKinds: `plan`, cost\n\nbecause"


class Delegate(Parity):
    def setUp(self):
        super().setUp()
        self.env["DELEGATE_IN_LOOP"] = "1"

    def ruled(self, repo, n, body=RULING):
        (self.t / "body").write_text(body)
        (self.t / "do").write_text(  # an agent user's session is not given the fake board
            f"FAKE_GH_BOARD={self.board} {self.t}/bin/gh issue comment {n} --repo {repo} --body-file {self.t}/body >/dev/null\n"
        )

    def ask(self):
        return [issue(9, ["owner:don", "status:needs-approval"], [c(OWNER, "**Decision for Don:** which?")])]

    def suite_board(self, *labels, comments=()):
        req = issue(4, ["suite", "owner:don", "status:needs-approval", *labels], comments, title="suite: S-F001")
        return {R: [], "h/r": [req]}

    def test_a_ruling_is_recorded(self):
        self.ruled(R, 9)
        got = self.same("delegate", "delegate", "delegate:rule", 9, self.ask())
        line = json.loads(got["left"]["delegate.jsonl"])
        self.assertEqual(
            (line["issue"], line["outcome"], line["kinds"], line["cost"]), (9, "ruled", ["plan", "cost"], 0.01)
        )
        self.assertIn("HARNEST_DELEGATE_NONCE=NONCE", got["sessions"][0]["env"])

    def test_no_ruling_leaves_no_line(self):
        got = self.same("delegate", "delegate", "delegate:rule", 9, self.ask())
        self.assertNotIn("delegate.jsonl", got["left"])

    @needs_agents
    def test_at_all(self):
        self.ruled(R, 9, "**Passed to Don (delegate)**: his call")
        got = self.same("delegate", "delegate", "delegate:rule", 9, self.ask(), **ALL)
        self.assertEqual(got["users"], ["harnest-agent"])
        self.assertIn('"outcome":"passed"', got["left"]["delegate.jsonl"])

    def test_a_suite_request(self):
        self.ruled("h/r", 4)
        got = self.same("delegate", "delegate-suite", "delegate:suite", 4, self.suite_board())
        self.assertIn("HARNEST_TICKET_REPO=h/r", got["sessions"][0]["env"])
        self.assertIn('"repo":"h/r"', got["left"]["delegate.jsonl"])

    def test_suite_requests_that_are_not_its_own(self):
        for board in (
            self.suite_board("harness"),
            self.suite_board("delegate:passed"),
            self.suite_board(comments=[c(OWNER, "Overrule: keep it")]),
        ):
            self.same("delegate", "delegate-suite", "delegate:suite", 4, board, sessions=0)

    def test_a_release_freeze_holds_a_suite_request(self):
        board = self.suite_board()
        board[R] = [issue(50, ["release", "owner:don"], title="Release 0.9.0")]
        got = self.same("delegate", "delegate-suite", "delegate:suite", 4, board, sessions=0)
        self.assertTrue(any("held: release freeze #50" in ln for ln in got["log"]), got["log"])


if __name__ == "__main__":
    unittest.main()

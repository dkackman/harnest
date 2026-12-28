"""harness/passes/reviewer.py's UI review and code.py's marker for it (R20): no bash pass to match.

python3 -m unittest tests.py.test_passes_ui -v
"""

import os
import subprocess
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from harness.passes import code, reviewer
from tests.py.passes_parity import ALL, Parity, needs_agents
from tests.py.test_passes_code import OWNER, R, World, c, issue

HANDED = ["owner:tester", "status:fixed-pending-verify", "ui-review"]
BLOCK = "UI invariant: one copy of star\nCheck: no-match `starSet` in `ui/src/**`\nAfter review: close"


class UiReview(Parity):
    def setUp(self):
        super().setUp()
        self.plugin = str(self.t / "plugin")
        self.base = self.push("ui/src/a.ts", "let starSet\n", "feat: star")
        self.head = self.push("ui/src/a.ts", "import star  // eslint-disable-line\n", "refactor(ui): #7 - star")
        self.push("ui/eslint.config.js", "x\n", "chore: lint")

    def push(self, path, text, subject):
        seed = self.t / "seed"
        (seed / path).parent.mkdir(parents=True, exist_ok=True)
        (seed / path).write_text(text)
        self.genv_run("git", "-C", str(seed), "add", "-A")
        self.genv_run("git", "-C", str(seed), "commit", "-qm", subject)
        self.genv_run("git", "-C", str(seed), "push", "-q", "origin", "HEAD:develop")
        self.genv_run("git", "-C", self.plugin, "pull", "-q")
        return self.genv_run("git", "-C", self.plugin, "rev-parse", "HEAD").strip()

    def marker(self, base=None, who=OWNER):
        return c(who, f"<!-- harnest:ui-review {base or self.base} {self.head} -->\nqueued")

    def review(self, body=BLOCK, comments=None, files=None, author=OWNER, **extra):
        board = [
            issue(7, HANDED, [self.marker()] if comments is None else comments, body=body, author={"login": author})
        ]
        got = self.one(["python3", "-m", "harness.passes.reviewer", "reviewer:ui", "7"], board, files or {}, extra)
        self.assertEqual(got["exit"], 0, self.out)
        return got

    def closes(self, got):
        return "HARNEST_UI_CLOSE=1" in got["sessions"][0]["env"]

    def test_the_prompt_carries_the_check_and_the_change(self):
        got = self.review()
        (s,) = got["sessions"]
        prompt = s["argv"][1]
        for part in (
            "a UI REVIEW session",
            "- UI invariant: one copy of star",
            "- before the change: does not hold, 1 found, over 1 files.",
            "ui/src/a.ts:1:let starSet",
            "- now, in your tree: holds, 0 found",
            f"git diff {self.base} HEAD -- ui",
            "refactor(ui): #7 - star",
            "own inputs that range touched: ui/eslint.config.js.",
            "silence a checker: 1.",
        ):
            self.assertIn(part, prompt)
        self.assertNotIn("shows nothing", prompt)
        self.assertIn("UI REVIEW of one refactor", s["prompt file"])
        self.assertTrue(self.closes(got))

    def after_a_pass(self, got):
        """What the prompt says follows a pass, which the guard is told the same of."""
        (line,) = [ln for ln in got["sessions"][0]["argv"][1].splitlines() if ln.startswith("After a pass: ")]
        self.assertEqual(self.closes(got), line == "After a pass: close it.", line)
        return line

    def test_a_change_a_consumer_can_see_goes_to_the_tester(self):
        self.push("dw/other.py", "x\n", "feat: #70 - not this one's")
        self.assertIn("close it", self.after_a_pass(self.review()))
        self.push("dw/core.py", "served\n", "fix: #7 - and the server")
        got = self.review()
        self.assertIn("which a consumer may see: dw/core.py", self.after_a_pass(got))
        self.assertIn("Files outside ui/ that commits naming #7 changed: dw/core.py.", got["sessions"][0]["argv"][1])

    def test_any_file_outside_ui_goes_to_the_tester(self):
        self.push("docs/ARCHITECTURE.md", "x\n", "docs: #7 - the map")
        self.assertIn("close it", self.after_a_pass(self.review()))
        self.push("dw/moved.ts", "one\ntwo\nthree\n", "feat: other")
        seed = str(self.t / "seed")
        self.genv_run("git", "-C", seed, "mv", "dw/moved.ts", "ui/src/moved.ts")
        self.push("ui/src/a.ts", "import star\n", "refactor: #7 - move")
        self.assertIn("may see: dw/moved.ts)", self.after_a_pass(self.review()))
        self.push("workflows/w.json", "x\n", "feat: #7 - a template")
        self.push("dw/é.py", "x\n", "feat: #7 - an accent")
        self.assertIn("may see: dw/moved.ts dw/é.py workflows/w.json)", self.after_a_pass(self.review()))

    def test_a_merge_counts_what_it_brought(self):
        seed = str(self.t / "seed")
        self.genv_run("git", "-C", seed, "checkout", "-q", "-b", "side")
        Path(seed, "dw", "core.py").write_text("served\n")
        self.genv_run("git", "-C", seed, "commit", "-qam", "stage work")
        self.genv_run("git", "-C", seed, "checkout", "-q", "-")
        self.genv_run("git", "-C", seed, "merge", "-q", "--no-ff", "-m", "feat: #7 - land", "side")
        self.push("ui/src/z.ts", "z\n", "chore: tip")
        self.assertIn("may see: dw/core.py)", self.after_a_pass(self.review()))

    def test_a_checked_file_that_moved_away_goes_to_the_tester(self):
        self.push("ui/src/b.ts", "import star\n", "refactor: #7 - b")
        self.genv_run("git", "-C", str(self.t / "seed"), "mv", "ui/src/a.ts", "ui/other.ts")
        self.push("ui/src/b.ts", "import star // x\n", "refactor: #7 - moved")
        got = self.review(BLOCK.replace("`ui/src/**`", "`ui/src/a.ts` `ui/src/b.ts`"))
        self.assertIn("no file matches `ui/src/a.ts`", self.after_a_pass(got))

    def test_when_a_pass_may_not_close(self):
        check, change = {"after": "close"}, {"files": {"ui/a"}}
        good = {"before": {"count": 1}, "after": {"count": 0}}
        self.assertEqual(reviewer.ui_why_not(check, good, change), "")
        for found, ch, why in (
            (good, None, "could not be read"),
            ({**good, "before": {"error": "x"}}, change, "no result from before"),
            ({**good, "after": {"count": 0, "files": 0}}, change, "does not hold"),
            ({**good, "after": {"error": "x"}}, change, "does not hold"),
        ):
            self.assertIn(why, reviewer.ui_why_not(check, found, ch))
        metric = {"after": "close", "most": 5}
        for before, after, why in ((6, 5, ""), (6, 6, "does not hold"), (5, 5, "held before")):
            got = reviewer.ui_why_not(metric, {"before": {"count": before}, "after": {"count": after}}, change)
            self.assertTrue(got.startswith(why) if not why else why in got, got)

    def test_a_change_no_commit_claims_goes_to_the_tester(self):
        base = self.push("ui/src/c.ts", "let other\n", "feat: other")
        self.push("ui/src/c.ts", "nothing\n", "chore: no ticket named")
        got = self.review(BLOCK.replace("starSet", "let other"), comments=[self.marker(base)])
        self.assertIn("no commit under ui/ names the ticket", self.after_a_pass(got))

    def test_a_path_that_never_matched_is_said(self):
        got = self.review(BLOCK.replace("`ui/src/**`", "`ui/src/**` `ui/src/gone.ts`"))
        self.assertIn("no file matches `ui/src/gone.ts`", self.after_a_pass(got))
        self.assertIn("No file matches `ui/src/gone.ts`.", got["sessions"][0]["argv"][1])

    def test_a_file_called_binary_is_still_read(self):
        self.push("ui/.gitattributes", "src/b.ts binary\n", "chore: attributes")
        self.push("ui/src/b.ts", "let starSet\n", "feat: #7 - b")
        got = self.review()
        self.assertIn("ui/src/b.ts", got["sessions"][0]["argv"][1])
        self.assertIn("ui/.gitattributes", got["sessions"][0]["argv"][1])
        self.assertIn("does not hold on your tree", self.after_a_pass(got))

    def test_only_a_check_that_holds_and_wants_no_tester_lets_it_close(self):
        self.assertIn("the ticket asks for it", self.after_a_pass(self.review(BLOCK.replace("close", "tester"))))
        got = self.review(BLOCK.replace("starSet", "import"))
        self.assertIn("now, in your tree: does not hold, 1 found", got["sessions"][0]["argv"][1])
        self.assertFalse(self.closes(got))
        got = self.review(BLOCK.replace("starSet", "(open"))
        self.assertIn("IT COULD NOT RUN", got["sessions"][0]["argv"][1])
        self.assertFalse(self.closes(got))
        got = self.review(BLOCK.replace("ui/src", "ui/nope"))
        self.assertIn("match no file", got["sessions"][0]["argv"][1])
        self.assertFalse(self.closes(got))

    def test_a_check_that_held_before_is_said_to_show_nothing(self):
        got = self.review(BLOCK.replace("starSet", "neverThere"))
        self.assertIn("holding now shows nothing", self.after_a_pass(got))

    def test_a_bounced_change_is_reviewed_from_its_first_hand_off(self):
        later, stranger = self.marker(self.head), self.marker("1234567", who="stranger")
        prompt = self.review(comments=[stranger, self.marker(), later])["sessions"][0]["argv"][1]
        self.assertIn(f"git diff {self.base} HEAD", prompt)

    def test_a_marker_an_agent_wrote_cannot_narrow_the_range(self):
        tip = self.genv_run("git", "-C", self.plugin, "rev-parse", "HEAD").strip()
        prompt = self.review(comments=[self.marker(tip), self.marker("1234567"), self.marker()])["sessions"][0]["argv"]
        self.assertIn(f"git diff {self.base} HEAD", prompt[1])

    def test_no_marker(self):
        got = self.review(comments=[])
        prompt = got["sessions"][0]["argv"][1]
        self.assertIn("no result from before the change", self.after_a_pass(got))
        self.assertIn("before the change: not measured", prompt)
        self.assertIn("There is no ui-review marker", prompt)

    def test_a_ticket_it_cannot_use_goes_to_don(self):
        handed_in = c(OWNER, "Parked for human review: filed by @stranger, not by @x")  # and Don handed it back
        for kw, why in (
            (dict(body="tidy the UI"), "exactly one `UI invariant:` line"),
            (dict(body=BLOCK.replace("no-match", "run")), "none of the menu's"),
            (dict(author="stranger", comments=[handed_in]), "it was not filed by"),
            (dict(body=BLOCK.replace("no-match `starSet`", "eslint `no-var`")), "could not run"),
        ):
            got = self.review(**kw)
            self.assertEqual(got["sessions"], [], why)
            self.assertIn(why, got["board"])
            self.assertIn('"owner:don"', got["board"])
            self.assertNotIn('"owner:tester"', got["board"])
            self.assertIn('"delegate:passed"', got["board"])  # the delegate can't correct the ticket

    def test_the_day_budget_stops_it_before_the_check(self):
        got = self.review("tidy", files={"spend.tsv": f"{date.today()}\tx\t5.01\n"}, DAY_BUDGET_USD="5")
        self.assertEqual(got["sessions"], [])
        self.assertIn('"owner:tester"', got["board"])

    @needs_agents
    def test_at_all_the_check_runs_as_the_agent(self):
        got = self.review(**ALL)
        self.assertEqual(got["users"], ["harnest-agent"])
        self.assertTrue(any("ui_invariant.py" in ln for ln in got["ran as agents"]), got["ran as agents"])


class Marker(World):
    def after(self, labels, push=True):
        base = subprocess.run(["git", "-C", str(self.src), "rev-parse", "HEAD"], capture_output=True, text=True)
        base = base.stdout.strip()
        if push:
            seed = self.t / "seed"
            (seed / "dw" / "core.py").write_text("z\n")
            for a in (("commit", "-qam", "x"), ("push", "-q", "origin", "HEAD:develop")):
                subprocess.run(["git", "-C", str(seed), *a], check=True, env=self.genv)
        self.write_board([issue(6, labels)])
        with mock.patch.dict(os.environ, {k: v for k, v in self.env.items() if v is not None}):
            code.ui_review_after(6, base, str(self.src), R)
        return base, self.comments(6)

    def test_a_ticket_with_the_label_gets_its_range(self):
        base, said = self.after(HANDED)
        self.assertTrue(said[-1].startswith(f"<!-- harnest:ui-review {base} "), said)

    def test_a_change_that_landed_before_its_hand_off_gets_its_range(self):
        for subject, said in (("fix: #6 - early", 1), ("fix: #60 - another's", 0)):
            seed = self.t / "seed"
            base = subprocess.run(["git", "-C", str(seed), "rev-parse", "HEAD"], capture_output=True, text=True)
            (seed / "ui").mkdir(exist_ok=True)
            (seed / "ui" / "a.ts").write_text(subject)
            for a in (("add", "-A"), ("commit", "-qm", subject), ("push", "-q", "origin", "HEAD:develop")):
                subprocess.run(["git", "-C", str(seed), *a], check=True, env=self.genv)
            self.write_board([issue(6, ["owner:implementer", "ui-review"])])
            with mock.patch.dict(os.environ, {k: v for k, v in self.env.items() if v is not None}):
                code.ui_review_after(6, base.stdout.strip(), str(self.src), R)
            self.assertEqual(len(self.comments(6)), said, subject)

    def test_never_without_it_or_before_the_hand_off(self):
        self.assertEqual(self.after(HANDED, push=False)[1], [])  # develop has not moved
        self.assertEqual(self.after(HANDED[:2])[1], [])
        self.assertEqual(self.after(["owner:implementer", "ui-review"], push=False)[1], [])


if __name__ == "__main__":
    unittest.main()

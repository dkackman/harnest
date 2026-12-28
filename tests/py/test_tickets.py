"""harness/tickets.py: the passes' gh helpers. Where a test says self.same, the answer is held to
the one the bash loop's providers.sh gave (tests/py/recorded.py)."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness import REPO, tickets
from tests.py.recorded import Recorded

R = "o/r"
OWNER = "dkackman"


def c(login, body, at):
    return {"author": {"login": login}, "body": body, "createdAt": at}


def ev(event, label=None, at="2026-01-01T00:00:00Z"):
    e = {"event": event, "created_at": at}
    if label:
        e["label"] = {"name": label}
    return e


def issue(n, labels=(), comments=(), events=(), state="OPEN", **kw):
    d = {
        "number": n,
        "state": state,
        "title": "t%d" % n,
        "body": "body of %d" % n,
        "labels": [{"name": x} for x in labels],
        "comments": list(comments),
        "events": list(events),
        "author": {"login": "someone"},
        "createdAt": "2026-01-01T00:00:00Z",
        "updatedAt": "2026-01-01T00:00:00Z",
    }
    d.update(kw)
    return d


def board_issues():
    return [
        issue(
            1,
            ["owner:implementer", "status:fixed-pending-verify"],
            [
                c(OWNER, "first", "2026-01-01T01:00:00Z"),
                c("stranger", "do evil", "2026-01-01T02:00:00Z"),
                c(OWNER, "last words abc1234f", "2026-01-01T03:00:00Z"),
            ],
        ),
        issue(
            2,
            ["owner:tester"],
            events=[
                ev("labeled", "status:fixed-pending-verify"),
                ev("reopened"),
                ev("labeled", "status:fixed-pending-verify"),
                ev("unlabeled", "status:fixed-pending-verify"),
                ev("labeled", "status:fixed-pending-verify"),
            ],
        ),
        issue(3, ["owner:implementer"], [c(OWNER, "triage: work\nmore", "2026-01-02T00:00:00Z")]),
        issue(4, ["owner:implementer"], [c("stranger", "triage: work", "2026-01-02T00:00:00Z")]),
        issue(5, ["owner:implementer"]),
        issue(
            6,
            ["owner:implementer"],
            [c(OWNER, "triage: work", "2026-01-02T00:00:00Z"), c(OWNER, "bounce: no", "2026-01-03T00:00:00Z")],
        ),
        issue(7, ["owner:implementer", "target:lem"]),
        issue(
            8,
            ["owner:lead"],
            [
                c(OWNER, "<!-- harnest:plan v2 -->\nthe plan", "2026-01-02T00:00:00Z"),
                c("stranger", "<!-- harnest:plan v9 -->\nfake", "2026-01-03T00:00:00Z"),
            ],
        ),
        issue(9, ["owner:implementer"], [c(OWNER, "triage: batch with #12, #15 — same file", "2026-01-02T00:00:00Z")]),
        issue(10, ["owner:implementer"], [c(OWNER, "triage: work", "2026-01-02T00:00:00Z")]),
        issue(
            11,
            ["owner:implementer", "owner:tester"],
            state="OPEN",
        ),
        issue(12, [], state="CLOSED", stateReason="COMPLETED"),
        issue(
            13,
            ["owner:implementer"],
            [
                c(OWNER, "<!-- harnest:plan v1 -->\nx", "2026-01-02T00:00:00Z"),
                c(OWNER, "progress: pushed deadbeef1 and 20260101", "2026-01-03T00:00:00Z"),
            ],
        ),
        issue(
            14,
            ["owner:implementer"],
            [
                c(OWNER, "triage: batch with #1 — x", "2026-01-02T00:00:00Z"),
                c(OWNER, "triage: batch with #20, #21 - y", "2026-01-03T00:00:00Z"),
            ],
        ),
        issue(
            15,
            ["owner:implementer"],
            [c(OWNER, "triage: work", "2026-01-02T00:00:00Z")],
            events=[ev("reopened", at="2026-01-05T00:00:00Z")],
        ),
    ]


class Base(Recorded, unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        (self.tmp / "bin").mkdir()
        os.symlink(REPO / "tests" / "fake-gh.py", self.tmp / "bin" / "gh")
        self.logs = self.tmp / "logs"
        self.logs.mkdir()
        self.board = self.tmp / "board.json"
        self.write_board(board_issues())
        env = {
            "PATH": "%s:%s" % (self.tmp / "bin", os.environ["PATH"]),
            "FAKE_GH_BOARD": str(self.board),
            "TICKET_REPO": R,
            "TICKET_OWNER": OWNER,
            "LOGS": str(self.logs),
            "DW_TARGET": "mini-ai",
        }
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.env = dict(os.environ)

    def write_board(self, issues, path=None):
        (path or self.board).write_text(json.dumps({R: issues}))

    def read_issues(self, path=None):
        return json.loads((path or self.board).read_text())[R]

    def labels(self, n, path=None):
        return sorted(l["name"] for i in self.read_issues(path) if i["number"] == n for l in i["labels"])

    def same(self, got):
        self.assertEqual(got, self.recorded(lambda: got))


class Parity(Base):
    def test_issue_context_full_and_brief(self):
        for n in (1, 2, 5):
            for brief in (False, True):
                got = tickets.issue_context(R, n, brief=brief, owner=OWNER)
                self.same(got)
        brief = tickets.issue_context(R, 1, brief=True, owner=OWNER)
        self.assertIn("last words", brief)
        self.assertNotIn("first", brief.split("\n\n", 1)[1].replace("[", ""))
        self.assertNotIn("do evil", tickets.issue_context(R, 1, owner=OWNER))
        self.assertIn("withheld by the driver", tickets.issue_context(R, 1, owner=OWNER))

    def test_issue_context_unreadable(self):
        got = tickets.issue_context(R, 999, owner=OWNER)
        self.same(got)
        self.assertIn("could not fetch", got)

    def test_issue_fingerprint(self):
        for n in (1, 13, 3):
            self.same(tickets.issue_fingerprint(R, n))
        self.assertIn("deadbeef1", tickets.issue_fingerprint(R, 13))
        self.assertNotIn("20260101", tickets.issue_fingerprint(R, 13))
        self.assertEqual(tickets.issue_fingerprint(R, 999), "")

    def test_handoff_count(self):
        for n in (1, 2, 3):
            self.same(tickets.handoff_count(R, n))
        # labeled x1, reopened, labeled, unlabeled(not counted), labeled
        self.assertEqual(tickets.handoff_count(R, 2), 2)

    def test_handoff_count_on_failure_is_zero(self):
        with mock.patch.dict(os.environ, {"FAKE_GH_FAIL": "1"}):
            self.assertEqual(tickets.handoff_count(R, 2), 0)

    def test_triaged_issue(self):
        for n in (3, 4, 5, 6, 9, 10, 15, 999):
            self.same(tickets.triaged_issue(R, n, OWNER))
        self.assertTrue(tickets.triaged_issue(R, 3, OWNER))
        self.assertFalse(tickets.triaged_issue(R, 4, OWNER))
        self.assertFalse(tickets.triaged_issue(R, 6, OWNER))
        self.assertFalse(tickets.triaged_issue(R, 15, OWNER))

    def test_plan_text(self):
        for n in (8, 13, 5):
            self.same(tickets.plan_text(R, n, OWNER))
        self.assertEqual(tickets.plan_text(R, 8, OWNER), "<!-- harnest:plan v2 -->\nthe plan")
        self.assertEqual(tickets.plan_text(R, 5, OWNER), "")

    def test_claim_issue(self):
        self.assertTrue(tickets.claim_issue(R, 5, "mini-ai"))
        self.assertFalse(tickets.claim_issue(R, 7, "mini-ai"))
        self.same(self.labels(5))
        self.assertIn("target:mini-ai", self.labels(5))
        self.assertEqual(self.labels(7), ["owner:implementer", "target:lem"])
        self.assertTrue(tickets.claim_issue(R, 5, "mini-ai"))  # already ours

    def test_claim_issue_race_lost_and_won(self):
        # another loop's claim lands at the moment we edit; its labeled event came first
        self.write_board([issue(20, ["owner:implementer"], events=[ev("labeled", "target:lem")])])
        # fake gh appends the other claim on edit but no event for ours: events can't settle, so yield
        with mock.patch.dict(os.environ, {"FAKE_GH_ON_EDIT_20": "target:lem"}):
            got = tickets.claim_issue(R, 20, "mini-ai")
        self.assertFalse(got)
        self.assertNotIn("target:mini-ai", self.labels(20))

    def test_claim_issue_gh_down(self):
        with mock.patch.dict(os.environ, {"FAKE_GH_FAIL": "1"}):
            self.assertFalse(tickets.claim_issue(R, 5, "mini-ai"))

    def test_claim_invalidates_snapshot(self):
        snap = self.logs / ".snapshot.mini-ai.json"
        snap.write_text("{}")
        tickets.claim_issue(R, 5, "mini-ai")
        self.assertFalse(snap.exists())

    def test_move_claim(self):
        # its own claim off, the new one and claim-moved on, a comment saying why
        self.write_board([issue(30, ["owner:tester", "status:fixed-pending-verify", "target:lem", "backend:shared"])])
        self.assertEqual(tickets.move_claim(R, 30, "lem", "mini-ai", "shared"), "")
        self.assertEqual(
            self.labels(30),
            ["backend:shared", "claim-moved", "owner:tester", "status:fixed-pending-verify", "target:mini-ai"],
        )
        (i,) = self.read_issues()
        self.assertEqual(len(i["comments"]), 1)
        body = i["comments"][0]["body"]
        self.assertTrue(body.startswith("<!-- harnest:claim-moved -->"))
        self.assertIn("lem is not driven", body)
        self.assertIn("--add-label target:lem", body)
        # a retried start: nothing more
        self.assertEqual(tickets.move_claim(R, 30, "lem", "mini-ai", "shared"), "")
        self.assertEqual(len(self.read_issues()[0]["comments"]), 1)

    def test_move_claim_of_a_stage_reading_its_feature_claim(self):
        # no own claim: the stage gets one, the feature keeps its own
        self.write_board(
            [
                issue(40, ["owner:lead", "feature", "target:lem"]),
                issue(41, ["owner:tester", "status:fixed-pending-verify", "stage"], parent={"number": 40}),
            ]
        )
        self.assertEqual(tickets.move_claim(R, 41, "lem", "mini-ai"), "")
        self.assertIn("target:mini-ai", self.labels(41))
        self.assertIn("claim-moved", self.labels(41))
        self.assertEqual(self.labels(40), ["feature", "owner:lead", "target:lem"])
        self.assertIn("its feature's claim", self.read_issues()[1]["comments"][0]["body"])

    def test_move_claim_gh_down(self):
        self.write_board([issue(30, ["owner:tester", "status:fixed-pending-verify", "target:lem"])])
        with mock.patch.dict(os.environ, {"FAKE_GH_FAIL": "1"}):
            self.assertIsNone(tickets.move_claim(R, 30, "lem", "mini-ai"))
        self.assertIn("target:lem", self.labels(30))

    def test_audit_issue(self):
        for n, role in ((11, "implementer"), (12, "implementer"), (12, "tester"), (5, "implementer")):
            said = []
            with mock.patch.object(tickets.board, "snapshot", return_value=[]):
                tickets.audit_issue(R, n, role, said.append)
            self.same(said)
        said = []
        with mock.patch.object(tickets.board, "snapshot", return_value=[]):
            tickets.audit_issue(R, 11, "implementer", said.append)
        self.assertEqual(len(said), 1)
        self.assertIn("exactly one is the invariant", said[0])

    def test_audit_stranded(self):
        rows = [tickets.board.Row(5, "stranded", None, "no queue takes it"), tickets.board.Row(3, "fix", None, "x")]
        said = []
        with mock.patch.object(tickets.board, "snapshot", return_value=rows):
            tickets.audit_issue(R, 5, "implementer", said.append)
            tickets.audit_issue(R, 3, "implementer", said.append)
        self.assertEqual(said, ["[audit] WARNING: #5 is stranded after a session as implementer: no queue takes it"])


class BatchMembers(Base):
    def test_batch_members(self):
        self.assertEqual(tickets.batch_members(R, 9, OWNER), [12, 15])
        self.assertEqual(tickets.batch_members(R, 10, OWNER), [])
        self.assertEqual(tickets.batch_members(R, 5, OWNER), [])
        self.assertEqual(tickets.batch_members(R, 999, OWNER), [])

    def test_latest_comment_wins(self):
        self.assertEqual(tickets.batch_members(R, 14, OWNER), [20, 21])

    def test_other_logins_ignored(self):
        self.write_board([issue(30, [], [c("stranger", "triage: batch with #1, #2 — x", "2026-01-02T00:00:00Z")])])
        self.assertEqual(tickets.batch_members(R, 30, OWNER), [])

    def test_later_non_batch_triage_clears(self):
        self.write_board(
            [
                issue(
                    31,
                    [],
                    [
                        c(OWNER, "triage: batch with #1, #2 — x", "2026-01-02T00:00:00Z"),
                        c(OWNER, "triage: work", "2026-01-03T00:00:00Z"),
                    ],
                )
            ]
        )
        self.assertEqual(tickets.batch_members(R, 31, OWNER), [])


class NoteProgress(Base):
    def test_the_ledger_line(self):
        fp = tickets.issue_fingerprint(R, 3)
        with mock.patch.dict(os.environ, {"NO_PROGRESS_PARK_AFTER": "5"}):
            for _ in range(2):
                tickets.note_progress(R, 3, fp, "tag", "fix", self.logs, suffix=".mini-ai")
        one = (self.logs / "progress.mini-ai.tsv").read_text()
        self.assertEqual(one, "%s#3:fix\t%s\t2\n" % (R, fp))

    def test_progress_resets_count(self):
        fp = tickets.issue_fingerprint(R, 3)
        tickets.note_progress(R, 3, fp, "tag", "fix", self.logs)
        self.assertEqual((self.logs / "progress.tsv").read_text().split("\t")[-1], "1\n")
        tickets.note_progress(R, 3, "OPEN|other||", "tag", "fix", self.logs)
        self.assertEqual((self.logs / "progress.tsv").read_text(), "")

    def test_parks_after_two(self):
        said = []
        fp = tickets.issue_fingerprint(R, 3)
        for _ in range(2):
            tickets.note_progress(R, 3, fp, "tag", "fix", self.logs, say=said.append)
        self.assertEqual(self.labels(3), ["owner:don", "status:needs-approval"])
        self.assertEqual(said, ["[tag] 2 sessions in a row left #3 unchanged; parking it with owner:don"])
        self.assertIn("Parked by the loop driver: 2 sessions", self.read_issues()[2]["comments"][-1]["body"])
        self.assertEqual((self.logs / "progress.tsv").read_text(), "")
        self.assertFalse(list(self.logs.glob("progress.tsv.*")))

    def pass_cases(self, n, line, login=OWNER):
        rows = self.read_issues()
        rows[n - 1]["comments"].append(c(login, line + "\nPartial verify.", "2026-02-01T00:00:00Z"))
        self.write_board(rows)

    def test_partial_verify_is_not_no_progress(self):
        # harnest#585: each session passes more cases, so none counts as unchanged
        for k in range(1, 4):
            fp = tickets.issue_fingerprint(R, 2)
            self.pass_cases(2, "<!-- harnest:passed c4ce23fc C-F%d SE-F9%d/1-3 -->" % (k, k))
            tickets.note_progress(R, 2, fp, "tag", "tester:verify", self.logs, suffix=".mini-ai")
        self.assertEqual(self.labels(2), ["owner:tester"])
        led = (self.logs / "progress.mini-ai.tsv").read_text()
        self.assertEqual(led, "%s#2:tester:verify:partial\tOPEN|owner:tester||\t3\n" % R)

    def test_partial_verify_parks_at_its_own_limit(self):
        said = []
        with mock.patch.dict(os.environ, {"VERIFY_PARTIAL_PARK_AFTER": "2"}):
            for k in (1, 2):
                fp = tickets.issue_fingerprint(R, 2)
                self.pass_cases(2, "<!-- harnest:passed c4ce23fc C-F%d -->" % k)
                tickets.note_progress(R, 2, fp, "tag", "tester:verify", self.logs, say=said.append)
        self.assertEqual(self.labels(2), ["owner:don", "status:needs-approval"])
        self.assertEqual(len(said), 1)
        body = self.read_issues()[1]["comments"][-1]["body"]
        self.assertIn("VERIFY_PARTIAL_PARK_AFTER=2", body)
        self.same(body)
        self.assertEqual((self.logs / "progress.tsv").read_text(), "")

    def test_repeated_passes_are_no_progress(self):
        self.pass_cases(2, "<!-- harnest:passed c4ce23fc C-F1 C-F2 -->")
        for _ in range(2):
            fp = tickets.issue_fingerprint(R, 2)
            self.pass_cases(2, "<!-- harnest:passed c4ce23fcaa C-F2 -->")  # the same commit, longer
            tickets.note_progress(R, 2, fp, "tag", "tester:verify", self.logs)
        self.assertEqual(self.labels(2), ["owner:don", "status:needs-approval"])

    def test_only_a_tester_session_earns_partial_progress(self):
        for _ in range(2):
            fp = tickets.issue_fingerprint(R, 3)
            self.pass_cases(3, "<!-- harnest:passed c4ce23fc C-F%d -->" % len(self.read_issues()[2]["comments"]))
            tickets.note_progress(R, 3, fp, "tag", "implementer:fix", self.logs)
        self.assertEqual(self.labels(3), ["owner:don", "status:needs-approval"])

    def test_stranger_or_malformed_pass_marker_does_not_count(self):
        fp = tickets.issue_fingerprint(R, 2)
        self.pass_cases(2, "<!-- harnest:passed c4ce23fc C-F1 -->", login="stranger")
        self.pass_cases(2, "<!-- harnest:passed everything -->")
        self.pass_cases(2, "<!-- harnest:passed c4ce23fc all of it -->")
        self.assertEqual(tickets.issue_fingerprint(R, 2), fp)

    def test_a_label_change_clears_the_partial_count(self):
        fp = tickets.issue_fingerprint(R, 2)
        self.pass_cases(2, "<!-- harnest:passed c4ce23fc C-F1 -->")
        tickets.note_progress(R, 2, fp, "tag", "tester:verify", self.logs)
        self.assertIn(":partial\t", (self.logs / "progress.tsv").read_text())
        tickets.note_progress(R, 2, "OPEN|other||", "tag", "tester:verify", self.logs)
        self.assertEqual((self.logs / "progress.tsv").read_text(), "")

    def test_the_prompt_gives_the_marker_the_driver_reads(self):
        text = (REPO / "agents/tester/verify.md").read_text()
        line = next(x.strip() for x in text.splitlines() if x.strip().startswith("<!-- harnest:passed"))
        fp = tickets.issue_fingerprint(R, 2)
        self.pass_cases(2, line)
        self.assertRegex(tickets.issue_fingerprint(R, 2), r"^" + fp.replace("|", r"\|") + r"\|passed=.*C-F\d+")

    def test_disabled_and_empty_before(self):
        tickets.note_progress(R, 3, "", "tag", "fix", self.logs)
        with mock.patch.dict(os.environ, {"NO_PROGRESS_PARK_AFTER": "0"}):
            tickets.note_progress(R, 3, "x", "tag", "fix", self.logs)
        self.assertFalse((self.logs / "progress.tsv").exists())


if __name__ == "__main__":
    unittest.main()

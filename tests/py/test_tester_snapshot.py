"""bench/tester_snapshot.py: which hand-offs are tester cases, and freezing them (harnest#432)."""

import contextlib
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

from harness.tester_cases import Handoff

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("tester_snapshot", ROOT / "bench" / "tester_snapshot.py")
ts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ts)
FIX = ROOT / "tests" / "fixtures" / "tester-cases"


def h(i, verdict, sha):
    return Handoff(i, f"t{i}", "hand-off", verdict, f"Verify ... develop @ {sha}", f"v{i}", sha)


class Pick(unittest.TestCase):
    def test_known_bad_requires_a_new_fix_commit(self):
        hs = [h(0, "bounce", "aaaaaaa"), h(1, "verified", "bbbbbbb")]
        self.assertEqual(ts.known_bad(hs, lambda a, b: True), [0])
        # #1354's shape: the fix was already in what the tester bounced
        self.assertEqual(ts.known_bad(hs, lambda a, b: False), [])
        self.assertEqual(ts.known_bad([h(0, "bounce", "aaaaaaa")], lambda a, b: True), [])

    def test_known_bad_ignores_a_bounce_without_a_sha(self):
        self.assertEqual(ts.known_bad([h(0, "bounce", None), h(1, "verified", "bbbbbbb")], lambda a, b: True), [])

    def test_known_good_single_verified(self):
        self.assertEqual(ts.known_good([h(0, "verified", "aaaaaaa")], regressed=False), [0])
        self.assertEqual(ts.known_good([h(0, "verified", "aaaaaaa")], regressed=True), [])
        self.assertEqual(ts.known_good([h(0, "bounce", "a"), h(1, "verified", "b")], regressed=False), [])
        # an architecture-review bounce first is not the tester's: still one tester verdict
        self.assertEqual(ts.known_good([h(0, None, None), h(1, "verified", "bbbbbbb")], regressed=False), [1])


class CandidatesOutput(unittest.TestCase):
    def test_candidates_output_unchanged(self):
        rows = [{"number": 7, "title": "T" * 100, "labels": [{"name": "backend:shared"}]}]
        hs = [h(0, "verified", "aaaaaaa")]
        with (
            mock.patch.object(ts, "refresh"),
            mock.patch.object(ts, "run", return_value=json.dumps(rows)),
            mock.patch.object(ts, "fetch_issue", return_value={}),
            mock.patch.object(ts.tc, "handoffs", return_value=hs),
            mock.patch.object(ts, "regressed", return_value=False),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            ts.candidates("2026-12-01")
        self.assertEqual(
            "issue\thandoff\texpected\tbackend\tverified_on\tdenied\ttitle\n"
            f"7\t0\tverify\tbackend:shared\tlem\t-\t{'T' * 90}\n",
            out.getvalue(),
        )


class ExpandSha(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        subprocess.run(["git", "init", "-q", d], check=True)
        subprocess.run(
            ["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
            check=True,
        )
        self.full = subprocess.run(["git", "-C", d, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    def test_known_sha_expands(self):
        self.assertEqual(ts.expand_sha(self.tmp.name, self.full[:8]), self.full)

    def test_unknown_sha_is_refused(self):
        with self.assertRaises(ValueError) as e:
            ts.expand_sha(self.tmp.name, "deadbee")
        self.assertIn("deadbee", str(e.exception))


class Freeze(unittest.TestCase):
    def test_freeze_writes_case(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            bindir = d / "bin"
            bindir.mkdir()
            (bindir / "gh").symlink_to(ROOT / "tests" / "fake-gh.py")
            board = d / "board.json"
            board.write_text(json.dumps({"dkackman/diffusers-workflow": [json.loads((FIX / "1304.json").read_text())]}))
            entries = d / "tester-entries.tsv"
            entries.write_text("issue\thandoff\texpected\tnote\n1304\t1\tbounce\tpartial: keyed on the name\n")
            env = {"PATH": f"{bindir}:{os.environ['PATH']}", "FAKE_GH_BOARD": str(board)}
            with (
                mock.patch.dict(os.environ, env),
                mock.patch.object(ts, "expand_sha", lambda src, s: s + "0" * (40 - len(s))),
                mock.patch.object(ts, "refresh", lambda src: None),
            ):
                ts.freeze(entries, d / "cases", force=False)
            case = d / "cases" / "1304-h1"
            self.assertEqual(
                sorted(p.name for p in case.iterdir()),
                ["eventual_fix.md", "issue.json", "meta.json", "real_verdict.md"],
            )
            meta = json.loads((case / "meta.json").read_text())
            self.assertEqual(len(meta["deploy_sha"]), 40)
            self.assertEqual(
                (meta["issue"], meta["handoff"], meta["expected"], meta["deployed_short"]),
                (1304, 1, "bounce", "aa9e8169"),
            )
            self.assertTrue((case / "real_verdict.md").read_text().startswith("Verify on mini-ai"))
            self.assertTrue((case / "eventual_fix.md").read_text().startswith("Fix for the second bounce"))
            self.assertIn(
                "target:mini-ai", {lab["name"] for lab in json.loads((case / "issue.json").read_text())["labels"]}
            )

    def test_freeze_refuses_an_expected_that_does_not_match(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            bindir = d / "bin"
            bindir.mkdir()
            (bindir / "gh").symlink_to(ROOT / "tests" / "fake-gh.py")
            board = d / "board.json"
            board.write_text(json.dumps({"dkackman/diffusers-workflow": [json.loads((FIX / "1304.json").read_text())]}))
            entries = d / "e.tsv"
            entries.write_text("1304\t1\tverify\twrong\n")
            env = {"PATH": f"{bindir}:{os.environ['PATH']}", "FAKE_GH_BOARD": str(board)}
            with mock.patch.dict(os.environ, env), mock.patch.object(ts, "refresh", lambda src: None):
                with self.assertRaises(ValueError) as e:
                    ts.freeze(entries, d / "cases", force=False)
            self.assertIn("1304-h1", str(e.exception))
            self.assertFalse((d / "cases" / "1304-h1").exists())

    def _freeze_with_deny(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            bindir = d / "bin"
            bindir.mkdir()
            (bindir / "gh").symlink_to(ROOT / "tests" / "fake-gh.py")
            board = d / "board.json"
            board.write_text(json.dumps({"dkackman/diffusers-workflow": [json.loads((FIX / "1304.json").read_text())]}))
            entries = d / "e.tsv"
            entries.write_text("1304\t1\tbounce\tx\n")
            deny = d / "deny.tsv"
            deny.write_text("server\tpattern\treason\nmini-ai\tVerify on mini-ai\ta test hazard\n")
            env = {"PATH": f"{bindir}:{os.environ['PATH']}", "FAKE_GH_BOARD": str(board)}
            out = io.StringIO()
            with (
                mock.patch.dict(os.environ, env),
                mock.patch.object(ts, "expand_sha", lambda src, s: s + "0" * (40 - len(s))),
                mock.patch.object(ts, "refresh", lambda src: None),
                contextlib.redirect_stdout(out),
            ):
                ts.freeze(entries, d / "cases", force=False, deny=deny)
            return json.loads((d / "cases" / "1304-h1" / "meta.json").read_text()), out.getvalue()

    def test_freeze_flags_a_hand_off_whose_verify_names_a_denied_workload(self):
        meta, said = self._freeze_with_deny()
        self.assertIn("1304-h1: flagged", said)
        self.assertIn("a test hazard", said)
        self.assertEqual(["Verify on mini-ai", "a test hazard"], meta["denied"])


if __name__ == "__main__":
    unittest.main()

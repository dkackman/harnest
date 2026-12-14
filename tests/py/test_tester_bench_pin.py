"""pin_suites: a replay's harness copy sees the regression suites as of the real verdict (harnest#432)."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from harness import tester_bench_session as sess


def git(repo, *a, date=None):
    env = dict(os.environ)
    if date:
        env.update(GIT_COMMITTER_DATE=date, GIT_AUTHOR_DATE=date)
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


class PinSuites(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        git(self.repo, "init", "-q")
        self.suite = self.repo / "regression-suite-complete.md"
        self.suite.write_text("old\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "old", date="2026-01-01T00:00:00Z")
        self.suite.write_text("old\nnew\n")
        git(self.repo, "commit", "-qam", "new", date="2026-08-01T00:00:00Z")
        self.base = git(self.repo, "rev-parse", "HEAD")

    def tearDown(self):
        self.tmp.cleanup()

    def test_pins_to_the_last_commit_before_the_verdict_and_commits_it(self):
        rev = sess.pin_suites(self.repo, "2026-06-01T00:00:00Z", self.base)
        self.assertEqual(git(self.repo, "rev-parse", f"{self.base}~1"), rev)
        self.assertEqual("old\n", self.suite.read_text())
        self.assertEqual("", git(self.repo, "status", "--porcelain"))

    def test_no_older_commit_takes_the_base_not_an_earlier_pin(self):
        sess.pin_suites(self.repo, "2026-06-01T00:00:00Z", self.base)
        self.assertEqual("", sess.pin_suites(self.repo, "2025-01-01T00:00:00Z", self.base))
        self.assertEqual("old\nnew\n", self.suite.read_text())

    def test_a_later_case_skips_an_earlier_pin(self):
        sess.pin_suites(self.repo, "2026-06-01T00:00:00Z", self.base)
        self.assertEqual(self.base, sess.pin_suites(self.repo, "2026-09-01T00:00:00Z", self.base))
        self.assertEqual("old\nnew\n", self.suite.read_text())


if __name__ == "__main__":
    unittest.main()

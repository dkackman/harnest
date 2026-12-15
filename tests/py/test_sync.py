"""harness/sync.py: the loop's checkout pushes its own `main` (suite landings, curator
applications, regression commits) to GitHub, never by force and never by changing the
running checkout's files (R18: the loop runs from its own checkout since 2026-12-14)."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from harness import sync


def g(d, *a):
    return subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True, check=True).stdout.strip()


class PushMain(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(os.path.realpath(tmp.name))
        self.origin = self.t / "origin.git"
        g(self.t, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.loop = self.t / "loop"
        self.don = self.t / "don"
        seed = self.t / "seed"
        g(self.t, "init", "-q", "-b", "main", str(seed))
        self.ident(seed)
        (seed / "suite.md").write_text("### C-F001\n")
        (seed / "code.py").write_text("x = 1\n")
        g(seed, "add", "-A")
        g(seed, "commit", "-qm", "seed")
        g(seed, "push", "-q", str(self.origin), "main")
        for d in (self.loop, self.don):
            g(self.t, "clone", "-q", str(self.origin), str(d))
            self.ident(d)
        self.said = []

    def ident(self, d):
        g(d, "config", "user.name", "t")
        g(d, "config", "user.email", "t@t")

    def commit(self, d, f, text, msg):
        p = Path(d, f)
        p.write_text((p.read_text() if p.exists() else "") + text)
        g(d, "add", f)
        g(d, "commit", "-qm", msg)

    def land(self, text="### C-F002\n"):
        self.commit(self.loop, "suite.md", text, "regression: tester added case")

    def push(self, **kw):
        return sync.push_main(str(self.loop), self.said.append, **kw)

    def remote_main(self):
        return g(self.origin, "rev-parse", "refs/heads/main")

    def warned(self, *needles):
        return any(s.startswith("[audit] WARNING") and all(n in s for n in needles) for s in self.said)

    def test_a_landing_ahead_of_github_is_pushed(self):
        self.land()
        self.assertEqual("pushed", self.push())
        self.assertEqual(g(self.loop, "rev-parse", "main"), self.remote_main())

    def test_nothing_to_push_does_nothing_and_says_nothing(self):
        before = self.remote_main()
        self.assertEqual("current", self.push())
        self.assertEqual(before, self.remote_main())
        self.assertEqual([], self.said)

    def test_behind_github_is_left_for_dons_pull(self):
        # the running checkout's files never change under it: no fast-forward here
        self.commit(self.don, "code.py", "y = 2\n", "code change")
        g(self.don, "push", "-q", "origin", "main")
        head = g(self.loop, "rev-parse", "main")
        self.assertEqual("current", self.push())
        self.assertEqual(head, g(self.loop, "rev-parse", "main"))
        self.assertEqual("x = 1\n", (self.loop / "code.py").read_text())

    def test_diverged_is_merged_outside_the_checkout_and_pushed(self):
        self.commit(self.don, "code.py", "y = 2\n", "code change")
        g(self.don, "push", "-q", "origin", "main")
        self.land()
        head = g(self.loop, "rev-parse", "main")
        self.assertEqual("merged", self.push())
        remote = self.remote_main()
        # both sides are on GitHub, and the loop's main is an ancestor: Don's pull fast-forwards
        g(self.loop, "fetch", "-q", "origin")
        g(self.loop, "merge-base", "--is-ancestor", head, remote)
        self.assertIn("C-F002", g(self.origin, "show", f"{remote}:suite.md"))
        self.assertIn("y = 2", g(self.origin, "show", f"{remote}:code.py"))
        # the running checkout is untouched, and no temporary worktree is left registered
        self.assertEqual(head, g(self.loop, "rev-parse", "HEAD"))
        self.assertEqual("x = 1\n", (self.loop / "code.py").read_text())
        self.assertEqual(1, len(g(self.loop, "worktree", "list").splitlines()))

    def test_a_merge_conflict_keeps_it_local_with_a_warning(self):
        self.commit(self.don, "suite.md", "### C-F002 Don's\n", "don's case")
        g(self.don, "push", "-q", "origin", "main")
        self.land("### C-F002 the loop's\n")
        before = self.remote_main()
        self.assertEqual("conflict", self.push())
        self.assertEqual(before, self.remote_main())
        self.assertTrue(self.warned("not pushed"), self.said)
        self.assertEqual(1, len(g(self.loop, "worktree", "list").splitlines()))

    def test_a_rejected_push_is_retried_after_a_fetch(self):
        # the first push is refused (GitHub moved between the fetch and the push)
        hook = self.origin / "hooks" / "pre-receive"
        marker = self.t / "refused-once"
        hook.write_text(f'#!/bin/sh\n[ -e "{marker}" ] && exit 0\ntouch "{marker}"\nexit 1\n')
        hook.chmod(0o755)
        self.land()
        self.assertEqual("pushed", self.push())
        self.assertEqual(g(self.loop, "rev-parse", "main"), self.remote_main())

    def test_a_push_that_keeps_failing_is_a_warning_not_a_force(self):
        hook = self.origin / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        before = self.remote_main()
        self.land()
        self.assertEqual("error", self.push())
        self.assertEqual(before, self.remote_main())
        self.assertTrue(self.warned("not pushed"), self.said)

    def test_an_unreachable_github_is_a_warning(self):
        g(self.loop, "remote", "set-url", "origin", str(self.t / "nowhere.git"))
        self.land()
        self.assertEqual("error", self.push())
        self.assertTrue(self.warned("fetch"), self.said)

    def test_another_fetch_in_the_checkout_cannot_change_what_is_merged(self):
        # FETCH_HEAD is shared: a fetch of another branch must not become what is pushed to main
        self.commit(self.don, "code.py", "y = 2\n", "code change")
        g(self.don, "push", "-q", "origin", "main")
        g(self.don, "checkout", "-q", "-b", "other")
        self.commit(self.don, "code.py", "z = 3\n", "other branch")
        g(self.don, "push", "-q", "origin", "other")
        self.land()
        real = sync.git

        def git(*a, **k):
            r = real(*a, **k)
            if a[2:3] == ("fetch",):
                real("-C", str(self.loop), "fetch", "-q", "origin", "other")
            return r

        from unittest import mock

        with mock.patch.object(sync, "git", git):
            self.assertEqual("merged", self.push())
        self.assertNotIn("z = 3", g(self.origin, "show", "refs/heads/main:code.py"))


class SayOnChange(unittest.TestCase):
    def test_a_repeated_line_is_said_once_until_it_changes(self):
        said = []
        say = sync.SayOnChange(said.append)
        for line in ("[audit] WARNING: a", "[audit] WARNING: a", "[audit] WARNING: b", "[audit] WARNING: a"):
            say(line)
        self.assertEqual(["[audit] WARNING: a", "[audit] WARNING: b", "[audit] WARNING: a"], said)


if __name__ == "__main__":
    unittest.main()

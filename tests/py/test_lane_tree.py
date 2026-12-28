"""harness/lane_tree.py: a regression session's own suite tree when it runs as an agent user (R18)."""

import os
import signal
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from harness import agent_user, gitops, lane_tree, session, suite_tree

SUITE = "### S-F001 — first\nexpected: one.\n"
LEM = SimpleNamespace(name="lem", primary=True)
MINI = SimpleNamespace(name="mini-ai", primary=False)


def g(d, *a):
    return subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True, check=True).stdout.strip()


class Lane(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.h = Path(os.path.realpath(tmp.name)) / "harnest"
        self.h.mkdir()
        g(self.h, "init", "-q", "-b", "main")
        g(self.h, "config", "user.name", "t")
        g(self.h, "config", "user.email", "t@t")
        (self.h / ".gitignore").write_text("logs/\n")
        (self.h / "regression-suite-smoke.md").write_text(SUITE)
        (self.h / "regression-perf").mkdir()
        (self.h / "regression-perf" / "S-F001.jsonl").write_text("{}\n")
        g(self.h, "add", "-A")
        g(self.h, "commit", "-qm", "init")
        (self.h / "logs").mkdir()
        self.said = []
        env = mock.patch.dict(os.environ, {"AGENT_ROOT": str(self.h.parent)})
        env.start()
        self.addCleanup(env.stop)
        patch = mock.patch.object(agent_user, "checked_gid", lambda u: os.getgid())
        patch.start()
        self.addCleanup(patch.stop)

    def make(self, server=LEM, name="regression-lem"):
        return lane_tree.LaneTree(self.h, self.h / "logs", name, server, "harnest-tester", self.said.append)

    def land(self, tree):
        return tree.land("regression: update smoke", "Claude X", "noreply@anthropic.com")

    def append(self, tree, rel, text):
        p = Path(tree.path) / rel
        with open(p, "a") as f:
            f.write(text)

    def test_an_edit_lands_on_main_and_the_tree_goes(self):
        t = self.make()
        self.assertFalse(Path(t.path).is_relative_to(self.h))
        self.append(t, "regression-suite-smoke.md", "\n### S-F002 — second\nexpected: two.\n")
        self.append(t, "regression-perf/S-F001.jsonl", '{"v": 1}\n')
        self.assertEqual("", g(self.h, "status", "--porcelain"))  # the checkout is never edited
        self.assertEqual("landed", self.land(t))
        self.assertIn("S-F002", (self.h / "regression-suite-smoke.md").read_text())
        self.assertIn('{"v": 1}', (self.h / "regression-perf/S-F001.jsonl").read_text())
        self.assertIn("Co-Authored-By: Claude X", g(self.h, "log", "-1", "--format=%B"))
        self.assertFalse(os.path.exists(t.path))
        self.assertEqual([], [n for n in os.listdir(self.h / "logs") if "suite-commit.lock" in n])

    def test_two_lanes_both_land(self):
        a, b = self.make(name="fleet-lem-1"), self.make(name="fleet-lem-2")
        for t in (a, b):
            self.append(t, "regression-suite-smoke.md", f"\n### S-F002 — from {t.name}\nexpected: x.\n")
        self.assertEqual(["landed", "landed"], [self.land(a), self.land(b)])
        text = (self.h / "regression-suite-smoke.md").read_text()
        self.assertIn("### S-F002 — from fleet-lem-1", text)
        self.assertIn("### S-F003 — from fleet-lem-2", text)  # the second one's id was taken
        self.assertTrue(any("WARNING: S-F002 is now S-F003" in s for s in self.said), self.said)

    def test_the_drivers_results_do_not_stop_a_landing(self):
        t = self.make()
        self.append(t, "regression-suite-smoke.md", "\n### S-F002 — second\nexpected: two.\n")
        (self.h / "regression-results").mkdir()
        (self.h / "regression-results" / "S-F001.jsonl").write_text("{}\n")
        self.assertEqual("landed", self.land(t))
        lane_tree.commit_results(
            self.h, self.h / "logs", [self.h / "regression-results"], "results", "C", "c@x", self.said.append
        )
        self.assertEqual("", g(self.h, "status", "--porcelain"))

    def test_results_written_in_the_tree_are_kept_aside_not_landed(self):
        t = self.make()
        (Path(t.path) / "regression-results").mkdir()
        self.append(t, "regression-results/S-F001.jsonl", '{"forged": true}\n')
        self.assertEqual("stranded", self.land(t))
        self.assertFalse((self.h / "regression-results").exists())
        self.assertIn("suite-stranded/regression-lem", g(self.h, "branch", "--list"))

    def test_another_server_lands_its_own_history_only(self):
        t = self.make(MINI, "regression-mini-ai")
        self.append(t, "regression-perf/mini-ai/S-F001.jsonl", '{"v": 2}\n')  # its directory is there
        self.append(t, "regression-suite-smoke.md", "\n### S-F002 — not its to add\n")
        self.assertEqual("stranded", self.land(t))
        self.assertTrue((self.h / "regression-perf/mini-ai/S-F001.jsonl").is_file())
        self.assertNotIn("S-F002", (self.h / "regression-suite-smoke.md").read_text())
        self.assertIn("suite-stranded/regression-mini-ai", g(self.h, "branch", "--list"))

    def test_the_session_is_pointed_at_its_tree(self):
        t = self.make()
        self.assertEqual(
            {"HARNEST_SESSION_TREE": t.path, "HARNEST_SESSION_BASE": g(self.h, "rev-parse", "main")}, t.env
        )
        self.assertEqual(Path(t.path) / "regression-suite-smoke.md", t.map(self.h / "regression-suite-smoke.md"))

    def test_a_suite_that_is_not_on_main_is_refused(self):
        t = self.make()
        (self.h / "regression-suite-new.md").write_text(SUITE)
        for p in (self.h / "regression-suite-new.md", "/etc/hosts"):
            with self.assertRaisesRegex(lane_tree.LaneTreeError, "is not a file on main"):
                t.map(p)

    def test_a_tree_that_cannot_be_shared_is_not_left(self):
        with (
            mock.patch.object(agent_user, "share_tree", side_effect=agent_user.HandOverError("staff")),
            self.assertRaisesRegex(lane_tree.LaneTreeError, "could not share"),
        ):
            self.make()
        self.assertEqual(1, len(g(self.h, "worktree", "list").splitlines()))

    def test_a_failed_landing_keeps_the_tree(self):
        t = self.make()
        with mock.patch.object(suite_tree, "land", side_effect=OSError("disk")):
            self.assertEqual("error", self.land(t))
        self.assertTrue(os.path.isdir(t.path))
        self.assertTrue(any("left in place" in s for s in self.said), self.said)

    def test_only_from_a_checkout_of_main(self):
        lane_tree.check_checkout(self.h)
        g(self.h, "checkout", "-q", "-b", "other")
        with self.assertRaisesRegex(lane_tree.LaneTreeError, "is on other, not main"):
            lane_tree.check_checkout(self.h)

    def test_only_a_checkout_the_agent_user_can_work_beside(self):
        with (
            mock.patch.dict(os.environ, {"AGENT_ROOT": str(self.h.parent / "elsewhere")}),
            self.assertRaisesRegex(lane_tree.LaneTreeError, "is not under .*/elsewhere"),
        ):
            lane_tree.check_checkout(self.h)

    def test_a_stop_during_a_landing_waits_for_it(self):
        keep_signals(self)
        t = self.make()
        self.append(t, "regression-suite-smoke.md", "\n### S-F002 — second\nexpected: two.\n")
        (self.h / "other.md").write_text("main moved\n")
        g(self.h, "add", "-A")
        g(self.h, "commit", "-qm", "other")
        rebase = suite_tree._rebase

        def stopped(*a):
            signal.raise_signal(signal.SIGTERM)
            return rebase(*a)

        session.stop_once()
        with mock.patch.object(suite_tree, "_rebase", stopped), self.assertRaises(SystemExit) as e:
            self.land(t)
        self.assertEqual(143, e.exception.code)
        self.assertIn("S-F002", (self.h / "regression-suite-smoke.md").read_text())
        self.assertFalse(os.path.exists(t.path))

    def test_a_tree_killed_in_its_landing_rebase_is_kept(self):
        t = self.make()
        self.append(t, "regression-suite-smoke.md", "\n### S-F002 — second\nexpected: two.\n")
        g(t.path, "commit", "-qam", "the landing")
        work = g(t.path, "rev-parse", "HEAD")
        g(t.path, "checkout", "-q", "--detach", "main")  # where git's rebase has HEAD at the time
        state = Path(g(t.path, "rev-parse", "--absolute-git-dir")) / "rebase-merge"
        state.mkdir()
        (state / "orig-head").write_text(work + "\n")
        self.make()
        self.assertEqual(work, g(self.h, "rev-parse", "suite-stranded/regression-lem"))

    def test_the_prompts_text_is_the_trees(self):
        t = self.make()
        suite_file = self.h / "regression-suite-smoke.md"
        self.append(t, "regression-suite-smoke.md", "\n### S-F002 — second\nexpected: two.\n")
        self.assertIn("expected: two.", t.case_text(suite_file, ["S-F002"], "smoke"))
        self.assertEqual([], self.said)

    def test_a_swapped_suite_file_is_not_followed(self):
        t = self.make()
        suite_file, theirs = self.h / "regression-suite-smoke.md", Path(t.path) / "regression-suite-smoke.md"
        secret = self.h.parent / "secret"
        secret.write_text("### S-F001 — secret\n")
        for swap in (lambda: os.symlink(secret, theirs), lambda: os.link(secret, theirs), lambda: os.mkfifo(theirs)):
            theirs.unlink()
            swap()
            self.said.clear()
            text = t.case_text(suite_file, ["S-F001"], "smoke")
            self.assertIn("expected: one.", text)  # the checkout's
            self.assertNotIn("secret", text)
            self.assertIn("could not read regression-suite-smoke.md", self.said[0])


def keep_signals(case):
    for s in gitops.STOP_SIGNALS:
        case.addCleanup(signal.signal, s, signal.getsignal(s))


class Shutdown(unittest.TestCase):
    """session.shutdown(): what runs is stopped, and nothing starts after it."""

    def setUp(self):
        self.addCleanup(session._STOPPING.clear)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.log = SimpleNamespace(say=lambda m: None, append=lambda m: None)

    def attempt(self, argv):
        return session._attempt(
            argv, str(self.d), dict(os.environ), "l", self.d / "j", self.d / "l", self.d / "last", self.log
        )

    def test_a_running_session_is_stopped_and_no_other_starts(self):
        rcs = []
        th = threading.Thread(target=lambda: rcs.append(self.attempt(["sleep", "30.9"])))
        th.start()
        for _ in range(100):
            if session._LIVE:
                break
            time.sleep(0.05)
        session.shutdown()
        th.join(5)
        self.assertEqual([-signal.SIGTERM], rcs)
        with self.assertRaisesRegex(OSError, "the driver is stopping"):
            self.attempt(["touch", str(self.d / "ran")])
        self.assertFalse((self.d / "ran").exists())

    def test_a_second_stop_does_not_cut_the_first_short(self):
        keep_signals(self)
        session.stop_once()
        slow = f"trap 'sleep 1.5; touch {self.d}/ended; exit' TERM; echo $$ > {self.d}/pid; while :; do sleep 0.1; done"

        def stop_twice():
            while not (self.d / "pid").exists():
                time.sleep(0.05)
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(0.5)
            os.kill(os.getpid(), signal.SIGINT)

        th = threading.Thread(target=stop_twice)
        th.start()
        with self.assertRaises(SystemExit) as e:
            self.attempt(["bash", "-c", slow])
        th.join()
        self.assertEqual(143, e.exception.code)
        self.assertTrue((self.d / "ended").exists())  # it was waited for
        self.assertEqual(set(), session._LIVE)

    def test_an_agent_sessions_group_is_killed_however_it_ended(self):
        killed = []
        with mock.patch.object(agent_user, "kill_group", lambda pgid, sig, user: killed.append((sig, user))):
            rc = session._attempt(
                ["true"],
                str(self.d),
                dict(os.environ),
                "l",
                self.d / "j",
                self.d / "l",
                self.d / "last",
                self.log,
                user="harnest-tester",
            )
        self.assertEqual((0, [(signal.SIGKILL, "harnest-tester")]), (rc, killed))


if __name__ == "__main__":
    unittest.main()

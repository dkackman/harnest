"""harness/tester_bench_server.py: hold mini-ai, deploy a case's commit, put develop back (harnest#432)."""

import os
import pathlib
import tempfile
import unittest
from unittest import mock

from harness import deploy
from harness import tester_bench_server as tbs


class Server:
    name, suffix = "mini-ai", ".mini-ai"


SHA = "aa9e8169" + "0" * 32
DEVELOP = "abdef931" + "1" * 32


class Hold(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.logs = pathlib.Path(d.name)
        self.lock = self.logs / ".driver.lock.mini-ai"

    def own(self, line):
        self.lock.mkdir()
        (self.lock / "owner").write_text(line + "\n")

    def test_refuses_when_lock_held_by_live_pid(self):
        self.own(f"{os.getpid()} run-loop")
        with self.assertRaises(tbs.Held) as e:
            tbs.hold(self.logs, Server(), print)
        self.assertIn("run-loop", str(e.exception))
        self.assertIn(str(os.getpid()), str(e.exception))

    def test_takes_a_dead_holders_lock(self):
        self.own("999999 run-loop")
        tbs.hold(self.logs, Server(), lambda s: None)
        self.assertEqual((self.lock / "owner").read_text().strip(), f"{os.getpid()} tester-bench")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.lock, ignore_errors=True))


class Deploy(unittest.TestCase):
    def patch(self, run=(True, f" @ {SHA[:8]}"), pre="mps on mini-ai.lan"):
        p = [mock.patch.object(deploy, "run_deploy", return_value=run)]
        if isinstance(pre, Exception):
            p.append(mock.patch.object(deploy, "preflight", side_effect=pre))
        else:
            p.append(mock.patch.object(deploy, "preflight", return_value=pre))
        for x in p:
            x.start()
            self.addCleanup(x.stop)

    def test_deploy_commit_ok(self):
        self.patch()
        self.assertEqual(tbs.deploy_commit(Server(), SHA, "u", "t", print), (True, f" @ {SHA[:8]}"))
        deploy.run_deploy.assert_called_once()
        self.assertEqual(deploy.run_deploy.call_args.args[2], SHA)

    def test_deploy_commit_head_mismatch_is_not_ok(self):
        self.patch(run=(True, " @ 1111111"))
        self.assertEqual(tbs.deploy_commit(Server(), SHA, "u", "t", print), (False, " @ 1111111"))

    def test_deploy_commit_failed_deploy_is_not_ok(self):
        self.patch(run=(False, "unknown"))
        self.assertFalse(tbs.deploy_commit(Server(), SHA, "u", "t", print)[0])

    def test_deploy_commit_preflight_error_is_not_ok(self):
        self.patch(pre=deploy.PreflightError("no dw server answering"))
        self.assertFalse(tbs.deploy_commit(Server(), SHA, "u", "t", print)[0])


class Restore(unittest.TestCase):
    def test_restore_retries_then_succeeds(self):
        with (
            mock.patch.object(
                deploy, "run_deploy", side_effect=[(True, " @ 1111111"), (True, f"develop @ {DEVELOP[:8]}")]
            ) as rd,
            mock.patch.object(deploy, "preflight", return_value="mps"),
        ):
            self.assertTrue(tbs.restore(Server(), "u", "t", DEVELOP, lambda s: None))
        self.assertEqual([c.args[2] for c in rd.call_args_list], ["develop", "develop"])

    def test_restore_failure_marks_and_exits_3(self):
        with (
            mock.patch.object(deploy, "run_deploy", return_value=(True, " @ 1111111")) as rd,
            mock.patch.object(deploy, "preflight", return_value="mps"),
        ):
            self.assertFalse(tbs.restore(Server(), "u", "t", DEVELOP, lambda s: None))
        self.assertEqual(rd.call_count, 3)

    def test_restore_needs_the_develop_branch_not_just_the_sha(self):
        with (
            mock.patch.object(deploy, "run_deploy", return_value=(True, f" @ {DEVELOP[:8]}")),
            mock.patch.object(deploy, "preflight", return_value="mps"),
        ):
            self.assertFalse(tbs.restore(Server(), "u", "t", DEVELOP, lambda s: None, tries=1))


if __name__ == "__main__":
    unittest.main()

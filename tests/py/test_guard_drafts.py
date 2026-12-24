"""guard.py's contract-runner rule: whose drafts the tester may run (harnest#453). The drafts
folder is shared by every session user, so a draft must be the session's own, in a folder
nobody but root, the harness's owner or the session itself owns. Owners are tried by
changing who the hook thinks it is: a test cannot make another user's file."""

import os
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[2]
PATH = REPO / "agent-settings/hooks/guard.py"
guard = types.ModuleType("guard_under_test")
guard.__file__ = str(PATH)
with mock.patch.object(sys, "argv", ["guard.py", "consumer"]):  # it reads its role as it loads
    source, main_call, _ = PATH.read_text().rpartition("\ntry:\n    main()\n")  # all but the hook call itself
    assert main_call, "guard.py no longer ends in its main() call"
    exec(compile(source, str(PATH), "exec"), guard.__dict__)


class Denied(Exception):
    pass


def deny(msg):
    raise Denied(msg)


class Drafts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        (pathlib.Path(self.d) / "C-F1.json").write_text("{}")
        for p in (mock.patch.object(guard, "CONTRACT_DRAFTS", self.d), mock.patch.object(guard, "deny", deny)):
            p.start()
            self.addCleanup(p.stop)

    def run_draft(self, root, uid):
        cmd = "python3 %s --cases-dir %s C-F1" % (os.path.join(root, guard.CONTRACT_RUN), self.d)
        with (
            mock.patch.dict(os.environ, {"HARNEST_ROLE": "tester", "HARNEST_ROOT": root}),
            mock.patch.object(guard.os, "getuid", return_value=uid),
        ):
            guard.consumer_python_rule(cmd, [cmd.split()])

    def test_runs_the_sessions_own_draft(self):
        self.run_draft(str(REPO), os.getuid())

    def test_refuses_a_draft_another_user_wrote(self):
        with self.assertRaisesRegex(Denied, "C-F1.json belongs to another user"):
            self.run_draft(str(REPO), os.getuid() + 1)

    def test_refuses_a_folder_another_user_owns(self):
        with self.assertRaisesRegex(Denied, "belongs to another user, who could replace a draft"):
            self.run_draft("/", os.getuid() + 1)

    def run_setup_spec(self, uid):
        spec = "/tmp/dw-setup-gd%d.json" % os.getpid()
        pathlib.Path(spec).write_text("{}")
        self.addCleanup(os.unlink, spec)
        cmd = "python3 %s %s" % (REPO / guard.DW_SETUP, spec)
        with (
            mock.patch.dict(os.environ, {"HARNEST_ROLE": "tester", "HARNEST_ROOT": str(REPO)}),
            mock.patch.object(guard.os, "getuid", return_value=uid),
        ):
            guard.consumer_python_rule(cmd, [cmd.split()])

    def test_runs_the_sessions_own_setup_spec(self):
        self.run_setup_spec(os.getuid())

    def test_refuses_a_setup_spec_another_user_wrote(self):
        with self.assertRaisesRegex(Denied, "dw-setup-gd.* belongs to another user"):
            self.run_setup_spec(os.getuid() + 1)


if __name__ == "__main__":
    unittest.main()

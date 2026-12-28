"""harness/agent_clone.py: run a command in the agent clone, as harnest-agent at AGENT_USERS=all."""

import os
import signal
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from harness import agent_clone

REPO = Path(__file__).resolve().parents[2]
ALL = {"AGENT_USERS": "all", "AGENT_ROOT": "/r"}


def stub_run(captured):
    def run(argv, **kw):
        captured.append((argv, kw))
        return subprocess.CompletedProcess(argv, 0, "ok", "")

    return run


class Run(unittest.TestCase):
    def test_below_all_runs_directly(self):
        for mode in ("0", "consumer"):
            got = []
            with mock.patch.object(subprocess, "run", stub_run(got)):
                cp = agent_clone.run(["git", "-C", "/x", "status"], environ={"AGENT_USERS": mode})
            self.assertEqual(got[0][0], ["git", "-C", "/x", "status"])
            self.assertEqual(cp.stdout, "ok")

    def test_at_all_wraps_as_code_agent(self):
        got = []
        with mock.patch.object(subprocess, "run", stub_run(got)):
            agent_clone.run(["git", "status"], cwd="/c", environ=ALL)
        self.assertEqual(
            got[0][0][:8],
            ["sudo", "-n", "-u", "harnest-agent", "-H", "--preserve-env=", "/r/bin/agent-exec", "git"],
        )
        self.assertEqual(got[0][1]["cwd"], "/c")

    def test_no_cwd_runs_in_root_not_the_drivers(self):
        for mode in ("0", "all"):
            got = []
            with mock.patch.object(subprocess, "run", stub_run(got)):
                agent_clone.run(["git", "status"], environ={"AGENT_USERS": mode})
            self.assertEqual(got[0][1]["cwd"], "/", mode)

    def test_at_all_passes_no_don_env(self):
        got = []
        env = {"GH_TOKEN": "t", "GIT_DIR": "/d", "PYTHONPATH": "/p"}
        with mock.patch.dict(os.environ, env), mock.patch.object(subprocess, "run", stub_run(got)):
            agent_clone.run(["git", "status"], environ=ALL)
        self.assertEqual(got[0][0][5], "--preserve-env=")

    def test_timeout_kills_through_sudo(self):
        class Hung:
            pid = 4242
            returncode = None

            def communicate(self, timeout=None):
                if timeout == 0.1:
                    raise subprocess.TimeoutExpired("x", timeout)
                return "", ""

        with (
            mock.patch.object(subprocess, "Popen", return_value=Hung()),
            mock.patch.object(agent_clone.agent_user, "kill_group") as kill,
        ):
            cp = agent_clone.run(["git", "fetch"], timeout=0.1, environ=ALL)
        self.assertEqual(cp.returncode, 124)
        self.assertIn("timed out", cp.stderr)
        kill.assert_called_once_with(4242, signal.SIGKILL, "harnest-agent")

    def test_below_all_timeout_kills_directly(self):
        cp = agent_clone.run(["sleep", "30"], timeout=0.2, environ={"AGENT_USERS": "0"})
        self.assertEqual(cp.returncode, 124)

    def test_git_is_gitops_git_shaped(self):
        cp = agent_clone.git("--version", environ={"AGENT_USERS": "0"})
        self.assertEqual(cp.returncode, 0)
        self.assertTrue(cp.stdout.startswith("git version"))
        self.assertEqual(agent_clone.git("--version", environ={"AGENT_USERS": "0"}, timeout=20).returncode, 0)

    def test_user(self):
        self.assertIsNone(agent_clone.user({"AGENT_USERS": "consumer"}))
        self.assertEqual(agent_clone.user(ALL), "harnest-agent")


class Cli(unittest.TestCase):
    def cli(self, *a):
        env = {**os.environ, "AGENT_USERS": "0"}
        return subprocess.run(
            [sys.executable, "-m", "harness.agent_clone", *a], cwd=REPO, env=env, capture_output=True, text=True
        )

    def test_cli_passes_exit_code(self):
        self.assertEqual(self.cli("run", "/tmp", "--", "sh", "-c", "exit 3").returncode, 3)

    def test_cli_passes_streams(self):
        raw = subprocess.run(
            [sys.executable, "-m", "harness.agent_clone", "run", "/tmp", "printf", r"\351"],
            cwd=REPO, env={**os.environ, "AGENT_USERS": "0"}, capture_output=True)  # fmt: skip
        self.assertEqual(raw.stdout, b"\xe9")  # not UTF-8, passed on as it is
        cp = self.cli("run", "/tmp", "--", "sh", "-c", "echo out; echo err >&2")
        self.assertEqual((cp.stdout, cp.stderr), ("out\n", "err\n"))


if __name__ == "__main__":
    unittest.main()

"""harness/session.py mcp_status and harness/deploy.py ssh_error: the fleet's
preflight that a session can reach its server (harnest#419)."""

import os
import pathlib
import tempfile
import time
import unittest
from unittest import mock

from harness import deploy, session
from harness.drivers import fleet


def fake(d, body):
    p = pathlib.Path(d) / "claude"
    p.write_text("#!/usr/bin/env bash\n" + body)
    p.chmod(0o755)
    return str(p)


INIT = """printf '{"type":"system","subtype":"init","mcp_servers":[{"name":"dw","status":"%s","source":"dynamic"}]}\\n' "$1"\n"""


class McpStatus(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def status(self, body, timeout=10):
        exe = fake(self.tmp.name, body)
        return session.mcp_status(
            ["--mcp-config", "x"], env=dict(os.environ), cwd=self.tmp.name, timeout=timeout, exe=exe
        )

    def test_a_failed_server_reads_failed(self):
        self.assertEqual("failed", self.status(INIT.replace('"$1"', "failed")))

    def test_a_connected_one_reads_connected_and_the_session_is_stopped_at_init(self):
        started = time.time()
        self.assertEqual("connected", self.status(INIT.replace('"$1"', "connected") + "sleep 30\n"))
        self.assertLess(time.time() - started, 10)

    def test_no_init_in_time_is_none(self):
        started = time.time()
        self.assertIsNone(self.status("sleep 30\n", timeout=1))
        self.assertLess(time.time() - started, 10)

    def test_an_init_with_no_server_list_is_none(self):
        self.assertIsNone(self.status("""printf '{"type":"system","subtype":"init","model":"m"}\\n'\n"""))

    def test_a_claude_that_will_not_start_is_none(self):
        self.assertIsNone(
            session.mcp_status([], env=dict(os.environ), cwd=self.tmp.name, exe=self.tmp.name + "/no-such-claude")
        )


class SshOk(unittest.TestCase):
    def test_a_local_server_needs_no_ssh(self):
        class S:
            local = True
            host = "nowhere.invalid"

        self.assertTrue(deploy.ssh_ok(S()))
        self.assertIsNone(deploy.ssh_error(S()))


class SshError(unittest.TestCase):
    """The reason ssh gave, for the refusal message."""

    class S:
        local = False
        host = "beta"

    def error(self, body):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "ssh"
            p.write_text("#!/usr/bin/env bash\n" + body)
            p.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": d + os.pathsep + os.environ["PATH"]}):
                self.assertEqual(deploy.ssh_error(self.S()) is None, deploy.ssh_ok(self.S()))
                return deploy.ssh_error(self.S())

    def test_an_answer_is_no_error_even_with_a_warning(self):
        self.assertIsNone(self.error("echo 'Warning: added beta' >&2\n"))

    def test_the_stderr_is_the_reason_on_one_line(self):
        self.assertEqual(
            "exit 255: Warning: x ssh: connect to host beta port 22: No route to host",
            self.error(
                "printf 'Warning: x\\r\\nssh: connect to host beta port 22: No route to host\\r\\n' >&2; exit 255\n"
            ),
        )

    def test_a_long_stderr_keeps_its_end(self):
        e = self.error("printf 'x%.0s' {1..2000} >&2; echo ' the cause' >&2; exit 255\n")
        self.assertTrue(e.endswith("the cause"))
        self.assertLess(len(e), 400)

    def test_a_silent_failure_gives_the_exit_code(self):
        self.assertEqual("exit 1: no error output", self.error("exit 1\n"))

    def test_undecodable_stderr_is_no_crash(self):
        self.assertIn("exit 255", self.error("printf '\\377bad' >&2; exit 255\n"))

    def test_a_timeout_and_a_missing_ssh_say_so(self):
        with mock.patch.object(deploy.subprocess, "run", side_effect=deploy.subprocess.TimeoutExpired("ssh", 20)):
            self.assertEqual("no answer in 20s", deploy.ssh_error(self.S()))
        with mock.patch.object(deploy.subprocess, "run", side_effect=FileNotFoundError("no ssh")):
            self.assertIn("no ssh", deploy.ssh_error(self.S()))

    def test_the_fleet_refusal_carries_it(self):
        s = mock.Mock(server=self.S())
        with mock.patch.object(deploy, "ssh_error", return_value="exit 255: No route to host"):
            why = fleet.Fleet.preflight(mock.Mock(), "beta", s)
        self.assertIn("cannot reach beta from a session", why)
        self.assertTrue(why.endswith("(ssh beta true failed: exit 255: No route to host)"))


if __name__ == "__main__":
    unittest.main()

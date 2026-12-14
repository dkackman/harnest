"""harness/session.py mcp_status and harness/deploy.py ssh_ok: the fleet's
preflight that a session can reach its server (harnest#419)."""

import os
import pathlib
import tempfile
import time
import unittest

from harness import deploy, session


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


if __name__ == "__main__":
    unittest.main()

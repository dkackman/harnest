"""R18: which AGENT_USERS the regression drivers take, and whose dw they read the plugin from."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from harness.drivers import fleet, regression


class Mode(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.live = self.root / "harnest"
        (self.live / "logs" / "loop").mkdir(parents=True)

    def run_main(self, driver, users=None, recorded="all", checkout=None):
        """(exit status, stderr, the AGENT_USERS it went on with) of main, stopped at the profile."""
        (self.live / "logs/loop/state.json").write_text(json.dumps({"agent_users": recorded}))
        env = {"AGENT_ROOT": str(self.root), **({"AGENT_USERS": users} if users else {})}
        seen, said = [], io.StringIO()

        def load():
            seen.append(os.environ.get("AGENT_USERS"))
            raise driver.ProfileError("stop here")

        with (
            mock.patch.dict(os.environ, env),
            mock.patch.object(driver, "REPO", checkout or self.live),
            mock.patch.object(driver, "load", load),
            mock.patch.object(regression.signal, "signal"),
            redirect_stderr(said),
        ):
            if not users:
                os.environ.pop("AGENT_USERS", None)
            rc = driver.main(["smoke"])
        return rc, said.getvalue(), seen

    def test_the_live_checkout_takes_the_loops(self):
        for driver in (regression, fleet):
            rc, said, seen = self.run_main(driver)
            self.assertEqual((1, ["all"]), (rc, seen))
            self.assertIn("AGENT_USERS=all, as the loop runs", said)

    def test_a_set_one_wins(self):
        for driver in (regression, fleet):
            self.assertEqual(["0"], self.run_main(driver, users="0")[2])

    def test_another_checkout_is_left_alone(self):
        for driver in (regression, fleet):
            self.assertEqual([None], self.run_main(driver, checkout=self.root)[2])

    def test_a_value_that_is_no_mode_stops_it(self):
        for driver in (regression, fleet):
            self.assertEqual((1, []), self.run_main(driver, recorded="nonsense")[::2])
            self.assertEqual((1, []), self.run_main(driver, users="nonsense")[::2])


class PluginSource(unittest.TestCase):
    """At `all` the clones are the agent's: Don's git reads his own mirror, never them."""

    def start(self, users, **env):
        said = io.StringIO()
        with mock.patch.dict(os.environ, {"AGENT_USERS": users, "AGENT_ROOT": "/no/such/root", **env}):
            r = regression.Regression(["smoke"])
            with redirect_stderr(said), self.assertRaises(regression.Abort):
                r.start()
        return r, said.getvalue()

    def test_all_reads_the_mirror(self):
        r, said = self.start("all", SOURCE_DIR="")
        self.assertEqual("harnest-tester", r.user)
        self.assertEqual("/no/such/root/mirror", str(r.source_dir.parent))
        self.assertIn("SOURCE_DIR not found: /no/such/root/mirror/", said)

    def test_all_refuses_a_source_dir(self):
        self.assertIn(
            "SOURCE_DIR is set, which AGENT_USERS=all does not support", self.start("all", SOURCE_DIR="/tmp")[1]
        )


if __name__ == "__main__":
    unittest.main()

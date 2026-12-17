"""R18 stage 2: the hand-run Python drivers refuse AGENT_USERS=all (they aim your git at the agent's clone)."""

import io
import os
import unittest
from contextlib import redirect_stderr
from unittest import mock

from harness.drivers import fleet, regression


class RefuseAll(unittest.TestCase):
    def refused(self, main):
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"AGENT_USERS": "all"}), redirect_stderr(err):
            rc = main(["smoke"])
        return rc, err.getvalue()

    def test_regression_refuses_all(self):
        rc, msg = self.refused(regression.main)
        self.assertNotEqual(0, rc)
        self.assertIn("AGENT_USERS=all is not supported by harness.drivers.regression", msg)

    def test_fleet_refuses_all(self):
        rc, msg = self.refused(fleet.main)
        self.assertNotEqual(0, rc)
        self.assertIn("AGENT_USERS=all is not supported by harness.drivers.fleet", msg)

    def test_regression_does_not_refuse_consumer(self):
        with (
            mock.patch.dict(os.environ, {"AGENT_USERS": "consumer"}),
            mock.patch.object(regression, "Regression", side_effect=regression.ProfileError("stop here")),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(1, regression.main(["smoke"]))


if __name__ == "__main__":
    unittest.main()

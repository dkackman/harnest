"""harness/profile.py: [suite.sets], named sets of levels (preflight)."""

import os
import tempfile
import unittest
from pathlib import Path

from harness.profile import ProfileError, load

SERVER = '[[servers]]\nname = "lem"\nhost = "lem"\ndir = "/d"\nbackend = "cuda"\n'
LEVELS = (
    '[[suite.levels]]\nname = "smoke"\nfile = "s.md"\n'
    '[[suite.levels]]\nname = "complete"\nfile = "c.md"\nimplies = "smoke"\n'
    '[[suite.levels]]\nname = "security"\nfile = "se.md"\n'
)


def profile(sets=""):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "profile.toml"
        p.write_text(SERVER + LEVELS + sets)
        return load(path=p)


class Sets(unittest.TestCase):
    def test_a_set_expands_to_its_levels_in_order(self):
        p = profile('[suite.sets]\npreflight = ["smoke", "security"]\n')
        self.assertEqual(p.expand("preflight"), ["smoke", "security"])

    def test_a_level_is_itself_and_all_is_every_level(self):
        p = profile('[suite.sets]\npreflight = ["smoke", "security"]\n')
        self.assertEqual(p.expand("security"), ["security"])
        self.assertEqual(p.expand("all"), ["smoke", "complete", "security"])
        self.assertIsNone(p.expand("nosuch"))

    def test_choices_name_levels_then_sets_then_all(self):
        p = profile('[suite.sets]\npreflight = ["smoke", "security"]\n')
        self.assertEqual(p.choices(), ["smoke", "complete", "security", "preflight", "all"])

    def test_no_sets_is_fine(self):
        self.assertEqual(profile().sets, {})

    def test_a_set_naming_no_level_is_refused(self):
        with self.assertRaisesRegex(ProfileError, "must list levels"):
            profile('[suite.sets]\npreflight = ["smoke", "nosuch"]\n')
        with self.assertRaisesRegex(ProfileError, "must list levels"):
            profile("[suite.sets]\npreflight = []\n")

    def test_a_set_cannot_take_a_level_name_or_all(self):
        with self.assertRaisesRegex(ProfileError, "taken"):
            profile('[suite.sets]\nsmoke = ["security"]\n')
        with self.assertRaisesRegex(ProfileError, "taken"):
            profile('[suite.sets]\nall = ["security"]\n')

    def test_the_dw_profile_preflight_is_smoke_and_security(self):
        """The release gate's default (RELEASE_REGRESSION_LEVELS) runs it."""
        self.assertEqual(load().expand("preflight"), ["smoke", "security"])


class HistoryDir(unittest.TestCase):
    """The clone a tool Don runs reads history from: never one an agent can write."""

    def test_order(self):
        from harness.profile import history_dir

        with tempfile.TemporaryDirectory() as root:
            env = {"AGENT_ROOT": root, "AGENT_USERS": "all"}
            path = "~/src/dkackman/dw-agent-mini-ai"
            self.assertEqual(os.path.expanduser(path), history_dir(path, env))  # no mirror here
            m = os.path.join(root, "mirror", "dw-agent-mini-ai.git")
            os.makedirs(m)
            for users in ("all", "consumer", "0"):
                self.assertEqual(m, history_dir(path, {**env, "AGENT_USERS": users}))
            self.assertEqual("/x/dw", history_dir(path, {**env, "SOURCE_DIR": "/x/dw"}))


if __name__ == "__main__":
    unittest.main()


class Clones(unittest.TestCase):
    """R18: with the code roles as agent users (`all`), the [clones] paths live under
    AGENT_ROOT/clones (the agents can't search /Users/don); otherwise they are what they
    always were."""

    def test_off_is_the_home_path_unchanged(self):
        from harness.profile import clone_dir

        # at consumer only the tester runs as an agent, and it reads the plugin export: the
        # clones are the code roles', who still run as don
        for env in ({}, {"AGENT_USERS": "0"}, {"AGENT_USERS": "consumer", "AGENT_ROOT": "/srv/h"}):
            self.assertEqual(
                clone_dir("~/src/dkackman/dw-agent-plugin-mini-ai", env),
                str(Path("~/src/dkackman/dw-agent-plugin-mini-ai").expanduser()),
            )

    def test_on_is_under_agent_root_clones(self):
        from harness.profile import clone_dir

        env = {"AGENT_USERS": "all", "AGENT_ROOT": "/srv/h"}
        self.assertEqual(clone_dir("~/src/dkackman/dw-agent-mini-ai", env), "/srv/h/clones/dw-agent-mini-ai")
        self.assertEqual(clone_dir("~/src/x/dw-agent", {"AGENT_USERS": "all"}), "/Users/Shared/harnest/clones/dw-agent")

    def test_mirror_dir(self):
        from harness.profile import clone_dir, mirror_dir

        env = {"AGENT_USERS": "all", "AGENT_ROOT": "/srv/h"}
        self.assertEqual(mirror_dir("~/src/x/dw-agent-mini-ai", env), "/srv/h/mirror/dw-agent-mini-ai.git")
        for env in ({}, {"AGENT_USERS": "consumer", "AGENT_ROOT": "/srv/h"}):
            self.assertEqual(mirror_dir("~/src/x/dw-agent-mini-ai", env), clone_dir("~/src/x/dw-agent-mini-ai", env))


class Home(unittest.TestCase):
    """R18: a server's checkout by absolute path, for prompts: an agent user's
    ~ on the server is its own home, not Don's."""

    def test_the_dw_profile_names_each_loop_servers_home(self):
        p = load()
        self.assertEqual("/home/don/diffusers-workflow", p.server("lem").remote_dir)
        self.assertEqual("/Users/don/diffusers-workflow", p.server("mini-ai").remote_dir)
        self.assertEqual("/Users/don", p.server("mini-ai").home)

    def test_no_home_leaves_the_dir_as_written(self):
        p = profile()
        self.assertEqual("/d", p.server("lem").remote_dir)

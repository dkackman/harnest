"""harness/profile.py: [suite.sets], named sets of levels (preflight)."""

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


if __name__ == "__main__":
    unittest.main()

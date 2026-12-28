"""What the bash loop's code did, kept from before it was deleted (R17 plan 2), for the tests of the
Python that replaced it: tests/fixtures/passes/<module>.json, one entry per call in a test."""

import json
import os

from harness import REPO

RECORDINGS = REPO / "tests" / "fixtures" / "passes"


class Recorded:
    """A mixin for unittest.TestCase."""

    def steady(self, x):
        """<x> with what differs between two runs of the same thing taken out."""
        return x

    def recorded(self, run):
        """What the bash did here. With PASSES_RECORD=1 what <run> does now is recorded instead:
        for a change that is meant."""
        self.calls_recorded = getattr(self, "calls_recorded", 0) + 1
        module, _, test = self.id().removeprefix("tests.py.").partition(".")
        f, key = RECORDINGS / f"{module}.json", f"{test} {self.calls_recorded}"
        kept = json.loads(f.read_text()) if f.is_file() else {}
        if os.environ.get("PASSES_RECORD") == "1":
            kept[key] = self.steady(run())
            f.parent.mkdir(exist_ok=True)
            f.write_text(json.dumps(kept, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
        self.assertIn(key, kept, f"not in {f.name}: record it with PASSES_RECORD=1")
        return kept[key]

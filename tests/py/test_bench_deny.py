"""lib/bench_deny.py: what a tester bench replay may not start on a server (harnest#438)."""

import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "lib"))
import bench_deny  # noqa: E402

LIST = (
    "server\tpattern\treason\n"
    "# a comment\n"
    "mini-ai\ttemplates/(minimax|pika-h3)/\tH3 panics mini-ai\n"
    "mini-ai\tMiniMax-H3\tH3 panics mini-ai\n"
    "lem\tnothing-here\tx\n"
)


class BenchDeny(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = pathlib.Path(self.tmp.name)
        (self.d / "deny.tsv").write_text(LIST)
        self.rows = bench_deny.load(self.d / "deny.tsv")

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_skips_the_header_and_comments(self):
        self.assertEqual(3, len(self.rows))

    def test_rules_for_a_server(self):
        self.assertEqual(2, len(bench_deny.rules_for(self.rows, "mini-ai")))
        self.assertEqual([], bench_deny.rules_for(self.rows, "other"))

    def test_match_is_case_insensitive_and_names_the_reason(self):
        hit = bench_deny.match(bench_deny.rules_for(self.rows, "mini-ai"), "ran TEMPLATES/MiniMax/chained-segments")
        self.assertEqual(("templates/(minimax|pika-h3)/", "H3 panics mini-ai"), hit)
        self.assertIsNone(bench_deny.match(bench_deny.rules_for(self.rows, "mini-ai"), "templates/flux3/x"))

    def test_match_sees_normalized_paths_in_arguments(self):
        rules = bench_deny.rules_for(self.rows, "mini-ai")
        self.assertIsNotNone(bench_deny.match_args(rules, {"workflow_path": "templates/flux3/../minimax/x"}))
        self.assertIsNotNone(bench_deny.match_args(rules, {"workflow_path": "templates//minimax/x"}))
        self.assertIsNone(bench_deny.match_args(rules, {"workflow_path": "templates/flux3/x"}))

    def test_case_hit_reads_the_real_verdict_and_the_hand_off(self):
        rules = bench_deny.rules_for(self.rows, "mini-ai")
        case = self.d / "c"
        case.mkdir()
        (case / "real_verdict.md").write_text("Verified on lem with templates/flux3/text-to-image")
        (case / "issue.json").write_text(
            json.dumps({"comments": [{"body": "old"}, {"body": "Hand-off: try MiniMax-H3"}]})
        )
        self.assertEqual("MiniMax-H3", bench_deny.case_hit(rules, case)[0])
        (case / "issue.json").write_text(json.dumps({"comments": [{"body": "Hand-off: flux only"}]}))
        self.assertIsNone(bench_deny.case_hit(rules, case))


if __name__ == "__main__":
    unittest.main()

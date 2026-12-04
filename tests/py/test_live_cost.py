"""harness/live_cost.py: a running session's cost so far, from its raw stream (R17 1b)."""

import json
import os
import tempfile
import unittest

from harness import live_cost as lc


def ev(mid, model, inp=0, out=0, cw=0, cr=0):
    return json.dumps(
        {
            "type": "assistant",
            "message": {
                "id": mid,
                "model": model,
                "usage": {
                    "input_tokens": inp,
                    "output_tokens": out,
                    "cache_creation_input_tokens": cw,
                    "cache_read_input_tokens": cr,
                },
            },
        }
    )


class PriceTest(unittest.TestCase):
    def test_opus_prices_each_token_kind(self):
        u = {
            "input_tokens": 1_000_000,
            "output_tokens": 1_000_000,
            "cache_creation_input_tokens": 1_000_000,
            "cache_read_input_tokens": 1_000_000,
        }
        # $4 in, $20 out, writes 1.25x input, reads $0.20
        self.assertAlmostEqual(lc.price("claude-opus-5-5", u), 4 + 20 + 5 + 0.20)

    def test_unknown_model_is_none(self):
        self.assertIsNone(lc.price("claude-unknown-9", {"input_tokens": 5}))


class StreamTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def write(self, name, lines, mode="w"):
        p = os.path.join(self.d, name)
        with open(p, mode) as f:
            f.write("".join(line + "\n" for line in lines))
        return p

    def test_streams_are_this_items_and_this_servers_only(self):
        for n in ("tester.item.s1.jsonl", "tester.mini-ai.item.s1.jsonl", "tester.item.s2.jsonl", "tester.item.s1.log"):
            self.write(n, [])
        names = lambda sfx: sorted(os.path.basename(p) for p in lc.streams(self.d, ".item.s1", sfx))
        self.assertEqual(names(""), ["tester.item.s1.jsonl"])
        self.assertEqual(names(".mini-ai"), ["tester.mini-ai.item.s1.jsonl"])

    def test_counts_only_what_was_appended_since_the_item_started(self):
        p = self.write("tester.item.s1.jsonl", [ev("old", "claude-opus-5-5", out=1_000_000)])
        start = lc.offsets(self.d, ".item.s1", "")
        self.write("tester.item.s1.jsonl", [ev("new", "claude-opus-5-5", out=100_000)], mode="a")
        self.assertAlmostEqual(lc.cost_so_far(self.d, ".item.s1", "", start), 2.0)
        self.assertTrue(os.path.exists(p))

    def test_a_stream_created_after_the_start_counts_whole(self):
        start = lc.offsets(self.d, ".item.s1", "")
        self.write("delegate.item.s1.jsonl", [ev("m", "claude-sonnet-5-5", inp=1_000_000)])
        self.assertAlmostEqual(lc.cost_so_far(self.d, ".item.s1", "", start), 2.0)

    def test_one_message_split_over_events_counts_once_at_its_last_usage(self):
        start = lc.offsets(self.d, ".item.s1", "")
        self.write(
            "tester.item.s1.jsonl",
            [
                ev("m1", "claude-opus-5-5", out=10),
                ev("m1", "claude-opus-5-5", out=50_000),
                "not json",
                json.dumps({"type": "user"}),
                ev("m2", "claude-opus-5-5", out=50_000),
            ],
        )
        self.assertAlmostEqual(lc.cost_so_far(self.d, ".item.s1", "", start), 2.0)

    def test_nothing_priced_yet_is_none(self):
        start = lc.offsets(self.d, ".item.s1", "")
        self.assertIsNone(lc.cost_so_far(self.d, ".item.s1", "", start))
        self.write("tester.item.s1.jsonl", [json.dumps({"type": "system", "subtype": "init"})])
        self.assertIsNone(lc.cost_so_far(self.d, ".item.s1", "", start))


if __name__ == "__main__":
    unittest.main()

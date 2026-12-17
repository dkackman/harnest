"""harness/attention.py: what waits on Don, as the loop driver and the dashboard build it."""

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from harness import attention


def issue(n, *labels, blocked=(), title=None):
    return {
        "number": n,
        "title": title or f"t{n}",
        "labels": [{"name": x} for x in labels],
        "url": f"https://github.com/o/r/issues/{n}",
        "updatedAt": "2026-12-01T00:00:00Z",
        "blockedBy": {"nodes": [{"number": b, "url": f"u{b}", "state": s} for b, s in blocked]},
        "parent": None,
    }


class Items(unittest.TestCase):
    def test_an_issue_item(self):
        got = attention.issue_item(
            issue(7, "owner:don", "status:needs-approval", blocked=[(3, "OPEN"), (4, "CLOSED")]), "dw"
        )
        self.assertEqual(
            got,
            {
                "repo": "dw",
                "number": 7,
                "title": "t7",
                "url": "https://github.com/o/r/issues/7",
                "updated": "2026-12-01T00:00:00Z",
                "tags": ["status:needs-approval"],
                "waiting": [{"number": 3, "url": "u3"}],
            },
        )

    def test_missing_fields_are_tolerated(self):
        got = attention.issue_item({"number": 1, "title": "x", "labels": []}, "dw")
        self.assertEqual((got["url"], got["updated"], got["waiting"]), ("", "", []))

    def test_the_dw_items_are_exactly_the_owner_don_issues(self):
        snap = [
            issue(1, "owner:don"),
            issue(2, "owner:implementer"),
            issue(3, "owner:don", "parked"),
            issue(4, "status:needs-approval"),
            issue(5, "owner:don", blocked=[(1, "OPEN")]),
        ]
        got = attention.dw_items(snap)
        self.assertEqual([i["number"] for i in got], [1, 3, 5])
        self.assertTrue(all(i["repo"] == "dw" for i in got))
        self.assertEqual(attention.dw_items(None), [])

    def test_the_other_fetch_from_fake_gh(self):
        calls = []

        def gh(args):
            calls.append(args)
            if args[0] == "api":
                return [
                    {
                        "ghsa_id": "GHSA-aaaa-bbbb-cccc",
                        "summary": "a hole",
                        "html_url": "https://github.com/o/r/security/advisories/GHSA-aaaa-bbbb-cccc",
                        "updated_at": "2026-12-02T00:00:00Z",
                        "severity": "high",
                    }
                ]
            if "owner:don" in args:
                return [issue(10, "owner:don", "harness")]
            return [issue(10, "owner:don", "harness"), issue(11, "harness", "status:needs-approval", "owner:lead")]

        items, errors = attention.fetch_other(gh, "o/r", "h/r")
        self.assertEqual(errors, [])
        self.assertEqual(
            [(i["repo"], i["number"]) for i in items],
            [("harnest", 10), ("harnest", 11), ("advisory", "GHSA-aaaa-bbbb-cccc")],
        )
        self.assertEqual(items[1]["tags"], ["harness", "status:needs-approval"])
        self.assertEqual(items[2]["tags"], ["high"])
        self.assertIn(["api", "repos/o/r/security-advisories?state=draft&per_page=100"], calls)
        self.assertTrue(all("h/r" in c for c in calls if c[0] == "issue"))

    def test_an_error_is_named_and_the_rest_still_read(self):
        def gh(args):
            if args[0] == "api":
                raise RuntimeError("HTTP 403")
            return [issue(10, "owner:don")]

        items, errors = attention.fetch_other(gh, "o/r", "h/r")
        self.assertEqual([i["number"] for i in items], [10])
        self.assertEqual(errors, ["advisories: HTTP 403"])


class RateLimit(unittest.TestCase):
    def test_a_rate_limit_keeps_the_last_items_and_holds(self):
        now = [1000.0]
        answers = [([{"repo": "harnest", "number": 1}], []), ([], ["harnest: API rate limit exceeded"])]
        calls = []

        def fetch():
            calls.append(1)
            return answers[len(calls) - 1]

        f = attention.Fetcher(fetch, clock=lambda: now[0])
        self.assertTrue(f.run())
        now[0] = 1100.0
        self.assertTrue(f.run())
        s = f.snapshot()
        self.assertEqual(s["items"], [{"repo": "harnest", "number": 1}])
        self.assertEqual(s["fetched"], 1100.0)
        self.assertEqual(s["held_until"], 1100.0 + attention.ATTN_LIMITED_SECS)
        self.assertTrue(any("rate limit" in e for e in s["errors"]))
        # held: no call until the hold is over
        now[0] = 1100.0 + attention.ATTN_LIMITED_SECS - 1
        self.assertFalse(f.run())
        self.assertEqual(len(calls), 2)
        self.assertIsNone(attention.Fetcher(fetch).snapshot()["fetched"])

    def test_a_fetch_that_raises_is_an_error_not_an_exception(self):
        def fetch():
            raise ValueError("boom")

        f = attention.Fetcher(fetch, clock=lambda: 5.0)
        self.assertTrue(f.run())
        self.assertEqual(f.snapshot()["errors"], ["ValueError('boom')"])


class WriteJson(unittest.TestCase):
    def test_written_0600_through_a_temp_file(self):
        d = tempfile.mkdtemp()
        p = Path(d, "github.json")
        attention.write_json(p, {"a": 1})
        self.assertEqual(json.loads(p.read_text()), {"a": 1})
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        self.assertEqual(sorted(os.listdir(d)), ["github.json"])


if __name__ == "__main__":
    unittest.main()

"""harness/landing.py: refused pushes counted from a raw stream, and what landed on develop."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness import landing

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


def result(text, as_list=False):
    c = [{"type": "text", "text": text}] if as_list else text
    return json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": c}]}})


class RefusedPushesTest(unittest.TestCase):
    def test_refused_pushes_counts_develop_rejections_only(self):
        d = Path(tempfile.mkdtemp())
        p = d / "implementer.item.s1.jsonl"
        lines = [
            result(" ! [rejected]        HEAD -> develop (non-fast-forward)\nerror: failed to push"),
            result(" ! [rejected]        develop -> develop (fetch first)", as_list=True),
            result(" ! [rejected]        feature-x -> feature-x (non-fast-forward)"),
            json.dumps({"type": "assistant", "message": {"content": "! [rejected] develop (non-fast-forward)"}}),
        ]
        p.write_text("\n".join(lines) + '\n{"type": "user", "message": {"content": [{"type": "tool_res')
        self.assertEqual(landing.refused_pushes({str(p): 0}), 2)

    def test_the_guards_non_fast_forward_denial_counts(self):
        """The guard denies a stale push before git runs, so git never prints its refusal: the
        denial carries the same marker. The shape is a hook denial as the stream records it
        (logs/curator.item.s1.jsonl, 2026-11-19): a tool_result whose content is a string, is_error."""
        d = Path(tempfile.mkdtemp())
        p = d / "implementer.item.s2.jsonl"
        denial = (
            'PreToolUse:Bash hook error: [python3 "$HARNEST_HOOKS/guard.py" implementer]: Blocked by the '
            "harness guard (R3): this push is not a fast-forward of develop (HEAD lacks develop's tip "
            "0123456789). Nothing landed. Fetch, merge origin/develop, and push again.\n"
            " ! [rejected] HEAD -> develop (non-fast-forward)\n"
        )
        line = {
            "type": "user",
            "message": {
                "role": "user",
                "content": [{"type": "tool_result", "content": denial, "is_error": True, "tool_use_id": "toolu_1"}],
            },
            "tool_use_result": "Error: " + denial,
        }
        p.write_text(json.dumps(line) + "\n")
        self.assertEqual(landing.refused_pushes({str(p): 0}), 1)

    def test_it_reads_from_the_start_offset_and_survives_a_missing_file(self):
        d = Path(tempfile.mkdtemp())
        p = d / "s.jsonl"
        old = result("! [rejected] HEAD -> develop (non-fast-forward)") + "\n"
        p.write_text(old + result("! [rejected] HEAD -> develop (fetch first)") + "\n")
        self.assertEqual(landing.refused_pushes({str(p): len(old), str(d / "gone"): 0}), 1)
        self.assertEqual(landing.refused_pushes({}), 0)


class LandedTest(unittest.TestCase):
    def test_commits_since_base_naming_the_issue(self):
        d = tempfile.mkdtemp()

        def g(*a):
            return subprocess.run(
                ["git", "-C", d, *a], check=True, capture_output=True, text=True, env=ENV
            ).stdout.strip()

        subprocess.run(["git", "init", "-q", "-b", "develop", d], check=True)
        g("commit", "-q", "--allow-empty", "-m", "base #12")
        base = g("rev-parse", "HEAD")
        for m in ("fix #12 a", "other #123", "fix #5", "more #12."):
            g("commit", "-q", "--allow-empty", "-m", m)
        g("update-ref", "refs/remotes/origin/develop", "HEAD")
        self.assertEqual(landing.landed(d, base, "#12"), ["more #12.", "fix #12 a"])
        self.assertEqual(landing.landed(d, base, "implementer/fix-5"), ["fix #5"])
        self.assertEqual(landing.landed(d, base, "nothing"), [])
        self.assertEqual(landing.landed(d, "deadbeef", "#12"), [])

    def test_landed_fetches_when_asked(self):
        t = tempfile.mkdtemp()
        origin, seed, mirror = (os.path.join(t, n) for n in ("origin.git", "seed", "mirror.git"))

        def g(*a):
            return subprocess.run(["git", *a], check=True, capture_output=True, text=True, env=ENV).stdout.strip()

        g("init", "-q", "--bare", "-b", "develop", origin)
        g("clone", "-q", origin, seed)
        g("-C", seed, "commit", "-q", "--allow-empty", "-m", "base")
        g("-C", seed, "push", "-q", "origin", "HEAD:develop")
        base = g("-C", seed, "rev-parse", "HEAD")
        g("init", "-q", "--bare", mirror)
        g("-C", mirror, "remote", "add", "origin", origin)
        g("-C", mirror, "fetch", "-q", "origin", "develop")
        g("-C", seed, "commit", "-q", "--allow-empty", "-m", "fix #12")
        g("-C", seed, "push", "-q", "origin", "HEAD:develop")
        self.assertEqual(landing.landed(mirror, base, "#12"), [])  # the last fetched develop
        self.assertEqual(landing.landed(mirror, base, "#12", fetch=True), ["fix #12"])

    def test_landed_fetch_timeout_is_a_parameter(self):
        seen = []

        def fake(*a, **k):
            seen.append(k.get("timeout"))
            return subprocess.CompletedProcess(a, 1, "", "")

        with mock.patch.object(landing, "git", fake):
            landing.landed("/x", "abc", "#1", fetch=True)
            landing.landed("/x", "abc", "#1", fetch=True, timeout=33)
        self.assertEqual(seen[0], 120)
        self.assertEqual(seen[2], 33)


if __name__ == "__main__":
    unittest.main()

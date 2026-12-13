"""agent-settings/hooks/reply_size.py (harnest#422): the consumer's PostToolUse
hook that reports an MCP reply's size as delivered. Run the way Claude Code
runs it: a subprocess with the hook input JSON on stdin."""

import json
import subprocess
import sys
import unittest

from harness import REPO, session

HOOK = REPO / "agent-settings" / "hooks" / "reply_size.py"


def run(stdin):
    if not isinstance(stdin, str):
        stdin = json.dumps(stdin)
    p = subprocess.run([sys.executable, str(HOOK)], input=stdin, capture_output=True, text=True, timeout=30)
    return p.returncode, p.stdout, p.stderr


def event(tool, response):
    # the fields Claude Code sends that the hook reads, in the shape a live
    # session against lem sent them (2026-12-13)
    return {"hook_event_name": "PostToolUse", "tool_name": tool, "tool_input": {}, "tool_response": response}


class ReplySize(unittest.TestCase):
    def context(self, stdin):
        rc, out, err = run(stdin)
        self.assertEqual((rc, err), (0, ""))
        if not out:
            return None
        doc = json.loads(out)
        self.assertEqual(doc["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        return doc["hookSpecificOutput"]["additionalContext"]

    def test_text_blocks_measured_in_chars_and_utf8_bytes(self):
        text = '{"details": {"a": "café"}}'
        got = self.context(event("mcp__dw__list_workflows", [{"type": "text", "text": text}]))
        self.assertEqual(
            got,
            f"harness: mcp__dw__list_workflows reply as delivered: {len(text)} chars, {len(text) + 1} bytes (UTF-8 text)",
        )

    def test_several_text_blocks_are_summed(self):
        got = self.context(
            event("mcp__dw__get_guide", [{"type": "text", "text": "abc"}, {"type": "text", "text": "de"}])
        )
        self.assertIn(": 5 chars, 5 bytes", got)

    def test_non_text_blocks_counted_not_sized(self):
        blocks = [{"type": "text", "text": "ok"}, {"type": "image", "data": "x" * 999, "mimeType": "image/png"}]
        got = self.context(event("mcp__dw__get_output_image", blocks))
        self.assertTrue(got.endswith("2 chars, 2 bytes (UTF-8 text), plus 1 non-text block not sized"), got)

    def test_string_and_content_dict_responses(self):
        self.assertIn(": 4 chars,", self.context(event("mcp__x__t", "four")))
        self.assertIn(": 3 chars,", self.context(event("mcp__x__t", {"content": [{"type": "text", "text": "abc"}]})))

    def test_any_mcp_server_name(self):
        # the profile names the server (mcp.name); the matcher is mcp__.*
        self.assertIn("mcp__dw-mini__get_health", self.context(event("mcp__dw-mini__get_health", "x")))

    def test_silent_and_never_blocking_on_anything_else(self):
        for stdin in (
            event("Bash", "a shell result"),
            event("mcp__dw__list_jobs", [{"type": "image", "data": "x"}]),
            event("mcp__dw__list_jobs", None),
            event("mcp__dw__list_jobs", []),
            {"tool_response": "no tool name"},
            "not json",
            "",
        ):
            self.assertIsNone(self.context(stdin), stdin)


class Wiring(unittest.TestCase):
    def test_consumer_settings_run_it_after_every_mcp_call(self):
        hooks = json.loads(session.guard_settings("consumer"))["hooks"]
        self.assertEqual(
            hooks["PostToolUse"],
            [
                {
                    "matcher": "mcp__.*",
                    "hooks": [{"type": "command", "command": 'python3 "$HARNEST_HOOKS/reply_size.py"', "timeout": 10}],
                }
            ],
        )

    def test_only_the_consumer_gets_it(self):
        for role in ("lead", "curator", "reviewer", "delegate"):
            self.assertNotIn("PostToolUse", json.loads(session.guard_settings(role))["hooks"], role)


if __name__ == "__main__":
    unittest.main()

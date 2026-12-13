#!/usr/bin/env python3
"""PostToolUse hook for the consumer roles (tester, regression): the size of
an MCP reply as delivered (harnest#422).

    python3 reply_size.py   (hook input JSON on stdin)

A consumer's shell has no way to measure a reply that arrives inline: no
saved-result file, no `< N chars` figure. So a size case (S-F015) could only
estimate, and an estimate of entries x average entry size can never fail a
per-entry ceiling. This hook measures the reply the agent received and hands
the figure back as additional context next to it, one line:

    harness: mcp__dw__list_workflows reply as delivered: 34730 chars, 34734 bytes (UTF-8 text)

The size is that of the reply's text content blocks, the text the model reads.
A block of another type (an image) is named by count and not sized.

Never in the way: any input it can't read, or a reply with no text, gives no
output and exit 0. It measures; it never blocks.
"""

import json
import sys


def measure(response):
    """(chars, bytes, other_blocks) of a tool_response, or None when there is
    no text to measure. An MCP reply is a list of content blocks; a plain
    string or a single block is taken as one."""
    if isinstance(response, str):
        blocks = [{"type": "text", "text": response}]
    elif isinstance(response, dict):
        blocks = response.get("content") if isinstance(response.get("content"), list) else [response]
    elif isinstance(response, list):
        blocks = response
    else:
        return None
    texts = [
        b["text"] for b in blocks if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)
    ]
    if not texts:
        return None
    text = "".join(texts)
    return len(text), len(text.encode("utf-8")), len(blocks) - len(texts)


def line(tool, size):
    chars, nbytes, other = size
    s = f"harness: {tool} reply as delivered: {chars} chars, {nbytes} bytes (UTF-8 text)"
    if other:
        s += f", plus {other} non-text block{'s' if other != 1 else ''} not sized"
    return s


def main(stdin=sys.stdin, stdout=sys.stdout):
    try:
        event = json.load(stdin)
        tool = event["tool_name"]
        if not (isinstance(tool, str) and tool.startswith("mcp__")):
            return 0
        size = measure(event.get("tool_response"))
    except (ValueError, KeyError, TypeError, AttributeError):
        return 0
    if size is None:
        return 0
    json.dump(
        {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": line(tool, size)}},
        stdout,
    )
    stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

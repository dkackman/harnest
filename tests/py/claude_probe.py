"""What the real `claude` CLI lets a session run under a role's flags, with no model and no network.

A local server plays the API: it answers the session's first turn with the tool calls given and
ends the next one. So the CLI's own permission check, and the guard hook the flags install, decide
each call, where an assertion on the flags would only repeat what we believe they mean: the
delegate's Write(/tmp/**) rules were on its list for weeks and matched nothing.
"""

import json
import os
import shutil
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CLAUDE = shutil.which("claude")


def _events(turn):
    """One assistant turn, as the streaming API sends it: the tool calls of <turn>, or a last word."""
    usage = {"input_tokens": 1, "output_tokens": 1}
    message = {"id": "m", "type": "message", "role": "assistant", "model": "x", "content": [], "usage": usage}
    yield "message_start", {"message": {**message, "stop_reason": None, "stop_sequence": None}}
    blocks = [
        (
            {"type": "tool_use", "id": f"toolu_{k}", "name": name, "input": {}},
            {"type": "input_json_delta", "partial_json": json.dumps(args)},
        )
        for k, (name, args) in turn
    ] or [({"type": "text", "text": ""}, {"type": "text_delta", "text": "done"})]
    for i, (start, delta) in enumerate(blocks):
        yield "content_block_start", {"index": i, "content_block": start}
        yield "content_block_delta", {"index": i, "delta": delta}
        yield "content_block_stop", {"index": i}
    stop = "tool_use" if turn else "end_turn"
    yield "message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 1}}
    yield "message_stop", {}


def _api(calls):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_HEAD(self):
            self.send_response(200)
            self.end_headers()

        def do_GET(self):
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
            blocks = [b for m in body.get("messages", []) if isinstance(m["content"], list) for b in m["content"]]
            done = sum(b.get("type") == "tool_result" for b in blocks)
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            # one call a turn, so an Edit follows its Read; a request with no tools is the CLI's own
            turn = list(enumerate(calls))[done : done + 1] if body.get("tools") else []
            for name, data in _events(turn):
                self.wfile.write(f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n".encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def run(flags, calls, cwd, **env):
    """[(allowed, text)] for each (tool, input) of <calls>, in a session with <flags> in <cwd>.
    Its HOME is empty, and nothing but this process's server answers it."""
    server = _api(calls)
    home = tempfile.mkdtemp(prefix="probe-home.")
    try:
        p = subprocess.run(
            [CLAUDE, "-p", "go", "--model", "claude-opus-5-6", "--output-format", "stream-json", "--verbose", *flags],
            cwd=str(cwd), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=240,
            env={
                "PATH": os.environ["PATH"], "HOME": home, "HARNEST_HOOKS": str(REPO / "agent-settings" / "hooks"),
                "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{server.server_port}", "ANTHROPIC_API_KEY": "sk-ant-none",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", **env,
            },
        )  # fmt: skip
    finally:
        server.shutdown()
        server.server_close()
        shutil.rmtree(home, ignore_errors=True)
    got = {}
    for line in p.stdout.splitlines():
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if msg.get("type") != "user" or not isinstance(msg["message"]["content"], list):
            continue
        for b in msg["message"]["content"]:
            if b.get("type") == "tool_result":
                text = b["content"] if isinstance(b["content"], str) else json.dumps(b["content"])
                if "No such tool available" in text:
                    raise AssertionError(text)  # neither let through nor refused: the role lacks the tool
                refused = b.get("is_error") and ("has been denied" in text or "hook error" in text)
                got[int(b["tool_use_id"].removeprefix("toolu_"))] = (not refused, text)
    if len(got) != len(calls):
        raise AssertionError(f"{len(got)} of {len(calls)} calls answered: {p.stdout[-2000:]}\n{p.stderr[-2000:]}")
    return [got[i] for i in range(len(calls))]

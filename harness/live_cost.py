"""A running session's cost so far, from its raw stream (R17 phase 1b).

An item's sessions append claude's stream-json to logs/<role><sfx><tag>.jsonl
(run_agent in providers.sh; <tag> is the item's slot tag, `.item.s1`, from its
last-session file). The file is append-only across items, so the driver
records each stream's size when the item starts (offsets) and prices only
what was appended since (cost_so_far).

An estimate: tokens times list price, a cache write at 1.25x input. The
session's own `usage:` line (cost_of in the driver) stays the figure that
counts once it ends.
"""

import json
import os

# USD per million tokens: (input, output, cache read). First-party list
# prices; a model missing here prices as None, never as a guess.
PRICES = {
    "claude-fable-5-2": (8.0, 40.0, 0.20),
    "claude-opus-5-6": (4.0, 20.0, 0.20),
    "claude-opus-5-5": (4.0, 20.0, 0.20),
    "claude-sonnet-5-6": (2.0, 10.0, 0.10),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}
CACHE_WRITE = 1.25


def price(model, usage):
    p = PRICES.get(model or "")
    if p is None:
        return None
    inp, out, read = p
    u = usage or {}
    n = lambda k: u.get(k) or 0  # noqa: E731
    return (
        n("input_tokens") * inp
        + n("cache_creation_input_tokens") * inp * CACHE_WRITE
        + n("cache_read_input_tokens") * read
        + n("output_tokens") * out
    ) / 1_000_000


def streams(logs, tag, sfx):
    """The raw streams of the item with this tag on the server with this
    suffix: <role><sfx><tag>.jsonl, where <role> is one word (so lem's ""
    suffix doesn't also match another server's files)."""
    end = f"{sfx}{tag}.jsonl"
    try:
        names = os.listdir(logs)
    except OSError:
        return []
    return [os.path.join(logs, n) for n in names if n.endswith(end) and len(n) > len(end) and "." not in n[: -len(end)]]


def offsets(logs, tag, sfx):
    """Each of the item's streams and its size now: where the item starts."""
    out = {}
    for p in streams(logs, tag, sfx):
        try:
            out[p] = os.path.getsize(p)
        except OSError:
            pass
    return out


def cost_so_far(logs, tag, sfx, start):
    """USD for the messages appended since `start` (offsets at the item's
    start), each message priced once at its last usage; None when nothing
    priced has arrived."""
    usage = {}
    for p in streams(logs, tag, sfx):
        try:
            with open(p, "rb") as f:
                f.seek(start.get(p, 0))
                data = f.read()
        except OSError:
            continue
        for line in data.splitlines():
            try:
                j = json.loads(line)
            except ValueError:
                continue
            if not isinstance(j, dict) or j.get("type") != "assistant":
                continue
            m = j.get("message") or {}
            if m.get("id") and isinstance(m.get("usage"), dict):
                usage[(p, m["id"])] = (m.get("model"), m["usage"])
    total = None
    for model, u in usage.values():
        c = price(model, u)
        if c is not None:
            total = (total or 0) + c
    return None if total is None else round(total, 4)

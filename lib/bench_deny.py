"""What a tester bench replay may not start on a server (harnest#438).

A replay deploys an old commit, without the server's later guards, so the bench
keeps its own list: bench/tester-deny.tsv, one `server pattern reason` row per
line (tab-separated; a `server` header and `#` lines are skipped). A pattern is
a case-insensitive regex. Three readers share this module so they cannot drift:

- agent-settings/hooks/guard.py refuses a matching run_workflow or save_workflow
  in a replay session (match_args);
- bench/tester_snapshot.py refuses to freeze a hand-off whose verify ran one
  (case text);
- harness/drivers/tester_bench.py skips a frozen case whose verify ran one
  (case_hit).

Stdlib only: the guard imports it.
"""

from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path


def load(path) -> list[tuple[str, str, str]]:
    """The list's rows as (server, pattern, reason). Raises OSError when unreadable."""
    rows = []
    with open(path) as fh:
        for line in fh:
            if not line.strip() or line.startswith(("#", "server\t")):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) > 1:
                rows.append((parts[0], parts[1], parts[2] if len(parts) > 2 else ""))
    return rows


def rules_for(rows, server: str) -> list[tuple[str, str]]:
    return [(p, r) for s, p, r in rows if s == server]


def match(rules, text: str) -> tuple[str, str] | None:
    """The first (pattern, reason) whose pattern is in <text>, or None."""
    for pattern, reason in rules:
        if re.search(pattern, text, re.I):
            return pattern, reason
    return None


def _strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)
    elif isinstance(v, list):
        for x in v:
            yield from _strings(x)


def match_args(rules, args) -> tuple[str, str] | None:
    """match() over a tool call's arguments: the raw JSON, plus every path-like
    string normalized the way the server resolves it (templates//minimax/x and
    templates/flux3/../minimax/x name the same file)."""
    paths = [posixpath.normpath(s) for s in _strings(args) if "/" in s]
    return match(rules, "\n".join([json.dumps(args), *paths]))


def case_hit(rules, case_dir) -> tuple[str, str] | None:
    """match() over what a frozen case's real verify ran: its verdict and the
    hand-off the tester read (the board's last comment)."""
    case_dir = Path(case_dir)
    verdict = (
        (case_dir / "real_verdict.md").read_text(errors="replace") if (case_dir / "real_verdict.md").exists() else ""
    )
    try:
        comments = json.loads((case_dir / "issue.json").read_text()).get("comments") or []
    except (OSError, ValueError):
        comments = []
    handoff = comments[-1].get("body", "") if comments else ""
    return match(rules, f"{verdict}\n{handoff}")

"""What a code session did to `develop` (R17 1b, "Refused pushes" and "Landings").

Code sessions land by pushing to origin/develop; a stale push is refused, so a session that
lost the race fetches, merges and pushes again, and stops after three refusals. The driver
counts the refusals from the session's raw stream and reads what landed from git. Usually the
guard refuses first (handoff_gate: the code trees share one checkout's objects, so the
other session's landed commit is already known and git never runs); its denial ends with the
same `! [rejected] <src> -> develop (non-fast-forward)` line git prints, so one pattern counts both.
"""

import json
import re

from .gitops import git

# ` ! [rejected]        HEAD -> develop (non-fast-forward)`: the remote branch is develop
REFUSAL = re.compile(r"! \[rejected\].*->\s*(?:refs/heads/)?develop\s+\((?:non-fast-forward|fetch first)\)")
STOP_AFTER = 3  # agents/implementer/core.md "Landing on develop"
FETCH_TIMEOUT = 120  # landed(fetch=True): the loop driver calls it on its main thread


def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(c.get("text") or "") for c in content if isinstance(c, dict))
    return ""


def refused_pushes(stream_paths):
    """Pushes to develop git refused, over the raw streams ({path: start offset}): tool
    results holding `! [rejected] ... develop ... (non-fast-forward)` or `(fetch first)`.
    A line that does not parse (a half-written last one, a file that vanished) is skipped."""
    n = 0
    for path, start in (stream_paths or {}).items():
        try:
            with open(path, "rb") as f:
                f.seek(start or 0)
                data = f.read()
        except OSError:
            continue
        for raw in data.splitlines():
            try:
                j = json.loads(raw)
                if not isinstance(j, dict) or j.get("type") != "user":
                    continue
                content = (j.get("message") or {}).get("content")
                if not isinstance(content, list):
                    continue
                for c in content:
                    if isinstance(c, dict) and c.get("type") == "tool_result":
                        n += sum(1 for ln in _text(c.get("content")).splitlines() if REFUSAL.search(ln))
            except (ValueError, AttributeError, TypeError):
                continue
    return n


def landed(source_dir, base, branch_or_issue, branch="develop", fetch=False, timeout=FETCH_TIMEOUT):
    """Subjects of the commits on origin/<branch> since <base> that name `#<issue>`
    (branch_or_issue is `#12`, `12` or a branch ending in the number). A git failure: [].
    With <fetch>, `git fetch origin <branch>` first (bounded; a failed one reads the last
    fetched ref; <timeout> seconds): Don's mirror at AGENT_USERS=all, which a session's push never updates."""
    m = re.search(r"(\d+)\s*$", str(branch_or_issue))
    if not m or not base:
        return []
    if fetch:
        git("-C", str(source_dir), "fetch", "-q", "origin", branch, timeout=timeout)
    r = git("-C", str(source_dir), "log", "--format=%s", f"{base}..refs/remotes/origin/{branch}")
    if r.returncode != 0:
        return []
    pat = re.compile(rf"#{m.group(1)}(?!\d)")
    return [s for s in r.stdout.splitlines() if pat.search(s)]

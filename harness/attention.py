"""What waits on Don, from GitHub: the dashboard's "Needs you" card.

Its items are owner:don issues on dw and harnest, harness proposals awaiting
approval (harnest `harness` + `status:needs-approval`), and dw's draft
security advisories, each as
`{"repo", "number", "title", "url", "updated", "tags", "waiting"}`: tags
without the owner:* label, and waiting the OPEN issues that block it.

The loop driver (harness/drivers/loop.py) builds the dw items from its own
per-poll board read (lib/board.sh rows with HARNEST_GITHUB_DW, the read its
Board card shows), runs fetch_other in a thread, and writes both to
logs/loop/github.json. dashboard/serve.py reads that file while the loop is
live and fetches the same set itself, with this code, when it is not.

Standard library only (dashboard/serve.py imports it).
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import tempfile
import threading
import time

ATTN_LIMITED_SECS = 900  # after a rate-limit answer, leave GitHub alone this long
ISSUE_FIELDS = "number,title,labels,updatedAt,url,blockedBy"
GH_TIMEOUT = 60


def gh_json(args, env=None):
    """`gh <args>`'s JSON; RuntimeError carrying gh's last line when it fails."""
    r = subprocess.run(
        ["gh", *args], capture_output=True, text=True, timeout=GH_TIMEOUT, env=env, stdin=subprocess.DEVNULL
    )
    if r.returncode:
        said = (r.stderr or r.stdout).strip().splitlines()
        raise RuntimeError(said[-1] if said else f"gh exit {r.returncode}")
    return json.loads(r.stdout or "[]")


def issue_item(i, repo):
    names = [lb["name"] for lb in i.get("labels") or []]
    return {
        "repo": repo,
        "number": i["number"],
        "title": i.get("title") or "",
        "url": i.get("url") or "",
        "updated": i.get("updatedAt") or "",
        "tags": [n for n in names if not n.startswith("owner:")],
        # open blockers: nothing to decide until they close
        "waiting": [
            {"number": b["number"], "url": b.get("url") or ""}
            for b in (i.get("blockedBy") or {}).get("nodes") or []
            if b.get("state") == "OPEN"
        ],
    }


def dw_items(issues):
    """The dw items from a board read's open issues: exactly the owner:don ones."""
    return [
        issue_item(i, "dw") for i in issues or () if any(lb.get("name") == "owner:don" for lb in i.get("labels") or [])
    ]


def advisory_item(a):
    return {
        "repo": "advisory",
        "number": a["ghsa_id"],
        "title": a.get("summary") or "",
        "url": a["html_url"],
        "updated": a.get("updated_at") or "",
        "tags": [a.get("severity") or "no severity"],
        "waiting": [],
    }


def fetch_issues(gh, repo, name, *queries):
    """(items, errors): the open issues of <repo> carrying each query's labels,
    each issue once."""
    items, errors, seen = [], [], set()
    for labels in queries:
        args = ["issue", "list", "--repo", repo, "--state", "open", "--limit", "100", "--json", ISSUE_FIELDS]
        for label in labels:
            args += ["--label", label]
        try:
            for i in gh(args):
                if i["number"] in seen:
                    continue
                seen.add(i["number"])
                items.append(issue_item(i, name))
        except Exception as e:  # noqa: BLE001 - shown on the card
            errors.append(f"{name}: {e}")
    return items, errors


def fetch_advisories(gh, ticket_repo):
    try:
        return [
            advisory_item(a) for a in gh(["api", f"repos/{ticket_repo}/security-advisories?state=draft&per_page=100"])
        ], []
    except Exception as e:  # noqa: BLE001
        return [], [f"advisories: {e}"]


def fetch_dw(gh, ticket_repo):
    """dw's owner:don issues, asked of GitHub (the dashboard's own fetch)."""
    return fetch_issues(gh, ticket_repo, "dw", ["owner:don"])


def fetch_other(gh, ticket_repo, harness_repo):
    """What a dw board read doesn't carry: harnest's owner:don issues and
    proposals awaiting approval, and dw's draft advisories."""
    items, errors = fetch_issues(gh, harness_repo, "harnest", ["owner:don"], ["harness", "status:needs-approval"])
    adv, adv_errors = fetch_advisories(gh, ticket_repo)
    return items + adv, errors + adv_errors


class Fetcher:
    """One fetch's last good answer, with the rate-limit rule: an error that
    says "rate limit" holds the fetch for ATTN_LIMITED_SECS and keeps the
    last items. run() is for one thread at a time; snapshot() for any."""

    def __init__(self, fetch, clock=time.time):
        self.fetch = fetch
        self.clock = clock
        self.mu = threading.Lock()
        self.items, self.errors = [], []
        self.fetched = 0.0
        self.hold_until = 0.0

    def run(self):
        """Fetches unless held; False when held (nothing asked)."""
        now = self.clock()
        with self.mu:
            if now < self.hold_until:
                return False
        try:
            items, errors = self.fetch()
        except Exception as e:  # noqa: BLE001 - shown on the card
            items, errors = [], [repr(e)]
        errors = list(errors)
        with self.mu:
            now = self.clock()
            if any("rate limit" in e.lower() for e in errors):
                self.hold_until = now + ATTN_LIMITED_SECS
                errors.append(f"GitHub rate limit: not asking again for {ATTN_LIMITED_SECS // 60} min")
                items = items or self.items  # keep showing the last good list
            self.items, self.errors = items, errors
            self.fetched = now
        return True

    def snapshot(self):
        with self.mu:
            return {
                "items": list(self.items),
                "errors": list(self.errors),
                "fetched": self.fetched or None,
                "held_until": self.hold_until if self.hold_until > self.clock() else None,
            }


def write_json(path, data):
    """<path> as JSON, mode 0600, through a temp file and a rename."""
    path = os.fspath(path)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".github.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise

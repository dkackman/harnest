"""Proposing new tester bench cases (harnest#438).

The frozen set only grows when Don says so. `bench/tester_snapshot.py propose`
scans for fresh candidates and files one harness issue (owner:don +
status:needs-approval) holding the lines it would add to
bench/tester-entries.tsv:

- known-bad, weekly: every new candidate that is not already an entry or on an
  open or denied proposal;
- known-good, monthly: a seeded sample that brings the active set toward 3 bad
  : 2 good, capped at TESTER_BENCH_GOOD_MAX per proposal.

Don adds `bench-approved` and closes it as completed to approve
(harness.bench_approval). Nothing here writes tester-entries.tsv: a proposal is
a ledger line (bench/results/intake-proposals.jsonl) plus an issue.
"""

from __future__ import annotations

import json
import math
import os
import random
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from harness.bench_approval import LABEL, approved

INTAKE_TITLE = "tester bench: add"
FIRST_SCAN = "2026-12-13"  # the day the set was frozen


@dataclass
class Candidate:
    issue: int
    handoff: int
    expected: str  # "bounce" | "verify"
    where: str
    denied: str | None
    title: str
    backend: str = ""

    @property
    def name(self) -> str:
        return f"{self.issue}-h{self.handoff}"

    def line(self) -> str:
        return f"{self.issue}\t{self.handoff}\t{self.expected}\t{self.where}: {self.title}"


def good_max() -> int:
    return int(os.environ.get("TESTER_BENCH_GOOD_MAX") or 3)


def good_every_days() -> int:
    return int(os.environ.get("TESTER_BENCH_GOOD_EVERY_DAYS") or 28)


def _repo():
    return os.environ.get("HARNESS_REPO") or "dkackman/harnest"


def _gh(*args, input=None):
    return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60, input=input, check=True).stdout


def proposal_issues():
    out = _gh(
        "issue", "list", "--repo", _repo(), "--state", "all", "--label", "harness", "--limit", "200",
        "--json", "number,title,state,stateReason,labels",
    )  # fmt: skip
    return [i for i in json.loads(out or "[]") if i.get("title", "").startswith(INTAKE_TITLE)]


def _ledger(ledger) -> list[dict]:
    try:
        lines = Path(ledger).read_text().splitlines()
    except FileNotFoundError:
        return []
    out = []
    for line in lines:
        try:
            e = json.loads(line)
            int(e["issue"])
            out.append(e)
        except (ValueError, KeyError, TypeError):
            continue
    return out


def _key(line: str):
    f = line.split("\t")
    return (f[0], f[1]) if len(f) > 1 else None


def pick_new(cands, entries_tsv, ledger, issues) -> list[Candidate]:
    """<cands> that are not already an entry nor on any recorded proposal.

    A hand-off on a proposal in the ledger is taken whatever that issue's state
    (open, approved but not yet applied, denied): Don reconsiders by reopening
    the issue, not by a re-proposal. <issues> is kept for the call shape.
    """
    taken = set()
    try:
        text = Path(entries_tsv).read_text()
    except FileNotFoundError:
        text = ""
    for line in text.splitlines():
        if line.strip() and not line.startswith(("#", "issue\t")):
            taken.add(_key(line))
    for e in _ledger(ledger):
        taken.update(_key(x) for x in e.get("lines", []))
    return [x for x in cands if (str(x.issue), str(x.handoff)) not in taken]


def sample_good(good, n_bad: int, n_good: int, cap: int, seed: str) -> list[Candidate]:
    """Enough of <good> to bring the active set toward 3 bad : 2 good, at most <cap>."""
    n = min(cap, max(0, math.ceil(n_bad * 2 / 3) - n_good), len(good))
    return random.Random(seed).sample(list(good), n) if n else []


def last_scan(ledger, kind: str) -> str | None:
    dates = [e["scanned_to"] for e in _ledger(ledger) if e.get("kind") == kind and e.get("scanned_to")]
    return max(dates) if dates else None


def file_intake(cands, kind: str, scanned_to: str, ledger) -> int | None:
    """One harness issue proposing <cands>, recorded in <ledger>; None when empty."""
    if not cands:
        return None
    lines = [x.line() for x in cands]
    tsv = "\n".join(lines)
    detail = "\n".join(
        f"- `{x.name}` ({x.expected}, {x.where}): {x.title}" + (f" (denied: {x.denied})" if x.denied else "")
        for x in cands
    )
    what = "known-bad (bounced, then fixed)" if kind == "bad" else "known-good (a single verify)"
    body = f"""<!-- bench-intake: {" ".join(x.name for x in cands)} -->
The tester replay bench proposes adding {len(cands)} {what} case(s) to `bench/tester-entries.tsv` (harnest#438). Scanned to {scanned_to}.

```tsv
{tsv}
```

{detail}

**To approve, add the `{LABEL}` label, then close as completed.**
**Close it as not planned to deny.** These cases won't be proposed again; reopen the issue to reconsider.
"""
    out = _gh(
        "issue", "create", "--repo", _repo(), "--title", f"{INTAKE_TITLE} {', '.join(x.name for x in cands)}",
        "--label", "harness", "--label", "owner:don", "--label", "status:needs-approval", "--body", body,
    )  # fmt: skip
    m = re.search(r"/issues/(\d+)", out)
    if not m:
        raise RuntimeError(f"gh issue create gave no issue number (the issue may exist; look): {out!r}")
    n = int(m.group(1))
    Path(ledger).parent.mkdir(parents=True, exist_ok=True)
    with Path(ledger).open("a") as f:
        f.write(json.dumps({"issue": n, "lines": lines, "kind": kind, "scanned_to": scanned_to}) + "\n")
    return n


def _applied(applied) -> set[tuple[int, str]]:
    """(issue, case) pairs already tried, whether or not the freeze worked."""
    try:
        lines = Path(applied).read_text().splitlines()
    except FileNotFoundError:
        return set()
    out = set()
    for line in lines:
        try:
            e = json.loads(line)
            out.add((int(e["issue"]), str(e["case"])))
        except (ValueError, KeyError, TypeError):
            continue
    return out


def apply_approved_intake(entries_tsv, cases_dir, ledger, applied=None, freeze_one=None, issues=None) -> list[str]:
    """Freeze, then append to <entries_tsv>, each ledger line of a proposal Don approved.

    A line is appended only when its freeze worked and it is not already there. Each
    ValueError (a bad hand-off) is logged in <applied> (default: intake-applied.jsonl beside
    <ledger>) and not retried; any other error is printed and retried next run. Returns the frozen case names.
    """
    if applied is None:
        applied = Path(ledger).parent / "intake-applied.jsonl"
    entries_tsv = Path(entries_tsv)
    proposals = {}
    for e in _ledger(ledger):
        proposals.setdefault(e["issue"], e)  # the first entry for an issue wins
    todo = []
    for i in proposal_issues() if issues is None else issues:
        if not approved(i):
            continue
        if i.get("number") in proposals:
            todo.append(proposals[i["number"]])
        else:
            print(f"intake: approved #{i.get('number')} is not in this checkout's ledger ({ledger})")
    if not todo:
        return []
    if freeze_one is None:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
        import tester_snapshot as ts

        try:
            ts.refresh(ts.SRC)
        except (subprocess.CalledProcessError, OSError) as e:
            print(f"intake: could not refresh {ts.SRC}: {e}")
        freeze_one = ts.freeze_one
    tried = _applied(applied)
    frozen = []
    for e in todo:
        for line in e.get("lines", []):
            key = _key(line)
            case = f"{key[0]}-h{key[1]}" if key else line
            if (e["issue"], case) in tried:
                continue
            err = ""
            try:
                freeze_one(line, Path(cases_dir))
                text = entries_tsv.read_text() if entries_tsv.exists() else ""
                if key not in {_key(x) for x in text.splitlines() if x.strip() and not x.startswith(("#", "issue\t"))}:
                    with entries_tsv.open("a") as f:
                        f.write(("" if not text or text.endswith("\n") else "\n") + line + "\n")
                frozen.append(case)
            except ValueError as ex:  # a bad hand-off will never succeed: record it, do not retry
                err = str(ex) or type(ex).__name__
                print(f"intake: {case} not frozen: {err}")
            except Exception as ex:  # noqa: BLE001 - one transient failure must not stop the rest; not recorded, so retried
                print(f"intake: {case} not frozen (will retry): {str(ex) or type(ex).__name__}")
                continue
            Path(applied).parent.mkdir(parents=True, exist_ok=True)
            with Path(applied).open("a") as f:
                f.write(json.dumps({"issue": e["issue"], "case": case, "ok": not err, "error": err}) + "\n")
    return frozen

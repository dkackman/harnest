"""Retiring tester bench cases that cannot run (harnest#438).

A frozen case can stop being runnable: a fixture only lem has, an old commit
that no longer deploys, a check the replay server cannot make. It then costs
every bench run and scores nothing. The set stays add-only, so nothing is
deleted:

- after a bench run, `proposals` finds the active cases whose every replay in
  each of their last TESTER_BENCH_RETIRE_AFTER bench runs (labels) was
  undeployable, handed back or incomplete (a `server_lost` replay is the
  server's fault, not the case's, and is left out), and `file_proposal` puts
  them on one harness issue for Don (owner:don + status:needs-approval);
- Don closes that issue as completed to approve, or as not planned to deny;
- at the start of the next bench run `apply_approved` moves each approved case
  to bench/tester-cases/retired/<case>/, its meta recording the issue and why.

A case already on an open proposal, or on a denied one, is not proposed again:
reopen the denied issue to reconsider.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

UNRUNNABLE = {"undeployable", "handed_back", "incomplete"}
NOT_THE_CASE = {"server_lost"}
TITLE = "tester bench: retire"
MARK = re.compile(r"<!-- bench-retire: ([^>]*?) -->")


def _repo():
    return os.environ.get("HARNESS_REPO") or "dkackman/harnest"


def proposals(rows, active, after: int = 2) -> list[tuple[str, str]]:
    """(case, why) for each active case unrunnable in each of its last <after> bench runs."""
    out = []
    for case in active:
        runs: dict[str, list] = {}
        for row in rows:
            if row.get("case") == case and row.get("verdict") not in NOT_THE_CASE:
                runs.setdefault(row.get("label", ""), []).append(row)
        if len(runs) < after:
            continue
        recent = sorted(runs.items(), key=lambda kv: min(r.get("at", "") for r in kv[1]))[-after:]
        if all(r.get("verdict") in UNRUNNABLE for _, rs in recent for r in rs):
            why = "; ".join(
                f"{label}: "
                + ", ".join(f"{sum(r['verdict'] == v for r in rs)} {v}" for v in sorted({r["verdict"] for r in rs}))
                for label, rs in recent
            )
            out.append((case, why))
    return out


def _gh(*args, input=None):
    return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60, input=input, check=True).stdout


def _proposal_issues():
    out = _gh(
        "issue", "list", "--repo", _repo(), "--state", "all", "--label", "harness", "--limit", "200",
        "--json", "number,title,body,state,stateReason",
    )  # fmt: skip
    return [i for i in json.loads(out or "[]") if i.get("title", "").startswith(TITLE)]


def _cases_of(issue) -> list[str]:
    m = MARK.search(issue.get("body") or "")
    return m.group(1).split() if m else []


def file_proposal(cases, label: str) -> int | None:
    """One harness issue proposing <cases> [(case, why)] for retirement; None when
    every one is already on an open or denied proposal. Returns the issue number."""
    taken = set()
    for i in _proposal_issues():
        if i.get("state") == "OPEN" or i.get("stateReason") == "NOT_PLANNED":
            taken.update(_cases_of(i))
    cases = [(c, why) for c, why in cases if c not in taken]
    if not cases:
        return None
    names = [c for c, _ in cases]
    rows = "\n".join(f"| `{c}` | {why} |" for c, why in cases)
    body = f"""<!-- bench-retire: {" ".join(names)} -->
The tester replay bench proposes retiring {len(cases)} case(s) (harnest#438). Each replay of these, in each of the case's last bench runs, came back undeployable, handed back or incomplete, so they cost every run and score nothing. Found after the run labelled `{label}`.

| case | its last bench runs |
|---|---|
{rows}

**Close this issue as completed to approve.** The bench driver then moves each case to `bench/tester-cases/retired/<case>/` at the start of its next run, recording this issue in the case's meta. Nothing is deleted.
**Close it as not planned to deny.** These cases won't be proposed again; reopen the issue to reconsider.
"""
    out = _gh(
        "issue", "create", "--repo", _repo(), "--title", f"{TITLE} {', '.join(names)}",
        "--label", "harness", "--label", "owner:don", "--label", "status:needs-approval", "--body", body,
    )  # fmt: skip
    m = re.search(r"/issues/(\d+)", out)
    return int(m.group(1)) if m else None


def apply_approved(cases_dir) -> list[str]:
    """Move every active case on a proposal closed as completed into retired/."""
    cases_dir = Path(cases_dir)
    done = []
    for i in _proposal_issues():
        if i.get("state") != "CLOSED" or i.get("stateReason") != "COMPLETED":
            continue
        for case in _cases_of(i):
            src = cases_dir / case
            if not (src / "meta.json").exists():
                continue
            dst = cases_dir / "retired" / case
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            meta = json.loads((dst / "meta.json").read_text())
            meta["retired"] = {"issue": i["number"], "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            (dst / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")
            done.append(case)
    return done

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
- Don adds the `bench-approved` label and closes that issue as completed to approve
  (harness.bench_approval), or closes it as not planned to deny;
- at the start of the next bench run `apply_approved` moves each approved case
  to bench/tester-cases/retired/<case>/, its meta recording the issue and why.

What a proposal names is read from the driver's own ledger
(bench/results/retire-proposals.jsonl), written when it files the issue, never
from the issue body: an issue the bench did not file, or a body edited after
filing, retires nothing. Only a case that `proposals` still returns is moved,
and only a name in the bench's own `<issue>-h<n>` form, directly under the
cases folder. A close alone approves nothing: agents share Don's gh
login, so the guard refuses them the `bench-approved` label and the label is
the proof the approval is Don's.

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

from harness.bench_approval import approved

UNRUNNABLE = {"undeployable", "handed_back", "incomplete"}
NOT_THE_CASE = {"server_lost"}
TITLE = "tester bench: retire"
CASE = re.compile(r"\d+-h\d+[a-z]?")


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
        "--json", "number,title,body,state,stateReason,labels",
    )  # fmt: skip
    return [i for i in json.loads(out or "[]") if i.get("title", "").startswith(TITLE)]


def _filed(ledger) -> dict[int, list[str]]:
    """{issue: cases} as the bench filed them."""
    out: dict[int, list[str]] = {}
    try:
        lines = Path(ledger).read_text().splitlines()
    except FileNotFoundError:
        return out
    for line in lines:
        try:
            e = json.loads(line)
            out[int(e["issue"])] = [str(c) for c in e["cases"]]
        except (ValueError, KeyError, TypeError):
            continue
    return out


def file_proposal(cases, label: str, ledger) -> int | None:
    """One harness issue proposing <cases> [(case, why)] for retirement, recorded in
    <ledger>; None when every one is already on an open or denied proposal.
    Returns the issue number."""
    filed = _filed(ledger)
    taken = set()
    for i in _proposal_issues():
        if i.get("number") in filed and (i.get("state") == "OPEN" or i.get("stateReason") == "NOT_PLANNED"):
            taken.update(filed[i["number"]])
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

**To approve, add the `bench-approved` label, then close as completed.** The bench driver then moves each case to `bench/tester-cases/retired/<case>/` at the start of its next run, recording this issue in the case's meta. Nothing is deleted.
**Close it as not planned to deny.** These cases won't be proposed again; reopen the issue to reconsider.
"""
    out = _gh(
        "issue", "create", "--repo", _repo(), "--title", f"{TITLE} {', '.join(names)}",
        "--label", "harness", "--label", "owner:don", "--label", "status:needs-approval", "--body", body,
    )  # fmt: skip
    m = re.search(r"/issues/(\d+)", out)
    if not m:
        return None
    n = int(m.group(1))
    Path(ledger).parent.mkdir(parents=True, exist_ok=True)
    with Path(ledger).open("a") as f:
        f.write(json.dumps({"issue": n, "cases": names, "label": label}) + "\n")
    return n


def apply_approved(cases_dir, ledger, eligible) -> list[str]:
    """Move into retired/ each case the bench put on a proposal now closed as
    completed, while it is still in <eligible> (what `proposals` returns now)."""
    cases_dir = Path(cases_dir)
    root = cases_dir.resolve()
    filed = _filed(ledger)
    done = []
    for i in _proposal_issues():
        if i.get("number") not in filed:
            continue
        if not approved(i):
            continue
        for case in filed[i["number"]]:
            if not CASE.fullmatch(case) or case not in eligible:
                continue
            src = cases_dir / case
            if src.resolve().parent != root or not (src / "meta.json").exists():
                continue
            dst = cases_dir / "retired" / case
            if dst.exists():
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            meta = json.loads((dst / "meta.json").read_text())
            meta["retired"] = {"issue": i["number"], "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            (dst / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")
            done.append(case)
    return done

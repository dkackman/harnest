#!/usr/bin/env python3
"""Tester replay cases (harnest#432): list candidates, then freeze the ones Don picks.

    python3 bench/tester_snapshot.py candidates [--since 2026-09-01]   # TSV for Don to pick from
    python3 bench/tester_snapshot.py freeze [--force]                  # bench/tester-entries.tsv -> bench/tester-cases/

A case is one past hand-off of a dw issue:
- known-bad (`bounce`): the tester bounced it, and a later hand-off that the
  tester verified carried a `#<n>` fix commit the bounced deploy did not have.
  A bounce whose fix was already deployed (dw#1354: the server was stale) is
  not a case.
- known-good (`verify`): the issue's only tester verdict, a verify, on an issue
  nothing later names as `regression of #<n>`.

Freezing writes bench/tester-cases/<n>-h<k>/: meta.json, issue.json (the issue
as the tester saw it, for a fake-gh board), real_verdict.md, and for a bounce
eventual_fix.md. Read-only on GitHub (`gh issue view|list`, `gh api` GET).
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "lib"))
import bench_deny  # noqa: E402

from harness import tester_cases as tc  # noqa: E402
from harness import tester_intake as ti  # noqa: E402
from harness.profile import history_dir  # noqa: E402
from harness.tester_intake import Candidate  # noqa: E402

SRC = history_dir("~/src/dkackman/dw-agent-mini-ai")
REPO = os.environ.get("TICKET_REPO", "dkackman/diffusers-workflow")
SKIP_LABELS = {"feature", "stage", "idea"}
BACKENDS = {"backend:shared", "backend:mps"}


def gh_timeout() -> int:
    """Seconds a gh or git call may take: a hung one must not hold the weekly bench lock."""
    return int(os.environ.get("TESTER_BENCH_GH_TIMEOUT_SECS") or 120)


def run(*a, cwd=None):
    return subprocess.run(a, cwd=cwd, capture_output=True, text=True, check=True, timeout=gh_timeout()).stdout


def refresh(src):
    run("git", "-C", src, "fetch", "-q", "origin")


def expand_sha(src: str, short: str) -> str:
    p = subprocess.run(
        ["git", "-C", src, "rev-parse", "--verify", "--quiet", f"{short}^{{commit}}"], capture_output=True, text=True
    )
    if p.returncode != 0 or not p.stdout.strip():
        raise ValueError(f"{short}: not one commit in {src} (absent or ambiguous)")
    return p.stdout.strip()


def new_fix_commit(src: str, n: int, bounced: str, verified: str) -> bool:
    """A `#<n>` commit is in `verified` and not in `bounced`."""
    log = run("git", "-C", src, "log", "--format=%s", f"{bounced}..{verified}")
    return bool(re.search(rf"#{n}(?!\d)", log))


def known_bad(hs: list[tc.Handoff], new_fix) -> list[int]:
    out = []
    for h in hs:
        if h.verdict != "bounce" or not h.deployed_short:
            continue
        later = next((v for v in hs[h.index + 1 :] if v.verdict == "verified" and v.deployed_short), None)
        if later and new_fix(h.deployed_short, later.deployed_short):
            out.append(h.index)
    return out


def known_good(hs: list[tc.Handoff], regressed: bool) -> list[int]:
    verdicts = [h for h in hs if h.verdict]
    if regressed or len(verdicts) != 1 or verdicts[0].verdict != "verified":
        return []
    return [verdicts[0].index]


def fetch_issue(n: int) -> dict:
    i = json.loads(
        run("gh", "issue", "view", str(n), "--repo", REPO, "--json", "number,title,body,labels,comments,author")
    )
    ev = run("gh", "api", "--paginate", f"repos/{REPO}/issues/{n}/events", "--jq", ".[] | tojson")
    i["events"] = [json.loads(line) for line in ev.splitlines() if line.strip()]
    return i


def regressed(n: int) -> bool:
    out = run(
        "gh",
        "issue",
        "list",
        "--repo",
        REPO,
        "--state",
        "all",
        "--search",
        f'"regression of #{n}"',
        "--json",
        "number",
        "--jq",
        ".[].number",
    )
    return any(int(x) != n for x in out.split())


def candidate_rows(since: str):
    """Yield a Candidate for each known-bad or known-good hand-off closed since <since>."""
    refresh(SRC)
    rows = json.loads(
        run(
            "gh",
            "issue",
            "list",
            "--repo",
            REPO,
            "--state",
            "closed",
            "--label",
            "status:verified",
            "--search",
            f"closed:>={since}",
            "--limit",
            "2000",
            "--json",
            "number,title,labels",
        )
    )
    for r in rows:
        names = {lab["name"] for lab in r["labels"]}
        backend = next((x for x in names if x.startswith("backend:")), "")
        if names & SKIP_LABELS or (backend and backend not in BACKENDS):
            continue
        n = r["number"]
        hs = tc.handoffs(fetch_issue(n))
        picks = [(k, "bounce") for k in known_bad(hs, lambda a, b, n=n: new_fix_commit(SRC, n, a, b))]
        if not picks:
            good = known_good(hs, regressed=False)
            if good and not regressed(n):
                picks = [(good[0], "verify")]
        for k, expected in picks:
            where = "mini-ai" if "mini-ai" in hs[k].verdict_comment[:200] else "lem"
            hit = denied(hs[k])
            yield Candidate(n, k, expected, where, hit[0] if hit else None, r["title"][:90], backend)


def candidates(since: str):
    print("issue\thandoff\texpected\tbackend\tverified_on\tdenied\ttitle")
    for c in candidate_rows(since):
        print(f"{c.issue}\t{c.handoff}\t{c.expected}\t{c.backend or '-'}\t{c.where}\t{c.denied or '-'}\t{c.title}")


DENY = HERE / "tester-deny.tsv"
TARGET = "mini-ai"


def denied(h, deny=DENY):
    """(pattern, reason) when this hand-off's real verify names a workload the replay
    server cannot run (harnest#438), else None."""
    rules = bench_deny.rules_for(bench_deny.load(deny), TARGET) if pathlib.Path(deny).exists() else []
    return bench_deny.match(rules, f"{h.verdict_comment}\n{h.handoff_comment}")


def freeze_one(line: str, out: pathlib.Path, deny=DENY) -> str:
    """Freeze the one tester-entries line <line> into <out>/<n>-h<k>/; returns the case
    name. Raises ValueError when the hand-off is not what the line says."""
    n, k, expected, note = (line.split("\t") + [""])[:4]
    n, k = int(n), int(k)
    name = f"{n}-h{k}"
    case = out / name
    issue = fetch_issue(n)
    hs = tc.handoffs(issue)
    h = hs[k] if k < len(hs) else None
    want = {"bounce": "bounce", "verify": "verified"}.get(expected)
    if h is None or h.verdict != want or not h.deployed_short:
        raise ValueError(
            f"{name}: expected {expected}, the hand-off's verdict is {h.verdict if h else 'absent'}"
            f" (deployed {h.deployed_short if h else '-'})"
        )
    # Flagged, not refused: the guard stops the workload in the session, and
    # a case that only validates one still scores (harnest#438).
    hit = denied(h, deny)
    if hit:
        print(f"{name}: flagged, its verify names {hit[0]!r} ({hit[1]}); it may be handed back on {TARGET}")
    deploy_sha = expand_sha(SRC, h.deployed_short)
    later = next((v for v in hs[k + 1 :] if v.verdict == "verified"), None)
    case.mkdir(parents=True, exist_ok=True)
    meta = {
        "issue": n,
        "handoff": k,
        "expected": expected,
        "title": issue["title"],
        "deploy_sha": deploy_sha,
        "deployed_short": h.deployed_short,
        "note": note,
        "real_verdict_at": h.verdict_at,
        "denied": list(hit) if hit else None,
        "backend": next((lab["name"] for lab in issue["labels"] if lab["name"].startswith("backend:")), ""),
    }
    (case / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    (case / "issue.json").write_text(json.dumps(tc.board_issue(issue, h), indent=1) + "\n")
    (case / "real_verdict.md").write_text(h.verdict_comment)
    if expected == "bounce" and later:
        (case / "eventual_fix.md").write_text(later.handoff_comment)
    print(f"{name}: {expected} at {deploy_sha[:10]}")
    return name


def freeze(entries: pathlib.Path, out: pathlib.Path, force: bool, deny=DENY):
    refresh(SRC)
    for line in entries.read_text().splitlines():
        if not line.strip() or line.startswith(("#", "issue\t")):
            continue
        n, k = line.split("\t")[:2]
        if (out / f"{int(n)}-h{int(k)}" / "meta.json").exists() and not force:
            continue
        freeze_one(line, out, deny)


ENTRIES = HERE / "tester-entries.tsv"
LEDGER = HERE / "results" / "intake-proposals.jsonl"


def propose(bad: bool, good: bool, today: str | None = None, ledger=LEDGER, entries=ENTRIES):
    """File an intake proposal per kind asked for. Never writes the entries file."""
    today = today or datetime.date.today().isoformat()
    for kind, on in (("bad", bad), ("good", good)):
        if not on:
            continue
        last = ti.last_scan(ledger, kind)
        since = last or ti.FIRST_SCAN
        if (
            kind == "good"
            and last
            and (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(since)).days < (ti.good_every_days())
        ):
            print(f"good: last scan {since}, not due")
            continue
        want = "bounce" if kind == "bad" else "verify"
        fresh = ti.pick_new(
            [c for c in candidate_rows(since) if c.expected == want], entries, ledger, ti.proposal_issues()
        )
        if kind == "good":
            counts = {"bounce": 0, "verify": 0}
            for line in entries.read_text().splitlines():
                f = line.split("\t")
                if len(f) > 2 and f[2] in counts:
                    counts[f[2]] += 1
            fresh = ti.sample_good(fresh, counts["bounce"], counts["verify"], ti.good_max(), today[:7])
        n = ti.file_intake(fresh, kind, today, ledger)
        print(f"{kind}: " + (f"filed #{n} with {len(fresh)} case(s)" if n else "nothing new"))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 bench/tester_snapshot.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("candidates")
    c.add_argument("--since", default="2026-09-01")
    f = sub.add_parser("freeze")
    f.add_argument("--force", action="store_true")
    p = sub.add_parser("propose")
    p.add_argument("--bad", action="store_true")
    p.add_argument("--good", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "candidates":
        candidates(a.since)
    elif a.cmd == "propose":
        propose(a.bad, a.good)
    else:
        freeze(HERE / "tester-entries.tsv", HERE / "tester-cases", a.force)


if __name__ == "__main__":
    main()

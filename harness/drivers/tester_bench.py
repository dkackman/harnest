"""The tester replay bench (harnest#432, roadmap R21).

    python3 -m harness.drivers.tester_bench [--model ID] [--runs N] [--cases 1304-h1,...] [--label L]
    python3 -m harness.drivers.tester_bench --summary [LABEL]

Replays frozen hand-offs (bench/tester-cases/, from bench/tester_snapshot.py)
through the tester's real verify session on mini-ai and scores whether it
bounced the known-bad ones and verified the known-good ones. Per run:

- hold mini-ai: its driver lock, never waited for (the loop holding it is a
  refusal, exit 2). A loop started while this holds it waits on that lock,
  and drives nothing meanwhile, lem included;
- per case: deploy its commit (a failed deploy is an `undeployable` row),
  check out the plugin at that commit, run TESTER_BENCH_RUNS sessions
  (harness/tester_bench_session.py), judge a known-bad case's bounce, and
  append a row to bench/results/tester.jsonl;
- before every session: TESTER_BENCH_MAX_USD against this label's rows, and
  DAY_BUDGET_USD against the live spend record, which each session's cost
  goes into (`bench:tester:<case>`);
- per case: the harness copy's regression-suite-*.md as of the real verdict,
  so a case written because of that verdict does not give the answer away;
- always, SIGTERM and SIGHUP included (one that lands mid-deploy waits for
  that deploy): put develop back on mini-ai, at develop's tip as of then, and
  check it. When that fails, logs/tester-bench/RESTORE-FAILED names where
  mini-ai is, and the run exits 3: run `scripts/testbed.sh mini-ai update`
  before the loop drives mini-ai again. The loop does not read the marker;
  the next good restore removes it.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from harness import deploy, spend
from harness import profile as prof
from harness import tester_bench_score as score
from harness import tester_bench_server as srvmod
from harness import tester_bench_session as sess
from harness.drivers.loop import role_model

REPO = Path(__file__).resolve().parents[2]
LOGS = REPO / "logs"
CASES = REPO / "bench" / "tester-cases"
RESULTS = REPO / "bench" / "results" / "tester.jsonl"
TARGET = "mini-ai"


def env(name, default):
    return os.environ.get(name) or default


def say(msg):
    print(f"{time.strftime('%H:%M:%S')} [tester-bench] {msg}", flush=True)


def read_rows():
    if not RESULTS.exists():
        return []
    return [json.loads(x) for x in RESULTS.read_text().splitlines() if x.strip()]


def append(row):
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    with open(RESULTS, "a") as f:
        f.write(json.dumps(row) + "\n")


def label_spent(label):
    return sum(r.get("cost") or 0 for r in read_rows() if r.get("label") == label)


def source_dir(server):
    base = os.environ.get("SOURCE_DIR")
    if base:
        return os.path.expanduser(base + ("" if server.primary else server.clone_suffix))
    return os.path.expanduser(prof.load().get("clones.source") + server.clone_suffix)


def develop_tip(src):
    out = subprocess.run(
        ["git", "-C", src, "ls-remote", "origin", "refs/heads/develop"], capture_output=True, text=True, timeout=120
    )
    sha = out.stdout.split()[0] if out.returncode == 0 and out.stdout.split() else ""
    if not sha:
        raise RuntimeError(f"cannot read origin/develop from {src}")
    return sha


# A signal that lands mid-deploy waits for the deploy to finish: restoring
# while deploy.sh <sha> still runs on mini-ai races it.
_in_deploy = False
_deferred = None


def _on_signal(sig, _frame):
    global _deferred
    if _in_deploy:
        _deferred = 128 + sig
        return
    sys.exit(128 + sig)


def deploy_case(server, sha, url, token):
    global _in_deploy
    _in_deploy = True
    try:
        return srvmod.deploy_commit(server, sha, url, token, say, str(LOGS))
    finally:
        _in_deploy = False
        if _deferred:
            sys.exit(_deferred)


def run(args) -> int:
    p = prof.load()
    server = p.server(TARGET)
    url, token = prof.resolve_url(server), prof.resolve_token(server)
    src = source_dir(server)
    model = args.model or role_model("tester")
    runs = args.runs or int(env("TESTER_BENCH_RUNS", "3"))
    cap = float(env("TESTER_BENCH_MAX_USD", "100"))
    judge_model = env("TESTER_BENCH_JUDGE_MODEL", "claude-opus-5-5")
    judge_budget = float(env("TESTER_BENCH_JUDGE_BUDGET_USD", "1"))
    names = (
        args.cases.split(",") if args.cases else sorted(d.name for d in CASES.iterdir() if (d / "meta.json").exists())
    )

    try:
        srvmod.hold(LOGS, server, say)
    except srvmod.Held as e:
        say(f"refused: {e}")
        return 2
    say(f"holding {TARGET}; a loop started now waits on its lock until this run ends, lem included")
    work = Path(tempfile.mkdtemp(prefix="tester-bench-"))
    copy = None
    develop = None
    rc = 0
    try:
        develop = develop_tip(src)
        copy, prompt = sess.make_copy(REPO, work)
        base = sess.head_of(copy)
        label = args.label or f"{model}@{prompt}"
        say(f"{label}: {len(names)} case(s) x {runs} run(s) on {TARGET}, cap ${cap:g}")
        stop = False
        for name in names:
            if stop:
                break
            case = CASES / name
            meta = json.loads((case / "meta.json").read_text())
            ok, head = deploy_case(server, meta["deploy_sha"], url, token)
            if not ok:
                say(f"{name}: undeployable at {meta['deploy_sha'][:10]} (mini-ai: {head.strip()})")
                append(score.undeployable_row(label, name, meta, model, prompt, head.strip()))
                continue
            if not sess.pin_suites(copy, meta.get("real_verdict_at"), base):
                say(f"{name}: no harness commit before its verdict; the suites are as of now")
            cwork = work / name
            plugin = sess.make_plugin_tree(src, meta["deploy_sha"], cwork)
            try:
                for n in range(1, runs + 1):
                    spent = label_spent(label)
                    if spent >= cap:
                        say(f"stopping: ${spent:.2f} spent under {label}, at or over TESTER_BENCH_MAX_USD={cap:g}")
                        stop = True
                        break
                    if spend.reached(str(LOGS), spend.budget()):
                        say("stopping: DAY_BUDGET_USD reached")
                        stop = True
                        break
                    res = sess.run_session(case, copy, plugin, src, url, token, model, cwork / f"r{n}")
                    spend.record(str(LOGS), f"bench:tester:{name}", str(res.log))
                    judged = None
                    if meta["expected"] == "bounce" and res.verdict == "bounced":
                        fix = case / "eventual_fix.md"
                        judged = score.judge(
                            score.judge_prompt(
                                meta,
                                (case / "real_verdict.md").read_text(),
                                fix.read_text() if fix.exists() else "",
                                res.final_comment,
                            ),
                            judge_model,
                            judge_budget,
                        )
                    row = score.row(label, name, meta, res, n, model, prompt, judged)
                    append(row)
                    say(
                        f"{name} run {n}: {res.verdict} (expected {meta['expected']}), ${res.cost:.2f}"
                        + (f", defect {judged['defect']}" if judged else "")
                    )
            finally:
                sess.remove_plugin_tree(src, plugin)
        say(score.summary(read_rows(), label))
    finally:
        # A second SIGTERM must not cut the restore short: mini-ai left on an
        # old commit is what the loop would verify against next.
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sig, signal.SIG_IGN)
        marker = REPO / srvmod.RESTORE_FAILED
        # develop's tip is read before anything is deployed: without it, nothing
        # was. The restore reads it again: develop moves while the bench runs.
        if develop is not None and srvmod.restore(server, url, token, lambda: develop_tip(src), say, logs=str(LOGS)):
            marker.unlink(missing_ok=True)
        elif develop is not None:
            head = deploy.deployed_head(server)
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {TARGET} is on '{head}', not develop\n")
            say(
                f"RESTORE FAILED: {TARGET} is on '{head}'. Run scripts/testbed.sh {TARGET} update before the loop drives it"
            )
            rc = 3
        if copy:
            sess.remove_copy(REPO, copy)
        shutil.rmtree(work, ignore_errors=True)
        srvmod.release(LOGS, server)
    return rc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m harness.drivers.tester_bench")
    ap.add_argument("--model")
    ap.add_argument("--runs", type=int)
    ap.add_argument("--cases")
    ap.add_argument("--label")
    ap.add_argument("--summary", nargs="?", const="", default=None, metavar="LABEL")
    a = ap.parse_args(argv)
    if a.summary is not None:
        print(score.summary(read_rows(), a.summary or None))
        return 0
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _on_signal)
    try:
        return run(a)
    except prof.ProfileError as e:
        say(f"error: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())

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
from harness import tester_cases as tc
from harness import tester_intake as intake
from harness import tester_retire as retire
from harness.drivers.loop import role_model

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib"))
import bench_deny  # noqa: E402

LOGS = REPO / "logs"
CASES = REPO / "bench" / "tester-cases"
RESULTS = REPO / "bench" / "results" / "tester.jsonl"
RETIRE_LEDGER = REPO / "bench" / "results" / "retire-proposals.jsonl"
INTAKE_LEDGER = REPO / "bench" / "results" / "intake-proposals.jsonl"
INTAKE_APPLIED = REPO / "bench" / "results" / "intake-applied.jsonl"
ENTRIES = REPO / "bench" / "tester-entries.tsv"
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
    return prof.history_dir(prof.load().get("clones.source") + server.clone_suffix)


def reachable(server) -> bool:
    """mini-ai answers ssh. When it thrashed under H3 (harnest#438) ssh timed out
    at the banner while its HTTP still answered, so ssh is the probe."""
    return deploy.ssh_ok(server)


def watchdog(server, fails):
    """A watch for run_session: False after <fails> failed probes in a row."""
    n = [0]

    def ok():
        n[0] = 0 if reachable(server) else n[0] + 1
        if n[0]:
            say(f"{server.name} did not answer ssh ({n[0]}/{fails})")
        return n[0] < fails

    return ok


def cancel_jobs(url, token) -> list:
    """Cancel every running or queued job on the server, over its HTTP API (which
    may answer when ssh does not). Best effort: returns the ids it asked to cancel."""
    base = url.rstrip("/").removesuffix("/mcp")
    # The token goes in on stdin (-H @-), never on a command line ps can show.
    auth = {"input": f"Authorization: Bearer {token}\n", "capture_output": True, "text": True, "timeout": 20}
    try:
        out = subprocess.run(["curl", "-s", "-m", "10", "-H", "@-", f"{base}/api/jobs"], **auth).stdout
        jobs = json.loads(out).get("jobs") or []
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
        return []
    ids = [j.get("id") for j in jobs if isinstance(j, dict) and j.get("status") in ("running", "queued")]
    for i in ids:
        subprocess.run(["curl", "-s", "-m", "10", "-X", "POST", "-H", "@-", f"{base}/api/jobs/{i}/cancel"], **auth)
    return ids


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


def retirement_candidates():
    """(case, why) for each active case unrunnable in each of its last
    TESTER_BENCH_RETIRE_AFTER bench runs."""
    after = int(env("TESTER_BENCH_RETIRE_AFTER", "2"))
    active = sorted(d.name for d in CASES.iterdir() if (d / "meta.json").exists())
    return retire.proposals(read_rows(), active, after)


def propose_retirements(label):
    """The retirement candidates, on one issue for Don (harnest#438). Never fatal."""
    props = retirement_candidates()
    if not props:
        return
    try:
        n = retire.file_proposal(props, label, RETIRE_LEDGER)
    except Exception as e:  # noqa: BLE001 - gh or the board; the run's rows stand
        say(f"retire: could not file a proposal for {' '.join(c for c, _ in props)}: {e}")
        return
    if n:
        say(f"proposed retiring {' '.join(c for c, _ in props)}: {retire._repo()}#{n}, for Don")


def run(args) -> int:
    p = prof.load()
    server = p.server(TARGET)
    url, token = prof.resolve_url(server), prof.resolve_token(server)
    src = source_dir(server)
    model = args.model or role_model("tester")
    runs = args.runs or int(env("TESTER_BENCH_RUNS", "3"))
    cap = float(env("TESTER_BENCH_MAX_USD", "100"))
    judge_model = env("TESTER_BENCH_JUDGE_MODEL", "claude-opus-5-6")
    judge_budget = float(env("TESTER_BENCH_JUDGE_BUDGET_USD", "1"))
    watch_secs = float(env("TESTER_BENCH_WATCH_SECS", "60"))
    watch_fails = int(env("TESTER_BENCH_WATCH_FAILS", "3"))
    # Retirements Don approved since the last run (harnest#438): never fatal.
    try:
        eligible = {c for c, _ in retirement_candidates()}
        for c in retire.apply_approved(CASES, RETIRE_LEDGER, eligible):
            say(f"retired {c} (approved): moved to bench/tester-cases/retired/")
    except Exception as e:  # noqa: BLE001 - gh or the board; the run goes on
        say(f"retire: could not apply approvals: {e}")
    # Intake Don approved (harnest#438): freeze it before the case list is read. Never fatal.
    try:
        for c in intake.apply_approved_intake(ENTRIES, CASES, INTAKE_LEDGER, INTAKE_APPLIED):
            say(f"intake: froze {c}")
    except Exception as e:  # noqa: BLE001 - gh or a clone; the run goes on
        say(f"intake: could not apply approvals: {e}")
    names = args.cases.split(",") if args.cases else tc.active_case_names(CASES)
    # A case whose real verify names a workload this server cannot run
    # (bench/tester-deny.tsv) is said, and still run: the guard refuses the
    # workload itself, and a case that only validates one still scores
    # (1205-h0 bounced that way). --skip-denied leaves them out (harnest#438).
    deny = REPO / "bench" / "tester-deny.tsv"
    rules = bench_deny.rules_for(bench_deny.load(deny), TARGET) if deny.exists() else []
    keep = []
    for name in names:
        hit = bench_deny.case_hit(rules, CASES / name)
        if hit:
            say(
                f"{name}: its verify names {hit[0]!r} ({hit[1]}); the guard refuses that in the session,"
                f" so it may be handed back{' (skipped: --skip-denied)' if args.skip_denied else ''}"
            )
        if not (hit and args.skip_denied):
            keep.append(name)
    names = keep
    # A row's case set is what this run covers (after --cases, retirements, intake and --skip-denied):
    # only a run over the whole active set makes the bench current for it.
    case_set = tc.case_set_id(names)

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
        # a case's commit is checked out from <src>, which may be a mirror nothing has fetched lately
        subprocess.run(["git", "-C", src, "fetch", "-q", "origin"], stdin=subprocess.DEVNULL, timeout=300)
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
                append(score.undeployable_row(label, name, meta, model, prompt, head.strip(), case_set))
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
                    res = sess.run_session(
                        case,
                        copy,
                        plugin,
                        src,
                        url,
                        token,
                        model,
                        cwork / f"r{n}",
                        base=base,
                        watch=watchdog(server, watch_fails),
                        every=watch_secs,
                    )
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
                    row = score.row(label, name, meta, res, n, model, prompt, judged, case_set)
                    append(row)
                    if res.verdict == "server_lost":
                        ids = cancel_jobs(url, token)
                        say(
                            f"lost {TARGET} during {name} run {n}: session stopped, "
                            f"cancelled {len(ids)} job(s) {' '.join(ids)}; stopping the run"
                        )
                        rc, stop = 4, True
                        break
                    say(
                        f"{name} run {n}: {res.verdict} (expected {meta['expected']}), ${res.cost:.2f}"
                        + (f", defect {judged['defect']}: {judged.get('reason', '')}" if judged else "")
                    )
            finally:
                sess.remove_plugin_tree(src, plugin)
        say(score.summary(read_rows(), label))
        propose_retirements(label)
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
    ap.add_argument("--skip-denied", action="store_true", help="leave out cases whose verify names a denied workload")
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

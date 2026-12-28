# Benchmarks

## The implementer replay benchmark

`run-bench.sh` measures the implementer against issues whose right answer is already known.
It re-runs the implementer on an issue from `bench/cases/`, starting at the `develop` commit
just before the real fix. The clone holds no later history and has no remote, and GitHub,
`lem`, MCP and the web are all denied. The script then scores the result four ways:
- new pytest failures;
- the real fix's tests run against the candidate;
- overlap with the files the real fix touched;
- a verdict (`pass`/`partial`/`fail`) from a separate Opus judge.

```sh
./run-bench.sh                              # all cases: claude-sonnet-5-6, the working-tree prompt
IMPLEMENTER_MODEL=opus ./run-bench.sh       # a different model
BENCH_PROMPT_REV=<commit> ./run-bench.sh    # the implementer prompt as of a commit
./run-bench.sh --summary                    # pass rate, cost and turns per configuration
```

It never touches `lem`, so it takes no driver lock. In the loop's checkout it runs as the loop's
sessions do: at `AGENT_USERS=all` the clones, tests and session are `harnest-agent`'s, and the judge
runs as `harnest-tester` ([agent-users.md](agent-users.md)). See [`bench/README.md`](../../bench/README.md).

## The tester replay bench

**The tester replay bench** (harnest#432) measures the tester: does it bounce a hand-off that was
wrong and verify one that was right? `python3 bench/tester_snapshot.py candidates` lists past
hand-offs (a known-bad one is a bounce whose eventual fix the bounced deploy lacked; a known-good
one a single verify nothing later regressed); you pick rows into `bench/tester-entries.tsv` and
`python3 bench/tester_snapshot.py freeze` writes `bench/tester-cases/`. Then
`python3 -m harness.drivers.tester_bench [--model ID]` replays each through the tester's real
verify session on mini-ai: it holds mini-ai's driver lock (and refuses while the loop holds it, so
release mini-ai first, `touch logs/stop-after-cycle.mini-ai`; a loop *started* while the bench
holds it waits on that lock until the bench ends, and drives nothing meanwhile, lem included),
deploys the case's commit, runs the session in a throwaway copy of the harness against a fake `gh`
board, and always puts `develop` back on mini-ai, SIGTERM and SIGHUP included, at develop's tip as
of then (`logs/tester-bench/RESTORE-FAILED` and exit 3 when it can't: run
`scripts/testbed.sh mini-ai update` before the loop drives mini-ai again; the loop does not read
the marker, and the next good restore removes it). The session gets no GitHub token and a `gh`
config dir of its own, so a real `gh` that a login profile puts ahead of the fake one is logged
out. It runs as you whatever `AGENT_USERS` is, since an agent user's fixed `PATH` would drop the fake
`gh`. The copy's regression suites are as of the real verdict, so a case written because of it
does not give the answer away. A replay deploys an old commit, without the server's later safety
fixes, so `bench/tester-deny.tsv` lists, per server, the workflows a replay may not start (MiniMax
H3 on mini-ai: it panicked the machine during the first baseline, harnest#438). The guard refuses
them in the session, and the tester hands the case back to lem. A hand-off whose real verify names
one is flagged, not dropped: `candidates` marks it in its `denied` column, `freeze` says so and
records it in the case's meta, and the driver names it before running it (`--skip-denied` leaves
such cases out). A case that only validated the workload still scores. A watchdog stops the run
when the server stops answering ssh mid-session (`TESTER_BENCH_WATCH_SECS`). It limits how much of
a run is wasted; it does not protect the machine: on 2026-12-13 a cancel did not stop an H3 load
already under way, and mini-ai rebooted. The deny list is what keeps such a load from starting.
Every replay also starts as a first session, with the copy's progress ledger cleared.

## Retiring a tester bench case

**Retiring a case** (harnest#438). After a run, the driver files one harness issue for you
(`owner:don` + `status:needs-approval`, titled `tester bench: retire …`) listing the cases that
were unrunnable (every replay undeployable, handed back or incomplete) in each of their last
`TESTER_BENCH_RETIRE_AFTER` bench runs. To approve, add the `bench-approved` label, then close it as completed: the next run moves those
cases to `bench/tester-cases/retired/`, recording the issue in their meta; commit the move with
the results. Close it as not planned to deny, and they won't be proposed again. Nothing is
deleted, and a `server_lost` replay doesn't count against a case. The cases an approval covers
come from the driver's own record of what it filed (`bench/results/retire-proposals.jsonl`), not
from the issue body, so a look-alike issue or an edited body retires nothing, and a case is moved
only while it still qualifies. A close alone approves nothing: agents share your `gh` login, but the guard refuses every
agent the `bench-approved` label, so only you can approve. Rows go to
`bench/results/tester.jsonl`; `--summary` gives the bounce rate on known-bad cases, the verify rate
on known-good ones, and cost per correct verdict.

## Adding tester bench cases

**Intake** (harnest#438). Once a week `scripts/bench-if-stale.sh` runs
`python3 bench/tester_snapshot.py propose --bad --good` before it looks at the implementer bench,
so intake runs whether or not that bench is stale, and a failure is logged and never stops the
implementer run. It reads the mini-ai dw clone's history: `SOURCE_DIR` when set, else your mirror under
`AGENT_ROOT/mirror`, else `~/src/dkackman/dw-agent-mini-ai`. Each
proposal is one harness issue (`owner:don` + `status:needs-approval`) per kind (bad or good),
holding many hand-offs, not one issue per hand-off. A known-bad one (`--bad`) is a bounce whose eventual fix the bounced deploy lacked. A known-good
one (`--good`) is a single verify nothing later regressed, sampled at most `TESTER_BENCH_GOOD_MAX`
per proposal and `TESTER_BENCH_GOOD_EVERY_DAYS` apart. What was filed is recorded in
`bench/results/intake-proposals.jsonl`; a hand-off that has been proposed is never proposed
again, so reopen its issue to reconsider it. The ledgers (`bench/results/intake-*.jsonl`) are the
state of the checkout the weekly job (`scripts/bench-if-stale.sh`, run by launchd) uses, so run the
tester bench from that checkout: an approval for an issue missing from this checkout's ledger is
skipped, with an `intake: approved #N is not in this checkout's ledger` line.

**Approval.** Add the `bench-approved` label, then close the issue as completed. Only you can add
it: the guard refuses agents adding the label (removing it is allowed), every `gh label` write
and `gh alias set/import/delete`. A close without the label, whatever its reason, approves
nothing and counts as a denial: those hand-offs are not re-proposed (reopen the issue to
reconsider). A freeze that fails with a bad hand-off is logged and not retried; any other error
is retried the next run.

**Apply.** The next bench run freezes the approved cases at its start, from the ledger and not
the issue body, and records them in `bench/results/intake-applied.jsonl`. Commit the new cases with the results.

**Case-set id.** Each row in `bench/results/tester.jsonl` records the set of cases its run
covered. A changed set makes the tester bench stale, and only a run over the full set makes it
current again.

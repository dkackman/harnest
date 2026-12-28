# Results ledger

One append-only JSONL file per regression case, named for the case id
(`S-F001.jsonl`, `SE-P001.jsonl`, …), with one line for every session that
was handed the case or answered for it: how it ended and, where the driver
timed it, how long it took. The drivers write it, not the agent:
`run-regression.sh` (through `scripts/record-results.sh`),
`harness.drivers.regression` and the fleet (`harness/results.py`), after
every session. Committed with `regression-perf/` around every level, or at the
end of a fleet run (`commit_suite_changes`, `harness.suite.commit_paths`,
and `harness.lane_tree.commit_results` with agent users on).

What it is for: which cases cost a run its time and how often each one
fails, skips or goes unanswered, read across runs. It is not a
measurement: a `-P` case's timing and a `metrics:` reading belong in
`regression-perf/`, which the agent compares against. Nothing here is
compared by an agent, and a case's outcome here never changes the suite.

One object per line, keys in this order:

```json
{"ts":"2026-10-24T09:12:03Z","level":"smoke","case":"S-F002","outcome":"fail","issue":812,"secs":41.5,"session":"regression:smoke.1 of 9","head":"develop @ 1a2b3c4d5","model":"claude-sonnet-5-5","server":"lem"}
```

- `ts` — UTC, when the driver recorded the line (the session's end).
- `level` — `smoke` / `complete` / `model-specific` / `security`.
- `case` — the case id; matches the filename.
- `outcome` — the session's `REGRESSION-RESULT` line for the case (`pass`,
  `fail`, `skip`, `pending`); else `skip` for a `REGRESSION-SKIP` line; else,
  for a case the session was handed, `not run` when it died or reported its
  server unreachable, and `unreported` when it ended (budget or turns ran
  out) without answering. A case the fleet re-queues gets a second line
  from the session that runs it again.
- `issue` — the issue number a `fail` named (`fail #812`), or `null`.
- `secs` — seconds from the case's `REGRESSION-CASE` line to the next one
  (or the session's end), or `null` when the driver didn't time it. Only
  the fleet times cases; `run-regression.sh` and `harness.drivers.regression`
  write `null`.
- `session` — the session's log label (`regression:smoke.2 of 9`,
  `regression:smoke.lem-1.3`), as in `loop.log`.
- `head` — what the server was running (`deployed_head`).
- `model` — the model id the session resolved to.
- `server` — the server the case ran on (`lem`, `mini-ai`, …).

**Measurement gap.** Only fleet runs (`harness.drivers.fleet`) carry
`secs` today: the fleet watches each session's `REGRESSION-CASE` lines as
they arrive, and the level drivers (`run-regression.sh`,
`harness.drivers.regression`) read the session's log only after it ends,
when it holds no times. Their rows have `"secs": null`. A reader of case
times filters out null and groups by `server`: a time is its server's
hardware, never pooled with another's.

A server other than the primary keeps its own ledger in a subdirectory
named for it (`regression-results/mini-ai/S-F001.jsonl`), same format, as
`regression-perf/` does: its outcomes and times are its own hardware's.

## Why the prompt carries the text

Before 2026-10-24 a regression chunk's prompt named its case ids and the
session found them in the suite file itself: every session opened with a
`Grep` for `^### ` and read its cases from there. `15962db` put the cases'
text in the chunk prompt instead (R16 task 21). The measurement
(R16 task 35, taken 2026-12-05), from the fleet's smoke runs on Sonnet 5.5,
with `logs/fleet/runs/*.json` for each run's sessions and cost and the
lanes' raw streams (`logs/regression.fleet.<lane>.jsonl`) for turns and
tool calls:

| smoke run | cases | sessions | turns/case | $/case | Read+Grep/case |
|---|---|---|---|---|---|
| 2026-10-18 12:17, before | 82 | 37 | 11.6 | 0.170 | 2.61 |
| 2026-11-08 18:31, after | 86 | 30 | 8.2 | 0.092 | 0.24 |
| 2026-11-13 18:59, after | 86 | 29 | 8.0 | 0.088 | 0.36 |
| 2026-11-20 14:38, after | 87 | 29 | 7.8 | 0.091 | 0.23 |
| 2026-11-20 17:55, after | 87 | 27 | 8.0 | 0.089 | 0.28 |
| 2026-11-21 14:13, after | 87 | 30 | 8.0 | 0.104 | 0.29 |

About half the cost per case and a third fewer turns; reading the suite
nearly stopped. How each run's sessions were found: the before run is the
first sessions of every lane's stream, and they sum to the run's recorded
cost exactly. An after run's sessions are those whose Claude Code transcript
starts inside the run's start and finish times; each matches the run's
recorded session count and cost to the cent. Sessions before 2026-11-08 have
no transcript left, so no after run earlier than that is listed. The before
run had a fourth lane (`minid-1`) and the R16 hardening landed between the
two, so the drop belongs to R16's regression-cost phase as a whole, the
inlined text first among it.

# The regression suite

The regression drivers run the regression agent. It uses the same consumer-only fence as the
tester, but it never hands work to anyone: it runs cases and reports failures on GitHub.
Each level has its own file and its own workspace, so levels never share fixtures or
affect each other's timings:

| level | file | workspace | what belongs there |
|---|---|---|---|
| `smoke` | `regression-suite-smoke.md` | `regression-smoke` | fast, fundamental, general-purpose; the default |
| `complete` | `regression-suite-complete.md` | `regression-complete` | general-purpose but slower or more edge-case; runs after `smoke` |
| `model-specific` | `regression-suite-model-specific.md` | `regression-model-specific` | tied to one video/image model or pipeline; opt-in |
| `security` | `regression-suite-security.md` | `regression-security` | hostile-input probes against the default security posture; opt-in; a hole it finds goes to a private draft advisory, never an issue ([ticket-protocol.md](ticket-protocol.md)) |

A set names levels, not cases: `[suite.sets]` in `targets/dw/profile.toml` holds
`preflight = ["smoke", "security"]`, the release gate. Every driver (`run-regression.sh`,
`harness.drivers.regression`, the fleet, the requirements generator, the dashboard) takes a set's
name where it takes a level's, and runs each member from its own suite file, so a case added to
smoke or security is in preflight with no other edit.

Which driver to run depends on `AGENT_USERS`:

- **`consumer` or `all`** (the live loop runs at `all`): `python3 -m harness.drivers.regression` for one server,
  or the fleet for every server's lanes. Both must start from a checkout under `AGENT_ROOT`
  that is on `main`, and in the loop's checkout an unset `AGENT_USERS` takes the loop's. Sessions run
  as `harnest-tester`, each lane in a suite tree of its own that the driver lands on `main`.
  The dashboard's Controls start the fleet.
- **`0`**: any of these, or `./run-regression.sh`, which refuses any other `AGENT_USERS`. Unset in
  the loop's checkout counts as the loop's value, so there it refuses too unless the loop runs at `0`.

All three take the same levels, sets and `REGRESSION_CASES`; the fleet takes no suite-file override.

```sh
# one server; at AGENT_USERS=0, ./run-regression.sh takes the same arguments
python3 -m harness.drivers.regression                    # smoke (default)
python3 -m harness.drivers.regression complete           # smoke, then complete
python3 -m harness.drivers.regression security           # one opt-in level
python3 -m harness.drivers.regression all                # all four, once each
python3 -m harness.drivers.regression preflight          # a set: smoke, then security (the release gate)
python3 -m harness.drivers.regression smoke my-suite.md  # override one level's file (with agent users on, one committed on main); workspace comes from the filename
REGRESSION_CASES=M-F176 python3 -m harness.drivers.regression model-specific  # one case, and the cases it depends on
# the release set, across every server's lanes (add --plan first to see where each case would run)
python3 -m harness.drivers.fleet preflight
```

- **Case IDs** carry a per-level prefix (`S-`/`C-`/`M-`/`SE-`). A case states its intent
  and expected result, and the agent checks the exact call shape against the live tool
  schema on every run.
- **Chunking:** a level runs as sessions of `CASES_PER_SESSION` consecutive cases, plus a
  final sweep that removes leftover artifacts. The default is 3 cases on a provider that
  declares a context window under 120k tokens, and 8 otherwise. Set it to `0` to run each
  level in one session.
- **Cleanup:** each case deletes what it generated once it and anything depending on it
  are done. What stays is the durable fixtures listed in the suite's "Fixtures" section
  and artifacts an open issue needs for a repro.
- **Performance:** `regression-perf/` holds one append-only JSONL file per case, recording
  each timing or declared metric, pass or fail. When no human has set a `baseline:`, a
  reading more than about 50% over the recent or all-time median is flagged. The format is
  in [`regression-perf/README.md`](../../regression-perf/README.md).
- **Who adds cases:** all three consumer-side paths grow the suites. The regression agent
  adds cases next to ones it already covers. The tester adds a case after verifying it
  over MCP. The implementer only *proposes* a case in its hand-off comment, because it
  doesn't have this repo and a case isn't confirmed until the tester runs it.
- **What's in a suite file:** only the durable test. A pass leaves no trace in the file,
  and a failure becomes an issue.
- **Removing a case:** no agent deletes or weakens one. The only route is a proposal filed
  on this repo, labeled `suite` + `status:needs-approval`.
- **Commits:** the single-server drivers commit suite, `regression-perf/` and
  `regression-results/` changes before the first level and after each one; the fleet commits
  at the end of the run (with agent users on, edits left over from before it are committed first). They flag any commit that removed lines.

Run it by hand, from cron, or with the `loop` skill. The loop and the regression drivers
share a lock per server (`logs/.driver.lock` for lem) and wait for each other, because a deploy
would restart the server partway through a regression run.

**Nightly** is off by default. Start the loop with `REGRESSION_NIGHTLY_AT=<hour 0-23>` to turn it
on: once a day, at or after that hour, each driven server runs `REGRESSION_NIGHTLY_LEVEL`
(default `all`) when its GPU slot is free. A release freeze or a spent day budget holds it. Its output is
`logs/nightly-regression.log` (`.mini-ai` before `.log` for mini-ai). `scripts/loop.zsh` doesn't
remember the setting, so give it again on every restart.

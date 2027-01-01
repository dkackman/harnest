# Tests

Moved from `CLAUDE.md`. Sections named "below" in this text now live in sibling files: Running → `running.md`, Tests → `tests.md`, Permissions → `permissions.md`, Ticket protocol → `ticket-protocol.md`, the component list → `components.md`.

`tests/run.sh [name]` runs every `tests/test-*.sh` (plain bash on `tests/lib.sh`, no bats).
Twenty-nine files:
- `test-dw-setup.sh`: `tools/dw-setup` (harnest#458) offline: `remote.py` on a fake checkout with a
  stub `dw`, reached through `dw-setup.py` and a stub `ssh`. It covers seed, remove and stat
  steps, trees with hashes before and after each run, the throwaway `HOME` (deleted, and with no
  `CODEX_HOME`, `XDG_*` or `DW_*`), every refusal before ssh (`..`, absolute paths, flags off the
  list, an install run without `--no-service`/`--no-open`), a seed through a symlink, an
  out-of-date host runner, and a host that answers with no JSON.
- `test-server-tester-setup.sh`: `scripts/server-tester-setup.sh`, the commands it prints for lem
  and mini-ai: the runner key and alias, the root-owned runner and `authorized_keys` with the
  forced command, and the checks.
- `test-server-agent-setup.sh`: R18's `scripts/server-agent-setup.sh`, the commands it prints for lem
  (Linux) and mini-ai (macOS) from the profile and a fake `sudo` holding a key: the account, the
  home's traverse ACL for the agent alone, log access, `safe.directory` and the checks by absolute
  path, no `#` line in a paste block, block 1 only while the agent has no key, an unknown host refused.
- `test-agent-root-setup.sh`: R18's `scripts/agent-root-setup.sh` against a temp `AGENT_ROOT`.
  It checks the layout's groups and modes, that no git metadata is group-writable, the clones
  and the harnest checkout from local origins, the copied `.env`, the agents' git config
  through a fake `sudo`, a rerun that adds nothing twice, and that a symlink in the layout is
  refused. Needs the harnest-* groups and users; skips elsewhere.
- `test-agent-exec.sh`: R18's `scripts/agent-exec` and `scripts/gh-route`, with a temp `HOME` and
  a stub `gh`. `agent-exec` refuses a missing env file, or one its group or others can read (exit 78),
  sources a 0600 one and fixes `PATH`. `gh-route` gives `-R`/`--repo`, `gh api repos/...`, a git
  credential `path=` and the `origin` remote the dw or harnest token, any other repo none, never
  `GITHUB_TOKEN`, and never picks itself as the real `gh`.
- `test-agent-clone-real.sh`: R18 stage 2's code-tree cycle at `AGENT_USERS=all`, with the real
  `harnest-agent` account through real `sudo` and `agent-exec`, in a temp `AGENT_ROOT` under
  `/private/tmp`. `code_tree.make` and `remove` with the agent's runners make and drop a tree (and its
  `venv`/`ui/node_modules` links) that the agent owns. The agent commits and pushes to a local bare
  "GitHub" as itself, and `landing.landed` finds the commit on Don's mirror. A logging `git` first on
  Don's `PATH` shows that his git never runs `-C` in the clone or its tree. A `core.fsmonitor` trap that
  the agent plants in its clone never fires during the loop's decision reads (`landing`,
  `deploy_policy`, `rev-parse` of the mirror's `origin/develop`). It does fire for the agent's own git,
  and the file it leaves is the agent's. Skipped without the account, `sudo -n` to it, or Don in
  `harnest-code`.
- `test-delegate.sh`: R19's escalation delegate outside the guard and the classifier:
  `delegate_record` (run-loop.sh) logging a ruling, an amendment or a pass-through to
  `logs/delegate.jsonl` from the comment the session posted, and the digest's Delegate rulings
  section. The delegate's guard rows are in `test-guard.sh`, its queue in `classify-cases.json`.
- `test-bench.sh`: the weekly implementer bench, `scripts/bench-if-stale.sh` (R21 trigger 2), in a
  stub checkout: skips a current bench, runs a stale, absent or unknown one pinned to `HEAD` and
  the verdict's model under a `weekly/` label with its run cap, one run at a time (a dead run's
  pid file doesn't block), and runs nothing without a verdict. And `run-bench.sh`'s
  `BENCH_RUN_MAX_USD`, with a stub `claude` and no cases, so no session starts. Where the
  `harnest-agent` account exists, one whole made-up case as you and at `AGENT_USERS=all` through a
  stand-in sudo: the same score, and no git of yours in the agent's clone.
- `test-classify.sh`: `lib/classify.jq` over fixture boards in `tests/classify-cases.json`,
  one per protocol state. Add a board when you add or change a state; a board's
  `expect_reason` checks reasons too, for a state a driver reads by reason.
- `test-consolidation.sh`: the curator's weekly consolidation (`lib/consolidation.py`) on a
  fixture tree with a canned `arch_report.py`.
- `test-drivers.sh`: the real `run-loop.sh`, `lib/features-pass.sh`, `run-regression.sh`,
  `run-release.sh`, `run-curate.sh` and `run-retro.sh` against `tests/fake-gh.py` (a JSON
  board that edits change; it lists newest first within `--limit`, honours the `--search`
  qualifiers the drivers use, and stamps comments with `FAKE_GH_AUTHOR` and the time) and a
  throwaway git origin. It covers the bash loop kept as the fallback (`run-loop.sh`, `lib/run-item.sh`), and what the
  live loop still reaches: `lib/board.sh` and the bash drivers. It leaves to `test-loop-py.sh`, `tests/py` and
  `test-regression-py.sh` what they already cover for the Python loop. It covers triage's
  owner-only context, the closures window, withheld comments, a docs review, the arch reviewer's
  map, the bash loop and regression driver refusing `AGENT_USERS` other than `0`, the scheduled jobs taking the loop's
  setting, a release freeze, the curator held by one and its audited removals, an outside filing,
  stranger markers, the features pass (and the dw freeze and its unpark), the regression chunks
  and the mini-ai test bed, release, curate, retro and digest, the Mac's closures, `drain_left`
  waiting on Don or on a claimed feature's stage at another loop, and item mode (`lib/run-item.sh`: one session for one issue, no lock, no deploy, no suite commit, the suite tree as the tester's cwd, the task and closures split, `park`, the queue as part of the item: a feature parent's spec item runs no stage verify).
- `test-fleet.sh`: a whole regression fleet run (`harness/drivers/fleet.py`) against three
  `tests/fake-mcp.py` servers, `REGRESSION_CASES` narrowing its plan and a run, and the preflight
  (a server a session can't reach stops the run before any session, run record or commit;
  `FLEET_PREFLIGHT=0` skips it). Where the `harnest-tester` account exists, a run as it through a
  stand-in sudo: each lane in its suite tree, its edits landed, a stopped run's too
  (`test-regression-py.sh` has the same for one server; `tests/py/test_lane_tree.py` the parts).
  `tests/py/test_preflight.py` covers the init-event probe
  and the ssh error the refusal quotes.
  `tests/py/test_automode_replay.py` covers R22's classifier replay offline: reading a session's
  outcome (allowed, denied with its reason, no verdict, a rule's denial, altered, not made, a
  sandbox failure), the checkout path rewrite, the settings arm without its guard hook, the
  sandbox profile, the session login (a private copy, gone at the end), an Edit path outside the
  checkout never prepared, the proxy refusing every host but the API, and one session end to end with a
  stub `claude`, checking the call is never in the user message.
- `test-guard.sh`: `guard.py` as a table (role, session kind, command, allowed or refused),
  including the implementer's `develop` pushes (what is refused outright before the gate, the
  fence's limits are in `permissions.md`). Each row is a fresh run of the guard, forked by
  `tests/guard-runner.py` from a process that has already loaded it (stdin a pipe, the row's own
  cwd and environment, harness modules re-imported); a call id on every answer makes a runner
  out of step fail loudly.
- `test-lint.sh`: `bash -n` under `/bin/bash` 3.2, `shellcheck -S error`, Python parses,
  `ruff check` and `ruff format --check` clean under `ruff.toml` (a missing ruff fails; fix with
  `ruff check --fix . && ruff format .`), and every knob read (`${KNOB:-}` in the drivers and
  `scripts/*.sh`, `environ.get("KNOB")` in `lib/`, `scripts/` and `harness/` Python) is named
  in the README or a `docs/harness/` page (the knobs live in `knobs.md`).
- `test-providers.sh`: the shared helpers. Session outcomes on canned logs, the stream
  renderer against `tests/fixtures/stream.expected`, model/effort validation, the
  no-progress ledger, `handoff_count`, `park_external_issues`, the driver lock, suite commits,
  the board snapshot cache, the spend record with `day_budget_reached`, and `status_board_from`
  byte for byte against what `status_board` printed (`tests/fixtures/status-board.json` and
  `.expected`).
- `test-python.sh`: the `harness/` unit tests in `tests/py/` (stdlib `unittest`). R18's suite-tree hardening:
  - `test_suite_tree.PinnedGit`: a tree's `.git` swapped for a repo whose fsmonitor leaves a marker,
    a nested repo (any case, unreadable dirs fail closed), a staged nested repo with a filter and a
    hostile `.gitmodules`, and a symlink on a renumbered file's path.
  - `test_sync`: the loop's checkout pushes its `main` against a local bare repo. It covers
    ahead (a push), behind (left alone), diverged (a merge outside the checkout), a merge conflict,
    a refused push retried after a fetch, and GitHub unreachable.
  - `test_agent_user.LandAsTester`: the whole make, write, land, renumber and remove cycle, with
    the tester writing through sudo and `agent-exec`. It is skipped without the account.

  The suites the tests cover: contract,
  dashboard, fleet, parity, perf check, rank, results, rotation (`fleet --rotate`'s slice, harnest#408), suite, bench status (a stale bench, and its prompt files held to `role_prompt`, harnest#434); R17: scheduler, board,
  loop, loop state, deploy policy, lock, gpu-busy; spend, with the day budget and the dry-round
  rule in the loop driver; R17 1b: `code_tree.py` (`test_code_tree`), `tickets.py`, `landing.py`
  (refused-push counting, landed commits), the code pool in the scheduler and `loop_state`
  (waits, landings, held issues, the 24 h series), the loop driver's refused-push count, held
  issue and `SOURCE_DIR` following develop (`test_loop`; `GithubReadTest`: the board and
  `logs/loop/github.json` from the lead's snapshot, the other fetch's thread, the refresh flag,
  nothing from a lockless run), `test_attention` (the "Needs you" items, the dw set as exactly
  the `owner:don` issues, the rate-limit hold), `test_dashboard` (the loop
  card's code-pool, landings and utilization rows, rendered by `tests/fixtures/render-loop.js`
  from `tests/fixtures/loop-state/*.json`; `LoopGithub`: "Needs you" from the live loop's
  file, the fallback, the refresh link), `test_dashboard_control` (the dashboard's
  controls: who may ask (loopback only, unlock cookie and key, token, JSON, same origin), what may be asked, and the
  argv each ask becomes, plus the handler end to end with the runner stubbed, and a regression run that
  failed before its first record, shown with its output), `test_regression_users` (the `AGENT_USERS` the regression and fleet drivers take, and the mirror they read the plugin from at `all`), and the code passes (`test_passes_code`), whose
  prompts, flags and session environment are diffed against `lib/run-item.sh`'s), and the reviewer and
  delegate, tester, feature lead and curator passes (`test_passes_readers`, `test_passes_tester`,
  `test_passes_lead`, `test_passes_housekeeping`, on `passes_parity.py`, which also compares the prompt file, MCP
  config, OS user, board, log and files left), what the sessions that only read can really run
  (`test_reader_fence`: the real `claude` CLI against a scripted local stand-in for the API, `claude_probe.py`, so no
  model and no network; skipped where there is no `claude`), and the UI review: `test_ui_invariant` (what a
  ticket's block may say, and each check on a small tree with stand-in tools) and `test_passes_ui`
  (its prompt, when it may close, what goes to Don, the hand-off's marker). Also:
  `test_agent_clone` (a command run in the agent's clone, as `harnest-agent` at `all`),
  `test_plugin_export` (the consumers' plugin tree under `AGENT_ROOT`), `test_profile` (suite sets,
  and where clones, mirrors and history are read from), `test_guard_drafts` (the tester runs only its own drafts and setup
  specs), `test_reply_size` (the reply-size hook), `test_live_cost` (a running session's cost so
  far), `test_bench_approval` (when a bench case change counts as approved), `test_delegate_replay`
  (R19's replay cases) and `test_consolidation_wrap` (`lib/consolidation.py run --wrap`).
- `test-loop-py.sh`: the R17 loop driver (`harness/drivers/loop.py`) end to end, each
  scenario in its own world in parallel: `lib/board.sh` (and the `HARNEST_GITHUB_DW` file its
  rows write); a design beside a verify; one gpu
  slot; deploys batched, after the running gpu session, retried then parked, the gpu slot held
  through a failed deploy until the server answers again; SIGTERM mid-deploy; a verify beside a
  spec gets a fresh plugin tree; plugin-only and
  deployed fixes with no deploy; a GitHub outage; a stale lock; stop-after-cycle for one
  server; SIGTERM; a rate-limit pause; the standing task's gate; suite trees landing, a
  suite conflict kept on a branch; the curator; the nightly regression; `DRAIN=1`; `--only`; and
  the code passes in Python (`harness/passes/code.py`), ported from `test-drivers.sh`: the
  no-progress park, fix then verify, a stranded issue's triage, no triage for a ready fix, the
  architecture review a `dw/` hand-off queues, escalation and the park after bounces, the spec
  race and the owner's plan in a build, the freeze park, Don's hand-back, close-out and its park,
  and mini-ai's claims (whole features, a claim tie, a stage sent there); and the code pool: a
  worktree per code item (three fixes at once, each landing on develop; every tree gone at the
  exit, `SOURCE_DIR` never worked in) and a review or design on mini-ai's slot while lem holds its
  lock. At most
  `scenario_jobs` worlds run at once.
- `test-loop-zsh.sh`: `scripts/loop.zsh`'s `AGENT_USERS` rule (harnest#460, #453) with a stub driver:
  from a fake `AGENT_ROOT` checkout an unset or empty value starts and restarts at `consumer`;
  `consumer` and `0` start and are named in the started line and `status`; a working
  clone still starts at `0`. The remembered settings (`logs/loop.settings`): a start's
  `AGENT_USERS`, slot counts, `DAY_BUDGET_USD` and models come back on a bare start or restart, a set value wins and an
  empty one drops it, a tampered file's non-word values and unknown names are never used,
  `forget` clears them, and a working clone keeps none.
- `test-ratchet.sh`: the architecture ratchet (`lib/arch_ratchet.py`, the guard's
  `arch_gate`) on fixture repos with a stand-in `arch_metrics.py`.
- `test-regression-py.sh`: the Python regression driver against `run-regression.sh`, same
  scenarios, outputs diffed (parity); and, for the Python one alone, lem's own
  `regression_skip_cases` held back.
- `test-release.sh`: `lib/release.sh`'s gate markers, board check, findings validation and
  notes insertion.
- `test-requirements-py.sh`: the requirements generator (`harness/drivers/requirements.py`)
  end to end. Which other cases a prompt carries as context is in `tests/py/test_requirements.py`.
- `test-setup.sh`: `scripts/setup-mac-loop.sh` (twice, the second a no-op) and
  `scripts/install-schedules.sh` (retro, digest, suite audit, the weekly bench) under a throwaway `HOME`.
- `test-sync.sh`: `scripts/sync-fixtures.sh` with fake curl, rsync and ssh.
- `test-testbed.sh`: `scripts/testbed.sh` with fake ssh and curl.
- `test-tester-bench.sh`: the tester replay bench (harnest#432) offline: one session through the
  real `harness.passes.tester` in a harness copy, on a fake board seeded from a frozen case, with a stub
  claude that verifies, bounces or files an issue, or runs the session's own guard hook on an H3
  `run_workflow` (refused on mini-ai by the deny list) (all of it stays on the board; live `logs/` is
  untouched; the prompt states the head the tester was told and the plugin at the case's commit);
  the session gets no GitHub token and a gh config dir of its own; then the driver: two cases by
  two runs (the suites as of each verdict, committed), an undeployable case, the run cap, a held
  server refused, SIGTERM mid-session and mid-deploy (the deploy finishes, then develop), SIGHUP,
  develop moving mid-run (the restore takes the new tip), and a restore that fails (marker, exit 3,
  lock gone; the next good restore removes the marker), a case whose verify names a denied workload
  (named and still run; `--skip-denied` leaves it out), and a server that stops answering ssh mid-session (the
  watchdog kills the session, cancels the running and queued jobs over HTTP with the token on
  stdin, writes a `server_lost` row, exits 4), and retirement (a case handed back in every replay is
  proposed on a fake harness board, not twice; once the issue is closed as completed the next run
  moves it to `retired/` and leaves it out, but not a case written into the issue body after filing;
  a `gh` that fails never fails the run). The
  pieces have unit tests in `tests/py/test_tester_cases.py`, `test_tester_snapshot.py`,
  `test_tester_bench_server.py`, `test_tester_bench_score.py`, `test_tester_bench_pin.py` and
  `test_bench_deny.py` (`lib/bench_deny.py`, the deny list the guard, the freezer and the driver share),
  `test_tester_intake.py` (new cases proposed for Don's approval),
  and `test_tester_retire.py` (which cases qualify for retirement, the proposal issues, and that only a bench-filed proposal,
  only its recorded cases, only cases that still qualify and only `<issue>-h<n>` names directly under the
  cases folder are ever moved).
- `test-handoff-gate.sh`: the implementer's hand-off gate on a fixture dw checkout, with npm
  and the venv's python stubbed: the UI's Playwright e2e on a `ui/` change (HEAD built and run
  once, the base only when HEAD fails and then kept per base commit, the stamp skipping a rerun), a new failure
  refused by name, a red base's own failure let through, no e2e without a `ui/` change, a HEAD
  that can't run or build refused, an unrunnable base skipped, and the port lock waited on. The
  same gate on a push to `develop`: each refspec spelling refused on a red commit, the pushed ref
  gated rather than the working tree, the `origin/develop` tip as the base (its own failure let
  through, the later label free), one base run shared by two worktrees, a develop push refused
  unless alone on its line (merge/commit/reset/cd/checkout before it, a pipe, a newline),
  `--all` and glob refspecs refused, `-c`/`--git-dir` before `push`, a `GIT_DIR`, `HOME` or
  `XDG_CONFIG_HOME` prefix and a push refspec, push URL, mirror or URL rewrite in the checkout's
  config refused, an alias to push resolved and gated (one carrying `-c`, and a shell alias,
  refused), a bare push whose `@{push}` is develop under `push.default=upstream`/`tracking` gated
  while one tracking its own branch passes, a green
  fast-forward gated and let through, a non-fast-forward push refused and unstamped (the
  label gate still refuses its failure; the message names the gate's base under the fallback), `develop_tip` ignoring a global `url.*.insteadOf`, the tip read with `ls-remote` even when the local
  `origin/develop` was moved onto the failure, and the fallback to `HARNEST_BASE_COMMIT` when
  `HARNEST_DEVELOP_REMOTE` is unset or unreachable.
- `test-ui-check.sh`: `tools/ui-check/ui-check.mjs` against a fixture page on 127.0.0.1:
  steps, mocks built from the real answer (and a status), stubs (POST on write routes only, GET
  anywhere on the origin), abort, the rerun route allowed and restart-batch blocked, inspect's
  attributes, dup_ids, window_flag, viewport (the page sees the width; bounds refused), stream
  (an EventSource gets JSON, named and multi-line events, gives up on a 500 reconnect after a
  `once` stream and on a 204, reconnects without `once`; event and body-cap refusals), request recording, the origin lock, fetch (JSON, HEAD,
  the 256 KB cap on a sized and an endless chunked body, an endless drip returned at the step
  timer, JSON too deep to print, redirects not followed, `/api/...` and `/openapi.json` only
  with dot-segment escapes refused, path and method refusals, never in `recorded`, the token
  scrubbed from an echo, from Location and content type, and where the cap cuts through it),
  bearer-token injection from an MCP config (and its scrubbing) against an auth-requiring server, a
  backtracking regex ended by the step cap, SIGTERM leaving no Chromium, locator and spec-path refusals.
  Skipped when `tools/ui-check/node_modules` is missing.
- `test-ui-ratchet.sh`: the UI's architecture ratchet (`check_ui`) on fixture repos.

Two bash 3.2 traps the suite has already caught: an apostrophe in a comment inside `<( )`
("bad substitution"), and `source <(…)`, which 3.2 doesn't support.

# Knobs

Every environment variable a driver reads is named here or elsewhere under `docs/harness/` (`tests/test-lint.sh` checks). The loop and the drivers it shares settings with:

| var | default | what |
|---|---|---|
| `SOURCE_DIR` | `~/src/dkackman/dw-agent` (`-<target>` on another target) | agents' clone of the dw repo, with its own `venv`; the base of every code item's worktree (`<SOURCE_DIR>-code-<slot>`), for every server, so another target's clone (`-mini-ai`) is read only for its plugin tree and develop/deploy reads. The tools that only read history (`scripts/delegate-replay.py`, `bench/snapshot.py`, `bench/tester_snapshot.py`, the tester bench) take it as given; unset, they read `AGENT_ROOT/mirror/<clone>.git` where it exists, else the clone. At `AGENT_USERS=all` leave it unset: the clones are `AGENT_ROOT/clones/<clone>`, and the loop and `harness.drivers.regression` refuse to start with it set. `run-release.sh` there defaults to a clone of its own, `AGENT_ROOT/tools/dw-agent` |
| `PLUGIN_TREE` | `~/src/dkackman/dw-agent-plugin` (`-<target>` on another target) | detached worktree reset to `origin/develop`; where the tester and regression agent load the `dw` plugin from. With `AGENT_USERS` on they load an export instead, `AGENT_ROOT/plugins/<server>` (`harness/plugin_export.py`, no `.git`); at `all` the `[clones]` paths also move, under `AGENT_ROOT/clones` |
| `TICKET_REPO` / `TICKET_OWNER` | `dkackman/diffusers-workflow` / `dkackman` | where the tickets live; the only login whose issues and comments are trusted |
| `DW_URL` | the target's (`http://lem:8765/mcp`) | the MCP endpoint |
| `DW_TOKEN_LEM` / `DW_TOKEN_MINI_AI` / `DW_TOKEN` | unset | the server's MCP token: `DW_TOKEN_<TARGET>` (the target upper-cased, `-` as `_`; `token_env` in `targets/dw/profile.toml` for the Python drivers), else `DW_TOKEN`. With neither set every driver, `scripts/testbed.sh`, `scripts/sync-fixtures.sh` (unless `DW_TARGET_WORKSPACE` is given) and `contract/run.py` refuse to start. No token is kept in git: put them in `.env` at the harness root (gitignored; `cp .env.example .env`), or export them; a variable already set wins over the file |
| `SPIKE_SERVER` / `SPIKE_DW_URL` | `lem` / `http://<server>:8765/mcp` | `scripts/r18-spike.sh` (R18 Task 1, `docs/harness/agent-users.md`): the server whose ssh port, API port and MCP init each agent user is checked against |
| `AGENT_USERS` | `0` | R18: which sessions run as an agent user instead of `don`, through `sudo -n -u` (`harness/agent_user.py`): `0` none, `consumer` the consumer roles (tester, regression, digest, the benches' judges) as `AGENT_USER_CONSUMER`, `all` those plus the code roles as `AGENT_USER_CODE`, in split clones (the agent's clones, your bare mirrors for every driver decision; setup needs `--code-agent`). Any other value refuses to start; so does a role the module does not map. `scripts/loop.zsh` started from `AGENT_ROOT`'s checkout treats unset or empty as `consumer` (harnest#460, #453): there the rollback, `0`, is said outright. That checkout also remembers the last start's value, its role models (`*_MODEL`, `*_PROVIDER`, `*_EFFORT`), slot counts and `DAY_BUDGET_USD` in `logs/loop.settings` and reuses each one a start leaves unset; empty drops it, `scripts/loop.zsh forget` drops all. The scheduled retro, audit and digest, the regression and fleet drivers, the implementer bench, the delegate replay and `run-release.sh` take the running loop's value there when they have none of their own (`recorded_mode` in `harness/agent_user.py`). So does `run-features.sh`; `run-regression.sh` runs only at `0`, so there it refuses unless the loop runs at `0` or you give `0`. The tester bench's replays always run as `don`. Setup: `docs/harness/agent-users.md` |
| `AGENT_USER_CODE` / `AGENT_USER_CONSUMER` | `harnest-agent` / `harnest-tester` | R18: the macOS users the code roles and the consumer roles run as when `AGENT_USERS` includes them |
| `AGENT_ROOT` | `/Users/Shared/harnest` | R18: the agent-readable tree outside `/Users/don`; sessions start through `$AGENT_ROOT/bin/agent-exec` |
| `SESSION_ROLE` | the label's prefix | R18, set by the drivers, not by hand: the role `run_claude_session` maps to an agent user, for labels whose prefix is not a role (`regression-mini-ai:…`, `curate:…`) |
| `SESSION_AGENT_USER` | empty | R18, internal: the agent user the running bash session started as, so `kill_session_tree` signals it through `sudo -u` |
| `FLEET_MIN_BATCH` | `3` | the fleet's fewest cases per session and per steal, since every session pays a fixed setup (system prompt, suite header, tool schemas): a steal must move at least this many, from an equally fast lane only when it keeps a full batch |
| `FLEET_PREFLIGHT` | `1` | the fleet's check, before it starts any session, that this machine reaches each server the way a session would (`ssh <host> true`, and a `claude -p` with the lane's MCP config, stopped at its init event): a failure stops the run with a local-side error and no tickets (harnest#419); `0` skips it |
| `FLEET_SERVERS` / `HARNEST_REQUIREMENTS` | every server in `targets/dw/profile.toml` / `regression-requirements.json` | `python3 -m harness.drivers.fleet --plan <level>`: which servers take part, and the requirements file it dispatches by (`docs/superpowers/specs/2026-10-18-regression-fleet.md`) |
| `REQUIREMENTS_MODEL` / `REQUIREMENTS_PROVIDER` / `REQUIREMENTS_EFFORT` / `REQUIREMENTS_BUDGET_USD` / `REQUIREMENTS_CASES_PER_SESSION` | `claude-sonnet-5-6` / `PROVIDER` / `EFFORT` / `2` / `12` | `python3 -m harness.drivers.requirements [level\|all] [--force] [--cases …] [--dry-run]`: generates `regression-requirements.json` with read-only sessions against the primary, only for cases without a current entry, and commits it |
| `SESSION_STALL_SECS` / `SESSION_TOOL_STALL_SECS` / `SESSION_REJECTED_STALL_SECS` | `900` / `2400` / `120` | the Python drivers' session watchdog: a session with no output this long (on the model's turn / with a tool call in flight / after a rejected rate limit) is stopped, so the rate-limit sleep and the retry run; `0` turns one off |
| `HARNEST_ENV_FILE` | `.env` at the harness root | the secrets file `resolve_token` reads (`load_env_file` in `providers.sh` and `harness/profile.py`): `KEY=value` lines, never sourced, and only `DW_TOKEN`/`DW_TOKEN_*` keys; anything else is ignored with a warning |
| `MCP_TOOL_TIMEOUT` / `CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT` | `1900000` / `1900000` | Claude Code's per-call MCP limits in ms (wall clock / no progress), exported for every agent session: a little over dw's 1800 s `wait_for_job` cap, so the server's clamp answers first (#546). Unset, the idle limit is 5 min for an HTTP server |
| `DW_TARGET` | `lem` | which test bed `run-loop.sh`, `run-features.sh`, `run-regression.sh`, `python3 -m harness.drivers.regression` and `scripts/testbed.sh` run against: a row of `target_row` in `providers.sh` (`lem`, `mini-ai`), or for `harness.drivers.regression` any server in the profile (`minid` too); `run-release.sh` is lem only. The loop takes `--servers` instead |
| `SHARED_PASSES` | unset | `1`/`0` forces whether this loop runs the server-free passes (feature design, docs and architecture review, curator review). Unset: lem's loop always does, and another target's loop only while lem's isn't running. The design, decompose or review of an issue a loop has claimed runs in that loop either way |
| `DW_TARGET_WORKSPACE` / `DW_ORIGIN_URL` | asked of the server / the dw repo on GitHub | the test bed's `--workspace` root, for `scripts/sync-fixtures.sh`; what `scripts/setup-mac-loop.sh` clones |
| `PROVIDER` | `anthropic` | `anthropic`, `ollama` or `gateway`; see "Models and providers" below |
| `IMPLEMENTER_MODEL` / `TESTER_MODEL` | `claude-sonnet-5-6` / `claude-opus-5-6` | per-role models (tester pinned to the exact id, not the `opus` alias); each has a `*_PROVIDER` defaulting to `$PROVIDER` |
| `TRIAGE_MODEL` / `TRIAGE_PROVIDER` | the tester's | triage is strong by default: a wrong `wontfix`/`duplicate` never bounces back |
| `REGRESSION_MODEL` | `claude-sonnet-5-6` | every regression driver (`harness.drivers.regression`, the fleet, `run-regression.sh`); same `*_PROVIDER` pattern |
| `LEAD_MODEL` / `LEAD_PROVIDER` | the tester's | the feature lead, in both drivers; `LEAD_WORKER_MODEL` (`claude-sonnet-5-6`) runs its code subagents |
| `LEAD_STAGE_BUDGET_USD` / `LEAD_CLOSEOUT_BUDGET_USD` / `TESTER_SPEC_BUDGET_USD` | `15` / `3` / `8` | per-session caps in the loop, with `LEAD_DESIGN_BUDGET_USD` (6) and `LEAD_DECOMPOSE_BUDGET_USD` (4) |
| `EFFORT` | `medium` | `--effort` for every role; override per role with `IMPLEMENTER_`/`TESTER_`/`TRIAGE_`/`REGRESSION_`/`LEAD_`/`CURATOR_EFFORT` and `REVIEWER_EFFORT` (triage and the docs reviewer follow the tester's) |
| `IMPLEMENTER_BUDGET_USD` / `TESTER_BUDGET_USD` / `TRIAGE_BUDGET_USD` | `8` / `5` (`8` on a non-lem target) / `3` | `--max-budget-usd` per session; `0` = uncapped |
| `REGRESSION_BUDGET_USD` | `6` | per regression chunk |
| `NO_PROGRESS_PARK_AFTER` | `2` | sessions in a row that leave an issue's state, labels and markers unchanged and cite no new commit in a `progress:` comment before the driver parks it with Don; `0` = never, for this and `VERIFY_PARTIAL_PARK_AFTER` |
| `VERIFY_PARTIAL_PARK_AFTER` | `6` | tester sessions that each record newly passed cases (`<!-- harnest:passed <sha> <case> ... -->`) without finishing the check, before the driver parks the issue with Don; such a session does not count towards `NO_PROGRESS_PARK_AFTER`. `0` = never |
| `AUTOCOMPACT_TOKENS` | `120000` | `--autocompact` for every session |
| `TESTER_TASK_EVERY` | `4` | `run-loop.sh` only: run the tester's standing-task session every Nth cycle (the R17 driver uses `TESTER_TASK_GAP_SECS`) |
| `TESTER_TASK_DRY_ROUNDS` / `TESTER_TASK_DRY_MAX` | `2` / `4` | the dry-round rule, both loop drivers: a standing-task session that files no issue and adds no suite case is a dry round (the count is `logs/task-dry`; the R17 driver keeps when the task last started in `logs/task-last`, so a restart resumes its cadence rather than waiting a whole gap). From `TESTER_TASK_DRY_ROUNDS` dry rounds in a row the task runs at half its cadence (`TESTER_TASK_EVERY` or `TESTER_TASK_GAP_SECS`), halving again per further dry round down to 1/`TESTER_TASK_DRY_MAX`; the first round that finds something puts it back. `TESTER_TASK_DRY_ROUNDS=0` turns the rule off |
| `DAY_BUDGET_USD` | `0` | a cap on what every driver on this checkout spends in one local day, from `logs/spend.tsv` (one line per session: date, epoch, dollars, label, model); `0` = uncapped. Once reached, a loop starts no session and waits for midnight (`DRAIN=1` exits instead), and the nightly regression waits too. Both loops and every other driver count toward it, but only the loops hold for it: a driver you start by hand runs regardless. A session already running finishes, so the day can end over by one session's cap. Remembered across the live checkout's restarts (`logs/loop.settings`) |
| `IMPLEMENTER_ESCALATE_AFTER` / `IMPLEMENTER_PARK_AFTER` | `2` / `4` | bounces before escalating to `IMPLEMENTER_ESCALATE_MODEL` / parking with Don; `0` = never |
| `IMPLEMENTER_ESCALATE_MODEL` / `IMPLEMENTER_ESCALATE_PROVIDER` | the tester's | the escalated fix session's model (`harness/passes/code.py`; `run-loop.sh` keeps the tester's). Set it to keep escalations off a tester trial's model |
| `DEPLOY_ON_MISMATCH` | `1` | `run-loop.sh` only (the R17 driver deploys when a waiting verify needs it): redeploy `develop` if `lem` is on anything else before the tester pass; `0` = warn only |
| `IMPLEMENTER_CLAIM_MAX` | `10` | most issues one implementer pass claims; the rest stay unclaimed for another loop; `0` = no cap. Only the rollback bash loop's batch pass reaches it: an R17 loop item claims one issue |
| `ONLY_ISSUES` | unset | restrict a cycle to these issue numbers |
| `HARNEST_ITEM` | unset | `1`: `run-loop.sh` is sourced by `lib/run-item.sh <pass> <queue> <issue>` (or an issue-less pass) to run one pass for one issue: no lock, no deploy, no suite commit (a `<last-session>.land` note instead), no cycle loop. Set by `run-item.sh`, not by hand. Part of the bash fallback: the R17 driver runs every pass from Python (`harness/passes/`) and starts no `run-item.sh` |
| `HARNEST_ITEM_QUEUE` | unset | the bash item mode only (`HARNEST_ITEM`): the item's queue (`tester:verify`, `lead:build`, ...), set by `run-item.sh` from its `<queue>` argument. `queue_issues` gives nothing for any other queue, and `only_issues_filter` matches the issue exactly (no parent widening), so an item runs that one branch for that one issue. Not set by hand |
| `HARNEST_LAST_SESSION` | `logs/.last-session.loop` in the bash loop | set by the R17 driver for each item (its passes, and `run-item.sh`, refuse to run without it): the session's last-session file (`logs/.last-session.item.<slot>`, relative to the checkout), emptied when the item starts. Its prompt files and session logs (`logs/<role><sfx>.item.<slot>.log`/`.jsonl`) take the same tag, and so does `lib/features-pass.sh` in a `features` item |
| `DEPLOYED_HEAD` / `HARNEST_DW_FROZEN` | asked of the server / of develop | item mode: what the server runs and whether dw's freeze is on (`0`/`1`), as the scheduler last read them |
| `HARNEST_DW_MIRROR` | `SOURCE_DIR` | set by the loop driver for every item, housekeeping pass and board read, not by hand (R18 stage 2): where a freeze or develop read is made. At `AGENT_USERS=all` it is Don's bare mirror of the clone's origin (`AGENT_ROOT/mirror/<clone>.git`), since the clone is `harnest-agent`'s; below `all` it is `SOURCE_DIR` itself. The code pass reads the freeze there (`Ctx.frozen`, when `HARNEST_DW_FROZEN` is not given), and at `all` its architecture review check fetches and diffs there instead of in the code tree |
| `HARNEST_CODE_TREE` | unset | a code item (`python3 -m harness.passes.code`: `implementer:fix`, `lead:build`, `lead:closeout`): the session's own worktree of `SOURCE_DIR`, its cwd; unset, the session works in `SOURCE_DIR`. Set by the driver, not by hand |
| `HARNEST_LEAD_TREE` | unset | `harness/passes/lead.py` (and the bash fallback, `lib/features-pass.sh`): the design or decompose item's lead slot tree (`<LEAD_TREE>-s<N>`), already at `origin/develop`; the pass reads it and neither fetches nor refreshes. Unset, the Python pass refuses to run and the bash one refreshes `LEAD_TREE` itself. Set by the driver, not by hand |
| `HARNEST_DEVELOP_REMOTE` | `https://github.com/<ticket_repo>.git` (the target profile's `ticket_repo`) | the guard's push gate (`guard.py develop_tip`): the URL it `git ls-remote`s (no global or system git config) for `develop`'s tip, the base a push of `develop` is gated against. The R17 driver sets it for every session from the profile, never from a checkout's config; one set in the driver's own environment wins (a fork, a mirror). Unset or unreachable, the gate falls back to `HARNEST_BASE_COMMIT` and says so |
| `HARNEST_E2E_LOCK` | `/tmp/harnest-dw-e2e.lock` | the guard's hand-off gate (`guard.py E2E_LOCK`): the file two hand-offs on one box take turns on for the UI e2e's fixed port. Only the offline tests set it (`tests/lib.sh`, to their own temp file) so a test run never contends with a live hand-off |
| `HARNEST_PUSH_HOLD_SECS` | `90` | the guard's push turn (`guard.py push_lock`): how long a passing push gate keeps the turn after the hook, waiting for `develop`'s tip to show the push, before the next code slot may gate. The offline tests set `0` (`tests/lib.sh`): they never push |
| `HARNEST_SESSION_TREE` / `HARNEST_SESSION_BASE` | unset | set by the driver for a tester or curator item, and for a regression session with agent users on: the session's own suite worktree (`harness/suite_tree.py`, absolute) and the 40-hex `main` sha it was made at. The session runs there and the guard holds its suite files to that base; a code session is never told. Not set by hand |
| `HARNEST_DRIVEN` | unset | the servers the loop driver drives, space-separated; the driver sets it for its board reads and sessions, so `lib/classify.jq` moves a `backend:shared` GPU session whose claim holder isn't driven ([second-server.md](second-server.md), "A claim follows the driven servers"). Unset (the bash loop, a hand run), nothing moves |
| `HARNEST_GITHUB_DW` | unset | set by the loop driver, not by hand: on its first server's per-poll board read only (never a lockless run's), `lib/board.sh <target>` also writes this file (0600) from the same snapshot: the status lines and every open issue, which the driver turns into `state.json`'s board and `logs/loop/github.json`, the dashboard's "Needs you" ([watching.md](watching.md)). Unset, nothing is written |
| `HARNEST_SERVER_FREE` | `1` | `0` keeps `lib/classify.jq`'s server-free queues (fix, build, close-out, spec, design, decompose, the reviews) on the old claim and backend rule: a claimed one waits for its holder's loop, an unclaimed one for a loop whose server its backend allows. `run-loop.sh` sets it outside item mode, since its sessions claim for their own server; the loop driver leaves it on ([second-server.md](second-server.md), "Which loop works which issue") |
| `TESTER_PART` | `all` | `run-loop.sh` only: which part of `tester_pass` runs: `all` (the loop), `issues`, `task` (the standing task, now) or `closures`; `run-item.sh` sets it. Read in item mode only; the loop always runs `all` |
| `LOOP_CODE_SLOTS` | 1 per driven server (`2` for lem + mini-ai) | R17 loop driver: code sessions at once on this Mac, one pool for every server; by default one per driven server, as before the pool. At >1 the `LOOP_FREE_SLOTS` default is this plus `LOOP_LEAD_SLOTS` plus 2. At most 3 features build at once (1 at 2 units), and from 3 units `lead:build` never takes the last code unit, so a fix can always start. A fix's batch members and a feature's sibling stages never start beside it, nor in the same round. The live checkout's `scripts/loop.zsh` remembers the last start's value (`logs/loop.settings`) |
| `PYTEST_XDIST_AUTO_NUM_WORKERS` | this Mac's cores ÷ `LOOP_CODE_SLOTS` (3 at 4 slots on 12 cores) | R17 loop driver: the xdist workers each code item's pytest starts (dw's `pytest.ini` runs `-n auto`), so the code pool's pytests share the Mac's cores instead of each taking all of them. One set in the driver's own environment wins |
| `LOOP_LEAD_SLOTS` | `2` | R17 loop driver: `lead:design` and `lead:decompose` sessions at once on this Mac, one pool for every server. Each unit has its own detached tree, `<LEAD_TREE>-s<N>` of lem's `SOURCE_DIR`, which the driver resets to `origin/develop` before the item starts (`HARNEST_LEAD_TREE`). Each also takes a `free` unit; the `LOOP_FREE_SLOTS` default leaves room for both pools full at once. Remembered across the live checkout's restarts (`logs/loop.settings`) |
| `LOOP_FREE_SLOTS` | 2 per driven server; `LOOP_CODE_SLOTS` + `LOOP_LEAD_SLOTS` + 2 when code slots are above 1 (`6` at the two-server default, `8` at 4 code slots) | R17 loop driver (`python3 -m harness.drivers.loop`): server-free sessions (code, review, design, spec, curator) at once on this Mac; one is kept for `reviewer:arch`, `implementer:fix` and `lead:build` while there are 2 or more. Remembered across the live checkout's restarts (`logs/loop.settings`) once set, and a remembered value no longer follows the code and lead slots: set it empty to go back to the derived default |
| `DELEGATE_IN_LOOP` | `1` | R19's escalation delegate, on by default (Don, 2026-11-25): `lib/classify.jq` routes an `owner:don` ask (`needs-approval`, `plan-review`, `needs-info`) to `delegate:rule` instead of `don`, harnest suite escalations go to `delegate:suite`, and the loop runs them. `0` leaves every ask Don's, as before R19 |
| `DELEGATE_QUIET_HOURS` | `2` | the delegate leaves an ask alone for this many hours after a comment from Don's own session on it ("in Don's session"): he may be working it |
| `DELEGATE_REPLAY_BUDGET_USD` | `100` | R19's replay (`scripts/delegate-replay.py run`): stop before the session that would take the replay's total (every run on disk) past this many dollars |
| `DELEGATE_MODEL` | `claude-opus-5-6` | the escalation delegate's model (R19), by exact id: the replay picked Opus 5.5 over Fable 5.2, and the pin moved to 5.6 on 2026-12-21 without a new replay (`docs/superpowers/specs/2026-11-25-escalation-delegate-pilot.md`) |
| `DELEGATE_PROVIDER` | `$TESTER_PROVIDER` | the delegate's provider |
| `DELEGATE_BUDGET_USD` | `2` | per-session `--max-budget-usd` for a delegate ruling (the replay's median was $0.16, p90 $0.26) |
| `DELEGATE_EFFORT` | `high` | the delegate's `--effort`, live and in the R19 replay |
| `DELEGATE_SLOTS` | `3` | R19: how many escalation-delegate sessions run at once. A pool of their own beside `LOOP_FREE_SLOTS`, so the delegate never waits for the loops' sessions or holds one up |
| `HARNEST_LOOP_LOG` | unset | set by the loop driver, not by hand: the log a delegate item's sessions write (`logs/delegate.log`) instead of the server's loop log, so the dashboard shows the delegate as a stream of its own |
| `DIGEST_DELEGATE_HOURS` | `24` | how far back `run-digest.sh`'s Delegate rulings section reads `logs/delegate.jsonl` |
| `LOOP_POLL_SECS` | `60` | R17 loop driver: how often it reads the board and runs its housekeeping when nothing wakes it (a session's end, a deploy's end, a rate limit); `logs/loop/state.json` is rewritten at least this often. While nothing runs and only your decisions are left, housekeeping backs off, doubling up to `SLEEP_MAX_SECS`; the board is still read every poll, so a hand-back starts within one |
| `LOOP_HEALTH_SECS` | `30` | R17 loop driver: how often it samples each server's `/api/health` for the card-busy figure in `state.json` |
| `DEPLOY_RETRY_SECS` | `300` | R17 loop driver: after a failed deploy, how long before it tries once more; a second failure parks the waiting verifies and answers with you (`environment`). From the first failure the server's gpu slot stays held (nothing verifies against a head that can't be told) until a deploy succeeds or, after the park, the server passes its preflight again |
| `DEPLOY_BUSY_SECS` | `7200` | R17 loop driver: how long a deploy waits for jobs on the server to end. The driver reads `/api/health` every 5 s and runs `deploy.sh` only once no job runs; the server's gpu slot stays held meanwhile. A busy server is never a failed deploy (harnest#501). Past the limit the waiting verifies and answers are parked with you, naming the job, and the slot is freed |
| `DEPLOY_VERIFY_SECS` | `90` | R17 loop driver: when `deploy.sh` restarts the server and then reports a failure, how long the server's health and head are read again (every 5 s) before it counts as one. If the server passes its preflight at the develop sha the deploy was for, the deploy counts as done (`deploy.sh`'s health loop can race a systemd restart). Not when `deploy.sh` said `not restarting` (a job was on the server): the old process is healthy and the checkout at develop, but it runs the old code (harnest#444), so the driver keeps the old head (`logs/.deploy-unrestarted<suffix>`) and waits for the job again. Not when it failed before the restart either (a package install, the UI build): that is a failed deploy, and the old head is kept the same way (harnest#502). `0` takes the failure as reported |
| `LOOP_PUSH_MAIN` | `0` in the driver; `scripts/loop.zsh` sets `1` when it starts from `AGENT_ROOT/harnest`, and `0` from any other checkout | R18: once a poll, the loop pushes its checkout's `main` to GitHub (`harness/sync.py`). It pushes exact shas and never moves the local `main`, so it takes no lock, and a failure is said once until it changes. That covers suite landings, curator applications and the nightly regression's commits. When GitHub is ahead, the checkout is left for your `git pull --ff-only` at the next restart. When they diverged, they are merged in a temporary worktree and the merge is pushed. Never a force push; a conflict or a refused push is an `[audit] WARNING`, and the commits stay local until the next try |
| `TESTER_TASK_GAP_SECS` | `5400` | R17 loop driver: least time between two standing-task sessions (the 14-day baseline mean, 5327 s, pooled, rounded up to 15 min); the task also needs lem's gpu slot free and nothing queued for lem |
| `MAX_SESSIONS` | `0` | R17 loop driver: stop starting sessions after this many, then exit once they end; `0` = unlimited (it replaces `MAX_CYCLES`) |
| `--servers` / `--only` / `--once` | every loop server / every queue / off | the R17 loop driver's flags: `--servers lem,mini-ai` picks servers; `--only <queue>[,<queue>]` limits the queues, `--once` runs each ready item once. With more than one server, `SOURCE_DIR`, `PLUGIN_TREE` and `LEAD_TREE` name lem's and the others take their clone suffix (`-mini-ai`), and `DW_URL` is ignored |
| `CASES_PER_SESSION` | 3 or 8 (the fleet: 8) | every regression driver; see [regression.md](regression.md) |
| `REGRESSION_CASES` | empty (every case) | every regression driver (`harness.drivers.regression`, the fleet, `run-regression.sh`): the case IDs to run, each with the cases its `setup:`/`cleanup:` lines tie it to; the level's prerequisite is not run, and an ID in none of the run's suite files is refused; see above |
| `TARGET_SKIP_CASES` | the server's `regression_skip_cases` | `harness.drivers.regression`: the case IDs never handed to a session, in place of the profile's list (`targets/dw/profile.toml`), on any server; set empty, none is held back. `run-regression.sh` reads it only on a server other than lem, with mini-ai's list as its default (empty counts as unset). The fleet reads the profile only |
| `FALLBACK_MODEL` | unset | `--fallback-model`; must be servable by the role's provider |
| `SESSION_RETRY_PAUSE_SECS` | `30` | a session that ends without a result is retried once; a rejected rate limit instead sleeps the driver until the reset, then runs the session once more |
| `SNAPSHOT_TTL_SECS` | `20` | how long one driver process tree reuses its board snapshot (four `gh issue list` calls) across queues and passes; dropped after every session and every label edit the driver makes, and never used for the re-check right before a session; `0` reads the board fresh every time (`run-release.sh` always does) |
| `RATE_LIMIT_FALLBACK_SECS` | `300` | how long a rejected rate limit sleeps when the event names no reset time (never zero, which would spin) |
| `CO_AUTHOR` / `CO_AUTHOR_EMAIL` | derived | override the commit trailer on suite edits |
| `SLEEP_SECS` / `MAX_CYCLES` | `120` / `0` | `run-loop.sh` only (the R17 driver has `LOOP_POLL_SECS` and `MAX_SESSIONS`): the pause after an idle cycle, and how many cycles to run; `0` = forever |
| `SLEEP_MAX_SECS` | `1800` | while only issues waiting on your decision are left, each idle sleep doubles up to this (the bash loop), or each housekeeping interval does (the R17 loop); both still read the board every `SLEEP_SECS` / `LOOP_POLL_SECS` and wake on a change |
| `DRAIN` | `0` | `1`: exit at the first cycle boundary where only deferred issues (`parked`, or parked by dw's freeze) are left; issues waiting on you keep it going, under the backoff, as does a feature this loop claimed while its stage is at another loop's tester. The standing task still runs |
| `REGRESSION_NIGHTLY_AT` | empty (off) | an hour, 0-23 (anything else refuses to start), given to each loop start that should have it (`REGRESSION_NIGHTLY_AT=2 scripts/loop.zsh restart`; `logs/loop.settings` does not remember it): once a day, at or after it, the loop runs, on each server it drives, the regression driver (`harness.drivers.regression` with agent users on, `run-regression.sh` at `AGENT_USERS=0`) under its own lock (log `logs/nightly-regression.log`; mini-ai's is `logs/nightly-regression.mini-ai.log`), so drift reaches the loop before a freeze. Held during a freeze. About $68 and 5.5 h at 0.5.0's suite size |
| `REGRESSION_NIGHTLY_LEVEL` | `all` | what the nightly run passes the driver: a level, optionally a suite file |
| `IMPLEMENTER_PROVIDER` / `TESTER_PROVIDER` / `REGRESSION_PROVIDER` | `$PROVIDER` | where each role's model is served |
| `IMPLEMENTER_EFFORT` / `TESTER_EFFORT` / `TRIAGE_EFFORT` / `REGRESSION_EFFORT` / `LEAD_EFFORT` | `$EFFORT` | per-role `--effort`; triage follows the tester's |
| `HARNESS_REPO` | `dkackman/harnest` | this repo: where suite requests and harness proposals are filed |
| `CURATOR_MODEL` / `CURATOR_PROVIDER` | the tester's | the curator's review sessions in the loop |
| `CURATOR_REVIEW_BUDGET_USD` | `3` | per curator review session |
| `REVIEWER_MODEL` / `REVIEWER_PROVIDER` | the tester's | the reviewer: `docs-review` fixes (README, non-guide docs) the tester can't observe, `ui-review` UI refactors, and the architecture review |
| `REVIEWER_BUDGET_USD` | `2` | per review session of any kind |
| `LEAD_STAGES_PER_CYCLE` | `1` | `run-loop.sh`: stage builds per cycle, one feature in build at a time. In the R17 driver an item builds one stage whatever the value, and `0` stops stage builds (`LOOP_CODE_SLOTS` says how many features build at once) |
| `LEAD_DESIGN_IN_LOOP` | `1` | `run-loop.sh`: run `lib/features-pass.sh` in a cycle when a design or decompose waits; `0` leaves them to a hand run. The R17 loop (`harness/drivers/loop.py`) honours it too: at `0` it offers no `lead:design` or `lead:decompose` item, which `run-features.sh` (lockless) still runs |
| `LEAD_TREE` | `~/src/dkackman/dw-agent-lead` (`-<target>` on another target) | `lib/features-pass.sh`: the lead's detached worktree at `origin/develop`; at `AGENT_USERS=all` under `AGENT_ROOT/clones`. The R17 driver keeps one per lead slot instead, `<LEAD_TREE>-s<N>` (`LOOP_LEAD_SLOTS`), of lem's `SOURCE_DIR` whichever server is driven; a hand run (`run-features.sh`) uses `<LEAD_TREE>-hand-s<N>`, so it never resets the live loop's |
| `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS` | `1800000` | how long a headless session waits for a background subagent before it is killed (Claude Code's default is 600 s) |

The standalone drivers have their own knobs:

| var | default | what |
|---|---|---|
| `CURATE_MODEL` / `CURATE_PROVIDER` / `CURATE_EFFORT` | `claude-opus-5-6` / `$PROVIDER` / `$EFFORT` | `run-curate.sh` audit sessions |
| `CURATE_BUDGET_USD` | `6` | per audit session |
| `CURATE_EVERY_DAYS` / `CURATE_FORCE` | `7` / `0` | how often a level is due; `1` audits even if it was curated recently |
| `CURATE_RUNS` | `3` | recent runs of a level in the audit's cost table |
| `COST_PER_CASE_USD` | `0.20` | `scripts/rank-cases.py`: a case run's estimated cost (`est_cost` = runs × this), the measured chunk median per case |
| `MIN_RUNS` / `MIN_SECS` | `4` / `300` | `rank-cases.py --candidates` (the audit's per-case evidence): a case listed has run at least this often, never failed, at a median of at least this many seconds |
| `CURATE_BUDGET_SMOKE` / `_COMPLETE` / `_MODEL_SPECIFIC` / `_SECURITY` | `65 16` / `60 20` / `60 12` / `70 22` | a level's target for one full run: minutes, then USD. `fleet --rotate` fills a slice of an over-budget level up to its minutes |
| `RETRO_MODEL` / `RETRO_PROVIDER` / `RETRO_EFFORT` / `RETRO_BUDGET_USD` | `claude-opus-5-6` / `$PROVIDER` / `$EFFORT` / `5` | `run-retro.sh` |
| `RETRO_OUTCOME_MIN_DAYS` / `RETRO_OUTCOME_DAYS` | `5` / `60` | `run-retro.sh`: an applied `retro:` proposal (closed as completed, no `retro-outcome:` comment yet) is put in front of the retro for a verdict once it has been closed at least this many days, and no longer after this many |
| `DIGEST_MODEL` / `DIGEST_PROVIDER` / `DIGEST_BUDGET_USD` | `claude-sonnet-5-6` / `$PROVIDER` / `1` | `run-digest.sh` |
| `DIGEST_CURATOR_DAYS` | `7` | how far back the digest lists the curator's rulings |
| `BENCH_BUDGET_USD` / `BENCH_JOBS` | `4` / `1` | `run-bench.sh`: per replayed session, and cases run in parallel |
| `TESTER_BENCH_RUNS` / `TESTER_BENCH_MAX_USD` | `3` / `100` | the tester replay bench (`python3 -m harness.drivers.tester_bench`, harnest#432): sessions per case, and a whole-run cap checked before each session against the label's rows |
| `TESTER_BENCH_WATCH_SECS` / `TESTER_BENCH_WATCH_FAILS` | `60` / `3` | the tester bench's watchdog: while a replay session runs, ssh to its server every WATCH_SECS; after WATCH_FAILS failures in a row the session is killed, the server's running and queued jobs are cancelled over HTTP, the row is `server_lost`, and the run stops (exit 4) and restores develop. It saves the run, not the machine: the deny list is what keeps a load like H3 from starting (harnest#438) |
| `TESTER_BENCH_RETIRE_AFTER` | `2` | the tester bench proposes retiring a case when every replay of it, in each of its last this-many bench runs, was undeployable, handed back or incomplete (harnest#438) |
| `TESTER_BENCH_GH_TIMEOUT_SECS` | `120` | `bench/tester_snapshot.py` (harnest#438): the seconds each `gh` or `git fetch` call of `propose`, `candidates` and `freeze` may take; a hang fails the call instead of holding `logs/.bench-weekly.pid` |
| `TESTER_BENCH_GOOD_MAX` / `TESTER_BENCH_GOOD_EVERY_DAYS` | `3` / `28` | `bench/tester_snapshot.py propose --good` (harnest#438): the most known-good cases one intake proposal adds, and the days between known-good proposals |
| `HARNEST_BENCH_DENY` | unset (set by the tester bench) | a tester bench replay session's deny list: a read-only copy of `bench/tester-deny.tsv` in the session's work dir, outside the harness copy it works in: `guard.py` refuses a `run_workflow` matching a pattern listed for the session's server (raw arguments and every path in them normalized) or a `save_workflow` of one, and any `rerun_job` there (harnest#438) |
| `TESTER_BENCH_JUDGE_MODEL` / `TESTER_BENCH_JUDGE_BUDGET_USD` | `claude-opus-5-6` / `1` | the tester bench's judge: does a replayed bounce name any defect the real one did; its reason and version (`judge`) go in the row |
| `BENCH_RUN_MAX_USD` | `0` (none); `40` under `scripts/bench-if-stale.sh` | `run-bench.sh`: stop starting cases once the run's label has recorded this much implementer cost. Needs `BENCH_JOBS=1` |
| `BENCH_LABEL` | `<provider>/<model>@<prompt commit>` | the label a run's results are grouped under in `--summary` |
| `BENCH_WORK` / `BENCH_RESCORE` | `$TMPDIR/harnest-bench` / `0` | where replays run, and at `AGENT_USERS=all` only your part of them (their clones are in `AGENT_ROOT/clones/bench`); `1` re-scores a kept session without a new one, `judge` re-judges only |
| `JUDGE_MODEL` / `JUDGE_PROVIDER` / `JUDGE_EFFORT` / `JUDGE_BUDGET_USD` | `claude-opus-5-6` / `anthropic` / `high` / `1` | the bench's judge |
| `JUDGE_TIMEOUT_SECS` / `JUDGE_TRIES` | `150` / `3` | bound on each judge try, and how many tries |
| `ADVISORY_PACKAGE` | `diffusers-workflow` | `scripts/file-advisory.sh`: the package a draft security advisory names |
| `DW_PORT` | `8765` | `scripts/testbed.sh stop`: the port whose listener it stops; read on the target host, so set it in that host's environment |
| `LOGS` | `logs/` at the harness root | `scripts/setup-mac-loop.sh` and `scripts/sync-fixtures.sh`: where they keep their state; the tests point it at a temp dir |
| `HARNEST_PROFILE` | `targets/<target>/profile.toml` | the Python drivers (`harness/profile.py`): a profile file to load instead of the target's |
| `HARNEST_ARCH_TOOLS` | `grimp networkx pylint pygount ruff` | `lib/arch_ratchet.py`: the tools the ratchet requires before it measures; the tests narrow it to a stdlib stand-in |

## Models and providers

Each role has its own model setting, because which roles may run a weak model is a design
decision:

- **Keep the tester on a strong model.** Its verdict gates everything else, and a weak
  verifier fails silently by approving fixes it can't really judge.
- **The implementer is safe to vary.** Its mistakes show up in its patches and get
  bounced. It does hold SSH and auto-mode shell access, so an unvetted model there is a
  different kind of risk.
- **The regression agent is the measured exception.** It executes written cases rather
  than judging fixes. On 2026-09-21, the same smoke run cost $17.85 on Sonnet against
  $32.64 on Opus, with no loss in what was filed.

`providers.sh` is the one table that maps a provider to the environment its `claude`
process needs:

| provider | what it is |
|---|---|
| `anthropic` | Native Claude models, as an alias (`opus`, `sonnet`, `haiku`, `fable`, `opus[1m]`) or a full id. Clears any ambient `ANTHROPIC_BASE_URL`/`ANTHROPIC_AUTH_TOKEN`/`ANTHROPIC_DEFAULT_*_MODEL`, so the label is true. Rejects non-Claude names. |
| `ollama` | A local or Ollama-cloud tag. Ollama serves the Anthropic Messages API at `/v1/messages`, so no proxy is needed. Requires `OLLAMA_CONTEXT_TOKENS`. Rejects Claude names. |
| `gateway` | Anything else speaking the Messages API (LiteLLM, claude-code-router, …). Requires `GW_BASE_URL`, and never falls back to an ambient one. |

Under a provider other than `anthropic`, name every role that runs, because a Claude alias
can't be served there. The delegate has a Claude default of its own, so keep it on `anthropic` or name
its model too. The loop's checkout remembers the provider and the models but not
`OLLAMA_CONTEXT_TOKENS`: give that on every start, and run `scripts/loop.zsh forget` when you go back:

```sh
PROVIDER=ollama OLLAMA_CONTEXT_TOKENS=65536 DELEGATE_PROVIDER=anthropic \
  IMPLEMENTER_MODEL=gemma4:31b-it-q4_K_M TESTER_MODEL=gemma4:31b-it-q4_K_M scripts/loop.zsh start
```

**Ollama settings.** For `ollama`, `providers.sh` sets what `ollama launch claude` would
set, without writing that command's global `~/.ollama/config.json`. On top of that it sets
two more:

- `CLAUDE_CODE_MAX_CONTEXT_TOKENS`, from `OLLAMA_CONTEXT_TOKENS`. Without it, Claude Code
  assumes a 200k window. The server's `OLLAMA_CONTEXT_LENGTH` (or `num_ctx`) must be at
  least this value, or the server silently truncates. 64k is Ollama's own recommendation.
- `ENABLE_TOOL_SEARCH=true`, because MCP tool search is off by default for base URLs that
  aren't Anthropic's, and this harness is almost entirely MCP calls.

The other provider settings are `OLLAMA_BASE_URL` (default `http://127.0.0.1:11434`),
`OLLAMA_TOKEN` (a dummy token, so no real key is sent), and `OLLAMA_STRICT_SUPPRESS` (for
models that reject thinking, caching or beta fields). For `gateway` they are `GW_TOKEN`
(without it, the ambient `ANTHROPIC_API_KEY` is sent) and `GW_CONTEXT_TOKENS`.

**Provenance.** Each prompt states the model and provider the session runs as. Agents
must name the exact model id in every comment they write, because a verification is only
worth what the model behind it was. Suite-edit commits carry a trailer with the resolved
id:
- `Claude (<id>) <noreply@anthropic.com>` for a Claude model;
- `<model> (via <provider>) <noreply@localhost>` for anything else.

"Model-specific" in the regression suite means the *video* model, not the LLM.

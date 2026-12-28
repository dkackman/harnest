# Running

Moved from `CLAUDE.md`. Sections named "below" in this text now live in sibling files: Running → `running.md`, Tests → `tests.md`, Permissions → `permissions.md`, Ticket protocol → `ticket-protocol.md`, the component list → `components.md`.

The rollback bash loop. It runs only at `AGENT_USERS=0`; the live loop is the next section's.

```sh
./run-loop.sh                          # forever; SOURCE_DIR defaults to ~/src/dkackman/dw-agent
MAX_CYCLES=3 SLEEP_SECS=60 ./run-loop.sh                # three cycles, then stop
DRAIN=1 ./run-loop.sh                  # work the board, exit once only deferred issues are left
TESTER_MODEL=opus IMPLEMENTER_MODEL=haiku ./run-loop.sh # per-role models (defaults claude-opus-5-6 / claude-sonnet-5-6)
PROVIDER=ollama IMPLEMENTER_MODEL=qwen2.5:32b TESTER_MODEL=qwen2.5:32b ./run-loop.sh   # non-Anthropic: name every role
IMPLEMENTER_BUDGET_USD=0 TESTER_TASK_EVERY=1 ./run-loop.sh   # no implementer cap; standing task every cycle
tail -f logs/loop.log                  # combined stream, prefixed [implementer:#145] / [tester:task] etc.
grep usage: logs/loop.log              # one line per session: turns, duration, cost, peak context
TESTER_EFFORT=high REGRESSION_EFFORT=high ./run-loop.sh   # per-role --effort (default medium)
./measure-base-ctx.sh lean --setting-sources project,local --tools "Bash,Read,Edit,Write,Glob,Grep,ToolSearch,Skill,TodoWrite"   # turn-1 context of a flag set
```

## The R17 loop driver (replaces `run-loop.sh`)

```sh
python3 -m harness.drivers.loop                       # one process, every server with `loop = true` (lem, mini-ai)
python3 -m harness.drivers.loop --servers lem         # lem only (the cutover: mini-ai joins when it has work)
python3 -m harness.drivers.loop --servers lem --once  # each ready item once, then exit: a check without risk
python3 -m harness.drivers.loop --only tester:verify,lead:design   # filter queues; ONLY_ISSUES filters issues
MAX_SESSIONS=5 python3 -m harness.drivers.loop        # stop dispatching after 5 sessions, exit once they end
DRAIN=1 python3 -m harness.drivers.loop               # exit once quiet and only deferred issues are left, on every server
touch logs/stop-after-cycle                           # lem: hold it, let its items, deploy and regression finish, release its lock
touch logs/stop-after-cycle.mini-ai                   # the same for mini-ai; the driver keeps running the others
kill -TERM <pid>                                      # everything: sessions are TERMed, KILLed past CHILD_DRIVER_KILL_SECS
tail -f logs/loop.log                                 # `[loop] start/end <label>`, `[loop:deploy]`, `[nightly]`, plus each item's stream
jq . logs/loop/state.json                             # slots, deploy state, board, totals, heartbeat
```

`scripts/loop.zsh` wraps the everyday moves: `start [driver args]` (detached, output to
`logs/loop.stdout`; refuses while a driver or a bash loop runs, and brings the dashboard up if
none is running), `stop` (graceful: the stop flags, then waits), `stop --now` (`kill -TERM`),
`restart` (`--stop-now` to TERM first), `status`, `log`, `dashboard` and `forget`. Knobs pass through: `DRAIN=1 scripts/loop.zsh start`.
From the loop's checkout, sessions of the consumer roles run as a separate macOS user by default:
an unset `AGENT_USERS` with none remembered means `consumer` there (R18; harnest#460, #453), `all`
adds the code roles, and `AGENT_USERS=0` says
the rollback outright. A working clone keeps `0`, and so does the driver run directly. `status` shows the running driver's value. The
Controls panel's start goes through the same script, so it gets the same default. The live
checkout remembers the last start's `AGENT_USERS`, slot counts (`LOOP_CODE_SLOTS`, `LOOP_LEAD_SLOTS`, `LOOP_FREE_SLOTS`), `DAY_BUDGET_USD` and role models, providers and efforts in `logs/loop.settings` and
reuses whichever a start leaves unset; set one empty to drop it, or `scripts/loop.zsh forget`
([agent-users.md](agent-users.md), step 12).
The rollout and rollback commands are in [agent-users.md](agent-users.md), step 12.
The dashboard's Controls panel (the Controls button in the header of both pages) runs the same `start`/`stop`, and starts or stops a regression
fleet run, for a browser on this Mac only ([watching.md](watching.md)).

One process runs both servers: it takes `.driver.lock` / `.driver.lock.mini-ai` (owner name
`run-loop`, so the bash drivers and `lem_loop_running` see it), keeps server-free sessions
(`LOOP_FREE_SLOTS`, 6 by default for the two servers), up to `DELEGATE_SLOTS` (3) escalation-delegate sessions in a pool of their own, and one GPU session per server going at once, and owns every deploy and the nightly
regression. Fixes, builds, close-outs, designs, decomposes, specs and reviews run from this Mac's pools
whichever server they belong to: the one that claims the issue, else the one its `backend:` names, else
the first driven. Unclaimed hand-off sessions, and every delegate and curator session, go to the first server. A stop flag is per server: its items finish, the server's lock is released, the flag is
consumed, shared work moves to the next server, and the driver exits when none is left. `DRAIN=1` exits when
nothing runs and every server's `drain_left` is `done`; `MAX_SESSIONS` stops dispatching and exits when quiet.
`TESTER_TASK_EVERY` and `MAX_CYCLES` are `run-loop.sh` only. Two brakes work the same in
both drivers: `DAY_BUDGET_USD` (no session starts once today's `logs/spend.tsv` total reaches
it; the loop waits for midnight, or exits under `DRAIN=1`) and the dry-round rule
(`TESTER_TASK_DRY_ROUNDS`: standing-task sessions that find nothing slow the task down). Dashboard: the loop card reads
`logs/loop/state.json` (per server: deployed head, deploy state, GPU and card busy, running sessions, each with an estimated `cost_so_far` from its raw stream (`harness/live_cost.py`, list prices; the session's own `usage:` line is what the totals count);
a heartbeat gone quiet shows stalled; a driver mid-stop shows stopping). R17 1b adds the code pool
(`LOOP_CODE_SLOTS`: its units in use, each waiting item and since when, the sessions), the lead pool
(`LOOP_LEAD_SLOTS`, default 2: design and decompose sessions, each in its own `<LEAD_TREE>-s<N>`, and what
waits for one), `landings` (per
code session: issue, refused pushes to `develop`, commits landed), `held` (an issue whose session stopped
after three refused pushes, kept from a new session until `origin/develop` moves), and, per server,
GPU-slot busy over a true 24 h from a coarse series (labelled by the span covered while under 24 h)
beside the spec's baseline (lem 16.6%, mini-ai 8.4%).

Raising the code pool: `LOOP_CODE_SLOTS=4 scripts/loop.zsh start`. It is Don's call, and a week at the
raised slots is judged against the spec's measures: lem GPU slot busy above 16.6%, median code-slot wait
under 10 min, refused pushes per landing under 0.5, no breakage on `develop`. The push guard is a
mistake fence, not a boundary (`docs/harness/permissions.md`; hard enforcement is R18). The rollback
bash loop sets `HARNEST_SERVER_FREE=0` itself (the old claim-and-backend rule in `lib/classify.jq`) and
is retired with `run-loop.sh` in plan 2. Stop the bash loop first on a
server; do not edit `run-loop.sh`/`providers.sh` while it runs. After a merge to a checkout run
`cd tools/ui-check && npm install --no-audit --no-fund` once (the tester's web-UI runner).

The measures are in `state.json`: `gpu.<server>.series_24h` (slot busy), `code.wait_median_secs`
(first offer to start of the code items started in the last 24 h; "waiting for a code slot" on the
card counts from first offer too, including items held back by the build cap or the busy rules),
and `landings` (refused pushes and commits per code session that pushed or was refused; a no-op
session such as a triage or a park records none). A refused push is counted from the session's
stream whether git refused it or the guard did (its non-fast-forward denial ends with git's
`! [rejected] ... -> develop (non-fast-forward)` line).

What else changed with parallel code sessions:
- **Rolling back to `run-loop.sh` is not quite the old loop.** It refuses any `AGENT_USERS` but `0`, so
  it runs every session as you, and needs a dw clone of yours per server
  ([agent-users.md](agent-users.md), section 16). It has no UI review: a handed-off `ui-review` ticket
  waits. The bash implementer's pushes of
  `develop` are now gated by the guard too; `run-loop.sh` sets no `HARNEST_DEVELOP_REMOTE`, so the
  gate falls back to `HARNEST_BASE_COMMIT`, and pytest moves from the hand-off label to the push.
  And the Python driver leaves `SOURCE_DIR` (`dw-agent`) on a detached HEAD at `origin/develop`
  (R13): `git checkout develop` there before a bash run that expects the branch.
- **A killed or stopped code session loses its uncommitted edits.** Its tree is force-removed
  when it ends; local commits (on its branch, in the shared repository) and pushed branches survive.
- **A `pip install` after a `pyproject.toml` change can briefly disturb running sessions.** Every
  code tree uses `SOURCE_DIR`'s venv; the driver's install into it (before a code launch) may
  break a test run that imports mid-install. Rerun the tests.

Stopping it: `kill -TERM`, `SIGINT` and `SIGHUP` are handled alike (items TERMed, then KILLed past
`CHILD_DRIVER_KILL_SECS`; a deploy in flight is waited for, lock held). Every item and every
deploy runs in a session of its own, so a Ctrl-C (or a closed terminal) reaches only the driver:
since the final-review fix wave that is as safe as `kill -TERM`, even mid-deploy. Never `kill -9`
the driver if you can help it: its items, which run in their own sessions, outlive it. After one,
run `pgrep -fl 'lib/run-item.sh|harness.passes'` (and `pgrep -fl 'claude -p'`) and `kill -TERM` what is left before
restarting (`sudo -n -u harnest-agent kill -TERM <pid>`, or `harnest-tester`, for a session running as an agent user), or the new driver's items run beside the orphans. Each server's last deploy output
is `logs/.deploy<sfx>.out` (`.deploy.out` for lem, `.deploy.mini-ai.out`).

`totals.closed` in `state.json` (the loop card's "closed", and its cost per close) counts the
issues this run saw open that have since closed as completed: the driver reads each left issue's
`stateReason` once (`gh issue view`, at most 20 a poll). Issues closed `not planned` or as
duplicates do not count; one that closed while the driver was down and never showed open to it
is not seen at all. The board history's `closed` line still counts every issue that left.

Which roles may run a weak model is a design decision, not a config detail: the tester's
independence is the whole point, and a weak tester degrades that silently by rubber-stamping, so
vary the implementer (its mistakes show up in its patches) and keep the tester on a strong model.
The regression agent is the measured exception: its work is executing written cases, not judging,
and a same-day smoke run on each (2026-09-21) cost $32.64 on Opus vs $17.85 on Sonnet with no loss
in what was filed (#310–#312, one of them a wrong literal the Opus run had committed an hour
earlier) — so it defaults to Sonnet (`claude-sonnet-5-6` since 2026-12-21). Each agent's prompt now states the model and provider it is running as,
and each role prompt requires the agent to name them in the comments it writes — a fresh session
is otherwise unidentifiable afterwards, and a verification is only worth what the model behind it
was. An alias (`opus`) moves when a new model ships, so the runtime note tells the agent to use
the exact id its system prompt states, `render_stream` logs a `model:` line per session from
the init event, and suite-commit trailers use that resolved id (`resolved_model`). Suite-edit
commits are attributed by trailer, honestly: a non-Anthropic model gets
`<model> (via <provider>)`, not a Claude name and an anthropic.com address.

`run-loop.sh` sleeps only when a cycle left the ticket board unchanged; if either agent's issue
activity changed it, the next cycle starts immediately. (Whether an agent also appended a
regression case in the same cycle isn't part of that check.) When an idle cycle has nothing
left but issues waiting on Don's decision, the sleep doubles each time, from `SLEEP_SECS` up
to `SLEEP_MAX_SECS`, and the loop looks at the board every `SLEEP_SECS` meanwhile, so a
hand-back starts the next cycle at once (`drain_left`, `idle_wait`). The R17 loop does the
same: only its housekeeping interval backs off, and it reads the board every
`LOOP_POLL_SECS`, so a hand-back starts within a poll. A deferred issue
(`parked`, or parked by dw's stabilization freeze; `lib/classify.jq` starts its `don`
reason with "deferred") doesn't count as waiting on him.

`DRAIN=1 ./run-loop.sh` works the board and exits at the first cycle boundary where nothing
is left for this loop but deferred issues and unclaimed ones waiting on another (`wait`).
Issues with Don keep a drain going, under the backoff, and so does a `wait` on an issue this
loop claimed (`target:<loop>` on it or its parent): a feature whose stage went to lem's tester
comes back here for its close-out, and no other loop runs that. The tester's standing task still runs on its
cadence. A drain doesn't wait on an unclaimed design or review that another loop's shared
passes will run, or on curator escalations parked with Don on this repo.

A loop and a regression run, the bash or the Python driver of either, never drive one server at once: both take `logs/.driver.lock`
(`acquire_driver_lock`, a `mkdir` lock; a stale one is taken over) and wait for the other,
because a deploy restarts the server under a regression run. The lock is per
server target (harnest#15; `target_row`, `resolve_target` and friends in `providers.sh`).
Every target is an ssh host running dw from `~/diffusers-workflow`, deployed with dw's own
`scripts/deploy.sh`; `scripts/testbed.sh <target> status|update|start|stop|logs` runs one by
hand. The Python loop drives lem and mini-ai from one process. With `DW_TARGET=mini-ai`,
`python3 -m harness.drivers.regression` (and, at `AGENT_USERS=0`, `run-loop.sh` and
`run-regression.sh`) runs against the MPS test bed on host `mini-ai` under `.driver.lock.mini-ai`,
alongside a loop on lem.
- **Per-target state.** Logs and state files carry a `.mini-ai` suffix (`loop.mini-ai.log`,
  `progress.mini-ai.tsv`, …), and the clones here a `-mini-ai` one (`dw-agent-mini-ai`,
  `dw-agent-plugin-mini-ai`), so two loops never share a tree. They are under `~/src/dkackman`, or at
  `AGENT_USERS=all` under `AGENT_ROOT/clones`, `harnest-agent`'s, with your bare mirrors of them in
  `AGENT_ROOT/mirror`; a release works in a clone of its own, `AGENT_ROOT/tools/dw-agent`. The lead's trees are one pool
  for every server under the R17 driver (`<LEAD_TREE>-s<N>` of lem's `SOURCE_DIR`,
  `LOOP_LEAD_SLOTS`); `dw-agent-lead-mini-ai` is the rollback bash loop's only.
  `dw-agent-mini-ai` is no longer a code base: every code item, whichever server verifies it,
  gets a worktree of lem's `SOURCE_DIR` (`<SOURCE_DIR>-code-<slot>`), and the driver follows
  develop and maintains the ratchet's venv there alone. mini-ai's clone is what its plugin
  tree and its develop and deploy-change reads are made from.
- **Which loop works which issue:** two label families, read by `lib/classify.jq` with
  the snapshot's `target`.
  - `backend:shared|cuda|mps` says what the bug is about.
  - `target:lem|mini-ai` is the claim `claim_issue` adds before triage. A loop never
    claims over another's, and one that reads back both labels removes its own.
  - The legacy rule: an unclaimed issue past the implementer is lem's.
  - A session hands an issue to lem by swapping `target:mini-ai` for `target:lem`.
- **Features are claimed whole.** The spec session's `claim_issue` puts `target:<loop>` on
  the feature parent; a build claims parent and stage; a stage with no claim of its own reads
  its parent's (`lib/classify.jq`). A stage's own claim wins: Don sends one stage to another
  loop by labeling it `target:<loop>`, and that loop builds and verifies it (its
  `verified-on:<server>` counts) without claiming the parent, whose loop still runs the
  close-out. Use it only for a stage that loop's server can run (no H3 on the Mac).
  Unclaimed spec/build/close-out is claimable by any
  loop whose server the backend allows. The Python driver builds one feature fewer at once than
  it has code slots, from 1 to 3 (`harness/scheduler.py`). In the bash loop `LEAD_STAGES_PER_CYCLE` is per loop, so each loop
  can have one feature in build.
- **What stays on lem.** The tester's standing task. The Python driver runs design, decompose and the
  reviews in any slot (it sets `SHARED_PASSES=1` for them), and the curator and the delegate on its first
  server's board. Two bash loops share them instead: the server-free passes (features, reviewer, curator) run on the Mac
  only while lem's loop isn't running (`lem_loop_running`, `SHARED_PASSES`), except the
  design, decompose or docs/architecture review of an issue a loop has claimed: that runs in
  the claiming loop (`claimed_here`), so the Mac's hand-offs don't sit behind a long lem lead
  session, and Don sends a design to the Mac by labeling the issue `target:mini-ai`.
  A lead session (`harness/passes/lead.py`; `lib/features-pass.sh` in the bash loop) re-checks just
  before it starts, not once per run: it skips an issue
  that is no longer ready, an unclaimed one that is lem's loop's to run, and
  one whose `logs/.lead-session.<n>` lock is held by a live run, so a hand run (`run-features.sh`) and
  the loop never design one feature twice.
- **Prompts.** The Mac implementer, tester and regression agent each get
  `agents/<role>/target.md` appended to the system prompt (`target_note`).
- **Guard** (`HARNEST_TARGET`, `HARNEST_ROLE`):
  - for the Mac implementer, ssh only to its own test bed (`HARNEST_TARGET_HOST`), no
    scp/rsync;
  - for every role on every target, lem included (R17), no `deploy.sh` and no
    `scripts/testbed.sh update|start|restart|stop` (the driver deploys between sessions: the
    session's own MCP connection holds the old server open);
  - no suite edit from a Mac regression run, though the Mac tester may add a case for a
    shared fix;
  - no write to lem's perf history;
  - a new Mac issue carries exactly one `backend:mps|shared` and no `target:`;
  - no comment on a `target:lem` issue;
  - a Mac verification adds `verified-on:mps`.
- **Regression runs.** A Mac run commits only `regression-perf/mini-ai/` and `regression-results/mini-ai/`
  (`regression-perf/local/` is the earlier local server's history, other hardware).
- **Preflight.** `target_preflight` refuses a server whose `/api/health` hostname isn't
  the target's host, so a tunnel to lem can't pass as the test bed.
- **Setup and fixtures.** [second-server.md](second-server.md) sets up a box. Its clone here is made by
  `scripts/agent-root-setup.sh --code-agent` at `AGENT_USERS=all`, and by `scripts/setup-mac-loop.sh` at `0` or `consumer`. `scripts/sync-fixtures.sh` copies lem's `qa-cast` media, via a stage here.

`run-release.sh` refuses any target but lem, and its regression gate counts every
regression filed during it, `backend:mps` included. `run-features.sh` (the loop driver
with `--only lead:design,lead:decompose`, R17 1b: no server lock, no deploy, housekeeping or
stop flag, its own `logs/loop/state.features.json` and lead trees `<LEAD_TREE>-hand-s<N>`, so it runs
beside a live loop; `scripts/loop.zsh` doesn't count it as the loop)
and `run-curate.sh` make only read-only MCP calls (or none) and take no lock. Each driver keeps its own
`logs/.last-session.<driver>` for the rate-limit and died-session checks.

After every per-issue session (and on each triaged issue after triage) `audit_issue` checks
the invariants the prompts state — an open issue has exactly one `owner:*` label; only the
tester (or the docs reviewer) closes as `completed` — and `commit_suite_changes` flags a suite commit that removed
lines (cases and `regression-perf/` readings are add-only unless a human approved it; a
curator review whose request closed as `completed`, or was left open with `owner:don` (applied in
part, the rest escalated), commits as `curator: applied`, which is
logged, not warned; any other ruling that changed a suite still warns). Both log
`[audit] WARNING` to `loop.log` and repair nothing: `grep '\[audit\]' logs/loop.log` after a
model change is how drift from the prompts shows up.

The tester's directory has no MCP config, so the driver (`harness/passes/tester.py`, or `run-loop.sh`) hands it the `dw` server via
`--mcp-config` + `--strict-mcp-config` (it sees *only* `dw`) and loads the `dw` plugin via
`--plugin-dir` from `PLUGIN_TREE` (default `~/src/dkackman/dw-agent-plugin`): a detached
worktree of `SOURCE_DIR` that `refresh_plugin_tree` resets to `origin/develop` — the commit lem
deploys — at startup and before every tester session on a GPU (the bash loop, every tester pass). With
`AGENT_USERS` on it loads an export of the same commit instead, `AGENT_ROOT/plugins/<server>`
(`harness/plugin_export.py`, no `.git`), since `harnest-tester` reads no dw clone. Without `--plugin-dir` it would use the
frozen copy in `~/.claude/plugins/cache` and never see skill fixes; loading from `SOURCE_DIR`'s
own working tree (the old way) meant loading whatever branch was checked out there, which on
2026-09-22 was Don's in-progress feature branch. The regression drivers use the same tree or export. The implementer gets the same
`--mcp-config` + `--strict-mcp-config` pair (not `--plugin-dir`; it works from the source tree).
Its checkout already has `dw` at local scope in `~/.claude.json`, so the flags change nothing
about `dw` — they exist to drop the account-level claude.ai connectors (Gmail, Drive, Calendar)
that every unrestricted session inherits, which an unattended agent must not hold. The same
paragraph of flags now also drops user-level settings entirely (`ISOLATION_FLAGS`) — the
implementer's own `--append-system-prompt-file` role prompt and `--settings` file are what
it runs on. Both roles see MCP tools as deferred names (schemas load on first use), so the
`dw` surface costs each session well under 2k tokens at connect; per-call result size is the
real budget (see issue #101).

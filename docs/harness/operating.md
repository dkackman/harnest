# Operating the loop

The commands you run day to day, how an issue moves, what a run needs, and the schedules. Knobs are in [knobs.md](knobs.md); the agent-facing detail of the drivers is in [running.md](running.md).

## Where the loop runs

Since R18 (2026-12-14) the loop, its `logs/`, the dashboard and the launchd schedules run from
`/Users/Shared/harnest/harnest` (`AGENT_ROOT/harnest`), which the agent users can read. Your
`~/src/dkackman/harnest` is your working clone: edit, commit and push there, and run the commands
below in the loop's checkout.

After you push `main`, bring the loop's checkout up to date between runs. Every item runs
the code and prompts in it, so never pull while the loop runs:

```sh
cd /Users/Shared/harnest/harnest
scripts/loop.zsh stop
git pull --ff-only
scripts/loop.zsh start
```

What lands in the loop's checkout reaches GitHub on its own: suite cases, curator applications
and the nightly regression's commits. Once a poll the loop pushes its `main` (`harness/sync.py`,
`LOOP_PUSH_MAIN`, which `scripts/loop.zsh` turns on in this checkout only). When you have pushed code since, it merges the two outside its checkout and
pushes the merge. So `git pull --ff-only` here always fast-forwards. Never pull by plain
`git pull`, which would make a merge commit of its own. A merge that conflicts or a refused push
is an `[audit] WARNING` in `scripts/loop.zsh log`, and the commits stay local until the next try.

If `tools/ui-check/package.json` changed, run `npm install --no-audit --no-fund` in
`tools/ui-check` too. If a schedule changed, run `scripts/install-schedules.sh --load`. If
`scripts/agent-exec` or `scripts/gh-route` changed, run `scripts/agent-root-setup.sh` before the
start (with `--code-agent` once the code roles have their own clones, agent-users.md section 14): the
sessions use the copies it installs in `AGENT_ROOT/bin`. `loop.zsh` leaves a
running dashboard alone, so if the dashboard changed, `pkill -f dashboard/serve.py` before the
start. How the
loop moved there, and the agent users: [agent-users.md](agent-users.md).

## Common commands

```sh
# The loop: one Python driver runs lem and mini-ai
# From the loop's checkout an unset AGENT_USERS means the last start's (logs/loop.settings),
# else consumer (harnest#460, #453); AGENT_USERS=0 is the rollback, said outright
scripts/loop.zsh start                    # detached; also brings up the dashboard
scripts/loop.zsh start --servers lem      # one server only
DRAIN=1 scripts/loop.zsh start            # exit once only deferred issues are left
scripts/loop.zsh status                   # pid, servers, running sessions, today's spend
scripts/loop.zsh log                      # follow logs/loop.log
scripts/loop.zsh stop                     # graceful: running sessions finish  (stop --now: kill -TERM)
scripts/loop.zsh restart
touch logs/stop-after-cycle.mini-ai       # stop one server, keep the others (logs/stop-after-cycle for lem)
scripts/loop.zsh dashboard                # print the dashboard address

# Your queue
./run-digest.sh                           # everything waiting on you, with the commands to act on it
./scripts/file-advisory.sh --list         # private security findings

# Regression (run-regression.sh takes the same levels, but only at AGENT_USERS=0, which is what unset means to it)
python3 -m harness.drivers.regression [smoke|complete|model-specific|security|preflight|all]
DW_TARGET=mini-ai python3 -m harness.drivers.regression smoke
python3 -m harness.drivers.fleet --plan all   # where each case would run, across servers
python3 -m harness.drivers.fleet all          # run it (REGRESSION_CASES=... to pick cases)
python3 -m harness.drivers.fleet --rotate all # an over-budget level runs the slice that fits, least recently run first
scripts/fleet-resume.sh                       # re-run the cases the last fleet run left unanswered

# Servers
scripts/testbed.sh <lem|mini-ai> status|update|restart|logs

# Occasional
AGENT_USERS=all ./run-features.sh         # lead design/decompose by hand (the loop runs these); give the loop's value, unset runs it as you
./run-curate.sh / ./run-retro.sh          # suite curation audit / harness retro
./run-release.sh <version> freeze|check|review|notes|gates|cut
./run-bench.sh                            # implementer replay benchmark (offline)

tests/run.sh                              # the harness test suite: before committing a driver change
TEST_JOBS=1 tests/run.sh                  # the same, one file at a time with live output (default: 4 at once)
```

## Running it

One Python process runs both servers and several sessions at once (a verify on lem's GPU beside a
design, a spec and a curator run). `scripts/loop.zsh` (above) starts it detached. Run directly, as
here, it reads no remembered settings: `AGENT_USERS` unset is `0`, so in the loop's checkout put the
loop's value first (`AGENT_USERS=... python3 -m ...`; `scripts/loop.zsh status` shows it):

```sh
python3 -m harness.drivers.loop                        # lem and mini-ai (every server with `loop = true`)
python3 -m harness.drivers.loop --servers lem          # lem only
python3 -m harness.drivers.loop --servers lem --once   # run what is ready once, then exit
MAX_SESSIONS=5 DRAIN=1 python3 -m harness.drivers.loop # stop after 5 sessions; or exit once only deferred issues are left
touch logs/stop-after-cycle  logs/stop-after-cycle.mini-ai   # stop one server (lem / mini-ai): its items finish, its lock is released
kill -TERM <pid>                                       # stop everything (sessions are killed within the bounds below)
jq . logs/loop/state.json                              # what the dashboard's loop card reads
ONLY_ISSUES=227 python3 -m harness.drivers.loop        # work only #227 (comma-separate for more)
tail -f logs/loop.log                                  # watch from another terminal
```

Every pass runs in Python (`harness/passes/`). Code sessions (fix, build, close-out) run
`harness/passes/code.py` from one pool of
`LOOP_CODE_SLOTS` on this Mac, each in its own worktree of lem's `SOURCE_DIR`
(`<SOURCE_DIR>-code-<slot>`, at `origin/develop`, removed when the item ends), and land by a
gated push to `develop` (`docs/harness/permissions.md`). Code and analysis sessions are
server-free: a claim says only where an issue is deployed and verified.
`LOOP_CODE_SLOTS=4 scripts/loop.zsh start` raises the pool; unset it is one per driven server,
as before. Design and decompose sessions share a lead pool of `LOOP_LEAD_SLOTS` (default 2)
for every server, each reading its slot's own `<LEAD_TREE>-s<N>`, reset to `origin/develop`
before it starts. `state.json` and the dashboard's loop card show each server's GPU work alone, and on this Mac the code, lead, review and delegate pools (the lanes run in parallel; none waits on a GPU), how long each item
waited, landings with their refused pushes, held issues, and 24 h GPU-slot and pool use
beside the baseline.

The role knobs are in [knobs.md](knobs.md). Tester and curator sessions edit the suites in their own worktree
under `<parent of this checkout>/.harnest-worktrees/<this directory's name>/`, so none waits on another.

The driver stops a server once its running sessions end with `touch logs/stop-after-cycle`, or
everything immediately with `kill -TERM <pid>`, which also stops a nightly regression run (the loop
waits `SESSION_KILL_SECS`, default 10, for its `claude -p` to act on the TERM, and
`CHILD_DRIVER_KILL_SECS`, default 30, for a nested driver to tear its session down; past
either bound it KILLs what's left).

**Preconditions:**
- `claude`, `gh` and `jq` on `PATH`, with `gh` authenticated as `TICKET_OWNER`.
- Passwordless ssh to each server the loop drives (`ssh don@lem`, `ssh don@mini-ai`).
- Each server's MCP token in `.env` at the root of the checkout the loop runs from
  (`cp .env.example .env`).
- The agent users and `AGENT_ROOT` ([agent-users.md](agent-users.md)), unless you run at `AGENT_USERS=0`.
- The agents' own clones, one per server. At `AGENT_USERS=all` `scripts/agent-root-setup.sh --code-agent`
  makes them under `AGENT_ROOT/clones`, with your mirrors in `AGENT_ROOT/mirror`; leave `SOURCE_DIR`
  unset there, since the driver refuses it. At `0` or `consumer` they are yours: run `git clone -b develop
  https://github.com/dkackman/diffusers-workflow.git ~/src/dkackman/dw-agent`, then
  `bash ./install.sh` inside it, and `scripts/setup-mac-loop.sh` for mini-ai's
  (`dw-agent-mini-ai`). This is not your working checkout.
- For the tester's web-UI cases: `cd tools/ui-check && npm install --no-audit --no-fund`
  (`playwright-core`, pinned; see docs/harness/components.md, `ui-check`).
- On `lem`: the dw repo's `scripts/deploy.sh`, with the server running under the
  `dw-serve` systemd user unit. The script falls back to a `screen` session if the unit
  isn't installed.

**Schedules.** `scripts/install-schedules.sh` writes four launchd agents to
`~/Library/LaunchAgents`: `com.harnest.retro.plist` runs `./run-retro.sh` every Monday at
06:00, `com.harnest.digest.plist` runs `./run-digest.sh` daily at 07:00, and
`com.harnest.curate.plist` runs `./run-curate.sh` every Sunday at 06:00 (the suite audit: it
takes the levels that are due, and skips one whose last audit still waits on you). All `cd`
to this checkout, append to `logs/schedule-<name>.log`, and skip when `logs/.driver.lock` is
absent, since with no loop running there is nothing new to retro or digest and no curator
session to rule on an audit. The fourth, `com.harnest.bench.plist`, runs
`scripts/bench-if-stale.sh` every Saturday at 03:00 (roadmap R21, trigger 2) and needs no loop:
it runs `./run-bench.sh` only when `harness.bench_status` says the implementer's bench no longer
measures the prompt and model that run now, pinned to `HEAD` and the loop's model, labelled
`weekly/<model>@<commit>`, under `BENCH_RUN_MAX_USD` (40; a full run measured about $20). A
current week starts no session. Either way it first files proposed tester bench cases for you to
approve (`bench/tester_snapshot.py propose`).

`scripts/install-schedules.sh --load` loads them into launchd as well; `--uninstall` (with `--load`, also unloads) removes them.
Without `--load` the script only writes or removes files. The agents run with the `PATH` the
installing shell had, frozen into the plist: a `gh` or `jq` installed somewhere new later
isn't found until you re-run the script.

The nightly regression is not a launchd job: the loop runs it, and it is off by default.
`REGRESSION_NIGHTLY_AT=2 scripts/loop.zsh start` turns it on: once a day, at or after that hour
(0-23), each server the loop drives finishes its GPU session and runs `REGRESSION_NIGHTLY_LEVEL`
(default `all`). A release freeze or a spent `DAY_BUDGET_USD` holds it. `logs/loop.settings` does
not remember it, so a start or restart without it turns it off again.

From the loop's checkout the retro, the audit and the digest run as the loop's sessions do (R18):
with no `AGENT_USERS` of their own they take the loop's (`logs/loop/state.json`, then
`logs/loop.settings`; `consumer` when neither has one), and their log says which. At `all` the retro and the audit
run as `harnest-agent`; the digest's summary runs as `harnest-tester` at `consumer` and `all`. The
scripts themselves stay yours. The weekly bench, `run-release.sh`, `scripts/delegate-replay.py`, and a regression
or fleet run, by hand or from Controls, follow it too. To put one run back as you, say
`AGENT_USERS=0 ./run-retro.sh`.

## How an issue moves

The driver has no numbered cycle: each step below is a queue, and it starts whatever is ready as a
slot frees, on both servers at once.

```
┌─────────────┐   GitHub Issues     ┌─────────────┐
│ implementer │ ──────────────────▶ │   tester    │
│ lead builds │ ◀────────────────── │ docs review │
│ source repo │                     │ MCP only    │
│ ssh lem     │                     │ qa-* spaces │
└──────┬──────┘                     └──────┬──────┘
       │ driver deploys develop            │ tools/skills
       ▼                                   ▼
┌───────────────────── dw MCP server on lem ─────────────────────┐
└────────────────────────────────────────────────────────────────┘
```

Every session is a fresh `claude -p`, one per issue, never one per role.

1. **Park outside filings.** An issue filed by any login other than `TICKET_OWNER` is
   parked for Don (`owner:don` + `status:needs-approval`). The repo is public, and nothing
   a stranger files is worked unattended.
2. **Claim.** An implementer's issue is claimed for a server with a
   `target:` label before its session, so its fix is deployed and verified in one place. An issue
   that is stranded (no queue will pick it up as labeled) gets a triage session instead. It relabels
   the issue when the issue's own record settles where it belongs, and otherwise parks it with
   Don, with an `unstrand:` comment either way.
3. **One implementer session per issue.** The session reproduces the bug,
   fixes it on a branch in a worktree of its own, merges to `develop` and pushes, through the
   guard's gate. It never deploys: the guard refuses that to
   every role. It ends by handing the issue to the tester with a
   comment saying what changed. An issue whose fix would add engine or validation surface that a
   narrow verify can't cover goes to Don instead.
4. **The feature lead.** Design and decompose sessions run in the lead pool, each in its own tree.
   Stage builds run in the code pool like a fix, each handed to the tester the same way, and
   finished features are closed out.
5. **Deploy.** Between GPU sessions the driver deploys `develop` to a server whose waiting
   verifies need it, one deploy for a batch of fixes, and resets the tester's plugin tree to the
   same commit.
6. **One tester session per issue it holds.** The session kind depends on the issue:
   - *verify* reruns a handed-off fix or stage's repro and one or two nearby cases over
     MCP, then closes the issue as `verified` or sends it back with what's still wrong.
   - *spec* writes a stage's cases from its approved plan before any code exists.
   - *answer* replies to an implementer's `status:needs-info` question.
   - *handoff* applies an edit to this repo the implementer asked for.

   When lem has nothing to verify, and at least `TESTER_TASK_GAP_SECS` after the last one, a
   *task* session moves forward a throwaway
   series in `qa-` workspaces ([`agents/tester/standing-task.md`](../../agents/tester/standing-task.md))
   and files anything it hits. A pending `wontfix`/`duplicate`
   closure gets its own short session, so the tester can accept it or reopen it once.
7. **Docs review.** The docs reviewer closes or bounces each `docs-review` fix, including
   one the tester rerouted. (A hand-off that changed `dw/` or `dw_mcp/` gets the
   same reviewer's architecture review, against dw's `docs/ARCHITECTURE.md`, before step 6. A `ui-review` ticket gets
   its UI review there too.)
8. **Suite upkeep.** Each tester session edits the suites in a worktree of its own, and the driver lands its cases on `main`.
   The curator rules on pending requests to change a case.
9. **The dashboard** shows the board, the running sessions and what waits on Don, from
   `logs/loop/state.json`. `scripts/loop.zsh stop` makes the driver finish what runs and exit.

A few things the driver does so the sessions don't have to:

- **Prompt contents.** It puts the issue's title, labels, body and latest comments in each
  prompt, along with the commit `lem` is running. Comments by any login other than
  `TICKET_OWNER` are withheld.
- **Label check.** It checks an issue's labels just before starting its session, so an
  issue already handed off as part of a batch is skipped.
- **Keeping a server on `develop`.** A verify runs only once its server holds the fix; the driver
  deploys `develop` first when it doesn't.
- **Bounce escalation.** After `IMPLEMENTER_ESCALATE_AFTER` bounces (default 2), an
  issue's next implementer session runs on the tester's model. After
  `IMPLEMENTER_PARK_AFTER` bounces (default 4), the driver parks the issue with Don
  instead, because the two roles aren't agreeing on what "fixed" means.

Nothing survives between sessions except what's written down: the issues, the suite files,
and the tester's `qa-bible.md`. `qa-bible.md` is a snapshot capped at about 12 KB (cast,
assets, episode ledger, house rules, next step), not a journal. The role prompts tell each
agent to leave a trail another session can resume from: a pushed branch plus a progress
comment. A session cut off by its spend cap is then picked up where it stopped.

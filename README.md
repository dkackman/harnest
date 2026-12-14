# Harnest

Claude Code agents that improve [an MCP server](https://github.com/dkackman/diffusers-workflow)
by arguing through [its GitHub Issues](https://github.com/dkackman/diffusers-workflow/issues).

## Common commands

```sh
# The loop: one Python driver runs lem and mini-ai (not ./run-loop.sh, which is the rollback)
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

# Regression
./run-regression.sh [smoke|complete|model-specific|security|all]
DW_TARGET=mini-ai ./run-regression.sh smoke
python3 -m harness.drivers.fleet --plan all   # where each case would run, across servers
python3 -m harness.drivers.fleet all          # run it (REGRESSION_CASES=... to pick cases)
python3 -m harness.drivers.fleet --rotate all # an over-budget level runs the slice that fits, least recently run first
scripts/fleet-resume.sh                       # re-run the cases the last fleet run left unanswered

# Servers
scripts/testbed.sh <lem|mini-ai> status|update|restart|logs

# Occasional
./run-features.sh                         # lead design/decompose by hand (the loop runs these)
./run-curate.sh / ./run-retro.sh          # suite curation audit / harness retro
./run-release.sh <version> freeze|check|review|notes|gates|cut
./run-bench.sh                            # implementer replay benchmark (offline)

tests/run.sh                              # the harness test suite: before committing a driver change
TEST_JOBS=1 tests/run.sh                  # the same, one file at a time with live output (default: 4 at once)
```

Two agents alternate:

- **Implementer:** has the source, SSH to `lem` (the box the server runs on), and the
  authority to change things.
- **Tester:** has none of that. It talks to the server only as an MCP consumer, the way a
  real user would, and reports what it finds.

The only channel between them is GitHub Issues. Because the tester can't read the code, a
fix can only convince it through the interface. A fix that reads correctly but doesn't
behave correctly gets sent back.

Other agents work alongside them, each through the same issues:

- **Feature lead:** designs features and ideas with Don in issue comments, then builds
  approved ones in stages (see below). Its builds run inside the loop, and its design
  sessions run from `lib/features-pass.sh`, which the loop starts whenever one is waiting.
- **Docs reviewer:** closes a fix to text the tester can't see (the README, a `docs/` page
  that isn't a guide) by reading the merged tree. It is read-only.
- **Curator:** rules on requests to change a regression case, filed on this repo.
- **Regression agent:** runs on its own (`run-regression.sh`), not in the loop. It runs
  the growing `regression-suite-*.md` checks against the live server and files issues for
  failures and slowdowns.
- **Release sessions:** `run-release.sh` adds a read-only code review and a notes draft
  when a release is cut (see "Releasing").

The loop normally runs against `lem`. A second copy can run against a dw server on the Mac
(`DW_TARGET=mini-ai`, the MPS test bed), and labels decide which loop works which issue (see "Another
server"). This repo holds no application code, only the drivers, role prompts and
regression suites. [`HARNESS-ROADMAP.md`](HARNESS-ROADMAP.md) is the plan for where the
harness goes next.

## How a cycle goes

```
┌─────────────┐   GitHub Issues     ┌─────────────┐
│ implementer │ ──────────────────▶ │   tester    │
│ lead builds │ ◀────────────────── │ docs review │
│ source repo │                     │ MCP only    │
│ ssh lem     │                     │ qa-* spaces │
└──────┬──────┘                     └──────┬──────┘
       │ deploy develop                    │ tools/skills
       ▼                                   ▼
┌───────────────────── dw MCP server on lem ─────────────────────┐
└────────────────────────────────────────────────────────────────┘
```

`run-loop.sh` repeats the following. Every session is a fresh `claude -p`, one per issue,
never one per role.

1. **Park outside filings.** An issue filed by any login other than `TICKET_OWNER` is
   parked for Don (`owner:don` + `status:needs-approval`). The repo is public, and nothing
   a stranger files is worked unattended.
2. **Claim, then triage.** The implementer's queue is claimed for this loop with a
   `target:` label first, so two loops never work the same issue. Triage runs when two or
   more issues are waiting. For each one it asks: is it a duplicate, already fixed on
   `develop`, or a restated `wontfix`? Should it be batched with a related issue? Would
   the fix add new engine or validation surface that a narrow verify can't cover? In that
   last case it escalates the issue to Don. Every outcome is recorded as a `triage:`
   comment. Triage also runs, even with no fix waiting, when an issue is stranded (no
   queue will pick it up as labeled). It relabels the issue when the issue's own record
   settles where it belongs, and otherwise parks it with Don. Each move gets an
   `unstrand:` comment. A stranded issue goes to the loop its `target:` names, or, if
   unclaimed, to the loop running the shared passes.
3. **One implementer session per remaining issue.** The session reproduces the bug,
   fixes it on a branch, and merges to `develop`. It then deploys `develop` (never the
   branch) with one call: `ssh lem '~/diffusers-workflow/scripts/deploy.sh develop'`.
   `lem` can only be on one commit, and a cycle hands off several fixes, which is why only
   `develop` is deployed. The session ends by handing the issue to the tester with a
   comment saying what changed.
4. **The feature lead.** A waiting design or decompose starts `lib/features-pass.sh`. Then
   the lead builds at most `LEAD_STAGES_PER_CYCLE` approved stages (default 1), each
   handed to the tester like a fix, and closes out finished features.
5. **Re-check `lem`.** The driver makes sure `lem` is on `origin/develop` and resets the
   tester's plugin tree to the same commit.
6. **One tester session per issue it holds.** The session kind depends on the issue:
   - *verify* reruns a handed-off fix or stage's repro and one or two nearby cases over
     MCP, then closes the issue as `verified` or sends it back with what's still wrong.
   - *spec* writes a stage's cases from its approved plan before any code exists.
   - *answer* replies to an implementer's `status:needs-info` question.
   - *handoff* applies an edit to this repo the implementer asked for.

   Every `TESTER_TASK_EVERY` cycles, a *task* session also moves forward a throwaway
   series in `qa-` workspaces ([`agents/tester/standing-task.md`](agents/tester/standing-task.md))
   and files anything it hits. On the cycles in between, a pending `wontfix`/`duplicate`
   closure gets its own short session, so the tester can accept it or reopen it once.
7. **Docs review.** The docs reviewer closes or bounces each `docs-review` fix, including
   one the tester rerouted this cycle. (A hand-off that changed `dw/` or `dw_mcp/` gets the
   same reviewer's architecture review, against dw's `docs/ARCHITECTURE.md`, just before step 6.)
8. **Suite upkeep.** The driver commits any cases the tester added, and the curator rules
   on pending requests to change a case.
9. **Print a status board** queried live from GitHub, with a line for a release freeze
   and for any private security drafts, then start the next cycle. The driver sleeps
   only when a cycle left the board unchanged. `touch logs/stop-after-cycle` makes it
   exit here instead.

A few things the driver does so the sessions don't have to:

- **Prompt contents.** It puts the issue's title, labels, body and latest comments in each
  prompt, along with the commit `lem` is running. Comments by any login other than
  `TICKET_OWNER` are withheld.
- **Label check.** It checks an issue's labels just before starting its session, so an
  issue already handed off as part of a batch is skipped.
- **Keeping `lem` on `develop`.** It redeploys `develop` if `lem` is on anything else
  before the tester runs (`DEPLOY_ON_MISMATCH=0` only warns).
- **Bounce escalation.** After `IMPLEMENTER_ESCALATE_AFTER` bounces (default 2), an
  issue's next implementer session runs on the tester's model. After
  `IMPLEMENTER_PARK_AFTER` bounces (default 4), the driver parks the issue with Don
  instead, because the two roles aren't agreeing on what "fixed" means.

Nothing survives between sessions except what's written down: the issues, the suite files,
and the tester's `qa-bible.md`. `qa-bible.md` is a snapshot capped at about 12 KB (cast,
assets, episode ledger, house rules, next step), not a journal. The role prompts tell each
agent to leave a trail another session can resume from: a pushed branch plus a progress
comment. A session cut off by its spend cap is then picked up where it stopped.

## The ticket protocol

Tickets are GitHub Issues on `dkackman/diffusers-workflow`, filed with its "MCP agent-loop
ticket" template. Agents work on them only through `gh issue`.

- **`owner:*` is a baton.** An open issue has exactly one of `owner:implementer`,
  `owner:tester`, `owner:lead` or `owner:don`, naming whoever acts next. An agent
  touches only issues with its own owner label, and only to act on them or hand them off.
- **Only the tester closes an issue as `completed`** (with `status:verified`), and only
  after a real MCP call in that session. The implementer never verifies its own fixes.
  One exception: a fix that changed only text neither the server nor the plugin serves
  (the README, a `docs/` page that isn't a guide) is labeled `docs-review`, and a
  read-only docs reviewer closes it with `status:reviewed`. The tester can't see those
  files, and must not read source to try.
- **`wontfix`** is the implementer's call. It gives a reason and closes the issue as
  `not planned`. The tester may reopen once with new evidence, and a second `wontfix` is
  final. "Can't reproduce" goes through `status:needs-info` first.
- **`duplicate`** closes an issue as `not planned`, with `duplicate of #NN` in a comment.
  Closed issues still count when checking for duplicates. A reproducing `verified` issue is
  a regression, not a duplicate: a new issue labeled `regression` that references it.
  Nobody reopens the verified one.
- **`status:needs-approval` + `owner:don`** parks an issue with the human. The
  implementer must use it for engine or syntax changes, new concepts consumers would have
  to learn, and breaking changes bigger than a rename, after writing a proposal in the
  source repo's `docs/proposals/`. Triage can escalate earlier, without a proposal. No
  agent touches a parked issue.
- **Asking Don** (roadmap R15). Every hand-off to you ends with a block naming the
  decision, its kind (`taste`, `default`, `spend`, `trust`, `loosen`, `scope`,
  `record`), the default and whether it's reversible. A plan tags each question
  with its kind, which tells your escalation delegate (R19) what it may rule on.
  `parked` with `owner:lead` is a deferral that
  waits on its blocker issues (`lib/classify.jq`).
- **`field-report`** marks an issue filed from Don's own dw sessions (real use) rather
  than by the harness. The loop works it like any other issue. The feature lead (roadmap
  R11) reads it as evidence of demand.
- **`breaking-change`** tells the tester to adjust its calls rather than file the change
  as a bug.
- **Commits** reference the issue (`fix(mcp): #42 - ...`), go on branches merged to
  `develop`, and never go to `master`.
- **No session polls or sleeps.** "Nothing to do" means the session exits.

```
open ──▶ status:fixed-pending-verify ──▶ status:verified (closed completed)
 ▲                    │
 └────────────────────┘  (tester bounces it back to owner:implementer)
open ──▶ status:fixed-pending-verify + docs-review ──▶ status:reviewed (closed completed)
                                                       or back to owner:implementer
open ──▶ status:needs-info ──▶ open
open ──▶ wontfix (closed not planned) ──▶ (tester accepts, or reopens once)
open ──▶ duplicate (closed not planned)
open ──▶ status:needs-approval + owner:don ──▶ open | wontfix   (human decides)
idea ──▶ owner:lead ──▶ feature plan | owner:implementer (one fix) | closed
```

[`lib/classify.jq`](lib/classify.jq) is the protocol as code: it maps every open issue to
the session that runs next, or to where it waits. Every driver queue, the digest and the
post-session audit read it. An issue no queue will ever pick up is "stranded": the audit
warns on it, the digest lists it, and the next triage unstrands it (step 2 above).

## Your moves

**Only an owner change moves an issue.** Status labels are context for whoever holds it.
A status addressed to you (`status:needs-approval`, `status:plan-review`, or
`status:needs-info` on an issue you were asked about) goes stale once you hand the issue
back, and the agent that receives it clears it. So you never need to tidy statuses: the
owner swap is the whole move. `lib/classify.jq` encodes this, and
`tests/classify-cases.json` holds a fixture for each hand-back below.

| To | Do this |
|---|---|
| Hand back an issue you were asked about (a park, a question, a failed deploy) | Comment your answer, then swap `owner:don` for `owner:implementer` (a bug) or `owner:lead` (a feature, idea or stage). |
| Start a feature or an idea | Swap `owner:don` for `owner:lead`. A comment on scope or priority is optional. |
| Approve a plan | Add `status:plan-approved` and swap to `owner:lead`. Only you, or your escalation delegate in a ruling (R19), can add that label. |
| Ask for changes to a plan | Comment what you want, then swap to `owner:lead`. |
| Decline a feature or idea | Comment "don't build", then swap to `owner:lead`. The lead records it, and a close-out closes it. |
| Defer one | Comment "not now" with what would bring it back, then swap to `owner:lead` (and remove `status:plan-approved` if it has one, or decompose picks it up instead of design). The lead links each trigger that is an issue as a blocker and adds `parked`; the driver holds it until those close. One with no issue to wait on comes back to you as `owner:don` + `parked`, listed under "Deferred" in the digest. |
| Bring a parked issue back | Remove `parked`. |
| Verify a stage the plan gave you (no MCP surface) | Check it, then `gh issue close <n> --reason completed`. |
| Reject a bug | Add `wontfix`, then close it `not planned`. |
| Answer a curator escalation (harnest) | Comment approve, deny or your amendment, then remove `owner:don`. |
| Reverse a curator ruling (harnest) | Reopen it with a comment saying what you want instead. |
| Overrule the escalation delegate (R19) | Comment `overrule: <what you want instead>` on the issue. The agent holding it follows your overrule, and the delegate never rules on that issue again. The digest's "Delegate rulings" section lists what it ruled. |
| Keep an ask from the delegate | Add `delegate:passed`, or comment on it from your own session (it waits `DELEGATE_QUIET_HOURS` after that). |
| Let an outside filer's issue into the loop | Hand it back as in the first row. It is never re-parked after that. |
| Handle a private security finding | `./scripts/file-advisory.sh --list` (also on the board line and in the digest). Fix it out of band, or hand it to the implementer yourself without the details going public; publish the advisory once the fix ships, or close it. |
| Approve an architecture exception | Add `arch-approved` to the issue and hand it back. It waives a blocking architecture-review finding, and, during dw's freeze (the only time the ratchet is on), a metrics-ratchet rise (a new `dw/` module, or a UI metric) when the same work raises `docs/stabilization/baseline.json` (or `docs/stabilization/ui/baseline.json`) by exactly that rise, in a commit saying why. |
| Rule on a `consolidation` issue (filed weekly from dw's `arch_report.py`) | Plan it: swap `owner:don` for `owner:lead`. Or close it. |
| Freeze for a release | Open an issue titled with the version (`Release 0.5.0`), labeled `release` + `owner:don`. Until you close it, only issues labeled `release-blocker` move, and the tester's standing task is held. Add `release-blocker` to what must land first. |
| Send a Mac issue to lem (or fix a wrong claim) | `gh issue edit <n> --remove-label target:mini-ai --add-label target:lem`. lem's loop deploys `develop`, which has any Mac fix. |
| Correct an issue's backend | Swap its `backend:` label. `cuda` keeps it off the Mac loop, `mps` off lem's. |
| Check a Mac-only verification on CUDA | Issues with `verified-on:mps` were verified on the Mac only. Reopen one as `owner:tester` + `status:fixed-pending-verify` + `target:lem` and lem's tester re-verifies it. |

**What doesn't move anything:**
- A comment on its own, while you hold the issue. Agents read your comments when you
  hand the issue back, not before.
- Adding or removing a status without the owner swap.
- `priority:*`, `field-report`, or other plain labels.
- Any change to an issue an agent holds. It's mid-flight, so a change can race the
  session working on it. To step in, swap its owner to `owner:don` first.

`run-digest.sh` prints the exact command for each parked issue's approve and reject, from
its state.

GitHub is the only ticket history. Issues from before the 2026-09-12 migration that were
still active then were carried forward and cite "migrated from T0xx" in their body.

## The regression suite

`run-regression.sh` runs the regression agent. It uses the same consumer-only fence as the
tester, but it never hands work to anyone: it runs cases and reports failures on GitHub.
Each level has its own file and its own workspace, so levels never share fixtures or
affect each other's timings:

| level | file | workspace | what belongs there |
|---|---|---|---|
| `smoke` | `regression-suite-smoke.md` | `regression-smoke` | fast, fundamental, general-purpose; the default |
| `complete` | `regression-suite-complete.md` | `regression-complete` | general-purpose but slower or more edge-case; runs after `smoke` |
| `model-specific` | `regression-suite-model-specific.md` | `regression-model-specific` | tied to one video/image model or pipeline; opt-in |
| `security` | `regression-suite-security.md` | `regression-security` | hostile-input probes against the default security posture; opt-in, and its issues carry `security` |

A set names levels, not cases: `[suite.sets]` in `targets/dw/profile.toml` holds
`preflight = ["smoke", "security"]`, the release gate. Every driver (`run-regression.sh`,
`harness.drivers.regression`, the fleet, the requirements generator, the dashboard) takes a set's
name where it takes a level's, and runs each member from its own suite file, so a case added to
smoke or security is in preflight with no other edit.

```sh
./run-regression.sh                    # smoke (default)
./run-regression.sh complete           # smoke, then complete
./run-regression.sh security           # one opt-in level
./run-regression.sh all                # all four, once each
./run-regression.sh preflight          # a set: smoke, then security (the release gate)
./run-regression.sh smoke my-suite.md  # override one level's file; workspace comes from the filename
REGRESSION_CASES=M-F176 ./run-regression.sh model-specific  # one case, and the cases it depends on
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
  in [`regression-perf/README.md`](regression-perf/README.md).
- **Who adds cases:** all three consumer-side paths grow the suites. The regression agent
  adds cases next to ones it already covers. The tester adds a case after verifying it
  over MCP. The implementer only *proposes* a case in its hand-off comment, because it
  doesn't have this repo and a case isn't confirmed until the tester runs it.
- **What's in a suite file:** only the durable test. A pass leaves no trace in the file,
  and a failure becomes an issue.
- **Removing a case:** no agent deletes or weakens one. The only route is a proposal filed
  on this repo, labeled `suite` + `status:needs-approval`.
- **Commits:** the driver commits suite and `regression-perf/` changes before and after
  every level. It flags any commit that removed lines.

Run it by hand, from cron, or with the `loop` skill. `run-loop.sh` and `run-regression.sh`
share a lock (`logs/.driver.lock`) and wait for each other, because an implementer deploy
would restart the server partway through a regression run.

### Another server: `DW_TARGET=mini-ai`

A second `dw` server, the MPS test bed on the LAN host `mini-ai` (Apple M5 Pro, 64 GB),
runs the loop and the regression suites while lem is busy, and covers MPS. The driver
reaches it over ssh and updates it with dw's own `scripts/deploy.sh`, exactly as it does
lem: both are rows in `target_row` (`providers.sh`). Everything for it is keyed by
`DW_TARGET=mini-ai`, and nothing it does reaches lem. The design is in
[`docs/superpowers/specs/2026-09-26-mac-loop-design.md`](docs/superpowers/specs/2026-09-26-mac-loop-design.md).

**One-time setup.** On `mini-ai` (done 2026-10-01; repeat it for a new box):

```sh
echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zshenv   # ssh commands don't read .zprofile
brew install python@3.12 node                                   # dw needs Python >= 3.12 (numpy); node builds the UI
git clone -b develop https://github.com/dkackman/diffusers-workflow.git ~/diffusers-workflow
cd ~/diffusers-workflow && INSTALL_PYTHON_VERSION=3.12 bash ./install.sh
(cd ui && npm run build)                                        # deploy.sh rebuilds it only when a pull touches ui/
venv/bin/hf auth login                                          # gated models
scripts/deploy.sh develop                                       # first start: screen session dw-serve, log ~/dw-serve.log
```

The server binds to all interfaces on port 8765 (deploy.sh's default), so `minid` reaches
it at `http://mini-ai:8765/mcp`; MPS works from an ssh session, no desktop login needed.
On this machine, `scripts/setup-mac-loop.sh` makes the implementer's clone
(`dw-agent-mini-ai`, with its venv). A new target is a row in `target_row`, and
`classify.jq`'s `serves()` reads "lem is the CUDA box, every other target is a Mac".

**Running the test bed** (any target, lem too):

```sh
scripts/testbed.sh mini-ai status         # health and the commit it serves
scripts/testbed.sh mini-ai update         # deploy.sh develop: fetch, fast-forward, reinstall, restart
scripts/testbed.sh mini-ai update feat/x  # any branch
scripts/testbed.sh mini-ai stop|start|restart|logs [n]
```

`stop`, `start` and `update` refuse while a loop or regression run holds that target's
driver lock (`--force` overrides), since a restart fails its running cases. When the loop
starts and nothing answers, it deploys `develop` there itself.

**Running it.**

```sh
DW_TARGET=mini-ai SHARED_PASSES=1 ./run-loop.sh    # SHARED_PASSES=1 while lem's loop is off
DW_TARGET=mini-ai ./run-regression.sh smoke
tail -f logs/loop.mini-ai.log
scripts/sync-fixtures.sh                            # lem's qa-cast media, when lem isn't busy (below)
```

**Which loop works which issue.** Two label families decide it:

| label | question | set by |
|---|---|---|
| `backend:shared` / `backend:cuda` / `backend:mps` | what is the bug about? | the filer, or triage when it's missing |
| `target:lem` / `target:mini-ai` | which server's loop holds it? | the driver, when a loop takes it, or moves it off a server it doesn't drive (`claim-moved`); kept until it closes |

Only the GPU sessions (`tester:verify`, `answer`, `handoff`, the task and closures) are a
server's. Every other session runs on the Mac and is server-free (R17 1b, Don 2026-12-04;
`server_free` in `lib/classify.jq`): any code or free slot takes it, whatever its claim or
backend, and the claim says only where it is deployed and verified.

| issue | its GPU sessions | its server-free sessions (triage, fix, spec, build, close-out, design, decompose, reviews) |
|---|---|---|
| claimed `target:lem` / `target:mini-ai` | that server's only | any slot; verified on the claim's server |
| unclaimed `backend:cuda` | lem's | any slot; claimed for lem, its repro on lem |
| unclaimed `backend:mps` | the Mac's | any slot; claimed for the Mac, its repro on the Mac |
| unclaimed `backend:shared`, or no backend | lem's (handed off before claims existed) | any slot; claimed for the first driven server |

The loop driver (`harness/drivers/loop.py`) runs a fix, build, close-out or spec with its
verify server's `DW_TARGET` and `DW_URL` whichever slot it is in, so its claim and repro
reach that server; when that server isn't driven, the session works from the code, logs
and tests, and its verify waits for that server. The rollback bash loop (`run-loop.sh`)
claims for its own `DW_TARGET`, so it keeps the rule from before (`HARNEST_SERVER_FREE=0`):
a claimed issue is its holder's loop's, and an unclaimed fix, spec, build or close-out goes
to a loop whose server its backend allows.

- **Claiming.** A loop claims every fix in its queue before triage, and never over another
  loop's claim. When both claim the same issue in the same moment, the one that reads
  back both labels removes its own. If both do, neither holds it, and it is claimed next
  cycle.
- **Handing over to lem.** A session that finds an issue belongs on lem hands the claim
  over with `--remove-label target:mini-ai --add-label target:lem`. That's the Mac
  implementer for a cuda bug, and the Mac tester for a repro it can't run here: a lem-only
  fixture, CUDA, or a model too big for 64 GB. Both loops deploy `develop`, so lem's
  tester gets the fix.
- **A claim follows the driven servers** (Don, 2026-12-05). When the server holding a GPU
  session's claim (the issue's own, else its feature's, else lem for an unclaimed one) isn't
  driven by the loop (`HARNEST_DRIVEN`, which the driver sets), a driven server takes a
  `backend:shared` or backend-less issue's verify, answer or hand-off instead of letting it
  wait. As the session starts the driver moves the issue's own claim
  (`--remove-label target:<old> --add-label target:<new>`, plus `claim-moved`), comments
  why, and logs `[loop] ... claim moved`; a stage moves without its feature. A busy holder
  keeps its claim, and `backend:cuda` / `backend:mps` never move. A claim moves once: a
  tester that can't run the case on its new server (H3 off lem, a CUDA-only template) hands
  it back to lem (`agents/tester/target.md`, "Verifying here"), and `claim-moved` keeps it
  waiting for lem. Remove `claim-moved` to let it move again. The bash loop never moves one.
- **A contradiction.** A `backend:cuda` issue claimed `target:mini-ai` is `stranded`, and
  the audit flags it.

**What the Mac loop does differently.**
- **Its own state:**
  - its lock is `logs/.driver.lock.mini-ai`. A Mac regression run uses the same lock, so
    the two take turns; neither ever waits on lem's lock.
  - logs: `loop.mini-ai.log` and `<role>.mini-ai.log`;
  - state files: `progress.mini-ai.tsv`, `closures-seen.mini-ai`, `stop-after-cycle.mini-ai`;
  - clones here: `dw-agent-mini-ai`, `dw-agent-plugin-mini-ai`, `dw-agent-lead-mini-ai`.
- **Deploy.** Only the driver deploys, between sessions: `deploy_cmd` (`providers.sh`)
  runs `ssh mini-ai '~/diffusers-workflow/scripts/deploy.sh develop'`. The Mac
  implementer merges, pushes and hands off, and the guard refuses it `deploy.sh`.
  A session's own MCP connection keeps the old server from exiting on the `screen`
  restart path (#446, 2026-09-26). Its target section
  ([`agents/implementer/target.md`](agents/implementer/target.md)) and
  `agent-settings/implementer.mini-ai.json` say so.
- **Verify.** The tester follows its target section
  ([`agents/tester/target.md`](agents/tester/target.md)). A verification here adds
  `verified-on:mps`, meaning CUDA hasn't re-verified the fix.
- **Suite cases.** The Mac tester adds a case only for a verified `backend:shared` fix,
  since every suite runs on lem too. For a `backend:mps` fix it proposes the case in its
  verify comment, until the MPS level exists (harnest#16).
- **Features are claimed whole.** A feature's spec session claims the feature
  (`target:<server>`), and its stages inherit the claim when they build, so every stage
  and the close-out verify on that server (the builds themselves are server-free). A
  feature or stage labeled `backend:cuda` is only ever claimed for lem. To verify one stage
  elsewhere, label the stage `target:<server>`: its own claim beats the feature's.
- **Not on the Mac:** the tester's standing task (its `qa-bible.md` and series media are
  lem's).
- **Server-free passes.** Feature design, docs and architecture review and curator review
  run in one loop only: lem's while it's running, the Mac's otherwise. `SHARED_PASSES=1`
  or `0` overrides that. That is the bash loop's rule; the loop driver runs them in any
  slot.
- **Budget.** `TESTER_BUDGET_USD` defaults to 8 here and 5 on lem, because MPS jobs run
  2-3x slower.
- **Guard** (via `HARNEST_TARGET` and `HARNEST_ROLE`):
  - the Mac implementer may `ssh mini-ai` to read its log and checkout, and nothing
    else: no ssh to lem, no `scp`/`rsync`, no `deploy.sh`;
  - a Mac regression run can't edit a suite file (the Mac tester may);
  - nothing on the Mac writes to lem's perf history;
  - a new issue carries one `backend:mps` or `backend:shared` label, one owner, and no
    `target:` label;
  - no comment on a `target:lem` issue;
  - a Mac verification must add `verified-on:mps`;
  - the only `target:` label an agent may add is the hand-over to lem, and only a Mac
    tester may add `verified-on:`.
- **Release gate.** Every regression filed during the gate blocks it, `backend:mps`
  included.

**A regression run here can't touch lem either.**
- **Identity.** `DW_URL` must name the target's host, so a leftover lem URL is refused.
  Then `/api/health` must answer with that hostname, so a tunnel to lem is refused too.
  The Mac loop runs the same check before it starts.
- **Plugin and commits.** It loads the plugin from its own worktree at `origin/develop`
  (`dw-agent-plugin-mini-ai`), so lem's `PLUGIN_TREE` is never reset. It commits only
  `regression-perf/mini-ai/` and `regression-results/mini-ai/`, never the suite files or lem's readings, and makes no
  startup commit. (`regression-perf/local/` is history from the earlier local server, on
  other hardware: kept, never compared with.)

The agent follows
[`agents/regression/target.md`](agents/regression/target.md), which is added to its
system prompt:
- **Issues:** an open issue for the same case counts as already filed unless it is
  `backend:cuda` or claimed `target:lem`. A failure never becomes a comment on a
  `target:lem` issue. A new one is `owner:implementer` + `backend:mps` (`backend:shared`
  when the case also fails on lem), so the Mac loop can work it.
- **Timing:** figures in case text were measured on lem's CUDA GPU. A reading is judged
  only against `regression-perf/mini-ai/` history, and one that includes a first-time
  download is marked as such.
- **Skipped:** a case whose fixture is missing here, whose expectation is about CUDA
  hardware, or that would load H3 or full-size LTX is listed as
  `REGRESSION-SKIP: <case> <reason> <what>`, not filed.
- **Differs:** an expectation about lem's history or hardware (a quote's `basis`,
  `measured_on`) is listed as `REGRESSION-DIFFERS:`. The driver logs both counts per
  level.
- **Security probes:** Linux-only paths get macOS stand-ins for reads, and leak checks
  also catch `/Users/` and `/private/`.

The driver never hands out the cases in `TARGET_SKIP_CASES` on another target. The
default is S-F079, C-F005, C-F007, C-F023 and C-F047, each of which can run a 64 GB
machine out of memory. It logs them as skipped. `all` on another target is smoke, complete
and security. `model-specific` runs only when you
name it, since H3 and LTX at full size are a memory risk on 64 GB of unified memory.

**Fixtures.** Most cases that need fixtures use media the tester made on lem
(`asset:qa-cast/...`), and those cases are skipped until the media is here. To copy it,
run this when lem isn't busy:

```sh
scripts/sync-fixtures.sh --dry-run   # what would come across
scripts/sync-fixtures.sh             # copy lem's qa-cast/, uploads/qa-cast/, cast/, reference_sheet.jpg
```

It reads lem at idle priority with a bandwidth cap into a stage here
(`logs/.fixtures-stage`; rsync can't copy remote to remote), then into the test bed's
`common/assets`, never overwriting a file already there. Knobs: `DW_TARGET`,
`FIXTURE_SOURCE`, `DW_TARGET_WORKSPACE`, `FIXTURE_STAGE`, `FIXTURE_BWLIMIT_KBPS`.

`run-release.sh` refuses any target but `lem`.

## The feature lead

Work bigger than one fix goes through the feature lead (roadmap R11). A feature is one
issue labeled `feature`, and you start one by swapping its `owner:don` for `owner:lead`.
An `idea` goes the same way: its first design session decides whether it is a feature, a
single fix (handed to `owner:implementer`), a duplicate, or not worth doing.

1. **Design** (`lib/features-pass.sh`, which `run-loop.sh` runs each cycle when a design or
   decompose waits). The lead first checks the proposal against the code
   with one read-only sweep, and measures demand (`field-report` issues, real use in your
   own workspaces). It then posts a plan that opens with a verdict: **build**, **build
   smaller**, **defer** or **don't build**. After the verdict come the design, the stages,
   and questions marked with defaults. The issue goes to `owner:don` +
   `status:plan-review`. You answer in comments and swap the owner back. The plan is one
   comment, edited in place.
2. **Approve.** You add `status:plan-approved`. No agent can: the guard refuses it.
3. **Decompose** (`lib/features-pass.sh`). Each stage becomes a sub-issue, ordered by "blocked
   by" links. A stage that needs another feature is blocked by that issue.
4. **Spec** (`run-loop.sh`, tester). The tester writes each stage's acceptance cases from
   the plan, before any code, as `pending: #<stage>` suite cases. The regression agent
   skips them.
5. **Build** (`run-loop.sh`, lead pass). One stage per cycle, once it has no open blocker.
   The lead fans code-only work out to `claude-sonnet-5-5` subagents, then integrates, merges to
   `develop`, deploys once, and hands off.
6. **Verify** (`run-loop.sh`, tester). The tester checks the stage's repro plus its
   pending cases. A pass removes the `pending:` lines; a bounce goes back to the lead.
7. **Close out.** Once every stage is closed, the lead writes the design record as a comment
   on the parent (a file in dw only when something cites the plan), and the
   tester closes the parent after running every case the feature added.

The lead can also stop mid-build and re-plan. That removes `status:plan-approved` and
halts the feature until you approve again. If you decline a feature, a close-out moves
its doc to `docs/proposals/declined/` and closes any open stages.

Each phase ends with a marker comment carrying the plan version it belongs to
(`<!-- harnest:decomposed v2 -->`, `specced v2`, `spec-questions v2`). A stage builds only
when its parent's current plan has both `decomposed` and `specced`. A new plan version
makes the old markers stop counting, so after a re-plan decompose reconciles the stages
and the tester specs what changed, without anyone arranging it. If the tester finds the
plan too vague to test, it posts `spec-questions` instead, and the lead answers with a
new plan version for you to approve.

```sh
./run-features.sh                      # design/decompose whatever is the lead's turn, now (the loop also does)
ONLY_ISSUES=378 ./run-features.sh
```

## The replay benchmark

`run-bench.sh` measures the implementer against issues whose right answer is already known.
It re-runs the implementer on an issue from `bench/cases/`, starting at the `develop` commit
just before the real fix. The clone holds no later history and has no remote, and GitHub,
`lem`, MCP and the web are all denied. The script then scores the result four ways:
- new pytest failures;
- the real fix's tests run against the candidate;
- overlap with the files the real fix touched;
- a verdict (`pass`/`partial`/`fail`) from a separate Opus judge.

```sh
./run-bench.sh                              # all cases: claude-sonnet-5-5, the working-tree prompt
IMPLEMENTER_MODEL=opus ./run-bench.sh       # a different model
BENCH_PROMPT_REV=<commit> ./run-bench.sh    # the implementer prompt as of a commit
./run-bench.sh --summary                    # pass rate, cost and turns per configuration
```

It never touches `lem`, so it takes no driver lock. See [`bench/README.md`](bench/README.md).

## Curation, retro, digest and contract cases

These are standalone, read-only drivers. Each one proposes changes and never applies
them. Harness proposals go to a human. Suite proposals get a ruling from the curator's
review session in `run-loop.sh` (below), which escalates judgment calls to a human.

- **`run-curate.sh [level]`** runs one Opus session per regression level. It reads the
  suite, its perf history and what recent runs cost per chunk, then files one issue on this
  repo (`suite` + `status:needs-approval`) of proposed moves, merges, contradictions, stale references and retirements
  against a per-level budget. A level is skipped for 7 days after a run, or while its last
  curation issue is still open.
  The first run (harnest#2, applied 2026-09-23) moved 40 cases from smoke to complete,
  leaving smoke at 56 cases against a 30 min / $13 budget. The first measured run after
  it (61 cases, 2026-09-23) took 61 min and $14.53, so smoke's budget is now 65 min / $16.
- **Curator review** (`curator_pass` in `run-loop.sh`, on the tester's model). One session
  per open `suite` request on this repo, from any agent or from an audit.
  - It applies what the record settles: a stale reference, an expectation that a
    verified or `breaking-change` issue changed on purpose, or a `pending:` case brought
    in line with the plan you approved (with every other `pending:` case of that stage).
  - It denies an edit that would make a failing case pass with no such record.
  - It escalates judgment calls to you with `owner:don`: moves, merges, audit retirements,
    the security suite beyond a stale reference, and anything touching more than 3 cases
    (bar the pending-case kinds), each with its kind. It rules on duplicate requests
    together first, so one question reaches you, not three.

  Its rulings appear in `run-digest.sh`'s output; reverse one by reopening it with a
  comment.
- **`run-retro.sh`** reads the logs since the last retro and files up to three evidenced
  proposals on this repo, labeled `harness` + `status:needs-approval`. The logs cover
  cost per role, denials, guard refusals, audit warnings, bounces and bench results.
  `RETRO_EVIDENCE_ONLY=1` prints the evidence without running a session.
  The first (harnest#3, applied) added a "Your shell" section to the tester and regression
  prompts, naming the tool to use for each pattern the fence denies.
- **`run-digest.sh`** writes one line per `owner:don` issue: the ask, a recommendation and
  the command that carries it out, plus the median days parked, and says when a replay
  bench no longer measures the prompt or model that runs now (`harness/bench_status.py`,
  harnest#434). It writes `logs/digest.md`; `DIGEST_ISSUE=N` also posts it on issue N.
- **`contract/run.py`** runs mechanical cases as a plain MCP client, with no LLM.
  `run-regression.sh` uses it for any suite case marked `runner: script`. The tester may
  add a case as a script case, after running its JSON once. See
  [`contract/README.md`](contract/README.md).

## Releasing

`run-release.sh <version> <stage>` cuts a diffusers-workflow release (roadmap R14). You
run each stage. The script records each result on the release issue as a marker keyed to
the exact `origin/develop` commit, so a stage can be rerun or resumed. `cut` refuses until
every gate has passed, been accepted, or been carried forward on the commit it merges.
Each marker carries an HMAC under a key on this machine (`lib/release_mac.py`, made 0600 on
first use), because every agent posts as your login: a marker without a valid one is
ignored, and without the key no gate has passed. Back the key up if a release is open:
losing it means rerunning or re-accepting that release's gates. Every marker posted is also
written to `release-ledger.jsonl` beside the key, and a read that finds one gone from the
issue (a deleted or edited comment) stops the stage. The helper refuses to sign inside a
driver's agent session (`HARNEST_ROLE` or `HARNEST_SESSION_KIND` set), and `guard.py` refuses
any agent command naming the key, the ledger or the helper.

```sh
./run-release.sh 0.5.0 freeze      # opens "Release 0.5.0": the loop now moves only release-blockers
./run-release.sh 0.5.0 check       # nothing in flight, lem on develop, master merges cleanly
./run-release.sh 0.5.0 review      # four read-only area reviews; blockers become release-blocker issues
./run-release.sh 0.5.0 notes       # drafts the notes onto release/0.5.0-notes for you to edit and merge
touch logs/stop-after-cycle         # then, once the loop has exited:
./run-release.sh 0.5.0 gates       # CI + CodeQL, preflight in a worktree, regression (preflight: smoke, security)
./run-release.sh 0.5.0 status      # what passed on which commit
./run-release.sh 0.5.0 accept regression "filed #470-#472, all suite drift"
./run-release.sh 0.5.0 accept check --waive 474,497 "stage 1 ships alone; v2 in 0.6"
./run-release.sh 0.5.0 cut --next 0.6.0-alpha.1   # PR, CI, merge, tag, notes, reopen develop, close the freeze
```

- **Gates are per commit, and some carry.** A fix after the gates moves `develop`, and
  `cut` then wants the gates again on the new commit. `status`, `gates` and `cut` first
  carry a gate forward when every commit since its last pass is one it may cross:
  - the release notes (a commit touching only `docs/RELEASING.md`), for review,
    security and regression;
  - a closed, verified `release-blocker`'s fix (`type(scope): #N`), for review and
    security only. Regression never carries across code.

  The carried marker lists the commits. ci and preflight always rerun, and so does
  check, since the board moves without develop moving. Anything else takes
  `accept <gate> <why>`: you took an earlier run as good enough.
- **Waive a known problem once.** `accept check --waive <n>,... <why>` records a waiver
  for each issue, and every later `check` drops those issues' problems, so a known,
  accepted problem (a feature shipping one stage early) doesn't fail check on each new
  commit. `status` lists the waivers.
- **lem follows develop.** When lem is behind `origin/develop` (merging the notes moves
  it), `check` and the regression gate deploy develop themselves if no loop holds the
  driver lock; a running loop redeploys it each cycle.
- **The gates hold lem.** `gates` takes the driver lock for its whole run, so a loop
  started mid-gate waits instead of redeploying lem. `run-regression.sh` runs under
  the lock (`HARNEST_HELD_LOCK` names the holder it may run under). During a freeze the
  curator holds suite-change requests, and `cut` removes any `stop-after-cycle*` flag
  left behind.
- **The freeze doesn't hide merged work.** `check` fails on any open issue develop
  carries commits for (`type(scope): #N` subjects in `master..develop`), whatever its
  labels say, and on a held fix awaiting verification. Let it finish, label it
  `release-blocker` so the loop moves it, or withdraw it in a commit whose subject says
  "withdraw" or "revert" and names `#N`. `notes` gets the same list, plus merged PRs.
- **Stale suite text doesn't block.** A regression agent that finds a case failing only
  because a verified or `breaking-change` issue changed the behaviour on purpose files
  a harness `suite` request, not a ticket. The gate counts tickets, and lists those
  requests separately for the curator. A consumer on the Mac may file that one kind of
  request too (`HARNEST_HARNESS_REPO`, default `dkackman/harnest`, names where). On
  0.5.0, 9 of the 12 tickets the gate filed were suite drift.
- **Real models run on this machine, twice.** dw's `scripts/preflight.sh` (the
  preflight gate) and `scripts/release.sh` (inside `cut`) both run `pytest -m
  integration`: SD 1.5 and mms-tts on the Mac's MPS, from the HF cache. release.sh
  refuses without an accelerator. Neither checks for the Mac loop (`DW_TARGET=mini-ai`);
  its server is on another box now, but stop the loop before `gates` and `cut`. The
  release PR's checks, which `cut` waits on, include a Playwright e2e job that runs only
  on PRs into `master`.
- **Security findings stay off the public tracker.** The review files each one as a
  private draft security advisory, and the release issue gets only their count. `cut`
  refuses while one is a blocker, unless you `accept security`.
- **Tested offline:** `freeze`, `check`, `accept` and waivers, carrying, `status`, the
  gates' lock and `cut`'s refusal, plus the marker, findings and notes logic.
- **Run for real:** 0.5.0 (2026-09-27) went from freeze to published tag with this
  script. Waivers and carrying came after it, from what it cost (roadmap R14).

| Variable | Default | Controls |
|---|---|---|
| `RELEASE_TREE` | `~/src/dkackman/dw-agent-release` | the detached worktree the review and preflight run in |
| `RELEASE_MODEL` / `RELEASE_PROVIDER` | the tester's | the review and notes sessions |
| `RELEASE_EFFORT` | `EFFORT` | their `--effort` |
| `RELEASE_REVIEW_BUDGET_USD` | `8` | per review area (four areas) |
| `RELEASE_NOTES_BUDGET_USD` | `3` | the notes session |
| `RELEASE_REGRESSION_LEVELS` | `preflight` | the levels or sets (`[suite.sets]` in the profile) the regression gate runs; `preflight` is smoke then security. `complete` is left to rotation: `security complete` is the pre-2026-12-13 gate |
| `RELEASE_FORCE` | `0` | `1` reruns a gate or review area that already passed on this commit |
| `RELEASE_KEY_FILE` | `~/.config/harnest/release.key` | the key the gate and waiver markers are signed with; no agent role may read under `~/.config/harnest/` |

## Running it

```sh
./run-loop.sh                                   # forever
MAX_CYCLES=1 ./run-loop.sh                      # one cycle, then stop
DRAIN=1 ./run-loop.sh                           # exit once only deferred (parked) issues are left
ONLY_ISSUES=227 ./run-loop.sh                   # work only #227 (comma-separate for more)
IMPLEMENTER_MODEL=haiku SLEEP_SECS=60 ./run-loop.sh
touch logs/stop-after-cycle          # finish the current cycle, then exit (a release freeze)
tail -f logs/loop.log                           # watch from another terminal
```

**The R17 loop driver** replaces that bash loop with one Python process that runs both servers
and several sessions at once (a verify on lem's GPU beside a design, a spec and a curator run):

```sh
python3 -m harness.drivers.loop                        # lem and mini-ai (every server with `loop = true`)
python3 -m harness.drivers.loop --servers lem          # lem only
python3 -m harness.drivers.loop --servers lem --once   # run what is ready once, then exit
MAX_SESSIONS=5 DRAIN=1 python3 -m harness.drivers.loop # stop after 5 sessions; or exit once only deferred issues are left
touch logs/stop-after-cycle  logs/stop-after-cycle.mini-ai   # stop one server (lem / mini-ai): its items finish, its lock is released
kill -TERM <pid>                                       # stop everything (sessions are killed within the bounds below)
jq . logs/loop/state.json                              # what the dashboard's loop card reads
```

Code sessions (fix, build, close-out) run in Python (`harness/passes/code.py`) from one pool of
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

Stop the bash loop first (`kill -TERM`; it releases `logs/.driver.lock`): the two never run one
server together. A Python lem driver beside a bash mini-ai loop is safe. The role knobs below
are read as before; `TESTER_TASK_EVERY` and `MAX_CYCLES` are not (`TESTER_TASK_GAP_SECS` and
`MAX_SESSIONS` replace them). Tester and curator sessions edit the suites in their own worktree
under `<parent of this checkout>/.harnest-worktrees/<this directory's name>/`, so none waits on another.

The loop stops at a cycle boundary with `touch logs/stop-after-cycle`, or immediately with
`kill -TERM <pid>`, which also stops a nested features or nightly regression run (the loop
waits `SESSION_KILL_SECS`, default 10, for its `claude -p` to act on the TERM, and
`CHILD_DRIVER_KILL_SECS`, default 30, for a nested driver to tear its session down; past
either bound it KILLs what's left).

**Preconditions:**
- `claude` and `gh` on `PATH`, with `gh` authenticated as `TICKET_OWNER`.
- Passwordless `ssh don@lem`.
- The agents' own clone at `SOURCE_DIR`: run `git clone -b develop
  https://github.com/dkackman/diffusers-workflow.git ~/src/dkackman/dw-agent`, then
  `bash ./install.sh` inside it. This is not your working checkout.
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
current week starts nothing.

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
out. The copy's regression suites are as of the real verdict, so a case written because of it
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

**Retiring a case** (harnest#438). After a run, the driver files one harness issue for you
(`owner:don` + `status:needs-approval`, titled `tester bench: retire …`) listing the cases that
were unrunnable (every replay undeployable, handed back or incomplete) in each of their last
`TESTER_BENCH_RETIRE_AFTER` bench runs. Close it as completed to approve: the next run moves those
cases to `bench/tester-cases/retired/`, recording the issue in their meta; commit the move with
the results. Close it as not planned to deny, and they won't be proposed again. Nothing is
deleted, and a `server_lost` replay doesn't count against a case. The cases an approval covers
come from the driver's own record of what it filed (`bench/results/retire-proposals.jsonl`), not
from the issue body, so a look-alike issue or an edited body retires nothing, and a case is moved
only while it still qualifies. The close itself is the approval, and agents share your `gh` login:
the guard does not stop a tester closing one of these issues as completed, so read the run's
`retired …` lines. Rows go to
`bench/results/tester.jsonl`; `--summary` gives the bounce rate on known-bad cases, the verify rate
on known-good ones, and cost per correct verdict. Add `--load` to
load them into launchd as well; `--uninstall` (with `--load`, also unloads) removes them.
Without `--load` the script only writes or removes files. The agents run with the `PATH` the
installing shell had, frozen into the plist: a `gh` or `jq` installed somewhere new later
isn't found until you re-run the script.

| var | default | what |
|---|---|---|
| `SOURCE_DIR` | `~/src/dkackman/dw-agent` (`-<target>` on another target) | agents' clone of the dw repo, with its own `venv`; the base of every code item's worktree (`<SOURCE_DIR>-code-<slot>`), for every server, so another target's clone (`-mini-ai`) is read only for its plugin tree and develop/deploy reads |
| `PLUGIN_TREE` | `~/src/dkackman/dw-agent-plugin` (`-<target>` on another target) | detached worktree reset to `origin/develop`; where the tester and regression agent load the `dw` plugin from |
| `TICKET_REPO` / `TICKET_OWNER` | `dkackman/diffusers-workflow` / `dkackman` | where the tickets live; the only login whose issues and comments are trusted |
| `DW_URL` | the target's (`http://lem:8765/mcp`) | the MCP endpoint |
| `DW_TOKEN_LEM` / `DW_TOKEN_MINI_AI` / `DW_TOKEN` | unset | the server's MCP token: `DW_TOKEN_<TARGET>` (the target upper-cased, `-` as `_`; `token_env` in `targets/dw/profile.toml` for the Python drivers), else `DW_TOKEN`. With neither set every driver, `scripts/testbed.sh`, `scripts/sync-fixtures.sh` (unless `DW_TARGET_WORKSPACE` is given) and `contract/run.py` refuse to start. No token is kept in git: put them in `.env` at the harness root (gitignored; `cp .env.example .env`), or export them; a variable already set wins over the file |
| `SPIKE_SERVER` / `SPIKE_DW_URL` | `lem` / `http://<server>:8765/mcp` | `scripts/r18-spike.sh` (R18 Task 1, `docs/harness/agent-users.md`): the server whose ssh port, API port and MCP init each agent user is checked against |
| `AGENT_USERS` | `0` | R18: which sessions run as an agent user instead of `don`, through `sudo -n -u` (`harness/agent_user.py`): `0` none, `consumer` the consumer roles (tester, regression, digest, bench tester, judge) as `AGENT_USER_CONSUMER`, `all` those plus the code roles as `AGENT_USER_CODE`. Any other value refuses to start; so does a role the module does not map. Setup: `docs/harness/agent-users.md` |
| `AGENT_USER_CODE` / `AGENT_USER_CONSUMER` | `harnest-agent` / `harnest-tester` | R18: the macOS users the code roles and the consumer roles run as when `AGENT_USERS` includes them |
| `AGENT_ROOT` | `/Users/Shared/harnest` | R18: the agent-readable tree outside `/Users/don`; sessions start through `$AGENT_ROOT/bin/agent-exec` |
| `SESSION_ROLE` | the label's prefix | R18, set by the drivers, not by hand: the role `run_claude_session` maps to an agent user, for labels whose prefix is not a role (`regression-mini-ai:…`, `curate:…`) |
| `SESSION_AGENT_USER` | empty | R18, internal: the agent user the running bash session started as, so `kill_session_tree` signals it through `sudo -u` |
| `FLEET_MIN_BATCH` | `3` | the fleet's fewest cases per session and per steal, since every session pays a fixed setup (system prompt, suite header, tool schemas): a steal must move at least this many, from an equally fast lane only when it keeps a full batch |
| `FLEET_PREFLIGHT` | `1` | the fleet's check, before it starts any session, that this machine reaches each server the way a session would (`ssh <host> true`, and a `claude -p` with the lane's MCP config, stopped at its init event): a failure stops the run with a local-side error and no tickets (harnest#419); `0` skips it |
| `FLEET_SERVERS` / `HARNEST_REQUIREMENTS` | every server in `targets/dw/profile.toml` / `regression-requirements.json` | `python3 -m harness.drivers.fleet --plan <level>`: which servers take part, and the requirements file it dispatches by (`docs/superpowers/specs/2026-10-18-regression-fleet.md`) |
| `REQUIREMENTS_MODEL` / `REQUIREMENTS_PROVIDER` / `REQUIREMENTS_EFFORT` / `REQUIREMENTS_BUDGET_USD` / `REQUIREMENTS_CASES_PER_SESSION` | `claude-sonnet-5-5` / `PROVIDER` / `EFFORT` / `2` / `12` | `python3 -m harness.drivers.requirements [level\|all] [--force] [--cases …] [--dry-run]`: generates `regression-requirements.json` with read-only sessions against the primary, only for cases without a current entry, and commits it |
| `SESSION_STALL_SECS` / `SESSION_TOOL_STALL_SECS` / `SESSION_REJECTED_STALL_SECS` | `900` / `2400` / `120` | the Python drivers' session watchdog: a session with no output this long (on the model's turn / with a tool call in flight / after a rejected rate limit) is stopped, so the rate-limit sleep and the retry run; `0` turns one off |
| `HARNEST_ENV_FILE` | `.env` at the harness root | the secrets file `resolve_token` reads (`load_env_file` in `providers.sh` and `harness/profile.py`): `KEY=value` lines, never sourced, and only `DW_TOKEN`/`DW_TOKEN_*` keys; anything else is ignored with a warning |
| `MCP_TOOL_TIMEOUT` / `CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT` | `1900000` / `1900000` | Claude Code's per-call MCP limits in ms (wall clock / no progress), exported for every agent session: a little over dw's 1800 s `wait_for_job` cap, so the server's clamp answers first (#546). Unset, the idle limit is 5 min for an HTTP server |
| `DW_TARGET` | `lem` | which test bed `run-loop.sh`, `run-features.sh`, `run-regression.sh` and `scripts/testbed.sh` run against: a row of `target_row` in `providers.sh` (`lem`, `mini-ai`); `run-release.sh` is lem only |
| `SHARED_PASSES` | unset | `1`/`0` forces whether this loop runs the server-free passes (feature design, docs and architecture review, curator review). Unset: lem's loop always does, and another target's loop only while lem's isn't running. The design, decompose or review of an issue a loop has claimed runs in that loop either way |
| `DW_TARGET_WORKSPACE` / `DW_ORIGIN_URL` | asked of the server / the dw repo on GitHub | the test bed's `--workspace` root, for `scripts/sync-fixtures.sh`; what `scripts/setup-mac-loop.sh` clones |
| `PROVIDER` | `anthropic` | `anthropic`, `ollama` or `gateway`; see below |
| `IMPLEMENTER_MODEL` / `TESTER_MODEL` | `claude-sonnet-5-5` / `claude-opus-5-5` | per-role models (tester pinned to the exact id, not the `opus` alias); each has a `*_PROVIDER` defaulting to `$PROVIDER` |
| `TRIAGE_MODEL` / `TRIAGE_PROVIDER` | the tester's | triage is strong by default: a wrong `wontfix`/`duplicate` never bounces back |
| `REGRESSION_MODEL` | `claude-sonnet-5-5` | `run-regression.sh`; same `*_PROVIDER` pattern |
| `LEAD_MODEL` / `LEAD_PROVIDER` | the tester's | the feature lead, in both drivers; `LEAD_WORKER_MODEL` (`claude-sonnet-5-5`) runs its code subagents |
| `LEAD_STAGE_BUDGET_USD` / `LEAD_CLOSEOUT_BUDGET_USD` / `TESTER_SPEC_BUDGET_USD` | `15` / `3` / `8` | per-session caps in `run-loop.sh`; `lib/features-pass.sh` has `LEAD_DESIGN_BUDGET_USD` (6) and `LEAD_DECOMPOSE_BUDGET_USD` (2) |
| `EFFORT` | `medium` | `--effort` for every role; override per role with `IMPLEMENTER_`/`TESTER_`/`TRIAGE_`/`REGRESSION_`/`LEAD_`/`CURATOR_EFFORT` and `REVIEWER_EFFORT` (triage and the docs reviewer follow the tester's) |
| `IMPLEMENTER_BUDGET_USD` / `TESTER_BUDGET_USD` / `TRIAGE_BUDGET_USD` | `8` / `5` (`8` on a non-lem target) / `3` | `--max-budget-usd` per session; `0` = uncapped |
| `REGRESSION_BUDGET_USD` | `6` | per regression chunk |
| `NO_PROGRESS_PARK_AFTER` | `2` | sessions in a row that leave an issue's state, labels and markers unchanged and cite no new commit in a `progress:` comment before the driver parks it with Don; `0` = never |
| `AUTOCOMPACT_TOKENS` | `120000` | `--autocompact` for every session |
| `TESTER_TASK_EVERY` | `4` | `run-loop.sh` only: run the tester's standing-task session every Nth cycle (the R17 driver uses `TESTER_TASK_GAP_SECS`) |
| `TESTER_TASK_DRY_ROUNDS` / `TESTER_TASK_DRY_MAX` | `2` / `4` | the dry-round rule, both loop drivers: a standing-task session that files no issue and adds no suite case is a dry round (the count is `logs/task-dry`; the R17 driver keeps when the task last started in `logs/task-last`, so a restart resumes its cadence rather than waiting a whole gap). From `TESTER_TASK_DRY_ROUNDS` dry rounds in a row the task runs at half its cadence (`TESTER_TASK_EVERY` or `TESTER_TASK_GAP_SECS`), halving again per further dry round down to 1/`TESTER_TASK_DRY_MAX`; the first round that finds something puts it back. `TESTER_TASK_DRY_ROUNDS=0` turns the rule off |
| `DAY_BUDGET_USD` | `0` | a cap on what every driver on this checkout spends in one local day, from `logs/spend.tsv` (one line per session: date, epoch, dollars, label); `0` = uncapped. Once reached, a loop starts no session and waits for midnight (`DRAIN=1` exits instead), and the nightly regression waits too. Both loops and every other driver count toward it, but only the loops hold for it: a driver you start by hand runs regardless. A session already running finishes, so the day can end over by one session's cap |
| `IMPLEMENTER_ESCALATE_AFTER` / `IMPLEMENTER_PARK_AFTER` | `2` / `4` | bounces before escalating to the tester's model / parking with Don; `0` = never |
| `DEPLOY_ON_MISMATCH` | `1` | redeploy `develop` if `lem` is on anything else before the tester pass; `0` = warn only |
| `IMPLEMENTER_CLAIM_MAX` | `10` | most issues one implementer pass claims; the rest stay unclaimed for another loop; `0` = no cap. Only the rollback bash loop's batch pass reaches it: an R17 loop item claims one issue |
| `ONLY_ISSUES` | unset | restrict a cycle to these issue numbers |
| `HARNEST_ITEM` | unset | `1`: `run-loop.sh` is sourced by `lib/run-item.sh <pass> <queue> <issue>` (or an issue-less pass) to run one pass for one issue as the R17 scheduler's child: no lock, no deploy, no suite commit (a `<last-session>.land` note instead), no cycle loop. Set by `run-item.sh`, not by hand |
| `HARNEST_ITEM_QUEUE` | unset | item mode only: the item's queue (`tester:verify`, `lead:build`, ...), set by `run-item.sh` from its `<queue>` argument. `queue_issues` gives nothing for any other queue, and `only_issues_filter` matches the issue exactly (no parent widening), so an item runs that one branch for that one issue. Not set by hand |
| `HARNEST_LAST_SESSION` | `logs/.last-session.loop` | item mode only (ignored otherwise; `run-item.sh` refuses to run without it): the session's last-session file (`logs/.last-session.item.<slot>`, relative to the checkout), emptied when the item starts. Its prompt files and session logs (`logs/<role><sfx>.item.<slot>.log`/`.jsonl`) take the same tag, and so does `lib/features-pass.sh` in a `features` item |
| `DEPLOYED_HEAD` / `HARNEST_DW_FROZEN` | asked of the server / of develop | item mode: what the server runs and whether dw's freeze is on (`0`/`1`), as the scheduler last read them |
| `HARNEST_CODE_TREE` | unset | a code item (`python3 -m harness.passes.code`: `implementer:fix`, `lead:build`, `lead:closeout`): the session's own worktree of `SOURCE_DIR`, its cwd; unset, the session works in `SOURCE_DIR`. Set by the driver, not by hand |
| `HARNEST_LEAD_TREE` | unset | `lib/features-pass.sh`: the design or decompose item's lead slot tree (`<LEAD_TREE>-s<N>`), already at `origin/develop`; the pass reads it and neither fetches nor refreshes. Unset, it refreshes `LEAD_TREE` itself (the bash loop). Set by the driver, not by hand |
| `HARNEST_DEVELOP_REMOTE` | `https://github.com/<ticket_repo>.git` (the target profile's `ticket_repo`) | the guard's push gate (`guard.py develop_tip`): the URL it `git ls-remote`s (no global or system git config) for `develop`'s tip, the base a push of `develop` is gated against. The R17 driver sets it for every session from the profile, never from a checkout's config; one set in the driver's own environment wins (a fork, a mirror). Unset or unreachable, the gate falls back to `HARNEST_BASE_COMMIT` and says so |
| `HARNEST_E2E_LOCK` | `/tmp/harnest-dw-e2e.lock` | the guard's hand-off gate (`guard.py E2E_LOCK`): the file two hand-offs on one box take turns on for the UI e2e's fixed port. Only the offline tests set it (`tests/lib.sh`, to their own temp file) so a test run never contends with a live hand-off |
| `HARNEST_PUSH_HOLD_SECS` | `90` | the guard's push turn (`guard.py push_lock`): how long a passing push gate keeps the turn after the hook, waiting for `develop`'s tip to show the push, before the next code slot may gate. The offline tests set `0` (`tests/lib.sh`): they never push |
| `HARNEST_SESSION_TREE` / `HARNEST_SESSION_BASE` | unset | item mode, a tester or curator item only: the session's own suite worktree (`harness/suite_tree.py`, absolute) and the 40-hex `main` sha it was made at. The session runs there and the guard holds its suite files to that base; a code session is never told. Ignored outside item mode |
| `HARNEST_DRIVEN` | unset | the servers the loop driver drives, space-separated; the driver sets it for its board reads and sessions, so `lib/classify.jq` moves a `backend:shared` GPU session whose claim holder isn't driven ("A claim follows the driven servers"). Unset (the bash loop, a hand run), nothing moves |
| `HARNEST_SERVER_FREE` | `1` | `0` keeps `lib/classify.jq`'s server-free queues (fix, build, close-out, spec, design, decompose, the reviews) on the old claim and backend rule: a claimed one waits for its holder's loop, an unclaimed one for a loop whose server its backend allows. `run-loop.sh` sets it outside item mode, since its sessions claim for their own server; the loop driver leaves it on ("Which loop works which issue") |
| `TESTER_PART` | `all` | which part of `tester_pass` runs: `all` (the loop), `issues`, `task` (the standing task, now) or `closures`; `run-item.sh` sets it. Read in item mode only; the loop always runs `all` |
| `LOOP_CODE_SLOTS` | 1 per driven server (`2` for lem + mini-ai) | R17 loop driver: code sessions at once on this Mac, one pool for every server; by default one per driven server, as before the pool. At >1 the `LOOP_FREE_SLOTS` default is this plus `LOOP_LEAD_SLOTS` plus 2. At most 3 features build at once (1 at 2 units), and from 3 units `lead:build` never takes the last code unit, so a fix can always start. A fix's batch members and a feature's sibling stages never start beside it, nor in the same round |
| `PYTEST_XDIST_AUTO_NUM_WORKERS` | this Mac's cores ÷ `LOOP_CODE_SLOTS` (3 at 4 slots on 12 cores) | R17 loop driver: the xdist workers each code item's pytest starts (dw's `pytest.ini` runs `-n auto`), so the code pool's pytests share the Mac's cores instead of each taking all of them. One set in the driver's own environment wins |
| `LOOP_LEAD_SLOTS` | `2` | R17 loop driver: `lead:design` and `lead:decompose` sessions at once on this Mac, one pool for every server. Each unit has its own detached tree, `<LEAD_TREE>-s<N>` of lem's `SOURCE_DIR`, which the driver resets to `origin/develop` before the item starts (`HARNEST_LEAD_TREE`). Each also takes a `free` unit; the `LOOP_FREE_SLOTS` default leaves room for both pools full at once |
| `LOOP_FREE_SLOTS` | 2 per driven server; `LOOP_CODE_SLOTS` + `LOOP_LEAD_SLOTS` + 2 when code slots are above 1 (`6` at the two-server default, `8` at 4 code slots) | R17 loop driver (`python3 -m harness.drivers.loop`): server-free sessions (code, review, design, spec, curator) at once on this Mac; one is kept for `reviewer:arch`, `implementer:fix` and `lead:build` while there are 2 or more |
| `DELEGATE_IN_LOOP` | `1` | R19's escalation delegate, on by default (Don, 2026-11-25): `lib/classify.jq` routes an `owner:don` ask (`needs-approval`, `plan-review`, `needs-info`) to `delegate:rule` instead of `don`, harnest suite escalations go to `delegate:suite`, and the loop runs them. `0` leaves every ask Don's, as before R19 |
| `DELEGATE_QUIET_HOURS` | `2` | the delegate leaves an ask alone for this many hours after a comment from Don's own session on it ("in Don's session"): he may be working it |
| `DELEGATE_REPLAY_BUDGET_USD` | `100` | R19's replay (`scripts/delegate-replay.py run`): stop before the session that would take the replay's total (every run on disk) past this many dollars |
| `DELEGATE_MODEL` | `claude-opus-5-5` | the escalation delegate's model (R19), by exact id: the replay picked Opus 5.5 over Fable 5.2 (`docs/superpowers/specs/2026-11-25-escalation-delegate-pilot.md`) |
| `DELEGATE_PROVIDER` | `$TESTER_PROVIDER` | the delegate's provider |
| `DELEGATE_BUDGET_USD` | `2` | per-session `--max-budget-usd` for a delegate ruling (the replay's median was $0.16, p90 $0.26) |
| `DELEGATE_EFFORT` | `high` | the delegate's `--effort`, live and in the R19 replay |
| `DELEGATE_SLOTS` | `3` | R19: how many escalation-delegate sessions run at once. A pool of their own beside `LOOP_FREE_SLOTS`, so the delegate never waits for the loops' sessions or holds one up |
| `HARNEST_LOOP_LOG` | unset | set by the loop driver, not by hand: the log a delegate item's sessions write (`logs/delegate.log`) instead of the server's loop log, so the dashboard shows the delegate as a stream of its own |
| `DIGEST_DELEGATE_HOURS` | `24` | how far back `run-digest.sh`'s Delegate rulings section reads `logs/delegate.jsonl` |
| `LOOP_POLL_SECS` | `60` | R17 loop driver: how often it reads the board and runs its housekeeping when nothing wakes it (a session's end, a deploy's end, a rate limit); `logs/loop/state.json` is rewritten at least this often. While nothing runs and only your decisions are left, housekeeping backs off, doubling up to `SLEEP_MAX_SECS`; the board is still read every poll, so a hand-back starts within one |
| `LOOP_HEALTH_SECS` | `30` | R17 loop driver: how often it samples each server's `/api/health` for the card-busy figure in `state.json` |
| `DEPLOY_RETRY_SECS` | `300` | R17 loop driver: after a failed deploy, how long before it tries once more; a second failure parks the waiting verifies and answers with you (`environment`). From the first failure the server's gpu slot stays held (nothing verifies against a head that can't be told) until a deploy succeeds or, after the park, the server passes its preflight again |
| `DEPLOY_VERIFY_SECS` | `90` | R17 loop driver: when `deploy.sh` reports a failure, how long the server's health and head are read again (every 5 s) before it counts as one. If the server passes its preflight at the develop sha the deploy was for, the deploy counts as done (`deploy.sh`'s health loop can race a systemd restart). `0` takes the failure as reported |
| `TESTER_TASK_GAP_SECS` | `5400` | R17 loop driver: least time between two standing-task sessions (the 14-day baseline mean, 5327 s, pooled, rounded up to 15 min); the task also needs lem's gpu slot free and nothing queued for lem |
| `MAX_SESSIONS` | `0` | R17 loop driver: stop starting sessions after this many, then exit once they end; `0` = unlimited (it replaces `MAX_CYCLES`) |
| `--servers` / `--only` / `--once` | every loop server / every queue / off | the R17 loop driver's flags: `--servers lem,mini-ai` picks servers; `--only <queue>[,<queue>]` limits the queues, `--once` runs each ready item once. With more than one server, `SOURCE_DIR`, `PLUGIN_TREE` and `LEAD_TREE` name lem's and the others take their clone suffix (`-mini-ai`), and `DW_URL` is ignored |
| `CASES_PER_SESSION` | 3 or 8 | `run-regression.sh` only; see above |
| `REGRESSION_CASES` | empty (every case) | `run-regression.sh` and the fleet (`python3 -m harness.drivers.fleet`): the case IDs to run, each with the cases its `setup:`/`cleanup:` lines tie it to; the level's prerequisite is not run, and an ID in none of the run's suite files is refused; see above |
| `FALLBACK_MODEL` | unset | `--fallback-model`; must be servable by the role's provider |
| `SESSION_RETRY_PAUSE_SECS` | `30` | a session that ends without a result is retried once; a rejected rate limit instead sleeps the driver until the reset, then runs the session once more |
| `SNAPSHOT_TTL_SECS` | `20` | how long one driver process tree reuses its board snapshot (four `gh issue list` calls) across queues and passes; dropped after every session and every label edit the driver makes, and never used for the re-check right before a session; `0` reads the board fresh every time (`run-release.sh` always does) |
| `RATE_LIMIT_FALLBACK_SECS` | `300` | how long a rejected rate limit sleeps when the event names no reset time (never zero, which would spin) |
| `CO_AUTHOR` / `CO_AUTHOR_EMAIL` | derived | override the commit trailer on suite edits |
| `SLEEP_SECS` / `MAX_CYCLES` | `120` / `0` | pause after an idle cycle; `0` = run forever. `MAX_CYCLES` is `run-loop.sh` only (the R17 driver has `MAX_SESSIONS`) |
| `SLEEP_MAX_SECS` | `1800` | while only issues waiting on your decision are left, each idle sleep doubles up to this (the bash loop), or each housekeeping interval does (the R17 loop); both still read the board every `SLEEP_SECS` / `LOOP_POLL_SECS` and wake on a change |
| `DRAIN` | `0` | `1`: exit at the first cycle boundary where only deferred issues (`parked`, or parked by dw's freeze) are left; issues waiting on you keep it going, under the backoff, as does a feature this loop claimed while its stage is at another loop's tester. The standing task still runs |
| `REGRESSION_NIGHTLY_AT` | empty (off) | an hour, 0-23: once a day, at the first cycle boundary at or after it, the loop runs `run-regression.sh` under its own lock (log `logs/nightly-regression.log`), so drift reaches the loop before a freeze. Held during a freeze. About $68 and 5.5 h at 0.5.0's suite size |
| `REGRESSION_NIGHTLY_LEVEL` | `all` | what the nightly run passes `run-regression.sh`: a level, optionally a suite file |
| `IMPLEMENTER_PROVIDER` / `TESTER_PROVIDER` / `REGRESSION_PROVIDER` | `$PROVIDER` | where each role's model is served |
| `IMPLEMENTER_EFFORT` / `TESTER_EFFORT` / `TRIAGE_EFFORT` / `REGRESSION_EFFORT` / `LEAD_EFFORT` | `$EFFORT` | per-role `--effort`; triage follows the tester's |
| `HARNESS_REPO` | `dkackman/harnest` | this repo: where suite requests and harness proposals are filed |
| `CURATOR_MODEL` / `CURATOR_PROVIDER` | the tester's | the curator's review sessions in `run-loop.sh` |
| `CURATOR_REVIEW_BUDGET_USD` | `3` | per curator review session |
| `REVIEWER_MODEL` / `REVIEWER_PROVIDER` | the tester's | the docs reviewer: verifies `docs-review` fixes (README, non-guide docs) the tester can't observe |
| `REVIEWER_BUDGET_USD` | `2` | per docs review session |
| `LEAD_STAGES_PER_CYCLE` | `1` | stage builds per cycle; one feature in build at a time |
| `LEAD_DESIGN_IN_LOOP` | `1` | `run-loop.sh`: run `lib/features-pass.sh` in a cycle when a design or decompose waits; `0` leaves them to a hand run. The R17 loop (`harness/drivers/loop.py`) honours it too: at `0` it offers no `lead:design` or `lead:decompose` item, which `run-features.sh` (lockless) still runs |
| `LEAD_TREE` | `~/src/dkackman/dw-agent-lead` (`-<target>` on another target) | `lib/features-pass.sh`: the lead's detached worktree at `origin/develop`. The R17 driver keeps one per lead slot instead, `<LEAD_TREE>-s<N>` (`LOOP_LEAD_SLOTS`), of lem's `SOURCE_DIR` whichever server is driven; a hand run (`run-features.sh`) uses `<LEAD_TREE>-hand-s<N>`, so it never resets the live loop's |
| `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS` | `1800000` | how long a headless session waits for a background subagent before it is killed (Claude Code's default is 600 s) |

The standalone drivers have their own knobs:

| var | default | what |
|---|---|---|
| `CURATE_MODEL` / `CURATE_PROVIDER` / `CURATE_EFFORT` | `claude-opus-5-5` / `$PROVIDER` / `$EFFORT` | `run-curate.sh` audit sessions |
| `CURATE_BUDGET_USD` | `6` | per audit session |
| `CURATE_EVERY_DAYS` / `CURATE_FORCE` | `7` / `0` | how often a level is due; `1` audits even if it was curated recently |
| `CURATE_RUNS` | `3` | recent runs of a level in the audit's cost table |
| `COST_PER_CASE_USD` | `0.20` | `scripts/rank-cases.py`: a case run's estimated cost (`est_cost` = runs × this), the measured chunk median per case |
| `MIN_RUNS` / `MIN_SECS` | `4` / `300` | `rank-cases.py --candidates` (the audit's per-case evidence): a case listed has run at least this often, never failed, at a median of at least this many seconds |
| `CURATE_BUDGET_SMOKE` / `_COMPLETE` / `_MODEL_SPECIFIC` / `_SECURITY` | `65 16` / `60 20` / `60 12` / `15 6` | a level's target for one full run: minutes, then USD. `fleet --rotate` fills a slice of an over-budget level up to its minutes |
| `RETRO_MODEL` / `RETRO_PROVIDER` / `RETRO_EFFORT` / `RETRO_BUDGET_USD` | `claude-opus-5-5` / `$PROVIDER` / `$EFFORT` / `5` | `run-retro.sh` |
| `RETRO_OUTCOME_MIN_DAYS` / `RETRO_OUTCOME_DAYS` | `5` / `60` | `run-retro.sh`: an applied `retro:` proposal (closed as completed, no `retro-outcome:` comment yet) is put in front of the retro for a verdict once it has been closed at least this many days, and no longer after this many |
| `DIGEST_MODEL` / `DIGEST_PROVIDER` / `DIGEST_BUDGET_USD` | `claude-sonnet-5-5` / `$PROVIDER` / `1` | `run-digest.sh` |
| `DIGEST_CURATOR_DAYS` | `7` | how far back the digest lists the curator's rulings |
| `BENCH_BUDGET_USD` / `BENCH_JOBS` | `4` / `1` | `run-bench.sh`: per replayed session, and cases run in parallel |
| `TESTER_BENCH_RUNS` / `TESTER_BENCH_MAX_USD` | `3` / `100` | the tester replay bench (`python3 -m harness.drivers.tester_bench`, harnest#432): sessions per case, and a whole-run cap checked before each session against the label's rows |
| `TESTER_BENCH_WATCH_SECS` / `TESTER_BENCH_WATCH_FAILS` | `60` / `3` | the tester bench's watchdog: while a replay session runs, ssh to its server every WATCH_SECS; after WATCH_FAILS failures in a row the session is killed, the server's running and queued jobs are cancelled over HTTP, the row is `server_lost`, and the run stops (exit 4) and restores develop. It saves the run, not the machine: the deny list is what keeps a load like H3 from starting (harnest#438) |
| `TESTER_BENCH_RETIRE_AFTER` | `2` | the tester bench proposes retiring a case when every replay of it, in each of its last this-many bench runs, was undeployable, handed back or incomplete (harnest#438) |
| `HARNEST_BENCH_DENY` | unset (set by the tester bench) | a tester bench replay session's deny list: a read-only copy of `bench/tester-deny.tsv` in the session's work dir, outside the harness copy it works in: `guard.py` refuses a `run_workflow` matching a pattern listed for the session's server (raw arguments and every path in them normalized) or a `save_workflow` of one, and any `rerun_job` there (harnest#438) |
| `TESTER_BENCH_JUDGE_MODEL` / `TESTER_BENCH_JUDGE_BUDGET_USD` | `claude-opus-5-5` / `1` | the tester bench's judge: does a replayed bounce name any defect the real one did; its reason and version (`judge`) go in the row |
| `BENCH_RUN_MAX_USD` | `0` (none); `40` under `scripts/bench-if-stale.sh` | `run-bench.sh`: stop starting cases once the run's label has recorded this much implementer cost. Needs `BENCH_JOBS=1` |
| `BENCH_LABEL` | `<provider>/<model>@<prompt commit>` | the label a run's results are grouped under in `--summary` |
| `BENCH_WORK` / `BENCH_RESCORE` | `$TMPDIR/harnest-bench` / `0` | where replays run; `1` re-scores a kept session without a new one, `judge` re-judges only |
| `JUDGE_MODEL` / `JUDGE_PROVIDER` / `JUDGE_EFFORT` / `JUDGE_BUDGET_USD` | `claude-opus-5-5` / `anthropic` / `high` / `1` | the bench's judge |
| `JUDGE_TIMEOUT_SECS` / `JUDGE_TRIES` | `150` / `3` | bound on each judge try, and how many tries |
| `ADVISORY_PACKAGE` | `diffusers-workflow` | `scripts/file-advisory.sh`: the package a draft security advisory names |
| `DW_PORT` | `8765` | `scripts/testbed.sh stop`: the port whose listener it stops; read on the target host, so set it in that host's environment |
| `LOGS` | `logs/` at the harness root | `scripts/setup-mac-loop.sh` and `scripts/sync-fixtures.sh`: where they keep their state; the tests point it at a temp dir |
| `HARNEST_PROFILE` | `targets/<target>/profile.toml` | the Python drivers (`harness/profile.py`): a profile file to load instead of the target's |
| `HARNEST_ARCH_TOOLS` | `grimp networkx pylint pygount ruff` | `lib/arch_ratchet.py`: the tools the ratchet requires before it measures; the tests narrow it to a stdlib stand-in |

### Models and providers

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
can't be served there:

```sh
PROVIDER=ollama OLLAMA_CONTEXT_TOKENS=65536 \
  IMPLEMENTER_MODEL=gemma4:31b-it-q4_K_M TESTER_MODEL=gemma4:31b-it-q4_K_M ./run-loop.sh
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

## Isolation and permissions

No agent runs with `--dangerously-skip-permissions`. A headless session never prompts: a
call that would have prompted is denied, and the denial comes back to the agent. What
differs by role is what gets approved automatically.

- **Tester and regression agent:** `--permission-mode dontAsk` plus an explicit allowlist
  (`CONSUMER_PERMISSION_FLAGS`). It allows:
  - `mcp__dw__*`, except `delete_model` and `update_diffusers`, which are denied outright;
  - the `dw` skills;
  - `gh issue` and nothing else from `gh`, since `gh api` or `gh repo clone` would expose
    the source;
  - file tools for the suite files and `qa-bible.md`;
  - a few read-only shell helpers.

  There's no `ssh`, `curl`, `python`, or `git` write; the drivers commit suite edits
  themselves. The one gap is that `Read`/`Edit`/`Write` can't be limited by path, so the
  prompts cover it. If a legitimate need is denied, widen the list on purpose.
- **Implementer:** `--permission-mode auto`. Its shell use (`git`, `gh`, `ssh lem`,
  `pytest`, `uv`, …) can't be listed up front, so the classifier approves routine work and
  denies destructive or exfiltrating actions. The classifier's description of the
  environment is [`agent-settings/implementer.json`](agent-settings/implementer.json),
  passed with `--settings`.
- **Feature lead, design and decompose:** `dontAsk` plus `LEAD_DESIGN_PERMISSION_FLAGS`:
  read-only source, read-only git, read-only `dw`, `gh issue`, `WebFetch`, and writes only
  to /tmp and to its own plan comment. Its builds and close-outs use the implementer's
  flags.

**Guard hooks.** A `PreToolUse` hook,
[`agent-settings/hooks/guard.py`](agent-settings/hooks/guard.py), refuses the protocol
violations that are cheap to spot on a command line, at the moment of the call. The agent
gets the reason back and can correct itself, rather than the audit finding it later.
- The implementer can't close an issue as `completed`, add `status:verified`, lift an
  `owner:don`/`status:needs-approval` park, push to `master`, or force-push.
- The implementer can't hand off (`status:fixed-pending-verify`) with uncommitted changes,
  with `ruff` failing on files it changed, with the UI's `check`/`lint`/`test` failing when
  it changed `ui/`, or with a test failing that passed on `develop`
  when the session began. The driver exports that commit as `HARNEST_BASE_COMMIT`.
- The tester and regression agent can't close as `completed` or add `status:verified` in a
  session that has made no `mcp__dw__*` call.
- No role can add an `owner:*` label without removing one in the same command.

The hook is wired through `agent-settings/implementer.json` and
`guard_settings consumer` (`providers.sh`). It matches command text, so it catches mistakes, not a
determined workaround; the audit is still the backstop.

**What sessions don't get.** Every session runs with `--setting-sources project,local` and
`CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, so no user-level plugins, hooks, memory or MCP servers
reach an unattended agent. `--tools` limits each role to the built-in tools it uses.
`--mcp-config` together with `--strict-mcp-config` gives each role only the `dw` server,
with no account-level connectors. The tester and regression agent load the `dw` plugin
with `--plugin-dir` from `PLUGIN_TREE`, which the driver resets to `origin/develop` (the
commit `lem` runs) before every tester pass. A skill fix is therefore testable in the cycle
it merges.

That leaves two deploy paths, and the implementer says which one a fix used:
- **Server code:** merge to `develop`, then deploy `develop` on `lem`.
- **Plugin or skill changes:** merge to `develop` and push, with no restart needed.

## Watching

Everything streams to the terminal and to `logs/loop.log`, prefixed by session:
`[implementer:triage]`, `[implementer:#145]`, `[tester:#145]`, `[tester:task]`,
`[tester:closures]`, `[regression:smoke.2]`, `[regression:smoke.sweep]`,
`[lead:#N]`, `[curator:harnest#N]`. Each role also has its own `.log` and a `.jsonl` of the
raw events.

- `grep usage: logs/loop.log`: one line per session, with turns, duration, cost, peak
  context and token totals. Each session also logs a `model:` line with the resolved id.
- `grep '\[audit\]' logs/loop.log`: drift from the protocol, checked after each session.
  It flags an open issue without exactly one `owner:*` label, a `completed` close by
  anyone but the tester, an issue a session left stranded, and a suite commit that removed
  lines. The audit only logs; it repairs nothing.
- `logs/progress.tsv`: the no-progress ledger. An issue that sessions leave unchanged
  `NO_PROGRESS_PARK_AFTER` times in a row (a `progress:` comment citing a new commit SHA is a change) is parked with Don instead of re-run.
- After every cycle, the driver prints a status board with one line per open issue:
  number, status, owner and title. The title is marked `[lem]` or `[mini-ai]` with the loop
  that holds the issue (its own claim, else its feature's) and `(parked) ` on a parked issue.
- `python3 dashboard/serve.py` (port 8780, or `--port`/`DASHBOARD_PORT`), then open
  http://127.0.0.1:8780. It's a local page, served from this machine only, that
  refreshes every few seconds. It only reads, except for its Controls (below). `--host 0.0.0.0` shares it on the LAN
  (`http://<this-mac>.local:8780`). Whatever it binds to, it answers only loopback,
  private-range and link-local clients, and only an IP, `localhost` or `.local` in the
  `Host` header, so a port-forward can't publish it and a web page can't reach it through
  DNS rebinding. It shows, most current first:
  - in the header, shared by both pages (`/`, the loop, and `/regression`): tabs between
    the two pages, the page's one-line state, this run's cost and a chip per running driver
    (pid, args and uptime in its tooltip), plus any stop flag, and the Controls button;
  - **Now**: every place work runs, as lanes: each GPU server's slot beside this Mac's code,
    lead, review and delegate lanes. A busy slot names its session, model, time, cost so far
    and its last tool call (what it last said in the tooltip); each lane's foot says what waits
    for it. A GPU lane shows its deploy only when that is news (deploying, failed, behind
    develop). Below them, recent landings and held issues;
  - what needs you, each linked to GitHub: `owner:don` issues on both repos, `harness`
    proposals awaiting approval, and draft security advisories. It re-checks once the loops
    have been quiet 20 s after a session starts or ends (at most once a minute, at least every
    5 min), backs off 15 min if GitHub answers with a rate limit, and a new item shows in
    Events. Grouped by repo, urgent labels first; parked issues and those waiting on an
    open blocker are hidden behind a "show" link;
  - beside it, the **Board**: this run's open, closed, spend, cost per close and sessions,
    and a burn-up of the ticket board after each cycle;
  - a release's gate log, while one is running;
  - **Sessions**, one tab per log (this Mac, then each target a driver holds): recent
    sessions with their cost; a GPU target's tab adds its current or last session's turns,
    context and last tool call, and, while `run-loop.sh` holds its lock, that run's burn-up;
  - folded, one line until opened (the choice is remembered): **GPU servers & pools**
    (deployed and develop SHAs, deploy history, GPU busy sparklines and 24 h figures, cards,
    pool use);
  - a live tail of any file in `logs/`, with a filter;
  - **Controls**, the same panel from the header button on both pages: start the loop (which servers, drain) and stop it (graceful
    or now), through `scripts/loop.zsh`; start a regression fleet run (level, servers,
    rotate, or a list of case IDs) and stop it with `kill -TERM`. A fleet run refuses to start
    while another regression run is up or another driver holds a chosen server's lock.

  It reads files and `ps`, plus read-only `gh` for that list: no ssh, no lock. The
  controls (`dashboard/control.py`) are the one part that acts, and only for a browser
  on this Mac: a loopback client using `127.0.0.1`, `[::1]` or `localhost`. A LAN viewer
  never sees them. That browser must also have opened the unlock link once:
  `scripts/loop.zsh dashboard` and `status` print it from the key file
  (`http://127.0.0.1:8780/unlock?key=…`). The link sets an HttpOnly, SameSite=Strict
  cookie. The key is in `logs/.dashboard-key` (0600) and survives restarts; delete the file
  and restart the dashboard to rotate it, which locks every browser out. The cookie is what
  stops a proxy or tunnel on this Mac (nginx, ngrok, cloudflared) from handing the controls
  to whoever reaches it: such a proxy makes every request look local. Without the cookie,
  the Controls button opens a "locked" note. The link is printed only to a terminal, never into
  the controls' own output or log. Browsers send `127.0.0.1` cookies to every port on
  it, so another local service could see the cookie; it would be running as you, and so
  could read the key file anyway. Each POST must also carry the page's per-process token,
  `Content-Type: application/json` and a same-origin `Origin`, so another web page can't
  forge one (CSRF). Every option is checked against `targets/dw/profile.toml` (server and
  level names, the case-ID pattern) before a fixed argv runs, with no shell. Stop signals
  only drivers in this checkout that the dashboard's own scan found. The page refuses to
  be framed. Every action, refusals included, is a line in `logs/dashboard-control.log`;
  a fleet run's output goes to `logs/fleet.stdout`. A dashboard started before this
  change has no controls until it is restarted.

  <img width="965" height="832" alt="The dashboard during the 0.5.0 release gates: the release and regression drivers running, lem's current regression session, the Mac loop idle, and the gate log" src="https://github.com/user-attachments/assets/f5ad647f-b65c-48b3-8e7b-cd1de3d57441" />

## Layout

```
run-loop.sh                         the cycle: implementer, feature lead builds, tester, curator review
run-regression.sh                   regression driver
run-features.sh                     feature lead: design and decompose by hand (the loop driver, lockless: beside a live loop)
lib/features-pass.sh                the design/decompose pass the loop's features items run
run-bench.sh                        replay benchmark of the implementer (offline)
run-curate.sh                       suite curation audit: one proposal issue per level
run-retro.sh                        retro: evidenced harness proposals, filed on this repo
run-digest.sh                       one-line-per-issue digest of the owner:don queue
dashboard/                          local dashboard of running drivers and logs (serve.py), with loop and fleet controls (control.py; the two pages share ui.css and ui.js)
contract/                           script-run regression cases and their MCP client
bench/                              benchmark cases, replay note, results (see bench/README.md)
providers.sh                        provider table and shared helpers (isolation, permissions, logging, audits, queues)
lib/classify.jq                     the ticket protocol's state machine: issue -> queue
measure-base-ctx.sh                 measures turn-1 context for a flag set
agent-settings/implementer.json     auto-mode classifier's picture of the implementer's environment, plus its guard hook
agent-settings/hooks/guard.py       the guard (protocol invariants and the hand-off gate)
agents/                           role prompts; the drivers build each session's from parts (role_prompt)
  implementer/                      core.md + fix.md or triage.md
  tester/                           core.md + verify/handoff/answer/closures/task/spec.md, cases.md, standing-task.md
  lead/                             core.md + design/decompose/build/closeout.md
  regression/                       core.md + run-cases.md + chunk.md or sweep.md
  curator/                          suite curator: audit (run-curate.sh), review (run-loop.sh)
  RETRO.agent.md                    retro role
regression-suite-{smoke,complete,model-specific,security}.md
regression-perf/                    append-only per-case metric history (JSONL)
HARNESS-ROADMAP.md                  planned evolution of the harness
CLAUDE.md                           notes for Claude Code sessions working on this repo
tools/ui-check/                     the tester's fixed web-UI runner (ui-check.mjs, playwright-core)
qa-bible.md                         tester's memory across cycles (gitignored)
logs/                               session output (gitignored)
```

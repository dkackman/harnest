# R17 phase 1b: the Python passes, and parallel code sessions

Status: design, 2026-12-04. Not built. Builds on
`docs/superpowers/specs/2026-11-18-loop-scheduler-design.md` (phase 1) and the R17 follow-ups in
`HARNESS-ROADMAP.md`. Phase 1b's smaller items are already done (live `cost_so_far`, the
standing-task clock, `run-features.sh` as a lockless wrapper, the driver's exit races).

## Why

Two goals, one piece of work.

1. **Retire the bash loop.** Every item the R17 driver starts is still `lib/run-item.sh`, which
   sources all of `run-loop.sh` (1,673 lines) and `providers.sh` (2,052) to run one pass. Two
   languages for one loop make every change twice the work, and a bash driver can't be edited
   while it runs (it resumes at a stale byte offset).
2. **Get more work through when the GPU isn't the limit.** Don wants more parallelism wherever
   the GPU doesn't constrain it: several code sessions at once, several reviews and gradings,
   using this Mac's CPU (12 cores, 24 GB). The agents already run here. Only GPU jobs run on lem
   and mini-ai.

### What the R17 loop's own logs say (2026-11-22 to 12-04)

From `logs/loop.log` and `logs/loop.mini-ai.log`: 104.6 driver-hours on lem, 14.8 on mini-ai.

| | lem | mini-ai |
|---|---|---|
| GPU slot busy | **16.6%** | 8.4% |
| code slot (`src:S`) busy | **58.4%** | 37.6% |
| GPU idle while a code session ran | **46.6%** of driver time | 31.9% |
| code sessions that started within 2 min of the previous one ending | **217 of 264** | 25 of 37 |
| `free` pool, every session holding it | busy 59.7%, at most 3 at once (0.2 h at 3), cap 3–4 | at most 2 |
| deploys | 152, median 11 s, p90 16 s, 39 min in total | |

Where the hours went on lem: `lead:build` 34.1 h (113 sessions), `implementer:fix` 23.3 h (113),
`tester:verify` 15.1 h (193), everything else under 4 h each.

Reading:
- **The code slot is the bottleneck.** It is busy most of the time, a new code session almost
  always starts the moment the last one ends (work was queued behind it), and for nearly half
  the time the GPU sits idle while one code session runs. Code throughput feeds the GPU, so
  more of it should raise GPU use, not just queue in front of it.
- **The `free` pool is not.** It never stayed at its cap. `LOOP_FREE_SLOTS` keeps its default
  until code sessions multiply (see "Free slots").
- **Deploys are cheap** (Don: usually 10–20 s; measured median 11 s). More merges mean more
  deploys, which is acceptable. The deploy gate already coalesces waiting verifies.

## Goals, non-goals, anti-goals

Goals:
- N code sessions at once (`implementer:fix`, `lead:build`, `lead:closeout`) from one pool on this
  Mac, each in its own dw worktree, landing on `develop` safely.
- Analysis and code freed from backend and server separation (section 0): only GPU sessions,
  deploys and repros are tied to a server.
- Every item pass in Python behind `Runner.start`; `run-loop.sh` and `lib/run-item.sh` deleted.
- The dashboard shows the new shape: each code slot, what is waiting for one and for how long,
  what landed, and how busy each resource is.

Non-goals:
- More GPU concurrency (phase 2, a second GPU slot on lem, is separate).
- Running agents on lem or mini-ai.
- Porting the standalone drivers (`run-regression.sh` is already ported; `run-release.sh`,
  `run-curate.sh`, `run-digest.sh` stay bash and keep `providers.sh`).

Anti-goals (a failure even if it works):
- A broken `develop`: two fixes that each pass alone, landed together, and nobody ran the tests
  on the combination.
- The tester's independence weakened in any way (it still never reads source; the implementer
  still never verifies its own work).
- Code sessions starving the GPU of deploys or of verifies (watched, not prevented: see "Repros").

## Approaches to landing (the merge question)

Parallel code sessions all end on `develop`. Three ways to make that safe:

**A. Git's own fast-forward rule, with the gate on the push (recommended).** Each code session
works in its own worktree. It merges `origin/develop` into its branch and pushes `develop`, as
today. `git push` to `develop` is atomic and refuses a non-fast-forward, so two sessions can never
both land on a stale `develop`: the second is refused and must fetch, merge and push again. The
guard moves the hand-off gate (no new pytest failures or ruff findings, the UI checks) onto the
**push to `develop`**, so the tree that lands is the tree that was tested, including everything
another session landed first. A refused push means a new merge, a new tree and a new gate run.
- For: smallest change to the agents' protocol (they already merge and push `develop`); git is
  the lock; no driver-side merge machinery; a conflict is resolved by the agent that has the
  context.
- Against: the pytest run moves to the push, so a session that keeps losing the race reruns it
  (bounded: pushes are minutes apart, see the figures). The gate's stamp (per tree and base)
  already makes a repeat on the same tree free.

**B. A driver-owned landing queue.** Sessions push only their branch. The driver lands branches
one at a time under a lock (merge, run the gate, push), as it lands suite trees today
(`suite_tree`, `SuiteLock`). Conflicts bounce to the session's issue.
- For: one place sees every landing; easy to show on the dashboard.
- Against: the agent loses the conflict to a driver that has no context, so a conflict costs a
  whole new session; the gate runs in the driver, outside the guard; a bigger protocol change for
  every code role.

**C. A full clone per slot.** No worktrees: N independent clones of dw, each with its own venv.
- For: no shared state at all.
- Against: N copies of a multi-GB venv (torch); N times the disk and setup; clones drift.

**Recommendation: A**, with B's visibility added by the driver reading what landed (below).

## Design

### 0. Analysis and code are server-free (Don, 2026-12-04)

Every session but the tester's GPU sessions runs on this Mac. What each needs from a server:

| Session | Runs | Needs a server for |
|---|---|---|
| triage, `implementer:fix` | the Mac | an optional repro: ssh logs and MCP calls on the server the issue's backend names |
| `lead:build`, `lead:closeout` | the Mac | nothing (pytest and ruff here; subagents may not use ssh or MCP) |
| `lead:design`, `lead:decompose`, `tester:spec`, the reviews, the delegate, the curator | the Mac | nothing |
| `tester:verify`, `answer`, `task`, `closures`, the nightly | the server's GPU | its deployed `develop` |

Today `lib/classify.jq`'s target filter holds a `backend:cuda` triage, fix, spec, build or close-out
for lem's code slot, and any claimed design, decompose or review for the claiming loop, though
none of them runs there. New rule: **a server-free session runs on any code or free slot,
whatever the issue's backend or claim.** What stays per server:
- the GPU sessions and the deploy;
- the claim (`target:<server>`), which now means only *where the issue is deployed and verified*
  (so a feature's stages still verify on one server, and `verified-on:` keeps its meaning);
- the repro: a fix session's `DW_URL`/ssh target is the server its backend names (lem for
  `backend:cuda` and anything H3), not the slot it runs in. If that server isn't driven now, the
  session works from the code, the logs it can read and the tests, and says so in its hand-off;
  the verify waits for the server as it does today.

Consequences:
- **One code pool on the Mac**, not one per server: `src` stops being `src:<server>` and becomes
  `loop_code_slots` units (a driver setting, default 1; start at 4 on this 12-core Mac). Every
  code session draws from it, whichever server will verify it.
- **One source checkout** as the worktree base. The per-target clones (`dw-agent`,
  `dw-agent-mini-ai`) existed so two bash loops never shared a tree; one driver with per-session
  worktrees doesn't need them. Both are the same repo on the same `develop`.
- `classify.jq`'s target post-filter splits in two: GPU queues keep the claim and backend rules;
  server-free queues drop them (a claim still decides where the result is verified). The board
  routing in `harness/board.py` (`LEAD_ANY`, `SHARED`) folds into "server-free: any slot".
- A claim is still taken when work starts (the spec session claims a feature, a fix claims its
  issue), so the verify has a home; it no longer limits where the code is written.

### 1. Code slots and worktrees

- The code pool (section 0) has `loop_code_slots` units, default 1, so nothing changes until it's
  raised. Start at 4.
- Each code item gets its own worktree of the one source checkout,
  `<SOURCE_DIR>-code-<slot>`, made from `origin/develop` before it starts and removed when it
  ends, as reviewer trees are today (`OWN_TREE`, `drop_own_tree`). `HARNEST_BASE_COMMIT` is that
  `origin/develop`, so the gate compares against what this session started from.
- **The environment is shared, not copied.** The worktree links the checkout's `venv/` and
  `ui/node_modules/` (both gitignored). The risk: dw is an editable install, and an editable
  finder can resolve `import dw` to the main checkout instead of the worktree. **Spike first**
  (task 1 of the plan): in a worktree, `venv/bin/python -c 'import dw; print(dw.__file__)'` and a
  pytest run must load the worktree's `dw`. If they don't, fall back in this order: run pytest with
  `PYTHONPATH=<worktree>` and `-p no:cacheprovider` from the worktree (sys.path beats the editable
  finder); else one venv per slot, made once by `uv` with `--link-mode=copy` disabled
  (hard links, cheap), and reused across sessions.
  **Spike result, confirmed 2026-12-04:** `PYTHONPATH=<worktree>` resolves `dw` to the worktree
  (`/private/tmp/dw-spike/dw/__init__.py`, with `venv` symlinked); the gate already relies on it for its base tree.
- `SOURCE_DIR` itself becomes the base every worktree is made from, and no session works in it.
- Triage's `batch with` keeps two sessions off one root cause today only because there is one
  code slot: a fix session also works every issue its `triage: batch with #a, #b` comment names,
  but the driver's busy set holds only each running item's own issue. **Builder's call,
  recorded:** when the driver starts an `implementer:fix` item, it reads that issue's latest
  `triage:` comment (one `gh` call) and adds every batch member to the busy set until the item
  ends. No label change, no classifier change.
- The scheduler never runs two code items on the same issue or the same feature's stages at once
  (the one-session-per-issue rule, widened to "per feature" for `lead:build`), so a feature's
  stages still build in order.
- **Builds (Don, 2026-12-04):** at most **2 features in build at once**, and `lead:build` never
  takes the last free code unit, so a fix can always start. This replaces `run-loop.sh`'s "one
  feature in build at a time" (which held only because there was one code slot). A bounce stays
  attributable: each stage's hand-off names its commit, and the tester verifies one stage.
- **Repros (Don, 2026-12-04): allowed, and measured.** A fix session may still reproduce over MCP
  on the server its backend names; dw queues the jobs, one per GPU. The dashboard shows the
  card's busy share from any source (the existing health sample) beside how long verifies waited
  for the GPU, so repro contention is visible. Revisit only if verifies visibly wait on repros.

### 2. Landing: the gate on the push to `develop` (approach A)

- `guard.py`: `git push` whose refspec updates `develop` (any spelling: `develop`, `HEAD:develop`,
  `refs/heads/develop`, `+`-less) runs `handoff_gate` on the tree being pushed. A denial says
  what failed and that nothing landed. The gate on the `status:fixed-pending-verify` label stays,
  and is free when the pushed tree already passed (the stamp).
- The implementer's and the lead's build prompts: "merge `origin/develop` into your branch, then
  push `develop`; if the push is refused as non-fast-forward, another session landed first:
  fetch, merge again, resolve any conflict, and push again (the gate reruns on the new tree)".
  One rule, in each role's core, stated once.
- After three refused pushes in one session, stop and hand back with a comment: a hot file is
  better serialized than fought over (the next session starts from the new `develop`).
- **The gate's base on a push is the `develop` it lands on** (builder's call, recorded): the
  current `origin/develop` tip, which a fast-forward push has as an ancestor, not the session's
  start commit. A fixed start base would count failures already on the newer `develop` (Don's
  pushes, PR merges) against this session, so a session could never land. The base's own pytest
  run is cached per base commit in the checkout's **common** git dir (`git rev-parse
  --git-common-dir`), so every worktree shares it: one base run per `develop` head, not per
  session. `HARNEST_BASE_COMMIT` keeps meaning the session's start, for the label gate only.
- **Refused pushes are counted by the driver**, from the session's raw stream (the same file
  `harness/live_cost.py` reads): each Bash tool result containing `! [rejected]` and
  `(non-fast-forward)` or `(fetch first)` for `develop` counts one. The guard can't count them (a
  pre-tool hook never sees the result).
- **A session that stopped after three refusals** leaves its branch pushed and comments `landing:
  stopped after 3 refused pushes, branch <b>`. The issue keeps its labels (it is still ready), and
  the driver holds it until `origin/develop` moves past the head it last saw refused, so it is not
  re-offered straight into the same race. The dashboard lists it (below).

### 3. Deploys

Unchanged in mechanism: the driver deploys `develop` between GPU sessions and coalesces the
verifies waiting on it. With more merges, a verify may find `develop` moved again before its
deploy starts. The gate already deploys the newest `develop` once for everything waiting; at
11 s a deploy, no batching window is needed. Measure deploys per hour and GPU time lost to them
on the dashboard (below); revisit only if deploys exceed a few percent of GPU time.

### 4. Free slots

A code session holds a `free` unit as well as a code unit. The default `LOOP_FREE_SLOTS` becomes
`loop_code_slots + 2` (6 at 4 code slots), keeping room for reviews, spec and design beside full
code slots, and the existing reserve for GPU feeders. An explicit `LOOP_FREE_SLOTS` still wins.
Today's default (2 per driven server) stays until `loop_code_slots` is raised: the figures show the
pool never stayed at its cap.

### 5. Porting the passes (the rest of 1b)

Order, each behind `Runner.start` (the seam phase 1a left), with its `run-loop.sh` scenarios in
`tests/test-drivers.sh` moved to `tests/test-loop-py.sh` as it lands:

1. **The code passes:** `implementer:fix` (with triage and unstrand), `lead:build`,
   `lead:closeout`. Built for worktrees from the start; this is where parallelism comes from.
2. Then section 0 (server-free analysis and code: the classifier split, one code pool, one
   source checkout), raise `loop_code_slots` to 4, and watch a week.
3. The tester's passes (`tester:verify`, `answer`, `spec`, `handoff`, `closures`, `task`).
4. The reviewers, the delegate, the curator, the features pass (`lib/features-pass.sh`).
5. Housekeeping (park-external, unpark, consolidation) and the `labels` pass.
6. Delete `run-loop.sh` and `lib/run-item.sh`, and every `providers.sh` function only they used
   (`tests/test-lint.sh` can list the orphans). `providers.sh` keeps what the standalone drivers
   use.

Each ported pass keeps its prompt assembly (`role_prompt`, `target_note`), session flags, audit
(`audit_issue`), ledger and progress note, using the Python equivalents that already exist in
`harness/` (`session.py`, `stream.py`, `prompts.py`, `deploy.py`) and adding the rest
(`issue_context`, `issue_fingerprint`, `note_progress`, `claim_issue`).

A pass ported to Python must behave as its bash pass did, scenario for scenario: port the
scenario first, see it fail against a stub, then port the pass (the R8 parity approach,
`tests/py/test_parity.py`).

### 6. The dashboard

The loop card (`dashboard/index.html`, from `logs/loop/state.json`) changes in four places:

1. **Code slots.** The code pool is shared, so it moves to the card's shared section: rows
   `code 1..N`, each with the session's label, issue, model, run time, `cost_so_far`, its branch,
   and the server it will verify on. An idle unit shows idle, as now.
2. **Waiting for a code slot.** How many ready code items are waiting, and the oldest wait
   (`state.json` gains `waiting: {queue: [{issue, since}]}`, from the scheduler).
   This is the number that says whether N is right.
3. **Landing.** Per server: `develop` head, the last few landings (issue, session, when, how many
   refused pushes it took), and any session that stopped after three refused pushes. The driver
   reads landings from `origin/develop` after each code item ends (its merge commit or its
   branch head reaching `develop`), so nothing depends on the agent reporting it.
4. **Utilization.** Over the last 24 h: per server, GPU busy (the loop's slot, and the card's
   busy share from any source, repros included), the median time a ready verify waited for the
   GPU, and deploys with the GPU time they took; for the shared pools, code units in use (average) and free-pool use. `loop_state`
   already keeps a GPU series; it gains the same for the code and free pools. The figures in "Why" are the baseline, and
   the dashboard shows the live number beside it.

`state.json` stays one file with the same top-level shape; the dashboard ignores keys it doesn't
know, so it can ship before or after the driver changes.

## Measures (done when)

- lem GPU busy above the 16.6% baseline, with cost per closed issue not up (the R17 target).
- Median wait for a code slot under 10 minutes at `loop_code_slots = 4`.
- A `backend:cuda` or H3 triage, fix, spec or build starts while lem's GPU is busy or lem isn't
  driven (section 0).
- No `develop` breakage from a landing: the nightly regression and the next session's gate see no
  failure that two landings caused together.
- Refused pushes per landing under 0.5 on average; any session stopped after three is looked at.
- `run-loop.sh` and `lib/run-item.sh` deleted, and `tests/run.sh` green without them.

## Left to the builder

- The exact `state.json` keys (`waiting`, `landings`, the series), within the shape above.
- How the guard recognizes a push to `develop` across git's refspec spellings (test them all).
- The worktree path layout and cleanup on a crashed session (the suite trees' `make()` reclaiming
  a stranded tree is the model).
- Whether `lead:closeout` needs its own worktree at all (it makes at most a docs commit); it may
  stay on one shared unit.

# R18 stage 2: split dw clones, so `AGENT_USERS=all` can run

Status: approved by Don (2026-12-17), loop only. Built on branch `r18-split-clones`; pending merge and rollout (`docs/harness/agent-users.md` step 14). Unblocks harnest#453 option 3 and the R18 plan's
Task 9 step 2. Background: `docs/superpowers/specs/2026-12-14-r18-agent-users.md`, runbook
`docs/harness/agent-users.md`.

## Intent

Don asked (2026-12-17) to move every agent role to its own macOS user. Since 2026-12-14 the
consumer roles have run as `harnest-tester`, with no change in bounce rate (28% → 31%, 60 vs 35
hand-offs; within noise). The code roles (implementer, lead, reviewer, delegate, curator, retro,
release) still run as `don`. While they do, a code session can write anything Don can: the bench
ledgers, `tester-entries.tsv`, his gh config, his ssh keys. The guard only matches names, so that
part of #453 stays open. `AGENT_USERS=all` closes it at the OS.

`all` is already wired in `agent_user.py` (code roles → `harnest-agent`) and in
`profile.clone_dir` (clones move under `AGENT_ROOT/clones`). It cannot be switched on: the code
sessions commit in worktrees of the dw source clone, so `harnest-agent` must write that clone's
`.git`. The driver, as Don, runs git, pip and npm there and runs that clone's venv. An agent that
plants `core.fsmonitor`, a hook, `core.sshCommand`, a build backend or a venv shim would have
Don's next driver call run it as Don. The suite trees had this same escalation, twice, and fixed
it with `gitops.pinned`. That pin can't work here, because the agent has to write the gitdir to
commit.

## Invariant

**At `all`, Don's processes never run git, pip, npm or a Python/Node binary inside a tree that
`harnest-agent` can write, and never execute files from one.** Reading plain files there (logs,
stream output) is fine. Anything the driver learns from git comes from a repository only Don can
write.

## Goals

- `AGENT_USERS=all` runs the Python loop (`harness.drivers.loop`) end to end: implementer:fix,
  lead:build/closeout/design/decompose, reviewer, delegate, curator, retro, and housekeeping.
- Below `all` (`0`, `consumer`) the behaviour and paths are unchanged.
- Every new rule is a test that fails before its fix. One real two-user test covers a code
  session's make → commit → push → land → remove cycle (the suite-tree work has one already).

## Non-goals

- Regression stays at `AGENT_USERS=0` (Don's call, 2026-12-14; it needs per-lane suite trees).
- The bash rollback loop (`run-loop.sh` standalone) and `run-regression.sh` keep refusing
  anything but `0`. Their bash twins are not ported.
- `run-release.sh`, `run-bench.sh` and `scripts/delegate-replay.py` are tools Don starts by hand.
  At `all` they refuse to start (as `run-loop.sh` does) until a later stage ports them. They keep
  working at `0` and `consumer`.

## Anti-goals

- A change that makes Don's git *trust* an agent-written repo (`safe.directory` for Don, or
  pinning around an agent-writable gitdir).
- Any loss of what the driver can check today: landing counts, deploy gating, the arch
  ratchet. A forged ref in the agent's clone must not change a driver decision.

## Approaches considered

1. **Split clones (chosen by Don, 2026-12-17).** Per server, an *agent clone* owned by
   `harnest-agent`, where every working tree and venv lives and every operation runs as the
   agent, and a *driver mirror* owned by Don and fetched only from GitHub, which every driver
   decision reads. No repository is shared.
2. **Run-as only.** One agent-owned clone; every driver git call goes through `sudo -u
   harnest-agent`. Fewer paths and no second clone, but the driver then reads refs the agent
   controls. A forged `refs/remotes/origin/develop` could steer deploy gating and the landing
   count. Rejected for the decision-making reads; kept for the operations that *make* trees.
3. **Pin Don's git around the shared clone** (the suite-tree fix). Not possible: the agent
   must write the gitdir to commit, and git always reads a repository's own config.

## Design

### Two clones per server

| | agent clone | driver mirror |
|---|---|---|
| Path | `AGENT_ROOT/clones/dw-agent<sfx>` (today's `clone_dir` at `all`) | `AGENT_ROOT/mirror/dw<sfx>.git`, bare, `don:staff 0700` |
| Owner | `harnest-agent:harnest-code`; Don reads it through the group | Don; agents can't list it |
| Holds | worktrees (code, lead, reviewer, delegate, plugin), `venv`, `ui/node_modules` | refs and objects only |
| Who runs git there | `harnest-agent`, always, through one helper | Don |
| Fetched from | GitHub, by the agent | GitHub, by Don (`fetch --prune`) |

Below `all`, both names resolve to today's single clone, so nothing changes.

**The original clones (`~/src/dkackman/dw-agent*`) stay, Don's, for good** (my call). They
serve what runs at `0` beside an `all` loop: the nightly regression and the hand-run tools
(release, `run-bench.sh`, the replays, the launchd bench). Each of those already fetches before
it reads, so nothing else has to keep them current. When the loop forces `AGENT_USERS=0` for
the nightly, it also hands it `SOURCE_DIR`/`PLUGIN_TREE` for the original clones, not
`srv.source_dir`. Otherwise run-regression.sh's `refresh_plugin_tree` would run as Don in the
agent clone.

### One helper for "do this in the agent clone"

`harness/agent_clone.py` (new), which reuses `agent_user.wrap`:

- `run(argv, cwd, role="implementer", timeout)` runs argv as `AGENT_USER_CODE` through
  `sudo -n -u … agent-exec`, with a fixed env (no `GIT_*`, no `PYTHON*`). Below `all` it runs it
  as Don, unchanged. The output is returned as text and treated as data, never executed.
- `git(*args, cwd)` is `run(["git", *args])`.

Every [a]/[b]/[c] call the inventory lists against a working tree moves onto it:

- `code_tree.make/remove`: fetch, `worktree add/remove/prune`, the venv and node_modules links.
- `gitops.refresh_plugin_tree`, when called on an agent clone: reviewer, delegate, and lead trees.
- `loop.follow_develop`: `status`, `checkout --detach`.
- `loop.sweep_code_trees`, `drop_own_tree`.
- `arch_tools.ensure_arch_tools`: `pip install -e`, `npm ci`, the stamps. The ratchet's `ready`
  probe also runs the venv's python, so it goes too.
- `consolidation_pass`: runs `SOURCE_DIR/venv/bin/python scripts/arch_report.py`. It runs as the
  agent, and Don reads only the report file it writes.

### The mirror answers every driver decision

These read the mirror, never the agent clone:

- `loop.read_develop`
- deploy gating (`deploy_policy._newest_match`, `is_ancestor`, `server_paths_changed`)
- `landing.landed`: fetch the mirror first, then `log base..origin/develop`. Today it relies on
  the session's fetch updating the shared refs.
- A code tree's base (`code_tree.make`'s `Tree.base`, which feeds `HARNEST_BASE_COMMIT`, the
  landing range and the arch-review range): fetch the mirror, read `origin/<branch>` there, then
  have the agent make its worktree **at that sha**. The agent's own refs never name the base.
- `passes/code.py arch_review_after` (whether the architecture review is queued): the fetch, the
  new develop tip and the `diff --name-only` run in the mirror, not in the code tree.
- `lib/freeze.py` / `dw_frozen`
- `plugin_export.refresh`: `git archive` from the mirror. The tester export is data, and it never
  touches the agent clone.
- (Plan note, 2026-12-17: the tester bench, `bench/*snapshot.py`, release, `run-bench.sh` and
  the replays already resolve Don's `~/src` clones, not `clone_dir`, so they stay there
  unchanged.)

Refs in the mirror move only by Don's own `fetch` from GitHub, so nothing the agent writes
changes a driver decision.

### Setup and boundary

- `scripts/agent-root-setup.sh`: at `all`, makes the mirrors (`git clone --bare`, Don-owned
  0700). It hands the agent clones to `harnest-agent` (`chown -R`, via sudo, so Don keeps group
  read) and has the agent build its own venv (`python -m venv`, `pip install -e .[dev]`, as the
  agent). Safe to run again.
- `scripts/r18-boundary-check.sh harnest-agent` gains probes:
  - refused: writing the mirror;
  - works: committing in a fresh worktree of its clone;
  - Don's side: no `safe.directory` entry for `AGENT_ROOT/clones` in Don's global git config
    (the check fails if there is one).
- **Bash the Python loop reaches.** `lib/run-item.sh` sources `run-loop.sh` and `providers.sh` in
  item mode as Don, so these are in scope (my call), with one bash entry point,
  `agent_clone_run` in `providers.sh` (it calls `python3 -m harness.agent_clone`, so the rule lives
  in one place):
  - `consolidation_pass` (housekeeping): runs the venv's python as the agent;
  - `reviewer_pass` / `delegate_pass`: their `git -C "$PLUGIN_TREE" log/rev-parse` for the prompt
    go through the mirror, at the tree's recorded sha;
  - `features_pass`: its unconditional `dw_frozen` reads the mirror. Its `refresh_plugin_tree`
    is not reached from the loop, which always passes `HARNEST_LEAD_TREE`; at `all` it refuses
    rather than run;
  - `plugin_loaded`: reads `.export-commit`, or the tree's sha from the mirror.

  The standalone-only bash paths (`run-loop.sh` main, `set_base_commit`, the bash
  `arch_review_after`, `check_target_on_develop`) stay unreachable at `all`: run-loop.sh refuses
  any mode but `0`.
- `tests/test-lint.sh` gains a rule: no `git(`/`subprocess` with `-C` on `code_src`,
  `source_dir` or a tree path outside `agent_clone.py`, in the files the loop runs. This keeps a
  new call from slipping back.

### Rollout

1. Land it with `all` still off. `consumer` behaviour must be unchanged, and the full suite plus
   the two-user test must pass.
2. Run the setup script, then the boundary check for both users.
3. `AGENT_USERS=all scripts/loop.zsh restart`. Check the first code session: `pgrep -U
   harnest-agent claude`, a landing on develop, and the code tree removed.
4. A week at `all`, then compare landing and bounce rates with the week before (the R18 spec's
   success line). Rollback is `AGENT_USERS=consumer`. Below `all` the paths fall back to the
   original clones, which stay in place until the week is over.

## The call-site inventory

The full list of driver git, venv, file and env touch points on the dw clones, by file, was taken
on 2026-12-17 at `6c6d39f`. It is in `.superpowers/sdd/2026-12-17-r18-split-clones/inventory.md`
and the plan works from it. In brief:
- `loop.py`: `start`, `refresh_tree`, `read_develop`, deploy gating, `launch` (plugin, lead and
  code trees), `follow_develop`, `ended`, `drop_own_tree`, `sweep_code_trees`, and the nightly
  env;
- `code_tree.py`, `gitops.refresh_plugin_tree`, `plugin_export.py`, `arch_tools.py` (with
  `lib/arch_ratchet.py ready`), `passes/code.py`, `landing.py`, `deploy_policy.py`,
  `lib/freeze.py`, `lib/consolidation.py`;
- the bash item-mode functions above, plus `tester_bench*.py`, `bench/*snapshot.py` and
  `delegate_replay.py` (the Don-run tools that stay on the original clones).

## The scheduled jobs (deferred)

> Superseded 2026-12-27: retro, curate and digest now take the loop's own value
> (`recorded_mode` in `harness/agent_user.py`, from `logs/loop/state.json`, then
> `logs/loop.settings`), so there is no `AGENT_ROOT/agent-users` file. Neither the retro nor the
> audit can edit files, so no suite-tree landing was needed. The launchd bench still runs as Don.

`AGENT_USERS` reaches only what `scripts/loop.zsh` starts. The launchd jobs (`run-retro.sh`,
weekly; `run-curate.sh`, weekly; `run-digest.sh`, daily; `bench-if-stale.sh`) never see it, so
their sessions run as Don at any setting. That includes the digest, a consumer role. For the
same reason, "the hand-run tools refuse at `all`" needs the mode written down where they can
read it: `AGENT_ROOT/agent-users`, which `loop.zsh` writes and the tools and launchd jobs read.

Don's call (2026-12-17): **loop only for now.** Retro, curate, digest and the launchd bench keep
running as Don at any setting; moving them (with the suite-tree landing for curate and retro, and
the recorded mode file) is a later stage. No mode file is needed this stage: the hand-run tools use
Don's clones, and `run-release.sh`, `run-bench.sh` and the replay refuse only an `AGENT_USERS=all`
in their own environment.

## Left to the builder

- Whether `agent_clone.run` batches several git calls into one `sudo` (latency: about 30 ms a
  call; the code path makes about 10 a session).
- Fixture shape for the two-user test (reuse the suite-tree one's).
- Exact names of the mirror paths and the lint rule's regex.

## What it does not protect (read before the recommendation)

**Whatever the agent pushes to `develop` still runs as Don.** `deploy.sh` runs develop as Don on
lem and mini-ai, and so do the release preflight, `run-bench.sh` pytest and dw-serve itself. That
is the project's design: the agents write dw and Don's servers run it. The difference is
visibility. A malicious push is a reviewed commit in dw's history. A planted `.git/config` in a
local clone is invisible and is never reviewed. This design closes only the invisible route.

Also unchanged: the agents' fine-grained PATs act as `dkackman` on GitHub, so `harnest-agent` can
still add an approval label through the API with its own token. The guard is what stops that,
not the OS. `all` closes #453's file-write half (ledgers, `tester-entries.tsv`, gh config, ssh
keys, Claude credentials), not its label half.

## Recommendation: added complexity vs benefit

**Cost.** About 15 call sites across 10 Python files and 3 bash files sourced by the Python
loop, a new module, a second clone per server, setup and boundary-check changes, a lint rule,
and a two-user integration test. My estimate is 1.5 to 2 days of agent work. The risk sits on
the loop's busiest path (code slots), so a mistake stalls landings. The rollback
(`AGENT_USERS=consumer`) is instant, though.

**Benefit** (for the loop's sessions; the launchd jobs are the open question below).
- A code session can no longer read Don's ssh keys, his full-scope gh token or his Claude
  credentials.
- It can no longer write his files: the ledgers, the gh config, `~/.zshrc`.
- It can no longer plant config that his git runs.

Today a single prompt-injected implementer session (dw issues are written by agents and can quote
outside text) has all of Don's Mac. After this it has `harnest-agent` and dw's develop branch,
which it can already push to.

**My recommendation: build it, scoped as above (loop only; release, benches and replays refuse
at `all`).** The surface the code roles expose is the largest left on Don's Mac. The guard has
been bypassed every time it was reviewed (three reviews, then #453). And the consumer stage showed
the OS boundary costs nothing in quality. Port the hand-run tools only if `all` holds for its
week. If the 2 days aren't worth it now, the next best step is cheaper and partial: keep
`consumer`, and move the bench ledgers and `tester-entries.tsv` out of the checkout into a
Don-only directory. That closes the two files #453 names, but not the class.

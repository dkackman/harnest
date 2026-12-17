# R18 stage 2: split dw clones (`AGENT_USERS=all` for the loop) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** At `AGENT_USERS=all` the Python loop runs its code roles as `harnest-agent`, and Don's
processes never run git, pip, npm or a dw executable inside a tree that user can write.

**Architecture:** Each server gets an agent clone (`AGENT_ROOT/clones/…`, owned by
`harnest-agent`) and a Don-only bare mirror (`AGENT_ROOT/mirror/<name>.git`, fetched from
GitHub). One module, `harness/agent_clone.py`, runs a command "in the agent clone": as the agent
at `all`, as Don below. Functions that make or change trees take an injected git runner. Every
driver decision reads the mirror. Below `all`, the mirror and the agent clone are both today's
single clone, so nothing changes.

**Tech Stack:** Python 3.13 stdlib (`subprocess`, `unittest`), bash 3.2, zsh launcher, git.

**Spec:** `docs/superpowers/specs/2026-12-17-r18-split-clones-design.md`. Call-site inventory:
`.superpowers/sdd/2026-12-17-r18-split-clones/inventory.md` (line numbers at `6c6d39f`).

## Global Constraints

- Scope is the Python loop (`harness.drivers.loop`) and the bash it sources in item mode
  (`lib/run-item.sh` → `run-loop.sh`, `providers.sh`, `lib/features-pass.sh`). Regression,
  launchd jobs, release, benches and replays are out of scope (Don, 2026-12-17: loop only).
- Below `all` (`0`, `consumer`), every path and every argv is byte-for-byte what it is today:
  existing tests pass unchanged.
- Don's `~/src/dkackman/dw-agent*` clones stay. The nightly regression and every hand-run tool keep
  using them.
- No `safe.directory` for `AGENT_ROOT/clones` in Don's git config. Don's git refusing an
  agent-owned repo ("dubious ownership") is a backstop, not a bug.
- Every knob read must be named in `docs/harness/knobs.md` (`test-lint.sh`). Bash 3.2: no
  `source <(…)`, and no apostrophe in a comment inside `<( )`.
- `tests/run.sh` passes before each commit that touches a driver, `providers.sh` or a lib script.
- The live loop runs from `/Users/Shared/harnest/harnest`. Never edit it; work in
  `~/testing/harnest`, then push.

## Review Focus

1. **A timed-out agent git call.** `sudo` sits between Don and the agent's git, and
   `os.killpg` can't reach the agent's child, so a hung fetch would hang a code slot. Expected:
   killed through `agent_user.kill_group`, and exit 124 like `gitops.git` (Task 1 test).
2. **The agent's clone is behind the mirror's base sha** (its fetch failed, or it raced a
   push). Expected: `code_tree.make` fetches in the agent clone, retries once, then raises a
   clear `RuntimeError` naming the sha. It never falls back to the agent's own ref (Task 2
   test).
3. **A forged ref in the agent clone.** Expected: landing, deploy gating, `read_develop`,
   freeze and the arch-review trigger give the same answers when the agent clone's
   `refs/remotes/origin/develop` points somewhere else (Task 3 test).
4. **A Don-owned leftover in `clones/`** (today's clones, a code tree made before the switch).
   Expected: the setup script moves it aside before the agent clones fresh; the loop's sweep
   never runs Don's git there (Tasks 4 and 6).
5. **Restart back to `consumer` after a week at `all`.** Expected: below `all`, the paths fall back
   to `~/src`, so the agent's clones are untouched and nothing is shared (Task 3 test: mode
   switch).

---

### Task 1: `harness/agent_clone.py`, the "in the agent clone" runner

**Files:**
- Create: `harness/agent_clone.py`
- Modify: `harness/profile.py` (add `mirror_dir`)
- Test: `tests/py/test_agent_clone.py`, `tests/py/test_profile.py`

**Interfaces:**
- Produces:
  - `agent_clone.user(environ=None) -> str | None`: `agent_user.user_for("implementer", environ)`.
  - `agent_clone.run(argv, cwd=None, timeout=None, environ=None) -> subprocess.CompletedProcess`
    (text mode, captured). Below `all`: `subprocess.run(argv, cwd=cwd, …)` with the same timeout
    semantics as `gitops.git` (own process group, exit 124 and a stderr note on timeout). At
    `all`: `agent_user.wrap(argv, "implementer", env={})`. The kept env is empty, so `agent-exec`'s
    own env file supplies the tokens. It runs with `cwd`, and a timeout calls
    `agent_user.kill_group(pgid, SIGKILL, user)` before returning 124.
  - `agent_clone.git(*args, cwd=None, timeout=None, environ=None)`: the same signature and
    return as `gitops.git`, built on `run(["git", *args])`. It is the drop-in "run_git"
    callable for Task 2.
  - CLI: `python3 -m harness.agent_clone run <cwd> -- <argv…>` (exit code and streams passed
    through), for bash.
  - `profile.mirror_dir(path, environ=None) -> str`: at `all`,
    `AGENT_ROOT/mirror/<basename>.git`; otherwise `os.path.expanduser(path)`, the same as
    `clone_dir`.

- [ ] **Step 1: Write the failing tests** in `tests/py/test_agent_clone.py`:
  - `test_below_all_runs_directly`: `AGENT_USERS` in (`0`, `consumer`). A stub `subprocess.run`
    sees argv exactly `["git","-C","/x","status"]`, with no `sudo`.
  - `test_at_all_wraps_as_code_agent`: `AGENT_USERS=all`, `AGENT_ROOT=/r`. argv starts
    `["sudo","-n","-u","harnest-agent","-H","--preserve-env=","/r/bin/agent-exec","git"]`.
  - `test_at_all_passes_no_don_env`: with `GH_TOKEN`, `GIT_DIR` and `PYTHONPATH` in
    `os.environ`, none is in `--preserve-env`.
  - `test_timeout_kills_through_sudo`: a stub Popen that never ends, `timeout=0.1`. The result
    has `returncode == 124`, and `agent_user.kill_group` was called with `user="harnest-agent"`
    and `signal.SIGKILL`.
  - `test_cli_passes_exit_code`: `python3 -m harness.agent_clone run /tmp -- sh -c 'exit 3'` at
    `AGENT_USERS=0` exits 3.
  - In `test_profile.py`, `test_mirror_dir`: `mirror_dir("~/src/x/dw-agent-mini-ai", {"AGENT_USERS":"all","AGENT_ROOT":"/srv/h"}) == "/srv/h/mirror/dw-agent-mini-ai.git"`, and below `all` it is the same as `clone_dir`.
- [ ] **Step 2: Run them; expect failures** (`ModuleNotFoundError: harness.agent_clone`).
  `python3 -m unittest tests.py.test_agent_clone tests.py.test_profile`
- [ ] **Step 3: Implement** `agent_clone.py` and `profile.mirror_dir`. Reuse `gitops`'s
  timeout/process-group code: factor its subprocess core into
  `gitops.run_bounded(argv, cwd, timeout, env, on_timeout=None)` rather than copying it. Keep
  `gitops.git`'s behaviour identical.
- [ ] **Step 4: Run** the two modules plus `tests.py.test_agent_user` and `tests.py.test_code_tree`.
  Expect all to pass.
- [ ] **Step 5: Commit** `R18 stage 2: agent_clone runner and mirror_dir (#453)`.

### Task 2: Tree makers take a git runner; a code tree's base comes from the mirror

**Files:**
- Modify: `harness/code_tree.py`, `harness/gitops.py` (`refresh_plugin_tree`)
- Test: `tests/py/test_code_tree.py`, `tests/py/test_plugin_export.py` (if it covers refresh)

**Interfaces:**
- Consumes: `agent_clone.git`, `agent_clone.run` (Task 1).
- Produces:
  - `code_tree.make(source_dir, slot, branch="develop", timeout=None, say=print, mirror=None, run_git=gitops.git, run=None) -> CodeTree`.
    - With `mirror`: fetch `origin <branch>` in the mirror (Don's `gitops.git`), and read
      `base` from the mirror's `refs/remotes/origin/<branch>`.
    - Then with `run_git`: fetch in `source_dir`. Check `cat-file -e <base>^{commit}`; if that
      fails, fetch once more, then raise `RuntimeError("code_tree.make: <source_dir> lacks <base9>")`.
      Then `worktree add --detach <tree> <base>`.
    - The `LINKED` symlinks are made through `run` (`["ln","-s",src,dest]`) when given,
      otherwise `os.symlink` as now.
    - Without `mirror`, behaviour is exactly today's.
  - `code_tree.remove(source_dir, tree, run_git=gitops.git, run=None)`: the `rmtree` fallback goes
    through `run(["rm","-rf",path])` when `run` is given.
  - `gitops.refresh_plugin_tree(src, tree, branch="develop", timeout=None, run_git=None, run=None)`:
    `run_git` defaults to `git`, and `os.makedirs` goes through `run(["mkdir","-p",…])` when given.

- [ ] **Step 1: Failing tests** (real git on throwaway repos, as the module's tests do now):
  - `test_make_base_from_mirror_not_clone`: after `make(..., mirror=M)`, `tree.base` equals
    the mirror's `origin/develop`, even though the clone's `refs/remotes/origin/develop` was
    moved back one commit.
  - `test_make_refuses_clone_missing_base`: a clone that can't fetch the base raises
    `RuntimeError` containing "lacks", and no tree dir exists.
  - `test_make_uses_injected_runners`: recording `run_git` and `run` stubs see every
    `-C <source_dir>` call and the `ln -s` calls. The module's own `git` is never called with
    `source_dir` (patch `code_tree.git` to fail).
  - `test_refresh_plugin_tree_injected_runner`: the same check for `refresh_plugin_tree`.
- [ ] **Step 2: Run; expect failures** (`TypeError: unexpected keyword 'mirror'`).
  `python3 -m unittest tests.py.test_code_tree`
- [ ] **Step 3: Implement** the signatures above.
- [ ] **Step 4: Run** `python3 -m unittest tests.py.test_code_tree tests.py.test_loop` and expect
  them to pass (the defaults keep today's calls).
- [ ] **Step 5: Commit** `R18 stage 2: code trees take a git runner and a mirror base (#453)`.

### Task 3: The loop at `all`: mirror for decisions, agent runner for trees

**Files:**
- Modify: `harness/drivers/loop.py`, `harness/arch_tools.py`, `harness/passes/code.py`,
  `harness/landing.py`, `harness/profile.py` (the `Server`, or the loop's server state, gets `mirror_dir`)
- Test: `tests/py/test_loop.py`, `tests/py/test_landing.py`, `tests/py/test_passes_code.py`,
  `tests/py/test_deploy_policy.py`

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces:
  - The loop's server record has `mirror_dir` (from `profile.mirror_dir`, the same suffix rule as `source_dir`).
  - `landing.landed(source_dir, base, branch_or_issue, branch="develop", fetch=False)`: with `fetch=True`,
    `git fetch -q origin <branch>` first. The loop calls it on the mirror with `fetch=True`.
  - `arch_tools.ensure_arch_tools(co, log, track, …, run=None)`: with `run`, every subprocess
    (the `lib/arch_ratchet.py` probes, `_git_out`, pip, npm) and the stamp writes (`sh -c 'printf
    %s\\n "$1" > "$2"'`) go through it. The stamp reads stay plain file reads.
  - env for code items: `HARNEST_DW_MIRROR=<mirror_dir>`. `passes/code.py arch_review_after`
    does its fetch, new-tip read and `diff --name-only` in `HARNEST_DW_MIRROR` when set,
    otherwise in the code tree as now.

What moves, by call site:
- **To the mirror** (Don's `gitops.git`): `read_develop`, the deploy gating fetch and
  `rev-parse` plus `deploy_policy.*` calls, `record_landing` → `landed(mirror, …, fetch=True)`,
  `HARNEST_DW_FROZEN` (`freeze.frozen(mirror)`), and `plugin_export.refresh(mirror, …)` for the
  tester export.
- **To `agent_clone`**: `code_tree.make(code_src, …, mirror=mirror, run_git=agent_clone.git,
  run=agent_clone.run)` and `remove`, `refresh_plugin_tree` for lead, reviewer, delegate and
  base plugin trees, `follow_develop`'s `status` and `checkout`, `sweep_code_trees`'s
  `worktree list`, `drop_own_tree`, and `ensure_arch_tools(..., run=agent_clone.run)`.
- At `all` only: none of the above runs as Don; below `all`, every call is the same as before.
- **Nightly** (`start_regression`): with `AGENT_USERS=0` forced, also set `SOURCE_DIR` and
  `PLUGIN_TREE` to the `~`-expanded `[clones]` paths (Don's originals), never `srv.source_dir`.

- [ ] **Step 1: Failing tests:**
  - `test_loop.py::test_all_mode_routes_tree_ops_through_agent_clone`: `AGENT_USERS=all`, with
    `agent_clone.run` and `agent_clone.git` patched to record. A code item's launch and end
    make no `gitops.git` call whose `-C` is under `AGENT_ROOT/clones`. (Patch `loop.git` and
    `code_tree.git` to record and assert that set is empty.)
  - `test_loop.py::test_all_mode_decisions_read_mirror`: the agent clone's
    `refs/remotes/origin/develop` is set to an unrelated commit. `read_develop`, `landed` and
    `runnable_now` return the mirror's answers (Review Focus 3).
  - `test_loop.py::test_consumer_mode_unchanged`: at `consumer`, `srv.mirror_dir ==
    srv.source_dir`, and the recorded git argv for a code item match the pre-change list
    (snapshot the list in the test) (Review Focus 5).
  - `test_loop.py::test_nightly_gets_dons_clones_at_all`: the nightly child's env has
    `AGENT_USERS=0`, and `SOURCE_DIR`/`PLUGIN_TREE` under `~/src/…`, not `AGENT_ROOT/clones`.
  - `test_landing.py::test_landed_fetches_when_asked`.
  - `test_passes_code.py::test_arch_review_reads_mirror_when_set`.
- [ ] **Step 2: Run; expect failures.**
  `python3 -m unittest tests.py.test_loop tests.py.test_landing tests.py.test_passes_code`
- [ ] **Step 3: Implement** the moves above. Each call site picks its runner once, from
  `agent_user.mode()`, through a small loop helper (`self.tree_git`, `self.tree_run`), so
  nothing is scattered.
- [ ] **Step 4: Run** `tests/run.sh` and expect everything to pass.
- [ ] **Step 5: Commit** `R18 stage 2: the loop reads the mirror and works trees as the agent (#453)`.

### Task 4: Bash the loop reaches in item mode

**Files:**
- Modify: `providers.sh` (`agent_clone_run`, `plugin_loaded`, `dw_frozen`), `run-loop.sh`
  (`reviewer_pass`, `delegate_pass`, `consolidation_pass`), `lib/features-pass.sh`,
  `lib/consolidation.py`, `run-release.sh`, `run-bench.sh`, `scripts/delegate-replay.py`
- Test: `tests/test-providers.sh`, `tests/test-drivers.sh`

**Interfaces:**
- Consumes: the Task 1 CLI, and `HARNEST_DW_MIRROR` (Task 3).
- Produces:
  - `agent_clone_run <cwd> <argv…>` in `providers.sh`: `python3 -m harness.agent_clone run "$cwd" -- "$@"`.
  - `dw_frozen` defaults to `${HARNEST_DW_MIRROR:-$SOURCE_DIR}`.
  - `lib/consolidation.py run --wrap <word>…`: a prefix put before the report's python argv and
    the `git rev-parse` (`--wrap python3 -m harness.agent_clone run <tree> --`).
    `consolidation_pass` passes it at `all`.

Changes:
- `reviewer_pass` and `delegate_pass`: their `git -C "$PLUGIN_TREE" log/rev-parse` (for the
  prompt) become `agent_clone_run "$PLUGIN_TREE" git …`.
- `plugin_loaded`: reads `.export-commit` as now, else `agent_clone_run "$dir" git rev-parse --short HEAD`.
- `features_pass` without `HARNEST_LEAD_TREE` at `all`: refuse with a message (the loop always
  passes it).
- `run-release.sh` and `run-bench.sh` refuse `AGENT_USERS=all` with the same wording as
  `run-loop.sh:331-333`. `scripts/delegate-replay.py` exits 2 at `all`. All three keep working
  below `all`.

- [ ] **Step 1: Failing tests:**
  - `test-providers.sh`: at `AGENT_USERS=all`, with a fake `sudo` that logs its argv,
    `agent_clone_run /t git status` logs `-n -u harnest-agent`; at `0` it runs git directly.
    `dw_frozen` with `HARNEST_DW_MIRROR=$T/m` runs `git -C $T/m`.
  - `test-drivers.sh`: a reviewer item at `all` (fake sudo) logs its prompt's git through sudo.
    `run-release.sh` and `run-bench.sh` at `all` exit 1 and name `AGENT_USERS`.
  - A `consolidation.py` unit test (in `tests/py/`, or the existing consolidation test if one
    exists): `--wrap echo X` prefixes both subprocess argvs.
- [ ] **Step 2: Run; expect failures.** `bash tests/test-providers.sh; bash tests/test-drivers.sh`
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests/run.sh` and expect everything to pass.
- [ ] **Step 5: Commit** `R18 stage 2: item-mode bash works the agent clone as the agent (#453)`.

### Task 5: Lint fence

**Files:**
- Modify: `tests/test-lint.sh`

- [ ] **Step 1:** Add a check that fails when a file the loop runs makes a git call on a tree
  without a runner. The files are `harness/drivers/loop.py`, `harness/code_tree.py`,
  `harness/arch_tools.py`, `harness/passes/code.py`, `lib/consolidation.py`, and the item-mode
  functions in `run-loop.sh`/`providers.sh`. The patterns are `git("-C", self.code_src`,
  `git("-C", srv.source_dir`, a bare `git -C "$PLUGIN_TREE"`, and `git -C "$SOURCE_DIR"` in
  `reviewer_pass|delegate_pass|consolidation_pass|plugin_loaded`. Allowlist the mirror and the
  `run_git=` call forms, and `gitops.py`/`agent_clone.py` themselves.
- [ ] **Step 2:** Prove it bites: add a temporary offending line, run `bash tests/test-lint.sh`,
  see the named failure, then revert the line.
- [ ] **Step 3:** Run `bash tests/test-lint.sh` and expect it to pass.
- [ ] **Step 4: Commit** `R18 stage 2: lint fence for Don-run git in agent trees (#453)`.

### Task 6: Setup: agent clones, Don's mirrors, boundary probes

**Files:**
- Modify: `scripts/agent-root-setup.sh`, `scripts/r18-boundary-check.sh`
- Test: `tests/test-agent-root-setup.sh`, and the boundary check's lint (it must not act)

**Interfaces:** `agent-root-setup.sh --code-agent` (new flag; without it, behaviour is
unchanged):
1. `AGENT_ROOT/mirror`: `don`, `0700`. For each source clone (`clones.source` plus each loop
   server's suffix), run `git init --bare <name>.git`, `remote add origin <url>` (the default
   refspec gives `refs/remotes/origin/*`), and `fetch -q origin`.
2. `AGENT_ROOT/clones` to `2770 don:harnest-code`. Any existing entry not owned by `harnest-agent`
   is renamed to `AGENT_ROOT/clones.don-<YYYYMMDD>/` (Review Focus 4).
3. As `harnest-agent` (`sudo -n -u harnest-agent -H agent-exec`): `git clone <url>` for each
   source clone, then `python3 -m venv venv`, `venv/bin/pip install -q -e '.[dev]'`, and
   `npm ci --prefix ui` when `ui/package-lock.json` exists. Each step is skipped when already
   done.
4. Print what it did, and the command for the boundary check.

Boundary check, new probes for `harnest-agent`:
- PASS when writing `AGENT_ROOT/mirror` is refused.
- PASS when a worktree add, commit and remove in its clone work.
- For Don: FAIL when `git config --global --get-all safe.directory` names `AGENT_ROOT/clones` or `*`.

- [ ] **Step 1: Failing tests** in `test-agent-root-setup.sh` (fake `sudo` that runs the command
  as the current user and logs it, as the file does now): `--code-agent` makes the mirror bare
  with `refs/remotes/origin/develop`; it moves a pre-existing Don clone to `clones.don-*`; it runs
  its clone, venv and pip steps through the fake sudo as `harnest-agent`. A second run does
  nothing new.
- [ ] **Step 2: Run; expect failures.** `bash tests/test-agent-root-setup.sh`
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests/run.sh` and expect everything to pass.
- [ ] **Step 5: Commit** `R18 stage 2: setup makes agent clones and Don's mirrors; boundary probes (#453)`.

### Task 7: The real two-user cycle

**Files:**
- Create: `tests/test-agent-clone-real.sh`. It is gated like `test-drivers.sh:902`: it runs only
  when `id harnest-agent` works, `sudo -n -u harnest-agent true` succeeds, and Don is in
  `harnest-code`; otherwise it prints "(skipped …)".

- [ ] **Step 1: Write the test.** In a temp `AGENT_ROOT`:
  - a bare "GitHub" repo, Don's mirror of it, and an agent clone made as `harnest-agent`.
  - At `AGENT_USERS=all`, through the real `code_tree.make(..., mirror=, run_git=agent_clone.git, run=agent_clone.run)`:
    - The tree is owned by `harnest-agent`.
    - The agent commits and pushes to the bare repo, as the agent.
    - `landing.landed(mirror, base, "#7", fetch=True)` finds the commit.
    - `code_tree.remove` leaves no tree.
    - Don's process never ran git with `-C` inside the clone: a `git` wrapper first on Don's
      PATH logs its args, and the test greps that log.
  - Plant `core.fsmonitor = touch $T/pwned` in the agent clone's config, then run the loop's
    decision reads. `$T/pwned` must not exist.
- [ ] **Step 2: Run it.** Expect PASS here (the accounts exist), or the skip line elsewhere.
- [ ] **Step 3:** Add it to `docs/harness/tests.md`.
- [ ] **Step 4: Commit** `R18 stage 2: real two-user code-tree cycle test (#453)`.

### Task 8: Docs and rollout

**Files:**
- Modify: `docs/harness/agent-users.md` (new step 14, "Stage 2: code roles as `harnest-agent`
  (loop only)": setup `--code-agent`, both boundary checks, `AGENT_USERS=all scripts/loop.zsh
  restart`, checks, rollback), `docs/harness/components.md` (`agent_clone.py`, mirrors),
  `docs/harness/tests.md`, `docs/harness/knobs.md` (the `AGENT_USERS` row: `all` uses split clones;
  name any new knob), `HARNESS-ROADMAP.md` (R18 progress), spec status.
- [ ] **Step 1:** Write the docs. Then `bash tests/test-lint.sh` must pass.
- [ ] **Step 2: Commit and push** `R18 stage 2: docs and runbook (#453)`.
- [ ] **Step 3: Rollout** (on Don's go, with the loop between runs, never while the tester
  bench holds mini-ai):
  1. `cd /Users/Shared/harnest/harnest && scripts/loop.zsh stop && git pull --ff-only`.
  2. `cd /tmp && /Users/Shared/harnest/harnest/scripts/agent-root-setup.sh --code-agent`.
  3. Both boundary checks pass.
  4. `AGENT_USERS=all scripts/loop.zsh start`.
  5. On the first code item: `pgrep -U harnest-agent -fl claude`, a `[loop] end
     implementer…` with a landing, the code tree gone, and no `[audit] WARNING`.
  6. Comment the result on harnest#453.

# R17 1b, plan 1: parallel, server-free code sessions — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Code sessions (`implementer:fix` with triage, `lead:build`, `lead:closeout`) run in Python, several at once from one pool on this Mac, each in its own dw worktree, landing on `develop` through a gated push, free of backend and server separation; the dashboard shows the pool, the wait for it, the landings and utilization.

**Architecture:** The code passes move from `run-loop.sh` into `harness/passes/code.py`, started by `Runner` as `python3 -m harness.passes.code <queue> <issue>` (same process-group and pipe contract as `lib/run-item.sh`). A new `code` resource (`LOOP_CODE_SLOTS` units) replaces `src:<server>`; each code item gets a worktree from `harness/code_tree.py`. The guard runs the hand-off gate on any push to `develop`, against the `develop` tip. `lib/classify.jq` stops holding server-free queues by claim or backend.

**Tech Stack:** Python 3.13 stdlib (`harness/`), bash 3.2 test harness (`tests/*.sh`, `tests/lib.sh`), jq, `gh` (fake in tests: `tests/fake-gh.py`), unittest (`tests/py`), vanilla JS (`dashboard/index.html`).

**Spec:** `docs/superpowers/specs/2026-12-04-r17-1b-parallel-code-design.md` (read it first; this plan argues from it).

**Out of scope (plan 2, after a week at 4 code slots):** porting the tester, reviewer, delegate, curator, features and housekeeping passes; deleting `run-loop.sh` and `lib/run-item.sh`.

## Global Constraints

- Run `tests/run.sh` before every commit that touches a driver, `providers.sh`, `lib/classify.jq` or `guard.py` (CLAUDE.md). It is offline and takes ~7 minutes.
- Every knob read (`environ.get("X")`) is named in README's knob table; `tests/test-lint.sh` enforces it.
- `lib/classify.jq` is the state machine: change who acts on what there, and add a board to `tests/classify-cases.json` for every changed state.
- Keep the asymmetry: no code session verifies its own work; the tester never reads source.
- No `--dangerously-skip-permissions`; a code session keeps `agent-settings/implementer*.json` and `--permission-mode auto`.
- `LOOP_CODE_SLOTS` defaults to `1`, so behavior is unchanged until it is raised (spec §1).
- At most 2 features in build at once, and `lead:build` never takes the last free code unit (spec, "Builds").
- A session stops after 3 refused pushes (spec §2).
- `LOOP_FREE_SLOTS` default becomes `LOOP_CODE_SLOTS + 2` only when `LOOP_CODE_SLOTS > 1`; otherwise today's `2 per driven server` (spec §4).
- Bash 3.2 rules for any shell touched (CLAUDE.md).
- Ruff format/check clean (`tests/test-lint.sh`).

## Review Focus

1. **A crashed or killed code session leaves its worktree and branch behind.** Expect the next `code_tree.make()` for that slot to reclaim it (remove the stale worktree, keep any unmerged branch pushed by name) without failing the item. Test in Task 1.
2. **A push to `develop` spelled any way git accepts** (`git push`, `git push origin HEAD:develop`, `git push origin +HEAD:refs/heads/develop`, `git -C <tree> push origin develop`) runs the gate. Test in Task 4.
3. **`origin/develop` unreadable in the worktree** (no fetch yet, offline): the push gate falls back to `HARNEST_BASE_COMMIT` and says so, never blocking on a guess. Test in Task 4.
4. **Two code items for the same feature, or a batched issue, offered while one runs:** the second is not started. Test in Task 6.
5. **The stream file of a session that is still running is half-written** (a partial last line): refused-push counting skips the partial line and never raises. Test in Task 8.

---

### Task 1: Spike, then `harness/code_tree.py` — a worktree per code session

**Files:**
- Create: `harness/code_tree.py`
- Test: `tests/py/test_code_tree.py`
- Modify: `docs/superpowers/specs/2026-12-04-r17-1b-parallel-code-design.md` (record the spike's result under §1)

**Interfaces:**
- Produces: `class CodeTree(NamedTuple): path: str; branch: str; base: str`
- Produces: `make(source_dir: str, slot: str, branch: str = "develop", timeout: int | None = None, say=print) -> CodeTree` — fetches `origin/<branch>`, (re)creates a detached worktree at `f"{source_dir}-code-{slot}"` on `origin/<branch>`, symlinks `venv` and `ui/node_modules` from `source_dir` when they exist there; `base` is that `origin/<branch>` sha.
- Produces: `remove(source_dir: str, tree: CodeTree | str) -> None` — `git worktree remove --force`, then `git worktree prune`; never raises.

- [ ] **Step 1: Spike on the real checkout (no commit).** In `~/src/dkackman/dw-agent`: `git worktree add --detach /tmp/dw-spike origin/develop && ln -s ~/src/dkackman/dw-agent/venv /tmp/dw-spike/venv && cd /tmp/dw-spike && PYTHONPATH=$PWD venv/bin/python -c 'import dw; print(dw.__file__)'`. Expected: a path under `/tmp/dw-spike/`. Then `PYTHONPATH=$PWD venv/bin/python -m pytest -q -x -p no:cacheprovider tests` runs against the worktree (spot-check one traceback path). If `dw.__file__` is under the main checkout, stop and record the fallback the spec lists (one venv per slot) before going on. Remove the spike tree.
- [ ] **Step 2: Record the spike's result** in the spec, §1, one line ("confirmed 2026-12-xx: PYTHONPATH=<worktree> resolves dw to the worktree; the gate already relies on it for its base tree").
- [ ] **Step 3: Write the failing tests** in `tests/py/test_code_tree.py`, on a throwaway origin + clone (as `tests/py/test_suite_tree.py` builds one):

```python
def test_make_is_a_detached_tree_at_origin_develop(self):
    t = code_tree.make(self.src, "s1")
    self.assertEqual(t.path, self.src + "-code-s1")
    self.assertEqual(git_head(t.path), git_rev(self.src, "origin/develop"))
    self.assertEqual(t.base, git_rev(self.src, "origin/develop"))


def test_venv_and_node_modules_are_linked_not_copied(self):
    os.makedirs(os.path.join(self.src, "venv", "bin"))
    os.makedirs(os.path.join(self.src, "ui", "node_modules"))
    t = code_tree.make(self.src, "s1")
    self.assertEqual(os.path.realpath(os.path.join(t.path, "venv")), os.path.realpath(os.path.join(self.src, "venv")))
    self.assertTrue(os.path.islink(os.path.join(t.path, "ui", "node_modules")))


def test_a_stale_tree_on_the_slot_is_reclaimed(self):  # Review Focus 1
    t = code_tree.make(self.src, "s1")
    open(os.path.join(t.path, "junk"), "w").close()
    t2 = code_tree.make(self.src, "s1")
    self.assertFalse(os.path.exists(os.path.join(t2.path, "junk")))


def test_remove_never_raises(self):
    code_tree.remove(self.src, self.src + "-code-nope")
```

- [ ] **Step 4: Run** `python3 -m unittest tests.py.test_code_tree -v` — Expected: FAIL (`No module named 'harness.code_tree'`).
- [ ] **Step 5: Implement** `harness/code_tree.py` per the Interfaces, using `harness.gitops.git`. A stale tree is `git worktree remove --force` then re-added; a leftover branch is left alone (sessions push their branches by name).
- [ ] **Step 6: Run** the test file — Expected: PASS. Then `ruff format harness tests/py && ruff check harness tests/py`.
- [ ] **Step 7: Commit** `git commit -m "code_tree: a dw worktree per code session, sharing the venv (R17 1b)"`

### Task 2: `harness/tickets.py` — the GitHub helpers the code passes use

**Files:**
- Create: `harness/tickets.py`
- Test: `tests/py/test_tickets.py`

**Interfaces:**
- Produces, each a port of the `providers.sh` function named, same `gh` calls and same output text (the prompts quote it):
  - `issue_context(repo: str, n: int, brief: bool = False, owner: str = ...) -> str` (`issue_context`, providers.sh:1558)
  - `issue_fingerprint(repo: str, n: int) -> str` (providers.sh:1924)
  - `handoff_count(repo: str, n: int) -> int` (providers.sh:1900)
  - `triaged_issue(repo: str, n: int, owner: str) -> bool` (providers.sh:1592)
  - `plan_text(repo: str, n: int, owner: str) -> str` (providers.sh:1639)
  - `claim_issue(repo: str, n: int, target: str) -> bool` (providers.sh:882, with `claim_winner`)
  - `batch_members(repo: str, n: int, owner: str) -> list[int]` — new: the numbers in the latest `triage: batch with #a, #b — …` comment by `owner` on `n`, else `[]` (spec §1)
  - `audit_issue(repo: str, n: int, role: str, say) -> None` (providers.sh:1120; the stranded check calls `board.snapshot`)
  - `note_progress(repo, n, before, label, kind, logs: Path) -> None` (providers.sh:1971)
- All `gh` calls go through one `_gh(*args, timeout=30) -> str | None` (None on failure); none raises.

- [ ] **Step 1: Write the failing tests** in `tests/py/test_tickets.py`. Each runs against `tests/fake-gh.py` (`FAKE_GH_BOARD` pointing at a temp board, as `tests/test-loop-py.sh` does) and asserts the bash function's output for the same board. The parity cases: `issue_context` brief and full on an issue with 3 comments by two logins (only the owner's last comment appears in brief); `handoff_count` = 2 on an issue with two `labeled status:fixed-pending-verify` events since its last reopen; `triaged_issue` true only with a `triage:` comment by the owner; `claim_issue` adds `target:mini-ai` on an unclaimed issue and returns False on one holding `target:lem`; `batch_members(… "triage: batch with #12, #15 — same file")` == `[12, 15]`, and `[]` for `triage: work`.

```python
def test_parity_with_bash(self):
    for fn, args in CASES:
        self.assertEqual(
            py_result(fn, args), bash_result(fn, args), fn
        )  # bash_result: `bash -c '. providers.sh; <fn> <args>'`
```

- [ ] **Step 2: Run** `python3 -m unittest tests.py.test_tickets -v` — Expected: FAIL (no module).
- [ ] **Step 3: Implement** `harness/tickets.py` per the Interfaces.
- [ ] **Step 4: Run** — Expected: PASS; ruff clean.
- [ ] **Step 5: Commit** `git commit -m "tickets: the code passes' gh helpers in Python, at parity with providers.sh"`

### Task 3: `harness/passes/code.py` — triage, fix, build and close-out in Python

**Files:**
- Create: `harness/passes/__init__.py`, `harness/passes/code.py`
- Modify: `harness/drivers/loop.py` (`Runner.argv`, `PASS`)
- Test: `tests/py/test_passes_code.py`; `tests/test-loop-py.sh` (port the `run-loop.sh` implementer/lead scenarios from `tests/test-drivers.sh` that cover triage, fix, park-after-bounces, escalation, build, close-out)

**Interfaces:**
- Consumes: `tickets.*` (Task 2), `session.run`, `prompts.role_prompt/runtime_note/target_note`, `providers.resolve_model_env/session_flags`, `spend` (day budget).
- Produces: `python3 -m harness.passes.code <queue> <issue>` for `queue` in `implementer:fix`, `lead:build`, `lead:closeout`; exit 0 always unless it could not start (as `run-item.sh`). It reads the same environment `lib/run-item.sh` gets from `Loop.env_for` (`DW_TARGET`, `DW_URL`, `SOURCE_DIR`, `HARNEST_LAST_SESSION`, …) plus `HARNEST_CODE_TREE` (Task 7) as its cwd when set, else `SOURCE_DIR`.
- Produces: `fix(issue: int, env: dict) -> None`, `triage(issues: list[int], stranded: list[tuple[int, str]], env) -> None`, `build(stage: int, parent: int, env) -> None`, `closeout(n: int, env) -> None`; each ends with `tickets.audit_issue`, `tickets.note_progress` and `arch_review_after(n, base, source_dir)` (port of run-loop.sh:499, same marker comment text).
- Prompt text: byte-for-byte the strings `implementer_pass` and `lead_pass` build today (run-loop.sh:615-844), including the park and escalation branches and `IMPLEMENTER_PARK_AFTER` / `IMPLEMENTER_ESCALATE_AFTER` / `IMPLEMENTER_CLAIM_MAX`.

- [ ] **Step 1: Write the failing unit tests** in `tests/py/test_passes_code.py` with `session.run` mocked to record its `prompt`, `cwd`, `flags` and `session_env`:
  - `test_fix_prompt_matches_bash`: the prompt equals the one `bash -c '. run-loop.sh in item mode; implementer_pass'` passes to a stub `claude` (captured from `FAKE_CLAUDE_LOG.argv`) for the same fake board.
  - `test_fix_parks_after_park_after_bounces`: with `IMPLEMENTER_PARK_AFTER=2` and two hand-off events, no session runs and the board shows `owner:don,status:needs-approval`.
  - `test_fix_escalates_to_the_tester_model`: with `IMPLEMENTER_ESCALATE_AFTER=1`, `model_env.label` names `TESTER_MODEL`.
  - `test_build_and_closeout_flags_are_the_implementers`: `--settings` ends `implementer.json` (or `implementer-<target>.json` off lem) and `--permission-mode auto` is present.
  - `test_cwd_is_the_code_tree_when_set`: `HARNEST_CODE_TREE=/x` → `cwd == "/x"`.
- [ ] **Step 2: Run** `python3 -m unittest tests.py.test_passes_code -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `harness/passes/code.py`; `Runner.argv` returns `["python3", "-m", "harness.passes.code", queue, str(issue)]` for those three queues and the bash argv for every other.
- [ ] **Step 4: Port the end-to-end scenarios**: copy each `tests/test-drivers.sh` scenario for the implementer and lead passes into `tests/test-loop-py.sh` as an `s_*` scenario over the real driver (`drv_start … --once --only implementer:fix` etc.), same assertions. Run `bash tests/test-loop-py.sh` — Expected: the new scenarios PASS, the rest unchanged.
- [ ] **Step 5: Run** `tests/run.sh` — Expected: exit 0.
- [ ] **Step 6: Commit** `git commit -m "passes: triage, fix, build and close-out run in Python (R17 1b)"`

### Task 4: The hand-off gate on the push to `develop`

**Files:**
- Modify: `agent-settings/hooks/guard.py` (`handoff_gate`, the implementer branch near the `pushed_develop` call, ~line 3552)
- Test: `tests/test-handoff-gate.sh`

**Interfaces:**
- Produces: `handoff_gate(cwd: str, base: str | None = None, ref: str = "HEAD") -> None` — `base` None keeps today's `HARNEST_BASE_COMMIT`; the base's failure cache moves to `git rev-parse --git-common-dir` (`harnest-base-failures-<sha>`), the tree stamp stays per worktree.
- Produces: on `pushed_develop(words, cwd)` → `(top, src)`: `handoff_gate(top, base=<origin/develop in top, else HARNEST_BASE_COMMIT>, ref=src)`.

- [ ] **Step 1: Write the failing tests** in `tests/test-handoff-gate.sh` on its fixture checkout, each `row` an expected exit code for an implementer command:
  - a commit that adds a failing test: `git push origin HEAD:develop` → 2 (denied), and the message says nothing landed;
  - the same push after fixing the test → 0;
  - `git push`, `git push origin develop`, `git push origin +HEAD:refs/heads/develop`, `git -C <tree> push origin develop` → each 2 with the failing commit (Review Focus 2);
  - a failure already on the fixture's `origin/develop` and also in HEAD → 0 (the base is the develop tip, not the session's start);
  - in a worktree of the fixture: the base run happens once for two worktrees at the same `origin/develop` (count `pytest` calls via the stub python's log);
  - `origin/develop` missing in the checkout: falls back to `HARNEST_BASE_COMMIT`, exit 0 on a clean push, stderr names the fallback (Review Focus 3).
- [ ] **Step 2: Run** `bash tests/test-handoff-gate.sh` — Expected: the new rows FAIL.
- [ ] **Step 3: Implement** per the Interfaces.
- [ ] **Step 4: Run** `bash tests/test-handoff-gate.sh && bash tests/test-guard.sh` — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "guard: the hand-off gate runs on the push to develop, against its tip (R17 1b)"`

### Task 5: The landing rule in the prompts

**Files:**
- Modify: `agents/implementer/core.md`, `agents/lead/core.md` (one section each, "Landing on develop"), `agents/implementer/fix.md:57-63` and `agents/lead/build.md` (§3) to point at it.

- [ ] **Step 1: Write** the section, once per role core: merge `origin/develop` into your branch, run the tests, push `develop`; a refused push (`non-fast-forward` / `fetch first`) means another session landed first: `git fetch`, merge again, resolve conflicts, push again (the guard re-runs the gate on the new tree); after 3 refused pushes, stop: push your branch, comment `landing: stopped after 3 refused pushes, branch <b>`, and end the session. Replace the old step-level text with a pointer to the section by name.
- [ ] **Step 2: Run** `bash tests/test-lint.sh` — Expected: PASS (it checks prompt references).
- [ ] **Step 3: Commit** `git commit -m "prompts: landing on develop with parallel code sessions"`

### Task 6: The code pool in the scheduler

**Files:**
- Modify: `harness/scheduler.py` (`needs`, `Pool`, `_SRC`), `harness/drivers/loop.py` (offer's busy set, `LOOP_CODE_SLOTS`, free default)
- Test: `tests/py/test_scheduler.py`, `tests/py/test_loop.py`

**Interfaces:**
- Produces: resource `"code"` (no server) with `cap["code"] = code_slots`; `needs(item)` for `_SRC` queues → `{"code", "free"}`; `Pool(servers, free_slots, delegate_slots=0, code_slots=1)`.
- Produces: `Loop.code_slots = int(environ.get("LOOP_CODE_SLOTS") or 1)`; `Loop.free_slots` default = `code_slots + 2` when `code_slots > 1`, else today's.
- Produces: `Loop.busy_issues() -> set[int]` — running items' issues, their batch members (`tickets.batch_members`, read once at launch and kept on the `Running` record as `batch: list[int]`), and every stage of a feature with a running `lead:build`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_code_items_share_one_pool_across_servers(self):  # test_scheduler.py
    p = Pool({"lem": 1, "mini-ai": 1}, free_slots=6, code_slots=3)
    for i, s in ((1, "lem"), (2, "mini-ai"), (3, "lem")):
        self.assertTrue(p.take(Item("implementer:fix", i, s), s))
    self.assertFalse(p.can_take(Item("implementer:fix", 4, "mini-ai"), "mini-ai"))


def test_at_most_two_features_build_and_never_the_last_code_unit(self):
    p = Pool({"lem": 1}, free_slots=8, code_slots=4)
    self.assertTrue(p.take(Item("lead:build", 10, "lem"), "lem"))
    self.assertTrue(p.take(Item("lead:build", 20, "lem"), "lem"))
    self.assertFalse(p.can_take(Item("lead:build", 30, "lem"), "lem"))  # a third feature
    p = Pool({"lem": 1}, free_slots=8, code_slots=2)
    p.take(Item("implementer:fix", 1, "lem"), "lem")
    self.assertFalse(p.can_take(Item("lead:build", 10, "lem"), "lem"))  # the last unit


def test_a_batched_issue_or_a_sibling_stage_is_busy(self):  # test_loop.py, Review Focus 4
    lp = mk(LOOP_CODE_SLOTS=3)
    run_fake(lp, Item("implementer:fix", 11, "lem"), batch=[12])
    run_fake(lp, Item("lead:build", 31, "lem"), parent=30)
    lp.items = [Item("implementer:fix", 12, "lem"), Item("lead:build", 32, "lem")]  # 32's parent is 30
    self.assertEqual(lp.offer(), [])


def test_free_default_follows_code_slots(self):
    self.assertEqual(mk(LOOP_CODE_SLOTS=4).free_slots, 6)
    self.assertEqual(mk().free_slots, 2)
```

  (The build cap counts distinct parents of running `lead:build` items; give `Pool` the parent via `Item` — add `parent: int | None = None` to `Item`, filled by `board.items` from `Row.parent`.)
- [ ] **Step 2: Run** `python3 -m unittest tests.py.test_scheduler tests.py.test_loop -v` — Expected: FAIL.
- [ ] **Step 3: Implement**; add `LOOP_CODE_SLOTS` to README's knob table ("R17 loop driver: code sessions at once on this Mac, one pool for every server; default 1. At >1 the `LOOP_FREE_SLOTS` default is this plus 2").
- [ ] **Step 4: Run** the unit tests, `bash tests/test-lint.sh`, `bash tests/test-loop-py.sh` — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "scheduler: one code pool on the Mac; two features in build at most (R17 1b)"`

### Task 7: A worktree per code item in the driver

**Files:**
- Modify: `harness/drivers/loop.py` (`launch`, `ended`, `Running`), `harness/passes/code.py` (`arch_review_after` reads the tree's repo)
- Test: `tests/test-loop-py.sh` (new scenario `s_parallel_code`)

**Interfaces:**
- Consumes: `code_tree.make/remove` (Task 1).
- Produces: for `_SRC` queues, `launch` makes `code_tree.make(SOURCE_DIR, slot)`, sets `env["HARNEST_CODE_TREE"] = tree.path` and `env["HARNEST_BASE_COMMIT"] = tree.base`; `ended` removes it. `Running.code_tree: CodeTree | None`.

- [ ] **Step 1: Write the failing scenario** `s_parallel_code` in `tests/test-loop-py.sh`: board with three `owner:implementer` issues; `LOOP_CODE_SLOTS=3`, `FAKE_CLAUDE_SLEEP=3`, `FAKE_CLAUDE_DO` merges a one-line change on a branch and pushes `develop` (as the agents do). Assertions: three `fix` sessions overlap (`lt "$(starts fix | sed -n 3p)" "$(ends fix | head -1)"`); each ran in a different `$T/src-code-s*` (the fake claude's `$PWD`); all three commits are on `origin/develop`; no `$T/src-code-*` left at exit; `SOURCE_DIR` itself untouched (`git -C "$T/src" status --porcelain` empty).
- [ ] **Step 2: Run** `bash tests/test-loop-py.sh` — Expected: `s_parallel_code` FAIL.
- [ ] **Step 3: Implement** per the Interfaces.
- [ ] **Step 4: Run** `tests/run.sh` — Expected: exit 0.
- [ ] **Step 5: Commit** `git commit -m "loop: each code item works in its own worktree (R17 1b)"`

### Task 8: Refused pushes, the hold, and landings

**Files:**
- Create: `harness/landing.py`
- Modify: `harness/drivers/loop.py` (`ended`, `offerable`), `harness/loop_state.py`
- Test: `tests/py/test_landing.py`, `tests/py/test_loop.py`

**Interfaces:**
- Produces: `refused_pushes(stream_paths: dict[str, int]) -> int` — over the item's raw streams from their start offsets (`live_cost.offsets`), counts tool results containing `! [rejected]` with `develop` and `(non-fast-forward)` or `(fetch first)`; skips unparsable lines (Review Focus 5).
- Produces: `landed(source_dir: str, base: str, branch_or_issue: str) -> list[str]` — commits on `origin/develop` since `base` whose subject names `#<issue>`.
- Produces: `LoopState.landing(server: str, issue: int, label: str, refused: int, commits: list[str], at: float)`; `state.json` gains top-level `"landings": [{issue, label, server, refused, commits, at}]` (last 20) and `"held": [{issue, until_develop_moves_from: sha}]`.
- Produces: the driver holds an issue whose session ended with `refused >= 3` and no landed commit until `origin/develop` differs from the sha recorded at its end.

- [ ] **Step 1: Write the failing tests:** `test_refused_pushes_counts_develop_rejections_only` (a stream with one `! [rejected] develop -> develop (non-fast-forward)`, one `(fetch first)`, one rejection for `feature-x`, and a truncated last line → 2); `test_held_until_develop_moves` (an ended fix with 3 refusals is not offered; after `origin/develop` moves it is); `test_landing_reaches_state_json`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the unit tests — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "loop: count refused pushes, hold a losing session's issue, record landings (R17 1b)"`

### Task 9: Server-free analysis and code (spec §0)

**Files:**
- Modify: `lib/classify.jq` (the target post-filter, ~line 228 to the end), `harness/board.py` (`items`, `SHARED`, `LEAD_ANY`), `harness/drivers/loop.py` (`env_for` for code items: `DW_URL`/repro target)
- Test: `tests/classify-cases.json`, `tests/test-classify.sh`, `tests/py/test_board.py`

**Interfaces:**
- Produces: in `classify.jq`, a `def server_free: IN("implementer:fix", "lead:build", "lead:closeout", "tester:spec", "lead:design", "lead:decompose", "reviewer:docs", "reviewer:arch")`; for those queues the post-filter neither waits on a claim nor on a backend; GPU queues keep today's rules unchanged.
- Produces: `board.items` gives a server-free item `server = holder or backend_server(backend) or first server` and `candidates = every driven server`, so the scheduler places it in the code or free pool whatever the verify server; `backend_server("cuda") == "lem"`, `("mps")` → the first non-lem server.
- Produces: a code item's `DW_URL`, `DW_TARGET` and ssh host are those of `item.server` (its verify server), not of the slot.

- [ ] **Step 1: Write the failing boards** in `tests/classify-cases.json`: "server-free: a cuda fix, a claimed design and a claimed review run on mini-ai's loop too" with target `mini-ai` and issues `owner:implementer backend:cuda` → `implementer:fix`; `feature owner:lead target:lem` (no plan) → `lead:design`; `owner:tester status:fixed-pending-verify arch-review target:lem` → `reviewer:arch`; and the unchanged GPU case `owner:tester status:fixed-pending-verify target:lem` → `wait` on mini-ai.
- [ ] **Step 2: Run** `bash tests/test-classify.sh` — Expected: the new board FAILS; then check which existing boards encode the old holding rule (`target: … (mini-ai)` boards) and update their expectations in the same commit, each with a one-line note in the board's name.
- [ ] **Step 3: Implement** the classify split and `board.items`; `test_board.py`: `test_a_cuda_fix_is_offered_while_lem_is_busy` (items from rows of both servers give the cuda fix `server == "lem"`, candidates both).
- [ ] **Step 4: Run** `tests/run.sh` — Expected: exit 0.
- [ ] **Step 5: Commit** `git commit -m "classify: analysis and code are server-free; claims decide where it is verified (R17 1b)"`

### Task 10: One source checkout

**Files:**
- Modify: `harness/drivers/loop.py` (`start`: `SOURCE_DIR` for code is the primary's clone for every server), README (`SOURCE_DIR` row), `docs/harness/running.md` ("Per-target state")
- Test: `tests/test-loop-py.sh` (`s_parallel_code` gains a mini-ai-verified fix)

- [ ] **Step 1: Extend the scenario:** add an issue `owner:implementer target:mini-ai`; assert its fix ran in `$T/src-code-*` (not `$T/src-mini-ai*`) and its verify is offered to mini-ai after the deploy.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement**: code items always use the primary's `SOURCE_DIR` as the worktree base; the per-server `source_dir` stays for deploy heads and `arch_review_after`'s fetch only.
- [ ] **Step 4: Run** `tests/run.sh` — Expected: exit 0.
- [ ] **Step 5: Commit** `git commit -m "loop: one source checkout for every code session (R17 1b)"`

### Task 11: Utilization and waits in `state.json`

**Files:**
- Modify: `harness/loop_state.py`, `harness/drivers/loop.py` (`gpu_sample`'s caller, `offer`)
- Test: `tests/py/test_loop_state.py`, `tests/py/test_loop.py`

**Interfaces:**
- Produces: `state.json` `"code": {"slots": [{"resource": "code", "session": …}], "series": [[t, units_in_use]], "waiting": [{"queue", "issue", "since"}]}`; `"shared"` keeps `free` and `delegate`; per server `"gpu"` gains `"verify_wait_median_secs"` (last 24 h) and `"deploy_secs_24h"`.
- Produces: `LoopState.sample_pools(code_in_use: int, free_in_use: int)` on the same cadence as `gpu_sample`; series capped like the GPU's (720 points).
- Each session object in a slot gains `"branch"` and `"verify_server"`.

- [ ] **Step 1: Write the failing tests:** `test_code_slots_are_shared_rows`, `test_waiting_records_since_first_offer` (an item offered at t=0 and still waiting at t=300 shows `since == 0`), `test_verify_wait_median`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the unit tests and `tests/py/test_dashboard.py` — Expected: PASS (the dashboard ignores unknown keys).
- [ ] **Step 5: Commit** `git commit -m "loop_state: the code pool, waits and utilization (R17 1b)"`

### Task 12: The dashboard

**Files:**
- Modify: `dashboard/index.html` (the loop card, ~lines 506-680), `dashboard/serve.py` only if it filters keys
- Test: `tests/test-ui-check.sh` style check or `tests/py/test_dashboard.py` (whichever renders the card today)

- [ ] **Step 1: Write the failing test** with a `state.json` fixture holding 3 busy and 1 idle code slots, 2 waiting items (oldest 840 s), 2 landings (one `refused: 2`), one held issue, and 24 h series. Assert the rendered card shows: a "code" block in the shared section with 4 rows (`code 1`…`code 4`, the idle one says idle) each naming its branch and `→ lem` / `→ mini-ai`; "waiting for a code slot: 2 (oldest 14 min)"; the landings line with "#… landed after 2 refused pushes"; the held issue; per server "GPU 24h: slot …%, card …%, verify wait median …, deploys … s".
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** in the card's existing style (`slotRows`, `sessionRow`, `.lshared`).
- [ ] **Step 4: Run** the test, then open the dashboard against the fixture (`dashboard/serve.py` with `STATE_FILE` pointing at it, if supported; else the test's rendered HTML) and look at it.
- [ ] **Step 5: Commit** `git commit -m "dashboard: the code pool, its wait, landings and utilization (R17 1b)"`

### Task 13: Docs, roadmap, and the switch-on

**Files:**
- Modify: `docs/harness/components.md`, `docs/harness/running.md`, `docs/harness/tests.md`, `HARNESS-ROADMAP.md` (R17 follow-ups), README (Running)

- [ ] **Step 1: Update** the docs for: the Python code passes, the code pool and `LOOP_CODE_SLOTS`, worktrees, the push gate, server-free routing, the dashboard's new rows; the roadmap's R17 1b entry marks plan 1 done and names plan 2.
- [ ] **Step 2: Run** `tests/run.sh` — Expected: exit 0.
- [ ] **Step 3: Commit** `git commit -m "docs: R17 1b plan 1 (parallel, server-free code sessions)"`
- [ ] **Step 4: Switch on** (Don's go): `LOOP_CODE_SLOTS=4 scripts/loop.zsh start`, then watch a week against the spec's measures (GPU busy above 16.6%, median code-slot wait under 10 min, refused pushes per landing under 0.5, no develop breakage). Plan 2 starts after.

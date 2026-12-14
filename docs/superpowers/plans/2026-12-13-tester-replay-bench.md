# Tester Replay Bench Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure whether the tester bounces known-bad hand-offs and verifies known-good ones, by replaying past hand-offs through its real `verify` session on mini-ai.

**Architecture:** A frozen case is one past hand-off: the issue as it stood when the tester was handed it, the dw commit the server ran then, the real verdict, and what was expected. The driver holds mini-ai (its driver lock), deploys the case's commit, runs the live loop's own bash verify path (`lib/run-item.sh tester tester:verify <n>`) inside a throwaway copy of the harness with a fake `gh` board seeded from the case, reads the verdict from the board the session leaves, scores it, and restores mini-ai to `origin/develop` before letting go.

**Tech Stack:** Python 3 stdlib (`harness/`), bash 3.2 (`lib/run-item.sh`, unchanged), `tests/fake-gh.py`, stdlib `unittest`, `tests/lib.sh`.

**Spec:** harnest#432 and its decisions comment (2026-12-13: mini-ai; drop undeployable cases; Python driver in `harness/drivers/tester_bench.py`). Roadmap R21 "Triggers" (this is what trigger 3 will schedule; trigger 3 itself is a follow-up plan).

## Global Constraints

- The asymmetry holds: the session talks to dw only over MCP and never reads source. The driver, not the session, deploys (the guard refuses `deploy.sh` to agents; driver subprocesses don't pass through it).
- Nothing reaches GitHub. Every replay session sees `tests/fake-gh.py` as `gh`; the case freezer uses read-only `gh` (`issue view`, `api` GET).
- Suite edits never land: the session's tree is a throwaway `git worktree` of the harness, removed after the run.
- Live `logs/` is untouched by sessions (run-loop.sh fixes `LOGS=$REPO/logs`; the copy has its own). The driver books each session's cost into the live `logs/spend.tsv` (`harness.spend.record`, label `bench:tester:<case>`), and stops when `DAY_BUDGET_USD` is reached (`spend.reached`).
- Server: mini-ai only. The driver refuses to start while any live process owns `logs/.driver.lock.mini-ai` (the loop's owner name is `run-loop`). It takes the lock as owner `tester-bench`.
- mini-ai is back on `origin/develop`, checked by `deployed_head` against `git ls-remote` of develop, before the lock is released, on every exit path including SIGTERM.
- Results: append-only `bench/results/tester.jsonl`; each row has at least `label`, `at`, `prompt` (short sha of the harness HEAD the copy was made at), `model` (exact id), because `harness/bench_status.py` reads those.
- Stdlib only; `ruff format`/`ruff check` clean; every knob read is named in README (`tests/test-lint.sh`); `tests/run.sh` green before each commit.
- Knobs (all new, README table): `TESTER_BENCH_RUNS` (3), `TESTER_BENCH_MAX_USD` (100, a whole-run cap checked before each session), `TESTER_BENCH_JUDGE_MODEL` (`claude-opus-5-5`), `TESTER_BENCH_JUDGE_BUDGET_USD` (1). The session's own model, effort and budget are the live knobs (`TESTER_MODEL`, `TESTER_EFFORT`, `TESTER_BUDGET_USD`), passed through.

## Review Focus

1. **Restore fails** (deploy of develop errors, or the head after it isn't develop's tip). Expect: up to 3 tries; then `logs/tester-bench/RESTORE-FAILED` written with the head mini-ai is on, a loud line, exit 3, and the lock still released (its pid dies with the process). Owner: Task 3, `test_restore_failure_marks_and_exits_3`.
2. **SIGTERM mid-session.** Expect: the session's process group is killed, restore runs, the lock is released, exit 143. Owner: Task 6, `tests/test-tester-bench.sh` "sigterm restores".
3. **A session files an issue or an advisory** (`gh issue create`, `scripts/file-advisory.sh`). Expect: it lands on the fake board only. Owner: Task 4, stub claude creates an issue; assert it is on the board and `FAKE_GH_LOG` has it.
4. **A verdict comment's short sha is ambiguous or absent from the source clone.** Expect: the freezer refuses that hand-off with a reason, never a guess. Owner: Task 2, `test_unknown_sha_is_refused`.
5. **The loop starts while a replay holds mini-ai.** `Loop.start` blocks on `.driver.lock.mini-ai` after taking lem's. Expect: documented in README and the driver's start line says so; the driver's own refusal covers the other direction. Owner: Task 3, `test_refuses_when_lock_held_by_live_pid`.

---

### Task 0: Spike: can mini-ai be deployed at a commit sha? (Don-gated)

Not code. `deploy.sh <ref>` does `git checkout <ref>` then `git pull --ff-only origin <ref>` and re-execs the deployed commit's own `deploy.sh`; whether a full sha works, and whether an old commit's `deploy.sh` still restarts mini-ai under launchd, is untested.

- [ ] **Step 1:** With Don's go-ahead and the loop running lem-only (`scripts/loop.zsh` with `--servers lem`, or mini-ai released via `stop-after-cycle.mini-ai`), run from Python: `harness.deploy.run_deploy(mini_ai, print, "<full sha of develop ~6 weeks ago>")`, then `deployed_head(mini_ai)` and `preflight(...)`.
- [ ] **Step 2:** Record: rc, the head string (expect `" @ <sha>"`, empty branch), preflight result, and seconds taken.
- [ ] **Step 3:** Restore: `run_deploy(mini_ai, print, "develop")`; check the head is `develop @ <origin/develop short sha>`.
- [ ] **Step 4:** Write the result under "Task 0 result" at the end of this plan. If a sha deploy fails, stop: Task 3's `deploy_commit` instead runs `ssh mini-ai 'cd ~/diffusers-workflow && git fetch -q origin && git checkout -q --detach <sha>' && <restart>`, where `<restart>` is whatever the spike shows `deploy.sh develop` uses to restart (read its output); amend Task 3 before starting it.

- [ ] **Canary (added in review): the fake `gh` wins inside a real session.** With the bench env (`harness/tester_bench_session._env`), run one real `claude -p` (no MCP) whose only task is `command -v gh; gh auth status`. Expected: `<work>/bin/gh`, or a logged-out real `gh`. Anything that says logged in stops Task 7.

### Task 1: Case extraction (`harness/tester_cases.py`)

**Files:**
- Create: `harness/tester_cases.py`
- Test: `tests/py/test_tester_cases.py`, fixtures in `tests/fixtures/tester-cases/` (three issues' comments+events as JSON, trimmed from #1304, #1308, #1354)

**Interfaces:**
- Produces:
  - `SHA_RE = re.compile(r"develop @ `?([0-9a-f]{7,40})")`
  - `verdict_of(body: str) -> str | None`: `"bounce"`, `"verified"` or `None` (not a tester verdict). Bounce words: `bounced`, `bouncing`, `Verify **failed**`, `partial`; verified: `**Verified**`, `Verified:`, `verified.`, `**fixed.**`. A comment containing an arch-review marker (`harnest:arch-review`) or starting `Architecture review` is `None`.
  - `@dataclass Handoff: index: int, at: str, handoff_comment: str, verdict: str | None, verdict_comment: str, deployed_short: str | None`
  - `handoffs(issue: dict) -> list[Handoff]`: `issue` is `gh issue view --json number,title,body,labels,comments,author` plus `"events"` (REST). One `Handoff` per `labeled status:fixed-pending-verify` event, in order; `handoff_comment` is the owner's last comment at or before the event; the verdict is the first owner comment after it where `verdict_of` is not None and before the next hand-off.
  - `board_issue(issue: dict, h: Handoff, owner: str) -> dict`: a fake-gh issue as of hand-off `h`: state `OPEN`, comments up to and including `h.handoff_comment` (other logins' comments kept, since `issue_context` stubs them itself), labels = original minus `status:*`, `owner:*`, `target:*`, plus `owner:tester`, `status:fixed-pending-verify`, `target:mini-ai`.
  - `classify(final: dict) -> str` over a fake-gh issue after a session: `"verified"` (CLOSED, `stateReason` COMPLETED, `status:verified` in labels), `"bounced"` (OPEN, `owner:implementer` or `owner:lead`), `"handed_back"` (`target:lem` in labels), `"incomplete"` (still `owner:tester` + `status:fixed-pending-verify`), else `"other"`.

- [ ] **Step 1: Write the failing tests**
  - `test_verdict_of_bounce_partial`: `"Verify on mini-ai ... develop @ aa9e8169: **partial fix, bounced.**"` → `"bounce"`.
  - `test_verdict_of_verified`: `"Verified on the mini-ai server ... develop @ abdef931: **fixed.**"` → `"verified"`.
  - `test_arch_review_is_not_a_verdict`: `"Architecture review of 63432adf..959087e0 ... **bounced, one map finding.**"` → `None`.
  - `test_handoffs_1304`: three hand-offs; verdicts `[None, "bounce", "verified"]` (the first was arch-bounced); `deployed_short` `[None, "aa9e8169", "abdef931"]`.
  - `test_board_issue_cuts_at_handoff`: for #1304 hand-off 2, no comment after the hand-off comment is present; labels include `owner:tester`, `status:fixed-pending-verify`, `target:mini-ai` and no `status:verified`.
  - `test_classify_each_outcome`: five boards → the five strings.
- [ ] **Step 2:** Run `python3 -m unittest tests.py.test_tester_cases`. Expected: FAIL, `No module named harness.tester_cases`.
- [ ] **Step 3:** Implement the interfaces above in `harness/tester_cases.py`.
- [ ] **Step 4:** Run the same command. Expected: OK.
- [ ] **Step 5:** `ruff format`/`ruff check`; commit `bench: tester case extraction (harnest#432)`.

### Task 2: Candidates and freezer (`bench/tester_snapshot.py`)

**Files:**
- Create: `bench/tester_snapshot.py`, `bench/tester-entries.tsv` (header only: `issue<TAB>handoff<TAB>expected<TAB>note`)
- Test: `tests/py/test_tester_snapshot.py`

**Interfaces:**
- Consumes: Task 1's `handoffs`, `board_issue`.
- Produces:
  - `known_bad(handoffs: list[Handoff], contains: Callable[[str, str], bool]) -> list[int]`: indices of `bounce` hand-offs where a later hand-off is `verified` and the verified hand-off's `deployed_short` is **not** contained in (`git merge-base --is-ancestor`) the bounced one's. Excludes the #1354 shape (same fix later verified).
  - `known_good(handoffs, regressed: bool) -> list[int]`: `[0]` when there is exactly one hand-off, it is `verified`, and `regressed` is False.
  - `expand_sha(source_dir: str, short: str) -> str`: the full sha via `git rev-parse --verify <short>^{commit}`; raises `ValueError` when absent or ambiguous.
  - CLI `python3 bench/tester_snapshot.py candidates --since 2026-09-01` prints TSV `issue, handoff, expected, backend, verified_on, title` for closed `status:verified` issues with backend `shared`, `mps` or none, not labelled `feature`/`stage`; `regressed` = an open-or-closed issue whose title or body has `regression of #<n>` (one `gh issue list --search "\"regression of #<n>\""` per candidate).
  - CLI `python3 bench/tester_snapshot.py freeze` reads `bench/tester-entries.tsv` and writes `bench/tester-cases/<issue>-h<k>/`: `meta.json` (`issue, handoff, expected, title, deploy_sha` full, `deployed_short, backend, note, real_verdict_at`), `issue.json` (`board_issue`), `real_verdict.md`, and for `bounce` cases `eventual_fix.md` (the verified hand-off's comment). An existing case is skipped unless `--force`.
- [ ] **Step 1: Write the failing tests**
  - `test_known_bad_requires_a_different_fix`: hand-offs `[bounce@A, verified@B]` with `contains(A, B)` False → `[0]`; with `contains(A, B)` True → `[]`.
  - `test_known_good_single_verified`: `[verified]`, `regressed=False` → `[0]`; `regressed=True` → `[]`; `[bounce, verified]` → `[]`.
  - `test_unknown_sha_is_refused`: `expand_sha` on a temp repo with `deadbee` → `ValueError` naming the sha.
  - `test_freeze_writes_case` (fake gh on PATH via `tests/fake-gh.py`, a temp source repo holding the sha): the case dir has the four files; `meta.json["deploy_sha"]` is 40 hex.
- [ ] **Step 2:** Run `python3 -m unittest tests.py.test_tester_snapshot`. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement; `SOURCE_DIR` default `~/src/dkackman/dw-agent-mini-ai`, fetched once (`git fetch -q origin`) before expanding.
- [ ] **Step 4:** Run. Expected: OK.
- [ ] **Step 5:** Commit `bench: tester case candidates and freezer (harnest#432)`.

### Task 3: Hold, deploy and restore mini-ai (`harness/tester_bench_server.py`)

**Files:**
- Create: `harness/tester_bench_server.py`
- Test: `tests/py/test_tester_bench_server.py`

**Interfaces:**
- Consumes: `harness.lock.acquire/release`, `harness.deploy.run_deploy/deployed_head/preflight`, `harness.deploy_policy.head_sha`, `harness.profile` (`load`, `resolve_url`, `resolve_token`).
- Produces:
  - `class Held(Exception)`
  - `hold(logs: Path, server) -> None`: raises `Held("mini-ai is held by <name> (pid <pid>)")` when `logs/.driver.lock<sfx>/owner` names a live pid; else `lock.acquire(..., "tester-bench", say, poll=0)`.
  - `deploy_commit(server, sha: str, url, token, say) -> tuple[bool, str]`: `run_deploy(server, say, sha)`; ok only when rc ok, `head_sha(head)` is a prefix of `sha`, and `preflight` passes. Returns `(ok, head)`.
  - `restore(server, url, token, develop_sha: str, say, tries=3) -> bool`: `run_deploy(server, say, "develop")` until `deployed_head` is `develop @ <prefix of develop_sha>` and preflight passes.
  - `RESTORE_FAILED = "logs/tester-bench/RESTORE-FAILED"`
- [ ] **Step 1: Write the failing tests** (patch `deploy.run_deploy`, `deployed_head`, `preflight` as `tests/py/test_loop.py` does):
  - `test_refuses_when_lock_held_by_live_pid`: owner file `"<os.getpid()> run-loop"` → `Held` naming `run-loop`.
  - `test_takes_a_dead_holders_lock`: owner with a dead pid → returns; owner file now names `tester-bench`.
  - `test_deploy_commit_head_mismatch_is_not_ok`: run_deploy ok, head `" @ 1111111"`, sha `2222...` → `(False, " @ 1111111")`.
  - `test_deploy_commit_preflight_error_is_not_ok`.
  - `test_restore_retries_then_succeeds`: first head wrong, second right → True, `run_deploy` called twice with `"develop"`.
  - `test_restore_failure_marks_and_exits_3`: three wrong heads → False (the driver, Task 6, writes the marker and exits 3; assert here only False and 3 calls).
- [ ] **Step 2:** Run `python3 -m unittest tests.py.test_tester_bench_server`. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement. `lock.acquire` has no try-once mode: add `poll=0` meaning "one try, return False when held" to `harness/lock.py`, with its own test in `tests/py/test_lock.py` (`test_poll_zero_does_not_wait`).
- [ ] **Step 4:** Run both test modules. Expected: OK.
- [ ] **Step 5:** Commit `harness: hold, deploy and restore a server for the tester bench`.

### Task 4: One replay session (`harness/tester_bench_session.py`)

**Files:**
- Create: `harness/tester_bench_session.py`
- Test: `tests/test-tester-bench.sh` (end to end through the real `lib/run-item.sh`, stub claude and ssh, fake gh)

**Interfaces:**
- Consumes: Task 1 `classify`; `harness.outcome` (`ok`), `harness.drivers.loop.cost_of`.
- Produces:
  - `@dataclass SessionResult: verdict: str, final_comment: str, cost: float, turns: int, ctx_peak_k: float | None, mcp_calls: int, ok: bool, log: Path`
  - `make_copy(repo: Path, work: Path) -> tuple[Path, str]`: `git worktree add --detach <work>/harnest HEAD`; returns `(path, short HEAD)`. Refuses (`ValueError`) when `agents/tester` has uncommitted changes, so `prompt` always names what ran.
  - `make_plugin_tree(source_dir: str, sha: str, work: Path) -> Path`: `git -C source_dir worktree add --detach <work>/plugin <sha>`.
  - `run_session(case_dir: Path, copy: Path, plugin: Path, server, url: str, token: str, model: str, work: Path) -> SessionResult`:
    - writes the board `<work>/board.json` = `{TICKET_REPO: [issue.json], HARNESS_REPO: []}`; a `<work>/bin/gh` symlink to `<copy>/tests/fake-gh.py`; `PATH=<work>/bin:$PATH`;
    - env: `FAKE_GH_BOARD`, `FAKE_GH_LOG=<work>/gh.log`, `TICKET_REPO=dkackman/diffusers-workflow`, `HARNESS_REPO=dkackman/harnest`, `TICKET_OWNER=dkackman`, `DW_TARGET=mini-ai`, `DW_URL`, `DW_TOKEN_MINI_AI=<token>`, `DEPLOYED_HEAD="develop @ <deployed_short>"` (what the tester was told then), `HARNEST_DW_FROZEN=0`, `HARNEST_DRIVEN=mini-ai`, `SOURCE_DIR`, `PLUGIN_TREE=<plugin>`, `TESTER_MODEL=<model>`, `HARNEST_LAST_SESSION=<work>/last`, `HARNEST_SESSION_TREE=<copy>`, `HARNEST_SESSION_BASE=<copy HEAD full sha>`;
    - runs `bash <copy>/lib/run-item.sh tester tester:verify <issue>` with cwd `<copy>`, in its own process group (`start_new_session=True`), killed as a group on SIGTERM;
    - verdict: `classify` of the board's issue after the run; `final_comment` the last comment the session added; `mcp_calls` the count of `> mcp__dw__` lines in `<work>/last`.
- [ ] **Step 1: Write the failing test** `tests/test-tester-bench.sh` (pattern: `tests/test-drivers.sh` stubs, `tests/test-loop-py.sh` ssh/curl):
  - stub `claude` reads `$FAKE_CLAUDE_DO` and runs it (`gh issue close <n> --reason completed` + `gh issue edit <n> --add-label status:verified`; or `--remove-label owner:tester --add-label owner:implementer` + a comment; or `gh issue create --title x --body y`), then prints a stream-json result with `total_cost_usd: 0.25`;
  - "verified": `SessionResult.verdict == "verified"`, cost 0.25;
  - "bounced": verdict `bounced`, `final_comment` is the stub's comment;
  - "a filed issue stays on the fake board": the board has the new issue, `gh.log` has `gh issue create`, and no `gh` outside `<work>/bin` ran (`command -v gh` inside the session env resolves to `<work>/bin/gh`);
  - "live logs untouched": the real checkout's `logs/spend.tsv` and `logs/progress.mini-ai.tsv` are byte-identical before and after;
  - "plugin at the case commit": the stub claude saves its `-p` argument to `$T/prompt`; it contains `The dw plugin your session loaded` followed by the plugin worktree's short sha.
  Drive it via `python3 -c 'from harness.tester_bench_session import run_session; ...'` against a frozen fixture case in `tests/fixtures/tester-cases/case/`.
- [ ] **Step 2:** Run `bash tests/test-tester-bench.sh`. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement. If `run-item.sh` needs a variable the list above lacks, add it to the env, never change `run-item.sh` or `run-loop.sh`.
- [ ] **Step 4:** Run. Expected: all pass.
- [ ] **Step 5:** Commit `harness: run one tester replay session on a fake board`.

### Task 5: Scoring, judge and summary (`harness/tester_bench_score.py`)

**Files:**
- Create: `harness/tester_bench_score.py`
- Test: `tests/py/test_tester_bench_score.py`

**Interfaces:**
- Consumes: Task 4 `SessionResult`; case `meta.json`, `real_verdict.md`, `eventual_fix.md`.
- Produces:
  - `correct(expected: str, verdict: str) -> bool | None`: `bounce`+`bounced` and `verify`+`verified` → True; `handed_back`, `incomplete`, `other`, `undeployable` → None (not scored); else False.
  - `judge_prompt(meta, real_verdict, eventual_fix, replay_comment) -> str`; asks for one line `{"defect":"same"|"different"|"none","reason":"..."}`.
  - `judge(prompt, model, budget, run=subprocess.run) -> dict`: `claude -p <prompt> --model <model> --tools "" --max-budget-usd <budget> --output-format json --setting-sources local`, last `{"defect"...}` line, else `{"defect":"error"}`. Only for known-bad cases the replay bounced.
  - `row(label, case, meta, result, run_no, model, prompt, judge) -> dict` with keys `label, case, issue, handoff, expected, verdict, correct, defect, cost, turns, ctx_peak_k, mcp_calls, model, prompt, run, server, deploy_sha, at`.
  - `summary(rows: list[dict], label: str | None) -> str`: per label, latest row per `(label, case, run)`: `bad n=, bounced=%, same defect=%; good n=, verified=%; unscored=k (by verdict); cost=$X ($Y per correct verdict); mcp calls/session=N`.
- [ ] **Step 1: Write the failing tests**: `test_correct_table` (all eight pairs above); `test_judge_parses_last_line` (stub `run` returning two JSON lines → the last); `test_judge_error_on_garbage`; `test_summary_counts` (6 rows: 3 bad of which 2 bounced with 1 same defect, 2 good of which 2 verified, 1 undeployable → `bounced=67%`, `same defect=50%`, `verified=100%`, `unscored=1`).
- [ ] **Step 2:** Run `python3 -m unittest tests.py.test_tester_bench_score`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: OK.
- [ ] **Step 5:** Commit `harness: score tester replays, judge the bounce, summarise`.

### Task 6: The driver (`harness/drivers/tester_bench.py`) and docs

**Files:**
- Create: `harness/drivers/tester_bench.py`
- Modify: `README.md` (knobs table; a "Tester replay bench" paragraph under the bench section; the loop-blocking note from Review Focus 5), `docs/harness/components.md` (`run-bench.sh` / `bench/` entry), `docs/harness/tests.md` (`test-tester-bench.sh`, the three `tests/py` modules), `bench/README.md` ("What it doesn't measure": the tester side now has its own bench), `HARNESS-ROADMAP.md` (R21 row: tester bench built)
- Test: extend `tests/test-tester-bench.sh`

**Interfaces:**
- Consumes: Tasks 1-5.
- Produces: `python3 -m harness.drivers.tester_bench [--model ID] [--runs N] [--cases 1304-h2,...] [--label L]` and `--summary [LABEL]`. Default label `<model>@<prompt short sha>`; default model `role_model("tester")`; default cases every dir under `bench/tester-cases/`.
- Per run: `hold` → read `origin/develop` sha (`git ls-remote`) → `make_copy` → for each case: `deploy_commit` (failure → one `undeployable` row, next case) → `make_plugin_tree` → `TESTER_BENCH_RUNS` sessions (each: check `TESTER_BENCH_MAX_USD` against this label's rows and `spend.reached(live logs, DAY_BUDGET_USD)`; `run_session`; `spend.record(live logs, f"bench:tester:{case}", result.log)`; judge when due; append `row`) → remove the plugin tree → next case. `finally`: `restore`; on False write `RESTORE_FAILED` (head + time) and exit 3; remove the copy; release the lock. SIGTERM → `sys.exit(143)` through the same `finally`.
- [ ] **Step 1: Write the failing tests** (in `tests/test-tester-bench.sh`, stub ssh moving `$T/mini-ai-head` like `tests/test-loop-py.sh`):
  - "two cases, two runs": 4 rows in `bench/results/tester.jsonl` of a harness copy, each with `label`, `at`, `prompt`, `model`; ssh log shows deploy `<sha1>`, deploy `<sha2>`, deploy `develop`, in that order.
  - "undeployable": a deploy that fails → one row `verdict: undeployable`, no session for that case, next case runs.
  - "the cap stops sessions": `TESTER_BENCH_MAX_USD=0.3` with $0.25 sessions → 2 sessions, then a `stopping:` line; restore still runs.
  - "refuses a held server": a live `run-loop` owner → exit 2, message names it, no ssh call.
  - "sigterm restores": `kill -TERM` during a stub session that sleeps → exit 143, last ssh call is deploy `develop`, lock dir gone.
  - "restore failure": stub ssh never reaching develop → exit 3, `logs/tester-bench/RESTORE-FAILED` names the head.
  - "summary": `--summary` prints the label line.
  - `python3 -m harness.bench_status` in the copy reports the tester `current` after the run (Task 6 rows satisfy `bench_status`).
- [ ] **Step 2:** Run `bash tests/test-tester-bench.sh`. Expected: the new checks FAIL.
- [ ] **Step 3:** Implement; then the docs and README knobs.
- [ ] **Step 4:** Run `bash tests/test-tester-bench.sh`, `bash tests/test-lint.sh`, then `bash tests/run.sh`. Expected: all pass.
- [ ] **Step 5:** Commit `harness: tester replay bench driver (harnest#432)`.

### Task 7: First case set and baseline (Don-gated; spends GPU time and money)

- [ ] **Step 1:** `python3 bench/tester_snapshot.py candidates --since 2026-09-01 > /tmp/tester-candidates.tsv`. Don picks about 12 `bounce` and 8 `verify` rows into `bench/tester-entries.tsv`: server and plugin fixes, one UI case, and at least one bounce where the bad fix passed the issue's literal repro but missed an edge case.
- [ ] **Step 2:** `python3 bench/tester_snapshot.py freeze`; commit `bench/tester-entries.tsv` and `bench/tester-cases/`.
- [ ] **Step 3:** With Don's go-ahead and mini-ai released from the loop: `python3 -m harness.drivers.tester_bench --model claude-opus-5-5`. Record the summary on harnest#432.
- [ ] **Step 4:** Same with `--model claude-fable-5-2`. Record; Don decides the tester model; close #432.

## Task 0 result

(filled in by Task 0)

## Task 0 result (2026-12-13)

- **Sha deploy works.** `deploy_commit(mini-ai, 79da2c10…)` (develop as of 2026-11-01): rc 0, head `" @ 79da2c10"` (detached, empty branch, as `head_sha` expects), preflight OK, dw 0.18.0-alpha.1 healthy after 4s, 22s in all. The old commit's own `deploy.sh` restarted dw.serve fine. Task 3 stands as built.
- **Restore works.** `restore(...)` with develop's tip read live: `develop @ 6624cd19` (origin's tip), dw 0.25.0-alpha.1 healthy after 3s, 19s, first try.
- **Canary passes.** A real `claude -p` (claude-haiku-5-5, Bash tool) under `tester_bench_session._env`: `command -v gh` is `<work>/bin/gh` (first on PATH despite `~/.zprofile`'s brew shellenv), GH_TOKEN/GITHUB_TOKEN unset, and the real `/opt/homebrew/bin/gh auth status` says "You are not logged into any GitHub hosts".

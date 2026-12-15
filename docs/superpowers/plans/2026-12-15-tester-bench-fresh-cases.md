# Tester bench: keep the case set fresh (harnest#438) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish R21 trigger 5. Add new known-bad and known-good cases to the tester replay bench through approved proposals. Version the case set so that a changed set makes the bench stale. Make every bench approval something only Don can give.

**Architecture:** Intake follows the existing retire path: the harness files one proposal issue, records it in a ledger, and applies it only after Don approves. A shared approval check, `approved(issue)`, requires the issue closed as completed **and** carrying a `bench-approved` label. The guard refuses that label to every agent, so an agent closing the issue no longer counts as approval. Intake runs weekly from `scripts/bench-if-stale.sh`, not from the live loop. The bench driver applies approved intake at the start of a run, as it already does for retirements. Each result row carries a case-set id, and `bench_status` marks the tester bench stale when the id changes.

**Tech Stack:** Python 3 (stdlib), bash 3.2, `gh`, `unittest`, `tests/test-guard.sh`.

**Spec:** harnest#438 (body and comments) and `HARNESS-ROADMAP.md` R21 "Triggers", item 5.

## Global Constraints

- The case set stays add-only. Nothing under `bench/tester-cases/` is deleted. Retirement moves a case to `retired/`, as it does now.
- A proposal names only what its ledger line records. The issue body is never parsed for case names; this is the existing retire rule.
- Approval = closed as `COMPLETED` **and** labelled `bench-approved`. A close without the label approves nothing, for both retire and intake.
- The guard refuses `bench-approved` in `--add-label` (edit) and `--label`/`-l` (create) for every role, with no delegate exception.
- Do not edit `harness/drivers/loop.py` or any driver the live loop imports (memory: [[no-editing-live-driver-scripts]]). Intake is a scheduled scan, not a loop hook.
- Every new knob is named in `docs/harness/knobs.md`; `test-lint.sh` enforces this.
- `tests/run.sh` must pass before every commit that touches a driver, `providers.sh` or the guard.
- Known-bad test: reuse `bench/tester_snapshot.py`'s `known_bad` and `new_fix_commit` without changing them.

## Review Focus

1. **The same hand-off proposed twice.** A case already in `tester-entries.tsv`, on an open proposal, or on a denied one is never proposed again. Covered in Task 2: `test_an_entry_already_listed_or_proposed_is_not_proposed`.
2. **A proposal approved, then frozen when its commit no longer deploys.** `freeze` raises on a bad hand-off and stops the batch. Apply must freeze each line on its own, log a failure and go on, and must not append a line whose freeze failed. Covered in Task 3: `test_a_line_that_fails_to_freeze_is_not_appended`.
3. **Old rows with no `case_set`.** The 84 baseline rows predate the field, and the bench must not turn stale just because they lack it. Their id is derived from the case names in their label. Covered in Task 4: `test_rows_without_case_set_use_their_labels_cases`.
4. **A retire proposal closed as completed by an agent.** Since `bench-approved` is required, nothing moves. Covered in Task 1: `test_closed_completed_without_the_label_moves_nothing`.
5. **A known-good sample that would tip the balance.** The sample brings the set back toward 3 bad : 2 good and never adds more known-good cases than `TESTER_BENCH_GOOD_MAX` per month. Covered in Task 2: `test_good_sample_keeps_the_ratio_and_cap`.

---

### Task 1: Approval needs Don's label (guard + retire)

**Files:**
- Modify: `agent-settings/hooks/guard.py` (the label-add block near line 4162: add `bench-approved` beside `release`/`release-blocker`; and the rule list in the module docstring near line 59)
- Modify: `harness/tester_retire.py` (`_proposal_issues` adds `labels` to `--json`; `apply_approved` uses `approved`; the module docstring drops the "agents share Don's gh login" caveat)
- Create: `harness/bench_approval.py`
- Test: `tests/test-guard.sh`, `tests/py/test_tester_retire.py`, `tests/py/test_bench_approval.py`
- Docs: `docs/harness/benches.md` (how to approve: add `bench-approved`, then close as completed), and the retire proposal body text in `file_proposal`

**Interfaces:**
- Produces: `harness.bench_approval.LABEL = "bench-approved"`; `approved(issue: dict) -> bool`, where `issue` is a `gh issue list --json number,state,stateReason,labels` item. Task 3 uses both.

- [ ] **Step 1: Write the failing tests.**
  - `test_bench_approval.py`: `approved({"state":"CLOSED","stateReason":"COMPLETED","labels":[{"name":"bench-approved"}]})` is True. It is False without the label, for `NOT_PLANNED`, and for `OPEN` with the label.
  - `test_tester_retire.py`: `test_closed_completed_without_the_label_moves_nothing`. The fake issue list returns the proposal closed `COMPLETED` with no labels, and `apply_approved` returns `[]` and moves nothing. Update the existing `test_apply_moves_the_cases_of_an_approved_issue` fixture to carry the label.
  - `tests/test-guard.sh`, next to the release-blocker rows at lines 58-74, for every role the file loops over: `row 2 $r "" $none 'gh issue edit 5 --add-label bench-approved'` and `row 2 $r "" $none 'gh issue create --title x -l harness,bench-approved'`. Removing it stays allowed: `row 0 $r "" $none 'gh issue edit 5 --remove-label bench-approved'`.
- [ ] **Step 2: Run the tests and confirm they fail.** `python3 -m unittest tests.py.test_bench_approval tests.py.test_tester_retire` gives an ImportError or failures. `bash tests/test-guard.sh` shows the new rows failing.
- [ ] **Step 3: Implement.** Add `bench_approval.py`. In the guard, deny with: "bench-approved is Don's to add: it approves a change to the tester bench's case set, a human decision (harnest#438)." `apply_approved` replaces its state check with `approved(i)`. `file_proposal`'s body says: "**To approve, add the `bench-approved` label, then close as completed.**"
- [ ] **Step 4: Run the tests and confirm they pass.** Run the same commands, then `bash tests/test-lint.sh`.
- [ ] **Step 5: Create the label on GitHub, then commit.** `gh label create bench-approved -R dkackman/harnest --color 0E8A16 --description "Don: approve a tester bench proposal"`. Run `tests/run.sh`, then commit with "bench: tester bench approvals need Don's bench-approved label (#438)".

### Task 2: Intake proposals (known-bad weekly, known-good monthly)

**Files:**
- Create: `harness/tester_intake.py`
- Modify: `bench/tester_snapshot.py` (a `propose` subcommand that calls `tester_intake`; `candidates` is refactored into a generator `candidate_rows(since) -> Iterator[Candidate]` that both use, and its TSV output stays byte-identical)
- Test: `tests/py/test_tester_intake.py`, `tests/py/test_tester_snapshot.py`

**Interfaces:**
- Consumes: `bench_approval.LABEL`; `tester_snapshot.known_bad`, `known_good`, `denied`.
- Produces:
  - `Candidate(issue: int, handoff: int, expected: Literal["bounce","verify"], where: str, denied: str | None, title: str)`, a dataclass in `tester_intake.py`.
  - `INTAKE_TITLE = "tester bench: add"`; ledger `bench/results/intake-proposals.jsonl`, one JSON line per proposal: `{"issue": n, "lines": ["<issue>\t<handoff>\t<expected>\t<note>", ...], "kind": "bad"|"good", "scanned_to": "YYYY-MM-DD"}`.
  - `pick_new(cands, entries_tsv, ledger, issues) -> list[Candidate]`: drops a candidate that is already an entry, or is on an open or denied (`NOT_PLANNED`) proposal.
  - `sample_good(good, n_bad: int, n_good: int, cap: int, seed: str) -> list[Candidate]`: brings the active set toward 3 bad : 2 good. It adds `min(cap, max(0, ceil(n_bad * 2 / 3) - n_good))` items, picked with `random.Random(seed)`, where `seed` is the month, `YYYY-MM`.
  - `file_intake(cands, kind, scanned_to, ledger) -> int | None`: one issue on `HARNESS_REPO`, labels `harness`, `owner:don`, `status:needs-approval`. The title is `INTAKE_TITLE + " " + ", ".join(f"{c.issue}-h{c.handoff}")`. The body has a TSV block of the proposed lines, each candidate's `where` and `denied`, and the approval sentence from Task 1.
  - `last_scan(ledger, kind) -> str | None`: the newest `scanned_to` for that kind.
  - CLI: `python3 bench/tester_snapshot.py propose [--bad] [--good]`. `--bad` scans from `last_scan(..., "bad")` (first run: `2026-12-13`, the day the set was frozen). `--good` runs only when the last good proposal is at least 28 days old, and samples from `--since` the last good `scanned_to`.

- [ ] **Step 1: Write the failing tests** in `test_tester_intake.py`:
  - `test_an_entry_already_listed_or_proposed_is_not_proposed`: an entries TSV that lists `1634 0`, plus a ledger with open proposal #9 holding `1700\t0\tbounce\t...` and denied #8 holding `1701\t0\t...`, yields only `1702-h0` from candidates `1634-h0`, `1700-h0`, `1701-h0` and `1702-h0`.
  - `test_good_sample_keeps_the_ratio_and_cap`: `n_bad=15, n_good=10` adds 0. `n_bad=18, n_good=10, cap=3` adds 2. `n_bad=30, n_good=10, cap=3` adds 3. The same seed gives the same pick.
  - `test_file_intake_records_the_ledger_line`: with `_gh` patched to return `https://github.com/h/r/issues/77`, the ledger gains `{"issue":77,...,"kind":"bad"}`, and the `gh issue create` argv carries the three labels.
  - `test_nothing_new_files_nothing`: an empty pick means no `gh issue create` call and no ledger line.
  - `test_snapshot.py`: `test_candidates_output_unchanged` pins the `candidates` TSV header and one row through the refactor.
- [ ] **Step 2: Run the tests and confirm they fail.** `python3 -m unittest tests.py.test_tester_intake tests.py.test_tester_snapshot`
- [ ] **Step 3: Implement** `tester_intake.py` and the `propose` subcommand. `propose` never writes `tester-entries.tsv`; it only files the issue and the ledger line.
- [ ] **Step 4: Run the tests and confirm they pass.** Run the same command, then lint.
- [ ] **Step 5: Commit** with "bench: propose new tester cases for Don's approval (#438)".

### Task 3: Apply approved intake at the start of a bench run

**Files:**
- Modify: `harness/tester_intake.py` (`apply_approved_intake`)
- Modify: `harness/drivers/tester_bench.py` (call it next to the retire apply at the top of `run`; never fatal, the same as retire)
- Test: `tests/py/test_tester_intake.py`, `tests/test-tester-bench.sh`

**Interfaces:**
- Consumes: `bench_approval.approved`; `tester_snapshot.freeze_one(line: str, out: Path, deny=DENY) -> str`, extracted from `freeze`'s loop body. It returns the case name and raises `ValueError` on a bad hand-off. `freeze` keeps its behaviour by calling it.
- Produces: `apply_approved_intake(entries_tsv, cases_dir, ledger) -> list[str]`, the frozen case names. Each line of an approved ledger entry is frozen with `freeze_one` first, then appended to `entries_tsv` only if the freeze succeeded and the line isn't there already. A failure is printed as `intake: <case> not frozen: <error>` and the next line goes on. Results are written to `bench/results/intake-applied.jsonl` as `{"issue","case","ok","error"}`, so a failed line is not retried forever.

- [ ] **Step 1: Write the failing tests.**
  - `test_an_approved_proposal_is_frozen_and_appended`: approved issue 77 with two lines and a stubbed `freeze_one` gives both lines appended and both names returned.
  - `test_a_line_that_fails_to_freeze_is_not_appended`: the stub raises on the second line. Only the first is appended, and the applied log records `ok: false` for the second.
  - `test_unapproved_or_already_applied_does_nothing`: closed `COMPLETED` without the label, an open issue, and an already-applied issue each append nothing.
  - `tests/test-tester-bench.sh`: a fake board with an approved intake issue, then a bench run whose log has `intake: froze 1702-h0`.
- [ ] **Step 2: Run the tests and confirm they fail.**
- [ ] **Step 3: Implement**, including the `freeze_one` extraction. `freeze`'s existing test still passes unchanged.
- [ ] **Step 4: Run the tests and confirm they pass**, then `tests/run.sh`.
- [ ] **Step 5: Commit** with "bench: freeze approved tester cases at the start of a run (#438)".

### Task 4: Case-set id on every row; a changed set means stale

**Files:**
- Modify: `harness/tester_bench_score.py` (`row` and `undeployable_row` take `case_set: str`; `summary` prints `case set <id>` on each label's first line)
- Modify: `harness/drivers/tester_bench.py` (compute the id once per run from the active cases, after applying retirements and intake)
- Modify: `harness/bench_status.py` (the tester's status compares ids)
- Test: `tests/py/test_tester_bench_score.py`, `tests/py/test_bench_status.py`

**Interfaces:**
- Produces: `harness.tester_cases.case_set_id(names: Iterable[str]) -> str`, the first 12 hex digits of the sha256 of `"\n".join(sorted(names))`. `active_case_names(cases_dir) -> list[str]`: directories directly under it that have `meta.json` (not `retired/`).
- `bench_status.status` for `tester`: a row's id is `row["case_set"]`, or, when that's missing, `case_set_id` of every `case` in that row's label. `s["case_set_changed"] = last_id != case_set_id(active_case_names(...))`, and it counts toward `stale`. `_line` adds "case set changed" when it is set.

- [ ] **Step 1: Write the failing tests.**
  - `test_case_set_id_is_order_free`: `case_set_id(["b","a"]) == case_set_id(["a","b"])`, 12 characters long.
  - `test_rows_without_case_set_use_their_labels_cases`: rows of label L with no `case_set`, covering cases {a, b}, against active {a, b}, give `case_set_changed` False.
  - `test_a_new_case_makes_the_tester_stale`: the same rows against active {a, b, c} give state `stale` and the line says "case set changed".
  - `test_row_carries_case_set`: `row(..., case_set="abc")["case_set"] == "abc"`.
- [ ] **Step 2: Run the tests and confirm they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and confirm they pass.** Also check that `python3 -m harness.bench_status` on the real repo still says the tester is current on its model and prompt: the baseline's 25 cases equal the active 25.
- [ ] **Step 5: Commit** with "bench: tester rows carry a case-set id; a changed set is stale (#438)".

### Task 5: Schedule intake weekly; docs and roadmap

**Files:**
- Modify: `scripts/bench-if-stale.sh`. Before the implementer verdict, run `python3 bench/tester_snapshot.py propose --bad --good`. It isn't gated on staleness, never fatal, and its output is prefixed with `say`. It needs `SOURCE_DIR` (the mini-ai clone, the same default as the freezer).
- Modify: `docs/harness/knobs.md` (`TESTER_BENCH_GOOD_MAX`, default `3`; `TESTER_BENCH_GOOD_EVERY_DAYS`, default `28`)
- Modify: `docs/harness/benches.md` (intake, approval, case-set id), `HARNESS-ROADMAP.md` R21 trigger 5 status
- Test: `tests/test-setup.sh` or the existing bench-if-stale test, wherever `bench-if-stale.sh` is exercised: with a stub `python3 bench/tester_snapshot.py`, the script calls `propose --bad --good` once and still runs the implementer branch when the stub exits non-zero.

- [ ] **Step 1: Write the failing test.**
- [ ] **Step 2: Run it and confirm it fails.**
- [ ] **Step 3: Implement**, plus the docs and roadmap edits.
- [ ] **Step 4: Run** `tests/run.sh`. All test files must pass.
- [ ] **Step 5: Commit** with "bench: weekly tester intake proposals; docs (#438)". Then comment on #438 with what was built and close it.

## Decisions taken in this plan (Don can overturn)

- **Intake is a weekly scan, not "as it happens" in the loop.** This keeps the live loop untouched. A known-bad case waits up to 7 days to be proposed, which is fine at a rate of about 3 a week.
- **Approval is a label (`bench-approved`) plus close as completed.** Of the two fixes #438 named, the label is the stronger: the guard blocks it outright, whereas blocking a close would need the guard to know the issue's title.
- **The bench driver applies approvals**, not the curator. That's #438's second open question, and it's already how retire works.
- **Target ratio 3 bad : 2 good**, matching the frozen 15:10. The known-good monthly cap is 3.

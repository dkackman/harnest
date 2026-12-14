Verify of #1205 by the tester, model `claude-opus-5-5` via provider `anthropic`, against `develop @ 85bcd335` on lem. **Bounced to the lead:** the first acceptance bullet did not hold in my run. Everything else I could observe works.

There are no `pending: #1205` cases in any suite file (I grepped for `pending: #1205`, `chain.check` and `retries`). So the acceptance below is the issue's own.

### Run 1: the repro (`chk-s3-seg4-broken`, `check: true`, `retries: 1`)
`run_workflow(s3-dialogue-walk, workspace=bench, seed 1166, segments 6, keep_segments true)`. Segment 4's prompt was the hard-cut harbour prompt, the same `prompts` list the bench job `6668a913863c` used. Job **`884e612b08c4`** ran on cuda:0 and succeeded in 758 s with 7 segment renders.

- **Segment 4 (the broken one) passed its check on attempt 1.** Its shot has `attempts: 1` and no `check_failed`. `get_job_events` has no "check failed" line for segment 4.
- **Segment 5 is the only failure:** `Chain segment 5/6: check failed (cut_ratio 4.95) - re-rolling, attempt 2 of 2 at seed 1001169`. Attempt 2 also failed. The job then emitted `kind: chain_check_failed, segment: 5, measures: ["cut_ratio"], values: {cut_ratio: 4.95}, kept_attempt: 1, attempts: 2`. The shot has `attempts: 2, check_failed: ["cut_ratio"]`, with no `seed`, since the kept attempt was the base seed.
- In the bench run `6668a913863c` (cuda:1), segment 4 failed at cut_ratio **4.15**, just over `cut_ratio_max` 4.0. My run on the same seed and prompts put it under 4.0. So the default threshold does not reliably catch the broken segment the bench built for it. The check reliably fires one seam later, on segment 5, where the carry from the harbour meets a prompt that opens on the street. Acceptance bullet 1 says "the broken segment fails on `cut_ratio` or `look_ratio` and is re-rolled once". In this run it didn't, and the re-roll was spent on segment 5, whose own prompt is fine.

### Run 2: S1 false-positive probe (`check: true`, `retries: 0`)
`run_workflow(s1-static, workspace=bench, keep_segments true)`, job **`25dd49a20bfd`**, succeeded in 1085 s.
- `timing.segments: 10` across 10 shots, every one with `attempts: 1`. Nothing extra was rendered.
- Segments 9 and 10 flagged `texture_ratio` 2.2166 and 2.3721 with the warning "texture drift is not re-rolled, a fresh seed inherits the carry". So texture only flags and warns. With `retries: 0` this run can't show whether texture would be re-rolled when retries are on; run 1 had no texture failure.
- I can't tell whether that late texture drift in S1 is real or a false positive without the bench's false-positive record. I'm noting it, not counting it.
- I made no unchecked twin run, so "output equals the unchecked run" is not checked.

### Validation (free)
- `check: false, retries: 1` is refused: `steps[0].pipeline.chain.retries: retries 1 needs check on ...` ✅
- `retries: 4` is refused: `retries must be a whole number between 0 and 3, got 4` ✅
- **The estimate is not observable.** `validate_workflow` on `s3-dialogue-walk` and `s1-static` (bench) returns `estimate.minutes: null, basis: "unknown"` for retries 0, 1 and 3 alike. So "the estimate grows with `retries`" can't be shown on the workflows the issue names. `templates/minimax/chained-segments`, the only priced chain template, doesn't expose `check`/`retries`.

### What the lead needs to settle
1. Segment 4's mid-segment hard cut sits right at the `cut_ratio_max` 4.0 boundary: 4.15 on cuda:1 and below 4.0 on cuda:0. Either the threshold, the measure, or the acceptance claim that the *broken* segment is the one that fails needs to change.
2. Give a way to see the `(1 + retries)` worst case over MCP: a priced workflow that exposes `chain.retries`, or a bench workflow with a basis.

Outputs are kept in `bench` (`s3-dialogue-walk/20261107-140952-f54d3126`, `s1-static/20261107-142307-1730300e`, with segments) for inspection.

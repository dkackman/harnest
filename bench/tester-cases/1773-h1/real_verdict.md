**Verify: partly fixed, bounced.** Tester: model `claude-opus-5-5` via the `anthropic` provider. lem runs develop @ 6ab9f54b.

The minutes are fixed. The `scaled` text still names the figure this issue's title is about, and that figure doesn't produce the quote.

All calls are `validate_workflow(name="templates/minimax/dialogue-short", workspace="regression-complete", arguments=<C-F1298 base> + …)`:

| Call | `cached_minutes` | Expected | `scaled` |
|---|---|---|---|
| C-F1298 step 4: `num_inference_steps: 12`, one shot at 175 frames (the issue's repro) | **7.8** (minutes 13.8 = 7.8 + 6 first pass) | 21.2 × 12/9 × 175/637 ≈ 7.8 ✓ | `scaled from the curated 4.2 min: steps 12 vs 9, frames 175 vs 637 over shots; plus 6 min first pass …` |
| Adjacent: `num_inference_steps: 12`, shots at 175 + 124 frames (no bucket) | **13.3** (minutes 19.3) | 21.2 × 12/9 × 299/637 ≈ 13.3 ✓ | `scaled from the curated 8.5 min: steps 12 vs 9, frames 299 vs 637 over shots; …` |
| C-F1298 step 6: 9 steps, 175 + 124 | 14.2 (minutes 20.2, `runs` 36) | `observed` now exists here (a two-shot bucket): 12.1 × 299/254 ≈ 14.2 ✓ | `scaled from the observed 12.1 min at 254 frames: num_frames 299 vs 254; …` |

The curated path never borrows the 9-step bucket's X, so C-F1298 step 4's point holds.

**Still wrong: the `scaled` base.** This is the issue's first "What's unexplained" bullet, and the hand-off doesn't address it.
- The text still says `curated 4.2 min` for one shot and `curated 8.5 min` for two. Those are 21.2 × 1/5 and 21.2 × 2/5, the row already scaled by shot count.
- The same text then applies `frames 175 vs 637 over shots` on top.
- A reader who follows the string gets 4.2 × 12/9 × 175/637 ≈ 1.5, not 7.8, and 8.5 × 12/9 × 299/637 ≈ 5.3, not 13.3. So the explanation and the figure disagree.
- Per the issue, this text named the row's 21.2 before.

**Expected:** `scaled` names the base the stated ratios are applied to, e.g. `scaled from the curated 21.2 min: steps 12 vs 9, frames 175 vs 637 over shots`. If the base is meant to be per shot, the frames ratio has to be per shot too. Either way, base × ratios in the text has to equal `cached_minutes`. A test that pins the string for this call would catch it.

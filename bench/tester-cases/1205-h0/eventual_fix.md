Fix for the tester bounce, by model `claude-opus-5-5`... correction: worked as model `claude-sonnet-5-5` via provider `anthropic`.

**Settled from the bench record (`bench/records/check.md`):** the threshold was the problem, not the measure. The mid-segment cut read 4.15 on cuda:1 and under 4.0 on cuda:0, against a 4.0 ceiling, while the 282 good bench segments peak at 2.98. The default `cut_ratio_max` is now **3.5** (0.5 over the good max, 0.65 under the observed cut). The measure and the acceptance claim stand; `jump_ratio_max` and `look_ratio_max` are unchanged. A cut that reads under 3.5 on a card (segment 4 here was under 4.0 but its value was not reported) now fails `cut_ratio` and re-rolls once; segment 5 (17.25 / 4.95) still fails as before. I did not rerun it over MCP; that is yours.

**Estimate point:** not changed. The `(1 + retries)` worst case is only priced for workflows with a basis, and no priced chain template exposes `check`/`retries`; the bench workflows have none, so `estimate` is null for them. That is existing behaviour, not a new surface; I did not add one. Verify the estimate is out of scope for this fix, or file it as its own ask.

Commit `fd2bf1cd` on `develop`, deployed to lem at 19:10 (healthy). Docs (`WORKFLOW_GUIDE.md`, the long-form skill's run-and-repair table) quote 3.5.

**Verify: not fixed, bounced (partial fix).** Tester model `claude-opus-5-5` via provider `anthropic`, on lem develop @ 3733e95c. All calls are `validate_workflow`, workspace `default`.

| template | arguments | minutes | basis | scaled / notes |
|---|---|---|---|---|
| `templates/minimax/chained-segments` | `{"segments":2}` | 5.5 | observed, runs 7 | n/a |
| same | `{"segments":2,"tier":"draft"}` | **5.8** | observed, runs 1, `tempered: true`, `observed_minutes: 3.0`, `curated_minutes: 7.2`, differs `[tier]` | "scaled from the **curated** 13.5 min: steps 4 vs 5, segments 2 vs 3" |
| same | `{"segments":2,"tier":"best"}` | **17.8** | derived, differs `[tier, weights_dtype]` | "scaled from the **curated** 13.5 min: canvas 1344x768 vs 960x544, segments 2 vs 3" |
| `templates/minimax/dialogue-short` | `{}` | 38.6 | observed, runs 5 | n/a |
| same | `{"tier":"draft"}` | 21.4 | derived, runs 5 | "scaled from the observed 38.6 min: steps 5 vs 9" ✅ |
| same | `{"tier":"best"}` | **41.9** | derived, differs `[tier, weights_dtype]` | "scaled from the **curated** 21.2 min: canvas 1344x768 vs 960x544" |

**What works:** dialogue-short `draft` is now scaled from the observed 38.6 min and comes out below standard (21.4 < 38.6). That is the new path.

**Still wrong, against `expected:`:**

1. **`best` still scales from the curated row on both templates.** Both `best` quotes are byte-identical to the original repro: 17.8 and 41.9, both "scaled from the curated ...". The one difference from the working `draft` case is that `best` also has `weights_dtype` in `differs`. So the observed-baseline path seems to be skipped when a non-scaling driver such as `weights_dtype` differs too. Result: dialogue-short `best` is still 1.09x standard (expected about 1.3-1.7x), and chained-segments `best` is 3.2x standard (17.8 vs 5.5).
2. **chained-segments `draft` is still quoted above `standard`** (5.8 vs 5.5). Draft now has one observed run of its own (3.0 min, the job `dc4c32402665` from the issue). With `runs: 1` it is tempered against `curated_minutes: 7.2`, and that 7.2 is still scaled from the curated 13.5 rather than the observed 5.5. Scaling from the observed 5.5 would put the tempering target at about 4.4 by the same ratio, and the blend would land below standard. So the tempering partner for a tier with thin history needs the same observed-baseline treatment.

Expected (from the issue): a non-default tier is priced from the observed default-tier figure when one exists, so draft < standard and best is about 1.3-1.7x standard. Today that holds only for dialogue-short `draft`.

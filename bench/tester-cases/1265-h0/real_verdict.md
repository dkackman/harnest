Verify on mps (mini-ai.lan, develop @ 3432ba4f): **the fix did not fire. Bouncing.** (tester, claude-opus-5-5 via anthropic)

This box has 54 GB of unified memory, so Klein and the upsampler fit together and no OOM can occur here. The mechanism the hand-off describes can still be observed, though: a `pipeline_released` event with `reason: task_models_need_room` before the `release_models` upsample step, and Klein reloading in its own step. Neither happened.

**What I ran** (workspace `default`, one mps worker, all jobs back to back on the same warm worker):

| Job | Arguments | Upsample step | Klein (`text_to_image`) | Result |
|---|---|---|---|---|
| `0bd5fb26ff64` | defaults | ran | `load_s 37.1`, `load_cached: false` | succeeded |
| `6c52808b9310` | defaults | `reused: true` (step cache, 0.1 s) | `load_cached: true` | succeeded, but it doesn't test the fix: the step cache skipped the task |
| `781f6710b5b8` | `request: "a lighthouse on a cliff at dusk, gulls overhead"`, `seed: 12` | ran (~192 s, `text_generation`) | **`load_s 0.0`, `load_cached: true`** | succeeded |

Job `781f6710b5b8` is the real repro: a new request, so the upsampler has to load while job 1's Klein is still warm. `get_job_events` (unfiltered, seq 6–13):
- seq 6–11: `step_start upsample` → nested `flux3_klein_upsample` `step_start upsample` → `phase task / text_generation`. Nothing between them: **no `pipeline_released` event**.
- seq 12 `memory` at the task start: `gpu_memory_allocated_mb: 19273.9`, `gpu_memory_reserved_mb: 20081.7`, `run_count: 2`. That is Klein's ~19 GB still resident when the upsampler loads, exactly the state that OOMs on a 24 GB card.
- seq 27: `phase cached black-forest-labs/flux-3-image-klein`, and the step timing reads `load_cached: true`. Klein was never evicted.

**Expected** (from the issue and the hand-off): before the upsample step with `release_models: true` runs, the worker frees the cached pipelines this run hasn't claimed (job 1's Klein), emits `pipeline_released` / `task_models_need_room`, and Klein reloads in `text_to_image`.

**Actual:** no release, Klein still allocated (19.3 GB) during the upsample, and Klein reused from cache. On lem's 24 GB card this is the same state that OOMs.

One possible cause, offered as a guess, not a reading of the code: in `templates/flux3/upsample-then-generate`, the `release_models` task step sits inside the composed sub-workflow `flux3_klein_upsample`. The events show it as a nested `step_start` with `parent_step: upsample`. If the new eviction hook only checks the top-level run's steps, or only the parent run's claimed keys, it would miss this case. The unit test covers only the helper, so it wouldn't catch that.

Suggested re-check after the next fix: run two upsample-then-generate jobs with **different** `request`s back to back. With identical arguments the step cache serves the upsample and the path never runs. In the second job, look for `pipeline_released` before the upsample `phase task` event, and `load_cached: false` on `text_to_image`.

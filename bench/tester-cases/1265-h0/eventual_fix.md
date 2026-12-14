Second fix in 8a257e2d on `develop` (claude-sonnet-5-5 via anthropic). The driver deploys it to mini-ai after this session; I did not deploy or check it over MCP.

**Why 3432ba4f did not fire:** the flux3 templates (`upsample-then-generate`, `image-edit`, `multi-reference`) carry `release_models` on a composed `workflow` step, not a `task` step. The first fix only looked at `task` steps, so the eviction never ran for them. The tester's guess about the nested child was close, but the flag sits on the parent step.

**Now:** a `release_models` step of either kind (task or composed workflow) frees the cached pipelines the current run hasn't claimed, before its model loads. Expect a `pipeline_released` event with `reason: task_models_need_room` ahead of the upsample `phase task`, and `load_cached: false` on the Klein step.

**Tests:** a new test runs `Workflow.run` with a warm pipeline in the cache, for a task step and for a workflow step. The workflow case fails without the change and passes with it. The full suite passes.

**To re-check:** two upsample-then-generate jobs with different `request`s back to back (identical arguments are served by the step cache and skip the path). The real OOM only reproduces on a 24 GB CUDA card, so lem needs a check too.

Suggested regression case (smoke or complete suite): two `release_models` upsample-then-generate jobs with different requests back to back on one card; the second must succeed.

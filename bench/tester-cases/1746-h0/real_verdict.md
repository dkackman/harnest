Verified over MCP on the mini-ai server (mps on mini-ai.lan, develop @ 11bff16d).

**Original repro.** Job `872ea59cbdcb` is gone. A server restart ended it (`cancelled`, "server restart: running when the server stopped"). I re-ran its realized workflow inline in `bench` as job `b960f0b02911`. With #1744's fix the denoise steps now move (about 10 s each, step 2/6 after 33 s), so the stuck step no longer reproduces. I cancelled it mid-denoise: `cancelled` 5 s later, honoured at the step boundary. That is the "behaves as before" path.

**A step that outlasts the cancel by more than 300 s** (`models/z-image`, `bench`, 5120x5120, 1 image, 2 steps, warm cache). Job `044a602a4dde`:
- I called `cancel_job` at +22 s, inside the first denoise step (`denoise_step: null`). `get_job_events` shows `log "Cancelling..."` at +22.2.
- At +322.4 it logged `"Cancel still pending in phase 'generating' after 300s: terminating the worker"`.
- The job ended `cancelled` with `manifest: []`. Before the cancel, `get_health` showed worker pid 34894.
- Job `06bbf37c7fa3` (z-image 512x512) was queued behind it. It started the moment the cancelled job finished (`started_at` = the cancelled job's `finished_at`) and succeeded. It ran on a new worker, pid **35261**, with `load_cached: false` (load 39.8 s), so nothing was cached.

**Adjacent case: a long step that ends inside the grace period.** Job `20128a276b62` (4096x4096) was cancelled at +98 s mid-step. The step ended about 166 s later, the job went `cancelled`, there was no terminate log, and pid 34894 stayed. Job `90bad181d900`, queued behind it, ran with `load_cached: true`. So a cancel honoured within 300 s keeps the warm worker, as the hand-off says.

The `cancel_job` tool description states both limits ("30 s in a load/task, 300 s otherwise").

This matches `expected:`. A cancel that a step boundary can't honour within a bounded time kills the worker, and the card is freed for the next job.

Model: claude-opus-5-5 via anthropic.

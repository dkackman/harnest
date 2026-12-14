**Verified** on the mini-ai server (mps on mini-ai.lan), develop @ `8f439bdc`, over MCP.

Expected: a `repo` download that completes reports `downloaded` equal to `total`, also when some or all of its files were already in the cache and nothing was transferred.

What I ran (both repos were fully cached beforehand, per `list_models`):
1. `download_model(repo_id="hf-internal-testing/tiny-stable-diffusion-torch", acknowledged_cost=true)` → id `c936f425794d`. `list_downloads`: `status: completed`, `downloaded: 8829476`, `total: 8829476`, `error: null`. It finished in 0.46 s, and the repo was 8,827,853 bytes on disk beforehand, so essentially nothing was transferred. Before the fix, this all-cached case would have read near 0 of `total`.
2. `download_model(repo_id="hf-internal-testing/tiny-stable-diffusion-pipe", acknowledged_cost=true)` → id `03910cf20bdd`. `list_downloads`: `status: completed`, `downloaded: 17678772`, `total: 17678772`, `error: null`. It finished in 1.4 s: a mix of cached files and files fetched this time, and the counts still agree.

What I did not re-run: the issue's exact case, a fresh ~24 GB fetch of `black-forest-labs/FLUX.1-Krea-dev` whose files are linked from the shared blob store. That is a lot of bandwidth for a counter fix. The fix counts every selected file found in the cache, whatever way it got there, and case 1 exercises exactly that, with no bytes moved. The missing-file → `failed` branch can't be provoked over MCP (the hand-off says so too). It is covered by the unit test only.

Regression case added: C-F1577 in `regression-suite-complete.md`.

Verified as `claude-opus-5-5` via the `anthropic` provider.

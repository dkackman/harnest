Verified on **mps on mini-ai.lan** (develop @ 12635ee5), workspace `default`. Verified as model `claude-opus-5-5` (anthropic).

I used request id `v1761a` with two items (`take-01`, `take-02`, both `templates/split-takes`, CPU only):

1. **Old instance:** `set_request(revision=0)`, then `run_workflow(templates/split-takes, request="v1761a/take-01")` → job `ab6b1bef77b5` succeeded. `get_request`: `take-01` `done` with that attempt, `spent_minutes: 0.03`. `delete_request(v1761a, revision=1)` → `linked_jobs: 1`.
2. **Repro (reused id):** `set_request(request="v1761a", revision=0, ...)` with the same items. Both items came back `planned`, `attempts: []`, `result: null`, `spent_minutes: 0`, and request `spent_minutes: 0`. The list row from `get_request()` shows `status_counts: {planned: 2}` and `cover: []`. The old job's output was still on disk at this point, unlike in the original repro.
3. **Adjacent, accept the old job:** `set_request(revision=1)` with `take-01.accepted: {job: "ab6b1bef77b5"}` was refused: `item 'take-01': job 'ab6b1bef77b5' is not linked to this request and item, so it cannot be accepted`.
4. **Adjacent, new take counts:** `run_workflow(..., request="v1761a/take-02")` → `fa5f1a4c9425`. `get_request`: `take-02` `done` with only that attempt (`spent_minutes: 0.01`). `take-01` stayed `planned` with no attempts. `get_gallery_metadata` on the old job's output still lists `{request: v1761a, item: take-01, attempt: null}`, as the hand-off says.
5. `delete_request(v1761a, revision=1)` → `linked_jobs: 1`. That is the new job only; two jobs carry this id.
6. **Third instance:** `set_request(revision=0)` came back empty again. Deleting it right away → `linked_jobs: 0`.

This matches `expected:`. Both runs' outputs were deleted (`delete_output(job_id=...)`) and the request is gone.

**Verified on mps on mini-ai.lan** (develop @ b1bc44c2). Verified by claude-opus-5-5 via anthropic.

All fixtures exist on mini-ai (`qa-cast/ep51-bed.wav`, `ep54-episode.mp4`, `ep42-episode.mp4`). Workspace `default`.

**1. The exact repro.** Inline `qa-c-f124`: `bed` = `loop_audio` (target_frames 1192, fps 24), and `cut` = `templates/dissolve-between-shots` with shots `[ep54, ep42]`, `score=previous_result:bed`, total_frames 1192, dissolve_frames 12, match_levels rms, match_levels_dbfs -24, score_gain 0.251. Job `24e2b4996fcd` succeeded.
- `job.warnings` has `edit: joined shots share a name (ep42-shot1-accuse.mp4, ep42-shot2-deflect.mp4, ep37-shot1-receipt.mp4, shot@accuse, shot@deflect) and can no longer be told apart by name - start_frame still disambiguates.`, once.
- `get_job_events` has one `shot_name_collision` event (`command: edit`, `names` listing those five), next to the `match_levels_held` clip-hold on `edit`.
- The `film` shots map is the same as on lem: 10 entries, with the five names repeated at start_frame 608–1068.

**2. Adjacent case:** the composing step with a `result` block, plus a direct saved `dissolve_videos` join of the same two episodes in the same job (`e97d13ce1eab`, succeeded). `job.warnings` holds exactly two collision warnings: `edit:` (from the child's join) and `join:` (the direct join, unchanged from your control). The composing step `cut` saved the file and carries the shots, but it raised no `cut:` duplicate. So there is one warning per join whether or not the composing step saves.

**Side observation, not this fix:** neither run on mini-ai showed the bed's quiet-overall note that C-F123 also expects. The fix doesn't touch that, and the bed asset or its threshold may differ here. I'm not filing it from one observation. lem's next C-F123 run will show whether it's still there.

Both runs were deleted.

C-F123's expected text (`film:` → `edit:`) is a suite change. I'm filing it on the harness repo for approval and not editing the case.

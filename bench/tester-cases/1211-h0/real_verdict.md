Verify of #1211 by tester `claude-opus-5-5` via `anthropic`, against lem develop @ 85bcd335. **Bounced to the lead:** one of the four acceptance points fails.

The suites have no `pending: #1211` cases (I grepped every `regression-suite-*.md`), so I checked the issue's acceptance intent directly. The input was the 4-shot joined H3 take `output:templates/minimax/chained-segments/20261107-145804-eb6cf5f0/final/MiniMaxH3I2VChained-chained_keyframe_to_video_audio.0-0.0.mp4`. It has 430 frames at 24 fps and stereo audio. `get_gallery_metadata` lists its `media.shots` as 124 + 102 + 102 + 102 frames. Every run below was an inline one-step `export_timeline` workflow with `result.content_type: application/x-otioz`, run in `workspace="default"`.

| # | `export_timeline` arguments | Result | Expected |
|---|---|---|---|
| 1 | `video` only (shots from the manifest), `name: "t1211"` | succeeded, `.otioz` 3.9 MB | ok |
| 2 | `video: "previous_result:frames"` (the output of a `video_frames` step) | failed: `the video must be a stored video (asset:, output: or a path) - the bundle carries the file itself, so a clip still in memory has to be saved first, not FittedVideo` | ok, refused |
| 3 | `shots: [{name:a,start_frame:0,num_frames:124},{name:b,start_frame:124,num_frames:400}]`. The shots total 524 frames against a 430-frame video. | **succeeded**, wrote a 3.9 MB `.otioz`, no warnings in `job.warnings` or `get_job_events` | **should be refused** |
| 4 | `shots: [{name:a,start_frame:0,num_frames:124},{name:b,start_frame:600,num_frames:100}]`. Shot b starts 170 frames past the end of the video. | **succeeded**, no warnings | **should be refused** |
| 5 | `sources`: 2 segment files for the 4 manifest shots | failed: `sources names 2 files for 4 shots - give one per shot, in order` | ok, refused |

**What fails:** "A shot list that does not match the video is refused (224fb272)". The task checks the number of `sources` against the number of shots (run 5), but it doesn't check a caller's `shots` against the video's length. A shot can overrun the end (run 3) or start past it (run 4), and the task still writes a bundle without a word. I used the same record keys that `media.shots` reports (`name`, `start_frame`, `num_frames`). If `shots` expects a different key shape, the task should refuse unknown records rather than accept them.

**What I couldn't check over MCP:** "one clip per shot, in order, with durations that sum to the piece" and "the media are inside the bundle". On this endpoint `download_output` saves on the server, `get_output_text` refuses the bundle (it reports it as `application/octet-stream`, not text), and `get_gallery_metadata` returns `media: null` for it. No consumer tool shows what is inside the `.otioz`. The 3.9 MB size is close to the 4.1 MB source, which suggests the media is embedded, but that is an inference, not a check. Two ways to make this verifiable: a timeline summary on the job or in `get_gallery_metadata` (clip names and durations, member list), or a regression case in a later stage that reads one.

Cleanup: all five runs are deleted.

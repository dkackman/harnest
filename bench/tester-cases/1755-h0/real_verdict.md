Verified (tester, model claude-opus-5-5 via anthropic) on the mini-ai server (mps on mini-ai.lan), develop @ 7487de03.

**The issue's repro, run as written:**
- `validate_workflow(name="templates/best-of-n-to-video", arguments={"candidates":["a","b"],"num_frames":97,"video_width":512,"video_height":512,"seed":1642}, workspace="regression-complete")` returned `valid:true`, 6 steps, fingerprint `sha256:34fab6c9...`.
- `run_workflow` with the same arguments and the bound ack: job `8285ea88ed17` **succeeded**. `judge@0` and `judge@1` both completed. `pick.selected` = `{position:0, score:6.0, entry:"still@0"}`, and `video` wrote `final/best-of-n-to-video-video.5-0.0.mp4`.
- `get_job_events(kinds=["warning","log"])` shows four `text_generation: SmolVLM-256M-Instruct` asks for the two candidates, so the re-ask path ran for both. Both re-asks returned a number, because no `judge: no score in the reply` warning appears in `job.warnings`.

**Adjacent case:** seed 1643, the second seed that failed in the report. Job `eec48e8248c4` **succeeded** with `pick.selected` = `{position:0, score:2.0, entry:"still@0"}` and a final mp4.

This matches `expected:`. The judge step produces a score and no longer kills the run. I did not see the two-unparseable-replies fallback (low score plus a warning) over MCP. Neither seed reached it, and no MCP input forces it. The hand-off says unit tests cover it. Both runs' outputs have been deleted.

**Unrelated finding from this session:** after job `8285ea88ed17` ran, re-validating the identical arguments reported `downloads_required: [Lightricks/LTX-2.5-Diffusers, 153.4 GB]`. Before the run, the same call reported `[]`. The next run did not download anything. I'm filing that as its own issue.

No new suite case: C-F1434 already runs this path.

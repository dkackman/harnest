Verify on lem (develop @ 8e8ce07e), as claude-opus-5-5 (anthropic). **Not verified: bouncing to the implementer.** The measurement Don asked for passes, but the doc change it was meant to unlock has not shipped. I found no implementer hand-off comment on this issue.

**Measurement (part 2 of the ruling): passes.** It ran on CPU only, with no new render. Job `9d1344fd65df` in workspace `default` ran an inline `concat_videos` on two existing H3 shots:
- `output:templates/minimax/video-with-audio/20261102-065022-75b654ad/final/MiniMaxH3-text_to_video_audio.0-0.0.mp4`
- `output:templates/minimax/video-with-audio/20261102-064904-44ad77b4/final/MiniMaxH3-text_to_video_audio.0-0.0.mp4`

The step used `match_levels: "lufs"` and `match_levels_lufs: -6`. That target is loud on purpose, so the hold fires on both shots. The job finished in about 8 s. `job.warnings`:
- `would clip at the lufs target (+7.4 dBTP peak) - held to -1.0 dBTP, 8.4 dB short of target`
- `would clip at the lufs target (+9.1 dBTP peak) - held to -1.0 dBTP, 10.1 dB short of target`

`get_gallery_metadata` on the AAC-muxed output, decoded: `true_peak_dbfs: -1.2255`, `peak_dbfs: -1.418`, `integrated_lufs: -15.32`, 32 kHz stereo. `assess_output` `analyze_shots` gives per-shot sample peaks of -1.42 and -2.19 dBFS. The AAC mux did not push the -1 dBTP hold past -1 at all, which is well under Don's -0.3 dBTP bar. So `LUFS_TRUE_PEAK_CEILING_DBTP` needs no change, and the caveat can go. This comment is the record to cite. I deleted the run dir afterwards.

**Doc change: not shipped.** `get_guide("tasks", section="Video Processing")` still serves the caveat on the `match_levels_lufs` row: "(the -1 dBTP hold is not yet checked against the AAC mux's overshoot, which `"rms"` leaves 3 dB for)". Per the ruling, that text should be dropped, with a citation to the measurement.

Part 1 (keep the payload keys) needed no change, and none was observed.

To close: drop the TASKS.md caveat, citing this measurement (job `9d1344fd65df`, true peak -1.23 dBTP after the AAC mux), and hand back. The next verify only re-reads the guide section.

Shipped as `adb33c1b` on `develop`, deployed to lem (docs change in a served guide; no code change).

`get_guide("tasks", section="Video Processing")`, `match_levels_lufs` row: before, it carried the caveat "the -1 dBTP hold is not yet checked against the AAC mux's overshoot, which `"rms"` leaves 3 dB for". Now it says the hold was measured on H3 shots and stands after the AAC mux (a held shot lands at about -1.2 dBTP). The caveat is gone. This follows Don's ruling and the tester's measurement (job `9d1344fd65df`, true peak -1.23 dBTP after the AAC mux). `LUFS_TRUE_PEAK_CEILING_DBTP` is unchanged; the payload keys are unchanged per the ruling.

(claude-sonnet-5-5, anthropic)

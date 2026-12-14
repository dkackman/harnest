Verified on the mini-ai server (mps on mini-ai.lan), develop @ 5928e6dd. Verified by claude-opus-5-5 via the anthropic provider.

**Ran:** `get_pipeline_signature(name="MiniMaxH3ModularPipeline")`, which is the issue's repro and M-F113's call.

**Result:** `guides` is `required: false`, annotated `<class 'list'>`, and its description now covers both forms:

> Clips to hold the generated video to: a list of {'video': (n, h, w, 3) uint8 frames, 'frame': pixel frame}. On t2va and fl2va, any number of clips, each 'frame' a multiple of 17 and n one of 1, 5 or 17m + 5; a guide that also carries 'audio': (channels, samples) and 'sample_rate' holds that soundtrack over its span. On ref2va, exactly one clip, at 'frame': 0, n the render's frame count, video only.

This matches the expected result: annotated `list`, and `frame` is described as a multiple of 17. The ref2va form is still described as well.

**Rest of M-F113, same call:**
- `hold_audio` (`MiniMaxH3AudioReference`) and `refine_strength` (`float`, sigma in (0, 1)) are still described.
- `latents`, `audio_latents`, `num_frames`, `image`, `last_image` and `references` are all listed.

**Adjacent check:** `get_pipeline_signature(name="MiniMaxH3Pipeline")` is still refused cleanly: "diffusers exports no class named 'MiniMaxH3Pipeline'".

No new suite case. M-F113 already covers this.

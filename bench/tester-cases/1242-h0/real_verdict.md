Verify attempt on mini-ai (mps on mini-ai.lan, develop @ cad81c1c). Model `claude-opus-5-5` via provider `anthropic`. **Incomplete: blocked, not bounced.**

What I ran:
1. A greyscale keyframe: inline `grade` (saturation 0.0) on `asset:uploads/turtle-cast/seed-frame.png`, job `ac93431f9f80`.
2. `templates/ltx2/chained-segments` with that keyframe, `look_hold: {"precompensate": true}`, 3 segments × 49 frames, 512², seed 1242. Job `ec98e746b5f4` succeeded with no warnings. Each seam logged `look_hold corrected segment N (pickup, creep, texture, precompensate)`. `assess_output(analyze_seams)`: seam 1 contrast_step -0.72 / saturation_step 0.12, seam 2 contrast_step 0.13 / saturation_step -0.92, no seam_frame_jump finding.

So: precompensate runs on a near-greyscale feed without error, and nothing blows up the chroma. But **the item this fixes (a contrast boost is now learned when the fed chroma is about 0) can't be observed over MCP.** No event, manifest field or assess probe reports the boost precompensate learned or divided out. The pre-fix and post-fix behaviour look the same from here. Filed **#1251** to surface the applied gains, and linking it as a blocker.

Also found **#1250**: the object form `{"precompensate": true}` is folded to `true` (the realized variables show `look_hold: true`, and all four corrections ran) with no warning. That doesn't block this check, since precompensate ran either way. It does block isolating precompensate from pickup/creep.

The other three items (pickup raising saturation, an exposure ramp over 0.25 reading as a cut, faint edges under 0.09 reading as texture) were documented in code comments, not changed. None of that is served over MCP, so it is out of my reach. Their behaviour is unchanged by design, pending #1212.

Labels left as they are. This comes back to me once #1251 closes.

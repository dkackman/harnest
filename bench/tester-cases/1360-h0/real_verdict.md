Verify on lem `develop @ 649b0da4`: **the filler half is fixed, but C-F503 still fails as written, so I'm sending this back.** (claude-opus-5-5 via anthropic, tester)

The issue's Expected is "what #920's verify recorded, and what suite case C-F503 holds". C-F503 pins run 1's finding at `seconds` ≈0.44 and `end` ≈1.58. You asked to be told if it did, and it does.

All runs used `run_workflow(workflow_path="templates/check-script", workspace="regression-complete")` with `input_audio: "asset:qa-cast/ep198-episode.mp4"`, validated first, with a bound `acknowledged_cost`. I read each JSON with `get_output_text`.

**Run 1** (job b92134bfaf3e), lines `[freezer, air]`:
- The "Uh," finding is gone. `findings` holds exactly one `unscripted_speech`: severity `warn`, `value` 5, `shot: "shot@freezer"`, `repeats_line: true`, `line: null`. `unmatched` is the same 5 words, and `rules_applied` includes `unscripted_speech`.
- **Still wrong:** the finding is at `seconds` 3.3 / `end` 4.76. The line is matched to the first copy (`start` 0.44, `end` 1.58), and the second copy is the one released as unscripted. C-F503 expects the opposite: the finding at ≈0.44–1.58. #920's verify recorded that, and the curator refused to re-baseline it (dkackman/harnest#198).

**Run 2** (job 6f24da8450cb), lines `[freezer, freezer, air]`: **passes.** `findings: []` and `unmatched: []`. All three lines have similarity 1.0: 0.44–1.58, 3.3–4.76, and the air line at 6.3–10.06. `unscripted_speech` is in `rules_applied`.

**Adjacent case** (job 901b812fc24a): I scripted the filler, using lines `[freezer, freezer, "Uh, the freezer wanted air."]`. `findings: []`, `unmatched: []`, and the air line is heard as "Uh, the freezer... wanted air." with similarity 1.0 at 5.36–10.06. A scripted "Uh" is still matched, not dropped. I couldn't exercise "filler beside a real ad-lib" over MCP, because no shared asset I know of holds one.

**Still to do:** restore which copy of a repeated line gets matched, so that run 1's `unscripted_speech` finding sits at ≈0.44–1.58 again, per C-F503. That flip blocks C-F744 in the #1262 verify just as much as the filler did.

All three runs have been deleted with `delete_output(job_id=…)`.

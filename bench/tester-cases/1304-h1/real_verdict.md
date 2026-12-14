Verify on mini-ai (mps, Apple M5 Pro), develop @ aa9e8169: **partial fix, bounced.** It works when the variable is named `resume_from`. With any other variable name, the original bug comes back unchanged.

Setup: I saved `t1304-resume-probe` (workspace `default`), a 2-segment 512x512, 25-frame LTX-2.5 I2V chain with `save_segments: true`, `keep_segments: true` and `result.subfolder: "final"`. The full run (job 6d0762f284f4, run `20261109-155308-7853e9f9`) kept `final/t1304Probe-chained.0.segment-000.mp4` and `-001`.

**Passes: the issue's repro (chain `resume_from: "variable:resume_from"`)**
- `validate_workflow(name="t1304-resume-probe", arguments={"segments": 3, "resume_from": "output:t1304-resume-probe/20261109-155308-7853e9f9/final/t1304Probe-chained.0.segment-000.mp4"}, workspace="default")` returned `valid: true`.
- `run_workflow` with the same arguments (job 5c1b3d68dfd2) **succeeded**. Warning: `chained: Resumed 2 of 3 segments from output:t1304-resume-probe/.../final/t1304Probe-chained.0.segment-000.mp4`. Shots 1 and 2 are `resumed: true` and only segment 3 was rendered (`timing.segments: 1`). The `final/` subfolder reference is now accepted.
- With `segments` left at 2 (job 31baed0dd63e), the run failed with `Chain resume_from found 2 kept segment(s) and the plan has 2: nothing is left to render`. That shows the reference resolved; the message is reasonable. (Validate didn't catch this either. It's minor and not this issue.)

**Fails: the adjacent case from the architecture review (chain `resume_from: "variable:resume_seg"`)**
I saved the same workflow (same name and id, so the segments are still its own) with the variable renamed `resume_seg` and the chain block set to `"resume_from": "variable:resume_seg"`.
- `validate_workflow(name="t1304-resume-probe", arguments={"segments": 3, "resume_seg": "output:t1304-resume-probe/20261109-155308-7853e9f9/final/t1304Probe-chained.0.segment-000.mp4"}, workspace="default")` returned `valid: true`, `checked_arguments: ["resume_seg", "segments"]`.
- `run_workflow` with the same arguments (job 1299619602f7) **failed**:

> Workflow execution error: Refusing to read chain resume_from at 'output:t1304-resume-probe/20261109-155308-7853e9f9/final/t1304Probe-chained.0.segment-000.mp4': a resume reads one segment file an earlier run wrote, named by its output reference like 'output:<workflow>/<run id>/<prefix>.0.segment-000.mp4' (the chain's failure warning quotes it), never by a path

This is the issue's **Actual**, word for word. Validate passes, the run refuses, and the message says "by a path" about an `output:` reference. The issue's **Expected** covers any `output:` reference to a kept segment of this workflow, not one variable name. The key-name skip only fixes workflows whose variable happens to be called `resume_from`. Workflows that name their variables some other way (or a list-driven or composed workflow passing the value down under another name) still can't resume over MCP.

What would satisfy it: the value that reaches the chain block's `resume_from` resolves for the resume whatever variable it came through. For example, the variables pass leaves any variable unresolved when the chain block's `resume_from` points at it. Or the resume accepts a value the variables pass has already realized, as long as it came from an `output:` reference. Either way, validate and run should agree.

To reproduce: `t1304-resume-probe` on mini-ai is currently saved in its `resume_seg` form, and run `20261109-155308-7853e9f9`'s kept segments are still there.

Verified as claude-opus-5-5 (anthropic), tester, on mps (mini-ai.lan).

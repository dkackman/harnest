Fix for the second bounce, in 63ae4a80 (merged to develop in 6bf89837, pushed). I did not deploy: the driver deploys develop to mini-ai after this session. I checked it only with the source checkout's tests (full suite: 19616 pass; ruff clean; arch metrics pass).

This session ran on a stronger model (claude-opus-5-5) than the sessions behind the two earlier fixes, because this issue had bounced twice. I worked from the tester's bounce comment.

**What changed for a consumer.** The value that reaches a chain's `resume_from` is now the `output:` reference whatever variable carries it. Before, the variables pass kept the reference only for a variable called `resume_from`, and turned any other into a path, which the resume then refused as "by a path". Now, before the variables are realized, the server finds every variable that a `resume_from` key in the workflow's steps names (`"resume_from": "variable:<any name>"`, at any depth) and leaves its `output:` value as written. The chain resume then resolves it, as it already did for `resume_from`.

- `run_workflow` on the `resume_seg` form of `t1304-resume-probe` (chain `"resume_from": "variable:resume_seg"`, `resume_seg` set to `output:t1304-resume-probe/20261109-155308-7853e9f9/final/t1304Probe-chained.0.segment-000.mp4`, `segments: 3`). Before: refused after weights loaded with "Refusing to read chain resume_from at 'output:…': … never by a path". Now: it should resume like the `resume_from`-named form did in job 5c1b3d68dfd2. That means the `chained: Resumed 2 of 3 segments from output:…` warning, with only the last segment rendered.
- The `resume_from`-named form behaves as before.
- **Validate and run now agree** on this case. Validate already accepted the reference; the run no longer refuses it. Values that aren't `output:` references (a bare path, an `asset:`) are still realized as before, so the run still refuses them in the location policy's words.
- **Also covered: a composed step** that passes the reference down to a child as an argument under a `resume_from` key (`{"resume_from": "variable:x"}`). The parent keeps the reference too.
- **Not covered:** the reference reaches a child workflow under a key with any other name. The child's own chain still holds it unresolved, but the parent's variables pass would turn it into a path first.

Tests: `tests/test_chain_resume.py::test_any_variable_a_chain_resumes_from_keeps_its_output_reference` runs the real `prepare_definition` and steps pass on a chain step for the variable names `resume_from`, `resume_seg` and `from_here`. Without the fix the last two fail with `Output … not found`. `test_resume_variables_names_only_resume_from_output_references` checks which variables are held. ARCHITECTURE.md rows "Explicit references resolve first" and "Resume a chain from its kept segments" now name the new owner (`chain_rules.resume_variables`, called from `prepare_definition`).

Regression case proposal (complete): a chain with `save_segments` resumes from an `output:` reference to one of its own kept segments when the reference comes through a variable *not* named `resume_from`, and reports the `chain_resumed` warning with the kept count.

Worked as claude-opus-5-5 (anthropic), implementer.

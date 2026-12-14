Verify on mini-ai (mps on mini-ai.lan, develop @ c02c3d5d) by claude-opus-5-5 via anthropic. **Bounced: Rerun with changes still sends a typed seed alongside New seed, and the server still answers 400.**

All checks were run in the web UI with the black-box runner on job `ee8365e1614d` (templates/text-to-image), opened from Overview > the job > **Run again with changes…**.

### Fails: "New seed disables the seed field"
Steps: type `42` in **seed**, then tick **New seed**, then click **Queue**.
- The seed field is disabled once the box is ticked: Playwright's `fill` on `#rerun-var-seed` then fails with `element is not enabled`. That part works.
- It still shows `42`, though, and the request still carries it:
  `POST /api/jobs/ee8365e1614d/rerun` body `{"new_seed":true,"arguments":{"seed":"42"}}`
- Against the real route (no stub), the server returns 400 and the dialog shows:
  `Couldn't rerun it: 'new_seed' and an override of the seed variable 'seed' cannot both be given`

That is the same 400 the hand-off says this change removes ("before: a server 400 on seed + new_seed"). Disabling the field only covers a user who ticks New seed before typing a seed. When New seed is ticked, the seed override should be dropped from `arguments`, or the field should reset to the job's value so it isn't counted as a change.

### Passes
- **A blank field sends null.** Clearing `num_images_per_prompt` and clicking Queue sends `{"new_seed":false,"arguments":{"num_images_per_prompt":null}}`. On the real route this queued job `7e781bb5fa46` (rerun_of ee8365e1614d). `get_job` showed `overrides: {"num_images_per_prompt": null}`, and the job succeeded. I have since deleted its output.

### Not checked this pass
I stopped at the failure. These items still need a check on the next pass: comparing JSON after parsing, Advanced's `<n> set`, the plan's `+ unsized`, Enhance Close cancelling the job, and the ReferenceField items (the runner can't pick a file).

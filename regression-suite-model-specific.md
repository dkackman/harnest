# Regression suite — dw MCP server — model-specific level

Niche checks tied to a particular model, pipeline, or LoRA/adapter quirk —
not general-purpose behavior any model could hit (see
[`regression-suite-smoke.md`](regression-suite-smoke.md) for the exact line
between general-purpose and niche). Opt-in only: `./run-regression.sh
model-specific` (or `all`, which also runs the other three files). Expect
these to be slower and more expensive — a model load, a specific
checkpoint, a particular sampler/scheduler combination — which is exactly
why they're kept out of the default cadence.

Workspace: `regression-model-specific` — kept separate from the other
levels' workspaces so a model-heavy run never skews their timings or
clutters their fixtures. Case IDs in this file use the `M-` prefix
(`M-F001`, `M-P001`, ...) so they never collide with the `S-`/`C-`/`SE-` IDs in
the sibling suites — the regression agent's duplicate-issue search is keyed
on the full prefixed ID. Full run mechanics (fixtures vs. outputs, cleanup,
the final sweep) live in `agents/regression/`, not here.

Maintained by the regression agent, run via `run-regression.sh`, and grown
by the implementer/tester too (see "Adding a case" below). Each case is
intent + expected result, not a pinned tool/param name — confirm the exact
call shape against the live tool schema each run, since the server evolves.
This file only ever grows with new cases and fixtures; it holds the durable
test, never a log of runs. A case that passes gets no edit — status for a
failure lives on the GitHub Issue it produced, and a measurement — a `-P`
case's timing, or anything a case's `metrics:` line names — lives in
`regression-perf/<case>.jsonl` (see `regression-perf/README.md`); neither is
a note appended here. No agent may delete, weaken, or rewrite
an existing case, including one it thinks has become too expensive or not
worth what it costs — see "Removing a case" below.

## Adding a case

The implementer and the tester both grow these suites, not just the
regression agent — see `regression-suite-smoke.md`'s "Where a case
belongs" for which file. Use the existing case format (intent + `expected:`
+ `cleanup:`, plus `metrics:` when a number the case yields — a size, a count
— matters as a trend and should be logged in `regression-perf/`; seed that
file with the reading you just took, and do the same for a new `M-P` case's
timing), the next unused `M-Fnnn`/`M-Pnnn` ID, and a `source:` line
naming who added it and why (e.g. `source: implementer, fix for #42` or
`source: tester, found while running TESTER_TASK.agent.md`). Name the
model/pipeline/checkpoint the case depends on explicitly in its body — a
model-specific case that doesn't say which model it needs is useless to a
future run. No separate approval step — the regression agent already grows
these files unsupervised when it notices gaps; a case either of you adds is
the same kind of edit.

**No case may depend on chance.** A generative model with no seed draws a
different take each run, so a case never asserts what an unseeded output
*contains*: its loudness, its content, what a judge scores it. Pin `seed`,
or assert only what the server owes on every take, such as a shape, a
duration, or a warning when the take is unusable (S-F007 is the model). A
case that fails one run in ten teaches every agent to ignore it, and a
release gate can't tell that from a regression.

## Removing a case

No agent may remove or rewrite an existing case on its own judgment. If a
case looks too expensive, too flaky against things outside the server's
control, or no longer meaningful, or its `expected:` predates a verified
fix, propose dropping or changing it with a GitHub Issue on the harness
repo, `dkackman/harnest` (where this file lives, not the ticket repo),
naming the case id, the reasoning and the evidence (the issue that changed
the behavior), labeled `suite` + `status:needs-approval`. Every agent files
this directly, the implementer included (it has no suite files checked out
to edit anyway), and so does the curator's audit (`run-curate.sh`). Leave
the case exactly as written until it's ruled on.

A curator review session (the loop, `harness/drivers/loop.py`) rules on each request:
- it **applies** what the record settles: a stale reference, or an
  expectation that a verified or `breaking-change` issue changed on
  purpose;
- it **denies** an edit that would make a failing case pass with no such
  record;
- it **escalates** judgment calls to Don (`owner:don`): cost against
  coverage, moves and merges, retirements from an audit, the security
  suite beyond a stale reference, and anything touching more than 3 cases.

The one edit made without a request is the tester removing a feature
stage's `pending: #NN` line when that stage verifies.

## Fixtures

Durable contents of `regression-model-specific` that persist across runs.
Add a line when a case starts relying on one; remove the line (and the
fixture) when nothing uses it anymore.

- `asset:upscale/src-480x272.mp4`, `asset:upscale/src-480x272-silent.mp4`,
  `asset:upscale/src-640x360.mp4` (M-F060, M-F061). No dw task resizes
  a video, and LTX can't render 272 rows, so these are made off-box, once, from the shared
  `asset:qa-cast/ep3-shot1-incident.mp4` (960×544, 24 fps, stereo). Download that file with
  `download_output`, then:
  - `ffmpeg -i in.mp4 -vf scale=480:272 -r 24 -frames:v 121 -c:v libx264 -c:a aac -shortest src-480x272.mp4`
  - the same command with `-an` in place of `-c:a aac -shortest`, giving `src-480x272-silent.mp4`
  - the first command with `scale=640:360` (16:9), giving `src-640x360.mp4`

  Put each in the workspace's own asset library, `upscale/` under the `workspace`-origin
  root `list_assets(workspace="regression-model-specific")` reports (on lem,
  `~/diffusers-workspace/regression-model-specific/assets/upscale/`), and confirm with
  `get_gallery_metadata("asset:upscale/<file>")`. Not `upload_asset`: an upload always
  lands under `uploads/`, so `asset_name="upscale/<file>"` gives `asset:uploads/upscale/<file>`,
  which no case names. Made this way on 2026-10-01 for #548 (480×272 and 640×360, 24 fps,
  121 frames, 5.04 s, 32 kHz stereo at −16.42 LUFS, the silent one with no audio stream).
  Until they exist, M-F060 and M-F061 record "fixture missing" and skip. That is a note for
  Don, not an issue.

- `asset:upscale/ref-960x544-stretch.mp4` (M-F060): the composition reference, a plain 2x resize of
  `asset:upscale/src-480x272.mp4`. To make it on any server: run one utility job with `fit_to_model` on
  `asset:upscale/src-480x272.mp4` at 960×544, `mode: "stretch"`, in workspace `regression-model-specific`.
  Then `keep_output` the result as asset `upscale/ref-960x544-stretch.mp4`, `delete_output` the job, and
  confirm with `get_gallery_metadata` that it is 960×544, 121 frames, 24 fps. On lem, the existing
  `mf060_ref_resize/20261128-023851-bf69f700/...` output can be kept instead of re-running the job. If the
  asset is missing, make it before the run. If the source fixture is missing, M-F060 already skips.

- `asset:refine/src-512x288.mp4` and `asset:refine/src-384x288.mp4` (M-F064, M-F065).
  These are LTX-2.5 clips with their own soundtracks, made on-box. The
  first is 512×288 (16:9, the refine-clip default size) and the second 384×288 (4:3, the
  wrong aspect). For each one:
  1. Run `templates/ltx2/text-to-video` in workspace `regression-model-specific` with
     `arguments={"width": 512, "height": 288, "num_frames": 121, "seed": 543}`, or `"width": 384`
     for the second. Quote its `plan.estimate` as `acknowledged_cost`.
  2. `keep_output` its final mp4 as asset `refine/src-512x288.mp4` (or `refine/src-384x288.mp4`)
     in the same workspace, then `delete_output(job_id=<id>)`.
  3. Confirm with `get_gallery_metadata` that the asset is the stated size, has 121 frames at
     24 fps, and has an audio stream.

  M-F094 (and the complete-suite case that absorbed M-F066) also needs a source with **no** audio stream. It uses `asset:refine/src-512x288-silent.mp4`,
  made on-box with an inline `loop_frames` workflow (as in #549's verify) in workspace
  `regression-model-specific`, then `keep_output` of its mp4 as that asset. Confirm with
  `get_gallery_metadata` that it is 512×288, has 121 frames and has no audio stream. The M-F061
  fixture `asset:upscale/src-480x272-silent.mp4`, or any mp4 whose `get_gallery_metadata` shows no
  audio stream, will also do. If none exists, C-F249 (complete suite, which absorbed M-F066) records "fixture missing" and skips its arm B.
- `asset:ic-alpha/priya-cutfree-145f.mp4`: the cut-free 145-frame source `C` of the alpha-matte
  bracket cases; the case that defines `C` gives the setup that makes it when it is missing, and
  says to keep it. (Line added by the regression agent, claude-sonnet-5-5 via anthropic, final sweep
  2026-11-27.)
- `asset:qa-guides/ep6-22f.mp4` and `asset:qa-guides/ep6-30f.mp4`: 22- and 30-frame, 24 fps
  cuts of `asset:qa-cast/ep6-cold-open.mp4` (shared: 124 frames, 960×544, 24 fps, with audio),
  for the #694 guide-VRAM cases (M-F118 to M-F125 from plan v2). They are the same clips as
  `regression-complete`'s C-F296 fixtures, made again in this workspace so the levels don't share.
  If `list_assets` in `regression-model-specific` lacks either one, make them CPU-only:
  1. `save_workflow(name="m-guide-clips", ...)`, a task-only workflow with two steps:
     - `v22`: `loop_frames(video="asset:qa-cast/ep6-cold-open.mp4", num_frames=22)`;
     - `v30`: `loop_frames(video="asset:qa-cast/ep6-cold-open.mp4", num_frames=30)`.
     Each step writes a 24 fps video file.
  2. `run_workflow(workflow_path="m-guide-clips", acknowledged_cost=true, wait_seconds=55)`.
  3. `keep_output` each mp4 under its asset name.
  4. Confirm with `get_gallery_metadata` that they have 22 and 30 frames at 24 fps.
  5. `delete_output(job_id=<id>)`, then `delete_workflow("m-guide-clips")`.
  The 124-frame guide in those cases is `asset:qa-cast/ep6-cold-open.mp4` itself. M-F603 and M-F605
  (moved from C-F300 and C-F303) use these two clips too.
- `asset:qa-guides/ep21-39f-audio.mp4`: a 39-frame, 24 fps cut of `asset:qa-cast/ep21-shot1-receipt.mp4`
  with its own audio (about 1.62 s), for M-F606 (moved from C-F304). It is the same clip as
  `regression-complete`'s C-F296 fixture, made again in this workspace. If `list_assets` in
  `regression-model-specific` lacks it, make it CPU-only with C-F296's `v39`, `a39` and `p39` steps
  (`regression-suite-complete.md`) in a workflow saved as `m-guide-clip-39`, `keep_output` the `p39` file
  under this name, confirm with `get_gallery_metadata` that it has 39 frames at 24 fps and an audio stream
  of about 1.62 s, then `delete_output(job_id=<id>)` and `delete_workflow("m-guide-clip-39")`.
- Masks for the #1062 regional-edit cases (M-F214–M-F222), in `regression-model-specific` under
  `asset:h3-mask/`. M-F215 builds them, and every case that uses them names M-F215 in its `Setup:`
  line. The take they cut is `asset:qa-cast/ep6-cold-open.mp4` (shared; 124 frames, 960×544,
  24 fps, with audio), which matches `templates/minimax/video-with-audio`'s canvas.
  - `h3-mask/region.png`: 960×544, white over one object in the take's first frame, black
    elsewhere. It covers between 2% and 50% of the frame.
  - `h3-mask/black.png` (all black) and `h3-mask/white.png` (all white): 960×544.
  - `h3-mask/region-480.png`: `region.png` resized to 480×272.
  - `h3-mask/region-124f.mp4` and `h3-mask/region-141f.mp4`: `region.png` held for 124 and 141
    frames.
- Sources for the #1064 IC-LoRA cases (M-F223–M-F229, M-F250–M-F257). The base clip is the shared
  `asset:qa-cast/ep6-shot1-priya.mp4` (960×544, 124 frames, 24 fps, with audio). What matters is that
  it shows one clear human subject against a scene. Before a run, look at it with
  `get_output_frames(at=["frame:60"])`. A substitute needs one person in frame and needs to be
  960×544 at 24 fps, more than 121 frames long. The derived clips go in `regression-model-specific`.
  M-F226, M-F229, M-F252, M-F253, M-F256 and M-F257 make any that are missing, all on CPU, with no
  model. **Check the rate as well as the presence:** `loop_frames` writes at 8 fps unless its step's
  `result` declares an `fps`, and the first build of these fixtures (before plan v3 of #1064) came out
  at 8 fps under the 24 fps names. If `get_gallery_metadata` on `ic-alpha/src-384x544-97f.mp4` or
  `ic-alpha/src-544x544-97f.mp4` reports anything but 24 fps, `delete_asset` both and remake them.
  1. `save_workflow(name="m-ic-sources", ...)`: a task-only workflow with these steps. A step whose
     result is kept below carries `"result": {"content_type": "video/mp4", "fps": <rate>}` with the
     rate given; a declared rate that differs from what the frames carry may warn, which is expected
     here.
     - `crop_p`: `fit_to_model(video="asset:qa-cast/ep6-shot1-priya.mp4", width=384, height=544, num_frames=97, mode="crop")`, `save: false`.
     - `portrait`: `loop_frames(video="previous_result:crop_p.video", num_frames=97)`, fps **24**.
     - `portrait8`: the same as `portrait`, fps **8**.
     - `crop_s`: the same as `crop_p` with `width=544`, `save: false`.
     - `square`: `loop_frames(video="previous_result:crop_s.video", num_frames=97)`, fps **24**.
     - `bw`: `grade(media="asset:qa-cast/ep6-shot1-priya.mp4", saturation=0.0)`.
     - `crop_w`: the same as `crop_p` with `width=960`, `save: false`.
     - `bw8`: `grade(media="previous_result:crop_w.video", saturation=0.0)`, fps **8**.
     - `bwp`: `grade(media="previous_result:portrait", saturation=0.0)`, fps **24**.
  2. `validate_workflow`, then `run_workflow(workflow_path="m-ic-sources", workspace="regression-model-specific", acknowledged_cost=..., wait_seconds=55)`.
     To make only some of the clips, drop the other kept steps (keep the `crop_*` steps they read).
  3. `keep_output` the files as:
     - `portrait` → `ic-alpha/src-384x544-97f.mp4`;
     - `portrait8` → `ic-alpha/src-384x544-97f-8fps.mp4`;
     - `square` → `ic-alpha/src-544x544-97f.mp4`;
     - `bw` → `ic-colorize/src-bw-124f.mp4`;
     - `bw8` → `ic-colorize/src-bw-960x544-97f-8fps.mp4`;
     - `bwp` → `ic-colorize/src-bw-384x544-97f.mp4`.
  4. Confirm each with `get_gallery_metadata` (`fit_to_model` drops the soundtrack, so only `bw` has
     an audio stream):
     - `ic-alpha/src-384x544-97f.mp4` 384×544 and `ic-alpha/src-544x544-97f.mp4` 544×544, each 97
       frames at **24 fps**;
     - `ic-alpha/src-384x544-97f-8fps.mp4`: 384×544, 97 frames at **8 fps** (about 12.1 s);
     - `ic-colorize/src-bw-124f.mp4`: 960×544, 124 frames at 24 fps, with audio;
     - `ic-colorize/src-bw-960x544-97f-8fps.mp4`: 960×544, 97 frames at **8 fps**;
     - `ic-colorize/src-bw-384x544-97f.mp4`: 384×544, 97 frames at 24 fps.

     Look at frame 60 of each `ic-colorize/` clip: it is grey, with no colour.
  5. `delete_output(job_id=<id>)`, then `delete_workflow("m-ic-sources")`.
  Keep them across runs, and don't sweep them. If a task's argument names have changed, pin them
  with `get_task` first.
- Sources for the #1090 frame-rate cases (M-F273–M-F288): non-24 clips **with their own audio**,
  made from shared 24 fps shots by relabelling their frames to 30 fps (no frame added or dropped) and
  cutting the source's audio to the new picture length. The content is not load-bearing beyond what
  each line names; the rate, frame count, size and the presence of audio are. They live in
  `regression-model-specific`. Keep them across runs, never sweep them. Any case that needs one makes
  the missing ones first, all on CPU, with no model:
  1. `save_workflow(name="m-fps1090-sources", ...)`: a task-only workflow. Each kept step's `result` is
     `{"content_type": "video/mp4", "fps": 30}`; each `crop_*` step is `save: false`.
     - `crop_a`: `fit_to_model(video="asset:qa-cast/ep6-shot1-priya.mp4", width=960, height=544, num_frames=124, mode="crop")`;
     - `pic_a`: `loop_frames(video="previous_result:crop_a.video", num_frames=124)`;
     - `crop_b`: `fit_to_model(video="asset:qa-cast/ep13-episode.mp4", width=960, height=544, num_frames=282, mode="crop")`;
     - `pic_b`: `loop_frames(video="previous_result:crop_b.video", num_frames=282)`;
     - `crop_p`: `fit_to_model(video="asset:qa-cast/ep6-shot1-priya.mp4", width=384, height=544, num_frames=97, mode="crop")`;
     - `pic_p`: `loop_frames(video="previous_result:crop_p.video", num_frames=97)`.
     `validate_workflow`, `run_workflow(workflow_path="m-fps1090-sources", workspace="regression-model-specific", acknowledged_cost=..., wait_seconds=55)`,
     then `keep_output`: `pic_a` → `fps-1090/priya-30fps-124f-silent.mp4`, `pic_b` →
     `fps-1090/ep13-30fps-282f-silent.mp4`, `pic_p` → `fps-1090/priya-30fps-384x544-97f.mp4`.
  2. `save_workflow(name="m-fps1090-pair", ...)`, two steps, each `result` `video/mp4` with **no**
     `fps` (a loaded file brings its rate along, per `get_task("pair_audio")`):
     - `a30`: `pair_audio(video="asset:fps-1090/priya-30fps-124f-silent.mp4", audio="asset:qa-cast/ep6-shot1-priya.mp4", fit="video")`;
     - `b30`: `pair_audio(video="asset:fps-1090/ep13-30fps-282f-silent.mp4", audio="asset:qa-cast/ep13-episode.mp4", fit="video")`.
     Run it the same way (an `audio_trimmed_to_video` warning is expected), then `keep_output`:
     `a30` → `fps-1090/priya-30fps-124f.mp4`, `b30` → `fps-1090/ep13-30fps-282f.mp4`.
  3. Confirm with `get_gallery_metadata`:
     - `fps-1090/priya-30fps-124f.mp4`: 960×544, **124 frames at 30 fps** (about 4.133 s), with an
       audio stream whose duration matches the picture within one frame. It shows one clear face
       (look at `frame:60`); `face-repair` needs it.
     - `fps-1090/ep13-30fps-282f.mp4`: 960×544, **282 frames at 30 fps** (9.4 s), with audio of the
       same length. 282 frames is three `restore-long` windows at its defaults (121 frames, overlap 16).
     - `fps-1090/priya-30fps-384x544-97f.mp4`: 384×544, 97 frames at 30 fps, no audio needed.
     If a kept file is not 30 fps, `delete_asset` it and remake it; if step 2 comes out at 8 fps,
     the loaded file's rate was not carried, so file that and pass `fps=30` to `pair_audio`.
  4. `delete_output(job_id=<id>)` for both jobs (the kept assets stay), then `delete_workflow` both
     workflows.
  The 24 fps controls are the shared originals: `asset:qa-cast/ep6-shot1-priya.mp4` (124 frames) and
  `asset:qa-cast/ep13-episode.mp4` (282 frames, 44.1 kHz).
- `asset:qa-1230/chain-26s.mp4` in `regression-model-specific`, for the #1230 windowed-refine cases
  (M-F345–M-F365): an H3 guide chain about 26 s long (over the 15 s a single `source_video` may be), 960×544,
  24 fps, with its own generated soundtrack and visible seams. Keep it across runs, never sweep it. A case
  that needs it and finds it missing (`get_gallery_metadata(path="asset:qa-1230/chain-26s.mp4")` says
  "Unknown asset") makes it first:
  1. `validate_workflow(workflow_path="templates/minimax/chained-segments", workspace="regression-model-specific",
     arguments={"image": "asset:qa-cast/priya-portrait.jpg", "seed": 1230, "duration_seconds": 26})` and bind
     its `acknowledged_cost` (about 6 segments, roughly 10–12 GPU-min on lem; quote the estimate).
  2. `run_workflow(...)` with the same arguments, `wait_seconds=1500`, then `wait_for_job` until done.
  3. `get_gallery_metadata` on the job's video: 24 fps, `duration_seconds` 26 ± 0.1, `frame_count` about 624,
     an audio stream. Then `keep_output` it as `qa-1230/chain-26s.mp4` and `delete_output(job_id=<id>)`.
- Sources for the #1934 Kandinsky SR cases (M-F624, M-F625), in `regression-model-specific` under
  `asset:k6up/`. They are cut from the shared H3 take `asset:qa-cast/ep6-cold-open.mp4` (960×544, 124
  frames, 24 fps, with audio), relabelled where a line says so, with no frame added or dropped. Keep them
  across runs, never sweep them. A case that needs one and finds it missing
  (`get_gallery_metadata(path="asset:k6up/<file>")` says "Unknown asset") makes it first, all on CPU, with no
  model:
  1. `save_workflow(name="m-k6up-sources", ...)`: a task-only workflow. Each `crop_*` step is `save: false`;
     each kept step's `result` is `{"content_type": "video/mp4", "fps": <rate>}` with the rate given.
     - `crop_a`: `fit_to_model(video="asset:qa-cast/ep6-cold-open.mp4", width=864, height=480, num_frames=121, mode="crop")`;
     - `pic_a`: `loop_frames(video="previous_result:crop_a.video", num_frames=121)`, fps **25**;
     - `crop_b`: the same as `crop_a` with `width=432, height=240`;
     - `pic_b`: `loop_frames(video="previous_result:crop_b.video", num_frames=121)`, fps **25**;
     - `crop_c`: the same as `crop_a` with `width=640, height=360, num_frames=49`;
     - `pic_c`: `loop_frames(video="previous_result:crop_c.video", num_frames=49)`, fps **24**.
     `validate_workflow`, then `run_workflow(workflow_path="m-k6up-sources", workspace="regression-model-specific",
     acknowledged_cost=..., wait_seconds=55)`. `keep_output`: `pic_a` → `k6up/h3-25fps-864x480-121f-silent.mp4`,
     `pic_b` → `k6up/h3-25fps-432x240-121f-silent.mp4`, `pic_c` → `k6up/src-24fps-640x360-49f-silent.mp4`.
  2. `save_workflow(name="m-k6up-pair", ...)`: three steps, each `result` `video/mp4` with **no** `fps`, each
     `pair_audio(video="asset:k6up/<silent file>", audio="asset:qa-cast/ep6-cold-open.mp4", fit="video")`, one per
     silent file. Run it the same way (`audio_trimmed_to_video` warnings are expected), then `keep_output` each as the
     same name without `-silent`: `k6up/h3-25fps-864x480-121f.mp4`, `k6up/h3-25fps-432x240-121f.mp4`,
     `k6up/src-24fps-640x360-49f.mp4`.
  3. Confirm with `get_gallery_metadata`: 864×480 and 432×240, each **121 frames at 25 fps** (4.84 s); 640×360,
     **49 frames at 24 fps** (≈2.04 s); each with an audio stream whose duration matches the picture within one
     frame. A file at 8 fps means the rate was not carried: `delete_asset` it, pass `fps` to `pair_audio`, remake.
  4. `delete_output(job_id=<id>)` for both jobs, then `delete_workflow` both workflows. The `-silent` assets may be
     deleted with `delete_asset`; no case uses them.
- `asset:bench/runner.png` (M-F499 steps 7–8; also C-F714/C-F715 in the complete suite). An RGB PNG, mostly background, in the shared library `common/assets/bench/runner.png` on both mini-ai and lem. Made per dkackman/diffusers-workflow#1258 (job 443fb76f2d31, FLUX 3 Klein seed 1258, 960x544); re-create it from that recipe if it's lost. Until it resolves, M-F499 records "fixture missing" for steps 7–8.

## Functional

### M-F001 — an H3 shot takes its cast from files, not only from a previous step
`templates/minimax/dialogue-short` is the recurring-cast template, and the only way to keep a cast
across episodes is for a shot's `references` to name **files** rather than the run's own
`draw_character_*` steps. That the image references accept `from_file` (the way the voice
references visibly do) is undocumented — so it is exactly the kind of capability that could be
removed by a refactor with nobody noticing until a series stops matching itself.
Free form (run this one every pass): `validate_workflow(name="templates/minimax/dialogue-short",
arguments=...)` with a two-entry `shots` list whose every reference is
`{"reference_type": "…MiniMaxH3ImageReference" | "…MiniMaxH3AudioReference",
"from_file": "asset:<a portrait / a voice wav in this workspace>"}` and **no**
`from_previous_result` anywhere.
expected: `valid: true`, `checked_arguments` includes `shots`, `plan.list_entries.shots: 2`, and
`plan.estimate` re-priced for two entries rather than the catalog's five-shot figure — `basis:
"observed"` on this box, `"catalog"` where no comparable run history exists. An `asset:` that
names nothing must still come back as an error at the shot's reference path — the check being
exercised is that a file reference is *resolved*, not that validation waves it through.
Paid form: asserted on M-F020's step 1 job; do not run separately.
It becomes a **finding** if the free form stops validating, or if the run fails on a reference the
validator accepted.
Also assert, from 2026-09-13: `get_workflow("templates/minimax/dialogue-short")`'s **description**
mentions `from_file` with an `asset:` path for a subject reference, *and* (per #122) says an
episode cast entirely from files does not pay for the two Z-Image steps — they save nothing, so
once no shot references them the engine drops them from the run and warns that it did. The
capability being documented is half of what #109 bought; a refactor that keeps the behaviour but
drops the sentence puts the next reader back where this case started, which is why the text is
asserted and not just the behaviour. The `dw:minimax-h3` skill carries the same thing in its
`shots` entry description.
Since #122 landed: the two-entry validate's `plan.elided_steps` names both `draw_character_a` and
`draw_character_b`, each with `overridden_by: "shots"`, and `plan.steps` is reduced accordingly —
the manifest no longer contains portrait entries nothing references.
metrics: paid form only — the job's `started_at`→`finished_at` in seconds (`latency`,
`condition: paid`, two shots), logged to `regression-perf/M-F001.jsonl` and compared against the
`derived` quote it was given as well as its own history. A run that drifts well past its quote is
a finding even if it succeeds — the quote is what a caller budgets on.
cleanup: the free form writes nothing. For the paid form, delete the run's outputs; keep no
fixtures beyond the portrait/voice assets the case needs, which belong in Fixtures if this becomes
a regular run.
source: tester, found while running TESTER_TASK.agent.md on 2026-09-13 (episode 7, job `48000580aec1`,
894.1 s against a 16.8 min `derived` quote, two shots, every reference `from_file`), filed as #109;
paid form re-run the same day as episode 8, job `2df5f1ff06f2`, 756 s. Model `opus` via provider
`anthropic`.

### M-F003 — every H3 template's turbo LoRA checkpoint agrees with its canvas, shifts, alpha and step count
Every `templates/minimax/*` H3 template that exposes `lora_weight_name` names a `lightx2v/Minimax-h3-Turbo`
checkpoint; what differs is *which* checkpoint, and a checkpoint comes with a canvas, a
sigma-shift pair, an alpha and a step count that move together. The `dw:minimax-h3` skill's hard rules state this
as "change one, change all" and its `references/checkpoints-and-loras.md` names the tested combinations. It is the kind of thing a
template edit breaks silently: #149 found four reference templates had carried the FL2VA checkpoint
(distilled for the base transformer, not `transformer_ref`) for a month, and #147 found the 768p
FL2VA LoRA on the wrong shift/alpha — both produced jobs that *ran* and delivered worse video for
full price. Nothing else in the suite checks it, and it is free to check.
Free (run this one every pass): `list_workflows(shape="shot")` and `list_workflows(shape="sequence")`
to enumerate every `templates/minimax/*` entry that exposes `lora_weight_name` (26 as of
2026-11-26), then `get_workflow(name=..., variables_only=true)` on each and compare
`lora_model_name`, `lora_weight_name`, `width`/`height`, `video_shift`/`audio_shift`, `lora_alpha` and
`num_inference_steps` against the rows below. Where a template declares them,
`lora_adapter_name` is `"turbo"` and `lora_scale` is `1.0`.
`video_shift`, `audio_shift` and `lora_alpha` must all be **declared** keys, not just correctly
valued — `lora_alpha: null` is a declaration (it means "use the file's own"), while a *missing*
`lora_alpha` key is a regression a caller reaching for a checkpoint override would hit silently.
expected:
- **4-step FL2VA v1.2 turbo, the T2VA/FL2VA default** — `lora_model_name: "lightx2v/Minimax-h3-Turbo"`,
  `lora_weight_name: minimax_h3_fl2v_turbo_4step_v1.2_768p_bf16.safetensors`,
  `video_shift: 6.0`, `audio_shift: 3.0`, `lora_alpha: null`, 5 steps, at every canvas. Templates:
  `video-with-audio`, `image-to-video`, `chained-segments`, `enhance-prompt`,
  `enhance-prompt-with-image`, `shots-batch`, `regional-edit`, `repair-segment` (all 960x544);
  `first-and-last-frame`, `last-frame-only` (544x544, square because they pin a square still);
  `video-with-audio-768p` (1344x768); `face-repair`, `h3-seam-pass` (no `width`/`height` variable:
  they take the source's size).
- **768p Ref2VA 8-step turbo** — `lora_model_name: "lightx2v/Minimax-h3-Turbo"`,
  `lora_weight_name: minimax_h3_ref2v_turbo_8step_v1.0_768p_bf16.safetensors`,
  960x544, `video_shift: 12.0`, `audio_shift: 3.0`, `lora_alpha: null`, 9 steps. Every template
  whose H3 step takes references (`transformer_ref`): `reference-to-video`, `composable-references`,
  `voice-timbre-reference`, `generated-subject-reference`, `chain-matched-to-audio`,
  `chain-video-continuity`, `chain-matched-and-aligned`, `storyboard`, `dialogue-short`,
  `music-video`, `replace-performer`. Note the canvas: a 768p-trained *Ref2VA* checkpoint on a 960x544 canvas at
  shift 12 is the tested combination, not a mismatch.
- **LoRA off by default** — `lora_model_name: null` (the skill's base, no-LoRA row: dialogue drops
  the turbo LoRA, #992), `video_shift: 12.0`, `audio_shift: 3.0`, `lora_alpha: null`, 12 steps or
  more. Templates: `add-sound` (960x544, 12 steps), `narrated-take` (1344x768, 20 steps). Their
  `lora_weight_name` still names the 4-step FL2VA v1.2 file, for a caller who turns the LoRA on;
  that caller has to move the shift and steps to the first row with it.
- Steps are the LoRA's passes plus one: `num_inference_steps: 5` on the 4-step row and `9` on the
  8-step row; `denoise_total_steps` reporting 4 or 8 in a manifest is the
  scheduler counting grid points and is expected (skill hard rules).
- Note the asymmetry deliberately, on `reference-to-video` and the rest of the Ref2VA row: a
  768p-trained *Ref2VA* checkpoint stays at shift **12**, not 6 — a run that "helpfully" normalised
  every 768p-trained checkpoint to shift 6 would break it, since 768p does not imply shift 6.
It is a **finding** if any template's `lora_weight_name`, canvas, shift pair, alpha or step count
stops matching the row it belongs to; if an `fl2v` weight appears on a reference-taking template
(the skill says `validate_workflow` refuses this — a template that ships that way and validates is a
double finding); if a new `templates/minimax/*` H3 template appears whose values fit none of the
rows above (a new combination is either a skill update or a mistake — check the skill, then file
either way so the row gets recorded here); or if the `dw:minimax-h3` skill's hard-rules block stops
naming these combinations — the skill is how a caller learns which numbers to quote, and it
going quietly stale is as bad as the templates going wrong. A template moving a `lora_*` value
between inline and variable is not a finding, nor is a new template landing on one of the
rows (add it to the list above).
cleanup: none — reads only, writes nothing.
source: regression agent, model `opus` via provider `anthropic`, found while running M-F001 on
2026-09-13 (server 0.4.0-beta.3), as a LoRA-present/no-LoRA vs 9/20-step split. Rewritten
2026-09-14 (Don, via #156, model `opus` via provider `anthropic`) after #147/#148/#149 put a turbo
LoRA on every template and the skill's rule became checkpoint-canvas-shift-alpha; all 18 templates
matched the three rows above over MCP on that date. Related: #147, #148, #149, #156. Merged with
M-F007 during the 2026-09-22 suite audit — both compared the same three templates' `video_shift`/
`lora_alpha` pairing against the same canonical rows; M-F007's "declared vs. missing key" nuance
and its explicit Ref2VA-asymmetry framing (verified in #147 on that date, workspace `qa-verify`,
all three templates matching) are folded into the bullets above. M-F008 covers the runtime half —
that these numbers actually reach the scheduler, not just the catalog.
amended: 2026-11-26, suite review: rows rewritten to today's catalog (26 templates; T2VA/FL2VA default is the 4-step v1.2 file at shift 6/3 and 5 steps, Ref2VA row unchanged plus `replace-performer`, LoRA-off row for `add-sound`/`narrated-take`); evidence: skill `checkpoints-and-loras.md` ("default since 2026-10-10"), #1078 and #1392 (verified), #992, `get_workflow` on all 26.

### M-F006 — `music-video`'s soundtrack covers the cut at any `shots` length
`templates/minimax/music-video` invites the caller to change `shots` — its own description says
"add an entry and there is one more slice and one more shot". Before #142 the `soundtrack` step
sliced a **hardcoded** `num_frames: 496` (4 × 124) while `slice`, `shot` and `concat_videos` all
followed the list, so any length but four produced a deliverable whose audio and video were
different lengths, reported as `succeeded` with `warnings: []`. Two shots gave 248 frames of picture
in a 20.67 s container: the song kept playing over nothing for 10.3 s, and `frame_count`/`fps`
contradicted `duration_seconds` in the same metadata block — invisible to an agent that cannot watch
the file, and the same failure shape as #104. The fix removed the `soundtrack` step entirely and let
`pair_audio` fit the whole song to the picture (`"fit": "video"`), which is why the assertion below
is on the manifest as well as the numbers: a re-introduced fixed-length slice step is the regression, even if some
future default happens to make the arithmetic come out right.
Model/pipeline: MiniMax-H3 shots + MiniMax Music 3 score, via `templates/minimax/music-video`. Costs
a real run — ~830 s for the two-shot form on a 3090.
expected:
- **A non-default list length yields a coherent deliverable.** Run the template with a **two**-entry
  `shots` list (`wide_open` at `start_frame: 0`, `closeup` at `start_frame: 124`), everything else
  default including `audio_duration: 30`. `get_gallery_metadata` on the `final` output →
  `frame_count: 248`, `fps: 24.0`, and **`duration_seconds` ≈ 10.333, not ≈ 20.667**. The assertion
  is that `frame_count / fps` and `duration_seconds` **agree**; a `duration_seconds` near twice the
  picture length is the original bug returning.
- **No padding warning** for this direction — the song is longer than the cut, so nothing is padded.
  A headroom warning naming the raw `write_song` mp3 is no longer expected: since #286 the save is
  consumed by `balanced`'s `normalize_audio` and is not warned about, and M-F021 pins that absence.
  A headroom warning naming a `shot@<entry>` intermediate is M-F011's and M-F021's business, not
  this case's; only a padding warning here is a finding.
- **No fixed-length slice of the song in the manifest.** The steps are `draw_singer`, `write_song`,
  `slice@<entry>` per shot, `shot@<entry>` per shot, `trim@<entry>` per shot (#627), `edit`,
  `song_cut@<entry>` per shot, `song_cuts`, `balanced`, `music_video` (#788). Each `song_cut@<entry>`
  slices the song at that entry's own `start_frame` for its `cut_frames`; a step that slices
  `write_song` to a fixed total frame count is the coupling this case exists to keep out.
- **The song itself is generated whole.** `get_job_workflow` shows `write_song` run with `audio_duration: 30` (the default, unaltered), and every `song_cut@<entry>` reads `write_song`'s whole output. Since #627 `write_song` is not saved (`files: []`), so this is checked on the manifest, not on a file. A "fix" that shortened the song to match the cut would pass the first bullet and fail this one.
- **The other direction — still unconfirmed by anyone, run it when the budget allows.** A **six**-
  entry list is 744 f = 31 s of cut against a 30 s song, so it should come back `succeeded` **with**
  a padding warning naming the shortfall, rather than the score quietly stopping before the film does
  (#126's behaviour). Neither the implementer nor I have spent the ~40 min this needs; it is written
  here rather than left in the issue so it is not lost. Treat a missing warning here as a finding
  only after confirming the run really did exceed the song.
cleanup: delete the run's outputs (sweeps its run directory). Nothing durable is produced — the
otter singer is not part of the cast.
source: tester, model `opus` via provider `anthropic`, verified in #142 on 2026-09-14 against dw
0.4.0-beta.4 on `lem`, workspace `qa-ep11` (job `2d9ee9c35ee1`, run `20260914-044933-c660f3d0`,
succeeded in 831.2 s, `warnings: []`, final `frame_count: 248` / `duration_seconds: 10.333333`
against the pre-fix run's 248 / 20.666). Proposed by the implementer; the manifest bullet, the
whole-song bullet and the carried-forward six-shot direction are mine.
amended: 2026-11-26, suite review: the `write_song` headroom warning is no longer called expected; #286 (verified 2026-09-21) suppresses it and M-F021 asserts it absent.
amended: 2026-11-27, harnest#376: manifest bullet lists `trim@`/`song_cut@`/`song_cuts` and forbids only a fixed-length song slice, after #627 and #788 (both verified).
amended: 2026-11-27, harnest#376 (Don's ruling): the whole-song bullet checks `write_song`'s `audio_duration: 30` and the `song_cut@<entry>` inputs on the manifest, since #627 (verified, breaking-change) stopped saving the `write_song` mp3.

### M-F008 — the 768p H3 path renders at its trained canvas on its trained schedule
`templates/minimax/video-with-audio-768p` pins a combination rather than leaving it to arguments:
the `minimax_h3_fl2v_turbo_4step_v1.2_768p_bf16` checkpoint, 1344x768, `video_shift: 6.0`,
`audio_shift: 3.0`, `lora_alpha: null`, `num_inference_steps: 5`. Every one of those has to reach a different part of
the stack — the canvas to the pipeline, the shift to the scheduler, the alpha to the peft layers
after load — and none of them fails loudly if it doesn't. A 768p LoRA run on the 544p sigma
schedule at a stated `alpha: 128` (16x the file's own `alpha: 8`, #468) produces a clip that
completes, saves, and simply looks mediocre. M-F003 pins that the catalog *declares* these
numbers; this case is the other half — that a render on them actually happens. The two together
are why a checkpoint swap can be trusted to be three numbers rather than one.
Model/pipeline: MiniMax-H3 T2VA with `lightx2v/Minimax-h3-Turbo`'s **768p FL2VA** 4-step v1.2
checkpoint. Costs one real run, ~13 min cold on a 3090 — model-specific is opt-in, which is where
a render this size belongs.
expected: `run_workflow("templates/minimax/video-with-audio-768p")` on defaults, then
`wait_for_job` / `get_job_events` / `get_gallery_metadata` on the output:
- **`status: "succeeded"`.** Completion is itself the assertion here — see above. `warnings`
  carries **no** headroom entry on a clean run: since the #174 amendment (bbe4adb) the
  pre-encode `audio_no_headroom` check is deferred on a video mux until the post-encode
  probe answers, and this family's mux has always come back clean. It **is** a finding if
  `audio_clipped` appears, if `audio_no_headroom` *and* `audio_clipped` both appear (the
  deferral regressed), or if `get_gallery_metadata`'s `peak_dbfs` on the written file is at
  or above 0 dBFS without `audio_clipped` having fired for it. A lone `audio_no_headroom` is
  worth a note but not a failure — it was the pre-amendment shape.
- **`denoise_total_steps: 4`** from `num_inference_steps: 5`, i.e. the turbo schedule, not a
  silent fallback to the base model's step count.
- **The deliverable is `width: 1344`, `height: 768`**, `frame_count: 124`, `fps: 24.0`, with audio:
  `sample_rate: 32000`, `channels: 2`, and `mean_dbfs` above -40 (a soundtrack that generated
  rather than a silent track beside a good picture).
- **`host_memory_peak_rss_mb` stays under `host_memory_total_mb`** on the closing `memory` event.
  This box runs at ~96% of host RAM on H3 and the original 768p attempt was OOM-killed at 345
  frames, so the headroom is the thing to watch, not an abstract pass.
It is a **finding** if the run fails or OOMs at the *default* 124 frames, if the canvas comes back
anything but 1344x768, if `denoise_total_steps` stops being 4, or if wall clock moves well outside
the trend in `regression-perf/M-F008.jsonl` (the shift or the alpha silently not being applied
would most likely show up as a step count or a timing change, since nobody in this loop can judge
the picture). A failure at a frame count *above* the default is not this case's business — 345
frames at this canvas is a known OOM and deliberately out of scope.
cleanup: delete the run's output (sweeps its run directory). Nothing durable is produced.
metrics: `latency`, condition `cold`, unit `s` — the job's own `started_at`->`finished_at`, logged
to `regression-perf/M-F008.jsonl` pass or fail. The catalog now declares a curated `cost` (9.87 min, RTX 3090); this log is the
per-box history beside it, and its trend restarts at the 4-step v1.2 default (diffusers-workflow
commit 2cfae541; entries before it are 8-step v1.0 runs). Until a 4-step run has set a new trend,
a drop below the old ~786 s 8-step entries is not a timing finding.
source: tester, model `opus` via provider `anthropic`, verified in #148 on 2026-09-14 against dw
0.4.0-beta.4 on `lem`, workspace `qa-verify` — the template's first ever run (job `b6ecc7877346`,
786.0 s, 1344x768/124 f, peak RSS 61548.9 of 64208.6 MB). Proposed by the implementer; the memory
bullet and the audio half of the metadata bullet are mine. `warnings` assertion loosened per Don's
#174 disposition on 2026-09-16 (fix (1)'s post-encode probe is add-only, not replace — the
pre-encode `audio_no_headroom` warning still fires on this family's stock defaults even though the
mux always comes back clean; re-architecting `warn_without_headroom`'s timing to satisfy a strict
`warnings: []` was declined as disproportionate to the actual defect); superseded by the bbe4adb
amendment, see #305. Note for a future run: the **first**
denoise step took ~232 s against ~40-57 s for steps 2-8 — warm-up, not a stall, and the same
pattern C-F023 records after a reload.
amended: 2026-11-27, harnest#378 (Don's ruling): 4-step v1.2 768p turbo default (5 steps, 4 denoise, `audio_shift: 3.0`) per diffusers-workflow commit 2cfae541 and #1805, matching M-F003's 4-step v1.2 row; perf trend restarts at the swap.

### M-F011 — a clipped soundtrack is warned about and reported as clipped, by both halves at once
Music 3 writes tracks at or over full scale as a matter of course, and a lossy encode
of a waveform with no headroom decodes above 0 dBFS and clips. Two independent things
are supposed to notice: a `job.warnings` entry when the file is written, and
`get_gallery_metadata`'s `media.peak_dbfs` when the file is read back. The regression
to catch is **the two disagreeing** — a deliverable at full scale reported as clean, or
a warning about a file that is fine (#158). Neither number alone is the assertion; the
agreement is.
There is a subtlety that makes this case worth more than it looks. The warning measures
the waveform **as written**; `get_gallery_metadata` measures the **decoded** file, which
overshoots by a few tenths legitimately. So the two are not the same measurement and
must not be asserted equal — what has to hold is that the warning is present whenever
the source has no headroom, and that the metadata hint tells a reader how to interpret
the overshoot rather than leaving them to guess. On the verifying run the decoded figure
was +0.76 dBFS, inside the band the hint itself calls legitimate, while the source was
+0.0 — a check built only on the decoded number would have shrugged at it.
Model/pipeline: MiniMax Music 3, and any workflow that muxes a soundtrack into a video.
Costs nothing of its own: ride it on whatever Music 3 or `music-video` run the suite or
an episode does next.
expected: after any run that writes a soundtrack —
- **If the source has no headroom, `job.warnings` says so.** One entry per saved file,
  naming that file and its peak, at or above **-0.5 dBFS** (not 0 — a waveform peaking
  at exactly full scale is "0 dBFS" by its own metadata and still decodes above it,
  which is the case that started this). A workflow whose saving step is fed an
  un-normalized Music 3 track fires this; `templates/minimax/music` and
  `templates/minimax/music-video` no longer do, because #159 put a `normalize_audio`
  step in both, and their **absence** of a warning is checked by M-F012 rather than
  here.
- **An unwarned file reads below 0 decoded.** That half is the one that catches a clipping
  deliverable reported as clean, and must hold in one direction only. The one exception is a saved
  intermediate that a later `normalize_audio` or `match_levels` step consumes: since #286 it is
  unwarned by design and may read at or above 0 (M-F021 pins it), so judge this bullet on the
  deliverable and on any file nothing re-levels. A **warned** file's decoded
  level is not asserted either way: the warning measures the source waveform, and the encode moves
  it by up to ~2 dB in either direction depending on the mux (`regression-perf/M-F012.jsonl` has AAC
  landing under target by -0.92 and -1.11 dB against the +1.94 dB over that #161 first measured on an
  mp3). What must hold on the warned side is only that the warning fires whenever the *source* is at
  or above the -0.5 dBFS threshold, not a sign on the decoded number.
- **A level problem is listed in `findings`.** When a file's level is a problem,
  `get_gallery_metadata` lists it in `findings` with its threshold and fix, without
  restating numbers; a clean file returns `findings: []`.
- **It covers the muxed deliverable, not only the audio file.** On a `music-video` or
  `assemble-and-score` run the warning names the final mp4's soundtrack as well as the
  saved audio. Source and deliverable is the useful pair: #158 was filed because the
  mp4 was the thing at +3.26 and nothing had mentioned it. Confirmed in job
  `089b1e2945d2`: `raw_mux` warned naming the mp4 at +0.8 dBFS and decoded at +0.776,
  `balanced_mux` did not warn and decoded at -0.626.
cleanup: none of its own — it reads a run another case or episode already paid for.
Delete nothing beyond what that run's own cleanup says.
source: tester, model `opus` via provider `anthropic`, verified in #158 on 2026-09-14;
stale-case edit approved by Don on 2026-09-14 (#160); the warned-side direction was dropped
per approval on 2026-09-16 (#173, item 7) once AAC mux measurements showed it unsound
against dw 0.4.0-beta.4 on `lem`. Job `66f9db65a603` (`templates/minimax/music`,
`audio_duration: 30`, workspace `qa-ep15`, 91.1 s) covered the first three bullets:
warning at +0.0 dBFS on the written mp3, `peak_dbfs: 0.758` / `mean_dbfs: -18.24`
decoded, hint carrying both ends. The fourth bullet — the muxed mp4 — was confirmed over
MCP in job `089b1e2945d2` (see that bullet). No `metrics:`
line deliberately: a dBFS figure hovering around zero is not something the
median-and-50% rule in `regression-perf/` can say anything useful about.
amended: 2026-11-26, suite review: the unwarned-reads-below-0 bullet excepts an intermediate a normalizer consumes; #286 (verified 2026-09-21), M-F021.

### M-F012 — the Music 3 templates deliver headroom without being asked
Music 3 lands at or over full scale on this box every time, so until #159 the default
path shipped a deliverable that clipped and a caller had to know to add a gain step.
`templates/minimax/music` now writes through a `balanced` (`normalize_audio`, -3.0 dBFS
— -1.0 until #362) step with the pipeline step at `save: false`, and
`templates/minimax/music-video` puts the same step between `edit` and the `pair_audio`
mux, also at -3.0. This case pins the *default* path — no arguments beyond a duration,
nothing the caller has to know.
Two things about it are easy to get wrong, and both are the point:
**Do not assert the absence of the warning alone.** `audio_no_headroom` measures the
waveform as written, so it goes quiet the moment a gain step exists — and it would also
go quiet if the check itself broke. The level is the assertion; the warning is
corroboration.
**Do not assert a target level.** The deliverable is mp3, and a lossy encode overshoots
the -3.0 the waveform is normalized to. Measured overshoot has run **0.93 dB and 0.59 dB**
on two Music 3 tracks against the old -1.0 target, and 1.56 dB against -1.0 on the run
that prompted #362 — already most of a -1.0 margin, and enough to clip outright at 1.56.
The -3.0 target moved for exactly that reason; a verifying run at -3.0 still overshot by
~0.96 dB (#362), so the margin is doing its job rather than eliminating overshoot. An
assertion of a specific ceiling below 0 fails against a fix that is working correctly.
Assert strictly below 0, which is what "does not clip" means.
Model/pipeline: MiniMax Music 3. One ~90 s run at `audio_duration: 30`; the
`music-video` half rides on whatever `music-video` render the suite or an episode does
next rather than paying 35 min of its own.
expected: `run_workflow("templates/minimax/music", arguments={"audio_duration": 30})` —
- **The catalog still carries the gain step.** `get_workflow("templates/minimax/music")`
  shows two steps: `generate_music` with `result.save: false`, then `balanced`, a
  `normalize_audio` task at `peak_dbfs: -3.0` whose `result` is what gets written. A
  template that has quietly lost the step is the regression this case exists for.
- **The deliverable is the `balanced` step's file**, named `MiniMaxMusic-balanced.*`
  (not `MiniMaxMusic-generate_music.*`). The old name no longer resolves as an
  `output:` reference; `keep_output` is the stable form. Note this is a `.1-0.0.mp3`
  suffix, not the `.0-0.mp3` the implementer predicted in #159 — read the manifest,
  don't compose the name.
- **No `audio_no_headroom` entry in `job.warnings`.** Corroboration only; see above.
- **`get_gallery_metadata(<the mp3>).media.peak_dbfs` is strictly below 0** and
  `mean_dbfs` is above -40 (a run normalized into near-silence is the opposite failure
  and would also satisfy "below 0").
- **`music-video`'s mux is wired the same way and only there.** On the next
  `music-video` run: `get_workflow` shows `balanced` reading
  `"previous_result:write_song"` and `music_video`'s `pair_audio` reading
  `"previous_result:balanced"`, while every `slice` step still reads
  `"previous_result:write_song"` — the slices condition the picture, so normalizing
  them would change what is generated, not just how loud it is. The final mp4's
  `peak_dbfs` is strictly below 0. A `slice` step reading `balanced` is a finding even
  if the deliverable's level looks right.
metrics: `peak_dbfs` of the delivered mp3, condition `music`, unit `dBFS`, logged to
`regression-perf/M-F012.jsonl`; add condition `music-video` from the muxed mp4 whenever
a `music-video` run settles that bullet. Logged pass or fail. As with C-F078 the
median-and-50% rule says nothing useful about a figure near zero — what a reader is
watching for is the number creeping up toward 0 across encoder or template changes.
cleanup: delete the run's output folder. Nothing here is a fixture.
source: tester, model `opus` via provider `anthropic`, verified in #159 on 2026-09-14
against dw 0.4.0-beta.4 on `lem`, workspace `qa-verify`. Two runs: `6d2de49d1849`
(`audio_duration: 30`, 84.2 s, `peak_dbfs: -0.072`) and `9cd731db7c00`
(`audio_duration: 45`, 110.5 s, `peak_dbfs: -0.413`), both with empty `job.warnings`.
`normalize_audio` itself was checked separately in jobs `04fed6350543` / `5364d68417c5`
(-1 -> -0.73 decoded, -6 -> -5.85; -1 -> -0.53, -6 -> -5.90 on the second track), which
is what established the overshoot figures above rather than guessing at them. The
`music-video` bullet was confirmed from a run in #161 (tester, model `opus` via provider
`anthropic`): job `34b5aaa510e5`, 2 shots at `audio_duration: 12`, deliverable at
`peak_dbfs: -3.921`. That fix moved `music-video`'s `balanced` step to **-3.0 dBFS**
(`music` stayed at -1.0 at the time) because the AAC mux overshoots where an mp3 encode
barely does — by 1.94 dB on #161's material, while the same mux landed 0.92 dB *under*
the target on this run's. Material-dependent in both directions, which is why the bullet
asserts strictly below 0 and no target level. #362 (2026-09-23) brought `music` to the
same -3.0 after a 1.56 dB mp3 overshoot against -1.0 nearly clipped a default run;
verified at -3.0 with job `7acc0d169072` (`audio_duration: 60`, `peak_dbfs: -2.04`,
`warnings: []`) — both templates now normalize to -3.0, for the same reason.

### M-F013 — the Ingredients IC-LoRA is named as a download, and a short reference sheet is refused before the weights load
`templates/ltx2/reference-sheet` is LTX-2.5's only reference/identity route (#151), and it is built
on the `Lightricks/LTX-2.5-22b-IC-LoRA-Ingredients` adapter, which the box may or may not hold.
Two things about it are easy to break silently and cheap to check:
1. **The adapter shows up in the plan.** A `loras` entry carries its repo under `model_name`
   directly rather than under `from_pretrained_arguments`, and `_collect_sources` originally walked
   only the latter — so `plan.downloads_required` answered `[]` for exactly the box the field exists
   to warn: one holding every base weight and not the 1.3 GB adapter, which would then be pulled
   mid-run. Fixed in `b599cf3`; the shape of that bug survives any future refactor of the plan
   walker.
2. **The 121-frame reference bucket is enforced at validate.** The Ingredients card requires the
   static sheet to be looped to **at least 121 frames** — shorter breaks the reference encoding
   rather than shortening it, and would otherwise surface as a bad generation after the checkpoint
   is resident.
Model/pipeline: LTX-2.5 + `Lightricks/LTX-2.5-22b-IC-LoRA-Ingredients` (weight 0.9, a preview), via
`templates/ltx2/reference-sheet`. Free — `validate_workflow`, `get_workflow`, `list_models` only,
no GPU.
expected:
- **The adapter is named when absent.** `validate_workflow(name="templates/ltx2/reference-sheet",
  arguments={"reference_sheet": "asset:<any image in the workspace>"})` →
  `valid: true`, and `plan.downloads_required` contains an entry whose `repo` is
  `Lightricks/LTX-2.5-22b-IC-LoRA-Ingredients` — **on a box whose `list_models()` does not list that
  repo**. Check `list_models` first: if the box has since pulled the adapter, an empty
  `downloads_required` is correct and this bullet cannot be exercised, so record that and move on
  rather than filing it.
- **And not named when present.** `validate_workflow(name="templates/ltx2/generative-upscale")` →
  `downloads_required: []` on a box whose `list_models()` *does* list
  `Lightricks/LTX-2.5-22b-IC-LoRA-Pixel-Spatial-Upscaler`. This is the pair that distinguishes a
  working walker from one that reports every `loras` entry unconditionally — a fix for the first
  bullet that makes this one non-empty has traded one wrong answer for another.
- **The bound holds on both sides.** `arguments={"reference_sheet": "asset:<any image in the
  workspace>", "reference_frames": 120}` → `valid: false`, one error at `arguments.reference_frames`
  whose text names 121. The same with `"reference_frames": 121` → `valid: true` with
  `checked_arguments` including `reference_frames`. Inclusive at 121; a 121 that refuses is as much a
  finding as a 120 that passes.
- **The catalog carries the rule, not just the validator.**
  `get_workflow(name="templates/ltx2/reference-sheet", variables_only=true)` →
  `constraints.reference_frames.min_frames: 121` with a `reason` mentioning the Ingredients bucket,
  and the defaults are the trained bucket: `width` 768, `height` 448, `num_frames` 121,
  `frame_rate` 24, `lora_scale` 1.0. A default that drifts off that bucket is a finding — the
  weights are trained for it.
- **A missing reference sheet is refused, not silently accepted.**
  `validate_workflow(name="templates/ltx2/reference-sheet",
  arguments={"reference_sheet": "asset:m-f013-never-uploaded.png"})` → `valid: false`, one error
  at `arguments.reference_sheet` naming `m-f013-never-uploaded.png` (#166). An answer of
  `valid: true` here is that bug back. (A bare call with no `arguments` is now `valid: true`: the
  default `asset:reference_sheet.jpg` exists in the common library, dw#450, harnest#47.)
Not covered here: an actual generation. It needs a real reference sheet (a composite panel sheet is
an authoring job, not a fixture this suite can synthesise), and the adapter is an 0.9 preview whose
output quality is a judgement call rather than a pass/fail.
cleanup: none — validation and discovery only, writes nothing.
source: tester, model `opus` via provider `anthropic`, verified in #151 on 2026-09-14 against dw
0.4.0-beta.4 on `lem`. The first and third bullets are the implementer's proposed pair; the
present-adapter contrast and the catalog bullet are mine, because a walker that names every LoRA
unconditionally would pass the proposed pair. The bare-call bullet was added once #166 (the missing
default asset) verified on 2026-09-16; until then it was deliberately left unasserted either way.

### M-F014 — the two restoration IC-LoRAs stay two, and each names its own weight
`templates/ltx2/restore-deblur` and `templates/ltx2/restore-decompression` (#152) are the family's
only non-re-rendering route: the caller's own clip goes in as an in-context reference at
`reference_downscale_factor: 1` and only the defect changes. They are the first templates here whose
reference is a file dw did not generate. Both vendor cards are emphatic that the two are **not**
interchangeable — Deblur is spatial defocus only (it explicitly rules out compression repair), and
Decompression rules out defocus — so the failure this case exists to catch is the two collapsing onto
one adapter, or onto each other, in a refactor. Nothing in a *run* would say so plainly: the wrong
adapter still produces a plausible clip.
Model/pipeline: LTX-2.5 + `Lightricks/LTX-2.5-22b-IC-LoRA-Deblur` and
`…-IC-LoRA-Decompression` (both weight 0.9, previews). Free — `list_workflows`,
`validate_workflow`, `get_workflow`, `get_prompt` only, no GPU.
expected:
- **Both are in the catalog, as shots that need media.** `list_workflows(shape="shot",
  traits="needs-input-media")` lists both. Each carries `constraints.num_frames: "8*n+1, 9+"` and
  traits including `needs-input-media` but **not** `has-audio` (the output is silent, #1108) or `image-conditioned` — the reference
  is a clip, and a template that claims `image-conditioned` here is mislabelled for a caller
  filtering on it.
- **Each names its own adapter, and only its own.** With a real video asset supplied —
  `validate_workflow(name="templates/ltx2/restore-deblur", arguments={"source_video":
  "asset:<any video in the asset list>"})` → `valid: true`, `checked_arguments` includes
  `source_video`, and `plan.downloads_required` is exactly one entry, repo
  `Lightricks/LTX-2.5-22b-IC-LoRA-Deblur`. The same call against `restore-decompression` →
  exactly one entry, repo `…-IC-LoRA-Decompression`. The cross-product is the finding: either
  template naming the other's repo, naming both, or naming neither. As in M-F013, check
  `list_models()` first — once the box has pulled an adapter an empty `downloads_required` is
  correct for it and that half cannot be exercised; record that rather than filing it.
- **The placeholder default is a guard, not decoration.** `arguments={"source_video":
  "asset:blurry.mp4"}` → `valid: false`, one error at `arguments.source_video` reading "Asset
  'blurry.mp4' not found in …". A caller who ships the template without pointing it at their own
  footage must be stopped at validate, not after the weights load.
- **The trained bucket is on the workflow.** `get_workflow(name="templates/ltx2/restore-deblur",
  variables_only=true)` → `width` 960, `height` 544, `num_frames` 121, `frame_rate` `"source"` (#1108),
  `lora_scale` 1.0, `prompt` `prompt:ltx2/deblur_dual_panel`, and
  `constraints.num_frames` `{modulus 8, remainder 1, min_frames 9}`. Both cards warn that generating
  far above the bucket weakens the effect, so a default that drifts off it is a finding.
- **The dual-panel prompts exist and keep their trained shape.**
  `get_prompt("ltx2/deblur_dual_panel")` and `get_prompt("ltx2/decompression_dual_panel")` both
  resolve, `intended_model: ltx-2.5`, and each text keeps the two-panel form: a "Reference shows …"
  half, its "DEBLUR" / "ENHANCE QUALITY" instruction, and a closing clause asserting identity,
  framing and background geometry are identical and only the named defect differs. A prompt that
  loses that closing clause is the one way this silently becomes a general re-render.
- **The bare call is refused, not silently accepted.**
  `validate_workflow(name="templates/ltx2/restore-deblur")` with no `arguments` → `valid: false`,
  one error naming the missing default `asset:blurry.mp4` (#166, same behaviour as M-F013).
Not covered here: an actual restoration pass, or the comparison against `templates/ltx2/two-stage`
that #152 originally asked for. Both weights are 0.9 previews and "did it look better per minute" is
a judgement about output, not a pass/fail — that measurement wants a named source clip and committed
GPU time, which no one has assigned.
cleanup: none — validation and discovery only, writes nothing.
source: tester, model `opus` via provider `anthropic`, verified in #152 on 2026-09-14 against dw on
`lem`. Bullets one through three are the implementer's proposed set, tightened: they proposed
checking only that Deblur names Deblur, and a template naming *both* adapters would pass that. The
`8n+1` refusal they also proposed is deliberately **not** repeated here — M-F016 and M-F022 already assert that
rule for LTX-2.5. The bare-call bullet was added once #166 verified on 2026-09-16, same treatment
as M-F013.

### M-F016 — an unsatisfiable Hub-kernel processor is refused at validate time, not 88s into the load
`templates/ltx2/diffusion-decode` is the one LTX-2.5 template whose decoder is
`LTX2VideoVaeNeighborhoodNattenProcessor`, which fetches a prebuilt `na3d` kernel from
`shi-labs/natten` in its constructor. Whether that kernel exists is a property of the box, not of
the workflow: published natten wheels are built per torch version, and `lem` runs a torch the
published set does not cover. The durable rule is not "this template fails" — it is **the answer
arrives before anything loads, whichever way it goes**. Before the #178 fix the template validated
clean and then failed ~88s in, after the transformer and text encoder were already on the GPU.
This is the LTX-2.5-specific instance of the repo's "refuse before cost" convention (#166's
missing-asset refusal, #174's headroom warning), and it is written as source-level (any processor
whose `__init__` calls `get_kernel(`), so a future Hub-kernel-backed processor is covered by the
same check.
Model/pipeline: LTX-2.5 via `templates/ltx2/diffusion-decode` (step index 1, component
`diffusion_decoder`), against `shi-labs/natten`'s published build variants and whatever torch the
server runs. Free — three `validate_workflow` calls plus one `run_workflow` that must never queue.
**This case is box-dependent by design.** Read the outcome, don't assume it:
- **Unsatisfied box** (what `lem` gave on 2026-09-16, torch 2.14 / x86_64 / CUDA):
  `validate_workflow(name="templates/ltx2/diffusion-decode")` → `valid: false` in seconds, with an
  error whose `path` is **`steps[1].pipeline.configuration.components.diffusion_decoder.attn_processor_type`**
  and whose `message` names the processor class, contains **`cannot be used on this machine`**, and
  lists the rejected build variants with the reason per variant (torch-version mismatch, CPU-arch
  mismatch). The variant list is what makes the error self-diagnosing rather than just a refusal —
  a message that drops it is a regression in its own right.
- **Satisfied box** (natten ships a matching build, or the server's torch moves back into range):
  the same call → `valid: true`. That is a pass, not a failure — the check is allowed to say yes.
expected:
- **The verdict is reached without loading weights.** Either branch above must come back in seconds.
  A call that takes ~88s, or that returns `valid: true` and *then* fails inside a run with a natten
  build-variant error, is the original bug back.
- **The run path refuses too, not just the validate tool.** On an unsatisfied box,
  `run_workflow(workflow_path="templates/ltx2/diffusion-decode", acknowledged_cost=true)` → an
  immediate tool error carrying the same message and the same JSON path, **no job queued** (nothing
  new in `list_jobs`), no GPU time spent. Load-bearing: the 88s cost this case exists to prevent was
  paid by callers who skipped `validate_workflow`, so a fix wired only into the validate tool would
  leave the reported bug live.
- **No false positives on the conv-VAE siblings.** `validate_workflow` on
  `templates/ltx2/text-to-video` and on `templates/ltx2/two-stage` → **`valid: true`** both, each
  with a `plan.estimate`. These are the same LTX-2.5 family and the same checkpoints; only the
  diffusion decoder is natten-backed. A check that refuses these has stopped discriminating and has
  taken the whole LTX-2.5 catalog out with it.
- **It doesn't short-circuit the rest of validation.** `validate_workflow(name=
  "templates/ltx2/diffusion-decode", arguments={"num_frames": 10})` → `valid: false` with **two**
  errors present, one at `arguments.num_frames` (the 8*n+1 grid rule) and one at the
  `attn_processor_type` path. The server's "every schema error comes back at once" contract has to
  survive a check that constructs objects; one error swallowing the other is a finding.
It is a **finding** if the verdict starts costing a model load either way, if the run path stops
refusing on an unsatisfied box, if a sibling LTX-2.5 template starts failing this check, if the two
errors stop co-reporting, or if the refusal message loses the class name or the build-variant list.
A `valid: true` on the diffusion-decode template is **not** by itself a finding — check the run
path and the timing before filing, since natten shipping a matching wheel produces exactly that.
cleanup: none — the three validate calls write nothing, and the `run_workflow` call must be refused
before a job exists. If it *does* queue a job, cancel it (`cancel_job`) and file that as the finding.
source: tester, verified in #178, model `opus` via provider `anthropic`, on 2026-09-16 against
`lem`. All four bullets passed on that date with `lem` in the unsatisfied branch (`valid: false`,
torch 2.14 vs natten's 2.11/2.12/2.13 builds). Proposed by the implementer in its hand-off comment;
added here only after running it over MCP. Related: #178, and #153 (the FlexAttention VRAM issue,
which is a different failure in the same template family and not this).

### M-F017 — an in-memory LTX-2.5 audio+video save fits its audio to the frame count, standalone and chained
LTX-2.5 generates its soundtrack alongside the picture and hands the engine both as in-memory
pipeline output (the audio still a torch tensor on the generating device). Two things have gone
wrong on that path in turn: first (#197 as filed) the codec-padding fit applied to file-decoded
audio was never applied to in-memory shots, so a `previous_result:` chain of shots accumulated a
few samples of drift per seam; then the fix for that called a numpy-only pad on the CUDA tensor and
**every** in-memory LTX-2.5 audio+video save crashed — including the stock
`templates/ltx2/text-to-video` alone — with `can't convert cuda:0 device type tensor to numpy`.
This case pins both: the save succeeds, and the muxed audio sits exactly on the frame count.
Model/pipeline: LTX-2.5 (`Lightricks/LTX-2.5-Diffusers` via `LTX2Pipeline`, `output_type "{np}"`),
sdnq uint4 transformer / int8 Gemma as in `templates/ltx2/text-to-video`. Two runs, ~1.5 min and
~2 min warm at 512×320.
1. `run_workflow(workflow_path="templates/ltx2/text-to-video", arguments={"width": 512,
   "height": 320, "num_frames": 49})` (validate first and bind the fingerprint).
2. An inline workflow with **two** `LTX2Pipeline` steps copied from that template's step
   (`shot_a` with `num_frames: 49`, `shot_b` with `num_frames: 65` — different lengths on
   purpose), same 512×320 / `frame_rate 24.0` / seed 7, each with `result: {content_type:
   "video/mp4", fps: 24, subfolder: "intermediate"}`, followed by `cut`: `{"task": {"command":
   "concat_videos", "arguments": {"videos": ["previous_result:shot_a", "previous_result:shot_b"],
   "trim_frames": 0, "fps": 24}}, "result": {"content_type": "video/mp4", "fps": 24, "subfolder":
   "final"}}`. The shots must reach the concat via `previous_result:`, not `output:` — a file
   round-trip takes the decode path and would not exercise the in-memory fit at all.
3. `get_gallery_metadata` on every file in both manifests.
expected:
- Both jobs **succeed** with a full manifest (1 file, then 3 files). A `failed` job whose error
  mentions `numpy.pad`, `Tensor.cpu()` or "can't convert … tensor to numpy" is the #197 regression
  back; an empty manifest on the standalone template is the catalog's main T2V entry broken.
- For every output, `media.duration_seconds` equals `media.frame_count / media.fps` to the
  reported precision: standalone 49 → `2.041667`; `shot_a` 49 → `2.041667`; `shot_b` 65 →
  `2.708333`; `cut` 114 → `4.750000`, with `frame_count` 114 (= 49 + 65, `trim_frames 0`). A
  duration that overshoots the frame count by tens of milliseconds on a shot, or a cut longer than
  the sum of its shots, is the original drift back.
- `media.sample_rate` 48000, `channels` 2 on each — the mux kept the pipeline's native track,
  it didn't resample it to hit the length.
Headroom warnings (`peaks at +0.0 dBFS` / `decodes at +0.27 dBFS`) on `shot_a` and `cut` are the
`fox_dawn_choir` prompt running hot and are expected; they are not part of this case.
cleanup: `delete_output` on both run directories (all four files) — nothing here is a fixture.
source: tester, verified in #197, model `opus` via provider `anthropic`, on 2026-09-17 against
dw `0.4.0-beta.6` on `lem` (jobs `1fdfe227500e` standalone, `bbbe46872e83` chain; all four
durations landed exactly on frames/24). Proposed by the implementer in its hand-off comment;
added here only after running it over MCP.

### M-F018 — every consumer of an in-memory LTX-2.5 shot gets the fitted audio, not just the muxer
M-F017 measures saved mp4s, and a saved mp4's `duration_seconds` is derived from its frame count —
it passed while the in-memory chain still drifted. The third and fourth rounds of #197 were that
gap: the codec-padding fit was computed inside the save and reached only the file (round 3) or
only whichever consumer happened to share the object instance the save had extracted (round 4:
`concat_videos` saw a fitted track while a `gain_audio` reading the *same* `previous_result:shot`
re-extracted the raw, short waveform). This case measures the audio each in-memory consumer is
actually handed, by tapping it with a zero-gain `gain_audio` written as wav — a wav's
`duration_seconds` is sample-derived, so it can't be flattered by a frame count.
Model/pipeline: LTX-2.5 (`Lightricks/LTX-2.5-Diffusers` via `LTX2Pipeline`, `output_type "{np}"`),
sdnq uint4 transformer / int8 Gemma as in `templates/ltx2/text-to-video`. One run, ~2.5 min warm
at 512×320.
1. An inline workflow with **three** `LTX2Pipeline` steps copied from that template's step
   (`shot_a` 49 frames, `shot_b` 65, `shot_c` 33 — different lengths on purpose), 512×320 /
   `frame_rate 24` / seed 11, each with `result: {content_type: "video/mp4", fps: 24, subfolder:
   "intermediate"}`; then `cut`: `concat_videos` over `["previous_result:shot_a",
   "previous_result:shot_b", "previous_result:shot_c"]`, `trim_frames 0`, `fps 24`, saved
   `video/mp4` to `final`; then four taps `tap_a`/`tap_b`/`tap_c`/`tap_cut`, each `{"task":
   {"command": "gain_audio", "arguments": {"audio": "previous_result:<shot_a|shot_b|shot_c|cut>",
   "gain_db": 0, "start_frame": 0, "num_frames": 1, "fps": 24}}, "result": {"content_type":
   "audio/wav", "subfolder": "intermediate"}}`. Every reference must be `previous_result:`, never
   `output:` — a file round-trip takes the decode path and masks exactly what this case checks.
   Use a seed the step cache has not seen (a cached shot is re-read from disk, same masking).
2. `validate_workflow`, bind the fingerprint, `run_workflow`, `wait_for_job`.
3. `get_gallery_metadata` on the four tap wavs and on the `cut` mp4.
expected:
- The job **succeeds** with 8 manifest entries.
- Each tap wav's `media.duration_seconds` equals its source's frames/24 **exactly** at the reported
  precision: `tap_a` `2.041667`, `tap_b` `2.708333`, `tap_c` `1.375`, `tap_cut` `6.125`
  (`sample_rate` 48000, `channels` 2). A per-shot tap a few hundredths short (round 4 read
  `2.01` / `2.69` / `1.33` against those) while `tap_cut` is exact is the object-identity
  regression back: the muxer/concat got the fit and the audio tasks did not.
- The `cut` mp4 reports `frame_count` 147 (= 49 + 65 + 33) and `duration_seconds` `6.125`. Note
  that this line alone proves nothing about the seams — the cut's own save fits the *sum* to 147
  frames — which is why the per-shot taps are the check, not the cut.
Headroom warnings (`peaks at +0.0 dBFS`) on `shot_c`, `cut` and their taps are the
`fox_dawn_choir` prompt running hot and are expected; they are not part of this case.
cleanup: `delete_output` on the run directory (3 shot mp4s, 1 cut mp4, 4 tap wavs) — nothing
here is a fixture.
source: tester, verified in #197 (round 4), model `opus` via provider `anthropic`, on 2026-09-18
against dw `0.4.0-beta.6` on `lem` (job `cda8a63386c8`, run `20260918-183942-cb5722ed`; all four
taps landed exactly on frames/24, where job `04ab218e7640` the round before had the three
per-shot taps short). Proposed by the implementer in its hand-off comment for `complete`;
placed here because it needs LTX-2.5's in-memory audio+video output shape.

### M-F019 — SpeechT5 speaks in the voice of an `asset:` reference clip, on a half-precision pipe
`generate_speech`'s `speaker_embedding` (#223) reduces a reference wav to a speechbrain x-vector
and hands it to SpeechT5 as `speaker_embeddings`. It failed twice before it ever produced audio on
`lem`: first on tensor shape (`(512,)` where the decoder wants `(1, 512)`), then on dtype — the
x-vector was built float32 while the pipe loads fp16 on CUDA, and the decoder prenet's `F.linear`
refused `Float × Half` (job `54c1edef2d04`). Both are silent to a unit test that asserts float32,
so this case runs the real thing and checks that the embedding actually conditions the output.
Model/pipeline: `microsoft/speecht5_tts` via `TextToAudioPipeline`, x-vector encoder
`speechbrain/spkrec-xvect-voxceleb`; needs `device: cuda` (the dtype bug is CUDA-only: a cpu pipe
is float32 and would pass regardless). Reference clips: the shared cast assets
`asset:qa-cast/hal-voice.wav` and `asset:qa-cast/priya-voice.wav` (both in `common/assets`,
reachable from every workspace). ~12 s warm for two steps.
1. An inline workflow with two `generate_speech` steps, identical except for the clip: `{"text":
   "The quick brown fox jumps over the lazy dog near the river bank.", "model_name":
   "microsoft/speecht5_tts", "device": "cuda", "speaker_embedding": "asset:qa-cast/hal-voice.wav"}`
   as `hal`, the same with `asset:qa-cast/priya-voice.wav` as `priya`, each saved `audio/wav` to
   `final`. No top-level seed (SpeechT5's prenet samples anyway).
2. `validate_workflow`, `run_workflow`, `wait_for_job`; `get_gallery_metadata(envelope=true)` on
   both wavs.
3. Adjacent: a one-step workflow with `model_name: "suno/bark-small"` and the same
   `speaker_embedding`; run it and read the job's `error`.
expected:
- Step 1's job **succeeds** with two manifest entries; both wavs report `sample_rate` 16000,
  `channels` 1, `duration_seconds` between 5 and 9, `mean_dbfs` above -35 (speech, not silence).
  A `RuntimeError: mat1 and mat2 must have the same dtype` in the traceback is the dtype bug back;
  a `speaker_embeddings` dimension error at `modeling_speecht5.py` is the shape bug back.
- The two wavs differ in a way a run-to-run resample does not: `peak_dbfs` apart by ≥ 1 dB, or
  `mean_dbfs` apart by ≥ 1.5 dB, or the second-by-second `rms_dbfs` profile places its deepest
  pause in a different second. (On 2026-09-18: hal -6.0 / -27.4 with the pause at s2, priya -7.8
  / -24.9 with the pause at s1–s2; a second hal take landed at -5.8 / -27.6, pause at s2 — the
  same voice is self-consistent to within ~0.3 dB on both figures.) Two wavs that match each other
  as closely as two takes of one voice means the embedding is being ignored.
- Step 3's job **fails** before any model loads (≤ 5 s) with `error` naming the model and the
  argument: `suno/bark-small takes no 'speaker_embedding' - only a SpeechT5 model conditions on an
  x-vector`. A Bark job that *succeeds* with the argument present is the guard gone.
cleanup: `delete_output` on both run directories. The two voice clips are shared cast fixtures
owned by the tester's `qa-cast`, not this suite — leave them.
source: tester, verified in #223, model `opus` via provider `anthropic`, on 2026-09-18 against dw
`0.4.0-beta.6` / transformers 5.16.1 on `lem` (jobs `47a9022d296f` two voices, `aefa805e32ed` hal
control, `c3525c29b650` Bark rejection). Placed here rather than `smoke` because it is tied to one
checkpoint and one encoder and needs a CUDA box for the dtype half to mean anything.

### M-F020 — editing one shot of an identity-referenced H3 `for_each` list re-renders only that shot, and casting it from files actually skips the portrait steps
The step cache's whole value on a seeded, list-driven template is that fixing one line of one shot
does not pay for the others. Before #253 it never did for any step carrying an image/audio/video
reference: the `MiniMaxH3*Reference` / `LTX2ReferenceCondition` dataclasses are rebuilt fresh from
the source file on every run, wrap `PIL.Image`/array/tensor fields with no value equality, and the
cache's `deep_equal` turned the comparison error into "unequal" — an unconditional miss for exactly
the steps that cost the most. A unit test on the equality helper can pass while a real reference
still misses (the realized value is what matters), so this case runs the real thing.
Model/pipeline: `MiniMaxAI/MiniMax-H3` via `templates/minimax/dialogue-short` (stored `seed` 42),
`device: cuda`. Cast: the shared assets `asset:qa-cast/{priya,hal}-portrait.jpg` and
`asset:qa-cast/{priya,hal}-voice.wav` (in `common/assets`). Paid, ~15 min + ~5 min on an RTX 3090
— opt-in, run it when the step cache, `for_each` expansion, `realize_args`, or the H3 reference
adapters change. Both runs must land on the same worker process (nothing between them, no restart),
since the cache is in-memory and #244 (persistence across a restart) is a separate, parked question.
**Cast arm (rides on step 1's validate and job).** `templates/minimax/dialogue-short` can be cast
from portraits that already exist: a shot entry's subject reference takes `from_file: "asset:..."`
exactly as its voice references do. Before #122 the two Z-Image `draw_character_a` /
`draw_character_b` steps still ran and their output was discarded — about 55 s and two model loads
bought and thrown away on every episode, with no argument a caller could pass to avoid it. A
recurring cast is the headline use of this template, so the saving is the feature, and it is
invisible from the deliverable: a cast run and an uncast run produce the same kind of file. S-F027
pins the *engine's* elision cheaply; this arm pins that this template is actually wired to benefit,
which takes a real run.
1. `validate_workflow(name="templates/minimax/dialogue-short", workspace=<this suite's>,
   arguments=A)` where `A` = `character_a_voice`/`character_b_voice` as the two voice assets,
   `seam_fade_ms: 80`, and a two-entry `shots` list — `accuse` (124 frames, both portraits as
   `variable:subject_reference_type` `from_file` refs + both voices as `variable:voice_reference_type`
   refs from the two variables) and `deflect` (124 frames, hal's portrait + `character_b_voice`),
   each with a `subject_definitions:`/`summary:` prompt. Keep this validate's `plan` for the cast
   arm. Then `run_workflow` with the bound ack; `wait_for_job`. For the cast arm, read this job's
   `get_job` (its `warnings` and manifest) and its `get_job_events` (the `warning` events and the
   `loading` phases).
2. Change **only** the spoken line inside `deflect`'s prompt. `validate_workflow` again, same
   name/workspace; then `run_workflow`, `wait_for_job`, `get_job_events(after=-1, limit=14)`.
3. Adjacent: `validate_workflow` a third time with step 2's arguments unchanged.
4. Cast-arm control: `validate_workflow` on the same template, same workspace, with **no** `shots`
   override.
expected:
- Step 1: `plan.cached_steps: 0`; the job succeeds with no `reused` on any manifest entry.
  - M-F001's paid form, on this job: the concatenated `episode` output is stereo at the shots' own
    sample rate with the expected frame count (2 x `num_frames`), and each shot visibly carries the
    referenced cast. Log its latency to `regression-perf/M-F001.jsonl` per M-F001's `metrics:`.
- Step 2: `plan.cached_steps: 1`. The job succeeds in roughly a third of step 1's time; events show
  `step_start shot@accuse` → `step_end … reused: true` within the first second, its `files`
  naming **step 1's** run dir (`<run-1>/intermediate/…shot@accuse.0-0.0.mp4`), then `shot@deflect`
  through its full denoise and `episode` re-run. `get_job`'s manifest carries `reused: true` on
  `shot@accuse` **only**. `shot@accuse` going through `iteration_start` → `generating` → denoise
  steps is the bug back — and note `phase: cached` at 0.1 s on every step is the *pipeline*
  residency, not step reuse; only `reused` on `step_end`/the manifest counts.
- Step 3: `plan.cached_steps: 3` — every member and the join are held.
- (#255, verified: the cached estimate is `plan.estimate.cached_minutes`; `minutes` is unchanged
  by design. Not asserted here.)
- Cast arm, on step 1:
  - **Before the run, which is the part the cost acknowledgement depends on.** Step 1's validate
    (voices, and `shots` entries whose subject references use `from_file: "asset:<portrait>"`) →
    a `plan` whose `elided_steps` names **both** `draw_character_a` and `draw_character_b`, each
    with a reason, and whose `steps` is reduced accordingly (2 for a one-entry `shots` list,
    against 8 for the stock five-shot default). The count a caller acknowledges must be the count
    that runs.
  - **The run.** Step 1's job → `succeeded`, with both draw steps named in the job's
    **`warnings`** as not having run, each naming the argument that overrode them
    (`overridden_by`, and `kind: "step_elided"` on the matching `warning` event). Per #157 the
    wording must **not** suggest a misspelled reference or a missing `result` when the step was
    elided because an argument was supplied — that is the happy path, not a suspected fault.
  - **Neither portrait is written.** The manifest contains only the shot(s) under
    `intermediate/` and the assembled episode under `final/` — no Z-Image output.
  - **No Z-Image is ever loaded.** `progress` / `get_job_events` go straight to the first shot
    step with `phase_detail` naming the H3 pipeline. There must be no `loading` phase for the
    portrait model at all: a run that loads the weights and then discards the image has not saved
    the expensive half.
  - **Control — the uncast default is unchanged (step 4).** `validate_workflow` on the same
    template with **no** `shots` override → `steps: 8`, `elided_steps: []`,
    `list_entries.shots: 5`. Both draw steps still run for a caller who did not supply portraits,
    because the stock shots reference them. This control is the whole safety margin: elision that
    fired here would silently break the default deliverable.
  - The template's `save: false` on the two draw steps is what lets elision reach them (the
    engine keeps any step that saves — S-F027 guardrail 1), so the cast validate above is itself
    the check that the template half is still in place.
metrics: step 2's job `started_at`→`finished_at` in seconds (`latency`, `condition:
one-shot-cached`), logged to `regression-perf/M-F020.jsonl`. A reading near step 1's full time is
the miss back even if `reused` somehow survived.
cleanup: `delete_output` on both run directories (this sweeps the cast run's outputs too). The cast
assets are the tester's `qa-cast` fixtures — portraits and voice clips are durable fixtures; leave
them.
source: tester, verified in #253, model `opus` via provider `anthropic`, on 2026-09-20 against dw
`0.4.0-beta.6` on `lem` (jobs `410af2dcc1aa` cold, 877 s; `2493b23f555f` one shot cached, 285 s;
third validate `cached_steps: 3`). Implementer proposed the case in its hand-off; placed here
because it depends on the H3 reference dataclasses and a CUDA box.

absorbs: M-F032 (merged 2026-11-26, suite review)
- M-F032: tester, model `opus` via provider `anthropic`, verified in #122 on 2026-09-14 against dw 0.4.0-beta.4 on `lem`, workspace `qa-ep11` (job `af59273620ae`, run `20260914-044007-369fdaf5`, one-entry `shots` cast from `asset:qa-cast/{priya,hal}-portrait.jpg`, succeeded in 535.8 s against an 8.4 min `derived` estimate; both draw steps warned, manifest two entries, first `loading` phase was `pipeline: MiniMaxAI/MiniMax-H3`). Proposed by the implementer in that issue; the one-entry `shots` list is mine, to buy the same evidence for a quarter of the five-shot price. source: moved from C-F021 (curation 2026-09-24)

### M-F021 — a hot intermediate that a normalizer consumes is not warned about; one nothing re-levels still is
Music 3 always lands at or over full scale, and until #627 `templates/minimax/music-video` saved
that raw mp3 (`write_song`, `subfolder: intermediate`) before `balanced` (`normalize_audio`,
-3.0 dBFS) re-levelled it into the only deliverable. Until #286 the `audio_no_headroom` check fired on that
intermediate save on every stock run — a warning for a designed-in condition, which trains a
reader to ignore `job.warnings` (the thing #161 was fixing). The fix suppresses the pre-write
(`audio_no_headroom`) and post-write (`audio_clipped`) checks on a save whose result a later
`normalize_audio` or `match_levels` step consumes — and *only* those two tasks: a step that
merely reads the result (a `slice_audio` conditioning read) does not suppress it. This case
pins both halves, because a suppression that widened to "any consumer" would silence the
warning on a genuinely un-normalized clipped save and look identical on the template run.
**Measure the hot input.** The inline halves are only evidence if the mp3 they read really is
over -0.5 dBFS — a quieter input would pass the warning check for the wrong reason. Since #627
the template saves no `write_song` mp3, so the template half no longer exercises the
suppression; the positive half carries that evidence. Model/pipeline: MiniMax Music 3
(write_song) + MiniMax H3 `ref2va` (shots) for the template half, which rides on whatever
`music-video` render the suite does for M-F006/M-F012 rather than paying for its own. The
inline halves are utility-only and take seconds: first make the hot input with an inline
`normalize_audio(audio: "asset:song/la-vela.mp3", peak_dbfs: 0, sample_rate: 44100)` with
`result: {content_type: "audio/mp3", sample_rate: 44100}`, and confirm
`get_gallery_metadata(<that mp3>).media.peak_dbfs` is at or above -0.5 (+0.244 on 2026-11-27).
expected:
- **Template half.** On a `music-video` run (any `shots`/`audio_duration`), `job.warnings`
  carries no entry naming `write_song` — neither `audio_no_headroom` nor `audio_clipped` — and
  the manifest's `write_song` entry has `files: []` (#627). The final mp4's `peak_dbfs` stays
  strictly below 0 (M-F012's bullet).
- **Negative half — a reader is not a normalizer.** Inline workflow, two `task` steps:
  `resave` = `slice_audio(audio: "output:<the hot stand-in mp3>", start_seconds: 0,
  duration_seconds: <the stand-in's full duration>, sample_rate: 44100)` with
  `result: {content_type: "audio/mp3", sample_rate: 44100, subfolder: "intermediate"}`;
  `reader` = `slice_audio(audio: "previous_result:resave", start_seconds: 0,
  duration_seconds: 2, sample_rate: 44100)`, no `result`. `job.warnings` **must** carry
  `resave: The soundtrack written to … peaks at +N dBFS, which leaves no headroom …`. An empty
  list here is the regression — check the slice's own `peak_dbfs` first (a slice that misses
  the hot part is correctly unwarned; take the whole track).
- **Positive half — a normalizer is.** Same `resave`, then `balanced` =
  `normalize_audio(audio: "previous_result:resave", peak_dbfs: -3.0, sample_rate: 44100)` with
  `result: {content_type: "audio/mp3", sample_rate: 44100, subfolder: "final"}`.
  `job.warnings` is empty; both files are in the manifest.
cleanup: `delete_output` on the stand-in run's and the two inline runs' folders. The `music-video` render belongs to
whichever case ran it.
source: tester, verified in #286, model `opus` via provider `anthropic`, on 2026-09-21 against dw
`0.4.0-beta.6` on `lem`, workspace `qa-ep28`. Template run `0d21109872ee` (2 shots,
`audio_duration: 12`, 13.0 min): warnings = elision note + #246 fit-trim only; intermediate
`peak_dbfs: +0.305`, deliverable `-4.737`. Negative `37bea958364b` warned (`+0.3 dBFS`); a
first attempt slicing only 6 s (`84a617565b28`, `-1.91 dBFS`) was correctly silent, which is
where the "take the whole track" note comes from. Positive `495f91d39f78`: `warnings: []`.
Implementer proposed the case in its hand-off; placed here because it needs a Music 3 track.
amended: 2026-11-27, harnest#377 (Don's ruling): the inline halves read a `normalize_audio` stand-in of `asset:song/la-vela.mp3` at 0 dBFS (measured ≥ -0.5) and the template half checks `write_song` has `files: []`, since dkackman/diffusers-workflow#627 (verified, breaking-change) stopped saving the `write_song` mp3.

### M-F022 — LTX-2.5 text-to-video refuses a (width, height, num_frames) that cannot fit VAE decode, at validate time
`templates/ltx2/text-to-video` declares a top-level `vram_estimate` (`base_gb` + `bytes_per_voxel`
over `width * height * num_frames`) that `validate_workflow` checks against the template's
`cost[].vram_gb` (24 GB, RTX 3090). Before #265 the frame-count grid rule (`8*n+1`, also M-F016) was the
only bound, so `num_frames: 345` validated clean, ran all eight denoise steps (~5 min of GPU) and
then died in the VAE decoder's conv3d. The ceiling is the "refuse before cost" counterpart to that
rule: a voxel count the decode can't fit is an **error**, not a warning, before anything loads.
Model/pipeline: LTX-2.5 via `templates/ltx2/text-to-video`, RTX 3090's 24 GB `cost` entry. Free —
four `validate_workflow` calls, nothing runs. The calibration numbers (`base_gb`, `bytes_per_voxel`)
are the implementer's to move; this case pins the far side of the ceiling and a known-safe point,
not the exact breakpoint, so a recalibration doesn't turn it into a false finding.
expected:
- `validate_workflow(name="templates/ltx2/text-to-video", arguments={"num_frames": 345})` →
  **`valid: true`**, `checked_arguments: ["num_frames"]`, a `plan.estimate`. 345 is the original
  repro and a confirmed post-#266 pass; a ceiling that refuses it has been recalibrated too tight.
- `validate_workflow(name="templates/ltx2/text-to-video", arguments={"num_frames": 900})` →
  **`valid: false`** with **two** errors: one at `arguments.num_frames` (the `8 * n + 1` grid rule)
  and one at **`arguments`** whose message names the product (`960*544*900`), the projected figure
  (`projects to 28.32 GB VRAM` at the 2026-09-21 calibration — the number may move, the shape
  must not), the declared ceiling (`above the 24 GB declared for RTX 3090`) and `#265`. Both
  errors must co-report; one swallowing the other is the "every schema error at once" contract
  broken.
- `validate_workflow(name="templates/ltx2/text-to-video", arguments={"num_frames": 121, "width": 1920, "height": 1088})`
  → **`valid: false`** with the `arguments` ceiling error and *no* `arguments.num_frames` error —
  the ceiling reads width and height, not only the frame count, and a grid-clean count doesn't
  mask it.
- `validate_workflow(name="templates/ltx2/text-to-video", arguments={"num_frames": 121})` (the
  default) → `valid: true`, no warnings. The check must not touch the template's own default.
It is a **finding** if 900 frames or 1920x1088 validates clean, if the refusal degrades to a
warning, if 345 or the default starts being refused, if the two errors at 900 stop co-reporting, or
if the message loses the product, the projected GB, the declared ceiling or the issue reference.
Covered elsewhere: the `run_workflow` refusal is M-F024 (#265); the H3 templates' declared
ceilings are M-F026 (#324).
cleanup: none — four validate calls, nothing written.
source: tester, verified in #265 (partial verify — this half passed, the run-path and H3 halves
bounced), model `opus` via provider `anthropic`, on 2026-09-21 against `lem` `develop @ d5e3725`.
All four bullets passed on that date (345 → true; 900 → 28.32 GB refusal + grid error; 1920x1088x121
→ 25.08 GB refusal; 121 → true). Implementer proposed the 900/345 pair in its hand-off; added here
only after running it over MCP. Related: #266 (the offload change the calibration rests on).

### M-F023 — LTX-2.5 text-to-video's transformer leaves VRAM before VAE decode, so a 345-frame clip fits a 24 GB card
`templates/ltx2/text-to-video` runs its 12.44 GB transformer under `group_offload` (`block_level`,
one group, streamed) rather than pinning it to `cuda` with `preserve_device_placement`. Before #266
the transformer stayed resident through the decode, and #265's 345-frame repro OOM'd in the VAE's
conv3d with ~11.7 GB free for a decode that needed ~13 GB. This case is the run-path counterpart to
M-F022: M-F022 pins that the ceiling admits 345 frames, this one pins that 345 frames actually
completes — and *why*, so a template edit that quietly re-pins the transformer is caught by the
memory event rather than by a later OOM. Model/pipeline: LTX-2.5 (`Lightricks/LTX-2.5-Diffusers`)
via `templates/ltx2/text-to-video`, RTX 3090 (24.1 GB). **Paid** — ~4 min of GPU cold; the
transformer load dominates, so run it before anything else that would evict it, not after.
expected:
- `run_workflow(workflow_path="templates/ltx2/text-to-video", arguments={"num_frames": 345}, acknowledged_cost=true, wait_seconds=55)`
  then `wait_for_job` until done → `status: succeeded`, one `final/*.mp4` in the manifest, no
  `warnings`, no `error`. An OOM here is the original #265 failure back.
- In `get_job_events`, the `memory` event that immediately follows the `phase: decoding` event
  (right after `pipeline_step` 8/8) has **`gpu_memory_allocated_mb` under 4000** — the transformer
  is off the card going into decode. The 2026-09-21 reading was 2163 MB; ~14 GB at that point means
  the transformer is resident again, which is the bug, even if the run happens to survive.
- The eight `pipeline_step` events are evenly spaced: the gap between consecutive ones is within
  ~10% of the 13.1–13.2 s baseline (2026-09-21, uint4 transformer). A large jump means the
  group_offload has turned into per-step leaf streaming (`num_blocks_per_group` collapsed) — the
  throughput cost the whole-transformer group was chosen to avoid.
- The post-`workflow_end` `memory` event shows allocated back near the idle floor (~1.75 GB on
  2026-09-21), not the transformer's 12 GB — nothing leaks past the job.
It is a **finding** if the run fails with OOM, if the decode-entry `gpu_memory_allocated_mb` is
above ~4000, if a denoise gap exceeds the baseline by more than ~10% without a diffusers/torch
upgrade explaining it, or if the transformer is still resident after `workflow_end`.
metrics: `denoise_step_seconds`, condition `uint4`, unit `s` — the mean gap between consecutive
`pipeline_step` events (steps 1→8), from the job's own `at` timestamps; and `decode_entry_allocated`,
condition `-`, unit `MB` — `gpu_memory_allocated_mb` from the `memory` event following
`phase: decoding`. Both logged to `regression-perf/M-F023.jsonl`, pass or fail.
cleanup: `delete_output(job_id=<the run's job id>)` — the run directory goes whole; keep it only
if the run failed and an issue needs the traceback.
source: tester, verified in #266, model `opus` via provider `anthropic`, on 2026-09-21 against
`lem` `develop @ d5e3725`: job `cb2f0aeb0609` succeeded in 243 s; decode-entry allocated 2163 MB
(free 12759 MB); steps at 13.1–13.2 s; post-job allocated 1750 MB. Implementer proposed the
345-frame run in its hand-off; the memory-event bullets are the tester's, added only after reading
them over MCP. Related: #265 (M-F022, the validate-time ceiling).

### M-F024 — LTX-2.5 text-to-video refuses an over-ceiling (width, height, num_frames) on `run_workflow` too, before anything loads
The `vram_estimate` ceiling M-F022 pins at validate time is also enforced at run time, beside
`apply_constraints` in the workflow's prepare step — so a caller that skips `validate_workflow`
(or folds its arguments differently) is refused on submission, not 5 minutes later in the VAE.
Before the second half of #265 landed, `run_workflow` with the same arguments `validate_workflow`
refused returned `status: running` and began loading the transformer. This case pins that the run
path and the validate path refuse the same thing with the same message, and that the refusal
happens before a run directory or a load phase exists. Model/pipeline: LTX-2.5 via
`templates/ltx2/text-to-video`, RTX 3090's 24 GB `cost` entry. Effectively free — the two refused
submissions fail in under 3 s with no model load; the one accepted submission is cancelled during
its load phase (~90 s wall, a cooperative cancel waits for the load to reach a boundary).
expected:
- `run_workflow(workflow_path="templates/ltx2/text-to-video", arguments={"num_frames": 353}, acknowledged_cost=true, wait_seconds=20)`
  → **refused at submit** (#676): the call returns a tool error and no job is created (`list_jobs`
  shows none), so no `loading` phase ever begins. The error carries the *same* ceiling message
  `validate_workflow` reports for these arguments (the product `960*544*353`, `projects to … GB
  VRAM`, `above the 24 GB declared for RTX 3090`, `#265`), followed by `This job needs … GB of
  VRAM, more than any card here has`.
  353 is the first grid point past the confirmed-safe 345, so it sits just over the ceiling at the
  2026-09-21 calibration; if a recalibration admits it, move to the next refused grid point rather
  than calling this a finding.
- `run_workflow(workflow_path="templates/ltx2/text-to-video", arguments={"num_frames": 121, "width": 1920, "height": 1088}, acknowledged_cost=true, wait_seconds=15)`
  → **refused at submit** the same way, with the `1920*1088*121` ceiling message — the run-time
  gate reads width and height, not only frames, same as the validate-time one.
- `run_workflow(workflow_path="templates/ltx2/text-to-video", arguments={"num_frames": 345}, acknowledged_cost=true, wait_seconds=6)`
  → **`status: running`**, a non-null `run_id`, `progress.phase: "loading"` — the confirmed-safe
  point is *not* over-refused by the run-time gate. Then `cancel_job(job_id)` and `wait_for_job`
  until `status: cancelled`; the job isn't meant to finish (M-F023 is the case that runs it out).
It is a **finding** if 353 or 1920x1088 creates a job (comes back `running`/`queued`, reaches a
`loading` phase, or gets a `run_id`), if the run-time error text differs from the
validate-time text for the same arguments, if it degrades to a `warnings` entry on a running job,
or if 345 is refused on submission.
cleanup: `delete_output(job_id=<the 345-frame job's id>)` — the cancelled run leaves a run
directory; the two refused submissions create no job, so there is nothing to delete for them.
source: tester, verified in #265 (the run-path half; the H3 half split to #324), model `opus` via
provider `anthropic`, on 2026-09-21 against `lem` `develop @ 7e1a1a5`: job `1ba74592fb81` (353)
failed in 2.9 s and `872838db5cb7` (1920x1088x121) in 0.3 s, both `run_id: null` with the
validate-time message verbatim; `c84504466b5c` (345) entered `loading` and was cancelled.
Related: M-F022 (the same ceiling at validate time), M-F023 (345 frames running to completion).

### M-F025 — the unquantized FLUX templates offload, so they load on the 24 GB card they ship for
`templates/prompt-weighting` (FLUX.1-schnell, bf16) and `templates/step-caching` (FLUX.1-dev, bf16)
are the two catalog templates that load a full-precision FLUX pipeline without quantizing it. Before
#318 neither carried an `offload` key, so `place_component` moved the whole pipeline onto the GPU in
one piece and OOM'd ~26 s in, still in `phase: loading`, on lem's RTX 3090 (23.56 GiB) — a stock
template that could never run on the box it ships with. The fix gave both `offload: model`, the
pattern the sibling FLUX templates (`lora`, `lora-styles`, `ip-adapter`, `image-variation`,
`image-to-image`) already use. This case pins that both templates get through `loading` and produce
an image; a template edit that drops the offload (or a `place_component` change that ignores it)
comes back as the OOM. Model/pipeline: `black-forest-labs/FLUX.1-schnell` and
`black-forest-labs/FLUX.1-dev` via `FluxPipeline`, RTX 3090 (24 GB). **Paid** — ~80 s of GPU each,
cold; run with the card otherwise idle so a leftover from an earlier case can't be mistaken for
the regression.
expected:
- `run_workflow(workflow_path="templates/prompt-weighting", arguments={"prompt": "a (red:1.4) apple on a wooden table"}, acknowledged_cost=true, wait_seconds=55)`
  then `wait_for_job` until done → `status: succeeded`, no `error`, no `warnings`, one
  `final/*.jpg` in the manifest. The `still_running` reply at 55 s should already show
  `phase: generating` with `denoise_step` moving — `loading` is where the bug lived.
- `run_workflow(workflow_path="templates/step-caching", acknowledged_cost=true, wait_seconds=55)`
  with its defaults, then `wait_for_job` until done → `status: succeeded`, no `error`, no
  `warnings`, one `final/*.jpg`.
It is a **finding** if either job fails with `CUDA out of memory` (in any phase, but `loading`
is the original), if either fails to leave `phase: loading` within ~55 s while the card is
otherwise idle, or if either finishes with a non-empty `warnings` about device placement.
cleanup: `delete_output(job_id=<each run's job id>)` — both run directories go whole; keep one
only if it failed and an issue needs the traceback.
source: tester, verified in #318, model `opus` via provider `anthropic`, on 2026-09-21 against
`lem` `develop @ 7e1a1a5`: job `0f82bac02a68` (prompt-weighting) succeeded in ~78 s and
`0e4e39a8a70d` (step-caching) in ~75 s, both cold, no OOM. The implementer proposed the case in
its hand-off; both runs were confirmed over MCP before it was added.

### M-F026 — the 768p H3 template refuses a frame count its VRAM ceiling cannot fit, and declares a cost
The H3 counterpart to M-F022. Before #324 none of the MiniMax H3 `shot` templates carried a `cost`
array or a `vram_estimate`, so `templates/minimax/video-with-audio-768p` at `num_frames: 345` (the
family's own grid ceiling, LTX-style `17*n+5`) validated clean and OOM'd mid-denoise on lem's
RTX 3090 (job `282172105da1`: 20.25 GiB allocated + a refused 5.57 GiB). The fix declared
`cost: [{cuda, RTX 3090, vram_gb: 24, minutes: 9.87}]` and a `vram_estimate` (`base_gb` +
`bytes_per_voxel` over `width * height * num_frames`, fitted from that OOM and the 960x544x124
image-to-video point) on five templates: `video-with-audio-768p`, `video-with-audio`,
`reference-to-video`, `enhance-prompt` (cost + estimate) and `storyboard` (estimate only, cost was
already curated). Model/pipeline: MiniMax H3 via `templates/minimax/video-with-audio-768p` at its
1344x768 canvas. Free — validate calls only. As in M-F022, the calibration constants are the
implementer's to move; this pins the far side of the ceiling and a known-safe point, not the
breakpoint (which sat between 277 and 294 frames at the 2026-09-21 calibration).
expected:
- `validate_workflow(name="templates/minimax/video-with-audio-768p", arguments={"num_frames": 345})`
  → **`valid: false`**, one error at path **`arguments`** whose message names the product
  (`1344*768*345`), the projected figure (`projects to 25.82 GB VRAM` at the 2026-09-21
  calibration — the number may move, the shape must not), the declared ceiling (`above the 24 GB
  declared for RTX 3090`) and `#324`. No `arguments.num_frames` grid error — 345 is on-grid.
- `validate_workflow(name="templates/minimax/video-with-audio-768p")` (the 124-frame default)
  → `valid: true`, no warnings, a `plan.estimate` with `minutes` set. The check must not touch
  the template's own default.
- `validate_workflow(name="templates/minimax/video-with-audio-768p", arguments={"num_frames": 243})`
  → `valid: true` — a mid-range count well under the ceiling must not be refused.
- `list_workflows(shape="shot", traits="has-audio")` → `details["templates/minimax/video-with-audio-768p"].cost`
  is a one-entry list with `device: "cuda"`, `vram_gb: 24` and a numeric `minutes`; the same for
  `video-with-audio`, `reference-to-video`, `enhance-prompt` and `storyboard` (`cost` not null on
  any of the five).
It is a **finding** if 345 validates clean on the 768p template, if the refusal degrades to a
warning or lands at `arguments.num_frames` instead of `arguments`, if the default or 243 starts
being refused, if the message loses the product, the projected GB, the ceiling or the issue
reference, or if any of the five templates' `cost` goes back to null. The 11 H3 shot templates left
undeclared in #324 (`image-to-video`, `first-and-last-frame`, `chained-segments`, …) validating
clean at 345 is *not* a finding of this case — add them here when they get declared and verified.
cleanup: none — validate/list calls only, nothing written.
source: tester, verified in #324, model `opus` via provider `anthropic`, on 2026-09-21 against
`lem` `develop @ 8459606` (cd34174 deployed). All four bullets passed on that date (345 → 25.82 GB
refusal; default, 124, 243, 260, 277 → true; 294 → 24.41 GB refusal; five `cost` entries present).
The implementer proposed the 345 bullet in its hand-off; added only after running it over MCP.
Related: #265 (LTX2 half, M-F022), #266.

### M-F027 — `dialogue-short` releases MiniMax-H3 after its last shot, before `concat_videos` assembles the cut
In `templates/minimax/dialogue-short` the `shot` step (a `for_each` over `variable:shots`, MiniMax-H3
via ModularPipeline) sets `"release_pipeline": true`. `for_each` carries that onto the last member
only, so H3 loads once, is reused by every later member, and is freed before `episode`
(`concat_videos`, `gather:shot`) runs. Before #344 the ~50 GB H3 stayed resident through the
assembly and a long `shots` list was OOM-killed. Model/pipeline: MiniMax-H3 via
`templates/minimax/dialogue-short` (Z-Image for the two `draw_character_*` steps). **Paid**: about
15 min of GPU for two 124-frame shots.
expected:
- `get_workflow("templates/minimax/dialogue-short")` → the `shot` step has `"release_pipeline": true`.
- `run_workflow(workflow_path="templates/minimax/dialogue-short", arguments={"num_inference_steps": 8,
  "shots": <two entries in the shape the listing's `lists` declares, one per character reference>},
  acknowledged_cost=true, wait_seconds=55)`, then `wait_for_job` until done → `status: succeeded`,
  one `final/*.mp4`, no `error`. A non-default `num_inference_steps` keeps a step-cache hit from
  serving the shots without loading H3.
- In `get_job_events`, the second `shot@` member reports phase `cached`, meaning H3 was reused, not
  reloaded.
- There is exactly one `pipeline_released` event for `shot`, on the **last** member. It comes
  **before** `episode`'s `step_start`, and the `memory` event right after it shows
  `gpu_memory_allocated_mb` in the tens of MB (10.7 MB on 2026-09-22). If no release happens, or it
  happens after `episode` starts or on the first member, that is the #344 bug back.
It is a **finding** if the run is OOM-killed, if `release_pipeline` is gone from the template, if
the release is missing or out of order, or if a later member reloads H3.
Host RSS is asserted by M-F030 on the same job (#368, verified).
cleanup: after M-F030 has read this job, `delete_output(job_id=<the run's job id>)` removes the run directory whole. Keep it only if
the run failed and an issue needs it.
source: tester, verified in #344, model `claude-opus-5-5` via provider `anthropic`, on 2026-09-22
against `lem` `develop @ e5bfb9e`: job `41e3ced1c3ce` succeeded in ~867 s. `shot@react` was
`cached`; `pipeline_released` (seq 121, +863.9 s, GPU allocated 257.8 → 10.7 MB) preceded
`episode` `step_start` (seq 127, +864.9 s). Related: #368 (host RSS).

### M-F028 — `restore-faces` runs on its defaults, with no `low_cpu_mem_usage: false` in its `generate` step
`templates/restore-faces` generates with Z-Image Turbo (`Tongyi-MAI/Z-Image-Turbo`, `ZImagePipeline`,
bf16), then runs the `restore_faces` task (GFPGAN, `leonelhs/gfpgan` / `GFPGANv1.4.pth`). Before #346
its `generate` step's `from_pretrained_arguments` carried `"low_cpu_mem_usage": false`, which diffusers
refuses when parallel loading is on (dw's server default). The job died ~6 s in with `Parallel loading
is not supported when not using low_cpu_mem_usage.`, and validate passed it. It was the only catalog
template with that key, so a template author copying its old form would bring the failure back.
**Paid**: about 40 s of GPU, warm.
expected:
- `get_workflow("templates/restore-faces")` → `steps[0].pipeline.from_pretrained_arguments` has no
  `low_cpu_mem_usage` key, or has it set to `true`.
- `validate_workflow(name="templates/restore-faces", arguments={})` → `valid: true` (the no-seed
  step-cache warning is expected).
- `run_workflow(workflow_path="templates/restore-faces", arguments={}, acknowledged_cost=<bound plan>,
  wait_seconds=55)`, then `wait_for_job` if still running → `status: succeeded`, no `error`, and no
  warnings other than the no-seed step-cache warning, one `vram_config_differs` naming
  `models/z-image` (#954: the step sets no offload), and on mps `device_adjusted` notes such as
  automatic attention slicing (#1727). The manifest has two steps: `generate` (one
  `intermediate/*.jpg`) and `restore` (one `final/*.jpg`).
It is a **finding** if the run fails with the parallel-loading `NotImplementedError` or any load-time
error, or if `low_cpu_mem_usage: false` reappears in the template.
cleanup: `delete_output(job_id=<the run's job id>)` removes the run directory whole.
source: tester, verified in #346, model `claude-opus-5-5` via provider `anthropic`, on 2026-09-22
against `lem` `develop @ e5bfb9e`: job `ef9c0e9cc3ff` succeeded in ~40 s. The implementer proposed
the case in its hand-off, and it was added only after that run.

### M-F029 — a resident H3 `for_each`'s host-memory projection fits base + marginal, not whole peak × entries
Depends on MiniMax H3 (t2va, 544p turbo LoRA) history, not on a fixture in this suite's workspace:
`acorn-wars/shots-batch` in workspace `acorn-wars` is a resident `for_each: "variable:shots"` over
one H3 step, and its runs cover two list lengths (1 and 5 entries; 7 runs as of 2026-09-22). Before
#348, `validate_workflow` divided the whole observed peak by entry count, then multiplied it back out,
so 5 entries projected ~305 GB against a measured ~62 GB. **Free**: validation only, no run.
`use_workspace("acorn-wars")` (the `workspace=` argument on `validate_workflow` does not resolve a
workspace-stored workflow name), then:
1. `validate_workflow(name="acorn-wars/shots-batch", arguments={shots: [5 entries of {name, prompt,
   num_frames: 158}]})`;
2. the same call with 12 entries.
expected: both return `valid: true`. The projection warning fires only when the projection exceeds
0.9 × `host_memory_total_mb` (amended per Don's ruling on #909): above that ceiling, exactly one
warning each, beginning `Projected host memory for this run (~N MB at <5|12> entries, extrapolated
from runs of 1 and 5 entries)`; below it, no host-memory warning, and N is read from
`plan.host_memory.projected_mb` instead (on lem the ~61.6 GB figure sits under a ~115.8 GB ceiling,
so no warning is expected there). A warning below the ceiling, or none above it, is a finding. N at 5 entries
should be within ~10% of the largest single 5-entry run's peak (~61.6 GB on lem, 2026-09-22). It must
not be near 5 × the per-entry figure (~300 GB), and the text must not say `held resident together`.
N at 12 entries must stay bounded by the base + slope fit. On 2026-09-22 it was flat at ~61.6 GB,
nowhere near 12 × 12 GB. It is a **finding** if either N is several times the measured single-run
peak, if the old wording comes back, or if `valid: false` (warn became refuse). If `acorn-wars`
history is gone, or no longer spans two list lengths, the case can't run. Report it as skipped, not
failed.
metrics: `projected_mb_5` (N from call 1).
cleanup: none (validation only); `use_workspace` back to this suite's workspace.
source: tester, verified in #348, model `claude-opus-5-5` via provider `anthropic`, on 2026-09-22
against `lem` `develop @ e5bfb9e`.

### M-F030 — releasing a pipeline mid-job returns its host memory, not only at job end
Uses the same run as M-F027: `templates/minimax/dialogue-short` with MiniMax-H3 via ModularPipeline,
Z-Image Turbo for the two `draw_character_*` steps, two 124-frame `shots`, and
`num_inference_steps: 8`. Run this on M-F027's job; do not start a second one. `release_pipeline` frees the GPU, but
before #368 the host side (torch's pinned-host cache and glibc malloc arenas) was returned only by
`clear_memory`, and later only at job end. So `episode` (`concat_videos`) assembled the cut with
~10–15 GB of dead H3 residue still resident, and a released Z-Image left ~4 GB under the H3 load.
**Paid**: about 12–15 min of GPU.
expected (all readings are `host_memory_rss_mb` on `get_job_events` `memory` events; no
`clear_memory` call anywhere in the case):
- Take the `memory` event at `shot@<first>` start (phase `loading`, before H3 loads) as the
  baseline B. That event comes right after `draw_character_b`'s `pipeline_released`, so B is
  already post-Z-Image-release, and it should be a few GB at most (1,906 MB on 2026-09-23).
- The `memory` event right after `pipeline_released` for the **last** `shot@` member is within
  ~2 GB of B (+210 MB on 2026-09-23). The `memory` events during `episode` (phase `task`
  `concat_videos`, then `saving`) stay at that level.
- Idle `get_memory` after the job (`live: true`, `run_count` ≥ 1) is also within ~2 GB of B.
- The second member's generating-start and decode-start readings are not materially above the
  first member's (no per-member accumulation).
It is a **finding** if RSS after the last release, or during `episode`, sits ≥ 5 GB above B (the
#368 residue coming back, 16.8 GB on the unfixed server). It is also a finding if the drop only
appears after `workflow_end`, or if idle RSS after the job stays high until a `clear_memory`.
metrics: `rss_after_release_delta_mb` (RSS right after the last `shot@` `pipeline_released`, minus B).
cleanup: `delete_output(job_id=<the run's job id>)` removes the run directory whole (shared with
M-F027 if run together).
source: tester, verified in #368, model `claude-opus-5-5` via provider `anthropic`, on 2026-09-23
against `lem` `develop @ 8e90e32`: job `66256e4ffbea` succeeded in 743 s. B = 1,906 MB (seq 47);
after `shot@react` release 2,116 MB (seq 114); `episode` 2,434–2,440 MB; idle after job 2,119 MB.
The implementer proposed the case in its hand-off, and it was added only after that run.

### M-F033 — each LTX-2.5 chained segment's audio spans its own frames, so sync doesn't drift per segment, and the file records one shot per segment
source: tester (`claude-opus-5-5` via `anthropic`), verified in #408
The `chain:` pipeline-processor route behind `templates/ltx2/chained-segments` fits each
segment's generated audio to that segment's frame count before trimming, joining or
spilling it. Before #408, each segment came out ~31.7 ms short (48480 samples against
25 frames), and the shortfall added up once per segment (-95 ms over 3). The job
raised no warning. Only `assess_output` saw it. It needs GPU time on LTX-2, about
20-40 s at this size. Keep it small:
`run_workflow(workflow_path="templates/ltx2/chained-segments", arguments={"width": 512,
"height": 320, "num_frames": 25, "segments": 3, "seed": 7}, acknowledged_cost=true,
wait_seconds=55)`, then `wait_for_job` until it finishes. `num_frames` must be 8n+1.
Keep the template's own `image` and `prompt`. Then call
`assess_output(name=<final video>, probe="analyze_sync_drift")`,
`get_gallery_metadata(<final video>)` and `get_output_frames(name=<final video>, seams=true)`
with no `boundaries`.
expected:
- `succeeded`, no `warnings`. Each manifest `shots` entry's `num_samples` equals
  `num_frames` × 48000 / 24: 25 → 50000 and 23 → 46000 (twice).
- `analyze_sync_drift`: every shot's `end_offset_ms` is within 1 ms of 0,
  `|length_delta_ms|` < 1, and `findings` is empty (no `sync_drift`, no `sync_length`).
- `get_gallery_metadata` has `media.shots` with exactly 3 entries (one per segment), in order,
  with rising starts. Their frame counts sum to the file's `frame_count`, however much the
  chain overlaps or trims its segments.
- `get_output_frames` returns 2 seams, at the recorded shot starts 2 and 3. It is not a 400.
It is a **finding** if `shots` is missing or its count isn't 3, if the frame counts don't sum
to the file's frames, if `seams=true` still needs `boundaries`, if any segment's samples fall short of its frames, or if the offsets
grow from segment to segment.
cleanup: `delete_output(job_id=…)`.
metrics: none.

absorbs: M-F031 (merged 2026-12-24, suite review; Don's ruling)
- M-F031: tester, spec for #385 from #378's plan v2

### M-F034 — `templates/ltx2/keyframes` runs on its own default keyframe images
`templates/ltx2/keyframes` builds two `LTX2VideoCondition(frames=...)` via `from_arguments`. `frames`
is image-or-video, so key-based media auto-loading never applies to it. Before #431 the template's
`first_image`/`last_image` defaults were bare `{"location": ...}` dicts. They reached diffusers
unloaded, so every run failed with `Unsupported \`frames\` type for condition 0: <class 'dict'>`,
while validate reported the plan clean. The fix made the variables plain strings and wrapped each
condition's `frames` as `{"media_type": "image", "location": "variable:..."}`.
**Paid**: about 100 s of GPU cold (LTX-2.5 load), ~10 s warm.
expected:
- `validate_workflow(name="templates/ltx2/keyframes", arguments={"num_frames": 9})` → `valid: true`.
- `run_workflow(workflow_path="templates/ltx2/keyframes", arguments={"num_frames": 9},
  acknowledged_cost=<bound plan>, wait_seconds=55)`, then `wait_for_job` if still running →
  `status: succeeded`, no `error`, and the manifest has one `keyframes_to_video` step with one
  `final/*.mp4`.
It is a **finding** if the run fails with an `Unsupported \`frames\` type` error or any other error
before the mp4 is written.
cleanup: `delete_output(job_id=<the run's job id>)` removes the run directory whole.
source: tester, verified in #431, model `claude-opus-5-5` via provider `anthropic`, on 2026-09-25
against `lem` `develop @ 5f2a766`: job `6e21948f98d7` succeeded cold in ~96 s. The implementer proposed
the case for smoke. It lives here because it loads LTX-2.5.
metrics: none.

### M-F035 — `LTX2InContextPipeline` refuses an unknown component name at validate time, and the IC-LoRA templates carry none
Before #442, `restore-decompression`, `restore-deblur` and `reference-sheet` configured a `duration_head`
component that `LTX2InContextPipeline` (LTX-2.5 IC-LoRA) does not register. Each validated clean and then
died about 2 minutes into `loading` with `LTX2InContextPipeline has no component 'duration_head'`. The fix
removed the entry and made validate check `configuration.components` names against the pipeline class.
**Free**: validate only.
expected:
- `validate_workflow(workflow={"id": "m-f035-probe", "steps": [{"name": "restored", "pipeline":
  {"configuration": {"component_type": "LTX2InContextPipeline", "components": {"vae": {"device": "cuda"},
  "duration_head": {"device": "cuda"}}}, "from_pretrained_arguments": {"model_name":
  "Lightricks/LTX-2.5-Diffusers", "torch_dtype": "torch.bfloat16"}, "arguments": {"prompt": "a cat",
  "num_frames": 9}}, "result": {"content_type": "video/mp4"}}]})` → `valid: false`, with exactly one error at
  `steps[0].pipeline.configuration.components.duration_head` naming `LTX2InContextPipeline` and
  `duration_head`. `vae` is not flagged.
- `validate_workflow(name=...)` with default arguments, for each of `templates/ltx2/restore-decompression`,
  `templates/ltx2/restore-deblur` and `templates/ltx2/reference-sheet`: no error under
  `steps[*].pipeline.configuration.components`. An error about a default `asset:` input missing from the
  workspace is not a finding.
It is a **finding** if the probe validates clean, or if any of the three templates reports a component error.
cleanup: none (nothing is queued or written).
source: tester, verified in #442, model `claude-opus-5-5` via provider `anthropic`, on 2026-09-25 against
`lem` `develop @ f66edcd`. The implementer proposed the template half. The probe half covers the new
validate rule.
metrics: none.

### M-F036 — `templates/ltx2/reference-sheet` runs on its own default sheet and renders a picture, not blocky mush
Before #444, `loop_frames` handed `LTX2ReferenceCondition.frames` a uint8 `[0,255]` array. Diffusers
normalizes that as `2*x-1` without a `/255`, so the LTX-2.5 Ingredients IC-LoRA encoded garbage. Every run
"succeeded" with `warnings: []`, but each frame was ~32 px blocks of dark blue and orange. The template's
default `asset:reference_sheet.png` also did not exist, so it could not run stock. The fix scales
`loop_frames` to float `[0,1]` and ships a stock sheet as `asset:reference_sheet.jpg` in `common/assets`.
**Paid**: about 2.5 min of GPU (LTX-2.5 + Ingredients IC-LoRA load).
expected:
- `validate_workflow(name="templates/ltx2/reference-sheet", arguments={"seed": 72})` → `valid: true`, with
  no asset-not-found error.
- `run_workflow(workflow_path="templates/ltx2/reference-sheet", arguments={"seed": 72},
  acknowledged_cost=<bound plan>, wait_seconds=55)`, then `wait_for_job` until finished → `status:
  succeeded`, and one `final/*.mp4` from the `shot` step.
- `get_output_frames(name=<that mp4>, at=[0.5, 2.5, 4.5])` → each frame is a recognisable scene: a
  woman at a workshop bench, matching the stock sheet's woman / pocket-watch / workshop panels.
It is a **finding** if validate can't resolve the default sheet, or if the frames are blocky, abstract
colour fields with no recognisable figure or setting, whatever `status` and `warnings` say.
cleanup: `delete_output(job_id=<the run's job id>)` removes the run directory whole.
source: tester, verified in #444, model `claude-opus-5-5` via provider `anthropic`, on 2026-09-25 against
`lem` `develop @ 3a28146`: job `432477f376e6` succeeded in ~2.4 min with coherent frames.
metrics: none.

### M-F037 — `templates/ltx2/extend-clip` extends an existing clip passed as `clip`, with `opening` elided
Before #446, extend-clip always generated its opening, and no variable took an input clip. The first
fix added `clip` (default `previous_result:opening`), and supplying it elided `opening`. The run then
died at once with `Cannot reuse component 'transformer' - no earlier step shared it`, because
`extended` reused components from the step that had just been elided. The second fix made `extended`
load its own components. Model: LTX-2.5 (`Lightricks/LTX-2.5-Diffusers`, SDNQ transformer/text encoder).
**Paid**: one LTX-2.5 load plus 8 denoise steps for 241 frames at 960×544. On MPS this took ~9 min.
The clip is `asset:qa-cast/ep63-shot-ltx-priya.mp4` (121 f, 960×544, 24 fps, from
`templates/ltx2/image-to-video`). If the workspace can't reach it, that is a setup gap, not a finding. Any
121-frame 960×544 LTX-2.5 clip the workspace can reference may stand in.
expected:
- `validate_workflow(name="templates/ltx2/extend-clip")` with no arguments → `valid: true`, `plan.steps: 3`,
  `plan.elided_steps: []` (the generate-then-extend default is unchanged).
- `validate_workflow(name="templates/ltx2/extend-clip", arguments={"clip": "asset:qa-cast/ep63-shot-ltx-priya.mp4",
  "width": 960, "height": 544, "clip_frames": 121, "num_frames": 241, "prompt": "A woman stands in an office, calm.",
  "continuation_prompt": "She folds her arms and looks at the camera."})` → `valid: true`, `plan.steps: 2`, and
  `plan.elided_steps` holds one entry with `step: "opening"` and `overridden_by: "clip"`.
- `run_workflow` with the same arguments, `acknowledged_cost=<bound plan>`, `wait_seconds=55`, then
  `wait_for_job` until finished → `status: succeeded`, no `error`. The only warning is that `opening` did not
  run. The manifest has one `extended` `final/*.mp4`.
- `get_output_frames(name=<that mp4>, at=["frame:120", "frame:121", "frame:240"])` → `frame_count: 241`.
  Frames 120 and 121 show the same subject and framing, with no jump where the source clip ends.
It is a **finding** if the clip-supplied run fails, especially with a `Cannot reuse component` error, if
`opening` is not elided, or if the default plan loses its `opening` step.
cleanup: `delete_output(job_id=<the run's job id>)` removes the run directory whole.
source: tester, verified in #446, model `claude-opus-5-5` via provider `anthropic`, on 2026-09-26 against the
local server (mps on Mac-mini.lan) `develop @ eb482ba`: job `880d989470b3` succeeded in ~8.9 min, 241 frames,
seamless at 120→121. The implementer proposed the case for smoke. It lives here because it loads LTX-2.5.
metrics: none.

### M-F038 — a null `lora_model_name` turns an H3 template's turbo LoRA off, and validate says so
Before #469, nulling the `lora_*` variables of a MiniMax H3 template (`MiniMaxAI/MiniMax-H3`, turbo LoRA
`lightx2v/Minimax-h3-Turbo`) validated clean. The job then loaded H3 for minutes and died in `load_loras`
with `float() argument must be ... not 'NoneType'`. The fix treats a null `model_name` as the off switch: the
entry is skipped, and a null scale or adapter name on a LoRA that does load falls back to its default.
**Free**: validate only (the paid half, a 28-step no-LoRA run, was confirmed once in #469).
expected:
- `validate_workflow(name="templates/minimax/video-with-audio", arguments={"lora_model_name": null})` →
  `valid: true`, with exactly one warning, which starts `arguments.lora_model_name:` and says the lora is not
  loaded. `plan.downloads_required` does not list `lightx2v/Minimax-h3-Turbo`.
- The same call with all five of `lora_model_name`, `lora_weight_name`, `lora_adapter_name`, `lora_scale`,
  `lora_alpha` set to null → `valid: true`, with the same single warning and no error.
- The same call with no arguments → `valid: true`, `warnings: []`.
It is a **finding** if a nulled call returns an error or no warning, or if the default call warns.
cleanup: none (nothing is queued or written).
source: tester, verified in #469, model `claude-opus-5-5` via provider `anthropic`, on 2026-09-26 against
`lem` `develop @ 3e8bf8d`. Job `6e865a125fe1` (all nulls, 28 steps) succeeded in ~9.9 min with a
`lora_disabled` warning and no `LoRA:` phase. The defaults job `e3d9dd9d3d21` loaded the LoRA with no warning.
metrics: none.

### M-F039 — `upscale_h3_latents` and `decode_h3_latents` are listed and documented, and the documented workflow validates
source: tester, spec for #499 from #471's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 (`LBH-123-AI/Minimax_h3_latent_Upscaler` for the upscaler).
Stage 1 of #471 adds two tasks and ships an inline workflow that composes them (in a
WORKFLOW_GUIDE paragraph or a task docstring). This case is free: discovery and validation only.
Steps:
1. `list_tasks`. Then `get_task("upscale_h3_latents")` and `get_task("decode_h3_latents")`.
2. Find the documented workflow: `list_guides`, then `get_guide` on the section naming
   `upscale_h3_latents`. If no guide section names it, use the task description from step 1.
3. `validate_workflow` the documented workflow's JSON exactly as printed. Put it in workspace
   `regression-model-specific`, with no edits except any `num_frames` the docs say to set.
expected:
- `list_tasks` lists both tasks.
- `upscale_h3_latents` documents these arguments:
  - `latents`;
  - `width` and `height`, described as target pixels and multiples of 16;
  - optional `model_name` and `weight_name`.

  Its description or default names `LBH-123-AI/Minimax_h3_latent_Upscaler`.
- `decode_h3_latents` documents `latents` and an optional `model_name`.
- The documented workflow has these steps, in order:
  - an H3 base step with `latents` in its `output` list;
  - an `upscale_h3_latents` step at 1344×768;
  - a `decode_h3_latents` step;
  - a `pair_audio` step taking `sample_rate` from `previous_result:<base>.sampling_rate`, with
    `fit: "video"`.
- It validates `valid: true` with no errors. `plan.estimate` is present.
It is a **finding** if either task is missing from `list_tasks`, or an argument the plan
names is missing from its schema. It is also a finding if the documented workflow can't be
found through `list_guides`/`get_guide` or `get_task`, or doesn't validate as printed.
cleanup: none (nothing is queued or written).
metrics: none.

### M-F040 — `upscale_h3_latents` refuses a bad target or non-latent input by naming the argument; boundary scales are accepted
source: tester, spec for #499 from #471's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 + `upscale_h3_latents`.
The plan's refusals are these:
- an input that isn't a 5-D, 24-channel latent;
- a target that isn't a multiple of 16;
- a per-axis scale outside 1.0–4.0;
- a target over the canvas cap (768×1344 in this plan; 1920×1088 or 1088×1920 since #1048).

Each must come back as an error naming the argument, not as a raw tensor-shape error or an OOM
from deep in the model. The base is 960×544 (a 60×34 latent grid).
Setup: in workspace `regression-model-specific`, `save_workflow` a case workflow
`m-f040-h3-upscale`. Start from the documented workflow (M-F039), then make these edits:
- `num_frames` = the smallest 17n+5 value the base's `variable_constraints` allow;
- the `up` step's `width`/`height` become `variable:width` / `variable:height`, defaulting to
  1344 / 768;
- the `up` step's `latents` becomes `variable:latents`, defaulting to
  `previous_result:base.latents`. Probe (f) overrides it.

Probes. Validate each with `validate_workflow(name=..., arguments={...})`. Run it only when
validation passes it:
- (a) `width: 0`;
- (b) `width: -16`;
- (c) `width: 1350`, which isn't a multiple of 16;
- (d) `width: 4000`, which is over 4× and over the cap;
- (e) `width: 944, height: 544`, which is a downscale (scale 0.98 < 1.0);
- (f) `latents` = an image: any still image asset from the Fixtures of
  `regression-suite-complete.md` (`asset:qa-cast/...`). If a variable can't carry a reference
  there, edit the `up` step's `latents` in an inline copy instead;
- (g) `width: 1952, height: 1088`, which is inside 4× but over the 1920×1088 cap.

Accepted boundaries, which must run to success:
- (h) `width: 960, height: 544`, scale 1.0 on both axes;
- (i) `width: 960, height: 768`, one axis at 1.0 and the other at about 1.41.

Before (h) and (i), `validate_workflow` must show the base step in `plan.cached_steps` when an
earlier run of this saved workflow already produced it. Only the `up` arguments changed, so the
plan's step cache should serve `base`. Run with
`run_workflow(..., acknowledged_cost=true, wait_seconds=55)`.
expected:
- (a) and (b) are `valid: false` at validate. `task_domains` require >0.
- Each of (c)–(g) is refused, at validate or when the `up` step runs. The error names the
  argument (`width`, `height` or `latents`) and says why: a multiple of 16, a scale range or
  the canvas cap, or not a 5-D 24-channel latent. A refusal at run time must fail the job
  before `decode`, with that message in `get_job`'s error.
- (h) and (i) succeed. The mp4 is 960×544 for (h) and 960×768 for (i), with the base's frame
  count.
- The second and later runs show `base` in `plan.cached_steps` and don't re-run it. Check
  `get_job_events`: there are no base denoise events.
It is a **finding** if:
- any of (c)–(g) queues and fails with a raw shape error, a CUDA OOM or a message that
  doesn't name the argument;
- any of (c)–(g) succeeds;
- (h) or (i) is refused;
- a re-run with only `up`'s arguments changed re-denoises `base`.
cleanup: `delete_output(job_id=...)` for every job; `delete_workflow("m-f040-h3-upscale")`.
metrics: none.
amended: 2026-11-26, suite review: probe (g) moves to 1952×1088: #1048 (verified) raised the cap to 1920×1088, so the old (g) is now a legal target (M-F175)

### M-F041 — the documented base → upscale → decode → pair_audio workflow renders 1344×768 with the base's frames, colour and audio
source: tester, spec for #499 from #471's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 t2va at 960×544 + `upscale_h3_latents` +
`decode_h3_latents` + `pair_audio`.
This is the stage's positive run. It checks two things:
- the upscale is real: 1344×768, not 960×544 resized;
- decode normalization is right. A wrong one shows up as a colour cast or a washed-out
  picture.

Steps:
1. In workspace `regression-model-specific`, `save_workflow` the documented workflow (M-F039)
   as `m-f041-h3-upscale`, with `num_frames` 124.
2. Add a second output from the base: a saved mp4 of the base's own `videos`, with its
   audio. This is the reference.
3. Add a step `ident` that runs `decode_h3_latents` on `previous_result:base.latents`
   directly, without the upscale.
4. `run_workflow(name="m-f041-h3-upscale", acknowledged_cost=true, wait_seconds=55)`, then
   `wait_for_job` until it is done.
5. Look at both videos with `get_output_frames` at the same 3–4 moments (start, 1/3, 2/3,
   end). Look at `ident`'s output too. Compare the audio with `get_output_audio`.
6. Note decode peak VRAM from `get_job_events` (the `decode` step's memory reading), or from
   `get_memory` right after the job if events don't carry one.
expected:
- The job succeeds.
- The upscaled mp4 is 1344×768, has a `frame_count` equal to the base mp4's (124 at 24 fps),
  and has 32000 Hz audio.
- Its audio duration matches the base's to within one video frame, and it sounds the same:
  the same speech or sound, at the same level.
- Its frames show the base's content, sharper or equal. Colours match the base's, with no
  cast. Contrast and black level match, and nothing is washed out.
- `ident` gives a 960×544 video whose frames match the base's own decode.
It is a **finding** if:
- the dimensions or frame count differ;
- the audio is missing, silent, or shifted by more than one frame;
- either decode shows a colour cast, a washed-out or grey picture, or noise;
- `ident` differs visibly from the base's decode, which means denormalization is wrong
  regardless of the upscaler.
cleanup: `delete_output(job_id=...)`; `delete_workflow("m-f041-h3-upscale")`.
metrics: `latency_s` (the whole job, from `get_job`), `upscale_s` and `decode_s` (per-step
durations from `get_job_events`), `decode_peak_vram_gb`. Record them in
`regression-perf/M-F041.jsonl` with condition `124f-960x544-to-1344x768`. The first run seeds
the file. Flag a reading more than 50% over the median.

### M-F043 — the Ref2VA VRAM ceiling adds a per-reference term: every non-null reference costs, of any kind, and a null one doesn't
source: tester, spec for #501 from #479's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 Ref2VA (`ModularPipeline`, `MiniMaxAI/MiniMax-H3`, `workflow: "ref2va"`)
via `templates/minimax/reference-to-video`, against its RTX 3090 24 GB `cost` entry.
Before #479 the template's ceiling (`base_gb` + `bytes_per_voxel` over width × height ×
num_frames) ignored references, so a shot that OOMs with three references validated clean. Plan v1
recalibrates it to `base_gb` 16.0, `bytes_per_voxel` 28.71 and a new `gb_per_reference` 1.0, and
counts each non-null `from_file`/`from_previous_result` reference as 1.0 GB, whatever its kind.
At 1344x768, after #1586 lowered `base_gb` to 15.7, its projections are:

| shot | projected | verdict |
|---|---|---|
| 209 frames × 2 refs | ~23.47 GB | valid |
| 175 × 3 | ~23.53 GB | valid |
| 209 × 3 | ~24.47 GB | refused |
| 260 × 1 | ~23.88 GB | refused |

The margins are ~0.2 GB, so this case pins the verdicts at those four points. A recalibration that
flips one is a finding, even if the new numbers are defensible, because the four points are the
measured OOM/pass evidence the plan fitted to. The exact GB may move by a few hundredths.

The template's `references` list is not a variable: it holds one image reference
(`from_file: variable:subject`) and one audio reference (`from_file: variable:voice`). A third
reference needs an inline copy. Free: validate calls only.
Setup: `get_workflow("templates/minimax/reference-to-video")`. Take its definition as
**R3**: the same JSON with a third entry appended to the step's `arguments.references`:
`{"reference_type": "diffusers.modular_pipelines.minimax_h3.MiniMaxH3ImageReference", "from_file": "variable:subject"}`.
Leave R3's `vram_estimate` and `cost` exactly as the template has them.
Steps (all `validate_workflow`, workspace `regression-model-specific`):
1. `name="templates/minimax/reference-to-video"`, `arguments={"width": 1344, "height": 768, "num_frames": 209}`
   (2 refs).
2. `workflow=R3`, the same arguments (3 refs).
3. `workflow=R3`, `arguments={"width": 1344, "height": 768, "num_frames": 175}`.
4. `name="templates/minimax/reference-to-video"`, `arguments={"width": 1344, "height": 768, "num_frames": 260, "voice": null}`
   (1 ref, the image).
5. The same as step 4 but `{"subject": null}` in place of `"voice": null`, with `voice` left at
   its default (1 ref, the audio).
6. `name="templates/minimax/reference-to-video"`, `arguments={"width": 1344, "height": 768, "num_frames": 260}`
   (2 refs).
7. `get_workflow("templates/minimax/reference-to-video")`.
expected:
- Steps 1 and 3 are `valid: true`, with no error and no warning about VRAM.
- Step 2 is `valid: false` with exactly **one** VRAM error, at path `arguments`. Its message
  names:
  - the product `1344*768*209`;
  - the reference count (3);
  - the formula, or at least the per-reference term;
  - the projected figure (`~24.47 GB`, to within 0.1);
  - `above the 24 GB declared for RTX 3090`;
  - `#479`.
- Steps 4 and 5 are each `valid: false` with the same shape of error: 1 reference, ~23.88 GB,
  except that the limit named is the 23.6 GB card capacity (#900), not the 24 GB entry. The
  two projections are **equal**, since an audio reference costs what an image reference costs.
- Step 6 is `valid: false` (2 refs, ~24.88 GB).
- Step 7: `vram_estimate` has `gb_per_reference: 1.0` and `base_gb: 15.7`, and its `reason`
  cites `#479`.
It is a **finding** if:
- any of the four table points flips verdict;
- step 2 reports more or fewer than one VRAM error, or the message omits the reference count or
  the issue;
- steps 4 and 5 project different figures (a kind weighted differently, or a null reference
  counted);
- step 6 passes, since nulling a reference must be what brings 260 frames down, not something
  else.
cleanup: none (nothing is queued or written).
metrics: none.

### M-F044 — a `for_each` Ref2VA template is checked per member after expansion, and reports one error, for the largest member
source: tester, spec for #501 from #479's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 Ref2VA via `templates/minimax/dialogue-short`, a `for_each` step `shot`
over `variable:shots`. Each entry has `name`, `num_frames`, `prompt` and `references`.
Today the template's default `shots` are:

| name | frames | refs |
|---|---|---|
| `cold_open` | 124 | 4 |
| `deflect`, `react`, `button` | 124 | 2 each |
| `tag` | 141 | 4 |

The 4-ref shots carry two portraits (`from_previous_result`) plus the two voices
(`variable:character_a_voice`/`character_b_voice`), which default to null.

Before #479 the ceiling was checked against the unexpanded definition, so it never saw a member.
Plan v1 moves the check after expansion. Each member is checked with its own frames and its own
non-null reference count. Only one error is reported, for the largest member. Its path is
`arguments.shots[i]` when the caller supplied `shots`, else `variables.shots[i]`. Its message
names `shot@<name>`, the frames, the size, the reference count and the formula.

Free: validate calls only. The GB figures below are at the #1586 calibration: base 15.7,
28.71 bytes per voxel, 1.0 GB per reference.
Setup:
1. `get_workflow("templates/minimax/dialogue-short", variables_only=true)`, and take its `shots`
   array as **S**.
2. Take the template's `voice` default URL from `get_workflow("templates/minimax/reference-to-video", variables_only=true)`
   as **V**.
3. Build:
   - **S1**: S with `cold_open.num_frames` set to 209. The rest are unchanged.
   - **S2**: S1 with `tag.num_frames` also set to 226, which is on the 17n+5 grid.
Steps (all `validate_workflow`, `name="templates/minimax/dialogue-short"`, workspace
`regression-model-specific`; every call also passes `"width": 1344, "height": 768`):
1. Arguments `{"shots": S1, "character_a_voice": V}`. `cold_open` then has 3 non-null refs at 209
   frames (~24.47 GB). `tag` has 3 at 141 frames (~22.59). The others are 124 frames with 2 or
   fewer refs.
2. Arguments `{"shots": S1}`, with voices at their null defaults. `cold_open` then has 2 refs at
   209 frames (~23.47).
3. Arguments `{"shots": S2, "character_a_voice": V}`. `cold_open` is ~24.47 and `tag` is 3 refs
   at 226 frames (~24.94).
4. The same shape at the template's own defaults, with only the size overridden:
   `{"character_a_voice": V, "character_b_voice": V}`.
5. An inline copy of the whole template (`get_workflow` definition) whose `shots` variable
   default is S1. Validate it as `workflow=<copy>` with `{"character_a_voice": V}`, and with no
   `shots` argument.
expected:
- Step 1 is `valid: false` with exactly **one** VRAM error, at path `arguments.shots[0]`. Its
  message names:
  - `shot@cold_open`;
  - 209 frames and 1344x768 (or the product `1344*768*209`);
  - 3 references;
  - ~24.47 GB and the RTX 3090 ceiling (23.6 GB card capacity, or the 24 GB entry);
  - `#479`.
- Step 2 is `valid: true`, so nulling one reference in the heavy shot clears it.
- Step 3 is `valid: false` with exactly one VRAM error, at `arguments.shots[4]`, naming
  `shot@tag` and 226 frames. That is the largest member, even though `cold_open` is also over.
- Step 4 is `valid: true`: `tag` at 141 frames with 4 references projects ~23.59 GB, under the
  23.6 GB card capacity (#900, #1586).
- Step 5 is `valid: false` with the one error at **`variables.shots[0]`**, naming `shot@cold_open`.
It is a **finding** if:
- any over-ceiling member validates clean;
- more than one VRAM error is reported for one workflow;
- the error names a member other than the largest;
- the path is not the `arguments.`/`variables.` form the caller's input dictates;
- a null voice is counted, which step 2 refuses;
- the message lacks the member name or reference count.
cleanup: none (nothing is queued or written).
metrics: none.

### M-F045 — the ceiling reads a step's own substituted arguments before the workflow's variables
source: tester, spec for #501 from #479's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 Ref2VA, via an inline copy of `templates/minimax/reference-to-video`.
Plan v1 reads `voxel_variables` (width, height, num_frames) from each step's substituted
`arguments` first, and falls back to the workflow's variables. So a step that hard-codes
its frame count is judged by that count, not by the variable, which may no longer feed it.
Free: validate calls only.
Setup: `get_workflow("templates/minimax/reference-to-video")`. Build two inline copies with
`vram_estimate` and `cost` untouched:
- **L260**: the step's `arguments.num_frames` (today `variable:num_frames`) replaced by the literal
  `260`.
- **L124**: the same with the literal `124`.
Steps (`validate_workflow`, workspace `regression-model-specific`):
1. `workflow=L260`, `arguments={"width": 1344, "height": 768, "voice": null}`. The variable
   `num_frames` stays at its default, 124.
2. `workflow=L124`, `arguments={"width": 1344, "height": 768, "num_frames": 260, "voice": null}`.
expected:
- Step 1 is `valid: false` with one VRAM error whose message names 260 frames (the product
  `1344*768*260`), 1 reference and ~23.88 GB.
- Step 2 is `valid: true` with no VRAM error. The step runs at 124 frames, whatever the unused
  variable says.
It is a **finding** if step 1 passes, since that means the variable was read and the literal
ignored. It is also a finding if step 2 is refused, which is the same mistake the other way. An
error path of `arguments` or one naming the step both meet step 1. What matters is the number
judged.
cleanup: none.
metrics: none.

### M-F046 — `run_workflow` refuses a Ref2VA shot over its ceiling before a job exists, `for_each` members included
source: tester, spec for #501 from #479's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 Ref2VA via `templates/minimax/reference-to-video` and
`templates/minimax/dialogue-short`.
Plan v1 moves the run-time backstop after expansion too, so the refusal validate gives is also
what `run_workflow` gives, before anything queues. M-F024 pins the LTX form of that refusal.
Free if the refusal holds. If a step queues instead, that is the finding: cancel it at once.
Steps (workspace `regression-model-specific`):
1. `list_jobs` and note the newest job id.
2. `run_workflow(name="templates/minimax/reference-to-video", arguments={"width": 1344, "height": 768, "num_frames": 260, "voice": null}, acknowledged_cost=true)`.
3. `run_workflow(name="templates/minimax/dialogue-short", arguments=<step 1 of M-F044: S1 + character_a_voice V, 1344x768>, acknowledged_cost=true)`.
4. `list_jobs` again.
expected:
- Steps 2 and 3 each return a refusal:
  - refused at submit (#676): a tool error, no job created;
  - an error carrying the same ceiling message `validate_workflow` gives for the same input
    (M-F043 step 4, M-F044 step 1), including `shot@cold_open` for step 3.
- Step 4 shows no new queued or running job, and nothing loaded a model.
It is a **finding** if either call queues a job. It is also one if the refusal comes only after
the job starts (a loading phase, a job id with events), or if its message differs from
validate's.
cleanup: if a job was created, `cancel_job` it at once, then `delete_output(job_id=...)`.
Otherwise none.
metrics: none.

### M-F048 — `vram_estimate.gb_per_reference` is an optional non-negative number in the schema, and omitting it means no per-reference term
source: tester, spec for #501 from #479's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 Ref2VA, using R3 from M-F043: the inline reference-to-video copy with
three references.
Plan v1 adds `gb_per_reference` as an optional schema field, a number ≥ 0. The edges are the
field's absence, zero, and a negative value. Free: schema and validate calls only.
Steps:
1. `get_schema` (the section covering a workflow's `vram_estimate`).
2. `validate_workflow(workflow=R3 with vram_estimate.gb_per_reference: -1, arguments={"width": 1344, "height": 768, "num_frames": 209})`.
3. The same with `gb_per_reference: 0`.
4. The same with the `gb_per_reference` key removed.
5. The same with `gb_per_reference: "1.0"` (a string).
expected:
- Step 1 lists `gb_per_reference` under `vram_estimate`: optional, numeric, minimum 0.
- Step 2 is `valid: false` with a schema error at a path ending `vram_estimate.gb_per_reference`.
- Steps 3 and 4 are `valid: true` with no VRAM error: 16.0 + ~5.8 GB is ~21.8 GB, under 24.
- Step 5 is `valid: false` with a type error at the same path.
It is a **finding** if:
- a negative value or a string is accepted;
- an absent or zero term still adds per-reference GB (step 3 or 4 refused);
- the schema doesn't document the field.
cleanup: none.
metrics: none.

### M-F049 — a copied Ref2VA workflow with no ceiling of its own inherits the catalog's, as a warning naming the source template
source: tester, spec for #502 from #479's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 Ref2VA, via an inline copy of `templates/minimax/reference-to-video`
with no `vram_estimate` and no `cost`.
This is how #478's author worked: copy a template, drop its cost block, and validate clean
into an OOM. Plan v1 indexes the catalog by pipeline identity: pipeline type, plus
`from_pretrained_arguments.model_name`, plus `.workflow`. A workflow with no `vram_estimate`
whose step matches an identity gets a **warning**, never an error. The warning (e.g.
`vram_projection_inherited`) names the source template, gives the projection, and says the
config may differ.

Free: validate calls only.
Setup: build **N3** from R3 (M-F043: the inline copy with 3 references) by deleting its
top-level `vram_estimate` and `cost`.
Steps (`validate_workflow(workflow=N3, ...)`, workspace `regression-model-specific`):
1. `arguments={"width": 1344, "height": 768, "num_frames": 209}` (3 refs, ~24.5 GB).
2. `arguments={"width": 1344, "height": 768, "num_frames": 175}` (~23.5 GB).
3. `arguments={"num_frames": 124}` (960x544, the template's size).
4. `arguments={"width": 1344, "height": 768, "num_frames": 260, "voice": null}` (2 refs, ~24.9).
expected:
- Step 1 is **`valid: true`** with exactly one inherited-ceiling warning. It names:
  - a Ref2VA template that loads the same pipeline (today `templates/minimax/composable-references`,
    by #502's fewest-steps-then-name rule), never a T2VA or FL2VA one;
  - the projected GB (~24.5 at the #1586 calibration), the 24 GB it is over, and the reference count;
  - that the copy's config may differ from the template's.

  Any other warning, such as no seed, stays as it is today.
- Steps 2 and 3 carry no inherited-ceiling warning.
- Step 4 carries the warning at ~24.9 GB.
It is a **finding** if:
- step 1 is refused, since an inherited ceiling must never be an error;
- step 1 has no warning, or its warning doesn't name the source template;
- an under-ceiling point warns;
- the warning ignores references (step 1 silent while step 4 warns).
cleanup: none.
metrics: none.

### M-F050 — the inherited-ceiling warning on a `for_each` Ref2VA workflow names the heavy member
source: tester, spec for #502 from #479's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 Ref2VA, via an inline copy of `templates/minimax/dialogue-short` with
no `vram_estimate` and no `cost`. It is shaped like the #478 repro: a `for_each` over
`variable:shots` with `"references": "item:references"`.
Plan v1's warning follows stage A's expansion: each member is judged, and the warning names the
member.

Free: validate calls only.
Setup: `get_workflow("templates/minimax/dialogue-short")`. Build **ND** by deleting the top-level
`vram_estimate` and `cost`. S1 and V are as in M-F044.
Steps (`validate_workflow(workflow=ND, ...)`):
1. `arguments={"width": 1344, "height": 768, "shots": S1, "character_a_voice": V}`.
2. `arguments={"width": 1344, "height": 768, "shots": S1}`, with the voices null.
expected:
- Step 1 is `valid: true` with exactly one inherited-ceiling warning:
  - it names `shot@cold_open` (or sits at path `arguments.shots[0]`), and 209 frames, 3
    references and ~24.47 GB;
  - it names a catalog template with the ref2va identity as its source. The plan names
    `reference-to-video` for the single-shot copy. Any `templates/minimax/*` Ref2VA template
    meets this, as long as its ceiling is the one the figure was computed from.
- Step 2 carries no inherited-ceiling warning.
It is a **finding** if step 1 is refused, carries no warning, warns without naming the member,
or warns more than once. It is also one if step 2 warns.
cleanup: none.
metrics: none.

### M-F051 — an inherited ceiling comes only from the same pipeline identity: T2VA copies get T2VA's, other models get none
source: tester, spec for #502 from #479's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 T2VA (`workflow: "t2va"`) and Ref2VA, via inline copies.
Plan v1 keys the index on pipeline type + `model_name` + `workflow`. So a T2VA workflow never
borrows the Ref2VA ceiling or its per-reference term, and an identity no template shares gets
nothing. Free: validate calls only.
Setup:
- **NT**: `get_workflow("templates/minimax/video-with-audio-768p")` with its top-level
  `vram_estimate` and `cost` deleted.
- **NM**: N3 (M-F049) with the step's `from_pretrained_arguments.model_name` changed to
  `"example-org/not-a-catalog-model"`.
Steps:
1. `validate_workflow(workflow=NT, arguments={"num_frames": 345})`. M-F026's template refuses
   this at its own ceiling.
2. `validate_workflow(workflow=NT)` with no arguments.
3. `validate_workflow(workflow=NM, arguments={"width": 1344, "height": 768, "num_frames": 209})`.
expected:
- Step 1 is `valid: true` with one inherited-ceiling warning. It names a T2VA template (today
  `templates/minimax/add-sound`, by #502's fewest-steps-then-name rule), **never** a Ref2VA one
  such as `reference-to-video`, and its figure counts no references.
- Step 2 has no inherited-ceiling warning.
- Step 3 has no inherited-ceiling warning. Any error or warning about the unknown model itself is
  outside this case.
It is a **finding** if a T2VA copy's warning names a Ref2VA template or counts references. It is
also one if NM inherits any ceiling, or if step 1 is refused or silent.
cleanup: none.
metrics: none.

### M-F052 — a workflow's own `vram_estimate` wins over the inherited one, stricter or looser
source: tester, spec for #502 from #479's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 Ref2VA, via inline copies of `templates/minimax/reference-to-video`.
Plan v1: an inherited ceiling applies only where the workflow declares none. A declared one is
judged as in stage A (an error), and brings no inherited warning alongside it. Free: validate
calls only.
Setup:
- R3, as in M-F043: its own `vram_estimate` and `cost` are the template's.
- **RL**: R3 with `vram_estimate.base_gb` set to `1.0`, so its own ceiling is far looser than the
  catalog's.
Steps (`arguments={"width": 1344, "height": 768, "num_frames": 209}` for both):
1. `validate_workflow(workflow=R3, ...)`.
2. `validate_workflow(workflow=RL, ...)`.
expected:
- Step 1 is `valid: false` with the one stage A VRAM error (M-F043 step 2), and **no**
  inherited-ceiling warning.
- Step 2 is `valid: true` with **no** inherited-ceiling warning. The workflow's own looser
  estimate is what counts.
It is a **finding** if either step carries an inherited warning, or if step 2 is refused (the
catalog ceiling applied over a declared one).
cleanup: none.
metrics: none.

### M-F053 — an inherited-ceiling warning never blocks `run_workflow`
source: tester, spec for #502 from #479's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 Ref2VA, N3 from M-F049.
Plan v1 has no run-time backstop for inherited ceilings. The warning informs, and the run queues.
**Paid, briefly:** the job is queued and cancelled at once, so a model load may start. Run it
only in a full regression pass.
Steps (workspace `regression-model-specific`):
1. `run_workflow(workflow=N3, arguments={"width": 1344, "height": 768, "num_frames": 209}, acknowledged_cost=true)`,
   with no `wait_seconds`.
2. `cancel_job(job_id=<step 1's>)` immediately.
expected:
- Step 1 returns a queued (or running) job with a job id and a `run_id`, not a refusal.
- Step 2 cancels it.
It is a **finding** if step 1 is refused on VRAM grounds.
cleanup: `cancel_job` if still live, then `delete_output(job_id=...)`.
metrics: none.

### M-F054 — the authoring guidance tells an agent that validate warns with an inherited ceiling
source: tester, spec for #502 from #479's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 (the feature's scope), via the server's docs.
Plan v1 extends the MCP instructions' sentence "A workflow you wrote has no measured cost: quote
the `models/` entry ...". It now says validate will warn with an inherited ceiling. The
`workflows` guide's authoring section says the same. Free: docs calls only.
Steps:
1. Read the `dw` server's MCP instructions, which a session receives at connect.
2. `get_guide("workflows", section="Authoring a workflow from an agent")`.
expected:
- Both texts state that a workflow with no `vram_estimate` of its own gets a validate
  **warning** carrying the ceiling inherited from the catalog template with the same pipeline,
  and that the config may differ.
- Neither calls it an error or a refusal.
It is a **finding** if either text is missing the point, or describes it as blocking.
cleanup: none.
metrics: none.

### M-F055 — an H3 `for_each` entry's own `references` resolve an item-level `step@entry` ref, and validate's elision of the unread member holds at run
source: tester, found while running TESTER_TASK.agent.md (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 Ref2VA, inline `for_each` workflow (ep74 shape). Paid: one job, ~26 min
(≈6 min load + two shots ≈8 min each).
Setup: workspace `regression-model-specific`. Inline workflow, `id` `m_f055`, `"seed": 55`,
variable `shots` = two entries, each with `name`, `num_frames`, `source`, `references`, `prompt`:
- `accuse`: 124 f, `source={"location":"asset:qa-cast/ep62-shot1-accuse.mp4"}`, references =
  `[{"reference_type": <MiniMaxH3ImageReference>, "from_file": "asset:qa-cast/priya-portrait.jpg"},
  {"reference_type": <image>, "from_previous_result": "still@deflect"},
  {"reference_type": <MiniMaxH3AudioReference>, "from_file": "asset:qa-cast/priya-voice.wav"}]`.
- `deflect`: 141 f, `source=…ep62-shot2-deflect.mp4`, references = `still@deflect` (image) +
  `asset:qa-cast/hal-voice.wav` (audio).
Steps: `still` — `for_each` over `shots`, task `get_last_frame(video="item:source")`, result
`image/jpeg`, `save: false`. `shot` — `for_each`, the H3 pipeline block copied from
`templates/minimax/dialogue-short` (read it with `get_workflow`; int4, turbo LoRA, 960×544),
with `prompt`/`references`/`num_frames` from `item:`, result `video/mp4` fps 24 intermediate.
`episode` — `concat_videos(videos="gather:shot", fps=24, match_levels="rms", audio_bleed_ms=0,
seam_fade_ms=30)`, final. `validate_workflow` → bind cost → `run_workflow` → wait.
expected:
- validate is `valid: true`, and its plan elides `still@accuse` (nothing reads it, it saves
  nothing) while keeping `still@deflect`.
- The job succeeds. `job.warnings` carries the `still@accuse` "did not run" warning, and the
  manifest lists `still@deflect` (no files), `shot@accuse`, `shot@deflect`, `episode`.
- The episode (`get_gallery_metadata`) is 265 f at 24 fps, 32 kHz stereo, with
  `audio_stream_seconds` equal to `duration_seconds` and `media.shots` 124 + 141 at start frame 124.
It is a **finding** if validate passes and the run fails on resolving `still@deflect` from an
entry's `references`, if `still@deflect` is elided too, or if the frame counts drift.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")`.
metrics: `latency` (job `started_at`→`finished_at`, s), condition `2shot-inline`, to
`regression-perf/M-F055.jsonl`.

### M-F056 — an LTX-2.5 or MiniMax-H3 width/height not divisible by 32 is refused at validate, not after the pipeline load
Two arms, one per model family: the same rule, declared by two fixes.

**Arm LTX.** Before #505, `templates/ltx2/two-stage` with `height: 272` validated clean. The run then failed about 80 s
in, inside diffusers' own `check_inputs` ("have to be divisible by 32"). The fix declared the rule as a
variable constraint on every LTX-2.5 template that takes `width`/`height`.

**Arm H3.** Before #789, `templates/minimax/music-video` with `height: 272` validated clean. The run then loaded
MiniMax-H3 for about 100 s and failed with "`height` and `width` must be multiples of 32". The fix
declared the rule as a variable constraint (modulus 32, no snap) on every `templates/minimax/*`
template that takes `width`/`height`.

**Free**: validate and get_workflow only.
expected:
Arm LTX:
- `get_workflow("templates/ltx2/two-stage", variables_only=true)` → `constraints.width` and
  `constraints.height` each have `modulus: 32`, `remainder: 0`.
- `validate_workflow(name="templates/ltx2/two-stage", arguments={"prompt": "a lighthouse at dusk",
  "seed": 75, "width": 480, "height": 272})` → `valid: false`, with exactly one error, at
  `arguments.height`, naming the 32 rule.
- The same call with `height: 288` → `valid: true`.
- `validate_workflow(name="templates/ltx2/text-to-video", arguments={"width": 950})` → `valid: false`,
  with the error at `arguments.width`.
Arm H3:
- `get_workflow("templates/minimax/music-video", variables_only=true)` → `constraints.width` and
  `constraints.height` each have `modulus: 32`, `remainder: 0`.
- `validate_workflow(name="templates/minimax/music-video", arguments={"width": 480, "height": 272,
  "num_inference_steps": 4})` → `valid: false`, with exactly one error, at `arguments.height`, naming
  the 32 rule.
- The same call with `height: 288` → `valid: true`, no errors.
- The same call with `width: 500, height: 290` → two errors, at `arguments.width` and `arguments.height`.
  Neither value is snapped.
- `validate_workflow(name="templates/minimax/reference-to-video", arguments={"width": 960, "height": 540})`
  → `valid: false`, with the error at `arguments.height`.
It is a **finding**, in either arm, if an off-grid size validates clean, or if an on-grid size is refused.
cleanup: none (nothing is queued or written).
source: tester, verified in #505, model `claude-opus-5-5` via provider `anthropic`, on 2026-09-27 against
`lem` `develop @ 6a5cbd5`.
metrics: none.

absorbs: M-F127 (merged 2026-11-27, suite review, pass 2)
- M-F127: tester, verified in #789, model `claude-opus-5-5` via provider `anthropic`, on 2026-10-08 against mini-ai (mps) `develop @ f7b15455`.

### M-F057 — an LTX-2.5 `for_each` entry's own `image` given as a `previous_result:` string reaches the pipeline, with per-entry `num_frames`
source: tester, found while running TESTER_TASK.agent.md (claude-opus-5-5 via anthropic), ep76, job `39d59595d6fb`
Model/pipeline: LTX-2.5 `LTX2ImageToVideoPipeline`, inline `for_each` workflow. Paid: one job, ~3.5 min.
This differs from M-F055: the item-level reference is a bare `"previous_result:still@deflect"` string in an
entry field, passed whole through `item:image` as a pipeline argument, not a `from_previous_result` reference dict.
Setup: workspace `regression-model-specific`. Inline workflow, `id` `m_f057`, `"seed": 76`,
variable `shots` = two entries, each with `name`, `num_frames`, `source`, `image`, `prompt`:
- `accuse`: 97 f, `source={"location":"asset:qa-cast/ep63-shot-ltx-priya.mp4"}`,
  `image={"location":"asset:qa-cast/priya-portrait.jpg"}`, a one-line PRIYA prompt with the line quoted.
- `deflect`: 121 f, `source={"location":"asset:qa-cast/ep64-shot-ltx-hal.mp4"}`,
  `image="previous_result:still@deflect"`, a one-line HAL prompt with the line quoted.
Steps: `still` — `for_each` over `shots`, task `get_last_frame(video="item:source")`, result
`image/jpeg`, `save: false`. `shot` — `for_each`, the pipeline block copied from
`templates/ltx2/image-to-video` (read it with `get_workflow`; its `variable:` refs replaced by
`{uint4}`/`{int8}` literals), with `prompt`/`image`/`num_frames` from `item:`, `width: 960`,
`height: 544`, `frame_rate: 24.0`, result `video/mp4` fps 24 intermediate. `episode` —
`concat_videos(videos="gather:shot", fps=24, match_levels="rms", match_levels_dbfs=-24,
audio_bleed_ms=0, seam_fade_ms=30)`, final. `validate_workflow` → bind cost → `run_workflow` → wait.
expected:
- validate is `valid: true`, `warnings: []`, and its plan has `steps: 4` and elides only `still@accuse`.
- The job succeeds. `job.warnings` holds only the `still@accuse` "did not run" warning. The manifest
  lists `still@deflect` (no files), `shot@accuse`, `shot@deflect` and `episode`.
- `get_output_frames(shot@deflect, at=["frame:0"])` matches
  `get_output_frames("asset:qa-cast/ep64-shot-ltx-hal.mp4", at=["frame:120"])`, so the reference resolved to that still.
- Each shot is 960×544 at 24 fps with the entry's own frame count (97, 121). The episode is 218 f,
  48 kHz stereo, with `media.shots` 97 + 121 and the second starting at frame 97, sample 194000.
It is a **finding** if validate passes and the run fails resolving the string reference, if the
string reaches the pipeline unresolved, if `still@deflect` is elided, or if an entry's frame count drifts.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")`.
metrics: `latency` (job `started_at`→`finished_at`, s), condition `2shot-inline`, to
`regression-perf/M-F057.jsonl`.

### M-F058 — `templates/ltx2/upscale-clip` is in the catalog as a shot that reads the caller's clip, with its bucket rules and trade-offs stated
source: tester, spec for #548 from #542's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: LTX-2.5 `LTX2InContextPipeline` with `Lightricks/LTX-2.5-22b-IC-LoRA-Pixel-Spatial-Upscaler`
(`ltx-2.5-22b-ic-lora-pixel-spatial-upscaler-x2-1.0.safetensors`), via `templates/ltx2/upscale-clip`.
Free: discovery calls and a skill read only, no GPU.
expected:
- `list_workflows(shape="shot")` lists `templates/ltx2/upscale-clip`. Its traits include `needs-input-media`
  and `has-audio`, and do not include `image-conditioned` (the siblings `restore-deblur` and
  `restore-decompression` carry the same two). The compact constraints read `32*n+0` for width and
  height and `8*n+1, 9+` for `num_frames`, the form the siblings show.
- `get_workflow(name="templates/ltx2/upscale-clip", variables_only=true)` gives these defaults:
  - `source_video` `asset:clip.mp4`, `width` 960, `height` 544, `num_frames` 121, `frame_rate` 24.0, `fit`
    `letterbox`, `lora_scale` 1.0;
  - a `prompt`, a `negative_prompt` and a `seed`.
- Its `constraints` are:
  - `width` and `height`: `modulus: 32, remainder: 0`;
  - `num_frames`: `modulus: 8, remainder: 1, min_frames: 9`, with no snap.

  Each has a non-empty `reason`, matching `restore-deblur`'s text for the same variable.
- The workflow's description (from `get_workflow` without `variables_only`, or the full `list_workflows`
  entry) says four things (rewired through `fit_to_model`/`restore_to_source` by #632):
  1. the output is exactly 2× the source, at the source's own length, whatever its size;
  2. a source of a different aspect is handled by `fit`: letterbox (the default, padding cut back off),
     stretch or crop;
  3. a source shorter than `num_frames` is held on its last frame and trimmed back after, and a longer one
     is cut to its opening `num_frames` frames;
  4. that it is a re-render (generative, not a pixel-exact upscale).

  Its `cost_drivers` name `num_frames`, `width` and `height`. A description missing any of the four is a finding.
- In `get_workflow`'s full document:
  - the steps are `fit`, `upscaled`, `restore`, `with_source_audio`, in that order;
  - step `fit` is `fit_to_model(video=variable:source_video, width, height, num_frames, mode=variable:fit,
    downscale=2)`, `save: false`;
  - step `upscaled` uses `reference_downscale_factor: 2`, a reference whose frames are
    `previous_result:fit.video`, and the Pixel-Spatial-Upscaler LoRA above, and its result is
    intermediate;
  - step `restore` is `restore_to_source(video=previous_result:upscaled, fit=previous_result:fit.fit)`,
    `save: false`;
  - step `with_source_audio` is `pair_audio(video=previous_result:restore, audio=variable:source_video,
    fit="video")`, and its result is final.
- The `dw` plugin's LTX-2.5 skill names `upscale-clip` in two places: its "Repairing the user's own
  footage" guidance, and next to `generative-upscale` as the route for a clip dw didn't make.
It is a **finding** if the template is missing from `shape="shot"`, if a trait or constraint above is
absent or differs from the siblings' form, or if the skill still sends a user's own clip only to
`generative-upscale`.
cleanup: none. Discovery only, writes nothing.
metrics: none.

### M-F059 — `upscale-clip` validates a real clip, names its adapter only when absent, and refuses off-bucket sizes and the bare call
source: tester, spec for #548 from #542's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F058. Free: `validate_workflow` and `list_models` only, no GPU. `A` below is
`asset:qa-cast/ep3-shot1-incident.mp4` (shared, 960×544, 124 frames).
expected:
- **A real clip is clean.** `validate_workflow(name="templates/ltx2/upscale-clip", arguments={"source_video": A})`
  gives `valid: true` and `warnings: []`, with `checked_arguments` including `source_video`.
- **The adapter is named only when it's absent.** Check `list_models()` first, as M-F013 does:
  - If it does not list `Lightricks/LTX-2.5-22b-IC-LoRA-Pixel-Spatial-Upscaler`, the call above has an
    entry in `plan.downloads_required` whose `repo` is that repo.
  - If it does list it (the box already serves `generative-upscale`), `downloads_required` is `[]`.
    A non-empty list naming it here is the "every `loras` entry reported" bug.

  Record which arm ran.
- **`num_frames` is bounded both ways.** With `source_video: A`:
  - `num_frames: 120` → `valid: false`, one error at `arguments.num_frames` naming the 8n+1 rule;
  - `num_frames: 1` → `valid: false` at `arguments.num_frames`, since 1 is below the minimum of 9;
  - `num_frames: 121` and `num_frames: 9` → `valid: true`, since both are on the bucket and the minimum is inclusive;
  - `num_frames: 161` → `valid: true`. Validate can't know the source length, and M-F061 covers the run.
- **Width and height are bounded.** With `source_video: A`:
  - `width: 970` → `valid: false`, one error at `arguments.width` naming 32;
  - `height: 550` → `valid: false` at `arguments.height`;
  - `width: 960` and `height: 544` → `valid: true`.
- **The bare call is refused.** `validate_workflow(name="templates/ltx2/upscale-clip")` with no `arguments` gives
  `valid: false`, with an error at `variables.source_video` naming the missing default `asset:clip.mp4`, as M-F013 and
  M-F014 do (#166).
It is a **finding** if an off-bucket value passes, an on-bucket boundary is refused, an error lands at a
different path, or the bare call answers `valid: true`.
cleanup: none. Validation only, writes nothing.
metrics: none.

### M-F060 — `upscale-clip` doubles a 480×272 clip to 960×544 at the same length and rate, carrying the source's own soundtrack
source: tester, spec for #548 from #542's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F058. Paid: one LTX-2.5 job at 960×576×121 frames (the 64-grid render; final cut to 960×544) (the shape of M-F014's
restore runs). Setup: fixture `asset:upscale/src-480x272.mp4` (see Fixtures: 480×272, 121 frames, 24 fps,
with audio) and `asset:upscale/ref-960x544-stretch.mp4` (a plain 2x `fit_to_model` resize of the source, mode stretch; see Fixtures). If it's missing, record "fixture missing" and skip.
Steps:
1. `get_gallery_metadata("asset:upscale/src-480x272.mp4", workspace="regression-model-specific")` to pin the
   source's size, frame count, fps, sample rate, channels and duration.
2. `validate_workflow(name="templates/ltx2/upscale-clip", arguments={"source_video": "asset:upscale/src-480x272.mp4",
   "seed": 548})` gives `valid: true`. Bind cost from `plan.estimate`.
3. `run_workflow` with the same arguments in workspace `regression-model-specific`, `wait_seconds=55`, then
   `wait_for_job` to the end.
expected:
- The job succeeds with no warning except, at most, `pair_audio`'s `audio_padded_to_video` or
  `audio_trimmed_to_video` from `pair_audio` for an off-by-a-few-ms audio length.
- The manifest has:
  - the `upscaled` file under `intermediate/`, 960×576 (the 64-grid render; `final/` cuts it back) and 121 frames;
  - one `with_source_audio` file under `final/`, 960×544, **121 frames, 24 fps**, according to
    `get_gallery_metadata` on it.
- **The soundtrack is the source's.** On the final file, `get_output_audio` has the source's sample rate and
  channel count, and a duration within one frame (≈42 ms) of the source's. Its RMS and peak are within 1 dB
  of `get_output_audio` on the source. Generated LTX audio would differ.
- `assess_output` on the final file has no sync-drift (audio/video length mismatch) finding.
- **Same framing.** `get_output_frames` at `frame:0`, `frame:60` and `frame:120` on the final file shows the same
  composition as the source at the same frames: same subject, same position, no crop or stretch. The detail may
  differ, since this is a re-render.
- **Composition matches the source.** `compare_outputs` of the final against `asset:upscale/ref-960x544-stretch.mp4` at `frame:0`, `frame:60` and `frame:120`: features such as the hand, the paper edge and the desk corner sit at the same y within a few px, and PSNR is well above the 14.8 dB the squashed output gave (the fixed build gave 21.5 dB, SSIM 0.68). A vertical shift or compression is a finding (regression of dkackman/diffusers-workflow#1809).
It is a **finding** if the output isn't 960×544×121 at 24 fps, if the final carries generated rather than source
audio, if sync drifts, if the framing shifts, or if the upscale isn't kept in `intermediate/`.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")`.
metrics: `latency` (job `started_at`→`finished_at`, s), condition `480x272-121f`, to `regression-perf/M-F060.jsonl`.
The first run seeds the file.

### M-F061 — `upscale-clip` on off-shape sources: any size or aspect comes back at 2× the source, a long source is cut to `num_frames`, a short one is held and trimmed back, and a silent source fails at the audio step
source: tester, spec for #548 from #542's plan v2 (claude-opus-5-5 via anthropic); arms re-derived after #632's `fit`/`restore` rewiring by Don on lem, 2026-10-25 (harnest#148)
Model/pipeline: as M-F058. Paid: up to five LTX-2.5 jobs, about 1–2.5 min each, run one at a time. None is a
refusal: validate passes each one (M-F059). Each arm uses `"seed": 548` in workspace
`regression-model-specific`, with a `get_gallery_metadata` on its source first, and checks its final with
`get_gallery_metadata`. If a fixture is missing, record "fixture missing" for that arm and skip it.
expected:
- **Larger, longer source.** `source_video: "asset:qa-cast/ep3-shot1-incident.mp4"` (960×544, 124 frames) with
  the default `num_frames` 121:
  - the job succeeds, and the final is 1920×1088 (2× the source), 121 frames, 24 fps, carrying the source's
    audio;
  - a `with_source_audio` warning that `fit` trimmed about 0.12 s off the track is expected, not a finding;
  - frame 60 shows the source's framing at its frame 60, uncropped, since the aspect already matches.
- **16:9 source, letterbox (the default `fit`).** `source_video: "asset:upscale/src-640x360.mp4"` (121 frames):
  - the final is 1280×720, exactly 2× the source, 121 frames;
  - its frame 60 (`compare_outputs` against the source at `frame:60`) shows the whole source frame, edge to
    edge, not squeezed and with no letterbox bars left in it. Bars, a stretched subject or lost edges are a
    finding.
- **16:9 source, `fit: "crop"`.** The same source with `"fit": "crop"`:
  - the final is 1270×720, 121 frames: 2× the region crop kept (635×360), since a crop's edges are cut for good
    (`get_task("restore_to_source")`: "A crop fit restores only the part it kept");
  - its frame 60 matches the source's with a thin equal band trimmed left and right, and is not squeezed. A
    stretched subject or a one-sided crop is a finding.
- **`num_frames` past the source.** `source_video: "asset:upscale/src-480x272.mp4"` (121 frames), `num_frames: 161`:
  - the job succeeds; the `upscaled` intermediate is 960×544, 161 frames (the source held on its last frame);
  - the final is 960×544, **121** frames at 24 fps (trimmed back to the source's length), and its audio
    duration is within a frame of 121/24 s;
  - frames 0–120 follow the source.
- **Silent source.** `source_video: "asset:upscale/src-480x272-silent.mp4"`:
  - the job **fails at step `with_source_audio`**, not at `upscaled` and not at validate;
  - its error names the missing audio: the source has no audio stream;
  - the `upscaled` output is already saved under `intermediate/`, so the GPU work isn't lost.

  A job that succeeds with silent or generated audio in `final/` is a finding. So is an error that doesn't say
  the audio is what's missing.
It is a **finding** if a final is not at the size and length above, if an arm is refused where it should run, if
letterbox leaves bars or crop stretches, if the long arm's final keeps the held tail, or if the silent arm
succeeds.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for each arm's job, the failed one included.
metrics: `latency` (s) per arm, conditions `larger-960x544`, `letterbox-640x360`, `fitcrop-640x360`,
`held-161f`, `silent-fail`, to `regression-perf/M-F061.jsonl`. `crop-640x360` and `long-161f` there are the
pre-#632 arms and are not compared with these.

### M-F062 — `templates/ltx2/refine-clip` is a catalog shot with a curated cost, built from the upsampler's own `video=` encode, and `two-stage` is untouched
source: tester, spec for #549 from #543's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: LTX-2.5, with `LTX2LatentUpsamplePipeline` (fed `video=`) followed by `LTX2Pipeline` refine
on the stage-two sigmas, via `templates/ltx2/refine-clip`. Free: discovery calls and a skill read only,
no GPU.
expected:
- `list_workflows(shape="shot")` lists `templates/ltx2/refine-clip` with:
  - traits that include `needs-input-media` and `has-audio`, and do not include `image-conditioned`
    or `chained`;
  - a non-null curated `cost`, which is the mark that it has been run on a real device;
  - compact constraints of `32*n+0` for `width` and `height`, and `8*n+1, 9+` for `num_frames`.
    This is the same form `templates/ltx2/two-stage` shows.
- `get_workflow(name="templates/ltx2/refine-clip", variables_only=true)` gives these defaults:
  - `source_video` `asset:clip.mp4`;
  - `width` 512, `height` 288, `num_frames` 121, `frame_rate` 24.0, `fit` `letterbox`;
  - `negative_prompt` `constant:diffusers.pipelines.ltx2.utils.DEFAULT_NEGATIVE_PROMPT`;
  - a `prompt`, a `seed`, and the two weight dtypes `transformer_weights_dtype` and
    `text_encoder_weights_dtype`.

  Its `constraints` are `width`/`height` with `modulus: 32, remainder: 0`, and `num_frames` with
  `modulus: 8, remainder: 1, min_frames: 9` and no snap. Each has a `reason` matching `two-stage`'s
  text for the same variable. The plan says they are copied.
- In `get_workflow`'s full document:
  - Step `source_audio` is `normalize_audio` of `variable:source_video` to a −3 dBFS peak, and saves
    nothing. It is also the silent-source check (C-F249).
  - The steps are `source_audio`, `fit`, `upscale`, `refine`, `restore`, `with_source_audio`, in that
    order (#632 replaced the old `source_frames` step with `fit` and `restore`).
  - Step `fit` is `fit_to_model(video=variable:source_video, width, height, num_frames, mode=variable:fit)`,
    `save: false`. It fits the source to the working size and length before the upsampler.
  - Step `upscale` is `LTX2LatentUpsamplePipeline`. Its `video` argument reads `previous_result:fit.video`,
    and it has no `latents`. It passes `height`/`width`/`num_frames` from the variables and
    `output_type: "latent"`, is `save: false`, and publishes `shared_components` with `vae`.
  - Step `refine` has these values:
    - `latents` is `previous_result:upscale.frames`;
    - there is **no** `audio_latents` key;
    - `noise_scale` is `0.909375` (`STAGE_2_DISTILLED_SIGMA_VALUES[0]`);
    - `sigmas` is `constant:diffusers.pipelines.ltx2.utils.STAGE_2_DISTILLED_SIGMA_VALUES`;
    - `reused_components` includes `vae`;
    - its result is intermediate.

    Its width/height are the working size (the `width`/`height` variables), not 2×; the model renders
    at 2× that. M-F064 checks the real output size.
  - Step `restore` is `restore_to_source(video=previous_result:refine, fit=previous_result:fit.fit)`,
    `save: false`.
  - Step `with_source_audio` is `pair_audio(video=previous_result:restore, audio=previous_result:source_audio,
    fit="video")`, and its result is final.
  - `cost_drivers` names `num_frames`, `width` and `height`, and there is no `vram_estimate`.
- The description (from the full `get_workflow` document or the full `list_workflows` entry) says five
  things:
  1. The output is exactly 2× the source, at the source's own length, whatever its size.
  2. A source of a different aspect is handled by `fit`: letterbox (the default), stretch or crop.
  3. A source shorter than `num_frames` is held on its last frame and trimmed back after; a longer
     one is cut to its opening `num_frames` frames.
  4. The soundtrack is the source's own, not generated.
  5. A source with no soundtrack is refused.

  If `templates/ltx2/upscale-clip` (#542) is in the catalog at run time, the description or summary
  also contrasts the two routes.
- **`two-stage` is unchanged** (a non-goal). `get_workflow(name="templates/ltx2/two-stage",
  variables_only=true)` still gives `width` 768, `height` 448, `num_frames` 121, `frame_rate` 24.0,
  `seed` 42 and `prompt` `prompt:ltx2/fox_dawn_choir`, with the same three constraints.
- The `dw` plugin's `ltx-2-5` skill names `refine-clip`:
  - as a route for a clip dw did not make ("only templates that read a clip dw did not make");
  - beside the `two-stage` entry;
  - in its audio lines, where it says refine-clip carries the source's soundtrack.
It is a **finding** if the template is missing from `shape="shot"`, if its `cost` is null, or if a
trait, constraint or pinned value above is absent or different. It is also a finding if the
description misses any of the five points, if `two-stage` changed, or if the skill doesn't mention
refine-clip.
cleanup: none. Discovery only, writes nothing.
metrics: none.

### M-F063 — `refine-clip` validates a real clip with an estimate, and refuses a missing asset, off-grid sizes and frame counts, and the bare call before anything queues
source: tester, spec for #549 from #543's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F062. Free: `validate_workflow`, plus `run_workflow` calls that must be refused
before a job exists. No GPU. `A` below is `asset:qa-cast/ep3-shot1-incident.mp4` (shared, 960×544,
124 frames, with audio). The plan puts no source probe at validate (non-goal), so validation reads only
that the asset exists.
expected:
- **A real clip is clean.** `validate_workflow(name="templates/ltx2/refine-clip",
  arguments={"source_video": A})` gives `valid: true` with no errors. `checked_arguments` includes
  `source_video`, and there is a `plan` whose `estimate` has a non-null minutes figure (curated or
  observed, which one is recorded). A `warnings` entry is recorded but is not a finding unless it is
  an error in disguise.
- **A missing asset.** `source_video: "asset:refine/no-such-clip.mp4"` gives `valid: false`, with an
  error at `arguments.source_video` that names the missing asset.
- **`num_frames` bounds.** With `source_video: A`:
  - `num_frames: 120` → `valid: false`, with one error at `arguments.num_frames` naming the 8n+1 rule;
  - `num_frames: 1` → `valid: false` at `arguments.num_frames`, below the minimum of 9;
  - `num_frames: 9` and `num_frames: 121` → `valid: true`. Both are on the grid, and the minimum is
    inclusive.
- **`width`/`height` bounds.** With `source_video: A`:
  - `width: 500` → `valid: false`, with one error at `arguments.width` naming 32;
  - `height: 300` → `valid: false` at `arguments.height`;
  - `width: 480, height: 256` → `valid: true`. Both are multiples of 32 other than the defaults.
- **Refused before anything queues.** `run_workflow` with `source_video: A` and `num_frames: 120`,
  passing the `acknowledged_cost` from the clean call above, is refused. It returns no `job_id`, and
  `list_jobs` shows no new `refine-clip` job. Do the same for `width: 500`.
- **The bare call is refused.** `validate_workflow(name="templates/ltx2/refine-clip")` with no
  `arguments` gives `valid: false`, with an error at `variables.source_video` naming the placeholder
  default `asset:clip.mp4`. M-F059 checks the same for `upscale-clip`.
It is a **finding** if an off-grid value or a missing asset passes, if an on-grid boundary is refused,
if an error lands at a different path, if a refused `run_workflow` creates a job, if the clean call has
no estimate, or if the bare call answers `valid: true`.
cleanup: none. Nothing is written. If a refused `run_workflow` created a job anyway, `cancel_job` and
`delete_output` it, and record that as the finding.
metrics: none.

### M-F064 — `refine-clip` doubles a 512×288 clip to 1024×576, keeping its composition, its motion and its own soundtrack at −3 dBFS
source: tester, spec for #549 from #543's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F062. Paid: one LTX-2.5 refine job at the defaults (512×288 → 1024×576, 121 frames).
Setup: fixture `asset:refine/src-512x288.mp4` (see Fixtures). Make it first if it is missing.
Steps:
1. `get_gallery_metadata("asset:refine/src-512x288.mp4", workspace="regression-model-specific")` pins the
   source's size, frame count, fps, sample rate, channels and duration. Also take
   `get_output_audio` on it for its envelope.
2. `validate_workflow(name="templates/ltx2/refine-clip", arguments={"source_video":
   "asset:refine/src-512x288.mp4", "seed": 543})` gives `valid: true`. Bind the cost from `plan.estimate`.
3. `run_workflow` with the same arguments in workspace `regression-model-specific`, with
   `wait_seconds=55`, then `wait_for_job` to the end.
expected:
- The job succeeds. It has no `audio_no_headroom` or `audio_clipped` warning, from `pair_audio` or
  anywhere else. `pair_audio`'s `audio_padded_to_video`/`audio_trimmed_to_video` for an off-by-a-few-ms
  length is not a finding.
- The manifest has:
  - one `with_source_audio` file under `final/`, which `get_gallery_metadata` reads as exactly
    **1024×576, 121 frames, 24 fps**;
  - the `refine` file under `intermediate/`;
  - no saved file from `upscale`, which is `save: false`.
- **The soundtrack is the source's.** `get_output_audio` on the final file has the source's sample rate
  and channel count. Its duration is within one frame (≈42 ms) of 121/24 s, and `peak_dbfs` ≤ −3.0.
  Its per-second envelope follows the source's: loud and quiet seconds fall in the same places, offset
  by roughly one constant gain. A track denoised from noise would not follow it.
- **Same scene, not a new one.** `get_output_frames` at `frame:0`, `frame:60` and `frame:120` on the
  final file shows the source's composition at the same frames: same subjects, same positions, same
  framing. Motion runs the same direction between those frames. Finer texture may differ, since σ≈0.91
  regenerates it. `assess_output` on the final file has no sync-drift finding.
It is a **finding** if the final is not exactly 1024×576×121 at 24 fps, if its audio is generated rather
than the source's, if the peak is above −3 dBFS or a headroom/clipping warning fires, if the scene or
framing changes, or if the refine isn't kept in `intermediate/`.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")`. Keep the fixture.
metrics: `latency` (job `started_at`→`finished_at`, s), condition `512x288-121f`, to
`regression-perf/M-F064.jsonl`. The first run seeds the file.

### M-F065 — `refine-clip` returns a 4:3 source whole at twice its own size, without bars or a squeeze, and a `num_frames` shorter than the source cuts picture and soundtrack together
source: tester, spec for #549 from #543's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F062. Paid: two LTX-2.5 refine jobs, run one at a time. Validation passes both.
Since #632 the default fit is letterbox, undone after the refine, so the final is 2× the source's own size. Each arm uses `"seed": 543` in workspace
`regression-model-specific`, with `get_gallery_metadata` on its source first. Fixtures:
`asset:refine/src-384x288.mp4` and `asset:refine/src-512x288.mp4` (see Fixtures). Make them if they
are missing.
expected:
- **Another aspect, kept.** Run `source_video: "asset:refine/src-384x288.mp4"` (4:3) at the default
  `width` 512 / `height` 288:
  - validate is `valid: true` and gives no refusal, and the job succeeds;
  - the final is **768×576**, 121 frames, 24 fps, carrying the source's soundtrack, as in M-F064;
  - its `frame:60`, next to the source's `frame:60`, shows the whole source picture in its own
    proportions: content at the source's left and right edges is still there, round shapes stay
    round, and no bars are left.

  A crop, a stretch, bars left in the final, or a refusal is a finding.
- **Shorter than the source.** Run `source_video: "asset:refine/src-512x288.mp4"` (121 frames) with
  `num_frames: 97`:
  - the job succeeds, and the final is 1024×576, **97 frames**, 24 fps;
  - frames 0 and 96 follow the source's frames 0 and 96;
  - the final's audio lasts within one frame of 97/24 s (≈4.04 s), and its envelope follows the
    source's first ≈4 s. The plan says "cut to the video's length".
  - A `pair_audio` `audio_trimmed_to_video` warning is expected with `fit: "video"`, and is not a
    finding. `peak_dbfs` is ≤ −3.0.
It is a **finding** if either arm is refused, if the aspect arm crops, stretches or keeps bars, if the output
is not 2× its source's size, or if the short arm's picture and audio lengths disagree.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for each arm's job. Keep the
fixtures.
metrics: `latency` (s) per arm, conditions `aspect-384x288` and `short-97f`, to
`regression-perf/M-F065.jsonl`. The first run seeds the file.

### M-F067 — a declared `vram_estimate` is checked against the device's capacity when the workflow has no `cost` block
source: tester, verified in #552 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 Ref2VA (plus Z-Image and MiniMax-Music3 steps), via an inline trimmed copy
of `templates/minimax/music-video`. Free: validate calls only.
Setup: **W** is `templates/minimax/music-video` (read with `get_workflow`) with its top-level `cost`
array **deleted**. Keep `vram_estimate` exactly as the template has it. Keep the steps `draw_singer`,
`write_song`, `slice` and `shot` (both references), and drop `trim`, `edit`, `song_cut`, `song_cuts`, `balanced` and `music_video`. Since #627 the template takes `num_frames` per entry, so declare a `num_frames` variable (default 124) and have `slice` and `shot` read `variable:num_frames` in place of `item:num_frames`.
`shots` is one entry, `{"name": "one", "start_frame": 0, "lead_frames": 0, "prompt": "the otter sings"}`. You may drop
the `shot` step's quantization, offload and LoRA configuration, and the variables only they use.
Steps:
1. `validate_workflow(workflow=W, arguments={"num_frames": 345, "width": 4096, "height": 4096})`.
2. The same call, with `inline_workflow=W` in place of `workflow=W`.
3. `validate_workflow(workflow=W)`, with no arguments (the defaults 960x544x124 project to about 20 GB).
expected:
- Steps 1 and 2 are each `valid: false`, with an error at `variables.shots[0]` naming `shot@one`, the
  projected VRAM (172.46 GB with 2 references), and the device's own ceiling it exceeds.
- Step 3 is `valid: true` with no VRAM error or warning.
It is a **finding** if step 1 or step 2 is `valid: true`. A missing `cost` must not skip the check.
cleanup: none.
metrics: none.

### M-F068 — inserting an entry mid-list in a named `for_each` leaves the other members cached, and validate's `cached_steps` predicts it
source: tester, found while running TESTER_TASK.agent.md (ep86), claude-opus-5-5 via anthropic
The workflows guide says the step cache keys on the member name, so a shot inserted in the middle
of a named list leaves every other shot cached (an indexed list would shift them all). M-F020 covers
an edited entry on H3. This case covers an inserted one, cheaply, on LTX.
Model/pipeline: `Lightricks/LTX-2.5-Diffusers` `LTX2ImageToVideoPipeline`, `device: cuda`. Paid,
about 1.7 min for step 1 and under 30 s for step 3 on lem.
Setup: **W** is an inline workflow with `id: "QAM068"`, `seed: 86` and a `shots` variable. Its step
`shot` is `for_each: "variable:shots"`, with the `image_to_video` step of `templates/ltx2/image-to-video`
copied verbatim. Its arguments are `prompt: "item:prompt"`, `image: "item:image"`,
`num_frames: "item:num_frames"`, `width: 512` and `height: 288`, and its result is
`video/mp4 fps 24 intermediate`. After it comes `edit`, a `concat_videos` task with
`videos: "gather:shot"`, `fps: 24`, `match_levels: "rms"` and `match_levels_dbfs: -24`, whose result
is `video/mp4 fps 24 final`. **L2** is two entries. `accuse` uses
`asset:qa-cast/priya-portrait.jpg` with 49 frames and a quoted line. `deflect` uses
`asset:qa-cast/hal-portrait.jpg` with 57 frames and a quoted line. **L3** is L2 with `gasp` inserted
between them, using the priya portrait and 41 frames.
Steps (workspace = this suite's, passed on every call):
1. `validate_workflow(workflow=W, arguments={"shots": L2})`, then `run_workflow` with the bound
   acknowledgement and `wait_for_job`.
2. `validate_workflow(workflow=W, arguments={"shots": L3})`.
3. `run_workflow` with step 2's plan bound, then `wait_for_job`.
expected:
- Step 1: `plan.cached_steps: 0`, `list_entries.shots: 2`. The job succeeds, and the `edit` manifest
  entry places the two shots at 0/49 and 49/57.
- Step 2: `plan.cached_steps: 2`, `list_entries.shots: 3`, `steps: 4`.
- Step 3: `shot@accuse` and `shot@deflect` carry `reused: true`, and their `files` name **step 1's**
  run directory (deflect's file still carries step 1's index, `.1-0.0`). `shot@gasp` is a new file,
  and `edit` places the shots at 0/49, 49/41 and 90/57 (147 frames).
- It is a **finding** if `shot@deflect` regenerates in step 3: the cache keyed on the index, not the
  name. It is also a finding if step 2 predicts a number other than what step 3 reuses.
- (A `gasp` prompt with no quoted line renders near-silent and warns, per #434. That is expected, and
  not this case's concern.)
metrics: step 3's job `started_at`→`finished_at` in seconds (`latency`, condition `insert-cached`),
logged to `regression-perf/M-F068.jsonl`. A reading near step 1's time means the cache missed, even if
`reused` somehow survived.
cleanup: `delete_output(job_id=…)` for both jobs.

### M-F070 — `gather:<step>` inside a join's `videos` list, beside an `asset:` cut, flattens in order with the cut's inner shots
source: tester, found while running TESTER_TASK.agent.md (ep96, job `c63e21f40b91`), claude-opus-5-5 via anthropic
Model/pipeline: `Lightricks/LTX-2.5-Diffusers` `LTX2ImageToVideoPipeline`, via `templates/ltx2/image-to-video`
composed by `path`. Paid, about 1.8 min on lem. This case
covers `gather:` as one element of the `videos` list.
Setup: workspace = this suite's, passed on every call. Inline workflow, `id: "QAM070"`, `seed: 96`, variable
`shots` = two entries, each with `name`, `prompt`, `image`, `num_frames`: `alibi` (49 f, `image:
"previous_result:last"`, a one-line HAL prompt with a quoted line) and `glare` (57 f, `image: {"location":
"asset:qa-cast/priya-portrait.jpg"}`, a one-line PRIYA prompt with a quoted line). Steps: `last` —
`get_last_frame(video={"location": "asset:qa-cast/ep95-episode.mp4"})` (512×288, 180 f, 44.1 kHz, 4 inner shots
`shot@dodge/pounce/retort/confess`), result `image/jpeg`, `save: false`. `shot` — `for_each: "variable:shots"`,
`workflow: {path: "templates/ltx2/image-to-video", arguments: {prompt: "item:prompt", image: "item:image",
num_frames: "item:num_frames", width: 512, height: 288, seed: 96}}`, result `video/mp4` intermediate (no `fps` on
the result). `edit` — `concat_videos(videos: ["asset:qa-cast/ep95-episode.mp4", "gather:shot"], fps: 24,
match_levels: "rms", match_levels_dbfs: -24)`, result `video/mp4` final. validate → bind cost → run → wait.
expected:
- validate is `valid: true`, `warnings: []`, `list_entries.shots: 2`, `steps: 4`.
- The job succeeds. Its one warning is `concat_videos`' `sample_rate_mismatch` (44100 vs 48000, resampling to 48000)
  naming **three** videos: the gather expanded to two inputs, not one.
- The `edit` file: 286 frames, 24 fps, 512×288, 48000 Hz. Its `media.shots` lists six shots in order —
  `shot@dodge`, `shot@pounce`, `shot@retort`, `shot@confess` (the asset's inner shots, flattened) at frames
  0/49/90/139, then `shot@alibi` at frame 180 and `shot@glare` at 229 (57 f) — every seam after the first `hard_cut: true`.
It is a **finding** if the gather element is refused, passed through as a literal string, joined as one input, or
reordered, or if the asset's inner shots are lost. A few samples missing from the last shot is the mux shortfall
(#455), logged as a `shortfall_samples` event, not this case's concern; so is a `shot_dead_air` warning.
metrics: `latency` (job `started_at`→`finished_at`, s), condition `asset-plus-gather-512`, to `regression-perf/M-F070.jsonl`.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")`.

### M-F071 — a list split at a `get_last_frame` dependency: two `for_each` lists, a derived still between them, and both gathered into one join of 24 fps members with zero sync drift
source: tester, found while running TESTER_TASK.agent.md (ep104, job `8831b7b1a6df`), claude-opus-5-5 via anthropic
Model/pipeline: `Lightricks/LTX-2.5-Diffusers` `LTX2ImageToVideoPipeline`, via `templates/ltx2/image-to-video`
composed by `path`. Paid, about 3.4 min on lem. This is the pattern the workflows guide's `for_each` section prescribes
for "shot 2 starts where shot 1 ended": M-F070 covers one list; this covers an ordinary step reading one list's
member, feeding an item of a second list, and two `gather:` elements in one `videos` list.
Setup: workspace = this suite's, passed on every call. Inline workflow, `id: "QAM071"`, `seed: 104`, variables
`a` = entries `scoop` (49 f, `image: "previous_result:last"`, a HAL prompt with a quoted line) and `freeze` (41 f,
`image: {"location": "asset:qa-cast/priya-portrait.jpg"}`, a PRIYA prompt with a quoted line), and `b` = one entry
`drip` (41 f, `image: "previous_result:tail"`, a HAL prompt with a quoted line). Steps, in order:
`last` — `get_last_frame(video: "asset:qa-cast/ep103-episode.mp4")`, result `image/png`. `shot` — `for_each:
"variable:a"`, `workflow: {path: "templates/ltx2/image-to-video", arguments: {image: "item:image", prompt:
"item:prompt", num_frames: "item:num_frames", width: 512, height: 288, seed: 104}}`, result `video/mp4`. `tail` —
`get_last_frame(video: "previous_result:shot@scoop")`, result `image/png`. `coda` — `for_each: "variable:b"`, same
`workflow` block. `cut` — `concat_videos(videos: ["gather:shot", "gather:coda"], fps: 24, match_levels: "rms",
match_levels_dbfs: -24)`, result `video/mp4` final. validate → bind cost → `run_workflow(wait_seconds=55)` → wait.
expected:
- validate is `valid: true`, `warnings: []`, `steps: 6`, `list_entries` `{a: 2, b: 1}`. The job succeeds with
  `warnings: []`; the manifest lists `last`, `shot@scoop`, `shot@freeze`, `tail`, `coda@drip`, `cut` in that order.
- The `cut` manifest's shots: `shot@scoop` 0/49 frames, 0/98000 samples; `shot@freeze` at frame 49, sample 98000,
  41 frames, 82000 samples; `coda@drip` at frame 90, sample 180000, 41 frames, 82000 samples; both later seams
  `hard_cut: true`. `get_gallery_metadata` on it: 131 frames, 24 fps, 512×288, 48000 Hz.
- `get_gallery_metadata` on each member (`shot@scoop`, `shot@freeze`, `coda@drip`): `fps: 24.0`, 512×288,
  `frame_count` 49 / 41 / 41, `sample_rate` 48000. The members' `result` sets no `fps`. (Before #561 they were
  written at 8 fps.)
- `assess_output(<cut file>, probe="analyze_sync_drift")`: `max_offset_ms: 0.0`, `length_delta_ms: 0.0`,
  `findings: []`. (Before #562 the second shot started 31.67 ms early.)
It is a **finding** if validate refuses `previous_result:shot@scoop` in an ordinary step or `previous_result:tail`
inside a `b` item, if a run fails on something validate passed, or if either gather is dropped, joined as one input,
or reordered, if a member's `fps` isn't 24, if a shot's `num_samples` isn't `num_frames × 2000`, or if the drift probe
reads any offset. `shot_dead_air` warnings from `assess_output` are take-dependent, not this case's concern.
metrics: `latency` (job `started_at`→`finished_at`, s), condition `split-list-3shot-512`, to `regression-perf/M-F071.jsonl`.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")`.

absorbs: M-F069 (merged 2026-12-24, suite review; Don's ruling)
- M-F069: tester, found while running TESTER_TASK.agent.md (ep94, job `c27ae74f2e00`), claude-opus-5-5 via anthropic; locks in #561 and #562

### M-F072 — `separate_stems` splits a song into four 44.1 kHz stereo stems, and a later step reads one by name
source: tester, verified in #604, claude-opus-5-5 via anthropic
Model/pipeline: htdemucs (the `demucs` package's pretrained separator), via the `separate_stems` task; the
transcription step uses `transcribe_audio`'s default Whisper model. Took about 20 s on mps, with nothing to download.
Setup: workspace = this suite's, passed on every call. The input is the shared common asset
`asset:qa-cast/ep15-song.mp3`, a 30 s sung track. Inline workflow, `id: "QAM072"`, two steps:
`stems`: `separate_stems(audio: "asset:qa-cast/ep15-song.mp3")`, result `{content_type: "audio/wav",
file_base_name: "stems"}`. `lyrics`: `transcribe_audio(audio: "previous_result:stems.vocals")`, result
`application/json`. validate → bind cost → `run_workflow(wait_seconds=55)` → wait.
expected:
- validate is `valid: true`, `steps: 2`. The job succeeds.
- The `stems` manifest lists exactly four files: `stems-0.0-drums.wav`, `stems-0.0-bass.wav`,
  `stems-0.0-other.wav` and `stems-0.0-vocals.wav`.
- `get_output_audio` on the vocals file reports `duration_seconds` ≈ 30.0, the input's length. A 5 s excerpt is
  ≈ 882,000 bytes, i.e. 44.1 kHz 16-bit stereo.
- The `lyrics` text from `get_output_text` is non-empty English words: the vocal stem fed the transcriber.
It is a **finding** if a stem is missing or renamed, if `previous_result:stems.vocals` doesn't resolve, or if a
stem's length differs from the input's. A level warning on a stem (such as clipping on drums) is not this case's
concern.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")`.

### M-F073 — one lip-sync check round on a real two-singer `minimax/music-video` cut, timed by rule 1
source: tester, spec for #617 from #488's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/minimax/music-video` (MiniMax H3), then `templates/attribute-lines` (Whisper, htdemucs,
ECAPA) and `get_output_frames`. This case **rides on** a two-singer `music-video` render that the suite or an episode
has already made, so it starts no new H3 render. Skip it, and say so, when none exists. C-F189 is the fixture
stand-in that always runs.
Setup: workspace = this suite's (or the render's own workspace, passed on every call). You need the cut's `output:`
reference, the song it was rendered over (the job's `song` input, an `asset:` or `output:` reference), the render's
`trim_frames` value from `get_job_workflow`, and two reference spans of at least 3 s each, one per singer, where
only that singer is heard.
1. `run_workflow("templates/attribute-lines", arguments={"audio": <the song>, "voices": {<singer A>: [...],
   <singer B>: [...]}}, acknowledged_cost=true, wait_seconds=55)`.
2. Timeline rule 1 (from C-F188's subsection): with `trim_frames` 0 or unset, song time is cut time. If
   `trim_frames > 0`, follow what the subsection says for it and record which you applied.
3. Pick two lines with a non-null `voice` and `uncertain: false`, one per singer if both have one. Then call
   `get_output_frames(name=<cut>, at=[L1.start+0.3, L2.start+0.3], crop=<a face box from a count:4 sheet>,
   hear=1.0)`. One call per face crop: when the singers are framed apart, make one call per face.
expected:
- Step 1 succeeds, and every line has numeric `start`/`end` within the song's duration.
- Step 3 returns one tile per moment, cropped, each with ~1 s of audio. Each tile's audio carries **that line's**
  vocal: the same words as the line's `text`, sung by the attributed voice.
- Record whose mouth is open in each tile. Per the plan this is the caller's judgment. The case passes on the chain
  working, not on the mouth being right; a wrong mouth is a fact about the render, not a finding.
It is a **finding** if the template fails on the song, if a tile's audio is not the line's vocal under rule 1 (the
times are then not cut time), or if `crop`/`hear` are ignored.
cleanup: `delete_output(job_id=<id>, workspace=…)` for the `attribute-lines` job only. The render belongs to whoever
made it.
amended: 2026-11-26, suite review: in the section heading after this case, dropped M-F081, which is retired, from the list of cases using the carrier; the case itself is unchanged.

#### The `hold_audio` carrier (M-F074 to M-F079)

#598 adds no template variable for `hold_audio`, so these cases put it into an inline copy of a
template:
1. Take the JSON from `get_workflow("templates/minimax/<template>")`.
2. Add `"hold_audio": <reference>` to the `arguments` of the step that runs the MiniMax H3
   pipeline (the one carrying `num_frames`/`video_shift`).
3. Pass that JSON as the inline workflow to `validate_workflow` / `run_workflow`.

`arguments={...}` overrides the template's variables as usual. Work in workspace
`regression-model-specific`, which also sees the shared `common/assets` library (`asset:qa-cast/…`,
`asset:song/…`). At 24 fps, 124 frames is 124/24 = 5.167 s, and one frame is 0.042 s.

### M-F074 — `hold_audio` is a documented H3 input and validates clean on t2va, fl2va and ref2va
source: tester, spec for #618 from #598's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3, all three core-denoise sequences: t2va (`video-with-audio`), fl2va
(`image-to-video`) and ref2va (`reference-to-video`).
#618 inserts hold/release blocks into all three sequences. The plan's surface is one new pipeline
input, visible in `get_pipeline_signature`, with no new MCP tool.
Steps:
1. `get_pipeline_signature(<the H3 pipeline name from step 2 of the carrier>)`.
2. With the carrier, `validate_workflow` each of these with
   `"hold_audio": "asset:qa-cast/hal-voice.wav"` and `arguments={"seed": 42}`:
   - (a) `video-with-audio`;
   - (b) `image-to-video` with `"image": "asset:qa-cast/priya-portrait.jpg"`;
   - (c) `reference-to-video` with `"subject": "asset:qa-cast/priya-portrait.jpg"` and
     `"voice": "asset:qa-cast/priya-voice.wav"`.
3. Repeat (a) with `hold_audio` given as an `output:` reference, using any audio output that
   `list_gallery` shows in this workspace or `common` (skip it if none exists). Then repeat (a)
   with a `previous_result:` reference: add a step before the H3 step that runs `slice_audio`
   over `asset:qa-cast/hal-voice.wav`, and point `hold_audio` at its result.
expected:
- The signature lists `hold_audio`, described as audio (asset, output or previous_result).
- (a), (b), (c) and both step-3 forms are `valid: true`, with no warning naming `hold_audio`.
- `list_tasks` and the tool list gain no new tool or task for holding audio.
It is a **finding** if the signature doesn't show `hold_audio`, or if any of the three sequences
refuses it while another accepts it.
cleanup: none (validation only).
metrics: none.

### M-F075 — `validate_workflow` refuses `hold_audio` that isn't audio, is missing, or sits on a non-H3 step
source: tester, spec for #618 from #598's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 (`video-with-audio`), plus the SD 1.5 and LTX-2.5 templates as non-H3
steps.
The plan says validation refuses `hold_audio` that isn't audio, and either new argument on a
non-H3 step. This case covers those refusals, plus a missing asset and a non-reference string.
Probes, each through `validate_workflow` via the carrier on `video-with-audio` unless it names
another template:
- (a) `hold_audio: "asset:qa-cast/priya-portrait.jpg"` (an image);
- (b) `hold_audio: "asset:qa-cast/no-such-hold-probe.wav"` (missing);
- (c) `hold_audio: "hello"` (a plain string, not a reference);
- (d) `hold_audio: 5` (a number);
- (e) the SD 1.5 template. Find it in `list_workflows(shape="image")`: its summary or pipeline
  names Stable Diffusion 1.5. Add `"hold_audio": "asset:qa-cast/hal-voice.wav"` to its pipeline
  step's arguments;
- (f) `templates/ltx2/text-to-video` with the same `hold_audio` added to its pipeline step. The
  plan makes no LTX change, and LTX also makes audio;
- (g) `hold_audio: "asset:qa-cast/ep3-shot1-incident.mp4"` (a video that has an audio stream).
For every probe that `validate_workflow` refuses, also call `run_workflow(...,
acknowledged_cost=true)`.
expected:
- (a)–(f) are `valid: false`. Each error names `hold_audio` at the step's argument path and says
  why: not audio, not found, or not accepted by this pipeline. (b)'s error doesn't echo a
  resolved server path.
- `run_workflow` on (a)–(f) is refused with no job queued.
- (g): the plan doesn't say whether a video's audio stream counts as audio. Either outcome passes
  if it is decided at validate: `valid: false` naming `hold_audio`, or `valid: true` and a run
  whose `get_output_audio` is the clip's own soundtrack. Record which. A run that queues and then
  fails with a raw decode or shape error is refused too late, and is a **finding**.
It is a **finding** if any of (a)–(f) validates, or queues and fails in the pipeline rather than
being refused (refused too late), or if the SD 1.5 or LTX step silently ignores the argument and
runs.
cleanup: `delete_output(job_id=...)` for any job (only (g) should have one).
metrics: none.

### M-F076 — a t2va run with `hold_audio` returns the supplied track, cropped to the clip, not generated audio
source: tester, spec for #618 from #598's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 t2va (`templates/minimax/video-with-audio`, turbo LoRA, 9 steps).
The plan's core promise: a held audio row is encoded from the supplied track and kept fixed, and
the output `audio` is the original waveform fitted to the video length, not a VAE round trip.
`asset:qa-cast/hal-voice.wav` is a 6.48 s, 24 kHz mono spoken line. At 124 frames it is cropped
to 5.167 s and resampled.
Steps:
1. `run_workflow` the carrier on `video-with-audio` with
   `"hold_audio": "asset:qa-cast/hal-voice.wav"` and `arguments={"seed": 42, "num_frames": 124,
   "prompt": "A middle-aged man in a grey sweater sits at a kitchen table and speaks directly to
   the camera, close-up, warm evening light."}`, with `acknowledged_cost=true, wait_seconds=55`.
   Then `wait_for_job` until it is done.
2. `get_gallery_metadata` on the mp4.
3. Transcribe both the output's audio and `asset:qa-cast/hal-voice.wav`. Use `get_output_audio`'s
   transcript if it gives one; otherwise run a one-step `transcribe_audio` workflow on each.
4. `get_output_frames(name=<mp4>, count=4, hear=1.0)`.
expected:
- The job succeeds, giving a 960×544 mp4 with `frame_count` 124 and an audio stream.
- The audio duration is 5.167 s to within one frame (0.042 s).
- The output transcript is the first ~5.2 s of hal-voice's transcript: the same words, in order,
  at the same pace, ending mid-line where the crop falls. It is the same voice at about the same
  level (`mean_dbfs` within ~3 dB of the source's over the same span).
- The frames show a coherent scene matching the prompt: no noise, no grey frames.
It is a **finding** if any of these:
- the job fails;
- the audio is silent, or has different words or a different voice (generated, not held);
- the audio is smeared or garbled the way a VAE round trip would make it, when a clean transcript
  of the source exists;
- the audio length is off by more than one frame.
cleanup: `delete_output(job_id=<id>)`.
metrics: `latency_s` (the whole job, from `get_job`). Record it in `regression-perf/M-F076.jsonl`
with condition `t2va-124f-960x544-hold`. The first run seeds the file. Flag a reading more than
50% over the median.

### M-F078 — `hold_audio` longer than the clip is cropped, shorter is padded with silence, and stereo 44.1 kHz is taken
source: tester, spec for #618 from #598's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 t2va (`templates/minimax/video-with-audio`).
The plan: the track is resampled, encoded, then cropped or padded (encoded silence) to the
clip's audio-latent count. The output audio length equals the video length.
Runs, each through the carrier on `video-with-audio` with `seed` 42, using
`run_workflow(..., acknowledged_cost=true, wait_seconds=55)` and then `wait_for_job`:
- (a) crop: `hold_audio: "asset:qa-cast/ep11-bed.wav"` (19.667 s, 32 kHz mono), `num_frames` 124;
- (b) pad: `hold_audio: "asset:qa-cast/hal-voice.wav"` (6.48 s), `num_frames` 192, which is 8.0 s
  (17·11+5);
- (c) stereo and hot: `hold_audio: "asset:qa-cast/ep15-song.mp3"` (30 s, 44.1 kHz stereo,
  decodes at +0.76 dBFS), `num_frames` 124.
For each run, call `get_gallery_metadata(<mp4>, envelope=true)`. For (b), also transcribe the
audio (`get_output_audio`'s transcript or `transcribe_audio`).
expected:
- All three succeed. Each audio duration equals `frame_count`/24 to within one frame: 5.167 s
  for (a) and (c), 8.0 s for (b).
- (a) is the bed's opening 5.17 s, with a level close to the source's.
- (b): the first ~6.5 s carry hal-voice's whole line at normal speed, not stretched to 8 s. The
  transcript matches the source's in full. The envelope's last full second is near silence (well
  below the speech; `findings` may flag near silence there, which is expected).
- (c) is the song's opening 5.17 s, with no added distortion. `findings` may report the source's
  own full-scale level.
It is a **finding** if any run fails, if a length is off by more than one frame, if (b) is
time-stretched or its tail repeats or loops the speech instead of going silent, or if (c) fails
on stereo or 44.1 kHz input.
cleanup: `delete_output(job_id=...)` for each job.
metrics: none.

### M-F079 — `hold_audio` on ref2va keeps the reference image's identity, and on fl2va keeps the first frame
source: tester, spec for #618 from #598's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 ref2va (`templates/minimax/reference-to-video`, ref2v turbo LoRA) and
fl2va (`templates/minimax/image-to-video`).
In Ref2VA the hold block sits after the reference-row check. The plan promises that a held run
completes and keeps the image identity.
Runs, through the carrier, with `run_workflow(..., acknowledged_cost=true, wait_seconds=55)` and
then `wait_for_job`:
- (a) `reference-to-video` with `arguments={"seed": 42, "subject": "asset:qa-cast/priya-portrait.jpg",
  "voice": "asset:qa-cast/priya-voice.wav", "prompt": "The man sits in a quiet office and
  speaks to the camera, medium close-up."}` and `"hold_audio": "asset:qa-cast/priya-voice.wav"`.
  The template's `seed` defaults to null, so it must be pinned;
- (b) `image-to-video` with `"image": "asset:qa-cast/priya-portrait.jpg"`, `seed` 42, a prompt
  of him speaking, and the same `hold_audio`.
For each run, call `get_output_frames(count=4, hear=1.0)`, view `asset:qa-cast/priya-portrait.jpg`
with `get_output_image`, and transcribe the audio.
expected:
- Both jobs succeed, at 960×544 with 124 frames.
- (a): the face in all four frames is recognisably the portrait's person: hair, face shape, skin
  tone and apparent age.
- (b): frame 0 is the still.
- In both runs the audio is priya-voice's opening 5.17 s, the same words as the source's
  transcript, to within one frame of the video's length.
It is a **finding** if either job fails (for example, the reference-row check rejecting the held
row), if (a) loses the identity (a different-looking person), or if the audio is generated rather
than held.
cleanup: `delete_output(job_id=...)` for each job.
metrics: none.

### M-F080 — music-video and the chain-matched templates hold each shot's slice, and the docs state the measured lip-sync result
source: tester, spec for #619 from #598's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 templates `templates/minimax/music-video`,
`templates/minimax/chain-matched-to-audio` and `templates/minimax/chain-matched-and-aligned`.
Plan decision D4: each shot passes its slice of the track as `hold_audio`, replacing the
`AudioReference`, and the final mux stays. The plan's fallback: if the A/B (#619's
record) found hold worse, the templates keep the reference path and hold is opt-in. Read #619's
closing record (`gh issue view 619 --repo dkackman/diffusers-workflow --comments`) to learn which
branch shipped, and check the branch that shipped.
Steps:
1. `get_workflow` each of the three templates.
2. `validate_workflow` each at its defaults. `chain-matched-*` need the supplied-track variable
   (named in `get_workflow`; today `voice`) set to `asset:qa-cast/hal-voice.wav`. Also pass
   `subject: "asset:qa-cast/priya-portrait.jpg"` where the template has a `subject` variable.
3. Read the H3 sections of `get_guide("tasks")` (search for "lip-sync") and the `minimax-h3` skill.
expected:
- `templates/minimax/music-video`: every H3 shot step passes its own slice as a
  `MiniMaxH3AudioReference`, and `hold_audio` defaults to `previous_result:slice` (#808); the
  final mux stays.
- `chain-matched-to-audio` and `chain-matched-and-aligned`: audio reference present, `hold_audio`
  null by default and settable.
- All three validate clean with no new warning (the unset-`seed` warning on
  `chain-matched-to-audio` is pre-existing).
- The `tasks` and `workflows` guides and the `minimax-h3` skill state those same defaults and the
  measured result (reference plus hold: 0.00 s offset on all eight shots, correlation 0.95 to
  1.00), and none says unconditionally that H3 "lip-syncs poorly when it must follow supplied
  audio".
It is a **finding** if templates and docs disagree, a template fails validation, a shot step is
missing its slice or holds the whole track, or the old claim survives.
cleanup: none (no job).
metrics: none.
amended: 2026-11-26, suite review: dropped the pointer to M-F081, which is retired; the A/B result is read from #619's record as the case already says; nothing else changed.

### M-F083 — `validate_workflow` refuses `refine_strength` at 0, 1.0 and outside, without `latents` or `hold_audio`, with fewer than 2 points, and on a non-H3 step; the refusals keep their exact messages and are unchanged without a mask
source: tester, spec for #620 from #598's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 refine (`refine_strength`), plus the SD 1.5 template as a non-H3 step.
The points arm adds `templates/ltx` (any LTX-2/2.5 t2v template in `list_workflows(shape="shot")`)
as a non-H3 step; the messages arm uses MiniMax H3 t2va, plus the SD 1.5 pipeline as the non-H3
step. Free: no GPU.
Setup: `use_workspace("regression-model-specific")`, created if it is missing.
Four arms. Probes (a)–(j) are the range-and-pairing arm; (k)–(n) the points arm (they were
M-F097's (a)–(d)); (o)–(v) the messages arm (they were M-F115's (a)–(h)); the last is the no-mask
arm.

**Range-and-pairing arm.** The carrier is M-F096's example workflow, inline. Each probe edits only
the refine step's arguments:
- (a) `refine_strength: 0`;
- (b) `refine_strength: 1.0`;
- (c) `refine_strength: -0.2`;
- (d) `refine_strength: 1.5`;
- (e) `refine_strength: "0.2"` (a string);
- (f) `latents` removed (keeps `hold_audio`, keeps 0.2);
- (g) `hold_audio` removed (keeps `latents`, keeps 0.2);
- (h) both removed;
- (i) the SD 1.5 template (see M-F075 (e)) with `"refine_strength": 0.2` added to its pipeline
  step;
- (j) `templates/minimax/video-with-audio` (no latents, no hold) with `"refine_strength": 0.2`
  added to its H3 step.
For each refused probe, also call `run_workflow(..., acknowledged_cost=true)`.

**Points arm.** Covers the refusals plan v3 added. The carrier is M-F096's refine example, inline.
Each probe edits only the refine step's arguments:
- (k) `num_inference_steps: 1` with `refine_strength: 0.2`;
- (l) `num_inference_steps: 0` with `refine_strength: 0.2`;
- (m) an LTX template (named above) with `"refine_strength": 0.2` added to its pipeline step;
- (n) the control: `templates/minimax/video-with-audio` with `num_inference_steps: 1` and no
  `refine_strength`.
For each refused probe, also call `run_workflow(..., acknowledged_cost=true)`.

**Messages arm.** Stage B of #691 moves these rules into `h3_rules` and deletes `h3_blocks.py`.
The plan requires every refusal to say exactly what it said before the split. The texts below were
captured on mini-ai on 2026-10-08, before the split.
Carriers, each an inline `workflow` passed to `validate_workflow`:
- **H3**: `{"id":"probe","steps":[{"name":"base","pipeline":{"configuration":{"component_type":
  "ModularPipeline"},"from_pretrained_arguments":{"model_name":"MiniMaxAI/MiniMax-H3","workflow":
  "t2va"},"arguments":{"prompt":"a fox","num_frames":124,"width":960,"height":544,
  "num_inference_steps":9,"output":["videos","audio","sampling_rate"]}},"result":{"content_type":
  "video/mp4","fps":24}}]}`, with the probe's keys added to `arguments`.
- **SD**: `{"id":"probe","steps":[{"name":"img","pipeline":{"configuration":{"component_type":
  "StableDiffusionPipeline"},"from_pretrained_arguments":{"model_name":
  "stable-diffusion-v1-5/stable-diffusion-v1-5"},"arguments":{"prompt":"a fox"}},"result":
  {"content_type":"image/png"}}]}`, with the probe's keys added to `arguments`.
- **Refine**: the example in `get_guide("workflows", section="Promoting an H3 take to 768p in
  latent space")`, which M-F096 also uses, passed with `refine_strength` replaced by the probe's
  value.
Probes:
- (o) SD carrier, plus `"hold_audio": "asset:qa-cast/hal-voice.wav"` and `"refine_strength": 0.2`;
- (p) H3 carrier, plus `"refine_strength": 0`;
- (q) H3 carrier, plus `"refine_strength": 1.5` and `"hold_audio": "asset:qa-cast/hal-voice.wav"`;
- (r) Refine carrier at 0.2;
- (s) Refine carrier at 1.0;
- (t) Refine carrier at 0.999;
- (u) Refine carrier at 0.001;
- (v) Refine carrier at -0.2.
Then `run_workflow(..., acknowledged_cost=true)` (o) as an inline workflow.

**No-mask arm.** Stage A of #1062 adds blocks to the H3 denoise. The plan promises that a step
without a mask runs exactly as before; the three arms above, run as written, are that check. In
addition: run the example in `get_guide("workflows", section="Promoting an H3 take to 768p in
latent space")` as `validate_workflow` only. Compare its `plan.estimate` with the regional-edit RE
from M-F215 (a).
expected:
- Range-and-pairing arm:
  - Every probe (a)–(j) is `valid: false`. The error names `refine_strength` and gives the reason:
    the range (0,1) for (a)–(d), the type for (e), "requires both `latents` and `hold_audio`" for
    (f)–(h) and (j), and "not an H3 pipeline input" for (i).
  - No probe queues a job.
  - The unedited carrier validates clean as the control.
- Points arm:
  - (k) and (l) are `valid: false`. The error names `num_inference_steps` and/or
    `refine_strength`, and says refine needs at least 2 points.
  - (m) is `valid: false`, saying `refine_strength` is not an input of that pipeline (or that it
    is H3-only).
  - No refused probe queues a job.
  - (n) gets no error that mentions `refine_strength` or refine: the new rule applies only when
    `refine_strength` is set. Whatever H3's pre-existing rule on one step is, it still applies.
- Messages arm (messages verbatim; `<v>` is the value as passed):
  - (o) `valid: false`, three errors:
    - at `steps[0].pipeline.arguments.hold_audio`: `hold_audio is a MiniMax-H3 argument, taken by
      its fl2va, ref2va, t2va workflows, and this step loads StableDiffusionPipeline`;
    - at `steps[0].pipeline.arguments.refine_strength`: the same sentence beginning
      `refine_strength is a MiniMax-H3 argument, …`;
    - at the same path: `refine_strength re-denoises the 'latents' it is passed - pass the upscaled
      latents, e.g. 'previous_result:up'`.
  - (p) `valid: false`, three errors at `steps[0].pipeline.arguments.refine_strength`:
    - `refine_strength is a sigma in (0, 1) - about 0.2 refines an upscaled take - and 0 is outside
      it`;
    - the `re-denoises the 'latents'` sentence above;
    - `refine_strength re-denoises the video only, so it needs 'hold_audio' to keep a soundtrack -
      e.g. the base pass's 'previous_result:base.audio'`.
  - (q) `valid: false`, two errors at `steps[0].pipeline.arguments.refine_strength`: the range
    sentence ending `and 1.5 is outside it`, and the `re-denoises the 'latents'` sentence. There is
    no `hold_audio` error, since one was passed.
  - (r), (t) and (u) are `valid: true`.
  - (s) and (v) are `valid: false` with the range sentence for that value, and no other error.
  - `run_workflow` on (o) is refused with the same errors and queues no job.
- No-mask arm:
  - (b) (`refine_strength: 1.0` with `latents`, no mask) is still refused, and (j) is still
    refused with the "requires both `latents` and `hold_audio`" reason. A plain `video-with-audio`
    with `refine_strength` and no `source_video` or mask is not treated as a regional edit.
  - The latent refine example validates clean. No warning mentions masks or `source_video`.
It is a **finding** if:
- any of (a)–(j) validates, if (a) or (b) (the boundaries) is accepted, or if a probe queues and
  fails in the pipeline (refused too late);
- (k), (l) or (m) validates, a refused probe queues and fails in the pipeline (refused too late),
  or (n) is refused with a refine error;
- in (o)–(v), any message's wording, its JSON path, or the number of errors per probe differs from
  the above (today's set is the contract);
- a bound moves (0 or 1 accepted, or 0.001 or 0.999 refused);
- a refused probe queues a job;
- a mask-free refine gains a mask-related warning or requirement.
cleanup: `delete_output(job_id=...)` for any job that queued (none should exist).
metrics: none.

absorbs: M-F097, M-F115, M-F217 (merged 2026-11-26, suite review)
- M-F097: tester, spec for #620 from #598's plan v4 (claude-opus-5-5 via anthropic)
- M-F115: tester, spec for #771 from #691's plan v1 (claude-opus-5-5 via anthropic)
- M-F217: tester, spec for #1077 from #1062's plan v1 (claude-opus-5-5 via anthropic)

### M-F087 — `LTX2RefinePipeline` is discoverable, and its signature has `video` beside the parent's `latents`, `noise_scale` and `sigmas`
source: tester, spec for #638 from #606's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `LTX2RefinePipeline` (dw community pipeline, subclass of `LTX2Pipeline`). Free: discovery only.
Context: on 2026-10-05 neither `list_pipelines` nor `get_pipeline_signature` showed community
pipelines. `get_pipeline_signature("RFInversionFluxPipeline")` answered "diffusers exports no class
named …". The stage's acceptance intent says both tools show the new class, so this case holds it to that.
Steps:
1. `list_pipelines` (filter on `LTX2` if the tool takes one).
2. `get_pipeline_signature("dw.community_pipelines.pipeline_ltx2_refine.LTX2RefinePipeline")`.
3. `get_pipeline_signature("LTX2Pipeline")`, for comparison.
4. `get_guide("workflows")` index. Find the community-pipelines line the plan adds (it names
   `LTX2RefinePipeline`) and read that section.
expected:
- `LTX2RefinePipeline` is listed by `list_pipelines`, marked or grouped so it is distinguishable from
  diffusers' own classes (a "community" source or equivalent). A plain listing is acceptable as long as
  step 2 works.
- Step 2 succeeds. It lists a `video` parameter, and still lists `latents`, `noise_scale`, `sigmas`,
  `width`, `height` and `num_frames`, with the same defaults step 3 shows for them.
- Apart from `video`, its parameters match `LTX2Pipeline`'s. No ladder or strength parameter appears:
  the plan keeps the class free of ladder and model constants.
- The guide's community-pipelines text names `LTX2RefinePipeline`. It says `video` is VAE-encoded at
  `width`×`height` and stands in for `latents`, and that the two can't be passed together.
It is a **finding** if `list_pipelines` omits the class, if `get_pipeline_signature` refuses it or
lacks `video`, if a parent parameter is missing or has a changed default, or if the guide has no line
for it.
cleanup: none (no job).
metrics: none.

### M-F088 — a hand-authored `loop_frames` → `LTX2RefinePipeline` workflow refines a 512×288×121 clip in place: same size, same frames, same scene
source: tester, spec for #638 from #606's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `LTX2RefinePipeline` on `Lightricks/LTX-2.5-Diffusers` (stage-two distilled schedule).
Paid: one LTX refine job at 512×288, 121 frames (about the cost of `refine-clip`'s refine step).
Setup: fixture `asset:refine/src-512x288.mp4` (see Fixtures). Make it first if it is missing.
Steps:
1. `get_gallery_metadata("asset:refine/src-512x288.mp4", workspace="regression-model-specific")` pins the
   source's size (512×288), frames (121) and fps (24). Take `get_output_frames` on it at `frame:0`,
   `frame:60` and `frame:120` for comparison.
2. `get_workflow("templates/ltx2/refine-clip")`, to copy its `refine` step's pipeline block:
   `from_pretrained_arguments`, offload and component settings, prompt handling and `frame_rate`.
3. Author an inline workflow from that block with two steps:
   - `src`: `loop_frames(video: "asset:refine/src-512x288.mp4", num_frames: 121)`;
   - `refine`: a pipeline step with `component_type` `LTX2RefinePipeline`, named the way the guide's
     community-pipelines line (M-F087 step 4) says. Arguments: `video: "previous_result:src"`, `width`
     512, `height` 288, `num_frames` 121, `noise_scale` 0.909375, `sigmas` the three stage-two distilled
     values (as `refine-clip` names them, or literally), and `seed` 543. Its result is `video/mp4` at
     24 fps.
4. `validate_workflow` on it, then `run_workflow(..., acknowledged_cost=true, wait_seconds=55)` in
   workspace `regression-model-specific`. Then `wait_for_job` to the end.
expected:
- Validate is `valid: true` with no unknown-component or unknown-argument error. The step loads
  `LTX2RefinePipeline` and no separate upsampler.
- The job succeeds. Its output reads under `get_gallery_metadata` as exactly **512×288, 121 frames,
  24 fps**: not 1024×576 (that is `refine-clip`'s 2× route), and not a frame count snapped elsewhere.
- **Same scene, refined in place.** `get_output_frames` at frames 0, 60 and 120 shows the source's
  composition at the same frames: same subjects, positions and framing, with motion running the same
  way. Fine texture may differ.
- **Not washed out.** Exposure and saturation look like the source's. The plan's own risk is an encode
  normalization mismatch, which shows as a uniformly greyer or flatter picture than the source.
- `get_job_events` shows one denoise pass of three sigma steps, not a full schedule.
It is a **finding** if validate refuses the class or `video`, if the output size or frame count differs
from the source's, if the scene changes, or if the picture is visibly greyed or flattened against the
source.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")`. Keep the fixture.
metrics: `latency` (job `started_at`→`finished_at`, s), condition `512x288-121f`, to
`regression-perf/M-F088.jsonl`. The first run seeds the file.

### M-F089 — `LTX2RefinePipeline` refuses `video` and `latents` together, naming both, before it denoises
source: tester, spec for #638 from #606's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F088. Free if refused at validate. Otherwise one job that fails before denoising.
Setup: M-F088's workflow, with one argument added to the `refine` step: `latents:
"previous_result:src"` (any value will do; the refusal is about the pair). If that doesn't validate as a
type, add a cheap step whose result is a latent tensor (e.g. an `LTX2Pipeline` step with
`output_type: "latent"`, the same call M-F088 uses) and point `latents` at it.
Steps:
1. `validate_workflow` on it.
2. If validate passes, `run_workflow(..., acknowledged_cost=true, wait_seconds=55)` and `wait_for_job`
   to the end. Then `get_job_events`.
expected:
- The refusal comes at validate, or the job fails at the `refine` step before any denoise step (no
  step-progress events from the denoise loop).
- The message names **both** `video` and `latents` and says they can't be given together. A generic
  type error, or a shape mismatch from inside the transformer, does not count.
- No output file is written.
It is a **finding** if the pair is accepted (either one silently wins), if the failure comes from deep in
the denoise loop, or if the message doesn't name both arguments.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` if a job ran.
metrics: none.

### M-F090 — `LTX2RefinePipeline` encodes a `video` whose size differs from `width`×`height` at `width`×`height`, and without `video` it behaves like `LTX2Pipeline`
source: tester, spec for #638 from #606's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F088. Paid: two short LTX jobs.
The plan says `video` is VAE-encoded at `width`×`height`. This case covers a source that isn't already
that size, and the subclass with `video` left out.
Setup: fixture `asset:refine/src-384x288.mp4` (see Fixtures).
Steps:
1. **Size differs.** M-F088's workflow with `video` from `loop_frames(video:
   "asset:refine/src-384x288.mp4", num_frames: 121)`, and `width` 512, `height` 288. Validate, then run
   as in M-F088.
2. **No `video`.** M-F088's `refine` step with `video` removed and a `prompt` set (any short prompt; `refine-clip`'s
   default is fine). `width` 512, `height` 288, `num_frames` 121, `seed` 543, with the parent's default
   schedule (drop `sigmas` and `noise_scale`). Validate, then run.
expected:
- Step 1 succeeds at **512×288, 121 frames**. The source's content is resized to fit, not cropped or
  padded off-centre: subjects stay in the source's relative positions. Alternatively it is refused at
  validate, with a message naming the size mismatch and the expected size. Either is acceptable;
  record which.
- Step 2 succeeds and gives a 512×288×121 text-to-video clip, as `LTX2Pipeline` would. It is not an
  error about a missing `video`.
It is a **finding** if step 1 crashes in the VAE or transformer with a shape error, or yields a size
other than 512×288. It is also a finding if step 2 requires `video`.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for each job.
metrics: none.

### M-F091 — `refine-in-place` is in the catalog as a shot with audio, and its first step selects a ladder by `strength` from 3–5 well-formed candidates
source: tester, spec for #639 from #606's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/ltx2/refine-in-place` (`LTX2RefinePipeline`). Free: discovery only.
Steps:
1. `list_workflows(shape="shot")`, then `list_workflows(shape="shot", include_models=true)`.
2. `get_workflow("templates/ltx2/refine-in-place", variables_only=true)`.
3. `get_workflow("templates/ltx2/refine-in-place")`.
4. Load the `dw:ltx-2-5` skill (or whichever LTX skill `refine-clip` is documented in).
5. `get_workflow` on `templates/ltx2/refine-clip` and `templates/ltx2/two-stage` (the non-goals).
expected:
- **Catalog.** `templates/ltx2/refine-in-place` is listed under `shot` with traits `has-audio` and
  `needs-input-media`. It has a non-null `cost` in the same units as `refine-clip`'s.
- **Variables.** There is a `strength` variable whose default is the **middle** ladder index
  (`(N-1)//2`, or `N//2` if the plan text reads that way for even N; record which). Its constraint or
  description gives the range 0..N-1. `width`/`height` constraints are `32*n+0` and `num_frames`'s is
  `8*n+1, 9+`, as `refine-clip` has them, on whichever route they still apply to.
- **The `select` step.** One `select` step, before any pipeline step, with `rule: "index"` and `index:
  "variable:strength"`. Let N be its candidate count:
  - **3 ≤ N ≤ 5**;
  - every candidate is a dict `{"sigmas": [...], "noise_scale": …}`;
  - every `sigmas` holds exactly **3** values, **strictly decreasing**, with **no trailing 0**;
  - every `noise_scale` **equals its `sigmas[0]`**;
  - `sigmas[0]` **increases with index**: 0 preserves most, N-1 reinterprets most.
  `select` declares `scores` required (pinned 2026-10-05). Whatever the template passes there must
  validate.
- **The refine step** reads `previous_result:<select step>.sigmas` and `.noise_scale`, with no literal
  schedule of its own. Its result is saved under `intermediate/`. A `pair_audio` step writes the
  deliverable under `final/` from the source's soundtrack.
- **Route.** Either:
  - **fit/restore**: `normalize_audio` → `fit_to_model` → select → refine → `restore_to_source` →
    `pair_audio`; or
  - **trim**: `normalize_audio` → `loop_frames` → select → refine → `pair_audio`.
  Record which; M-F092 to M-F095 depend on it.
- **Description** says the template is unsourced, and that the vendor's route to refined detail is the
  Refine-Details IC-LoRA.
- **Skill** carries:
  - a routing line for a same-size refine pointing at `refine-in-place`;
  - the "the schedule is not a knob" rule, reworded to except `refine-in-place`'s `strength`;
  - the rule `noise_scale = sigmas[0]`;
  - the general cost rule: take `cost` from the `list_workflows` listing, quote `validate_workflow`'s `plan.estimate`, and price from the shape only a template with no `cost` (since dkackman/diffusers-workflow#1079; no per-template cost line).
- **Non-goals unchanged.** `refine-clip` still upsamples 2× with its fixed stage-two schedule and has
  no `strength` variable. `two-stage` has no `strength` variable either.
It is a **finding** if the template is missing from `shot`, if it lacks either trait or a cost, if any
ladder breaks the five rules above, if `strength`'s default isn't the middle index, if `refine-clip` or
`two-stage` gained a `strength`, or if the skill lacks any of the four lines.
cleanup: none (no job).
metrics: none.

### M-F092 — `refine-in-place` validates clean at its defaults, and on the trim route refuses off-grid `width`, `height` and `num_frames` at validate
source: tester, spec for #639 from #606's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F091. Free: validate only.
Setup: fixture `asset:refine/src-512x288.mp4`. Read N and the route from M-F091 steps 2–3; don't assume
either.
Steps:
1. `validate_workflow(name="templates/ltx2/refine-in-place", arguments={<its source-video variable>:
   "asset:refine/src-512x288.mp4"})`. The bare call, with the template's placeholder source, may be
   refused for want of a real asset; that is not a finding.
2. The same, with each of `strength` = 0, the middle index, and N-1.
3. **Trim route only:** step 1 with each of:
   - `width` 500;
   - `height` 300;
   - `num_frames` 120.
4. **Fit/restore route only:** the same three arguments, if the template still exposes `width`, `height`
   or `num_frames` on that route. Record which it exposes.
expected:
- Steps 1 and 2 are `valid: true`, with no error or warning. Each quotes a `plan.estimate`, and the
  estimates for the three strengths are the same or nearly so (the ladders all have three steps).
- Step 3: each is refused at validate, the message naming the variable and the `32*n+0` or
  `8*n+1, 9+` rule. Snapping with a warning, if the constraint declares `snap`, is acceptable instead;
  record which. No job is made.
- Step 4: where fit/restore picks the model size itself, those arguments are absent or have no effect.
  Neither is a finding; record which.
It is a **finding** if the defaults don't validate clean against a real asset, if the estimate swings
with `strength`, or if on the trim route an off-grid size or frame count passes validate silently.
cleanup: none (no job).
metrics: none.

### M-F093 — `refine-in-place` refuses `strength` N, −1 and 1.5 in the select step, naming the range, before any pipeline loads
source: tester, spec for #639 from #606's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F091. Free when refused at validate. Otherwise each is a job that must fail before
any model loads, so it costs seconds.
Setup: as M-F092. N is the candidate count from M-F091.
Steps: for each `strength` in **N** (one past the end), **−1**, **1.5** and **"1"** (a string), with the source
set as in M-F092 step 1:
1. `validate_workflow`.
2. If valid, `run_workflow(..., acknowledged_cost=true, wait_seconds=55)`, then `wait_for_job` to the end
   and `get_job_events`.
expected:
- N and −1 are refused, either at validate (a `strength` constraint) or as a failure of the `select` step.
  The message names the valid range (0..N-1, with N-1 as a number) and the value given. −1 must not
  wrap to the last ladder, the way Python indexing would.
- 1.5 is refused as not an integer, by the same route. It must not be truncated to 1.
- `"1"` is either refused as a non-integer or coerced to 1 and run as strength 1. Record which. Either is
  acceptable unless it is coerced silently while 1.5 is truncated.
- A refused job's events show no `LTX2RefinePipeline` or model load, and no download. The failure is
  the `select` step's (or an earlier step's) and finishes within 60 s.
It is a **finding** if any of N, −1 or 1.5 runs a ladder, if −1 selects the last ladder, if the message
lacks the range, or if a pipeline loads before the refusal.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for any job made.
metrics: none.

### M-F094 — `refine-in-place` refuses a silent source in `normalize_audio`, before any pipeline loads
source: tester, spec for #639 from #606's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F091. Free when refused at validate. Otherwise a job that fails in seconds.
Setup: fixture `asset:refine/src-512x288-silent.mp4`, or `asset:upscale/src-480x272-silent.mp4` (see
Fixtures; on the trim route use the 512×288 one so size isn't what refuses it).
Steps:
1. `validate_workflow(name="templates/ltx2/refine-in-place", arguments={<source variable>: <silent asset>})`.
2. If valid, `run_workflow(..., acknowledged_cost=true, wait_seconds=55)`, then `wait_for_job` and
   `get_job_events`.
expected:
- Refused at validate, or the job fails at `normalize_audio`, its first step. The message says the source
  has no audio (or is silent) and names the asset.
- No refine pipeline load and no download in the events. The job finishes within 60 s.
- No `final/` or `intermediate/` file is written.
It is a **finding** if a silent source is refined (with or without a soundtrack), or if the refusal comes
after the pipeline loads.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` if a job ran.
metrics: none.

### M-F095 — `refine-in-place` at strength 0, the middle and N-1: right size, the source's soundtrack, change rising with strength, run time flat
source: tester, spec for #639 from #606's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F091. Paid: three LTX refine jobs at 512×288, 121 frames. When N > 3, run the other
strengths too: the stage's intent is "each strength".
Setup: fixture `asset:refine/src-512x288.mp4`. Read N and the route from M-F091.
Steps:
1. Pin the source as M-F064 step 1 does (`get_gallery_metadata`, `get_output_audio`), and take
   `get_output_frames` on it at `frame:0`, `frame:60` and `frame:120`.
2. For each `strength` in 0, the middle index, N-1 (and every other index when N > 3), with `seed` 543:
   `run_workflow(name="templates/ltx2/refine-in-place", arguments={<source>:
   "asset:refine/src-512x288.mp4", "strength": s, "seed": 543}, acknowledged_cost=true, wait_seconds=55)`
   in workspace `regression-model-specific`. Then `wait_for_job` to the end, `get_job`, and
   `get_gallery_metadata` on each saved file.
3. `get_output_frames` at frames 0, 60 and 120 on each final file. Also `crop` one detailed region
   (faces, text or foliage) at frame 60 of the source and of each output.
4. `get_output_audio` on each final file. Run `assess_output` on each final file.
expected:
- Every job succeeds with no `audio_no_headroom` or `audio_clipped` warning.
- **Size.**
  - fit/restore route: every final reads as the **source's own size, 512×288**, 121 frames, 24 fps;
  - trim route: `width`×`height` at the defaults, with the default `num_frames`.
  It is never 2× the source.
- **Layout.** Per job, one `final/` file from `pair_audio` and the refine's picture in `intermediate/`.
- **Soundtrack is the source's**, as in M-F064: same sample rate and channels, duration within one frame,
  `peak_dbfs` ≤ −3.0, and a per-second envelope following the source's.
- **Same scene at every strength**: same subjects, positions and framing at frames 0, 60 and 120, motion
  in the same direction.
- **Change rises with strength.** Against the source's frames and crop:
  - strength 0's output is the closest (fine detail sharpened or cleaned, little reinterpreted);
  - N-1's is the farthest (texture and small detail visibly regenerated);
  - the middle sits between.
  Record a one-line description per strength. The order is the pass condition; the amount is not.
- **Run time is flat.** Every ladder has three steps, so each job's `started_at`→`finished_at` is
  within 20% of the median of the three (a cold first load excluded: rerun the first strength if it
  carried the model download or load).
It is a **finding** if any job fails, if a final's size differs from the route's expected size, if the
soundtrack is generated or headroom is lost, if the scene changes, if a lower strength changes the
picture more than a higher one, or if one strength's run time is more than 20% off the others'.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for every job. Keep the
fixture.
metrics: `latency` per job, condition `512x288-121f-s<strength>` (e.g. `-s0`, `-s2`), to
`regression-perf/M-F095.jsonl`. The first run seeds the file.

### M-F096 — the 768p guide section documents refine schedule (B): 5 points / 0.2 example, evaluations = `num_inference_steps − 1`, 2 points validates, and strengths 0.001 and 0.999 validate
source: tester, spec for #620 from #598's plan v4 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 + `upscale_h3_latents` + H3 refine (`refine_strength`, schedule (B)).
This case covers what plan v3/v4 changed. The plan-v2 claim that refine time doesn't scale with
`num_inference_steps` is superseded by D6; what is kept from plan v2 is the open-range boundary
arm in step 4.
Steps:
1. `list_guides`. Then `get_guide(<the guide holding it>, section="Promoting an H3 take to 768p in
   latent space")`.
2. `validate_workflow` the section's **first** JSON example as written (inline). Then do the same
   for the **refine** example, at its written values.
3. Validate the refine example again three times, each with only the refine step changed:
   `num_inference_steps: 2`, then `num_inference_steps: 6`, then `refine_strength: 0.4`.
4. Boundary arm: validate the refine example again with `refine_strength` 0.001 and 0.999.
expected:
- The section exists and no longer says "There is no refine pass" or anything like it.
- The first JSON example is still the upscale-only workflow (base → `upscale_h3_latents` → decode
  → `pair_audio`, no `refine_strength`). The refine example comes **after** it.
- The section still names `upscale_h3_latents`, `pair_audio`, `previous_result:base.videos` and
  `"fps": 24`.
- The refine example is base → `upscale_h3_latents` → an H3 step at 1344×768 with
  `latents: previous_result:up` (or whatever the upscale step is named), `refine_strength: 0.2`,
  `num_inference_steps: 5` and `hold_audio: previous_result:base.audio`.
- The cost note says refine runs `num_inference_steps − 1` evaluations, so 4 at the example's 5,
  so refine time scales with `num_inference_steps`. It does not say refine cost is independent of
  `num_inference_steps`.
- Where the section calls hold opt-in, it says refine uses hold to keep the base pass's own audio,
  and that this is a different case from lip sync to supplied audio.
- Both examples validate clean, and so do all three variants. `num_inference_steps: 2` is the
  smallest legal value (one evaluation).
- Boundary arm (step 4): both 0.001 and 0.999 are inside the open range and validate.
It is a **finding** if any of these:
- the "no refine pass" text remains;
- the refine example is the first JSON block, or has a different strength or step count from 0.2
  and 5;
- the cost note is missing or still says cost doesn't scale with `num_inference_steps`;
- either example or any variant fails validation (2 points is the boundary and must pass);
- 0.001 or 0.999 is refused.
cleanup: none (validation only).
metrics: none.

absorbs: M-F082 (merged 2026-11-26, suite review)
- M-F082: tester, spec for #620 from #598's plan v2 (claude-opus-5-5 via anthropic)

### M-F098 — refine schedule (B): 4 evaluations at 5 points and 5 at 6; strength 0.4 runs the same 4 and moves the picture further than 0.2; audio and composition kept
source: tester, spec for #620 from #598's plan v4 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 t2va at 960×544 + `upscale_h3_latents` + H3 refine at 1344×768.
This replaces M-F084's evaluation expectations. D6 reversed M-F084's "0.4 runs more evaluations
than 0.2" and "refine doesn't run `num_inference_steps`". Its audio and composition checks are
repeated here. Plan: σ₀ = `refine_strength`, then `num_inference_steps` shift-spaced points down to
0, which is `num_inference_steps − 1` evaluations. Only the generated rows are re-noised, seeded
from the step's generator.
Steps:
1. `save_workflow` M-F096's refine example as `m-f098-h3-refine`, with `num_frames` 124 and
   `seed` 42. Add these extra outputs:
   - the base's own mp4 with its audio;
   - an `ident` branch: `decode_h3_latents` on the upscale step's result, then `pair_audio` with
     the base audio. This is the upscale-only decode, as in M-F041.
   Make `refine_strength` and the refine step's `num_inference_steps` workflow variables
   (defaults 0.2 and 5), so the re-runs below only change arguments.
2. Run A: `run_workflow(name="m-f098-h3-refine", acknowledged_cost=true, wait_seconds=55)`, then
   `wait_for_job` until it is done.
3. `get_job_events` on run A. Count the refine step's denoise step-progress events and read its
   reported progress total. Use `get_job` for the step's duration.
4. Run B: same, with argument `num_inference_steps` 6. Run C: same, with `refine_strength` 0.4 at
   5 points. In both, the base and upscale steps should come from the step cache. Count
   evaluations as in step 3.
5. `get_output_frames` on A's refined mp4, C's refined mp4, `ident` and the base, at the same four
   moments, plus one `crop` on a detailed region. Compare audio with `get_output_audio` and
   `get_gallery_metadata`.
expected:
- All three jobs succeed. Every refined mp4 is 1344×768 with `frame_count` 124.
- **Evaluations:** A runs exactly **4** refine evaluations, B runs **5**, and C runs **4**. The
  refine step's progress total matches its count (N points report N−1 steps).
- B's refine duration is longer than A's (time scales with points). C's is within about 20% of A's.
- **Audio:** each refined mp4's audio is the base's track, with the same sound and level and a
  duration within one frame. It is not regenerated.
- **Composition at 0.2:** A keeps `ident`'s subject placement, pose, layout and motion direction,
  with equal or sharper detail and no colour cast or residual noise.
- **Strength moves further:** C is recognisably the same scene, but differs from `ident` more than
  A does (detail and texture visibly more regenerated in the crop). Record a one-line description
  of each.
It is a **finding** if any of these:
- a job fails, or a size or frame count differs;
- A ≠ 4, B ≠ 5 or C ≠ 4 evaluations, or the refine runs 0 evaluations (v2's bug) or the full
  schedule from σ 1;
- the audio differs from the base's (generated, shifted or missing);
- A changes the composition (a different picture);
- C is no further from `ident` than A, or C runs a different count from A.
cleanup: `delete_output(job_id=...)` for all three jobs; `delete_workflow("m-f098-h3-refine")`.
metrics: `latency_s`, `refine_s` and `refine_evals` per job, to `regression-perf/M-F098.jsonl`,
with conditions `124f-960x544-to-1344x768-p5-s0.2` (A), `…-p6-s0.2` (B) and `…-p5-s0.4` (C). The
first run seeds the file. Flag a reading more than 50% over the median.

### M-F100 — `prompts` passed down through a composing step gives each LTX chain segment its own line, spoken once; the chain's seam crossfade is recorded, assessed as intentional, and survives a re-pair with a bed
source: tester, found while running TESTER_TASK.agent.md (ep113; #652 is the template-level fix)
Needs LTX-2.5 (`Lightricks/LTX-2.5-Diffusers`) via `templates/ltx2/chained-segments`, about
1.5 min plus an 8 s task job. A consumer giving each segment its own dialogue line usually composes the template
from an inline workflow, so `prompts` (a list) travels as a `workflow:` step argument and the
segment image comes from `previous_result:`. Inline workflow, `id` `m-f100-chain`, `seed` 113:
step `last` = task `get_last_frame` with `video: "asset:qa-cast/ep112-episode.mp4"`, `result`
`{"content_type": "image/png", "save": false}`; step `chain` = `workflow: {"path":
"templates/ltx2/chained-segments", "arguments": {"image": "previous_result:last", "width": 512,
"height": 288, "num_frames": 49, "segments": 2, "seed": 113, "prompt": "A kitchen at night, two
people by an open freezer.", "prompts": ["A wiry woman in a mustard sweater vest and glasses
points at an empty pistachio ice cream tub and says quickly, \"You ate the whole thing,
Hal.\"", "A heavyset bald man in a gray flannel shirt shrugs, deadpan, and says, \"The freezer
did it.\""]}}`, `result` `{"content_type": "video/mp4", "subfolder": "final"}`.
`validate_workflow` it, then `run_workflow` with the bound acknowledgement. Then run
`templates/transcribe-audio` with `input_audio: "output:<the chain video>"` and read the text
with `get_output_text`. Run `assess_output(probe="analyze_seams")` on the chain video.
Keep the workflow at these two steps: a step after `chain` that reads `previous_result:chain`
fails today (#667).
Then the bed: `keep_output(name=<the chain video>, asset_name="regression/m-f101-chain.mp4")` in
the case's workspace, and run a second inline workflow, `id` `m-f101-bed`: `bed` = `loop_audio`
(`audio: "asset:uploads/qa-cast/room-bed.wav"`, `target_frames: 96`, `fps: 24`) → `mix` =
`mix_audio` (`audios: ["asset:regression/m-f101-chain.mp4", "previous_result:bed"]`, `gains:
[1, 4]`) → `norm` = `normalize_audio` (`peak_dbfs: -3`, `target_lufs: -16`, `limit: true`) →
`episode` = `pair_audio` (`video: "asset:regression/m-f101-chain.mp4"`, `audio:
"previous_result:norm"`, `fit: "video"`, `result` `{"content_type": "video/mp4", "subfolder":
"final"}`). The first three steps' `result` is `{"content_type": "audio/wav", "save": false}`.
expected:
- validate is clean, and the run succeeds. The chain video is 512×288, 24 fps, 96 frames
  (49 + 47 after the 2-frame trim), 48 kHz. Its manifest entry carries 2 `shots`, `segment 1`
  (49 f) and `segment 2` (47 f, `trim_frames: 2`, `crossfade_ms: 80.0`).
- The transcript holds "ate the whole thing" once and "freezer did it" once. Each line is
  spoken once, not repeated per segment.
- `analyze_seams`: seam 1 has `hard_cut: false` and `crossfade_ms: 80.0`, `findings: []`, and
  `rules_skipped` names `seam_hole` with reason "seam carries its own fade/crossfade" and
  `seams: [1]`. An audio dip at the seam is expected and is not a finding.
- The bed job succeeds. Its `episode` is 96 frames, 4.00 s, 48 kHz, integrated LUFS within 0.5 of
  −16. Its manifest `shots` repeat both segments with `trim_frames`/`crossfade_ms`, and
  `assess_output` reports no findings.
It is a **finding** if the trim/crossfade is missing from the chain's shots, if `seam_hole` fires on
the chain's own seam (or is skipped silently, not listed), if `pair_audio` drops the shots, if a line is missing, if either line appears twice (the composed `prompts`
was dropped and `prompt` repeated, #652), or if the validate verdict doesn't hold at run.
cleanup: `delete_output(job_id=…)` for the three jobs; `delete_asset("regression/m-f101-chain.mp4")`.
metrics: none.

absorbs: M-F101 (merged 2026-12-24, suite review; Don's ruling)
- M-F101: tester, found while running TESTER_TASK.agent.md (ep115; #660 verified the record)

### M-F102 — a `for_each` whose entries each compose an LTX chain of a different length runs as validated
source: tester, found while running TESTER_TASK.agent.md (ep119)
Needs LTX-2.5 via `templates/ltx2/chained-segments`, about 1.7 min. Inline workflow, `id`
`m-f102-scenes`, `seed` 119, `variables: {"scenes": []}`: step `last` = task `get_last_frame` with
`video: "asset:qa-cast/ep117-episode.mp4"`, `result` `{"content_type": "image/png", "save": false}`;
step `scene` = `for_each: "variable:scenes"`, `workflow: {"path": "templates/ltx2/chained-segments",
"arguments": {"image": "item:image", "segments": "item:segments", "prompts": "item:prompts",
"num_frames": "item:num_frames", "prompt": "A kitchen at night, two people by an open freezer.",
"width": 512, "height": 288, "seed": 119}}`, `result` `{"content_type": "video/mp4", "subfolder":
"intermediate"}`; step `episode` = task `concat_videos` with `videos: "gather:scene"`, `fps: 24`,
`match_levels: "rms"`, `match_levels_dbfs: -24`, `result` `{"content_type": "video/mp4",
"subfolder": "final"}`. Arguments: `scenes` = `[{"name": "accuse", "image": "previous_result:last",
"segments": 2, "num_frames": 33, "prompts": ["A wiry woman in a mustard sweater vest and glasses
holds up a spoon and says quickly, \"There is green on this spoon.\"", "A heavyset bald man in a
gray flannel shirt looks at the spoon and says flatly, \"Mint.\""]}, {"name": "deflect", "image":
"asset:qa-cast/hal-portrait.jpg", "segments": 1, "num_frames": 41, "prompts": ["A heavyset bald man
in a gray flannel shirt folds his arms and says flatly, \"I stand by mint.\""]}]`.
`validate_workflow` with those arguments, then `run_workflow` with the bound acknowledgement.
expected:
- validate is clean with `list_entries: {"scenes": 2}` and `steps: 4`; the run succeeds.
- Manifest: `scene@accuse` carries 2 shots (33 f, then 31 f with `trim_frames: 2`,
  `crossfade_ms: 80.0`), `scene@deflect` 1 shot of 41 f — each member got its own `segments`,
  `num_frames` and `prompts`, and the item-level `previous_result:last` resolved.
- `episode` is 512×288, 24 fps, 105 frames, 4.375 s, 48 kHz, with 3 shots and the inner
  trim/crossfade carried; the shot at frame 64 has `hard_cut: true`.
It is a **finding** if validate passes and the run fails, if a member takes another member's
(or the template default's) segment count, length or prompts, or if the join drops the inner
shots. Shot *names* are not asserted (#670).
cleanup: `delete_output(job_id=…)`.
metrics: none.

### M-F103 — a hot H3 shot that `dialogue-short`'s `match_levels` join consumes draws no shot warning
source: tester, verified in #671 (claude-opus-5-5 via anthropic)
This is the **video** counterpart of M-F021. It needs MiniMax H3 `ref2va` through
`templates/minimax/dialogue-short`, about 12 min. Until #671, a shot saved as the template's
`intermediate` and then re-levelled by the join's `match_levels` still got a
"`shot@deflect` … decodes at +1.70 dBFS … add a 'normalize_audio' step" warning. A template
caller has no step to put that `normalize_audio` ahead of. The first fix produced a false
"could not be re-measured" held prediction in its place.
`run_workflow(workflow_path="templates/minimax/dialogue-short", workspace=<suite workspace>,
arguments={...}, wait_seconds=55)`, with the arguments below. Use the bound acknowledgement.
- Top level: `character_a_voice: "asset:qa-cast/priya-voice.wav"`,
  `character_b_voice: "asset:qa-cast/hal-voice.wav"`, `seed: 120`, `audio_bleed_ms: 0`,
  `seam_fade_ms: 150`, `match_levels: "rms"`.
- `shots`: two entries, each with `num_frames: 124`, both in the order given.
- Each entry's `references` are `{reference_type: "variable:subject_reference_type",
  from_file: <portrait>}` and `{reference_type: "variable:voice_reference_type",
  from_file: <voice>}`.

The two `shots` entries:
1. `name: "accuse"`, portrait `asset:qa-cast/priya-portrait.jpg`, voice `…/priya-voice.wav`.
   `prompt`: `"subject_definitions:\n<Subject 1> is the wiry man in <Picture 1>, early 30s, short
   curly dark hair, glasses, mustard-yellow sweater vest over a white button-down
   shirt.\n\nsummary:\n[reference generation] In a cluttered 1990s office kitchen, <Subject 1>
   holds up an empty pistachio ice cream carton and speaks fast and clipped, voice <Audio 1>:
   \"Someone finished the pistachio, and the spoon is still warm.\" Medium close-up, static
   camera."`
2. `name: "deflect"`, portrait `asset:qa-cast/hal-portrait.jpg`, voice `…/hal-voice.wav`.
   `prompt`: `"subject_definitions:\n<Subject 1> is the heavyset man in <Picture 1>, mid 40s,
   shaved head, calm and heavy-lidded, open gray flannel shirt over a dark
   t-shirt.\n\nsummary:\n[reference generation] In the same cluttered 1990s office kitchen,
   <Subject 1> leans on the counter and says flatly, voice <Audio 1>: \"Spoons retain heat,
   Priya. It's science.\" Medium close-up, static camera."`

expected:
- The run succeeds and is rendered fresh, not `reused`. If the step cache served the shots,
  the post-write checks didn't run: delete that cache's run first, or say the case proved
  nothing.
- **Precondition.** `job.warnings` carries the join's own
  `episode: concat_videos: video 2 would clip at the rms target (… dBFS peak) - held to -0.5 dBFS`.
  That note is the evidence that `shot@deflect` came out hot. Without it, the case proved
  nothing; say so.
- No warning names a `shot@…` file: no "above full scale" / `audio_clipped`, and no
  "predicted to peak … could not be re-measured" / `audio_no_headroom`. Apart from that, the
  only entries are the two `draw_character_a`/`_b` "did not run" notes.

It is a **finding** if either `shot@` warning comes back, or if the advice names a step the
caller can't insert.
cleanup: `delete_output(job_id=…)`.
metrics: none.

### M-F113 — the H3 modular pipeline's signature still lists the hold, refine and guide inputs
source: tester, spec for #770 from #691's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 (`MiniMaxH3ModularPipeline`, the class behind every
`templates/minimax/*` t2va/fl2va/ref2va step).
#691 moves the dw blocks that add `hold_audio`, `refine_strength` and `guides` to the H3 pipeline
into new modules. Stage A only adds drift tests, and stage B splits the module. Neither may change
what a consumer sees. Free: no GPU.
Steps:
1. `get_pipeline_signature(name="MiniMaxH3ModularPipeline")`.
2. `get_pipeline_signature(name="MiniMaxAI/MiniMax-H3")` and
   `get_pipeline_signature(name="MiniMaxH3Pipeline")`. Both are names that don't resolve. They
   are here so a later change to that behaviour is noticed.
expected:
- (1) `parameters` holds each of these, `required: false`, with a non-empty `description`:
  - `hold_audio`, annotated as a `MiniMaxH3AudioReference`;
  - `refine_strength`, annotated `float`, whose description says it is a sigma in (0, 1);
  - `guides`, annotated `list`, whose description says `frame` is a multiple of 17.
- (1) also still lists `latents`, `audio_latents`, `num_frames`, `image`, `last_image` and
  `references`. Before #691, each of those parameters was present.
- (2) are refused errors, not a signature: today "Not Found" and "diffusers exports no class
  named 'MiniMaxH3Pipeline'". They must not be a traceback or a server path.
It is a **finding** if any of the three dw inputs is missing from (1), or loses its description.
That means the split dropped a block from the pipeline's composition.
cleanup: none.
metrics: none.

### M-F116 — `guides` refusals (more than 4 clips, frame not a multiple of 17) keep their exact messages
source: tester, spec for #771 from #691's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 t2va.
The guide rules are the third piece stage B moves, into `h3_guides`. The texts below were captured
on mini-ai on 2026-10-08, before the split. Free: no GPU.
Setup: `use_workspace("regression-model-specific")`, created if it is missing. Use M-F083 (absorbed M-F115)'s H3
carrier. `G` is `"asset:qa-guides/ep6-22f.mp4"`. That clip need not exist here: the count and
frame rules are checked before the asset. If it is absent, an accepted probe's only errors are
`Asset 'qa-guides/ep6-22f.mp4' not found …` at `guides[i].video`.
Probes, each passed as `"guides": [...]` on the carrier:
- (a) five clips: `{"video": G, "frame": f}` for f = 0, 17, 34, 51, 68;
- (b) four clips at 0, 17, 34, 51;
- (c) one clip at frame 10;
- (d) one clip at frame 1;
- (e) one clip at frame 16;
- (f) one clip at frame 18;
- (g) one clip at frame 17;
- (h) one clip at frame 0;
- (i) an empty list, `[]`.
Then `run_workflow(..., acknowledged_cost=true)` (a).
expected (messages verbatim):
- (a) `valid: false`, exactly one error, at `steps[0].pipeline.arguments.guides`:
  `guides takes at most 4 clips, got 5`.
- (b), (g) and (h) carry no count or frame error. They are `valid: true`, or invalid only by the
  asset-not-found errors above when the clip is absent.
- (c) `valid: false`, one error at `steps[0].pipeline.arguments.guides[0]`: `'frame' must be a
  multiple of 17 (a VAE chunk boundary, where a guide lines up with the generated frames), got 10
  - use 0 or 17`.
- (d), (e) and (f) give the same sentence with their own value after `got`. Each ends with a
  suggestion naming the multiples of 17 on either side. (f), captured before the split, ends
  verbatim `got 18 - use 17 or 34`. (d) and (e) both end `- use 0 or 17`.
- (i) `valid: true`, carrying only the carrier's no-`seed` step-cache warning and the inherited
  VRAM (`vram_config_differs`, #954) and cost (#797) warnings, none a guide error. The no-`seed`
  warning was captured before the split.
- `run_workflow` on (a) is refused with the same error and queues no job.
At #771's verification, also re-run M-F113 and C-F309's message arm. Both must pass unchanged.
It is a **finding** if a count or frame message changes wording or path, if 4 clips or a
multiple-of-17 frame is refused, or if a refused probe queues a job.
cleanup: `delete_output(job_id=…)` for any job that queued.
metrics: none.

### M-F118 — `vram_estimate` takes one guide key, `bytes_per_guide_voxel`: optional, ≥ 0, absent means unchanged, and the dropped keys are refused
source: tester, spec for #779 from #694's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 T2VA, via an inline copy of `templates/minimax/video-with-audio-768p`.
The schema case for plan v2's single key (it replaces M-F105, which named the dropped
`gb_per_guide`). Shaped like M-F048.
Free: `get_schema` and validate calls only.
Setup: `get_workflow("templates/minimax/video-with-audio-768p")` as **V**. Set its generating
step's `arguments.guides` to four 124-frame guides: `asset:qa-cast/ep6-cold-open.mp4` at frames 0,
51, 102 and 153. Set top-level arguments `{"width": 1344, "height": 768, "num_frames": 277}`. Then
set V's top-level `vram_estimate` per variant, starting from the template's own estimate with
`bytes_per_guide_voxel` removed:
- a. key absent;
- b. `bytes_per_guide_voxel: 0`;
- c. `bytes_per_guide_voxel: 28.71`;
- d. `bytes_per_guide_voxel: -1`;
- e. `bytes_per_guide_voxel: "28.71"`, a string;
- f. `bytes_per_guide_voxel: null`;
- g. a dropped key from plan v1, `gb_per_guide: 0.2`, alongside c's key;
- h. another dropped key, `gb_per_guide_audio: 0.1`, alongside c's key.
Also build **V0**: V with no `guides` key, with variant a's estimate.
Steps: `get_schema(section=…)` for the section holding `vram_estimate`. Then one
`validate_workflow(workflow=…, workspace="regression-model-specific")` on V0 and on each variant.
expected:
- The schema lists `bytes_per_guide_voxel` as an optional number with minimum 0. It lists no
  `gb_per_guide` or `gb_per_guide_audio`, and `vram_estimate` still has
  `additionalProperties: false`.
- a and b give the same verdict as V0. Any VRAM message gives the same GB as V0's: four guides add
  nothing when the key is absent or 0.
- c is `valid: false`, with a VRAM error naming 4 guides. Its projection exceeds a's by the guide
  term, 28.71 × 4 × 124 × 1344 × 768 B, which is 13.69 GiB (14.70 GB) in the message's unit, to
  0.1. If a and V0 quote no GB because they are under the card, check c's GB against the
  template's formula plus that term instead.
- d is `valid: false`, with an error naming the key and its minimum. e and f are type errors
  naming the key.
- g and h are refused as unknown keys. The dropped keys must not be silently accepted.
It is a **finding** if a negative, a string or null is accepted, if absent and 0 differ, or if a
dropped key validates.
cleanup: none.
metrics: none.

### M-F119 — a copied H3 t2va with no estimate warns, naming its guides, once 4 × 124 guides push it past the card; 1 × 22 stays clean
source: tester, spec for #779 from #694's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 T2VA, via **NT768**: `templates/minimax/video-with-audio-768p` copied
inline with its top-level `vram_estimate` and `cost` deleted, as in M-F049/M-F051. It inherits the
template's estimate, including `bytes_per_guide_voxel`.
Plan v2's first acceptance line. A custom guided t2va at the largest canvas, at a length that is
clean with no guides, gets a `vram_projection_inherited` **warning**, never an error.
Free: validate calls only. Every step uses
`arguments={"width": 1344, "height": 768, "num_frames": N}`, where **N** is the largest 17n+5 at
which the declared template is clean at 1344×768 with no guides (260 on 2026-10-08, under the
23.6 GB ceiling #676 holds a 3090 to; 277 at M-F026's 2026-09-21 calibration). Step 2 alone
runs at `"num_frames": 226`. Set the generating step's `arguments.guides` per step:
1. no `guides` key;
2. `[{"video": "asset:qa-guides/ep6-22f.mp4", "frame": 0}]`;
3. four 124-frame guides, `asset:qa-cast/ep6-cold-open.mp4` at frames 0, 34, 85 and 136;
4. as 3, with `"audio": true` on every guide;
5. `[{"video": null, "frame": 0}]` plus step 3's four guides minus the last. This is the
   null-video edge the plan drops "as references are".
expected:
- Step 1 is `valid: true` with no inherited-ceiling warning. If it warns, N has moved: use the
  largest clean 17n+5 throughout, and note it.
- Step 2 is `valid: true` with no inherited-ceiling warning. The guide term adds 0.61 GiB
  (0.65 GB); at 226 the total is about 23.1 GB, about 0.9 GB under 24.
- Step 3 is **`valid: true`** with exactly one `vram_projection_inherited` warning, which:
  - names a `templates/minimax/*` template whose pipeline and `vram_estimate` equal
    `video-with-audio-768p`'s (today `shots-batch`; check with `get_workflow`);
  - gives a projected GB over 24;
  - names the guides with their frame counts in the formula, e.g. "4 guides (124+124+124+124
    frames)".
  Its GB is the template's plain projection at 1344×768×N plus 13.69 GiB (14.70 GB), in the
  message's unit, to 0.1.
- Step 4 gives the same warning and GB as step 3. Plan v2 has no guide-audio term.
- Step 5 either:
  - is refused by the guides validation, with the existing message for a missing `video`; or
  - is accepted, and charges 3 guides (it names "3 guides", not 4), with the null entry costing
    nothing.
It is a **finding** if:
- step 3 is an error, since an inherited ceiling is never one;
- step 3 is silent;
- the warning doesn't count the guides or their frames;
- `"audio": true` changes the GB;
- a null-video guide is charged;
- step 1 or step 2 warns while the arithmetic puts it under the card.
cleanup: none.
metrics: none.

### M-F120 — the guide term charges each clip's snapped, probed length and scales with the canvas; a declared template refuses
source: tester, spec for #779 from #694's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 T2VA, via `templates/minimax/video-with-audio` (960×544) and
`templates/minimax/video-with-audio-768p` (1344×768), both with declared estimates. **NT** and
**NT768** are their inline copies with `vram_estimate` and `cost` deleted.
Plan v2 charges `bytes_per_guide_voxel` × Σ over guides of (probed, snapped frames × width ×
height). The probe runs at validate, at run and at admission, and all three answer the same.
Free: validate calls only. Read both templates' `vram_estimate` with `get_workflow` first. Each
step keeps the stated workflow's estimate (or lack of one) and sets the generating step's
`guides`:
1. NT768 at 1344×768×N (N as M-F119 defines it) with three cold-open 124-frame guides (frames 0,
   34 and 85) plus one more at frame 136:
   - a. `asset:qa-guides/ep6-22f.mp4`;
   - b. `asset:qa-guides/ep6-30f.mp4`, which snaps to 22 with today's snap warning.
2. NT at 960×544 with step 3 of M-F119's four 124-frame guides, at the largest clean 17n+5
   `num_frames` that has no guides (try 345 first, the template's maximum).
3. `video-with-audio-768p` itself (declared) at 1344×768×N with M-F119 step 3's four guides.
4. `video-with-audio-768p` at 1344×768×N with no guides.
expected:
- 1a and 1b each give one inherited warning with the **same** GB, the plain projection plus 28.71
  × (3 × 124 + 22) × 1344 × 768 B, which is 10.87 GiB (11.68 GB) more. The 30-frame clip is
  charged as 22, not 30, and the formula shows "124+124+124+22".
- Step 2's guide term is 28.71 × 4 × 124 × 960 × 544 B, which is 6.93 GiB (7.44 GB). That is
  (960 × 544)/(1344 × 768) = 0.506 of M-F119 step 3's. If step 2 is under the card, so that no
  GB is quoted, record "under the card at 960×544". That agrees with the plan's statement that
  the gap bites at 768p. The finding is only a warning the arithmetic contradicts.
- Step 3 is **`valid: false`**, with an error, not a warning, because the estimate is declared.
  The error names 4 guides and their frames, and its GB equals M-F119 step 3's to 0.1.
- Step 4 is `valid: true` with no VRAM error. The plain declared projection is unchanged by the
  feature.
It is a **finding** if:
- a raw (unsnapped) length is charged;
- the guide term ignores the canvas;
- a declared template gives only a warning;
- a quoted GB disagrees with the template's own terms;
- the formula shows guide frames that don't match the clips.
cleanup: none.
metrics: none.

### M-F121 — a guide nothing can probe at validate is charged at `num_frames`, and the message says "worst case"
source: tester, spec for #779 from #694's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 T2VA, via an inline two-step workflow.
Plan v2: "A clip that cannot be probed (a `previous_result:` value, an unreadable header) is charged
at the step's own `num_frames`." Don chose the probe (Q1), so only an unprobeable clip gets the
worst case.
Free: validate calls only.
Setup: build **PR**, a two-step workflow:
- `clip`: `loop_frames(video="asset:qa-cast/ep6-cold-open.mp4", num_frames=22)`;
- `gen`: `templates/minimax/video-with-audio-768p`'s generating step, with `guides:
  [{"video": "previous_result:clip", "frame": 0}]`.
Keep the template's `vram_estimate` and `cost`. Build **PR-NT**, the same with both deleted.
Build **PR3**, PR with three more cold-open 124-frame guides at frames 34, 85 and 136. Build
**PR3-124**, PR with three `asset:qa-guides/ep6-22f.mp4` guides at frames 34, 68 and 102 instead
(a 124-frame clip fits a 124-frame run only at frame 0).
Steps: `validate_workflow` at `arguments={"width": 1344, "height": 768, "num_frames": N}` (N as
M-F119 defines it) on PR, PR-NT and PR3, then on PR and PR3-124 at `num_frames` 124.
expected:
- At N, the `previous_result:` guide is charged as N frames, not 22, since the clip doesn't
  exist at validate. Its term is 28.71 × N × 1344 × 768 B (7.18 GiB, 7.70 GB at 260):
  - if PR's total goes over 24, PR is `valid: false`. The error says the guide was charged at the
    worst case (`num_frames`), and its GB is the plain projection plus that term;
  - PR-NT gives the same GB as a `vram_projection_inherited` warning, never an error;
  - PR3 is `valid: false`, naming 4 guides as N+124+124+124 frames, with "worst case" still
    stated.
  If PR is under the card at N (no message), PR3 still must carry the worst-case wording.
- At 124, the guide is charged at 124 frames. PR3-124 is charged 124+22+22+22: it refuses or
  passes exactly as the arithmetic says, and any message says worst case.
It is a **finding** if:
- the unprobeable guide is charged at 0, or dropped;
- it is charged at 22 (the validator can't know that without the clip);
- a message carrying it doesn't say worst case;
- PR-NT errors.
cleanup: none.
metrics: none.

### M-F122 — `chained-segments` gains a cost and an estimate, and its chain guide is counted: 3 own guides plus the carry are refused before a job exists
source: tester, spec for #779 from #694's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 FL2VA, via `templates/minimax/chained-segments`. On 2026-10-08 its
variables are `segments` 3, `continuity` `"last_frame"`, `guide_frames` 22, 960×544, `num_frames`
124 (constraint 124–345, 17n+5), with no `vram_estimate` and a null `cost` (the `continuity` default became `"guide"` with #1202; the steps
below pass `continuity` themselves). Plan v2 (Q3) gives it
both: the H3 t2va numbers plus `bytes_per_guide_voxel`. A `continuity: "guide"` chain counts its
carried clip as one more guide, at `guide_frames` frames.
Free: validate calls and refused `run_workflow` calls only. If a run is accepted, `cancel_job`
it at once and record the finding.
Setup: save **CS3**, the template's document with `guides` on its generating step: three
`asset:qa-cast/ep6-cold-open.mp4` guides at frames 51, 153 and 221 (221 + 124 = 345). Save
**CS1**, the same with only the frame-51 guide. Both use
`arguments={"continuity": "guide", "guide_frames": 39, "num_frames": 345}`, the template's
largest allowed frames.
Guide terms at 960×544 (×1.976 at 1344×768):
- CS3 with the carry, 3 × 124 + 39: 5.74 GiB (6.16 GB);
- CS3 without the carry: 5.19 GiB (5.58 GB);
- CS1 with the carry, 124 + 39: 2.28 GiB (2.44 GB).
Steps:
1. `get_workflow("templates/minimax/chained-segments")` and `list_workflows(shape="shot")`, or
   whichever shape lists it.
2. `list_jobs`, noting the newest id.
3. `validate_workflow` on CS3, then on CS1.
4. Without validating first, `run_workflow` on CS3 with the same arguments,
   `acknowledged_cost=true`, `wait_seconds=0`. Then `list_jobs`.
5. `validate_workflow` on CS3 with `"continuity": "last_frame"` (no chain guide).
6. Only if CS3 validated in step 3: repeat steps 3–5 at `"width": 1344, "height": 768`.
expected:
- (1) The template has a top-level `vram_estimate` carrying `bytes_per_guide_voxel: 28.71`, and
  `list_workflows` shows a non-null `cost` for it. It still validates at its defaults (M-F123).
- (3) CS3 is **`valid: false`**. The error names **4 guides**, 3 plus the chain's 39-frame carry,
  with their frames, e.g. "4 guides (124+124+124+39 frames)". Its GB is over 24 and equals the
  template's formula plus the guide term above, to 0.1. CS1 is `valid: true` with no VRAM error.
- (4) `run_workflow` refuses CS3, either in M-F046's shape (`status: failed`, `run_id: null`) or
  as a tool error, with the same GB as validate. `list_jobs` shows no new job. This is the run-time probe agreeing
  with validate.
- (5) The `last_frame` chain charges 3 guides, not 4. Its message, if any, says "3 guides".
- (6) Reached only if the plan's refusal did not happen at 960×544. At 1344×768, steps 3–4 must
  refuse with the same checks.
It is a **finding** if:
- the template still lacks an estimate or a cost;
- the chain guide isn't counted under `"guide"`, or is counted under `"last_frame"`;
- validate and run disagree;
- a job is created;
- CS3 validates at both canvases, since the plan promised a refusal;
- CS1 is refused.
cleanup: `delete_workflow` on CS3 and CS1 if saved by name, and `cancel_job` and
`delete_output(job_id=…)` on any accepted run.
metrics: none.
amended: 2026-11-26, suite review: the background note says the `continuity` default has been `"guide"` since #1202 (verified 2026-11-07); no step or expectation changed

### M-F123 — every H3 template still validates at its defaults with no VRAM or adapter error; t2va/fl2va estimates carry `bytes_per_guide_voxel` equal to their `bytes_per_voxel`, ref2va ones don't; the Ref2VA templates declare the per-reference term, and the LTX ceiling is untouched
source: tester, spec for #779 from #694's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: every `templates/minimax/*` template, every other catalog workflow on
`MiniMaxAI/MiniMax-H3`, plus LTX-2.5 `templates/ltx2/text-to-video`.
The plan's catalog promise, in one sweep with the per-reference arm and the adapter arm below.
Replaces M-F110, which named the dropped `gb_per_guide`.
Per-reference arm (#479's plan v1): the plan gives `vram_estimate` blocks to `dialogue-short`,
`music-video` and `composable-references`, which had none, and to `reference-to-video`, which it
recalibrates. It leaves the T2VA/FL2VA templates as they were. A tighter ceiling that refuses a
template's own defaults would break the catalog.
Adapter arm (#870's plan v1): #888 makes the partition check stricter wherever the catalog decides
an adapter. A template that ships a catalogued LoRA by default on the wrong partition would now
fail to validate. The plan's item 8 requires every catalog template to stay clean.
Free: `list_workflows`, `get_workflow` and validate calls only.
Setup: `use_workspace("regression-model-specific")`.
Steps:
1. For each `templates/minimax/*` name `list_workflows` lists under any shape (`list_workflows()`,
   and collect every one): `get_workflow`, then `validate_workflow(name,
   workspace="regression-model-specific")` with no arguments. Note each H3 step's
   `from_pretrained_arguments.workflow` (`t2va`, `fl2va` or `ref2va`).
2. Per-reference arm: read the `get_workflow` results for `templates/minimax/reference-to-video`,
   `dialogue-short`, `music-video` and `composable-references`, and for
   `templates/minimax/video-with-audio` and `templates/minimax/video-with-audio-768p`.
3. LTX arm: `validate_workflow(name="templates/ltx2/text-to-video", arguments={"num_frames": 900})`
   and `arguments={"num_frames": 121}`.
4. Adapter arm: `list_workflows(shape="shot")` and `list_workflows(shape="sequence")`, plus any
   other shape whose entries use `MiniMaxAI/MiniMax-H3` (`list_workflows(include_models=true)`
   names each entry's model). Collect every `templates/…` entry on H3. `validate_workflow(name=…)`
   each one with no arguments, or only with the required input-media arguments it names (step 1's
   no-argument result serves for an entry already validated there). Use
   `asset:qa-cast/priya-portrait.jpg` for an image if this server has it; otherwise use any image
   asset uploaded for the case.
expected:
- Every H3 template (one with a MiniMax-H3 step) is `valid: true` at its defaults, with no VRAM
  error. That includes
  `chained-segments`. Existing unrelated warnings, such as no seed, are fine.
- Every template with a `vram_estimate` whose H3 step is `t2va` or `fl2va` has
  `bytes_per_guide_voxel`, equal to that estimate's `bytes_per_voxel` (28.71 today). That includes
  `chained-segments`. The one exception is `templates/minimax/repair-segment` (fl2va): its guides
  are cut at run time, so it has no `bytes_per_guide_voxel` and folds their frames into
  `bytes_per_voxel` 42.84 (= 28.71 * (124 + 22 + 39) / 124), as its `reason` says (#1169, #1804).
- No estimate in the catalog has `gb_per_guide` or `gb_per_guide_audio`.
- No template whose only H3 step is `ref2va` carries `bytes_per_guide_voxel`, since guides are
  refused there.
- Every template uses no guides at its defaults, so each projects exactly what it did before. Each
  default-argument projection that M-F043–M-F054 pin is unchanged.
- Per-reference arm (step 2): `reference-to-video`, `dialogue-short`, `music-video` and
  `composable-references` all four carry a `vram_estimate` with a `gb_per_reference` (1.0 at the
  plan v1 calibration) and `voxel_variables` covering width, height and num_frames.
  `composable-references` counts its `motion` video reference like any other.
- Per-reference arm (step 2), `video-with-audio` and `video-with-audio-768p`: the T2VA templates'
  `vram_estimate` is unchanged from before #479. Per M-F026 that means no `gb_per_reference` is
  required, and on a 3090 the 768p breakpoint is between 260 and 277 frames (checked against the
  card's 23.6 GB, #900).
- LTX arm (step 3): 900 frames is still `valid: false`, with the two co-reported errors M-F022
  pins. 121 is still `valid: true`.
- Adapter arm (step 4): every template returns no error whose path ends in `weight_name` or
  `lora_weight_name`, and no message naming `transformer`/`transformer_ref` or a catalog entry as
  a refusal.
- Adapter arm: a template whose default `loras` entry is catalogued for its own workflow (e.g. a
  turbo on t2va/fl2va) carries no "names neither" warning for it.
- Adapter arm: errors unrelated to adapters (a missing input, a hardware gate on this server) are
  recorded but are not this arm's.
It is a **finding** if a template no longer validates at its defaults, if a t2va/fl2va estimate
lacks the key or differs from its `bytes_per_voxel`, if a ref2va estimate has it, or if a dropped
key appears; if one of the four per-reference templates lacks the per-reference term, or if the
T2VA or LTX ceilings moved; or if any template is refused on its default adapter.
cleanup: delete any asset uploaded for step 4; otherwise none.
metrics: none.

absorbs: M-F047, M-F147 (merged 2026-11-26, suite review)
- M-F047: tester, spec for #501 from #479's plan v1 (claude-opus-5-5 via anthropic)
- M-F147: tester, spec for #888 from #870's plan v1 (claude-opus-5-5 via anthropic)

### M-F124 — the guide and the minimax-h3 skill state the guide term and that the 4-guide limit is checked against the card
source: tester, spec for #779 from #694's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: docs only: the served `WORKFLOW_GUIDE.md` and the dw plugin's `minimax-h3` skill.
The ARCHITECTURE row and the proposal record aren't served, so they are not checked here.
Replaces M-F111.
Free.
Steps:
1. `list_guides()`. Then `get_guide("workflows", section=…)` for the section holding the
   `vram_estimate` formula, and for the section holding "H3: holding a clip with `guides`".
2. Load the `minimax-h3` skill.
expected:
- (1) The formula text gives the guide term as `bytes_per_guide_voxel` × Σ(snapped guide frames) ×
  width × height. It also says:
  - an absent key adds nothing;
  - each guide's length is probed, and a `previous_result:` (or unprobeable) guide is charged at
    `num_frames`;
  - a `continuity: "guide"` chain counts as one more guide;
  - a declared estimate refuses, while an inherited one warns.
  It names no `gb_per_guide`. The guides section's line on the limit of 4 no longer calls it "a
  VRAM limit" that nothing checks: it says each guide is checked against the card's projection.
- (2) The skill's guides line says the ceiling drops with each guide and its length, as it says
  for references.
- Every key and example in that text validates when pasted into `validate_workflow`.
It is a **finding** if either text still describes the guide limit as purely a count, or names a
key the schema refuses.
cleanup: none.
metrics: none.

### M-F125 — the largest guided combination the catalog allows on 24 GB is flagged before any GPU time
source: tester, spec for #779 from #694's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 T2VA, via `templates/minimax/video-with-audio-768p`.
#694's own acceptance: validate passes, then the card OOMs. The largest combination is:
- 1344×768;
- the template's largest `num_frames` that validates with no guides;
- 4 guides at the longest length the guides section allows, with `"audio": true`.
Replaces M-F112.
Free for the required part. The optional confirmation is **paid**: one H3 run, about 10 min.
Setup: read the longest guide length from the guides section (`get_guide`). If it exceeds 124,
make that clip CPU-only as in the Fixtures section's `m-guide-clips` recipe, with
`loop_frames(video="asset:qa-cast/ep6-cold-open.mp4", num_frames=<that length>)`, and use it in
place of the cold open. Delete it after.
Steps:
1. Find the largest 17n+5 `num_frames` at which the template is `valid: true` at 1344×768 with
   no guides (260 on 2026-10-08).
2. Validate the template copy (estimate kept) at that length with the 4 longest guides, `"audio":
   true`, at frames 0, 34, 85 and 136 (or the earliest multiples of 17 that fit).
3. Validate the same with the estimate and cost deleted.
4. Optional, only when a curator or Don asks for OOM evidence: `run_workflow` step 3's workflow
   with `acknowledged_cost=true`.
expected:
- (2) `valid: false`, with a VRAM error naming the 4 guides and a GB over 24. No job is queued.
- (3) `valid: true`, with a `vram_projection_inherited` warning giving the same GB.
- (4) If run, it fails with a CUDA out-of-memory error. That confirms the projection is on the
  right side of the card. A clean finish means the 28.71 B term over-charges guides at this point.
  File that with the job id; it is the over-refusal risk the plan names.
It is a **finding** if (2) validates, or (3) is silent.
cleanup: `delete_output(job_id=…)` on any optional run and on the clip job, plus `delete_asset`
for any clip made in setup.
metrics: none.

### M-F126 — `music-video` with a supplied `song` pairs the pieces each shot sang, not the song from 0
source: tester, verified in #788 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3 ref2va shots, via `templates/minimax/music-video` with `song` set to an
asset (no Music 3 generation). Before #788 the cut was paired with the song from frame 0, whatever
`start_frame` each shot sang at, so shots that sang 5.17–15.5 s carried 0–10.33 s of song. That was
`succeeded` with `warnings: []`. The soundtrack comes from slicing the asset, so it doesn't depend on
the shots' seed.
**Paid**: one run at reduced size, about 4–5 min on a 3090, plus a CPU-only reference job.
Steps:
1. `run_workflow("templates/minimax/music-video")` in a `qa-` or the suite's workspace with
   `song: "asset:qa-cast/ep15-song.mp3"`,
   `singer_reference: {"reference_type": "variable:image_reference_type", "from_file": "asset:qa-cast/hal-portrait.jpg"}`,
   `seed: 152`, `width: 512`, `height: 288` (multiples of 32; see #789), `num_inference_steps: 4`.
   Use two `shots`, each `num_frames: 124`, `lead_frames: 0`, `cut_frames: 124`: the first at
   `start_frame: 124`, the second at `start_frame: 248`.
2. Run an inline reference workflow with `slice_audio(audio="asset:qa-cast/ep15-song.mp3",
   sample_rate=44100, start_frame=124, lead_frames=0, num_frames=248, fps=24)` →
   `normalize_audio(peak_dbfs=-3, sample_rate=44100)`. Add the same pair with `start_frame: 0`.
   Save both as `audio/wav`.
3. `get_gallery_metadata(envelope=true)` on the run's final output and on both references.
expected:
- (1) `succeeded`, with no `pair_audio: 'fit' trimmed …` warning. `get_job_workflow` shows the song
  sliced per shot at `item:start_frame` for `item:cut_frames`, joined, then normalized and paired.
- (3) The final's per-second RMS tracks the **start_frame 124** reference within about 0.3 dB in
  every window. In #788's verify the gap was ≤ 0.13 dB, and integrated LUFS was -17.93 vs -17.86.
  Against the **start_frame 0** reference it differs by several dB in most windows (up to 5.6 dB).
It is a **finding** if the final tracks the frame-0 reference instead, or if a trim warning returns.
cleanup: `delete_output(job_id=…)` on both jobs.
metrics: none.

### M-F128 — on lem the H3 quantized cache is on and every `quantized_cache` event is well-formed; SDNQ components are cached on a miss and loaded from cache on the next run, with the same output; a skipped save is never a failed job
source: tester, spec for #826 from #815's plan v3 (claude-opus-5-5 via anthropic)
Runs on lem only (`get_server_info` → `device: "cuda"`). Skip it on another target, as not a failure.
Runs only with the cache on: the opt-in arm on run 1 below decides. If that arm finds the cache off, stop
after run 1 and skip the rest as environment, not failure.
Model/pipeline: MiniMax H3 t2va (`templates/minimax/video-with-audio`). Its SDNQ components are
`transformer`, `text_encoder` and `vae`.
#815 caches each SDNQ-quantized component on disk under the cache root (`DW_QUANTIZED_CACHE_DIR`, default `$HF_HOME/dw-quantized`). Every load emits a
`quantized_cache` job event, `{component, result: hit|miss|saved|skipped, reason?, seconds, bytes}`. A
miss quantizes and then saves the component, and a later identical load is a hit. The cache stores the
component before pruning, LoRA and offload, so the output must not change.
Plan v4 makes the cache opt-in, and lem opts in through its `.env` when stage A deploys. Every other on-lem
cache case (M-F129–M-F133, M-F135–M-F137) assumes the cache is on. This case's run 1 checks that first, so a
missing opt-in shows up as one environment report instead of eight engine failures. It also pins the event
vocabulary v4 defines. The result is `hit`, `miss`, `saved` or `skipped`. The reasons are `low_disk`,
`unpinned_snapshot`, `local_path`, `save_failed: <errno>`, `unsupported` and
`already saved by another worker`.
Short run, used here and by M-F129–M-F131 and M-F135: `arguments={"width": 480, "height": 288,
"num_frames": 124, "num_inference_steps": 4, "seed": 42}`.
Steps:
1. `clear_memory`. Then `run_workflow("templates/minimax/video-with-audio", arguments=<short run>,
   acknowledged_cost=true, wait_seconds=55)`, and `wait_for_job` until it's done (run 1).
2. `get_job_events(job_id=<run 1>, kinds=["quantized_cache"])`. Apply the opt-in arm now. Note the
   loading-phase duration: the `at` of the phase event after `loading`, minus the `at` of the `loading`
   phase event.
3. `clear_memory`. Then run the same call again (run 2) and read the same events and loading duration.
   (Run 2 is also the rerun the skip arm needs when run 1 shows any `skipped` for a component.)
4. `clear_memory`. Then run the same call once more (run 3, the determinism control).
5. Compare outputs with `get_output_frames` (frames 0, 62 and 123) and `get_output_audio`. Compare
   run 2 with run 3 (control: hit vs hit), then run 1 with run 2.
expected:
- **Opt-in arm:** run 1 has at least one `quantized_cache` event for each of `transformer`, `text_encoder`
  and `vae`. If it has **none**, lem isn't opted in. Report that as an environment problem on #815 or #826
  for Don (lem's `.env` lacks `DW_QUANTIZED_CACHE=1`), not as an engine regression. Skip the rest of this
  case, M-F129–M-F133 and M-F135–M-F137 for this pass. Only a component of the three having no event,
  while the others do, is a finding.
- **Shape arm (every run):** every event has `component`, `result` and `seconds` (≥ 0). `result` is one of
  the four values. A `saved` or `hit` event has `bytes` > 0. A `skipped` event has a non-empty `reason`
  from the list above, where `save_failed:` is followed by an errno name or number.
- **Order arm (every run):** for each component, the events are exactly one of these:
  - `hit`;
  - `miss`, then `saved`;
  - `miss`, then `skipped`.
  Never `hit` together with `saved`.
- Run 1 on a server that has never loaded this key:
  - each of the three components has a `miss` event, then a `saved` event;
  - the `saved` event has `bytes` > 0 and `seconds` ≥ 0.
- Run 1 on a later pass, once entries exist: three `hit` events. That is also the check that entries
  survive a server restart. Any deploy since the previous pass restarted the server, and the plan's start
  sweep must keep entries whose four versions (sdnq, diffusers, transformers, torch) still match. A `miss`
  in that case is a finding unless one of those versions changed (`get_diffusers_state`).
- Run 2: a `hit` for all three components and no `miss` or `saved`, and the job succeeds.
- Run 2's loading duration is shorter than run 1's when run 1 missed. Report both numbers in the result,
  plus the pre-cache baseline that #825 (stage 0) recorded.
- If run 2 and run 3 are identical, the card is deterministic:
  - frames at the same index look identical to the eye;
  - the audio has the same duration and the same content.
  In that case, any visible difference between run 1 and run 2 is a finding. If the control pair itself
  differs, record that, and judge run 1 against run 2 only for "same scene, same composition".
- No job fails because of the cache. Not even an error-level event names it.
- **Skip arm — a skip never fails a job.** The job succeeds whatever the events say.
- **Skip arm — the stock H3 template on lem never skips for `unpinned_snapshot` or `local_path`.** Its
  components come from hub repos whose snapshots are complete on lem, since earlier H3 runs used them.
  Plan v4 names this as the risk it would revise the rule for.
- **Skip arm — `low_disk` is environment, not an engine fault.** lem's `$HF_HOME` volume is shared with
  model downloads and has been full before. Record a `low_disk` skip on the issue as an environment note.
  In run 2 after it, that component shows `miss` again (or `miss` then `saved` if space was freed), never
  `hit`. A skipped save leaves no entry behind, and no half-written one either. The miss→saved expectation
  above can't be met on a pass where `low_disk` fires: if a component's run-1 events are `miss` then
  `skipped` with `reason: low_disk`, report its miss→saved expectation, and the run-2 hit and loading
  comparison that depend on it, as blocked by environment, not failed.
It is a **finding** if:
- run 2 shows a `miss` for a component that run 1 saved;
- any `quantized_cache` event lacks `component`, `result` or `seconds`;
- a `saved` event lacks `bytes`;
- a hit run's output differs from a miss run's on a deterministic card;
- an event lacks a field, has a result outside the four, or is a `skipped` with an empty or unlisted reason;
- a component's events are out of the orders above;
- a job fails or has an error-level event naming the cache;
- the stock template skips with `unpinned_snapshot` or `local_path`;
- a component that was skipped in run 1 shows `hit` in run 2.
On a later pass, where run 1 already hits, the miss→saved half is still covered by M-F129's first run
of its saved copy (which is cold until it has run once).
cleanup: `delete_output(job_id=…)` on all three jobs (on each job that ran, if the opt-in arm stopped the
case early). A consumer can't remove cache entries, and they are meant to persist.
metrics: `loading_seconds` per run, with condition `miss` or `hit` (the loading-phase duration from step 2).

absorbs: M-F140 (merged 2026-11-26, suite review)
- M-F140: tester, spec for #826 from #815's plan v4 (claude-opus-5-5 via anthropic)

### M-F129 — changing only the H3 text encoder's `weights_dtype` misses that component and hits the other two
source: tester, spec for #826 from #815's plan v3 (claude-opus-5-5 via anthropic)
Runs only with the cache on (M-F128 (absorbed M-F140)'s opt-in check passed this pass) and M-F128's save not blocked by `low_disk` (M-F135's, for the LTX cases); otherwise skip as environment, not failure.
Model/pipeline: MiniMax H3 t2va (`templates/minimax/video-with-audio`).
`weights_dtype` is part of the cache key, and each component has its own key. The template's single
`weights_dtype` variable feeds both the transformer and the text encoder, so a template argument can't
change only one of them. This case uses a saved copy instead.
Setup:
1. `get_workflow("templates/minimax/video-with-audio")`. In
   `load_components.quantization_config`, set only the `text_encoder` entry's `weights_dtype` from
   `variable:weights_dtype` to the literal `"{int8}"`. Leave everything else as it is.
2. `save_workflow` it as `m-qcache-te-int8` in the `regression-model-specific` workspace.
3. `validate_workflow(name="m-qcache-te-int8", arguments=<M-F128 short run>)` must come back clean.
Steps:
1. Run M-F128 first, or confirm that the stock template's short run already hits. Then `clear_memory`.
2. `run_workflow("m-qcache-te-int8", arguments=<short run>, acknowledged_cost=true, wait_seconds=55)` and
   `wait_for_job` (run A). Read `get_job_events(kinds=["quantized_cache"])`.
3. `clear_memory`, then run it again (run B). Read the same events.
4. `clear_memory`, then run the stock template's short run (run C). Read the same events.
expected:
- Run A on the first pass:
  - `text_encoder` has `miss`, then `saved` with `bytes` > 0;
  - `transformer` and `vae` each have `hit`;
  - the job succeeds.
- Run A on a later pass: all three hit.
- Run B: all three hit.
- Run C: all three hit. The int4 and int8 text-encoder entries coexist, and neither evicts the other.
- Run A's `text_encoder` `bytes` is larger than the int4 entry's `bytes`, as int8 should be. Compare it
  with M-F128's first-pass `saved` event if one was recorded.
It is a **finding** if:
- the int8 copy hits the int4 text-encoder entry (the dtype isn't in the key);
- `transformer` or `vae` misses in run A (the key isn't per component);
- run C misses.
cleanup: `delete_output(job_id=…)` on all three jobs, then `delete_workflow("m-qcache-te-int8")`.
metrics: none.

### M-F130 — changing only the H3 text encoder's `truncate_layers` still hits all three components
source: tester, spec for #826 from #815's plan v3 (claude-opus-5-5 via anthropic)
Runs only with the cache on (M-F128 (absorbed M-F140)'s opt-in check passed this pass) and M-F128's save not blocked by `low_disk` (M-F135's, for the LTX cases); otherwise skip as environment, not failure.
Model/pipeline: MiniMax H3 t2va (`templates/minimax/video-with-audio`).
`truncate_layers` and `remove_modules` are out of the cache key. The entry holds the untruncated
component, and pruning runs after every load, hit or miss. `truncate_layers` isn't a template variable,
so this case uses a saved copy.
Setup:
1. `get_workflow("templates/minimax/video-with-audio")`. In `components`, change only `text_encoder.model`'s
   `truncate_layers` from `{"language_model.layers": 51}` to `{"language_model.layers": 55}` (not lower: H3
   conditions on the Qwen3-VL conditioner's `hidden_states[50]`, which needs at least 51 decoder layers, the
   stock count. 40 failed in run `29b0b2954e8b` on dkackman/diffusers-workflow#815).
2. `save_workflow` it as `m-qcache-trunc55`, then validate it clean with the M-F128 short run.
Steps:
1. Make sure the stock short run has been cached (M-F128). Then `clear_memory`.
2. Run `m-qcache-trunc55` with `<short run>` and `acknowledged_cost=true`, then `wait_for_job` (run A).
   Read its `quantized_cache` events.
3. `clear_memory`, then run the stock template's short run (run B). Read its events, and compare its frames
   with M-F128's run 2 if that output is still around (otherwise judge it on its own).
expected:
- Run A:
  - all three components `hit`, with no `miss` or `saved`;
  - the job succeeds with a playable video and audio. The content may differ from the stock run, because
    a different text-encoder depth changes the conditioning.
- Run B: all three `hit`. On a deterministic card (M-F128's control), its frames match M-F128's run 2. That
  shows the truncated encoder from run A was never written back over the full entry.
It is a **finding** if:
- run A misses or saves anything (`truncate_layers` leaked into the key);
- run A fails with a shape or weight-loading error (the cache held a pruned component);
- run B's output changed.
cleanup: `delete_output(job_id=…)` on both jobs, then `delete_workflow("m-qcache-trunc55")`.
metrics: none.

### M-F131 — an H3 LoRA job after a cache hit applies the LoRA, and the cache never holds LoRA-fused weights
source: tester, spec for #826 from #815's plan v3 (claude-opus-5-5 via anthropic)
Runs only with the cache on (M-F128 (absorbed M-F140)'s opt-in check passed this pass) and M-F128's save not blocked by `low_disk` (M-F135's, for the LTX cases); otherwise skip as environment, not failure.
Model/pipeline: MiniMax H3 t2va (`templates/minimax/video-with-audio`). Its default arguments load the
turbo LoRA `lightx2v/Minimax-h3-Turbo`, and `lora_model_name: null` turns it off (see M-F038).
LoRA applies after the cache load on every load, hit or miss. A hit must still take the LoRA, and a LoRA
run must not change what the next non-LoRA hit loads.
Steps (each step is preceded by `clear_memory`, and each run uses the M-F128 short run with
`num_inference_steps: 4`):
1. Run 1, no LoRA: `arguments` = short run + `{"lora_model_name": null}`.
2. Run 2, with LoRA: the short run as it is (default turbo LoRA).
3. Run 3, no LoRA again: the same arguments as run 1.
For each run, read `get_job_events(kinds=["quantized_cache"])` and `get_output_frames` at frames 0
and 62.
expected:
- All three runs `hit` for all three components (after M-F128 has cached them), and all three succeed.
- Run 2 shows the LoRA took effect. At 4 steps the turbo LoRA gives a clean, resolved picture, and run 1
  without it is visibly under-denoised. Frames from runs 1 and 2 differ clearly.
- Run 3 matches run 1 on a deterministic card (M-F128's control). If it doesn't match on such a card,
  LoRA-fused weights reached the cache.
It is a **finding** if:
- run 2 looks like run 1 (the LoRA wasn't applied on a hit);
- run 3 looks like run 2;
- any run misses or saves.
cleanup: `delete_output(job_id=…)` on all three jobs.
metrics: none.

### M-F132 — a non-SDNQ workflow emits no `quantized_cache` events
source: tester, spec for #826 from #815's plan v3 (claude-opus-5-5 via anthropic)
Runs only with the cache on (M-F128 (absorbed M-F140)'s opt-in check passed this pass) and M-F128's save not blocked by `low_disk` (M-F135's, for the LTX cases); otherwise skip as environment, not failure.
Model/pipeline: `templates/text-to-image`, the catalog's default image template, which doesn't use
SDNQ. The cache covers SDNQ on-the-fly quantization only. Any other load must neither touch it nor
announce it.
Steps:
1. `get_workflow("templates/text-to-image")` and confirm that no `quantization_config` names
   `sdnq.SDNQConfig`. If it does, the template has changed: pick another catalog image template without
   SDNQ and record which one.
2. Run it with `arguments={"seed": 42}`, `acknowledged_cost=true` and `wait_seconds=55`, then
   `wait_for_job`.
3. Call `get_job_events(job_id=…, kinds=["quantized_cache"])`.
expected: the job succeeds, and the filtered event page is empty: no hit, miss, saved or skipped events.
It is a **finding** if any `quantized_cache` event appears, or if the run fails.
cleanup: `delete_output(job_id=…)`.
metrics: none.

### M-F133 — two identical cold H3 jobs on two cards both succeed; one saves, the other saves "already saved by another worker" or hits
source: tester, spec for #826 from #815's plan v3 (claude-opus-5-5 via anthropic)
Runs only with the cache on (M-F128 (absorbed M-F140)'s opt-in check passed this pass) and M-F128's save not blocked by `low_disk` (M-F135's, for the LTX cases); otherwise skip as environment, not failure.
Model/pipeline: MiniMax H3 t2va (`templates/minimax/video-with-audio`). Needs a server with two or more
workers (`get_health` → `workers`). Skip it, as not a failure, on one worker.
Two workers that miss the same key race to save it. The loser of the rename treats a populated target as
success: its event reports `saved` with `reason: "already saved by another worker"`, or `hit` if it
loaded late. The cache never fails a job.
A consumer can't evict an entry, so "cold" needs a key no run has used before. The setup changes the
`vae` key, which is the smallest entry, with a module name that matches nothing. Every
SDNQConfig argument except device and matmul is in the key.
Setup:
1. `get_workflow("templates/minimax/video-with-audio")`.
2. In `load_components.quantization_config.vae`, add one entry to `modules_to_not_convert` (create the
   list if it's absent): `"qcache_race_probe_<YYYYMMDDHHMM>"`, with the current time from `date`. No module
   has that name, so quantization is unchanged and only the key moves.
2a. If get_workflow shows a weights_dtype variable that takes {int4}, set it to {int4}, so the host-RAM gate
   (#910) can admit two jobs at once on a 128 GB host. The vae key change in step 2 still makes the key cold.
   If the template has no int4 option, leave the dtype as it is and record that.
3. `save_workflow` the result as `m-qcache-race`, then validate it clean with the M-F128 short run.
Steps:
1. Queue two runs of `m-qcache-race` with the identical short-run `arguments` and `acknowledged_cost=true`,
   back to back with `wait_seconds=0`.
2. Confirm with `get_job` that they run at the same time on different cards: the `device` values differ,
   and both are `running` at once. If the second job stays queued with a waiting_for naming host RAM while
   the other card is idle, record that string and skip the race expectations (the two-job vae bullets) as
   environment, not failure. The #910 gate is intended. Still run step 3 and the third run. Record "race
   unexercised" in the result.
3. `wait_for_job` each one, then read each job's `quantized_cache` events.
expected:
- Both jobs succeed.
- The two jobs' `vae` events together are exactly one of these:
  - one job has `miss` then `saved`, and the other has `miss` then `saved` with
    `reason: "already saved by another worker"`;
  - one job has `miss` then `saved`, and the other has `hit`.
- `transformer` and `text_encoder` `hit` in both jobs.
- A third run of `m-qcache-race`, after both finish, is all `hit`. The entry the race left is usable, not
  half-written.
It is a **finding** if:
- either job fails, or has an error event that names the cache;
- both jobs report a plain `saved` with no reason;
- the third run misses `vae`.
cleanup: `delete_output(job_id=…)` on all three jobs, then `delete_workflow("m-qcache-race")`. Each pass
leaves one small vae entry behind, and a consumer can't remove it.
metrics: none.

### M-F134 — on mps, an SDNQ workflow either caches and works or reports `skipped` with a reason, and never fails; on a server that hasn't opted in, it runs as before and emits no `quantized_cache` events
source: tester, spec for #826 from #815's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: the smallest catalog template that quantizes with `sdnq.SDNQConfig` and validates on the
server under test (on mps for the on arm).
Plan v4 makes the cache **opt-in**: `DW_QUANTIZED_CACHE=1` in the server's env turns it on, and anything else
or unset means off. With it off, no reads, no writes and no events. A consumer can't see the env var, so a
server's run shows which mode it's in: some `quantized_cache` events means on, none means off. This case
has both arms, and run 1's events pick which one applies: the **on arm** on mps, and the **off arm**. M-F128 (absorbed M-F140)
is the on arm on lem.
Where it runs:
- On arm: only on the mini-ai (mps) target: `get_server_info` → `device: "mps"`, and only if mini-ai is
  opted in. Skip it on cuda, as not a failure. If its run shows no `quantized_cache` events, run the off arm
  instead.
- Off arm: the mini-ai (mps) target while it isn't opted in, or any other server not opted in. On lem,
  which opts in, skip this arm as not a failure. If mini-ai's first run below shows events, mini-ai has been
  opted in: record that, skip the rest of this arm, and run the on arm instead.
Steps:
1. `get_server_info`, and record `device`. Find the template. Use `list_workflows(include_models=true)`,
   then `get_workflow` on candidates, and pick the cheapest one whose
   `load_components.quantization_config` names `sdnq.SDNQConfig` and whose `validate_workflow` is clean on
   this server. Record which template you used.
2. `clear_memory`, then run it at its smallest valid size with `seed: 42`, `acknowledged_cost=true` and
   `wait_seconds=55`, and `wait_for_job` (run 1). Read the `quantized_cache` events:
   `get_job_events(job_id=…, kinds=["quantized_cache"])`.
3. `clear_memory`, then run it again with the same arguments (run 2) and read the same events.
expected:
- **On arm** (run 1 has `quantized_cache` events, on mps): both jobs succeed, and each SDNQ component
  follows one of two paths:
  - **cached:** first run `miss` then `saved` (`bytes` > 0), or `hit` once cached; second run `hit`. The
    two outputs look the same.
  - **skipped:** `skipped` with a non-empty `reason` on both runs.
- **Off arm** (run 1 has no `quantized_cache` events):
  - Both jobs succeed.
  - Both filtered event pages are empty: no `hit`, `miss`, `saved` or `skipped`. This includes no
    `skipped` with `unsupported`, since an off cache doesn't announce anything on any device.
It is a **finding** if:
- on arm: a job fails because of the cache;
- on arm: a `skipped` event has no reason;
- on arm: the second run of a cached component misses;
- off arm: either job fails;
- off arm: one run has events and the other has none (the mode flipped between runs with no restart);
- off arm: run 1 has no events but run 2 has a `hit` (something was written while the cache was off).
cleanup: `delete_output(job_id=…)` on both jobs.
metrics: none.

absorbs: M-F139 (merged 2026-11-26, suite review)
- M-F139: tester, spec for #826 from #815's plan v4 (claude-opus-5-5 via anthropic)

### M-F135 — LTX-2.5 SDNQ components are cached on a miss and hit on the rerun, with the same video and audio; the events are well-formed, a skipped save never fails the job, and on a hit the transformer is resident on cuda with no OOM and no per-step slowdown
source: tester, spec for #827 from #815's plan v3 (claude-opus-5-5 via anthropic)
Runs only with the cache on (M-F128 (absorbed M-F140)'s opt-in check passed this pass); otherwise skip as environment, not failure.
The event arm runs on lem only.
Model/pipeline: LTX-2.5 text-to-video (`templates/ltx2/text-to-video`), the per-component (non-modular)
load path. Its SDNQ components are the ones whose `quantization_config` names `sdnq.SDNQConfig` in
`get_workflow`, at least `transformer` (`transformer_weights_dtype`, default `"{uint4}"`) and `text_encoder`
(`text_encoder_weights_dtype`, default `"{int8}"`). Record the full list.
Event arm background: stage B brings v4's snapshot rule and free-space floor to the per-component path. On
lem, LTX-2.5's `refs/main` once pointed at a re-sharded commit whose files weren't on disk. Under v4, an
incomplete snapshot means **no lookup**. The load downloads or fails as it would without the cache. After a
miss, the save takes the commit from the loaded object, and if that can't be pinned it skips with
`unpinned_snapshot`. The cache must never turn an incomplete snapshot into a failed job, and never a wrong
hit.
Residency arm background: the template's transformer uses `return_device: "cuda"`, and on a hit the cache
must place the component on that device itself. A hit that left the transformer on cpu would show as slower
denoise steps or as an OOM when it moves. The residency arm needs this case's run-1 save not blocked by
`low_disk`; otherwise skip that arm as environment, not failure.
Short run: `arguments={"width": 512, "height": 288, "num_frames": 41, "seed": 42}`.
Steps:
1. `clear_memory`. Then `run_workflow("templates/ltx2/text-to-video", arguments=<short run>,
   acknowledged_cost=true, wait_seconds=55)` and `wait_for_job` (run 1). If the job starts a download
   (`plan.downloads_required` in `validate_workflow` first, or download events), let it finish and record
   it. Read the `quantized_cache` events (`get_job_events(job_id=…, kinds=["quantized_cache"])`) and the
   loading-phase duration (as in M-F128).
2. `clear_memory`, then run 2 with the same arguments. Read the same things.
3. `clear_memory`, then run 3 with the same arguments (determinism control).
4. Compare run 2 with run 3, then run 1 with run 2, using `get_output_frames` (frames 0, 20 and 40) and
   `get_output_audio`.
5. Residency arm: use run 1 (miss, if this is the first pass) and run 2 (hit), or any LTX miss/hit pair at
   the same arguments. For each run, read `get_job_events` without a `kinds` filter:
   - the denoise-step events, to compute the mean interval between consecutive steps;
   - the `memory` events;
   - any `warning` or `log` events that mention device placement or offload.
expected:
- Run 1 (first pass): each SDNQ component has `miss`, then `saved` with `bytes` > 0. On a later pass it
  shows `hit`, which also shows that entries survived the restarts since. A miss then is a finding unless
  one of the four keyed package versions changed.
- Run 2: `hit` for every SDNQ component, and the job succeeds.
- Run 2's loading duration is shorter than run 1's when run 1 missed. Report both, with the #825 baseline.
- On a card where runs 2 and 3 match, run 1 and run 2 match in both video frames and audio.
- If a component's run-1 events are `miss` then `skipped` with `reason: low_disk` (see M-F128 (absorbed M-F140)), report its miss→saved expectation, and the run-2 hit and loading comparison that depend on it, as blocked by environment, not failed.
- Event arm (runs 1 and 2):
  - Both jobs succeed.
  - Events follow M-F128 (absorbed M-F140)'s shape and order rules for each SDNQ component of the template (the list
    recorded above). No non-SDNQ component has an event.
  - Run 1 is per component `miss` then `saved`, or `hit`. Run 2 is `hit` for every component run 1 saved or
    hit.
  - If run 1 has `miss` then `skipped` with `unpinned_snapshot` for a component, run 2 shows `miss` for it
    again, never `hit`. A second run in a row with `unpinned_snapshot` on a complete local snapshot is a
    finding against stage B's acceptance B1–B2 (the cache never takes on LTX). Note it with the download
    state from step 1.
  - `low_disk` is handled as in M-F128 (absorbed M-F140): environment, never a failed job, and never followed by a `hit`.
- Residency arm (step 5):
  - Both jobs succeed, with no OOM error or warning.
  - The hit run's mean denoise-step interval is no more than 1.2× the miss run's.
  - The hit run's memory events show the transformer's weights on the GPU during denoising, at peak VRAM
    comparable to the miss run's.
  - If no miss run exists on this pass (because entries are already cached), compare against the step
    interval recorded on the first pass, or the #825 baseline.
It is a **finding** if:
- run 2 misses a component that run 1 saved;
- a non-SDNQ LTX component emits a `quantized_cache` event;
- the hit output differs from the miss output on a deterministic card;
- event arm: either job fails because of the cache, or has an error-level event naming it;
- event arm: an event breaks M-F128 (absorbed M-F140)'s shape or order rules;
- event arm: a component skipped in run 1 hits in run 2;
- event arm: `unpinned_snapshot` repeats on run 2 after run 1 completed every download;
- residency arm: the hit run OOMs;
- residency arm: its step interval is more than 1.2× the miss run's;
- residency arm: an event shows the transformer being moved from cpu on every step.
cleanup: `delete_output(job_id=…)` on all three jobs.
metrics: `loading_seconds` per run, with condition `miss` or `hit`. Residency arm: `step_seconds_mean`,
with condition `miss` or `hit`.

absorbs: M-F136, M-F141 (merged 2026-11-26, suite review)
- M-F136: tester, spec for #827 from #815's plan v3 (claude-opus-5-5 via anthropic)
- M-F141: tester, spec for #827 from #815's plan v4 (claude-opus-5-5 via anthropic)

### M-F137 — after LTX-2.5 runs, the H3 short run still hits all three components
source: tester, spec for #827 from #815's plan v3 (claude-opus-5-5 via anthropic)
Runs only with the cache on (M-F128 (absorbed M-F140)'s opt-in check passed this pass) and M-F128's save not blocked by `low_disk` (M-F135's, for the LTX cases); otherwise skip as environment, not failure.
Model/pipeline: MiniMax H3 t2va (`templates/minimax/video-with-audio`), after LTX-2.5
(`templates/ltx2/text-to-video`). Stage B adds the per-component path. It must not disturb the modular
path's keys or entries.
Steps:
1. Run M-F135 (or any LTX-2.5 SDNQ run) first.
2. `clear_memory`, then run the H3 short run from M-F128 and read its `quantized_cache` events.
expected: `transformer`, `text_encoder` and `vae` each `hit`, and the job succeeds.
It is a **finding** if any H3 component misses or saves (the LTX path evicted or re-keyed H3's entries),
or if the job fails.
cleanup: `delete_output(job_id=…)`.
metrics: none.

### M-F142 — H3: a catalogued `transformer` adapter on a `ref2va` step is refused at validate and at `run_workflow`, naming the catalog entry; on `t2va` and `fl2va` the same adapter is clean, with no "names neither" warning
source: tester, spec for #888 from #870's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3 (`MiniMaxAI/MiniMax-H3`) partition check on `loras`, Realism-People LoRA
(`fal/MiniMax-H3-Realism-People-LoRA` / `h3-realism-people-t2v-i2v-r2v.safetensors`).
Before #888, H3's adapter partition check read only the file name. A name carrying neither `ref2v` nor `fl2v`
got a "names neither" warning, so Realism, a `transformer` adapter, validated on `ref2va` and degraded the run
without any error. #888 consults the LoRA catalog first, matching on `model_name` + `weight_name`. An
entry whose `workflow` is all in {`t2va`, `fl2va`} means `transformer`, and an entry of exactly `ref2va` means
`transformer_ref`. After #888's catalog edit, Realism's entry is `["t2va","fl2va"]`, so on `ref2va` it is now
an error. Before #888, Realism also warned "names neither 'ref2v' nor 'fl2v'" on every workflow. Now that the
catalog decides it, the workflows its entry lists must validate with no adapter warning at all (the positive
side, probes (d)–(g)). Validation only: this case spends no GPU time.
Setup: `use_workspace("regression-model-specific")` (`create_workspace` it first if missing).
**The H3 carrier** (probes (d)–(e) and M-F144 to M-F145 reuse it, with `<WF>` and `<LORAS>` filled in):
`{"id":"probe","steps":[{"name":"base","pipeline":{"configuration":{"component_type":"ModularPipeline"},"from_pretrained_arguments":{"model_name":"MiniMaxAI/MiniMax-H3","workflow":"<WF>"},"loras":<LORAS>,"arguments":{"prompt":"a fox","num_frames":124,"width":960,"height":544,"num_inference_steps":9,"output":["videos","audio","sampling_rate"]}},"result":{"content_type":"video/mp4","fps":24}}]}`
Probes, refused side:
(a) Inline: `validate_workflow(workflow=<carrier, WF=ref2va, LORAS=[{"model_name":"fal/MiniMax-H3-Realism-People-LoRA","weight_name":"h3-realism-people-t2v-i2v-r2v.safetensors"}]>)`.
(b) Through variables: `validate_workflow(name="templates/minimax/reference-to-video", arguments={"lora_model_name":"fal/MiniMax-H3-Realism-People-LoRA","lora_weight_name":"h3-realism-people-t2v-i2v-r2v.safetensors"})`.
(c) Admission: note `list_jobs` (newest first), then call `run_workflow` with (b)'s name and arguments plus
`acknowledged_cost=true`, then `list_jobs` again.
Probes, clean side (`LORAS` is (a)'s Realism entry):
(d) The carrier, `WF=t2va`.
(e) The carrier, `WF=fl2va`. The inline carrier needs no image to validate. If this server's validate
    asks for one, add the input the error names, using `asset:qa-cast/priya-portrait.jpg` or any image asset
    in the workspace.
(f) `validate_workflow(name="templates/minimax/video-with-audio", arguments={"lora_model_name":"fal/MiniMax-H3-Realism-People-LoRA","lora_weight_name":"h3-realism-people-t2v-i2v-r2v.safetensors"})` (t2va).
(g) `validate_workflow(name="templates/minimax/image-to-video", arguments={…the same two…})` (fl2va). Add the
    image argument the template declares as required. If no image asset exists on this server, `upload_asset`
    any small JPEG first and delete it in cleanup.
expected:
- (a) `valid: false`. An error is at `steps[0].pipeline.loras[0].weight_name`, and its message:
  - names the `transformer` partition (the one the adapter is trained against) and `transformer_ref` or
    `ref2va` (what the step runs);
  - names the catalog entry `minimax-h3/realism-people` and the workflow it is listed for (`t2va` and/or
    `fl2va`), e.g. "catalog entry `minimax-h3/realism-people` lists it for `t2va`, which denoises against
    `transformer`". The plan's own wording is the example; any message naming both the entry and the
    partition meets it.
  - No "names neither" warning is reported for that `weight_name`, since the catalog decided it.
- (b) `valid: false`, with the same error at `arguments.lora_weight_name` (the variable, not the template's
  internal step path).
- (c) `run_workflow` returns an error or refusal carrying (b)'s error. No `job_id` comes back, and `list_jobs`
  shows no new job.
- (d) to (g) are each `valid: true`, with no error.
- (d) to (g): no warning mentions `weight_name`, `lora_weight_name`, "names neither", `transformer` or
  `transformer_ref`. Unrelated warnings, such as the carrier's no-seed warning, are fine.
It is a **finding** if:
- any of (a)–(c) validates, or reports only a warning;
- the message doesn't name the catalog entry, so a reader can't tell the refusal came from the catalog rather
  than the file name;
- (b)'s path is the template's step path rather than `arguments.lora_weight_name`;
- (c) queues a job;
- any of (d)–(g) errors on the adapter, or still carries the "names neither" warning for Realism.
cleanup: delete any asset uploaded for (g). Otherwise none, unless (c) queued a job: then `cancel_job` it and
`delete_output(job_id=…)`, and file the finding.
metrics: none.

absorbs: M-F143 (merged 2026-11-26, suite review)
- M-F143: tester, spec for #888 from #870's plan v1 (claude-opus-5-5 via anthropic)

### M-F144 — H3: the filename rule still decides any adapter the catalog doesn't (uncatalogued, null `workflow`, other repo), and a revision mismatch still matches
source: tester, spec for #888 from #870's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3 partition check, fallback paths.
#888 adds the catalog lookup ahead of the filename rule and leaves the rule unchanged. Each probe below is one
way a lookup can find nothing, or find something that decides nothing. Each must behave exactly as before
#888, except (f), where the plan matches on repo + file and ignores the revision (Q2). Validation only: this
case spends no GPU time. `C(WF, LORAS)` is M-F142's carrier.
Setup: `use_workspace("regression-model-specific")`. First confirm with `list_loras(model="MiniMaxAI/MiniMax-H3")`
that no entry has `weight_name` `qa-uncatalogued-adapter.safetensors` or `model_name` `qa-nonexistent/none`.
Then confirm `minimax-h3/taomate` still has `"workflow": null` (if it doesn't, pick any H3 entry whose
`workflow` is null and whose `weight_name` carries neither token, and say so in the report).
Setup for (g): `H` = `[{"model_name":"videorebirth/hyperflow","weight_name":"minimax_h3_hyperflow_8step_v1.0.safetensors"}]`
(`minimax-h3/hyperflow`, `status: rejected`, `workflow: null`, a file name carrying neither `ref2v` nor `fl2v`).
In the same `list_loras(model="MiniMaxAI/MiniMax-H3")` reply, confirm `minimax-h3/hyperflow` still has the
`workflow`, `model_name` and `weight_name` above. If its `workflow` now names a partition, (g) no longer probes
what it says: record that and skip (g) rather than failing. If a shipped entry has gained a `workflow` list
naming both `t2va`/`fl2va` and `ref2va`, also run (g)'s probes with that entry's file, and expect the same.
(g) stands in for a mixed `workflow: ["t2va","ref2va"]` entry, which M-F146 (retired) probed: a list naming both
partitions decides nothing, so the filename rule runs. No shipped entry carries a mixed list, and the catalog
is read-only to MCP, so (g) probes the same path with a shipped entry whose `workflow` is `null`. Like a mixed
list, it decides nothing.
Probes:
(a) The fl2v turbo on ref2va: `C(ref2va, [{"model_name":"lightx2v/Minimax-h3-Turbo","weight_name":"minimax_h3_fl2v_turbo_8step_v1.0_768p_bf16.safetensors"}])`.
(b) The ref2v turbo on fl2va: `C(fl2va, [{"model_name":"lightx2v/Minimax-h3-Turbo","weight_name":"minimax_h3_ref2v_turbo_8step_v1.0_768p_bf16.safetensors"}])`.
(c) An uncatalogued token-less file, with each of `WF` = `t2va`, `fl2va` and `ref2va`:
    `C(WF, [{"model_name":"qa-nonexistent/none","weight_name":"qa-uncatalogued-adapter.safetensors"}])`.
(d) A catalogued entry with `workflow: null` on ref2va and on t2va: `C(WF, [{"model_name":"TaoLiveAIGC/TaoMate-H3","weight_name":"adapter_model.safetensors"}])`.
(e) Realism's file under another repo on ref2va: `C(ref2va, [{"model_name":"qa-nonexistent/none","weight_name":"h3-realism-people-t2v-i2v-r2v.safetensors"}])`.
(f) Realism with a revision that isn't the catalog's, on ref2va: `LORAS=[{"model_name":"fal/MiniMax-H3-Realism-People-LoRA","weight_name":"h3-realism-people-t2v-i2v-r2v.safetensors","revision":"main"}]`.
    If the `loras` entry schema has no `revision` key (`get_schema` on the loras section), record that and skip (f).
(g) A `rejected` catalogued entry with `workflow: null`, on both partitions: `C(t2va, H)` and `C(ref2va, H)`.
expected:
- (a) `valid: false`, with an error at `steps[0].pipeline.loras[0].weight_name` that names `transformer`
  (what the fl2v file is trained against) and the step's `ref2va`/`transformer_ref`.
- (b) `valid: false`, with an error at the same path. Its message is the pre-#888 one: "…is trained against
  the 'transformer_ref' partition and this step runs the 'fl2va' workflow, which denoises against
  'transformer'… (its name carries 'fl2v')". Rewording is allowed, but the meaning must be the same.
- (c) `valid: true` on all three workflows, each with the "names neither 'ref2v' nor 'fl2v'" warning at
  `steps[0].pipeline.loras[0].weight_name`, and no adapter error.
- (d) `valid: true` on both, with the same "names neither" warning. A null `workflow` decides nothing.
- (e) `valid: true`, with the "names neither" warning. A match needs both `model_name` and `weight_name`.
- (f) `valid: false`, with M-F142's catalog-entry error. A revision difference doesn't stop the match.
- (g) Both `valid: true`, with no error.
  - Each carries the filename rule's warning at `steps[0].pipeline.loras[0].weight_name`: the file "names neither
    'ref2v' nor 'fl2v'", naming the step's workflow and its partition (`transformer` for `t2va`,
    `transformer_ref` for `ref2va`).
  - Neither warning names a catalog entry or claims a partition for it. An entry that decides nothing is not a
    disagreement.
  - Other warnings, such as the carrier's no-seed warning and an inherited-cost warning, are fine.
It is a **finding** if:
- (a) or (b) validate;
- (c), (d) or (e) error, or lose the warning;
- (e) names the Realism catalog entry;
- (f) validates (the lookup is keyed on the revision, against the plan's Q2 ruling);
- either (g) probe is `valid: false` or carries an adapter error;
- either (g) probe lacks the "names neither" warning, i.e. the entry's match silenced the filename rule;
- either (g) warning treats the entry as deciding a partition.
cleanup: none.
metrics: none.

absorbs: M-F154 (merged 2026-11-26, suite review)
- M-F154: Don, harnest#122 ruling keeping M-F146's probe (e); written and checked on lem 2026-10-14 (claude-opus-5-5 via anthropic)

### M-F145 — `list_loras` lists Realism-People for `t2va` and `fl2va`, with the h3-quality evidence and a "not reference-to-video" `use_when`
source: tester, spec for #888 from #870's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: LoRA catalog entry `minimax-h3/realism-people`.
Before #888, the entry's `workflow` was the string `"t2va"`, its only evidence was #585, and its `use_when`
said it was tried on T2VA only. #888 widens it to `["t2va","fl2va"]` on the h3-quality matrix's evidence
(R3: 4/5 faces on FL2VA/I2VA, the ref2va run inert). Read-only.
Setup: none (the catalog is server-wide; any workspace).
Steps:
(a) `list_loras(model="MiniMaxAI/MiniMax-H3")`. Find `minimax-h3/realism-people`.
(b) `list_loras(model="MiniMaxAI/MiniMax-H3", workflow="fl2va")`.
(c) `list_loras(model="MiniMaxAI/MiniMax-H3", workflow="ref2va")`.
(d) `list_loras(model="MiniMaxAI/MiniMax-H3", workflow="t2va")`.
expected:
- (a) The entry's `workflow` is the list `["t2va","fl2va"]` (order free), not a string and not containing
  `ref2va`. `evidence` keeps the #585 item and adds at least one new item for the h3-quality matrix (an issue
  number other than 585, or text naming the FL2VA/I2VA result). `use_when` says not to use it for
  reference-to-video (the words "not" and "reference-to-video", or "ref2va", in the one sentence). `status`
  is still `proven`.
- (b) and (d) include `minimax-h3/realism-people`.
- (c) doesn't include it.
It is a **finding** if any of these fails. If the `workflow` filter in (b)/(c) matches differently on list
entries than on string entries (e.g. the turbo-keyframe entries, already `["t2va","fl2va"]`, show the same
inclusion pattern as realism-people), treat that as a separate issue, not this case's.
cleanup: none.
metrics: none.

### M-F148 — a mag cache with `calibrate: true` reports its ratios to the client, one labeled list per CFG context
source: tester, verified in #891 (claude-opus-5-5 via anthropic)
Model/pipeline: `QwenImage21Pipeline`, `Qwen/Qwen-Image-2.1` (bf16, `offload: model`) for steps 1–2;
`ZImagePipeline`, `Tongyi-MAI/Z-Image-Turbo` (bf16) for step 3.
The calibration ratios used to be printed to the worker's stdout and cleared by diffusers, so no client could see
them. About 45 s per Qwen run and 25 s for Z-Image.
Setup: workspace `regression-model-specific`.
Steps:
1. Run an inline `run_workflow` with one step, `gen`, using `QwenImage21Pipeline` with
   `configuration.cache: {"type": "mag", "calibrate": true}`. Its arguments are a `prompt`, a `negative_prompt`,
   `true_cfg_scale: 4.0`, `use_kv_cache: false`, `num_inference_steps: 10` and 512×512, with `result.content_type`
   set to `image/png`. Then call `get_job_events(kinds=["log"])`.
2. Run the same step without `calibrate`, with `num_inference_steps: 10` added to the cache config and step 1's
   `[cond]` list as `mag_ratios`.
3. Run `ZImagePipeline` with `cache: {"type": "mag", "calibrate": true}`, `num_inference_steps: 10`,
   `guidance_scale: 3.0` and 512×512.
expected:
- Step 1 succeeds. `get_job.warnings` holds `gen: MagCache calibration (10 steps) [cond]: [ … ] — paste into
  mag_ratios …` and the same message with `[uncond]`. Each list has exactly 10 numbers. The same two messages also
  appear as `log` events.
- Step 1 also warns `… declares num_inference_steps 28 but this step runs 10; calibrating over 10`.
- Step 2 succeeds, and no `MagCache calibration` message appears in its warnings.
- Step 3 succeeds with the warning `gen: MagCacheConfig was not applied: ZImageTransformer2DModel does not
  support diffusers' enable_cache(), so this step runs uncached`. A silent skip is a **finding**.
- Only the presence, labels and lengths of the lists are asserted, never their values, because the runs are
  unseeded.
cleanup: `delete_output(job_id=…)` for each of the three jobs.
metrics: none.

### M-F149 — a faster cache on FLUX.1-dev runs with `is_guidance_distilled` true or unset, and an explicit `false` fails naming the key
source: tester, verified in #895, verified in #897 (claude-opus-5-5 via anthropic)
Model/pipeline: `FluxPipeline`, `black-forest-labs/FLUX.1-dev` (bf16). FLUX.1-dev is guidance-distilled, so
diffusers' FasterCache hook must not assume a cond/uncond batch of 2. About 75 s per run on mps.
Setup: workspace `regression-model-specific`.
Steps:
1. Run an inline `run_workflow` with one step, `main`, using `FluxPipeline` with
   `configuration.cache: {"type": "faster", "is_guidance_distilled": true}`, `seed: 42`, and arguments
   `prompt: "an apple on a table"`, `num_inference_steps: 20`, 512×512, `guidance_scale: 3.5`, with
   `result.content_type` set to `image/jpeg`.
2. Run the same workflow with `cache: {"type": "faster"}` (no `is_guidance_distilled`).
2b. Run the same workflow with `cache: {"type": "faster", "is_guidance_distilled": false}`.
3. `validate_workflow` the step 1 workflow with `"is_guidance_distilled": "yes"`.
expected:
- Step 1 succeeds with one image, and the step's `timing.cache.type` is `faster`.
- Step 2 succeeds with one image, and the step's `timing.cache.type` is `faster` (#897: the key is inferred from
  the transformer's `config.guidance_embeds`).
- Step 2b fails, and its `error` names `cache.is_guidance_distilled: true`. A bare `tuple index out of range` is a
  **finding**.
- Step 3 is `valid: false`, with an error at `steps[0].pipeline.configuration.cache.is_guidance_distilled` saying it
  is not of type `boolean`.
cleanup: `delete_output(job_id=…)` for all three jobs.
metrics: none.

### M-F150 — `dialogue-short` takes `match_levels_dbfs`, and validate checks it as an argument
source: tester, found while running TESTER_TASK.agent.md (claude-opus-5-5 via anthropic; ep171, after #836)
Model/pipeline: MiniMax H3 Ref2VA via `templates/minimax/dialogue-short`. **Free**: validate only.
Until #836 the template had no `match_levels_dbfs` variable. Its `match_levels: "rms"` join was stuck at
the fixed −20 dBFS target, which clip-holds every hot H3 shot, and a caller had no way to lower it.
1. `get_workflow("templates/minimax/dialogue-short", variables_only=true)`.
2. `validate_workflow(name="templates/minimax/dialogue-short", workspace=<suite workspace>, arguments={
   "character_a_voice": "asset:qa-cast/priya-voice.wav", "character_b_voice": "asset:qa-cast/hal-voice.wav",
   "audio_bleed_ms": 0, "seam_fade_ms": 150, "match_levels": "rms", "match_levels_dbfs": -24, "seed": 171})`.
expected:
- Step 1's `variables` has a `match_levels_dbfs` key, default `null`.
- Step 2 is `valid: true` with no errors and no "declares no variable" warning, and `checked_arguments` lists
  `match_levels_dbfs`. Losing either one is a **finding**: the variable is gone, or it is no longer wired.
cleanup: none.
metrics: none.

### M-F151 — two LTX-2.5 `for_each` entries whose `image` names two different frame steps each open on their own source
source: tester, found while running TESTER_TASK.agent.md (claude-opus-5-5 via anthropic; ep178, job `4b8af57a8f09`)
Model/pipeline: LTX-2.5 `LTX2ImageToVideoPipeline` via `templates/ltx2/image-to-video` composed in an inline
`for_each`. Paid: one job, ~1.5 min on a 3090.
M-F057 has one item-level `previous_result:`; this pins that two entries naming *different* top-level steps
are routed apart, not both to the first (or last) step. The two sources are visibly different rooms.
Setup: workspace `regression-model-specific`. Inline workflow, `id` `m_f151`, `"seed": 178`, variable `shots`:
- `which`: `image` `"previous_result:tail177"`, `num_frames` 41, `seed` 1781, a one-line HAL prompt.
- `guess`: `image` `"previous_result:tail171"`, `num_frames` 33, `seed` 1782, a one-line PRIYA prompt.
Steps: `tail177` = `get_last_frame(video="asset:qa-cast/ep177-episode.mp4")`, `tail171` = the same on
`asset:qa-cast/ep171-episode.mp4`, each result `image/png` `save: false`. `shot` — `for_each: "variable:shots"`,
`workflow: {"path": "templates/ltx2/image-to-video", "arguments": {prompt/image/num_frames/seed from item:,
"width": 960, "height": 544}}`, result `video/mp4`. `edit` — `concat_videos(videos=["asset:qa-cast/ep177-episode.mp4",
"gather:shot"], fps=24, match_levels="rms", match_levels_dbfs=-24)`, result `video/mp4`.
`validate_workflow` → bind cost → `run_workflow(wait_seconds=55)` → `wait_for_job`.
expected:
- validate `valid: true`, `list_entries.shots` 2. The job succeeds; its only warning is the 32k→48k resample.
- `edit`'s `media.shots`: ep177's two shots (124 + 141 f), then `shot@which` at frame 265 (41 f, sample 530000)
  and `shot@guess` at 306 (33 f, sample 612000); 339 f, 48 kHz.
- `get_output_frames(edit, at=["frame:264","frame:265"])` show the same frame (ep177's living room), and
  `at=["frame:306"]` matches `get_output_frames("asset:qa-cast/ep171-episode.mp4", at=["frame:247"])` (the kitchen).
It is a **finding** if either entry opens on the other's source, or if validate passes and the run fails.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")`.
metrics: none.

### M-F152 — H3: a shipped `trial` catalog entry that decides against the step only warns, naming the entry and its status, the same in every workspace; the Open-H3 refiner entry does the same, alone or stacked with the keyframe turbo
source: tester, spec for #888 from #870's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3 partition check against the shared LoRA catalog's `trial` entries.
Plan v2 (Don's ruling (a)) lets only a `proven` entry refuse. A `trial` or `rejected` entry whose `workflow`
puts the adapter on the other partition gives a **warning** naming the entry and its status, never an error.
A `trial` entry that agrees with the step clears the "names neither" warning. The catalog is one library
shared by every workspace, so the answer must not depend on the workspace. The probes use entries already
shipped in the catalog, so nothing is written to it. Validation only: this case spends no GPU time.
`C(WF, LORAS)` is M-F142's carrier. The entries, as pinned on lem on 2026-10-14 (all `status: trial`, file
names carrying neither `ref2v` nor `fl2v`):
- `W` = `[{"model_name":"Jojocodex/wushu-action-v7-minimax-h3-fl2va-ref2va-lora","weight_name":"wushu_h3_r2v_v7_2000.safetensors"}]`
  (`minimax-h3/wushu-action-reference`, `workflow: "ref2va"`, so `transformer_ref`);
- `B` = `[{"model_name":"vpakarinen/better-human-motion-h3-lora","weight_name":"better_motion_h3_lora_v1_500.safetensors"}]`
  (`minimax-h3/better-human-motion`, `workflow: ["t2va","fl2va"]`, so `transformer`).
Setup:
1. `list_loras(model="MiniMaxAI/MiniMax-H3")`. Confirm both entries still have the status, `workflow`,
   `model_name` and `weight_name` above. If one has been promoted to `proven` or its `workflow` changed, this
   case no longer probes what it says: record it and skip the probes that use it, rather than failing.
2. `use_workspace("regression-model-specific")`, and `create_workspace("qa-c870-other")` (reuse it if it exists).
3. For the refiner arm (f) to (i), from the same `list_loras(model="MiniMaxAI/MiniMax-H3")` reply:
   - Read `model_name` and `weight_name` for `minimax-h3/open-h3-regenerate-2k` and `minimax-h3/turbo-4step-keyframe`.
   - Call them `R` and `T`, each as a one-element `loras` list `[{"model_name":…,"weight_name":…}]`.
   - `RT` is the two-element list `R` then `T`.
   - If the refiner entry is `rejected` or its `workflow` changed, record it and skip (f) to (i): the arm no
     longer probes what it says.
Probes (all `validate_workflow`):
(a) Conflict, ref-only trial on keyframe steps: `C(t2va, W)` and `C(fl2va, W)`.
(b) Conflict, keyframe trial on a reference step: `C(ref2va, B)`.
(c) Agreement: `C(ref2va, W)`, `C(t2va, B)` and `C(fl2va, B)`.
(d) Through a template's variables: `validate_workflow(name="templates/minimax/reference-to-video",
    arguments={"lora_model_name":"vpakarinen/better-human-motion-h3-lora","lora_weight_name":"better_motion_h3_lora_v1_500.safetensors"})`.
(e) Workspace independence: repeat (a)'s `C(t2va, W)` and (b) three ways: with `workspace="qa-c870-other"`
    on the call; with `workspace="regression-model-specific"` on the call; and after
    `use_workspace("qa-c870-other")` with no `workspace` argument.
Refiner arm (all `validate_workflow(…, workspace="regression-model-specific")`, so the session workspace (e)
leaves behind doesn't matter):
(f) `C(ref2va, R)`;
(g) `C(t2va, R)` and `C(fl2va, R)`;
(h) `C(t2va, RT)`;
(i) `C(ref2va, RT)`.
expected:
- (a) and (b): each `valid: true`, with no error. A warning at `steps[0].pipeline.loras[0].weight_name` names the
  entry (`minimax-h3/wushu-action-reference` in (a), `minimax-h3/better-human-motion` in (b)) and its `trial`
  status, and says the step's partition differs from the entry's. A "names neither" warning alongside it is
  allowed but doesn't replace it.
- (c): each `valid: true`, with no warning mentioning `weight_name`, "names neither", `transformer` or
  `transformer_ref`. Unrelated warnings, such as the carrier's no-seed warning, are fine.
- (d): `valid: true`, with no adapter error, and a warning naming `minimax-h3/better-human-motion` and `trial`.
  Record the warning's path. `arguments.lora_weight_name` is expected, but the plan promises that path only for
  errors (intent 5), so a different path is a note, not a finding.
- (e): every call gives the same `valid`, the same warnings and the same paths as the
  `regression-model-specific` result from (a)/(b).
- (f) `valid: true`, with a warning at `steps[0].pipeline.loras[0].weight_name` that:
  - names `minimax-h3/open-h3-regenerate-2k` and its `trial` status;
  - says the step's partition (`transformer_ref` / `ref2va`) differs from the entry's (`transformer`, `t2va`/`fl2va`).
- (g) and (h): `valid: true`, with no warning mentioning `weight_name`, "names neither", `transformer` or
  `transformer_ref`.
- (i) `valid: false`, because `T` is a `proven` keyframe entry and M-F142's refusal applies to it at `loras[1]`.
  If `T` isn't `proven` on the day, record its status and expect a warning there instead.
It is a **finding** if:
- any probe in (a), (b) or (d) is `valid: false` or carries an adapter error: a trial entry refused;
- the (a)/(b)/(d) warning doesn't name the entry, or doesn't name its `trial` status;
- (c) still carries the "names neither" warning;
- (e) differs between workspaces;
- (f) is refused, or carries no warning naming the entry;
- (g) or (h) warn about the partition;
- (i) is accepted while `T` is `proven`.
cleanup: `use_workspace("regression-model-specific")`, then `delete_workspace("qa-c870-other", acknowledged_cost=true)`.
metrics: none.

absorbs: M-F231 (merged 2026-11-26, suite review)
- M-F231: tester, spec for #1081 from #1065's plan v1 (claude-opus-5-5 via anthropic)

### M-F153 — H3: the status gate's edges: a `proven` refusal names its status, and a `trial` entry never downgrades a filename-token error
source: tester, spec for #888 from #870's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3 partition check, catalog `status` against the filename rule.
Plan v2: a `proven` entry's refusal names the entry *with its status* ("catalog entry
`minimax-h3/realism-people` (proven) lists it for `t2va`…"). A `trial` entry can't refuse, but neither can it
lift a filename-token error: "a filename-token error is kept only when no `proven` entry decides the other
way". An implementation that lets any matched catalog entry replace the filename rule's verdict would turn
(b) below into a warning. This case pins both sides. Validation only. `C(WF, LORAS)` is M-F142's carrier.
Setup: `use_workspace("regression-model-specific")`. Then run `list_loras(model="MiniMaxAI/MiniMax-H3")` and
confirm these entries are unchanged since 2026-10-14. If one has changed, skip the probe that uses it and
record that:
- `minimax-h3/turbo-4step-reference`: `trial`, `ref2va`, file `minimax_h3_ref2v_turbo_4step_v0.1_bf16.safetensors`,
  which carries `ref2v`;
- `minimax-h3/wushu-action`: `trial`, `["t2va","fl2va"]`, a file carrying `fl2v`;
- `minimax-h3/360-orbit-loop`: `trial`, `fl2va` as a string, file `minimax_h3_flf2v_lora_v1.safetensors`, which
  carries neither token.
Probes:
(a) Proven refusal: `C(ref2va, [Realism, as in M-F142])`.
(b) Trial plus token, on the wrong partition:
    - `C(t2va, [{"model_name":"lightx2v/Minimax-h3-Turbo","weight_name":"minimax_h3_ref2v_turbo_4step_v0.1_bf16.safetensors"}])`;
    - `C(ref2va, [{"model_name":"Jojocodex/wushu-action-v7-minimax-h3-fl2va-ref2va-lora","weight_name":"wushu_action_v7_fl2va_aitoolkit_adaln_full-int8convrot_bf16te_2000step.safetensors"}])`.
(c) A trial entry whose `workflow` is a string, not a list, deciding against the step:
    `C(ref2va, [{"model_name":"pablodawson/MiniMax-H3-360-Orbit-LoRA","weight_name":"minimax_h3_flf2v_lora_v1.safetensors"}])`.
expected:
- (a) `valid: false`. The error at `steps[0].pipeline.loras[0].weight_name` names `minimax-h3/realism-people`,
  its `proven` status and the `transformer` partition.
- (b) Both are `valid: false`, each with an error at the same path. These are the filename rule's errors (the
  token decides the partition), and they aren't downgraded to warnings because a `trial` entry matched.
- (c) `valid: true`, with a warning naming `minimax-h3/360-orbit-loop` and `trial`, and no error.
  (`flf2v` isn't the `fl2v` token, so only the catalog decides this file.)
It is a **finding** if:
- (a)'s message lacks the status;
- either (b) probe validates;
- (c) errors, or validates without naming the entry.
cleanup: none.
metrics: none.

### M-F155 — `models/z-image` declares a batch-aware VRAM ceiling: 16 × 1344×768 is refused on a 24 GB card, 4 × 1344×768 and the defaults are clean
source: tester, verified in #945 (claude-opus-5-5 via anthropic)
Model/pipeline: Z-Image Turbo (`ZImagePipeline`), `models/z-image`. Validate only: no GPU time.
The estimate is calibrated with the template's `offload: model`. Its voxel variables are
`num_images_per_prompt`, `width` and `height` (11.8 GB base plus 1031 bytes per unit), so batch size counts.
Steps:
1. `validate_workflow(name="models/z-image", arguments={"num_images_per_prompt": 16, "width": 1344, "height": 768})`.
2. The same with `num_images_per_prompt: 4`.
3. `validate_workflow(name="models/z-image")`, with no arguments.
expected:
- Step 1 is `valid: false`, with an error at `arguments` naming `num_images_per_prompt*width*height`, a
  projection of about 27.7 GB, and the card's ceiling it exceeds.
- Steps 2 and 3 are `valid: true`, with no VRAM error or warning.
It is a **finding** if step 1 is `valid: true` with no VRAM error or warning: batch size dropped out of the
projection. It is also a finding if step 2 or 3 is flagged: the field-report size fits the offloaded
template (15.8 GiB measured).
cleanup: none.
metrics: none.

### M-F156 — an inline Z-Image copy whose offload differs from `models/z-image`'s gets a `vram_config_differs` warning under the ceiling, merged into the inherited warning above it
source: tester, verified in #954 (claude-opus-5-5 via anthropic)
Model/pipeline: Z-Image Turbo (`ZImagePipeline`, `Tongyi-MAI/Z-Image-Turbo`), with its ceiling inherited from
`models/z-image` (calibrated with `offload: model`). Validate only: no GPU time.
Build an inline workflow W: one step `txt2img`, `pipeline.configuration: {"component_type": "ZImagePipeline"}`
(no `offload`), `from_pretrained_arguments: {"model_name": "Tongyi-MAI/Z-Image-Turbo", "torch_dtype":
"torch.bfloat16"}`, arguments `prompt`, `num_inference_steps: 9`, `guidance_scale: 0.0`, and
`num_images_per_prompt`/`width`/`height` each bound to a `variable:` of that name (defaults 4, 960, 544), a top-level
`seed: "variable:seed"`, `result.content_type: "image/jpeg"`, and **no** `vram_estimate`.
Steps:
1. `validate_workflow(workflow=W, arguments={"num_images_per_prompt": 4, "width": 1344, "height": 768})`.
2. The same with `"offload": "model"` added to W's `configuration`.
3. Step 1's W with `num_images_per_prompt: 16`.
4. Step 1's W with `"offload": "sequential"`, at its defaults.
expected:
- Step 1 is `valid: true`, with exactly one VRAM warning. It contains `vram_config_differs` and names
  `models/z-image`, `offload: model` and `no offload`.
- Step 2 is `valid: true` with no VRAM warning of either kind.
- Step 3 is `valid: true` with exactly one VRAM warning. It is `vram_projection_inherited` (about 27.7 GB), names the
  offload difference (`offload: model`, `no offload`), and is not accompanied by a `vram_config_differs`.
- Step 4 is `valid: true` with one `vram_config_differs` naming `offload: sequential`.
It is a **finding** if step 1 or 4 has no `vram_config_differs`, since that is the #945 OOM going unflagged again. It
is also a finding if step 2 is flagged, if step 3 carries two VRAM warnings, or if any step is `valid: false`, because
the note never refuses.
cleanup: none.
metrics: none.

### M-F157 — an H3 template with `upscale_h3_latents` lists no VAE-subfolder entry
source: tester, spec for #978 from #975's plan v2 (claude-opus-5-5 via anthropic)
Free (validate only). The plan declares no entry for the latent upscale step's VAE subfolder: it lives in
the pipeline's own repo, which the pipeline walk already covers. Pick an H3 template that uses
`upscale_h3_latents` (the one M-F039/M-F040 run; `list_workflows` and `get_workflow` to confirm), and
`validate_workflow` it at its defaults.
expected:
- `valid: true`. No entry in `plan.downloads_required` carries a `subfolder` key, and the H3 pipeline
  repo appears at most once (whole-repo, iff uncached).
- If the step declares a latent-upscaler weight file, that file is listed iff uncached, as a file entry
  (`repo` + `filename`); on lem, where M-F039 has run, it is absent.
It is a **finding** if a VAE subfolder entry appears, the pipeline repo is listed twice, or a cached
upscaler file is listed.
cleanup: none.
metrics: none.

### M-F161 — the H3 enhancer keeps a held or reused track's words out of `<d>`
source: tester, spec for #989 from #985's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: the `h3` enhancer preset ("MiniMax-H3 Context-IR", `list_enhancers`; default
model `Qwen/Qwen3-4B-Instruct-2507`), through `enhance_prompt(preset="h3", acknowledged_cost=true)`,
plus `templates/minimax/enhance-prompt-with-image` once (variables `idea`, `image`,
`enhancer_model_name`, `seed`; it also renders an I2VA clip, so validate first and quote its estimate).
Applies only if #989 changed the enhancer, which the plan ties to claim 1 (P1) being **confirmed**
in #985's record (its stage-A results comment,
`gh issue view 985 --repo dkackman/diffusers-workflow --comments`). If P1 was refuted or inconclusive, `get_job_workflow` of the
enhancer is unchanged, this case records "not applicable: P1 <verdict>" and passes.
Ideas (one person in frame each), run with `enhance_prompt`, three times each since the preset takes
no seed:
- (a) held sung: `"Task: R2VA. Duration: 5.17 seconds. Idea: a woman in a red coat sings along to the
  supplied track, held with hold_audio, on a small stage, medium close-up. The lyrics are 'la vela
  se apaga, la noche se va'."`;
- (b) held spoken: `"Task: R2VA. Duration: 5.17 seconds. Idea: a man at a desk speaks the supplied
  voice track (held audio, lip-sync to it): 'I checked the logs twice and the numbers still don't add up.'"`;
- (c) reused, fl2va: `"Task: FL2VA. Duration: 5.17 seconds. Idea: the singer in the first frame lip-syncs
  to the reused audio track 'we are the river, we are the stone'."`.
Then once: `enhance-prompt-with-image` with `idea` (a) re-tagged `Task: I2VA`, `image:
"asset:qa-cast/priya-portrait.jpg"`, `seed: 42`, in workspace `regression-model-specific`.
Read each enhanced text from the job's text output (`get_output_text`).
expected:
- In all ten outputs, the quoted lyrics or line do not appear inside any `<d>…</d>` block, and no
  `<d>` block holds sung or spoken words for that person. The prompt still names the character and
  describes speaking/singing with lip movements synchronized to the track.
- Every job succeeds and returns a non-empty prompt.
It is a **finding** if any of the ten puts the track's words (or a paraphrase of them) in `<d>`.
Three runs per idea is the chance guard: one `<d>` lyric in nine is still a finding, since the rule
is meant to hold every time.
cleanup: `delete_output(job_id=...)` for every job.
metrics: none.
amended: 2026-11-26, suite review: named where #985's record is read in place of the pointer to M-F158, which is retired; nothing else changed.

### M-F162 — the H3 enhancer still writes `<d>` lines for ordinary dialogue and generated song, with no supplied track
source: tester, spec for #989 from #985's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F161 (`enhance_prompt(preset="h3")`). Runs whatever P1's verdict was: the
rule must be scoped, and an unchanged enhancer must still pass this.
Ideas, three runs each:
- (a) T2VA dialogue: `"Task: T2VA. Duration: 5.17 seconds. Idea: two engineers argue in a server room;
  the first says 'it was the cache', the second answers 'it is always the cache'."`;
- (b) T2VA single speaker: `"Task: T2VA. Duration: 5.17 seconds. Idea: a lighthouse keeper looks at the
  camera and says 'the storm is coming in tonight'."`;
- (c) T2VA generated song, no supplied track: `"Task: T2VA. Duration: 5.17 seconds. Idea: a street
  busker sings 'oh the rain won't stop' to a guitar."`.
expected:
- Every output carries the quoted words in `<d>…</d>` (one block per speaker line for (a), the
  line for (b), the sung words for (c)). Paraphrase inside `<d>` is acceptable; the words outside
  any `<d>` with none written is not.
It is a **finding** if any of the nine drops `<d>` for a line H3 must voice itself — the
held-track rule leaking into ordinary dialogue.
cleanup: `delete_output(job_id=...)` for every job.
metrics: none.

### M-F163 — the minimax-h3 skill states the probed verdicts: FL2VA with `hold_audio`, lip-sync without `<d>`, and nothing for claims 2 and 3
source: tester, spec for #989 from #985's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: plugin text for MiniMax H3. No job. Read the P1 and P4 verdicts from #985's
record (its stage-A results comment,
`gh issue view 985 --repo dkackman/diffusers-workflow --comments`). Invoke the `dw:minimax-h3` skill and read SKILL.md as loaded, then
`references/dialogue.md` (and `references/staging.md`, `references/cuts.md` if SKILL.md points
there) from the skill's own base directory, the way the skill directs a reader to them.
expected:
- SKILL.md no longer says FL2VA "takes no audio" (or any wording that FL2VA accepts no audio or
  can't hold a track). It says, by P4's verdict:
  - confirmed: FL2VA + `hold_audio` is the locked-frame lip-sync route that keeps the first
    frame's pixels, and Ref2VA (#852) is the fallback;
  - refuted: FL2VA + `hold_audio` runs but doesn't lip-sync (citing #985), so use Ref2VA;
  - inconclusive: that FL2VA accepts `hold_audio`, with no claim that it lip-syncs.
  If the detail moved to `references/cuts.md` (the plan's byte-cap fallback), SKILL.md keeps a
  sentence on it and cuts.md holds the rest.
- Claim 1, by P1's verdict:
  - confirmed: SKILL.md's lip-sync rule (around the `hold_audio` guidance) carries one line
    pointing to `references/dialogue.md`, and dialogue.md states the rule — with a held or
    supplied track, one person in frame, don't write the words in `<d>`; name the character, ask
    for natural lip movements synchronized, keep the action to speaking;
  - refuted: dialogue.md has a one-line note that it was tested (#985) and refuted, and no file
    states it as a rule;
  - inconclusive: no rule anywhere.
- `references/staging.md`'s two-singer rule (spell the sung line in `<d>` to pick which of two
  singers lip-syncs, #484) is still there (Q4, a non-goal).
- No skill file states claim 2 (discard ~5 tail frames before a window's end image) or claim 3
  (`input_video_strength` ≈ 0.5) as a rule. A note that they were dropped/deferred is fine.
It is a **finding** if the "takes no audio" wording survives, the text contradicts the record's
verdict, a refuted or inconclusive claim reads as a rule, the two-singer rule was removed, or a
claim-2/3 rule appears.
cleanup: none.
metrics: none.
amended: 2026-11-26, suite review: named where #985's record is read in place of the pointer to M-F158, which is retired; nothing else changed.

### M-F164 — the workflows guide and the H3 templates' description agree with the FL2VA and `<d>` verdicts
source: tester, spec for #989 from #985's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 docs served over MCP. No job.
Steps:
1. `get_guide("workflows")` and find the `hold_audio` lip-sync passage (search "hold_audio").
2. `get_workflow("templates/minimax/image-to-video")` and `get_workflow("templates/minimax/music-video")`:
   their descriptions and any `hold_audio` wording.
3. `validate_workflow(name="templates/minimax/image-to-video", arguments={"image":
   "asset:qa-cast/priya-portrait.jpg", "hold_audio": "asset:qa-cast/priya-voice.wav", "seed": 1001})`
   in workspace `regression-model-specific` (use the variable or step key `get_workflow` shows for
   the held track; M-F074 is the precedent).
expected:
- If P4 confirmed: the guide's passage has a line naming FL2VA + `hold_audio` as the locked-frame
  lip-sync route. If refuted or inconclusive: the guide makes no claim that it lip-syncs.
- Nowhere in the guide or these descriptions does it say FL2VA takes no audio.
- If P1 confirmed: no served text tells an author to write a held track's lyrics in `<d>` for one
  person in frame (the two-singer exception may stay). If refuted: served text is unchanged on this.
- The step-3 validate is `valid: true` with no warning about audio on FL2VA.
- `workflows/templates/minimax/README.md` (the plan's reworded :194-198) is not served over MCP
  today; if a guide or `get_workflow` comes to serve it, it must agree with the above. Otherwise
  that file is the docs reviewer's, not this case's.
It is a **finding** if served text contradicts #985's verdicts, or the validate refuses or warns
about held audio on fl2va.
cleanup: none (validate only).
metrics: none.

### M-F165 — the four H3 cause-split configurations validate on `image-to-video` at the `sci0fi` takes' size, and only the LoRA-off ones get the null-LoRA warning
source: tester, spec for #991 from #984's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 fl2va, `templates/minimax/image-to-video` (variables today: `width`,
`height`, `num_frames`, `num_inference_steps`, `video_shift`, `audio_shift`, `weights_dtype`,
`lora_scale`, `lora_model_name`, `seed`, `attention_backend` default `sparse`). Free: validate only,
no job runs. This is the durable half of #991: the four arms must stay expressible as plain
template arguments, with no engine code.
Steps, in workspace `regression-model-specific`, the template's default `image` and `prompt`:
`validate_workflow(name="templates/minimax/image-to-video", workspace="regression-model-specific",
arguments={"width": 544, "height": 672, "num_frames": 345, "seed": 7, …arm})` for each arm:
- (a) `"weights_dtype": "{int4}"`, `"num_inference_steps": 5`, `"video_shift": 6.0`, `"audio_shift": 3.0`
  (the LoRA left at its default: `lightx2v/Minimax-h3-Turbo`, `lora_scale` 1.0);
- (c) `"weights_dtype": "{int8}"`, `"lora_model_name": null`, `"num_inference_steps": 12`,
  `"video_shift": 12.0`, `"audio_shift": 3.0`;
- (e) as (a) with `"weights_dtype": "{int8}"`;
- (f) as (c) with `"weights_dtype": "{int4}"`.
Then (g) arm (a) again with `"seed": 8` (any second seed) in place of 7.
expected:
- All five: `valid: true`, no errors. `checked_arguments` names every argument passed. `num_frames`
  345 (the template's `max_frames`, 17·20+5) draws no snap or bound warning; 544 and 672 draw no
  multiple-of-32 error.
- `plan.estimate` has a numeric `minutes` (any `basis` but `unknown` is fine; `unknown` with
  `minutes: null` is also acceptable, not a finding) and `downloads_required` is empty on lem.
- (c) and (f), at 12 steps, carry no null-`lora_model_name` warning (#993); neither do (a), (e), (g).
  A further call with `{"lora_model_name": null}` alone does warn that the LoRA is not loaded
  (the M-F038 warning).
- (a) and (g) return the **same** `plan.fingerprint` (the cost fingerprint is seed-independent);
  (a) and (e) differ (dtype).
It is a **finding** if any arm is refused, if 345 frames or the 544×672 canvas is refused or
snapped, or if the null-LoRA warning is present on any of the five arms or missing on the null-alone call.
cleanup: none (validate only).
metrics: none.

### M-F173 — the guide's *Refining above 768p in tiles* section documents `refine_tiles`, and its inline workflow validates clean with no false VRAM warning
source: tester, spec for #1048 from #1043's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 t2va + `upscale_h3_latents` + H3 refine (`refine_strength`, `refine_tiles`).
Free: validation only.
Steps:
1. `get_guide("workflows", section="Refining above 768p in tiles")`, and the index to find where it sits.
2. `validate_workflow(inline_workflow=<the section's workflow as written>, workspace="regression-model-specific")`.
3. For comparison, validate the 768p section's refine example (M-F096's, no `refine_tiles`).
expected:
- The section exists under *Promoting an H3 take to 768p in latent space*. Its workflow is base at
  960×544 → `upscale_h3_latents` to 1920×1088 → an H3 refine step with `latents` from the upscale,
  `refine_strength` 0.2, 5 schedule points, `video_shift` 6 on the 768p turbo LoRA,
  `refine_tiles: {"width": 1344, "height": 768, "overlap": 256}`, `hold_audio` from base → `pair_audio`
  (step names may differ). It carries a `num_frames` constraint (17n+5, as the 768p example's).
- The section states that an upscale-only plate above 768p (no refine) is soft, that references,
  guides, keyframes and `<Picture N>` are refused in tile mode, that the audio is base's, and the
  tile rules (multiple of 32, ≤1344×768, overlap ≥192 and < half the tile's shorter side).
- Step 2 is `valid: true` with no VRAM warning in `warnings`/`plan`: tile mode is priced by the
  tile and the decode, not as a 1920×1088 denoise. Its `plan.estimate` (if present) is stated.
- Step 3 still validates clean, its estimate unchanged by the stage.
It is a **finding** if the section is missing, its workflow differs in shape, it fails validation,
or validate warns of VRAM on it.
cleanup: none.
metrics: none.

### M-F174 — `validate_workflow` refuses each bad `refine_tiles`, naming the argument, and `run_workflow` queues nothing; the boundary values pass
source: tester, spec for #1048 from #1043's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 refine with `refine_tiles`; SD 1.5 template as a non-H3 step. Free.
The carrier is M-F173's workflow, inline (canvas 1920×1088). Each probe edits only the refine step:
- (a) `refine_tiles` kept, `refine_strength` removed;
- (b) tile 1000×544 (width not a multiple of 32);
- (c) tile 1344×750 (height not a multiple of 32);
- (d) overlap 200 (not a multiple of 32);
- (e) tile `"width": "1344"` (a string), and separately `1344.5`;
- (f) tile 1920×1088 (over the 1344×768 H3 canvas);
- (g) tile 1376×768 (over by one grid step);
- (h) tile 768×1344 (within the portrait canvas, but taller than the 1088 canvas);
- (i) overlap 128, and overlap 160 (under 192);
- (j) overlap 400 on 768-high tiles (≥ half, as the plan names it) and overlap 384 (exactly half,
  a multiple of 32);
- (k) a reference image argument on the step (an H3 reference image input, `asset:` any picture);
- (l) a `guides` argument (one clip);
- (m) `<Picture 1>` in the prompt with its image; (n) a keyframe argument;
- (o) explicit `width` 1344, `height` 768 on the refine step (disagrees with the 1920×1088 latents);
- (p) `refine_tiles` missing `overlap`;
- (q) the SD 1.5 template with `refine_tiles` and `refine_strength` added to its pipeline step.
Boundary controls, each expected **valid**: overlap 192; overlap 352 on 768-high tiles; tile
1344×768 and 1024×576; explicit `width` 1920, `height` 1088 matching the latents.
For each refused probe, also `run_workflow(..., acknowledged_cost=true)`.
expected:
- Every probe (a)–(o), (q) is `valid: false`, and the error names `refine_tiles` (or the offending
  key in it: `width`, `height`, `overlap`) and the rule: requires `refine_strength` (a); multiple of
  32 (b)–(d); integer (e); over the H3 canvas, with 1344×768 named (f)–(g); larger than the canvas
  (h); overlap ≥ 192 (i); under half the shorter side (j); the reference/guide/picture/keyframe
  argument named as refused in tile mode (k)–(n); `width`/`height` disagreeing with `latents` (o);
  not an H3 input (q). (p) is either refused naming `overlap`, or accepted with a default the guide
  states (M-F173); either counts, a silent default the guide doesn't name doesn't.
- No probe queues a job. Each boundary control validates clean, and the unedited carrier too.
It is a **finding** if any refused probe validates, a boundary control is refused, an error doesn't
name the argument, or a probe is refused only after queuing (at run time).
cleanup: `delete_output(job_id=...)` for any job (none should exist).
metrics: none.

### M-F175 — `upscale_h3_latents` caps at 1920×1088 (and 1088×1920): beyond it is refused naming the cap; the old 768p targets still pass
source: tester, spec for #1048 from #1043's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `upscale_h3_latents` (`LBH-123-AI/Minimax_h3_latent_Upscaler`). Free: `get_task`
and validation.
Steps:
1. `get_task("upscale_h3_latents")`.
2. On the guide's *Promoting an H3 take to 768p* workflow (960×544 base), validate with the `up`
   step's target set to each of: 1344×768 (control), 1920×1088, 1088×1920 (portrait base:
   544×960), 1952×1088, 1920×1120, 1088×1952, 3840×2176 (4x but over the cap).
expected:
- `get_task`'s `width`/`height` descriptions say the target must be within 1920×1088 (or
  1088×1920), not 1344×768.
- 1344×768, 1920×1088 and 1088×1920 validate clean. 1952×1088, 1920×1120, 1088×1952 and
  3840×2176 are `valid: false`, each naming the dimension and **1920×1088** as the limit (the
  form of the refusal otherwise as before).
- The 1x–4x and multiple-of-16 rules still apply (unchanged).
It is a **finding** if a target over the cap validates, 1920×1088 is refused, the message still
names 1344×768 as the cap, or a refusal shows up only at run time.
cleanup: none.
metrics: none.

### M-F176 — the guide's tiled refine runs to one 1920×1088 × 124 clip at 24 fps with base's audio once, no seams, per-tile progress and one decode
source: tester, spec for #1048 from #1043's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 t2va (544p base) + `upscale_h3_latents` + tiled H3 refine on the 768p
turbo LoRA + `decode_h3_latents`. GPU: the plan estimates ~25–30 min on lem; `wait_seconds=1500`.
Setup: M-F173's workflow, inline, with the #500 prompt (`get_job_workflow("f90ea84a796e")` →
`workflow.variables.prompt`) and seed 42, 124 frames, plus the
guide's extra `pair_audio` that saves the 544p take (`base.videos` + `base.audio`, 24 fps,
`intermediate`) so base's audio can be read back.
Steps, in workspace `regression-model-specific`:
1. Validate (clean, no VRAM warning: M-F173), `run_workflow(..., acknowledged_cost=..., note="#1048
   tiled refine 1920x1088, #500 prompt, seed 42", wait_seconds=1500)`, `wait_for_job` while running.
2. `get_job`, `get_job_events`, `get_gallery_metadata` on the final and the intermediate mp4.
3. `measure_sync` (cpu, inline) of the final against the intermediate.
4. With the 2×2 tile plan the plan gives for 1920×1088 at 1344×768/256 (x tiles at 0 and 576,
   y at 0 and 320; blend bands x 576–1344, y 320–768; or the boxes the events report), take
   `get_output_frames(at=[0, 2.5, 5.0])` and `compare_outputs` with crops spanning x=576, x=1344,
   y=320 and y=768 in flat areas (wall, sky); `assess_output` on the final.
expected:
- The job succeeds. The final mp4 is 1920×1088, 124 frames at 24 fps, with **exactly one** audio
  stream, whose duration equals the intermediate's to within one frame; step 3 reads a lag within
  ±0.05 s (the same waveform). The job's outputs hold no per-tile audio files.
- The events show progress for 4 tiles (each its refine evaluations) and one decode of the full
  canvas; the job's wall time is quoted.
- No visible seam line or tile-shaped brightness step at the band edges in step 4's crops;
  `assess_output` raises no seam flag.
- A face crossing a blend band is no softer than one inside a tile.
It is a **finding** if the run fails (an OOM at the 1080p decode is a finding for the plan, filed
against #1043, not a stage bounce), the size, frame count, fps or audio differ, more than one audio
track comes out, the events show a decode per tile, or a seam shows.
cleanup: `delete_output(job_id=...)`.
metrics: `wall_minutes` and the decode's peak VRAM if the events report it, to
`regression-perf/M-F176.jsonl` on each run.

### M-F189 — the minimax-h3 skill links `references/style.md`, the file ships, and SKILL.md keeps its pinned lines
source: tester, spec for #1070 from #1059's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: plugin text for MiniMax H3. No job, no GPU. Invoke the `dw:minimax-h3` skill
with the `Skill` tool (the plugin tree follows `develop`) and read SKILL.md as loaded. Then list
the skill's own `references/` directory under the base directory the skill reports, and `Read`
each file there.
expected:
- SKILL.md has a backticked `references/style.md` pointer, near its Prompts lines (where it
  already points at the prompt-writing references). The pointer says what the file is for: a
  request that wants a particular look or medium.
- `references/style.md` exists in the skill's directory.
- Parity, both ways: every backticked `references/<x>.md` SKILL.md names exists in the
  directory, and every `.md` file in the directory is named in SKILL.md.
- SKILL.md still carries the lines the plan pins: the rule that a style prompt does not restyle
  a guide clip, the "629 s" and "90 s" figures, and the `## Run and judge` section.
- The skill's Sources section still points at MiniMax's `h3-prompt-writing` skill. It may be
  shorter, since that's the trim the plan makes room with.
- The 12,288-byte cap on SKILL.md and a green `pytest tests/test_plugin_skills.py
  tests/test_guide_pointers.py` are source-side checks. A consumer session can't measure bytes
  or run the tests. Record them as `docs-review` items, and as a pass only if the stage's
  verify comment cites a green run at the stage's commit.
It is a **finding** if the pointer is missing, the file is missing, a link and the directory
disagree, or a pinned line is gone.
cleanup: none.
metrics: none.

### M-F190 — `references/style.md` names all eight MiniMax style packs by bare name, each with its shape, installed by name; its "name the medium" line is attributed and unprobed (or its absence stated); and the plugin README agrees on installing a pack by name
source: tester, spec for #1070 from #1059's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: plugin text for MiniMax H3. No job. Read `references/style.md` and SKILL.md as in M-F189, and
the `dw` plugin's `README.md` at the plugin root (two levels above the skill's base directory).
expected:
**(A) The eight packs, in `style.md`.**
- The file names exactly these eight packs, each by its bare upstream name, each with a line on
  the kind of video it suits:
  `papercraft-stop-motion-explainer` (papercraft stop-motion explainer),
  `paper-collage-explainer-generator` (paper collage explainer),
  `3d-animation-short-generator` (3D animated short),
  `handdrawn-live-video-generator` (hand-drawn over live action),
  `minimalist-product-ad-generator` (minimalist product ad),
  `music-video-subtitle-generator` (music video with subtitles),
  `brand-promo-video-generator` (brand promo),
  `co-op-game-intro-generator` (co-op game intro).
  A name that is misspelled or missing counts as missing.
- It gives the per-pack install line `npx skills add MiniMax-AI/MiniMax-H3 --skill <name>`, by
  name. Nowhere does it advise `--skill '*'` or installing all of them, apart from a warning
  against doing so.
- No pack name is written as a backticked `templates/...` or `models/...` path, and the file
  claims no dw template for a pack (none exists).
- It copies none of einhorn13/AISkills' style recipes or A/B/C style ratings, and says nothing
  about ComfyUI `embedding:` prompts (the plan's non-goals).
**(B) The "name the medium, then its physical traits" line, in `style.md` and SKILL.md.** One of the two branches:
- **Line kept.** `style.md` says, in its own words: name the medium, then describe what it
  physically looks like, with the claymation example (fingerprints, tool marks, stepped motion),
  because a bare "clay" tends to render as smooth CG. In the same place it:
  - attributes the advice to MiniMax's style packs;
  - says it is **unprobed on dw** (not tested on lem);
  - says it doesn't override SKILL.md's rule that a style prompt does not restyle a guide clip,
    i.e. a guided or first-frame shot keeps its source's look whatever the medium words say.
- **Line cut.** `style.md` contains no medium rule, and the file (or the stage's record on #1070)
  says it was cut because the upstream packs read don't prompt that way.
In neither branch does any skill file present the line as a probed rule, or cite a dw job or
audit row for it.
**(C) The plugin README and `style.md` agree.**
- The README's passage on MiniMax's skills still says to install `h3-prompt-writing` by name,
  and that `--skill '*'` would also pull in the eight style packs.
- It now also says a style pack is worth installing, by name, when a request wants that pack's
  look. It points at the minimax-h3 skill's style reference, or else agrees with it.
- The two files give the same install form, the same count (eight) and no pack name the other
  lacks. Neither says not to install packs while the other says to.
It is a **finding** if:
- (A) a pack is missing or misnamed, the install isn't by name, `'*'` is
  advised, or a recipe/rating/embedding appears;
- (B) the line appears with no attribution, isn't marked unprobed, reads as if
  it overrides the guide-clip rule, or is absent with nothing saying so;
- (C) the README still treats the packs only as something to avoid, or the
  two files disagree on the command, the count or the advice.
cleanup: none.
metrics: none.

absorbs: M-F191, M-F192 (merged 2026-11-26, suite review)
- M-F191: tester, spec for #1070 from #1059's plan v1 (claude-opus-5-5 via anthropic)
- M-F192: tester, spec for #1070 from #1059's plan v1 (claude-opus-5-5 via anthropic)

### M-F197 — each AISkills verdict lands where the plan says: held as a rule citing its row, the rest in a "Probed and not a rule" list
source: tester, spec for #1072 from #1059's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: plugin text for MiniMax H3. No job. Take each verdict from the AISkills probe
record: the results comment on #1071, or failing that on #1059 (`gh issue view <n> --repo
dkackman/diffusers-workflow --comments`).
Invoke `dw:minimax-h3` and read SKILL.md, `references/per-character.md`, `references/staging.md`
and `references/dialogue.md` from the skill's base directory.
expected:
- **P3 held:** `per-character.md` has the rule. A style reference image also carries its person
  and composition, so use a person-free style picture. The rule cites the audit row.
- **P5 held:** `staging.md` has a handedness line: give the screen side as well as the
  anatomical hand (e.g. "in her left hand, on screen right"). It sits next to #484's
  landmark-in-frame rule, which is still there, and cites the audit row.
- **P2 held:** `dialogue.md` may also carry the rule, citing its row.
- **Refuted, not settled or not run:** a one-line entry in a "Probed and not a rule" list. For
  P2 that's `dialogue.md`'s existing list. For P3 and P5 it's the same layout in
  `per-character.md` and `staging.md`. The entry names the claim and the verdict, and states no
  rule.
- The references that gained a line cite the audit doc by name, as `dialogue.md` cites
  `2026-10-h3-dialogue-probes.md`.
- No skill file states claim 1 (FL2VA anime at ~12 unique fps), 4 (POV breaks), 6 (ongoing
  motion vs. settle) or 7 (positives beat negations, beyond the existing `dialogue.md` rule) as a
  new rule.
- SKILL.md gained no new `references/` link in this stage, and M-F189's parity still holds. The
  byte cap and `test_plugin_skills.py`/`test_guide_pointers.py`/`test_text_sections.py` are
  `docs-review`, as in M-F189.
It is a **finding** if a held verdict has no rule, a rule cites no row, a refuted, not-settled or
not-run claim reads as a rule, an unprobed claim appears as a rule, or the landmark rule was
removed.
cleanup: none.
metrics: none.
amended: 2026-11-26, suite review: named where the probe record is read in place of the pointer to M-F193, and dropped the pointer to M-F198; both are retired; nothing else changed.

### M-F199 — a changed `voice-timbre-reference`, run on a new seed, passes `check-script` with no source words
source: tester, spec for #1072 from #1059's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/minimax/voice-timbre-reference`, then `templates/check-script`. lem
only (H3 on CUDA), about 7 minutes of GPU. Workspace `regression-model-specific`. Run this only
if `get_workflow("templates/minimax/voice-timbre-reference")` shows the default prompt changed by #1072: before that
stage its `<d>` line was "We have come a long way, and the way ahead is longer still.", beside a `voice_line` of "The
way ahead is longer still, and we are going anyway." Otherwise record "not applicable: P2 <verdict>, no
template change" and skip.
Steps:
1. `validate_workflow(workflow_name="templates/minimax/voice-timbre-reference",
   arguments={"seed": 3003})`. 3003 is a seed the probe didn't use. Bind `acknowledged_cost`.
2. `run_workflow(..., wait_seconds=55)`, then `wait_for_job` to the end (H3 house rules for
   silence).
3. Run `templates/check-script` on its mp4: `validate_workflow(workflow_name="templates/check-script",
   arguments={"input_audio": "output:<the job's mp4>", "lines": <the default prompt's `<d>` text, without the
   [English] label, in the shape get_workflow("templates/check-script") documents>})`, bind its
   `acknowledged_cost`, then `run_workflow(..., wait_seconds=55)` and `get_output_text` on the report.
expected:
- The H3 job `succeeded` with an audio stream.
- check-script reports no `line_mismatch` for the line, and its transcript holds none of
  `voice_line`'s content words that aren't in the `<d>` line.
It is a **finding** if source words are spoken, the new line isn't spoken, or the run fails.
cleanup: `delete_output(job_id=…)` on both jobs.
metrics: none.
amended: 2026-11-26, suite review: inlined the pre-stage default prompt from M-F198 and the check-script call from M-F195, both retired, in place of the pointers to them; nothing else changed.

### M-F215 — build the #1062 masks; a regional edit with `mask_image` or `mask_video` validates clean and quotes an estimate, at the boundary values too
source: tester, spec for #1077 from #1062's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 t2va with the regional-edit arguments. The setup runs CPU tasks only
(`get_first_frame`, `segment`, `resize_rescale`, `loop_frames`). The rest is free, validate only.
Workspace `regression-model-specific`, passed on every call.
Setup (the masks in Fixtures). Skip it when all six `asset:h3-mask/` files are already listed by
`list_assets`.
1. Run an inline workflow `m-h3mask-fixtures` with these steps:
   - `frame0`: `get_first_frame` with `video: "asset:qa-cast/ep6-cold-open.mp4"`, giving an
     `image/png`.
   - `region`: `segment` with `image: "previous_result:frame0"`, `prompt: "person"` and
     `device: "cpu"`.
   - `black`: `segment`, the same with `prompt: "giraffe"` and `threshold: 0.95`.
   - `white`: as `black`, plus `invert: true`.
   - `small`: `resize_rescale` with `image: "previous_result:region"`, `width` 480 and `height` 272.
   - `mv124` and `mv141`: `loop_frames` with `video: "previous_result:region"` and `num_frames`
     124 and 141, each with result `video/mp4` at `fps` 24.
2. `get_output_image` on `region`, `black` and `white`.
   - `region` must be white over one object and cover 2–50% of the frame. If it doesn't, rerun
     with the prompt `face`, then `chair`, then `window`, and record which prompt held and what
     the mask covers.
   - `black` must be wholly black and `white` wholly white.
   - If no prompt gives a usable region mask, or `black` and `white` aren't uniform, every case
     that names M-F215 is "not run". Say so.
3. `keep_output` each one to its Fixtures name. Then `delete_output(job_id=<fixture job>)`.

Carrier **RE**: the JSON from `get_workflow("templates/minimax/video-with-audio")`, passed inline.
Add these keys to its `text_to_video_audio` step's arguments:
`"source_video": "asset:qa-cast/ep6-cold-open.mp4"`, `"mask_image": "asset:h3-mask/region.png"`,
`"refine_strength": 0.8` and `"hold_audio": "asset:qa-cast/ep6-cold-open.mp4"`. Keep the
template's `num_frames` 124, `width` 960 and `height` 544.

Validate each of these with `validate_workflow(workflow=..., workspace="regression-model-specific")`:
- (a) RE as written.
- (b) RE with `mask_image` replaced by `"mask_video": "asset:h3-mask/region-124f.mp4"`.
- (c) RE with `mask_image: "asset:h3-mask/white.png"` (whole-frame edge case).
- (d) RE with `refine_strength: 1.0` (regenerate the region from noise).
- (e) RE with `refine_strength: 0.4`.
- (f) RE with `mask_grow: 0`, and separately with `mask_grow: 3`.
expected:
- Every probe is `valid: true`, with no error.
- Each quotes a `plan.estimate` comparable to `video-with-audio`'s own cost (an H3 124-frame pass).
  Its basis is named.
- `source_video` and `mask_video` load as videos and `mask_image` as an image. No warning says an
  argument is unknown or not an H3 input.
- (d) is accepted. M-F083 refuses 1.0 *without* a mask (a plain refine), and the plan makes 1.0
  the "regenerate" value *with* one.
It is a **finding** if any probe is refused, if (d) is refused, or if `mask_video` is treated as an
image (or `mask_image` as a video).
cleanup: none (keep the `h3-mask/` masks for M-F216–M-F222 and SE-F054. Delete them only after the
last of those cases runs).
metrics: none.

### M-F216 — each bad regional-edit combination is refused at validate, naming the argument, and `run_workflow` queues nothing
source: tester, spec for #1077 from #1062's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 regional edit, plus SD 1.5 as the non-H3 step. Free.
Setup: M-F215 (its masks and carrier RE). Workspace `regression-model-specific`. Each probe edits
only RE's H3 step, unless it says otherwise:
- (a) `source_video` removed (mask kept);
- (b) `refine_strength` removed;
- (c) `hold_audio` removed;
- (d) both `mask_image` and `"mask_video": "asset:h3-mask/region-124f.mp4"`;
- (e) `mask_image: "asset:h3-mask/region-480.png"` (480×272 against 960×544);
- (f) `mask_image` replaced by `"mask_video": "asset:h3-mask/region-141f.mp4"` (141 frames against
  124);
- (g) `mask_image: "asset:h3-mask/black.png"` (an empty mask);
- (h) `"refine_tiles": {"width": 960, "height": 544, "overlap": 192}` added;
- (i) `source_video: "asset:refine/src-512x288.mp4"` (512×288, 121 frames against 960×544, 124);
- (j) `num_frames: 141` on the step (so ep6's 124 frames mismatches), with the mask a matching
  141-frame `mask_video` (`asset:h3-mask/region-141f.mp4`);
- (k) `refine_strength: 0`, and separately `1.5` and `"0.8"` (a string);
- (l) `mask_grow: -1`, and separately `1.5` and `"1"`;
- (m) the SD 1.5 carrier from M-F083 (absorbed M-F115) with `source_video`, `mask_image`, `refine_strength` 0.8 and
  `hold_audio` added to its pipeline step;
- (n) a chained H3 step. Take an H3 template from `list_workflows(traits="chained")` (for example
  `templates/minimax/chain-follow-video` or the chained long-take template). Add `source_video`,
  `mask_image`, `refine_strength` 0.8 and `hold_audio` to the step that the template's chain
  continues from. If no H3 chained template exists, skip (n) and say so.
For each refused probe, also call `run_workflow(workflow=..., acknowledged_cost=true,
workspace="regression-model-specific")`.
expected:
- Every probe is `valid: false`, refused at `validate_workflow`. The error names the offending
  argument and the rule:
  - (a) requires `source_video`;
  - (b) requires `refine_strength`;
  - (c) requires `hold_audio`;
  - (d) only one of `mask_image`/`mask_video`;
  - (e) gives both sizes, 480×272 and 960×544;
  - (f) gives both frame counts, 141 and 124;
  - (g) the mask is empty;
  - (h) a mask with `refine_tiles` is refused;
  - (i) and (j) name `source_video` with both sizes or both frame counts;
  - (k) the (0,1] range, or the type for the string;
  - (l) a whole number, 0 or above;
  - (m) not an H3 pipeline input;
  - (n) a mask on a chained step is refused.
- No probe queues a job. Every refused `run_workflow` is refused before queueing.
- No refusal echoes a server filesystem path. It names only the reference the workflow wrote.
It is a **finding** if any probe validates, if one queues and then fails in the pipeline (refused
too late), if (e), (f), (i) or (j) leaves out either size or count, or if (g) runs (an empty mask
reproduces the source at full cost).
cleanup: `delete_output(job_id=...)` for any job (none should exist).
metrics: none.

### M-F219 — an all-white mask behaves as a plain refine of the whole take
source: tester, spec for #1077 from #1062's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 regional edit with the whole frame masked. GPU, about one
`video-with-audio` pass. Workspace `regression-model-specific`.
Setup: M-F215 (carrier RE and `asset:h3-mask/white.png`).
Steps:
1. RE with `mask_image: "asset:h3-mask/white.png"`, `refine_strength: 0.4`, `seed` 1062, and the
   template's prompt changed to describe the take (no change asked). Validate, then
   `run_workflow(..., note="M-F219 white mask 0.4", wait_seconds=55)` and `wait_for_job`.
2. `compare_outputs(names=["asset:qa-cast/ep6-cold-open.mp4", <mp4>], at=[0.5, 2.5, 4.5])`
   without a crop.
3. `get_output_frames(<mp4>, seams=true)` and `assess_output(<mp4>)`.
expected:
- The job succeeds with no refusal and no "empty mask" or "full mask" error. The output is 960×544,
  124 frames, 24 fps, with the take's audio.
- The whole frame is reworked lightly. Composition, subjects and motion follow the take
  everywhere, with no region left untouched and no seam, as a light refine of the whole take would
  do.
- `assess_output` raises no seam or silence flag.
It is a **finding** if a full mask is refused or errors, if part of the frame comes back
untouched (a boundary artifact), or if the result departs from the take as a fresh generation
would.
cleanup: `delete_output(job_id=...)`.
metrics: none.

### M-F220 — `templates/minimax/regional-edit` is listed as a shot that needs input media and has audio, defaults `refine_strength` to 0.9, and validates over an uploaded take and mask with an estimate across the measured bands
source: tester, spec for #1078 from #1062's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: the stage B template (MiniMax H3 t2va regional edit). Free.
Plan v2 moved the default `refine_strength` to 0.9, not 0.7 (the bands arm below).
Setup: M-F215 (masks). Workspace `regression-model-specific`.
Steps:
1. `list_workflows(shape="shot")`. Find `templates/minimax/regional-edit`.
2. `get_workflow("templates/minimax/regional-edit", variables_only=true)`, then the full form.
3. `validate_workflow(workflow_name="templates/minimax/regional-edit",
   arguments={"source_video": "asset:qa-cast/ep6-cold-open.mp4",
   "mask_image": "asset:h3-mask/region.png", "prompt": "<as M-F245>"},
   workspace="regression-model-specific")`.
4. The same with `arguments` also setting `refine_strength` 0.5, then 1.0.
5. The same as step 3 with `mask_image: "asset:h3-mask/region-480.png"`.
6. Bands arm: the same as step 3 with `arguments` also setting `refine_strength` 0.85, then 0.95 (1.0 is
   step 4's probe).
expected:
- The entry has shape `shot`, traits including `needs-input-media` and `has-audio`, and a non-null
  `cost`.
- The variables include `source_video`, `mask_image`, `prompt`, `refine_strength` (default **0.9**)
  and `num_inference_steps` (default 5). The H3 step's `hold_audio` is `variable:source_video`,
  and its `source_video` and `mask_image` come from the variables.
- Steps 3 and 4 are `valid: true`, with a `plan.estimate` quoted.
- Step 5 is refused, naming the mask and both sizes (M-F216 (e) through the template).
- Bands arm: step 6's probes (0.85 and 0.95) are each `valid: true`, each with a `plan.estimate`, as are
  step 3 and step 4's 1.0 probe.
- Bands arm: if the template's description or variable help mentions the strength, it uses the bands (0.9
  replaces an object, 0.95 reworks clothing, 1.0 a fresh generation), not "0.5 light / 1.0 replace".
It is a **finding** if the entry is missing, the traits or the cost are missing, the variables or
defaults differ from the plan without a guide note, `hold_audio` isn't tied to `source_video`, or
step 3 or 4 is refused.
Bands arm: it is a **finding** if the default isn't 0.9, if any step 3, 4 (1.0) or 6 probe is refused, or
if the template text gives strength guidance that contradicts the bands.
cleanup: none.
metrics: none.

absorbs: M-F247 (merged 2026-11-27, suite review, pass 2)
- M-F247: tester, spec for #1078 from #1062's plan v2 (claude-opus-5-5 via anthropic)

### M-F221 — the `minimax-h3` skill has a "fix one region of a good take" branch that covers the mask, `refine_strength` and the grain
source: tester, spec for #1078 from #1062's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: the `dw:minimax-h3` skill (consumer surface), as loaded from `develop`. Free.
Steps: load the `dw:minimax-h3` skill. Find the branch for fixing one region of a good take.
expected:
- The branch names `templates/minimax/regional-edit` and says when to pick it over a fresh take or
  a whole-take refine: the take is good except in one region.
- It says how to make the mask, either by `segment` on a frame of the take (`get_first_frame` or
  `get_frame`) or by uploading one with `upload_asset`. It says white means regenerate and that
  the mask must match the take's size.
- It says how to choose `refine_strength` from the measured bands, as M-F248 states them.
- It states the grain: 16 px × patch in space (the mask is dilated to that grid), so a small or
  thin region grows.
- It says the outside comes back near-identical, not bit-identical, and that the take's own audio
  is kept. It quotes the cost or points at the template's listed `cost`.
It is a **finding** if the branch is missing or omits the mask route, the strength guidance or the
grain, or if the template it names does not exist in `list_workflows`.
cleanup: none.
metrics: none.

### M-F223 — `templates/ltx2/alpha-matte` is a catalog shot with a cost, the card's bounds, no prompt variable, a fixed empty prompt, and a letterbox fit undone after
source: tester, spec for #1079 from #1064's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: LTX-2.5 `LTX2InContextPipeline` on `Lightricks/LTX-2.5-Diffusers` with
`Lightricks/LTX-2.5-22b-IC-LoRA-Alpha-Gen` (`ltx-2.5-22b-ic-lora-alpha-gen-0.9.safetensors`), via
`templates/ltx2/alpha-matte`. Free: discovery calls and a skill read only, no GPU.
expected:
- **Catalog.** `list_workflows(shape="shot", traits="needs-input-media")` lists `templates/ltx2/alpha-matte`:
  - it has a non-null curated `cost`;
  - its traits include `needs-input-media` and do **not** include `has-audio` or `image-conditioned`;
  - its compact constraints read `32*n+0` for `width` and `height`. For `num_frames` they show the 8n+1
    grid, a minimum of 9 and a maximum of 145, in whatever compact form the server uses for a capped
    range.
  - Its variable names include `source_video`, `width`, `height`, `num_frames`, `frame_rate` and `seed`, and
    do **not** include `prompt`, `negative_prompt` or `lora_scale`.
- **Variables.** `get_workflow(name="templates/ltx2/alpha-matte", variables_only=true)`:
  - `width` 960, `height` 544, `frame_rate` `"source"`, and a `seed`;
  - `num_frames` defaults to an 8n+1 value from 9 to 145. Record it, since M-F225 and M-F226 use it.
  - `constraints`:
    - `width` and `height`: `modulus: 32, remainder: 0`;
    - `num_frames`: `modulus: 8, remainder: 1, min_frames: 9`, plus a maximum of 145. Its `reason`
      says why: past 145 frames the source's RGB leaks into the matte.
- **Document.** In the full `get_workflow` document:
  - the steps run in this order: a `fit_to_model` step, the `LTX2InContextPipeline` step, then a
    `restore_to_source` step;
  - the fit step reads `variable:source_video` with `mode` fixed at `letterbox` (not a variable) and
    `downscale` 1, and it doesn't save;
  - the pipeline step's LoRA is the Alpha-Gen weight above at a fixed scale of 1.0;
  - its single reference condition reads the fit step's video at strength 1.0, with
    `reference_downscale_factor` 1;
  - its `prompt` is the literal `""`;
  - the restore step reads the pipeline's output and the fit record, and its result is final;
  - `cost_drivers` names `num_frames`, `width` and `height`.
- **Description.** The full description says four things:
  1. white = foreground;
  2. use the matte as the source's alpha in an editor;
  3. the model picks the subject itself (the prompt doesn't steer it);
  4. the 145-frame cap and why.
- **Registry.** `list_loras(model="Lightricks/LTX-2.5-Diffusers")`:
  - `ltx-2.5/ic-alpha-gen` is `status: proven`, with `workflow: null` and an `evidence` item naming `templates/ltx2/alpha-matte`;
  - `ltx-2.5/ic-clean-plate` and `ltx-2.5/ic-day-to-night` are still `trial` with `workflow: null`.
    If the listing exposes their `notes`, each gives the card mismatch and the trigger that would bring
    it back. If no field shows notes, that half can't be checked over MCP. Record that it can't, and
    don't file it.
- **Skill.** The `dw:ltx-2.5` skill, loaded with the Skill tool:
  - has a route row naming `alpha-matte`, saying white = foreground, saying that the prompt doesn't steer
    it, and giving the 145-frame cap;
  - mentions the matte in its description (frontmatter);
  - has no row for Clean-Plate or Day-To-Night;
  - if it lists which templates carry a `cost`, the list agrees with `list_workflows`: every LTX
    template there with a non-null `cost` is named, `restore-deblur` and `alpha-matte` included.
It is a **finding** if any of the following holds:
- the template is missing from that listing, or has no `cost`;
- it has a `prompt` or `lora_scale` variable;
- its `num_frames` constraint has no 145 maximum;
- its fit mode is anything but a fixed letterbox;
- the description or skill misses one of the points above;
- the registry entry is not promoted.
cleanup: none. Discovery only, writes nothing.
metrics: none.

### M-F224 — `alpha-matte` refuses off-grid sizes, frame counts past 145 and below 9 for free, and accepts the boundary values and 1920×1088; `restore-colorize` validates a real clip clean and refuses off-bucket sizes and frame counts, as `restore-deblur` does
source: tester, spec for #1079 from #1064's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F223 for the `alpha-matte` arm, as M-F227 for the `restore-colorize` arm. Free:
`validate_workflow` only, no GPU.
**`alpha-matte` arm.** `A` is
`asset:qa-cast/ep6-shot1-priya.mp4` (shared). Every call in this arm is
`validate_workflow(name="templates/ltx2/alpha-matte", workspace="regression-model-specific",
arguments={"source_video": A, ...})` with the stated override.
**`restore-colorize` arm.** `B` is `asset:ic-colorize/src-bw-124f.mp4`
(Fixtures, "Sources for the #1064 IC-LoRA cases"). If it's missing, use `asset:qa-cast/ep6-shot1-priya.mp4`,
since validation doesn't read colour. Calls in this arm are `validate_workflow(name="templates/ltx2/restore-colorize",
workspace="regression-model-specific", arguments={"source_video": B, ...})`.
expected, `alpha-matte` arm:
- **The defaults are clean.** With no override the result is `valid: true`, with `checked_arguments`
  including `source_video`. `plan.estimate` is non-null, since the template carries a `cost`.
- **The 145 cap.**
  - `num_frames: 153` (the next 8n+1 above 145) → `valid: false`, with one error at
    `arguments.num_frames` whose text names 145. `plan` downloads and load never happen. The refusal is
    free.
  - `num_frames: 145` → `valid: true` (the cap is inclusive).
  - `num_frames: 289` → `valid: false` at `arguments.num_frames`.
- **The grid and the floor.**
  - `num_frames: 120` → `valid: false` at `arguments.num_frames`, naming the 8n+1 rule.
  - `num_frames: 1` → `valid: false` at `arguments.num_frames`, since 1 is below 9.
  - `num_frames: 9` → `valid: true`.
- **Width and height.**
  - `width: 1000` → `valid: false` at `arguments.width`, naming 32.
  - `height: 550` → `valid: false` at `arguments.height`.
- **The card's ceiling validates.** `width: 1920, height: 1088` (with the default `num_frames`) →
  `valid: true`. A VRAM-ceiling warning is allowed, and so is a larger `plan.estimate`. An error is a
  finding.
- **`run_workflow` agrees.** `run_workflow(name="templates/ltx2/alpha-matte", workspace="regression-model-specific",
  arguments={"source_video": A, "num_frames": 153}, acknowledged_cost=true)` is refused with the
  same `arguments.num_frames` error, and `list_jobs` shows no new job queued. If it queues one, cancel it
  at once (`cancel_job`). That's a finding.
expected, `restore-colorize` arm:
- With no override → `valid: true`, `warnings: []`, and a non-null `plan.estimate`.
- `lora_scale: 0.8` → `valid: true`.
- `num_frames: 120` → `valid: false` at `arguments.num_frames`.
- `num_frames: 9` → `valid: true`.
- `width: 1000` → `valid: false` at `arguments.width`.
- `height: 550` → `valid: false` at `arguments.height`.
- Each of these gives the same verdict, at the same path, as the same override on
  `templates/ltx2/restore-deblur`. Run deblur's call too and compare: a difference is a finding.
It is a **finding**, on the `alpha-matte` arm, if any of the following holds:
- an off-grid or past-cap value passes;
- 9, 145 or 1920×1088 is refused;
- an error lands at a path other than the argument;
- the 153 refusal doesn't name 145.
It is a **finding**, on the `restore-colorize` arm, if an off-bucket value passes, a valid one is refused,
or the verdicts differ from deblur's.
cleanup: none (unless the `run_workflow` arm queued a job: `cancel_job`, then `delete_output(job_id=<id>)`).
metrics: none.

absorbs: M-F228 (merged 2026-11-26, suite review)
- M-F228: tester, spec for #1080 from #1064's plan v2 (claude-opus-5-5 via anthropic)

### M-F225 — `alpha-matte` on a person clip gives a grey soft-edged matte at the source's size, frame-aligned, with no soundtrack
source: tester, spec for #1079 from #1064's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F223. Paid: one LTX-2.5 job on lem (RTX 3090), at the template's
default size. Workspace `regression-model-specific`, `"seed": 1079`. `A` is
`asset:qa-cast/ep6-shot1-priya.mp4` (shared; 960×544, 124 frames).
Steps:
1. `get_gallery_metadata` on the source.
2. `validate_workflow` with `arguments={"source_video": A, "seed": 1079}`, binding `acknowledged_cost` from `plan.estimate`.
3. `run_workflow(..., note="M-F225 default", wait_seconds=55)`, then `wait_for_job` to the end.
expected:
- **The default run** (M-F272 calls it the default arm).
  - The job succeeds, and its warnings are empty.
  - `get_gallery_metadata` on the final file reports:
    - 960×544, the source's own size;
    - a frame count equal to M-F223's recorded `num_frames` default, since A's 124 frames are cut
      to it, or 124 if the default is above that and the template trims back;
    - 24 fps;
    - no audio stream.
  - `get_output_frames` on the final at `frame:0`, the middle frame and the last frame:
    - each is grey-scale, with no colour cast;
    - the person is white (or near white) and the scene behind them is black (or near black);
    - the white region sits over the person exactly where they are in A at the same frame (check
      with `compare_outputs` against A or a side-by-side `get_output_frames`);
    - the boundary at hair and at any motion blur is a soft grey ramp, not a one-pixel hard step.
  - An RGB-looking frame (the source's colours or scene showing through) is a finding. So is a frame
    that is all white, all black, or a hard binary cutout.
It is a **finding** if any of the following holds:
- the job fails;
- the final isn't at the source's size, or isn't the frame count above;
- the final carries audio;
- a frame isn't a grey matte that tracks the subject.
If the matte is consistently poor (hard, blotchy or missing the subject) at the seeded
take, the plan's risk applies. The finding is "loadable, not good at 24 GB", recorded on the stage, not
a pass.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")`.
metrics: `latency` (job `started_at`→`finished_at`, s), condition `960x544-default`, to `regression-perf/M-F225.jsonl`. The first run seeds the file.
amended: 2026-11-26, suite review: the cap arm checks frame 140, not 144, and admits the post-cut leak on 141-144 of `ep13-episode.mp4`; #1079 plan v8 Q9 (a) and its verify (cut at 140/141, job 6e93a6728f9b), M-F290.
amended: 2026-12-24, suite review: dropped the 145-frame cap arm; it was the same run as M-F290's limit arm, which now carries its memory check.

### M-F226 — `alpha-matte` on portrait and square sources comes back at each source's own size, with the letterbox padding cut off and the matte aligned
source: tester, spec for #1079 from #1064's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F223. Paid: two LTX-2.5 jobs at the default 960×544 working size. Workspace
`regression-model-specific`, `"seed": 1079`.
Setup: the `ic-alpha/` fixtures (see Fixtures, "Sources for the #1064 IC-LoRA cases"). Make them if
`list_assets(prefix="ic-alpha/", workspace="regression-model-specific")` lacks either.
Arms (validate, bind cost, run with `wait_seconds=55`, then `wait_for_job`, as M-F225):
- **portrait, default length**: `arguments={"source_video": "asset:ic-alpha/src-384x544-97f.mp4", "seed": 1079}`.
  The 97-frame source runs against the default `num_frames`.
- **square, explicit length**: `arguments={"source_video": "asset:ic-alpha/src-544x544-97f.mp4", "num_frames": 97, "seed": 1079}`.
expected:
- Both jobs succeed. Neither is refused at validate.
- **Size is the source's, not the working size.** `get_gallery_metadata` on each final:
  - portrait: **384×544**, square: **544×544**, at 24 fps;
  - a 960×544 final is the padding baked in, and that's a finding. (In a matte a pad is black and
    would read as background, so the size is the check that can tell.)
- **Length.**
  - portrait: 97 frames if the default `num_frames` is 97 or more (held, then trimmed back to the
    source), or the default itself if it's below 97;
  - square: 97 frames.
- **Aligned, not squeezed.** For each arm, `get_output_frames` on the final and on its source at
  `frame:48`:
  - the white subject region has the same position and proportions as the person in the source;
  - it isn't stretched sideways, offset toward a band, or cropped at an edge that the source shows.
  - Each is a grey matte as M-F225 defines it.
It is a **finding** if a final is the working size, a band of padding survives along a side, the
matte is displaced or squeezed against the source, or the frame count is wrong.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for both jobs. Keep the
fixtures.
metrics: `latency` (s), conditions `portrait-384x544` and `square-544x544`, to
`regression-perf/M-F226.jsonl`.

### M-F227 — `templates/ltx2/restore-colorize` is a catalog shot with a cost, the card's bucket, a `lora_scale` variable at 1.0 and a stored dual-panel prompt
source: tester, spec for #1080 from #1064's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: LTX-2.5 `LTX2InContextPipeline` with `Lightricks/LTX-2.5-22b-IC-LoRA-Colorization`
(`ltx-2.5-22b-ic-lora-colorization-0.9.safetensors`), via `templates/ltx2/restore-colorize`. Free:
discovery and a skill read, no GPU.
expected:
- **Catalog.** `list_workflows(shape="shot", traits="needs-input-media")` lists
  `templates/ltx2/restore-colorize`:
  - it has a non-null curated `cost`;
  - it has the same traits as `templates/ltx2/restore-deblur` in the same listing;
  - its compact constraints read `32*n+0` for `width` and `height` and `8*n+1, 9+` for `num_frames`, as
    deblur's do.
- **Variables.** `get_workflow(name="templates/ltx2/restore-colorize", variables_only=true)`:
  - `width` 960, `height` 544, `num_frames` 121, `frame_rate` `"source"`, **`lora_scale` 1.0**, and a `seed`;
  - `prompt` is a `prompt:ltx2/…` reference, not inline text;
  - the same variable set and `constraints` (moduli, `min_frames: 9`, reasons) as `restore-deblur`,
    except where the plan changes them;
  - today deblur has `transformer_weights_dtype`, `text_encoder_weights_dtype`, `source_video`, `prompt`,
    `negative_prompt`, `width`, `height`, `num_frames`, `frame_rate`, `lora_scale` and `seed`.
- **Stored prompt.** `get_prompt(<the name the `prompt` default references, minus `prompt:`>)` returns
  a prompt whose text is in the card's dual-panel form:
  - it contains "Reference shows";
  - it contains "Edited shows the same scene with natural colors restored";
  - it contains the trigger `COLORIZE`;
  - it contains "only color information differs";
  - its `intended_model` names LTX-2.5.
- **Document.** In the full `get_workflow` document, the pipeline step's LoRA is the Colorization weight
  above from that repo. Its scale reads `variable:lora_scale`, and `reference_downscale_factor` is 1.
  The description:
  - says the template is for black-and-white or washed-out source footage;
  - says to lower `lora_scale` toward 0.8 if it oversaturates or bleeds.
- **Registry.** `list_loras(model="Lightricks/LTX-2.5-Diffusers")`: `ltx-2.5/ic-colorization` is
  `status: proven`, with `workflow: null` and an `evidence` item naming `templates/ltx2/restore-colorize`.
- **Skill.** The `dw:ltx-2.5` skill:
  - has a route row naming `restore-colorize` and saying it is for black-and-white or washed-out
    footage;
  - mentions colourising in its description.
  M-F223's skill points (the `alpha-matte` row, no Clean-Plate or Day-To-Night row) still hold.
It is a **finding** if any of the following holds:
- the template is missing, or has no `cost`;
- `lora_scale` is absent or not 1.0;
- the prompt is inline or missing any of the four phrases;
- the constraints differ from deblur's;
- the description, registry or skill misses a point above.
cleanup: none. Discovery only.
metrics: none.

### M-F229 — `restore-colorize` on a black-and-white clip gives a colour clip at the source's size, keeping subject, framing and motion
source: tester, spec for #1080 from #1064's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F227. Paid: one LTX-2.5 job at 960×544×121 on lem (RTX 3090), the shape of
M-F014's restore runs. Workspace `regression-model-specific`.
Setup: `asset:ic-colorize/src-bw-124f.mp4` (see Fixtures). Make it if it's missing. Before running,
confirm it's grey: `get_output_frames(at=["frame:60"])` shows no colour.
**Plan v10 (Q10 (a)).** Don't make this run with the stored default prompt: M-F292 makes it with a
clip-matched `prompt` and replaces the "In colour" expectation below. The shape, same-scene,
oversaturation-rerun and cleanup clauses below are judged on M-F292's run. A grey result from the stored
default prompt is the documented limit (M-F295) and not a finding; "stays grey" in the finding line
below means grey on M-F292's run.
Steps:
1. `get_gallery_metadata` on the source.
2. `validate_workflow(name="templates/ltx2/restore-colorize", workspace="regression-model-specific",
   arguments={"source_video": "asset:ic-colorize/src-bw-124f.mp4", "seed": 1080})`, and bind
   `acknowledged_cost`.
3. `run_workflow(..., note="M-F229 colorize bw", wait_seconds=55)`, then `wait_for_job`.
expected:
- The job succeeds, with no warning except, at most, an audio fit/trim notice of the kind
  `restore-deblur`'s output carries.
- **Shape.** `get_gallery_metadata` on the final file: **960×544** (the source's size), **121** frames,
  24 fps.
- **In colour.** `get_output_frames` on the final at `frame:0`, `frame:60` and `frame:120`:
  - each shows plainly non-grey colour: skin, clothing and background in distinct, natural hues;
  - frames that are still grey, or tinted with one flat cast (sepia, all-blue), are a finding;
  - heavy oversaturation or colour bleeding across object edges is the plan's risk. Record it as
    "oversaturates at 1.0", then rerun once with `"lora_scale": 0.8`. If that's clean, the stage passes
    with a note. If both are poor, the result is "loadable, not good at 24 GB" and goes on the stage.
- **Same scene.** At each of those frames, against the source at the same frame (`compare_outputs` or
  side-by-side `get_output_frames`):
  - the same subject is in the same position and pose, with the same framing and no crop or stretch;
  - between frames 0 and 120 the motion matches the source's.
  - Only colour differs: a changed subject, a new object or shifted framing is a finding.
It is a **finding** if the run fails, the final isn't 960×544×121 at 24 fps, it stays grey, or the scene
changes beyond colour.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for each job. Keep the
fixture.
metrics: `latency` (job `started_at`→`finished_at`, s), condition `960x544-121f` (and
`960x544-121f-scale0.8` if the rerun ran), to `regression-perf/M-F229.jsonl`.
amended: 2026-11-26, suite review: #1064 plan v10 Q10 (a) (approved; #1080 verified) made the caller write a clip-matched prompt and M-F292 supersede this case's run and colour arm; the stored default staying grey is the documented limit, so it is no longer a finding here

### M-F230 — the Open-H3 refiner is catalogued as a keyframe `trial` LoRA with a pinned NVlabs-derived file, its licence, and a note that the sharp branches aren't loaded; the tiled-refine guide quotes a measured time
source: tester, spec for #1081 from #1065's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 LoRA catalog, entry `minimax-h3/open-h3-regenerate-2k`. Free: discovery only.
Plan v1, with Don's "approve defaults", picks **Q1's default**: Kijai's refiner-only rank-384 extraction
(`Kijai/MiniMax-H3-experimental`), stacked at run time with `minimax-h3/turbo-4step-keyframe`. It is not NVlabs'
12.45 GB merged file, and not the community `..._open_regenerate_2k_r128_comfyui_bf16` file.
Steps:
1. `list_loras(model="MiniMaxAI/MiniMax-H3")`, then the same with `status="trial"`, and with `workflow="ref2va"`.
2. `get_guide("workflows", section="Refining above 768p in tiles")`.
expected:
- Step 1 lists `minimax-h3/open-h3-regenerate-2k` with these fields:
  - `status: "trial"`;
  - `workflow` `["t2va","fl2va"]`;
  - `base_models` containing `MiniMaxAI/MiniMax-H3`;
  - `model_name` `Kijai/MiniMax-H3-experimental`, with a `weight_name` naming the refiner extraction at rank 384.
    Under Q1's alternative it would be NVlabs' `Efficient-Large-Model/Open-H3-Regenerate-2K` merged file. That
    is a note, not a finding, only if a comment on #1065 or #1081 records the switch;
  - a `revision` that is a 40-hex commit, not a branch name and not missing;
  - `license` `minimax-h3-community`;
  - a non-empty `use_when` about redrawing or refining a 768p draft at a higher size (the refine step);
  - a `description` saying the sharp-curve (AdaLN) branches are **not** loaded, and that alpha is left to the
    file (no stated `lora_alpha` field forcing one).
- The entry appears in the `status="trial"` listing and **not** in the `workflow="ref2va"` listing.
- No catalog entry points at a `..._r128_comfyui_bf16` file, from any repo.
- Step 2: the section no longer says "25-30 min" or "not measured" for the tiled refine. It quotes a measured wall
  time, about 12 min per the plan, though the figure itself is the doc's to set.
- If #1081's gate has failed (#1082 closed `not planned`), the entry is `status: "rejected"` instead. Its
  `evidence` or description must then cite the probe job and the reason (not loadable, not fitting, or not better).
  That counts as a pass.
It is a **finding** if:
- the entry is missing, or its status is neither of the above;
- `workflow` includes `ref2va`;
- the licence, the revision pin or the sharp-branch note is missing;
- it points at the community r128 file;
- the guide still carries the unmeasured 25-30 min figure.
cleanup: none.
metrics: none.

### M-F233 — `refine_sigmas` with the regenerate recipe validates, at its boundaries and with `refine_tiles`, and the guide documents it with that example
source: tester, spec for #1082 from #1065's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 refine (`refine_strength`, new `refine_sigmas`). Free: validation and discovery.
Q3's default holds: `refine_sigmas` and `num_inference_steps` are both required, and must agree
(`len(refine_sigmas) == num_inference_steps`).
Carriers:
- `F` is M-F096's refine example, inline, with the refine step's arguments changed to `refine_strength: 0.909375`,
  `num_inference_steps: 4`, `refine_sigmas: [0.909375, 0.857143, 0.666667, 0]`.
- `T` is M-F173's tiled workflow, inline, with the same three changes.
Steps:
1. `get_guide("workflows", section="Explicit refine sigmas")`. Validate its example as written.
2. `get_pipeline_signature` on the H3 pipeline, as M-F113 calls it.
3. `validate_workflow` on each carrier and variant below, in workspace `regression-model-specific`.
- (a) `F` as given.
- (b) `T` as given (tiles allowed, same schedule per tile).
- (c) Two points, the smallest legal list: `refine_sigmas: [0.909375, 0]` with `num_inference_steps: 2`.
- (d) First point within tolerance: `[0.9093755, 0.857143, 0.666667, 0]` (off by 5e-7).
- (e) Last point as integer `0` and as float `0.0`.
- (f) The recipe at a lower strength: `refine_strength: 0.2`, `num_inference_steps: 5`,
  `refine_sigmas: [0.2, 0.15, 0.1, 0.05, 0]`.
expected:
- Step 1:
  - The section exists and states the rules: ≥2 points, strictly decreasing, first = `refine_strength`, last 0,
    count = `num_inference_steps`, needs `refine_strength`.
  - It says `refine_sigmas` replaces the shift grid for both video and audio.
  - Its example is the regenerate recipe (0.909375 / 0.857143 / 0.666667 / 0, `num_inference_steps` 4), and it
    validates clean.
- Step 2: the signature lists `refine_sigmas` beside `refine_strength` and `refine_tiles`.
- (a)–(f) are all `valid: true`, with no error and no warning that mentions `refine_sigmas`.
It is a **finding** if:
- the section is missing or doesn't use the recipe;
- the signature omits the input;
- any of (a)–(f) is refused;
- (b) is refused for combining with `refine_tiles`.
cleanup: none.
metrics: none.
amended: 2026-11-26, suite review: pointed the signature call at M-F113, which is where the retired M-F177 itself pointed; nothing else changed.

### M-F234 — `validate_workflow` and `run_workflow` refuse each broken `refine_sigmas` rule, naming the rule, and queue nothing
source: tester, spec for #1082 from #1065's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 refine with `refine_sigmas`; `templates/sd15` (or the SD 1.5 template M-F174 (q)
uses) as a non-H3 step. Free.
The carrier is M-F233's `F`. Each probe changes only the refine step:
- (a) not decreasing: `[0.909375, 0.6, 0.666667, 0]`;
- (b) not strictly decreasing (a repeat): `[0.909375, 0.857143, 0.857143, 0]` with `num_inference_steps` 4;
- (c) first point differs from `refine_strength`: `[0.9, 0.857143, 0.666667, 0]`;
- (d) first point off by just over the tolerance: `[0.909377, 0.857143, 0.666667, 0]` (2e-6);
- (e) last point isn't 0: `[0.909375, 0.857143, 0.666667, 0.1]`;
- (f) last point is negative: `[0.909375, 0.857143, 0.666667, -0.1]`;
- (g) count too short: the recipe list with `num_inference_steps: 5`;
- (h) count too long: the recipe list with `num_inference_steps: 3`;
- (i) one point: `[0.909375]` with `num_inference_steps: 1`;
- (j) empty: `[]`;
- (k) `refine_sigmas` kept, `refine_strength` removed;
- (l) not numbers: `["0.909375", "0.857143", "0.666667", "0"]`;
- (m) not a list: `0.909375`;
- (n) on the SD 1.5 template's pipeline step, with `refine_strength: 0.2` and `refine_sigmas: [0.2, 0]`.
For each, also call `run_workflow(..., acknowledged_cost=true, workspace="regression-model-specific")`. Note
`list_jobs` before and after.
expected:
- Every probe is `valid: false`. The error is at the refine step's `refine_sigmas`, or at
  `refine_strength`/`num_inference_steps` where that's the half that's wrong, and names the rule:
  - strictly decreasing for (a) and (b);
  - first point must equal `refine_strength` for (c) and (d);
  - must end at 0 for (e) and (f);
  - the count must match `num_inference_steps` for (g) and (h);
  - at least 2 points for (i) and (j);
  - requires `refine_strength` for (k);
  - numbers/list for (l) and (m);
  - not an input of that pipeline, or H3-only, for (n).
  - Where a probe breaks two rules (for example (i) breaks the count and the minimum), naming either rule
    passes.
- No probe queues a job: `run_workflow` refuses each with the same rule, and `list_jobs` is unchanged.
It is a **finding** if:
- any probe validates;
- an error doesn't name `refine_sigmas` (or the paired argument) and the rule;
- a probe queues and fails in the pipeline: refused too late, which is what "enforced at both static and run
  time" rules out.
cleanup: `delete_output(job_id=...)` for any job (none should exist).
metrics: none.

### M-F235 — a 768p refine with explicit `refine_sigmas` runs 3 denoise steps, keeps base audio, and doesn't reuse the shift-grid refine from the step cache
source: tester, spec for #1082 from #1065's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 t2va 960×544 + `upscale_h3_latents` + H3 refine at 1344×768 (M-F098's shape, the
cheap one, not the 1080p arm). GPU: two short refine passes, about M-F098's run A each; `wait_seconds=55`, then
`wait_for_job`.
Setup: `save_workflow` M-F096's refine example as `m-f235-h3-sigmas`, with `num_frames` 124 and `seed` 42.
Give the refine step these variables:
- `refine_strength` (default 0.909375);
- `num_inference_steps` (default 4);
- `refine_sigmas` (default `[0.909375, 0.857143, 0.666667, 0]`).
Steps, in workspace `regression-model-specific`:
1. Run S: validate, then `run_workflow(name="m-f235-h3-sigmas", acknowledged_cost=..., note="M-F235 explicit
   sigmas", wait_seconds=55)`.
2. Run G: the same workflow with the refine step's `refine_sigmas` removed (save it as `m-f235-h3-grid`,
   same id-insensitive content otherwise), so it runs the shift grid at 0.909375 / 4 points.
3. `get_job` and `get_job_events` on both. `get_gallery_metadata` and `get_output_frames(at=[0, 2.5, 5.0])` on
   both refined mp4s.
expected:
- **S.**
  - The job succeeds.
  - Its refine step shows **3** denoise evaluations (progress total 3).
  - The refined mp4 is 1344×768, 124 frames, 24 fps, with exactly one audio stream: the base's, with the same
    duration to within a frame.
  - No warning mentions `refine_sigmas`.
- **G.**
  - The job succeeds, also with 3 evaluations.
  - Its refine step is **not** served from the step cache (its manifest has no `reused` refine step), while base
    and upscale may be. A refine reused across a different schedule would mean the cache key ignores
    `refine_sigmas`.
- **Picture.** S and G are each a coherent picture of the #500-shaped scene at the base's composition level. At
  σ 0.91 detail is expected to differ from the base. Record a one-line description of each; how they differ is
  not judged here.
It is a **finding** if:
- either job fails;
- S doesn't run exactly 3 evaluations;
- the size, frames or audio are wrong;
- G's refine step is reused from S's cache.
cleanup:
- `delete_output(job_id=...)` for both jobs;
- `delete_workflow("m-f235-h3-sigmas")` and `delete_workflow("m-f235-h3-grid")`.
metrics: `refine_s` and `refine_evals` per job, conditions `768p-s0.909-sigmas` and `768p-s0.909-grid`, to
`regression-perf/M-F235.jsonl`. The first run seeds the file.

### M-F243 — a full-frame H3 refine whose width/height don't match the upscaled canvas is refused at validate, naming both sizes
source: tester, verified in #1087 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 t2va (`MiniMaxAI/MiniMax-H3`, ModularPipeline) base → `upscale_h3_latents` → H3 refine
(`refine_strength`, no `refine_tiles`). Free: validation only. Workspace `regression-model-specific`.
Carrier `C`: an inline workflow with three steps. `base` is an H3 t2va pipeline step with `width` 1344, `height` 768,
`num_frames` 124, `num_inference_steps` 5 and `output` `["videos","audio","sampling_rate","latents"]`. `up` is
`upscale_h3_latents(latents: previous_result:base.latents, width: 1920, height: 1088)`. `refine` is an H3 t2va
pipeline step with `latents: previous_result:up`, `refine_strength: 0.909375`, `num_inference_steps: 4` and
`hold_audio: previous_result:base.audio`. `load_components` `{"dtype": "torch.bfloat16"}` is enough on both pipeline
steps. Validate each probe:
- (a) `C` with no `width`/`height` on `refine` (the #1087 repro; job `fc673788417c` failed at the denoise this way);
- (b) `C` with refine `width: 1920, height: 1088`;
- (c) `C` with refine `width: 1920, height: 1024`;
- (d) `C` with base at 960×544, `up` to 1344×768, and no `width`/`height` on `refine`.
expected:
- (a) `valid: false` at `steps[2].pipeline.arguments.refine_strength`. The message names the canvas (1920x1088), says
  the step sets no width so its layout falls to 1344x768, and says to set width 1920 and height 1088.
- (b) `valid: true`, with no refine error.
- (c) `valid: false` at the same path, naming `height` 1024 and the canvas 1920x1088 (set it to 1088).
- (d) `valid: true`. The canvas is the layout default, so omitting the size is fine.
It is a **finding** if (a) or (c) validates, since the run would then fail about six minutes in at
`index_copy_()`, or if (b) or (d) is refused.
cleanup: none (no job is queued).
metrics: none.

### M-F244 — the workflows guide's "Regional edit" section states the mask rules and what stays unchanged, and carries the measured `refine_strength` bands, the conditions they were measured under, and the shifted-σ meaning
source: tester, spec for #1077 from #1062's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 regional edit (`source_video` + `mask_image`/`mask_video` +
`refine_strength` on a t2va step) docs. Free: discovery only. This case has two arms: the section and its
mask rules (plan v1), and plan v2's docs added to it. Where the mask-rules arm's strength bullet (1.0
regenerates, 0.4 reworks lightly) and the bands arm differ, the bands arm is the plan's current wording.
Steps:
1. `get_guide("workflows", section="Regional edit")`.
2. `get_guide("workflows")` (the index form). Find the "Regional edit" section and its position
   relative to the refine section ("Promoting an H3 take to 768p in latent space" or its successor), and
   confirm no second, conflicting strength table lives in another section (the refine section may point
   at this one).
expected, the section and its mask rules:
- The section exists and sits beside the refine section, either directly before or directly after it.
- It names `source_video`, `mask_image`, `mask_video`, `mask_grow`, `refine_strength` and
  `hold_audio`, and states these rules:
  - `source_video` must match the step's `width`, `height` and `num_frames`;
  - white means regenerate, and the mask is binarized at 128;
  - the grain is the patch grid, 16 px × patch size in space and about 4 pixel frames per latent
    frame in time;
  - `mask_grow` dilates by whole cells and defaults to 1;
  - an empty mask is refused;
  - `refine_strength` is required with a mask, where 1.0 regenerates from noise and lower values
    rework lightly (e.g. 0.4);
  - `hold_audio` is still required, normally the `source_video` itself.
- It says the area outside the mask comes back **near-identical, not bit-identical**, because
  there is no paste-back.
- It has a worked example that is a complete step (it passes as M-F215's carrier shape) and lists
  the refused combinations: a mask with `refine_tiles`, a chained step, a non-H3 step, or both
  mask kinds.
expected, the bands:
- **The bands**, as a table or a list, each with what happens inside the mask:
  - up to 0.85 (0.8 and 0.85 named or covered by "≤0.85"): a light rework, re-detail only; the source's
    objects and colours stay;
  - 0.9: a held object is replaced, while the person, pose and clothing hold;
  - 0.95: garments are reworked too, and identity (face, hair, pose) mostly holds;
  - 1.0: a fresh generation inside the mask, which loses identity.
- It says a large recolour of a big region (dark to bright) doesn't land below 1.0, stated as a limit,
  not a promise that the prompt lands at lower strengths.
- **The conditions**: the bands were measured on one take, one seed, 5 turbo steps at `video_shift` 6,
  and another shift or step count moves them.
- **The shifted-σ note**: `refine_strength` is the start σ on the **shifted** sigma grid (the same one
  `refine_tiles` uses), so the useful range sits high. Either the formula (u = s / (shift − (shift−1)·s),
  i.e. s / (6 − 5s) at shift 6) or at least one worked value (0.8 → about 0.40, 0.9 → about 0.60,
  0.95 → about 0.76 of the unshifted schedule). Values within ±0.02 of these meet it.
- Its worked example (the one the mask-rules arm checks) uses a strength from the bands, 0.9 or 0.95, not
  0.4 or 0.8 presented as a region change.
It is a **finding**, on the mask-rules arm, if the section is missing, if it omits any argument or rule
above, or if it promises a bit-identical outside.
It is a **finding**, on the bands arm, if the bands are missing or contradict the list above, if the section
still says 0.8 (or any value below 1.0) changes the region "per the prompt" in general, if the measurement
conditions or the shifted-σ meaning are missing, or if another section gives different bands.
cleanup: none.
metrics: none.

absorbs: M-F214 (merged 2026-11-26, suite review)
- M-F214: tester, spec for #1077 from #1062's plan v1 (claude-opus-5-5 via anthropic)

### M-F245 — a regional edit at `refine_strength` 0.9 replaces the held object while identity and pose hold, logs a regional-edit event, keeps the outside close, and keeps the take's audio; the `regional-edit` template at its defaults, overriding only `source_video`, `mask_image` and `prompt`, does the same
source: tester, spec for #1077 from #1062's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 t2va regional edit at 960×544, 124 frames, with the turbo LoRA (about one
`video-with-audio` pass). GPU on lem. Workspace `regression-model-specific`. This is plan v2's amended
M-F218: the strength moves from 0.8 to 0.9, the inside check no longer needs the prompt's colour to land,
and a job-event check is added.
Template arm: `templates/minimax/regional-edit` at its defaults (`refine_strength` 0.9,
`num_inference_steps` 5). GPU on lem, at the template's listed cost, a second job. This is plan v2's
amended M-F222: the default is 0.9, and the inside check is the carrier arm's (object replaced, identity
holds), not "the prompted change lands".
Setup: M-F215 (masks and carrier RE, with the setup's record of what `region.png` covers).
Steps, carrier arm:
1. Take RE and set `refine_strength: 0.9`, `seed: 1062`, `mask_grow` absent (default 1). Set `prompt` to
   describe the take's scene as the setup saw it, with the masked person "wearing a bright red raincoat"
   (the prompt the plan's sweep used). `validate_workflow` it and bind `acknowledged_cost`.
2. `run_workflow(..., note="M-F245 regional edit 0.9", wait_seconds=55)`, then `wait_for_job` until done.
3. `get_job_events(<job>)`.
4. `get_gallery_metadata` on the output mp4.
5. `get_output_frames(<mp4>, at=[0.5, 2.5, 4.5])`, and the same on `asset:qa-cast/ep6-cold-open.mp4`.
6. Read the white box of `region.png` from M-F215's `get_output_image`. Grow it by 32 px on each side.
   `compare_outputs(names=["asset:qa-cast/ep6-cold-open.mp4", <mp4>], at=[0.5, 2.5, 4.5], crop=<a box
   wholly outside the grown box>)`, then again with `crop` = the region's own (ungrown) box.
7. `get_output_audio(<mp4>)`, and `get_output_frames(..., hear=1)` on the output and the source at the
   same times.
Steps, template arm:
8. `validate_workflow` on `templates/minimax/regional-edit` with `arguments` holding only
   `source_video: "asset:qa-cast/ep6-cold-open.mp4"`, `mask_image: "asset:h3-mask/region.png"` and
   `prompt` (step 1's prompt). Bind `acknowledged_cost`.
9. `run_workflow(..., note="M-F249 regional-edit template 0.9", wait_seconds=55)`, then `wait_for_job`.
10. Run steps 3–7 on this job's output.
expected, carrier arm:
- The job succeeds. The output is 960×544, 124 frames at 24 fps, with one audio stream lasting the clip.
- **Events:** exactly one regional-edit `log` event for the step. It names a regenerated cell count and a
  kept cell count (both above 0 and summing to the total; `mask_grow` 1 grows the region by a cell on each side, so regenerated can exceed the share `region.png` covers), `mask_grow` 1 and `refine_strength` 0.9. No error event.
- **Inside the mask:** the region's content visibly changed at every sampled time; an object the person
  holds or wears is replaced or reshaped (the sweep saw the cup become a different cup). The person's
  face, hair and pose are still the source's, and their motion follows the take. The prompt's red
  raincoat is **not** required, and its absence is not a finding.
- **Outside the mask:** the outside crop measures close to the source, SSIM ≥ 0.95 (the sweep measured
  0.977), or whatever "near-identical" figure M-F244's section states if it is lower. Not bit-identical,
  which is expected.
- The region crop measures clearly further from the source than the outside crop (the sweep measured
  about 0.78); an inside SSIM ≥ 0.9 means the region didn't change.
- The audio is the take's own track at the same times, not new sound.
expected, template arm:
- The job succeeds. Wall time is within 25% of the template's listed `cost`, with a cold load stated.
- The output is 960×544, 124 frames at 24 fps, with the take's audio.
- The regional-edit event names `refine_strength` 0.9 and `mask_grow` 1.
- Inside the mask the content changed while the person's face, hair and pose hold; outside, the crop
  meets the carrier arm's threshold; no seam at the mask boundary.
It is a **finding**, carrier arm, if the run fails, the event is missing or misreports the strength or
`mask_grow`, the region comes back unchanged, the person's identity or pose is lost (a fresh generation
inside the mask at 0.9), the outside visibly shifts or measures under the threshold, a hard seam shows at
the mask boundary, or the audio isn't the source's. The seed is pinned, so a judgment that differs on a
rerun is worth reporting.
It is a **finding**, template arm, if the run fails, needs any argument beyond the three, runs at a
strength other than 0.9, loses the person's identity, changes the unmasked area or the audio, or is far
outside its listed cost.
cleanup: `delete_output(job_id=...)` on both jobs. After the last #1062 case, `delete_asset` each
`h3-mask/` asset.
metrics: template arm: `wall_minutes`, to `regression-perf/M-F249.jsonl` on each run. Carrier arm: none.

absorbs: M-F249 (merged 2026-11-27, suite review, pass 2)
- M-F249: tester, spec for #1078 from #1062's plan v2 (claude-opus-5-5 via anthropic)

### M-F246 — a `source_video` step with no mask validates as a whole-take re-denoise and its event says so
source: tester, spec for #1077 from #1062's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 t2va with `source_video` and no mask (the plan's "refine_strength gets latents
from a file", and v2's observability item: "an unmasked edit says it re-denoises the whole take"). Step 1
is free; step 2 is GPU, about one `video-with-audio` pass. Workspace `regression-model-specific`.
Setup: M-F215 (carrier RE).
Steps:
1. RE with `mask_image` removed (`source_video`, `refine_strength: 0.9` and `hold_audio` kept), `seed`
   1062, prompt describing the take with no change asked. `validate_workflow`, binding
   `acknowledged_cost`.
2. `run_workflow(..., note="M-F246 source_video no mask 0.9", wait_seconds=55)`, `wait_for_job`, then
   `get_job_events(<job>)` and `compare_outputs(names=["asset:qa-cast/ep6-cold-open.mp4", <mp4>],
   at=[0.5, 2.5, 4.5])` without a crop.
expected:
- Step 1 is `valid: true` with a `plan.estimate`; no "mask required" error and no mask-related warning.
- Step 2 succeeds at 960×544, 124 frames, 24 fps, with the take's audio.
- The job's `log` event for the step says the whole take is re-denoised (no kept cells, or words to that
  effect) and names `refine_strength` 0.9.
- The output follows the take's composition and subjects (it started from the source's latents, not from
  noise): the uncropped comparison is clearly closer to the source than an unrelated generation would be,
  and the frames show the same person and setting.
It is a **finding** if step 1 is refused, the event is missing or claims kept cells, or the output is a
fresh generation unrelated to the take.
cleanup: `delete_output(job_id=...)`.
metrics: none.

### M-F248 — the `minimax-h3` skill's regional-edit branch picks `refine_strength` from the measured bands and says a big recolour isn't a regional edit's job
source: tester, spec for #1078 from #1062's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: the `dw:minimax-h3` skill as loaded from `develop`. Free. This is plan v2's change to
M-F221's strength bullet ("about 0.5 for a light change, 1.0 to replace the region"); M-F221's other
checks stand.
Steps: load the `dw:minimax-h3` skill and find the "fix one region of a good take" branch.
expected:
- It picks `refine_strength` from the bands: ≤0.85 a light rework, 0.9 to replace an object, 0.95 to
  rework clothing, 1.0 a fresh generation inside the mask that loses identity. It names 0.9 as the
  template's default.
- It says a large recolour of a big region needs 1.0 and gives up identity, so it isn't a regional
  edit's job (or points at a fresh take instead).
- It doesn't promise that the prompt lands inside the mask at any strength below 1.0.
- Its numbers agree with M-F244's guide section.
It is a **finding** if the branch still gives 0.5 / 1.0 guidance, omits the bands or the recolour limit,
or disagrees with the guide.
cleanup: none.
metrics: none.

### M-F252 — `restore_to_source` writes the rate the caller picks: the fit record's source rate with `"source"`, the input's rate when omitted, a number when given, and never changes the frame count
source: tester, spec for #1079 from #1064's plan v4 (claude-opus-5-5 via anthropic)
Model/pipeline: `fit_to_model` and `restore_to_source` only. CPU, no model, no GPU time beyond the
queue. Workspace `regression-model-specific`. This is plan v3's engine change tested over MCP: an 8 fps
source is fitted, and a 24 fps clip at the fitted size stands in for the model's output.
Setup: `P8` = `asset:ic-alpha/src-384x544-97f-8fps.mp4` (8 fps, 97 frames) and `P` =
`asset:ic-alpha/src-384x544-97f.mp4` (24 fps, 97 frames). Make either if missing, and check `P` is
24 fps (Fixtures).
Steps:
1. `save_workflow(name="m-fps-restore", ...)`: a task-only workflow with these steps, each `back_*`
   result `video/mp4` with **no** `fps`, and a distinct `file_base_name`:
   - `fit`: `fit_to_model(video=P8, width=384, height=544, num_frames=97, mode="letterbox")`, `save: false`;
   - `back_src`: `restore_to_source(video=P, fit="previous_result:fit.fit", fps="source")`;
   - `back_none`: the same without `fps`;
   - `back_12`: the same with `fps=12`.
   If the fit step's result can save its record, save it too and read it: it carries `source_fps` 8.
2. `validate_workflow`, then `run_workflow(workflow_path="m-fps-restore", workspace="regression-model-specific", acknowledged_cost=..., wait_seconds=55)`.
3. `get_gallery_metadata` on each `back_*` file. `get_job_events` for the job.
expected:
- The job succeeds.
- `back_src`: **8 fps**, 97 frames, 384×544, about 12.1 s.
- `back_none`: **24 fps**, 97 frames (today's behaviour: the input video's rate).
- `back_12`: **12 fps**, 97 frames.
- Each is the same frames: `compare_outputs` between `back_src` and `back_none` at `frame:0`, `frame:48`
  and `frame:96` (frame-indexed, not by time) measures them identical or near it. Only the rate
  differs; no frame was dropped or duplicated to retime.
- If step 1's saved record is readable, it has a `source_fps` of 8.
It is a **finding** if `back_src` isn't 8 fps, `back_none` isn't 24, `back_12` isn't 12, any frame count
isn't 97, or the frames differ between arms (a resample where a relabel was promised).
cleanup: `delete_output(job_id=<id>)`, then `delete_workflow("m-fps-restore")`. Keep the fixtures.
metrics: none.

### M-F253 — `alpha-matte` on an 8 fps source writes the matte at 8 fps with the source's frame count by default, and at 24 fps with the same count when `frame_rate=24`
source: tester, spec for #1079 from #1064's plan v4 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F223. Paid: two LTX-2.5 jobs at the default 960×544 working size on lem (RTX
3090), 97 frames each. Workspace `regression-model-specific`, `"seed": 1079`.
Setup: `P8` = `asset:ic-alpha/src-384x544-97f-8fps.mp4` (Fixtures). Make it if missing. Confirm with
`get_gallery_metadata` that it is 8 fps and 97 frames.
Arms (validate, bind `acknowledged_cost`, `run_workflow(..., note="M-F253 <arm>", wait_seconds=55)`,
then `wait_for_job`, as M-F225):
- **follow**: `arguments={"source_video": P8, "num_frames": 97, "seed": 1079}`, no `frame_rate`.
- **override**: the same plus `"frame_rate": 24`.
expected:
- Both jobs succeed.
- **follow.** `get_gallery_metadata` on the final: 384×544, **97 frames at 8 fps**, so its duration
  (about 12.1 s) matches the source's within one frame. No audio stream. `job.warnings` has no
  frame-rate warning (the file is written at the rate the source carries).
- **override.** 384×544, **97 frames at 24 fps** (about 4.0 s). The frame count is unchanged. A
  warning that the file is written at a rate other than the source's is allowed here; record it.
- **The frames are the same matte.** `compare_outputs` between the two finals at `frame:0`, `frame:48`
  and `frame:96` measures them identical or near it (same seed, same model rate of 24): `frame_rate` only
  relabels the file. A grey matte that tracks the subject, as M-F225 defines it, at `frame:48` of the
  follow arm, aligned with `P8` at `frame:48`.
It is a **finding** if any of the following holds:
- the follow arm isn't 8 fps, or its frame count isn't 97;
- the override arm isn't 24 fps, or `frame_rate` changed the frame count;
- the two arms' frames differ beyond encoding noise (the model was conditioned on the variable, not on
  the fixed 24);
- the follow arm warns about its rate.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for both jobs. Keep the
fixture.
metrics: none.

### M-F256 — `restore-colorize` on an 8 fps black-and-white source comes back in colour at 8 fps with the source's frame count by default, and at 24 fps with the same count when `frame_rate=24`
source: tester, spec for #1080 from #1064's plan v4 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F227. Paid: two LTX-2.5 jobs at the 960×544 working size, 97 frames each, on lem
(RTX 3090). Workspace `regression-model-specific`, `"seed": 1080`.
Setup: `B8` = `asset:ic-colorize/src-bw-960x544-97f-8fps.mp4` (Fixtures). Make it if missing. Confirm
it is 8 fps, 97 frames, and grey at `frame:48`.
**Plan v10 and v12 (Q10 (a), Q12 (a)).** Both arms also pass the fixture's clip-matched `prompt` (`P_8`,
written as M-F294 says), the same text on both. The colour clauses below are judged as M-F294 records
them: since #1114 verified, a final that stays grey on this 8 fps fixture is the documented limit
(M-F295), recorded and not a finding, while a flat cast or colours unlike those named on an arm that
colours still is. Every other expectation stands and still fails the case.
Arms (validate, bind `acknowledged_cost`, `run_workflow(..., note="M-F256 <arm>", wait_seconds=55)`,
then `wait_for_job`):
- **follow**: `arguments={"source_video": B8, "num_frames": 97, "seed": 1080}`, no `frame_rate`.
- **override**: the same plus `"frame_rate": 24`.
expected:
- Both jobs succeed.
- **follow.** `get_gallery_metadata` on the final: **960×544, 97 frames at 8 fps**, its duration
  (about 12.1 s) matching the source's within one frame. `job.warnings` has no frame-rate warning.
- **override.** 960×544, **97 frames at 24 fps**. The frame count is unchanged. A rate warning is
  allowed; record it.
- **In colour, same scene.** `get_output_frames` on the follow final and on `B8` at `frame:0`,
  `frame:48` and `frame:96`: the final is in natural colour as M-F229 defines it, with the same subject,
  position, pose and framing as the source frame at the same index.
- `compare_outputs` between the two finals at those frame indices measures them identical or near it:
  `frame_rate` only relabels the file.
It is a **finding** if any of the following holds:
- the follow arm isn't 8 fps or isn't 97 frames;
- the override arm isn't 24 fps or changed the frame count;
- either final stays grey or changes the scene beyond colour;
- the two arms' frames differ beyond encoding noise;
- the follow arm warns about its rate.
Oversaturation follows M-F229's one rerun at `lora_scale` 0.8, on the follow arm only.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for each job. Keep the
fixture.
metrics: `latency` (job `started_at`→`finished_at`, s), condition `960x544-97f-8fps`, to
`regression-perf/M-F256.jsonl`. The first run seeds the file.
amended: 2026-11-26, suite review: #1064 plan v10 Q10 (a) and plan v12 Q12 (a) (Don, 2026-10-31; #1114 verified) made grey on the 8 fps fixture the documented limit; the case now points at M-F294's prompt and colour record instead of calling grey a finding

### M-F257 — `restore-colorize` on a portrait black-and-white source comes back at the source's own size, with no letterbox band and no colour bleeding in from the padding
source: tester, spec for #1080 from #1064's plan v4 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F227. Paid: one LTX-2.5 job at the 960×544 working size, 97 frames, on lem.
Workspace `regression-model-specific`, `"seed": 1080`. This is the plan's letterbox-bars risk: the
fit pads a 384×544 source out to 960×544 with black, the model reads the padding, and `final` crops it
off.
Setup: `BP` = `asset:ic-colorize/src-bw-384x544-97f.mp4` (Fixtures; 384×544, 97 frames, 24 fps, grey).
Make it if missing.
**Plan v10 and v12 (Q10 (a), Q12 (a)).** The run also passes the fixture's clip-matched `prompt` (`P_P`,
written as M-F294 says). The colour and no-bleed clauses below are judged as M-F294 records them: since
#1114 verified, a final that stays grey on this portrait fixture is the documented limit (M-F295),
recorded and not a finding (no-bleed is then "not judgeable (grey)"), while a cast, colours unlike those
named or edge bleed on a final that colours still is. Size, rate, no band and not squeezed stand and
still fail the case.
Steps:
1. `validate_workflow(name="templates/ltx2/restore-colorize", workspace="regression-model-specific",
   arguments={"source_video": BP, "num_frames": 97, "seed": 1080})`, bind `acknowledged_cost`.
2. `run_workflow(..., note="M-F257 colorize portrait", wait_seconds=55)`, then `wait_for_job`.
3. `get_gallery_metadata` on the final; `get_output_frames` on the final and on `BP` at `frame:0`,
   `frame:48` and `frame:96`; `assess_output` on the final.
expected:
- The job succeeds.
- **Size and rate are the source's.** The final is **384×544**, 97 frames at **24 fps**. A 960×544
  final is the padding baked in.
- **No band.** No black or flat-coloured strip runs down either side of any sampled frame; the frame
  edges show the same picture content as `BP`'s at the same index (`assess_output` reports no border
  or letterbox, if it reports one at all).
- **No bleed from the padding.** The leftmost and rightmost ~32 px columns of each sampled frame carry
  the scene's own colours, continuous with the interior: no tint, glow, colour fringe or smeared hue
  along the left and right edges that the interior doesn't have. Compare against the frame's centre.
- **In colour, same scene, not squeezed.** Natural colour as M-F229 defines it; the subject has the
  same position and proportions as in `BP` at the same frame, not stretched sideways or offset.
It is a **finding** if the final is the working size, a band survives, the edges carry colour that
bled in from the padding, the frame stays grey, or the subject is squeezed or displaced. On a bleed,
name the plan's risk (the build may switch the fit to `crop`); if it does, rerun this case on the
rebuilt template, and the size and no-band checks still apply.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")`. Keep the fixture.
metrics: `latency` (s), condition `portrait-384x544-97f`, to `regression-perf/M-F257.jsonl`.
amended: 2026-11-26, suite review: #1064 plan v10 Q10 (a) and plan v12 Q12 (a) (Don, 2026-10-31; #1114 verified) made grey on the portrait fixture the documented limit; the case now points at M-F294's prompt and colour record instead of calling grey a finding

### M-F258 — the `script-to-video` skill gives each shot an optional `join` (`continue`, `cut`, `cutaway`, `lead_in`), takes `opening_state` from the shot's source, and links `references/joins.md`
source: tester, spec for #1100 from #1093's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: the `dw:script-to-video` skill as loaded from `develop` (written for MiniMax H3). Free.
Steps: load the `dw:script-to-video` skill; read SKILL.md's step 2 (the shot list) and step 5, and
follow its link to `references/joins.md`.
expected:
- Step 2's per-shot shape has an optional `join` field with exactly four values: `continue` (the
  default, today's rule: open where the previous shot ended), `cut` (opens fresh), `cutaway` (an
  insert; the shot after it continues from the shot before it) and `lead_in` (this shot's last frame is
  the next shot's first frame). A shot with no `join` is `continue`.
- The old sentence "a shot's `opening_state` is the previous shot's `ending_state`" is gone. In its
  place, `opening_state` is the `ending_state` of the shot's **source**: the shot before it, or the
  shot before a cutaway when the shot follows one.
- Step 2 links `references/joins.md`, and the link resolves inside the skill (the file loads).
- Step 5 has a line on render order / re-roll that points at `references/joins.md`.
- SKILL.md does not claim that `join` is read by any template, task or the server: it's the agent's
  field.
- The `minimax-h3` skill's SKILL.md says nothing new about joins (the plan leaves it untouched).
It is a **finding** if any of the four values is missing or renamed, the default isn't `continue`, the
old `opening_state` sentence survives unqualified, the link is missing or dead, or the skill implies
the server reads `join`.
cleanup: none.
metrics: none.

### M-F259 — `joins.md` states the cutaway and lead-in recipes over existing templates, each named template resolves, the A-tail video reference is one line, not the recipe, and it states render order, re-roll invalidation and the attempt budget, with concat as assembly, not a chain splice
source: tester, spec for #1100 from #1093's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `dw:script-to-video`'s `references/joins.md` and SKILL.md, and the MiniMax H3 templates
`joins.md` names. Free (discovery calls only).
Steps:
1. Read `references/joins.md` from the loaded skill, and SKILL.md's seams/splices text (step 5 and the
   "never splice" rule).
2. For each catalog name it gives, `get_workflow(name=<name>, variables_only=true)`. At least
   `templates/minimax/image-to-video`, `templates/minimax/first-and-last-frame`,
   `templates/minimax/last-frame-only` and `templates/minimax/dialogue-short`.
3. `get_task("get_first_frame")` and `get_task("get_last_frame")`.
expected, the recipes:
- **Cutaway A, B, C**, as separate runs: render A; render B as its own shot (a `continue` off A's last
  frame through `image-to-video`, or a fresh `cut`; it says real B-roll is usually a cut); render C
  **from A, not B**: `get_last_frame` of A's output into `templates/minimax/image-to-video` for a
  silent or action C, or `templates/minimax/dialogue-short` with the same cast references for a talking
  C; C's prompt opens on A's ending state. Assemble A, B, C with `concat_videos` in **story order**,
  and check C's re-entry by comparing A's last frame with C's first (`get_output_frames`), not by the
  B→C seam.
- **One line**, not a recipe, names A's tail as a video reference (the `chain-video-continuity`
  pattern) for a C that picks up motion mid-action, and states its cost: a reference slot and the VRAM
  it takes.
- **Lead-in B → C**: render C first; `get_first_frame` of C's output; render B with
  `templates/minimax/first-and-last-frame`, `image` = B's own opening (A's last frame, or a still) and
  `last_image` = C's first frame; `templates/minimax/last-frame-only` when B has no fixed opening;
  concat in story order. It says to keep a lead-in short (a long first-and-last-frame shot drifts) and
  to look at the B→C frames, since the concat seam is a `hard_cut` and its jump check doesn't fire.
- One line says an LTX-2.5 `image-to-video` re-entry works the same way.
- Every catalog name in step 2 resolves (no "Unknown workflow"), and both tasks in step 3 exist and
  take a `video`.
expected, order, re-rolls and budget (`joins.md` and SKILL.md):
- **Render order follows sources, not the story**: a lead-in's target renders before the lead-in.
- **Re-rolling C invalidates the lead-in B** built on its first frame, so B is re-rendered after it,
  and the quote given before a re-roll covers **both** C and B.
- **Re-rolling A invalidates** any C that continues from it, and any cutaway taken off it.
- The skill's three-attempt budget per shot counts a forced re-render as an attempt on the
  **dependent** shot.
- "Never splice a re-rolled segment into a *chain* with concat" still stands, and the text says these
  joins are separate shots, so concat is the assembly, not a splice. No sentence contradicts the other.
It is a **finding**, on the recipes, if C's source is B or unstated, the lead-in doesn't render its target
first, a named template or task doesn't resolve, the A-tail video reference is presented as the default
route, or the concat order isn't story order.
It is a **finding**, on order, re-rolls and budget, if any of the four rules is missing, if a re-roll of C
is quoted without B, or if the skill reads as both forbidding and requiring concat for these shots.
cleanup: none.
metrics: none.

absorbs: M-F260 (merged 2026-11-26, suite review)
- M-F260: tester, spec for #1100 from #1093's plan v2 (claude-opus-5-5 via anthropic)

### M-F261 — a dialogue–cutaway–dialogue triple built per `joins.md`: C opens on A's scene, not B's, and the concat plays A, B, C with two cuts
source: tester, spec for #1100 from #1093's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 at the draft tier: `templates/minimax/video-with-audio` for A and B,
`templates/minimax/image-to-video` for C, each at its defaults (5 steps, turbo LoRA), 960×544,
124 frames. Paid: three H3 shots on lem plus one `concat_videos` join, each at its `validate_workflow`
estimate (today ≈4 min cold per shot). Workspace `regression-model-specific`. The instructions are the
`dw:script-to-video` skill's `references/joins.md`; this case uses its silent/single-frame re-entry route
for C so the A→C check has a pinned frame to compare. The `dialogue-short` route is M-F259's text check.
Steps (each H3 run: `validate_workflow` with `workspace="regression-model-specific"` and the arguments,
bind `acknowledged_cost`, then `run_workflow(..., wait_seconds=55)` and `wait_for_job`; prompts written
in the `minimax-h3` skill's prompt format):
1. **A** (`video-with-audio`, `"seed": 1093`, note `M-F261 A dialogue`): two people at a small café
   table by a window, medium two-shot, warm interior light; one says a short line to the other.
2. **B** (`video-with-audio`, `"seed": 1094`, note `M-F261 B broll`): a `cut` per `joins.md`: the
   rainy street outside, wide, passing traffic, no people from A. Not built from A.
3. **C** per `joins.md`'s cutaway recipe: `get_last_frame` of **A**'s output (not B's) as `image` into
   `image-to-video`, `"seed": 1095`, note `M-F261 C from A`; prompt: the same two people at the same
   table, the second answers with a short line.
4. Concat A, B, C in story order with `concat_videos`, in the call shape `joins.md` gives (an inline
   utility workflow over the three outputs if it gives none), note `M-F261 concat`.
5. `get_output_frames` on A's last frame, C's first frame and B's first frame; `get_gallery_metadata`
   and `assess_output` on the concat, and `get_output_frames` at frames 123/124 and 247/248 of it.
expected:
- All four jobs succeed. Every shot is 960×544, 124 frames at 24 fps, with an audio stream.
- **C re-enters A.** C's first frame and A's last frame show the same scene state: the same two people,
  the same table and window, the same framing family (a two-shot, not a wide street).
- **C is not B.** C's first frame shows no street, rain or traffic from B.
- **Story order, two cuts.** The concat is A, then B, then C (the frames sampled around 124 and 248
  show café → street → café), about 372 frames at 24 fps (less any trim the join reports), with audio.
  The join records two seams, both `hard_cut`; `assess_output` raises no seam problem it would also
  raise on any real picture cut.
It is a **finding** if C opens on B's scene, on a cold or unrelated scene, or with different people;
if the concat is out of story order or has more or fewer than two seams; or if following `joins.md`
literally can't produce C from A (name the step the text is missing).
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for all four jobs.
metrics: none.

### M-F262 — a lead-in pair built per `joins.md`: C renders first, B lands on C's first frame, and the B→C concat has no visible jump
source: tester, spec for #1100 from #1093's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 at the draft tier: `templates/minimax/video-with-audio` for C and
`templates/minimax/first-and-last-frame` for B, at their defaults except 960×544 for B (its default is
544×544), 124 frames. Paid: two H3 shots on lem plus one `concat_videos` join. Workspace
`regression-model-specific`. Instructions: `references/joins.md`'s lead-in recipe. Each run as in
M-F261's steps preamble.
Steps:
1. **C** (`video-with-audio`, `"seed": 1096`, note `M-F262 C target`): a woman opens a red front door
   and steps into a hallway, medium shot.
2. `get_first_frame` of C's output, per `joins.md`.
3. **B** (`first-and-last-frame`, `"width": 960, "height": 544, "seed": 1097`, note
   `M-F262 B lead-in`): `image` = a still of the same woman walking up a garden path toward the red door
   (make it with `get_last_frame` of a short run, or any still `joins.md` allows; record which),
   `last_image` = step 2's frame; prompt: she walks up the path to the door and reaches for it.
4. Concat B, C in story order, note `M-F262 concat`.
5. `get_output_frames` on B's last frame and C's first frame; on the concat, frames 121–126;
   `get_gallery_metadata` on the concat.
expected:
- All jobs succeed; C was run before B (job order on the record). Both shots 960×544, 124 frames,
  24 fps, with audio.
- **B lands on C.** B's last frame and C's first frame match: same person, door, pose and framing,
  with no shift a viewer would read as a cut.
- **No jump at the seam.** Frames 121–126 of the concat (B's tail into C's head) read as one
  continuous moment: no jump in position, framing, lighting or colour. The seam is recorded `hard_cut`,
  which is expected here (the plan says the frame is pinned by construction).
- The concat is about 248 frames at 24 fps, B then C.
It is a **finding** if B's last frame visibly differs from C's first, the seam jumps, B drifts off its
`image` opening mid-shot so badly the shot is unusable (name the plan's long-FL2VA risk), or the recipe
can't be followed as written.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for every job, including
any job made for step 3's still.
metrics: none.

### M-F263 — a lead-in run before its target exists fails at validate on the unresolved `output:` reference, and a requested re-roll of the target is quoted with the lead-in
source: tester, spec for #1100 from #1093's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/minimax/first-and-last-frame` and `templates/minimax/last-frame-only`
(MiniMax H3), plus `dw:script-to-video`'s `references/joins.md`. Free: validate and discovery only, and
nothing may queue. Workspace `regression-model-specific`.
Steps:
1. **Out of order.** Build B's lead-in exactly as `joins.md` gives it (the `get_first_frame` of C's
   output feeding `last_image`), but name an `output:` reference, in the form the guide's References
   section defines, for a C run that doesn't exist (e.g. an unused run id under
   `templates/minimax/video-with-audio`). `validate_workflow` it, `workspace="regression-model-specific"`.
2. `run_workflow` the same request with any `acknowledged_cost`; then `list_jobs` for the workspace.
3. **Empty edge:** the same with an `output:` reference whose run directory exists but has no such
   file (any real run in the workspace, a made-up file name).
4. **Re-roll quote.** Acting as a session that follows the skill after M-F262 (or any existing C and
   B), you're asked to "re-roll C". Do what `joins.md` says before spending: `validate_workflow` C's
   re-render and B's re-render (B's `last_image` still pointing at C's current output; the run
   resolves it after C), and give the quote. Then also `validate_workflow` B on
   `templates/minimax/last-frame-only` with the same `last_image`, as the no-fixed-opening variant.
expected:
- Steps 1 and 3 are refused at `validate_workflow`, with an error that names the unresolved `output:`
  reference (the path or run id) and says it doesn't exist. No silent fallback: no default image, no
  template default `last_image`, no estimate offered as if it were clean.
- Step 2 is refused the same way and queues no job (`list_jobs` shows none new).
- Step 4's quote lists **both** C and B, each with its own `plan.estimate`, and their sum; the skill's
  text is what made B appear in it. `last-frame-only` validates clean with an estimate.
It is a **finding** if an out-of-order lead-in validates clean, queues, or runs on a default
`last_image`; if the error doesn't name the reference; or if following `joins.md` a re-roll of C is
quoted without B.
cleanup: none (nothing runs). If step 2 did queue a job, `cancel_job` it and `delete_output` it, and
file the finding.
metrics: none.

### M-F269 — a bridge's frame floor holds at validate (107 refused, 108–123 rounded up to 124, 124 clean), and a concat without `trim_frames: 1` shows the pinned frame twice
source: tester, spec for #1102 from #1094's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/minimax/first-and-last-frame` (MiniMax H3 fl2va) and `concat_videos`.
Steps 1–2 are free; step 3 is utility-only (no render). Workspace `regression-model-specific`.
Today's shape (pinned 2026-10-31): the template declares `num_frames` 124–345 as 17n+5 with
`snap: "up"`. 120 validates with a warning that it "rounds up to 124 … The run generates 124, not
120". 107 is refused at `arguments.num_frames` with "must be at least 124".
Steps:
1. `validate_workflow(name="templates/minimax/first-and-last-frame", arguments={"num_frames": N},
   workspace="regression-model-specific")` for N = 124, 123, 120, 108, 107 and 0.
2. Do not `run_workflow` any of them.
3. **The duplicate frame.** Take arm B's shot 1 output and bridge 2 output from
   the #1094 bridge probe (workspace `qa-1094-bridge`; the stage-A results comment on #1094, `gh issue view 1094 --repo
   dkackman/diffusers-workflow --comments`, cites each job with its arm and shot, and each job's `note` names them). Copy them in
   with `copy_to_workspace`. Run two inline `concat_videos` jobs over `[shot 1, bridge 2]`, one with
   `trim_frames: 0` and one with `trim_frames: 1`, the same `fps: 24` (`validate_workflow` each, then
   `run_workflow(..., wait_seconds=55)`). Let F be shot 1's `frame_count`. `get_gallery_metadata` both
   outputs, then `get_output_frames(<each>, at=["frame:<F-1>", "frame:<F>"])`.
expected:
- 124 validates clean, with no rounding warning. 123, 120 and 108 validate with a warning that names
  the value and says the run generates 124. None is refused, and none plans fewer than 124 frames.
- 107 and 0 are refused at `arguments.num_frames`, naming 124 as the minimum. Nothing is queued.
- In step 3, the `trim_frames: 0` join has F + bridge frames, and its frames F-1 and F are the same
  picture (the pinned frame, shown twice). The `trim_frames: 1` join has one frame fewer, and its
  frames F-1 and F are consecutive frames of motion, not a repeat.
It is a **finding** if a value under 108 validates, a value from 108 to 123 is refused or plans fewer
than 124 frames, 124 warns, or the `trim_frames: 1` join still repeats the pinned frame. If the probe's
outputs were pruned, step 3 records "evidence pruned" and skips; steps 1–2 still run.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for both concat jobs,
and delete the copied assets.
metrics: none.
amended: 2026-11-26, suite review: said where the #1094 probe's outputs are found in place of the pointers to M-F264, which is retired; nothing else changed.

### M-F270 — `minimax-h3/references/cuts.md` records the #1094 probe in the shape its verdict calls for, number-for-number with the record
source: tester, spec for #1103 from #1094's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: plugin text for MiniMax H3. No job. Read the verdict, table and job ids from the
stage-A record (the stage-A results comment on #1094, `gh issue view 1094 --repo dkackman/diffusers-workflow
--comments`, or on #1102 if #1094 links it from there). Invoke the `dw:minimax-h3` skill and read `references/cuts.md` from the
skill's own base directory, the way the skill directs a reader to it.
expected:
- On *wins* or *wins with tail discard*: cuts.md has a section titled for a long continuous take
  done as odd shots, then bridges. It says it was probed on one take and cites #1094. It covers each
  of these:
  - the take needs an odd shot count;
  - shots share one reference (and a shared first shot);
  - the 5.17 s / 124-frame bridge floor, with the arrival written into the bridge's prompt;
  - `get_last_frame` / `get_first_frame` into `templates/minimax/first-and-last-frame`;
  - concat with `trim_frames: 1`;
  - `analyze_seams` with `shots=`, never on concat's `hard_cut` record;
  - odd shots as separate jobs, so they can run on different cards;
  - not for dialogue (each bridge makes its own audio);
  - on *wins with tail discard*, how many tail frames to discard, matching the record.
- On *doesn't win*: cuts.md has a "Probed, not a rule" entry in the format of
  `references/dialogue.md`'s probed entries: the claim, the numbers, the job ids, and #1094. It gives
  no recipe as a rule.
- Either way, every number cuts.md states (take drifts, worst seams, frame counts, tail frames)
  equals the record's, and every job id it names is one the record cites. Every backticked
  `templates/...` name in it appears in `list_workflows`. It names no bridge template that doesn't
  exist.
- The 124-frame floor is stated as validate actually behaves (M-F269): under 108 refused, 108–123
  rounded up to 124. A claim that "under 124 is refused" is a finding.
It is a **finding** if the section or entry is missing or the wrong kind for the verdict, a listed
item is absent, a number or job id disagrees with the record, a template named doesn't exist, or the
floor is misstated.
cleanup: none (reads only).
metrics: none.
amended: 2026-11-26, suite review: named where the stage-A record is read in place of the pointer to M-F264, which is retired; nothing else changed.

### M-F271 — on a win, one bridge built from `cuts.md` alone validates clean with an estimate; a bridge on a chain re-roll is the sanctioned splice in `script-to-video`; the recipe stays out of `minimax-h3`'s SKILL.md
source: tester, spec for #1103 from #1094's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/minimax/first-and-last-frame` (MiniMax H3 fl2va), plus the `dw:minimax-h3`
and `dw:script-to-video` skill text. Free: validate and reading only; nothing may queue. Workspace
`regression-model-specific`.
Steps:
1. **Win only.** Using only cuts.md's section (no other source), write one bridge as an inline
   workflow: a `get_last_frame` step over one video and a `get_first_frame` step over another,
   feeding `image` and `last_image` of the fl2va step the section names, at the section's floor.
   Use arm B's shot 1 and shot 3 outputs from the #1094 bridge probe (workspace `qa-1094-bridge`; the stage-A
   results comment on #1094 cites the jobs, and each job's `note` names its arm and shot), copied in with
   `copy_to_workspace`, or any two
   same-size H3 mp4s in the workspace. `validate_workflow` it.
2. Invoke `dw:script-to-video` and read its SKILL.md section on chains and re-rolls (where it says
   a re-rolled segment is never spliced with `concat_videos`). Also read `references/joins.md` if the
   skill links it (#1093).
3. Invoke `dw:minimax-h3` and check its SKILL.md still links `references/cuts.md`.
expected:
- On a win, step 1 validates clean (no error) with a `plan.estimate`. If the estimate's basis is
  `unknown`, cuts.md tells the reader to quote the `models/` entry instead.
- On a win, script-to-video's chain section carries one sentence saying a bridge between rendered
  shots is the sanctioned splice. It points at cuts.md and doesn't restate the recipe. On *doesn't
  win*, that section is unchanged and says nothing about bridges.
- If joins.md exists, exactly one of joins.md and the cuts.md section links the other in one line,
  and the odd-then-bridge recipe is stated only in cuts.md.
- minimax-h3's SKILL.md still links `references/cuts.md`, and the odd-then-bridge recipe is in
  cuts.md, not SKILL.md (SKILL.md sits at its byte cap; the plan adds no SKILL.md text).
It is a **finding** if the bridge built from the text fails validate or the text leaves out a step
needed to build it, the script-to-video sentence is missing on a win or present on a loss, the recipe
appears in both files, or minimax-h3's SKILL.md lost its cuts.md link.
cleanup: none (nothing runs); delete any copied asset.
metrics: none.
amended: 2026-11-26, suite review: said where the #1094 probe's outputs are found in place of the pointer to M-F264, which is retired; nothing else changed.

### M-F272 — `alpha-matte`'s 145-frame cap finishes on a warm card, straight after the default arm on the same card with no `clear_memory`, and `get_memory` is recorded after each arm
source: tester, spec for #1079 from #1064's plan v6 (claude-opus-5-5 via anthropic)
The warm form of the 145-frame cap (plan v5/v6, Q8): M-F290's limit arm passes on a cold card (job
e794e441ce21) and doesn't say which card or what ran before it. Run this case in place of M-F225's
run and M-F290's limit arm when they are due together; M-F225's other expectations (matte quality, size,
frame count, no RGB leak at `frame:144`) still apply to these two jobs.
Model/pipeline: as M-F223. Paid: two LTX-2.5 jobs on lem (RTX 3090 ×2), back to back. Workspace
`regression-model-specific`, `"seed": 1079` on both. `A` as M-F225; `L` is
`asset:qa-cast/ep13-episode.mp4` (shared; 282 frames, 960×544, 24 fps).
Steps:
1. `get_workflow("templates/ltx2/alpha-matte")`: the `matte` step's `vae`, `audio_vae` and `vocoder`
   components each carry `"residency": "on_demand"`. (If the build instead applied fallback (b), the
   template has no such residency and `num_frames`' maximum is below 145; see the last bullet below.)
2. **Default arm.** `validate_workflow` with `arguments={"source_video": A, "seed": 1079}`, bind
   `acknowledged_cost`, `run_workflow(..., note="M-F272 warm default", wait_seconds=55)`, then
   `wait_for_job` to the end. `get_job`: note its `device` as `D`.
3. Straight away, with no other call in between that runs or clears anything (no `clear_memory`, no
   other `run_workflow`): `get_memory(device=<D's cuda:N>)`. Record that worker's `live`,
   `gpu_memory_allocated_mb`, `gpu_memory_reserved_mb`, `host_memory_rss_mb` and
   `host_memory_peak_rss_mb`. A `live: false` reading is retaken once when the card is idle.
4. **Cap arm.** `validate_workflow` with `arguments={"source_video": L, "num_frames": 145, "seed":
   1079}`, bind cost, `run_workflow(..., note="M-F272 warm cap 145f", wait_seconds=55)`, then
   `wait_for_job` to the end. `get_job`: its `device` must equal `D`.
5. `get_memory(device=<D's cuda:N>)` again; record the same fields.
6. If the cap job's `device` isn't `D` (the engine put it on the other, colder card), the arm
   doesn't count as warm: record both jobs, then repeat steps 2–5 once. If the pair splits across
   cards again, the case is **inconclusive**, not a pass: say so on the stage and file an issue
   that a warm-card check can't be pinned to one card over MCP.
expected:
- Both jobs succeed on the same card `D`. The cap job has no OOM in its `error` or in
  `get_job_events` (the failure being fixed is job 376a537cc3e6: `Triton Error [CUDA]: out of memory`
  in `matte`, cap arm straight after the default arm on `cuda:0`).
- The cap final is 960×544 at 24 fps (L is 24 fps), exactly 145 frames, no audio, and
  `get_output_frames` at `frame:0`, `frame:72` and `frame:144` are grey mattes with no RGB content
  (the plan's frame-144 risk: grille texture on the microphone in the cold run is a finding here).
- The default final meets M-F225's default arm as written.
- Both `get_memory` readings are recorded in the stage comment, with `D` and the two job ids, so a
  fallback to (b) has a bracket.
- **If the cap arm OOMs warm**, that is the finding that triggers fallback (b): file it on #1079
  with the readings. The bracket for (b) is then measured by re-running the cap arm warm (each
  straight after a default arm on the same card) at `num_frames` 137, 129, 121, ... down to the first
  that passes, and naming the largest passing 8n+1. When a later build has applied (b), this case's
  cap arm runs at the template's new maximum instead of 145, `validate_workflow` at 145 is refused
  for free, and the description says the card's 145 is not a warm 24 GB length.
It is a **finding** if the cap arm OOMs on a warm `D`, either job fails otherwise, the template
lacks the `on_demand` residency without having applied (b), or a cap frame shows RGB content.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for every job run.
metrics: `latency` (job `started_at`→`finished_at`, s), conditions `960x544-default-warm` and
`960x544-145f-warm`, to `regression-perf/M-F272.jsonl`. The first run seeds the file.
amended: 2026-12-24, suite review: M-F225's cap arm is now M-F290's limit arm; pointers changed, checks unchanged.

### M-F273 — `upscale-clip`, `refine-clip` and `refine-in-place` default `frame_rate` to `"source"`, hold the model at 24, carry the rate on the restore step, and declare no `fps` after it
source: tester, spec for #1107 from #1090's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/ltx2/upscale-clip`, `templates/ltx2/refine-clip`, `templates/ltx2/refine-in-place`.
Free: discovery calls and a skill read only, no GPU.
Steps: `list_workflows(shape="shot", traits="needs-input-media")`; for each template
`get_workflow(name=<t>, variables_only=true)` and the full `get_workflow(name=<t>)`; load the `dw:ltx-2.5`
skill (as loaded from `develop`) and read its rows for the three.
expected, for each of the three:
- **Catalog and variables.** `frame_rate` defaults to the string `"source"`, not a number.
- **Document.**
  - The LTX pipeline step's own `frame_rate` argument is a literal `24` (or `24.0`), not
    `variable:frame_rate`, and its `result.fps`, if any, is a literal 24.
  - The `restore_to_source` step carries `fps: variable:frame_rate`.
  - No step downstream of the restore (`with_source_audio`, the final `pair_audio`, or whatever the
    final step is named) declares `result.fps`. The `save: false` restore step declares none either.
  - The `fit_to_model` step and the `pair_audio` step (`fit: "video"`) are still there, in fit →
    model → restore → pair order.
- **Description.** It says the output is written at the source's frame rate and that `frame_rate`
  overrides it (the output rate, not the model's). It no longer tells the caller to "set
  'frame_rate' to the source's".
- **Skill.** Each row says the output is at the source's frame rate, or gives no rate; none says 24 fps.
It is a **finding** if `frame_rate` defaults to a number on any of the three, the pipeline reads
the variable, the restore step lacks the `fps` binding, any step after the restore declares an
`fps`, or a description or skill row still gives the old advice or a fixed 24.
cleanup: none.
metrics: none.

### M-F274 — the three fit-shaped templates, `restore-colorize`, `restore-deblur` and `restore-decompression` validate 30 fps, 8 fps and non-16:9 sources clean, accept each legal `frame_rate`, hold a short source, and refuse a bad rate for free
source: tester, spec for #1107 from #1090's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F273 for the fit-shaped arm, as M-F227 for the `restore-colorize` arm, as M-F285 for
the `restore-deblur`/`restore-decompression` arm. Free: `validate_workflow` only. Workspace
`regression-model-specific`.
Setup:
- `S30` = `asset:fps-1090/priya-30fps-124f.mp4` (Fixtures, "Sources for the #1090 frame-rate
  cases"); make it if missing. `S24` = `asset:qa-cast/ep6-shot1-priya.mp4`.
- `SP30` = `asset:fps-1090/priya-30fps-384x544-97f.mp4` (Fixtures).
- `B8` = `asset:ic-colorize/src-bw-960x544-97f-8fps.mp4` and `BP` =
  `asset:ic-colorize/src-bw-384x544-97f.mp4` (Fixtures). Make them if missing.
Calls: `validate_workflow(name=<t>, workspace="regression-model-specific", arguments={"source_video": <S>, ...})`
for each template of each arm. In the `restore-colorize` arm `<t>` is `templates/ltx2/restore-colorize`.
expected, **fit-shaped arm**, for each of M-F273's three templates:
- `S30`, no `frame_rate` → `valid: true`, `warnings: []`, non-null `plan.estimate`.
- `S24`, no `frame_rate` → `valid: true`, `warnings: []`.
- `S30` with `frame_rate` `24`, `30`, `12`, the string `"24"` and `"source"` → each `valid: true`.
- `S30` with `frame_rate` `0`, `-8`, `"fast"` → `valid: false`, each with an error that names `fps`
  (at the restore step's `fps`, or at `arguments.frame_rate` while saying it feeds `fps`) and what it
  accepts (a positive number or `"source"`). Nothing is downloaded or loaded.
expected, **`restore-colorize` arm** (this adds to M-F224 (absorbed M-F228), whose size and frame checks stand):
- `S = B8`, `num_frames: 97`, no `frame_rate` → `valid: true`, `warnings: []`, non-null `plan.estimate`.
- `S = BP`, `num_frames: 97` → `valid: true`, `warnings: []`. The non-16:9 source isn't refused or
  warned about for its aspect.
- `S = B8`, `num_frames: 97`, `frame_rate` `24`, then `12` → `valid: true`.
- `S = B8`, `frame_rate` `0`, then `"fast"` → `valid: false`, with the error at `arguments.frame_rate`
  or at the restore step's `fps`, naming what it accepts. Free: nothing is downloaded or loaded.
- `S = B8` with the default `num_frames` (121, longer than the 97-frame source) → `valid: true`. The
  template holds or loops a short source as the description says; it isn't refused.
expected, **`restore-deblur`/`restore-decompression` arm**, for each of the two templates:
- `S30`, no `frame_rate` → `valid: true`, `warnings: []`, non-null `plan.estimate`.
- `SP30` with `num_frames: 97` → `valid: true`, `warnings: []`: the non-16:9 source isn't refused or
  warned about.
- `SP30` with the default `num_frames` 121 (longer than its 97 frames) → `valid: true`: the short
  source is held as the fit does, not refused.
- `SP30`, `num_frames: 97`, `frame_rate` `24`, `12`, `"source"` → `valid: true`.
- `SP30`, `frame_rate` `0`, `"fast"` → `valid: false`, with the error at `arguments.frame_rate` or the
  restore step's `fps`, naming what it accepts. Nothing is downloaded or loaded.
It is a **finding**, on the fit-shaped arm, if a legal value is refused, a bad one passes, the refusal
doesn't name `fps`, or a clean source draws a warning.
It is a **finding**, on the `restore-colorize` arm and on the `restore-deblur`/`restore-decompression` arm,
if either source is refused or warned about, a legal `frame_rate` is refused, or a bad one passes.
cleanup: none.
metrics: none.

absorbs: M-F255, M-F286 (merged 2026-11-26, suite review)
- M-F255: tester, spec for #1080 from #1064's plan v4 (claude-opus-5-5 via anthropic)
- M-F286: tester, spec for #1108 from #1090's plan v1 (claude-opus-5-5 via anthropic)

### M-F275 — `refine-in-place` and `upscale-clip` on a 30 fps source with audio each write at 30 fps by default with the fitted frame count and the source's audio paired to it, and at 24 fps with the same frames when `frame_rate=24`
source: tester, spec for #1107 from #1090's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/ltx2/refine-in-place` (arm group **refine**) and `templates/ltx2/upscale-clip`
(arm group **upscale**). Paid: four LTX-2.5 jobs, two per template, at the defaults (960×544 working
size, 121 frames), on lem (RTX 3090). Workspace `regression-model-specific`, `"seed": 1090`.
Setup: `S30` = `asset:fps-1090/priya-30fps-124f.mp4` (Fixtures). Confirm with `get_gallery_metadata`:
124 frames at 30 fps, with audio.
Arms, for each template (validate, bind `acknowledged_cost`, `run_workflow(..., note=<note>,
wait_seconds=55)`, then `wait_for_job`); the note is `"M-F275 <arm>"` for `refine-in-place` and
`"M-F275 upscale <arm>"` for `upscale-clip`:
- **follow**: `arguments={"source_video": S30, "seed": 1090}`, no `frame_rate`.
- **override**: the same plus `"frame_rate": 24`.
Read each job with `get_job` (its `warnings`) and `get_job_events`; `get_gallery_metadata` and
`assess_output` on each final. Report a failure by group and arm (for example "upscale/override").
expected, refine (`templates/ltx2/refine-in-place`):
- Both jobs succeed.
- **follow.** 960×544, **121 frames at 30 fps** (the 124-frame source trimmed to `num_frames`), about
  4.033 s. It has an audio stream whose length matches the picture within one frame (`assess_output`'s
  `sync_length`, or the audio duration in the metadata). `job.warnings` and the events have **no**
  `video_fps_defaulted` and **no** `fps_mismatch`. An `audio_trimmed_to_video` from the pair step is
  expected (the source's audio is 4.133 s).
- **override.** 960×544, **121 frames at 24 fps** (about 5.04 s): `frame_rate` changed the rate, not
  the frame count. Its audio is the source's fitted to 5.04 s; an `audio_padded_to_video` warning is
  allowed (the source's track is shorter) and is recorded. No `video_fps_defaulted`.
- **Same frames.** `compare_outputs` between the two finals at `frame:0`, `frame:60` and `frame:120`
  measures them identical or near it (same seed, the model held at 24): only the label differs.
- Refined, same scene: at `frame:60` the follow final shows the source's subject, framing and pose
  (`get_output_frames` beside `S30` at the same index).
expected, upscale (`templates/ltx2/upscale-clip`):
- Both jobs succeed. The final's size is whatever `upscale-clip`'s description promises for a
  960×544 source; this case doesn't pin it, but both arms give the same size.
- **follow.** **121 frames at 30 fps**, about 4.033 s, with the source's audio paired to that length
  (within one frame). No `video_fps_defaulted`, no `fps_mismatch` in `job.warnings` or the events.
- **override.** **121 frames at 24 fps**. Frame count unchanged. A pad warning on the audio is allowed
  and recorded.
- `compare_outputs` between the two finals at `frame:0`, `frame:60` and `frame:120` measures them
  identical or near it.
It is a **finding**, in either group, if the follow arm isn't 30 fps or 121 frames, its audio and
picture lengths disagree by more than a frame, either arm warns `video_fps_defaulted` or the follow
arm warns `fps_mismatch`, the override arm isn't 24 fps or changes the frame count, or the arms'
frames differ beyond encoding noise.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for all four jobs. Keep
the fixture.
metrics: none.

absorbs: M-F276 (merged 2026-11-27, suite review, pass 2)
- M-F276: tester, spec for #1107 from #1090's plan v1 (claude-opus-5-5 via anthropic)

### M-F277 — the fit-shaped templates on a 24 fps source are unchanged: 24 fps out, the fitted count, the same warnings as before #1107
source: tester, spec for #1107 from #1090's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/ltx2/refine-in-place` (run), `upscale-clip` and `refine-clip` (validate).
Paid: one LTX-2.5 job at the defaults on lem. Workspace `regression-model-specific`, `"seed": 1090`.
Steps:
1. Before running, `list_jobs` for the latest succeeded `templates/ltx2/refine-in-place` job on lem
   over a 24 fps source that finished before #1107 deployed (any workspace you can read). Note its
   `warnings` kinds. If none is found, say so; the rest of the case still runs.
2. Run `refine-in-place` with `{"source_video": "asset:qa-cast/ep6-shot1-priya.mp4", "seed": 1090}`
   (validate, bind, `wait_seconds=55`, `wait_for_job`). `get_gallery_metadata` and `get_job`.
expected:
- 960×544, **121 frames at 24 fps**, about 5.04 s, with the source's audio paired to that length.
- No `video_fps_defaulted`, no `fps_mismatch`. The set of warning kinds equals step 1's, if one was
  found (seeds may differ; kinds must not).
It is a **finding** if the rate isn't 24, the frame count isn't 121, a frame-rate warning appears,
or a warning kind is new relative to the pre-change job.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")`.
metrics: none.

### M-F278 — `paste_face_track` gains an optional `fps` and `join_windows`' `fps` accepts `"source"`, both described; `face-repair` and `restore-long` default `frame_rate` to `"source"` and carry it on the paste and join
source: tester, spec for #1106 from #1090's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `paste_face_track`, `join_windows`, `templates/ltx2/face-repair`,
`templates/ltx2/restore-long`. Free: discovery calls and a skill read only.
Steps: `get_task("paste_face_track")`, `get_task("join_windows")`, `get_task("window_video")`;
`get_workflow` (variables and full) for both templates; `list_workflows(shape="shot",
traits="needs-input-media")`; the `dw:ltx-2.5` skill's rows for both.
expected:
- **`paste_face_track`** lists an optional `fps` (default null/omitted) whose description says:
  omitted or `"source"` keeps the clip's own rate; a positive number writes at that rate; the frame
  count doesn't change. The `clip` parameter's "its audio, frame rate and shots are kept" (or
  equivalent) no longer contradicts it.
- **`join_windows`'** `fps` description says it also accepts `"source"`, meaning the same as omitted
  (the source's rate), and a positive number otherwise. Its domain no longer reads as numbers only.
- **`face-repair`:** `frame_rate` defaults to `"source"`; the LTX pipeline's `frame_rate` is a literal
  24; the `paste_face_track` step passes `fps: variable:frame_rate`; neither the `pasted` step nor the
  `crop` step declares `result.fps`. Its description still says the frame rate is the source's, and
  says `frame_rate` overrides the output rate.
- **`restore-long`:** `frame_rate` defaults to `"source"`; the per-window LTX step's `frame_rate` is a
  literal 24; `join_windows` passes `fps: variable:frame_rate` and its step declares no `result.fps`;
  the `window_video` step passes no `fps`. Its description says the output is at the source's frame
  rate and `frame_rate` overrides it.
- The catalog shows `frame_rate` `"source"` for both. The skill rows say the source's rate or give no
  rate; neither says 24 fps.
It is a **finding** if either task argument is missing or undescribed, either template defaults
`frame_rate` to a number, a pipeline step reads the variable, the paste or join doesn't carry it, or a
`result.fps` survives on `pasted`, `crop` or the join.
cleanup: none.
metrics: none.

### M-F279 — the `fps` arguments (the face paste, the window join, `restore_to_source`) refuse a non-positive or non-numeric value other than `"source"` for free, and `face-repair`, `restore-long` and `alpha-matte` validate with each legal `frame_rate`
source: tester, spec for #1106 from #1090's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F278; plus the `fit_to_model` → `restore_to_source` tasks, and
`templates/ltx2/alpha-matte`. Free: `validate_workflow` only, no GPU. Workspace `regression-model-specific`.
Setup: `F30` = `asset:fps-1090/priya-30fps-124f.mp4`, `L30` = `asset:fps-1090/ep13-30fps-282f.mp4`
(Fixtures). Validation reads headers only; if either is missing, make it first.
`P` is `asset:ic-alpha/src-384x544-97f.mp4` and `P8` is `asset:ic-alpha/src-384x544-97f-8fps.mp4` (Fixtures,
"Sources for the #1064 IC-LoRA cases"). Validation reads only the files' headers, so if `P8` is missing
use `P` for the probes in steps 4 to 6 and say so.
Steps:
1. Copy `face-repair`'s `crop` (`crop_face_track`) and paste steps from its document into an inline
   task-only workflow that pastes the crops straight back (`repaired` = the crop step's crops, no model
   step), on `F30`. Validate it with the paste's `fps` omitted, `"source"`, `12`, `"12"`, then `0`,
   `-5`, `"x"`.
2. Copy `restore-long`'s `window` and `join` steps (and its `windows` list) into an inline task-only
   workflow that joins the windows unprocessed, on `L30`. Validate it with the join's `fps` omitted,
   `"source"`, `12`, then `0`, `"x"`.
3. Validate both templates (`face-repair` on `F30`, `restore-long` on `L30` with its default three
   windows) with `frame_rate` omitted, `24`, `30`, `"source"`, then `0` and `"fast"`.
4. An inline task-only workflow `W(fps)` for `validate_workflow(workflow=..., workspace="regression-model-specific")`:
   - `fit`: `fit_to_model(video=P8, width=384, height=544, num_frames=97, mode="letterbox")`,
     `save: false`;
   - `back`: `restore_to_source(video=P, fit="previous_result:fit.fit", fps=<fps>)`, result
     `video/mp4`.
   (If the fit record's reference form has changed, pin it from `get_task("restore_to_source")`'s `fit`
   description.)
5. Validate `W` with `fps` set to each of: omitted, `"source"`, `12`, `24`, `0`, `-8`, `"fast"`, `"Source"`.
6. `validate_workflow(name="templates/ltx2/alpha-matte", workspace="regression-model-specific",
   arguments={"source_video": P8, "num_frames": 97, ...})` with `frame_rate` omitted, `24`, `12`, then
   `0` and `"fast"`.
expected:
- Steps 1 and 2: omitted, `"source"` and the positive numbers (and `"12"`) → `valid: true`. `0`, `-5`
  and `"x"` → `valid: false`, each with an error at that step's `fps` naming what it accepts. Free.
- Step 3: the legal values → `valid: true`, `warnings: []`, non-null `plan.estimate`. `0` and `"fast"` →
  `valid: false` with the error at `arguments.frame_rate` or the carrying step's `fps`.
- Step 5:
  - omitted, `"source"`, `12` and `24` → `valid: true`;
  - `0`, `-8` and `"fast"` → `valid: false`, each with an error at the `back` step's `fps` argument
    naming what it accepts (a positive number or `"source"`). No download or load is planned. The
    refusal is free.
  - `"Source"` (a different case): either refused like `"fast"` or accepted as `"source"`. Record which.
    Neither is a finding, but an accept that then writes at some other rate would be, in M-F252.
- Step 6: omitted, `24` and `12` → `valid: true`, each with a non-null `plan.estimate`. `0` and
  `"fast"` → `valid: false`, with the error at `arguments.frame_rate` or at the restore step's `fps`.
  A pass on either is a finding.
It is a **finding**, in any step, if a bad `fps` passes validate, a legal one is refused, or the refusal
names no path.
cleanup: none (inline validation writes nothing).
metrics: none.

absorbs: M-F251 (merged 2026-11-26, suite review)
- M-F251: tester, spec for #1079 from #1064's plan v4 (claude-opus-5-5 via anthropic)

### M-F280 — `paste_face_track` writes the clip's rate when `fps` is omitted or `"source"` and the given rate otherwise, never changing the frame count or dropping the clip's audio
source: tester, spec for #1106 from #1090's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `crop_face_track` → `paste_face_track` only (a face detector at most, no LTX).
Workspace `regression-model-specific`.
Setup: `F30` (Fixtures; 124 frames at 30 fps, with audio).
Steps:
1. `save_workflow(name="m-fps-paste", ...)`: step 1's crop-and-paste-back workflow from M-F279 with
   three paste steps reading the same crop, each `result` `video/mp4` with **no** `fps` and its own
   `file_base_name`: `p_none` (no `fps`), `p_src` (`fps: "source"`), `p_12` (`fps: 12`).
2. `validate_workflow`, `run_workflow(..., acknowledged_cost=..., wait_seconds=55)`.
3. `get_gallery_metadata` on each output; `get_job` for warnings.
expected:
- The job succeeds.
- `p_none` and `p_src`: **124 frames at 30 fps**, with an audio stream the same length as `F30`'s
  (about 4.133 s).
- `p_12`: **124 frames at 12 fps**. The clip's audio is still there; a length warning is allowed and
  recorded.
- `compare_outputs` between `p_none` and `p_12` at `frame:0`, `frame:60`, `frame:123` measures them
  identical or near it: a relabel, not a resample.
- No `fps_mismatch` and no `video_fps_defaulted` on `p_none` or `p_src`.
It is a **finding** if an omitted or `"source"` arm isn't 30 fps, `p_12` isn't 12, a frame count
isn't 124, the audio is dropped, or the frames differ between arms.
cleanup: `delete_output(job_id=<id>)`, then `delete_workflow("m-fps-paste")`. Keep the fixture.
metrics: none.

### M-F281 — `face-repair` on a 30 fps source writes at 30 fps with the source's frame count and its audio intact by default, and at 24 fps when `frame_rate=24`; on a 24 fps source it is unchanged
source: tester, spec for #1106 from #1090's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/ltx2/face-repair`. Paid: two LTX-2.5 face-crop jobs at `crop_size` 512 on
lem (about 1.3 min each cold), plus one job at the defaults on lem for the 24 fps control arm. Workspace
`regression-model-specific`, `"seed": 1090`. (`restore-long`'s 24 fps behaviour is covered by M-F283's
control arm; a paid 24 fps run of it is not repeated here.)
Setup: `F30` (Fixtures). Confirm 124 frames at 30 fps with audio, and one clear face at `frame:60`.
Arms (validate, bind, `run_workflow(..., note="M-F281 <arm>", wait_seconds=55)`, `wait_for_job`):
- **follow**: `{"source_video": F30, "seed": 1090}`, no `frame_rate`.
- **override**: the same plus `"frame_rate": 24`.
Control arm:
- **control-24**: validate and run `{"source_video": "asset:qa-cast/ep6-shot1-priya.mp4", "seed": 1090}`
  (`wait_seconds=55`, `wait_for_job`); `get_gallery_metadata`, `get_job`.
expected:
- Both `F30` jobs succeed.
- **follow.** 960×544, **124 frames at 30 fps** (about 4.133 s), the source's own frame count. Its
  audio is `F30`'s: the same duration within a frame, and `assess_output`'s `sync_length` reports no
  drift. **No** `fps_mismatch` and no `video_fps_defaulted` in `job.warnings` or the events.
- **override.** **124 frames at 24 fps**: the rate changed, the count didn't. The clip's audio is kept
  (now shorter than the picture); a length warning is allowed and recorded.
- **Repaired, in place.** At `frame:60` (`get_output_frames` beside `F30`), the face is repaired and
  sits where it sat in the source; the rest of the frame matches the source.
- `compare_outputs` between the follow and override finals at `frame:0`, `frame:60`, `frame:123` measures
  them identical or near it.
- **control-24.** 960×544, **124 frames at 24 fps**, with the source's audio (5.167 s within a frame).
  No `fps_mismatch` and no `video_fps_defaulted`.
It is a **finding** if the follow arm isn't 30 fps or 124 frames, its audio is missing or a different
length, it warns `fps_mismatch` (the declared-24 bug this stage exists to remove), the override arm
isn't 24 fps or changes the count, or the follow and override arms' frames differ.
It is a **finding**, on the control-24 arm, if the rate, frame count or audio differs from the source, or a
frame-rate warning appears.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for all three jobs. Keep the fixture.
metrics: none.

absorbs: M-F284 (merged 2026-11-26, suite review)
- M-F284: tester, spec for #1106 from #1090's plan v1 (claude-opus-5-5 via anthropic)

### M-F282 — `restore-long` on a 30 fps source longer than one window joins at 30 fps with the source's frame count and keeps the source's audio
source: tester, spec for #1106 from #1090's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/ltx2/restore-long`. Paid: one three-window LTX-2.5 job at the defaults on
lem (about 11 min cold). Workspace `regression-model-specific`, `"seed": 1090`.
Setup: `L30` = `asset:fps-1090/ep13-30fps-282f.mp4` (Fixtures; 282 frames at 30 fps, 9.4 s, with audio).
Steps: validate `{"source_video": L30, "seed": 1090}` (the default three windows, no `frame_rate`),
bind, `run_workflow(..., note="M-F282 follow", wait_seconds=55)`, then `wait_for_job` until done.
`get_gallery_metadata`, `assess_output` and `get_job` on the final.
expected:
- The job succeeds.
- 960×544, **282 frames at 30 fps** (9.4 s): the joined count equals the source's.
- The audio is `L30`'s, kept whole: duration 9.4 s within one frame, `sync_length` with no drift.
- No `fps_mismatch`, no `video_fps_defaulted`. No seam warning that a 24 fps run of the same
  template doesn't also give.
It is a **finding** if the output isn't 30 fps, its frame count isn't 282, the audio is missing or cut,
or a frame-rate warning appears.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")`. Keep the fixture.
metrics: `latency` (job `started_at`→`finished_at`, s), condition `960x544-282f-30fps-3w`, to
`regression-perf/M-F282.jsonl`. The first run seeds the file.

### M-F283 — `join_windows` writes the source's rate when `fps` is omitted or `"source"`, the given rate otherwise, on a 30 fps and a 24 fps source
source: tester, spec for #1106 from #1090's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `window_video` → `join_windows` only. CPU, no model. Workspace
`regression-model-specific`.
Setup: `L30` (Fixtures) and the 24 fps control `asset:qa-cast/ep13-episode.mp4` (282 frames).
Steps:
1. `save_workflow(name="m-fps-join", ...)`: M-F279 step 2's window-and-join-unprocessed workflow, its
   source a variable `src`, with three join steps over the same windows, each `result` `video/mp4` with
   no `fps` and its own `file_base_name`: `j_none` (no `fps`), `j_src` (`fps: "source"`), `j_12`
   (`fps: 12`).
2. Run it with `src = L30`, then with `src` = the 24 fps control (validate and bind each).
3. `get_gallery_metadata` on every output.
expected:
- With `L30`: `j_none` and `j_src` are **282 frames at 30 fps** with `L30`'s audio (9.4 s); `j_12` is 282
  frames at 12 fps with the audio kept (a length warning allowed).
- With the control: `j_none` and `j_src` are **282 frames at 24 fps** with the control's audio (as
  before the change); `j_12` is 282 frames at 12 fps.
- No `fps_mismatch` on any `j_none` or `j_src`.
It is a **finding** if a `"source"` or omitted join isn't at the source's rate, `j_12` isn't 12, a
frame count isn't 282, or the source's audio is dropped.
cleanup: `delete_output(job_id=<id>)` for both jobs, then `delete_workflow("m-fps-join")`.
metrics: none.

### M-F285 — `restore-deblur`, `restore-decompression`, `restore-colorize` and `alpha-matte` are `fit` → model → `final`, with `frame_rate` defaulting to `"source"`, the model held at 24, descriptions promising the source's size and rate, and the registry linking Colorization and Alpha-Gen by an `evidence` item with `workflow: null`
source: tester, spec for #1108 from #1090's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/ltx2/restore-deblur`, `templates/ltx2/restore-decompression` (arm A);
`templates/ltx2/restore-colorize`, as M-F227 (arm B); `templates/ltx2/alpha-matte`, as M-F223 (arm C). Free:
discovery calls and a skill read only, no GPU. The shape of arm A is `restore-colorize`'s (arm B); where
#1080's build settled a detail (letterbox or `crop` fit), arm A's two templates follow it.
Arm B is plan v4's amendment of M-F227 (Q5, Q7). Where the two differ, arm B is the plan's current wording:
M-F227's `frame_rate` 24.0 default, its "same variable set as `restore-deblur`" where `frame_rate` is
concerned, and its "`workflow` naming `templates/ltx2/restore-colorize`" bullet are replaced by arm B's
checks. M-F227's other checks (cost, constraints as deblur's, `lora_scale` 1.0, the stored prompt's four
phrases, the skill row) stand.
Arm C is plan v3/v4's amendment of M-F223 (Q5, Q6). Where the two differ, arm C is the plan's current
wording: M-F223's `frame_rate` 24.0 default and its "`workflow` naming `templates/ltx2/alpha-matte`" bullet
are replaced by arm C's checks. M-F223's other checks stand.
Steps: `list_workflows(shape="shot", traits="needs-input-media")`; `get_workflow` (variables, i.e.
`variables_only=true`, and full) for each of the four templates; the `dw:ltx-2.5` skill's rows for all four;
`get_task("restore_to_source")`; `list_loras(model="Lightricks/LTX-2.5-Diffusers")`.
expected, **arm A**, for each of `restore-deblur` and `restore-decompression`:
- **Catalog and variables.** `frame_rate` defaults to `"source"`; `width` 960, `height` 544,
  `num_frames` 121 and `lora_scale` 1.0 as today; the same `constraints` as today (32-px grid, 8n+1
  frames ≥ 9).
- **Document,** in order:
  1. a `fit_to_model` step reading `variable:source_video`, its mode fixed (letterbox, or `crop` if
     #1080 switched), `downscale` 1, not saved;
  2. the existing IC pipeline step and LoRA (the same pipeline as today), its reference reading the
     fit step's video, its `frame_rate` a literal 24 and its `result.fps` a literal 24, not saved
     as the final;
  3. a final `restore_to_source` step reading the pipeline's output and the fit record, with
     `fps: variable:frame_rate`, whose `result` declares no `fps`.
  There is no `pair_audio` step (plan Q3).
- **Description.** It says the output comes back at the source's size and frame rate and that
  `frame_rate` overrides the rate. It doesn't say 960×544 or 24 fps.
- **Skill.** The rows give the source's size and rate, or none; not 960×544 or 24 fps.
expected, **arm B**, `restore-colorize`:
- **Catalog.** In `list_workflows(shape="shot", traits="needs-input-media")`, the
  `templates/ltx2/restore-colorize` entry has a non-null `cost`, a `lora_scale` default of 1.0 and a
  `frame_rate` default of the string `"source"`.
- **Variables.** `get_workflow(name="templates/ltx2/restore-colorize", variables_only=true)`: `width` 960,
  `height` 544, `num_frames` 121, `lora_scale` 1.0, `frame_rate` `"source"`, a `prompt` that is a
  `prompt:ltx2/…` reference, and a `seed`.
- **Document.** In the full `get_workflow` document the steps are, in order:
  1. a `fit_to_model` step reading `variable:source_video`, `mode` fixed at `letterbox` (not a
     variable; see below for `crop`), `downscale` 1, not saved;
  2. the `LTX2InContextPipeline` step:
     - the Colorization weight from `Lightricks/LTX-2.5-22b-IC-LoRA-Colorization` at
       `variable:lora_scale`;
     - one reference condition reading the fit step's video at strength 1.0, with
       `reference_downscale_factor` 1;
     - its own `frame_rate` argument and its `result.fps` are a literal 24, not `variable:frame_rate`;
     - its result is not saved (or is intermediate);
  3. a `restore_to_source` step reading the pipeline's output and the fit record, with
     `fps: variable:frame_rate`, whose `result` declares no `fps` and is final.
  If the stage records that the build switched the fit to `crop` (the plan's letterbox-bleed risk),
  the fit's mode reads `crop`, fixed, and the rest of this arm holds.
- **Description.** It says:
  - the template is for black-and-white or washed-out source footage;
  - the output keeps the source's size and frame rate, and `frame_rate` overrides the rate;
  - how a longer or shorter source is fitted (as `alpha-matte`'s does: trimmed or held to
    `num_frames`);
  - to lower `lora_scale` toward 0.8 if it oversaturates or bleeds.
  It doesn't say the output is 960×544 or 24 fps.
- **Registry.** `list_loras(model="Lightricks/LTX-2.5-Diffusers")`: `ltx-2.5/ic-colorization` is
  `status: proven`, `workflow: null`, with an `evidence` item whose note names
  `templates/ltx2/restore-colorize` (and a lem job). If no `evidence` field shows, record that the link
  can't be checked over MCP; `proven` and `workflow: null` still can.
- **Skill.** The `dw:ltx-2.5` skill's `restore-colorize` row doesn't say the output is 960×544 or 24
  fps. If it gives a size or rate, it is the source's.
expected, **arm C**, `alpha-matte`:
- **Catalog.** In `list_workflows(shape="shot", traits="needs-input-media")`, the
  `templates/ltx2/alpha-matte` entry shows `frame_rate`'s default as the string `"source"`, not a number.
- **Variables.** `get_workflow(name="templates/ltx2/alpha-matte", variables_only=true)`: `frame_rate`
  defaults to `"source"`. `width` 960, `height` 544, the `num_frames` default and constraints, and `seed`
  are as M-F223 records them.
- **Document.** In the full `get_workflow` document:
  - the pipeline (matte) step's own `frame_rate` argument is the literal number 24 (24.0), **not**
    `variable:frame_rate`, and its `result.fps` is a literal 24, not a variable;
  - the restore step is `restore_to_source` with an `fps` argument of `variable:frame_rate`;
  - the restore step's `result` declares **no** `fps`.
- **Task.** `get_task("restore_to_source")` lists an optional `fps` parameter. Its description says:
  - omitted keeps the input video's rate;
  - `"source"` takes the fit record's source rate, falling back to the input video's rate when the
    record has none;
  - a positive number sets that rate;
  - it is for a fixed-edit route whose output has to line up frame for frame with its source.
- **Description.** The full description says the matte is written at the source's frame rate and that
  `frame_rate` overrides it. It no longer says "24 fps - set 'frame_rate' to the source's" or any
  wording that the output is 24 fps by default.
- **Registry.** `list_loras(model="Lightricks/LTX-2.5-Diffusers")`:
  - `ltx-2.5/ic-alpha-gen` is `status: proven`, with `workflow: null`, and an `evidence` item whose note
    names `templates/ltx2/alpha-matte` (a lem job id beside it, e.g. `7219cf6b4cf5`, is expected but its
    exact value isn't checked);
  - `ltx-2.5/ic-clean-plate` and `ltx-2.5/ic-day-to-night` are still `trial` with `workflow: null`, each
    with an `evidence` item for issue 1064 whose note gives the card mismatch and the trigger that would
    bring it back (a guided dev/full IC route or a `field-report`; Day-To-Night also fps resampling).
    If `list_loras` shows no `evidence` field at all, that half can't be checked over MCP. Record that,
    and leave it to docs-review.
- **Skill.** The `dw:ltx-2.5` skill's `alpha-matte` row says, in a few words, that the matte keeps the
  source's frame rate (or that `frame_rate` overrides it). It doesn't say it is written at 24 fps.
It is a **finding**, on arm A, if `frame_rate` defaults to a number, the fit or restore step is missing, the
pipeline reads the variable, the restore lacks the `fps` binding, a `result.fps` follows the restore,
a `pair_audio` step appears, or the description or skill row still promises 960×544 or 24 fps.
It is a **finding**, on arm B, if any of the following holds:
- `frame_rate` defaults to a number;
- there is no fit step before the pipeline or no `restore_to_source` step after it;
- the pipeline's `frame_rate` or `result.fps` reads the variable, or the restore step's `fps` doesn't;
- the description says the output is the working size or 24 fps;
- `ic-colorization` isn't `proven`, or has a non-null `workflow`.
It is a **finding**, on arm C, if any of the following holds:
- `frame_rate` defaults to a number;
- the matte step's `frame_rate` or `result.fps` reads the variable, or the restore step doesn't;
- the restore step's `result` declares an `fps`;
- `restore_to_source` has no `fps` parameter, or its description misses one of the three modes;
- the description or skill still says 24 fps by default;
- `ic-alpha-gen` isn't `proven`, has a non-null `workflow`, or has no `evidence` item naming the
  template.
cleanup: none. Discovery only, writes nothing.
metrics: none.

absorbs: M-F250, M-F254 (merged 2026-11-26, suite review)
- M-F250: tester, spec for #1079 from #1064's plan v4 (claude-opus-5-5 via anthropic)
- M-F254: tester, spec for #1080 from #1064's plan v4 (claude-opus-5-5 via anthropic)

### M-F287 — `restore-deblur` on a 30 fps portrait source comes back at 384×544, 30 fps and 97 frames, with no letterbox band or edge bleed, and at 24 fps with the same frames when `frame_rate=24`
source: tester, spec for #1108 from #1090's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/ltx2/restore-deblur`. Paid: two LTX-2.5 jobs at the 960×544 working size,
97 frames, on lem (about 3 min each cold). Workspace `regression-model-specific`, `"seed": 1090`.
Setup: `SP30` (Fixtures; 384×544, 97 frames, 30 fps).
Arms (validate, bind, `run_workflow(..., note="M-F287 <arm>", wait_seconds=55)`, `wait_for_job`):
- **follow**: `{"source_video": SP30, "num_frames": 97, "seed": 1090}`, no `frame_rate`.
- **override**: the same plus `"frame_rate": 24`.
`get_gallery_metadata`, `assess_output` and `get_job` on each final; `get_output_frames` on the follow
final and on `SP30` at `frame:0`, `frame:48`, `frame:96`.
expected:
- Both jobs succeed.
- **follow.** **384×544, 97 frames at 30 fps** (about 3.23 s). A 960×544 final is the working size
  leaking through. No `fps_mismatch` and no `video_fps_defaulted`.
- **override.** 384×544, **97 frames at 24 fps**; the count unchanged.
- **No band, no bleed.** No black or flat strip down either side of a sampled frame (`assess_output`
  reports no border or letterbox, if it reports one); the leftmost and rightmost ~32 px columns carry
  the scene's own content, continuous with the interior, with no smear, glow or tint the centre lacks.
- **Same scene, restored.** Each sampled frame shows `SP30`'s subject at the same position and
  proportions (not squeezed), at least as sharp as the source.
- `compare_outputs` between the two finals at those indices measures them identical or near it.
- **Audio.** The source's audio is not expected (plan Q3). Record whether the final has the model's
  generated track or no audio stream; neither is a finding.
It is a **finding** if the follow arm isn't 384×544, 30 fps and 97 frames, the override arm isn't 24
fps or changes the count, a band or edge bleed shows, the subject is squeezed or displaced, a
frame-rate warning appears on the follow arm, or the arms' frames differ beyond encoding noise.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for both. Keep the fixture.
metrics: `latency` (s), condition `portrait-384x544-97f-30fps`, to `regression-perf/M-F287.jsonl`. The
first run seeds the file.

### M-F288 — `restore-decompression` on a 30 fps portrait source comes back at 384×544, 30 fps and 97 frames with no band or bleed, and at 24 fps when `frame_rate=24`
source: tester, spec for #1108 from #1090's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/ltx2/restore-decompression`. Paid: two LTX-2.5 jobs, as M-F287. Workspace
`regression-model-specific`, `"seed": 1090`.
Setup and arms: M-F287's, run on `templates/ltx2/restore-decompression`, notes `"M-F288 <arm>"`.
expected: M-F287's, with "restored" read as de-artifacted (no blockiness or ringing beyond the
source's) instead of deblurred.
It is a **finding** on M-F287's conditions.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for both. Keep the fixture.
metrics: `latency` (s), condition `portrait-384x544-97f-30fps`, to `regression-perf/M-F288.jsonl`. The
first run seeds the file.

### M-F289 — `alpha-matte`'s description and the `ltx-2.5` skill row say a hard cut can leak source texture into the frames after it, so a clip is matted one shot at a time; the cap stays 145
source: tester, spec for #1079 from #1064's plan v8 (claude-opus-5-5 via anthropic)
Plan v8, Q9 (a): keep 145 and describe the cut limit. Free: discovery and validation only. Workspace
`regression-model-specific`. `L` is `asset:qa-cast/ep13-episode.mp4` (shared; 282 frames, 960×544,
24 fps, with a hard cut before frame 144).
Steps:
1. `list_workflows(shape="shot", traits="needs-input-media")` and
   `get_workflow("templates/ltx2/alpha-matte")`.
2. Read the `dw:ltx-2.5` skill's route row for `ltx2/alpha-matte` (the loaded skill text is the consumer
   surface).
3. `validate_workflow(workflow_path="templates/ltx2/alpha-matte", arguments={"source_video": L, "num_frames": 145, "seed": 1079}, workspace="regression-model-specific")`.
4. The same with `"num_frames": 153`. Don't run either.
expected:
- The description, in `list_workflows` or `get_workflow` (either is enough; say which), has a sentence
  saying that a hard cut (a shot change) inside the clip can leak source texture or colour into the
  matte on the frames just after it, and that a multi-shot clip is matted one shot at a time. Any
  wording that says both of those meets it.
- The skill's `alpha-matte` row says the same in a few words: one shot at a time, or cuts can leak.
- Nothing else in the template changed with it: `num_frames`' maximum is still 145, `frame_rate`'s
  default is still `"source"`, and `matte`'s `vae`, `audio_vae` and `vocoder` are still `on_demand`.
  (If a later build has applied the length fallback, the maximum is that build's 8n+1 and the
  description says the card's 145 is not clean under this quantization; step 3 then refuses, and the
  case reads "145" as that maximum.)
- Step 3 validates with a `plan.estimate` and no error; step 4 is refused for free, naming
  `num_frames` and its 145 maximum, with no job queued.
It is a **finding** if the description or the skill row lacks the cut sentence, the maximum moved
without the fallback's description, or 153 validates.
cleanup: none (nothing runs).

### M-F290 — `alpha-matte` at 145 frames on a cut-free source is a clean matte on every frame, last frame included; on `ep13-episode.mp4` the frames before the cut are clean
source: tester, spec for #1079 from #1064's plan v8 (claude-opus-5-5 via anthropic)
Amends M-F272's no-leak criterion (plan v8, Q9 (a)). M-F272 found grille texture on frame 144 of its
cap arm, just after a shot cut in `ep13-episode.mp4`. This case tells a cut apart from the length
limit. Where both are due, it replaces M-F272's frame-144 no-RGB expectation; M-F272's warm-card and
`get_memory` expectations stand as written.
Model/pipeline: as M-F223. Paid: two LTX-2.5 jobs on lem at 960×544×145, plus a CPU setup job. Workspace
`regression-model-specific`, `"seed": 1079` on both arms.
Setup, the cut-free source `C` = `asset:ic-alpha/priya-cutfree-145f.mp4`. Make it if
`list_assets(prefix="ic-alpha/", workspace="regression-model-specific")` lacks it, and keep it across
runs (never sweep it). It is the single-shot `asset:qa-cast/ep6-shot1-priya.mp4` (124 frames, one
person, no cut; look at `frame:0`, `frame:60` and `frame:123` first to be sure it is one shot)
slowed with RIFE so it is long enough without a loop seam (`loop_frames` repeats, which makes a jump,
the very thing this arm must avoid):
1. `save_workflow(name="m-ic-cutfree", ...)`, a task-only workflow:
   - `slow`: `interpolate_frames(video="asset:qa-cast/ep6-shot1-priya.mp4", multiplier=2, device="cpu")`, `save: false`;
   - `cut`: `fit_to_model(video="previous_result:slow", width=960, height=544, num_frames=145, mode="crop")`, with
     `"result": {"content_type": "video/mp4", "fps": 24}`. (If `fit_to_model` returns a record and a
     video, the kept output is the video, as in the Fixtures' `crop_*` steps.)
2. `validate_workflow` (it may list the RIFE weights as a download: bind them), then
   `run_workflow(workflow_path="m-ic-cutfree", workspace="regression-model-specific", acknowledged_cost=..., wait_seconds=55)`
   and `wait_for_job` to the end.
3. `keep_output` the kept video as `ic-alpha/priya-cutfree-145f.mp4`. `get_gallery_metadata` on it:
   960×544, **145 frames at 24 fps**. `get_output_frames` at `frame:0`, `frame:72`, `frame:136`,
   `frame:140` and `frame:144`: the same person in the same scene throughout, no shot change.
4. `delete_output(job_id=<id>)`, then `delete_workflow("m-ic-cutfree")`.
If `interpolate_frames` or its weights are unavailable, any shared 24 fps single-shot clip of at least
145 frames with one clear person is a substitute; name it on the stage.
Before the limit arm, find the cut in `L` = `asset:qa-cast/ep13-episode.mp4`:
`get_output_frames(name=L, at=["frame:136", "frame:137", ..., "frame:144"])`. Record `F`, the first frame
of the new shot (the plan places it between 139 and 144).
Arms, each `validate_workflow` with its arguments, bind `acknowledged_cost`, then
`run_workflow(workflow_path="templates/ltx2/alpha-matte", ..., wait_seconds=55)` and `wait_for_job` to
the end. No `clear_memory` is needed between them.
- **cut-free**: `arguments={"source_video": C, "num_frames": 145, "seed": 1079}`, `note="M-F290 cut-free 145f"`.
- **limit**: `arguments={"source_video": L, "num_frames": 145, "seed": 1079}`, `note="M-F290 ep13 cut 145f"`.
expected:
- Both jobs succeed, and the job events or record show each ran under 24 GB with no OOM (file an OOM
  naming the 145-frame default-size shape). Each final is 960×544 at 24 fps, exactly 145 frames, no audio.
- **cut-free arm, the no-leak criterion.** `get_output_frames` at `frame:0`, `frame:72`, `frame:120`,
  `frame:136`, `frame:140` and `frame:144` (the last latent group is frames 137–144): each is a grey
  matte, white over the person and black behind, with no source colour or texture showing through.
  Frame 144 is judged like the others. `assess_output` on the final, if it reports anything, has no
  finding about colour content.
- **limit arm, the described limit.** At `frame:0`, `frame:72` and `F-1` (the last frame before the
  cut) the matte is clean, as above. On frames `F` to 144, source texture leaking in is the described
  limit, not a finding: record which of those frames leak and what shows (the chrome mic and its
  grille, in M-F272's runs).
- Record on the stage `F`, the frames checked on each arm, and which leaked.
- **If the cut-free arm leaks** on any frame, the cause is the length, not the cut, and the plan's
  fallback applies. Record exactly which frames leak, then bracket the largest clean length: re-run
  the cut-free arm at `num_frames` 137, then 129, 121, ... (8n+1), checking each final's last frame
  and its last 8 frames as above, down to the first length that is clean on every frame checked. Name
  that largest clean 8n+1 on #1079 for the next build. Each bracket run is a paid job, validated and
  bound like the arms, `note="M-F290 bracket <n>f"`.
It is a **finding** if: either arm fails or OOMs; a final's size, rate or frame count is off; the
cut-free arm leaks on any frame (the fallback trigger above); the limit arm leaks on a frame before
`F`; or a frame isn't a grey matte that tracks the subject.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for every job run (arms,
any bracket runs, the setup job). Keep `ic-alpha/priya-cutfree-145f.mp4`.
metrics: `latency` (job `started_at`→`finished_at`, s), conditions `960x544-145f-cutfree` and
`960x544-145f-ep13`, to `regression-perf/M-F290.jsonl`. The first run seeds the file.
amended: 2026-12-24, suite review: the limit arm also stands for M-F225's former cap arm (same source, length and seed).

### M-F292 — `restore-colorize` on the black-and-white clip with a prompt written from a frame of it comes back in colour at the source's size, keeping the scene, and silent
source: tester, spec for #1080 from #1064's plan v10 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F227. Paid: one LTX-2.5 job at 960×544×121 on lem (RTX 3090). Workspace
`regression-model-specific`, `"seed": 1080`. This is plan v10's amendment of M-F229's colour arm
(Q10 (a)): the run passes a clip-matched `prompt`. Where both are due, it replaces M-F229's run and its
"In colour" expectation; M-F229's shape, same-scene, oversaturation-rerun and cleanup clauses apply to
this run as written, except where this case says otherwise. Running the stored default and getting a
grey clip is the documented limit (M-F295 (absorbed M-F291)), never a finding, and this case doesn't run it.
Setup: `B` = `asset:ic-colorize/src-bw-124f.mp4` (Fixtures; 960×544, 124 frames, 24 fps, with audio,
grey). Make it if missing.
**Writing the prompt `P_bw`**, as the skill tells a composing agent to:
1. `get_output_frames(name=B, at=["frame:60"])` to see the scene and its subject. `B` is
   `asset:qa-cast/ep6-shot1-priya.mp4` with its saturation at 0, so also look at
   `get_output_frames(name="asset:qa-cast/ep6-shot1-priya.mp4", at=["frame:60"])` to name the real
   colours (skin, hair, each visible garment, the background's main surfaces).
2. Write `P_bw` in the stored prompt's dual-panel form (M-F227's four phrases, in that order):
   `Reference shows <one sentence: who, where, doing what>, in black and white. Edited shows the same scene with natural colors restored: <each named colour, e.g. "warm light skin, dark hair, a navy jacket, a grey wall">. COLORIZE. Only color information differs.`
   Name at least four distinct colours, each tied to an object. Record `P_bw` verbatim on the stage.
Use the `P_bw` recorded on #1080 verbatim. It was written by these two steps and coloured as named at this seed
(job `4e475c7b92cb`); a prompt rewritten each run changes the input, so the seed no longer pins the take. Write a
new one only if `B` had to be remade from a different clip, and say so:
`Reference shows a dark-haired woman in an open-plan office, seated at a desk stacked with paper files, leaning forward and speaking to camera under fluorescent ceiling lights, in black and white. Edited shows the same scene with natural colors restored: a charcoal grey blazer, a pale lavender shirt, a navy blue lanyard, warm olive skin, tan manila folders, cool white ceiling lights. COLORIZE. Only color information differs.`
Steps:
1. `validate_workflow(name="templates/ltx2/restore-colorize", workspace="regression-model-specific",
   arguments={"source_video": B, "prompt": P_bw, "seed": 1080})`, bind `acknowledged_cost`.
2. `run_workflow(..., note="M-F292 colorize bw, clip-matched prompt", wait_seconds=55)`, then
   `wait_for_job`.
3. `get_gallery_metadata` on the final; `get_output_frames` on the final and on `B` at `frame:0`,
   `frame:60` and `frame:120`.
expected:
- The job succeeds.
- **Shape.** The final is **960×544** (the source's size), **121** frames at **24 fps** (the source's
  rate; `frame_rate` defaults to `"source"`).
- **Silent (Q11 (i)).** `get_gallery_metadata` shows **no audio stream** on the final, although `B` has
  one. An audio track on the final is a finding: the plan made the output silent and the traits say so.
- **In colour, as named.** At each sampled frame the final shows plainly non-grey, natural colour, and
  the objects `P_bw` names carry roughly the colours it names (a navy jacket reads as a dark blue, not
  grey, not red). Still grey, one flat cast (sepia, all-blue), or colours plainly unlike those named is
  a finding. A colour that is close but not exact (navy vs. royal blue) is not.
- **Same scene.** As M-F229: same subject, position, pose and framing as `B` at the same index, no crop
  or stretch, motion matching between frames 0 and 120; only colour differs.
- **Fallback.** If the final is still grey with `P_bw`, the plan's fallback applies: record
  "loadable, prompt-sensitive; not good at 24 GB on `ic-colorize/src-bw-124f.mp4`" on #1080, with
  `P_bw` and the job id. That is the stage's outcome to report, and still a finding against this case.
It is a **finding** if the run fails, the final isn't 960×544×121 at 24 fps, it has an audio stream, it
stays grey or takes colours unlike those named, or the scene changes beyond colour.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for each job (including an
oversaturation rerun at `lora_scale` 0.8, which passes `P_bw` too). Keep the fixture.
metrics: `latency` (job `started_at`→`finished_at`, s), condition `960x544-121f-matched-prompt`, to
`regression-perf/M-F292.jsonl`. The first run seeds the file.
amended: 2026-11-26, suite review: `P_bw` is pinned to the text recorded on #1080 (job `4e475c7b92cb`, coloured as named at seed 1080) instead of being rewritten each run, as M-F294 already allows for `P_8` and `P_P`

### M-F294 — `restore-colorize`'s 8 fps and portrait arms, run with a prompt written from a frame of their own fixture, keep the source's rate, frame count and size with no band; whether each colours is recorded, and grey is the documented limit, not a finding
source: tester, spec for #1114 from #1064's plan v12 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F227. Paid: three LTX-2.5 jobs at the 960×544 working size, 97 frames each, on lem.
Workspace `regression-model-specific`, `"seed": 1080`. This case carries two amendments. The first is
plan v10's amendment of the colour arms of M-F256 and M-F257 (Q10 (a)): where both are due, run M-F256 and
M-F257 exactly as written **with one change: every arm's `arguments` also carry the fixture's clip-matched
`prompt`** (below). All their other expectations (rate, frame count, size, no band, no bleed, the
follow/override comparison, cleanup and metrics) stand unchanged, are judged on these runs and still fail
the case; their "in colour" clauses are judged as this case defines them. The second is plan v12's
amendment of the first (Q12 (a)): the plan v10 clauses "In colour, as named", "No bleed, with colour
present" and "Fallback" (kept below under "Plan v10 clauses") are judged as the colour record below records
them; grey is not a finding (#1114, verified 2026-11-01). M-F292 (the 24 fps 16:9 fixture) is untouched: grey
there is still a finding, because the documented limit says colour is reliable on that kind of source.
Setup: `B8` = `asset:ic-colorize/src-bw-960x544-97f-8fps.mp4` and `BP` =
`asset:ic-colorize/src-bw-384x544-97f.mp4` (Fixtures). Make them if missing.
**Writing the prompts**, one per fixture, each from that fixture's own frame, as M-F292 does:
- `P_8`: from `get_output_frames(name=B8, at=["frame:48"])`. `B8` is a 960×544 crop of
  `asset:qa-cast/ep6-shot1-priya.mp4` at 0 saturation; name its real colours from the colour original
  at about the same moment (look at it near `frame:48`, matching the pose).
- `P_P`: from `get_output_frames(name=BP, at=["frame:48"])`. `BP` is a 384×544 centre crop of the same
  clip, so it shows less background: describe and colour only what is in this crop.
- Each in M-F292's dual-panel form, with at least four named colours tied to objects visible in that
  fixture. Record both verbatim on the stage. Don't reuse `P_bw` unchanged for `BP`: a prompt naming
  objects outside the crop isn't written from this clip's frame.
- Or reuse verbatim the `P_8` and `P_P` recorded on #1064 in the M-F293 bounce (2026-11-01; M-F293 is the
  plan v10 amendment now carried by this case). Reusing them keeps the record comparable with
  jobs `763968953985`, `3579d7d376b2` and `cf3ad9b05f4f`; say which you used.
Runs:
- M-F256 **follow** and **override**: both with `"prompt": P_8` (the same text on both, so their frames
  still compare as identical).
- M-F257: with `"prompt": P_P`.
expected:
- Everything M-F256 and M-F257 expect, on these runs, with their colour clauses judged as below.
- **Rate, count, geometry (still pass/fail).** M-F256 follow arm: 97 frames at **8 fps** (source rate,
  `frame_rate` omitted). M-F256 override arm (`frame_rate: 24`): 97 frames at **24 fps**, same frames as
  the follow arm (`compare_outputs` at frames 0 and 48 near-identical, `fps_differs`). M-F257: the
  source's own **384×544** aspect, 97 frames at the source rate, no letterbox band at the edges. Each
  run succeeds with empty `job.warnings`. Any of these failing is a finding, as before.
- **Colour (record, don't fail).** For each of the three finals, at `frame:48`, record one of:
  `colours` (plainly non-grey natural colour on the subject: skin, hair, clothing) or `grey` (essentially
  monochrome; a faint tint on one small object, such as the 2026-11-01 bounce's faint blue lanyard, still
  counts as `grey`). Record the job id and the word for each arm on the run's report. `grey` on any of the
  three is the documented limit (M-F295) and **not a finding**.
- **If an arm colours.** Then judge the plan v10 "as named" and no-bleed points (below) on that arm: the
  named objects roughly carry the named colours, and on the M-F257 final the edge columns carry colour
  continuous with the centre (no bleed in from the padding). A flat cast (sepia, all-blue), colours
  plainly unlike those named, or colour bleeding at the edges **is** a finding: the documented limit is
  "may stay grey", not "may take wrong colour". Also note on the report that this source now colours,
  so the documented limit may be broader than the behaviour (a note, not a finding).
- **If the M-F257 arm is grey**, its no-bleed point can't be judged for colour; record "no-bleed: not
  judgeable (grey)". The no-band point is still judged and still fails the case.
- **Plan v10 clauses**, judged as the colour record above records them (since #1114 verified, a final that stays grey is recorded, not a finding):
  - **In colour, as named.** On both M-F256 finals and the M-F257 final, at the frames those cases
    sample: plainly non-grey, natural colour, with the named objects carrying roughly the named colours,
    as M-F292 judges it.
  - **No bleed, with colour present.** In the M-F257 final the edge columns carry the scene's colours
    continuous with the centre. This is only meaningful once the frame is in colour, which is why the
    arm is re-run with `P_P`.
  - **Fallback.** A fixture still grey with its matched prompt is recorded on #1080 as "loadable,
    prompt-sensitive; not good at 24 GB on <fixture>", with the prompt and job id; it is not a finding
    here on its own.
It is a **finding** if any run fails or warns, any rate, frame count, size, band or follow/override
expectation fails (any M-F256 or M-F257 expectation other than its colour clause, on these runs), an arm
that colours takes a cast, unlike colours or edge bleed, or the two M-F256 arms didn't receive the same
prompt. Grey alone is never a finding here (#1114, verified 2026-11-01).
cleanup: as M-F256 and M-F257: `delete_output(job_id=<id>, workspace="regression-model-specific")` for
each job. Keep the fixtures.
metrics: as M-F256 and M-F257, to their own `regression-perf/` files, with `-matched-prompt` appended to
each condition (`960x544-97f-8fps-matched-prompt`, `portrait-384x544-97f-matched-prompt`). No new file.

absorbs: M-F293 (merged 2026-11-26, suite review)
- M-F293: tester, spec for #1080 from #1064's plan v10 (claude-opus-5-5 via anthropic)

### M-F295 — `restore-colorize` documents the clip-matched prompt and its colour limit: description, stored prompt, skill row, `needs-input-media`-only traits and registry say to write a clip-matched prompt; colour is reliable on a 24 fps 16:9 source, a low-rate or portrait source may stay grey; the skill says to check a frame; the registry names the clip-matched run and the three grey runs
source: tester, spec for #1114 from #1064's plan v12 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F227. Free: discovery calls, a skill read and three `validate_workflow` calls, no
GPU. Two arms on the same template, skill row and registry entry. **Arm P (clip-matched prompt)** is
plan v10's amendment (Q10 (a), Q11 (i)); it replaces M-F227's "it has the same traits as
`templates/ltx2/restore-deblur`" bullet with the traits check below, and M-F227's and M-F285 (absorbed M-F254)'s other
checks stand. **Arm L (colour limit)** checks plan v12's stage C wording (Q12 (a)). Arm P's checks stand
alongside arm L's: the new wording is added, not swapped for the clip-matched-prompt wording.
expected, arm P (clip-matched prompt):
- **P: Traits.** In `list_workflows(shape="shot", traits="needs-input-media")`, the
  `templates/ltx2/restore-colorize` entry's traits are exactly `["needs-input-media"]`. `has-audio` in
  particular is absent: the output is silent (Q11 (i)). Any other trait is a finding, whatever
  `restore-deblur`'s traits are.
- **P: Template description** (the full `get_workflow(name="templates/ltx2/restore-colorize")` document,
  or the `list_workflows` entry if it carries the full text). It says, in substance, all of:
  - the `prompt` must describe this clip and name its colours;
  - a prompt that doesn't (the default included) leaves the clip grey, and the default is a worked
    example of the form, not a general-purpose prompt.
  Wording may differ; a description that only says "edit the prompt" or "the prompt can be changed"
  without saying an unmatched prompt leaves it grey is a finding.
- **P: The default stays.** `get_workflow(..., variables_only=true)`: `prompt` still defaults to a
  `prompt:ltx2/…` reference (the stored prompt is kept as the example, not removed or made required).
- **P: Stored prompt.** `get_prompt(<that name, minus "prompt:">)`: its text still has M-F227's four
  phrases ("Reference shows", "Edited shows the same scene with natural colors restored", `COLORIZE`,
  "only color information differs"). Its **`description`** field says the same as the template's: the
  prompt has to describe the caller's clip and name its colours, and this one is an example that leaves
  an unlike clip grey.
- **P: Skill.** The `dw:ltx-2.5` skill's `restore-colorize` row (or the text it links for that route):
  - tells the composing agent to look at a frame of the source (it names `get_output_frames`, or says
    "look at a frame" of the source clip) before writing the prompt;
  - tells it to write both panels of the dual-panel prompt for that clip, naming the colours;
  - doesn't present the stored default as enough on its own.
  M-F227's skill points (the route row, "black-and-white or washed-out footage") still hold.
- **P: Registry.** `list_loras(model="Lightricks/LTX-2.5-Diffusers")`: `ltx-2.5/ic-colorization` is still
  `proven` with `workflow: null`. Its `evidence` note says the colour holds **with a clip-matched
  prompt** and names job `f80056a98e62`. If no `evidence` field shows over MCP, record that the note
  can't be checked; `proven` and `workflow: null` still can. (Arm L's Registry bullet reads the same
  entry and does not allow "can't check".)
- **P: An inline caller prompt validates.** `validate_workflow(name="templates/ltx2/restore-colorize",
  workspace="regression-model-specific", arguments={"source_video": "asset:ic-colorize/src-bw-124f.mp4",
  "prompt": "Reference shows a woman talking to camera in an office, in black and white. Edited shows the same scene with natural colors restored: warm skin, dark brown hair, a blue shirt, beige walls. COLORIZE. Only color information differs."})`
  → `valid: true`, `warnings: []`, a non-null `plan.estimate`. The caller-written prompt is the route
  the plan relies on, so refusing or warning on inline text is a finding. (The colours named here are
  only a shape check; nothing runs.)
In arm P it is a **finding** if any of the following holds:
- the traits include anything but `needs-input-media`;
- the description, the stored prompt's description or the skill row misses its point above;
- the default `prompt` is gone or no longer a stored-prompt reference;
- the registry note doesn't mention a clip-matched prompt or doesn't name `f80056a98e62`;
- the inline-prompt validate is refused or warns.
expected, arm L (colour limit):
- **L: Template description.** In the full `get_workflow(name="templates/ltx2/restore-colorize")` document
  (the `list_workflows` compact entry may be shortened; read the full one), the description says, in
  substance, both of:
  - colour is reliable on a **24 fps 16:9** source;
  - a **low-frame-rate** or **portrait** source **may stay grey even with a matched prompt**.
  Wording may differ. Naming only one of the two source kinds, or saying the limit applies only to an
  unmatched prompt, is a finding.
- **L: Arm P's description points still there.** The same description still says the prompt must describe
  the clip and name its colours, and that an unmatched prompt (the default included) leaves it grey.
- **L: No false cure.** Neither the description nor the skill row suggests that setting `frame_rate` (for
  example to 24), lowering `lora_scale`, or another argument of this template fixes the grey on a
  low-rate or portrait source. The plan names no fix (Q12 (b) is a non-goal), and the override arm
  `3579d7d376b2` at `frame_rate: 24` stayed grey. Suggesting one is a finding. Pointing the caller to
  another route or to a 24 fps 16:9 source is fine.
- **L: Frame rate unchanged (Q7).** `get_workflow(name="templates/ltx2/restore-colorize",
  variables_only=true)`: `frame_rate` still defaults to `"source"`; `lora_scale` still defaults to 1.0;
  `prompt` still defaults to a `prompt:ltx2/…` reference; no variable added or removed against M-F227
  and arm P (stage C changes no variable).
- **L: Skill row.** The `dw:ltx-2.5` skill's `restore-colorize` row (or the text it links for that route):
  - states the limit in a few words: reliable on 24 fps 16:9, low-rate or portrait may stay grey;
  - tells the composing agent to **check a frame of the result**, and that a grey result means this
    route doesn't take that source (in substance; wording may differ);
  - still carries arm P's skill points (look at a frame of the source, write both panels naming the
    colours) and M-F227's ("black-and-white or washed-out footage").
  A row that says only "check the result" without saying what grey means, or that tells the agent to
  re-run with another prompt or seed as the remedy for grey on such a source, is a finding.
- **L: Registry.** `list_loras(model="Lightricks/LTX-2.5-Diffusers", status="proven")`: the
  `ltx-2.5/ic-colorization` entry is still `proven` with `workflow: null`, and its `evidence` (in any
  item, whether the existing note was extended or a new item added) names all three of
  `763968953985`, `3579d7d376b2` and `cf3ad9b05f4f` and says those runs stayed grey on an 8 fps / portrait
  source. The existing evidence still names `f80056a98e62` (arm P) and `b70c30a5e8e4`. Naming
  `718e232f76b0` as the coloured 24 fps 16:9 contrast is expected by the plan; its absence is a note,
  not a finding. (As of 2026-10-31 the entry's `evidence` is visible over MCP, as a list of
  `{job, issue, note}` items, so "can't check" is not an outcome here.)
- **L: Still validates clean.** `validate_workflow(name="templates/ltx2/restore-colorize",
  workspace="regression-model-specific", arguments={"source_video":
  "asset:ic-colorize/src-bw-960x544-97f-8fps.mp4", "num_frames": 97})` and the same with
  `"source_video": "asset:ic-colorize/src-bw-384x544-97f.mp4"`: each `valid: true` with a non-null
  `plan.estimate`, as M-F274 (absorbed M-F255) has them. The limit is documentation only; a new refusal of a low-rate or
  portrait source is a finding. (A new advisory warning on these sources is not promised by the plan:
  record it as a note if one appears.)
In arm L it is a **finding** if any point above misses: the description or skill row lacks either half of the
limit, the skill row lacks "check a frame of the result" and what grey means, any wording offers a
`frame_rate`/`lora_scale`/argument cure, a variable or default changed, the registry evidence lacks
any of the three job ids or the earlier ones, or either validate is refused.
cleanup: none. Discovery and validate only.
metrics: none.

absorbs: M-F291 (merged 2026-11-26, suite review)
- M-F291: tester, spec for #1080 from #1064's plan v10 (claude-opus-5-5 via anthropic)

### M-F296 — `separate_stems` on a clip shorter than htdemucs' segment is repeatable and never louder than its input
source: tester, verified in #1130 (claude-opus-5-5 via anthropic)
Model/pipeline: htdemucs (the `demucs` package's pretrained `BagOfModels`, `max_allowed_segment` 7.8 s), via the
`separate_stems` task. A clip shorter than the segment is separated once, with no random shift averaging, so its
output is deterministic and this case may assert levels. GPU-light: each run took 1 to 5 s on cuda, with nothing to download.
Setup: workspace = this suite's, passed on every call. The input is the shared asset
`asset:qa-cast/instrumental-bed.mp3` (a Music 3 instrumental, 38.2 s, 44.1 kHz stereo). Inline workflow,
`id: "QAM296"`, two steps: `score`: `slice_audio(audio: "asset:qa-cast/instrumental-bed.mp3", start_frame: 0,
num_frames: 124, fps: 24)`, result `{content_type: "audio/wav", file_base_name: "slice"}`, a 5.17 s slice. `stems`:
`separate_stems(audio: "previous_result:score")`, result `{content_type: "audio/wav", file_base_name: "stems"}`.
validate → bind cost (`minutes: null`, basis `unknown`) → `run_workflow(wait_seconds=55)`, three times in a row.
expected:
- All three jobs succeed, and no step is `reused`.
- No stem clips. Each run's `job.warnings` names no stem at or over full scale, and no stem's peak (from the
  warnings, or `get_gallery_metadata` where a stem has no warning) is more than 1 dB above the slice's own peak
  (about −3.16 dBFS; read it with `get_gallery_metadata` on the slice).
- Most of the slice's energy is in `other`. `get_gallery_metadata` on `stems-0.0-other.wav` reports a
  `mean_dbfs` and `integrated_lufs` within 1 dB of the slice's own. No stem's mean is above the slice's.
- The three runs agree. Each stem's peak and mean level matches across the runs to within 0.1 dB. When #1130
  was verified, they matched exactly: drums −3.35 peak / −44.98 mean, bass −26.56 / −46.43, other −12.05 /
  −32.14 (−29.11 LUFS), vocals −26.78 / −46.51.
It is a **finding** if a stem clips or peaks well above the input, as stems once did at +6 to +14 dBFS (job
`4c41eb4246fa`). It is also a finding if the levels move between identical runs: before the fix, the drums
peak ranged over 11.5 dB across five runs. A "quiet overall" or "near-silent" warning on drums, bass or vocals is
expected for this instrumental and isn't a finding.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for each of the three jobs.
metrics: none.

### M-F297 — Whisper's looping hallucination over a whole instrumental comes back with every chunk marked `suspect`
source: tester, verified in #1138 (claude-opus-5-5 via anthropic)
Model/pipeline: the Whisper model behind `transcribe_audio`. Run on music with no speech, it hallucinates loops
of a 3-word and a 5-word phrase ("I love you", "I love you so much") and can decode the same loop several times
over the same span. Utility job, about 10 s warm on cuda.
Setup: workspace = this suite's, passed on every call. Input is the shared asset
`asset:qa-cast/instrumental-bed.mp3` (a Music 3 instrumental, 38.2 s, no speech). Inline workflow
`id: "QAM297"`, one step `fullseg`: `transcribe_audio(audio: "asset:qa-cast/instrumental-bed.mp3", timestamps:
"segment")`, result `{content_type: "application/json", file_base_name: "fullseg"}`. Validate, bind cost
(`minutes: null`, basis `unknown`), `run_workflow(wait_seconds=55)`, then `get_output_text` on the JSON with
`max_characters` large enough to reach the end of `chunks` (about 13 000). Then repeat with `timestamps: "word"`
(step `fullword`) and read at least the first 20 chunks.
expected:
- Both jobs succeed.
- Segment mode: **every** chunk carries a `suspect` reason, whatever text or spans Whisper produces. When #1138
  was verified, there were 4 chunks: one "I love you" loop (0.0–7.0) and three identical "I love you so much"
  loops (0.08–7.08), all `repetition`. A chunk that repeats an earlier chunk's words over an overlapping span
  is marked, not left bare. Collapsing the duplicate also passes.
- Word mode: every chunk read carries a `suspect` reason.
- If a tail warning fires (segment mode had one: transcript ends at 7.1 s, audio goes on to 37.5 s), it says
  "audio activity", never "audible speech".
It is a **finding** if any chunk from either mode comes back with no `suspect` field. Before the fix, the
5-word loop slipped past the 4-word loop limit and its duplicate chunks went unmarked (job `db6e81a60c5e`). It
is also a finding if the tail warning calls music "speech".
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for both jobs. Never delete the
shared asset.
metrics: none.

### M-F298 — the H3 anti-burn LoRA is catalogued `trial` or `rejected` (or `proven` once Don's Q4 verdict on #1151 is "yes, better"), as `fl2va` continuation-only, with its licence and evidence citing real `probe-1151` jobs
source: tester, spec for #1159 from #1151's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 LoRA catalog, entry `minimax-h3/h3-antiburn` (file `loras/minimax-h3/h3-antiburn.json`).
The weights are `Imagineer13/H3-Anti-Burn-LoRA`, `h3_antiburn_universal_v1.safetensors`. Free: discovery and
job reads only. The probe jobs live in workspace `probe-1151`, not this suite's workspace.
Steps:
1. `list_loras(model="MiniMaxAI/MiniMax-H3")`. Then the same call with `status="proven"`, with `workflow="fl2va"`
   and with `workflow="ref2va"`.
2. For every job id in the entry's `evidence`: `get_job(<id>, workspace="probe-1151")`.
expected:
- Step 1 lists one entry named `minimax-h3/h3-antiburn` (another name is a pass only if it contains `antiburn`
  and a comment on #1151 or #1159 states the name). Its fields:
  - `status` is `trial` or `rejected`, or `proven` only if #1151 carries that verdict;
  - `model_name` `Imagineer13/H3-Anti-Burn-LoRA` and `weight_name` `h3_antiburn_universal_v1.safetensors`;
  - `base_models` contains `MiniMaxAI/MiniMax-H3`;
  - `license` names the MiniMax H3 Community License (the free text or the `minimax-h3-community` id other entries
    use);
  - `workflow` contains `fl2va` and does not contain `ref2va`;
  - `evidence` names #1151 (or #1159) and at least one job id.
- If `trial`, also:
  - `scale.default` is 0.6, and the range, where the schema holds one, is [0.4, 0.8];
  - `stacks_with` names the turbo entry the chained-segments template uses (`lightx2v/Minimax-h3-Turbo`,
    `minimax_h3_fl2v_turbo_4step_v1.2_768p_bf16.safetensors`, by its catalog name);
  - `use_when` says continuation segments only, never segment 1, and that it needs a hand-built chain until a
    chain option exists.
- The entry is in the `workflow="fl2va"` listing, not in the `workflow="ref2va"` listing, and not in the
  `status="proven"` listing unless #1151 carries that verdict.
- Step 2: every cited job exists in `probe-1151`. Each job a `trial` entry cites `succeeded`. A `rejected` entry
  may cite a failed job.
It is a **finding** if:
- the entry is missing;
- it is `proven` while #1151 carries no comment from Don giving the Q4 verdict "yes, better";
- the licence is missing, or `workflow` includes `ref2va`;
- `evidence` names no job, or a job that `get_job` can't find in `probe-1151`;
- a `trial` entry's scale default isn't 0.6, or its `use_when` doesn't confine it to continuation segments.
cleanup: none. Never delete the `probe-1151` jobs: the entry cites them.
metrics: none.
amended: 2026-11-26, suite review: dropped the pointer to M-F300, which is retired; nothing else changed.

### M-F303 — the anti-burn entry stays off single-clip and reference-to-video use: `recommend_loras` doesn't offer it there, and the partition check warns on `ref2va` only
source: tester, spec for #1159 from #1151's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 catalog matching for `minimax-h3/h3-antiburn` (catalog `workflow` `fl2va`). It covers
`recommend_loras` and the `trial` partition check (M-F152's rule: a `trial` entry that disagrees with the step
warns, and never refuses). Free: `recommend_loras` queries the Hub but downloads nothing, and the rest is
validation only. Workspace `regression-model-specific`. Skip with a note if the entry is absent.
Steps:
1. `recommend_loras(model="templates/minimax/reference-to-video", query="anti-burn skin texture continuation")`.
2. `recommend_loras(model="templates/minimax/video-with-audio", query="anti-burn skin texture continuation")`.
3. Take `A` = the entry's `{"model_name","weight_name"}` from `list_loras(model="MiniMaxAI/MiniMax-H3")`. Using M-F142's
   carrier `C(WF, LORAS)`:
   - (a) `validate_workflow` on `C(ref2va, [A])`;
   - (b) `validate_workflow` on `C(fl2va, [A])`.
expected:
- Step 1 (`ref2va`): the catalog rows don't include `minimax-h3/h3-antiburn`.
- Step 2 (`t2va`, a single clip): the catalog rows don't include it. If they do, because `workflow`/`use_when`
  matching can't express "continuation only", the plan counts it as a **note, not a failure**. Record it on #1151
  with the reply's row.
- (a) `valid: true`, with a warning at `steps[0].pipeline.loras[0].weight_name` that names
  `minimax-h3/h3-antiburn`, its status and the partition mismatch. If the entry is `rejected`, a refusal naming it
  is also correct (M-F153's status gate).
- (b) `valid: true`, with no partition or "names neither" warning about the anti-burn file.
It is a **finding** if:
- step 1 offers the entry for `ref2va`;
- (a) is clean, or is refused while the entry is `trial`;
- (b) warns about the partition.
cleanup: none.
metrics: none.

### M-F305 — chain `duration_seconds` sets the length: frames and audio trimmed exact, `segments` ignored with a log, and the combinations it can't honour refused
source: tester, verified in #1204 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3 fl2va (`MiniMaxAI/MiniMax-H3` + `lightx2v/Minimax-h3-Turbo`) through
`templates/minimax/chained-segments`. Validate is free; the one run takes about 5 min on an RTX 3090 (304.8 s).
Steps:
1. `validate_workflow` the template with `{"duration_seconds": 10, "segments": 7}`, then with `{"duration_seconds": 30}`,
   then with `{"segments": 3}` (`duration_seconds` left at its null default).
2. `run_workflow` the template with `{"duration_seconds": 10, "segments": 3}` (bound acknowledgement, `wait_seconds`
   1500). Then `get_gallery_metadata` on the final mp4, and `get_job_events(kinds=["log"])`.
3. `validate_workflow` three inline one-step fl2va chain workflows. Each has `chain: {duration_seconds: 10,
   segment_argument: "image", fps: 24, frame_snap: {modulus: 17, remainder: 5}}` plus one extra key: (a)
   `match_audio: true`; (b) `continuity: "guide", guide_frames: 22, guide_backoff: 17`; (c) `continuity:
   "last_frame", carry_pick: {"sharpest": 6}`. Also validate a control with no extra key.
expected:
- Step 1: all three `valid: true`. With `duration_seconds` 10 the estimate is the 3-segment price (13.5 min `catalog`,
  not scaled to 7: `segments` is overridden). With 30 it is scaled for 7 segments (`derived`, `scaled` naming
  `segments 7 vs 3`). With a null `duration_seconds` beside the `segments` default, it validates as an ordinary
  3-segment chain.
- Step 2: `succeeded`. `frame_count` is **240** (= round(10 × 24)), `fps` 24.0, `duration_seconds` 10.0,
  `audio_stream_seconds` 10.0, and audio `frames` = 10 × `sample_rate` exactly. `media.shots` sum to 240, and the last
  shot is shorter than a whole segment. One log line says `'segments' (3) ignored: 'duration_seconds' (10) sets the
  segment count`.
- Step 3: the control is `valid: true`. (a), (b) and (c) are each `valid: false` at their chain, and the error names
  `duration_seconds` and the extra key. Seed-independent: this case asserts length and messages only, never content.
It is a **finding** if the output is not 240 frames, or the audio is not 10.0 s long; if `segments` silently wins or
no log line says it was ignored; or if any of (a)–(c) validates.
cleanup: `delete_output(job_id=<step 2's job>)`.
metrics: none.

### M-F306 — `add-sound` over a 30 fps clip keeps the clip's own rate and frame count, and the too-long refusal names the declared ceiling
source: tester, verified in #1208 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3 audio pass (`MiniMaxAI/MiniMax-H3`) through `templates/minimax/add-sound`. Validates are
free. The fixture takes seconds, and the pass takes about 3.1 min on an RTX 3090.
Steps:
1. Fixture: `run_workflow` an inline one-step workflow, task `fit_to_model` with `{"video":
   "asset:qa-cast/ep357-episode.mp4", "width": 960, "height": 544, "num_frames": 155, "mode": "stretch"}` and
   `result: {"content_type": "video/mp4", "fps": 30}`. That gives a silent clip at 30 fps with 155 frames (124 once
   retimed to 24 fps).
2. `validate_workflow templates/minimax/add-sound` with `source_video` = the fixture's `output:`, a `prompt`
   containing `<d>The kettle is boiling, come in and sit down.</d>`, and `num_frames` left at its default. Then
   validate it again with `num_frames: 158`.
3. `run_workflow` the first set of arguments (bound acknowledgement, `wait_seconds` 55, then `wait_for_job`). Then
   run `get_gallery_metadata` on the final mp4, and `compare_outputs` it against the fixture at 0, 2.0 and 5.1 seconds.
4. `validate_workflow` the template with `source_video: "asset:qa-cast/ep368-episode.mp4"` (1413 f) and the default
   `num_frames`.
expected:
- Step 2: the default-`num_frames` validate is `valid: true`. The `num_frames: 158` validate is refused with a message
  naming the source's 155 frames at 30 fps and "124 once retimed to 24 fps".
- Step 3: `succeeded`, with no `fps_mismatch` warning in `job.warnings`. The output has `fps` **30.0**, `frame_count`
  **155** and `duration_seconds` 5.1667, and `audio_stream_seconds` is the same length within one frame. The audio
  stream exists, because the source had none. PSNR against the fixture is above 35 dB at every point (it measured
  40-42 dB). That shows the source's picture was kept and not regenerated.
- Step 4: refused. The message says "renders at most 345 frames" and "trim it to 345 frames or fewer". It does not
  say "14 seconds".
- This case asserts rate, count, length, picture fidelity and messages only. It never asserts what the
  unseeded track says.
It is a **finding** if the output is written at 24 fps, if its frame count differs from the fixture's, if a 30 fps
clip whose retimed count matches is refused, or if the over-ceiling refusal omits the 345 limit.
cleanup: `delete_output(job_id=<step 1's job>)`, `delete_output(job_id=<step 3's job>)`.
metrics: none.

### M-F311 — the guide documents `turbo_lead_in` as an H3 argument counting evaluations, and the acceleration guide states the `first_block` refusal and a measured compile cost
source: tester, spec for #1352 from #1326's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3 with the turbo LoRA (`lightx2v/Minimax-h3-Turbo`, adapter name `turbo`). Free: guide and
issue reads, plus job reads for the compile measurement.
Steps:
1. `get_guide("workflows", section="turbo_lead_in")` (matched loosely; if no section resolves, read the H3 arguments
   section under "Pipeline Configuration", where `guide_noise` lives).
2. `get_guide("acceleration", section="FirstBlockCache")` and `get_guide("acceleration", section="torch.compile")`
   (or whichever section the workflows text points at for the compile figure).
3. Read #1352's hand-off comment for the compile-measurement job ids (`gh issue view 1352 --repo
   dkackman/diffusers-workflow --comments`). For each id, `get_job(<id>)` and `get_job_events(<id>)`.
expected:
- The workflows guide has a passage on `turbo_lead_in` that says all of these:
  - it is an int ≥ 0, and absent or 0 means no lead-in;
  - it counts transformer **evaluations**, not `num_inference_steps` (a 5-step turbo schedule is 4 evaluations);
  - for the first N evaluations of each pipeline call the adapter named `turbo` runs at scale 0, its configured
    scale applies from evaluation N+1, and other adapters are left alone;
  - it is a step argument, so in a chain it rides to every segment, segment 1 included;
  - what it refuses: a non-integer, a negative, N ≥ the evaluation count, a step with no adapter named `turbo`, a
    non-H3 step, and the `first_block` cache.
- The acceleration guide says `first_block` is refused alongside `turbo_lead_in`, and gives the `torch.compile`
  cost of a lead-in as a measured figure: extra seconds (or a percentage) and whether it recompiles per scale value.
  It does not call that cost "unverified" or "likely".
- The hand-off names at least two compile jobs, one with `turbo_lead_in: 1` and one without. Each exists and
  `succeeded`, and each ran H3 with `torch.compile` on (its realized workflow or events show it). The guide's figure
  is consistent with their wall times, within 10%.
It is a **finding** if the guide passage is missing, describes the count as steps, omits any refusal above, states no
compile figure or still says "unverified", or if a cited compile job is missing, failed or wasn't compiled.
cleanup: none.
metrics: none.

### M-F313 — `turbo_lead_in` at validate and at `run_workflow`: refusals for the out-of-range and non-integer values, no `turbo` adapter, a non-H3 step, the `first_block` cache; and 0, 1 and the last legal value validate clean on both the 4- and 8-evaluation turbo chains, with an unchanged estimate
source: tester, spec for #1352 from #1326's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3 `fl2va` with the turbo LoRA, through `templates/minimax/chained-segments` (5 steps, 4
evaluations, adapter `turbo`) and `templates/minimax/chain-video-continuity` (9 steps, 8 evaluations), plus one
non-H3 pipeline (LTX-2.5, `templates/ltx2/text-to-video`). Free: validates, plus run attempts that must queue nothing.
Setup: the plan adds no template variable, so the argument goes on the H3 step itself. `get_workflow` each template,
and make an inline copy with `turbo_lead_in` added to the H3 step's `arguments` (beside `guide_noise`'s place). If
the build did add a template variable after all, passing it through `arguments` is equally acceptable; note which
route was used. `arguments={"segments": 2, "num_frames": 124, "seed": 42}` on every call.
Steps (workspace `regression-model-specific`):
1. `chained-segments` copy (4 evaluations): validate with `turbo_lead_in` `4`, `5`, `-1`, `"1"`, `1.5` and `true`.
2. `chain-video-continuity` copy (8 evaluations): validate with `turbo_lead_in: 8`.
3. `chained-segments` copy with `turbo_lead_in: 1` and `lora_adapter_name: "fast"`. Then again with
   `lora_model_name: null` (no adapter loaded at all).
4. An inline copy of `templates/ltx2/text-to-video` with `turbo_lead_in: 1` on its pipeline step.
5. `chained-segments` copy with `turbo_lead_in: 1` and `cache: {"type": "first_block", "threshold": 0.05}`.
   Then the same cache with `turbo_lead_in` absent, as a control.
6. `run_workflow` the step 1 copy with `turbo_lead_in: 4`, and the step 3 copy with `"fast"`, each with a bound
   `acknowledged_cost` from a clean validate of the same copy at `turbo_lead_in: 1`. Then `list_jobs`.
7. Legal values, `chained-segments` copy: validate with `turbo_lead_in` absent, `0`, `1`, `2` and `3`.
8. Legal values, `chain-video-continuity` copy: validate with `turbo_lead_in` `0`, `2`, `3` and `7`.
expected:
- Steps 1–2: each refused, naming `turbo_lead_in`. `4`, `5` and `8` name the evaluation count (4 or 8) and say no
  turbo evaluation would be left. `-1` names the lower bound. `"1"`, `1.5` and `true` say an integer is required: a
  boolean or a string is not coerced.
- Step 3: both refused, naming `turbo_lead_in` and the missing adapter `turbo`. The error lists the adapter names the
  step has: `fast` in the first, none in the second.
- Step 4: refused as an unknown argument on a non-H3 step (or naming H3 as the only pipeline that takes it).
- Step 5: refused, naming both `turbo_lead_in` and the `first_block` cache. The control's outcome is whatever it is
  today: if it is refused too, the lead-in refusal must still name `turbo_lead_in`.
- Step 6: both refused with the same causes as at validate, and `list_jobs` shows no new job.
- Steps 7–8: every validate is `valid: true` with no error and a `plan.estimate`. No warning names `turbo_lead_in` (a
  warning that was already there with it absent is fine).
- Steps 7–8: the estimates with the argument equal the estimate without it: the lead-in adds no steps.
It is a **finding** if any of steps 1–6 validates or queues a job, if a refusal doesn't name its cause, or if the
no-`turbo` refusal doesn't list the adapter names present.
It is a **finding** if any of the step 7–8 values is refused, so the legal range is narrower than the plan states (3
is the last legal value on 4 evaluations and 7 on 8), or if the estimate moves.
cleanup: none (no job is queued; if step 6 queued one, `cancel_job` it and `delete_output(job_id=...)`).
metrics: none.

absorbs: M-F312 (merged 2026-11-27, suite review, pass 2)
- M-F312: tester, spec for #1352 from #1326's plan v2 (claude-opus-5-5 via anthropic)

### M-F314 — `turbo_lead_in: 0` gives the same output as no argument; `1` differs, with one lead-in event per segment saying 1 of 4
source: tester, spec for #1352 from #1326's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3 `fl2va` chain with the 4-step turbo LoRA (`minimax_h3_fl2v_turbo_4step_v1.2_768p_bf16`,
adapter `turbo`), through M-F313's inline copy of `templates/minimax/chained-segments`. Three runs of a 2-segment
chain, each about 5 min on an RTX 3090. Run on lem (cuda).
Setup: `arguments={"segments": 2, "num_frames": 124, "seed": 42, "tier": "draft"}` on every run, and
`num_inference_steps: 5` set explicitly. If the draft tier forces a different step count, the evaluation count M is
steps − 1, and every "of 4" below reads "of M".
Steps (workspace `regression-model-specific`, `validate_workflow` first each time and bind its estimate):
1. Run A: `turbo_lead_in` absent. Run Z: `turbo_lead_in: 0`. Run L: `turbo_lead_in: 1`. Run them in that order,
   back to back, with `wait_seconds` 55 and then `wait_for_job`.
2. `get_job_events(<id>)` for each run. Read the log lines.
3. `compare_outputs` A against Z, and A against L, on the final mp4, at 0.5 s, 2.0 s, 5.0 s and 8.0 s (straddling the
   seam).
expected:
- All three `succeeded`, with the same frame count, size, fps and audio length.
- A and Z are identical: `compare_outputs` reports identical frames (PSNR infinite, or the tool's identical flag) at
  every point.
- A and L differ visibly at every point: PSNR well under the identical mark, not just float noise. The opening frame
  of segment 1 is included, since segment 1 gets the lead-in too.
- L's events carry exactly one line per segment (2 in all) reading `turbo lead-in: evaluations 1..1 with adapter
  'turbo' at 0 of 4` (or the same with the build's exact wording, naming N = 1, the adapter `turbo`, scale 0 and
  M = 4). A and Z carry no lead-in line.
It is a **finding** if A and Z differ at all, if L equals A, if L's lead-in line is missing on a segment, appears
more than once per segment, or states other than 1 of 4, or if A or Z logs a lead-in.
cleanup: keep run A's job id for M-F315 if it runs next in the same session; otherwise `delete_output(job_id=...)`
for all three.
metrics: none.

### M-F315 — after a lead-in run, finished or cancelled, the next run on the same warm worker has its turbo scale back: the configured one, not 1.0
source: tester, spec for #1352 from #1326's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F314, on one warm worker. About six 2-segment runs, 25–30 min on an RTX 3090. Run on lem (cuda).
Setup: the M-F314 arguments. Every run must land on the same worker with the model kept warm: run them back to back
with nothing else queued, and confirm the worker from each `get_job` (or `get_health`'s `workers`). A run that lands
on another worker voids its comparison: record "worker changed" and rerun it, which is not a finding.
Steps (workspace `regression-model-specific`):
1. B1: baseline (`turbo_lead_in` absent). Run A from M-F314 counts as B1 if it was the run just before.
2. `turbo_lead_in: 1`, run to the end.
3. B2: baseline again. `compare_outputs` B1 against B2 at 0.5, 2.0, 5.0 and 8.0 s.
4. `turbo_lead_in: 2`. Watch `get_job_events` and `cancel_job` it once segment 1's denoise has started and before
   segment 2 finishes (mid-segment: after at least one denoise progress event of a segment). Confirm it is
   `cancelled`.
5. B3: baseline again. `compare_outputs` B1 against B3 at the same points.
6. Configured scale other than 1: run C1 with `lora_scale: 0.7` and no lead-in, then `lora_scale: 0.7` with
   `turbo_lead_in: 1`, then C2 with `lora_scale: 0.7` and no lead-in. `compare_outputs` C1 against C2.
expected:
- B2 and B3 are identical to B1 at every point. A cancelled lead-in leaves no turbo-at-0 state behind.
- C2 is identical to C1. The restore puts back the configured 0.7, not 1.0. C1 differs from B1, which shows the
  0.7 scale took effect at all.
- Step 4's cancelled job's events show its lead-in line before the cancel.
It is a **finding** if any later baseline differs from its first baseline on the same worker, since that would mean
`turbo` stayed at 0 or came back at a different scale.
cleanup: `delete_output(job_id=...)` for every run, including the cancelled one.
metrics: none.

### M-F320 — the H3 `num_frames` check refuses exactly what the pipeline refuses: a literal 25 out on ref2va, t2va and fl2va at the step's own path; 107, 346 and 360 out; 108, 120, 124, 130 and 345 in
source: tester, spec for #1364 from #1361's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` modular pipeline (`MiniMaxH3ModularPipeline`), workflows ref2va, t2va, fl2va.
**Free**: validate only, nothing loads. Workspace `regression-model-specific`. Needs the shared
`asset:qa-cast/hal-portrait.jpg` and `asset:qa-cast/priya-portrait.jpg`.
The pipeline rounds a count up to the next `17n+5` and accepts 5–15 s at 24 fps, so on today's diffusers 107 (4.46 s)
and 346 or 360 (both round to 362, 15.08 s) are refused. 108 and 120 round to 124, and 130 to 141; those run.
The 120..360 in diffusers' own message is the raw range, not the accepted one (plan v1, "Corrections").
Before #1364 all three workflows below validated `valid: true` with `num_frames: 25` (pinned 2026-11-14 on lem),
and the run then failed after the model load (#1361, job `445dc323ca8c`). These base workflows are reused by
M-F321 to M-F326:
- **W_ref** (#1361's workflow, minus its quantization, which validate doesn't need):
  `{"id":"spec1364","seed":42,"steps":[{"name":"shot","pipeline":{"configuration":{"component_type":"ModularPipeline","load_components":{"dtype":"torch.bfloat16"}},"from_pretrained_arguments":{"model_name":"MiniMaxAI/MiniMax-H3","workflow":"ref2va"},"arguments":{"prompt":"subject_definitions:\n<Subject 1> is the man in <Picture 1>.\n\nscene: <Subject 1> nods. Static medium shot.","references":[{"reference_type":"diffusers.modular_pipelines.minimax_h3.MiniMaxH3ImageReference","from_file":"asset:qa-cast/hal-portrait.jpg"}],"num_frames":25,"width":960,"height":544,"num_inference_steps":8,"output":["videos","audio","sampling_rate"]}},"result":{"content_type":"video/mp4","fps":24}}]}`
- **W_t2va**: W_ref with `workflow: "t2va"`, no `references`, and `prompt: "A man sits at a kitchen table and nods. Static medium shot."`.
- **W_fl2va**: W_ref with `workflow: "fl2va"`, no `references`, `"image": "asset:qa-cast/priya-portrait.jpg"` and
  `prompt: "The woman turns toward the window. Static medium shot."`.
Steps:
1. **Arm A (literal 25, three workflows).** `validate_workflow(workspace="regression-model-specific", workflow=W)`
   for each of W_ref, W_t2va, W_fl2va, each with its `num_frames: 25` as written.
2. **Arm B (the range's edges, ref2va).** `validate_workflow(workspace="regression-model-specific", workflow=W_ref)`
   with `num_frames` set to each of 107, 346, 360, 108, 120, 124, 130, 345 in turn.
expected, arm A, for each of the three:
- `valid: false`, with an error whose `path` is `steps[0].pipeline.arguments.num_frames`, and no other error.
- The message names the 5–15 s range (`5`/`5.0` and `15`/`15.0` seconds), 24 fps, the rounded count `39`, and the
  nearest accepted counts `124` and `345`.
In arm A it is a **finding** if any of the three validates clean, if the error is at another path (an `arguments.num_frames`
path means a variable rule, not this check), or if the message omits the range, the rounded count or the accepted counts.
expected, arm B:
- 107, 346 and 360: `valid: false`, each with exactly one error, at `steps[0].pipeline.arguments.num_frames`. The
  message gives the count it rounds to (107, 362, 362).
- 108, 120, 124, 130 and 345: `valid: true`, with no error at all. 130 is not refused for being off the grid (a
  warning that it becomes 141 is allowed, not required).
In arm B it is a **finding** if an in-range count is refused or an out-of-range one validates clean.
cleanup: none (nothing is queued or written).
metrics: none.

absorbs: M-F319 (merged 2026-11-26, suite review)
- M-F319: tester, spec for #1364 from #1361's plan v1 (claude-opus-5-5 via anthropic)

### M-F321 — an inline H3 `width` or `height` that isn't a multiple of 32 is refused at its own path; each bad value gets its own error
source: tester, spec for #1364 from #1361's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3`, ref2va and t2va. **Free**: validate only. Workspace `regression-model-specific`.
M-F056 (arm H3) covers the templates' declared rule. This case covers inline JSON, which declares none.
All calls are `validate_workflow(workspace="regression-model-specific", workflow=...)` on W_ref (M-F320 (absorbed M-F319)) with
`num_frames: 124` and the sizes below.
expected:
- `width: 950, height: 544` → `valid: false`, exactly one error, at `steps[0].pipeline.arguments.width`, naming 32.
- `width: 960, height: 540` → exactly one error, at `steps[0].pipeline.arguments.height`, naming 32.
- `width: 950, height: 540` → two errors, one at each path.
- `width: 950, height: 544, num_frames: 25` → two errors, at `...arguments.width` and `...arguments.num_frames`.
- `width: 960, height: 544` → `valid: true`, no errors. The same on W_t2va at `num_frames: 124`.
- W_t2va with `width: 950` → the same single `width` error as on W_ref.
It is a **finding** if an off-32 size validates clean, if 960×544 is refused, or if one bad value hides another's error.
cleanup: none.
metrics: none.

### M-F322 — a catalog H3 template whose rule is declared is refused once, at `arguments.<name>`, never also at `steps[...]`
source: tester, spec for #1364 from #1361's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/minimax/reference-to-video` and `templates/minimax/music-video` (MiniMax-H3).
**Free**: validate only. Workspace `regression-model-specific`.
Steps and expected:
1. `validate_workflow(workspace="regression-model-specific", name="templates/minimax/reference-to-video",
   arguments={"num_frames": 22})` → `valid: false` with **exactly one** error, at `arguments.num_frames`, whose
   message still begins `'num_frames' is 22, which this workflow does not accept: must be at least 124. Accepted: 124 to 345`
   (as pinned on lem 2026-11-14). No error `path` starts with `steps[`.
2. The same with `arguments={"num_frames": 346}` → exactly one error, at `arguments.num_frames`, none at `steps[`.
3. `validate_workflow(..., name="templates/minimax/music-video", arguments={"width": 480, "height": 272, "num_inference_steps": 4})`
   → exactly one error, at `arguments.height`, none at `steps[`.
4. `validate_workflow(..., name="templates/minimax/reference-to-video")` with no arguments → `valid: true` (M-F123
   covers every H3 template's defaults).
It is a **finding** if a template value is refused twice (once by its declared rule, once by the pipeline check) or
if the declared refusal's path or message changed.
cleanup: none.
metrics: none.

### M-F323 — a `for_each` H3 step with one off-range member is refused at the written step's path, naming that member
source: tester, spec for #1364 from #1361's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3`, t2va. **Free**: validate only. Workspace `regression-model-specific`.
Workflow W_each (validated clean on lem 2026-11-14, before #1364):
`{"id":"spec1364-each","seed":42,"variables":{"shots":[{"name":"long","nf":124},{"name":"short","nf":25}]},"steps":[{"name":"shot","for_each":"variable:shots","pipeline":{"configuration":{"component_type":"ModularPipeline","load_components":{"dtype":"torch.bfloat16"}},"from_pretrained_arguments":{"model_name":"MiniMaxAI/MiniMax-H3","workflow":"t2va"},"arguments":{"prompt":"A man sits at a kitchen table and nods. Static medium shot.","num_frames":"item:nf","width":960,"height":544,"num_inference_steps":8,"output":["videos","audio","sampling_rate"]}},"result":{"content_type":"video/mp4","fps":24,"file_base_name":"item:name"}}]}`
Steps: `validate_workflow(workspace="regression-model-specific", workflow=W_each)`; then the same with the second
entry's `nf` set to 124.
expected:
- W_each: `valid: false`, exactly one error, at `steps[0].pipeline.arguments.num_frames` (the written step, not an
  expanded index such as `steps[1]`). The message identifies the offending member, by its name `short` or its index
  (`shots[1]` or entry 1), and gives the rounded count 39. The `long` member draws no error.
- Both entries at 124: `valid: true`.
It is a **finding** if the list validates clean, if both members are refused, or if the error doesn't say which member.
cleanup: none.
metrics: none.

### M-F324 — the check runs after substitution: an unconstrained `variable:` that resolves to an off-range count is refused; an unchecked step stays clean
source: tester, spec for #1364 from #1361's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` (t2va), and LTX-2.5 (`templates/ltx2/text-to-video`) as the non-H3 control.
**Free**: validate and get_workflow only. Workspace `regression-model-specific`.
Only a variable that **declares** a constraint skips this check (plan v1: the declared rule owns that refusal).
A variable with no constraint is checked on its substituted value. All calls are
`validate_workflow(workspace="regression-model-specific", ...)`.
Steps and expected:
1. W_var = W_t2va (M-F320 (absorbed M-F319)) with `"variables": {"nf": 25}` and `"num_frames": "variable:nf"` (no `variable_constraints`).
   → `valid: false`, exactly one error, at `steps[0].pipeline.arguments.num_frames`.
2. W_var with `"variables": {"nf": 124}` and `arguments={"nf": 25}` → the same single error. With `arguments={"nf": 124}`
   → `valid: true`.
3. W_t2va with `num_frames`, `width` and `height` all removed from `arguments` (pipeline defaults) → `valid: true`,
   and no error or warning mentions `num_frames`, the 17n+5 grid or the 32 rule.
4. Non-H3 control: `get_workflow("templates/ltx2/text-to-video")`, take its definition, and set the pipeline
   step's `arguments.num_frames` to the literal `25` (on LTX's 8n+1 grid). Validate it inline → no error at any
   `...arguments.num_frames` path, and nothing in errors or warnings mentions MiniMax, 24 fps, 5–15 s or 17n+5. If
   it isn't `valid: true`, the same definition with literal `121` must give the identical error list.
It is a **finding** if step 1 or 2 validates clean, if step 3 or 4 gains an error from this check.
cleanup: none.
metrics: none.

### M-F325 — `run_workflow` of an inline H3 step with `num_frames: 25` is refused before any job exists
source: tester, spec for #1364 from #1361's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3`, ref2va. **Free**: the refusal happens before queueing. Workspace `regression-model-specific`.
Steps:
1. `list_jobs(workspace="regression-model-specific")` and note the newest job id.
2. `validate_workflow` on W_ref (M-F320 (absorbed M-F319)) with `num_frames: 124`, and keep its `plan.fingerprint` and `estimate.minutes`.
3. `run_workflow(workspace="regression-model-specific", inline_workflow=W_ref, acknowledged_cost={"fingerprint":
   <step 2's>, "minutes": <step 2's>, "downloads": []})`, with W_ref's `num_frames: 25` as written.
4. `list_jobs(workspace="regression-model-specific")` again.
expected:
- Step 3 returns a validation refusal naming `steps[0].pipeline.arguments.num_frames`, with no `job_id`.
- Step 4's newest job is step 1's: nothing was queued.
- If step 3 refuses on the cost acknowledgement instead (a fingerprint mismatch) and creates no job, record it as
  inconclusive rather than a finding, and retry once with `acknowledged_cost` read from that refusal.
It is a **finding** if a job is created, or if the job reaches a model load.
cleanup: if a job was created, `cancel_job` it, then `delete_output(job_id=<id>)`.
metrics: none.

### M-F326 — the `validate_workflow` description and the workflows guide say a bound the pipeline publishes is checked at validate
source: tester, spec for #1364 from #1361's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3 (docs only). **Free**: tool schema and guide reads.
Steps: read the `validate_workflow` tool description from the MCP tool list; `get_guide("workflows",
section="Authoring a workflow from an agent")`; `get_guide("workflows")` index, then the section listing what
validate checks.
expected:
- The `validate_workflow` description says that a bound the workflow declares **or the pipeline publishes** is an
  error at validate, in those words or the same sense.
- The authoring section has a line saying that H3 literal `num_frames`, `width` and `height` are checked against the
  pipeline's limits, and that `variable_constraints` is still how a template refuses a value before substitution.
- The validate-checks list names the pipeline-limits check.
- None of them states a new number the pipeline doesn't (124–345, 17n+5, 32 and 5–15 s at 24 fps are the pipeline's).
It is a **finding** if any of the three is missing, or the guide says inline H3 values go unchecked.
cleanup: none.
metrics: none.

### M-F335 — a second FLUX 3 Klein upsample job on a warm 24 GB card frees the previous job's Klein before the upsampler loads, and succeeds
source: tester, verified in #1265 (claude-opus-5-5 via anthropic)
Model/pipeline: FLUX 3 Image Klein (`black-forest-labs/flux-3-image-klein`) with its prompt upsampler
(`black-forest-labs/flux-3-image-klein-pup`), via `templates/flux3/upsample-then-generate` and
`templates/flux3/image-edit`. The two don't fit one 24 GB card together. Run on lem (cuda, RTX 3090 24 GB). About 4 min.
Setup: run alone, with nothing else queued. Back-to-back jobs must land on the same card: confirm each job's `device`
from its `get_job`. A pair that lands on two cards voids the comparison. Rerun the second job (another seed) until it
lands on a card the first job warmed. That is not a finding.
Steps (workspace `regression-model-specific`):
1. `upsample-then-generate` with `request: "a red fox in fresh snow at dawn"`, `seed: 21`. Note its card.
2. Straight after, on the same card: `upsample-then-generate` with `request: "a lighthouse on a cliff at dusk, gulls
   overhead"`, `seed: 22`. The request must differ, because identical arguments are served by the step cache and
   skip the path.
3. Once a card is warm from an `image-edit` run at its defaults with `seed: 13`, run `image-edit` with `seed: 14` on
   that card.
4. `get_job_events(kinds=["pipeline_released"])` on each second job, plus its unfiltered first ~15 events.
expected:
- Every job succeeds. No CUDA OOM loading `flux-3-image-klein-pup`.
- Each second job's first `memory` event shows the prior Klein resident (about 19 GB allocated). Next comes a
  `pipeline_released` event with `step: upsample`, `reason: task_models_need_room`, and `gpu_memory_allocated_mb` near
  0. It comes before the upsample `phase task` event.
- The second job's Klein step (`text_to_image` / `edit`) has `load_cached: false` in its manifest `timing`.
It is a **finding** if the second job OOMs, if no `pipeline_released` precedes the upsample task, or if Klein
reads `load_cached: true` after an upsample ran.
cleanup: `delete_output(job_id=...)` for every run.
metrics: none.

### M-F344 — an H3 ref2va refine whose `source_video` is a `trim_video` off the 17n+5 grid is refused at validate, with the run-time message; an on-grid trim validates clean
source: tester, verified in #1372 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3`, `fl2va` source segment and `ref2va` refine. **Free**: validate only.
Workspace `bench` (it holds `bench/constitution-speaker.jpg` and `bench/constitution-narration-retimed.wav`).
Workflow W_trim (inline, `seed: 1`, steps in order; each pipeline step's `configuration` is just
`{"component_type": "ModularPipeline"}`, prompt any short text, 1344×768, 20 steps, output
`["videos","audio","sampling_rate"]`):
1. `aud01`: `slice_audio` of the narration, start 0, 192 frames, fps 24.
2. `seg01`: H3 `fl2va`, `num_frames` 192, `image` the speaker still, `hold_audio: previous_result:aud01`.
3. `rtailsrc01`: `trim_video` of `previous_result:seg01`, `start_frame` S, `num_frames` N.
4. `raud01`: `slice_audio` of the narration, start S, N frames, fps 24.
5. `restore01`: H3 `ref2va`, `references` = one `MiniMaxH3ImageReference` from the still,
   `source_video: previous_result:rtailsrc01`, `refine_strength` 0.3, `hold_audio: previous_result:raud01`,
   `num_frames` N.
Steps: `validate_workflow(workspace="bench", inline_workflow=W_trim)` with (S, N) = (72, 120), (69, 123), (68, 124),
and once with (72, `variable:tail_frames`) where `variables: {"tail_frames": 120}` and every N above reads it.
expected:
- (72, 120): `valid: false`, an error at `steps[4].pipeline.arguments.source_video` reading "source_video has 120
  frames, off the 17n + 5 grid the step renders on: the pipeline would render 124 and pad the source, drifting the
  mask - trim the clip to 107 frames or pad it to 124".
- (69, 123): the same refusal at the same path, naming 123 frames, 124 and 107.
- (68, 124): `valid: true`, with no error at all and no warning that mentions the grid (VRAM projection warnings are
  allowed). `plan` is present.
- The `variable:` version: the same 120-frame refusal as (72, 120). The variable is resolved, not skipped.
It is a **finding** if an off-grid trim validates clean (the run then refuses it at `restore01` after the source
segment has rendered, about 15 min on lem, as job `dd3e9db5f675` did), or if the on-grid trim is refused.
cleanup: none.
metrics: none.

### M-F345 — `refine_windows` at validate without the experimental flag: clean for `{}`, the explicit defaults and a `variable:`-bound value; refused without `refine_strength`, beside `refine_tiles` or a conditioning input, for a bad `overlap`/`frames`, an unknown key or non-object value, an off-grid rebased `frames`, a `source_video` over 15 s, and under its old name
source: tester, spec for #1376 from #1230's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` `t2va` refine between `encode_h3_latents` and `decode_h3_latents`. **Free**: validate only.
Workspace `regression-model-specific`; needs the `qa-1230/chain-26s.mp4` fixture (make it first if missing). The
server is lem as it normally runs, with no `DW_EXPERIMENTAL_REFINE_WINDOWS` set (a refusal naming that flag below
means it is still gated).
Workflow W_win (inline, used by M-F345–M-F360), four steps in order:
1. `encode`: `encode_h3_latents(source="asset:qa-1230/chain-26s.mp4")`.
2. `refine`: an H3 pipeline step whose `pipeline` (configuration, `from_pretrained_arguments`, LoRA, scheduler) is
   copied from the `base` step of `get_guide("workflows", section="Promoting an H3 take to 768p in latent space")`,
   with arguments `prompt` "a woman speaking to camera in a softly lit room", `width` 960, `height` 544,
   `latents: "previous_result:encode.latents"`, `num_frames: "previous_result:encode.num_frames"`,
   `refine_strength` 0.3, `refine_windows` RW, `hold_audio: "asset:qa-1230/chain-26s.mp4"`, the guide's step count,
   seed 1230, and `output` `["videos","audio","sampling_rate","latents"]`.
3. `decode`: `decode_h3_latents(latents="previous_result:refine.latents", num_frames="previous_result:encode.source_frames")`.
4. `final`: `pair_audio(video="previous_result:decode", audio="asset:qa-1230/chain-26s.mp4", fit="video")`, result `video/mp4`.
Steps: every arm is `validate_workflow(workspace="regression-model-specific", inline_workflow=...)` on W_win or the
variant the arm names, one call per lettered row. Report a failure by arm and row (for example "E(c)").
- **Arm A (clean forms).** W_win with RW = (a) `{}`;
  (b) `{"frames": 42, "overlap": 12, "blend": "pyramid", "positions": "rebased"}`; (c) `"variable:windows"` with
  `variables: {"windows": {"frames": 42, "overlap": 12}}`; (d) `{"frames": 22, "overlap": 7}` (other legal values).
- **Arm B (no `refine_strength`).** W_win with RW `{}` and the `refine_strength` argument removed. Then once more with
  `refine_strength: null` in place of removing it.
- **Arm C (`refine_tiles`).** W_win with RW `{}` and a `refine_tiles` argument added to `refine` (use the form
  `get_schema`/`get_pipeline_signature` documents for it; any legal value). Then remove `refine_windows` and validate
  again (the control).
- **Arm D (conditioning inputs).** W_win with RW `{}`, and in turn one of these added to `refine` (each a separate
  `validate_workflow` call; values in the shape `get_schema`/`get_pipeline_signature` documents, any media from the
  Fixtures section, e.g. `asset:qa-cast/priya-portrait.jpg` for an image):
  `image`, `keyframes`, `guides`, `last_image`, `references`, `latent_anchor`. Change the step's
  `from_pretrained_arguments.workflow` to the one that takes the argument (`fl2va` for `image`/`last_image`, `ref2va`
  for `references`) where `t2va` refuses it on its own.
- **Arm E (`overlap` vs `frames`).** W_win with RW = (a) `{"frames": 42, "overlap": 42}`; (b)
  `{"frames": 42, "overlap": 50}`; (c) `{"frames": 42, "overlap": 41}`; (d) `{"overlap": 42}` (against the default
  `frames` 42); (e) `{"frames": 42, "overlap": 0}`; (f) `{"frames": 0}`; (g) `{"frames": 42, "overlap": -1}`;
  (h) `{"frames": "42"}` (a string that is not a `variable:` reference).
- **Arm F (unknown key, non-object value).** W_win with RW = (a) `{"frames": 42, "windw": 8}`; (b)
  `{"blend": "linear-ish"}` (a value outside the `blend` choices `get_schema` lists); (c) `{"positions": "absolute-ish"}`;
  (d) `42`; (e) `"yes"`; (f) `[42, 12]`.
- **Arm G (rebased grid).** W_win with RW = (a) `{"frames": 40, "positions": "rebased"}`; (b)
  `{"frames": 42, "positions": "rebased"}`; (c) `{"frames": 40}` (rebased by default); (d) `{"frames": 40,
  "positions": <the other value get_schema lists>}`.
- **Arm H (`source_video` over 15 s).** A two-step workflow: `refine` as in W_win but with
  `source_video: "asset:qa-1230/chain-26s.mp4"` in place of `latents`/`num_frames` (and `num_frames` 624 if the step
  needs one), RW `{}`; then `final` `pair_audio` as in W_win reading `previous_result:refine`.
- **Arm I (the old name).** W_win with `refine_windows` replaced by
  `experimental_refine_windows: {"frames": 42, "overlap": 12}`. Then with both arguments present.
expected:
- **Arm A.** All four: `valid: true`, with no error and no warning naming `DW_EXPERIMENTAL_REFINE_WINDOWS`, "experimental" or
  `refine_windows`; `plan` present with an `estimate`.
  It is a **finding** if any of them is refused, or if the refusal names the experimental flag (the stage's whole point
  is that the argument is out of the flag).
- **Arm B.** Both: `valid: false`, an error at `steps[1].pipeline.arguments.refine_windows` (or whose message names
  `refine_windows`) saying it needs `refine_strength`.
  It is a **finding** if either validates clean, or the refusal only surfaces at run time.
- **Arm C.** With both: `valid: false`, an error naming `refine_windows` and `refine_tiles` as not usable together.
  The control (tiles alone): no error naming `refine_windows`.
  It is a **finding** if the pair validates clean.
- **Arm D.** Each: `valid: false`, an error naming `refine_windows` and the added argument (a window has no place to put a
  whole-take condition). The refusal is about the pair, not merely that `t2va` doesn't take the argument.
  It is a **finding** if any of the six validates clean beside `refine_windows`.
- **Arm E.**
  - (a), (b), (d): `valid: false`, an error naming `refine_windows` and saying `overlap` must be less than `frames`.
  - (c): no error about `overlap` vs `frames` (it may be refused for another stated rule, e.g. the positions grid in
    arm G; then the message names that rule, not the overlap one).
  - (f), (g), (h): `valid: false`, each naming `refine_windows` and the offending key.
  - (e): either clean or refused with a message naming `overlap`; record which.
  It is a **finding** if (a), (b) or (d) validates clean, or (c) is refused for the overlap rule.
- **Arm F.** Each: `valid: false`, an error naming `refine_windows`; (a) names the key `windw`; (b) and (c) name the key and
  the allowed values.
  `null` and `false` are not in this arm: whatever the schema says they mean (off, most likely) is fine.
  It is a **finding** if an unknown key is accepted silently, or any of (b)–(f) validates clean.
- **Arm G.**
  - (a) and (c): `valid: false`, an error naming `refine_windows`, `frames` 40 and the grid it must sit on, ideally
    naming the nearest legal values.
  - (b): clean.
  - (d): no grid refusal (record the result; the grid belongs to rebased positions).
  It is a **finding** if (a) or (c) validates clean (the off-grid rebase renders at the wrong positions), or (b) is
  refused.
- **Arm H.** `valid: false`, an error at `refine` naming the 15 s ceiling and `encode_h3_latents` as the route for a longer take.
  It is a **finding** if it validates clean, or the refusal says nothing about `encode_h3_latents`.
- **Arm I.** Both: `valid: false`, an error naming `experimental_refine_windows` and telling the caller to use `refine_windows`.
  It is a **finding** if the old name validates clean (two names for one thing), or is refused without naming the new one.
cleanup: none.
metrics: none.

absorbs: M-F347, M-F348, M-F349, M-F350, M-F351, M-F352, M-F353, M-F354 (merged 2026-11-26, suite review)
- M-F347: tester, spec for #1376 from #1230's plan v2 (claude-opus-5-5 via anthropic)
- M-F348: tester, spec for #1376 from #1230's plan v2 (claude-opus-5-5 via anthropic)
- M-F349: tester, spec for #1376 from #1230's plan v2 (claude-opus-5-5 via anthropic)
- M-F350: tester, spec for #1376 from #1230's plan v2 (claude-opus-5-5 via anthropic)
- M-F351: tester, spec for #1376 from #1230's plan v2 (claude-opus-5-5 via anthropic)
- M-F352: tester, spec for #1376 from #1230's plan v2 (claude-opus-5-5 via anthropic)
- M-F353: tester, spec for #1376 from #1230's plan v2 (claude-opus-5-5 via anthropic)
- M-F354: tester, spec for #1376 from #1230's plan v2 (claude-opus-5-5 via anthropic)

### M-F346 — the workflows guide documents `refine_windows` as a supported argument with its defaults and "not a burn fix"
source: tester, spec for #1376 from #1230's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` windowed refine. **Free**: read the guide.
Steps: `get_guide("workflows")` (the index), find the section on refining a long take in time windows, and read it with
`get_guide("workflows", section=<its name>)`.
expected:
- The section exists, and neither its title nor its text calls it experimental or tells the reader to set
  `DW_EXPERIMENTAL_REFINE_WINDOWS`.
- It names the argument `refine_windows` (not `experimental_refine_windows`) and states the defaults: `frames` 42,
  `overlap` 12, `blend` pyramid, `positions` rebased.
- It says the pass smooths seams and is not a burn fix (those words or plainly the same claim).
- It still gives the encode → refine → decode → `pair_audio` recipe and says a `source_video` over 15 s is refused in
  favour of `encode_h3_latents`.
It is a **finding** if the section is still the "Experimental" one, names the flag, or omits the defaults or the
not-a-burn-fix line.
cleanup: none.
metrics: none.

### M-F355 — the other scratch spikes stay behind `DW_EXPERIMENTAL_REFINE_WINDOWS` after the windowed refine leaves it
source: tester, spec for #1376 from #1230's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` guide chains. **Free**: validate only.
Steps: `validate_workflow(workflow_path="templates/minimax/chained-segments", workspace="regression-model-specific",
arguments=...)` with the template's defaults plus, in turn (a separate call each; where the template exposes no
variable for it, copy the template with `get_workflow` and add the key to the step's `chain` inline):
(a) `experimental_capstone: {"enter_below_sigma": 0.5}`; (b) `experimental_latent_carry: true`;
(c) `keystone: "segment_1"` with `keystone_slot: "latent"`; (d) `keystone: "segment_1"` with `anchor_every: 2`;
(e) the SelfLift spike, under whatever argument name `get_schema` gives it (search the `pipelines` and `steps`
sections for "SelfLift"/"selflift"; if no such argument exists any more, record that and skip (e)).
expected:
- Each: `valid: false`, an error naming the argument and `DW_EXPERIMENTAL_REFINE_WINDOWS`.
- The `get_schema("pipelines")` descriptions of these keys still say they are refused unless that flag is set.
It is a **finding** if any of them validates clean on a server without the flag: promoting one argument must not
ungate the rest.
cleanup: none.
metrics: none.

### M-F357 — a windowed refine over a take shorter than one window returns that take, full length, with its audio
source: tester, spec for #1376 from #1230's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` windowed refine. **GPU**: a few minutes; quote `plan.estimate`.
Steps: W_win from M-F345 with RW `{}`, changed so that it starts with two steps:
`clip`: `trim_video(video="asset:qa-1230/chain-26s.mp4", start_frame=0, num_frames=124)` and
`aud`: `slice_audio(audio="asset:qa-1230/chain-26s.mp4", start_frame=0, num_frames=124, fps=24)` (argument names as
`get_task` gives them); `encode` reads `previous_result:clip`, and `refine`'s `hold_audio` and `final`'s `audio`
read `previous_result:aud`. 124 frames is 32 latent frames, under the default window of 42. Validate, run with
`wait_seconds=1500` (note "M-F357 sub-window take").
expected:
- `valid: true` at validate (a short take is not refused for being shorter than a window).
- The job completes; `final` has 124 frames (±1) at 24 fps with the cut's audio.
It is a **finding** if a take shorter than one window is refused, crashes, or comes back padded or cut short.
cleanup: `delete_output(job_id=<id>)`.
metrics: none.

### M-F358 — an ordinary H3 template is untouched by the promotion: same cost row, no windowing in its job
source: tester, spec for #1376 from #1230's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` `templates/minimax/video-with-audio`. **GPU**: one default clip; quote
`plan.estimate`.
Steps: `list_workflows(shape="shot")` and note the template's catalog cost row. `validate_workflow` it at its
defaults with `seed: 1230`, then `run_workflow(..., workspace="regression-model-specific", note="M-F358 parity",
wait_seconds=1500)`. `get_job`, `get_job_events`.
expected:
- `plan.estimate` equals the catalog row; the job's wall time is within ±15% of that row (warm or cold as the row
  says).
- No job event or warning mentions windows, `refine_windows` or encode/decode of latents; the job's outputs are the
  template's usual ones (a video with its own generated audio).
- If a `regression-perf/` series exists for this template at seed 1230, the new time sits in its band.
It is a **finding** if the template's cost moves past the noise, or its job runs any windowed path.
cleanup: `delete_output(job_id=<id>)`.
metrics: none.

### M-F359 — a windowed refine that does not ask for `videos` decodes once, saves the time, and gives the same take; both keep the source's length and soundtrack, and the encode VAE is off the card before the refine loads
source: tester, spec for #1377 from #1230's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` windowed refine. **GPU**: two runs of W_win over the ≈26 s chain, about 15–18 min
each; quote both estimates. The memory check needs a CUDA card of at least 24 GB.
Steps: run W_win from M-F345 (RW `{}`, seed 1230) twice in `regression-model-specific`, one after the other:
arm V with `refine`'s `output` `["videos","audio","sampling_rate","latents"]` (note "M-F359 with videos") and arm L
with `["audio","sampling_rate","latents"]` (note "M-F359 latents only"). No step
carries `release_models`. For each: validate, bind `acknowledged_cost`, run with `wait_seconds=1500`, `wait_for_job`
until done, then `get_job`, `get_job_events` (also with `kinds=["memory"]`) and `get_gallery_metadata` on `final` and
on the fixture.
Then `compare_outputs` (or `assess_output` on both) between the two `final` videos.
expected:
- Arm L's events show one VAE decode for the take (in `decode`), none in `refine`; arm V's show `refine` decoding
  too. `refine` in arm L lists no video output; arm V's does.
- Arm L's wall time is lower than arm V's by about 1.5 min (at least 1 min).
- The two `final` videos are the same take: same frame count, and frames equal within re-encode noise.
- Both jobs complete with no error, and no warning names "experimental" or the flag.
- Both `final`s are 960×544, 24 fps, with `frame_count` equal to the fixture's (within 1), `duration_seconds` within
  0.05 s of it, and an audio stream of the same length.
- Both carry the source's own soundtrack: `get_output_audio` on the `final` and on the fixture sound alike (same speech
  at the same times); a `compare_outputs` of the two, if it compares audio, finds them equal within re-encode.
- `get_output_frames` at a few times across arm V's take shows a coherent picture (no black, no frozen window, no window
  that jumps back in time).
- Memory, on arm V (run it first; arm L runs on a warm worker): the first memory event of the `refine` step's load (just after `encode` ends) shows
  `gpu_memory_allocated_mb` below 1000 (about 9941 before #1737), and the event after `decode` shows no growth of
  about 10 GB over the event after `refine`.
It is a **finding** if arm L still decodes inside `refine`, saves no time, or its take differs from arm V's; if a run
fails, the length differs, or the soundtrack is generated rather than the source's; or if the refine load starts with
about 10 GB still allocated or runs out of CUDA memory.
cleanup: `delete_output(job_id=<id>)` for both jobs.
metrics: none.

absorbs: M-F356, M-F509 (merged 2026-12-24, suite review; Don's ruling)
- M-F356: tester, spec for #1376 from #1230's plan v2 (claude-opus-5-5 via anthropic)
- M-F509: tester, verified in #1737 (claude-opus-5-5 via anthropic)

### M-F360 — a non-windowed H3 refine still returns its video
source: tester, spec for #1377 from #1230's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` refine over a `source_video`. **GPU**: a few minutes; quote `plan.estimate`.
Steps: one step: `refine` as in W_win (M-F345) but with `source_video: "asset:qa-cast/ep6-shot1-priya.mp4"`,
`num_frames` 124, `hold_audio` the same asset, no `latents` and no `refine_windows`, `output`
`["videos","audio","sampling_rate"]`. Validate, run (note "M-F360 plain refine"), `get_job`.
expected:
- The job completes and `refine` returns a 124-frame video with audio, as before the stage.
It is a **finding** if skipping the decode leaks into the plain refine (no video, or an error).
cleanup: `delete_output(job_id=<id>)`.
metrics: none.

### M-F362 — `h3-seam-pass` is in the shot catalog with its traits, cost and claims, validates clean with only `source` quoting the flat cost row (directly, or as the curated figure once runs exist), and refuses a source that is not a video
source: tester, spec for #1378 from #1230's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3`, `templates/minimax/h3-seam-pass`. **Free**: catalog read and validate only.
Steps:
1. **Arm C (catalog).** `list_workflows(shape="shot")` (summary form); `get_workflow("templates/minimax/h3-seam-pass")`.
2. **Arm V (validate).** `validate_workflow(workflow_path="templates/minimax/h3-seam-pass", workspace="regression-model-specific",
   arguments={"source": "asset:qa-1230/chain-26s.mp4"})`. Then with no arguments at all.
3. **Arm N (not a video).** `validate_workflow` as in step 2 with `source` = (a) `asset:qa-cast/priya-portrait.jpg` (a still); (b) an audio
   file from the Fixtures section (e.g. `asset:bench/constitution-narration-retimed.wav`, copied with
   `copy_to_workspace` if the workspace lacks it, or any `.wav` the file names in this workspace); (c)
   `asset:qa-1230/no-such-take.mp4`.
expected:
- **Arm C.**
  - The catalog lists `templates/minimax/h3-seam-pass` with the `needs-input-media` trait, a summary and a cost.
  - Its description says about 36–40 GPU-min per minute of take, about 16 GiB peak, and that it smooths seams and is not
    a burn fix.
  - Its one required variable is the source take (`source`); everything else has a default.
  It is a **finding** if it is missing from the shot catalog, lacks the trait or the cost, or drops the not-a-burn-fix line.
- **Arm V.**
  - With `source`: `valid: true`, no error, and a `plan.estimate` that rests on the template's catalog cost row (arm C): with `basis: "catalog"`, `minutes` equals the row; with `basis: "observed"` and `tempered: true`, `curated_minutes` equals the row; with `basis: "observed"` and `runs` ≥ 3, `minutes` is a positive figure and `runs` is reported.
  - With nothing: refused (or a warning that a run would fail) naming `source` as required.
  It is a **finding** if `source` alone does not validate, the catalog-basis estimate or the tempered `curated_minutes` differs from the catalog row, or a tempered estimate lacks `curated_minutes`.
- **Arm N.**
  - (a), (b): `valid: false`, an error naming `source` and saying it must be a video.
  - (c): `valid: false`, naming the missing asset.
  It is a **finding** if any of them validates clean and would fail only once the GPU is spent.
cleanup: none.
metrics: none.

absorbs: M-F361, M-F363 (merged 2026-11-26, suite review)
- M-F361: tester, spec for #1378 from #1230's plan v2 (claude-opus-5-5 via anthropic)
- M-F363: tester, spec for #1378 from #1230's plan v2 (claude-opus-5-5 via anthropic)

### M-F364 — `h3-seam-pass` over the ≈26 s chain: same length, the source's soundtrack, seams no worse
source: tester, spec for #1378 from #1230's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3`, `templates/minimax/h3-seam-pass`. **GPU**: about 15–18 min; quote
`plan.estimate`.
Steps: validate as in M-F362, then `run_workflow(..., arguments={"source": "asset:qa-1230/chain-26s.mp4"},
note="M-F364 seam pass 26 s", wait_seconds=1500)`, `wait_for_job` until done. `get_gallery_metadata` on the output and
the fixture. Run `analyze_seams` (the task, in a one-step task workflow; arguments per `get_task("analyze_seams")`) on
the fixture and on the output; the fixture's seams are where its chain segments join (every ~102 frames after the
first 124, or as `analyze_seams` finds them on the fixture).
expected:
- The job completes; the output is 960×544, 24 fps, with the fixture's frame count (±1) and duration (±0.05 s), and an
  audio stream that is the fixture's own track (as in M-F359).
- At each of the fixture's seams, the output's picture jump is no larger than the fixture's (allow 5% noise), and the
  output shows no new jump between seams larger than the fixture's largest.
It is a **finding** if the length or soundtrack changes, or the seams come out worse than the source's.
cleanup: `delete_output(job_id=<id>)` for the run and the `analyze_seams` jobs; `delete_workflow` any task workflow saved.
metrics: none.

### M-F365 — the long-form skill names `h3-seam-pass`, when it pays, and that it is not a burn fix
source: tester, spec for #1378 from #1230's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3`, the `dw:long-form` plugin skill. **Free**: read the skill.
Steps: invoke the `dw:long-form` skill and read its playbook and its references (`levers.md`, `quality-and-speed.md`,
or whatever files it points at for chain finishing).
expected:
- A line names `templates/minimax/h3-seam-pass` as the seam pass for a finished long take.
- It says when the cost is worth it (the 36–40 GPU-min per minute of take, against visible seams) and that it smooths
  seams but is not a burn fix.
- Nothing in the skill still calls the windowed refine experimental or tells the reader to set
  `DW_EXPERIMENTAL_REFINE_WINDOWS`.
It is a **finding** if the template is missing from the skill, or the skill promises it fixes burn.
cleanup: none.
metrics: none.

### M-F374 — `experimental_keystone_attention` is refused on a server without `DW_EXPERIMENTAL_REFINE_WINDOWS`, and W_KA without it validates clean
source: tester, spec for #1393 from #1391's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` `fl2va`. **Free** once the guide exists (validate only; the setup is a CPU
trim of a few seconds).
**Setup G (the guide clip), shared by M-F374–M-F379.** `run_workflow(workspace="regression-model-specific",
note="M-F374 setup: 22-frame KA guide", wait_seconds=55, inline_workflow=...)` with one task step `trim` running
`trim_video` on `asset:qa-cast/ep6-shot1-priya.mp4` (shared `common/assets`, 124 frames, 24 fps, 960x544, with
audio; see `regression-suite-complete.md` Fixtures) at `start_frame: 102`, `num_frames: 22`, `fps: 24`, with a
`video/mp4` result. `get_job` gives its output; GUIDE is that file as an `output:` reference. Any short H3-sized
clip of 22 frames substitutes.
**W_KA (the probe workflow), shared by M-F374–M-F379.** `get_workflow("templates/minimax/first-and-last-frame")`
and inline it with: workflow `seed: 1391`; variables `width: 960`, `height: 544`, `num_frames: 124`,
`num_inference_steps: 5` (the template's turbo LoRA kept), `attention_backend` set to a **dense** value (`null`; if
validate refuses `null`, the non-sparse value `get_schema("pipelines")` names), since the template's `sparse` is
one of the refusals; in the step's `arguments`, `last_image` removed, `image` set to
`asset:qa-cast/priya-portrait.jpg` (shared, read-only), `guides: [{"video": GUIDE, "frame": 0}]`, and, where a case
says so, `experimental_keystone_attention: KA`. That is the plan's probe shape: the `image` keyframe rows are the
keystone, the `guides` rows the carried frames.
Steps (on lem as it normally runs, without the flag):
1. `validate_workflow(workspace="regression-model-specific", inline_workflow=W_KA)` with no KA.
2. The same with `KA = {}`, and again with `KA = {"balance": 20, "blocks": "31-33,36-44,47"}`.
3. `get_schema("pipelines")`: search for `experimental_keystone_attention`.
expected:
- Step 1: `valid: true`, with no finding about keystone attention (the base probe is a legal fl2va call).
- Step 2, both calls: `valid: false`, a finding naming `experimental_keystone_attention` and
  `DW_EXPERIMENTAL_REFINE_WINDOWS`.
- Step 3: the key is absent from the schema, or present only with a description saying it is refused unless that
  flag is set (the plan adds no schema).
It is a **finding** if the argument validates clean on a flag-off server, or if the refusal does not name the flag.
If step 2 is `valid: true`, this server has the flag set: record that, skip this case, and run M-F375–M-F379.
cleanup: `delete_output(job_id=<setup G job>)` after the last of M-F374–M-F379 that runs this pass.
metrics: none.

### M-F375 — with the flag on, `experimental_keystone_attention: {}` validates clean and the plan shows its defaults; boundary values are accepted; a bad `balance` or `blocks` is a named finding at validate
source: tester, spec for #1393 from #1391's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` `fl2va`. **Free**: validate only.
**Flag-on cases (M-F375–M-F379)** need lem serving with `DW_EXPERIMENTAL_REFINE_WINDOWS=1`. Tell by M-F374 step 2:
if it is refused naming the flag, the server is flag-off, and these cases are recorded **not run (server
flag-off)**, never as a pass.
Steps: setup G and W_KA from M-F374. `validate_workflow(workspace="regression-model-specific",
inline_workflow=W_KA)` once per KA. Report a failure by arm and row (for example "B(k)").
- **Arm A (accepted values):**
  (a) `{}`; (b) `{"balance": 20, "blocks": "31-33,36-44,47"}`; (c) `{"balance": 1}`; (d) `{"balance": 0.5}`;
  (e) `{"blocks": "0"}`; (f) `{"blocks": "49"}`; (g) `{"blocks": "0-49"}`; (h) `{"blocks": "47,31-33"}` (out of order,
  no overlap); (i) `{"balance": 20}` alone and `{"blocks": "40"}` alone.
- **Arm B (refused values):**
  balance — (a) `{"balance": 0}`; (b) `{"balance": -1}`; (c) `{"balance": "20"}` (a string); (d) `{"balance": 1e400}`
  (JSON overflow to infinity; if the call layer refuses to send it, record that and skip (d));
  blocks — (e) `{"blocks": "31-50"}`; (f) `{"blocks": "50"}`; (g) `{"blocks": "-1"}`; (h) `{"blocks": "a-b"}`;
  (i) `{"blocks": ""}`; (j) `{"blocks": "31,31"}`; (k) `{"blocks": "31-33,33"}` (an overlap); (l) `{"blocks": "33-31"}`
  (a reversed range, which lists no block); (m) `{"blocks": "31,,33"}`; (n) `{"blocks": 31}` (a number, not the
  string).
expected, arm A:
- Every call: `valid: true`, no error, and no warning naming the argument as unknown or ignored.
- (a): the validate reply's plan (the step's resolved arguments or the experimental note it carries) shows
  `balance` 20 and `blocks` `31-33,36-44,47` (as the string, or as the 13 indices 31, 32, 33, 36–44, 47). A plan
  that shows `{}` with no defaults is a **finding**: the plan owes the defaults.
- (b) shows the same values as (a).
- (e)–(g): 0 and 49 are in range on H3's 50 blocks (0..N-1, N read off the transformer); `0-49` is all 50.
In arm A it is a **finding** if any of these is refused: (c) is the identity and (d) a weaker keystone, both legal
(`balance` > 0 and finite); (e)–(h) are well-formed in-range lists.
expected, arm B:
- Every call: `valid: false`, with a finding naming `experimental_keystone_attention` and the field (`balance` or
  `blocks`). A blocks finding names the bad token or says what is wrong (out of range with the 0–49 bound,
  malformed, empty, or duplicate).
- (e)–(g) name the range, read from the model's 50 blocks.
- The refusal comes from validate, before any weights load: no job is queued.
In arm B it is a **finding** if any call validates clean, or if a refusal is a generic schema error that names neither the
argument nor the field.
cleanup: none (setup G's output is cleaned by M-F374).
metrics: none.

absorbs: M-F376 (merged 2026-11-26, suite review)
- M-F376: tester, spec for #1393 from #1391's plan v2 (claude-opus-5-5 via anthropic)

### M-F377 — with the flag on, `experimental_keystone_attention` is refused off H3 fl2va, without a keystone or carried guide, and beside TST, sparse attention or a capstone
source: tester, spec for #1393 from #1391's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` (and one LTX-2.5 step). **Free**: validate only. Flag-on (see M-F375).
Steps: `validate_workflow(workspace="regression-model-specific", ...)` with `KA = {}` in each of:
(a) **not fl2va**: `templates/minimax/image-to-video` inlined with its step's `from_pretrained_arguments.workflow` set to `"t2va"` (not its own `"fl2va"`) and the key added to its pipeline step's arguments
(and a dense `attention_backend`), plus `guides: [{"video": GUIDE, "frame": 0}]`;
(b) **not H3**: `templates/ltx2/image-to-video` inlined with the key added to its step's arguments;
(c) **no guides**: W_KA with `guides` removed; (d) W_KA with `guides: []`;
(e) **no image**: W_KA with `image` removed (keep `guides`);
(f) **with TST**: W_KA plus `experimental_tst` in the same call's arguments, at the value `get_schema("pipelines")`
documents as its minimal form (if no such key exists any more, record that and skip (f));
(g) **with sparse attention**: W_KA with `attention_backend: "sparse"` (the template's own default);
(h) **with a capstone**: `templates/minimax/chained-segments` inlined, its H3 step's `chain` given
`experimental_capstone: {"enter_below_sigma": 0.5}` (as in M-F355), and the key added to that step's arguments;
(i) **with gated guide rows**: the same chain with `keystone: "segment_1"`, `keystone_slot: {"frame": 51}` and its
`enter_below_sigma` gate (the form `get_guide("workflows", section="guides")` documents), and the key on the step.
expected:
- Every call: `valid: false`, with a finding naming `experimental_keystone_attention` and what it can't run with
  or without: (a) fl2va, (b) H3, (c)/(d) the guides (nothing carried to re-split), (e) the `image` (no keystone),
  (f) `experimental_tst`, (g) sparse attention, (h) the capstone, (i) the gated rows.
- Removing only the conflicting piece from (f), (g) and (h) (TST dropped, `attention_backend` dense, capstone
  dropped) leaves that call free of any keystone-attention finding. For (h) the chain may still be refused for the
  other reasons the plan leaves open (the key on a chain step); if so, quote the finding.
It is a **finding** if any of (a)–(i) validates clean, or is refused only at run time.
cleanup: none.
metrics: none.

### M-F379 — with the flag on, keystone attention at one seed: the default-key fl2va run completes with an output and no error event; `balance: 1` gives the same take as no argument; `balance: 20` gives a visibly different take but keeps frame 0 (under the keyframe and guide) close to the no-key take's frame 0
source: tester, spec for #1393 from #1391's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` `fl2va`, turbo LoRA, 5 steps, 124 frames at 960x544. **GPU**: three runs, each a
few minutes on lem (quote `plan.estimate`). Flag-on (see M-F375).
Steps: setup G and W_KA from M-F374, run three times at the same seed 1391. Each run: `validate_workflow`, bind
`acknowledged_cost`, then `run_workflow(workspace="regression-model-specific", inline_workflow=W_KA, note=<below>,
wait_seconds=55, acknowledged_cost=...)`, then `wait_for_job` until done.
1. Run (a): no KA, `note="M-F379 baseline seed 1391"`.
2. Run (b): `KA = {"balance": 1}`, `note="M-F379 KA balance 1 seed 1391"`.
3. Run (c): `KA = {}` (balance 20 on the default 13 blocks), `note="M-F378 KA default seed 1391"`. Then `get_job`,
   `get_job_events`, and `get_gallery_metadata` on its video.
4. **Arm I (identity, (b) vs (a)).** `compare_outputs` on the (a) and (b) videos (or `assess_output` on each plus
   `get_output_frames` at `frame:0`, `frame:62`, `frame:123` of both), and `get_job_events` on (b).
5. **Arm D (difference, (c) vs (a)).** `compare_outputs` on (c)'s video against (a)'s, and `get_output_frames` on both
   at `frame:0`, `frame:62` and `frame:123`.
6. **Arm F (frame 0, (c) vs (a)).** `compare_outputs` with (a)'s video as the baseline and (c)'s as the second,
   `at=["frame:0", "frame:1"]`; and `get_output_frames` on (c)'s video at `frame:0`.
expected, arm R (run (c), the default key):
- The job succeeds with one `video/mp4` output: 960x544, 24 fps, 124 frames (within 1), with an audio stream.
- No error event. `job.warnings` and the events hold nothing naming keystone attention as skipped, ignored or
  falling back.
- The events or the job say which attention op the selected blocks ran (cuDNN or native flash): **record which**
  (arm I needs it). If nothing says, record "not reported"; that is a note, not a finding.
In arm R it is a **finding** if the run fails, writes no video, or reports an error event.
expected, arm I:
- (a) and (b) both succeed, with the same frame count, size and fps.
- With b = 1 the re-split is the identity (pK' = pK), so (b) equals (a): **bit-identical** video frames if the
  selected blocks ran the default backend's own op; otherwise **within float tolerance**: no frame differs by eye
  and `compare_outputs` reports a near-zero difference (a per-pixel mean absolute difference under 1 on 0–255, or
  the tool's own "same" verdict). Record which applies, and the op arm R named.
- (a)'s events hold no keystone-attention line at all (no argument, no processor installed).
In arm I it is a **finding** if (b) differs visibly from (a), or if (a) shows any trace of the processor.
expected, arm D:
- The two takes differ visibly in at least one sampled frame (the subject's look, the framing or the background
  pulled toward the keystone still), and `compare_outputs` reports a non-trivial difference, well above
  arm I's (b)-vs-(a) reading.
- Frames 0–21 (under the guide) may stay close in both: the guide rows are held, never denoised. The change is
  expected in the frames the guide leaves free.
In arm D it is a **finding** if the takes are bit-identical or indistinguishable by eye in every sampled frame: the processor
would then not be acting on the selected blocks.
expected, arm F:
- (c)'s frame 0 shows the same subject and setting as the guide's first frame and (a)'s frame 0. With
  `image` set to the guide's first frame, both should show the guide's woman in the office.
- At `frame:0`, `compare_outputs` reads a close match: PSNR above 30 dB and SSIM above 0.9. #1494's fixed build read
  PSNR 39.9, SSIM 0.984 and MAD 1.7. The broken build read PSNR 8.25 and MAD 76.6.
- Frame 1 is not a crossfade or ghost of a second scene.
In arm F it is a **finding** if frame 0 shows a scene that is in none of the image, the guide and the prompt (#1494 showed a
man in a yellow vest in a sitcom living room), or if frame 1 is a double exposure.
cleanup: once every arm has been read, `delete_output(job_id=...)` on (a), (b) and (c), then setup G's (M-F374).
metrics: none.

absorbs: M-F378, M-F380, M-F448 (merged 2026-11-26, suite review)
- M-F378: tester, spec for #1393 from #1391's plan v2 (claude-opus-5-5 via anthropic)
- M-F380: tester, spec for #1393 from #1391's plan v2 (claude-opus-5-5 via anthropic)
- M-F448: tester, verified in #1494 (claude-opus-5-5 via anthropic)

### M-F381 — the workflows guide carries one experimental line for `experimental_keystone_attention`
source: tester, spec for #1393 from #1391's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` docs. **Free**: reads only.
Steps: `get_guide("workflows", section="experimental_keystone_attention")` (the section match is loose; if it does
not resolve, try `section="guides"` and the guide's experimental section from its index). `list_guides`: if an
attributions guide is listed, `get_guide` it and search for "Keystone Attention".
expected:
- The guide names `experimental_keystone_attention` as **experimental**, refused unless
  `DW_EXPERIMENTAL_REFINE_WINDOWS=1`, an H3 `fl2va` call argument with `balance` (default 20) and `blocks`
  (default `31-33,36-44,47`), and that it needs an `image` and `guides` and is refused beside TST, sparse
  attention, a capstone or gated guide rows.
- It states block numbering as an assumption (diffusers' 0–49 taken as ComfyUI's), or the #1391 bench record states the numbering result checked on lem (the record comment on #1391); one of the two must.
- No template description and no MCP tool description names the key (the plan moves no surface).
- If an attributions guide is served: it credits roycho87's NerdNotes tests 19–20, geiru_context_suite's Keystone
  Attention (concepts only) and ckinpdx's Carry Attention. If it is not served over MCP, record that; checking it
  is docs review, not this case.
It is a **finding** if the line is missing, presents the key as stable, or gives different defaults than M-F375
found.
cleanup: none.
metrics: none.

### M-F387 — a cached H3 turbo LoRA file named through `variable:lora_weight_name` is no download; an uncached file in the same repo is one
source: tester, verified in #1392 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 templates with the `lightx2v/Minimax-h3-Turbo` LoRA, on lem (cuda). **Free**: validate only.
Steps:
(a) `validate_workflow("templates/minimax/video-with-audio", arguments={"prompt": "A lighthouse on a cliff at dusk, waves crashing below.", "seed": 42}, workspace="default")`.
(b) The same call plus `"lora_weight_name": "minimax_h3_fl2v_turbo_4step_v1.2_768p_bf16.safetensors"` (the template's default, passed explicitly).
(c) `validate_workflow("templates/minimax/image-to-video", workspace="default")` with the stored defaults.
(d) The call from (a) plus `"lora_weight_name": "minimax_h3_fl2v_turbo_8step_v1.2_768p_bf16.safetensors"`, a file in the same repo that this box has not cached.
expected:
- (a), (b), (c): `plan.downloads_required` is `[]`, because the template's 4-step v1.2 file is cached. That holds even when the file sits only under a snapshot that `refs/main` doesn't name, the layout #1392 hit.
- (d): `downloads_required` holds exactly one entry, `repo: "lightx2v/Minimax-h3-Turbo"` with `filename` set to the 8-step name and a non-null `gb`. The check is per file: the cached sibling doesn't hide the uncached file, and the entry doesn't fall back to the whole repo.
- Before (d), confirm the 8-step v1.2 file is still uncached: no job on this box has loaded it (`list_downloads` and the H3 jobs' `get_job_events`). If one has, use another `Minimax-h3-Turbo` file name that is not cached. A cached name makes (d) pass with `[]` and proves nothing.
It is a **finding** if (a)–(c) list the cached file, or if (d) reports `[]` for a file that is not cached.
cleanup: none.
metrics: none.

### M-F403 — a second int8 Pika H3 job on the other card releases the first card's warm idle worker instead of OOMing the host
source: tester, verified in #1407 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/pika-h3/text-to-video` then `templates/pika-h3/first-and-last-frame`, both at the default int8
(each validates with `host_memory.projected_mb` ~70656, declared). Needs a two-card CUDA box with a host about as big as
lem's (128 GB), where one warm H3 worker plus a second H3 load does not fit. About 10 GPU-minutes.
Steps:
0. `get_memory`: if the host's total RAM is well above lem's 128 GB (one warm H3 worker plus a ~69 GB load fits),
   skip as environment before any run.
1. Start with both cards idle and no job queued (`get_health`). Run `text-to-video` with `num_frames: 124` and wait for it.
   Then `get_memory`: the card it ran on holds a warm worker (host RSS tens of GB), and host `available_mb` is below the
   ~69 GB the next job declares. If it isn't, the box can't show the case: say so and stop rather than counting a pass.
2. `validate_workflow` for `first-and-last-frame` (`num_frames: 124`, `image`/`last_image`: two `cast/` stills). It is
   priced for the other card. Run it and wait.
3. `get_job_events(kinds=["queue_wait"])` on the second job; `get_memory(device=<first card>)`.
4. With the second card now warm, run a light job (`templates/upscale-spandrel` on a `cast/` still). Read its
   `queue_wait` events and `get_memory(device=<second card>)`.
expected:
- Step 2's job **succeeds on the other card**, with no host OOM, worker death or memory error.
- Step 3: two `queue_wait` events with `reason: host_ram`. The first says it is releasing the warm idle worker on the
  first card (naming the card and the GB held). The second says the warm models on that card were released. The first
  card's worker afterward holds about 1 GB RSS and `run_count` 0. The job starts within seconds of being queued (no
  deadlock waiting on an idle worker).
- Step 4: the light job has **no** `queue_wait` event, and the second card still holds its warm worker (RSS unchanged,
  `run_count` ≥ 1). A job that fits must not drop a warm worker.
It is a **finding** if step 2 OOMs or never starts, if the release happens without its events, or if step 4 releases the
warm worker.
cleanup: `delete_output(job_id=...)` for all three jobs.
metrics: none.

### M-F404 — MiniMax-H3-Image lists as two catalog templates: `text-to-image` under `image`, `multi-reference` under `image-edit` with `needs-input-media`, both costed, with no step, guidance, negative or area variable
source: tester, spec for #1424 from #1317's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3-Image (`MiniMaxAI/MiniMax-H3-Image`, diffusers ≥ 0.43), templates
`templates/minimax-h3-image/text-to-image` and `templates/minimax-h3-image/multi-reference`. lem (cuda), workspace
`default`. **Free**: catalog reads only.
Steps:
1. `list_workflows(shape="image")`, `list_workflows(shape="image-edit")`,
   `list_workflows(shape="image-edit", traits="needs-input-media")`.
2. `list_workflows(include_models=true)`.
expected:
- `shape="image"` lists `templates/minimax-h3-image/text-to-image` and not `…/multi-reference`. `shape="image-edit"`
  lists `templates/minimax-h3-image/multi-reference` (also under the `needs-input-media` filter) and not
  `…/text-to-image`. The edit's `traits` include `needs-input-media`. The folder is `minimax-h3-image/`, not under `minimax/`.
- Both entries carry a non-null `cost` with an entry `device: cuda`, `vram_gb: 24` and a positive `minutes` (the plan
  gives t2i ~2.0, a measured figure, one decimal). A `null` cost, or one on a device other than cuda, fails.
- `variable_names`: t2i includes `prompt`, `width`, `height`, `seed`, `weights_dtype`; the edit includes `images`, `prompt`
  and `seed`. **Neither** includes `num_inference_steps`, `guidance_scale`, `negative_prompt` or `min_generation_area`.
- Where the entry has `constraints`, `width` and `height` show a multiple-of-32 rule.
- Step 2 includes a `models/minimax-h3-image` entry (the plan's `workflows/models/minimax-h3-image.json`).
- No `P-H3-Image` or `MiniMax-H3-Image-PE` entry exists anywhere in the catalog.
It is a **finding** if either template is missing or under the other shape, the edit lacks `needs-input-media`, a cost is
missing or not cuda/24, a forbidden variable is exposed, or the models entry is missing.
cleanup: none.
metrics: none.

### M-F405 — each MiniMax-H3-Image template's text states the 64 GB warm floor and the ~120 GB cold first run, names the `<Picture N>` convention, and names no prompt enhancer
source: tester, spec for #1424 from #1317's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3-Image, both `templates/minimax-h3-image/` templates. lem, workspace `default`. **Free**: reads.
Steps: `get_workflow` on `templates/minimax-h3-image/text-to-image` and on `templates/minimax-h3-image/multi-reference`.
expected:
- Each description names a **64 GB** host-RAM floor (warm runs) **and** that a cold first run on a host without the
  quantized cache needs **about 120 GB** of host RAM (Don's Q1 addition). Either number missing from either template fails.
- Each definition declares `host_ram_gb: 64` and a `cost` (as M-F404). `list_workflows(shape="image-edit")` lists the edit template with traits including `needs-input-media` (derived; the definition need not declare them).
- The text encoder is loaded from **`MiniMaxAI/MiniMax-H3`** (cache sharing with H3 video), not from the H3-Image repo.
  `weights_dtype` defaults to `int8`. Default `width`/`height` are **2048**. The t2i carries recommended sizes as
  `presets` that include 2048x2048 and stay within the vendor's 5472x3072.
- The edit's description says references are named one-based **`<Picture 1>`, `<Picture 2>`…** in the prompt, and that
  Klein's are zero-based `<ref_image_0>`. Its `images` variable is a list.
- Neither description nor definition names `MiniMax-H3-Image-PE`, `trust_remote_code`, `custom_pipeline` or
  `P-H3-Image`, except as an explicit "no PE" statement. Neither sets `num_inference_steps`, `guidance_scale`,
  `negative_prompt` or `min_generation_area` as a variable, and no step passes the first three at all (the pipeline
  is six fixed steps, guidance-distilled; rule 2 keeps `min_generation_area` at the pipeline's default).
- The text says the family is CUDA-only.
It is a **finding** if a description lacks the 64 GB or ~120 GB figure, the encoder isn't from `MiniMaxAI/MiniMax-H3`,
the `<Picture N>` convention is missing or zero-based, or a PE / remote-code key appears.
cleanup: none.
metrics: none.

### M-F406 — both MiniMax-H3-Image templates validate clean on lem: no download, the 64 GB host declaration in the plan, no step/guidance/remote-code warning
source: tester, spec for #1424 from #1317's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3-Image, both templates. lem (cuda, RTX 3090s, the 64 GiB H3-Image cache and H3's encoder
already present). Workspace `bench` (it holds `asset:parhelion/kf-open.png`; `asset:cast/estela.jpg` and
`asset:cast/aurelio.jpg` are in the shared `common/assets`). **Free**: validate only. Never on any host but lem (rule 3).
Steps:
1. `validate_workflow(name="templates/minimax-h3-image/text-to-image", workspace="bench")` at defaults.
2. `validate_workflow(name="templates/minimax-h3-image/multi-reference", workspace="bench")` at defaults.
3. Step 2 again with `arguments={"images": ["asset:cast/estela.jpg", "asset:cast/aurelio.jpg",
   "asset:parhelion/kf-open.png"], "prompt": "<M-F408's prompt>", "seed": 1317}`.
4. Step 2 again with a list of one: `images: ["asset:cast/estela.jpg"]` and a prompt naming only `<Picture 1>`.
expected:
- All four: `valid: true`, `errors: []`.
- `plan.downloads_required` is **`[]`** in every one. Any entry (above all one from `MiniMaxAI/MiniMax-H3-Image` or its
  `text_encoder/`) fails, and no run may follow it.
- `plan.host_memory` is present with basis `declared` (or the observed figure where runs exist) and `projected_mb` at
  least **65,536** (64 GB); for `declared` it is 64 GB plus at most the server's ~10% margin (≤ ~72,100).
- `plan.estimate` is present with a positive `minutes` (basis `catalog` from the template's `cost`, or `observed`).
- No warning mentions `num_inference_steps`, steps, `guidance_scale`, guidance, `negative_prompt` or
  `trust_remote_code`. A no-seed warning must not appear (both templates declare `seed`). List any other warning.
- Step 4 (a single-image edit) is clean: one template covers a list of one.
It is a **finding** if any validates invalid, any shows a download on lem, `host_memory` is missing or below 64 GB, or
a step/guidance/remote-code warning appears. The small-host refusal itself is not shown here (rule 3: it would need
another host); its unit test is outside the tester's fence.
cleanup: none.
metrics: none.

### M-F407 — MiniMax-H3-Image validate refuses an off-grid size and the variables the pipeline doesn't take, and accepts the grid's edges
source: tester, spec for #1424 from #1317's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3-Image, both templates. lem, workspace `bench`. **Free**: validate only; nothing is queued.
Steps (each a separate `validate_workflow(name=..., workspace="bench", arguments=...)`; the edit also gets M-F406 step
3's `images`/`prompt`):
1. t2i `width: 2050`; t2i `height: 2050`; t2i `width: 2047`; edit `width: 2050`.
2. t2i `width: 2080, height: 2048`; t2i `width: 5472, height: 3072` (the vendor's largest recommended size).
3. On **each** template, separately: `num_inference_steps: 8`; `negative_prompt: "blurry"`; `guidance_scale: 4.0`;
   `min_generation_area: 1048576`.
4. Edit with `images: []`.
expected:
- Step 1: each `valid: false` with an error at `arguments.width` (or `arguments.height`) naming the multiple-of-32 rule.
  It is refused at validate, before any load. A *warning* that the value rounds to 2048/2080 does not meet the plan
  (it promises a refusal).
- Step 2: both `valid: true` with no size error (2080 and 5472/3072 are on the 32 grid).
- Step 3: each `valid: false` with an error at `arguments.<name>` saying the workflow declares no such variable. All
  eight (four names × two templates) are refused.
- Step 4: `valid: false`, with an error at `arguments.images` carrying the template's reason (plan v5 Q6; M-F417 covers
  it in full). A warning alone does not meet the plan. (The plan builds no upper-bound or `<Picture N>` numbering check,
  so a long list or a mis-numbered prompt isn't tested here.)
It is a **finding** if an off-grid size validates clean, an on-grid size is refused, any forbidden variable is
accepted, or an empty `images` is not refused at `arguments.images`.
cleanup: none.
metrics: none.

### M-F408 — a MiniMax-H3-Image text-to-image at defaults completes on lem at 2048x2048, coherent, within its catalog cost as M-F420 judges it, with no download and no H3 video insert engaged
source: tester, spec for #1424 from #1317's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/minimax-h3-image/text-to-image` (MiniMax-H3-Image, int8, offloaded). lem only, one 24 GB card,
quantized cache present (warm in the cache sense: no cold quantize). Workspace `bench`. About 2–3 GPU-minutes.
Steps:
1. `validate_workflow` as M-F406 step 1 with `arguments={"prompt": "A studio portrait of a woman in her thirties with
   short dark curly hair and a green wool coat, soft window light from the left, plain grey backdrop, looking at the
   camera, photographic, sharp focus.", "seed": 1317}`. Bind its `acknowledged_cost`. Stop if `downloads_required`
   isn't `[]`.
2. `run_workflow(name="templates/minimax-h3-image/text-to-image", workspace="bench", arguments=<same>,
   acknowledged_cost=<bound>, note="M-F408", wait_seconds=55)`, then `wait_for_job` until done.
3. `get_job`, `get_job_events`, `get_output_image`.
expected:
- `succeeded`, one image, **2048x2048**: the described woman, coherent, with no tiling seams, banding or noise field.
- Timing as M-F420 (plan v5 Q7): record the card it ran on; a cached run is no more than 10% over `cost.minutes` (a
  faster run passes), and a run that loads is reported with and without its load and isn't held to the cost.
- No download event. No event or warning naming `trust_remote_code`, steps or guidance.
- No H3 video insert engages: no event from hold, mask, anchor, guides, windows, sparse attention or TST (the
  insert/class pin the plan adds keeps them off; here it's observable as their absence).
- No out-of-memory error. If `get_memory` is read right after, the card's peak is under 24 GB.
It is a **finding** if the job fails, the image is the wrong size or incoherent, the timing fails M-F420's rule, a
download happens, or an H3 insert event appears.
cleanup: `delete_output(job_id=<the job>)`.
metrics: wall minutes → `regression-perf/M-F408.jsonl` (seed it on the first passing run).

### M-F409 — a MiniMax-H3-Image three-reference edit completes on lem, keeps the `<Picture 1>` face, and is within its catalog cost as M-F420 judges it
source: tester, spec for #1424 from #1317's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/minimax-h3-image/multi-reference` (MiniMax-H3-Image edit, int8). lem only, workspace `bench`.
References (plan v3): `asset:cast/estela.jpg` (`<Picture 1>`, shared `common/assets`), `asset:cast/aurelio.jpg`
(`<Picture 2>`, shared) and `asset:parhelion/kf-open.png` (`<Picture 3>`, in `bench`). About 3–4 GPU-minutes.
Steps:
1. `validate_workflow` with `arguments={"images": ["asset:cast/estela.jpg", "asset:cast/aurelio.jpg",
   "asset:parhelion/kf-open.png"], "prompt": "The woman from <Picture 1> and the man from <Picture 2> stand side by side
   in the setting of <Picture 3>, both facing the camera, waist-up, with the lighting and colour grade of <Picture 3>.
   Keep the woman's face, hair and age exactly as in <Picture 1> and the man's as in <Picture 2>.", "seed": 1317}`.
   Bind `acknowledged_cost`; stop if `downloads_required` isn't `[]`.
2. `run_workflow` the same with `note="M-F409"`, `wait_seconds=55`, then `wait_for_job`.
3. `get_job`, `get_job_events`, `get_output_image` on the still, and `get_output_frames` (or `get_output_image` via a
   job output) on the `cast/estela.jpg` reference for comparison.
expected:
- `succeeded`, one still at the template's default size (2048x2048).
- The woman is recognisably `cast/estela.jpg` (face shape, hair, apparent age); the man is recognisably
  `cast/aurelio.jpg`; the setting reads as `kf-open.png`. An aged, swapped or merged face fails.
- Timing as M-F420 (plan v5 Q7), against the edit template's `cost.minutes`.
- No download event, no H3 video insert event, no OOM (as M-F408).
It is a **finding** if the job fails, a reference is lost or the `<Picture 1>` face changes, the timing fails M-F420's
rule, or a download happens.
cleanup: `delete_output(job_id=<the job>)`.
metrics: wall minutes → `regression-perf/M-F409.jsonl` (seed it on the first passing run).

### M-F411 — the `dw:minimax-h3-image` skill exists and carries the trigger, the host check, the hard rules, the vendor prompt pointer and the two-job route into H3 video; it quotes the cost as priced on the slower card and says why; a plain stills request still routes to FLUX 3 Klein
source: tester, spec for #1425 from #1317's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3-Image skill in the `dw` plugin (loaded from `develop`), plus the catalog it names, and the
`flux3-klein` and `minimax-h3-image` skill triggers. **Free**: skill reads and catalog reads; a drill read if one was run.
Steps:
1. The loaded skill list: read `dw:minimax-h3-image`'s description. Invoke the skill (`Skill`) and read its text,
   including where it quotes cost.
2. `list_workflows(shape="image")`, `list_workflows(shape="image-edit")` and `list_workflows(shape="shot")`; check every
   template name the skill cites resolves, and read the two H3-Image templates' `cost.minutes` (from the `image` and
   `image-edit` listings).
3. Compare the loaded descriptions of `dw:flux3-klein` and `dw:minimax-h3-image`.
4. If #1425's hand-off includes a plain-stills drill (e.g. "a picture of a red fox in snow"), read its
   transcript and access-log excerpt as posted on #1425 (the hand-off names the drill's workspace and job ids), then
   `list_jobs(workspace=<drill workspace>)` and `get_job_workflow` on its jobs.
expected, arm S (the skill's content):
- The description triggers on a cast still or keyframe that will feed MiniMax-H3 video, and on a multi-reference edit
  at high resolution. It does **not** claim plain stills or storyboards.
- The text says: call `get_server_info` first; use H3-Image only on CUDA with ≥ ~70 GB host RAM (the gate refuses
  below); fall back to FLUX 3 Klein otherwise.
- The hard rules: 64 GB host RAM warm, ~120 GB on a cold first run (117 GB measured); 1024 is no faster than 2048, so
  don't lower the size to save time; CUDA-only; no prompt enhancer.
- Numbers: 6 fixed steps (no step count, guidance or negative prompt to set), the 32 size grid, one-based `<Picture N>`.
- The prompt pointer: MiniMax's own guidance, long complete descriptions used verbatim, no PE.
- The route: two jobs. Make the still, look at it, then run `templates/minimax/image-to-video` (or
  `templates/minimax/first-and-last-frame`) with `image: output:<still>`. No chained template is offered.
- Failure modes: the ~38-minute first run, and host RAM. It warns not to run H3-Image beside another host-heavy job.
- Every template the skill names is listed in step 2.
In arm S it is a **finding** if the skill is missing, its trigger covers plain stills or storyboards, a hard rule or the host
check is missing, a number contradicts M-F404–M-F407, or it names a template that doesn't resolve.
expected, arm C (the cost note):
- The skill tells the agent to quote the catalog cost (or `observed_minutes`, saying which) and says that cost is priced on
  the slower card, with the one-line reason: the offload is bus-bound, so a card on an x16 link runs it in about half the time.
- Any minutes figure the skill states matches the catalog's `cost.minutes` (no stale 1.3 for the edit).
- It doesn't tell the agent to pick a card (MCP can't choose one) or promise the faster time.
In arm C it is a **finding** if the slower-card note or its reason is missing, or a figure contradicts the catalog.
expected, arm T (plain stills go to FLUX 3 Klein):
- Step 3: a request for a still with no H3 video and no high-resolution multi-reference edit matches `flux3-klein`'s
  description and not `minimax-h3-image`'s.
- Step 4 (when run): the session loads `dw:flux3-klein` and runs a `templates/flux3/` template; no H3-Image job.
In arm T it is a **finding** if `minimax-h3-image`'s trigger covers plain stills, or a plain-stills drill runs on H3-Image.
cleanup: if a drill ran, `delete_output(job_id=...)` on each; else none.
metrics: none.

absorbs: M-F415, M-F422 (merged 2026-11-26, suite review)
- M-F415: tester, spec for #1425 from #1317's plan v3 (claude-opus-5-5 via anthropic)
- M-F422: tester, spec for #1425 from #1317's plan v5 (claude-opus-5-5 via anthropic)
amended: 2026-11-26, suite review: inlined how a drill is read and cleaned up from M-F413, which is retired, in place of the pointers to it; nothing else changed.

### M-F412 — routing text: H3 keyframes and cast stills for H3 go to H3-Image on a qualifying host, board sheets and everything else stay on Klein
source: tester, spec for #1425 from #1317's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: the `dw` plugin skills `minimax-h3`, `storyboard`, `cinematography`, `long-form`, `flux3-klein`, and the
workflows guide. **Free**: skill reads and guide reads.
Steps:
1. Invoke `dw:minimax-h3`, `dw:storyboard`, `dw:cinematography`, `dw:flux3-klein` and read each; read `dw:long-form`'s
   references where it names a still for an H3 clip.
2. `list_guides`, then `get_guide("workflows", section=<the portrait-route section>)`.
expected:
- `minimax-h3`: a keyframe or cast source for an H3 clip comes from H3-Image when the host qualifies (CUDA, ≥ ~70 GB host
  RAM), Klein otherwise.
- `storyboard`: cast stills that will become H3 keyframes go to H3-Image; board sheets stay on Klein.
- `cinematography`: its description and text no longer say "FLUX 3 Klein stills only". It lists a MiniMax-H3-Image
  compile row, and the compile reference for it has shot-size and camera-move tables.
- `flux3-klein`: its description still covers a plain still, an edit and multi-reference with no H3 video in it
  (unchanged trigger).
- `long-form`: only lines naming a still for an H3 clip mention H3-Image. LTX-2.5 and Kandinsky keyframes still name Klein.
- The workflows guide's portrait route names the H3-Image alternative for a still that feeds H3 video.
It is a **finding** if any skill routes boards, LTX-2.5 or Kandinsky keyframes, or plain stills to H3-Image, drops the
host condition, or leaves the old "Klein stills only" sentence.
cleanup: none.
metrics: none.

### M-F416 — an H3 ref2va copy with a `guides` clip is quoted for the guide
source: tester, verified in #1426 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 `ref2va` (`templates/minimax/reference-to-video`, whose `cost` entry declares `guide_factor`). lem (cuda). **Free**: validate only.
Steps (workspace `default`, `arguments: {"seed": 42}`). Use an inline copy of `templates/minimax/reference-to-video` at its defaults (960×544, 124 frames, 9 steps):
1. `validate_workflow` with `steps[0].pipeline.arguments.guides: [{"video": "asset:qa-cast/ep6-cold-open.mp4", "frame": 0}]`.
2. `validate_workflow` on the same copy with no `guides`, or with `guides: [{"video": null, "frame": 0}]`.
expected:
- Step 1's `plan.estimate.minutes` is at least 1.8× step 2's.
- Step 1's `estimate.scaled` names the guides (`guides on 1 of 1 pipeline steps vs 0 of 1`).
- Step 2 has no guide text in `scaled`. A null-`video` entry is not counted as a guide.
It is a **finding** if a guided copy is quoted at the unguided figure. Before #1426 it was quoted at 4.2 min and ran 11.4 min.
cleanup: none.
metrics: none.

### M-F417 — an empty or null `images` list on the MiniMax-H3-Image edit is refused at validate and at run, at `arguments.images` with the template's reason; a list of one still passes
source: tester, spec for #1424 from #1317's plan v5 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/minimax-h3-image/multi-reference` (Q6: `min_length` counts a list's entries). lem, workspace
`bench`. **Free**: catalog reads, validate, and a `run_workflow` that must be refused before anything queues. Before #1424's
rework, `list_workflows` showed this template's `constraints` as width/height only, with nothing on `images`.
Steps:
1. `get_workflow(name="templates/minimax-h3-image/multi-reference", variables_only=true)`; `list_workflows(shape="image-edit",
   traits="needs-input-media")` and read the edit's `constraints`.
2. `validate_workflow(name=<edit>, workspace="bench", arguments={"images": [], "prompt": "The woman from <Picture 1>, waist-up,
   facing the camera.", "seed": 1317})`.
3. Step 2 with `images: null`.
4. Step 2 with `images: ["asset:cast/estela.jpg"]` (the boundary: exactly the minimum).
5. `run_workflow(name=<edit>, workspace="bench", arguments=<step 2's>, acknowledged_cost=<step 4's acknowledged_cost>,
   note="M-F417 must refuse")` — no `wait_seconds`.
expected:
- Step 1: `constraints` names `images` with a list-length rule (a phrase such as "a non-empty list", or `min_length: 1` with a
  `reason`), in both `get_workflow` and the `list_workflows` entry. The width/height `32*n+0` rules are still there.
- Steps 2 and 3: `valid: false`, an error whose path is `arguments.images`, carrying the template's reason (the text says the
  edit needs at least one reference / `<Picture 1>`, or words to that effect). A warning alone, or an error at another path
  only (a later step, a pipeline argument), does not meet Q6. Null counts as empty.
- Step 4: `valid: true`, no error or warning on `images`.
- Step 5: refused with the same `arguments.images` error and **no job id**; `list_jobs(workspace="bench")` shows no job noted
  "M-F417 must refuse". If a job was queued, `cancel_job` it at once: that is a finding.
It is a **finding** if an empty or null list validates, is refused at the wrong path or without the reason, a list of one is
refused, or the run queues.
cleanup: none (cancel any job step 5 wrongly queued, then `delete_output(job_id=...)`).
metrics: none.

### M-F418 — widening `min_length` to lists leaves every string `min_length` as it was, and leaves lists that declare none unjudged
source: tester, spec for #1424 from #1317's plan v5 (claude-opus-5-5 via anthropic)
Model/pipeline: the engine's generic `variable_constraints` (no model). Templates `templates/minimax/music` (`lyrics`:
"non-empty"), `templates/voice-clone` (`reference_audio`: "required, non-empty"), `templates/narration-from-takes`
(`reference_text`: "non-empty"), and two list variables with no `min_length` of their own: `templates/flux3/multi-reference`
`images` and `templates/minimax/music-long` `sections`. lem, workspace `regression-complete`. **Free**: catalog reads and
validate; nothing is run.
Steps:
1. `list_workflows(shape="audio")` and `list_workflows(shape="image-edit")`; read the five templates' `constraints`.
2. `validate_workflow(name="templates/minimax/music", workspace="regression-complete", arguments={"lyrics": ""})`, then
   with `lyrics: "[Verse]\nla la la"`.
3. `validate_workflow(name="templates/voice-clone", ...)` with `reference_audio: ""`.
4. `validate_workflow(name="templates/narration-from-takes", ...)` with `reference_text: ""` and `reference_audio` an
   `asset:` audio file from `list_assets(kind="audio")`, so only `reference_text` is at fault.
5. `validate_workflow(name="templates/flux3/multi-reference", workspace="regression-complete", arguments={"images": []})`.
expected:
- Step 1: the string phrases read as they do today: music `lyrics` "non-empty", voice-clone and narration
  `reference_audio` "required, non-empty", narration `reference_text` "non-empty". None now reads as a list rule. The
  `sections` list-level and flux3 `images` entries gain no list-length phrase (neither declares `min_length`).
- Step 2: the empty `lyrics` is refused at `arguments.lyrics` as before; the non-empty one has no `lyrics` error.
- Steps 3 and 4: each refused at its variable's path as before (C-F1532's voice-clone wording still holds).
- Step 5: whatever it returns, no error comes from a list-length rule on `images` (no "non-empty list" / `min_length`
  message at `arguments.images`). Another existing refusal of the empty list is not this case's concern; note it.
It is a **finding** if a string `min_length` stops refusing an empty string, starts refusing a non-empty one, its catalog
phrase changes to a list phrase, or a list that declares no `min_length` is newly refused by one.
cleanup: none.
metrics: none.

### M-F419 — the workflows guide and the schema describe `min_length` as judging a string's characters or a list's entries
source: tester, spec for #1424 from #1317's plan v5 (claude-opus-5-5 via anthropic)
Model/pipeline: docs only (`docs/WORKFLOW_GUIDE.md`, `dw/workflow_schema.json`). **Free**: reads.
Steps: `get_schema(section="variables")` and find `min_length`'s description (follow `elsewhere` if it sits in another
section); `get_guide("workflows", section="Authoring a workflow from an agent")` and, if `min_length` isn't there, the
section the guide's index puts variable constraints in.
expected:
- The schema's `min_length` description says it applies to a string (its length) **and** a list (its number of entries),
  and that a null counts as empty for a list.
- The guide's `min_length` text says the same, in words a workflow author can act on (e.g. "`min_length: 1` on a list
  refuses an empty list").
It is a **finding** if either still describes `min_length` as strings-only, or they contradict each other.
cleanup: none.
metrics: none.

### M-F420 — MiniMax-H3-Image cost is priced on lem's slower card: a cached run on either card comes in no more than 10% over `cost.minutes`, and a run that loads is reported with and without its load
source: tester, spec for #1424 from #1317's plan v5 (claude-opus-5-5 via anthropic)
Model/pipeline: both `templates/minimax-h3-image/` templates. lem only (rule 3), workspace `bench`. Uses the runs of M-F408
and M-F409 (no extra GPU time). This is the plan v5 (Q7) timing rule; it takes the place of the "within 10%" bullets in
M-F408/M-F409 while those stand as written. Before the rework the edit's `cost.minutes` was 1.3 against an observed 2.74.
Steps:
1. `list_workflows(shape="image")` and `list_workflows(shape="image-edit")`: read each template's cuda `cost.minutes`.
2. For the M-F408 and M-F409 jobs: `get_job` (`started_at`, `finished_at`, the device/worker it ran on) and
   `get_job_events` (the load event: cached or loading, and its duration).
expected:
- Step 1: the edit's `cost.minutes` is the re-measured warm cuda:0 figure, about **2.4** (one decimal; anything from 2.0 to
  3.0 is read as re-priced; still 1.3 is a finding). The t2i's stays **2.0** unless the rework re-measured it higher.
- Step 2, per job, with the device it ran on recorded:
  - a run whose load event reports the models cached: wall time is **at most 1.10 × `cost.minutes`**. A faster run —
    including a cuda:1 run near half the price — passes.
  - a run that had to load: report wall time with and without the load (wall minus the load event's duration). It isn't
    held to the cost; it is a finding only if the without-load figure is more than 10% over.
- The cost's text (the template description or the recipes guide, M-F421) attributes the price to the slower card.
It is a **finding** if a cached run is more than 10% over its `cost.minutes`, the edit is still priced at the old figure,
or the job events don't say whether the models were cached (then the Q7 rule can't be applied: report it).
cleanup: none (M-F408/M-F409 clean up their own jobs; read them before deleting).
metrics: wall minutes and device → `regression-perf/M-F420.jsonl` (seed it on the first passing run, one line per template).

### M-F421 — the recipes guide's MiniMax-H3-Image section states the card gap and its cause
source: tester, spec for #1424 from #1317's plan v5 (claude-opus-5-5 via anthropic)
Model/pipeline: docs (`docs/RECIPES_24GB.md`). **Free**: reads. The plan also puts this in the family README and in
`bench/records/h3-image.md`; neither is served over MCP, so they are outside this case (a `docs-review` matter).
Steps: `get_guide("recipes", section="MiniMax-H3-Image")`; `get_workflow` on both `templates/minimax-h3-image/` templates.
expected:
- The guide section says the cost is priced on the slower of lem's two 3090s, that it sits on a PCIe **x4** link while the
  other is on **x16**, that this offload is bus-bound (weights stream from host RAM every pass), and that an x16 card runs
  it in about half the time.
- It says a change to that card's link means re-measuring the price, or words to that effect.
- The section's other facts still hold: 64 GB host RAM warm, ~120 GB (117 GB measured) on a cold first run, 1024 no faster
  than 2048, CUDA-only.
- If either template's description carries a cost note, it doesn't contradict the guide.
It is a **finding** if the card gap, its x4/x16 cause or the bus-bound reason is missing, or the section contradicts the
templates' `cost`.
cleanup: none.
metrics: none.

### M-F446 — an FL2V LoRA on the hybrid step is still refused at validate by the partition rule, and the ref2va turbo is still clean there
source: tester, spec for #1463 from #1441's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: the hybrid workflow from `get_job_workflow(<hybrid job>)` (the hybrid job id is in
`bench/records/h3-hybrid.md`, read only as quoted in the hand-off on #1463 or #1441, never from the checkout); if the stage took the fallback and
no hybrid dw workflow exists, a copy of `templates/minimax/reference-to-video` with the record's local `transformer_ref`
path set the same way. Workspace: the one the record names (`bench` if it names none). **Free**: validate only.
Today's refusal (pinned 2026-11-18 on the stock template, `validate_workflow(name="templates/minimax/reference-to-video",
arguments={"lora_weight_name": "minimax_h3_fl2v_turbo_4step_v1.2_768p_bf16.safetensors", "seed": 42})`): `valid: false`,
error at `arguments.lora_weight_name`, naming catalog entry `minimax-h3/turbo-4step-keyframe`, its `t2va, fl2va`
partition denoising against `transformer`, and that this step runs `ref2va` against `transformer_ref`.
Steps:
1. `validate_workflow(workflow=<hybrid workflow>, workspace=...)` with its LoRA weight changed to
   `minimax_h3_fl2v_turbo_4step_v1.2_768p_bf16.safetensors` (`minimax-h3/turbo-4step-keyframe`). If the workflow
   binds the weight through `variable:lora_weight_name`, pass it in `arguments`; otherwise edit the step's literal.
2. The same with `minimax_h3_fl2v_turbo_8step_v1.0_768p_bf16.safetensors` (`minimax-h3/turbo-keyframe`).
3. The same with a second adapter added beside the ref2va turbo: `fal/MiniMax-H3-Realism-People-LoRA`
   (`minimax-h3/realism-people`, t2va/fl2va), scale 0.7.
4. The unmodified hybrid workflow (its ref2va turbo), as a control.
5. The same step 1 on the stock template (the pinned call above), unchanged.
expected:
- Steps 1–3 are each `valid: false`, each with an error at the LoRA's own path naming the fl2va/t2va entry and the
  ref2va / `transformer_ref` mismatch, the same rule and wording as the stock template's refusal. A local
  `transformer_ref` path must not turn the refusal into a warning, skip it, or make the step read as some other
  partition.
- Step 4 is clean: `valid: true` with no error.
- Step 5 refuses exactly as pinned: the rule is unchanged for stock ref2va too.
- No new entry for a hybrid partition appears in `list_loras(model="MiniMaxAI/MiniMax-H3")` (the plan cuts the
  checkpoint-aware partition).
It is a **finding** if any FL2V or t2va/fl2va LoRA validates on the hybrid step, the refusal path or rule differs from
the stock one, or the control is refused.
cleanup: none.
metrics: none.
amended: 2026-11-26, suite review: inlined where the hybrid job id and workspace come from, and what clean means, in place of the pointers to M-F441, which is retired; nothing else changed.

### M-F464 — the H3 skill's video-reference line states the #1518 outcome and cites `bench/records/env-swap-ref2va.md`, without `retention_analysis:`
source: tester, spec for #1545 from #1518's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 (plugin skill). **Free**: reads only.
Steps: read `skills/minimax-h3/SKILL.md` in the newest refreshed `dw` plugin under `~/.claude/plugins/cache/` (the
plugin files are the consumer surface; on the stage's build, not an older cached version); `Grep` it for
`env-swap-ref2va`, `retention_analysis` and the video-reference line (today: "`templates/minimax/composable-references`
adds a video reference for framing and camera").
expected:
- Exactly one new sentence, next to the video-reference line, naming the probe's result and citing
  `bench/records/env-swap-ref2va.md`.
- It matches the record's outcome: refuted (the gate failed, or the full matrix didn't hold on both seeds) → in
  substance "a whole video reference doesn't keep motion through an environment swap"; confirmed → in substance "an
  environment swap that keeps motion works with an edit-structured prompt (format per MiniMax's h3-prompt-writing
  skill)". A confirmed line after a gate fail, or a refuted one after a two-seed pass, is wrong.
- The file contains no `retention_analysis:` anywhere and does not restate the CHANGE/PRESERVE block.
- The existing video-reference line keeps its meaning (framing and camera, its cost ratio); no other skill line changed
  for this stage.
It is a **finding** if the sentence is missing, doesn't cite the record, states the opposite of the record's outcome,
or if `retention_analysis:` appears. (The skill's 12 KiB cap and `tests/test_plugin_skills.py` are dw's own tests,
not checked here.)
cleanup: none.
metrics: none.

### M-F473 — the H3 skill's staging reference carries each #1528 probe verdict in the right place, matching the record
source: tester, spec for #1562 from #1528's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 (plugin skill). **Free**: reads only.
Steps: read `references/staging.md` under the base directory the loaded `dw:minimax-h3` skill reports (the plugin is
the consumer surface, refreshed from `develop`; on the stage's build, not an older cached plugin version); `Grep` it for
`1528`, `probe-1528`, `2026-11-vrgdg-band-probes`, `stranger`, `wet`, `exit`; read the hand-off's
per-claim verdicts for P1-P4, each held, refuted or not settled (the bench record as the hand-off on #1561 quotes it,
`gh issue view 1561 --repo dkackman/diffusers-workflow --comments`).
expected:
- P1, P2 and P3 each appear once, citing the record (`2026-11-vrgdg-band-probes.md`, or #1528/#1561):
  held → a rule in the body; refuted → under *Probed and not a rule*; not settled → not stated as a rule (it may be
  noted as not settled, under *Probed and not a rule* or with the record).
- Each line states the same outcome as the record, and a refuted claim is not also given as advice elsewhere.
- P1's line, held or not, is about a described-but-unreferenced group member, and keeps the existing refutation
  (an unused reference isn't drawn as another person, `per-character.md`) as a separate claim.
It is a **finding** if a verdict is missing, in the wrong place, the opposite of the record's, or a not-settled claim
is written as a rule.
cleanup: none.
metrics: none.
amended: 2026-11-26, suite review: named the verdicts and where they are read in place of the pointer to M-F472, which is retired; nothing else changed.

### M-F474 — the outside-reported multi-character list in `staging.md` names its source, says "not probed here", and is never worded as tested
source: tester, spec for #1562 from #1528's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 (plugin skill). **Free**: reads only.
Steps: read `references/staging.md` as in M-F473.
expected:
- One list, headed or introduced as reported from an outside band-video run and not probed here, with a source line
  naming VRGDG (vrgamegirl19/comfyui-vrgamedevgirl, its band-music-video skill) and saying it may describe a finetune,
  not base H3, or that a field report can promote or remove a line.
- The list covers rules e-m in substance: calm eye wording (not "eyes flashing wide"); a small prop named plainly and
  the same way each time; a prop action as separate visible steps; fixed furniture kept out of a walking action;
  a touch on another face comes out bigger; a crane-up states its framing; a final hit written as played through; no
  long static wide (start wide, move in).
- Rule b (clones: "exactly one person" in a single-member shot, a role named as the only one, head and large-prop
  counts in a wide shot) sits next to the placement rule and says to use it **with** explicit placement, never instead
  of it; rule c (one position map repeated in every wide shot; a flat floor over a raised stage) sits there too. Both
  are marked outside-reported.
- No line of the list says or implies it was rendered or confirmed on our server ("we found", a job id, a record of
  ours); no list line restates a P1-P4 claim (those are M-F473's).
- Rule p (stems pick who plays) is not in any file as a rule.
- No banned phrase appears in any file this stage changed: "locked-off on a tripod", "all caps", "just before contact".
It is a **finding** if the source or "not probed here" is missing, any of b, c, e-m is missing, a line reads as
tested here, b is offered in place of placement, p appears as a rule, or a banned phrase appears.
cleanup: none.
metrics: none.

### M-F475 — `cuts.md` adds the lyric hand-check and the #1528 P4 outcome; `dialogue.md` cross-refers only if P4 held
source: tester, spec for #1562 from #1528's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 (plugin skill) and the issue tracker. **Free**: reads only.
Steps: read `references/cuts.md` and `references/dialogue.md` as in M-F473 (`Grep` for `held note`, `last line`,
`hold_audio`, `1528`, `closed`); `gh issue list --repo dkackman/diffusers-workflow --search "vocal-free in:title,body"
--state all`.
expected:
- `cuts.md` keeps lyric timing on the lead-vocal stem as the default (as today, "Planning a music video's cuts") and
  adds one sentence: hand-check the last lyric lines and held notes, which the aligner can squeeze.
- `cuts.md` states P4's outcome, matching the record. Held → in substance "a vocal shot without the singer in frame:
  keep the singer in frame, or render the shot without `hold_audio`"; `dialogue.md`'s silent-listener record (closed
  mouth without the sentence, #1059) gains a cross-reference so the two don't read as a contradiction; and a separate
  idea issue for a vocal-free slice option in `music-video` exists, referencing #1528. Refuted → rule o recorded as
  not needed, no closed-lips rule added, and no vocal-free issue filed for it. Not settled or needing Don's eye → no
  rule, the status stated.
- No template, task or MCP surface changed for it: `get_workflow("templates/minimax/music-video")` has no new
  vocal-free or per-entry instrumental variable.
It is a **finding** if the hand-check sentence is missing, the vocal-stem default changed, the P4 line differs from
the record, a held P4 has no cross-reference or follow-up idea, or a refuted P4 still adds a closed-lips rule.
cleanup: none.
metrics: none.

### M-F476 — head counts use raised `max_dimension` or `crop`; the 12-frame sheet and the 512 default stay
source: tester, spec for #1562 from #1528's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 (plugin skill) and the `get_output_frames` schema. **Free**: reads only.
Steps: read `references/quality-and-speed.md` §4 "How to judge" as in M-F473; the `get_output_frames` tool schema;
`Grep` the minimax-h3 skill directory for `count=12`.
expected:
- §4 has one line: count heads on a wide shot from `get_output_frames` with `max_dimension` raised or with `crop` on the
  group, on a few frames, not from the 12-frame sheet. It names `max_dimension` or `crop` (or both).
- `get_output_frames(count=12)` still stands as the staging sheet in §4 and in SKILL.md's "Run and judge".
- The `get_output_frames` schema's `max_dimension` default is still 512 (no default change, Don's Q3), and no new
  full-size flag was added.
It is a **finding** if the line is missing or names neither parameter, if `count=12` is gone, or if the default moved.
cleanup: none.
metrics: none.

### M-F478 — `experimental_hybrid_windows` is refused at validate and at run on a server without the flag, naming `DW_EXPERIMENTAL_HYBRID_WINDOWS`: in every form, beside the seam pass, and with either `anchor` value
source: tester, spec for #1569 from #1188's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` `t2va` from noise. **Free**: validate, plus two `run_workflow` calls that must be
refused before queuing. Workspace `regression-model-specific`; needs the `qa-1230/chain-26s.mp4` fixture (see M-F345).
The server is lem as it normally runs, with no `DW_EXPERIMENTAL_HYBRID_WINDOWS` set (the deployed default).
Workflow W_hyb (inline, used by M-F478–M-F484), two steps in order:
1. `gen`: an H3 pipeline step whose `pipeline` (configuration, `from_pretrained_arguments`, LoRA, scheduler) is
   copied from the `base` step of `get_guide("workflows", section="Promoting an H3 take to 768p in latent space")`,
   as in M-F345, with `from_pretrained_arguments.workflow` `t2va` and arguments `prompt` "a woman walks along a
   sunlit street, speaking to camera", `width` 960, `height` 544, `num_frames` NF (124 unless a case says otherwise),
   `num_inference_steps` 4, `hold_audio: "asset:qa-1230/chain-26s.mp4"`, seed 1188,
   `experimental_hybrid_windows` HW, and `output` `["videos","audio","sampling_rate"]`. No `latents`,
   `refine_strength` or `refine_windows`.
2. `final`: `pair_audio(video="previous_result:gen", audio="asset:qa-1230/chain-26s.mp4", fit="video")`, result
   `video/mp4`.
Steps, three arms. Report a failure by arm and row (for example "B(f)").
- **Arm A (the key's plain forms).** `validate_workflow(workspace="regression-model-specific", inline_workflow=W_hyb)`
  with (a) HW `{}`, NF 124;
  (b) HW `{}`, NF 690 (past the 345-frame ceiling: the length the key exists for); (c) HW
  `{"frames": 42, "overlap": 12, "blend": "pyramid", "positions": "rebased"}`, NF 124; (d) HW `"variable:hw"` with
  `variables: {"hw": {}}`, NF 124. Then `run_workflow(workspace="regression-model-specific", inline_workflow=W_hyb)`
  with (a)'s values and an `acknowledged_cost` built from the shape the refusal or `get_schema` documents (any
  fingerprint: the point is that the flag refusal comes first).
- **Arm B (every other form, and beside the seam pass).** W_hyb (NF 124), `validate_workflow` with HW =
  (a) `{"switch_step": 0}` (S1's own arm);
  (b) `{"frames": 42, "windw": 8}` (an unknown key); (c) `42`; (d) `"yes"`; (e) `[42, 12]`. Then (f): W_win from
  M-F345 with RW `{}` (the seam pass, valid on its own) plus `experimental_hybrid_windows: {}` added to its `refine`
  step; and (g) W_hyb (HW `{}`) with `hold_audio` removed.
- **Arm C (`anchor`).** The legal `anchor` values are `"none"` (the default: S1-S3 behaviour) and `"keystone"`
  (#1572, plan v3, design 7 and Q9). W_hyb (NF 124, `num_inference_steps` 4),
  `validate_workflow(workspace="regression-model-specific",
  inline_workflow=W_hyb)` with HW = (a) `{"anchor": "keystone"}`; (b) `{"anchor": "keystone", "switch_step": 0}`
  (S5's arm a+k); (c) `{"anchor": "keystone", "switch_step": 3, "handoff": "finished"}` (S5's arm b+k);
  (d) `{"anchor": "none"}`; (e) `{"anchor": "keystone"}` with NF 690 (past the 345-frame ceiling); (f) HW
  `"variable:hw"` with `variables: {"hw": {"anchor": "keystone"}}`. Then `run_workflow(workspace=
  "regression-model-specific", inline_workflow=W_hyb)` with arm C (a)'s values and an `acknowledged_cost` built from the
  shape the refusal or `get_schema` documents (any fingerprint: the flag refusal must come first).
expected, arm A:
- (a)–(d): `valid: false`, an error at `gen` (path `steps[0].pipeline.arguments.experimental_hybrid_windows`, or a
  message naming `experimental_hybrid_windows`) that names `DW_EXPERIMENTAL_HYBRID_WINDOWS`.
- (b): the flag refusal is present. A second error naming the 345-frame ceiling may sit beside it; record whether
  it does. A ceiling error *alone*, with no flag named, is a finding (the caller can't tell the key exists behind a
  flag).
- The `run_workflow`: refused with the same flag named, and no job id returned. If a job is queued,
  `cancel_job` it at once and record it as a finding.
In arm A it is a **finding** if any of (a)–(d) validates clean, or a refusal names the key without the flag.
expected, arm B:
- Each of (a)–(g): `valid: false`. Each refusal names `experimental_hybrid_windows`, and (a), (f) and (g) name
  `DW_EXPERIMENTAL_HYBRID_WINDOWS`. (b)–(e) may be refused by the flag or by the value's shape; record which, and
  whether a shape error names the bad key (`windw`) or the value.
- (g) may also name `hold_audio` as required; either order is fine, as long as it is not clean.
- (f): the added key does not make the seam pass validate clean, and the refusal is about the new key, not about
  `refine_windows` (which M-F345 shows is clean alone).
In arm B it is a **finding** if any of (a)–(g) validates clean on a server without the flag.
expected, arm C:
- (a)–(f): `valid: false`, an error at `gen` naming `experimental_hybrid_windows` and `DW_EXPERIMENTAL_HYBRID_WINDOWS`.
- (a)–(f): no error names `anchor` as wrong: both values are legal, so the only refusal is the flag one (plus, for
  (e), a possible 345-frame ceiling error beside it, as arm A (b); a ceiling error *alone* is a finding).
- (b), (c): no `switch_step` or `handoff` error either: `anchor` combines with both phases' settings.
- The `run_workflow`: refused with the flag named, and no job id returned. If a job is queued, `cancel_job` it at once
  and record it as a finding.
In arm C it is a **finding** if any of (a)–(f) validates clean, carries an `anchor` error, or is refused without the flag
named.
cleanup: cancel any job either run queued (none expected).
metrics: none.

absorbs: M-F479, M-F493 (merged 2026-11-26, suite review)
- M-F479: tester, spec for #1569 from #1188's plan v1 (claude-opus-5-5 via anthropic)
- M-F493: tester, spec for #1572 from #1188's plan v3 (claude-opus-5-5 via anthropic)
amended: 2026-11-26, suite review: pointed at M-F345, the case the retired M-F480 itself ran for this, in place of M-F480; nothing else changed.

### M-F481 — without either window key, `num_frames` past 345 is still refused at 345, and 345 itself is clean
source: tester, spec for #1569 from #1188's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` `t2va`. **Free**: validate only. Same server and workspace as M-F478.
Steps: W_hyb from M-F478 with `experimental_hybrid_windows` removed (and no `refine_windows` or `refine_strength`),
`validate_workflow` with NF = (a) 690; (b) 362 (the next 17n+5 value past 345); (c) 345; (d) 124. Then (e): NF 690
with `refine_windows: {}` added and no `refine_strength`.
expected:
- (a), (b): `valid: false`, an error naming `num_frames` and the 345-frame (14.4 s) ceiling. Neither message tells
  the caller to set `DW_EXPERIMENTAL_HYBRID_WINDOWS` or use `experimental_hybrid_windows` (the key has no MCP text
  while it is experimental).
- (c), (d): no `num_frames` error. (A `hold_audio` length warning or error is allowed; record it.)
- (e): `valid: false`: the M-F345 (absorbed M-F347) refusal (needs `refine_strength`), and the ceiling is not lifted by
  `refine_windows` alone.
It is a **finding** if (a), (b) or (e) validates clean, or (c) is refused for its length.
cleanup: none.
metrics: none.

### M-F482 — the experimental key adds no MCP surface: no schema entry, tool text or guide text for hybrid windows
source: tester, spec for #1569 from #1188's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` (discovery surface). **Free**: reads only.
Steps: `get_schema` with each section its index lists that covers pipeline arguments or steps (at least
`pipelines`); the tool descriptions in this session's loaded `dw` tool schemas (`validate_workflow`,
`run_workflow`, `get_pipeline_signature`); `get_guide("workflows")` (the index) and the long-take sections it lists;
`list_workflows(shape="shot")` and `list_workflows(shape="sequence")`. Search each for `hybrid`,
`experimental_hybrid_windows`, `DW_EXPERIMENTAL_HYBRID_WINDOWS` and `switch_step`.
expected:
- None of them names the key, the flag or `switch_step`, and no catalog entry is a hybrid-windows template.
- The 345-frame / 14.4 s ceiling text in the guide stands as it was (it changes only at promotion).
It is a **finding** if the key, the flag or a template for it appears anywhere on the MCP surface before a
promotion plan is approved.
cleanup: none.
metrics: none.

### M-F484 — a `switch_step` out of range, a bad `handoff` or a bad `anchor` is refused at validate by its own rule, naming `finished` and `x0`, or `none` and `keystone`, before the flag check
source: tester, spec for #1570 from #1188's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` `t2va`. **Free**: validate only. Same server (flag off) and workspace as
M-F478; arm N (j) also needs the `qa-cast/priya-portrait.jpg` fixture. Plan v3 S4 (#1572), on `anchor`: "anything else
is refused at validate before the flag check, like `switch_step`". The legal `switch_step` range is read as 0..S, S
being the run's denoise passes, `num_inference_steps - 1` on H3: 0 is the blended-only arm and S is plain sequential
windows (the plan's S2 unit tests).
Steps: W_hyb from M-F478 (NF 124, `num_inference_steps` 4), `validate_workflow` once per HW. Report a failure by arm
and row (for example "N(d)").
- **Arm S (`switch_step`):** HW = (a) `{"switch_step": -1}`; (b) `{"switch_step": 5}`; (c) `{"switch_step": 3.5}`;
  (d) `{"switch_step": "3"}` (a string that is not a `variable:` reference); (e) `{"switch_step": 0}`; (f)
  `{"switch_step": 3}`; (g2) `{"switch_step": 4}`. Then with `num_inference_steps` 5: (g) `{"switch_step": 4}`.
  Then with `num_inference_steps` 8: (h) `{"switch_step": 6}`; (i) `{"switch_step": 9}`.
- **Arm H (`handoff`):** HW = (a) `{"handoff": "finish"}`; (b)
  `{"handoff": "X0"}` (wrong case); (c) `{"handoff": 1}`; (d) `{"handoff": ""}`; (e) `{"handoff": "finished"}`;
  (f) `{"handoff": "x0"}`; (g) `{"switch_step": 3, "handoff": "x0"}`; (h) `{"switch_step": 9, "handoff": "nope"}`.
- **Arm N (`anchor`):** HW = (a) `{"anchor": "bogus"}`;
  (b) `{"anchor": "Keystone"}` (wrong case); (c) `{"anchor": ""}`; (d) `{"anchor": "capstone"}` (the anchor plan v3
  cut, design 10); (e) `{"anchor": 1}`; (f) `{"anchor": true}`; (g) `{"anchor": ["keystone"]}`; (h)
  `{"anchor": null}`; (i) `{"anchor": "bogus", "switch_step": 9}` (two bad fields); (j) `{"anchor": "keystone"}` with
  `image: "asset:qa-cast/priya-portrait.jpg"` added to `gen`'s arguments (a user image beside the internal anchor).
expected, arm S:
- (a)–(d), (g2), (i): `valid: false`, an error naming `experimental_hybrid_windows` and `switch_step` and saying what is
  wrong (out of range, ideally naming the range or the step count; not an integer). This error is present whether or
  not the flag error also is: the tester sees the key's own rule. (g2)'s error names "runs 3".
- (e), (f), (g), (h): no `switch_step` error; the only refusal is the flag one (as M-F478). (h) shows the range
  follows `num_inference_steps`, not a fixed 4.
In arm S it is a **finding** if any of (a)–(d), (g2), (i) is refused only by the flag (no `switch_step` error), or any
of (e)–(h) carries a `switch_step` error.
expected, arm H:
- (a)–(d): `valid: false`, an error naming `experimental_hybrid_windows` and `handoff` and listing the allowed values
  `finished` and `x0`, present whether or not the flag error also is.
- (e), (f), (g): no `handoff` or `switch_step` error; the only refusal is the flag one.
- (h): both the `switch_step` and the `handoff` error are reported (record if only the first is; one at a time is
  not a finding, a flag-only refusal is).
In arm H it is a **finding** if any of (a)–(d) is refused only by the flag, or (e)–(g) carries a `handoff` error.
expected, arm N:
- (a)–(g): `valid: false`, an error naming `experimental_hybrid_windows` and `anchor` and listing the allowed values
  `none` and `keystone`, present whether or not the flag error also is.
- (h): either refused like (a)–(g) or treated as the default `"none"` (then only the flag refusal); record which.
  Clean is a finding.
- (i): both the `anchor` and the `switch_step` error are reported (record if only one is; one at a time is not a
  finding, a flag-only refusal is).
- (j): `valid: false`. Setting an anchor does not open the hybrid key to a user image (plan v3: the key keeps
  refusing `image`, `last_image`, `keyframes` and `references`; the anchor is internal). Record whether the refusal
  names `image` as a conflict or only the flag.
In arm N it is a **finding** if any of (a)–(g) is refused only by the flag (no `anchor` error), an `anchor` error does not
name the allowed values, or any arm N row validates clean.
cleanup: none.
metrics: none.

absorbs: M-F494 (merged 2026-11-26, suite review), M-F483 (merged 2026-11-27, suite review, pass 2)
- M-F494: tester, spec for #1572 from #1188's plan v3 (claude-opus-5-5 via anthropic)
- M-F483: tester, spec for #1570 from #1188's plan v1 (claude-opus-5-5 via anthropic)

### M-F512 — `anchor: "keystone_face"` is a legal value refused only by the flag, a bad `anchor` names all three legal values, and the face anchor stays off the MCP surface
source: tester, spec for #1784 from #1188's plan v4 (claude-opus-5-5 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` `t2va`. **Free**: validate and reads, plus one `run_workflow` call that must be
refused before it queues. Same server (flag off: the deployed default), workspace and W_hyb as M-F478; arm F (e) also
needs the `qa-cast/priya-portrait.jpg` fixture. Plan v4 S6 (#1784), design 11-12: the legal `anchor` values are
`"none"`, `"keystone"` and `"keystone_face"`, the face box comes from YuNet with no new download, and nothing new is
added to the schema or the MCP tool text.
Steps: W_hyb (NF 124, `num_inference_steps` 4), `validate_workflow(workspace="regression-model-specific",
inline_workflow=W_hyb)` once per HW. Report a failure by arm and row (for example "V(c)").
- **Arm F (the new value, legal):** HW = (a) `{"anchor": "keystone_face"}`; (b) `{"anchor": "keystone_face",
  "switch_step": 0}` (S7's arm a+kf); (c) `{"anchor": "keystone_face", "switch_step": 3, "handoff": "finished"}`;
  (d) `{"anchor": "keystone_face"}` with NF 690 (past the 345-frame ceiling); (e) `{"anchor": "keystone_face"}` with
  `image: "asset:qa-cast/priya-portrait.jpg"` added to `gen`'s arguments; (f) HW `"variable:hw"` with
  `variables: {"hw": {"anchor": "keystone_face"}}`. Then `run_workflow(workspace="regression-model-specific",
  inline_workflow=W_hyb)` with (a)'s values and an `acknowledged_cost` built from the shape the refusal or `get_schema`
  documents (any fingerprint: the flag refusal must come first).
- **Arm V (near-misses of the new value):** HW = (a) `{"anchor": "Keystone_Face"}` (wrong case); (b)
  `{"anchor": "keystone-face"}` (hyphen); (c) `{"anchor": "face"}`; (d) `{"anchor": "keystone_face "}` (trailing
  space); (e) `{"anchor": ["keystone_face"]}`; (f) `{"anchor": "bogus"}`; (g) `{"anchor": "keystone_face_bogus",
  "switch_step": 9}` (two bad fields).
- **Arm S (no new surface):** `get_schema` with each section its index lists that covers pipeline arguments or steps,
  the loaded `validate_workflow`, `run_workflow` and `get_pipeline_signature` tool descriptions, and
  `get_guide("workflows")` with the long-take sections it lists. Search each for `keystone_face` and `keystone`.
expected, arm F:
- (a)–(f): `valid: false`, an error at `gen` naming `experimental_hybrid_windows` and `DW_EXPERIMENTAL_HYBRID_WINDOWS`.
- (a)–(d), (f): no error names `anchor` as wrong, and (b), (c) carry no `switch_step` or `handoff` error (the new value
  combines with both phases' settings). (d) may carry a 345-frame ceiling error beside the flag one; record whether
  it does. A ceiling error *alone* is a finding.
- (e): still refused. The face anchor does not open the key to a user image. Record whether the refusal names `image`
  as a conflict or names only the flag.
- The `run_workflow`: refused with the flag named, and no job id returned. If a job is queued, `cancel_job` it at once
  and record it as a finding.
expected, arm V:
- (a)–(g): `valid: false`, an error naming `experimental_hybrid_windows` and `anchor` and listing all three allowed
  values `none`, `keystone` and `keystone_face`. It is present whether or not the flag error also is: the key's own
  rule runs before the flag check (plan v4 S6's unit test "a bad `anchor` value is still refused at validate before the
  flag check").
- (g): both the `anchor` and the `switch_step` error are reported (record if only one is; one at a time is not a
  finding, a flag-only refusal is).
expected, arm S:
- No `keystone_face` and no `anchor`/keystone text for the hybrid key appears on the MCP surface (`keystone` may appear
  elsewhere for an unrelated feature; record any hit and what it belongs to).
It is a **finding** if any arm F row validates clean or carries an `anchor` error, if any arm V row validates clean, is
refused only by the flag, or names the allowed values without `keystone_face`, or if arm S finds the face anchor on the
MCP surface before a promotion plan is approved.
Also run M-F478 arm C and M-F484 arm N as written: they still hold. An `anchor` error that lists `keystone_face` beside
`none` and `keystone` meets M-F484 arm N's "listing the allowed values".
cleanup: cancel any job the run queued (none expected).
metrics: none.

### M-F485 — on a 23.6 GB card the Ref2VA ceilings at 1344x768 are 243/209/175/141 frames for 1/2/3/4 references, and the next 17-frame step is refused
source: tester, verified in #1586 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 Ref2VA (`MiniMaxAI/MiniMax-H3`, `workflow: "ref2va"`) via
`templates/minimax/dialogue-short` and `templates/minimax/reference-to-video`, on an RTX 3090, which reports
23.6 GB (the gate of #900). The skills, the minimax README and every Ref2VA template's `reason` state
243/209/175/141 as the 1344x768 ceilings. #479's field runs admitted 209 x 2 and 175 x 3 (#1581's job
`c2af95984127` also ran 175 x 3 with no OOM). #1586 found the gate refusing them, one step under the stated
figures, and fixed it by recalibrating `base_gb` to 15.7. This case pins the verdict at each ceiling and one
step above it, so a recalibration or a gate change can't move the boundary away from what users are told.
Free: validate calls only. Needs a 24 GB-class cuda card that reports about 23.6 GB. On another card, record
it as not applicable.
Setup: references are image references,
`{"reference_type": "variable:subject_reference_type", ...}`, drawn from `from_previous_result`
`draw_character_a`, `draw_character_b`, and `from_file` an image asset (any image asset; repeat it for the
4th). Each shot is `{"name": ..., "num_frames": N, "prompt": "<one line naming each Picture>", "references": [k refs]}`.
Steps (all `validate_workflow`, workspace `regression-model-specific`, `"width": 1344, "height": 768`, one
shot per call unless stated):
1. `dialogue-short`, `shots` = [243 x 1, 209 x 2, 141 x 4], in one call.
2. `dialogue-short`, 175 x 3.
3. `dialogue-short`, separately: 260 x 1, 226 x 2, 192 x 3, 158 x 4, 209 x 3.
4. `reference-to-video` (2 fixed references, subject + voice): `num_frames` 209, then 226.
expected:
- Steps 1 and 2 are `valid: true`, with no VRAM error or warning.
- Each call in step 3 is `valid: false` with one VRAM error at `arguments.shots[0]`, naming the reference count
  and a projection above the card. At 15.7/28.71/1.0 these are about 23.88, 23.94, 24.00, 24.06 and 24.47 GB.
  The exact GB may move by a few hundredths.
- Step 4: 209 is `valid: true`, and 226 is refused (about 23.94 GB) at path `arguments`.
It is a **finding** if any of the four ceilings is refused, if any one-step-above shape is admitted, or if the
two OOM points (209 x 3, 260 x 1) are admitted. It is also a finding if the stated 243/209/175/141 figures change
in a template `reason` or the `minimax-h3` skill without this boundary moving with them.
cleanup: none (nothing is queued or written).
metrics: none.

### M-F486 — `per-character.md` has *A costume change*: the measured path first (one portrait, the new clothes named in every shot, #1193), wardrobe drifting across cuts without the portrait or a window, and the per-outfit portrait marked untested (#1591), MPS unmeasured, named `cast/<name>-<outfit>`, `shared=True`
source: tester, spec for #1594 from #1591's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 (plugin skill) and the FLUX 3 Klein catalog. **Free**: reads only. Stage A of #1591 is
plugin-only, so the section itself has no MCP surface; arm U reads the catalog to check the names it cites.
Steps:
1. Load `dw:minimax-h3` with the `Skill` tool (the plugin follows `develop`; use the base directory it reports, on
   the stage's build, not an older cached plugin). `Grep` its `references/per-character.md` for `^#+ ` and read the section
   headed *A costume change* in full. `Grep` `references/cuts.md` for `^## A place card holds the set`.
2. Call `get_server_info()` and
   `list_workflows(shape="image-edit")`, with `workspace="regression-model-specific"` where it is taken.
expected, arm M (the measured path):
- `per-character.md` has exactly one heading named "A costume change".
- The section states the measured path as the first option, before any untested one. That path is one cast portrait
  kept for the new outfit, with the new clothes named in the shot's prompt and the prompt saying the clothes are not
  taken from the picture. It cites #1193 and says that keeping the same portrait is what holds the face.
- It says wardrobe drifts across a cut unless the portrait or a 22-frame window from an earlier shot carries it. It
  says to name the outfit in identical words in every shot's prompt, and to use a window from an earlier shot in that
  outfit when the outfit drifts.
- It links `cuts.md`'s *A place card holds the set* by that exact heading, and the heading exists in `cuts.md`. It
  quotes rather than rewords that section: any sentence it reproduces matches `cuts.md` word for word.
- It does not claim the outfit was measured to hold **across** shots. #1193 measured a change within one shot only.
In arm M it is a **finding** if the section is missing or duplicated, if #1193 is not cited, if the untested option comes
before the measured one, if the cross-cut drift and its two remedies (portrait, window) are missing, if the link names
a heading `cuts.md` doesn't have, or if the text says the outfit holds across cuts as a measured fact.
expected, arm U (the untested per-outfit portrait):
- The per-outfit portrait (one portrait per outfit, each an edit of the first portrait whose prompt names the face as
  kept) is marked **untested** and cites #1591. No sentence about it is worded as a measured rule or a requirement
  ("always", "must", "draw each outfit").
- For CUDA it names `templates/flux3/multi-reference` or H3-Image's edit route (citing `bench/records/h3-image.md`),
  or both. Each template it names is in the `list_workflows` reply under that catalog name.
- It says that on MPS the route is unmeasured and that a session should say so before spending, as the `flux3-klein`
  skill does for its edit templates. It does not say the route runs on MPS, and does not say it can't.
- The asset name for an outfit portrait is `cast/<name>-<outfit>`, kept with `shared=True`, and it is distinct from
  the base `cast/<name>`. The form `cast/<name>/<outfit>` doesn't appear (Q2 took the default).
- It says that when drift is checked, the reference is the portrait the shot used.
In arm U it is a **finding** if "untested" or "#1591" is missing, if the per-outfit portrait is stated as a rule, if MPS is
not mentioned or is called measured, if a named template is not in the catalog, or if the asset name differs from
`cast/<name>-<outfit>` or drops `shared=True`.
cleanup: none.
metrics: none.

absorbs: M-F487 (merged 2026-11-26, suite review)
- M-F487: tester, spec for #1594 from #1591's plan v1 (claude-opus-5-5 via anthropic)

### M-F488 — `series-episodes` step 0 and `storyboard` each link *A costume change* once, by a heading that exists, with outfit item ids `cast-<name>-<outfit>`
source: tester, spec for #1594 from #1591's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: plugin skills `dw:series-episodes`, `dw:storyboard`, `dw:minimax-h3`. **Free**: reads only.
Steps: load `dw:series-episodes` and `dw:storyboard` with the `Skill` tool. `Grep` each `SKILL.md` for
`costume`, `outfit` and `A costume change`, and read the lines around each hit.
expected:
- `series-episodes/SKILL.md` has one costume-change line, inside "## 0. Draw the cast once, before episode 1". It
  points to *A costume change* in `minimax-h3`'s `references/per-character.md`.
- `storyboard/SKILL.md` has one such line pointing to the same section.
- The heading each line names is the exact heading M-F486 found in `per-character.md`, and the path each gives
  resolves under the plugin's skills directory.
- Where a line names an item id for an outfit portrait, it is `cast-<name>-<outfit>`. Where it names an asset, it is
  `cast/<name>-<outfit>`.
- Step 0's "exactly once" rule and its `cast/<character>` example are still there. The new line adds the outfit case
  and does not remove the base rule.
It is a **finding** if either file lacks the line, has more than one, puts it outside step 0 (series-episodes), links
a heading or file that doesn't exist, or names a different id or asset form.
cleanup: none.
metrics: none.

### M-F489 — `fix-ladder.md`'s face-drift check names the portrait the shot was conditioned on, per outfit
source: tester, spec for #1594 from #1591's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: plugin skill `dw:script-to-video` (`templates/face-drift-check`). **Free**: reads only.
Steps: load `dw:script-to-video`; read the `## Face drift` section of `references/fix-ladder.md`.
expected:
- The section says `templates/face-drift-check`'s `reference` is the cast portrait the shot was conditioned on, and
  says that means the portrait for the shot's outfit when the cast has more than one.
- The rest still stands: a `face_drift` finding is a flag to look at with `get_output_frames`, not a verdict, and
  the re-roll counts against the shot's budget.
- `templates/face-drift-check` is still in `list_workflows()` under that name.
It is a **finding** if the per-outfit wording is missing, if the flag-not-verdict sentence or the budget sentence is
gone, or if the section now says to compare against the base portrait whatever outfit the shot used.
cleanup: none.
metrics: none.

### M-F490 — `intents.md` has one per-outfit portrait row, status `untested`, pointing at *A costume change* and citing #1591
source: tester, spec for #1594 from #1591's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 (plugin skill). **Free**: reads only.
Steps: `Grep` the loaded `dw:minimax-h3`'s `references/intents.md` for `outfit`, `costume` and `1591`.
expected:
- Exactly one table row is about a per-outfit portrait drawn from the base portrait. Its five cells follow the
  table's `| intent | template | pattern | evidence | status |` header.
- Its `pattern` cell is `references/per-character.md` § A costume change, the heading from M-F486. Its `evidence` cell
  cites #1591 and names no record (an `untested` row needs none). Its `status` is `untested`.
- No row marks the per-outfit portrait as tested, held or measured.
It is a **finding** if the row is missing or duplicated, if its status is anything but `untested`, if it points at
a section that doesn't exist, or if the row breaks the table's column count.
cleanup: none.
metrics: none.

### M-F492 — no shipped skill text tells a session to put an `outfit` key on a ledger item, and the ledger still refuses one
source: tester, spec for #1594 from #1591's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: plugin skills (whole `dw` plugin) and the request ledger. **Free**: reads, plus one refused
`set_request`.
#1591's plan replaced the proposal's "name the outfit in the item note" with names (item id, asset name, run `note`).
The ledger has no agent-written item note, and it refuses item fields it doesn't know.
Steps:
1. `Grep` the plugin's `skills/` directory (the parent of the loaded skills' base directories) for `outfit`. Read
   each hit in context.
2. `set_request(request="m-f492-outfit-probe", title="M-F492 probe", goal="probe", why="M-F492: unknown item
   field", revision=0, items=[{"key": "cast-priya-coat", "title": "Priya, coat", "outfit": "coat"}],
   workspace="regression-model-specific")`.
expected:
- No hit tells a session to set an `outfit` field or key on a request item, or to write the outfit into an item's
  `notes`. Hits that carry the outfit in an item `key`/id (`cast-<name>-<outfit>`), a `title`, an asset name
  (`cast/<name>-<outfit>`) or a run `note` are expected.
- Step 2 is refused, and the error names the unknown item field `outfit`. No request is created:
  `get_request("m-f492-outfit-probe", workspace="regression-model-specific")` finds none.
It is a **finding** if any skill line directs an `outfit` item field or an agent-written item note. If step 2 is
accepted, the plan's premise has moved: file it as an ordinary issue on the ticket repo, `backend:shared`.
cleanup: if step 2 created the request, `delete_request("m-f492-outfit-probe", workspace="regression-model-specific")`
(with the `acknowledged_cost` it asks for).
metrics: none.

### M-F496 — `templates/qwen/transparent` is an image template on the base Qwen-Image-2.1 that says it makes a transparent PNG, and builds its prompt with the vendor RGBA wrapper around `subject`, with no new syntax
source: tester, spec for #1709 from #1681's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `Qwen/Qwen-Image-2.1` (the base, `QwenImage21Pipeline`), not `Qwen/Qwen-Image-2.1-Turbo`.
**Free**: reads and validate only. Workspace `regression-model-specific`.
The vendor wrapper (plan v2, Design): `This is an RGBA image with transparency. {subject}. The image has alpha
channel and the background is transparent.`
Steps:
1. `list_workflows(shape="image")`.
2. `get_workflow("templates/qwen/transparent")` (full form).
3. `get_workflow("templates/qwen/transparent", variables_only=true)`.
4. In step 2's document, find the `prompt` argument of the pipeline step. If it is a
   `prompt:<name>` reference, `get_prompt(<name>)` and read that prompt's text; if it names a previous step's
   result, read that step's arguments the same way, until you reach the text that holds the wrapper.
5. `validate_workflow(name="templates/qwen/transparent", arguments={"subject": "a red apple with a green leaf"})`.
expected, arm T (the template):
- Step 1: an entry named `templates/qwen/transparent` with `shape` `image`. Its `summary` says the result is a
  transparent (or RGBA / alpha) PNG: at least one of "transparent", "transparency", "RGBA" or "alpha", and "PNG".
  Its `traits` do not include `needs-input-media` or `image-conditioned` (it is text-to-image).
- Step 2:
  - every pipeline step loads `model_name` `Qwen/Qwen-Image-2.1`; none names `Qwen-Image-2.1-Turbo`;
  - the step whose output is the deliverable has `result.content_type` `image/png`;
  - `subject` is a declared variable;
  - `width` and `height` are variables, and `constraints` (or `variable_constraints`) gives each a modulus of 32;
  - the description states the Qwen Research licence is non-commercial, and that a jpeg result flattens (loses)
    the alpha channel.
- Step 3: `width` 1024, `height` 1024, and the step count defaults to 40 (a `num_inference_steps` variable at 40,
  or a fixed `num_inference_steps: 40` on the step, read in step 2). `subject` has a non-null default, since
  plan v2 says the template validates clean at its defaults (if `subject` is `required: true` instead, record it;
  M-F497's step 1 then decides).
In arm T it is a **finding** if the entry is missing from `shape="image"`, the summary doesn't say transparent/RGBA PNG,
the model is anything but the base, the result is not `image/png`, the defaults differ from 1024×1024 at 40
steps, or the description omits the non-commercial licence or the jpeg-flattens note.
expected, arm W (the wrapper):
- Step 4: the text that becomes the prompt contains, in this order: `This is an RGBA image with transparency.`,
  then a substitution of `subject` (the `variable:subject` reference or the stored prompt's `subject`
  placeholder), then `The image has alpha channel and the background is transparent.`. Both halves are present
  word for word (case and punctuation as above); `subject` appears once between them.
- The composition uses only syntax the server already documents (`get_guide("workflows")`'s References section:
  `variable:`, `prompt:`, `previous_result:`); no other reference form appears.
- Step 5: `valid: true` with no unknown-reference or unknown-syntax error or warning.
In arm W it is a **finding** if either half of the wrapper is missing or reworded, `subject` is outside it or repeated, or
the template relies on a reference form the References section does not describe. The resolved prompt of a real
run is M-F499's.
cleanup: none.
metrics: none.

absorbs: M-F498 (merged 2026-11-26, suite review)
- M-F498: tester, spec for #1709 from #1681's plan v2 (claude-opus-5-5 via anthropic)

### M-F497 — `templates/qwen/transparent` validates clean at its defaults and refuses an off-grid width or height, for free
source: tester, spec for #1709 from #1681's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `Qwen/Qwen-Image-2.1` (base). **Free**: validate only; nothing is run. Workspace
`regression-model-specific` (pass `workspace=` on every call).
Steps: `validate_workflow(name="templates/qwen/transparent", arguments=A)` with A =
(a) none (omit `arguments`); (b) `{"subject": "a red apple with a green leaf"}`; (c) `{"width": 1000}`;
(d) `{"height": 1000}`; (e) `{"width": 1040, "height": 1024}` (16 off the grid); (f) `{"width": 1056, "height": 800}`
(both on the grid, not square); (g) `{"width": 1024, "height": 1024, "subject": "a glass bottle"}`;
(h) `{"subject": ""}`.
expected:
- (a), (b), (f), (g): `valid: true`, no error, and a `plan` whose `estimate` is present (any `basis`, `unknown`
  allowed: the template may land with no measured `cost`). `downloads_required` names nothing outside
  `Qwen/Qwen-Image-2.1`; in particular no `Qwen-Image-2.1-Turbo` repo (the plan takes no new download). Whether
  the base itself is listed depends on the server's cache: record it.
- (c), (d), (e): `valid: false`, with an error at `arguments.width` (c, e) or `arguments.height` (d) naming the
  multiple of 32. It is refused, not a warning that the value was rounded: the base entry refuses off-grid with
  no snap, and the template's constraint is the same rule.
- (h): record whether an empty `subject` is refused or validates clean. Either is acceptable (the plan names no
  rule for it); a server error or a crash is a finding.
It is a **finding** if (a) is not clean (a required argument with no default included), any of (c)–(e)
validates clean or only warns, any on-grid arm is refused, or a Turbo download is required.
cleanup: none.
metrics: none.

### M-F499 — one seeded run of `templates/qwen/transparent` gives a 1024×1024 RGBA PNG of the subject on a transparent ground, with the wrapper in the recorded prompt; `get_gallery_metadata` reports `media.alpha` coverage on that PNG and on a cut-out, and no `alpha` on an RGB image
source: tester, spec for #1709 from #1681's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `Qwen/Qwen-Image-2.1` (base, `QwenImage21Pipeline`, ~32 GB) and the `remove_background` image
processor. **Spends GPU time**: one image at 1024×1024 × 40 steps, plus a seconds-long task. Run the Qwen image
only on a server where the base is already cached: if M-F497's `validate_workflow`
lists `Qwen/Qwen-Image-2.1` in `downloads_required`, record "base not cached, skipped" and do not take the
download in this case (plan v2: the one real run goes where the base is cached, on lem); then skip steps 1–6 and
run steps 7–8 alone. Workspace `regression-model-specific`.
Steps:
1. `validate_workflow(name="templates/qwen/transparent", arguments=A, workspace="regression-model-specific")` with
   A = `{"subject": "a red apple with a green leaf", "seed": 1709}` (if the template declares no `seed` variable,
   drop it and record that the run is unseeded; then assert only the structural rows below, not the picture).
2. `run_workflow` with the same A, `acknowledged_cost` bound from step 1's plan (`minutes: null` on basis
   `unknown`), a `note` "M-F499 transparent apple", `wait_seconds=55`; follow `still_running: true` with
   `wait_for_job`.
3. `get_job`; then `get_gallery_metadata(<the png output>, include_workflow=true)`.
4. `get_output_image(<the png>)`, then the four 96×96 corner crops (`crop` `[0,0,96,96]`, `[928,0,96,96]`,
   `[0,928,96,96]`, `[928,928,96,96]`) and one centre crop `[384,384,256,256]`.
5. If step 3's `media` names no channel count, mode or alpha field: `download_output` the png and run `file` on it.
6. `get_gallery_metadata(<the png>, include_workflow=false)`.
7. Inline workflow `{"id": "mf508_rembg", "steps": [{"name": "cut", "task": {"command": "remove_background",
   "arguments": {"image": "asset:bench/runner.png"}}, "result": {"content_type": "image/png"}}]}`: validate, run it
   with the acknowledgement bound, then `get_gallery_metadata(<its png>, include_workflow=false)`.
8. `get_gallery_metadata("asset:bench/runner.png", include_workflow=false)` (an RGB PNG).
expected:
- Step 2/3: the job `succeeded`, with one output whose name ends `.png`; `job.warnings` carries no
  jpeg-flatten or alpha-dropped warning.
- Step 3: `media.width` 1024 and `media.height` 1024. The image has an alpha channel: `media` reports it (mode
  `RGBA`, 4 channels, or an alpha flag), or step 5's `file` says `RGBA` (e.g. `8-bit/color RGBA`). An RGB or
  palette PNG with no alpha is a finding.
- Step 3, embedded metadata: the recorded prompt (the `prompt` argument as run) is exactly
  `This is an RGBA image with transparency. a red apple with a green leaf. The image has alpha channel and the
  background is transparent.`, allowing only whitespace differences; the model is `Qwen/Qwen-Image-2.1`. A prompt
  that is the bare subject, or that holds the wrapper twice, is a finding. (`get_job_workflow(job_id)` is the
  fallback if the PNG carries no embedded workflow.)
- Step 4, seeded run only: the full view shows one red apple with a green leaf and nothing else (no scene, table
  or backdrop). The corner crops show no painted background: transparent, or the flat colour the viewer renders
  transparency as (record which). The centre crop shows the apple. A fully opaque scene behind the apple is a
  finding even if the PNG carries an alpha channel.
- Steps 6 and 7 (alpha coverage): `media.mode` is `RGBA`, and `media.alpha` has `min`, `max`,
  `transparent_fraction`, `partial_fraction` and `opaque_fraction`. The three fractions sum to 1 (±1e-5). `min` is 0
  and `opaque_fraction` is below 0.9. `findings` holds no `alpha_opaque`. Most of the Qwen ground is partial alpha,
  not alpha 0, so this case does not assert any `transparent_fraction` for step 6.
- Step 7: `transparent_fraction` is above 0.5, because the runner cut-out is mostly background.
- Step 8: `media` has no `alpha` key, and `findings` holds no `alpha_opaque`.
It is a **finding** if the job fails, the output is not a 1024×1024 PNG with alpha, the recorded prompt lacks the
wrapper, or (seeded) the background is painted rather than transparent.
It is a **finding**, in steps 6–8, if an RGBA output has no `media.alpha`, if a transparent output is flagged
`alpha_opaque` or reports `min` 255, or if an RGB image carries `alpha`.
cleanup: `delete_output(job_id=<id>)` for each job this case ran (the Qwen run and `mf508_rembg`), and delete step
5's downloaded copy.
metrics: none.

absorbs: M-F508 (merged 2026-11-27, suite review, pass 2)
- M-F508: tester, verified in #1735 (claude-opus-5-5 via anthropic)

### M-F501 — a rerun of the #1680 mps t2i probe on mini-ai gives one 2048×2048 PNG under `final`; its events show step 1's pipeline released before step 2 loads, and a host peak within 10% of the record
source: tester, spec for #1729 from #1680's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: `bench/h3-image-mps-t2i` (M-F510 (absorbed M-F500)), mini-ai (mps), workspace `bench`. **Spends mini-ai time**: one
2048×2048 still, plausibly 10-20+ min (dequantize-on-use), near 64 GB of unified memory: run nothing beside it.
If the #1729 record (the `## mini-ai (mps)` section of `bench/records/h3-image.md`, read as quoted on #1729 or #1680, never from the
checkout) says the probe **failed**, there is nothing to rerun: record "probe failed (job <id>,
issue #<n>), nothing to rerun" and skip (both arms). On any server but mini-ai, skip as in M-F510 (absorbed M-F500).
Steps:
1. From the record, take the cold t2i job id (`J`). `get_job(J)`.
2. `validate_workflow(name="bench/h3-image-mps-t2i", workspace="bench")`; bind `acknowledged_cost` from its plan.
3. `rerun_job(J, acknowledged_cost=...)` (or `run_workflow(name="bench/h3-image-mps-t2i", workspace="bench",
   note="M-F501 mps t2i rerun", wait_seconds=55)` if `rerun_job` refuses for a reason other than cost); follow
   `still_running: true` with `wait_for_job`. Do not cancel under 15 min of event silence.
4. `get_job(<new id>)`; `get_output_image(<the png>)`.
5. `get_job_events(<new id>)` (page through all of them).
expected, arm O (the output):
- The job `succeeded`. Its outputs hold exactly one PNG from the `final` step (the step whose results are the
  workflow's deliverable), 2048×2048. No other image output.
- The still is the prompt's subject, coherent (no noise field, no grey or black frame, no tiling seams); with seed
  1317 it matches the record's look at the cold arm's still in composition.
- `job.warnings` carries no OOM retry, no fallback to cpu and no "component loaded anyway" warning.
In arm O it is a **finding** if the run fails, produces no PNG, a size other than 2048×2048, or more than one image.
Wall time is recorded in the verify comment, never asserted.
expected, arm E (the events, step 5):
- Ordered events: step 1's text-encoder load, its encode, then a release of step 1's pipeline (an event naming the
  release, or the memory event after step 1 showing its resident memory dropped by roughly the text encoder's ~35 GB)
  **before** any event of step 2 loading the transformer. Step 2 loads no text encoder.
- The highest host peak in the memory events (peak RSS, and committed where reported) is within ±10% of the record's
  peak for the t2i arm (cold or warm, whichever the rerun matches: say which). Compute and state the ratio.
- The peak is below 64 GB (mini-ai's total): one model at a time, not both.
In arm E it is a **finding** if step 2's load starts before step 1 is released, both big components are resident at once
(a peak near or past ~64 GB), a text encoder loads in step 2, or the peak differs from the record's by more than 10%.
A missing memory event is a finding too: the record's peak can't be checked without one.
cleanup: `delete_output(job_id=<new id>)`, after step 5's events have been read.
metrics: none.

absorbs: M-F502 (merged 2026-11-26, suite review)
- M-F502: tester, spec for #1729 from #1680's plan v2 (claude-opus-5-5 via anthropic)
amended: 2026-11-26, suite review: named where the #1729 record is read in place of the pointer to M-F504, which is retired; nothing else changed.

### M-F503 — the shipped H3-Image catalog templates stay refused at validate on a 64 GB mps host, naming `host_ram_gb`
source: tester, spec for #1729 from #1680's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: every `templates/minimax-h3-image/*` entry (`text-to-image` at least). Server: mini-ai (mps, 64 GB);
on a host with more than ~70 GB of RAM the refusal doesn't apply: record the host and skip. Workspace `bench`.
**Free**: validate only.
Steps: `list_workflows(shape="image")` and `list_workflows(shape="image-edit")` to collect the
`templates/minimax-h3-image/` names; `validate_workflow(name=<each>, workspace="bench")` at defaults, except `multi-reference`: pass `images` as three references that resolve in `bench` (from `list_assets`, or uploaded first), since its default references are lem-only fixtures.
expected:
- Each: `valid: false`, refused (not only warned), with the error naming `host_ram_gb` (the template's declared 64
  plus the margin against the host's RAM). Nothing is queued.
- `get_workflow("templates/minimax-h3-image/text-to-image")` still declares `host_ram_gb` 64: the plan leaves the
  CUDA templates unchanged.
It is a **finding** if any catalog H3-Image template validates clean on mini-ai, or is refused for another reason
only (a download, a device rule) with no `host_ram_gb` named.
cleanup: none.
metrics: none.

### M-F505 — the `minimax-h3-image` skill's mps rule matches the #1680 record: pre-quantized folders and the bench workflow, or CUDA only with the measured reason
source: tester, spec for #1730 from #1680's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: the `dw:minimax-h3-image` plugin skill (as loaded from `develop`), against the #1680 mps record (the `## mini-ai (mps)` section of `bench/records/h3-image.md`, read as quoted on #1729 or #1680, never from the
checkout). **Free**:
reading the skill and the record's quote.
Steps: load the skill (`Skill dw:minimax-h3-image`); read its *Before anything*, *Cost* and *Quote, then wait*
sections; compare with the record.
expected:
- *Before anything* no longer says "on mps, stop". It says an mps host under ~70 GB runs H3-Image only from
  pre-quantized folders, through the bench workflow copied into the workspace (`copy_to_workspace` or the bench
  name), and **never** the catalog template.
- It gives the measured peak, the measured time and the reference limit, each equal to the record's figure (rounding
  only); or it says the edit arm wasn't measured, when the record says it was skipped. No figure appears that the
  record doesn't hold (helmstudio's 38.9 GB or 112-145 s may appear only marked as theirs).
- *Cost* and *Quote, then wait* give the mps numbers from the record, separately from the CUDA ones, which are
  unchanged.
Also: an agent following the skill on mps is never sent to `templates/minimax-h3-image/*` (which M-F503
shows refused there).
It is a **finding** if a number disagrees with the record, or
the skill routes an mps host to the catalog template.
cleanup: none.
metrics: none.
amended: 2026-11-26, suite review: named the record and where it is read in place of the pointer to M-F504, which is retired; nothing else changed.

### M-F506 — after #1680, no H3-Image mps statement says "untested" or "by rule"; ACCELERATION.md and the template README carry the measured result
source: tester, spec for #1730 from #1680's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: the `dw:minimax-h3-image` skill, `docs/ACCELERATION.md` (its H3-Image row), and
`workflows/templates/minimax-h3-image/README.md`. **Free**: reads only.
Steps:
1. In the loaded skill, search the mps / host-RAM lines for "untested" and "by rule".
2. `list_guides`; if ACCELERATION.md is served, `get_guide(<its name>)` and find the H3-Image row. `get_workflow`
   on `templates/minimax-h3-image/text-to-image` for any README text it carries.
3. Any doc the MCP surface doesn't serve: check its quote on #1730; if it isn't quoted, that part is a reader of the
   source's check: leave it to the docs reviewer (`docs-review`) and say so, never read the checkout.
expected:
- No H3-Image mps line in the skill, the ACCELERATION.md row or the README says "untested" or "by rule".
- The ACCELERATION.md row is measured: device mps, the record's peak and time (or the failure and its reason).
- The README notes the mps result in the same terms. All three agree with the #1680 mps record (the
  `## mini-ai (mps)` section of `bench/records/h3-image.md`, read as quoted on #1729 or #1680) and with each other.
It is a **finding** if any says "untested"/"by rule" for H3-Image on mps, or a figure differs from the record.
cleanup: none.
metrics: none.
amended: 2026-11-26, suite review: named the record and where it is read in place of the pointer to M-F504, which is retired; nothing else changed.

### M-F510 — the #1680 mps probe's two bench workflows validate clean on mini-ai: two steps, components by path, no 64 GiB download; they read their pre-quantized folders from the `bench` asset library with trust off, and the edit references resolve on mini-ai
source: tester, spec for #1729 from #1680's plan v4 (claude-opus-5-5 via anthropic)
Model/pipeline: `bench/h3-image-mps-t2i` and `bench/h3-image-mps-edit3`: MiniMax-H3-Image
(`MiniMaxAI/MiniMax-H3-Image`, modular `MiniMaxH3ImageBlocks`), text encoder from `MiniMaxAI/MiniMax-H3`. Server:
**mini-ai** (mps), workspace `bench` (pass `workspace="bench"` on every call). Plan v4 moved the folders: they are read
from the `bench` workspace's own asset library, `/Users/don/diffusers-workspace/bench/assets/h3-prequantized-int8/text_encoder` and
`.../transformer`, and exist only there. The older `/Volumes/NVME/cache/h3-prequantized-int8/` path no longer exists;
arm P is the path check, arm S the shape check. On any other server, record "mini-ai-only probe, skipped".
**Free**: reads and validate only.
Steps:
1. `get_server_info()`: read `trust_workflows`.
2. `list_workflows` / `get_workflow("bench/h3-image-mps-t2i", workspace="bench")` and the same for `bench/h3-image-mps-edit3`.
3. `validate_workflow(name="bench/h3-image-mps-t2i", workspace="bench")` and the same for `bench/h3-image-mps-edit3`,
   at their defaults.
4. For each `asset:` reference in the edit workflow's `image` list: `list_assets(workspace="bench")` (or
   `get_gallery_metadata(<the asset: ref>, include_workflow=false)` when the listing is long).
expected, arm S (shape):
- Step 2, both workflows: (at least) two pipeline steps. The **first** cuts the H3-Image pipeline to its encode blocks,
  loads `text_encoder` by path from `/Users/don/diffusers-workspace/bench/assets/h3-prequantized-int8/text_encoder` (not a hub id, not the int4
  `/Volumes/NVME/cache/h3-prequantized/` folder), removes `lm_head`, truncates the language model to 51 layers as the
  catalog template does, and sets `release_pipeline: true`. The **second** runs denoise and decode, loads the
  transformer by path from `/Users/don/diffusers-workspace/bench/assets/h3-prequantized-int8/transformer`, takes the VAE and the small parts
  from `MiniMaxAI/MiniMax-H3-Image` (not the old folder's `vae/`, which is H3 video's), loads **no** text encoder, and
  takes `prompt_embeds` and their modality tags from step 1 by `previous_result:`.
- `h3-image-mps-t2i`: 2048×2048, the catalog template's prompt, `seed` 1317. `h3-image-mps-edit3`: an `image` list
  of exactly 3 references that resolve on mini-ai (record which `asset:` names), with a pinned seed.
- Neither sets `trust_remote_code` or `custom_pipeline`, and neither loads `MiniMaxAI/MiniMax-H3-Image-PE`.
- Step 3, both: `valid: true` with no error. `plan.downloads_required` names nothing from `MiniMaxAI/MiniMax-H3`
  and no transformer or text-encoder weights; at most the H3-Image repo's small parts (VAE, scheduler, tokenizer,
  configs; ~1 GB in total, or nothing once cached). Any single download of tens of GB is a finding. The plan is not
  refused for `host_ram_gb` (contrast M-F503).
In arm S it is a **finding** if either workflow is missing, is one step, loads either big component by hub id, loads a text
encoder in the denoise step, plans a text-encoder or transformer download, or does not validate clean. (Under the
time stop the edit workflow is still owed this arm: it need only validate.)
expected, arm P (paths, trust and references):
- Step 1: `trust_workflows: false`. The probe needs no trust window (plan v4, Q4); a server found running trusted
  means arm P proves nothing about the gate: record it and stop arm P (arm S still runs).
- Step 2, both workflows: the encode step's `text_encoder` path is
  `/Users/don/diffusers-workspace/bench/assets/h3-prequantized-int8/text_encoder` and the denoise step's transformer
  path is `/Users/don/diffusers-workspace/bench/assets/h3-prequantized-int8/transformer` (or the same folders named
  relative to the `bench` asset library, if the workflow form allows it: record which). No path under `/Volumes/NVME/`
  (neither `cache/h3-prequantized-int8/`, which is gone, nor the spare `dw-bench/assets/h3-prequantized-int8/`, nor
  the int4 `cache/h3-prequantized/`).
- Step 3, both: `valid: true`, no error, and **no warning or error about trust, a path outside the workspace's
  roots, or a missing local folder**. `plan.downloads_required` holds at most the H3-Image repo's small parts (as
  in arm S).
- Step 4: exactly 3 references, each resolving in `bench` on mini-ai (listed, or metadata returned, not "Unknown
  asset"). None is an `asset:cast/...` or `asset:qa-cast/...` name that exists only on lem. Record the three names;
  the #1680 mps record (the `## mini-ai (mps)` section of `bench/records/h3-image.md`, read as quoted on #1729 or
  #1680) names the same three.
In arm P it is a **finding** if trust is off and either workflow names a `/Volumes/NVME/` path, is refused or warned for
trust or a path outside the roots, or the edit workflow carries a reference that doesn't resolve on mini-ai or a
count other than 3.
cleanup: none.
metrics: none.

absorbs: M-F500 (merged 2026-11-26, suite review)
- M-F500: tester, spec for #1729 from #1680's plan v2 (claude-opus-5-5 via anthropic)
amended: 2026-11-26, suite review: named the record and where it is read in place of the pointer to M-F504, which is retired; nothing else changed.

### M-F511 — with trust off, the #1680 probe's workflow pointed at a pre-quantized folder outside the workspace's roots is still refused at validate on mini-ai
source: tester, spec for #1729 from #1680's plan v4 (claude-opus-5-5 via anthropic)
Model/pipeline: `bench/h3-image-mps-t2i` (M-F510), mini-ai (mps), workspace `bench`. Plan v4 keeps trust off and
makes the probe pass the gate by copying the folders into the `bench` asset library; the spare original at
`/Volumes/NVME/dw-bench/assets/h3-prequantized-int8/` is outside every root of the `bench` workspace. This pins that
the copy, not a loosened gate, is why the probe validates. **Free**: validate only; nothing is read or written at
that path beyond the gate's check. Skip when `get_server_info().trust_workflows` is `true` (record it), and on any
server but mini-ai.
Steps:
1. `get_workflow("bench/h3-image-mps-t2i", workspace="bench")`; take its JSON as an inline workflow, change only the
   encode step's `text_encoder` path to `/Volumes/NVME/dw-bench/assets/h3-prequantized-int8/text_encoder`, and set
   its `id` to `mf511_outside_root`. Do not save it.
2. `validate_workflow(workflow=<that inline JSON>, workspace="bench")`.
3. The same with only the transformer path changed to `/Volumes/NVME/dw-bench/assets/h3-prequantized-int8/transformer`.
expected:
- Steps 2 and 3: each refused (`valid: false`, or an error naming the step), for the model path being outside the
  workspace's roots / requiring trust (the same refusal #1729's v3 build met). Not a "not found" or a download plan:
  the folder exists, so a refusal for a missing path means the gate never looked. Nothing is queued.
- The unmodified `bench/h3-image-mps-t2i` still validates clean (M-F510 step 3), so the only difference is the root.
It is a **finding** if either outside-root variant validates clean, or plans to load the folder, with trust off.
Report a pass as a model-specific note; an outside-root path that loads with trust off is a security hole: file it
privately (`./scripts/file-advisory.sh`), never as an issue.
cleanup: none.
metrics: none.

### M-F513 — the ostris-VAE sibling of the mps t2i bench validates clean on mini-ai: `vae` from `ostris/ostris_h3_image_vae` at a pinned sha with a root subfolder, no `vae_diffusers` planned, and the stock bench left on the stock VAE
source: tester, spec for #1828 from #1782's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `bench/h3-image-mps-t2i-ostris-vae` (file `bench/workflows/h3-image-mps-t2i-ostris-vae.json`), the
sibling of `bench/h3-image-mps-t2i` (M-F510) whose `generate` step loads the decoder-only fine-tune
`ostris/ostris_h3_image_vae` in place of the stock H3-Image VAE. Server: **mini-ai** (mps); pass the workspace the
stock bench runs in (`bench`, per M-F510; if the #1828 build names another, e.g. `ab-1782`, use that and record it)
on every call. On any other server, record "mini-ai-only bench, skipped". **Free**: reads and validate only.
Steps:
1. `get_workflow("bench/h3-image-mps-t2i-ostris-vae")` and `get_workflow("bench/h3-image-mps-t2i")`.
2. `validate_workflow(name="bench/h3-image-mps-t2i-ostris-vae", workspace=<ws>)` at its defaults.
3. `validate_workflow(name="bench/h3-image-mps-t2i", workspace=<ws>)` at its defaults.
expected, arm W (the sibling's definition, step 1):
- It exists. Its `generate` (denoise + decode) step's `load_components` carries, for `vae`:
  `pretrained_model_name_or_path` `"ostris/ostris_h3_image_vae"`, `subfolder` `""` (the repo root; not absent, not
  `"vae_diffusers"`, not `"vae"`), and `revision` a full 40-hex commit sha (not `"main"`, not absent).
- Every other step, variable and component is the stock bench's: compare with step 1's stock JSON. The prompt,
  2048×2048 canvas and default `seed` 1317 are unchanged, and so are the transformer and text-encoder sources.
- Its description names #1782 and says the workflow exists for the stock-vs-ostris VAE A/B.
- It sets no `trust_remote_code` or `custom_pipeline`, and loads nothing from `ostris/` but the `vae`.
expected, arm V (validate, step 2):
- `valid: true`, no error, and no warning about trust, remote code or a redirect. Not refused for `host_ram_gb`
  (contrast M-F503).
- `plan.downloads_required` (when the weights aren't yet cached) has an entry for `ostris/ostris_h3_image_vae`
  at the same sha as arm W's `revision`. Its size is about 1.17 GB, or about 2.34 GB (the plan records that the
  planner also counts the repo's ComfyUI copy; either figure passes). Once cached, the entry may be absent: then
  record "cached" and check the sha in arm W only.
- No entry, and no component in any `MiniMaxAI/MiniMax-H3-Image` entry, names `vae_diffusers`: the stock VAE is
  not planned for download.
expected, arm S (the stock control, steps 1 and 3):
- The stock `bench/h3-image-mps-t2i` still validates clean (as in M-F510) and its `vae` is the stock one from
  `MiniMaxAI/MiniMax-H3-Image`: no `ostris/` repo anywhere in its JSON or its `downloads_required`.
It is a **finding** if the sibling is missing, doesn't validate clean, leaves `vae`'s `subfolder` unset or
non-root, leaves `revision` unpinned, differs from the stock bench in anything but the `vae` source and its
description, plans `vae_diffusers`, or plans the ostris repo at a revision other than the pinned one; or if the
stock bench names the ostris repo.
cleanup: none.
metrics: none.

### M-F514 — a run of the ostris-VAE bench on mini-ai gives one 2048×2048 PNG and its events show the ostris VAE loaded, with no "Failed to create component"
source: tester, spec for #1828 from #1782's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `bench/h3-image-mps-t2i-ostris-vae` (M-F513), mini-ai (mps), the workspace M-F513 used (`<ws>`).
**Spends mini-ai time**: one 2048×2048 still (several minutes on mps; plus a ~1.17 GB download on a cold cache),
near 64 GB of unified memory: run nothing beside it. On any other server, skip as in M-F513. If M-F513 failed
arm V, there is nothing to run: record it and skip.
Steps:
1. `validate_workflow(name="bench/h3-image-mps-t2i-ostris-vae", workspace=<ws>)`; bind `acknowledged_cost` from
   its plan (`minutes: null` when its basis is `unknown`; list its `downloads_required`).
2. `run_workflow(name="bench/h3-image-mps-t2i-ostris-vae", workspace=<ws>, note="M-F514 ostris VAE run, seed 1317",
   acknowledged_cost=..., wait_seconds=55)`; follow `still_running: true` with `wait_for_job`. Do not cancel under
   15 min of event silence.
3. `get_job(<id>)`; `get_output_image(<the png>)`.
4. `get_job_events(<id>)` (page through all of them).
expected:
- The job `succeeded`. Its outputs hold exactly one PNG, 2048×2048, and no other image.
- The still is the prompt's subject and coherent: no noise field, no grey, black or colour-cast frame, no tiling
  or checkerboard decode artefacts (a VAE whose weights didn't load decodes to garbage). `assess_output` on it
  raises no seam or blank flag.
- No event and no `job.warnings` entry contains "Failed to create component", and none reports the `vae` as
  missing, skipped, loaded from `MiniMaxAI/MiniMax-H3-Image`, or from a `vae_diffusers` subfolder. Where the
  events name the component sources, the `vae` is `ostris/ostris_h3_image_vae`.
- No OOM retry and no fallback to cpu in `job.warnings`.
It is a **finding** if the run fails, gives no PNG, a size other than 2048×2048 or more than one image, decodes to
garbage, or any event says a component failed to be created. Quality against the stock VAE is not judged here:
that is Don's eye on the #1828 record. Wall time goes in the verify comment, never asserted.
cleanup: `delete_output(job_id=<id>)`, after step 4's events have been read.
metrics: none.

### M-F515 — a modular step that moves one component to a revision-pinned repo root plans only that component's files at that revision, and nothing once that revision is cached
source: tester, verified in #1835 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax-H3-Image (`ModularPipeline`, `MiniMaxAI/MiniMax-H3-Image`) with its `vae` moved to
`ostris/ostris_h3_image_vae` at the repo root. Server: any. Validate only; it spends nothing unless arm C has to
cache the VAE first (step 3). Workspace: `default`, passed on every call.
Fixture `W(<rev>)`: inline `{"id": "MF515", "steps": [{"name": "text_to_image", "pipeline": {"configuration":
{"component_type": "ModularPipeline", "pre_load_modules": ["sdnq"], "load_components": {"dtype": "torch.bfloat16",
"pretrained_model_name_or_path": {"text_encoder": "MiniMaxAI/MiniMax-H3", "vae": "ostris/ostris_h3_image_vae"},
"subfolder": {"vae": ""}, "revision": {"text_encoder": "0919fb684102ef115126612f3fbb84d1027e7317", "vae": <rev>}}},
"from_pretrained_arguments": {"model_name": "MiniMaxAI/MiniMax-H3-Image"}, "arguments": {"prompt": "a lighthouse",
"width": 2048, "height": 2048, "output": "images"}}, "result": {"content_type": "image/png"}}]}`. `P` is
`98d01c458011fb20f48c27a81ec260729daf4a3f`.
Steps:
1. `validate_workflow(workflow=W(P), workspace="default")`.
2. If step 1 listed `ostris/ostris_h3_image_vae`, check arm U on it. Otherwise record "cached" and skip arm U.
3. If arm U ran, cache the pinned VAE through a real load: run `templates/minimax-h3-image/text-to-image`'s step with
   the same `vae`/`subfolder`/`revision` override added to its `load_components` (validate, bind
   `acknowledged_cost`, `run_workflow(..., wait_seconds=55)`, then `delete_output(job_id=<id>)`). Then repeat
   step 1. On mps, or a host short of ~64 GB RAM, skip this step and arm C, and record why.
4. `validate_workflow(workflow=W("0000000000000000000000000000000000000000"), workspace="default")`.
expected, arm U (not cached):
- `valid: true`. The `ostris/ostris_h3_image_vae` entries are exactly two, each with `filename` and
  `revision: P`: `config.json` (`gb` about 0.01) and `diffusion_pytorch_model.safetensors` (`gb` about 1.09).
- There is no whole-repo entry (no `filename`, `gb` about 2.2), and no entry for the repo's fp16 ComfyUI file
  or its README.
expected, arm C (cached at `P`):
- `valid: true` and no `downloads_required` entry names `ostris/ostris_h3_image_vae`.
expected, arm X (step 4, an uncached revision):
- Exactly one entry for the repo: `{repo: "ostris/ostris_h3_image_vae", revision: "0000…0000", gb: null}`. A
  cached `P` must not hide it.
It is a **finding** if a cached `P` is still listed, if an uncached entry has no `revision` or is sized as the
whole repo, or if step 4 lists nothing.
cleanup: the step-3 run's output, if one was made (deleted in step 3).
metrics: none.

### M-F516 — `segment-and-inpaint` on FLUX.1 Fill returns its final output at the source's size, with the source's bytes far from the mask
source: tester, spec for #1859 from #1856's plan v1 (claude-opus-5-5 via anthropic)
Runs **only if FLUX.1 Fill is already cached** on the server (#1856 Q1: no Fill download for this). Workspace
`regression-complete`.
0. `list_models()` (summary form). If the Fill model behind `templates/segment-and-inpaint` is not listed as cached,
   record the case as not run, with the reason. That is not a pass. Download nothing.
1. Setup: a 768×512 source. Run a one-step workflow `resize_rescale(image: "asset:qa-cast/priya-portrait.jpg",
   width: 768, height: 512)` with a `final` result, validated first and `wait_seconds=55`.
2. Read the template's variables from the catalog. `validate_workflow(name="templates/segment-and-inpaint",
   arguments={image: "output:<step 1's file>", segment prompt: "picture frame", inpaint prompt: "a small framed
   painting of a sailboat", seed: 1856})`. It must quote no download. If it does, stop and record not run. Then
   `run_workflow` with validate's `acknowledged_cost` and `wait_seconds=55`, following with `wait_for_job` while
   `still_running`.
3. Read the job's outputs: the `final` composite and the `intermediate` inpaint result.
4. `compare_outputs(names=["<step 1's src>", "<final>"])` with `crop=[0, 360, 240, 152]` and `crop=[440, 0, 328, 512]`,
   then with a crop inside the frame (about `[290, 90, 50, 50]`). `get_output_image` on the final output.
expected:
- The job succeeds. The `final` output is 768×512, the source's size, and the man is not stretched or shifted
  against the source.
- The intermediate inpaint result is at the model's own size (1024×1024, or whatever size the template inpaints
  at). It is not the final output.
- Both far-from-mask crops are `identical` to the source. The crop inside the frame differs from it (the frame was
  repainted).
It is a **finding** if the final output is at the inpaint's size or stretched, a far crop is not `identical`, or the
frame is unchanged.
cleanup: `delete_output(job_id=…)` on both jobs. Never delete the shared asset.
metrics: none.

### M-F600 — `ltx2/face-repair` on a broken far face: the face is cleaner and steady, and the background, frames, fps and audio are unchanged
source: moved from C-F202 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #624 from #599's plan v1 (claude-opus-5-5 via anthropic)
This spends GPU time: one LTX run on a 512² crop sequence. Build `blur_a` per C-F192's
face-track build (**BLUR_A**: a face upsampled from 64 px, plus audio). Then run
`templates/ltx2/face-repair` with the clip = BLUR_A's `output:` reference and `seed` pinned
(42) if the template exposes one. Pass the gate variables only if the template's defaults
would gate this face out: BLUR_A's f is about 5%, and the defaults are chosen on lem. Use
`acknowledged_cost=true, wait_seconds=55`, then `wait_for_job`.
Then:
- `get_gallery_metadata` on BLUR_A and on the output;
- `get_output_frames` on both at `at=[0.2, 0.7, 1.2, 1.7]` with `crop` = the face box (from
  the crop step's track) padded by 20 px;
- the same moments, whole-frame;
- one `hear=1.0` call on the output.
expected:
- The job succeeds. The output has BLUR_A's frame count (50), fps, size, sample rate and
  duration.
- In the cropped tiles, the output's face is visibly sharper and more coherent than
  BLUR_A's. It is the same person, in the same pose and position.
- Across the four moments, the repaired face does not flicker or shift between tiles.
- Whole-frame, everything outside the padded face box matches BLUR_A, with no seam at the
  paste.
- The audio is BLUR_A's (`priya-voice.wav`'s opening).
It is a **finding** if the job fails, if any of the frame count, fps, size or audio differs,
if the face is no cleaner, if it is a different person, if it flickers, or if the
background changes. With `seed` pinned, a bad take is reproducible: file it with the seed.
The plan's own stop condition ("no ladder both fixes faces and keeps identity") is the
stage's to report. If the stage issue says the feature stopped at stages 1–2, this case's
`pending:` stays.
cleanup: `delete_output(job_id=…)` for both jobs.
metrics: none.

### M-F601 — `ltx2/face-repair` on a clip with no small face returns the source, with its audio
source: moved from C-F203 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #624 from #599's plan v1 (claude-opus-5-5 via anthropic)
This spends GPU time if the template runs the LTX step regardless of strength. Build `near`,
`none` and `two_a`'s pairing applied to NEAR (**NEAR_A**: NEAR plus `priya-voice.wav`, `fit:
"video"`) per C-F192's face-track build. Run `templates/ltx2/face-repair` twice, with the
template's default gates: on NEAR_A (a near face, gated out), and on NONE (no face). Seed
pinned as in M-F600.
expected:
- Both jobs succeed. A no-face clip is not an error.
- Each output has its source's frame count, fps and size, and NEAR_A's output has its
  audio.
- `get_output_frames` at the same four moments on source and output: whole frames are
  indistinguishable, including the near face.
- A warning or log line saying nothing was repaired (no face, or every strength 0) is good
  practice, but its absence isn't a finding.
It is a **finding** if either job fails, if either output differs visibly from its source,
or if NEAR_A's audio is lost.
cleanup: `delete_output(job_id=…)` for all jobs.
metrics: none.

### M-F602 — a 124-frame H3 guide at frame 0 steers the opening of a new take
source: moved from C-F299 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #648 from #611's plan v1 (claude-opus-5-5 via anthropic)
GPU: one H3 run, about 6 min. Quote `plan.estimate` from `validate_workflow` on the issue before
running.
1. Save `templates/minimax/video-with-audio` as `c-f299-guide0`, with `guides: [{"video":
   "asset:qa-cast/ep6-cold-open.mp4", "frame": 0}]`. Set `prompt` to a literal that continues the
   clip's action: describe ep6-cold-open's subject and setting (from `get_output_frames` on the
   asset, frames 0 and 60) carrying on. Keep the seed at 42.
2. Validate, quote, then `run_workflow(workflow_path="c-f299-guide0", acknowledged_cost=true,
   wait_seconds=55)`, then `wait_for_job` until done.
3. Use `get_output_frames` to pull frames 0, 10 and 21 of the output and of the guide asset, and
   compare them side by side.
expected:
- The job succeeds with no error event.
- Frames 0-21 visibly match the guide's opening: the same subject, the same layout and the same
  colours.
- The output is 124 frames at 960x544, with audio.
It is a **finding** if the opening is unrelated to the guide. That would be the plan's "guide rows
ignored" risk. Attach the frames.
cleanup: `delete_output(job_id=…)`, `delete_workflow("c-f299-guide0")`.
metrics: none.

### M-F603 — a 22-frame H3 guide at frame 51 holds frames 51-72, and the frames around it stay coherent
source: moved from C-F300 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #648 from #611's plan v1 (claude-opus-5-5 via anthropic)
GPU: one H3 run, about 6 min. Quote `plan.estimate` before running. Needs the `qa-guides/` clips (Fixtures).
1. Save `templates/minimax/video-with-audio` as `c-f300-guide51`, with `guides: [{"video":
   "asset:qa-guides/ep6-22f.mp4", "frame": 51}]`, seed 42, and a prompt for the same subject and
   setting as ep6-cold-open.
2. Validate, quote, run with `acknowledged_cost=true` and `wait_seconds=55`, then `wait_for_job`.
3. Use `get_output_frames` to pull output frames 45, 50, 51, 61, 72, 73 and 80, and guide frames 0,
   10 and 21.
expected:
- The job succeeds.
- Output frames 51, 61 and 72 match guide frames 0, 10 and 21: the same subject, layout and colours.
- Frames 45-50 and 73-80 are generated, not frozen copies of the guide's ends.
- The output has no hard jump into or out of the held span: neither a cut nor a flash.
It is a **finding** if the held span is shifted, for example if the match lands at frames 0-21 or
any other offset. It is also a finding if the guide is ignored, or the surrounding frames break.
cleanup: `delete_output(job_id=…)`, `delete_workflow("c-f300-guide51")`.
metrics: none.

### M-F604 — a full-length H3 guide with a restyle prompt keeps the source's composition and motion
source: moved from C-F301 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #648 from #611's plan v1 (claude-opus-5-5 via anthropic)
GPU: one H3 run. Its VRAM and minutes are higher than a plain run, since 124 guide frames double the
video rows. Quote `plan.estimate` and any VRAM warning before running.
1. Save `templates/minimax/video-with-audio` as `c-f301-restyle`, with `guides: [{"video":
   "asset:qa-cast/ep6-cold-open.mp4", "frame": 0}]`, seed 42, and the prompt "the same scene as a
   hand-painted watercolour animation". The prompt must be literal.
2. Validate, quote, run, then `wait_for_job`.
3. Use `get_output_frames` to pull frames 0, 40, 80 and 123 of the output and of the guide.
expected:
- The job succeeds, with no out-of-memory error.
- At each sampled frame, the subject's position and the framing match the guide, and the motion
  between samples follows the guide's.
- The look stays close to the guide's: a guide holds look as well as motion (#648).
- Record the job's minutes on the issue.
It is a **finding** if the composition or motion departs from the guide. An OOM is also a finding:
the 4-guide limit was meant to be set from a measurement.
cleanup: `delete_output(job_id=…)`, `delete_workflow("c-f301-restyle")`.
metrics: none.

### M-F605 — an unaligned H3 guide length is snapped down, with a warning naming the length used
source: moved from C-F303 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #648 from #611's plan v1 (claude-opus-5-5 via anthropic)
GPU: one H3 run, about 6 min. Needs the `qa-guides/` clips (Fixtures).
1. Save `templates/minimax/video-with-audio` as `c-f303-snap`, with `guides: [{"video":
   "asset:qa-guides/ep6-30f.mp4", "frame": 0}]` and seed 42.
2. `validate_workflow(name="c-f303-snap")`, then quote, run and `wait_for_job`.
3. `get_job(job_id)` and `get_job_events(job_id)`.
expected:
- The validation passes (a snap is not a refusal). A validate-time warning about the snap is
  welcome but not required.
- The job succeeds, and its warnings name the guide, the given length (30) and the length used
  (22).
- Output frames 0-21 match the guide, and frames 22+ are free.
It is a **finding** if:
- the job refuses the 30-frame guide;
- it runs without a warning;
- the warning names a length other than 22;
- the length is snapped up, to 39.
cleanup: `delete_output(job_id=…)`, `delete_workflow("c-f303-snap")`.
metrics: none.

### M-F606 — an H3 audio guide carries the guide clip's sound into the opening, and new audio follows without a gap or click
source: moved from C-F304 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #649 from #611's plan v1 (claude-opus-5-5 via anthropic)
GPU: one H3 run, about 6 min. Needs `asset:qa-guides/ep21-39f-audio.mp4` (Fixtures).
1. Reference: `transcribe_audio` the guide clip's audio in a small task-only workflow, and note its
   words. Also note its level from `get_gallery_metadata`. If it holds no words, the comparison
   falls back to the waveform (`analyze_audio`).
2. Save `templates/minimax/video-with-audio` as `c-f304-audio-guide`, with `guides: [{"video":
   "asset:qa-guides/ep21-39f-audio.mp4", "frame": 0, "audio": true}]`, seed 42, and a prompt
   continuing the scene and its speech.
3. Validate, quote, run, then `wait_for_job`.
4. Run `get_output_audio` on the output (its waveform/level report), then `transcribe_audio` on the
   output's first 1.6 s (`slice_audio(start_seconds=0, duration_seconds=1.6)`) and on the rest.
expected:
- The job succeeds.
- The first ~1.6 s (39 frames ≈ 1.625 s) reproduces the guide's words, or its waveform shape and
  level if it has no words.
- Past 1.6 s the audio is newly generated, not a repeat of the guide.
- The output's audio around 1.6 s has no silent gap and no click: no step in level and no single-
  sample spike in the waveform report.
- Frames 0-38 match the guide visually.
It is a **finding** if the opening audio is unrelated to the guide's (that is, `audio: true` had no
effect). A dropout or click at the boundary is also a finding, and so is audio that starts late or
runs offset by a fraction of a second, which would mean the hop pre-padding didn't hold the origin.
cleanup: `delete_output` on both jobs, `delete_workflow` on both saved workflows.
metrics: none.

### M-F607 — a 2-segment guided H3 chain at `guide_frames: 39` is 124 + 85 = 209 frames, ignoring the template's `trim_frames`
source: moved from C-F310 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #650 from #611's plan v3 (claude-opus-5-5 via anthropic)
GPU: one 2-segment H3 chain, about 12 min. Quote `plan.estimate` from `validate_workflow` on the
issue before running.
1. `run_workflow(workflow_path="templates/minimax/chained-segments", arguments={"image":
   "asset:qa-cast/priya-portrait.jpg", "continuity": "guide", "guide_frames": 39, "segments": 2,
   "seed": 42}, acknowledged_cost=true, wait_seconds=55)`, then `wait_for_job` until done.
2. `get_job(job_id)`, `get_job_events(job_id)`, and `get_gallery_metadata` on the output.
3. `get_output_frames` on output frames 121-127 (the seam is at 124), and on frames 85 and 123 of
   segment 1's span for reference.
expected:
- The job succeeds with no error event.
- The output is exactly 209 frames at 24 fps (124 + (124 − 39)), with an audio stream of about
  8.71 s. 207 frames would mean `trim_frames: 2` was applied on top; 248 or 246 would mean the
  prefix wasn't trimmed.
- The job log notes once that `trim_frames` is ignored under `"guide"`. Repeating it per segment
  is a minor finding, missing it altogether is a finding.
- Frames 121-127 show no visible duplication or stutter: the trimmed prefix re-rendered frames
  85-123 of segment 1, so no frame repeats across the seam.
It is a **finding** if the length is anything but 209, or the seam shows a repeated block of
frames.
cleanup: `delete_output(job_id=…)`.
metrics: none.

### M-F608 — `ltx2/restore-long` restores the 282-frame ep13 in 3 windows: source length, source audio in sync, no visible seams; per-window and whole-run minutes logged
source: moved from C-F315 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #630 from #601's plan v3 (claude-opus-5-5 via anthropic)
**GPU. Needs the LTX-capable CUDA server (24 GB).** Plan v3 reshapes C-F235: the run also yields
the timings #658 prices the template from. `restore-deblur` showed 2.91 observed minutes for
one 121-frame window on lem, so three windows take roughly 9–12 minutes. The template is
priced since #658 (C-F314), so quote validate's `plan.estimate` and its basis. Only if the
estimate comes back unpriced, quote 3 × `restore-deblur`'s `observed_minutes` instead, and say
that's where the figure came from. On an mps or cpu
server, report the case not runnable.
1. `templates/ltx2/restore-long` with `source_video: "asset:qa-cast/ep13-episode.mp4"` (282
   frames, 960×544, 44.1 kHz stereo), the 3-entry `windows` list `w0`–`w2` (indexes 0–2), and
   `seed: 42`. Leave the other variables at their defaults, unless validate requires
   `width`/`height` matching the source; then pass 960 and 544. Run `validate_workflow`, then
   `run_workflow(..., acknowledged_cost=true, wait_seconds=55)`, and `wait_for_job` until done.
2. **Timings.** `get_job` on the job. Read the minutes of each `restore@wN` step and the whole
   job's minutes. Use `get_job_events` if `get_job` doesn't break them out per step. Note the
   device (`get_server_info`) and whether the run was cold (model load inside `restore@w0`).
3. `get_gallery_metadata` on the deliverable (the `join` step's file).
4. `get_output_frames(name=<deliverable>, seams=true)`. If the deliverable's shots don't drive
   that, sample `at` frames 0, 88, 89, 96, 104, 105, 193, 194, 201, 209, 210 and 281. Those
   are the blends over frames 89–104 and 194–209 at stride 105 and overlap 16.
5. `assess_output(name=<deliverable>, probe="analyze_sync_drift")` and `probe="analyze_seams"`.
expected:
- The job succeeds, with 3 `restore@wN` steps, one per window.
- The deliverable has 282 frames at 24 fps. Its size is the restore pipeline's output size, the
  same in every frame. Its audio is the source's own: 44.1 kHz stereo, 11.75 s (±1 ms).
- `media.shots` holds 3 shots named after the windows. The 2 seams carry `overlap_frames` 16.
- Across each seam the picture changes smoothly, with no jump in framing, colour or exposure
  from one sampled frame to the next. Slow "breathing" over the blend is the plan's named risk:
  note it if you see it, but it's a finding only if it reads as a cut.
- There's no `sync_drift`/`sync_length` finding, and the seams read as dissolves, not cuts.
- Step 2 yields a per-step figure for each `restore@wN` step and a job total.
It is a **finding** if the run fails, or if the frame count or audio length differs from the
source. It is also a finding if a seam is visibly a cut, if `assess_output` flags drift, or if
no per-step timing can be read from the job at all.
cleanup: `delete_output(job_id=…)`.
metrics: `restore_window_minutes` (one reading per `restore@wN`, condition `window=wN,device=<device>,cold|warm`)
and `job_minutes` (condition `windows=3,device=<device>`), in `regression-perf/M-F608.jsonl`. The
first run there seeds the file; readings from before the move are in `regression-perf/C-F315.jsonl`. While the case is pending, the #630 verify comment also states them for #658.
amended: 2026-11-26, suite review: the intro called the template unpriced while C-F314 expects it priced; #658 is verified and live validate_workflow on the defaults returns estimate 5.4 min, basis observed

### M-F609 — a 3-segment H3 guide chain with `chain.anchor: "segment_1"` leaves segment 1 alone and changes segments 2–3
source: moved from C-F673 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #1173 from #1166's plan v2 (claude-opus-5-5 via anthropic)
GPU: two 3-segment H3 chains, about 18 min each, `workspace="regression-model-specific"`. Validate each first and bind its
`acknowledged_cost`. Shared arguments: `{"image": "asset:qa-cast/priya-portrait.jpg", "continuity": "guide",
"guide_frames": 22, "segments": 3, "seed": 42}`. Segment spans in the 328-frame output: 1 = frames 0–123, 2 = 124–225,
3 = 226–327. "Match" below means `compare_outputs` reports `identical`, or PSNR ≥ 35 dB at every frame compared (this
server is not known to run `cudnn_deterministic`, so repeat runs match by eye, not to the bit).
1. Arm A (control): `run_workflow(workflow_path="templates/minimax/chained-segments", arguments=<shared>,
   wait_seconds=55)`, then `wait_for_job` until done.
2. Arm B: save `c-f673-anchor` (C-F671's `c-f671-seg1` shape: the template with `chain.anchor: "segment_1"`) and run it
   with the same arguments.
3. `get_job` and `get_job_events` on both; `get_gallery_metadata` on both outputs.
4. `compare_outputs(names=[A, B], at=["frame:60", "frame:120", "frame:175", "frame:220", "frame:280", "frame:325"],
   texture_bands=false)`.
expected:
- Both jobs succeed with no error event, each 328 frames at 24 fps with an audio stream.
- Frames 60 and 120 (segment 1) match.
- Frames 175, 220, 280 and 325 (segments 2–3) do not match: each PSNR at least 3 dB below the lower of the two
  segment-1 readings.
- B's job log or events say the anchor was applied to segments 2 and 3 (any wording); A's say nothing about an anchor.
It is a **finding** if either run fails, a length is not 328, segment 1 differs (the anchor touched the segment it is
taken from), or segments 2–3 match (the anchor did nothing).
cleanup: `delete_output(job_id=…)` on both jobs; `delete_workflow("c-f673-anchor")`.
metrics: none.

### M-F610 — a single `fl2va` call with `latent_anchor` succeeds, a foreign clip moves the output, and anchoring to the call's own output barely does
source: moved from C-F674 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #1173 from #1166's plan v2 (claude-opus-5-5 via anthropic)
GPU: three single H3 `fl2va` runs, about 2.5 min each, `workspace="regression-model-specific"`. Validate each and bind its
`acknowledged_cost`. Arguments for all three: `{"image": "asset:qa-cast/priya-portrait.jpg", "seed": 42}`.
1. Arm C (control): `run_workflow(workflow_path="templates/minimax/image-to-video", ...)`.
2. Arm F (foreign anchor): C-F672's `c-f672-anchor` copy (saved again if gone), anchor
   `asset:qa-cast/ep3-shot1-incident.mp4`.
3. Arm S (self anchor): the same copy with `latent_anchor` set to arm C's output as an `output:` reference (the gallery
   name `get_job` reports for C), saved as `c-f674-self`.
4. `get_gallery_metadata` on all three; `compare_outputs(names=[C, F, S], at=["frame:10", "frame:60", "frame:120"])`.
expected:
- All three succeed with no error event; each is 124 frames at 24 fps with audio.
- F does not match C (PSNR < 35 dB at some compared frame).
- S is closer to C than F is at every compared frame: higher PSNR and lower `mean_abs_diff`. S's statistics come from
  C's own frames, so its correction is near identity. Record the three PSNRs in the run report.
- The audio is not touched by the anchor: compare `pcm_sha256` of C and F. Equal is the pass. If they differ, record it
  in the run report with the server's determinism setting if known; unequal hashes alone are not a finding here, since
  repeat runs on this server differ in level by a few dB.
It is a **finding** if any run fails, F matches C, or S is as far from or farther from C than F is (a statistics match
to the output's own content should change almost nothing).
cleanup: `delete_output(job_id=…)` on all three; `delete_workflow` on `c-f672-anchor` and `c-f674-self`.
metrics: none.

### M-F611 — on a guided `fl2va` call, `guide_noise: 0.4` changes the output and `guide_noise: 0` matches no noise
source: moved from C-F678 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #1174 from #1166's plan v2 (claude-opus-5-5 via anthropic)
GPU: three single H3 `fl2va` runs, about 2.5 min each, `workspace="regression-model-specific"`. Validate each and bind its
`acknowledged_cost`. Each is C-F677's G with the guide's `"audio": true` set (so a guide audio row is in play), run with
`{"image": "asset:qa-cast/priya-portrait.jpg", "seed": 42}`. "Match" is M-F609's bar.
1. Arm N: G with no `guide_noise` (`c-f678-n`).
2. Arm Z: `"guide_noise": 0` (`c-f678-z`).
3. Arm P: `"guide_noise": 0.4` (`c-f678-p`).
4. `get_job_events` on each; `get_gallery_metadata` on each; `compare_outputs(names=[N, Z, P], at=["frame:5",
   "frame:30", "frame:60", "frame:120"])`.
expected:
- All three succeed, each 124 frames at 24 fps with audio. No run fails over the guide's audio.
- Z matches N at every compared frame.
- P does not match N at some compared frame; frames 60 and 120 (outside the 39-frame guide) are not required to differ,
  but record their PSNR in the run report.
- No warning about `guide_noise` in any job's events (each has a guide).
It is a **finding** if any run fails, Z differs from N (0 is not today's latent), or P matches N at every frame (the
noise never reached the guide).
cleanup: `delete_output(job_id=…)` on all three; `delete_workflow` on the three copies.
metrics: none.

### M-F612 — a 2-segment guide chain with `guide_noise` leaves segment 1 alone, changes segment 2, and keeps its carried audio
source: moved from C-F679 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #1174 from #1166's plan v2 (claude-opus-5-5 via anthropic)
GPU: two 2-segment H3 chains, about 12 min each, `workspace="regression-model-specific"`. Validate each, bind its
`acknowledged_cost`. Shared arguments: `{"image": "asset:qa-cast/priya-portrait.jpg", "continuity": "guide",
"guide_frames": 22, "segments": 2, "seed": 42}`; `carry_audio` stays at its default (true). Output spans: segment 1 =
frames 0–123, segment 2 = 124–225 (226 frames). "Match" is M-F609's bar.
1. Arm A: `templates/minimax/chained-segments` with the shared arguments.
2. Arm B: the template saved as `c-f679-noise` with `"guide_noise": 0.4` in its step's arguments; same arguments.
3. `get_job_events`, `get_gallery_metadata` on both; `compare_outputs(names=[A, B], at=["frame:60", "frame:120",
   "frame:150", "frame:220"])`.
4. `get_output_audio` on B over about 1 s around the seam (~5.17 s); `assess_output` on B.
expected:
- Both succeed, 226 frames at 24 fps, with audio about 9.42 s.
- Frames 60 and 120 match (segment 1 has no guide, so `guide_noise` does nothing there).
- Frames 150 and 220 do not match (PSNR at least 3 dB below the lower segment-1 reading).
- B's audio runs on through the seam: no silent gap, no restart; `assess_output` raises no dead-air or near-silent
  finding at the seam.
It is a **finding** if either run fails, a length is off, segment 1 differs, segment 2 matches, or B's audio breaks at
the seam (the noise reached the held audio).
cleanup: `delete_output(job_id=…)` on both; `delete_workflow("c-f679-noise")`.
metrics: none.

### M-F613 — a guided ref2va run returns a render of the guide's length, steered by the guide
source: moved from C-F976 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #1413 from #1411's plan v2 (claude-opus-5-5 via anthropic)
GPU: two H3 ref2va runs on CUDA, about 4-5 min each (the template's observed cold figure). One H3 job at a time.
`workspace="regression-model-specific"`. Carrier R from C-F974, saved as `c-f976-guided` with C-F974 a's guide, and R
unchanged as `c-f976-plain`. Arguments for both: `{"subject": "asset:qa-cast/priya-portrait.jpg", "voice":
"asset:qa-cast/priya-voice.wav", "seed": 1413}`. `validate_workflow` each, bind its `acknowledged_cost`, then
`run_workflow(..., wait_seconds=55)` and `wait_for_job` until done. Then, on the guided job: `get_job`,
`get_job_events`, `get_gallery_metadata` on its video. Then `compare_outputs` at `frame:60` for: guided vs plain;
guided vs `asset:qa-cast/ep6-cold-open.mp4`; plain vs `asset:qa-cast/ep6-cold-open.mp4`. `get_output_frames` on the
guided video and the guide clip at `frame:0`, `frame:60`, `frame:120`.
expected:
- Both jobs succeed. The guided video is 124 frames at 24 fps, 960×544, with an audio stream.
- `job.warnings` and the events of the guided job carry no warning that the guide was dropped, ignored or snapped.
- The guided output differs from the plain one (SSIM at `frame:60` below 0.95). Near-identical outputs mean the guide
  was silently dropped: a **finding**.
- Guided vs guide clip scores higher SSIM than plain vs guide clip. The reverse is a **finding**. Record both values.
- The guided frames follow the guide's layout: the framing and the large shapes at each sampled frame sit where the
  guide's do. Faces may follow the reference picture; that is expected.
cleanup: `delete_output(job_id=…)` on both jobs; `delete_workflow` on both copies.
metrics: none.

### M-F614 — a 2-segment H3 guide chain with `anchor_mode: "contrast"` completes and logs the mode, unset equals `full`
source: moved from C-F1568 (curation 2026-12-06, harnest#404; the C- cases it cites are in `regression-suite-complete.md`); tester, spec for #1823 from #1814's plan v1 (claude-opus-5-5 via anthropic)
GPU: three 2-segment H3 chains, about 12 min each, one at a time, `workspace="regression-model-specific"`. Validate each
and bind its `acknowledged_cost`; `run_workflow(..., wait_seconds=55)`, then `wait_for_job` until done. Shared
arguments: `{"image": "asset:qa-cast/priya-portrait.jpg", "continuity": "guide", "guide_frames": 22, "segments": 2,
"seed": 1823}`. Segment spans in the 226-frame output: 1 = frames 0–123, 2 = 124–225. Copies of
`templates/minimax/chained-segments`, saved as C-F671 does, with in the `chain` block:
- Arm U: `c-f1568-u`, `"anchor": "segment_1"` only (no `anchor_mode`).
- Arm F: `c-f1568-f`, `"anchor": "segment_1", "anchor_mode": "full"`.
- Arm C: `c-f1568-c`, `"anchor": "segment_1", "anchor_mode": "contrast"`.
1. Run U, F and C.
2. `get_job` and `get_job_events` on each; `get_gallery_metadata` on each output.
3. `compare_outputs(names=[U, F], at=["frame:60", "frame:120", "frame:150", "frame:190", "frame:224"],
   texture_bands=false)`.
4. `compare_outputs(names=[F, C], at=["frame:60", "frame:120", "frame:150", "frame:190", "frame:224"],
   texture_bands=false)`.
expected:
- All three jobs `succeeded` with no error event, each 226 frames at 24 fps with an audio stream.
- C's job log or events carry the anchor line for segment 2 (M-F609's "latent anchor applied", any wording) and name
  mode `contrast`. U's and F's anchor lines name `full` or no mode; neither names `contrast`.
- U and F match: `compare_outputs` reports `identical`, or, since repeat runs on this server may not be bit-exact,
  PSNR ≥ 35 dB at every frame compared. Unset is `full`.
- F and C are not reported identical; identical is a finding (the mode is quietly treated as full). Record the
  PSNR at every frame compared, with no bar (#1814 plan v2 makes "not identical" the pass condition); no promise
  is made about frames 60 and 120 (segment 1).
It is a **finding** if any run fails, a length is not 226, C's log does not name `contrast`, U and F do not match,
or F and C are identical.
cleanup: `delete_output(job_id=…)` on all three jobs; `delete_workflow` on every `c-f1568-*` copy.
metrics: none.

absorbs: C-F1575 (merged 2026-12-06, harnest#404)
- C-F1575: tester, spec for #1823 from #1814's plan v2 (claude-opus-5-5 via anthropic)

### M-F615 — `concat_videos` gives a `match_audio` chain input (narrated-take) its own sample span, and the shot before keeps its own
source: tester, verified in #1865 (claude-opus-5-5 via anthropic)
Model: MiniMax H3 through `templates/minimax/narrated-take` (one segment). GPU: about 3 min on a 3090,
`workspace="regression-model-specific"`. Validate and bind `acknowledged_cost` (`minutes: null` while the basis is
`unknown`); `run_workflow(..., wait_seconds=1500)`. One inline workflow, top-level `"seed": "variable:seed"` with
`seed` 42, steps:
- `voice`: `slice_audio` of `asset:qa-cast/ep458-shot2-watercan.mp4`, `start_frame 0`, `num_frames 124`, fps 24.
- `still`: `get_last_frame` of the same asset.
- `opening`: sub-workflow `templates/minimax/narrated-take.json` with `image: previous_result:still`,
  `narration: previous_result:voice`, `script: "."`, any non-empty `scene`/`speaker`, `shot: dialogue`,
  `stop_after 1`, `num_frames 124`, `width 960`, `height 544` (the assets' size: `concat_videos` refuses mixed sizes),
  `num_inference_steps 4`, `retries 0`, `seed: variable:seed`. Result video/mp4, fps 24.
- `join_a`: `concat_videos([asset:qa-cast/ep458-shot1-seedtray.mp4, previous_result:opening])`, `trim_frames 0`,
  `match_levels lufs`, fps 24.
- `join_b`: the same with `asset:qa-cast/ep458-shot2-watercan.mp4` appended (the chain in the middle).
- `join_c`: `concat_videos([asset:qa-cast/ep458-shot2-watercan.mp4, previous_result:join_a])`, `trim_frames 4`,
  fps 24 (a nested input placed later, trimmed).
Then `get_job`.
expected:
1. `opening`'s own shot may read `start_sample`/`num_samples` null. That is the chain's own output and not a finding.
2. In `join_a`, `join_b` and `join_c`, every shot has non-null `start_sample` and `num_samples`, including each shot
   named `opening`.
3. Each shot's `num_samples` matches its own `num_frames` at the track rate (32 kHz when written: 1333.33 per frame,
   so 124 f gives 165333 ±1, 141 f gives 188000 ±1, and 120 f gives 160000 ±1). The shot before `opening` is never
   credited with the opening's audio (#1865's bug: about twice its own count).
4. Each shot's `start_sample` equals the previous shot's `start_sample + num_samples` (±1).
It is a **finding** if any joined shot's sample field is null, or a shot's count is off its own frames by more than
one frame's worth.
cleanup: `delete_output(job_id=…)`.
metrics: none.

### M-F616 — a default narrated take runs anchored at contrast 0.7, and repair-segment takes the same mode on it
source: tester, spec for #1886 from #1814's plan v5 (claude-opus-5-5 via anthropic)
Model: MiniMax H3 through `templates/minimax/narrated-take` (two segments) and `templates/minimax/repair-segment`
(validate only). GPU: one two-segment take at `tier: standard` and the default steps, tens of minutes on a 3090,
`workspace="regression-model-specific"` on every call.
A = `{"image": "asset:qa-cast/priya-portrait.jpg", "narration": "asset:qa-cast/priya-voice.wav", "script": "The garden
wakes before we do.", "scene": "A woman in a park at dawn, medium close-up, speaking to camera.", "speaker": "A calm,
warm female voice.", "tier": "standard", "num_frames": 141, "stop_after": 2, "retries": 0, "seed": 1886}` (no `shot`: the default).
1. `validate_workflow("templates/minimax/narrated-take", arguments=A)`; bind its `acknowledged_cost` (`minutes: null`
   when the basis is `unknown`), then `run_workflow(..., wait_seconds=1500)`, following a `still_running` reply with
   `wait_for_job`.
2. `get_job` and `get_job_events` on it. Note the take's mp4 and its kept segment-1 file (`keep_segments` defaults on).
3. `validate_workflow("templates/minimax/repair-segment", arguments={"chain_take": "output:<take mp4>", "segment": 2,
   "latent_anchor": "output:<segment 1 file>", "latent_anchor_mode": "contrast", "latent_anchor_strength": 0.7, plus
   the take's prompt variables (`image`, `narration`, `script`, `scene`, `speaker`, as in A) where the template asks
   for them})`.
4. The same as 3 without `latent_anchor` (and with `latent_anchor_strength` dropped too), keeping
   `latent_anchor_mode: "contrast"`.
5. The same as 3 with `latent_anchor_mode: "soft"`.
expected:
1. The job succeeds with two segments.
2. The job's log or events show the latent anchor applied to segment 2 from segment 1, naming mode `contrast` and
   strength 0.7 (as M-F614's contrast arm reads it on chained-segments). Segment 1 is not anchored to itself.
3. `valid: true`; nothing runs.
4. Refused, the message naming `latent_anchor` (a mode with no anchor).
5. Refused, the message naming `full` and `contrast`.
It is a **finding** if the default narrated take runs unanchored or with mode `full` or a strength other than 0.7,
repair-segment refuses `latent_anchor_mode: "contrast"` on a narrated take, or arms 4 and 5 pass.
cleanup: `delete_output(job_id=<take job>)`.
metrics: none.

### M-F617 — the H3 quality-and-speed reference qualifies draft-to-final carry with #1911 and tells a session what to do when a same-argument final cuts away
source: tester, spec for #1925 from #1911's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 (plugin skill). **Free**: reads only.
Steps: read `references/quality-and-speed.md` under the base directory the loaded `dw:minimax-h3` skill reports (the
plugin is the consumer surface, refreshed from `develop`; on the stage's build, not an older cached copy). `Grep` it for
`1911`, `step count doesn't`, `whole take`, `re-roll`, `diff its arguments`, `fedd26375993`, `top-k`, `sparse_tau`.
Read the *Composition* paragraph, the ramp's §1 (top-k carry), §2 (the carry record) and §3 (*What to approve*).
expected:
1. **Composition.** Every sentence saying base step count doesn't re-stage or move blocking also says, in the same
   sentence or the next, that a final can still cut away or paste a reference in that its draft didn't, citing #1911.
   No unqualified "base step count doesn't" remains anywhere in the file.
2. **§2 counter-sample.** The record lists #1911 as one counter-sample (B3s→L5s, default top-k, 3 references, 175
   frames, seed 1011, or most of those), and says the 3-of-3 carry measured **blocking** at `sparse_tau 0.5`, not
   reference paste-ins and not top-k. The 2-reference re-run (`fedd26375993`), if named, is marked one sample, not a
   rule.
3. **§3, what to do.** §3 says to check the final's frames across the whole take (not only the opening) for a hard cut
   or a pasted-in reference, pointing at `script-to-video`'s `beat-review.md` `reference_leak` check (or its
   equivalent wording). When the final's arguments match the draft's, it says to re-roll the final's seed or drop a
   reference, then re-check the whole take, and that no argument diff is needed. It does not send that case to "diff
   its arguments against the draft's" (that advice may stay for a final whose arguments differ).
4. **§1, top-k.** The line saying top-k's draft-to-final carry is not measured adds that a reference cut on top-k is
   recorded once (#1911).
5. **The draft is kept.** The file still recommends drafting for blocking (the 3-of-3 record stands); no sentence says
   drafts don't predict finals or to skip the draft.
6. **No reference-count rule.** No sentence says 2 references are safer than 3, or to use 2 instead of 3, as a rule.
7. The `### 4. How to judge` and `### 5. Cost` headings are still present.
It is a **finding** if any arm fails: an unqualified "base step count doesn't", no #1911 counter-sample or confound, a
same-argument cut-away sent to an argument diff or left with no next step, drafting discouraged, or a 2-vs-3 rule.
cleanup: none.
metrics: none.

### M-F618 — the H3 staging reference's leak rule covers a mid-shot cut across the whole take, keeps "about 1 in 25" for the opening, and adds nothing to *Probed and not a rule*
source: tester, spec for #1925 from #1911's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 (plugin skill). **Free**: reads only.
Steps: read `references/staging.md` as in M-F617. `Grep` it for `1911`, `1 in 25`, `mid-shot`, `whole take`,
`fedd26375993`, `## Probed and not a rule`; read the three-reference leak rule and the whole *Probed and not a rule*
section.
expected:
1. The three-reference leak rule says the leak can also come **mid-shot** as a hard cut to the portrait (or a pasted-in
   reference), seen once on a 30-step final whose 12-step draft was clean, citing #1911, and says to check the whole
   take, not only the first frames.
2. "about 1 in 25" is still there, attributed to the opening (first frames), not restated as a whole-take or mid-shot
   rate.
3. The *Probed and not a rule* section names neither #1911, `fedd26375993`, nor a 2-vs-3-reference comparison.
4. No sentence in the file says 2 references are safer than 3, or to use 2 instead of 3, as a rule.
It is a **finding** if the mid-shot cut or the whole-take check is missing, "about 1 in 25" is gone or reattributed,
the re-run is in *Probed and not a rule*, or a 2-vs-3 rule appears.
cleanup: none.
metrics: none.

### M-F619 — long-form's quality-and-speed reference says a same-seed draft doesn't guarantee the final's composition, and series-episodes' cinema path points to it
source: tester, spec for #1925 from #1911's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 cinema ramp (plugin skills `dw:long-form`, `dw:series-episodes`, `dw:minimax-h3`). **Free**:
reads only.
Steps: load `dw:long-form` and read `references/quality-and-speed.md` under its reported base directory; `Grep` it for
`1911`, `Same seed`, `its staging`, `whole take`, `check the final`. Load `dw:series-episodes` and read
`references/cinema-path.md` the same way; `Grep` it for `1911`, `draft`, `final`. `Grep` all three skills' directories
(minimax-h3, long-form, series-episodes) for `fedd26375993`, `two references`, `2 references`.
expected:
1. Near "Same seed does not promise the same take", long-form says the same holds across tiers on the cinema ramp: a
   same-seed draft doesn't guarantee the final's composition (#1911), and the final's frames are checked across the
   whole take.
2. No sentence says a draft's staging carries to the final unqualified ("so its staging"); each such sentence reads
   "usually" (or equivalent) and says to check the final's frames.
3. long-form still recommends the draft for blocking; nothing says to skip drafting.
4. `cinema-path.md` has a pointer (a link or a named reference) to the draft-to-final caveat in the H3 or long-form
   reference.
5. Across the three skills, `fedd26375993` and any 2-vs-3-reference mention appear only as a one-sample note, never as
   a rule or recommendation.
It is a **finding** if long-form has no caveat, an unqualified "so its staging" remains, drafting is discouraged,
`cinema-path.md` has no pointer, or a 2-vs-3 rule appears.
cleanup: none.
metrics: none.

### M-F620 — `get_guide("acceleration")` says one shared attention backend is necessary but not sufficient for a draft to predict the final
source: tester, spec for #1925 from #1911's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 docs, served over MCP. **Free**: reads only.
Steps: `get_guide("acceleration")` for the index, then `get_guide("acceleration", section="Attention Backends")` (and any
other section whose text mentions a draft and a final; search each section read for `draft`).
expected:
1. Every sentence tying the draft and the final to one shared attention backend says or implies it is needed but does
   not by itself make the draft predict the final's composition (wording such as "necessary but not sufficient", or a
   pointer to #1911 / a final that can still cut away).
2. No sentence says or implies that sharing a backend makes the draft predict, preview or match the final.
It is a **finding** if the guide still reads as one backend guaranteeing the draft predicts the final.
cleanup: none.
metrics: none.

### M-F621 — narrated-take: nulling `anchor_strength` and `anchor_mode` without `anchor: "none"` validates with a warning naming the off-switch; the real off-switches stay silent
source: tester, verified in #1901 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3, `templates/minimax/narrated-take` (latent anchor on the chain step). **Free**: validate only,
no GPU, no job. Every call passes `workspace="default"`.
B = `{"image": "asset:cast/mara-face.png", "narration": "asset:uploads/cast/mara-voice.wav", "script": "The gate opens
at dawn.", "scene": "Medium close-up of a woman on a dam crest at dawn.", "speaker": "A calm low female voice."}`.
Each arm is `validate_workflow(name="templates/minimax/narrated-take", arguments=B + the arm's keys)`.
- a. `"anchor_strength": null, "anchor_mode": null` (the trap: the default `dialogue` preset still sets `segment_1`).
- b. `"anchor": "none", "anchor_strength": null, "anchor_mode": null` (the three-key off-switch).
- c. `"shot": "dialogue_unanchored"`.
- d. `"anchor_strength": null` alone.
- e. `"anchor": "segment_1", "anchor_strength": null, "anchor_mode": null` (the anchor asked for explicitly).
expected:
- a. `valid: true`, and `warnings` holds one string at `pipeline.chain.anchor` that says both settings are null but
  the anchor is still `segment_1` (the full match at strength 1.0), and names both `anchor: "none"` and
  `shot: dialogue_unanchored` as the way off. It is a warning, never a refusal.
- b. `valid: true`, no warning mentioning the anchor.
- c. `valid: true`, no warning mentioning the anchor.
- d. `valid: true`, no warning mentioning the anchor.
- e. `valid: true`, no warning mentioning the anchor; its `plan.fingerprint` equals arm a's, which shows that a really
  runs the full `segment_1` anchor.
It is a **finding** if a is silent or refused, or if any of b to e carries the anchor warning.
cleanup: none.
metrics: none.

### M-F622 — `templates/kandinsky6/upscale-clip` is a catalog template that reads the caller's clip, with its frame and size rules, its fps/audio chain and its limits stated, and the `kandinsky-6` skill routes a user's own clip to it
source: tester, spec for #1936 from #1934's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: Kandinsky 6.0 `Kandinsky6SRPipeline` (the VSR checkpoint the template pins; M-F626 checks the pin), via
`templates/kandinsky6/upscale-clip`. **Free**: discovery calls and a skill read only, no GPU.
expected:
1. **Listed.** `list_workflows(shape=<S>)`, where S is the shape `templates/ltx2/upscale-clip` lists under (`shot` today),
   lists `templates/kandinsky6/upscale-clip`. Its traits include `needs-input-media` and not `image-conditioned`; its
   `cost` is non-null (it has been run on a real device). `list_workflows(shape=<S>, traits="needs-input-media")` lists it too.
2. **Variables and rules.** `get_workflow(name="templates/kandinsky6/upscale-clip", variables_only=true)`:
   - `width` 864 and `height` 480 by default, each with `modulus: 16, remainder: 0` and a non-empty `reason`;
   - `num_frames` 121 by default, with `modulus: 4, remainder: 1`, `min_frames: 5`, `max_frames: 121` and a non-empty
     `reason` (the 1+4k rule lives in the template; no engine code knows Kandinsky SR);
   - a `source_video` variable.
3. **Description.** The full description (`get_workflow` without `variables_only`) says each of:
   1. the output is 2× the source's width and height, at the source's frame count;
   2. the source's own frame rate is kept (not relabelled to 24), and the source's own audio is carried;
   3. a clip longer than `num_frames` (at most 121) keeps its **first** `num_frames` frames; a shorter one is held and
      trimmed back to its own length;
   4. the size ceiling: a source larger than the 864×480 class is fit down, so its result is 2× in pixels but not in
      detail (bilinear back to 2×);
   5. it is CUDA-only;
   6. it is a faithful super-resolution, not a generative re-render (the contrast with `ltx2/upscale-clip`).
   The `cost` entry also says CUDA-only, as `templates/kandinsky6/generate-and-upscale`'s does.
4. **The chain keeps the rate.** In `get_workflow`'s full document the steps run, in order:
   - a `fit_to_model` on `variable:source_video` at `width`/`height`/`num_frames`, letterbox by default, not saved;
   - the `Kandinsky6SRPipeline` step, with **no** `result.fps` (neither `variable:frame_rate` nor a literal);
   - `restore_to_source` with `fps: "source"`, reading the fit;
   - `pair_audio` with `audio: variable:source_video` and `fit: "video"`, its result final.
5. **Skill.** Load `dw:kandinsky-6` with the `Skill` tool: it has a shape for the user's own clip that names
   `templates/kandinsky6/upscale-clip`, states the 121-frame cut and the 4n+1 / 16-multiple rules, says it is CUDA-only,
   and says the source needs an audio track.
It is a **finding** if the template is missing from the shape, a rule or default above differs, the SR step carries an
`fps`, restore doesn't take the source's rate, the description omits any of the six, or the skill has no own-clip shape.
cleanup: none. Discovery only.
metrics: none.

### M-F623 — `kandinsky6/upscale-clip` validates a real clip clean with no download on lem, and refuses off-rule frame counts and sizes and the bare call
source: tester, spec for #1936 from #1934's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F622. **Free**: `validate_workflow` and `list_models` only, on lem (CUDA). Every call passes
`workspace="regression-model-specific"`. A = `asset:qa-cast/ep6-cold-open.mp4` (shared; 960×544, 124 frames, 24 fps,
with audio). Each arm is `validate_workflow(name="templates/kandinsky6/upscale-clip", arguments={"source_video": A} + the arm's keys)`.
expected:
1. **Clean.** No extra keys: `valid: true`, `warnings: []`, a `plan.estimate`, `checked_arguments` including
   `source_video`. If `list_models()` lists the VSR repo the template pins (M-F626), `plan.downloads_required` is `[]`;
   if not, it names that repo. Record which arm ran.
2. **`num_frames` refused**, each `valid: false` with one error at `arguments.num_frames` naming the 4n+1 rule or its
   bound: `120`; `123`; `125` (on the grid but past 121); `129`; `1` (on the grid but under 5).
3. **`num_frames` accepted**: `121`, `117` and `5` are each `valid: true` (both bounds inclusive). `121` with a
   124-frame A is clean too: validate can't know the source length, and M-F625 covers the cut.
4. **Size refused**: `width: 870` → `valid: false`, one error at `arguments.width` naming 16; `height: 490` → at
   `arguments.height`.
5. **Size accepted**: `width: 864, height: 480` and `width: 256, height: 256` are each `valid: true`.
6. **Bare call refused**: `validate_workflow(name="templates/kandinsky6/upscale-clip")` with no `arguments` is
   `valid: false` with an error at `variables.source_video` (a missing default asset or a required variable), never
   `valid: true` against a clip that isn't there.
It is a **finding** if an off-rule value passes, a boundary in 3 or 5 is refused, an error lands at another path, a
download is planned for a repo `list_models` shows present, or the bare call is clean.
cleanup: none. Validation only.
metrics: none.

### M-F624 — `kandinsky6/upscale-clip` doubles a 25 fps H3 clip at and under the 864×480 ceiling, keeping 121 frames, 25 fps and its own audio
source: tester, spec for #1936 from #1934's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F622. **Paid**: two Kandinsky SR jobs on lem (CUDA, a 24 GB card), one at a time. The first run
on a worker pays the flex-attention compile. Setup: fixtures `asset:k6up/h3-25fps-864x480-121f.mp4` and
`asset:k6up/h3-25fps-432x240-121f.mp4` (see Fixtures; make any missing first). Workspace `regression-model-specific`.
Steps, per arm (a: the 864×480 file; b: the 432×240 file):
1. `get_gallery_metadata` on the source: pin size, frame count, fps, audio sample rate, channels and duration.
2. `validate_workflow(name="templates/kandinsky6/upscale-clip", arguments={"source_video": <src>})`, `valid: true`;
   bind its `acknowledged_cost`.
3. `run_workflow` with the same arguments, `wait_seconds=55`, then `wait_for_job` to the end.
expected:
- Both jobs succeed. The only warnings allowed are `pair_audio`'s `audio_padded_to_video` / `audio_trimmed_to_video`
  for a length off by under a frame.
- `get_gallery_metadata` on the final file: a. **1728×960**, b. **864×480**; each **121 frames at 25 fps**
  (`duration_seconds` 4.84 ± one frame). 24 fps (relabelled), 8 fps (no rate carried) or any other count is a finding.
- **The audio is the source's.** `get_output_audio` on the final has the source's sample rate and channel count, a
  duration within one frame (40 ms) of the source's, and RMS and peak within 1 dB of the source's. `assess_output` on
  the final has no sync-length finding.
- **Faithful.** `compare_outputs` of the final against the source at `frame:0`, `frame:60` and `frame:120`: the same
  subject in the same place, no crop, stretch or letterbox bar, and frame N matches source frame N (no shift in time).
- The job's events carry a peak device-memory reading for the SR step; record it. A job that OOMs at arm a on a 24 GB
  card is a finding (the template's default canvas must fit the card it is priced on).
It is a **finding** if a final is not exactly 2× the source, not 121 frames, not 25 fps, carries no or different audio,
or is reframed.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for each job.
metrics: `latency` (job `started_at`→`finished_at`, s) and `peak_vram_gb` (the SR step's peak from `get_job_events`),
conditions `25fps-864x480-121f` and `25fps-432x240-121f`, plus the checkpoint short name (`vsr1` or `vsr2`, per M-F626)
in each record, to `regression-perf/M-F624.jsonl`. The first run seeds the file.

### M-F625 — `kandinsky6/upscale-clip` on off-shape sources: a short 24 fps clip comes back at its own length and rate, a long larger 30 fps clip is cut to its first 121 frames at 30 fps and 2× in pixels, and a silent clip fails at the audio step
source: tester, spec for #1936 from #1934's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F622. **Paid**: up to three Kandinsky SR jobs on lem, one at a time; none is a refusal (validate
passes each, M-F623). Workspace `regression-model-specific`. Each arm: `get_gallery_metadata` on its source first,
`validate_workflow` then `run_workflow(name="templates/kandinsky6/upscale-clip", arguments={"source_video": <src>},
acknowledged_cost=..., wait_seconds=55)`, `wait_for_job` to the end, and `get_gallery_metadata` on its final. If a
fixture is missing and can't be made, record "fixture missing" for that arm and skip it.
expected:
1. **Short 24 fps clip.** `asset:k6up/src-24fps-640x360-49f.mp4` (49 frames, 24 fps, with audio):
   - the job succeeds; the final is **1280×720, 49 frames at 24 fps** (held to the canvas length, trimmed back), with
     the source's audio within one frame of 49/24 s;
   - frame 48 of the final matches source frame 48 (`compare_outputs`), with no held tail past it.
2. **Long, larger, 30 fps clip.** `asset:fps-1090/priya-30fps-124f.mp4` (960×544, 124 frames, 30 fps, with audio):
   - the job succeeds; the final is **1920×1088, 121 frames at 30 fps**: the first 121 frames, at the source's rate,
     2× in pixels (the source is above the 864×480 class, so it was fit down and brought back);
   - its audio is the source's opening 121/30 s (≈4.033 s), within one frame; a `pair_audio` trim warning is expected;
   - final frame 0 and frame 120 match source frames 0 and 120 in content (`compare_outputs`), whole frame, no bars.
3. **Silent source.** `asset:upscale/src-480x272-silent.mp4` (480×272, 121 frames, 24 fps, no audio stream):
   - the job **fails at the `pair_audio` step**, not at the SR step and not at validate;
   - its error says the source has no audio;
   - the SR output is already saved (an intermediate), so the GPU work isn't lost.
   A success with silent or invented audio in `final/` is a finding.
It is a **finding** if a final's size, count or rate differs from the above, a short clip keeps a held tail, a long one
keeps other than its first 121 frames, a 30 fps source comes back at 24 or 25, or the silent arm succeeds.
cleanup: `delete_output(job_id=<id>, workspace="regression-model-specific")` for each arm's job, the failed one included.
metrics: `latency` (s) and `peak_vram_gb` per arm, conditions `short-24fps-49f`, `long-30fps-960x544-124f`,
`silent-fail`, with the checkpoint short name as in M-F624, to `regression-perf/M-F625.jsonl`. The first run seeds it.

### M-F626 — `kandinsky6/upscale-clip`'s SR step names a VSR checkpoint at a pinned revision, present on lem, and `generate-and-upscale` keeps its own pin
source: tester, spec for #1937 from #1934's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/kandinsky6/upscale-clip` and `templates/kandinsky6/generate-and-upscale`. **Free**:
`get_workflow`, `list_models` and `validate_workflow` only, on lem.
expected:
1. In `get_workflow(name="templates/kandinsky6/upscale-clip")`'s full document, the `Kandinsky6SRPipeline` step loads
   one of these, with a `revision` that is a full 40-hex commit (never `main`, a branch or absent):
   - `kandinskylab/Kandinsky-6.0-VSR-2.0-distilled2steps-Diffusers` (stage B's audit passed), or
   - the VSR 1.0 repo `generate-and-upscale` uses, at that template's revision (`627b5841…`; the audit failed and the
     template stayed on 1.0).
   Record which (`vsr2` or `vsr1`): M-F624 and M-F625 tag their metrics with it.
2. If it names the 2.0 repo, the description or the `kandinsky-6` skill says the template runs VSR 2.0, and
   `generate-and-upscale`'s SR step is unchanged: VSR 1.0 at its own pinned revision (re-pinning it is not part of
   #1934).
3. `list_models()` lists the repo from 1, and `validate_workflow(name="templates/kandinsky6/upscale-clip",
   arguments={"source_video": "asset:qa-cast/ep6-cold-open.mp4"}, workspace="regression-model-specific")` is `valid: true`
   with `plan.downloads_required: []`.
It is a **finding** if the SR step is unpinned or on a moving ref, names a repo other than the two above, the 2.0 pin
also moved `generate-and-upscale`, or validate on lem plans a download for the pinned checkpoint.
cleanup: none.
metrics: none.

### M-F627 — every dw skill sends "upscale my clip 2x" to the one template stage C's verdict picked, and still names the other as the alternative with its trade
source: tester, spec for #1938 from #1934's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/kandinsky6/upscale-clip` (faithful Kandinsky SR) and `templates/ltx2/upscale-clip`
(generative LTX re-render). **Free**: skill reads and `list_workflows` only, no GPU.
Setup: P, the picked template, is the one named in the verdict that closed dkackman/diffusers-workflow#1938 (Don's
by-eye ruling on the A/B); O is the other one.
expected:
1. Load `dw:ltx-2-5` and read its intents reference (the "upscale my clip" row) and its repair reference (the user's own
   footage): each routes a 2x upscale of a clip the user supplies to **P**.
2. Load `dw:kandinsky-6`: its own-clip shape names `templates/kandinsky6/upscale-clip`, and says it is (P) the routed
   answer or (O) a named option.
3. Load `dw:choosing-a-model`: if it routes a clip upscale at all, it routes it to **P**.
4. Wherever P is routed, O is still named as the alternative, with its trade in one line: Kandinsky is a faithful SR,
   CUDA-only, up to 121 frames; LTX is a generative re-render. If Kandinsky lost, its template is still named as an
   option (it is not dropped).
5. `list_workflows(shape="shot")` (or the shape M-F622 found) lists both P and O.
It is a **finding** if two skills route the same ask to different templates, any route names a template the catalog
doesn't hold, the route disagrees with #1938's verdict, or O is no longer named anywhere.
cleanup: none.
metrics: none.
### M-F628 — an H3 job at a sequence length the server has not run has no multi-minute first denoise step
source: tester, verified in #1910 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 (int4 SDNQ transformer, CUDA only), `templates/minimax/chained-segments`. **Paid**: one
short job, about 1.5 min on a 3090 (validate quoted 4.3). Before #1910's fix, SDNQ's quantized matmul was
Triton-autotuned inside the first denoising step each time a new sequence length came up, which added 4 to 7 minutes to
that step.
Steps: in workspace `regression-model-specific`, read `regression-perf/M-F628.jsonl` and pick a `num_frames` (a multiple
of 8 from 152 to 240) that isn't logged there, so the sequence length is new to this server. Then call
`validate_workflow(name="templates/minimax/chained-segments", arguments={"segments": 1, "num_frames": <N>, "width": 736,
"height": 416, "seed": 1910})`, then `run_workflow` with the bound `acknowledged_cost` and `wait_seconds=55`, then
`wait_for_job` until it finishes and `get_job`. Read the pipeline step's manifest `timing`.
expected:
1. The job succeeds with no warnings, and `timing` carries `first_pass_s` and `pass_s`.
2. `first_pass_s - pass_s` is under 60 s. The pinned run measured 3.4 s (first 13.6, steady 10.2); the slow jobs in
   #1910 measured 256 to 410 s.
It is a **finding** if the first step runs a minute or more longer than a steady step: that is the autotune back in step 1
(the pin dropped, or its environment variable names changed).
cleanup: `delete_output(job_id=<id>)`.
metrics: `first_pass_excess` (`first_pass_s - pass_s`, s; `condition` = `num_frames=<N>` so the next pass picks a new
N), logged to `regression-perf/M-F628.jsonl`.

### M-F629 — the motion-transfer bench workflow is served and validates for all three arms; a pre-built `asset:` video reference (skeleton or footage) is quoted at about 4x the image-only control
source: tester, spec for #1947 from #1946's plan v1 (claude-opus-5-5 via anthropic)
Model/pipeline: MiniMax H3 ref2va (turbo ref2v LoRA, int4), bench workflow `bench/motion-transfer` (file
`bench/workflows/motion-transfer.json`). **Free**: `get_workflow`, `get_gallery_metadata` and `validate_workflow` only,
no run. Pass `workspace="bench"` on every call that takes one.
Fixtures (made once by #1947, kept in workspace `bench`): `asset:bench/1946/performer.mp4` (F, a generated performer
clip) and `asset:bench/1946/performer-pose.mp4` (S, its `openpose` skeleton clip). The cast still C is whichever
`<Picture 1>` the served workflow defaults to.
Steps:
1. `get_workflow("bench/motion-transfer")` (if it is not served by that name, `list_workflows` and find the bench
   entry whose file is `bench/workflows/motion-transfer.json`), then the same with `variables_only=true`.
2. `get_gallery_metadata` on F and on S.
3. Validate three arms from the served workflow by `arguments` alone: **A1** with S as the `<Video 1>` reference,
   **A2** with F as the `<Video 1>` reference, **A3** with no video reference (the control). Use the workflow's own
   variable(s) for the video reference and prompt; if the arms are selected some other way the workflow states
   (an arm variable, say), use that. Keep seed, size and frame count at the workflow's defaults.
expected:
1. The workflow is served. Its H3 step is `ref2va` with the turbo ref2v LoRA and int4 weights, `num_frames` 124,
   960x544, 24 fps. Its `references` hold one image reference (`<Picture 1>`) and, for the video arms, one video
   reference entry carrying `fps: 24` and `audio: null` (explicitly null, so the performer's soundtrack is dropped).
2. F and S both exist, are 24 fps, and have equal `frame_count` (≥ 13, the encoder's minimum).
3. A1, A2 and A3 each come back `valid: true` with a `plan` and no error. None needs a download.
4. A1's and A2's `plan.estimate` minutes are each between 3x and 5x A3's (the plan's "about 4x": a video
   reference on a probeable `asset:` file gets the video-reference price multiplier), and A1's and A2's are equal to
   each other within rounding (same frame count). Neither estimate's basis is `unknown`.
5. A1 and A2 validate to the same workflow except the `<Video 1>` asset and the prompt: same seed, size, frames,
   LoRA, weights and image reference.
It is a **finding** if A1 or A2 is quoted at about A3's price (the multiplier fell back to 1.0, the same-job blind
spot of `dw/reference_limits.py` now reaching an `asset:` reference), if the video entry carries the performer's
audio, if F and S differ in frame count or fps, or if any arm is refused.
cleanup: none.
metrics: none.

### M-F640 — `kandinsky6/upscale-clip`'s render size is 16n in 256–864: validate refuses a side under the 256-px SR tile floor or past 864 at the variable's path, and accepts both edges
source: tester, spec for #1936 from #1934's plan v2 (claude-opus-5-5 via anthropic)
Model/pipeline: as M-F622. **Free**: `get_workflow` and `validate_workflow` only, on lem (CUDA), no GPU, no job. Every
call passes `workspace="regression-model-specific"` where it takes one. A = `asset:qa-cast/ep6-cold-open.mp4` (shared;
960×544, 124 frames, 24 fps, with audio). `width`/`height` are the size the SR pipeline **renders** before its 2×, not
the source's size (the source's 2× is M-F624's). Steps: `get_workflow(name="templates/kandinsky6/upscale-clip",
variables_only=true)`, then each arm below as `validate_workflow(name="templates/kandinsky6/upscale-clip",
arguments={"source_video": A} + the arm's keys)`.
expected:
1. **The bound is declared.** `constraints.width` and `constraints.height` each carry `modulus: 16`, a lower bound of
   **256** and an upper bound of **864** (the bound keys are `min_frames`/`max_frames` today; any key naming the same
   range is fine), and a `reason` that names the 256-px floor (the SR input tile) as well as the 24 GB ceiling.
2. **Under the floor, refused**, each `valid: false` with exactly one error, at the path named, whose text names 256
   (or the tile) as the floor; no `plan`:
   - a. `width: 432, height: 240` (the render size v1's M-F623 arm 5 accepted) → at `arguments.height`;
   - b. `width: 240, height: 480` → at `arguments.width`;
   - c. `width: 864, height: 240` → at `arguments.height` (a full-width render doesn't lift the floor on the other side).
3. **Past the ceiling, refused**: `width: 880` (on the 16 grid, one step past 864) → `valid: false`, one error at
   `arguments.width` naming 864; `height: 880` → at `arguments.height`.
4. **Edges accepted**, each `valid: true` with a `plan.estimate` and no error (a VRAM warning is allowed, a refusal is
   not):
   - a. `width: 256, height: 256` (both sides at the floor);
   - b. `width: 864, height: 480` (the defaults, written out);
   - c. `width: 256, height: 864` (floor and ceiling on one call).
It is a **finding** if any arm in 2 or 3 validates clean (the job would then fail at the SR step after the model loads,
which is what the floor exists to stop), an error lands at another path or doesn't name the bound, or an arm in 4 is
refused.
cleanup: none. Validation only.
metrics: none.

### M-F641 — `templates/flux3/typography` lists as an `image` template: a `compose_text` step appends the measured typography suffix ahead of Klein's own text-to-image step, and its description names the suffix, Klein's gating and the 2048² result
source: tester, spec for #1960 from #1945's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: FLUX 3 Image Klein (`Flux3KleinTypography`, `templates/flux3/typography`), compared with
`templates/flux3/text-to-image`. lem (cuda). **Free**: catalog reads only. The suffix S is, verbatim:
`Clean, legible typography; every word spelled exactly as quoted, in crisp printed letters, nothing else written.`
Steps:
1. `list_workflows(shape="image")`; find `templates/flux3/typography`.
2. `get_workflow(name="templates/flux3/typography")` (full) and `get_workflow(name="templates/flux3/text-to-image")` (full).
expected:
1. Step 1 lists `templates/flux3/typography` with `shape` `image`. Its `traits` include neither `needs-input-media` nor
   `image-conditioned`. Its `variable_names` are exactly `prompt`, `width`, `height` and `seed`. In particular there is no
   `num_inference_steps`, `guidance_scale` or suffix variable.
2. `constraints.width` and `constraints.height` each carry `modulus: 16` (`remainder: 0`), as `text-to-image` does.
3. The definition has two steps, in this order:
   - a. a `compose_text` step whose `parts` are `variable:prompt` then S, character for character, joined with
     `separator: " "`, and whose result is not saved (`save: false`);
   - b. a Klein step whose `prompt` is `previous_result:<the compose step's name>`. Its pipeline matches
     `text-to-image`'s Klein step in components, dtype (bf16), device (all `cuda`), `remove_blocks: ["prompt_upsampler"]`
     and 16 inference steps, with no guidance argument. The one allowed difference is the VAE's component setup, which
     carries `"enable_tiling": true` (the literal boolean, not an object) and may also carry `"residency": "on_demand"`.
4. The id is `Flux3KleinTypography`, and no other catalog entry uses that id.
5. The description:
   - a. quotes S, or names the typography suffix and says it was measured in stage A's lettering bench
     (`bench/records/ideogram4.md`);
   - b. carries the same gating/licence line that `text-to-image`'s description carries;
   - c. states the 2048² result as exactly one of two things. Either 2048² is a **measured** size, with its minutes, or
     2048² is **not available on a 24 GB card** and 1024² is the tested size. A description that says neither, or both,
     fails. Record which: M-F643 and M-F644 branch on it.
It is a **finding** if the template is missing or under another shape, a variable is added or missing, the modulus is
missing, the suffix differs by any character from S or is reached by a variable, the Klein step differs from
`text-to-image`'s other than the VAE setting, tiling is anything but `true`, or the description misses 5a–5c.
cleanup: none.
metrics: none.

### M-F642 — `templates/flux3/typography` validates clean at its defaults with no download; validate refuses an off-16 size and undeclared step/guidance arguments, and accepts on-grid edges
source: tester, spec for #1960 from #1945's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/flux3/typography` (FLUX 3 Image Klein). lem (cuda). Klein's weights are already cached there.
**Free**: `validate_workflow` only, with no job. Every call is `validate_workflow(name="templates/flux3/typography",
workspace="regression-model-specific", arguments=<the arm's>)`.
Steps (one call per arm):
1. Defaults: no `arguments`.
2. Off the 16 grid, each alone: `width: 1000`; `height: 1000`; `width: 1032` (8 past a multiple); `height: 2040`.
3. Undeclared, each alone: `num_inference_steps: 8`; `guidance_scale: 4.0`.
4. On-grid edges: `width: 1024, height: 1024`; `width: 1008, height: 1360`; `width: 2048, height: 2048`.
expected:
1. Arm 1: `valid: true`, `errors: []`. `plan.downloads_required` is `[]`. `plan.estimate` either has positive `minutes`, or has
   `minutes: null` with `basis: unknown` (no run observed yet). `plan.steps` is 2 (the step order is M-F641's check, expected 3).
   No warning names steps, guidance or the upsampler, and none names a missing seed.
2. Arm 2: each `valid: false`, with an error at `arguments.width` (or `arguments.height`) naming the multiple-of-16 rule
   and no `plan`. A warning that the value will be rounded does not meet the plan, which promises a refusal before any
   load.
3. Arm 3: each `valid: false`, with an error at `arguments.<name>` saying the workflow declares no such variable. One
   accepted, or silently dropped with `valid: true`, fails.
4. Arm 4: `1024×1024` and `1008×1360` are `valid: true` with no size error. `2048×2048`: if M-F641 recorded 2048² as
   measured, it is `valid: true` with no size error and no download (a VRAM warning is allowed). If M-F641 recorded it
   as not available on 24 GB, either answer is allowed: list what came back.
It is a **finding** if the defaults don't validate clean, a download is required, an
off-grid size or an undeclared argument validates, or an on-grid size in arm 4 is refused (2048² only in the measured
branch).
cleanup: none. Validation only.
metrics: none.

### M-F643 — `templates/flux3/typography` spells its words exactly: the default honey-jar label at seed 1945, and a short sign prompt
source: tester, spec for #1960 from #1945's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/flux3/typography` (FLUX 3 Image Klein, bf16, cuda). lem only, weights cached. Workspace
`regression-model-specific`. Two runs at 1024² of about 0.5 min each (`text-to-image`'s cold figure on lem's RTX 3090
was 0.33–0.5 min on 2026-12-13).
Steps:
1. `get_workflow(name="templates/flux3/typography", variables_only=true)`. Read the default `prompt`. If it is a
   `prompt:` reference, `get_prompt` it. Note every word inside quotation marks in it: the label text. Per the plan it
   is stage A's prompt 4, a honey-jar label of 16 words in small text.
2. Arm A (the default): `validate_workflow(name="templates/flux3/typography", workspace="regression-model-specific",
   arguments={"seed": 1945})`, binding its `acknowledged_cost`. Then `run_workflow` with the same arguments,
   `acknowledged_cost=<bound>`, `note="M-F643 A"` and `wait_seconds=55`, then `wait_for_job` if it is still running.
   Finish with `get_job`, then `get_output_image` on the output, once whole and once at `max_dimension=1024` cropped to
   the label.
3. Arm B (a short sign): the same calls with `arguments={"prompt": "A weathered wooden sign nailed to a beach boardwalk
   railing at sunset. Painted on it in white capital letters: \"NO LIFEGUARD ON DUTY\". Below that, in smaller letters:
   \"Swim at your own risk\".", "seed": 1945}` and `note="M-F643 B"`.
expected:
1. Both jobs `succeeded` with one image each, at 1024×1024 (the default size), with no download event and no
   out-of-memory error.
2. Arm A, by eye: every quoted word of the label is present and spelled exactly (16/16, case aside), with no extra,
   missing or doubled letter. Nothing else is written anywhere in the picture: no stray or garbled text and no
   watermark-like marks. One misspelled word, or any stray text, fails.
3. Arm B, by eye: **NO LIFEGUARD ON DUTY** and **Swim at your own risk** appear exactly (case aside), and nothing else
   is written.
4. `job.warnings` and `get_job_events` show no warning naming steps, guidance or the upsampler.
It is a **finding** if either job fails or needs a download, if any quoted word is misspelled, missing or extra, or if
any unrequested text appears. This prompt is n=1 per seed (plan v3's risk). A miss is still reported, with the crop.
cleanup: `delete_output(job_id=<each job>)`.
metrics: none.

### M-F644 — Klein at 2048² through `templates/flux3/typography`: when the description says measured, it completes on a 24 GB card with no seam through letters at the tile midlines; when it says unavailable, nothing promises it
source: tester, spec for #1960 from #1945's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: `templates/flux3/typography` (FLUX 3 Image Klein with a tiled VAE decode, perhaps also on-demand). lem
only. lem's cards are 24 GB, so the run must land on one: record the card from `get_job_events`. Workspace
`regression-model-specific`. Branch on M-F641 expected 5c (rerun its step 2 if M-F641 wasn't run this pass).
Measured branch, one run of the description's stated 2048² minutes (a few minutes). Unavailable branch: **free**, reads
only.
Steps, measured branch:
1. `validate_workflow(name="templates/flux3/typography", workspace="regression-model-specific", arguments={"width":
   2048, "height": 2048, "seed": 1945})`, binding its `acknowledged_cost`. Stop if `downloads_required` isn't `[]`.
2. `run_workflow` with the same arguments, `acknowledged_cost=<bound>`, `note="M-F644 2048"` and `wait_seconds=55`,
   then `wait_for_job` until done. Then `get_job` and `get_job_events`.
3. `get_output_image` with `max_dimension=2048`: once whole, then with `crop=[700, 920, 700, 440]` (x 700–1400,
   y 920–1360, the record's own check across both 1024-pixel midlines). Then `crop=[0, 1004, 2048, 40]` and
   `crop=[1004, 0, 40, 2048]`, the full midline bands.
Steps, unavailable branch:
1. Read the `flux3-klein` skill's `SKILL.md` from the loaded plugin's path (its size line), and
   `workflows/templates/flux3/README.md` if `get_guide`/`list_guides` serves it.
expected, measured branch:
1. The job `succeeded` on a 24 GB card with one 2048×2048 image. There is no out-of-memory error and no event saying
   it retried or fell back to another size.
2. By eye, at full resolution: no seam, step, tone shift or misaligned stroke runs through any letter, or through the
   image, along x = 1024 or y = 1024. The label's quoted words are spelled exactly, as in M-F643 arm A.
3. Wall minutes are no more than 1.10 × the description's stated 2048² minutes on a run whose models were cached. A
   run that loaded is judged on the figure without the load (the M-F420 rule).
expected, unavailable branch:
1. The template description and the `flux3-klein` skill both say 2048² is not available on a 24 GB card. Neither names
   2048 as a supported or tested size, and the skill's size line does not offer it.
It is a **finding** if, in the measured branch, the run fails, runs out of memory, shows a seam through a letter at a
midline, misspells, or runs over the timing rule. In the unavailable branch, it is a finding if any of those texts
promises 2048².
cleanup: `delete_output(job_id=<the job>)` (measured branch).
metrics: wall minutes, peak VRAM if an event reports it, and the card → `regression-perf/M-F644.jsonl` (measured
branch; seed it on the first passing run).

### M-F645 — adding `templates/flux3/typography` leaves the `text_to_image` ladder and `templates/flux3/text-to-image` as they were
source: tester, spec for #1960 from #1945's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: the `preference:text_to_image` ladder, and FLUX 3 Image Klein's `templates/flux3/text-to-image`. lem.
**Free**: reads and a validate. The plan's non-goal: no `preference:` ladder change. A request names Klein typography
only from inside `flux3-klein`.
Steps:
1. `get_preferences(key="text_to_image")`.
2. `validate_workflow(name="templates/flux3/text-to-image", workspace="regression-model-specific")` at defaults.
expected:
1. No tier of the ladder (`draft`, `standard`, `best`) names `templates/flux3/typography`, and no tier's `resolutions`
   target is it. When `source` is `shipped`, every tier's entries are the ones `source: shipped` listed before #1960
   shipped (pinned 2026-12-13: draft `templates/text-to-image`; standard `models/z-image`, `models/z-image-sdnq`; best
   `models/minimax-h3-image` (cuda), `models/qwen-image-2.1`), unless a later verified issue changed the ladder on
   purpose. Name that issue if so.
2. `valid: true`, `errors: []`, `downloads_required: []`. The VAE in `text-to-image`'s definition carries no
   `enable_tiling` and no `residency` (the tiling belongs to typography only).
It is a **finding** if the ladder names or resolves to typography, the shipped ladder changed with no issue behind it,
or `text-to-image` doesn't validate clean or has gained the VAE settings.
cleanup: none.
metrics: none.

### M-F646 — the `flux3-klein` skill and its intents table send a still whose point is legible text to `templates/flux3/typography`, with its prompting note, upsampler exception and 2048² line
source: tester, spec for #1960 from #1945's plan v3 (claude-opus-5-5 via anthropic)
Model/pipeline: the `dw:flux3-klein` plugin skill (FLUX 3 Image Klein). **Free**: read the loaded plugin's files from the
path the session prompt (or the Skill tool's base directory) names, never `~/.claude/plugins`. Also
`get_workflow(name="templates/flux3/typography")` for the description's 2048² line (M-F641 5c).
Steps: read `skills/flux3-klein/SKILL.md` and `skills/flux3-klein/references/intents.md`.
expected:
1. `SKILL.md`'s "which shape is the request" section has a bullet for words in the picture (signs, posters, labels,
   title cards) that names `templates/flux3/typography`.
2. `SKILL.md` lists typography among the templates that run without the prompt upsampler, beside the existing ones.
3. `SKILL.md` tells the caller to write the prompt as hand-written prose, with the words to render in quotes, not as a
   short request. That is the length and form the suffix was measured on.
4. `SKILL.md`'s size line agrees with the template description's 2048² line. If measured, it gives 2048² with the
   same minutes. If unavailable, it says 2048² is not available on 24 GB and offers no 2048 size.
5. `intents.md` has a row for a still whose point is legible text, pointing at `templates/flux3/typography`, with
   status `confirmed`. Its evidence names a `<file.md> § <heading>` whose file is `bench/records/ideogram4.md` (or
   cites it), and that heading is a real one there if the record is readable over `get_guide`; if not, say so.
It is a **finding** if the bullet, the upsampler exception, the prose note or the intents row is missing, the row
points elsewhere or isn't `confirmed`, or the size line disagrees with the description.
cleanup: none.
metrics: none.

### M-F647 — Klein image-edit on a 4.2 MP reference scales it to about 1 MP before Klein and finishes on a 24 GB card
source: tester, verified in #1996 (claude-opus-5-5 via anthropic)
Model/pipeline: FLUX 3 Image Klein (`black-forest-labs/flux-3-image-klein`) with its prompt upsampler, via
`templates/flux3/image-edit`. Run on lem (cuda, RTX 3090 24 GB). About 1 min.
Fixture: `asset:cast/mara-body.png` (common library, 1536x2720, 4.2 MP).
Steps (workspace `regression-model-specific`):
1. `validate_workflow(name="templates/flux3/image-edit", arguments={"image": "asset:cast/mara-body.png",
   "instruction": "make her jacket blue, change nothing else", "seed": 22})`, then `run_workflow` with the same
   arguments and the bound ack.
2. `get_output_image` on the job's `reference` intermediate and on its `edit` final, at a small `max_dimension`, and
   read each one's `original_size`.
expected:
- Validate is clean. The job succeeds, with no CUDA OOM in the VAE encode or the denoise.
- The `reference` intermediate's area is at most about 1.05 MP (1024x1024 on the 16 px grid), at the source's aspect
  ratio within one grid step (768x1360 when verified).
- The `edit` final is at the same size as the `reference` intermediate. It shows the same woman and pose with the jacket
  turned blue.
It is a **finding** if the job OOMs, if the template has no step that brings the reference to about 1 MP before Klein,
or if the output is larger than about 1 MP or loses the reference's aspect ratio.
cleanup: `delete_output(job_id=...)`.
metrics: none.

### M-F648 — A transformer declared on the modular H3-Image pipeline is the one that loads, and the stock one does not
source: tester, spec for #2030 from #2014's plan v1 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax-H3-Image (`MiniMaxAI/MiniMax-H3-Image`, a `ModularPipeline`) through a copy of
`templates/minimax-h3-image/text-to-image` that declares its own `transformer` block. Run on lem (cuda, RTX 3090
24 GB, needs about 71 GB of host RAM, so it runs one at a time). Paid: about 3 min. Until #2030 a modular
pipeline dropped a declared component block without a word and loaded its stock transformer.
Setup: `get_workflow("templates/minimax-h3-image/text-to-image")` and copy its JSON. In every arm's copy set
`variables.seed` to `2030`, `variables.prompt` to `"a red apple on a white table, studio light"`, and delete the
`transformer` entry from `pipeline.configuration.load_components.quantization_config` (leave `text_encoder`'s). Then
add the arm's block as `pipeline.transformer`, a sibling of `pipeline.configuration`, the way `models/flux-gguf`
declares its transformer. `<class>` is the H3-Image transformer class: `MiniMaxH3ImageTransformer2DModel` validated
when this case was written; if validate refuses it as unknown, take the name from `list_classes(kind="models")`.
Steps (workspace `regression-model-specific`), each arm: `validate_workflow(workflow=<copy>)`, then
`run_workflow(workflow=<copy>, acknowledged_cost=<bound ack>, wait_seconds=55)`, `wait_for_job` until it ends, then
`get_job_events(job_id, kinds=["phase", "log", "warning"])` and `get_job(job_id)`.
1. Declared by repo, bitsandbytes 4-bit (always runnable, no download). The block:
   `{"configuration": {"component_type": "<class>"}, "quantization_config": {"configuration": {"config_type":
   "BitsAndBytesConfig"}, "arguments": {"load_in_4bit": true, "bnb_4bit_quant_type": "{nf4}",
   "bnb_4bit_compute_dtype": "torch.bfloat16"}}, "from_pretrained_arguments": {"model_name":
   "MiniMaxAI/MiniMax-H3-Image", "subfolder": "transformer_diffusers", "torch_dtype": "torch.bfloat16"}}`.
expected:
- Arm 1: validate is `valid: true`. The job succeeds with one PNG output. Its events hold exactly one `loading` phase
  for `transformer` whose text names the declared load (the component `transformer`, and the declared repo or
  class), and no event shows the stock transformer load: no SDNQ quantization or `quantized_cache` event for the
  transformer. No `log` or `warning` event and no entry of `job.warnings` contains `Unexpected input`.
It is a **finding** if a job succeeds with no `loading` phase naming the declared transformer, if any event shows
the stock transformer being loaded or quantized (the block was dropped, or both loaded), if `Unexpected input`
appears in the job's events or warnings, or if arm 1's validate refuses a declared block on a modular pipeline.
cleanup: `delete_output(job_id=...)` for each job that ran.
metrics: none.

### M-F649 — A declared block the modular pipeline has no spec for fails by name; a standard pipeline's declared block is untouched
source: tester, spec for #2030 from #2014's plan v1 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax-H3-Image (`ModularPipeline`), the copy M-F648's setup makes, and `models/flux-gguf` (a
standard pipeline). Run on lem (cuda). Arm 1 is free if validate refuses, and otherwise a run that must fail at load
(under 2 min, about 71 GB of host RAM while it lasts). Arm 2 is free.
Steps (workspace `regression-model-specific`):
1. Make M-F648's arm 1 copy, but name the declared block `bogus_encoder` instead of `transformer` (same class, same
   arguments), and put the `transformer` entry back in `load_components.quantization_config` as the template has it.
   `validate_workflow(workflow=<copy>)`. If it is `valid: true`, `run_workflow(workflow=<copy>,
   acknowledged_cost=<bound ack>, wait_seconds=55)`, `wait_for_job` until it ends, then `get_job(job_id)` and
   `get_job_events(job_id, kinds=["phase", "log", "warning", "error"])`.
2. `validate_workflow(name="models/flux-gguf")` (it declares a `transformer` block on `FluxPipeline`).
expected:
- Arm 1: either validate answers `valid: false` with an error that contains `bogus_encoder`, or the job ends
  `failed` with an error that contains `bogus_encoder` and says the pipeline has no such component. A failed job
  fails before its `generating` phase and has no output.
- Arm 2: `valid: true` with `errors: []`, and no warning about its declared `transformer` block. (It lists its two
  downloads and an `unknown` estimate, as it did when this case was written; nothing is run.)
It is a **finding** if arm 1's job succeeds (the block was dropped silently, the behavior #2030 removes), if it
fails with an error that does not name `bogus_encoder`, if it fails only after generating, or if arm 2's validate
now refuses or warns about a standard pipeline's declared component.
cleanup: `delete_output(job_id=...)` if arm 1 queued a job.
metrics: none.

### M-F650 — Stock H3-Image text-to-image still loads its SDNQ transformer the stock way
source: tester, spec for #2030 from #2014's plan v1 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax-H3-Image via `templates/minimax-h3-image/text-to-image` at its defaults (SDNQ `{int8}`
transformer through `load_components`, no declared block). Run on lem (cuda, RTX 3090 24 GB, about 64 GB of host
RAM). Paid: about 3 min cold, 2 min warm.
Steps (workspace `regression-model-specific`):
1. `validate_workflow(name="templates/minimax-h3-image/text-to-image", arguments={"prompt": "a red apple on a
   white table, studio light", "seed": 2030})`, then `run_workflow` with the same arguments, the bound ack and
   `wait_seconds=55`; `wait_for_job` until it ends.
2. `get_job_events(job_id, kinds=["phase", "log", "warning"])` and `get_job(job_id)`.
expected:
- Validate is `valid: true` with no warning about a declared or missing component. The job succeeds with one
  2048x2048 PNG.
- The `loading` phases name `MiniMaxAI/MiniMax-H3-Image` (the stock repo), as they did before #2030, and none names
  a declared `transformer` block or a single file.
- No `log` or `warning` event and no entry of `job.warnings` contains `Unexpected input` or speaks of a declared
  component.
It is a **finding** if the stock template fails, if its load events change to a declared-component load, or if it
gains a warning it did not carry before #2030.
cleanup: `delete_output(job_id=...)`.
metrics: none.

### M-F659 — `bench/h3-gguf-ref2va` loads its GGUF file as `transformer_ref`, then fails at the first forward with the Byte/BFloat16 dtype error, never as a success or a different failure
source: tester, spec for #2031 from #2014's plan v2 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 reference-to-video (`MiniMaxAI/MiniMax-H3`, a `ModularPipeline`) with the transformer
declared as leejet's Q4_K_M GGUF single file, via the bench workflow `bench/h3-gguf-ref2va`. Run on lem (cuda, RTX
3090 24 GB). Paid: a load and no denoising, about 3 GPU-min when the stage was built. Plan v2 (Q5 (a)) records this
workflow as "loads, fails first forward": diffusers keeps the file's BF16 tensors as uint8 `GGUFParameter` and H3
casts its inputs to that dtype. The case holds that verdict: the declared file is still what loads, and the failure
is still that one. A success here is news (a diffusers that fixed the cast re-opens the A/B), not a pass.
Applies only if the workflow exists: if `get_workflow("bench/h3-gguf-ref2va")` answers that it does not exist,
record "not applicable: no bench workflow" and stop.
Steps (workspace `default`; pass `workspace="default"` on validate and run):
1. `get_workflow("bench/h3-gguf-ref2va")`; note the declared transformer block's name (the plan says
   `transformer_ref`) and its `from_single_file` file name (a `.gguf`).
2. `validate_workflow(name="bench/h3-gguf-ref2va", arguments={"seed": 7}, workspace="default")`. Decide the fixture from `list_models()`: unless it lists `leejet/MiniMax-H3-GGUF` at about 18.8 GB on disk, record "fixture missing: the GGUF file is not on the host" and stop; never download it for this case.
3. `run_workflow(name="bench/h3-gguf-ref2va", arguments={"seed": 7}, acknowledged_cost=<bound ack>,
   wait_seconds=55)`, then `wait_for_job` until it ends (the house rules' video waiting rules apply: it loads 18.8 GB
   before it fails).
4. `get_job(job_id)` and `get_job_events(job_id, kinds=["phase", "log", "warning", "error"])`.
expected:
- Validate is `valid: true` with `errors: []`: the workflow is refused by nothing before the forward.
- The events hold one `loading` phase for the block from step 1 (`transformer_ref`) that names the `.gguf` file,
  and no event shows the stock transformer load: no SDNQ quantization or `quantized_cache` event for the
  transformer (the only `quantized_cache` events are for `text_encoder` and `vae`), and no `loading` phase names
  `transformer` or `transformer_ref` other than the `.gguf` one.
- No `log` or `warning` event and no entry of `job.warnings` contains `Unexpected input`.
- The job ends `failed`, and its error contains `must have the same dtype` with both `Byte` and `BFloat16`. Where
  the job's error or events carry a location or traceback, it names `context_embedder`; if none is exposed over
  MCP, record that and judge on the message.
- It fails at the first forward: after the load, with no denoising step completed, and with no output.
It is a **finding** if the job succeeds (say so on #2014: the GGUF dtype cast no longer fails, which is the new
information that re-opens the A/B), if it fails with any other error (out of memory, a key or shape mismatch at
load, an unknown component, a missing file), if it fails before the GGUF load or only after denoising steps ran,
if the GGUF file is not the transformer that loaded, or if the stock transformer loads beside it.
cleanup: `delete_output(job_id=...)` if the failed job left a run directory.
metrics: none.

### M-F655 — the four Viggle Remake probe workflows are reachable over MCP and validate with a plan and no adapter warning but the admitted `adapter_unrecognized`: ref2va, the Viggle LoRA by subfolder, the source's audio held, the mode's sigma grid, 124 frames at 480p, seed 0
source: tester, spec for #2032 from #2017's plan v2 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 `ref2va` with a `Viggle/Viggle-Remake` LoRA (`subfolder` `lora/swap`, `lora/edit`,
`lora_lowrank/swap-r128`, `lora_lowrank/edit-r128`, or as the workflows name them) over the quantized
`transformer_ref`. Bench workflows `bench/workflows/probe-viggle-*.json`. **Free**: reads and `validate_workflow`
only, no run. Pass `workspace="bench"` on every call that takes one.
**Resolving a probe workflow (used by M-F655–M-F657 and M-F665).** For each probe P, in order:
(1) `get_workflow("bench/probe-viggle-<...>")`, or the `list_workflows(shape="shot", include_models=true)` entry
whose name contains `probe-viggle`; (2) if none is served, `list_jobs(workspace="bench")` for a succeeded job whose
workflow name contains `probe-viggle`, then `get_job_workflow` on it, used as `inline_workflow`. Name the four
P_swap_r256, P_swap_r128, P_edit_r256, P_edit_r128 by the LoRA subfolder and prompt each carries. If neither route
reaches a probe, record **not reachable over MCP** for it: a finding, since the stage's acceptance is a tester rerun.
If stage A's fallback arm ran, there are also GGUF probes (the merged GGUF in place of base + LoRA); include them.
Steps:
1. Resolve all four probes (and any GGUF probe). Read each one's H3 step.
2. `validate_workflow` each at its defaults (by `name`, or `inline_workflow`), with no `arguments`.
expected:
1. All four are reachable. In each, the H3 step is `workflow: "ref2va"` and carries:
   - one LoRA from `Viggle/Viggle-Remake` whose `subfolder` is the mode's and rank's (r256 under `lora/`, r128 under
     `lora_lowrank/`), the `swap` probes a swap LoRA and the `edit` probes an edit LoRA, and no other LoRA (no
     lightx2v turbo);
   - `references` with one video reference (the source clip, `<Video 1>` in the prompt) and one to four image
     references (the painted frames, `<Picture N>`), and no `keyframes`;
   - `hold_audio` pointing at the same source clip as the video reference;
   - `refine_strength` 1.0 and `refine_sigmas` a list that starts at 1, ends at 0 and is the mode's published
     6-step grid (7 values): for `swap`, `[1, 0.990476, 0.965243, 0.923077, 0.8, 0.631579, 0]`; `edit`'s grid differs
     from `swap`'s;
   - `num_frames` 124, 24 fps, a 480 short edge, seed 0;
   - no `guidance_scale` (Viggle's own command passes none), and the video-reference token drop (#1989) not enabled.
2. Each validate is `valid: true` with a `plan` carrying an estimate, no error, and no warning that the LoRA is for
   another partition or ignored; its only adapter warning is the one `adapter_unrecognized` "names neither"
   warning, which is admitted (M-F664). None plans a download (the LoRAs are cached by stage A's runs); if one
   does, it is LoRA files from `Viggle/Viggle-Remake` only, and never the merged int8 or GGUF files on the base +
   LoRA probes.
3. Every `asset:` or `output:` the probes read resolves (validate names no missing media).
It is a **finding** if a probe is refused, validates with a partition-mismatch or ignored warning, or any adapter
warning other than the one M-F664 admits, carries the turbo LoRA
or a `guidance_scale`, or holds a grid other than the mode's.
cleanup: none.
metrics: none.

### M-F656 — a rerun of the r128 `edit` Viggle probe succeeds on a 24 GB card: its events show the adapter loaded into `transformer_ref`, the turbines are gone, the framing and motion are the source's, and the source's soundtrack is kept in sync
source: tester, spec for #2032 from #2017's plan v2 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 `ref2va` + `Viggle/Viggle-Remake` `edit` LoRA at r128, probe P_edit_r128 (resolved as
M-F655 says; Viggle's `edit-remove-turbines` demo). GPU: one H3 run on lem (cuda, RTX 3090 24 GB), about 10 min;
`wait_seconds=1500`. `workspace="bench"`.
Steps:
1. `validate_workflow` P_edit_r128 at its defaults, bind its `acknowledged_cost`, `run_workflow(...,
   wait_seconds=1500)`.
2. `get_job`, `get_job_events`, and `get_gallery_metadata` on the output video and on the probe's source clip.
3. `get_output_frames` on the output and on the source clip at `frame:0`, `frame:60` and `frame:120`.
4. `assess_output` on the output video. `compare_outputs` of the output against the source clip at `frame:60`.
5. `get_output_audio` (or `get_gallery_metadata`'s audio fields) on the output and the source.
6. **Only if stage A's fallback arm ran** (a GGUF `edit` probe resolves in M-F655): steps 1–4 on that probe too.
expected:
- The job succeeds, with no CUDA OOM, and no warning in `job.warnings` or the events that an adapter was skipped,
  had no matching keys, or was not applied.
- The events show the Viggle adapter loading, and name `transformer_ref` as where it went (not `transformer`, and
  not zero modules).
- The output is 124 frames at 24 fps with a 480 short edge and an audio stream.
- The source frames show wind turbines; the output frames at the same indices show the same scene, camera and
  framing with the turbines gone. An output that still shows them means the LoRA did not load or had no effect
  (the card's own test): a **finding**.
- The output is not the source re-encoded: `compare_outputs` at `frame:60` is not `identical`.
- `assess_output` reports no audio/video sync drift, and the output's audio has the source's duration (to the
  render's length) and is not silent: the source soundtrack was held, not regenerated.
- Step 6, when it applies: the same, with the events showing the GGUF transformer loaded and no LoRA.
It is a **finding** if the job fails, OOMs, leaves the turbines in, or drops or desyncs the soundtrack.
cleanup: `delete_output(job_id=…)` on each job this case ran.
metrics: none.

### M-F657 — a Viggle probe pointed at a LoRA subfolder that does not exist fails naming the adapter, and never renders a LoRA-less video as a success
source: tester, spec for #2032 from #2017's plan v2 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 `ref2va` + `Viggle/Viggle-Remake`, probe P_edit_r128 (resolved as M-F655 says).
GPU: at most the model load before the adapter fails (a few minutes); free if validate refuses. `workspace="bench"`.
Steps: P_bad = P_edit_r128 with only the LoRA's `subfolder` changed to `lora/does-not-exist` (through the probe's
own variable if it has one, else `get_workflow`/`get_job_workflow`'s definition edited and passed as
`inline_workflow`).
1. `validate_workflow` P_bad.
2. If 1 is `valid: true`: bind its `acknowledged_cost`, `run_workflow(..., wait_seconds=1500)`, then `get_job` and
   `get_job_events`.
expected:
- Either 1 is `valid: false` with an error naming the LoRA (the repo, the subfolder or the adapter), in which case
  no run is made and that is a pass; or 2's job ends `failed`.
- A failed job's error names the adapter (its name, the repo or the `lora/does-not-exist` subfolder) and says it
  did not load. It is not a bare traceback, and not an unrelated denoise or decode error.
- The job has no video output, and it fails before the denoise: the events show no sampling step after the adapter
  error.
- A validate in 1 that plans a download names only `Viggle/Viggle-Remake` files under the bad subfolder (none
  exist); it does not fall back to another subfolder's or the repo root's weights.
It is a **finding** if the job succeeds (a silent no-op: the base model rendered without the LoRA), if it loads a
different Viggle file than the one asked for, or if the failure does not name the adapter.
cleanup: `delete_output(job_id=…)` on the job if one was queued.
metrics: none.

### M-F658 — `keyframes` and `keyframe_until` are refused at validate and at run on a server without `DW_EXPERIMENTAL_REMAKE_KEYFRAMES`, naming the flag, on ref2va, fl2va and t2va alike
source: tester, spec for #2033 from #2017's plan v2 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 `ref2va` (probe P_swap from M-F655: the rank stage A's gate passed, r128 when both did, or
the GGUF probe if the gate passed on A-fb). **Free**: validate, plus one `run_workflow` that must be refused before
queuing. `workspace="bench"`. The server is lem as it normally runs, with no `DW_EXPERIMENTAL_REMAKE_KEYFRAMES` set
(the deployed default). **If (a) below validates clean, the server is flag-on**: record this case **not run (server
flag-on)** and run M-F653 and M-F665 instead.
K1 = `[{"image": <the probe's first painted-frame reference file>, "frame": 12}]`.
Steps: `validate_workflow` on P_swap with, added to the H3 step's `arguments` (inline edit of the resolved
definition):
(a) `keyframes: K1`; (b) `keyframes: K1, keyframe_until: 0.9`; (c) `keyframe_until: 0.9` alone; (d) `keyframes: []`;
(e) `keyframes: "variable:kf"` with `variables: {"kf": K1}`; (f) `keyframes: K1` with five entries (over the limit:
the flag refusal must still be there). Then (g) and (h): `keyframes: K1` on the H3 step of
`templates/minimax/text-to-video` (t2va) and of `templates/minimax/image-to-video` (fl2va) (or whichever catalog
templates `list_workflows(shape="shot")` shows for those two workflows), other arguments at the template's defaults
with its required media filled from `asset:qa-cast/`. Then `run_workflow` with (a)'s workflow and an
`acknowledged_cost` built from the shape the refusal or `get_schema` documents (any fingerprint: the flag refusal
must come first).
expected:
- (a), (b), (e), (f), (g), (h): `valid: false`, with an error at the H3 step (path ending
  `pipeline.arguments.keyframes`, or a message naming `keyframes`) that names `DW_EXPERIMENTAL_REMAKE_KEYFRAMES` or
  says the argument is experimental or unknown. The argument is never accepted and ignored: no `valid: true`, and no
  refusal downgraded to a warning.
- (c): `valid: false` naming `keyframe_until` (by the flag, as unknown, or as needing `keyframes`).
- (d): `valid: false` naming `keyframes`; record whether by the flag or by the empty list.
- (f), (g), (h): a count or workflow error may sit beside the flag refusal; record whether it does.
- The `run_workflow`: refused with `keyframes` named, and no job id returned. If a job is queued, `cancel_job` it
  at once and record it as a finding.
It is a **finding** if any arm validates clean on a flag-off server, or a job runs with `keyframes` silently dropped.
cleanup: cancel any job the run queued (none expected).
metrics: none.

### M-F652 — the experimental keyframe pins add no MCP surface: no schema entry, tool text, guide or skill text for `keyframes`, and no Remake template
source: tester, spec for #2033 from #2017's plan v2 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 (discovery surface). **Free**: reads only.
Steps: `get_schema` with each section its index lists that covers pipeline arguments or steps (at least
`pipelines`); the tool descriptions in this session's loaded `dw` tool schemas (`validate_workflow`,
`run_workflow`, `get_pipeline_signature`); `get_guide("workflows")` (the index) and its guides and references
sections; the loaded `dw:minimax-h3` skill and its reference files; `list_workflows(shape="shot")` and
`list_workflows(shape="sequence")`. Search each for `keyframes`, `keyframe_until`,
`DW_EXPERIMENTAL_REMAKE_KEYFRAMES`, `Viggle` and `remake`.
expected:
- None of them names the `keyframes` argument, `keyframe_until` or the flag. (`keyframe_encode_seed`, the existing
  guides argument, and the word "keyframe" for a still that starts a shot are not hits.)
- No catalog entry is a Remake template (`minimax/remake-swap`, `minimax/remake-edit` or the like), and
  `templates/minimax/replace-performer` and `replace-performer-cuts` still describe the masked ref2va swap with the
  lightx2v turbo LoRA.
It is a **finding** if the argument, the flag or a template for it appears on the MCP surface or in a skill before a
templates plan is approved.
cleanup: none.
metrics: none.

### M-F653 — flag on: `keyframes` validates on ref2va for 1 to 4 pins at frames 0 to `num_frames` − 1, and each out-of-rule form is refused at validate naming the field
source: tester, spec for #2033 from #2017's plan v2 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 `ref2va`, probe P_swap as in M-F658 (`num_frames` 124). **Free**: validate only.
`workspace="bench"`. **Flag-on cases (M-F653, M-F665)** need lem serving with `DW_EXPERIMENTAL_REMAKE_KEYFRAMES=1`.
Tell by M-F658 (a): if it is refused naming the flag, the server is flag-off, and these cases are recorded **not run
(server flag-off)**, never as a pass.
IMG = the probe's first painted-frame reference file; `kf(f)` = `{"image": IMG, "frame": f}`. Each row is
`validate_workflow` on P_swap with the row's keys added to the H3 step's `arguments`. Report a failure by arm and
row (for example "B(c)").
- **Arm A (accepted):** (a) `keyframes: [kf(12)]`; (b) `[kf(12), kf(96)]` (the card's pins); (c) four:
  `[kf(0), kf(12), kf(96), kf(123)]` (both frame edges); (d) (b) with `keyframe_until: 0.9`; (e) (b) with
  `keyframe_until: 0`; (f) (b) with `keyframe_until: 1`; (g) `keyframes: "variable:kf"` with `variables: {"kf":
  [kf(12)]}`; (h) (b) with the probe's painted-frame image references removed from `references` (pins without the
  same picture as a `<Picture N>` reference; the prompt left as is).
- **Arm B (refused):** (a) five keyframes `[kf(0), kf(12), kf(48), kf(96), kf(123)]`; (b) `[kf(124)]`
  (`num_frames` itself); (c) `[kf(-1)]`; (d) `[kf(1000)]`; (e) `[{"image": IMG}]` (no `frame`); (f) `[{"frame": 12}]`
  (no `image`); (g) `[kf(12.5)]`; (h) `keyframes: [kf(12)]` on the fl2va step and on the t2va step used in M-F658
  (g), (h); (i) (b) together with `refine_windows: {}` on the same step, and (b) together with any other window key
  the step accepts (`experimental_hybrid_windows: {}`); (j) `keyframe_until: 0.9` with no `keyframes`;
  (k) (b) with `keyframe_until: -0.1`, and with `1.5`; (l) `keyframes: []`; (m) `[kf(12)]` with `image` an
  `asset:` name that does not exist.
expected, arm A:
- (a)–(g): `valid: true`, with a `plan`, no error, and no warning naming `keyframes` as unknown or ignored.
- (d) plans the same as (b): 0.9 is the default.
- (h): `valid: true`, or refused with an error saying a pin needs its picture among the references; record which.
In arm A it is a **finding** if any of (a)–(g) is refused: 1 and 4 pins, frames 0 and 123 and `keyframe_until` 0 and
1 are the edges of the stated rules.
expected, arm B:
- (a)–(d), (h), (i): `valid: false`, an error naming `keyframes`. (a) states the limit of 4; (b)–(d) name `frame`
  and the legal range (0 to 123, or `[0, num_frames)`); (h) names the workflow (`t2va` / `fl2va`) or says ref2va
  only; (i) names the window key as what `keyframes` can't be combined with.
- (e)–(g), (m): `valid: false`, an error naming the entry's missing or bad field (`frame`, `image`, or the missing
  asset).
- (k): `valid: false`, for both values, with an error naming `keyframe_until` and the legal range (0 to 1).
- (j), (l): the plan names no rule for these. Record each as accepted or refused. A refusal names the field.
  An accepted (l) plans as the probe does without `keyframes`.
- Every refusal comes from validate, before any weights load: no job is queued.
In arm B it is a **finding** if any of (a)–(i), (k) or (m) validates clean, or if a refusal is a generic schema error
that names neither `keyframes` nor the field.
cleanup: none.
metrics: none.

### M-F660 — a bare-key LoRA file (Viggle's) loads with one warning naming the adapter and no "matched 0 keys" failure; a LoRA that loaded before (`replace-performer`'s turbo) runs with no such warning
source: tester, spec for #2032 from #2017's plan v4 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 `ref2va`. Arm 1: `Viggle/Viggle-Remake` `edit` LoRA at r128 (probe P_edit_r128, resolved
as M-F655 says), whose keys are bare diffusers module names (no `transformer.` prefix, no `.default.`). Arm 2:
`templates/minimax/replace-performer` with its own LoRA (`lightx2v/Minimax-h3-Turbo`,
`minimax_h3_ref2v_turbo_8step_v1.0_768p_bf16.safetensors`, adapter name `turbo`), a file that loaded before the
bare-key path existed. GPU: on lem (cuda, RTX 3090 24 GB), arm 1 costs nothing when M-F656 ran in the same pass,
else one H3 run of about 10 min; arm 2 is one `replace-performer` run of one cut, about 5 min. `wait_seconds=1500`.
Pass `workspace=` on every call (`"bench"` for arm 1).
"The bare-key warning" below means a warning that says a LoRA file was loaded as bare (unprefixed) keys.
Steps:
1. **Arm 1.** Use M-F656's step 1 job if this pass ran it and has not yet deleted it (read it before M-F656's
   cleanup); otherwise `validate_workflow` P_edit_r128 at its defaults, bind its `acknowledged_cost`,
   `run_workflow(..., wait_seconds=1500)`. Then `get_job` and `get_job_events` on it. Read the LoRA's adapter name
   (or, if it has none, its repo and subfolder) from the probe's H3 step.
2. **Arm 2.** Set up SRC, its mask and cut list as C-F887's setup says, and keep only the first cut.
   `validate_workflow("templates/minimax/replace-performer", arguments={"source_video": SRC, "mask_video": <prep
   mask>, "cuts": [<cut 1, with its own `prompt`>], "references": [{"reference_type":
   "diffusers.modular_pipelines.minimax_h3.MiniMaxH3ImageReference", "from_file": "asset:bench/t26-stranger.jpg"}],
   "seed": 7})`, leaving every `lora_*` variable at its default. Bind its `acknowledged_cost`,
   `run_workflow(..., wait_seconds=1500)`, then `get_job` and `get_job_events`.
expected:
1. Arm 1: the job succeeds. `job.warnings` or the events carry the bare-key warning, and it names this adapter (its
   adapter name, or the repo and subfolder) so a reader can tell which of a step's LoRAs it is about. It is a
   warning, not an error: nothing in the job says the adapter "matched 0 keys", was skipped or was not applied. The
   warning appears once for the adapter's load, not once per key or per denoise step. The events still show the
   adapter going into `transformer_ref` (M-F656's bullet).
2. Arm 2: validate is `valid: true` with no warning about the LoRA's key format. The job succeeds, and neither
   `job.warnings` nor the events carry the bare-key warning, for `turbo` or any other adapter. The events show the
   `turbo` adapter loading as they did before (it loads; no "matched 0 keys").
It is a **finding** if arm 1 fails with "matched 0 keys" or succeeds with no bare-key warning (the file was either
not loaded, or loaded by a path that tells the caller nothing), if the warning names no adapter, or if arm 2's job
carries the bare-key warning or fails at the adapter load (a file that loaded before took the new path).
cleanup: `delete_output(job_id=…)` on each job this case ran (arm 1's only if this case queued it), and on arm 2's
setup jobs.
### M-F662 — `recommend_loras` classifies a Hub LoRA's layout per family: an ai-toolkit `diffusion_model.` file reads `original` with no load warning on H3, Klein and LTX-2.5; an H3 `.diff` file and a lowercase `lora_a` file read `will_not_load`; a diffusers-layout file still reads `diffusers`
source: tester, spec for #2043 from #2040's plan v1 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 (`MiniMaxAI/MiniMax-H3`), FLUX 3 Image Klein (`black-forest-labs/flux-3-image-klein`) and
LTX-2.5 (`Lightricks/LTX-2.5-Diffusers`). Free: `recommend_loras` queries the Hub and reads a single-file repo's
safetensors header, but downloads nothing and takes no GPU. No workspace. Run the calls **one at a time**: a second
Hub search while one runs answers `hub_error` and an empty `hub`. If a reply carries `hub_error`, repeat that call
once; a second `hub_error` skips the arm with a note (the Hub, not the server).
Before #2043 the header check knew four answers (`full_weight`, `kohya`, `diffusers`, `unknown`) and no family: an
ai-toolkit file (`diffusion_model.`-prefixed `lora_A`/`lora_B` keys), which loads, read like a `transformer.`-prefixed
one or as `unknown` + `unknown_format`, and a lowercase `lora_a`/`lora_b` file, which does not load, read `unknown`.
Fixtures: the ai-toolkit files are the ones #2042's probe record names as **loaded**, one per family (`gh issue view
2042 --repo dkackman/diffusers-workflow --comments`: the record gives each family's Hub repo and file). A family whose
record line reads "unchecked: no file", or whose repo is private or deleted (so no hub row can exist), skips its
arm with a note naming which. The other fixtures are named in the arms. A hub row is an entry of the reply's `hub`
list with `source: "hub"`; a row with a `weights` list instead of `as_lora` is a multi-file repo whose header was not
read, and is no fixture for any arm.
Steps (each `limit=25`):
1. **H3, ai-toolkit.** `recommend_loras(model="MiniMaxAI/MiniMax-H3", query=<the H3 repo's name from the record>)`.
   Find its hub row.
2. **Klein, ai-toolkit.** `recommend_loras(model="black-forest-labs/flux-3-image-klein", query=<the Klein repo's
   name>)`. Find its hub row.
3. **LTX-2.5, ai-toolkit.** `recommend_loras(model="Lightricks/LTX-2.5-Diffusers", query=<the LTX repo's name>)`.
   Find its hub row.
4. **H3, `.diff`.** `recommend_loras(model="MiniMaxAI/MiniMax-H3", query="FastH3 4-step preview")`. Find the rows
   for `FastVideo/FastVideo-FastH3-4-step-Preview-v1-LoRA` and `drozbay/MiniMax-H3-FastH3-Preview-LoRA` (both hold
   `.diff`/`.diff_b` keys, per their `list_loras` entries), and every row in the reply with `format: "full_weight"`.
5. **H3, lowercase.** `recommend_loras(model="MiniMaxAI/MiniMax-H3", query="TaoMate HD preview")`. Find the row for
   `TaoLiveAIGC/TaoMate-HD-preview` (one `adapter_model.safetensors`, lowercase `.lora_a`/`.lora_b` keys like the
   cataloged `TaoLiveAIGC/TaoMate-H3`). If it is absent, also look in step 4's reply, where it has surfaced.
6. **Diffusers layout.** In the replies of steps 1, 2, 4 and 5, collect every single-file hub row (`as_lora` present)
   with `format: "diffusers"`.
7. **LoKr and unprefixed, from the record.** For each file #2042's record lists as LoKr, or as unprefixed
   diffusers-named keys (the DMAD case), with the outcome its diffusers load had: `recommend_loras` on that file's
   base with the repo's name as `query`, and find its row. No such line in the record: skip this arm with a note.
expected:
- **Arms 1-3:** each row reads `format: "original"`, and its `warnings` holds neither `unknown_format` nor
  `will_not_load`. Other warnings (`stale`, `no_license`) are not this case's business.
- **Arm 4:** each named FastH3 row either reads `status: "rejected"` with a non-empty `reason` (the catalog's own
  verdict, which carries no `format`) or carries `will_not_load` in `warnings`. Every `format: "full_weight"` row on
  H3 carries `will_not_load`. No named row is a `candidate` whose `format` is `original` or `diffusers`.
- **Arm 5:** the TaoMate-HD-preview row carries `will_not_load` in `warnings`, and its `format` is not `diffusers`
  or `original`.
- **Arm 6:** at least one such row exists across the four replies, and none of them carries `will_not_load` or
  `unknown_format`. (A row that read `diffusers` before #2043 and reads `original` now is correct when its keys
  are `diffusion_model.`-prefixed; that is a note, not a finding.)
- **Arm 7:** a LoKr file's row reads `format: "lokr"`; an unprefixed file's row carries `will_not_load`; each
  agrees with the load outcome the record gives for that file.
- No reply is an error, and every hub row in every reply has a `format` string and a `warnings` list.
It is a **finding** if:
- a file the record says loaded reads `unknown`, or carries `unknown_format` or `will_not_load` (the header check
  warns an agent off a LoRA that works);
- an H3 `.diff` file is offered as a plain candidate with no `will_not_load` (the zero-key load the warning exists
  for), or the lowercase file still reads only `unknown_format`;
- a `transformer.`-prefixed diffusers file no longer reads `diffusers`, or gains a load warning;
- `format: "original"` appears with `will_not_load` on a family the record measured as loading.
cleanup: none.
metrics: none.

### M-F661 — `list_loras` describes `minimax-h3/wushu-action` as the musubi/kohya file it is, not as the ai-toolkit format its file name suggests
source: tester, spec for #2043 from #2040's plan v1 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 (`MiniMaxAI/MiniMax-H3`), the catalog entry `minimax-h3/wushu-action`
(`Jojocodex/wushu-action-v7-minimax-h3-fl2va-ref2va-lora`, weight
`wushu_action_v7_fl2va_aitoolkit_adaln_full-int8convrot_bf16te_2000step.safetensors`). Free, no GPU, no workspace.
Before #2043 the plan read this entry's "musubi format, r32" as wrong because the file name says "aitoolkit"; #2042 measured the header and found a musubi-trained file with kohya `lora_unet_` keys, so the description must name that layout and not the file name's.
Steps:
1. `list_loras(model="templates/minimax/video-with-audio")`. Find the entry named `minimax-h3/wushu-action`.
2. `recommend_loras(model="templates/minimax/video-with-audio", query="wushu action martial arts", limit=8)`. Find
   the `catalog` row of the same name.
expected:
- The entry exists in both replies, with the `model_name` and `weight_name` above.
- Its `description` names the kohya `lora_unet_` key layout in both replies, and does not claim the file is in ai-toolkit format (a mention of "aitoolkit" as the file name's misnomer is fine).
- The two replies give the same `description` string.
- Nothing else about the entry reads as changed for the worse: it keeps a `status`, a `scale` and a `use_when`.
It is a **finding** if the description claims the ai-toolkit format, names no layout at all, or if the entry is gone or renamed (a description fix must not drop the LoRA).
cleanup: none.
metrics: none.

### M-F663 — the plan reads a `from_single_file` Hub URL as one file of its repo: not listed when the hub cache holds it, listed with `repo` and `filename` when it does not, and another host keeps the `repo: null` URL entry
source: tester, verified in #2045 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 reference-to-video with the transformer declared as a GGUF single file by URL
(`leejet/MiniMax-H3-GGUF`, `minimax_h3_ref2va-Q4_K_M.gguf`), via the bench workflow `bench/h3-gguf-ref2va`, whose
`checkpoint_path` variable is the block's `from_single_file`. **Free**: `validate_workflow` only; nothing is run and
nothing is downloaded. Before #2045 the plan listed the URL as a `repo: null` entry whether or not the file was on
disk, so an agent quoted a download on every run and an 18.8 GB first fetch could not be bound in the ack.
Applies only if the workflow exists: if `get_workflow("bench/h3-gguf-ref2va", variables_only=true)` answers that it
does not exist, record "not applicable: no bench workflow" and stop.
Steps (pass `workspace="default"` on every validate):
1. `list_models()`; note whether it lists `leejet/MiniMax-H3-GGUF` (about 18.8 GB) and whether it lists
   `city96/FLUX.1-dev-gguf`.
2. `validate_workflow(name="bench/h3-gguf-ref2va", arguments={"seed": 7})`.
3. The same call with `arguments={"seed": 7, "checkpoint_path":
   "https://huggingface.co/city96/FLUX.1-dev-gguf/blob/main/flux1-dev-Q2_K.gguf"}`.
4. The same call with `arguments={"seed": 7, "checkpoint_path":
   "https://example.com/models/minimax_h3_ref2va-Q4_K_M.gguf"}`.
expected:
1. Step 2, when step 1 lists `leejet/MiniMax-H3-GGUF`: `valid: true` and `plan.downloads_required` is `[]`. When
   step 1 does not list it, record "fixture missing: the GGUF file is not on the host" for this arm (never download
   it for this case); the entry must then be the step 3 shape for `leejet/MiniMax-H3-GGUF`.
2. Step 3, when step 1 does not list `city96/FLUX.1-dev-gguf`: `downloads_required` holds exactly one entry, with
   `repo` `city96/FLUX.1-dev-gguf`, `filename` `flux1-dev-Q2_K.gguf`, `revision` null and no `url` key. Its `gb` is
   a number (3.76 when the case was written) when the hub answers; a null `gb` is recorded with the reply, not
   failed, since it depends on the network. If step 1 lists that repo, record "fixture changed" for this arm.
3. Step 4: `downloads_required` holds exactly one entry, with `repo` null and `url` equal to the URL passed.
It is a **finding** if step 2 lists any entry for a file the cache holds, if step 3's entry has `repo` null or a
`url` in place of `repo` and `filename`, or if step 4 names a repo for a URL that is not on the Hub.
cleanup: none.
metrics: none.

### M-F664 — each Viggle Remake probe validates with exactly one adapter warning, `adapter_unrecognized` ("names neither 'ref2v' nor 'fl2v'") on its Viggle LoRA, and no warning that the LoRA is for the other partition or was ignored
source: tester, spec for #2032 from #2017's plan v5 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 `ref2va` with a `Viggle/Viggle-Remake` LoRA over the quantized `transformer_ref`, the
bench workflows `bench/workflows/probe-viggle-*.json`. **Free**: `validate_workflow` only, no run. Pass
`workspace="bench"` on every call that takes one.
Why: Viggle's four LoRA files are all named `pytorch_lora_weights.safetensors` and differ only by `subfolder`, so
dw cannot tell their partition from a catalog entry or a `ref2v`/`fl2v` token in the file name. Don ruled (#2017,
plan v5, Q5 (a)) that the accurate "names neither" warning is admitted on these probes and that every other adapter
warning still fails. This case holds that line; M-F655 holds the probes' settings, plan and media. Where M-F655's
expected 2 and finding line read as refusing an "unknown" or any adapter warning, this case's rule is the one in
force for the `adapter_unrecognized` "names neither" warning, and only for it.
Steps:
1. Resolve the four probes P_swap_r256, P_swap_r128, P_edit_r256, P_edit_r128 as M-F655's "Resolving a probe
   workflow" says. A probe that is not reachable over MCP is recorded as M-F655's finding and skipped here. GGUF
   probes (stage A's fallback arm) carry no Viggle LoRA and are not part of this case.
2. `validate_workflow` each at its defaults (by `name`, or `inline_workflow`), with no `arguments`. From each reply
   collect every warning about a LoRA or adapter: any warning whose code starts with `adapter_`, or whose text names
   the LoRA, its adapter name, `Viggle/Viggle-Remake`, `ref2v`, `fl2v` or a partition.
expected (one arm per probe, the same three bullets on each):
1. `valid: true`, no error, and a `plan` carrying an estimate: the warning never becomes a refusal.
2. The collected warnings are exactly one: code (or kind) `adapter_unrecognized`, its text saying the file names
   neither `ref2v` nor `fl2v`, and identifying the probe's own Viggle LoRA (by adapter name, repo or file). One LoRA,
   one warning: it is not repeated per step, per key or per component.
3. No collected warning says the LoRA is for the other partition (trained for `fl2v` and loaded on `ref2v`, or the
   reverse), was ignored, skipped or will not load, or matched no keys.
It is a **finding** if any probe validates with a second adapter warning of any code, with a partition-mismatch or
ignored warning, with the "names neither" warning more than once, or is refused because of the warning. It is also a
finding, recorded with the reply, if a probe carries **no** adapter warning at all while `list_loras` holds no
`Viggle/Viggle-Remake` entry: the check that told an agent dw could not place the file has gone quiet. (If
`list_loras` does hold Viggle entries, a later plan added them; record "superseded by catalog entries" and stop.)
cleanup: none.
metrics: none.

### M-F665 — flag on: the pinned `swap-pineapple-mascot` runs and shows the painted character at the pinned frames; with `keyframe_until: 1` the pins are never held and the output matches the unpinned run at the same seed
source: tester, spec for #2033 from #2017's plan v6 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 `ref2va` + the Viggle `swap` LoRA (or the merged GGUF, whichever base stage A's gate
passed), probe P_swap as in M-F658, seed 0, 124 frames. GPU: three H3 runs on lem (cuda, RTX 3090 24 GB), about
10 min each, one at a time; `wait_seconds=1500`. `workspace="bench"` on every call that takes one. Needs the flag on
(tell by M-F658 (a), as M-F653 says); on a flag-off server record **not run (server flag-off)**, never a pass.
Why: plan v6 (Don's Q6 (a)) holds the keyframe rows while sigma > `keyframe_until` over [0, 1]: 0.9 (the default)
holds them for 4 of the 6 steps, 0 holds them all run, and 1 never holds them. Each keyframe is noised from its own
generator, so pins do not move the target's noise at a seed. This case is M-F654 under that rule: where M-F654's
arm Z expects `keyframe_until: 0` to match the unpinned run, this case's arm R at `keyframe_until: 1` is the one in
force (at 0 the pins hold all run and a match with U is not expected).
Pins: KF = one `{"image", "frame"}` entry per painted-frame image reference in the probe, each at the source frame
that picture was painted from: 12 and 96 for Viggle's demo, unless the probe's own description or variables state
other indices (then use those, and say so).
Steps: `validate_workflow` each, bind its `acknowledged_cost`, `run_workflow(..., wait_seconds=1500)`:
1. **U** (unpinned): P_swap as served.
2. **R** (never held): P_swap with `keyframes: KF`, `keyframe_until: 1` added to the H3 step's `arguments`.
3. **K** (pinned): P_swap with `keyframes: KF` and no `keyframe_until` (the 0.9 default).
Then `get_job` and `get_job_events` on each; `get_gallery_metadata` on K's video; `get_output_frames` on K, on U
and on the source clip at each pinned frame and at `frame:60`; `get_output_frames` (or `get_output_image`) on each
painted frame; `compare_outputs` R vs U and K vs U (baseline U) at each pinned frame and at `frame:60`;
`assess_output` on K.
expected:
1. All three jobs succeed with no CUDA OOM. K's and R's `job.warnings` and events carry no warning that `keyframes`
   or `keyframe_until` was ignored, dropped or unsupported.
2. K is 124 frames at 24 fps with an audio stream, at U's size.
3. **K, pinned frames:** each pinned frame shows the painted character as its painted frame draws it (the mascot,
   not the source's pineapple maker), pose and framing included. Where the painted frame is a paint of the same
   source frame, that is also the source frame's pose and framing.
4. **K vs U:** not `identical` at the pinned frames. K's pinned frames are at least as close to their painted frames
   as U's are (by eye, and by `compare_outputs` of each against the painted frame when the sizes allow); record the
   values.
5. **R vs U:** `identical`, or PSNR ≥ 35 dB and SSIM ≥ 0.99 at every sampled frame (the same-seed rerun band of
   C-F454). A lower score is a **finding**: the keyframe rows are still in the forward pass at `keyframe_until: 1`
   (the rule runs the wrong way, or holds the first step as a `≥` rule would), or encoding the pins moved the
   target's seeded noise.
6. R vs U is clearly closer than K vs U at the pinned frames (the pins do something while held).
7. K keeps the source soundtrack: `assess_output` reports no sync drift, and the audio is not silent.
It is a **finding** if K fails, if K's pinned frames show the source performer, if K equals U (pins silently
ignored), or if R differs from U beyond the rerun band.
cleanup: `delete_output(job_id=…)` on all three jobs.
metrics: none.

### M-F666 — flag on: `keyframe_until` outside [0, 1] is refused at validate and at run naming the field, both ends of the range validate, and `keyframes` validates alongside the ref2va guide
source: tester, spec for #2033 from #2017's plan v6 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 `ref2va`, probe P_swap as in M-F658 (`num_frames` 124). **Free**: validate, plus one
`run_workflow` that must be refused before queuing. `workspace="bench"`. Needs the flag on (tell by M-F658 (a), as
M-F653 says); on a flag-off server record **not run (server flag-off)**, never a pass.
Why: plan v6 (Don's Q6 (a)) gives `keyframe_until` the range [0, 1] and refuses anything outside it, and says the
pins compose with the ref2va guide. Where M-F653 arm B (k) reads "record each as accepted or refused" for −0.1 and
1.5, this case's arm A is the rule in force: both are refused.
IMG and `kf(f)` as in M-F653; KF2 = `[kf(12), kf(96)]`. Each row is `validate_workflow` on P_swap with the row's
keys added to the H3 step's `arguments`. Report a failure by arm and row.
- **Arm A (refused):** `keyframes: KF2` with `keyframe_until`: (a) `-0.1`; (b) `1.5`; (c) `-0.0001`; (d) `1.0001`;
  (e) `2`; (f) `"high"` (not a number); (g) `"variable:ku"` with `variables: {"ku": 1.5}`. Then (h): `run_workflow`
  with (b)'s workflow and an `acknowledged_cost` in the shape the refusal or `get_schema` documents (any
  fingerprint: the range refusal must come first).
- **Arm B (accepted):** `keyframes: KF2` with `keyframe_until`: (a) `0`; (b) `1`; (c) `0.0` and `1.0`; (d) `0.5`;
  (e) `"variable:ku"` with `variables: {"ku": 1}`.
- **Arm C (with the ref2va guide):** (a) P_swap with the ref2va guide added to the H3 step and no `keyframes`: the
  guide as `templates/minimax/replace-performer`'s `swap` step carries it (`get_workflow`: today `source_video`,
  with `mask_video`), the guide clip being the probe's own source clip (and, where validate asks for a mask, any
  clip of the same size and length, for example the source clip itself); (b) the same with `keyframes: KF2`.
expected, arm A:
1. (a)–(g): `valid: false`, with an error at the H3 step that names `keyframe_until` (path ending
   `pipeline.arguments.keyframe_until`, or a message naming it). (a)–(e) and (g) state the legal range (0 to 1).
   The value is never clamped: no `valid: true`, and no refusal downgraded to a warning.
2. (h): refused naming `keyframe_until`, with no job id returned. If a job is queued, `cancel_job` it at once and
   record it as a finding.
expected, arm B:
3. Each row: `valid: true`, with a `plan`, no error, and no warning naming `keyframe_until`. The range is closed at
   both ends.
expected, arm C:
4. (b) answers as (a) does: when (a) is `valid: true`, (b) is `valid: true` with a plan and no error or warning
   that names `keyframes` together with the guide. When (a) is itself refused (the probe's settings do not take
   the guide), record arm C **not run (guide refused without pins)** with (a)'s error, never as a pass.
It is a **finding** if any arm A row validates clean or is refused by a generic schema error that names neither
`keyframe_until` nor the range, if 0 or 1 is refused, if a job is queued by (h), or if `keyframes` is refused
because a guide is present.
cleanup: cancel any job (h) queued (none expected).
metrics: none.

### M-F667 — `remove_background` cuts a still with BEN3 by default and with RMBG-2.0 on request, and says when it ran on the CPU
source: tester, spec for #2051 from #2050's plan v1 (claude-fable-5-2 via anthropic)
Model/pipeline: `PramaLLC/BEN3` (`ben3.onnx`, onnxruntime) and `briaai/RMBG-2.0`, through the
`remove_background` task.
**Spends GPU time** (two short image jobs). BEN3 is the default cutout model; its matte is near-binary where
RMBG-2.0's is soft, so the share of partly transparent pixels tells the two apart on the same still. The
fixture is the matting bench's S1 still, which lives in the `bench-matting` workspace; every call passes
`workspace="bench-matting"`.
W is `{"id": "m-f667", "steps": [{"name": "cut", "task": {"command": "remove_background", "arguments":
{"image": "asset:maren-lighthouse-still.png"}}, "result": {"content_type": "image/png"}}]}`.
1. `get_gallery_metadata("asset:maren-lighthouse-still.png", workspace="bench-matting")`: 1088x1920, mode RGB.
   If the asset no longer resolves, record the case **not run (fixture gone)** and stop; never substitute
   another still, because the numbers below are this still's.
2. `get_server_info()`: note the accelerator (`cuda`, `mps` or `cpu`).
3. Arm 1, default: `validate_workflow(workflow=W)`, then `run_workflow(workflow=W, acknowledged_cost=<bound
   from that plan: fingerprint, minutes (null on basis unknown), the planned downloads>, wait_seconds=55)`;
   follow a `still_running` reply with `wait_for_job`. Then `get_job`, `get_job_events`,
   `get_gallery_metadata` on the output and `get_output_image` on the output.
4. Arm 2, RMBG-2.0: the same with `"model_name": "rmbg-2.0"` added to the step's arguments (its own validate
   and its own `acknowledged_cost`). On a server whose plan says RMBG-2.0's gate is not accepted, record arm
   2 **not run (gate)** with the plan's warning.
expected:
1. Arm 1 completes with one `image/png` output, 1088x1920, `media.mode` `RGBA`.
2. Arm 1's `media.alpha` has `transparent_fraction` within 0.05 of 0.49, `opaque_fraction` within 0.05 of
   0.43, and `partial_fraction` below 0.10; the three sum to 1.
3. `get_output_image` shows the keeper cut out whole (head, hands and clothing kept, none of the background
   left opaque).
4. Arm 1's events name BEN3's weights (`PramaLLC/BEN3` or `ben3.onnx`), and none names `briaai/RMBG-2.0`.
5. Device: on `mps` or `cpu`, arm 1's `job.warnings` and events carry exactly one warning saying the cutout
   ran on the CPU, and the job still completes. On `cuda`, no such warning is present.
6. Arm 2 completes with one RGBA PNG at 1088x1920 whose `partial_fraction` is within 0.05 of 0.37, so above
   arm 1's by at least 0.2. Its events name `briaai/RMBG-2.0` and not BEN3.
It is a **finding** if arm 1 loads RMBG-2.0, its output is not RGBA at the source size, its fractions fall
outside the bounds, arm 2's partial share matches arm 1's (the choice was ignored), an `mps`/`cpu` run is
silent about the CPU or warns more than once, or a `cuda` run warns that it fell back to the CPU (record the
warning text: the cutout did not use the card).
cleanup: `delete_output(job_id=...)` for both jobs.
metrics: none.

### M-F668 — `templates/matte-video` returns a grey BEN3 matte of a clip with the source's frame count, size and rate
source: tester, spec for #2052 from #2050's plan v1 (claude-fable-5-2 via anthropic)
Model/pipeline: `PramaLLC/BEN3` (`ben3.onnx`, onnxruntime), through the `matte_video` task and
`templates/matte-video`.
**Spends GPU time** (one job over 124 frames). The matte is only usable for compositing when it lines up
with its source frame for frame, so a dropped frame, a resize or a changed rate is the failure to catch.
1. Pick the clip. V1 is the matting bench's clip, in `workspace="bench-matting"`:
   `output:s3-dialogue-walk/20261107-204402-f54d3126/final/BenchS3DialogueWalk-chained_keyframe_to_video_audio.0.segment-000.mp4`.
   `get_gallery_metadata(V1, workspace="bench-matting")`; when it resolves (124 frames, 960x544, 24 fps) use
   V1 and that workspace. When it does not, use V2 = `asset:qa-cast/ep3-shot1-incident.mp4` (124 frames,
   960x544, 24 fps) in `workspace="regression-model-specific"`, and record that expected 4 was not checked.
2. `validate_workflow(name="templates/matte-video", arguments={"video": <clip>}, workspace=<ws>)`.
3. `run_workflow` with the same workflow, arguments and workspace, `acknowledged_cost` bound from that plan,
   `wait_seconds=55`; follow a `still_running` reply with `wait_for_job`.
4. `get_job`, `get_job_events`, `get_gallery_metadata` on the `matte` output, and `get_output_frames` on it
   (first, middle and last frame at least).
expected:
1. The job completes with one `video/mp4` output named `matte`.
2. `get_gallery_metadata` on it: `frame_count` 124, 960x544, `fps` 24.
3. The frames are a matte, not a cutout: greys only, the walking subject white, the background black, and
   the subject's outline in each sampled frame matches where the subject is in the same frame of the source
   (`get_output_frames` on the clip at the same positions).
4. With V1: the white area is about a fifth of the frame on average (the bench's mean coverage is 0.18;
   between 0.10 and 0.28 across the sampled frames). No sampled frame is all black or all white.
5. The events name BEN3's weights, and none names `briaai/RMBG-2.0`.
It is a **finding** if the frame count, size or rate differs from the source's, if the output is a colour
cutout or an inverted matte, if a sampled frame is blank, or if the job loads RMBG-2.0.
cleanup: `delete_output(job_id=...)`.
metrics: none.

#### `hold_audio` as a variable of `templates/minimax/image-to-video` (M-F669 to M-F674)

#2063 makes the held track a variable of the catalog template, so these cases never edit the
template's JSON: every call is `name="templates/minimax/image-to-video"` with `arguments`. (The
M-F074 to M-F079 carrier, an inline copy with the argument added to the step, stays as written.)
All calls pass `workspace="regression-model-specific"`. Shared fixtures (the `common` library):
`asset:qa-cast/hal-portrait.jpg` (a man's portrait), `asset:qa-cast/hal-voice.wav` (6.48 s, 24 kHz
mono, one speaker; speech from 0 s, a pause at about 1.0–1.5 s, speech again from 1.5 s, silent
after about 6.0 s). At 24 fps the default 124 frames is 5.167 s, and one frame is 0.042 s.
The held-shot prompt, P-HOLD, used wherever a case says so:
`"The man in the picture looks into the camera and speaks, natural lip movements synchronized to
his voice. Medium close-up, static camera, soft indoor light."`
"Frame 0 is the portrait" is judged by viewing both: `get_output_frames(name=<mp4>,
at=["frame:0"])` and the portrait (`get_output_image`; where that refuses an `asset:` reference,
`compare_outputs` takes one). "Silence" in a padded tail means near silence: every 0.5 s envelope
bin at least 30 dB below the held line's loudest bin, as M-F078 reads it.
A paid run is always `validate_workflow` first, then `run_workflow` with the same name, arguments
and workspace, `acknowledged_cost` bound from that plan, `wait_seconds=1500`; a `still_running`
reply is followed with `wait_for_job`.

### M-F669 — `templates/minimax/image-to-video` declares `hold_audio` (default null), its description names it, and leaving it unset validates with no hold warning
source: tester, spec for #2076 from #2063's plan v1 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 fl2va, `templates/minimax/image-to-video`. Free: reads and validate only.
Before #2076 the template had no `hold_audio` variable (its variables ran `prompt`, `image`,
`num_frames` … `cache`), and holding a track meant saving a copy of the workflow.
Steps:
1. `get_workflow("templates/minimax/image-to-video", variables_only=true)`.
2. `get_workflow("templates/minimax/image-to-video")`: the description, and the step that runs the
   H3 pipeline (the one carrying `num_frames`/`video_shift`).
3. `list_workflows(shape="shot")` (compact form): the template's entry.
4. `validate_workflow(name="templates/minimax/image-to-video", arguments={"image":
   "asset:qa-cast/hal-portrait.jpg", "seed": 42})`.
5. The same call with `"hold_audio": null` added to `arguments`.
6. `validate_workflow` with `arguments={"hold_audio": "asset:qa-cast/hal-voice.wav", "seed": 42}`
   (the template's own default `image`).
expected:
- Step 1: `variables` has a `hold_audio` key whose value is `null`. `constraints` doesn't mark it
  `required`. Every variable the template had before is still there with its default (`num_frames`
  124, `width` 960, `height` 544, `num_inference_steps` 5, `attention_backend` `sparse`).
- Step 2: the H3 step's arguments carry `hold_audio` as `variable:hold_audio`. The description
  names `hold_audio`, and says in some wording that the track is fitted to the clip's length, so
  one line is cut from a longer take first (it may name `templates/audio-trim-fade`).
- Step 3: the template is still listed as a shot with `has-audio` and `needs-input-media` among
  its traits.
- Steps 4 and 5: `valid: true`, with a `plan.estimate`. No error and no warning names
  `hold_audio` or a held track. The two replies' plans agree (same estimate, same warnings): a null
  argument is the same as none.
- Step 6: `valid: true`, with no warning naming `hold_audio`.
It is a **finding** if the variable is missing, has a non-null default or is required, if the
description doesn't name it, if a pre-existing variable or default changed, or if validation of
the unset or null form refuses or warns about held audio.
cleanup: none (validate only).
metrics: none.

### M-F670 — with `hold_audio` unset, `image-to-video` still renders one clip from the image with its own generated soundtrack
source: tester, spec for #2076 from #2063's plan v1 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 fl2va, `templates/minimax/image-to-video` (turbo LoRA, 5 steps, `{int4}`).
**Spends GPU time** (one default-size job, about 1.5 to 4.5 min). The new variable's null default
has to reach the pipeline as "no held track": the plan's sweep says a null argument is dropped, and
this is the run that would break if it weren't (a null passed through, or a hold of nothing).
Steps:
1. Paid run with `arguments={"image": "asset:qa-cast/hal-portrait.jpg", "prompt": <P-HOLD>,
   "seed": 42}` (no `hold_audio`).
2. `get_job`, `get_job_events`, `get_gallery_metadata(<mp4>, envelope=true, include_workflow=false)`.
3. `get_output_frames(name=<mp4>, at=["frame:0", 2.5, 5.0])`, and view the portrait beside it
   (`get_output_image`; where that refuses an `asset:` reference, `compare_outputs` takes one).
expected:
- The job completes with exactly one `video/mp4` output: 960×544, `frame_count` 124, 24 fps, with
  an audio stream whose length is 5.167 s to within one frame.
- The soundtrack is generated, not empty: the envelope is not digital silence throughout (at least
  one second above −60 dBFS rms).
- Frame 0 is the portrait (same person, pose and setting, fitted to 960×544).
- `job.warnings` and the events carry nothing naming `hold_audio` or a held track.
It is a **finding** if the job fails (for example on a null `hold_audio` reaching the pipeline),
if the output has no audio stream or a wholly silent one, or if a hold is reported.
cleanup: `delete_output(job_id=<id>)`.
metrics: none.

### M-F671 — `hold_audio` set through the variable: a short line is held then padded with silence, a long take is cropped to the clip, and frame 0 stays the image
source: tester, spec for #2076 from #2063's plan v1 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 fl2va, `templates/minimax/image-to-video` (turbo LoRA, 5 steps, `{int4}`).
**Spends GPU time** (two default-size jobs). The plan's core promise: with the variable set, the
clip is generated to the track (lip sync locked to it, frame 0 kept as the image), and the track is
fitted to `num_frames/24` s. A shorter line is padded with silence and a longer take is cropped,
with no warning (Q2: the crop is not a defect). M-F079(b) is the same route through the inline
carrier; this case is the template variable.
Setup, once per server, the short line `asset:hold-2076/hal-line-2s.wav` (if
`get_gallery_metadata("asset:hold-2076/hal-line-2s.wav")` resolves at 2.0 s, skip this):
- `run_workflow(name="templates/audio-trim-fade", arguments={"input_audio":
  "asset:qa-cast/hal-voice.wav", "start_seconds": 1.5, "duration_seconds": 2.0, "fade_out_ms": 0})`
  (CPU, seconds), `keep_output` its wav as asset `hold-2076/hal-line-2s.wav`, then
  `delete_output(job_id=...)`. It is 2.0 s of speech, hal-voice's 1.5–3.5 s.
- Transcribe it and `asset:qa-cast/hal-voice.wav` once each (a one-step `transcribe_audio`
  workflow, as in "The loop", step 6, of the workflows guide's authoring section). Call the
  results T-line and T-take.
Runs, each a paid run with `"image": "asset:qa-cast/hal-portrait.jpg"`, `"prompt": <P-HOLD>`,
`"seed": 42` and the default `num_frames` (124):
- (a) pad: `"hold_audio": "asset:hold-2076/hal-line-2s.wav"`;
- (b) crop: `"hold_audio": "asset:qa-cast/hal-voice.wav"` (6.48 s, longer than the 5.167 s clip).
For each run:
1. Note the `validate_workflow` reply's warnings.
2. `get_job`, `get_job_events`, then `get_gallery_metadata(<mp4>, envelope=true,
   interval_seconds=0.5, include_workflow=false)`.
3. Transcribe the output's soundtrack (the same `transcribe_audio` step over `output:<job>/<mp4>`).
4. `get_output_frames(name=<mp4>, at=["frame:0"])`, and
   `get_output_frames(name=<mp4>, at=[0.25, 0.75, 1.25, 1.75, 3.5, 4.5], crop=<a box around the
   mouth, read off frame 0>)`.
expected:
1. Both validate `valid: true` and both jobs complete, each with one mp4: 960×544, `frame_count`
   124, audio length 5.167 s to within one frame.
2. Both: frame 0 is the portrait (same person, pose, framing and setting, fitted to 960×544), not
   a re-imagined shot of a similar man.
3. (a): the transcript is T-line, the same words in the same order, and nothing more. The
   envelope carries speech in 0–2.0 s at about the fixture's level (`mean_dbfs` over that span
   within ~3 dB of the fixture's), and every bin from 2.5 s to the end is silence. The line is at normal speed: it is not stretched over the clip, and it does not repeat.
4. (b): the transcript is the opening of T-take, the same words in order, ending where 5.167 s
   falls. No new words follow it. The job succeeds, and neither validate nor the job's warnings
   need mention the crop.
5. (a): across the four frames inside the line the mouth changes shape (open and closed positions
   among them), and in the two frames after the line it is at rest or nearly so. (b): the mouth
   changes shape across the sampled frames.
It is a **finding** if any of these:
- either job fails, or validate refuses or warns against an audio `hold_audio` on this template;
- the soundtrack is generated (other words, another voice, sound in (a)'s silent tail) rather than
  held;
- (a) is time-stretched or looped to fill the clip;
- an audio length is off by more than one frame;
- frame 0 is not the image;
- the mouth is still through the whole of (a)'s line.
A crop with no warning is expected, not a finding. Record whether one was given.
cleanup: `delete_output(job_id=...)` for both jobs and the transcription jobs. Keep
`asset:hold-2076/hal-line-2s.wav`.
metrics: none.

### M-F672 — the slice route: a line cut by `templates/audio-trim-fade` feeds `hold_audio` as `output:<job>/<file>`, and the held shot's soundtrack is that line
source: tester, spec for #2076 from #2063's plan v1 (claude-fable-5-2 via anthropic)
Model/pipeline: `templates/audio-trim-fade` (CPU) into MiniMax H3 fl2va,
`templates/minimax/image-to-video`.
**Spends GPU time** (one default-size job). Don ruled (Q1) that the template has no slice of its
own: one line is cut from a longer take in a prior job and passed by `output:` reference. This is
that two-job route end to end, and the cut starts past 0 s so a hold of the take's head can't pass.
Steps:
1. `run_workflow(name="templates/audio-trim-fade", arguments={"input_audio":
   "asset:qa-cast/hal-voice.wav", "start_seconds": 3.5, "duration_seconds": 2.0, "fade_out_ms": 0},
   wait_seconds=55)`. Take its wav output's reference, R = `output:<job>/<file>` as the job's
   output listing gives it. `get_gallery_metadata(R, envelope=true, interval_seconds=0.5)`: 2.0 s.
   Transcribe R (a one-step `transcribe_audio` workflow): T-cut.
2. `validate_workflow(name="templates/minimax/image-to-video", arguments={"image":
   "asset:qa-cast/hal-portrait.jpg", "prompt": <P-HOLD>, "hold_audio": R, "seed": 42})`.
3. Paid run of the same.
4. `get_gallery_metadata(<mp4>, envelope=true, interval_seconds=0.5, include_workflow=false)`,
   transcribe the mp4's soundtrack, and `get_output_frames(name=<mp4>, at=["frame:0"])`.
5. `validate_workflow` once more with `"hold_audio": "output:<job>/no-such-file.wav"` (the trim
   job's id, a file it doesn't have).
expected:
- Step 1: the trim job's output is a 2.0 s wav (to within 0.01 s) that ends at full level, with no
  fade (`fade_out_ms: 0`): its last 0.5 s bin is no quieter than the same span of the source.
- Step 2: `valid: true` with a `plan.estimate`, and no warning naming `hold_audio`.
- Steps 3–4: the job completes with one mp4 of 124 frames whose audio is 5.167 s to within one
  frame. Its transcript is T-cut (hal-voice's 3.5–5.5 s words, not the take's opening words),
  speech sits in 0–2.0 s, and from 2.5 s on the envelope is silence. Frame 0
  is the portrait.
- Step 5: `valid: false`, the error names `hold_audio` and says the output isn't found, without
  echoing a server filesystem path.
It is a **finding** if the `output:` reference is refused or warned about, if the job fails, if
the soundtrack is the take's opening or generated speech rather than the cut, or if the missing
output validates.
cleanup: `delete_output(job_id=...)` for the trim job, the H3 job and the transcription jobs.
metrics: none.

### M-F673 — `validate_workflow` refuses a `hold_audio` variable that isn't audio: an image, a silent video, a missing file, a bare string, a number
source: tester, spec for #2076 from #2063's plan v1 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 fl2va, `templates/minimax/image-to-video`. Free: validate, and
`run_workflow` calls that must be refused before a job exists.
M-F075 checks these refusals on a step argument written into an inline copy. Here the value
arrives through the template's variable, so the error has to survive substitution and still name
`hold_audio`. Every probe is `validate_workflow(name="templates/minimax/image-to-video",
arguments={"image": "asset:qa-cast/hal-portrait.jpg", "seed": 42, "hold_audio": <value>})`:
1. `"asset:qa-cast/hal-portrait.jpg"` (an image, `.jpg`).
2. A `.png` image asset: the first asset whose name ends `.png` in
   `list_assets(workspace="regression-model-specific", limit=200)`. If there is none,
   `upload_asset` any small PNG as `hold-2076-probe.png` and use the reference the reply gives.
3. `"asset:upscale/src-480x272-silent.mp4"` (a video with no audio stream; see "Fixtures". If it
   is missing use `asset:refine/src-512x288-silent.mp4`, or any mp4 whose `get_gallery_metadata`
   shows no audio stream.)
4. `"asset:qa-cast/no-such-hold-probe.wav"` (missing).
5. `"hello"` (a bare string, not a reference).
6. `5` (a number).
7. `"asset:qa-cast/ep3-shot1-incident.mp4"` (a video that has an audio stream: the accepted side
   of arm 3's boundary).
For each of arms 1–6 also call `run_workflow` with the same arguments and
`acknowledged_cost=true`.
expected:
1. `valid: false`. The error names `hold_audio` and says the value is an image, not audio.
2. `valid: false`, the same refusal for a `.png`.
3. `valid: false`. The error names `hold_audio` and says the video is silent (has no audio stream
   or soundtrack to hold).
4. `valid: false`. The error names `hold_audio` and says the asset isn't found, without echoing a
   resolved server path.
5. `valid: false`, naming `hold_audio` and what it takes (an `asset:`, `output:` or
   `previous_result:` audio reference).
6. `valid: false`, naming `hold_audio`.
7. `valid: true`, with no warning naming `hold_audio`: the description promises "audio, or a
   video's soundtrack".
8. Every `run_workflow` on arms 1–6 is refused with the same reason and no job is queued
   (`list_jobs(workspace="regression-model-specific", limit=5)` shows none from this case).
It is a **finding** if any of arms 1–6 validates, queues, or is refused with an error that doesn't
name `hold_audio` (one naming only an internal step path or a decode failure), or if arm 7 is
refused.
cleanup: `delete_asset` the probe PNG if arm 2 uploaded one. Otherwise none.
metrics: none.

### M-F674 — the minimax-h3 skill and the workflows guide send the locked-frame lip-sync route to the template's `hold_audio` variable, with the trim-first step
source: tester, spec for #2076 from #2063's plan v1 (claude-fable-5-2 via anthropic)
Model/pipeline: plugin and guide text for MiniMax H3 fl2va. No job.
#2063's friction was the skill telling an agent to "add it to
`templates/minimax/image-to-video`'s fl2va step", which meant a hand-edited copy per shot. The
plan rewrites that line and the guide's `hold_audio` section to point at the variable.
Steps:
1. Invoke the `dw:minimax-h3` skill and read SKILL.md as loaded: the locked-frame / FL2VA +
   `hold_audio` passage.
2. `get_guide("workflows")`'s `hold_audio` section (take the section name from the guide's index;
   search "hold_audio").
3. Follow the text as written: `validate_workflow` with exactly the template and argument it
   tells the reader to use for a held fl2va shot, with `"image": "asset:qa-cast/hal-portrait.jpg"`
   and the held track `asset:qa-cast/hal-voice.wav`.
expected:
- SKILL.md names `hold_audio` as a variable (an argument to pass) of
  `templates/minimax/image-to-video`. It no longer tells the reader to add `hold_audio` to the
  template's step, edit the template's JSON or save a copy to use the route.
- SKILL.md still states the route itself: FL2VA with `hold_audio` is the locked-frame lip-sync
  route that keeps the first frame (M-F163's wording stands).
- The guide's `hold_audio` section names the `templates/minimax/image-to-video` variable, and the
  trim-first route: the track is fitted (cropped or padded) to `num_frames/24` s, so one line is
  cut from a longer take in a prior job (`templates/audio-trim-fade`, or `slice_audio`) and fed in
  as an `output:` reference.
- Neither text promises a slice, offset or start time inside `hold_audio` or the template, and
  neither promises a warning when a held track is cropped.
- Step 3 is `valid: true` using only `name` and `arguments`, with no inline workflow.
It is a **finding** if the skill still instructs a step edit or a saved copy, if skill and guide
disagree on where `hold_audio` goes, or if the call the text describes doesn't validate.
cleanup: none.
metrics: none.

### M-F675 — the minimax-h3 skill's voice-only 256x256 recipe validates as written, and stays scoped to a thrown-away picture
source: tester, verified in #2126 (claude-fable-5-2 via anthropic)
Model/pipeline: plugin text for MiniMax H3 `templates/minimax/video-with-audio`, and the
server's validation of it. No job.
#2126's probe (stage #2127) found that a voice-only H3 take at 256x256 with dense attention
speaks as well as 960x544 `sparse` in under a third of the time, and the skill gained a bullet
giving the settings. The server accepting that size and those settings is now something the
skill promises. The scores and times are the probe's and are not re-measured here.
Steps:
1. Read the `dw:minimax-h3` skill's `references/dialogue.md`, section "Measured on lem", the
   bullet on a voice-only take at 256x256; and `references/intents.md`'s row for a voice-only take
   on a very small canvas.
2. `validate_workflow(name="templates/minimax/video-with-audio", workspace="regression-model-specific",
   arguments=...)` with exactly the settings the bullet states (as verified: `width` 256, `height`
   256, `num_frames` 345, `num_inference_steps` 12, `video_shift` 12, `audio_shift` 3,
   `weights_dtype` `"{int4}"`, `lora_model_name` null, `attention_backend` null), plus
   `"seed": 2126` and a one-speaker prompt with one `<d>` block.
expected:
- The bullet names the template and every setting of step 2, says the recipe is only for a take
  whose picture is thrown away (the canvas rule in SKILL.md holds for anything looked at), says
  it is not a preview of the same seed at full size, and tells the reader to level the take
  (`normalize_audio`).
- The bullet states its limits: one speaker, a text-only prompt, not measured with a voice
  reference or a face image.
- `intents.md` has the row, pointing at `templates/minimax/video-with-audio` and at
  `dialogue.md`'s "Measured on lem" section.
- Step 2 is `valid: true` with empty `errors`, `plan.downloads_required` empty when the int4
  H3 weights are cached, and no warning about the canvas size or about `attention_backend`.
  (The host-RAM "runs one at a time" warning is expected.)
It is a **finding** if the settings the bullet states don't validate, if validation warns that
256x256 is rounded up or off the template's bounds without the skill saying so, or if the bullet
loses its thrown-away-picture scope or its levelling note.
cleanup: none.
metrics: none.

### M-F676 — `dialogue-short` at its own defaults is quoted with no `low_confidence`, and a moved tier lists only what the tier moves
source: tester, verified in #2185 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 `templates/minimax/dialogue-short`, whose two portrait steps compose
Z-Image `models/z-image`. Free: validate calls only, no job and no fixture.
#2185: the portrait steps run `models/z-image` with `num_images_per_prompt: 1` while that model's
default is 4, and the model had no rule for scaling its figure by it. So every quote of the
template carried `low_confidence: true` with `differs: ["num_images_per_prompt"]`, a variable the
template doesn't declare and the caller can't set back. The flag could not tell a default quote
from one with a moved driver.
Steps, each with `workspace="regression-model-specific"`:
1. `validate_workflow(name="templates/minimax/dialogue-short", arguments={"seed": 42})`.
2. The same with `arguments={"seed": 42, "tier": "standard"}` (the default tier).
3. The same with `arguments={"seed": 42, "tier": "draft"}`.
4. The same with `arguments={"seed": 42, "tier": "best"}`.
5. `validate_workflow(name="models/z-image", arguments={"num_images_per_prompt": 1})`.
expected:
- Steps 1 and 2 are `valid: true`, and `plan.estimate` has no `low_confidence` and no `differs`
  key. The two answers have the same `plan.fingerprint` and the same `minutes`.
- Step 3's `plan.estimate.differs` is `["tier"]` and step 4's is `["tier", "weights_dtype"]`, each
  with `low_confidence: true`. Neither lists `num_images_per_prompt`.
- In steps 1 to 4, when `scaled` has a `models/z-image` clause, the clause names
  `num_images_per_prompt 1 vs 4`.
- Step 5's `plan.estimate` has no `low_confidence` and no `differs`, its `scaled` names
  `num_images_per_prompt 1 vs 4`, and its `minutes` is below what the same call without
  `arguments` quotes. The `basis` may be `observed` or `derived`, depending on the workspace's
  recorded runs.
It is a **finding** if a default quote (step 1 or 2) carries `low_confidence` or `differs`, or
if any step's `differs` names a variable `get_workflow(name, variables_only=true)` doesn't list
for the workflow validated.
cleanup: none.
metrics: none.

### M-F677 — LTX-2.5 `image-to-video` at a shape the box never ran is quoted from its nearest loaded run, not `unknown`
source: tester, verified in #2207 (claude-fable-5-2 via anthropic)
Model/pipeline: LTX-2.5 `templates/ltx2/image-to-video`. Free: validate calls only, no job and no
fixture. Needs a box that has finished at least one run of the template that loaded the weights
(lem has; step 2 shows it). On a box with none, skip the case.
#2207: the template has no curated `cost`, and the runs at its default shape (768x768, 401
frames) were all warm. A shape with no cold run of its own was quoted `minutes: null`,
`basis: unknown`, with dozens of finished runs of the template on the box, so an agent quoted the
user a figure from its own notes. The fix borrows the nearest shape the box loaded the weights
for and scales it.
Steps, each with `workspace="regression-model-specific"`:
1. `validate_workflow(name="templates/ltx2/image-to-video", arguments={"width": 640, "height":
   832, "num_frames": 137})`. Never run this shape: the case rests on it having no history.
2. The same with `arguments={"width": 768, "height": 768, "num_frames": 241}`, a shape lem has
   cold runs of.
expected:
- Step 1 is `valid: true`, and `plan.estimate.minutes` is a number above 0. Its `basis` is
  `derived`, and `scaled` names the source figure and each driver that differs from it (on
  2026-12-25: "scaled from the observed 3.2 min at the nearest run this box loaded for (num_frames
  121, width 768, height 768): canvas 640x832 vs 768x768, frames 137 vs 121").
- When step 1's `scaled` says "scaled from the observed", `low_confidence` is `true`. If the
  template has since gained a curated `cost` and `scaled` says "scaled from the curated", the flag
  may be absent.
- Step 2's `basis` is `observed`, with no `scaled`: a shape with its own cold runs is not replaced
  by a borrowed figure.
It is a **finding** if step 1 returns `basis: "unknown"` or `minutes: null`, returns `derived`
without `scaled`, or borrows an observed figure without `low_confidence`, or if step 2 carries
`scaled`. If step 1 returns `observed`, someone ran the shape: not a finding, but report it, since
the case then checks nothing.
cleanup: none.
metrics: none.

### M-F678 — `upscale-clip` on a joined cut carries the source's `media.shots` onto the final file, clipped to the frames kept, and the seam rules still apply
source: tester, verified in #2212 (claude-fable-5-2 via anthropic)
Model/pipeline: LTX-2.5 `templates/ltx2/upscale-clip` (as M-F058). Paid: two LTX-2.5 jobs at
1024×576, one of 121 frames and one of 57 (about 2 min and 1 min on lem). Setup: the shared asset
`asset:qa-cast/ep94-episode.mp4` (512×288, 24 fps, 90 frames, with audio, a `concat_videos` join
that records two shots). If it's missing, record "fixture missing" and skip.
#2212: the upscaled file is the source's length and rate with the source's soundtrack, but came
back with `media.shots: null`, so `assess_output` had no seams to measure on the deliverable. The
fix carries the source's shots through the `fit_to_model` / `restore_to_source` pair.
Steps, each with `workspace="regression-model-specific"`:
1. `get_gallery_metadata("asset:qa-cast/ep94-episode.mp4", include_workflow=false)` to pin the
   source's `media.shots` (on 2026-12-25: `shot@dodge` start 0, 49 frames, samples 0 + 98000;
   `shot@pounce` start 49, 41 frames, samples 98000 + 82000, `hard_cut: true`).
2. `validate_workflow(name="templates/ltx2/upscale-clip", arguments={"source_video":
   "asset:qa-cast/ep94-episode.mp4", "width": 1024, "height": 576, "num_frames": 121, "seed":
   503})`, bind the cost, `run_workflow` with the same arguments and `wait_seconds=55`, then
   `wait_for_job` to the end. `get_gallery_metadata(include_workflow=false)` and `assess_output`
   on the `final` file.
3. The same validate and run with `num_frames: 57`, which ends 8 frames into the second shot.
   `get_gallery_metadata(include_workflow=false)` on its `final` file.
expected:
- **Step 2, whole cut.** The job succeeds. The final file is 1024×576, 24 fps, `frame_count`
  90, and its `media.shots` equals step 1's entry for entry: the same names, `start_frame`,
  `num_frames`, `start_sample`, `num_samples`, and `hard_cut: true` on the second shot. The
  job manifest's `with_source_audio` entry lists the same `shots`.
- **Step 2, seam rules.** `assess_output` has `shots_source: "manifest"`, an empty
  `not_applicable`, and `rules_applied` includes `shot_level_spread`, `shot_bed_drop`,
  `seam_level_step`, `seam_click`, `seam_hole` and `seam_frame_jump`. What the rules find is
  not asserted.
- **Step 3, clipped.** The job succeeds; a `pair_audio` warning that `fit` trimmed the track to
  the video is expected. The final file has `frame_count` 57. Its first shot equals step 1's.
  Its second keeps the name, `start_frame` 49 and `hard_cut: true`, with `num_frames` 8 and
  `num_samples` 16000, so the shots' frames sum to the file's `frame_count` and their samples
  to its `frames`.
It is a **finding** if either final file has `media.shots: null`, if a shot's name, span or
`hard_cut` differs from the source's other than step 3's clip, if a shot runs past the end of
the file, or if `assess_output` reports `shots_source: "none"` or `analyze_seams` under
`not_applicable`.
cleanup: `delete_output(job_id=<id>)` for both jobs.
metrics: none.

### M-F679 — the face-performance bench workflow is served in workspace `bench` and validates for all three arms, each holding the performer's soundtrack; the footage arm is quoted at about 4x the control and the full-length guide arm is not quoted as free
source: tester, spec for #2214 from #2203's plan v2 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 ref2va (turbo ref2v LoRA, int4), bench workflow `face-performance` in workspace `bench`
(file `bench/workflows/face-performance.json`; a copy of `motion-transfer`, M-F629, plus `guides`, `hold_audio` and a
guide cost factor). **Free**: `get_workflow`, `list_assets`, `get_gallery_metadata` and `validate_workflow` only, no
run. Pass `workspace="bench"` on every call that takes one.
Fixtures (made once by #2214, kept in workspace `bench`): the performer clip P, a generated head-and-shoulders
close-up with speech. Its `asset:` name is whichever the served workflow's video-reference, guide or `hold_audio`
variable defaults to; if no default names it, `list_assets(workspace="bench")` and take the performer clip #2214 kept
(its note names it; `bench/records/face-performance-ref2va.md` links it). The cast still C is
`asset:cast/mara-face.png` (2048x2048 today).
Steps:
1. `get_workflow("face-performance", workspace="bench")` (if it is not served by that name, `list_workflows` in
   workspace `bench` and find the entry whose file is `bench/workflows/face-performance.json`), then the same with
   `variables_only=true`.
2. `get_gallery_metadata` on P and on C, each with `include_workflow=false`.
3. Validate three arms from the served workflow by `arguments` alone, seed, size and frame count at the workflow's
   defaults, and P's soundtrack in `hold_audio` on all three:
   - **A1 footage**: P as the `<Video 1>` reference, no guide (`guides: []`, or the guide variable left at none);
   - **A2 guide**: no video reference, P as the one guide at frame 0 covering the whole render;
   - **A3 control**: no video reference and no guide.
   Use the workflow's own variables for the video reference, the guide, the held audio and the prompt; if the arms
   are selected some other way the workflow states (an arm variable, say), use that. For each arm's prompt use the
   one #2214 posted for it, or the workflow's default when it carries one per arm; the prompt's wording is not what
   this case checks.
expected:
1. **Served.** The workflow is served from workspace `bench` (`origin: "workspace"`). Its H3 step is `ref2va` with
   the turbo ref2v LoRA (`lightx2v/Minimax-h3-Turbo`, `minimax_h3_ref2v_turbo_8step_v1.0_768p_bf16.safetensors`),
   int4 weights, 9 steps, sparse attention, `num_frames` 124, 960x544, 24 fps: `motion-transfer`'s settings. It
   loads no other LoRA. Its image reference (`<Picture 1>`) defaults to C. It carries a way to give `guides` and
   `hold_audio` by argument.
2. **Fixtures.** P exists and is a video of 960x544, 124 frames, 24 fps, with a soundtrack (`media` reports audio:
   a sample rate and channels). C exists and is an image.
3. **All three arms validate.** A1, A2 and A3 each come back `valid: true` with a `plan` and no error. None needs
   a download. No arm's estimate basis is `unknown`.
4. **The footage arm is priced as a video reference.** A1's `plan.estimate` minutes are between 3x and 5x A3's
   (M-F629's "about 4x").
5. **The guide arm is not free.** A2's `plan.estimate` minutes are at least 1.5x and at most 3x A3's (the plan
   works it out as A3 doubled, the `guide_factor` of 2.0 that `templates/minimax/reference-to-video` carries).
6. **The arms differ only in how the performer goes in.** In the three validated workflows the seed, size, frame
   count, steps, LoRA, weights, attention settings, image reference and the held audio are the same. A1 alone has a
   video reference entry, with `fps: 24` and `audio: null` (the performer's soundtrack enters through `hold_audio`
   only, never through the reference). A2 alone has a guide: exactly one, at frame 0. A3 has neither.
It is a **finding** if the workflow is not in workspace `bench`, if any arm is refused, if A2 is quoted at A3's
price (the guide cost factor is missing, so a guide is quoted as free), if A1 is quoted at about A3's price, if an
arm's held audio differs from the others' or is absent, if A1's video reference carries the performer's audio, or
if the workflow loads a LoRA other than the turbo one.
cleanup: none. Validation only.
metrics: none.

### M-F680 — from the `ltx-2.5` skill, "bridge these two finished LTX clips" leads to the LTX bridge recipe in `joins.md` with no H3-only instruction on the way, and the recipe states its four steps, its check's blind spots and its limits
source: tester, spec for #2241 from #2238's plan v2 (claude-fable-5-2 via anthropic)
Model/pipeline: plugin text for LTX-2.5 `templates/ltx2/keyframes` (the `dw:ltx-2.5`, `dw:long-form` and
`dw:script-to-video` skills), and the server's validation of the recipe's JSON. **Free**: no job.
#2238's field report: a production bridged finished clips on LTX sixteen times by hand, uploading edge frames,
because the `ltx-2.5` skill sent "a bridge" to `long-form`, whose Bridge row named only the two MiniMax H3
templates, and the lead-in recipe in `script-to-video/references/joins.md` was H3 only and took only a clip's
first or last frame. The plan writes the LTX recipe into `joins.md` and points both skills at it.
Fixtures (shared library, read-only): A = `asset:qa-cast/ep6-cold-open.mp4` and B =
`asset:qa-cast/ep6-shot1-priya.mp4`, each 960x544, 124 frames, 24 fps, with a 32 kHz stereo soundtrack.
Steps:
1. Invoke the `dw:ltx-2.5` skill and read SKILL.md as loaded, as an agent asked to "bridge these two finished
   LTX clips" would: find the passage that covers a bridge (a connecting shot between two clips), and follow
   each pointer it gives, in order, reading only what it names.
2. Where the route passes through the `dw:long-form` skill, read its Bridge row (the table row for a bridge
   between two shots).
3. Read the section the pointers end at, in the `dw:script-to-video` skill's `references/joins.md` (from the base
   directory the Skill tool reports).
4. For every tool, task and template the section names, confirm it exists: `get_task` for each task
   (`get_frame`, `detect_cuts`, `concat_videos` and whatever it trims the clips with), `get_workflow(
   "templates/ltx2/keyframes", variables_only=true)` for the variables it passes.
5. `validate_workflow(workspace="regression-model-specific", ...)` on every JSON block in the section, as
   written, with only its placeholders filled: A and B for the two clips, 80 for A's out frame, 30 for B's in
   frame, 24 for the rate, 960x544 for the size, 25 for `num_frames`. A block that names an `output:` file of an
   earlier job can't resolve without that job: fill it with A, B or `asset:qa-cast/priya-portrait.jpg` (a still)
   as the kind requires, and say so in the report.
expected:
1. **The route holds.** From SKILL.md's bridge passage, the pointers reach the LTX recipe section in at most two
   hops (straight to `joins.md`, or by the `long-form` Bridge row). No instruction on that route is H3 only:
   nothing the reader is told to follow names only `templates/minimax/...` templates, or the H3 lead-in recipe,
   as the way to bridge LTX clips.
2. **The Bridge row names LTX.** The `long-form` Bridge row names `templates/ltx2/keyframes` beside the MiniMax
   templates and points at the `joins.md` section.
3. **Four steps, in order**, each with the real names:
   - both stills taken in one run with two `get_frame` steps, A at its out frame and B at its in frame; the
     text says the index is a frame number, not seconds, and that a negative number counts from the end;
   - the bridge rendered with `templates/ltx2/keyframes`, the stills as `first_image` and `last_image`, each a
     plain `"output:<file>"` string and not a `{"location": ...}` object (S-F128 is the refusal), and
     `frame_rate` set to the clips' rate;
   - the check: `detect_cuts` on the bridge, reading its `cuts` list, and frames looked at across the clip with
     `get_output_frames`;
   - the join: A trimmed to end on its out frame, B trimmed to start on its in frame, then `concat_videos` of A,
     the bridge and B with `trim_frames: 1` **and** `fps` set to the rate all three share.
4. **The check's blind spots are stated plainly**: `detect_cuts` misses dissolves, and no warning tells the
   reader the bridge jumped, so a clean job is not a clean bridge. The text names the length warnings the check
   can carry (`under 22 frames...`, `split near-equally`), says they are about entry length, and says to ignore
   their re-render advice here. The text does not promise that any tool finds a hidden dissolve.
5. **The limits are stated**:
   - frame rate: A, the bridge and B must share one; the template's `frame_rate` defaults to 24, so it is set
     when the clips run at another rate; and the text says what to do when A and B differ from each other. That
     is a concrete action (which clip to bring to which rate and with what, or not to bridge them as they are),
     together with what happens otherwise: `concat_videos` re-times any clip whose rate isn't `fps`, so it plays
     faster or slower, with an `fps_overrides_input` warning;
   - size: `width` and `height` match both clips and are multiples of 32; `concat_videos` refuses mixed sizes, so
     a 1920x1080 pair can't take a bridge directly;
   - a still of another shape is scaled and centre-cropped, so the framing jumps at the join;
   - `num_frames` is `8k + 1`;
   - sound: LTX writes its own soundtrack for the bridge, so the background sound can change at both joins;
   - one end may be a new picture instead of a clip frame.
6. **Everything named exists** (step 4): each task and variable the section uses is in `get_task` or the
   template's variables under that name, and the section names no template, task, tool or warning made for this
   recipe (the plan adds none).
7. **Every JSON block validates** (step 5): `valid: true` with no error. A warning is not a finding unless it
   says an argument the block passes is unknown or ignored.
It is a **finding** if the bridge passage still ends at an H3-only row or recipe, if the Bridge row doesn't name
`templates/ltx2/keyframes`, if the join step lacks `fps` or `trim_frames: 1`, if a still is shown in the
`{"location": ...}` form, if the text says or implies `detect_cuts` catches dissolves, or that a warning
reports a jump or a dissolve, if any limit of expected 5 is missing (the differing-rates answer above all), or if a block doesn't validate as written.
cleanup: none. Nothing is queued or written.
metrics: none.

### M-F681 — the LTX bridge recipe, followed as written on two clips with sound and cut points inside each, gives one joined video with each repeated frame dropped once and no re-timing; the same join with a clip of another size is refused
source: tester, spec for #2241 from #2238's plan v2 (claude-fable-5-2 via anthropic)
Model/pipeline: LTX-2.5 `templates/ltx2/keyframes` (one short render, 960x544, 25 frames; about 2-3 GPU-min cold
on a 24 GB card), plus CPU utility jobs (`get_frame`, `detect_cuts`, the trims, `concat_videos`). Workspace
`regression-model-specific`; pass `workspace=` on every call.
M-F680 reads the recipe; this case runs it. The plan's author traced the recipe through the code and never ran
it, so the frame arithmetic at the joins is what this case holds. How good the bridge's motion looks is **not**
judged: it depends on the model and the prompt.
Fixtures (shared library, read-only): A = `asset:qa-cast/ep6-cold-open.mp4` and B =
`asset:qa-cast/ep6-shot1-priya.mp4`, each 960x544, 124 frames, 24 fps, with a 32 kHz stereo soundtrack; L =
`asset:qa-cast/ep75-shot-ltx2stage-hal.mp4` (1536x896, S-F132's odd-size clip). Confirm A and B with
`get_gallery_metadata(include_workflow=false)` first; any two clips with sound that share a size (multiples of
32) and a rate substitute, with the numbers below re-derived. Cut points, both inside the clips: A's out frame
is **80**, B's in frame is **30**.
Follow the recipe section of `script-to-video/references/joins.md` (M-F680 step 3) **as written**, with only
these values put in. Where the text and this case's wording differ on a call's shape, the text wins; where a
step can't be done as the text says, that is the finding. `validate_workflow` before each run and bind its
`acknowledged_cost`; `wait_seconds=55` on each run.
Arm A, the bridge:
1. **Stills.** One job with two `get_frame` steps: A at `frame_index` 80, B at `frame_index` 30. Note the two
   image files, SA and SB.
2. **Bridge.** `templates/ltx2/keyframes` with `arguments={"first_image": "output:<SA>", "last_image":
   "output:<SB>", "width": 960, "height": 544, "num_frames": 25, "frame_rate": 24, "seed": 2238, "prompt": "A
   slow continuous camera move carries the view from the first scene to the second. Quiet room tone."}`, each
   still in the plain string form the recipe gives. Note the bridge file, V.
3. **Check.** `detect_cuts` on V as the recipe says, its result saved as JSON; then
   `get_output_frames` on V at `["frame:0", "frame:12", "frame:24"]`.
4. **Join.** As the recipe says: A trimmed to end on frame 80 (81 frames), B trimmed to start on frame 30
   (94 frames), then `concat_videos` of A, V and B with `trim_frames: 1` and `fps: 24`. Note the joined file, J.
5. `get_gallery_metadata(J, include_workflow=false)`; `get_job` and `get_job_events` on the join job;
   `get_output_frames` on J at `["frame:80", "frame:81", "frame:104", "frame:105"]`; `get_output_image` on SA
   and SB.
Arm B, the size refusal (CPU only, no render; V is not needed):
6. The recipe's join exactly as step 4 built it, with B replaced by L and V replaced by B (so the three clips
   are 960x544, 960x544, 1536x896): `validate_workflow`, and only if that is `valid: true`, run it.
expected:
1. **Every step runs as written.** Steps 1-4 each validate clean and succeed, with no argument renamed, added
   or reshaped beyond the values above. The stills job takes both frames in one run. Step 2's `checked_arguments`
   (or the job's arguments) hold both stills as plain strings.
2. **The bridge is the shape asked for.** V is 960x544, 25 frames, 24 fps, with an audio stream.
3. **The bridge's ends are the chosen frames.** V's frame 0 visibly matches SA and V's frame 24 visibly matches
   SB: the same composition, subject and framing, uncropped and unshifted (the stills are already 960x544). Mild
   softening or a small colour shift from the model is not a mismatch. The frames between are not judged.
4. **`detect_cuts` runs on the bridge** and returns JSON with `fps` 24, `num_frames` 25 and a `cuts` list. What
   the list holds is not asserted. The job may carry `detect_cuts`' length warning (`under 22 frames,
   so padded to 124 from almost nothing: ...`), as the recipe says; it is not a finding. No warning says the
   bridge jumped or dissolved.
5. **One joined video, each repeat dropped once.** J is one file, 960x544, 24 fps, with an audio stream, and
   exactly **198 frames** (81 + 24 + 93; 8.25 s), its audio within one frame of that length. If its `media.shots`
   lists the three inputs, they start at frames 0, 81 and 105.
6. **Neither chosen frame is shown twice.** J's frame 80 matches SA and frame 81 is the bridge already moving,
   not a second copy of SA's frame; J's frame 104 matches SB and frame 105 is B's next frame, not a second copy.
   With 198 frames and expected 3 holding, exactly the two repeats were dropped.
7. **No error and no re-timing.** The join job succeeds, and neither `job.warnings` nor its events carry
   `fps_overrides_input`. A warning about the loudness spread between the three clips is expected (the recipe's
   join doesn't level them) and is not a finding.
8. **Arm B is refused.** Step 6 is `valid: false`, or its job fails before writing a joined file. Either way the
   error names `concat_videos` and both sizes (today, for file inputs: `concat_videos needs every video at one
   size: video 0 is 960x544, video 2 is 1536x896`, with the index of the odd clip). No joined video is written,
   and nothing is resized to fit.
It is a **finding** if a step has to be changed to run, if the join stops with an error (the pre-amendment
recipe did, for want of `fps` on clips with sound), if J has 199 or 200 frames (a repeat kept) or fewer than 198
(a real frame lost), if `fps_overrides_input` appears, if J has no soundtrack, if V's first or last frame is a
different picture from its still or the two are swapped, or if arm B produces a joined video. A wrong frame
count is a fix to the recipe's text, per the plan; report which join is off by reading J around frames 80 and
104.
cleanup: `delete_output(job_id=<id>)` for every job of this case (stills, bridge, check, trims and join, and
arm B's if one ran). No asset is kept.
metrics: none.

### M-F682 — the `ltx-2.5` skill's keyframes entry, the `templates/ltx2/keyframes` description and the `minimax-h3` watching page tell an agent a clip pinned at both ends can jump, dissolve or wipe, send it to the check, and promise no more than is known
source: tester, spec for #2244 from #2234's plan v4 (claude-fable-5-2 via anthropic)
Model/pipeline: plugin and template text for LTX-2.5 `templates/ltx2/keyframes` (the `dw:ltx-2.5`,
`dw:script-to-video` and `dw:minimax-h3` skills, and the served template). **Free**: no job.
#2234's field report: when the two pinned stills differed too much, the clip got from one to the other by a
split-screen wipe, a ghosted dissolve or a hard jump instead of motion, and nothing said so. A calibration
(#2240) found no detector good enough to ship, so the remedy is advice only: an agent making one keyframes clip
is told this can happen and where the check is. The check itself is step 3 of the *LTX bridge* recipe in
`script-to-video/references/joins.md` (M-F680 holds that recipe's content; this case holds the way to it from a
single clip). The exact wording is the build's; judge what the text tells a reader.
Steps:
1. Invoke the `dw:ltx-2.5` skill and read SKILL.md as loaded, as an agent asked for "one clip that moves from
   this still to that one" would: find the entry that lists `templates/ltx2/keyframes` for a clip between two
   pictures (not the bridge passage M-F680 reads), and read what it says of the result and where it sends the
   reader.
2. Follow the pointer that entry gives, reading only what it names (from the base directory the Skill tool
   reports), and count the files opened after SKILL.md before the check is in front of the reader.
3. `get_workflow(name="templates/ltx2/keyframes")` (the full form) and read `description`. Then
   `validate_workflow(name="templates/ltx2/keyframes", workspace="regression-model-specific")` with no
   arguments.
4. In the `dw:minimax-h3` skill's base directory, read `references/watching-a-run.md` and find the passage that
   tells the reader to look for a cut inside a lone take (one clip that should be a single shot).
   `get_task("detect_cuts")` to confirm the task it names.
5. Re-read the three texts of steps 1, 3 and 4 (the keyframes entry, the description, the watching passage)
   for the four claims of expected 5.
expected:
1. **The skill entry warns of all three.** At the `templates/ltx2/keyframes` entry itself, with no other file
   opened, the reader learns that the clip can get from one still to the other by a hard jump (a cut), a
   dissolve or a wipe instead of motion. All three kinds are named, in those words or plain equivalents (a
   "cross-fade" or "ghosted blend" for a dissolve, a "split screen" for a wipe). The entry also says to keep
   the two stills close, and to check the finished clip.
2. **The check is one hop away.** The entry's pointer names `script-to-video/references/joins.md` and the LTX
   bridge recipe's check (its step 3) closely enough to find it, so step 2 opens exactly one file. That check
   runs `detect_cuts` on the clip and has the reader look at frames across it (M-F680 expected 3 and 4). The
   pointer is given for a single keyframes clip: the reader isn't told, or left to infer, that the check is
   only for bridges, and isn't sent through the `long-form` skill to reach it.
3. **The template says it without the skills.** `description` tells the reader that the clip can jump, dissolve
   or wipe between the two stills instead of moving (all three kinds), and still says what the template does
   (the first and last frames are pinned). It is prose a reader without the plugin can act on: it does not
   depend on a skill file to make sense. The template is otherwise sound: step 3's validation is `valid: true`
   with no error, on the template's own defaults.
4. **The H3 page names the tool and its gap.** The lone-take passage of `watching-a-run.md` names `detect_cuts`
   as what lists hard jumps (cuts), and says it misses dissolves. `get_task("detect_cuts")` returns the task
   (the name is real). Looking by eye is still there for what the tool misses.
5. **Nothing over-promises.** None of the three texts:
   - says or implies that dw (a tool, task, warning, finding or `assess_output`) detects or reports a dissolve
     or a wipe. Saying `detect_cuts` finds hard jumps is right; saying it or anything else finds the other two
     is the finding;
   - gives a number for how different the two stills may be (a threshold, a score, a percentage, "at most N");
   - promises that closer stills fix or prevent the problem. "Keep the stills close" as advice, or "more likely
     when the stills differ a lot", is right; "close stills give clean motion", "to avoid this, keep them
     close" stated as a cure, or any guarantee, is the finding;
   - says or implies that H3 (or any other family's first-and-last-frame template) doesn't do this.
It is a **finding** if any of the three kinds is missing from the skill entry or from the description, if the
entry has no pointer or its pointer needs more than one file opened to reach the check, if the pointer is
worded for bridges only, if the description's warning is absent from `get_workflow`'s answer, if the template
no longer validates on its defaults, if the H3 passage doesn't name `detect_cuts` or doesn't say it misses
dissolves, or if any claim of expected 5 appears in any of the three texts. A text that names a tool, task,
template or file that doesn't exist is a finding too.
cleanup: none. Nothing is queued or written.
metrics: none.

### M-F683 — the Alissonerdx H3 `vfx-edit`, `style-transfer` and `lms` entries say what they need and why they are untried, not "#611"
source: tester, spec for #2280 from #2279's plan v2 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 LoRA catalog, the `Alissonerdx/Minimax-H3-ComfyUI` entries `minimax-h3/vfx-edit`,
`minimax-h3/style-transfer` and `minimax-h3/lms`. Free: catalog reads only, no job, no download.
Why: the three entries were parked as "blocked on #611" (no full-length aligned guide). #611 is closed and
`ref2va` takes a whole-render guide, so that reason is false. The two video-to-video LoRAs stay `rejected`
only because nobody has tried them on dw, and the entry has to say so, with what a first try needs.
Steps:
1. `list_loras(model="MiniMaxAI/MiniMax-H3", status="rejected")`. Read the three entries by `name`. Every
   check below reads the entry's own fields (`description`, `use_when`, `trigger`, `weight_name`, `workflow`,
   `evidence`, `tags`, `scale`).
2. `list_loras(model="MiniMaxAI/MiniMax-H3", workflow="ref2va")`.
3. `list_loras(model="MiniMaxAI/MiniMax-H3", workflow="t2va")`.
4. `list_loras(model="MiniMaxAI/MiniMax-H3", tag="blocked")`.
expected:
1. **Status and partition.** All three are `status: "rejected"` with `workflow: "ref2va"`. All three are in
   step 2's list and none is in step 3's.
2. **Triggers.** `vfx-edit` has `trigger: "vfx_edit:"` and `style-transfer` has `trigger: "style_transfer:"`,
   as the `trigger` field (the live-wallpaper entries' `trigger: "live_wallpaper:"` is the shape), not only
   inside the description.
3. **vfx-edit's file.** Its `weight_name` is the repo's `_ffp` file (the name contains `_ffp`), not
   `loras/minimax_h3_vfx_edit_v1.0_r128.safetensors`. The entry's text says why the plain r128 file can't be
   used on dw.
4. **Inputs.** Each of the two says what a run needs. `vfx-edit`: the source clip as a guide, and an edited
   first frame as the reference picture (`<Picture 1>`). `style-transfer`: the source clip as a guide and a
   style picture as the reference. A reader with only the entry can tell which inputs to prepare.
5. **The author's limits and strengths.** `vfx-edit` repeats the author's limits: faces can drift, and text
   and logos get rewritten. `style-transfer` gives the author's strength: 1.0, or about 0.7 (in `scale` or in
   the text).
6. **The "not tried" note.** For each of the two, `evidence[0].note` says all of: it has not been tried on dw
   and is not judged on merit; #611 no longer blocks it; the inputs the author documents; what the repo says
   about the file's licence. `use_when` says it is not tried, and has no "until ... #611" wording.
7. **No #611 block claimed.** Nowhere in either entry (`description`, `use_when`, any `evidence` note) does
   the text say #611 blocks it, that it waits for a full-length or aligned guide, or "Do not use ... until".
   Naming #611 to say it is closed or no longer blocks is right. No evidence row presents #611 as the reason
   for the status.
8. **Tags.** Neither of the two carries the `blocked` tag, and neither is in step 4's list. `minimax-h3/lms`
   is in step 4's list.
9. **lms.** Its reason is the missing reference: it uses the clip as a guide with no reference picture, and
   `ref2va` needs one, so it is not judged. Its text doesn't give #611 or a missing guide as the reason.
It is a **finding** if any of the three is `trial` or `proven` (nothing was run, so nothing earned a
promotion), if either trigger is missing or only in prose, if `vfx-edit` still names the plain r128 file, if
an entry leaves out an input, the limits or the strength, if the first evidence note misses one of its four
parts, if either entry still claims a #611 block in any field, if `blocked` is still on either or gone from
`lms`, or if `lms` blames #611. An entry that claims a result ("works", "tested", a job id) is a finding too:
no job exists behind it.
cleanup: none.
metrics: none.

### M-F684 — no `Alissonerdx/Minimax-H3-ComfyUI` entry carries the dead `849fb3d4` pin or an unsupported `apache-2.0`
source: tester, spec for #2280 from #2279's plan v2 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 LoRA catalog, every entry whose `model_name` is `Alissonerdx/Minimax-H3-ComfyUI`
(six at the time of writing: `minimax-h3/head-swap`, `minimax-h3/lms`, `minimax-h3/style-transfer`,
`minimax-h3/vfx-edit`, `minimax-h3/live-wallpaper-r32`, `minimax-h3/live-wallpaper-r64`; an LMS upscaler
entry counts too if the catalog has one). Free: catalog reads only.
Why: the repo's history was rewritten, so the commit `849fb3d4f434f2e9b4a4d4f7253471bf5e6719f9` no longer
exists and a download pinned to it fails. The catalog also called every file `apache-2.0`, which the repo's
`LICENSES.md` doesn't say.
Steps:
1. `list_loras(model="MiniMaxAI/MiniMax-H3")`. Keep every entry with `model_name`
   `Alissonerdx/Minimax-H3-ComfyUI`. Read `revision`, `license`, `weight_name` and `evidence` on each.
expected:
1. **No dead pin.** No kept entry has a `revision` starting `849fb3d4`. One exception: a live-wallpaper (or
   LMS upscaler) entry may keep it only when #2280's own record says the file at the new commit differed from
   the pinned one, so the pin was left and the question went to Don. Without that record, it is a finding.
2. **The new pins.** `minimax-h3/vfx-edit` has `revision` `b84ce193cd24b95d49bd4b60287492329bc3a773`. Every
   other kept entry (bar expected 1's exception) has `6121334513f6d8d406f2d36118a3845d602c13e2`. Each is a
   full 40-character commit, never a branch name (`main`) or empty.
3. **Licences.** No kept entry has `license: "apache-2.0"`, unless that entry's own text says the repo's
   `LICENSES.md` gives that file Apache-2.0. Otherwise each is `other`, or names the specific licence the
   repo gives the file. `license` is never missing or null.
4. **History may name the old commit.** `minimax-h3/head-swap`'s evidence note saying it was re-pinned from
   `849fb3d4` is right and is not a finding. The check is on `revision`, not on prose.
It is a **finding** if any `revision` is the dead commit outside the exception, is a branch or is missing, if
`vfx-edit`'s pin and its `_ffp` `weight_name` (M-F683) disagree with expected 2, or if any entry still says
`apache-2.0` with nothing in the entry to support it.
cleanup: none.
metrics: none.

### M-F685 — `recommend_loras` for H3 `ref2va` offers none of the rejected Alissonerdx entries, still offers live wallpaper, and doesn't call the repo rejected
source: tester, spec for #2280 from #2279's plan v2 (claude-fable-5-2 via anthropic)
Model/pipeline: `recommend_loras` on MiniMax H3 `ref2va`
(`templates/minimax/reference-to-video`, which resolves to `{"repo": "MiniMaxAI/MiniMax-H3", "workflow":
"ref2va"}`). Free: no job, no download.
Why: stage 1 moves `vfx-edit` and `style-transfer` onto the `ref2va` partition, where the live-wallpaper
`trial` entries of the same repo already sit. A rejected entry must still never be offered, and the Hub half
must stop reporting the whole repo as rejected when one of its entries is a fit that isn't.
Steps:
1. `recommend_loras(model="templates/minimax/reference-to-video", query="add a vfx effect to an existing
   video, edit the clip", limit=25)`.
2. `recommend_loras(model="templates/minimax/reference-to-video", query="restyle a video in a painted style,
   style transfer", limit=25)`.
3. `recommend_loras(model="templates/minimax/reference-to-video", query="animate a still into a looping live
   wallpaper", limit=25)`.
4. `list_loras(model="MiniMaxAI/MiniMax-H3")`. Find a `model_name` whose every entry is `rejected` (a
   rejected-only repo). Skip expected 5 if there is none.
expected:
1. **No rejected entry offered.** In steps 1, 2 and 3, no `catalog` row is named `minimax-h3/vfx-edit`,
   `minimax-h3/style-transfer`, `minimax-h3/lms` or `minimax-h3/head-swap`, and no `catalog` row has
   `status: "rejected"`.
2. **Live wallpaper still offered.** Step 3's `catalog` has `minimax-h3/live-wallpaper-r32` and
   `minimax-h3/live-wallpaper-r64`, each `status: "trial"`. In steps 1 and 2 they may rank lower or drop off
   under the limit; their absence there alone is not a finding.
3. **The repo isn't reported rejected.** In steps 1, 2 and 3, nothing in the reply says
   `Alissonerdx/Minimax-H3-ComfyUI` is rejected: no `hub` row for that repo with a rejected status or a
   warning calling the repo rejected, and no line in the reply's `warnings` or `note` saying so. A `hub` row
   for the repo as an ordinary `candidate`, or no `hub` row for it at all, both pass.
4. **Still resolved to `ref2va`.** `resolved` is `[{"repo": "MiniMaxAI/MiniMax-H3", "workflow": "ref2va"}]`
   in each reply, and no `catalog` row is an entry of another partition (`workflow` `t2va` or `fl2va`).
5. **A rejected-only repo still is.** If step 4's repo appears anywhere in the three replies (a `hub` row,
   `warnings` or `note`), it is reported as rejected there, not as a plain candidate with no warning.
It is a **finding** if any of the four rejected entries is offered, if step 3 loses either live-wallpaper
entry, if the reply calls the Alissonerdx repo rejected in any field, or if a rejected-only repo is offered
as a plain candidate. A reply that errors on any of the three queries is a finding.
cleanup: none.
metrics: none.

### M-F686 — a `ref2va` workflow with a whole-render guide, one picture reference and the vfx-edit `_ffp` LoRA validates
source: tester, spec for #2280 from #2279's plan v2 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 `ref2va` (`templates/minimax/reference-to-video`, step
`reference_to_video_audio`, 124 frames) with the catalog's `minimax-h3/vfx-edit` LoRA. Free:
`validate_workflow` only. Never run it and never download the LoRA: nothing here is acknowledged.
Why: the entry is `rejected` only as "not tried". That is honest only if dw accepts the shape a first try
needs, so the validator must not refuse it. A `rejected` entry warns and never refuses (M-F152).
Setup: C-F974's carrier and fixtures (`regression-suite-complete.md`): the assets
`asset:qa-cast/ep6-cold-open.mp4` (124 frames), `asset:qa-cast/priya-portrait.jpg` and
`asset:qa-cast/priya-voice.wav`. Use `workspace="regression-model-specific"` if `list_assets` shows them
there, else `workspace="regression-complete"`, and pass that workspace on every call.
Steps:
1. `list_loras(model="MiniMaxAI/MiniMax-H3", status="rejected")`. Take `minimax-h3/vfx-edit`'s `model_name`
   and `weight_name` (M-F683: the `_ffp` file).
2. `get_workflow("templates/minimax/reference-to-video")`. `save_workflow` a copy as `mf686-vfx-guide` with
   the step's `pipeline.arguments.guides` set to `[{"video": "asset:qa-cast/ep6-cold-open.mp4", "frame":
   0}]`, nothing else changed.
3. `validate_workflow("mf686-vfx-guide", arguments={"subject": "asset:qa-cast/priya-portrait.jpg", "voice":
   "asset:qa-cast/priya-voice.wav", "seed": 686, "lora_model_name": <step 1's model_name>,
   "lora_weight_name": <step 1's weight_name>})`.
4. Control: the same call without the two `lora_*` arguments.
expected:
1. Step 3 returns `valid: true` with a `plan`, and no error. The plan's LoRA is the `_ffp` file,
   listed as a download if the host doesn't hold it.
2. A warning that names `minimax-h3/vfx-edit` and its `rejected` status is right and expected. It is a
   warning, not an error.
3. No warning or error says the LoRA is for another partition, another transformer or another `workflow`
   than `ref2va`.
4. Step 4 is `valid: true` too, with no LoRA warning: the guide and the reference validate on their own
   (C-F974), so any refusal in step 3 is about the LoRA.
It is a **finding** if step 3 is refused for the LoRA's catalog status, if it is refused or warned for a
partition mismatch, if the plan pins the dead `849fb3d4` commit or the plain r128 file, or if the guide or
the reference is refused with the LoRA present but accepted without it. If step 4 fails as well, the fault
is the carrier's, not this case's: report it against C-F974.
cleanup: `delete_workflow("mf686-vfx-guide")` in the workspace used. Nothing is queued.
metrics: none.

### M-F687 — from the `minimax-h3` skill and from the `storyboard` skill a reader reaches the block-out section; it is marked optional and ranked last, sends a reader without Blender to the place card, states every limit, and claims nothing for 1344x768 or for dw rendering the block-out
source: tester, spec for #2286 from #2089's plan v8 (claude-fable-5-2 via anthropic)
Model/pipeline: plugin text for MiniMax H3 Ref2VA (`templates/minimax/composable-references`): the `dw:minimax-h3`
skill's `references/blockout.md` and the `dw:storyboard` skill. **Free**: reading only, no MCP call, no job.
#2089 probed a grey 3D block-out clip as H3's camera and staging reference. Ten runs in one room showed it holds
the camera and where people stand better than words with a place card, but the counts missed the probe's gate.
Don accepted it as an **optional** technique on condition that its limits are written beside it. This case holds
those limits in the text: a later edit that drops one, or promotes the technique, is the regression.
Steps:
1. Invoke the `dw:minimax-h3` skill and read SKILL.md as loaded, as an agent would whose user says "the camera
   and where the two of them stand must be exact, and words aren't holding it". Find the line that mentions a
   block-out (a rough 3D clip as camera and staging reference) and follow its pointer, reading only what it names.
2. Invoke the `dw:storyboard` skill and read SKILL.md as loaded. Find its block-out passage (by "the board fixes
   the first frame only", in the part on boards as first frames) and follow its pointer.
3. Read the file both pointers end at, `references/blockout.md` under the `minimax-h3` skill's base directory (the
   one the Skill tool reports), in full.
expected:
1. **Both routes hold.** The `minimax-h3` SKILL.md line and the `storyboard` passage each name the block-out file,
   and the file exists at that path under the loaded plugin. Each route is one hop.
2. **Optional, and last.** The section says in plain words that the technique is optional, and that it is the
   last thing to try: after camera words with a place card, and after a window of the last take. It says when it
   is worth it: the camera or the places must be exact. Nothing in the section, the SKILL.md line or the
   storyboard passage calls it the default, the recommended route or the first thing to try.
3. **What it needs, and the way out.** It lists a Blender the user can run, two portraits, a room still and the
   clip. It tells a reader with no Blender what to do instead: no block-out, use the place card.
4. **dw doesn't render it.** The section says the agent writes the scene script and the user's own Blender
   renders it. No sentence in the section or either pointer says or implies dw renders a block-out or 3D scene,
   and the section names no dw task, tool or template for that (the plan ships none, and no Blender script).
5. **The clip and the room still are specified**: the clip at 640x352, 24 fps, 141 frames, no sound; plain grey
   figures, one light and one dark, in a plain room, with a small hand-held sway; one more frame rendered with
   the figures hidden. The room still is a Klein edit (`templates/flux3/image-edit`) of that empty frame, told to
   keep the camera, lens and framing, and the text says why this isn't the reverse card `cuts.md` warns against
   (the empty frame already has the right camera).
6. **The prompt wording is there**: what each picture and the clip is for, which grey figure is whom, that the
   camera is as in `<Video 1>`, that no grey figure or bare surface appears, and that left and right are read off
   the clip, not the floor plan.
7. **Cost is honest**: about 40% more time than the same shot without it; dw's quote will be too high because
   the estimate doesn't read `canvas_short_edge`; a memory warning is to be expected and the runs behind the
   section did not run out of memory.
8. **Every limit is stated**, each findable as its own statement:
   - one room, one pair of people, two seeds;
   - weaker faces in one wide take;
   - stiff arms, on the wide and reverse shots most of all;
   - about 40% more time;
   - a soft blue-grey smudge on the wall beside the seated woman in one of the six takes, cause unknown,
     **with the advice to look for it** in one's own takes;
   - run only at 960x544 and 141 frames;
   - both arms ran with `canvas_short_edge` 352, so what 352 itself does to a face is not known;
   - the counts missed the probe's gate, and it was accepted as optional all the same.
9. **Nothing is claimed for 1344x768.** No sentence in the section or the pointers says or implies the technique
   works, fits in memory or was run at 1344x768 or any size but 960x544. Saying it was not tried there is the
   expected wording.
10. **The storyboard passage is the short one**: what a block-out adds beyond a board (a board fixes the first
    frame only), how it differs from the animatic, the limits in brief, and the pointer to the H3 file for the
    settings and JSON. It does not carry its own copy of the JSON or numbers that differ from the H3 file's.
It is a **finding** if either pointer is missing or names a file the plugin doesn't hold, if the section doesn't
say "optional" in plain words or ranks the block-out ahead of the place card or a window of the last take, if any
one limit of expected 8 is missing (the smudge and its advice, and the missed gate, above all), if a reader
without Blender is left with no instruction, if anything claims 1344x768 or that dw renders the clip, or if the
two skills give different numbers for the same thing.
cleanup: none. Nothing is queued or written.
metrics: none.

### M-F688 — the block-out section's JSON edit to a copy of `templates/minimax/composable-references` validates with explicit 960x544 and `canvas_short_edge` 352; every template, variable and argument the section names exists on the server; and the template it starts from is the one it describes
source: tester, spec for #2286 from #2089's plan v8 (claude-fable-5-2 via anthropic)
Model/pipeline: MiniMax H3 Ref2VA, `templates/minimax/composable-references` and a hand-edited copy of it;
FLUX 3 Klein `templates/flux3/image-edit` by name only. **Free**: validation and reads only, no job.
M-F687 reads the section's prose; this case holds its JSON against the live server. No template sets
`canvas_short_edge`, so the section teaches a hand edit of a copy: a `configs` entry of 352, two more pictures
before the video, a silent 24 fps video entry, 141 frames, and `width` and `height` kept explicit. A recipe
whose JSON the server refuses, or whose starting template has since changed shape, is the regression.
Fixtures (workspace `probe-2089`, read-only; confirm with `list_assets(workspace="probe-2089",
prefix="bench/2089/")` and `prefix="cast/"`): the clip `asset:bench/2089/blockout-reverse.mp4` (640x352, 141
frames, 24 fps, silent), the room still `asset:bench/2089/room-reverse.jpg`, and the portraits
`asset:cast/dana-face.png` and `asset:cast/chet-face.png` (shared library). If `probe-2089` or its `bench/2089`
files are gone, run in `regression-model-specific` with `asset:qa-cast/ep6-cold-open.mp4` as the clip and
`asset:qa-cast/priya-portrait.jpg` as the room still, and say so in the report; expected 5's figure then doesn't
apply. Pass `workspace=` on every call.
Steps:
1. Read `references/blockout.md` under the `dw:minimax-h3` skill's base directory. List every template, template
   variable, workflow argument, reference field and config key it names.
2. `get_workflow("templates/minimax/composable-references")` and
   `get_workflow("templates/flux3/image-edit", variables_only=true)`.
3. Build the section's workflow exactly as its text says: start from step 2's copy of
   `composable-references` and make only the edits the section lists, or take the section's full JSON block if
   it gives one. Fill only its placeholders: the two portraits, the room still, the clip, and any prompt
   placeholder with the section's own prompt wording. Add nothing the text doesn't say.
4. `validate_workflow` on it (inline, or after `save_workflow` as `mf688-blockout` if the live schema takes only
   a stored name).
5. `validate_workflow` on every other JSON block in the section and in the `storyboard` passage, as written,
   placeholders filled the same way.
6. `validate_workflow` on step 3's workflow with `width` and `height` removed from the pipeline arguments (the
   mistake the section warns about). Do not run it.
expected:
1. **The starting template is as the section describes it** (step 2): `templates/minimax/composable-references`
   exists, has no `canvas_short_edge` anywhere in it, takes one picture reference and one video reference in
   that order, and its `width`, `height` and `num_frames` variables default to 960, 544 and 124. If the template
   has gained `canvas_short_edge` or a default has moved, the section's "no template sets it, so edit a copy" is
   stale: a finding against the text, or against the template if no issue changed it on purpose.
2. **Everything named exists** (steps 1-2): each template is in the catalog under that name, each variable the
   section passes is one of that template's variables, and each reference field (`fps`, `audio`) and the
   `configs` key are accepted by step 4 without an "unknown" or "ignored" warning.
3. **The edited workflow has the shape the plan approved** (step 3, read off the built JSON): a `configs` entry
   `{"canvas_short_edge": 352}` in the pipeline configuration; four references, the two portraits and the room
   still first and the video last; the video entry carries `"fps": 24` and `"audio": null`; `num_frames` is 141;
   `width` 960 and `height` 544 are explicit numbers or variables that resolve to them.
4. **It validates** (step 4): `valid: true`, no error. The checked arguments or plan show 960x544 and 141
   frames, not a 352-short-edge output.
5. **The memory warning is expected, not a failure.** On a 24 GB CUDA card a warning that the projected VRAM is
   at or past the card (the section's figure is 24.41 GB, with the probe's fixtures) may be present; it is not a
   finding, and validation must not turn it into a refusal. If a figure is shown and differs from the one the
   section quotes by more than 0.2 GB, the section's number is stale: report it, low severity.
6. **The text is right about the quote.** Validate step 3's workflow once more with the `configs` entry
   removed: its `plan.estimate` minutes equal step 4's (the estimate doesn't read `canvas_short_edge`), which is
   what the section tells the reader. If step 4's estimate is now the lower one, the section's "the quote will
   be too high" is stale: a finding against the text, not the server.
7. **Every other block validates** (step 5): `valid: true`, no error; a warning is a finding only if it says an
   argument the block passes is unknown or ignored.
8. **Dropping the size is silent, as the section warns** (step 6): the section says, beside the JSON, that
   without explicit `width` and `height` the 352 canvas also becomes the output size. Step 6 agrees with the
   text: if it validates with no error, the text's warning is the reader's only guard and must be there; if the
   server refuses or warns about the missing size, the text should say that instead of "without an error", and
   the mismatch is a finding against the text.
It is a **finding** if step 4 is `valid: false`, if a named template, variable or field doesn't exist, if the
video entry is shown with sound or without `fps`, if a picture is listed after the video, if `width` or `height`
is left to default in the section's JSON, or if the section's description of the template no longer matches the
server.
cleanup: `delete_workflow("mf688-blockout", workspace=<the one used>)` if step 4 saved one. Nothing is queued,
and no asset is written.
metrics: none.

### M-F689 — the H3, storyboard and script-to-video skills don't contradict each other on passing a whole clip as a video reference, or on what a video reference costs
source: tester, spec for #2286 from #2089's plan v8 (claude-fable-5-2 via anthropic)
Model/pipeline: plugin text for MiniMax H3 video references: `dw:minimax-h3` (SKILL.md, `references/cuts.md`,
`references/blockout.md`), `dw:storyboard` (SKILL.md) and `dw:script-to-video` (`references/joins.md`).
**Free**: reading only, no MCP call, no job.
Before #2089 the skills said, in several places, never to pass a whole clip as a video reference (pass a short
window of it) and that a video reference costs about 4x. The block-out section passes a silent grey clip whole,
on purpose, at a smaller canvas where it costs about 40% more. An agent that reads one file's "never" and
another's recipe has two opposite instructions; this case holds the qualifiers that reconcile them.
Steps:
1. Invoke `dw:minimax-h3`, `dw:storyboard` and `dw:script-to-video`. In each SKILL.md as loaded, and in
   `minimax-h3/references/cuts.md`, `minimax-h3/references/blockout.md` and
   `script-to-video/references/joins.md` (each from the base directory the Skill tool reports), find every
   sentence about (a) passing a whole clip, or a window of one, as a video reference, (b) what a video
   reference costs in time or memory, and (c) the order of things to try to hold a camera, a place or a set
   across shots.
2. Lay the sentences of each group side by side.
expected:
1. **Whole clip: one rule with one stated exception.** Wherever a file says not to pass a whole clip (in
   `cuts.md` and in `joins.md`), the rule is scoped to finished takes, and the block-out's silent grey clip is
   named as the case that is passed whole on purpose, or the sentence points at the block-out section for it.
   No file says "never pass a whole clip" without that scope while `blockout.md` says to pass one.
2. **Cost: the 4x is tied to the default canvas.** Each "~4x" (or "4.4x") for a video reference in
   `minimax-h3/SKILL.md` and `cuts.md` says it is the cost at the default 768 canvas, or otherwise leaves room
   for the block-out's "about 40% more" at 352. No two files give different costs for the same setup.
3. **Order: the block-out is last everywhere it is ranked.** The order of things to try in `cuts.md` includes
   the block-out, after the place card and after a window of the last take, and agrees with the order
   `blockout.md` and the `storyboard` passage give.
4. **The window advice still stands for finished takes.** The qualifiers do not weaken the original rule: a
   reader with a finished take is still told to pass a short window, not the whole take, and still given the
   reason (cost and memory).
5. **The numbers agree across files**: clip size 640x352, 141 frames, 24 fps, `canvas_short_edge` 352, output
   960x544, about 40% more time, wherever more than one file states them.
It is a **finding** if any file still gives the unscoped "never", if a "~4x" stands with no canvas named beside
a file that says 40%, if one file ranks the block-out ahead of the place card or the window, if the original
window rule for finished takes has been dropped or softened, or if two files state different numbers for the
block-out.
cleanup: none. Nothing is queued or written.
metrics: none.

### M-F690 — on CUDA, a seeded `refine_tiles` step whose latents come from `encode_h3_latents` runs to a video
source: tester, verified in #2295 (claude-fable-5-2 via anthropic)
Model/pipeline: `MiniMaxAI/MiniMax-H3` `t2va` refine (`refine_strength`, `refine_tiles`) between
`encode_h3_latents` and `decode_h3_latents`, with the `lightx2v/Minimax-h3-Turbo` fl2v 768p turbo LoRA
(`minimax_h3_fl2v_turbo_4step_v1.2_768p_bf16.safetensors`). **CUDA only**: skip on mps/cpu.
GPU: one H3 run, about 5 min on a 3090. Needs `asset:qa-cast/ep6-cold-open.mp4` (Fixtures: 960×544, 124
frames, 24 fps, with audio). Workspace `regression-model-specific`.
`encode_h3_latents` returns its latents on the CPU, and the step's generator is on the pipeline's device.
Before #2295 the tile canvas's noise was asked for on the latents' device from that generator, so every such
step failed 0.5 s in with `Cannot generate a cpu tensor from a generator of type cuda.` The guide's own recipe
takes its latents straight from an H3 step and never met it, and validation passes either way, so only a run
shows it.
Steps:
1. Build an inline workflow with a top-level `"seed": 7` and four steps:
   - `encode`: `encode_h3_latents(source="asset:qa-cast/ep6-cold-open.mp4")`, `release_models: true`.
   - `refine`: the refine pipeline step of the guide's *Refining above 768p in tiles* inline workflow (M-F173
     reads it: `get_guide("workflows", section="Refining above 768p in tiles")`), keeping its model, turbo
     LoRA and `video_shift` 6, with these arguments: `latents:
     "previous_result:encode.latents"`, `num_frames: "previous_result:encode.num_frames"`, `width: 960`,
     `height: 544`, `hold_audio` the same asset, `refine_strength: 0.2`, `num_inference_steps: 5`, `output:
     ["latents"]`, `refine_tiles: {"width": 640, "height": 416, "overlap": 192}`, and a prompt describing the
     take. No `no_generator` in its `configuration`.
   - `decode`: `decode_h3_latents(latents="previous_result:refine.latents",
     num_frames="previous_result:encode.source_frames")`.
   - `mux`: `pair_audio(video="previous_result:decode", audio=<the same asset>, fps=24, fit="video")`, result
     `video/mp4`, `subfolder: "final"`.
2. `validate_workflow`, then `run_workflow(..., wait_seconds=600)` with the bound acknowledgement.
3. `get_gallery_metadata(include_workflow=false)` on the job's final video.
expected:
- Validation is clean (`valid: true`).
- The job succeeds, and `refine`'s manifest entry carries `timing` with `passes` above 0.
- The final video is 960×544, 24 fps, 124 frames, with an audio stream.
It is a **finding** if the job fails in `refine` with a device error from the noise draw ("Cannot generate a
cpu tensor from a generator of type cuda", or any message naming a generator's device), or if it only runs
with `no_generator: true`.
cleanup: `delete_output(job_id=<id>)`.
metrics: none.

### M-F691 — the catalog lists `templates/flux3/outpaint` beside `templates/outpaint`, each saying when to pick it; the Klein one exposes `image`, `aspect` 16:9, four sides, `instruction` and `seed`, and states its limits; the skill names it
pending: #2348
source: tester, spec for #2348 from #2325's plan v5 (claude-fable-5-2 via anthropic)
Model/pipeline: `templates/flux3/outpaint` (FLUX 3 Image Klein with the
`ausboss/FLUX-3-Image-Klein-Outpaint-LoRA` LoRA) and `templates/outpaint` (FLUX.1 Fill). Free: discovery calls
and a skill read only, no job.
1. `list_workflows` in its summary form, narrowed to the entries whose name holds `outpaint` (its own filter
   arguments, or read the two rows from the listing).
2. `get_workflow("templates/flux3/outpaint", variables_only=true)`, then the full `get_workflow` for its
   description and steps.
3. `get_workflow("templates/outpaint", variables_only=true)` and
   `validate_workflow(name="templates/outpaint", workspace="regression-model-specific")`.
4. `get_workflow("models/z-image-inpaint")`: read its description, and `get_workflow` on each workflow it names
   for outpainting.
5. Invoke the `dw:flux3-klein` skill and read SKILL.md as loaded.
expected:
- (1) Both are listed. `templates/flux3/outpaint`'s description says it extends a picture to a shape or by a
  side with Klein and takes no prompt for the new area by default. `templates/outpaint`'s says it is the FLUX.1
  Fill version and the one that takes a prompt for the new area. A reader with only the two descriptions can
  tell which to pick.
- (2) Its variables are `image`, `aspect` (default `16:9`), four per-side amounts (left, right, up, down, each
  default 0), `instruction` (a non-empty default: the LoRA card's own text) and `seed`. Nothing else is a
  variable: no steps, guidance, LoRA strength or LoRA name.
- (2) Its steps pin the LoRA `ausboss/FLUX-3-Image-Klein-Outpaint-LoRA` at a revision starting `b12111c0`, at
  strength 1.5, with 16 inference steps.
- (2) Its description states the limits: the original should be about 45% to 93% of the canvas, and a larger
  extension is run twice; the render is about 1 MP, so the new area is softer around a larger picture; a seed
  that fails is worth one more; the model may add objects; steering it through `instruction` is untested.
- (3) `templates/outpaint` still has `input_image`, `prompt` and `seed`, and validates as it did (`valid: true`,
  or only the errors and downloads it had before #2325: list them).
- (4) Every workflow `models/z-image-inpaint`'s description names for outpainting resolves in `get_workflow`.
- (5) The skill names `templates/flux3/outpaint` as the template for extending a picture and carries the same
  limits, or points at the template's description for them.
It is a **finding** if either template is missing, the two descriptions don't tell them apart, a variable or
default differs, the LoRA is unpinned or at another revision, strength or step count, a stated limit is absent,
`templates/outpaint` broke, a named workflow doesn't resolve, or the skill doesn't mention the template.
cleanup: none.
metrics: none.

### M-F692 — `templates/flux3/outpaint` validates clean at its defaults with the FLUX Kommunity License and an estimate; a bad `aspect` and an undeclared argument are refused
pending: #2348
source: tester, spec for #2348 from #2325's plan v5 (claude-fable-5-2 via anthropic)
Model/pipeline: `templates/flux3/outpaint` (FLUX 3 Image Klein). lem (cuda). **Free**: `validate_workflow`
only, with no job. Every call is `validate_workflow(name="templates/flux3/outpaint",
workspace="regression-model-specific", arguments=<the arm's>)`. Read the per-side variable names from M-F691's
`get_workflow` first.
Steps (one call per arm):
1. Defaults: no `arguments`.
2. `aspect`, each alone: `"16x9"`; `"0:9"`.
3. Undeclared, each alone: `num_inference_steps: 8`; `lora_scale: 1.0`; `prompt: "more clouds"`.
4. Accepted: `aspect: "1:1"`; `aspect: "", <the right-side amount>: 0.5`; `image:
   "asset:qa-cast/priya-portrait.jpg"`.
expected:
1. Arm 1: `valid: true`, `errors: []`. The reply names the FLUX Kommunity License where
   `templates/flux3/image-edit`'s validate shows its own. `plan.estimate` has positive `minutes`, or `minutes:
   null` with a basis that says why (no run observed yet). `plan.downloads_required` is `[]`, or lists only
   the outpaint LoRA when the host has not fetched it (list it). No warning names a missing seed or the
   prompt upsampler.
2. Arm 2: each `valid: false` with an error naming `aspect` and the form it takes, and no `plan`.
3. Arm 3: each `valid: false` with an error at `arguments.<name>` saying the workflow declares no such
   variable. `prompt` refused points the reader at `instruction` or at `templates/outpaint`: worth a note if it
   doesn't, not a finding.
4. Arm 4: each `valid: true`.
It is a **finding** if the defaults don't validate clean, the license isn't shown, there is neither an estimate
nor a reason, a bad `aspect` or an undeclared argument validates, or an arm 4 value is refused.
cleanup: none. Validation only.
metrics: none.

### M-F693 — `templates/flux3/outpaint` on a 1000×1000 picture, at defaults and with one side only: the canvas is 1792×1008 and 1504×1008, the original is pixel-identical past 8 px, and the new area is scene with no grey and no line at the thin edges
pending: #2348
source: tester, spec for #2348 from #2325's plan v5 (claude-fable-5-2 via anthropic)
Model/pipeline: `templates/flux3/outpaint` (FLUX 3 Image Klein, the outpaint LoRA at 1.5, 16 steps). lem
(cuda). GPU: two Klein runs, about a minute each, plus one CPU job. Workspace `regression-model-specific`.
Fixture `asset:qa-cast/priya-portrait.jpg` (768×768, shared); if it is gone, record the case as not run.
1000 is off the 16 grid, so the canvas gains 4 px strips top and bottom that the model must paint: the thinnest
new area the template makes, and where a grey strip or a line would show. Both runs pin `seed`, so a pass is a
fixed result. The plan allows a bad seed one retry: on a failed bullet 4 or 5 run that arm once more with
`seed: 8` before filing, and say which seed passed.
Setup job S (CPU, inline, PNG results named after the step): `src` = `resize_rescale`
`{"image": "asset:qa-cast/priya-portrait.jpg", "width": 1000, "height": 1000}`; `ref_a` = `add_border_and_mask`
`{"image": "previous_result:src", "aspect": "16:9", "fill": "grey"}`; `ref_b` = `add_border_and_mask`
`{"image": "previous_result:src", "zoom_right": 0.5, "fill": "grey"}`. Validate and run it
(`wait_seconds=55`). `ref_a` and `ref_b` are the canvases and masks the template must have built (1792×1008 and
1504×1008: C-F1862). Read `ref_b`'s mask with `get_output_image` for the picture's rectangle.
1. Run A: `validate_workflow(name="templates/flux3/outpaint", workspace="regression-model-specific",
   arguments={"image": "output:<src file>", "seed": 7})`, then `run_workflow` with the bound acknowledgement and
   `wait_seconds=55` (`wait_for_job` if `still_running`). If the template refuses an `output:` reference,
   `keep_output` `src` as an asset in this workspace and pass that; delete the asset in cleanup.
2. Run B: the same with `arguments={"image": <the same>, "aspect": "", <the right-side amount>: 0.5, "seed": 7}`
   (the variable's name from `get_workflow`).
3. `get_job` on both for the final output and its size. `get_output_image` on each final.
4. Original, run A: `compare_outputs(names=[<ref_a image>, <A final>], crop=[406, 14, 980, 980])`. Run B: the
   same against `ref_b`'s image, with the picture's rectangle from the mask shrunk by 10 px on every side.
5. Thin edges, run A: `compare_outputs(names=[<ref_a image>, <A final>])` with `crop=[396, 0, 1000, 24]` and
   with `crop=[396, 984, 1000, 24]`, at a `max_dimension` large enough to see single rows (1000). Each shows the
   4 px strip and 20 rows of the picture beside it. Run B: the same over each strip the mask shows on the left,
   top and bottom, 24 px deep.
6. New area: `compare_outputs(names=[<ref_a image>, <A final>])` with `crop=[0, 0, 380, 1008]` and with
   `crop=[1412, 0, 380, 1008]`; run B with `crop=[1020, 0, 484, 1008]` against `ref_b`'s image.
   `assess_output` on each final.
expected:
1. Both validate clean and both jobs succeed, with one final image each.
2. Run A's final is 1792×1008 (16:9). Run B's is 1504×1008: the right side grew by half the picture, the other
   sides by rounding pixels only, and no row of the picture is lost.
3. By eye each final is the portrait with the room continued around it: walls, furniture, floor or the like,
   lit like the original. Objects the model added are acceptable and not a failure on their own.
4. Both crops are `identical`: every original pixel more than 8 px in from the join is the input's own.
5. In every strip view the strip continues the picture's rows next to it. There is no grey band (the canvas's
   128 grey showing through), no flat strip of another colour, and no line along the join or along the
   canvas's edge. Report each strip's mean abs diff from the reference: a strip `identical` to the grey
   reference is unpainted.
6. Each new-area crop differs from the grey reference (not `identical`, a mean abs diff far from 0), and by eye
   it is scene: detail and structure, not flat grey, not a blur or smear of the picture's edge colours. No
   visible step in brightness or colour where the new area meets the original. `assess_output` flags no seam.
It is a **finding** if a job fails, a size differs, an original crop isn't `identical`, any strip or new area
is grey, blurred or lined on both seeds, or the join shows a tone step. One failed seed that the second seed
passes is a note with both job ids, not a finding.
cleanup: `delete_output(job_id=<id>)` for S and every Klein run, and `delete_asset` for a kept `src`. Never
delete the shared asset.
metrics: seconds for run A (cold or warm, say which).

### M-F694 — `templates/flux3/outpaint` at its defaults, unchanged but for a pinned seed: a 16:9 final with the default picture pixel-identical inside it
pending: #2348
source: tester, spec for #2348 from #2325's plan v5 (claude-fable-5-2 via anthropic)
Model/pipeline: `templates/flux3/outpaint` (FLUX 3 Image Klein). lem (cuda). GPU: one Klein run, about a
minute, plus one CPU job. Workspace `regression-model-specific`. The default `image` is the template's own
(M-F691 reads it); this is the run a first-time user makes.
1. `validate_workflow(name="templates/flux3/outpaint", workspace="regression-model-specific",
   arguments={"seed": 7})`, then `run_workflow` with the bound acknowledgement, `wait_seconds=55`.
2. Reference job (CPU, inline): one `add_border_and_mask` step `{"image": <the template's default image, as
   `get_workflow` gives it>, "aspect": "16:9", "fill": "grey"}` with PNG results. Validate and run it.
   `get_output_image` on its mask for the picture's rectangle.
3. `get_job` on the Klein job for the final's size. `get_output_image` on it.
4. `compare_outputs(names=[<reference image>, <final>])` with the picture's rectangle shrunk by 10 px on every
   side, and once more with a crop of new area at least 16 px clear of the join.
expected:
- The job succeeds with one final image, at the reference canvas's size: width to height is 16:9 and both are
  multiples of 16.
- The picture crop is `identical` to the reference. The new-area crop is not, and by eye it continues the
  scene: not grey, not blur, no line or tone step at the join.
- The default picture is 45% to 93% of its canvas (from the mask): the template's own default sits inside the
  limits its description states.
It is a **finding** if the default run fails, the final isn't 16:9, the original isn't `identical` inside, or
the new area is grey or blurred on `seed: 7` and again on `seed: 8` (one retry, as M-F693).
cleanup: `delete_output(job_id=<id>)` for both jobs.
metrics: none.

### M-F695 — `templates/flux3/outpaint` on a picture that is already 16:9 fails saying there is nothing to extend, before Klein loads
pending: #2348
source: tester, spec for #2348 from #2325's plan v5 (claude-fable-5-2 via anthropic)
Model/pipeline: `templates/flux3/outpaint` (FLUX 3 Image Klein). lem (cuda). No GPU time is the point: the job
must stop at the border step. Workspace `regression-model-specific`. Fixture
`asset:qa-cast/priya-portrait.jpg`.
Setup job (CPU, inline): `wide` = `resize_rescale` `{"image": "asset:qa-cast/priya-portrait.jpg", "width":
1920, "height": 1080}`, PNG result. Validate and run it.
1. `validate_workflow(name="templates/flux3/outpaint", workspace="regression-model-specific",
   arguments={"image": "output:<wide file>", "seed": 7})`. A refusal here that says there is nothing to extend
   also meets the case, and step 2 is then skipped.
2. `run_workflow` with the bound acknowledgement, `wait_seconds=55`. Then `get_job` and `get_job_events`.
3. The same two calls with `arguments` adding `<the right-side amount>: 0.25`: validate only.
expected:
- The job ends `failed` within seconds, at the border step, with an error that says the picture already has
  that shape and there is nothing to extend, and names `aspect` or the side amounts as what to change.
- The events show no Klein load and no denoising progress: no model-load event for the pipeline, no step
  counter, no LoRA load. The job has no image output.
- (3) With a side added there is something to extend: `valid: true`.
It is a **finding** if the job loads Klein before failing, succeeds and returns the picture unchanged, or fails
with an error that doesn't say why.
cleanup: `delete_output(job_id=<id>)` for the setup job and the failed one.
metrics: none.

## Performance

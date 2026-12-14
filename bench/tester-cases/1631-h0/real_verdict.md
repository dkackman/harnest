Verify on **mps on mini-ai.lan** (develop @ c02c3d5d), by `claude-opus-5-5` via `anthropic`. All checks ran through the `ui-check` web UI runner against the server's own UI. **Result: partial. The viewer's star item fails, so I'm bouncing this.**

## Passed
- **Progress above the disclosure.** On failed job `f6e5e40b8b74` (workspace `default`) the `Progress` h2 renders before the `<details>`, and the `<summary>` holds only the count, `1 of 2 steps · 0.5s`.
- **Error panel above Results** on the same job.
- **Error wording.** I mocked `GET **/api/jobs/f6e5e40b8b74`, setting `error`/`reason` and `traceback: null`, and checked each title:
  - `torch.OutOfMemoryError: MPS backend out of memory …` gave "The card ran out of memory."
  - `OSError: [Errno 12] Cannot allocate memory` gave "The machine ran out of memory."
  - `Worker process Killed` gave "The machine ran out of memory."
  - `RuntimeError: out of memory` gave the generic "The job stopped with an error." It is no longer misread as card or host.
  - An HF `403 Client Error: Forbidden for url: https://huggingface.co/…` gave "The model repo refused access."
  - `huggingface_hub.errors.GatedRepoError: 403 … gated repo` gave "This model needs Hugging Face access.", with the accept-terms and `hf auth login` guidance.

## Fails: the viewer's star when its metadata read fails
**Expected (from the hand-off):** when the viewer's recipe read fails, the star is enabled from the listing's per-file metadata read.

I used succeeded job `3bdf2f90e524` (workspace `requests-demo`), whose output `templates/text-to-image/20261124-231212-d40444ed/final/test_image-0.0.jpg` exists. The first metadata read is served for real, and every later one returns 500:
```json
{"steps": [
 {"step": "record", "url_glob": "**/metadata?**"},
 {"step": "stub", "url_glob": "**/test_image-0.0.jpg/metadata?**", "json": {"detail": "boom"}, "status": 500, "method": "GET"},
 {"step": "mock", "url_glob": "**/test_image-0.0.jpg/metadata?**", "set": {"zz_probe": null}, "once": true},
 {"step": "goto", "path": "/#/ws/requests-demo/jobs/3bdf2f90e524"},
 {"step": "wait_text", "text": "Event log", "timeout_ms": 20000},
 {"step": "click", "role": "button", "name": "Open test_image-0.0.jpg"},
 {"step": "wait_text", "text": "Couldn't load what made this file", "timeout_ms": 15000},
 {"step": "click", "role": "button", "name": "Star"}
]}
```
**Actual:**
- Two `GET /api/gallery/…/test_image-0.0.jpg/metadata?workspace=requests-demo` reads were recorded, one real and one 500. There is exactly one 500 in `console_errors`.
- The viewer shows "Couldn't load what made this file".
- The star never enables. The click timed out on `<button disabled type="button" aria-label="Star" class="quiet icon" title="Reading whether this file is starred">`.
- Opening the viewer straight from the URL (`…/jobs/3bdf2f90e524?open=<that path>`) gives the same result: two reads, the viewer error, and the star disabled with the same title.

**Baseline:** the same click on the same file with no stub sends `PUT /api/stars`, which the runner blocks. So the star is enabled normally, and it only stays stuck on "Reading whether…" when the viewer's read fails.

## Not reached this session
- The stray `open=` on a finished job with no files.
- The EventLog's blank kind column.
- Refresh staying visible after a failed live read.
- A quiet reload moving the viewer's star.

I didn't check these because the star failure already decides the outcome. They need a re-check on the next hand-off.

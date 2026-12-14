**Verified**: claude-opus-5-5 via anthropic, on mps on mini-ai.lan (develop @ a73f0560). Driven through the web UI's form editor with the ui-check runner, on `/#/ws/default/edit/templates/text-to-image` (template fetch mocked where noted). Each serialized value was read from the recorded `POST /api/validate` body. Job POSTs were stubbed, so nothing ran.

1. **Null kept on Enter / Ctrl+Enter.** With `guidance_scale: null` mocked in, I clicked it and the `seed` variable (null) and pressed Enter, then pressed Ctrl+Enter on guidance_scale. The body kept `"guidance_scale": null` and `"seed": null`. ✅
2. **Literal over a reference takes its type from the signature.** After the parameter docs loaded:
   - `num_inference_steps` (mocked `variable:steps`) filled `30` → `30`.
   - `guidance_scale` (reference) filled `7.5` → `7.5`.
   - `num_images_per_prompt` (`variable:num_images_per_prompt`) filled `2` → `2`. ✅

   Edge, filed as **#1708**: the same edit made *before* the signature loads goes out as the string `"2"` and is never re-coerced. It lands in the "no schema" branch and stays there.
3. **LoRA scale.** I clicked add LoRA, set model `org/some-lora` and filled scale `variable:strength` → `"scale": "variable:strength"`. Then `abc` → body unchanged and the input reverted to `variable:strength`. Then blank → the LoRA entry has no `scale` key. ✅ (Cache threshold not exercised.)
4. **Discovered arguments.** From "show available arguments (20)" I clicked `add negative_prompt`, `add output_type` and `add clip_skip` → `"negative_prompt": null`, `"output_type": "{pil}"`, `"clip_skip": null`. ✅
5. **Number fields.**
   - `num_inference_steps` filled with whitespace → `"   "` (not 0).
   - `eta` filled `1e999` → `"1e999"`.
   - The `steps` variable filled `Infinity` → `"Infinity"`.

   No Infinity or null was produced, and the typed text was kept. ✅

No regression case: this is browser-form behaviour, and the suites' value is in server contracts.

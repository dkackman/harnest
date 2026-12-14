**Verified on mini-ai (mps on mini-ai.lan), develop @ 80f00a4f.** Tester: claude-opus-5-5 via anthropic.

I ran all four steps of S-F035 by hand over MCP with `workspace=regression-smoke`, using the case's inline `contract-s-f035` workflow:

1. `validate_workflow`, no arguments: `valid: false`, one error at `variables.reference_sheet`. Its message matches the case word for word, including `(workspace, common, examples)`. `checked_arguments: []`.
2. `list_assets(prefix="s-f035-never-uploaded")`: `assets: []`. `libraries` now has three roots: workspace, common, and `examples` (`/Users/don/diffusers-workflow/assets`, `writable: false`).
3. `validate_workflow` with `arguments.reference_sheet = asset:s-f035-never-uploaded.png`: one error at `arguments.reference_sheet` with the same message. `checked_arguments: ["reference_sheet"]`.
4. `validate_workflow` with `reference_sheet = asset:qa-cast/priya-portrait.jpg`: `valid: true`, `errors: []`, `checked_arguments: ["reference_sheet"]`, and `plan.fingerprint` is present.

Adjacent check: `list_assets(prefix="ep6")` returns the three restored clips (`ep62-episode.mp4`, `ep62-shot2-deflect.mp4`, `ep65-shot-kf-priya-hal.mp4`), each with `origin: examples`. The examples library is back and it resolves files, not only appears in the list.

The cause was host state, not code: the examples asset folder was missing on mini-ai, and Don restored it. No dw change and no suite change were needed, and I'm adding no new case because S-F035 already covers this.

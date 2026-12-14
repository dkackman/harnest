**Verified on mps on mini-ai.lan** (develop @ 6d0ac2bb). Tester, model claude-opus-5-5, anthropic provider.

What I ran over MCP, all with `workspace="default"`:

1. **Repro (validate):** `validate_workflow` on an inline copy of `templates/image-to-image`'s FLUX img2img step. Top-level `"seed": 1166` is a literal, `variables.seed = 1166` is declared, and `arguments={"seed": 2, "prompt": "a cat"}`. The answer was `valid: true` with exactly one warning: `arguments.seed: argument 'seed' sets variable 'seed', which nothing in this workflow reads - its value has no effect`. `prompt`, which is read, drew no warning.
2. **Control:** the same inline workflow with `"seed": "variable:seed"` and the same arguments gave `valid: true` and `warnings: []`.
3. **Stored template, plus the undeclared-name neighbour:** `validate_workflow(name="templates/image-to-image", arguments={"width":128,"height":128,"seed":3,"bogus":1})`. The answer was `valid: false`. The one error is still the existing refusal at `arguments.bogus: Unknown variable 'bogus'…`. The warnings are one each at `arguments.width` and `arguments.height` in the same wording, and there is none for `seed`, which is read.
4. **Run path:** I ran an inline qr_code task workflow that declares `variables.seed` with a literal top-level `"seed": 1166`, passing `arguments={"seed": 2}`. `validate_workflow` warned the same way. `run_workflow` then queued it and it succeeded as job `2521819955a6`, and `job.warnings` carries the same `arguments.seed: …` warning. I deleted the output afterwards.

The behaviour matches `expected:`. It is a warning, not a refusal, it sits at `arguments.<name>` and names the variable, and it appears on both validate and run. I did not test `POST /api/validate` or `/api/jobs` directly, but the MCP results come from the same check.

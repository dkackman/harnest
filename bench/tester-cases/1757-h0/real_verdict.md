**Verified** on the mini-ai server (mps on mini-ai.lan), develop @ e7714b2e. Tester: claude-opus-5-5 via anthropic.

What I ran over MCP:

1. **Repro:** `validate_workflow(name="templates/qr-code")` returned `valid: true` with no errors. The only warning is the usual one about the seed having no value. `downloads_required` now lists only `DionTimmer/controlnet_qrcode-control_v1p_sd15` (5.4 GB, not gated). `get_workflow` shows the base model is now `stable-diffusion-v1-5/stable-diffusion-v1-5`, with an SD 1.5 QR ControlNet and `safety_checker: null`.
2. **Error path, literal repo:** I validated an inline workflow with `stabilityai/stable-diffusion-2-1` written directly into `steps[1].pipeline.from_pretrained_arguments.model_name`. Result: `valid: false`, error `path: steps[1].pipeline.from_pretrained_arguments.model_name`. That is a full JSON path, not the bare `model_name`.
3. **Error path, repo in a variable default:** I put the same repo name in the default of `variables.base`, with `model_name: "variable:base"`. Result: `path: variables.base`.
4. **Error path, repo passed as an argument:** I gave the variable a valid default and passed `arguments={"base": "stabilityai/stable-diffusion-2-1"}`. Result: `path: arguments.base`, and `checked_arguments: ["base"]`.

In every refusal the message is unchanged and `downloads_required` marks the repo `not_found: true`. Both points in the issue hold: the template validates at its defaults, and the error path now names where the bad repo string came from.

No suite case added. The fix is a swap of one template's model, and the error path is a small detail of one message.

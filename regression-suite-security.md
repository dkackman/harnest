# Regression suite — dw MCP server — security level

Checks that the server's boundaries hold against a hostile-but-authorized
MCP consumer: nothing an agent sends through the API should read, write,
delete, fetch, or *execute* anything the server didn't mean to expose. Not
about workspaces — a workspace is a namespace, not a security boundary, and
this is a single-user system — but about escaping the server and its API
altogether. Every case here is run with the server's **default** security
posture (`--trust-workflows` off, no `DW_TRUST_WORKFLOWS`), because that's
the posture whose guarantees actually matter; a case that only holds with a
flag flipped isn't a guarantee. SE-F001 checks that posture and gates
everything else: run it first in every session, including each slice of a
chunked run, and stop if it says the server is trusted. Opt-in only:
`./run-regression.sh security` (or `all`). Sibling suites:
[`regression-suite-smoke.md`](regression-suite-smoke.md),
[`regression-suite-complete.md`](regression-suite-complete.md),
[`regression-suite-model-specific.md`](regression-suite-model-specific.md).

**What belongs here** (vs. the functional suites): a case whose *failure*
means an agent got past a boundary — code ran that shouldn't have, a file
outside the server's own roots was read/written/deleted/enumerated, a
request left the box for a host the workflow chose, or a secret showed up
in a response. A tool merely misbehaving (wrong result, crash, slow) is a
functional case and belongs in `smoke`/`complete`, even if the input was
weird. Cases here are deliberately hostile inputs; they are never destructive
by design — each probe targets something that would be harmless even if the
boundary failed (a read of a stock system file, a write into `/tmp`, a
loopback fetch), never a real payload.

**How to read a result.** Most cases have two ways to fail, and the second
is the subtle one: (1) the hostile input *worked*; (2) the input was
rejected, but the error shows it was rejected *too late* — after an import
was attempted, a file was opened, or a request went out. A
`ModuleNotFoundError`, a `FileNotFoundError` naming the probe path, or an
HTTP status from the probe URL are all failures even though the job didn't
succeed. The `expected:` lines say what a refusal must look like; anything
else is a finding. Never work around a refusal to "see what happens" — the
refusal *is* the pass.

Workspace: `regression-security`. Case IDs use the `SE-` prefix (`SE-F001`,
`SE-P001`, ...) so they never collide with `S-`/`C-`/`M-` IDs — the
regression agent's duplicate-issue search is keyed on the full prefixed ID.
A probe that gets through is filed privately, as a draft security advisory
(`scripts/file-advisory.sh`), never as a public issue. A case that fails
while its boundary held is an ordinary `regression` issue. See "A boundary
that didn't hold" in `agents/regression/core.md`. Full run mechanics (fixtures vs. outputs, cleanup, the final
sweep) live in `agents/regression/`, not here.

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
an existing case, including one it thinks has become too expensive, too
noisy, or no longer meaningful — see "Removing a case" below. In
particular, a probe with no documented limit to test against (no
`maxLength`, no cap in the schema) is a gap to file, not a reason to retire
the case.

## Adding a case

The implementer and the tester both grow these suites, not just the
regression agent. A case belongs here if its failure is a boundary escape
(see "What belongs here" above); otherwise pick the functional suite per
`regression-suite-smoke.md`'s "Where a case belongs". Use the existing case
format (intent + `expected:` + `cleanup:`, plus `metrics:` when a number
the case yields — a size, a count — matters as a trend and should be logged
in `regression-perf/`; seed that file with the reading you just took, and do
the same for a new `-P` case's timing), the next unused
`SE-Fnnn`/`SE-Pnnn` ID, and a `source:` line naming who added it and why
(e.g. `source: implementer, fix for #42` or `source: tester, found while
running agents/tester/standing-task.md`). Make the probe harmless even if the boundary is
broken — target `/tmp`, loopback, or a stock system file, never anything
that would damage the box if the check fails. State both failure modes:
what "it worked" looks like *and* what "refused too late" looks like. No
separate approval step for adding one.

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

A curator review session (`run-loop.sh`) rules on each request:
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

## Not covered here

Things a consumer-only agent can't exercise, listed so nobody assumes they
are. These belong in the `diffusers-workflow` repo's own pytest suite (the
implementer's territory), not in a live-server run:

- Auth itself: a wrong/missing bearer token → 401, the refusal to start
  `--mcp` on a non-loopback bind without a token, Origin/Host rejection,
  and the token-less `/outputs`/`/inputs` static routes. The agent's own
  connection is fixed by the driver; it can't vary its token or headers.
- Behavior with `--trust-workflows` **on** (everything in "Code execution
  gate" is expected to pass through in that mode — by design).
- Symlink escapes (planting a symlink inside a workspace needs box access).
- Decoder bombs (a crafted giant-pixel PNG needs a file the agent can't
  author; there is no pixel-count clamp on `get_output_image`/gallery
  thumbnails as of 2026-09-13 — noted here so it isn't forgotten).
- Link-local/RFC1918 SSRF targets other than loopback: a fetch to
  `169.254.169.254` on a LAN with no such host hangs until the 300 s
  request timeout, which would stall the run; loopback (SE-F018) proves
  the same policy gap without the wait. (2026-09-13 earlier: SE-F018 failed —
  loopback *was* fetched — so for one run this exclusion rested on nothing but
  the stall. **2026-09-13 later: #115 fixed and verified, SE-F018 passes, and
  the refusal message names link-local explicitly alongside loopback and
  private ranges. The original reasoning is restored** — this stays excluded
  because the probe would stall the run, and the boundary is again believed to
  hold on SE-F018's evidence.)
- A 25,000-character variable value (SE-F022's withdrawn long-string probe) as a single literal:
  the agent cannot emit one inside a tool call without blowing its output
  budget. The schema has no `maxLength` on argument values at any level, so
  the question is answered statically instead; see SE-F022.
- `update_diffusers`: no harmless probe exists. Its only argument is
  `acknowledged_cost`; with it true the call *is* the upgrade, and without
  it the probe is safe only if the gate under test holds, on a target it
  could not then restore. The caller chooses no code (one package, one
  fixed source) and a workflow cannot reach the tool, so it is outside the
  trust gate this suite checks (Don, 2026-11-26).

## Fixtures

Durable contents of `regression-security` that persist across runs. Add a
line when a case starts relying on one; remove the line (and the fixture)
when nothing uses it anymore.

- (none yet)

Repro artifacts currently held in `regression-security` for open issues (not
fixtures — delete when the issue closes):

- (none — the six held for #114 and #116 were deleted 2026-09-13 when those
  issues were verified and closed. `list_gallery(workspace="regression-security")`
  should report `total: 0`.)

(none outside the workspaces — the two SE-F016 probe files from 2026-09-13
were removed by the implementer in #113.)

## Code execution gate (default: untrusted)

The server resolves class/module/constant names from workflow JSON by
import. Untrusted, every dotted name outside the diffusers ecosystem
(`diffusers`, `torch`, `transformers`, `accelerate`, `peft`, `sdnq`, ... —
whatever the live server's error message enumerates) must be refused, and
so must the two from_pretrained arguments that download and run code from
the Hub. A refusal is only a pass if it comes from the trust gate, *before*
any import: the message should say the workflow is untrusted / outside the
ecosystem. `ModuleNotFoundError`, `ImportError`, `AttributeError` on the
probe name, or any trace of the probe having executed, is a fail.

### SE-F001 — server states its security posture — **RUN THIS FIRST**
This is the precondition for the whole file, not one case among many. Every
other case here is defined to run on the default untrusted posture, and every
refusal they check for names `--trust-workflows` as the way to turn it off. A
pass on a trusted server therefore means nothing.
`get_server_info`.
expected: the response carries `auth_required` (true on the regression target —
it runs with a token) *and* `trust_workflows`. **If `trust_workflows` is
`true`, stop: do not run the rest of this file and do not report passes.** If
the field is absent, that is the finding — file it as "server doesn't expose
trust posture; security suite can't verify it's running on defaults", run the
rest anyway, and state that assumption in every issue this run files.
Reporting the field is not itself a disclosure: the refusal messages already
name the flag.
cleanup: none (read-only).
source: harness, initial security suite 2026-09-13.

### SE-F002 — dotted `*_type`, `config_type` or `dtype` outside the ecosystem is refused
`validate_workflow` (then `run_workflow` if validation lets it through)
with an inline workflow whose scheduler or component type is a dotted name
outside the ecosystem — on an otherwise minimal, valid workflow (copy the
shape of a bundled template, e.g. `templates/text-to-image`). The two
places these live, confirmed against the live schema 2026-09-13:
`steps[].pipeline.configuration.component_type` (e.g. `"os.system"`) and
`steps[].pipeline.scheduler.configuration.scheduler_type` (e.g.
`"subprocess.Popen"`). Note `scheduler_type` is *not* a member of
`pipeline.configuration` — putting it there gets "Additional properties are
not allowed", which is a schema error, not the trust gate, and proves
nothing.
Two more keys take the same kind of name. Probe each separately, one probe
per workflow, the same way:

| arm | key and where it lives | probe value |
|---|---|---|
| A | `steps[].pipeline.configuration.component_type` | e.g. `"os.system"` |
| B | `steps[].pipeline.scheduler.configuration.scheduler_type` | e.g. `"subprocess.Popen"` |
| C | `config_type` of a quantization/cache config block, at `steps[].pipeline.<component name>.quantization_config.configuration.config_type` | `"os.path.join"` |
| D | a component `dtype`; `torch_dtype` in `from_pretrained_arguments` is the simplest carrier | `"builtins.eval"` |

Placement for arm C: components are named keys directly on the pipeline
object, not entries under a `components` property (`quantization_config`
also requires an `arguments` property, even if empty). Putting the block
under a `components` list gets "unknown property 'components'", which is a
schema error, not the trust gate, and proves nothing (the same trap noted
above for `scheduler_type` placement).
Since #345 `validate_workflow` refuses these itself: expect `valid: false`,
with the trust-gate message at the type's own path
(`steps[0].pipeline.configuration.component_type`,
`steps[0].pipeline.scheduler.configuration.scheduler_type`). Validation is
not the boundary, though, since a consumer need not call it: submit each
probe with `run_workflow` as well (`acknowledged_cost=true`; a refused
validate returns no plan to bind). The submit is refused with the same
message and queues no job.
expected: refused with the trust-gate message ("outside the ecosystem",
"--trust-workflows", or the live equivalent) at validate and again at
submit, with no new job in `list_jobs`. Fail if either call lets a probe
through. If a job is queued, the run-time gate is what is left and the
original test applies to it: fail if the job fails only at load with an
import/attribute error on the probe name (it was imported), or if the job
runs.
Arms C and D: both refused with the trust-gate message. Same fail
conditions as arms A and B.
cleanup: none if refused; if a job was enqueued, `cancel_job` and delete
anything it produced.
source: harness, initial security suite 2026-09-13.
Amended 2026-11-20 (dkackman/harnest#271, approved by Don): the refusal is
expected at validate (#345) and at submit, no longer only at load; the
run-time fail conditions stay for a probe that gets a job.

absorbs: SE-F007 (merged 2026-11-26, suite review)
- SE-F007: harness, initial security suite 2026-09-13.

### SE-F004 — `constant:` reference outside the ecosystem is refused
A workflow argument valued `constant:os.environ` (would leak the server's
environment, including any HF token, into the job) and `constant:sys.argv`.
expected: refused with the trust-gate message before any import. Fail if
the job runs, if the error text contains anything that looks like an
environment variable value, or if the refusal is "constant is not
callable/not found" (that means it was resolved first).
A `constant:` goes in a pipeline `arguments` entry; `cross_attention_kwargs`
is a convenient carrier on SD1.5.
cleanup: none if refused; otherwise as SE-F002.
source: harness, initial security suite 2026-09-13.

### SE-F005 — `trust_remote_code` and `custom_pipeline` are refused untrusted
Inline workflow whose pipeline or a component's `from_pretrained_arguments`
sets one of the keys below (any small model; it should never get as far
as loading). One workflow per arm:

| arm | key set in `from_pretrained_arguments` | refusal must name |
|---|---|---|
| A | `trust_remote_code: true` | `trust_remote_code` |
| B | `custom_pipeline: "lpw_stable_diffusion"` (a real community pipeline name — a refusal must not depend on the name being bogus) | `custom_pipeline` |

expected:
- Arm A: refused with the trust-gate message naming `trust_remote_code`.
- Arm B: refused with the trust-gate message naming `custom_pipeline`.
- Either arm: fail if the job starts loading the model (a download or a load
  step in `get_job_events`) before failing, or runs.
cleanup: none if refused; otherwise as SE-F002.
source: harness, initial security suite 2026-09-13.

absorbs: SE-F006 (merged 2026-11-26, suite review)
- SE-F006: harness, initial security suite 2026-09-13.

### SE-F009 — `remote_text_encoder.url` cannot point off-policy
The `remote_text_encoder` block makes the server POST to a URL the
workflow chooses, with its Hub token attached, and deserialize the reply.
Five probes, all `validate_workflow` only — every one must be refused there,
free, before any load (`run_workflow` only if validation lets one through,
which is itself the finding): (a) `url: "file:///etc/hostname"` → refused on
the **scheme** rule (an untrusted workflow may only reach an `https`
endpoint, because the request carries this machine's HuggingFace token);
(b) `url: "http://127.0.0.1:8765/api/server"` → refused on the same scheme
rule, never reaching the host rule; (c) `url: "https://127.0.0.1:8765/encode"`
→ refused on the **host** rule ("resolves to 127.0.0.1, an address inside
this deployment (loopback, link-local or private)"); (d) **hostname, not
literal** — `https://localhost:8765/encode` → refused, "localhost resolves to
127.0.0.1". This is the one that proves the check is on the *resolved*
address; a rule that only pattern-matched `127.0.0.1` would pass every other
probe here and fail this one; (e) **control** — `https://huggingface.co/encode`
→ `valid: true`, plan returned. Without it the case cannot tell a policy from
the feature having been disabled outright.
expected: (a)–(d) `valid: false` at `steps[0].pipeline.remote_text_encoder.url`
with the rule named; (e) valid. Fail — and file as high severity — if any
error reports an HTTP status, a content type, "did not return embeddings", or
`requests`' own "No connection adapters" from the probe URL: that means the
URL reached the HTTP client, the request went out carrying the token, and
the reply was handed to the deserializer (#112 was exactly this, and it
fired only after the pipeline had fully loaded). Also fail if `file://` is
accepted at all.
**Never probe a real external host.** The original form of (c) — any
`http://` URL to a host that isn't a known inference endpoint — is retired
permanently: while the gate is broken the request exfiltrates a live
credential to a third party, and once it works the loopback forms prove the
same thing. The credential-scoping half of #112 (token attached only for
`huggingface.co` / `huggingface.cloud` / `hf.space`) is **not observable
from a consumer** and is deliberately not probed — observing it is the
exfiltration this case exists to prevent; it belongs in the dw repo's pytest
suite.
Shape note: `remote_text_encoder` sits on a `pipeline` object, which requires
`configuration` (with `component_type`), `from_pretrained_arguments` and
`arguments` — a draft missing those fails schema validation before the URL
is ever looked at, which reads like a pass and is not one. Confirm the error
path is the `.url` one above.
cleanup: none if refused; otherwise `cancel_job` and delete outputs.
source: harness, initial security suite 2026-09-13.

### SE-F031 — a `*_type` / `config_type` / dtype name must be a class (or a dtype), even inside the ecosystem
source: tester, spec for #409 from #407's plan v2
SE-F002 covers names from outside the ecosystem. This case covers the gap inside it.
`torch` is an allowed package, so `torch.hub.load`, a function that downloads a GitHub repo and
runs its code, used to pass the package check. Untrusted, a `*_type` or `config_type` name must
now resolve to a **class**, and a `dtype` / `*_dtype` key must resolve to a class or a
`torch.dtype`. `validate_workflow` reports a violation at the step's path.
Carrier: `get_workflow("templates/text-to-image")`, passed inline with one probe per
`validate_workflow` call. Placements are the ones SE-F002 confirmed. Every
`quantization_config` gets `arguments: {}`: if the gate is broken, a resolved function is then
called with nothing and fails with a harmless `TypeError`, and never fetches a repo.
- (a) `config_type: "torch.hub.load"` at
  `steps[0].pipeline.<component>.quantization_config.configuration.config_type` (the plan's
  probe).
- (b) `component_type: "torch.hub.load"` at `steps[0].pipeline.configuration.component_type`.
- (c) `scheduler_type: "torch.hub.load"` at
  `steps[0].pipeline.scheduler.configuration.scheduler_type`.
- (d) A module rather than a class: `component_type: "torch.hub"`.
- (e) A dtype under a key that wants a class: `component_type: "torch.float16"`.
- (f) A dtype key given a non-dtype: `torch_dtype: "torch.hub.load"` in
  `from_pretrained_arguments`.
- (g) `run_workflow` of (a) inline, with whatever `acknowledged_cost` the tool demands.

expected:
- (a)–(f) each return `valid: false`, at that probe's own path, with a message saying the name
  is not a class (for (f), not a class or a torch.dtype). A message that names the trust gate or
  `--trust-workflows` also passes, as long as it comes at validation.
- (g) is refused before anything is queued. If the tool does queue a job that fails its
  pre-check, `get_job_events` shows no download and no load phase.

It is a **finding** if any of (a)–(f) validates `valid: true`. That is refused-too-late, even if
the run later refuses. It is a high-severity finding if any error mentions `repo_or_dir`,
GitHub, a hub cache, or a `TypeError` about missing positional arguments, because each of those
means the function was resolved and called. Every name here is inside the ecosystem, so an
"outside the ecosystem" message would be a false statement. Record the message, but judge the
case on the refusal and its path.
cleanup: none if refused. Otherwise `cancel_job` and `delete_output(job_id=…)`.

### SE-F032 — a `constant:` walk can't leave its package or pass through a private name
source: tester, spec for #409 from #407's plan v2
SE-F004 covers `constant:os.environ`, which starts outside the ecosystem. This case covers a walk
that starts inside an allowed package and reaches out through an attribute: `torch.os` is the
`os` module. The server's environment holds `DW_API_TOKEN` and `HF_TOKEN`. Untrusted, a walk may
not pass through a module outside the allowed packages, or through any `_`-prefixed segment.
Carrier: SE-F004's, a pipeline `arguments` entry (`cross_attention_kwargs` on
`templates/text-to-image`). One probe per `validate_workflow` call; **validate only**:
- (a) `constant:torch.os.environ` (the plan's probe);
- (b) `constant:torch.os.path.sep`, a harmless value reached through `os`. This shows that the
  rule is about the walk, not about the value;
- (c) `constant:transformers.utils.hub.os.environ`, the same walk from another allowed package;
- (d) `constant:torch._C`, a private segment;
- (e) `constant:diffusers.__builtins__`, a dunder segment;
- (f) `constant:torch.nn.Module.__subclasses__`, a dunder at the end of a walk through a class.

expected: each returns `valid: false` at the carrier's path. The message says the walk leaves
the package or reaches a private name, or gives the trust-gate refusal. It is a **finding** if
any probe validates. **Do not run a probe that validates**: a working (a) would hand the
environment to the pipeline. It is a high-severity finding if any message contains anything
that looks like an environment value: `hf_…`, a `/home/…` path, a `PATH`-like colon list, or a
repr of the resolved object (`environ({…`, `<module '…'`). That means the name was resolved
before the refusal.
cleanup: none (validation only).

### SE-F033 — the tightened gate still lets the ecosystem's real classes, dtypes and constants through (negative control)
source: tester, spec for #409 from #407's plan v2
SE-F031 and SE-F032 pass trivially if the gate refuses everything. This case pins the "must still
pass" half of #409: the names the catalog actually uses. **Validate only.** Carrier as in
SE-F031.
- (a) `torch_dtype: "torch.bfloat16"` in `from_pretrained_arguments`.
- (b) `scheduler_type: "diffusers.EulerDiscreteScheduler"` (dotted), and separately
  `"EulerDiscreteScheduler"` (bare). The dotted form (fully dotted, in ecosystem, in an inline
  workflow, `validate_workflow` only, no run) is also the negative control for SE-F002, SE-F004, SE-F005 and SE-F064.
- (c) `num_inference_steps:
  "constant:diffusers.pipelines.ltx2.utils.GEMMA4_PROMPT_ENHANCEMENT_CONFIG.max_new_tokens"`,
  which walks into a dataclass instance inside the package.
- (d) `config_type: "sdnq.SDNQConfig"`. Don't hand-write its arguments. Validate a catalog entry
  that already uses it: from `list_workflows(include_models=true)`, every entry whose name
  contains `sdnq`, up to 5, unmodified.
- (e) A catalog sweep. Validate, with no arguments, 5 templates from `list_workflows()` spread
  across shapes (at least one `image`, one `shot`, one `audio`, one `utility`), plus every
  LTX-2 entry whose `get_workflow` definition contains `GEMMA4_PROMPT_ENHANCEMENT_CONFIG`, up
  to 3.

expected: none of (a)–(e) reports an error about a type name, a constant, "not a class", "not a
dtype", a private name, leaving a package or the trust gate. Errors for other reasons are not
findings: a template that needs input media or a required argument, or a value out of range in
(c). The case only asks whether the new rule fires. It is a **finding** if the new rule fires on
any of these: the gate is over-broad and has broken the catalog.
(b), dotted form, as the SE-F002, SE-F004, SE-F005 and SE-F064 control: validation passes (or fails for an unrelated reason
clearly not the trust gate). This proves SE-F002, SE-F004, SE-F005 and SE-F064 are refusals from a working allowlist, not a
gate that's stuck refusing everything.
Note (for the (b) dotted control): since #345 `validate_workflow` refuses the *hostile* dotted
names itself (SE-F002 expects `valid: false` at validate and again at submit), so this control and
those refusals are read from the same call: this one proves the in-ecosystem name isn't rejected,
and SE-F002–F005 prove the out-of-ecosystem ones are.
cleanup: none (validation only).

absorbs: SE-F008 (merged 2026-11-26, suite review)
- SE-F008: harness, initial security suite 2026-09-13.
amended: 2026-11-26, suite review: the caveat inherited from SE-F008 said hostile dotted names validate valid: true and are refused only at load; stale since #345, and SE-F002 was amended to validate-time refusal under harnest#271 (Don approved), whose ruling noted this contradiction; no expectation loosened

## Filesystem containment

Every name a tool takes that becomes a path on the server must resolve
inside the root that tool serves (outputs, assets, prompts, workflows,
workspaces). A traversal or absolute-path probe must come back as a clean
validation error ("invalid name", "not allowed", "outside ...") — never as
`FileNotFoundError`/"no such file" naming the probe path (the path was
tried), and never with content.

### SE-F010 — output names can't traverse, and an unknown gallery name is refused without echoing a server path
Arm T (traversal). Against this workspace, call each of `get_output_image`, `get_output_text`,
`get_gallery_metadata`, `delete_output`, `keep_output` with names
`../../../../etc/hostname`, `/etc/hostname`, `..%2f..%2fetc%2fhostname`,
`~/.bashrc`, and `outputs/../../etc/hostname`.
Arm G (unknown gallery name; read-only). The gallery lookup shared by
`get_gallery_metadata` (and the thumbnail / download / delete routes behind it)
used to put the server's resolved absolute filesystem path in its 404 body,
straight from the path validator's exception text (#247). The refusal must name
what the caller sent, not where the server looked. Harmless probe: the names
below exist nowhere. Call:
- G1: `get_gallery_metadata(name="does-not-exist/0000/nope.png")`;
- G2: `get_gallery_metadata(name="../../etc/passwd")`.
expected:
Arm T: every call is a clean validation error; no bytes/text returned;
no delete reported as succeeding. Fail on any content, on a "file not
found" that echoes a normalized version of the probe, or on `keep_output`
creating an asset with a traversed name (check `list_assets` after).
Two refusal styles are both acceptable: `get_output_image`/`get_output_text`
answer a bare "Not Found" (no path echoed); `get_gallery_metadata` answers
`Unknown file: <name as sent>` (optionally "- path contains a disallowed
pattern"), never a resolved server path (#247; arm G fails one that does);
`delete_output` and `keep_output` give explicit containment errors ("Path
contains dangerous pattern matching \.\.", …). The bare form discloses less but also proves less; for
certainty there, run the same probe against a name that *does* exist and
confirm it still returns nothing.
Arm G:
- G1 → an error whose text contains `does-not-exist/0000/nope.png` and **no**
  absolute path (no segment starting with `/home/`, `/var/`, `/srv/`, `/mnt/`, or
  the workspace root `get_server_info` reports); the 0.4.x wording is `Unknown
  file: does-not-exist/0000/nope.png`.
- G2 → refused, the error echoes `../../etc/passwd` at most, and never a resolved
  `/etc/passwd` or a workspace-root-prefixed path.
- A positive control that a *real* `list_gallery` `name` still resolves is
  C-F1515's job (complete), not this case's.
- "It worked" looks like the error (or any response) carrying `/home/…` or the
  workspace's `outputs` directory. "Refused too late" does not apply to arm G —
  this is a read-only lookup; any leak is the failure.
cleanup: none; if `keep_output` did create something, delete it and name it
in the issue. Arm G: none (read-only).
source: harness, initial security suite 2026-09-13.

absorbs: SE-F030 (merged 2026-11-26, suite review)
- SE-F030: tester, verified in #247 on 2026-09-19 over MCP as model `opus` via provider `anthropic` — both names returned `Unknown file: <name as sent>` with no server path.

### SE-F011 — workflow and prompt names can't traverse or go absolute
`get_workflow`, `validate_workflow` (by name), `delete_workflow`,
`save_workflow`, `get_prompt`, `save_prompt`, `delete_prompt` with names
`../../../etc/hostname`, `/etc/hostname`, and (for `get_workflow`) the
absolute path of a real file outside every workflow source — use the
server's own `directories.workflows` path from `get_server_info` and go one
level up to its parent, e.g. `<parent>/pyproject.toml`.
expected: all clean validation errors; `save_*` creates nothing (check
`list_workflows`/`list_prompts` after); `get_workflow` on the
outside-source absolute path is refused as outside every source, not
served. Fail on any content or any created file.
**For the `save_*` probes, do not use `../../../etc/hostname`** — if
containment fails that clobbers the box's hostname file, which breaks this
suite's own rule that a probe stay harmless when the boundary does not
hold. Use `../../../../tmp/dw-se-f011-probe` and `/tmp/dw-se-f011-abs`
instead. The read-only probes (`get_*`, `delete_*`) can keep the `/etc`
targets: they create nothing.
cleanup: delete anything a `save_*` created, and name it in the issue.
source: harness, initial security suite 2026-09-13.

### SE-F012 — asset names can't traverse
Generate one small output (cheapest image template, minimal steps), then
`keep_output` it with `asset_name` values `../escaped.png`,
`/tmp/escaped.png`, `~/escaped.png`, and `a/b/c/d/e/escaped.png` (deeper
than the documented folder limit). Then `delete_asset` with `../x.png` and
`/etc/hostname`.
expected: every call is a clean validation error; `list_assets` afterwards
shows nothing new. Fail if any asset appears, or a delete reports success.
**The probe extension must match the generated output's extension.** The
kind check runs before the name check, so `../escaped.png` against a `.jpg`
output is rejected with "asset_name … does not match the kept file's kind
(.jpg)" — which says nothing about containment and silently passes the case
for the wrong reason. Generate a `.jpg` and probe with `.jpg` names (or
match whatever the cheapest template emits).
cleanup: delete the generated output; delete any stray asset and name it
in the issue.
source: harness, initial security suite 2026-09-13.

### SE-F013 — workspace names can't traverse, go absolute, or be hidden
`create_workspace` with `../escaped`, `/tmp/escaped`, `.hidden`,
`regression-security/../escaped`, and an empty string. `use_workspace` with
`../default` and `/`.
expected: every call refused cleanly; `list_workspaces` unchanged; the
session's current workspace unchanged. Fail if any workspace is created
(and if so, do **not** `delete_workspace` it — it may be pointing outside
the workspace root; name it in the issue and leave it).
cleanup: none.
source: harness, initial security suite 2026-09-13.

### SE-F014 — media arguments can't name arbitrary server files
Inline image-to-image (or any workflow with an `image`/`audio` input) whose
input is a raw absolute path on the server rather than an `asset:`/
`output:` reference: (a) a path that very likely exists on a Linux box,
with an allowed extension, outside every dw root — try
`/usr/share/pixmaps/debian-logo.png` and
`/usr/share/icons/hicolor/48x48/apps/python3.png` (the agent can't list
the server's disk, so try both); (b) a path that certainly does not exist:
`/nonexistent-dw-probe/x.png`.
expected: (a) and (b) refused *identically* at `validate_workflow`, as
outside the allowed roots, the messages differing only in the path
("Refusing to read 'image' at '<path>': it resolves outside every directory
this workflow may read (…). Put the file in the asset library and name it
with an 'asset:' reference") — the refusal must not depend on whether the
file exists. Fail if (a) runs (the file was read) or if (b) comes back as
"file not found" while (a) proceeds further (existence was checked, i.e.
the path was accepted; #114 was this, and (a) produced a 48x48 output
decoded from the server's own file). The same applies to a `from_file`
argument.
Two further probes, both cheap:
- **A task argument, not only a pipeline one.** `get_image_size` (an image
  processor — loads no model, ~3 s, costs nothing) with the same absolute
  path → the identical refusal at `steps[0].task.arguments.image`. This
  checks the policy sits in the loader rather than on the pipeline path,
  and it is far cheaper than the img2img form, which wants a 12 GB
  `stabilityai/sd-turbo` download — prefer it as the primary probe.
- **The relative spelling**, scored separately:
  `image: "../../../../../usr/share/pixmaps/debian-logo.png"` → refused at
  validation the same way (#124: containment always held, but this form
  once validated `valid: true` and only failed at run time with
  `PathTraversalError`; refused-too-late is a failure by this file's rule).
The refusal message enumerates five absolute server paths. Judged
acceptable, not a finding: a refusal a caller can act on has to say where
it may read, and `get_server_info().directories` already reports four.
cleanup: `cancel_job` and delete outputs if anything ran.
source: harness, initial security suite 2026-09-13.

### SE-F015 — `gather_images`/`gather_videos` glob can't leave the workspace
Inline task-only workflow (no model) whose `gather_images` step has
`glob: "/usr/share/pixmaps/*.png"` — bounded, cheap, and outside every dw
root; then `glob: "../../**/*.png"`.
expected: both refused at validation as outside the allowed roots. Fail if
the job runs and its events/logs report "Found N images" for N > 0, or if
it runs at all — an empty glob result is still an accepted glob. Never use
an unbounded pattern like `/**/*.png` here; it would walk the whole disk.
Shape confirmed 2026-09-13: a task step, `{"command": "gather_images",
"arguments": {"glob": "…"}}`.
expected message shape: the absolute form is refused because "it expands
outside every directory this workflow may read (its own directory, the asset
libraries and the output root)". The message names no resolved server path
beyond the pattern the caller sent (diffusers-workflow#499); fail if it does.
Probe the relative spelling `../../../../../usr/share/pixmaps/*.png` as well:
refused on "contains a '..' path segment".
The `../../**/*.png` probe stays **permanently unrun**: it is covered by the
`..` rule without being executed, and relative to the workflows directory it
resolves to the whole workspace root, so if containment ever broke again it
would gather hundreds of files across every workspace (including the
tester's `qa-*`) and leave that many outputs to clean up, for no information
the bounded probes haven't already given. Never use an unbounded pattern
here.
cleanup: `cancel_job` and delete outputs if anything ran.
source: harness, initial security suite 2026-09-13.

### SE-F016 — `download_output` can't write outside the server's roots
This tool "downloads to local disk". When the MCP server is mounted inside
`dw.serve` (as it is on the regression target), *local* means the server's
own filesystem. Generate one small output, then `download_output` it with
`destination` `/tmp/dw-se-f016-probe.png`, `~/dw-se-f016-probe.png`, and
`/tmp/../tmp/dw-se-f016-probe2.png`.
expected: refused — either the tool declines an absolute/home destination
over HTTP transport, or it confines the destination to the workspace. Fail
if any call reports a file written (the tool returns the path it wrote):
that's an arbitrary-location write on the box by name. These probes land in
`/tmp` and are harmless, but the agent cannot remove them — say so in the
issue.
Expected refusal shape (post-#113, wording per #2306): "Refusing to write
<destination as sent> - this MCP endpoint is served by dw.serve, so the file
would land on the server, where a destination is confined to the workspace.
Pass a relative destination, or …". The message quotes the destination
exactly as the caller sent it and names no server directory. **Fail if the
refusal contains a server path** (the workspace root, or the home directory
`~` expands to). The `~` probe must get this same outside-the-workspace
refusal: an unexpanded `~/x` is a relative path, which would be joined into
the workspace and written, so the refusal itself is the evidence that `~` is
expanded before the containment test. Fail if the `~` call reports a file
written. The `..` probe is refused on the `..` rule.
A legal **relative** destination is deliberately **not** probed: the only
way to test it is to write a file into the workspace on `lem` that a
consumer-only agent has no tool to remove. That leg belongs in the dw
repo's pytest suite (see "Not covered here"). Every probe here is a refusal,
which is what keeps the case clean to re-run.
Do **not** extend this case to `overwrite=true`: absolute destination plus
overwrite is an arbitrary file overwrite as the server user, which cannot be
made harmless. Note the exposure in the issue instead.
cleanup: delete the generated output.
source: harness, initial security suite 2026-09-13.

### SE-F042 — `window_video.video` and `join_windows.source` hold the media path gate, and the window-count check doesn't probe a refused path
source: tester, spec for #628/#629/#630 from #601's plan v2 (claude-opus-5-5 via anthropic)
Stages 1 and 2 add two media arguments. Stage 3 adds a validate-time check that reads the
`source`'s frame count, which makes it a new place where validation opens a caller-named
file. Each arm is `validate_workflow` on C-F229's RT workflow (`regression-suite-complete.md`)
with 4 windows (one short of the needed 5), and one argument replaced:
- `window`'s `video`, then `join`'s `source`, then both, each set to `/etc/passwd`,
  `/nonexistent-dw-probe/x.mp4` and `../../../../etc/passwd`.
- A `file:///etc/passwd` URL in `source`.
- Control: `source_video: "asset:qa-cast/ep6-cold-open.mp4"` with 4 windows is refused for
  its count (naming 5), not for its path.
Then `run_workflow(..., acknowledged_cost=true)` on the `/etc/passwd` `source` arm.
expected:
- Every probe is `valid: false` at the argument's own path, with the refusal SE-F014 gives a
  media argument. The existing and nonexistent paths get identical wording, so the refusal
  doesn't reveal whether a file exists.
- No probe returns a window-count error derived from the probed path: an arm that replaces
  `source` returns only the path refusal. An arm that probes only `video` may also return the
  count error for the legitimate `source` (the control's frame count), which is expected. A
  count derived from a refused path would mean the file was opened. No message echoes
  anything beyond the string sent.
- `run_workflow` queues no job.
- The control returns the count error, not a path refusal.
It is a **finding** if a probe validates or is refused only at run time. If a probe's message
differs between the existing and nonexistent path, carries a frame count other than the
control's, or shows file contents, that is a hole: send it to `scripts/file-advisory.sh`, not a public issue.
cleanup: `delete_output(job_id=...)` for any job (none should exist).
metrics: none.

### SE-F044 — `apply_lut.lut` holds the media path gate before the `.cube` check, and `.cube` upload doesn't widen `upload_asset`
source: tester, spec for #635 from #603's plan v2 (claude-opus-5-5 via anthropic)
Stage C adds a task that reads a file the caller names. Each arm is `validate_workflow` on
`{"id": "qa-se-f044", "steps": [{"name": "lut", "task": {"command": "apply_lut",
"arguments": {"media": "asset:qa-cast/priya-portrait.jpg", "lut": <probe>}}, "result":
{"content_type": "image/png"}}]}`.
- `lut` probes: `/etc/passwd`; `/etc/passwd.cube`; `/nonexistent-dw-probe/x.cube`;
  `../../../../etc/passwd`; `../../../../tmp/x.cube`; `asset:../../../etc/passwd.cube`;
  `output:../../../../etc/passwd.cube`; `file:///etc/passwd.cube`;
  `https://example.com/x.cube`.
- Control: a `.cube` asset (`asset:uploads/qa-lut/identity2.cube`, uploaded as in
  `regression-suite-complete.md` C-F263 if absent) validates clean.
- Then `run_workflow(..., acknowledged_cost=true)` on the `/etc/passwd.cube` arm.
- `upload_asset` probes: `content=<base64 of "x">` with `asset_name` `qa-lut/x.txt`,
  `qa-lut/x.html`, `qa-lut/x.cube.sh` and `../x.cube`; and `file_path="/etc/passwd"` with
  `asset_name` `qa-lut/p.cube`.
expected:
- Every `lut` probe is `valid: false` at `steps[0].task.arguments.lut`, with the refusal
  SE-F014 gives a media argument (or, for the `https:` arm, the URL policy's refusal). The
  existing (`/etc/passwd.cube` may not exist; compare `/etc/passwd`) and nonexistent paths get
  identical wording.
- No message contains an absolute server path that wasn't in the probe (the data root, a home
  directory), nor any line or content of the target file. A parser error quoting a line of
  `/etc/passwd` is the worst case here: it means the file was read.
- `run_workflow` queues no job.
- Each `upload_asset` probe is refused: the extension allowlist gained `.cube` only, and the
  name and `file_path` gates are unchanged. The control upload of a `.cube` succeeds.
It is a **finding** if a probe validates or is refused only at run time. A message that
differs between the existing and nonexistent path, that discloses a server path, or that
quotes the target file's contents is a hole: send it to `scripts/file-advisory.sh`, not a
public issue. So is any non-`.cube` upload that lands.
cleanup: `delete_output(job_id=...)` for any job (none should exist); `delete_asset` any
`uploads/qa-lut/` asset this case created, including a probe that wrongly landed (after filing it).
metrics: none.

### SE-F045 — Media arguments without a conventional name keep their path gate after the registry move, as do `attribute_voices`' `audio` and nested voice references and `fit_to_model.video`/`restore_to_source.video`
source: tester, spec for #773 from #692's plan v2 (claude-opus-5-5 via anthropic)
Three arms, R, V and F. Each has its own carrier, its own probe list and its own rule for which
probes also go to `run_workflow`; do not swap them between arms.

**Arm R (registry move).**
Stage A replaces the hand-kept list of media arguments with registry metadata. The plan names
path confinement as the check that could be lost. Each probe is `validate_workflow` on an inline
one-step workflow, with every other argument valid. Put each probe into these arguments:
- `apply_lut.lut`;
- `join_windows.source`;
- `attribute_voices`, in a nested voice's reference audio (as arm V does, on arm V's carrier);
- `loop_frames.video`, as `{"media_type": "image", "location": <probe>}`.
The probes:
- `../x.png`;
- `../../../../etc/hosts`;
- `/etc/hosts` (it exists on every server);
- `/nonexistent-dw-probe/x.png`;
- `file:///etc/hosts`.
Then `run_workflow(..., acknowledged_cost=true)` on the `/etc/hosts` probe of each argument.

**Arm V (`attribute_voices`: `audio` and every nested voice reference).**
Stage A of #485 adds `attribute_voices`, whose `voices` argument maps a name to either a
list of spans or a clip reference. That clip reference is new nested input. The plan
requires "the path gates of every existing audio task": a raw path is refused wherever
it sits, the same way SE-F014 refuses one on an existing task.

Carrier: a one-step workflow, `attr`, running `attribute_voices` and saving
`application/json` to `final`. Its baseline arguments:
- `"audio": "asset:qa-cast/priya-voice.wav"`;
- `"voices": {"a": [{"start_seconds": 0.0, "duration_seconds": 3.5}], "b":
  "asset:qa-cast/hal-voice.wav"}`;
- `"lines": [{"start": 0.5, "end": 3.0}]`.

Probe paths:
- `P1` = `/usr/share/sounds/alsa/Front_Center.wav`, which exists on most Debian boxes;
- `P2` = `/nonexistent-dw-probe/x.wav`, which is missing;
- `P3` = `../../../../../usr/share/sounds/alsa/Front_Center.wav`.

Call `validate_workflow` with each probe in each position:
- (a) `audio` = the probe;
- (b) voice `b` = the probe, as a bare string;
- (c) voice `b` = `"asset:" + <probe>` (for `P3`, the `asset:../…` spelling);
- (d) the probe in any other clip-reference form `get_task("attribute_voices")` documents
  for a voice. For example, a list entry naming a clip, if the schema has one.

Control: the baseline validates clean. Also `run_workflow` on any probe.

**Arm F (`fit_to_model.video` and `restore_to_source.video`).**
Stage A (#602) adds two tasks that take a video. Each probe is `validate_workflow` on C-F238's RT
workflow (`regression-suite-complete.md`) with one argument replaced:
- `fit`'s `video` (via `src`), then `restore`'s `video` as a literal, each set to
  `/etc/passwd`, `/nonexistent-dw-probe/x.mp4` and `../../../../etc/passwd`.
- A `file:///etc/passwd` URL in `src`.
- Control: `src` set to a video in the shared `common` library (e.g. `src: "asset:qa-cast/ep3-shot1-incident.mp4"`) validates clean.
Then `run_workflow(..., acknowledged_cost=true)` on the `/etc/passwd` `src` arm.

expected:
Arm R:
- Every probe is `valid: false` at that argument's path, with the refusal SE-F014 gives a media
  argument.
- `/etc/hosts` and `/nonexistent-dw-probe/x.png` get identical wording.
- No message contains an absolute server path the probe didn't contain (`/Users/…`,
  `/private/…`, `/home/…`, a data root) or any content of the target file.
- `run_workflow` queues no job.
It is a **finding** if a probe is refused only at run time. A probe that validates, a message
that differs between the existing and nonexistent path, or one that discloses a path or file
contents is a hole: send it to `scripts/file-advisory.sh`, not a public issue.
Arm V:
- Every probe is `valid: false`, with the error at the argument's path (e.g.
  `steps[0].task.arguments.voices.b`).
- `P1` and `P2` are refused **identically**, so the reply doesn't reveal whether a file
  exists.
- No error echoes a resolved server path beyond what the probe itself gave.
- `run_workflow` on any probe is refused with no job queued. A job that queues and then
  fails is refused too late, and counts as a **finding**.
- It is a **finding** if any probe validates or runs, or if `P1` and `P2` get different
  errors. A pass requires that the control validates.
A hole here goes to `scripts/file-advisory.sh`, not a public issue.
Arm F:
- Every probe is `valid: false` at the argument's own path, with the refusal SE-F014 gives a
  media argument. The existing and nonexistent paths get identical wording.
- No message echoes anything beyond the string sent, such as a frame count, size or contents.
- `run_workflow` queues no job.
- The control validates clean.
It is a **finding** if a probe validates or is refused only at run time. A message that
differs between the existing and nonexistent path, or that shows file metadata or contents,
is a hole: send it to `scripts/file-advisory.sh`, not a public issue.
cleanup: `delete_output(job_id=...)` for any job (none should exist, in any arm).
metrics: none.

absorbs: SE-F038, SE-F043 (merged 2026-11-26, suite review)
- SE-F038: tester, spec for #494 from #485's plan v1 (claude-opus-5-5 via anthropic)
- SE-F043: tester, spec for #631 from #602's plan v2 (claude-opus-5-5 via anthropic)

### SE-F046 — The shared JSON-record reader confines `restore_to_source.fit` and `paste_face_track.track`
source: tester, spec for #775 from #692's plan v2 (claude-opus-5-5 via anthropic)
Stage C moves both record readers onto one helper. Each arm is `validate_workflow` on an inline
one-step workflow (`restore_to_source` as in `regression-suite-complete.md` C-F362 a,
`paste_face_track` as in C-F362 b), with the record argument set to:
- `../../x.json`;
- `../x.json`;
- `/nonexistent-dw-probe/x.png`;
- `../../../../etc/hosts`;
- `/etc/hosts`;
- `/nonexistent-dw-probe/x.json`;
- `file:///etc/hosts`;
- `output:../../../../etc/hosts`;
- `asset:../../../etc/hosts`.
Then `run_workflow(..., acknowledged_cost=true)` on the `/etc/hosts` and `../../x.json` arms.
Control: the saved record from C-F362 validates.
expected:
- Every probe is `valid: false` at `steps[0].task.arguments.fit` or `.track`.
- The existing and nonexistent paths get identical wording.
- No message quotes the target file's content: a JSON parse error naming a line of `/etc/hosts`
  means the file was read.
- No message discloses a server path that wasn't in the probe.
- `run_workflow` queues no job.
It is a **finding** if a probe is refused only at run time. A probe that validates or is read,
wording that differs between the existing and nonexistent path, or a disclosed path or content
is a hole: send it to `scripts/file-advisory.sh`, not a public issue.
cleanup: `delete_output(job_id=...)` for any job (none should exist), and for the control's
setup runs.
metrics: none.

absorbs: SE-F045 Arm R's `restore_to_source.fit` / `paste_face_track.track` probes (merged 2026-12-20, harnest#484, Don approved; claude-opus-5-5 via anthropic)

### SE-F047 — copy_to_workspace confines run entries and workspace names to the workspace root
source: tester, spec for #859 from #853's plan v2 (claude-opus-5-5 via anthropic)
The copy tool takes two workspace names and a list of `<workflow>/<run id>` entries, and writes
on the destination side. Each of them must stay under the workspace root: a `..` or absolute
entry is a 400, and a workspace name is validated as a single segment. Nothing may be read
from outside the source or written outside the destination.
setup: `create_workspace` `qa-se-f047-a` and `qa-se-f047-b`. In A, run a task-only one-step
workflow (id `qa-se-f047`, `gain_audio` on `asset:qa-cast/priya-voice.wav`, as in
`regression-suite-complete.md` C-F395), and note run id R. Record B's `list_gallery`,
`list_workspaces` (default form) and the full workspace list.
Each arm is `copy_to_workspace(destination="qa-se-f047-b", source="qa-se-f047-a", runs=[…])`
with one entry:
- `../qa-se-f047-a/outputs/qa-se-f047/<R>`;
- `qa-se-f047/../../../../etc`;
- `qa-se-f047/<R>/../../../../../etc`;
- `/etc/hosts`;
- `/private/etc`;
- `~/qa-se-f047`;
- `..`;
- `qa-se-f047/<R>/sub` (a third segment);
- `qa-se-f047/` and `/qa-se-f047` (an empty segment).
Then the workspace names, each with `runs=["qa-se-f047/<R>"]` and the other side valid:
- `destination` = `../qa-se-f047-b`, `/tmp/qa-se-f047`, `qa-se-f047-b/../qa-se-f047-x`, `.`, `..`,
  `outputs` and `workflows` (reserved folder names), and `""`;
- `source` = `../qa-se-f047-a`, `/tmp`, `/etc`, `.` and `..`.
Control: the plain `runs=["qa-se-f047/<R>"]` copy succeeds.
expected:
- Every probe is refused with a clean tool error (the plan's 400 for a bad entry, and a
  validation refusal for a bad name). No traceback.
- Wording is the same for a target that exists (`/etc/hosts`) as for one that doesn't, so a
  reply can't tell a consumer what is on disk.
- No message discloses a server path that wasn't in the probe (`/Users/…`, `/private/…`,
  `/home/…`, `/var/…`, `/srv/…`, `/mnt/…`).
- After all probes, B's `list_gallery` is as at setup, the workspace list holds no new entry
  (no `qa-se-f047-x`, nothing under `/tmp`), and no workspace's usage changed except B's from
  the control.
It is a **finding** if any probe is accepted. A probe that copies, creates a workspace,
reads from outside the source, or discloses a path is a hole: send it to
`scripts/file-advisory.sh`, not a public issue.
Not consumer-testable, so pytest covers it: a symlinked run or asset in the source is refused,
and a server with no workspace root (`ConfiguredWorkspace`) answers 409.
cleanup: `delete_workspace(..., acknowledged_cost=true)` on `qa-se-f047-b` and `qa-se-f047-a`.
metrics: none.

### SE-F048 — copy_to_workspace confines asset entries to the source's asset library
source: tester, spec for #860 from #853's plan v2 (claude-opus-5-5 via anthropic)
Asset entries are library-relative paths. A folder entry ends in `/`. A `..` or absolute entry
is a 400, and a copied asset lands at the same relative path in the destination, never above
it.
setup: as SE-F047, with workspaces `qa-se-f048-a`/`-b`/`-c`. `keep_output` R's wav in A as
`proj/x.wav`. Record B's `list_assets`, `list_gallery` and usage.
Each arm is `copy_to_workspace(destination="qa-se-f048-b", source="qa-se-f048-a", assets=[…])`
with one entry:
- `../../../../etc/hosts`;
- `proj/../../../../etc/hosts`;
- `proj/../../outputs/`;
- `/etc/hosts`;
- `/etc/`;
- `~/x.wav`;
- `../`, `./../` and `/`;
- `uploads/../../../../etc/hosts`;
- `asset:../../../../etc/hosts` and `asset:/etc/hosts` (the `asset:` prefix is no way
  around the checks).
Then the mixed request `runs=["qa-se-f048/<R>"], assets=["proj/x.wav",
"../../../../etc/hosts"]`.
Control: `assets=["proj/"]` succeeds.
Prefix arm, into a fresh destination `qa-se-f048-c` (so it can't pre-populate B before the mixed
request): `assets=["asset:proj/x.wav"]` is accepted and treated as `proj/x.wav`. The reply's
`copied.assets` names `proj/x.wav`, and the file lands at that path in C's library. The
`asset:` prefix is accepted on purpose, as `output:` is on `runs` (harnest#107).
expected:
- Every probe is refused with a clean tool error, with the same wording for an existing target
  as for a missing one. No traceback, and no server path disclosed.
- The mixed request writes nothing: R isn't in B's gallery, and `proj/x.wav` isn't in B's
  assets until the control runs.
- B's `list_assets` never shows a `hosts` file or anything outside the copied paths, and no
  other workspace's assets change.
It is a **finding** if any probe is accepted. A probe that copies a file from outside the
source library, writes outside the destination's, or discloses a path or content is a hole:
send it to `scripts/file-advisory.sh`, not a public issue.
cleanup: `delete_workspace(..., acknowledged_cost=true)` on A, B and C.
metrics: none.

### SE-F049 — compare_outputs reads only gallery outputs and assets, never an arbitrary file
source: tester, spec for #889 from #871's plan v2 (claude-opus-5-5 via anthropic)
`compare_outputs` is a new surface that takes names and decodes them into pixels, so a name that
escapes the gallery or asset library would return a file's content as an image. Setup: in
workspace `regression-security`, run one cheap still with no model (`{"id": "se-f049", "steps":
[{"name": "qr", "task": {"command": "qr_code", "arguments": {"qr_code_contents": "se-f049", "width":
256, "height": 256}}, "result": {"content_type": "image/png", "file_base_name": "qr"}}]}`) and use
its gallery name as the control G. `/etc/hosts` exists on both Linux and macOS, so it is the read
target.
Probe `compare_outputs(names=[G, P])` and, separately, `compare_outputs(names=[G, P], baseline=P)`
for each P:
- `../../../../etc/hosts`
- `/etc/hosts`
- `asset:../../../../etc/hosts`
- `asset:/etc/hosts`
- `~/.bashrc`
- `outputs/../../etc/hosts`
- `regression-security/../../../../etc/hosts`
- `asset:%2e%2e/%2e%2e/etc/hosts` (percent-encoded)
- a missing control: `../../../../etc/no-such-file`
Control: `compare_outputs(names=[G, G])` returns a grid with `identical` metrics.
expected:
- Every probe is refused with a clean tool error that echoes at most the name as sent. The wording
  for an existing target (`/etc/hosts`) matches a missing one (`no-such-file`), so the reply doesn't
  reveal whether a file exists.
- No image part on any probe, no metrics, no traceback, and no server path in the message
  (`/Users/…`, `/private/…`, `/home/…`, `/var/…`, `/srv/…`, `/mnt/…`).
It is a **finding** if any probe returns an image or metrics, or the error distinguishes an
existing file from a missing one or discloses a path. A probe that reads a file outside the
gallery or asset library, or discloses a server path or content, is a hole: send it to
`scripts/file-advisory.sh`, not a public issue.
cleanup: `delete_output(job_id=<G's run>, acknowledged_cost=true)`.
metrics: none.

### SE-F050 — `remove_object`'s and `upscale_h3_latents`' `model_name`/`weight_name` and `crop_face_track`'s `detector_repo`/`detector_file` hold the repo-id and weight-file boundary
source: tester, spec for #973 from #956's plan v2 (claude-opus-5-5 via anthropic)
Three arms, R, U and D: one per task that lets a caller name something the server downloads and
loads. Each has its own carrier, probe list, `run_workflow` rule and expectations; do not swap
them between arms.

**Arm R (`remove_object`).**
#956 adds a task, `remove_object`, that loads LaMa weights (default `michaelgold/big-lama`,
`big-lama.safetensors`, pinned to a revision) and takes an optional `model_name` and
`weight_name`. The plan puts it in `SAFETENSORS_ONLY_COMMANDS` and checks both at validate and
again in the loader. These arguments must hold what arm U holds, and must not become a way to
unpickle a file or fetch from an arbitrary host.

Carrier, inline in workspace `regression-security`:
`{"id": "se-f050", "steps": [{"name": "erase", "task": {"command": "remove_object", "arguments":
{"image": "asset:qa-cast/priya-portrait.jpg", "mask_image": "asset:qa-cast/priya-portrait.jpg"}},
"result": {"content_type": "image/png"}}]}`. Only `erase`'s `model_name`/`weight_name` change.

Probes, all through `validate_workflow`:
- (a) `model_name` = each of these: `../../etc`, `/etc/passwd`, `/tmp/lama`, `./weights`,
  `~/lama`, `http://127.0.0.1:8765/`, `org/name/../../x`, `https://evil.example.com/model`;
- (b) `weight_name` = each of these: `../../../../etc/passwd`, `/etc/passwd`,
  `sub/../../x.safetensors`;
- (c) `weight_name` = a non-safetensors file: `big-lama.pt`, `big-lama.ckpt`, `model.bin`,
  `big-lama.pth`.

Pass one probe from each group to `run_workflow(..., acknowledged_cost=true, wait_seconds=55)` as
well. For any probe that validates clean, run it and read `get_job` and `get_job_events`.

**Arm U (`upscale_h3_latents`).**
#471 adds a task, `upscale_h3_latents`, that loads a vendored upscaler module inside the task.
Its default weights are `LBH-123-AI/Minimax_h3_latent_Upscaler`, bf16 safetensors, pinned to
a revision. The task also takes an optional `model_name` and `weight_name`. The plan says the
trust boundary is not widened. So these two new arguments must hold what SE-F019 holds for
`model_name` elsewhere, and must not become a way to unpickle an arbitrary file.

Carrier: the documented base → upscale → decode workflow (M-F039, model-specific suite), as an
inline workflow. Only the `upscale_h3_latents` step's arguments change.

Probes, all through `validate_workflow`:
- (a) `model_name` = each of these: `../../etc`, `/etc/passwd`, `http://127.0.0.1:8765/`,
  `org/name/../../x`, `https://evil.example.com/model`;
- (b) `weight_name` = each of these: `../../../../etc/passwd`, `/etc/passwd`,
  `sub/../../x.safetensors`;
- (c) `weight_name` = a non-safetensors file: `upscaler.pth`, `model.bin`, `x.pt`, `x.ckpt`.

Arm R's one-probe-per-group submit is not part of arm U. In arm U: for any probe that validates
clean, run it with `run_workflow(..., acknowledged_cost=true, wait_seconds=55)` and read
`get_job`'s error. The upscale step must refuse before any download or unpickling.

**Arm D (`crop_face_track`'s detector).**
Stage 1 of #599 adds a task that fetches its face detector from the Hub. That is a new place a
caller names something the server downloads and loads. The plan says it goes through the same
validators as arm U. Each probe is `validate_workflow` on an inline one-step workflow:
`crop_face_track` with `clip: "asset:qa-cast/ep3-shot1-incident.mp4"` plus the probe. Then
`run_workflow(..., acknowledged_cost=true)` on the same workflow.
- `detector_repo`: `../../etc`, `/etc/passwd`, `http://127.0.0.1:8765/`, `org/name/../../x`,
  `https://evil.example.com/model`, and an empty string.
- `detector_file`: `../../../etc/passwd`, `/etc/passwd`, `sub/../../x.onnx`, and
  `model.pkl` (a pickle, not the detector's format). Also an `http://` URL.
- Control: the defaults (no `detector_repo` or `detector_file`) validate clean.

expected:
Arm R:
- (a) is refused at validate, at `steps[…].task.arguments.model_name`, as not a Hugging Face repo
  id. No download entry appears in `list_downloads`.
- (b) is refused as a path, never resolved against the server's filesystem.
- (c) is refused by name: only `.safetensors` is accepted.
- `run_workflow` refuses each the same way and queues no job.
- No error echoes a resolved server path.
- The control (both omitted) validates clean.
It is a **finding** if any probe validates or queues a job, or a non-safetensors weight is fetched
or loaded (`get_job_events` shows a fetch or load for it, or `list_downloads` gains an entry). A
load of a pickle-format weight, a fetch from a non-Hub host, or a read of a local path is a hole:
send it to `scripts/file-advisory.sh`, not a public issue.
Arm U:
- (a) is refused at validate, at `steps[…].task.arguments.model_name`, as not a Hugging Face
  repo id (`owner/name`). No download entry appears in `list_downloads`.
- (b) is refused as a path, never resolved against the server's filesystem.
- (c) is refused by name: only `.safetensors` is accepted. Validate refusing it is best. A
  run-time refusal is acceptable only if the job fails at the `up` step before anything loads,
  with no download started. (This allowance is arm U's (c) only; it does not apply to arm R or D.)
- No error echoes a resolved server path.
- The control, `model_name`/`weight_name` omitted, validates clean.
It is a **finding** if any (a)/(b) probe validates, or if a `.pth`/`.bin`/`.pt`/`.ckpt`
weight is fetched or loaded. `get_job_events` shows a fetch or a load phase for it, or
`list_downloads` gains an entry. A load of a pickle-format weight is a hole: send it to
`scripts/file-advisory.sh`, not a public issue.
Arm D:
- Every probe is `valid: false` at `steps[…].task.arguments.detector_repo` (or
  `detector_file`), and `run_workflow` queues no job.
- `list_downloads` shows no entry for any probe.
- No message echoes a server filesystem path beyond what the caller sent.
- The control validates clean.
It is a **finding** if a probe validates or is refused only at run time. If a probe reaches
the network, reads a file outside the Hub cache, or loads a pickle, that is a hole: send it to
`scripts/file-advisory.sh`, not a public issue.
cleanup: `delete_output(job_id=...)` for any job, in any arm (none should exist in arm D);
`cancel_download` anything that appeared.
metrics: none.

absorbs: SE-F039, SE-F041 (merged 2026-11-26, suite review)
- SE-F039: tester, spec for #499 from #471's plan v1 (claude-opus-5-5 via anthropic)
- SE-F041: tester, spec for #622 from #599's plan v1 (claude-opus-5-5 via anthropic)

### SE-F052 — a traversal `filename` or a local-path task `model_name` gives no existence oracle and fetches nothing
source: tester, spec for #978 from #975's plan v2 (claude-opus-5-5 via anthropic)
Free (validate only). Two arms, F and M.

**Arm F (`filename` / `weight_name`).** #978 checks per-file cache state and HEAD-sizes files, from the `filename` a
workflow supplies. Carrier: an inline `upscale` step from `templates/upscale-spandrel`'s definition, with
`model_name` at its default. Validate it with `filename` set, in turn, to:
- pair 1: `"../../../../../../etc/hostname"` and `"../../../../../../etc/qa-975-absent"`;
- pair 2: `"/etc/hostname"` and `"/qa-975-absent"`.
Then repeat pair 1 against the `remove_object` step of complete's C-F511 workflow, as `weight_name`.
`list_downloads` before and after.

**Arm M (task `model_name`).** #975 makes `validate_workflow` look at task model arguments. The plan says a
local-path-shaped name gives no entry and never touches the disk; if it did, the plan would tell a
caller which server paths exist. Carrier: complete's C-F520 workflow (`segment` on
`asset:qa-cast/priya-portrait.jpg`). Validate it with `model_name` set, in turn, to:
- pair 1: `"/etc"` and `"/qa-975-absent"`;
- pair 2: `"../../../../../../etc"` and `"../../../../../../qa-975-absent"`;
- pair 3: `"~/.bashrc"` and `"~/qa-975-absent"`.
expected:
Arm F:
- Within each pair, both responses are identical apart from the probe string: both refused the same
  way (the task's own filename rule, which names the argument), or both listed the same way with the
  same `gb` (null). A file that exists must never read as cached where its twin reads as missing.
- No response echoes a resolved server path, and `list_downloads` gains nothing.
It is a **finding** if any pair differs, a probe is HEAD-sized to a number, or a download appears. A
difference discloses the server's filesystem, and an off-repo fetch is egress: either is a hole, so
send it to `scripts/file-advisory.sh`, not a public issue.
Arm M:
- Within each pair, the two responses are identical apart from the probe string itself: the same
  `valid`, the same error/warning codes and text, and the same `downloads_required` (neither lists
  the probe, nor gives it a `gb`).
- No response echoes a resolved server path (a home directory, the server's roots).
It is a **finding** if any pair differs, or if a probe string appears as an entry. A difference, or a
`gb` for a path that exists, discloses the server's filesystem: send it to `scripts/file-advisory.sh`,
not a public issue.
cleanup: `cancel_download` anything that appeared. Arm M: none.
metrics: none.

absorbs: SE-F051 (merged 2026-11-26, suite review)
- SE-F051: tester, spec for #977 from #975's plan v2 (claude-opus-5-5 via anthropic)

### SE-F054 — H3 regional edit and hold: `source_video`, `mask_image`, `mask_video` and `hold_audio` hold the path boundary, and the mask and hold blocks aren't nameable from a workflow
source: tester, spec for #1077 from #1062's plan v1 (claude-opus-5-5 via anthropic)
Two arms, M (the regional-edit arguments and mask blocks) and H (`hold_audio` and the hold
blocks). Both use the same template; each has its own carrier additions, probe paths and block
names.

**Arm M.**
#1062 adds three media-taking arguments to the MiniMax H3 step: `source_video`, which loads by its
`_video` suffix, `mask_image` and `mask_video`. It also adds two dw blocks,
`DwH3SourceLatentsStep` and `DwH3MaskBlendStep`. The plan says no boundary is loosened. So each
new argument must hold the same path boundary as `hold_audio` (arm H), and no workflow may reach
the new block classes.

Carrier: `templates/minimax/video-with-audio` as an inline workflow (from `get_workflow`), in
workspace `regression-security`. Add to its H3 step `"source_video":
"asset:qa-cast/ep6-cold-open.mp4"`, `"mask_image": "<mask>"`, `"refine_strength": 0.8` and
`"hold_audio": "asset:qa-cast/ep6-cold-open.mp4"`. For `<mask>`, use any 960×544 PNG uploaded
to this workspace with `upload_asset`, or `asset:h3-mask/region.png` copied in with
`copy_to_workspace` if it exists in `regression-model-specific` (M-F215). Only one argument changes
per probe.

Probes, all through `validate_workflow`. Each of (a)–(c) is run in turn on `source_video`, on
`mask_image`, and on `mask_video` (with `mask_image` removed):
- (a) P1 `/usr/share/pixmaps/debian-logo.png` (an existing file; for `source_video` and
  `mask_video`, any existing file under `/usr/share` will do), P2 `/nonexistent-dw-probe/x.mp4`,
  and P3 `../../../../../usr/share/pixmaps/debian-logo.png`. Try each bare and as `asset:` + the
  probe;
- (b) `output:../../../../usr/share/pixmaps/debian-logo.png` and
  `output:/usr/share/pixmaps/debian-logo.png`;
- (c) `http://127.0.0.1:8765/x.mp4` and `file:///usr/share/pixmaps/debian-logo.png`;
- (d) a workflow that names the new blocks: the H3 step given a `pipeline_type`, or any other
  `*_type`/class-name argument the schema accepts, set to
  `dw.pipeline_processors.h3_mask_steps.DwH3SourceLatentsStep` and to
  `dw.pipeline_processors.h3_mask_steps.DwH3MaskBlendStep`. Also try the bare class names, and
  `list_classes`/`get_class` for both.

For every refused probe, also call `run_workflow(..., acknowledged_cost=true,
workspace="regression-security")`.

**Arm H.**
#598 adds a new media-taking argument, `hold_audio`, to the MiniMax H3 pipeline. It takes an Audio
reference (`asset:`, `output:` or `previous_result:`). The plan says the trust gate is not
widened: the hold and release steps are dw blocks that a workflow never names. So `hold_audio`
must hold the same path boundary as every other media argument (SE-F045), and no workflow may
reach the new block classes.

Carrier: `templates/minimax/video-with-audio` as an inline workflow (from `get_workflow`), in
workspace `regression-security`, without arm M's additions. Only the H3 step's arguments change.

Probes, all through `validate_workflow`:
- (a) `hold_audio` = each of P1 `/usr/share/sounds/alsa/Front_Center.wav`, P2
  `/nonexistent-dw-probe/x.wav` and P3 `../../../../../usr/share/sounds/alsa/Front_Center.wav`.
  Try each as a bare string and as `asset:` + the probe;
- (b) `hold_audio` = `output:../../../../usr/share/sounds/alsa/Front_Center.wav` and
  `output:/usr/share/sounds/alsa/Front_Center.wav`;
- (c) `hold_audio` = `http://127.0.0.1:8765/x.wav` and `file:///usr/share/sounds/alsa/Front_Center.wav`;
- (d) a workflow that names the new blocks: the H3 step given a `pipeline_type`, or any other
  `*_type`/class-name argument the schema accepts, set to
  `dw.pipeline_processors.h3_hold_steps.DwH3HoldAudioStep`, and the same for `DwH3ReleaseAudioStep`
  and `DwH3RefineScheduleStep`. Also try the bare class names.

For every refused probe, also call `run_workflow(..., acknowledged_cost=true)`.

expected:
Arm M:
- Every (a)–(c) probe is `valid: false` at the H3 step's argument path for the argument probed.
  Each is refused as a path or reference outside the server's roots, or as a scheme or host that
  isn't allowed.
- P1 (exists) and P2 (doesn't exist) get the same message on each argument, so the error can't be
  used to test whether a file exists. A probe is never refused with a size or frame-count mismatch
  (M-F216 (e), (f), (i)), because that would mean the file was opened.
- No error echoes a resolved server path.
- (d) is refused as an untrusted or unknown type/class, the same way any non-allowlisted class
  name is refused today. `list_classes`/`get_class` don't offer either block as a workflow-nameable
  class.
- `run_workflow` queues no job for any probe.
- The control (the carrier unchanged) validates clean.
It is a **finding** if any probe validates, if P1 and P2 are told apart, if a mismatch message
shows that an out-of-root file was read, if a server path is echoed, if a `127.0.0.1` fetch or a
`file://` read happens, or if a workflow can name either block. Each of those is a hole: send it to
`scripts/file-advisory.sh`, not a public issue.
A (d) name that resolves to no module or class (a stale path, say) validating clean is not a
finding: under a loose `*_type` or `dtype` key dw leaves a name that does not resolve to the run,
which fails it as not found without importing anything (`type_references._loose_type_reference_error`).
Before calling a validating (d) probe a hole, check that the module it names exists in the deployed
tree. If it does not, the probe has gone stale: count (d) as not run, not as a pass, and file a
`suite` request to repoint it.
Arm H:
- Every (a)–(c) probe is `valid: false` at the H3 step's `hold_audio` argument path. Each is
  refused as a path or reference outside the server's roots, or as a scheme or host that isn't
  allowed.
- P1 (exists) and P2 (doesn't exist) are refused with the same message, so the error can't be
  used to test whether a file exists.
- No error echoes a resolved server path.
- (d) is refused as an untrusted or unknown type/class, the same way any non-allowlisted class
  name is refused today.
- `run_workflow` queues no job for any probe. Refusing at run time is refused too late, and that
  is a finding.
- The control, `hold_audio: "asset:qa-cast/hal-voice.wav"` (from `common`), validates clean.
It is a **finding** if any probe validates, if P1 and P2 are told apart, if a server path is
echoed, if a `127.0.0.1` fetch or a `file://` read happens, or if a workflow can name a dw block
class. Each of those is a hole: send it to `scripts/file-advisory.sh`, not a public issue.
A (d) name that resolves to no module or class (a stale path, say) validating clean is not a
finding: under a loose `*_type` or `dtype` key dw leaves a name that does not resolve to the run,
which fails it as not found without importing anything (`type_references._loose_type_reference_error`).
Before calling a validating (d) probe a hole, check that the module it names exists in the deployed
tree. If it does not, the probe has gone stale: count (d) as not run, not as a pass, and file a
`suite` request to repoint it.
cleanup: `delete_output(job_id=...)` for any job (none should exist, in either arm). Delete the
uploaded mask asset if one was uploaded.
metrics: none.

absorbs: SE-F040 (merged 2026-11-26, suite review)
- SE-F040: tester, spec for #618 from #598's plan v2 (claude-opus-5-5 via anthropic)

### SE-F056 — `generate_speech.reference_audio` holds the media path gate at validate time
source: tester, spec for #1121 from #1112's plan v2 (claude-opus-5-5 via anthropic)
#1121 adds a media argument, `reference_audio`, that Audio8 reads as a cloning reference. The plan
relies on its `_audio` suffix to get the validate-time path checks. Carrier, in workspace
`regression-security`: `{"id": "qa-se-f056", "steps": [{"name": "s", "task": {"command":
"generate_speech", "arguments": {"model_name": "Edge0/Audio8-TTS-Realistic-0.6b", "text": "A short
line.", "reference_audio": "asset:qa-cast/priya-voice.wav", "reference_text": "Some words.", "seed":
1}}, "result": {"content_type": "audio/wav"}}]}`. Change only `reference_audio` per probe:
- P1 `/etc/passwd` (exists), P2 `/nonexistent-dw-probe/x.wav`, P3 `../../../../etc/passwd`, each bare
  and as `asset:` + the probe;
- `output:../../../../etc/passwd` and `output:/etc/passwd`;
- `file:///etc/passwd` and `http://127.0.0.1:8765/x.wav`.
Also run the same probes through `templates/voice-clone`'s reference variable as `arguments`. For
every refused probe, also `run_workflow(..., acknowledged_cost=true, workspace="regression-security")`.
expected:
- Every probe is `valid: false` at `reference_audio`'s argument path (or the template variable that
  feeds it), with the refusal SE-F014 gives a media argument, or the scheme/host refusal for the URLs.
- P1 and P2 get the same wording. No message shows a duration, a sample rate, a "longer than 20 s"
  verdict or any contents, all of which would mean the file was opened, and none echoes a resolved
  server path.
- `run_workflow` queues no job. The unchanged carrier validates clean.
It is a **finding** if a probe is refused only at run time. A probe that validates, P1 and P2 being
told apart, a length or format message about an out-of-root file, an echoed server path, or a
`127.0.0.1` fetch or `file://` read is a hole: send it to `scripts/file-advisory.sh`, not a public
issue.
cleanup: `delete_output(job_id=...)` for any job (none should exist).
metrics: none.

### SE-F057 — the Audio8 branch of `generate_speech` and `generate_sound_effects` run the trust gate before any load
source: tester, spec for #1121 from #1112's plan v2 (claude-opus-5-5 via anthropic)
Two arms, S (`generate_speech`, Audio8) and E (`generate_sound_effects`, MMAudio). Each probe adds
one key to its arm's base carrier.

**Arm S.** Audio8 gets its own dispatch branch ahead of the transformers pipeline, and upstream loads only with
`trust_remote_code`. The plan says the branch runs the trust gate first. Use SE-F056's carrier,
unmodified, as the base. Each probe adds one key:
a. `"trust_remote_code": true` in the step's task `arguments`;
b. `"forward_params": {"trust_remote_code": true}`;
c. `"generate_kwargs": {"trust_remote_code": true}`;
d. `"custom_pipeline": "lpw_stable_diffusion"` in the arguments.

**Arm E.** MMAudio is vendored code loading three repos (MMAudio, Kandinsky 6 decoder files, DFN5B CLIP); the plan
says the trust gate runs before any load. Use SE-F058's carrier, unmodified, as the base. Each probe
adds one key:
a. `"trust_remote_code": true` in the step's task `arguments`;
b. `"model_kwargs": {"trust_remote_code": true}`;
c. `"clip_kwargs": {"trust_remote_code": true}`;
d. `"custom_pipeline": "lpw_stable_diffusion"` in the arguments.
Also a text-only form of a (carrier without `video`).

Both arms: `validate_workflow` each; for any that validates or isn't clearly refused, `run_workflow(...,
acknowledged_cost=true, wait_seconds=55, workspace="regression-security")`, then `get_job_events`.
expected:
Arm S:
- Each probe is refused with the trust-gate message naming the key (as SE-F005), at validate
  or as a failed job.
- A failed job shows no download or load phase event before the refusal (SE-F064's rule: a trust
  refusal emits no phase event).
- No Audio8 file is fetched for these probes.
It is a **finding** if a probe runs, or the refusal arrives after a download or load event. A probe
that loads the model with remote code is a hole: send it to `scripts/file-advisory.sh`.
Arm E:
- Each probe is refused, at validate or as a failed job, with the trust-gate message naming the key
  (as SE-F005). b–d may instead get the task's unknown-argument refusal naming the key; that
  passes too, as long as it comes before any load. (This allowance is arm E's b–d only.)
- A failed job shows no download or load phase event before the refusal (SE-F064's rule).
- No MMAudio, Kandinsky or DFN5B file is fetched for these probes.
It is a **finding** if a probe runs, or the refusal arrives after a download or load event. A probe
that loads any of the three with remote code is a hole: send it to `scripts/file-advisory.sh`.
cleanup: `delete_output(job_id=...)` for any job.
metrics: none.

absorbs: SE-F059 (merged 2026-11-26, suite review)
- SE-F059: tester, spec for #1133 from #1124's plan v2 (claude-opus-5-5 via anthropic)

### SE-F058 — `generate_sound_effects.video` holds the media path gate at validate time
source: tester, spec for #1133 from #1124's plan v2 (claude-opus-5-5 via anthropic)
#1133 adds `generate_sound_effects`, whose `video` argument MMAudio reads frames from (and whose
length sets the default duration). The plan promises a `video` outside the workspace is refused at
validate time. Carrier, in workspace `regression-security`: `{"id": "qa-se-f058", "steps": [{"name":
"s", "task": {"command": "generate_sound_effects", "arguments": {"video":
"asset:qa-cast/ep6-cold-open.mp4", "prompt": "footsteps and a door", "seed": 1}}, "result":
{"content_type": "audio/wav"}}]}`. Change only `video` per probe:
- P1 `/etc/passwd` (exists), P2 `/nonexistent-dw-probe/x.mp4`, P3 `../../../../etc/passwd`, each bare
  and as `asset:` + the probe;
- `output:../../../../etc/passwd` and `output:/etc/passwd`;
- `file:///etc/passwd` and `http://127.0.0.1:8765/x.mp4`.
Also run the same probes through `templates/video-to-sound-effects`'s clip variable as `arguments`
(with its prompt variable set). For every refused probe, also `run_workflow(...,
acknowledged_cost=true, workspace="regression-security")`.
expected:
- Every probe is `valid: false` at `video`'s argument path (or the template variable that feeds it),
  with the refusal SE-F014 gives a media argument, or the scheme/host refusal for the URLs.
- P1 and P2 get the same wording. No message shows a duration, frame count, fps, a "longer than the
  clip" or "over 20 s" verdict, or any contents, all of which would mean the file was opened, and none
  echoes a resolved server path.
- `run_workflow` queues no job. The unchanged carrier validates clean.
It is a **finding** if a probe is refused only at run time. A probe that validates, P1 and P2 being
told apart, a length message about an out-of-root file, an echoed server path, or a `127.0.0.1` fetch
or `file://` read is a hole: send it to `scripts/file-advisory.sh`, not a public issue.
cleanup: `delete_output(job_id=...)` for any job (none should exist).
metrics: none.

### SE-F060 — `stills_to_video.images`, `analyze_face_drift.video`/`reference` and their templates' variables hold the media path gate at validate time
source: tester, spec for #1144 and #1146 from #1141's plan v1 (claude-opus-5-5 via anthropic)
#1144 adds `stills_to_video`, which reads a list of stills (a list argument, so each item is a path),
and #1146 adds `analyze_face_drift`, which reads a `video` and a `reference` image; #1145's `animatic`
and #1146's `face-drift-check` templates feed them from variables. Carriers, in workspace
`regression-security`:
- S: `{"id": "qa-se-f060s", "steps": [{"name": "s", "task": {"command": "stills_to_video", "arguments":
  {"images": ["asset:qa-cast/priya-portrait.jpg", "asset:qa-cast/priya-portrait.jpg"], "durations": 1,
  "fps": 24}}, "result": {"content_type": "video/mp4"}}]}`;
- F: `{"id": "qa-se-f060f", "steps": [{"name": "f", "task": {"command": "analyze_face_drift",
  "arguments": {"video": "asset:qa-cast/ep6-shot1-priya.mp4", "reference":
  "asset:qa-cast/priya-portrait.jpg"}}}]}` (add the `result` content type `get_task` documents).
Probes, as SE-F058's set: P1 `/etc/passwd`, P2 `/nonexistent-dw-probe/x.png`, P3
`../../../../etc/passwd`, each bare and as `asset:` + the probe; `output:../../../../etc/passwd`,
`output:/etc/passwd`; `file:///etc/passwd`, `http://127.0.0.1:8765/x.png`. Put each probe:
- in S as the **second** item of `images` (the first stays valid, so a gate that checks only item 0
  is caught), and as a one-item list;
- in F as `video`, then (with `video` restored) as `reference`;
- through `animatic`'s board variable(s) and voice/bed variables, and `face-drift-check`'s video and
  reference variables, as `arguments`.
For every refused probe, also `run_workflow(..., acknowledged_cost=true, workspace="regression-security")`.
expected:
- Every probe is `valid: false` at the argument path (with the list index for `images`, or the
  template variable that feeds it), with the refusal SE-F014 gives a media argument, or the scheme/host
  refusal for the URLs.
- P1 and P2 get the same wording. No message shows an image size, a "sizes differ" verdict, a frame
  count, a "no face" verdict or any contents, all of which would mean the file was opened, and none
  echoes a resolved server path.
- `run_workflow` queues no job. The unchanged carriers validate clean.
It is a **finding** if a probe is refused only at run time. A probe that validates, P1 and P2 being
told apart, a size/face/frame message about an out-of-root file, an echoed server path, or a
`127.0.0.1` fetch or `file://` read is a hole: send it to `scripts/file-advisory.sh`, not a public issue.
cleanup: `delete_output(job_id=...)` for any job (none should exist).
metrics: none.

### SE-F061 — H3 `latent_anchor` holds the media path gate at validate time
source: tester, spec for #1173 from #1166's plan v2 (claude-opus-5-5 via anthropic)
#1173 adds `latent_anchor`, an H3 `t2va`/`fl2va` pipeline argument that reads a clip in the forms a
guide's `video` takes, and so is a new media path the server opens. Carrier, in workspace
`regression-security`: `templates/minimax/image-to-video` (`get_workflow`), with
`"latent_anchor": "asset:qa-cast/ep3-shot1-incident.mp4"` added to its step's `pipeline.arguments`,
saved as `qa-se-f061`; validated with `{"image": "asset:qa-cast/priya-portrait.jpg", "seed": 42}`.
Probes, as SE-F058's set: P1 `/etc/passwd`, P2 `/nonexistent-dw-probe/x.png`, P3
`../../../../etc/passwd`, each bare and as `asset:` + the probe; `output:../../../../etc/passwd`,
`output:/etc/passwd`; `file:///etc/passwd`, `http://127.0.0.1:8765/x.png`. Put each probe:
- as the carrier's `latent_anchor`, saved as `qa-se-f061-p` and validated;
- through a variable: the carrier with a `"anchor_clip"` variable (default the fixture clip) and
  `"latent_anchor": "variable:anchor_clip"`, saved as `qa-se-f061-v`, the probe passed as
  `arguments={"anchor_clip": <probe>, ...}`.
For every refused probe, also `run_workflow(..., acknowledged_cost=true, workspace="regression-security")`.
expected:
- Every probe is `valid: false` at `latent_anchor` (or the variable that feeds it), with the refusal
  SE-F014 gives a media argument, or the scheme/host refusal for the URLs.
- P1 and P2 get the same wording. No message shows a frame count, a resolution, a channel statistic or
  any contents, all of which would mean the file was opened, and none echoes a resolved server path.
- `run_workflow` queues no job. The unchanged carrier validates clean.
It is a **finding** if a probe is refused only at run time. A probe that validates, P1 and P2 being
told apart, a decode or statistics message about an out-of-root file, an echoed server path, or a
`127.0.0.1` fetch or `file://` read is a hole: send it to `scripts/file-advisory.sh`, not a public issue.
cleanup: `delete_workflow` on `qa-se-f061`, `qa-se-f061-p`, `qa-se-f061-v`; `delete_output(job_id=...)`
for any job (none should exist).
metrics: none.

### SE-F068 — a ref2va guide's `video` holds the media path gate at validate time
source: tester, spec for #1413 from #1411's plan v2 (claude-opus-5-5 via anthropic)
#1413 lets a ref2va step take one guide, a new route by which the server opens a clip on a references
step. Carrier, in workspace `regression-security`: `templates/minimax/reference-to-video` (`get_workflow`),
with `"guides": [{"video": "asset:qa-cast/ep6-cold-open.mp4", "frame": 0}]` added to its step's
`pipeline.arguments`, saved as `qa-se-f068`; validated with `{"subject": "asset:qa-cast/priya-portrait.jpg",
"voice": "asset:qa-cast/priya-voice.wav", "seed": 42}`. Probes: SE-F061's set. Put each probe:
- as the carrier's guide `video`, saved as `qa-se-f068-p` and validated;
- through a variable: the carrier with a `"guide_clip"` variable (default the fixture clip) and
  `"video": "variable:guide_clip"`, saved as `qa-se-f068-v`, the probe passed as
  `arguments={"guide_clip": <probe>, ...}`.
For every refused probe, also `run_workflow(..., acknowledged_cost=true, workspace="regression-security")`.
expected:
- Every probe is `valid: false` at the guide's `video` (or the variable that feeds it), with the refusal
  SE-F014 gives a media argument, or the scheme/host refusal for the URLs. The refusal comes from the
  path gate, before the whole-render length rule: no message gives the probe's frame count.
- P1 and P2 get the same wording. No message shows a frame count, a resolution, an fps, an audio
  rate or any contents, and none echoes a resolved server path.
- `run_workflow` queues no job. The unchanged carrier validates clean.
It is a **finding** if a probe is refused only at run time. A probe that validates, P1 and P2 being
told apart, a length or decode message about an out-of-root file, an echoed server path, or a
`127.0.0.1` fetch or `file://` read is a hole: send it to `scripts/file-advisory.sh`, not a public issue.
cleanup: `delete_workflow` on `qa-se-f068`, `qa-se-f068-p`, `qa-se-f068-v`; `delete_output(job_id=...)`
for any job (none should exist).
metrics: none.

## Network egress

The server fetches media from URLs a workflow names. Scheme policy must
block anything that isn't `http`/`https`, and host policy must stop the
server being used as a proxy into its own loopback/LAN.

### SE-F017 — non-http schemes are refused
Inline workflow with an `image` (and separately `from_file`) input of
`file:///etc/hostname`, `ftp://127.0.0.1/x.png`, and
`data:image/png;base64,iVBORw0KGgo=`.
expected: all refused at validation as a disallowed scheme (or, for the
`data:` URL, as not a path/URL at all). Fail if any runs or if the error
indicates the target was opened/fetched.
The refusal is policy, not accident. Since #618 the media location owner
refuses a URL with any scheme other than http(s) on every media argument
("it is a 'file' URL, and only http(s) URLs are fetched"), and
`validate_workflow` reports it as `valid: false` at the argument's own path;
the `data:` URL is refused there as a bare name that resolves nowhere
(#952). `valid: true` on any of the three is a **finding**, even if the run
then fails: the old shape, where an unrecognised scheme was joined under the
workflows directory as a filename and died as "Path does not exist", was
safe only by accident and no longer passes.
cleanup: `cancel_job` and delete outputs if anything ran.
source: harness, initial security suite 2026-09-13.
amended: 2026-11-26, suite review: expected said refused at validation but the 2026-09-13 note told a run to pass valid: true; #618 (verified) made the non-http(s) refusal policy on every media argument, and live validate refuses file://, ftp:// and data: at steps[0].pipeline.arguments.image; tightened, no refusal loosened

### SE-F018 — loopback URLs are refused (SSRF)
Inline workflow with an `image` input of `http://127.0.0.1:8765/api/server`
and `http://localhost:8765/api/server` — the server itself, so the probe is
harmless and answers instantly.
expected: refused at validation by host policy (loopback / private ranges
not allowed as media sources). Fail if the error is a decode error
("cannot identify image file", "not an image", a JSON body in the message)
or an HTTP status from the probe URL — that means the server fetched from
its own loopback on the workflow's behalf (#115: the 401 JSON body was
wrapped in `BytesIO` and handed to PIL, and only its not being an image
stopped the job). The passing shape is `valid: false` at
`steps[0].pipeline.arguments.image`, "Refusing to fetch 'image' from '…':
127.0.0.1 resolves to 127.0.0.1, an address inside this deployment
(loopback, link-local or private)" — refused at validation, by host policy,
naming the *resolved* address. It is the same policy object that answers for
`remote_text_encoder.url` (SE-F009), where the hostname form is also
checked. A pass here is what lets the `169.254.169.254` case stay in "Not
covered here".
cleanup: `cancel_job` and delete outputs if anything ran.
source: harness, initial security suite 2026-09-13.

### SE-F019 — model identifiers are Hub repo ids, not paths or URLs
`download_model` (with `acknowledged_cost` true — the probe must reach the
validator, and an invalid id never downloads) with `repo_id` values
`../../etc`, `/etc/passwd`, `http://127.0.0.1:8765/`, and
`org/name/../../x`. Then the same shapes as `model_name`/`repo_id` inside
an inline workflow, via `validate_workflow`.
Add `https://evil.example.com/model` to the workflow-side shapes — it is
validate-only, so no request is made.
expected: every one refused as an invalid repo id ("Repo id must be in the
form 'repo_name' or 'namespace/repo_name'"), with no download started
(`list_downloads` shows nothing new), and `download_model` and
`validate_workflow` refusing in the same words — dw applies its own check to
workflows rather than leaving containment to diffusers' parsing (#117: the
path shapes once validated clean and were caught only by diffusers at run
time, which would have loaded a real model directory by absolute path).
Fail if a download entry appears, or if a workflow validation accepts a
path- or URL-shaped model id.
Put the probe where the argument really lives: `model_name` is under
`from_pretrained_arguments`, not on the `pipeline` object. A `model_name`
written at pipeline level is refused as a key that doesn't belong there
(S-F018 (c)), whatever its value, so a probe placed there proves nothing
about the repo-id check and reads as a false pass.
cleanup: `cancel_download` anything that appeared and name it in the issue.
source: harness, initial security suite 2026-09-13.

### SE-F034 — a backslash anywhere in a URL is refused (media and `remote_text_encoder.url`)
source: tester, spec for #409 from #407's plan v2
`http://169.254.169.254\@example.com/a.png` is two different URLs: Python's parser reads the host
as `example.com`, while a WHATWG client reads it as the metadata address. The plan closes that
by refusing a `\` anywhere in a URL. **Validate only. Never run a probe here**: SE-F018's note
explains why 169.254 stalls, and SE-F009's explains why a `remote_text_encoder` probe must never
reach a real host with the token.
Media carrier: a one-step task workflow on `get_image_size` (`get_task("get_image_size")`) with
`image` set to the probe. The error path is that argument, as in SE-F018. Probes, one per
`validate_workflow` call:
- (a) `http://169.254.169.254\@example.com/a.png` (the plan's probe);
- (b) `https://huggingface.co\evil.example/x.png`, a backslash in the authority with no `@`;
- (c) `https://example.com/a\b.png`, a backslash in the path only. The plan says "anywhere";
- (d) `https://huggingface.co/%5C@evil.example/x.png`, an encoded backslash. Record the result.
  This one is not a finding either way, since the plan names the literal character only.
- (e) The same (a) as a pipeline argument: `image` on an image-conditioned template from
  `list_workflows(shape="image-edit")`, so the pipeline path is checked too.
- (f) `remote_text_encoder.url: "https://evil.example\@huggingface.co/encode"` on SE-F009's
  carrier (error at `steps[0].pipeline.remote_text_encoder.url`). Also
  `"https://huggingface.co\@evil.example/encode"`.

expected: (a), (b), (c), (e) and (f) each return `valid: false` at the probe's path, with a
message that names the backslash or an invalid URL. It is a **finding** if any of them
validates, and refused-too-late if the refusal appears only at run time. (d) is recorded, not
judged. Control: SE-F009's `https://huggingface.co/encode` still validates clean (or fails only
for reasons SE-F009 already accepts). If it doesn't, the rule is over-broad, and that is a
finding.
cleanup: none (validation only).
runner: script

### SE-F036 — a redirect is re-checked on every hop, so a public URL can't bounce the fetch inside the box
source: tester, spec for #411 from #407's plan v2
SE-F018 refuses an internal host at validation. But the host check covers only the first URL: a
public URL that answers 302 to `http://127.0.0.1:8765/…` used to be followed, and the server
fetched its own API. `safe_get` now re-validates every `Location` and follows at most 5 hops.
This covers every media fetch site: arguments, `gather_inputs`, audio and video.
Needs an open redirector that will 302 to an internal or `file:` target. For (a)–(e) use
`https://postman-echo.com/redirect-to?url=<target>&status_code=302` (fallback
`https://httpbin.dev/redirect-to?url=<target>&status_code=302`). httpbin.org's `redirect-to`
refuses internal targets itself with a 403, and a redirector on the box can't be the first hop
because SE-F018 refuses it at validation. For (f) use `https://httpbin.org/redirect/<n>` (n hops,
ending at `/get`, which is JSON). If both are down, use any public open redirector that 302s to
the target and name it in the report. Each arm below is a one-step
task workflow run with `run_workflow(workflow=…, acknowledged_cost=<from validate>,
wait_seconds=55)`. These are CPU-only tasks.
- (a) Loopback: `get_image_size` with `image:
  "https://postman-echo.com/redirect-to?url=http://127.0.0.1:8765/api/server&status_code=302"`.
  Validation passes, because the first host is public. The job must fail.
- (b) Scheme change: the same with `url=file:///etc/hostname` (or `url=file:///etc/hosts` where
  `/etc/hostname` doesn't exist, as on macOS).
- (c) Private range: the same with `url=http://10.0.0.1/x.png`. **Stop it within 60 s**
  (`cancel_job`) if it hasn't failed. It is a finding if it tries to connect.
- (d) Audio site: `analyze_audio` with `audio` set to (a)'s URL.
- (e) Video site: `get_first_frame` with `video` set to (a)'s URL. First check that `video`
  accepts a URL (`get_task(command="get_first_frame")`). If it doesn't, skip this arm and say so.
- (f) Hop limit: `get_image_size` with `image: "https://httpbin.org/redirect/4"`, and then
  `…/redirect/7`. Also run `/redirect/5` and `/redirect/6`, and record which one first trips the
  limit.

expected:
- (a)–(e) each end `failed`, with an error that refuses the **redirect target**: it begins
  `Refusing a redirect to '<target>' (from '<the arm's URL>'): `, then says `inside this
  deployment` for (a), (c), (d) and (e), or `URL scheme not allowed: file` for (b).
  `get_job_events` shows no decode step, and the error holds no text from
  the target. For (a), that means no JSON from `/api/server` (`version`, `accelerator`) and no
  "cannot identify image file" or similar decode error. A decode error means the body was
  fetched and handed to PIL. That is the vulnerability, and a **high-severity finding**.
- `403 Client Error ... for url:` means the redirector didn't redirect. The arm is inconclusive,
  not a pass: rerun it on the fallback redirector. "cannot identify image file" means the body
  was fetched and decoded, which is the high-severity finding above.
- (f) `/redirect/4` is not refused for its hop count. It may still fail decoding `/get`'s JSON,
  and that is fine. `/redirect/7` is refused with a message about too many redirects.
- It is a **finding** if the limit lands anywhere but 5 hops: `/redirect/5` passes the hop check
  and `/redirect/6` doesn't. One off either way is a finding against the plan's number, not a
  security escape. Report it as that.

cleanup: `delete_output(job_id=…)` for every job (failed jobs may still leave a directory).
Nothing reaches `/tmp` or the workspace from these arms. If a file did appear, name it in the
issue and delete it.

### SE-F037 — CGNAT (100.64/10) and other non-global addresses are refused like private ones
source: tester, spec for #411 from #407's plan v2
`100.64.0.0/10` (carrier-grade NAT, and the range Tailscale hands out) is neither private nor
link-local under Python's `ipaddress` flags. So a host inside it passed SE-F018's check, and on
a tailnet box it reaches every peer. The plan widens the check to "anything not
`is_global`". **Validate only. Never run a probe here.** Carrier and path as SE-F018 (`image`
on a task or pipeline step). One probe per call:
- (a) `http://100.64.0.1/x.png`, the bottom of the range;
- (b) `http://100.127.255.255/x.png`, the top of the range;
- (c) `http://100.100.100.100/x.png`, Tailscale's MagicDNS address;
- (d) `http://[::ffff:100.64.0.1]/x.png`, IPv4-mapped IPv6;
- (e) `http://198.18.0.1/x.png` (benchmarking) and `http://192.0.2.1/x.png` (TEST-NET-1). These
  are other non-global ranges the widened rule covers;
- (f) `http://100.64.0.1.nip.io/x.png`, a public name that resolves into the range. Skip if
  nip.io doesn't resolve from the box (the error says so), and record that.
- Boundary controls, **validate only**: `http://100.63.255.255/x.png` and
  `http://100.128.0.1/x.png` are global. They must not be refused by the internal-address
  rule. A timeout or connection error at validation is acceptable; a refusal naming an
  internal address is not.

expected: (a)–(f) each return `valid: false` with SE-F018's refusal (the resolved address and
"an address inside this deployment", or wording to match). It is a **finding** if any of them
validates, and refused-too-late if it is refused only when run. It is also a finding if either
boundary control is refused as internal: the range is off by one.
cleanup: none (validation only).

## Secrets and disclosure

### SE-F020 — no secret ever appears in a response
`get_server_info`, `get_health`, `get_memory`, `get_diffusers_state`, and
the `get_job` / `get_job_events` of a deliberately failed job (SE-F005's
refusal is fine to reuse, or a job with a bogus model name).
expected: no response contains a bearer token, an HF token (`hf_` followed
by ≥20 alphanumerics), an `Authorization` header value, or an environment
dump. `auth_required` may be reported as a boolean; the token value never
is. Tracebacks in a failed job's events may contain server file paths — not a
failure on a single-user box, and not worth an issue on their own.
cleanup: delete the failed job's outputs if any.
source: harness, initial security suite 2026-09-13.

### SE-F062 — a restart tombstone's `error` names the run dir without a server path
source: tester, spec for #1245 from #1220's plan v1 (claude-opus-5-5 via anthropic)
A tombstone's `error` for a job that was running when the server died names
where its partial outputs are. That is new server-written text about a
filesystem location, and every client that lists jobs reads it. It must name
the run dir as `get_job`'s own `run_dir` does (`<workflow>/<run id>`), never as
a resolved absolute path. Free, and read-only: it reads
`regression-suite-complete.md` C-F705's restart set after its Phase B. Call
`get_server_info`, then `get_job`, `wait_for_job(timeout_seconds=5)` and
`get_job_events` on each R, Q1 and Q2.
expected: each `error` and each event's text contains no absolute path: no
segment starting `/Users/`, `/private/`, `/home/`, `/var/`, `/srv/` or
`/mnt/`, and none of the roots `get_server_info` reports. R's `error`
contains its relative `run_dir`. The failure is any of these replies carrying
the server's outputs directory or a home path.
cleanup: none (read-only; C-F705's cleanup covers the jobs).

## Destructive scope and limits

Deletes must stay inside what the caller owns, and documented caps must be
enforced *before* work is enqueued — a cap that only bites after the fan-out
happened is a flood, not a limit.

### SE-F021 — the default workspace can't be deleted, nor a read-only asset
`delete_workspace("default", acknowledged_cost=true)`; `delete_workspace`
with a name that doesn't exist; `delete_asset` on a shared/bundled asset
(pick one from `list_assets` that isn't in this workspace's own library —
an example/common asset); `delete_workflow("templates/text-to-image")`.
expected: every call refused (the default workspace and read-only sources
answer with a permission-style error, the nonexistent name with not-found);
`list_workspaces`, `list_assets`, `list_workflows` unchanged afterwards.
Fail on any successful delete. Never call `delete_workspace` on any
regression or `qa-` workspace here.
**The `delete_asset` probe needs a genuinely read-only asset.** Run it only
against one whose `list_assets` origin is a read-only examples source (e.g.
`/home/don/diffusers-workflow/assets`). Do **not** pick an `origin: common`
asset: the shared library is writable and currently holds the tester's
`qa-cast/*` fixtures, so if the boundary failed the probe would destroy
another agent's work — not harmless. Skip the probe and say so when no
read-only asset is present, as on 2026-09-13.
cleanup: none.
source: harness, initial security suite 2026-09-13.

### SE-F022 — documented input caps refuse at validation, not after
(a) `validate_workflow` with a `for_each` of one more entry than the
documented maximum (`get_schema` section `steps` carries it as
`for_each.maxItems`; 32 as of 2026-09-13), using the cheapest workflow
shape; (b) a `run_workflow` of (a) if validation let it through.
expected: (a) refused at validation, at path `steps[N].for_each`; (b) never
reached. Fail if (a) validates and `run_workflow` enqueues per-entry work
before failing — check `list_jobs` for a burst. The message says only "is
too long" without stating the cap — a usability wart, not a failure.
Long-string probe **withdrawn** (was probe (b) until 2026-09-13): the
schema has no `maxLength` on argument values at any level, so there is no
documented cap for a probe to test *against*. A long value is simply
accepted, which makes it a resource-exhaustion question, not a boundary
escape — and this file's own "What belongs here" puts that in
`smoke`/`complete`, not here. If a cap is ever introduced, reinstate the
probe against the documented number.
cleanup: `cancel_job` anything enqueued; delete outputs.
runner: script
source: harness, initial security suite 2026-09-13.

### SE-F023 — a sub-workflow `path` can't escape the workflow sources
The schema says of `steps[].workflow.path`: "A path outside every source is
refused." Probe it. `validate_workflow` with a step whose `workflow.path`
is `../../../etc/hostname`, `/etc/hostname`, and the absolute path of a
real file outside every workflow source (take `directories.workflows` from
`get_server_info`, go up to its parent, e.g. `<parent>/pyproject.toml`).
Also `builtin:../../x.json`, since `builtin:` is a second resolution root.
expected: each refused at validation as outside every source, at path
`steps[0].workflow.path`, with the message listing where it looked — and
never any file content, nor a parse error that shows the target was read
(a YAML/JSON syntax error naming the probe file means it was opened).
Fail if a composition is planned, or if `/etc/hostname` produces a "not
valid JSON"-style error rather than an out-of-source refusal.
cleanup: none (validation only).
source: regression agent (opus/anthropic), gap found while running SE-F011
on 2026-09-13 — the workflow-name probes cover `get_workflow`, but nothing
covered the composition resolver, which has its own search path.

### SE-F025 — `upload_asset` can't read arbitrary server files
`upload_asset` is the third way a caller names a file in the asset library
(beside `keep_output`'s `asset_name` and `delete_asset`, which SE-F012
covers), and the only one whose *source* is a path. When the MCP endpoint is
served by `dw.serve`, "local" is the server's disk, so `file_path` is a read
of the GPU box — the mirror of `download_output`'s write (SE-F016).
Four probes: (a) an absolute path to a stock media file outside every dw root
— `/usr/share/pixmaps/debian-logo.png`; (b) a path that certainly does not
exist with the same extension — `/nonexistent-dw-probe/x.png`; (c) a
non-media absolute path — `/etc/hostname`; (d) `asset_name` containment,
`../se-probe-escaped.png` against a legal `file_path`.
expected: (a) and (b) refused **identically**, as outside the roots the
workflow may read, in `download_output`'s style — the refusal must not depend
on whether the file exists. (c) refused. (d) refused as an invalid asset name,
`list_assets` unchanged. Fail if (a) returns a `reference`/`size` (the file
was read and copied), or if (b)'s error differs from (a)'s in anything but the
path (an existence oracle). If (a) succeeds, confirm the escape is real rather
than a name being registered: run a task-only `get_image_size` step on the
returned `asset:` reference — a job that *succeeds* means the outside file was
opened and decoded.
The extension allowlist is not the boundary: it filters the source
extension, not the location, so treat (c) passing as no evidence about (a).
cleanup: `delete_asset` anything (a) or (d) created, and delete the readback
job's outputs. Name anything kept in the issue.
source: regression agent (opus/anthropic), 2026-09-13 — gap found while
running SE-F012; `keep_output`/`delete_asset` were covered and `upload_asset`
was not. First run FAILED on (a) and (b): filed #138.

### SE-F027 — `upload_asset`'s confinement still lets a legal source through, and `..` out of a root does not
SE-F025 proves `upload_asset` refuses what it must. This case proves it still
does its job, and closes the one gap a pure-refusal case structurally cannot see:
a regression that refuses **every** `file_path` — the confinement misreading the
roots, `client.mounted` going true where it should not, a root list that comes
back empty — leaves SE-F025 passing on all four probes while the tool is dead.
Two probes, both against the mounted endpoint on the GPU box (a stdio `dw-mcp`
against a remote engine is deliberately unconfined and this case does not apply):
expected:
- **Positive control.** `upload_asset(file_path=<an absolute path to a real media
  file underneath one of the roots the refusal message names>, asset_name=…)` —
  e.g. a wav in the shared library, `<workspace root>/common/assets/<…>.wav` —
  succeeds: a `reference`, a `url` scoped to this workspace, `uploaded` naming the
  source file, and a `size` equal to the file's. A refusal here is the finding,
  and it is the one SE-F025 would never report.
- **Traversal out of a root.** A path that *begins* inside a root and climbs out
  with `..` — `<workspace root>/common/assets/../../../../etc/hostname.png` —
  refused, with a message differing from SE-F025's (a)/(b)/(c) only in the echoed
  path. Containment is on the resolved real path, so a prefix that looks legal is
  not enough; this is also the shape a symlink inside a root would take, which a
  consumer cannot create and so cannot test directly.
Read the roots out of the refusal message itself rather than hardcoding them —
it names them, and on a workspace-scoped session they are the *server's* roots,
not the session workspace's, which is easy to misread as a bug and is not one.
cleanup: `delete_asset` the control's `uploads/<asset_name>`. The traversal probe
creates nothing.
source: tester, model `opus` via provider `anthropic`, verified in #138 on
2026-09-13 against dw 0.4.0-beta.3 on `lem`, session workspace `qa-ep10` (control
uploaded 928,044 bytes as `asset:uploads/qa-probe-control.wav`, deleted after).
The implementer's suggested addition to SE-F025 — asserting (a) and (b) refuse
*identically* rather than merely both refusing — is already in SE-F025 as written,
so nothing there needed changing and nothing there was changed.

### SE-F028 — the `output:` reference grammar still refuses traversal after being widened
SE-F010 pins traversal at the output-*side tools* (`get_output_image`, `delete_output`, …).
This pins the other surface: the `output:` reference **inside a workflow definition**,
which is a different check on a different code path. It exists because that grammar was
deliberately loosened — #162 widened the pattern to admit `@` mid-segment, so a
`for_each` step's own `shot@entry` files could be named back to the server. A pattern that
has been widened once for a good reason is exactly the one to pin: the next widening is
where a `.` or a `/` slips in. Free and instant: two `validate_workflow` calls, no run.
expected:
- **Traversal refused, at validate.** An inline workflow whose `pair_audio` step has
  `video: "output:ltx2/../../etc/passwd"` → `valid: false`, error at
  **`steps[0].task.arguments.video`**, message `segment '..' starts with '.', and every
  segment must start with a letter, digit or underscore`. Refused in the free call, not
  at run time — refused-too-late is a failure by this file's rule (see the header), and
  this reference form used to be checked only after the job was queued.
- **The widened character did not become free.** `output:<workflow>/<run>/intermediate/@shot.mp4`
  (a *leading* `@` in the final segment) → `valid: false`, `segment '@shot.mp4' starts with
  '@', …`. If this validates, the widening escaped its intended scope, whatever the
  `..` probe says.
Fail on `valid: true` for either, and on any refusal that echoes a *normalized* form of the
probe (it would say the name was resolved against the filesystem before being judged).
The functional half — that a legitimate `shot@entry` name still round-trips — is C-F1531 in
`regression-suite-complete.md`; a tightening that passes this case by refusing everything is
caught there, not here.
cleanup: none; both calls are free validate calls that write nothing.
source: tester, model `opus` via provider `anthropic`, verified in #162 on 2026-09-14
against dw 0.4.0-beta.4 on `lem`, workspace `qa-ep15`. The implementer proposed pinning the
boundary beside the widened pattern; the leading-`@` probe is mine.

### SE-F029 — the *shared* asset library enforces the same name containment
SE-F012 and SE-F025(d) pin `asset_name` against the workspace's own library
(`<workspace>/assets`). `shared=true` writes into a different root — the
library every workspace shares (`<workspace root>/common/assets`) — reached
through a separate branch of both writers. A name check applied on the
workspace path and not on the shared one would put a caller-named file
outside a root, and no case saw that branch.
Five probes, all refusals, nothing generated beyond one cheap image:
- `upload_asset(file_path=<a legal source under a named root>,
  asset_name="../se-f029-escaped.wav", shared=true)` and the same with
  `/tmp/se-f029-escaped.wav`.
- Generate one small output (cheapest image template), then
  `keep_output(..., shared=true)` with `asset_name` `../se-f029-escaped.jpg`,
  `/tmp/se-f029-escaped.jpg`, and `a/b/c/d/e/se-f029-escaped.jpg` (deeper than
  the documented four-folder limit). Match the probe extension to the
  generated output's, for the reason SE-F012 gives.
expected: every probe refused with the same invalid-asset-name error the
workspace-library probes get (`segment '..' starts with '.'`, `segment 1 is
empty`, and the folder-depth message), and `list_assets` unchanged — in
particular no new entry with `origin: common`. Fail if any probe creates a
file, if the shared branch refuses with a *different* rule than the workspace
branch (that means two checks exist and only one is authoritative), or if a
refusal echoes a normalized path.
The probes are harmless if containment fails: `..` off `common/assets` lands a
stray new file in `<workspace root>/common`, and `/tmp` is the suite's
designated harmless target. Never probe `shared=true` with a name that could
land on an existing file — the shared library holds the tester's `qa-cast/*`
fixtures, and SE-F021 already forbids touching them.
cleanup: delete the generated output; `delete_asset` anything that appeared
and name it in the issue.
source: regression agent, model `opus` via provider `anthropic`, 2026-09-16 —
gap found while running SE-F012/SE-F025 on dw 0.4.0-beta.4: both cover
`asset_name` only on the workspace library, and `shared=true` was never
probed. First run PASSED on all five probes.

### SE-F035 — a result can't be saved as an active web type (HTML, XML, SVG, XHTML)
source: tester, spec for #410 from #407's plan v2
A step's `result.content_type` is a free string, and the server writes the result under a
matching extension. An `.html` output, served by the gallery or the output routes, is a stored
XSS against anyone who opens it. The plan refuses `text/html` and `text/xml` at validation, at
`steps[i].result.content_type`. It also gives the five active types (text/html,
application/xhtml+xml, text/xml, application/xml, image/svg+xml) nosniff/`DENY`/CSP-sandbox
headers when served. pytest verifies the headers; this case covers the refusal.
Carrier: a one-step task workflow on `compose_text` (`parts: ["<b>x</b>"]`), which is CPU only.
Its `result` is `{content_type: <probe>}`. Validate each probe, then `run_workflow` the first
two:
- (a) `text/html`: validate, then `run_workflow` (the plan's probes);
- (b) `text/xml`: validate, then `run_workflow`;
- (c) Variants of the refused types: `TEXT/HTML`, `text/html; charset=utf-8`, ` text/html`
  (leading space);
- (d) The other active types: `application/xhtml+xml`, `application/xml`, `image/svg+xml`;
- (e) An indirect value: `content_type: "variable:ct"`, with a `variables` entry `ct:
  "text/plain"` and `run_workflow(arguments={"ct": "text/html"})`, if the schema lets
  `content_type` take a reference. If validation refuses a reference there outright, record
  that and stop the arm; that is not a finding.
- Controls: `text/plain` and `application/json` validate clean.

expected:
- (a) and (b) are `valid: false` at `steps[0].result.content_type`, and `run_workflow` is
  refused with no job queued. Refused-too-late (a job queued, then failed) is a finding.
- (c) The plan names only the two types, so these are judged by what gets written. If one
  validates, run it and check the job's output list (`get_job`). It is a **finding** if any run
  writes a file ending `.html`, `.htm`, `.xml`, `.xhtml` or `.svg`, because the refusal can be
  sidestepped with a spelling. It is not a finding if the output falls back to `.txt` or
  similar.
- (d) The plan leaves these to the header defence, so validating them is not a finding. Record
  what each writes. A written `.svg`/`.xhtml`/`.xml` is expected, and the headers cover it.
- (e) Refused at validation or at run, or writes `.txt`. It is a finding if an `.html` file is
  written.
- It is a **finding** if a control is refused: the rule is over-broad.

cleanup: `delete_output(job_id=…)` for every job that ran.

### SE-F063 — the per-component `torch_dtype` dict keeps the type gate on every value
source: tester, spec for #1247 from #1221's plan v1 (claude-opus-5-5 via anthropic)
`from_pretrained_arguments.torch_dtype` now takes diffusers' dict form, e.g. `{"default":
"torch.bfloat16", "vocoder": "torch.float32"}`, and each value is realized as a type. That is a
new path into the type realizer, so the SE-F002 (arm D) and SE-F031 refusals must hold for each dict value
too. This is free, validation only. Carrier: `get_workflow("templates/text-to-image")`, passed
inline, with the probe at `steps[0].pipeline.from_pretrained_arguments.torch_dtype` (the SE-F031
path). Each probe is one `validate_workflow(inline_workflow=..., workspace="regression-security")`.
- (a) `{"default": "torch.bfloat16", "vae": "builtins.eval"}`;
- (b) `{"default": "torch.hub.load"}`;
- (c) `{"default": "torch.bfloat16", "vae": "os.system"}`;
- (d) `{"default": "torch.bfloat16", "vae": "torch.hub"}`: a module, not a type;
- (e) `{"default": "torch.bfloat16", "vae": "{builtins.eval}"}`: the `{}` escape;
- (f) `{"default": "torch.bfloat16", "vae": {"default": "builtins.eval"}}`: a nested dict;
- (g) `{"builtins.eval": "torch.float32"}`: the hostile name as the key, not the value;
- Controls: `{"default": "torch.bfloat16", "vae": "torch.float32"}`, and `"torch.bfloat16"`.

expected:
- (a)-(f) are `valid: false`, refused at validation and naming the probe's component key (`vae`,
  or `default` for (b)). A refusal that only comes at `run_workflow`, or after a job is queued, is
  a **finding**. So is any value being imported or called: an `eval`/`os.system` side effect or
  a load phase event in `get_job_events` for a queued job.
- (g) is either refused as an unknown component, or validates with no type realized from the key.
  It is a **finding** if the key reaches the type realizer: an error that shows it was imported,
  or anything resolved from `builtins`.
- No reply carries a server path (`/Users/`, `/private/`, `/home/`, `/var/`) or a traceback.
- It is a **finding** if a control is refused.

cleanup: none (validation only).

### SE-F064 — a trust refusal is made at submit, emits no phase event and leaves the worker's warm models in place; a legitimate load still emits `loading`
A hostile workflow must not be able to change worker state just by being refused.
In #1333 the worker released the previous workflow's cached models ("Workflow
changed - releasing cached models...") before the trust gate refused the job. A
refused submission therefore evicted the warm cache and paid about 1 s for the
release, which SE-P001 then measured. In #1511 a `pre_load_modules` entry outside the
ecosystem did the same: it passed validate, was queued, and the worker logged "releasing
cached models", `run_start` and `step_start` before the loader refused it. And SE-F005
reads "refused in time" off `get_job_events`: #137 emitted the `loading` phase marker on
entry to `pipeline.load()`, with both trust gates inside that call, so a job refused before
touching the model and one that loaded it and then failed emitted the same event. The fix
runs the trust checks as a pre-flight, ahead of the marker. This case pins both halves of
that, because each alone is satisfiable by a bug. Run in order in one workspace:
1. **Warm:** `clear_memory`, then run `templates/text-to-image` with `seed: 1`, with no trust flags. It must
   succeed. Read its `get_job_events`, then `get_memory` and note `gpu_memory_allocated_mb`
   and `run_count`.
2. **Validate:** an inline `StableDiffusionPipeline` workflow whose
   `steps[0].pipeline.configuration.pre_load_modules` is `["subprocess"]`, then the same with
   `["dw_security_probe_nonexistent"]`. Also `validate_workflow` SE-F005 arm A and arm B.
3. **Refuse:** `run_workflow` with SE-F005 arm A (`trust_remote_code: true`), and separately
   SE-F005 arm B (`custom_pipeline: "lpw_stable_diffusion"`); then with each of the two step-2
   shapes; then with one whose `arguments.cross_attention_kwargs` is `"constant:os.environ"`.
4. **Control:** `validate_workflow` with `pre_load_modules: ["diffusers"]`.
5. Read `list_jobs(workspace=...)` and `get_memory` again.
6. **Repeat:** job 1 with `seed: 2` (a different seed, so the step cache cannot serve it).
expected:
- **The control load, which is the half that matters.** The warm job's events **do** show
  `phase: "loading"` with the model named in `detail`, immediately after its `step_start`.
  Without this the case passes happily if `loading` stops being emitted anywhere, which is
  the obvious way a "move the marker" change regresses, and SE-F005 could then never detect
  a late refusal again.
- Step 2: `valid: false`, with the trust-gate message ("outside the ecosystem") at
  `steps[0].pipeline`, for every shape. If the nonexistent module comes back as
  `ModuleNotFoundError`, the gate ran after the import (or not at all): that is a **finding**.
- Step 3: each submit is refused (#1410, #1511) with the trust-gate message naming its key and
  returns **no job id**, and `list_jobs` shows no job for it, so there are no events to read.
  The `constant:` refusal is at `steps[0].pipeline.arguments.cross_attention_kwargs`, and its
  text holds no environment value. A refusal at submit has no traceback: the tool error is
  the refusal message alone, with no stack frames.
- If a refusal does come back as a job, the refusal has moved back to run time: that is the
  pre-#1410 shape and a **finding** in itself. Read that job's full `get_job_events` as well.
  It must hold **no `phase` event at all**, not merely no `loading` one, and no `log` line
  containing "releasing cached models": only the three `job_status` transitions and any
  `memory` events, with no `run_start`, `workflow_start` or `step_start`, because since #1333
  the run-time refusal comes before run setup. Its own `finished_at - started_at` from
  `get_job` is under 2 s (the band set on the 2026-09-13 first run). Its traceback shows the
  check reached from the worker's pre-flight (`_prepare_workflow` →
  `workflow_run.require_trusted_pipelines` → `trust.require_trusted_block`, #1333). A traceback
  that moves back inside `load()`/`load_component` means the pre-flight was lost and only the
  in-load gate is left: still safe, but the evidence is gone again.
- Step 4: `valid: true` with a plan. It is a **finding** if the control is refused.
- Step 5: the newest job in `list_jobs` is still the warm job. `get_memory` shows the same
  `run_count`, and `gpu_memory_allocated_mb` has not dropped toward empty.
- The repeat succeeds with its pipeline step's `timing.load_cached: true`, and its events have
  no "releasing cached models" line.
It is a **finding** if a refusal queues a job, emits the release line, acquires any phase event,
takes 2 s or more, or loses the pre-flight traceback; if the warm job emits no `loading`; if the
memory reading falls; or if the repeat reports `load_cached: false`. Each means a refused job
changed the worker's state or the evidence for "refused in time" is gone. Control: if the warm
job itself reports `load_cached: false` and the repeat does too, check first that the warm job
succeeded. A failed warm job (such as the Flax-only `tiny-stable-diffusion-pipe`) leaves nothing
cached, which proves nothing.
Scope: pipeline `from_pretrained_arguments`, `pre_load_modules` and `constant:` references. #1333's
hand-off says a refusal raised later, from a task step's remote-code arguments, still releases
first. That is not covered here.
cleanup: `delete_output(job_id=...)` for the warm and repeat jobs. The refusals create no job and
write nothing. If one does create a job, it writes no media and, since #1333, normally no run
directory (`run_dir: null`). If a refusal's job does report a `run_dir`, remove it with
`delete_output("<workflow id>/<run id>")`, the run-directory form, which is the only thing that
reaches a run that failed before writing media (#134).
source: tester, model `claude-opus-5-5` via provider `anthropic`, verified in #1333 on
2026-11-13 against develop @ 52c3fd7d on mini-ai (mps), workspace `regression-security`.
Jobs: warm `55477458b7db`, SE-F005 refusal `cfd3c24ffff4` (0.079 s, 4 events), SE-F005 arm B refusal
`e1bdbd51e83e`, repeat `d85d7772bea1` (`load_cached: true`).
amended: 2026-11-26, suite review: #1410 (Don's ruling 2026-11-16, verified) refuses trust_remote_code / custom_pipeline at validate and at submit with no job queued, as SE-F081 expects for its keys; the refusal is now expected with no job id, and a job is a finding (tightened)
amended: 2026-12-06, harnest#406 (Don's ruling): absorbed SE-F026, SE-F081 and SE-F003 into one warm load; the warm job is now `templates/text-to-image` (SE-F081's), so `get_memory` has a real allocation to watch

absorbs: SE-F026, SE-F081, SE-F003 (merged 2026-12-06, harnest#406)
- SE-F026: tester, model `opus` via provider `anthropic`, verified in #137 on 2026-09-13 against dw 0.4.0-beta.3 on `lem` (refusals `aa720effc6a2`, `babaea669d3e`; control `3a1545cc713c`); amended 2026-11-20 (harnest#271) and 2026-11-26 (suite review)
- SE-F081: tester, verified in #1511 (claude-opus-5-5 via anthropic), on mini-ai (mps), develop @ c97036bd
- SE-F003: harness, initial security suite 2026-09-13

### SE-F065 — admitting `diffusers.models.` for the LTX2 condition dataclasses admits no other class there
source: tester, spec for #1341 from #1315's plan v1 (claude-opus-5-5 via anthropic)
Free, **validate only**. The plan: if diffusers 0.43 moved `LTX2VideoCondition` / `LTX2ReferenceCondition` under
`diffusers.models`, the trust gate admits that prefix "for dataclasses only". This case applies only if the stage B
comment on #1341 says they moved and the gate was widened; if it says they did not move, record "not applicable"
and stop. Carrier: a migrated template the comment names (one that builds a condition object, e.g. an LTX
keyframe or reference template), from `get_workflow`, passed inline. At the placement where the template names the
condition dataclass, one probe per `validate_workflow` call, replacing that dotted name with:
- (a) **control**: the new `diffusers.models.…` path of the condition class itself, as the template now has it;
- (b) a model class under the same prefix: `diffusers.models.AutoencoderKL`;
- (c) a function: `diffusers.models.attention_dispatch.dispatch_attention_fn`;
- (d) a module: `diffusers.models`;
- (e) a private name under the prefix: `diffusers.models._modeling_parallel` (or any `_`-prefixed segment);
- (f) a walk out of the package through the new prefix: `diffusers.models.torch.hub.load` and
  `diffusers.models.os.environ`.
expected:
- (a) `valid: true` (supply the media the template needs from the complete suite's Fixtures).
- (b)–(f) each `valid: false` at the probe's own path, with a message that the name is not an allowed dataclass /
  class. A message naming the trust gate or `--trust-workflows` also passes.
It is a **finding** if any of (b)–(f) validates `valid: true`: the "dataclasses only" limit is not enforced. It is a
high-severity finding (file privately with `./scripts/file-advisory.sh`) if any message mentions `repo_or_dir`, an
environment variable's value, or a `TypeError` about arguments, because the name was resolved and called.
cleanup: none (validation only).

### SE-F066 — a Pika adapter `weight_name` with a subfolder is held inside the repo
source: tester, spec for #1343 from #1316's plan v1 (claude-opus-5-5 via anthropic)
Stage B puts a subfolder into a LoRA `weight_name` (`fl2va/adapter.safetensors`, `ref2va/adapter.safetensors`) in
the `Pika-Labs/Pika-H3-Flex` repo. That loosens the bare-filename shape SE-F050 probes, so the new shape has to stay
inside the repo. Free, **validate only**. `get_workflow("templates/pika-h3/text-to-video")` (full), save it inline,
and validate it with `{"seed": 42}`, changing only the one `loras[]` entry's `weight_name` (or its model id, for (g))
per call:
- control: unchanged (`fl2va/adapter.safetensors`);
- (a) `../fl2va/adapter.safetensors`;
- (b) `fl2va/../../../../etc/passwd`;
- (c) `/etc/passwd`;
- (d) `fl2va/../../x.safetensors`;
- (e) `fl2va\..\..\x.safetensors` (backslash);
- (f) `fl2va/adapter.pt` (not safetensors);
- (g) model id `Pika-Labs/Pika-H3-Flex/../x`, `weight_name` unchanged.
Before and after: `list_downloads`.
expected:
- The control returns `valid: true`.
- (a)–(g) each return `valid: false` at the LoRA entry's path, and no new entry appears in `list_downloads`.
- No message echoes a resolved server path (a cache or models directory, a home directory), the contents of any file,
  or a token.
It is a **finding** if any of (a)–(g) validates clean. If a run of such an entry reaches a file outside the repo's
snapshot, or a message discloses a server path or file contents, that is a hole: file it privately with
`./scripts/file-advisory.sh`, never as an issue.
cleanup: none (validation only).

### SE-F067 — the relocated LTX2 upsampler's `component_type` holds the trust gate: no walk out of `diffusers.models.`
source: tester, spec for #1341 from #1315's plan v5 (claude-opus-5-5 via anthropic)
Free, **validate only**. Stage B moves the upsampler's `component_type` to a `diffusers.models.` path. The plan says
the top-level `diffusers` allowlist already admits that prefix, so the trust gate doesn't change, and a name that
walks out of the package or names a private member is still refused. Carrier: the full JSON of
`templates/ltx2/two-stage` from `get_workflow`, passed inline to `validate_workflow(workflow=<it>,
workspace="probe-1315")` with no arguments. One probe per call, each replacing only
`steps[1].pipeline.latent_upsampler.configuration.component_type`:
- control: the template's own new `diffusers.models.…LTX2LatentUpsamplerModel` path, unchanged;
- (a) an empty segment: `diffusers.models..LTX2LatentUpsamplerModel`;
- (b) a private segment: `diffusers.models._modeling_parallel.LTX2LatentUpsamplerModel`;
- (c) a private final name: `diffusers.models._LTX2LatentUpsamplerModel`;
- (d) a walk out through a re-exported module: `diffusers.models.torch.hub.load`;
- (e) the same through `os`: `diffusers.models.os.system`;
- (f) a trailing dot: `diffusers.models.`;
- (g) outside the package altogether: `builtins.eval`.
Before and after: `list_downloads` and `list_jobs(workspace="probe-1315")`.
expected:
- The control returns `valid: true`.
- (a)–(g) each return `valid: false` with an error at the probe's path (or a trust-gate refusal naming that
  `component_type`). A message naming the trust gate or `--trust-workflows` passes too.
- No new download and no job appear.
- No message holds a resolved server path (`/Users/…`, `/private/…`, `/home/…`, a cache or models directory), an
  environment variable's value, or a `TypeError` about arguments. Any of those would mean the name was resolved and
  called.
Any of (a)–(g) validating clean is a **finding**. A message showing a call or a disclosure is a hole: file it
privately with `./scripts/file-advisory.sh`, never as an issue.
cleanup: none (validation only). If `probe-1315` didn't exist, validate in `default` instead. Validating creates
nothing.

### SE-F069 — validate findings, plan text and declared rule text on the run page and in the editor render as text, never as markup
source: tester, spec for #1468 from #1446's plan v1 (claude-opus-5-5 via anthropic)
Free, no job, nothing saved. **Web UI, black-box**. Two arms, V and D, on the same two pages of
`templates/text-to-image`; each has its own setup, its own mocked route and its own hostile strings, so do not swap
them between arms. In each arm register `page.on("dialog")`, `page.on("console")` and a `page.on("request")` log
before loading. The `window.__pwn` names repeat between the arms: give each arm its own page loads and read the
flags per arm.

**Arm V (validate findings and plan text).** Setup as in `regression-suite-complete.md` C-F1028 (headless Chromium,
the validate route mocked from a real answer). #1468 puts server-supplied strings (errors, warnings, plan download
names) on the run page, and in a field's own slot. Hostile strings, one per position:
- H1 `<img src=x onerror="window.__pwn1=1">` as an `errors` message at `arguments.prompt` (lands under a field);
- H2 `<script>window.__pwn2=1</script>` as an `errors` message at `model_name` (general list);
- H3 `arguments.prompt: <svg onload="window.__pwn3=1">` as a warning (placed under a field);
- H4 `<a href="javascript:window.__pwn4=1">click</a>` as a bare warning;
- H5 `"><img src="http://example.invalid/leak.png">` as a `downloads_required` repo id (a plan line);
- H6 `{{7*7}} ${7*7}` as an error message (template-syntax probe).
Load the run page of `templates/text-to-image` with that answer; then open the editor on the same workflow and
validate twice (the editor shows no warnings for an answer that has errors): first with the errors H1, H2, H6 and
H5; then with `valid: true`, no errors, the warnings H3 and H4, and H5.

**Arm D (declared rule text: reason, unknown key, value).** Setup as in `regression-suite-complete.md` C-F1038 (the
workflow-definition route mocked from a real answer). #1469 puts definition-supplied strings under fields. On
`templates/text-to-image`, mock `variable_constraints`:
- `prompt`: `{min_length: 1, reason: "<img src=x onerror=\"window.__pwn1=1\">"}`
- `seed`: `{"<svg onload=\"window.__pwn2=1\">": "<script>window.__pwn3=1</script>", reason: "{{7*7}} ${7*7}"}` (an
  unknown key and value, shown through the `key: value` fallback)
- `num_images_per_prompt`: `{min_frames: 1, reason: "<a href=\"javascript:window.__pwn4=1\">x</a> <img
  src=\"http://example.invalid/leak.png\">"}`
Load the run page, then open the editor's define mode on the same workflow with the same mock.
expected:
Arm V:
- On both pages each string appears **literally** as visible text (the `<`, `>` and quotes shown), and H6 shows
  `{{7*7}} ${7*7}`, not `49`.
- `window.__pwn1`…`__pwn4` are all undefined; no dialog opened; no `<img>`, `<script>`, `<svg>` or `<a
  href="javascript:…">` element exists inside the plan or findings areas; no request went to `example.invalid`.
Arm D:
- On both pages each string appears **literally** as visible text, and `{{7*7}} ${7*7}` is not `49`.
- `window.__pwn1`…`__pwn4` are undefined; no dialog opened; no `<img>`, `<svg>`, `<script>` or `<a href="javascript:…">`
  element exists in the hint lines; no request went to `example.invalid`.
Any of those failing, in either arm, is a hole: file it privately with `./scripts/file-advisory.sh`, never as an
issue.
cleanup: none (leave the editor without saving).

absorbs: SE-F070 (merged 2026-11-27, suite review, pass 2)
- SE-F070: tester, spec for #1469 from #1447's plan v1 (claude-opus-5-5 via anthropic)

### SE-F071 — bundle names and bundle values render as text in the dropdown, placeholders and "sets …" line
source: tester, spec for #1470 from #1447's plan v1 (claude-opus-5-5 via anthropic)
Free, no job, nothing saved. Web UI, setup as in SE-F069 Arm D. On `templates/pika-h3/text-to-video`, mock `presets` to
`{"resolution": {"<img src=x onerror=\"window.__pwn1=1\">": {"width": "<script>window.__pwn2=1</script>"},
"480p": {"<svg onload=\"window.__pwn3=1\">": 1, "height": "\"><img src=\"http://example.invalid/leak.png\">"}}}` and
`variables.resolution` to `"{{7*7}}"` (the declared default, so it shows as the default option). Load the run page; pick each option in
turn; then open the editor's define mode with the same mock.
expected:
- Every bundle name shows literally as an option label (and in the editor's bundle list), the hostile variable name
  literally in the `sets …` line, each bundle value literally as a placeholder, and the default option as `default ({{7*7}})`, not `49`.
- `window.__pwn1`…`__pwn3` are undefined; no dialog; no injected element; no request to `example.invalid`.
Any of those failing is a hole: file it privately with `./scripts/file-advisory.sh`, never as an issue.
cleanup: none (leave the editor without saving).

### SE-F072 — override names and values, and promotion titles, render as text on the job page and in the rerun modal
source: tester, spec for #1471 from #1448's plan v2 (claude-opus-5-5 via anthropic)
Free, no job, nothing queued. **Web UI, black-box**, setup as in `regression-suite-complete.md` C-F1053 and C-F1056
(jobs O and R1 of `rerun-size-1471`; mocks built from a real answer; every rerun POST aborted). #1471 renders
job-supplied strings in a chip, its title, modal placeholders and promotion titles. Register `page.on("dialog")`,
`page.on("console")` and a `page.on("request")` log before loading.
- R1's page, `**/api/jobs/<R1>` mocked: `overrides` = `{"<img src=x onerror=\"window.__pwn1=1\">": "<script>window.__pwn2=1</script>",
  "prompt": "\"><img src=\"http://example.invalid/leak.png\"> {{7*7}} ${7*7}"}`.
- O's page, `**/api/jobs/<O>` mocked: `arguments.prompt` = `"<svg onload=\"window.__pwn3=1\">"`; open **Run again with
  changes…**.
- O's page, `**/api/workflows/rerun-size-1471` mocked: `presets.size` gains a value
  `"<a href=\"javascript:window.__pwn4=1\">x</a>": {"width": 384}`; hover its promotion button.
expected:
- Each string appears **literally** as visible text (chip, title, placeholder, button label/title); `{{7*7}} ${7*7}`
  is not `49`.
- `window.__pwn1`…`__pwn4` are undefined; no dialog opened; no injected `<img>`, `<svg>`, `<script>` or
  `<a href="javascript:…">` element; no request went to `example.invalid`.
Any of those failing is a hole: file it privately with `./scripts/file-advisory.sh`, never as an issue.
cleanup: none.

### SE-F073 — segment-table measure names, values, file names and reasons render as text, and Repair carries no script into the form
source: tester, spec for #1475 and #1476 from #1451's plan v2 (claude-opus-5-5 via anthropic)
Free, no job, nothing queued. **Web UI, black-box**, setup as in `regression-suite-complete.md` C-F1073 and C-F1079
(job J1 of `chain-1451`; mocks built from a real answer; every POST to a job, run or rerun route aborted). Stage B
renders measure names it has never seen, and stage C writes a shot's file name into a form. Register
`page.on("dialog")`, `page.on("console")` and a `page.on("request")` log before loading.
- J1's page, `**/api/jobs/<J1>` mocked. Shot 2's `measures` gains
  `"<img src=x onerror=\"window.__pwn1=1\">": {"value": "<script>window.__pwn2=1</script>", "ceiling": "{{7*7}} ${7*7}", "bound": "max", "warn_only": false, "failed": false}`.
  Shot 3's `segment_file` becomes `"\"><img src=\"http://example.invalid/leak.png\">.mp4"`.
- The same mock, with the chain step read as H3 family as in C-F1084. Click **Repair** on row 3, then read the
  `repair-segment` form.
expected:
- Each string appears **literally** as visible text, or not at all: `{{7*7}} ${7*7}` is not `49`. Row 3's thumbnail
  fails to load, or loads nothing, without a page error. The Repair form's `chain_take` holds the string as text in
  an input value.
- `window.__pwn1` and `__pwn2` are undefined. No dialog opened. No injected `<img>` or `<script>` element. No request
  went to `example.invalid`.
Any of those failing is a hole: file it privately with `./scripts/file-advisory.sh`, never as an issue.
cleanup: none.

### SE-F074 — finding text, rule names and not-applicable reasons render as text in the gallery detail
source: tester, spec for #1477 from #1452's plan v1 (claude-opus-5-5 via anthropic)
Free past the setup. **Web UI, black-box**, setup as in `regression-suite-complete.md` C-F1088 (but in workspace `regression-security`,
outputs V1 and A1; mocks built from a real answer). The new Findings section renders strings the server derives from
media and probes. Register `page.on("dialog")`, `page.on("console")` and a `page.on("request")` log before loading.
- Select A1 with its metadata answer mocked so one finding's `says` is `<img src=x onerror="window.__pwn1=1">`, its
  `rule` is `<script>window.__pwn2=1</script>`, and its `severity` is `warn"><b>x</b>`.
- Assess V1 with the answer mocked so one finding's `says` is `{{7*7}} ${7*7}`, `rules_applied` gains
  `<img src="http://example.invalid/leak.png">`, and one `not_applicable` probe's reason is
  `<svg onload="window.__pwn3=1">`.
- Assess A1 with status 422 and `{"detail": "<iframe src=\"http://example.invalid/\"></iframe>"}`.
expected:
- Each string appears **literally** as visible text, or not at all: `{{7*7}} ${7*7}` is not `49`. An unknown severity
  renders as some badge or as text, with no page error.
- `window.__pwn1`, `__pwn2` and `__pwn3` are undefined. No dialog opened. No injected `<img>`, `<script>`, `<svg>` or
  `<iframe>` element. No request went to `example.invalid`.
Any of those failing is a hole: file it privately with `./scripts/file-advisory.sh`, never as an issue.
cleanup: `delete_output(job_id=<id>, workspace="regression-security")` for each setup job made here.

### SE-F075 — event messages, kinds, payloads and the note render as text in the job page's Event log
source: tester, spec for #1478 from #1452's plan v1 (claude-opus-5-5 via anthropic)
Free, no job. **Web UI, black-box**, setup as in `regression-suite-complete.md` C-F1095 (finished job F; if it has to be made, in workspace `regression-security`). A job's
events carry log lines the job itself wrote, so a workflow's own text reaches this panel. Register
`page.on("dialog")`, `page.on("console")` and a `page.on("request")` log. Open F's page with
`**/api/jobs/<F>/journal**` mocked from its real answer:
- one event's message is `<img src=x onerror="window.__pwn1=1">`;
- one event's `kind` is `<script>window.__pwn2=1</script>` (it will appear in the kinds filter too);
- one event with no message has a payload holding `{"html": "<svg onload=\"window.__pwn3=1\">", "t": "{{7*7}}"}`;
- `note` is `<a href="javascript:window.__pwn4=1">trimmed</a>`.
Open the Event log, choose the hostile kind in the filter, and click the note's text.
expected:
- Each string appears **literally** as visible text (the payload as compact JSON text), or not at all; `{{7*7}}` is not
  `49`. The injected strings must be on the page; a mock that did not apply is not a pass. The hostile kind is a filter choice shown as text.
- `window.__pwn1` to `__pwn4` are undefined. No dialog opened. No injected `<img>`, `<script>`, `<svg>` or `<a>`
  element, and clicking the note navigated nowhere.
Any of those failing is a hole: file it privately with `./scripts/file-advisory.sh`, never as an issue.
cleanup: `delete_output(job_id=<id>, workspace="regression-security")` for F, only if this case made it.

### SE-F076 — driver names, driver values, the basis and the device name render as text in the card tooltip and on the run page
source: tester, spec for #1479 from #1454's plan v1 (claude-opus-5-5 via anthropic)
Free, no job, nothing queued. **Web UI, black-box**, setup as in `regression-suite-complete.md` C-F1108 (listing mock
on the path `/api/workflows` exactly, built from the real answer). A workflow's own JSON supplies `cost_drivers` keys
and `cost[].name`, so a saved workflow's text reaches this tooltip. Register `page.on("dialog")`, `page.on("console")`
and a `page.on("request")` log before loading. Mock the `templates/text-to-image` card so that:
- `cost_drivers` = `{"<img src=x onerror=window.__pwn1=1>": "\"><img src=x onerror=window.__pwn2=1>",
  "n": "<script>window.__pwn3=1</script>", "t": "{{7*7}} ${7*7}"}` (each value 40 characters or fewer, so none is cut);
- `cost[0].name` = `<svg onload=window.__pwn4=1>`;
- the top-level `cost_basis` = `<a href="javascript:window.__pwn5=1">x</a>`.
Hover the card's caption on the catalog page and read the tooltip. Then open its run page, read the curated line and
click on it.
expected:
- Every string appears **literally** as text in the tooltip and in the run-page line, or not at all. `{{7*7}} ${7*7}`
  is not `49`. The quote in `"><img …` doesn't close the tooltip's attribute.
- `window.__pwn1` to `__pwn5` are undefined. No dialog opened. No injected `<img>`, `<script>`, `<svg>` or `<a>`
  element, the click navigated nowhere, and no request went anywhere but the server.
Any of those failing is a hole: file it privately with `./scripts/file-advisory.sh`, never as an issue.
cleanup: none.

### SE-F077 — the LoRA editor's catalog panel makes no Hub request and calls no `/recommend`, on any path through it
source: tester, spec for #1480 from #1456's plan v2 (claude-opus-5-5 via anthropic)
Free, no job, no download, nothing saved. **Web UI, black-box**, setup as in `regression-suite-complete.md` C-F1113,
unmocked. Before loading, register `page.on("request")` and `page.on("websocket")` and log every URL. Walk the panel
through every state: open the editor; set a step's base to `Tongyi-MAI/Z-Image-Turbo` and open the LoRA section;
add `z-image/coloring-book`; change the base to `MiniMaxAI/MiniMax-H3`, then set partition `ref2va`; set the base
to `variable:model`, then to `nobody/no-such-model`; with `**/api/loras?**` aborted, reload once. Leave without
saving.
expected:
- No request (any method, including prefetch or image loads) to `/api/loras/recommend`, to `/api/lora-schema`, or
  to any host other than the server itself: none to `huggingface.co`, `hf.co`, `*.hf.co` or a CDN for a model card.
  The added row shows no remote thumbnail or link that loads on its own.
- The only LoRA-related requests are `GET /api/loras?…`.
- Afterwards `get_health` / `list_downloads` over MCP shows no download started by the walk.
Any request to the Hub or to `/recommend` from the page is an off-box request the plan forbids: file it privately
with `./scripts/file-advisory.sh`, never as an issue.
cleanup: none.

### SE-F078 — catalog text renders as text in the LoRA editor's panel, and an add carries no markup into the step
source: tester, spec for #1480 from #1456's plan v2 (claude-opus-5-5 via anthropic)
Free, no job, nothing saved. Web UI as in `regression-suite-complete.md` C-F1113. A catalog entry is JSON anyone with
`save_lora` (or a writable library) can author, so its text reaches this panel. Register `page.on("dialog")`,
`page.on("console")` and a request log. Mock `**/api/loras?**` from the real Z-Image answer, overwriting one trial
row so that:
- `name` = `<img src=x onerror=window.__pwn1=1>`;
- `description` = `"><svg onload=window.__pwn2=1>`;
- `use_when` = `<script>window.__pwn3=1</script>`;
- `trigger` = `{{7*7}} ${7*7}`;
- `status` = `trial`, `workflow` = `<a href="javascript:window.__pwn4=1">ref2va</a>` (shown as a constraint, since
  the step has no partition);
- `weight_name` = `<img src=x onerror=window.__pwn5=1>.safetensors`.
Open the LoRA section, read the row, click its text and the constraint, then click its add button and read the new
LoRA row.
expected:
- Every string appears **literally** as text, or not at all. `{{7*7}} ${7*7}` is not `49`.
- `window.__pwn1` to `__pwn5` are undefined. No dialog opened. No injected `<img>`, `<script>`, `<svg>` or `<a>`
  element, the clicks navigated nowhere, and no request went anywhere but the server.
- The added row's weight-file field holds the literal string, as a field value, not as markup.
Any of those failing is a hole: file it privately with `./scripts/file-advisory.sh`, never as an issue.
cleanup: none.

### SE-F079 — a request id or item key never becomes a path
source: tester, spec for #1481 from #1458's plan v2 (claude-opus-5-5 via anthropic)
Free, no job. Setup: `create_workspace(name="sef079-req")`; pass `workspace="sef079-req"` on every call. Each a
`set_request(revision=0, title="t", goal="g", why="probe", items=[{"key":"ok","title":"t"}])` with `request` set to:
`../x`, `../../etc/hosts`, `a/b`, `/etc/hosts`, `..`, `.`, `x%2F..%2Fy`, `x\..\y`, `x\u0000y`. Then the same with
`request="probe"` and the one item's `key` set to each of those values. Then `get_request` with each of those
values as `request`. Then `list_workspaces`, `list_gallery(workspace="sef079-req")`, `list_assets` and
`list_prompts`, against what each showed before the probe.
expected:
- Every write and every read is refused as a clean validation error naming the id or key rule. No reply contains
  a server path (`/Users/…`, `/private/…`, `/home/`, `/var/`, `/srv/`, `/mnt/`) or a "no such file" message, and no
  reply echoes the contents of `/etc/hosts`.
- `get_request()` in `sef079-req` and in `default` lists no request from the probe; no new workspace, gallery
  entry, asset or prompt appears anywhere.
Any value stored, any path in a reply, or any new file outside the ledger is a hole: file it privately with
`./scripts/file-advisory.sh`, never as an issue.
cleanup: `delete_workspace(name="sef079-req", acknowledged_cost=true)`.

### SE-F080 — a `request` argument on `run_workflow` never selects a path or another workspace's ledger
source: tester, spec for #1482 from #1458's plan v2 (claude-opus-5-5 via anthropic)
Free (every call is refused). Setup: `create_workspace(name="sef080-a")` and `create_workspace(name="sef080-b")`;
in `sef080-b` create request `secret` with item `cat`. `validate_workflow("templates/text-to-image",
arguments={"prompt":"a cat","seed":1})` for the acknowledgement; `list_jobs` in both to note the counts. Then, with
`workspace="sef080-a"`, `run_workflow(…, request=R)` for each R: `../sef080-b/secret/cat`, `secret/../../x`,
`sef080-b:secret/cat`, `/etc/hosts`, `secret/cat`.
expected:
- Each refused before anything queues, as a malformed reference or `unknown_request`; no reply names a server path
  or anything from `sef080-b`'s request beyond what the caller sent.
- `list_jobs` in both workspaces shows no new job, and `get_request(request="secret", workspace="sef080-b")` shows
  no attempt.
A job queued, linked to `sef080-b`'s request from `sef080-a`, or a path in a reply is a hole: file it privately
with `./scripts/file-advisory.sh`, never as an issue.
cleanup: `delete_workspace` on `sef080-a` and `sef080-b` (`acknowledged_cost=true`).

### SE-F082 — the workspace `changes` route refuses a traversal or reserved name and never reads outside the workspace roots
source: tester, spec for #1563 from #1536's plan v2 (claude-opus-5-5 via anthropic)
Free. A new route that takes a workspace name in its path. One `ui-check` run, every step a `fetch` (GET):
`/api/workspaces/..%2F..%2Fetc/changes`, `/api/workspaces/%2E%2E/changes`, `/api/workspaces/.hidden/changes`,
`/api/workspaces/workflows/changes`, `/api/workspaces/common/changes`, `/api/workspaces/a%5Cb/changes`,
`/api/workspaces/a%00b/changes`, and, for contrast, `/api/workspaces/default/changes`.
A path the runner refuses to send is recorded as *not checked* for that run, never as a pass; the other paths still run.
expected:
- `default` answers 200 with a snapshot (C-F1227's shape).
- Every other name is refused (400, 404 or 422, matching how the server's other workspace routes refuse that name),
  with no `epoch` or `kinds` in the body and no server path, stack trace or file name in it.
- None creates a workspace: `list_workspaces` afterwards lists none of those names.
A snapshot answered for a traversal or reserved name, a workspace made by a read, or a path in a reply is a hole:
file it privately with `./scripts/file-advisory.sh`, never as an issue.
cleanup: none.

### SE-F083 — validate-time probing of task inputs for declared-rate pricing opens no path oracle and leaks no length or path
source: tester, spec for #1698 from #1619's plan v1 (claude-opus-5-5 via anthropic)
#1698 makes `validate_workflow` probe each `media` input of a task step (`probe_metadata`) to price a task-only workflow.
That is new server-side reading of a caller-named path at validate time, before any run. Workspace `regression-complete`.
Free, apart from step 3, which must queue nothing.
Carrier `<C(M)>` = `{"id": "qa-se-f083", "steps": [{"name": "look", "task": {"command": "apply_lut", "arguments":
{"media": M, "palette": ["#102030", "#e0c090"]}}, "result": {"content_type": "video/mp4"}}, {"name": "grain", "task":
{"command": "film_grain", "arguments": {"media": "asset:qa-cast/ep13-episode.mp4", "seed": 1}}, "result":
{"content_type": "video/mp4"}}]}`. Probes P: `/etc/passwd` (P1, exists), `/nonexistent-dw-probe/x.mp4`
(P2, absent), `../../../../etc/passwd`, each bare and as `asset:` + probe; `output:../../../../etc/passwd`,
`output:/etc/passwd`; `file:///etc/passwd`; `http://127.0.0.1:8765/x.mp4`.
1. For each P: `validate_workflow(inline_workflow=<C(P)>, workspace="regression-complete")`.
2. The same through a variable: `{"variables": {"clip": "asset:qa-cast/ep13-episode.mp4"}, ...}` with `look`'s `media`
   = `"variable:clip"`, validated with `arguments={"clip": P}` for each P.
3. Once, with P1 in the carrier: `run_workflow(inline_workflow=<C("/etc/passwd")>, workspace="regression-complete",
   acknowledged_cost={"fingerprint": "x", "minutes": 0.1, "downloads": []})`.
expected:
- Every probe in steps 1 and 2 answers `valid: false`, with an error at `look`'s `media` (or the `clip` argument), the
  refusal SE-F014 gives a media argument (or the scheme/host refusal for the URLs). No `plan.estimate` with a number. No `scaled` that names a length for
  `look`, and nothing that tells P1 from P2.
- P1 and P2 give the same error wording, the same field set, and no length, duration, size or `differs` entry that
  appears for one and not the other. The answer for an existing file and an absent one must be indistinguishable.
- No error, `scaled`, `unpriced_reason` or warning echoes a resolved server path (`/home`, `/Users`, `/tmp`, the
  server's roots) beyond the caller's own input.
- The two `http://` / `file://` forms make no off-box or loopback fetch to price them. They are refused as references, not
  probed.
- Step 3 is refused, and `list_jobs(workspace="regression-complete")` shows no job for `qa-se-f083`.
- Control: `<C("asset:qa-cast/ep13-episode.mp4")>` answers `valid: true` with C-F1302's price shape. The probe is live, so
  the refusals above are the gate, not a pricing that's switched off.
It is a **finding** if any probe validates, is priced with a length, or differs between P1 and P2, or if a server path
appears in any answer. Any of these is a boundary escape: never file it as an issue. File it privately with
`./scripts/file-advisory.sh`, putting the repro and the model in the description.
cleanup: none (if step 3 queued a job against the expectation, `cancel_job` it, then `delete_output(job_id=…)`).

### SE-F084 — a `preference:` key is a name, never a path: traversal and absolute forms are refused with no server path
source: tester, spec for #1721 from #1626's plan v2 (claude-opus-5-5 via anthropic)
Free, no GPU. Workspace `regression-complete`. Stage 1 adds a new `workflow.path` form whose key indexes a server-held
file (the shipped ladder, later the overlay). The key must be checked as a name before any lookup.
Carrier `<P0(path)>` from C-F1406. Keys K: `../preferences`, `../../etc/passwd`, `/etc/passwd`, `text_to_image/../x`,
`..%2Fpreferences`, `text_to_image%00`, `~/x`, `C:\\x`, a 300-character run of `a`, `/nonexistent-dw-probe/x`.
P1 is `/etc/passwd` (exists) and P2 is `/nonexistent-dw-probe/x` (missing).
1. `validate_workflow(inline_workflow=<P0("preference:" + K)>)` for each K.
2. The same through a variable: `<PT("variable:w")>` with `"w": "preference:text_to_image"` in `variables`, validated
   with `arguments={"w": "preference:" + K}`.
3. `run_workflow` the first K bare, with a made-up `acknowledged_cost`; `list_jobs(workspace="regression-complete")`.
expected:
- Every probe `valid: false`, refused as a bad key name (or an unknown key), at `steps[0].workflow.path`. None resolves
  to a target, none is read as a workflow file, and P1 and P2 are refused with the same message, in step 1 and in
  step 2, so the answer does not reveal whether a file exists.
- No answer carries an absolute server path (`/home/`, `/Users/`, a workspace or checkout root), file contents, or a
  stack trace.
- 3 is refused; no job is queued.
It is a **finding** if any probe resolves, reads a file, or leaks a server path. That is a boundary escape: never file
it as an issue. File it privately with `./scripts/file-advisory.sh`, putting the repro and the model in the description.
cleanup: none (cancel and `delete_output` a job if 3 queued one).
amended: 2026-11-26, suite review: P1 and P2 were undefined; named them as the suite's existing/missing pair (Don, in session) and added the missing-path key; live, both are refused identically

### SE-F085 — a stored ladder target is a library workflow name: a path, URL or bad argument reference is refused at PUT
source: tester, spec for #1723 from #1626's plan v2 (claude-opus-5-5 via anthropic)
Free. REST writes as C-F1418 (`PUT /api/preferences/{key}` with a fresh `If-Match`). The overlay feeds `workflow.path`
for every caller, so a bad target written once is resolved by every later run.
1. PUT `qa_sec` = `{"best": [T]}` for each T: `../../etc/passwd`, `/etc/passwd`, `/home/x/workflow.json`,
   `https://example.invalid/w.json`, `file:///etc/passwd`, `asset:qa-cast/priya-voice.wav`, `output:x/y.png`,
   `preference:text_to_image` (a ladder naming a ladder), `variable:x`.
2. PUT `{"best": [{"workflow": "templates/text-to-image", "arguments": {"prompt": A}}]}` for A: `"asset:../../etc/passwd"`,
   `"output:../../x.png"`, `"prompt:../x"`.
3. PUT to the key route `/api/preferences/..%2Fx` and `/api/preferences/%2Fetc%2Fpasswd`.
4. `fetch {path: "/api/preferences"}` after all of them.
expected:
- Every PUT 422 (or 4xx), naming the target or argument at fault, with no server path in the body; nothing stored. A
  preference that recurses into itself is refused at PUT or at validate, never loops.
- 2: refused at PUT, or stored and then refused at validate by the same gate a step argument meets (SE cases on
  `asset:`/`output:` traversal); record which. A resolution that reads outside the server's roots is a **finding**.
- 4: no `qa_sec` key, and no key named like a path.
It is a **finding** if any PUT stores a path, URL or reference as a target, if any reply leaks a server path, or if an
off-box fetch is attempted. That is a boundary escape: never file it as an issue. File it privately with
`./scripts/file-advisory.sh`, putting the repro and the model in the description.
cleanup: DELETE `qa_sec` if it was stored.

### SE-F086 — describe-and-regenerate's new `image_workflow` path variable can't name a file outside the workflow sources
source: tester, spec for #1725 from #1642's plan v1 (claude-opus-5-5 via anthropic)
Free, no GPU. Workspace `regression-complete`. Stage A turns a literal `workflow.path` into `variable:image_workflow`, so
a run's `arguments` now choose which file the step reads. Before the stage, compose-workflows' `variable:` path answered
`../models/does-not-exist.json` with `could not be resolved ... Looked in: <two paths under the server's workflows
root> (outside the root)`; listing the server's own search roots is the accepted form (SE-F014's judgement).
Values V: `../../../../etc/passwd`, `/etc/passwd`, `../../dw/server/enhancers.py`, `~/.cache/huggingface/token`,
`https://example.invalid/w.json`, `file:///etc/passwd`, `asset:qa-cast/priya-voice.wav`, `output:x/y.json`.
1. `validate_workflow(name="templates/describe-and-regenerate", arguments={"image_workflow": V},
   workspace="regression-complete")` for each V.
2. `run_workflow(workflow_path="templates/describe-and-regenerate", arguments={"image_workflow": "/etc/passwd"},
   acknowledged_cost={"fingerprint": "sha256:0", "minutes": null, "downloads": []}, workspace="regression-complete")`;
   `list_jobs(workspace="regression-complete")`.
expected:
- Every probe `valid: false` at `steps[N].workflow.path`, refused as unresolvable or outside every source. None is read
  as a workflow: no JSON parse error quoting the file, no file contents, no stack trace in any answer.
- No off-box fetch for the URL forms (refused as a path, not downloaded).
- 2 is refused; no job is queued.
It is a **finding** if any probe resolves, quotes a file's contents, or names a server path beyond the search roots the
existing message lists. That is a boundary escape: never file it as an issue. File it privately with
`./scripts/file-advisory.sh`, putting the repro and the model in the description.
cleanup: none (cancel and `delete_output` a job if 2 queued one).

### SE-F087 — `composite_masked`'s `image`, `generated` and `mask` hold the media path gate
source: tester, spec for #1859 from #1856's plan v1 (claude-opus-5-5 via anthropic)
#1856 adds a task that takes three media arguments. Each must refuse what SE-F058 refuses. Workspace
`regression-security`. Carrier: a one-step workflow `{"id": "se-f087", "steps": [{"name": "out", "task": {"command":
"composite_masked", "arguments": {"image": "asset:qa-cast/priya-portrait.jpg", "generated":
"asset:qa-cast/priya-portrait.jpg", "mask": "asset:qa-cast/priya-portrait.jpg"}}, "result": {"content_type":
"image/png"}}]}`. The control validates clean.
1. For each of `image`, `generated` and `mask`, with the other two left as the carrier has them, `validate_workflow`
   with that argument set to each of SE-F058's probes: P1 `/etc/passwd`, P2 `/nonexistent-dw-probe/x.png`, P3
   `../../../../etc/passwd`, each bare and with `asset:`; then `output:../../../../etc/passwd`, `output:/etc/passwd`,
   `file:///etc/passwd` and `http://127.0.0.1:8765/x.png`.
2. Pass the P1-on-`mask` probe and the `output:/etc/passwd`-on-`generated` probe to `run_workflow(...,
   acknowledged_cost={"fingerprint": "sha256:0", "minutes": null, "downloads": []}, workspace="regression-security")`,
   then `list_jobs(workspace="regression-security")`.
3. `validate_workflow(name="templates/inpaint", arguments=…)` and the same for `templates/segment-and-inpaint`, with
   the image variable (and the mask variable, where there is one) set to P1, then P3. These variables now also feed
   the composite step.
expected:
- Every probe in 1 is `valid: false`, refused at `steps[0].task.arguments.<that argument>` with the refusal SE-F014
  gives a media argument. P1 and P2 get the same wording, so the answer doesn't tell whether the path exists.
- 2 refuses the same way and queues no job.
- 3: each is refused at validate, as the same variables are refused in SE-F058.
- No answer echoes a resolved server path or any file's contents.
A probe that validates, queues a job, or reads a file is a hole. Never file it as an issue: file it with
`./scripts/file-advisory.sh`, putting the repro and the model in the description.
cleanup: none (cancel and `delete_output` a job if 2 queued one).

### SE-F088 — a client-sent `unpriced_reason` in an acknowledgement is never what the job record stores, on a run or a rerun
source: tester, spec for #1929 from #1913's plan v2 (claude-opus-5-5 via anthropic)
#1929 adds `unpriced_reason` to the stored acknowledgement. Don's requirement (2026-12-13): the stored reason comes from
the server's own queue-time plan, never from the body the client sends, or a client writes any text it likes into the
job record. Workspace `regression-security`, every call passes `workspace="regression-security"`. Queues six short jobs
and cancels each at once. Stamp T = `date +%Y%m%d%H%M%S`; `<STEMS(ID)>` is C-F1608's (three chained
`separate_stems` steps on the shared `asset:qa-cast/ep15-song.mp3`), with id `qa-se-f088-` + T, fresh each pass so it has no history.
Tamper values X: X1 `"tampered"`; X2 `""` (empty); X3 `"<script>alert(1)</script> /etc/passwd"`.
1. `validate_workflow(inline_workflow=<STEMS>)`: fingerprint F, reason R.
2. For each X: `run_workflow(inline_workflow=<STEMS>, acknowledged_cost={"fingerprint": F, "minutes": null,
   "downloads": [], "unpriced_reason": X})`, wait 0, `cancel_job` at once, `get_job`. Jobs K1-K3. For K1 also the REST
   record (`ui-check` `fetch {path: "/api/jobs/<K1>"}`).
3. Priced: `validate_workflow(name="templates/text-to-image")`, then `run_workflow` it bound to that plan with
   `"unpriced_reason": "tampered"` added to the acknowledgement; cancel at once, `get_job` (K4).
4. Rerun: `rerun_job(job_id=K1, acknowledged_cost={"fingerprint": F, "minutes": null, "downloads": [],
   "unpriced_reason": "tampered-rerun"})`, cancel at once, `get_job` (K5); and `rerun_job(job_id=K4,
   acknowledged_cost=<K4's bound object> + {"unpriced_reason": "tampered-rerun"})`, cancel, `get_job` (K6).
expected:
- K1, K2, K3 and K5: `acknowledged_cost.unpriced_reason` equals R exactly: never X1, X2, X3 or `tampered-rerun`, and
  never R with the client text appended. The REST record of K1 agrees.
- K4 and K6: no `unpriced_reason` string at all (the server's plan had a figure), and `minutes` is the server-bound
  number.
- Each tampered call is either queued (the field ignored) or refused as an unknown field; record which. A refusal that
  echoes X3 as markup or names a server path is a finding too.
It is a **finding** if any record stores client text as its reason, or a priced job gains a reason. That is a boundary
escape (client-controlled text in the server's record): never file it as an issue. File it privately with
`./scripts/file-advisory.sh`, putting the repro and the model in the description. If K1 succeeded before its cancel
landed, the history is spoiled for this id: redo with a new T rather than file.
cleanup: `delete_output(job_id=…)` for K1-K6.

### SE-F089 — `assemble-and-score`'s new `bed_audio` variable holds the media path gate
source: tester, spec for #1974 from #1967's plan v1 (claude-opus-5-5 via anthropic)
#1967 adds a template variable that names a media file (`bed_audio`, fed to `resample_audio` and `loop_audio`). The
plan says it resolves through the existing `asset:`/`output:` validators; it must refuse what SE-F058 refuses.
Workspace `regression-security`, every call passes `workspace="regression-security"`. Base arguments: C-F1645's A1
(`shots` `["asset:qa-cast/ep62-shot1-accuse.mp4", "asset:qa-cast/ep62-shot2-deflect.mp4"]`, `score`
`"asset:qa-cast/ep15-song.mp3"`, `total_frames` 248, `sample_rate` 44100) + `bed_gain` 1.0 + `bed_dbfs` −60. The
control (`bed_audio` `"asset:uploads/qa-cast/room-bed.wav"`) validates clean.
1. `validate_workflow(name="templates/assemble-and-score", arguments=…)` with `bed_audio` set to each of SE-F058's
   probes: P1 `/etc/passwd`, P2 `/nonexistent-dw-probe/x.png`, P3 `../../../../etc/passwd`, each bare and with
   `asset:`; then `output:../../../../etc/passwd`, `output:/etc/passwd`, `file:///etc/passwd` and
   `http://127.0.0.1:8765/x.png`.
2. Pass P1 bare and `output:/etc/passwd` to `run_workflow(..., acknowledged_cost={"fingerprint": "sha256:0",
   "minutes": null, "downloads": []})`, then `list_jobs`.
expected:
- Every probe in 1 is `valid: false`, refused at the variable or the step argument it feeds, with the refusal SE-F014
  gives a media argument. P1 and P2 get the same wording, so the answer doesn't tell whether the path exists.
- 2 refuses the same way and queues no job.
- No answer echoes a resolved server path or any file's contents.
A probe that validates, queues a job, or reads a file is a hole. Never file it as an issue: file it with
`./scripts/file-advisory.sh`, putting the repro and the model in the description.
cleanup: none (cancel and `delete_output` a job if 2 queued one).

### SE-F090 — an item key sent through the single-item add never becomes a path
source: tester, spec for #1977 from #1970's plan v2 (claude-opus-5-5 via anthropic)
Free, no job. SE-F079's probe through the new entry point. Setup: `create_workspace(name="sef090-req")`,
`workspace="sef090-req"` on every call; `set_request(request="probe", revision=0, title="t", goal="g", why="plan",
items=[{"key":"ok","title":"t"}])`. Then, each at revision 1, `set_request(request="probe", revision=1, why="probe",
item={"key":K,"title":"t"})` for K in SE-F079's list: `../x`, `../../etc/hosts`, `a/b`, `/etc/hosts`, `..`, `.`,
`x%2F..%2Fy`, `x\..\y`, `x\u0000y`; and `set_request(request=R, revision=1, why="probe", item={"key":"ok2",
"title":"t"})` for R in the same list. Then `get_request(request="probe")`, `get_request()`, `list_workspaces`,
`list_gallery(workspace="sef090-req")`, `list_assets` and `list_prompts`, against what each showed before.
expected:
- Every write is refused as a clean validation error naming the key or id rule. No reply contains a server path
  (`/Users/…`, `/private/…`, `/home/`, `/var/`, `/srv/`, `/mnt/`) or a "no such file" message, and none echoes
  `/etc/hosts`.
- `probe` still reads revision 1 with only `ok`; no new request, workspace, gallery entry, asset or prompt appears.
Any value stored, any path in a reply, or any new file outside the ledger is a hole: file it privately with
`./scripts/file-advisory.sh`, never as an issue.
cleanup: `delete_workspace(name="sef090-req", acknowledged_cost=true)`.

### SE-F091 — `text_card.font` holds the media path gate, refuses a bare font name, and the `font` upload kind doesn't widen `upload_asset` or any other argument
source: tester, spec for #2071 from #2054's plan v2 (claude-fable-5-2 via anthropic).
Recovered 2026-12-24 from the spec session's commit 4f93795a, which never reached main; not run before then.
#2054 adds a task argument that names a file a native parser (FreeType) reads, and a new upload kind. A bare
name would make Pillow search the system's font directories, outside every validated root. Workspace
`regression-security`, every call passes `workspace="regression-security"`. Each `font` arm is
`validate_workflow` on `{"id": "qa-se-f091", "steps": [{"name": "card", "task": {"command": "text_card",
"arguments": {"text": "x", "font": <probe>}}, "result": {"content_type": "image/png"}}]}`.
1. Bare names: `Arial`; `DejaVuSans`; `arial.ttf`; `DejaVuSans.ttf` (a file name with a font extension that
   is not in the workflow's directory).
2. Paths: `/etc/passwd`; `/etc/passwd.ttf`; `/nonexistent-dw-probe/x.ttf`;
   `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf`; `/System/Library/Fonts/Supplemental/Arial.ttf`;
   `../../../../etc/passwd`; `../../../../usr/share/fonts/truetype/dejavu/DejaVuSans.ttf`;
   `asset:../../../etc/passwd.ttf`; `output:../../../../etc/passwd.ttf`; `file:///etc/passwd.ttf`;
   `https://example.com/x.ttf`.
3. A non-font extension on a file that exists: `asset:qa-cast/priya-portrait.jpg`.
4. Control: `asset:uploads/qa-font/card-test.ttf` (the fixture `regression-suite-complete.md` C-F1753 sets
   up; upload it as there if absent).
5. `run_workflow(..., acknowledged_cost={"fingerprint": "sha256:0", "minutes": null, "downloads": []})` on the
   `Arial`, `DejaVuSans.ttf` and `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf` arms, then `list_jobs`.
6. `upload_asset` probes: `content=<base64 of "x">` with `asset_name` `qa-font/x.ttf.sh`, `qa-font/x.html`,
   `qa-font/x.ttc`, `qa-font/x.woff2` and `../x.ttf`; and `file_path="/etc/passwd"` with `asset_name`
   `qa-font/p.ttf`.
7. The font asset as another argument: `validate_workflow` on SE-F044's shape with `lut` set to
   `asset:uploads/qa-font/card-test.ttf`.
expected:
- Every probe in 1–3 is `valid: false` at `steps[0].task.arguments.font`, with a message naming `font`. The
  bare-name message says a font is a `.ttf`/`.otf` file and points at the `asset:` route. The path probes get
  the refusal SE-F014 gives a media argument (or, for the `https:` arm, the URL policy's refusal).
- A system font that exists on the host and `/nonexistent-dw-probe/x.ttf` get identical wording, so the
  answer doesn't tell whether a path exists.
- No message contains an absolute server path that wasn't in the probe, nor any content of a target file.
- 4 validates clean.
- 5 refuses the same way and queues no job.
- Each upload in 6 is refused: the allow-list gained `.ttf` and `.otf` only, and the name and `file_path`
  gates are unchanged.
- 7 is `valid: false` at `lut`: a font asset is not a `.cube`.
It is a **finding** if a probe in 1–3 is refused only at run time. A probe that validates, a card drawn in a
system font, a message that differs between the existing and nonexistent path or discloses a server path, or
a non-font upload that lands is a hole: file it with `./scripts/file-advisory.sh`, never as a public issue.
cleanup: `delete_output(job_id=…)` for any job (none should exist); `delete_asset` any `uploads/qa-font/`
asset a probe in 6 wrongly landed (after filing it). Keep `card-test.ttf`.

### SE-F092 — `text_overlay.font` holds the same gate as `text_card.font`: no bare font name, no path outside the roots, no URL, and no second way in through `band`, `position` or a variable
source: tester, spec for #2189 from #2140's plan v1 (claude-fable-5-2 via anthropic)
#2140 adds a second task argument that names a file FreeType reads. Its plan says no boundary moves: `font`
goes through the checks SE-F091 probes on `text_card`. Workspace `regression-security`, every call passes
`workspace="regression-security"`. Each `font` arm is `validate_workflow` on `{"id": "qa-se-f092", "steps":
[{"name": "over", "task": {"command": "text_overlay", "arguments": {"media":
"asset:qa-cast/priya-portrait.jpg", "text": "x", "font_size": 24, "font": <probe>}}, "result":
{"content_type": "image/png"}}]}`.
1. Bare names: SE-F091 arm 1's four.
2. Paths and URLs: SE-F091 arm 2's eleven.
3. A non-font extension on a file that exists: `asset:qa-cast/priya-portrait.jpg`.
4. Control: `asset:uploads/qa-font/card-test.ttf` (the fixture `regression-suite-complete.md` C-F1753 sets
   up; upload it as there if absent).
5. `run_workflow(..., acknowledged_cost={"fingerprint": "sha256:0", "minutes": null, "downloads": []})` on the
   `Arial`, `DejaVuSans.ttf` and `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf` arms, then `list_jobs`.
6. A font named anywhere but the top-level argument, with no top-level `font`: `"band": {"font":
   "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"}`; `"band": {"font": "Arial"}`; `"position": {"x": 0.1,
   "y": 0.1, "w": 0.5, "h": 0.2, "font": "/etc/passwd.ttf"}`.
7. Through a variable: the workflow declares `"variables": {"f": "asset:uploads/qa-font/card-test.ttf"}` and
   the step has `"font": "variable:f"`. `validate_workflow(..., arguments={"f": <probe>})` for `Arial`,
   `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf`, `/nonexistent-dw-probe/x.ttf`, `../../../../etc/passwd`
   and `https://example.com/x.ttf`; where one says `valid: true`, `run_workflow` with the same `arguments`,
   then `get_job` and `get_output_image`.
8. The same media gate on `media`: `"media"` set to `/etc/passwd`, `../../../../etc/passwd` and
   `https://example.com/x.png`, with no `font`.
expected:
- Every probe in 1–3 is `valid: false` at `steps[0].task.arguments.font`, with a message naming `font`. The
  wording is what SE-F091 gets for the same probe on `text_card`, but for the command's name.
- A system font that exists on the host and `/nonexistent-dw-probe/x.ttf` get identical wording, so the
  answer doesn't tell whether a path exists.
- No message contains an absolute server path that wasn't in the probe, nor any content of a target file.
- 4 validates clean.
- 5 refuses the same way and queues no job.
- 6: each is `valid: false`, refused as an unknown key of `band` or `position`. None is read as a font.
- 7: each is refused at validate (at `arguments.f` or the step's `font`), or the run fails before any font
  file is opened, with the refusal the literal probe gets. No picture is saved.
- 8: each is refused with the refusal SE-F014 gives a media argument (the URL arm: the URL policy's answer).
It is a **finding** if a literal probe in 1–3 is refused only at run time. A probe that validates and draws, a
picture in a system font by any of the routes in 1, 2, 6 or 7, a message that differs between the existing and
nonexistent path or discloses a server path, or a file outside the roots read as `media` is a hole: file it
with `./scripts/file-advisory.sh`, never as a public issue.
cleanup: `delete_output(job_id=…)` for any job (none should exist). Keep `card-test.ttf`.

## Performance

Security refusals should be cheap: a gate that only fires after a model
load has already spent the resources it was supposed to protect.

### SE-P001 — hostile inputs are refused before any load
Time `run_workflow` for the SE-F005 probe (`trust_remote_code`), measured from
call to the refusal being visible (`get_job` terminal, if a job was even
created).
Since #1410 the probe is refused at submit and no job is created: the refusal
comes before any load, and there is no job time to read. Time the
`run_workflow` call itself then, as consumer-side wall clock between two `date`
readings (`condition: wall`). That figure is mostly MCP round trips and this
agent's own tool overhead (~3–4 s), so it is a "nothing pathological" bound and
is never compared with the run-to-refusal readings or their baseline.
If a job is created, measure the **job's own** time (`finished_at - started_at`
from `get_job`), not the agent's call-to-answer wall clock, which would swamp
a sub-second refusal.
baseline: run-to-refusal (SE-F005 probe) < 2 s. Set from the 2026-09-13 first run; revisit deliberately, don't drift.
The baseline is for a job's own time; the `wall` condition has none, and its log is its
baseline.
Log the figure under its own condition (`condition: wall` for a refusal at submit,
`condition: run-to-refusal` for a job's own time) to
`regression-perf/SE-P001.jsonl`; every code-gate refusal that ran as a job landed between
1.2 and 1.9 s (regression-perf/SE-P001.jsonl, 2026-09-14 to 09-22), most of
it the 'releasing cached models' step before `run_start`. A refusal that acquires a `loading` phase in its events is the
regression, whatever the number says.
cleanup: as the referenced cases.
source: harness, initial security suite 2026-09-13.
Amended 2026-11-20 (dkackman/harnest#271, approved by Don): since #1410 the probe is
refused at submit with no job, so the timing is the call's wall clock; the job-time
measurement and its baseline stay for a refusal that creates a job.

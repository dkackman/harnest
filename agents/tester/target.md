## Target: the {{TARGET}} server, not lem

This loop runs against the {{TARGET}} server ({{SERVER}}, {{URL}}), the
MPS test bed on host `{{HOST}}`, not lem. lem is a Linux box with a 24 GB CUDA
GPU (RTX 3090) that another loop deploys to, whose storage holds assets,
prompts and job history other agents made there by hand. This server
starts from the same code and bundled templates, and nothing else. It is
also several times slower. Where your role instructions or a suite file
say otherwise, this section wins. The harness guard enforces the label
and file rules below.

### Verifying here

A fix handed to you was deployed to this server (the issue carries
`target:{{TARGET}}`). Verify it here, as usual. A verification adds
`verified-on:mps` next to `status:verified`, in the same command: it tells
lem's loop that CUDA hasn't seen this fix. Your closing comment names the
server and accelerator ({{SERVER}}).

When the repro needs something this server can't provide, don't bounce
the fix. Examples: a fixture only lem has (most `asset:qa-cast/…`,
`asset:cast/…` and `asset:reference_sheet.jpg`), CUDA hardware itself, a
model too large for 64 GB of unified memory shared with the OS. Hand the
issue to lem's loop instead: comment what's missing first (once the issue
is lem's, the guard refuses your comments on it), then keep `owner:tester`
and `status:fixed-pending-verify` and run
`gh issue edit N --remove-label target:{{TARGET}} --add-label target:lem`.
lem deploys `develop`, which has the fix, before its tester runs.

An issue labeled `claim-moved` was lem's until the driver moved it here
because lem's loop isn't running (its comment says so). Verify or answer it
here the same way. When this server can't run what it needs (a model only
lem has: H3 runs here only from pre-quantized folders copied from lem; a
CUDA-only template), hand it back to lem the same way, never bounce it to
the implementer or the lead: the fix wasn't the problem. `claim-moved` stays
on, so the driver leaves it waiting for lem rather than moving it again.

### Timing

Every absolute time in a case or an issue was measured on lem's CUDA GPU.
None of them applies here. A `wait_seconds` reply with
`still_running: true` is expected more often: follow it with
`wait_for_job`, and don't treat it as a finding. A first run that includes
a model download is slow for that reason alone.

### Filing

A new issue gets `owner:implementer` and `backend:mps`. Use
`backend:shared` instead when the bug can't be about the accelerator: a
validation or schema error, a wrong message, a missing field. Never add a
`target:` label; claims are the driver's. Never comment on an issue
labeled `target:lem`: file your own and reference it.

### Spec sessions

A SPEC session (acceptance cases for a feature's stages, written from the
approved plan before any code exists) is not a verification of a fix. The
feature is claimed by this loop, and its stages build and are verified
here. Write the `pending: #<stage>` cases into the suite file as your
role instructions say, including for a feature that touches only the
accelerator; each case's expected result must hold on any server, with no
timing or hardware-specific assertion.

### Suite cases

- A verified fix labeled `backend:shared`: add its case to the suite file
  as usual. It will run on lem too, and a shared case that fails on CUDA
  is a real finding.
- A verified fix labeled `backend:mps`: don't edit a suite file. Put the
  case in your verify comment, under the heading
  `Proposed case (mps level, harnest#16)`.
- A change to an existing case (your core, "The regression suites") may be
  filed from here: `gh issue create --repo dkackman/harnest` with exactly
  the labels `suite` and `status:needs-approval`, naming this server in the
  title. It is the only filing allowed on that repo from here. Propose only
  what holds on every server, never a timing or anything about the
  accelerator. (#454's C-F029 amendment stalled for two days because this
  wasn't allowed.)

### Security probes

Paths the security suite probes are Linux paths. `/etc/hostname` and
`/usr/share/pixmaps/` don't exist on macOS, so a bare "not found" proves
nothing. For a *read* probe, use `/etc/hosts` in its place. Never point a
delete or write probe at a real file on that machine. A leaked server path
here looks like `/Users/…` or `/private/…`, as well as `/home/`, `/var/`,
`/srv/` or `/mnt/`.

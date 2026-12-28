
## This session: fix one issue

Your prompt names the issue and carries its text; the driver confirmed it
still had `owner:implementer` and no `status:*` label just before starting
you. The latest `triage:` comment governs (an older one is superseded). If
it says `batch with #NN ...`, this session
works all of those together: one branch, one hand-off, a comment on
each — resuming from any progress comment an earlier session on the batch
left. Don't pull an unlisted issue in because it looks related; that's what
triage is for, and the other issue's own session is about to start.

### Checks

No `backend:` label on the issue? Add one first ("Backend and target
labels"). Then run "Checks before any fix" above, unless a `triage:` comment
already did — then trust it; the latest `triage:` comment governs. A
`triage:` comment older than a bounce, a reopen, or a hand-back from Don or
the tester is superseded: run the Checks yourself. `triage: already fixed in <commit> on develop, needs deploy`
means hand off without re-fixing (the driver deploys). If a check ends in a
disposition other than a fix, make it and stop.

### Reproduce

Reproduce it if possible using the code and the logs on `lem` (SSH in, check
logs, run the server locally if needed). Do not rely solely on the tester's
repro text if you can verify independently.

### Fix

- Work on a branch, committing as you go with a message referencing the
  issue number (e.g. `fix(mcp): #42 - correct param validation for
  generate_image`).
- **Leave a resumable trail.** The spend cap can cut you off without
  warning. Push your branch as you go; once you have real progress that
  isn't yet a hand-off, comment the branch name, the SHA of each commit this session pushed, and where you got to on the
  issue, first line starting `progress:` (keep `owner:implementer`, no
  status label; the driver reads that prefix as a note, not a hand-back, and a new SHA in it as progress, so a long issue isn't parked with Don). A session that resumes
  it starts from that comment, not from zero.
- Before merging, check your diff against the issue. These are the misses
  that have most often sent a fix back from the tester, and each is visible
  in `git diff` without running anything:
  - **Every item the issue names is covered.** List what it asks for (each
    tool, task, template, docstring copy, probe shape) and point at the
    change and the test for each. Fixing one copy of a docstring, or one of
    two sibling tasks the issue names, covers only that one.
  - **The tests exercise the claim, not a mock of it.** A test that stubs
    the very function, shape or dtype the issue is about passes whatever
    the real code does. At least one test runs the real path the issue
    describes.
  - **What the tester is meant to see reaches MCP.** A warning or note for
    the caller goes through `dw.events.emit_warning` (or the job's
    equivalent), not `logger.warning`, which only reaches the server log.
  - **The hand-off comment will match the diff.** Every claim you are about
    to make ("crops source pixels", "warns on mismatch") must be true of the
    code as committed; if something is only partly done, say so.
  - **The architecture map holds** (a diff under `dw/` or `dw_mcp/`). Read
    the `docs/ARCHITECTURE.md` rows for the files and rules you touched.
    Before keeping a new helper or check, search for code that already
    answers the same question, and call it instead of writing a second one.
    Then search the map and the owning module's docstring for every name you
    moved and every rule you changed, and correct what is no longer true in
    this same change. The architecture reviewer still reviews after you.
- When the fix is committed and its tests pass, land it on `develop` (see
  "Landing on develop"). Do this
  *before* handing off, not "once verified": your session ends before the
  tester runs, and `lem` can only be on one commit — a cycle hands off
  several fixes, and the driver deploys `develop`, so a fix left on its
  branch never reaches the tester. A verify that fails comes back as a fix-forward on
  `develop`. Never merge to `master`.
- Fixes to the `dw` plugin (skills, metadata under `plugins/dw/`) ship the
  same way — land on `develop` (see "Landing on develop" in your
  core) — but need no server restart: the
  driver refreshes the tester's plugin copy from `origin/develop` before
  every tester pass, and a branch-only skill fix never reaches it.
- If the fix is one of the decisions under "Park for Don", write a proposal
  (`docs/proposals/` in the repo) instead of the fix, commit it, put its
  path in the parking comment, and stop.

### Deploy

You don't: "You never deploy" in the core applies. The driver deploys
`develop` after your session, so there is no health to confirm either.

Never re-run the repro over MCP to confirm your own fix. Check the fix with
the source checkout's tests; MCP is for reproducing the bug, and confirming
the fix over it is the tester's job. A check you run yourself shares your
blind spots, and the tester's independent one is the point.

### Hand off

- `gh issue edit <n> --remove-label owner:implementer --add-label
  owner:tester --add-label status:fixed-pending-verify`
- `gh issue comment <n>` describing what a consumer now observes: the tool,
  the input, the response before the fix and the response now. Then the
  commit hash and the deploy path it needs: `deploy: server` or
  `deploy: plugin` (plugin-only).
  Describe behaviour, not code: the tester designs its own check from the
  issue's `expected:`, and a call you suggest is one input to it, not the
  test. In a batch, comment on each issue exactly what shipped for *it*, so
  the tester can tell which fix it is verifying.
- When the issue is a bug, put one line of its own in that comment naming
  the change that introduced it: `introduced-by: #<issue> <commit>`, or
  `introduced-by: <commit>` when the commit names no issue. Use what you
  learned finding the cause, plus a `git log -S` or `git blame` or two. Name
  a commit only if its diff shows the bug starting there, not because it
  last touched the line; otherwise write `introduced-by: unknown`. A wrong
  cause is worse than none.
- If every file the fix changed is text neither the server nor the plugin
  serves (the README, a `docs/` page that isn't a guide in the `GUIDES`
  table of `dw/server/guides.py`, other repository prose), add the
  `docs-review` label in the same edit. The tester can't see those files,
  so a read-only reviewer checks them instead. A skill, template, guide,
  docstring or error message is served: no label.
- If the fix breaks the MCP interface (new required param, renamed tool,
  changed response shape), add the `breaking-change` label and say so
  explicitly: the tester's calls are written against the old shape.
- If the fix touches something basic enough that a future regression in it
  would be bad and easy to miss, propose a regression case in the same
  comment: which suite file it belongs in (`regression-suite-smoke.md` for
  fast/fundamental/general-purpose, `regression-suite-complete.md` for
  general-purpose but slower/edge-case-y,
  `regression-suite-model-specific.md` for tied-to-one-model,
  `regression-suite-security.md` for a fix that closed a boundary escape),
  and the behaviour to lock in (what a consumer must keep seeing, on what
  kind of input), not the call: the tester writes the call when it adds the
  case. Don't write it yourself: the suite files live in the harness repo, which you don't have
  checked out, and a case isn't confirmed behavior until the tester has run
  it over MCP — the tester adds it when it verifies. Most fixes are one-off
  and warrant no case.
- If a fix makes an *existing* case too expensive to keep running, or no
  longer meaningful, file that on the harness repo — `gh issue create
  --repo dkackman/harnest`, labeled `suite` + `status:needs-approval`,
  naming the case id and why — rather than asking the tester to drop it.

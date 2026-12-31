# Ticket protocol (the core of the design)

Moved from `CLAUDE.md`. Sections named "below" in this text now live in sibling files: Running → `running.md`, Tests → `tests.md`, Permissions → `permissions.md`, Ticket protocol → `ticket-protocol.md`, the component list → `components.md`.

Tickets are **GitHub Issues on `dkackman/diffusers-workflow`**, not entries in a file in this
repo. Both agents act on them with the `gh` CLI (`gh issue create` / `edit` / `comment` /
`close` / `list`). The invariants both role prompts and the status-board query depend on:

- **Which server's loop** (harnest#15): `backend:shared|cuda|mps` says what a bug is about
  and `target:lem|mini-ai` is the claim saying where it is deployed and verified;
  `lib/classify.jq` holds another server's GPU sessions at `wait`, and the server-free ones
  run in any slot ([second-server.md](second-server.md)). A claim follows the driven servers (Don,
  2026-12-05): when the holder of a `backend:shared` (or backend-less) issue's GPU session
  isn't driven by the loop, a driven server takes it and the driver moves the issue's own
  claim there (`target:<new>` plus `claim-moved`, with a comment), once; a tester that can't
  run it there hands it back to lem, and `claim-moved` keeps it waiting for lem.
- `owner` is a label, exactly one of `owner:implementer` / `owner:tester` /
  `owner:don` / `owner:lead` at a time — whoever's turn it is to act
  next. Swap it with `gh issue edit <n> --remove-label owner:X --add-label
  owner:Y`. An agent only touches issues carrying its own owner label and
  never edits another agent's issue beyond the label/comment that hands it
  off. An `idea`-labeled issue goes to `owner:lead`, whose design session
  makes it a feature, hands it to `owner:implementer` as one fix, or closes
  it. `lib/classify.jq` is the authoritative map from labels to the session
  that runs next.
- **A release freeze** (R14): while an open issue labeled `release` exists (owner:don, titled
  with the version), `lib/classify.jq` holds every agent queue at `wait` except issues
  labeled `release-blocker`, and the loop holds the tester's standing task
  (`release_freeze`). Closing the release issue lifts it.
  `scripts/loop.zsh stop` is the other freeze: the loop exits once its running sessions end
  (`logs/stop-after-cycle` stops lem alone, `logs/stop-after-cycle.mini-ai` mini-ai). **dw's stabilization freeze** (`docs/stabilization/FREEZE` on its `develop`, read by
  `lib/freeze.py`) stops features and lead builds and has `guard.py` refuse new surface and
  metric rises (the ratchet is on only during it, Don 2026-12-05); the hot zone outlives it, and the housekeeping hands back what it parked (roadmap "stage C").
- **Security holes are private** (R14 item 3). A finding where a boundary didn't hold
  goes to a draft GitHub security advisory via `scripts/file-advisory.sh`, never a public
  issue. That covers a gate, a path, a URL, a disclosure, or a destructive call without
  acknowledgement. Only Don and the repo's admins can see a draft. The script dedupes
  by summary, appending "seen again" rather than filing twice. The tester and regression
  agent may run it (`consumer_permission_flags` in `harness/session.py`), and so may the implementer
  (`$HARNEST_ROOT`), and `run-release.sh review` files its security findings the same
  way. `guard.py` refuses the `security` label on any issue from every agent. A
  security-level case that fails while its boundary held is an ordinary issue. The
  digest and the dashboard list open drafts. Nothing in the loop works them: Don hands
  each one out.
- **The owner label is the only signal.** A status addressed to Don (`needs-approval`,
  `plan-review`, or `needs-info` on an implementer's or lead's issue) is stale once he
  swaps the owner back. It never decides a queue, and the agent that receives the issue
  clears it. [your-moves.md](your-moves.md) lists Don's actions.
- Status flow: no status label ("open", ready for the implementer) → (implementer fixes and
  merges to `develop`; the driver deploys) → `status:fixed-pending-verify` → (tester re-runs repro over MCP) → close the
  issue as `completed` with `status:verified` added, or back to no status label / owner back to
  `owner:implementer`. `status:needs-info` is a question bounce. `wontfix` (GitHub's built-in
  label) is the implementer's call, reason in a comment, issue closed as `not planned`; the
  tester may reopen it once with new evidence, and a second `wontfix` is final. `duplicate`
  (GitHub's built-in label) closes an issue as `not planned` in favour of another, named in a
  comment (`duplicate of #NN`). `status:needs-approval` + `owner:don` parks an issue with the
  human — the implementer must use it for engine/syntax changes and anything breaking beyond a
  rename, after writing a proposal; neither agent touches a parked issue. The triage session
  (see below) applies the same label earlier and more cheaply, before any fix is built: when an
  issue's own text suggests the fix would add new engine or validation surface (a new
  task/command, a new `validate_workflow` rule, widening an existing task's argument matrix)
  where a narrow repro-only verify is likely to pass while untested edge cases underneath it
  don't, triage escalates it straight to `owner:don` + `status:needs-approval` with a `triage:
  escalate` comment, no proposal required at that point — for Don to assess and either approve,
  ask for a proposal, or route out of band. It is also where any
  issue filed by a GitHub login other than `TICKET_OWNER` (default `dkackman`) lands: both agents
  run as that login, so their own filings pass, but a third party filing on the public repo must
  not be picked up unattended. The loop's housekeeping (`park_external` in `harness/passes/housekeeping.py`) relabels such issues
  `owner:don` + `status:needs-approval` with an explanatory comment on every poll, and the
  implementer's triage repeats the check; only a human hands one back in. The implementer
  triages every issue for duplicates and fixes already on `develop`/`lem` before reproducing,
  checking both open and closed issues (`gh issue list --state all`) — a closed issue is still
  canonical for duplicate detection. But a closed issue carrying `status:verified` is a prior fix,
  not a standing "already handled" — if the repro still reproduces against current `develop`/`lem`,
  that's a regression, not a duplicate. A regression against a verified issue is a **new** issue
  labeled `regression` that references it (`regression of #NN`); nobody reopens the old one. The
  implementer fixes the new issue and never closes it as `duplicate`/`wontfix` on the strength of
  the old verification alone. (The tester's one reopen of a `wontfix` with new evidence is not a
  regression and stands.)
  Only the tester may close an issue as `completed` (`verified`), and only from a real MCP call.
  The one exception is a fix that changed only text neither the server nor the plugin serves
  (README, non-guide `docs/`): the implementer labels it `docs-review` at hand-off (or the
  tester does on meeting one it can't observe), `lib/classify.jq` routes it to
  `reviewer:docs`, and `harness/passes/reviewer.py` (`agents/reviewer/`, on the tester's
  model, read-only against a dw tree of its own at `origin/develop`) closes it as `completed` with
  `status:reviewed` — never `status:verified`, which `guard.py` refuses it — or bounces it.
  The tester stays source-blind: that is why this is a separate role, not a wider fence.
  A UI refactor with nothing to see from outside has the same exception (R20). Its ticket carries
  `ui-review` from the start and three lines in its body, each once:

  ```
  UI invariant: uploads and save-as-asset share one keep-both loop
  Check: no-match `KEEP_BOTH_TRIES *=` in `ui/src/lib/assets/uploads.ts` `ui/src/lib/gallery/**`
  After review: close
  ```

  `Check:` is one of: `` no-match `<perl regex>` in `<glob>`... `` (`!glob` leaves files out),
  `` types `<tsconfig>` ``, `` eslint `<rule>` in `<path>`... `` or `` metric `<name>` at most <n> ``. After the
  hand-off `reviewer:ui` closes it with `status:reviewed`, passes it on to the tester, or bounces it.
  It closes only when the ticket says `After review: close`, the check failed before the change and
  holds after it, every path it names still matches a file, and the ticket's commits touched nothing
  outside `ui/` but `docs/ARCHITECTURE.md`; a pass short of that goes to the tester. An `arch-review` on the same ticket comes first. A block it can't
  use goes to Don before anything is built, past the delegate (`delegate:passed`): the ticket's body is his to correct. A pass
  to the tester takes `ui-review` off, so if the tester then bounces the ticket, its next fix is not
  reviewed against the claim again.
  A verify, review or spec (`fixed-pending-verify`, `needs-spec`) with an open blocker waits
  for it, as a stage does (harnest#180). A verify where nothing failed but some cases can only
  run after another fix is incomplete, not a bounce: the tester links those issues as
  blockers and leaves the labels, so it doesn't count toward `IMPLEMENTER_PARK_AFTER`.
  That rule is about the ticket repo: on this repo the curator closes the suite requests it
  applies as `completed`.
- **Asking Don** (R15, `docs/superpowers/specs/2026-11-01-escalation-lanes.md`).
  A hand-off to `owner:don` ends with an ask block: the decision, its kind (`taste`,
  `default`, `spend`, `trust`, `loosen`, `scope`, `record`), the default, reversibility.
  Don, or his escalation delegate in a ruling (R19), approves a plan with
  `status:plan-approved`. (R15's batch lane, `lane:batch` and `scripts/approve-batch.sh`,
  was retired on 2026-12-04: the delegate rules on the plans it held.) `parked` on an `owner:lead` issue is a deferral. `classify.jq`
  holds it at `wait` until every issue it is blocked by has closed, then hands it to the
  lead to recheck its triggers. A parked `owner:don` issue is Don's, and the digest lists
  it under "Deferred".
- **Don's escalation delegate** (R19, `docs/superpowers/specs/2026-11-25-escalation-delegate.md`;
  on by default (`DELEGATE_IN_LOOP=0` turns it off)). A live ask with `owner:don` (`needs-approval`, `plan-review`,
  `needs-info`) goes to `delegate:rule` instead of Don (`classify.jq`), and a harnest `suite`
  escalation to `delegate:suite`. The delegate rules at the default, amends and rules
  (`Delegate changed:`), or passes it through (`delegate:passed`, with a recommendation); it
  passes through taste, trust, new public surface, spend over 2 h GPU or 20 GB, an unsettled
  loosening, his own earlier ruling, anything irreversible, hands on a server, and every
  harness change. It never takes another login's issue, an overruled one (`overrule:`), or one
  Don's own session touched within `DELEGATE_QUIET_HOURS`. Its ruling is Don's answer; a later
  `overrule:` comment is Don replacing it. It may add `status:plan-approved` (Don,
  2026-11-25), only through the guard's `delegate` role.
- Implementer commits reference the issue number (`fix(mcp): #42 - ...`), works on branches
  merged to `develop`, never `master`.
- Breaking MCP interface changes get the `breaking-change` label plus a comment, so the tester
  adjusts its calls rather than filing the change as a new bug.
- Agents never poll or sleep inside a session; "nothing to do" means exit and let the driver
  re-run them. The driver deploys to a server only between its GPU sessions, so a restart can't
  collide with tester calls.
- Tickets filed before 2026-09-12 lived in `mcp-feedback.md` / `mcp-feedback-archive.md` in this
  repo; the ones still active then were carried forward as fresh Issues (#69–#79), cited in
  their body as "migrated from T0xx" so old cross-references still resolve. Those files have
  since been removed — GitHub is the sole ticket history, including everything that predates
  the migration.

When editing either role prompt, keep the asymmetry intact: any change that gives the tester
code or box access, or lets the implementer self-verify, defeats the purpose of the setup.
The board (`lib/board.sh`, `lib/classify.jq`) reads the labels, so keep
the `owner:*` / `status:*` label prefixes if you change the label scheme.

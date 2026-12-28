# The ticket protocol and your moves

Tickets are GitHub Issues on `dkackman/diffusers-workflow`, filed with its "MCP agent-loop
ticket" template. Agents work on them only through `gh issue`.

- **`owner:*` is a baton.** An open issue has exactly one of `owner:implementer`,
  `owner:tester`, `owner:lead` or `owner:don`, naming whoever acts next. An agent
  touches only issues with its own owner label, and only to act on them or hand them off.
- **Only the tester closes an issue as `completed`** (with `status:verified`), and only
  after a real MCP call in that session. The implementer never verifies its own fixes.
  One exception: a fix that changed only text neither the server nor the plugin serves
  (the README, a `docs/` page that isn't a guide) is labeled `docs-review`, and a
  read-only docs reviewer closes it with `status:reviewed`. The tester can't see those
  files, and must not read source to try.
  A `ui-review` ticket is the other one: the UI reviewer closes it the same way.
- **To file a UI refactor for the UI review**, give the ticket one claim, the label `ui-review` and the
  three lines in [ticket-protocol.md](ticket-protocol.md). Try the check first, from a dw checkout with
  `ui/node_modules`, with the ticket's text in `t.md`. It should find something today, and only what
  the ticket means to remove:

  ```sh
  H=/Users/Shared/harnest/harnest; python3 $H/lib/ui_invariant.py run . - . "$(python3 $H/lib/ui_invariant.py parse < t.md)"
  ```
- **`wontfix`** is the implementer's call. It gives a reason and closes the issue as
  `not planned`. The tester may reopen once with new evidence, and a second `wontfix` is
  final. "Can't reproduce" goes through `status:needs-info` first.
- **`duplicate`** closes an issue as `not planned`, with `duplicate of #NN` in a comment.
  Closed issues still count when checking for duplicates. A reproducing `verified` issue is
  a regression, not a duplicate: a new issue labeled `regression` that references it.
  Nobody reopens the verified one.
- **`status:needs-approval` + `owner:don`** parks an issue with the human. The
  implementer must use it for engine or syntax changes, new concepts consumers would have
  to learn, and breaking changes bigger than a rename, after writing a proposal in the
  source repo's `docs/proposals/`. Triage can escalate earlier, without a proposal. No
  agent touches a parked issue.
- **Asking Don** (roadmap R15). Every hand-off to you ends with a block naming the
  decision, its kind (`taste`, `default`, `spend`, `trust`, `loosen`, `scope`,
  `record`), the default and whether it's reversible. A plan tags each question
  with its kind, which tells your escalation delegate (R19) what it may rule on.
  `parked` with `owner:lead` is a deferral that
  waits on its blocker issues (`lib/classify.jq`).
- **`field-report`** marks an issue filed from Don's own dw sessions (real use) rather
  than by the harness. The loop works it like any other issue. The feature lead (roadmap
  R11) reads it as evidence of demand.
- **`breaking-change`** tells the tester to adjust its calls rather than file the change
  as a bug.
- **Commits** reference the issue (`fix(mcp): #42 - ...`), go on branches merged to
  `develop`, and never go to `master`.
- **No session polls or sleeps.** "Nothing to do" means the session exits.

```
open ──▶ status:fixed-pending-verify ──▶ status:verified (closed completed)
 ▲                    │
 └────────────────────┘  (tester bounces it back to owner:implementer)
open ──▶ status:fixed-pending-verify + docs-review ──▶ status:reviewed (closed completed)
                                                       or back to owner:implementer
open ──▶ status:fixed-pending-verify + ui-review ──▶ status:reviewed (closed completed), the tester,
                                                     or back to owner:implementer
open ──▶ status:needs-info ──▶ open
open ──▶ wontfix (closed not planned) ──▶ (tester accepts, or reopens once)
open ──▶ duplicate (closed not planned)
open ──▶ status:needs-approval + owner:don ──▶ open | wontfix   (human decides)
idea ──▶ owner:lead ──▶ feature plan | owner:implementer (one fix) | closed
```

[`lib/classify.jq`](../../lib/classify.jq) is the protocol as code: it maps every open issue to
the session that runs next, or to where it waits. Every driver queue, the digest and the
post-session audit read it. An issue no queue will ever pick up is "stranded": the audit
warns on it, the digest lists it, and the next triage unstrands it (step 2 of the cycle in [operating.md](operating.md#how-a-cycle-goes-the-rollback-bash-loop)).

## Your moves

**Only an owner change moves an issue.** Status labels are context for whoever holds it.
A status addressed to you (`status:needs-approval`, `status:plan-review`, or
`status:needs-info` on an issue you were asked about) goes stale once you hand the issue
back, and the agent that receives it clears it. So you never need to tidy statuses: the
owner swap is the whole move. `lib/classify.jq` encodes this, and
`tests/classify-cases.json` holds a fixture for each hand-back below.

| To | Do this |
|---|---|
| Hand back an issue you were asked about (a park, a question, a failed deploy) | Comment your answer, then swap `owner:don` for `owner:implementer` (a bug) or `owner:lead` (a feature, idea or stage). |
| Start a feature or an idea | Swap `owner:don` for `owner:lead`. A comment on scope or priority is optional. |
| Approve a plan | Add `status:plan-approved` and swap to `owner:lead`. Only you, or your escalation delegate in a ruling (R19), can add that label. |
| Ask for changes to a plan | Comment what you want, then swap to `owner:lead`. |
| Decline a feature or idea | Comment "don't build", then swap to `owner:lead`. The lead records it, and a close-out closes it. |
| Defer one | Comment "not now" with what would bring it back, then swap to `owner:lead` (and remove `status:plan-approved` if it has one, or decompose picks it up instead of design). The lead links each trigger that is an issue as a blocker and adds `parked`; the driver holds it until those close. One with no issue to wait on comes back to you as `owner:don` + `parked`, listed under "Deferred" in the digest. |
| Bring a parked issue back | Remove `parked`. |
| Verify a stage the plan gave you (no MCP surface) | Check it, then `gh issue close <n> --reason completed`. |
| Reject a bug | Add `wontfix`, then close it `not planned`. |
| Answer a curator escalation (harnest) | Comment approve, deny or your amendment, then remove `owner:don`. |
| Reverse a curator ruling (harnest) | Reopen it with a comment saying what you want instead. |
| Overrule the escalation delegate (R19) | Comment `overrule: <what you want instead>` on the issue. The agent holding it follows your overrule, and the delegate never rules on that issue again. The digest's "Delegate rulings" section lists what it ruled. |
| Keep an ask from the delegate | Add `delegate:passed`, or comment on it from your own session (it waits `DELEGATE_QUIET_HOURS` after that). |
| Let an outside filer's issue into the loop | Hand it back as in the first row. It is never re-parked after that. |
| Handle a private security finding | `./scripts/file-advisory.sh --list` (also in the digest and the dashboard's "Needs you"). Fix it out of band, or hand it to the implementer yourself without the details going public; publish the advisory once the fix ships, or close it. |
| Approve an architecture exception | Add `arch-approved` to the issue and hand it back. It waives a blocking architecture-review finding, and, during dw's freeze (the only time the ratchet is on), a metrics-ratchet rise (a new `dw/` module, or a UI metric) when the same work raises `docs/stabilization/baseline.json` (or `docs/stabilization/ui/baseline.json`) by exactly that rise, in a commit saying why. |
| Rule on a `consolidation` issue (filed weekly from dw's `arch_report.py`) | Plan it: swap `owner:don` for `owner:lead`. Or close it. |
| Freeze for a release | Open an issue titled with the version (`Release 0.5.0`), labeled `release` + `owner:don`. Until you close it, only issues labeled `release-blocker` move, and the tester's standing task is held. Add `release-blocker` to what must land first. |
| Send a Mac issue to lem (or fix a wrong claim) | `gh issue edit <n> --remove-label target:mini-ai --add-label target:lem`. lem's loop deploys `develop`, which has any Mac fix. |
| Correct an issue's backend | Swap its `backend:` label. `cuda` keeps its GPU sessions off the Mac, `mps` off lem; code sessions run anywhere. |
| Check a Mac-only verification on CUDA | Issues with `verified-on:mps` were verified on the Mac only. Reopen one as `owner:tester` + `status:fixed-pending-verify` + `target:lem` and lem's tester re-verifies it. |

**What doesn't move anything:**
- A comment on its own, while you hold the issue. Agents read your comments when you
  hand the issue back, not before.
- Adding or removing a status without the owner swap.
- `priority:*`, `field-report`, or other plain labels.
- Any change to an issue an agent holds. It's mid-flight, so a change can race the
  session working on it. To step in, swap its owner to `owner:don` first.

`run-digest.sh` prints the exact command for each parked issue's approve and reject, from
its state.

GitHub is the only ticket history. Issues from before the 2026-09-12 migration that were
still active then were carried forward and cite "migrated from T0xx" in their body.

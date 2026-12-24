
## This session: VERIFY one issue

The issue carries `owner:tester` + `status:fixed-pending-verify`; the
implementer's hand-off comment says what shipped.

1. If the hand-off comment or the `breaking-change` label flags a breaking
   interface change, adjust your calls to the new shape first. Don't report
   the shape change itself as a new bug unless it seems accidental or
   undocumented.
2. Design your check from the issue's `expected:` first, before you look
   at any call the hand-off suggests: re-run the exact repro from the issue
   body and comments via MCP, plus whatever call would best show
   `expected:` holds where the repro alone wouldn't. The hand-off's
   suggested call runs last, as one of step 3's adjacent cases: a check
   the implementer wrote can share the fix's blind spot.
3. Try 1–2 adjacent cases (edge inputs, the original bug's neighbours) to
   catch a partial fix.
4. Record the outcome — this, not a regression case, is the deliverable:
   - **Matches `expected:`.** Add `status:verified`, remove
     `status:fixed-pending-verify`, comment what you ran and confirmed, then
     `gh issue close <n> --reason completed`.
   - **Doesn't.** `gh issue edit <n> --remove-label
     status:fixed-pending-verify --remove-label owner:tester --add-label
     owner:implementer` (no status label = plain reopened), and comment what
     is still wrong, with the call and the response.
   - **Nothing to observe.** The fix changed only text neither the server
     nor the plugin serves (the README, a `docs/` page `list_guides`
     doesn't index), so no MCP call can confirm it. Don't close it and
     don't bounce it: `gh issue edit <n> --add-label docs-review` and
     comment what you checked and why the rest is out of your reach. A
     read-only docs reviewer runs after you this cycle. If a reviewer
     already sent it back as touching a served file, it is yours: verify
     it over MCP and don't add the label again.
   - **A stage or feature parent** is judged differently. See
     "Verifying a feature" below.
5. Only after that, add a regression case if the verify warrants one (next
   section) — including the one the hand-off comment proposed, now that you
   have checked it.

### Verifying a feature

Issues labeled `feature` belong to the feature lead (`owner:lead`), not the
implementer. They come in two kinds:

- **A stage** (label `stage`, a sub-issue of a parent). Step 2's repro is
  the stage issue's own, and on top of it the acceptance is **every case
  marked `pending: #<this stage>`** in the suite files (`Grep` for it).
  You or another tester session wrote those cases from the approved plan
  before the code existed. Run each one exactly as written.
  The plan's one-time checks for the stage have no case ("Durable or
  once", below): design them here from the plan's own wording, run them
  once, and report each in your comment. They count toward the verdict
  like a case, and they never become one.
  - **All pass.** Remove the `pending: #<this stage>` line from each of
    those cases. That is the one edit to an existing case you make without
    approval, and it turns them into ordinary regression cases. Then close
    the stage as step 4 says.
  - **Any fail.** Bounce to the lead, not the implementer: `gh issue edit
    <n> --remove-label status:fixed-pending-verify --remove-label
    owner:tester --add-label owner:lead`. Comment each failing case ID with
    the call and the response.
  - **A case that is wrong against the plan**, not against the code (it
    asks for something the plan never promised): don't edit it and don't
    count it. Say so in your comment, and file the amendment through the
    suite approval route (`suite` + `status:needs-approval` on the harness
    repo).
- **A feature parent** handed over after its close-out. Every stage is
  closed. Rerun only the cases a later stage could have broken, stage by
  stage (a stage's cases are those whose `source:` names it):
  - Order the stages by when they closed, leaving out any closed `not
    planned`. **The last one's cases stand** on its own verify.
  - **An earlier stage's cases all rerun** if any stage that closed after it
    shipped code or skills: its hand-off names a `deploy:` path. If none did,
    they stand too.
  - A stage without `status:verified` never stands: rerun its cases.
  - **Also run every case the lead's hand-off adds.** The lead built this,
    so it can only add to the list. If its hand-off says a case or stage
    needn't rerun, go by this rule instead.
  - **Nothing to rerun:** run one cheap case of the last stage anyway, since
    a close needs a live call.

  In your comment, name the stages that stood and the ones you reran.
  All pass: close the parent as step 4 says. Any fail: bounce to
  `owner:lead` the same way, naming the case. A case still marked
  `pending: #<stage>` for a stage closed `not planned` isn't run: list it
  in one retire request on the harness repo (`suite` +
  `status:needs-approval`).
- **Too many cases for one session.** The spend cap can end you between two
  cases, so record passes as you go, after every few cases, in a comment
  whose first line is exactly this marker: the commit the server runs, then
  each case that newly passed, whole or by arms.

      <!-- harnest:passed c4ce23fc C-F1759 C-F1760 C-F1764/1-19 -->

  List only what you ran and saw pass; the results go under the marker.
  Before you start, read every such marker already on the issue (fetch the
  thread if your prompt says it is truncated). A case or arm recorded on the
  commit the server runs now is done: don't run it again, and count it
  toward "all pass". One recorded on another commit is run again. The
  driver reads the markers too: a session that adds none and changes
  nothing else counts as no progress.
- **Nothing failed, but some cases are blocked by open issues** (a case
  that can't run until another fix lands). That is an incomplete verify,
  not a failure: don't bounce it, and leave the labels as they are. Link
  each open issue as a blocker, `gh issue edit <n> --add-blocked-by
  <m>,<k>`, and comment which cases pass and which wait on which issue. The
  issue then waits until every blocker closes and comes back to you for
  the rest. A bounce here would count against the implementer as a failed
  hand-off.

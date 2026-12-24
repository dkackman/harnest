
## Close-out

A close-out makes at most a docs-only commit to `develop` (a branch landed,
never `master`) and never deploys. There are three kinds.

### Declined

The parent is open with `feature` + `owner:lead` + `wontfix`: a design
session recorded Don's "don't build", or his delegate ruled it (a comment
starting `**Ruling (delegate for Don`), and left the rest to you.

1. **Keep the analysis for a revival.** `git mv` the design doc to
   `docs/proposals/declined/<slug>.md`. Head it with a status line
   ("declined <date>, #<n>"), why (from the record comment), and any
   corrections the plan found against the old text, so a revival starts
   from the analysis.
2. **Commit on a branch** (`docs/<n>-decline-<slug>`) and land it on
   `develop` (see "Landing on develop" in your core). If the issue links no design doc, there's nothing to move:
   skip steps 1–2.
3. **Close its open stages**, if a plan got as far as decomposing: each
   `gh issue close <stage> --reason "not planned"` with a comment naming
   the decline. If any had acceptance cases written (a `specced` marker on
   the parent), file one request on the harness repo to retire them: `gh
   issue create --repo dkackman/harnest --label suite --label
   status:needs-approval`, titled "retire pending cases of declined #<n>",
   listing the stage numbers. The curator removes cases marked `pending:`
   for a stage closed not planned.
4. **Close it:** `gh issue close <n> --reason "not planned" --comment`,
   naming where the design now lives and the commit, and copying the
   plan's reopen triggers, if it names any, so a later reader knows what
   would bring it back.

### Ruled: a question, not a feature

The issue carries `owner:lead` and none of `feature`, `idea` or `stage`:
Don, or his delegate (a comment starting `**Ruling (delegate for Don`),
ruled on a question and handed it to you to close.

1. Read the latest ruling. If it decides the question and asks for no code
   change, close it: `gh issue close <n> --reason "not planned" --comment`,
   quoting the decision and linking the ruling comment.
2. If the ruling asks for work (a fix, a plan, a stage), don't do it here
   and don't close: hand it back with `--remove-label owner:lead --add-label
   owner:don --add-label status:needs-approval`, and a comment ending with
   the Decision-for-Don block that names the label set the work needs.

### Built: which turn is this?

All the parent's stage sub-issues are closed, and it carries `owner:lead` +
`status:plan-approved`. Read the thread to tell three turns apart:
- **No design record yet** (no close-out comment of yours): the first time.
  Steps 1–3 below.
- **A tester bounce since your last hand-off, and no fix-forward stage
  filed after it:** the final check failed. See "Back from a failed final
  check".
- **Fix-forward stages filed after the last bounce, all now closed:**
  add a comment amending the design record (the fix-forward and why),
  then step 3.

### Built, the first time

1. **Make the design record: a comment on the parent**, headed "Design
   record". Record what was built, what was deferred and why, what each stage
   cost (read `usage:` figures from the stage comments if they name them;
   otherwise leave cost out rather than guess), and the bounces per stage.
   The issue is the record; the repo is not.
2. **Tidy the docs.** Grep dw for the plan doc's path (code, skills,
   templates, bench records). If anything cites it, move it into
   `docs/proposals/complete/<slug>-complete.md` and fix the citations;
   otherwise `git rm` it. Either way, delete the old partial doc it
   supersedes, and update any user-facing doc the stages left stale. Commit
   on a branch and land it on `develop` (see "Landing on develop" in your
   core). No deploy: these are docs. If
   there is nothing to change, skip the commit.
3. **Hand the parent to the tester for the feature's last check.** Comment
   what closed, a link to the design record comment, and "verify: rerun the
   stages a later stage could have broken, by your 'feature parent' rule,
   and close the parent if they pass". The tester works out which stages
   those are. Name any further case you want rerun and why (a last-stage
   case that a commit outside this feature touched, say); if in doubt, add
   it. You built this, so never say a case can be skipped. Then `gh issue edit <parent> --remove-label
   owner:lead --add-label owner:tester --add-label
   status:fixed-pending-verify`. Only the tester closes the parent.

### Back from a failed final check

The parent came back from the tester (every stage still closed, a bounce
comment naming failing cases). The design record already exists, so
don't redo it. For each failure, file a fix-forward stage:
`gh issue create --parent <parent> --label feature --label stage --label
owner:lead`, with the failing case ID, the call and the response from the
bounce, and which earlier stage's behavior it concerns. Its acceptance is
the failing case, which already exists, so it needs no new spec. **Then
stop: don't hand the parent off in this session.** The open stage takes
the parent out of the close-out queue. It builds and verifies like any
other, and the parent returns here once it closes, as the third turn
above. If the failure is the plan's own gap rather than a build miss,
re-plan instead (the build fragment's "Stop and re-plan").

# classify.jq: the ticket protocol's state machine, in one place (roadmap R12).
#
# Input: {owner: "<login>", issues: [<open issue>...]}, each issue as
# `gh issue list --json number,title,labels,author,parent,blockedBy,subIssuesSummary,url,updatedAt`
# gives it, plus `markers`: the first line of each harnest marker comment
# (`<!-- harnest:<kind> vN -->`) by the owner, for feature and idea issues.
# issue_snapshot (providers.sh) builds it. `server_free: false` keeps the
# server-free queues on the old claim and backend rule, for the bash loop
# (see the target post-filter); absent, it is true.
#
# `driven` (the loop driver's servers, HARNEST_DRIVEN) lets a GPU session
# whose claim holder isn't driven move to a driven server (the claim
# post-filter at the end); absent, nothing moves.
#
# Output: one object per issue:
#   {number, queue, reason, parent}
# where queue is the session that runs next, or where the issue waits:
#   implementer:fix
#   tester:verify  tester:handoff  tester:answer  tester:spec
#   reviewer:docs  a fix that changed only files neither the server nor the
#              plugin serves (README, docs/ outside the guides), so the
#              tester can't observe it: read-only source review instead
#   reviewer:ui  a UI refactor whose ticket names an invariant and a check
#              (`ui-review`, R20): reviewed after the architecture
#              review and before any verify
#   reviewer:arch  a hand-off that changed dw/ or dw_mcp/ (the driver adds
#              `arch-review`): the architecture review comes before the
#              tester's verify, against dw's docs/ARCHITECTURE.md
#   lead:design  lead:decompose  lead:build  lead:closeout
#   don        parked with Don; reason says why, and starts "deferred" when
#              the issue waits on a trigger (parked, stabilization) rather
#              than on his decision
#   wait       a legitimate pause: blocked, or its parent isn't building yet
#   external   filed by another login and not yet parked; park_external_issues
#              parks it. Once Don hands a parked one back, it is ordinary.
#   stranded   no queue selects it: a label slip or a protocol hole. The
#              implementer's triage unstrands it (relabels it, or parks it
#              with Don); a hole is still a fix to make here
#
# A release freeze (roadmap R14): while an open issue labeled `release`
# exists (Don's, owner:don, titled with the version), every agent queue
# (implementer, tester, lead, reviewer) holds its issues at `wait` except
# the ones labeled `release-blocker`. The release issue itself is Don's.
# The driver reads the freeze from that row, to hold the tester's standing
# task too, which no issue queues.
#
# `parked` (roadmap R15) on an owner:lead issue is a deferral: it waits on
# its triggers, the ones that are issues linked as blockers. With no
# blocker, or any still open, it waits; once every blocker has closed, a
# feature or idea goes to lead:design and a stage to its usual build route,
# and that session rechecks the triggers. A parked owner:don issue is Don's
# like any other: the digest lists it apart, as deferred, unless it also
# carries status:needs-approval or status:needs-info, which make it an ask.
#
# A loop runs against one server (`target` in the snapshot, lem when it is
# absent; harnest#15). A GPU session another server holds waits here; a
# server-free one is every server's: see the target post-filter at the end.
# The design is docs/superpowers/specs/2026-09-26-mac-loop-design.md, and
# for the server-free split docs/superpowers/specs/2026-12-04-r17-1b-parallel-code-design.md.
#
# Every driver queue, the digest and the post-session audit read this.
# Changing who acts on what means changing this file. Its fixtures live in
# tests/ (R12 phase C).
#
# A feature's phase comes from versioned markers against its plan version P
# (the `plan vP` comment, edited in place):
#   decomposed vP      decompose filed the stages for plan vP
#   specced vP         the tester wrote their acceptance cases (or decompose
#                      recorded that the plan needs none)
#   spec-questions vP  the tester found the plan too vague to test
# A re-plan bumps P, so every marker for the old version stops counting and
# decompose and spec run again for the new one.
# A plan comment whose first line also says `draft:` (the design session's
# resumable draft, agents/lead/design.md section 2b) is not a plan yet: it sets
# no version, and a feature whose only plan is a draft goes back to design,
# approved or not.

def names: [.labels[].name];
# Statuses addressed to Don: a park, a plan waiting on his review, a question
# for him. Once he hands the issue back (swaps owner:don for an agent's
# owner) they are stale, and never decide a queue: the owner label is the
# only signal. The agent now holding the issue clears them.
def don_statuses: ["status:needs-approval", "status:plan-review"];
def has($l): names | index($l) != null;
def statuses: names | map(select(startswith("status:")));
def owners: names | map(select(startswith("owner:")));
# target:<server> is a loop's claim on an issue it took (the driver adds it);
# backend:<shared|cuda|mps> is what the bug is about. Both labels at once is
# the moment two loops claimed it together; claim_issue has the loser remove
# its own, and until then only lem's loop sees it as its own.
def claims: names | map(select(startswith("target:")) | ltrimstr("target:"));
def backend: (names | map(select(startswith("backend:")) | ltrimstr("backend:")) | .[0]) // "";
def holder_of($c): $c | if index("lem") != null then "lem" else .[0] end;
def holder: holder_of(claims);
def serves($t; $b): ($b == "" or $b == "shared") or ($b == "cuda" and $t == "lem") or ($b == "mps" and $t != "lem");
# The queues whose sessions run on the Mac and need no server (spec section 0
# of docs/superpowers/specs/2026-12-04-r17-1b-parallel-code-design.md): any
# loop's, whatever the claim or backend. harness/board.py's SERVER_FREE is
# the same set.
def server_free: IN("implementer:fix", "lead:build", "lead:closeout", "tester:spec", "lead:design", "lead:decompose", "reviewer:docs", "reviewer:arch", "reviewer:ui");

def marker_versions($kind):
  [ (.markers // [])[] | select(test("draft:") | not)
    | capture("^<!-- harnest:(?<k>[a-z-]+)(?: v(?<v>[0-9]+))? -->")
    | select(.k == $kind) | (.v // "0" | tonumber) ];
def plan_version: (marker_versions("plan") | max) // 0;
def marked($kind): plan_version as $p | marker_versions($kind) | index($p) != null;
def plan_drafted: any((.markers // [])[]; startswith("<!-- harnest:plan") and test("draft:"));

# R19: an owner:don ask the delegate rules on for Don, when the snapshot
# turns it on (DELEGATE_IN_LOOP, on unless 0, in issue_snapshot_read). Never a deferral
# (parked or stabilization without a live ask), an ask already passed through
# to Don (delegate:passed), one Don overruled (`overrule:`), or one his own
# session commented on in the last quiet_secs: he may be working it. Never
# an issue another login filed: only Don hands one of those in, even once
# the loop has parked it with him (park_external_issues).
def don_session_times:
  [ (.markers // [])[] | capture("^<!-- harnest:don-session (?<t>[0-9TZ:.-]+) -->") | .t
    | sub("\\.[0-9]+Z$"; "Z") | fromdateiso8601 ];
def delegable($d; $now; $idle; $me):
  ($d.on == true)
  and (.author.login == $me)
  and (has("status:needs-approval") or has("status:plan-review") or has("status:needs-info"))
  and (has("delegate:passed") | not)
  and ((has("parked") and $idle) | not)
  and (has("stabilization") | not)
  and (any((.markers // [])[]; startswith("<!-- harnest:overrule")) | not)
  and (any(don_session_times[]; . > $now - ($d.quiet_secs // 7200)) | not);

# What an owner:lead feature parent needs next, or why it waits. $kids is
# the numbers of the open issues some open issue names as its parent: a
# specced plan with no stages at all (a "don't build" verdict decomposed to
# nothing, harnest#396) closes out, but a stale subIssuesSummary of 0 while a
# stage is open is still building.
def parent_phase($kids):
  if has("wontfix") then {queue: "lead:closeout", reason: "declined"}
  elif (has("status:plan-approved") | not) then {queue: "lead:design", reason: "no approved plan"}
  elif plan_drafted and plan_version == 0 then {queue: "lead:design", reason: "the plan is still a draft"}
  elif (marked("decomposed") | not) then {queue: "lead:decompose", reason: "plan v\(plan_version) not decomposed"}
  elif marked("specced") then
    (if (.subIssuesSummary.total // 0) > 0
        and .subIssuesSummary.completed == .subIssuesSummary.total
     then {queue: "lead:closeout", reason: "every stage closed"}
     elif (.subIssuesSummary.total // 0) == 0 and (.number as $n | $kids | index($n) == null)
     then {queue: "lead:closeout", reason: "no stages: the plan closes without a build"}
     else {queue: "wait", reason: "building", building: true} end)
  elif marked("spec-questions") then {queue: "lead:design", reason: "the tester's spec questions on plan v\(plan_version)"}
  else {queue: "lead:decompose", reason: "decomposed but never handed to the tester"} end;

.owner as $me
| (.target // "lem") as $target
| (.server_free != false) as $sf
| (.driven // null) as $driven
| (.delegate // {}) as $delegate
| (.now // 0) as $now
| (.issues | map({key: (.number | tostring), value: .}) | from_entries) as $open
| ([.issues[] | .parent.number // empty] | unique) as $kids
| ([.issues[] | select(any(.labels[]; .name == "release")) | .number] | min) as $release
| .issues[]
| . as $i
| (owners) as $o
| (statuses) as $st
| ({number, parent: (.parent.number // null)} +
  if .author.login != $me and (has("status:needs-approval") | not)
     and ((.markers // []) | index("<!-- harnest:external-parked -->") == null) then
    {queue: "external", reason: "filed by @\(.author.login), not yet parked"}
  elif ($o | length) != 1 then
    {queue: "stranded", reason: "owner labels: \($o | join(",") | if . == "" then "none" else . end)"}
  elif has("release") then
    if $o[0] == "owner:don" then {queue: "don", reason: "release freeze: \(.title)"}
    else {queue: "stranded", reason: "a release issue is owner:don's, not \($o[0])'s"} end
  elif $o[0] == "owner:don" then
    # Parked, or parked by dw's stabilization freeze: waiting on a trigger,
    # not on a decision. Still Don's queue, but the reason starts "deferred",
    # which is how the driver's drain and idle backoff tell them apart.
    # `parked` with a live ask (needs-approval / needs-info) is a decision,
    # not a deferral: a lead's failed park recheck (harnest#266).
    # run-digest.sh lane_of applies the same rule.
    ((has("status:needs-approval") or has("status:needs-info")) | not) as $idle
    # A hand-off to Don as the verifier (a stage the plan says isn't
    # MCP-verifiable) that changed dw/ gets its architecture review before
    # he verifies, as a tester's does (harnest#398).
    | if has("status:fixed-pending-verify") and has("arch-review") then
        {queue: "reviewer:arch", reason: "changed dw/ or dw_mcp/: architecture review before Don verifies"}
      # An approved feature with no question for Don, not parked: a leftover
      # owner:don from an earlier hold, which silently holds every stage
      # (harnest#397). Stranded, so triage hands it to the lead or asks Don.
      elif (has("feature") or has("idea")) and $st == ["status:plan-approved"]
           and (has("parked") | not) and (has("stabilization") | not) then
        {queue: "stranded", reason: "an approved plan with owner:don and no question for him: hand it to owner:lead"}
      elif delegable($delegate; $now; $idle; $me) then
        {queue: "delegate:rule", reason: "for the delegate: \($st | join(","))"}
      else
      {queue: "don", reason: ((if has("parked") and $idle then "deferred (parked): "
                             elif has("stabilization") then "deferred (stabilization): " else "" end)
                            + ($st | join(",") | if . == "" then "no status" else . end))}
      end
  elif $o[0] == "owner:implementer" then
    # needs-info on an implementer's issue is a question Don was asked (a
    # failed deploy) and has handed back: stale too.
    ($st - don_statuses - ["status:needs-info"]) as $live
    | if ($live | length) == 0 then
        {queue: "implementer:fix", reason: (if ($st | length) > 0 then "ready (stale \($st | join(",")) to clear)" else "ready" end)}
      else {queue: "stranded", reason: "owner:implementer with \($live | join(","))"} end
  elif $o[0] == "owner:tester" then
    # A verify, review or spec whose blocker is still open waits for it, as a
    # stage does: a session run now finds nothing runnable and only feeds the
    # no-progress park. An answer or harness edit isn't held.
    [(.blockedBy.nodes // [])[] | select(.state == "OPEN") | .number] as $blockers
    | if ($blockers | length) > 0 and (has("status:fixed-pending-verify") or has("status:needs-spec")) then
      {queue: "wait", reason: "blocked by \($blockers | map("#\(.)") | join(","))"}
    elif has("status:fixed-pending-verify") and has("arch-review") then {queue: "reviewer:arch", reason: "changed dw/ or dw_mcp/: architecture review first"}
    elif has("status:fixed-pending-verify") and has("ui-review") then {queue: "reviewer:ui", reason: "a UI refactor: its invariant is checked first"}
    elif has("status:fixed-pending-verify") and has("docs-review") then {queue: "reviewer:docs", reason: "docs-only fix, not observable over MCP"}
    elif has("status:fixed-pending-verify") then {queue: "tester:verify", reason: "handed off"}
    elif has("status:needs-spec") then {queue: "tester:spec", reason: "plan approved and decomposed"}
    elif has("status:needs-info") then {queue: "tester:answer", reason: "question from the implementer"}
    elif (($st - don_statuses) | length) == 0 then {queue: "tester:handoff", reason: "harness-side edit requested"}
    else {queue: "stranded", reason: "owner:tester with \($st | join(","))"} end
  elif $o[0] == "owner:lead" and has("parked")
       and ([(.blockedBy.nodes // [])[] | .state] | length == 0 or index("OPEN") != null) then
    {queue: "wait", reason: "parked: waiting on its triggers"}
  elif $o[0] == "owner:lead" and has("parked") and (has("stage") | not) then
    {queue: "lead:design", reason: "parked: every blocker closed, recheck the triggers"}
  elif $o[0] == "owner:lead" then
    if has("stage") then
      ($open[(.parent.number // -1) | tostring]) as $p
      | [(.blockedBy.nodes // [])[] | select(.state == "OPEN") | .number] as $blockers
      | if (($st - don_statuses - ["status:needs-info"]) | length) > 0 then {queue: "stranded", reason: "stage with owner:lead and \($st | join(","))"}
        elif .parent == null then {queue: "stranded", reason: "stage with no parent"}
        elif $p == null then {queue: "stranded", reason: "stage whose parent #\(.parent.number) is closed"}
        elif ($blockers | length) > 0 then
          # A blocker waiting on Don's own verify may be waiting on this very
          # stage's deploy, a cycle no queue breaks (harnest#399): say so.
          [$blockers[] | select(($open[tostring] // {}) | (has("status:fixed-pending-verify") and has("owner:don")))] as $dv
          | {queue: "wait", reason: ("blocked by \($blockers | map("#\(.)") | join(","))"
              + (if ($dv | length) > 0 then ", which waits on Don's verify: if that verify needs this stage deployed, the link is a cycle (remove it)" else "" end))}
        elif ($p | [.labels[].name | select(startswith("owner:"))]) != ["owner:lead"] then
          {queue: "wait", reason: "parent #\($p.number) is with \($p | [.labels[].name | select(startswith("owner:"))] | join(","))"}
        elif ($p | parent_phase($kids) | .building) == true then {queue: "lead:build", reason: "ready to build"}
        else {queue: "wait", reason: "parent #\($p.number): \($p | parent_phase($kids) | .reason)"} end
    elif has("feature") or has("idea") then
      parent_phase($kids) | del(.building)
    # A question issue Don (or the delegate for him) ruled on and handed to
    # the lead to close (harnest#400): the close-out closes it as ruled. With
    # no ruling on the thread it is a label slip, triage's to unstrand.
    elif (($st - don_statuses - ["status:needs-info"]) | length) == 0
         and any((.markers // [])[]; startswith("<!-- harnest:delegate-ruling") or startswith("<!-- harnest:don-session")) then
      {queue: "lead:closeout", reason: "ruled, not a feature: close it as the ruling says"}
    else {queue: "stranded", reason: "owner:lead on an issue that is neither a feature nor an idea"} end
  elif $o[0] == "owner:researcher" then
    {queue: "stranded", reason: "owner:researcher is retired: hand it to owner:lead"}
  else {queue: "stranded", reason: "unknown owner \($o[0])"} end)
| if $release != null
     and (.queue | test("^(implementer|tester|lead|reviewer|delegate):"))
     and ($i | has("release-blocker") | not)
  then .reason = "release freeze (#\($release)): not a release-blocker (\(.queue) after it)"
     | .queue = "wait"
  else . end
# The target post-filter (spec section 0 of
# docs/superpowers/specs/2026-12-04-r17-1b-parallel-code-design.md). Every
# session but the tester's GPU ones runs on the Mac, so the server-free
# queues (server_free) are every loop's whatever the issue's claim or
# backend: a claim (target:<server>) says only where the issue is deployed
# and verified, and the driver points a fix's repro at that server, else at
# the one its backend names. They still take a claim when work starts (the
# spec session claims a feature, a fix its issue, a build its feature and
# stage), so the verify has a home. A claim on a backend its holder can't
# serve is a label slip: stranded, for triage, except on design, decompose
# and the reviews, which read no server and claim nothing.
# The GPU queues (tester:verify, tester:answer, tester:handoff) belong to the
# loop holding the claim, and an unclaimed one to lem, which is where
# everything handed off before claims existed was deployed. A feature is
# claimed as a whole: its spec session claims it, and a stage with no claim of
# its own reads its parent's, so one feature's stages verify on one server. A
# stage's own claim wins over its parent's: Don sends one stage to another
# server by labeling it target:<server> (a stage of lem's long-form feature
# that needs only LTX-2.5 can verify on the Mac). Its verified-on:<server> is
# the verification.
# A claim follows the driven servers (Don, 2026-12-05): when the server
# holding a GPU session's claim (its own, else its parent's, else lem for an
# unclaimed one) isn't among the servers this loop drives (`driven`), a
# driven server takes it, and the driver moves the issue's own claim there
# as it starts the session (target:<old> -> target:<new>, plus `claim-moved`
# and a comment). Only for backend:shared (or no backend): a cuda or mps
# issue waits for a server its backend names. Only when the holder isn't
# driven, never when it is merely busy. And only once: an issue labeled
# `claim-moved` never moves again, so a tester that hands a moved claim back
# to lem (agents/tester/target.md, "Verifying here") leaves it waiting for
# lem, not bouncing between servers.
# The bash loop (run-loop.sh, the rollback) runs each session with its own
# DW_TARGET, so its claim and repro can't follow the verify server: its
# snapshot says server_free: false, and the server-free queues then keep the
# rule from before (a claimed one waits for its holder's loop, and an
# unclaimed fix, spec, build or close-out for a loop whose server its backend
# allows).
| ($i | claims) as $own
| (if $i.parent != null then ($open[($i.parent.number | tostring)] // null) else null end) as $pp
| (if ($own | length) > 0 then $own elif $pp != null then ($pp | claims) else [] end) as $ec
| (($i | backend) as $b | if $b != "" or $pp == null then $b else ($pp | backend) end) as $eb
| (if ($ec | length) > 0 then holder_of($ec) else "lem" end) as $h
| if .queue == "wait" or (.queue | test("^(implementer|tester|lead|reviewer):") | not) then .
  elif (.queue | IN("lead:design", "lead:decompose", "reviewer:docs", "reviewer:arch", "reviewer:ui")) then
    if $sf or ($ec | length) == 0 or holder_of($ec) == $target then .
    else .reason = "target:\(holder_of($ec)) holds it" | .queue = "wait" end
  elif ($ec | length) > 0 and (serves(holder_of($ec); $eb) | not) then
    .reason = "target:\(holder_of($ec)) on a backend:\($eb) issue" | .queue = "stranded"
  elif $sf and (.queue | server_free) then .
  elif $sf and $driven != null and $h != $target and ($h | IN($driven[]) | not)
       and ($eb == "" or $eb == "shared") and ($i | has("claim-moved") | not) then
    .reason = "claim moves here: target:\($h) is not driven (\(.reason))"
  elif ($ec | length) > 0 then
    if holder_of($ec) == $target then .
    else .reason = "target:\(holder_of($ec)) holds it\(if $i | has("claim-moved") then " (claim-moved: a claim moves once)" else "" end)"
       | .queue = "wait" end
  elif (.queue | server_free) then
    if serves($target; $eb) then . else .reason = "target: backend:\($eb) is not served here" | .queue = "wait" end
  elif $target == "lem" then .
  else .reason = "target: handed off before claims existed, so deployed to lem" | .queue = "wait" end

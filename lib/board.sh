#!/usr/bin/env bash
# lib/board.sh [<query>] <target>
# The board as the Python loop driver (harness/drivers/loop.py, R17) reads
# it, through the bash that already defines it, so there is one copy of
# each rule. <target> is a loop server (DW_TARGET: lem, mini-ai).
#
#   board.sh <target>           classify_issues for <target>, one line per
#                               open issue: number, queue, parent (or -),
#                               reason, holder, backend, tab-separated.
#                               holder is the server whose target:* claim
#                               (its own, else its parent's) holds the
#                               issue, lem's when both claim it
#                               (classify.jq's holder_of), or -; backend is
#                               its backend:* label (its own, else its
#                               parent's, as classify.jq reads it), or -
#   board.sh status <target>    status_board: one line per open issue
#   board.sh drain <target>     drain_left: work, away, don, done or unknown
#   board.sh closures <target>  pending_closures, one number per line
#   board.sh curator <target>   curator_requests, one number per line
#   board.sh freeze <target>    release_freeze: "#<n> <title>", UNKNOWN, or nothing
#   board.sh frozen <target>    dw_frozen as 1 or 0
#   board.sh hk <target> [lead] the driver's once-a-poll reads in one go, a
#                               line each, tab-separated: "frozen 0|1",
#                               "freeze <release_freeze>", "closures <n>...";
#                               with lead also "curator <n>..." and
#                               "delegate-suite <n>...". The status board is
#                               the rows read's (HARNEST_GITHUB_DW), not here
#
# With HARNEST_GITHUB_DW=<file>, the plain rows also write <file> (0600, temp
# + mv) from the same snapshot: {"at": <epoch>, "status": [<status_board_from
# line>...], "issues": [{number, title, labels, url, updatedAt, blockedBy,
# parent}...]}, every open issue. The loop driver sets it for its first
# server's read, for the dashboard's Board and "Needs you" (harness/attention.py).
# A failed read writes nothing.
#
# Exit 1 when the board can't be read (rows and status), or on a bad call.
# No lock, no deploy, no session: it only reads.

lead=""
case $# in
  1) query=rows target="$1" ;;
  2) query="$1" target="$2" ;;
  3) query="$1" target="$2" lead="$3"; [ "$query $lead" = "hk lead" ] || { echo "board.sh: only hk takes a third argument (lead)" >&2; exit 1; } ;;
  *) echo "usage: board.sh [status|drain|closures|curator|freeze|frozen|hk] <target> [lead]" >&2; exit 1 ;;
esac
case "$query" in rows|status|drain|closures|curator|freeze|frozen|hk) ;; *) echo "board.sh: unknown query '$query'" >&2; exit 1 ;; esac
[ -n "$target" ] || { echo "board.sh: no target" >&2; exit 1; }
export DW_TARGET="$target"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

set -uo pipefail
REPO="$here"
LOGS="$REPO/logs"
TICKET_REPO="${TICKET_REPO:-dkackman/diffusers-workflow}"
TICKET_OWNER="${TICKET_OWNER:-dkackman}"   # GitHub login whose issues the agents may act on unasked
HARNESS_REPO="${HARNESS_REPO:-dkackman/harnest}"   # this repo: where suite-change requests are filed
ONLY_ISSUES="${ONLY_ISSUES:-}"
mkdir -p "$LOGS"
# shellcheck source=../providers.sh
. "$REPO/providers.sh"
resolve_target || exit 1

if [ "$query" = rows ]; then
  ONLY_ISSUES=""   # the driver narrows by ONLY_ISSUES itself
  rows="$(classify_issues)" || exit 1
  # the same snapshot (issue_snapshot caches it for this process)
  snap="$(issue_snapshot)" || exit 1
  if [ -n "${HARNEST_GITHUB_DW:-}" ]; then
    # The dashboard's Board and "Needs you" from this read (the driver asks it of
    # the first server's rows only). Best effort: a write that fails costs no rows.
    gdw_status="$(printf '%s\n' "$snap" | jq -c '.issues' | status_board_from)"
    (
      umask 077
      { [ -z "$gdw_status" ] || printf '%s\n' "$gdw_status"; } | jq -Rn '[inputs]' > "$HARNEST_GITHUB_DW.tmp.$$" \
        && printf '%s\n' "$snap" | jq -c --argjson at "$(date +%s)" --slurpfile status "$HARNEST_GITHUB_DW.tmp.$$" \
          '{at: $at, status: $status[0],
            issues: [.issues[] | {number, title, labels, url, updatedAt, blockedBy, parent}]}' > "$HARNEST_GITHUB_DW.tmp2.$$" \
        && mv -f "$HARNEST_GITHUB_DW.tmp2.$$" "$HARNEST_GITHUB_DW"
      rm -f "$HARNEST_GITHUB_DW.tmp.$$" "$HARNEST_GITHUB_DW.tmp2.$$"
    ) 2>/dev/null || true
  fi
  holders="$(printf '%s\n' "$snap" | jq -r '
    (.issues | map({key: (.number | tostring), value: [.labels[].name | select(startswith("target:")) | ltrimstr("target:")]})
      | from_entries) as $c
    | (.issues | map({key: (.number | tostring), value: ([.labels[].name | select(startswith("backend:")) | ltrimstr("backend:")][0] // "")})
      | from_entries) as $b
    | .issues[] | . as $i
    | (($c[$i.number | tostring] // []) | if length > 0 then . else ($c[($i.parent.number // 0) | tostring] // []) end) as $t
    | (($b[$i.number | tostring] // "") | if . != "" then . else ($b[($i.parent.number // 0) | tostring] // "") end) as $k
    | [(.number | tostring), (if $t == [] then "-" elif ($t | index("lem")) != null then "lem" else $t[0] end),
       (if $k == "" then "-" else $k end)] | @tsv')" || exit 1
  [ -n "$rows" ] || exit 0
  awk -F'\t' -v OFS='\t' 'NR == FNR { hold[$1] = $2; be[$1] = $3; next }
    { print $1, $2, $3, $4, (($1 in hold) ? hold[$1] : "-"), (($1 in be) ? be[$1] : "-") }' \
    <(printf '%s\n' "$holders") <(printf '%s\n' "$rows")
  exit 0
fi

set -e
gh auth status >/dev/null 2>&1 || { echo "gh CLI not authenticated" >&2; exit 1; }
# The agents' clone: dw_frozen reads its origin/develop when the driver names
# neither the answer (HARNEST_DW_FROZEN) nor its mirror (HARNEST_DW_MIRROR).
SOURCE_DIR="${SOURCE_DIR:-$HOME/src/dkackman/dw-agent$([ "$DW_TARGET" = lem ] || echo "-$DW_TARGET")}"
# The passes that run once, not once per server (feature design, the reviews,
# the delegate, the curator). 1 or 0
# forces it; unset, lem's board has them, and another server's only while no
# loop holds lem's lock.
SHARED_PASSES="${SHARED_PASSES:-}"
LEAD_DESIGN_IN_LOOP="${LEAD_DESIGN_IN_LOOP:-1}"

# pending_closures
# Numbers of closed issues carrying owner:tester plus wontfix or duplicate
# that no tester session has been dispatched for yet (agents/tester/closures.md: accept, or reopen once with new evidence). Whether the tester has
# *responded* is only visible in the comments, so the driver keeps its own
# ledger, logs/closures-seen, of the numbers it has already handed to a
# session - mark_closures_seen appends to it after the closure or task
# session runs. A reopened issue that comes back wontfix a second time is
# already in the ledger, which matches the rule that a second wontfix is
# final. Honours ONLY_ISSUES like the queues do.
# The label filter is in the query, one query per closing label: filtering
# afterwards meant listing every closed owner:tester issue - verified ones
# keep the label - and at 181 of them (2026-09-22) the --limit 200 window was
# about to start silently dropping older wontfix closures.
# Each loop answers the closures of issues it held: another server's loop
# only its claimed ones, lem's every other (harnest#15).
pending_closures() {
  local out seen="$LOGS/closures-seen$TARGET_SUFFIX" l mine="target:$DW_TARGET"
  out="$(for l in wontfix duplicate; do
      gh issue list --repo "$TICKET_REPO" --state closed --label owner:tester --label "$l" \
        --limit 500 --json number,labels \
        --jq ".[] | select([.labels[].name | select(startswith(\"target:\"))] as \$c | (\$c | index(\"$mine\")) != null or (\"$DW_TARGET\" == \"lem\" and (\$c | length) == 0)) | .number"
    done | sort -nu)"
  if [ -n "$ONLY_ISSUES" ]; then
    local pat
    pat="$(printf '%s' "$ONLY_ISSUES" | tr ',' ' ' | tr -s ' ' | sed 's/^ *//;s/ *$//;s/ /|/g')"
    out="$(printf '%s\n' "$out" | grep -E "^($pat)$" || true)"
  fi
  [ -r "$seen" ] && out="$(printf '%s\n' "$out" | grep -vxF -f "$seen" || true)"
  [ -n "$out" ] && printf '%s\n' "$out"
}

# delegate_suite_requests — the suite-change requests on this repo the curator
# escalated to Don (owner:don + status:needs-approval) that the delegate rules
# on for him (R19), unless DELEGATE_IN_LOOP=0, ascending. Not one another
# login filed, one already passed through to him (delegate:passed), one he
# overruled (`overrule:`), or one his own session commented on within
# DELEGATE_QUIET_HOURS. A `harness` change never: only suite requests.
delegate_suite_requests() {
  [ "${DELEGATE_IN_LOOP:-1}" = 1 ] || return 0
  local quiet=7200 qh="${DELEGATE_QUIET_HOURS:-2}"
  case "$qh" in ''|*[!0-9]*) ;; *) quiet=$((qh * 3600)) ;; esac
  gh issue list --repo "$HARNESS_REPO" --state open --limit 100 --label suite --label owner:don --label status:needs-approval \
    --json number,labels,author,comments \
    --jq "(now - $quiet) as \$since | .[] | select(.author.login == \"$TICKET_OWNER\")
          | select([.labels[].name] | (index(\"delegate:passed\") == null) and (index(\"harness\") == null))
          | select([.comments[] | select(.author.login == \"$TICKET_OWNER\") | .body | test(\"^overrule:\"; \"i\")] | any | not)
          | select([.comments[] | select(.author.login == \"$TICKET_OWNER\")
                    | select(.body | test(\"in Don.s session|from Don.s Claude Code session\"))
                    | .createdAt | fromdateiso8601 | select(. > \$since)] | length == 0)
          | .number" 2>/dev/null \
  | sort -n | only_issues_filter
}

# curator_requests — the open suite-change requests on this repo the curator
# rules on, ascending. Not filtered on status:needs-approval: Don hands an
# escalation back by removing owner:don, and often clears the status too.
# Any open request not with him is for the curator.
curator_requests() {
  gh issue list --repo "$HARNESS_REPO" --state open --limit 100 --label suite \
    --json number,labels,author \
    --jq ".[] | select(.author.login == \"$TICKET_OWNER\") | select([.labels[].name] | index(\"owner:don\") == null) | .number" 2>/dev/null \
  | sort -n | only_issues_filter
}

# shared_passes_here: whether this loop runs the server-free passes
# (SHARED_PASSES above).
shared_passes_here() {
  case "$SHARED_PASSES" in 1) return 0 ;; 0) return 1 ;; esac
  [ "$DW_TARGET" = lem ] || ! lem_loop_running
}

# claimed_here <n> [parent]: whether the issue, or its parent (a stage reads
# its feature's claim), carries this loop's target:<loop> label. False when
# gh fails: the issue is then left for the loop that runs the shared passes.
claimed_here() {
  local i labels
  for i in "$1" "${2:-}"; do
    case "$i" in ''|-) continue ;; esac
    labels="$(gh issue view "$i" --repo "$TICKET_REPO" --json labels --jq '.labels[].name' 2>/dev/null)" || continue
    grep -qx "target:$DW_TARGET" <<< "$labels" && return 0
  done
  return 1
}

# One line per open issue: #NN  status-labels  owner-label  title, as
# providers.sh's status_board_from formats it (the one copy of the rule; the
# loop driver's board file, lib/board.sh rows with HARNEST_GITHUB_DW, prints
# the same lines from its own read).
# Prints nothing when gh fails: the board is a report, never a reason to stop.
status_board() {
  local issues
  issues="$(gh issue list --repo "$TICKET_REPO" --state open --limit 200 --json number,title,labels,parent 2>/dev/null)" || return 0
  printf '%s\n' "$issues" | status_board_from || true
}

# drain_left — what is left for this loop at a cycle boundary:
#   work     a pass of this loop's has something to run: an issue in an
#            agent queue (one a pass here would skip, like another loop's
#            design or reviews, doesn't count), a stranded or outside
#            issue, a closure to answer, or a suite request for the curator
#   away     an issue this loop claimed (target:<loop> on it or its
#            parent) waits on another: a feature whose stage went to lem's
#            tester comes back here for its close-out, and only this loop
#            runs it (dw#1095 sat unclosed on 2026-11-01 after mini-ai drained)
#   don      the rest is with Don for a decision
#   done     only deferred issues are left (lib/classify.jq: parked, or
#            parked by dw's freeze), or unclaimed ones that wait on another
#   unknown  the board can't be read
# DRAIN=1 exits on done; on away and don the loop's housekeeping interval backs off.
drain_left() {
  local rows n q parent mine shared=1 design=1
  rows="$(classify_issues)" || { echo unknown; return 0; }
  shared_passes_here || shared=0
  { [ "$LEAD_DESIGN_IN_LOOP" = 1 ] && [ "$DW_FROZEN" = 0 ]; } || design=0
  while IFS=$'\t' read -r n q parent _; do
    case "$q" in implementer:*|tester:*|lead:*|reviewer:*|delegate:*|stranded|external) ;; *) continue ;; esac
    case "$q" in lead:design|lead:decompose) [ "$design" = 1 ] || continue ;; esac
    case "$q" in delegate:*) [ "$shared" = 1 ] || continue ;; esac
    case "$q" in lead:design|lead:decompose|reviewer:*)
      [ "$shared" = 1 ] || claimed_here "$n" "$parent" || continue ;;
    esac
    echo work; return 0
  done < <(printf '%s\n' "$rows" | only_issues_filter)
  [ -z "$(pending_closures)" ] || { echo work; return 0; }
  if [ "$shared" = 1 ] && [ -z "$(release_freeze)" ] && [ -n "$(curator_requests)" ]; then echo work; return 0; fi
  if [ "$shared" = 1 ] && [ -z "$(release_freeze)" ] && [ -n "$(delegate_suite_requests)" ]; then echo work; return 0; fi
  mine="$(issue_snapshot | jq -r --arg t "target:$DW_TARGET" '
    (.issues | map({key: (.number | tostring), value: [.labels[].name]}) | from_entries) as $l
    | .issues[] | ($l[(.parent.number // 0) | tostring] // []) as $pl
    | select(($l[.number | tostring] | if any(startswith("target:")) then . else . + $pl end) | any(. == $t))
    | .number')" || { echo unknown; return 0; }
  if printf '%s\n' "$rows" | awk -F'\t' -v mine=" $(echo $mine) " '$2 == "wait" && index(mine, " " $1 " ") { f = 1 } END { exit !f }'; then
    echo away; return 0
  fi
  if printf '%s\n' "$rows" | only_issues_filter \
       | awk -F'\t' '$2 == "don" && index($4, "deferred") != 1 { f = 1 } END { exit !f }'; then
    echo don
  else
    echo "done"
  fi
}

case "${HARNEST_DW_FROZEN:-}" in 0|1) DW_FROZEN="$HARNEST_DW_FROZEN" ;; *) if dw_frozen; then DW_FROZEN=1; else DW_FROZEN=0; fi ;; esac
case "$query" in
  status) out="$(status_board)"; [ -n "$out" ] || { gh issue list --repo "$TICKET_REPO" --state open --limit 1 --json number >/dev/null 2>&1 || exit 1; }
          [ -z "$out" ] || printf '%s\n' "$out" ;;
  drain) drain_left ;;
  closures) pending_closures || true ;;
  curator) curator_requests || true ;;
  freeze) release_freeze ;;
  frozen) echo "$DW_FROZEN" ;;
  hk)
    printf 'frozen\t%s\n' "$DW_FROZEN"
    printf 'freeze\t%s\n' "$(release_freeze)"
    printf 'closures\t%s\n' "$(pending_closures | tr '\n' ' ')"
    if [ -n "$lead" ]; then
      printf 'curator\t%s\n' "$(curator_requests | tr '\n' ' ')"
      printf 'delegate-suite\t%s\n' "$(delegate_suite_requests | tr '\n' ' ')"
    fi ;;
esac
exit 0

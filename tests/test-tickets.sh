#!/usr/bin/env bash
# harness/tickets.py against a stubbed gh, by the calls it makes and the ledger it
# leaves: the no-progress ledger (and concurrent writers to it), the hand-off
# count and claims with their ties. The rest is in tests/py/test_tickets.py.
. "$(dirname "$0")/lib.sh"
export TICKET_REPO=o/r TICKET_OWNER=me
tk() { ( cd "$HARNEST" && python3 -c "import os, sys; from pathlib import Path; from harness import tickets as t; a = sys.argv[1:]; $1" "${@:2}" ); }
issue_fingerprint() { tk 'print(t.issue_fingerprint(a[0], int(a[1])))' "$@"; }
handoff_count() { tk 'print(t.handoff_count("o/r", int(a[0])))' "$@"; }
note_progress() { tk 't.note_progress(a[0], int(a[1]), *a[2:5], Path(os.environ["LOGS"]))' "$@"; }
claim_issue() { tk 'sys.exit(0 if t.claim_issue("o/r", int(a[1]), a[0]) else 1)' "$@"; }

# --- no-progress ledger
stub_gh 'echo "{\"state\":\"OPEN\",\"labels\":[{\"name\":\"stage\"},{\"name\":\"owner:lead\"}],\"comments\":[]}"'
fp="$(issue_fingerprint o/r 5)"
NO_PROGRESS_PARK_AFTER=2 note_progress o/r 5 "$fp" t lead:build
eq "one unchanged session is counted" "1" "$(cut -f3 "$LOGS/progress.tsv")"
NO_PROGRESS_PARK_AFTER=2 note_progress o/r 5 "$fp" t lead:decompose
eq "another kind counts separately" "2" "$(wc -l < "$LOGS/progress.tsv" | tr -d ' ')"
has "nothing parked yet" "" "$(grep 'issue edit' "$GH_CALLS" || true)"
NO_PROGRESS_PARK_AFTER=2 note_progress o/r 5 "$fp" t lead:build >/dev/null
has "second unchanged build parks with Don" "issue edit 5 --repo o/r --remove-label owner:lead --add-label owner:don --add-label status:needs-approval" "$(cat "$GH_CALLS")"
NO_PROGRESS_PARK_AFTER=2 note_progress o/r 5 "OPEN|other|" t lead:decompose
eq "a change resets that kind's count" "0" "$(grep -c ':lead:decompose' "$LOGS/progress.tsv" || true)"
# the fingerprint query itself, over a real-shaped issue: a fix that keeps
# owner:implementer and pushes a commit per session is progress (harnest#184)
fp_issue() {  # <progress comment bodies, as a JSON array>
  printf '{"state":"OPEN","labels":[{"name":"owner:implementer"}],"comments":[{"author":{"login":"me"},"body":"<!-- harnest:plan v1 -->\\n# plan"},%s]}\n' \
    "$(printf '%s' "$1" | jq -c '.[] | {author: {login: (if startswith("x:") then "x" else "me" end)}, body: ltrimstr("x:")}' | paste -sd, -)" > "$T/issue.json"
}
stub_gh 'cat "'"$T"'/issue.json"'
fp_issue '["progress: pushed c4e6f5c2 to develop (2026-11-07, 20261107). Still open: deadbeef, facade."]'
eq "fingerprint: state, labels, markers, then cited SHAs (no dates or words)" \
  "OPEN|owner:implementer|<!-- harnest:plan v1 -->|c4e6f5c2" "$(issue_fingerprint o/r 6)"
fp1="$(issue_fingerprint o/r 6)"
fp_issue '["progress: pushed c4e6f5c2 to develop.", "progress: pushed 82e849fa to develop."]'
NO_PROGRESS_PARK_AFTER=2 note_progress o/r 6 "$fp1" t implementer:fix
eq "a session citing a new commit is progress" "0" "$(grep -c '^o/r#6:' "$LOGS/progress.tsv" || true)"
fp2="$(issue_fingerprint o/r 6)"
fp_issue '["progress: pushed c4e6f5c2 to develop.", "progress: pushed 82e849fa to develop.", "progress: still open, see 82e849fa."]'
NO_PROGRESS_PARK_AFTER=2 note_progress o/r 6 "$fp2" t implementer:fix
eq "a progress comment citing only old commits is not" "1" "$(grep '^o/r#6:' "$LOGS/progress.tsv" | cut -f3)"
: > "$GH_CALLS"
NO_PROGRESS_PARK_AFTER=2 note_progress o/r 6 "$fp2" t implementer:fix >/dev/null
has "and two of those still park" "issue edit 6 --repo o/r --remove-label owner:implementer --add-label owner:don" "$(cat "$GH_CALLS")"
fp_issue '["thanks, see c4e6f5c2"]'
eq "a SHA outside a progress: comment does not count" "OPEN|owner:implementer|<!-- harnest:plan v1 -->|" "$(issue_fingerprint o/r 6)"
fp_issue '["x:progress: pushed abc1234", "x:<!-- harnest:decomposed v9 -->"]'
eq "a stranger's progress: or marker comment does not count (public repo)" "OPEN|owner:implementer|<!-- harnest:plan v1 -->|" "$(issue_fingerprint o/r 6)"

# concurrent items (R17) note progress at once: every key survives, and no
# temp file or lock is left behind
stub_gh 'echo "{\"state\":\"OPEN\",\"labels\":[{\"name\":\"x\"}],\"comments\":[]}"'
race_lost=0
for round in 1 2 3 4 5 6; do
  rl="$T/race$round"; mkdir -p "$rl"
  for k in 1 2 3 4 5 6 7 8; do
    ( LOGS="$rl" NO_PROGRESS_PARK_AFTER=9 note_progress o/r "$k" "OPEN|x||" t race ) &
  done
  wait
  [ "$(cut -f1 "$rl/progress.tsv" 2>/dev/null | sort -u | wc -l | tr -d ' ')" = 8 ] || race_lost=$((race_lost + 1))
done
eq "concurrent note_progress: every key survives, every round" 0 "$race_lost"
eq "concurrent note_progress: no temp file or lock left" "" "$(find "$T"/race[0-9] \( -name '*.tmp*' -o -name '*.lock' \) -print)"
# a stale lock (its pid is gone) is taken over, not waited on forever
rl="$T/race-stale"; mkdir -p "$rl/progress.tsv.lock"; echo 999999 > "$rl/progress.tsv.lock/pid"
( LOGS="$rl" NO_PROGRESS_PARK_AFTER=9 note_progress o/r 1 "OPEN|x||" t race )
eq "note_progress takes over a stale ledger lock" "o/r#1:race" "$(cut -f1 "$rl/progress.tsv")"

# --- handoff_count: hand-offs since the last reopen, or Don's last hand-back
stub_gh 'printf "%s\n" labeled labeled reopened labeled'
eq "hand-offs since the last reopen" "1" "$(handoff_count 5)"
stub_gh 'printf "%s\n" labeled labeled labeled labeled handback'
eq "Don's hand-back starts the count again (#499 was re-parked without a session)" "0" "$(handoff_count 5)"
stub_gh 'printf "%s\n" labeled labeled handback labeled'
eq "and hand-offs after it count" "1" "$(handoff_count 5)"
# the jq itself, over a real-shaped timeline (the stub above prints what it emits)
ev='[{"event":"labeled","label":{"name":"status:fixed-pending-verify"}},{"event":"labeled","label":{"name":"owner:don"}},
     {"event":"labeled","label":{"name":"status:fixed-pending-verify"}},{"event":"unlabeled","label":{"name":"owner:don"}},
     {"event":"labeled","label":{"name":"status:fixed-pending-verify"}},{"event":"unlabeled","label":{"name":"owner:lead"}}]'
printf '%s\n' "$ev" > "$T/events.json"
stub_gh 'while [ $# -gt 0 ]; do [ "$1" = --jq ] && q="$2"; shift; done; jq -r "$q" "'"$T"'/events.json"'
eq "the timeline query: one hand-off after Don's hand-back" "1" "$(handoff_count 5)"
stub_gh 'exit 1'
eq "gh failure counts as zero, and returns 0" "0" "$(handoff_count 5)"

# claim_issue: a clean claim holds; a tie goes to the claim the events show first
# The stub answers an issue view from $T/views/<n>: one line per call (the
# pre-check, then the read-back), the last line repeating.
mkdir -p "$T/views"
# An events call answers from $T/events/<n>, already in the --jq's
# "<event> <label>" form; none there means the events couldn't be read.
mkdir -p "$T/events"
stub_gh 'case "$1 $2" in "issue view") f="'"$T"'/views/$3"; c="$f.n"; k=$(( $(cat "$c" 2>/dev/null || echo 0) + 1 )); echo $k > "$c"; l=$(sed -n "${k}p" "$f"); [ -n "$l" ] || l=$(tail -1 "$f"); printf "%s\n" $l ;; "api --paginate") n=$(echo "$3" | cut -d/ -f5); cat "'"$T"'/events/$n" 2>/dev/null || exit 1 ;; *) exit 0 ;; esac'
printf 'none\ntarget:mini-ai\n' > "$T/views/5"
ok    "claim: an unclaimed issue is held" claim_issue mini-ai 5
printf 'none\ntarget:mini-ai target:lem\n' > "$T/views/6"
fails "claim: a tie the events can't settle is yielded" claim_issue mini-ai 6
has   "claim: the yielded claim is removed" "gh issue edit 6 --repo o/r --remove-label target:mini-ai" "$(cat "$GH_CALLS")"
printf 'none\ntarget:lem target:mini-ai\n' > "$T/views/7"
fails "claim: lem yields an unsettled tie too" claim_issue lem 7
has   "claim: lem removes its own" "gh issue edit 7 --repo o/r --remove-label target:lem" "$(cat "$GH_CALLS")"
# a tie the events settle: both loops reach the same answer, so neither livelocks
printf 'none\ntarget:lem target:mini-ai\n' > "$T/views/10"
printf 'labeled target:mini-ai\nlabeled target:lem\n' > "$T/events/10"
: > "$GH_CALLS"
ok    "claim: the first claim keeps a tie" claim_issue mini-ai 10
eq    "claim: and keeps its label" "" "$(grep 'remove-label' "$GH_CALLS" || true)"
rm -f "$T/views/10.n"
fails "claim: the later claim yields it" claim_issue lem 10
has   "claim: and removes its own" "gh issue edit 10 --repo o/r --remove-label target:lem" "$(cat "$GH_CALLS")"
# an earlier claim, since released, doesn't count: lem's re-add is the later one
printf 'none\ntarget:lem target:mini-ai\n' > "$T/views/11"
printf 'labeled target:lem\nunlabeled target:lem\nlabeled target:mini-ai\nlabeled target:lem\n' > "$T/events/11"
ok    "claim: a released claim's old event doesn't count" claim_issue mini-ai 11
# a label on the issue its events don't show yet: yield
printf 'none\ntarget:lem target:mini-ai\n' > "$T/views/12"
printf 'labeled target:mini-ai\n' > "$T/events/12"
fails "claim: a label the events don't show yet is yielded" claim_issue mini-ai 12
printf 'target:mini-ai\n' > "$T/views/8"
fails "claim: an issue another loop holds is skipped" claim_issue lem 8
eq    "claim: without adding a label" "" "$(grep 'issue edit 8' "$GH_CALLS" || true)"
printf 'target:lem\n' > "$T/views/9"
ok    "claim: a loop keeps its own earlier claim" claim_issue lem 9

finish

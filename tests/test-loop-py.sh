#!/usr/bin/env bash
# The Python loop driver (harness/drivers/loop.py, R17) end to end, offline,
# in the style of test-regression-py.sh: a throwaway git origin with a develop
# branch, clones for SOURCE_DIR, a copy of this harness as its own repo, and
# fakes for gh (tests/fake-gh.py over a JSON board), ssh (deployed heads and
# deploy.sh, recorded), curl (/api/health) and claude (sleeps, and logs when
# each session starts and ends). Every run is bounded: --once, MAX_SESSIONS or
# a signal. Each scenario runs in its own world ($T/<name>, a subshell in the
# background, at most scenario_jobs at once).
. "$(dirname "$0")/lib.sh"

# --- the harness copy every world clones (main is its suite branch)
mkdir "$T/h0"
(cd "$HARNEST" && tar cf - --exclude ./logs --exclude ./.git --exclude ./.env --exclude ./.superpowers .) | (cd "$T/h0" && tar xf -)
rm -f "$T/h0"/regression-results/*.jsonl "$T/h0"/regression-results/*/*.jsonl
git -C "$T/h0" init -q -b main && git -C "$T/h0" add -A && git -C "$T/h0" -c user.name=t -c user.email=t@t commit -qm h
ln -s "$HARNEST/tests/fake-gh.py" "$T/bin/gh"

# world: a fresh world under $T (a scenario's own: the caller set T)
world() {
  mkdir -p "$T/bin" "$T/logs"; export PATH="$T/bin:$PATH" FAKE_CLAUDE_LOG="$T/claude-calls" FAKE_GH_LOG="$T/gh-calls"
  : > "$FAKE_CLAUDE_LOG"; : > "$FAKE_CLAUDE_LOG.argv"; : > "$T/deploys"; : > "$T/gh-calls"
  git init -q --bare "$T/origin.git"
  git clone -q "$T/origin.git" "$T/seed" 2>/dev/null
  mkdir -p "$T/seed/plugins/dw" "$T/seed/dw"; echo x > "$T/seed/plugins/dw/README"; echo x > "$T/seed/dw/core.py"
  git -C "$T/seed" add -A; git -C "$T/seed" -c user.name=t -c user.email=t@t commit -qm seed
  git -C "$T/seed" push -q origin HEAD:develop 2>/dev/null
  git clone -q -b develop "$T/origin.git" "$T/src"
  git clone -q -b develop "$T/origin.git" "$T/src-mini-ai"
  git -C "$T/src" rev-parse --short HEAD > "$T/lem-head"
  git -C "$T/src" rev-parse --short HEAD > "$T/mini-ai-head"
  git clone -q --no-local -b main "$T/../h0" "$T/h" 2>/dev/null   # --no-local: parallel local clones race on loose objects
  mkdir -p "$T/h/logs"
  # ssh: the deployed head is $T/<server>-head; deploy.sh is recorded (with
  # the time) and moves it to develop, or fails while $T/deploy-fails exists
  # ($T/deploy-moves-fails: moves it, takes /api/health down, then fails;
  # $T/deploy-false-fails: moves it, health stays up, and fails anyway;
  # $T/deploy-refuses: moves it once, and leaves the old process up for a job;
  # $T/deploy-sleep: takes that many seconds first; a success records its end)
  cat > "$T/bin/ssh" <<EOS
#!/usr/bin/env bash
srv=lem; case "\$*" in *mini-ai*) srv=mini-ai ;; esac
case "\$*" in
  *deploy.sh*)
    echo "\$(python3 -c 'import time; print(time.time())') \$srv deploy.sh" >> "$T/deploys"
    [ ! -e "$T/deploy-sleep" ] || sleep "\$(cat "$T/deploy-sleep")"
    [ ! -e "$T/deploy-fails" ] || { echo "deploy: health check timed out"; exit 1; }
    git -C "$T/src" fetch -q origin develop; git -C "$T/src" rev-parse --short origin/develop > "$T/\$srv-head"
    [ ! -e "$T/deploy-moves-fails" ] || { touch "$T/health-down"; echo "deploy: health check timed out"; exit 1; }
    [ ! -e "$T/deploy-false-fails" ] || { echo "[deploy] restarting via systemd user unit dw-serve"; echo "dw.serve exited during startup"; exit 1; }
    [ ! -e "$T/deploy-refuses" ] || { rm "$T/deploy-refuses"; echo "[deploy] still running; not restarting"; exit 1; }
    echo "\$(python3 -c 'import time; print(time.time())') \$srv deploy.sh ended" >> "$T/deploy-ends"
    echo "deployed develop" ;;
  *) echo "develop @ \$(cat "$T/\$srv-head" 2>/dev/null || echo 0000000)" ;;
esac
EOS
  # curl: /api/health names the server the URL is on; lem has two idle
  # workers (one runs job j7 while $T/lem-job exists), and doesn't answer
  # while $T/health-down exists
  cat > "$T/bin/curl" <<EOS
#!/usr/bin/env bash
case "\$*" in *mini-ai*) ;; *) [ ! -e "$T/health-down" ] || exit 7 ;; esac
job=null; [ ! -e "$T/lem-job" ] || job='"j7"'
case "\$*" in
  *mini-ai*) echo '{"status":"ok","device":"mps","hostname":"mini-ai.lan","workers":[{"device":"mps","current_job":null}]}' ;;
  *) echo '{"status":"ok","device":"cuda","hostname":"lem","workers":[{"device":"cuda:0","current_job":null},{"device":"cuda:1","current_job":'"\$job"'}]}' ;;
esac
EOS
  # claude: logs "start|end <epoch> <kind> <cwd> <target>" around
  # FAKE_CLAUDE_SLEEP seconds (FAKE_CLAUDE_SLEEP_<kind> for one kind;
  # FAKE_CLAUDE_FIRST runs before it), then runs
  # FAKE_CLAUDE_DO (an agent's action) and reports a $0.25 result.
  # FAKE_CLAUDE_REJECT (a marker file): the first session is turned away by a
  # rate limit that resets FAKE_CLAUDE_REJECT_IN seconds after the minute the
  # item waits past it, and writes the time into the marker
  cat > "$T/bin/claude" <<'EOS'
#!/usr/bin/env bash
kind=other
case "$*" in
  *"VERIFY session"*) kind=verify ;; *"ANSWER session"*) kind=answer ;; *"SPEC session"*) kind=spec ;;
  *"TASK session"*) kind=task ;; *"CLOSURES session"*) kind=closures ;; *"fix session"*) kind=fix ;;
  *"TRIAGE session"*) kind=triage ;; *"DESIGN session"*) kind=design ;; *"DOCS REVIEW"*) kind=docs ;;
esac
now() { python3 -c 'import time; print(time.time())'; }
wd="${PWD#/private}"  # macOS: a Python driver sets the resolved path, bash the one it was given
echo "start $(now) $kind $wd ${HARNEST_TARGET:-${DW_TARGET:-}}" >> "$FAKE_CLAUDE_LOG"
echo "claude $*" >> "$FAKE_CLAUDE_LOG.argv"
echo '{"type":"system","subtype":"init","model":"claude-fake"}'
if [ -n "${FAKE_CLAUDE_REJECT:-}" ] && [ ! -e "$FAKE_CLAUDE_REJECT" ]; then
  now > "$FAKE_CLAUDE_REJECT"
  echo "{\"type\":\"rate_limit_event\",\"rate_limit_info\":{\"status\":\"rejected\",\"rateLimitType\":\"five_hour\",\"isUsingOverage\":false,\"resetsAt\":$(( $(date +%s) + ${FAKE_CLAUDE_REJECT_IN:-0} - 60 ))}}"
  # what changes on the board meanwhile (after the driver has seen the line)
  [ -z "${FAKE_CLAUDE_ON_REJECT:-}" ] || { sleep 0.5; eval "$FAKE_CLAUDE_ON_REJECT" >/dev/null 2>&1; }
  echo '{"type":"result","subtype":"success","num_turns":1,"duration_ms":10,"total_cost_usd":0,"usage":{"input_tokens":1,"cache_read_input_tokens":1,"cache_creation_input_tokens":1,"output_tokens":1}}'
  exit 0
fi
[ -z "${FAKE_CLAUDE_FIRST:-}" ] || eval "$FAKE_CLAUDE_FIRST" >/dev/null 2>&1
eval "sl=\${FAKE_CLAUDE_SLEEP_$kind:-\${FAKE_CLAUDE_SLEEP:-0}}"
sleep "$sl"
[ -z "${FAKE_CLAUDE_DO:-}" ] || eval "$FAKE_CLAUDE_DO" >/dev/null 2>&1
echo "end $(now) $kind $wd" >> "$FAKE_CLAUDE_LOG"
echo '{"type":"result","subtype":"success","num_turns":2,"duration_ms":1000,"total_cost_usd":0.25,"usage":{"input_tokens":1,"cache_read_input_tokens":1,"cache_creation_input_tokens":1,"output_tokens":1}}'
EOS
  chmod +x "$T/bin/ssh" "$T/bin/curl" "$T/bin/claude"
}

# commit <file> <message>: a merge to develop, as a hand-off makes; prints its sha
commit() {
  git -C "$T/seed" pull -q origin develop 2>/dev/null
  echo "$RANDOM" >> "$T/seed/$1"
  git -C "$T/seed" add -A; git -C "$T/seed" -c user.name=t -c user.email=t@t commit -qm "$2"
  git -C "$T/seed" push -q origin HEAD:develop 2>/dev/null
  git -C "$T/seed" rev-parse --short HEAD
}
deployed_is_develop() { git -C "$T/src" fetch -q origin develop; git -C "$T/src" rev-parse --short origin/develop > "$T/lem-head"; }
board() { printf '{"o/r": %s, "h/r": %s}\n' "$1" "${2:-[]}" > "$T/board.json"; }
labels_of() { jq -r --arg n "$1" '.["o/r"][] | select((.number|tostring) == $n) | [.labels[].name] | sort | join(",")' "$T/board.json"; }
issue() { # issue <n> <label>...: an open issue as the fake board holds it
  local n="$1" l out=""; shift
  for l in "$@"; do out="$out${out:+, }{\"name\": \"$l\"}"; done
  printf '{"number": %s, "state": "OPEN", "title": "issue %s", "labels": [%s]}' "$n" "$n" "$out"
}
# drv_start [VAR=value ...] -- <driver args>: the real driver over the world,
# in the background ($drv is its pid), output in $T/loop.out; --servers lem
# unless the args name servers. It polls every 5 s (a session's end wakes it
# at once); a scenario whose board changes mid-session polls faster
drv_start() {
  local -a vars=()
  while [ "$1" != -- ]; do vars+=("$1"); shift; done; shift
  case " $* " in *" --servers "*) ;; *) set -- --servers lem "$@" ;; esac
  (cd "$T/h" && exec env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r TICKET_OWNER=dkackman \
     SOURCE_DIR="$T/src" PLUGIN_TREE="$T/plugin" LEAD_TREE="$T/lead" SESSION_RETRY_PAUSE_SECS=0 \
     LOOP_POLL_SECS=5 LOOP_HEALTH_SECS=2 TESTER_TASK_GAP_SECS=999999 \
     ${vars[@]+"${vars[@]}"} python3 -m harness.drivers.loop "$@") > "$T/loop.out" 2>&1 &
  drv=$!
}
# drv_wait [secs]: wait for it (default 40 s), killing it past that
drv_wait() {
  local i
  for i in $(seq 1 $(( ${1:-40} * 10 ))); do kill -0 "$drv" 2>/dev/null || break; sleep 0.1; done
  if kill -0 "$drv" 2>/dev/null; then kill -KILL "$drv"; echo "driver timed out" >> "$T/loop.out"; fi
  wait "$drv"
}
run() { drv_start "$@"; drv_wait; }
# until_ <secs> <command...>: poll for a condition, 50 ms apart
until_() { local n=$(( $1 * 20 )); shift; while [ "$n" -gt 0 ]; do "$@" >/dev/null 2>&1 && return 0; sleep 0.05; n=$((n - 1)); done; return 1; }
started() { [ "$(grep -c '^start' "$FAKE_CLAUDE_LOG")" -ge "$1" ]; }
# starts <kind> / ends <kind>: the times that kind's sessions started / ended
starts() { awk -v k="$1" '$1 == "start" && $3 == k { print $2 }' "$FAKE_CLAUDE_LOG"; }
ends() { awk -v k="$1" '$1 == "end" && $3 == k { print $2 }' "$FAKE_CLAUDE_LOG"; }
lt() { python3 -c 'import sys; sys.exit(0 if float(sys.argv[1]) < float(sys.argv[2]) else 1)' "$1" "$2"; }
ge_by() { python3 -c 'import sys; sys.exit(0 if float(sys.argv[2]) - float(sys.argv[1]) >= float(sys.argv[3]) else 1)' "$1" "$2" "$3"; }
state() { jq -r "$1" "$T/h/logs/loop/state.json"; }
deploy_state() { [ "$(jq -r '"\(.servers.lem.deploy.state) \(.servers.lem.deploy.waiting | join(" "))"' "$T/h/logs/loop/state.json" 2>/dev/null)" = "$1" ]; }
snap_state() { cp "$T/h/logs/loop/state.json" "$T/$1" 2>/dev/null; }

# The issue number a fake session was started for, from its prompt; and what
# the fake agents do with it.
n_of='n="$(printf "%s" "$*" | grep -oE "(issue|feature) #[0-9]+" | head -1 | grep -oE "[0-9]+")"'
close_it="$n_of"'; gh issue close "$n" --repo o/r --reason completed'
add_case="$n_of"'; echo "### S-F9$n — a case the verify of #$n added" >> regression-suite-smoke.md'
plan_to_don="$n_of"'; gh issue edit "$n" --repo o/r --remove-label owner:lead --add-label owner:don --add-label status:needs-approval'

# scenario <name> <function>: run it in its own world, in the background, at
# most scenario_jobs at once: the timing scenarios (trees, concurrent) measure
# a session starting inside another's sleep, and on a loaded machine every
# world's drivers, gh and git calls stretch that past the sleep
scenario_jobs=8
scenario() {
  while [ "$(jobs -rp | wc -l)" -ge "$scenario_jobs" ]; do sleep 0.2; done
  ( T="$T/$1"; mkdir -p "$T"; t0=$SECONDS; world; "$2"; echo "  ($1: $((SECONDS - t0))s)" >&2
    [ "$_fail" = 0 ] || { echo "  --- $1: the last driver run's output"; tail -15 "$T/loop.out" 2>/dev/null | sed 's/^/  | /'; }
    echo "$_pass $_fail" > "$T/tally" ) > "$T/$1.out" 2>&1 &
  scenarios="${scenarios:-} $1"
}

# a feature and its stages, and the hand-off event
fpv='{"event": "labeled", "label": {"name": "status:fixed-pending-verify"}}'
plan1='{"author": {"login": "dkackman"}, "body": "<!-- harnest:plan v1 -->\nplan"}, {"author": {"login": "dkackman"}, "body": "<!-- harnest:decomposed v1 -->"}'
specced="\"comments\": [$plan1, {\"author\": {\"login\": \"dkackman\"}, \"body\": \"<!-- harnest:specced v1 -->\"}]"
feat() { # feat <n> [extra label json] [total completed]: an approved, specced feature with owner:lead
  printf '{"number": %s, "state": "OPEN", "title": "feature %s", "labels": [{"name": "feature"}, {"name": "owner:lead"}, {"name": "status:plan-approved"}%s], %s, "subIssuesSummary": {"total": %s, "completed": %s}}' \
    "$1" "$1" "${2:+, $2}" "$specced" "${3:-1}" "${4:-0}"
}
stg() { # stg <n> <parent> [extra label json] [events json]
  printf '{"number": %s, "state": "OPEN", "title": "stage %s", "labels": [{"name": "feature"}, {"name": "stage"}, {"name": "owner:lead"}%s], "parent": {"number": %s}, "events": [%s]}' \
    "$1" "$1" "${3:+, $3}" "$2" "${4:-}"
}

# --- lib/board.sh: classify rows with the claim holder, and the queries
s_board() {
  board "[$(issue 1 owner:implementer), $(issue 2 owner:tester status:fixed-pending-verify target:mini-ai),
          $(issue 3 owner:don status:needs-approval), $(issue 4 owner:implementer backend:cuda target:lem)]"
  bsh() { (cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r TICKET_OWNER=dkackman \
            SOURCE_DIR="$T/src" PLUGIN_TREE="$T/plugin" LEAD_TREE="$T/lead" "$@"); }
  git -C "$T/src" worktree add -q --detach "$T/plugin" origin/develop 2>/dev/null
  out="$(bsh lib/board.sh lem)"; rc=$?
  eq  "board.sh: reads the board" 0 "$rc"
  has "board.sh: a fix, unclaimed" "$(printf '1\timplementer:fix\t-\tready\t-')" "$out"
  has "board.sh: mini-ai's claim holds it at wait on lem" "$(printf '2\twait\t-\ttarget:mini-ai holds it\tmini-ai')" "$out"
  has "board.sh: the mini-ai rows offer it" "$(printf '2\ttester:verify\t-\thanded off\tmini-ai')" "$(bsh lib/board.sh mini-ai)"
  has "board.sh: no backend is -" "$(printf '1\timplementer:fix\t-\tready\t-\t-')" "$out"
  # a fix is server-free (spec section 0): lem's claimed cuda fix is offered on mini-ai too
  has "board.sh: the backend column; a claimed cuda fix on mini-ai" "$(printf '4\timplementer:fix\t-\tready\tlem\tcuda')" "$(bsh lib/board.sh mini-ai)"
  FAKE_GH_FAIL=1 bsh lib/board.sh lem >/dev/null 2>&1; rc=$?
  eq  "board.sh: an unreadable board is exit 1" 1 "$rc"
  eq  "board.sh drain: work left" work "$(bsh lib/board.sh drain lem 2>/dev/null)"
  eq  "board.sh frozen: no freeze" 0 "$(bsh lib/board.sh frozen lem 2>/dev/null)"
  # run by hand it reads the server's own clone, ~/src/dkackman/dw-agent-mini-ai
  mkdir -p "$T/fh/src/dkackman"; git init -q -b develop "$T/fdw"; mkdir -p "$T/fdw/docs/stabilization"; echo x > "$T/fdw/docs/stabilization/FREEZE"
  git -C "$T/fdw" add -A; git -C "$T/fdw" -c user.name=t -c user.email=t@t commit -qm freeze
  git clone -q "$T/fdw" "$T/fh/src/dkackman/dw-agent-mini-ai"
  eq  "board.sh frozen: mini-ai's clone is the default" 1 "$(bsh env -u SOURCE_DIR -u HARNEST_DW_MIRROR HOME="$T/fh" lib/board.sh frozen mini-ai 2>/dev/null)"
  eq  "board.sh freeze: no release" "" "$(bsh lib/board.sh freeze lem 2>/dev/null)"
  has "board.sh status: status_board's rows" "#3    status:needs-approval" "$(bsh lib/board.sh status lem 2>/dev/null)"
  FAKE_GH_FAIL=1 bsh lib/board.sh status lem >/dev/null 2>&1; rc=$?
  eq  "board.sh status: unreadable is exit 1" 1 "$rc"
  hk="$(bsh lib/board.sh hk lem lead 2>/dev/null)"
  has "board.sh hk: the freeze" "$(printf 'frozen\t0')" "$hk"
  # the driver's board comes from the rows read (HARNEST_GITHUB_DW), not housekeeping
  fails "board.sh hk lead: no status lines" grep -q '^status' <<< "$hk"
  # rows with HARNEST_GITHUB_DW: the same read, for the dashboard's Board and Needs you
  gdw="$T/h/logs/loop/github-dw.json"; mkdir -p "$T/h/logs/loop"
  before="$(date +%s)"
  bsh env HARNEST_GITHUB_DW="$gdw" lib/board.sh lem >/dev/null 2>&1; rc=$?
  eq  "board.sh rows + HARNEST_GITHUB_DW: still reads" 0 "$rc"
  eq  "board.sh rows + HARNEST_GITHUB_DW: the file is 0600" 600 "$(stat -f %Lp "$gdw" 2>/dev/null || stat -c %a "$gdw")"
  eq  "board.sh rows + HARNEST_GITHUB_DW: at is this read's" 1 "$(jq --argjson b "$before" '.at >= $b | if . then 1 else 0 end' "$gdw")"
  eq  "board.sh rows + HARNEST_GITHUB_DW: one entry per open issue" "1 2 3 4" "$(jq -r '[.issues[].number] | sort | map(tostring) | join(" ")' "$gdw")"
  eq  "board.sh rows + HARNEST_GITHUB_DW: each entry's fields" "blockedBy labels number parent title updatedAt url" \
      "$(jq -r '.issues[0] | keys | join(" ")' "$gdw")"
  eq  "board.sh rows + HARNEST_GITHUB_DW: the status lines are status_board's" \
      "$(bsh lib/board.sh status lem 2>/dev/null)" "$(jq -r '.status[]' "$gdw")"
  bsh env HARNEST_GITHUB_DW="$gdw.bad" FAKE_GH_FAIL=1 lib/board.sh lem >/dev/null 2>&1
  fails "board.sh rows + HARNEST_GITHUB_DW: a failed read writes nothing" test -e "$gdw.bad"
  # an empty board is a read too: the file says so, or the card would keep the last issues
  board "[]"
  bsh env HARNEST_GITHUB_DW="$gdw" lib/board.sh lem >/dev/null 2>&1
  eq  "board.sh rows + HARNEST_GITHUB_DW: an empty board writes an empty read" "0 0" "$(jq -r '"\(.status | length) \(.issues | length)"' "$gdw")"
  fails "board.sh: a bad query is refused" bsh lib/board.sh bogus lem

  # drain: what is left, for the server asked about
  drain() { bsh lib/board.sh drain "$1" 2>/dev/null; }
  parked="$(issue 81 owner:don parked), $(issue 82 owner:don stabilization)"
  board "[$parked]"
  eq  "board.sh drain: only deferred issues left" "done" "$(drain lem)"
  board "[$(issue 83 owner:don status:needs-approval), $parked]"
  eq  "board.sh drain: a decision waits on Don" don "$(drain lem)"
  # a stage of a feature mini-ai claimed is out at lem's tester: the feature's close-out
  # comes back to mini-ai, so its drain waits (dw#1095, 2026-11-01)
  out_at_lem() { board "[$(feat 90 "{\"name\": \"$1\"}"),
    $(issue 91 feature stage owner:tester status:fixed-pending-verify target:lem | jq -c '. + {parent: {number: 90}}'), $parked]"; }
  out_at_lem target:mini-ai
  eq  "board.sh drain: a feature claimed here is out at another server" away "$(drain mini-ai)"
  eq  "board.sh drain: which has the work" work "$(drain lem)"
  # by hand beside lem's live loop: the design claimed here is this server's, another is lem's
  mkdir -p "$T/h/logs/.driver.lock"; echo "$$ run-loop" > "$T/h/logs/.driver.lock/owner"
  board "[$(issue 92 owner:lead idea target:mini-ai)]"
  eq  "board.sh drain: lem's loop is up, a design claimed here is ours" work "$(drain mini-ai)"
  board "[$(issue 92 owner:lead idea)]"
  eq  "board.sh drain: lem's loop is up, an unclaimed one is lem's" "done" "$(drain mini-ai)"
  rm -rf "$T/h/logs/.driver.lock"
  eq  "board.sh drain: with no loop on lem it is ours again" work "$(drain mini-ai)"
  out_at_lem target:lem
  eq  "board.sh drain: another server's feature is not waited for" "done" "$(drain mini-ai)"
  eq  "board.sh drain: a board it can't read is unknown" unknown "$(FAKE_GH_FAIL=1 drain lem)"

  # closures: each server's own, those not answered yet
  shut() { issue "$@" owner:tester wontfix | jq -c '.state = "CLOSED"'; }
  board "[$(shut 60 target:mini-ai), $(shut 61), $(shut 62)]"
  eq  "board.sh closures: an unclaimed one is lem's" "61 62" "$(bsh lib/board.sh closures lem | xargs)"
  eq  "board.sh closures: a claimed one is its server's" 60 "$(bsh lib/board.sh closures mini-ai | xargs)"
  eq  "board.sh closures: ONLY_ISSUES narrows them" 62 "$(bsh env ONLY_ISSUES=5,62 lib/board.sh closures lem | xargs)"
  echo 61 > "$T/h/logs/closures-seen"
  eq  "board.sh closures: one already handed to a session is not again" 62 "$(bsh lib/board.sh closures lem | xargs)"
  rm -f "$T/h/logs/closures-seen"
  # the 500 newest: past that, one is not seen
  board "$(jq -cn '[range(1; 502) | {number: ., state: "CLOSED", stateReason: "NOT_PLANNED", labels: [{name: "owner:tester"}, {name: "wontfix"}]}]')"
  eq  "board.sh closures: the window is the newest 500" "500 2 501" \
      "$(bsh lib/board.sh closures lem | awk 'NR == 1 { f = $1 } { l = $1 } END { print NR, f, l }')"

  # one poll's housekeeping reads the board once, not once a rule
  board "[$parked]"; : > "$FAKE_GH_LOG"
  bsh env FAKE_GH_LOG="$FAKE_GH_LOG" lib/board.sh hk lem lead >/dev/null 2>&1
  eq  "board.sh hk: at most 13 list calls" 1 "$(( $(grep -c 'issue list' "$FAKE_GH_LOG") <= 13 ))"
}
scenario board s_board

# --- A. a design and a verify at once; a deployed fix and a plugin-only one
# verify with no deploy; one gpu slot runs the two verifies one after the
# other; each verify's case lands on main from its own suite tree
s_concurrent() {
  commit dw/core.py "fix the crash (#11)" >/dev/null
  deployed_is_develop
  commit plugins/dw/README "skill wording (#12)" >/dev/null
  board "[$(issue 10 owner:lead idea), $(issue 11 owner:tester status:fixed-pending-verify), $(issue 12 owner:tester status:fixed-pending-verify)]"
  drv_start FAKE_CLAUDE_SLEEP=1.5 FAKE_CLAUDE_SLEEP_design=5 MAX_SESSIONS=3 \
    FAKE_CLAUDE_DO='case "$*" in *"VERIFY session"*) '"$add_case; $close_it"' ;; *"DESIGN session"*) '"$plan_to_don"' ;; esac' --
  until_ 20 started 2
  # a snapshot while a verify holds the gpu slot: a fixed sleep could land in
  # the gap between the two verifies, where the slot is rightly empty
  gpu_busy_snap() { snap_state state-mid.json && [ "$(jq -r '.servers.lem.slots[] | select(.resource == "gpu:lem") | .session.kind' "$T/state-mid.json")" = tester:verify ]; }
  until_ 10 gpu_busy_snap
  lockowner="$(cat "$T/h/logs/.driver.lock/owner" 2>/dev/null)"
  drv_wait; rc=$?
  eq  "loop: exits cleanly after MAX_SESSIONS" 0 "$rc"
  eq  "loop: three sessions" 3 "$(grep -c '^start' "$FAKE_CLAUDE_LOG")"
  ok  "loop: a design and a verify run at the same time" lt "$(starts design)" "$(ends verify | tail -1)"
  ok  "  (the verify started before the design ended)" lt "$(starts verify | head -1)" "$(ends design)"
  ok  "loop: one GPU slot - the second verify starts after the first ends" lt "$(ends verify | head -1)" "$(starts verify | sed -n 2p)"
  eq  "loop: a deployed fix and a plugin-only one verify with no deploy" "" "$(cat "$T/deploys")"
  eq  "loop: both verified" "CLOSED CLOSED" "$(jq -r '[.["o/r"][] | select(.number == 11 or .number == 12) | .state] | join(" ")' "$T/board.json")"
  eq  "loop: the lock says run-loop (shared-pass detection reads it)" "$drv run-loop" "$lockowner"
  has "loop: the claim label is made once at startup" "gh label create target:lem --repo o/r" "$(cat "$T/gh-calls")"
  eq  "loop: state.json mid-run - the gpu slot is busy" "tester:verify" "$(jq -r '.servers.lem.slots[] | select(.resource == "gpu:lem") | .session.kind' "$T/state-mid.json")"
  eq  "loop: state.json mid-run - and a shared slot" "lead:design" "$(jq -r '.shared.slots[0].session.kind' "$T/state-mid.json")"
  eq  "loop: state.json mid-run - the driver's pid, running" "$drv running" "$(jq -r '"\(.pid) \(.status)"' "$T/state-mid.json")"
  eq  "loop: state.json at exit - stopped" stopped "$(state .status)"
  eq  "loop: state.json at exit - three sessions, their cost" "3 0.75" "$(state '"\(.totals.sessions) \(.totals.cost)"')"
  ok  "loop: state.json has gpu samples" test "$(state '.gpu.lem.series | length')" -ge 1
  eq  "loop: the plugin tree follows develop" "$(git -C "$T/src" rev-parse --short origin/develop)" "$(git -C "$T/plugin" rev-parse --short HEAD)"
  has "loop: a verify runs in its own suite tree" "/.harnest-worktrees/h/item-" "$(awk '$1 == "start" && $3 == "verify" { print $4 }' "$FAKE_CLAUDE_LOG")"
  has "loop: its case landed on main" "regression: tester added case (#11)" "$(git -C "$T/h" log --format=%s main)"
  has "  with the line it added" "S-F911" "$(git -C "$T/h" show main:regression-suite-smoke.md)"
  has "  and the other's" "S-F912" "$(git -C "$T/h" show main:regression-suite-smoke.md)"
  eq  "  and the trees are gone" "" "$(ls "$T/.harnest-worktrees/h" 2>/dev/null)"
  eq  "loop: no audit warnings" "" "$(grep '\[audit\] WARNING' "$T/h/logs/loop.log")"
  eq  "loop: the lock is released at exit" "" "$(ls -d "$T/h/logs/.driver.lock" 2>/dev/null)"
}
scenario concurrent s_concurrent

# --- B. two fixes merge and are handed off while an answer session (a gpu
# session, on a server that runs develop) runs, and lem doesn't run them:
# one deploy, after the answer ends and before either verify
s_deploy() {
  board "[$(issue 20 owner:tester status:needs-info), $(issue 21 owner:don status:needs-approval), $(issue 22 owner:don status:needs-approval)]"
  merge="git -C '$T/seed' pull -q origin develop"
  for i in 21 22; do merge="$merge; echo $i >> '$T/seed/dw/core.py'; git -C '$T/seed' -c user.name=t -c user.email=t@t commit -qam 'fix (#$i)'"; done
  merge="$merge; git -C '$T/seed' push -q origin HEAD:develop"
  handoff="$merge"'; for i in 21 22; do gh issue edit $i --repo o/r --remove-label owner:don --remove-label status:needs-approval --add-label owner:tester --add-label status:fixed-pending-verify; done'
  drv_start LOOP_POLL_SECS=1 FAKE_CLAUDE_SLEEP=1.5 FAKE_CLAUDE_DO="$close_it" FAKE_CLAUDE_FIRST='case "$*" in *"ANSWER session"*) '"$handoff"' ;; esac' -- --once
  until_ 20 deploy_state "draining 21 22"
  snap_state state-mid.json
  drv_wait
  eq  "deploy: exits cleanly" 0 $?
  eq  "deploy: state.json shows the drain and who waits" "draining 21 22" "$(jq -r '"\(.servers.lem.deploy.state) \(.servers.lem.deploy.waiting | join(" "))"' "$T/state-mid.json")"
  eq  "deploy: one deploy for two hand-offs" 1 "$(grep -c 'lem deploy.sh' "$T/deploys")"
  dep="$(awk '{ print $1; exit }' "$T/deploys")"
  ok  "deploy: waits for the running answer session" lt "$(ends answer)" "$dep"
  ok  "deploy: before the first verify" lt "$dep" "$(starts verify | head -1)"
  ok  "deploy: one GPU slot - the verifies run one after the other" lt "$(ends verify | head -1)" "$(starts verify | sed -n 2p)"
  eq  "deploy: both verified" "CLOSED CLOSED" "$(jq -r '[.["o/r"][] | select(.number == 21 or .number == 22) | .state] | join(" ")' "$T/board.json")"
  eq  "deploy: lem runs develop now" "$(git -C "$T/src" rev-parse --short origin/develop)" "$(cat "$T/lem-head")"
  eq  "deploy: state.json has the deploy" "true idle" "$(state '"\(.servers.lem.deploy.last.ok) \(.servers.lem.deploy.state)"')"
  has "deploy: the verify prompt names what lem runs now" "lem is running: develop @ $(cat "$T/lem-head")" "$(cat "$FAKE_CLAUDE_LOG.argv")"
}
scenario deploy s_deploy

# --- C. a deploy that fails twice parks the verify that waits for it (and
# the server stays down, so gpu:lem stays held)
s_deploy_fails() {
  touch "$T/deploy-fails" "$T/health-down"
  commit dw/core.py "fix three (#31)" >/dev/null
  board "[$(issue 31 owner:tester status:fixed-pending-verify)]"
  run DEPLOY_RETRY_SECS=1 DEPLOY_VERIFY_SECS=1 -- --once
  eq  "failed deploy: exits cleanly" 0 $?
  eq  "failed deploy: tried, then once more" 2 "$(grep -c 'lem deploy.sh' "$T/deploys")"
  eq  "failed deploy: parked with Don" "owner:don,status:fixed-pending-verify,status:needs-approval" "$(labels_of 31)"
  has "failed deploy: an environment reason" "Kind:** environment" "$(jq -r '.["o/r"][0].comments[-1].body' "$T/board.json")"
  fails "failed deploy: not counted deployed" grep -q "counting it deployed" "$T/h/logs/loop.log"
  eq  "failed deploy: no session ran" 0 "$(grep -c '^start' "$FAKE_CLAUDE_LOG")"
  eq  "failed deploy: state.json says failed" "failed false" "$(state '"\(.servers.lem.deploy.state) \(.servers.lem.deploy.last.ok)"')"
}
scenario deploy-fails s_deploy_fails

# --- C1. deploy.sh exits 1 although lem came up at develop (its health loop
# raced the restart): counted deployed - no retry, no park, the verify runs
s_deploy_false_fails() {
  touch "$T/deploy-false-fails"
  commit dw/core.py "fix five (#33)" >/dev/null
  board "[$(issue 33 owner:tester status:fixed-pending-verify)]"
  run DEPLOY_RETRY_SECS=1 DEPLOY_VERIFY_SECS=5 FAKE_CLAUDE_DO="$close_it" -- --once
  eq  "false deploy failure: exits cleanly" 0 $?
  eq  "  deployed once, no retry" 1 "$(grep -c 'lem deploy.sh' "$T/deploys")"
  has "  said it counts it deployed" "deploy.sh reported failure but lem is healthy at $(git -C "$T/src" rev-parse --short origin/develop): counting it deployed" "$(cat "$T/h/logs/loop.log")"
  fails "  not parked" grep -q "failed twice" "$T/h/logs/loop.log"
  eq  "  the verify ran" verify "$(awk '$1 == "start" { print $3 }' "$FAKE_CLAUDE_LOG")"
  eq  "  state.json: the deploy is ok" "true idle" "$(state '"\(.servers.lem.deploy.last.ok) \(.servers.lem.deploy.state)"')"
}
scenario deploy-false-fails s_deploy_false_fails

# --- C1b. harnest#501: a job on lem holds the deploy off (deploy.sh is not even
# run), then one that slips in makes deploy.sh leave the old process up: no
# failure, no park, and the verify runs only after the restart
s_deploy_busy() {
  touch "$T/lem-job" "$T/deploy-refuses"
  commit dw/core.py "fix six (#34)" >/dev/null
  board "[$(issue 34 owner:tester status:fixed-pending-verify)]"
  drv_start LOOP_POLL_SECS=1 DEPLOY_RETRY_SECS=600 FAKE_CLAUDE_DO="$close_it" -- --once
  until_ 20 grep -q "running job j7: the deploy waits for it" "$T/h/logs/loop.log"
  eq  "busy deploy: deploy.sh is not run while the job runs" "" "$(cat "$T/deploys")"
  rm "$T/lem-job"
  drv_wait
  eq  "busy deploy: exits cleanly" 0 $?
  eq  "  refused once, then deployed" 2 "$(grep -c 'lem deploy.sh' "$T/deploys")"
  has "  a refused restart keeps the old head" "it still runs develop @ " "$(cat "$T/h/logs/loop.log")"
  fails "  neither counts as a failure" grep -q "deploy to lem failed" "$T/h/logs/loop.log"
  ok  "  the verify ran after the restart" lt "$(awk '{ print $1; exit }' "$T/deploy-ends")" "$(starts verify | head -1)"
  eq  "  not parked" "CLOSED" "$(jq -r '.["o/r"][0].state' "$T/board.json")"
  fails "  no old-head mark is left" test -e "$T/h/logs/.deploy-unrestarted"
  eq  "  state.json: the deploy is ok" "true idle" "$(state '"\(.servers.lem.deploy.last.ok) \(.servers.lem.deploy.state)"')"
}
scenario deploy-busy s_deploy_busy

# --- C2. a deploy that moves lem's head and then fails (lem stops answering):
# gpu:lem stays held through the retry window and the retry, and after the
# park until lem answers its preflight again; only then does a gpu session
# (a closures pass) start
s_deploy_moves() {
  touch "$T/deploy-moves-fails"
  commit dw/core.py "fix four (#91)" >/dev/null
  board "[$(issue 91 owner:tester status:fixed-pending-verify),
          {\"number\": 95, \"state\": \"CLOSED\", \"stateReason\": \"NOT_PLANNED\", \"labels\": [{\"name\": \"owner:tester\"}, {\"name\": \"wontfix\"}]}]"
  drv_start LOOP_POLL_SECS=1 DEPLOY_RETRY_SECS=2 DEPLOY_VERIFY_SECS=1 MAX_SESSIONS=1 --
  until_ 30 grep -q 'failed twice' "$T/h/logs/loop.log"
  until_ 20 grep -q 'lem still fails its preflight' "$T/h/logs/loop.log"   # a housekeeping pass has checked it
  sleep 2
  eq  "moved then failed: no gpu session through the retry and the park" 0 "$(grep -c '^start' "$FAKE_CLAUDE_LOG")"
  eq  "  the deploy was tried twice" 2 "$(grep -c 'lem deploy.sh' "$T/deploys")"
  eq  "  state.json: what lem runs is unknown, the gate failed" "unknown failed" "$(state '"\(.servers.lem.deployed) \(.servers.lem.deploy.state)"')"
  has "  said the preflight still fails" "lem still fails its preflight" "$(cat "$T/h/logs/loop.log")"
  python3 -c 'import time; print(time.time())' > "$T/health-back"; rm -f "$T/health-down"
  drv_wait
  eq  "moved then failed: exits cleanly" 0 $?
  eq  "  parked the verify with Don" "owner:don,status:fixed-pending-verify,status:needs-approval" "$(labels_of 91)"
  has "  gpu:lem free again once lem answers" "lem passes its preflight again" "$(cat "$T/h/logs/loop.log")"
  eq  "  then the closures pass ran" closures "$(awk '$1 == "start" { print $3 }' "$FAKE_CLAUDE_LOG")"
  ok  "  only after lem answered" lt "$(cat "$T/health-back")" "$(starts closures)"
  eq  "  and the head was read again" "$(git -C "$T/src" rev-parse --short origin/develop)" "$(state .servers.lem.deployed)"
}
scenario deploy-moves s_deploy_moves

# --- C3. SIGTERM while a deploy runs: the driver waits for it, holding the
# lock, then exits
s_sigterm_deploy() {
  echo 3 > "$T/deploy-sleep"
  commit dw/core.py "fix five (#101)" >/dev/null
  board "[$(issue 101 owner:tester status:fixed-pending-verify)]"
  drv_start LOOP_POLL_SECS=1 SESSION_KILL_SECS=1 CHILD_DRIVER_KILL_SECS=1 -- --once
  until_ 20 test -s "$T/deploys"
  kill -TERM "$drv"
  sleep 1
  lock_mid="$(ls -d "$T/h/logs/.driver.lock" 2>/dev/null)"
  drv_wait 20; rc=$?
  eq  "SIGTERM mid-deploy: exits 143" 143 "$rc"
  has "  said it waits for the deploy" "waiting for the deploy to lem to finish" "$(cat "$T/h/logs/loop.log")"
  eq  "  kept the lock while it waited" "$T/h/logs/.driver.lock" "$lock_mid"
  eq  "  the deploy ran to its end" 1 "$(grep -c 'deploy.sh ended' "$T/deploy-ends" 2>/dev/null)"
  has "  then said so" "the deploy to lem finished" "$(cat "$T/h/logs/loop.log")"
  eq  "  no verify started" 0 "$(grep -c '^start' "$FAKE_CLAUDE_LOG")"
  eq  "  the lock is released at exit" "" "$(ls -d "$T/h/logs/.driver.lock" 2>/dev/null)"
}
scenario sigterm-deploy s_sigterm_deploy

# --- C4. a verify that starts while a spec runs (on a free slot) still gets
# a plugin tree refreshed to develop; the spec reads a tree of its own
s_trees() {
  board "[$(issue 110 owner:tester status:needs-spec), $(issue 111 owner:don status:needs-approval)]"
  skill="git -C '$T/seed' pull -q origin develop; echo s >> '$T/seed/plugins/dw/README'"
  skill="$skill; git -C '$T/seed' -c user.name=t -c user.email=t@t commit -qam 'skill wording (#111)'; git -C '$T/seed' push -q origin HEAD:develop"
  skill="$skill"'; gh issue edit 111 --repo o/r --remove-label owner:don --remove-label status:needs-approval --add-label owner:tester --add-label status:fixed-pending-verify'
  # the spec ends only once the verify has started, or after 60 s: a fixed sleep lost the race on a busy machine
  skill="$skill"'; i=0; while [ $i -lt 600 ] && ! grep -q "^start .* verify" "$FAKE_CLAUDE_LOG"; do sleep 0.1; i=$((i + 1)); done'
  where='d="$(printf "%s" "$*" | grep -oE -- "--plugin-dir [^ ]+" | head -1 | cut -d" " -f2)"; echo "$kind $d $(git -C "$d" rev-parse --short HEAD)" >> '"'$T/trees'"
  drv_start LOOP_POLL_SECS=1 FAKE_CLAUDE_SLEEP=0.5 \
    FAKE_CLAUDE_FIRST="$where; case \"\$*\" in *\"SPEC session\"*) $skill ;; esac" -- --once
  drv_wait 90
  eq  "trees: exits cleanly" 0 $?
  dev="$(git -C "$T/src" rev-parse --short origin/develop)"
  eq  "trees: the verify loads the gpu tree at develop, refreshed beside the spec" "verify $T/plugin/plugins/dw $dev" "$(grep '^verify' "$T/trees")"
  has "trees: the spec loads a tree of its own" "spec $T/plugin-free/plugins/dw" "$(grep '^spec' "$T/trees")"
  ok  "  (the verify started while the spec ran)" lt "$(starts verify)" "$(ends spec)"
}
scenario trees s_trees

# --- the dashboard's Board and "Needs you" come from one read: the lead's board read
# writes logs/loop/github.json and state.json's board, with the same epoch
s_github() {
  board "[$(issue 60 owner:don status:needs-approval), $(issue 61 owner:don parked)]" "[$(issue 70 owner:don)]"
  run -- --once
  eq  "github: exits cleanly" 0 $?
  g="$T/h/logs/loop/github.json"
  eq  "github: state.json's board is the read's" "60 61" "$(state '[.board.rows[][0]] | sort | map(tostring) | join(" ")')"
  eq  "github: github.json's dw items are the owner:don issues" "dw#60 dw#61" "$(jq -r '[.items[] | select(.repo == "dw") | "dw#\(.number)"] | sort | join(" ")' "$g")"
  eq  "github: one read for both cards" "$(state .board.fetched)" "$(jq -r .fetched "$g")"
  eq  "github: github.json is 0600" 600 "$(stat -f %Lp "$g" 2>/dev/null || stat -c %a "$g")"
}
scenario github s_github

# --- D. a GitHub outage starts nothing; a lock left by a dead driver is taken over
s_outage() {
  mkdir "$T/h/logs/.driver.lock"; echo "999999 run-loop" > "$T/h/logs/.driver.lock/owner"
  board "[$(issue 41 owner:implementer)]"
  run FAKE_GH_FAIL=1 -- --once
  eq  "outage: exits cleanly" 0 $?
  eq  "outage: no session" 0 "$(grep -c '^start' "$FAKE_CLAUDE_LOG")"
  eq  "outage: state.json says the board is unreadable" false "$(state .board_readable)"
  has "stale lock: taken over" "[lock] taking over a stale lock from '999999 run-loop'" "$(cat "$T/h/logs/loop.log")"
  eq  "stale lock: released at exit" "" "$(ls -d "$T/h/logs/.driver.lock" 2>/dev/null)"
}
scenario outage s_outage

# --- E. stop-after-cycle.mini-ai stops mini-ai only: its lock goes, lem's
# stays and lem keeps working; an unclaimed design goes to lem (shared)
s_stop_one() {
  board "[$(issue 50 owner:implementer), $(issue 51 owner:lead idea)]"
  touch "$T/h/logs/stop-after-cycle.mini-ai"
  drv_start FAKE_CLAUDE_SLEEP=2 MAX_SESSIONS=2 FAKE_CLAUDE_DO="$close_it" -- --servers lem,mini-ai
  until_ 20 started 1
  until_ 5 test ! -e "$T/h/logs/.driver.lock.mini-ai"
  eq  "stop one server: the mini-ai lock is released" "" "$(ls -d "$T/h/logs/.driver.lock.mini-ai" 2>/dev/null)"
  eq  "  and its flag consumed" "" "$(ls "$T/h/logs/stop-after-cycle.mini-ai" 2>/dev/null)"
  ok  "  the driver keeps running" kill -0 "$drv"
  eq  "  holding lem's lock" "$drv run-loop" "$(cat "$T/h/logs/.driver.lock/owner" 2>/dev/null)"
  drv_wait
  eq  "stop one server: exits cleanly" 0 $?
  eq  "stop one server: lem ran the fix and the design" "design lem fix lem" "$(awk '$1 == "start" { print $3, $5 }' "$FAKE_CLAUDE_LOG" | sort | tr '\n' ' ' | sed 's/ $//')"
  has "stop one server: said so" "mini-ai: no longer driven (stop-after-cycle)" "$(cat "$T/h/logs/loop.mini-ai.log")"
}
scenario stop-one s_stop_one

# --- F. SIGTERM: the sessions are killed within the bounds, the lock released
s_sigterm() {
  board "[$(issue 60 owner:implementer), $(issue 61 owner:tester status:fixed-pending-verify)]"
  drv_start FAKE_CLAUDE_SLEEP=30.8 SESSION_KILL_SECS=2 CHILD_DRIVER_KILL_SECS=3 -- --once
  until_ 20 started 2
  items="$(pgrep -P "$drv" -f harness.passes)"
  eq  "SIGTERM: two items were running" 2 "$(wc -w <<< "$items" | tr -d ' ')"
  kill -TERM "$drv"
  k0=$SECONDS
  drv_wait 10; rc=$?
  eq  "SIGTERM: the driver exits 143" 143 "$rc"
  ok  "SIGTERM: within the kill bounds" test $((SECONDS - k0)) -le 5
  eq  "SIGTERM: no claude child is left" "" "$(pgrep -f 'sleep 30.8')"
  eq  "SIGTERM: no item is left" "" "$(for p in $items; do kill -0 "$p" 2>/dev/null && echo "$p"; done)"
  eq  "SIGTERM: the lock is released" "" "$(ls -d "$T/h/logs/.driver.lock" 2>/dev/null)"
  eq  "SIGTERM: state.json says stopped" stopped "$(state .status)"
  pkill -f 'sleep 30.8' 2>/dev/null
}
scenario sigterm s_sigterm

# --- G. a rate limit pauses every dispatch: the design that becomes ready
# while the fix's session is turned away starts only after the reset
s_ratelimit() {
  board "[$(issue 70 owner:implementer), $(issue 71 owner:don status:needs-approval)]"
  to_design='gh issue edit 71 --repo o/r --remove-label owner:don --remove-label status:needs-approval --add-label owner:lead --add-label idea'
  drv_start LOOP_POLL_SECS=1 FAKE_CLAUDE_SLEEP=0 MAX_SESSIONS=2 FAKE_CLAUDE_REJECT="$T/rejected" FAKE_CLAUDE_REJECT_IN=3 \
    FAKE_CLAUDE_ON_REJECT="$to_design" FAKE_CLAUDE_DO="$close_it" --
  until_ 20 test -s "$T/rejected"; sleep 1.2
  snap_state state-mid.json
  drv_wait
  eq  "rate limit: exits cleanly" 0 $?
  eq  "rate limit: state.json says paused" paused-rate-limit "$(jq -r .status "$T/state-mid.json")"
  has "rate limit: logged" "[loop] rate limit rejected: no session starts until" "$(cat "$T/h/logs/loop.log")"
  ok  "rate limit: the design starts after the reset, not at the next poll" ge_by "$(cat "$T/rejected")" "$(starts design)" 2.5
}
scenario ratelimit s_ratelimit

# --- H. the standing task: only once lem has nothing queued and the gap has
# passed; never while the gap hasn't
s_task() {
  board "[$(issue 80 owner:tester status:fixed-pending-verify)]"
  run FAKE_CLAUDE_SLEEP=0.5 FAKE_CLAUDE_DO='case "$*" in *"VERIFY session"*) '"$close_it"' ;; esac' TESTER_TASK_GAP_SECS=0 -- --once
  eq  "standing task: exits cleanly" 0 $?
  eq  "standing task: the verify, then the task" "verify task" "$(awk '$1 == "start" { print $3 }' "$FAKE_CLAUDE_LOG" | tr '\n' ' ' | sed 's/ $//')"
  ok  "standing task: only after the verify ended (lem idle, nothing queued)" lt "$(ends verify)" "$(starts task)"
  : > "$FAKE_CLAUDE_LOG"
  board "[]"
  run TESTER_TASK_GAP_SECS=3600 -- --once
  eq  "standing task: not before the gap has passed" "" "$(grep '^start' "$FAKE_CLAUDE_LOG")"
  # a wontfix closure the tester hasn't seen gets its own closures session
  board '[{"number": 85, "state": "CLOSED", "stateReason": "NOT_PLANNED", "labels": [{"name": "owner:tester"}, {"name": "wontfix"}]}]'
  run TESTER_TASK_GAP_SECS=3600 -- --once
  eq  "closures: one closures session" "closures" "$(awk '$1 == "start" { print $3 }' "$FAKE_CLAUDE_LOG")"
  eq  "closures: marked seen" 85 "$(cat "$T/h/logs/closures-seen" 2>/dev/null)"
}
scenario task s_task

# --- I. two suite writers at once (a spec on a free slot, a verify on the gpu
# slot): when both add a new case under the same ID, both land and the later
# one is renumbered, said on its issue; when both edit the same line, one lands
# and the other conflicts and is kept on a branch, said in the log and in state.json
same_id='echo "### S-F9001 — a case added by one of two sessions" >> regression-suite-smoke.md'
edit_line="$n_of"'; sed -i "" "1s/\$/ edited by #$n/" regression-suite-smoke.md'
s_suite_conflict() {
  board "[$(issue 130 owner:tester status:needs-spec), $(issue 131 owner:tester status:fixed-pending-verify)]"
  run FAKE_CLAUDE_SLEEP=1 FAKE_CLAUDE_DO="$same_id" -- --once
  eq  "same new id: exits cleanly" 0 $?
  eq  "same new id: the spec and the verify ran at once" "spec verify" "$(awk '$1 == "start" { print $3 }' "$FAKE_CLAUDE_LOG" | sort | tr '\n' ' ' | sed 's/ $//')"
  eq  "same new id: both landed" 2 "$(git -C "$T/h" log --format=%s main | grep -c 'regression: tester added case')"
  eq  "  the id once" 1 "$(git -C "$T/h" show main:regression-suite-smoke.md | grep -c '^### S-F9001 ')"
  eq  "  and the other renumbered past it" 2 "$(git -C "$T/h" show main:regression-suite-smoke.md | grep -c '^### S-F[0-9]* — a case added by one of two sessions')"
  has "  said in the log" "[audit] suite: renumbered S-F9001 -> S-F9002" "$(cat "$T/h/logs/loop.log")"
  eq  "  and on its issue" 1 "$(jq '[.["o/r"][].comments[]?.body | select(contains("<!-- harnest:suite-renumbered -->"))] | length' "$T/board.json")"
  eq  "  no conflict branch" 0 "$(git -C "$T/h" branch --list 'suite-conflict/*' | wc -l | tr -d ' ')"
  : > "$FAKE_CLAUDE_LOG"
  board "[$(issue 132 owner:tester status:needs-spec), $(issue 133 owner:tester status:fixed-pending-verify)]"
  run FAKE_CLAUDE_SLEEP=1 FAKE_CLAUDE_DO="$edit_line" -- --once
  eq  "suite conflict: exits cleanly" 0 $?
  eq  "suite conflict: one landed" 3 "$(git -C "$T/h" log --format=%s main | grep -c 'regression: tester added case')"
  eq  "suite conflict: the other is kept on a branch" 1 "$(git -C "$T/h" branch --list 'suite-conflict/*' | wc -l | tr -d ' ')"
  has "suite conflict: said loudly" "[audit] WARNING: tester:#13" "$(cat "$T/h/logs/loop.log")"
  eq  "suite conflict: state.json has it for Don" "conflict" "$(state '.suite.problems[0].result')"
  has "  with its branch" "suite-conflict/item-" "$(state '.suite.problems[0].branch')"
}
scenario suite-conflict s_suite_conflict

# --- J. the curator: a suite-change request runs in a tree, and its approved
# removal lands on main at info level, under the curator's land note
s_curator() {
  board "[$(issue 160 owner:tester status:fixed-pending-verify docs-review)]" '[{"number": 5, "state": "OPEN", "title": "drop a case", "author": {"login": "dkackman"}, "labels": [{"name": "suite"}]}]'
  git -C "$T/h" show main:regression-suite-smoke.md | head -1 > /dev/null
  run FAKE_CLAUDE_DO='case "$*" in *"REVIEW session for suite-change request #5"*) sed -i "" "\$d" regression-suite-smoke.md; gh issue close 5 --repo h/r --reason completed ;; esac' -- --once
  eq  "curator: exits cleanly" 0 $?
  eq  "curator: one curator session (and the docs review)" "docs other" "$(awk '$1 == "start" { print $3 }' "$FAKE_CLAUDE_LOG" | sort | tr '\n' ' ' | sed 's/ $//')"
  has "curator: ran in its own tree" "/.harnest-worktrees/h/item-" "$(awk '$1 == "start" && $3 == "other" { print $4 }' "$FAKE_CLAUDE_LOG")"
  rtree="$(awk '$1 == "start" && $3 == "docs" { print $4 }' "$FAKE_CLAUDE_LOG")"
  case "$rtree" in "$T/plugin-review-s"[0-9]*) rtree_ok=1 ;; *) rtree_ok="$rtree" ;; esac
  eq  "reviewer: reads a merged tree of its own, not the tester's plugin tree" 1 "$rtree_ok"
  has "  at develop" "reviewer tree: origin/develop @ $(git -C "$T/src" rev-parse --short origin/develop) ($rtree)" "$(cat "$T/h/logs/loop.log")"
  fails "  removed when the review ended" test -e "$rtree"
  eq  "curator: its change landed on main" "curator: applied h/r#5" "$(git -C "$T/h" log -1 --format=%s main)"
  has "curator: the removal is logged as approved" "[audit] curator removed lines from regression-suite-smoke.md" "$(cat "$T/h/logs/loop.log")"
  eq  "curator: no warning" "" "$(grep '\[audit\] WARNING' "$T/h/logs/loop.log")"
}
scenario curator s_curator

# --- J2. a ruling that applies some items and escalates the rest leaves the
# request open with owner:don: the removal still lands at info level, under
# a subject that says "in part"
s_curator_part() {
  board "[]" '[{"number": 5, "state": "OPEN", "title": "drop a case", "author": {"login": "dkackman"}, "labels": [{"name": "suite"}]}]'
  run FAKE_CLAUDE_DO='case "$*" in *"REVIEW session for suite-change request #5"*) sed -i "" "\$d" regression-suite-smoke.md; gh issue edit 5 --repo h/r --add-label owner:don ;; esac' -- --once
  eq  "curator in part: exits cleanly" 0 $?
  eq  "curator in part: its change landed on main" "curator: applied h/r#5 in part" "$(git -C "$T/h" log -1 --format=%s main)"
  has "curator in part: the removal is logged as approved" "[audit] curator removed lines from regression-suite-smoke.md" "$(cat "$T/h/logs/loop.log")"
  eq  "curator in part: no warning" "" "$(grep '\[audit\] WARNING' "$T/h/logs/loop.log")"
  eq  "curator in part: the request is still open, with Don" "OPEN owner:don" "$(jq -r '.["h/r"][] | select(.number == 5) | .state + " " + ([.labels[].name | select(startswith("owner:"))] | join(","))' "$T/board.json")"
}
scenario curator-part s_curator_part

# --- K. the nightly regression: once due, it waits for the gpu slot, runs as
# a child under the loop's own lock, once a day
s_nightly() {
  printf '# tiny\n## Fixtures\nnone\n### S-F001 — first\nsteps\n' > "$T/h/regression-suite-tiny.md"
  git -C "$T/h" add regression-suite-tiny.md; git -C "$T/h" -c user.name=t -c user.email=t@t commit -qm tiny
  board "[$(issue 140 owner:tester status:fixed-pending-verify)]"
  nightly=(REGRESSION_NIGHTLY_AT=0 "REGRESSION_NIGHTLY_LEVEL=smoke regression-suite-tiny.md" CASES_PER_SESSION=0)
  run "${nightly[@]}" FAKE_CLAUDE_SLEEP=0.5 FAKE_CLAUDE_DO='case "$*" in *"VERIFY session"*) '"$close_it"' ;; esac' -- --once
  eq  "nightly: exits cleanly" 0 $?
  has "nightly: ran" "[nightly] run-regression.sh smoke regression-suite-tiny.md" "$(cat "$T/h/logs/loop.log")"
  has "nightly: under the loop's lock, not waiting on it" "run-regression runs under" "$(cat "$T/h/logs/loop.log")"
  has "nightly: the level ran, logged apart" "regression run (" "$(cat "$T/h/logs/nightly-regression.log")"
  eq  "nightly: the verify ran too" 1 "$(grep -c '^start [0-9.]* verify' "$FAKE_CLAUDE_LOG")"
  v0="$(starts verify)" v1="$(ends verify)" r0="$(awk '$1 == "start" && $3 == "other" { print $2; exit }' "$FAKE_CLAUDE_LOG")"
  if lt "$v0" "$r0"; then ok "nightly: never beside a gpu session" lt "$v1" "$r0"
  else ok "nightly: never beside a gpu session" lt "$(awk '$1 == "end" && $3 == "other" { t = $2 } END { print t }' "$FAKE_CLAUDE_LOG")" "$v0"; fi
  run "${nightly[@]}" -- --once
  eq  "nightly: once a day" 1 "$(grep -c '\[nightly\] run-regression' "$T/h/logs/loop.log")"
}
scenario nightly s_nightly

# --- L. DRAIN=1 works the board and exits once only deferred issues are left;
# --only runs only the queues it names
s_drain() {
  board "[$(issue 150 owner:implementer), $(issue 151 owner:don parked)]"
  run DRAIN=1 FAKE_CLAUDE_DO="$close_it" --
  eq  "drain: exits cleanly" 0 $?
  eq  "drain: the fix ran" "fix" "$(awk '$1 == "start" { print $3 }' "$FAKE_CLAUDE_LOG")"
  has "drain: then stops" "[loop] drain: nothing left but deferred issues, exiting" "$(cat "$T/h/logs/loop.log")"
  : > "$FAKE_CLAUDE_LOG"
  board "[$(issue 152 owner:implementer), $(issue 153 owner:lead idea)]"
  run -- --once --only lead:design
  eq  "--only: only the queues named" "design" "$(awk '$1 == "start" { print $3 }' "$FAKE_CLAUDE_LOG")"
  # DRAIN=1 with today's DAY_BUDGET_USD already spent: nothing starts, and it exits
  : > "$FAKE_CLAUDE_LOG"
  printf '%s\t%s\t5.00\timplementer:#1\n' "$(date +%F)" "$(date +%s)" >> "$T/h/logs/spend.tsv"
  board "[$(issue 154 owner:implementer)]"
  run DRAIN=1 DAY_BUDGET_USD=1 --
  eq  "budget drain: exits cleanly" 0 $?
  eq  "budget drain: no session started" "" "$(cat "$FAKE_CLAUDE_LOG")"
  has "budget drain: says why" "[loop] day budget reached; drain: exiting" "$(cat "$T/h/logs/loop.log")"
}
scenario drain s_drain

# --- M. run-features.sh beside a live loop (R17 1b): the thin wrapper over the
# driver with only the design queues takes no server lock, leaves the loop's
# stop flag and state.json alone, deploys nothing, and designs in a lead tree
# of its own
s_features() {
  sleep 120 & live=$!
  mkdir "$T/h/logs/.driver.lock"; echo "$live run-loop" > "$T/h/logs/.driver.lock/owner"
  touch "$T/h/logs/stop-after-cycle"
  mkdir -p "$T/h/logs/loop"; echo '{"live": true}' > "$T/h/logs/loop/state.json"
  board "[$(issue 160 owner:lead idea), $(issue 161 owner:implementer), $(issue 162 owner:lead idea)]"
  (cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r TICKET_OWNER=dkackman \
     SOURCE_DIR="$T/src" PLUGIN_TREE="$T/plugin" LEAD_TREE="$T/lead" SESSION_RETRY_PAUSE_SECS=0 \
     LOOP_POLL_SECS=5 ONLY_ISSUES=160 FAKE_CLAUDE_DO="$plan_to_don" ./run-features.sh) > "$T/loop.out" 2>&1
  eq  "run-features: exits cleanly" 0 $?
  eq  "run-features: designs only the issue named" "design" "$(awk '$1 == "start" { print $3 }' "$FAKE_CLAUDE_LOG")"
  has "  for #160, which it handed to Don" "owner:don" "$(labels_of 160)"
  eq  "  in a lead tree of its own" "$T/lead-hand-s1" "$(awk '$1 == "start" { print $4 }' "$FAKE_CLAUDE_LOG")"
  eq  "run-features: the live loop's lock is untouched" "$live run-loop" "$(cat "$T/h/logs/.driver.lock/owner" 2>/dev/null)"
  ok  "  and so is its stop flag" test -e "$T/h/logs/stop-after-cycle"
  eq  "  and its state.json" '{"live": true}' "$(cat "$T/h/logs/loop/state.json")"
  eq  "run-features: nothing deployed" "" "$(cat "$T/deploys")"
  kill "$live" 2>/dev/null
}
scenario features s_features

# --- the lead pool: design and decompose share LOOP_LEAD_SLOTS units for every
# server, each reading its slot's own tree (<LEAD_TREE>-s<N>) of the primary's
# SOURCE_DIR, reset to origin/develop before it starts; a third design waits
s_parallel_lead() {
  board "[$(issue 170 owner:lead idea), $(issue 171 owner:lead idea target:mini-ai), $(issue 172 owner:lead idea)]"
  run LOOP_LEAD_SLOTS=2 FAKE_CLAUDE_SLEEP=3 FAKE_CLAUDE_DO="$plan_to_don" -- --servers lem,mini-ai --once
  eq  "lead pool: exits cleanly" 0 $?
  eq  "lead pool: three designs" 3 "$(starts design | wc -l | tr -d ' ')"
  ok  "lead pool: two run at once" lt "$(starts design | sort -n | sed -n 2p)" "$(ends design | sort -n | head -1)"
  ok  "lead pool: the third waits for a slot" lt "$(ends design | sort -n | head -1)" "$(starts design | sort -n | sed -n 3p)"
  eq  "lead pool: each in its slot's tree" "$T/lead-s1 $T/lead-s2" \
      "$(awk '$1 == "start" && $3 == "design" { print $4 }' "$FAKE_CLAUDE_LOG" | sort -u | tr '\n' ' ' | sed 's/ $//')"
  eq  "  the trees are the primary's checkout's" 2 "$(git -C "$T/src" worktree list | grep -c -- '/lead-s')"
  eq  "  none of mini-ai's clone" "" "$(ls -d "$T"/lead-mini-ai* 2>/dev/null)"
  eq  "  kept at origin/develop" "$(git -C "$T/src" rev-parse origin/develop)" "$(git -C "$T/lead-s2" rev-parse HEAD)"
  eq  "lead pool: all three with Don" "owner:don owner:don owner:don" \
      "$(for n in 170 171 172; do labels_of "$n" | tr ',' '\n' | grep '^owner:'; done | tr '\n' ' ' | sed 's/ $//')"
}
scenario parallel-lead s_parallel_lead

# --- R17 1b: the code passes (implementer:fix, lead:build, lead:closeout) run
# as `python3 -m harness.passes.code`, item by item. The
# numbers are those of the bash loop's scenarios they were ported from.
with_events() { jq -c --argjson e "[$2]" '. + {events: $e}' <<<"$1"; }
fgh() { FAKE_GH_BOARD="$T/board.json" gh "$@" 2>/dev/null; }

# 2. a fix session that changes nothing, twice: the ledger parks it; and the
# item is harness.passes.code
s_code_ledger() {
  board "[$(issue 1 owner:implementer)]"
  parent='ps -o command= -p $PPID >> "$FAKE_CLAUDE_LOG.parent"'
  run FAKE_CLAUDE_FIRST="$parent" -- --once --only implementer:fix
  eq  "ledger: the first run exits cleanly" 0 $?
  run FAKE_CLAUDE_FIRST="$parent" -- --once --only implementer:fix
  eq  "ledger: one fix session per run" "fix fix" "$(awk '$1 == "start" { print $3 }' "$FAKE_CLAUDE_LOG" | tr '\n' ' ' | sed 's/ $//')"
  eq  "ledger: parked with Don after two (lem's claim stays)" "owner:don,status:needs-approval,target:lem" "$(labels_of 1)"
  has "ledger: the park says why" "sessions in a row ended without changing" "$(jq -r '.["o/r"][0].comments[-1].body' "$T/board.json")"
  has "code item: the session's parent is the Python pass" "harness.passes.code implementer:fix 1" "$(cat "$FAKE_CLAUDE_LOG.parent")"
  ok  "code item: its session log is the item's (R2)" test -s "$(ls "$T"/h/logs/implementer.item.s*.jsonl | head -1)"
}
scenario code-ledger s_code_ledger

# 3. a fix that hands off: the tester verifies it in the same run
s_code_handoff() {
  board "[$(issue 2 owner:implementer)]"
  run FAKE_CLAUDE_DO='case "$*" in *"fix session"*) gh issue edit 2 --repo o/r --remove-label owner:implementer --add-label owner:tester --add-label status:fixed-pending-verify ;; *"VERIFY session"*) gh issue edit 2 --repo o/r --remove-label status:fixed-pending-verify --add-label status:verified; gh issue close 2 --repo o/r --reason completed ;; esac' -- --once
  eq  "hand-off: exits cleanly" 0 $?
  eq  "hand-off: fix then verify in one run" "fix verify" "$(awk '$1 == "start" { print $3 }' "$FAKE_CLAUDE_LOG" | tr '\n' ' ' | sed 's/ $//')"
  eq  "hand-off: closed as verified" "CLOSED" "$(jq -r '.["o/r"][0].state' "$T/board.json")"
  eq  "hand-off: no audit warnings" "" "$(grep '\[audit\]' "$T/h/logs/loop.log")"
  has "mcp config: handed to claude as a file in logs" "--mcp-config $T/h/logs/.mcp." "$(cat "$FAKE_CLAUDE_LOG.argv")"
  fails "mcp config: no token in argv" grep -q "$DW_TOKEN" "$FAKE_CLAUDE_LOG.argv"
}
scenario code-handoff s_code_handoff

# 3a. a stranded issue: its item runs triage for it alone (no fix), and the
# unstrand lets the tester verify it in the same run; a second one it can't
# place goes to Don. (An item is one
# issue, so each gets a triage of its own.)
s_code_unstrand() {
  board "[$(issue 12 owner:implementer status:fixed-pending-verify), $(issue 13)]"
  run FAKE_CLAUDE_DO='case "$*" in *"TRIAGE session"*"#12: owner"*) printf "%s" "$*" > "$FAKE_CLAUDE_LOG.t12"; gh issue edit 12 --repo o/r --remove-label owner:implementer --add-label owner:tester ;; *"TRIAGE session"*"#13: owner"*) printf "%s" "$*" > "$FAKE_CLAUDE_LOG.t13"; gh issue edit 13 --repo o/r --add-label owner:don --add-label status:needs-approval ;; *"VERIFY session"*) gh issue edit 12 --repo o/r --remove-label status:fixed-pending-verify --add-label status:verified; gh issue close 12 --repo o/r --reason completed ;; esac' -- --once
  eq  "unstrand: exits cleanly" 0 $?
  has "unstrand: triage names the stranded issue and why" "#12: owner:implementer with status:fixed-pending-verify" "$(cat "$FAKE_CLAUDE_LOG.t12")"
  has "unstrand: and the ownerless one, in its own" "#13: owner labels: none" "$(cat "$FAKE_CLAUDE_LOG.t13")"
  has "unstrand: with no fix to triage, says so" "only the stranded ones below" "$(cat "$FAKE_CLAUDE_LOG.t12")"
  eq  "unstrand: two triages, then the tester's verify" "triage triage verify" "$(awk '$1 == "start" { print $3 }' "$FAKE_CLAUDE_LOG" | sort | tr '\n' ' ' | sed 's/ $//')"
  eq  "unstrand: no fix session" 0 "$(grep -c 'fix session' "$FAKE_CLAUDE_LOG.argv")"
  eq  "unstrand: verified in the same run" "CLOSED" "$(jq -r '.["o/r"][] | select(.number == 12) | .state' "$T/board.json")"
  eq  "unstrand: the other parked with Don" "owner:don,status:needs-approval" "$(labels_of 13)"
  eq  "unstrand: no audit warnings" "" "$(grep '\[audit\]' "$T/h/logs/loop.log")"
}
scenario code-unstrand s_code_unstrand

# 3a2 (its per-item part): an item's queue is one issue, so a ready fix never
# gets the many-issue triage; each fix item runs its fix alone
s_code_no_triage() {
  board "[$(issue 14 owner:implementer), $(issue 15 owner:implementer)]"
  run -- --once --only implementer:fix
  eq  "no triage: one fix per issue, no triage" "fix fix" "$(awk '$1 == "start" { print $3 }' "$FAKE_CLAUDE_LOG" | tr '\n' ' ' | sed 's/ $//')"
  has "no triage: each fix is its own issue's" "working ONLY issue #14" "$(cat "$FAKE_CLAUDE_LOG.argv")"
  has "  (and the other's)" "working ONLY issue #15" "$(cat "$FAKE_CLAUDE_LOG.argv")"
}
scenario code-no-triage s_code_no_triage

# 3b2. a hand-off whose session moved develop under dw/ is queued for the
# architecture reviewer by the pass (arch_review_after), then verified; a
# finding bounces it, and a hand-off that moved nothing under dw/ goes
# straight to the tester
s_code_arch() {
  ship='n="$(printf "%s" "$*" | grep -oE "ONLY issue #[0-9]+" | grep -oE "[0-9]+")"; git pull -q origin develop 2>/dev/null; mkdir -p dw; echo "$RANDOM" >> dw/owner.py; git add -A; git -c user.name=t -c user.email=t@t commit -qm "fix: #$n"; git push -q origin HEAD:develop 2>/dev/null; gh issue edit $n --repo o/r --remove-label owner:implementer --add-label owner:tester --add-label status:fixed-pending-verify'
  board "[$(issue 6 owner:implementer)]"
  run FAKE_CLAUDE_DO='case "$*" in *"fix session"*) '"$ship"' ;; *"ARCHITECTURE REVIEW session"*) gh issue edit 6 --repo o/r --remove-label arch-review ;; *"VERIFY session"*) gh issue edit 6 --repo o/r --remove-label status:fixed-pending-verify --add-label status:verified; gh issue close 6 --repo o/r --reason completed ;; esac' -- --once
  eq  "arch review: exits cleanly" 0 $?
  eq  "arch review: fix, review, verify" "fix other verify" "$(awk '$1 == "start" { print $3 }' "$FAKE_CLAUDE_LOG" | tr '\n' ' ' | sed 's/ $//')"
  has "arch review: the pass queued it, naming the range" "<!-- harnest:arch-review " "$(jq -r '.["o/r"][0].comments[].body' "$T/board.json")"
  has "  and the files" ": dw/owner.py). The reviewer checks it against" "$(jq -r '.["o/r"][0].comments[].body' "$T/board.json")"
  has "  said in the log" "[reviewer:#6] hand-off changed dw/ or dw_mcp/" "$(cat "$T/h/logs/loop.log")"
  eq  "arch review: then verified and closed" "CLOSED owner:tester,status:verified,target:lem" "$(jq -r '.["o/r"][0].state' "$T/board.json") $(labels_of 6)"
  eq  "arch review: no audit warnings" "" "$(grep '\[audit\]' "$T/h/logs/loop.log")"
  : > "$FAKE_CLAUDE_LOG"; : > "$FAKE_CLAUDE_LOG.argv"
  board "[$(issue 7 owner:implementer)]"
  run FAKE_CLAUDE_DO='case "$*" in *"fix session"*) '"$ship"' ;; *"ARCHITECTURE REVIEW session"*) gh issue edit 7 --repo o/r --remove-label arch-review --remove-label status:fixed-pending-verify --remove-label owner:tester --add-label owner:implementer ;; esac' -- --once
  eq  "arch review bounce: no verify" 0 "$(grep -c 'VERIFY session' "$FAKE_CLAUDE_LOG.argv")"
  eq  "arch review bounce: back with the implementer" "owner:implementer,target:lem" "$(labels_of 7)"
  : > "$FAKE_CLAUDE_LOG"; : > "$FAKE_CLAUDE_LOG.argv"
  board "[$(issue 8 owner:implementer)]"
  run FAKE_CLAUDE_DO='case "$*" in *"fix session"*) git pull -q origin develop 2>/dev/null; echo y >> plugins/dw/README; git add -A; git -c user.name=t -c user.email=t@t commit -qm "fix: #8"; git push -q origin HEAD:develop 2>/dev/null; gh issue edit 8 --repo o/r --remove-label owner:implementer --add-label owner:tester --add-label status:fixed-pending-verify ;; esac' -- --once
  eq  "no dw/ change: no review, verified directly" "0 1" "$(grep -c 'ARCHITECTURE REVIEW' "$FAKE_CLAUDE_LOG.argv") $(grep -c 'VERIFY session' "$FAKE_CLAUDE_LOG.argv")"
  fails "  and no marker" grep -q 'harnest:arch-review' "$T/board.json"
}
scenario code-arch s_code_arch

# R17 1b: three fixes at once, each in its own worktree of SOURCE_DIR
# (<SOURCE_DIR>-code-<slot>), each landing on develop as the agents do (a
# branch, merge origin/develop, push develop; a refused push merges again);
# every tree is gone at the exit and SOURCE_DIR itself is never worked in
s_parallel_code() {
  land='n="$(printf "%s" "$*" | grep -oE "ONLY issue #[0-9]+" | grep -oE "[0-9]+")"; git checkout -q -b "fix-$n"; echo "$n" > "fix-$n.txt"; git add -A; git -c user.name=t -c user.email=t@t commit -qm "fix: #$n"; for i in 1 2 3 4 5 6 7 8; do git fetch -q origin develop; git -c user.name=t -c user.email=t@t merge -q --no-edit origin/develop; git push -q origin HEAD:develop && break; sleep 0.3; done'
  board "[$(issue 21 owner:implementer), $(issue 22 owner:implementer), $(issue 23 owner:implementer)]"
  run LOOP_CODE_SLOTS=3 FAKE_CLAUDE_SLEEP=3 FAKE_CLAUDE_DO='case "$*" in *"fix session"*) '"$land"' ;; esac' -- --once --only implementer:fix
  eq  "parallel code: exits cleanly" 0 $?
  eq  "parallel code: three fixes" 3 "$(starts fix | wc -l | tr -d ' ')"
  ok  "parallel code: the three overlap" lt "$(starts fix | sort -n | sed -n 3p)" "$(ends fix | sort -n | head -1)"
  rt="${T#/private}"  # as the fake claude logs its directory
  eq  "parallel code: each in its own code tree" "$rt/src-code-s1 $rt/src-code-s2 $rt/src-code-s3" \
      "$(awk '$1 == "start" && $3 == "fix" { print $4 }' "$FAKE_CLAUDE_LOG" | sort -u | tr '\n' ' ' | sed 's/ $//')"
  git -C "$T/seed" fetch -q origin develop
  eq  "parallel code: all three landed on develop" "fix: #21 fix: #22 fix: #23" \
      "$(git -C "$T/seed" log --no-merges --format=%s origin/develop | grep '^fix: #' | sort | tr '\n' ' ' | sed 's/ $//')"
  eq  "parallel code: no code tree left at the exit" "" "$(ls -d "$T"/src-code-* 2>/dev/null)"
  eq  "  nor registered as a worktree" 0 "$(git -C "$T/src" worktree list | grep -c -- '-code-')"
  eq  "parallel code: SOURCE_DIR itself untouched" "" "$(git -C "$T/src" status --porcelain)"
  fails "  and detached (it follows develop, on no branch)" git -C "$T/src" symbolic-ref -q HEAD
  ok  "  at a develop commit" git -C "$T/src" merge-base --is-ancestor HEAD origin/develop
  # the next start sweeps a tree a stopped item left; the next code launch moves SOURCE_DIR
  # to the develop the three fixes made
  git -C "$T/src" worktree add -q --detach "$T/src-code-s7" HEAD
  mkdir -p "$T/src-code-notes"; echo mine > "$T/src-code-notes/keep"  # not a slot tree: never swept
  board "[$(issue 24 owner:implementer)]"
  run -- --once --only implementer:fix
  eq  "parallel code: the next run exits cleanly" 0 $?
  eq  "  the leftover code tree is gone" "" "$(ls -d "$T"/src-code-s* 2>/dev/null)"
  has "  and logged" "removed the leftover code tree $T/src-code-s7" "$(cat "$T/h/logs/loop.log")"
  eq  "  SOURCE_DIR is at the new develop" "$(git -C "$T/seed" rev-parse origin/develop)" "$(git -C "$T/src" rev-parse HEAD)"
  ok  "  a directory that only starts like a code tree is kept" test -f "$T/src-code-notes/keep"
  rm -rf "$T/src-code-notes"
  # one source checkout (spec section 0): a fix verified on mini-ai works in a tree of the
  # primary's SOURCE_DIR too, never in mini-ai's own clone; its claim and verify stay mini-ai's
  : > "$FAKE_CLAUDE_LOG"
  board "[$(issue 25 owner:implementer target:mini-ai)]"
  run FAKE_CLAUDE_DO='echo "$SOURCE_DIR" >> "$FAKE_CLAUDE_LOG.srcdir"' -- --servers lem,mini-ai --once --only implementer:fix
  eq  "one checkout: exits cleanly" 0 $?
  eq  "one checkout: the mini-ai fix ran" 1 "$(starts fix | wc -l | tr -d ' ')"
  eq  "  in a tree of lem's SOURCE_DIR" "$rt/src-code-s1" "$(awk '$1 == "start" && $3 == "fix" { print $4 }' "$FAKE_CLAUDE_LOG")"
  eq  "  with SOURCE_DIR the primary's clone" "$T/src" "$(cat "$FAKE_CLAUDE_LOG.srcdir")"
  eq  "  mini-ai's clone has no worktree" 0 "$(git -C "$T/src-mini-ai" worktree list | grep -c -- '-code-')"
  eq  "  nor a code tree beside it" "" "$(ls -d "$T"/src-mini-ai-code-* 2>/dev/null)"
  eq  "  the item stays mini-ai's to verify" "owner:implementer,target:mini-ai" "$(labels_of 25)"
}
scenario parallel-code s_parallel_code

# bounces: from IMPLEMENTER_ESCALATE_AFTER the fix runs on the tester's model,
# at IMPLEMENTER_PARK_AFTER it is parked with Don instead of a session
s_code_bounces() {
  board "[$(with_events "$(issue 80 owner:implementer)" "$fpv, $fpv"), $(with_events "$(issue 81 owner:implementer)" "$fpv, $fpv, $fpv, $fpv")]"
  run IMPLEMENTER_MODEL=claude-sonnet-5-5 TESTER_MODEL=claude-opus-5-5 -- --once --only implementer:fix
  eq  "bounces: exits cleanly" 0 $?
  eq  "bounces: one session, #80's" 1 "$(grep -c '^start' "$FAKE_CLAUDE_LOG")"
  has "escalation: on the tester's model" "--model claude-opus-5-5" "$(cat "$FAKE_CLAUDE_LOG.argv")"
  has "escalation: the prompt says why" "sent back by the tester 2 times. You are running on a stronger model" "$(cat "$FAKE_CLAUDE_LOG.argv")"
  has "escalation: logged" "[implementer:#80] bounced 2 times; escalating this session to anthropic/claude-opus-5-5" "$(cat "$T/h/logs/loop.log")"
  eq  "park: #81 parked with Don" "owner:don,status:needs-approval,target:lem" "$(labels_of 81)"
  has "park: logged" "[implementer:#81] bounced 4 times; parking with owner:don instead of another retry" "$(cat "$T/h/logs/loop.log")"
  has "park: the comment says why" "(IMPLEMENTER_PARK_AFTER=4), the most recent on a stronger model" "$(jq -r '.["o/r"][] | select(.number == 81) | .comments[-1].body' "$T/board.json")"
}
scenario code-bounces s_code_bounces

# 5. a feature stage builds only once its plan is specced; 5b. the owner's plan
# is what the build sees, never a stranger's later plan comment
s_code_build() {
  board "[{\"number\": 10, \"state\": \"OPEN\", \"labels\": [{\"name\": \"feature\"}, {\"name\": \"owner:lead\"}, {\"name\": \"status:plan-approved\"}], \"comments\": [$plan1], \"subIssuesSummary\": {\"total\": 1, \"completed\": 0}}, $(stg 11 10)]"
  run -- --once --only lead:build
  eq  "spec race: no build before specced" 0 "$(grep -c 'BUILD session' "$FAKE_CLAUDE_LOG.argv")"
  fgh issue comment 10 --repo o/r --body '<!-- harnest:specced v1 -->' >/dev/null
  FAKE_GH_AUTHOR=stranger fgh issue comment 10 --repo o/r --body '<!-- harnest:plan v9 -->
evil plan' >/dev/null
  run -- --once --only lead:build
  eq  "spec race: builds once specced" 1 "$(grep -c 'BUILD session for stage #11 of feature #10 only' "$FAKE_CLAUDE_LOG.argv")"
  has "plan text: the owner's plan is what the build sees" "<!-- harnest:plan v1 -->" "$(cat "$FAKE_CLAUDE_LOG.argv")"
  fails "plan text: a stranger's marker never reaches a session" grep -q 'harnest:plan v9' "$FAKE_CLAUDE_LOG.argv"
  eq  "build: the feature is claimed, then the stage" "feature,owner:lead,status:plan-approved,target:lem feature,owner:lead,stage,target:lem" "$(labels_of 10) $(labels_of 11)"
  has "build: the lead's prompt names its workers' model" 'subagents on model "claude-sonnet-5-6"' "$(cat "$FAKE_CLAUDE_LOG.argv")"
  has "build: with the implementer's settings" "agent-settings/implementer.json --permission-mode auto" "$(cat "$FAKE_CLAUDE_LOG.argv")"
}
scenario code-build s_code_build

# 6c (the lead's part). dw's stabilization freeze: no build; the feature with
# a ready stage parks with Don, and its stage waits
s_code_freeze() {
  git -C "$T/seed" pull -q origin develop 2>/dev/null; mkdir -p "$T/seed/docs/stabilization"; echo frozen > "$T/seed/docs/stabilization/FREEZE"
  git -C "$T/seed" add -A; git -C "$T/seed" -c user.name=t -c user.email=t@t commit -qm freeze; git -C "$T/seed" push -q origin HEAD:develop 2>/dev/null
  board "[$(feat 10), $(stg 11 10)]"
  run -- --once --only lead:build
  eq  "freeze: exits cleanly" 0 $?
  eq  "freeze: no build session" 0 "$(grep -c '^start' "$FAKE_CLAUDE_LOG")"
  has "freeze: lead_pass says why" "[lead] skipping builds: dw stabilization freeze" "$(cat "$T/h/logs/loop.log")"
  eq  "freeze: the feature parks with Don" "feature,owner:don,stabilization,status:plan-approved" "$(labels_of 10)"
  eq  "freeze: its stage waits" "feature,owner:lead,stage" "$(labels_of 11)"
  has "freeze: the comment names the stage" "Stage #11 was next." "$(jq -r '.["o/r"][] | select(.number == 10) | .comments[-1].body' "$T/board.json")"
}
scenario code-freeze s_code_freeze

# 6c (hand-back). a stage parked after four bounces that Don hands back gets a
# build, not another park; without the hand-back four bounces park it
s_code_handback() {
  don_on='{"event": "labeled", "label": {"name": "owner:don"}}' don_off='{"event": "unlabeled", "label": {"name": "owner:don"}}'
  board "[$(feat 10), $(stg 11 10 "" "$fpv, $fpv, $fpv, $fpv, $don_on, $don_off")]"
  run -- --once --only lead:build
  eq  "hand-back: the four-bounce stage is built" 1 "$(grep -c 'BUILD session for stage #11' "$FAKE_CLAUDE_LOG.argv")"
  eq  "  and not re-parked" "" "$(grep 'stage bounced' "$T/h/logs/loop.log")"
  fails "  nor told it was sent back (the count starts at the hand-back)" grep -q 'sent back' "$FAKE_CLAUDE_LOG.argv"
  : > "$FAKE_CLAUDE_LOG"
  board "[$(feat 10), $(stg 11 10 "" "$fpv, $fpv, $fpv, $fpv")]"
  run -- --once --only lead:build
  has "without a hand-back, four bounces still park" "[lead:#11] stage bounced 4 times; parking with owner:don" "$(cat "$T/h/logs/loop.log")"
  eq  "  with no session" 0 "$(grep -c '^start' "$FAKE_CLAUDE_LOG")"
  eq  "  parked with Don" "feature,owner:don,stage,status:needs-approval" "$(labels_of 11)"
}
scenario code-handback s_code_handback

# close-out: a feature whose stages are all closed gets its close-out with the
# plan; one that failed its final check IMPLEMENTER_PARK_AFTER times is parked
s_code_closeout() {
  board "[$(feat 90 "" 1 1), $(with_events "$(feat 91 "" 1 1)" "$fpv, $fpv, $fpv, $fpv")]"
  run -- --once --only lead:closeout
  eq  "close-out: exits cleanly" 0 $?
  eq  "close-out: one session, #90's" 1 "$(grep -c 'CLOSE-OUT session for feature #90 only' "$FAKE_CLAUDE_LOG.argv")"
  has "close-out: with the plan in full" "## The plan on #90, in full" "$(cat "$FAKE_CLAUDE_LOG.argv")"
  eq  "close-out: claimed" "feature,owner:lead,status:plan-approved,target:lem" "$(labels_of 90)"
  eq  "close-out park: #91 to Don" "feature,owner:don,status:needs-approval,status:plan-approved" "$(labels_of 91)"
  has "close-out park: logged" "[lead:#91] feature failed its final check 4 times; parking with owner:don" "$(cat "$T/h/logs/loop.log")"
}
scenario code-closeout s_code_closeout

# 10. the code passes on the mini-ai test bed: it claims what it works for the
# server it will be verified on; code is server-free (spec section 0), so a
# cuda issue and lem's claim are worked here too, with lem's DW_TARGET, prompt,
# settings and guard (their verify waits for lem); a shared one gets the test
# bed's; a feature is claimed whole; a claim tie yields; a stage Don sent here
# is built and claimed here while its feature keeps lem's claim
s_code_mini() {
  board "[$(issue 30 owner:implementer backend:shared), $(issue 31 owner:implementer backend:cuda), $(issue 33 owner:implementer target:lem)]"
  run FAKE_CLAUDE_DO='printf "%s\n" "$@" >> "$FAKE_CLAUDE_LOG.args"; echo "${HARNEST_TARGET:-unset}/${HARNEST_ROLE:-unset}/${HARNEST_TARGET_HOST:-unset}" >> "$FAKE_CLAUDE_LOG.env"' \
    -- --servers mini-ai --once --only implementer:fix
  eq  "mini-ai: exits cleanly" 0 $?
  eq  "mini-ai: claims the shared issue" "backend:shared,owner:implementer,target:mini-ai" "$(labels_of 30)"
  eq  "mini-ai: claims the cuda issue for lem, where it is verified" "backend:cuda,owner:implementer,target:lem" "$(labels_of 31)"
  eq  "mini-ai: keeps lem's claim" "owner:implementer,target:lem" "$(labels_of 33)"
  eq  "mini-ai: three sessions, every fix (server-free)" 3 "$(grep -c '^start' "$FAKE_CLAUDE_LOG")"
  has "mini-ai: the shared fix's prompt names the test bed" "the mini-ai server (mps on mini-ai.lan) is running: " "$(cat "$FAKE_CLAUDE_LOG.args")"
  has "mini-ai: the shared fix's settings are the test bed's" "agent-settings/implementer.mini-ai.json" "$(cat "$FAKE_CLAUDE_LOG.args")"
  has "mini-ai: lem's fixes name lem, not driven here" "lem is running: unknown" "$(cat "$FAKE_CLAUDE_LOG.args")"
  has "mini-ai: lem's fixes have lem's settings" "agent-settings/implementer.json" "$(cat "$FAKE_CLAUDE_LOG.args")"
  has "mini-ai: lem's fixes tell the guard lem" "lem/implementer/lem" "$(cat "$FAKE_CLAUDE_LOG.env")"
  has "mini-ai: deploy command in the system prompt" "ssh -o ConnectTimeout=8 -o BatchMode=yes mini-ai '~/diffusers-workflow/scripts/deploy.sh develop'" "$(cat "$T"/h/logs/.prompt.implementer.mini-ai.fix.item.s*.md)"
  has "mini-ai: the guard is told the target and its host" "mini-ai/implementer/mini-ai" "$(cat "$FAKE_CLAUDE_LOG.env")"
  ok  "mini-ai: its own implementer log" test -s "$(ls "$T"/h/logs/implementer.mini-ai.item.s*.log | head -1)"
  ok  "mini-ai: its own loop log" test -s "$T/h/logs/loop.mini-ai.log"
  : > "$FAKE_CLAUDE_LOG"; : > "$FAKE_CLAUDE_LOG.argv"
  board "[$(feat 50), $(stg 51 50), $(feat 52 '{"name": "target:lem"}'), $(stg 53 52)]"
  run -- --servers mini-ai --once --only lead:build
  eq  "feature claim: the parent is claimed" "feature,owner:lead,status:plan-approved,target:mini-ai" "$(labels_of 50)"
  eq  "feature claim: so is the stage" "feature,owner:lead,stage,target:mini-ai" "$(labels_of 51)"
  eq  "feature claim: lem's feature's stage is built here, claimed for lem" "feature,owner:lead,stage,target:lem" "$(labels_of 53)"
  eq  "feature claim: lem's feature keeps its claim" "feature,owner:lead,status:plan-approved,target:lem" "$(labels_of 52)"
  eq  "feature claim: two build sessions (builds are server-free)" 2 "$(grep -c 'BUILD session' "$FAKE_CLAUDE_LOG.argv")"
  : > "$FAKE_CLAUDE_LOG"; : > "$FAKE_CLAUDE_LOG.argv"
  board "[$(feat 110 '{"name": "target:lem"}' 2 0), $(stg 111 110 '{"name": "target:mini-ai"}'), $(stg 112 110)]"
  run -- --servers mini-ai --once --only lead:build
  eq  "stage sent here: built here" 1 "$(grep -c 'BUILD session for stage #111' "$FAKE_CLAUDE_LOG.argv")"
  eq  "stage sent here: so is the feature's other stage (server-free)" 1 "$(grep -c 'BUILD session for stage #112' "$FAKE_CLAUDE_LOG.argv")"
  eq  "stage sent here: keeps its own claim" "feature,owner:lead,stage,target:mini-ai" "$(labels_of 111)"
  eq  "stage sent here: the other stage is claimed for lem, its feature's" "feature,owner:lead,stage,target:lem" "$(labels_of 112)"
  eq  "stage sent here: the parent keeps lem's claim alone" "feature,owner:lead,status:plan-approved,target:lem" "$(labels_of 110)"
  : > "$FAKE_CLAUDE_LOG"
  board "[$(issue 40 owner:implementer backend:shared)]"
  run FAKE_GH_ON_EDIT_40=target:lem -- --servers mini-ai --once --only implementer:fix
  eq  "tie: no session on the Mac" 0 "$(grep -c '^start' "$FAKE_CLAUDE_LOG")"
  eq  "tie: lem keeps it" "backend:shared,owner:implementer,target:lem" "$(labels_of 40)"
}
scenario code-mini s_code_mini

# spec section 0: a review or a design placed on mini-ai's slot runs there
# while lem's loop holds its lock (the bash passes' shared_passes_here would
# skip it as "lem's loop runs it" and the driver would count it done)
s_shared_off_lem() {
  sleep 120 & live=$!
  mkdir -p "$T/h/logs/.driver.lock"; echo "$live run-loop" > "$T/h/logs/.driver.lock/owner"
  board "[$(issue 120 owner:tester status:fixed-pending-verify docs-review target:lem), $(issue 121 owner:lead idea)]"
  run FAKE_CLAUDE_DO="$plan_to_don" -- --servers mini-ai --once
  eq  "off lem: exits cleanly" 0 $?
  eq  "off lem: lem's claimed review runs on mini-ai's slot" 1 "$(starts docs | wc -l | tr -d ' ')"
  eq  "off lem: the unclaimed design runs there too" 1 "$(starts design | wc -l | tr -d ' ')"
  fails "off lem: neither is skipped as lem's" grep -q "lem's loop runs it" "$T/h/logs/loop.mini-ai.log"
  eq  "off lem: lem's lock is untouched" "$live run-loop" "$(cat "$T/h/logs/.driver.lock/owner" 2>/dev/null)"
  kill "$live" 2>/dev/null
}
scenario shared-off-lem s_shared_off_lem

wait
for s in $scenarios; do
  cat "$T/$s.out"
  if read -r p f < "$T/$s/tally" 2>/dev/null; then _pass=$((_pass + p)); _fail=$((_fail + f))
  else _fail=$((_fail + 1)); echo "  FAIL: scenario $s did not finish"; fi
done
# every start above opened the real folder, where the testers' own user drafts script cases
has "the driver opens the script-case drafts folder to every session user (harnest#453)" "drwxrwxrwt" "$(ls -ld /tmp/dw-contract)"
finish

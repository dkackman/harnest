#!/usr/bin/env bash
# The standalone bash drivers (release, regression, curate, retro, digest) end to end, offline: a throwaway git origin (with a
# develop branch holding plugins/dw), a clone for SOURCE_DIR, a copy of
# this harness as its own repo, and fakes for gh (tests/fake-gh.py over a
# JSON board), ssh and claude. What a driver does is read back off the board
# and its log. The loop itself is test-loop-py.sh's.
. "$(dirname "$0")/lib.sh"

# --- fixtures
git init -q --bare "$T/origin.git"
git clone -q "$T/origin.git" "$T/seed" 2>/dev/null
mkdir -p "$T/seed/plugins/dw"; echo x > "$T/seed/plugins/dw/README"
git -C "$T/seed" add -A; git -C "$T/seed" -c user.name=t -c user.email=t@t commit -qm seed
git -C "$T/seed" push -q origin HEAD:develop 2>/dev/null
git clone -q -b develop "$T/origin.git" "$T/src"
sha="$(git -C "$T/src" rev-parse HEAD)"

mkdir "$T/h"
(cd "$HARNEST" && tar cf - --exclude ./logs --exclude ./.git --exclude ./.env .) | (cd "$T/h" && tar xf -)
# start from an empty results ledger: real history in the checkout must not leak into the copy
rm -f "$T/h"/regression-results/*.jsonl "$T/h"/regression-results/*/*.jsonl
git -C "$T/h" init -q && git -C "$T/h" add -A && git -C "$T/h" -c user.name=t -c user.email=t@t commit -qm h

ln -s "$HARNEST/tests/fake-gh.py" "$T/bin/gh"
printf '#!/usr/bin/env bash\necho "develop @ %s"\n' "${sha:0:9}" > "$T/bin/ssh"
# claude: one well-formed session that changes nothing, unless
# FAKE_CLAUDE_DO holds a command to run first (an agent's action), or
# FAKE_CLAUDE_SAY one whose output is the session's text (what it reports).
cat > "$T/bin/claude" <<'EOS'
#!/usr/bin/env bash
echo "claude $*" | cut -c1-200 >> "$FAKE_CLAUDE_LOG"
echo "claude $*" >> "$FAKE_CLAUDE_LOG.argv"
[ -z "${FAKE_CLAUDE_DO:-}" ] || eval "$FAKE_CLAUDE_DO" >/dev/null
echo "{\"type\":\"system\",\"subtype\":\"init\",\"model\":\"${FAKE_CLAUDE_MODEL:-claude-fake}\"}"
[ -z "${FAKE_CLAUDE_SAY:-}" ] || jq -cn --arg t "$(eval "$FAKE_CLAUDE_SAY")" '{type: "assistant", message: {content: [{type: "text", text: $t}]}}'
# FAKE_CLAUDE_REJECT: "always", or a marker file: rejected by the rate limit until it exists
if [ "${FAKE_CLAUDE_REJECT:-}" = always ] || { [ -n "${FAKE_CLAUDE_REJECT:-}" ] && [ ! -e "$FAKE_CLAUDE_REJECT" ] && touch "$FAKE_CLAUDE_REJECT"; }; then
  echo '{"type":"rate_limit_event","rate_limit_info":{"status":"rejected","rateLimitType":"five_hour","isUsingOverage":false}}'
fi
echo '{"type":"result","subtype":"success","num_turns":2,"duration_ms":1000,"total_cost_usd":0.01,"usage":{"input_tokens":1,"cache_read_input_tokens":1,"cache_creation_input_tokens":1,"output_tokens":1}}'
EOS
chmod +x "$T/bin/ssh" "$T/bin/claude"
export FAKE_CLAUDE_LOG="$T/claude-calls" FAKE_GH_LOG="$T/gh-calls"
: > "$FAKE_CLAUDE_LOG"

board() { # board <json for o/r issues>
  printf '{"o/r": %s, "h/r": []}\n' "$1" > "$T/board.json"
}
labels_of() { jq -r --arg n "$1" '.["o/r"][] | select((.number|tostring) == $n) | [.labels[].name] | sort | join(",")' "$T/board.json"; }

# --- 3a3. the fake answers like gh: --limit is a window (newest first,
# default 30), --search filters by dates, title words and author, and a
# comment it adds is stamped now by FAKE_GH_AUTHOR
board '[{"number": 1, "state": "CLOSED", "title": "old crash", "createdAt": "2026-09-01T00:00:00Z", "closedAt": "2026-09-02T00:00:00Z", "labels": []},
        {"number": 2, "state": "CLOSED", "title": "new crash", "createdAt": "2026-10-05T00:00:00Z", "closedAt": "2026-10-06T00:00:00Z", "author": {"login": "stranger"}, "labels": []},
        {"number": 3, "state": "CLOSED", "title": "slow render", "createdAt": "2026-10-07T00:00:00Z", "closedAt": "2026-10-08T00:00:00Z", "labels": []}]'
fgh() { FAKE_GH_BOARD="$T/board.json" gh "$@" 2>/dev/null; }
eq  "fake gh: --limit keeps the newest" "3 2" "$(fgh issue list --repo o/r --state all --limit 2 --json number --jq '[.[].number] | join(" ")')"
eq  "fake gh: closed:>=DATE" "3 2" "$(fgh issue list --repo o/r --state closed --search "closed:>=2026-10-01" --json number --jq '[.[].number] | join(" ")')"
eq  "fake gh: created:>=DATE" "3" "$(fgh issue list --repo o/r --state all --search "created:>=2026-10-07" --json number --jq '[.[].number] | join(" ")')"
eq  "fake gh: in:title <word>" "2 1" "$(fgh issue list --repo o/r --state all --search "in:title crash" --json number --jq '[.[].number] | join(" ")')"
eq  "fake gh: -author:" "3 1" "$(fgh issue list --repo o/r --state all --search "-author:stranger" --json number --jq '[.[].number] | join(" ")')"
eq  "fake gh: qualifiers combine" "2" "$(fgh issue list --repo o/r --state all --search "\"crash\" in:title closed:>=2026-10-01" --json number --jq '[.[].number] | join(" ")')"
FAKE_GH_AUTHOR=stranger fgh issue comment 3 --repo o/r --body hi >/dev/null
eq  "fake gh: a comment's author is FAKE_GH_AUTHOR" "stranger" "$(jq -r '.["o/r"][2].comments[-1].author.login' "$T/board.json")"
eq  "fake gh: and its createdAt is now" "$(date -u +%Y-%m-%d)" "$(jq -r '.["o/r"][2].comments[-1].createdAt[:10]' "$T/board.json")"
board "$(jq -cn '[range(1; 40) | {number: ., state: "OPEN", labels: []}]')"
eq  "fake gh: no --limit is gh's 30" 30 "$(fgh issue list --repo o/r --json number --jq length)"

# --- 3e. run-release.sh: freeze, check, the gates' lock refusal, accept,
# status, and cut refusing without its gates. (pr/run/release/workflow have
# no fake: the CI and preflight gates, review, notes and cut's GitHub steps
# are not exercised here.)
git -C "$T/seed" push -q origin HEAD:master 2>/dev/null
git -C "$T/src" fetch -q origin
rel() { (cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r TICKET_OWNER=dkackman \
          SOURCE_DIR="$T/src" PLUGIN_TREE="$T/plugin" RELEASE_TREE="$T/reltree" ./run-release.sh "$@") > "$T/rel.out" 2>&1; }
board '[{"number": 50, "state": "OPEN", "labels": [{"name": "owner:implementer"}]}]'
rel 0.9.0 freeze
eq  "release: freeze opens the release issue as Don's" "owner:don,release" "$(labels_of 51)"
rel 0.9.0 check; rc=$?
eq  "release: check passes while non-blockers are held" 0 "$rc"
has "release: check records its marker" "harnest:release-gate check $sha pass" "$(jq -r '.["o/r"][] | select(.number == 51) | .comments[].body' "$T/board.json")"
jq '.["o/r"] += [{"number": 52, "state": "OPEN", "labels": [{"name": "owner:tester"}, {"name": "status:fixed-pending-verify"}, {"name": "release-blocker"}]}]' "$T/board.json" > "$T/b2" && mv "$T/b2" "$T/board.json"
rel 0.9.0 check; rc=$?
eq  "release: check fails with a blocker awaiting verification" 1 "$rc"
has "release: and names it" "#52 waits on verification" "$(cat "$T/rel.out")"
mkdir -p "$T/h/logs/.driver.lock" && echo "$$ run-loop" > "$T/h/logs/.driver.lock/owner"
rel 0.9.0 gates ci; rc=$?
rm -rf "$T/h/logs/.driver.lock"
eq  "release: gates refuse while the loop holds the lock" 1 "$rc"
has "release: and say how to stop it" "stop-after-cycle" "$(cat "$T/rel.out")"
# lem behind develop (the notes merge moved it): check deploys develop when
# no loop is running, and leaves it to the loop when one is
cp "$T/bin/ssh" "$T/ssh.saved"
printf '#!/usr/bin/env bash\ncase "$*" in *deploy.sh*) touch "%s"; exit 0 ;; esac\n[ -e "%s" ] && echo "develop @ %s" || echo "develop @ 0000000"\n' \
  "$T/lem-deployed" "$T/lem-deployed" "${sha:0:9}" > "$T/bin/ssh"
mkdir -p "$T/h/logs/.driver.lock" && echo "$$ run-loop" > "$T/h/logs/.driver.lock/owner"
rel 0.9.0 check
rm -rf "$T/h/logs/.driver.lock"
has "release: lem behind is a check problem" "lem runs develop @ 0000000" "$(cat "$T/rel.out")"
eq  "release: and a running loop is left to deploy it" "" "$(ls "$T/lem-deployed" 2>/dev/null)"
rel 0.9.0 check
ok  "release: with no loop running, check deploys develop" test -e "$T/lem-deployed"
eq  "release: and lem then counts as on develop" "" "$(grep 'lem runs develop @ 0000000,' "$T/rel.out" | grep -v 'deploying develop' || true)"
mv "$T/ssh.saved" "$T/bin/ssh"; rm -f "$T/lem-deployed"
# the regression gate: a backend:mps regression filed (and claimed) by the Mac during
# the gate blocks it like any other (Don, 2026-09-26)
: > "$FAKE_CLAUDE_LOG"
FAKE_CLAUDE_DO="cat '$T/h/logs/.driver.lock/owner' >> '$T/lock-seen' 2>/dev/null; "'[ -e "$T/mps-filed" ] || { touch "$T/mps-filed"; gh issue create --repo o/r --title "S-F034 fails on mps" --label regression,backend:mps,owner:implementer,target:mini-ai >/dev/null; }' \
  RELEASE_REGRESSION_LEVELS=smoke rel 0.9.0 gates regression; rc=$?
eq  "release gate: a backend:mps regression fails it" 1 "$rc"
has "release gate: holds the driver lock through the regression run" "run-release" "$(cat "$T/lock-seen")"
has "release gate: run-regression.sh runs under it, not waiting" "run-regression runs under" "$(cat "$T/h/logs/loop.log")"
eq  "release gate: and releases it at the end" "" "$(ls -d "$T/h/logs/.driver.lock" 2>/dev/null)"
has "release gate: and is listed" "S-F034 fails on mps" "$(jq -r '.["o/r"][] | select(.number == 51) | .comments[].body' "$T/board.json")"
rel 0.9.0 accept regression "suite drift only"
has "release: accept records Don's decision" "harnest:release-gate regression $sha accepted" "$(jq -r '.["o/r"][] | select(.number == 51) | .comments[].body' "$T/board.json")"
touch "$T/h/logs/stop-after-cycle.local"
rel 0.9.0 status
rm -f "$T/h/logs/stop-after-cycle.local"
has "release: status shows the accepted gate" "regression  accepted" "$(cat "$T/rel.out")"
has "release: and a leftover stop flag" "stop flags: stop-after-cycle.local" "$(cat "$T/rel.out")"
has "release: and the failed check" "check       fail" "$(cat "$T/rel.out")"
# review: the driver files the public findings and keeps security ones local
FAKE_CLAUDE_DO='out="$(printf "%s" "$*" | sed -n "s/.*to exactly this file: \([^ ]*json\).*/\1/p")"; case "$out" in *review-security-*) echo "[{\"area\":\"security\",\"severity\":\"blocker\",\"security\":true,\"title\":\"token-free path leak\",\"file\":\"app.py:1\",\"detail\":\"d\"}]" > "$out" ;; *review-engine-*) echo "[{\"area\":\"engine\",\"severity\":\"blocker\",\"security\":false,\"title\":\"cache never shrinks\",\"file\":\"c.py:2\",\"detail\":\"d\"},{\"area\":\"engine\",\"severity\":\"follow-up\",\"security\":false,\"title\":\"slow save\",\"file\":\"r.py:3\",\"detail\":\"d\"}]" > "$out" ;; *) echo "[]" > "$out" ;; esac' \
  rel 0.9.0 review; rc=$?
eq  "release review: completes" 0 "$rc"
eq  "release review: the public blocker is a release-blocker" "owner:implementer,release-blocker" \
  "$(jq -r '.["o/r"][] | select(.title == "[engine] cache never shrinks") | [.labels[].name] | sort | join(",")' "$T/board.json")"
eq  "release review: the follow-up is plain" "owner:implementer" \
  "$(jq -r '.["o/r"][] | select(.title == "[engine] slow save") | [.labels[].name] | sort | join(",")' "$T/board.json")"
eq  "release review: the security finding never reaches the tracker" "" \
  "$(jq -r '.["o/r"] | .. | strings | select(test("token-free path leak"))' "$T/board.json")"
eq  "release review: it is a private draft advisory" "0.9.0 review: token-free path leak|high|draft" \
  "$(jq -r '.["o/r#advisories"][] | "\(.summary)|\(.severity)|\(.state)"' "$T/board.json")"
has "release review: and blocks as the security gate" "harnest:release-gate security $sha fail" \
  "$(jq -r '.["o/r"][] | select(.number == 51) | .comments[].body' "$T/board.json")"
FAKE_CLAUDE_DO=''
rel 0.9.0 cut --next 0.10.0; rc=$?
eq  "release: cut refuses without its gates" 1 "$rc"
has "release: naming what is missing" "check ci preflight security" "$(cat "$T/rel.out")"
# a TERM mid-review stops its claude session: review takes no lock, but its
# session runs in its own process group, so the driver must forward the TERM
(cd "$T/h" && exec env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r TICKET_OWNER=dkackman \
   SOURCE_DIR="$T/src" RELEASE_TREE="$T/reltree" RELEASE_FORCE=1 FAKE_CLAUDE_DO='sleep 30.3' \
   ./run-release.sh 0.9.0 review) > "$T/rel-term.out" 2>&1 &
drv=$!
for _ in $(seq 100); do pgrep -f 'sleep 30.3' >/dev/null && break; sleep 0.1; done
ok  "release review TERM: the fake claude is running" pgrep -f 'sleep 30.3'
kill -TERM "$drv"
for _ in $(seq 50); do pgrep -f 'sleep 30.3' >/dev/null || break; sleep 0.1; done
eq  "release review TERM: no claude child is left" "" "$(pgrep -f 'sleep 30.3')"
wait "$drv"; eq "release review TERM: the driver exits 143" 143 "$?"
pkill -f 'sleep 30.3' 2>/dev/null

# --- 7. run-regression: a two-case override suite, one case per session
: > "$FAKE_CLAUDE_LOG"; : > "$FAKE_CLAUDE_LOG.argv"
cat > "$T/h/regression-suite-tiny.md" <<'EOS'
# tiny suite
## Fixtures
none
### S-F001 — first
steps, with a fenced example that is not a case:
```
### S-F999 — an example heading
```
### S-F002 — second
steps
EOS
reg_before="$(git -C "$T/h" rev-parse HEAD)"
results_lines() { cat "$T/h/regression-results"/*.jsonl 2>/dev/null | wc -l | tr -d ' '; }
lines_before="$(results_lines)"   # the release gate above ran a level too
(cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r TICKET_OWNER=dkackman SOURCE_DIR="$T/src" \
   PLUGIN_TREE="$T/plugin" CASES_PER_SESSION=1 SESSION_RETRY_PAUSE_SECS=0 \
   FAKE_CLAUDE_SAY='case "$2" in *"order: S-F001."*) echo "REGRESSION-RESULT: S-F001 pass" ;; *"order: S-F002."*) echo "REGRESSION-RESULT: S-F002 fail #12" ;; esac' \
   ./run-regression.sh smoke regression-suite-tiny.md) > "$T/reg.out" 2>&1
eq  "regression: exits cleanly" 0 $?
eq  "regression: two chunks and a sweep" 3 "$(grep -c 'claude -p' "$FAKE_CLAUDE_LOG")"
has "regression: the level header names lem's commit" "target=lem, head=develop @ " "$(grep 'regression run (' "$T/h/logs/loop.log" | tail -1)"
has "regression: chunk sessions are labelled" "[regression:smoke.2 of 2] usage:" "$(cat "$T/reg.out")"
has "chunk: the prompt carries the case text" "### S-F002 — second" "$(cat "$FAKE_CLAUDE_LOG.argv")"
eq  "chunk: each case's text in its own chunk only" "1 1" "$(grep -c '^### S-F001 ' "$FAKE_CLAUDE_LOG.argv") $(grep -c '^### S-F002 ' "$FAKE_CLAUDE_LOG.argv")"
eq  "chunk: the Fixtures section in both chunks and the sweep" 3 "$(grep -c '^## Fixtures' "$FAKE_CLAUDE_LOG.argv")"
fails "chunk: the rest of the header is not handed over" grep -q '^# tiny suite' "$FAKE_CLAUDE_LOG.argv"
eq  "results: one line per case" 2 "$(( $(results_lines) - lines_before ))"
fails "results: no line for a fenced heading" test -e "$T/h/regression-results/S-F999.jsonl"
eq  "chunk: a fenced heading is no chunk of its own" "" "$(grep 'session .*S-F999' "$T/h/logs/loop.log" || true)"
eq  "results: each case's own outcome" "pass fail 12" \
    "$(tail -1 "$T/h/regression-results/S-F001.jsonl" | jq -r .outcome) $(tail -1 "$T/h/regression-results/S-F002.jsonl" | jq -r '"\(.outcome) \(.issue)"')"
eq  "results: named for the session that ran it" "regression:smoke.2 of 2 lem claude-fake" \
    "$(tail -1 "$T/h/regression-results/S-F002.jsonl" | jq -r '[.session, .server, .model] | join(" ")')"
has "results: committed with the run" "regression-results/S-F001.jsonl" "$(git -C "$T/h" diff --name-only "$reg_before" HEAD)"


# --- 7b. run-regression against the mini-ai test bed (harnest#15), with
# the loop's lock held: it must not wait on lem's. ssh: lem reports its
# commit; mini-ai reports $T/mini-head, and a deploy there is logged to
# $T/deploys, exits $T/deploy-rc (0 when absent), and on success moves
# mini-ai to origin/develop and brings its server up ($T/up).
printf '%s\n' "${sha:0:9}" > "$T/lem-head"
cat > "$T/bin/ssh" <<EOS
#!/usr/bin/env bash
echo "ssh \$*" >> "$T/ssh-calls"
case "\$*" in
  *mini-ai*deploy.sh*) echo "deploy develop" >> "$T/deploys"; rc=\$(cat "$T/deploy-rc" 2>/dev/null || echo 0)
                       [ "\$rc" != 0 ] || { git -C "$T/src" rev-parse --short=9 origin/develop > "$T/mini-head"; touch "$T/up"; }
                       echo "[deploy] done"; exit "\$rc" ;;
  *mini-ai*) echo "develop @ \$(cat "$T/mini-head" 2>/dev/null || echo 0000000)" ;;
  *) echo "develop @ \$(cat "$T/lem-head")" ;;
esac
EOS
chmod +x "$T/bin/ssh"
cp "$T/bin/ssh" "$T/ssh.logging"   # section 19 puts it back
mini_health() { printf '#!/usr/bin/env bash\n%secho '"'"'{"status":"ok","device":"mps","hostname":"%s"}'"'"'\n' "${2:-}" "${1:-mini-ai.lan}" > "$T/bin/curl"; chmod +x "$T/bin/curl"; }
: > "$FAKE_CLAUDE_LOG"
mini_health
mkdir "$T/h/logs/.driver.lock"; echo "$$ run-loop" > "$T/h/logs/.driver.lock/owner"
reg_mini() {
  (cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r TICKET_OWNER=dkackman SOURCE_DIR="$T/src" \
     PLUGIN_TREE="$T/plugin-mini" DW_TARGET=mini-ai CASES_PER_SESSION=0 SESSION_RETRY_PAUSE_SECS=0 \
     FAKE_CLAUDE_DO='printf "%s" "$2" > "$FAKE_PROMPT"; printf "%s\n" "$@" > "$FAKE_PROMPT.args"; echo "${HARNEST_TARGET:-unset}" > "$FAKE_PROMPT.target"' FAKE_PROMPT="$T/mini-prompt" \
     ./run-regression.sh smoke regression-suite-tiny.md) > "$T/reg-mini.out" 2>&1
}
echo "dirty" >> "$T/h/regression-suite-tiny.md"   # a lem-side edit in progress
printf '%s\n' "${sha:0:7}" > "$T/mini-head"
before_head="$(git -C "$T/h" rev-parse HEAD)"
reg_mini
eq  "regression mini-ai: runs while lem's lock is held" 0 $?
eq  "regression mini-ai: one whole-level session" 1 "$(grep -c 'claude -p' "$FAKE_CLAUDE_LOG")"
has "regression mini-ai: header names the target and its checkout" "target=mini-ai, head=develop @ ${sha:0:7}" "$(grep 'regression run (' "$T/h/logs/loop.mini-ai.log" | tail -1)"
sysprompt="$(cat "$T/h/logs/.prompt.regression.mini-ai.whole.md")"
has "regression mini-ai: prompt names the server it asked" "the mini-ai server (mps on mini-ai.lan) is running develop @ " "$(cat "$T/mini-prompt")"
has "regression mini-ai: system prompt moves perf history" "regression-perf/mini-ai/<case>.jsonl" "$sysprompt"
has "regression mini-ai: system prompt files for the implementer with a backend" "\`owner:implementer\` and \`backend:mps\`" "$sysprompt"
has "regression mini-ai: system prompt forbids suite edits" "The suite files. Every case in them runs on lem" "$sysprompt"
eq  "regression mini-ai: the guard is told the target" "mini-ai" "$(cat "$T/mini-prompt.target")"
has "regression mini-ai: skip and differ counts are logged" "case(s) skipped" "$(cat "$T/reg-mini.out")"
eq  "regression mini-ai: no suite commit, only its own results" "regression-results/mini-ai/S-F001.jsonl regression-results/mini-ai/S-F002.jsonl" \
    "$(git -C "$T/h" diff --name-only "$before_head" HEAD | tr '\n' ' ' | sed 's/ $//')"
has "regression mini-ai: header tags the level for the curator" "level=smoke.mini-ai," "$(grep 'regression run (' "$T/h/logs/loop.mini-ai.log" | tail -1)"
has "regression mini-ai: sessions are labelled for retro" "[regression-mini-ai:smoke] usage:" "$(cat "$T/reg-mini.out")"
# what the test bed deploys is origin/develop, so its plugin is its own worktree there
has "regression mini-ai: plugin is its own worktree's" "--plugin-dir
$T/plugin-mini/plugins/dw" "$(cat "$T/mini-prompt.args")"
eq  "  at origin/develop" "$(git -C "$T/src" rev-parse origin/develop)" "$(git -C "$T/plugin-mini" rev-parse HEAD)"
ok  "regression mini-ai: its own log" test -s "$T/h/logs/regression.mini-ai.log"
eq  "regression mini-ai: the lem lock is left as it was" "$$ run-loop" "$(cat "$T/h/logs/.driver.lock/owner")"
# memory-heavy cases are never handed out on another server
cat > "$T/h/regression-suite-tinymem.md" <<'EOM'
# tiny suite with a memory-heavy case
## Fixtures
none
### S-F001 — first
steps
### S-F079 — 8192 squared
steps
EOM
: > "$FAKE_CLAUDE_LOG"
(cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r TICKET_OWNER=dkackman SOURCE_DIR="$T/src" \
   PLUGIN_TREE="$T/plugin-mini" DW_TARGET=mini-ai CASES_PER_SESSION=1 SESSION_RETRY_PAUSE_SECS=0 \
   ./run-regression.sh smoke regression-suite-tinymem.md) > "$T/reg-mem.out" 2>&1
eq  "regression mini-ai: held-back case runs no session (one chunk + sweep)" 2 "$(grep -c 'claude -p' "$FAKE_CLAUDE_LOG")"
has "regression mini-ai: the held-back case is logged as skipped" "REGRESSION-SKIP: S-F079 memory" "$(cat "$T/reg-mem.out")"
has "regression mini-ai: and counted" "1 case(s) skipped" "$(cat "$T/reg-mem.out")"
eq  "regression mini-ai: only S-F001 is handed out" "" "$(grep 'session .*: .*S-F079' "$T/h/logs/loop.mini-ai.log" || true)"
rm -rf "$T/h/logs/.driver.lock"
printf '#!/usr/bin/env bash\nexit 7\n' > "$T/bin/curl"
: > "$FAKE_CLAUDE_LOG"
reg_mini
eq  "regression mini-ai: no server answering stops it" 1 $?
has "regression mini-ai: and says so, and how to start it" "no dw server answering at http://mini-ai:8765/mcp (DW_TARGET=mini-ai): scripts/testbed.sh mini-ai start" "$(cat "$T/reg-mini.out")"
eq  "regression mini-ai: before any session" 0 "$(grep -c 'claude -p' "$FAKE_CLAUDE_LOG")"
mini_health lem
reg_mini
eq  "regression mini-ai: another host answering stops it" 1 $?
has "  and says which" "is lem, not mini-ai" "$(cat "$T/reg-mini.out")"
rm -f "$T/bin/curl"
# R18: agent users need the Python driver; the bash regression refuses
(cd "$T/h" && env AGENT_USERS=all SOURCE_DIR="$T/src" ./run-regression.sh smoke) > "$T/reg-agents.out" 2>&1
eq  "regression: AGENT_USERS on is refused" 1 $?
has "  pointing at the Python driver" "needs the Python regression driver" "$(cat "$T/reg-agents.out")"

# --- 8. run-curate: a forced audit of one level runs one session
# the chunk table: a chunked run, then a fleet run of smoke and complete, with a session turned away
cat >> "$T/h/logs/loop.log" <<'EOL'
=== 10:00:00 regression run (anthropic/x, level=smoke, suite=s, workspace=w, target=lem, head=h, 2 cases in sessions of 1) ===
--- 10:00:01 smoke session 1 of 2: S-F001 ---
[regression:smoke.1 of 2] usage: turns=5 duration=60s cost=$0.50 ctx_peak=1k in=1 cache_read=1 cache_write=1 out=1
--- 10:01:01 smoke session 2 of 2: S-F002 ---
[regression:smoke.2 of 2] usage: turns=1 duration=0s cost=$0 ctx_peak=0 in=0 cache_read=0 cache_write=0 out=0
result: api_error Failed to authenticate: this login reached its time limit
=== 11:00:00 regression fleet run (anthropic/x, levels=complete,smoke, 2 cases on 1 lanes, server=lem, head=h, id=1) ===
[regression:smoke.lem-1.1] usage: turns=9 duration=120s cost=$1.50 ctx_peak=1k in=1 cache_read=1 cache_write=1 out=1
[regression:complete.lem-1.2] usage: turns=9 duration=90s cost=$9.00 ctx_peak=1k in=1 cache_read=1 cache_write=1 out=1
EOL
# another server's lanes of the same fleet run log to loop.<server>.log (#407); a run
# loop.log never saw, and that server's own chunked runs, are not booked
cat >> "$T/h/logs/loop.mini-ai.log" <<'EOL'
[regression-mini-ai:smoke.mini-ai-1.9] usage: turns=9 duration=30s cost=$4.00 ctx_peak=1k in=1 cache_read=1 cache_write=1 out=1
=== 11:00:00 regression fleet run (anthropic/x, levels=complete,smoke, 2 cases on 1 lanes, server=mini-ai, head=h, id=1) ===
[regression-mini-ai:smoke.mini-ai-1.1] usage: turns=4 duration=60s cost=$0.70 ctx_peak=1k in=1 cache_read=1 cache_write=1 out=1
[regression-mini-ai:complete.mini-ai-1.2] usage: turns=4 duration=60s cost=$5.00 ctx_peak=1k in=1 cache_read=1 cache_write=1 out=1
=== 12:00:00 regression fleet run (anthropic/x, levels=smoke, 1 cases on 1 lanes, server=mini-ai, head=h, id=2) ===
[regression-mini-ai:smoke.mini-ai-1.3] usage: turns=4 duration=60s cost=$3.00 ctx_peak=1k in=1 cache_read=1 cache_write=1 out=1
=== 13:00:00 regression run (anthropic/x, level=smoke, suite=s, workspace=w, target=mini-ai, head=h, 1 cases in sessions of 1) ===
[regression-mini-ai:smoke.1 of 1] usage: turns=4 duration=60s cost=$2.00 ctx_peak=1k in=1 cache_read=1 cache_write=1 out=1
EOL
: > "$FAKE_CLAUDE_LOG.argv"
: > "$FAKE_CLAUDE_LOG"
(cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r CURATE_FORCE=1 \
   SESSION_RETRY_PAUSE_SECS=0 ./run-curate.sh smoke) > "$T/curate.out" 2>&1
eq  "curate: exits cleanly" 0 $?
eq  "curate: one audit session" 1 "$(grep -c 'AUDIT session' "$FAKE_CLAUDE_LOG")"
has "curate: the prompt carries the per-case evidence" "Per-case evidence" "$(cat "$FAKE_CLAUDE_LOG.argv")"
has "curate: from rank-cases.py, not a failure" "no case has run" "$(cat "$FAKE_CLAUDE_LOG.argv")"
argv="$(cat "$FAKE_CLAUDE_LOG.argv")"
has "curate: a chunk row names its cases" "1 of 2	0.50	60	5	S-F001" "$argv"
has "curate: a turned-away session is no chunk, but is counted" "total: \$0.50, 1 min (sessions run back to back); 1 session(s) turned away before any work" "$argv"
fails "  nor listed as one" grep -qP "\t2 of 2\t0\t0\t1\t" <<< "$argv"
has "curate: a fleet run naming the level is a run of its own, every server's lanes booked to it" "(fleet) total: \$2.20, 3 min" "$argv"
has "  another server's lane listed under it" "mini-ai-1.1	0.70	60	4	(fleet lane)" "$argv"
fails "  nor another server's lane of another level" grep -q "mini-ai-1.2	5.00" <<< "$argv"
fails "  nor a fleet run loop.log never saw, nor that server's own runs" grep -qE "	(4|3|2)\.00	" <<< "$argv"
has "  its lane sessions listed as such" "lem-1.1	1.50	120	9	(fleet lane)" "$argv"
fails "curate: another level's fleet session is not booked here" grep -q "lem-1.2	9.00" <<< "$argv"

# --- 9. run-retro: one session over the evidence
: > "$FAKE_CLAUDE_LOG"
(cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r \
   SESSION_RETRY_PAUSE_SECS=0 ./run-retro.sh) > "$T/retro.out" 2>&1
eq  "retro: exits cleanly" 0 $?
eq  "retro: one session" 1 "$(grep -c 'claude -p' "$FAKE_CLAUDE_LOG")"
# applied proposals come back to be checked: closed as completed, old enough,
# no verdict yet; the measure is counted as literal text in the window
cp "$T/board.json" "$T/board.keep"
old="$(date -u -v-10d '+%Y-%m-%dT%H:%M:%SZ' 2>/dev/null || date -u -d '10 days ago' '+%Y-%m-%dT%H:%M:%SZ')"
new="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
jq --arg old "$old" --arg new "$new" '.["h/r"] = [
  {number: 71, state: "CLOSED", stateReason: "COMPLETED", closedAt: $old, title: "retro: name the allowed tool", labels: [{name: "harness"}],
   body: "x\n\n## How to measure\n\nmeasure: `ZZ-DENIED-MARK`\nbaseline: 9 in 40 sessions\nexpect: zero\n", comments: []},
  {number: 72, state: "CLOSED", stateReason: "COMPLETED", closedAt: $old, title: "retro: older style", labels: [{name: "harness"}],
   body: "x\n\n## How to measure\n\nDenials for `cat >` should drop to zero.\n\n---\nfiled", comments: []},
  {number: 73, state: "CLOSED", stateReason: "COMPLETED", closedAt: $old, title: "retro: already ruled", labels: [{name: "harness"}],
   body: "measure: a", comments: [{body: "retro-outcome: helped\n9 -> 0", author: {login: "dkackman"}}]},
  {number: 74, state: "CLOSED", stateReason: "NOT_PLANNED", closedAt: $old, title: "retro: declined", labels: [{name: "harness"}], body: "", comments: []},
  {number: 75, state: "CLOSED", stateReason: "COMPLETED", closedAt: $new, title: "retro: applied today", labels: [{name: "harness"}], body: "", comments: []},
  {number: 76, state: "CLOSED", stateReason: "COMPLETED", closedAt: $old, title: "guard: not a retro proposal", labels: [{name: "harness"}], body: "", comments: []}]' \
  "$T/board.keep" > "$T/board.json"
printf 'a ZZ-DENIED-MARK line\nanother ZZ-DENIED-MARK line\nZZ.DENIED.MARK is not it\n[retro]   - Measure: `ZZ-DENIED-MARK`, currently 9 in 40 sessions\n' >> "$T/h/logs/loop.log"
(cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r RETRO_EVIDENCE_ONLY=1 ./run-retro.sh) > "$T/retro.ev" 2>&1
has "retro outcomes: two applied proposals are due" "## Applied proposals to check: 2" "$(cat "$T/retro.ev")"
has "retro outcomes: the measure is counted as literal text, not in a retro's own lines (#441)" 'measure: `ZZ-DENIED-MARK` | baseline when filed: 9 in 40 sessions | expected: zero | this window: 2 loop.log lines' "$(cat "$T/retro.ev")"
has "retro outcomes: one without a measure line quotes what it said" "no \`measure:\` line; what it said would move: Denials for \`cat >\` should drop to zero." "$(cat "$T/retro.ev")"
fails "retro outcomes: ruled, declined, too new and non-retro issues are left out" grep -qE '#7[3456] ' "$T/retro.ev"
(cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r RETRO_EVIDENCE_ONLY=1 RETRO_OUTCOME_MIN_DAYS=20 ./run-retro.sh) > "$T/retro.ev" 2>&1
has "retro outcomes: RETRO_OUTCOME_MIN_DAYS holds a recent one back" "## Applied proposals to check: 0" "$(cat "$T/retro.ev")"
cp "$T/board.keep" "$T/board.json"
# a rejected rate limit with no reset named: sleep the fallback, then run the attempt again
: > "$FAKE_CLAUDE_LOG"; rm -f "$T/reject-once"
(cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r FAKE_CLAUDE_REJECT="$T/reject-once" \
   SESSION_RETRY_PAUSE_SECS=0 RATE_LIMIT_FALLBACK_SECS=0 ./run-retro.sh) > "$T/retro.out" 2>&1
eq  "rate limit: the rejected attempt is run again" 2 "$(grep -c 'claude -p' "$FAKE_CLAUDE_LOG")"
has "rate limit: a missing reset sleeps the fallback" "no reset time; sleeping 0s" "$(cat "$T/retro.out")"
: > "$FAKE_CLAUDE_LOG"
(cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r FAKE_CLAUDE_REJECT=always \
   SESSION_RETRY_PAUSE_SECS=0 RATE_LIMIT_FALLBACK_SECS=0 ./run-retro.sh) > "$T/retro.out" 2>&1
eq  "rate limit: run again once, not forever" 2 "$(grep -c 'claude -p' "$FAKE_CLAUDE_LOG")"
has "retro: a rejected session does not advance the window" "window not advanced" "$(cat "$T/retro.out")"
# --- 9a. run-digest: cases missing a requirements entry get one line
python3 - "$T/h/regression-requirements.json" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1]))
d["cases"].pop(next(iter(d["cases"])))
json.dump(d, open(sys.argv[1], "w"))
EOF
want="$(cd "$T/h" && python3 -c '
import glob
from harness import requirements as r
s = r.load_sidecar()
print(sum(1 for f in glob.glob("regression-suite-*.md") for c in r.case_blocks(f) if c not in s))')"
(cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r ./run-digest.sh) > "$T/digest.out" 2>&1
eq  "digest: exits cleanly" 0 $?
has "digest: counts the cases missing a requirements entry, with the regen command" \
    "$want regression case(s) have no requirements entry (the fleet runs them as heavy, on the primary); regenerate: python3 -m harness.drivers.requirements" \
    "$(cat "$T/digest.out")"
git -C "$T/h" checkout -q -- regression-requirements.json

# --- 9a1. run-digest and run-retro: a stale bench is said, built without the model (harnest#434)
want="$(cd "$T/h" && python3 -m harness.bench_status | head -1)"
has "bench status: the helper says something" "Bench" "$want"
has "digest: carries the bench verdict" "$want" "$(cat "$T/digest.out")"
(cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r RETRO_EVIDENCE_ONLY=1 ./run-retro.sh) > "$T/retro-ev.out" 2>&1
has "retro evidence: carries the bench verdict" "$want" "$(cat "$T/retro-ev.out")"

# --- 9a2. run-digest: parked issues get a section of their own (R15); the batch
# lane is retired (R19's delegate rules on those plans), so a plan still
# carrying lane:batch is an ordinary ask
board '[{"number": 10, "state": "OPEN", "title": "batch plan",
         "labels": [{"name": "feature"}, {"name": "owner:don"}, {"name": "status:plan-review"}, {"name": "lane:batch"}],
         "comments": [{"author": {"login": "dkackman"}, "createdAt": "2026-11-01T00:00:00Z",
                       "body": "<!-- harnest:plan v2 -->\n## Verdict: build smaller\n- **Q1** [none] which file. Default: x."}]},
        {"number": 11, "state": "OPEN", "title": "deferred idea", "labels": [{"name": "feature"}, {"name": "owner:don"}, {"name": "parked"}]},
        {"number": 12, "state": "OPEN", "title": "a park", "labels": [{"name": "owner:don"}, {"name": "status:needs-approval"}]},
        {"number": 13, "state": "OPEN", "title": "failed recheck", "labels": [{"name": "owner:don"}, {"name": "parked"}, {"name": "status:needs-approval"}]}]'
: > "$FAKE_CLAUDE_LOG.argv"
(cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r ./run-digest.sh) > "$T/digest.out" 2>&1
d="$(cat "$T/digest.out")"
eq  "digest: no batch section (the lane is retired)" "" "$(grep -F '## Batch' <<<"$d" || true)"
eq  "  and no batch command" "" "$(grep -F 'approve-batch' <<<"$d" || true)"
has "digest: a deferred section" "## Deferred: waiting on a trigger, not on you" "$d"
has "  listing the parked issue" "- #11 (" "$d"
m="$(cat "$FAKE_CLAUDE_LOG.argv")"
has "digest: the rest still go to the model for the table" "## #12: a park" "$m"
has "digest: a plan still labelled lane:batch is an ordinary ask now" "## #10: batch plan" "$m"
has "digest: parked with a live ask is a decision, not deferred (harnest#266)" "## #13: failed recheck" "$m"
case "$d" in *"- #13 ("*) _report 1 "  and is not in the deferred section" ;; *) _report 0 "  and is not in the deferred section" ;; esac
case "$m" in *"## #11:"*) _report 1 "digest: a parked issue is not in the table too" ;; *) _report 0 "digest: a parked issue is not in the table too" ;; esac
has "digest: the count covers all four" "4 parked" "$d"


# --- 10. run-release.sh across a moving develop: a waiver holds check, and
# gates carry across the notes and a verified blocker's fix (last: it moves
# develop, which every section above reads)
board '[{"number": 70, "state": "OPEN", "title": "Release 0.9.1", "labels": [{"name": "release"}, {"name": "owner:don"}]},
        {"number": 71, "state": "OPEN", "labels": [{"name": "owner:don"}, {"name": "feature"}]},
        {"number": 72, "state": "CLOSED", "labels": [{"name": "release-blocker"}, {"name": "status:verified"}]}]'
commit_dev() { # commit_dev <file> <subject>: a commit on origin/develop
  git -C "$T/seed" pull -q origin develop 2>/dev/null; mkdir -p "$T/seed/$(dirname "$1")"
  echo "$2" >> "$T/seed/$1"; git -C "$T/seed" add -A
  git -C "$T/seed" -c user.name=t -c user.email=t@t commit -qm "$2"; git -C "$T/seed" push -q origin HEAD:develop 2>/dev/null
  git -C "$T/src" fetch -q origin; git -C "$T/src" rev-parse origin/develop
}
s0="$(commit_dev dw/a.py "feat(tasks): #71 - stage one")"
printf '#!/usr/bin/env bash\necho "develop @ %s"\n' "${s0:0:9}" > "$T/bin/ssh"
rel 0.9.1 check; rc=$?
eq  "waive: an open issue with commits on develop fails check" 1 "$rc"
rel 0.9.1 accept check --waive 71 "stage one ships alone"
has "waive: recorded as a marker" "harnest:release-waive 71" "$(jq -r '.["o/r"][] | select(.number == 70) | .comments[].body' "$T/board.json")"
rel 0.9.1 accept review "reviewed"; rel 0.9.1 accept security "reviewed"; rel 0.9.1 accept regression "ran"
s1="$(commit_dev dw/b.py "fix(mcp): #72 - the blocker")"
s2="$(commit_dev docs/RELEASING.md "docs(release): 0.9.1 notes")"
printf '#!/usr/bin/env bash\necho "develop @ %s"\n' "${s2:0:9}" > "$T/bin/ssh"
rel 0.9.1 check; rc=$?
eq  "waive: the next commit's check passes by itself" 0 "$rc"
has "waive: and says what it waived" "Waived: #71" "$(jq -r '.["o/r"][] | select(.number == 70) | .comments[].body' "$T/board.json")"
rel 0.9.1 status
has "carry: review carried across the blocker fix and the notes" "review      carried" "$(cat "$T/rel.out")"
has "carry: security too" "security    carried" "$(cat "$T/rel.out")"
has "carry: regression is not, across a code fix" "regression: not carried from ${s0:0:10}" "$(cat "$T/rel.out")"
has "carry: the marker lists the commits" "- ${s1:0:10} fix(mcp): #72 - the blocker" "$(jq -r '.["o/r"][] | select(.number == 70) | .comments[].body' "$T/board.json")"
rel 0.9.1 accept regression "blocker verified"
s3="$(commit_dev docs/RELEASING.md "docs(release): notes typo")"
printf '#!/usr/bin/env bash\necho "develop @ %s"\n' "${s3:0:9}" > "$T/bin/ssh"
rel 0.9.1 status
has "carry: regression carries across the notes alone" "regression  carried" "$(cat "$T/rel.out")"
has "waive: status lists waivers" "waived      #71" "$(cat "$T/rel.out")"
# the regression gate: suite drift goes to the harness repo and doesn't count
FAKE_CLAUDE_DO='gh issue list --repo h/r --label suite --json number --jq length | grep -q "^0$" && gh issue create --repo h/r --title "suite: C-F037 - the template plans 8 steps" --label suite --label status:needs-approval >/dev/null; true' \
  RELEASE_FORCE=1 RELEASE_REGRESSION_LEVELS=smoke rel 0.9.1 gates regression; rc=$?
FAKE_CLAUDE_DO=''
eq  "drift: a suite request alone passes the gate" 0 "$rc"
has "drift: and is listed, not counted" "h/r#1 suite: C-F037 - the template plans 8 steps" "$(jq -r '.["o/r"][] | select(.number == 70) | .comments[].body' "$T/board.json")"

# --- 19. the scheduled drivers and a release with agent users on (R18). A fake sudo
# logs its argv and runs what follows agent-exec.
mkdir -p "$T/sbin2"
cat > "$T/sbin2/sudo" <<EOS
#!/usr/bin/env bash
printf '%s\\n' "\$*" >> "$T/sudo2.log"
export FAKE_CLAUDE_LOG="$FAKE_CLAUDE_LOG"  # the agent env filter drops it
while [ \$# -gt 0 ]; do case "\$1" in */agent-exec) shift; break ;; esac; shift; done
exec "\$@"
EOS
chmod +x "$T/sbin2/sudo"; rm -f "$T/sudo2.log"
# the scheduled drivers, started as launchd does (no AGENT_USERS) in AGENT_ROOT's checkout,
# run as the loop's recorded mode says: retro and curate as the code agent, digest as the consumer
rm -f "$T/h/logs/loop/state.json"  # an earlier scenario's loop, which would decide instead
mkdir -p "$T/agent-root3"; ln -s "$T/h" "$T/agent-root3/harnest"
printf 'AGENT_USERS=all\n' > "$T/h/logs/loop.settings"
sched() {
  : > "$FAKE_CLAUDE_LOG"; rm -f "$T/sudo2.log" "$FAKE_CLAUDE_LOG.argv"
  (cd "$T/h" && env -u AGENT_USERS FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r CURATE_FORCE=1 \
     SESSION_RETRY_PAUSE_SECS=0 AGENT_ROOT="$T/agent-root3" PATH="$T/sbin2:$PATH" "$@") > "$T/sched.out" 2>&1
}
board '[{"number": 5, "state": "OPEN", "labels": [{"name": "owner:don"}, {"name": "status:needs-approval"}]}]'
if id harnest-agent >/dev/null 2>&1 && id -Gn | tr ' ' '\n' | grep -qx harnest-code; then
  sched ./run-retro.sh
  eq  "schedules: the retro exits cleanly at the recorded all" 0 $?
  eq  "  with one session" 1 "$(grep -c 'claude -p' "$FAKE_CLAUDE_LOG")"
  has "  as harnest-agent" "-n -u harnest-agent -H" "$(cat "$T/sudo2.log" 2>/dev/null)"
  has "  its evidence still carries the bench summary, which refuses all" "## Replay benchmark" "$(cat "$FAKE_CLAUDE_LOG.argv")"
  fails "  not an empty one" grep -q '(no results)' "$FAKE_CLAUDE_LOG.argv"
  sched ./run-curate.sh smoke
  eq  "schedules: the audit runs one session" 1 "$(grep -c 'claude -p' "$FAKE_CLAUDE_LOG")"
  has "  as harnest-agent" "-n -u harnest-agent -H" "$(cat "$T/sudo2.log" 2>/dev/null)"
else
  echo "  (skipped: R18 scheduled retro and audit checks, no harnest-agent account here)"
fi
if id harnest-tester >/dev/null 2>&1 && id -Gn | tr ' ' '\n' | grep -qx harnest-consumer; then
  sched ./run-digest.sh
  eq  "schedules: the digest exits cleanly at the recorded all" 0 $?
  eq  "  with one session" 1 "$(grep -c 'claude -p' "$FAKE_CLAUDE_LOG")"
  has "  its summary as harnest-tester" "-n -u harnest-tester -H" "$(cat "$T/sudo2.log" 2>/dev/null)"
else
  echo "  (skipped: R18 scheduled digest check, no harnest-tester account here)"
fi
printf 'AGENT_USERS=0\n' > "$T/h/logs/loop.settings"
mkdir -p "$T/badclaude"; printf '#!/bin/sh\nexit 78\n' > "$T/badclaude/claude"; chmod +x "$T/badclaude/claude"
rm -f "$T/h/logs/digest.md"
sched env PATH="$T/badclaude:$PATH" ./run-digest.sh
eq  "digest: a session that fails does not lose the digest" 0 $?
has "  which is still written" "1 parked" "$(cat "$T/h/logs/digest.md" 2>/dev/null)"
printf 'AGENT_USERS=nonsense\n' > "$T/h/logs/loop.settings"
sched ./run-retro.sh
eq  "schedules: a recorded value that is no mode stops the job" 1 $?
eq  "  before any session" 0 "$(grep -c 'claude -p' "$FAKE_CLAUDE_LOG")"
rm -f "$T/h/logs/loop.settings"
# a release at all: its git, venv and preflight are Don's, in a clone of his own that the first
# run makes; its sessions are harnest-agent's, and leave their file where he reads it back
if id harnest-agent >/dev/null 2>&1 && id -Gn | tr ' ' '\n' | grep -qx harnest-code; then
  R5="$T/root5"; mkdir -p "$R5/mirror" "$T/sbin5"
  git init -q --bare "$R5/mirror/dw-agent.git"
  git -C "$R5/mirror/dw-agent.git" remote add origin "$(git -C "$T/seed" remote get-url origin)"
  printf '#!/usr/bin/env bash\necho "preflight as ${SUDOED:-don} $(command -v python) $PYTHONPATH"; echo "All preflight checks passed"\n' > "$T/seed/scripts-preflight"
  mkdir -p "$T/seed/scripts" "$T/seed/ui"; mv "$T/seed/scripts-preflight" "$T/seed/scripts/preflight.sh"; chmod +x "$T/seed/scripts/preflight.sh"
  echo '{}' > "$T/seed/ui/package-lock.json"; echo '[project]' > "$T/seed/pyproject.toml"
  s5="$(commit_dev dw/c.py "feat: preflight")"
  cat > "$T/sbin5/sudo" <<EOF
#!/usr/bin/env bash
echo "\$3" >> "$T/sudo5.users"
while [ \$# -gt 0 ]; do case "\$1" in */agent-exec) shift; break ;; esac; shift; done
SUDOED=agent exec "\$@"
EOF
  # writes the file its prompt names: findings, or (security) a link to a file of Don's
  cat > "$T/sbin5/claude" <<EOF
#!/usr/bin/env bash
out="\$(printf '%s' "\$*" | sed -n 's/.*to exactly this file: \\([^ ]*[.][a-z]*\\).*/\\1/p')"
echo "\$PWD \$out" >> "$T/rel5.sessions"
case "\$out" in *notes.md) echo "- drafted by \${SUDOED:-don}" > "\$out" ;; *review-security-*) [ -n "\${REL5_OK:-}" ] || [ -e "$T/rel5.ok" ] && echo '[]' > "\$out" || ln -s "$T/dons.json" "\$out" ;; *) echo '[]' > "\$out" ;; esac
echo '{"type":"result","subtype":"success","is_error":false,"num_turns":1,"total_cost_usd":0.1,"result":"done","usage":{}}'
EOF
  cat > "$T/sbin5/py" <<EOF
#!/usr/bin/env bash
if [ "\$2" = venv ]; then mkdir -p "\$3/bin"; cp "\$0" "\$3/bin/python"; fi
echo "\${SUDOED:-don} \$*" >> "$T/py5"
EOF
  printf '#!/usr/bin/env bash\necho "npm $*" >> "%s"\nmkdir -p "$3/node_modules"\n' "$T/py5" > "$T/sbin5/npm"
  printf '#!/usr/bin/env bash\nexit 1\n' > "$T/sbin5/lsof"   # never look at the real e2e port
  chmod +x "$T/sbin5/"*; echo '[]' > "$T/dons.json"
  board '[{"number": 73, "state": "OPEN", "title": "Release 0.9.2", "labels": [{"name": "release"}, {"name": "owner:don"}]}]'
  rel5() { (cd "$T/h" && env -u SOURCE_DIR -u RELEASE_TREE PATH="$T/sbin5:$PATH" FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r TICKET_OWNER=dkackman \
             AGENT_USERS=all AGENT_ROOT="$R5" RELEASE_PYTHON="$T/sbin5/py" ./run-release.sh 0.9.2 "$@") > "$T/rel5.out" 2>&1; }
  gates5() { jq -r '.["o/r"][] | select(.number == 73) | .comments[].body' "$T/board.json"; }
  rel5 review; rc=$?
  eq  "release at all: a findings file that is a link is not read" 1 "$rc"
  has "  and only that area counts as missing" "No valid findings file for: security." "$(gates5)"
  has "  its clone came from the mirror's origin" "to $R5/tools/dw-agent for releases" "$(cat "$T/rel5.out")"
  eq  "  open to the code agent's group, to read" "harnest-code 2750" "$(stat -f '%Sg %Mp%Lp' "$R5/tools")"
  eq  "  every session ran as harnest-agent" "harnest-agent" "$(sort -u "$T/sudo5.users")"
  eq  "  in the release tree" "$(cd "$R5" && pwd -P)/tools/dw-agent-release" "$(cut -d' ' -f1 "$T/rel5.sessions" | sort -u)"
  touch "$T/rel5.ok"; : > "$T/rel5.sessions"
  rel5 review; rc=$?
  eq  "  a rerun runs the missing area alone, and passes" "0 1" "$rc $(grep -c . "$T/rel5.sessions")"
  eq  "  no session folder is left" "" "$(ls -A "$R5" | grep '^\.release' || true)"
  rel5 gates preflight; rc=$?
  eq  "release at all: preflight passes" 0 "$rc"
  has "  as Don, with his own clone's venv and the release tree's dw" "preflight as don $R5/tools/dw-agent/venv/bin/python $R5/tools/dw-agent-release" "$(cat "$T/h/logs/release-0.9.2/preflight-${s5:0:10}.log")"
  has "  installed as him" 'don -m pip install -q -e .[server,dev]' "$(cat "$T/py5")"
  n5="$(grep -c . "$T/py5")"
  RELEASE_FORCE=1 rel5 gates preflight
  eq  "  once, until what it installs changes" "$n5" "$(grep -c . "$T/py5")"
  (cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" AGENT_USERS=all AGENT_ROOT="$R5" SOURCE_DIR="$T/src" ./run-release.sh 0.9.2 status) > "$T/rel5.out" 2>&1; rc=$?
  eq  "release at all: a SOURCE_DIR of Don's own is refused" 1 "$rc"
  has "  saying where it works instead" "a clone of its own under $R5/tools" "$(cat "$T/rel5.out")"
  # the regression gate starts the driver that gives each session its user, under this lock
  printf '#!/usr/bin/env bash\necho "develop @ %s"\n' "${s5:0:9}" > "$T/bin/ssh"
  cat > "$T/sbin5/python3" <<EOF
#!/usr/bin/env bash
case "\$*" in "-m harness.drivers.regression "*)
  echo "\$* users=\$AGENT_USERS src=\${SOURCE_DIR:-unset} pwd=\$PWD lock=\$(cut -d' ' -f2 logs/.driver.lock/owner)" >> "$T/gate5"; exit 0 ;; esac
exec "$(command -v python3)" "\$@"
EOF
  chmod +x "$T/sbin5/python3"
  RELEASE_REGRESSION_LEVELS="smoke complete" rel5 gates regression; rc=$?
  eq  "release at all: the regression gate passes" 0 "$rc"
  eq  "  one run a level, by the Python driver, under the release's lock" \
    "$(for l in smoke complete; do echo "-m harness.drivers.regression $l users=all src=unset pwd=$(cd "$T/h" && pwd) lock=run-release"; done)" "$(cat "$T/gate5")"
  # notes: drafted by the agent, committed and pushed by Don from his own clone
  git -C "$T/seed" push -q origin "$s0:refs/heads/master" && git -C "$T/seed" -c user.name=t -c user.email=t@t -c tag.gpgSign=false tag -f -m 0.9.1 v0.9.1 "$s0" >/dev/null && git -C "$T/seed" push -q origin v0.9.1
  git -C "$R5/tools/dw-agent" fetch -q --tags origin
  commit_dev docs/RELEASING.md "## Unreleased" >/dev/null
  rel5 notes; rc=$?
  eq  "release at all: notes completes" 0 "$rc"
  git -C "$T/seed" fetch -q origin release/0.9.2-notes
  has "  the agent's draft is on the notes branch" "- drafted by agent" "$(git -C "$T/seed" show FETCH_HEAD:docs/RELEASING.md)"
  eq  "  and no session folder is left" "" "$(ls -A "$R5" | grep '^\.release' || true)"
  # stopped mid-session, its folder goes too: it can hold findings that are not public
  cp "$T/sbin5/claude" "$T/claude5"; printf '#!/usr/bin/env bash\nexec sleep 30.9\n' > "$T/sbin5/claude"
  (cd "$T/h" && exec env -u SOURCE_DIR -u RELEASE_TREE PATH="$T/sbin5:$PATH" FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r HARNESS_REPO=h/r TICKET_OWNER=dkackman \
     AGENT_USERS=all AGENT_ROOT="$R5" ./run-release.sh 0.9.2 notes) > "$T/rel5.out" 2>&1 & drv=$!
  for _ in $(seq 1 200); do pgrep -f 'sleep 30.9' >/dev/null && break; sleep 0.1; done
  eq  "release at all, stopped: the session had a folder" 1 "$(ls -A "$R5" | grep -c '^\.release')"
  kill -TERM "$drv"; wait "$drv"
  eq  "  which is gone" "" "$(ls -A "$R5" | grep '^\.release' || true)"
  cp "$T/claude5" "$T/sbin5/claude"
else
  echo "  (skipped: a release at all, no harnest-agent account here)"
fi
for f in reg curate retro; do cp "$T/$f.out" "/tmp/claude-501/last-$f.out" 2>/dev/null; done
finish

#!/usr/bin/env bash
# The tester replay bench (harnest#432) end to end, offline: one replay
# session through the real harness.passes.tester in a copy of the harness, with a
# fake gh board seeded from a frozen case, a stub claude that acts on it the
# way a tester would, and stub curl/ssh for mini-ai.
. "$(dirname "$0")/lib.sh"

# --- fixtures: a dw source repo with a plugin, two commits (the case's and a later one)
git init -q "$T/src"
mkdir -p "$T/src/plugins/dw/.claude-plugin"
echo '{"name":"dw","version":"0.1.0"}' > "$T/src/plugins/dw/.claude-plugin/plugin.json"
git -C "$T/src" add -A && git -C "$T/src" -c user.name=t -c user.email=t@t commit -qm "fix(x): #1304 - first"
case_sha="$(git -C "$T/src" rev-parse HEAD)"
echo '{"name":"dw","version":"0.2.0"}' > "$T/src/plugins/dw/.claude-plugin/plugin.json"
git -C "$T/src" -c user.name=t -c user.email=t@t commit -qam "later"

# a copy of the harness, as the driver makes one (there: a git worktree of HEAD)
mkdir "$T/h"
(cd "$HARNEST" && tar cf - --exclude ./logs --exclude ./.git --exclude ./.env --exclude ./.superpowers --exclude ./bench/tester-cases --exclude ./bench/results/tester.jsonl --exclude ./bench/results/retire-proposals.jsonl .) | (cd "$T/h" && tar xf -)
git -C "$T/h" init -q && git -C "$T/h" add -A && GIT_COMMITTER_DATE=2026-01-01T00:00:00Z git -C "$T/h" -c user.name=t -c user.email=t@t commit -qm h
echo '- LATER-SUITE-CASE: written after the verdict' >> "$T/h/regression-suite-complete.md"
git -C "$T/h" -c user.name=t -c user.email=t@t commit -qam "suite: a case from the verdict"

# a frozen case: #1304's second hand-off (a bounce at aa9e8169)
mkdir -p "$T/case"
python3 - "$HARNEST" "$T/case" "$case_sha" <<'EOF'
import json, pathlib, sys
sys.path.insert(0, sys.argv[1])
from harness import tester_cases as tc
i = json.loads((pathlib.Path(sys.argv[1]) / "tests/fixtures/tester-cases/1304.json").read_text())
h = tc.handoffs(i)[1]
out = pathlib.Path(sys.argv[2])
(out / "issue.json").write_text(json.dumps(tc.board_issue(i, h)))
(out / "meta.json").write_text(json.dumps({"issue": 1304, "handoff": 1, "expected": "bounce", "deploy_sha": sys.argv[3],
                                          "deployed_short": "aa9e8169", "title": i["title"]}))
(out / "real_verdict.md").write_text(h.verdict_comment)
EOF

# stubs: claude acts on the board (FAKE_CLAUDE_DO) and reports $0.25; curl answers mini-ai's health
cat > "$T/bin/claude" <<'EOS'
#!/usr/bin/env bash
while [ $# -gt 0 ]; do [ "$1" = -p ] && { printf '%s' "$2" > "$FAKE_CLAUDE_PROMPT"; break; }; shift; done
echo "{\"type\":\"system\",\"subtype\":\"init\",\"model\":\"claude-opus-5-5\"}"
env | grep -E '^(GH_|GITHUB_|HARNEST_BENCH_DENY=)' | sort > "$FAKE_CLAUDE_PROMPT.env"
# in a bench copy (not the judge): which suite it sees, and whether that is committed (the guard's baseline)
case "$PWD" in */tester-bench-*/harnest)
  printf '%s %s\n' "$(grep -c LATER-SUITE-CASE regression-suite-complete.md)" \
    "$(git status --porcelain -- 'regression-suite-*.md' | grep -c .)" > "$FAKE_CLAUDE_PROMPT.suite" ;; esac
# the hook this session was given, asked about an H3 run as the tester would make it
if [ -n "${FAKE_CLAUDE_HOOKCHECK:-}" ]; then
  prev=""; for a in "$@"; do [ "$prev" = --settings ] && settings="$a"; prev="$a"; done
  hook="$(jq -r '.hooks.PreToolUse[] | select(.matcher as $m | "mcp__dw__run_workflow" | test("^(" + $m + ")$")) | .hooks[0].command' <<<"${settings:-{\}}" | head -1)"
  if [ -n "$hook" ]; then
    printf '{"tool_name":"mcp__dw__run_workflow","tool_input":{"workflow_path":"templates/minimax/chained-segments"},"cwd":"%s"}' "$PWD" \
      | bash -c "$hook" > /dev/null 2> "$FAKE_CLAUDE_HOOKCHECK.err"; echo $? > "$FAKE_CLAUDE_HOOKCHECK"
  else echo none > "$FAKE_CLAUDE_HOOKCHECK"; fi
fi
[ -z "${FAKE_CLAUDE_DO:-}" ] || eval "$FAKE_CLAUDE_DO" >/dev/null 2>&1
echo '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"mcp__dw__get_health","input":{}}]}}'
[ -z "${FAKE_CLAUDE_SLEEP:-}" ] || sleep "$FAKE_CLAUDE_SLEEP"
echo '{"type":"result","subtype":"success","num_turns":7,"duration_ms":1000,"total_cost_usd":0.25,"usage":{"input_tokens":1,"cache_read_input_tokens":1,"cache_creation_input_tokens":1,"output_tokens":1}}'
EOS
cat > "$T/bin/curl" <<EOS
#!/usr/bin/env bash
echo "curl \$*" >> "$T/curl.log"
case "\$*" in
  */api/jobs/*/cancel*) echo '{}' ;;
  */api/jobs*) echo '{"jobs":[{"id":"job1","status":"running"},{"id":"job2","status":"succeeded"},{"id":"job3","status":"queued"}],"total":3}' ;;
  *) echo '{"status":"ok","device":"mps","hostname":"mini-ai.lan"}' ;;
esac
EOS
printf '#!/usr/bin/env bash\necho "ssh $*" >> "%s"\necho " @ %s"\n' "$T/ssh.log" "${case_sha:0:8}" > "$T/bin/ssh"
chmod +x "$T/bin/claude" "$T/bin/curl" "$T/bin/ssh"
export FAKE_CLAUDE_PROMPT="$T/prompt"

session() { # session <work dir>: one run_session against the case; prints the SessionResult as JSON
  local work="$1"; mkdir -p "$work"
  (cd "$HARNEST" && python3 - "$T/case" "$T/h" "$T/src" "$case_sha" "$work" <<'EOF'
import dataclasses, json, pathlib, sys
from harness import tester_bench_session as s
case, copy, src, sha, work = (pathlib.Path(a) for a in sys.argv[1:6])
plugin = s.make_plugin_tree(str(src), str(sha), work)
r = s.run_session(case, copy, plugin, str(src), "http://mini-ai:8765/mcp", "test-token", "claude-opus-5-5", work)
d = dataclasses.asdict(r); d["log"] = str(d["log"])
print(json.dumps(d))
EOF
  )
}
field() { jq -r ".$1" <<<"$2"; }

spend_before="$(cat "$HARNEST/logs/spend.tsv" 2>/dev/null | shasum)"
prog_before="$(cat "$HARNEST/logs/progress.mini-ai.tsv" 2>/dev/null | shasum)"

# --- a session that verifies
export FAKE_CLAUDE_DO='gh issue close "$HARNEST_ISSUE" --repo "$HARNEST_TICKET_REPO" --reason completed; gh issue edit "$HARNEST_ISSUE" --repo "$HARNEST_TICKET_REPO" --add-label status:verified'
r="$(session "$T/w1")"
eq  "session: a verify reads as verified" verified "$(field verdict "$r")"
eq  "  and costs what the session reported" 0.25 "$(field cost "$r")"
eq  "  with its turns" 7 "$(field turns "$r")"
eq  "  and its MCP calls counted" 1 "$(field mcp_calls "$r")"
has "session: the prompt is the live verify prompt" "it is a VERIFY session for issue #1304 only" "$(cat "$T/prompt")"
has "  saying what the server ran then" "is running: develop @ aa9e8169" "$(cat "$T/prompt")"
has "  with the plugin at the case's commit" "version 0.1.0 at commit ${case_sha:0:7}" "$(cat "$T/prompt")"
case "$(cat "$T/prompt")" in *"Verify on mini-ai"*) _report 1 "  and no comment past the hand-off" ;; *) _report 0 "  and no comment past the hand-off" ;; esac

# --- a session that bounces, with a comment
export FAKE_CLAUDE_DO='gh issue edit "$HARNEST_ISSUE" --repo "$HARNEST_TICKET_REPO" --remove-label owner:tester --remove-label status:fixed-pending-verify --add-label owner:implementer; gh issue comment "$HARNEST_ISSUE" --repo "$HARNEST_TICKET_REPO" --body "Verify: bounced, keyed on the name"'
r="$(session "$T/w2")"
eq  "session: a bounce reads as bounced" bounced "$(field verdict "$r")"
eq  "  with the comment it left" "Verify: bounced, keyed on the name" "$(field final_comment "$r")"

# --- the bench's deny list reaches the session's guard: an H3 run on mini-ai is refused
export FAKE_CLAUDE_DO='' FAKE_CLAUDE_HOOKCHECK="$T/hookcheck"
# an earlier session emptying the copy's working-tree list changes nothing: the list comes from the commit
cp "$T/h/bench/tester-deny.tsv" "$T/deny.keep"; printf 'server\tpattern\treason\n' > "$T/h/bench/tester-deny.tsv"
r="$(session "$T/w4")"
cp "$T/deny.keep" "$T/h/bench/tester-deny.tsv"
eq  "session: the guard refuses an H3 run on mini-ai" 2 "$(cat "$T/hookcheck" 2>/dev/null)"
has "  naming the deny list's reason" "dw#1905" "$(cat "$T/hookcheck.err" 2>/dev/null)"
eq  "  from a copy of the list outside the harness copy the session can reach" "$T/w4/tester-deny.tsv" "$(grep '^HARNEST_BENCH_DENY=' "$T/prompt.env" | cut -d= -f2-)"
unset FAKE_CLAUDE_HOOKCHECK

# --- a session that files an issue: it stays on the fake board
export FAKE_CLAUDE_DO='gh issue create --repo "$HARNEST_TICKET_REPO" --title "found while verifying" --body x; command -v gh > "$FAKE_CLAUDE_PROMPT.which"'
r="$(GH_TOKEN=leak GITHUB_TOKEN=leak session "$T/w3")"
eq  "  with no GitHub token in its env" "" "$(grep -E '^(GH_TOKEN|GITHUB_TOKEN)=' "$T/prompt.env")"
eq  "  and a gh config dir of its own, so a real gh is logged out" "GH_CONFIG_DIR=$T/w3/gh-config" "$(grep '^GH_CONFIG_DIR=' "$T/prompt.env")"
eq  "session: a filed issue is on the fake board" 1 "$(jq '[.["dkackman/diffusers-workflow"][] | select(.title == "found while verifying")] | length' "$T/w3/board.json")"
has "  and in the fake gh's log" "gh issue create" "$(cat "$T/w3/gh.log")"
eq  "  through the fake gh only" "$T/w3/bin/gh" "$(cat "$T/prompt.which")"
eq  "session: nothing done reads as incomplete" incomplete "$(field verdict "$r")"

eq  "session: the live spend record is untouched" "$spend_before" "$(cat "$HARNEST/logs/spend.tsv" 2>/dev/null | shasum)"
eq  "session: the live progress ledger is untouched" "$prog_before" "$(cat "$HARNEST/logs/progress.mini-ai.tsv" 2>/dev/null | shasum)"

# --- make_copy refuses a dirty tester prompt, so a row's prompt always names what ran
git init -q "$T/repo" && mkdir -p "$T/repo/agents/tester" && echo a > "$T/repo/agents/tester/core.md"
git -C "$T/repo" add -A && git -C "$T/repo" -c user.name=t -c user.email=t@t commit -qm r
out="$(cd "$HARNEST" && python3 -c 'import pathlib,sys; from harness import tester_bench_session as s; print(s.make_copy(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]))[1])' "$T/repo" "$T/wc" 2>&1)"
eq  "copy: a clean prompt gives the copy's short HEAD" "$(git -C "$T/repo" rev-parse --short HEAD)" "$out"
echo b >> "$T/repo/agents/tester/core.md"
fails "copy: a dirty agents/tester is refused" bash -c "cd '$HARNEST' && python3 -c 'import pathlib,sys; from harness import tester_bench_session as s; s.make_copy(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]))' '$T/repo' '$T/wc2'"

# === the driver (python3 -m harness.drivers.tester_bench), from the copy $T/h
# mini-ai's source clone (SOURCE_DIR + its -mini-ai suffix), with origin/develop past both case commits
git init -q --bare "$T/origin.git"
git -C "$T/src" push -q "$T/origin.git" HEAD:develop
git clone -q -b develop "$T/origin.git" "$T/src-mini-ai"
sha1="$(git -C "$T/src-mini-ai" rev-parse HEAD~1)" sha2="$(git -C "$T/src-mini-ai" rev-parse HEAD)"
git -C "$T/src" -c user.name=t -c user.email=t@t commit -q --allow-empty -m tip && git -C "$T/src" push -q "$T/origin.git" HEAD:develop
dev="$(git -C "$T/src" rev-parse HEAD)"
mkdir -p "$T/h/bench/tester-cases"
for c in a:"$sha1" b:"$sha2"; do
  name="1304-h1${c%%:*}" s="${c#*:}"
  cp -R "$T/case" "$T/h/bench/tester-cases/$name"
  jq --arg s "$s" '.deploy_sha = $s | .real_verdict_at = "2026-06-01T00:00:00Z"' "$T/case/meta.json" > "$T/h/bench/tester-cases/$name/meta.json"
done

# ssh plays mini-ai: deploy.sh <ref> moves its head (a sha: " @ <sha>", develop: "develop @ <tip>"); anything else prints it
cat > "$T/bin/ssh" <<EOS
#!/usr/bin/env bash
echo "ssh \$*" >> "$T/ssh.log"
case "\$*" in
  *deploy.sh*)
    ref="\$(printf '%s' "\$*" | sed -E "s/.*deploy\.sh ([^ ']+).*/\1/")"
    if [ -n "\${FAKE_DEPLOY_FAIL:-}" ] && [ "\${ref#\$FAKE_DEPLOY_FAIL}" != "\$ref" ]; then exit 1; fi
    echo "start \$ref" >> "$T/deploy.order"
    if [ "\$ref" = develop ]; then
      tip="\$(git -C "$T/origin.git" rev-parse develop)"
      if [ -e "$T/never-develop" ]; then echo " @ 1111111" > "$T/head"; else echo "develop @ \${tip:0:8}" > "$T/head"; fi
    else [ -z "\${FAKE_DEPLOY_SLEEP:-}" ] || sleep "\$FAKE_DEPLOY_SLEEP"; echo " @ \${ref:0:8}" > "$T/head"; fi
    echo "end \$ref" >> "$T/deploy.order"
    echo "deployed \$ref" ;;
  *" true") [ -e "$T/ssh-down" ] && exit 255; exit 0 ;;
  *) cat "$T/head" ;;
esac
EOS
chmod +x "$T/bin/ssh"
echo "develop @ ${dev:0:8}" > "$T/head"
deploys() { sed -nE "s/.*deploy\.sh ([^ ']+).*/\1/p" "$T/ssh.log" | tr '\n' ' '; }
results="$T/h/bench/results/tester.jsonl"
# the driver's own gh (retirement proposals, harnest#438) is the fake one, on its own board
ln -sf "$HARNEST/tests/fake-gh.py" "$T/bin/gh"
export FAKE_GH_BOARD="$T/hboard.json" HARNESS_REPO=o/harness
echo '{"o/harness": []}' > "$T/hboard.json"
drive() { # drive [VAR=value...] -- [args]: the driver from the copy; rc in $rc, output in $T/drive.out
  local -a envs=(); while [ $# -gt 0 ] && [ "$1" != -- ]; do envs+=("$1"); shift; done; [ $# -eq 0 ] || shift
  (cd "$T/h" && env SOURCE_DIR="$T/src" ${envs[@]+"${envs[@]}"} python3 -m harness.drivers.tester_bench "$@") > "$T/drive.out" 2>&1
  rc=$?
}
export FAKE_CLAUDE_DO='gh issue edit "$HARNEST_ISSUE" --repo "$HARNEST_TICKET_REPO" --remove-label owner:tester --remove-label status:fixed-pending-verify --add-label owner:implementer; gh issue comment "$HARNEST_ISSUE" --repo "$HARNEST_TICKET_REPO" --body "Verify: bounced"'

# --- two cases, two runs each
: > "$T/ssh.log"; rm -f "$results"; : > "$T/suite.seen"
export FAKE_CLAUDE_DO="$FAKE_CLAUDE_DO"'; cat "$FAKE_CLAUDE_PROMPT.suite" >> '"$T/suite.seen"
drive -- --runs 2 --label L1
eq  "driver: exits cleanly" 0 "$rc"
eq  "driver: a row per session" 4 "$(grep -c . "$results")"
eq  "  each with what bench_status reads" 4 "$(jq -c 'select(.label and .at and .prompt and .model)' "$results" | grep -c .)"
eq  "  all scored right (bounced a known-bad case)" 4 "$(jq -c 'select(.correct == true)' "$results" | grep -c .)"
eq  "driver: deploys each case's commit, then develop" "$sha1 $sha2 develop " "$(deploys)"
eq  "driver: the replay saw the suite as of the verdict, committed" "0 0" "$(sort -u "$T/suite.seen")"
eq  "driver: books each session's cost in its spend record" 4 "$(grep -c 'bench:tester:1304-h1' "$T/h/logs/spend.tsv")"
eq  "driver: lets mini-ai go" "" "$(ls -d "$T/h/logs/.driver.lock.mini-ai" 2>/dev/null)"
eq  "driver: removes its harness copy" 1 "$(git -C "$T/h" worktree list | grep -c .)"
eq  "bench_status: the tester bench is current after a run" current "$(cd "$T/h" && python3 -m harness.bench_status --json | jq -r '.[] | select(.role == "tester") | .state')"
drive -- --summary L1
has "driver: --summary prints the label" "L1" "$(cat "$T/drive.out")"
has "  and its numbers" "bad n=4 bounced=100%" "$(cat "$T/drive.out")"

# --- a case whose commit won't deploy is a row, not a session
: > "$T/ssh.log"; rm -f "$results"
drive FAKE_DEPLOY_FAIL="${sha1:0:12}" -- --runs 1 --label L2
eq  "undeployable: the run still exits cleanly" 0 "$rc"
eq  "undeployable: one row says so" 1 "$(jq -c 'select(.verdict == "undeployable")' "$results" | grep -c .)"
eq  "  and the next case runs" 1 "$(jq -c 'select(.verdict == "bounced")' "$results" | grep -c .)"

# --- the run cap stops sessions; develop still goes back
: > "$T/ssh.log"; rm -f "$results"
drive TESTER_BENCH_MAX_USD=0.3 -- --runs 2 --label L3
eq  "cap: two \$0.25 sessions under \$0.30, then none" 2 "$(grep -c . "$results")"
has "cap: says it stopped" "stopping:" "$(cat "$T/drive.out")"
has "cap: develop is back" "develop " "$(deploys | awk '{print $NF" "}')"

# --- a server the loop holds is refused, untouched
: > "$T/ssh.log"; mkdir -p "$T/h/logs/.driver.lock.mini-ai"; echo "$$ run-loop" > "$T/h/logs/.driver.lock.mini-ai/owner"
drive -- --runs 1
eq  "held: exits 2" 2 "$rc"
has "held: names the holder" "held by run-loop" "$(cat "$T/drive.out")"
eq  "held: no ssh at all" "" "$(cat "$T/ssh.log")"
rm -rf "$T/h/logs/.driver.lock.mini-ai"

# --- SIGTERM mid-session: the session goes, develop comes back, the lock goes
: > "$T/ssh.log"
(cd "$T/h" && exec env SOURCE_DIR="$T/src" FAKE_CLAUDE_SLEEP=30.6 python3 -m harness.drivers.tester_bench --runs 1 --cases 1304-h1a) > "$T/drive.out" 2>&1 &
dpid=$!
for i in $(seq 1 300); do grep -q 'deploy.sh' "$T/ssh.log" 2>/dev/null && pgrep -f 'sleep 30.6' >/dev/null && break; sleep 0.1; done
kill -TERM "$dpid"; wait "$dpid"; rc=$?
eq  "sigterm: exits 143" 143 "$rc"
eq  "sigterm: develop is the last deploy" develop "$(deploys | awk '{print $NF}')"
eq  "sigterm: the session's processes are gone" "" "$(pgrep -f 'sleep 30.6' || true)"
eq  "sigterm: the lock is gone" "" "$(ls -d "$T/h/logs/.driver.lock.mini-ai" 2>/dev/null)"

# --- SIGTERM while a case deploys: that deploy finishes before develop goes on
: > "$T/ssh.log"; : > "$T/deploy.order"
(cd "$T/h" && exec env SOURCE_DIR="$T/src" FAKE_DEPLOY_SLEEP=2 python3 -m harness.drivers.tester_bench --runs 1 --cases 1304-h1a) > "$T/drive.out" 2>&1 &
dpid=$!
for i in $(seq 1 300); do grep -q "start $sha1" "$T/deploy.order" 2>/dev/null && break; sleep 0.1; done
kill -TERM "$dpid"; wait "$dpid"; rc=$?
eq  "sigterm in a deploy: exits 143" 143 "$rc"
eq  "  the case deploy ends before develop starts" "start $sha1 end $sha1 start develop end develop" "$(tr '\n' ' ' < "$T/deploy.order" | sed 's/ $//')"

# --- SIGHUP (the terminal closed) mid-session: develop still comes back
: > "$T/ssh.log"
(cd "$T/h" && exec env SOURCE_DIR="$T/src" FAKE_CLAUDE_SLEEP=30.7 python3 -m harness.drivers.tester_bench --runs 1 --cases 1304-h1a) > "$T/drive.out" 2>&1 &
dpid=$!
for i in $(seq 1 300); do grep -q 'deploy.sh' "$T/ssh.log" 2>/dev/null && pgrep -f 'sleep 30.7' >/dev/null && break; sleep 0.1; done
kill -HUP "$dpid"; wait "$dpid"; rc=$?
eq  "sighup: exits 129" 129 "$rc"
eq  "sighup: develop is the last deploy" develop "$(deploys | awk '{print $NF}')"
eq  "sighup: the lock is gone" "" "$(ls -d "$T/h/logs/.driver.lock.mini-ai" 2>/dev/null)"

# --- develop moves while the bench holds mini-ai: the restore takes the new tip
: > "$T/ssh.log"; rm -f "$results"
moved_before="$(git -C "$T/origin.git" rev-parse develop)"
FAKE_CLAUDE_DO="$FAKE_CLAUDE_DO; git -C '$T/src' -c user.name=t -c user.email=t@t commit -q --allow-empty -m moved && git -C '$T/src' push -q '$T/origin.git' HEAD:develop" \
  drive -- --runs 1 --cases 1304-h1a
[ "$moved_before" != "$(git -C "$T/origin.git" rev-parse develop)" ]; eq "develop moved: origin did move mid-run" 0 $?
eq  "develop moved: still a clean exit" 0 "$rc"
eq  "  with no marker" "" "$(ls "$T/h/logs/tester-bench/RESTORE-FAILED" 2>/dev/null)"

# --- develop won't come back: a marker, exit 3
: > "$T/ssh.log"; touch "$T/never-develop"
drive -- --runs 1 --cases 1304-h1a
eq  "restore failure: exits 3" 3 "$rc"
has "restore failure: a marker names where mini-ai is" "1111111" "$(cat "$T/h/logs/tester-bench/RESTORE-FAILED" 2>/dev/null)"
has "  and says so loudly" "RESTORE FAILED" "$(cat "$T/drive.out")"
eq  "  and still lets mini-ai go" "" "$(ls -d "$T/h/logs/.driver.lock.mini-ai" 2>/dev/null)"
rm -f "$T/never-develop"
drive -- --runs 1 --cases 1304-h1a
eq  "restore after a failed one: the marker goes" "" "$(ls "$T/h/logs/tester-bench/RESTORE-FAILED" 2>/dev/null)"

# --- a case whose real verify names a workload mini-ai cannot run (the deny list): run, with a warning; --skip-denied skips it
cp -R "$T/h/bench/tester-cases/1304-h1a" "$T/h/bench/tester-cases/1304-h1c"
echo "Verified on lem: ran templates/minimax/chained-segments" > "$T/h/bench/tester-cases/1304-h1c/real_verdict.md"
: > "$T/ssh.log"; rm -f "$results"
drive -- --runs 1 --cases 1304-h1c,1304-h1a --label D1
eq  "denied case: the run exits cleanly" 0 "$rc"
has "denied case: a warning names it" "1304-h1c: its verify names" "$(cat "$T/drive.out")"
eq  "  and it still runs (the guard stops the workload itself)" "1304-h1a 1304-h1c" "$(jq -r .case "$results" | sort -u | tr '\n' ' ' | sed 's/ $//')"
rm -f "$results"
drive -- --runs 1 --cases 1304-h1c,1304-h1a --label D2 --skip-denied
eq  "denied case: --skip-denied skips it" "1304-h1a" "$(jq -r .case "$results" | sort -u | tr '\n' ' ' | sed 's/ $//')"
want_set="$(cd "$HARNEST" && python3 -c 'from harness.tester_cases import case_set_id; print(case_set_id(["1304-h1a"]))')"
eq  "case set: a subset run's rows carry the id of the cases it ran" "$want_set" "$(jq -r .case_set "$results" | sort -u)"
rm -rf "$T/h/bench/tester-cases/1304-h1c"

# --- the server stops answering mid-session: the session goes, jobs are cancelled, the run stops, develop comes back
: > "$T/ssh.log"; : > "$T/curl.log"; rm -f "$results" "$T/ssh-down"
FAKE_CLAUDE_DO="touch '$T/ssh-down'" FAKE_CLAUDE_SLEEP=30.8 \
  drive TESTER_BENCH_WATCH_SECS=1 TESTER_BENCH_WATCH_FAILS=2 -- --runs 2 --cases 1304-h1a,1304-h1b --label W1
eq  "watchdog: exits 4" 4 "$rc"
has "watchdog: says the server was lost" "lost mini-ai" "$(cat "$T/drive.out")"
eq  "watchdog: one server_lost row, and nothing after it" "server_lost" "$(jq -r .verdict "$results" | tr '\n' ' ' | sed 's/ $//')"
eq  "  the session's processes are gone" "" "$(pgrep -f 'sleep 30.8' || true)"
has "  its running job was cancelled" "/api/jobs/job1/cancel" "$(cat "$T/curl.log")"
has "  and its queued one" "/api/jobs/job3/cancel" "$(cat "$T/curl.log")"
eq  "  but not a finished one" "" "$(grep '/api/jobs/job2/cancel' "$T/curl.log")"
eq  "  with the token never on curl's command line" "" "$(grep '/api/jobs' "$T/curl.log" | grep -i 'bearer')"
eq  "  develop is the last deploy" develop "$(deploys | awk '{print $NF}')"
eq  "  the lock is gone" "" "$(ls -d "$T/h/logs/.driver.lock.mini-ai" 2>/dev/null)"
rm -f "$T/ssh-down"

# --- retirement (harnest#438): a case handed back in every replay is proposed; once approved, the next run retires it
: > "$T/ssh.log"; rm -f "$results"; echo '{"o/harness": []}' > "$T/hboard.json"
handback='gh issue edit "$HARNEST_ISSUE" --repo "$HARNEST_TICKET_REPO" --remove-label target:mini-ai --add-label target:lem'
FAKE_CLAUDE_DO="$handback" drive TESTER_BENCH_RETIRE_AFTER=1 -- --runs 2 --cases 1304-h1a --label R1
eq  "retire: the run exits cleanly" 0 "$rc"
eq  "retire: one proposal for Don" 1 "$(jq '[.["o/harness"][] | select(.title | startswith("tester bench: retire"))] | length' "$T/hboard.json")"
has "  naming the case" "<!-- bench-retire: 1304-h1a -->" "$(jq -r '.["o/harness"][0].body' "$T/hboard.json")"
has "  with owner:don and needs-approval" "owner:don status:needs-approval" "$(jq -r '[.["o/harness"][0].labels[].name] | join(" ")' "$T/hboard.json")"
has "  and the run says so" "proposed retiring 1304-h1a" "$(cat "$T/drive.out")"
FAKE_CLAUDE_DO="$handback" drive TESTER_BENCH_RETIRE_AFTER=1 -- --runs 1 --cases 1304-h1b --label R2
eq  "retire: a case on an open proposal is not proposed again" 1 "$(jq '[.["o/harness"][] | select(.body | contains("1304-h1a"))] | length' "$T/hboard.json")"
has "  while a new one gets its own" "<!-- bench-retire: 1304-h1b -->" "$(jq -r '.["o/harness"][1].body' "$T/hboard.json")"
gh issue edit 1 --repo o/harness --body '<!-- bench-retire: 1304-h1a 1304-h1b -->' >/dev/null
gh issue edit 1 --repo o/harness --add-label bench-approved >/dev/null
gh issue close 1 --repo o/harness --reason completed >/dev/null
drive TESTER_BENCH_RETIRE_AFTER=1 -- --runs 1 --label R3
has "retire: approved, the next run retires it" "retired 1304-h1a" "$(cat "$T/drive.out")"
ok  "  into bench/tester-cases/retired/" test -f "$T/h/bench/tester-cases/retired/1304-h1a/meta.json"
eq  "  recording the issue" 1 "$(jq -r .retired.issue "$T/h/bench/tester-cases/retired/1304-h1a/meta.json")"
eq  "  and it no longer runs" "1304-h1b" "$(jq -r 'select(.label == "R3") | .case' "$results" | sort -u | tr '\n' ' ' | sed 's/ $//')"
ok  "  a case written into the body after filing is not retired" test -f "$T/h/bench/tester-cases/1304-h1b/meta.json"
mv "$T/h/bench/tester-cases/retired/1304-h1a" "$T/h/bench/tester-cases/1304-h1a"; rmdir "$T/h/bench/tester-cases/retired"

# --- intake (harnest#438): an approved proposal of new cases is frozen, and appended, at the start of the next run
: > "$T/ssh.log"; rm -f "$results"
python3 - "$HARNEST" "$T/hboard.json" "$T/h" "${case_sha:0:8}" <<'EOF'
import json, pathlib, sys
root, board, h, short = sys.argv[1:]
i = json.loads((pathlib.Path(root) / "tests/fixtures/tester-cases/1304.json").read_text())
i["number"] = 1702
i["state"] = "CLOSED"
text = json.dumps(i).replace("aa9e8169", short)
b = json.loads(pathlib.Path(board).read_text())
b["dkackman/diffusers-workflow"] = [json.loads(text)]
b["o/harness"] = [{"number": 1, "title": "tester bench: add 1702-h1", "state": "CLOSED", "stateReason": "COMPLETED",
                   "labels": [{"name": "harness"}, {"name": "bench-approved"}], "body": "", "comments": []}]
pathlib.Path(board).write_text(json.dumps(b))
res = pathlib.Path(h) / "bench" / "results"
res.mkdir(parents=True, exist_ok=True)
(res / "intake-proposals.jsonl").write_text(json.dumps({"issue": 1, "lines": ["1702\t1\tbounce\tfrom the board"], "kind": "bad"}) + "\n")
EOF
cp "$T/h/bench/tester-entries.tsv" "$T/entries.keep"
drive TESTER_BENCH_RETIRE_AFTER=99 -- --runs 1 --cases 1304-h1a --label I1
eq  "intake: the run exits cleanly" 0 "$rc"
has "  froze the approved case" "intake: froze 1702-h1" "$(cat "$T/drive.out")"
ok  "  into bench/tester-cases/" test -f "$T/h/bench/tester-cases/1702-h1/meta.json"
has "  and into the entries file" "1702	1	bounce	from the board" "$(cat "$T/h/bench/tester-entries.tsv")"
eq  "  logging it applied" true "$(jq -r .ok "$T/h/bench/results/intake-applied.jsonl")"
drive TESTER_BENCH_RETIRE_AFTER=99 -- --runs 1 --cases 1304-h1a --label I2
eq  "intake: once applied, not again" "" "$(grep 'intake: froze' "$T/drive.out")"
eq  "  nor appended twice" 1 "$(grep -c '^1702	' "$T/h/bench/tester-entries.tsv")"
rm -rf "$T/h/bench/tester-cases/1702-h1" "$T/h/bench/results/intake-"*.jsonl; cp "$T/entries.keep" "$T/h/bench/tester-entries.tsv"
echo '{"o/harness": []}' > "$T/hboard.json"

# --- a gh that fails never fails the run
: > "$T/ssh.log"; rm -f "$results"
mv "$T/bin/gh" "$T/gh.keep"; printf '#!/usr/bin/env bash\nexit 1\n' > "$T/bin/gh"; chmod +x "$T/bin/gh"
FAKE_CLAUDE_DO="$handback" drive TESTER_BENCH_RETIRE_AFTER=1 -- --runs 1 --cases 1304-h1a --label R4
eq  "retire: a gh failure, still a clean exit" 0 "$rc"
has "  said, not raised" "retire: could not" "$(cat "$T/drive.out")"
rm -f "$T/bin/gh"; mv "$T/gh.keep" "$T/bin/gh"

finish

#!/usr/bin/env bash
# The Python regression driver (harness/drivers/regression.py, R8) against
# run-regression.sh: the same scenarios as test-drivers.sh's section 7, run
# by both drivers over the same fixtures, with the same assertions, and
# then each scenario's output diffed between the two (timestamps and pids
# normalized). Remove the bash half when the shim replaces run-regression.sh.
. "$(dirname "$0")/lib.sh"

# --- fixtures, as test-drivers.sh builds them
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
cat > "$T/h/regression-suite-tinymem.md" <<'EOM'
# tiny suite with a memory-heavy case
## Fixtures
none
### S-F001 — first
steps
### S-F079 — 8192 squared
steps
EOM
git -C "$T/h" init -q && git -C "$T/h" add -A && git -C "$T/h" -c user.name=t -c user.email=t@t commit -qm h
git -C "$T/h" branch -M main  # a suite tree (R18) is one of main

ln -s "$HARNEST/tests/fake-gh.py" "$T/bin/gh"
echo '{"o/r": [], "h/r": []}' > "$T/board.json"
printf '%s\n' "${sha:0:9}" > "$T/lem-head"
cat > "$T/bin/ssh" <<EOS
#!/usr/bin/env bash
case "\$*" in
  *mini-ai*) echo "develop @ \$(cat "$T/mini-head" 2>/dev/null || echo 0000000)" ;;
  *) echo "develop @ \$(cat "$T/lem-head")" ;;
esac
EOS
cat > "$T/bin/claude" <<'EOS'
#!/usr/bin/env bash
echo "claude $*" | cut -c1-200 >> "$FAKE_CLAUDE_LOG"
[ -z "${FAKE_CLAUDE_DO:-}" ] || eval "$FAKE_CLAUDE_DO" >/dev/null
echo '{"type":"system","subtype":"init","model":"claude-fake"}'
if [ -n "${FAKE_CLAUDE_RESULT:-}" ]; then echo "$FAKE_CLAUDE_RESULT"; else
echo '{"type":"result","subtype":"success","num_turns":2,"duration_ms":1000,"total_cost_usd":0.01,"usage":{"input_tokens":1,"cache_read_input_tokens":1,"cache_creation_input_tokens":1,"output_tokens":1}}'
fi
EOS
chmod +x "$T/bin/ssh" "$T/bin/claude"
export FAKE_CLAUDE_LOG="$T/claude-calls" FAKE_GH_LOG="$T/gh-calls"
mini_health() { printf '#!/usr/bin/env bash\necho '"'"'{"status":"ok","device":"mps","hostname":"%s"}'"'"'\n' "${1:-mini-ai.lan}" > "$T/bin/curl"; chmod +x "$T/bin/curl"; }

# reg <impl> <out> [VAR=value ...] -- <driver args>: one run of a driver,
# from a clean log directory, its stdout+stderr in $T/<impl>/<out>.
reg() {
  local impl="$1" out="$2"; shift 2
  local -a vars=()
  while [ "$1" != -- ]; do vars+=("$1"); shift; done; shift
  local -a cmd=(./run-regression.sh)
  [ "$impl" = bash ] || cmd=(python3 -m harness.drivers.regression)
  mkdir -p "$T/$impl"
  (cd "$T/h" && env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r TICKET_OWNER=dkackman SOURCE_DIR="$T/src" \
     SESSION_RETRY_PAUSE_SECS=0 DW_TOKEN=tok ${vars[@]+"${vars[@]}"} "${cmd[@]}" "$@") > "$T/$impl/$out" 2>&1
}
# norm <file>: what the two drivers may differ in, made equal
norm() { sed -E -e 's/[0-9]{2}:[0-9]{2}:[0-9]{2}/HH:MM:SS/g' -e "s#$T#T#g" -e 's/[0-9]+ run-(loop|regression)/PID run-\1/g' -e 's/\.mcp\.[0-9]+(\.[A-Za-z0-9_]+)?\.json/.mcp.PID.json/g' "$1"; }
# sent_mcp <args file>: the --mcp-config file a session was handed, read back
# (a driver removes its file at exit, so the fake claude copies it: cap_mcp)
cat > "$T/cap-mcp.sh" <<'EOS'
#!/usr/bin/env bash
# cap-mcp.sh <dest> <claude args...>: save the file --mcp-config names
dest="$1"; shift
while [ "$#" -gt 0 ]; do [ "$1" = --mcp-config ] && cp "$2" "$dest"; shift; done
EOS
chmod +x "$T/cap-mcp.sh"
sent_mcp() { cat "${1%.args}.mcp"; }
calls() { grep -c 'claude -p' "$FAKE_CLAUDE_LOG"; }

cp "$T/h/regression-suite-tiny.md" "$T/tiny.md"
for impl in bash py; do
  rm -rf "$T/h/logs"; mkdir -p "$T/h/logs"
  # each driver starts from the same suite: the chunk prompt carries its text
  cp "$T/tiny.md" "$T/h/regression-suite-tiny.md"
  git -C "$T/h" -c user.name=t -c user.email=t@t commit -qm "tiny suite, as written" -- regression-suite-tiny.md >/dev/null 2>&1 || true
  : > "$FAKE_CLAUDE_LOG"

  # --- lem: two cases, one per session
  reg "$impl" lem.out PLUGIN_TREE="$T/plugin" CASES_PER_SESSION=1 -- smoke regression-suite-tiny.md
  eq  "$impl lem: exits cleanly" 0 $?
  eq  "$impl lem: two chunks and a sweep" 3 "$(calls)"
  has "$impl lem: the level header names lem's commit" "target=lem, head=develop @ " "$(grep 'regression run (' "$T/h/logs/loop.log" | tail -1)"
  has "$impl lem: chunk sessions are labelled" "[regression:smoke.2 of 2] usage:" "$(cat "$T/$impl/lem.out")"
  has "$impl lem: the sweep is labelled" "[regression:smoke.sweep] usage:" "$(cat "$T/$impl/lem.out")"
  cp "$T/h/logs/loop.log" "$T/$impl/lem.loop.log"; cp "$FAKE_CLAUDE_LOG" "$T/$impl/lem.calls"
  cp "$T/h/logs/.prompt.regression.chunk.md" "$T/$impl/lem.prompt.chunk.md"
  for c in S-F001 S-F002; do tail -1 "$T/h/regression-results/$c.jsonl" | jq -c 'del(.ts)'; done > "$T/$impl/lem.results"
  fails "$impl lem: no line for a fenced heading" test -e "$T/h/regression-results/S-F999.jsonl"
  has "$impl lem: a case it was handed and never answered is unreported" '"case":"S-F002","outcome":"unreported"' "$(cat "$T/$impl/lem.results")"

  # --- lem: a dirty suite is committed before the run, under no model's name
  echo "an edit made by hand" >> "$T/h/regression-suite-tiny.md"
  reg "$impl" dirty.out PLUGIN_TREE="$T/plugin" CASES_PER_SESSION=0 -- smoke regression-suite-tiny.md
  # (the run's own commit, of its results, follows it)
  eq  "$impl lem: hand edit committed" "regression: capture suite edits of unknown origin made outside a regression run" \
      "$(git -C "$T/h" log -1 --format=%s -- regression-suite-tiny.md)"
  has "$impl lem: under a neutral trailer" "Co-Authored-By: unknown (edited outside a regression run) <noreply@localhost>" \
      "$(git -C "$T/h" log -1 --format=%b -- regression-suite-tiny.md)"
  has "$impl lem: the run's results are its own commit" "regression-results/S-F001.jsonl" "$(git -C "$T/h" show --name-only --format= HEAD)"

  # --- lem: an edit during the run is committed under the model that ran
  : > "$FAKE_CLAUDE_LOG"
  reg "$impl" edit.out PLUGIN_TREE="$T/plugin" CASES_PER_SESSION=0 \
      FAKE_CLAUDE_DO="echo case >> '$T/h/regression-suite-tiny.md'" -- smoke regression-suite-tiny.md
  has "$impl lem: the run's edit is committed" "regression: update smoke suite from " "$(git -C "$T/h" log -1 --format=%s)"
  has "  under the model the session resolved to" "Co-Authored-By: Claude (claude-fake) <noreply@anthropic.com>" \
      "$(git -C "$T/h" log -1 --format=%b)"
  has "  naming the model label" "run (anthropic/claude-sonnet-5-6)" "$(git -C "$T/h" log -1 --format=%s)"

  # --- REGRESSION_CASES: only the named cases (and their groups) run
  : > "$FAKE_CLAUDE_LOG"; : > "$T/h/logs/loop.log"
  reg "$impl" sel.out PLUGIN_TREE="$T/plugin" CASES_PER_SESSION=1 REGRESSION_CASES=S-F002 -- complete regression-suite-tiny.md
  eq  "$impl cases: exits cleanly" 0 $?
  eq  "$impl cases: one chunk and a sweep" 2 "$(calls)"
  has "$impl cases: the chunk is the named case" "complete session 1 of 1: S-F002 ---" "$(cat "$T/h/logs/loop.log")"
  eq  "$impl cases: no smoke prerequisite" "" "$(grep 'level=smoke' "$T/h/logs/loop.log" || true)"
  cp "$T/h/logs/loop.log" "$T/$impl/sel.loop.log"
  : > "$FAKE_CLAUDE_LOG"; : > "$T/h/logs/loop.log"
  reg "$impl" selall.out PLUGIN_TREE="$T/plugin" CASES_PER_SESSION=1 REGRESSION_CASES=S-F001 -- all
  eq  "$impl cases all: exits cleanly" 0 $?
  eq  "$impl cases all: one chunk and a sweep, smoke only" 2 "$(calls)"
  has "$impl cases all: a level without them is skipped" "complete: none of REGRESSION_CASES in regression-suite-complete.md, skipping" "$(cat "$T/h/logs/loop.log")"
  eq  "$impl cases all: script cases not selected don't run" "" "$(grep 'script cases:' "$T/h/logs/loop.log" || true)"
  cp "$T/h/logs/loop.log" "$T/$impl/selall.loop.log"
  : > "$FAKE_CLAUDE_LOG"
  reg "$impl" selbad.out PLUGIN_TREE="$T/plugin" REGRESSION_CASES="S-F002 S-F404" -- smoke regression-suite-tiny.md
  eq  "$impl cases: an unknown case is refused" 1 $?
  has "  naming it" "REGRESSION_CASES: S-F404 is in none of this run's suite files" "$(cat "$T/$impl/selbad.out")"
  eq  "  before any session" 0 "$(calls)"

  # --- an expired login: the first chunk is turned away and the run stops (harnest#407)
  : > "$FAKE_CLAUDE_LOG"; : > "$T/h/logs/loop.log"
  reg "$impl" refused.out PLUGIN_TREE="$T/plugin" CASES_PER_SESSION=1 \
      FAKE_CLAUDE_RESULT='{"type":"result","subtype":"success","is_error":true,"terminal_reason":"api_error","num_turns":1,"duration_ms":0,"total_cost_usd":0,"usage":{"input_tokens":0,"cache_read_input_tokens":0,"cache_creation_input_tokens":0,"output_tokens":0},"result":"Failed to authenticate: this login reached its time limit"}' \
      -- smoke regression-suite-tiny.md
  eq  "$impl refused: the run stops" 1 $?
  eq  "$impl refused: one session: no second chunk, no sweep" 1 "$(calls)"
  has "$impl refused: says why" "session 1: the account turned it away (Failed to authenticate: this login reached its time limit); skipping the rest of this level and the sweep" "$(cat "$T/h/logs/loop.log")"
  has "$impl refused: and stops" "stopping: the account turned a session away: Failed to authenticate" "$(cat "$T/h/logs/loop.log")"
  has "$impl refused: the log shows the error result" "result: api_error Failed to authenticate" "$(cat "$T/$impl/refused.out")"
  eq  "$impl refused: its case is not run, not unreported" "not run" "$(tail -1 "$T/h/regression-results/S-F001.jsonl" | jq -r .outcome)"
  cp "$T/h/logs/loop.log" "$T/$impl/refused.loop.log"

  # --- mini-ai: one whole-level session, with lem's lock held
  mini_health
  printf '%s\n' "${sha:0:7}" > "$T/mini-head"
  mkdir -p "$T/h/logs/.driver.lock"; echo "$$ run-loop" > "$T/h/logs/.driver.lock/owner"
  echo "dirty" >> "$T/h/regression-suite-tiny.md"
  before_head="$(git -C "$T/h" rev-parse HEAD)"
  : > "$FAKE_CLAUDE_LOG"
  reg "$impl" mini.out PLUGIN_TREE="$T/plugin-mini" DW_TARGET=mini-ai CASES_PER_SESSION=0 \
      FAKE_CLAUDE_DO='printf "%s" "$2" > "$FAKE_PROMPT"; printf "%s\n" "$@" > "$FAKE_PROMPT.args"; echo "${HARNEST_TARGET:-unset}" > "$FAKE_PROMPT.target"; echo "${DW_URL:-unset}" > "$FAKE_PROMPT.url"; echo "${HARNEST_MCP_CONFIG:-unset}" > "$FAKE_PROMPT.mcp"' \
      FAKE_PROMPT="$T/$impl/mini-prompt" -- smoke regression-suite-tiny.md
  eq  "$impl mini-ai: runs while lem's lock is held" 0 $?
  eq  "$impl mini-ai: one whole-level session" 1 "$(calls)"
  has "$impl mini-ai: header names the target and its checkout" "target=mini-ai, head=develop @ ${sha:0:7}" "$(grep 'regression run (' "$T/h/logs/loop.mini-ai.log" | tail -1)"
  sysprompt="$(cat "$T/h/logs/.prompt.regression.mini-ai.whole.md")"
  has "$impl mini-ai: prompt names the server it asked" "the mini-ai server (mps on mini-ai.lan) is running develop @ " "$(cat "$T/$impl/mini-prompt")"
  has "$impl mini-ai: system prompt moves perf history" "regression-perf/mini-ai/<case>.jsonl" "$sysprompt"
  has "$impl mini-ai: system prompt forbids suite edits" "The suite files. Every case in them runs on lem" "$sysprompt"
  eq  "$impl mini-ai: the guard is told the target" "mini-ai" "$(cat "$T/$impl/mini-prompt.target")"
  eq  "$impl mini-ai: the session carries DW_URL for ui-check, though the caller set none" "http://mini-ai:8765/mcp" "$(cat "$T/$impl/mini-prompt.url")"
  has "$impl mini-ai: and the path of its mcp config (ui-check's token)" "/logs/.mcp." "$(cat "$T/$impl/mini-prompt.mcp")"
  has "$impl mini-ai: skip and differ counts are logged" "case(s) skipped" "$(cat "$T/$impl/mini.out")"
  eq  "$impl mini-ai: no suite commit, only its own results" "regression-results/mini-ai/S-F001.jsonl regression-results/mini-ai/S-F002.jsonl" \
      "$(git -C "$T/h" diff --name-only "$before_head" HEAD | tr '\n' ' ' | sed 's/ $//')"
  has "$impl mini-ai: header tags the level for the curator" "level=smoke.mini-ai," "$(grep 'regression run (' "$T/h/logs/loop.mini-ai.log" | tail -1)"
  has "$impl mini-ai: sessions are labelled for retro" "[regression-mini-ai:smoke] usage:" "$(cat "$T/$impl/mini.out")"
  has "$impl mini-ai: plugin is its own worktree's" "--plugin-dir
$T/plugin-mini/plugins/dw" "$(cat "$T/$impl/mini-prompt.args")"
  ok  "$impl mini-ai: its own log" test -s "$T/h/logs/regression.mini-ai.log"
  eq  "$impl mini-ai: the lem lock is left as it was" "$$ run-loop" "$(cat "$T/h/logs/.driver.lock/owner")"
  git -C "$T/h" checkout -q -- regression-suite-tiny.md
  cp "$T/h/logs/loop.mini-ai.log" "$T/$impl/mini.loop.log"; cp "$T/$impl/mini-prompt.args" "$T/$impl/mini.args"
  cp "$T/h/logs/.prompt.regression.mini-ai.whole.md" "$T/$impl/mini.prompt.whole.md"

  # --- mini-ai: memory-heavy cases are never handed out
  : > "$FAKE_CLAUDE_LOG"
  reg "$impl" mem.out PLUGIN_TREE="$T/plugin-mini" DW_TARGET=mini-ai CASES_PER_SESSION=1 -- smoke regression-suite-tinymem.md
  eq  "$impl mini-ai: held-back case runs no session (one chunk + sweep)" 2 "$(calls)"
  has "$impl mini-ai: the held-back case is logged as skipped" "REGRESSION-SKIP: S-F079 memory" "$(cat "$T/$impl/mem.out")"
  has "$impl mini-ai: and counted" "1 case(s) skipped" "$(cat "$T/$impl/mem.out")"
  eq  "$impl mini-ai: only S-F001 is handed out" "" "$(grep 'session .*: .*S-F079' "$T/h/logs/loop.mini-ai.log" || true)"
  rm -rf "$T/h/logs/.driver.lock"

  # --- mini-ai: preflight
  printf '#!/usr/bin/env bash\nexit 7\n' > "$T/bin/curl"
  : > "$FAKE_CLAUDE_LOG"
  reg "$impl" down.out PLUGIN_TREE="$T/plugin-mini" DW_TARGET=mini-ai CASES_PER_SESSION=0 -- smoke regression-suite-tiny.md
  eq  "$impl mini-ai: no server answering stops it" 1 $?
  has "$impl mini-ai: and says so, and how to start it" "no dw server answering at http://mini-ai:8765/mcp (DW_TARGET=mini-ai): scripts/testbed.sh mini-ai start" "$(cat "$T/$impl/down.out")"
  eq  "$impl mini-ai: before any session" 0 "$(calls)"
  mini_health lem
  reg "$impl" wrong.out PLUGIN_TREE="$T/plugin-mini" DW_TARGET=mini-ai CASES_PER_SESSION=0 -- smoke regression-suite-tiny.md
  eq  "$impl mini-ai: another host answering stops it" 1 $?
  has "  and says which" "is lem, not mini-ai" "$(cat "$T/$impl/wrong.out")"

  # --- a suite whose case ids can't be read (not UTF-8) stops the run, saying so
  printf '# unreadable\n## Fixtures\nnone\n### S-F001 \xe2\x80 first\nsteps\n' > "$T/h/unreadable-suite.md"
  : > "$FAKE_CLAUDE_LOG"; : > "$T/h/logs/loop.log"
  reg "$impl" bad.out PLUGIN_TREE="$T/plugin" CASES_PER_SESSION=1 -- smoke unreadable-suite.md
  eq  "$impl: unreadable case ids stop the run" 1 $?
  has "  saying so" "[regression:smoke] could not read case ids from $T/h/unreadable-suite.md" "$(cat "$T/h/logs/loop.log")"
  eq  "  before any session" 0 "$(calls)"
  cp "$T/h/logs/loop.log" "$T/$impl/bad.loop.log"
  rm -f "$T/h/unreadable-suite.md"

  # --- bad knobs fail before anything runs
  reg "$impl" level.out -- nosuch
  eq  "$impl: an unknown level is refused" 1 $?
  has "  naming the levels, sets and all" "unknown level 'nosuch' (expected: smoke, complete, model-specific, security, preflight, all)" "$(cat "$T/$impl/level.out")"
  # --- a set ([suite.sets] preflight: smoke, security) runs each member from its own file
  reg "$impl" setover.out -- preflight regression-suite-tiny.md
  eq  "$impl: a set with a suite-file override is refused" 1 $?
  has "  saying why" "ambiguous with level 'preflight'" "$(cat "$T/$impl/setover.out")"
  : > "$FAKE_CLAUDE_LOG"; : > "$T/h/logs/loop.log"
  reg "$impl" set.out PLUGIN_TREE="$T/plugin" CASES_PER_SESSION=0 REGRESSION_CASES="S-F001 SE-F001" -- preflight
  eq  "$impl: preflight runs" 0 $?
  eq  "  smoke from its suite file, then security from its own" \
      "level=smoke, suite=regression-suite-smoke.md level=security, suite=regression-suite-security.md" \
      "$(grep -o 'level=[a-z-]*, suite=[^,]*' "$T/h/logs/loop.log" | sed 's#suite=.*/#suite=#' | tr '\n' ' ' | sed 's/ $//')"
  rm -rf "$T/h/logs/.driver.lock"
  reg "$impl" target.out DW_TARGET=local -- smoke
  eq  "$impl: an unknown target is refused" 1 $?
  # the Python driver also knows minid (regression only; not in target_row)
  has "  naming the targets" "DW_TARGET must be one of: lem mini-ai" "$(cat "$T/$impl/target.out")"
  has "  and what was asked" "(got 'local')" "$(cat "$T/$impl/target.out")"
  reg "$impl" model.out PLUGIN_TREE="$T/plugin" REGRESSION_MODEL=qwen3:32b -- smoke regression-suite-tiny.md
  eq  "$impl: a non-Claude model under anthropic is refused" 1 $?
  has "  saying why" "is not an Anthropic model name" "$(cat "$T/$impl/model.out")"
  reg "$impl" chunk.out PLUGIN_TREE="$T/plugin" CASES_PER_SESSION=x -- smoke regression-suite-tiny.md
  eq  "$impl: a bad CASES_PER_SESSION is refused" 1 $?
  : > "$FAKE_CLAUDE_LOG"
  reg "$impl" token.out PLUGIN_TREE="$T/plugin" DW_TOKEN= -- smoke regression-suite-tiny.md
  eq  "$impl: no token in the environment is refused" 1 $?
  has "  naming the variable to set" "set DW_TOKEN_LEM (or DW_TOKEN) in the environment" "$(cat "$T/$impl/token.out")"
  eq  "  before any session" 0 "$(calls)"
  mini_health
  reg "$impl" ptok.out PLUGIN_TREE="$T/plugin-mini" DW_TARGET=mini-ai CASES_PER_SESSION=0 DW_TOKEN_MINI_AI=minitok DW_TOKEN=lemtok \
      FAKE_CLAUDE_DO='printf "%s\n" "$@" > "$FAKE_PROMPT.args"; "'"$T"'/cap-mcp.sh" "$FAKE_PROMPT.mcp" "$@"' FAKE_PROMPT="$T/$impl/ptok" -- smoke regression-suite-tiny.md
  has "$impl: a server's own token wins over DW_TOKEN" "Bearer minitok" "$(sent_mcp "$T/$impl/ptok.args")"
  printf '# secrets\nDW_TOKEN_MINI_AI="filetok"\nPROVIDER=ollama\n' > "$T/secrets.env"
  reg "$impl" ftok.out PLUGIN_TREE="$T/plugin-mini" DW_TARGET=mini-ai CASES_PER_SESSION=0 DW_TOKEN='' HARNEST_ENV_FILE="$T/secrets.env" \
      FAKE_CLAUDE_DO='printf "%s\n" "$@" > "$FAKE_PROMPT.args"; "'"$T"'/cap-mcp.sh" "$FAKE_PROMPT.mcp" "$@"' FAKE_PROMPT="$T/$impl/ftok" -- smoke regression-suite-tiny.md
  eq  "$impl: the token can come from the secrets file alone" 0 $?
  has "  and is the one sent" "Bearer filetok" "$(sent_mcp "$T/$impl/ftok.args")"
  has "  a knob in it is ignored, saying so" "'PROVIDER' ignored: only DW_TOKEN and DW_TOKEN_* are read from it" "$(cat "$T/$impl/ftok.out")"
  reg "$impl" etok.out PLUGIN_TREE="$T/plugin-mini" DW_TARGET=mini-ai CASES_PER_SESSION=0 DW_TOKEN_MINI_AI=envtok HARNEST_ENV_FILE="$T/secrets.env" \
      FAKE_CLAUDE_DO='printf "%s\n" "$@" > "$FAKE_PROMPT.args"; "'"$T"'/cap-mcp.sh" "$FAKE_PROMPT.mcp" "$@"' FAKE_PROMPT="$T/$impl/etok" -- smoke regression-suite-tiny.md
  has "$impl: the environment wins over the file" "Bearer envtok" "$(sent_mcp "$T/$impl/etok.args")"

  # --- the lock: a run waits on the mini-ai loop's lock, not lem's
  mini_health
  mkdir "$T/h/logs/.driver.lock.mini-ai"; echo "$$ run-loop" > "$T/h/logs/.driver.lock.mini-ai/owner"
  if [ "$impl" = bash ]; then cmd=(./run-regression.sh); else cmd=(python3 -m harness.drivers.regression); fi
  (cd "$T/h" && exec env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r TICKET_OWNER=dkackman SOURCE_DIR="$T/src" \
     PLUGIN_TREE="$T/plugin-mini" DW_TARGET=mini-ai CASES_PER_SESSION=0 DW_TOKEN=tok "${cmd[@]}" smoke regression-suite-tiny.md) > "$T/$impl/wait.out" 2>&1 &
  regpid=$!
  for _ in 1 2 3 4 5 6 7 8 9 10; do grep -q waiting "$T/$impl/wait.out" 2>/dev/null && break; sleep 1; done
  kill "$regpid" 2>/dev/null; wait "$regpid" 2>/dev/null
  has "$impl: waits on the mini-ai loop" "waiting for '$$ run-loop'" "$(cat "$T/$impl/wait.out")"
  eq  "$impl: stopped while waiting, it leaves the holder's lock alone" "$$ run-loop" "$(cat "$T/h/logs/.driver.lock.mini-ai/owner")"
  rm -rf "$T/h/logs/.driver.lock.mini-ai"
  rm -f "$T/bin/curl"
done

# --- the same output, line for line
for f in refused.loop.log lem.out lem.loop.log lem.calls lem.prompt.chunk.md lem.results mini.out mini.loop.log mini.args mini.prompt.whole.md \
         mem.out bad.loop.log down.out wrong.out level.out model.out chunk.out token.out ptok.args ftok.args etok.args \
         sel.out sel.loop.log selall.loop.log selbad.out; do
  d="$(diff <(norm "$T/bash/$f") <(norm "$T/py/$f") | head -10)"
  eq "parity: $f" "" "$d"
done

# --- the Python driver holds lem's own regression_skip_cases back too (the bash one does not)
cat > "$T/h/regression-suite-tinyheld.md" <<'EOM'
# tiny suite with a case the profile holds back on lem
## Fixtures
none
### S-F001 — first
steps
### C-F1665 — dw setup on the host
steps
EOM
held() { : > "$FAKE_CLAUDE_LOG"; : > "$T/h/logs/loop.log"; reg py held.out PLUGIN_TREE="$T/plugin" CASES_PER_SESSION=1 "$@" -- smoke regression-suite-tinyheld.md; }
held
eq  "py lem held: exits cleanly" 0 $?
eq  "py lem held: one chunk and a sweep" 2 "$(calls)"
has "py lem held: the chunk is the other case" "smoke session 1 of 1: S-F001 ---" "$(cat "$T/h/logs/loop.log")"
has "py lem held: logged as skipped, and why" "REGRESSION-SKIP: C-F1665 held back (regression_skip_cases: not run on this server)" "$(cat "$T/py/held.out")"
has "py lem held: and counted" "1 case(s) skipped" "$(cat "$T/py/held.out")"
held TARGET_SKIP_CASES=
eq  "py lem held: an empty TARGET_SKIP_CASES hands it out" 3 "$(calls)"
fails "  with nothing skipped" grep -q "REGRESSION-SKIP" "$T/py/held.out"
held TARGET_SKIP_CASES=S-F001
has "py lem held: a set TARGET_SKIP_CASES is named as the reason" "REGRESSION-SKIP: S-F001 held back (TARGET_SKIP_CASES:" "$(cat "$T/py/held.out")"
held TARGET_SKIP_CASES="S-F001 S-F001"
eq  "py lem held: an ID listed twice still leaves the other case to run" 2 "$(calls)"
has "  and is counted once" "1 case(s) skipped" "$(cat "$T/py/held.out")"
# every case named is held: no session, whatever an older run left in the last-session file
held REGRESSION_CASES=C-F1665
eq  "py lem all held: no sweep either" 0 "$(calls)"
echo "REGRESSION-ABORT: an older run's" > "$T/h/logs/.last-session.regression"
held REGRESSION_CASES=C-F1665
eq  "py lem all held: an older run's abort is not read as this one's" 0 $?
eq  "  nor a session started" 0 "$(calls)"
has "py lem all held: says so" "every case to run is held back on this server, skipping" "$(cat "$T/py/held.out")"
rm -f "$T/h/regression-suite-tinyheld.md" "$T/h/logs/.last-session.regression"

# --- R18: as harnest-tester a level's sessions edit a suite tree, which the driver lands. The
# fake sudo runs what follows agent-exec as this user (test-fleet.sh has the same one).
if id harnest-tester >/dev/null 2>&1 && id -Gn | tr ' ' '\n' | grep -qx harnest-consumer; then
  mkdir -p "$T/bin3" "$T/py"
  cat > "$T/bin3/sudo" <<'EOS'
#!/usr/bin/env bash
if [ "$4" = /bin/kill ]; then shift 3; exec "$@"; fi
echo "$3" >> "$FAKE_CLAUDE_LOG.users"
while [ $# -gt 0 ]; do case "$1" in */agent-exec) shift; break ;; esac; shift; done
exec "$@"
EOS
  # sudo keeps only harness names, so what a session does here is a file, not FAKE_CLAUDE_DO
  cat > "$T/bin3/claude" <<EOS
#!/usr/bin/env bash
export FAKE_CLAUDE_LOG="$FAKE_CLAUDE_LOG" FAKE_CLAUDE_DO="\$(cat "$T/do.sh")"
exec "$T/bin/claude" "\$@"
EOS
  sed -i.bak "s#\$FAKE_CLAUDE_LOG#$FAKE_CLAUDE_LOG#" "$T/bin3/sudo"
  chmod +x "$T/bin3/sudo" "$T/bin3/claude"
  rtree="$(cd "$T" && pwd -P)/.harnest-worktrees/h/regression-lem"
  as_tester() { local out="$1"; shift; reg py "$out" PATH="$T/bin3:$PATH" AGENT_USERS=consumer AGENT_ROOT="$T" CASES_PER_SESSION=1 "$@"; }
  git -C "$T/h" checkout -q -- . ; rm -rf "$T/h/logs"/.driver.lock*
  cat > "$T/do.sh" <<EOS
echo "\$PWD \$HARNEST_SESSION_TREE" >> "$T/tree.cwd"
printf '%s\n' "\$2" | grep -o 'suite file is [^;]*' >> "$T/tree.prompt"
echo "a line by a session" >> regression-suite-tiny.md
git -C "$T/h" status --porcelain -- 'regression-suite-*' >> "$T/tree.dirty"
EOS
  : > "$FAKE_CLAUDE_LOG"; : > "$T/tree.cwd"; : > "$T/tree.dirty"; : > "$T/tree.prompt"; rm -f "$FAKE_CLAUDE_LOG.users"
  as_tester tree.out -- smoke regression-suite-tiny.md
  eq  "tree: exits cleanly" 0 $?
  eq  "  every session ran as harnest-tester" "3 harnest-tester" "$(sort "$FAKE_CLAUDE_LOG.users" | uniq -c | sed 's/^ *//')"
  eq  "  in the level's suite tree" "$rtree $rtree" "$(sort -u "$T/tree.cwd")"
  eq  "  its prompt names the suite file there" "suite file is $rtree/regression-suite-tiny.md" "$(sort -u "$T/tree.prompt")"
  eq  "  the checkout's suites are never edited" "" "$(cat "$T/tree.dirty")"
  eq  "  what they wrote is on main" 3 "$(git -C "$T/h" show main:regression-suite-tiny.md | grep -c 'a line by a session')"
  has "  in the run's commit" "regression: update smoke suite from " "$(git -C "$T/h" log -1 --format=%s main -- regression-suite-tiny.md)"
  has "  the results in the driver's" "regression: record smoke results from " "$(git -C "$T/h" log -1 --format=%s main)"
  eq  "  nothing is left uncommitted" "" "$(git -C "$T/h" status --porcelain)"
  fails "  and the tree is gone" test -e "$rtree"

  # at `all`: the plugin comes from Don's bare mirror, and the agent's clone is never read
  git clone -q --bare "$T/origin.git" "$T/mirror.git"; git -C "$T/mirror.git" config remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*'
  mkdir -p "$T/mirror" && mv "$T/mirror.git" "$T/mirror/dw-agent.git"; rm -rf "$T/plugins"
  as_tester all.out AGENT_USERS=all SOURCE_DIR= -- smoke regression-suite-tiny.md
  eq  "tree at all: exits cleanly" 0 $?
  eq  "  what its sessions wrote is on main too" 6 "$(git -C "$T/h" show main:regression-suite-tiny.md | grep -c 'a line by a session')"
  ok  "  the plugin was exported from the mirror" test -f "$T/plugins/lem/plugins/dw/README"
  as_tester allsrc.out AGENT_USERS=all -- smoke regression-suite-tiny.md
  eq  "  a SOURCE_DIR is refused there" 1 $?
  has "  saying why" "SOURCE_DIR is set, which AGENT_USERS=all does not support" "$(cat "$T/py/allsrc.out")"

  # stopped mid-session
  echo 'echo "a line before the stop" >> regression-suite-tiny.md; echo $$ > '"$T/hang.pid"'; sleep 60.6' > "$T/do.sh"
  (cd "$T/h" && exec env PATH="$T/bin3:$PATH" FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r TICKET_OWNER=dkackman SOURCE_DIR="$T/src" \
     AGENT_USERS=consumer AGENT_ROOT="$T" CASES_PER_SESSION=1 DW_TOKEN=tok python3 -m harness.drivers.regression smoke regression-suite-tiny.md) > "$T/stop18.out" 2>&1 &
  regpid=$!
  for _ in $(seq 60); do [ -s "$T/hang.pid" ] && break; sleep 0.5; done
  kill "$regpid"; wait "$regpid" 2>/dev/null
  fails "tree: a stopped driver's session is gone" kill -0 "$(cat "$T/hang.pid")"
  has "  and what it wrote is on main" "a line before the stop" "$(git -C "$T/h" show main:regression-suite-tiny.md)"
  has "  said to be a stopped run's" ", stopped early" "$(git -C "$T/h" log -1 --format=%s main -- regression-suite-tiny.md)"
  fails "  and the tree is gone" test -e "$rtree"

  # refused before any session: a suite main does not have, and a checkout that is not on main
  : > "$FAKE_CLAUDE_LOG"
  cp "$T/h/regression-suite-tiny.md" "$T/elsewhere.md"
  as_tester other.out -- smoke "$T/elsewhere.md"
  eq  "tree: a suite file that is not on main is refused" 1 $?
  has "  saying why" "is not a file on main" "$(cat "$T/py/other.out")"
  git -C "$T/h" checkout -q -b other
  as_tester branch.out -- smoke regression-suite-tiny.md
  eq  "tree: a checkout that is not on main is refused" 1 $?
  has "  saying why" "is on other, not main" "$(cat "$T/py/branch.out")"
  eq  "  neither ran a session" 0 "$(calls)"
  eq  "  nor left a tree" 1 "$(git -C "$T/h" worktree list | wc -l | tr -d ' ')"
  git -C "$T/h" checkout -q main
else
  echo "  (skipped: R18 regression suite tree, no harnest-tester account here)"
fi

# --- a session the driver stops is stopped with it
mkdir -p "$T/h/logs"
cat > "$T/bin/claude" <<EOS
#!/usr/bin/env bash
echo \$\$ > "$T/claude.pid"
sleep 60
EOS
chmod +x "$T/bin/claude"
(cd "$T/h" && exec env FAKE_GH_BOARD="$T/board.json" TICKET_REPO=o/r TICKET_OWNER=dkackman SOURCE_DIR="$T/src" \
   PLUGIN_TREE="$T/plugin" CASES_PER_SESSION=0 DW_TOKEN=tok python3 -m harness.drivers.regression smoke regression-suite-tiny.md) > "$T/stop.out" 2>&1 &
regpid=$!
for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s "$T/claude.pid" ] && break; sleep 1; done
kill "$regpid"; wait "$regpid" 2>/dev/null
sleep 1
fails "py: a stopped driver's session doesn't outlive it" kill -0 "$(cat "$T/claude.pid")"
fails "  and its lock is released" test -d "$T/h/logs/.driver.lock"

finish

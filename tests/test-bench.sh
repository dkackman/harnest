#!/usr/bin/env bash
# The weekly implementer bench (roadmap R21, trigger 2): scripts/bench-if-stale.sh
# runs ./run-bench.sh only when harness.bench_status says the implementer's
# bench is not current, pinned to HEAD and the loop's model, under a weekly/
# label with a run cap, one run at a time. And run-bench.sh's run cap,
# BENCH_RUN_MAX_USD, checked between cases. Offline: run-bench.sh and the
# verdict helper are stubs in a throwaway checkout for the wrapper, and claude
# is a stub for the cap (no case exists, so no session starts).
. "$(dirname "$0")/lib.sh"

# --- the wrapper, in a stub checkout
R="$T/r"
mkdir -p "$R/scripts" "$R/harness" "$R/logs"
cp "$HARNEST/scripts/bench-if-stale.sh" "$R/scripts/"
: > "$R/harness/__init__.py"
cat > "$R/harness/bench_status.py" <<'EOF'
import pathlib
print((pathlib.Path(__file__).resolve().parents[1] / "verdict.json").read_text())
EOF
printf '#!/usr/bin/env bash\necho "PROMPT_REV=$BENCH_PROMPT_REV MODEL=$IMPLEMENTER_MODEL LABEL=$BENCH_LABEL MAX=$BENCH_RUN_MAX_USD JOBS=$BENCH_JOBS ARGS=$*" >> "%s"\n' "$T/ran" > "$R/run-bench.sh"
chmod +x "$R/run-bench.sh"
git -C "$R" init -q && git -C "$R" add -A && git -C "$R" -c user.name=t -c user.email=t@t commit -qm seed
sha="$(git -C "$R" rev-parse HEAD)" short="$(git -C "$R" rev-parse --short HEAD)"

verdict() { # verdict <implementer state> <model now>
  printf '[{"role":"implementer","state":"%s","model_now":"%s","last":{"label":"post-hardening@0c948b6"}},{"role":"tester","state":"none","model_now":"claude-opus-5-5"}]\n' "$1" "$2" > "$R/verdict.json"
}
weekly() { (cd / && "$R/scripts/bench-if-stale.sh") 2>&1; }

verdict current claude-sonnet-5-5
out="$(weekly)"
eq  "weekly: a current bench exits cleanly" 0 $?
has "weekly: says it skipped, and why" "skipped, implementer bench current" "$out"
eq  "  and runs no bench" "" "$(cat "$T/ran" 2>/dev/null)"

verdict stale claude-sonnet-5-5
out="$(weekly)"
eq  "weekly: a stale bench exits cleanly" 0 $?
has "weekly: says it runs, and why" "implementer bench stale" "$out"
ran="$(cat "$T/ran")"
has "weekly: pins the prompt to HEAD" "PROMPT_REV=$sha " "$ran"
has "weekly: on the model the loop runs now" "MODEL=claude-sonnet-5-5 " "$ran"
has "weekly: under a weekly label" "LABEL=weekly/claude-sonnet-5-5@$short " "$ran"
has "weekly: with the run cap's default" "MAX=40 " "$ran"
has "weekly: one case at a time, so the cap is checked" "JOBS=1 " "$ran"
eq  "weekly: leaves no lock behind" "" "$(ls -A "$R/logs")"

: > "$T/ran"
verdict stale claude-fable-5-2
BENCH_RUN_MAX_USD=25 weekly >/dev/null
has "weekly: a model change benches the new model" "MODEL=claude-fable-5-2 LABEL=weekly/claude-fable-5-2@$short " "$(cat "$T/ran")"
has "weekly: BENCH_RUN_MAX_USD overrides the cap" "MAX=25 " "$(cat "$T/ran")"

for st in none unknown; do
  : > "$T/ran"; verdict "$st" claude-sonnet-5-5; weekly >/dev/null
  has "weekly: state $st is not current, so it runs" "LABEL=weekly/" "$(cat "$T/ran")"
done

: > "$T/ran"; verdict stale claude-sonnet-5-5
echo $$ > "$R/logs/.bench-weekly.pid"
out="$(weekly)"
has "weekly: a run already going is not started twice" "already running" "$out"
eq  "  and runs no bench" "" "$(cat "$T/ran")"
dead="$(sh -c 'echo $$')"; echo "$dead" > "$R/logs/.bench-weekly.pid"
weekly >/dev/null
has "weekly: a dead run's lock does not block the next" "LABEL=weekly/" "$(cat "$T/ran")"

: > "$T/ran"; rm -f "$R/verdict.json"
out="$(weekly)"
eq  "weekly: no verdict is a failure" 1 "$(weekly >/dev/null; echo $?)"
has "weekly: says it has no verdict" "no verdict" "$out"
eq  "  and runs no bench" "" "$(cat "$T/ran")"

# --- weekly tester intake: propose --bad --good runs first, once, never gated or fatal
mkdir -p "$R/bench"
cat > "$R/bench/tester_snapshot.py" <<'EOF2'
import os, sys
open(os.environ["PROPOSE_LOG"], "a").write("ARGS=" + " ".join(sys.argv[1:]) + " SRC=" + os.environ.get("SOURCE_DIR", "") + "\n")
print("stub proposed")
sys.exit(int(os.environ.get("PROPOSE_RC", "0")))
EOF2
: > "$T/ran"; : > "$T/propose"
verdict current claude-sonnet-5-5
out="$(PROPOSE_LOG="$T/propose" weekly)"
eq  "intake: runs once, even when the implementer bench is current" "1" "$(grep -c 'ARGS=propose --bad --good' "$T/propose")"
has "intake: its output is prefixed with say" "bench: stub proposed" "$out"
verdict stale claude-sonnet-5-5
out="$(PROPOSE_LOG="$T/propose" PROPOSE_RC=3 weekly)"
eq  "intake: a failing propose does not fail the script" 0 "$(PROPOSE_LOG="$T/propose" PROPOSE_RC=3 weekly >/dev/null; echo $?)"
has "intake: and says it failed" "intake failed" "$out"
has "intake: and the implementer branch still runs" "LABEL=weekly/" "$(cat "$T/ran")"
has "intake: SOURCE_DIR is passed through" "SRC=/x/src" "$(SOURCE_DIR=/x/src PROPOSE_LOG="$T/propose" weekly >/dev/null; cat "$T/propose")"
rm -rf "$R/bench"

# --- run-bench.sh's run cap: checked before each case, against this label's rows
B="$T/b"
mkdir -p "$B/agents/implementer" "$B/agent-settings" "$B/bench/results"
cp "$HARNEST/run-bench.sh" "$HARNEST/providers.sh" "$B/"; cp -R "$HARNEST/harness" "$B/harness"
cp "$HARNEST/agents/implementer/core.md" "$HARNEST/agents/implementer/fix.md" "$B/agents/implementer/"
cp "$HARNEST/agent-settings/implementer.json" "$B/agent-settings/"
cp "$HARNEST/bench/replay-note.md" "$B/bench/"
git -C "$B" init -q && git -C "$B" add -A && git -C "$B" -c user.name=t -c user.email=t@t commit -qm seed
printf '#!/usr/bin/env bash\necho "claude $*" >> "%s"\n' "$T/claude" > "$T/bin/claude"; chmod +x "$T/bin/claude"
seed() { printf '{"label":"L","issue":9,"at":"2026-12-13T00:00:00Z","cost":%s}\n{"label":"other","issue":9,"at":"2026-12-13T00:00:00Z","cost":100}\n' "$1" > "$B/bench/results/results.jsonl"; }
bench() { (cd "$B" && env BENCH_LABEL=L BENCH_WORK="$T/bw" SOURCE_DIR="$T/nosrc" "$@" ./run-bench.sh 1 2) 2>&1; }

seed 10
out="$(bench BENCH_RUN_MAX_USD=40)"
has "cap: under it, every case starts" "[bench:#2] no case at" "$out"
seed 50
out="$(bench BENCH_RUN_MAX_USD=40)"
has "cap: over it, the run stops and says so" "stopping: \$50 spent under L, at or over BENCH_RUN_MAX_USD=40" "$out"
case "$out" in *"no case at"*) _report 1 "  and starts no case" ;; *) _report 0 "  and starts no case" ;; esac
out="$(bench BENCH_RUN_MAX_USD=0)"
has "cap: 0 is none" "[bench:#1] no case at" "$out"
out="$(bench BENCH_RUN_MAX_USD=40 BENCH_JOBS=2)"
has "cap: refused with jobs > 1, where it can't be checked" "BENCH_RUN_MAX_USD needs BENCH_JOBS=1" "$out"
eq  "cap: no session was started by any of it" "" "$(grep -c -- '-p' "$T/claude" 2>/dev/null | grep -v '^0$' || true)"

# --- a whole case, as don and at AGENT_USERS=all, where everything that touches the case's clone
# runs as harnest-agent (a stand-in sudo that runs it as this user, marked)
if id harnest-agent >/dev/null 2>&1 && id -Gn | tr ' ' '\n' | grep -qx harnest-code; then
  H="$T/h"; mkdir -p "$H" "$T/bin4"
  (cd "$HARNEST" && tar cf - --exclude ./logs --exclude ./.git --exclude ./.env --exclude ./bench/cases .) | (cd "$H" && tar xf -)
  : > "$H/bench/results/results.jsonl"
  git -C "$H" init -q && git -C "$H" add -A && git -C "$H" -c user.name=t -c user.email=t@t commit -qm seed
  # the dw clone: one module, one test, a fix; its venv's pytest reads the module
  D="$T/root/clones/dw-agent"; mkdir -p "$D/dw" "$D/tests" "$D/venv/bin"; git init -q "$D"
  echo venv > "$D/.gitignore"; echo broken > "$D/dw/m.py"; echo "expects: broken" > "$D/tests/test_m.py"
  dg() { git -C "$D" -c user.name=t -c user.email=t@t "$@"; }
  dg add -A; dg commit -qm before; prefix="$(dg rev-parse HEAD)"
  echo fixed > "$D/dw/m.py"; echo "expects: fixed" > "$D/tests/test_m.py"; dg commit -qam fix
  cat > "$D/venv/bin/python" <<'EOF'
#!/usr/bin/env bash
case "$*" in *--version*) [ ! -e pytest.py ]; exit ;; esac
[ ! -e pytest.py ] || exit 1
grep -q "expects: $(cat dw/m.py)" tests/test_m.py || echo "FAILED tests/test_m.py::test_m - no"
echo "ERROR tests/test_mac.py - always"
printf 'a byte that is no UTF-8: \351\n'
[ ! -e "$PYTEST_DIES" ] || grep -q broken dw/m.py || { case "$(cat "$PYTEST_DIES")" in internal) echo "no tests ran in 0.00s" ;; interrupt) echo "1 error in 0.01s"; exit 2 ;; esac; exit 3; }
echo "1 error in 0.01s"
exit 1
EOF
  chmod +x "$D/venv/bin/python"
  C="$H/bench/cases/7"; mkdir -p "$C"
  echo '{"prefix":"'"$prefix"'","kind":"bug","note":"n","fix_files":["dw/m.py","tests/test_m.py"],"test_files":["tests/test_m.py"]}' > "$C/meta.json"
  echo "m is broken" > "$C/issue.md"; echo "verified" > "$C/verify.md"
  dg diff "$prefix" HEAD > "$C/fix.patch"; dg diff "$prefix" HEAD -- tests > "$C/tests.patch"
  # what runs through sudo carries SUDOED; a git or venv python in an agent's clone without it is don's
  cat > "$T/bin4/sudo" <<EOF
#!/usr/bin/env bash
echo "\$3" >> "$T/sudo.users"
while [ \$# -gt 0 ]; do case "\$1" in */agent-exec) shift; break ;; esac; shift; done
SUDOED=1 exec "\$@"
EOF
  cat > "$T/bin4/git" <<EOF
#!/usr/bin/env bash
case "\$PWD \$*" in *"$T/root/clones"*) [ -n "\${SUDOED:-}" ] || echo "\$PWD \$*" >> "$T/dons.git" ;; esac
exec /usr/bin/git "\$@"
EOF
  cat > "$T/bin4/claude" <<EOF
#!/usr/bin/env bash
case "\$*" in
*"replay session"*)
  echo "\${SUDOED:-don} \$PWD \$PYTHONPATH" >> "$T/impl"
  while [ \$# -gt 0 ]; do case "\$1" in --settings|--append-system-prompt-file) [ -s "\$2" ] && echo "\$1 \$2" >> "$T/impl.files" ;; esac; shift; done
  [ -e "$T/wrong" ] && echo worse > dw/m.py || echo fixed > dw/m.py; [ ! -e "$T/shadow" ] || touch pytest.py; echo "expects: fixed" > tests/test_m.py; echo "handed off" > HANDOFF.md
  echo '{"type":"system","subtype":"init","model":"m"}'
  echo '{"type":"result","subtype":"success","is_error":false,"num_turns":3,"total_cost_usd":0.5,"result":"done","usage":{}}' ;;
*)
  printf '%s' "\$*" > "$T/judge"; pwd > "$T/judge.cwd"
  echo '{"result":"{\\"verdict\\": \\"pass\\", \\"reason\\": \\"ok\\"}"}' ;;
esac
EOF
  chmod +x "$T/bin4/"*
  replay() { (cd "$H" && env PYTEST_DIES="$T/dies" PATH="$T/bin4:$PATH" BENCH_LABEL="$1" BENCH_WORK="$T/work" SOURCE_DIR="$D" AGENT_ROOT="$T/root" AGENT_USERS="$2" ./run-bench.sh 7) > "$T/replay.$1" 2>&1; }
  row() { jq -c --arg l "$1" 'select(.label == $l) | [.verdict, .new_failures, .hidden, .file_recall, .commits, .cost]' "$H/bench/results/results.jsonl"; }
  want='["pass",0,"pass",1.00,0,0.5]' TP="$(cd "$T" && pwd -P)"
  rm -f "$T/sudo.users"
  replay zero 0
  eq  "replay as don: scored" "$want" "$(row zero)"
  eq  "  nothing through sudo" "" "$(cat "$T/sudo.users" 2>/dev/null)"
  has "  the session in the case's clone" "don $T/work/zero/7/repo $T/work/zero/7/repo" "$(cat "$T/impl")"
  rm -f "$T/impl" "$T/impl.files" "$T/dons.git"
  replay all all
  eq  "replay at all: scored the same" "$want" "$(row all)"
  eq  "  its session as the agent, in a clone beside the agent's" "1 $TP/root/clones/bench/all/7/repo $T/root/clones/bench/all/7/repo" "$(cat "$T/impl")"
  eq  "  with its prompt and settings handed over" 2 "$(grep -c " $T/root/handoff/harnest-agent/" "$T/impl.files")"
  eq  "  which are gone afterwards" "" "$(ls -A "$T/root/handoff/harnest-agent")"
  eq  "  no git of don's runs in an agent's clone" "" "$(cat "$T/dons.git" 2>/dev/null)"
  has "  the judge read the hand-off and the diff" "handed off" "$(cat "$T/judge")"
  has "  " "+fixed" "$(cat "$T/judge")"
  eq  "  as harnest-tester, from a directory it can enter" "harnest-tester $TP/root" "$(tail -1 "$T/sudo.users") $(cat "$T/judge.cwd")"
  eq  "  pre-fix failures are kept apart from don's" 2 "$(ls "$H/logs/bench" | grep -c "^baseline.*$prefix")"
  replay all all
  eq  "  a second run under the label replaces its session" 2 "$(row all | grep -cxF "$want")"
  # a wrong fix's failure is counted, past a byte that is not UTF-8
  touch "$T/wrong"; replay wrong all; rm "$T/wrong"
  eq  "replay at all: a test the fix breaks is counted" '["pass",1,"fail"]' "$(row wrong | jq -c '.[0:3]')"
  # a suite the fix stops from finishing is no clean score, closing line or not
  for how in silent internal interrupt; do
    echo "$how" > "$T/dies"; replay "$how" all; rm "$T/dies"
    eq  "replay at all: a suite that no longer finishes ($how) is not clean" '["pass",null,"crash"]' "$(row "$how" | jq -c '.[0:3]')"
  done
  has "  and the judge is told" "the test suite no longer finishes" "$(cat "$T/judge")"
  touch "$T/shadow"; replay shadow all; rm "$T/shadow"
  eq  "  nor is one whose own pytest.py stops it, which is no broken venv" '["pass",null,"crash"]' "$(row shadow | jq -c '.[0:3]')"
  # a venv that is gone is not the candidate's crash
  mv "$D/venv" "$D/venv.off"; BENCH_RESCORE=1 replay wrong all; mv "$D/venv.off" "$D/venv"
  has "  a venv that cannot start pytest is not scored" "cannot run pytest" "$(cat "$T/replay.wrong")"
  eq  "  and adds no row" 1 "$(row wrong | grep -c .)"
  # a run that stops before its session leaves nothing of the last one to rescore
  mv "$H/logs/bench" "$H/logs/bench.off"; mkdir "$H/logs/bench"
  mv "$D/venv" "$D/venv.off"; replay wrong all; mv "$D/venv.off" "$D/venv"
  rm -rf "$H/logs/bench"; mv "$H/logs/bench.off" "$H/logs/bench"
  has "  a run with no baseline says so" "no baseline" "$(cat "$T/replay.wrong")"
  eq  "  and leaves nothing of the session before it" "" "$(cd "$T/work/wrong/7" && ls agent.* HANDOFF.md session.* 2>/dev/null)"
  # clones: another label's go after a week unused, this label's own never, glob characters or not
  replay 'm[1m]' all
  touch -t 202601010000 "$T/root/clones/bench/all" "$T/root/clones/bench/m[1m]"
  replay 'm[1m]' all
  eq  "  another label's old clones are cleared, recent ones and its own stay" "internal interrupt m[1m] shadow silent wrong" "$(ls "$T/root/clones/bench" | xargs)"
  patch="$(cksum < "$T/work/all/7/agent.patch")"; rows="$(row all | grep -c .)"
  BENCH_RESCORE=1 replay all all
  has "  a rescore without its clone says so" "its clone is gone" "$(cat "$T/replay.all")"
  eq  "  and leaves the saved patch alone" "$patch" "$(cksum < "$T/work/all/7/agent.patch")"
  BENCH_RESCORE=judge replay all all
  eq  "  while a rejudge works from what is saved" "$((rows + 1)) $want" "$(row all | grep -c .) $(row all | tail -1)"
  has "  the hand-off included" "handed off" "$(cat "$T/judge")"
else
  echo "  (skipped: a replay as harnest-agent, no such account here)"
fi

finish

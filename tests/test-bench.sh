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
cp "$HARNEST/run-bench.sh" "$HARNEST/providers.sh" "$B/"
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

finish

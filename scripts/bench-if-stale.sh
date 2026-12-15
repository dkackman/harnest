#!/usr/bin/env bash
# The weekly implementer bench (HARNESS-ROADMAP.md R21, "Triggers", trigger 2):
# run ./run-bench.sh only when harness.bench_status (harnest#434) says the
# implementer's bench no longer measures the prompt and model that run now.
# A current week starts no session and costs $0.
#
#   scripts/bench-if-stale.sh       # what the launchd job runs (install-schedules.sh)
#
# A run is pinned: the prompt at HEAD (BENCH_PROMPT_REV, so an uncommitted edit
# is never what gets measured), the model the loop runs now (role_model, the
# verdict's model_now), labelled weekly/<model>@<commit>, one case at a time
# under BENCH_RUN_MAX_USD (default 40 here; a full run measured about $20).
# Each run also files the weekly tester-case intake proposals (harnest#438).
# Its rows make the next verdict current. One run at a time: a pid file in
# logs/, ignored once its process is gone. Offline and lockless like
# run-bench.sh itself, so it does not need the loop running.
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO" || exit 1
mkdir -p logs
PID_FILE="logs/.bench-weekly.pid"
say() { echo "$(date '+%F %T') bench: $*"; }

if [ -s "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  say "skipped, already running (pid $(cat "$PID_FILE"))"
  exit 0
fi
echo $$ > "$PID_FILE"
trap 'rm -f "$PID_FILE"' EXIT

# Weekly tester-case intake (harnest#438): file proposal issues for Don to
# approve. Not gated on the implementer's staleness and never fatal: a failing
# propose is logged and the implementer branch goes on. SOURCE_DIR (the dw
# clone) defaults inside tester_snapshot.py.
if out="$(python3 bench/tester_snapshot.py propose --bad --good 2>&1)"; then
  [ -z "$out" ] || while IFS= read -r line; do say "$line"; done <<<"$out"
else
  say "intake failed (exit $?); continuing"
  [ -z "$out" ] || while IFS= read -r line; do say "$line"; done <<<"$out"
fi

verdict="$(python3 -m harness.bench_status --json 2>/dev/null)" \
  && impl="$(printf '%s' "$verdict" | jq -ce '.[] | select(.role == "implementer")' 2>/dev/null)" \
  || { say "no verdict from python3 -m harness.bench_status --json; not running"; exit 1; }
state="$(jq -r .state <<<"$impl")"
model="$(jq -r .model_now <<<"$impl")"
last="$(jq -r '.last.label // "none"' <<<"$impl")"

if [ "$state" = current ]; then
  say "skipped, implementer bench current ($last)"
  exit 0
fi

sha="$(git rev-parse HEAD)" short="$(git rev-parse --short HEAD)"
label="weekly/$model@$short"
say "implementer bench $state (closest row: $last); running $label"
BENCH_PROMPT_REV="$sha" IMPLEMENTER_MODEL="$model" BENCH_LABEL="$label" \
  BENCH_RUN_MAX_USD="${BENCH_RUN_MAX_USD:-40}" BENCH_JOBS=1 ./run-bench.sh
rc=$?
say "run-bench.sh exited $rc"
exit "$rc"

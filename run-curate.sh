#!/usr/bin/env bash
# Suite curation (HARNESS-ROADMAP.md R5): one session per regression level
# that reads the suite file, its regression-perf/ history and what its
# recent runs cost, and files a single issue of proposed moves, merges, contradictions, stale references and
# retirements, on the harness repo (the suites live there), labeled
# suite + status:needs-approval. It never edits a suite. A curator review
# session in run-loop.sh rules on each item: it applies the objectively
# checkable ones and escalates the judgment calls to Don (agents/curator/). Case history — the failures and fixes a case cites — stays
# on the ticket repo, which the curator searches but never files on.
#
#   ./run-curate.sh                 # every level that is due
#   ./run-curate.sh smoke           # one level
#   CURATE_FORCE=1 ./run-curate.sh smoke    # even if curated recently
#   CURATE_EVERY_DAYS=7             # how often a level is due (default 7)
#
# A level is skipped while an open "curation: <level> suite" issue on the
# harness repo is still waiting for Don: a second would only repeat the first. Run it from
# cron or the loop skill; it never loops itself. No driver lock: it makes no
# MCP calls and never touches lem.
#
# Budgets per level are proposals, not measurements; they are what the
# curator measures the recent runs against. Smoke ran ~40 min / $17-18 on
# sonnet per run as of 2026-09-22, which is not "fast and fundamental".

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TICKET_REPO="${TICKET_REPO:-dkackman/diffusers-workflow}"   # searched for case history
HARNESS_REPO="${HARNESS_REPO:-dkackman/harnest}"            # where proposals are filed
AGENTS="$REPO/agents"
LOGS="$REPO/logs"
PROVIDER="${PROVIDER:-anthropic}"
# Judgment work over a 50-240 KB file: overlap and contradiction are what a
# weak model misses, and a session runs weekly at most.
CURATE_MODEL="${CURATE_MODEL:-claude-opus-5-6}"
CURATE_PROVIDER="${CURATE_PROVIDER:-$PROVIDER}"
CURATE_BUDGET_USD="${CURATE_BUDGET_USD:-6}"
CURATE_EVERY_DAYS="${CURATE_EVERY_DAYS:-7}"
CURATE_FORCE="${CURATE_FORCE:-0}"
CURATE_RUNS="${CURATE_RUNS:-3}"     # recent runs per level in the chunk table
AUTOCOMPACT_TOKENS="${AUTOCOMPACT_TOKENS:-120000}"
FALLBACK_MODEL="${FALLBACK_MODEL:-}"
# level budgets: minutes and USD for one full run of that level on the
# regression agent's default model
BUDGET_smoke="${CURATE_BUDGET_SMOKE:-65 16}"
BUDGET_complete="${CURATE_BUDGET_COMPLETE:-60 20}"
BUDGET_model_specific="${CURATE_BUDGET_MODEL_SPECIFIC:-60 12}"
BUDGET_security="${CURATE_BUDGET_SECURITY:-70 22}"

command -v claude >/dev/null || { echo "claude CLI not on PATH" >&2; exit 1; }
command -v gh >/dev/null     || { echo "gh CLI not on PATH" >&2; exit 1; }
command -v jq >/dev/null     || { echo "jq not on PATH" >&2; exit 1; }
gh auth status >/dev/null 2>&1 || { echo "gh CLI not authenticated" >&2; exit 1; }
mkdir -p "$LOGS"

. "$REPO/providers.sh"
recorded_agent_users || exit 1   # R18: from launchd, run as the loop's sessions do
CURATE_EFFORT="${CURATE_EFFORT:-$EFFORT}"

resolve_model_env "$CURATE_PROVIDER" "$CURATE_MODEL" || exit 1
session_flags "$CURATE_PROVIDER" "$CURATE_MODEL" "$CURATE_EFFORT" "$CURATE_BUDGET_USD" || exit 1
LAST_SESSION="$LOGS/.last-session.curate"
driver_traps   # no lock here: TERM still stops the claude session (providers.sh)

CURATE_FLAGS=(
  --strict-mcp-config
  "${ISOLATION_FLAGS[@]}"
  --tools "$CURATOR_AUDIT_TOOLS"
  "${CURATOR_AUDIT_PERMISSION_FLAGS[@]}"
)

ts() { date '+%H:%M:%S'; }

# chunk_table <level> <runs>
# From loop.log: for the last <runs> runs of <level>, one row per session —
# run, session, cost, wall seconds, turns, and the case IDs it ran. Cost is
# only known per session, so it stays per chunk. A fleet run whose levels=
# include <level> is a run of its own (harnest#407: its lane sessions were
# booked to the level's last chunked run); its sessions list no cases here,
# since loop.log does not name them. A fleet lane on another server logs to
# loop.<server>.log as [regression-<server>:...]: its sessions are booked to the
# run whose fleet id= loop.log carries (harnest#407: the table read only the
# primary server's lanes). A session turned away before any work
# (one turn, $0, no tokens: an expired login or a spend limit) is no chunk:
# each run's total line counts them, as cases handed out but never run.
chunk_table() {
  local other=() f
  for f in "$LOGS"/loop.*.log; do [ -f "$f" ] && other+=("$f"); done
  awk -v L="$1" -v P="$LOGS/loop.log" '
    function isl(s,   a, n, i) {   # does a fleet header name level L?
      sub(/.*levels=/, "", s); sub(/, [0-9]+ cases.*/, "", s)
      n = split(s, a, ","); for (i = 1; i <= n; i++) if (a[i] == L) return 1
      return 0
    }
    function fid(s) { if (!index(s, " id=")) return ""; sub(/.* id=/, "", s); sub(/[ )].*/, "", s); return s }
    FNR == 1 { prim = (FILENAME == P); run = "" }
    # Another server: only its fleet lanes count, booked to loop.log run of the same id.
    !prim && index($0, "regression run (") { run = ""; next }
    !prim && index($0, "regression fleet run (") { run = (isl($0) && (fid($0) in byid)) ? byid[fid($0)] : ""; next }
    !prim && run == "" { next }
    !prim && index($0, "[regression-") == 1 && index($0, ":" L ".") && index($0, "] usage:") {
      sub(/^\[regression-[^:]*:/, "[regression:")
    }
    prim && index($0, "regression run (") && index($0, "level=" L ",") { run = ++runs; fleet[run] = 0 }
    prim && index($0, "regression fleet run (") && isl($0) { run = ++runs; fleet[run] = 1; if (fid($0) != "") byid[fid($0)] = run }
    # "session 3: ..." (older logs) or "session 3 of 9: ...": keyed as the usage label is
    $0 ~ "^--- [0-9:]+ " L " session [0-9]+( of [0-9]+)?: " {
      s = $0; sub("^--- [0-9:]+ " L " session ", "", s)
      n = s; sub(":.*", "", n)
      ids = s; sub("^[0-9]+( of [0-9]+)?: ", "", ids); sub(" ---$", "", ids)
      chunk[run "," n] = ids
    }
    index($0, "[regression:" L ".") == 1 && index($0, "] usage:") {
      k = $0; sub("^\\[regression:" L "\\.", "", k); sub("\\].*", "", k)
      c = $0; sub(".* cost=\\$", "", c); sub(" .*", "", c)
      d = $0; sub(".* duration=", "", d); sub("s .*", "", d)
      t = $0; sub(".* turns=", "", t); sub(" .*", "", t)
      if (t == 1 && c + 0 == 0 && index($0, " in=0 ") && index($0, " out=0")) { print run "\t-\tAWAY"; next }
      cases = (k ~ /sweep$/ ? "(final sweep)" : fleet[run] ? "(fleet lane)" : chunk[run "," k])
      print run "\t" k "\t" c "\t" d "\t" t "\t" cases "\t" fleet[run]
    }' "$LOGS/loop.log" ${other[@]+"${other[@]}"} 2>/dev/null \
  | awk -F'\t' -v keep="$2" '{ rows[NR] = $0; r[NR] = $1; if ($1 > last) last = $1 } END {
      for (i = 1; i <= NR; i++) if (r[i] > last - keep) print rows[i] }' \
  | awk -F'\t' 'BEGIN { print "run\tsession\tcost_usd\twall_s\tturns\tcases" }
      { if (lo == "" || $1 < lo) lo = $1; if ($1 > hi) hi = $1; seen[$1] = 1 }
      $3 == "AWAY" { away[$1]++; next }
      { print $1 "\t" $2 "\t" $3 "\t" $4 "\t" $5 "\t" $6; tot[$1] += $3; wall[$1] += $4; isf[$1] = $7 }
      END { for (k = lo; k <= hi; k++) { if (!(k in seen)) continue
        printf "run %s%s total: $%.2f, %d min (sessions run back to back)", k, (isf[k] ? " (fleet)" : ""), tot[k], wall[k] / 60
        if (away[k]) printf "; %d session(s) turned away before any work (an expired login or a spend limit): their cases never ran, so this run is not the level'"'"'s full cost", away[k]
        printf "\n" } }'
}

run_level() {
  local level="$1" file="$REPO/regression-suite-$1.md" prefix budget
  case "$level" in
    smoke) prefix=S ;; complete) prefix=C ;; model-specific) prefix=M ;; security) prefix=SE ;;
    *) echo "unknown level '$level' (smoke|complete|model-specific|security)" >&2; return 1 ;;
  esac
  [ -r "$file" ] || { echo "[curate:$level] no suite file $file" >&2; return 0; }
  local bvar="BUDGET_${level//-/_}"; budget="${!bvar}"
  local stamp="$LOGS/.curated-$level"

  if [ "$CURATE_FORCE" != 1 ] && [ -f "$stamp" ] \
     && [ -n "$(find "$stamp" -mtime -"$CURATE_EVERY_DAYS" 2>/dev/null)" ]; then
    echo "[curate:$level] curated within $CURATE_EVERY_DAYS days, skipping" | tee -a "$LOGS/loop.log"; return 0
  fi
  local waiting
  # A failed lookup skips the level: read as "none open", it would file a
  # second proposal on top of one still waiting.
  if ! waiting="$(gh issue list --repo "$HARNESS_REPO" --state open --limit 500 --search "\"curation: $level suite\" in:title" \
               --json number,title --jq ".[] | select(.title | startswith(\"curation: $level suite\")) | .number" 2>/dev/null | head -n 1)"; then
    echo "[curate:$level] could not check $HARNESS_REPO for an open curation issue; skipping" | tee -a "$LOGS/loop.log"; return 0
  fi
  if [ -n "$waiting" ] && [ "$CURATE_FORCE" != 1 ]; then
    echo "[curate:$level] #$waiting is still open (in review or with Don), skipping" | tee -a "$LOGS/loop.log"; return 0
  fi

  local perf; perf="$(cd "$REPO" && ls regression-perf/"$prefix"-*.jsonl 2>/dev/null | tr '\n' ' ')"
  local prompt_file
  prompt_file="$(role_prompt curator audit "$LOGS/.prompt.curator.audit.md")" || return 0
  SESSION_ROLE=curator SESSION_HEADER="curate: $level" run_claude_session "curate:$level" curate "$REPO" "$prompt_file" \
"Your role instructions are in your system prompt: this is an AUDIT session. Curate ONLY the $level level this session, then stop.

File the proposal issue on: $HARNESS_REPO (labels: suite, status:needs-approval)
Search case history (failures, fixes, cited issues) on: $TICKET_REPO
Suite file: regression-suite-$level.md (case IDs $prefix-*)
Sibling suites: $(cd "$REPO" && ls regression-suite-*.md | grep -v "regression-suite-$level.md" | tr '\n' ' ')
regression-perf files for this level: ${perf:-none}
Level budget for one full run: $(set -- $budget; echo "$1 minutes and \$$2")

Recent runs of this level (from logs/loop.log, as of $(date '+%F %H:%M')):
$(chunk_table "$level" "$CURATE_RUNS")

Per-case evidence (scripts/rank-cases.py --candidates, from regression-results/: cases run at least ${MIN_RUNS:-4} times without a failure at a median of ${MIN_SECS:-300}s or more):
$(cd "$REPO" && python3 scripts/rank-cases.py --level "$level" --candidates 2>&1 || echo "(rank-cases.py failed)")

$(runtime_note curator "$CURATE_PROVIDER" "$CURATE_MODEL")" \
    "${SESSION_FLAGS[@]}" "${CURATE_FLAGS[@]}"
  if session_ok "$LAST_SESSION"; then touch "$stamp"; fi   # a died, cut-off or rejected audit is run again
}

# The labels the proposals carry; idempotent.
gh label create suite --repo "$HARNESS_REPO" --color 0e8a16 --description "Proposed change to a regression suite" --force >/dev/null 2>&1 || true
gh label create status:needs-approval --repo "$HARNESS_REPO" --color d93f0b --description "Waiting for a ruling: curator review, or Don with owner:don" --force >/dev/null 2>&1 || true

# main: in a function, and called with `exit` on the same line, so bash has
# parsed all of it before it runs, and editing this file mid-run can't make
# bash resume at a stale byte offset. An edit takes effect at the next start.
main() {
levels=("$@")
[ "${#levels[@]}" -gt 0 ] || levels=(smoke complete model-specific security)
for l in "${levels[@]}"; do run_level "$l"; done
}

main "$@"; exit

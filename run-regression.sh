#!/usr/bin/env bash
# Runs the regression agent once per requested level against the live dw MCP
# server. Standalone — not part of the implementer/tester alternation in
# the loop. Each level has its own suite file and workspace, so a run
# never mixes fixtures or timings across levels:
#   smoke           regression-suite-smoke.md           regression-smoke
#   complete        regression-suite-complete.md        regression-complete
#   model-specific  regression-suite-model-specific.md  regression-model-specific
#   security        regression-suite-security.md        regression-security
#
#   ./run-regression.sh                      # smoke only (the default)
#   ./run-regression.sh complete             # smoke, then complete
#   ./run-regression.sh model-specific       # model-specific only
#   ./run-regression.sh security             # security only (hostile-input probes, opt-in)
#   ./run-regression.sh all                  # smoke, complete, model-specific, security
#   ./run-regression.sh preflight            # smoke, then security (a set: [suite.sets] in the profile)
#   ./run-regression.sh smoke my-suite.md    # override the suite file for just that level
#   REGRESSION_MODEL=opus ./run-regression.sh     # defaults to claude-sonnet-5-6
#   REGRESSION_EFFORT=high ./run-regression.sh   # --effort; defaults medium
#   PROVIDER=ollama REGRESSION_MODEL=qwen2.5:32b ./run-regression.sh   # a non-Anthropic model
#   CASES_PER_SESSION=3 ./run-regression.sh  # split each level into 3-case sessions
#   REGRESSION_BUDGET_USD=0 ./run-regression.sh  # no per-session cap (default $6)
#
# Runs only at AGENT_USERS=0. With agent users on, use
# `python3 -m harness.drivers.regression` (same arguments) or the fleet. In the
# loop's checkout unset means the loop's own value, so there it refuses too
# unless the loop runs at 0 or you give 0.
#
# Waits for the loop if it is running (logs/.driver.lock), and stops the
# run when a session reports the MCP server unreachable (REGRESSION-ABORT).
#   DW_URL=... DW_TOKEN_LEM=... ./run-regression.sh   # endpoint and token (resolve_token)
#   tail -f logs/regression.log              # watch from another terminal
#
# Another server (harnest#15). DW_TARGET=mini-ai runs against the MPS test
# bed (target_row in providers.sh; scripts/testbed.sh starts and updates it):
#   DW_TARGET=mini-ai ./run-regression.sh smoke
#   tail -f logs/regression.mini-ai.log
# It takes its own lock (logs/.driver.lock.mini-ai), so it runs alongside
# the loop against lem; its session state and logs carry a .mini-ai suffix;
# it loads the plugin from its own worktree at origin/develop (what the test
# bed deploys); its perf readings go to regression-perf/mini-ai/; and what
# it files carries backend:mps or backend:shared (target_note in
# providers.sh).
#
# Model/provider resolution lives in providers.sh — see its header for the
# supported providers and the per-provider knobs (OLLAMA_*, GW_*).
#
# A suite-file override gets its own workspace derived from its filename
# (stripping a leading "regression-suite-" and trailing ".md"), never the
# level's canonical workspace — so a one-off custom suite can't delete
# fixtures the real smoke/complete/model-specific/security suite depends on.
#
# regression-suite-*.md (and regression-perf/, the per-case measurement log)
# is a second channel the tester writes to directly (see its role prompt's
# "Adding a case" step), not just this script.
# The loop commits the tester's edits under the tester's identity; as a
# fallback, before the first level runs, this script commits anything still
# dirty under a neutral "unknown origin" trailer, and after each level it
# commits that level's run under the regression model's own trailer.
#
# Run it by hand, from cron, or wrapped with the `loop` skill for a recurring
# cadence — it does not loop or sleep internally.
#
# Chunked runs. A suite file is 40-50 KB, and one session exercising all of
# its cases fills a small (64k) context window part-way through; Claude Code
# then auto-compacts, the summary drops the suite text, the agent re-reads
# the whole file to recover, and the window is full again three turns later
# ("autocompact is thrashing"). CASES_PER_SESSION=N sidesteps that in the
# driver rather than trusting the model to read sparingly: the level is run
# as a series of separate sessions, each given N consecutive case IDs to
# exercise with their text in its prompt (the Fixtures section and those
# cases' blocks: scripts/case-text.sh), followed by one last session that
# does the final sweep alone. When the provider declares a
# window under 120k tokens the default is 3; otherwise (including Anthropic,
# which declares no window here) it's 8 — a full suite's tool-call output
# alone can clear Claude Code's 120k autocompact threshold before the last
# case, so an unset CASES_PER_SESSION never means "one session per level."
# Set it to 0 explicitly to force that (e.g. to watch autocompact thrash).

set -euo pipefail

# R18: agent users need the Python drivers (harness.drivers.regression and
# fleet), which put their trees under AGENT_ROOT; this one runs only at 0.
# Unset in the loop's checkout is the loop's value (harness/agent_user.py
# recorded_mode), unless a driver started this one under its lock: that
# driver has already settled on 0, whatever an earlier loop recorded
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
users="${AGENT_USERS:-}"
if [ -z "$users" ] && [ -z "${HARNEST_HELD_LOCK:-}" ]; then
  users="$(PYTHONPATH="$REPO" python3 -m harness.agent_user recorded "$REPO")" || exit 1
fi
case "${users:-0}" in
  0) ;;
  *) echo "AGENT_USERS=$users needs the Python regression driver (python3 -m harness.drivers.regression); run-regression.sh runs only at AGENT_USERS=0" >&2; exit 1 ;;
esac

tsfx="$( [ "${DW_TARGET:-lem}" = lem ] || echo "-$DW_TARGET" )"   # per-target clones, as in the loop
SOURCE_DIR="${SOURCE_DIR:-$HOME/src/dkackman/dw-agent$tsfx}"          # the agents' clone (harness/drivers/loop.py)
PLUGIN_TREE="${PLUGIN_TREE:-$HOME/src/dkackman/dw-agent-plugin$tsfx}"  # origin/develop, shared with this target's loop
TICKET_REPO="${TICKET_REPO:-dkackman/diffusers-workflow}"
LOGS="$REPO/logs"
PROVIDER="${PROVIDER:-anthropic}"  # where that model lives: anthropic|ollama|gateway
# sonnet, not opus, since 2026-09-21: a smoke run on each, same day, same
# chunks - opus $32.64 / 699 turns, sonnet $17.85 / 799 turns, and sonnet's
# three new issues (#310-#312) were all real, one of them a wrong literal
# the opus run had committed to the suite an hour earlier. Regression is
# execution of a written case, so the "keep the judging roles strong" rule
# (CLAUDE.md "Running") costs more here than it buys; the tester stays on
# opus.
REGRESSION_MODEL="${REGRESSION_MODEL:-claude-sonnet-5-6}"
REGRESSION_PROVIDER="${REGRESSION_PROVIDER:-$PROVIDER}"
FALLBACK_MODEL="${FALLBACK_MODEL:-}"   # optional; passed as --fallback-model
CASES_PER_SESSION="${CASES_PER_SESSION:-}"  # cases per session; empty = pick from the context window (see header); 0 = one session per level
# Per-session --max-budget-usd (0 = none) and autocompact point, as in
# the loop. 116 chunk sessions to 2026-09-22: median $2.10, p90 $4.59,
# max $9.41 - the cap sits above a normal chunk and stops a runaway one.
# A capped chunk loses its remaining cases for this run, not the suite.
REGRESSION_BUDGET_USD="${REGRESSION_BUDGET_USD:-6}"
AUTOCOMPACT_TOKENS="${AUTOCOMPACT_TOKENS:-120000}"
DW_URL="${DW_URL:-}"           # empty: the target's own (resolve_target)
# On a target other than lem, cases the driver never hands the agent: each
# can take a 64 GB unified-memory machine down with the session running it
# (S-F079 SD 1.5 at 8192x8192, which OOMs a 24 GB card; C-F005's H3 arm;
# C-F007 and C-F023 near 61 GB of host RSS; C-F047 tens of GB). Not left to
# the agent's reading of target.md: one misjudged case is an outage.
TARGET_SKIP_CASES="${TARGET_SKIP_CASES:-S-F079 C-F005 C-F007 C-F023 C-F047}"
# Case IDs to run, each with its dependency group (harness.requirements
# select); empty runs every case.
REGRESSION_CASES="${REGRESSION_CASES:-}"

LEVEL="${1:-smoke}"
SUITE_OVERRIDE="${2:-}"

# Each entry is "level:override-or-empty". `complete` also runs `smoke`
# first (smoke is a prerequisite, per every suite file's own header); the
# override, if given, applies only to the level named on the command line,
# never to a prerequisite pulled in alongside it.
case "$LEVEL" in
  smoke)          RUN_SPECS=("smoke:$SUITE_OVERRIDE") ;;
  complete)       RUN_SPECS=("smoke:" "complete:$SUITE_OVERRIDE") ;;
  model-specific) RUN_SPECS=("model-specific:$SUITE_OVERRIDE") ;;
  security)       RUN_SPECS=("security:$SUITE_OVERRIDE") ;;
  all)
    [ -n "$SUITE_OVERRIDE" ] && { echo "a suite-file override is ambiguous with level 'all' — run one level at a time to override its file" >&2; exit 1; }
    RUN_SPECS=("smoke:" "complete:" "model-specific:" "security:")
    ;;
  *)
    # A set from the profile's [suite.sets] (preflight: smoke, security):
    # each member level runs from its own suite file, so a case added to a
    # member is in the set with no edit here.
    [ -n "$SUITE_OVERRIDE" ] && { echo "a suite-file override is ambiguous with level '$LEVEL' — run one level at a time to override its file" >&2; exit 1; }
    SET_LEVELS="$(PYTHONPATH="$REPO" python3 -m harness.profile expand "$LEVEL")" || exit 1
    RUN_SPECS=()
    for set_level in $SET_LEVELS; do RUN_SPECS+=("$set_level:"); done
    ;;
esac
# Named cases run in the level named alone: its prerequisite's file would
# match its own cases of the same ID prefix.
[ -n "$REGRESSION_CASES" ] && [ "$LEVEL" = complete ] && RUN_SPECS=("complete:$SUITE_OVERRIDE")

[ -d "$SOURCE_DIR" ] || { echo "SOURCE_DIR not found: $SOURCE_DIR" >&2; exit 1; }
command -v claude >/dev/null || { echo "claude CLI not on PATH" >&2; exit 1; }
command -v gh >/dev/null     || { echo "gh CLI not on PATH" >&2; exit 1; }
command -v jq >/dev/null     || { echo "jq not on PATH" >&2; exit 1; }
gh auth status >/dev/null 2>&1 || { echo "gh CLI not authenticated" >&2; exit 1; }
mkdir -p "$LOGS"

. "$REPO/providers.sh"

resolve_target || exit 1
resolve_token || exit 1
# lem's name for everything is the one it always had; another target's
# carries TARGET_SUFFIX, so a lem run and a local run never share a log,
# a last-session file or a prompt file.
LOGNAME_REGRESSION="regression$TARGET_SUFFIX"
# Log prefix: [regression:smoke.2 of 8] on lem, [regression-mini-ai:smoke.2 of 8] on mini-ai.
RPFX="regression${TARGET_SUFFIX:+-$DW_TARGET}"
SERVER="lem" TARGET_HEALTH=""
if [ "$DW_TARGET" != lem ]; then
  # A server answers at DW_URL, and it is the target's host, not lem
  # through a tunnel. Nothing below runs otherwise.
  target_preflight || exit 1
  SERVER="the $DW_TARGET server ($TARGET_HEALTH)"
  # model-specific loads H3 (~50 GB) and full-size LTX: on a 64 GB unified
  # memory machine that is an outage, not a result. It runs only when named.
  [ "$LEVEL" = all ] && RUN_SPECS=("smoke:" "complete:" "security:")
  # What the agent files must carry this label, and gh refuses one that
  # doesn't exist.
  gh label create "target:$DW_TARGET" --repo "$TICKET_REPO" --force --color 5319e7 \
    --description "Found against a non-lem server (DW_TARGET=$DW_TARGET); Don triages" >/dev/null 2>&1 || true
  mkdir -p "$REPO/regression-perf/$DW_TARGET"
fi
# Each case's outcome per session (scripts/record-results.sh), split by
# server as regression-perf/ is.
RESULTS_DIR="$REPO/regression-results${TARGET_SUFFIX:+/$DW_TARGET}"
# guard.py reads it: on another target, lem's suite and perf files are off
# limits and a new issue carries backend:mps or backend:shared, one owner
# and no target: label.
# DW_URL: the web UI runner (tools/ui-check) takes its origin from it, and
# resolve_target sets it here unexported.
SESSION_ENV=(HARNEST_TARGET="$DW_TARGET" HARNEST_ROLE=regression HARNEST_TICKET_REPO="$TICKET_REPO" DW_URL="$DW_URL")

# Never alongside the loop on the same target: an implementer deploy
# restarts the server mid-case, and both drivers keep per-session state
# under logs/.
acquire_driver_lock run-regression
LAST_SESSION="$LOGS/.last-session.$LOGNAME_REGRESSION"
# Every target deploys origin/develop, and each has its own worktree, so
# resetting it never swaps another target's tester's skills mid-cycle.
PLUGIN_DIR="$PLUGIN_TREE/plugins/dw"
refresh_plugin_tree "$SOURCE_DIR" "$PLUGIN_TREE" >/dev/null \
  || { echo "could not create/refresh the plugin worktree $PLUGIN_TREE from $SOURCE_DIR" >&2; exit 1; }
[ -d "$PLUGIN_DIR" ] || { echo "dw plugin source not found: $PLUGIN_DIR" >&2; exit 1; }

# --effort; medium unless set. Defaults to EFFORT (providers.sh).
REGRESSION_EFFORT="${REGRESSION_EFFORT:-$EFFORT}"

# Reject a bad model/provider (or fallback) before touching the ticket board
# or the workspace. session_flags keeps the flags in an array, so a name
# like opus[1m] is never glob-expanded on the claude command line.
resolve_model_env "$REGRESSION_PROVIDER" "$REGRESSION_MODEL" || exit 1
session_flags "$REGRESSION_PROVIDER" "$REGRESSION_MODEL" "$REGRESSION_EFFORT" "$REGRESSION_BUDGET_USD" || exit 1

# Chunk by default always, sized to the provider's declared window (see the
# header) — a small window (e.g. a 64k Ollama model) gets 3 cases per
# session, everything else (including Anthropic, which declares no window
# here) gets 8. An explicit CASES_PER_SESSION wins either way, so a 200k
# model can be forced whole (0) to watch autocompact thrash, or chunked
# tighter/looser than the default.
if [ -z "$CASES_PER_SESSION" ]; then
  if [ -n "$MODEL_CONTEXT_TOKENS" ] && [ "$MODEL_CONTEXT_TOKENS" -lt 120000 ]; then
    CASES_PER_SESSION=3
  else
    CASES_PER_SESSION=8
  fi
fi
case "$CASES_PER_SESSION" in
  ''|*[!0-9]*) echo "CASES_PER_SESSION must be a whole number, got '$CASES_PER_SESSION'" >&2; exit 1 ;;
esac


ts() { date '+%H:%M:%S'; }

default_suite_file() {
  case "$1" in
    smoke)          echo "regression-suite-smoke.md" ;;
    complete)       echo "regression-suite-complete.md" ;;
    model-specific) echo "regression-suite-model-specific.md" ;;
    security)       echo "regression-suite-security.md" ;;
  esac
}

# Derives a workspace name from a suite file's basename so an override file
# never shares a workspace (and thus a Fixtures list) with the canonical
# suite for that level.
workspace_for_suite_file() {
  local base; base="$(basename "$1" .md)"
  case "$base" in
    regression-suite-*) echo "regression-${base#regression-suite-}" ;;
    *)                  echo "regression-$base" ;;
  esac
}

# Same isolation as the tester in the loop: this repo has no MCP config of
# its own, so dw is handed explicitly and --strict-mcp-config keeps it the
# only server visible. --plugin-dir loads the dw plugin live from the source
# checkout so skill fixes are covered without a reinstall. The permission
# allowlist (providers.sh) is the same fence the tester runs behind.
MCP_CONFIG_PATH="$(mcp_config_file "$DW_URL" "$DW_TOKEN")" || { echo "[regression] cannot write the mcp config under $LOGS" >&2; exit 1; }
# ui-check reads the UI's bearer token from this file (the path, never the token).
SESSION_ENV+=(HARNEST_MCP_CONFIG="$MCP_CONFIG_PATH")
REGRESSION_FLAGS=(
  --mcp-config "$MCP_CONFIG_PATH"
  --strict-mcp-config
  --plugin-dir "$PLUGIN_DIR"
  "${ISOLATION_FLAGS[@]}"
  --tools "$CONSUMER_TOOLS"
  "${CONSUMER_PERMISSION_FLAGS[@]}"
)

# run_session <level> <suite_file> <workspace> <tag> <kind> <instructions> [case...]
# One `claude -p` invocation of the regression agent. <kind> (whole, chunk,
# sweep) picks its system prompt: role_prompt in providers.sh. <instructions> is the
# run-specific paragraph that follows the standard override preamble; <tag>
# is appended to the log prefix ("[regression:smoke.2 of 8]") so a chunked run's
# sessions are distinguishable in loop.log. <case>s are the ones it was
# handed: each gets a line in regression-results/ however it ended.
run_session() {
  local level="$1" suite_file="$2" workspace="$3" tag="$4" kind="$5" instructions="$6" prompt_file
  shift 6
  prompt_file="$(role_prompt regression "$kind" "$LOGS/.prompt.$LOGNAME_REGRESSION.$kind.md")" \
    || { echo "[$RPFX:$level$tag] no role prompt for '$kind'" | tee -a "$LOOP_LOG"; return 0; }
  # On another server, its rules (agents/regression/target.md) join the
  # system prompt, after the role's own, so they read as the last word.
  [ -z "$TARGET_SUFFIX" ] || { printf '\n'; target_note regression "$TARGET_HEALTH"; } >> "$prompt_file"
  # One fresh session, retried once if it dies, asleep through a rejected
  # rate limit (run_claude_session in providers.sh).
  SESSION_ROLE=regression run_claude_session "regression${TARGET_SUFFIX:+-$DW_TARGET}:$level$tag" "$LOGNAME_REGRESSION" "$REPO" "$prompt_file" \
    "Tickets are GitHub Issues on $TICKET_REPO; use the gh CLI to file/comment on them. Your role instructions for this kind of session are in your system prompt; follow them exactly, with these specifics: suite file is $suite_file; level is '$level'; workspace is $workspace; $SERVER is running ${head:-unknown} - name that commit in anything you file or comment.${TARGET_SUFFIX:+ The Target section at the end of your system prompt applies to this whole run.} $instructions Then stop.

$(runtime_note regression "$REGRESSION_PROVIDER" "$REGRESSION_MODEL")" \
    "${SESSION_FLAGS[@]}" "${REGRESSION_FLAGS[@]}"
  # What target.md tells an agent on another server to list rather than file
  # A leading bullet or backtick is tolerated: a model writes a list as one.
  # A case ID must follow, so "REGRESSION-SKIP: none" is not a skip.
  LEVEL_SKIPS=$((LEVEL_SKIPS + $(grep -cE '^[-*` ]*REGRESSION-SKIP:[[:space:]]*[A-Z]+-[A-Z][0-9]' "$LAST_SESSION" 2>/dev/null || true)))
  LEVEL_DIFFERS=$((LEVEL_DIFFERS + $(grep -cE '^[-*` ]*REGRESSION-DIFFERS:[[:space:]]*[A-Z]+-[A-Z][0-9]' "$LAST_SESSION" 2>/dev/null || true)))
  # Every case this session was handed or answered for: its outcome, one
  # line each (scripts/record-results.sh). A lost line is not worth the run.
  "$REPO/scripts/record-results.sh" "$RESULTS_DIR" "$DW_TARGET" "$level" "$RPFX:$level$tag" "${head:-unknown}" \
      "$(resolved_model "$LOGNAME_REGRESSION" "$REGRESSION_MODEL")" "$@" < "$LAST_SESSION" \
    || echo "[$RPFX:$level$tag] could not record its results in $RESULTS_DIR" | tee -a "$LOOP_LOG"
}

# session_aborted
# True when the session just run ended with the role prompt's abort line
# (REGRESSION-ABORT: ...), which it prints when the MCP server is
# unreachable. Without this the driver launched every remaining chunk into
# a down server, and each one could file its own "MCP unreachable" issue.
session_aborted() {
  grep -q '^REGRESSION-ABORT:' "$LAST_SESSION" 2>/dev/null
}

# session_refused
# Prints the provider's message when the account turned the session just
# run away: an expired login, a spend or credit limit (harnest#407; the same
# test as harness/outcome.py account_refused). Every later session would
# fail the same way, so the run stops instead of draining its chunks.
session_refused() {
  sed -nE 's/^result: api_error (.*(Failed to authenticate|spend limit|credit balance is too low|Invalid API key).*)$/\1/p' \
    "$LAST_SESSION" 2>/dev/null | head -n 1
}

# script_cases <suite_file>
# IDs of the cases whose prose block carries a `runner: script` line and that
# have a contract/cases/<ID>.json: those run through contract/run.py (R6), a
# plain MCP client with no LLM, before any agent session. The agent never
# executes them; it only files what the report says failed. The suite line is
# what makes a case script-run, so which cases graduate is a suite edit, and
# goes through the same approval as any other.
script_cases() {
  awk '/^### / { id = ""; if (match($0, /^### [A-Z]+-[A-Z][0-9]+ /)) id = substr($0, 5, RLENGTH - 5) }
       /^runner: script[[:space:]]*$/ && id != "" { print id; id = "" }' "$1" \
  | while read -r id; do [ -f "$REPO/contract/cases/$id.json" ] && echo "$id"; done
}

# suite_file_for <level> <override-or-empty>
suite_file_for() {
  if [ -n "$2" ]; then
    case "$2" in
      /*) echo "$2" ;;
      *)  echo "$REPO/$2" ;;
    esac
  else
    echo "$REPO/$(default_suite_file "$1")"
  fi
}

# Every REGRESSION_CASES ID is in one of this run's suite files.
check_cases() {
  local found="" spec id
  for spec in "${RUN_SPECS[@]}"; do
    # an unreadable file says so when its level runs
    found="$found $(PYTHONPATH="$REPO" python3 -m harness.suite case-ids "$(suite_file_for "${spec%%:*}" "${spec#*:}")" 2>/dev/null | tr '\n' ' ' || true)"
  done
  for id in $REGRESSION_CASES; do
    case "$found " in *" $id "*) ;; *) echo "REGRESSION_CASES: $id is in none of this run's suite files" >&2; exit 1 ;; esac
  done
}

run_level() {
  local level="$1" suite_arg="$2" suite_file workspace refused

  suite_file="$(suite_file_for "$level" "$suite_arg")"
  [ -f "$suite_file" ] || { echo "suite file not found: $suite_file" >&2; exit 1; }
  workspace="$(workspace_for_suite_file "$suite_file")"

  if ! grep -q '^### ' "$suite_file"; then
    echo "$(ts) $level${TARGET_SUFFIX}: $(basename "$suite_file") has no cases yet, skipping" | tee -a "$LOOP_LOG"
    return 0
  fi
  local chosen=""
  if [ -n "$REGRESSION_CASES" ]; then
    # shellcheck disable=SC2086  # one argument per ID
    chosen="$(PYTHONPATH="$REPO" python3 -m harness.suite case-ids "$suite_file" $REGRESSION_CASES)" \
      || { echo "[$RPFX:$level] could not read case ids from $suite_file" | tee -a "$LOOP_LOG"; exit 1; }
    if [ -z "$chosen" ]; then
      echo "$(ts) $level${TARGET_SUFFIX}: none of REGRESSION_CASES in $(basename "$suite_file"), skipping" | tee -a "$LOOP_LOG"
      return 0
    fi
  fi

  local -a script_ids=()
  local script_note="" id
  while read -r id; do
    [ -n "$id" ] || continue
    [ -z "$chosen" ] || printf '%s\n' "$chosen" | grep -qx "$id" || continue
    script_ids+=("$id")
  done < <(script_cases "$suite_file")
  if [ "${#script_ids[@]}" -gt 0 ]; then
    local report
    report="$(DW_TOKEN="$DW_TOKEN" python3 "$REPO/contract/run.py" --url "$DW_URL" "${script_ids[@]}" 2>&1 || true)"
    echo "[$RPFX:$level] script cases: $(printf '%s' "$report" | jq -r '"\(.passed // 0) passed, \(.failed // 0) failed, \(.errors // 0) errored\(if .error then " - " + .error else "" end)"' 2>/dev/null || echo "report unreadable")" | tee -a "$LOOP_LOG"
    script_note="

These cases ran as scripts before this session (contract/run.py, a plain MCP client; see 'runner: script' on each): ${script_ids[*]}. Do not execute them. Their report:
$report
For each case whose status is fail or error, report it ('Reporting a failure' in the role instructions) exactly as for a case you ran yourself, quoting its failures; a pass needs nothing. An error with 'server unreachable' is the MCP-unreachable case, not a per-case failure."
  fi

  # Which commit this level ran against, in its header line and in every
  # session's prompt, so a filing names it too
  local head
  head="$(deployed_head)"
  # Another target's header and session lines carry its tag (smoke.mini-ai),
  # so run-curate.sh's per-chunk cost table, which reads lem's runs out of
  # loop.log, neither counts them nor mixes their sessions into lem's.
  local tag="$level$TARGET_SUFFIX" held="" id file_ids
  LEVEL_SKIPS=0 LEVEL_DIFFERS=0
  # Case IDs in file order, from the `### <ID> — title` headings outside
  # code fences (harness.suite case_ids, which the Python driver calls too):
  # a heading in a case's fenced example is not a case. One that doesn't
  # match the ID shape (S-F001, SE-P001, ...) isn't one either. Read first,
  # and checked: an empty list from a file with headings would run nothing
  # and say nothing.
  if [ -n "$chosen" ]; then file_ids="$chosen"; else
    file_ids="$(PYTHONPATH="$REPO" python3 -m harness.suite case-ids "$suite_file")" || file_ids=""
  fi
  [ -n "$file_ids" ] \
    || { echo "[$RPFX:$level] could not read case ids from $suite_file" | tee -a "$LOOP_LOG"; exit 1; }
  if [ -n "$TARGET_SUFFIX" ]; then
    for id in $TARGET_SKIP_CASES; do
      printf '%s\n' "$file_ids" | grep -qx "$id" || continue
      held="$held $id"
      LEVEL_SKIPS=$((LEVEL_SKIPS + 1))
      echo "[$RPFX:$level] REGRESSION-SKIP: $id memory (TARGET_SKIP_CASES: not run on this server)" | tee -a "$LOOP_LOG"
    done
  fi
  local ids=()
  while read -r id; do
    case " ${script_ids[*]:-} " in *" $id "*) continue ;; esac   # run by contract/run.py above
    case "$held " in *" $id "*) continue ;; esac                 # TARGET_SKIP_CASES, above
    ids+=("$id")
  done <<<"$file_ids"
  if [ "$CASES_PER_SESSION" -eq 0 ]; then
    echo "=== $(ts) regression run ($MODEL_LABEL, level=$tag, suite=$suite_file, workspace=$workspace, target=$DW_TARGET, head=$head) ===" | tee -a "$LOOP_LOG"
    run_session "$level" "$suite_file" "$workspace" "" whole \
      "Exercise every case in the suite file against the $workspace workspace, file or comment on issues for failures and performance regressions, add any cases worth adding, then do the final sweep.${held:+ Never run these cases on this server, whatever the suite says; the driver already counted them as skipped:$held.}$script_note" \
      ${ids[@]+"${ids[@]}"}
  else
    local chunk=() seen=0 total=0 session=0 nchunks=0 text
    total=${#ids[@]}
    nchunks=$(( (total + CASES_PER_SESSION - 1) / CASES_PER_SESSION ))
    echo "=== $(ts) regression run ($MODEL_LABEL, level=$tag, suite=$suite_file, workspace=$workspace, target=$DW_TARGET, head=$head, $total cases in sessions of $CASES_PER_SESSION) ===" | tee -a "$LOOP_LOG"
    for id in ${ids[@]+"${ids[@]}"}; do
      chunk+=("$id"); seen=$((seen + 1))
      if [ "${#chunk[@]}" -eq "$CASES_PER_SESSION" ] || [ "$seen" -eq "$total" ]; then
        session=$((session + 1))
        echo "--- $(ts) $tag session $session of $nchunks: ${chunk[*]} ---" | tee -a "$LOOP_LOG"
        # The Fixtures section and these cases' blocks, handed over in the
        # prompt: reading them out of the suite cost each session turns.
        text="$("$REPO/scripts/case-text.sh" "$suite_file" "$level" "${chunk[@]}")"
        run_session "$level" "$suite_file" "$workspace" ".$session of $nchunks" chunk \
          "This is one chunk of a chunked run: this session exercises ONLY these cases, in this order: ${chunk[*]}. The Fixtures section and these cases' full text follow; do not read the suite file for them (read it only if a case points elsewhere in it). Skip the final sweep; a separate session does it after every case has run.

$text

(End of the suite text.)" "${chunk[@]}"
        chunk=()
        if session_aborted; then
          echo "[$RPFX:$level] session $session aborted (MCP unreachable); skipping the rest of this level and the sweep" | tee -a "$LOOP_LOG"
          break
        fi
        refused="$(session_refused)"
        if [ -n "$refused" ]; then
          echo "[$RPFX:$level] session $session: the account turned it away ($refused); skipping the rest of this level and the sweep" | tee -a "$LOOP_LOG"
          break
        fi
      fi
    done
    if ! session_aborted && [ -z "$(session_refused)" ]; then
      echo "--- $(ts) $tag session $((session + 1)): final sweep ---" | tee -a "$LOOP_LOG"
      text="$("$REPO/scripts/case-text.sh" "$suite_file" "$level")"   # no ids: the Fixtures section (and a level's opening)
      run_session "$level" "$suite_file" "$workspace" ".sweep" sweep \
        "This is the final sweep of a chunked run: every case was already exercised in earlier sessions. Do only the final sweep against the $workspace workspace. The suite file's Fixtures section follows; do not read the suite file for it, nor the cases.$script_note

$text

(End of the suite text.)"
    fi
  fi

  [ -z "$TARGET_SUFFIX" ] \
    || echo "[$RPFX:$level] $LEVEL_SKIPS case(s) skipped, $LEVEL_DIFFERS expectation(s) differ on this server (REGRESSION-SKIP / REGRESSION-DIFFERS lines above)" | tee -a "$LOOP_LOG"
  # The trailer names the id the model alias actually resolved to.
  co_author_for "$REGRESSION_PROVIDER" "$(resolved_model "$LOGNAME_REGRESSION" "$REGRESSION_MODEL")"
  commit_suite_changes "regression: update $level suite from $(ts) run ($MODEL_LABEL${TARGET_SUFFIX:+, target $DW_TARGET})"
  # An unreachable server fails every later level the same way.
  if session_aborted; then
    echo "[$RPFX] stopping: MCP unreachable" | tee -a "$LOOP_LOG"
    exit 1
  fi
  refused="$(session_refused)"
  if [ -n "$refused" ]; then
    echo "[$RPFX] stopping: the account turned a session away: $refused" | tee -a "$LOOP_LOG"
    exit 1
  fi
}

# main: in a function, and called with `exit` on the same line, so bash has
# parsed all of it before it runs, and editing this file mid-run can't make
# bash resume at a stale byte offset. An edit takes effect at the next start.
main() {
# Fallback only: the loop commits the tester's own suite edits under the
# tester's identity, so anything still dirty here is of unknown origin (a
# hand edit between runs, or a cycle that died before committing). It is
# committed so this run's commit stays attributable to this run — but under a
# neutral name, never the regression model, which didn't write it.
# On another server this commit would take lem's files, which a run here
# never writes, and the loop's tester may be mid-edit in them.
[ -n "$TARGET_SUFFIX" ] \
  || commit_suite_changes "regression: capture suite edits of unknown origin made outside a regression run" \
       "unknown (edited outside a regression run)" "noreply@localhost"

check_cases
for spec in "${RUN_SPECS[@]}"; do
  run_level "${spec%%:*}" "${spec#*:}"
done
}

main "$@"; exit

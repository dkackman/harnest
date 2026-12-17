#!/usr/bin/env bash
# Drives the implementer and tester Claude Code agents in strictly alternating
# cycles. Both agents communicate only through GitHub Issues on TICKET_REPO.
#
#   ./run-loop.sh                       # run forever
#   MAX_CYCLES=3 SLEEP_SECS=60 ./run-loop.sh
#   DRAIN=1 ./run-loop.sh               # exit once only deferred issues are left
#   IMPLEMENTER_MODEL=haiku TESTER_MODEL=opus ./run-loop.sh
#                                       # per-role models; defaults claude-sonnet-5-5 / claude-opus-5-5
#   TRIAGE_MODEL=sonnet ./run-loop.sh   # triage session's model; defaults to TESTER_MODEL
#   TESTER_EFFORT=high ./run-loop.sh    # per-role --effort; defaults medium (EFFORT)
#   PROVIDER=ollama IMPLEMENTER_MODEL=gemma4:31b-it-q4_K_M TESTER_MODEL=gemma4:31b-it-q4_K_M ./run-loop.sh
#                                       # a non-Anthropic model, served by Ollama
#   DW_URL=... DW_TOKEN_LEM=... ./run-loop.sh   # dw MCP endpoint and its token (resolve_token)
#   IMPLEMENTER_BUDGET_USD=8 TESTER_BUDGET_USD=5 TRIAGE_BUDGET_USD=3 ./run-loop.sh
#                                       # per-session --max-budget-usd caps (0 = none)
#   TESTER_TASK_EVERY=2 ./run-loop.sh   # standing task every Nth cycle (default 4)
#   ONLY_ISSUES=227 ./run-loop.sh       # this cycle works #227 (and nothing
#                                       # else), implementer and tester both
#   tail -f logs/loop.log               # watch from another terminal
#
# Model/provider resolution lives in providers.sh — see its header for the
# supported providers and the per-provider knobs (OLLAMA_*, GW_*).
#
# The implementer runs inside the diffusers-workflow source checkout; the tester
# runs inside this repo, which contains no code. That working-directory split is
# what keeps the tester a pure MCP consumer. Tickets are GitHub Issues on
# TICKET_REPO; GitHub holds their full history, including what predates it.
#
# Sessions are per issue, not per role. One cycle is:
#   implementer triage   one session, only when 2+ issues are waiting or one
#                        is stranded: reads them all, closes duplicates, parks
#                        what needs parking, and leaves a `triage:` comment on
#                        each — including which issues to batch into one fix.
#                        It also relabels each stranded issue (no queue picks
#                        it up) so one does, or parks it with Don
#   implementer #N       one fresh session per remaining issue (a batch is
#                        worked by the first issue's session; the driver skips
#                        an issue that was handed off meanwhile)
#   tester #N            one fresh session per status:fixed-pending-verify issue
#   tester #N (handoff)  one fresh session per owner:tester issue with no
#                        status label - a suite/harness-file edit the
#                        implementer asked for but can't make itself
#   tester #N (answer)   one fresh session per owner:tester issue with
#                        status:needs-info - a question the implementer
#                        bounced back
#   tester closures      one session, only on a cycle where a wontfix/duplicate
#                        closure the tester hasn't seen is waiting and no task
#                        session runs: responds to those closures (step 3)
#   lead #N (design)     lib/features-pass.sh, as a subprocess, when a feature or
#                        idea waits on a design or a decomposition (queues
#                        lead:design and lead:decompose; LEAD_DESIGN_IN_LOOP=0
#                        leaves them to run-features.sh by hand)
#   lead #N              one session per feature stage whose blockers are closed
#                        and whose parent's plan is approved with specs written
#                        (at most LEAD_STAGES_PER_CYCLE): builds, merges,
#                        deploys, hands to the tester (roadmap R11)
#   lead #N closeout     a declined feature's doc move, or a built feature's
#                        design record once every stage is closed
#   tester #N (spec)     one session per feature parent with status:needs-spec:
#                        acceptance cases from the approved plan, before code
#   curator harnest#N    one session per open suite-change request on this repo
#                        not yet sent to Don: rules on it, applies what it
#                        approves, escalates judgment calls (owner:don)
#   tester task          one session, every TESTER_TASK_EVERY cycles: responds
#                        to wontfix/duplicate closures, then advances
#                        the standing task one step
# Why: one 6-issue implementer session measured 269 turns at a 352k-token peak
# and 60M cached-input tokens — issue 6 paid to re-read issues 1-5 on every
# turn. A session's cost is context × turns, and per-issue sessions bound
# both. --max-budget-usd is the backstop for a session that runs away anyway;
# the role prompts tell each agent to leave a resumable trail (branch,
# progress comment) so a cut-off session is picked up, not lost.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# DW_TARGET=mini-ai runs this loop against the MPS test bed instead of lem
# (harnest#15; target_row and resolve_target in providers.sh). Each target
# has its own clones here, so two loops never switch branches or reset a
# tree under each other: the defaults below take a -<target> suffix.
tsfx="$( [ "${DW_TARGET:-lem}" = lem ] || echo "-$DW_TARGET" )"
# The agents' own clone, not Don's working checkout: the implementer switches
# branches, merges and runs tests here, and on 2026-09-22 Don's checkout was
# mid-feature (feat/run-versions) under it. It has its own venv (install.sh).
SOURCE_DIR="${SOURCE_DIR:-$HOME/src/dkackman/dw-agent$tsfx}"
# Detached worktree of SOURCE_DIR at origin/develop; the consumer roles load
# the dw plugin from here (refresh_plugin_tree in providers.sh).
PLUGIN_TREE="${PLUGIN_TREE:-$HOME/src/dkackman/dw-agent-plugin$tsfx}"
# The feature lead's read-only tree, handed to lib/features-pass.sh.
LEAD_TREE="${LEAD_TREE:-$HOME/src/dkackman/dw-agent-lead$tsfx}"
TICKET_REPO="${TICKET_REPO:-dkackman/diffusers-workflow}"
TICKET_OWNER="${TICKET_OWNER:-dkackman}"   # GitHub login whose issues the agents may act on unasked
HARNESS_REPO="${HARNESS_REPO:-dkackman/harnest}"   # this repo: where suite-change requests are filed
LOGS="$REPO/logs"
SLEEP_SECS="${SLEEP_SECS:-120}"
MAX_CYCLES="${MAX_CYCLES:-0}"   # 0 = run forever
# An idle cycle with nothing left but Don's decisions doubles the sleep, up
# to this, and wakes early when the board changes (drain_left, idle_wait).
SLEEP_MAX_SECS="${SLEEP_MAX_SECS:-1800}"
# 1: work the board until nothing is left but deferred issues (parked, or
# parked by dw's freeze), then exit. Waiting on Don doesn't end a drain; it
# backs off. The tester's standing task still runs on its cadence.
DRAIN="${DRAIN:-0}"
# A full regression run once a day, at the first cycle boundary at or after
# this hour (0-23, local time), so drift and regressions reach the loop days
# before a freeze and a release's gate confirms rather than discovers (R14,
# from the 0.5.0 cut). Empty = off. It runs under the loop's own lock, so a
# continuously running loop doesn't starve it the way a cron job would be.
# 0.5.0's security + complete gate cost $68 and 5.5 h.
REGRESSION_NIGHTLY_AT="${REGRESSION_NIGHTLY_AT:-}"
REGRESSION_NIGHTLY_LEVEL="${REGRESSION_NIGHTLY_LEVEL:-all}"   # run-regression.sh's arguments: a level, optionally a suite file
# Comma-separated issue numbers. Set, it narrows *every* role's queue to those
# issues, so one cycle works them and nothing else — the way to drive a single
# issue through both agents without spending a session on each of the others.
# An issue the filter excludes is skipped silently rather than parked, and a
# queue of one skips triage by construction. Unset is the normal full run.
ONLY_ISSUES="${ONLY_ISSUES:-}"
# Item mode (R17): 1 when lib/run-item.sh sources this file to run one pass
# for one issue as a child of the Python scheduler (harness/drivers/loop.py).
# That driver holds the lock and owns every deploy and suite landing, so an
# item takes no lock, never deploys, never commits a suite change (it leaves
# a land note instead, item_land_note) and never runs main.
HARNEST_ITEM="${HARNEST_ITEM:-}"
# Outside item mode this loop runs every session with its own DW_TARGET, so a
# session's claim and repro are this server's: lib/classify.jq keeps the
# server-free queues on the claim and backend rule here (server_free: false
# in the snapshot). Exported for the child drivers (features-pass.sh).
[ "$HARNEST_ITEM" = 1 ] || export HARNEST_SERVER_FREE=0
# The session's own harnest worktree for suite edits (harness/suite_tree.py)
# and the main sha it was made at, set by that driver for a tester or curator
# item only. Not exported: run_agent hands them to a tester or curator session
# alone (the guard's add-only baseline), never to a code session or a child
# driver. Outside item mode they are ignored.
if [ "$HARNEST_ITEM" = 1 ] && [ -n "${HARNEST_SESSION_TREE:-}" ]; then
  case "$HARNEST_SESSION_TREE" in /*) ;; *) echo "HARNEST_SESSION_TREE must be an absolute path, got '$HARNEST_SESSION_TREE'" >&2; exit 1 ;; esac
  [ -d "$HARNEST_SESSION_TREE" ] || { echo "HARNEST_SESSION_TREE is not a directory: $HARNEST_SESSION_TREE" >&2; exit 1; }
  [[ "${HARNEST_SESSION_BASE:-}" =~ ^[0-9a-f]{40}$ ]] \
    || { echo "HARNEST_SESSION_TREE is set but HARNEST_SESSION_BASE is not a 40-hex sha ('${HARNEST_SESSION_BASE:-}'): the guard would refuse every suite edit" >&2; exit 1; }
  export -n HARNEST_SESSION_TREE HARNEST_SESSION_BASE
else
  unset HARNEST_SESSION_TREE HARNEST_SESSION_BASE
fi
PROVIDER="${PROVIDER:-anthropic}"  # where the models live: anthropic|ollama|gateway
# One model knob per role, no shared default: which role may run a weak model
# is a design decision, not a config detail. The tester defaults to opus —
# its independence is the point of the setup and a weak tester rubber-stamps
# silently. The implementer defaults to Sonnet (claude-sonnet-5-5) — its mistakes show up in the
# tester's verification, and it is the role that burns the most tokens. Under
# a non-anthropic PROVIDER both must be named (a Claude alias can't be served
# there; resolve_model_env rejects it at startup).
IMPLEMENTER_MODEL="${IMPLEMENTER_MODEL:-claude-sonnet-5-5}"
TESTER_MODEL="${TESTER_MODEL:-claude-opus-5-5}"   # exact id, not the "opus" alias: an alias moves on the next release and a verification is only worth the model behind it (see resolved_model)
IMPLEMENTER_PROVIDER="${IMPLEMENTER_PROVIDER:-$PROVIDER}"
TESTER_PROVIDER="${TESTER_PROVIDER:-$PROVIDER}"
# Triage is the implementer's role but not its model by default: a wrong
# wontfix/duplicate/park call doesn't bounce back from the tester, it just
# disappears, and the session is short and capped, so the strong model is
# nearly free there. Follows the tester's model+provider unless set.
TRIAGE_MODEL="${TRIAGE_MODEL:-$TESTER_MODEL}"
TRIAGE_PROVIDER="${TRIAGE_PROVIDER:-$TESTER_PROVIDER}"
# Escalation on bounce. The number of times an issue has already been handed
# off as status:fixed-pending-verify is the number of fixes the tester sent
# back; once it reaches IMPLEMENTER_ESCALATE_AFTER, the next implementer
# session runs on the tester's model+provider, and at IMPLEMENTER_PARK_AFTER
# the driver parks the issue with Don instead of launching a session. Two,
# not one: a first bounce is usually a spec gap the bounce comment closes
# (#265's second round on sonnet was $0.71 against $4.65 for the first), a
# second is the same reviewer rejecting the same model twice. 0 disables.
IMPLEMENTER_ESCALATE_AFTER="${IMPLEMENTER_ESCALATE_AFTER:-2}"
IMPLEMENTER_PARK_AFTER="${IMPLEMENTER_PARK_AFTER:-4}"
# The feature lead (roadmap R11) builds stages here, under the lock, because
# a build deploys; its design and decompose sessions run in lib/features-pass.sh.
# Strong model by default, like triage and for the same reason: a wrong
# plan-level call doesn't bounce back, and the lead holds the plan. Its code
# workers are subagents on LEAD_WORKER_MODEL, whose mistakes meet pytest, the
# hand-off gate and the tester.
LEAD_MODEL="${LEAD_MODEL:-$TESTER_MODEL}"
LEAD_PROVIDER="${LEAD_PROVIDER:-$TESTER_PROVIDER}"
LEAD_WORKER_MODEL="${LEAD_WORKER_MODEL:-claude-sonnet-5-5}"
# One feature in build at a time (stages from two features interleaving on
# develop make a bounce hard to attribute); a feature's own stages are serial
# through their blocked-by links.
LEAD_STAGES_PER_CYCLE="${LEAD_STAGES_PER_CYCLE:-1}"
# Most issues one implementer pass claims (target:<this loop>). The rest wait
# unclaimed, so another loop can take them; 0 = no cap.
IMPLEMENTER_CLAIM_MAX="${IMPLEMENTER_CLAIM_MAX:-10}"
# The curator rules on suite-change requests (agents/curator/review.md). The
# strong model by default, for the triage reason: a wrong approval never
# bounces back, because a deleted case just stops catching things. The
# sessions are short.
CURATOR_MODEL="${CURATOR_MODEL:-$TESTER_MODEL}"
CURATOR_PROVIDER="${CURATOR_PROVIDER:-$TESTER_PROVIDER}"
CURATOR_REVIEW_BUDGET_USD="${CURATOR_REVIEW_BUDGET_USD:-3}"
# The docs reviewer verifies fixes that changed only files neither the server
# nor the plugin serves (queue reviewer:docs, the docs-review label), by
# reading the merged tree. It is a verification, so it follows the tester's
# model: a close it makes never comes back to anyone. Sessions are short.
REVIEWER_MODEL="${REVIEWER_MODEL:-$TESTER_MODEL}"
REVIEWER_PROVIDER="${REVIEWER_PROVIDER:-$TESTER_PROVIDER}"
REVIEWER_BUDGET_USD="${REVIEWER_BUDGET_USD:-2}"
# R19's escalation delegate: pinned by id, like the tester (the replay chose
# Opus 5.5; docs/superpowers/specs/2026-11-25-escalation-delegate-pilot.md).
DELEGATE_MODEL="${DELEGATE_MODEL:-claude-opus-5-5}"
DELEGATE_PROVIDER="${DELEGATE_PROVIDER:-$TESTER_PROVIDER}"
DELEGATE_BUDGET_USD="${DELEGATE_BUDGET_USD:-2}"
FALLBACK_MODEL="${FALLBACK_MODEL:-}"   # optional; passed as --fallback-model
# Per-session spend caps (--max-budget-usd; 0 = uncapped) and the context
# size at which a session auto-compacts instead of growing. Non-Anthropic
# providers report zero cost, so a cap never fires there.
IMPLEMENTER_BUDGET_USD="${IMPLEMENTER_BUDGET_USD:-8}"
# MPS jobs run 2-3x slower, and the tester waits on them (Don, 2026-09-26).
TESTER_BUDGET_USD="${TESTER_BUDGET_USD:-$( [ -z "$tsfx" ] && echo 5 || echo 8 )}"
TRIAGE_BUDGET_USD="${TRIAGE_BUDGET_USD:-3}"
# A stage is planned at $4-10 of work. The cap is above that, so a stage
# isn't cut off mid-integration; the build prompt says to re-plan a stage
# that turns out bigger than one session. The spec session writes every
# stage's cases in one go.
LEAD_STAGE_BUDGET_USD="${LEAD_STAGE_BUDGET_USD:-15}"
# 1: every cycle runs lib/features-pass.sh when a design or decompose waits, so
# Don's hand-back of a plan moves without anyone starting it. 0: by hand only.
LEAD_DESIGN_IN_LOOP="${LEAD_DESIGN_IN_LOOP:-1}"
DW_FROZEN=0   # set per cycle by dw_frozen (providers.sh)
LEAD_CLOSEOUT_BUDGET_USD="${LEAD_CLOSEOUT_BUDGET_USD:-3}"
TESTER_SPEC_BUDGET_USD="${TESTER_SPEC_BUDGET_USD:-8}"
AUTOCOMPACT_TOKENS="${AUTOCOMPACT_TOKENS:-120000}"
# The standing task is the most expensive session in a cycle ($1.5-3.7, 50-65
# turns, measured 2026-09-21) and it is discovery, not verification, so it is
# the knob to turn when cost matters. 2 -> 4 halves its amortised cost per
# cycle. Closure responses used to ride only in this session, so they would
# have waited up to four cycles; they now get their own cheap session on any
# cycle where one is pending (see tester_pass).
TESTER_TASK_EVERY="${TESTER_TASK_EVERY:-4}"   # standing task on every Nth cycle
# The dry-round rule: a standing-task session that files no issue and adds no
# suite case is a dry round. From this many dry rounds in a row the task runs
# at half its cadence, halving again per further dry round, down to one
# TESTER_TASK_DRY_MAX-th of it; the first round that finds something puts it
# back. 0 turns the rule off. The count is logs/task-dry (note_task_round).
TESTER_TASK_DRY_ROUNDS="${TESTER_TASK_DRY_ROUNDS:-2}"
TESTER_TASK_DRY_MAX="${TESTER_TASK_DRY_MAX:-4}"
# A cap on what every driver on this checkout spends in one local day
# (logs/spend.tsv, spend_record in providers.sh); 0 = uncapped. Once reached
# no session starts (run_agent) and the loop waits for midnight at the next
# cycle boundary (day_budget_hold); DRAIN=1 exits there instead.
DAY_BUDGET_USD="${DAY_BUDGET_USD:-0}"
DW_URL="${DW_URL:-}"            # resolve_target fills in the target's
# The server-free passes (feature design, docs and architecture review,
# curator review) run in one loop only. 1 or 0 forces it; unset, lem's loop
# always runs them and another target's runs them only while lem's loop
# isn't running. A review of an issue this loop has claimed runs here either
# way (reviewer_pass).
SHARED_PASSES="${SHARED_PASSES:-}"
PLUGIN_DIR="$PLUGIN_TREE/plugins/dw"

[ -d "$SOURCE_DIR" ] || { echo "SOURCE_DIR not found: $SOURCE_DIR (clone it: git clone -b develop https://github.com/$TICKET_REPO.git \"$SOURCE_DIR\" && (cd \"$SOURCE_DIR\" && bash ./install.sh))" >&2; exit 1; }
case "$TESTER_TASK_EVERY" in
  ''|0|*[!0-9]*) echo "TESTER_TASK_EVERY must be a whole number >= 1, got '$TESTER_TASK_EVERY'" >&2; exit 1 ;;
esac
case "$DAY_BUDGET_USD" in *[0-9]*) ;; *) echo "DAY_BUDGET_USD must be a number of dollars (0 = uncapped), got '$DAY_BUDGET_USD'" >&2; exit 1 ;; esac
case "$TESTER_TASK_DRY_ROUNDS/$TESTER_TASK_DRY_MAX" in 0[0-9]*|*/0[0-9]*) echo "TESTER_TASK_DRY_ROUNDS and TESTER_TASK_DRY_MAX take no leading zero, got '$TESTER_TASK_DRY_ROUNDS' / '$TESTER_TASK_DRY_MAX'" >&2; exit 1 ;; esac
case "$TESTER_TASK_DRY_ROUNDS$TESTER_TASK_DRY_MAX" in ''|*[!0-9]*) echo "TESTER_TASK_DRY_ROUNDS and TESTER_TASK_DRY_MAX must be whole numbers, got '$TESTER_TASK_DRY_ROUNDS' / '$TESTER_TASK_DRY_MAX'" >&2; exit 1 ;; esac
[ "$TESTER_TASK_DRY_MAX" -ge 1 ] || { echo "TESTER_TASK_DRY_MAX must be >= 1, got '$TESTER_TASK_DRY_MAX'" >&2; exit 1; }
case "$DAY_BUDGET_USD" in ''|*[!0-9.]*|*.*.*|.) echo "DAY_BUDGET_USD must be a number of dollars (0 = uncapped), got '$DAY_BUDGET_USD'" >&2; exit 1 ;; esac
case "$DRAIN" in 0|1) ;; *) echo "DRAIN must be 0 or 1, got '$DRAIN'" >&2; exit 1 ;; esac
case "$SLEEP_SECS$SLEEP_MAX_SECS" in ''|*[!0-9]*) echo "SLEEP_SECS and SLEEP_MAX_SECS must be whole numbers, got '$SLEEP_SECS' / '$SLEEP_MAX_SECS'" >&2; exit 1 ;; esac
command -v claude >/dev/null || { echo "claude CLI not on PATH" >&2; exit 1; }
command -v gh >/dev/null     || { echo "gh CLI not on PATH" >&2; exit 1; }
command -v jq >/dev/null     || { echo "jq not on PATH" >&2; exit 1; }
gh auth status >/dev/null 2>&1 || { echo "gh CLI not authenticated" >&2; exit 1; }
mkdir -p "$LOGS"

. "$REPO/providers.sh"

resolve_target || exit 1
# A delegate item (R19) logs to the delegate's own stream, not the server's.
[ -z "${HARNEST_LOOP_LOG:-}" ] || LOOP_LOG="$HARNEST_LOOP_LOG"
resolve_token || exit 1
# The claim and backend labels (harnest#15) must exist before anything adds
# them: gh refuses a label the repo doesn't have, which would fail every
# claim and every filing. Idempotent.
ensure_loop_labels() {
  local l
  for l in $(printf 'target:%s ' $TARGETS) backend:shared backend:cuda backend:mps verified-on:mps claim-moved arch-review consolidation delegate:passed; do
    gh label create "$l" --repo "$TICKET_REPO" --force --color 5319e7 >/dev/null 2>&1 || true
  done
}
# An item runs under the Python driver's lock and after its preflight; it
# only installs the traps that stop its session on a TERM. (Its labels are
# the driver's to make once, with run-item.sh labels.)
if [ "$HARNEST_ITEM" = 1 ]; then
  driver_traps
  TARGET_HEALTH=""
  [ "$DW_TARGET" = lem ] || TARGET_HEALTH="$(target_health)" || TARGET_HEALTH=""
else
ensure_loop_labels
# The lock before anything that touches the server: the Mac loop's startup
# deploy below restarts the test bed, which must not happen under a
# regression run (or another loop) that holds it.
acquire_driver_lock run-loop
fi
if [ "$HARNEST_ITEM" != 1 ] && [ "$DW_TARGET" != lem ]; then
  # Nothing answering is a test bed left stopped (or a failed deploy):
  # deploy develop there. Then refuse to run against nothing, or against
  # another host behind a tunnel.
  if ! target_health >/dev/null; then
    echo "[loop] no server answering at $DW_URL; deploying develop to $TARGET_HOST" | tee -a "$LOOP_LOG"
    deploy_target || true
  fi
  target_preflight || exit 1
fi
SERVER_NAME="$(server_name)"
# The Mac loop's tester may add a case for a shared fix it verified
# (agents/tester/target.md); suite_commit_paths then commits suite files.
export SUITE_EDITS=1

# An item's own last-session file (logs/.last-session.item.<slot>, relative
# to this checkout), which its driver reads; prompt files take the same tag,
# so two items at once never write each other's.
# Outside item mode HARNEST_LAST_SESSION is ignored. The tag also names the
# item's session logs (logs/<role><sfx><tag>.log and .jsonl, run_agent), so
# resolved_model reads this item's session and no other.
LAST_SESSION="$LOGS/.last-session.loop$TARGET_SUFFIX"
[ "$HARNEST_ITEM" != 1 ] || LAST_SESSION="${HARNEST_LAST_SESSION:?item mode needs HARNEST_LAST_SESSION}"
case "$LAST_SESSION" in /*) ;; *) LAST_SESSION="$REPO/$LAST_SESSION" ;; esac
PROMPT_TAG=""
if [ "$HARNEST_ITEM" = 1 ]; then
  PROMPT_TAG="${LAST_SESSION##*/}"; PROMPT_TAG=".${PROMPT_TAG#.last-session.}"
else
  # R18: agent users need the Python loop (harness.drivers.loop), which lays
  # out their trees under AGENT_ROOT; this loop is rollback only
  case "${AGENT_USERS:-0}" in
    0) ;;
    *) echo "AGENT_USERS=$AGENT_USERS needs the Python loop (scripts/loop.zsh); run-loop.sh runs only at AGENT_USERS=0" >&2; exit 1 ;;
  esac
  # An item's plugin tree is refreshed by its driver, never by two items at once.
  refresh_plugin_tree "$SOURCE_DIR" "$PLUGIN_TREE" >/dev/null \
    || { echo "could not create/refresh the plugin worktree $PLUGIN_TREE from $SOURCE_DIR" >&2; exit 1; }
fi
[ -d "$PLUGIN_DIR" ] || { echo "dw plugin source not found: $PLUGIN_DIR" >&2; exit 1; }

# Per-role effort (--effort). Defaults to EFFORT (providers.sh, `medium` -
# what every session ran at while it was inherited from user settings).
# Triage follows the tester's, like its model does.
IMPLEMENTER_EFFORT="${IMPLEMENTER_EFFORT:-$EFFORT}"
TESTER_EFFORT="${TESTER_EFFORT:-$EFFORT}"
TRIAGE_EFFORT="${TRIAGE_EFFORT:-$TESTER_EFFORT}"
LEAD_EFFORT="${LEAD_EFFORT:-$EFFORT}"
CURATOR_EFFORT="${CURATOR_EFFORT:-$EFFORT}"
REVIEWER_EFFORT="${REVIEWER_EFFORT:-$TESTER_EFFORT}"
DELEGATE_EFFORT="${DELEGATE_EFFORT:-high}"

# Reject a bad model/provider (or a fallback the role's provider can't serve)
# before the first cycle rather than three minutes into it. This is the only
# guard: run_agent trusts these pairs and never aborts the loop over them.
resolve_model_env "$IMPLEMENTER_PROVIDER" "$IMPLEMENTER_MODEL" || exit 1
resolve_model_env "$TESTER_PROVIDER" "$TESTER_MODEL" || exit 1
resolve_model_env "$TRIAGE_PROVIDER" "$TRIAGE_MODEL" || exit 1
resolve_model_env "$LEAD_PROVIDER" "$LEAD_MODEL" || exit 1
resolve_model_env "$CURATOR_PROVIDER" "$CURATOR_MODEL" || exit 1
resolve_model_env "$REVIEWER_PROVIDER" "$REVIEWER_MODEL" || exit 1
resolve_model_env "$DELEGATE_PROVIDER" "$DELEGATE_MODEL" || exit 1
validate_fallback_model "$IMPLEMENTER_PROVIDER" "$FALLBACK_MODEL" || exit 1
validate_fallback_model "$TESTER_PROVIDER" "$FALLBACK_MODEL" || exit 1
validate_fallback_model "$TRIAGE_PROVIDER" "$FALLBACK_MODEL" || exit 1
validate_fallback_model "$LEAD_PROVIDER" "$FALLBACK_MODEL" || exit 1
validate_fallback_model "$CURATOR_PROVIDER" "$FALLBACK_MODEL" || exit 1
validate_fallback_model "$REVIEWER_PROVIDER" "$FALLBACK_MODEL" || exit 1
for e in "$IMPLEMENTER_EFFORT" "$TESTER_EFFORT" "$TRIAGE_EFFORT" "$LEAD_EFFORT" "$CURATOR_EFFORT" "$REVIEWER_EFFORT" "$DELEGATE_EFFORT"; do
  effort_flags anthropic "$e" >/dev/null || exit 1
done

ts() { date '+%H:%M:%S'; }

# Both agents get dw passed explicitly, and --strict-mcp-config makes it the
# *only* server they see. For the tester that's a necessity (its cwd has no
# MCP config); for the implementer it's a fence: the source checkout already
# has dw at local scope, but without --strict-mcp-config the session also
# inherits every account-level claude.ai connector (Gmail, Drive, Calendar),
# and an unattended agent has no business holding those. Tool schemas come from the server and are always fresh.
# A failed write would otherwise pass --mcp-config "" silently ($( ) in an array
# hides the status): resolve the path first and stop if it isn't there.
MCP_CONFIG_PATH="$(mcp_config_file "$DW_URL" "$DW_TOKEN")" || { echo "[loop] cannot write the mcp config under $LOGS" >&2; exit 1; }
MCP_FLAGS=(
  --mcp-config "$MCP_CONFIG_PATH"
  --strict-mcp-config
)
# --plugin-dir loads the dw plugin from the plugin tree (origin/develop,
# refreshed before every tester pass) instead of the frozen copy in
# ~/.claude/plugins/cache, so a skill fix merged to develop is testable the
# same cycle without a reinstall. Only the tester needs it; the implementer
# works from the source tree itself.
TESTER_FLAGS=(
  "${MCP_FLAGS[@]}"
  --plugin-dir "$PLUGIN_DIR"
  "${ISOLATION_FLAGS[@]}"
  --tools "$CONSUMER_TOOLS"
  "${CONSUMER_PERMISSION_FLAGS[@]}"
)
# The implementer's shell surface can't be enumerated without breaking a
# cycle the first time it needs sed or pip, so it runs under the auto-mode
# classifier instead: routine work is approved, destructive or exfiltrating
# actions are denied (a headless session never prompts; a denial comes back
# to the agent as a tool result and it routes around or stops). The
# classifier's picture of the environment used to come from Don's user
# settings; ISOLATION_FLAGS cuts those off, so the harness supplies its own.
IMPLEMENTER_FLAGS=(
  "${MCP_FLAGS[@]}"
  "${ISOLATION_FLAGS[@]}"
  --tools "$IMPLEMENTER_TOOLS"
  --settings "$REPO/agent-settings/implementer$TARGET_SUFFIX.json"
  --permission-mode auto
)

# run_agent <role> <tag> <budget_usd> <cwd> <provider> <model> <effort> <kind> <prompt> [extra claude flags...]
# One fresh claude -p session. <role> picks the role prompt's runtime note
# and the per-role log file; <tag> (e.g. "#145", "triage", "task") is what
# distinguishes the sessions of one cycle in loop.log. <kind> picks the role
# prompt for this kind of session (role_prompt in providers.sh: the role's
# core plus that kind's fragments, from agents/<role>/), appended to the
# system prompt so it is in the cached prefix from turn one rather than a
# tool result the agent has to Read first. Streams the agent's output to the terminal,
# its own log, and the combined log.
# Always returns 0 (callers call it bare under set -e). Sets SESSION_OK to 1
# when the session ran to its own end (session_ok in providers.sh), 0
# otherwise, for callers that record "handled" only on success.
SESSION_OK=0
run_agent() {
  local role="$1" tag="$2" budget="$3" dir="$4" provider="$5" model="$6" effort="$7" kind="$8" prompt="$9"; shift 9
  local label="$role:$tag"
  SESSION_OK=0

  # The day's budget is spent: nothing starts, and the caller reads an
  # empty last session (it ran none), as after a session that never began.
  if day_budget_reached; then
    : > "$LAST_SESSION"
    echo "[$label] not started: day budget reached (\$$(spend_today) of DAY_BUDGET_USD=\$$DAY_BUDGET_USD today)" | tee -a "$LOOP_LOG"
    return 0
  fi

  # Both pairs were validated at startup, so these can't fail on a bad pair —
  # but a bare failing call in the while body would take the whole driver down
  # under set -e with no log line, so any failure is logged and skipped like a
  # failed session rather than propagated.
  local prompt_file
  if ! resolve_model_env "$provider" "$model" \
     || ! session_flags "$provider" "$model" "$effort" "$budget" \
     || ! prompt_file="$(role_prompt "$role" "$kind" "$LOGS/.prompt.$role$TARGET_SUFFIX.$kind$PROMPT_TAG.md")"; then
    echo "[$label] session failed, continuing" | tee -a "$LOOP_LOG"
    return 0
  fi

  # A per-issue session is fingerprinted before and after, for the
  # no-progress ledger (note_progress in providers.sh).
  local issue_repo="" issue_n="" before=""
  case "$tag" in
    "#"*)        issue_repo="$TICKET_REPO";  issue_n="${tag#\#}" ;;
    "harnest#"*) issue_repo="$HARNESS_REPO"; issue_n="${tag#harnest#}" ;;
  esac
  [ -z "$issue_n" ] || before="$(issue_fingerprint "$issue_repo" "$issue_n")"

  # Each agent is a fresh session, so its model is otherwise unrecorded: the
  # runtime note says it in the prompt, where the agent carries it into the
  # comments it writes. HARNEST_SESSION_KIND reaches the guard hook
  # (guard.py), which allows a tester handoff to close without an MCP call.
  # On another server, the role's Target section follows its instructions
  # (agents/<role>/target.md), and the guard is told the target and role.
  if [ -n "$TARGET_SUFFIX" ] && [ -f "$REPO/agents/$role/target.md" ]; then
    { printf '\n'; target_note "$role" "$TARGET_HEALTH"; } >> "$prompt_file"
  fi
  # HARNEST_ISSUE is the issue a per-issue session works, for the guard's
  # freeze check on a push of develop; empty for triage, task and the like.
  local -a SESSION_ENV=(HARNEST_SESSION_KIND="$kind" HARNEST_TARGET="$DW_TARGET" HARNEST_TARGET_HOST="$TARGET_HOST" HARNEST_ROLE="$role"
                        HARNEST_TICKET_REPO="$TICKET_REPO" HARNEST_ISSUE="$([ "$issue_repo" = "$TICKET_REPO" ] && printf '%s' "$issue_n")")
  # A suite writer in item mode edits its own tree; the guard holds the suite
  # files there to the base the tree was made at (guard.py session_tree).
  case "$role" in tester|curator)
    [ -z "${HARNEST_SESSION_TREE:-}" ] \
      || SESSION_ENV+=(HARNEST_SESSION_TREE="$HARNEST_SESSION_TREE" HARNEST_SESSION_BASE="$HARNEST_SESSION_BASE") ;;
  esac
  # The tester's web UI runner (tools/ui-check) takes its origin from DW_URL and
  # refuses to run without it; resolve_target sets it here unexported. It reads
  # the UI's bearer token from the session's MCP config, named by path only.
  [ "$role" != tester ] || SESSION_ENV+=(DW_URL="$DW_URL" HARNEST_MCP_CONFIG="$MCP_CONFIG_PATH")
  SESSION_ROLE="$role" SESSION_HEADER="cycle $cycle: $label" run_claude_session "$label" "$role$TARGET_SUFFIX$PROMPT_TAG" "$dir" "$prompt_file" \
    "$prompt

$(runtime_note "$role" "$provider" "$model")" "${SESSION_FLAGS[@]}" "$@"

  session_ok "$LAST_SESSION" && SESSION_OK=1
  # A per-issue session ("#145") gets its issue audited against the label
  # invariants; triage/task/closures sessions span several issues and don't.
  case "$tag" in "#"*) audit_issue "${tag#\#}" "$role" ;; esac
  if [ -n "$issue_n" ] && session_ran "$LAST_SESSION"; then
    note_progress "$issue_repo" "$issue_n" "$before" "$label" "$role:$kind"
  fi
  case "$role:$kind" in
    implementer:fix|lead:build|lead:closeout) [ "$issue_repo" != "$TICKET_REPO" ] || arch_review_after "$issue_n" ;;
  esac
  return 0
}

# arch_review_after <n>
# After a session that may hand off code: when #n is now handed off
# (status:fixed-pending-verify) and develop moved under dw/ or dw_mcp/
# during the session (HARNEST_BASE_COMMIT, set by set_base_commit just
# before it, to origin/develop now), queue the architecture review ahead of
# the tester's verify: the arch-review label, and a marker comment naming
# the range, which reviewer_pass reads back. The driver decides this, from
# git, so no session can skip it.
arch_review_after() {
  local n="$1" base="${HARNEST_BASE_COMMIT:-}" head labels files
  [ -n "$base" ] || return 0
  labels="$(gh issue view "$n" --repo "$TICKET_REPO" --json labels --jq '[.labels[].name] | join(",")' 2>/dev/null)" || return 0
  case ",$labels," in *",status:fixed-pending-verify,"*) ;; *) return 0 ;; esac
  case ",$labels," in *",arch-review,"*) return 0 ;; esac
  git -C "$SOURCE_DIR" fetch -q origin develop 2>/dev/null || true
  head="$(git -C "$SOURCE_DIR" rev-parse -q --verify origin/develop 2>/dev/null)" || return 0
  [ "$head" != "$base" ] || return 0
  files="$(git -C "$SOURCE_DIR" diff --name-only "$base" "$head" -- dw dw_mcp 2>/dev/null)"
  [ -n "$files" ] || return 0
  echo "[reviewer:#$n] hand-off changed dw/ or dw_mcp/ (${base:0:10}..${head:0:10}): architecture review before the tester" | tee -a "$LOOP_LOG"
  gh issue edit "$n" --repo "$TICKET_REPO" --add-label arch-review >/dev/null \
    && gh issue comment "$n" --repo "$TICKET_REPO" --body "<!-- harnest:arch-review $base $head -->
Architecture review queued by the loop driver: this hand-off changed \`dw/\` or \`dw_mcp/\` on \`develop\` (\`${base:0:10}..${head:0:10}\`: $(printf '%s' "$files" | head -8 | tr '\n' ' ')). The reviewer checks it against \`docs/ARCHITECTURE.md\` before the tester verifies." >/dev/null \
    || echo "[reviewer:#$n] could not queue the architecture review (gh failed); the tester verifies it unreviewed" | tee -a "$LOOP_LOG"
  snapshot_invalidate
}

# Queues come from lib/classify.jq through queue_issues and still_ready
# (providers.sh): one state machine for every driver, the digest and the
# audit. The closure ledger below is the one queue it doesn't cover: those
# issues are closed.

# pending_closures
# Numbers of closed issues carrying owner:tester plus wontfix or duplicate
# that no tester session has been dispatched for yet (agents/tester/closures.md: accept, or reopen once with new evidence). Whether the tester has
# *responded* is only visible in the comments, so the driver keeps its own
# ledger, logs/closures-seen, of the numbers it has already handed to a
# session - mark_closures_seen appends to it after the closure or task
# session runs. A reopened issue that comes back wontfix a second time is
# already in the ledger, which matches the rule that a second wontfix is
# final. Honours ONLY_ISSUES like the queues do.
# The label filter is in the query, one query per closing label: filtering
# afterwards meant listing every closed owner:tester issue - verified ones
# keep the label - and at 181 of them (2026-09-22) the --limit 200 window was
# about to start silently dropping older wontfix closures.
# Each loop answers the closures of issues it held: another server's loop
# only its claimed ones, lem's every other (harnest#15).
pending_closures() {
  local out seen="$LOGS/closures-seen$TARGET_SUFFIX" l mine="target:$DW_TARGET"
  out="$(for l in wontfix duplicate; do
      gh issue list --repo "$TICKET_REPO" --state closed --label owner:tester --label "$l" \
        --limit 500 --json number,labels \
        --jq ".[] | select([.labels[].name | select(startswith(\"target:\"))] as \$c | (\$c | index(\"$mine\")) != null or (\"$DW_TARGET\" == \"lem\" and (\$c | length) == 0)) | .number"
    done | sort -nu)"
  if [ -n "$ONLY_ISSUES" ]; then
    local pat
    pat="$(printf '%s' "$ONLY_ISSUES" | tr ',' ' ' | tr -s ' ' | sed 's/^ *//;s/ *$//;s/ /|/g')"
    out="$(printf '%s\n' "$out" | grep -E "^($pat)$" || true)"
  fi
  [ -r "$seen" ] && out="$(printf '%s\n' "$out" | grep -vxF -f "$seen" || true)"
  [ -n "$out" ] && printf '%s\n' "$out"
}

mark_closures_seen() {
  [ $# -eq 0 ] || printf '%s\n' "$@" >> "$LOGS/closures-seen$TARGET_SUFFIX"
}

# issue_context lives in providers.sh (shared with lib/features-pass.sh).

# deployed_head lives in providers.sh (run-regression.sh records it too).

# check_target_on_develop
# The server can only be on one commit, and a cycle hands off several fixes, so the
# implementer merges each fix into develop and deploys develop (its role
# prompt, step 3c/3d). If the server is on anything else when the tester's turn
# comes, the tester is about to verify against a server missing some of the
# fixes it was handed (2026-09-21: three fix branches deployed one over the
# other, then a fourth session deployed develop, which had none of them).
# The remedy is one idempotent call, so the driver makes it (deploy_target:
# deploy.sh waits for a running job and polls health) rather than leaving a
# warning for a human who isn't watching; a failed deploy is logged and the
# tester still runs, since its prompt names what the server is running and
# it can bounce a mismatch. DEPLOY_ON_MISMATCH=0 reverts to warning only.
DEPLOY_ON_MISMATCH="${DEPLOY_ON_MISMATCH:-1}"
# The server reports an abbreviated hash whose length git picks from the repo's
# size, so it is compared as a prefix of the full one, never against a
# fixed-length cut (a 7-character cut stops matching the day lem's clone
# starts printing 8, and every cycle would then redeploy).
check_target_on_develop() {
  local want head_sha
  want="$(git -C "$SOURCE_DIR" ls-remote -q origin refs/heads/develop 2>/dev/null | cut -f1 || true)"
  [ -n "$want" ] || return 0
  case "$DEPLOYED_HEAD" in
    "develop @ "?*)
      head_sha="${DEPLOYED_HEAD#develop @ }"
      case "$want" in "$head_sha"*) return 0 ;; esac ;;
  esac
  echo "[loop] WARNING: $SERVER_NAME is on '$DEPLOYED_HEAD' but origin/develop is ${want:0:10} — the tester would verify against a server that may lack this cycle's fixes" | tee -a "$LOOP_LOG"
  [ "$DEPLOY_ON_MISMATCH" = 1 ] || return 0
  echo "[loop] deploying develop to $SERVER_NAME" | tee -a "$LOOP_LOG"
  if deploy_target; then
    DEPLOYED_HEAD="$(deployed_head)"
    echo "[loop] $SERVER_NAME is running: $DEPLOYED_HEAD (after driver deploy)" | tee -a "$LOOP_LOG"
  else
    echo "[loop] driver deploy of develop failed; the tester runs against '$DEPLOYED_HEAD'" | tee -a "$LOOP_LOG"
  fi
}

# set_base_commit
# Exports HARNEST_BASE_COMMIT, origin/develop as of now, for the R3 hand-off
# gate (guard.py), which fails a hand-off only for test failures the session
# introduced. When it can't be read the gate runs without that comparison, so
# say so in the log rather than leave it silent.
set_base_commit() {
  git -C "$SOURCE_DIR" fetch -q origin develop 2>/dev/null || true
  HARNEST_BASE_COMMIT="$(git -C "$SOURCE_DIR" rev-parse -q --verify origin/develop 2>/dev/null || true)"
  export HARNEST_BASE_COMMIT
  [ -n "$HARNEST_BASE_COMMIT" ] \
    || echo "[loop] WARNING: could not read origin/develop; the hand-off gate skips its tests-vs-base check this session" | tee -a "$LOOP_LOG"
  ensure_arch_tools "$SOURCE_DIR"  # the architecture ratchet's tools, between sessions
}

# implementer_pass — triage (when 2+ issues wait, or any issue is stranded),
# then one session per issue.
implementer_pass() {
  local -a queue=() stranded=()
  local n why stranded_list=""
  while IFS= read -r n; do [ -n "$n" ] && queue+=("$n"); done < <(queue_issues implementer:fix | cut -f1)
  # Stranded issues (lib/classify.jq) go to triage's unstrand step: no other
  # session would ever pick them up.
  while IFS=$'\t' read -r n why; do
    [ -n "$n" ] || continue
    stranded+=("$n"); stranded_list="$stranded_list
- #$n: $why"
  done < <(stranded_here)
  # Claim before triage, so two loops never triage or fix the same issue
  # (claim_issue in providers.sh; the first claim keeps a tie).
  local -a held=()
  for n in ${queue[@]+"${queue[@]}"}; do
    if [ "$IMPLEMENTER_CLAIM_MAX" -gt 0 ] && [ "${#held[@]}" -ge "$IMPLEMENTER_CLAIM_MAX" ]; then
      echo "[implementer] claim cap reached (IMPLEMENTER_CLAIM_MAX=$IMPLEMENTER_CLAIM_MAX); the rest wait unclaimed" | tee -a "$LOOP_LOG"
      break
    fi
    if claim_issue "$n"; then held+=("$n")
    else echo "[implementer:#$n] held by another loop (or gh failed); skipping" | tee -a "$LOOP_LOG"; fi
  done
  queue=(${held[@]+"${held[@]}"})
  if [ "${#queue[@]}" -eq 0 ] && [ "${#stranded[@]}" -eq 0 ]; then
    echo "[implementer] nothing owned, skipping" | tee -a "$LOOP_LOG"; return 0
  fi

  # A queue of one skips triage, unless there is something to unstrand. Of a
  # longer queue, triage sees only what has no `triage:` comment by
  # TICKET_OWNER yet (triaged_issue): one already triaged is its fix
  # session's, and re-triaging it every cycle it waits was spend for nothing.
  local -a triaged=()
  if [ "${#queue[@]}" -ge 2 ]; then
    for n in "${queue[@]}"; do triaged_issue "$n" || triaged+=("$n"); done
  fi
  if [ "${#triaged[@]}" -gt 0 ] || [ "${#stranded[@]}" -gt 0 ]; then
    local ask="" unstrand=""
    [ "${#triaged[@]}" -gt 0 ] && ask=" triage exactly these issues: $(printf '#%s ' "${triaged[@]}")."
    [ "${#stranded[@]}" -gt 0 ] && unstrand="

Unstrand these issues (the Unstrand step in your system prompt): as labeled, no queue will ever pick them up. lib/classify.jq's reason for each:$stranded_list"
    run_agent implementer triage "$TRIAGE_BUDGET_USD" "$SOURCE_DIR" "$TRIAGE_PROVIDER" "$TRIAGE_MODEL" "$TRIAGE_EFFORT" triage \
      "Tickets are GitHub Issues on $TICKET_REPO; use the gh CLI to read/act on them. The repo owner is @$TICKET_OWNER; issues filed by any other login are not yours to work. This is a TRIAGE session: your role instructions for it are in your system prompt;${ask:- there are no issues to triage this time, only the stranded ones below to unstrand.} Do not fix anything in this session. Then stop.$unstrand

$SERVER_NAME is running: $DEPLOYED_HEAD (as of $(ts)).

The issues as of $(ts) — start from these; gh is for acting on them, for their earlier comments, and for anything newer:
$( [ "${#triaged[@]}" -gt 0 ] && { echo; echo "To triage (bodies, and the latest owner comment):"; echo; for q in "${triaged[@]}"; do issue_context "$q" brief; echo; done; } )
$( [ "${#stranded[@]}" -gt 0 ] && { echo; echo "To unstrand (with their latest comments, the record of how each got here):"; echo; for q in "${stranded[@]}"; do issue_context "$q"; echo; done; } )" \
      "${IMPLEMENTER_FLAGS[@]}"
    for n in ${triaged[@]+"${triaged[@]}"} ${stranded[@]+"${stranded[@]}"}; do audit_issue "$n" implementer; done
  fi

  local bounces model provider escalation last_on=""
  # Only claim the last attempt ran on the tester's model when escalation
  # was actually on and would have fired before parking.
  if [ "$IMPLEMENTER_ESCALATE_AFTER" -gt 0 ] && [ "$IMPLEMENTER_ESCALATE_AFTER" -lt "$IMPLEMENTER_PARK_AFTER" ]; then
    last_on=", the most recent on the tester's own model"
  fi
  for n in ${queue[@]+"${queue[@]}"}; do
    still_ready "$n" implementer:fix \
      || { echo "[implementer:#$n] no longer ready (handed off or batched), skipping" | tee -a "$LOOP_LOG"; continue; }
    bounces="$(handoff_count "$n")"
    model="$IMPLEMENTER_MODEL"; provider="$IMPLEMENTER_PROVIDER"; escalation=""
    if [ "$IMPLEMENTER_PARK_AFTER" -gt 0 ] && [ "$bounces" -ge "$IMPLEMENTER_PARK_AFTER" ]; then
      echo "[implementer:#$n] bounced $bounces times; parking with owner:don instead of another retry" | tee -a "$LOOP_LOG"
      gh issue edit "$n" --repo "$TICKET_REPO" --remove-label owner:implementer --add-label owner:don --add-label status:needs-approval >/dev/null \
        && gh issue comment "$n" --repo "$TICKET_REPO" --body "Parked by the loop driver: this issue has been handed off as fixed and bounced back by the tester $bounces times since it was last opened (IMPLEMENTER_PARK_AFTER=$IMPLEMENTER_PARK_AFTER)$last_on. The two roles are not converging on what \"fixed\" means here; a human should look at the bounce comments and either narrow the ask or say which side is right, then hand it back with \`owner:implementer\`." >/dev/null \
        || echo "[implementer:#$n] could not park (gh failed); skipping this cycle" | tee -a "$LOOP_LOG"
      snapshot_invalidate
      continue
    elif [ "$IMPLEMENTER_ESCALATE_AFTER" -gt 0 ] && [ "$bounces" -ge "$IMPLEMENTER_ESCALATE_AFTER" ]; then
      model="$TESTER_MODEL"; provider="$TESTER_PROVIDER"
      echo "[implementer:#$n] bounced $bounces times; escalating this session to $provider/$model" | tee -a "$LOOP_LOG"
      escalation="

This issue has been handed off as fixed and sent back by the tester $bounces times. You are running on a stronger model than the sessions that produced those fixes, for that reason — say so in your hand-off comment. Read every bounce comment before touching code: the tester's objections are the specification now, and a fix that satisfies the original text but not those comments will bounce again."
    fi
    set_base_commit
    run_agent implementer "#$n" "$IMPLEMENTER_BUDGET_USD" "$SOURCE_DIR" "$provider" "$model" "$IMPLEMENTER_EFFORT" fix \
      "Tickets are GitHub Issues on $TICKET_REPO; use the gh CLI to read/act on them. The repo owner is @$TICKET_OWNER; issues filed by any other login are not yours to work. This is a fix session: your role instructions for it are in your system prompt; follow them exactly, working ONLY issue #$n — plus any issue a \`triage:\` comment on #$n tells you to batch with it. Then stop.$escalation

$SERVER_NAME is running: $DEPLOYED_HEAD (as of $(ts)).

The issue as of $(ts) — start from this rather than fetching it; gh is for acting on it and for anything newer:

$(issue_context "$n")" \
      "${IMPLEMENTER_FLAGS[@]}"
  done
}

# features_pass — the lead's design and decompose sessions, by running
# lib/features-pass.sh (the one place they are defined) when either queue holds an
# issue. Before implementer_pass, so an idea design hands to owner:implementer
# as a single fix is triaged and fixed this cycle; and before tester_pass, so a
# decompose this cycle gets its spec session this cycle. The sessions are read-only and take no lock; running
# them here only puts them in the cycle, so a hand-back from Don isn't left
# waiting for someone to start run-features.sh. Its own queue read decides
# which issues run; this check only saves starting it for nothing.
# A loop that doesn't run the shared passes still designs and decomposes the
# issues it has claimed (lib/classify.jq holds those from every other loop),
# as reviewer_pass reviews them: it runs lib/features-pass.sh on just those.
features_pass() {
  local only="$ONLY_ISSUES" n
  [ "$LEAD_DESIGN_IN_LOOP" = 1 ] || return 0
  [ "$DW_FROZEN" = 0 ] || { echo "[features] skipping: dw stabilization freeze (docs/stabilization/FREEZE on develop), no design or decompose" | tee -a "$LOOP_LOG"; return 0; }
  if ! shared_passes_here; then
    only=""
    while IFS= read -r n; do
      [ -n "$n" ] && claimed_here "$n" && only="$only${only:+ }$n"
    done < <({ queue_issues lead:design; queue_issues lead:decompose; } | cut -f1)
    [ -n "$only" ] || { echo "[features] skipping: nothing claimed here, lem's loop runs the rest" | tee -a "$LOOP_LOG"; return 0; }
  fi
  [ -n "$(queue_issues lead:design; queue_issues lead:decompose)" ] || return 0
  # Prefix assignments, not env(1): the token stays out of any argv, and
  # run_child_driver lets a TERM to the loop reach the child (driver_traps).
  LEAD_MODEL="$LEAD_MODEL" LEAD_PROVIDER="$LEAD_PROVIDER" LEAD_EFFORT="$LEAD_EFFORT" \
    PROVIDER="$PROVIDER" SOURCE_DIR="$SOURCE_DIR" LEAD_TREE="$LEAD_TREE" DW_TARGET="$DW_TARGET" TICKET_REPO="$TICKET_REPO" \
    TICKET_OWNER="$TICKET_OWNER" DW_URL="$DW_URL" DW_TOKEN="$DW_TOKEN" \
    FALLBACK_MODEL="$FALLBACK_MODEL" AUTOCOMPACT_TOKENS="$AUTOCOMPACT_TOKENS" \
    ONLY_ISSUES="$only" HARNEST_LAST_SESSION="$LAST_SESSION" run_child_driver "$REPO/lib/features-pass.sh"
}

# lead_pass — the feature lead's build and close-out sessions (roadmap R11).
# Runs after the implementer pass and before the tester pass, so a stage
# handed off this cycle is verified this cycle, and lem is re-checked
# against develop in between as for any fix.
# During dw's stabilization freeze no stage builds: a feature with one ready
# parks with Don (stabilization + owner:don), which holds its stages at
# wait, and unpark_pass hands it back to owner:lead once the freeze lifts.
# Close-outs of work already in flight still run.
lead_pass() {
  local n parent built=0 bounces parked=" "
  local -a stages=()
  while IFS= read -r n; do [ -n "$n" ] && stages+=("$n"); done < <(queue_issues lead:build | cut -f1,2 | tr '\t' ' ')
  [ "$DW_FROZEN" = 0 ] || echo "[lead] skipping builds: dw stabilization freeze (docs/stabilization/FREEZE on develop)" | tee -a "$LOOP_LOG"
  for n in ${stages[@]+"${stages[@]}"}; do
    if [ "$DW_FROZEN" != 0 ]; then
      parent="${n#* }"
      case "$parked" in *" $parent "*) continue ;; esac
      parked="$parked$parent "
      echo "[lead:#$parent] parking for the stabilization freeze (stage #${n%% *} was ready to build)" | tee -a "$LOOP_LOG"
      gh issue edit "$parent" --repo "$TICKET_REPO" --remove-label owner:lead --add-label owner:don --add-label stabilization >/dev/null \
        && gh issue comment "$parent" --repo "$TICKET_REPO" --body "Paused by the loop driver for dw's stabilization freeze (\`docs/stabilization/FREEZE\` is on \`develop\`; see \`docs/stabilization/ROADMAP.md\`): no stage builds while it holds. Stage #${n%% *} was next. When the freeze lifts the loop hands this back to \`owner:lead\` itself, and the build resumes where it stopped." >/dev/null \
        || echo "[lead:#$parent] could not park (gh failed)" | tee -a "$LOOP_LOG"
      snapshot_invalidate
      continue
    fi
    [ "$built" -lt "$LEAD_STAGES_PER_CYCLE" ] || break
    parent="${n#* }"; n="${n%% *}"
    bounces="$(handoff_count "$n")"
    if [ "$IMPLEMENTER_PARK_AFTER" -gt 0 ] && [ "$bounces" -ge "$IMPLEMENTER_PARK_AFTER" ]; then
      echo "[lead:#$n] stage bounced $bounces times; parking with owner:don" | tee -a "$LOOP_LOG"
      gh issue edit "$n" --repo "$TICKET_REPO" --remove-label owner:lead --add-label owner:don --add-label status:needs-approval >/dev/null \
        && gh issue comment "$n" --repo "$TICKET_REPO" --body "Parked by the loop driver: this stage of #$parent has been handed off and bounced back by the tester $bounces times since it was last opened (IMPLEMENTER_PARK_AFTER=$IMPLEMENTER_PARK_AFTER). The lead and the tester's acceptance cases are not converging; a human should read the bounce comments and either amend the plan (a new version on #$parent) or say which side is right, then hand it back with \`owner:lead\`." >/dev/null \
        || echo "[lead:#$n] could not park (gh failed)" | tee -a "$LOOP_LOG"
      snapshot_invalidate
      continue
    fi
    # A feature is claimed whole (lib/classify.jq): the parent first, so a
    # stage never builds here while another loop holds its feature. A stage
    # Don sent here (its own target:<this loop>) builds without the parent.
    if claimed_here "$n"; then :
    elif ! { claim_issue "$parent" && claim_issue "$n"; }; then
      echo "[lead:#$n] feature #$parent held by another loop (or gh failed); skipping" | tee -a "$LOOP_LOG"
      continue
    fi
    set_base_commit
    run_agent lead "#$n" "$LEAD_STAGE_BUDGET_USD" "$SOURCE_DIR" "$LEAD_PROVIDER" "$LEAD_MODEL" "$LEAD_EFFORT" build \
      "Tickets are GitHub Issues on $TICKET_REPO; use the gh CLI to read/act on them. The repo owner is @$TICKET_OWNER. This is a BUILD session for stage #$n of feature #$parent only: your role instructions for it are in your system prompt. Run code-writing subagents on model \"$LEAD_WORKER_MODEL\" unless the stage says otherwise.$([ "$bounces" -gt 0 ] && printf ' This stage has been handed off and sent back %s time(s): read every bounce comment before touching code.' "$bounces") Then stop.

$SERVER_NAME is running: $DEPLOYED_HEAD (as of $(ts)).

The stage issue as of $(ts):

$(issue_context "$n")

## The approved plan on #$parent, in full

$(plan_text "$parent")" \
      "${IMPLEMENTER_FLAGS[@]}"
    built=$((built + 1))
  done

  while IFS= read -r n; do
    [ -n "$n" ] || continue
    still_ready "$n" lead:closeout \
      || { echo "[lead:#$n] no longer ready, skipping" | tee -a "$LOOP_LOG"; continue; }
    # A parent the tester keeps failing at the final check goes to Don, the
    # same threshold as a stage. The close-out prompt files a fix-forward
    # stage for each failure, which takes the parent out of this queue until
    # it closes, so this only fires if that isn't converging either.
    bounces="$(handoff_count "$n")"
    if [ "$IMPLEMENTER_PARK_AFTER" -gt 0 ] && [ "$bounces" -ge "$IMPLEMENTER_PARK_AFTER" ]; then
      echo "[lead:#$n] feature failed its final check $bounces times; parking with owner:don" | tee -a "$LOOP_LOG"
      gh issue edit "$n" --repo "$TICKET_REPO" --remove-label owner:lead --add-label owner:don --add-label status:needs-approval >/dev/null \
        && gh issue comment "$n" --repo "$TICKET_REPO" --body "Parked by the loop driver: this feature has been handed to the tester for its final check and failed it $bounces times (IMPLEMENTER_PARK_AFTER=$IMPLEMENTER_PARK_AFTER). A human should read the bounce comments and decide." >/dev/null \
        || echo "[lead:#$n] could not park (gh failed)" | tee -a "$LOOP_LOG"
      snapshot_invalidate
      continue
    fi
    claim_issue "$n" \
      || { echo "[lead:#$n] held by another loop (or gh failed); skipping" | tee -a "$LOOP_LOG"; continue; }
    # A built close-out hands the parent to the tester through the same R3
    # gate as a fix, which compares against develop as of this session.
    set_base_commit
    run_agent lead "#$n" "$LEAD_CLOSEOUT_BUDGET_USD" "$SOURCE_DIR" "$LEAD_PROVIDER" "$LEAD_MODEL" "$LEAD_EFFORT" closeout \
      "Tickets are GitHub Issues on $TICKET_REPO; use the gh CLI to read/act on them. The repo owner is @$TICKET_OWNER. This is a CLOSE-OUT session for feature #$n only: your role instructions for it are in your system prompt. Its labels say which close-out it is (wontfix: declined; otherwise every stage is closed). Then stop.

The issue as of $(ts):

$(issue_context "$n")

## The plan on #$n, in full

$(plan_text "$n")" \
      "${IMPLEMENTER_FLAGS[@]}"
  done < <(queue_issues lead:closeout | cut -f1)
}

# tester_pass — one session per issue to verify, one session per issue handed
# off with no status label (a suite/harness-file change the implementer can't
# make itself), one session per issue bounced back with status:needs-info
# (a question the implementer asked), then (every TESTER_TASK_EVERY cycles)
# one session for closure responses and the standing task.
# TESTER_PART picks which of it runs: all (the loop: everything, the task on
# its cadence), or for an item (lib/run-item.sh) issues (the per-issue
# sessions), task (the standing task, now) or closures (the closures session).
# Outside item mode it is always all, whatever the environment says.
TESTER_PART="$([ "$HARNEST_ITEM" = 1 ] && printf '%s' "${TESTER_PART:-all}" || printf all)"
tester_pass() {
  local n
  case "$TESTER_PART" in all|issues) ;; task|closures) tester_rest; return ;; *) echo "TESTER_PART must be all, issues, task or closures, got '$TESTER_PART'" >&2; return 1 ;; esac
  # A feature parent waiting on acceptance cases (roadmap R11 phase 3): the
  # approved plan in full plus the stage list, never any code.
  while IFS= read -r n; do
    [ -n "$n" ] || continue
    still_ready "$n" tester:spec \
      || { echo "[tester:#$n] no longer ready, skipping" | tee -a "$LOOP_LOG"; continue; }
    # The spec session is where a feature gets claimed (lib/classify.jq).
    claim_issue "$n" \
      || { echo "[tester:#$n] feature held by another loop (or gh failed); skipping" | tee -a "$LOOP_LOG"; continue; }
    run_agent tester "#$n" "$TESTER_SPEC_BUDGET_USD" "${HARNEST_SESSION_TREE:-$REPO}" "$TESTER_PROVIDER" "$TESTER_MODEL" "$TESTER_EFFORT" spec \
      "Tickets are GitHub Issues on $TICKET_REPO; use the gh CLI to read/act on them. Your role instructions for this kind of session are in your system prompt; follow them exactly: it is a SPEC session for feature #$n only - write its stages' acceptance cases from the approved plan. Do not verify anything and do not work the standing task. Then stop.

The feature issue as of $(ts):

$(issue_context "$n")

## Its stages (sub-issues), in number order

$(gh issue view "$n" --repo "$TICKET_REPO" --json subIssues --jq '.subIssues.nodes[] | "#\(.number) \(.title)"' 2>/dev/null || echo "(could not list; gh issue view $n --json subIssues)")

## The approved plan, in full

$(plan_text "$n")" \
      "${TESTER_FLAGS[@]}"
  done < <(queue_issues tester:spec | cut -f1)

  while IFS= read -r n; do
    [ -n "$n" ] || continue
    still_ready "$n" tester:verify \
      || { echo "[tester:#$n] no longer ready, skipping" | tee -a "$LOOP_LOG"; continue; }
    run_agent tester "#$n" "$TESTER_BUDGET_USD" "${HARNEST_SESSION_TREE:-$REPO}" "$TESTER_PROVIDER" "$TESTER_MODEL" "$TESTER_EFFORT" verify \
      "Tickets are GitHub Issues on $TICKET_REPO; use the gh CLI to read/act on them. Your role instructions for this kind of session are in your system prompt; follow them exactly: it is a VERIFY session for issue #$n only. Do not work the standing task. Then stop.

$SERVER_NAME is running: $DEPLOYED_HEAD (as of $(ts)).
$(plugin_loaded "$PLUGIN_DIR")

The issue as of $(ts) — start from this rather than fetching it; gh is for acting on it and for anything newer:

$(issue_context "$n")" \
      "${TESTER_FLAGS[@]}"
  done < <(queue_issues tester:verify | cut -f1)

  # owner:tester with no status label: not a verify (nothing to run over MCP)
  # and not a wontfix/duplicate closure - a suite-file or other harness-side
  # edit the implementer asked for because it has no checkout of this repo.
  # #194 sat unpicked-up until a human noticed, because neither queue above
  # matches "owner:tester, no status" - this one does, symmetric to the
  # implementer's `fresh` queue.
  while IFS= read -r n; do
    [ -n "$n" ] || continue
    still_ready "$n" tester:handoff \
      || { echo "[tester:#$n] no longer ready, skipping" | tee -a "$LOOP_LOG"; continue; }
    run_agent tester "#$n" "$TESTER_BUDGET_USD" "${HARNEST_SESSION_TREE:-$REPO}" "$TESTER_PROVIDER" "$TESTER_MODEL" "$TESTER_EFFORT" handoff \
      "Tickets are GitHub Issues on $TICKET_REPO; use the gh CLI to read/act on them. Your role instructions for this kind of session are in your system prompt; follow them exactly: it is a HANDOFF session for issue #$n only - not a verify, nothing to run over MCP. Do not work the standing task. Then stop.

$SERVER_NAME is running: $DEPLOYED_HEAD (as of $(ts)).
$(plugin_loaded "$PLUGIN_DIR")

The issue as of $(ts) — start from this rather than fetching it; gh is for acting on it and for anything newer:

$(issue_context "$n")" \
      "${TESTER_FLAGS[@]}"
  done < <(queue_issues tester:handoff | cut -f1)

  # owner:tester with status:needs-info: the implementer bounced a question
  # here (agents/implementer/core.md, "Needs info") - e.g. "what were the job ids of the
  # failed run and the retry". Nothing else schedules these either.
  while IFS= read -r n; do
    [ -n "$n" ] || continue
    still_ready "$n" tester:answer \
      || { echo "[tester:#$n] no longer ready, skipping" | tee -a "$LOOP_LOG"; continue; }
    run_agent tester "#$n" "$TESTER_BUDGET_USD" "${HARNEST_SESSION_TREE:-$REPO}" "$TESTER_PROVIDER" "$TESTER_MODEL" "$TESTER_EFFORT" answer \
      "Tickets are GitHub Issues on $TICKET_REPO; use the gh CLI to read/act on them. Your role instructions for this kind of session are in your system prompt; follow them exactly: it is an ANSWER session for issue #$n only - the implementer asked a question via status:needs-info. Do not work the standing task. The bible, if you need it, is \`$HARNEST_ROOT/qa-bible.md\` (an absolute path; it is not in your working directory). Then stop.

$SERVER_NAME is running: $DEPLOYED_HEAD (as of $(ts)).
$(plugin_loaded "$PLUGIN_DIR")

The issue as of $(ts) — start from this rather than fetching it; gh is for acting on it and for anything newer:

$(issue_context "$n")" \
      "${TESTER_FLAGS[@]}"
  done < <(queue_issues tester:answer | cut -f1)
  [ "$TESTER_PART" = issues ] || tester_rest
}

# The dry-round rule (TESTER_TASK_DRY_ROUNDS above). The count of dry rounds
# in a row is one number in logs/task-dry: the standing task is lem's alone,
# and harness/task_dry.py reads the same file for the R17 driver's gap.
TASK_DRY_FILE="$LOGS/task-dry"

# task_dry_factor: how many times its cadence the standing task waits now:
# 1 below TESTER_TASK_DRY_ROUNDS dry rounds, then 2, 4, ... up to
# TESTER_TASK_DRY_MAX.
task_dry_factor() {
  local dry f=1 over
  [ "$TESTER_TASK_DRY_ROUNDS" -gt 0 ] || { echo 1; return 0; }
  dry="$(cat "$TASK_DRY_FILE" 2>/dev/null || true)"
  case "$dry" in ''|*[!0-9]*) dry=0 ;; esac
  over=$((dry - TESTER_TASK_DRY_ROUNDS + 1))
  while [ "$over" -gt 0 ] && [ "$f" -lt "$TESTER_TASK_DRY_MAX" ]; do f=$((f * 2)); over=$((over - 1)); done
  [ "$f" -le "$TESTER_TASK_DRY_MAX" ] || f="$TESTER_TASK_DRY_MAX"
  echo "$f"
}

# task_suite_sum: a checksum of the suite files the task session may edit.
task_suite_sum() {
  cat "${HARNEST_SESSION_TREE:-$REPO}"/regression-suite-*.md 2>/dev/null | cksum
}

# note_task_round <suite sum before the session>
# After a standing-task session that ran to its end: a round that filed an
# issue (a `gh issue create` tool call in its rendering) or changed a suite
# file found something and clears the count; any other is a dry round.
note_task_round() {
  local dry
  [ "$TESTER_TASK_DRY_ROUNDS" -gt 0 ] || return 0
  dry="$(cat "$TASK_DRY_FILE" 2>/dev/null || true)"
  case "$dry" in ''|*[!0-9]*) dry=0 ;; esac
  if grep -Eq '^> Bash .*gh .*issue create' "$LAST_SESSION" 2>/dev/null || [ "$(task_suite_sum)" != "$1" ]; then
    [ "$dry" -lt "$TESTER_TASK_DRY_ROUNDS" ] || echo "[tester:task] found something after $dry dry round(s): the standing task is back on its cadence" | tee -a "$LOOP_LOG"
    echo 0 > "$TASK_DRY_FILE"
    return 0
  fi
  echo $((dry + 1)) > "$TASK_DRY_FILE"
  echo "[tester:task] dry round $((dry + 1)) (no issue filed, no suite case added); the standing task now runs at 1/$(task_dry_factor) of its cadence" | tee -a "$LOOP_LOG"
}

# tester_rest: the closures and standing-task half of tester_pass.
tester_rest() {
  local n
  # Closure responses (step 3) ride in the task session when one runs this
  # cycle; on the other cycles a pending closure gets a short session of its
  # own, so raising TESTER_TASK_EVERY slows discovery but not the reopen
  # window. Either way the driver's ledger is updated afterwards.
  local -a closures=()
  while IFS= read -r n; do [ -n "$n" ] && closures+=("$n"); done < <(pending_closures)

  local clist="none pending" freeze task_due=0
  [ "${#closures[@]}" -eq 0 ] || clist="$(printf '#%s ' "${closures[@]}")"
  # The loop runs the task every TESTER_TASK_EVERY cycles; a task item is due
  # now (its driver keeps the cadence) and a closures item never runs it.
  case "$TESTER_PART" in
    task) task_due=1 ;;
    all) [ $((cycle % (TESTER_TASK_EVERY * $(task_dry_factor)))) -ne 0 ] || task_due=1 ;;
  esac
  # A release freeze holds discovery too: the standing task files new issues,
  # and nothing but release-blockers moves until the release ships (R14)
  freeze="$(release_freeze)"
  if [ -n "$freeze" ] && [ "$task_due" = 1 ]; then
    freeze_hold_line "$freeze" tester:task | tee -a "$LOOP_LOG"
  fi
  # The standing task's memory (qa-bible.md) and its series' media are
  # lem's, so another server's loop never runs it; closures still do.
  local task_here=1
  if [ -n "$TARGET_SUFFIX" ] && [ "$task_due" = 1 ]; then
    echo "[tester:task] standing task: lem only (its bible and fixtures are lem's)" | tee -a "$LOOP_LOG"
    task_here=0
  fi
  if [ -z "$freeze" ] && [ "$task_here" = 1 ] && [ "$task_due" = 1 ]; then
    local suite_before
    suite_before="$(task_suite_sum)"
    run_agent tester task "$TESTER_BUDGET_USD" "${HARNEST_SESSION_TREE:-$REPO}" "$TESTER_PROVIDER" "$TESTER_MODEL" "$TESTER_EFFORT" task \
      "Tickets are GitHub Issues on $TICKET_REPO; use the gh CLI to read/act on them. Your role instructions for this kind of session are in your system prompt; follow them exactly: it is a TASK session — first respond to the wontfix/duplicate closures you own ($clist), then advance the standing task by one step, filing tickets for anything you hit. Do not re-verify fixed-pending-verify issues here; those get their own sessions. Then stop.

$(plugin_loaded "$PLUGIN_DIR")

Your bible is \`$HARNEST_ROOT/qa-bible.md\`: read and save it at that absolute path, not in your working directory, which may be a temporary suite tree that a bible kept there would not outlive." \
      "${TESTER_FLAGS[@]}"
    # Only when the session ran to its end: a closure has one chance at a
    # reopen, and a died or cut-off session may not have reached it.
    [ "$SESSION_OK" = 1 ] && mark_closures_seen ${closures[@]+"${closures[@]}"}
    [ "$SESSION_OK" != 1 ] || note_task_round "$suite_before"
    # The bible is read whole every task session: past its cap
    # (agents/tester/standing-task.md) it costs every later one
    local bible_bytes
    if [ -f "$HARNEST_ROOT/qa-bible.md" ] && bible_bytes="$(wc -c < "$HARNEST_ROOT/qa-bible.md" | tr -d ' ')" && [ "$bible_bytes" -gt 12288 ]; then
      echo "[audit] WARNING: qa-bible.md is $bible_bytes bytes, over its 12 KB (12288) cap" | tee -a "$LOOP_LOG"
    fi
  elif [ "$TESTER_PART" != task ] && [ "${#closures[@]}" -gt 0 ]; then
    local list
    list="$(printf '#%s ' "${closures[@]}")"
    run_agent tester closures "$TESTER_BUDGET_USD" "${HARNEST_SESSION_TREE:-$REPO}" "$TESTER_PROVIDER" "$TESTER_MODEL" "$TESTER_EFFORT" closures \
      "Tickets are GitHub Issues on $TICKET_REPO; use the gh CLI to read/act on them. Your role instructions for this kind of session are in your system prompt; follow them exactly: it is a CLOSURES session for ${list}only - each was closed wontfix or duplicate with owner:tester; accept, or reopen once with materially new evidence. Do not work the standing task and do not verify anything. Then stop." \
      "${TESTER_FLAGS[@]}"
    [ "$SESSION_OK" = 1 ] && mark_closures_seen "${closures[@]}"
    [ "$TESTER_PART" != all ] || echo "[tester:task] skipped this cycle (TESTER_TASK_EVERY=$TESTER_TASK_EVERY)" | tee -a "$LOOP_LOG"
  elif [ "$TESTER_PART" = all ] && [ -z "$freeze" ] && [ "$task_here" = 1 ]; then
    echo "[tester:task] skipped this cycle (TESTER_TASK_EVERY=$TESTER_TASK_EVERY)" | tee -a "$LOOP_LOG"
  fi
}

# reviewer_pass docs|arch — the read-only reviewer, one session per issue in
# its queue. docs: a fix the tester can't observe, handed off with the
# docs-review label because it changed only files neither the server nor the
# plugin serves (#420 sat with Don for want of this: the tester, correctly,
# could neither see the README nor read the diff). arch: a hand-off that
# changed dw/ or dw_mcp/ (arch_review_after), reviewed against dw's
# docs/ARCHITECTURE.md as it stands in the tree, before the tester verifies.
# The reviewer reads the merged tree, so its cwd is the plugin tree, the
# driver's detached worktree at origin/develop, refreshed just before the
# tester pass. Read-only: it can't change the tree it reviews. Setting
# sources are local only, not ISOLATION_FLAGS' project,local: the dw repo's
# checked-in .claude/settings.json allows pip install, pytest and curl, and
# under dontAsk a project allow rule would widen this allowlist.
#
# A loop that doesn't run the shared passes still reviews the issues it has
# claimed: lib/classify.jq holds those from every other loop, and leaving
# them to lem's meant they sat behind whatever lem's lead was measuring.
reviewer_pass() {
  local kind="$1" n parent what range shared=1
  shared_passes_here || shared=0
  while IFS=$'\t' read -r n parent; do
    [ -n "$n" ] || continue
    if [ "$shared" = 0 ] && ! claimed_here "$n" "$parent"; then
      echo "[reviewer:#$n] skipping: unclaimed, lem's loop runs it" | tee -a "$LOOP_LOG"; continue
    fi
    still_ready "$n" "reviewer:$kind" \
      || { echo "[reviewer:#$n] no longer ready, skipping" | tee -a "$LOOP_LOG"; continue; }
    what="a DOCS REVIEW session"
    if [ "$kind" = arch ]; then
      range="$(gh issue view "$n" --repo "$TICKET_REPO" --json comments \
        --jq '[.comments[] | select(.author.login == "'"$TICKET_OWNER"'") | .body | select(startswith("<!-- harnest:arch-review ")) | split("\n")[0] | ltrimstr("<!-- harnest:arch-review ") | rtrimstr(" -->")] | last // ""' 2>/dev/null)"
      [[ "$range" =~ ^[0-9a-f]{7,40}\ [0-9a-f]{7,40}$ ]] || range=""
      if [ -z "$range" ]; then  # no driver marker: the label was added by hand
        what="an ARCHITECTURE REVIEW session. There is no arch-review marker from the driver: the hand-off comment names the commits."
      else
        what="an ARCHITECTURE REVIEW session. The change is \`git diff ${range% *} ${range#* }\` under dw/ and dw_mcp/ (from the driver's arch-review marker); its commits that name #$n are this issue's, the rest of the range is other work:
$(agent_clone_run "$PLUGIN_TREE" git log --format='%h %s' "${range% *}..${range#* }" -- dw dw_mcp 2>/dev/null | head -30)"
      fi
    fi
    run_agent reviewer "#$n" "$REVIEWER_BUDGET_USD" "$PLUGIN_TREE" "$REVIEWER_PROVIDER" "$REVIEWER_MODEL" "$REVIEWER_EFFORT" "$kind" \
      "Tickets are GitHub Issues on $TICKET_REPO; use the gh CLI to read/act on them. Your role instructions for this kind of session are in your system prompt; follow them exactly: it is $what

It is for issue #$n only. Then stop.

Your working directory is the merged tree at origin/develop @ $(agent_clone_run "$PLUGIN_TREE" git rev-parse --short HEAD 2>/dev/null || echo unknown).

The issue as of $(ts) — start from this rather than fetching it; gh is for acting on it and for anything newer:

$(issue_context "$n")" \
      "${MCP_FLAGS[@]}" --setting-sources local --tools "$REVIEWER_TOOLS" "${REVIEWER_PERMISSION_FLAGS[@]}"
  done < <(queue_issues "reviewer:$kind" | cut -f1,2)
}

# delegate_pass — one escalation-delegate session (roadmap R19) per owner:don
# ask in the delegate:rule queue (lib/classify.jq; only with DELEGATE_IN_LOOP=1),
# on the loop running the shared passes. It reads the merged tree at
# origin/develop (PLUGIN_TREE: the driver gives each delegate item a tree of
# its own, as it does a reviewer's) and rules, amends, or passes the ask
# through to Don (agents/delegate/).
delegate_pass() {
  local n
  shared_passes_here || { echo "[delegate] skipping: lem's loop runs it" | tee -a "$LOOP_LOG"; return 0; }
  while IFS=$'\t' read -r n _; do
    [ -n "$n" ] || continue
    still_ready "$n" "delegate:rule" \
      || { echo "[delegate:#$n] no longer ready, skipping" | tee -a "$LOOP_LOG"; continue; }
    # This session's token: its ruling carries it, and the guard lets it act
    # on a ruling (lift the park, approve a plan) only when the issue's newest
    # comment holds it (guard.py delegate_ruling).
    HARNEST_DELEGATE_NONCE="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
    export HARNEST_DELEGATE_NONCE
    run_agent delegate "#$n" "$DELEGATE_BUDGET_USD" "$PLUGIN_TREE" "$DELEGATE_PROVIDER" "$DELEGATE_MODEL" "$DELEGATE_EFFORT" rule \
      "Tickets are GitHub Issues on $TICKET_REPO; use the gh CLI to read/act on them. Your role instructions for this kind of session are in your system prompt; follow them exactly: it is a RULING session for Don's ask on issue #$n only. Then stop.

You are $DELEGATE_MODEL via $DELEGATE_PROVIDER. End your ruling or pass-through comment with this line, exactly: <!-- harnest:delegate-session $HARNEST_DELEGATE_NONCE -->

Your working directory is dw at origin/develop @ $(agent_clone_run "$PLUGIN_TREE" git rev-parse --short HEAD 2>/dev/null || echo unknown).

The issue as of $(ts) — start from this rather than fetching it; gh is for acting on it and for anything newer:

$(issue_context "$n")" \
      "${ISOLATION_FLAGS[@]}" --tools "$DELEGATE_TOOLS" "${DELEGATE_PERMISSION_FLAGS[@]}"
    delegate_record "$n"
    unset HARNEST_DELEGATE_NONCE
  done < <(queue_issues "delegate:rule" | cut -f1,2)
}

# delegate_record <n> — one line in logs/delegate.jsonl for the delegate's
# comment on #n, read back from the issue: ts, issue, outcome (ruled,
# amended or passed), kinds, the comment's first line, model and the
# session's cost. The digest's Delegate rulings section reads it, and its
# override count comes from Don's `overrule:` comments. Nothing is written
# when the session posted no ruling.
delegate_record() {
  local n="$1" last cost
  last="$(gh issue view "$n" --repo "$TICKET_REPO" --json comments --jq '.comments[-1] // {}' 2>/dev/null)" || return 0
  cost="$(grep -o 'cost=\$[0-9.]*' "$LAST_SESSION" 2>/dev/null | tail -n 1 | cut -d'$' -f2)"
  printf '%s\n' "$last" | jq -c --arg n "$n" --arg repo "$TICKET_REPO" --arg model "$DELEGATE_MODEL" --arg cost "${cost:-}" '
    (.body // "" | ltrimstr(" ")) as $b
    | (if ($b | startswith("**Ruling (delegate for Don")) then (if ($b | test("(?m)^Delegate changed:")) then "amended" else "ruled" end)
       elif ($b | startswith("**Passed to Don (delegate")) then "passed" else empty end) as $o
    | {ts: .createdAt, repo: $repo, issue: ($n | tonumber), outcome: $o,
       kinds: ([$b | capture("(?m)^Kinds:\\s*(?<k>.*)$").k // "" | split(",")[] | gsub("[` ]"; "") | select(. != "")]),
       line: ($b | split("\n")[0] | gsub("\\*"; "") | .[:200]), model: $model,
       cost: (if $cost == "" then null else ($cost | tonumber) end)}' >> "$LOGS/delegate.jsonl" 2>/dev/null || true
}

# delegate_suite_requests — the suite-change requests on this repo the curator
# escalated to Don (owner:don + status:needs-approval) that the delegate rules
# on for him (R19), unless DELEGATE_IN_LOOP=0, ascending. Not one another
# login filed, one already passed through to him (delegate:passed), one he
# overruled (`overrule:`), or one his own session commented on within
# DELEGATE_QUIET_HOURS. A `harness` change never: only suite requests.
delegate_suite_requests() {
  [ "${DELEGATE_IN_LOOP:-1}" = 1 ] || return 0
  local quiet=7200 qh="${DELEGATE_QUIET_HOURS:-2}"
  case "$qh" in ''|*[!0-9]*) ;; *) quiet=$((qh * 3600)) ;; esac
  gh issue list --repo "$HARNESS_REPO" --state open --limit 100 --label suite --label owner:don --label status:needs-approval \
    --json number,labels,author,comments \
    --jq "(now - $quiet) as \$since | .[] | select(.author.login == \"$TICKET_OWNER\")
          | select([.labels[].name] | (index(\"delegate:passed\") == null) and (index(\"harness\") == null))
          | select([.comments[] | select(.author.login == \"$TICKET_OWNER\") | .body | test(\"^overrule:\"; \"i\")] | any | not)
          | select([.comments[] | select(.author.login == \"$TICKET_OWNER\")
                    | select(.body | test(\"in Don.s session|from Don.s Claude Code session\"))
                    | .createdAt | fromdateiso8601 | select(. > \$since)] | length == 0)
          | .number" 2>/dev/null \
  | sort -n | only_issues_filter
}

# delegate_suite_pass — one delegate session per delegate_suite_requests
# issue: the delegate rules on the curator's escalation as Don would, and the
# curator applies what it approves on its next pass (an open request not
# with Don is the curator's). The session reads this repo's checkout.
delegate_suite_pass() {
  local n dw_repo="$TICKET_REPO" TICKET_REPO="$HARNESS_REPO"
  shared_passes_here || { echo "[delegate] skipping: lem's loop runs it" | tee -a "$LOOP_LOG"; return 0; }
  # A suite edit mid-freeze changes what the release's gate tests: as the curator, wait for the cut.
  local freeze; freeze="$(TICKET_REPO="$dw_repo" release_freeze)"
  if [ -n "$freeze" ]; then freeze_hold_line "$freeze" delegate | tee -a "$LOOP_LOG"; return 0; fi
  local -a reqs=()
  while IFS= read -r n; do [ -n "$n" ] && reqs+=("$n"); done < <(delegate_suite_requests)
  for n in ${reqs[@]+"${reqs[@]}"}; do
    HARNEST_DELEGATE_NONCE="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
    export HARNEST_DELEGATE_NONCE
    run_agent delegate "harnest#$n" "$DELEGATE_BUDGET_USD" "$REPO" "$DELEGATE_PROVIDER" "$DELEGATE_MODEL" "$DELEGATE_EFFORT" rule \
      "Tickets for this ruling are GitHub Issues on $HARNESS_REPO (this repo); use the gh CLI with --repo $HARNESS_REPO. Your role instructions for this kind of session are in your system prompt; follow them exactly: it is a RULING session for Don's ask on suite-change request #$n only: the curator escalated it to Don, and you rule on it for him (the core's \"A harness change\": suite requests only, where the record settles them). When you rule, hand it back by removing owner:don and status:needs-approval: the curator applies what you approve on its next pass. Case history lives on $dw_repo. Then stop.

You are $DELEGATE_MODEL via $DELEGATE_PROVIDER. End your ruling or pass-through comment with this line, exactly: <!-- harnest:delegate-session $HARNEST_DELEGATE_NONCE -->

Your working directory is this repo's checkout (the suite files are regression-suite-*.md); read it, never edit it.

The request as of $(ts):

$(issue_context "$n")" \
      "${ISOLATION_FLAGS[@]}" --tools "$DELEGATE_TOOLS" "${DELEGATE_PERMISSION_FLAGS[@]}"
    delegate_record "$n"
    unset HARNEST_DELEGATE_NONCE
  done
}

# curator_requests — the open suite-change requests on this repo the curator
# rules on, ascending. Not filtered on status:needs-approval: Don hands an
# escalation back by removing owner:don, and often clears the status too.
# Any open request not with him is for the curator.
curator_requests() {
  gh issue list --repo "$HARNESS_REPO" --state open --limit 100 --label suite \
    --json number,labels,author \
    --jq ".[] | select(.author.login == \"$TICKET_OWNER\") | select([.labels[].name] | index(\"owner:don\") == null) | .number" 2>/dev/null \
  | sort -n | only_issues_filter
}

# curator_pass — one review session per suite-change request on this repo
# (an open `suite` issue not waiting on Don), then a commit
# of whatever it applied, under the curator's name and naming the request.
# In the loop, under its lock, because approvals edit the suite files: a
# regression run reads them, and the drivers commit them.
curator_pass() {
  local n freeze
  shared_passes_here || { echo "[curator] skipping: lem's loop runs it" | tee -a "$LOOP_LOG"; return 0; }
  # A suite edit mid-freeze changes what the release's regression gate
  # tests (R14; settled after the 0.5.0 cut). Requests wait for the cut.
  freeze="$(release_freeze)"
  if [ -n "$freeze" ]; then freeze_hold_line "$freeze" curator | tee -a "$LOOP_LOG"; return 0; fi
  # An item's driver runs consolidation once per poll (run-item.sh consolidation).
  [ "$HARNEST_ITEM" = 1 ] || consolidation_pass
  local -a reqs=()
  while IFS= read -r n; do [ -n "$n" ] && reqs+=("$n"); done < <(curator_requests)
  for n in ${reqs[@]+"${reqs[@]}"}; do
    run_agent curator "harnest#$n" "$CURATOR_REVIEW_BUDGET_USD" "${HARNEST_SESSION_TREE:-$REPO}" "$CURATOR_PROVIDER" "$CURATOR_MODEL" "$CURATOR_EFFORT" review \
      "This is a REVIEW session for suite-change request #$n on $HARNESS_REPO (this repo) only: your role instructions for it are in your system prompt. Case history lives on the ticket repo, $TICKET_REPO. Then stop.

The request as of $(ts):

$(TICKET_REPO="$HARNESS_REPO" issue_context "$n")" \
      "${MCP_FLAGS[@]}" "${ISOLATION_FLAGS[@]}" --tools "$CURATOR_REVIEW_TOOLS" "${CURATOR_REVIEW_PERMISSION_FLAGS[@]}"
    co_author_for "$CURATOR_PROVIDER" "$(resolved_model "curator${PROMPT_TAG:+$TARGET_SUFFIX$PROMPT_TAG}" "$CURATOR_MODEL")"
    # Only a request the ruling closed as completed was applied: its
    # removals are the approved route and are logged, not warned. Any other
    # outcome (denied, escalated, unreadable) that still changed the suite
    # is overreach, so it commits under a plain subject and still warns.
    local verdict subj="suite: curator session on $HARNESS_REPO#$n" kind=""
    verdict="$(gh issue view "$n" --repo "$HARNESS_REPO" --json state,stateReason --jq '.state + " " + .stateReason' 2>/dev/null || true)"
    [ "$verdict" = "CLOSED COMPLETED" ] && { subj="curator: applied $HARNESS_REPO#$n"; kind=curator:review; }
    if [ "$HARNEST_ITEM" = 1 ]; then
      item_land_note "$subj" "$kind"
    else
      commit_suite_changes "$subj" "$CO_AUTHOR" "$CO_AUTHOR_EMAIL" "$kind" \
        || echo "[curator] suite commit failed, continuing" | tee -a "$LOOP_LOG"
    fi
  done
}

# consolidation_pass — the curator's weekly cadence (lib/consolidation.py):
# dw's scripts/arch_report.py on the plugin tree (origin/develop), its
# change-coupling and hotspot tables compared with last week's, kept in
# logs/consolidation.json. Files at most three `consolidation` + owner:don
# issues for coupling that moved, nothing when nothing did, and fixes
# nothing. Off while develop has no arch_report.py; a failed report is
# logged and retried next cycle.
consolidation_pass() {
  local py="$SOURCE_DIR/venv/bin/python"
  [ -x "$py" ] || py=python3
  local -a wrap=()
  # at all the report and its rev-parse run as the agent, in the agent's tree
  [ "${AGENT_USERS:-0}" != all ] || wrap=(--wrap python3 -m harness.agent_clone run "$PLUGIN_TREE" --)
  PYTHONPATH="$HARNEST_ROOT" python3 "$HARNEST_LIB/consolidation.py" run --tree "$PLUGIN_TREE" --python "$py" \
    --state "$LOGS/consolidation.json" --repo "$TICKET_REPO" ${wrap[@]+"${wrap[@]}"} 2>&1 | sed 's/^/[curator:consolidation] /' | tee -a "$LOOP_LOG" || true
}

# unpark_pass — once each time dw's stabilization freeze lifts (stamped in
# logs/.unparked-stabilization, cleared while frozen): every open issue the
# freeze parked (stabilization + owner:don) gets the owner it had before the
# park back, from its label history, or stays with Don with a one-line
# comment saying why. It stays when the history has no owner to restore,
# when Don's own park (status:needs-approval) is on it, or when the park
# names a rule that outlives the freeze (the hot zone, the ratchet).
# The stamp is written only when every gh call worked: a blip leaves the
# lift to the next cycle, which skips the "left with Don" comments already
# posted for it (logs/.unparked-stabilization.told).
unpark_pass() {
  local stamp="$LOGS/.unparked-stabilization" n prev why since text report="" failed=0
  local told="$stamp.told"
  if [ "$DW_FROZEN" != 0 ]; then rm -f "$stamp" "$told"; return 0; fi
  [ ! -e "$stamp" ] || return 0
  shared_passes_here || return 0
  local -a parked=()
  while IFS= read -r n; do [ -n "$n" ] && parked+=("$n"); done < <(
    gh issue list --repo "$TICKET_REPO" --state open --label stabilization --label owner:don --limit 100 \
      --json number --jq '.[].number' || echo FAILED)
  case " ${parked[*]-} " in *" FAILED "*) echo "[lead:unpark] could not list stabilization issues; next cycle" | tee -a "$LOOP_LOG"; return 0 ;; esac
  for n in ${parked[@]+"${parked[@]}"}; do
    # When the park landed (the latest stabilization label), and the owner
    # removed at or before that moment: one gh edit moved both.
    since="$(gh api --paginate "repos/$TICKET_REPO/issues/$n/events" \
      --jq '.[] | select(.event == "labeled" and .label.name == "stabilization") | .created_at' 2>/dev/null | tail -1)"
    prev="$(gh api --paginate "repos/$TICKET_REPO/issues/$n/events" \
      --jq '.[] | select(.event == "unlabeled" and (.label.name | startswith("owner:")) and .label.name != "owner:don") | "\(.created_at)\t\(.label.name)"' 2>/dev/null \
      | awk -F'\t' -v t="$since" 't == "" || $1 <= t { p = $2 } END { print p }')"
    text="$(gh issue view "$n" --repo "$TICKET_REPO" --json labels,comments 2>/dev/null \
      | jq -r --arg t "$since" '([.labels[].name] | join(",")) + "\n" + ([.comments[] | select(.createdAt >= $t) | .body] | join("\n"))' 2>/dev/null)"
    why=""
    if [ -z "$prev" ]; then why="its label history has no owner from before the park to restore"
    elif printf '%s' "$text" | head -1 | grep -q 'status:needs-approval'; then why="it also carries status:needs-approval, your park"
    elif printf '%s' "$text" | grep -qiE 'hot[- ]zone'; then why="it was parked by the hot-zone rule, which outlives the freeze"
    elif printf '%s' "$text" | grep -qiE 'ratchet|arch_metrics|[a-z_]+: [0-9]+ -> [0-9]+'; then why="it was parked by the architecture ratchet, which outlives the freeze (arch-approved and a baseline.json raise waive it)"
    fi
    if [ -z "$why" ]; then
      gh issue edit "$n" --repo "$TICKET_REPO" --remove-label owner:don --remove-label stabilization --add-label "$prev" >/dev/null \
        && gh issue comment "$n" --repo "$TICKET_REPO" --body "Unparked by the loop driver: dw's stabilization freeze has lifted (\`docs/stabilization/FREEZE\` left \`develop\`), so this goes back to \`$prev\`, its owner before the park." >/dev/null \
        && report="$report #$n->$prev" || { report="$report #$n:gh-failed"; failed=1; }
      snapshot_invalidate
    elif grep -qx "$n" "$told" 2>/dev/null; then
      report="$report #$n:left(already said)"
    else
      gh issue comment "$n" --repo "$TICKET_REPO" --body "Left with Don after dw's stabilization freeze lifted: $why." >/dev/null \
        && { report="$report #$n:left($why)"; echo "$n" >> "$told"; } || { report="$report #$n:gh-failed"; failed=1; }
    fi
  done
  if [ "$failed" = 0 ]; then
    echo "[lead:unpark] freeze lifted; stabilization issues:${report:- none}" | tee -a "$LOOP_LOG"
    date > "$stamp"
    rm -f "$told"
  else
    echo "[lead:unpark] freeze lifted; stabilization issues:$report; a gh call failed, so the next cycle tries again" | tee -a "$LOOP_LOG"
  fi
}

# nightly_regression_pass: run-regression.sh once a day (REGRESSION_NIGHTLY_AT),
# under this loop's lock. Held during a release freeze: the gate is that run.
nightly_regression_pass() {
  [ -n "$REGRESSION_NIGHTLY_AT" ] || return 0
  local stamp="$LOGS/.nightly-regression$TARGET_SUFFIX" today freeze rc=0
  today="$(date +%F)"
  [ "$((10#$(date +%H)))" -ge "$REGRESSION_NIGHTLY_AT" ] || return 0
  [ "$(cat "$stamp" 2>/dev/null || true)" != "$today" ] || return 0
  ! day_budget_reached || return 0   # not stamped: it runs once the budget allows
  freeze="$(release_freeze)"
  if [ -n "$freeze" ]; then freeze_hold_line "$freeze" nightly | tee -a "$LOOP_LOG"; return 0; fi
  echo "$today" > "$stamp"
  echo "[nightly] run-regression.sh $REGRESSION_NIGHTLY_LEVEL (log logs/nightly-regression$TARGET_SUFFIX.log)" | tee -a "$LOOP_LOG"
  # Prefix assignments, not env(1), and run_child_driver: as in features_pass.
  # shellcheck disable=SC2086  # a level and an optional suite file
  HARNEST_HELD_LOCK="$$ run-loop" DW_TARGET="$DW_TARGET" TICKET_REPO="$TICKET_REPO" TICKET_OWNER="$TICKET_OWNER" \
    SOURCE_DIR="$SOURCE_DIR" PLUGIN_TREE="$PLUGIN_TREE" PROVIDER="$PROVIDER" DW_URL="$DW_URL" DW_TOKEN="$DW_TOKEN" \
    FALLBACK_MODEL="$FALLBACK_MODEL" AUTOCOMPACT_TOKENS="$AUTOCOMPACT_TOKENS" \
    run_child_driver "$REPO/run-regression.sh" $REGRESSION_NIGHTLY_LEVEL >> "$LOGS/nightly-regression$TARGET_SUFFIX.log" 2>&1 || rc=$?
  echo "[nightly] done (exit $rc); what it filed is on the board" | tee -a "$LOOP_LOG"
}

# shared_passes_here: whether this loop runs the server-free passes
# (SHARED_PASSES above).
shared_passes_here() {
  case "$SHARED_PASSES" in 1) return 0 ;; 0) return 1 ;; esac
  [ "$DW_TARGET" = lem ] || ! lem_loop_running
}

# claimed_here <n> [parent]: whether the issue, or its parent (a stage reads
# its feature's claim), carries this loop's target:<loop> label. False when
# gh fails: the issue is then left for the loop that runs the shared passes.
claimed_here() {
  local i
  for i in "$1" "${2:-}"; do
    case "$i" in ''|-) continue ;; esac
    gh issue view "$i" --repo "$TICKET_REPO" --json labels --jq '.labels[].name' 2>/dev/null \
      | grep -qx "target:$DW_TARGET" && return 0
  done
  return 1
}

# stranded_here: the stranded issues (lib/classify.jq) this loop's triage
# unstrands, one per line: number, reason, tab-separated. A claimed one is
# the claiming loop's (lem's when both claim it, as in classify.jq); an
# unclaimed one is the loop running the shared passes', so two loops never
# unstrand the same issue. An issue gh can't read is left for next cycle.
stranded_here() {
  local n parent reason claims holder
  while IFS=$'\t' read -r n parent reason; do
    [ -n "$n" ] || continue
    claims="$(gh issue view "$n" --repo "$TICKET_REPO" --json labels \
      --jq '[.labels[].name | select(startswith("target:")) | ltrimstr("target:")] | join(" ")' 2>/dev/null)" || continue
    if [ -z "$claims" ]; then
      shared_passes_here || continue
    else
      case " $claims " in *" lem "*) holder=lem ;; *) holder="${claims%% *}" ;; esac
      [ "$holder" = "$DW_TARGET" ] || continue
    fi
    printf '%s\t%s\n' "$n" "$reason"
  done < <(queue_issues stranded)
}

# One line per open issue: #NN  status-labels  owner-label  title. The title
# is marked "[<loop>] " with the loop that holds the issue (its own target:
# claim, else its parent's, lem's when both claim it, as in lib/classify.jq)
# and "(parked) " on a parked issue; the dashboard's loop chart reads both.
# Prints nothing when gh fails: the board is a report, never a reason to stop.
status_board() {
  gh issue list --repo "$TICKET_REPO" --state open --limit 200 \
    --json number,title,labels,parent \
    --jq '(map({key: (.number|tostring), value: [.labels[].name | select(startswith("target:")) | ltrimstr("target:")]})
        | from_entries) as $claims
      | .[] | . as $i
      | (($claims[$i.number|tostring] // []) | if length > 0 then . else ($claims[($i.parent.number // 0)|tostring] // []) end) as $t
      | [
      ("#" + (.number|tostring)),
      (([.labels[].name | select(startswith("status:"))]) + ["open"])[0],
      (([.labels[].name | select(startswith("owner:"))]) + ["unowned"])[0],
      ((if $t == [] then "" elif ($t | index("lem")) then "[lem] " else "[" + $t[0] + "] " end)
        + (if any(.labels[]; .name == "parked") then "(parked) " else "" end) + .title)
    ] | @tsv' \
  | awk -F'\t' '{printf "  %-5s %-24s %-18s %s\n", $1, $2, $3, $4}' || true
}

# stranded_board
# The issues lib/classify.jq marks stranded: no queue selects them, so no
# session will ever run them. status_board shows only their labels, which
# can look like a queued ticket (an owner:lead issue with no feature or idea
# label read as the lead's next job for hours, #613), so the cycle's board
# names them and why. Silent when the board can't be read.
stranded_board() {
  { classify_issues 2>/dev/null || true; } \
    | awk -F'\t' '$2 == "stranded" { printf "  STRANDED #%s: %s\n", $1, $4 }'
  return 0
}

# drain_left — what is left for this loop at a cycle boundary:
#   work     a pass of this loop's has something to run: an issue in an
#            agent queue (one a pass here would skip, like another loop's
#            design or reviews, doesn't count), a stranded or outside
#            issue, a closure to answer, or a suite request for the curator
#   away     an issue this loop claimed (target:<loop> on it or its
#            parent) waits on another: a feature whose stage went to lem's
#            tester comes back here for its close-out, and only this loop
#            runs it (dw#1095 sat unclosed on 2026-11-01 after mini-ai drained)
#   don      the rest is with Don for a decision
#   done     only deferred issues are left (lib/classify.jq: parked, or
#            parked by dw's freeze), or unclaimed ones that wait on another
#   unknown  the board can't be read
# DRAIN=1 exits on done; on away and don the idle sleep backs off (idle_wait).
drain_left() {
  local rows n q parent mine shared=1 design=1
  rows="$(classify_issues)" || { echo unknown; return 0; }
  shared_passes_here || shared=0
  { [ "$LEAD_DESIGN_IN_LOOP" = 1 ] && [ "$DW_FROZEN" = 0 ]; } || design=0
  while IFS=$'\t' read -r n q parent _; do
    case "$q" in implementer:*|tester:*|lead:*|reviewer:*|delegate:*|stranded|external) ;; *) continue ;; esac
    case "$q" in lead:design|lead:decompose) [ "$design" = 1 ] || continue ;; esac
    case "$q" in delegate:*) [ "$shared" = 1 ] || continue ;; esac
    case "$q" in lead:design|lead:decompose|reviewer:*)
      [ "$shared" = 1 ] || claimed_here "$n" "$parent" || continue ;;
    esac
    echo work; return 0
  done < <(printf '%s\n' "$rows" | only_issues_filter)
  [ -z "$(pending_closures)" ] || { echo work; return 0; }
  if [ "$shared" = 1 ] && [ -z "$(release_freeze)" ] && [ -n "$(curator_requests)" ]; then echo work; return 0; fi
  if [ "$shared" = 1 ] && [ -z "$(release_freeze)" ] && [ -n "$(delegate_suite_requests)" ]; then echo work; return 0; fi
  mine="$(issue_snapshot | jq -r --arg t "target:$DW_TARGET" '
    (.issues | map({key: (.number | tostring), value: [.labels[].name]}) | from_entries) as $l
    | .issues[] | ($l[(.parent.number // 0) | tostring] // []) as $pl
    | select(($l[.number | tostring] | if any(startswith("target:")) then . else . + $pl end) | any(. == $t))
    | .number')" || { echo unknown; return 0; }
  if printf '%s\n' "$rows" | awk -F'\t' -v mine=" $(echo $mine) " '$2 == "wait" && index(mine, " " $1 " ") { f = 1 } END { exit !f }'; then
    echo away; return 0
  fi
  if printf '%s\n' "$rows" | only_issues_filter \
       | awk -F'\t' '$2 == "don" && index($4, "deferred") != 1 { f = 1 } END { exit !f }'; then
    echo don
  else
    echo "done"
  fi
}

# idle_wait <secs> <board>
# Sleeps up to <secs>, looking at the board every SLEEP_SECS and returning
# early once it differs from <board>: Don handing an issue back ends a long
# backoff at the next look, not at its end. An unreadable board (empty) is
# not a change.
idle_wait() {
  local left="$1" board="$2" step now
  while [ "$left" -gt 0 ]; do
    step="$SLEEP_SECS"
    { [ "$step" -gt 0 ] && [ "$step" -lt "$left" ]; } || step="$left"
    sleep "$step"
    left=$((left - step))
    [ "$left" -gt 0 ] || break
    now="$(status_board)"
    if [ -n "$now" ] && [ "$now" != "$board" ]; then
      echo "tickets changed while idle, starting next cycle now" | tee -a "$LOOP_LOG"
      break
    fi
  done
  return 0
}

# day_budget_hold
# At a cycle boundary with DAY_BUDGET_USD spent: waits for the local day to
# turn, a SLEEP_SECS at a time, and says so once. Returns 1 under DRAIN=1,
# where the loop exits instead of waiting, and when a stop-after-cycle flag
# appears: a held loop is at a cycle boundary, so it stops there (consumed).
day_budget_hold() {
  local said=0 step="$SLEEP_SECS"
  [ "$step" -gt 0 ] || step=60
  while day_budget_reached; do
    if [ "$DRAIN" = 1 ]; then
      echo "[loop] day budget reached (\$$(spend_today) of DAY_BUDGET_USD=\$$DAY_BUDGET_USD today); drain: exiting" | tee -a "$LOOP_LOG"
      return 1
    fi
    if [ -e "$LOGS/stop-after-cycle$TARGET_SUFFIX" ]; then
      rm -f "$LOGS/stop-after-cycle$TARGET_SUFFIX"
      echo "stop-after-cycle found, exiting (held by the day budget)." | tee -a "$LOOP_LOG"
      return 1
    fi
    [ "$said" = 1 ] || echo "[loop] day budget reached (\$$(spend_today) of DAY_BUDGET_USD=\$$DAY_BUDGET_USD today): no session starts before midnight" | tee -a "$LOOP_LOG"
    said=1
    sleep "$step"
  done
  [ "$said" = 0 ] || echo "[loop] day budget: a new day, starting again" | tee -a "$LOOP_LOG"
  return 0
}

# step <name> <command...>
# Runs one top-level step of a cycle. A failure is logged and the cycle goes
# on: this driver runs forever, and one GitHub or network blip must not
# stop it. (Inside a step, set -e is off, as it is for any command on the
# left of ||, so a step keeps going past a failed command too. Each step is
# a pass over independent issues, so that is what's wanted.)
step() {
  local name="$1"; shift
  "$@" || echo "[loop] WARNING: $name failed (exit $?); continuing the cycle" | tee -a "$LOOP_LOG"
}

# main: the cycle loop. In a function, and called with `exit` on the same
# line, so bash has parsed the whole of it before it runs, and editing this
# file while the loop is live can't make bash resume at a stale byte offset.
# An edit takes effect at the next start.
main() {
cycle=0
backoff="$SLEEP_SECS"   # the next idle sleep while only Don's decisions are left
while true; do
  cycle=$((cycle + 1))
  day_budget_hold || break
  step park_external_issues park_external_issues
  before="$(status_board)"
  DEPLOYED_HEAD="$(deployed_head)"
  echo "[loop] $SERVER_NAME is running: $DEPLOYED_HEAD" | tee -a "$LOOP_LOG"
  # dw's stabilization freeze (lib/freeze.py): features_pass and lead_pass
  # hold new work; guard.py refuses new surface at hand-off and push. When
  # it lifts, unpark_pass hands back what it parked, once.
  if dw_frozen; then DW_FROZEN=1; echo "[loop] dw stabilization freeze: docs/stabilization/FREEZE is on develop" | tee -a "$LOOP_LOG"
  else DW_FROZEN=0; fi
  step unpark_pass unpark_pass

  step features_pass features_pass
  step implementer_pass implementer_pass
  step lead_pass lead_pass
  # Refresh after the implementer's and lead's deploys: the tester must be told what it
  # is actually verifying against, not what the server ran when the cycle began.
  DEPLOYED_HEAD="$(deployed_head)"
  echo "[loop] $SERVER_NAME is running: $DEPLOYED_HEAD (after implementer pass)" | tee -a "$LOOP_LOG"
  step check_target_on_develop check_target_on_develop
  # Same commit as lem, for the plugin: pick up this cycle's merged skill fixes.
  if plugin_at="$(refresh_plugin_tree "$SOURCE_DIR" "$PLUGIN_TREE")"; then
    echo "[loop] tester plugin tree: origin/develop @ $plugin_at" | tee -a "$LOOP_LOG"
  else
    echo "[loop] WARNING: could not refresh the plugin tree; the tester loads the previous one" | tee -a "$LOOP_LOG"
  fi
  # Before the tester: a hand-off that changed dw/ or dw_mcp/ is reviewed
  # against dw's map first, so a bounce costs no GPU verify.
  step arch_review_pass reviewer_pass arch
  step tester_pass tester_pass
  # After the tester: a verify that finds a docs-only fix it can't observe
  # reroutes it here (docs-review), and it is reviewed the same cycle.
  step reviewer_pass reviewer_pass docs

  # The tester is the only agent in this loop that edits the regression suite
  # files (it adds a case once it has verified it over MCP; the implementer
  # only proposes one in a hand-off comment). Commit whatever it added this
  # cycle under its own identity, so the trailer names the model that wrote
  # the case. A no-op when the suite files are clean.
  co_author_for "$TESTER_PROVIDER" "$(resolved_model tester "$TESTER_MODEL")"
  commit_suite_changes "regression: tester added case (cycle $cycle)" "$CO_AUTHOR" "$CO_AUTHOR_EMAIL" \
    || echo "[tester] suite commit failed, continuing" | tee -a "$LOOP_LOG"
  step curator_pass curator_pass

  { echo "--- $(ts) cycle $cycle tickets, $DW_TARGET ---"; status_board; stranded_board
    freeze="$(release_freeze)"; [ -z "$freeze" ] || { [ "$freeze" = UNKNOWN ] && echo "  board unreadable: a release freeze is possible" || echo "  release freeze $freeze: only release-blocker issues move"; }
    drafts="$(gh api "repos/$TICKET_REPO/security-advisories?state=draft&per_page=100" --jq length 2>/dev/null || true)"
    [ "${drafts:-0}" = 0 ] || echo "  $drafts private security finding(s) in draft advisories: ./scripts/file-advisory.sh --list"
  } | tee -a "$LOOP_LOG"
  step nightly_regression_pass nightly_regression_pass

  if [ "$MAX_CYCLES" -gt 0 ] && [ "$cycle" -ge "$MAX_CYCLES" ]; then
    echo "Reached MAX_CYCLES=$MAX_CYCLES, exiting." | tee -a "$LOOP_LOG"
    break
  fi
  # A clean stop at the next cycle boundary, for a release freeze: every
  # session this cycle started has finished and been audited, and nothing of
  # the next has begun. Consumed, so a restart doesn't stop at once (R14;
  # the 0.4.0 freeze was a hand-rolled watcher on the board line).
  if [ -e "$LOGS/stop-after-cycle$TARGET_SUFFIX" ]; then
    rm -f "$LOGS/stop-after-cycle$TARGET_SUFFIX"
    echo "stop-after-cycle found, exiting after cycle $cycle." | tee -a "$LOOP_LOG"
    break
  fi

  left=""
  if [ "$DRAIN" = 1 ]; then
    left="$(drain_left)"
    if [ "$left" = "done" ]; then
      echo "drain: nothing left but deferred issues, exiting after cycle $cycle." | tee -a "$LOOP_LOG"
      break
    fi
  fi

  if [ "$(status_board)" != "$before" ]; then
    backoff="$SLEEP_SECS"
    echo "tickets changed this cycle, starting next cycle now" | tee -a "$LOOP_LOG"
  else
    [ -n "$left" ] || left="$(drain_left)"
    if [ "$left" = don ] || [ "$left" = away ]; then
      if [ "$left" = don ]; then
        echo "idle, only Don's decisions left: sleeping up to ${backoff}s (backoff, max ${SLEEP_MAX_SECS}s)" | tee -a "$LOOP_LOG"
      else
        echo "idle, an issue claimed here waits on another loop: sleeping up to ${backoff}s (backoff, max ${SLEEP_MAX_SECS}s)" | tee -a "$LOOP_LOG"
      fi
      idle_wait "$backoff" "$before"
      backoff=$((backoff * 2)); [ "$backoff" -le "$SLEEP_MAX_SECS" ] || backoff="$SLEEP_MAX_SECS"
    else
      backoff="$SLEEP_SECS"
      echo "idle, sleeping ${SLEEP_SECS}s" | tee -a "$LOOP_LOG"
      sleep "$SLEEP_SECS"
    fi
  fi
done
}

# --- item mode (lib/run-item.sh)

# item_init: what main sets per cycle, for one item. DEPLOYED_HEAD and
# HARNEST_DW_FROZEN (0 or 1) come from the driver, which reads them once per
# poll; each is asked of the server or of develop only when it is not set.
item_init() {
  cycle=item
  DEPLOYED_HEAD="${DEPLOYED_HEAD:-$(deployed_head)}"
  case "${HARNEST_DW_FROZEN:-}" in
    0|1) DW_FROZEN="$HARNEST_DW_FROZEN" ;;
    *) if dw_frozen; then DW_FROZEN=1; else DW_FROZEN=0; fi ;;
  esac
  rm -f "$LAST_SESSION.land"
  : > "$LAST_SESSION"   # an item that runs no session leaves it empty, not the slot's last session
}

# item_land_note <msg> [kind]
# Instead of a suite commit: what the driver passes suite_tree.land for this
# item's session, as JSON in <last-session>.land: the commit message, the
# session kind (curator:review logs an approved removal) and the co-author
# (co_author_for, set by the caller).
item_land_note() {
  jq -n --arg msg "$1" --arg kind "${2:-}" --arg name "$CO_AUTHOR" --arg email "$CO_AUTHOR_EMAIL" \
    '{msg: $msg, kind: $kind, name: $name, email: $email}' > "$LAST_SESSION.land"
}

# park_issue <n> <reason>
# Parks #n with Don for an environment problem the driver hit (run-item.sh
# park; the scheduler's second failed deploy): its owner becomes owner:don,
# plus status:needs-approval, its other labels stay, and a comment says why
# and how to hand it back. Returns 1 when gh fails.
park_issue() {
  local n="$1" reason="$2" owner back
  owner="$(gh issue view "$n" --repo "$TICKET_REPO" --json labels --jq '[.labels[].name | select(startswith("owner:"))] | first // ""' 2>/dev/null)" || return 1
  local -a swap=()
  [ -z "$owner" ] || [ "$owner" = owner:don ] || swap=(--remove-label "$owner")
  back="${owner:-the owner it had}"
  echo "[loop:#$n] parking with owner:don: $reason" | tee -a "$LOOP_LOG"
  gh issue edit "$n" --repo "$TICKET_REPO" ${swap[@]+"${swap[@]}"} --add-label owner:don --add-label status:needs-approval >/dev/null \
    && gh issue comment "$n" --repo "$TICKET_REPO" --body "Parked by the loop driver: $reason.

**Decision for Don:** fix what the driver hit, then hand this back with \`$back\` and without \`status:needs-approval\`.
**Kind:** environment   **Default:** it waits here   **If otherwise:** close it   **Reversible:** yes" >/dev/null \
    || { echo "[loop:#$n] could not park (gh failed)" | tee -a "$LOOP_LOG"; snapshot_invalidate; return 1; }
  snapshot_invalidate
}

[ "$HARNEST_ITEM" = 1 ] || { main "$@"; exit; }

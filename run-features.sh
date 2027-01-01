#!/usr/bin/env bash
# The feature lead's design and decompose sessions by hand (roadmap R11): the
# R17 loop driver with only those two queues, each ready issue once
# (harness/drivers/loop.py, "lockless" mode). It takes no server lock and
# leaves the live loop's deploys, housekeeping, stop flags and state.json
# alone, so it runs beside a loop; logs/.lead-session.<n> (harness/passes/lead.py)
# keeps the two off one issue, and it designs in a lead
# tree of its own per lead slot (LEAD_TREE plus -hand-s<N>).
#
#   ./run-features.sh                       # every feature waiting on the lead
#   ONLY_ISSUES=378 ./run-features.sh       # just these
#   DW_TARGET=mini-ai ./run-features.sh     # the Mac's
#   AGENT_USERS=0 ./run-features.sh         # as you; unset, in the loop's checkout, takes the loop's own
#   LEAD_MODEL=claude-opus-5-6 LEAD_EFFORT=high ./run-features.sh
#   tail -f logs/loop.log                   # prefixed [lead:#378] / [lead:#378 decompose]
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
# R18: in the loop's checkout, run as the loop's sessions do (harness/agent_user.py recorded_mode).
# Not through providers.sh, whose exports the Python driver does not want
if [ -z "${AGENT_USERS:-}" ]; then
  recorded="$(python3 -m harness.agent_user recorded "$PWD")" || exit 1
  if [ -n "$recorded" ]; then
    export AGENT_USERS="$recorded"
    echo "AGENT_USERS=$AGENT_USERS, as the loop runs" >&2
  fi
fi
exec python3 -m harness.drivers.loop --servers "${DW_TARGET:-lem}" --only lead:design,lead:decompose --once "$@"

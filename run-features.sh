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
#   AGENT_USERS=all ./run-features.sh       # as the agent users; unset is 0, whatever the loop runs at
#   LEAD_MODEL=claude-opus-5-6 LEAD_EFFORT=high ./run-features.sh
#   tail -f logs/loop.log                   # prefixed [lead:#378] / [lead:#378 decompose]
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
exec python3 -m harness.drivers.loop --servers "${DW_TARGET:-lem}" --only lead:design,lead:decompose --once "$@"

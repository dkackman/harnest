#!/usr/bin/env bash
# Runs every tests/test-*.sh. Offline: gh, ssh and claude are stubbed where
# a test needs them, and nothing touches GitHub, lem or the account.
#
#   tests/run.sh              # all, TEST_JOBS files at once (default 4)
#   tests/run.sh guard        # only test-guard.sh
#   TEST_JOBS=1 tests/run.sh  # one at a time, output as it comes
#
# In parallel each file's output goes to its own log; the summary lines print in
# file order at the end, and a failed file's whole log with them. Files run side
# by side must not share machine-wide names: each stub that a test finds with
# pgrep/pkill sleeps its own number (sleep 30.3, 30.4, 30.7, 30.8, ...), and
# temp files carry $$ or live under the file's own $T.
set -u
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
jobs="${TEST_JOBS:-4}"
failed=0

if [ "$jobs" -le 1 ]; then
  for t in "$here"/test-${1:-*}.sh; do
    bash "$t" || failed=$((failed + 1))
  done
else
  out="$(mktemp -d)"
  trap 'rm -rf "$out"' EXIT
  # the slowest first, so the long ones are not left running alone at the end
  slow="drivers guard ui-check python loop-py ratchet handoff-gate ui-ratchet"
  {
    for s in $slow; do [ -e "$here/test-$s.sh" ] && echo "$here/test-$s.sh"; done
    for t in "$here"/test-${1:-*}.sh; do echo "$t"; done
  } | awk '!seen[$0]++' | while read -r t; do
    case "$(basename "$t")" in test-${1:-*}.sh) echo "$t" ;; esac
  done | xargs -P "$jobs" -I{} bash -c 'n="$(basename "$1" .sh)"; bash "$1" > "$2/$n.log" 2>&1; echo $? > "$2/$n.rc"' _ {} "$out"
  for t in "$here"/test-${1:-*}.sh; do
    n="$(basename "$t" .sh)"
    rc="$(cat "$out/$n.rc" 2>/dev/null || echo 1)"
    if [ "$rc" = 0 ]; then
      tail -n 1 "$out/$n.log"
    else
      failed=$((failed + 1))
      echo "=== $n.sh (exit $rc) ==="
      cat "$out/$n.log"
    fi
  done
fi
[ "$failed" -eq 0 ] && echo "all test files passed" || { echo "$failed test file(s) failed"; exit 1; }

#!/usr/bin/env bash
# scripts/loop.zsh's AGENT_USERS rule (harnest#460, #453), offline: a copy of the
# launcher in a fake AGENT_ROOT checkout and in a working clone, and a stub
# python3 that stands in for the driver (it records its environment and
# sleeps) and for the dashboard (it exits). Nothing real is started or stopped.
. "$(dirname "$0")/lib.sh"
base="$(cd "$T" && pwd -P)"   # loop.zsh resolves its own path, so compare resolved ones
live="$base/root/harnest"
clone="$base/clone"
for d in "$live" "$clone"; do
  mkdir -p "$d/scripts" "$d/logs/loop"
  cp "$HARNEST/scripts/loop.zsh" "$d/scripts/loop.zsh"
done
# the driver stub: its command line still reads "python3 -m harness.drivers.loop",
# which is what loop.zsh looks for; it sleeps its own number (tests/run.sh)
cat > "$T/bin/python3" <<EOF
#!/usr/bin/env bash
case "\$*" in
  *"-m harness.drivers.loop"*)
    echo "\$\$ AGENT_USERS=\${AGENT_USERS-unset} LOOP_PUSH_MAIN=\${LOOP_PUSH_MAIN-unset} TESTER_MODEL=\${TESTER_MODEL-unset} LEAD_MODEL=\${LEAD_MODEL-unset} LOOP_CODE_SLOTS=\${LOOP_CODE_SLOTS-unset} DAY_BUDGET_USD=\${DAY_BUDGET_USD-unset} LOOP_LEAD_SLOTS=\${LOOP_LEAD_SLOTS-unset} LOOP_FREE_SLOTS=\${LOOP_FREE_SLOTS-unset}" >> "$T/driver-env"
    sleep 30.46 ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$T/bin/python3"
stop_stubs() { pkill -f 'sleep 30\.46' 2>/dev/null; pkill -f "$T/bin/python3" 2>/dev/null; sleep 0.3; : > "$T/driver-env"; }
trap 'stop_stubs; rm -rf "$T"' EXIT
: > "$T/driver-env"
run() { (cd "$base" && env -u AGENT_USERS -u TESTER_MODEL -u LEAD_MODEL AGENT_ROOT="$base/root" DASHBOARD_PORT=1 "$@") 2>&1; }

out="$(run "$live/scripts/loop.zsh" start)"; rc=$?
eq  "live checkout: start with AGENT_USERS unset starts" 0 $rc
has "  at consumer, the live default" "AGENT_USERS=consumer" "$(printf '%s\n' "$out" | grep '^started:')"
has "  the driver gets it, and pushes main" "AGENT_USERS=consumer LOOP_PUSH_MAIN=1" "$(cat "$T/driver-env")"
stop_stubs

out="$(run AGENT_USERS= "$live/scripts/loop.zsh" start)"; rc=$?
eq  "live checkout: an empty AGENT_USERS starts at consumer too" 0 $rc
has "  the driver gets consumer" "AGENT_USERS=consumer" "$(cat "$T/driver-env")"
stop_stubs

out="$(run AGENT_USERS=consumer "$live/scripts/loop.zsh" start)"; rc=$?
eq  "live checkout: AGENT_USERS=consumer starts" 0 $rc
has "  the started line names it" "AGENT_USERS=consumer" "$(printf '%s\n' "$out" | grep '^started:')"
has "  the driver gets it, and pushes main" "AGENT_USERS=consumer LOOP_PUSH_MAIN=1" "$(cat "$T/driver-env")"

pid="$(cut -d' ' -f1 "$T/driver-env")"
printf '{"status":"running","agent_users":"consumer","servers":{}}\n' > "$live/logs/loop/state.json"
has "status: shows the driver's AGENT_USERS" "AGENT_USERS=consumer" "$(run "$live/scripts/loop.zsh" status)"

out="$(run "$live/scripts/loop.zsh" restart)"; rc=$?
eq  "live checkout: restart with AGENT_USERS unset restarts" 0 $rc
ok  "  the old driver is gone" bash -c "! kill -0 $pid 2>/dev/null"
has "  the new one runs at consumer" "AGENT_USERS=consumer" "$(printf '%s\n' "$out" | grep '^started:')"
stop_stubs

out="$(run AGENT_USERS=0 "$live/scripts/loop.zsh" start)"; rc=$?
eq  "live checkout: AGENT_USERS=0 (the rollback, said outright) starts" 0 $rc
has "  the started line names it" "AGENT_USERS=0" "$(printf '%s\n' "$out" | grep '^started:')"
has "  the driver gets it" "AGENT_USERS=0 LOOP_PUSH_MAIN=1" "$(cat "$T/driver-env")"
stop_stubs

out="$(run "$clone/scripts/loop.zsh" start)"; rc=$?
eq  "working clone: start with AGENT_USERS unset still starts" 0 $rc
has "  at the default, 0" "AGENT_USERS=0" "$(printf '%s\n' "$out" | grep '^started:')"
has "  the driver sees it unset, and does not push" "AGENT_USERS=unset LOOP_PUSH_MAIN=0" "$(cat "$T/driver-env")"
stop_stubs

# harnest#432/#453: the live checkout remembers the last start's settings (logs/loop.settings)
sf="$live/logs/loop.settings"
run "$live/scripts/loop.zsh" forget >/dev/null
out="$(run AGENT_USERS=all LOOP_CODE_SLOTS=4 DAY_BUDGET_USD=60.50 LOOP_LEAD_SLOTS=3 LOOP_FREE_SLOTS=9 TESTER_MODEL=claude-fable-5-2 LEAD_MODEL=claude-opus-5-5 "$live/scripts/loop.zsh" start)"; rc=$?
eq  "settings: a start with them starts" 0 $rc
has "  they are remembered" "AGENT_USERS=all" "$(cat "$sf" 2>/dev/null)"
has "  the models too" "TESTER_MODEL=claude-fable-5-2" "$(cat "$sf" 2>/dev/null)"
has "  and the code slots" "LOOP_CODE_SLOTS=4" "$(cat "$sf" 2>/dev/null)"
has "  the start says so" "remembered for the next start" "$out"
stop_stubs

out="$(run "$live/scripts/loop.zsh" start)"; rc=$?
eq  "settings: a bare start starts" 0 $rc
has "  the driver gets the remembered ones" "AGENT_USERS=all LOOP_PUSH_MAIN=1 TESTER_MODEL=claude-fable-5-2 LEAD_MODEL=claude-opus-5-5" "$(cat "$T/driver-env")"
has "  the code slots, budget and other slots with them" "LOOP_CODE_SLOTS=4 DAY_BUDGET_USD=60.50 LOOP_LEAD_SLOTS=3 LOOP_FREE_SLOTS=9" "$(cat "$T/driver-env")"
has "  and the start names where they came from" "settings: from logs/loop.settings" "$out"
has "  the started line names all" "AGENT_USERS=all" "$(printf '%s\n' "$out" | grep '^started:')"
printf '{"status":"running","agent_users":"all","servers":{}}\n' > "$live/logs/loop/state.json"
has "  status shows the remembered settings" "TESTER_MODEL=claude-fable-5-2" "$(run "$live/scripts/loop.zsh" status)"

out="$(run AGENT_USERS=consumer "$live/scripts/loop.zsh" restart)"; rc=$?
eq  "settings: a restart with one set restarts" 0 $rc
has "  the set one wins, the rest are kept" "AGENT_USERS=consumer LOOP_PUSH_MAIN=1 TESTER_MODEL=claude-fable-5-2" "$(cat "$T/driver-env")"
has "  and the new value is remembered" "AGENT_USERS=consumer" "$(cat "$sf")"
stop_stubs

out="$(run TESTER_MODEL= "$live/scripts/loop.zsh" start)"; rc=$?
eq  "settings: an empty one starts" 0 $rc
has "  the driver gets it empty, not the remembered one" "TESTER_MODEL= LEAD_MODEL=claude-opus-5-5" "$(cat "$T/driver-env")"
ok  "  and it is no longer remembered" bash -c "! grep -q TESTER_MODEL '$sf'"
stop_stubs

printf 'TESTER_MODEL=$(touch %s/pwned)\nHOME_EVIL=x\nPATH=/tmp\nLEAD_MODEL=claude-opus-5-5\n' "$T" > "$sf"
out="$(run "$live/scripts/loop.zsh" start)"; rc=$?
eq  "settings: a tampered file still starts" 0 $rc
ok  "  a value that is not a plain word is not used" bash -c "! test -e '$T/pwned'"
has "  nor passed on" "TESTER_MODEL=unset LEAD_MODEL=claude-opus-5-5" "$(cat "$T/driver-env")"
ok  "  a name that is not a loop setting is not remembered" bash -c "! grep -q -e HOME_EVIL -e '^PATH=' '$sf'"
stop_stubs

out="$(run "$live/scripts/loop.zsh" forget)"; rc=$?
eq  "settings: forget" 0 $rc
ok  "  removes the file" bash -c "! test -e '$sf'"
out="$(run "$live/scripts/loop.zsh" start)"
has "  and a bare start is back at consumer" "AGENT_USERS=consumer LOOP_PUSH_MAIN=1 TESTER_MODEL=unset" "$(cat "$T/driver-env")"
has "  and at the default code slots" "LOOP_CODE_SLOTS=unset" "$(cat "$T/driver-env")"
stop_stubs

run AGENT_USERS=0 TESTER_MODEL=x "$clone/scripts/loop.zsh" start >/dev/null
ok  "working clone: settings are not remembered" bash -c "! test -e '$clone/logs/loop.settings'"
stop_stubs

finish

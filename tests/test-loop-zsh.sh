#!/usr/bin/env bash
# scripts/loop.zsh's AGENT_USERS rule (harnest#460), offline: a copy of the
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
    echo "\$\$ AGENT_USERS=\${AGENT_USERS-unset} LOOP_PUSH_MAIN=\${LOOP_PUSH_MAIN-unset}" >> "$T/driver-env"
    sleep 30.46 ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$T/bin/python3"
stop_stubs() { pkill -f 'sleep 30\.46' 2>/dev/null; pkill -f "$T/bin/python3" 2>/dev/null; sleep 0.3; : > "$T/driver-env"; }
trap 'stop_stubs; rm -rf "$T"' EXIT
: > "$T/driver-env"
run() { (cd "$base" && env -u AGENT_USERS AGENT_ROOT="$base/root" DASHBOARD_PORT=1 "$@") 2>&1; }

out="$(run "$live/scripts/loop.zsh" start)"; rc=$?
eq  "live checkout: start with AGENT_USERS unset is refused" 1 $rc
has "  and says so" "AGENT_USERS is not set" "$out"
has "  names the R18 setting" "AGENT_USERS=consumer scripts/loop.zsh start" "$out"
has "  and the deliberate rollback" "AGENT_USERS=0 scripts/loop.zsh start" "$out"
eq  "  no driver was started" "" "$(cat "$T/driver-env")"

out="$(run AGENT_USERS= "$live/scripts/loop.zsh" start)"; rc=$?
eq  "live checkout: an empty AGENT_USERS is refused too" 1 $rc

out="$(run AGENT_USERS=consumer "$live/scripts/loop.zsh" start)"; rc=$?
eq  "live checkout: AGENT_USERS=consumer starts" 0 $rc
has "  the started line names it" "AGENT_USERS=consumer" "$(printf '%s\n' "$out" | grep '^started:')"
has "  the driver gets it, and pushes main" "AGENT_USERS=consumer LOOP_PUSH_MAIN=1" "$(cat "$T/driver-env")"

pid="$(cut -d' ' -f1 "$T/driver-env")"
printf '{"status":"running","agent_users":"consumer","servers":{}}\n' > "$live/logs/loop/state.json"
has "status: shows the driver's AGENT_USERS" "AGENT_USERS=consumer" "$(run "$live/scripts/loop.zsh" status)"

out="$(run "$live/scripts/loop.zsh" restart)"; rc=$?
eq  "live checkout: restart with AGENT_USERS unset is refused" 1 $rc
eq  "  before stopping anything" "" "$(printf '%s\n' "$out" | grep -E 'stop|TERM')"
ok  "  the running driver is left alone" kill -0 "$pid"
has "  the hint names restart" "AGENT_USERS=consumer scripts/loop.zsh restart" "$out"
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

finish

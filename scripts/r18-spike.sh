#!/bin/bash
# r18-spike.sh: R18 Task 1 step 6. Facts the agent-user seam depends on,
# checked live as harnest-agent and harnest-tester. Run as don, after the
# runbook (docs/harness/agent-users.md) steps 1 to 7. Prints one line per
# check: PASS, FAIL or INFO, under F0 to F6.
#
# It starts nothing but /bin/sleep, one `claude -p "reply ok"` and one MCP
# init per user, and writes only to a temp dir under /Users/Shared that it
# removes. No token is printed. Exits nonzero on any FAIL. Knobs: SPIKE_SERVER (default lem),
# SPIKE_DW_URL (default http://<server>:8765/mcp), and the server token is
# read from DW_TOKEN_LEM, then DW_TOKEN, then the harness .env.
set -u
CODE=harnest-agent
CONS=harnest-tester
MINE=/Users/don/src/dkackman/harnest   # the working clone the agents must not read
SERVER="${SPIKE_SERVER:-lem}"
URL="${SPIKE_DW_URL:-http://$SERVER:8765/mcp}"
TOKEN="${DW_TOKEN_LEM:-${DW_TOKEN:-}}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ -z "$TOKEN" ] && [ -f "$ROOT/.env" ]; then   # where the drivers keep it (README)
  TOKEN="$(set -a; . "$ROOT/.env" >/dev/null 2>&1; printf '%s' "${DW_TOKEN_LEM:-${DW_TOKEN:-}}")"
fi
WORK="$(mktemp -d /Users/Shared/r18-spike.XXXXXX)"
fails=0

say()  { printf '%s\n' "$*"; }
pass() { say "PASS $*"; }
fail() { say "FAIL $*"; fails=$((fails + 1)); }
info() { say "INFO $*"; }
cleanup() {
  for u in "$CODE" "$CONS"; do sudo -n -u "$u" /usr/bin/pkill -u "$u" -f 'sleep 31[0-9]' 2>/dev/null; done
  rm -rf "$WORK"
}
trap cleanup EXIT

for u in "$CODE" "$CONS"; do
  id "$u" >/dev/null 2>&1 || { say "no user $u: run the runbook first"; exit 2; }
  sudo -n -u "$u" true 2>/dev/null || { say "sudo -n -u $u fails: runbook step 4"; exit 2; }
done

say "== F0 the agents cannot read don's home"
for u in "$CODE" "$CONS"; do
  if dseditgroup -o checkmember -m "$u" staff >/dev/null 2>&1; then info "F0 $u counts as a member of staff"; fi
  if sudo -n -u "$u" /bin/ls /Users/don >/dev/null 2>&1; then fail "F0 $u can list /Users/don"; else pass "F0 $u cannot list /Users/don"; fi
  if [ ! -r "$MINE/README.md" ]; then fail "F0 no checkout at $MINE to probe (moved?)"
  elif sudo -n -u "$u" /bin/test -r "$MINE/README.md"; then fail "F0 $u can read the harnest checkout"; else pass "F0 $u cannot read the harnest checkout"; fi
done

say "== F1-F3 process groups and signals across sudo (as $CONS)"
cat > "$WORK/signals.py" <<'PY'
import os, signal, subprocess, sys, time
u = sys.argv[1]
uid = subprocess.run(["id", "-u", u], capture_output=True, text=True).stdout.strip()

def start(secs):
    p = subprocess.Popen(["sudo", "-n", "-u", u, "/bin/sleep", str(secs)],
                         stdin=subprocess.DEVNULL, start_new_session=True)
    for _ in range(50):
        out = subprocess.run(["ps", "-axo", "pid=,ppid=,pgid=,uid=,command="],
                             capture_output=True, text=True).stdout
        kids = [l.split(None, 4) for l in out.splitlines() if f"sleep {secs}" in l and l.split()[3] == uid]
        if kids:
            pid, ppid, pgid = (int(x) for x in kids[0][:3])
            return p, pid, ppid, pgid
        time.sleep(0.1)
    raise SystemExit(f"INFO F1 no sleep {secs} seen as {u}")

def alive(pid):
    r = subprocess.run(["ps", "-p", str(pid)], capture_output=True)
    return r.returncode == 0

def reap(p, pid):
    subprocess.run(["sudo", "-n", "-u", u, "/bin/kill", "-KILL", str(pid)], capture_output=True)
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass

p, pid, ppid, pgid = start(311)
same = pgid == p.pid
print(("PASS" if same else "FAIL") + f" F1 sudo pid {p.pid}, its sleep pid {pid} (ppid {ppid}) pgid {pgid}: "
      + ("same group as sudo" if same else "a group of its own, so a kill by the sudo pid misses it"))
try:
    os.killpg(p.pid, signal.SIGTERM)
    print("INFO F2 killpg(sudo group, TERM) returned without error")
except OSError as e:
    print(f"INFO F2 killpg(sudo group, TERM): {e!r}")
time.sleep(2)
print("INFO F2 a TERM to the sudo group " + ("ends" if not alive(pid) else "does not end") + " the agent's sleep (relay or group)")
reap(p, pid)

p, pid, ppid, pgid = start(312)
try:
    os.killpg(p.pid, signal.SIGKILL)
except OSError as e:
    print(f"INFO F2 killpg(sudo group, KILL): {e!r}")
time.sleep(1.5)
orphan = alive(pid)
print("INFO" + " F2 a KILL to the sudo group " + ("leaves the agent's sleep running (expected: so stops must go through sudo kill)" if orphan else "ends the agent's sleep"))
reap(p, pid)

p, pid, ppid, pgid = start(313)
r = subprocess.run(["sudo", "-n", "-u", u, "/bin/kill", "-KILL", "--", f"-{pgid}"], capture_output=True, text=True)
time.sleep(1)
ok = not alive(pid)
print(("PASS" if ok else "FAIL") + f" F3 sudo -u {u} kill -KILL -- -{pgid} " + ("ends" if ok else "does not end") + f" the sleep (rc {r.returncode})")
reap(p, pid)
PY
sigout="$(python3 "$WORK/signals.py" "$CONS" 2>&1)" || fails=$((fails + 1))
printf '%s\n' "$sigout"
fails=$((fails + $(printf '%s\n' "$sigout" | grep -c '^FAIL')))

say "== F4 what --preserve-env keeps"
envout="$(A_KEEP=1 B_KEEP=2 GH_TOKEN=spike-not-a-token SSH_AUTH_SOCK=/nope \
  sudo -n -u "$CONS" -H --preserve-env=A_KEEP,B_KEEP /usr/bin/env 2>&1)"
case "$envout" in *A_KEEP=1*B_KEEP=2*|*B_KEEP=2*A_KEEP=1*) pass "F4 listed variables are kept" ;; *) fail "F4 listed variables were dropped" ;; esac
case "$envout" in *GH_TOKEN=*) fail "F4 GH_TOKEN reached the agent" ;; *) pass "F4 GH_TOKEN dropped" ;; esac
case "$envout" in *SSH_AUTH_SOCK=*) fail "F4 SSH_AUTH_SOCK reached the agent" ;; *) pass "F4 SSH_AUTH_SOCK dropped" ;; esac
home="$(printf '%s\n' "$envout" | sed -n 's/^HOME=//p')"
case "$home" in "/Users/$CONS") pass "F4 HOME is $home" ;; *) fail "F4 HOME is '$home', not /Users/$CONS" ;; esac

say "== F5 claude, MCP and the LAN as each user"
mcp="$WORK/mcp.json"
if [ -n "$TOKEN" ]; then
  ( umask 027; printf '{"mcpServers":{"dw":{"type":"http","url":"%s","headers":{"Authorization":"Bearer %s"}}}}\n' "$URL" "$TOKEN" > "$mcp" )
  chgrp harnest-agents "$WORK" "$mcp" && chmod 750 "$WORK" && chmod 640 "$mcp"
else
  fail "F5 no DW_TOKEN_LEM or DW_TOKEN (shell or .env): the MCP init, the one check that puts claude itself on the LAN, cannot run"
fi
for u in "$CODE" "$CONS"; do
  if sudo -n -u "$u" -H sh -c '[ -f ~/.config/harnest/env ] && [ -z "$(find ~/.config/harnest/env -perm +077)" ]'; then
    pass "F5 $u env file present, mode 0600"
  else
    fail "F5 $u env file missing or readable by others (runbook step 5)"; continue
  fi
  out="$(sudo -n -u "$u" -H sh -c '. ~/.config/harnest/env; cd ~; perl -e "alarm 120; exec @ARGV" ~/.local/bin/claude -p "reply ok" --output-format json' 2>&1)"
  case "$out" in *'"is_error":false'*) pass "F5 $u: claude -p answered" ;; *) fail "F5 $u: claude -p failed: $(printf '%s' "$out" | tail -c 200)" ;; esac
  if [ -n "$TOKEN" ]; then
    init="$(sudo -n -u "$u" -H sh -c '. ~/.config/harnest/env; cd ~; perl -e "alarm 90; exec @ARGV" ~/.local/bin/claude -p "reply ok" --output-format stream-json --verbose --mcp-config "$1" --strict-mcp-config 2>&1 | grep -m1 "\"subtype\":\"init\""' sh "$mcp")"
    st="$(printf '%s' "$init" | python3 -c 'import json,sys
try: e=json.loads(sys.stdin.read())
except Exception: print("no init"); sys.exit()
print(next((s.get("status") for s in e.get("mcp_servers") or [] if s.get("name")=="dw"), "absent"))')"
    if [ "$st" = connected ]; then pass "F5 $u: MCP on $SERVER connected"; else fail "F5 $u: MCP on $SERVER is '$st'"; fi
  fi
  for port in 22 8765; do
    if sudo -n -u "$u" /usr/bin/nc -z -G 5 "$SERVER" "$port" >/dev/null 2>&1; then pass "F5 $u reaches $SERVER:$port"; else fail "F5 $u cannot reach $SERVER:$port (Local Network privacy?)"; fi
  done
done

say "== F6 a group-shared git clone"
repo="$WORK/shared.git-check"
mkdir -p "$repo" && git -C "$repo" init -q && git -C "$repo" config core.sharedRepository group
chgrp -R harnest-code "$repo" && chmod -R g+rwX,o-rwx "$repo" && find "$repo" -type d -exec chmod g+s {} +
chgrp harnest-agents "$WORK"; chmod 750 "$WORK"
if sudo -n -u "$CODE" -H git -C "$repo" status >/dev/null 2>&1; then
  info "F6 git accepts the shared clone as $CODE without safe.directory"
else
  info "F6 git refuses the shared clone as $CODE: $(sudo -n -u "$CODE" -H git -C "$repo" status 2>&1 | head -1)"
fi
if sudo -n -u "$CODE" -H git -c safe.directory="$repo" -C "$repo" status >/dev/null 2>&1 \
   && sudo -n -u "$CODE" -H sh -c 'cd "$1" && echo x > f && git -c safe.directory="$1" add f && git -c safe.directory="$1" -c user.name=spike -c user.email=spike@invalid commit -qm spike' sh "$repo" \
   && git -C "$repo" log -1 --format=%s 2>/dev/null | grep -q spike; then
  pass "F6 with safe.directory, $CODE commits and don reads the commit"
else
  fail "F6 $CODE cannot commit to the shared clone, or don cannot read it"
fi
if sudo -n -u "$CONS" /bin/test -r "$repo/.git/HEAD"; then fail "F6 $CONS can read the code group's clone"; else pass "F6 $CONS cannot read the code group's clone"; fi

say "== $fails failure(s)"
[ "$fails" -eq 0 ]

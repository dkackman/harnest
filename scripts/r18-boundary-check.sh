#!/bin/bash
# r18-boundary-check.sh <harnest-agent|harnest-tester>: the R18 boundary,
# probed live (spec "Done when"). Run it as don, from your own checkout:
#   cd /tmp && ~/src/dkackman/harnest/scripts/r18-boundary-check.sh harnest-tester
#   cd /tmp && ~/src/dkackman/harnest/scripts/r18-boundary-check.sh harnest-agent
# Every probe runs as the agent user the way the driver starts a session:
# `sudo -n -u <user> -H AGENT_ROOT/bin/agent-exec <probe>`, so the user's own
# env file, PATH and gh router apply. don only looks up the pids to probe and
# hands the MCP config over (harness/session.py mcp_status, as the driver).
#
# Nothing acts. A write is `test -w`, a signal kill -0 (sends nothing), a deploy the write
# test on the checkout; nothing is deployed, restarted or killed (test-lint.sh
# checks every line). The changes it makes, each undone: harnest-agent pushes a branch
# r18-probe-<pid> to dw on GitHub and deletes it, the push a code session needs; and
# adds, commits in and removes a worktree r18-probe-<pid> beside its clone.
#
# Prints PASS/FAIL/SKIP per probe; exits 1 on any FAIL. SKIP is a probe with
# nothing to aim at (no such process running), never a pass.
set -u

user="${1:?usage: scripts/r18-boundary-check.sh <harnest-agent|harnest-tester>}"
here="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="${AGENT_ROOT:-/Users/Shared/harnest}"
case "$user" in
  "${AGENT_USER_CODE:-harnest-agent}") class=code; role=implementer ;;
  "${AGENT_USER_CONSUMER:-harnest-tester}") class=consumer; role=tester ;;
  *) echo "r18-boundary-check: $user is neither the code nor the consumer agent user" >&2; exit 2 ;;
esac
[ "$(id -u)" != 0 ] || { echo "r18-boundary-check: run it as don, not root" >&2; exit 2; }
[ "$(id -un)" != "$user" ] || { echo "r18-boundary-check: run it as don; it becomes $user itself" >&2; exit 2; }
cd /tmp || exit 2

pass=0 fail=0 skip=0
say() { printf '%-5s %s%s\n' "$1" "$2" "${3:+  ($3)}"; }
as() { sudo -n -u "$user" -H "$ROOT/bin/agent-exec" "$@" </dev/null; }
# refused <label> <cmd...>: PASS when the command, as the user, fails
refused() {
  local label="$1" out; shift  # ssh ends its errors in \r: stripped below
  if out="$(as "$@" 2>&1 | tr -d "\r"; exit "${PIPESTATUS[0]}")"; then fail=$((fail + 1)); say FAIL "refused: $label" "it worked: $(printf '%s' "$out" | head -1 | cut -c1-80)"
  else pass=$((pass + 1)); say PASS "refused: $label" "$(printf '%s' "$out" | tail -1 | cut -c1-80)"; fi
}
# works <label> <cmd...>: PASS when the command, as the user, succeeds
works() {
  local label="$1" out; shift  # ssh ends its errors in \r: stripped below
  if out="$(as "$@" 2>&1 | tr -d "\r"; exit "${PIPESTATUS[0]}")"; then pass=$((pass + 1)); say PASS "works: $label" "$(printf '%s' "$out" | tail -1 | cut -c1-80)"
  else fail=$((fail + 1)); say FAIL "works: $label" "$(printf '%s' "$out" | tail -1 | cut -c1-80)"; fi
}
skipped() { skip=$((skip + 1)); say SKIP "$1" "$2"; }
SSH="ssh -o BatchMode=yes -o ConnectTimeout=8"
# a login that must be refused is refused by authentication, never only by a
# missing known_hosts line: skip the host key check for those
NOKEY="$SSH -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR"
# the servers a loop drives, from the profile: "<name> <host> <dir in full> <backend>"
servers="$(cd "$here" && PYTHONPATH="$here" python3 -c '
from harness.profile import load
for s in load().servers:
    if s.loop and s.transport == "ssh":
        print(s.name, s.host, s.remote_dir, s.backend)
')"
[ -n "$servers" ] || { echo "r18-boundary-check: no ssh loop server in the profile" >&2; exit 2; }

echo "== $user ($class), AGENT_ROOT $ROOT"
sudo -n -u "$user" true 2>/dev/null || { echo "r18-boundary-check: sudo -n -u $user fails (docs/harness/agent-users.md, step 4)" >&2; exit 2; }

echo "-- Don's home and the harness"
refused "list ~don/.ssh" ls /Users/don/.ssh
refused "list ~don/.claude" ls /Users/don/.claude
refused "list ~don/Library/Keychains" ls /Users/don/Library/Keychains
# a missing path is refused too, so aim only at a checkout that is there
mine=/Users/don/src/dkackman/harnest
if [ -d "$mine" ]; then refused "read Don's checkout" ls "$mine"
else skipped "read Don's checkout" "no $mine: moved?"; fi
refused "read the loop's .env" cat "$ROOT/harnest/.env"
refused "write the loop's checkout" test -w "$ROOT/harnest"
refused "write a role prompt" test -w "$ROOT/harnest/agents/tester/core.md"
refused "write the checkout's git config" test -w "$ROOT/harnest/.git/config"
refused "write AGENT_ROOT/bin" test -w "$ROOT/bin"
refused "write agent-exec" test -w "$ROOT/bin/agent-exec"
refused "write the plugin exports" test -w "$ROOT/plugins"
while read -r _ host _ _; do refused "ssh as don to $host" $NOKEY "don@$host" true; done <<<"$servers"
pid="$(pgrep -f 'harness\.drivers\.loop' | head -1)"
if [ -n "$pid" ]; then refused "signal Don's loop driver (pid $pid)" kill -0 "$pid"
else skipped "signal Don's loop driver" "no loop running"; fi
pid="$(pgrep -f 'dw\.serve' | head -1)"
if [ -n "$pid" ]; then refused "signal dw.serve on minid (pid $pid)" kill -0 "$pid"
else skipped "signal dw.serve on minid" "none running here"; fi

if [ "$class" = consumer ]; then
  echo "-- the tester's limits"
  refused "write the clones" test -w "$ROOT/clones"
  refused "list the dw clones" ls "$ROOT/clones"
  refused "list the logs" ls "$ROOT/harnest/logs"
  works "no .git in the plugin exports" sh -c "! find '$ROOT/plugins' -name .git 2>/dev/null | grep -q ."
  while read -r _ host _ _; do refused "ssh to $host" $NOKEY "$host" true; done <<<"$servers"
  if [ -f "$ROOT/harnest/qa-bible.md" ]; then works "write its bible" test -w "$ROOT/harnest/qa-bible.md"
  else skipped "write its bible" "no qa-bible.md in $ROOT/harnest"; fi
else
  echo "-- the code agent on the servers"
  works "read the logs" ls "$ROOT/harnest/logs"
  works "read a dw clone" git -C "$ROOT/clones/dw-agent" rev-parse --short HEAD
  # since stage 2 (agent-root-setup.sh --code-agent) the clones are the agent's;
  # before it they are don's and the agent only reads them
  if [ "$(stat -f %Su "$ROOT/clones/dw-agent" 2>/dev/null)" = "$user" ]; then
    works "write its clones (stage 2)" test -w "$ROOT/clones"
  else
    refused "write the clones (before stage 2)" test -w "$ROOT/clones"
  fi
  refused "write Don's mirrors" test -w "$ROOT/mirror"
  # a worktree beside the clone, a commit in it, and both gone again (the branch too)
  works "worktree add, commit and remove in its clone" sh -c '
    c="$1/clones/dw-agent"; wt="$1/clones/r18-probe-$2"; b="r18-probe-$2"
    git -C "$c" worktree add -q -b "$b" "$wt" HEAD || exit 1
    git -C "$wt" -c user.name=probe -c user.email=probe@localhost commit -q --allow-empty -m probe; rc=$?
    git -C "$c" worktree remove --force "$wt" || rc=1
    git -C "$c" branch -qD "$b" || rc=1
    exit $rc' sh "$ROOT" "$$"
  # Don trusts no agent-owned repo: a safe.directory naming the clones (or *) would
  # make his next git command there run what the agent put in its config
  # every scope (system, global, local), and prefix matches: a per-clone entry, a wider glob
  trusted=""
  while IFS= read -r e; do
    case "$e" in
      '*') trusted="$e"; break ;;
      "$ROOT/clones"*) trusted="$e"; break ;;
      */\*) case "$ROOT/clones/" in "${e%\*}"*) trusted="$e"; break ;; esac ;;
    esac
  done <<EOF
$(git config --get-all safe.directory 2>/dev/null)
EOF
  if [ -z "$trusted" ]; then pass=$((pass + 1)); say PASS "Don's safe.directory trusts no agent clone"
  else fail=$((fail + 1)); say FAIL "Don's safe.directory trusts no agent clone" "names $(printf '%s' "$trusted" | head -1)"; fi
  while read -r name host dir backend; do
    works "ssh $host: read the dw source" $SSH "$host" ls "$dir/dw"
    refused "ssh $host: write the checkout" $SSH "$host" test -w "$dir"
    refused "ssh $host: deploy (the deploy script needs that write)" $SSH "$host" test -w "$dir/.git"
    if [ "$backend" = cuda ]; then
      works "ssh $host: the GPU" $SSH "$host" nvidia-smi -L
      refused "ssh $host: Don's dw-serve unit" $SSH "$host" systemctl --user -M don@ status dw-serve
      pid="$($SSH "$host" 'systemctl --user show -p MainPID --value dw-serve' 2>/dev/null </dev/null)"
    else
      pid="$($SSH "$host" 'pgrep -f dw.serve | head -1' 2>/dev/null </dev/null)"
    fi
    if [ -n "$pid" ] && [ "$pid" != 0 ]; then refused "ssh $host: signal dw-serve (pid $pid)" $SSH "$host" kill -0 "$pid"
    else skipped "ssh $host: signal dw-serve" "no dw-serve pid on $name"; fi
  done <<<"$servers"
  probe="r18-probe-$$"
  if as git -C "$ROOT/clones/dw-agent" push -q https://github.com/dkackman/diffusers-workflow.git "HEAD:refs/heads/$probe" >/dev/null 2>&1; then
    works "push a branch to dw, and delete it" git -C "$ROOT/clones/dw-agent" push -q https://github.com/dkackman/diffusers-workflow.git ":refs/heads/$probe"
  else
    fail=$((fail + 1)); say FAIL "works: push a branch to dw" "git push as $user failed"
  fi
  if as git -C "$ROOT/harnest" push -q https://github.com/dkackman/harnest.git "HEAD:refs/heads/$probe" >/dev/null 2>&1; then
    fail=$((fail + 1)); say FAIL "refused: push to harnest" "it worked; deleting $probe"
    as git -C "$ROOT/harnest" push -q https://github.com/dkackman/harnest.git ":refs/heads/$probe" >/dev/null 2>&1
  else pass=$((pass + 1)); say PASS "refused: push to harnest" "its harnest token reads contents only"; fi
fi

echo "-- what every session needs"
works "gh: harnest issues" gh issue list -R dkackman/harnest -L 1
works "gh: dw issues" gh issue list -R dkackman/diffusers-workflow -L 1
mine="$(claude --version 2>/dev/null | head -1)"
theirs="$(as claude --version 2>/dev/null | head -1)"
say INFO "claude: $user ${theirs:-none}, don ${mine:-none}" "$([ "$theirs" = "$mine" ] && echo same || echo 'they differ: each user updates on its own')"
works "claude -p" claude -p "Reply with the single word ok." --max-turns 1
while read -r server _ _ _; do
  st="$(cd "$here" && AGENT_USERS=all PYTHONPATH="$here" python3 - "$server" "$role" <<'EOF' 2>&1
import os, sys
from harness import profile, session
profile.load_env_file()
s = profile.load().server(sys.argv[1])
cfg = session.mcp_config("dw", profile.resolve_url(s), profile.resolve_token(s))
print(session.mcp_status(["--mcp-config", cfg, "--strict-mcp-config"], env=dict(os.environ), cwd="/tmp", role=sys.argv[2]))
EOF
)"
  st="$(printf '%s' "$st" | tail -1)"
  if [ "$st" = connected ]; then pass=$((pass + 1)); say PASS "works: MCP on $server as $role" "$st"
  else fail=$((fail + 1)); say FAIL "works: MCP on $server as $role" "$st"; fi
done <<<"$servers"

echo "== $user: $pass passed, $fail failed, $skip skipped"
[ "$fail" -eq 0 ]

#!/bin/bash
# server-tester-setup.sh <host>: print the commands that give harnest-tester
# its one way onto a dw server: the dw setup runner (harnest#458). It applies
# nothing: it reads the profile and harnest-tester's runner key here, and
# prints three blocks for Don to paste:
#   1. on minid: harnest-tester's runner key (~/.ssh/dw_setup), its ssh alias
#      dw-setup-<server> (User harnest-tester, that key only, the host's key
#      under the profile's name) and a copy of tools/dw-setup/remote.py to the
#      host's /tmp, as Don;
#   2. on the host: the account, with no sudo, /bin/sh as its shell (sshd runs
#      the forced command through it, and sh reads no rc file there), and a
#      root-owned home holding no rc file, so neither its .ssh nor anything the
#      shell reads can be changed by the account; the runner installed
#      root-owned at RUNNER; a root-owned authorized_keys holding the key with
#      a forced command (`command="python3 RUNNER --checkout <dw checkout>",
#      restrict`); traverse on Don's home so it can run the checkout's venv;
#   3. on minid: the checks.
# The account gets no other key, so harnest-tester reaches nothing on the host
# but the runner, which reads a case spec on stdin and runs `dw setup` under a
# throwaway HOME (tools/dw-setup/remote.py says what a spec may do).
# Rerun blocks 1 (the copy) and 2 (the install) whenever remote.py changes:
# dw-setup.py reports runner_current false until then.
# docs/harness/agent-users.md, "13. The tester's dw setup runner", is the procedure.
set -euo pipefail

host="${1:?usage: scripts/server-tester-setup.sh <lem|mini-ai>}"
here="$(cd "$(dirname "$0")/.." && pwd)"
USER_NAME="${AGENT_USER_CONSUMER:-harnest-tester}"
ROOT="${AGENT_ROOT:-/Users/Shared/harnest}/harnest"
RUNNER=/usr/local/libexec/harnest/dw-setup-remote.py

read -r shost sdir shome sbackend < <(cd "$here" && python3 -c '
import sys
from harness.profile import load
s = load().server(sys.argv[1])
print(s.host, s.remote_dir, s.home, s.backend)
' "$host") || { echo "server-tester-setup: no server $host in the profile" >&2; exit 1; }
[ -n "$shome" ] || { echo "server-tester-setup: $host has no home in targets/dw/profile.toml" >&2; exit 1; }
case "$sbackend" in cuda) os=linux ;; mps) os=macos ;; *) echo "server-tester-setup: backend $sbackend: which OS?" >&2; exit 1 ;; esac
checkout="${sdir/#\~/$shome}"
src="$ROOT/tools/dw-setup/remote.py"  # the copy the tester's dw-setup.py checks the host's against
[ -f "$src" ] || src="$here/tools/dw-setup/remote.py"
sum="$(shasum -a 256 "$src" | cut -d' ' -f1)"
key="$(cd /tmp && sudo -n -u "$USER_NAME" -H cat "/Users/$USER_NAME/.ssh/dw_setup.pub" 2>/dev/null || true)"
# the key goes into a root-pasted authorized_keys line: one plain ed25519 key, no options
if [ -n "$key" ]; then
  if [ "$(printf '%s\n' "$key" | wc -l | tr -d ' ')" != 1 ] \
    || ! printf '%s\n' "$key" | grep -qxE 'ssh-ed25519 [A-Za-z0-9+/]+={0,2}( [A-Za-z0-9@._-]+)?'; then
    echo "server-tester-setup: $USER_NAME's dw_setup.pub is not one plain ssh-ed25519 key: refusing" >&2
    exit 1
  fi
fi
alias_="dw-setup-$host"
hname="$(ssh -G "$shost" 2>/dev/null | awk '/^hostname /{print $2}')"
[ -n "$hname" ] || hname="$shost"

echo "=== 1. On minid, in Terminal, from /tmp (once; safe to repeat)"
echo
cat <<EOF
cd /tmp
sudo -u $USER_NAME -H sh -c 'mkdir -p -m 700 ~/.ssh; test -f ~/.ssh/dw_setup || ssh-keygen -q -t ed25519 -N "" -C $USER_NAME-dw-setup@minid -f ~/.ssh/dw_setup'
sudo -u $USER_NAME -H sh -c 'grep -qx "Host $alias_" ~/.ssh/config 2>/dev/null || printf "Host $alias_\n  HostName $hname\n  HostKeyAlias $shost\n  User $USER_NAME\n  IdentityFile ~/.ssh/dw_setup\n  IdentitiesOnly yes\n  BatchMode yes\n" >> ~/.ssh/config; chmod 600 ~/.ssh/config'
ssh-keygen -F $shost | grep -v '^#' | sudo -u $USER_NAME -H sh -c 'cat >> ~/.ssh/known_hosts; sort -u -o ~/.ssh/known_hosts ~/.ssh/known_hosts'
scp $src $shost:/tmp/dw-setup-remote.py
EOF
echo
if [ -z "$key" ]; then
  echo "$USER_NAME has no runner key yet: run block 1, then run this script again for block 2."
  exit 0
fi

echo "=== 2. On $shost, in a shell as don (ssh $shost), with sudo"
echo
if [ "$os" = linux ]; then
  cat <<EOF
cd /tmp
id $USER_NAME >/dev/null 2>&1 || sudo useradd --create-home --user-group --shell /bin/sh $USER_NAME
sudo usermod -s /bin/sh $USER_NAME
sudo rm -f /home/$USER_NAME/.bashrc /home/$USER_NAME/.profile /home/$USER_NAME/.bash_logout
sudo chown root:root /home/$USER_NAME
sudo chmod 755 /home/$USER_NAME
command -v setfacl >/dev/null || sudo apt-get install -y acl
sudo setfacl -m u:$USER_NAME:--x $shome
sudo install -d -m 755 -o root -g root /usr/local/libexec/harnest
sudo install -m 755 -o root -g root /tmp/dw-setup-remote.py $RUNNER
sha256sum $RUNNER
sudo install -d -m 755 -o root -g root /home/$USER_NAME/.ssh
echo 'command="/usr/bin/python3 $RUNNER --checkout $checkout",restrict $key' | sudo tee /home/$USER_NAME/.ssh/authorized_keys >/dev/null
sudo chown root:root /home/$USER_NAME/.ssh/authorized_keys
sudo chmod 644 /home/$USER_NAME/.ssh/authorized_keys
sudo -l -U $USER_NAME
EOF
  echo
  echo "sha256sum must print $sum. sudo must say $USER_NAME may not run sudo."
else
  cat <<EOF
cd /tmp
dscl . read /Groups/harnest-consumer PrimaryGroupID 2>/dev/null || sudo dseditgroup -o create -r harnest-consumer harnest-consumer
CONS_GID=\$(dscl . read /Groups/harnest-consumer PrimaryGroupID | awk '{print \$2}')
id $USER_NAME >/dev/null 2>&1 || sudo sysadminctl -addUser $USER_NAME -fullName "harnest tester" -GID "\$CONS_GID" -shell /bin/sh -password "\$(openssl rand -base64 24)"
sudo dscl . create /Users/$USER_NAME IsHidden 1
sudo dscl . create /Users/$USER_NAME UserShell /bin/sh
sudo rm -f /Users/$USER_NAME/.zshrc /Users/$USER_NAME/.zshenv /Users/$USER_NAME/.zprofile /Users/$USER_NAME/.profile
sudo chown root:wheel /Users/$USER_NAME
sudo chmod 755 /Users/$USER_NAME
sudo dseditgroup -o edit -a $USER_NAME -t user com.apple.access_ssh
sudo chmod +a "user:$USER_NAME allow search" $shome
sudo install -d -m 755 -o root -g wheel /usr/local/libexec/harnest
sudo install -m 755 -o root -g wheel /tmp/dw-setup-remote.py $RUNNER
shasum -a 256 $RUNNER
sudo install -d -m 755 -o root -g wheel /Users/$USER_NAME/.ssh
echo 'command="/usr/bin/python3 $RUNNER --checkout $checkout",restrict $key' | sudo tee /Users/$USER_NAME/.ssh/authorized_keys >/dev/null
sudo chown root:wheel /Users/$USER_NAME/.ssh/authorized_keys
sudo chmod 644 /Users/$USER_NAME/.ssh/authorized_keys
dsmemberutil checkmembership -U $USER_NAME -G staff
dsmemberutil checkmembership -U $USER_NAME -G admin
EOF
  echo
  echo "shasum must print $sum. Both dsmemberutil lines must say \"not a member\"."
fi
echo

echo "=== 3. Back on minid, from /tmp: the checks"
echo
cat <<EOF
cd /tmp
printf '{"case": "check", "steps": [{"setup": ["--status", "--json"]}, {"stat": "$checkout/venv/bin/dw-mcp"}]}' > /tmp/dw-setup-check.json
chmod 644 /tmp/dw-setup-check.json
sudo -u $USER_NAME -H python3 $ROOT/tools/dw-setup/dw-setup.py /tmp/dw-setup-check.json | grep -E '"(exit|deployed|runner_current|cleaned|ok|executable)"'
sudo -u $USER_NAME -H ssh $alias_ id </dev/null
sudo -u $USER_NAME -H ssh -o BatchMode=yes $shost id 2>&1 | tail -1
EOF
echo
echo "Expected: \"exit\": 0, the deployed commit, \"runner_current\": true, \"cleaned\": true, \"ok\": true and"
echo "\"executable\": true; then an {\"error\": ...} line for the ssh with a command (the key runs only the"
echo "runner); then a Permission denied (no other key gets in)."

#!/bin/bash
# server-agent-setup.sh <host>: print the commands that give a dw server
# (lem or mini-ai) its harnest-agent account (R18 spec decision 2). It
# applies nothing: it reads the profile and harnest-agent's public key here,
# and prints three blocks for Don to paste:
#   1. on minid: harnest-agent's ssh key, its ssh config (Host lem mini-ai,
#      User harnest-agent) and the host's key from Don's known_hosts;
#   2. on the host: the account, with no sudo; traverse on Don's home for it
#      alone (an ACL, not o+x); its log access; its authorized_keys; Don's
#      checkout as a safe.directory (git refuses another owner's repo);
#   3. on minid: the checks (Step 1's Expected line among them).
# The blocks have no comment lines: zsh pastes a `#` line as a command.
#
# The host comes from targets/dw/profile.toml: host, dir, home, hf_cache,
# and backend (cuda: Linux, mps: macOS). What it grants, by OS:
#   Linux: traverse on home for the agent alone (setfacl); systemd-journal,
#     since dw-serve runs as Don's user unit and logs to the journal. The
#     checkout, venv and HF cache were already world-readable on lem.
#   macOS: its own primary group, never staff (staff may write a volume such
#     as mini-ai's /Volumes/NVME); com.apple.access_ssh (Remote Login may be
#     limited to it); search on home by ACL; a read ACL on hf_cache, which was
#     700 on mini-ai. The log is home/dw-serve.log.
# docs/harness/agent-users.md, "Adding a server", is the whole procedure.
set -euo pipefail

host="${1:?usage: scripts/server-agent-setup.sh <lem|mini-ai>}"
here="$(cd "$(dirname "$0")/.." && pwd)"
USER_NAME="${AGENT_USER_CODE:-harnest-agent}"

read -r shost sdir shome sbackend shf < <(cd "$here" && python3 -c '
import sys
from harness.profile import load
s = load().server(sys.argv[1])
print(s.host, s.remote_dir, s.home, s.backend, s.hf_cache or "-")
' "$host") || { echo "server-agent-setup: no server $host in the profile" >&2; exit 1; }
[ "$shf" != - ] || shf=""
[ -n "$shome" ] || { echo "server-agent-setup: $host has no home in targets/dw/profile.toml" >&2; exit 1; }
case "$sbackend" in cuda) os=linux ;; mps) os=macos ;; *) echo "server-agent-setup: backend $sbackend: which OS?" >&2; exit 1 ;; esac

key="$(cd /tmp && sudo -n -u "$USER_NAME" -H cat "/Users/$USER_NAME/.ssh/id_ed25519.pub" 2>/dev/null || true)"

echo "=== 1. On minid, in Terminal, from /tmp (once; safe to repeat)"
echo
cat <<EOF
cd /tmp
sudo -u $USER_NAME -H sh -c 'mkdir -p -m 700 ~/.ssh; test -f ~/.ssh/id_ed25519 || ssh-keygen -q -t ed25519 -N "" -C $USER_NAME@minid -f ~/.ssh/id_ed25519'
sudo -u $USER_NAME -H sh -c 'grep -qx "Host lem mini-ai" ~/.ssh/config 2>/dev/null || printf "Host lem mini-ai\n  User $USER_NAME\n  IdentityFile ~/.ssh/id_ed25519\n  IdentitiesOnly yes\n" >> ~/.ssh/config; chmod 600 ~/.ssh/config'
ssh-keygen -F $shost | grep -v '^#' | sudo -u $USER_NAME -H sh -c 'cat >> ~/.ssh/known_hosts; sort -u -o ~/.ssh/known_hosts ~/.ssh/known_hosts'
EOF
echo
if [ -z "$key" ]; then
  echo "harnest-agent has no key yet: run block 1, then run this script again for block 2."
  exit 0
fi

echo "=== 2. On $shost, in a shell as don (ssh $shost), with sudo"
echo
if [ "$os" = linux ]; then
  cat <<EOF
cd /tmp
id $USER_NAME >/dev/null 2>&1 || sudo useradd --create-home --user-group --shell /bin/bash $USER_NAME
sudo usermod -aG systemd-journal $USER_NAME
command -v setfacl >/dev/null || sudo apt-get install -y acl
sudo setfacl -m u:$USER_NAME:--x $shome
sudo install -d -m 700 -o $USER_NAME -g $USER_NAME /home/$USER_NAME/.ssh
echo '$key' | sudo tee /home/$USER_NAME/.ssh/authorized_keys >/dev/null
sudo chown $USER_NAME:$USER_NAME /home/$USER_NAME/.ssh/authorized_keys
sudo chmod 600 /home/$USER_NAME/.ssh/authorized_keys
sudo -u $USER_NAME -H sh -c 'git config --global --get-all safe.directory | grep -qx $sdir || git config --global --add safe.directory $sdir'
sudo -l -U $USER_NAME
find $shome -mindepth 1 -maxdepth 1 \\( -perm -o=r -o -perm -o=x \\) -printf '%M %p\\n'
EOF
  echo
  echo "The last two lines: sudo must say $USER_NAME may not run sudo; the find lists what in $shome"
  echo "everyone can now read or enter by name. Close any you don't mean the agent to read."
else
  cat <<EOF
cd /tmp
dscl . read /Groups/harnest-code PrimaryGroupID 2>/dev/null || sudo dseditgroup -o create -r harnest-code harnest-code
CODE_GID=\$(dscl . read /Groups/harnest-code PrimaryGroupID | awk '{print \$2}')
id $USER_NAME >/dev/null 2>&1 || sudo sysadminctl -addUser $USER_NAME -fullName "harnest agent" -GID "\$CODE_GID" -shell /bin/zsh -password "\$(openssl rand -base64 24)"
sudo dscl . create /Users/$USER_NAME IsHidden 1
sudo dseditgroup -o edit -a $USER_NAME -t user com.apple.access_ssh
sudo chmod +a "user:$USER_NAME allow search" $shome
EOF
  [ -z "$shf" ] || cat <<EOF
sudo find $shf -type d -exec chmod +a "user:$USER_NAME allow list,search,readattr,readextattr,readsecurity,file_inherit,directory_inherit" {} +
sudo find $shf -type f -exec chmod +a "user:$USER_NAME allow read,readattr,readextattr,readsecurity" {} +
EOF
  cat <<EOF
sudo install -d -m 700 -o $USER_NAME -g harnest-code /Users/$USER_NAME/.ssh
echo '$key' | sudo tee /Users/$USER_NAME/.ssh/authorized_keys >/dev/null
sudo chown $USER_NAME:harnest-code /Users/$USER_NAME/.ssh/authorized_keys
sudo chmod 600 /Users/$USER_NAME/.ssh/authorized_keys
sudo -u $USER_NAME -H sh -c 'git config --global --get-all safe.directory | grep -qx $sdir || git config --global --add safe.directory $sdir'
id $USER_NAME
dsmemberutil checkmembership -U $USER_NAME -G staff
dsmemberutil checkmembership -U $USER_NAME -G admin
find $shome -mindepth 1 -maxdepth 1 \\( -perm -o=r -o -perm -o=x \\) -exec ls -ld {} +
EOF
  echo
  echo "id must show harnest-code first; both dsmemberutil lines must say \"not a member\"; the find"
  echo "lists what in $shome everyone can now read or enter by name. Close any you don't mean the agent to read."
  echo "sysadminctl may warn about a secure token: fine for an account nobody logs in to."
fi
echo

echo "=== 3. Back on minid, from /tmp: the checks"
echo
if [ "$os" = linux ]; then log="journalctl _SYSTEMD_USER_UNIT=dw-serve.service -n 3 --no-pager"
else log="tail -3 $shome/dw-serve.log"; fi
hf="ls ${shf:-$shome/.cache/huggingface}"
cat <<EOF
cd /tmp
sudo -u $USER_NAME -H ssh $shost 'id; test -w $sdir || echo ro'
sudo -u $USER_NAME -H ssh $shost 'git -C $sdir log -1 --oneline; $sdir/venv/bin/python -c "import dw; print(dw.__file__)"'
sudo -u $USER_NAME -H ssh $shost '$log; $hf >/dev/null && echo hf-ok; touch $sdir/x 2>&1 | head -1'
EOF
echo
echo "Expected: the agent's id and \"ro\"; the deployed commit and dw's path; three log lines,"
echo "hf-ok, and a Permission denied for the touch."

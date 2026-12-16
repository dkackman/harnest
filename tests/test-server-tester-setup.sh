#!/bin/bash
# scripts/server-tester-setup.sh (harnest#458): what it prints for each server,
# from the profile and a fake sudo that hands it the runner key. It applies
# nothing, so nothing here touches a server.
set -u
HARNEST="$(cd "$(dirname "$0")/.." && pwd)"
pass=0 fail=0
has() { case "$3" in *"$2"*) pass=$((pass + 1)) ;; *) fail=$((fail + 1)); echo "  FAIL: $1 (no [$2])" ;; esac; }
hasnt() { case "$3" in *"$2"*) fail=$((fail + 1)); echo "  FAIL: $1 (has [$2])" ;; *) pass=$((pass + 1)) ;; esac; }
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir "$T/bin"
printf '#!/bin/sh\n[ -n "${NOKEY:-}" ] && exit 1\necho ssh-ed25519 AAAAFAKE harnest-tester-dw-setup@minid\n' > "$T/bin/sudo"; chmod +x "$T/bin/sudo"
printf '#!/bin/sh\necho "hostname lem.example"\n' > "$T/bin/ssh"; chmod +x "$T/bin/ssh"
run() { (cd /tmp && PATH="$T/bin:$PATH" AGENT_ROOT="$T/none" "$HARNEST/scripts/server-tester-setup.sh" "$@" 2>&1); }
sum="$(shasum -a 256 "$HARNEST/tools/dw-setup/remote.py" | cut -d' ' -f1)"

lem="$(run lem)"
has "lem: the runner key, its own file" "ssh-keygen -q -t ed25519 -N \"\" -C harnest-tester-dw-setup@minid -f ~/.ssh/dw_setup" "$lem"
has "  the alias, that key only, the host key under the profile's name" "Host dw-setup-lem\n  HostName lem.example\n  HostKeyAlias lem\n  User harnest-tester\n  IdentityFile ~/.ssh/dw_setup\n  IdentitiesOnly yes" "$lem"
has "  the runner copied to the host" "scp $HARNEST/tools/dw-setup/remote.py lem:/tmp/dw-setup-remote.py" "$lem"
has "  the account, /bin/sh (no rc file read for the forced command)" "sudo useradd --create-home --user-group --shell /bin/sh harnest-tester" "$lem"
has "  /bin/sh for an account that already exists" "sudo usermod -s /bin/sh harnest-tester" "$lem"
has "  a root-owned home, so its .ssh can't be swapped" "sudo chown root:root /home/harnest-tester" "$lem"
has "  and no rc files" "sudo rm -f /home/harnest-tester/.bashrc" "$lem"
has "  traverse on Don's home for it alone" "sudo setfacl -m u:harnest-tester:--x /home/don" "$lem"
has "  the runner root-owned" "sudo install -m 755 -o root -g root /tmp/dw-setup-remote.py /usr/local/libexec/harnest/dw-setup-remote.py" "$lem"
has "  the forced command, the checkout in full" "echo 'command=\"/usr/bin/python3 /usr/local/libexec/harnest/dw-setup-remote.py --checkout /home/don/diffusers-workflow\",restrict ssh-ed25519 AAAAFAKE harnest-tester-dw-setup@minid' | sudo tee /home/harnest-tester/.ssh/authorized_keys" "$lem"
has "  authorized_keys the account cannot change" "sudo chown root:root /home/harnest-tester/.ssh/authorized_keys" "$lem"
has "  the sha to compare" "sha256sum must print $sum" "$lem"
has "  the check runs the runner as the tester" "sudo -u harnest-tester -H python3 $T/none/harnest/tools/dw-setup/dw-setup.py /tmp/dw-setup-check.json" "$lem"
has "  and shows the key runs nothing else" "ssh dw-setup-lem id </dev/null" "$lem"
hasnt "  no journal group" "systemd-journal" "$lem"
hasnt "  no sudo for it" "sudoers" "$lem"
mini="$(run mini-ai)"
has "mini-ai: the consumer group" "-GID \"\$CONS_GID\"" "$mini"
has "  Remote Login" "-a harnest-tester -t user com.apple.access_ssh" "$mini"
has "  /bin/sh" "UserShell /bin/sh" "$mini"
has "  a root-owned home" "sudo chown root:wheel /Users/harnest-tester" "$mini"
has "  the forced command on the mac checkout" "--checkout /Users/don/diffusers-workflow\",restrict" "$mini"
hasnt "no comment line to paste into zsh" "$(printf '\n#')" "$(printf '%s\n' "$mini" | sed -n '/=== 2/,/=== 3/p' | grep -v '^===')"
printf '#!/bin/sh\necho "command=\\"sh\\" ssh-ed25519 AAAAFAKE x"\n' > "$T/bin/sudo"
bad="$(run lem)"; rc=$?
has "a key with options is refused" "is not one plain ssh-ed25519 key" "$bad"
hasnt "  and nothing for the host is printed" "useradd" "$bad"
printf '#!/bin/sh\n[ -n "${NOKEY:-}" ] && exit 1\necho ssh-ed25519 AAAAFAKE harnest-tester-dw-setup@minid\n' > "$T/bin/sudo"
nokey="$(NOKEY=1 run lem)"
has "no key yet: block 1 only" "has no runner key yet" "$nokey"
hasnt "  and no account commands" "useradd" "$nokey"
run nowhere >/dev/null; [ $? -ne 0 ] && pass=$((pass + 1)) || { fail=$((fail + 1)); echo "  FAIL: an unknown host is refused"; }

echo "test-server-tester-setup.sh: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
